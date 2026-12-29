import { useState, type FormEvent } from "react";
import { ArrowLeft, Lock, ShieldAlert } from "lucide-react";
import {
  ApiError,
  vtronApi,
  type CreateProjectRequest,
  type EnvironmentType,
  type ProjectDetailResponse,
} from "../api/client";

interface ProjectWizardProps {
  llmMode?: string;
  onCancel: () => void;
  onCreated: (project: ProjectDetailResponse) => void;
}

function defaultProdExpiryIso(): string {
  const dt = new Date(Date.now() + 24 * 60 * 60 * 1000);
  return dt.toISOString();
}

function maxProdExpiryLocalDate(): string {
  const dt = new Date(Date.now() + 7 * 24 * 60 * 60 * 1000);
  return dt.toISOString().slice(0, 16);
}

export function ProjectWizard({ llmMode = "gemini", onCancel, onCreated }: ProjectWizardProps) {
  const isMockReplay = llmMode === "mock_replay";
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [envType, setEnvType] = useState<EnvironmentType>("local");
  const [allowSelfSigned, setAllowSelfSigned] = useState(false);
  const [additionalRequirements, setAdditionalRequirements] = useState("");
  const [autoProbe, setAutoProbe] = useState(true);
  const [runAiAnalysis, setRunAiAnalysis] = useState(!isMockReplay);

  // Prod authorization gate fields (mandatory when envType === "prod")
  const [prodAuthorizedBy, setProdAuthorizedBy] = useState("");
  const [prodStatement, setProdStatement] = useState("");
  const [prodExpiresAt, setProdExpiresAt] = useState(defaultProdExpiryIso().slice(0, 16));

  // Optional write-only test credentials
  const [includeCreds, setIncludeCreds] = useState(false);
  const [credHandle, setCredHandle] = useState("qa_user");
  const [credUsername, setCredUsername] = useState("");
  const [credPassword, setCredPassword] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canSelfSign = envType === "local" || envType === "dev";
  const isProd = envType === "prod";

  function handleEnvChange(next: EnvironmentType) {
    setEnvType(next);
    if (next !== "local" && next !== "dev") {
      setAllowSelfSigned(false);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);

    if (!name.trim() || !baseUrl.trim()) {
      setError("Project Name and Application URL are required.");
      return;
    }

    let prodAuth: CreateProjectRequest["prod_authorization"] = null;
    if (isProd) {
      if (!prodAuthorizedBy.trim() || prodStatement.trim().length < 10) {
        setError(
          "Production environments require Authorized By and a typed statement (minimum 10 characters)."
        );
        return;
      }
      const normalizedExpiry =
        prodExpiresAt.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(prodExpiresAt)
          ? prodExpiresAt
          : `${prodExpiresAt}:00Z`;
      const expiresDate = new Date(normalizedExpiry);
      if (Number.isNaN(expiresDate.getTime())) {
        setError("Enter a valid UTC expiry timestamp for production authorization.");
        return;
      }
      const diffMs = expiresDate.getTime() - Date.now();
      if (diffMs <= 0 || diffMs > 7 * 24 * 60 * 60 * 1000) {
        setError("Production authorization expiry must be in the future and at most 7 days from now.");
        return;
      }
      prodAuth = {
        authorized_by: prodAuthorizedBy.trim(),
        authorization_statement: prodStatement.trim(),
        expires_at: expiresDate.toISOString(),
      };
    }

    let initialCredential: CreateProjectRequest["initial_credential"] = null;
    if (includeCreds) {
      if (!credHandle.trim() || !credUsername.trim() || !credPassword) {
        setError("Provide handle label, username, and password, or disable Test Credentials.");
        return;
      }
      initialCredential = {
        handle_label: credHandle.trim(),
        account_role: "standard",
        username: credUsername.trim(),
        password: credPassword,
        is_dedicated_test_account: true,
      };
    }

    const payload: CreateProjectRequest = {
      name: name.trim(),
      description: description.trim() || null,
      additional_requirements: additionalRequirements.trim() || null,
      default_browser: "chromium",
      retention_days: 30,
      max_run_cost_usd: 2.0,
      environment_name: `${envType}-primary`,
      env_type: envType,
      base_url: baseUrl.trim(),
      allowed_origins: [],
      login_url: null,
      login_post_paths: [],
      allow_self_signed_tls: canSelfSign ? allowSelfSigned : false,
      prod_authorization: prodAuth,
      initial_credential: initialCredential,
      auto_probe: autoProbe && runAiAnalysis,
    };

    setSubmitting(true);
    try {
      const created = await vtronApi.createProject(payload);
      if (autoProbe && !runAiAnalysis) {
        try {
          await vtronApi.probeProject(created.id, {
            run_browser_probe: true,
            run_ai_analysis: false,
          });
          const refreshed = await vtronApi.getProject(created.id);
          onCreated(refreshed);
          return;
        } catch {
          // Project is already created; open its detail view so operator can inspect/re-probe.
          onCreated(created);
          return;
        }
      }
      onCreated(created);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(`${err.errorCode}: ${err.message}${err.suggestedNextAction ? ` — ${err.suggestedNextAction}` : ""}`);
      } else {
        setError("Failed to register project.");
      }
    } finally {
      // Immediately clear password from React state regardless of outcome
      setCredPassword("");
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div className="flex items-center justify-between">
        <button
          type="button"
          onClick={onCancel}
          className="inline-flex items-center gap-2 text-sm text-slate-400 transition hover:text-slate-200"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Dashboard
        </button>
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-900/80 p-6 shadow-xl">
        <h2 className="text-xl font-semibold text-slate-100">Register Target Project</h2>
        <p className="mt-1 text-sm text-slate-400">
          URLs are strictly SSRF-validated (canonical IP/DNS guard) before registration and before every probe.
        </p>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-6 space-y-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="proj-name" className="mb-1.5 block text-xs font-medium uppercase tracking-wider text-slate-400">
                Project Name *
              </label>
              <input
                id="proj-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Acme Customer Portal"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-500"
              />
            </div>

            <div>
              <label htmlFor="proj-env" className="mb-1.5 block text-xs font-medium uppercase tracking-wider text-slate-400">
                Environment *
              </label>
              <select
                id="proj-env"
                value={envType}
                onChange={(e) => handleEnvChange(e.target.value as EnvironmentType)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-cyan-500"
              >
                <option value="local">local</option>
                <option value="dev">dev</option>
                <option value="qa">qa</option>
                <option value="staging">staging</option>
                <option value="prod">prod (read-only + 7d auth gate)</option>
              </select>
            </div>
          </div>

          <div>
            <label htmlFor="proj-url" className="mb-1.5 block text-xs font-medium uppercase tracking-wider text-slate-400">
              Application URL *
            </label>
            <input
              id="proj-url"
              type="url"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="http://127.0.0.1:3000"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-500"
            />
          </div>

          <div>
            <label htmlFor="proj-desc" className="mb-1.5 block text-xs font-medium uppercase tracking-wider text-slate-400">
              Description
            </label>
            <textarea
              id="proj-desc"
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Short description of the target web application."
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-500"
            />
          </div>

          <div>
            <label htmlFor="proj-reqs" className="mb-1.5 block text-xs font-medium uppercase tracking-wider text-slate-400">
              Additional Requirements
            </label>
            <textarea
              id="proj-reqs"
              rows={2}
              value={additionalRequirements}
              onChange={(e) => setAdditionalRequirements(e.target.value)}
              placeholder="One requirement per line (used strictly as operator requirements)."
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-500"
            />
          </div>

          {/* Self-signed TLS strictly local/dev only */}
          {canSelfSign && (
            <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-800 bg-slate-950/70 p-3">
              <input
                id="allow-self-signed"
                type="checkbox"
                checked={allowSelfSigned}
                onChange={(e) => setAllowSelfSigned(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded border-slate-600 bg-slate-900 text-cyan-500"
              />
              <span className="text-sm text-slate-300">
                Allow self-signed TLS certificate{" "}
                <span className="text-xs text-slate-500">(strictly permitted for local/dev only; enforced by SQLite CHECK)</span>
              </span>
            </label>
          )}

          {/* Mandatory Production Authorization Gate */}
          {isProd && (
            <div
              data-testid="prod-auth-panel"
              className="space-y-4 rounded-xl border border-rose-500/70 bg-rose-950/30 p-4"
            >
              <div className="flex items-start gap-2.5 text-rose-200">
                <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
                <div>
                  <h3 className="text-sm font-semibold">Production Authorization Required</h3>
                  <p className="text-xs text-rose-200/80">
                    Read-only mode and a 1 req/s rate cap are hard-enforced by policy. Self-signed TLS is blocked. Expiry cannot exceed 7 days.
                  </p>
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="prod-by" className="mb-1 block text-xs font-medium text-rose-200">
                    Authorized By *
                  </label>
                  <input
                    id="prod-by"
                    value={prodAuthorizedBy}
                    onChange={(e) => setProdAuthorizedBy(e.target.value)}
                    placeholder="Full name / role"
                    className="w-full rounded-lg border border-rose-700/70 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-rose-400"
                  />
                </div>
                <div>
                  <label htmlFor="prod-expires" className="mb-1 block text-xs font-medium text-rose-200">
                    Expiry (UTC, max 7d) *
                  </label>
                  <input
                    id="prod-expires"
                    type="datetime-local"
                    max={maxProdExpiryLocalDate()}
                    value={prodExpiresAt}
                    onChange={(e) => setProdExpiresAt(e.target.value)}
                    className="w-full rounded-lg border border-rose-700/70 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-rose-400"
                  />
                </div>
              </div>

              <div>
                <label htmlFor="prod-statement" className="mb-1 block text-xs font-medium text-rose-200">
                  Typed Authorization Statement *
                </label>
                <input
                  id="prod-statement"
                  value={prodStatement}
                  onChange={(e) => setProdStatement(e.target.value)}
                  placeholder="I authorize read-only automated QA probing on this production URL."
                  className="w-full rounded-lg border border-rose-700/70 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-rose-400"
                />
              </div>
            </div>
          )}

          {/* Optional Write-Only Vault Credentials */}
          <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4">
            <label className="flex cursor-pointer items-center gap-2.5 text-sm font-medium text-slate-200">
              <input
                type="checkbox"
                checked={includeCreds}
                onChange={(e) => setIncludeCreds(e.target.checked)}
                className="h-4 w-4 rounded border-slate-600 bg-slate-900 text-cyan-500"
              />
              <Lock className="h-4 w-4 text-cyan-400" />
              Add Dedicated Test Credentials (encrypted write-only AES-256-GCM vault)
            </label>

            {includeCreds && (
              <div className="grid gap-3 pt-2 sm:grid-cols-3">
                <div>
                  <label htmlFor="cred-handle" className="mb-1 block text-xs text-slate-400">Handle Label</label>
                  <input
                    id="cred-handle"
                    value={credHandle}
                    onChange={(e) => setCredHandle(e.target.value)}
                    placeholder="qa_user"
                    className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 font-mono text-sm text-slate-100 outline-none focus:border-cyan-500"
                  />
                </div>
                <div>
                  <label htmlFor="cred-user" className="mb-1 block text-xs text-slate-400">Username</label>
                  <input
                    id="cred-user"
                    autoComplete="off"
                    value={credUsername}
                    onChange={(e) => setCredUsername(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 outline-none focus:border-cyan-500"
                  />
                </div>
                <div>
                  <label htmlFor="cred-pass" className="mb-1 block text-xs text-slate-400">Password (never echoed)</label>
                  <input
                    id="cred-pass"
                    type="password"
                    autoComplete="new-password"
                    value={credPassword}
                    onChange={(e) => setCredPassword(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 outline-none focus:border-cyan-500"
                  />
                </div>
              </div>
            )}
          </div>

          <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
            <label className="flex cursor-pointer items-center gap-2.5 text-sm text-slate-300">
              <input
                type="checkbox"
                checked={autoProbe}
                onChange={(e) => setAutoProbe(e.target.checked)}
                className="h-4 w-4 rounded border-slate-600 bg-slate-900 text-cyan-500"
              />
              Run initial URL connectivity &amp; browser probe immediately after registration
            </label>
            {autoProbe && (
              <label className="ml-6 flex cursor-pointer items-center gap-2 text-xs text-slate-400">
                <input
                  type="checkbox"
                  checked={runAiAnalysis}
                  onChange={(e) => setRunAiAnalysis(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-slate-600 bg-slate-900 text-cyan-500"
                />
                Include AI intake analysis (requires VTRON_LLM_MODE=gemini or recorded cassette)
              </label>
            )}
            {isMockReplay && (
              <p className="ml-6 text-xs text-amber-300/90">
                Offline <span className="font-mono">mock_replay</span> mode is active — AI intake analysis is unchecked by default so registration runs the real HTTP + headless Chrome probe without failing with <span className="font-mono">CASSETTE_MISS</span>.
              </p>
            )}
          </div>

          {error && (
            <div role="alert" className="rounded-lg border border-rose-700/70 bg-rose-950/60 px-3 py-2 text-sm text-rose-200">
              {error}
            </div>
          )}

          <div className="flex items-center justify-end gap-3 border-t border-slate-800 pt-4">
            <button
              type="button"
              onClick={onCancel}
              className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 transition hover:bg-slate-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-cyan-500 px-5 py-2 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting ? "Registering..." : "Register Project"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
