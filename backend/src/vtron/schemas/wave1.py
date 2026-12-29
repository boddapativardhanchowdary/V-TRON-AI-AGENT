"""Pydantic v2 contracts for Wave 1 (Phases 3, 4, 5, and 6)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from vtron.schemas.enums import (
    ApprovalDecision,
    ApprovalRequestStatus,
    ApprovalRequestType,
    ApprovalState,
    BrowserEngine,
    DbEngine,
    ExecutionRunStatus,
    ExecutionRunType,
    ExecutionStatus,
    FailureClass,
    RiskLevel,
    StepStatus,
    TestCasePriority,
    TestCaseSource,
    TestingCapability,
    TestPlanStatus,
    TraceEntityType,
    TraceRelation,
)

# ---------------------------------------------------------------------------
# Phase 3: Application Understanding & Module Identification
# ---------------------------------------------------------------------------


class UnderstandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_map_id: str | None = None


class ModuleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    knowledge_map_id: str
    module_code: str
    name: str
    description: str
    business_purpose: str
    risk_level: RiskLevel
    page_node_ids: list[str]
    inferred_validations: list[str]
    missing_validation_hints: list[str]
    created_at: str


class WorkflowResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    knowledge_map_id: str
    module_id: str | None
    workflow_code: str
    name: str
    description: str
    ordered_page_ids: list[str]
    preconditions_text: str
    business_criticality: RiskLevel
    integration_points: list[str]
    created_at: str


class TraceabilityLinkResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    source_type: TraceEntityType
    source_id: str
    relation: TraceRelation
    target_type: TraceEntityType
    target_id: str
    created_at: str


class UnderstandResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_map_id: str
    modules_count: int
    workflows_count: int
    traceability_links_count: int
    modules: list[ModuleResponse]
    workflows: list[WorkflowResponse]


# ---------------------------------------------------------------------------
# Phase 4: AI Test Planning (12-Capability Matrix)
# ---------------------------------------------------------------------------

ALL_12_CAPABILITIES: tuple[TestingCapability, ...] = (
    TestingCapability.FUNCTIONAL,
    TestingCapability.UI,
    TestingCapability.POSITIVE,
    TestingCapability.NEGATIVE,
    TestingCapability.BOUNDARY_VALUE,
    TestingCapability.API,
    TestingCapability.DATABASE,
    TestingCapability.INTEGRATION,
    TestingCapability.EXPLORATORY,
    TestingCapability.REGRESSION,
    TestingCapability.CROSS_BROWSER,
    TestingCapability.USABILITY,
)


class CapabilityMatrixEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    included: bool
    rationale: str = Field(min_length=1, max_length=500)


class BrowserMatrixEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    browser: BrowserEngine
    available: bool
    selected: bool
    channel: str | None = None
    note: str = ""


class ModulePriorityEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    module_id: str
    module_code: str
    priority: TestCasePriority
    target_case_count: int = Field(ge=1, le=50)
    focus_areas: list[str]


class GenerateTestPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment_id: str | None = None
    knowledge_map_id: str | None = None
    requested_browsers: list[BrowserEngine] = Field(
        default_factory=lambda: [BrowserEngine.CHROMIUM]
    )
    run_ai: bool = False


class TestPlanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    environment_id: str
    knowledge_map_id: str
    plan_code: str
    title: str
    strategy_summary: str
    capabilities: dict[str, CapabilityMatrixEntry]
    browser_matrix: list[BrowserMatrixEntry]
    module_priorities: list[ModulePriorityEntry]
    risk_areas: list[str]
    assumptions: list[str]
    status: TestPlanStatus
    created_at: str


# ---------------------------------------------------------------------------
# Phase 5: Test Scenario & Test Case Generation (12 Fields + Human Approval)
# ---------------------------------------------------------------------------

AssertionType = Literal[
    "visible",
    "hidden",
    "text_contains",
    "value_equals",
    "url_matches",
    "http_status",
    "broken_images",
    "overflow_x",
    "input_validation",
    "db_row",
]

StepActionType = Literal[
    "navigate",
    "fill",
    "fill_credential",
    "click",
    "select",
    "press_key",
    "upload",
    "api_request",
    "db_query",
    "assert",
]


class AssertionSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: AssertionType
    expected: str = Field(default="", max_length=500)
    selector: str | None = Field(default=None, max_length=300)
    status_min: int | None = Field(default=None, ge=100, le=599)
    status_max: int | None = Field(default=None, ge=100, le=599)
    json_key: str | None = Field(default=None, max_length=120)
    db_connection_id: str | None = None
    db_query: str | None = Field(default=None, max_length=4000)


class TestStepSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_no: int = Field(ge=1, le=40)
    action: StepActionType
    target_hint: str = Field(default="", max_length=300)
    input_data_ref: str | None = Field(default=None, max_length=500)
    http_method: str | None = Field(default=None, max_length=16)
    request_body: dict[str, Any] | None = None
    assertion_spec: AssertionSpec | None = None


class GenerateTestCasesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    test_plan_id: str | None = None
    knowledge_map_id: str | None = None
    target_module_ids: list[str] | None = None
    max_cases_per_module: int = Field(default=12, ge=1, le=20)
    run_ai: bool = False


class TestCaseCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    module_id: str
    test_plan_id: str | None = None
    workflow_id: str | None = None
    scenario_title: str = Field(min_length=3, max_length=240)
    description: str = Field(min_length=3, max_length=2000)
    preconditions: str = Field(default="", max_length=1000)
    steps: list[TestStepSpec] = Field(min_length=1, max_length=25)
    test_data: dict[str, Any] = Field(default_factory=dict)
    expected_result: str = Field(min_length=3, max_length=1000)
    capability_tags: list[TestingCapability] = Field(
        default_factory=lambda: [TestingCapability.FUNCTIONAL]
    )
    priority: TestCasePriority = TestCasePriority.P2
    is_regression_core: bool = False


class TestCaseUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_title: str | None = Field(default=None, min_length=3, max_length=240)
    description: str | None = Field(default=None, min_length=3, max_length=2000)
    preconditions: str | None = Field(default=None, max_length=1000)
    steps: list[TestStepSpec] | None = Field(default=None, min_length=1, max_length=25)
    test_data: dict[str, Any] | None = None
    expected_result: str | None = Field(default=None, min_length=3, max_length=1000)
    capability_tags: list[TestingCapability] | None = None
    priority: TestCasePriority | None = None
    is_regression_core: bool | None = None
    editor: str = Field(default="operator", min_length=1, max_length=120)

    @field_validator("editor")
    @classmethod
    def _reject_agent_editor(cls, v: str) -> str:
        s = v.strip()
        if not s or s.lower().startswith("agent:") or s.lower() == "system":
            raise ValueError("editor must be a human operator identifier.")
        return s


class ApproveTestCasesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    test_case_ids: list[str] = Field(min_length=1, max_length=200)
    decision: ApprovalDecision
    reviewer: str = Field(min_length=1, max_length=120)
    comment: str | None = Field(default=None, max_length=1000)

    @field_validator("reviewer")
    @classmethod
    def _reject_non_human_reviewer(cls, v: str) -> str:
        s = v.strip()
        if not s or s.lower().startswith("agent:") or s.lower() == "system":
            raise ValueError("reviewer cannot be empty, 'system', or start with 'agent:'.")
        return s


class TestApprovalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    test_case_id: str
    test_case_version: int
    decision: ApprovalDecision
    reviewer: str
    comment: str | None
    decided_at: str


class ApproveTestCasesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    updated_count: int
    approvals: list[TestApprovalResponse]


class TestCaseResponse(BaseModel):
    """Includes all 12 required Test Case fields plus governance & dedup metadata."""

    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    project_name: str
    module_id: str
    module_name: str
    test_plan_id: str | None
    workflow_id: str | None
    tc_code: str
    scenario_title: str
    description: str
    preconditions: str
    steps: list[TestStepSpec]
    test_data: dict[str, Any]
    expected_result: str
    actual_result: str | None
    execution_status: ExecutionStatus
    evidence: list[str]
    capability_tags: list[str]
    priority: TestCasePriority
    approval_state: ApprovalState
    approved_version: int | None
    is_stale_approval: bool
    dedup_hash: str
    duplicate_candidate: bool
    is_regression_core: bool
    source: TestCaseSource
    version: int
    created_at: str
    updated_at: str


class GenerateTestCasesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    created_count: int
    deduplicated_skipped_count: int
    duplicate_candidates_count: int
    test_cases: list[TestCaseResponse]


# ---------------------------------------------------------------------------
# Phase 6: DB Connections, ActionSafetyGate, Approvals, and Execution Loop
# ---------------------------------------------------------------------------


class CreateDbConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment_id: str
    engine: DbEngine
    label: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
    connection_config: dict[str, Any] = Field(min_length=1)
    allowed_schemas: list[str] = Field(default_factory=list, max_length=32)
    pii_mask_columns: list[str] = Field(default_factory=list, max_length=64)
    is_enabled: bool = True


class DbConnectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    environment_id: str
    engine: DbEngine
    label: str
    read_only_verified: bool
    allowed_schemas: list[str]
    pii_mask_columns: list[str]
    is_enabled: bool
    created_at: str


class VerifyDbConnectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_id: str
    engine: DbEngine
    read_only_verified: bool
    message: str
    tables_sample: list[str]


class DbQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=6, max_length=4000)
    limit: int = Field(default=50, ge=1, le=50)


class DbQueryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_id: str
    engine: DbEngine
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    pii_masked_columns: list[str]
    execution_ms: int


class DbSchemaTableInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    columns: list[str]


class DbSchemaResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_id: str
    engine: DbEngine
    tables: list[DbSchemaTableInfo]
    truncated: bool


class SuiteConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persist_session_state: Literal["none", "encrypted_auth_only"] = "none"
    repro_replay_count: int = Field(default=2, ge=1, le=5)


class StartExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment_id: str | None = None
    test_plan_id: str | None = None
    test_case_ids: list[str] | None = None
    run_type: ExecutionRunType = ExecutionRunType.SELECTED
    browser_matrix: list[BrowserEngine] = Field(
        default_factory=lambda: [BrowserEngine.CHROMIUM]
    )
    suite_config: SuiteConfig = Field(default_factory=SuiteConfig)
    max_steps_per_test: int = Field(default=25, ge=1, le=40)
    max_retries_per_step: int = Field(default=2, ge=0, le=2)
    max_cost_usd: float | None = Field(default=None, gt=0.0, le=50.0)
    run_async: bool = False


class ExecutionStepResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    execution_run_id: str
    test_case_id: str
    browser_name: BrowserEngine
    browser_version: str
    viewport: str
    step_no: int
    loop_phase: str
    action_name: str
    target_summary: str
    status: StepStatus
    assertion_executed: bool
    assertion_result: dict[str, Any] | None
    failure_class: FailureClass | None
    error_message: str | None
    duration_ms: int
    screenshot_artifact_id: str | None
    log_excerpt_redacted: str | None
    retry_count: int
    flaky_hint: bool
    created_at: str


class ExecutionRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    environment_id: str
    test_plan_id: str | None
    regression_suite_id: str | None
    job_id: str | None
    run_code: str
    run_type: ExecutionRunType
    browser_matrix: list[str]
    suite_config: dict[str, Any]
    status: ExecutionRunStatus
    total_cases: int
    passed_count: int
    failed_count: int
    blocked_count: int
    not_executed_count: int
    llm_tokens_used: int
    llm_cost_usd: float
    started_at: str | None
    completed_at: str | None
    summary_text: str | None


class ExecutionDetailResponse(ExecutionRunResponse):
    steps: list[ExecutionStepResponse]


class ApprovalRequestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    execution_run_id: str | None
    job_id: str | None
    request_type: ApprovalRequestType
    requested_by_agent: str
    summary: str
    action_payload_redacted: dict[str, Any]
    risk_reason: str
    status: ApprovalRequestStatus
    decided_by: str | None
    decided_at: str | None
    expires_at: str


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "denied", "revoked"]
    decided_by: str = Field(min_length=1, max_length=120)

    @field_validator("decided_by")
    @classmethod
    def _reject_non_human(cls, v: str) -> str:
        s = v.strip()
        if not s or s.lower().startswith("agent:") or s.lower() == "system":
            raise ValueError("decided_by cannot be empty, 'system', or start with 'agent:'.")
        return s


class ApprovalDecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request: ApprovalRequestResponse
    single_use_token: str | None = None
