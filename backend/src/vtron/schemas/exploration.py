"""Phase 2 exploration, Knowledge Map, and Agent 2 Pydantic v2 contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vtron.schemas.api import validate_uuid4
from vtron.schemas.enums import (
    ApiSafetyClass,
    AuthMode,
    CrawlStatus,
    ElementKind,
    PageType,
    SafetyFlag,
    WorkflowActionType,
)


class PageTypeHint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_id: str
    url_template: str = Field(min_length=1, max_length=500)
    page_type: PageType
    requires_auth: bool = False
    injection_suspect: bool = False
    notable_safety_flags: list[
        Literal["submit", "auth", "destructive_suspect", "payment_suspect"]
    ] = Field(default_factory=list, max_length=4)


class InferredModuleCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    module_code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    business_purpose: str = Field(min_length=1, max_length=500)
    risk_level: Literal["critical", "high", "medium", "low"]
    page_ids: list[str] = Field(default_factory=list, max_length=100)
    missing_validation_hints: list[str] = Field(default_factory=list, max_length=20)


class InferredWorkflowCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    module_code: str = Field(min_length=1, max_length=32)
    ordered_page_ids: list[str] = Field(default_factory=list, max_length=50)
    business_criticality: Literal["critical", "high", "medium", "low"]
    integration_points: list[str] = Field(default_factory=list, max_length=30)


class AppExplorationOutput(BaseModel):
    """Agent 2 output contract aligned verbatim with backend/prompts/v1/app-exploration.md."""

    model_config = ConfigDict(extra="forbid")

    knowledge_map_id: str
    knowledge_map_version: int = Field(ge=1)
    crawl_session_id: str
    pages_visited: int = Field(ge=0)
    discovered_page_ids: list[str] = Field(default_factory=list, max_length=500)
    page_type_hints: list[PageTypeHint] = Field(default_factory=list, max_length=500)
    discovered_api_count: int = Field(ge=0)
    inferred_modules: list[InferredModuleCandidate] = Field(default_factory=list, max_length=40)
    inferred_workflows: list[InferredWorkflowCandidate] = Field(default_factory=list, max_length=60)
    diff_findings_count: int = Field(default=0, ge=0)
    auth_blocked_urls: list[str] = Field(default_factory=list, max_length=100)
    injection_suspect: bool = False
    injection_warnings_count: int = Field(default=0, ge=0)
    app_notes_non_uniform: str = Field(default="", max_length=2000)
    trust_level: Literal["untrusted_derived"] = "untrusted_derived"

    @model_validator(mode="after")
    def _validate_invariants(self) -> AppExplorationOutput:
        valid_pages = set(self.discovered_page_ids)
        if self.pages_visited < len(self.discovered_page_ids):
            raise ValueError("pages_visited must be >= len(discovered_page_ids).")
        for hint in self.page_type_hints:
            if hint.page_id not in valid_pages:
                raise ValueError(
                    f"page_type_hints references unknown page_id {hint.page_id!r}."
                )
        module_codes = {m.module_code for m in self.inferred_modules}
        for mod in self.inferred_modules:
            for pid in mod.page_ids:
                if pid not in valid_pages:
                    raise ValueError(
                        f"inferred_modules[{mod.module_code}] references unknown page_id {pid!r}."
                    )
        for wf in self.inferred_workflows:
            if wf.module_code not in module_codes:
                raise ValueError(
                    f"inferred_workflows[{wf.workflow_code}] references unknown "
                    f"module_code {wf.module_code!r}."
                )
            for pid in wf.ordered_page_ids:
                if pid not in valid_pages:
                    raise ValueError(
                        f"inferred_workflows[{wf.workflow_code}] references unknown "
                        f"page_id {pid!r}."
                    )
        if self.injection_warnings_count > 0 and not self.injection_suspect:
            raise ValueError(
                "injection_suspect must be True whenever injection_warnings_count > 0."
            )
        return self


class StartExploreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment_id: str | None = None
    entry_url: str | None = Field(default=None, max_length=2048)
    max_pages: int | None = Field(default=None, ge=1, le=250)
    max_depth: int | None = Field(default=None, ge=0, le=10)
    max_http_requests: int | None = Field(default=None, ge=10, le=5000)
    timeout_s: int | None = Field(default=None, ge=10, le=3600)
    credential_handle: str | None = Field(
        default=None, max_length=64, pattern=r"^(cred:)?[a-zA-Z0-9][a-zA-Z0-9_-]*$"
    )
    run_ai_synthesis: bool = False

    @field_validator("environment_id")
    @classmethod
    def _validate_env(cls, value: str | None) -> str | None:
        return validate_uuid4(value) if value is not None else None


class ResumeCrawlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credential_handle: str | None = Field(
        default=None, max_length=64, pattern=r"^(cred:)?[a-zA-Z0-9][a-zA-Z0-9_-]*$"
    )


class CrawlSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    environment_id: str
    knowledge_map_id: str | None
    job_id: str | None
    status: CrawlStatus
    entry_url: str
    pages_visited: int
    max_pages: int
    max_depth: int
    auth_mode: AuthMode
    http_requests_made: int = 0
    apis_discovered: int = 0
    injection_warnings_count: int = 0
    current_url: str | None = None
    latest_screenshot_artifact_id: str | None = None
    analysis_summary: dict[str, object] | None = None
    started_at: str | None
    completed_at: str | None
    error_summary: str | None
    created_at: str
    updated_at: str


class StartExploreResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    crawl_session_id: str
    job_id: str
    knowledge_map_id: str | None = None
    status: CrawlStatus


class KnowledgeMapSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    environment_id: str
    version: int
    parent_map_id: str | None
    crawl_session_id: str | None
    is_latest: bool
    stats: dict[str, int]
    app_summary: dict[str, object]
    created_at: str


class InteractiveElementResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    page_node_id: str
    element_ref: str
    tag: str
    role: str
    accessible_name: str
    element_kind: ElementKind
    locator_candidates: list[dict[str, str]]
    form_group_id: str | None
    input_type: str | None
    is_required: bool
    validation_attrs: dict[str, str]
    safety_flag: SafetyFlag
    created_at: str


class PageNodeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    knowledge_map_id: str
    url_raw: str
    url_template: str
    http_status: int
    title: str | None
    page_type: PageType
    requires_auth: bool
    dom_signature_hash: str
    content_fingerprint: str
    a11y_summary: dict[str, object]
    trust_level: Literal["untrusted_derived"]
    injection_suspect: bool
    screenshot_artifact_id: str | None
    console_error_count: int
    failed_network_count: int
    depth: int
    created_at: str


class WorkflowEdgeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    knowledge_map_id: str
    from_page_id: str
    to_page_id: str
    trigger_element_id: str | None
    action_type: WorkflowActionType
    label_summary: str
    observed_status: int | None
    created_at: str


class ApiEndpointResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    knowledge_map_id: str
    method: str
    path_template: str
    sample_status: int
    content_type: str | None
    requires_auth: bool
    request_keys: list[str]
    response_keys: list[str]
    observed_from_page_id: str | None
    safety_class: ApiSafetyClass
    created_at: str


class KnowledgeMapDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    map: KnowledgeMapSummaryResponse
    page_nodes: list[PageNodeResponse]
    interactive_elements: list[InteractiveElementResponse]
    workflow_edges: list[WorkflowEdgeResponse]
    api_endpoints: list[ApiEndpointResponse]
    total_pages: int
    total_elements: int
    total_edges: int
    total_apis: int
    offset: int
    limit: int
    has_more: bool
