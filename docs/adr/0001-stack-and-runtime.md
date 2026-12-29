# ADR-0001: Stack, Runtime, and Orchestration Architecture

- **Status:** Accepted (Option B — pending final `security-safety-reviewer` re-check before Phase 1 coding)
- **Date:** 2026-12-29
- **Deciders:** Project Owner (selected **Option B** & locked auth/prod defaults), `agent-architect` (author)
- **Related Docs:** [`docs/architecture.md`](../architecture.md), [`docs/functional-modules.md`](../functional-modules.md)

## Context

**Agent V-TRON** is being built as an **Autonomous AI SDET Platform** that must be genuinely functional end-to-end (not a static prototype or mock dashboard). It connects to user-registered web applications (including `localhost`, LAN IPs, dev/QA/staging, and strictly gated production URLs), explores them in real multi-browser sessions (Chromium, Firefox, WebKit), builds an Application Knowledge Map, plans and generates reviewable test cases, executes an 11-step autonomous test loop, manages evidence-backed bugs, runs regression testing, streams live progress/screenshots to a web dashboard, and exports PDF + Excel (`.xlsx`) reports.

### Probed Local Environment Constraints

| Constraint | Observed State | Architectural Impact |
| :--- | :--- | :--- |
| Operating System | Windows | Avoid native C/C++ compile chains, GTK/Cairo runtime installs, or POSIX-only shell assumptions |
| Python / uv | `uv 0.14.0`; **`cpython-3.13.18`** & **`cpython-3.12.10`** installed locally (plus `3.14.11` default) | Pin **`>=3.12,<3.14`** (`.python-version` = `3.13`) via `uv` for rock-solid Windows binary wheel compatibility across all libraries |
| Node.js / npm | `v24.18.0` / `npm 11.19.0` (`pnpm` not installed) | Used cleanly for the React 19 + Vite frontend (`frontend/`) and OpenAPI TypeScript codegen (`openapi-typescript`) |
| Git | `2.55.0` (workspace not yet initialized as a git repo) | Commit `.gitignore` in Phase 1; initialize git only when explicitly requested |
| Docker | **Not installed** | Local-first runtime MUST run natively without Docker, Redis, Celery, or local Postgres daemons |
| Credentials | `GEMINI_API_KEY` env var present (value uninspected) | Default live LLM provider uses official `google-genai` Python SDK behind an `LlmProvider` Protocol for offline mock/replay evals and future providers |

### Key Decision Drivers

1. **Zero-Docker Windows Local-First Developer Experience:** `uv sync`, `uv run playwright install chromium`, and `npm ci` bring the entire platform up on Windows without Docker, Redis, Postgres daemons, or manual GTK/DLL setup.
2. **Mature AI, Parsing & Validation Ecosystem:** Python 3.13 with Pydantic v2, `google-genai`, `sqlglot`, `cryptography`, and `openpyxl` provides first-class tooling for agent orchestration, AST SQL guarding, crypto, and Excel generation.
3. **Single Source of Truth Across Backend & Frontend:** Backend Pydantic v2 schemas generate FastAPI's OpenAPI specification; `openapi-typescript` generates the frontend TypeScript types/client to prevent schema drift.
4. **First-Class Multi-Browser Automation & Live Evidence:** `playwright.async_api` (Chromium, Firefox, WebKit) routed through a pinning Python `asyncio` forward egress proxy, with `route()`, `route_web_socket()`, console/network capture, and hardened Chromium `page.pdf()` exports (avoiding WeasyPrint/GTK friction on Windows).
5. **Debuggable, Bounded, Eval-Ready AI Control Loop:** Custom explicit Orchestrator state machine enforcing hard stopping conditions, code-level safety gates, immutable audit trails, and deterministic offline record/replay evals.
6. **Clean Scale-Out Path:** Start on embedded SQLite + single-process persistent job queue; preserve SQLAlchemy 2.x + Alembic portable types and project-scoped repository interfaces for clean migration to PostgreSQL (`psycopg`) later.

