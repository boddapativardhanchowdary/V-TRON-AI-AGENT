"""Phase 8: Knowledge Map snapshot diff engine & exact flaky_case_ids M=5 formula."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from vtron.schemas.enums import DiffChangeType, DiffSeverity, FailureClass

INFRA_FAILURE_CLASSES: frozenset[str] = frozenset(
    {
        FailureClass.ENVIRONMENT_FAILURE.value,
        FailureClass.NETWORK_FAILURE.value,
        FailureClass.AUTH_FAILURE.value,
    }
)


@dataclass(frozen=True, slots=True)
class PageDiffInput:
    id: str
    url_template: str
    dom_signature_hash: str
    page_type: str


@dataclass(frozen=True, slots=True)
class ElementDiffInput:
    page_url_template: str
    element_ref: str
    tag: str
    element_kind: str
    accessible_name: str
    is_required: bool
    validation_attrs_json: str


@dataclass(frozen=True, slots=True)
class ApiDiffInput:
    method: str
    path_template: str
    request_keys_json: str
    response_keys_json: str


@dataclass(frozen=True, slots=True)
class WorkflowDiffInput:
    workflow_code: str
    name: str
    ordered_page_templates: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RawDiffFinding:
    change_type: DiffChangeType
    severity: DiffSeverity
    summary: str
    details: dict[str, object]
    affected_templates: tuple[str, ...]


def compute_snapshot_diffs(
    *,
    base_pages: Sequence[PageDiffInput],
    target_pages: Sequence[PageDiffInput],
    base_elements: Sequence[ElementDiffInput],
    target_elements: Sequence[ElementDiffInput],
    base_apis: Sequence[ApiDiffInput],
    target_apis: Sequence[ApiDiffInput],
    base_workflows: Sequence[WorkflowDiffInput],
    target_workflows: Sequence[WorkflowDiffInput],
) -> list[RawDiffFinding]:
    """Compare two Knowledge Map snapshots across all 8 diff change types."""
    findings: list[RawDiffFinding] = []

    base_page_map = {p.url_template: p for p in base_pages}
    target_page_map = {p.url_template: p for p in target_pages}

    # 1. page_added / page_removed / ui_layout_shift
    for tpl in sorted(set(target_page_map) - set(base_page_map)):
        findings.append(
            RawDiffFinding(
                change_type=DiffChangeType.PAGE_ADDED,
                severity=DiffSeverity.HIGH,
                summary=f"New page route discovered: {tpl}",
                details={"url_template": tpl, "page_type": target_page_map[tpl].page_type},
                affected_templates=(tpl,),
            )
        )
    for tpl in sorted(set(base_page_map) - set(target_page_map)):
        findings.append(
            RawDiffFinding(
                change_type=DiffChangeType.PAGE_REMOVED,
                severity=DiffSeverity.HIGH,
                summary=f"Previously mapped page route removed: {tpl}",
                details={"url_template": tpl, "page_type": base_page_map[tpl].page_type},
                affected_templates=(tpl,),
            )
        )
    for tpl in sorted(set(base_page_map) & set(target_page_map)):
        bp = base_page_map[tpl]
        tp = target_page_map[tpl]
        if bp.dom_signature_hash != tp.dom_signature_hash:
            findings.append(
                RawDiffFinding(
                    change_type=DiffChangeType.UI_LAYOUT_SHIFT,
                    severity=DiffSeverity.MEDIUM,
                    summary=f"DOM layout signature changed on {tpl}",
                    details={
                        "url_template": tpl,
                        "base_hash": bp.dom_signature_hash,
                        "target_hash": tp.dom_signature_hash,
                    },
                    affected_templates=(tpl,),
                )
            )

    # 2. element_added / element_removed / form_changed
    def _el_key(el: ElementDiffInput) -> tuple[str, str, str]:
        return (el.page_url_template, el.element_kind, el.accessible_name.strip().lower())

    base_el_map = {_el_key(e): e for e in base_elements}
    target_el_map = {_el_key(e): e for e in target_elements}

    for k in sorted(set(target_el_map) - set(base_el_map)):
        el = target_el_map[k]
        findings.append(
            RawDiffFinding(
                change_type=DiffChangeType.ELEMENT_ADDED,
                severity=DiffSeverity.MEDIUM,
                summary=(
                    f"Added {el.element_kind} '{el.accessible_name or el.element_ref}' on {k[0]}"
                ),
                details={"url_template": k[0], "kind": el.element_kind, "name": el.accessible_name},
                affected_templates=(k[0],),
            )
        )
    for k in sorted(set(base_el_map) - set(target_el_map)):
        el = base_el_map[k]
        findings.append(
            RawDiffFinding(
                change_type=DiffChangeType.ELEMENT_REMOVED,
                severity=DiffSeverity.HIGH,
                summary=(
                    f"Removed {el.element_kind} '{el.accessible_name or el.element_ref}' on {k[0]}"
                ),
                details={"url_template": k[0], "kind": el.element_kind, "name": el.accessible_name},
                affected_templates=(k[0],),
            )
        )
    for k in sorted(set(base_el_map) & set(target_el_map)):
        be = base_el_map[k]
        te = target_el_map[k]
        if be.element_kind in {"input", "textarea", "select", "form"} and (
            be.is_required != te.is_required
            or be.validation_attrs_json != te.validation_attrs_json
        ):
            findings.append(
                RawDiffFinding(
                    change_type=DiffChangeType.FORM_CHANGED,
                    severity=DiffSeverity.HIGH,
                    summary=f"Form field validation changed for '{te.accessible_name}' on {k[0]}",
                    details={
                        "url_template": k[0],
                        "field": te.accessible_name,
                        "base_required": be.is_required,
                        "target_required": te.is_required,
                    },
                    affected_templates=(k[0],),
                )
            )

    # 3. api_changed
    base_api_map = {(a.method, a.path_template): a for a in base_apis}
    target_api_map = {(a.method, a.path_template): a for a in target_apis}
    for ak in sorted(set(target_api_map) - set(base_api_map)):
        findings.append(
            RawDiffFinding(
                change_type=DiffChangeType.API_CHANGED,
                severity=DiffSeverity.HIGH,
                summary=f"New API endpoint discovered: {ak[0]} {ak[1]}",
                details={"change": "added", "method": ak[0], "path_template": ak[1]},
                affected_templates=(ak[1],),
            )
        )
    for ak in sorted(set(base_api_map) - set(target_api_map)):
        findings.append(
            RawDiffFinding(
                change_type=DiffChangeType.API_CHANGED,
                severity=DiffSeverity.HIGH,
                summary=f"API endpoint removed: {ak[0]} {ak[1]}",
                details={"change": "removed", "method": ak[0], "path_template": ak[1]},
                affected_templates=(ak[1],),
            )
        )
    for ak in sorted(set(base_api_map) & set(target_api_map)):
        ba = base_api_map[ak]
        ta = target_api_map[ak]
        if (
            json.loads(ba.request_keys_json) != json.loads(ta.request_keys_json)
            or json.loads(ba.response_keys_json) != json.loads(ta.response_keys_json)
        ):
            findings.append(
                RawDiffFinding(
                    change_type=DiffChangeType.API_CHANGED,
                    severity=DiffSeverity.HIGH,
                    summary=f"API payload schema changed: {ak[0]} {ak[1]}",
                    details={
                        "change": "schema_modified",
                        "method": ak[0],
                        "path_template": ak[1],
                        "base_response_keys": json.loads(ba.response_keys_json),
                        "target_response_keys": json.loads(ta.response_keys_json),
                    },
                    affected_templates=(ak[1],),
                )
            )

    # 4. workflow_changed
    base_wf_sigs = {w.ordered_page_templates for w in base_workflows}
    target_wf_sigs = {w.ordered_page_templates for w in target_workflows}
    if base_wf_sigs != target_wf_sigs:
        added_wfs = sorted(target_wf_sigs - base_wf_sigs)
        removed_wfs = sorted(base_wf_sigs - target_wf_sigs)
        for sig in added_wfs[:5]:
            findings.append(
                RawDiffFinding(
                    change_type=DiffChangeType.WORKFLOW_CHANGED,
                    severity=DiffSeverity.MEDIUM,
                    summary=f"Workflow added/changed: {' -> '.join(sig)}",
                    details={"change": "added", "pages": list(sig)},
                    affected_templates=sig,
                )
            )
        for sig in removed_wfs[:5]:
            findings.append(
                RawDiffFinding(
                    change_type=DiffChangeType.WORKFLOW_CHANGED,
                    severity=DiffSeverity.MEDIUM,
                    summary=f"Workflow removed/changed: {' -> '.join(sig)}",
                    details={"change": "removed", "pages": list(sig)},
                    affected_templates=sig,
                )
            )
    return findings


@dataclass(frozen=True, slots=True)
class RunOutcomeSample:
    execution_run_id: str
    passed: bool
    failure_class: str | None
    had_flaky_hint: bool


def compute_flaky_case_ids(
    outcomes_by_case: Mapping[str, Sequence[RunOutcomeSample]],
    *,
    window_m: int = 5,
) -> list[str]:
    """Exact flaky formula: last M=5 non-infra runs -> (0 < pass < total) OR any flaky_hint."""
    flaky_ids: list[str] = []
    for tc_id, samples in sorted(outcomes_by_case.items()):
        non_infra = [
            s
            for s in samples
            if s.failure_class is None or s.failure_class not in INFRA_FAILURE_CLASSES
        ][:window_m]
        if not non_infra:
            continue
        pass_count = sum(1 for s in non_infra if s.passed)
        total = len(non_infra)
        any_hint = any(s.had_flaky_hint for s in non_infra)
        if (0 < pass_count < total) or any_hint:
            flaky_ids.append(tc_id)
    return flaky_ids
