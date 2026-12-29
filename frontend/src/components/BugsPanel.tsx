import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Bug, RefreshCw, SearchCheck, X } from "lucide-react";
import {
  ApiError,
  vtronApi,
  type BugDetailResponse,
  type BugReportResponse,
  type BugStatus,
  type ExecutionRunResponse,
} from "../api/client";
import { BugStatusBadge, CodeChip, PriorityBadge, SeverityBadge } from "./Badges";

interface BugsPanelProps {
  projectId: string;
}

type BugTab = "confirmed" | "suspected" | "pending_retest" | "all";

const BUG_STATUSES: BugStatus[] = [
  "suspected",
  "confirmed",
  "triaged",
  "in_progress",
  "fixed_pending_retest",
  "verified_fixed",
  "reopened",
  "wont_fix",
  "duplicate",
  "rejected_not_a_bug",
];

const CONFIRMED_SET = new Set<BugStatus>(["confirmed", "triaged", "in_progress", "reopened"]);
const RETEST_SET = new Set<BugStatus>(["fixed_pending_retest"]);

export function BugsPanel({ projectId }: BugsPanelProps) {
  const [bugs, setBugs] = useState<BugReportResponse[]>([]);
  const [runs, setRuns] = useState<ExecutionRunResponse[]>([]);
  const [tab, setTab] = useState<BugTab>("confirmed");
  const [severityFilter, setSeverityFilter] = useState("");

  // Detect controls
  const [selectedRunId, setSelectedRunId] = useState("");
  const [runRepro, setRunRepro] = useState(true);
  const [detecting, setDetecting] = useState(false);

  // Detail drawer
  const [activeBug, setActiveBug] = useState<BugDetailResponse | null>(null);
  const [nextStatus, setNextStatus] = useState<BugStatus>("triaged");
  const [statusActor, setStatusActor] = useState("operator");
  const [statusNote, setStatusNote] = useState("");
  const [updatingStatus, setUpdatingStatus] = useState(false);
  const [retesting, setRetesting] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadBugs = useCallback(async () => {
    try {
      const [bugList, runList] = await Promise.all([
        vtronApi.listBugs(projectId, { severity: severityFilter || null }),
        vtronApi.listExecutions(projectId),
      ]);
      setBugs(bugList);
      setRuns(runList);
      if (runList.length > 0 && !selectedRunId) {
        setSelectedRunId(runList[0].id);
      }
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to load bugs."
      );
    }
  }, [projectId, severityFilter, selectedRunId]);

  useEffect(() => {
    void loadBugs();
  }, [loadBugs]);

  async function handleDetect() {
    if (!selectedRunId) {
      setError("Select an execution run first.");
      return;
    }
    setDetecting(true);
    setError(null);
    setNotice(null);
    try {
      const res = await vtronApi.detectBugs(projectId, {
        execution_run_id: selectedRunId,
        run_reproduction: runRepro,
        repro_replay_count: 2,
        run_ai: false,
      });
      setNotice(
        `Evaluated ${res.evaluated_cases} case(s) · created ${res.created_count} bug(s) · deduped ${res.deduplicated_count} · skipped ${res.skipped_non_defect_count}.`
      );
      await loadBugs();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Bug detection failed."
      );
    } finally {
      setDetecting(false);
    }
  }

  async function openBug(bugId: string) {
    setError(null);
    try {
      const detail = await vtronApi.getBugDetail(projectId, bugId);
      setActiveBug(detail);
      setNextStatus(detail.bug_status);
      setStatusNote("");
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to load bug detail."
      );
    }
  }

  async function handleUpdateStatus() {
    if (!activeBug) return;
    if (!statusActor.trim()) {
      setError("Actor is required for bug status transitions.");
      return;
    }
    setUpdatingStatus(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await vtronApi.updateBugStatus(projectId, activeBug.id, {
        to_status: nextStatus,
        actor: statusActor.trim(),
        note: statusNote.trim(),
      });
      setActiveBug(updated);
      setNotice(`${updated.bug_code} transitioned to ${updated.bug_status}.`);
      setStatusNote("");
      await loadBugs();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Status update failed."
      );
    } finally {
      setUpdatingStatus(false);
    }
  }

  async function handleRetest() {
    if (!activeBug) return;
    setRetesting(true);
    setError(null);
    setNotice(null);
    try {
      const res = await vtronApi.retestBug(projectId, activeBug.id, {
        browser_matrix: ["chromium"],
      });
      const detail = await vtronApi.getBugDetail(projectId, activeBug.id);
      setActiveBug(detail);
      setNotice(
        `Retest completed (${res.retest_execution_status}): ${res.previous_bug_status} → ${res.new_bug_status}.`
      );
      await loadBugs();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Retest failed.");
    } finally {
      setRetesting(false);
    }
  }

  const confirmedCount = bugs.filter((b) => CONFIRMED_SET.has(b.bug_status)).length;
  const suspectedCount = bugs.filter((b) => b.bug_status === "suspected").length;
  const pendingRetestCount = bugs.filter((b) => RETEST_SET.has(b.bug_status)).length;

  const visibleBugs = bugs.filter((b) => {
    if (tab === "confirmed") return CONFIRMED_SET.has(b.bug_status);
    if (tab === "suspected") return b.bug_status === "suspected";
    if (tab === "pending_retest") return RETEST_SET.has(b.bug_status);
    return true;
  });

  const confirmWithoutReproWarning =
    activeBug &&
    nextStatus === "confirmed" &&
    activeBug.reproducibility_status !== "reproduced_consistent";

  return (
    <div className="space-y-5">
      {/* Detect Bugs Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/75 px-4 py-3">
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <Bug className="h-4 w-4 text-rose-400" />
          <select
            aria-label="Execution run for bug detection"
            value={selectedRunId}
            onChange={(e) => setSelectedRunId(e.target.value)}
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-200"
          >
            {runs.length === 0 && <option value="">No runs available</option>}
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                {r.run_code} ({r.failed_count} fail)
              </option>
            ))}
          </select>
          <label className="inline-flex items-center gap-1.5 text-slate-300">
            <input
              type="checkbox"
              checked={runRepro}
              onChange={(e) => setRunRepro(e.target.checked)}
            />
            Run N=2 Reproduction
          </label>
        </div>

        <div className="flex items-center gap-2">
          <select
            aria-label="Filter bugs by severity"
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All Severities</option>
            <option value="Critical">Critical</option>
            <option value="High">High</option>
            <option value="Medium">Medium</option>
            <option value="Low">Low</option>
          </select>
          <button
            type="button"
            disabled={detecting || !selectedRunId}
            onClick={() => void handleDetect()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
          >
            <SearchCheck className="h-3.5 w-3.5" />
            {detecting ? "Detecting..." : "Detect Bugs"}
          </button>
        </div>
      </div>

      {/* Segmented Tabs */}
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Bug triage categories">
        {(
          [
            ["confirmed", `Confirmed Defects (${confirmedCount})`],
            ["suspected", `Suspected Issues (${suspectedCount})`],
            ["pending_retest", `Pending Retest (${pendingRetestCount})`],
            ["all", `All / Resolved (${bugs.length})`],
          ] as [BugTab, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            role="tab"
            type="button"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
            className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              tab === key
                ? "border-cyan-500/70 bg-cyan-950/50 text-cyan-200"
                : "border-slate-800 bg-slate-900/70 text-slate-400 hover:text-slate-200"
            }`}
          >
            {label}
          </button>
        ))}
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

      {/* Bugs Table */}
      <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/75">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950/60 text-[11px] uppercase tracking-wider text-slate-400">
              <tr>
                <th className="px-4 py-2.5">Bug ID</th>
                <th className="px-3 py-2.5">Title / Module</th>
                <th className="px-3 py-2.5">Severity</th>
                <th className="px-3 py-2.5">Priority</th>
                <th className="px-3 py-2.5">Repro</th>
                <th className="px-4 py-2.5">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {visibleBugs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-6 py-10 text-center text-slate-500">
                    No bugs in this triage bucket.
                  </td>
                </tr>
              ) : (
                visibleBugs.map((bug) => (
                  <tr
                    key={bug.id}
                    onClick={() => void openBug(bug.id)}
                    className="cursor-pointer hover:bg-slate-800/40"
                  >
                    <td className="px-4 py-3 whitespace-nowrap">
                      <CodeChip code={bug.bug_code} />
                    </td>
                    <td className="px-3 py-3">
                      <div className="font-medium text-slate-100">{bug.title}</div>
                      <div className="mt-0.5 text-[11px] text-slate-400">{bug.module_name}</div>
                    </td>
                    <td className="px-3 py-3">
                      <SeverityBadge severity={bug.severity} />
                    </td>
                    <td className="px-3 py-3">
                      <PriorityBadge priority={bug.priority} />
                    </td>
                    <td className="px-3 py-3 font-mono text-[11px] text-slate-300">
                      {bug.reproducibility_status}
                    </td>
                    <td className="px-4 py-3">
                      <BugStatusBadge status={bug.bug_status} />
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* 17-Field Bug Detail Drawer */}
      {activeBug && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Bug ${activeBug.bug_code}`}
          className="fixed inset-0 z-40 flex justify-end bg-slate-950/75 backdrop-blur-sm"
        >
          <div className="h-full w-full max-w-3xl overflow-y-auto border-l border-slate-700 bg-slate-900 p-6 shadow-2xl space-y-5">
            <div className="flex items-start justify-between gap-4 border-b border-slate-800 pb-4">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <CodeChip code={activeBug.bug_code} />
                  <SeverityBadge severity={activeBug.severity} />
                  <PriorityBadge priority={activeBug.priority} />
                  <BugStatusBadge status={activeBug.bug_status} />
                </div>
                <h2 className="text-lg font-semibold text-slate-100">{activeBug.title}</h2>
              </div>
              <button
                type="button"
                aria-label="Close bug drawer"
                onClick={() => setActiveBug(null)}
                className="text-slate-400 hover:text-slate-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {/* Lifecycle Transition + Retest */}
            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Lifecycle &amp; Retest
                </h3>
                <button
                  type="button"
                  disabled={retesting}
                  onClick={() => void handleRetest()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${retesting ? "animate-spin" : ""}`} />
                  {retesting ? "Retesting..." : "Revalidate Fix (Retest)"}
                </button>
              </div>
              <div className="grid gap-2 sm:grid-cols-3">
                <select
                  aria-label="New bug status"
                  value={nextStatus}
                  onChange={(e) => setNextStatus(e.target.value as BugStatus)}
                  className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                >
                  {BUG_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
                <input
                  value={statusActor}
                  onChange={(e) => setStatusActor(e.target.value)}
                  placeholder="Actor (e.g. operator)"
                  className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                />
                <input
                  value={statusNote}
                  onChange={(e) => setStatusNote(e.target.value)}
                  placeholder="Transition note..."
                  className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              {confirmWithoutReproWarning && (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded-lg border border-amber-500/80 bg-amber-950/50 p-2.5 text-xs text-amber-200"
                >
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                  <span>
                    Warning: this bug has reproducibility status{" "}
                    <code className="font-mono">{activeBug.reproducibility_status}</code> (not{" "}
                    <code className="font-mono">reproduced_consistent</code>). Confirming manually overrides
                    automated reproduction gating.
                  </span>
                </div>
              )}
              <button
                type="button"
                disabled={updatingStatus}
                onClick={() => void handleUpdateStatus()}
                className="rounded-lg border border-indigo-600 bg-indigo-950/70 px-3 py-1.5 text-xs font-semibold text-indigo-200 hover:bg-indigo-900 disabled:opacity-50"
              >
                {updatingStatus ? "Updating..." : "Apply Status Transition"}
              </button>
            </div>

            {/* All 17 Required Bug Fields */}
            <dl className="grid gap-3 text-xs sm:grid-cols-2">
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <dt className="text-[10px] uppercase text-slate-500">1. Bug ID</dt>
                <dd className="mt-0.5 font-mono text-cyan-300">{activeBug.bug_code}</dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <dt className="text-[10px] uppercase text-slate-500">2. Project</dt>
                <dd className="mt-0.5 text-slate-200">{activeBug.project_name}</dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <dt className="text-[10px] uppercase text-slate-500">3. Module</dt>
                <dd className="mt-0.5 text-slate-200">{activeBug.module_name}</dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <dt className="text-[10px] uppercase text-slate-500">4. Reproducibility Status</dt>
                <dd className="mt-0.5 font-mono text-amber-200">
                  {activeBug.reproducibility_status}
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
                <dt className="text-[10px] uppercase text-slate-500">5. Title</dt>
                <dd className="mt-0.5 font-medium text-slate-100">{activeBug.title}</dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
                <dt className="text-[10px] uppercase text-slate-500">6. Description</dt>
                <dd className="mt-0.5 text-slate-300">{activeBug.description}</dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
                <dt className="text-[10px] uppercase text-slate-500">7. Preconditions</dt>
                <dd className="mt-0.5 text-slate-300">{activeBug.preconditions || "None"}</dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
                <dt className="text-[10px] uppercase text-slate-500">8. Steps to Reproduce</dt>
                <dd className="mt-1">
                  <ol className="list-decimal space-y-1 pl-4 text-slate-200">
                    {activeBug.steps_to_reproduce.map((s, i) => (
                      <li key={`repro-${i}`}>{s}</li>
                    ))}
                  </ol>
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <dt className="text-[10px] uppercase text-slate-500">9. Expected Result</dt>
                <dd className="mt-0.5 text-emerald-200">{activeBug.expected_result}</dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <dt className="text-[10px] uppercase text-slate-500">10. Actual Result</dt>
                <dd className="mt-0.5 text-rose-200">{activeBug.actual_result}</dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <dt className="text-[10px] uppercase text-slate-500">11. Severity / 12. Priority</dt>
                <dd className="mt-1 flex items-center gap-2">
                  <SeverityBadge severity={activeBug.severity} />
                  <PriorityBadge priority={activeBug.priority} />
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <dt className="text-[10px] uppercase text-slate-500">13. Bug Status / Class</dt>
                <dd className="mt-1 flex items-center gap-2">
                  <BugStatusBadge status={activeBug.bug_status} />
                  <span className="font-mono text-[10px] text-slate-400">
                    {activeBug.failure_class}
                  </span>
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <dt className="text-[10px] uppercase text-slate-500">14. Environment Snapshot</dt>
                <dd className="mt-1">
                  <pre className="overflow-x-auto font-mono text-[10px] text-slate-300">
                    {JSON.stringify(activeBug.environment_snapshot, null, 2)}
                  </pre>
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <dt className="text-[10px] uppercase text-slate-500">15. Browser Info</dt>
                <dd className="mt-1">
                  <pre className="overflow-x-auto font-mono text-[10px] text-slate-300">
                    {JSON.stringify(activeBug.browser_info, null, 2)}
                  </pre>
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
                <dt className="text-[10px] uppercase text-slate-500">16. Execution Logs Excerpt</dt>
                <dd className="mt-1">
                  <pre className="max-h-40 overflow-auto rounded bg-slate-900 p-2 font-mono text-[11px] text-slate-300">
                    {activeBug.execution_logs_excerpt || "No log excerpt captured."}
                  </pre>
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
                <dt className="text-[10px] uppercase text-slate-500">
                  17. Screenshot Evidence ({activeBug.screenshot_artifact_ids.length})
                </dt>
                <dd className="mt-2 grid gap-3 sm:grid-cols-2">
                  {activeBug.screenshot_artifact_ids.length === 0 ? (
                    <span className="text-slate-500">No screenshots attached.</span>
                  ) : (
                    activeBug.screenshot_artifact_ids.map((artId) => (
                      <img
                        key={artId}
                        src={`/api/projects/${encodeURIComponent(projectId)}/artifacts/${encodeURIComponent(artId)}`}
                        alt={`Evidence screenshot ${artId}`}
                        className="rounded-lg border border-slate-800 bg-slate-950 object-cover"
                      />
                    ))
                  )}
                </dd>
              </div>
            </dl>

            {/* Status History Timeline */}
            <section className="space-y-2 border-t border-slate-800 pt-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Status History ({activeBug.status_history.length})
              </h3>
              {activeBug.status_history.length === 0 ? (
                <p className="text-xs text-slate-500">No status transitions recorded.</p>
              ) : (
                <ul className="space-y-1.5 text-xs">
                  {activeBug.status_history.map((h) => (
                    <li
                      key={h.id}
                      className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px]">
                        <span>
                          <span className="text-slate-400">{h.from_status}</span> →{" "}
                          <span className="text-cyan-300">{h.to_status}</span>
                        </span>
                        <span className="text-slate-500">{h.changed_at}</span>
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-300">
                        by <span className="font-mono text-indigo-300">{h.actor}</span>
                        {h.note ? ` — ${h.note}` : ""}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
