"""Phase 2 exploration, Knowledge Map, and atomic LLM budget reservation tables.

Revision ID: 0002_phase2_exploration
Revises: 0001_phase1_initial
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_phase2_exploration"
down_revision: str | None = "0001_phase1_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "knowledge_maps",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("parent_map_id", sa.Text(), nullable=True),
        sa.Column("crawl_session_id", sa.Text(), nullable=True),
        sa.Column("app_summary_json", sa.Text(), nullable=False),
        sa.Column("stats_json", sa.Text(), nullable=False),
        sa.Column("is_latest", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("version >= 1", name="ck_kmap_version_pos"),
        sa.CheckConstraint("is_latest IN (0, 1)", name="ck_kmap_is_latest"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_kmap_project_env",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "parent_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            name="fk_kmap_project_parent",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_kmap_project_id"),
        sa.UniqueConstraint("project_id", "environment_id", "version", name="uq_kmap_env_version"),
    )
    op.create_index(
        "ix_kmap_project_env_latest",
        "knowledge_maps",
        ["project_id", "environment_id", "is_latest"],
    )

    op.create_table(
        "crawl_sessions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("knowledge_map_id", sa.Text(), nullable=True),
        sa.Column("job_id", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("entry_url", sa.Text(), nullable=False),
        sa.Column("pages_visited", sa.Integer(), nullable=False),
        sa.Column("max_pages", sa.Integer(), nullable=False),
        sa.Column("max_depth", sa.Integer(), nullable=False),
        sa.Column("auth_mode", sa.Text(), nullable=False),
        sa.Column("analysis_summary_json", sa.Text(), nullable=True),
        sa.Column("started_at", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.Text(), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending','running','paused','paused_auth','completed',"
            "'budget_exhausted','failed','cancelled')",
            name="ck_crawl_status",
        ),
        sa.CheckConstraint(
            "auth_mode IN ('anonymous','credential_ref','manual_paused')",
            name="ck_crawl_auth_mode",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_crawl_project_env",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            name="fk_crawl_project_kmap",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "job_id"],
            ["jobs.project_id", "jobs.id"],
            name="fk_crawl_project_job",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_crawl_project_id"),
    )
    op.create_index("ix_crawl_project_started", "crawl_sessions", ["project_id", "started_at"])

    op.create_table(
        "page_nodes",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("knowledge_map_id", sa.Text(), nullable=False),
        sa.Column("url_raw", sa.Text(), nullable=False),
        sa.Column("url_template", sa.Text(), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("page_type", sa.Text(), nullable=False),
        sa.Column("requires_auth", sa.Integer(), nullable=False),
        sa.Column("dom_signature_hash", sa.Text(), nullable=False),
        sa.Column("content_fingerprint", sa.Text(), nullable=False),
        sa.Column("a11y_summary_json", sa.Text(), nullable=False),
        sa.Column("trust_level", sa.Text(), nullable=False),
        sa.Column("injection_suspect", sa.Integer(), nullable=False),
        sa.Column("screenshot_artifact_id", sa.Text(), nullable=True),
        sa.Column("console_error_count", sa.Integer(), nullable=False),
        sa.Column("failed_network_count", sa.Integer(), nullable=False),
        sa.Column("depth", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "page_type IN ('home','login','register','list','detail','form',"
            "'dashboard','settings','error','other')",
            name="ck_page_type",
        ),
        sa.CheckConstraint("trust_level = 'untrusted_derived'", name="ck_page_trust_level"),
        sa.CheckConstraint("injection_suspect IN (0, 1)", name="ck_page_injection"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_page_project_kmap",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "screenshot_artifact_id"],
            ["evidence_artifacts.project_id", "evidence_artifacts.id"],
            name="fk_page_project_screenshot",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_page_project_id"),
    )
    op.create_index(
        "ix_page_project_kmap_tpl",
        "page_nodes",
        ["project_id", "knowledge_map_id", "url_template"],
    )

    op.create_table(
        "interactive_elements",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("page_node_id", sa.Text(), nullable=False),
        sa.Column("element_ref", sa.Text(), nullable=False),
        sa.Column("tag", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("accessible_name", sa.Text(), nullable=False),
        sa.Column("element_kind", sa.Text(), nullable=False),
        sa.Column("locator_candidates_json", sa.Text(), nullable=False),
        sa.Column("form_group_id", sa.Text(), nullable=True),
        sa.Column("input_type", sa.Text(), nullable=True),
        sa.Column("is_required", sa.Integer(), nullable=False),
        sa.Column("validation_attrs_json", sa.Text(), nullable=False),
        sa.Column("safety_flag", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "element_kind IN ('link','button','input','textarea','select','checkbox',"
            "'radio','table','list','nav_menu','form')",
            name="ck_elem_kind",
        ),
        sa.CheckConstraint(
            "safety_flag IN ('safe','submit','auth','destructive_suspect','payment_suspect')",
            name="ck_elem_safety_flag",
        ),
        sa.CheckConstraint("length(accessible_name) <= 256", name="ck_elem_name_len"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "page_node_id"],
            ["page_nodes.project_id", "page_nodes.id"],
            ondelete="CASCADE",
            name="fk_elem_project_page",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_elem_project_id"),
    )
    op.create_index("ix_elem_project_page", "interactive_elements", ["project_id", "page_node_id"])

    op.create_table(
        "workflow_edges",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("knowledge_map_id", sa.Text(), nullable=False),
        sa.Column("from_page_id", sa.Text(), nullable=False),
        sa.Column("to_page_id", sa.Text(), nullable=False),
        sa.Column("trigger_element_id", sa.Text(), nullable=True),
        sa.Column("action_type", sa.Text(), nullable=False),
        sa.Column("label_summary", sa.Text(), nullable=False),
        sa.Column("observed_status", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "action_type IN ('link_nav','form_submit','redirect','menu_click','api_transition')",
            name="ck_edge_action_type",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_edge_project_kmap",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "from_page_id"],
            ["page_nodes.project_id", "page_nodes.id"],
            ondelete="CASCADE",
            name="fk_edge_project_from",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "to_page_id"],
            ["page_nodes.project_id", "page_nodes.id"],
            ondelete="CASCADE",
            name="fk_edge_project_to",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "trigger_element_id"],
            ["interactive_elements.project_id", "interactive_elements.id"],
            name="fk_edge_project_trigger",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_edge_project_id"),
    )
    op.create_index("ix_edge_project_kmap", "workflow_edges", ["project_id", "knowledge_map_id"])

    op.create_table(
        "api_endpoints",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("knowledge_map_id", sa.Text(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("path_template", sa.Text(), nullable=False),
        sa.Column("sample_status", sa.Integer(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=True),
        sa.Column("requires_auth", sa.Integer(), nullable=False),
        sa.Column("request_keys_json", sa.Text(), nullable=False),
        sa.Column("response_keys_json", sa.Text(), nullable=False),
        sa.Column("observed_from_page_id", sa.Text(), nullable=True),
        sa.Column("safety_class", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "method IN ('GET','POST','PUT','PATCH','DELETE','OPTIONS','HEAD')",
            name="ck_api_method",
        ),
        sa.CheckConstraint(
            "safety_class IN ('read-only','reversible-write','irreversible/external')",
            name="ck_api_safety_class",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_api_project_kmap",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "observed_from_page_id"],
            ["page_nodes.project_id", "page_nodes.id"],
            name="fk_api_project_page",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_api_project_id"),
    )
    op.create_index("ix_api_project_kmap", "api_endpoints", ["project_id", "knowledge_map_id"])

    op.create_table(
        "llm_budget_reservations",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=True),
        sa.Column("run_id", sa.Text(), nullable=True),
        sa.Column("model_id", sa.Text(), nullable=False),
        sa.Column("day_utc", sa.Text(), nullable=False),
        sa.Column("reserved_usd", sa.Float(), nullable=False),
        sa.Column("actual_usd", sa.Float(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "status IN ('reserved','reconciled','released')",
            name="ck_budget_res_status",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_budget_res_day_status", "llm_budget_reservations", ["day_utc", "status"])
    op.create_index("ix_budget_res_run_status", "llm_budget_reservations", ["run_id", "status"])


def downgrade() -> None:
    op.drop_table("llm_budget_reservations")
    op.drop_table("api_endpoints")
    op.drop_table("workflow_edges")
    op.drop_table("interactive_elements")
    op.drop_table("page_nodes")
    op.drop_table("crawl_sessions")
    op.drop_table("knowledge_maps")
