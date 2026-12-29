import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Download,
  FileBarChart2,
  FileSpreadsheet,
  FileText,
  Sparkles,
} from "lucide-react";
import {
  ApiError,
  vtronApi,
  type ExecutionRunResponse,
  type ReportArtifactDetailResponse,
  type ReportArtifactSummaryResponse,
} from "../api/client";
import { CodeChip, ReadinessBadge } from "./Badges";
import { ScoreGauge, SegmentedStatusBar, SeverityBarChart } from "./Charts";

interface ReportsPanelProps {
  projectId: string;
}

const REPORT_SECTIONS: { key: string; num: number; title: string }[] = [
  { key: "s01_cover_metadata", num: 1, title: "Cover Page & Document Metadata" },
  { key: "s02_executive_summary", num: 2, title: "Executive Summary" },
  { key: "s03_scope_and_policy", num: 3, title: "Scope, Objectives & Authorized Policy" },
  { key: "s04_app_overview", num: 4, title: "Application Overview & Architecture" },
  { key: "s05_modules_workflows", num: 5, title: "Module & Workflow Inventory" },
  { key: "s06_test_strategy", num: 6, title: "Test Strategy & 12-Capability Matrix" },
  { key: "s07_execution_summary", num: 7, title: "Execution Summary & KPI Metrics" },
  { key: "s08_coverage_analysis", num: 8, title: "Coverage Analysis" },
  { key: "s09_detailed_test_cases", num: 9, title: "Detailed Test Case Results (12 Fields)" },
  { key: "s10_failure_classification", num: 10, title: "Failure Classification (6-Class Taxonomy)" },
  { key: "s11_defect_summary", num: 11, title: "Defect Summary & Severity Distribution" },
  { key: "s12_detailed_bugs", num: 12, title: "Detailed Bug Reports (17 Fields)" },
  { key: "s13_cross_browser_ui", num: 13, title: "Cross-Browser, UI & Usability Findings" },
  { key: "s14_api_and_db_summary", num: 14, title: "API & Database Validation Summary" },
  { key: "s15_regression_analysis", num: 15, title: "Regression & Change-Impact Analysis" },
  { key: "s16_quality_verdict", num: 16, title: "Quality Assessment, Verdict & Recommendations" },
  { key: "s17_appendix_telemetry", num: 17, title: "Appendix: Traceability, Artifacts & Telemetry" },
];

function extractNumeric(obj: Record<string, unknown> | undefined, keys: string[]): number {
  if (!obj) return 0;
  for (const k of keys) {
    const val = obj[k];
    if (typeof val === "number" && Number.isFinite(val)) return val;
  }
  return 0;
}

function extractSeverityTotal(val: unknown): number {
  if (typeof val === "number" && Number.isFinite(val)) return val;
  if (typeof val === "object" && val !== null) {
    const rec = val as Record<string, unknown>;
    return (
      extractNumeric(rec, ["confirmed"]) +
      extractNumeric(rec, ["suspected"]) +
      extractNumeric(rec, ["other"])
    );
  }
  return 0;
}

function renderSafeValue(value: unknown, depth = 0): React.ReactNode {
  if (value === null || value === undefined) {
    return <span className="text-slate-500">—</span>;
  }
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return <span className="break-words text-slate-200">{String(value)}</span>;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-slate-500">None</span>;
    if (depth > 2) {
      return (
        <pre className="overflow-x-auto rounded bg-slate-950 p-2 font-mono text-[10px] text-slate-300">
          {JSON.stringify(value, null, 2)}
        </pre>
      );
    }
    return (
      <ul className="list-disc space-y-1 pl-4 text-slate-200">
        {value.map((item, idx) => (
          <li key={`arr-${depth}-${idx}`}>{renderSafeValue(item, depth + 1)}</li>
        ))}
      </ul>
    );
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return <span className="text-slate-500">Empty</span>;
    if (depth > 2) {
      return (
        <pre className="overflow-x-auto rounded bg-slate-950 p-2 font-mono text-[10px] text-slate-300">
          {JSON.stringify(value, null, 2)}
        </pre>
      );
    }
    return (
      <dl className="grid gap-1.5 sm:grid-cols-2">
        {entries.map(([k, v]) => (
          <div key={`obj-${depth}-${k}`} className="rounded border border-slate-800/80 bg-slate-950/60 px-2.5 py-1.5">
            <dt className="font-mono text-[10px] uppercase text-slate-500">{k.replace(/_/g, " ")}</dt>
            <dd className="mt-0.5 text-xs">{renderSafeValue(v, depth + 1)}</dd>
          </div>
        ))}
      </dl>
    );
  }
  return <span>{String(value)}</span>;
}

