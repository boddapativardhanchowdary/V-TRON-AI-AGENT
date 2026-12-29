# Agent V-TRON — Operational Runbook (Windows Local-First)

Concise operator guide for **Option B** (Python 3.13 via `uv` + FastAPI + SQLite + `playwright.async_api` + React 19 / Vite).
See [`adr/0001-stack-and-runtime.md`](./adr/0001-stack-and-runtime.md) and [`architecture.md`](./architecture.md) (§6, §7, §10) for design details.

---

## 1. First-Time Setup (PowerShell)

Prerequisites: Windows, `uv`, Python `3.13` (pinned `>=3.12,<3.14` in `backend/.python-version`), Node.js `24` / `npm`. **No Docker, Redis, or Postgres required.**

```powershell
# 1. Copy environment template (never commit .env)
Copy-Item .env.example .env

# 2. Install pinned backend dependencies (Python 3.13) and Playwright Chromium
Push-Location backend
uv sync --frozen
uv run playwright install chromium   # Required for real browser probes/runs (Firefox/WebKit deferred to Phase 6)
Pop-Location

# 3. Install pinned frontend dependencies
Push-Location frontend
npm ci
Pop-Location
```

> **Note:** `uv.lock`, `package-lock.json`, and `.env.example` stay committed. Never commit `.env`, `data/`, or `*.db`.

---

## 2. Secrets, `VTRON_MASTER_KEY` & Windows NTFS ACLs

Generate strong CSPRNG values and store them in `.env` (or Windows Credential Manager) — **never** in the database or git:

```powershell
# VTRON_MASTER_KEY (32 random bytes, base64 or 64-char hex) — encrypts vault blobs & data/sessions/
uv run --directory backend python -m vtron.cli init-key
# Or generate manually:
uv run --directory backend python -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"

# VTRON_ADMIN_TOKEN (optional — if omitted, a CSPRNG token is auto-generated and saved to data\.admin_token)
uv run --directory backend python -c "import secrets; print(secrets.token_urlsafe(32))"
```

> **Key-loss warning:** Losing `VTRON_MASTER_KEY` permanently prevents decrypting `credential_vault_entries` and `data/sessions/`. Back it up separately from `vtron.db` in a password manager or Windows Credential Manager.

Lock down `data\` and `data\sessions\` (kept separate from `data\artifacts\`) to the current Windows user only via `icacls`:

```powershell
New-Item -ItemType Directory -Force -Path "data", "data\sessions", "data\artifacts" | Out-Null
$me = "$env:USERDOMAIN\$env:USERNAME"

icacls "data"          /inheritance:r /grant:r "${me}:(OI)(CI)F"
icacls "data\sessions" /inheritance:r /grant:r "${me}:(OI)(CI)F"

# Verify only the current operator account has access
icacls "data"
icacls "data\sessions"
```

---

## 3. Starting Services & Signing In

Keep backend and frontend bound strictly to **`127.0.0.1`**.

```powershell
# Terminal 1 — Backend API (FastAPI + Uvicorn)
Push-Location backend
uv run python -m vtron.cli serve
# Factory alternative:
# uv run uvicorn vtron.api.main:create_app --factory --host 127.0.0.1 --port 8000
Pop-Location

# Terminal 2 — Frontend Dashboard (Vite proxy aligned to 127.0.0.1:8000)
Push-Location frontend
npm run dev -- --host 127.0.0.1 --port 5173
Pop-Location
```

> **Browser check (`VTRON_BROWSER_CHANNEL`):** By default (empty `VTRON_BROWSER_CHANNEL`), V-TRON auto-selects bundled Playwright Chromium and falls back to system `chrome` -> system `msedge` if Chromium is not installed. You can pin `VTRON_BROWSER_CHANNEL` to `chromium`, `chrome`, or `msedge` in `.env`. System Chrome/Edge always launch in a **headless ephemeral context** and never touch your personal browser profile, bookmarks, or cookies. Installing bundled Chromium (`uv run --directory backend playwright install chromium`) is still recommended for reproducible versions.

Verify liveness (unauthenticated minimal response `{ "status": "ok" }`):

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health"
```

