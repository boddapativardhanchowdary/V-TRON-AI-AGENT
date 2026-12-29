import {
  AlertTriangle,
  CheckCircle2,
  HelpCircle,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import type {
  ApprovalState,
  BugSeverity,
  BugStatus,
  ConnectionStatus,
  DiffSeverity,
  EnvironmentType,
  ExecutionRunStatus,
  ExecutionStatus,
  FailureClass,
  RiskLevel,
  TestCasePriority,
} from "../api/client";

const ENV_STYLES: Record<EnvironmentType, string> = {
  local: "bg-slate-800 text-slate-200 border-slate-600/70",
  dev: "bg-sky-950/80 text-sky-300 border-sky-700/70",
  qa: "bg-indigo-950/80 text-indigo-300 border-indigo-700/70",
  staging: "bg-amber-950/80 text-amber-300 border-amber-700/70",
  prod: "bg-rose-950/90 text-rose-200 border-rose-500/80 font-semibold",
};

export function EnvBadge({ envType }: { envType: EnvironmentType | string | null | undefined }) {
  if (!envType) {
    return (
      <span className="inline-flex items-center rounded-md border border-slate-700 bg-slate-800 px-2 py-0.5 text-[11px] uppercase tracking-wider text-slate-400">
        n/a
      </span>
    );
  }
  const style =
    ENV_STYLES[envType as EnvironmentType] ??
    "bg-slate-800 text-slate-200 border-slate-600/70";
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] uppercase tracking-wider ${style}`}
    >
      {envType === "prod" && <ShieldAlert className="h-3 w-3" />}
      {envType}
    </span>
  );
}

export function ConnectionBadge({ status }: { status: ConnectionStatus }) {
  switch (status) {
    case "connected":
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-700/70 bg-emerald-950/70 px-2.5 py-0.5 text-xs font-medium text-emerald-300">
          <CheckCircle2 className="h-3.5 w-3.5" />
          Connected
        </span>
      );
    case "auth_required":
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-700/70 bg-amber-950/70 px-2.5 py-0.5 text-xs font-medium text-amber-300">
          <AlertTriangle className="h-3.5 w-3.5" />
          Auth Required
        </span>
      );
    case "failed":
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-700/70 bg-rose-950/70 px-2.5 py-0.5 text-xs font-medium text-rose-300">
          <XCircle className="h-3.5 w-3.5" />
          Failed
        </span>
      );
    default:
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-800 px-2.5 py-0.5 text-xs font-medium text-slate-300">
          <HelpCircle className="h-3.5 w-3.5" />
          Unchecked
        </span>
      );
  }
}

export function InjectionBadge() {
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-orange-500/70 bg-orange-950/80 px-2 py-0.5 text-[11px] font-medium text-orange-200">
      <AlertTriangle className="h-3 w-3" />
      injection_suspect
    </span>
  );
}

export function CodeChip({ code }: { code: string }) {
  return (
    <span className="inline-flex items-center rounded border border-slate-700/80 bg-slate-950/90 px-1.5 py-0.5 font-mono text-[11px] font-medium text-cyan-300">
      {code}
    </span>
  );
}

export function ExecutionStatusBadge({ status }: { status: ExecutionStatus | string }) {
  switch (status) {
    case "PASS":
    case "pass":
      return (
        <span className="inline-flex items-center rounded-full border border-emerald-700/80 bg-emerald-950/70 px-2.5 py-0.5 text-[11px] font-semibold tracking-wide text-emerald-300">
          {status}
        </span>
      );
    case "FAIL":
    case "fail":
      return (
        <span className="inline-flex items-center rounded-full border border-rose-700/80 bg-rose-950/70 px-2.5 py-0.5 text-[11px] font-semibold tracking-wide text-rose-300">
          {status}
        </span>
      );
    case "BLOCKED":
    case "blocked":
      return (
        <span className="inline-flex items-center rounded-full border border-amber-600/80 bg-amber-950/70 px-2.5 py-0.5 text-[11px] font-semibold tracking-wide text-amber-200">
          {status}
        </span>
      );
    default:
      return (
        <span className="inline-flex items-center rounded-full border border-slate-700 bg-slate-800/80 px-2.5 py-0.5 text-[11px] font-medium tracking-wide text-slate-300">
          {status}
        </span>
      );
  }
}

export function RunStatusBadge({ status }: { status: ExecutionRunStatus }) {
  const styles: Record<ExecutionRunStatus, string> = {
    queued: "border-slate-600 bg-slate-800 text-slate-200",
    running: "border-cyan-500/70 bg-cyan-950/70 text-cyan-200",
    paused: "border-amber-600/70 bg-amber-950/70 text-amber-200",
    paused_approval: "border-amber-400 bg-amber-950/90 text-amber-100",
    completed: "border-emerald-700/80 bg-emerald-950/70 text-emerald-300",
    budget_exhausted: "border-orange-600/80 bg-orange-950/70 text-orange-200",
    failed: "border-rose-700/80 bg-rose-950/70 text-rose-300",
    cancelled: "border-slate-600 bg-slate-900 text-slate-400",
    interrupted: "border-amber-700/80 bg-amber-950/70 text-amber-200",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-medium ${styles[status]}`}
    >
      {status}
    </span>
  );
}

