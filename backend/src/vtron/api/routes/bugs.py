"""Phase 7 REST routes: bug detection, listing, detail, status triage, and retest."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vtron.api.deps import AppContainer, get_container, parse_project_uuid, require_auth
from vtron.schemas.wave2 import (
    BugDetailResponse,
    BugReportResponse,
    BugRetestRequest,
    BugRetestResponse,
    BugStatusUpdateRequest,
    DetectBugsRequest,
    DetectBugsResponse,
)

router = APIRouter(
    prefix="/api/projects/{project_id}/bugs",
    tags=["bugs"],
    dependencies=[Depends(require_auth)],
)


@router.post("/detect", response_model=DetectBugsResponse, status_code=201)
async def detect_bugs(
    project_id: str,
    body: DetectBugsRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> DetectBugsResponse:
    safe_id = parse_project_uuid(project_id)
    return await container.bug_service.detect_bugs(safe_id, body)


@router.get("", response_model=list[BugReportResponse])
def list_bugs(
    project_id: str,
    bug_status: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    module_id: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[BugReportResponse]:
    safe_id = parse_project_uuid(project_id)
    return container.bug_service.list_bugs(
        safe_id,
        bug_status=bug_status,
        severity=severity,
        module_id=module_id,
    )


@router.get("/{bug_id}", response_model=BugDetailResponse)
def get_bug_detail(
    project_id: str,
    bug_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> BugDetailResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_bug = parse_project_uuid(bug_id)
    return container.bug_service.get_bug_detail(safe_proj, safe_bug)


@router.patch("/{bug_id}/status", response_model=BugDetailResponse)
def update_bug_status(
    project_id: str,
    bug_id: str,
    body: BugStatusUpdateRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> BugDetailResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_bug = parse_project_uuid(bug_id)
    return container.bug_service.update_bug_status(safe_proj, safe_bug, body)


@router.post("/{bug_id}/retest", response_model=BugRetestResponse)
async def retest_bug(
    project_id: str,
    bug_id: str,
    body: BugRetestRequest | None = None,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> BugRetestResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_bug = parse_project_uuid(bug_id)
    req = body if body is not None else BugRetestRequest()
    return await container.bug_service.retest_bug(safe_proj, safe_bug, req)
