import { useState } from "react";
import { GitCompareArrows, Play } from "lucide-react";
import {
  ApiError,
  vtronApi,
  type ProjectCompareItem,
  type ProjectSummaryResponse,
} from "../api/client";
import { EnvBadge } from "./Badges";
import { HorizontalCompareBar } from "./Charts";

interface CompareProjectsPageProps {
  projects: ProjectSummaryResponse[];
  onOpenProject: (projectId: string) => void;
}

export function CompareProjectsPage({ projects, onOpenProject }: CompareProjectsPageProps) {
  const [selectedIds, setSelectedIds] = useState<string[]>(() =>
    projects.slice(0, 2).map((p) => p.id)
  );
  const [items, setItems] = useState<ProjectCompareItem[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function toggle(id: string) {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  }

  async function handleCompare() {
    if (selectedIds.length < 2) {
      setError("Select at least 2 projects to run a side-by-side comparison.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await vtronApi.compareProjects(selectedIds);
      setItems(res.projects);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Comparison request failed."
      );
    } finally {
      setLoading(false);
    }
  }

  const maxCost = Math.max(0.01, ...(items ?? []).map((i) => i.llm_cost_usd));
  const maxBugs = Math.max(1, ...(items ?? []).map((i) => i.total_bugs));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2.5 text-2xl font-semibold tracking-tight text-slate-100">
            <GitCompareArrows className="h-6 w-6 text-indigo-400" />
            Compare Projects
          </h1>
          <p className="mt-0.5 text-sm text-slate-400">
            Select 2 or more projects to inspect pass rate, module coverage, defects, flakiness, and LLM cost side by side.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void handleCompare()}
          disabled={loading || selectedIds.length < 2}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-500 px-4 py-2 text-sm font-semibold text-white transition hover:bg-indigo-400 disabled:opacity-50"
        >
          <Play className="h-4 w-4" />
          {loading ? "Comparing..." : `Compare Selected (${selectedIds.length})`}
        </button>
      </div>

      {/* Selector */}
      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5">
        <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
          Select Projects
        </h2>
        {projects.length === 0 ? (
          <p className="text-sm text-slate-500">No projects registered yet.</p>
        ) : (
          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
            {projects.map((p) => {
              const checked = selectedIds.includes(p.id);
              return (
                <label
                  key={p.id}
                  className={`flex cursor-pointer items-center justify-between gap-3 rounded-xl border p-3 transition ${
                    checked
                      ? "border-indigo-500/80 bg-indigo-950/40"
                      : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                  }`}
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggle(p.id)}
                      aria-label={`Select ${p.name}`}
                    />
                    <span className="truncate text-sm font-medium text-slate-100">{p.name}</span>
                  </div>
                  <EnvBadge envType={p.primary_env_type} />
                </label>
              );
            })}
          </div>
        )}
      </section>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-700/70 bg-rose-950/60 px-4 py-2.5 text-sm text-rose-200">
          {error}
        </div>
      )}

      {items && items.length > 0 && (
        <>
          {/* Visual Bars */}
          <div className="grid gap-4 lg:grid-cols-3">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Pass Rate (%)
              </h3>
              {items.map((item) => (
                <HorizontalCompareBar
                  key={item.project_id}
                  label={item.project_name}
                  value={Number(item.pass_rate_pct.toFixed(1))}
                  max={100}
                  color="#10b981"
                  suffix="%"
                />
              ))}
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Module Coverage (%)
              </h3>
              {items.map((item) => (
                <HorizontalCompareBar
                  key={item.project_id}
                  label={item.project_name}
                  value={Number(item.module_coverage_pct.toFixed(1))}
                  max={100}
                  color="#22d3ee"
                  suffix="%"
                />
              ))}
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Total Defects / LLM Cost
              </h3>
              {items.map((item) => (
                <div key={item.project_id} className="space-y-1.5">
                  <HorizontalCompareBar
                    label={`${item.project_name} (bugs)`}
                    value={item.total_bugs}
                    max={maxBugs}
                    color="#f43f5e"
                  />
                  <HorizontalCompareBar
                    label={`${item.project_name} (cost)`}
                    value={Number(item.llm_cost_usd.toFixed(4))}
                    max={maxCost}
                    color="#818cf8"
                    suffix=" USD"
                  />
                </div>
              ))}
            </div>
          </div>

          {/* Side-by-Side Comparison Table */}
          <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/75">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-800 bg-slate-950/60 text-[11px] uppercase tracking-wider text-slate-400">
                  <tr>
                    <th className="px-5 py-3">Project</th>
                    <th className="px-3 py-3">Env</th>
                    <th className="px-3 py-3 text-right">Cases</th>
                    <th className="px-3 py-3 text-right">Pass / Fail / Blocked</th>
                    <th className="px-3 py-3 text-right">Pass Rate</th>
                    <th className="px-3 py-3 text-right">Coverage</th>
                    <th className="px-3 py-3 text-right">Bugs (Conf / Crit)</th>
                    <th className="px-3 py-3 text-right">Flaky</th>
                    <th className="px-3 py-3 text-right">LLM Cost</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80 font-mono text-xs">
                  {items.map((row) => (
                    <tr key={row.project_id} className="hover:bg-slate-800/40">
                      <td className="px-5 py-3.5 font-sans">
                        <button
                          type="button"
                          onClick={() => onOpenProject(row.project_id)}
                          className="font-medium text-cyan-300 hover:underline"
                        >
                          {row.project_name}
                        </button>
                      </td>
                      <td className="px-3 py-3.5 font-sans">
                        <EnvBadge envType={row.env_type} />
                      </td>
                      <td className="px-3 py-3.5 text-right text-slate-200">{row.total_cases}</td>
                      <td className="px-3 py-3.5 text-right">
                        <span className="text-emerald-300">{row.passed_cases}</span>
                        {" / "}
                        <span className="text-rose-300">{row.failed_cases}</span>
                        {" / "}
                        <span className="text-amber-300">{row.blocked_cases}</span>
                      </td>
                      <td className="px-3 py-3.5 text-right text-emerald-300">
                        {row.pass_rate_pct.toFixed(1)}%
                      </td>
                      <td className="px-3 py-3.5 text-right text-cyan-300">
                        {row.module_coverage_pct.toFixed(1)}%
                      </td>
                      <td className="px-3 py-3.5 text-right text-slate-200">
                        {row.total_bugs}{" "}
                        <span className="text-slate-400">
                          ({row.confirmed_bugs} /{" "}
                          <span className="text-rose-300">{row.critical_bugs}</span>)
                        </span>
                      </td>
                      <td className="px-3 py-3.5 text-right text-amber-200">
                        {row.flaky_cases_count}
                      </td>
                      <td className="px-3 py-3.5 text-right text-indigo-200">
                        ${row.llm_cost_usd.toFixed(4)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
