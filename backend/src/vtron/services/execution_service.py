"""Phase 6: Execution orchestration, run lifecycle (pause/resume/cancel), & HITL approvals."""

from __future__ import annotations

import asyncio
import json
import uuid

from sqlalchemy.orm import Session, sessionmaker

from vtron.agents.test_execution import execute_test_case_11_steps
from vtron.browser.context_factory import EncryptedSessionStore
from vtron.browser.engine_pool import PlaywrightEnginePool
from vtron.clock import Clock
from vtron.config import Settings
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.models import ApprovalRequest, ExecutionRun, TestExecutionStep
from vtron.errors import ErrorCode, VtronError
from vtron.events.sse_hub import SseHub
from vtron.schemas.enums import (
    ApprovalRequestStatus,
    ApprovalRequestType,
    AuditDecision,
    BrowserEngine,
    EnvironmentType,
    ExecutionRunStatus,
    ExecutionRunType,
    ExecutionStatus,
    FailureClass,
    SseEventType,
    StepStatus,
)
from vtron.schemas.wave1 import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalRequestResponse,
    ExecutionDetailResponse,
    ExecutionRunResponse,
    ExecutionStepResponse,
    StartExecutionRequest,
)
from vtron.security.action_safety_gate import issue_approval_token_on_human_decision
from vtron.security.artifact_store import LocalArtifactStore
from vtron.security.vault import CredentialVault
from vtron.services.db_connection_service import DbConnectionService
from vtron.services.url_analyzer import build_ssrf_guard


def _run_to_dto(row: ExecutionRun) -> ExecutionRunResponse:
    return ExecutionRunResponse(
        id=row.id,
        project_id=row.project_id,
        environment_id=row.environment_id,
        test_plan_id=row.test_plan_id,
        regression_suite_id=row.regression_suite_id,
        job_id=row.job_id,
        run_code=row.run_code,
        run_type=ExecutionRunType(row.run_type),
        browser_matrix=json.loads(row.browser_matrix_json),
        suite_config=json.loads(row.suite_config_json),
        status=ExecutionRunStatus(row.status),
        total_cases=row.total_cases,
        passed_count=row.passed_count,
        failed_count=row.failed_count,
        blocked_count=row.blocked_count,
        not_executed_count=row.not_executed_count,
        llm_tokens_used=row.llm_tokens_used,
        llm_cost_usd=row.llm_cost_usd,
        started_at=row.started_at,
        completed_at=row.completed_at,
        summary_text=row.summary_text,
    )


def _step_to_dto(row: TestExecutionStep) -> ExecutionStepResponse:
    return ExecutionStepResponse(
        id=row.id,
        execution_run_id=row.execution_run_id,
        test_case_id=row.test_case_id,
        browser_name=BrowserEngine(row.browser_name),
        browser_version=row.browser_version,
        viewport=row.viewport,
        step_no=row.step_no,
        loop_phase=row.loop_phase,
        action_name=row.action_name,
        target_summary=row.target_summary,
        status=StepStatus(row.status),
        assertion_executed=bool(row.assertion_executed),
        assertion_result=(
            json.loads(row.assertion_result_json) if row.assertion_result_json else None
        ),
        failure_class=FailureClass(row.failure_class) if row.failure_class else None,
        error_message=row.error_message,
        duration_ms=row.duration_ms,
        screenshot_artifact_id=row.screenshot_artifact_id,
        log_excerpt_redacted=row.log_excerpt_redacted,
        retry_count=row.retry_count,
        flaky_hint=bool(row.flaky_hint),
        created_at=row.created_at,
    )


def _approval_req_to_dto(row: ApprovalRequest) -> ApprovalRequestResponse:
    return ApprovalRequestResponse(
        id=row.id,
        project_id=row.project_id,
        execution_run_id=row.execution_run_id,
        job_id=row.job_id,
        request_type=ApprovalRequestType(row.request_type),
        requested_by_agent=row.requested_by_agent,
        summary=row.summary,
        action_payload_redacted=json.loads(row.action_payload_redacted_json),
        risk_reason=row.risk_reason,
        status=ApprovalRequestStatus(row.status),
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        expires_at=row.expires_at,
    )


