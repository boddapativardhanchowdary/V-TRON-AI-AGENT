"""Google Gemini provider using official google-genai Interactions API."""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Callable
from typing import Any

from google import genai

from vtron.config import Settings
from vtron.errors import ErrorCode, VtronError
from vtron.llm.budget import TokenBudgetMeter
from vtron.llm.pricing import compute_cost_usd, get_model_pricing
from vtron.llm.provider import LlmRequest, LlmResponse, ModelTier, TokenUsage

_MAX_ATTEMPTS = 3
_BASE_BACKOFF_S = 1.0


def _is_transient_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(status_code, int) and status_code in {408, 429, 500, 502, 503, 504}:
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("429", "rate limit", "temporarily unavailable", "503", "504"))


class GeminiProvider:
    """Async Gemini client enforcing pricing registry and daily spend cap before calls."""

    def __init__(
        self,
        settings: Settings,
        *,
        daily_spend_getter: Callable[[], float] | None = None,
        budget_meter: TokenBudgetMeter | None = None,
    ) -> None:
        self._settings = settings
        self._pricing_registry = settings.pricing_registry
        self._daily_spend_getter = daily_spend_getter
        self._budget_meter = budget_meter
        self._tier_models: dict[ModelTier, str] = {
            "reasoning": settings.model_reasoning,
            "fast": settings.model_fast,
            "vision": settings.model_vision,
        }
        if settings.gemini_api_key is None:
            self._client: genai.Client | None = None
        else:
            self._client = genai.Client(api_key=settings.gemini_api_key.get_secret_value())

    def _resolve_model(self, tier: ModelTier) -> str:
        model_id = self._tier_models[tier]
        # Fail closed before any API call if pricing is unknown
        get_model_pricing(model_id, registry=self._pricing_registry)
        return model_id

    def _check_daily_budget(self, model_id: str, request: LlmRequest) -> None:
        if self._daily_spend_getter is None:
            return
        spent = self._daily_spend_getter()
        # Reserve conservative input + requested max output worst-case before calling API
        est_in = max(256, len(request.system_instruction) // 3 + len(request.user_input) // 3)
        est_cost = compute_cost_usd(
            model_id,
            input_tokens=est_in,
            output_tokens=request.max_output_tokens,
            registry=self._pricing_registry,
        )
        if spent + est_cost > self._settings.max_daily_cost_usd:
            raise VtronError(
                ErrorCode.BUDGET_EXHAUSTED,
                f"Daily LLM budget cap (${self._settings.max_daily_cost_usd:.2f}) would be "
                f"exceeded (spent=${spent:.4f}, est=${est_cost:.4f}).",
                "Wait until next UTC day or raise VTRON_MAX_DAILY_COST_USD.",
            )

    async def generate(self, request: LlmRequest) -> LlmResponse:
        if self._client is None:
            raise VtronError(
                ErrorCode.ENV_UNREACHABLE,
                "GEMINI_API_KEY is not configured for live Gemini calls.",
                "Set GEMINI_API_KEY or switch VTRON_LLM_MODE=mock_replay for offline mode.",
                retryable=False,
            )

        model_id = self._resolve_model(request.model_tier)
        reservation = None
        if self._budget_meter is not None:
            est_cost = self._budget_meter.estimate_worst_case_cost_usd(
                model_id=model_id,
                system_instruction=request.system_instruction,
                user_input=request.user_input,
                max_output_tokens=request.max_output_tokens,
            )
            reservation = self._budget_meter.reserve(
                project_id=request.project_id,
                run_id=request.run_id,
                model_id=model_id,
                estimated_cost_usd=est_cost,
                requested_run_cap_usd=request.max_run_cost_usd,
            )
        else:
            self._check_daily_budget(model_id, request)

        kwargs: dict[str, Any] = {
            "model": model_id,
            "input": request.user_input,
            "system_instruction": request.system_instruction,
            "store": False,
            "generation_config": {"max_output_tokens": request.max_output_tokens},
        }
        if request.response_schema is not None:
            kwargs["response_format"] = {
                "type": "text",
                "mime_type": "application/json",
                "schema": request.response_schema,
            }

        last_exc: Exception | None = None
        t0 = time.monotonic()
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                async with asyncio.timeout(45.0):
                    interaction = await self._client.aio.interactions.create(**kwargs)
                text = getattr(interaction, "output_text", None) or ""
                usage_obj = getattr(interaction, "usage", None)
                in_tokens = int(getattr(usage_obj, "total_input_tokens", 0) or 0)
                out_tokens = int(getattr(usage_obj, "total_output_tokens", 0) or 0)
                thought_tokens = int(getattr(usage_obj, "total_thought_tokens", 0) or 0)
                cost = compute_cost_usd(
                    model_id,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    thought_tokens=thought_tokens,
                    registry=self._pricing_registry,
                )
                latency_ms = int((time.monotonic() - t0) * 1000)
                if reservation is not None and self._budget_meter is not None:
                    self._budget_meter.reconcile(
                        reservation,
                        actual_cost_usd=cost,
                        project_id=request.project_id,
                        agent_id=request.agent_id,
                        prompt_version=request.prompt_version,
                        input_tokens=in_tokens,
                        output_tokens=out_tokens + thought_tokens,
                        latency_ms=latency_ms,
                        requested_run_cap_usd=request.max_run_cost_usd,
                    )
                    reservation = None
                return LlmResponse(
                    text=text,
                    model_name=model_id,
                    usage=TokenUsage(
                        input_tokens=in_tokens,
                        output_tokens=out_tokens + thought_tokens,
                        cost_usd=cost,
                    ),
                    mode="gemini",
                )
            except VtronError:
                if reservation is not None and self._budget_meter is not None:
                    self._budget_meter.release(reservation)
                    reservation = None
                raise
            except Exception as exc:
                last_exc = exc
                if attempt >= _MAX_ATTEMPTS or not _is_transient_error(exc):
                    break
                delay = min(30.0, _BASE_BACKOFF_S * (2 ** (attempt - 1)))
                jitter = random.uniform(0.0, 0.4 * delay)  # noqa: S311
                await asyncio.sleep(delay + jitter)

        if reservation is not None and self._budget_meter is not None:
            self._budget_meter.release(reservation)
        raise VtronError(
            ErrorCode.ENV_UNREACHABLE,
            f"Gemini API call failed: {type(last_exc).__name__}",
            "Check GEMINI_API_KEY, model availability, and network connectivity.",
            retryable=True,
        )
