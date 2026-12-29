import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  KeyRound,
  Pause,
  Play,
  Radio,
  Square,
  Terminal,
} from "lucide-react";
import {
  ApiError,
  vtronApi,
  type CrawlSessionResponse,
  type CrawlStatus,
  type ProjectDetailResponse,
} from "../api/client";
import { useProjectStream, type SseLiveEvent } from "../api/useProjectStream";

interface ExplorationPanelProps {
  project: ProjectDetailResponse;
  onProjectUpdated: (project: ProjectDetailResponse) => void;
  onMapReady: (mapId: string) => void;
}

interface LogLine {
  id: string;
  ts: string;
  level: string;
  message: string;
}

const STATUS_BADGE: Record<CrawlStatus, string> = {
  pending: "border-slate-600 bg-slate-800 text-slate-200",
  running: "border-cyan-500/70 bg-cyan-950/70 text-cyan-200",
  paused: "border-amber-500/70 bg-amber-950/70 text-amber-200",
  paused_auth: "border-amber-400 bg-amber-950/90 text-amber-100",
  completed: "border-emerald-600/70 bg-emerald-950/70 text-emerald-200",
  budget_exhausted: "border-orange-500/70 bg-orange-950/70 text-orange-200",
  failed: "border-rose-600/70 bg-rose-950/70 text-rose-200",
  cancelled: "border-slate-600 bg-slate-900 text-slate-400",
};

