"""Phase 2 exploration, crawl session lifecycle, and Knowledge Map REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vtron.api.deps import AppContainer, get_container, parse_project_uuid, require_auth
from vtron.schemas.exploration import (
    CrawlSessionResponse,
    KnowledgeMapDetailResponse,
    KnowledgeMapSummaryResponse,
    ResumeCrawlRequest,
    StartExploreRequest,
    StartExploreResponse,
)

router = APIRouter(
    prefix="/api/projects/{project_id}",
    tags=["exploration"],
    dependencies=[Depends(require_auth)],
)


@router.post("/explore", response_model=StartExploreResponse, status_code=202)
async def start_exploration(
    project_id: str,
    body: StartExploreRequest | None = None,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> StartExploreResponse:
    safe_id = parse_project_uuid(project_id)
    req = body if body is not None else StartExploreRequest()
    return container.explorer_service.start_exploration(safe_id, req)


@router.get("/crawl-sessions", response_model=list[CrawlSessionResponse])
def list_crawl_sessions(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[CrawlSessionResponse]:
    safe_id = parse_project_uuid(project_id)
    return container.explorer_service.list_crawl_sessions(safe_id)


@router.get("/crawl-sessions/{session_id}", response_model=CrawlSessionResponse)
def get_crawl_session(
    project_id: str,
    session_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> CrawlSessionResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_sess = parse_project_uuid(session_id)
    return container.explorer_service.get_crawl_session(safe_proj, safe_sess)


@router.post("/crawl-sessions/{session_id}/pause", response_model=CrawlSessionResponse)
def pause_crawl_session(
    project_id: str,
    session_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> CrawlSessionResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_sess = parse_project_uuid(session_id)
    return container.explorer_service.pause_crawl(safe_proj, safe_sess)


@router.post("/crawl-sessions/{session_id}/resume", response_model=CrawlSessionResponse)
async def resume_crawl_session(
    project_id: str,
    session_id: str,
    body: ResumeCrawlRequest | None = None,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> CrawlSessionResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_sess = parse_project_uuid(session_id)
    handle = body.credential_handle if body is not None else None
    return container.explorer_service.resume_crawl(
        safe_proj, safe_sess, credential_handle=handle
    )


@router.post("/crawl-sessions/{session_id}/cancel", response_model=CrawlSessionResponse)
def cancel_crawl_session(
    project_id: str,
    session_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> CrawlSessionResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_sess = parse_project_uuid(session_id)
    return container.explorer_service.cancel_crawl(safe_proj, safe_sess)


@router.get("/knowledge-maps", response_model=list[KnowledgeMapSummaryResponse])
def list_knowledge_maps(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[KnowledgeMapSummaryResponse]:
    safe_id = parse_project_uuid(project_id)
    return container.explorer_service.list_knowledge_maps(safe_id)


@router.get("/knowledge-maps/{map_id}", response_model=KnowledgeMapDetailResponse)
def get_knowledge_map(
    project_id: str,
    map_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> KnowledgeMapDetailResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_map = parse_project_uuid(map_id)
    return container.explorer_service.get_knowledge_map_detail(
        safe_proj, safe_map, offset=offset, limit=limit
    )
