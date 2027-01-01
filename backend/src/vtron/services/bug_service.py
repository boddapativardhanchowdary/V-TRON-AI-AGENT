"""Phase 7: Bug detection, N=2 reproduction replay, lifecycle triage, & retest service."""

from __future__ import annotations

import json
import uuid

from sqlalchemy.orm import Session, sessionmaker

from vtron.agents.bug_detection import (
    compute_bug_dedup_fingerprint,
    enforce_bug_creation_invariants,
    evaluate_repro_outcome,
    is_eligible_for_bug,
    score_severity_and_priority,
)
from vtron.agents.test_execution import execute_test_case_11_steps
from vtron.browser.context_factory import EncryptedSessionStore
from vtron.browser.engine_pool import PlaywrightEnginePool
from vtron.clock import Clock
from vtron.config import Settings
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.models import (
    BugReport,
    BugStatusHistory,
    ExecutionRun,
    TraceabilityLink,
)
from vtron.errors import ErrorCode, VtronError
from vtron.events.sse_hub import SseHub
from vtron.schemas.enums import (
    AuditDecision,
    BrowserEngine,
    BugReproStatus,
    BugSeverity,
    BugStatus,
    EnvironmentType,
    ExecutionRunStatus,
    ExecutionRunType,
    ExecutionStatus,
    FailureClass,
    SseEventType,
    TestCasePriority,
    TraceEntityType,
    TraceRelation,
)
from vtron.schemas.wave2 import (
    BugDetailResponse,
    BugReportResponse,
    BugRetestRequest,
    BugRetestResponse,
    BugStatusHistoryResponse,
    BugStatusUpdateRequest,
    DetectBugsRequest,
    DetectBugsResponse,
)
from vtron.security.artifact_store import LocalArtifactStore
from vtron.security.sanitizer import DataSanitizer
from vtron.security.vault import CredentialVault
from vtron.services.db_connection_service import DbConnectionService
from vtron.services.url_analyzer import build_ssrf_guard


