"""Deterministic SHA-256 cassette MockReplayProvider failing closed on CASSETTE_MISS."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from vtron.errors import ErrorCode, VtronError
from vtron.llm.budget import TokenBudgetMeter
from vtron.llm.provider import LlmRequest, LlmResponse, TokenUsage

_NONCE_TAG_RE = re.compile(r"(</?untrusted_app_data_)[0-9a-f]{16}\b", re.IGNORECASE)
_UUID4_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)


def normalize_for_replay_key(text: str) -> str:
    """Normalize ephemeral per-call nonces & UUIDv4 IDs for deterministic cassette matching."""
    out = _NONCE_TAG_RE.sub(r"\1NONCE", text)
    out = _UUID4_RE.sub("<UUID4>", out)
    return out


def compute_request_key(request: LlmRequest) -> str:
    """Compute canonical SHA-256 request_key matching docs/functional-modules.md §3.2."""
    sys_hash = hashlib.sha256(request.system_instruction.encode("utf-8")).hexdigest()
    schema_json = json.dumps(request.response_schema or {}, sort_keys=True, separators=(",", ":"))
    schema_hash = hashlib.sha256(schema_json.encode("utf-8")).hexdigest()
    norm_user = normalize_for_replay_key(request.user_input)
    payload = {
        "model_tier": request.model_tier,
        "agent_id": request.agent_id,
        "prompt_version": request.prompt_version,
        "system_sha256": sys_hash,
        "normalized_messages": [{"role": "user", "content": norm_user}],
        "tool_names_sorted": sorted(request.tool_names),
        "response_schema_sha256": schema_hash,
        "image_sha256_list": list(request.image_sha256s),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class MockReplayProvider:
    """Offline deterministic replay provider. Never falls back to live Gemini on miss."""

    def __init__(
        self,
        *,
        cassettes_dir: Path | None = None,
        inline_cassettes: dict[str, dict[str, Any]] | None = None,
        budget_meter: TokenBudgetMeter | None = None,
        tier_models: dict[str, str] | None = None,
    ) -> None:
        self._cassettes_dir = cassettes_dir
        self._inline: dict[str, dict[str, Any]] = dict(inline_cassettes or {})
        self._budget_meter = budget_meter
        self._tier_models = dict(
            tier_models
            or {
                "reasoning": "gemini-helium",
                "fast": "gemini-helium",
                "vision": "gemini-helium",
            }
        )

    def register_cassette(self, request_key: str, entry: dict[str, Any]) -> None:
        self._inline[request_key] = entry

    def _load_cassette(self, request_key: str) -> dict[str, Any] | None:
        if request_key in self._inline:
            return self._inline[request_key]
        if self._cassettes_dir is not None and self._cassettes_dir.is_dir():
            path = self._cassettes_dir / f"{request_key}.json"
            if path.is_file():
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    return loaded
        return None

    async def generate(self, request: LlmRequest) -> LlmResponse:
        req_key = compute_request_key(request)
        entry = self._load_cassette(req_key)
        if entry is None:
            raise VtronError(
                ErrorCode.CASSETTE_MISS,
                f"No mock replay cassette matched request_key {req_key[:16]}... "
                f"(agent={request.agent_id}, prompt={request.prompt_version}).",
                "Record a matching cassette under evals/cassettes/ "
                "or switch VTRON_LLM_MODE=gemini.",
            )

        raw_response = entry.get("response_text")
        if raw_response is None and "response_json" in entry:
            raw_response = json.dumps(entry["response_json"])
        if not isinstance(raw_response, str):
            raise VtronError(
                ErrorCode.SCHEMA_VALIDATION_FAILED,
                f"Cassette {req_key[:16]}... is missing response_text/response_json.",
                "Fix the cassette file format.",
                retryable=False,
            )

        in_tokens = int(entry.get("simulated_input_tokens", 0))
        out_tokens = int(entry.get("simulated_output_tokens", 0))
        cost_usd = float(entry.get("simulated_cost_usd", 0.0))
        raw_model_name = entry.get("model_name")
        default_tier_model = self._tier_models.get(request.model_tier, "gemini-helium")
        if isinstance(raw_model_name, str) and not raw_model_name.startswith("mock-replay:"):
            pricing_model_id = raw_model_name
        else:
            pricing_model_id = default_tier_model

        if self._budget_meter is not None:
            reservation = self._budget_meter.reserve(
                project_id=request.project_id,
                run_id=request.run_id,
                model_id=pricing_model_id,
                estimated_cost_usd=cost_usd,
                requested_run_cap_usd=request.max_run_cost_usd,
            )
            self._budget_meter.reconcile(
                reservation,
                actual_cost_usd=cost_usd,
                project_id=request.project_id,
                agent_id=request.agent_id,
                prompt_version=request.prompt_version,
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                latency_ms=1,
                requested_run_cap_usd=request.max_run_cost_usd,
            )

        return LlmResponse(
            text=raw_response,
            model_name=str(entry.get("model_name", f"mock-replay:{request.model_tier}")),
            usage=TokenUsage(
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                cost_usd=cost_usd,
            ),
            mode="mock_replay",
            request_key=req_key,
        )
