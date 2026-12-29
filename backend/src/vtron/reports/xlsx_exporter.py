"""Hardened 8-sheet openpyxl .xlsx exporter with formula/control/filename neutralization."""

from __future__ import annotations

import io
import json
import re
import unicodedata
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill

MAX_CELL_CHARS = 32_760
_TRIGGER_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n", "|")
_BAD_SHEET_CHARS_RE = re.compile(r"[\\/?*\[\]:]")
_RESERVED_DOS_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "CONIN$",
        "CONOUT$",
        "CLOCK$",
        *(f"COM{i}" for i in range(0, 10)),
        *(f"LPT{i}" for i in range(0, 10)),
    }
)


def neutralize_xlsx_cell(raw_value: object) -> str:
    """Strip XML-illegal chars, cap at 32,760 chars, and neutralize formula/pipe/UNC triggers."""
    text = str(raw_value if raw_value is not None else "")
    text = ILLEGAL_CHARACTERS_RE.sub("", text)
    text = text.replace("\x00", "")
    # Identify first visible char after skipping leading Unicode whitespace/control/format chars
    idx = 0
    while idx < len(text) and (
        text[idx].isspace() or unicodedata.category(text[idx])[0] in {"Z", "C"}
    ):
        idx += 1
    visible_head = text[idx:]
    needs_quote = (
        visible_head.startswith(_TRIGGER_PREFIXES)
        or visible_head.startswith("\\\\")
        or text.startswith(_TRIGGER_PREFIXES)
    )
    if needs_quote:
        text = "'" + text
    return str(text[:MAX_CELL_CHARS])


def sanitize_sheet_title(raw_title: str, existing_lower: set[str]) -> str:
    cleaned = _BAD_SHEET_CHARS_RE.sub("_", raw_title).strip().strip("'") or "Sheet"
    base = cleaned[:31]
    candidate = base
    counter = 2
    while candidate.lower() in existing_lower:
        suffix = f"_{counter}"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        counter += 1
    existing_lower.add(candidate.lower())
    return candidate


def sanitize_export_filename(raw_name: str, *, ext: str) -> str:
    """Sanitize export filename blocking traversal & Windows reserved device names."""
    clean_ext = ext if ext.startswith(".") else f".{ext}"
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_name).strip("._- ") or "vtron_report"
    stem = base.split(".", 1)[0].upper()
    if stem in _RESERVED_DOS_NAMES or base.upper() in _RESERVED_DOS_NAMES:
        base = f"report_{base}"
    if base.lower().endswith(clean_ext.lower()):
        base = base[: -len(clean_ext)]
    return f"{base[:80]}{clean_ext}"


def build_rfc5987_content_disposition(filename: str) -> str:
    safe_ascii = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    encoded = quote(filename, safe="")
    return f"attachment; filename=\"{safe_ascii}\"; filename*=UTF-8''{encoded}"


def _write_safe_row(
    ws: Any,
    row_idx: int,
    values: Sequence[object],
    *,
    fill: PatternFill | None = None,
    bold: bool = False,
) -> None:
    font = Font(bold=bold)
    for col_idx, val in enumerate(values, start=1):
        safe = neutralize_xlsx_cell(val)
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.value = safe
        # Force plain string data_type AFTER assignment (never formula or hyperlink!)
        cell.data_type = "s"
        cell.hyperlink = None
        if bold:
            cell.font = font
        if fill is not None:
            cell.fill = fill


