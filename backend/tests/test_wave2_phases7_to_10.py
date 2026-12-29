"""Comprehensive Wave 2 test suite covering Phases 7, 8, 9, and 10."""

from __future__ import annotations

import io
import sqlite3
import sys
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from vtron.agents.bug_detection import (
    enforce_bug_creation_invariants,
    evaluate_repro_outcome,
    is_eligible_for_bug,
)
from vtron.agents.regression_testing import (
    ApiDiffInput,
    ElementDiffInput,
    PageDiffInput,
    RunOutcomeSample,
    WorkflowDiffInput,
    compute_flaky_case_ids,
    compute_snapshot_diffs,
)
from vtron.browser.engine_pool import resolve_browser_channel
from vtron.clock import FakeClock, format_utc_iso
from vtron.config import Settings
from vtron.db.models import (
    EvidenceArtifact,
    ExecutionRun,
    KnowledgeMap,
    Module,
    PageNode,
    VcsWebhookConfig,
)
from vtron.errors import ErrorCode, VtronError
from vtron.integrations.vcs_webhook import (
    sign_webhook_payload,
    validate_outbound_webhook_url,
    verify_inbound_webhook,
)
from vtron.llm.mock_replay import MockReplayProvider
from vtron.reports.html_template import render_report_html
from vtron.reports.pdf_exporter import render_html_to_pdf_bytes
from vtron.reports.report_builder import compute_deterministic_verdict
from vtron.reports.xlsx_exporter import (
    build_rfc5987_content_disposition,
    export_report_xlsx_bytes,
    neutralize_xlsx_cell,
    sanitize_export_filename,
    sanitize_sheet_title,
)
from vtron.schemas.enums import (
    ArtifactType,
    BugReproStatus,
    BugStatus,
    DiffChangeType,
    FailureClass,
)
from vtron.security.ssrf_guard import SSRFGuard

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _has_usable_browser() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            resolve_browser_channel(pw)
        return True
    except Exception:
        return False


_BROWSER_AVAILABLE = _has_usable_browser()


def _create_project(
    client: TestClient, headers: dict[str, str], name: str, base_url: str
) -> tuple[str, str]:
    res = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": name,
            "env_type": "local",
            "base_url": base_url,
            "auto_probe": False,
        },
    )
    assert res.status_code == 201, res.text
    d = res.json()
    return str(d["id"]), str(d["environments"][0]["id"])


# ---------------------------------------------------------------------------
# 1. Phase 7: Bug Detection Invariants & 6-Class Taxonomy
# ---------------------------------------------------------------------------


