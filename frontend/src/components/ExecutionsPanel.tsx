import { useCallback, useEffect, useState } from "react";
import {
  Camera,
  CheckCircle2,
  Pause,
  Play,
  Radio,
  ShieldAlert,
  Square,
  X,
  XCircle,
} from "lucide-react";
import {
  ApiError,
  vtronApi,
  type ApprovalRequestResponse,
  type BrowserEngine,
  type ExecutionDetailResponse,
  type ExecutionRunResponse,
  type ExecutionRunType,
} from "../api/client";
import { useProjectStream, type SseLiveEvent } from "../api/useProjectStream";
import {
  CodeChip,
  ExecutionStatusBadge,
  FailureClassBadge,
  RunStatusBadge,
} from "./Badges";
import { SegmentedStatusBar } from "./Charts";

interface ExecutionsPanelProps {
  projectId: string;
}

const BROWSER_OPTIONS: BrowserEngine[] = ["chromium", "firefox", "webkit"];

export function ExecutionsPanel({ projectId }: ExecutionsPanelProps) {
  const [runs, setRuns] = useState<ExecutionRunResponse[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ExecutionDetailResponse | null>(null);
  const [approvals, setApprovals] = useState<ApprovalRequestResponse[]>([]);

  // Launch controls
  const [browsers, setBrowsers] = useState<BrowserEngine[]>(["chromium"]);
  const [runType, setRunType] = useState<ExecutionRunType>("full");
  const [reproCount, setReproCount] = useState(2);
  const [runAsync, setRunAsync] = useState(true);
  const [starting, setStarting] = useState(false);
  const [acting, setActing] = useState(false);

  // HITL approval controls
  const [decidedBy, setDecidedBy] = useState("operator");
  const [lastTokenNotice, setLastTokenNotice] = useState<string | null>(null);

  // Screenshot drawer
  const [shotArtifactId, setShotArtifactId] = useState<string | null>(null);

  // Live SSE state
  const [liveStatusNote, setLiveStatusNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadRunsAndApprovals = useCallback(async () => {
    try {
      const [runList, approvalList] = await Promise.all([
        vtronApi.listExecutions(projectId),
        vtronApi.listApprovals(projectId, "pending"),
      ]);
      setRuns(runList);
      setApprovals(approvalList);
      if (runList.length > 0) {
        setSelectedRunId((prev) =>
          prev && runList.some((r) => r.id === prev) ? prev : runList[0].id
        );
      }
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to load executions."
      );
    }
  }, [projectId]);

  const loadDetail = useCallback(
    async (runId: string) => {
      try {
        const res = await vtronApi.getExecution(projectId, runId);
        setDetail(res);
      } catch {
        // non-blocking
      }
    },
    [projectId]
  );

  useEffect(() => {
    void loadRunsAndApprovals();
  }, [loadRunsAndApprovals]);

  useEffect(() => {
    if (selectedRunId) {
      void loadDetail(selectedRunId);
    }
  }, [selectedRunId, loadDetail]);

  const isRunActive =
    detail?.status === "queued" ||
    detail?.status === "running" ||
    detail?.status === "paused" ||
    detail?.status === "paused_approval";

  const handleSseEvent = useCallback(
    (ev: SseLiveEvent) => {
      if (
        ev.event_type === "step.started" ||
        ev.event_type === "step.completed" ||
        ev.event_type === "run.status" ||
        ev.event_type === "metrics.updated"
      ) {
        const msg =
          typeof ev.payload.message === "string"
            ? ev.payload.message
            : typeof ev.payload.action_name === "string"
            ? `${ev.event_type}: ${ev.payload.action_name}`
            : ev.event_type;
        setLiveStatusNote(msg);
        if (ev.execution_run_id) {
          void loadDetail(ev.execution_run_id);
        } else if (selectedRunId) {
          void loadDetail(selectedRunId);
        }
        void loadRunsAndApprovals();
      } else if (ev.event_type === "approval.requested") {
        void loadRunsAndApprovals();
      }
    },
    [loadDetail, loadRunsAndApprovals, selectedRunId]
  );

  const { connectionState } = useProjectStream({
    projectId,
    enabled: Boolean(isRunActive),
    onEvent: handleSseEvent,
  });

  function toggleBrowser(browser: BrowserEngine) {
    setBrowsers((prev) =>
      prev.includes(browser) ? prev.filter((b) => b !== browser) : [...prev, browser]
    );
  }

  async function handleStartRun() {
    setStarting(true);
    setError(null);
    setNotice(null);
    try {
      const created = await vtronApi.startExecution(projectId, {
        run_type: runType,
        browser_matrix: browsers.length > 0 ? browsers : ["chromium"],
        suite_config: {
          persist_session_state: "none",
          repro_replay_count: reproCount,
        },
        max_steps_per_test: 25,
        max_retries_per_step: 2,
        run_async: runAsync,
      });
      setDetail(created);
      setSelectedRunId(created.id);
      setNotice(`Started execution run ${created.run_code} (${created.status}).`);
      await loadRunsAndApprovals();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? `${err.errorCode}: ${err.message}${err.suggestedNextAction ? ` — ${err.suggestedNextAction}` : ""}`
          : "Execution failed to start."
      );
    } finally {
      setStarting(false);
    }
  }

  async function handleControl(action: "pause" | "resume" | "cancel") {
    if (!detail) return;
    setActing(true);
    setError(null);
    try {
      if (action === "pause") await vtronApi.pauseExecution(projectId, detail.id);
      if (action === "resume") await vtronApi.resumeExecution(projectId, detail.id);
      if (action === "cancel") await vtronApi.cancelExecution(projectId, detail.id);
      await loadDetail(detail.id);
      await loadRunsAndApprovals();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : `Failed to ${action} run.`
      );
    } finally {
      setActing(false);
    }
  }

  async function handleDecideApproval(reqId: string, decision: "approved" | "denied") {
    const actor = decidedBy.trim();
    if (!actor || actor.toLowerCase().startsWith("agent:")) {
      setError("HITL approval requires a human operator name (cannot start with 'agent:').");
      return;
    }
    setError(null);
    setLastTokenNotice(null);
    try {
      const res = await vtronApi.decideApproval(projectId, reqId, {
        decision,
        decided_by: actor,
      });
      setNotice(`Approval request ${decision} by ${actor}.`);
      if (res.single_use_token) {
        setLastTokenNotice(
          `Single-use execution token issued (display once): ${res.single_use_token}`
        );
      }
      await loadRunsAndApprovals();
      if (selectedRunId) await loadDetail(selectedRunId);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Approval decision failed."
      );
    }
  }

  const completedCases =
    (detail?.passed_count ?? 0) + (detail?.failed_count ?? 0) + (detail?.blocked_count ?? 0);
  const progressPct =
    detail && detail.total_cases > 0
      ? Math.min(100, Math.round((completedCases / detail.total_cases) * 100))
      : 0;

  return (
    <div className="space-y-6">
      {/* Start Execution Controls */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-800 bg-slate-900/75 px-4 py-3.5">
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <div className="flex items-center gap-2 text-slate-200">
            {BROWSER_OPTIONS.map((b) => (
              <label key={b} className="inline-flex items-center gap-1 capitalize">
                <input
                  type="checkbox"
                  checked={browsers.includes(b)}
                  onChange={() => toggleBrowser(b)}
                />
                {b}
              </label>
            ))}
          </div>
          <select
            aria-label="Execution run type"
            value={runType}
            onChange={(e) => setRunType(e.target.value as ExecutionRunType)}
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
          >
            <option value="full">full (all approved)</option>
            <option value="selected">selected</option>
            <option value="regression">regression</option>
          </select>
          <label className="inline-flex items-center gap-1 text-slate-400">
            Repro N
            <input
              type="number"
              min={1}
              max={5}
              value={reproCount}
              onChange={(e) => setReproCount(Number(e.target.value) || 2)}
              className="w-12 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 font-mono text-slate-100"
            />
          </label>
          <label className="inline-flex items-center gap-1.5 text-slate-300">
            <input
              type="checkbox"
              checked={runAsync}
              onChange={(e) => setRunAsync(e.target.checked)}
            />
            Async SSE
          </label>
        </div>

        <button
          type="button"
          disabled={starting}
          onClick={() => void handleStartRun()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-60"
        >
          <Play className="h-3.5 w-3.5" />
          {starting ? "Starting..." : "Run Approved Cases"}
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
      {lastTokenNotice && (
        <div className="rounded-lg border border-amber-500/80 bg-amber-950/50 px-4 py-2.5 font-mono text-xs text-amber-100 break-all">
          {lastTokenNotice}
        </div>
      )}

      {/* Pending HITL Approvals */}
      {approvals.length > 0 && (
        <section className="rounded-2xl border border-amber-500/80 bg-amber-950/25 p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-amber-200">
              <ShieldAlert className="h-5 w-5" />
              <h2 className="text-sm font-semibold uppercase tracking-wider">
                Pending HITL Approvals ({approvals.length})
              </h2>
            </div>
            <label className="inline-flex items-center gap-2 text-xs text-amber-100">
              Operator:
              <input
                aria-label="Approval decided by"
                value={decidedBy}
                onChange={(e) => setDecidedBy(e.target.value)}
                className="w-32 rounded border border-amber-600/60 bg-slate-950 px-2 py-1 font-mono text-xs text-slate-100"
              />
            </label>
          </div>
          <div className="space-y-2.5">
            {approvals.map((req) => (
              <div
                key={req.id}
                className="flex flex-wrap items-start justify-between gap-4 rounded-xl border border-amber-700/60 bg-slate-950/70 p-4"
              >
                <div className="space-y-1 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded border border-amber-600/70 bg-amber-950 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">
                      {req.request_type}
                    </span>
                    <span className="font-semibold text-slate-100">{req.summary}</span>
                  </div>
                  <div className="text-slate-400">Risk: {req.risk_reason}</div>
                  <div className="font-mono text-[10px] text-slate-500">
                    requested_by={req.requested_by_agent} · expires={req.expires_at}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleDecideApproval(req.id, "approved")}
                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Approve
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDecideApproval(req.id, "denied")}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-700 bg-rose-950/80 px-3 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-900"
                  >
                    <XCircle className="h-3.5 w-3.5" />
                    Deny
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Run History + Live Monitor */}
      <div className="grid gap-5 lg:grid-cols-[290px_1fr]">
        <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 space-y-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Execution History ({runs.length})
          </h2>
          {runs.length === 0 ? (
            <p className="py-4 text-xs text-slate-500">No executions yet.</p>
          ) : (
            <div className="space-y-2 max-h-[520px] overflow-y-auto pr-1">
              {runs.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => setSelectedRunId(r.id)}
                  className={`w-full rounded-xl border p-3 text-left transition ${
                    r.id === selectedRunId
                      ? "border-cyan-500/80 bg-cyan-950/30"
                      : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <CodeChip code={r.run_code} />
                    <RunStatusBadge status={r.status} />
                  </div>
                  <div className="mt-2 flex items-center gap-2 font-mono text-[11px]">
                    <span className="text-emerald-300">{r.passed_count}P</span>
                    <span className="text-rose-300">{r.failed_count}F</span>
                    <span className="text-amber-300">{r.blocked_count}B</span>
                    <span className="text-slate-500">of {r.total_cases}</span>
                  </div>
                  <div className="mt-1 text-[10px] text-slate-500">
                    {r.run_type} · {r.browser_matrix.join(", ")}
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>

        <section className="space-y-4">
          {!detail ? (
            <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/50 px-6 py-12 text-center text-sm text-slate-400">
              Select an execution run or click &quot;Run Approved Cases&quot; to begin live monitoring.
            </div>
          ) : (
            <>
              {/* Active Run Monitor */}
              <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <CodeChip code={detail.run_code} />
                    <RunStatusBadge status={detail.status} />
                    <span className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10px] text-slate-400">
                      <Radio
                        className={`h-3 w-3 ${
                          connectionState === "open" ? "text-emerald-400" : "text-slate-500"
                        }`}
                      />
                      SSE: {connectionState}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={acting || detail.status !== "running"}
                      onClick={() => void handleControl("pause")}
                      className="inline-flex items-center gap-1 rounded-lg border border-amber-700/70 bg-amber-950/50 px-2.5 py-1.5 text-xs text-amber-200 disabled:opacity-40"
                    >
                      <Pause className="h-3.5 w-3.5" />
                      Pause
                    </button>
                    <button
                      type="button"
                      disabled={acting || detail.status !== "paused"}
                      onClick={() => void handleControl("resume")}
                      className="inline-flex items-center gap-1 rounded-lg border border-emerald-700/70 bg-emerald-950/50 px-2.5 py-1.5 text-xs text-emerald-200 disabled:opacity-40"
                    >
                      <Play className="h-3.5 w-3.5" />
                      Resume
                    </button>
                    <button
                      type="button"
                      disabled={acting || !isRunActive}
                      onClick={() => void handleControl("cancel")}
                      className="inline-flex items-center gap-1 rounded-lg border border-rose-700/70 bg-rose-950/50 px-2.5 py-1.5 text-xs text-rose-200 disabled:opacity-40"
                    >
                      <Square className="h-3.5 w-3.5" />
                      Cancel
                    </button>
                  </div>
                </div>

                {/* Progress Bar */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs text-slate-400">
                    <span>
                      Progress: {completedCases}/{detail.total_cases} cases ({progressPct}%)
                    </span>
                    <span className="font-mono text-indigo-200">
                      ${detail.llm_cost_usd.toFixed(4)} · {detail.llm_tokens_used} tokens
                    </span>
                  </div>
                  <SegmentedStatusBar
                    passed={detail.passed_count}
                    failed={detail.failed_count}
                    blocked={detail.blocked_count}
                    notExecuted={detail.not_executed_count}
                  />
                </div>

                {liveStatusNote && (
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-1.5 font-mono text-[11px] text-cyan-300">
                    {liveStatusNote}
                  </div>
                )}
                {detail.summary_text && (
                  <p className="text-xs text-slate-300">{detail.summary_text}</p>
                )}
              </div>

              {/* Execution Steps Table */}
              <div className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/75">
                <div className="border-b border-slate-800 px-5 py-3">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                    Execution Steps ({detail.steps.length})
                  </h3>
                </div>
                <div className="overflow-x-auto max-h-[480px] overflow-y-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="sticky top-0 border-b border-slate-800 bg-slate-950 text-[10px] uppercase tracking-wider text-slate-400">
                      <tr>
                        <th className="px-3 py-2">#</th>
                        <th className="px-3 py-2">Browser</th>
                        <th className="px-3 py-2">Phase</th>
                        <th className="px-3 py-2">Action / Target</th>
                        <th className="px-3 py-2">Status</th>
                        <th className="px-3 py-2">Assert</th>
                        <th className="px-3 py-2">Failure Class</th>
                        <th className="px-3 py-2 text-right">Evidence</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70">
                      {detail.steps.length === 0 ? (
                        <tr>
                          <td colSpan={8} className="px-5 py-8 text-center text-slate-500">
                            No steps recorded yet.
                          </td>
                        </tr>
                      ) : (
                        detail.steps.map((step) => (
                          <tr key={step.id} className="align-top hover:bg-slate-800/30">
                            <td className="px-3 py-2 font-mono text-slate-400">{step.step_no}</td>
                            <td className="px-3 py-2 font-mono text-[11px] text-slate-300">
                              {step.browser_name}
                            </td>
                            <td className="px-3 py-2 font-mono text-[10px] text-indigo-300">
                              {step.loop_phase}
                            </td>
                            <td className="px-3 py-2 max-w-xs">
                              <div className="font-mono text-slate-100">{step.action_name}</div>
                              <div className="truncate text-[11px] text-slate-400">
                                {step.target_summary}
                              </div>
                              {step.error_message && (
                                <div className="mt-0.5 text-[11px] text-rose-300">
                                  {step.error_message}
                                </div>
                              )}
                            </td>
                            <td className="px-3 py-2">
                              <ExecutionStatusBadge status={step.status} />
                            </td>
                            <td className="px-3 py-2 font-mono text-[10px] text-slate-300">
                              {step.assertion_executed ? "yes" : "no"}
                            </td>
                            <td className="px-3 py-2">
                              <FailureClassBadge failureClass={step.failure_class} />
                            </td>
                            <td className="px-3 py-2 text-right">
                              {step.screenshot_artifact_id ? (
                                <button
                                  type="button"
                                  onClick={() => setShotArtifactId(step.screenshot_artifact_id)}
                                  className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10px] text-cyan-300 hover:border-cyan-500"
                                >
                                  <Camera className="h-3 w-3" />
                                  View
                                </button>
                              ) : (
                                <span className="text-slate-600">—</span>
                              )}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </section>
      </div>

      {/* Screenshot Evidence Drawer */}
      {shotArtifactId && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Execution screenshot evidence"
          className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/85 p-4 backdrop-blur-sm"
        >
          <div className="max-w-4xl w-full rounded-2xl border border-slate-700 bg-slate-900 p-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="font-mono text-xs text-slate-300">Artifact: {shotArtifactId}</span>
              <button
                type="button"
                onClick={() => setShotArtifactId(null)}
                className="text-slate-400 hover:text-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <img
              src={`/api/projects/${encodeURIComponent(projectId)}/artifacts/${encodeURIComponent(shotArtifactId)}`}
              alt="Execution step screenshot evidence"
              className="max-h-[75vh] w-full rounded-xl border border-slate-800 bg-slate-950 object-contain"
            />
          </div>
        </div>
      )}
    </div>
  );
}
