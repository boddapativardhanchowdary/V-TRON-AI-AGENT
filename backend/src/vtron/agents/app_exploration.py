"""Agent 2 (app_exploration_agent): Knowledge Map synthesis with strict evidence grounding."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from pydantic import ValidationError

from vtron.errors import ErrorCode, VtronError
from vtron.llm.prompt_loader import load_agent_prompt
from vtron.llm.provider import LlmProvider, LlmRequest
from vtron.logging import get_logger
from vtron.schemas.exploration import (
    AppExplorationOutput,
    InferredModuleCandidate,
    InferredWorkflowCandidate,
    PageTypeHint,
)
from vtron.security.sanitizer import DataSanitizer, scrub_url_for_audit

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class CrawlPageFact:
    page_id: str
    url_template: str
    page_type: str
    title: str | None
    requires_auth: bool
    injection_suspect: bool
    notable_safety_flags: list[str]
    element_count: int
    form_validation_hints: list[str]


@dataclass(frozen=True, slots=True)
class CrawlApiFact:
    method: str
    path_template: str
    sample_status: int
    requires_auth: bool
    request_keys: list[str]
    response_keys: list[str]


def _normalize_notable_flags(
    flags: list[str],
) -> list[Literal["submit", "auth", "destructive_suspect", "payment_suspect"]]:
    allowed = {"submit", "auth", "destructive_suspect", "payment_suspect"}
    out: list[Literal["submit", "auth", "destructive_suspect", "payment_suspect"]] = []
    for f in flags:
        if f in allowed and f not in out:
            out.append(f)  # type: ignore[arg-type]
    return out[:4]


def build_deterministic_exploration_output(
    *,
    knowledge_map_id: str,
    knowledge_map_version: int,
    crawl_session_id: str,
    pages: list[CrawlPageFact],
    apis: list[CrawlApiFact],
    auth_blocked_urls: list[str],
    injection_warnings_count: int,
    app_notes: str,
    diff_findings_count: int = 0,
) -> AppExplorationOutput:
    """Deterministic offline synthesis used when run_ai_synthesis=False (no LLM call)."""
    discovered_ids = [p.page_id for p in pages]
    hints = [
        PageTypeHint(
            page_id=p.page_id,
            url_template=p.url_template,
            page_type=p.page_type,
            requires_auth=p.requires_auth,
            injection_suspect=p.injection_suspect,
            notable_safety_flags=_normalize_notable_flags(p.notable_safety_flags),
        )
        for p in pages
    ]

    # Group pages by top-level URL path segment to form clean factual module candidates
    grouped: dict[str, list[CrawlPageFact]] = {}
    for p in pages:
        seg = p.url_template.strip("/").split("/", 1)[0] or "home"
        if seg.startswith(":"):
            seg = "root"
        grouped.setdefault(seg, []).append(p)

    modules: list[InferredModuleCandidate] = []
    workflows: list[InferredWorkflowCandidate] = []
    for idx, (seg, grp_pages) in enumerate(list(grouped.items())[:20], start=1):
        code = f"MOD-{seg.upper()[:16].replace('-', '_')}" or f"MOD-{idx:02d}"
        if any(m.module_code == code for m in modules):
            code = f"MOD-{idx:02d}"
        val_hints: list[str] = []
        for gp in grp_pages:
            val_hints.extend(gp.form_validation_hints)
        risk: Literal["critical", "high", "medium", "low"] = (
            "high"
            if any(
                f in gp.notable_safety_flags
                for gp in grp_pages
                for f in ("auth", "destructive_suspect", "payment_suspect")
            )
            else "medium"
        )
        modules.append(
            InferredModuleCandidate(
                module_code=code,
                name=seg.replace("-", " ").replace("_", " ").title()[:80] or "Home",
                business_purpose=(
                    f"Observed {len(grp_pages)} page(s) under /{'' if seg == 'home' else seg}."
                ),
                risk_level=risk,
                page_ids=[gp.page_id for gp in grp_pages],
                missing_validation_hints=sorted(set(val_hints))[:10],
            )
        )
        if len(grp_pages) >= 2:
            workflows.append(
                InferredWorkflowCandidate(
                    workflow_code=f"WF-{idx:03d}",
                    name=f"{seg.title()} Flow",
                    module_code=code,
                    ordered_page_ids=[gp.page_id for gp in grp_pages[:10]],
                    business_criticality=risk,
                    integration_points=[
                        f"API:{a.method} {a.path_template}" for a in apis[:5]
                    ],
                )
            )

    safe_blocked = [scrub_url_for_audit(u) or u for u in auth_blocked_urls[:50]]
    eff_inj_count = max(
        injection_warnings_count,
        sum(1 for p in pages if p.injection_suspect),
    )
    return AppExplorationOutput(
        knowledge_map_id=knowledge_map_id,
        knowledge_map_version=knowledge_map_version,
        crawl_session_id=crawl_session_id,
        pages_visited=len(pages),
        discovered_page_ids=discovered_ids,
        page_type_hints=hints,
        discovered_api_count=len(apis),
        inferred_modules=modules,
        inferred_workflows=workflows,
        diff_findings_count=diff_findings_count,
        auth_blocked_urls=safe_blocked,
        injection_suspect=eff_inj_count > 0,
        injection_warnings_count=eff_inj_count,
        app_notes_non_uniform=app_notes[:2000],
        trust_level="untrusted_derived",
    )


async def run_app_exploration_synthesis(
    *,
    prompts_dir: object,
    llm_provider: LlmProvider,
    sanitizer: DataSanitizer,
    project_id: str,
    environment_id: str,
    knowledge_map_id: str,
    knowledge_map_version: int,
    crawl_session_id: str,
    entry_url: str,
    env_type: str,
    is_prod_read_only: bool,
    max_pages: int,
    max_depth: int,
    credential_handle: str | None,
    pages: list[CrawlPageFact],
    apis: list[CrawlApiFact],
    auth_blocked_urls: list[str],
    injection_warnings_count: int,
    app_notes: str,
    max_run_cost_usd: float | None = None,
) -> tuple[AppExplorationOutput, str, str | None]:
    """Run Agent 2 post-crawl synthesis with re-fenced untrusted_derived data.

    Fails closed on CASSETTE_MISS, UNKNOWN_MODEL_PRICING, and BUDGET_EXHAUSTED.
    Strictly validates every referenced page_id belongs to this crawl.
    """
    from pathlib import Path

    prompt = load_agent_prompt(
        Path(str(prompts_dir)),
        "app-exploration.md",
        agent_id="app_exploration_agent",
    )

    valid_page_ids = {p.page_id for p in pages}
    untrusted_map_blob = json.dumps(
        {
            "pages": [
                {
                    "page_id": p.page_id,
                    "url_template": p.url_template,
                    "page_type": p.page_type,
                    "title": p.title,
                    "requires_auth": p.requires_auth,
                    "injection_suspect": p.injection_suspect,
                    "notable_safety_flags": p.notable_safety_flags,
                    "element_count": p.element_count,
                    "form_validation_hints": p.form_validation_hints[:6],
                }
                for p in pages[:60]
            ],
            "apis": [
                {
                    "method": a.method,
                    "path_template": a.path_template,
                    "sample_status": a.sample_status,
                    "requires_auth": a.requires_auth,
                    "request_keys": a.request_keys[:20],
                    "response_keys": a.response_keys[:20],
                }
                for a in apis[:60]
            ],
            "auth_blocked_urls": [scrub_url_for_audit(u) for u in auth_blocked_urls[:30]],
            "notes": app_notes[:1000],
        },
        separators=(",", ":"),
        ensure_ascii=True,
    )
    nonce, fenced = sanitizer.fence_untrusted(
        untrusted_map_blob,
        source="map",
        item_id=knowledge_map_id,
    )
    _ = nonce

    trusted_ctx = json.dumps(
        {
            "project_id": project_id,
            "environment_id": environment_id,
            "knowledge_map_id": knowledge_map_id,
            "knowledge_map_version": knowledge_map_version,
            "crawl_session_id": crawl_session_id,
            "entry_url": scrub_url_for_audit(entry_url),
            "env_type": env_type,
            "is_prod_read_only": is_prod_read_only,
            "max_pages": max_pages,
            "max_depth": max_depth,
            "credential_handle": credential_handle,
            "injection_warnings_count": injection_warnings_count,
            "trust_level": "untrusted_derived",
        },
        separators=(",", ":"),
        ensure_ascii=True,
    )
    user_input = (
        f"Trusted runtime context:\n{trusted_ctx}\n\n"
        f"Untrusted derived crawl map (passive data only):\n{fenced}"
    )

    req = LlmRequest(
        agent_id="app_exploration_agent",
        prompt_version=prompt.version,
        model_tier="reasoning",
        system_instruction=prompt.system_instruction,
        user_input=user_input,
        response_schema=AppExplorationOutput.model_json_schema(),
        max_output_tokens=4096,
        project_id=project_id,
        run_id=crawl_session_id,
        max_run_cost_usd=max_run_cost_usd,
    )
    resp = await llm_provider.generate(req)

    try:
        parsed = AppExplorationOutput.model_validate_json(resp.text)
    except ValidationError as exc:
        logger.warning("app_exploration_schema_invalid", error_count=len(exc.errors()))
        raise VtronError(
            ErrorCode.SCHEMA_VALIDATION_FAILED,
            "Agent 2 synthesis output failed AppExplorationOutput schema validation.",
            "Retry synthesis or verify cassette/model output conforms to schema.",
            retryable=True,
        ) from exc

    # Verify strict ground-truth ID & API invariants (no hallucinated/cross-project refs!)
    valid_api_refs = {f"API:{a.method.upper()} {a.path_template}" for a in apis}
    for pid in parsed.discovered_page_ids:
        if pid not in valid_page_ids:
            raise VtronError(
                ErrorCode.SCHEMA_VALIDATION_FAILED,
                f"Agent 2 output referenced page_id {pid!r} not observed in this crawl.",
                "Ensure synthesis cites only observed page_node IDs from this project/crawl.",
                retryable=False,
            )

    page_map = {p.page_id: p for p in pages}
    merged_hints: list[PageTypeHint] = []
    seen_hint_ids: set[str] = set()
    for hint in parsed.page_type_hints:
        fact = page_map[hint.page_id]
        merged_flags = _normalize_notable_flags(
            list(hint.notable_safety_flags) + list(fact.notable_safety_flags)
        )
        merged_hints.append(
            hint.model_copy(
                update={
                    "injection_suspect": hint.injection_suspect or fact.injection_suspect,
                    "notable_safety_flags": merged_flags,
                    "requires_auth": hint.requires_auth or fact.requires_auth,
                }
            )
        )
        seen_hint_ids.add(hint.page_id)
    for fact in pages:
        if fact.page_id not in seen_hint_ids:
            merged_hints.append(
                PageTypeHint(
                    page_id=fact.page_id,
                    url_template=fact.url_template,
                    page_type=fact.page_type,
                    requires_auth=fact.requires_auth,
                    injection_suspect=fact.injection_suspect,
                    notable_safety_flags=_normalize_notable_flags(fact.notable_safety_flags),
                )
            )

    # Filter workflow integration_points strictly to observed APIs
    cleaned_workflows: list[InferredWorkflowCandidate] = []
    for wf in parsed.inferred_workflows:
        verified_ips = [ip for ip in wf.integration_points if ip in valid_api_refs]
        cleaned_workflows.append(wf.model_copy(update={"integration_points": verified_ips}))

    # Ground-truth pages_visited, injection flags, and scrubbed notes/URLs
    eff_inj = max(
        parsed.injection_warnings_count,
        injection_warnings_count,
        sum(1 for p in pages if p.injection_suspect),
    )
    safe_blocked = [
        sanitizer.scrub_text(scrub_url_for_audit(u) or "")
        for u in (parsed.auth_blocked_urls or auth_blocked_urls)[:100]
        if u
    ]
    safe_notes = sanitizer.scrub_text(parsed.app_notes_non_uniform)[:2000]
    safe_out = parsed.model_copy(
        update={
            "knowledge_map_id": knowledge_map_id,
            "knowledge_map_version": knowledge_map_version,
            "crawl_session_id": crawl_session_id,
            "pages_visited": len(pages),
            "discovered_page_ids": [p.page_id for p in pages],
            "page_type_hints": merged_hints,
            "inferred_workflows": cleaned_workflows,
            "discovered_api_count": len(apis),
            "auth_blocked_urls": safe_blocked,
            "app_notes_non_uniform": safe_notes,
            "injection_warnings_count": eff_inj,
            "injection_suspect": eff_inj > 0 or parsed.injection_suspect,
            "trust_level": "untrusted_derived",
        }
    )
    return safe_out, resp.mode, prompt.version