---

## Options Considered

### Option A: Unified TypeScript Full-Stack on Node.js 24 LTS (`npm` Workspaces) *(Not Selected)*

- **Stack:** Node.js `v24.18.0` + Fastify 5 + Zod + Playwright TS + `@google/genai` + `node:sqlite` + Drizzle ORM + React 19/Vite + `exceljs` + Playwright `page.pdf()`.

| Pros | Cons / Risks |
| :--- | :--- |
| Native Playwright runtime (no stdio driver wrapper) and single language across frontend/backend via shared Zod schemas. | Smaller Python-native AI/AST/data ecosystem (`sqlglot`, `openpyxl`, `cryptography`). |
| Zero native compilation on Windows via Node 24's unflagged `node:sqlite`. | `node:sqlite` `DatabaseSync` is synchronous (blocks event loop on heavy queries) and newer than SQLite + SQLAlchemy 2.x/Alembic. |

### Option B: Python 3.13 (`uv` + FastAPI + Playwright Python + SQLAlchemy 2.x) + React 19 / Vite Frontend *(SELECTED)*

- **Backend / Runtime:** Python `3.13` (pinned `>=3.12,<3.14` via `uv` and `.python-version`) + FastAPI + Uvicorn + Pydantic v2 + `playwright.async_api` + SSE (`sse-starlette` or native `StreamingResponse` with `Last-Event-ID` ring buffer)
- **LLM Layer:** Official `google-genai` Python SDK wrapped behind an `LlmProvider` Protocol (`GeminiProvider` and deterministic `MockReplayProvider` with strict `CASSETTE_MISS` fail-closed mode)
- **Database & Jobs:** SQLite (`sqlite3` stdlib, WAL mode) + SQLAlchemy 2.x + Alembic (clean migration path to PostgreSQL via `psycopg`) behind `project_id`-scoped repository interfaces + SQLite-backed single-process async job runner (`jobs` table)
- **Frontend:** React 19 + Vite + TypeScript + Tailwind CSS + TanStack Query, consuming OpenAPI-generated TypeScript types (`openapi-typescript` from FastAPI OpenAPI schema)
- **Reports:** Hardened Playwright Chromium `page.pdf()` (isolated synthetic `route()` HTML response, HTTP CSP, `offline=True`, `java_script_enabled=False`) for PDF — **explicitly chosen over WeasyPrint to avoid Windows GTK3/Pango/Cairo DLL setup** — plus `openpyxl` for multi-sheet `.xlsx`
- **Security & DB Guard Libraries:** `cryptography` (`AESGCM`, `HKDF`), `httpx` (pinned-IP `AsyncHTTPTransport` + streaming `aiter_bytes()`), `sqlglot` (SQL AST allowlist), `structlog` (redacted JSON logging)
- **Testing & Evals:** `pytest` + `pytest-asyncio` + `ruff` + `mypy` + `pip-audit` (backend); Vitest + `npm audit` (frontend); `evals/` golden harness using `MockReplayProvider`
- **Orchestration:** Custom explicit Python Orchestrator state machine coordinating 8 typed agent stage modules (no third-party multi-agent framework)

