"""Phase 10 REST routes: compare, traceability, backup, retention, webhooks & pipeline."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vtron.api.deps import AppContainer, get_container, parse_project_uuid, require_auth
from vtron.schemas.wave2 import (
    BackupResponse,
    CreateWebhookRequest,
    PipelineRequest,
    PipelineResponse,
    ProjectCompareResponse,
    RetentionPruneResponse,
    TraceabilityGraphResponse,
    WebhookConfigResponse,
)

# Registered BEFORE /api/projects/{project_id} so "compare" never parses as UUID!
compare_router = APIRouter(
    prefix="/api/projects",
    tags=["collaboration"],
    dependencies=[Depends(require_auth)],
)


@compare_router.get("/compare", response_model=ProjectCompareResponse)
def compare_projects(
    ids: str = Query(..., description="Comma-separated UUIDv4 project IDs"),
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ProjectCompareResponse:
    parsed_ids = [parse_project_uuid(raw.strip()) for raw in ids.split(",") if raw.strip()]
    return container.collaboration_service.compare_projects(parsed_ids)


system_backup_router = APIRouter(
    prefix="/api/system",
    tags=["system"],
    dependencies=[Depends(require_auth)],
)


@system_backup_router.post("/backup", response_model=BackupResponse, status_code=201)
def create_sqlite_backup(
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> BackupResponse:
    return container.collaboration_service.create_backup()


router = APIRouter(
    prefix="/api/projects/{project_id}",
    tags=["collaboration"],
    dependencies=[Depends(require_auth)],
)


@router.get("/traceability", response_model=TraceabilityGraphResponse)
def get_traceability(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> TraceabilityGraphResponse:
    safe_id = parse_project_uuid(project_id)
    return container.collaboration_service.get_traceability(safe_id)


@router.post("/retention/prune", response_model=RetentionPruneResponse)
def prune_retention(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> RetentionPruneResponse:
    safe_id = parse_project_uuid(project_id)
    return container.collaboration_service.prune_retention(safe_id)


@router.get("/webhooks", response_model=list[WebhookConfigResponse])
def list_webhooks(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[WebhookConfigResponse]:
    safe_id = parse_project_uuid(project_id)
    return container.collaboration_service.list_webhooks(safe_id)


@router.post("/webhooks", response_model=WebhookConfigResponse, status_code=201)
def create_webhook(
    project_id: str,
    body: CreateWebhookRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> WebhookConfigResponse:
    safe_id = parse_project_uuid(project_id)
    return container.collaboration_service.create_webhook(safe_id, body)


@router.delete("/webhooks/{webhook_id}")
def delete_webhook(
    project_id: str,
    webhook_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> dict[str, bool]:
    safe_proj = parse_project_uuid(project_id)
    safe_wh = parse_project_uuid(webhook_id)
    return {"deleted": container.collaboration_service.delete_webhook(safe_proj, safe_wh)}


@router.post("/pipeline", response_model=PipelineResponse)
async def run_pipeline(
    project_id: str,
    body: PipelineRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> PipelineResponse:
    safe_id = parse_project_uuid(project_id)
    return await container.orchestrator.run_pipeline(safe_id, body)
