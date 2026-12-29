"""Strictly project_id-scoped SQLAlchemy repositories."""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from vtron.db.models import (
    AnalysisSnapshot,
    ApiEndpoint,
    ApprovalRequest,
    AuditEvent,
    BugReport,
    BugStatusHistory,
    CrawlSession,
    CredentialVaultEntry,
    DbConnection,
    DiffFinding,
    Environment,
    EvidenceArtifact,
    ExecutionRun,
    InteractiveElement,
    Job,
    KnowledgeMap,
    Module,
    PageNode,
    Project,
    RegressionSuite,
    RegressionSuiteCase,
    ReportArtifact,
    TestApproval,
    TestCase,
    TestExecutionStep,
    TestPlan,
    TraceabilityLink,
    TraceSpan,
    VcsWebhookConfig,
    Workflow,
    WorkflowEdge,
)


def create_project(session: Session, project: Project) -> Project:
    session.add(project)
    session.flush()
    return project


def get_project(session: Session, project_id: str) -> Project | None:
    return session.get(Project, project_id)


def list_projects(session: Session) -> Sequence[Project]:
    stmt = select(Project).order_by(Project.created_at.desc())
    return session.scalars(stmt).all()


def get_environment(session: Session, project_id: str, env_id: str) -> Environment | None:
    stmt = select(Environment).where(
        Environment.project_id == project_id,
        Environment.id == env_id,
    )
    return session.scalar(stmt)


def get_default_environment(session: Session, project_id: str) -> Environment | None:
    stmt = (
        select(Environment)
        .where(Environment.project_id == project_id)
        .order_by(Environment.is_default.desc(), Environment.created_at.asc())
        .limit(1)
    )
    return session.scalar(stmt)


def list_environments(session: Session, project_id: str) -> Sequence[Environment]:
    stmt = (
        select(Environment)
        .where(Environment.project_id == project_id)
        .order_by(Environment.is_default.desc(), Environment.created_at.asc())
    )
    return session.scalars(stmt).all()


def list_credentials(session: Session, project_id: str) -> Sequence[CredentialVaultEntry]:
    stmt = (
        select(CredentialVaultEntry)
        .where(CredentialVaultEntry.project_id == project_id)
        .order_by(CredentialVaultEntry.created_at.asc())
    )
    return session.scalars(stmt).all()


def get_credential_by_handle(
    session: Session, project_id: str, handle_label: str
) -> CredentialVaultEntry | None:
    stmt = select(CredentialVaultEntry).where(
        CredentialVaultEntry.project_id == project_id,
        CredentialVaultEntry.handle_label == handle_label,
    )
    return session.scalar(stmt)


def get_latest_analysis(session: Session, project_id: str) -> AnalysisSnapshot | None:
    stmt = (
        select(AnalysisSnapshot)
        .where(AnalysisSnapshot.project_id == project_id)
        .order_by(AnalysisSnapshot.created_at.desc())
        .limit(1)
    )
    return session.scalar(stmt)


def get_artifact(session: Session, project_id: str, artifact_id: str) -> EvidenceArtifact | None:
    stmt = select(EvidenceArtifact).where(
        EvidenceArtifact.project_id == project_id,
        EvidenceArtifact.id == artifact_id,
    )
    return session.scalar(stmt)


def cancel_active_jobs_for_project(session: Session, project_id: str, now_iso: str) -> int:
    stmt = (
        update(Job)
        .where(
            Job.project_id == project_id,
            Job.status.in_(("queued", "running", "paused")),
        )
        .values(status="cancelled", updated_at=now_iso, error_summary="Project cancelled/deleted.")
    )
    result = session.execute(stmt)
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def cancel_all_active_jobs(session: Session, now_iso: str) -> int:
    stmt = (
        update(Job)
        .where(Job.status.in_(("queued", "running", "paused")))
        .values(status="cancelled", updated_at=now_iso, error_summary="Global kill switch engaged.")
    )
    result = session.execute(stmt)
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def count_audit_events_for_project(session: Session, project_id: str) -> int:
    stmt = select(func.count()).select_from(AuditEvent).where(AuditEvent.project_id == project_id)
    return int(session.scalar(stmt) or 0)


def count_all_audit_events(session: Session) -> int:
    stmt = select(func.count()).select_from(AuditEvent)
    return int(session.scalar(stmt) or 0)


