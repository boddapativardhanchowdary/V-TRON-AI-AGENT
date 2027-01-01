"""Phase 5: Test Case CRUD, canonical deduplication, version bump, & human-only approval gate."""

from __future__ import annotations

import json
import uuid
from collections import defaultdict

from sqlalchemy.orm import Session, sessionmaker

from vtron.agents.test_case_generation import (
    JACCARD_DUPLICATE_THRESHOLD,
    GroundedApiInput,
    GroundedElementInput,
    GroundedPageInput,
    compute_dedup_hash,
    generate_grounded_cases_for_module,
    token_jaccard_similarity,
)
from vtron.clock import Clock
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.models import Module, TestApproval, TestCase, TraceabilityLink
from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import (
    ApprovalDecision,
    ApprovalState,
    AuditDecision,
    EnvironmentType,
    ExecutionStatus,
    TestCasePriority,
    TestCaseSource,
    TraceEntityType,
    TraceRelation,
)
from vtron.schemas.wave1 import (
    ApproveTestCasesRequest,
    ApproveTestCasesResponse,
    GenerateTestCasesRequest,
    GenerateTestCasesResponse,
    TestApprovalResponse,
    TestCaseCreateRequest,
    TestCaseResponse,
    TestCaseUpdateRequest,
    TestStepSpec,
)


