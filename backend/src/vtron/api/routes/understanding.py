"""Phase 3 REST routes: application understanding, modules, and workflows."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vtron.api.deps import AppContainer, get_container, parse_project_uuid, require_auth
from vtron.schemas.wave1 import (
    ModuleResponse,
    UnderstandRequest,
    UnderstandResponse,
    WorkflowResponse,
)

router = APIRouter(
    prefix="/api/projects/{project_id}",
    tags=["understanding"],
    dependencies=[Depends(require_auth)],
)


@router.post("/understand", response_model=UnderstandResponse)
def understand_application(
    project_id: str,
    body: UnderstandRequest | None = None,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> UnderstandResponse:
    safe_id = parse_project_uuid(project_id)
    kmap_id = body.knowledge_map_id if body is not None else None
    if kmap_id is not None:
        kmap_id = parse_project_uuid(kmap_id)
    return container.understanding_service.understand_knowledge_map(
        safe_id, knowledge_map_id=kmap_id
    )


@router.get("/modules", response_model=list[ModuleResponse])
def list_modules(
    project_id: str,
    knowledge_map_id: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[ModuleResponse]:
    safe_id = parse_project_uuid(project_id)
    kmap = parse_project_uuid(knowledge_map_id) if knowledge_map_id else None
    return container.understanding_service.list_modules(safe_id, knowledge_map_id=kmap)


@router.get("/workflows", response_model=list[WorkflowResponse])
def list_workflows(
    project_id: str,
    knowledge_map_id: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[WorkflowResponse]:
    safe_id = parse_project_uuid(project_id)
    kmap = parse_project_uuid(knowledge_map_id) if knowledge_map_id else None
    return container.understanding_service.list_workflows(safe_id, knowledge_map_id=kmap)
