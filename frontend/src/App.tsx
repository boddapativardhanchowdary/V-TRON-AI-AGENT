import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  FolderPlus,
  GitCompareArrows,
  LayoutDashboard,
  LogOut,
  OctagonAlert,
  RotateCcw,
  Settings,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  ApiError,
  vtronApi,
  type ProjectDetailResponse,
  type ProjectSummaryResponse,
} from "./api/client";
import { AuthGate } from "./components/AuthGate";
import { CompareProjectsPage } from "./components/CompareProjectsPage";
import { DashboardView } from "./components/DashboardView";
import { ProjectDetailView } from "./components/ProjectDetailView";
import { ProjectWizard } from "./components/ProjectWizard";
import { SettingsAuditPage } from "./components/SettingsAuditPage";

type View =
  | { kind: "dashboard" }
  | { kind: "new_project" }
  | { kind: "compare" }
  | { kind: "settings" }
  | { kind: "project_detail"; projectId: string; initial?: ProjectDetailResponse };

export function App() {
  const queryClient = useQueryClient();
  const [view, setView] = useState<View>({ kind: "dashboard" });
  const [authenticated, setAuthenticated] = useState<boolean>(false);
  const [sessionChecked, setSessionChecked] = useState<boolean>(false);
  const [killSwitchEngaged, setKillSwitchEngaged] = useState<boolean>(false);
  const [killMsg, setKillMsg] = useState<string | null>(null);

  // Restore session-bound CSRF token cleanly across page reloads (Path=/api cookies)
  useEffect(() => {
    let cancelled = false;
    vtronApi
      .getSessionMe()
      .then(() => {
        if (!cancelled) {
          setAuthenticated(true);
          setSessionChecked(true);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setAuthenticated(false);
          setSessionChecked(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const summaryQuery = useQuery({
    queryKey: ["dashboard-summary"],
    queryFn: vtronApi.getDashboardSummary,
    enabled: authenticated,
    retry: false,
  });

  const detailQuery = useQuery({
    queryKey: ["project", view.kind === "project_detail" ? view.projectId : null],
    queryFn: () =>
      view.kind === "project_detail" ? vtronApi.getProject(view.projectId) : Promise.reject("n/a"),
    enabled: view.kind === "project_detail" && authenticated,
    initialData: view.kind === "project_detail" ? view.initial : undefined,
    retry: false,
  });

  useEffect(() => {
    if (summaryQuery.error instanceof ApiError && summaryQuery.error.status === 401) {
      setAuthenticated(false);
    }
  }, [summaryQuery.error]);

  if (!sessionChecked) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950 text-sm text-slate-400">
        Checking local operator session...
      </div>
    );
  }

  if (!authenticated) {
    return (
      <AuthGate
        onAuthenticated={() => {
          setAuthenticated(true);
          void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
        }}
      />
    );
  }

  if (summaryQuery.isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950 text-sm text-slate-400">
        Connecting to local Agent V-TRON runtime...
      </div>
    );
  }

  const summary = summaryQuery.data;
  if (!summary) {
    return (
      <AuthGate
        onAuthenticated={() => {
          setAuthenticated(true);
          void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
        }}
      />
    );
  }

  const spendToday =
    summary.daily_llm_cap_usd > 0 ? summary.daily_llm_spend_usd : summary.llm_cost_today_usd;
  const spendCap =
    summary.daily_llm_cap_usd > 0 ? summary.daily_llm_cap_usd : summary.daily_cost_cap_usd;

  async function handleKillSwitch() {
    if (
      !window.confirm(
        "Engage global kill switch? This cancels active jobs and terminates tracked browsers."
      )
    ) {
      return;
    }
    const res = await vtronApi.engageKillSwitch();
    setKillSwitchEngaged(res.engaged);
    setKillMsg(
      `Kill switch engaged — cancelled ${res.cancelled_jobs} job(s), terminated ${res.terminated_browsers} browser tree(s).`
    );
    void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
  }

  async function handleResetKillSwitch() {
    const res = await vtronApi.resetKillSwitch();
    setKillSwitchEngaged(res.engaged);
    setKillMsg("Kill switch latch reset. Autonomous operations may resume.");
    void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
  }

  async function handleSignOut() {
    await vtronApi.deleteSession();
    setAuthenticated(false);
    setView({ kind: "dashboard" });
    queryClient.clear();
  }

  function handleSelectProject(proj: ProjectSummaryResponse) {
    setView({ kind: "project_detail", projectId: proj.id });
  }

  const navItemClass = (active: boolean) =>
    `flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-xs font-medium transition ${
      active
        ? "bg-slate-800 text-cyan-300 ring-1 ring-cyan-500/30"
        : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
    }`;

  return (
    <div className="flex min-h-screen bg-slate-950 text-slate-100">
      {/* Left Navigation Sidebar */}
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-800/90 bg-slate-950 md:flex">
        <button
          type="button"
          onClick={() => setView({ kind: "dashboard" })}
          className="flex items-center gap-2.5 border-b border-slate-800/90 px-5 py-4 text-left"
        >
          <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-cyan-500/40 bg-cyan-950/70 text-cyan-300">
            <ShieldCheck className="h-4.5 w-4.5" />
          </div>
          <div>
            <div className="text-sm font-semibold leading-none tracking-tight">Agent V-TRON</div>
            <div className="mt-1 text-[10px] uppercase tracking-wider text-slate-500">
              Autonomous AI SDET
            </div>
          </div>
        </button>

        <nav aria-label="Main navigation" className="flex-1 space-y-1 p-3">
          <button
            type="button"
            onClick={() => setView({ kind: "dashboard" })}
            className={navItemClass(view.kind === "dashboard")}
          >
            <LayoutDashboard className="h-4 w-4" />
            Dashboard
          </button>
          <button
            type="button"
            onClick={() => setView({ kind: "new_project" })}
            className={navItemClass(view.kind === "new_project")}
          >
            <FolderPlus className="h-4 w-4" />
            New Project
          </button>
          <button
            type="button"
            onClick={() => setView({ kind: "compare" })}
            className={navItemClass(view.kind === "compare")}
          >
            <GitCompareArrows className="h-4 w-4" />
            Compare Projects
          </button>
          <button
            type="button"
            onClick={() => setView({ kind: "settings" })}
            className={navItemClass(view.kind === "settings")}
          >
            <Settings className="h-4 w-4" />
            Settings &amp; Audit
          </button>

          {summary.projects.length > 0 && (
            <div className="pt-5">
              <div className="px-3 pb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Recent Projects
              </div>
              <div className="space-y-0.5">
                {summary.projects.slice(0, 6).map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => handleSelectProject(p)}
                    className={`flex w-full items-center justify-between gap-2 rounded-lg px-3 py-1.5 text-left text-xs transition ${
                      view.kind === "project_detail" && view.projectId === p.id
                        ? "bg-slate-800/90 text-cyan-200"
                        : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
                    }`}
                  >
                    <span className="truncate">{p.name}</span>
                    {p.primary_env_type === "prod" && (
                      <span className="rounded bg-rose-950 px-1 py-0.5 text-[9px] font-bold uppercase text-rose-300">
                        prod
                      </span>
                    )}
                  </button>
                ))}
              </div>
            </div>
          )}
        </nav>

        <div className="border-t border-slate-800/80 p-3 text-[10px] text-slate-500">
          Phases 1–10 · Local Operator Console
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 border-b border-slate-800/90 bg-slate-950/90 backdrop-blur">
          <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-3">
            {/* Compact nav for narrow screens */}
            <div className="flex items-center gap-2 md:hidden">
              <button
                type="button"
                onClick={() => setView({ kind: "dashboard" })}
                className="text-sm font-semibold text-cyan-300"
              >
                Agent V-TRON
              </button>
              <button
                type="button"
                onClick={() => setView({ kind: "compare" })}
                className="rounded border border-slate-800 px-2 py-1 text-[11px] text-slate-300"
              >
                Compare
              </button>
              <button
                type="button"
                onClick={() => setView({ kind: "settings" })}
                className="rounded border border-slate-800 px-2 py-1 text-[11px] text-slate-300"
              >
                Audit
              </button>
            </div>

            <div className="hidden items-center gap-2 md:flex">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-indigo-700/60 bg-indigo-950/50 px-2.5 py-1 font-mono text-[11px] text-indigo-200">
                <Sparkles className="h-3 w-3 text-indigo-400" />
                {summary.llm_mode} · ${spendToday.toFixed(4)} / ${spendCap.toFixed(2)}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span
                data-testid="audit-integrity-badge"
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${
                  summary.audit_chain_valid
                    ? "border-emerald-700/70 bg-emerald-950/60 text-emerald-300"
                    : "border-rose-600 bg-rose-950/80 text-rose-200"
                }`}
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                {summary.audit_chain_valid ? "Audit Chain Valid" : "Audit Chain Broken"}
              </span>

              {killSwitchEngaged ? (
                <button
                  type="button"
                  onClick={() => void handleResetKillSwitch()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/80 bg-amber-950/70 px-3 py-1.5 text-xs font-semibold text-amber-200 transition hover:bg-amber-900/70"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  Reset Latch
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => void handleKillSwitch()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-700/80 bg-rose-950/60 px-3 py-1.5 text-xs font-semibold text-rose-200 transition hover:bg-rose-900/70"
                >
                  <OctagonAlert className="h-3.5 w-3.5" />
                  Kill Switch
                </button>
              )}

              <button
                type="button"
                onClick={() => void handleSignOut()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs text-slate-300 transition hover:bg-slate-800"
              >
                <LogOut className="h-3.5 w-3.5" />
                Sign Out
              </button>
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-7">
          {killMsg && (
            <div className="mb-6 flex items-center justify-between gap-3 rounded-lg border border-amber-600/70 bg-amber-950/50 px-4 py-2.5 text-sm text-amber-200">
              <span>{killMsg}</span>
              <button
                type="button"
                onClick={() => setKillMsg(null)}
                className="text-xs text-amber-300 hover:underline"
              >
                Dismiss
              </button>
            </div>
          )}

          {view.kind === "dashboard" && (
            <DashboardView
              summary={summary}
              onRefresh={() =>
                void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] })
              }
              onCreateProject={() => setView({ kind: "new_project" })}
              onCompareProjects={() => setView({ kind: "compare" })}
              onSelectProject={handleSelectProject}
            />
          )}

          {view.kind === "new_project" && (
            <ProjectWizard
              llmMode={summary.llm_mode}
              onCancel={() => setView({ kind: "dashboard" })}
              onCreated={(created) => {
                void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
                setView({ kind: "project_detail", projectId: created.id, initial: created });
              }}
            />
          )}

          {view.kind === "compare" && (
            <CompareProjectsPage
              projects={summary.projects}
              onOpenProject={(projectId) => setView({ kind: "project_detail", projectId })}
            />
          )}

          {view.kind === "settings" && (
            <SettingsAuditPage
              projects={summary.projects}
              killSwitchEngaged={killSwitchEngaged}
              onKillSwitchChanged={(engaged, message) => {
                setKillSwitchEngaged(engaged);
                setKillMsg(message);
                void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
              }}
            />
          )}

          {view.kind === "project_detail" && detailQuery.data && (
            <ProjectDetailView
              project={detailQuery.data}
              onBack={() => {
                void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
                setView({ kind: "dashboard" });
              }}
              onUpdated={(updated) => {
                queryClient.setQueryData(["project", updated.id], updated);
                void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
              }}
              onDeleted={() => {
                void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
                setView({ kind: "dashboard" });
              }}
            />
          )}
        </main>
      </div>
    </div>
  );
}
