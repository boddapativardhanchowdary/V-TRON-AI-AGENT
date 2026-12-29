"""LlmProvider Protocol and shared request/response types."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

ModelTier = Literal["reasoning", "fast", "vision"]


@dataclass(frozen=True, slots=True)
class TokenUsage:
    input_tokens: int
    output_tokens: int
    cost_usd: float


@dataclass(frozen=True, slots=True)
class LlmRequest:
    agent_id: str
    prompt_version: str
    model_tier: ModelTier
    system_instruction: str
    user_input: str
    response_schema: dict[str, Any] | None = None
    tool_names: tuple[str, ...] = ()
    image_sha256s: tuple[str, ...] = ()
    max_output_tokens: int = 2048
    metadata: dict[str, str] = field(default_factory=dict)
    project_id: str | None = None
    run_id: str | None = None
    max_run_cost_usd: float | None = None


@dataclass(frozen=True, slots=True)
class LlmResponse:
    text: str
    model_name: str
    usage: TokenUsage
    mode: Literal["gemini", "mock_replay"]
    request_key: str | None = None


class LlmProvider(Protocol):
    """Provider interface allowing clean offline mock/replay testing and future model swaps."""

    async def generate(self, request: LlmRequest) -> LlmResponse: ...
