"""Phase 9: Builds 17-section ReportBundle from SQL w/ metrics_source_verified & verdict."""

from __future__ import annotations

import json
from typing import Any, Literal

from sqlalchemy.orm import Session

from vtron.clock import Clock
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import BugSeverity, BugStatus, FailureClass
from vtron.schemas.wave2 import QualityAssessment


def compute_deterministic_verdict(
    *,
    total_cases: int,
    passed_cases: int,
    failed_cases: int,
    blocked_cases: int,
    open_critical_confirmed_bugs: int,
    open_high_confirmed_bugs: int,
    open_medium_bugs: int,
) -> QualityAssessment:
    """Compute score_0_100 and readiness_verdict deterministically in Python code.

    Hard invariant: ANY open Critical `confirmed` bug forces readiness_verdict = 'blocked'!
    """
    score = 100
    if total_cases > 0:
        executed = passed_cases + failed_cases + blocked_cases
        if executed > 0:
            pass_ratio = passed_cases / executed
            score = int(round(pass_ratio * 100))
        else:
            score = 50
    score -= open_critical_confirmed_bugs * 35
    score -= open_high_confirmed_bugs * 15
    score -= open_medium_bugs * 5
    score = max(0, min(100, score))

    verdict: Literal["ready", "ready_with_risks", "blocked"]
    if open_critical_confirmed_bugs > 0:
        verdict = "blocked"
        rationale = (
            f"Release BLOCKED: {open_critical_confirmed_bugs} open Critical confirmed defect(s) "
            "must be fixed and verified before shipping."
        )
    elif failed_cases > 0 or open_high_confirmed_bugs > 0 or score < 80:
        verdict = "ready_with_risks"
        rationale = (
            f"Score {score}/100 with {failed_cases} failed case(s) and "
            f"{open_high_confirmed_bugs} open High confirmed bug(s). Review risks before release."
        )
    else:
        verdict = "ready"
        rationale = (
            f"Score {score}/100 with zero open Critical/High confirmed defects and "
            f"{passed_cases}/{total_cases} passing case(s)."
        )
    return QualityAssessment(readiness_verdict=verdict, score_0_100=score, rationale=rationale)