def list_audit_events(
    session: Session, *, project_id: str | None = None, limit: int = 100
) -> Sequence[AuditEvent]:
    bounded = max(1, min(limit, 500))
    stmt = select(AuditEvent)
    if project_id is not None:
        stmt = stmt.where(AuditEvent.project_id == project_id)
    stmt = stmt.order_by(AuditEvent.seq.desc()).limit(bounded)
    return session.scalars(stmt).all()


def daily_llm_spend_usd(session: Session, day_prefix_utc: str) -> float:
    stmt = select(func.coalesce(func.sum(TraceSpan.cost_usd), 0.0)).where(
        TraceSpan.started_at.like(f"{day_prefix_utc}%")
    )
    return float(session.scalar(stmt) or 0.0)


def record_trace_span(
    session: Session,
    *,
    project_id: str | None,
    name: str,
    status: str,
    started_at: str,
    latency_ms: int = 0,
    agent_id: str | None = None,
    model_name: str | None = None,
    prompt_version: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cost_usd: float | None = None,
    error_code: str | None = None,
    attributes: dict[str, object] | None = None,
) -> TraceSpan:
    span = TraceSpan(
        id=str(uuid.uuid4()),
        project_id=project_id,
        trace_id=str(uuid.uuid4()),
        span_id=uuid.uuid4().hex[:16],
        parent_span_id=None,
        name=name,
        agent_id=agent_id,
        model_name=model_name,
        prompt_version=prompt_version,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
        status=status,
        error_code=error_code,
        attributes_redacted_json=json.dumps(attributes or {}, separators=(",", ":")),
        started_at=started_at,
    )
    session.add(span)
    session.flush()
    return span


def recover_orphaned_runs(session: Session, now_iso: str) -> tuple[int, int]:
    """Crash recovery: mark orphaned running/queued jobs interrupted and crawl_sessions failed."""
    job_res = session.execute(
        update(Job)
        .where(Job.status.in_(("running", "queued")))
        .values(
            status="interrupted",
            error_summary="Interrupted by server restart.",
            updated_at=now_iso,
        )
    )
    crawl_res = session.execute(
        update(CrawlSession)
        .where(CrawlSession.status.in_(("running", "pending")))
        .values(
            status="failed",
            error_summary="Interrupted by server restart.",
            completed_at=now_iso,
            updated_at=now_iso,
        )
    )
    return int(job_res.rowcount or 0), int(crawl_res.rowcount or 0)  # type: ignore[attr-defined]


def count_pending_jobs(session: Session) -> int:
    stmt = select(func.count()).select_from(Job).where(Job.status == "queued")
    return int(session.scalar(stmt) or 0)


def count_active_runs(session: Session) -> int:
    stmt = select(func.count()).select_from(Job).where(Job.status.in_(("queued", "running")))
    return int(session.scalar(stmt) or 0)


def count_completed_crawl_sessions(session: Session) -> int:
    stmt = select(func.count()).select_from(CrawlSession).where(CrawlSession.status == "completed")
    return int(session.scalar(stmt) or 0)


def get_job(session: Session, project_id: str, job_id: str) -> Job | None:
    stmt = select(Job).where(Job.project_id == project_id, Job.id == job_id)
    return session.scalar(stmt)


def next_knowledge_map_version(session: Session, project_id: str, environment_id: str) -> int:
    stmt = select(func.coalesce(func.max(KnowledgeMap.version), 0)).where(
        KnowledgeMap.project_id == project_id,
        KnowledgeMap.environment_id == environment_id,
    )
    return int(session.scalar(stmt) or 0) + 1


def get_latest_knowledge_map(
    session: Session, project_id: str, environment_id: str
) -> KnowledgeMap | None:
    stmt = (
        select(KnowledgeMap)
        .where(
            KnowledgeMap.project_id == project_id,
            KnowledgeMap.environment_id == environment_id,
            KnowledgeMap.is_latest == 1,
        )
        .order_by(KnowledgeMap.version.desc())
        .limit(1)
    )
    return session.scalar(stmt)


def list_knowledge_maps(
    session: Session, project_id: str, *, environment_id: str | None = None
) -> Sequence[KnowledgeMap]:
    stmt = select(KnowledgeMap).where(KnowledgeMap.project_id == project_id)
    if environment_id is not None:
        stmt = stmt.where(KnowledgeMap.environment_id == environment_id)
    stmt = stmt.order_by(KnowledgeMap.version.desc(), KnowledgeMap.created_at.desc())
    return session.scalars(stmt).all()


