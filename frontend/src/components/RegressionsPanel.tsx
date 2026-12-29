import { useCallback, useEffect, useState, type FormEvent } from "react";
import { AlertTriangle, GitCompare, Layers, Play, Plus } from "lucide-react";
import {
  ApiError,
  vtronApi,
  type DiffChangeType,
  type DiffFindingResponse,
  type KnowledgeMapSummaryResponse,
  type RegressionSuiteResponse,
  type RegressionSuiteType,
} from "../api/client";
import { CodeChip, RiskBadge } from "./Badges";

interface RegressionsPanelProps {
  projectId: string;
}

const ALL_DIFF_TYPES: DiffChangeType[] = [
  "page_added",
  "page_removed",
  "element_added",
  "element_removed",
  "form_changed",
  "workflow_changed",
  "api_changed",
  "ui_layout_shift",
];

export function RegressionsPanel({ projectId }: RegressionsPanelProps) {
  const [maps, setMaps] = useState<KnowledgeMapSummaryResponse[]>([]);
  const [baseMapId, setBaseMapId] = useState("");
  const [targetMapId, setTargetMapId] = useState("");
  const [diffs, setDiffs] = useState<DiffFindingResponse[] | null>(null);
  const [diffFilter, setDiffFilter] = useState<string>("");
  const [comparing, setComparing] = useState(false);

  const [suites, setSuites] = useState<RegressionSuiteResponse[]>([]);
  const [suiteName, setSuiteName] = useState("");
  const [suiteDesc, setSuiteDesc] = useState("");
  const [suiteType, setSuiteType] = useState<RegressionSuiteType>("change_impact");
  const [manualCaseIdsText, setManualCaseIdsText] = useState("");
  const [building, setBuilding] = useState(false);
  const [runningSuiteId, setRunningSuiteId] = useState<string | null>(null);

  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    try {
      const [mapList, suiteList] = await Promise.all([
        vtronApi.listKnowledgeMaps(projectId),
        vtronApi.listRegressions(projectId),
      ]);
      setMaps(mapList);
      setSuites(suiteList);
      if (mapList.length >= 2) {
        setBaseMapId((prev) => prev || mapList[1].id);
        setTargetMapId((prev) => prev || mapList[0].id);
      } else if (mapList.length === 1) {
        setBaseMapId((prev) => prev || mapList[0].id);
        setTargetMapId((prev) => prev || mapList[0].id);
      }
    } catch (err) {
      setError(
        err instanceof ApiError
          ? `${err.errorCode}: ${err.message}`
          : "Failed to load regression data."
      );
    }
  }, [projectId]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleCompareDiffs() {
    if (!baseMapId || !targetMapId) {
      setError("Select both a base and target Knowledge Map snapshot.");
      return;
    }
    setComparing(true);
    setError(null);
    try {
      const findings = await vtronApi.getSnapshotDiffs(projectId, baseMapId, targetMapId);
      setDiffs(findings);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Diff comparison failed."
      );
    } finally {
      setComparing(false);
    }
  }

  async function handleBuildSuite(e: FormEvent) {
    e.preventDefault();
    setBuilding(true);
    setError(null);
    setNotice(null);
    const manualIds = manualCaseIdsText
      .split(/[\s,]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    try {
      const res = await vtronApi.buildRegressionSuite(projectId, {
        name: suiteName.trim() || null,
        description: suiteDesc.trim(),
        suite_type: suiteType,
        base_knowledge_map_id: baseMapId || null,
        target_knowledge_map_id: targetMapId || null,
        manual_test_case_ids: manualIds,
      });
      setNotice(
        `Built suite "${res.suite.name}" with ${res.suite.cases.length} case(s) · ${res.flaky_case_ids.length} flaky flagged.`
      );
      setSuiteName("");
      setSuiteDesc("");
      setManualCaseIdsText("");
      await loadData();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Suite build failed."
      );
    } finally {
      setBuilding(false);
    }
  }

  async function handleRunSuite(suiteId: string) {
    setRunningSuiteId(suiteId);
    setError(null);
    setNotice(null);
    try {
      const res = await vtronApi.runRegressionSuite(projectId, suiteId, {
        browser_matrix: ["chromium"],
      });
      setNotice(
        `Suite run ${res.status}: ${res.passed_count} PASS / ${res.failed_count} FAIL / ${res.blocked_count} BLOCKED (${res.total_cases} total).`
      );
      await loadData();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Suite run failed."
      );
    } finally {
      setRunningSuiteId(null);
    }
  }

  const visibleDiffs = (diffs ?? []).filter(
    (d) => !diffFilter || d.change_type === diffFilter
  );

  return (
    <div className="space-y-6">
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

      {/* Snapshot Diff Comparator */}
      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <GitCompare className="h-4 w-4 text-cyan-400" />
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
              Knowledge Map Diff Comparator (8 Change Types)
            </h2>
          </div>
          <button
            type="button"
            disabled={comparing || maps.length === 0}
            onClick={() => void handleCompareDiffs()}
            className="rounded-lg bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
          >
            {comparing ? "Comparing..." : "Compare Snapshots"}
          </button>
        </div>

        <div className="grid gap-3 sm:grid-cols-3 text-xs">
          <div>
            <label className="mb-1 block text-slate-400" htmlFor="diff-base-map">
              Base Snapshot
            </label>
            <select
              id="diff-base-map"
              value={baseMapId}
              onChange={(e) => setBaseMapId(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-200"
            >
              {maps.length === 0 && <option value="">No maps</option>}
              {maps.map((m) => (
                <option key={m.id} value={m.id}>
                  v{m.version} {m.is_latest ? "(latest)" : ""} — {m.stats.page_count ?? 0}p
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-slate-400" htmlFor="diff-target-map">
              Target Snapshot
            </label>
            <select
              id="diff-target-map"
              value={targetMapId}
              onChange={(e) => setTargetMapId(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-200"
            >
              {maps.length === 0 && <option value="">No maps</option>}
              {maps.map((m) => (
                <option key={m.id} value={m.id}>
                  v{m.version} {m.is_latest ? "(latest)" : ""} — {m.stats.page_count ?? 0}p
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-slate-400" htmlFor="diff-type-filter">
              Filter Change Type
            </label>
            <select
              id="diff-type-filter"
              value={diffFilter}
              onChange={(e) => setDiffFilter(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-200"
            >
              <option value="">All 8 Types</option>
              {ALL_DIFF_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* All 8 Diff Type Count Chips */}
        {diffs && (
          <>
            <div className="flex flex-wrap gap-1.5">
              {ALL_DIFF_TYPES.map((dt) => {
                const count = diffs.filter((d) => d.change_type === dt).length;
                return (
                  <button
                    key={dt}
                    type="button"
                    onClick={() => setDiffFilter((prev) => (prev === dt ? "" : dt))}
                    className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] transition ${
                      diffFilter === dt
                        ? "border-cyan-500 bg-cyan-950/70 text-cyan-200"
                        : count > 0
                        ? "border-indigo-700/70 bg-indigo-950/40 text-indigo-200"
                        : "border-slate-800 bg-slate-950/50 text-slate-500"
                    }`}
                  >
                    {dt}: {count}
                  </button>
                );
              })}
            </div>

            {visibleDiffs.length === 0 ? (
              <p className="text-xs text-slate-500">No diff findings between the selected snapshots.</p>
            ) : (
              <div className="divide-y divide-slate-800/70 rounded-xl border border-slate-800 bg-slate-950/50">
                {visibleDiffs.map((f) => (
                  <div key={f.id} className="flex flex-wrap items-start justify-between gap-3 p-3.5 text-xs">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded border border-indigo-700/70 bg-indigo-950/60 px-1.5 py-0.5 font-mono text-[10px] text-indigo-200">
                          {f.change_type}
                        </span>
                        <RiskBadge level={f.severity} />
                        <span className="font-medium text-slate-100">{f.summary}</span>
                      </div>
                      {f.impacted_test_case_ids.length > 0 && (
                        <div className="font-mono text-[10px] text-slate-400">
                          Impacted cases: {f.impacted_test_case_ids.length}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </section>

      {/* Build Regression Suite Form */}
      <form
        onSubmit={(e) => void handleBuildSuite(e)}
        className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3"
      >
        <div className="flex items-center gap-2">
          <Plus className="h-4 w-4 text-emerald-400" />
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Build Regression Suite
          </h2>
        </div>
        <div className="grid gap-3 sm:grid-cols-3 text-xs">
          <input
            value={suiteName}
            onChange={(e) => setSuiteName(e.target.value)}
            placeholder="Suite name (optional)"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          />
          <select
            aria-label="Regression suite type"
            value={suiteType}
            onChange={(e) => setSuiteType(e.target.value as RegressionSuiteType)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
          >
            <option value="change_impact">change_impact</option>
            <option value="core_smoke">core_smoke</option>
            <option value="bug_retest">bug_retest</option>
            <option value="custom">custom</option>
          </select>
          <input
            value={manualCaseIdsText}
            onChange={(e) => setManualCaseIdsText(e.target.value)}
            placeholder="Manual case UUIDs (comma-sep)"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
          />
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <input
            value={suiteDesc}
            onChange={(e) => setSuiteDesc(e.target.value)}
            placeholder="Suite description..."
            className="min-w-[260px] flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
          />
          <button
            type="submit"
            disabled={building}
            className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            {building ? "Building..." : "Build Suite"}
          </button>
        </div>
      </form>

      {/* Suites List */}
      <section className="space-y-3">
        <div className="flex items-center gap-2">
          <Layers className="h-4 w-4 text-indigo-400" />
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Regression Suites ({suites.length})
          </h2>
        </div>
        {suites.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/50 px-6 py-10 text-center text-sm text-slate-400">
            No regression suites built yet.
          </div>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {suites.map((suite) => (
              <article
                key={suite.id}
                className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="font-semibold text-slate-100">{suite.name}</h3>
                      <span className="rounded border border-indigo-700/70 bg-indigo-950/60 px-1.5 py-0.5 font-mono text-[10px] text-indigo-200">
                        {suite.suite_type}
                      </span>
                    </div>
                    {suite.description && (
                      <p className="mt-1 text-xs text-slate-400">{suite.description}</p>
                    )}
                  </div>
                  <button
                    type="button"
                    disabled={runningSuiteId !== null}
                    onClick={() => void handleRunSuite(suite.id)}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-cyan-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
                  >
                    <Play className="h-3.5 w-3.5" />
                    {runningSuiteId === suite.id ? "Running..." : "Run Suite"}
                  </button>
                </div>

                {suite.flaky_case_ids.length > 0 && (
                  <div className="inline-flex items-center gap-1.5 rounded-lg border border-amber-600/70 bg-amber-950/50 px-2.5 py-1 text-[11px] font-medium text-amber-200">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    {suite.flaky_case_ids.length} flaky case(s) flagged
                  </div>
                )}

                <div className="flex flex-wrap gap-1.5">
                  {suite.cases.map((c) => (
                    <span
                      key={`${suite.id}-${c.test_case_id}`}
                      className="inline-flex items-center gap-1 rounded border border-slate-800 bg-slate-950 px-1.5 py-0.5 text-[10px] text-slate-300"
                    >
                      <CodeChip code={c.tc_code} />
                      <span className="font-mono text-slate-500">{c.inclusion_reason}</span>
                    </span>
                  ))}
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
