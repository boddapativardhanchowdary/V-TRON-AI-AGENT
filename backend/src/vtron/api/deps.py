"""Dependency container and auth helpers for FastAPI routes."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from vtron.browser.context_factory import EncryptedSessionStore
from vtron.browser.engine_pool import PlaywrightEnginePool
from vtron.clock import Clock
from vtron.config import Settings
from vtron.db.audit import AuditLogger
from vtron.events.sse_hub import SseHub
from vtron.jobs.job_runner import JobRunner
from vtron.llm.budget import TokenBudgetMeter
from vtron.llm.provider import LlmProvider
from vtron.schemas.api import validate_uuid4
from vtron.security.artifact_store import LocalArtifactStore
from vtron.security.middleware import SessionStore, authenticate_request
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


@dataclass
class AppContainer:
    settings: Settings
    clock: Clock
    engine: Engine
    session_factory: sessionmaker[Session]
    session_store: SessionStore
    vault: CredentialVault
    audit: AuditLogger
    artifact_store: LocalArtifactStore
    encrypted_sessions: EncryptedSessionStore
    engine_pool: PlaywrightEnginePool
    sse_hub: SseHub
    job_runner: JobRunner
    budget_meter: TokenBudgetMeter
    llm_provider: LlmProvider
    project_service: ProjectService
    explorer_service: ExplorerService
    understanding_service: UnderstandingService
    planning_service: PlanningService
    test_case_service: TestCaseService
    db_connection_service: DbConnectionService
    execution_service: ExecutionService
    bug_service: BugService
    regression_service: RegressionService
    report_service: ReportService
    collaboration_service: CollaborationService
    orchestrator: PipelineOrchestrator


def get_container(request: Request) -> AppContainer:
    container: AppContainer = request.app.state.container
    return container


def require_auth(
    request: Request,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> str:
    mode = authenticate_request(
        request,
        container.settings.admin_token.get_secret_value(),
        container.session_store,
    )
    if not mode:
        raise HTTPException(
            status_code=401,
            detail={
                "error_code": "APPROVAL_TOKEN_INVALID",
                "message": "Authentication required.",
                "retryable": False,
                "suggested_next_action": (
                    "Sign in via POST /api/auth/session or supply Bearer token."
                ),
            },
        )
    return mode


def parse_project_uuid(project_id: str) -> str:
    try:
        return validate_uuid4(project_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "error_code": "ARTIFACT_PATH_INVALID",
                "message": str(exc),
                "retryable": False,
                "suggested_next_action": "Provide a canonical UUIDv4 project_id.",
            },
        ) from exc
