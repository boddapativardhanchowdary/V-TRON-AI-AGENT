import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Boxes, GitFork, Sparkles } from "lucide-react";
import {
  ApiError,
  vtronApi,
  type KnowledgeMapSummaryResponse,
  type ModuleResponse,
  type WorkflowResponse,
} from "../api/client";
import { CodeChip, RiskBadge } from "./Badges";

interface ModulesWorkflowsPanelProps {
  projectId: string;
}

export function ModulesWorkflowsPanel({ projectId }: ModulesWorkflowsPanelProps) {
  const [maps, setMaps] = useState<KnowledgeMapSummaryResponse[]>([]);
  const [selectedMapId, setSelectedMapId] = useState<string>("");
  const [modules, setModules] = useState<ModuleResponse[]>([]);
  const [workflows, setWorkflows] = useState<WorkflowResponse[]>([]);
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadData = useCallback(
    async (mapId?: string) => {
      setLoading(true);
      setError(null);
      try {
        const [mods, wfs] = await Promise.all([
          vtronApi.listModules(projectId, mapId || null),
          vtronApi.listWorkflows(projectId, mapId || null),
        ]);
        setModules(mods);
        setWorkflows(wfs);
      } catch (err) {
        setError(
          err instanceof ApiError
            ? `${err.errorCode}: ${err.message}`
            : "Failed to load modules and workflows."
        );
      } finally {
        setLoading(false);
      }
    },
    [projectId]
  );

  useEffect(() => {
    let active = true;
    vtronApi
      .listKnowledgeMaps(projectId)
      .then((list) => {
        if (!active) return;
        setMaps(list);
        const latest = list.find((m) => m.is_latest) ?? list[0];
        const initialId = latest?.id ?? "";
        setSelectedMapId(initialId);
        void loadData(initialId);
      })
      .catch(() => {
        if (active) void loadData();
      });
    return () => {
      active = false;
    };
  }, [projectId, loadData]);

  async function handleRunUnderstanding() {
    setRunning(true);
    setError(null);
    setNotice(null);
    try {
      const res = await vtronApi.understandApplication(projectId, {
        knowledge_map_id: selectedMapId || null,
      });
      setModules(res.modules);
      setWorkflows(res.workflows);
      setNotice(
        `Identified ${res.modules_count} module(s), ${res.workflows_count} workflow(s), and ${res.traceability_links_count} traceability link(s).`
      );
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Understanding failed."
      );
    } finally {
      setRunning(false);
    }
  }

  const moduleById = new Map(modules.map((m) => [m.id, m]));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/75 px-4 py-3">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <Boxes className="h-4 w-4 text-cyan-400" />
          <span className="font-semibold text-slate-100">Application Understanding</span>
          {maps.length > 0 && (
            <select
              aria-label="Knowledge Map for understanding"
              value={selectedMapId}
              onChange={(e) => {
                setSelectedMapId(e.target.value);
                void loadData(e.target.value);
              }}
              className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 font-mono text-xs text-slate-200"
            >
              {maps.map((m) => (
                <option key={m.id} value={m.id}>
                  Map v{m.version} {m.is_latest ? "(latest)" : ""}
                </option>
              ))}
            </select>
          )}
        </div>
        <button
          type="button"
          disabled={running}
          onClick={() => void handleRunUnderstanding()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-60"
        >
          <Sparkles className="h-3.5 w-3.5" />
          {running ? "Analyzing..." : "Run Understanding"}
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
      {loading && <div className="text-xs text-slate-400">Loading modules &amp; workflows...</div>}

      {/* Modules Grid */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
          Discovered Modules ({modules.length})
        </h2>
        {modules.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/50 px-6 py-10 text-center text-sm text-slate-400">
            No modules synthesized yet. Click &quot;Run Understanding&quot; after exploring the app.
          </div>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {modules.map((mod) => (
              <article
                key={mod.id}
                className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <CodeChip code={mod.module_code} />
                      <h3 className="font-semibold text-slate-100">{mod.name}</h3>
                    </div>
                    <div className="text-xs text-slate-400">
                      {mod.page_node_ids.length} page(s)
                    </div>
                  </div>
                  <RiskBadge level={mod.risk_level} />
                </div>
                {mod.description && <p className="text-xs text-slate-300">{mod.description}</p>}
                {mod.business_purpose && (
                  <p className="text-xs text-slate-400">
                    <span className="font-medium text-slate-300">Purpose:</span> {mod.business_purpose}
                  </p>
                )}
                {mod.inferred_validations.length > 0 && (
                  <div className="space-y-1">
                    <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
                      Inferred Validations
                    </div>
                    <ul className="flex flex-wrap gap-1.5">
                      {mod.inferred_validations.map((val, idx) => (
                        <li
                          key={`${mod.id}-iv-${idx}`}
                          className="rounded border border-emerald-800/70 bg-emerald-950/40 px-2 py-0.5 text-[11px] text-emerald-200"
                        >
                          {val}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {mod.missing_validation_hints.length > 0 && (
                  <div className="rounded-lg border border-amber-700/60 bg-amber-950/30 p-2.5 space-y-1">
                    <div className="flex items-center gap-1.5 text-[11px] font-semibold text-amber-200">
                      <AlertCircle className="h-3.5 w-3.5" />
                      Missing Validation Hints
                    </div>
                    <ul className="list-disc pl-4 text-[11px] text-amber-100/90 space-y-0.5">
                      {mod.missing_validation_hints.map((hint, idx) => (
                        <li key={`${mod.id}-mv-${idx}`}>{hint}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </article>
            ))}
          </div>
        )}
      </section>

      {/* Workflows Table */}
      <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/75">
        <div className="flex items-center gap-2 border-b border-slate-800 px-5 py-3.5">
          <GitFork className="h-4 w-4 text-indigo-400" />
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Workflows ({workflows.length})
          </h2>
        </div>
        {workflows.length === 0 ? (
          <div className="px-6 py-8 text-center text-sm text-slate-500">
            No workflows extracted yet.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 bg-slate-950/60 text-[11px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-4 py-2.5">Code</th>
                  <th className="px-3 py-2.5">Workflow</th>
                  <th className="px-3 py-2.5">Module</th>
                  <th className="px-3 py-2.5">Criticality</th>
                  <th className="px-3 py-2.5">Ordered Pages</th>
                  <th className="px-4 py-2.5">Integration Points</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {workflows.map((wf) => {
                  const mod = wf.module_id ? moduleById.get(wf.module_id) : undefined;
                  return (
                    <tr key={wf.id} className="align-top hover:bg-slate-800/35">
                      <td className="px-4 py-3">
                        <CodeChip code={wf.workflow_code} />
                      </td>
                      <td className="px-3 py-3">
                        <div className="font-medium text-slate-100">{wf.name}</div>
                        <div className="mt-0.5 text-slate-400">{wf.description}</div>
                        {wf.preconditions_text && (
                          <div className="mt-1 text-[11px] text-slate-500">
                            Pre: {wf.preconditions_text}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-3">
                        {mod ? <CodeChip code={mod.module_code} /> : <span className="text-slate-500">—</span>}
                      </td>
                      <td className="px-3 py-3">
                        <RiskBadge level={wf.business_criticality} />
                      </td>
                      <td className="px-3 py-3 font-mono text-[11px] text-slate-300">
                        {wf.ordered_page_ids.length} step(s)
                      </td>
                      <td className="px-4 py-3">
                        {wf.integration_points.length === 0 ? (
                          <span className="text-slate-500">—</span>
                        ) : (
                          <div className="flex flex-wrap gap-1">
                            {wf.integration_points.map((pt, idx) => (
                              <span
                                key={`${wf.id}-ip-${idx}`}
                                className="rounded border border-indigo-700/60 bg-indigo-950/50 px-1.5 py-0.5 text-[10px] text-indigo-200"
                              >
                                {pt}
                              </span>
                            ))}
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