def export_report_xlsx_bytes(bundle: dict[str, Any]) -> bytes:
    """Build hardened 8-sheet Excel workbook bytes from a 17-section ReportBundle."""
    wb = Workbook()
    # Remove default sheet; create exact 8 sheets with sanitized deduplicated titles
    wb.remove(wb.active)
    used_titles: set[str] = set()

    header_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    pass_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    fail_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    warn_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")

    def _new_sheet(title: str, headers: list[str]) -> Any:
        ws = wb.create_sheet(title=sanitize_sheet_title(title, used_titles))
        _write_safe_row(ws, 1, headers, fill=header_fill, bold=True)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{ws.cell(row=1, column=len(headers)).coordinate}"
        return ws

    # 1. Summary
    ws_sum = _new_sheet("Summary", ["Metric", "Value"])
    meta = bundle["s01_cover_metadata"]
    ex = bundle["s07_execution_summary"]
    qv = bundle["s16_quality_verdict"]
    summary_rows: list[tuple[str, object]] = [
        ("Report Code", meta["report_code"]),
        ("Project Name", meta["project_name"]),
        ("Environment", meta["environment_type"]),
        ("Generated At", meta["generated_at"]),
        ("Metrics Source Verified", bundle["metrics_source_verified"]),
        ("Readiness Verdict", qv["readiness_verdict"]),
        ("Quality Score (0-100)", qv["score_0_100"]),
        ("Verdict Rationale", qv["rationale"]),
        ("Total Cases", ex["total_cases"]),
        ("Passed Cases", ex["passed_count"]),
        ("Failed Cases", ex["failed_count"]),
        ("Blocked Cases", ex["blocked_count"]),
        ("Not Executed Cases", ex["not_executed_count"]),
        ("Pass Rate %", ex["pass_rate_pct"]),
        ("Total Bugs", bundle["s11_defect_summary"]["total_bugs"]),
        ("Confirmed Bugs", bundle["s11_defect_summary"]["confirmed_bugs"]),
        ("Suspected Bugs", bundle["s11_defect_summary"]["suspected_bugs"]),
        ("LLM Cost USD", bundle["s17_appendix_telemetry"]["llm_cost_usd"]),
        ("Audit Chain Valid", bundle["s17_appendix_telemetry"]["audit_chain_valid"]),
    ]
    for k, v in bundle["s10_failure_classification"].items():
        summary_rows.append((f"FailureClass:{k}", v))
    for i, (k, v) in enumerate(summary_rows, start=2):
        _write_safe_row(ws_sum, i, [k, v])

    # 2. Modules_Workflows
    ws_mod = _new_sheet(
        "Modules_Workflows",
        ["Type", "Code", "Name", "Risk_or_Criticality", "Details"],
    )
    r_idx = 2
    for m in bundle["s05_modules_workflows"]["modules"]:
        _write_safe_row(
            ws_mod,
            r_idx,
            [
                "module",
                m["module_code"],
                m["name"],
                m["risk_level"],
                "; ".join(m["missing_validation_hints"]),
            ],
        )
        r_idx += 1
    for w in bundle["s05_modules_workflows"]["workflows"]:
        _write_safe_row(
            ws_mod,
            r_idx,
            [
                "workflow",
                w["workflow_code"],
                w["name"],
                w["business_criticality"],
                "; ".join(w["integration_points"]),
            ],
        )
        r_idx += 1

    # 3. Test_Strategy_Capabilities
    ws_cap = _new_sheet("Test_Strategy_Capabilities", ["Capability", "Included", "Rationale"])
    for i, (cap, entry) in enumerate(bundle["s06_test_strategy"]["capabilities"].items(), start=2):
        _write_safe_row(
            ws_cap,
            i,
            [cap, "Included" if entry.get("included") else "Excluded", entry.get("rationale", "")],
        )

    # 4. Test_Cases (all 12 fields)
    ws_tc = _new_sheet(
        "Test_Cases",
        [
            "Test Case ID",
            "Project Name",
            "Module Name",
            "Test Scenario",
            "Test Case Description",
            "Preconditions",
            "Test Steps",
            "Test Data",
            "Expected Result",
            "Actual Result",
            "Execution Status",
            "Evidence",
        ],
    )
    for i, c in enumerate(bundle["s09_detailed_test_cases"], start=2):
        st_val = str(c["execution_status"])
        st_fill = (
            pass_fill if st_val == "PASS" else (fail_fill if st_val == "FAIL" else warn_fill)
        )
        _write_safe_row(
            ws_tc,
            i,
            [
                c["tc_code"],
                c["project_name"],
                c["module_name"],
                c["scenario_title"],
                c["description"],
                c["preconditions"],
                json.dumps(c["steps"]),
                json.dumps(c["test_data"]),
                c["expected_result"],
                c["actual_result"],
                st_val,
                ", ".join(c["evidence"]),
            ],
            fill=st_fill if st_val in {"PASS", "FAIL", "BLOCKED"} else None,
        )

    # 5. Execution_Steps
    ws_st = _new_sheet(
        "Execution_Steps",
        [
            "Run ID",
            "Test Case ID",
            "Browser",
            "Step No",
            "Action",
            "Status",
            "Assertion Executed",
            "Failure Class",
            "Error Message",
            "Duration ms",
            "Flaky Hint",
        ],
    )
    for i, st in enumerate(ex["execution_steps"], start=2):
        _write_safe_row(
            ws_st,
            i,
            [
                st["execution_run_id"],
                st["test_case_id"],
                st["browser_name"],
                st["step_no"],
                st["action_name"],
                st["status"],
                st["assertion_executed"],
                st["failure_class"],
                st["error_message"],
                st["duration_ms"],
                st["flaky_hint"],
            ],
        )

    # 6. Bugs (all 17 fields)
    ws_bug = _new_sheet(
        "Bugs",
        [
            "Bug ID",
            "Project Name",
            "Module",
            "Title",
            "Description",
            "Preconditions",
            "Steps to Reproduce",
            "Expected Result",
            "Actual Result",
            "Severity",
            "Priority",
            "Environment",
            "Browser Info",
            "Screenshot Evidence",
            "Execution Logs",
            "Reproducibility Status",
            "Bug Status",
        ],
    )
    for i, b in enumerate(bundle["s12_detailed_bugs"], start=2):
        b_fill = fail_fill if b["bug_status"] == "confirmed" else warn_fill
        _write_safe_row(
            ws_bug,
            i,
            [
                b["bug_code"],
                b["project_name"],
                b["module_name"],
                b["title"],
                b["description"],
                b["preconditions"],
                "\n".join(b["steps_to_reproduce"]),
                b["expected_result"],
                b["actual_result"],
                b["severity"],
                b["priority"],
                json.dumps(b["environment_snapshot"]),
                json.dumps(b["browser_info"]),
                ", ".join(b["screenshot_artifact_ids"]),
                b["execution_logs_excerpt"],
                b["reproducibility_status"],
                b["bug_status"],
            ],
            fill=b_fill,
        )

    # 7. Regression_Diffs
    ws_diff = _new_sheet("Regression_Diffs", ["Change Type", "Severity", "Summary"])
    for i, d in enumerate(bundle["s15_regression_analysis"]["diff_findings"], start=2):
        _write_safe_row(ws_diff, i, [d["change_type"], d["severity"], d["summary"]])

    # 8. Traceability_Evidence
    ws_tr = _new_sheet(
        "Traceability_Evidence",
        ["Kind", "Source/ID", "Relation/Type", "Target/Path", "SHA-256"],
    )
    t_idx = 2
    for tl in bundle["s17_appendix_telemetry"]["traceability_links"]:
        _write_safe_row(
            ws_tr,
            t_idx,
            [
                "link",
                f"{tl['source_type']}:{tl['source_id']}",
                tl["relation"],
                f"{tl['target_type']}:{tl['target_id']}",
                "",
            ],
        )
        t_idx += 1
    for a in bundle["s17_appendix_telemetry"]["evidence_artifacts"]:
        _write_safe_row(
            ws_tr,
            t_idx,
            ["artifact", a["id"], a["type"], a["storage_path"], a["sha256_hash"]],
        )
        t_idx += 1

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