| Pros | Cons / Risks |
| :--- | :--- |
| **Mature ecosystem for AI/SDET internals:** First-class Pydantic v2, `google-genai`, `sqlglot` AST parsing, `cryptography`, `openpyxl`, and SQLAlchemy 2.x/Alembic. | **Dual-language boundary:** Backend is Python and frontend is TypeScript. **Mitigation:** `openapi-typescript` generates frontend DTOs straight from FastAPI OpenAPI so zero manual schema duplication drifts. |
| **Pinned Python 3.13 avoids 3.14 wheel risk:** Both `cpython-3.13.18` and `cpython-3.12.10` are already installed locally; `uv.lock` guarantees reproducible Windows wheels. | **Playwright Node-driver indirection:** `playwright.async_api` runs a bundled Node driver subprocess over stdio. **Mitigation:** Explicit `env` scrubbing on `launch(env=...)`, Windows process-tree cleanup (`taskkill /T /F` / Job Object), and tight unit/integration timeouts. |
| **No Windows PDF native pain:** Reuses already-installed Playwright Chromium `page.pdf()` instead of requiring GTK3/WeasyPrint binaries. | **Python `str` memory residual & subprocess spawn:** Immutable Python strings cannot be wiped before GC; Windows `multiprocessing` uses `spawn` (inheriting `os.environ` unless explicitly stripped). **Mitigation:** `bytearray` zeroing where possible, scrubbed child `env`, and documented V8/CPython residual. |
| **Battle-tested ORM & Postgres path:** SQLAlchemy 2.x + Alembic with portable types migrates smoothly to PostgreSQL (`psycopg`). | **SQLite concurrency ceiling:** Best for single-operator / small-team local use (1–2 concurrent runs); mitigated with WAL, `BEGIN IMMEDIATE`, and indexes. |
| **Zero Docker & exact control:** Runs natively on Windows with `uv` + `npm`, zero opaque multi-agent frameworks, and 100% deterministic offline replay evals. | **Manual orchestration boilerplate (~350–550 LOC):** Accepted intentionally for auditability, exact 11-step loop control, and safety-gate visibility. |

### Option C: Distributed Heavy Stack (LangGraph / CrewAI + Celery + Redis + PostgreSQL + Docker) *(Not Selected)*

- **Stack:** Containerized multi-service deployment (API, Redis broker, Celery workers, PostgreSQL/`pgvector`, MinIO, LangGraph/CrewAI).

| Pros | Cons / Risks |
| :--- | :--- |
| Built for multi-tenant SaaS horizontal scaling and distributed browser farms from day one. | **Blocked locally:** Docker is **not installed**; Redis/Postgres/Celery add heavy ops friction before Phase 1 starts. |
| Out-of-the-box graph checkpointing and worker concurrency controls. | **Opaque agent abstractions:** Fights deterministic 11-step execution control, exact safety gating, token accounting, and cassette-based offline evals. Violates minimalism rule. |

---

## Decision

**Adopt Option B: Python 3.13 (`uv` + FastAPI + Pydantic v2 + SQLAlchemy 2.x/Alembic + SQLite + Playwright Python + `google-genai`) + React 19 / Vite / TypeScript / Tailwind CSS Frontend.**

### Locked Phase 0/1 Decisions (2026-12-29)

| Decision Area | Locked Choice | Notes |
| :--- | :--- | :--- |
| **Tech Stack & Runtime** | **Option B** (Python `>=3.12,<3.14`, `.python-version` = `3.13` via `uv` + React/Vite frontend) | Both `cpython-3.13.18` and `cpython-3.12.10` already installed |
| **Dashboard Auth Mode** | **Single-operator local mode** | Bound to `127.0.0.1` + auto-generated CSPRNG `VTRON_ADMIN_TOKEN` + `Host`/`Origin`/`X-Vtron-CSRF` + `HttpOnly; SameSite=Strict; Path=/api` cookie for SSE |
| **Production Testing Policy** | **Read-only + typed 7-day expiring auth + `1 req/s` cap** *(conservative default retained — Q3 left blank)* | Enforced via SQLite `CHECK` constraints + Step 7 re-check; pending any user override |

### Architectural Specifications