def build_17_section_report_bundle(
    session: Session,
    *,
    project_id: str,
    execution_run_id: str | None,
    report_code: str,
    title: str | None,
    clock: Clock,
    audit: AuditLogger,
) -> tuple[dict[str, Any], QualityAssessment, bool]:
    """Assemble all 17 sections strictly from SQL and verify count reconciliation."""
    proj = repos.get_project(session, project_id)
    if proj is None:
        raise VtronError(
            ErrorCode.SCHEMA_VALIDATION_FAILED,
            "Project not found for report generation.",
            http_status=404,
            retryable=False,
        )
    env = repos.get_default_environment(session, project_id)
    kmaps = repos.list_knowledge_maps(session, project_id)
    latest_kmap = kmaps[0] if kmaps else None
    mods = repos.list_modules(session, project_id)
    wfs = repos.list_workflows(session, project_id)
    plans = repos.list_test_plans(session, project_id)
    active_plan = plans[0] if plans else None
    cases = repos.list_test_cases(session, project_id)
    runs = repos.list_execution_runs(session, project_id)
    target_run = (
        repos.get_execution_run(session, project_id, execution_run_id)
        if execution_run_id
        else (runs[0] if runs else None)
    )
    steps = (
        repos.list_execution_steps(session, project_id, target_run.id)
        if target_run is not None
        else []
    )
    bugs = repos.list_bugs(session, project_id)
    diffs = repos.list_diff_findings(session, project_id)
    suites = repos.list_regression_suites(session, project_id)
    artifacts = repos.list_project_artifacts(session, project_id)
    trace_links = repos.list_traceability_links(session, project_id, limit=500)
    db_conns = repos.list_db_connections(session, project_id)
    apis = (
        repos.list_api_endpoints(session, project_id, latest_kmap.id, limit=200)[0]
        if latest_kmap is not None
        else []
    )
    mod_names = {m.id: m.name for m in mods}
    audit_verify = audit.verify_chain()
    llm_spend = repos.project_llm_spend_usd(session, project_id)

    # Recompute authoritative SQL counts independently
    sql_total = len(cases)
    sql_pass = sum(1 for c in cases if c.execution_status == "PASS")
    sql_fail = sum(1 for c in cases if c.execution_status == "FAIL")
    sql_blocked = sum(1 for c in cases if c.execution_status == "BLOCKED")
    sql_not_exec = sum(1 for c in cases if c.execution_status == "NOT EXECUTED")

    open_statuses = {
        BugStatus.CONFIRMED.value,
        BugStatus.TRIAGED.value,
        BugStatus.IN_PROGRESS.value,
        BugStatus.REOPENED.value,
    }
    open_crit_confirmed = sum(
        1
        for b in bugs
        if b.severity == BugSeverity.CRITICAL.value
        and b.bug_status in open_statuses
    )
    open_high_confirmed = sum(
        1
        for b in bugs
        if b.severity == BugSeverity.HIGH.value
        and b.bug_status in open_statuses
    )
    open_med = sum(
        1
        for b in bugs
        if b.severity == BugSeverity.MEDIUM.value
        and b.bug_status in open_statuses | {BugStatus.SUSPECTED.value}
    )

    failure_breakdown: dict[str, int] = {fc.value: 0 for fc in FailureClass}
    for st in steps:
        if st.failure_class and st.failure_class in failure_breakdown:
            failure_breakdown[st.failure_class] += 1

    sev_dist: dict[str, dict[str, int]] = {
        sev.value: {"confirmed": 0, "suspected": 0, "other": 0} for sev in BugSeverity
    }
    for b in bugs:
        bucket = sev_dist.setdefault(b.severity, {"confirmed": 0, "suspected": 0, "other": 0})
        if b.bug_status == BugStatus.CONFIRMED.value:
            bucket["confirmed"] += 1
        elif b.bug_status == BugStatus.SUSPECTED.value:
            bucket["suspected"] += 1
        else:
            bucket["other"] += 1

    # Reconcile counts strictly
    reconciled_total = sql_pass + sql_fail + sql_blocked + sql_not_exec
    metrics_source_verified = reconciled_total == sql_total

    qa_assessment = compute_deterministic_verdict(
        total_cases=sql_total,
        passed_cases=sql_pass,
        failed_cases=sql_fail,
        blocked_cases=sql_blocked,
        open_critical_confirmed_bugs=open_crit_confirmed,
        open_high_confirmed_bugs=open_high_confirmed,
        open_medium_bugs=open_med,
    )

    covered_mod_ids = {c.module_id for c in cases}
    mod_coverage_pct = (
        round((len(covered_mod_ids) / len(mods)) * 100.0, 1) if mods else 0.0
    )
    covered_wf_ids = {c.workflow_id for c in cases if c.workflow_id}
    wf_coverage_pct = (
        round((len(covered_wf_ids) / len(wfs)) * 100.0, 1) if wfs else 0.0
    )

    # All 12 Test Case fields per docs/functional-modules.md §2 Table #15
    test_cases_table = [
        {
            "tc_code": c.tc_code,
            "project_name": proj.name,
            "module_name": mod_names.get(c.module_id, "Unknown"),
            "scenario_title": c.scenario_title,
            "description": c.description,
            "preconditions": c.preconditions,
            "steps": json.loads(c.steps_json),
            "test_data": json.loads(c.test_data_json),
            "expected_result": c.expected_result,
            "actual_result": c.actual_result or "",
            "execution_status": c.execution_status,
            "evidence": json.loads(c.evidence_summary_json or "[]"),
            "priority": c.priority,
            "capability_tags": json.loads(c.capability_tags_json),
            "approval_state": c.approval_state,
        }
        for c in cases
    ]

    # All 17 Bug Report fields per docs/functional-modules.md §2 Table #21
    bugs_table = [
        {
            "bug_code": b.bug_code,
            "project_name": proj.name,
            "module_name": mod_names.get(b.module_id, "Unknown"),
            "title": b.title,
            "description": b.description,
            "preconditions": b.preconditions,
            "steps_to_reproduce": json.loads(b.steps_to_reproduce_json),
            "expected_result": b.expected_result,
            "actual_result": b.actual_result,
            "severity": b.severity,
            "priority": b.priority,
            "environment_snapshot": json.loads(b.environment_snapshot_json),
            "browser_info": json.loads(b.browser_info_json),
            "screenshot_artifact_ids": json.loads(b.screenshot_artifact_ids_json),
            "execution_logs_excerpt": b.execution_logs_excerpt,
            "reproducibility_status": b.reproducibility_status,
            "bug_status": b.bug_status,
            "failure_class": b.failure_class,
        }
        for b in bugs
    ]

    steps_table = [
        {
            "execution_run_id": st.execution_run_id,
            "test_case_id": st.test_case_id,
            "browser_name": st.browser_name,
            "step_no": st.step_no,
            "action_name": st.action_name,
            "status": st.status,
            "assertion_executed": bool(st.assertion_executed),
            "failure_class": st.failure_class or "",
            "error_message": st.error_message or "",
            "duration_ms": st.duration_ms,
            "flaky_hint": bool(st.flaky_hint),
        }
        for st in steps
    ]

    recommendations: list[str] = []
    if open_crit_confirmed > 0:
        recommendations.append(
            f"P1: Resolve and retest {open_crit_confirmed} open Critical confirmed defect(s)."
        )
    if open_high_confirmed > 0:
        recommendations.append(
            f"P1: Triage and resolve {open_high_confirmed} open High confirmed defect(s)."
        )
    if sql_not_exec > 0:
        recommendations.append(
            f"P2: Review/approve and execute {sql_not_exec} unexecuted test case(s)."
        )
    if not db_conns:
        recommendations.append(
            "P3: Register an opt-in read-only test DB connection if DB assertions are required."
        )
    if not recommendations:
        recommendations.append("P3: Maintain regression suite execution on future builds.")

    generated_at = clock.now_iso()
    report_title = title or f"{proj.name} — QA Execution & Readiness Report ({report_code})"

    bundle: dict[str, Any] = {
        "metrics_source_verified": metrics_source_verified,
        "sections_completed": 17,
        "s01_cover_metadata": {
            "report_code": report_code,
            "title": report_title,
            "project_name": proj.name,
            "project_id": proj.id,
            "environment_type": env.env_type if env else "unknown",
            "is_prod": bool(env and env.env_type == "prod"),
            "run_code": target_run.run_code if target_run else None,
            "generated_at": generated_at,
            "vtron_version": "0.1.0",
        },
        "s02_executive_summary": {
            "readiness_verdict": qa_assessment.readiness_verdict,
            "score_0_100": qa_assessment.score_0_100,
            "summary": qa_assessment.rationale,
            "total_cases": sql_total,
            "passed_cases": sql_pass,
            "failed_cases": sql_fail,
            "total_bugs": len(bugs),
        },
        "s03_scope_and_policy": {
            "base_url": env.base_url if env else "",
            "env_type": env.env_type if env else "unknown",
            "prod_read_only": bool(env.prod_read_only) if env else False,
            "exclusions": [
                "No real payments, outbound emails/SMS, or destructive tenant wipes.",
                "No automated CAPTCHA/MFA bypassing.",
            ],
        },
        "s04_app_overview": {
            "knowledge_map_version": latest_kmap.version if latest_kmap else 0,
            "app_summary": (
                json.loads(latest_kmap.app_summary_json) if latest_kmap else {}
            ),
            "stats": json.loads(latest_kmap.stats_json) if latest_kmap else {},
        },
        "s05_modules_workflows": {
            "modules": [
                {
                    "module_code": m.module_code,
                    "name": m.name,
                    "risk_level": m.risk_level,
                    "missing_validation_hints": json.loads(m.missing_validation_hints_json),
                }
                for m in mods
            ],
            "workflows": [
                {
                    "workflow_code": w.workflow_code,
                    "name": w.name,
                    "business_criticality": w.business_criticality,
                    "integration_points": json.loads(w.integration_points_json),
                }
                for w in wfs
            ],
            "api_endpoints_count": len(apis),
        },
        "s06_test_strategy": {
            "plan_code": active_plan.plan_code if active_plan else None,
            "strategy_summary": active_plan.strategy_summary if active_plan else "N/A",
            "capabilities": (
                json.loads(active_plan.capabilities_json) if active_plan else {}
            ),
            "browser_matrix": (
                json.loads(active_plan.browser_matrix_json) if active_plan else []
            ),
        },
        "s07_execution_summary": {
            "total_cases": sql_total,
            "passed_count": sql_pass,
            "failed_count": sql_fail,
            "blocked_count": sql_blocked,
            "not_executed_count": sql_not_exec,
            "pass_rate_pct": (
                round((sql_pass / (sql_pass + sql_fail + sql_blocked)) * 100.0, 1)
                if (sql_pass + sql_fail + sql_blocked) > 0
                else 0.0
            ),
            "flaky_steps_count": sum(1 for st in steps if st.flaky_hint),
            "execution_steps": steps_table,
        },
        "s08_coverage_analysis": {
            "module_coverage_pct": mod_coverage_pct,
            "workflow_coverage_pct": wf_coverage_pct,
            "modules_total": len(mods),
            "modules_covered": len(covered_mod_ids),
            "workflows_total": len(wfs),
            "workflows_covered": len(covered_wf_ids),
        },
        "s09_detailed_test_cases": test_cases_table,
        "s10_failure_classification": failure_breakdown,
        "s11_defect_summary": {
            "total_bugs": len(bugs),
            "confirmed_bugs": sum(
                1 for b in bugs if b.bug_status == BugStatus.CONFIRMED.value
            ),
            "suspected_bugs": sum(
                1 for b in bugs if b.bug_status == BugStatus.SUSPECTED.value
            ),
            "severity_distribution": sev_dist,
        },
        "s12_detailed_bugs": bugs_table,
        "s13_cross_browser_ui": {
            "browsers_used": sorted({st.browser_name for st in steps}),
            "ui_layout_shifts": sum(
                1 for d in diffs if d.change_type == "ui_layout_shift"
            ),
        },
        "s14_api_and_db_summary": {
            "api_endpoints_discovered": [
                {"method": a.method, "path_template": a.path_template, "status": a.sample_status}
                for a in apis[:30]
            ],
            "db_connections_configured": len(db_conns),
            "note": (
                "Opt-in read-only DB validation enabled."
                if db_conns
                else "N/A — no authorized read-only DB configured."
            ),
        },
        "s15_regression_analysis": {
            "regression_suites_count": len(suites),
            "diff_findings": [
                {
                    "change_type": d.change_type,
                    "severity": d.severity,
                    "summary": d.summary,
                }
                for d in diffs
            ],
        },
        "s16_quality_verdict": {
            "readiness_verdict": qa_assessment.readiness_verdict,
            "score_0_100": qa_assessment.score_0_100,
            "rationale": qa_assessment.rationale,
            "recommendations": recommendations,
        },
        "s17_appendix_telemetry": {
            "traceability_links_count": len(trace_links),
            "traceability_links": [
                {
                    "source_type": tl.source_type,
                    "source_id": tl.source_id,
                    "relation": tl.relation,
                    "target_type": tl.target_type,
                    "target_id": tl.target_id,
                }
                for tl in trace_links[:200]
            ],
            "evidence_artifacts": [
                {
                    "id": a.id,
                    "type": a.artifact_type,
                    "storage_path": a.storage_path,
                    "sha256_hash": a.sha256_hash,
                    "byte_size": a.byte_size,
                }
                for a in artifacts[:200]
            ],
            "llm_cost_usd": round(llm_spend, 6),
            "audit_chain_valid": audit_verify.valid,
            "audit_tip_hash": audit_verify.tip_hash,
        },
    }
    return bundle, qa_assessment, metrics_source_verified
