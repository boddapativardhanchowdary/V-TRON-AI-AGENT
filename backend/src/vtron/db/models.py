"""SQLAlchemy 2.x Phase 1 portable models with composite FKs and CHECK constraints."""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    additional_requirements: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_browser: Mapped[str] = mapped_column(Text, nullable=False, default="chromium")
    retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    max_run_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=2.0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("status IN ('active','archived')", name="ck_projects_status"),
        CheckConstraint(
            "default_browser IN ('chromium','firefox','webkit')",
            name="ck_projects_default_browser",
        ),
    )


class Environment(Base):
    __tablename__ = "environments"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    env_type: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_origins_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    login_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    login_post_paths_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    allow_self_signed_tls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rate_limit_rps: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    max_crawl_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    max_steps_per_test: Mapped[int] = mapped_column(Integer, nullable=False, default=25)
    is_default: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    connection_status: Mapped[str] = mapped_column(Text, nullable=False, default="unknown")
    last_checked_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    prod_authorized_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    prod_authorization_statement: Mapped[str | None] = mapped_column(Text, nullable=True)
    prod_authorized_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    prod_expires_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    prod_read_only: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    prod_revoked_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_env_project_name"),
        UniqueConstraint("project_id", "id", name="uq_env_project_id"),
        Index("ix_env_project_type", "project_id", "env_type"),
        CheckConstraint(
            "env_type IN ('local','dev','qa','staging','prod')",
            name="ck_env_type",
        ),
        CheckConstraint(
            "connection_status IN ('unknown','connected','auth_required','failed')",
            name="ck_env_conn_status",
        ),
        CheckConstraint(
            "env_type != 'prod' OR (prod_read_only = 1 AND prod_expires_at IS NOT NULL "
            "AND prod_authorized_at IS NOT NULL AND prod_authorized_by IS NOT NULL "
            "AND prod_authorization_statement IS NOT NULL AND allow_self_signed_tls = 0)",
            name="ck_env_prod_policy",
        ),
        CheckConstraint(
            "allow_self_signed_tls = 0 OR env_type IN ('local', 'dev')",
            name="ck_env_self_signed_tls",
        ),
    )


class CredentialVaultEntry(Base):
    __tablename__ = "credential_vault_entries"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    environment_id: Mapped[str] = mapped_column(Text, nullable=False)
    handle_label: Mapped[str] = mapped_column(Text, nullable=False)
    account_role: Mapped[str] = mapped_column(Text, nullable=False, default="standard")
    secret_blob_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    iv_hex: Mapped[str] = mapped_column(Text, nullable=False)
    auth_tag_hex: Mapped[str] = mapped_column(Text, nullable=False)
    kdf_salt_hex: Mapped[str] = mapped_column(Text, nullable=False)
    aad_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_dedicated_test_account: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    login_selectors_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_used_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_vault_project_env",
        ),
        UniqueConstraint("project_id", "handle_label", name="uq_vault_project_handle"),
        UniqueConstraint("project_id", "id", name="uq_vault_project_id"),
        CheckConstraint("length(iv_hex) = 24", name="ck_vault_iv_len"),
        CheckConstraint("length(auth_tag_hex) = 32", name="ck_vault_tag_len"),
        CheckConstraint("length(kdf_salt_hex) = 64", name="ck_vault_salt_len"),
    )


class EvidenceArtifact(Base):
    __tablename__ = "evidence_artifacts"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    execution_run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    test_case_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    step_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifact_type: Mapped[str] = mapped_column(Text, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(Text, nullable=False)
    redacted: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    pinned_retain: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("project_id", "id", name="uq_artifact_project_id"),
        Index("ix_artifact_project_sha", "project_id", "sha256_hash"),
    )


class AnalysisSnapshot(Base):
    __tablename__ = "analysis_snapshots"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    environment_id: Mapped[str] = mapped_column(Text, nullable=False)
    connection_status: Mapped[str] = mapped_column(Text, nullable=False)
    final_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    auth_wall_detected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    injection_suspect: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    browser_probe_executed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    browser_probe_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    screenshot_artifact_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    analysis_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_mode_used: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_analysis_project_env",
        ),
        ForeignKeyConstraint(
            ["project_id", "screenshot_artifact_id"],
            ["evidence_artifacts.project_id", "evidence_artifacts.id"],
            ondelete="SET NULL",
            name="fk_analysis_project_screenshot",
        ),
        UniqueConstraint("project_id", "id", name="uq_analysis_project_id"),
        Index("ix_analysis_project_created", "project_id", "created_at"),
    )


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    job_type: Mapped[str] = mapped_column(Text, nullable=False)
    orchestrator_state: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    checkpoint_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    heartbeat_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("project_id", "id", name="uq_job_project_id"),
        Index("ix_jobs_project_status", "project_id", "status"),
        CheckConstraint(
            "status IN ('queued','running','paused','completed',"
            "'failed','cancelled','interrupted')",
            name="ck_jobs_status",
        ),
    )