export function ReportsPanel({ projectId }: ReportsPanelProps) {
  const [reports, setReports] = useState<ReportArtifactSummaryResponse[]>([]);
  const [runs, setRuns] = useState<ExecutionRunResponse[]>([]);
  const [selectedReport, setSelectedReport] = useState<ReportArtifactDetailResponse | null>(null);

  const [execRunId, setExecRunId] = useState("");
  const [title, setTitle] = useState("");
  const [includePdf, setIncludePdf] = useState(true);
  const [includeXlsx, setIncludeXlsx] = useState(true);
  const [runAiNarrative, setRunAiNarrative] = useState(false);

  const [generating, setGenerating] = useState(false);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadArchive = useCallback(async () => {
    try {
      const [rptList, runList] = await Promise.all([
        vtronApi.listReports(projectId),
        vtronApi.listExecutions(projectId),
      ]);
      setReports(rptList);
      setRuns(runList);
      if (runList.length > 0 && !execRunId) {
        setExecRunId(runList[0].id);
      }
      if (rptList.length > 0 && !selectedReport) {
        const detail = await vtronApi.getReport(projectId, rptList[0].id);
        setSelectedReport(detail);
      }
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to load reports."
      );
    }
  }, [projectId, execRunId, selectedReport]);

  useEffect(() => {
    void loadArchive();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  async function handleSelectReport(id: string) {
    setError(null);
    try {
      const detail = await vtronApi.getReport(projectId, id);
      setSelectedReport(detail);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to load report."
      );
    }
  }

  async function handleGenerate() {
    setGenerating(true);
    setError(null);
    setNotice(null);
    try {
      const detail = await vtronApi.generateReport(projectId, {
        execution_run_id: execRunId || null,
        title: title.trim() || null,
        include_pdf: includePdf,
        include_xlsx: includeXlsx,
        run_ai_narrative: runAiNarrative,
      });
      setSelectedReport(detail);
      setTitle("");
      setNotice(`Generated 17-section report ${detail.report_code}.`);
      const list = await vtronApi.listReports(projectId);
      setReports(list);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Report generation failed."
      );
    } finally {
      setGenerating(false);
    }
  }

  async function handleDownload(kind: "pdf" | "xlsx") {
    if (!selectedReport) return;
    setDownloading(kind);
    setError(null);
    try {
      const filename =
        kind === "pdf"
          ? await vtronApi.downloadReportPdf(projectId, selectedReport.id, selectedReport.report_code)
          : await vtronApi.downloadReportXlsx(projectId, selectedReport.id, selectedReport.report_code);
      setNotice(`Downloaded ${filename}`);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : `Failed to download ${kind}.`
      );
    } finally {
      setDownloading(null);
    }
  }

  const bundle = (selectedReport?.report_bundle ?? {}) as Record<string, unknown>;
  const sectionsRoot =
    typeof bundle.sections === "object" && bundle.sections !== null
      ? (bundle.sections as Record<string, unknown>)
      : bundle;

  const execMetrics = (
    sectionsRoot.s07_execution_summary ??
    sectionsRoot.passed_failed_blocked_summary ??
    sectionsRoot.execution_metrics ??
    bundle.s07_execution_summary ??
    {}
  ) as Record<string, unknown>;
  const passed = extractNumeric(execMetrics, ["passed_count", "passed"]);
  const failed = extractNumeric(execMetrics, ["failed_count", "failed"]);
  const blocked = extractNumeric(execMetrics, ["blocked_count", "blocked"]);
  const notExecuted = extractNumeric(execMetrics, ["not_executed_count", "not_executed"]);

  const defectSection = (sectionsRoot.s11_defect_summary ?? bundle.s11_defect_summary ?? {}) as Record<
    string,
    unknown
  >;
  const sevMetrics = (
    defectSection.severity_distribution ??
    sectionsRoot.severity_breakdown ??
    bundle.severity_breakdown ??
    {}
  ) as Record<string, unknown>;
  const sevCounts = {
    Critical: extractSeverityTotal(sevMetrics.Critical ?? sevMetrics.critical),
    High: extractSeverityTotal(sevMetrics.High ?? sevMetrics.high),
    Medium: extractSeverityTotal(sevMetrics.Medium ?? sevMetrics.medium),
    Low: extractSeverityTotal(sevMetrics.Low ?? sevMetrics.low),
  };

  return (
    <div className="space-y-6">
      {/* Generate Report Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/75 px-4 py-3.5">
        <div className="flex flex-wrap items-center gap-2.5 text-xs">
          <FileBarChart2 className="h-4 w-4 text-cyan-400" />
          <select
            aria-label="Execution run for report"
            value={execRunId}
            onChange={(e) => setExecRunId(e.target.value)}
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-200"
          >
            <option value="">Latest project state</option>
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                {r.run_code}
              </option>
            ))}
          </select>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Custom report title..."
            className="w-48 rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
          />
          <label className="inline-flex items-center gap-1 text-slate-300">
            <input type="checkbox" checked={includePdf} onChange={(e) => setIncludePdf(e.target.checked)} />
            PDF
          </label>
          <label className="inline-flex items-center gap-1 text-slate-300">
            <input type="checkbox" checked={includeXlsx} onChange={(e) => setIncludeXlsx(e.target.checked)} />
            XLSX
          </label>
          <label className="inline-flex items-center gap-1 text-slate-300">
            <input
              type="checkbox"
              checked={runAiNarrative}
              onChange={(e) => setRunAiNarrative(e.target.checked)}
            />
            AI narrative
          </label>
        </div>

        <button
          type="button"
          disabled={generating}
          onClick={() => void handleGenerate()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
        >
          <Sparkles className="h-3.5 w-3.5" />
          {generating ? "Generating..." : "Generate 17-Section Report"}
        </button>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-700/70 bg-rose-950/60 px-4 py-2.5 text-sm text-rose-200">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-lg border border-emerald-700/60 bg-emerald-950/50 px-4 py-2.5 text-sm text-emerald-200">
          {notice}
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[260px_1fr]">
        {/* Historical Archive */}
        <aside className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 space-y-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Report Archive ({reports.length})
          </h2>
          {reports.length === 0 ? (
            <p className="py-4 text-xs text-slate-500">No reports generated yet.</p>
          ) : (
            <div className="space-y-2">
              {reports.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => void handleSelectReport(r.id)}
                  className={`w-full rounded-xl border p-3 text-left transition ${
                    selectedReport?.id === r.id
                      ? "border-cyan-500/80 bg-cyan-950/30"
                      : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <CodeChip code={r.report_code} />
                    <span className="font-mono text-xs font-bold text-slate-100">
                      {r.score_0_100}
                    </span>
                  </div>
                  <div className="mt-1 truncate text-xs text-slate-300">{r.title}</div>
                  <div className="mt-1 text-[10px] text-slate-500">{r.readiness_verdict}</div>
                </button>
              ))}
            </div>
          )}
        </aside>

        {/* Interactive 17-Section Viewer */}
        <section className="space-y-5">
          {!selectedReport ? (
            <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/50 px-6 py-16 text-center text-sm text-slate-400">
              Generate or select a report to inspect all 17 structured QA sections and export PDF / Excel.
            </div>
          ) : (
            <>
              {/* Score Header & Export Buttons */}
              <div className="flex flex-wrap items-center justify-between gap-5 rounded-2xl border border-slate-800 bg-slate-900/80 p-6">
                <div className="flex items-center gap-5">
                  <ScoreGauge score={selectedReport.score_0_100} />
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <CodeChip code={selectedReport.report_code} />
                      <ReadinessBadge verdict={selectedReport.readiness_verdict} />
                      {selectedReport.metrics_source_verified && (
                        <span
                          data-testid="metrics-source-verified"
                          className="inline-flex items-center gap-1 rounded-full border border-emerald-700/70 bg-emerald-950/60 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          metrics_source_verified
                        </span>
                      )}
                    </div>
                    <h2 className="text-xl font-semibold text-slate-100">{selectedReport.title}</h2>
                    <div className="font-mono text-[11px] text-slate-500">
                      by {selectedReport.generated_by} · {selectedReport.created_at}
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2.5">
                  <button
                    type="button"
                    disabled={!selectedReport.has_pdf || downloading !== null}
                    onClick={() => void handleDownload("pdf")}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-rose-700/70 bg-rose-950/50 px-3.5 py-2 text-xs font-semibold text-rose-200 hover:bg-rose-900/60 disabled:opacity-40"
                  >
                    <FileText className="h-4 w-4" />
                    <Download className="h-3 w-3" />
                    {downloading === "pdf" ? "Downloading..." : "Download PDF"}
                  </button>
                  <button
                    type="button"
                    disabled={!selectedReport.has_xlsx || downloading !== null}
                    onClick={() => void handleDownload("xlsx")}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-700/70 bg-emerald-950/50 px-3.5 py-2 text-xs font-semibold text-emerald-200 hover:bg-emerald-900/60 disabled:opacity-40"
                  >
                    <FileSpreadsheet className="h-4 w-4" />
                    <Download className="h-3 w-3" />
                    {downloading === "xlsx" ? "Downloading..." : "Download Excel (.xlsx)"}
                  </button>
                </div>
              </div>

              {/* Charts */}
              <div className="grid gap-4 md:grid-cols-2">
                <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Execution Outcome Breakdown
                  </h3>
                  <SegmentedStatusBar
                    passed={passed}
                    failed={failed}
                    blocked={blocked}
                    notExecuted={notExecuted}
                    height={14}
                  />
                </div>
                <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Bug Severity Distribution
                  </h3>
                  <SeverityBarChart counts={sevCounts} />
                </div>
              </div>

              {/* All 17 Structured Sections rendered safely as escaped React JSX */}
              <div className="space-y-3">
                {REPORT_SECTIONS.map((sec) => {
                  const sectionData =
                    sectionsRoot[sec.key] ??
                    bundle[sec.key] ??
                    (sec.key === "s16_quality_verdict"
                      ? {
                          score_0_100: selectedReport.score_0_100,
                          readiness_verdict: selectedReport.readiness_verdict,
                          metrics_source_verified: selectedReport.metrics_source_verified,
                        }
                      : undefined);
                  return (
                    <article
                      key={sec.key}
                      data-testid={`report-section-${sec.num}`}
                      className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-2"
                    >
                      <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-200">
                        <span className="inline-flex h-5 w-5 items-center justify-center rounded bg-slate-800 font-mono text-[10px] text-cyan-300">
                          {sec.num}
                        </span>
                        {sec.title}
                      </h3>
                      <div className="text-xs">{renderSafeValue(sectionData)}</div>
                    </article>
                  );
                })}
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
