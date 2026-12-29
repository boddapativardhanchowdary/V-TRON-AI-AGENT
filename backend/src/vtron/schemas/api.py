"""Pydantic v2 API and agent DTOs (single source of truth for OpenAPI generation)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from vtron.clock import normalize_utc_iso
from vtron.schemas.enums import (
    AuditDecision,
    BrowserEngine,
    ConnectionStatus,
    EnvironmentType,
    ProjectStatus,
    TestingCapability,
)


def validate_uuid4(value: str) -> str:
    """Validate strict canonical lowercase UUIDv4 string."""
    parsed = uuid.UUID(value)
    if parsed.version != 4 or str(parsed) != value.lower():
        raise ValueError("Expected a valid UUIDv4 identifier.")
    return str(parsed)


class TlsSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid: bool
    issuer: str | None = None
    expires_at: str | None = None


class ModuleHint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    evidence: str = Field(min_length=1, max_length=400)
    confidence: Literal["high", "medium", "low"]
    trust_level: Literal["untrusted_derived", "operator_provided"]


class ExplorationPriority(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: str = Field(min_length=1, max_length=300)
    priority: Literal["P1", "P2", "P3", "P4"]
    rationale: str = Field(min_length=1, max_length=400)


class ParsedRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    req_key: str = Field(min_length=1, max_length=32)
    summary: str = Field(min_length=1, max_length=400)
    priority_hint: Literal["P1", "P2", "P3", "P4"]


class ProjectAnalysisOutput(BaseModel):
    """Reconciled Phase 1 output contract matching backend/prompts/v1/project-analysis.md."""

    model_config = ConfigDict(extra="forbid")

    connection_status: Literal["connected", "auth_required", "failed"]
    final_url: str | None = None
    http_status: int | None = Field(default=None, ge=100, le=599)
    tls_summary: TlsSummary | None = None
    purpose_summary: str | None = Field(default=None, max_length=1000)
    detected_tech_hints: list[str] = Field(default_factory=list, max_length=12)
    auth_wall_detected: bool = False
    login_url_hint: str | None = Field(default=None, max_length=500)
    auth_hints: list[str] = Field(default_factory=list, max_length=8)
    initial_module_hints: list[ModuleHint] = Field(default_factory=list, max_length=10)
    recommended_exploration_priorities: list[ExplorationPriority] = Field(
        default_factory=list, max_length=10
    )
    parsed_requirements: list[ParsedRequirement] = Field(default_factory=list, max_length=20)
    recommended_capabilities: list[TestingCapability] = Field(default_factory=list, max_length=12)
    prod_risk_flags: list[str] = Field(default_factory=list, max_length=8)
    risk_flags: list[str] = Field(default_factory=list, max_length=12)
    trust_level: Literal["untrusted_derived", "operator_provided"] = "untrusted_derived"
    injection_suspect: bool = False
    next_recommended_action: Literal[
        "start_exploration", "request_credentials", "fix_connection"
    ]


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"


class AuthSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    admin_token: str = Field(min_length=1, max_length=256)


class AuthSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authenticated: bool
    csrf_token: str


class InitialCredentialInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    handle_label: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")
    account_role: str = Field(default="standard", min_length=1, max_length=48)
    username: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=512)
    is_dedicated_test_account: bool = True


class ProdAuthorizationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authorized_by: str = Field(min_length=1, max_length=120)
    authorization_statement: str = Field(min_length=10, max_length=500)
    expires_at: str = Field(description="ISO-8601 UTC expiry timestamp (max 7 days from now).")

    @field_validator("expires_at")
    @classmethod
    def _normalize_expires(cls, value: str) -> str:
        return normalize_utc_iso(value)


class CreateEnvironmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    env_type: EnvironmentType
    base_url: str = Field(min_length=1, max_length=2048)
    allowed_origins: list[str] = Field(default_factory=list, max_length=20)
    login_url: str | None = Field(default=None, max_length=2048)
    login_post_paths: list[str] = Field(default_factory=list, max_length=5)
    allow_self_signed_tls: bool = False
    rate_limit_rps: float | None = Field(default=None, gt=0.0, le=50.0)
    max_crawl_pages: int | None = Field(default=None, ge=1, le=250)
    max_steps_per_test: int | None = Field(default=None, ge=1, le=40)
    is_default: bool = False
    prod_authorization: ProdAuthorizationInput | None = None


class CreateProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    additional_requirements: str | None = Field(default=None, max_length=4000)
    default_browser: BrowserEngine = BrowserEngine.CHROMIUM
    retention_days: int = Field(default=30, ge=1, le=365)
    max_run_cost_usd: float = Field(default=2.0, gt=0.0, le=50.0)

    environment_name: str = Field(default="primary", min_length=1, max_length=64)
    env_type: EnvironmentType
    base_url: str = Field(min_length=1, max_length=2048)
    allowed_origins: list[str] = Field(default_factory=list, max_length=20)
    login_url: str | None = Field(default=None, max_length=2048)
    login_post_paths: list[str] = Field(default_factory=list, max_length=5)
    allow_self_signed_tls: bool = False
    prod_authorization: ProdAuthorizationInput | None = None
    initial_credential: InitialCredentialInput | None = None
    auto_probe: bool = True


class UpdateProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    additional_requirements: str | None = Field(default=None, max_length=4000)
    default_browser: BrowserEngine | None = None
    retention_days: int | None = Field(default=None, ge=1, le=365)
    max_run_cost_usd: float | None = Field(default=None, gt=0.0, le=50.0)
    status: ProjectStatus | None = None


class CreateCredentialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment_id: str
    handle_label: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")
    account_role: str = Field(default="standard", min_length=1, max_length=48)
    username: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=512)
    extra_fields: dict[str, str] = Field(default_factory=dict)
    is_dedicated_test_account: bool = True

    @field_validator("environment_id")
    @classmethod
    def _validate_env_id(cls, value: str) -> str:
        return validate_uuid4(value)


class CredentialMetadataResponse(BaseModel):
    """Write-only vault metadata response — NEVER contains plaintext secrets."""

    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    environment_id: str
    handle_label: str
    account_role: str
    is_dedicated_test_account: bool
    key_version: int
    last_used_at: str | None
    created_at: str
    updated_at: str


class EnvironmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    name: str
    env_type: EnvironmentType
    base_url: str
    allowed_origins: list[str]
    login_url: str | None
    login_post_paths: list[str]
    allow_self_signed_tls: bool
    rate_limit_rps: float
    max_crawl_pages: int
    max_steps_per_test: int
    is_default: bool
    connection_status: ConnectionStatus
    last_checked_at: str | None
    last_error_summary: str | None
    prod_read_only: bool
    prod_authorized_by: str | None
    prod_authorized_at: str | None
    prod_expires_at: str | None
    prod_revoked_at: str | None
    created_at: str
    updated_at: str


class ProbeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment_id: str | None = None
    run_browser_probe: bool = True
    run_ai_analysis: bool = True

    @field_validator("environment_id")
    @classmethod
    def _validate_env_id(cls, value: str | None) -> str | None:
        return validate_uuid4(value) if value is not None else None


class AnalysisSnapshotResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    environment_id: str
    connection_status: ConnectionStatus
    final_url: str | None
    http_status: int | None
    page_title: str | None
    auth_wall_detected: bool
    injection_suspect: bool
    browser_probe_executed: bool
    browser_probe_note: str | None
    screenshot_artifact_id: str | None
    analysis: ProjectAnalysisOutput | None
    error_code: str | None
    error_message: str | None
    llm_mode_used: str | None
    prompt_version: str | None
    created_at: str


class ProjectSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    slug: str
    name: str
    description: str | None
    status: ProjectStatus
    default_browser: BrowserEngine
    max_run_cost_usd: float
    primary_env_type: EnvironmentType | None
    primary_base_url: str | None
    connection_status: ConnectionStatus
    last_checked_at: str | None
    credentials_count: int
    injection_suspect: bool
    created_at: str
    updated_at: str


class ProjectDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    slug: str
    name: str
    description: str | None
    additional_requirements: str | None
    status: ProjectStatus
    default_browser: BrowserEngine
    retention_days: int
    max_run_cost_usd: float
    environments: list[EnvironmentResponse]
    credentials: list[CredentialMetadataResponse]
    latest_analysis: AnalysisSnapshotResponse | None
    created_at: str
    updated_at: str


class DeleteProjectResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deleted_project_id: str
    cancelled_jobs: int
    audit_events_preserved: int


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seq: int
    id: str
    project_id: str | None
    actor: str
    event_type: str
    target_ref: str | None
    decision: AuditDecision
    metadata_redacted_json: str
    created_at: str
    prev_hash: str
    event_hash: str


class AuditVerifyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid: bool
    total_events: int
    checked_events: int
    first_bad_seq: int | None = None
    reason: str | None = None
    tip_hash: str


class AuditAnchorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tip_seq: int
    tip_hash: str
    total_events: int
    exported_at: str


class KillSwitchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engaged: bool
    cancelled_jobs: int
    terminated_browsers: int
    timestamp: str


class DashboardSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_projects: int
    active_projects: int
    connected_projects: int
    auth_required_projects: int
    failed_projects: int
    prod_environments: int
    injection_flagged_projects: int
    audit_events_count: int
    audit_chain_valid: bool
    llm_mode: str
    llm_cost_today_usd: float
    daily_cost_cap_usd: float
    completed_sessions: int = 0
    active_runs: int = 0
    total_test_cases: int = 0
    passed_test_cases: int = 0
    failed_test_cases: int = 0
    blocked_test_cases: int = 0
    total_bugs: int = 0
    critical_bugs: int = 0
    testing_coverage_pct: float = 0.0
    daily_llm_spend_usd: float = 0.0
    daily_llm_cap_usd: float = 0.0
    pending_approvals_count: int = 0
    projects: list[ProjectSummaryResponse]