class AuditEvent(Base):
    """Append-only hash-chained audit trail with NO ON DELETE CASCADE."""

    __tablename__ = "audit_events"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    # Intentionally NO ForeignKey / NO ON DELETE CASCADE so project deletion keeps audit trail
    project_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_redacted_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    prev_hash: Mapped[str] = mapped_column(Text, nullable=False)
    event_hash: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        Index("ix_audit_project_seq", "project_id", "seq"),
        CheckConstraint(
            "decision IN ('allow','deny','approved','blocked','info','warn')",
            name="ck_audit_decision",
        ),
    )


class TraceSpan(Base):
    __tablename__ = "trace_spans"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
    trace_id: Mapped[str] = mapped_column(Text, nullable=False)
    span_id: Mapped[str] = mapped_column(Text, nullable=False)
    parent_span_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    agent_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    attributes_redacted_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    started_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        Index("ix_trace_project_trace", "project_id", "trace_id"),
        Index("ix_trace_started_at", "started_at"),
    )


class KnowledgeMap(Base):
    __tablename__ = "knowledge_maps"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    environment_id: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_map_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    crawl_session_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    app_summary_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    stats_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    is_latest: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_kmap_project_env",
        ),
        ForeignKeyConstraint(
            ["project_id", "parent_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            name="fk_kmap_project_parent",
        ),
        UniqueConstraint("project_id", "id", name="uq_kmap_project_id"),
        UniqueConstraint("project_id", "environment_id", "version", name="uq_kmap_env_version"),
        Index("ix_kmap_project_env_latest", "project_id", "environment_id", "is_latest"),
        CheckConstraint("version >= 1", name="ck_kmap_version_pos"),
        CheckConstraint("is_latest IN (0, 1)", name="ck_kmap_is_latest"),
    )


class CrawlSession(Base):
    __tablename__ = "crawl_sessions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    environment_id: Mapped[str] = mapped_column(Text, nullable=False)
    knowledge_map_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    entry_url: Mapped[str] = mapped_column(Text, nullable=False)
    pages_visited: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    max_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
    auth_mode: Mapped[str] = mapped_column(Text, nullable=False, default="anonymous")
    analysis_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_crawl_project_env",
        ),
        ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            name="fk_crawl_project_kmap",
        ),
        ForeignKeyConstraint(
            ["project_id", "job_id"],
            ["jobs.project_id", "jobs.id"],
            name="fk_crawl_project_job",
        ),
        UniqueConstraint("project_id", "id", name="uq_crawl_project_id"),
        Index("ix_crawl_project_started", "project_id", "started_at"),
        CheckConstraint(
            "status IN ('pending','running','paused','paused_auth','completed',"
            "'budget_exhausted','failed','cancelled')",
            name="ck_crawl_status",
        ),
        CheckConstraint(
            "auth_mode IN ('anonymous','credential_ref','manual_paused')",
            name="ck_crawl_auth_mode",
        ),
    )


class PageNode(Base):
    __tablename__ = "page_nodes"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    knowledge_map_id: Mapped[str] = mapped_column(Text, nullable=False)
    url_raw: Mapped[str] = mapped_column(Text, nullable=False)
    url_template: Mapped[str] = mapped_column(Text, nullable=False)
    http_status: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_type: Mapped[str] = mapped_column(Text, nullable=False, default="other")
    requires_auth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dom_signature_hash: Mapped[str] = mapped_column(Text, nullable=False)
    content_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    a11y_summary_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    trust_level: Mapped[str] = mapped_column(Text, nullable=False, default="untrusted_derived")
    injection_suspect: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    screenshot_artifact_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    console_error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_network_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_page_project_kmap",
        ),
        ForeignKeyConstraint(
            ["project_id", "screenshot_artifact_id"],
            ["evidence_artifacts.project_id", "evidence_artifacts.id"],
            name="fk_page_project_screenshot",
        ),
        UniqueConstraint("project_id", "id", name="uq_page_project_id"),
        Index("ix_page_project_kmap_tpl", "project_id", "knowledge_map_id", "url_template"),
        CheckConstraint(
            "page_type IN ('home','login','register','list','detail','form',"
            "'dashboard','settings','error','other')",
            name="ck_page_type",
        ),
        CheckConstraint("trust_level = 'untrusted_derived'", name="ck_page_trust_level"),
        CheckConstraint("injection_suspect IN (0, 1)", name="ck_page_injection"),
    )