**Sign-in:** Open `http://127.0.0.1:5173` and enter `VTRON_ADMIN_TOKEN` (from `.env`, or from auto-generated `data\.admin_token` if `VTRON_ADMIN_TOKEN` is unset — keep `data\` locked down via `icacls` in Section 2).

- Never pass `VTRON_ADMIN_TOKEN` in a URL query string.
- Live SSE streams authenticate via an `HttpOnly; SameSite=Strict; Path=/api` cookie.
- Mutating REST routes enforce `Host` allowlist (`127.0.0.1`/`localhost`), exact `Origin`, and `X-Vtron-CSRF`.
- **Zero-spend mode:** Set `VTRON_LLM_MODE=mock_replay` in `.env` and restart the backend to halt all live Gemini API spend immediately.

---

## 4. Emergency Kill Switch & Process-Tree Cleanup

### Primary: API Kill Switch (or Dashboard Stop / `Ctrl+C`)

Aborts active Orchestrator runs, engages the in-memory kill-switch latch, closes Playwright contexts, and terminates browser process trees:

```powershell
$headers = @{
  "Authorization" = "Bearer $env:VTRON_ADMIN_TOKEN"
  "Origin"        = "http://127.0.0.1:5173"
  "X-Vtron-CSRF"  = "<csrf-token-from-session>"
}
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/system/kill-switch" -Headers $headers
```

### Resetting the Kill-Switch Latch

While the backend stays running, new explorations and probes stay blocked until you explicitly reset the latch (`JobRunner._kill_switch_latched` is **in-memory only** and clears on backend restart, while startup recovery marks prior `running`/`queued` jobs `interrupted` and prior `running`/`pending` crawls `failed`):

```powershell
$headers = @{
  "Authorization" = "Bearer $env:VTRON_ADMIN_TOKEN"
  "Origin"        = "http://127.0.0.1:5173"
  "X-Vtron-CSRF"  = "<csrf-token-from-session>"
}
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/system/kill-switch/reset" -Headers $headers
```

### Fallback: Backend Hung or Unresponsive (Windows Job Object / `taskkill /T /F`)

The backend attaches child browser/driver processes to a Windows Job Object (`KILL_ON_JOB_CLOSE`), so terminating the backend PID cleans up owned children. If any orphan Playwright driver or browser remains:

```powershell
# 1. Inspect matching V-TRON backend / Playwright processes (DO NOT blindly kill personal Chrome!)
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -match 'vtron|ms-playwright' } |
  Select-Object ProcessId, ParentProcessId, Name, CommandLine

# 2. Terminate the exact PID and its entire child process tree
taskkill /PID <pid> /T /F
```

**Recovery after kill:** Restart the backend. On boot, `jobs` rows left in `running` state are marked `interrupted` while retaining completed `test_execution_steps` and `evidence_artifacts` for **Resume from Checkpoint**.

---

## 5. Audit Hash Chain Verification & Anchoring

Verify chain integrity from genesis and export a timestamped tip anchor:

```powershell
$auth = @{ "Authorization" = "Bearer $env:VTRON_ADMIN_TOKEN" }

# Recompute canonical SHA-256 chain across audit_events
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/audit/verify" -Headers $auth

# Export timestamped tip hash (seq + event_hash)
$anchor = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/audit/anchor" -Headers $auth
$anchor | ConvertTo-Json -Depth 5 | Out-File -FilePath "audit-anchor-$(Get-Date -Format 'yyyyMMdd').json" -Encoding utf8
```

Store exported anchor files **outside `data/`** (e.g., off-host read-only log, ticket, or signed archive) weekly and after every release or production run.

> **OS-level tampering caveat:** SQLite `BEFORE UPDATE` / `BEFORE DELETE` triggers and `BEGIN IMMEDIATE` hash chaining protect against application-level mutations and accidental deletes (`audit_events` omits `ON DELETE CASCADE`). They **cannot** stop a host administrator or malware with direct disk write access to `vtron.db` from dropping triggers and rewriting the entire chain from genesis. External tip-hash anchors are required to detect full-chain rewrites retroactively.

---

## 6. SQLite Backup, Restore & Migration Rollback

Never use plain `Copy-Item` on a live WAL-mode `vtron.db` (it can split `-wal`/`-shm` state). Use SQLite's online **`VACUUM INTO`** API via Python:

### Online Backup

```powershell
New-Item -ItemType Directory -Force -Path "backups" | Out-Null
$ts = Get-Date -Format "yyyyMMdd-HHmmss"
uv run --directory backend python -c @"
import pathlib, sqlite3
src = pathlib.Path('../data/vtron.db').resolve()
dst = pathlib.Path(f'../backups/vtron-$ts.db').resolve()
con = sqlite3.connect(src)
try:
    con.execute('VACUUM INTO ?', (str(dst),))
finally:
    con.close()