1. **Runtime, Packaging & Lockfiles:** Python `3.13` (`requires-python = ">=3.12,<3.14"`) managed with `uv` (`backend/pyproject.toml`, `backend/.python-version`, committed `backend/uv.lock`). Frontend uses `npm` (`frontend/package.json`, committed `frontend/package-lock.json`). CI enforces `uv sync --frozen`, `pip-audit`, `ruff`, `mypy`, `pytest`, `npm ci`, `npm audit`, and `vitest`.
2. **Web API, OpenAPI Contract & Live Streaming:** FastAPI + Uvicorn bound strictly to **`127.0.0.1`**, Pydantic v2 models as single source of truth, `openapi-typescript` generating `frontend/src/api/generated.ts` (zero manual schema drift). **Server-Sent Events (SSE)** (`sse-starlette` or native `StreamingResponse` with `Last-Event-ID` ring buffer) stream live telemetry; REST `POST` endpoints handle control commands.
3. **Browser Automation Engine:** `playwright.async_api` (Chromium first; Firefox/WebKit on demand in Phase 6) with per-project isolated `BrowserContext` instances, **scrubbed child-process `env`** (`VTRON_*` and `GEMINI_*` stripped), `service_workers="block"`, `accept_downloads=False`, auto-dismissed dialogs, and **all egress routed through a local Python `asyncio` authenticating HTTP/CONNECT forward proxy** (single DNS lookup per socket via `loop.getaddrinfo()`, strict `ipaddress` 128-bit canonical validation & transition-range blocklist, direct connect to pinned IP) backed by `context.route(re.compile(".*"), ...)` and `context.route_web_socket(...)` (incl. popups via `context.on("page")`). Windows kill switch terminates entire browser **process trees** (`taskkill /T /F` / Windows Job Object).
4. **HTTP Client (`APIENG`):** `httpx.AsyncClient` with `follow_redirects=False` (manual hop re-validation up to 5 hops, forbidding `https -> http` downgrades, stripping `Authorization`/`Cookie`/secret headers on cross-origin redirect), custom `PinnedIPTransport` (setting `request.extensions["sni_hostname"] = host` and preserving `Host` header while connecting to the verified pinned IP — never `verify=False`!), and streaming `aiter_bytes()` aborting immediately if post-decompression bytes exceed cap.
5. **LLM Provider Abstraction:** `LlmProvider` Python `Protocol` with:
   - `GeminiProvider` using the official **`google-genai`** SDK (`from google import genai; genai.Client(api_key=...)`), supporting structured JSON-schema outputs, function calling, and multimodal screenshot analysis; model IDs loaded strictly from env vars (`VTRON_MODEL_REASONING`, `VTRON_MODEL_FAST`, `VTRON_MODEL_VISION`).
   - `MockReplayProvider` reading/writing deterministic JSON cassettes (canonical SHA-256 `request_key`, strict fail-on-miss returning `CASSETTE_MISS`, synthetic token/cost injection for offline budget tests).
   - No LangChain/LangGraph/CrewAI/AutoGen dependency in v1.
