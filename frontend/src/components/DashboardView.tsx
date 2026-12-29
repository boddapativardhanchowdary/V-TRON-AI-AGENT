import {
  AlertTriangle,
  ArrowRight,
  GitCompareArrows,
  Globe,
  KeyRound,
  Plus,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import type { DashboardSummaryResponse, ProjectSummaryResponse } from "../api/client";
import { ConnectionBadge, EnvBadge, InjectionBadge } from "./Badges";
import { SegmentedStatusBar } from "./Charts";

interface DashboardViewProps {
  summary: DashboardSummaryResponse;
  onRefresh: () => void;
  onCreateProject: () => void;
  onCompareProjects: () => void;
  onSelectProject: (project: ProjectSummaryResponse) => void;
}

function KpiCard({
  label,
  value,
  sublabel,
  accent,
  testId,
}: {
  label: string;
  value: string | number;
  sublabel?: string;
  accent?: string;
  testId?: string;
}) {
  return (
    <div
      data-testid={testId}
      className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 transition hover:border-slate-700"
    >
      <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">{label}</div>
      <div className={`mt-1.5 font-mono text-2xl font-semibold tracking-tight ${accent ?? "text-slate-100"}`}>
        {value}
      </div>
      {sublabel && <div className="mt-1 text-xs text-slate-500">{sublabel}</div>}
    </div>
  );
}

export function DashboardView({
  summary,
  onRefresh,
  onCreateProject,
  onCompareProjects,
  onSelectProject,
}: DashboardViewProps) {
  const executedCases =
    summary.passed_test_cases + summary.failed_test_cases + summary.blocked_test_cases;
  const notExecutedCases = Math.max(0, summary.total_test_cases - executedCases);
  const spendToday =
    summary.daily_llm_cap_usd > 0 ? summary.daily_llm_spend_usd : summary.llm_cost_today_usd;
  const spendCap =
    summary.daily_llm_cap_usd > 0 ? summary.daily_llm_cap_usd : summary.daily_cost_cap_usd;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-100">SDET Overview</h1>
          <p className="mt-0.5 text-sm text-slate-400">
            Live database metrics across all registered target applications (Phases 1–10).
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={onCompareProjects}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-200 transition hover:bg-slate-800"
          >
            <GitCompareArrows className="h-4 w-4 text-indigo-300" />
            Compare
          </button>
          <button
            type="button"
            onClick={onRefresh}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-200 transition hover:bg-slate-800"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
          <button
            type="button"
            onClick={onCreateProject}
            className="inline-flex items-center gap-2 rounded-lg bg-cyan-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400"
          >
            <Plus className="h-4 w-4" />
            New Project
          </button>
        </div>
      </div>

      {/* All 14 Live KPIs */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-7">
        <KpiCard
          testId="kpi-total-projects"
          label="Total Projects"
          value={summary.total_projects}
          sublabel={`${summary.connected_projects} connected`}
        />
        <KpiCard
          testId="kpi-active-projects"
          label="Active Projects"
          value={summary.active_projects}
          sublabel={`${summary.prod_environments} prod env`}
          accent="text-cyan-300"
        />
        <KpiCard
          testId="kpi-completed-sessions"
          label="Completed Sessions"
          value={summary.completed_sessions}
          accent="text-emerald-300"
        />
        <KpiCard
          testId="kpi-active-runs"
          label="Active Runs"
          value={summary.active_runs}
          accent={summary.active_runs > 0 ? "text-cyan-300" : "text-slate-100"}
        />
        <KpiCard
          testId="kpi-total-cases"
          label="Total Test Cases"
          value={summary.total_test_cases}
          sublabel={`${notExecutedCases} not executed`}
        />
        <KpiCard
          testId="kpi-passed-cases"
          label="Passed Cases"
          value={summary.passed_test_cases}
          accent="text-emerald-300"
        />
        <KpiCard
          testId="kpi-failed-cases"
          label="Failed Cases"
          value={summary.failed_test_cases}
          accent={summary.failed_test_cases > 0 ? "text-rose-300" : "text-slate-100"}
        />
        <KpiCard
          testId="kpi-blocked-cases"
          label="Blocked Cases"
          value={summary.blocked_test_cases}
          accent={summary.blocked_test_cases > 0 ? "text-amber-300" : "text-slate-100"}
        />
        <KpiCard
          testId="kpi-total-bugs"
          label="Total Bugs"
          value={summary.total_bugs}
          accent={summary.total_bugs > 0 ? "text-amber-200" : "text-slate-100"}
        />
        <KpiCard
          testId="kpi-critical-bugs"
          label="Critical Bugs"
          value={summary.critical_bugs}
          accent={summary.critical_bugs > 0 ? "text-rose-300" : "text-slate-100"}
        />
        <KpiCard
          testId="kpi-testing-coverage"
          label="Testing Coverage"
          value={`${summary.testing_coverage_pct.toFixed(1)}%`}
          accent={
            summary.testing_coverage_pct >= 80
              ? "text-emerald-300"
              : summary.testing_coverage_pct >= 50
              ? "text-amber-300"
              : "text-slate-200"
          }
        />
        <KpiCard
          testId="kpi-llm-spend"
          label="Daily LLM Spend"
          value={`$${spendToday.toFixed(4)}`}
          sublabel={`Cap $${spendCap.toFixed(2)} · ${summary.llm_mode}`}
          accent="text-indigo-200"
        />
        <KpiCard
          testId="kpi-pending-approvals"
          label="Pending Approvals"
          value={summary.pending_approvals_count}
          sublabel={summary.pending_approvals_count > 0 ? "HITL review required" : "Clear"}
          accent={summary.pending_approvals_count > 0 ? "text-amber-300" : "text-emerald-300"}
        />
        <KpiCard
          testId="kpi-audit-events"
          label="Audit Events"
          value={summary.audit_events_count}
          sublabel={summary.audit_chain_valid ? "Hash chain valid" : "INTEGRITY ERROR"}
          accent={summary.audit_chain_valid ? "text-cyan-300" : "text-rose-400"}
        />
      </div>

      {/* Coverage & Execution Status Visual Summary */}
      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
              Execution Status &amp; Coverage Distribution
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Auth required: {summary.auth_required_projects} · Failed probes: {summary.failed_projects} ·
              Injection flagged: {summary.injection_flagged_projects}
            </p>
          </div>
          <span className="font-mono text-sm font-semibold text-cyan-300">
            {summary.testing_coverage_pct.toFixed(1)}% covered
          </span>
        </div>
        <SegmentedStatusBar
          passed={summary.passed_test_cases}
          failed={summary.failed_test_cases}
          blocked={summary.blocked_test_cases}
          notExecuted={notExecutedCases}
          height={14}
        />
      </section>

      {/* Registered Projects Table */}
      <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/70">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-5 py-4">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Registered Projects ({summary.projects.length})
          </h2>
          {summary.injection_flagged_projects > 0 && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-orange-600/60 bg-orange-950/70 px-2.5 py-0.5 text-xs text-orange-200">
              <AlertTriangle className="h-3.5 w-3.5" />
              {summary.injection_flagged_projects} flagged for prompt injection
            </span>
          )}
        </div>

        {summary.projects.length === 0 ? (
          <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
            <div className="flex h-12 w-12 items-center justify-center rounded-xl border border-slate-700 bg-slate-800/80 text-slate-400">
              <Globe className="h-6 w-6" />
            </div>
            <h3 className="mt-4 text-base font-medium text-slate-200">No projects registered yet</h3>
            <p className="mt-1 max-w-md text-sm text-slate-400">
              Register an authorized web application URL to run SSRF-validated probing, autonomous exploration,
              AI test planning, execution, bug verification, and 17-section reporting.
            </p>
            <button
              type="button"
              onClick={onCreateProject}
              className="mt-5 inline-flex items-center gap-2 rounded-lg bg-cyan-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400"
            >
              <Plus className="h-4 w-4" />
              Register First Project
            </button>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 bg-slate-950/50 text-[11px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-5 py-3">Project</th>
                  <th className="px-4 py-3">Env</th>
                  <th className="px-4 py-3">Connection</th>
                  <th className="px-4 py-3">Creds</th>
                  <th className="px-4 py-3">Budget Cap</th>
                  <th className="px-5 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80">
                {summary.projects.map((proj) => (
                  <tr
                    key={proj.id}
                    className="transition hover:bg-slate-800/40"
                  >
                    <td className="px-5 py-3.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium text-slate-100">{proj.name}</span>
                        {proj.injection_suspect && <InjectionBadge />}
                      </div>
                      <div className="mt-0.5 max-w-md truncate font-mono text-xs text-slate-400">
                        {proj.primary_base_url ?? "No primary URL"}
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <EnvBadge envType={proj.primary_env_type} />
                    </td>
                    <td className="px-4 py-3.5">
                      <ConnectionBadge status={proj.connection_status} />
                    </td>
                    <td className="px-4 py-3.5">
                      <span className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800/80 px-2 py-0.5 font-mono text-xs text-slate-300">
                        <KeyRound className="h-3 w-3 text-cyan-400" />
                        {proj.credentials_count}
                      </span>
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-300">
                      ${proj.max_run_cost_usd.toFixed(2)}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <button
                        type="button"
                        onClick={() => onSelectProject(proj)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-cyan-300 transition hover:border-cyan-500/60 hover:bg-slate-800"
                      >
                        Open
                        <ArrowRight className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="flex items-center gap-2 text-xs text-slate-500">
        <ShieldCheck className="h-3.5 w-3.5 text-emerald-500" />
        All metrics are queried live from local SQLite (`audit_events` hash chain verified).
      </div>
    </div>
  );
}
