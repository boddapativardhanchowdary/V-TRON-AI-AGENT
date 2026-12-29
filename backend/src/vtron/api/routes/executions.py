"""Phase 6 REST routes: executions, lifecycle control, HITL approvals, and RO DB testing."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vtron.api.deps import AppContainer, get_container, parse_project_uuid, require_auth
from vtron.schemas.wave1 import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalRequestResponse,
    CreateDbConnectionRequest,
    DbConnectionResponse,
    DbQueryRequest,
    DbQueryResponse,
    DbSchemaResponse,
    ExecutionDetailResponse,
    ExecutionRunResponse,
    StartExecutionRequest,
    VerifyDbConnectionResponse,
)

router = APIRouter(
    prefix="/api/projects/{project_id}",
    tags=["executions_and_db"],
    dependencies=[Depends(require_auth)],
)


@router.post("/executions", response_model=ExecutionDetailResponse, status_code=201)
async def start_execution(
    project_id: str,
    body: StartExecutionRequest | None = None,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ExecutionDetailResponse:
    safe_id = parse_project_uuid(project_id)
    req = body if body is not None else StartExecutionRequest()
    return await container.execution_service.start_execution(safe_id, req)


@router.get("/executions", response_model=list[ExecutionRunResponse])
def list_executions(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[ExecutionRunResponse]:
    safe_id = parse_project_uuid(project_id)
    return container.execution_service.list_executions(safe_id)


@router.get("/executions/{run_id}", response_model=ExecutionDetailResponse)
def get_execution(
    project_id: str,
    run_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ExecutionDetailResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_run = parse_project_uuid(run_id)
    return container.execution_service.get_execution_detail(safe_proj, safe_run)


@router.post("/executions/{run_id}/pause", response_model=ExecutionRunResponse)
def pause_execution(
    project_id: str,
    run_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ExecutionRunResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_run = parse_project_uuid(run_id)
    return container.execution_service.pause_execution(safe_proj, safe_run)


@router.post("/executions/{run_id}/resume", response_model=ExecutionRunResponse)
def resume_execution(
    project_id: str,
    run_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ExecutionRunResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_run = parse_project_uuid(run_id)
    return container.execution_service.resume_execution(safe_proj, safe_run)


@router.post("/executions/{run_id}/cancel", response_model=ExecutionRunResponse)
def cancel_execution(
    project_id: str,
    run_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ExecutionRunResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_run = parse_project_uuid(run_id)
    return container.execution_service.cancel_execution(safe_proj, safe_run)


@router.get("/approvals", response_model=list[ApprovalRequestResponse])
def list_approvals(
    project_id: str,
    status: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[ApprovalRequestResponse]:
    safe_id = parse_project_uuid(project_id)
    return container.execution_service.list_approvals(safe_id, status=status)


@router.post("/approvals/{req_id}/decide", response_model=ApprovalDecisionResponse)
def decide_approval(
    project_id: str,
    req_id: str,
    body: ApprovalDecisionRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ApprovalDecisionResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_req = parse_project_uuid(req_id)
    return container.execution_service.decide_approval(safe_proj, safe_req, body)


@router.get("/db-connections", response_model=list[DbConnectionResponse])
def list_db_connections(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[DbConnectionResponse]:
    safe_id = parse_project_uuid(project_id)
    return container.db_connection_service.list_connections(safe_id)


@router.post("/db-connections", response_model=DbConnectionResponse, status_code=201)
def create_db_connection(
    project_id: str,
    body: CreateDbConnectionRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> DbConnectionResponse:
    safe_id = parse_project_uuid(project_id)
    return container.db_connection_service.create_connection(safe_id, body)


@router.delete("/db-connections/{conn_id}")
def delete_db_connection(
    project_id: str,
    conn_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> dict[str, bool]:
    safe_proj = parse_project_uuid(project_id)
    safe_conn = parse_project_uuid(conn_id)
    ok = container.db_connection_service.delete_connection(safe_proj, safe_conn)
    return {"deleted": ok}


@router.post("/db-connections/{conn_id}/verify", response_model=VerifyDbConnectionResponse)
async def verify_db_connection(
    project_id: str,
    conn_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> VerifyDbConnectionResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_conn = parse_project_uuid(conn_id)
    return await container.db_connection_service.verify_connection(safe_proj, safe_conn)


@router.get("/db-connections/{conn_id}/schema", response_model=DbSchemaResponse)
async def introspect_db_schema(
    project_id: str,
    conn_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> DbSchemaResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_conn = parse_project_uuid(conn_id)
    return await container.db_connection_service.introspect_schema(safe_proj, safe_conn)


@router.post("/db-connections/{conn_id}/query", response_model=DbQueryResponse)
async def query_db_readonly(
    project_id: str,
    conn_id: str,
    body: DbQueryRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> DbQueryResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_conn = parse_project_uuid(conn_id)
    return await container.db_connection_service.execute_readonly_query(
        safe_proj, safe_conn, body
    )