export function ExplorationPanel({
  project,
  onProjectUpdated,
  onMapReady,
}: ExplorationPanelProps) {
  const primaryEnv = project.environments.find((e) => e.is_default) ?? project.environments[0];
  const [sessions, setSessions] = useState<CrawlSessionResponse[]>([]);
  const [active, setActive] = useState<CrawlSessionResponse | null>(null);
  const [entryUrl, setEntryUrl] = useState(primaryEnv?.base_url ?? "");
  const [maxPages, setMaxPages] = useState(primaryEnv?.env_type === "prod" ? 10 : 20);
  const [maxDepth, setMaxDepth] = useState(primaryEnv?.env_type === "prod" ? 2 : 3);
  const [credHandle, setCredHandle] = useState("");
  const [runAiSynthesis, setRunAiSynthesis] = useState(false);

  const [starting, setStarting] = useState(false);
  const [acting, setActing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [logs, setLogs] = useState<LogLine[]>([]);
  const [latestShotId, setLatestShotId] = useState<string | null>(null);
  const [liveHttpReqs, setLiveHttpReqs] = useState(0);
  const [liveApis, setLiveApis] = useState(0);
  const [liveDepth, setLiveDepth] = useState(0);
  const [liveCurrentUrl, setLiveCurrentUrl] = useState<string | null>(null);

  // Quick-add vaulted credential inside paused_auth panel
  const [resumeHandle, setResumeHandle] = useState(
    project.credentials[0]?.handle_label ?? ""
  );
  const [newHandle, setNewHandle] = useState("qa_login");
  const [newUser, setNewUser] = useState("");
  const [newPass, setNewPass] = useState("");
  const [savingCred, setSavingCred] = useState(false);

  const loadSessions = useCallback(async () => {
    try {
      const list = await vtronApi.listCrawlSessions(project.id);
      setSessions(list);
      if (list.length > 0) {
        const current = list[0];
        setActive(current);
        setLiveHttpReqs(current.http_requests_made ?? 0);
        setLiveApis(current.apis_discovered ?? 0);
        setLiveCurrentUrl(current.current_url ?? null);
        if (current.latest_screenshot_artifact_id) {
          setLatestShotId(current.latest_screenshot_artifact_id);
        }
      }
    } catch {
      // Keep UI usable if initial poll fails
    }
  }, [project.id]);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  useEffect(() => {
    if (!resumeHandle && project.credentials.length > 0) {
      setResumeHandle(project.credentials[0].handle_label);
    }
  }, [project.credentials, resumeHandle]);

  const handleSseEvent = useCallback(
    (ev: SseLiveEvent) => {
      if (ev.event_type === "log.entry") {
        const msg = String(ev.payload.message ?? "");
        const level = String(ev.payload.level ?? "info");
        setLogs((prev) => [
          ...prev.slice(-99),
          { id: ev.event_id, ts: ev.timestamp, level, message: msg },
        ]);
      } else if (ev.event_type === "metrics.updated") {
        setLiveHttpReqs(Number(ev.payload.http_requests_made ?? 0));
        setLiveApis(Number(ev.payload.apis_discovered ?? 0));
        setLiveDepth(Number(ev.payload.depth ?? 0));
        setLiveCurrentUrl(
          typeof ev.payload.current_url === "string" ? ev.payload.current_url : null
        );
        if (typeof ev.payload.latest_screenshot_artifact_id === "string") {
          setLatestShotId(ev.payload.latest_screenshot_artifact_id);
        }
        setActive((prev) =>
          prev && ev.crawl_session_id === prev.id
            ? {
                ...prev,
                status: String(ev.payload.status ?? prev.status) as CrawlStatus,
                pages_visited: Number(ev.payload.pages_visited ?? prev.pages_visited),
              }
            : prev
        );
      } else if (ev.event_type === "screenshot.captured") {
        if (typeof ev.payload.artifact_id === "string") {
          setLatestShotId(ev.payload.artifact_id);
        }
      } else if (ev.event_type === "run.status" || ev.event_type === "approval.requested") {
        void loadSessions();
        if (
          ev.event_type === "run.status" &&
          (ev.payload.status === "completed" || ev.payload.status === "budget_exhausted") &&
          typeof ev.payload.knowledge_map_id === "string"
        ) {
          onMapReady(ev.payload.knowledge_map_id);
        }
      }
    },
    [loadSessions, onMapReady]
  );

  const { connectionState } = useProjectStream({
    projectId: project.id,
    enabled: true,
    onEvent: handleSseEvent,
  });

  async function handleStart(e: FormEvent) {
    e.preventDefault();
    setStarting(true);
    setError(null);
    setLogs([]);
    setLatestShotId(null);
    try {
      const res = await vtronApi.startExploration(project.id, {
        environment_id: primaryEnv?.id ?? null,
        entry_url: entryUrl.trim() || null,
        max_pages: maxPages,
        max_depth: maxDepth,
        credential_handle: credHandle || null,
        run_ai_synthesis: runAiSynthesis,
      });
      const detail = await vtronApi.getCrawlSession(project.id, res.crawl_session_id);
      setActive(detail);
      setSessions((prev) => [detail, ...prev]);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to start crawl."
      );
    } finally {
      setStarting(false);
    }
  }

  async function handlePause() {
    if (!active) return;
    setActing(true);
    setError(null);
    try {
      const updated = await vtronApi.pauseCrawlSession(project.id, active.id);
      setActive(updated);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Pause failed.");
    } finally {
      setActing(false);
    }
  }

  async function handleResume() {
    if (!active) return;
    setActing(true);
    setError(null);
    try {
      const updated = await vtronApi.resumeCrawlSession(
        project.id,
        active.id,
        resumeHandle || null
      );
      setActive(updated);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Resume failed.");
    } finally {
      setActing(false);
    }
  }

  async function handleCancel() {
    if (!active) return;
    setActing(true);
    setError(null);
    try {
      const updated = await vtronApi.cancelCrawlSession(project.id, active.id);
      setActive(updated);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Cancel failed.");
    } finally {
      setActing(false);
    }
  }

  async function handleQuickAddCredAndSelect(e: FormEvent) {
    e.preventDefault();
    if (!primaryEnv || !newHandle.trim() || !newUser.trim() || !newPass) return;
    setSavingCred(true);
    setError(null);
    try {
      await vtronApi.addCredential(project.id, {
        environment_id: primaryEnv.id,
        handle_label: newHandle.trim(),
        account_role: "standard",
        username: newUser.trim(),
        password: newPass,
        extra_fields: {},
        is_dedicated_test_account: true,
      });
      const refreshed = await vtronApi.getProject(project.id);
      onProjectUpdated(refreshed);
      setResumeHandle(newHandle.trim());
      setNewUser("");
      setNewPass("");
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to save credential."
      );
    } finally {
      setNewPass("");
      setSavingCred(false);
    }
  }

  const pagePct = active
    ? Math.min(100, Math.round((active.pages_visited / Math.max(1, active.max_pages)) * 100))
    : 0;
  const depthPct = active
    ? Math.min(100, Math.round((liveDepth / Math.max(1, active.max_depth)) * 100))
    : 0;

  return (
    <div className="space-y-6">
      {/* Start Exploration Form */}
      <form
        onSubmit={(e) => void handleStart(e)}
        className="rounded-2xl border border-slate-800 bg-slate-900/80 p-5 space-y-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-200">
            Start Intelligent Exploration
          </h2>
          <span className="inline-flex items-center gap-1.5 text-xs text-slate-400">
            <Radio
              className={`h-3.5 w-3.5 ${
                connectionState === "open" ? "text-emerald-400" : "text-slate-500"
              }`}
            />
            SSE: {connectionState}
          </span>
        </div>

        <div className="grid gap-3 md:grid-cols-4">
          <label className="md:col-span-2 block space-y-1 text-xs text-slate-400">
            <span>Entry URL</span>
            <input
              value={entryUrl}
              onChange={(e) => setEntryUrl(e.target.value)}
              placeholder={primaryEnv?.base_url ?? "http://127.0.0.1:3000"}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100"
            />
          </label>
          <label className="block space-y-1 text-xs text-slate-400">
            <span>Max Pages</span>
            <input
              type="number"
              min={1}
              max={primaryEnv?.env_type === "prod" ? 15 : 250}
              value={maxPages}
              onChange={(e) => setMaxPages(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </label>
          <label className="block space-y-1 text-xs text-slate-400">
            <span>Max Depth</span>
            <input
              type="number"
              min={0}
              max={primaryEnv?.env_type === "prod" ? 2 : 10}
              value={maxDepth}
              onChange={(e) => setMaxDepth(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </label>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-4 text-xs text-slate-300">
            <label className="inline-flex items-center gap-2">
              <KeyRound className="h-3.5 w-3.5 text-cyan-400" />
              <select
                aria-label="Credential handle"
                value={credHandle}
                onChange={(e) => setCredHandle(e.target.value)}
                className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 font-mono text-xs text-slate-200"
              >
                <option value="">Anonymous (no credentials)</option>
                {project.credentials.map((c) => (
                  <option key={c.id} value={c.handle_label}>
                    cred:{c.handle_label}
                  </option>
                ))}
              </select>
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={runAiSynthesis}
                onChange={(e) => setRunAiSynthesis(e.target.checked)}
              />
              Run AI Synthesis (`app_exploration_agent`)
            </label>
          </div>
          <button
            type="submit"
            disabled={starting}
            className="inline-flex items-center gap-2 rounded-lg bg-cyan-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-60"
          >
            <Play className="h-4 w-4" />
            {starting ? "Starting..." : "Start Exploration"}
          </button>
        </div>

        {error && (
          <div
            role="alert"
            className="rounded-lg border border-rose-700/70 bg-rose-950/60 px-3 py-2 text-sm text-rose-200"
          >
            {error}
          </div>
        )}
      </form>

      {/* Active / Latest Crawl Session Status & Controls */}
      {active && (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2.5">
              <span
                className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold uppercase tracking-wider ${STATUS_BADGE[active.status]}`}
              >
                {active.status}
              </span>
              <span className="font-mono text-xs text-slate-400">
                {liveCurrentUrl ?? active.entry_url}
              </span>
            </div>

            <div className="flex items-center gap-2">
              {active.status === "running" && (
                <button
                  type="button"
                  onClick={() => void handlePause()}
                  disabled={acting}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-amber-600/70 bg-amber-950/50 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-900/60 disabled:opacity-50"
                >
                  <Pause className="h-3.5 w-3.5" />
                  Pause
                </button>
              )}
              {(active.status === "paused" || active.status === "paused_auth") && (
                <button
                  type="button"
                  onClick={() => void handleResume()}
                  disabled={acting}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5" />
                  Resume
                </button>
              )}
              {["pending", "running", "paused", "paused_auth"].includes(active.status) && (
                <button
                  type="button"
                  onClick={() => void handleCancel()}
                  disabled={acting}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-700/70 bg-rose-950/50 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-900/60 disabled:opacity-50"
                >
                  <Square className="h-3.5 w-3.5" />
                  Cancel
                </button>
              )}
            </div>
          </div>

          {/* Auth Wall Pause Banner with Credential Selector & Quick-Add */}
          {active.status === "paused_auth" && (
            <div
              role="region"
              aria-label="Auth wall resume controls"
              className="rounded-xl border border-amber-500/80 bg-amber-950/40 p-4 space-y-3"
            >
              <div className="flex items-center gap-2 text-amber-200">
                <AlertTriangle className="h-4 w-4 shrink-0" />
                <span className="text-sm font-semibold">
                  Paused at Authentication Wall (`paused_auth`)
                </span>
              </div>
              <p className="text-xs text-amber-100/80">
                {active.error_summary ??
                  "Select or store a dedicated vaulted credential handle, then click Resume Crawl."}
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Resume credential handle"
                  value={resumeHandle}
                  onChange={(e) => setResumeHandle(e.target.value)}
                  className="rounded-md border border-amber-700/70 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                >
                  <option value="">(Select credential handle)</option>
                  {project.credentials.map((c) => (
                    <option key={c.id} value={c.handle_label}>
                      cred:{c.handle_label}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => void handleResume()}
                  disabled={acting}
                  className="rounded-md bg-amber-400 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-amber-300 disabled:opacity-60"
                >
                  Resume Crawl
                </button>
              </div>
              <form
                onSubmit={(e) => void handleQuickAddCredAndSelect(e)}
                className="grid gap-2 pt-2 sm:grid-cols-4 border-t border-amber-800/50"
              >
                <input
                  value={newHandle}
                  onChange={(e) => setNewHandle(e.target.value)}
                  placeholder="Handle"
                  className="rounded-md border border-amber-800/70 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                />
                <input
                  value={newUser}
                  onChange={(e) => setNewUser(e.target.value)}
                  placeholder="Username"
                  autoComplete="off"
                  className="rounded-md border border-amber-800/70 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
                <input
                  type="password"
                  value={newPass}
                  onChange={(e) => setNewPass(e.target.value)}
                  placeholder="Password"
                  autoComplete="new-password"
                  className="rounded-md border border-amber-800/70 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
                <button
                  type="submit"
                  disabled={savingCred}
                  className="rounded-md border border-amber-500/70 bg-amber-900/60 px-3 py-1.5 text-xs font-medium text-amber-100 hover:bg-amber-800/70 disabled:opacity-50"
                >
                  {savingCred ? "Saving..." : "Quick-Add Cred"}
                </button>
              </form>
            </div>
          )}

          {/* Live Progress Metrics */}
          <div className="grid gap-3 sm:grid-cols-4">
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <div className="flex justify-between text-xs text-slate-400">
                <span>Pages</span>
                <span className="font-mono text-slate-200">
                  {active.pages_visited} / {active.max_pages}
                </span>
              </div>
              <div className="mt-2 h-1.5 w-full rounded bg-slate-800 overflow-hidden">
                <div className="h-full bg-cyan-400 transition-all" style={{ width: `${pagePct}%` }} />
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <div className="flex justify-between text-xs text-slate-400">
                <span>Depth</span>
                <span className="font-mono text-slate-200">
                  {liveDepth} / {active.max_depth}
                </span>
              </div>
              <div className="mt-2 h-1.5 w-full rounded bg-slate-800 overflow-hidden">
                <div className="h-full bg-indigo-400 transition-all" style={{ width: `${depthPct}%` }} />
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <div className="text-xs text-slate-400">HTTP Requests</div>
              <div className="mt-1 font-mono text-lg font-semibold text-slate-100">
                {liveHttpReqs}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <div className="text-xs text-slate-400">APIs Discovered</div>
              <div className="mt-1 font-mono text-lg font-semibold text-emerald-300">
                {liveApis}
              </div>
            </div>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            {/* Scrolling Redacted Live Log Feed */}
            <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-3">
              <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
                <Terminal className="h-3.5 w-3.5 text-cyan-400" />
                Live Crawl Logs (Redacted)
              </div>
              <div className="h-52 overflow-y-auto space-y-1 font-mono text-xs">
                {logs.length === 0 ? (
                  <p className="text-slate-600">
                    {active.error_summary ?? "Waiting for live SSE log events..."}
                  </p>
                ) : (
                  logs.map((line) => (
                    <div
                      key={line.id}
                      className={line.level === "warn" ? "text-amber-300" : "text-slate-300"}
                    >
                      <span className="text-slate-600">[{line.level}]</span> {line.message}
                    </div>
                  ))
                )}
              </div>
            </div>

            {/* Latest Live Screenshot */}
            <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-3">
              <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                Latest Screenshot
              </div>
              {latestShotId ? (
                <img
                  src={`/api/projects/${encodeURIComponent(project.id)}/artifacts/${encodeURIComponent(latestShotId)}`}
                  alt="Latest explored page screenshot"
                  className="max-h-52 w-full rounded-lg border border-slate-800 object-cover"
                />
              ) : (
                <div className="flex h-52 items-center justify-center rounded-lg border border-dashed border-slate-800 text-xs text-slate-600">
                  No screenshot captured yet in this crawl.
                </div>
              )}
            </div>
          </div>

          {sessions.length > 1 && (
            <div className="border-t border-slate-800 pt-3">
              <h3 className="text-xs font-medium uppercase tracking-wider text-slate-400">
                Previous Crawl Sessions
              </h3>
              <ul className="mt-2 space-y-1 text-xs">
                {sessions.slice(1, 6).map((s) => (
                  <li
                    key={s.id}
                    className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/50 px-3 py-1.5"
                  >
                    <button
                      type="button"
                      onClick={() => setActive(s)}
                      className="font-mono text-cyan-300 hover:underline"
                    >
                      {s.entry_url}
                    </button>
                    <span className="text-slate-400">
                      {s.status} · {s.pages_visited} pages
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
