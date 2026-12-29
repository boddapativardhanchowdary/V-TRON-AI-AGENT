"""Phase 9: Reporting Agent (optional narrative rationale only; never overrides verdict)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from vtron.llm.prompt_loader import load_agent_prompt
from vtron.llm.provider import LlmProvider, LlmRequest
from vtron.security.sanitizer import DataSanitizer


class _NarrativeOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    narrative_rationale: str = Field(min_length=10, max_length=1200)


async def generate_optional_narrative(
    *,
    bundle: dict[str, Any],
    llm_provider: LlmProvider,
    prompts_dir: Path,
    project_id: str,
    sanitizer: DataSanitizer,
) -> str:
    """Optionally draft narrative rationale from verified metrics (never alters score/verdict)."""
    prompt = load_agent_prompt(prompts_dir, "reporting.md", agent_id="reporting_agent")
    facts = json.dumps(
        {
            "verdict": bundle["s16_quality_verdict"]["readiness_verdict"],
            "score_0_100": bundle["s16_quality_verdict"]["score_0_100"],
            "total_cases": bundle["s07_execution_summary"]["total_cases"],
            "passed": bundle["s07_execution_summary"]["passed_count"],
            "failed": bundle["s07_execution_summary"]["failed_count"],
            "bugs": bundle["s11_defect_summary"]["total_bugs"],
        },
        separators=(",", ":"),
    )
    _, fenced = sanitizer.fence_untrusted(facts, source="history", item_id=project_id)
    res = await llm_provider.generate(
        LlmRequest(
            agent_id="reporting_agent",
            prompt_version=prompt.version,
            model_tier="reasoning",
            system_instruction=prompt.system_instruction,
            user_input=(
                "Write a concise narrative_rationale JSON explaining the code-computed verdict "
                "without changing any count, score, or verdict:\n" + fenced
            ),
            response_schema=_NarrativeOutput.model_json_schema(),
            max_output_tokens=512,
            project_id=project_id,
        )
    )
    return _NarrativeOutput.model_validate_json(res.text).narrative_rationale