def get_knowledge_map(session: Session, project_id: str, map_id: str) -> KnowledgeMap | None:
    stmt = select(KnowledgeMap).where(
        KnowledgeMap.project_id == project_id,
        KnowledgeMap.id == map_id,
    )
    return session.scalar(stmt)


def mark_knowledge_map_latest(
    session: Session, project_id: str, environment_id: str, map_id: str
) -> None:
    session.execute(
        update(KnowledgeMap)
        .where(
            KnowledgeMap.project_id == project_id,
            KnowledgeMap.environment_id == environment_id,
            KnowledgeMap.id != map_id,
        )
        .values(is_latest=0)
    )
    session.execute(
        update(KnowledgeMap)
        .where(
            KnowledgeMap.project_id == project_id,
            KnowledgeMap.id == map_id,
        )
        .values(is_latest=1)
    )


def get_crawl_session(
    session: Session, project_id: str, session_id: str
) -> CrawlSession | None:
    stmt = select(CrawlSession).where(
        CrawlSession.project_id == project_id,
        CrawlSession.id == session_id,
    )
    return session.scalar(stmt)


def list_crawl_sessions(session: Session, project_id: str) -> Sequence[CrawlSession]:
    stmt = (
        select(CrawlSession)
        .where(CrawlSession.project_id == project_id)
        .order_by(CrawlSession.created_at.desc())
    )
    return session.scalars(stmt).all()


def list_page_nodes(
    session: Session,
    project_id: str,
    knowledge_map_id: str,
    *,
    offset: int = 0,
    limit: int = 50,
) -> tuple[Sequence[PageNode], int]:
    total_stmt = (
        select(func.count())
        .select_from(PageNode)
        .where(
            PageNode.project_id == project_id,
            PageNode.knowledge_map_id == knowledge_map_id,
        )
    )
    total = int(session.scalar(total_stmt) or 0)
    stmt = (
        select(PageNode)
        .where(
            PageNode.project_id == project_id,
            PageNode.knowledge_map_id == knowledge_map_id,
        )
        .order_by(PageNode.depth.asc(), PageNode.created_at.asc())
        .offset(max(0, offset))
        .limit(max(1, min(limit, 200)))
    )
    return session.scalars(stmt).all(), total


def list_interactive_elements_for_pages(
    session: Session,
    project_id: str,
    page_ids: Sequence[str],
    *,
    knowledge_map_id: str | None = None,
) -> tuple[Sequence[InteractiveElement], int]:
    total_stmt = (
        select(func.count())
        .select_from(InteractiveElement)
        .join(
            PageNode,
            (InteractiveElement.project_id == PageNode.project_id)
            & (InteractiveElement.page_node_id == PageNode.id),
        )
        .where(InteractiveElement.project_id == project_id)
    )
    if knowledge_map_id is not None:
        total_stmt = total_stmt.where(PageNode.knowledge_map_id == knowledge_map_id)
    total = int(session.scalar(total_stmt) or 0)
    if not page_ids:
        return [], total
    stmt = (
        select(InteractiveElement)
        .where(
            InteractiveElement.project_id == project_id,
            InteractiveElement.page_node_id.in_(list(page_ids)),
        )
        .order_by(InteractiveElement.page_node_id.asc(), InteractiveElement.created_at.asc())
    )
    return session.scalars(stmt).all(), total


def list_workflow_edges(
    session: Session,
    project_id: str,
    knowledge_map_id: str,
    *,
    limit: int = 200,
) -> tuple[Sequence[WorkflowEdge], int]:
    total_stmt = (
        select(func.count())
        .select_from(WorkflowEdge)
        .where(
            WorkflowEdge.project_id == project_id,
            WorkflowEdge.knowledge_map_id == knowledge_map_id,
        )
    )
    total = int(session.scalar(total_stmt) or 0)
    stmt = (
        select(WorkflowEdge)
        .where(
            WorkflowEdge.project_id == project_id,
            WorkflowEdge.knowledge_map_id == knowledge_map_id,
        )
        .order_by(WorkflowEdge.created_at.asc())
        .limit(max(1, min(limit, 500)))
    )
    return session.scalars(stmt).all(), total