class InteractiveElement(Base):
    __tablename__ = "interactive_elements"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    page_node_id: Mapped[str] = mapped_column(Text, nullable=False)
    element_ref: Mapped[str] = mapped_column(Text, nullable=False)
    tag: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    accessible_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    element_kind: Mapped[str] = mapped_column(Text, nullable=False)
    locator_candidates_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    form_group_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_required: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    validation_attrs_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    safety_flag: Mapped[str] = mapped_column(Text, nullable=False, default="safe")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "page_node_id"],
            ["page_nodes.project_id", "page_nodes.id"],
            ondelete="CASCADE",
            name="fk_elem_project_page",
        ),
        UniqueConstraint("project_id", "id", name="uq_elem_project_id"),
        Index("ix_elem_project_page", "project_id", "page_node_id"),
        CheckConstraint(
            "element_kind IN ('link','button','input','textarea','select','checkbox',"
            "'radio','table','list','nav_menu','form')",
            name="ck_elem_kind",
        ),
        CheckConstraint(
            "safety_flag IN ('safe','submit','auth','destructive_suspect','payment_suspect')",
            name="ck_elem_safety_flag",
        ),
        CheckConstraint("length(accessible_name) <= 256", name="ck_elem_name_len"),
    )


class WorkflowEdge(Base):
    __tablename__ = "workflow_edges"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    knowledge_map_id: Mapped[str] = mapped_column(Text, nullable=False)
    from_page_id: Mapped[str] = mapped_column(Text, nullable=False)
    to_page_id: Mapped[str] = mapped_column(Text, nullable=False)
    trigger_element_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    action_type: Mapped[str] = mapped_column(Text, nullable=False)
    label_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    observed_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_edge_project_kmap",
        ),
        ForeignKeyConstraint(
            ["project_id", "from_page_id"],
            ["page_nodes.project_id", "page_nodes.id"],
            ondelete="CASCADE",
            name="fk_edge_project_from",
        ),
        ForeignKeyConstraint(
            ["project_id", "to_page_id"],
            ["page_nodes.project_id", "page_nodes.id"],
            ondelete="CASCADE",
            name="fk_edge_project_to",
        ),
        ForeignKeyConstraint(
            ["project_id", "trigger_element_id"],
            ["interactive_elements.project_id", "interactive_elements.id"],
            name="fk_edge_project_trigger",
        ),
        UniqueConstraint("project_id", "id", name="uq_edge_project_id"),
        Index("ix_edge_project_kmap", "project_id", "knowledge_map_id"),
        CheckConstraint(
            "action_type IN ('link_nav','form_submit','redirect','menu_click','api_transition')",
            name="ck_edge_action_type",
        ),
    )


class ApiEndpoint(Base):
    __tablename__ = "api_endpoints"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    knowledge_map_id: Mapped[str] = mapped_column(Text, nullable=False)
    method: Mapped[str] = mapped_column(Text, nullable=False)
    path_template: Mapped[str] = mapped_column(Text, nullable=False)
    sample_status: Mapped[int] = mapped_column(Integer, nullable=False)
    content_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    requires_auth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    request_keys_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    response_keys_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    observed_from_page_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    safety_class: Mapped[str] = mapped_column(Text, nullable=False, default="read-only")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_api_project_kmap",
        ),
        ForeignKeyConstraint(
            ["project_id", "observed_from_page_id"],
            ["page_nodes.project_id", "page_nodes.id"],
            name="fk_api_project_page",
        ),
        UniqueConstraint("project_id", "id", name="uq_api_project_id"),
        Index("ix_api_project_kmap", "project_id", "knowledge_map_id"),
        CheckConstraint(
            "method IN ('GET','POST','PUT','PATCH','DELETE','OPTIONS','HEAD')",
            name="ck_api_method",
        ),
        CheckConstraint(
            "safety_class IN ('read-only','reversible-write','irreversible/external')",
            name="ck_api_safety_class",
        ),
    )