6. **Multi-Agent Orchestration:** One deterministic, SQLite-checkpointed **SDET Orchestrator** state machine invoking **8 cohesive Python agent stage modules** — each with its own versioned prompt file (`backend/prompts/v1/*.md`), strict Pydantic v2 I/O schema, least-privilege tool allowlist, and token/step/time budget.
7. **Persistence & Job Execution:** Python `sqlite3` (never calling `enable_load_extension(True)`!) + SQLAlchemy 2.x + Alembic with WAL mode, `PRAGMA foreign_keys=ON`, `PRAGMA trusted_schema=OFF`, `PRAGMA secure_delete=ON`, `busy_timeout=5000`. Portable column types (TEXT UUIDs/ISO UTC timestamps, INTEGER counters/booleans, TEXT JSON validated by Pydantic) with `UNIQUE (project_id, id)` + **composite foreign keys** on tenant tables, wrapped in `project_id`-scoped repository interfaces. `audit_events` omits `ON DELETE CASCADE`; hash-chain appends and budget reservations execute inside **`BEGIN IMMEDIATE`** transactions. Persistent SQLite `jobs` queue runs inside `backend` with startup crash recovery and online backups via `VACUUM INTO`.
8. **Artifact & Session Storage:** Content-addressed local store under `data/artifacts/<project_id>/` (metadata + SHA-256 checksums in DB) behind an `ArtifactStore` Protocol (S3/GCS swap-ready). Encrypted Playwright `storage_state` lives **outside `data/artifacts/`** in `data/sessions/<project_id>/` (Windows NTFS `icacls` current-user-only documented in `docs/runbook.md`).
9. **Exports:** Hardened Playwright Chromium `page.pdf()` (synthetic `context.route(re.compile(".*"), ...)` returning HTML with HTTP `CSP: default-src 'none'; sandbox; ...`, `offline=True`, `service_workers="block"`, `java_script_enabled=False`, stripped/allowlisted `<a href>`, magic-byte raster `data:` caps, XML-escaped SVG, render timeout + page/byte caps) + **`openpyxl`** (trimmed Unicode/control + `|` formula neutralization, `ILLEGAL_CHARACTERS_RE` XML stripping, 32,760-char truncation, plain string cell types `data_type='s'` — never formulas or hyperlinks — Windows reserved-name sanitization + RFC 5987 `Content-Disposition`).
10. **Secrets & Encryption:** Python `cryptography` (`AESGCM` + `HKDF` SHA-256) storing **one encrypted JSON blob per entry** with unique 96-bit random IV (`os.urandom(12)`), 128-bit GCM tag, separate per-deployment random `kdf_salt_hex`, `info=f"vtron-vault-v1|{project_id}|{key_version}".encode()`, and mandatory GCM AAD binding `(project_id, environment_id, entry_id, handle_label, key_version)`. `VTRON_MASTER_KEY` lives exclusively in env / Windows Credential Manager. Tokens and webhook HMAC-SHA256 checks use `hmac.compare_digest`. Plaintext `bytearray` buffers are zeroed in place (immutable Python `str` GC residual documented).
11. **Optional Read-Only Target DB Inspection (Phase 6+):** Modular connector registry (`backend/src/vtron/integrations/db_connectors/`) guarded by **`sqlglot` AST allowlist** (single pure `SELECT` only — no regex!). SQLite targets use `os.path.realpath`, reject NTFS junctions/symlinks/UNC/V-TRON dirs, open `file:<posix_path>?mode=ro` URI (`uri=True`, `load_extension` disabled), `PRAGMA query_only=ON; PRAGMA trusted_schema=OFF;`, `conn.set_authorizer(...)` denying `ATTACH`/`DETACH`/`PRAGMA`/writes, executed in a **terminable child subprocess (`multiprocessing.Process` spawn with scrubbed `env`)** killed via `.terminate()`/`.kill()` at 5s. Postgres/MySQL (`psycopg`/`asyncpg`, `pymysql`) enforce `SSRFGuard`, `SELECT`-only DB user, `BEGIN READ ONLY`, server-side timeout/`LIMIT 50`/`16 KB` cap, `local_infile=False`, and AST-column + regex PII masking.
12. **Local API & Logging Hardening:** FastAPI ASGI middleware enforces strict `Host` allowlist (`127.0.0.1:<port>`, `localhost:<port>`), exact `Origin`, `X-Vtron-CSRF` on mutating routes, `frame-ancestors 'none'`, `hmac.compare_digest` token check, `HttpOnly; SameSite=Strict; Path=/api` cookie for SSE (never token in query string!), Vite proxy aligned to `127.0.0.1`, minimal unauthenticated `GET /api/health` (`{ "status": "ok" }`), and `structlog` JSON logging with a dedicated secret-redaction processor.

### Why SSE Over WebSockets for Live Execution Dashboard

Live execution streaming is overwhelmingly **server-to-client** (status updates, step transitions, logs, screenshot artifact events, counters). SSE runs over standard HTTP/1.1+, reconnects natively via `EventSource` with `Last-Event-ID` replay from an in-memory/SQLite ring buffer, avoids bidirectional framing complexity, and works cleanly with FastAPI + `HttpOnly` cookie auth. User commands (pause, resume, abort, approve) use audited, Pydantic-validated REST `POST` endpoints.