def list_api_endpoints(
    session: Session,
    project_id: str,
    knowledge_map_id: str,
    *,
    limit: int = 200,
) -> tuple[Sequence[ApiEndpoint], int]:
    total_stmt = (
        select(func.count())
        .select_from(ApiEndpoint)
        .where(
            ApiEndpoint.project_id == project_id,
            ApiEndpoint.knowledge_map_id == knowledge_map_id,
        )
    )
    total = int(session.scalar(total_stmt) or 0)
    stmt = (
        select(ApiEndpoint)
        .where(
            ApiEndpoint.project_id == project_id,
            ApiEndpoint.knowledge_map_id == knowledge_map_id,
        )
        .order_by(ApiEndpoint.path_template.asc(), ApiEndpoint.method.asc())
        .limit(max(1, min(limit, 500)))
    )
    return session.scalars(stmt).all(), total


def cancel_active_crawls_for_project(session: Session, project_id: str, now_iso: str) -> int:
    stmt = (
        update(CrawlSession)
        .where(
            CrawlSession.project_id == project_id,
            CrawlSession.status.in_(("pending", "running", "paused", "paused_auth")),
        )
        .values(
            status="cancelled",
            completed_at=now_iso,
            updated_at=now_iso,
            error_summary="Project cancelled/deleted.",
        )
    )
    result = session.execute(stmt)
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def cancel_all_active_crawls(session: Session, now_iso: str) -> int:
    stmt = (
        update(CrawlSession)
        .where(CrawlSession.status.in_(("pending", "running", "paused", "paused_auth")))
        .values(
            status="cancelled",
            completed_at=now_iso,
            updated_at=now_iso,
            error_summary="Global kill switch engaged.",
        )
    )
    result = session.execute(stmt)
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def get_project_artifact_by_sha(
    session: Session, project_id: str, sha256_hash: str
) -> EvidenceArtifact | None:
    stmt = (
        select(EvidenceArtifact)
        .where(
            EvidenceArtifact.project_id == project_id,
            EvidenceArtifact.sha256_hash == sha256_hash,
        )
        .limit(1)
    )
    return session.scalar(stmt)


# ---------------------------------------------------------------------------
# Wave 1 (Phases 3-6) project_id-scoped repository helpers
# ---------------------------------------------------------------------------


def get_latest_knowledge_map_for_project(
    session: Session, project_id: str
) -> KnowledgeMap | None:
    stmt = (
        select(KnowledgeMap)
        .where(KnowledgeMap.project_id == project_id, KnowledgeMap.is_latest == 1)
        .order_by(KnowledgeMap.created_at.desc(), KnowledgeMap.version.desc())
        .limit(1)
    )
    return session.scalar(stmt)


def list_all_page_nodes(
    session: Session, project_id: str, knowledge_map_id: str
) -> Sequence[PageNode]:
    stmt = (
        select(PageNode)
        .where(
            PageNode.project_id == project_id,
            PageNode.knowledge_map_id == knowledge_map_id,
        )
        .order_by(PageNode.depth.asc(), PageNode.url_template.asc(), PageNode.created_at.asc())
    )
    return session.scalars(stmt).all()


def list_modules(
    session: Session, project_id: str, *, knowledge_map_id: str | None = None
) -> Sequence[Module]:
    stmt = select(Module).where(Module.project_id == project_id)
    if knowledge_map_id is not None:
        stmt = stmt.where(Module.knowledge_map_id == knowledge_map_id)
    stmt = stmt.order_by(Module.module_code.asc())
    return session.scalars(stmt).all()


def list_workflows(
    session: Session, project_id: str, *, knowledge_map_id: str | None = None
) -> Sequence[Workflow]:
    stmt = select(Workflow).where(Workflow.project_id == project_id)
    if knowledge_map_id is not None:
        stmt = stmt.where(Workflow.knowledge_map_id == knowledge_map_id)
    stmt = stmt.order_by(Workflow.workflow_code.asc())
    return session.scalars(stmt).all()


def list_test_plans(session: Session, project_id: str) -> Sequence[TestPlan]:
    stmt = (
        select(TestPlan)
        .where(TestPlan.project_id == project_id)
        .order_by(TestPlan.created_at.desc())
    )
    return session.scalars(stmt).all()


def get_test_plan(session: Session, project_id: str, plan_id: str) -> TestPlan | None:
    stmt = select(TestPlan).where(
        TestPlan.project_id == project_id,
        TestPlan.id == plan_id,
    )
    return session.scalar(stmt)