def _bug_to_dto(
    row: BugReport, *, project_name: str, module_name: str
) -> BugReportResponse:
    fc_literal = "actual_defect" if row.failure_class == "actual_defect" else "inconclusive"
    return BugReportResponse(
        id=row.id,
        project_id=row.project_id,
        project_name=project_name,
        module_id=row.module_id,
        module_name=module_name,
        bug_code=row.bug_code,
        title=row.title,
        description=row.description,
        preconditions=row.preconditions,
        steps_to_reproduce=[str(s) for s in json.loads(row.steps_to_reproduce_json)],
        expected_result=row.expected_result,
        actual_result=row.actual_result,
        severity=BugSeverity(row.severity),
        priority=TestCasePriority(row.priority),
        environment_snapshot=json.loads(row.environment_snapshot_json),
        browser_info=json.loads(row.browser_info_json),
        screenshot_artifact_ids=[str(a) for a in json.loads(row.screenshot_artifact_ids_json)],
        execution_log_artifact_id=row.execution_log_artifact_id,
        execution_logs_excerpt=row.execution_logs_excerpt,
        reproducibility_status=BugReproStatus(row.reproducibility_status),
        bug_status=BugStatus(row.bug_status),
        failure_class=fc_literal,
        source_run_id=row.source_run_id,
        repro_run_id=row.repro_run_id,
        retest_run_id=row.retest_run_id,
        linked_test_case_id=row.linked_test_case_id,
        dedup_fingerprint=row.dedup_fingerprint,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _hist_to_dto(row: BugStatusHistory) -> BugStatusHistoryResponse:
    return BugStatusHistoryResponse(
        id=row.id,
        bug_id=row.bug_id,
        from_status=row.from_status,
        to_status=row.to_status,
        actor=row.actor,
        note=row.note,
        linked_run_id=row.linked_run_id,
        changed_at=row.changed_at,
    )


class BugService:
    """Manages 17-field bug reports, bounded N=2 repro replays, triage, and retesting."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        clock: Clock,
        vault: CredentialVault,
        audit: AuditLogger,
        artifact_store: LocalArtifactStore,
        session_store: EncryptedSessionStore,
        engine_pool: PlaywrightEnginePool,
        sse_hub: SseHub,
        db_service: DbConnectionService,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._clock = clock
        self._vault = vault
        self._audit = audit
        self._artifact_store = artifact_store
        self._session_store = session_store
        self._engine_pool = engine_pool
        self._sse_hub = sse_hub
        self._db_service = db_service

    async def _run_bounded_replay(
        self,
        *,
        project_id: str,
        environment_id: str,
        test_case_id: str,
        run_type: ExecutionRunType,
        replay_count: int,
        browser_name: BrowserEngine,
    ) -> tuple[str, list[str]]:
        now_iso = self._clock.now_iso()
        with self._session_factory() as s:
            env = repos.get_environment(s, project_id, environment_id)
            tc = repos.get_test_case(s, project_id, test_case_id)
            if env is None or tc is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Environment or test case missing for replay.",
                    http_status=404,
                    retryable=False,
                )
            run_seq = repos.next_run_seq(s, project_id)
            run_id = str(uuid.uuid4())
            s.add(
                ExecutionRun(
                    id=run_id,
                    project_id=project_id,
                    environment_id=env.id,
                    run_code=f"RUN-{run_seq:04d}",
                    run_type=run_type.value,
                    browser_matrix_json=json.dumps([browser_name.value]),
                    suite_config_json=json.dumps(
                        {"persist_session_state": "none", "repro_replay_count": replay_count}
                    ),
                    status=ExecutionRunStatus.RUNNING.value,
                    total_cases=replay_count,
                    not_executed_count=replay_count,
                    started_at=now_iso,
                )
            )
            s.commit()
            env_type = EnvironmentType(env.env_type)
            base_url = env.base_url
            allowed_origins = json.loads(env.allowed_origins_json)
            allow_self_signed = bool(env.allow_self_signed_tls)
            rate_limit_rps = env.rate_limit_rps
            prod_exp = env.prod_expires_at
            prod_rev = env.prod_revoked_at
            login_paths = tuple(json.loads(env.login_post_paths_json))
            latest_app = repos.get_latest_test_approval(s, project_id, tc.id)

        ssrf_guard = build_ssrf_guard(
            vtron_port=self._settings.port,
            base_url=base_url,
            allowed_origins=allowed_origins,
        )
        statuses: list[str] = []
        passed = 0
        failed = 0
        blocked = 0
        for _ in range(replay_count):
            res = await execute_test_case_11_steps(
                session_factory=self._session_factory,
                clock=self._clock,
                vault=self._vault,
                artifact_store=self._artifact_store,
                session_store=self._session_store,
                engine_pool=self._engine_pool,
                db_service=self._db_service,
                ssrf_guard=ssrf_guard,
                project_id=project_id,
                environment_id=environment_id,
                env_type=env_type,
                base_url=base_url,
                allow_self_signed_tls=allow_self_signed,
                rate_limit_rps=rate_limit_rps,
                prod_expires_at=prod_exp,
                prod_revoked_at=prod_rev,
                login_post_paths=login_paths,
                execution_run_id=run_id,
                case=tc,
                latest_approval=latest_app,
                browser_name=browser_name,
                uploads_root=self._settings.data_dir / "synthetic-uploads",
            )
            statuses.append(res.execution_status.value)
            if res.execution_status == ExecutionStatus.PASS:
                passed += 1
            elif res.execution_status == ExecutionStatus.BLOCKED:
                blocked += 1
            else:
                failed += 1

        with self._session_factory() as s:
            r = repos.get_execution_run(s, project_id, run_id)
            if r is not None:
                r.status = ExecutionRunStatus.COMPLETED.value
                r.passed_count = passed
                r.failed_count = failed
                r.blocked_count = blocked
                r.not_executed_count = 0
                r.completed_at = self._clock.now_iso()
                r.summary_text = f"Replay ({run_type.value}): {statuses}"
                s.commit()
        return run_id, statuses

    async def detect_bugs(
        self, project_id: str, req: DetectBugsRequest
    ) -> DetectBugsResponse:
        sanitizer = DataSanitizer()
        with self._session_factory() as s:
            proj = repos.get_project(s, project_id)
            run = repos.get_execution_run(s, project_id, req.execution_run_id)
            if proj is None or run is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project or execution run not found.",
                    http_status=404,
                    retryable=False,
                )
            env = repos.get_environment(s, project_id, run.environment_id)
            if env is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Environment missing for run.",
                    http_status=404,
                    retryable=False,
                )
            steps = repos.list_execution_steps(s, project_id, run.id)
            mods = {m.id: m for m in repos.list_modules(s, project_id)}
            cases = {c.id: c for c in repos.list_test_cases(s, project_id)}
            run_artifacts = repos.list_project_artifacts(s, project_id)
            valid_art_ids = {a.id for a in run_artifacts}
            proj_name = proj.name
            env_snap = {
                "env_id": env.id,
                "env_name": env.name,
                "env_type": env.env_type,
                "base_url": env.base_url,
            }
            env_id = env.id
            env_type = EnvironmentType(env.env_type)

        # Group failed steps by test_case_id
        failed_by_case: dict[str, list[object]] = {}
        failing_steps_map: dict[str, dict[str, object]] = {}
        for st in steps:
            if st.status == "fail":
                fc_raw = st.failure_class or FailureClass.ACTUAL_DEFECT.value
                fc = FailureClass(fc_raw)
                failed_by_case.setdefault(st.test_case_id, []).append(st)
                failing_steps_map[st.test_case_id] = {
                    "failure_class": fc,
                    "error_message": st.error_message or "Test step failed.",
                    "log_excerpt": st.log_excerpt_redacted or st.error_message or "",
                    "browser_name": st.browser_name,
                    "browser_version": st.browser_version,
                    "viewport": st.viewport,
                    "screenshot_id": st.screenshot_artifact_id,
                }

        created_dtos: list[BugReportResponse] = []
        dedup_count = 0
        skipped_non_defect = 0

        for tc_id, info in failing_steps_map.items():
            fc_val = info["failure_class"]
            assert isinstance(fc_val, FailureClass)
            if not is_eligible_for_bug(fc_val):
                skipped_non_defect += 1
                continue
            tc = cases.get(tc_id)
            if tc is None:
                continue
            mod = mods.get(tc.module_id)
            if mod is None:
                continue

            # Gather valid project-scoped evidence artifacts
            shot_ids: list[str] = []
            raw_shot = info["screenshot_id"]
            if isinstance(raw_shot, str) and raw_shot in valid_art_ids:
                shot_ids.append(raw_shot)
            for eid in json.loads(tc.evidence_summary_json or "[]"):
                if str(eid) in valid_art_ids and str(eid) not in shot_ids:
                    shot_ids.append(str(eid))
            if not shot_ids:
                # Raise hard invariant if no project-scoped evidence exists!
                enforce_bug_creation_invariants(
                    evidence_artifact_ids=[],
                    valid_project_artifact_ids=valid_art_ids,
                    failure_class=fc_val,
                    bug_status=BugStatus.SUSPECTED,
                    reproducibility_status=BugReproStatus.PENDING_REPRO,
                    repro_run_id=None,
                    by_agent=True,
                )

            title = f"{mod.name}: failure in {tc.scenario_title}"[:200]
            fp = compute_bug_dedup_fingerprint(
                module_code=mod.module_code,
                title=title,
                linked_test_case_id=tc.id,
                failure_class=fc_val,
            )
            with self._session_factory() as s:
                existing = repos.get_bug_by_fingerprint(s, project_id, fp)
                if existing is not None:
                    dedup_count += 1
                    continue

            repro_run_id: str | None = None
            repro_status = BugReproStatus.PENDING_REPRO
            bug_status = BugStatus.SUSPECTED
            if req.run_reproduction and env_type != EnvironmentType.PROD:
                b_name = BrowserEngine(str(info["browser_name"]))
                repro_run_id, replay_statuses = await self._run_bounded_replay(
                    project_id=project_id,
                    environment_id=env_id,
                    test_case_id=tc.id,
                    run_type=ExecutionRunType.BUG_REPRO,
                    replay_count=req.repro_replay_count,
                    browser_name=b_name,
                )
                repro_status, bug_status = evaluate_repro_outcome(replay_statuses)
                # Accuracy guardrail: inconclusive locator/selector mismatches must NEVER
                # auto-promote to confirmed product defects without human triage.
                if fc_val == FailureClass.INCONCLUSIVE:
                    bug_status = BugStatus.SUSPECTED

            err_msg = sanitizer.scrub_text(str(info["error_message"]))[:500]
            sev, prio = score_severity_and_priority(
                failure_class=fc_val,
                error_message=err_msg,
                module_risk_level=mod.risk_level,
            )
            enforce_bug_creation_invariants(
                evidence_artifact_ids=shot_ids,
                valid_project_artifact_ids=valid_art_ids,
                failure_class=fc_val,
                bug_status=bug_status,
                reproducibility_status=repro_status,
                repro_run_id=repro_run_id,
                by_agent=True,
            )

            now_iso = self._clock.now_iso()
            tc_steps = json.loads(tc.steps_json)
            repro_steps = [
                f"{st.get('step_no')}. {st.get('action')} -> {st.get('target_hint', '')}"
                for st in tc_steps
            ]
            with self._session_factory() as s:
                bug_seq = repos.next_bug_seq(s, project_id)
                bug_id = str(uuid.uuid4())
                bug_code = f"BUG-{bug_seq:04d}"
                row = BugReport(
                    id=bug_id,
                    project_id=project_id,
                    module_id=mod.id,
                    bug_code=bug_code,
                    title=title,
                    description=f"Detected during execution {run.run_code}: {err_msg}",
                    preconditions=tc.preconditions,
                    steps_to_reproduce_json=json.dumps(repro_steps),
                    expected_result=tc.expected_result,
                    actual_result=err_msg,
                    severity=sev.value,
                    priority=prio.value,
                    environment_snapshot_json=json.dumps(env_snap),
                    browser_info_json=json.dumps(
                        {
                            "browser": info["browser_name"],
                            "version": info["browser_version"],
                            "viewport": info["viewport"],
                        }
                    ),
                    screenshot_artifact_ids_json=json.dumps(shot_ids),
                    execution_log_artifact_id=None,
                    execution_logs_excerpt=sanitizer.scrub_text(str(info["log_excerpt"]))[:1000],
                    reproducibility_status=repro_status.value,
                    bug_status=bug_status.value,
                    failure_class=fc_val.value,
                    source_run_id=run.id,
                    repro_run_id=repro_run_id,
                    retest_run_id=None,
                    linked_test_case_id=tc.id,
                    dedup_fingerprint=fp,
                    created_at=now_iso,
                    updated_at=now_iso,
                )
                s.add(row)
                s.flush()
                s.add(
                    BugStatusHistory(
                        id=str(uuid.uuid4()),
                        project_id=project_id,
                        bug_id=bug_id,
                        from_status="new",
                        to_status=bug_status.value,
                        actor="agent:bug_detection_agent",
                        note=f"Triaged with repro_status={repro_status.value}",
                        linked_run_id=repro_run_id or run.id,
                        changed_at=now_iso,
                    )
                )
                s.add(
                    TraceabilityLink(
                        id=str(uuid.uuid4()),
                        project_id=project_id,
                        source_type=TraceEntityType.TEST_CASE.value,
                        source_id=tc.id,
                        relation=TraceRelation.TRIGGERS.value,
                        target_type=TraceEntityType.BUG.value,
                        target_id=bug_id,
                        created_at=now_iso,
                    )
                )
                s.add(
                    TraceabilityLink(
                        id=str(uuid.uuid4()),
                        project_id=project_id,
                        source_type=TraceEntityType.EXECUTION_RUN.value,
                        source_id=run.id,
                        relation=TraceRelation.PROVES.value,
                        target_type=TraceEntityType.BUG.value,
                        target_id=bug_id,
                        created_at=now_iso,
                    )
                )
                s.commit()
                dto = _bug_to_dto(row, project_name=proj_name, module_name=mod.name)
                created_dtos.append(dto)

            self._sse_hub.publish(
                event_type=SseEventType.BUG_DETECTED,
                project_id=project_id,
                execution_run_id=run.id,
                payload={
                    "bug_id": dto.id,
                    "bug_code": dto.bug_code,
                    "severity": dto.severity.value,
                    "bug_status": dto.bug_status.value,
                },
            )

        self._audit.append(
            project_id=project_id,
            actor="agent:bug_detection_agent",
            event_type="bugs.detected",
            target_ref=req.execution_run_id,
            decision=AuditDecision.INFO,
            metadata={
                "created_count": len(created_dtos),
                "deduplicated_count": dedup_count,
                "skipped_non_defect_count": skipped_non_defect,
            },
        )
        return DetectBugsResponse(
            execution_run_id=req.execution_run_id,
            evaluated_cases=len(failing_steps_map),
            created_count=len(created_dtos),
            deduplicated_count=dedup_count,
            skipped_non_defect_count=skipped_non_defect,
            bugs=created_dtos,
        )

    def create_bug_direct_validated(
        self,
        *,
        project_id: str,
        module_id: str,
        source_run_id: str,
        linked_test_case_id: str | None,
        title: str,
        expected_result: str,
        actual_result: str,
        failure_class: FailureClass,
        evidence_artifact_ids: list[str],
        bug_status: BugStatus,
        reproducibility_status: BugReproStatus,
        repro_run_id: str | None,
        severity: BugSeverity = BugSeverity.HIGH,
        priority: TestCasePriority = TestCasePriority.P1,
        by_agent: bool = True,
    ) -> BugReportResponse:
        """Validated direct insert helper enforcing all Phase 7 hard invariants."""
        with self._session_factory() as s:
            proj = repos.get_project(s, project_id)
            mods = {m.id: m for m in repos.list_modules(s, project_id)}
            mod = mods.get(module_id)
            if proj is None or mod is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project or module not found.",
                    http_status=404,
                    retryable=False,
                )
            valid_art_ids = {a.id for a in repos.list_project_artifacts(s, project_id)}
            enforce_bug_creation_invariants(
                evidence_artifact_ids=evidence_artifact_ids,
                valid_project_artifact_ids=valid_art_ids,
                failure_class=failure_class,
                bug_status=bug_status,
                reproducibility_status=reproducibility_status,
                repro_run_id=repro_run_id,
                by_agent=by_agent,
            )
            now_iso = self._clock.now_iso()
            bug_seq = repos.next_bug_seq(s, project_id)
            row = BugReport(
                id=str(uuid.uuid4()),
                project_id=project_id,
                module_id=module_id,
                bug_code=f"BUG-{bug_seq:04d}",
                title=title,
                description=actual_result,
                preconditions="",
                steps_to_reproduce_json="[]",
                expected_result=expected_result,
                actual_result=actual_result,
                severity=severity.value,
                priority=priority.value,
                environment_snapshot_json="{}",
                browser_info_json="{}",
                screenshot_artifact_ids_json=json.dumps(
                    [aid for aid in evidence_artifact_ids if aid in valid_art_ids]
                ),
                execution_log_artifact_id=None,
                execution_logs_excerpt=actual_result[:500],
                reproducibility_status=reproducibility_status.value,
                bug_status=bug_status.value,
                failure_class=failure_class.value,
                source_run_id=source_run_id,
                repro_run_id=repro_run_id,
                retest_run_id=None,
                linked_test_case_id=linked_test_case_id,
                dedup_fingerprint=compute_bug_dedup_fingerprint(
                    module_code=mod.module_code,
                    title=title,
                    linked_test_case_id=linked_test_case_id,
                    failure_class=failure_class,
                ),
                created_at=now_iso,
                updated_at=now_iso,
            )
            s.add(row)
            s.commit()
            return _bug_to_dto(row, project_name=proj.name, module_name=mod.name)

    def list_bugs(
        self,
        project_id: str,
        *,
        bug_status: str | None = None,
        severity: str | None = None,
        module_id: str | None = None,
    ) -> list[BugReportResponse]:
        with self._session_factory() as s:
            proj = repos.get_project(s, project_id)
            if proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            mod_names = {m.id: m.name for m in repos.list_modules(s, project_id)}
            rows = repos.list_bugs(
                s,
                project_id,
                bug_status=bug_status,
                severity=severity,
                module_id=module_id,
            )
            return [
                _bug_to_dto(
                    r,
                    project_name=proj.name,
                    module_name=mod_names.get(r.module_id, "Unknown"),
                )
                for r in rows
            ]

    def get_bug_detail(self, project_id: str, bug_id: str) -> BugDetailResponse:
        with self._session_factory() as s:
            proj = repos.get_project(s, project_id)
            row = repos.get_bug(s, project_id, bug_id)
            if proj is None or row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Bug report not found for project.",
                    http_status=404,
                    retryable=False,
                )
            mod_names = {m.id: m.name for m in repos.list_modules(s, project_id)}
            hist = repos.list_bug_history(s, project_id, bug_id)
            base = _bug_to_dto(
                row,
                project_name=proj.name,
                module_name=mod_names.get(row.module_id, "Unknown"),
            )
            return BugDetailResponse(
                **base.model_dump(),
                status_history=[_hist_to_dto(h) for h in hist],
            )

    def update_bug_status(
        self, project_id: str, bug_id: str, req: BugStatusUpdateRequest
    ) -> BugDetailResponse:
        actor = req.actor.strip()
        if not actor or actor.lower().startswith("agent:") or actor.lower() == "system":
            raise VtronError(
                ErrorCode.REPRO_REQUIRED_FOR_CONFIRMED,
                "Bug status overrides require a non-agent human actor.",
                retryable=False,
            )
        now_iso = self._clock.now_iso()
        human_override_no_repro = False
        with self._session_factory() as s:
            row = repos.get_bug(s, project_id, bug_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Bug report not found for project.",
                    http_status=404,
                    retryable=False,
                )
            prev_status = row.bug_status
            if (
                req.to_status == BugStatus.CONFIRMED
                and (
                    not row.repro_run_id
                    or row.reproducibility_status != BugReproStatus.REPRODUCED_CONSISTENT.value
                )
            ):
                human_override_no_repro = True

            row.bug_status = req.to_status.value
            row.updated_at = now_iso
            s.add(
                BugStatusHistory(
                    id=str(uuid.uuid4()),
                    project_id=project_id,
                    bug_id=row.id,
                    from_status=prev_status,
                    to_status=req.to_status.value,
                    actor=actor,
                    note=req.note,
                    linked_run_id=None,
                    changed_at=now_iso,
                )
            )
            s.commit()
            bug_code = row.bug_code

        self._audit.append(
            project_id=project_id,
            actor=actor,
            event_type=(
                "bug.human_confirmed_without_repro"
                if human_override_no_repro
                else "bug.status_updated"
            ),
            target_ref=bug_code,
            decision=AuditDecision.WARN if human_override_no_repro else AuditDecision.INFO,
            metadata={"from": prev_status, "to": req.to_status.value, "note": req.note[:200]},
        )
        return self.get_bug_detail(project_id, bug_id)

    async def retest_bug(
        self, project_id: str, bug_id: str, req: BugRetestRequest
    ) -> BugRetestResponse:
        with self._session_factory() as s:
            row = repos.get_bug(s, project_id, bug_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Bug report not found for project.",
                    http_status=404,
                    retryable=False,
                )
            if not row.linked_test_case_id:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Bug report has no linked test case for automated retest.",
                    retryable=False,
                )
            src_run = repos.get_execution_run(s, project_id, row.source_run_id)
            if src_run is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Source execution run missing for bug retest.",
                    retryable=False,
                )
            prev_status = BugStatus(row.bug_status)
            tc_id = row.linked_test_case_id
            env_id = src_run.environment_id

        browser = req.browser_matrix[0] if req.browser_matrix else BrowserEngine.CHROMIUM
        retest_run_id, statuses = await self._run_bounded_replay(
            project_id=project_id,
            environment_id=env_id,
            test_case_id=tc_id,
            run_type=ExecutionRunType.BUG_RETEST,
            replay_count=1,
            browser_name=browser,
        )
        exec_status = ExecutionStatus(statuses[0]) if statuses else ExecutionStatus.BLOCKED
        if exec_status == ExecutionStatus.PASS:
            new_status = BugStatus.VERIFIED_FIXED
        elif exec_status == ExecutionStatus.FAIL:
            new_status = BugStatus.REOPENED
        else:
            new_status = prev_status

        now_iso = self._clock.now_iso()
        with self._session_factory() as s:
            proj = repos.get_project(s, project_id)
            row = repos.get_bug(s, project_id, bug_id)
            assert proj is not None and row is not None
            mod_names = {m.id: m.name for m in repos.list_modules(s, project_id)}
            row.retest_run_id = retest_run_id
            row.bug_status = new_status.value
            row.updated_at = now_iso
            s.add(
                BugStatusHistory(
                    id=str(uuid.uuid4()),
                    project_id=project_id,
                    bug_id=row.id,
                    from_status=prev_status.value,
                    to_status=new_status.value,
                    actor="agent:bug_detection_agent",
                    note=f"Automated retest run {retest_run_id[:8]} finished {exec_status.value}",
                    linked_run_id=retest_run_id,
                    changed_at=now_iso,
                )
            )
            s.add(
                TraceabilityLink(
                    id=str(uuid.uuid4()),
                    project_id=project_id,
                    source_type=TraceEntityType.EXECUTION_RUN.value,
                    source_id=retest_run_id,
                    relation=TraceRelation.RETESTS.value,
                    target_type=TraceEntityType.BUG.value,
                    target_id=row.id,
                    created_at=now_iso,
                )
            )
            s.commit()
            dto = _bug_to_dto(
                row,
                project_name=proj.name,
                module_name=mod_names.get(row.module_id, "Unknown"),
            )

        self._audit.append(
            project_id=project_id,
            actor="agent:bug_detection_agent",
            event_type="bug.retested",
            target_ref=dto.bug_code,
            decision=AuditDecision.INFO,
            metadata={"exec_status": exec_status.value, "new_status": new_status.value},
        )
        return BugRetestResponse(
            bug=dto,
            retest_run_id=retest_run_id,
            retest_execution_status=exec_status,
            previous_bug_status=prev_status,
            new_bug_status=new_status,
        )