class LlmBudgetReservation(Base):
    """Atomic BEGIN IMMEDIATE pre-call reservation ledger reconciled against trace_spans."""

    __tablename__ = "llm_budget_reservations"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_id: Mapped[str] = mapped_column(Text, nullable=False)
    day_utc: Mapped[str] = mapped_column(Text, nullable=False)
    reserved_usd: Mapped[float] = mapped_column(Float, nullable=False)
    actual_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="reserved")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        Index("ix_budget_res_day_status", "day_utc", "status"),
        Index("ix_budget_res_run_status", "run_id", "status"),
        CheckConstraint(
            "status IN ('reserved','reconciled','released')",
            name="ck_budget_res_status",
        ),
        CheckConstraint("reserved_usd >= 0", name="ck_budget_res_reserved_nonneg"),
        CheckConstraint(
            "actual_usd IS NULL OR actual_usd >= 0",
            name="ck_budget_res_actual_nonneg",
        ),
    )


class DbConnection(Base):
    __tablename__ = "db_connections"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    environment_id: Mapped[str] = mapped_column(Text, nullable=False)
    engine: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    connection_blob_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    iv_hex: Mapped[str] = mapped_column(Text, nullable=False)
    auth_tag_hex: Mapped[str] = mapped_column(Text, nullable=False)
    kdf_salt_hex: Mapped[str] = mapped_column(Text, nullable=False)
    aad_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    read_only_verified: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    allowed_schemas_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    pii_mask_columns_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    is_enabled: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_dbconn_project_env",
        ),
        UniqueConstraint("project_id", "id", name="uq_dbconn_project_id"),
        UniqueConstraint("project_id", "label", name="uq_dbconn_project_label"),
        CheckConstraint("engine IN ('postgres','mysql','sqlite')", name="ck_dbconn_engine"),
        CheckConstraint("length(iv_hex) = 24", name="ck_dbconn_iv_len"),
        CheckConstraint("length(auth_tag_hex) = 32", name="ck_dbconn_tag_len"),
        CheckConstraint("length(kdf_salt_hex) = 64", name="ck_dbconn_salt_len"),
        CheckConstraint("read_only_verified IN (0, 1)", name="ck_dbconn_ro_verified"),
        CheckConstraint("is_enabled IN (0, 1)", name="ck_dbconn_enabled"),
    )


class Module(Base):
    __tablename__ = "modules"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    knowledge_map_id: Mapped[str] = mapped_column(Text, nullable=False)
    module_code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    business_purpose: Mapped[str] = mapped_column(Text, nullable=False, default="")
    risk_level: Mapped[str] = mapped_column(Text, nullable=False, default="medium")
    page_node_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    inferred_validations_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    missing_validation_hints_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_mod_project_kmap",
        ),
        UniqueConstraint("project_id", "id", name="uq_mod_project_id"),
        UniqueConstraint(
            "project_id", "knowledge_map_id", "module_code", name="uq_mod_project_kmap_code"
        ),
        CheckConstraint(
            "risk_level IN ('critical','high','medium','low')",
            name="ck_mod_risk_level",
        ),
    )


class Workflow(Base):
    __tablename__ = "workflows"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    knowledge_map_id: Mapped[str] = mapped_column(Text, nullable=False)
    module_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    workflow_code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ordered_page_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    preconditions_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    business_criticality: Mapped[str] = mapped_column(Text, nullable=False, default="medium")
    integration_points_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_wf_project_kmap",
        ),
        ForeignKeyConstraint(
            ["project_id", "module_id"],
            ["modules.project_id", "modules.id"],
            name="fk_wf_project_mod",
        ),
        UniqueConstraint("project_id", "id", name="uq_wf_project_id"),
        UniqueConstraint(
            "project_id", "knowledge_map_id", "workflow_code", name="uq_wf_project_kmap_code"
        ),
        CheckConstraint(
            "business_criticality IN ('critical','high','medium','low')",
            name="ck_wf_criticality",
        ),
    )


class DiffFinding(Base):
    __tablename__ = "diff_findings"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    base_map_id: Mapped[str] = mapped_column(Text, nullable=False)
    target_map_id: Mapped[str] = mapped_column(Text, nullable=False)
    change_type: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    module_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    impacted_test_case_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    detected_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "base_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_diff_project_base",
        ),
        ForeignKeyConstraint(
            ["project_id", "target_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_diff_project_target",
        ),
        ForeignKeyConstraint(
            ["project_id", "module_id"],
            ["modules.project_id", "modules.id"],
            name="fk_diff_project_mod",
        ),
        UniqueConstraint("project_id", "id", name="uq_diff_project_id"),
        CheckConstraint(
            "change_type IN ('page_added','page_removed','element_added','element_removed',"
            "'form_changed','workflow_changed','api_changed','ui_layout_shift')",
            name="ck_diff_change_type",
        ),
        CheckConstraint("severity IN ('high','medium','low')", name="ck_diff_severity"),
    )


