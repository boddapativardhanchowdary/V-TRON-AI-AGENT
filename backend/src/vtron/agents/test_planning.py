"""Phase 4: AI Test Planning Agent (12-capability matrix + honest browser availability)."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from vtron.browser.engine_pool import _WINDOWS_CHROME_CANDIDATES, _WINDOWS_MSEDGE_CANDIDATES
from vtron.llm.prompt_loader import load_agent_prompt
from vtron.llm.provider import LlmProvider, LlmRequest
from vtron.schemas.enums import (
    BrowserEngine,
    EnvironmentType,
    RiskLevel,
    TestCasePriority,
    TestingCapability,
)
from vtron.schemas.wave1 import (
    ALL_12_CAPABILITIES,
    BrowserMatrixEntry,
    CapabilityMatrixEntry,
    ModulePriorityEntry,
)
from vtron.security.sanitizer import DataSanitizer


class _AiPlanEnhancement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy_summary: str = Field(min_length=10, max_length=1200)
    risk_areas: list[str] = Field(default_factory=list, max_length=12)
    assumptions: list[str] = Field(default_factory=list, max_length=12)


@dataclass(frozen=True, slots=True)
class ModuleSnapshot:
    id: str
    module_code: str
    name: str
    risk_level: RiskLevel
    page_count: int
    missing_validation_count: int


@dataclass(frozen=True, slots=True)
class BuiltTestPlan:
    title: str
    strategy_summary: str
    capabilities: dict[str, CapabilityMatrixEntry]
    browser_matrix: list[BrowserMatrixEntry]
    module_priorities: list[ModulePriorityEntry]
    risk_areas: list[str]
    assumptions: list[str]


def detect_browser_availability(
    requested_browsers: Sequence[BrowserEngine],
) -> list[BrowserMatrixEntry]:
    """Honestly inspect locally available Playwright/system browsers."""
    chromium_avail = False
    chromium_channel: str | None = None
    firefox_avail = False
    webkit_avail = False
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            try:
                if pw.chromium.executable_path and os.path.isfile(str(pw.chromium.executable_path)):
                    chromium_avail = True
                    chromium_channel = "chromium"
            except Exception:
                pass
            if not chromium_avail:
                if any(p.is_file() for p in _WINDOWS_CHROME_CANDIDATES):
                    chromium_avail = True
                    chromium_channel = "chrome"
                elif any(p.is_file() for p in _WINDOWS_MSEDGE_CANDIDATES):
                    chromium_avail = True
                    chromium_channel = "msedge"
            try:
                if pw.firefox.executable_path and os.path.isfile(str(pw.firefox.executable_path)):
                    firefox_avail = True
            except Exception:
                pass
            try:
                if pw.webkit.executable_path and os.path.isfile(str(pw.webkit.executable_path)):
                    webkit_avail = True
            except Exception:
                pass
    except Exception:
        # Fallback pure-FS check if sync_playwright cannot spin inside active event loop
        if any(p.is_file() for p in _WINDOWS_CHROME_CANDIDATES):
            chromium_avail = True
            chromium_channel = "chrome"
        elif any(p.is_file() for p in _WINDOWS_MSEDGE_CANDIDATES):
            chromium_avail = True
            chromium_channel = "msedge"

    req_set = set(requested_browsers) or {BrowserEngine.CHROMIUM}
    avail_map: dict[BrowserEngine, tuple[bool, str | None]] = {
        BrowserEngine.CHROMIUM: (chromium_avail, chromium_channel),
        BrowserEngine.FIREFOX: (firefox_avail, "firefox" if firefox_avail else None),
        BrowserEngine.WEBKIT: (webkit_avail, "webkit" if webkit_avail else None),
    }

    entries: list[BrowserMatrixEntry] = []
    for engine in (BrowserEngine.CHROMIUM, BrowserEngine.FIREFOX, BrowserEngine.WEBKIT):
        avail, chan = avail_map[engine]
        selected = engine in req_set and avail
        if engine in req_set and not avail:
            note = f"{engine.value} binary is not installed locally (unavailable)."
        elif avail:
            note = f"Available via {chan}."
        else:
            note = f"Optional engine {engine.value} not installed locally."
        entries.append(
            BrowserMatrixEntry(
                browser=engine,
                available=avail,
                selected=selected,
                channel=chan,
                note=note,
            )
        )
    return entries


def build_deterministic_test_plan(
    *,
    project_name: str,
    env_type: EnvironmentType,
    modules: Sequence[ModuleSnapshot],
    workflow_count: int,
    api_count: int,
    has_enabled_ro_db: bool,
    requested_browsers: Sequence[BrowserEngine],
    additional_requirements: str | None = None,
) -> BuiltTestPlan:
    """Build a strict, domain-agnostic 12-capability strategy matrix grounded in real data."""
    is_prod = env_type == EnvironmentType.PROD
    browser_matrix = detect_browser_availability(requested_browsers)
    selected_browsers = [b.browser.value for b in browser_matrix if b.selected]
    has_forms_or_gaps = any(m.missing_validation_count > 0 for m in modules)

    capabilities: dict[str, CapabilityMatrixEntry] = {}
    for cap in ALL_12_CAPABILITIES:
        if cap == TestingCapability.DATABASE:
            if has_enabled_ro_db:
                capabilities[cap.value] = CapabilityMatrixEntry(
                    included=True,
                    rationale="Enabled read-only db_connections record verified for project.",
                )
            else:
                capabilities[cap.value] = CapabilityMatrixEntry(
                    included=False,
                    rationale="No enabled read-only test DB connection configured.",
                )
        elif cap == TestingCapability.API:
            capabilities[cap.value] = CapabilityMatrixEntry(
                included=api_count > 0,
                rationale=(
                    f"{api_count} API endpoint(s) discovered during exploration; "
                    + ("read-only GET/HEAD checks on prod." if is_prod else "pinned httpx checks.")
                    if api_count > 0
                    else "No API endpoints observed during exploration."
                ),
            )
        elif cap == TestingCapability.CROSS_BROWSER:
            capabilities[cap.value] = CapabilityMatrixEntry(
                included=len(selected_browsers) > 1,
                rationale=(
                    f"Executing across {len(selected_browsers)} available browsers: "
                    f"{', '.join(selected_browsers)}."
                    if len(selected_browsers) > 1
                    else "Only one browser engine selected/available locally; "
                    "Firefox/WebKit reported unavailable until installed."
                ),
            )
        elif cap == TestingCapability.NEGATIVE:
            capabilities[cap.value] = CapabilityMatrixEntry(
                included=not is_prod,
                rationale=(
                    "Excluded mutating negative payloads on read-only prod environment."
                    if is_prod
                    else "Covers invalid inputs, validation errors, and unauthorized states."
                ),
            )
        elif cap == TestingCapability.BOUNDARY_VALUE:
            capabilities[cap.value] = CapabilityMatrixEntry(
                included=not is_prod,
                rationale=(
                    "Restricted on prod to avoid mutating boundary submissions."
                    if is_prod
                    else (
                        "Covers min/max lengths, numeric bounds, and missing HTML validation hints."
                        if has_forms_or_gaps
                        else "Covers pagination, query, and input boundary cases."
                    )
                ),
            )
        elif cap == TestingCapability.INTEGRATION:
            capabilities[cap.value] = CapabilityMatrixEntry(
                included=not is_prod and (workflow_count > 0 or api_count > 0),
                rationale=(
                    "Restricted mutating workflow integration checks on prod."
                    if is_prod
                    else (
                        f"Validates {workflow_count} multi-page workflow(s) "
                        f"and {api_count} API(s)."
                    )
                ),
            )
        elif cap == TestingCapability.REGRESSION:
            capabilities[cap.value] = CapabilityMatrixEntry(
                included=True,
                rationale="Core smoke checks flagged for ongoing snapshot-diff regression runs.",
            )
        elif cap == TestingCapability.EXPLORATORY:
            capabilities[cap.value] = CapabilityMatrixEntry(
                included=True,
                rationale=(
                    "Bounded read-only navigation & anomaly inspection across mapped modules."
                ),
            )
        else:
            capabilities[cap.value] = CapabilityMatrixEntry(
                included=True,
                rationale=f"Applicable to {len(modules)} discovered module(s) on {env_type.value}.",
            )

    prio_map: dict[RiskLevel, tuple[TestCasePriority, int]] = {
        RiskLevel.CRITICAL: (TestCasePriority.P1, 8),
        RiskLevel.HIGH: (TestCasePriority.P1, 6),
        RiskLevel.MEDIUM: (TestCasePriority.P2, 4),
        RiskLevel.LOW: (TestCasePriority.P3, 3),
    }
    module_priorities: list[ModulePriorityEntry] = []
    for mod in modules:
        prio, count = prio_map[mod.risk_level]
        focus: list[str] = ["functional", "ui"]
        if mod.missing_validation_count > 0 and not is_prod:
            focus.append("missing_validation")
        if api_count > 0:
            focus.append("api")
        if mod.risk_level == RiskLevel.CRITICAL:
            focus.append("auth_and_access")
        module_priorities.append(
            ModulePriorityEntry(
                module_id=mod.id,
                module_code=mod.module_code,
                priority=prio,
                target_case_count=count,
                focus_areas=focus,
            )
        )

    risk_areas = [
        f"Module {m.module_code} ({m.risk_level.value}): "
        f"{m.missing_validation_count} input(s) missing explicit validation hints."
        for m in modules
        if m.risk_level in {RiskLevel.CRITICAL, RiskLevel.HIGH} or m.missing_validation_count > 0
    ][:10]
    if is_prod:
        risk_areas.insert(
            0, "Production environment: strictly read-only policy enforced (no mutating actions)."
        )

    assumptions = [
        f"Plan grounded strictly in {len(modules)} observed module(s) "
        f"and {workflow_count} workflow(s).",
        "Human review & approval required before any generated test case executes.",
    ]
    if not has_enabled_ro_db:
        assumptions.append("Database assertions excluded until an enabled RO DB is registered.")
    if additional_requirements and additional_requirements.strip():
        assumptions.append("Operator additional requirements considered in scope.")

    strategy_summary = (
        f"Risk-based test plan for {project_name} ({env_type.value}) covering "
        f"{sum(1 for c in capabilities.values() if c.included)}/12 capabilities across "
        f"{len(modules)} discovered module(s) and {workflow_count} workflow(s)."
    )
    return BuiltTestPlan(
        title=f"{project_name} — {env_type.value.upper()} Test Plan",
        strategy_summary=strategy_summary,
        capabilities=capabilities,
        browser_matrix=browser_matrix,
        module_priorities=module_priorities,
        risk_areas=risk_areas,
        assumptions=assumptions,
    )


async def enhance_plan_with_llm(
    *,
    base_plan: BuiltTestPlan,
    modules: Sequence[ModuleSnapshot],
    llm_provider: LlmProvider,
    prompts_dir: Path,
    project_id: str,
    sanitizer: DataSanitizer,
) -> BuiltTestPlan:
    """Optionally enrich strategy prose via LlmProvider (keeps code-computed matrix intact!)."""
    prompt = load_agent_prompt(prompts_dir, "test-planning.md", agent_id="test_planning_agent")
    summary_payload = json.dumps(
        {
            "modules": [
                {
                    "code": m.module_code,
                    "name": m.name,
                    "risk": m.risk_level.value,
                    "missing_validations": m.missing_validation_count,
                }
                for m in modules
            ],
            "capabilities": {k: v.included for k, v in base_plan.capabilities.items()},
        },
        separators=(",", ":"),
    )
    _, fenced = sanitizer.fence_untrusted(summary_payload, source="map", item_id=project_id)
    response = await llm_provider.generate(
        LlmRequest(
            agent_id="test_planning_agent",
            prompt_version=prompt.version,
            model_tier="reasoning",
            system_instruction=prompt.system_instruction,
            user_input=(
                "Provide concise strategy_summary, risk_areas, and assumptions JSON "
                "grounded strictly in the module summary below:\n" + fenced
            ),
            response_schema=_AiPlanEnhancement.model_json_schema(),
            max_output_tokens=1024,
            project_id=project_id,
        )
    )
    parsed = _AiPlanEnhancement.model_validate_json(response.text)
    return BuiltTestPlan(
        title=base_plan.title,
        strategy_summary=parsed.strategy_summary,
        capabilities=base_plan.capabilities,  # Never let LLM override code safety matrix!
        browser_matrix=base_plan.browser_matrix,
        module_priorities=base_plan.module_priorities,
        risk_areas=parsed.risk_areas or base_plan.risk_areas,
        assumptions=parsed.assumptions or base_plan.assumptions,
    )
