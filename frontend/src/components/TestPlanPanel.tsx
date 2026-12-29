import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, ClipboardList, Sparkles, XCircle } from "lucide-react";
import {
  ApiError,
  vtronApi,
  type BrowserEngine,
  type TestPlanResponse,
} from "../api/client";
import { CodeChip, PriorityBadge } from "./Badges";

interface TestPlanPanelProps {
  projectId: string;
}

const ALL_CAPABILITIES = [
  "functional",
  "ui",
  "positive",
  "negative",
  "boundary_value",
  "api",
  "database",
  "integration",
  "exploratory",
  "regression",
  "cross_browser",
  "usability",
] as const;

const BROWSER_OPTIONS: BrowserEngine[] = ["chromium", "firefox", "webkit"];

export function TestPlanPanel({ projectId }: TestPlanPanelProps) {
  const [plans, setPlans] = useState<TestPlanResponse[]>([]);
  const [selectedPlanId, setSelectedPlanId] = useState<string>("");
  const [runAi, setRunAi] = useState(false);
  const [browsers, setBrowsers] = useState<BrowserEngine[]>(["chromium"]);
  const [loading, setLoading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadPlans = useCallback(async () => {
    setLoading(true);
    try {
      const list = await vtronApi.listTestPlans(projectId);
      setPlans(list);
      if (list.length > 0) {
        setSelectedPlanId((prev) => (prev && list.some((p) => p.id === prev) ? prev : list[0].id));
      }
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to load test plans."
      );
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadPlans();
  }, [loadPlans]);

  function toggleBrowser(browser: BrowserEngine) {
    setBrowsers((prev) =>
      prev.includes(browser) ? prev.filter((b) => b !== browser) : [...prev, browser]
    );
  }

  async function handleGenerate() {
    setGenerating(true);
    setError(null);
    setNotice(null);
    try {
      const created = await vtronApi.generateTestPlan(projectId, {
        requested_browsers: browsers.length > 0 ? browsers : ["chromium"],
        run_ai: runAi,
      });
      setPlans((prev) => [created, ...prev]);
      setSelectedPlanId(created.id);
      setNotice(`Generated ${created.plan_code}: ${created.title}`);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Plan generation failed."
      );
    } finally {
      setGenerating(false);
    }
  }

  const activePlan = plans.find((p) => p.id === selectedPlanId) ?? plans[0] ?? null;

  return (
    <div className="space-y-6">
      {/* Controls */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-800 bg-slate-900/75 px-4 py-3">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <ClipboardList className="h-4 w-4 text-cyan-400" />
          <span className="font-semibold text-slate-100">Test Plans</span>
          {plans.length > 0 && (
            <select
              aria-label="Select test plan"
              value={activePlan?.id ?? ""}
              onChange={(e) => setSelectedPlanId(e.target.value)}
              className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 font-mono text-xs text-slate-200"
            >
              {plans.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.plan_code} — {p.status}
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 text-xs text-slate-300">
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
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={runAi}
              onChange={(e) => setRunAi(e.target.checked)}
            />
            run_ai
          </label>
          <button
            type="button"
            disabled={generating}
            onClick={() => void handleGenerate()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-60"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {generating ? "Generating..." : "Generate Plan"}
          </button>
        </div>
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
      {loading && <div className="text-xs text-slate-400">Loading test plans...</div>}

      {!activePlan ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/50 px-6 py-12 text-center text-sm text-slate-400">
          No test plans generated yet. Run Application Understanding and click &quot;Generate Plan&quot;.
        </div>
      ) : (
        <div className="space-y-6">
          {/* Plan Header */}
          <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <CodeChip code={activePlan.plan_code} />
                <h2 className="text-lg font-semibold text-slate-100">{activePlan.title}</h2>
              </div>
              <span className="rounded-full border border-indigo-700/70 bg-indigo-950/60 px-2.5 py-0.5 font-mono text-[11px] uppercase text-indigo-200">
                {activePlan.status}
              </span>
            </div>
            <p className="text-sm text-slate-300">{activePlan.strategy_summary}</p>
          </section>

          {/* 12-Capability Matrix */}
          <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/75">
            <div className="border-b border-slate-800 px-5 py-3.5">
              <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
                12-Capability Matrix
              </h3>
            </div>
            <div className="grid gap-3 p-5 sm:grid-cols-2 lg:grid-cols-3">
              {ALL_CAPABILITIES.map((cap) => {
                const entry = activePlan.capabilities[cap];
                const included = entry?.included ?? false;
                return (
                  <div
                    key={cap}
                    className={`rounded-xl border p-3.5 ${
                      included
                        ? "border-emerald-700/60 bg-emerald-950/25"
                        : "border-slate-800 bg-slate-950/50"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-semibold text-slate-100">{cap}</span>
                      {included ? (
                        <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-300">
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Included
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-[11px] text-slate-400">
                          <XCircle className="h-3.5 w-3.5" />
                          Excluded
                        </span>
                      )}
                    </div>
                    <p className="mt-1.5 text-xs text-slate-400">
                      {entry?.rationale || "No rationale provided."}
                    </p>
                  </div>
                );
              })}
            </div>
          </section>

          {/* Browser Matrix & Module Priorities */}
          <div className="grid gap-5 lg:grid-cols-2">
            <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/75">
              <div className="border-b border-slate-800 px-5 py-3">
                <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
                  Browser Matrix
                </h3>
              </div>
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 bg-slate-950/60 text-[11px] uppercase tracking-wider text-slate-400">
                  <tr>
                    <th className="px-4 py-2">Browser</th>
                    <th className="px-3 py-2">Available</th>
                    <th className="px-3 py-2">Selected</th>
                    <th className="px-4 py-2">Note</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {activePlan.browser_matrix.map((b) => (
                    <tr key={b.browser}>
                      <td className="px-4 py-2.5 font-mono font-semibold text-slate-200 capitalize">
                        {b.browser}
                      </td>
                      <td className="px-3 py-2.5">
                        <span className={b.available ? "text-emerald-300" : "text-slate-500"}>
                          {b.available ? "Yes" : "No"}
                        </span>
                      </td>
                      <td className="px-3 py-2.5">
                        <span className={b.selected ? "text-cyan-300 font-semibold" : "text-slate-500"}>
                          {b.selected ? "Selected" : "Skipped"}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-slate-400">{b.note || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>

            <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/75">
              <div className="border-b border-slate-800 px-5 py-3">
                <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
                  Module Priorities
                </h3>
              </div>
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 bg-slate-950/60 text-[11px] uppercase tracking-wider text-slate-400">
                  <tr>
                    <th className="px-4 py-2">Module</th>
                    <th className="px-3 py-2">Priority</th>
                    <th className="px-3 py-2 text-right">Target Cases</th>
                    <th className="px-4 py-2">Focus Areas</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {activePlan.module_priorities.map((mp) => (
                    <tr key={mp.module_id}>
                      <td className="px-4 py-2.5">
                        <CodeChip code={mp.module_code} />
                      </td>
                      <td className="px-3 py-2.5">
                        <PriorityBadge priority={mp.priority} />
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono text-slate-200">
                        {mp.target_case_count}
                      </td>
                      <td className="px-4 py-2.5 text-slate-400">
                        {mp.focus_areas.join(", ") || "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          </div>

          {/* Risks & Assumptions */}
          <div className="grid gap-5 md:grid-cols-2">
            <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-amber-300">
                Risk Areas ({activePlan.risk_areas.length})
              </h3>
              {activePlan.risk_areas.length === 0 ? (
                <p className="text-xs text-slate-500">None flagged.</p>
              ) : (
                <ul className="list-disc space-y-1 pl-4 text-xs text-slate-300">
                  {activePlan.risk_areas.map((r, i) => (
                    <li key={`risk-${i}`}>{r}</li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Assumptions ({activePlan.assumptions.length})
              </h3>
              {activePlan.assumptions.length === 0 ? (
                <p className="text-xs text-slate-500">None recorded.</p>
              ) : (
                <ul className="list-disc space-y-1 pl-4 text-xs text-slate-300">
                  {activePlan.assumptions.map((a, i) => (
                    <li key={`assump-${i}`}>{a}</li>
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