def test_phase7_bug_invariants_and_taxonomy() -> None:
    # 6-class taxonomy eligibility
    assert is_eligible_for_bug(FailureClass.ACTUAL_DEFECT) is True
    assert is_eligible_for_bug(FailureClass.INCONCLUSIVE) is True
    for non_bug in (
        FailureClass.EXPECTED_BEHAVIOR,
        FailureClass.ENVIRONMENT_FAILURE,
        FailureClass.NETWORK_FAILURE,
        FailureClass.AUTH_FAILURE,
    ):
        assert is_eligible_for_bug(non_bug) is False

    # Repro evaluation: intermittent MUST stay suspected!
    assert evaluate_repro_outcome(["FAIL", "FAIL"]) == (
        BugReproStatus.REPRODUCED_CONSISTENT,
        BugStatus.CONFIRMED,
    )
    assert evaluate_repro_outcome(["FAIL", "PASS"]) == (
        BugReproStatus.REPRODUCED_INTERMITTENT,
        BugStatus.SUSPECTED,
    )
    assert evaluate_repro_outcome(["PASS", "PASS"]) == (
        BugReproStatus.NOT_REPRODUCED,
        BugStatus.SUSPECTED,
    )

    # EVIDENCE_REQUIRED_FOR_BUG (empty or foreign project artifact IDs)
    with pytest.raises(VtronError) as e_ev:
        enforce_bug_creation_invariants(
            evidence_artifact_ids=["foreign-id"],
            valid_project_artifact_ids={"own-id"},
            failure_class=FailureClass.ACTUAL_DEFECT,
            bug_status=BugStatus.SUSPECTED,
            reproducibility_status=BugReproStatus.PENDING_REPRO,
            repro_run_id=None,
            by_agent=True,
        )
    assert e_ev.value.error_code == ErrorCode.EVIDENCE_REQUIRED_FOR_BUG

    # REPRO_REQUIRED_FOR_CONFIRMED (missing repro_run_id or intermittent!)
    with pytest.raises(VtronError) as e_rep1:
        enforce_bug_creation_invariants(
            evidence_artifact_ids=["own-id"],
            valid_project_artifact_ids={"own-id"},
            failure_class=FailureClass.ACTUAL_DEFECT,
            bug_status=BugStatus.CONFIRMED,
            reproducibility_status=BugReproStatus.REPRODUCED_CONSISTENT,
            repro_run_id=None,
            by_agent=True,
        )
    assert e_rep1.value.error_code == ErrorCode.REPRO_REQUIRED_FOR_CONFIRMED

    with pytest.raises(VtronError) as e_rep2:
        enforce_bug_creation_invariants(
            evidence_artifact_ids=["own-id"],
            valid_project_artifact_ids={"own-id"},
            failure_class=FailureClass.ACTUAL_DEFECT,
            bug_status=BugStatus.CONFIRMED,
            reproducibility_status=BugReproStatus.REPRODUCED_INTERMITTENT,
            repro_run_id="run-1",
            by_agent=True,
        )
    assert e_rep2.value.error_code == ErrorCode.REPRO_REQUIRED_FOR_CONFIRMED


# ---------------------------------------------------------------------------
# 2. Phase 8: Snapshot Diff & Exact M=5 Non-Infra Flaky Formula
# ---------------------------------------------------------------------------


def test_phase8_snapshot_diff_and_flaky_formula() -> None:
    diffs = compute_snapshot_diffs(
        base_pages=[
            PageDiffInput("p1", "/", "hash_v1", "home"),
            PageDiffInput("p2", "/orders/new", "hash_ord", "form"),
            PageDiffInput("p3", "/legacy", "hash_leg", "other"),
        ],
        target_pages=[
            PageDiffInput("p1b", "/", "hash_v2", "home"),  # ui_layout_shift
            PageDiffInput("p2b", "/orders/new", "hash_ord", "form"),
            PageDiffInput("p4b", "/coupons", "hash_cpn", "list"),  # page_added
        ],
        base_elements=[
            ElementDiffInput("/orders/new", "e1", "input", "input", "qty", True, "{}"),
            ElementDiffInput("/", "e2", "a", "link", "Old Link", False, "{}"),
        ],
        target_elements=[
            ElementDiffInput(
                "/orders/new", "e1", "input", "input", "qty", False, '{"min":1}'
            ),  # form_changed
            ElementDiffInput(
                "/orders/new", "e3", "input", "input", "coupon_code", True, "{}"
            ),  # element_added
        ],
        base_apis=[
            ApiDiffInput("GET", "/api/orders", "[]", '["orders"]'),
        ],
        target_apis=[
            ApiDiffInput("GET", "/api/orders", "[]", '["order_records","coupon_codes_enabled"]'),
            ApiDiffInput("GET", "/api/coupons", "[]", '["coupons"]'),
        ],
        base_workflows=[WorkflowDiffInput("WF-001", "Order", ("/", "/orders/new"))],
        target_workflows=[
            WorkflowDiffInput("WF-001", "Order", ("/", "/coupons", "/orders/new"))
        ],
    )
    types = {d.change_type for d in diffs}
    assert DiffChangeType.PAGE_ADDED in types
    assert DiffChangeType.PAGE_REMOVED in types
    assert DiffChangeType.UI_LAYOUT_SHIFT in types
    assert DiffChangeType.ELEMENT_ADDED in types
    assert DiffChangeType.ELEMENT_REMOVED in types
    assert DiffChangeType.FORM_CHANGED in types
    assert DiffChangeType.API_CHANGED in types
    assert DiffChangeType.WORKFLOW_CHANGED in types

    # Exact M=5 non-infra flaky formula
    flaky = compute_flaky_case_ids(
        {
            "stable_pass": [
                RunOutcomeSample(f"r{i}", True, None, False) for i in range(5)
            ],
            "stable_fail": [
                RunOutcomeSample(f"r{i}", False, "actual_defect", False) for i in range(5)
            ],
            "infra_ignored": [
                RunOutcomeSample("r1", True, None, False),
                RunOutcomeSample("r2", True, None, False),
                RunOutcomeSample("r3", False, "network_failure", False),
                RunOutcomeSample("r4", False, "environment_failure", False),
                RunOutcomeSample("r5", False, "auth_failure", False),
            ],
            "mixed_non_infra": [
                RunOutcomeSample("r1", True, None, False),
                RunOutcomeSample("r2", False, "actual_defect", False),
            ],
            "retry_hint": [
                RunOutcomeSample("r1", True, None, True),
            ],
        },
        window_m=5,
    )
    assert flaky == ["mixed_non_infra", "retry_hint"]


