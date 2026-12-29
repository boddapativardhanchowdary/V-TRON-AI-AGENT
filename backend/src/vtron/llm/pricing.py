"""Explicit model pricing registry failing closed on unknown model IDs."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass

from vtron.errors import ErrorCode, VtronError


def _reject_json_constant(val: str) -> object:
    raise ValueError(f"Non-finite JSON constant {val!r} is forbidden in pricing config.")


@dataclass(frozen=True, slots=True)
class ModelPricing:
    input_per_1m_usd: float
    output_per_1m_usd: float


# Explicit allowlisted model pricing (USD per 1M tokens).
# Operators should verify list rates against current Google AI Studio pricing or override
# via VTRON_MODEL_PRICING_JSON. Unknown model IDs fail closed with UNKNOWN_MODEL_PRICING.
DEFAULT_MODEL_PRICING: dict[str, ModelPricing] = {
    "gemini-helium": ModelPricing(input_per_1m_usd=0.30, output_per_1m_usd=2.50),
    "gemini-4-hydrogen": ModelPricing(input_per_1m_usd=0.30, output_per_1m_usd=2.50),
    "gemini-4-neon": ModelPricing(input_per_1m_usd=1.25, output_per_1m_usd=10.00),
    "gemini-4-carbon": ModelPricing(input_per_1m_usd=2.50, output_per_1m_usd=15.00),
    "gemini-3.5-flash-lite": ModelPricing(input_per_1m_usd=0.10, output_per_1m_usd=0.40),
    "gemini-3.1-flash-lite": ModelPricing(input_per_1m_usd=0.075, output_per_1m_usd=0.30),
}


def parse_pricing_overrides_json(raw: str) -> dict[str, ModelPricing]:
    """Parse VTRON_MODEL_PRICING_JSON strictly; fail closed on NaN/Infinity/negatives."""
    try:
        loaded = json.loads(raw, parse_constant=_reject_json_constant)
    except json.JSONDecodeError as exc:
        raise ValueError(f"VTRON_MODEL_PRICING_JSON is not valid JSON: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError("VTRON_MODEL_PRICING_JSON must be a JSON object keyed by model ID.")
    out: dict[str, ModelPricing] = {}
    for model_id, entry in loaded.items():
        if not isinstance(model_id, str) or not model_id.strip():
            raise ValueError("Pricing override model ID must be a non-empty string.")
        if not isinstance(entry, dict):
            raise ValueError(f"Pricing override for {model_id!r} must be an object.")
        in_rate = entry.get("input_per_1m_usd")
        out_rate = entry.get("output_per_1m_usd")
        if (
            not isinstance(in_rate, int | float)
            or isinstance(in_rate, bool)
            or not math.isfinite(in_rate)
            or in_rate < 0
        ):
            raise ValueError(f"Invalid input_per_1m_usd for {model_id!r}.")
        if (
            not isinstance(out_rate, int | float)
            or isinstance(out_rate, bool)
            or not math.isfinite(out_rate)
            or out_rate < 0
        ):
            raise ValueError(f"Invalid output_per_1m_usd for {model_id!r}.")
        out[model_id] = ModelPricing(
            input_per_1m_usd=float(in_rate),
            output_per_1m_usd=float(out_rate),
        )
    return out


def build_pricing_registry(
    overrides: dict[str, ModelPricing] | None = None,
) -> dict[str, ModelPricing]:
    table = dict(DEFAULT_MODEL_PRICING)
    if overrides:
        table.update(overrides)
    return table


def get_model_pricing(
    model_id: str,
    *,
    registry: dict[str, ModelPricing] | None = None,
) -> ModelPricing:
    table = registry if registry is not None else DEFAULT_MODEL_PRICING
    pricing = table.get(model_id)
    if pricing is None:
        raise VtronError(
            ErrorCode.UNKNOWN_MODEL_PRICING,
            f"No pricing entry configured for model {model_id!r} (fail-closed).",
            "Configure a known model ID in VTRON_MODEL_* or set VTRON_MODEL_PRICING_JSON.",
        )
    return pricing


def compute_cost_usd(
    model_id: str,
    *,
    input_tokens: int,
    output_tokens: int,
    thought_tokens: int = 0,
    registry: dict[str, ModelPricing] | None = None,
) -> float:
    pricing = get_model_pricing(model_id, registry=registry)
    billed_output = max(0, output_tokens) + max(0, thought_tokens)
    in_cost = (max(0, input_tokens) / 1_000_000.0) * pricing.input_per_1m_usd
    out_cost = (billed_output / 1_000_000.0) * pricing.output_per_1m_usd
    return round(in_cost + out_cost, 8)
