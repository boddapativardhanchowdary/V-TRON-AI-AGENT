"""Phases 3-10 tables + llm_budget_reservations >= 0 CHECK constraints.

Revision ID: 0003_phases_3_to_10
Revises: 0002_phase2_exploration
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_phases_3_to_10"
down_revision: str | None = "0002_phase2_exploration"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Harden llm_budget_reservations with non-negative CHECK constraints
    with op.batch_alter_table("llm_budget_reservations", recreate="always") as batch_op:
        batch_op.create_check_constraint(
            "ck_budget_res_reserved_nonneg", "reserved_usd >= 0"
        )
        batch_op.create_check_constraint(
            "ck_budget_res_actual_nonneg", "actual_usd IS NULL OR actual_usd >= 0"
        )

    op.create_table(
        "db_connections",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("engine", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("connection_blob_ciphertext", sa.Text(), nullable=False),
        sa.Column("iv_hex", sa.Text(), nullable=False),
        sa.Column("auth_tag_hex", sa.Text(), nullable=False),
        sa.Column("kdf_salt_hex", sa.Text(), nullable=False),
        sa.Column("aad_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("key_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("read_only_verified", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("allowed_schemas_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("pii_mask_columns_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("is_enabled", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("engine IN ('postgres','mysql','sqlite')", name="ck_dbconn_engine"),
        sa.CheckConstraint("length(iv_hex) = 24", name="ck_dbconn_iv_len"),
        sa.CheckConstraint("length(auth_tag_hex) = 32", name="ck_dbconn_tag_len"),
        sa.CheckConstraint("length(kdf_salt_hex) = 64", name="ck_dbconn_salt_len"),
        sa.CheckConstraint("read_only_verified IN (0, 1)", name="ck_dbconn_ro_verified"),
        sa.CheckConstraint("is_enabled IN (0, 1)", name="ck_dbconn_enabled"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_dbconn_project_env",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_dbconn_project_id"),
        sa.UniqueConstraint("project_id", "label", name="uq_dbconn_project_label"),
    )

    op.create_table(
        "modules",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("knowledge_map_id", sa.Text(), nullable=False),
        sa.Column("module_code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("business_purpose", sa.Text(), nullable=False, server_default=""),
        sa.Column("risk_level", sa.Text(), nullable=False, server_default="medium"),
        sa.Column("page_node_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("inferred_validations_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column(
            "missing_validation_hints_json", sa.Text(), nullable=False, server_default="[]"
        ),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "risk_level IN ('critical','high','medium','low')", name="ck_mod_risk_level"
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_mod_project_kmap",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_mod_project_id"),
        sa.UniqueConstraint(
            "project_id", "knowledge_map_id", "module_code", name="uq_mod_project_kmap_code"
        ),
    )

    op.create_table(
        "workflows",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("knowledge_map_id", sa.Text(), nullable=False),
        sa.Column("module_id", sa.Text(), nullable=True),
        sa.Column("workflow_code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("ordered_page_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("preconditions_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("business_criticality", sa.Text(), nullable=False, server_default="medium"),
        sa.Column("integration_points_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "business_criticality IN ('critical','high','medium','low')",
            name="ck_wf_criticality",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_wf_project_kmap",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "module_id"],
            ["modules.project_id", "modules.id"],
            name="fk_wf_project_mod",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_wf_project_id"),
        sa.UniqueConstraint(
            "project_id", "knowledge_map_id", "workflow_code", name="uq_wf_project_kmap_code"
        ),
    )

    op.create_table(
        "diff_findings",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("base_map_id", sa.Text(), nullable=False),
        sa.Column("target_map_id", sa.Text(), nullable=False),
        sa.Column("change_type", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("module_id", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("details_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("impacted_test_case_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("detected_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "change_type IN ('page_added','page_removed','element_added','element_removed',"
            "'form_changed','workflow_changed','api_changed','ui_layout_shift')",
            name="ck_diff_change_type",
        ),
        sa.CheckConstraint("severity IN ('high','medium','low')", name="ck_diff_severity"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "base_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_diff_project_base",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "target_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_diff_project_target",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "module_id"],
            ["modules.project_id", "modules.id"],
            name="fk_diff_project_mod",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_diff_project_id"),
    )

    op.create_table(
        "test_plans",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("knowledge_map_id", sa.Text(), nullable=False),
        sa.Column("plan_code", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("strategy_summary", sa.Text(), nullable=False),
        sa.Column("capabilities_json", sa.Text(), nullable=False),
        sa.Column("browser_matrix_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("module_priorities_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("risk_areas_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("assumptions_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("status IN ('draft','active','superseded')", name="ck_plan_status"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_plan_project_env",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            ondelete="CASCADE",
            name="fk_plan_project_kmap",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_plan_project_id"),
        sa.UniqueConstraint("project_id", "plan_code", name="uq_plan_project_code"),
    )

    op.create_table(
        "test_cases",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("module_id", sa.Text(), nullable=False),
        sa.Column("test_plan_id", sa.Text(), nullable=True),
        sa.Column("workflow_id", sa.Text(), nullable=True),
        sa.Column("tc_code", sa.Text(), nullable=False),
        sa.Column("scenario_title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("preconditions", sa.Text(), nullable=False, server_default=""),
        sa.Column("steps_json", sa.Text(), nullable=False),
        sa.Column("test_data_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("expected_result", sa.Text(), nullable=False),
        sa.Column("actual_result", sa.Text(), nullable=True),
        sa.Column("execution_status", sa.Text(), nullable=False, server_default="NOT EXECUTED"),
        sa.Column("evidence_summary_json", sa.Text(), nullable=True),
        sa.Column("capability_tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("priority", sa.Text(), nullable=False, server_default="P2"),
        sa.Column("approval_state", sa.Text(), nullable=False, server_default="pending_review"),
        sa.Column("dedup_hash", sa.Text(), nullable=False),
        sa.Column("duplicate_candidate", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_regression_core", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source", sa.Text(), nullable=False, server_default="ai_generated"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "execution_status IN ('PASS','FAIL','BLOCKED','NOT EXECUTED')",
            name="ck_tc_exec_status",
        ),
        sa.CheckConstraint("priority IN ('P1','P2','P3','P4')", name="ck_tc_priority"),
        sa.CheckConstraint(
            "approval_state IN ('pending_review','approved','rejected','needs_revision')",
            name="ck_tc_approval_state",
        ),
        sa.CheckConstraint(
            "source IN ('ai_generated','human_created','ai_edited_by_human')",
            name="ck_tc_source",
        ),
        sa.CheckConstraint("duplicate_candidate IN (0, 1)", name="ck_tc_dup_candidate"),
        sa.CheckConstraint("is_regression_core IN (0, 1)", name="ck_tc_reg_core"),
        sa.CheckConstraint("version >= 1", name="ck_tc_version_pos"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "module_id"],
            ["modules.project_id", "modules.id"],
            ondelete="CASCADE",
            name="fk_tc_project_mod",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "test_plan_id"],
            ["test_plans.project_id", "test_plans.id"],
            name="fk_tc_project_plan",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "workflow_id"],
            ["workflows.project_id", "workflows.id"],
            name="fk_tc_project_wf",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_tc_project_id"),
        sa.UniqueConstraint("project_id", "tc_code", name="uq_tc_project_code"),
    )
    op.create_index(
        "ix_tc_project_mod_approval",
        "test_cases",
        ["project_id", "module_id", "approval_state"],
    )
    op.create_index(
        "ix_tc_project_exec_status", "test_cases", ["project_id", "execution_status"]
    )
    op.create_index("ix_tc_project_dedup", "test_cases", ["project_id", "dedup_hash"])

    op.create_table(
        "test_approvals",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("test_case_id", sa.Text(), nullable=False),
        sa.Column("test_case_version", sa.Integer(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("reviewer", sa.Text(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("edited_diff_json", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "decision IN ('approved','rejected','needs_revision')",
            name="ck_ta_decision",
        ),
        sa.CheckConstraint("test_case_version >= 1", name="ck_ta_tc_ver_pos"),
        sa.CheckConstraint(
            "reviewer NOT LIKE 'agent:%' AND reviewer != 'system' AND length(trim(reviewer)) > 0",
            name="ck_ta_human_reviewer",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "test_case_id"],
            ["test_cases.project_id", "test_cases.id"],
            ondelete="CASCADE",
            name="fk_ta_project_tc",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_ta_project_id"),
    )
    op.create_index(
        "ix_ta_project_tc_ver",
        "test_approvals",
        ["project_id", "test_case_id", "test_case_version"],
    )

    op.create_table(
        "regression_suites",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("suite_type", sa.Text(), nullable=False),
        sa.Column("base_knowledge_map_id", sa.Text(), nullable=True),
        sa.Column("target_knowledge_map_id", sa.Text(), nullable=True),
        sa.Column("last_run_id", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "suite_type IN ('core_smoke','change_impact','bug_retest','custom')",
            name="ck_regsuite_type",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "base_knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            name="fk_regsuite_project_base",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "target_knowledge_map_id"],
            ["knowledge_maps.project_id", "knowledge_maps.id"],
            name="fk_regsuite_project_target",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "last_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_regsuite_project_lastrun",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_regsuite_project_id"),
    )

    op.create_table(
        "execution_runs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("test_plan_id", sa.Text(), nullable=True),
        sa.Column("regression_suite_id", sa.Text(), nullable=True),
        sa.Column("job_id", sa.Text(), nullable=True),
        sa.Column("run_code", sa.Text(), nullable=False),
        sa.Column("run_type", sa.Text(), nullable=False),
        sa.Column(
            "browser_matrix_json", sa.Text(), nullable=False, server_default='["chromium"]'
        ),
        sa.Column(
            "suite_config_json",
            sa.Text(),
            nullable=False,
            server_default='{"persist_session_state":"none","repro_replay_count":2}',
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("total_cases", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("passed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("blocked_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("not_executed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("llm_tokens_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("llm_cost_usd", sa.Float(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.Text(), nullable=True),
        sa.Column("summary_text", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "run_type IN ('full','selected','regression','bug_repro','bug_retest')",
            name="ck_run_type",
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','paused','paused_approval','completed',"
            "'budget_exhausted','failed','cancelled','interrupted')",
            name="ck_run_status",
        ),
        sa.CheckConstraint(
            "total_cases >= 0 AND passed_count >= 0 AND failed_count >= 0 "
            "AND blocked_count >= 0 AND not_executed_count >= 0",
            name="ck_run_counts_nonneg",
        ),
        sa.CheckConstraint(
            "llm_tokens_used >= 0 AND llm_cost_usd >= 0", name="ck_run_llm_nonneg"
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "environment_id"],
            ["environments.project_id", "environments.id"],
            ondelete="CASCADE",
            name="fk_run_project_env",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "test_plan_id"],
            ["test_plans.project_id", "test_plans.id"],
            name="fk_run_project_plan",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "regression_suite_id"],
            ["regression_suites.project_id", "regression_suites.id"],
            name="fk_run_project_regsuite",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "job_id"],
            ["jobs.project_id", "jobs.id"],
            name="fk_run_project_job",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_run_project_id"),
        sa.UniqueConstraint("project_id", "run_code", name="uq_run_project_code"),
    )
    op.create_index("ix_run_project_started", "execution_runs", ["project_id", "started_at"])

    op.create_table(
        "test_execution_steps",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("execution_run_id", sa.Text(), nullable=False),
        sa.Column("test_case_id", sa.Text(), nullable=False),
        sa.Column("browser_name", sa.Text(), nullable=False),
        sa.Column("browser_version", sa.Text(), nullable=False, server_default=""),
        sa.Column("viewport", sa.Text(), nullable=False, server_default="1280x720"),
        sa.Column("step_no", sa.Integer(), nullable=False),
        sa.Column("loop_phase", sa.Text(), nullable=False),
        sa.Column("action_name", sa.Text(), nullable=False),
        sa.Column("target_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("assertion_executed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("assertion_result_json", sa.Text(), nullable=True),
        sa.Column("failure_class", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("screenshot_artifact_id", sa.Text(), nullable=True),
        sa.Column("log_excerpt_redacted", sa.Text(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("flaky_hint", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "browser_name IN ('chromium','firefox','webkit')", name="ck_step_browser"
        ),
        sa.CheckConstraint(
            "status IN ('pass','fail','blocked','skipped','retried')",
            name="ck_step_status",
        ),
        sa.CheckConstraint("assertion_executed IN (0, 1)", name="ck_step_assertion_exec"),
        sa.CheckConstraint("flaky_hint IN (0, 1)", name="ck_step_flaky_hint"),
        sa.CheckConstraint("duration_ms >= 0 AND retry_count >= 0", name="ck_step_nonneg"),
        sa.CheckConstraint(
            "failure_class IS NULL OR failure_class IN ('actual_defect','expected_behavior',"
            "'environment_failure','network_failure','auth_failure','inconclusive')",
            name="ck_step_failure_class",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "execution_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            ondelete="CASCADE",
            name="fk_step_project_run",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "test_case_id"],
            ["test_cases.project_id", "test_cases.id"],
            ondelete="CASCADE",
            name="fk_step_project_tc",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "screenshot_artifact_id"],
            ["evidence_artifacts.project_id", "evidence_artifacts.id"],
            name="fk_step_project_shot",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_step_project_id"),
    )
    op.create_index(
        "ix_step_project_run_tc_no",
        "test_execution_steps",
        ["project_id", "execution_run_id", "test_case_id", "step_no"],
    )

    op.create_table(
        "approval_requests",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("execution_run_id", sa.Text(), nullable=True),
        sa.Column("job_id", sa.Text(), nullable=True),
        sa.Column("request_type", sa.Text(), nullable=False),
        sa.Column("requested_by_agent", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("action_payload_redacted_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("risk_reason", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("single_use_token_hash", sa.Text(), nullable=True),
        sa.Column("decided_by", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "request_type IN ('credentials_needed','destructive_action',"
            "'prod_action','mutating_api')",
            name="ck_appreq_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending','approved','denied','consumed','revoked','expired')",
            name="ck_appreq_status",
        ),
        sa.CheckConstraint(
            "decided_by IS NULL OR (decided_by NOT LIKE 'agent:%' AND decided_by != 'system' "
            "AND length(trim(decided_by)) > 0)",
            name="ck_appreq_human_decider",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "execution_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            ondelete="CASCADE",
            name="fk_appreq_project_run",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "job_id"],
            ["jobs.project_id", "jobs.id"],
            name="fk_appreq_project_job",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_appreq_project_id"),
    )
    op.create_index("ix_appreq_project_status", "approval_requests", ["project_id", "status"])

    op.create_table(
        "bug_reports",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("module_id", sa.Text(), nullable=False),
        sa.Column("bug_code", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("preconditions", sa.Text(), nullable=False, server_default=""),
        sa.Column("steps_to_reproduce_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("expected_result", sa.Text(), nullable=False),
        sa.Column("actual_result", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("priority", sa.Text(), nullable=False),
        sa.Column("environment_snapshot_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("browser_info_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("screenshot_artifact_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("execution_log_artifact_id", sa.Text(), nullable=True),
        sa.Column("execution_logs_excerpt", sa.Text(), nullable=False, server_default=""),
        sa.Column("reproducibility_status", sa.Text(), nullable=False),
        sa.Column("bug_status", sa.Text(), nullable=False, server_default="suspected"),
        sa.Column("failure_class", sa.Text(), nullable=False),
        sa.Column("source_run_id", sa.Text(), nullable=False),
        sa.Column("repro_run_id", sa.Text(), nullable=True),
        sa.Column("retest_run_id", sa.Text(), nullable=True),
        sa.Column("linked_test_case_id", sa.Text(), nullable=True),
        sa.Column("dedup_fingerprint", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "severity IN ('Critical','High','Medium','Low')", name="ck_bug_severity"
        ),
        sa.CheckConstraint("priority IN ('P1','P2','P3','P4')", name="ck_bug_priority"),
        sa.CheckConstraint(
            "reproducibility_status IN ('reproduced_consistent','reproduced_intermittent',"
            "'not_reproduced','pending_repro')",
            name="ck_bug_repro_status",
        ),
        sa.CheckConstraint(
            "bug_status IN ('suspected','confirmed','triaged','in_progress',"
            "'fixed_pending_retest','verified_fixed','reopened','wont_fix',"
            "'duplicate','rejected_not_a_bug')",
            name="ck_bug_status",
        ),
        sa.CheckConstraint(
            "failure_class IN ('actual_defect','inconclusive')", name="ck_bug_failure_class"
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "module_id"],
            ["modules.project_id", "modules.id"],
            name="fk_bug_project_mod",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "execution_log_artifact_id"],
            ["evidence_artifacts.project_id", "evidence_artifacts.id"],
            name="fk_bug_project_logart",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "source_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_bug_project_sourcerun",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "repro_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_bug_project_reprorun",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "retest_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_bug_project_retestrun",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "linked_test_case_id"],
            ["test_cases.project_id", "test_cases.id"],
            name="fk_bug_project_tc",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_bug_project_id"),
        sa.UniqueConstraint("project_id", "bug_code", name="uq_bug_project_code"),
    )
    op.create_index(
        "ix_bug_project_status_sev", "bug_reports", ["project_id", "bug_status", "severity"]
    )
    op.create_index("ix_bug_project_dedup", "bug_reports", ["project_id", "dedup_fingerprint"])

    op.create_table(
        "bug_status_history",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("bug_id", sa.Text(), nullable=False),
        sa.Column("from_status", sa.Text(), nullable=False),
        sa.Column("to_status", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("linked_run_id", sa.Text(), nullable=True),
        sa.Column("changed_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "bug_id"],
            ["bug_reports.project_id", "bug_reports.id"],
            ondelete="CASCADE",
            name="fk_bughist_project_bug",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "linked_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_bughist_project_run",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_bughist_project_id"),
    )

    op.create_table(
        "regression_suite_cases",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("regression_suite_id", sa.Text(), nullable=False),
        sa.Column("test_case_id", sa.Text(), nullable=False),
        sa.Column("inclusion_reason", sa.Text(), nullable=False),
        sa.Column("added_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "inclusion_reason IN ('core','diff_impact','bug_retest','manual')",
            name="ck_regcase_reason",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "regression_suite_id"],
            ["regression_suites.project_id", "regression_suites.id"],
            ondelete="CASCADE",
            name="fk_regcase_project_suite",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "test_case_id"],
            ["test_cases.project_id", "test_cases.id"],
            ondelete="CASCADE",
            name="fk_regcase_project_tc",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_regcase_project_id"),
        sa.UniqueConstraint("regression_suite_id", "test_case_id", name="uq_regcase_suite_tc"),
    )

    op.create_table(
        "traceability_links",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("relation", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=False),
        sa.Column("target_id", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "source_type IN ('requirement','module','workflow','page','diff_finding',"
            "'test_plan','test_case','execution_run','evidence','bug','regression_suite')",
            name="ck_tracelink_src_type",
        ),
        sa.CheckConstraint(
            "target_type IN ('requirement','module','workflow','page','diff_finding',"
            "'test_plan','test_case','execution_run','evidence','bug','regression_suite')",
            name="ck_tracelink_tgt_type",
        ),
        sa.CheckConstraint(
            "relation IN ('covers','validates','triggers','proves',"
            "'regresses','retests','supersedes')",
            name="ck_tracelink_relation",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_trace_link_project_id"),
    )
    op.create_index(
        "ix_tracelink_project_src",
        "traceability_links",
        ["project_id", "source_type", "source_id"],
    )
    op.create_index(
        "ix_tracelink_project_tgt",
        "traceability_links",
        ["project_id", "target_type", "target_id"],
    )

    op.create_table(
        "report_artifacts",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("execution_run_id", sa.Text(), nullable=True),
        sa.Column("report_code", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("report_bundle_json", sa.Text(), nullable=False),
        sa.Column("pdf_storage_path", sa.Text(), nullable=True),
        sa.Column("xlsx_storage_path", sa.Text(), nullable=True),
        sa.Column("pdf_sha256", sa.Text(), nullable=True),
        sa.Column("xlsx_sha256", sa.Text(), nullable=True),
        sa.Column("generated_by", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["project_id", "execution_run_id"],
            ["execution_runs.project_id", "execution_runs.id"],
            name="fk_report_project_run",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_report_project_id"),
        sa.UniqueConstraint("project_id", "report_code", name="uq_report_project_code"),
    )

    op.create_table(
        "vcs_webhook_configs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("webhook_secret_blob_ciphertext", sa.Text(), nullable=False),
        sa.Column("iv_hex", sa.Text(), nullable=False),
        sa.Column("auth_tag_hex", sa.Text(), nullable=False),
        sa.Column("kdf_salt_hex", sa.Text(), nullable=False),
        sa.Column("aad_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("key_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("event_filters_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("is_enabled", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "provider IN ('github','gitlab','azure_devops','generic')",
            name="ck_webhook_provider",
        ),
        sa.CheckConstraint("direction IN ('inbound','outbound')", name="ck_webhook_direction"),
        sa.CheckConstraint("length(iv_hex) = 24", name="ck_webhook_iv_len"),
        sa.CheckConstraint("length(auth_tag_hex) = 32", name="ck_webhook_tag_len"),
        sa.CheckConstraint("length(kdf_salt_hex) = 64", name="ck_webhook_salt_len"),
        sa.CheckConstraint("is_enabled IN (0, 1)", name="ck_webhook_enabled"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id", name="uq_webhook_project_id"),
    )


def downgrade() -> None:
    op.drop_table("vcs_webhook_configs")
    op.drop_table("report_artifacts")
    op.drop_table("traceability_links")
    op.drop_table("regression_suite_cases")
    op.drop_table("bug_status_history")
    op.drop_table("bug_reports")
    op.drop_table("approval_requests")
    op.drop_table("test_execution_steps")
    op.drop_table("execution_runs")
    op.drop_table("regression_suites")
    op.drop_table("test_approvals")
    op.drop_table("test_cases")
    op.drop_table("test_plans")
    op.drop_table("diff_findings")
    op.drop_table("workflows")
    op.drop_table("modules")
    op.drop_table("db_connections")
    with op.batch_alter_table("llm_budget_reservations", recreate="always") as batch_op:
        batch_op.drop_constraint("ck_budget_res_actual_nonneg", type_="check")
        batch_op.drop_constraint("ck_budget_res_reserved_nonneg", type_="check")