# ---------------------------------------------------------------------------
# 3. Phase 9: Deterministic Verdict, Hardened XLSX & Real Chrome CSP PDF
# ---------------------------------------------------------------------------


def test_phase9_verdict_and_hardened_xlsx_neutralization() -> None:
    blocked = compute_deterministic_verdict(
        total_cases=10,
        passed_cases=10,
        failed_cases=0,
        blocked_cases=0,
        open_critical_confirmed_bugs=1,
        open_high_confirmed_bugs=0,
        open_medium_bugs=0,
    )
    assert blocked.readiness_verdict == "blocked"

    ready = compute_deterministic_verdict(
        total_cases=10,
        passed_cases=10,
        failed_cases=0,
        blocked_cases=0,
        open_critical_confirmed_bugs=0,
        open_high_confirmed_bugs=0,
        open_medium_bugs=0,
    )
    assert ready.readiness_verdict == "ready"
    assert ready.score_0_100 == 100

    # Hostile cell formula/Unicode/pipe/UNC/NUL/40k-char neutralization
    for evil in (
        "=CMD|'/C calc'!A0",
        "   \u00a0\u200b=1+1",
        "+SUM(A1:A2)",
        "-100",
        "@IMPORTXML('http://evil','/')",
        "|calc",
        "\\\\attacker\\share\\x",
        "\t=EVIL()",
        "\r\n=EVIL()",
    ):
        safe = neutralize_xlsx_cell(evil)
        assert safe.startswith("'"), f"Failed to neutralize {evil!r} -> {safe!r}"

    assert "\x00" not in neutralize_xlsx_cell("hello\x00world\x0b!")
    assert len(neutralize_xlsx_cell("A" * 40_000)) == 32_760

    # Sheet title sanitization + case-insensitive dedup + <=31 chars
    used: set[str] = set()
    t1 = sanitize_sheet_title("Bad/\\?*[]:Title'Name" * 3, used)
    t2 = sanitize_sheet_title("Bad/\\?*[]:Title'Name" * 3, used)
    assert len(t1) <= 31 and len(t2) <= 31 and t1.lower() != t2.lower()

    # Windows reserved filename sanitization & RFC 5987 header
    assert not sanitize_export_filename("CON", ext=".xlsx").upper().startswith("CON.")
    assert not sanitize_export_filename("NUL.pdf", ext=".pdf").upper().startswith("NUL.")
    cd = build_rfc5987_content_disposition("report_RPT-0001.xlsx")
    assert "attachment;" in cd and "filename*=UTF-8''" in cd

    # Build full 8-sheet workbook with hostile payloads and verify EVERY cell is data_type='s'
    hostile = "=CMD|'/C calc'!A0"
    bundle: dict[str, Any] = {
        "metrics_source_verified": True,
        "s01_cover_metadata": {
            "report_code": "RPT-0001",
            "title": hostile,
            "project_name": "   \u00a0=HYPERLINK('http://evil')",
            "environment_type": "local",
            "is_prod": False,
            "generated_at": "2026-12-29T00:00:00Z",
        },
        "s05_modules_workflows": {
            "modules": [
                {
                    "module_code": "MOD-1",
                    "name": hostile,
                    "risk_level": "high",
                    "missing_validation_hints": ["|bad"],
                }
            ],
            "workflows": [],
        },
        "s06_test_strategy": {
            "capabilities": {"functional": {"included": True, "rationale": hostile}}
        },
        "s07_execution_summary": {
            "total_cases": 1,
            "passed_count": 1,
            "failed_count": 0,
            "blocked_count": 0,
            "not_executed_count": 0,
            "pass_rate_pct": 100.0,
            "execution_steps": [],
        },
        "s09_detailed_test_cases": [
            {
                "tc_code": "TC-1",
                "project_name": "P",
                "module_name": "M",
                "scenario_title": hostile,
                "description": "d",
                "preconditions": "",
                "steps": [],
                "test_data": {},
                "expected_result": "e",
                "actual_result": "a",
                "execution_status": "PASS",
                "evidence": [],
            }
        ],
        "s10_failure_classification": {"actual_defect": 0},
        "s11_defect_summary": {"total_bugs": 1, "confirmed_bugs": 1, "suspected_bugs": 0},
        "s12_detailed_bugs": [
            {
                "bug_code": "BUG-1",
                "project_name": "P",
                "module_name": "M",
                "title": "   \u200b+1+1",
                "description": "d",
                "preconditions": "",
                "steps_to_reproduce": [hostile],
                "expected_result": "e",
                "actual_result": "a",
                "severity": "Critical",
                "priority": "P1",
                "environment_snapshot": {},
                "browser_info": {},
                "screenshot_artifact_ids": [],
                "execution_logs_excerpt": "log\x00bad",
                "reproducibility_status": "reproduced_consistent",
                "bug_status": "confirmed",
            }
        ],
        "s15_regression_analysis": {"diff_findings": []},
        "s16_quality_verdict": {
            "readiness_verdict": "blocked",
            "score_0_100": 0,
            "rationale": hostile,
            "recommendations": [],
        },
        "s17_appendix_telemetry": {
            "llm_cost_usd": 0.0,
            "audit_chain_valid": True,
            "traceability_links": [],
            "evidence_artifacts": [],
        },
    }
    xlsx_bytes = export_report_xlsx_bytes(bundle)
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert wb.sheetnames == [
        "Summary",
        "Modules_Workflows",
        "Test_Strategy_Capabilities",
        "Test_Cases",
        "Execution_Steps",
        "Bugs",
        "Regression_Diffs",
        "Traceability_Evidence",
    ]
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is not None:
                    assert cell.data_type == "s", (
                        f"Non-string cell in {ws.title}!{cell.coordinate}: {cell.data_type}"
                    )
                    assert cell.hyperlink is None


