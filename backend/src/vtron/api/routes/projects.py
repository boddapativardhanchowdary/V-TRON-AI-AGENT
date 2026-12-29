"""Project registration, environment, credential vault, and URL probe REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from vtron.api.deps import AppContainer, get_container, parse_project_uuid, require_auth
from vtron.schemas.api import (
    AnalysisSnapshotResponse,
    CreateCredentialRequest,
    CreateEnvironmentRequest,
    CreateProjectRequest,
    CredentialMetadataResponse,
    DeleteProjectResponse,
    EnvironmentResponse,
    ProbeRequest,
    ProjectDetailResponse,
    ProjectSummaryResponse,
    UpdateProjectRequest,
)

router = APIRouter(
    prefix="/api/projects",
    tags=["projects"],
    dependencies=[Depends(require_auth)],
)


@router.get("", response_model=list[ProjectSummaryResponse])
def list_projects(
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[ProjectSummaryResponse]:
    return container.project_service.list_project_summaries()


@router.post("", response_model=ProjectDetailResponse, status_code=201)
async def create_project(
    body: CreateProjectRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ProjectDetailResponse:
    return await container.project_service.register_project(body)


@router.get("/{project_id}", response_model=ProjectDetailResponse)
def get_project(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ProjectDetailResponse:
    safe_id = parse_project_uuid(project_id)
    return container.project_service.get_project_detail(safe_id)


@router.patch("/{project_id}", response_model=ProjectDetailResponse)
def update_project(
    project_id: str,
    body: UpdateProjectRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ProjectDetailResponse:
    safe_id = parse_project_uuid(project_id)
    return container.project_service.update_project(safe_id, body)


@router.delete("/{project_id}", response_model=DeleteProjectResponse)
async def delete_project(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> DeleteProjectResponse:
    safe_id = parse_project_uuid(project_id)
    await container.job_runner.cancel_project(safe_id)
    res = container.project_service.delete_project(safe_id)
    container.sse_hub.drop_scope(safe_id)
    container.explorer_service.clear_project_meta(safe_id)
    return res


@router.post("/{project_id}/environments", response_model=EnvironmentResponse, status_code=201)
def add_environment(
    project_id: str,
    body: CreateEnvironmentRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> EnvironmentResponse:
    safe_id = parse_project_uuid(project_id)
    return container.project_service.create_environment(safe_id, body)


@router.post(
    "/{project_id}/credentials",
    response_model=CredentialMetadataResponse,
    status_code=201,
)
def add_credential(
    project_id: str,
    body: CreateCredentialRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> CredentialMetadataResponse:
    safe_id = parse_project_uuid(project_id)
    return container.project_service.create_credential(safe_id, body)


@router.post("/{project_id}/probe", response_model=AnalysisSnapshotResponse)
async def probe_project(
    project_id: str,
    body: ProbeRequest | None = None,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> AnalysisSnapshotResponse:
    container.job_runner.assert_not_killed()
    safe_id = parse_project_uuid(project_id)
    req = body if body is not None else ProbeRequest()
    return await container.project_service.probe_project(
        safe_id,
        environment_id=req.environment_id,
        run_browser_probe=req.run_browser_probe,
        run_ai_analysis=req.run_ai_analysis,
    )
