"""Shared HTML-escaped & XML-escaped SVG template for preview and PDF export."""

from __future__ import annotations

import html
from typing import Any


def _esc(val: object) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def _bar_chart_svg(title: str, items: list[tuple[str, int, str]]) -> str:
    """Render an inline XML-escaped horizontal bar chart SVG (zero external assets)."""
    max_val = max((v for _, v, _ in items), default=1) or 1
    row_h = 26
    height = 44 + len(items) * row_h
    bars: list[str] = []
    for idx, (label, val, color) in enumerate(items):
        y = 36 + idx * row_h
        width = int((max(0, val) / max_val) * 260)
        bars.append(
            f'<text x="8" y="{y + 14}" font-size="11" fill="#1e293b">{_esc(label[:26])}</text>'
            f'<rect x="190" y="{y + 3}" width="{width}" height="14" rx="2" fill="{_esc(color)}"/>'
            f'<text x="{196 + width}" y="{y + 14}" font-size="11" fill="#334155">{int(val)}</text>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="500" height="{height}" '
        f'role="img" aria-label="{_esc(title)}">'
        f'<rect width="500" height="{height}" fill="#f8fafc" stroke="#cbd5e1" rx="4"/>'
        f'<text x="8" y="20" font-size="12" font-weight="bold" fill="#0f172a">'
        f'{_esc(title)}</text>'
        + "".join(bars)
        + "</svg>"
    )