def list_db_connections(
    session: Session, project_id: str, *, environment_id: str | None = None
) -> Sequence[DbConnection]:
    stmt = select(DbConnection).where(DbConnection.project_id == project_id)
    if environment_id is not None:
        stmt = stmt.where(DbConnection.environment_id == environment_id)
    stmt = stmt.order_by(DbConnection.created_at.asc())
    return session.scalars(stmt).all()


def get_db_connection(session: Session, project_id: str, conn_id: str) -> DbConnection | None:
    stmt = select(DbConnection).where(
        DbConnection.project_id == project_id,
        DbConnection.id == conn_id,
    )
    return session.scalar(stmt)


def get_latest_test_approval(
    session: Session, project_id: str, test_case_id: str
) -> TestApproval | None:
    stmt = (
        select(TestApproval)
        .where(
            TestApproval.project_id == project_id,
            TestApproval.test_case_id == test_case_id,
        )
        .order_by(TestApproval.decided_at.desc(), TestApproval.id.desc())
        .limit(1)
    )
    return session.scalar(stmt)


def list_test_cases(
    session: Session,
    project_id: str,
    *,
    module_id: str | None = None,
    approval_state: str | None = None,
    execution_status: str | None = None,
    priority: str | None = None,
) -> Sequence[TestCase]:
    stmt = select(TestCase).where(TestCase.project_id == project_id)
    if module_id is not None:
        stmt = stmt.where(TestCase.module_id == module_id)
    if approval_state is not None:
        stmt = stmt.where(TestCase.approval_state == approval_state)
    if execution_status is not None:
        stmt = stmt.where(TestCase.execution_status == execution_status)
    if priority is not None:
        stmt = stmt.where(TestCase.priority == priority)
    stmt = stmt.order_by(TestCase.tc_code.asc())
    return session.scalars(stmt).all()


def get_test_case(session: Session, project_id: str, case_id: str) -> TestCase | None:
    stmt = select(TestCase).where(
        TestCase.project_id == project_id,
        TestCase.id == case_id,
    )
    return session.scalar(stmt)


def list_execution_runs(session: Session, project_id: str) -> Sequence[ExecutionRun]:
    stmt = (
        select(ExecutionRun)
        .where(ExecutionRun.project_id == project_id)
        .order_by(ExecutionRun.started_at.desc(), ExecutionRun.run_code.desc())
    )
    return session.scalars(stmt).all()


def get_execution_run(session: Session, project_id: str, run_id: str) -> ExecutionRun | None:
    stmt = select(ExecutionRun).where(
        ExecutionRun.project_id == project_id,
        ExecutionRun.id == run_id,
    )
    return session.scalar(stmt)


def list_execution_steps(
    session: Session, project_id: str, execution_run_id: str
) -> Sequence[TestExecutionStep]:
    stmt = (
        select(TestExecutionStep)
        .where(
            TestExecutionStep.project_id == project_id,
            TestExecutionStep.execution_run_id == execution_run_id,
        )
        .order_by(TestExecutionStep.created_at.asc(), TestExecutionStep.step_no.asc())
    )
    return session.scalars(stmt).all()


def list_approval_requests(
    session: Session, project_id: str, *, status: str | None = None
) -> Sequence[ApprovalRequest]:
    stmt = select(ApprovalRequest).where(ApprovalRequest.project_id == project_id)
    if status is not None:
        stmt = stmt.where(ApprovalRequest.status == status)
    stmt = stmt.order_by(ApprovalRequest.expires_at.desc())
    return session.scalars(stmt).all()


def get_approval_request(
    session: Session, project_id: str, req_id: str
) -> ApprovalRequest | None:
    stmt = select(ApprovalRequest).where(
        ApprovalRequest.project_id == project_id,
        ApprovalRequest.id == req_id,
    )
    return session.scalar(stmt)


def next_plan_seq(session: Session, project_id: str) -> int:
    stmt = select(func.count()).select_from(TestPlan).where(TestPlan.project_id == project_id)
    return int(session.scalar(stmt) or 0) + 1


def next_run_seq(session: Session, project_id: str) -> int:
    stmt = (
        select(func.count())
        .select_from(ExecutionRun)
        .where(ExecutionRun.project_id == project_id)
    )
    return int(session.scalar(stmt) or 0) + 1


# ---------------------------------------------------------------------------
# Wave 2 (Phases 7-10) project_id-scoped repository helpers
# ---------------------------------------------------------------------------


