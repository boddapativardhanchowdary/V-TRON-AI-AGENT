import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, GitBranch, Layers, Server, X } from "lucide-react";
import {
  vtronApi,
  type KnowledgeMapDetailResponse,
  type KnowledgeMapSummaryResponse,
  type PageNodeResponse,
} from "../api/client";
import { InjectionBadge } from "./Badges";

interface KnowledgeMapPanelProps {
  projectId: string;
  preferredMapId?: string | null;
}

const SAFETY_FLAG_STYLES: Record<string, string> = {
  safe: "border-emerald-700/60 bg-emerald-950/50 text-emerald-300",
  submit: "border-sky-700/60 bg-sky-950/50 text-sky-200",
  auth: "border-amber-700/60 bg-amber-950/50 text-amber-200",
  destructive_suspect: "border-rose-600/80 bg-rose-950/70 text-rose-200",
  payment_suspect: "border-fuchsia-600/80 bg-fuchsia-950/70 text-fuchsia-200",
};

export function KnowledgeMapPanel({ projectId, preferredMapId }: KnowledgeMapPanelProps) {
  const [maps, setMaps] = useState<KnowledgeMapSummaryResponse[]>([]);
  const [selectedMapId, setSelectedMapId] = useState<string | null>(preferredMapId ?? null);
  const [detail, setDetail] = useState<KnowledgeMapDetailResponse | null>(null);
  const [selectedPage, setSelectedPage] = useState<PageNodeResponse | null>(null);
  const [drawerShotId, setDrawerShotId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const loadMaps = useCallback(async () => {
    try {
      const list = await vtronApi.listKnowledgeMaps(projectId);
      setMaps(list);
      if (preferredMapId && list.some((m) => m.id === preferredMapId)) {
        setSelectedMapId(preferredMapId);
      } else if (list.length > 0) {
        const latest = list.find((m) => m.is_latest) ?? list[0];
        setSelectedMapId((prev) => (prev && list.some((m) => m.id === prev) ? prev : latest.id));
      }
    } catch {
      // handled cleanly
    }
  }, [projectId, preferredMapId]);

  useEffect(() => {
    void loadMaps();
  }, [loadMaps]);

  useEffect(() => {
    if (!selectedMapId) return;
    let active = true;
    setLoading(true);
    vtronApi
      .getKnowledgeMap(projectId, selectedMapId, 0, 50)
      .then((res) => {
        if (!active) return;
        setDetail(res);
        setSelectedPage(res.page_nodes[0] ?? null);
      })
      .catch(() => {
        if (active) setDetail(null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [projectId, selectedMapId]);

  if (maps.length === 0) {
    return (
      <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/50 px-6 py-12 text-center text-sm text-slate-400">
        No Knowledge Map snapshots yet. Run an exploration crawl to populate pages, interactive elements, workflow edges, and discovered APIs.
      </div>
    );
  }

  const pageLabelById = new Map(
    (detail?.page_nodes ?? []).map((p) => [p.id, p.url_template])
  );
  const visibleElements = selectedPage
    ? (detail?.interactive_elements ?? []).filter((el) => el.page_node_id === selectedPage.id)
    : detail?.interactive_elements ?? [];

  return (
    <div className="space-y-6">
      {/* Version Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/75 px-4 py-3">
        <div className="flex items-center gap-2 text-sm text-slate-200">
          <Layers className="h-4 w-4 text-cyan-400" />
          <span className="font-semibold">Knowledge Map Version</span>
          <select
            aria-label="Knowledge Map version"
            value={selectedMapId ?? ""}
            onChange={(e) => setSelectedMapId(e.target.value)}
            className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 font-mono text-xs text-slate-100"
          >
            {maps.map((m) => (
              <option key={m.id} value={m.id}>
                v{m.version} {m.is_latest ? "(latest)" : ""} — {m.stats.page_count ?? 0} pages
              </option>
            ))}
          </select>
        </div>
        {detail && (
          <div className="flex items-center gap-4 text-xs text-slate-400">
            <span>{detail.total_pages} pages</span>
            <span>{detail.total_elements} elements</span>
            <span>{detail.total_edges} edges</span>
            <span>{detail.total_apis} APIs</span>
          </div>
        )}
      </div>

      {loading && <div className="text-xs text-slate-400">Loading snapshot...</div>}

      {detail && (
        <>
          {/* Page Nodes List */}
          <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Discovered Pages (`page_nodes` — `untrusted_derived`)
            </h3>
            <div className="divide-y divide-slate-800/80 rounded-lg border border-slate-800">
              {detail.page_nodes.map((node) => (
                <div
                  key={node.id}
                  onClick={() => setSelectedPage(node)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") setSelectedPage(node);
                  }}
                  className={`flex flex-wrap items-center justify-between gap-3 px-4 py-3 cursor-pointer transition ${
                    selectedPage?.id === node.id ? "bg-slate-800/70" : "hover:bg-slate-800/40"
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm text-cyan-300">{node.url_template}</span>
                      <span className="rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-[10px] uppercase text-slate-300">
                        {node.page_type}
                      </span>
                      {node.injection_suspect && <InjectionBadge />}
                      <span className="rounded border border-slate-700/80 px-1.5 py-0.5 text-[10px] font-mono text-slate-500">
                        {node.trust_level}
                      </span>
                    </div>
                    <div className="mt-0.5 truncate text-xs text-slate-400">
                      {node.title ?? "Untitled"} · HTTP {node.http_status} · depth {node.depth}
                    </div>
                  </div>
                  {node.screenshot_artifact_id && (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setDrawerShotId(node.screenshot_artifact_id ?? null);
                      }}
                      className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-800"
                    >
                      View Screenshot
                    </button>
                  )}
                </div>
              ))}
            </div>
          </section>

          {/* Interactive Elements Table */}
          <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Interactive Elements{" "}
              {selectedPage ? `— ${selectedPage.url_template}` : ""} ({visibleElements.length})
            </h3>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-2 pr-3">Ref</th>
                    <th className="py-2 pr-3">Role</th>
                    <th className="py-2 pr-3">Kind</th>
                    <th className="py-2 pr-3">Accessible Name</th>
                    <th className="py-2">Safety Flag</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {visibleElements.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="py-4 text-slate-500">
                        No interactive elements extracted for this page.
                      </td>
                    </tr>
                  ) : (
                    visibleElements.map((el) => (
                      <tr key={el.id}>
                        <td className="py-2 pr-3 font-mono text-cyan-300">{el.element_ref}</td>
                        <td className="py-2 pr-3 text-slate-300">{el.role}</td>
                        <td className="py-2 pr-3 text-slate-400">{el.element_kind}</td>
                        <td className="py-2 pr-3 max-w-xs truncate text-slate-200">
                          {el.accessible_name || "—"}
                        </td>
                        <td className="py-2">
                          <span
                            className={`inline-flex rounded border px-1.5 py-0.5 font-mono text-[11px] ${
                              SAFETY_FLAG_STYLES[el.safety_flag] ?? SAFETY_FLAG_STYLES.safe
                            }`}
                          >
                            {el.safety_flag}
                          </span>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Workflow Edges */}
            <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
              <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
                <GitBranch className="h-3.5 w-3.5 text-cyan-400" />
                Workflow Edges ({detail.workflow_edges.length})
              </h3>
              {detail.workflow_edges.length === 0 ? (
                <p className="text-xs text-slate-500">No navigation edges observed.</p>
              ) : (
                <ul className="space-y-2 text-xs">
                  {detail.workflow_edges.map((edge) => (
                    <li
                      key={edge.id}
                      className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 font-mono text-slate-300"
                    >
                      <span className="text-cyan-300">
                        {pageLabelById.get(edge.from_page_id) ?? edge.from_page_id.slice(0, 8)}
                      </span>{" "}
                      <span className="text-slate-500">→ [{edge.action_type}] →</span>{" "}
                      <span className="text-emerald-300">
                        {pageLabelById.get(edge.to_page_id) ?? edge.to_page_id.slice(0, 8)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {/* Discovered API Endpoints */}
            <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
              <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
                <Server className="h-3.5 w-3.5 text-emerald-400" />
                Discovered API Endpoints ({detail.api_endpoints.length})
              </h3>
              {detail.api_endpoints.length === 0 ? (
                <p className="text-xs text-slate-500">No JSON/API endpoints observed.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-800 text-slate-400">
                      <tr>
                        <th className="py-1.5 pr-2">Method</th>
                        <th className="py-1.5 pr-2">Path Template</th>
                        <th className="py-1.5 pr-2">Safety</th>
                        <th className="py-1.5">Request Keys</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60">
                      {detail.api_endpoints.map((api) => (
                        <tr key={api.id}>
                          <td className="py-2 pr-2 font-mono font-semibold text-cyan-300">
                            {api.method}
                          </td>
                          <td className="py-2 pr-2 font-mono text-slate-200">
                            {api.path_template}
                          </td>
                          <td className="py-2 pr-2 font-mono text-[11px] text-slate-300">
                            {api.safety_class}
                          </td>
                          <td className="py-2 font-mono text-[11px] text-slate-400">
                            {(api.request_keys ?? []).join(", ") || "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>

          {/* Screenshot Drawer */}
          {drawerShotId && (
            <div
              role="dialog"
              aria-label="Screenshot drawer"
              className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-6"
              onClick={() => setDrawerShotId(null)}
            >
              <div
                className="max-w-4xl w-full rounded-2xl border border-slate-700 bg-slate-900 p-4 space-y-3"
                onClick={(e) => e.stopPropagation()}
              >
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-200">
                    <AlertTriangle className="h-4 w-4 text-amber-400" />
                    Captured Page Screenshot (Untrusted Target Pixels)
                  </span>
                  <button
                    type="button"
                    aria-label="Close screenshot drawer"
                    onClick={() => setDrawerShotId(null)}
                    className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
                <img
                  src={`/api/projects/${encodeURIComponent(projectId)}/artifacts/${encodeURIComponent(drawerShotId)}`}
                  alt="Page screenshot preview"
                  className="w-full rounded-lg border border-slate-800"
                />
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
