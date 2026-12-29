import { useCallback, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Boxes,
  Bug,
  ClipboardList,
  Compass,
  Database,
  FileBarChart2,
  FileCheck2,
  GitCompare,
  KeyRound,
  Layers,
  LayoutDashboard,
  Play,
  RefreshCw,
  Rocket,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { ApiError, vtronApi, type ProjectDetailResponse } from "../api/client";
import { ConnectionBadge, EnvBadge, InjectionBadge } from "./Badges";
import { BugsPanel } from "./BugsPanel";
import { ExecutionsPanel } from "./ExecutionsPanel";
import { ExplorationPanel } from "./ExplorationPanel";
import { IntegrationsPanel } from "./IntegrationsPanel";
import { KnowledgeMapPanel } from "./KnowledgeMapPanel";
import { ModulesWorkflowsPanel } from "./ModulesWorkflowsPanel";
import { RegressionsPanel } from "./RegressionsPanel";
import { ReportsPanel } from "./ReportsPanel";
import { TestCasesPanel } from "./TestCasesPanel";
import { TestPlanPanel } from "./TestPlanPanel";

interface ProjectDetailViewProps {
  project: ProjectDetailResponse;
  onBack: () => void;
  onUpdated: (project: ProjectDetailResponse) => void;
  onDeleted: () => void;
}

type DetailTab =
  | "overview"
  | "exploration"
  | "knowledge_map"
  | "modules"
  | "test_plan"
  | "test_cases"
  | "executions"
  | "bugs"
  | "regressions"
  | "reports"
  | "integrations";

const TABS: { id: DetailTab; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "exploration", label: "Live Exploration", icon: Compass },
  { id: "knowledge_map", label: "Knowledge Map", icon: Layers },
  { id: "modules", label: "Modules & Workflows", icon: Boxes },
  { id: "test_plan", label: "Test Plan", icon: ClipboardList },
  { id: "test_cases", label: "Test Cases", icon: FileCheck2 },
  { id: "executions", label: "Live Executions", icon: Play },
  { id: "bugs", label: "Bugs & Triage", icon: Bug },
  { id: "regressions", label: "Regressions & Diffs", icon: GitCompare },
  { id: "reports", label: "Reports & Exports", icon: FileBarChart2 },
  { id: "integrations", label: "DB, Webhooks & Trace", icon: Database },
];