---

## Consequences

### Positive

- **Zero Docker & Zero WeasyPrint/GTK setup on Windows:** `uv sync`, `uv run playwright install chromium`, and `npm ci` work natively.
- **Zero manual contract drift:** FastAPI Pydantic v2 models -> OpenAPI JSON -> `openapi-typescript` generates frontend types automatically.
- **Strong security & eval library depth:** `cryptography`, `sqlglot`, `httpx`, `openpyxl`, `structlog`, and `pytest` are battle-tested Python standards.
- **Safe, replayable AI engineering:** Explicit Orchestrator + strict fail-on-miss `MockReplayProvider` tests every prompt edit, safety gate, and taxonomy case offline before spending Gemini API tokens.
- **Clean Postgres migration path:** SQLAlchemy 2.x + Alembic portable types migrate directly to PostgreSQL (`psycopg`).

### Negative / Trade-offs Accepted

- **Single-node SQLite concurrency ceiling:** Best suited for local/single-team use (default 1–2 concurrent execution runs). **Mitigation:** WAL mode, `BEGIN IMMEDIATE`, `busy_timeout=5000`, mandatory `(project_id, ...)` indexes.
- **Playwright Node-driver subprocess overhead:** `playwright.async_api` communicates with a bundled Node driver over stdio. **Mitigation:** Timeouts, scrubbed `env`, and Windows process-tree kill on cancel/crash.
- **Python `str` & `spawn` env residuals:** Immutable Python `str` secrets passed to Playwright/`httpx` cannot be deterministically zeroed before GC, and Windows `multiprocessing` defaults to `spawn` (inheriting parent `os.environ` unless explicitly replaced). **Mitigation:** Zero `bytearray` buffers, pass minimal explicit `env` dicts to subprocesses, and document residual risk.
- **Shared single-browser-process blast radius:** Per-project Playwright `BrowserContext` instances isolate cookies, storage, and permissions, **not** OS-level renderer/GPU process exploits from a malicious target page. **Mitigation:** Authorized apps only, scrubbed browser `env`, downloads/SWs/unproxied WebRTC blocked, and OS container/microVM isolation tracked as Revisit Trigger #3.
- **Large Playwright browser downloads:** Full Chromium + Firefox + WebKit takes ~1–1.5 GB disk. **Mitigation:** Phase 1 installs Chromium only; Firefox/WebKit installed on demand in Phase 6.

---

## Revisit Triggers

Re-evaluate this ADR (and create `docs/adr/0002-...md`) if **any** of the following occur:

1. **Multi-user concurrent SaaS deployment:** >5 concurrent users or >3 concurrent active browser execution jobs causing SQLite write contention or workstation RAM exhaustion -> migrate SQLAlchemy 2.x repositories to **PostgreSQL** (`psycopg`), move `ArtifactStore` to S3/GCS, and extract execution workers to a queue-backed container fleet (Docker/Redis/Celery or Dramatiq).
2. **Python 3.14 ecosystem maturity or `async` SQLite driver need:** Revisit pinning `>=3.12,<3.14` once all pinned packages (incl. `sqlglot`, `cryptography`, `playwright`, `psycopg`) ship verified Windows `cp314` wheels and pass full CI.
3. **Browser-pool OS isolation requirement:** If untrusted public third-party sites require stronger process/network sandboxing than Playwright context + forward egress proxy -> isolate browser runners inside ephemeral containers or microVMs.
4. **External MCP or multi-host agent requirement:** If V-TRON needs to consume/expose MCP servers -> add an MCP client adapter inside `backend/src/vtron/tools/` without rewriting the core platform.
5. **Bi-directional high-frequency interactive browser control:** If users need to remotely click/type into a live 30fps browser canvas -> add a scoped WebSocket endpoint alongside SSE solely for that view.
