"""FastAPI application factory with boot-time env scrubbing and hardened middleware."""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from vtron import __version__
from vtron.api.deps import AppContainer
from vtron.api.routes import (
    artifacts,
    audit,
    auth,
    bugs,
    executions,
    exploration,
    health,
    planning,
    platform,
    projects,
    regressions,
    reports,
    stream,
    system,
    understanding,
)
from vtron.browser.context_factory import EncryptedSessionStore
from vtron.browser.engine_pool import PlaywrightEnginePool
from vtron.clock import Clock, SystemClock
from vtron.config import Settings, load_settings, scrub_process_env
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.engine import create_session_factory, create_vtron_engine, run_alembic_upgrade
from vtron.errors import VtronError
from vtron.events.sse_hub import SseHub
from vtron.jobs.job_runner import JobRunner
from vtron.llm.budget import TokenBudgetMeter
from vtron.llm.gemini_provider import GeminiProvider
from vtron.llm.mock_replay import MockReplayProvider
from vtron.llm.provider import LlmProvider
from vtron.logging import configure_logging, get_logger, set_runtime_redactor
from vtron.security.artifact_store import LocalArtifactStore
from vtron.security.middleware import SessionStore, VtronSecurityMiddleware
from vtron.security.sanitizer import DataSanitizer
from vtron.security.vault import CredentialVault
from vtron.services.bug_service import BugService
from vtron.services.collaboration_service import CollaborationService
from vtron.services.db_connection_service import DbConnectionService
from vtron.services.execution_service import ExecutionService
from vtron.services.explorer_service import ExplorerService
from vtron.services.orchestrator import PipelineOrchestrator
from vtron.services.planning_service import PlanningService
from vtron.services.project_service import ProjectService
from vtron.services.regression_service import RegressionService
from vtron.services.report_service import ReportService
from vtron.services.test_case_service import TestCaseService
from vtron.services.understanding_service import UnderstandingService


def _decode_b64_key(b64_value: str) -> bytes:
    return base64.urlsafe_b64decode(b64_value.encode("ascii"))


