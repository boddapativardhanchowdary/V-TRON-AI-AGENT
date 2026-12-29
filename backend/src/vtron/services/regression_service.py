"""Phase 8: Regression diff persistence, suite building, flaky tracking & execution service."""

from __future__ import annotations

import json
import uuid

from sqlalchemy.orm import Session, sessionmaker

from vtron.agents.regression_testing import (
    ApiDiffInput,
    ElementDiffInput,
    PageDiffInput,
    RunOutcomeSample,
    WorkflowDiffInput,
    compute_flaky_case_ids,
    compute_snapshot_diffs,
)
from vtron.clock import Clock
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.models import DiffFinding, RegressionSuite, RegressionSuiteCase
from vtron.errors import ErrorCode, VtronError
from vtron.events.sse_hub import SseHub
from vtron.schemas.enums import (
    AuditDecision,
    BugStatus,
    DiffChangeType,
    DiffSeverity,
    ExecutionRunType,
    RegressionInclusionReason,
    RegressionSuiteType,
    SseEventType,
)
from vtron.schemas.wave1 import StartExecutionRequest
from vtron.schemas.wave2 import (
    BuildRegressionRequest,
    BuildRegressionResponse,
    DiffFindingResponse,
    RegressionSuiteCaseEntry,
    RegressionSuiteResponse,
    RunRegressionRequest,
    RunRegressionResponse,
)
from vtron.services.execution_service import ExecutionService


def _diff_to_dto(row: DiffFinding) -> DiffFindingResponse:
    return DiffFindingResponse(
        id=row.id,
        project_id=row.project_id,
        base_map_id=row.base_map_id,
        target_map_id=row.target_map_id,
        change_type=DiffChangeType(row.change_type),
        severity=DiffSeverity(row.severity),
        module_id=row.module_id,
        summary=row.summary,
        details=json.loads(row.details_json),
        impacted_test_case_ids=[str(i) for i in json.loads(row.impacted_test_case_ids_json)],
        detected_at=row.detected_at,
    )