export function RiskBadge({ level }: { level: RiskLevel | DiffSeverity }) {
  const styles: Record<string, string> = {
    critical: "border-rose-600/80 bg-rose-950/80 text-rose-200",
    high: "border-orange-600/80 bg-orange-950/70 text-orange-200",
    medium: "border-amber-600/70 bg-amber-950/60 text-amber-200",
    low: "border-slate-600/80 bg-slate-800/80 text-slate-300",
  };
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${
        styles[level] ?? styles.low
      }`}
    >
      {level}
    </span>
  );
}

export function PriorityBadge({ priority }: { priority: TestCasePriority }) {
  const styles: Record<TestCasePriority, string> = {
    P1: "border-rose-600/80 bg-rose-950/70 text-rose-200",
    P2: "border-amber-600/70 bg-amber-950/60 text-amber-200",
    P3: "border-indigo-600/70 bg-indigo-950/60 text-indigo-200",
    P4: "border-slate-600/80 bg-slate-800 text-slate-300",
  };
  return (
    <span
      className={`inline-flex items-center rounded border px-1.5 py-0.5 font-mono text-[11px] font-semibold ${styles[priority]}`}
    >
      {priority}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: BugSeverity }) {
  const styles: Record<BugSeverity, string> = {
    Critical: "border-rose-500/90 bg-rose-950/90 text-rose-200",
    High: "border-orange-600/80 bg-orange-950/80 text-orange-200",
    Medium: "border-amber-600/70 bg-amber-950/70 text-amber-200",
    Low: "border-slate-600 bg-slate-800 text-slate-300",
  };
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold ${styles[severity]}`}
    >
      {severity}
    </span>
  );
}

export function ApprovalBadge({ state }: { state: ApprovalState }) {
  const styles: Record<ApprovalState, string> = {
    approved: "border-emerald-700/70 bg-emerald-950/70 text-emerald-300",
    pending_review: "border-amber-600/70 bg-amber-950/70 text-amber-200",
    needs_revision: "border-indigo-600/70 bg-indigo-950/70 text-indigo-200",
    rejected: "border-rose-700/70 bg-rose-950/70 text-rose-300",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${styles[state]}`}
    >
      {state}
    </span>
  );
}

export function BugStatusBadge({ status }: { status: BugStatus }) {
  const styles: Record<BugStatus, string> = {
    suspected: "border-amber-600/80 bg-amber-950/70 text-amber-200",
    confirmed: "border-rose-600/80 bg-rose-950/70 text-rose-200",
    triaged: "border-indigo-600/80 bg-indigo-950/70 text-indigo-200",
    in_progress: "border-cyan-600/80 bg-cyan-950/70 text-cyan-200",
    fixed_pending_retest: "border-sky-500/80 bg-sky-950/70 text-sky-200",
    verified_fixed: "border-emerald-700/80 bg-emerald-950/70 text-emerald-300",
    reopened: "border-rose-500 bg-rose-950/90 text-rose-100",
    wont_fix: "border-slate-600 bg-slate-800 text-slate-300",
    duplicate: "border-slate-600 bg-slate-800 text-slate-300",
    rejected_not_a_bug: "border-slate-700 bg-slate-900 text-slate-400",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[11px] font-medium ${styles[status]}`}
    >
      {status}
    </span>
  );
}

export function FailureClassBadge({ failureClass }: { failureClass: FailureClass | null }) {
  if (!failureClass) return null;
  const styles: Record<FailureClass, string> = {
    actual_defect: "border-rose-600/80 bg-rose-950/80 text-rose-200",
    expected_behavior: "border-emerald-700/70 bg-emerald-950/60 text-emerald-200",
    environment_failure: "border-amber-600/80 bg-amber-950/70 text-amber-200",
    network_failure: "border-orange-600/80 bg-orange-950/70 text-orange-200",
    auth_failure: "border-indigo-600/80 bg-indigo-950/70 text-indigo-200",
    inconclusive: "border-slate-600 bg-slate-800 text-slate-300",
  };
  return (
    <span
      className={`inline-flex items-center rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium ${styles[failureClass]}`}
    >
      {failureClass}
    </span>
  );
}

export function ReadinessBadge({ verdict }: { verdict: "ready" | "ready_with_risks" | "blocked" }) {
  const styles = {
    ready: "border-emerald-600/80 bg-emerald-950/80 text-emerald-200",
    ready_with_risks: "border-amber-500/80 bg-amber-950/80 text-amber-200",
    blocked: "border-rose-600/90 bg-rose-950/90 text-rose-200",
  };
  const labels = {
    ready: "READY TO SHIP",
    ready_with_risks: "READY WITH RISKS",
    blocked: "BLOCKED",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full border px-3 py-1 text-xs font-bold tracking-wider ${styles[verdict]}`}
    >
      {labels[verdict]}
    </span>
  );
}