class ExecutionService:
    """Runs approved test cases through Agent 5's 11-step loop with SSE & Kill Switch."""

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
        self._cancelled_runs: set[str] = set()
        self._paused_runs: set[str] = set()
        self._active_tasks: dict[str, asyncio.Task[None]] = {}

    async def start_execution(
        self, project_id: str, req: StartExecutionRequest
    ) -> ExecutionDetailResponse:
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
            env = (
                repos.get_environment(session, project_id, req.environment_id)
                if req.environment_id
                else repos.get_default_environment(session, project_id)
            )
            if env is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Environment not found.",
                    http_status=404,
                    retryable=False,
                )
            all_cases = repos.list_test_cases(session, project_id)
            if req.test_case_ids:
                wanted = set(req.test_case_ids)
                selected = [c for c in all_cases if c.id in wanted]
            else:
                selected = [c for c in all_cases if c.approval_state == "approved"]
            if not selected:
                raise VtronError(
                    ErrorCode.UNAPPROVED_TEST_CASE,
                    "No approved test cases selected for execution.",
                    "Approve at least one test case before starting an execution run.",
                )

            run_seq = repos.next_run_seq(session, project_id)
            run_id = str(uuid.uuid4())
            run_code = f"RUN-{run_seq:04d}"
            browser_list = [b.value for b in req.browser_matrix] or [BrowserEngine.CHROMIUM.value]
            row = ExecutionRun(
                id=run_id,
                project_id=project_id,
                environment_id=env.id,
                test_plan_id=req.test_plan_id,
                regression_suite_id=None,
                job_id=None,
                run_code=run_code,
                run_type=req.run_type.value,
                browser_matrix_json=json.dumps(browser_list),
                suite_config_json=req.suite_config.model_dump_json(),
                status=ExecutionRunStatus.RUNNING.value,
                total_cases=len(selected) * len(browser_list),
                passed_count=0,
                failed_count=0,
                blocked_count=0,
                not_executed_count=len(selected) * len(browser_list),
                llm_tokens_used=0,
                llm_cost_usd=0.0,
                started_at=now_iso,
                completed_at=None,
                summary_text=None,
            )
            session.add(row)
            session.commit()

            env_id = env.id
            env_type = EnvironmentType(env.env_type)
            base_url = env.base_url
            allowed_origins = json.loads(env.allowed_origins_json)
            allow_self_signed = bool(env.allow_self_signed_tls)
            rate_limit_rps = env.rate_limit_rps
            prod_expires_at = env.prod_expires_at
            prod_revoked_at = env.prod_revoked_at
            login_post_paths = tuple(json.loads(env.login_post_paths_json))
            case_ids = [c.id for c in selected]

        async def _execute_all() -> None:
            ssrf_guard = build_ssrf_guard(
                vtron_port=self._settings.port,
                base_url=base_url,
                allowed_origins=allowed_origins,
            )
            passed = 0
            failed = 0
            blocked = 0
            not_exec = len(case_ids) * len(req.browser_matrix)
            uploads_root = self._settings.data_dir / "synthetic-uploads"

            async def _emit(ev_name: str, payload: dict[str, object]) -> None:
                ev_type = SseEventType(ev_name)
                self._sse_hub.publish(
                    event_type=ev_type,
                    project_id=project_id,
                    execution_run_id=run_id,
                    payload=payload,
                )

            try:
                for b_engine in req.browser_matrix:
                    for tc_id in case_ids:
                        if run_id in self._cancelled_runs:
                            break
                        if run_id in self._paused_runs:
                            with self._session_factory() as s:
                                r = repos.get_execution_run(s, project_id, run_id)
                                if r is not None:
                                    r.status = ExecutionRunStatus.PAUSED.value
                                    s.commit()
                            return

                        with self._session_factory() as s:
                            tc = repos.get_test_case(s, project_id, tc_id)
                            if tc is None:
                                continue
                            latest_app = repos.get_latest_test_approval(s, project_id, tc.id)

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
                            environment_id=env_id,
                            env_type=env_type,
                            base_url=base_url,
                            allow_self_signed_tls=allow_self_signed,
                            rate_limit_rps=rate_limit_rps,
                            prod_expires_at=prod_expires_at,
                            prod_revoked_at=prod_revoked_at,
                            login_post_paths=login_post_paths,
                            execution_run_id=run_id,
                            case=tc,
                            latest_approval=latest_app,
                            browser_name=b_engine,
                            max_steps=req.max_steps_per_test,
                            max_retries=req.max_retries_per_step,
                            persist_session_state=req.suite_config.persist_session_state,
                            uploads_root=uploads_root,
                            cancel_check=lambda: run_id in self._cancelled_runs,
                            emit_event=_emit,
                        )
                        not_exec = max(0, not_exec - 1)
                        if res.execution_status == ExecutionStatus.PASS:
                            passed += 1
                        elif res.execution_status == ExecutionStatus.BLOCKED:
                            blocked += 1
                        else:
                            failed += 1

                        await _emit(
                            SseEventType.METRICS_UPDATED.value,
                            {
                                "passed_count": passed,
                                "failed_count": failed,
                                "blocked_count": blocked,
                                "not_executed_count": not_exec,
                            },
                        )

                final_status = (
                    ExecutionRunStatus.CANCELLED
                    if run_id in self._cancelled_runs
                    else ExecutionRunStatus.COMPLETED
                )
                with self._session_factory() as s:
                    r = repos.get_execution_run(s, project_id, run_id)
                    if r is not None:
                        r.status = final_status.value
                        r.passed_count = passed
                        r.failed_count = failed
                        r.blocked_count = blocked
                        r.not_executed_count = not_exec
                        r.completed_at = self._clock.now_iso()
                        r.summary_text = (
                            f"Passed: {passed}, Failed: {failed}, Blocked: {blocked}, "
                            f"Not Executed: {not_exec}"
                        )
                        s.commit()

                self._sse_hub.publish(
                    event_type=SseEventType.RUN_STATUS,
                    project_id=project_id,
                    execution_run_id=run_id,
                    payload={"status": final_status.value, "passed": passed, "failed": failed},
                )
            except Exception as exc:
                with self._session_factory() as s:
                    r = repos.get_execution_run(s, project_id, run_id)
                    if r is not None:
                        r.status = ExecutionRunStatus.FAILED.value
                        r.completed_at = self._clock.now_iso()
                        r.summary_text = f"Execution failed: {type(exc).__name__}"
                        s.commit()
            finally:
                self._active_tasks.pop(run_id, None)

        if req.run_async:
            task = asyncio.create_task(_execute_all())
            self._active_tasks[run_id] = task
        else:
            await _execute_all()

        self._audit.append(
            project_id=project_id,
            actor="agent:test_execution_agent",
            event_type="execution.started",
            target_ref=run_code,
            decision=AuditDecision.INFO,
            metadata={"cases": len(case_ids), "browsers": browser_list, "async": req.run_async},
        )
        return self.get_execution_detail(project_id, run_id)

    def list_executions(self, project_id: str) -> list[ExecutionRunResponse]:
        with self._session_factory() as session:
            rows = repos.list_execution_runs(session, project_id)
            return [_run_to_dto(r) for r in rows]

    def get_execution_detail(self, project_id: str, run_id: str) -> ExecutionDetailResponse:
        with self._session_factory() as session:
            row = repos.get_execution_run(session, project_id, run_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Execution run not found for project.",
                    http_status=404,
                    retryable=False,
                )
            steps = repos.list_execution_steps(session, project_id, run_id)
            base = _run_to_dto(row)
            return ExecutionDetailResponse(
                **base.model_dump(),
                steps=[_step_to_dto(st) for st in steps],
            )

    def pause_execution(self, project_id: str, run_id: str) -> ExecutionRunResponse:
        self._paused_runs.add(run_id)
        with self._session_factory() as session:
            row = repos.get_execution_run(session, project_id, run_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Execution run not found.",
                    http_status=404,
                    retryable=False,
                )
            row.status = ExecutionRunStatus.PAUSED.value
            session.commit()
            return _run_to_dto(row)

    def resume_execution(self, project_id: str, run_id: str) -> ExecutionRunResponse:
        self._paused_runs.discard(run_id)
        with self._session_factory() as session:
            row = repos.get_execution_run(session, project_id, run_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Execution run not found.",
                    http_status=404,
                    retryable=False,
                )
            row.status = ExecutionRunStatus.RUNNING.value
            session.commit()
            return _run_to_dto(row)

    def cancel_execution(self, project_id: str, run_id: str) -> ExecutionRunResponse:
        self._cancelled_runs.add(run_id)
        task = self._active_tasks.pop(run_id, None)
        if task is not None:
            task.cancel()
        with self._session_factory() as session:
            row = repos.get_execution_run(session, project_id, run_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Execution run not found.",
                    http_status=404,
                    retryable=False,
                )
            row.status = ExecutionRunStatus.CANCELLED.value
            row.completed_at = self._clock.now_iso()
            session.commit()
            return _run_to_dto(row)

    async def abort_all(self) -> int:
        """Called by global kill switch to stop all running execution tasks."""
        count = 0
        for run_id in list(self._active_tasks.keys()):
            self._cancelled_runs.add(run_id)
            task = self._active_tasks.pop(run_id, None)
            if task is not None:
                task.cancel()
                count += 1
        return count

    def list_approvals(
        self, project_id: str, *, status: str | None = None
    ) -> list[ApprovalRequestResponse]:
        with self._session_factory() as session:
            rows = repos.list_approval_requests(session, project_id, status=status)
            return [_approval_req_to_dto(r) for r in rows]

    def decide_approval(
        self, project_id: str, req_id: str, body: ApprovalDecisionRequest
    ) -> ApprovalDecisionResponse:
        with self._session_factory() as session:
            row = repos.get_approval_request(session, project_id, req_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Approval request not found for project.",
                    http_status=404,
                    retryable=False,
                )
            raw_token = issue_approval_token_on_human_decision(
                session,
                row=row,
                decision=body.decision,
                decided_by=body.decided_by,
                clock=self._clock,
            )
            session.commit()
            dto = _approval_req_to_dto(row)

        self._audit.append(
            project_id=project_id,
            actor=body.decided_by,
            event_type="approval_request.decided",
            target_ref=req_id,
            decision=(
                AuditDecision.APPROVED if body.decision == "approved" else AuditDecision.DENY
            ),
            metadata={"decision": body.decision},
        )
        return ApprovalDecisionResponse(request=dto, single_use_token=raw_token)
