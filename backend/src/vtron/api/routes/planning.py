"""Phases 4 & 5 REST routes: test plans, test cases, editing, and human-only approvals."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vtron.api.deps import AppContainer, get_container, parse_project_uuid, require_auth
from vtron.schemas.wave1 import (
    ApproveTestCasesRequest,
    ApproveTestCasesResponse,
    GenerateTestCasesRequest,
    GenerateTestCasesResponse,
    GenerateTestPlanRequest,
    TestCaseCreateRequest,
    TestCaseResponse,
    TestCaseUpdateRequest,
    TestPlanResponse,
)

router = APIRouter(
    prefix="/api/projects/{project_id}",
    tags=["planning_and_cases"],
    dependencies=[Depends(require_auth)],
)


@router.post("/test-plans/generate", response_model=TestPlanResponse, status_code=201)
async def generate_test_plan(
    project_id: str,
    body: GenerateTestPlanRequest | None = None,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> TestPlanResponse:
    safe_id = parse_project_uuid(project_id)
    req = body if body is not None else GenerateTestPlanRequest()
    return await container.planning_service.generate_plan(safe_id, req)


@router.get("/test-plans", response_model=list[TestPlanResponse])
def list_test_plans(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[TestPlanResponse]:
    safe_id = parse_project_uuid(project_id)
    return container.planning_service.list_plans(safe_id)


@router.post("/test-cases/generate", response_model=GenerateTestCasesResponse, status_code=201)
def generate_test_cases(
    project_id: str,
    body: GenerateTestCasesRequest | None = None,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> GenerateTestCasesResponse:
    safe_id = parse_project_uuid(project_id)
    req = body if body is not None else GenerateTestCasesRequest()
    return container.test_case_service.generate_cases(safe_id, req)


@router.get("/test-cases", response_model=list[TestCaseResponse])
def list_test_cases(
    project_id: str,
    module_id: str | None = Query(default=None),
    approval_state: str | None = Query(default=None),
    execution_status: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[TestCaseResponse]:
    safe_id = parse_project_uuid(project_id)
    return container.test_case_service.list_cases(
        safe_id,
        module_id=module_id,
        approval_state=approval_state,
        execution_status=execution_status,
        priority=priority,
    )


@router.post("/test-cases", response_model=TestCaseResponse, status_code=201)
def create_test_case(
    project_id: str,
    body: TestCaseCreateRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> TestCaseResponse:
    safe_id = parse_project_uuid(project_id)
    return container.test_case_service.create_manual_case(safe_id, body)


@router.post("/test-cases/approve", response_model=ApproveTestCasesResponse)
def approve_test_cases(
    project_id: str,
    body: ApproveTestCasesRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ApproveTestCasesResponse:
    safe_id = parse_project_uuid(project_id)
    return container.test_case_service.approve_cases(safe_id, body)


@router.patch("/test-cases/{case_id}", response_model=TestCaseResponse)
def update_test_case(
    project_id: str,
    case_id: str,
    body: TestCaseUpdateRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> TestCaseResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_case = parse_project_uuid(case_id)
    return container.test_case_service.update_case(safe_proj, safe_case, body)