class TestPlan(Base):
    __tablename__ = "test_plans"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    environment_id: Mapped[str] = mapped_column(Text, nullable=False)
    knowledge_map_id: Mapped[str] = mapped_column(Text, nullable=False)
    plan_code: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    strategy_summary: Mapped[str] = mapped_column(Text, nullable=False)
    capabilities_json: Mapped[str] = mapped_column(Text, nullable=False)
    browser_matrix_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    module_priorities_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    risk_areas_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    assumptions_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_plan_project_env",
        ),
        ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_plan_project_kmap",
        ),
        UniqueConstraint("project_id", "id", name="uq_plan_project_id"),
        UniqueConstraint("project_id", "plan_code", name="uq_plan_project_code"),
        CheckConstraint("status IN ('draft','active','superseded')", name="ck_plan_status"),
    )


class TestCase(Base):
    __tablename__ = "test_cases"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    module_id: Mapped[str] = mapped_column(Text, nullable=False)
    test_plan_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    workflow_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    tc_code: Mapped[str] = mapped_column(Text, nullable=False)
    scenario_title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    preconditions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    steps_json: Mapped[str] = mapped_column(Text, nullable=False)
    test_data_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    expected_result: Mapped[str] = mapped_column(Text, nullable=False)
    actual_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    execution_status: Mapped[str] = mapped_column(Text, nullable=False, default="NOT EXECUTED")
    evidence_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    capability_tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    priority: Mapped[str] = mapped_column(Text, nullable=False, default="P2")
    approval_state: Mapped[str] = mapped_column(Text, nullable=False, default="pending_review")
    dedup_hash: Mapped[str] = mapped_column(Text, nullable=False)
    duplicate_candidate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_regression_core: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source: Mapped[str] = mapped_column(Text, nullable=False, default="ai_generated")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "module_id"],
            ["modules.project_id", "modules.id"],
            ondelete="CASCADE",
            name="fk_tc_project_mod",
        ),
        ForeignKeyConstraint(
            ["project_id", "test_plan_id"],
            ["test_plans.project_id", "test_plans.id"],
            name="fk_tc_project_plan",
        ),
        ForeignKeyConstraint(
            ["project_id", "workflow_id"],
            ["workflows.project_id", "workflows.id"],
            name="fk_tc_project_wf",
        ),
        UniqueConstraint("project_id", "id", name="uq_tc_project_id"),
        UniqueConstraint("project_id", "tc_code", name="uq_tc_project_code"),
        Index("ix_tc_project_mod_approval", "project_id", "module_id", "approval_state"),
        Index("ix_tc_project_exec_status", "project_id", "execution_status"),
        Index("ix_tc_project_dedup", "project_id", "dedup_hash"),
        CheckConstraint(
            "execution_status IN ('PASS','FAIL','BLOCKED','NOT EXECUTED')",
            name="ck_tc_exec_status",
        ),
        CheckConstraint("priority IN ('P1','P2','P3','P4')", name="ck_tc_priority"),
        CheckConstraint(
            "approval_state IN ('pending_review','approved','rejected','needs_revision')",
            name="ck_tc_approval_state",
        ),
        CheckConstraint(
            "source IN ('ai_generated','human_created','ai_edited_by_human')",
            name="ck_tc_source",
        ),
        CheckConstraint("duplicate_candidate IN (0, 1)", name="ck_tc_dup_candidate"),
        CheckConstraint("is_regression_core IN (0, 1)", name="ck_tc_reg_core"),
        CheckConstraint("version >= 1", name="ck_tc_version_pos"),
    )


class TestApproval(Base):
    __tablename__ = "test_approvals"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    test_case_id: Mapped[str] = mapped_column(Text, nullable=False)
    test_case_version: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[str] = mapped_column(Text, nullable=False)
    reviewer: Mapped[str] = mapped_column(Text, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    edited_diff_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "test_case_id"],
            ["test_cases.project_id", "test_cases.id"],
            ondelete="CASCADE",
            name="fk_ta_project_tc",
        ),
        UniqueConstraint("project_id", "id", name="uq_ta_project_id"),
        Index("ix_ta_project_tc_ver", "project_id", "test_case_id", "test_case_version"),
        CheckConstraint(
            "decision IN ('approved','rejected','needs_revision')",
            name="ck_ta_decision",
        ),
        CheckConstraint("test_case_version >= 1", name="ck_ta_tc_ver_pos"),
        CheckConstraint(
            "reviewer NOT LIKE 'agent:%' AND reviewer != 'system' AND length(trim(reviewer)) > 0",
            name="ck_ta_human_reviewer",
        ),
    )