def render_report_html(bundle: dict[str, Any]) -> str:
    """Render 17-section ReportBundle to strictly escaped, link-stripped static HTML."""
    meta = bundle["s01_cover_metadata"]
    exec_sum = bundle["s07_execution_summary"]
    cov = bundle["s08_coverage_analysis"]
    fails = bundle["s10_failure_classification"]
    defects = bundle["s11_defect_summary"]
    verdict = bundle["s16_quality_verdict"]
    appendix = bundle["s17_appendix_telemetry"]
    cases = bundle["s09_detailed_test_cases"]
    bugs = bundle["s12_detailed_bugs"]
    diffs = bundle["s15_regression_analysis"]["diff_findings"]
    caps = bundle["s06_test_strategy"]["capabilities"]

    badge_color = (
        "#b91c1c"
        if verdict["readiness_verdict"] == "blocked"
        else ("#b45309" if verdict["readiness_verdict"] == "ready_with_risks" else "#047857")
    )
    prod_banner = (
        '<div style="background:#fef2f2;border:2px solid #b91c1c;color:#991b1b;'
        'padding:8px 12px;margin-bottom:12px;font-weight:bold;">'
        'PRODUCTION ENVIRONMENT (READ-ONLY ENFORCED)</div>'
        if meta.get("is_prod")
        else ""
    )

    exec_svg = _bar_chart_svg(
        "Execution Status Breakdown",
        [
            ("PASS", int(exec_sum["passed_count"]), "#10b981"),
            ("FAIL", int(exec_sum["failed_count"]), "#ef4444"),
            ("BLOCKED", int(exec_sum["blocked_count"]), "#f59e0b"),
            ("NOT EXECUTED", int(exec_sum["not_executed_count"]), "#94a3b8"),
        ],
    )
    fail_svg = _bar_chart_svg(
        "6-Class Failure Taxonomy",
        [(k, int(v), "#6366f1") for k, v in fails.items()],
    )
    sev_dist = defects["severity_distribution"]
    sev_svg = _bar_chart_svg(
        "Defect Severity Distribution",
        [
            (
                sev,
                int(counts.get("confirmed", 0))
                + int(counts.get("suspected", 0))
                + int(counts.get("other", 0)),
                "#dc2626" if sev == "Critical" else ("#ea580c" if sev == "High" else "#3b82f6"),
            )
            for sev, counts in sev_dist.items()
        ],
    )

    cap_rows = "".join(
        f"<tr><td>{_esc(name)}</td><td>{'Included' if entry.get('included') else 'Excluded'}</td>"
        f"<td>{_esc(entry.get('rationale', ''))}</td></tr>"
        for name, entry in caps.items()
    )
    case_rows = "".join(
        f"<tr><td>{_esc(c['tc_code'])}</td><td>{_esc(c['module_name'])}</td>"
        f"<td>{_esc(c['scenario_title'])}</td><td>{_esc(c['expected_result'])}</td>"
        f"<td>{_esc(c['actual_result'])}</td><td>{_esc(c['execution_status'])}</td></tr>"
        for c in cases[:200]
    )
    bug_rows = "".join(
        f"<tr><td>{_esc(b['bug_code'])}</td><td>{_esc(b['module_name'])}</td>"
        f"<td>{_esc(b['title'])}</td><td>{_esc(b['severity'])}</td>"
        f"<td>{_esc(b['bug_status'])}</td><td>{_esc(b['reproducibility_status'])}</td></tr>"
        for b in bugs[:200]
    )
    diff_rows = "".join(
        f"<li><strong>{_esc(d['change_type'])}</strong> ({_esc(d['severity'])}): "
        f"{_esc(d['summary'])}</li>"
        for d in diffs[:100]
    ) or "<li>No snapshot diffs recorded.</li>"
    rec_rows = "".join(
        f"<li>{_esc(r)}</li>" for r in verdict.get("recommendations", [])
    )

    # Zero <a> tags with external/javascript/file hrefs; zero <script> tags.
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{_esc(meta['title'])}</title>
<style>
  body {{ font-family: Arial, sans-serif; color: #0f172a; margin: 24px; line-height: 1.4; }}
  h1 {{ margin-bottom: 4px; color: #0f172a; }}
  h2 {{ border-bottom: 1px solid #cbd5e1; padding-bottom: 4px; margin-top: 22px; font-size: 16px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 11px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px; text-align: left; vertical-align: top; }}
  th {{ background: #f1f5f9; }}
  .badge {{ display: inline-block; padding: 3px 10px; border-radius: 12px;
            color: #fff; background: {badge_color}; font-weight: bold; font-size: 12px; }}
  .kpi {{ display: inline-block; background: #f8fafc; border: 1px solid #cbd5e1;
          border-radius: 4px; padding: 8px 14px; margin: 4px 8px 4px 0; }}
</style>
</head>
<body>
{prod_banner}
<h1>{_esc(meta['title'])}</h1>
<p>Project: <strong>{_esc(meta['project_name'])}</strong> |
   Env: <strong>{_esc(meta['environment_type'])}</strong> |
   Report: <strong>{_esc(meta['report_code'])}</strong> |
   Generated: {_esc(meta['generated_at'])}</p>
<p>Release Readiness:
   <span class="badge">{_esc(verdict['readiness_verdict']).upper()}</span>
   &nbsp; Score: <strong>{int(verdict['score_0_100'])}/100</strong>
   &nbsp; SQL Verified: <strong>{_esc(bundle['metrics_source_verified'])}</strong></p>

<h2>2. Executive Summary</h2>
<p>{_esc(verdict['rationale'])}</p>

<h2>3. Scope, Objectives &amp; Authorized Policy</h2>
<p>Base URL: {_esc(bundle['s03_scope_and_policy']['base_url'])} |
   Read-Only Prod: {_esc(bundle['s03_scope_and_policy']['prod_read_only'])}</p>

<h2>4. Application Overview &amp; 5. Modules/Workflows</h2>
<p>Modules: {len(bundle['s05_modules_workflows']['modules'])} |
   Workflows: {len(bundle['s05_modules_workflows']['workflows'])} |
   APIs: {int(bundle['s05_modules_workflows']['api_endpoints_count'])}</p>

<h2>6. Test Strategy &amp; 12-Capability Matrix</h2>
<table><thead><tr><th>Capability</th><th>Status</th><th>Rationale</th></tr></thead>
<tbody>{cap_rows}</tbody></table>

<h2>7. Execution Summary &amp; 8. Coverage Analysis</h2>
<div>
  <span class="kpi">Total: {int(exec_sum['total_cases'])}</span>
  <span class="kpi">Pass: {int(exec_sum['passed_count'])}</span>
  <span class="kpi">Fail: {int(exec_sum['failed_count'])}</span>
  <span class="kpi">Blocked: {int(exec_sum['blocked_count'])}</span>
  <span class="kpi">Module Cov: {_esc(cov['module_coverage_pct'])}%</span>
  <span class="kpi">Workflow Cov: {_esc(cov['workflow_coverage_pct'])}%</span>
</div>
<div style="margin-top:12px;">{exec_svg}</div>

<h2>9. Detailed Test Case Results (12 Fields)</h2>
<table><thead><tr><th>ID</th><th>Module</th><th>Scenario</th><th>Expected</th>
<th>Actual</th><th>Status</th></tr></thead>
<tbody>{case_rows}</tbody></table>

<h2>10. Failure Classification &amp; 11. Defect Summary</h2>
<div style="margin-bottom:8px;">{fail_svg}</div>
<div>{sev_svg}</div>

<h2>12. Detailed Bug Reports (17 Fields)</h2>
<table><thead><tr><th>Bug ID</th><th>Module</th><th>Title</th><th>Severity</th>
<th>Status</th><th>Reproducibility</th></tr></thead>
<tbody>{bug_rows}</tbody></table>

<h2>13. Cross-Browser/UI &amp; 14. API/DB Summary</h2>
<p>Browsers: {_esc(', '.join(bundle['s13_cross_browser_ui']['browsers_used']) or 'None')} |
   UI Shifts: {int(bundle['s13_cross_browser_ui']['ui_layout_shifts'])} |
   DB Note: {_esc(bundle['s14_api_and_db_summary']['note'])}</p>

<h2>15. Regression &amp; Change-Impact Analysis</h2>
<ul>{diff_rows}</ul>

<h2>16. Quality Verdict &amp; Prioritized Recommendations</h2>
<ul>{rec_rows}</ul>

<h2>17. Appendix: Traceability, Artifacts &amp; Telemetry</h2>
<p>Trace Links: {int(appendix['traceability_links_count'])} |
   Artifacts: {len(appendix['evidence_artifacts'])} |
   LLM Cost USD: {_esc(appendix['llm_cost_usd'])} |
   Audit Chain Valid: <strong>{_esc(appendix['audit_chain_valid'])}</strong> |
   Tip Hash: <code>{_esc(str(appendix['audit_tip_hash'])[:24])}...</code></p>
</body>
</html>"""
