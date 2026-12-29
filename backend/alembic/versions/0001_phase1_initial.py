"""Phase 1 initial schema with composite FKs, prod CHECK/TTL triggers, and immutable audit trail.

Revision ID: 0001_phase1_initial
Revises:
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_phase1_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("additional_requirements", sa.Text(), nullable=True),
        sa.Column("default_browser", sa.Text(), nullable=False),
        sa.Column("retention_days", sa.Integer(), nullable=False),
        sa.Column("max_run_cost_usd", sa.Float(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("status IN ('active','archived')", name="ck_projects_status"),
        sa.CheckConstraint(
            "default_browser IN ('chromium','firefox','webkit')",
            name="ck_projects_default_browser",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )

    op.create_table(
        "environments",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("env_type", sa.Text(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("allowed_origins_json", sa.Text(), nullable=False),
        sa.Column("login_url", sa.Text(), nullable=True),
        sa.Column("login_post_paths_json", sa.Text(), nullable=False),
        sa.Column("allow_self_signed_tls", sa.Integer(), nullable=False),
        sa.Column("rate_limit_rps", sa.Float(), nullable=False),
        sa.Column("max_crawl_pages", sa.Integer(), nullable=False),
        sa.Column("max_steps_per_test", sa.Integer(), nullable=False),
        sa.Column("is_default", sa.Integer(), nullable=False),
        sa.Column("connection_status", sa.Text(), nullable=False),
        sa.Column("last_checked_at", sa.Text(), nullable=True),
        sa.Column("last_error_summary", sa.Text(), nullable=True),
        sa.Column("prod_authorized_by", sa.Text(), nullable=True),
        sa.Column("prod_authorization_statement", sa.Text(), nullable=True),
        sa.Column("prod_authorized_at", sa.Text(), nullable=True),
        sa.Column("prod_expires_at", sa.Text(), nullable=True),
        sa.Column("prod_read_only", sa.Integer(), nullable=False),
        sa.Column("prod_revoked_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "env_type IN ('local','dev','qa','staging','prod')",
            name="ck_env_type",
        ),
        sa.CheckConstraint(
            "connection_status IN ('unknown','connected','auth_required','failed')",
            name="ck_env_conn_status",
        ),
        sa.CheckConstraint(
            "env_type != 'prod' OR (prod_read_only = 1 AND prod_expires_at IS NOT NULL "
            "AND prod_authorized_at IS NOT NULL AND prod_authorized_by IS NOT NULL "
            "AND prod_authorization_statement IS NOT NULL AND allow_self_signed_tls = 0)",
            name="ck_env_prod_policy",
        ),
        sa.CheckConstraint(
            "allow_self_signed_tls = 0 OR env_type IN ('local', 'dev')",
            name="ck_env_self_signed_tls",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_env_project_id"),
        sa.UniqueConstraint("project_id", "name", name="uq_env_project_name"),
    )
    op.create_index("ix_env_project_type", "environments", ["project_id", "env_type"])

    op.create_table(
        "credential_vault_entries",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("handle_label", sa.Text(), nullable=False),
        sa.Column("account_role", sa.Text(), nullable=False),
        sa.Column("secret_blob_ciphertext", sa.Text(), nullable=False),
        sa.Column("iv_hex", sa.Text(), nullable=False),
        sa.Column("auth_tag_hex", sa.Text(), nullable=False),
        sa.Column("kdf_salt_hex", sa.Text(), nullable=False),
        sa.Column("aad_version", sa.Integer(), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        sa.Column("is_dedicated_test_account", sa.Integer(), nullable=False),
        sa.Column("login_selectors_json", sa.Text(), nullable=True),
        sa.Column("last_used_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("length(iv_hex) = 24", name="ck_vault_iv_len"),
        sa.CheckConstraint("length(auth_tag_hex) = 32", name="ck_vault_tag_len"),
        sa.CheckConstraint("length(kdf_salt_hex) = 64", name="ck_vault_salt_len"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_vault_project_env",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "handle_label", name="uq_vault_project_handle"),
        sa.UniqueConstraint("project_id", "id", name="uq_vault_project_id"),
    )

    op.create_table(
        "evidence_artifacts",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("execution_run_id", sa.Text(), nullable=True),
        sa.Column("test_case_id", sa.Text(), nullable=True),
        sa.Column("step_id", sa.Text(), nullable=True),
        sa.Column("artifact_type", sa.Text(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("sha256_hash", sa.Text(), nullable=False),
        sa.Column("redacted", sa.Integer(), nullable=False),
        sa.Column("pinned_retain", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_artifact_project_id"),
    )
    op.create_index("ix_artifact_project_sha", "evidence_artifacts", ["project_id", "sha256_hash"])

    op.create_table(
        "analysis_snapshots",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("connection_status", sa.Text(), nullable=False),
        sa.Column("final_url", sa.Text(), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("page_title", sa.Text(), nullable=True),
        sa.Column("auth_wall_detected", sa.Integer(), nullable=False),
        sa.Column("injection_suspect", sa.Integer(), nullable=False),
        sa.Column("browser_probe_executed", sa.Integer(), nullable=False),
        sa.Column("browser_probe_note", sa.Text(), nullable=True),
        sa.Column("screenshot_artifact_id", sa.Text(), nullable=True),
        sa.Column("analysis_json", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("llm_mode_used", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_analysis_project_env",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "screenshot_artifact_id"],
            ["evidence_artifacts.project_id", "evidence_artifacts.id"],
            ondelete="SET NULL",
            name="fk_analysis_project_screenshot",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_analysis_project_id"),
    )
    op.create_index("ix_analysis_project_created", "analysis_snapshots", ["project_id", "created_at"])

    op.create_table(
        "jobs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("job_type", sa.Text(), nullable=False),
        sa.Column("orchestrator_state", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("checkpoint_json", sa.Text(), nullable=False),
        sa.Column("heartbeat_at", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued','running','paused','completed','failed','cancelled','interrupted')",
            name="ck_jobs_status",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_job_project_id"),
    )
    op.create_index("ix_jobs_project_status", "jobs", ["project_id", "status"])

    # audit_events: intentionally NO ForeignKey / NO ON DELETE CASCADE + AUTOINCREMENT seq
    op.execute(
        """
        CREATE TABLE audit_events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            project_id TEXT,
            actor TEXT NOT NULL,
            event_type TEXT NOT NULL,
            target_ref TEXT,
            decision TEXT NOT NULL CHECK (decision IN ('allow','deny','approved','blocked','info','warn')),
            metadata_redacted_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            prev_hash TEXT NOT NULL,
            event_hash TEXT NOT NULL
        )
        """
    )
    op.create_index("ix_audit_project_seq", "audit_events", ["project_id", "seq"])

    op.create_table(
        "trace_spans",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=True),
        sa.Column("trace_id", sa.Text(), nullable=False),
        sa.Column("span_id", sa.Text(), nullable=False),
        sa.Column("parent_span_id", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("agent_id", sa.Text(), nullable=True),
        sa.Column("model_name", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Float(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("attributes_redacted_json", sa.Text(), nullable=False),
        sa.Column("started_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trace_project_trace", "trace_spans", ["project_id", "trace_id"])
    op.create_index("ix_trace_started_at", "trace_spans", ["started_at"])

    # SQLite immutability triggers on audit_events
    op.execute(
        """
        CREATE TRIGGER trg_audit_events_no_update
        BEFORE UPDATE ON audit_events
        BEGIN
            SELECT RAISE(ABORT, 'audit_events is append-only and cannot be updated');
        END
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_events_no_delete
        BEFORE DELETE ON audit_events
        BEGIN
            SELECT RAISE(ABORT, 'audit_events is append-only and cannot be deleted');
        END
        """
    )

    # SQLite triggers enforcing <= 7-day prod authorization TTL on UTC ISO-8601 strings
    op.execute(
        """
        CREATE TRIGGER trg_env_prod_ttl_insert
        BEFORE INSERT ON environments
        WHEN NEW.env_type = 'prod' AND (
            NEW.prod_authorized_at IS NULL OR NEW.prod_expires_at IS NULL OR
            julianday(NEW.prod_authorized_at) IS NULL OR
            julianday(NEW.prod_expires_at) IS NULL OR
            julianday(NEW.prod_expires_at) <= julianday(NEW.prod_authorized_at) OR
            (julianday(NEW.prod_expires_at) - julianday(NEW.prod_authorized_at)) > 7.0001
        )
        BEGIN
            SELECT RAISE(ABORT, 'prod authorization TTL must be > 0 and <= 7 days UTC');
        END
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_env_prod_ttl_update
        BEFORE UPDATE ON environments
        WHEN NEW.env_type = 'prod' AND (
            NEW.prod_authorized_at IS NULL OR NEW.prod_expires_at IS NULL OR
            julianday(NEW.prod_authorized_at) IS NULL OR
            julianday(NEW.prod_expires_at) IS NULL OR
            julianday(NEW.prod_expires_at) <= julianday(NEW.prod_authorized_at) OR
            (julianday(NEW.prod_expires_at) - julianday(NEW.prod_authorized_at)) > 7.0001
        )
        BEGIN
            SELECT RAISE(ABORT, 'prod authorization TTL must be > 0 and <= 7 days UTC');
        END
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_env_prod_ttl_update")
    op.execute("DROP TRIGGER IF EXISTS trg_env_prod_ttl_insert")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_events_no_delete")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_events_no_update")
    op.drop_table("trace_spans")
    op.drop_table("audit_events")
    op.drop_table("jobs")
    op.drop_table("analysis_snapshots")
    op.drop_table("evidence_artifacts")
    op.drop_table("credential_vault_entries")
    op.drop_table("environments")
    op.drop_table("projects")