class RegressionSuite(Base):
    __tablename__ = "regression_suites"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    suite_type: Mapped[str] = mapped_column(Text, nullable=False)
    base_knowledge_map_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_knowledge_map_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "base_knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            name="fk_regsuite_project_base",
        ),
        ForeignKeyConstraint(
            ["project_id", "target_knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            name="fk_regsuite_project_target",
        ),
        ForeignKeyConstraint(
            ["project_id", "last_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_regsuite_project_lastrun",
        ),
        UniqueConstraint("project_id", "id", name="uq_regsuite_project_id"),
        CheckConstraint(
            "suite_type IN ('core_smoke','change_impact','bug_retest','custom')",
            name="ck_regsuite_type",
        ),
    )


class ExecutionRun(Base):
    __tablename__ = "execution_runs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    environment_id: Mapped[str] = mapped_column(Text, nullable=False)
    test_plan_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    regression_suite_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    run_code: Mapped[str] = mapped_column(Text, nullable=False)
    run_type: Mapped[str] = mapped_column(Text, nullable=False)
    browser_matrix_json: Mapped[str] = mapped_column(Text, nullable=False, default='["chromium"]')
    suite_config_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default='{"persist_session_state":"none","repro_replay_count":2}',
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued")
    total_cases: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    not_executed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    llm_tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    llm_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_run_project_env",
        ),
        ForeignKeyConstraint(
            ["project_id", "test_plan_id"],
            ["test_plans.project_id", "test_plans.id"],
            name="fk_run_project_plan",
        ),
        ForeignKeyConstraint(
            ["project_id", "regression_suite_id"],
            ["regression_suites.project_id", "regression_suites.id"],
            name="fk_run_project_regsuite",
        ),
        ForeignKeyConstraint(
            ["project_id", "job_id"],
            ["jobs.project_id", "jobs.id"],
            name="fk_run_project_job",
        ),
        UniqueConstraint("project_id", "id", name="uq_run_project_id"),
        UniqueConstraint("project_id", "run_code", name="uq_run_project_code"),
        Index("ix_run_project_started", "project_id", "started_at"),
        CheckConstraint(
            "run_type IN ('full','selected','regression','bug_repro','bug_retest')",
            name="ck_run_type",
        ),
        CheckConstraint(
            "status IN ('queued','running','paused','paused_approval','completed',"
            "'budget_exhausted','failed','cancelled','interrupted')",
            name="ck_run_status",
        ),
        CheckConstraint(
            "total_cases >= 0 AND passed_count >= 0 AND failed_count >= 0 "
            "AND blocked_count >= 0 AND not_executed_count >= 0",
            name="ck_run_counts_nonneg",
        ),
        CheckConstraint("llm_tokens_used >= 0 AND llm_cost_usd >= 0", name="ck_run_llm_nonneg"),
    )