class RegressionService:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        clock: Clock,
        audit: AuditLogger,
        sse_hub: SseHub,
        execution_service: ExecutionService,
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock
        self._audit = audit
        self._sse_hub = sse_hub
        self._execution_service = execution_service

    def _collect_flaky_case_ids(self, session: Session, project_id: str) -> list[str]:
        cases = repos.list_test_cases(session, project_id)
        outcomes: dict[str, list[RunOutcomeSample]] = {}
        for tc in cases:
            steps = repos.list_steps_for_case(session, project_id, tc.id)
            by_run: dict[str, tuple[bool, str | None, bool]] = {}
            for st in steps:
                prev = by_run.get(st.execution_run_id)
                st_pass = st.status == "pass"
                st_fc = st.failure_class
                st_flaky = bool(st.flaky_hint)
                if prev is None:
                    by_run[st.execution_run_id] = (st_pass, st_fc, st_flaky)
                else:
                    by_run[st.execution_run_id] = (
                        prev[0] and st_pass,
                        st_fc or prev[1],
                        prev[2] or st_flaky,
                    )
            outcomes[tc.id] = [
                RunOutcomeSample(
                    execution_run_id=rid,
                    passed=vals[0],
                    failure_class=vals[1],
                    had_flaky_hint=vals[2],
                )
                for rid, vals in by_run.items()
            ]
        return compute_flaky_case_ids(outcomes, window_m=5)

    def compute_and_persist_diff(
        self, project_id: str, *, base_map_id: str, target_map_id: str
    ) -> list[DiffFindingResponse]:
        now_iso = self._clock.now_iso()
        with self._session_factory() as s:
            base_map = repos.get_knowledge_map(s, project_id, base_map_id)
            target_map = repos.get_knowledge_map(s, project_id, target_map_id)
            if base_map is None or target_map is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Base or target Knowledge Map not found for project.",
                    http_status=404,
                    retryable=False,
                )

            existing = repos.list_diff_findings(
                s, project_id, base_map_id=base_map_id, target_map_id=target_map_id
            )
            if existing:
                return [_diff_to_dto(r) for r in existing]

            def _load_snapshot(
                map_id: str,
            ) -> tuple[
                list[PageDiffInput],
                list[ElementDiffInput],
                list[ApiDiffInput],
                list[WorkflowDiffInput],
            ]:
                pages = repos.list_all_page_nodes(s, project_id, map_id)
                p_by_id = {p.id: p for p in pages}
                elems, _ = repos.list_interactive_elements_for_pages(
                    s, project_id, [p.id for p in pages], knowledge_map_id=map_id
                )
                apis, _ = repos.list_api_endpoints(s, project_id, map_id, limit=500)
                wfs = repos.list_workflows(s, project_id, knowledge_map_id=map_id)
                return (
                    [
                        PageDiffInput(
                            id=p.id,
                            url_template=p.url_template,
                            dom_signature_hash=p.dom_signature_hash,
                            page_type=p.page_type,
                        )
                        for p in pages
                    ],
                    [
                        ElementDiffInput(
                            page_url_template=p_by_id[e.page_node_id].url_template,
                            element_ref=e.element_ref,
                            tag=e.tag,
                            element_kind=e.element_kind,
                            accessible_name=e.accessible_name,
                            is_required=bool(e.is_required),
                            validation_attrs_json=e.validation_attrs_json,
                        )
                        for e in elems
                        if e.page_node_id in p_by_id
                    ],
                    [
                        ApiDiffInput(
                            method=a.method,
                            path_template=a.path_template,
                            request_keys_json=a.request_keys_json,
                            response_keys_json=a.response_keys_json,
                        )
                        for a in apis
                    ],
                    [
                        WorkflowDiffInput(
                            workflow_code=w.workflow_code,
                            name=w.name,
                            ordered_page_templates=tuple(
                                p_by_id[pid].url_template
                                for pid in json.loads(w.ordered_page_ids_json)
                                if pid in p_by_id
                            ),
                        )
                        for w in wfs
                    ],
                )

            bp, be, ba, bw = _load_snapshot(base_map_id)
            tp, te, ta, tw = _load_snapshot(target_map_id)
            raw_findings = compute_snapshot_diffs(
                base_pages=bp,
                target_pages=tp,
                base_elements=be,
                target_elements=te,
                base_apis=ba,
                target_apis=ta,
                base_workflows=bw,
                target_workflows=tw,
            )

            all_cases = repos.list_test_cases(s, project_id)
            mods = repos.list_modules(s, project_id)
            mod_id_by_template: dict[str, str] = {}
            target_pages_all = {
                p.id: p.url_template
                for p in repos.list_all_page_nodes(s, project_id, target_map_id)
            }
            for m in mods:
                for pid in json.loads(m.page_node_ids_json):
                    if pid in target_pages_all:
                        mod_id_by_template[target_pages_all[pid]] = m.id

            saved_rows: list[DiffFinding] = []
            for rf in raw_findings:
                impacted: list[str] = []
                mod_match: str | None = None
                for tpl in rf.affected_templates:
                    if tpl in mod_id_by_template and mod_match is None:
                        mod_match = mod_id_by_template[tpl]
                    for tc in all_cases:
                        if tpl in tc.steps_json or tpl in tc.scenario_title:
                            if tc.id not in impacted:
                                impacted.append(tc.id)
                row = DiffFinding(
                    id=str(uuid.uuid4()),
                    project_id=project_id,
                    base_map_id=base_map_id,
                    target_map_id=target_map_id,
                    change_type=rf.change_type.value,
                    severity=rf.severity.value,
                    module_id=mod_match,
                    summary=rf.summary[:500],
                    details_json=json.dumps(rf.details),
                    impacted_test_case_ids_json=json.dumps(impacted[:50]),
                    detected_at=now_iso,
                )
                s.add(row)
                saved_rows.append(row)
            s.commit()
            dtos = [_diff_to_dto(r) for r in saved_rows]

        if dtos:
            self._sse_hub.publish(
                event_type=SseEventType.DIFF_DETECTED,
                project_id=project_id,
                payload={"diff_count": len(dtos), "base": base_map_id, "target": target_map_id},
            )
        return dtos

    def _suite_to_dto(self, session: Session, suite: RegressionSuite) -> RegressionSuiteResponse:
        entries = repos.list_regression_suite_cases(session, suite.project_id, suite.id)
        tc_codes = {c.id: c.tc_code for c in repos.list_test_cases(session, suite.project_id)}
        flaky_ids = self._collect_flaky_case_ids(session, suite.project_id)
        case_dtos = [
            RegressionSuiteCaseEntry(
                test_case_id=e.test_case_id,
                tc_code=tc_codes.get(e.test_case_id, ""),
                inclusion_reason=RegressionInclusionReason(e.inclusion_reason),
                added_at=e.added_at,
            )
            for e in entries
        ]
        # Prioritize bug_retest -> diff_impact -> core -> manual
        order_rank = {"bug_retest": 0, "diff_impact": 1, "core": 2, "manual": 3}
        ordered = [
            c.test_case_id
            for c in sorted(case_dtos, key=lambda x: order_rank.get(x.inclusion_reason.value, 9))
        ]
        return RegressionSuiteResponse(
            id=suite.id,
            project_id=suite.project_id,
            name=suite.name,
            description=suite.description,
            suite_type=RegressionSuiteType(suite.suite_type),
            base_knowledge_map_id=suite.base_knowledge_map_id,
            target_knowledge_map_id=suite.target_knowledge_map_id,
            last_run_id=suite.last_run_id,
            cases=case_dtos,
            flaky_case_ids=flaky_ids,
            recommended_run_order=ordered,
            created_at=suite.created_at,
            updated_at=suite.updated_at,
        )

    def list_regressions(self, project_id: str) -> list[RegressionSuiteResponse]:
        with self._session_factory() as s:
            suites = repos.list_regression_suites(s, project_id)
            return [self._suite_to_dto(s, su) for su in suites]

    def build_regression_suite(
        self, project_id: str, req: BuildRegressionRequest
    ) -> BuildRegressionResponse:
        now_iso = self._clock.now_iso()
        with self._session_factory() as s:
            if repos.get_project(s, project_id) is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            kmaps = repos.list_knowledge_maps(s, project_id)
            target_id = req.target_knowledge_map_id or (kmaps[0].id if kmaps else None)
            base_id = req.base_knowledge_map_id or (kmaps[1].id if len(kmaps) >= 2 else None)

        diffs: list[DiffFindingResponse] = []
        if base_id and target_id and base_id != target_id:
            diffs = self.compute_and_persist_diff(
                project_id, base_map_id=base_id, target_map_id=target_id
            )

        with self._session_factory() as s:
            all_cases = repos.list_test_cases(s, project_id)
            case_ids_set = {c.id for c in all_cases}
            bugs = repos.list_bugs(s, project_id, bug_status=BugStatus.FIXED_PENDING_RETEST.value)
            bug_retest_ids = [
                b.linked_test_case_id
                for b in bugs
                if b.linked_test_case_id and b.linked_test_case_id in case_ids_set
            ]
            diff_impact_ids: list[str] = []
            for d in diffs:
                for cid in d.impacted_test_case_ids:
                    if cid in case_ids_set and cid not in diff_impact_ids:
                        diff_impact_ids.append(cid)
            core_ids = [c.id for c in all_cases if bool(c.is_regression_core)]

            selections: dict[str, RegressionInclusionReason] = {}
            for cid in bug_retest_ids:
                selections[cid] = RegressionInclusionReason.BUG_RETEST
            for cid in diff_impact_ids:
                selections.setdefault(cid, RegressionInclusionReason.DIFF_IMPACT)
            for cid in core_ids:
                selections.setdefault(cid, RegressionInclusionReason.CORE)
            for cid in req.manual_test_case_ids:
                if cid in case_ids_set:
                    selections.setdefault(cid, RegressionInclusionReason.MANUAL)

            suite_id = str(uuid.uuid4())
            suite_name = req.name or f"Regression Suite ({now_iso[:10]})"
            suite = RegressionSuite(
                id=suite_id,
                project_id=project_id,
                name=suite_name,
                description=req.description
                or f"Auto-built suite: {len(bug_retest_ids)} retest, "
                f"{len(diff_impact_ids)} diff-impact, {len(core_ids)} core.",
                suite_type=req.suite_type.value,
                base_knowledge_map_id=base_id,
                target_knowledge_map_id=target_id,
                last_run_id=None,
                created_at=now_iso,
                updated_at=now_iso,
            )
            s.add(suite)
            s.flush()
            for cid, reason in selections.items():
                s.add(
                    RegressionSuiteCase(
                        id=str(uuid.uuid4()),
                        project_id=project_id,
                        regression_suite_id=suite_id,
                        test_case_id=cid,
                        inclusion_reason=reason.value,
                        added_at=now_iso,
                    )
                )
            s.commit()
            suite_dto = self._suite_to_dto(s, suite)

        self._audit.append(
            project_id=project_id,
            actor="agent:regression_testing_agent",
            event_type="regression_suite.built",
            target_ref=suite_dto.id,
            decision=AuditDecision.INFO,
            metadata={
                "cases": len(suite_dto.cases),
                "diffs": len(diffs),
                "bug_retest": len(bug_retest_ids),
            },
        )
        return BuildRegressionResponse(
            suite=suite_dto,
            diff_findings=diffs,
            selected_existing_case_ids=list(selections.keys()),
            bug_retest_case_ids=bug_retest_ids,
            flaky_case_ids=suite_dto.flaky_case_ids,
            recommended_run_order=suite_dto.recommended_run_order,
        )

    async def run_regression_suite(
        self, project_id: str, suite_id: str, req: RunRegressionRequest
    ) -> RunRegressionResponse:
        with self._session_factory() as s:
            suite = repos.get_regression_suite(s, project_id, suite_id)
            if suite is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Regression suite not found for project.",
                    http_status=404,
                    retryable=False,
                )
            suite_dto = self._suite_to_dto(s, suite)
            if not suite_dto.recommended_run_order:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Regression suite contains no test cases.",
                    retryable=False,
                )
            ordered_ids = suite_dto.recommended_run_order

        run_detail = await self._execution_service.start_execution(
            project_id,
            StartExecutionRequest(
                test_case_ids=ordered_ids,
                run_type=ExecutionRunType.REGRESSION,
                browser_matrix=req.browser_matrix,
            ),
        )
        with self._session_factory() as s:
            suite = repos.get_regression_suite(s, project_id, suite_id)
            if suite is not None:
                suite.last_run_id = run_detail.id
                suite.updated_at = self._clock.now_iso()
                s.commit()

        return RunRegressionResponse(
            suite_id=suite_id,
            execution_run_id=run_detail.id,
            status=run_detail.status.value,
            total_cases=run_detail.total_cases,
            passed_count=run_detail.passed_count,
            failed_count=run_detail.failed_count,
            blocked_count=run_detail.blocked_count,
        )
