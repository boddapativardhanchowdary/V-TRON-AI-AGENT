"""Pydantic v2 contracts for Wave 2 (Phases 7, 8, 9, and 10)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from vtron.schemas.enums import (
    BrowserEngine,
    BugReproStatus,
    BugSeverity,
    BugStatus,
    DiffChangeType,
    DiffSeverity,
    ExecutionRunType,
    ExecutionStatus,
    RegressionInclusionReason,
    RegressionSuiteType,
    TestCasePriority,
    TraceEntityType,
    TraceRelation,
    WebhookDirection,
    WebhookProvider,
)

# ---------------------------------------------------------------------------
# Phase 7: Bug Detection & Management (17 Fields + Repro + Retest)
# ---------------------------------------------------------------------------


class DetectBugsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_run_id: str
    run_reproduction: bool = True
    repro_replay_count: int = Field(default=2, ge=1, le=5)
    run_ai: bool = False


class BugReportResponse(BaseModel):
    """Includes all 17 required Bug fields plus lifecycle and lineage IDs."""

    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    project_name: str
    module_id: str
    module_name: str
    bug_code: str
    title: str
    description: str
    preconditions: str
    steps_to_reproduce: list[str]
    expected_result: str
    actual_result: str
    severity: BugSeverity
    priority: TestCasePriority
    environment_snapshot: dict[str, Any]
    browser_info: dict[str, Any]
    screenshot_artifact_ids: list[str]
    execution_log_artifact_id: str | None
    execution_logs_excerpt: str
    reproducibility_status: BugReproStatus
    bug_status: BugStatus
    failure_class: Literal["actual_defect", "inconclusive"]
    source_run_id: str
    repro_run_id: str | None
    retest_run_id: str | None
    linked_test_case_id: str | None
    dedup_fingerprint: str
    created_at: str
    updated_at: str


class BugStatusHistoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    bug_id: str
    from_status: str
    to_status: str
    actor: str
    note: str
    linked_run_id: str | None
    changed_at: str


class BugDetailResponse(BugReportResponse):
    status_history: list[BugStatusHistoryResponse]


class DetectBugsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_run_id: str
    evaluated_cases: int
    created_count: int
    deduplicated_count: int
    skipped_non_defect_count: int
    bugs: list[BugReportResponse]


class BugStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to_status: BugStatus
    actor: str = Field(min_length=1, max_length=120)
    note: str = Field(default="", max_length=1000)

    @field_validator("actor")
    @classmethod
    def _reject_agent_override(cls, v: str) -> str:
        s = v.strip()
        if not s or s.lower().startswith("agent:") or s.lower() == "system":
            raise ValueError("Human bug status updates require a non-agent actor.")
        return s


class BugRetestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    browser_matrix: list[BrowserEngine] = Field(
        default_factory=lambda: [BrowserEngine.CHROMIUM]
    )


class BugRetestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bug: BugReportResponse
    retest_run_id: str
    retest_execution_status: ExecutionStatus
    previous_bug_status: BugStatus
    new_bug_status: BugStatus


# ---------------------------------------------------------------------------
# Phase 8: Regression Testing & Snapshot Diff
# ---------------------------------------------------------------------------


class DiffFindingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    base_map_id: str
    target_map_id: str
    change_type: DiffChangeType
    severity: DiffSeverity
    module_id: str | None
    summary: str
    details: dict[str, Any]
    impacted_test_case_ids: list[str]
    detected_at: str


class BuildRegressionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    suite_type: RegressionSuiteType = RegressionSuiteType.CHANGE_IMPACT
    base_knowledge_map_id: str | None = None
    target_knowledge_map_id: str | None = None
    manual_test_case_ids: list[str] = Field(default_factory=list, max_length=200)


class RegressionSuiteCaseEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    test_case_id: str
    tc_code: str
    inclusion_reason: RegressionInclusionReason
    added_at: str


class RegressionSuiteResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    name: str
    description: str
    suite_type: RegressionSuiteType
    base_knowledge_map_id: str | None
    target_knowledge_map_id: str | None
    last_run_id: str | None
    cases: list[RegressionSuiteCaseEntry]
    flaky_case_ids: list[str]
    recommended_run_order: list[str]
    created_at: str
    updated_at: str


class BuildRegressionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suite: RegressionSuiteResponse
    diff_findings: list[DiffFindingResponse]
    selected_existing_case_ids: list[str]
    bug_retest_case_ids: list[str]
    flaky_case_ids: list[str]
    recommended_run_order: list[str]


class RunRegressionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    browser_matrix: list[BrowserEngine] = Field(
        default_factory=lambda: [BrowserEngine.CHROMIUM]
    )


class RunRegressionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suite_id: str
    execution_run_id: str
    status: str
    total_cases: int
    passed_count: int
    failed_count: int
    blocked_count: int


# ---------------------------------------------------------------------------
# Phase 9: Reporting & Analytics (17 Sections + PDF + XLSX)
# ---------------------------------------------------------------------------


class QualityAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    readiness_verdict: Literal["ready", "ready_with_risks", "blocked"]
    score_0_100: int = Field(ge=0, le=100)
    rationale: str


class GenerateReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_run_id: str | None = None
    title: str | None = Field(default=None, max_length=200)
    include_pdf: bool = True
    include_xlsx: bool = True
    run_ai_narrative: bool = False


class ReportArtifactSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    execution_run_id: str | None
    report_code: str
    title: str
    readiness_verdict: Literal["ready", "ready_with_risks", "blocked"]
    score_0_100: int
    metrics_source_verified: bool
    has_pdf: bool
    has_xlsx: bool
    pdf_sha256: str | None
    xlsx_sha256: str | None
    generated_by: str
    created_at: str


class ReportArtifactDetailResponse(ReportArtifactSummaryResponse):
    report_bundle: dict[str, Any]
    html_preview: str


# ---------------------------------------------------------------------------
# Phase 10: Compare, Traceability, Backup, Retention, Webhooks & Pipeline
# ---------------------------------------------------------------------------


class ProjectCompareItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    project_name: str
    env_type: str | None
    total_cases: int
    passed_cases: int
    failed_cases: int
    blocked_cases: int
    pass_rate_pct: float
    total_bugs: int
    confirmed_bugs: int
    critical_bugs: int
    module_coverage_pct: float
    flaky_cases_count: int
    llm_cost_usd: float


class ProjectCompareResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projects: list[ProjectCompareItem]


class TraceabilityEdgeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source_type: TraceEntityType
    source_id: str
    relation: TraceRelation
    target_type: TraceEntityType
    target_id: str
    created_at: str


class TraceabilityGraphResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    total_links: int
    links: list[TraceabilityEdgeResponse]


class BackupResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    byte_size: int
    sha256_hash: str
    created_at: str


class RetentionPruneResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    retention_days: int
    pruned_artifacts_count: int
    reclaimed_bytes: int
    preserved_pinned_or_bug_count: int


class CreateWebhookRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: WebhookProvider
    direction: WebhookDirection
    target_url: str = Field(min_length=8, max_length=500)
    hmac_secret: str = Field(min_length=16, max_length=256)
    event_filters: list[str] = Field(default_factory=list, max_length=20)
    is_enabled: bool = False


class WebhookConfigResponse(BaseModel):
    """Write-only webhook secret metadata — NEVER returns target secret."""

    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    provider: WebhookProvider
    direction: WebhookDirection
    event_filters: list[str]
    is_enabled: bool
    key_version: int
    created_at: str


class PipelineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["full_until_approval", "post_approval"]
    environment_id: str | None = None
    max_pages: int = Field(default=10, ge=1, le=60)
    max_depth: int = Field(default=2, ge=0, le=4)
    browser_matrix: list[BrowserEngine] = Field(
        default_factory=lambda: [BrowserEngine.CHROMIUM]
    )
    run_type: ExecutionRunType = ExecutionRunType.SELECTED
    include_pdf: bool = True
    include_xlsx: bool = True


class PipelineResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    mode: str
    status: str
    knowledge_map_id: str | None = None
    modules_count: int = 0
    test_plan_id: str | None = None
    generated_cases_count: int = 0
    execution_run_id: str | None = None
    bugs_created_count: int = 0
    regression_suite_id: str | None = None
    report_artifact_id: str | None = None
    summary: str
