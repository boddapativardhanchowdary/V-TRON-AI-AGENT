import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  CheckCircle2,
  Database,
  Link2,
  Play,
  Trash2,
  Webhook,
} from "lucide-react";
import {
  ApiError,
  vtronApi,
  type DbConnectionResponse,
  type DbEngine,
  type DbQueryResponse,
  type DbSchemaResponse,
  type EnvironmentResponse,
  type RetentionPruneResponse,
  type TraceabilityEdgeResponse,
  type WebhookConfigResponse,
  type WebhookDirection,
  type WebhookProvider,
} from "../api/client";

interface IntegrationsPanelProps {
  projectId: string;
  environments: EnvironmentResponse[];
}

export function IntegrationsPanel({ projectId, environments }: IntegrationsPanelProps) {
  const defaultEnvId = (environments.find((e) => e.is_default) ?? environments[0])?.id ?? "";

  // DB Connections state
  const [dbConns, setDbConns] = useState<DbConnectionResponse[]>([]);
  const [dbEnvId, setDbEnvId] = useState(defaultEnvId);
  const [dbEngine, setDbEngine] = useState<DbEngine>("sqlite");
  const [dbLabel, setDbLabel] = useState("");
  const [dbPathOrUrl, setDbPathOrUrl] = useState("");
  const [dbPassword, setDbPassword] = useState("");
  const [activeConnId, setActiveConnId] = useState<string | null>(null);
  const [schemaResult, setSchemaResult] = useState<DbSchemaResponse | null>(null);
  const [sqlText, setSqlText] = useState("SELECT 1 AS ok");
  const [queryResult, setQueryResult] = useState<DbQueryResponse | null>(null);

  // Webhooks state
  const [webhooks, setWebhooks] = useState<WebhookConfigResponse[]>([]);
  const [whProvider, setWhProvider] = useState<WebhookProvider>("github");
  const [whDirection, setWhDirection] = useState<WebhookDirection>("outbound");
  const [whUrl, setWhUrl] = useState("");
  const [whSecret, setWhSecret] = useState("");
  const [whEvents, setWhEvents] = useState("report.ready,bug.detected");

  // Traceability & Retention
  const [traceLinks, setTraceLinks] = useState<TraceabilityEdgeResponse[]>([]);
  const [pruneResult, setPruneResult] = useState<RetentionPruneResponse | null>(null);

  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    try {
      const [conns, whs, trace] = await Promise.all([
        vtronApi.listDbConnections(projectId),
        vtronApi.listWebhooks(projectId),
        vtronApi.getTraceability(projectId),
      ]);
      setDbConns(conns);
      setWebhooks(whs);
      setTraceLinks(trace.links);
      if (conns.length > 0 && !activeConnId) {
        setActiveConnId(conns[0].id);
      }
    } catch (err) {
      setError(
        err instanceof ApiError
          ? `${err.errorCode}: ${err.message}`
          : "Failed to load integrations."
      );
    }
  }, [projectId, activeConnId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function handleAddDb(e: FormEvent) {
    e.preventDefault();
    if (!dbEnvId || !dbLabel.trim() || !dbPathOrUrl.trim()) {
      setError("Environment, label, and connection target are required.");
      return;
    }
    setBusy("add-db");
    setError(null);
    setNotice(null);
    const config: Record<string, unknown> =
      dbEngine === "sqlite"
        ? { path: dbPathOrUrl.trim() }
        : { dsn: dbPathOrUrl.trim(), password: dbPassword || undefined };
    try {
      const created = await vtronApi.createDbConnection(projectId, {
        environment_id: dbEnvId,
        engine: dbEngine,
        label: dbLabel.trim(),
        connection_config: config,
        is_enabled: true,
      });
      setDbLabel("");
      setDbPathOrUrl("");
      setActiveConnId(created.id);
      setNotice(`Registered read-only DB connection "${created.label}".`);
      await loadAll();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to add DB connection."
      );
    } finally {
      setDbPassword("");
      setBusy(null);
    }
  }

  async function handleVerifyDb(connId: string) {
    setBusy(`verify-${connId}`);
    setError(null);
    setNotice(null);
    try {
      const res = await vtronApi.verifyDbConnection(projectId, connId);
      setNotice(`${res.message} (read_only_verified=${String(res.read_only_verified)})`);
      await loadAll();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "DB verification failed."
      );
    } finally {
      setBusy(null);
    }
  }

  async function handleSchema(connId: string) {
    setBusy(`schema-${connId}`);
    setError(null);
    try {
      const res = await vtronApi.introspectDbSchema(projectId, connId);
      setActiveConnId(connId);
      setSchemaResult(res);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Schema introspection failed."
      );
    } finally {
      setBusy(null);
    }
  }

  async function handleQuery() {
    if (!activeConnId) return;
    setBusy("query");
    setError(null);
    setQueryResult(null);
    try {
      const res = await vtronApi.queryDbReadonly(projectId, activeConnId, {
        sql: sqlText,
        limit: 50,
      });
      setQueryResult(res);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Query rejected or failed."
      );
    } finally {
      setBusy(null);
    }
  }

  async function handleDeleteDb(connId: string) {
    if (!window.confirm("Remove this DB connection?")) return;
    try {
      await vtronApi.deleteDbConnection(projectId, connId);
      if (activeConnId === connId) setActiveConnId(null);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Delete failed.");
    }
  }

  async function handleAddWebhook(e: FormEvent) {
    e.preventDefault();
    if (!whUrl.trim() || !whSecret) {
      setError("Webhook target URL and HMAC secret are required.");
      return;
    }
    setBusy("add-wh");
    setError(null);
    setNotice(null);
    try {
      await vtronApi.createWebhook(projectId, {
        provider: whProvider,
        direction: whDirection,
        target_url: whUrl.trim(),
        hmac_secret: whSecret,
        event_filters: whEvents
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        is_enabled: false,
      });
      setWhUrl("");
      setNotice("Webhook registered (disabled by default until explicitly enabled).");
      await loadAll();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Webhook creation failed."
      );
    } finally {
      setWhSecret("");
      setBusy(null);
    }
  }

  async function handleDeleteWebhook(webhookId: string) {
    if (!window.confirm("Delete this webhook config?")) return;
    try {
      await vtronApi.deleteWebhook(projectId, webhookId);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Delete failed.");
    }
  }

  async function handlePruneRetention() {
    setBusy("prune");
    setError(null);
    setNotice(null);
    try {
      const res = await vtronApi.pruneRetention(projectId);
      setPruneResult(res);
      setNotice(
        `Pruned ${res.pruned_artifacts_count} artifact(s), reclaimed ${res.reclaimed_bytes.toLocaleString()} bytes.`
      );
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Prune failed.");
    } finally {
      setBusy(null);
    }
  }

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

      {/* Read-Only DB Connections */}
      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Database className="h-4 w-4 text-cyan-400" />
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Opt-In Read-Only Database Connections ({dbConns.length})
          </h2>
        </div>

        <form onSubmit={(e) => void handleAddDb(e)} className="grid gap-2.5 sm:grid-cols-5 text-xs">
          <select
            aria-label="DB environment"
            value={dbEnvId}
            onChange={(e) => setDbEnvId(e.target.value)}
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-200"
          >
            {environments.map((env) => (
              <option key={env.id} value={env.id}>
                {env.name} ({env.env_type})
              </option>
            ))}
          </select>
          <select
            aria-label="DB engine"
            value={dbEngine}
            onChange={(e) => setDbEngine(e.target.value as DbEngine)}
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-2 font-mono text-slate-200"
          >
            <option value="sqlite">sqlite</option>
            <option value="postgres">postgres</option>
            <option value="mysql">mysql</option>
          </select>
          <input
            value={dbLabel}
            onChange={(e) => setDbLabel(e.target.value)}
            placeholder="Label (e.g. app_ro)"
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-100"
          />
          <input
            value={dbPathOrUrl}
            onChange={(e) => setDbPathOrUrl(e.target.value)}
            placeholder={dbEngine === "sqlite" ? "SQLite path" : "Read-only DSN"}
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-2 font-mono text-slate-100"
          />
          <div className="flex gap-2">
            {dbEngine !== "sqlite" && (
              <input
                type="password"
                autoComplete="new-password"
                value={dbPassword}
                onChange={(e) => setDbPassword(e.target.value)}
                placeholder="Password"
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-100"
              />
            )}
            <button
              type="submit"
              disabled={busy !== null}
              className="shrink-0 rounded-lg bg-cyan-500 px-3 py-2 font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
            >
              Add
            </button>
          </div>
        </form>

        {dbConns.length > 0 && (
          <div className="space-y-2">
            {dbConns.map((c) => (
              <div
                key={c.id}
                className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3 text-xs ${
                  activeConnId === c.id
                    ? "border-cyan-500/70 bg-cyan-950/20"
                    : "border-slate-800 bg-slate-950/60"
                }`}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-slate-100">{c.label}</span>
                  <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                    {c.engine}
                  </span>
                  {c.read_only_verified && (
                    <span className="inline-flex items-center gap-1 rounded-full border border-emerald-700/70 bg-emerald-950/60 px-2 py-0.5 text-[10px] text-emerald-300">
                      <CheckCircle2 className="h-3 w-3" />
                      RO verified
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleVerifyDb(c.id)}
                    className="rounded border border-emerald-700/70 bg-emerald-950/50 px-2.5 py-1 text-[11px] text-emerald-200 hover:bg-emerald-900/60"
                  >
                    Verify
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleSchema(c.id)}
                    className="rounded border border-indigo-700/70 bg-indigo-950/50 px-2.5 py-1 text-[11px] text-indigo-200 hover:bg-indigo-900/60"
                  >
                    Schema
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveConnId(c.id)}
                    className="rounded border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                  >
                    Query
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeleteDb(c.id)}
                    aria-label={`Delete ${c.label}`}
                    className="text-rose-400 hover:text-rose-300"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        {schemaResult && (
          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5 space-y-2 text-xs">
            <div className="font-semibold text-indigo-200">
              Schema ({schemaResult.tables.length} tables)
            </div>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {schemaResult.tables.map((t) => (
                <div key={t.name} className="rounded border border-slate-800 bg-slate-900/80 p-2.5">
                  <div className="font-mono font-semibold text-cyan-300">{t.name}</div>
                  <div className="mt-1 font-mono text-[10px] text-slate-400">
                    {t.columns.join(", ")}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {activeConnId && (
          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5 space-y-2.5 text-xs">
            <label className="block font-medium text-slate-300" htmlFor="ro-sql-input">
              AST-Guarded Read-Only SELECT Runner
            </label>
            <div className="flex gap-2">
              <input
                id="ro-sql-input"
                value={sqlText}
                onChange={(e) => setSqlText(e.target.value)}
                className="flex-1 rounded border border-slate-700 bg-slate-900 px-3 py-1.5 font-mono text-slate-100"
              />
              <button
                type="button"
                disabled={busy === "query"}
                onClick={() => void handleQuery()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3.5 py-1.5 font-semibold text-white hover:bg-indigo-400 disabled:opacity-50"
              >
                <Play className="h-3.5 w-3.5" />
                Run SELECT
              </button>
            </div>
            {queryResult && (
              <div className="overflow-x-auto">
                <div className="mb-1 font-mono text-[10px] text-slate-400">
                  {queryResult.row_count} row(s) in {queryResult.execution_ms}ms
                  {queryResult.truncated ? " (truncated)" : ""}
                </div>
                <table className="w-full text-left font-mono text-[11px]">
                  <thead className="border-b border-slate-800 text-slate-400">
                    <tr>
                      {queryResult.columns.map((col) => (
                        <th key={col} className="px-2 py-1">
                          {col}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60">
                    {queryResult.rows.map((row, idx) => (
                      <tr key={`qr-${idx}`}>
                        {row.map((cell, ci) => (
                          <td key={`qr-${idx}-${ci}`} className="px-2 py-1 text-slate-200">
                            {cell === null ? "NULL" : String(cell)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Webhooks CRUD */}
      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Webhook className="h-4 w-4 text-indigo-400" />
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Webhooks ({webhooks.length}) · Disabled by Default
          </h2>
        </div>

        <form onSubmit={(e) => void handleAddWebhook(e)} className="grid gap-2.5 sm:grid-cols-6 text-xs">
          <select
            aria-label="Webhook provider"
            value={whProvider}
            onChange={(e) => setWhProvider(e.target.value as WebhookProvider)}
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-200"
          >
            <option value="github">github</option>
            <option value="gitlab">gitlab</option>
            <option value="azure_devops">azure_devops</option>
            <option value="generic">generic</option>
          </select>
          <select
            aria-label="Webhook direction"
            value={whDirection}
            onChange={(e) => setWhDirection(e.target.value as WebhookDirection)}
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-200"
          >
            <option value="outbound">outbound</option>
            <option value="inbound">inbound</option>
          </select>
          <input
            type="url"
            value={whUrl}
            onChange={(e) => setWhUrl(e.target.value)}
            placeholder="https://ci.example.com/hook"
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-2 font-mono text-slate-100"
          />
          <input
            type="password"
            autoComplete="new-password"
            value={whSecret}
            onChange={(e) => setWhSecret(e.target.value)}
            placeholder="HMAC secret (write-only)"
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-100"
          />
          <input
            value={whEvents}
            onChange={(e) => setWhEvents(e.target.value)}
            placeholder="Event filters (comma-sep)"
            className="rounded border border-slate-700 bg-slate-950 px-2.5 py-2 font-mono text-slate-100"
          />
          <button
            type="submit"
            disabled={busy !== null}
            className="rounded-lg bg-indigo-500 px-3 py-2 font-semibold text-white hover:bg-indigo-400 disabled:opacity-50"
          >
            Add Hook
          </button>
        </form>

        {webhooks.length > 0 && (
          <div className="divide-y divide-slate-800/70 rounded-xl border border-slate-800 bg-slate-950/60 text-xs">
            {webhooks.map((w) => (
              <div key={w.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono font-semibold text-slate-200">{w.provider}</span>
                  <span className="rounded border border-slate-700 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                    {w.direction}
                  </span>
                  <span className="rounded border border-slate-700 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">
                    {w.is_enabled ? "enabled" : "disabled"}
                  </span>
                  <span className="font-mono text-[10px] text-slate-500">
                    {w.event_filters.join(", ") || "all"}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => void handleDeleteWebhook(w.id)}
                  aria-label={`Delete webhook ${w.id}`}
                  className="text-rose-400 hover:text-rose-300"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Traceability & Retention Prune */}
      <div className="grid gap-5 lg:grid-cols-[1fr_320px]">
        <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/75">
          <div className="flex items-center gap-2 border-b border-slate-800 px-5 py-3">
            <Link2 className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
              Traceability Links ({traceLinks.length})
            </h2>
          </div>
          <div className="max-h-72 overflow-auto">
            <table className="w-full text-left font-mono text-[11px]">
              <thead className="sticky top-0 border-b border-slate-800 bg-slate-950 text-[10px] uppercase text-slate-400">
                <tr>
                  <th className="px-4 py-2">Source</th>
                  <th className="px-3 py-2">Relation</th>
                  <th className="px-4 py-2">Target</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {traceLinks.length === 0 ? (
                  <tr>
                    <td colSpan={3} className="px-4 py-6 text-center font-sans text-slate-500">
                      No traceability links yet.
                    </td>
                  </tr>
                ) : (
                  traceLinks.map((link) => (
                    <tr key={link.id}>
                      <td className="px-4 py-2 text-slate-200">
                        {link.source_type}:<span className="text-slate-500">{link.source_id.slice(0, 8)}</span>
                      </td>
                      <td className="px-3 py-2 text-cyan-300">{link.relation}</td>
                      <td className="px-4 py-2 text-slate-200">
                        {link.target_type}:<span className="text-slate-500">{link.target_id.slice(0, 8)}</span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>

        <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Artifact Retention Prune
          </h2>
          <p className="text-xs text-slate-400">
            Removes expired artifacts outside retention while preserving pinned items and bug evidence.
          </p>
          <button
            type="button"
            disabled={busy === "prune"}
            onClick={() => void handlePruneRetention()}
            className="w-full rounded-lg border border-amber-600/80 bg-amber-950/60 px-3 py-2 text-xs font-semibold text-amber-200 hover:bg-amber-900/70 disabled:opacity-50"
          >
            {busy === "prune" ? "Pruning..." : "Run Retention Prune"}
          </button>
          {pruneResult && (
            <dl className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 font-mono text-[11px] space-y-1">
              <div className="flex justify-between">
                <dt className="text-slate-500">Pruned:</dt>
                <dd className="text-slate-200">{pruneResult.pruned_artifacts_count}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Reclaimed:</dt>
                <dd className="text-emerald-300">{pruneResult.reclaimed_bytes.toLocaleString()} B</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Preserved (bug/pin):</dt>
                <dd className="text-cyan-300">{pruneResult.preserved_pinned_or_bug_count}</dd>
              </div>
            </dl>
          )}
        </section>
      </div>
    </div>
  );
}