def create_app(
    *,
    settings: Settings | None = None,
    clock: Clock | None = None,
    llm_provider: LlmProvider | None = None,
    run_migrations: bool = True,
) -> FastAPI:
    """Create and configure the FastAPI application (scrubs secret env vars at boot!)."""
    active_settings = settings if settings is not None else load_settings(scrub_env=True)
    # Ensure secret env vars are scrubbed before any Playwright or child subprocess starts
    scrub_process_env()

    boot_sanitizer = DataSanitizer(
        [
            active_settings.master_key.get_secret_value(),
            active_settings.admin_token.get_secret_value(),
            *(
                [active_settings.gemini_api_key.get_secret_value()]
                if active_settings.gemini_api_key is not None
                else []
            ),
        ]
    )
    set_runtime_redactor(boot_sanitizer.scrub_text)

    configure_logging(active_settings.log_level)
    logger = get_logger(__name__)

    if active_settings.admin_token_file is not None:
        logger.info(
            "admin_token_initialized",
            token_path=str(active_settings.admin_token_file),
        )

    active_clock: Clock = clock if clock is not None else SystemClock()
    active_settings.data_dir.mkdir(parents=True, exist_ok=True)
    active_settings.artifacts_dir.mkdir(parents=True, exist_ok=True)
    active_settings.sessions_dir.mkdir(parents=True, exist_ok=True)
    active_settings.backups_dir.mkdir(parents=True, exist_ok=True)

    if run_migrations:
        run_alembic_upgrade(active_settings.db_path)

    engine = create_vtron_engine(active_settings.db_path)
    session_factory = create_session_factory(engine)
    session_store = SessionStore()
    vault = CredentialVault(_decode_b64_key(active_settings.master_key.get_secret_value()))
    audit_logger = AuditLogger(engine, active_clock, redactor=boot_sanitizer.scrub_text)
    artifact_store = LocalArtifactStore(
        active_settings.artifacts_dir,
        max_project_disk_bytes=active_settings.max_project_disk_bytes,
    )
    encrypted_sessions = EncryptedSessionStore(active_settings.sessions_dir, vault)
    engine_pool = PlaywrightEnginePool(
        max_concurrent_browsers=active_settings.max_concurrent_browsers,
        browser_channel=active_settings.browser_channel,
    )
    sse_hub = SseHub(active_clock, redactor=boot_sanitizer.scrub_text)
    job_runner = JobRunner(
        session_factory=session_factory,
        clock=active_clock,
        engine=engine,
        max_pending_jobs=active_settings.max_pending_jobs,
        redactor=boot_sanitizer.scrub_text,
    )
    budget_meter = TokenBudgetMeter(
        engine,
        active_clock,
        pricing_registry=active_settings.pricing_registry,
        max_run_cost_usd=active_settings.max_run_cost_usd,
        max_daily_cost_usd=active_settings.max_daily_cost_usd,
    )

    def _get_daily_spend() -> float:
        day_prefix = active_clock.now_iso()[:10]
        with session_factory() as s:
            return repos.daily_llm_spend_usd(s, day_prefix)

    active_llm: LlmProvider
    if llm_provider is not None:
        active_llm = llm_provider
    elif active_settings.llm_mode == "mock_replay":
        active_llm = MockReplayProvider(
            cassettes_dir=active_settings.cassettes_dir,
            budget_meter=budget_meter,
            tier_models={
                "reasoning": active_settings.model_reasoning,
                "fast": active_settings.model_fast,
                "vision": active_settings.model_vision,
            },
        )
    else:
        active_llm = GeminiProvider(
            active_settings,
            daily_spend_getter=_get_daily_spend,
            budget_meter=budget_meter,
        )

    project_service = ProjectService(
        settings=active_settings,
        session_factory=session_factory,
        clock=active_clock,
        vault=vault,
        audit=audit_logger,
        artifact_store=artifact_store,
        llm_provider=active_llm,
        session_store=encrypted_sessions,
        engine_pool=engine_pool,
    )
    explorer_service = ExplorerService(
        settings=active_settings,
        session_factory=session_factory,
        clock=active_clock,
        audit=audit_logger,
        artifact_store=artifact_store,
        session_store=encrypted_sessions,
        engine_pool=engine_pool,
        job_runner=job_runner,
        sse_hub=sse_hub,
        llm_provider=active_llm,
        vault=vault,
    )
    understanding_service = UnderstandingService(
        session_factory=session_factory,
        clock=active_clock,
        audit=audit_logger,
    )
    planning_service = PlanningService(
        settings=active_settings,
        session_factory=session_factory,
        clock=active_clock,
        audit=audit_logger,
        llm_provider=active_llm,
    )
    test_case_service = TestCaseService(
        session_factory=session_factory,
        clock=active_clock,
        audit=audit_logger,
    )
    db_connection_service = DbConnectionService(
        settings=active_settings,
        session_factory=session_factory,
        clock=active_clock,
        vault=vault,
        audit=audit_logger,
    )
    execution_service = ExecutionService(
        settings=active_settings,
        session_factory=session_factory,
        clock=active_clock,
        vault=vault,
        audit=audit_logger,
        artifact_store=artifact_store,
        session_store=encrypted_sessions,
        engine_pool=engine_pool,
        sse_hub=sse_hub,
        db_service=db_connection_service,
    )
    bug_service = BugService(
        settings=active_settings,
        session_factory=session_factory,
        clock=active_clock,
        vault=vault,
        audit=audit_logger,
        artifact_store=artifact_store,
        session_store=encrypted_sessions,
        engine_pool=engine_pool,
        sse_hub=sse_hub,
        db_service=db_connection_service,
    )
    regression_service = RegressionService(
        session_factory=session_factory,
        clock=active_clock,
        audit=audit_logger,
        sse_hub=sse_hub,
        execution_service=execution_service,
    )
    report_service = ReportService(
        settings=active_settings,
        session_factory=session_factory,
        clock=active_clock,
        audit=audit_logger,
        artifact_store=artifact_store,
        engine_pool=engine_pool,
        sse_hub=sse_hub,
        llm_provider=active_llm,
    )
    collaboration_service = CollaborationService(
        settings=active_settings,
        engine=engine,
        session_factory=session_factory,
        clock=active_clock,
        vault=vault,
        audit=audit_logger,
        artifact_store=artifact_store,
        regression_service=regression_service,
    )
    orchestrator = PipelineOrchestrator(
        explorer_service=explorer_service,
        understanding_service=understanding_service,
        planning_service=planning_service,
        test_case_service=test_case_service,
        execution_service=execution_service,
        bug_service=bug_service,
        regression_service=regression_service,
        report_service=report_service,
    )

    container = AppContainer(
        settings=active_settings,
        clock=active_clock,
        engine=engine,
        session_factory=session_factory,
        session_store=session_store,
        vault=vault,
        audit=audit_logger,
        artifact_store=artifact_store,
        encrypted_sessions=encrypted_sessions,
        engine_pool=engine_pool,
        sse_hub=sse_hub,
        job_runner=job_runner,
        budget_meter=budget_meter,
        llm_provider=active_llm,
        project_service=project_service,
        explorer_service=explorer_service,
        understanding_service=understanding_service,
        planning_service=planning_service,
        test_case_service=test_case_service,
        db_connection_service=db_connection_service,
        execution_service=execution_service,
        bug_service=bug_service,
        regression_service=regression_service,
        report_service=report_service,
        collaboration_service=collaboration_service,
        orchestrator=orchestrator,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # Crash recovery: mark orphaned running/queued jobs & crawls, expire stale reservations
        job_runner.recover_orphaned()
        budget_meter.expire_stale_reservations()
        logger.info("vtron_backend_started", host=active_settings.host, port=active_settings.port)
        try:
            yield
        finally:
            await execution_service.abort_all()
            await job_runner.abort_all()
            await engine_pool.abort_all()
            vault.close()
            engine.dispose()
            logger.info("vtron_backend_stopped")

    app = FastAPI(
        title="Agent V-TRON API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs" if active_settings.expose_api_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if active_settings.expose_api_docs else None,
    )
    app.state.container = container

    # Strict local ASGI middleware: Host allowlist, Origin/CSRF, revocable session cookies
    app.add_middleware(
        VtronSecurityMiddleware,
        allowed_hosts=active_settings.allowed_hosts,
        allowed_origins=active_settings.allowed_origins,
        session_store=session_store,
    )

    @app.exception_handler(VtronError)
    async def _handle_vtron_error(_request: Request, exc: VtronError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content=exc.to_payload().model_dump(),
        )

    app.include_router(health.router)
    app.include_router(auth.router)
    # Must register /api/projects/compare BEFORE /api/projects/{project_id}!
    app.include_router(platform.compare_router)
    app.include_router(platform.system_backup_router)
    app.include_router(projects.router)
    app.include_router(exploration.router)
    app.include_router(understanding.router)
    app.include_router(planning.router)
    app.include_router(executions.router)
    app.include_router(bugs.router)
    app.include_router(regressions.router)
    app.include_router(reports.router)
    app.include_router(platform.router)
    app.include_router(stream.router)
    app.include_router(audit.router)
    app.include_router(artifacts.router)
    app.include_router(system.router)
    return app