def next_bug_seq(session: Session, project_id: str) -> int:
    stmt = select(func.count()).select_from(BugReport).where(BugReport.project_id == project_id)
    return int(session.scalar(stmt) or 0) + 1


def next_report_seq(session: Session, project_id: str) -> int:
    stmt = (
        select(func.count())
        .select_from(ReportArtifact)
        .where(ReportArtifact.project_id == project_id)
    )
    return int(session.scalar(stmt) or 0) + 1


def list_bugs(
    session: Session,
    project_id: str,
    *,
    bug_status: str | None = None,
    severity: str | None = None,
    module_id: str | None = None,
) -> Sequence[BugReport]:
    stmt = select(BugReport).where(BugReport.project_id == project_id)
    if bug_status is not None:
        stmt = stmt.where(BugReport.bug_status == bug_status)
    if severity is not None:
        stmt = stmt.where(BugReport.severity == severity)
    if module_id is not None:
        stmt = stmt.where(BugReport.module_id == module_id)
    stmt = stmt.order_by(BugReport.created_at.desc(), BugReport.bug_code.desc())
    return session.scalars(stmt).all()


def get_bug(session: Session, project_id: str, bug_id: str) -> BugReport | None:
    stmt = select(BugReport).where(BugReport.project_id == project_id, BugReport.id == bug_id)
    return session.scalar(stmt)


def get_bug_by_fingerprint(
    session: Session, project_id: str, fingerprint: str
) -> BugReport | None:
    stmt = (
        select(BugReport)
        .where(BugReport.project_id == project_id, BugReport.dedup_fingerprint == fingerprint)
        .limit(1)
    )
    return session.scalar(stmt)


def list_bug_history(session: Session, project_id: str, bug_id: str) -> Sequence[BugStatusHistory]:
    stmt = (
        select(BugStatusHistory)
        .where(BugStatusHistory.project_id == project_id, BugStatusHistory.bug_id == bug_id)
        .order_by(BugStatusHistory.changed_at.asc())
    )
    return session.scalars(stmt).all()


def list_diff_findings(
    session: Session,
    project_id: str,
    *,
    base_map_id: str | None = None,
    target_map_id: str | None = None,
) -> Sequence[DiffFinding]:
    stmt = select(DiffFinding).where(DiffFinding.project_id == project_id)
    if base_map_id is not None:
        stmt = stmt.where(DiffFinding.base_map_id == base_map_id)
    if target_map_id is not None:
        stmt = stmt.where(DiffFinding.target_map_id == target_map_id)
    stmt = stmt.order_by(DiffFinding.detected_at.desc())
    return session.scalars(stmt).all()


def list_regression_suites(session: Session, project_id: str) -> Sequence[RegressionSuite]:
    stmt = (
        select(RegressionSuite)
        .where(RegressionSuite.project_id == project_id)
        .order_by(RegressionSuite.created_at.desc())
    )
    return session.scalars(stmt).all()


def get_regression_suite(
    session: Session, project_id: str, suite_id: str
) -> RegressionSuite | None:
    stmt = select(RegressionSuite).where(
        RegressionSuite.project_id == project_id,
        RegressionSuite.id == suite_id,
    )
    return session.scalar(stmt)


def list_regression_suite_cases(
    session: Session, project_id: str, suite_id: str
) -> Sequence[RegressionSuiteCase]:
    stmt = (
        select(RegressionSuiteCase)
        .where(
            RegressionSuiteCase.project_id == project_id,
            RegressionSuiteCase.regression_suite_id == suite_id,
        )
        .order_by(RegressionSuiteCase.added_at.asc())
    )
    return session.scalars(stmt).all()


def list_traceability_links(
    session: Session, project_id: str, *, limit: int = 500
) -> Sequence[TraceabilityLink]:
    stmt = (
        select(TraceabilityLink)
        .where(TraceabilityLink.project_id == project_id)
        .order_by(TraceabilityLink.created_at.desc())
        .limit(max(1, min(limit, 1000)))
    )
    return session.scalars(stmt).all()


def list_reports(session: Session, project_id: str) -> Sequence[ReportArtifact]:
    stmt = (
        select(ReportArtifact)
        .where(ReportArtifact.project_id == project_id)
        .order_by(ReportArtifact.created_at.desc())
    )
    return session.scalars(stmt).all()