export function ProjectDetailView({
  project,
  onBack,
  onUpdated,
  onDeleted,
}: ProjectDetailViewProps) {
  const primaryEnv = project.environments.find((e) => e.is_default) ?? project.environments[0];
  const latest = project.latest_analysis;
  const analysis = latest?.analysis;

  const [tab, setTab] = useState<DetailTab>("overview");
  const [preferredMapId, setPreferredMapId] = useState<string | null>(null);
  const handleMapReady = useCallback((mapId: string) => {
    setPreferredMapId(mapId);
  }, []);

  const [probing, setProbing] = useState(false);
  const [runningPipeline, setRunningPipeline] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [runBrowserProbe, setRunBrowserProbe] = useState(true);
  const [runAiAnalysis, setRunAiAnalysis] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  // Quick credential form shown when auth wall requires credentials
  const [credHandle, setCredHandle] = useState("qa_login");
  const [credUser, setCredUser] = useState("");
  const [credPass, setCredPass] = useState("");
  const [savingCred, setSavingCred] = useState(false);

  async function handleProbe() {
    setProbing(true);
    setError(null);
    setStatusMsg(null);
    try {
      await vtronApi.probeProject(project.id, {
        environment_id: primaryEnv?.id ?? null,
        run_browser_probe: runBrowserProbe,
        run_ai_analysis: runAiAnalysis,
      });
      const refreshed = await vtronApi.getProject(project.id);
      onUpdated(refreshed);
      setStatusMsg("Probe completed and saved to analysis history.");
    } catch (err) {
      if (err instanceof ApiError) {
        setError(`${err.errorCode}: ${err.message}`);
      } else {
        setError("Probe failed unexpectedly.");
      }
    } finally {
      setProbing(false);
    }
  }

  async function handlePipeline(mode: "full_until_approval" | "post_approval") {
    setRunningPipeline(mode);
    setError(null);
    setStatusMsg(null);
    try {
      const res = await vtronApi.runPipeline(project.id, {
        mode,
        environment_id: primaryEnv?.id ?? null,
        max_pages: primaryEnv?.env_type === "prod" ? 5 : 10,
        max_depth: 2,
        browser_matrix: ["chromium"],
        run_type: mode === "post_approval" ? "full" : "selected",
        include_pdf: true,
        include_xlsx: true,
      });
      if (res.knowledge_map_id) {
        setPreferredMapId(res.knowledge_map_id);
      }
      setStatusMsg(
        `Pipeline [${res.status}]: ${res.summary} (modules=${res.modules_count}, cases=${res.generated_cases_count}, bugs=${res.bugs_created_count})`
      );
      const refreshed = await vtronApi.getProject(project.id);
      onUpdated(refreshed);
      if (mode === "full_until_approval") setTab("test_cases");
      if (mode === "post_approval" && res.report_artifact_id) setTab("reports");
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Pipeline execution failed."
      );
    } finally {
      setRunningPipeline(null);
    }
  }

  async function handleAddCred(e: FormEvent) {
    e.preventDefault();
    if (!primaryEnv || !credHandle.trim() || !credUser.trim() || !credPass) return;
    setSavingCred(true);
    setError(null);
    try {
      await vtronApi.addCredential(project.id, {
        environment_id: primaryEnv.id,
        handle_label: credHandle.trim(),
        account_role: "standard",
        username: credUser.trim(),
        password: credPass,
        extra_fields: {},
        is_dedicated_test_account: true,
      });
      setCredUser("");
      const refreshed = await vtronApi.getProject(project.id);
      onUpdated(refreshed);
      setStatusMsg("Encrypted credentials stored in AES-256-GCM vault (write-only).");
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to save credential."
      );
    } finally {
      setCredPass("");
      setSavingCred(false);
    }
  }

  async function handleDelete() {
    if (
      !window.confirm(
        `Delete "${project.name}"? Artifacts will be removed; immutable audit events are preserved.`
      )
    ) {
      return;
    }
    setDeleting(true);
    setError(null);
    try {
      await vtronApi.deleteProject(project.id);
      onDeleted();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Delete failed.");
      setDeleting(false);
    }
  }

  const isProd = primaryEnv?.env_type === "prod";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={onBack}
          className="inline-flex items-center gap-2 text-sm text-slate-400 transition hover:text-slate-200"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Dashboard
        </button>

        <button
          type="button"
          onClick={() => void handleDelete()}
          disabled={deleting}
          className="inline-flex items-center gap-2 rounded-lg border border-rose-800/70 bg-rose-950/40 px-3 py-1.5 text-xs font-medium text-rose-300 transition hover:bg-rose-950/80 disabled:opacity-50"
        >
          <Trash2 className="h-3.5 w-3.5" />
          {deleting ? "Deleting..." : "Delete Project"}
        </button>
      </div>

      {/* Prominent PROD Warning Banner */}
      {isProd && (
        <div className="flex items-start gap-3 rounded-xl border border-rose-500/80 bg-rose-950/40 p-4 text-rose-200">
          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
          <div className="text-sm">
            <span className="font-semibold">
              Production Environment — Read-Only &amp; 1 req/s Cap Active.
            </span>{" "}
            Authorized by <span className="font-medium">{primaryEnv.prod_authorized_by ?? "unknown"}</span>{" "}
            until{" "}
            <code className="rounded bg-rose-950 px-1.5 py-0.5 text-xs">
              {primaryEnv.prod_expires_at ?? "n/a"}
            </code>
            .
          </div>
        </div>
      )}

      {/* Header Card */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/80 p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-2xl font-semibold text-slate-100">{project.name}</h1>
              <EnvBadge envType={primaryEnv?.env_type} />
              <ConnectionBadge status={primaryEnv?.connection_status ?? "unknown"} />
              {latest?.injection_suspect && <InjectionBadge />}
            </div>
            <div className="font-mono text-sm text-cyan-300">{primaryEnv?.base_url ?? "No URL"}</div>
            {project.description && (
              <p className="max-w-2xl text-sm text-slate-400">{project.description}</p>
            )}
          </div>

          <div className="flex flex-col items-end gap-2">
            <div className="flex flex-wrap items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => void handlePipeline("full_until_approval")}
                disabled={runningPipeline !== null}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-indigo-400 disabled:opacity-60"
              >
                <Rocket className="h-3.5 w-3.5" />
                {runningPipeline === "full_until_approval"
                  ? "Running Pipeline..."
                  : "Run Full Pipeline (Explore → Plan → Cases)"}
              </button>
              <button
                type="button"
                onClick={() => void handlePipeline("post_approval")}
                disabled={runningPipeline !== null}
                className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-600/80 bg-emerald-950/60 px-3.5 py-2 text-xs font-semibold text-emerald-200 transition hover:bg-emerald-900/70 disabled:opacity-60"
              >
                <Play className="h-3.5 w-3.5" />
                {runningPipeline === "post_approval"
                  ? "Executing..."
                  : "Execute Approved & Report"}
              </button>
              <button
                type="button"
                onClick={() => void handleProbe()}
                disabled={probing}
                className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-2 text-xs font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-60"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${probing ? "animate-spin" : ""}`} />
                {probing ? "Probing..." : "Re-Probe URL"}
              </button>
            </div>
            <div className="flex items-center gap-3 text-xs text-slate-400">
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={runBrowserProbe}
                  onChange={(e) => setRunBrowserProbe(e.target.checked)}
                />
                Browser screenshot
              </label>
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={runAiAnalysis}
                  onChange={(e) => setRunAiAnalysis(e.target.checked)}
                />
                AI analysis
              </label>
            </div>
          </div>
        </div>

        {error && (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-rose-700/70 bg-rose-950/60 px-3 py-2 text-sm text-rose-200"
          >
            {error}
          </div>
        )}
        {statusMsg && (
          <div className="mt-4 rounded-lg border border-emerald-700/60 bg-emerald-950/50 px-3 py-2 text-sm text-emerald-200">
            {statusMsg}
          </div>
        )}
      </div>

      {/* Scrollable 11-Tab Workbench Navigation */}
      <nav
        aria-label="Project sections"
        className="flex gap-1.5 overflow-x-auto border-b border-slate-800 pb-2"
      >
        {TABS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium transition ${
              tab === id
                ? "bg-slate-800 text-cyan-300 ring-1 ring-cyan-500/30"
                : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
            }`}
          >
            <Icon className="h-3.5 w-3.5" />
            {label}
          </button>
        ))}
      </nav>

      {/* Tab Content */}
      {tab === "exploration" && (
        <ExplorationPanel
          project={project}
          onProjectUpdated={onUpdated}
          onMapReady={handleMapReady}
        />
      )}
      {tab === "knowledge_map" && (
        <KnowledgeMapPanel projectId={project.id} preferredMapId={preferredMapId} />
      )}
      {tab === "modules" && <ModulesWorkflowsPanel projectId={project.id} />}
      {tab === "test_plan" && <TestPlanPanel projectId={project.id} />}
      {tab === "test_cases" && <TestCasesPanel projectId={project.id} />}
      {tab === "executions" && <ExecutionsPanel projectId={project.id} />}
      {tab === "bugs" && <BugsPanel projectId={project.id} />}
      {tab === "regressions" && <RegressionsPanel projectId={project.id} />}
      {tab === "reports" && <ReportsPanel projectId={project.id} />}
      {tab === "integrations" && (
        <IntegrationsPanel projectId={project.id} environments={project.environments} />
      )}

      {tab === "overview" && (
        <>
          {latest?.auth_wall_detected && (
            <div className="rounded-2xl border border-amber-600/70 bg-amber-950/30 p-5">
              <div className="flex items-center gap-2 text-amber-200">
                <AlertTriangle className="h-5 w-5" />
                <h2 className="text-base font-semibold">Authentication Wall Detected</h2>
              </div>
              <p className="mt-1 text-sm text-amber-100/80">
                This target requires login before autonomous exploration can proceed. Store dedicated
                authorized test credentials below (encrypted write-only with AES-256-GCM).
              </p>
              <form onSubmit={(e) => void handleAddCred(e)} className="mt-4 grid gap-3 sm:grid-cols-4">
                <input
                  value={credHandle}
                  onChange={(e) => setCredHandle(e.target.value)}
                  placeholder="Handle (e.g. qa_user)"
                  className="rounded-lg border border-amber-700/60 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100"
                />
                <input
                  value={credUser}
                  onChange={(e) => setCredUser(e.target.value)}
                  placeholder="Username"
                  autoComplete="off"
                  className="rounded-lg border border-amber-700/60 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                />
                <input
                  type="password"
                  value={credPass}
                  onChange={(e) => setCredPass(e.target.value)}
                  placeholder="Password"
                  autoComplete="new-password"
                  className="rounded-lg border border-amber-700/60 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                />
                <button
                  type="submit"
                  disabled={savingCred}
                  className="rounded-lg bg-amber-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-amber-400 disabled:opacity-60"
                >
                  {savingCred ? "Saving..." : "Store Vault Creds"}
                </button>
              </form>
            </div>
          )}

          <div className="grid gap-6 lg:grid-cols-2">
            <section className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/75 p-5">
              <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
                Latest Connection Telemetry
              </h2>

              {!latest ? (
                <p className="text-sm text-slate-500">
                  No probe executed yet. Click &quot;Re-Probe URL&quot; to inspect.
                </p>
              ) : (
                <dl className="grid grid-cols-2 gap-3 text-sm">
                  <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                    <dt className="text-xs text-slate-500">HTTP Status</dt>
                    <dd className="mt-1 font-mono font-semibold text-slate-100">
                      {latest.http_status ?? "—"}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                    <dt className="text-xs text-slate-500">Page Title</dt>
                    <dd className="mt-1 truncate text-slate-100">{latest.page_title ?? "—"}</dd>
                  </div>
                  <div className="col-span-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                    <dt className="text-xs text-slate-500">Final URL</dt>
                    <dd className="mt-1 break-all font-mono text-xs text-slate-300">
                      {latest.final_url ?? "—"}
                    </dd>
                  </div>
                  <div className="col-span-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                    <dt className="text-xs text-slate-500">Browser Probe Note</dt>
                    <dd className="mt-1 text-xs text-slate-300">
                      {latest.browser_probe_note ?? "—"}
                    </dd>
                  </div>
                  {latest.error_code && (
                    <div className="col-span-2 rounded-lg border border-rose-800/70 bg-rose-950/40 p-3">
                      <dt className="text-xs font-semibold text-rose-300">{latest.error_code}</dt>
                      <dd className="mt-1 text-xs text-rose-200">{latest.error_message}</dd>
                    </div>
                  )}
                </dl>
              )}

              <div className="border-t border-slate-800 pt-4">
                <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  <KeyRound className="h-3.5 w-3.5 text-cyan-400" />
                  Vaulted Credential Handles ({project.credentials.length})
                </h3>
                {project.credentials.length === 0 ? (
                  <p className="mt-2 text-xs text-slate-500">None stored.</p>
                ) : (
                  <ul className="mt-2 space-y-1.5">
                    {project.credentials.map((c) => (
                      <li
                        key={c.id}
                        className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-1.5 text-xs"
                      >
                        <span className="font-mono text-cyan-200">cred:{c.handle_label}</span>
                        <span className="text-slate-500">
                          {c.account_role} · v{c.key_version}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </section>

            <section className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/75 p-5">
              <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
                Homepage Screenshot Preview
              </h2>
              {latest?.screenshot_artifact_id ? (
                <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-950">
                  <img
                    src={`/api/projects/${encodeURIComponent(project.id)}/artifacts/${encodeURIComponent(latest.screenshot_artifact_id)}`}
                    alt="Target application homepage screenshot"
                    className="w-full object-cover"
                  />
                </div>
              ) : (
                <div className="flex h-56 items-center justify-center rounded-xl border border-dashed border-slate-800 bg-slate-950/50 px-6 text-center text-xs text-slate-500">
                  {latest?.browser_probe_note ?? "No screenshot captured yet."}
                </div>
              )}
            </section>
          </div>

          {analysis && (
            <section className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/75 p-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
                  Initial Project Analysis (`project_analysis_agent`)
                </h2>
                <span className="rounded-md border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                  {latest?.llm_mode_used ?? "deterministic"} · {analysis.next_recommended_action}
                </span>
              </div>

              {analysis.purpose_summary && (
                <p className="text-sm text-slate-200">{analysis.purpose_summary}</p>
              )}

              <div className="grid gap-4 md:grid-cols-2">
                <div>
                  <h3 className="text-xs font-medium uppercase tracking-wider text-slate-400">
                    Tech Hints
                  </h3>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {(analysis.detected_tech_hints ?? []).length === 0 ? (
                      <span className="text-xs text-slate-500">None detected at intake</span>
                    ) : (
                      (analysis.detected_tech_hints ?? []).map((hint) => (
                        <span
                          key={hint}
                          className="rounded-md border border-slate-700 bg-slate-800 px-2 py-0.5 text-xs text-slate-200"
                        >
                          {hint}
                        </span>
                      ))
                    )}
                  </div>
                </div>

                <div>
                  <h3 className="text-xs font-medium uppercase tracking-wider text-slate-400">
                    Risk Flags
                  </h3>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {[...(analysis.prod_risk_flags ?? []), ...(analysis.risk_flags ?? [])]
                      .length === 0 ? (
                      <span className="text-xs text-slate-500">None</span>
                    ) : (
                      [...(analysis.prod_risk_flags ?? []), ...(analysis.risk_flags ?? [])].map(
                        (flag) => (
                          <span
                            key={flag}
                            className="rounded-md border border-amber-700/60 bg-amber-950/60 px-2 py-0.5 font-mono text-xs text-amber-200"
                          >
                            {flag}
                          </span>
                        )
                      )
                    )}
                  </div>
                </div>
              </div>

              <div>
                <h3 className="text-xs font-medium uppercase tracking-wider text-slate-400">
                  Recommended Capabilities
                </h3>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {(analysis.recommended_capabilities ?? []).length === 0 ? (
                    <span className="text-xs text-slate-500">None (fix connection first)</span>
                  ) : (
                    (analysis.recommended_capabilities ?? []).map((cap) => (
                      <span
                        key={cap}
                        className="rounded-md border border-cyan-800/70 bg-cyan-950/50 px-2 py-0.5 text-xs text-cyan-200"
                      >
                        {cap}
                      </span>
                    ))
                  )}
                </div>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
