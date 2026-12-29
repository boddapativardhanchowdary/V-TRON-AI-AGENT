import { useCallback, useEffect, useState } from "react";
import {
  Anchor,
  DatabaseBackup,
  OctagonAlert,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  ShieldX,
} from "lucide-react";
import {
  ApiError,
  vtronApi,
  type AuditAnchorResponse,
  type AuditEventResponse,
  type AuditVerifyResponse,
  type BackupResponse,
  type ProjectSummaryResponse,
} from "../api/client";

interface SettingsAuditPageProps {
  projects: ProjectSummaryResponse[];
  killSwitchEngaged: boolean;
  onKillSwitchChanged: (engaged: boolean, message: string) => void;
}

export function SettingsAuditPage({
  projects,
  killSwitchEngaged,
  onKillSwitchChanged,
}: SettingsAuditPageProps) {
  const [events, setEvents] = useState<AuditEventResponse[]>([]);
  const [projectFilter, setProjectFilter] = useState("");
  const [limit, setLimit] = useState(50);
  const [loadingEvents, setLoadingEvents] = useState(false);

  const [verifyResult, setVerifyResult] = useState<AuditVerifyResponse | null>(null);
  const [anchorResult, setAnchorResult] = useState<AuditAnchorResponse | null>(null);
  const [backupResult, setBackupResult] = useState<BackupResponse | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadEvents = useCallback(async () => {
    setLoadingEvents(true);
    setError(null);
    try {
      const list = await vtronApi.listAuditEvents({
        project_id: projectFilter || null,
        limit,
      });
      setEvents(list);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to load audit events."
      );
    } finally {
      setLoadingEvents(false);
    }
  }, [projectFilter, limit]);

  useEffect(() => {
    void loadEvents();
  }, [loadEvents]);

  async function handleVerify() {
    setBusyAction("verify");
    setError(null);
    try {
      const res = await vtronApi.verifyAudit();
      setVerifyResult(res);
      setNotice(
        res.valid
          ? `Hash chain VALID across ${res.checked_events}/${res.total_events} events.`
          : `Hash chain BROKEN at seq ${res.first_bad_seq ?? "?"}: ${res.reason ?? "unknown"}.`
      );
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Verify failed.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleAnchor() {
    setBusyAction("anchor");
    setError(null);
    try {
      const res = await vtronApi.exportAuditAnchor();
      setAnchorResult(res);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Anchor export failed.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleBackup() {
    setBusyAction("backup");
    setError(null);
    setNotice(null);
    try {
      const res = await vtronApi.createBackup();
      setBackupResult(res);
      setNotice(`SQLite VACUUM INTO backup created: ${res.filename}`);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Backup failed.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleEngageKillSwitch() {
    if (!window.confirm("Engage global kill switch? Cancels active jobs and terminates browsers.")) {
      return;
    }
    setBusyAction("kill");
    setError(null);
    try {
      const res = await vtronApi.engageKillSwitch();
      onKillSwitchChanged(
        res.engaged,
        `Kill switch engaged — cancelled ${res.cancelled_jobs} job(s), terminated ${res.terminated_browsers} browser tree(s).`
      );
      void loadEvents();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Kill switch failed.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleResetKillSwitch() {
    setBusyAction("reset");
    setError(null);
    try {
      const res = await vtronApi.resetKillSwitch();
      onKillSwitchChanged(res.engaged, "Global kill switch latch reset. Operations may resume.");
      void loadEvents();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Reset failed.");
    } finally {
      setBusyAction(null);
    }
  }

  const decisionBadge: Record<string, string> = {
    allow: "border-emerald-700/70 bg-emerald-950/60 text-emerald-300",
    approved: "border-emerald-700/70 bg-emerald-950/60 text-emerald-300",
    deny: "border-rose-700/70 bg-rose-950/60 text-rose-300",
    blocked: "border-rose-700/70 bg-rose-950/60 text-rose-300",
    warn: "border-amber-700/70 bg-amber-950/60 text-amber-200",
    info: "border-slate-700 bg-slate-800 text-slate-300",
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-100">
          Settings, Backup &amp; Audit Trail
        </h1>
        <p className="mt-0.5 text-sm text-slate-400">
          System kill-switch control, atomic SQLite backups (`VACUUM INTO`), and immutable SHA-256 hash-chained audit verification.
        </p>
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

      {/* System Controls */}
      <div className="grid gap-4 md:grid-cols-2">
        <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
              Global Kill Switch
            </h2>
            <span
              className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                killSwitchEngaged
                  ? "border-rose-500 bg-rose-950 text-rose-200"
                  : "border-emerald-700/70 bg-emerald-950/60 text-emerald-300"
              }`}
            >
              {killSwitchEngaged ? "ENGAGED" : "ARMED / IDLE"}
            </span>
          </div>
          <p className="text-xs text-slate-400">
            Immediately cancels active crawl/execution jobs and kills tracked Playwright browser trees. Reset the latch explicitly before running new jobs.
          </p>
          <div className="flex flex-wrap gap-2.5">
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => void handleEngageKillSwitch()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-600/80 bg-rose-950/70 px-3.5 py-2 text-xs font-semibold text-rose-200 transition hover:bg-rose-900/80 disabled:opacity-50"
            >
              <OctagonAlert className="h-4 w-4" />
              Engage Kill Switch
            </button>
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => void handleResetKillSwitch()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-semibold text-slate-200 transition hover:bg-slate-700 disabled:opacity-50"
            >
              <RotateCcw className="h-4 w-4" />
              Reset Latch
            </button>
          </div>
        </section>

        <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Online SQLite Backup (`VACUUM INTO`)
          </h2>
          <p className="text-xs text-slate-400">
            Creates a consistent, WAL-safe snapshot with SHA-256 integrity hash without halting the FastAPI runtime.
          </p>
          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() => void handleBackup()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-2 text-xs font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-50"
          >
            <DatabaseBackup className="h-4 w-4" />
            {busyAction === "backup" ? "Backing up..." : "Create Online Backup"}
          </button>
          {backupResult && (
            <dl className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 font-mono text-[11px] text-slate-300 space-y-1">
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500">File:</dt>
                <dd className="truncate text-cyan-300">{backupResult.filename}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500">Size:</dt>
                <dd>{backupResult.byte_size.toLocaleString()} bytes</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500">SHA-256:</dt>
                <dd className="truncate">{backupResult.sha256_hash}</dd>
              </div>
            </dl>
          )}
        </section>
      </div>

      {/* Audit Hash Chain Tools */}
      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
              Audit Hash-Chain Integrity
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Verify every immutable audit event link or export a signed tip anchor snapshot.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => void handleVerify()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-700/80 bg-emerald-950/60 px-3 py-1.5 text-xs font-semibold text-emerald-200 transition hover:bg-emerald-900/70 disabled:opacity-50"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              Verify Hash Chain
            </button>
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => void handleAnchor()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-700/80 bg-indigo-950/60 px-3 py-1.5 text-xs font-semibold text-indigo-200 transition hover:bg-indigo-900/70 disabled:opacity-50"
            >
              <Anchor className="h-3.5 w-3.5" />
              Export Anchor
            </button>
          </div>
        </div>

        {verifyResult && (
          <div
            data-testid="audit-verify-result"
            className={`flex items-start gap-3 rounded-xl border p-3.5 text-xs ${
              verifyResult.valid
                ? "border-emerald-700/70 bg-emerald-950/40 text-emerald-200"
                : "border-rose-600/80 bg-rose-950/50 text-rose-200"
            }`}
          >
            {verifyResult.valid ? (
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
            ) : (
              <ShieldX className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            )}
            <div className="space-y-1">
              <div className="font-semibold">
                {verifyResult.valid ? "Audit Chain Verified Valid" : "Audit Chain Tampering Detected"}
              </div>
              <div className="font-mono text-[11px] opacity-90">
                checked={verifyResult.checked_events}/{verifyResult.total_events} · tip={verifyResult.tip_hash}
                {verifyResult.first_bad_seq !== null && verifyResult.first_bad_seq !== undefined
                  ? ` · first_bad_seq=${verifyResult.first_bad_seq}`
                  : ""}
              </div>
            </div>
          </div>
        )}

        {anchorResult && (
          <div>
            <div className="mb-1 text-xs font-medium text-slate-400">Exported Audit Anchor JSON</div>
            <pre
              data-testid="audit-anchor-json"
              className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950 p-3 font-mono text-[11px] text-cyan-200"
            >
              {JSON.stringify(anchorResult, null, 2)}
            </pre>
          </div>
        )}
      </section>

      {/* Audit Events Table */}
      <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/75">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-5 py-3.5">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Audit Trail ({events.length})
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Filter audit events by project"
              value={projectFilter}
              onChange={(e) => setProjectFilter(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
            >
              <option value="">All Projects</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <select
              aria-label="Audit event limit"
              value={limit}
              onChange={(e) => setLimit(Number(e.target.value))}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
            >
              <option value={25}>25</option>
              <option value={50}>50</option>
              <option value={100}>100</option>
              <option value={250}>250</option>
            </select>
            <button
              type="button"
              onClick={() => void loadEvents()}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingEvents ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950/60 text-[11px] uppercase tracking-wider text-slate-400">
              <tr>
                <th className="px-4 py-2.5">Seq</th>
                <th className="px-3 py-2.5">Timestamp</th>
                <th className="px-3 py-2.5">Actor</th>
                <th className="px-3 py-2.5">Event Type</th>
                <th className="px-3 py-2.5">Decision</th>
                <th className="px-3 py-2.5">Target Ref</th>
                <th className="px-4 py-2.5">Event Hash</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 font-mono">
              {events.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-5 py-8 text-center font-sans text-slate-500">
                    No audit events returned.
                  </td>
                </tr>
              ) : (
                events.map((ev) => (
                  <tr key={ev.id} className="hover:bg-slate-800/35">
                    <td className="px-4 py-2.5 text-slate-400">#{ev.seq}</td>
                    <td className="px-3 py-2.5 whitespace-nowrap text-slate-400">
                      {ev.created_at}
                    </td>
                    <td className="px-3 py-2.5 text-cyan-300">{ev.actor}</td>
                    <td className="px-3 py-2.5 text-slate-100">{ev.event_type}</td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                          decisionBadge[ev.decision] ?? decisionBadge.info
                        }`}
                      >
                        {ev.decision}
                      </span>
                    </td>
                    <td className="max-w-[200px] truncate px-3 py-2.5 text-slate-300">
                      {ev.target_ref ?? "—"}
                    </td>
                    <td className="max-w-[160px] truncate px-4 py-2.5 text-slate-500">
                      {ev.event_hash}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