def get_report(session: Session, project_id: str, report_id: str) -> ReportArtifact | None:
    stmt = select(ReportArtifact).where(
        ReportArtifact.project_id == project_id,
        ReportArtifact.id == report_id,
    )
    return session.scalar(stmt)


def list_webhooks(session: Session, project_id: str) -> Sequence[VcsWebhookConfig]:
    stmt = (
        select(VcsWebhookConfig)
        .where(VcsWebhookConfig.project_id == project_id)
        .order_by(VcsWebhookConfig.created_at.desc())
    )
    return session.scalars(stmt).all()


def get_webhook(session: Session, project_id: str, webhook_id: str) -> VcsWebhookConfig | None:
    stmt = select(VcsWebhookConfig).where(
        VcsWebhookConfig.project_id == project_id,
        VcsWebhookConfig.id == webhook_id,
    )
    return session.scalar(stmt)


def global_dashboard_kpis(session: Session) -> dict[str, int | float]:
    total_cases = int(session.scalar(select(func.count()).select_from(TestCase)) or 0)
    passed_cases = int(
        session.scalar(
            select(func.count())
            .select_from(TestCase)
            .where(TestCase.execution_status == "PASS")
        )
        or 0
    )
    failed_cases = int(
        session.scalar(
            select(func.count())
            .select_from(TestCase)
            .where(TestCase.execution_status == "FAIL")
        )
        or 0
    )
    blocked_cases = int(
        session.scalar(
            select(func.count())
            .select_from(TestCase)
            .where(TestCase.execution_status == "BLOCKED")
        )
        or 0
    )
    total_bugs = int(session.scalar(select(func.count()).select_from(BugReport)) or 0)
    critical_bugs = int(
        session.scalar(
            select(func.count())
            .select_from(BugReport)
            .where(
                BugReport.severity == "Critical",
                BugReport.bug_status.in_(
                    ("confirmed", "suspected", "triaged", "in_progress", "reopened")
                ),
            )
        )
        or 0
    )
    total_mods = int(session.scalar(select(func.count()).select_from(Module)) or 0)
    covered_mods = int(
        session.scalar(
            select(func.count(func.distinct(TestCase.module_id))).select_from(TestCase)
        )
        or 0
    )
    coverage_pct = round((covered_mods / total_mods) * 100.0, 1) if total_mods > 0 else 0.0
    pending_approvals = int(
        session.scalar(
            select(func.count())
            .select_from(ApprovalRequest)
            .where(ApprovalRequest.status == "pending")
        )
        or 0
    )
    return {
        "total_test_cases": total_cases,
        "passed_test_cases": passed_cases,
        "failed_test_cases": failed_cases,
        "blocked_test_cases": blocked_cases,
        "total_bugs": total_bugs,
        "critical_bugs": critical_bugs,
        "testing_coverage_pct": coverage_pct,
        "pending_approvals_count": pending_approvals,
    }


def list_steps_for_case(
    session: Session, project_id: str, test_case_id: str
) -> Sequence[TestExecutionStep]:
    stmt = (
        select(TestExecutionStep)
        .where(
            TestExecutionStep.project_id == project_id,
            TestExecutionStep.test_case_id == test_case_id,
        )
        .order_by(TestExecutionStep.created_at.desc(), TestExecutionStep.step_no.desc())
    )
    return session.scalars(stmt).all()


def list_project_artifacts(
    session: Session, project_id: str
) -> Sequence[EvidenceArtifact]:
    stmt = (
        select(EvidenceArtifact)
        .where(EvidenceArtifact.project_id == project_id)
        .order_by(EvidenceArtifact.created_at.asc())
    )
    return session.scalars(stmt).all()


def list_artifacts_for_run(
    session: Session, project_id: str, execution_run_id: str
) -> Sequence[EvidenceArtifact]:
    stmt = (
        select(EvidenceArtifact)
        .where(
            EvidenceArtifact.project_id == project_id,
            EvidenceArtifact.execution_run_id == execution_run_id,
        )
        .order_by(EvidenceArtifact.created_at.asc())
    )
    return session.scalars(stmt).all()


def project_llm_spend_usd(session: Session, project_id: str) -> float:
    stmt = select(func.coalesce(func.sum(TraceSpan.cost_usd), 0.0)).where(
        TraceSpan.project_id == project_id
    )
    return float(session.scalar(stmt) or 0.0)
