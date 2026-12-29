interface StatusBarProps {
  passed: number;
  failed: number;
  blocked: number;
  notExecuted: number;
  height?: number;
}

export function SegmentedStatusBar({
  passed,
  failed,
  blocked,
  notExecuted,
  height = 12,
}: StatusBarProps) {
  const total = passed + failed + blocked + notExecuted;
  const safeTotal = total > 0 ? total : 1;
  const segments = [
    { key: "pass", label: "PASS", count: passed, color: "#10b981" },
    { key: "fail", label: "FAIL", count: failed, color: "#f43f5e" },
    { key: "blocked", label: "BLOCKED", count: blocked, color: "#f59e0b" },
    { key: "not_exec", label: "NOT EXECUTED", count: notExecuted, color: "#475569" },
  ];

  let cursor = 0;

  return (
    <div className="space-y-2">
      <svg
        role="img"
        aria-label={`Test execution breakdown: ${passed} passed, ${failed} failed, ${blocked} blocked, ${notExecuted} not executed`}
        viewBox={`0 0 100 ${height}`}
        preserveAspectRatio="none"
        className="w-full overflow-hidden rounded-full bg-slate-800"
        style={{ height }}
      >
        {total > 0 ? (
          segments.map((seg) => {
            const width = (seg.count / safeTotal) * 100;
            const x = cursor;
            cursor += width;
            if (width <= 0) return null;
            return (
              <rect
                key={seg.key}
                x={x}
                y={0}
                width={width}
                height={height}
                fill={seg.color}
              />
            );
          })
        ) : (
          <rect x={0} y={0} width={100} height={height} fill="#1e293b" />
        )}
      </svg>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-400">
        {segments.map((seg) => (
          <span key={seg.key} className="inline-flex items-center gap-1.5">
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: seg.color }}
              aria-hidden="true"
            />
            <span>{seg.label}</span>
            <span className="font-mono font-semibold text-slate-200">{seg.count}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

interface SeverityBarChartProps {
  counts: {
    Critical: number;
    High: number;
    Medium: number;
    Low: number;
  };
}

export function SeverityBarChart({ counts }: SeverityBarChartProps) {
  const rows = [
    { label: "Critical", value: counts.Critical, color: "#f43f5e" },
    { label: "High", value: counts.High, color: "#f97316" },
    { label: "Medium", value: counts.Medium, color: "#f59e0b" },
    { label: "Low", value: counts.Low, color: "#64748b" },
  ];
  const max = Math.max(1, ...rows.map((r) => r.value));

  return (
    <div className="space-y-2.5">
      {rows.map((row) => {
        const pct = (row.value / max) * 100;
        return (
          <div key={row.label} className="grid grid-cols-[72px_1fr_32px] items-center gap-2 text-xs">
            <span className="text-slate-300">{row.label}</span>
            <svg viewBox="0 0 100 10" preserveAspectRatio="none" className="h-2.5 w-full rounded-full bg-slate-800">
              <rect x={0} y={0} width={pct} height={10} rx={3} fill={row.color} />
            </svg>
            <span className="text-right font-mono font-semibold text-slate-200">{row.value}</span>
          </div>
        );
      })}
    </div>
  );
}

export function ScoreGauge({ score }: { score: number }) {
  const clamped = Math.max(0, Math.min(100, Math.round(score)));
  const radius = 38;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (clamped / 100) * circumference;
  const stroke =
    clamped >= 80 ? "#10b981" : clamped >= 55 ? "#f59e0b" : "#f43f5e";

  return (
    <div className="relative inline-flex h-24 w-24 items-center justify-center">
      <svg className="h-24 w-24 -rotate-90" viewBox="0 0 96 96" aria-label={`Readiness score ${clamped} out of 100`}>
        <circle
          cx={48}
          cy={48}
          r={radius}
          fill="none"
          stroke="#1e293b"
          strokeWidth={8}
        />
        <circle
          cx={48}
          cy={48}
          r={radius}
          fill="none"
          stroke={stroke}
          strokeWidth={8}
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="font-mono text-2xl font-bold text-slate-100">{clamped}</span>
        <span className="text-[10px] uppercase tracking-wider text-slate-500">/ 100</span>
      </div>
    </div>
  );
}

export function HorizontalCompareBar({
  label,
  value,
  max,
  color,
  suffix = "",
}: {
  label: string;
  value: number;
  max: number;
  color: string;
  suffix?: string;
}) {
  const pct = max > 0 ? Math.min(100, (value / max) * 100) : 0;
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs">
        <span className="truncate text-slate-300">{label}</span>
        <span className="font-mono font-semibold text-slate-100">
          {value}
          {suffix}
        </span>
      </div>
      <svg viewBox="0 0 100 8" preserveAspectRatio="none" className="h-2 w-full rounded-full bg-slate-800">
        <rect x={0} y={0} width={pct} height={8} rx={3} fill={color} />
      </svg>
    </div>
  );
}