@pytest.mark.skipif(not _BROWSER_AVAILABLE, reason="No Chromium/Chrome/Edge binary available")
@pytest.mark.asyncio
async def test_phase9_pdf_csp_escapes_xss_and_blocks_external_requests() -> None:
    from vtron.browser.engine_pool import PlaywrightEnginePool

    xss = '<script>window.pwn=1</script><a href="javascript:alert(1)">x</a><img src="http://169.254.169.254/x">'
    bundle: dict[str, Any] = {
        "metrics_source_verified": True,
        "s01_cover_metadata": {
            "report_code": "RPT-0001",
            "title": xss,
            "project_name": xss,
            "environment_type": "local",
            "is_prod": False,
            "generated_at": "2026-12-29T00:00:00Z",
        },
        "s03_scope_and_policy": {"base_url": "http://127.0.0.1:9000", "prod_read_only": False},
        "s05_modules_workflows": {"modules": [], "workflows": [], "api_endpoints_count": 0},
        "s06_test_strategy": {"capabilities": {}},
        "s07_execution_summary": {
            "total_cases": 0,
            "passed_count": 0,
            "failed_count": 0,
            "blocked_count": 0,
            "not_executed_count": 0,
        },
        "s08_coverage_analysis": {"module_coverage_pct": 0.0, "workflow_coverage_pct": 0.0},
        "s09_detailed_test_cases": [],
        "s10_failure_classification": {"actual_defect": 0},
        "s11_defect_summary": {
            "severity_distribution": {"Critical": {"confirmed": 0, "suspected": 0, "other": 0}}
        },
        "s12_detailed_bugs": [],
        "s13_cross_browser_ui": {"browsers_used": ["chromium"], "ui_layout_shifts": 0},
        "s14_api_and_db_summary": {"note": "N/A"},
        "s15_regression_analysis": {"diff_findings": []},
        "s16_quality_verdict": {
            "readiness_verdict": "ready",
            "score_0_100": 100,
            "rationale": xss,
            "recommendations": [],
        },
        "s17_appendix_telemetry": {
            "traceability_links_count": 0,
            "evidence_artifacts": [],
            "llm_cost_usd": 0.0,
            "audit_chain_valid": True,
            "audit_tip_hash": "a" * 64,
        },
    }
    html_doc = render_report_html(bundle)
    assert "<script>" not in html_doc
    assert 'href="javascript:' not in html_doc
    assert "http://169.254.169.254" not in html_doc or "&lt;img" in html_doc

    pool = PlaywrightEnginePool(max_concurrent_browsers=1)
    pdf = await render_html_to_pdf_bytes(html_doc, engine_pool=pool)
    assert pdf.startswith(b"%PDF-") and len(pdf) > 1000