def _case_to_dto(
    row: TestCase,
    *,
    project_name: str,
    module_name: str,
    latest_approval: TestApproval | None,
) -> TestCaseResponse:
    approved_ver: int | None = None
    if latest_approval is not None and latest_approval.decision == ApprovalDecision.APPROVED.value:
        approved_ver = latest_approval.test_case_version
    is_stale = (
        row.approval_state == ApprovalState.APPROVED.value
        and (approved_ver is None or approved_ver != row.version)
    ) or (
        latest_approval is not None
        and latest_approval.decision == ApprovalDecision.APPROVED.value
        and latest_approval.test_case_version != row.version
    )
    steps_raw = json.loads(row.steps_json)
    evidence_raw = json.loads(row.evidence_summary_json) if row.evidence_summary_json else []
    return TestCaseResponse(
        id=row.id,
        project_id=row.project_id,
        project_name=project_name,
        module_id=row.module_id,
        module_name=module_name,
        test_plan_id=row.test_plan_id,
        workflow_id=row.workflow_id,
        tc_code=row.tc_code,
        scenario_title=row.scenario_title,
        description=row.description,
        preconditions=row.preconditions,
        steps=[TestStepSpec.model_validate(s) for s in steps_raw],
        test_data=json.loads(row.test_data_json) if row.test_data_json else {},
        expected_result=row.expected_result,
        actual_result=row.actual_result,
        execution_status=ExecutionStatus(row.execution_status),
        evidence=[str(e) for e in evidence_raw],
        capability_tags=[str(t) for t in json.loads(row.capability_tags_json)],
        priority=TestCasePriority(row.priority),
        approval_state=ApprovalState(row.approval_state),
        approved_version=approved_ver,
        is_stale_approval=is_stale,
        dedup_hash=row.dedup_hash,
        duplicate_candidate=bool(row.duplicate_candidate),
        is_regression_core=bool(row.is_regression_core),
        source=TestCaseSource(row.source),
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _approval_to_dto(row: TestApproval) -> TestApprovalResponse:
    return TestApprovalResponse(
        id=row.id,
        test_case_id=row.test_case_id,
        test_case_version=row.test_case_version,
        decision=ApprovalDecision(row.decision),
        reviewer=row.reviewer,
        comment=row.comment,
        decided_at=row.decided_at,
    )


def _extract_api_mod_key(path_template: str) -> str:
    parts = [
        p.strip()
        for p in path_template.split("/")
        if p.strip() and not p.startswith(":") and p.lower() not in {"api", "v1", "v2"}
    ]
    return (parts[0].upper() if parts else "GENERAL")[:20]


class TestCaseService:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        clock: Clock,
        audit: AuditLogger,
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock
        self._audit = audit

    def generate_cases(
        self, project_id: str, req: GenerateTestCasesRequest
    ) -> GenerateTestCasesResponse:
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            proj = repos.get_project(session, project_id)
            if proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            env = repos.get_default_environment(session, project_id)
            is_prod = env is not None and env.env_type == EnvironmentType.PROD.value
            kmap = (
                repos.get_knowledge_map(session, project_id, req.knowledge_map_id)
                if req.knowledge_map_id
                else repos.get_latest_knowledge_map_for_project(session, project_id)
            )
            if kmap is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "No Knowledge Map found. Run exploration and understanding first.",
                    http_status=404,
                    retryable=False,
                )
            plan_id = req.test_plan_id
            if plan_id is None:
                plans = repos.list_test_plans(session, project_id)
                plan_id = plans[0].id if plans else None

            mods = repos.list_modules(session, project_id, knowledge_map_id=kmap.id)
            if req.target_module_ids:
                target_set = set(req.target_module_ids)
                mods = [m for m in mods if m.id in target_set]
            if not mods:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "No modules found for test case generation.",
                    "Run POST /api/projects/{project_id}/understand first.",
                    http_status=422,
                    retryable=False,
                )

            wfs = repos.list_workflows(session, project_id, knowledge_map_id=kmap.id)
            wf_by_mod: dict[str, str] = {}
            for wf in wfs:
                if wf.module_id and wf.module_id not in wf_by_mod:
                    wf_by_mod[wf.module_id] = wf.id

            all_pages = repos.list_all_page_nodes(session, project_id, kmap.id)
            page_by_id = {p.id: p for p in all_pages}
            all_elems, _ = repos.list_interactive_elements_for_pages(
                session, project_id, [p.id for p in all_pages], knowledge_map_id=kmap.id
            )
            elems_by_page: dict[str, list[GroundedElementInput]] = defaultdict(list)
            for el in all_elems:
                raw_cands = (
                    json.loads(el.locator_candidates_json)
                    if el.locator_candidates_json
                    else []
                )
                elems_by_page[el.page_node_id].append(
                    GroundedElementInput(
                        id=el.id,
                        page_node_id=el.page_node_id,
                        element_ref=el.element_ref,
                        tag=el.tag,
                        element_kind=el.element_kind,
                        accessible_name=el.accessible_name,
                        input_type=el.input_type,
                        is_required=bool(el.is_required),
                        safety_flag=el.safety_flag,
                        locator_candidates=raw_cands if isinstance(raw_cands, list) else [],
                    )
                )
            all_apis, _ = repos.list_api_endpoints(session, project_id, kmap.id, limit=500)
            apis_by_mod_key: dict[str, list[GroundedApiInput]] = defaultdict(list)
            for api in all_apis:
                apis_by_mod_key[_extract_api_mod_key(api.path_template)].append(
                    GroundedApiInput(
                        method=api.method,
                        path_template=api.path_template,
                        sample_status=api.sample_status,
                    )
                )

            existing_cases = repos.list_test_cases(session, project_id)
            existing_hashes = {c.dedup_hash for c in existing_cases}
            existing_titles_by_mod: dict[str, list[str]] = defaultdict(list)
            existing_counts_by_mod: dict[str, int] = defaultdict(int)
            for c in existing_cases:
                existing_titles_by_mod[c.module_id].append(c.scenario_title)
                existing_counts_by_mod[c.module_id] += 1

            created_rows: list[tuple[TestCase, Module]] = []
            skipped_count = 0
            dup_cand_count = 0

            for mod in mods:
                mod_page_ids = json.loads(mod.page_node_ids_json)
                mod_pages = []
                for pid in mod_page_ids:
                    if pid not in page_by_id:
                        continue
                    pn = page_by_id[pid]
                    summary_obj = (
                        json.loads(pn.a11y_summary_json) if pn.a11y_summary_json else {}
                    )
                    raw_headings = (
                        summary_obj.get("headings")
                        if isinstance(summary_obj, dict)
                        else None
                    )
                    headings = raw_headings if isinstance(raw_headings, list) else []
                    first_h = str(headings[0]).strip() if headings else None
                    mod_pages.append(
                        GroundedPageInput(
                            id=pn.id,
                            url_raw=pn.url_raw,
                            url_template=pn.url_template,
                            page_type=pn.page_type,
                            title=pn.title,
                            requires_auth=bool(pn.requires_auth),
                            visible_heading=first_h,
                            injection_suspect=bool(pn.injection_suspect),
                        )
                    )
                mod_elems: list[GroundedElementInput] = []
                for mp in mod_pages:
                    mod_elems.extend(elems_by_page.get(mp.id, []))
                mod_key = mod.module_code.removeprefix("MOD-")
                mod_apis = apis_by_mod_key.get(mod_key, [])

                candidates = generate_grounded_cases_for_module(
                    module_id=mod.id,
                    module_code=mod.module_code,
                    module_name=mod.name,
                    workflow_id=wf_by_mod.get(mod.id),
                    pages=mod_pages,
                    elements=mod_elems,
                    apis=mod_apis,
                    is_prod_read_only=is_prod,
                    max_cases=req.max_cases_per_module,
                )
                seq_num = existing_counts_by_mod[mod.id]
                for cand in candidates:
                    d_hash = compute_dedup_hash(
                        module_code=cand.module_code,
                        scenario_title=cand.scenario_title,
                        preconditions=cand.preconditions,
                        steps=cand.steps,
                        capability_tags=cand.capability_tags,
                    )
                    if d_hash in existing_hashes:
                        skipped_count += 1
                        continue
                    is_dup_cand = any(
                        token_jaccard_similarity(cand.scenario_title, prev)
                        >= JACCARD_DUPLICATE_THRESHOLD
                        for prev in existing_titles_by_mod[mod.id]
                    )
                    seq_num += 1
                    tc_code = f"TC-{mod_key[:10]}-{seq_num:03d}"
                    # Guarantee uniqueness if tc_code collides after deletions/re-runs
                    existing_codes = {c.tc_code for c in existing_cases} | {
                        r[0].tc_code for r in created_rows
                    }
                    while tc_code in existing_codes:
                        seq_num += 1
                        tc_code = f"TC-{mod_key[:10]}-{seq_num:03d}"

                    row = TestCase(
                        id=str(uuid.uuid4()),
                        project_id=project_id,
                        module_id=mod.id,
                        test_plan_id=plan_id,
                        workflow_id=cand.workflow_id,
                        tc_code=tc_code,
                        scenario_title=cand.scenario_title,
                        description=cand.description,
                        preconditions=cand.preconditions,
                        steps_json=json.dumps([s.model_dump() for s in cand.steps]),
                        test_data_json=json.dumps(cand.test_data),
                        expected_result=cand.expected_result,
                        actual_result=None,
                        execution_status=ExecutionStatus.NOT_EXECUTED.value,
                        evidence_summary_json=json.dumps([]),
                        capability_tags_json=json.dumps(cand.capability_tags),
                        priority=cand.priority.value,
                        # Hard invariant: AI-generated cases ALWAYS start pending_review!
                        approval_state=ApprovalState.PENDING_REVIEW.value,
                        dedup_hash=d_hash,
                        duplicate_candidate=1 if is_dup_cand else 0,
                        is_regression_core=1 if cand.is_regression_core else 0,
                        source=TestCaseSource.AI_GENERATED.value,
                        version=1,
                        created_at=now_iso,
                        updated_at=now_iso,
                    )
                    session.add(row)
                    session.flush()
                    session.add(
                        TraceabilityLink(
                            id=str(uuid.uuid4()),
                            project_id=project_id,
                            source_type=TraceEntityType.MODULE.value,
                            source_id=mod.id,
                            relation=TraceRelation.VALIDATES.value,
                            target_type=TraceEntityType.TEST_CASE.value,
                            target_id=row.id,
                            created_at=now_iso,
                        )
                    )
                    existing_hashes.add(d_hash)
                    existing_titles_by_mod[mod.id].append(cand.scenario_title)
                    if is_dup_cand:
                        dup_cand_count += 1
                    created_rows.append((row, mod))

            session.commit()
            dtos = [
                _case_to_dto(
                    r, project_name=proj.name, module_name=m.name, latest_approval=None
                )
                for r, m in created_rows
            ]

        self._audit.append(
            project_id=project_id,
            actor="agent:test_case_generation_agent",
            event_type="test_cases.generated",
            target_ref=project_id,
            decision=AuditDecision.INFO,
            metadata={
                "created_count": len(dtos),
                "deduplicated_skipped_count": skipped_count,
                "duplicate_candidates_count": dup_cand_count,
            },
        )
        return GenerateTestCasesResponse(
            created_count=len(dtos),
            deduplicated_skipped_count=skipped_count,
            duplicate_candidates_count=dup_cand_count,
            test_cases=dtos,
        )

    def create_manual_case(
        self, project_id: str, req: TestCaseCreateRequest
    ) -> TestCaseResponse:
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            proj = repos.get_project(session, project_id)
            if proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            mods = {m.id: m for m in repos.list_modules(session, project_id)}
            mod = mods.get(req.module_id)
            if mod is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Module not found for project.",
                    http_status=404,
                    retryable=False,
                )
            existing = repos.list_test_cases(session, project_id)
            mod_key = mod.module_code.removeprefix("MOD-")[:10]
            seq_num = sum(1 for c in existing if c.module_id == mod.id) + 1
            existing_codes = {c.tc_code for c in existing}
            tc_code = f"TC-{mod_key}-{seq_num:03d}"
            while tc_code in existing_codes:
                seq_num += 1
                tc_code = f"TC-{mod_key}-{seq_num:03d}"
            tags = [t.value for t in req.capability_tags]
            d_hash = compute_dedup_hash(
                module_code=mod.module_code,
                scenario_title=req.scenario_title,
                preconditions=req.preconditions,
                steps=req.steps,
                capability_tags=tags,
            )
            is_dup_cand = any(
                c.module_id == mod.id
                and token_jaccard_similarity(req.scenario_title, c.scenario_title)
                >= JACCARD_DUPLICATE_THRESHOLD
                for c in existing
            )
            row = TestCase(
                id=str(uuid.uuid4()),
                project_id=project_id,
                module_id=mod.id,
                test_plan_id=req.test_plan_id,
                workflow_id=req.workflow_id,
                tc_code=tc_code,
                scenario_title=req.scenario_title,
                description=req.description,
                preconditions=req.preconditions,
                steps_json=json.dumps([s.model_dump() for s in req.steps]),
                test_data_json=json.dumps(req.test_data),
                expected_result=req.expected_result,
                actual_result=None,
                execution_status=ExecutionStatus.NOT_EXECUTED.value,
                evidence_summary_json=json.dumps([]),
                capability_tags_json=json.dumps(tags),
                priority=req.priority.value,
                approval_state=ApprovalState.PENDING_REVIEW.value,
                dedup_hash=d_hash,
                duplicate_candidate=1 if is_dup_cand else 0,
                is_regression_core=1 if req.is_regression_core else 0,
                source=TestCaseSource.HUMAN_CREATED.value,
                version=1,
                created_at=now_iso,
                updated_at=now_iso,
            )
            session.add(row)
            session.commit()
            return _case_to_dto(
                row, project_name=proj.name, module_name=mod.name, latest_approval=None
            )

    def list_cases(
        self,
        project_id: str,
        *,
        module_id: str | None = None,
        approval_state: str | None = None,
        execution_status: str | None = None,
        priority: str | None = None,
    ) -> list[TestCaseResponse]:
        with self._session_factory() as session:
            proj = repos.get_project(session, project_id)
            if proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            mod_names = {m.id: m.name for m in repos.list_modules(session, project_id)}
            rows = repos.list_test_cases(
                session,
                project_id,
                module_id=module_id,
                approval_state=approval_state,
                execution_status=execution_status,
                priority=priority,
            )
            return [
                _case_to_dto(
                    r,
                    project_name=proj.name,
                    module_name=mod_names.get(r.module_id, "Unknown"),
                    latest_approval=repos.get_latest_test_approval(session, project_id, r.id),
                )
                for r in rows
            ]

    def update_case(
        self, project_id: str, case_id: str, req: TestCaseUpdateRequest
    ) -> TestCaseResponse:
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            proj = repos.get_project(session, project_id)
            row = repos.get_test_case(session, project_id, case_id)
            if proj is None or row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Test case not found for project.",
                    http_status=404,
                    retryable=False,
                )
            mods = {m.id: m for m in repos.list_modules(session, project_id)}
            mod = mods[row.module_id]

            changed_fields: list[str] = []
            if req.scenario_title is not None:
                row.scenario_title = req.scenario_title
                changed_fields.append("scenario_title")
            if req.description is not None:
                row.description = req.description
                changed_fields.append("description")
            if req.preconditions is not None:
                row.preconditions = req.preconditions
                changed_fields.append("preconditions")
            if req.steps is not None:
                row.steps_json = json.dumps([s.model_dump() for s in req.steps])
                changed_fields.append("steps")
            if req.test_data is not None:
                row.test_data_json = json.dumps(req.test_data)
                changed_fields.append("test_data")
            if req.expected_result is not None:
                row.expected_result = req.expected_result
                changed_fields.append("expected_result")
            if req.capability_tags is not None:
                row.capability_tags_json = json.dumps([t.value for t in req.capability_tags])
                changed_fields.append("capability_tags")
            if req.priority is not None:
                row.priority = req.priority.value
                changed_fields.append("priority")
            if req.is_regression_core is not None:
                row.is_regression_core = 1 if req.is_regression_core else 0
                changed_fields.append("is_regression_core")

            if changed_fields:
                steps_obj = [TestStepSpec.model_validate(s) for s in json.loads(row.steps_json)]
                tags_obj = json.loads(row.capability_tags_json)
                row.dedup_hash = compute_dedup_hash(
                    module_code=mod.module_code,
                    scenario_title=row.scenario_title,
                    preconditions=row.preconditions,
                    steps=steps_obj,
                    capability_tags=tags_obj,
                )
                row.version += 1
                row.source = TestCaseSource.AI_EDITED_BY_HUMAN.value
                # Keep prior test_approvals row pointing at old version so Step 1 detects
                # STALE_TEST_APPROVAL if anyone attempts execution before re-approval!
                row.approval_state = ApprovalState.PENDING_REVIEW.value
                row.updated_at = now_iso
                session.commit()

            latest_app = repos.get_latest_test_approval(session, project_id, row.id)
            dto = _case_to_dto(
                row,
                project_name=proj.name,
                module_name=mod.name,
                latest_approval=latest_app,
            )

        self._audit.append(
            project_id=project_id,
            actor=req.editor,
            event_type="test_case.edited",
            target_ref=dto.tc_code,
            decision=AuditDecision.INFO,
            metadata={"new_version": dto.version, "changed_fields": changed_fields},
        )
        return dto

    def approve_cases(
        self, project_id: str, req: ApproveTestCasesRequest
    ) -> ApproveTestCasesResponse:
        # Defense-in-depth beyond Pydantic + SQLite CHECK constraint
        rev = req.reviewer.strip()
        if not rev or rev.lower().startswith("agent:") or rev.lower() == "system":
            raise VtronError(
                ErrorCode.UNAPPROVED_TEST_CASE,
                "Test case approval requires a human reviewer identity.",
                retryable=False,
            )

        now_iso = self._clock.now_iso()
        approvals_out: list[TestApprovalResponse] = []
        with self._session_factory() as session:
            for tc_id in req.test_case_ids:
                row = repos.get_test_case(session, project_id, tc_id)
                if row is None:
                    raise VtronError(
                        ErrorCode.SCHEMA_VALIDATION_FAILED,
                        f"Test case {tc_id} not found for project.",
                        http_status=404,
                        retryable=False,
                    )
                approval = TestApproval(
                    id=str(uuid.uuid4()),
                    project_id=project_id,
                    test_case_id=row.id,
                    test_case_version=row.version,
                    decision=req.decision.value,
                    reviewer=rev,
                    comment=req.comment,
                    edited_diff_json=None,
                    decided_at=now_iso,
                )
                session.add(approval)
                row.approval_state = req.decision.value
                row.updated_at = now_iso
                session.flush()
                approvals_out.append(_approval_to_dto(approval))
            session.commit()

        self._audit.append(
            project_id=project_id,
            actor=rev,
            event_type="test_cases.approval_decided",
            target_ref=project_id,
            decision=AuditDecision.APPROVED
            if req.decision == ApprovalDecision.APPROVED
            else AuditDecision.INFO,
            metadata={"decision": req.decision.value, "count": len(approvals_out)},
        )
        return ApproveTestCasesResponse(
            updated_count=len(approvals_out),
            approvals=approvals_out,
        )
