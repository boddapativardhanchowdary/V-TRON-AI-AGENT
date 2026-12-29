"""System kill-switch (with latch/reset) and real DB dashboard summary routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from vtron.api.deps import AppContainer, get_container, require_auth
from vtron.browser.process_guard import DEFAULT_PROCESS_GUARD
from vtron.db import repos
from vtron.schemas.api import DashboardSummaryResponse, KillSwitchResponse
from vtron.schemas.enums import (
    AuditDecision,
    ConnectionStatus,
    EnvironmentType,
    ProjectStatus,
    SseEventType,
)

router = APIRouter(tags=["system"], dependencies=[Depends(require_auth)])


@router.post("/api/system/kill-switch", response_model=KillSwitchResponse)
async def engage_kill_switch(
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> KillSwitchResponse:
    now_iso = container.clock.now_iso()
    cancelled_execs = await container.execution_service.abort_all()
    cancelled_jobs = await container.job_runner.abort_all(latch=True) + cancelled_execs
    terminated_pool = await container.engine_pool.abort_all()
    terminated_guard = DEFAULT_PROCESS_GUARD.terminate_all()
    terminated_browsers = terminated_pool + terminated_guard

    container.sse_hub.publish(
        event_type=SseEventType.SYSTEM_KILL_SWITCH,
        project_id=None,
        payload={
            "engaged": True,
            "cancelled_jobs": cancelled_jobs,
            "terminated_browsers": terminated_browsers,
        },
    )
    container.audit.append(
        project_id=None,
        actor="user",
        event_type="system.kill_switch",
        decision=AuditDecision.WARN,
        metadata={
            "cancelled_jobs": cancelled_jobs,
            "terminated_browsers": terminated_browsers,
        },
    )
    return KillSwitchResponse(
        engaged=True,
        cancelled_jobs=cancelled_jobs,
        terminated_browsers=terminated_browsers,
        timestamp=now_iso,
    )


@router.post("/api/system/kill-switch/reset", response_model=KillSwitchResponse)
def reset_kill_switch(
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> KillSwitchResponse:
    now_iso = container.clock.now_iso()
    container.job_runner.reset_kill_switch()
    container.audit.append(
        project_id=None,
        actor="user",
        event_type="system.kill_switch_reset",
        decision=AuditDecision.INFO,
    )
    return KillSwitchResponse(
        engaged=False,
        cancelled_jobs=0,
        terminated_browsers=0,
        timestamp=now_iso,
    )


@router.get("/api/dashboard/summary", response_model=DashboardSummaryResponse)
def dashboard_summary(
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> DashboardSummaryResponse:
    projects = container.project_service.list_project_summaries()
    day_prefix = container.clock.now_iso()[:10]
    with container.session_factory() as session:
        audit_count = repos.count_all_audit_events(session)
        spend_today = repos.daily_llm_spend_usd(session, day_prefix)
        completed_sessions = repos.count_completed_crawl_sessions(session)
        active_runs = repos.count_active_runs(session)
        kpis = repos.global_dashboard_kpis(session)
    verify = container.audit.verify_chain()

    return DashboardSummaryResponse(
        total_projects=len(projects),
        active_projects=sum(1 for p in projects if p.status == ProjectStatus.ACTIVE),
        connected_projects=sum(
            1 for p in projects if p.connection_status == ConnectionStatus.CONNECTED
        ),
        auth_required_projects=sum(
            1 for p in projects if p.connection_status == ConnectionStatus.AUTH_REQUIRED
        ),
        failed_projects=sum(1 for p in projects if p.connection_status == ConnectionStatus.FAILED),
        prod_environments=sum(1 for p in projects if p.primary_env_type == EnvironmentType.PROD),
        injection_flagged_projects=sum(1 for p in projects if p.injection_suspect),
        audit_events_count=audit_count,
        audit_chain_valid=verify.valid,
        llm_mode=container.settings.llm_mode,
        llm_cost_today_usd=round(spend_today, 6),
        daily_cost_cap_usd=container.settings.max_daily_cost_usd,
        completed_sessions=completed_sessions,
        active_runs=active_runs,
        total_test_cases=int(kpis["total_test_cases"]),
        passed_test_cases=int(kpis["passed_test_cases"]),
        failed_test_cases=int(kpis["failed_test_cases"]),
        blocked_test_cases=int(kpis["blocked_test_cases"]),
        total_bugs=int(kpis["total_bugs"]),
        critical_bugs=int(kpis["critical_bugs"]),
        testing_coverage_pct=float(kpis["testing_coverage_pct"]),
        daily_llm_spend_usd=round(spend_today, 6),
        daily_llm_cap_usd=container.settings.max_daily_cost_usd,
        pending_approvals_count=int(kpis["pending_approvals_count"]),
        projects=projects,
    )
