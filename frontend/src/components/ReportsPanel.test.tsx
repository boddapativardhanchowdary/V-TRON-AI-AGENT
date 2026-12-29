import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { vtronApi, type ReportArtifactDetailResponse } from "../api/client";
import { ReportsPanel } from "./ReportsPanel";

const REPORT_DETAIL: ReportArtifactDetailResponse = {
  id: "rpt-1",
  project_id: "11111111-1111-4111-8111-111111111111",
  execution_run_id: "run-1",
  report_code: "RPT-0001",
  title: "Release QA Report",
  readiness_verdict: "ready_with_risks",
  score_0_100: 78,
  metrics_source_verified: true,
  has_pdf: true,
  has_xlsx: true,
  pdf_sha256: "abc",
  xlsx_sha256: "def",
  generated_by: "operator",
  created_at: "2026-12-29T12:00:00Z",
  html_preview: "<script>window.__xss=true</script>",
  report_bundle: {
    metrics_source_verified: true,
    sections_completed: 17,
    s01_cover_metadata: {
      report_code: "RPT-0001",
      title: "Release QA Report",
      project_name: "Demo Shop",
    },
    s02_executive_summary: {
      summary: "<img src=x onerror=alert(1)> safe text",
      readiness_verdict: "ready_with_risks",
      score_0_100: 78,
    },
    s07_execution_summary: {
      passed_count: 10,
      failed_count: 2,
      blocked_count: 1,
      not_executed_count: 3,
    },
    s11_defect_summary: {
      total_bugs: 2,
      severity_distribution: {
        Critical: { confirmed: 0, suspected: 0, other: 0 },
        High: { confirmed: 1, suspected: 0, other: 0 },
        Medium: { confirmed: 0, suspected: 1, other: 0 },
        Low: { confirmed: 0, suspected: 0, other: 0 },
      },
    },
    s16_quality_verdict: {
      readiness_verdict: "ready_with_risks",
      score_0_100: 78,
      rationale: "Review open High defect.",
    },
  },
};

describe("ReportsPanel 17-section viewer & safe downloads", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders all 17 sections safely without HTML injection and triggers blob PDF/XLSX downloads", async () => {
    vi.spyOn(vtronApi, "listReports").mockResolvedValue([REPORT_DETAIL]);
    vi.spyOn(vtronApi, "listExecutions").mockResolvedValue([]);
    vi.spyOn(vtronApi, "getReport").mockResolvedValue(REPORT_DETAIL);
    const pdfSpy = vi.spyOn(vtronApi, "downloadReportPdf").mockResolvedValue("RPT-0001.pdf");
    const xlsxSpy = vi.spyOn(vtronApi, "downloadReportXlsx").mockResolvedValue("RPT-0001.xlsx");

    const user = userEvent.setup();
    render(<ReportsPanel projectId={REPORT_DETAIL.project_id} />);

    await waitFor(() => {
      expect(screen.getByTestId("metrics-source-verified")).toBeInTheDocument();
      expect(screen.getByTestId("report-section-1")).toBeInTheDocument();
      expect(screen.getByTestId("report-section-17")).toBeInTheDocument();
    });

    // XSS payload must appear strictly as escaped text, never injected <img>
    expect(screen.getByText(/<img src=x onerror=alert\(1\)> safe text/)).toBeInTheDocument();
    expect(document.querySelector("img[src='x']")).toBeNull();

    await user.click(screen.getByRole("button", { name: /Download PDF/i }));
    await user.click(screen.getByRole("button", { name: /Download Excel/i }));
    expect(pdfSpy).toHaveBeenCalledWith(REPORT_DETAIL.project_id, "rpt-1", "RPT-0001");
    expect(xlsxSpy).toHaveBeenCalledWith(REPORT_DETAIL.project_id, "rpt-1", "RPT-0001");
  });
});
