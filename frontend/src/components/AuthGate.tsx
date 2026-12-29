import { useState, type FormEvent } from "react";
import { KeyRound, ShieldCheck } from "lucide-react";
import { ApiError, vtronApi } from "../api/client";

interface AuthGateProps {
  onAuthenticated: () => void;
}

export function AuthGate({ onAuthenticated }: AuthGateProps) {
  const [token, setToken] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!token.trim()) {
      setError("Enter your VTRON_ADMIN_TOKEN value.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await vtronApi.createSession(token.trim());
      onAuthenticated();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(`${err.errorCode}: ${err.message}`);
      } else {
        setError("Unable to reach the local V-TRON backend.");
      }
    } finally {
      setToken("");
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-950 px-4">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/90 p-8 shadow-2xl shadow-slate-950/70">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-cyan-500/40 bg-cyan-950/60 text-cyan-300">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-100">Agent V-TRON</h1>
            <p className="text-xs text-slate-400">Autonomous AI SDET Platform · Local Operator Auth</p>
          </div>
        </div>

        <p className="mb-5 text-sm leading-relaxed text-slate-300">
          Authenticate with your local <code className="rounded bg-slate-800 px-1.5 py-0.5 text-xs text-cyan-200">VTRON_ADMIN_TOKEN</code>{" "}
          (auto-generated at <code className="rounded bg-slate-800 px-1.5 py-0.5 text-xs text-slate-200">data/.admin_token</code> on first boot).
          Sessions use an <span className="font-medium text-slate-100">HttpOnly SameSite=Strict</span> cookie with in-memory CSRF protection.
        </p>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
          <div>
            <label htmlFor="admin-token-input" className="mb-1.5 block text-xs font-medium uppercase tracking-wider text-slate-400">
              Admin Token
            </label>
            <div className="relative">
              <KeyRound className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <input
                id="admin-token-input"
                type="password"
                autoComplete="off"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="Paste VTRON_ADMIN_TOKEN..."
                className="w-full rounded-lg border border-slate-700 bg-slate-950 py-2.5 pl-10 pr-3 text-sm text-slate-100 placeholder-slate-500 outline-none transition focus:border-cyan-500 focus:ring-2 focus:ring-cyan-500/20"
              />
            </div>
          </div>

          {error && (
            <div role="alert" className="rounded-lg border border-rose-700/60 bg-rose-950/60 px-3 py-2 text-xs text-rose-200">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? "Verifying session..." : "Sign In"}
          </button>
        </form>
      </div>
    </div>
  );
}