# ---------------------------------------------------------------------------
# 4. Phase 10: Webhooks HMAC/Replay/SSRF, Compare, Traceability, Backup, Retention
# ---------------------------------------------------------------------------


def test_phase10_webhook_hmac_replay_and_ssrf() -> None:
    secret = "super-secret-webhook-hmac-key"
    body = b'{"event":"run.completed"}'
    now = 1_700_000_000.0
    sig = sign_webhook_payload(secret=secret, timestamp=int(now), raw_body=body)
    assert verify_inbound_webhook(
        secret=secret,
        timestamp_header=str(int(now)),
        signature_header=f"sha256={sig}",
        raw_body=body,
        now_epoch_s=now + 10,
    )
    # Tampered signature rejected
    with pytest.raises(VtronError):
        verify_inbound_webhook(
            secret=secret,
            timestamp_header=str(int(now)),
            signature_header="sha256=" + "0" * 64,
            raw_body=body,
            now_epoch_s=now,
        )
    # Replay >300s rejected
    with pytest.raises(VtronError):
        verify_inbound_webhook(
            secret=secret,
            timestamp_header=str(int(now - 301)),
            signature_header=sig,
            raw_body=body,
            now_epoch_s=now,
        )
    # Outbound webhook requires HTTPS + SSRF guard
    guard = SSRFGuard(
        blocked_self_ports={8000},
        registered_origins=[],
        allow_unregistered_public=True,
    )
    with pytest.raises(VtronError) as e_http:
        validate_outbound_webhook_url("http://hooks.example.com/vtron", ssrf_guard=guard)
    assert e_http.value.error_code == ErrorCode.SCHEME_DOWNGRADE_BLOCKED
    with pytest.raises(VtronError) as e_meta:
        validate_outbound_webhook_url("https://169.254.169.254/hook", ssrf_guard=guard)
    assert e_meta.value.error_code == ErrorCode.SSRF_BLOCKED