class TestExecutionStep(Base):
    __tablename__ = "test_execution_steps"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    execution_run_id: Mapped[str] = mapped_column(Text, nullable=False)
    test_case_id: Mapped[str] = mapped_column(Text, nullable=False)
    browser_name: Mapped[str] = mapped_column(Text, nullable=False)
    browser_version: Mapped[str] = mapped_column(Text, nullable=False, default="")
    viewport: Mapped[str] = mapped_column(Text, nullable=False, default="1280x720")
    step_no: Mapped[int] = mapped_column(Integer, nullable=False)
    loop_phase: Mapped[str] = mapped_column(Text, nullable=False)
    action_name: Mapped[str] = mapped_column(Text, nullable=False)
    target_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(Text, nullable=False)
    assertion_executed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    assertion_result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_class: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    screenshot_artifact_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    log_excerpt_redacted: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    flaky_hint: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "execution_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            ondelete="CASCADE",
            name="fk_step_project_run",
        ),
        ForeignKeyConstraint(
            ["project_id", "test_case_id"],
            ["test_cases.project_id", "test_cases.id"],
            ondelete="CASCADE",
            name="fk_step_project_tc",
        ),
        ForeignKeyConstraint(
            ["project_id", "screenshot_artifact_id"],
            ["evidence_artifacts.project_id", "evidence_artifacts.id"],
            name="fk_step_project_shot",
        ),
        UniqueConstraint("project_id", "id", name="uq_step_project_id"),
        Index(
            "ix_step_project_run_tc_no",
            "project_id",
            "execution_run_id",
            "test_case_id",
            "step_no",
        ),
        CheckConstraint(
            "browser_name IN ('chromium','firefox','webkit')",
            name="ck_step_browser",
        ),
        CheckConstraint(
            "status IN ('pass','fail','blocked','skipped','retried')",
            name="ck_step_status",
        ),
        CheckConstraint("assertion_executed IN (0, 1)", name="ck_step_assertion_exec"),
        CheckConstraint("flaky_hint IN (0, 1)", name="ck_step_flaky_hint"),
        CheckConstraint("duration_ms >= 0 AND retry_count >= 0", name="ck_step_nonneg"),
        CheckConstraint(
            "failure_class IS NULL OR failure_class IN ('actual_defect','expected_behavior',"
            "'environment_failure','network_failure','auth_failure','inconclusive')",
            name="ck_step_failure_class",
        ),
    )


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    execution_run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_type: Mapped[str] = mapped_column(Text, nullable=False)
    requested_by_agent: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    action_payload_redacted_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    risk_reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    single_use_token_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "execution_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            ondelete="CASCADE",
            name="fk_appreq_project_run",
        ),
        ForeignKeyConstraint(
            ["project_id", "job_id"],
            ["jobs.project_id", "jobs.id"],
            name="fk_appreq_project_job",
        ),
        UniqueConstraint("project_id", "id", name="uq_appreq_project_id"),
        Index("ix_appreq_project_status", "project_id", "status"),
        CheckConstraint(
            "request_type IN ('credentials_needed','destructive_action',"
            "'prod_action','mutating_api')",
            name="ck_appreq_type",
        ),
        CheckConstraint(
            "status IN ('pending','approved','denied','consumed','revoked','expired')",
            name="ck_appreq_status",
        ),
        CheckConstraint(
            "decided_by IS NULL OR (decided_by NOT LIKE 'agent:%' AND decided_by != 'system' "
            "AND length(trim(decided_by)) > 0)",
            name="ck_appreq_human_decider",
        ),
    )


class BugReport(Base):
    __tablename__ = "bug_reports"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    module_id: Mapped[str] = mapped_column(Text, nullable=False)
    bug_code: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    preconditions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    steps_to_reproduce_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    expected_result: Mapped[str] = mapped_column(Text, nullable=False)
    actual_result: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(Text, nullable=False)
    environment_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    browser_info_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    screenshot_artifact_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    execution_log_artifact_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    execution_logs_excerpt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reproducibility_status: Mapped[str] = mapped_column(Text, nullable=False)
    bug_status: Mapped[str] = mapped_column(Text, nullable=False, default="suspected")
    failure_class: Mapped[str] = mapped_column(Text, nullable=False)
    source_run_id: Mapped[str] = mapped_column(Text, nullable=False)
    repro_run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    retest_run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    linked_test_case_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    dedup_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "module_id"],
            ["modules.project_id", "modules.id"],
            name="fk_bug_project_mod",
        ),
        ForeignKeyConstraint(
            ["project_id", "execution_log_artifact_id"],
            ["evidence_artifacts.project_id", "evidence_artifacts.id"],
            name="fk_bug_project_logart",
        ),
        ForeignKeyConstraint(
            ["project_id", "source_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_bug_project_sourcerun",
        ),
        ForeignKeyConstraint(
            ["project_id", "repro_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_bug_project_reprorun",
        ),
        ForeignKeyConstraint(
            ["project_id", "retest_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_bug_project_retestrun",
        ),
        ForeignKeyConstraint(
            ["project_id", "linked_test_case_id"],
            ["test_cases.project_id", "test_cases.id"],
            name="fk_bug_project_tc",
        ),
        UniqueConstraint("project_id", "id", name="uq_bug_project_id"),
        UniqueConstraint("project_id", "bug_code", name="uq_bug_project_code"),
        Index("ix_bug_project_status_sev", "project_id", "bug_status", "severity"),
        Index("ix_bug_project_dedup", "project_id", "dedup_fingerprint"),
        CheckConstraint(
            "severity IN ('Critical','High','Medium','Low')",
            name="ck_bug_severity",
        ),
        CheckConstraint("priority IN ('P1','P2','P3','P4')", name="ck_bug_priority"),
        CheckConstraint(
            "reproducibility_status IN ('reproduced_consistent','reproduced_intermittent',"
            "'not_reproduced','pending_repro')",
            name="ck_bug_repro_status",
        ),
        CheckConstraint(
            "bug_status IN ('suspected','confirmed','triaged','in_progress',"
            "'fixed_pending_retest','verified_fixed','reopened','wont_fix',"
            "'duplicate','rejected_not_a_bug')",
            name="ck_bug_status",
        ),
        CheckConstraint(
            "failure_class IN ('actual_defect','inconclusive')",
            name="ck_bug_failure_class",
        ),
    )


class BugStatusHistory(Base):
    __tablename__ = "bug_status_history"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    bug_id: Mapped[str] = mapped_column(Text, nullable=False)
    from_status: Mapped[str] = mapped_column(Text, nullable=False)
    to_status: Mapped[str] = mapped_column(Text, nullable=False)
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    linked_run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "bug_id"],
            ["bug_reports.project_id", "bug_reports.id"],
            ondelete="CASCADE",
            name="fk_bughist_project_bug",
        ),
        ForeignKeyConstraint(
            ["project_id", "linked_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_bughist_project_run",
        ),
        UniqueConstraint("project_id", "id", name="uq_bughist_project_id"),
    )


