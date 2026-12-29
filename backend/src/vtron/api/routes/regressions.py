"""Phase 8 REST routes: snapshot diffs and regression suite build/list/run."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vtron.api.deps import AppContainer, get_container, parse_project_uuid, require_auth
from vtron.schemas.wave2 import (
    BuildRegressionRequest,
    BuildRegressionResponse,
    DiffFindingResponse,
    RegressionSuiteResponse,
    RunRegressionRequest,
    RunRegressionResponse,
)

router = APIRouter(
    prefix="/api/projects/{project_id}",
    tags=["regressions"],
    dependencies=[Depends(require_auth)],
)


@router.get("/diffs", response_model=list[DiffFindingResponse])
def get_snapshot_diffs(
    project_id: str,
    base: str = Query(..., description="Base Knowledge Map UUIDv4"),
    target: str = Query(..., description="Target Knowledge Map UUIDv4"),
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[DiffFindingResponse]:
    safe_proj = parse_project_uuid(project_id)
    safe_base = parse_project_uuid(base)
    safe_target = parse_project_uuid(target)
    return container.regression_service.compute_and_persist_diff(
        safe_proj, base_map_id=safe_base, target_map_id=safe_target
    )


@router.get("/regressions", response_model=list[RegressionSuiteResponse])
def list_regressions(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[RegressionSuiteResponse]:
    safe_id = parse_project_uuid(project_id)
    return container.regression_service.list_regressions(safe_id)


@router.post("/regressions/build", response_model=BuildRegressionResponse, status_code=201)
def build_regression_suite(
    project_id: str,
    body: BuildRegressionRequest | None = None,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> BuildRegressionResponse:
    safe_id = parse_project_uuid(project_id)
    req = body if body is not None else BuildRegressionRequest()
    return container.regression_service.build_regression_suite(safe_id, req)


@router.post("/regressions/{suite_id}/run", response_model=RunRegressionResponse)
async def run_regression_suite(
    project_id: str,
    suite_id: str,
    body: RunRegressionRequest | None = None,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> RunRegressionResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_suite = parse_project_uuid(suite_id)
    req = body if body is not None else RunRegressionRequest()
    return await container.regression_service.run_regression_suite(safe_proj, safe_suite, req)
