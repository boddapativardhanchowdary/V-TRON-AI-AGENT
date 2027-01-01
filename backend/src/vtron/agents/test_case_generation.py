"""Phase 5: Test Case Generation Agent + canonical dedup_hash + Jaccard duplicate detector."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

from vtron.schemas.enums import TestCasePriority, TestingCapability
from vtron.schemas.wave1 import AssertionSpec, TestStepSpec

_NORM_RE = re.compile(r"[^a-z0-9\s]+")
_WS_RE = re.compile(r"\s+")
JACCARD_DUPLICATE_THRESHOLD = 0.85


def normalize_dedup_text(value: str) -> str:
    """Lowercase, strip punctuation/trailing slashes, collapse whitespace."""
    cleaned = value.strip().rstrip("/").lower()
    cleaned = _NORM_RE.sub(" ", cleaned)
    return _WS_RE.sub(" ", cleaned).strip()


def compute_dedup_hash(
    *,
    module_code: str,
    scenario_title: str,
    preconditions: str,
    steps: Sequence[TestStepSpec],
    capability_tags: Sequence[str],
) -> str:
    """Canonical SHA-256 dedup_hash matching docs/functional-modules.md §2 Table #15."""
    canonical = [
        normalize_dedup_text(module_code),
        normalize_dedup_text(scenario_title),
        normalize_dedup_text(preconditions),
        [
            [
                s.action,
                normalize_dedup_text(s.target_hint),
                s.assertion_spec.type if s.assertion_spec else None,
                normalize_dedup_text(s.assertion_spec.expected if s.assertion_spec else ""),
            ]
            for s in steps
        ],
        sorted(normalize_dedup_text(tag) for tag in capability_tags),
    ]
    payload = json.dumps(canonical, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def token_jaccard_similarity(a: str, b: str) -> float:
    ta = set(normalize_dedup_text(a).split())
    tb = set(normalize_dedup_text(b).split())
    if not ta and not tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


@dataclass(frozen=True, slots=True)
class CandidateTestCase:
    module_id: str
    module_code: str
    workflow_id: str | None
    scenario_title: str
    description: str
    preconditions: str
    steps: list[TestStepSpec]
    test_data: dict[str, object]
    expected_result: str
    capability_tags: list[str]
    priority: TestCasePriority
    is_regression_core: bool


@dataclass(frozen=True, slots=True)
class GroundedPageInput:
    id: str
    url_raw: str
    url_template: str
    page_type: str
    title: str | None
    requires_auth: bool
    visible_heading: str | None = None
    injection_suspect: bool = False


@dataclass(frozen=True, slots=True)
class GroundedElementInput:
    id: str
    page_node_id: str
    element_ref: str
    tag: str
    element_kind: str
    accessible_name: str
    input_type: str | None
    is_required: bool
    safety_flag: str
    locator_candidates: list[dict[str, str]] | None = None


_OPTIONAL_VALIDATION_TOKENS: tuple[str, ...] = (
    "search",
    "filter",
    "keyword",
    "query",
    "sort",
    "note",
    "notes",
    "comment",
    "memo",
    "coupon",
    "promo",
)


def _best_css_selector(el: GroundedElementInput) -> str | None:
    """Return a real verified CSS selector from locator_candidates (never guess name=label!)."""
    cands = el.locator_candidates or []
    for strat in ("test_id", "css"):
        for c in cands:
            if c.get("strategy") == strat and c.get("value"):
                return c["value"]
    return None


def _is_validation_worthy_input(el: GroundedElementInput) -> bool:
    if el.element_kind not in {"input", "textarea"}:
        return False
    in_type = (el.input_type or "").lower()
    if in_type in {"hidden", "submit", "button", "password", "search", "checkbox", "radio"}:
        return False
    if el.safety_flag in {"destructive_suspect", "payment_suspect"}:
        return False
    name_l = el.accessible_name.lower()
    if any(tok in name_l for tok in _OPTIONAL_VALIDATION_TOKENS):
        return False
    return True


@dataclass(frozen=True, slots=True)
class GroundedApiInput:
    method: str
    path_template: str
    sample_status: int


def generate_grounded_cases_for_module(
    *,
    module_id: str,
    module_code: str,
    module_name: str,
    workflow_id: str | None,
    pages: Sequence[GroundedPageInput],
    elements: Sequence[GroundedElementInput],
    apis: Sequence[GroundedApiInput],
    is_prod_read_only: bool,
    max_cases: int = 12,
) -> list[CandidateTestCase]:
    """Generate comprehensive, executable 12-field cases grounded strictly in real app nodes."""
    cases: list[CandidateTestCase] = []
    if not pages:
        return cases

    primary_page = pages[0]
    url = primary_page.url_raw
    # Ground assertions ONLY in real observed page text (heading/title) — NEVER synthetic
    # module_name like "Home & Landing"!
    real_page_anchor: str | None = None
    if not primary_page.injection_suspect:
        for cand_text in (primary_page.visible_heading, primary_page.title):
            if cand_text and len(cand_text.strip()) >= 3:
                real_page_anchor = cand_text.strip()[:60]
                break
    elements_by_page: dict[str, list[GroundedElementInput]] = {}
    for el in elements:
        elements_by_page.setdefault(el.page_node_id, []).append(el)

    # 1. Functional + Positive + Regression Core: Primary page loads & real heading/title visible
    primary_steps: list[TestStepSpec] = [
        TestStepSpec(step_no=1, action="navigate", target_hint=url),
    ]
    if real_page_anchor is not None:
        primary_steps.append(
            TestStepSpec(
                step_no=2,
                action="assert",
                target_hint=url,
                assertion_spec=AssertionSpec(type="text_contains", expected=real_page_anchor),
            )
        )
        primary_steps.append(
            TestStepSpec(
                step_no=3,
                action="assert",
                target_hint="images",
                assertion_spec=AssertionSpec(type="broken_images", expected="0"),
            )
        )
        primary_expected = (
            f"Page {primary_page.url_template} displays observed text '{real_page_anchor}' "
            "with 0 broken images."
        )
    else:
        primary_steps.append(
            TestStepSpec(
                step_no=2,
                action="assert",
                target_hint="images",
                assertion_spec=AssertionSpec(type="broken_images", expected="0"),
            )
        )
        primary_steps.append(
            TestStepSpec(
                step_no=3,
                action="assert",
                target_hint="body",
                assertion_spec=AssertionSpec(type="overflow_x", expected="false"),
            )
        )
        primary_expected = (
            f"Page {primary_page.url_template} loads cleanly with 0 broken images and no overflow."
        )
    cases.append(
        CandidateTestCase(
            module_id=module_id,
            module_code=module_code,
            workflow_id=workflow_id,
            scenario_title=f"{module_name}: load primary page cleanly",
            description=(
                f"Verify that navigating to {primary_page.url_template} renders HTTP 2xx "
                "with visible heading/content and zero missing layout."
            ),
            preconditions=(
                "Valid authenticated session."
                if primary_page.requires_auth
                else "Target environment is reachable."
            ),
            steps=primary_steps,
            test_data={"url": url},
            expected_result=primary_expected,
            capability_tags=[
                TestingCapability.FUNCTIONAL.value,
                TestingCapability.POSITIVE.value,
                TestingCapability.UI.value,
                TestingCapability.REGRESSION.value,
            ],
            priority=TestCasePriority.P1,
            is_regression_core=True,
        )
    )

    # 2. UI & Usability: Responsive layout / no horizontal overflow
    cases.append(
        CandidateTestCase(
            module_id=module_id,
            module_code=module_code,
            workflow_id=workflow_id,
            scenario_title=f"{module_name}: verify no horizontal overflow and image integrity",
            description=(
                f"Check desktop viewport layout on {primary_page.url_template} for horizontal "
                "scrollbars and broken images."
            ),
            preconditions="Target environment is reachable.",
            steps=[
                TestStepSpec(step_no=1, action="navigate", target_hint=url),
                TestStepSpec(
                    step_no=2,
                    action="assert",
                    target_hint="body",
                    assertion_spec=AssertionSpec(type="overflow_x", expected="false"),
                ),
            ],
            test_data={"viewport": "1280x720"},
            expected_result="Zero horizontal overflow detected at 1280x720 viewport.",
            capability_tags=[
                TestingCapability.UI.value,
                TestingCapability.USABILITY.value,
            ],
            priority=TestCasePriority.P2,
            is_regression_core=False,
        )
    )

    # 3. Navigation & Exploratory: Traverse secondary pages discovered in this module
    if len(pages) > 1:
        second = pages[1]
        cases.append(
            CandidateTestCase(
                module_id=module_id,
                module_code=module_code,
                workflow_id=workflow_id,
                scenario_title=f"{module_name}: navigate to secondary route {second.url_template}",
                description=(
                    f"Verify navigation transitions from {primary_page.url_template} to "
                    f"{second.url_template} without errors."
                ),
                preconditions="Target environment is reachable.",
                steps=[
                    TestStepSpec(step_no=1, action="navigate", target_hint=url),
                    TestStepSpec(step_no=2, action="navigate", target_hint=second.url_raw),
                    TestStepSpec(
                        step_no=3,
                        action="assert",
                        target_hint=second.url_raw,
                        assertion_spec=AssertionSpec(
                            type="url_matches",
                            expected=re.escape(second.url_template.split(":")[0]),
                        ),
                    ),
                ],
                test_data={"target_url": second.url_raw},
                expected_result=f"Browser navigates cleanly to {second.url_template}.",
                capability_tags=[
                    TestingCapability.FUNCTIONAL.value,
                    TestingCapability.EXPLORATORY.value,
                    TestingCapability.INTEGRATION.value,
                ],
                priority=TestCasePriority.P2,
                is_regression_core=False,
            )
        )

    # 4. Negative & Boundary Value cases for validation-worthy inputs with REAL selectors (non-prod)
    if not is_prod_read_only:
        form_inputs = [
            el
            for el in elements
            if _is_validation_worthy_input(el) and _best_css_selector(el) is not None
        ]
        # Prefer required/email inputs first for high-signal validation coverage
        form_inputs.sort(
            key=lambda e: (
                not e.is_required,
                (e.input_type or "").lower() != "email",
                "email" not in e.accessible_name.lower(),
            )
        )
        if form_inputs:
            inp = form_inputs[0]
            inp_page = next((p for p in pages if p.id == inp.page_node_id), primary_page)
            hint_label = inp.accessible_name or inp.element_ref
            real_selector = _best_css_selector(inp)
            assert real_selector is not None
            # Negative empty submission (only when required/email so optional fields don't FP!)
            if inp.is_required or (inp.input_type or "").lower() == "email" or (
                "email" in hint_label.lower()
            ):
                cases.append(
                    CandidateTestCase(
                        module_id=module_id,
                        module_code=module_code,
                        workflow_id=workflow_id,
                        scenario_title=(
                            f"{module_name}: negative validation on empty '{hint_label}'"
                        ),
                        description=(
                            f"Verify input '{hint_label}' ({real_selector}) on "
                            f"{inp_page.url_template} exposes or enforces validation."
                        ),
                        preconditions="Target page loaded.",
                        steps=[
                            TestStepSpec(
                                step_no=1, action="navigate", target_hint=inp_page.url_raw
                            ),
                            TestStepSpec(
                                step_no=2,
                                action="assert",
                                target_hint=real_selector,
                                assertion_spec=AssertionSpec(
                                    type="input_validation",
                                    selector=real_selector,
                                    expected="required",
                                ),
                            ),
                        ],
                        test_data={"field": hint_label, "selector": real_selector, "value": ""},
                        expected_result="Required/validation attribute or constraint is enforced.",
                        capability_tags=[
                            TestingCapability.NEGATIVE.value,
                            TestingCapability.FUNCTIONAL.value,
                        ],
                        priority=TestCasePriority.P2,
                        is_regression_core=False,
                    )
                )
            # Boundary value check using real verified CSS selector
            cases.append(
                CandidateTestCase(
                    module_id=module_id,
                    module_code=module_code,
                    workflow_id=workflow_id,
                    scenario_title=f"{module_name}: boundary value input check on '{hint_label}'",
                    description=(
                        f"Fill oversized/boundary input into '{hint_label}' ({real_selector}) on "
                        f"{inp_page.url_template} and confirm page remains responsive."
                    ),
                    preconditions="Target page loaded.",
                    steps=[
                        TestStepSpec(step_no=1, action="navigate", target_hint=inp_page.url_raw),
                        TestStepSpec(
                            step_no=2,
                            action="fill",
                            target_hint=real_selector,
                            input_data_ref="A" * 200,
                        ),
                        TestStepSpec(
                            step_no=3,
                            action="assert",
                            target_hint=inp_page.url_raw,
                            assertion_spec=AssertionSpec(
                                type="overflow_x", expected="false"
                            ),
                        ),
                    ],
                    test_data={"field": hint_label, "selector": real_selector, "boundary_len": 200},
                    expected_result=(
                        "Boundary text does not break layout or trigger unhandled crash."
                    ),
                    capability_tags=[
                        TestingCapability.BOUNDARY_VALUE.value,
                        TestingCapability.NEGATIVE.value,
                    ],
                    priority=TestCasePriority.P3,
                    is_regression_core=False,
                )
            )

    # 5. API cases when GET API endpoints were discovered for this module
    for api in [a for a in apis if a.method == "GET"][:3]:
        cases.append(
            CandidateTestCase(
                module_id=module_id,
                module_code=module_code,
                workflow_id=workflow_id,
                scenario_title=f"{module_name}: API {api.method} {api.path_template} health",
                description=(
                    f"Call read-only API endpoint {api.method} {api.path_template} via pinned "
                    "httpx client and assert expected status code."
                ),
                preconditions="Target API reachable on registered origin.",
                steps=[
                    TestStepSpec(
                        step_no=1,
                        action="api_request",
                        target_hint=api.path_template,
                        http_method="GET",
                        assertion_spec=AssertionSpec(
                            type="http_status",
                            status_min=200,
                            status_max=299,
                            expected=str(api.sample_status),
                        ),
                    )
                ],
                test_data={"method": "GET", "path": api.path_template},
                expected_result=f"GET {api.path_template} returns HTTP 2xx.",
                capability_tags=[
                    TestingCapability.API.value,
                    TestingCapability.INTEGRATION.value,
                    TestingCapability.POSITIVE.value,
                ],
                priority=TestCasePriority.P1,
                is_regression_core=True,
            )
        )

    # 6. Error handling check on non-existent dynamic route (safe read-only GET)
    cases.append(
        CandidateTestCase(
            module_id=module_id,
            module_code=module_code,
            workflow_id=workflow_id,
            scenario_title=f"{module_name}: graceful error handling on invalid route",
            description=(
                f"Request an unknown child path under {primary_page.url_template} and confirm "
                "graceful 4xx/redirect response rather than unhandled 500."
            ),
            preconditions="Target environment is reachable.",
            steps=[
                TestStepSpec(
                    step_no=1,
                    action="api_request",
                    target_hint=primary_page.url_raw.rstrip("/") + "/__vtron_nonexistent_check__",
                    http_method="GET",
                    assertion_spec=AssertionSpec(
                        type="http_status", status_min=200, status_max=499, expected="<500"
                    ),
                )
            ],
            test_data={"expected_max_status": 499},
            expected_result="Server responds gracefully without HTTP 5xx (status 200-499).",
            capability_tags=[
                TestingCapability.NEGATIVE.value,
                TestingCapability.EXPLORATORY.value,
            ],
            priority=TestCasePriority.P3,
            is_regression_core=False,
        )
    )

    return cases[: max(1, max_cases)]