class RegressionSuiteCase(Base):
    __tablename__ = "regression_suite_cases"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    regression_suite_id: Mapped[str] = mapped_column(Text, nullable=False)
    test_case_id: Mapped[str] = mapped_column(Text, nullable=False)
    inclusion_reason: Mapped[str] = mapped_column(Text, nullable=False)
    added_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "regression_suite_id"],
            ["regression_suites.project_id", "regression_suites.id"],
            ondelete="CASCADE",
            name="fk_regcase_project_suite",
        ),
        ForeignKeyConstraint(
            ["project_id", "test_case_id"],
            ["test_cases.project_id", "test_cases.id"],
            ondelete="CASCADE",
            name="fk_regcase_project_tc",
        ),
        UniqueConstraint("project_id", "id", name="uq_regcase_project_id"),
        UniqueConstraint(
            "regression_suite_id", "test_case_id", name="uq_regcase_suite_tc"
        ),
        CheckConstraint(
            "inclusion_reason IN ('core','diff_impact','bug_retest','manual')",
            name="ck_regcase_reason",
        ),
    )


class TraceabilityLink(Base):
    __tablename__ = "traceability_links"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[str] = mapped_column(Text, nullable=False)
    relation: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("project_id", "id", name="uq_trace_link_project_id"),
        Index("ix_tracelink_project_src", "project_id", "source_type", "source_id"),
        Index("ix_tracelink_project_tgt", "project_id", "target_type", "target_id"),
        CheckConstraint(
            "source_type IN ('requirement','module','workflow','page','diff_finding',"
            "'test_plan','test_case','execution_run','evidence','bug','regression_suite')",
            name="ck_tracelink_src_type",
        ),
        CheckConstraint(
            "target_type IN ('requirement','module','workflow','page','diff_finding',"
            "'test_plan','test_case','execution_run','evidence','bug','regression_suite')",
            name="ck_tracelink_tgt_type",
        ),
        CheckConstraint(
            "relation IN ('covers','validates','triggers','proves',"
            "'regresses','retests','supersedes')",
            name="ck_tracelink_relation",
        ),
    )


class ReportArtifact(Base):
    __tablename__ = "report_artifacts"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    execution_run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    report_code: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    report_bundle_json: Mapped[str] = mapped_column(Text, nullable=False)
    pdf_storage_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    xlsx_storage_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    pdf_sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    xlsx_sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    generated_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "execution_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_report_project_run",
        ),
        UniqueConstraint("project_id", "id", name="uq_report_project_id"),
        UniqueConstraint("project_id", "report_code", name="uq_report_project_code"),
    )


class VcsWebhookConfig(Base):
    __tablename__ = "vcs_webhook_configs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    direction: Mapped[str] = mapped_column(Text, nullable=False)
    webhook_secret_blob_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    iv_hex: Mapped[str] = mapped_column(Text, nullable=False)
    auth_tag_hex: Mapped[str] = mapped_column(Text, nullable=False)
    kdf_salt_hex: Mapped[str] = mapped_column(Text, nullable=False)
    aad_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    event_filters_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    is_enabled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("project_id", "id", name="uq_webhook_project_id"),
        CheckConstraint(
            "provider IN ('github','gitlab','azure_devops','generic')",
            name="ck_webhook_provider",
        ),
        CheckConstraint("direction IN ('inbound','outbound')", name="ck_webhook_direction"),
        CheckConstraint("length(iv_hex) = 24", name="ck_webhook_iv_len"),
        CheckConstraint("length(auth_tag_hex) = 32", name="ck_webhook_tag_len"),
        CheckConstraint("length(kdf_salt_hex) = 64", name="ck_webhook_salt_len"),
        CheckConstraint("is_enabled IN (0, 1)", name="ck_webhook_enabled"),
    )