chk = sqlite3.connect(dst)
print(dst, chk.execute('PRAGMA integrity_check').fetchall())
chk.close()
"@
```

Also back up `data\artifacts\` and `data\sessions\` (encrypted blobs) alongside the DB snapshot; keep `VTRON_MASTER_KEY` stored separately.

### Restore

1. Stop the backend and confirm no `uvicorn`/worker PID holds `data\vtron.db` open.
2. Move `data\vtron.db`, `data\vtron.db-wal`, and `data\vtron.db-shm` into a timestamped quarantine folder under `backups\`.
3. Copy the verified backup `.db` file to `data\vtron.db` and run `PRAGMA integrity_check`.
4. Restart the backend and verify `GET /api/audit/verify` matches your last external anchor.

### Migration Rollback (`alembic`)

Always take a `VACUUM INTO` backup first.

```powershell
Push-Location backend
uv run alembic current
uv run alembic history
uv run alembic downgrade -1   # Or explicit revision ID
Pop-Location
```

If a downgrade drops columns or tables, restore the pre-migration `VACUUM INTO` backup instead of downgrading in place.

---

## 7. Tracing, Log Inspection & Prompt/Tool Rollback

### Structured Logs & Secret Redaction

`structlog` emits JSON logs filtered by `VTRON_LOG_LEVEL` (`DEBUG` | `INFO` | `WARNING` | `ERROR`). A dedicated redaction processor strips API keys, cookies, `Authorization` headers, tokens, and active vault secrets (raw, base64, double-URL-decoded, JSON/HTML-escaped) before writing logs or `trace_spans`.

- **Redaction caveats:** `trace_zip` and video are disabled during auth steps; non-password visible DOM secrets trigger a warning rather than OCR screenshot blurring (v1); immutable Python `str` objects cannot be wiped in memory before GC.
- **Browser caveat:** Chromium/Firefox enforce strict non-proxied WebRTC UDP blocking; WebKit relies on context proxy + `route()`/`route_web_socket()` fallback (see `docs/architecture.md` §7.1).

Inspect spans for a failing run by `run_id` / `trace_id`:

```powershell
uv run --directory backend python -c @"
import json, pathlib, sqlite3
con = sqlite3.connect(pathlib.Path('../data/vtron.db').resolve())
con.row_factory = sqlite3.Row
rows = con.execute(
    'SELECT * FROM trace_spans WHERE run_id = ? ORDER BY rowid',
    ('<run-id>',)
).fetchall()
for r in rows:
    print(json.dumps(dict(r)))
con.close()
"@
```

### Budget Circuit Breakers & Prompt/Tool Rollback

- **Spend spike:** Lower `VTRON_MAX_RUN_COST_USD` / `VTRON_MAX_DAILY_COST_USD` or set `VTRON_LLM_MODE=mock_replay` and restart.
- **Prompt or tool regression:** Prompts are versioned under `backend/prompts/v1/*.md`. Revert the offending commit (or pin the prior prompt/tool version), rerun offline checks (`uv run pytest` with `VTRON_LLM_MODE=mock_replay`), inspect `evals/` diff, and restart.

---

## 8. Top Failure Signatures

| Error / Symptom | Likely Cause | Operator Action |
| :--- | :--- | :--- |
| `UNKNOWN_MODEL_PRICING` | Active `VTRON_MODEL_*` ID is absent from `VTRON_MODEL_PRICING_JSON` (fail-closed policy) | Add verified `input_per_1m_usd` / `output_per_1m_usd` pricing entry to `.env` and restart (or use `mock_replay`). |
| `SSRF_BLOCKED` | Target URL/redirect resolved to a blocked IP range (IMDS, link-local, transition IPv6, unregistered loopback/LAN, or V-TRON's own port) | Confirm the exact `(scheme, host, port)` is registered in the project's `base_url` / `allowed_origins`. Never bypass SSRF guard for metadata/unspecified IPs. |
| `CASSETTE_MISS` | Running with `VTRON_LLM_MODE=mock_replay` and no matching canonical SHA-256 cassette exists | Normal fail-closed offline guard after prompt/schema edits. Refresh cassettes intentionally in a budgeted live run or fix the prompt regression. |
| Chromium missing (`Executable doesn't exist`) | Bundled Playwright Chromium binary not downloaded and no system Chrome/Edge fallback matched `VTRON_BROWSER_CHANNEL` | Run `uv run --directory backend playwright install chromium` (verify `%LOCALAPPDATA%\ms-playwright`), or leave `VTRON_BROWSER_CHANNEL` empty (auto) / set `chrome` or `msedge`. |
| Locked SQLite DB (`database is locked`) | Stale backend/worker process, backup copy collision, or >2 heavy concurrent writers | Check running PIDs (Section 4), confirm `busy_timeout=5000` and WAL mode are active, and verify `VTRON_MAX_CONCURRENT_BROWSERS` is `<= 2`. |
| `DISK_QUOTA_EXCEEDED` | Project artifacts exceeded `VTRON_MAX_PROJECT_DISK_BYTES` (default `2147483648` = 2 GiB) | Prune old passed intermediate screenshots (keep confirmed bug evidence), or adjust quota intentionally in `.env`. |
| `STALE_TEST_APPROVAL` / `PROD_READ_ONLY_BLOCKED` | Test case edited after approval, or mutating action/expired `prod_expires_at` on `prod` env | Re-review and re-approve the updated test case version; renew expiring `prod` read-only authorization if appropriate. |
| `BUDGET_EXHAUSTED` / LLM `429` | Per-run or daily USD cap hit, or upstream Gemini rate limit exhausted retries | Review `trace_spans` token cost; partial results are preserved. Wait for rate limit reset or adjust caps explicitly. |