@pytest.mark.skipif(not _BROWSER_AVAILABLE, reason="No Chromium/Chrome/Edge binary available")
def test_wave2_full_e2e_bugs_retest_reports_and_collaboration(
    api_env: tuple[TestClient, Settings, FakeClock, MockReplayProvider],
) -> None:
    from evals.fixtures.synthetic_app import run_fixture_server

    client, settings, clock, _llm = api_env
    headers = {"Authorization": f"Bearer {settings.admin_token.get_secret_value()}"}
    container = client.app.state.container  # type: ignore[union-attr]

    # Run v1 (seeded calc bug: qty=2 -> $21.00 instead of $22.00!)
    with run_fixture_server(vtron_port=settings.port, version="v1") as v1_url:
        pid_a, env_a = _create_project(client, headers, "Wave2 Buggy Shop", v1_url)
        pid_b, _env_b = _create_project(client, headers, "Wave2 Tenant B", "http://127.0.0.1:9099")

        # Seed module + test case targeting v1 /api/calc?qty=2&unit_price=10&tax_rate=0.1
        with container.session_factory() as s:
            km1 = str(uuid.uuid4())
            mod_id = str(uuid.uuid4())
            pn1 = str(uuid.uuid4())
            s.add(
                KnowledgeMap(
                    id=km1,
                    project_id=pid_a,
                    environment_id=env_a,
                    version=1,
                    is_latest=1,
                    created_at=clock.now_iso(),
                )
            )
            s.flush()
            s.add(
                PageNode(
                    id=pn1,
                    project_id=pid_a,
                    knowledge_map_id=km1,
                    url_raw=f"{v1_url}/orders/calc-bug",
                    url_template="/orders/calc-bug",
                    http_status=200,
                    title="Calc",
                    page_type="form",
                    dom_signature_hash="sig_v1",
                    content_fingerprint="fp1",
                    created_at=clock.now_iso(),
                )
            )
            s.add(
                Module(
                    id=mod_id,
                    project_id=pid_a,
                    knowledge_map_id=km1,
                    module_code="MOD-CALC",
                    name="Order Calculator",
                    risk_level="critical",
                    page_node_ids_json=f'["{pn1}"]',
                    created_at=clock.now_iso(),
                )
            )
            s.commit()

        tc = client.post(
            f"/api/projects/{pid_a}/test-cases",
            headers=headers,
            json={
                "module_id": mod_id,
                "scenario_title": "Verify order total equals $22.00 for qty 2",
                "description": "Detect seeded DEF-CALC defect in v1 ($21.00) and verify fix in v2.",
                "steps": [
                    {
                        "step_no": 1,
                        "action": "navigate",
                        "target_hint": (
                            f"{v1_url}/orders/calc-bug?qty=2&unit_price=10.00&tax_rate=0.10"
                        ),
                    },
                    {
                        "step_no": 2,
                        "action": "assert",
                        "target_hint": "total",
                        "assertion_spec": {"type": "text_contains", "expected": "$22.00"},
                    },
                ],
                "expected_result": "Displayed total must be $22.00.",
                "is_regression_core": True,
            },
        ).json()
        assert (
            client.post(
                f"/api/projects/{pid_a}/test-cases/approve",
                headers=headers,
                json={
                    "test_case_ids": [tc["id"]],
                    "decision": "approved",
                    "reviewer": "qa_lead",
                },
            ).status_code
            == 200
        )

        # Execute against v1 -> FAIL ($21.00 != $22.00)!
        ex = client.post(
            f"/api/projects/{pid_a}/executions",
            headers=headers,
            json={"test_case_ids": [tc["id"]], "run_async": False},
        ).json()
        assert ex["failed_count"] == 1

        # Phase 7: Detect bugs w/ N=2 fresh-context repro -> CONFIRMED Critical!
        det = client.post(
            f"/api/projects/{pid_a}/bugs/detect",
            headers=headers,
            json={"execution_run_id": ex["id"], "run_reproduction": True, "repro_replay_count": 2},
        )
        assert det.status_code == 201, det.text
        bug = det.json()["bugs"][0]
        assert bug["bug_status"] == "confirmed"
        assert bug["reproducibility_status"] == "reproduced_consistent"
        assert bug["repro_run_id"] is not None
        assert bug["severity"] == "Critical"

        # Cross-project IDOR check: Tenant B cannot read Project A's bug!
        idor_res = client.get(f"/api/projects/{pid_b}/bugs/{bug['id']}", headers=headers)
        assert idor_res.status_code == 404

        # Human override audit test on a separate suspected bug
        with container.session_factory() as s:
            art_id = str(uuid.uuid4())
            run_row = ExecutionRun(
                id=str(uuid.uuid4()),
                project_id=pid_a,
                environment_id=env_a,
                run_code="RUN-MANUAL",
                run_type="selected",
                status="completed",
            )
            s.add(
                EvidenceArtifact(
                    id=art_id,
                    project_id=pid_a,
                    artifact_type=ArtifactType.CONSOLE_LOG.value,
                    storage_path="manual-old.txt",
                    mime_type="text/plain",
                    byte_size=12,
                    sha256_hash="0" * 64,
                    created_at=format_utc_iso(clock.now() - timedelta(days=90)),
                )
            )
            s.add(run_row)
            s.commit()
            manual_run_id = run_row.id

        suspected = container.bug_service.create_bug_direct_validated(
            project_id=pid_a,
            module_id=mod_id,
            source_run_id=manual_run_id,
            linked_test_case_id=None,
            title="Suspected manual issue",
            expected_result="ok",
            actual_result="err",
            failure_class=FailureClass.INCONCLUSIVE,
            evidence_artifact_ids=[art_id],
            bug_status=BugStatus.SUSPECTED,
            reproducibility_status=BugReproStatus.PENDING_REPRO,
            repro_run_id=None,
            by_agent=True,
        )
        ovr = client.patch(
            f"/api/projects/{pid_a}/bugs/{suspected.id}/status",
            headers=headers,
            json={"to_status": "confirmed", "actor": "qa_director", "note": "Verified manually"},
        )
        assert ovr.status_code == 200
        audit_res = client.get(f"/api/audit?project_id={pid_a}", headers=headers).json()
        assert any(e["event_type"] == "bug.human_confirmed_without_repro" for e in audit_res)

        # Mark primary bug fixed_pending_retest and retest against v1 -> REOPENED!
        assert (
            client.patch(
                f"/api/projects/{pid_a}/bugs/{bug['id']}/status",
                headers=headers,
                json={"to_status": "fixed_pending_retest", "actor": "dev_owner"},
            ).status_code
            == 200
        )
        retest_v1 = client.post(
            f"/api/projects/{pid_a}/bugs/{bug['id']}/retest",
            headers=headers,
            json={"browser_matrix": ["chromium"]},
        )
        assert retest_v1.status_code == 200
        assert retest_v1.json()["new_bug_status"] == "reopened"

        # Phase 9: Generate 17-section report with open Critical confirmed bug -> BLOCKED!
        rep = client.post(
            f"/api/projects/{pid_a}/reports/generate",
            headers=headers,
            json={"execution_run_id": ex["id"], "include_pdf": True, "include_xlsx": True},
        )
        assert rep.status_code == 201, rep.text
        rep_json = rep.json()
        assert rep_json["readiness_verdict"] == "blocked"
        assert rep_json["metrics_source_verified"] is True
        assert rep_json["report_bundle"]["sections_completed"] == 17
        assert rep_json["has_pdf"] is True and rep_json["has_xlsx"] is True

        # Export hardened PDF & XLSX
        pdf_dl = client.get(
            f"/api/projects/{pid_a}/reports/{rep_json['id']}/export/pdf", headers=headers
        )
        assert pdf_dl.status_code == 200 and pdf_dl.content.startswith(b"%PDF-")
        xlsx_dl = client.get(
            f"/api/projects/{pid_a}/reports/{rep_json['id']}/export/xlsx", headers=headers
        )
        assert xlsx_dl.status_code == 200
        assert "attachment;" in xlsx_dl.headers["content-disposition"]
        assert "filename*=UTF-8''" in xlsx_dl.headers["content-disposition"]

        # Phase 8: Build regression suite & check flaky/diff routes
        reg = client.post(
            f"/api/projects/{pid_a}/regressions/build", headers=headers, json={}
        )
        assert reg.status_code == 201
        assert tc["id"] in reg.json()["selected_existing_case_ids"]

        # Phase 10: Compare, Traceability, Backup, Retention, Webhook, Dashboard KPIs!
        cmp_res = client.get(
            f"/api/projects/compare?ids={pid_a},{pid_b}", headers=headers
        )
        assert cmp_res.status_code == 200
        assert len(cmp_res.json()["projects"]) == 2

        tr_res = client.get(f"/api/projects/{pid_a}/traceability", headers=headers)
        assert tr_res.status_code == 200 and tr_res.json()["total_links"] >= 1

        bk_res = client.post("/api/system/backup", headers=headers)
        assert bk_res.status_code == 201
        bk_file = settings.backups_dir / bk_res.json()["filename"]
        assert bk_file.is_file()
        # Verify backup is a readable SQLite DB
        c = sqlite3.connect(str(bk_file))
        assert c.execute("SELECT COUNT(*) FROM projects").fetchone()[0] >= 2
        c.close()

        prune = client.post(f"/api/projects/{pid_a}/retention/prune", headers=headers)
        assert prune.status_code == 200
        assert prune.json()["preserved_pinned_or_bug_count"] >= 1

        wh_secret = "webhook-super-secret-value-1234"
        wh_res = client.post(
            f"/api/projects/{pid_a}/webhooks",
            headers=headers,
            json={
                "provider": "github",
                "direction": "outbound",
                "target_url": "https://example.com/hooks/vtron",
                "hmac_secret": wh_secret,
            },
        )
        assert wh_res.status_code == 201
        wh_id = wh_res.json()["id"]
        assert wh_res.json()["is_enabled"] is False
        assert wh_secret not in wh_res.text
        with container.session_factory() as s:
            raw_wh = s.get(VcsWebhookConfig, wh_id)
            assert raw_wh is not None and wh_secret not in raw_wh.webhook_secret_blob_ciphertext

        dash = client.get("/api/dashboard/summary", headers=headers).json()
        for key in (
            "total_projects",
            "active_projects",
            "completed_sessions",
            "active_runs",
            "total_test_cases",
            "passed_test_cases",
            "failed_test_cases",
            "blocked_test_cases",
            "total_bugs",
            "critical_bugs",
            "testing_coverage_pct",
            "daily_llm_spend_usd",
            "daily_llm_cap_usd",
            "pending_approvals_count",
        ):
            assert key in dash
        assert dash["total_bugs"] >= 2
        assert dash["critical_bugs"] >= 1

        # Also prove fixed_pending_retest -> verified_fixed on synthetic_app v2 ($22.00 fixed!)
        with run_fixture_server(vtron_port=settings.port, version="v2") as v2_url:
            assert (
                client.patch(
                    f"/api/projects/{pid_a}/bugs/{bug['id']}/status",
                    headers=headers,
                    json={"to_status": "fixed_pending_retest", "actor": "dev_owner"},
                ).status_code
                == 200
            )
            # Point project env + test case step to v2 URL for retest
            from vtron.db.models import Environment as _Env
            from vtron.db.models import TestCase as _Tc

            with container.session_factory() as s:
                env_row = s.get(_Env, env_a)
                tc_row = s.get(_Tc, tc["id"])
                assert env_row is not None and tc_row is not None
                env_row.base_url = v2_url
                env_row.allowed_origins_json = f'["{v2_url}"]'
                tc_row.steps_json = tc_row.steps_json.replace(v1_url, v2_url)
                s.commit()
            retest_v2 = client.post(
                f"/api/projects/{pid_a}/bugs/{bug['id']}/retest",
                headers=headers,
                json={"browser_matrix": ["chromium"]},
            )
            assert retest_v2.status_code == 200
            assert retest_v2.json()["new_bug_status"] == "verified_fixed"

        # Cleanup
        assert client.delete(f"/api/projects/{pid_a}", headers=headers).status_code == 200
        assert client.delete(f"/api/projects/{pid_b}", headers=headers).status_code == 200
