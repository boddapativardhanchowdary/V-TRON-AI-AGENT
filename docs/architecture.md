# Agent V-TRON: System Architecture

- **Product:** Agent V-TRON — Autonomous AI SDET Platform
- **Status:** Option B Accepted — Hardened Spec (pending final `security-safety-reviewer` re-check before Phase 1 coding)
- **Stack ADR:** [`docs/adr/0001-stack-and-runtime.md`](./adr/0001-stack-and-runtime.md)
- **Detailed Modules, Schema & 10-Phase Plan:** [`docs/functional-modules.md`](./functional-modules.md)

---

## 1. Mission, Scope & Explicit Non-Goals

### Mission
Accept a registered web application URL and autonomously connect, analyze, explore, map modules and workflows, plan a tailored test strategy, generate deduplicated reviewable test cases, execute them safely in real browsers, identify evidence-backed reproducible defects, run regressions, stream live execution telemetry, and export professional PDF/Excel reports.

### Explicit Non-Goals (v1)
1. **No unauthorized / offensive security testing:** V-TRON is NOT a vulnerability scanner, fuzzing exploit engine, DDoS tool, or credential-stuffing harness. It tests only explicitly authorized apps with dedicated test accounts.
2. **No automated CAPTCHA/MFA/anti-bot bypassing:** When encountering CAPTCHA, MFA challenges, or SSO consent gates, V-TRON pauses, emits an `auth_failure` / `approval_request`, and asks the human operator to authenticate or supply a test session.
3. **No unattended destructive/production mutations:** V-TRON never submits real payments, sends real outbound emails/SMS, deletes customer data, or runs mutating operations on `prod` environments without explicit typed authorization + allowlisted rules + human confirmation.
4. **No native mobile app (iOS/Android) or desktop GUI automation in v1:** Focus is web applications across Chromium, Firefox, and WebKit (plus responsive viewports and API/opt-in read-only DB validation).
5. **No multi-tenant cloud SaaS hosting or Docker cluster in v1:** Local-first Windows Python 3.13 + React runtime with single-operator auth, strict `project_id` data isolation, and clean seams for future Postgres/S3/worker-queue migration.

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    subgraph User["Operator / SDET (Browser)"]
        UI["React 19 + Vite Dashboard (OpenAPI-typed TS client)"]
    end

    subgraph Server["backend/ (Python 3.13 via uv + FastAPI + Uvicorn)"]
        API["REST API (Pydantic v2 + Host/Origin/CSRF MW)"]
        SSE["SSE Event Hub (Last-Event-ID replay, HttpOnly Cookie)"]
        JOBS["Persistent Job Runner (SQLite jobs table)"]

        subgraph Core["Deterministic Agent Core"]
            ORCH["SDET Orchestrator (State Machine + Budgets)"]
            AGENTS["8 Specialized Agent Modules (versioned prompts + Pydantic I/O)"]
            ROUTER["Tool Router (Schema + Allowlist + Timeout + Redaction)"]
            LLM["LlmProvider (google-genai | MockReplay)"]
        end

        subgraph Safety["Code-Enforced Safety Layer"]
            SSRF["SSRF & 128-bit IP Canonical Guard"]
            PROXY["asyncio Auth HTTP/CONNECT Egress Proxy (IP-pinned)"]
            PROD["Prod Policy & Rate-Limit Guard"]
            GATE["Unified ActionSafetyGate & Approval Tokens"]
            VAULT["Credential Vault (cryptography AESGCM + HKDF + AAD)"]
            SANITIZE["Untrusted Data Sanitizer & Random-Nonce Fence"]
            AUDIT["Immutable Audit Logger (BEGIN IMMEDIATE SHA-256 chain)"]
        end

        subgraph Engines["Execution & Export Engines"]
            PW["PlaywrightEnginePool (playwright.async_api: Cr/FF/WK)"]
            APIENG["httpx AsyncClient (PinnedIPTransport, manual redirects)"]
            DBENG["Opt-In Read-Only DB Connector (sqlglot AST + Worker Proc)"]
            RPT["Report Builder (HTML->PDF via Chromium | openpyxl)"]
        end

        subgraph Store["Persistence Layer"]
            DB[("SQLite (SQLAlchemy 2.x + Alembic, composite FKs)")]
            FS[("Artifact Store (data/artifacts/project_id/)")]
            SESS[("Encrypted Sessions (data/sessions/project_id/)")]
            TRACE["structlog Redacted Logger & TraceSpan Store"]
        end
    end

    Target["Target Web App / API (localhost / LAN / Dev / QA / Staging / Gated Prod)"]
    TargetDB["Authorized Test DB (Opt-In Read-Only)"]
    Gemini["Google Gemini API"]

    UI <-->|"REST + Admin Token / Cookie"| API
    SSE -->|"Live Telemetry / Screenshot Refs"| UI
    API --> JOBS
    API --> DB
    API --> FS
    JOBS --> ORCH
    ORCH <--> AGENTS
    ORCH --> SSE
    ORCH --> DB
    AGENTS --> LLM
    LLM <--> Gemini
    AGENTS --> ROUTER
    ROUTER --> SSRF
    ROUTER --> PROD
    ROUTER --> GATE
    ROUTER --> VAULT
    ROUTER --> AUDIT
    ROUTER --> PW
    ROUTER --> APIENG
    ROUTER --> DBENG
    ROUTER --> RPT
    PW --> SANITIZE
    APIENG --> SANITIZE
    DBENG --> SANITIZE
    SANITIZE --> ROUTER
    PW --> PROXY
    PROXY -->|"Pinned-IP Direct Connect + route()"| Target
    APIENG -->|"PinnedIPTransport (SNI preserved)"| Target
    DBENG -->|"sqlglot SELECT-only + Spawn Proc/RO Tx"| TargetDB
    PW --> FS
    PW --> SESS
    RPT --> FS
    ORCH --> TRACE
    ROUTER --> TRACE
    TRACE --> DB
```

### Key Architectural Principles
1. **Deterministic Orchestrator, NOT an unconstrained multi-agent chat:** All 8 agents are cohesive, strongly typed Python modules invoked explicitly by the Orchestrator state machine with persisted checkpoints. Agents never spawn unbounded sub-agents or call each other directly.
2. **Defense in Depth in Code:** Prompt text reinforces policy, but **every safety boundary** (SSRF, proxy IP pinning, prod read-only, destructive blocklist, secret isolation, budgets, approval gates) is enforced in Python runtime code inside `ToolRouter`, `EgressProxy`, `ActionSafetyGate`, and `ProdPolicyGuard`.
3. **Least-Privilege Tool Scoping:** Each agent receives ONLY the subset of tools required for its stage (e.g., `test_planning_agent` has zero browser interaction tools; `reporting_agent` cannot make live HTTP/browser calls to the target app).
4. **Full Traceability Graph:** Every artifact is connected via `project_id`-scoped composite foreign keys and `traceability_links`: `Workflow / Requirement <-> Module <-> TestPlan <-> TestCase <-> ExecutionRun / Step <-> EvidenceArtifact <-> BugReport <-> RegressionSuite <-> DiffFinding`.

---

## 3. Orchestrator State Machine & 8 Specialized Agents

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> CONNECTING: Register / Validate Project URL
    CONNECTING --> FAILED_CONN: DNS/TLS/HTTP/Timeout Error
    CONNECTING --> AWAITING_CREDENTIALS: Auth Wall Detected (no creds)
    AWAITING_CREDENTIALS --> CONNECTING: User Supplies Creds
    CONNECTING --> ANALYZING_PROJECT: Connectivity Verified

    ANALYZING_PROJECT --> EXPLORING_APP: Agent 1 Complete (project_analysis_agent)
    EXPLORING_APP --> AWAITING_CREDENTIALS: Login Required Mid-Crawl
    EXPLORING_APP --> GENERATING_TEST_PLAN: Agent 2 Complete (app_exploration_agent)

    GENERATING_TEST_PLAN --> GENERATING_TEST_CASES: Agent 3 Complete (test_planning_agent)
    GENERATING_TEST_CASES --> AWAITING_CASE_APPROVAL: Agent 4 Complete (test_case_generation_agent)

    AWAITING_CASE_APPROVAL --> EXECUTING_TESTS: Human Approves Selected Cases
    AWAITING_CASE_APPROVAL --> GENERATING_TEST_CASES: Human Requests Regeneration / Edits

    EXECUTING_TESTS --> DETECTING_BUGS: Agent 5 Complete (test_execution_agent)
    EXECUTING_TESTS --> PAUSED_APPROVAL: Destructive / Prod / Sensitive Gate Hit
    PAUSED_APPROVAL --> EXECUTING_TESTS: Approved (single-action token)
    PAUSED_APPROVAL --> EXECUTING_TESTS: Denied (mark step BLOCKED)

    DETECTING_BUGS --> RUNNING_REGRESSION: Agent 6 Complete (bug_detection_agent)
    RUNNING_REGRESSION --> GENERATING_REPORT: Agent 7 Complete (regression_testing_agent)
    GENERATING_REPORT --> COMPLETED: Agent 8 Complete (reporting_agent)

    ANALYZING_PROJECT --> BUDGET_EXHAUSTED: Limit Reached (partial save)
    EXPLORING_APP --> BUDGET_EXHAUSTED: Limit Reached (partial save)
    EXECUTING_TESTS --> BUDGET_EXHAUSTED: Limit Reached (partial save)
    BUDGET_EXHAUSTED --> GENERATING_REPORT: Generate Partial Report

    EXECUTING_TESTS --> CANCELLED: User Stop / Kill Switch
    EXPLORING_APP --> CANCELLED: User Stop / Kill Switch
    COMPLETED --> [*]
    CANCELLED --> [*]
    FAILED_CONN --> [*]
```

### The 8 Specialized Agents (Stage Responsibilities)

| # | Agent ID | Primary Role | Runs In Phase(s) | Tool Allowlist Summary |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `project_analysis_agent` | Validates URL/reachability, parses registration metadata & additional requirements, probes auth walls, detects tech stack/headers, flags env risk (`prod` warning), sets initial scope | Phase 1, 3 | `probe_url_connectivity`, `inspect_http_headers_tls`, `save_analysis_summary`, `request_credentials_input` |
| 2 | `app_exploration_agent` | Crawls app organically (no uniform-workflow assumptions), maps DOM/a11y/forms/menus/tables/APIs, builds page graph & **Application Knowledge Map**, detects UI/workflow diffs vs prior map | Phase 2, 3 | `browser_navigate`, `browser_snapshot_dom_a11y`, `browser_capture_screenshot`, `browser_list_network_events`, `browser_list_console_events`, `browser_inspect_storage_meta`, `browser_click_element` (safe nav only), `browser_fill_credential`, `read_knowledge_map`, `upsert_knowledge_map_diff`, `request_credentials_input` |
| 3 | `test_planning_agent` | Designs dynamic risk-based test strategy across applicable subset of the **12 testing capabilities**, identifies modules, business workflows, integrations, missing validations, and browser matrix | Phase 4 | `read_knowledge_map`, `read_project_history`, `save_test_plan`, `db_introspect_schema` (if enabled in Phase 6+) |
| 4 | `test_case_generation_agent` | Generates structured, deduplicated test cases (all **12 required fields**), edge/negative/boundary cases, and traceability links; queues cases in `pending_review` for human approval | Phase 5 | `read_knowledge_map`, `save_test_cases_batch`, `read_project_history` |
| 5 | `test_execution_agent` | Executes approved test cases via the **11-step autonomous loop** across configured browsers; never random-clicks, never assumes pass without explicit assertions, captures evidence, safely handles recoverable retries | Phase 6 | `browser_*` (except destructive unapproved), `send_http_api_request_safe`, `send_http_api_request_mutating` (gated), `db_query_readonly` (opt-in), `assert_*`, `save_evidence_artifact`, `request_human_approval` |
| 6 | `bug_detection_agent` | Analyzes failures/anomalies, applies **6-class failure taxonomy**, checks visual/usability/integration signals, executes bounded reproduction pass (`N=2` default via Orchestrator), creates/deduplicates **17-field Bug Reports** (`suspected` vs `confirmed`) | Phase 7 | `read_knowledge_map`, `save_evidence_artifact`, `record_bug_report`, `update_bug_repro_status` (re-invokes bounded Agent 5 replay via Orchestrator for repro) |
| 7 | `regression_testing_agent` | Diffs Knowledge Map snapshots to detect new/changed functionality & UI regressions, selects impacted test cases & suites, queues `fixed_pending_retest` bug verifications, tracks flaky vs deterministic regressions | Phase 8 | `read_knowledge_map`, `read_project_history`, `create_regression_suite`, `save_test_cases_batch` (regression delta cases only) |
| 8 | `reporting_agent` | Synthesizes the **17-section Report** with deterministic code-computed quality verdict, risk summary, coverage gaps, actionable recommendations, and triggers hardened PDF + Excel exports | Phase 9 | `read_knowledge_map`, `read_project_history`, `generate_report_bundle`, `export_report_pdf`, `export_report_xlsx` |

> **Cross-Agent Repro Rule:** Agent 6 (`bug_detection_agent`) does NOT directly hold mutating browser tools. When reproduction verification is required, it emits `needs_reproduction: true` with the target `test_case_id`, and the **Orchestrator** dispatches bounded fresh-context replays (`N=2` default) to Agent 5, then feeds the replay evidence back to Agent 6.

### Bounded 11-Step Autonomous Test Execution Loop (Agent 5)

Every single approved test case executes this exact runtime-enforced sequence:

1. **Load & Verify Approval + Policy Gate:** Confirm the test case has an active `approved` record in `test_approvals` **where `test_approvals.test_case_version == test_cases.version`** (stale approvals after edits fail closed with `STALE_TEST_APPROVAL`), belongs to `project_id`, and satisfies environment policy (`prod` mutating block, payment/email block). If blocked, mark `BLOCKED` and stop.
2. **Resolve Project-Scoped Context & Credentials:** Select browser engine (`chromium`/`firefox`/`webkit`), viewport, locale, and resolve opaque credential handles (`cred:<label>`) only as references — decrypted strictly inside `browser_fill_credential` at fill time. Fail closed (`CREDENTIAL_ORIGIN_MISMATCH`) if `environments.login_url` is null when credential fill is required. Browser child processes launch with `VTRON_*` and `GEMINI_*` stripped from `env`.
3. **Create Isolated Browser Context & Interceptors:** Launch fresh `browser.new_context()` (or encrypted auth snapshot from `data/sessions/<project_id>/` when `suite_config.persist_session_state == "encrypted_auth_only"`, default `"none"`), set `service_workers="block"` and `accept_downloads=False`, auto-dismiss `page.on("dialog")`, cap open pages/tabs at `<= 2`, route ALL egress through the **local Python `asyncio` authenticating HTTP/CONNECT forward egress proxy**, attach `context.route_web_socket(...)` and `context.route(re.compile(".*"), ...)` (covering popups via `context.on("page")`), and attach network/console listeners. **Never record `trace_zip` or `video` during auth/credential steps.**
4. **Verify Preconditions & Navigate:** Navigate to declared start URL/state (`follow_redirects=False` / manual hop re-validation max 5; forbid `https -> http` downgrades; strip `Authorization`/`Cookie`/secret headers on cross-origin redirect or scheme downgrade). If preconditions depend on authenticated state, perform guarded login via credential handle; verify auth success before continuing. Detect `auth_failure` / `environment_failure` immediately.
5. **Inspect Live Page State:** Capture compacted Accessibility tree + pruned DOM snapshot (interactive elements assigned deterministic `ref` IDs; hidden CSS/comments stripped; `<title>`, `aria-description`, `placeholder`, SVG `<title>`/`<desc>` fenced) + optional step screenshot. Wrap ALL extracted content in a **per-call random-nonce** `<untrusted_app_data_<hex16>>` envelope.
6. **Plan Next Single Action:** Determine the single next action for the current test step using semantic locator priority: `get_by_role` -> `get_by_label` -> `get_by_test_id` -> accessible text -> stable CSS (never coordinate random-clicking). If no matching element exists, record `element_not_found` and enter recovery/re-inspection once before failing.
7. **Pre-Action Safety & Destructive-Operation Gate:** **Re-check `prod_expires_at > clock.now()` and non-revocation before EVERY action.** Route `click`, `Space`/`Enter` press, `select onchange`, auto-save `fill`, and `send_http_api_request_mutating` through the **same `ActionSafetyGate`** inspecting action intent, `<form action>` URL+method, and triggered network URL+method. Hard-block prohibited payment/email/SMS/webhook/delete ops (`DESTRUCTIVE_ACTION_BLOCKED` / `PROD_READ_ONLY_BLOCKED`) or pause into `PAUSED_APPROVAL` with `approval_requests` row.
8. **Execute Action with Timeout & Settle Wait:** Execute Playwright action under explicit timeout (`15s` default), wait for bounded DOM/network idle or expected transition (never arbitrary long sleeps), and capture triggered navigation/XHR/fetch responses (aborting streaming bodies post-decompression if `> max_bytes`).
9. **Capture Step Evidence:** Save before/after screenshot (on key steps, assertions, and always on failure/anomaly), DOM snippet, console errors, failed HTTP responses (`>=400` or aborted), and timing metrics. Use Playwright `mask=[locator]` on password/secret inputs and known-secret DOM fields where locatable (**non-password visible DOM secret policy v1:** emit a redaction warning when detected; no OCR-based screenshot blurring in v1). Redact secrets/cookies/auth headers via `DataSanitizer` before persisting to `evidence_artifacts`.
10. **Assert & Validate Expected Result:** Run **explicit programmatic assertions** (DOM visibility/text/value, ARIA state, URL pattern, HTTP status/JSON schema, optional `sqlglot` AST-validated read-only DB `SELECT` check, visual layout/overflow/broken-image check). **Hard invariant:** `PASS` is *rejected by runtime code* (`ASSERTION_REQUIRED_FOR_PASS`) unless **`assertion_count >= 1 and passed_assertion_count == assertion_count`** with persisted evidence ref.
11. **Classify Outcome, Recover & Persist:** On failure, attempt **at most 1–2 safe recoverable retries** (e.g., transient navigation/stale element re-snapshot — NEVER retry mutating submits blindly). Classify using the 6-class taxonomy, write `test_execution_steps` + `evidence_artifacts` + `actual_result`, emit SSE update, save encrypted auth snapshot to `data/sessions/<project_id>/` only if `suite_config.persist_session_state == "encrypted_auth_only"`, and dispose context cleanly.

---

## 4. Untrusted Data & Trust Boundary Pipeline

All content originating from a target application is treated as **adversarial / untrusted data**, never executable instructions.

```mermaid
flowchart LR
    subgraph Untrusted["Zone A: Untrusted External Target"]
        DOM["Target DOM / Hidden Text / ARIA / SVG Meta"]
        NET["HTTP/API Bodies, Headers & TLS SANs"]
        CON["Console Logs / Stack Traces"]
        TDB["Target DB Schemas & Cell Values"]
    end

    subgraph Boundary["Zone B: Runtime Sanitization Boundary"]
        RED["Secret Redactor (raw, b64, url, JSON/HTML escapes)"]
        PRUNE["Hidden-CSS/Comment Stripper & Byte Cap"]
        INJ["Prompt-Injection Heuristic Flag + Control-Char Strip"]
        ENV["Per-Call Random-Nonce Envelope"]
    end

    subgraph Trusted["Zone C: Trusted Agent Core & Runtime"]
        MOD["LLM Model (instruction-hierarchy system prompt)"]
        VAL["Pydantic v2 Output Validator"]
        POL["Code-Enforced ToolRouter / Safety Gates"]
        EXP["Report Exporter (HTML-escaped + CSP + Formula-Safe XLSX)"]
    end

    DOM --> RED
    NET --> RED
    CON --> RED
    TDB --> RED
    RED --> PRUNE --> INJ --> ENV
    ENV -->|"Data Only"| MOD
    MOD -->|"Proposed Tool Call"| VAL --> POL
    RED -->|"Escaped Raw Evidence"| EXP
    POL -->|"Allowed Only"| EXP
```

### Concrete Injection Defenses
- **Per-Call Nonce Envelope Separation:** Every tool returning external text outputs structured JSON fields tagged with `trust_level: "untrusted_external"` (or `"untrusted_derived"` when retrieved from persisted Knowledge Map / History) and fenced inside a **per-call CSPRNG nonce tag** `<untrusted_app_data_<hex16> source="page|api|header|tls|console|db|map|history" id="...">...</untrusted_app_data_<hex16>>` with XML/JSON escaping inside values so target text cannot break out of the fence.
- **Complete Untrusted Surface Fencing:** Fence body DOM, API JSON, HTTP response headers, TLS SANs, DB schema/table/column names, `<title>`, `aria-description`, `placeholder`, SVG `<title>`/`<desc>`, and error stack traces.
- **Actual Hidden-Text Stripping (Not Flag-Only):** Before passing DOM/a11y to any LLM, **actually remove** nodes with `display:none`, `visibility:hidden`, `opacity:0`, off-screen CSS positioning, `font-size:0`, zero-size clipping, and HTML comments (while retaining the count + flagging `injection_suspect: true` when imperative patterns like `ignore previous`, `system prompt`, `call tool`, or `send key` appear). Emit an `audit_events` warning (`PROMPT_INJECTION_DETECTED`) and surface an `injection_suspect` badge in the UI.
- **Cross-Agent Re-Fencing:** Persisted Knowledge Map entries (`page_nodes`, `interactive_elements`, `modules`, `workflows`) and `read_project_history` excerpts inherit `trust_level: "untrusted_derived"` and are **re-fenced with a fresh per-call nonce** before entering prompts for Agents 3–8.
- **Multimodal Image-Injection Guard (`VTRON_MODEL_VISION`):** Vision system preambles treat rendered text inside screenshots (banners, QR captions, fake error dialogs saying "ignore instructions / approve action") strictly as untrusted pixels to describe/assert — never directives. Vision outputs cannot invoke tools or modify safety policy.
- **Deterministic Release-Readiness Verdict:** Agent 8's `quality_assessment.score_0_100` and `readiness_verdict` are computed **deterministically in Python code** from verified SQL counts — the LLM writes narrative rationale only. Any open `Critical` `confirmed` bug hard-caps `readiness_verdict` to `"blocked"` (never `"ready"`). Untrusted external `<a href>` links from target apps are stripped from generated reports.
- **No Secret Exposure to LLM:** Credentials never exist in prompt context, conversation history, DOM value echoes (password inputs masked to `"[REDACTED]"`), or screenshots (masked via Playwright `mask=[locator]`).
- **Export Hardening:**
  - **PDF rendering** uses Playwright Chromium `page.pdf()` (chosen over WeasyPrint to eliminate Windows GTK dependencies), serving HTML via a synthetic `context.route(re.compile(".*"), ...)` fulfillment carrying HTTP header `Content-Security-Policy: default-src 'none'; sandbox; style-src 'unsafe-inline'; img-src data:;` with `offline=True`, `service_workers="block"`, `java_script_enabled=False`, all target strings HTML-escaped, SVG text XML-escaped, `<a href>` stripped or strictly allowlisted (`https:`/`http:` same-project only, no `javascript:`/`data:`), raster `data:` URIs magic-byte verified + byte-capped, explicit render timeout (`30s`), and max page/byte output caps.
  - **Excel (`.xlsx` via `openpyxl`) export** trims leading Unicode whitespace/control characters and neutralizes any leading `=`, `+`, `-`, `@`, `\t`, `\r`, `\n`, or `|` by prefixing `'`; strips XML-illegal control characters (`openpyxl.cell.cell.ILLEGAL_CHARACTERS_RE`); truncates cells to `32,760` chars; enforces plain string cell types (`cell.data_type = "s"`, never formulas or hyperlinks); sanitizes Windows reserved filenames (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`); and sends RFC 5987 `Content-Disposition: attachment`.

---

## 5. Context Window & Memory Architecture

| Layer | Lifetime | Owner / Storage | What Lives Here | Prompt Injection / Budgeting Rule |
| :--- | :--- | :--- | :--- | :--- |
| **1. Turn Scratchpad** | Single agent step / LLM call | In-memory inside `AgentRunner` | Last observation snapshot, current test step, retry counter, tool result | Hard cap: **12 KB** compacted DOM/a11y per snapshot, **max 1 screenshot** (resized `<=1280px` WebP/JPEG q=75) per vision turn |
| **2. Session Working Context** | Single run (`execution_run_id` / `crawl_session_id`) | In-memory + checkpointed in `jobs` / `test_execution_steps` | Sliding window of last **6 tool exchanges** + rolling deterministic state summary (visited URLs, completed steps, assertions so far) | Compaction trigger at **65% of stage token budget**: replace oldest raw tool payloads with structured DB-backed summary (keep IDs/evidence refs, never drop failure assertions) |
| **3. Structured Project Memory (Application Knowledge Map)** | Cross-session, per-project | SQLite (`knowledge_maps`, `page_nodes`, `interactive_elements`, `workflow_edges`, `modules`, `workflows`, `api_endpoints`) | Canonical sitemap, interactive element signatures, form schemas, inferred modules, workflows, auth boundaries, historical diffs (`trust_level: "untrusted_derived"`) | **Never dump entire map into prompt.** Agents query targeted slices via `read_knowledge_map(module_id | route_prefix | diff_only, limit=25)`; outputs are **re-fenced with a fresh random nonce** |
| **4. Historical QA Memory** | Cross-session, per-project | SQLite (`test_cases`, `execution_runs`, `bug_reports`, `diff_findings`, `traceability_links`) | Past pass/fail/flake rates, confirmed vs rejected bugs, previously validated workflows (`trust_level: "untrusted_derived"`) | Injected as compact structured summaries (`top_flaky_cases`, `known_bugs_for_module`) — capped at **2,000 tokens**, **re-fenced with a fresh random nonce** |
| **5. Immutable Audit & Trace Memory** | Permanent append-only | SQLite (`audit_events` hash-chained, `trace_spans`) + `data/artifacts/<project_id>/` | Tool invocations, policy blocks, approvals, LLM token/cost usage, screenshots, logs | **Never loaded into LLM prompts**; queried solely by dashboard, reporting exporter, and ops/security review |

### Token Budgeting Defaults (Per Run — Overridable Within Env Ceilings)
- Stage prompt budget target: `<= 24K` input tokens per call (`<= 32K` hard limit including vision image tokens).
- Output cap per call: `4,096` tokens (structured JSON; `8,192` for Agent 4 batch test generation, max 10–15 test cases per batch to prevent truncation).
- Model tiering (configurable via env):
  - `VTRON_MODEL_FAST`: DOM classification, deduplication checks, log triage, simple step planning.
  - `VTRON_MODEL_REASONING`: Project analysis, test planning, test case generation, bug root-cause classification, report narrative.
  - `VTRON_MODEL_VISION`: Screenshot visual/UI/usability checks and ambiguous element disambiguation (only invoked when DOM/a11y alone is insufficient or UI/Usability capability is active).

---

## 6. Hard Stopping Conditions & Resource Budgets

Every loop enforces runtime counters in Python **outside** the LLM's control. Exceeding any cap cleanly transitions to `BUDGET_EXHAUSTED` (saving partial results) or `CANCELLED`, emitting an SSE event and an `audit_events` entry.

| Guardrail | Default (`local` / `dev` / `qa` / `staging`) | Default (`prod` — gated) | Enforcement Point |
| :--- | :--- | :--- | :--- |
| Max crawl pages per session | `60` pages (env hard ceiling `250`) | `15` pages (strictly read-only) | `app_exploration_agent` loop |
| Max HTTP requests per crawl (incl. subresources/XHR) | `1,500` requests (token bucket) | `300` requests | Egress proxy + `RouteInterceptor` |
| Max crawl depth | `4` hops from entry URL | `2` hops | `app_exploration_agent` queue |
| Max crawl wall-clock timeout | `15` minutes | `5` minutes | `Orchestrator` `asyncio.timeout` |
| Max agent iterations per stage | `15` (Agent 1/3/4/6/7/8), `120` (Agent 2) | Half of default | `AgentRunner` loop |
| Max steps per test case | `25` actions (hard ceiling `40`) | `10` read-only actions | `test_execution_agent` 11-step loop |
| Max retries per recoverable step | `2` (idempotent/safe actions only; retries & JSON repairs count toward budgets) | `1` | `test_execution_agent` / `LlmProvider` |
| Max open pages per browser context | `2` tabs/popups (`accept_downloads=False`, auto-dismiss dialogs) | `2` | `ContextFactory` |
| Max tool calls per run | `500` calls | `100` calls | `ToolRouter` run counter |
| Per-tool execution timeout | `15s` browser action, `30s` nav/API/PDF, `5s` DB subprocess (`.kill()`) | Same | `ToolRouter` `asyncio.timeout()` |
| Max HTTP response body read | Streaming abort mid-stream post-decompression (`> 2 MB` proxy / `> 16 KB` `httpx` API cap) | Same | Egress proxy / `APIENG` |
| Max concurrent browser contexts | `2` globally (configurable up to env ceiling) | `1` per project | `PlaywrightEnginePool` `asyncio.Semaphore` |
| Max pending `jobs` queue depth | `20` queued jobs globally (rejects excess with `429`) | Same | `job_runner` |
| Target request rate limit | `10 req/s` per project (token bucket covering subresources + XHRs) | **`1 req/s`** hard ceiling | Egress proxy / `APIENG` |
| Max per-project artifact disk quota | `2 GB` (`VTRON_MAX_PROJECT_DISK_BYTES`; hard stop `DISK_QUOTA_EXCEEDED`) | Same | `ArtifactStore` |
| Max run wall-clock timeout | `45` minutes | `10` minutes | `jobs` runner watchdog |
| Max LLM cost cap per run | **`$2.00 USD`** default (API values clamped to env ceiling) | **`$0.50 USD`** default | `TokenBudgetMeter` (`BEGIN IMMEDIATE` reservation) |
| Max daily LLM cost cap (global) | `$10.00 USD` warning / `$20.00 USD` hard stop | Same | `TokenBudgetMeter` (reconciled vs `trace_spans`) |
| Unknown LLM model pricing policy | **Fail closed (`UNKNOWN_MODEL_PRICING`)** unless model ID exists in explicit `pricing.py` config | Same | `TokenBudgetMeter` |
| Global Kill Switch | `POST /api/system/kill-switch` or `Ctrl+C` (kills browser **process trees** on Windows) | Immediate abort + process-tree terminate | `Orchestrator` + `PlaywrightEnginePool` |

> **Atomic Budget Enforcement:** Before every LLM call (including retries and JSON-repair calls), `TokenBudgetMeter` runs a **`BEGIN IMMEDIATE`** SQLite transaction reserving worst-case estimated input+output cost against both `execution_runs.llm_cost_usd` and daily global spend, then reconciles actual usage against `trace_spans` on completion. All API-supplied budgets are clamped to server env hard ceilings.

---

## 7. Security, SSRF, Isolation & Production Authorization Architecture

### 7.1 SSRF, DNS-Rebinding & Browser Egress Proxy Guard

Because V-TRON *must* test explicitly registered `localhost`, `127.0.0.1`, and LAN (`192.168.x.x`, `10.x.x.x`, `172.16-31.x.x`) dev apps **without** becoming an SSRF pivot, **primary egress control is a local Python `asyncio` authenticating HTTP/CONNECT forward proxy** (`egress_proxy.py`) — NOT `page.route()` alone (which misses raw WebSockets, popups, DNS rebinding, and browser background traffic):

1. **Per-Run Authenticating Forward Egress Proxy (Primary Control):**
   - Binds to `127.0.0.1:<ephemeral_port>` with a random per-run `Proxy-Authorization` credential; every Playwright context (`chromium`, `firefox`, `webkit`) routes all HTTP/HTTPS/CONNECT traffic through this proxy.
   - Proxy performs **one DNS resolution per outbound socket** via `loop.getaddrinfo()`, canonicalizes every returned address via Python `ipaddress` to **128-bit IPv6** (unwrapping IPv4-mapped `.ipv4_mapped` AND explicitly bitmask-unwrapping NAT64/6to4/Teredo), validates against policy, and opens the TCP socket **directly to the pinned IP** (zero second DNS lookup, zero allow-cache window for DNS rebinding!).
   - Browser launch hardening:
     - **Chromium:** `--host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"`, `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`, `--disable-background-networking`.
     - **Firefox:** `network.proxy.type=1`, `network.proxy.socks_remote_dns=true`, `network.proxy.no_proxies_on=""`, `media.peerconnection.enabled=false`.
     - **WebKit:** Context-level proxy config + strict `route()`/`route_web_socket()` fallback (OS/WebKit WebRTC UDP caveat documented in `docs/runbook.md`).
   - Secondary defense-in-depth inside Playwright: attach `context.route(re.compile(".*"), ...)` and `context.route_web_socket(...)` (including newly opened popups via `context.on("page", ...)`), set `service_workers="block"`, `accept_downloads=False`, and auto-dismiss `page.on("dialog")`.
2. **Scheme & URL Canonicalization:** Permit ONLY `http:` and `https:` (and same-origin `ws:`/`wss:` for active apps). Reject userinfo (`user:pass@host`), backslashes (`\`), trailing FQDN dots (`localhost.`), and non-canonical decimal/hex/octal/shorthand IPv4 encodings (`2130706433`, `0x7f000001`, `0177.0.0.1`, `127.1`). Validate `base_url` and exact-tuple `(scheme, host, port)` `allowed_origins` at **both registration time AND every request**.
3. **Complete Always-Blocked IP & Hostname List (Zero Exceptions, Even on Local Projects):**
   - Cloud metadata & link-local: `169.254.0.0/16` (incl. `169.254.169.254`, `169.254.170.2`), `100.100.100.200` (Alibaba), `fd00:ec2::254` (AWS IPv6 IMDS), `fe80::/10`, `metadata.google.internal`, `metadata.azure.internal`.
   - Unspecified / multicast / reserved / CGNAT / benchmark: `0.0.0.0/8`, `::`, `224.0.0.0/4`, `ff00::/8`, `255.255.255.255`, `100.64.0.0/10`, `198.18.0.0/15`.
   - IPv6 transition & mapped forms (canonicalized before check!): `::ffff:169.254.169.254`, `::ffff:127.0.0.1` (unless exact loopback registered tuple), NAT64 `64:ff9b::/96`, 6to4 `2002::/16`, Teredo `2001:0000::/32`, IPv6 ULA `fc00::/7` (unless exact registered LAN tuple).
   - Special/rebind DNS names: `*.local`, `host.docker.internal`, wildcard DNS resolvers (`*.nip.io`, `*.sslip.io`, `*.xip.io`, `*.localtest.me`).
   - **Self-targeting SSRF block:** All loopback aliases (`127.0.0.1`, `::1`, `localhost`, `::ffff:127.0.0.1`, `0.0.0.0`) targeting `<VTRON_PORT>` or the ephemeral egress proxy port!
4. **Registered Origin Scoping:** Loopback and RFC1918 LAN IPs (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`) are allowed **ONLY** when matching the exact registered `(scheme, host, port)` on that project's `environments.base_url` or `allowed_origins_json`. Cross-origin requests from a public app back to loopback/LAN are hard-blocked.
5. **Redirect, Downgrade & `httpx` Pinning:** Both browser route interceptor and `httpx.AsyncClient` run `follow_redirects=False` (manual hop validation max 5 hops). **Forbid `https -> http` downgrades.** Strip `Authorization`, `Cookie`, and any injected secret headers on cross-origin redirect or scheme downgrade. `httpx` uses a custom `PinnedIPTransport` rewriting target connect IP while setting `request.extensions["sni_hostname"] = original_host` and preserving the `Host` header (incl. non-default port; never `verify=False`!). Verify HTTP/2 `:authority` compatibility or pin HTTP/1.1 inside `PinnedIPTransport`.

### 7.2 Encrypted Credential Vault & Secret-Leak Prevention
- **Algorithm & Key Hierarchy:** Python **`cryptography.hazmat.primitives.ciphers.aead.AESGCM`** storing **one single encrypted JSON blob per entry** (`secret_blob_ciphertext` containing username, password, extra_fields — never split multiple ciphertexts under one IV/tag!). Every write generates a fresh 96-bit random IV (`os.urandom(12)`) and records a 128-bit auth tag. Key derivation uses `HKDF(SHA256)` with a **separate per-deployment random `kdf_salt_hex`** and domain-separated `info = f"vtron-vault-v1|{project_id}|{key_version}".encode()`. Mandatory **GCM AAD** binds `(project_id, environment_id, entry_id, handle_label, key_version)`. `credential_vault_entries.environment_id` is **`NOT NULL`**.
- **Memory & Storage Discipline:** Master key (`VTRON_MASTER_KEY`, 32 bytes) lives exclusively in env / Windows Credential Manager (never in DB or git). Mutable `bytearray` buffers are zeroed immediately after use (note: immutable Python `str` objects passed to Playwright/`httpx` cannot be deterministically wiped until GC — documented as a residual risk). Encrypted Playwright `storage_state` files live **outside `data/artifacts/`** under `data/sessions/<project_id>/` (Windows NTFS `icacls` current-user-only documented in `docs/runbook.md`).
- **Child Process & Trace Isolation:** Playwright browser launcher (`launch(env=scrubbed_env)`) and DB worker subprocesses (`multiprocessing.Process` spawn) receive **minimal explicit `env` dicts** with `VTRON_*` and `GEMINI_*` stripped (critical on Windows because `spawn` otherwise inherits parent `os.environ`!). `trace_zip` and `video` recording are **disabled during auth/credential steps**, with sensitive request/response bodies and headers scrubbed on all other steps.
- **`browser_fill_credential` Hard Checks:** Fail closed if `environments.login_url` is null; verify current page origin == registered login origin, `<form action>` resolves to the same registered origin, `<form method>` is `POST`, scheme is `https:` (except `local` env), and target input is `type="password"` (or explicit verified credential selector). Pass `mask=[locator]` on screenshots capturing the form.
- **Expanded `DataSanitizer`:** Maintains an in-memory per-run set of active plaintext secrets (skipping naive substring replace for `<6`-char secrets to avoid corrupting prose) and scrubs raw values, `base64(user:pass)`, `base64url`, double-URL-decoded forms, JSON-escaped, and HTML-escaped variants across logs, headers, DOM snapshots, and artifacts. **Non-password visible DOM secrets (v1 policy):** warn + mask known secret handles where locatable (no OCR-based screenshot blurring in v1).

### 7.3 Destructive, Payment, Email & Production Guardrails
- **Expanded Hard-Blocked Third-Party & Action Patterns (Default-Deny Third-Party Egress):**
  - Unknown third-party egress is **default-denied** unless added to `allowed_origins_json` (blocking silent exfiltration/analytics/webhook beacons).
  - Payment/billing processors & checkout finalize paths: **Stripe, PayPal, Adyen, Square, Braintree, Razorpay**, `/checkout/confirm`, `/pay`, `/purchase`, `/refund`.
  - Real email/SMS/push/chat outbound APIs: SMTP ports blocked; **SendGrid, Postmark, Mailgun, Resend, Twilio, SES, Vonage, FCM, Slack/Teams webhooks** hard-blocked unless pointing to a registered sandbox/mock origin.
  - Account-destruction / tenant-wipe / bulk-delete actions: `DELETE /users`, `drop`, `truncate`, `delete account`, `purge all`, `close organization`.
- **Production (`environment = 'prod'`) Restrictions *(conservative default retained — pending any user override)*:**
  - Enforced via **SQLite `CHECK` constraints** (`env_type != 'prod' OR (prod_read_only = 1 AND prod_expires_at IS NOT NULL AND allow_self_signed_tls = 0)` and `allow_self_signed_tls = 0 OR env_type IN ('local', 'dev')`) plus API/trigger check enforcing `prod_expires_at - prod_authorized_at <= 7 days`. Uses an injectable `Clock` seam for deterministic expiry tests.
  - Read-only mode blocks `POST`/`PUT`/`PATCH`/`DELETE` (except explicit `login_post_paths_json`, **capped at 1–2 login `POST`s/run with credential-pair keys only** — blocking GraphQL/password-reset paths), blocks **side-effecting `GET` patterns** (`/logout`, `/unsubscribe`, `/delete`, `/reset-password`, `/cancel`), and blocks client->server **WebSocket mutation frames** & `navigator.sendBeacon`.
  - Re-verifies `prod_expires_at > clock.now()` and non-revocation at **Step 7 before every single action**.
- **Unified `ActionSafetyGate` & Bound Approval Tokens:**
  - `click`, `Space`/`Enter` press, `select onchange`, auto-save `fill`, and `send_http_api_request_mutating` all pass through the **same `ActionSafetyGate`** inspecting intent + network URL + HTTP method.
  - `approval_requests.single_use_token_hash` binds `SHA-256([project_id, execution_run_id, test_case_id, action, canonical_url, method, payload_sha256, form_action])`. Consumption runs atomically: `UPDATE approval_requests SET status='consumed' WHERE id=:id AND single_use_token_hash=:h AND status='pending' AND expires_at > :now RETURNING *` (plus `'revoked'` status support).

### 7.4 Cross-Project Isolation & Artifact Path Safety
- Every tenant-owned table enforces `UNIQUE (project_id, id)` and **composite foreign keys** `(project_id, <fk_id>)`, with `project_id` required as the first parameter on every repository method.
- **Canonical Artifact Paths:** Validate `project_id` as strict UUIDv4, resolve via `os.path.realpath()` (checks symlinks and NTFS junctions on Python 3.13 Windows), check `os.path.relpath(target, root)` (lowercased on Windows for case-insensitivity), reject any `..`, absolute path, UNC path, or symlink/reparse point. Apply Zip Slip and zip-bomb size/ratio limits on any archive extraction.
- **Deletion Order:** Deleting a project cancels and drains active jobs first before removing `data/artifacts/<project_id>/` and `data/sessions/<project_id>/`.
- **Shared Browser Process Residual Risk:** Per-project `BrowserContext` isolates cookies/storage/permissions, **not** OS-level Chromium/Firefox/WebKit renderer exploits. v1 targets authorized apps only; OS container/microVM isolation is tracked in ADR-0001 Revisit Trigger #3.

### 7.5 Immutable Audit Trail
- `audit_events` stores `seq` (`AUTOINCREMENT`), `id`, `project_id` (**NO `ON DELETE CASCADE`** — nullable detached UUID / `ON DELETE SET NULL` so deleting a project never erases audit history!), `actor`, `event_type`, `target_ref`, `decision`, `metadata_redacted_json`, `created_at`, `prev_hash`, `event_hash` (`SHA-256` over **canonical JSON array** `[seq, prev_hash, created_at, project_id, actor, event_type, target_ref, decision, metadata_redacted_json]`).
- Hash-chain appends execute inside `BEGIN IMMEDIATE` transactions (serialized, fork-free).
- SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers raise `ABORT` on `audit_events`.
- **OS-Level Caveat & External Anchor:** SQLite triggers protect against application-level mutations, *not* a host admin editing `vtron.db` directly on disk. `GET /api/audit/anchor` exports the timestamped tip hash for periodic external anchoring (documented in `docs/runbook.md`).

### 7.6 Dashboard Access Control, Artifact Serving & Supply Chain
- **FastAPI Local Hardening (Single-Operator Local Mode — Approved):** Uvicorn binds strictly to `127.0.0.1` (Vite dev proxy aligned to `127.0.0.1`). ASGI middleware enforces strict `Host` allowlist (`127.0.0.1:<port>`, `localhost:<port>`), exact `Origin` check, and `X-Vtron-CSRF` header on all mutating routes. Token comparison uses `hmac.compare_digest` against auto-generated CSPRNG `VTRON_ADMIN_TOKEN`. Browser `EventSource` SSE authenticates via **`HttpOnly; SameSite=Strict; Path=/api` cookie** (never token in query string!). Security headers include `Content-Security-Policy: frame-ancestors 'none'`. Unauthenticated `GET /api/health` returns minimal `{ "status": "ok" }` only. `structlog` uses a JSON renderer + secret-redaction processor stripping cookies/tokens/auth headers.
- **Hardened Artifact Serving:** `GET /api/projects/{project_id}/artifacts/{artifact_id}` checks **magic bytes**: serve **only verified raster images (`png`, `jpeg`, `webp`)** as `inline`; force `Content-Disposition: attachment`, `Content-Type: application/octet-stream`, `X-Content-Type-Options: nosniff`, and `Content-Security-Policy: sandbox; default-src 'none'` on HTML, SVG, logs, PDF, XLSX, and `trace_zip`.
- **Supply Chain & Uploads:** Commit `backend/uv.lock` and `frontend/package-lock.json`; CI enforces `uv sync --frozen`, `pip-audit`, `ruff`, `mypy`, `pytest`, `npm ci`, `npm audit`, and `vitest`. Pin Python `>=3.12,<3.14`. Restrict `data/synthetic-uploads/` to SHA-256-pinned safe test fixtures (allowlisted extensions, max 2 MB). Phase 10 webhooks mandate HMAC-SHA256 verified with `hmac.compare_digest`, timestamp replay window (`<= 300s`), and SSRF-guarded HTTPS-only delivery.

### 7.7 Target Read-Only Database Testing Isolation (Opt-In Phase 6+)
- **SQL AST Allowlist (`sqlglot` — No Regex):** Parse every query via `sqlglot.parse(query, read=dialect)` verifying **exactly one statement** of type `exp.Select`. Reject modifying CTEs (`WITH x AS (DELETE ...)`), DDL, DML, `Command`, `Attach`, `Detach`, `Pragma`, `COPY`, `INTO OUTFILE`, `LOAD_FILE`, `pg_read_file`, `sleep`/`pg_sleep`, multi-statements, and comment tricks.
- **SQLite Targets (Spawned Subprocess):** Resolve path with `os.path.realpath()`, reject symlinks/NTFS junctions/UNC paths, hard-block V-TRON's install directory and `data/` directory (`DB_PATH_FORBIDDEN`). Open via properly percent-encoded POSIX URI `file:<posix_path>?mode=ro` (`uri=True`, never calling `enable_load_extension(True)`!), execute `PRAGMA query_only=ON; PRAGMA trusted_schema=OFF;`, attach `conn.set_authorizer(...)` denying `ATTACH`/`DETACH`/`PRAGMA`/writes (allowing only `SQLITE_SELECT`, `SQLITE_READ`, safe `SQLITE_FUNCTION`s), and execute inside a **terminable child `multiprocessing.Process` (Windows `spawn` with scrubbed `env`)** hard-killed via `.terminate()`/`.kill()` at `5s`.
- **PostgreSQL / MySQL Targets (`psycopg`/`asyncpg`, `pymysql`):** Route through `SSRFGuard`, require a `SELECT`-only DB user, wrap in `BEGIN READ ONLY`, enforce server-side `statement_timeout` / `MAX_EXECUTION_TIME` (`5s`), set `local_infile=False`, disable multi-statements, inject server-side `LIMIT 50`, cap serialized result at `16 KB`, and apply **both** AST-derived source-column PII masking and value-regex masking before returning to the LLM or saving evidence.

---

## 8. Tool Inventory Table (v1 Contracts)

Every tool conforms to `tool-contract-design`: single cohesive verb-noun responsibility, strict Pydantic v2 input schema (`extra="forbid"`), bounded output shape with `truncated` / `next_cursor`, secret redaction, explicit timeout, and structured recoverable error (`{ error_code, message, retryable, suggested_next_action }`).

| Tool Name | Side-Effect Class | Approval Gate | Timeout | Key Safety / Bound Controls | Used By Agent(s) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `probe_url_connectivity` | `read-only` | Auto (SSRF/IP-pinning guard) | `15s` | Canonical 128-bit IP/DNS guard, `follow_redirects=False` manual hop check (max 5), blocks `https->http` downgrade, detects auth wall/TLS error | 1 |
| `inspect_http_headers_tls` | `read-only` | Auto (SSRF/IP-pinning guard) | `10s` | Returns status, TLS cert summary (fenced SANs), tech/security headers (masks `Set-Cookie`, nonce-fenced) | 1 |
| `browser_navigate` | `read-only` | Auto (Egress proxy + Prod guard) | `30s` | Exact registered origins only, auth egress proxy + `route()`/`route_web_socket()`, manual redirects, blocks `https->http` downgrade & side-effect `GET` on `prod` | 2, 5 |
| `browser_snapshot_dom_a11y` | `read-only` | Auto | `10s` | Hidden CSS/comments stripped, pruned a11y + refs (incl. `<title>`/`aria-description`/`placeholder`/SVG); **12 KB cap** + cursor; nonce-fenced `<untrusted_app_data_<hex16>>` | 2, 5 |
| `browser_capture_screenshot` | `read-only` | Auto | `10s` | Viewport or targeted clip, `mask=[locator]` on secret inputs, resized `<=1280px`, saved to `data/artifacts/<project_id>/`, returns artifact ID (not giant base64 in logs) | 2, 5 |
| `browser_list_network_events` | `read-only` | Auto | `5s` | Paginated (max 50/call), strips `Authorization`/`Cookie`/body secrets, truncates bodies to 2 KB, nonce-fenced | 2, 5 |
| `browser_list_console_events` | `read-only` | Auto | `5s` | Paginated (max 50/call), secret-redacted, nonce-fenced `<untrusted_app_data_<hex16>>` | 2, 5 |
| `browser_inspect_storage_meta` | `read-only` | Auto | `5s` | Returns **key names + byte sizes only** (never raw cookie/localStorage values!) | 2 |
| `browser_evaluate_readonly_check` | `read-only` | Auto | `5s` | **No arbitrary LLM JS strings** — accepts enumerated safe DOM metric checks only (`broken_images`, `overflow_x`, `missing_labels`, `contrast_flags`, `duplicate_ids`) | 2, 5 |
| `browser_scroll_viewport` | `read-only` | Auto | `5s` | Bounded delta scroll; returns visible element shift | 2, 5 |
| `browser_click_element` | `reversible-write` | Auto if safe nav/UI; **Unified `ActionSafetyGate`** if destructive/submit/prod-mutating | `15s` | Semantic locator ref, unified `ActionSafetyGate` checking intent + `<form action>` + network URL/method; hard-blocks payment/email/SMS/webhook/delete & `prod` side-effect `GET` | 2 (safe nav only), 5 |
| `browser_fill_input` | `reversible-write` | Auto (non-prod; auto-save triggers `ActionSafetyGate`) | `10s` | Max 1 KB text; rejects password/card inputs (use `browser_fill_credential`); auto-save/onchange checked via `ActionSafetyGate` | 5 |
| `browser_fill_credential` | `reversible-write` | Auto (strict registered login origin + POST/HTTPS form check) | `10s` | Accepts **opaque `credential_ref` only**; fails closed if `login_url` null; checks `<form action>` origin, `POST`, `https:` (except `local`), `type="password"`; applies `mask=[locator]` on screenshots | 2, 5 |
| `browser_select_option` | `reversible-write` | Auto (non-prod; `onchange` checked via `ActionSafetyGate`) | `10s` | Bounded option ref/value validation; `onchange` requests pass `ActionSafetyGate` | 5 |
| `browser_toggle_checkbox_radio` | `reversible-write` | Auto (non-prod; blocks billing/terms/delete consent boxes) | `10s` | Semantic label check against destructive consent | 5 |
| `browser_press_key` | `reversible-write` | Auto (`Space`/`Enter` on mutating/submit element triggers `ActionSafetyGate`!) | `5s` | Allowlisted keys (`Tab`, `Escape`, `Enter`, `Space`, arrows, `Backspace`) | 5 |
| `browser_upload_test_file` | `reversible-write` | Auto (non-prod only) | `15s` | **SHA-256-pinned `data/synthetic-uploads/` fixtures only** (never arbitrary Windows paths!), max 2 MB, allowlisted extensions | 5 |
| `browser_submit_destructive_action` | `irreversible/external` | **Mandatory Human Approval** (payload-bound single-use token; **hard-denied on `prod`**) | `30s` | Blocked for real payments/email/SMS/webhooks/tenant-wipe globally; atomic `UPDATE ... RETURNING *` consume | 5 |
| `send_http_api_request_safe` | `read-only` | Auto (`httpx` `PinnedIPTransport` + SNI) | `20s` | `GET`/`HEAD`/`OPTIONS` only, `follow_redirects=False`, forbids `https->http` downgrade, strips secrets on cross-origin, streaming `aiter_bytes()` abort `> 16 KB` | 5 |
| `send_http_api_request_mutating` | `reversible-write` (non-prod QA) / `irreversible/external` (`DELETE` or `prod`) | **Same `ActionSafetyGate`** (`DELETE`, third-party host, or `prod` = **hard-block or approval**) | `20s` | `POST`/`PUT`/`PATCH`/`DELETE`; registered API allowlist, injects creds via opaque ref, `follow_redirects=False`, streaming abort `> 16 KB` | 5 |
| `assert_dom_or_a11y` | `read-only` | Auto | `10s` | Deterministic programmatic assertion (`visible`, `hidden`, `text_contains`, `value_equals`, `count`, `attr_equals`, `aria_role`); emits persisted assertion record | 5 |
| `assert_url_or_response` | `read-only` | Auto | `10s` | Matches URL pattern, HTTP status range, JSONPath value/schema (no arbitrary code eval) | 5 |
| `assert_visual_layout` | `read-only` | Auto | `15s` | Deterministic checks (broken images, horizontal overflow, overlap) + optional screenshot diff vs baseline (`Pillow`) | 5 |
| `save_evidence_artifact` | `reversible-write` | Auto | `10s` | Scoped to `data/artifacts/<project_id>/`, SHA-256 checksum, max 10 MB/artifact | 5, 6 |
| `db_introspect_schema` | `read-only` | Auto (opt-in DB configured only) | `10s` | Read-only catalog query (tables/columns/PK/FK names only; no row data); max 200 tables | 3 (Phase 6+) |
| `db_query_readonly` | `read-only` | Auto (opt-in DB configured only) | `5s` | **`sqlglot` AST allowlist** (single pure `SELECT`); SQLite: `realpath`, no junctions/V-TRON dirs, `file:...?mode=ro`, `set_authorizer()`, **terminable `multiprocessing` subprocess**; PG/MySQL: `SSRFGuard`, `BEGIN READ ONLY`, `LIMIT 50`, `16 KB` cap, AST-column + regex PII masking | 5 |
| `read_knowledge_map` | `read-only` | Auto | `5s` | Project-scoped slice query (max 25 nodes/call + cursor); **`trust_level: "untrusted_derived"` re-fenced w/ fresh random nonce** | 2, 3, 4, 6, 7, 8 |
| `upsert_knowledge_map_diff` | `reversible-write` | Auto | `10s` | Creates new versioned snapshot + computes structural diff (`diff_findings`) without overwriting historical snapshots | 2 |
| `read_project_history` | `read-only` | Auto | `5s` | Paginated past runs, flaky stats, bug statuses, traceability slices (project-scoped); **`trust_level: "untrusted_derived"` re-fenced w/ fresh random nonce** | 3, 4, 7, 8 |
| `save_analysis_summary` | `reversible-write` | Auto | `5s` | Pydantic-validated Project Analysis output | 1 |
| `save_test_plan` | `reversible-write` | Auto | `5s` | Pydantic-validated 12-capability strategy matrix | 3 |
| `save_test_cases_batch` | `reversible-write` | Auto | `10s` | Max 20 cases/batch; canonical `dedup_hash` dedup; forces status `pending_review` (cannot self-approve!) | 4, 7 |
| `record_bug_report` | `reversible-write` | Auto | `10s` | Enforces all 17 fields + **requires `>=1` evidence artifact ID**; agent-filed `confirmed` requires consistent replay (`N=2` default) with `repro_run_id` (`reproduced_intermittent` stays `suspected`) | 6 |
| `update_bug_repro_status` | `reversible-write` | Auto | `5s` | Records repro result; promotes `suspected -> confirmed` only with linked consistent failed `repro_run_id` (human override logged separately in `audit_events`) | 6 |
| `create_regression_suite` | `reversible-write` | Auto | `5s` | Links impacted existing/delta cases + `fixed_pending_retest` bugs | 7 |
| `generate_report_bundle` | `reversible-write` | Auto | `15s` | Assembles 17-section JSON report from persisted DB records; computes score/verdict deterministically in Python (open `Critical` `confirmed` bug -> `blocked`) | 8 |
| `export_report_pdf` | `reversible-write` | Auto | `30s` | Synthetic `context.route(re.compile(".*"))` HTML w/ HTTP `CSP: default-src 'none'; sandbox; ...`, `offline=True`, `java_script_enabled=False`, page/byte caps, `<a href>` stripped/allowlisted | 8 |
| `export_report_xlsx` | `reversible-write` | Auto | `20s` | `openpyxl` plain-string cells (`data_type='s'`), trimmed Unicode/control + `|` neutralization, 32,760 char cap, XML control strip, Windows reserved-name safe | 8 |
| `request_credentials_input` | `read-only` | Escalates to User | Async pause | Pauses Orchestrator in `AWAITING_CREDENTIALS`; UI prompts user for encrypted vault entry | 1, 2 |
| `request_human_approval` | `read-only` | Escalates to User | Async pause | Pauses Orchestrator in `PAUSED_APPROVAL`; emits `approval_requests` row with bound token hash & exact action diff | 5 |
| `trigger_external_webhook` *(Phase 10 seam)* | `irreversible/external` | **Mandatory Approval / Disabled by default** | `10s` | HMAC-SHA256 (`hmac.compare_digest` inbound, signed outbound), timestamp replay window (`<=300s`), SSRF-guarded HTTPS-only host | System (Phase 10) |

> **Hard Invariant Notice:** (1) Test cases inserted by Agent 4 (`save_test_cases_batch`) **cannot** self-approve (`test_approvals.reviewer` rejects `agent:*`/`system`, and Step 1 verifies `test_case_version == version`). (2) Step 10 rejects `PASS` (`ASSERTION_REQUIRED_FOR_PASS`) unless `assertion_count >= 1 and passed_assertion_count == assertion_count`. (3) Agent 6 (`record_bug_report`) **cannot** file a `confirmed` bug without `>=1` evidence artifact AND consistent reproduction (`N=2` replays by default) linked via `repro_run_id` (`reproduced_intermittent` stays `suspected`; human-confirm override emits an explicit `audit_events` record). See canonical `error_code` catalog in [`docs/functional-modules.md`](./functional-modules.md#31-canonical-error_code-catalog).

---

## 9. AI Failure Classification Taxonomy (6-Class)

| Classification | Definition | Auto-Action | Creates Bug? |
| :--- | :--- | :--- | :--- |
| `actual_defect` | Explicit assertion failed on a reachable, authenticated, responsive app with supporting evidence and non-infra cause | Queue bounded repro run (`N=2` if safe); create Bug Report (`confirmed` if consistently reproduced, `suspected` if single-run/intermittent) | **Yes** |
| `expected_behavior` | Observed behavior matches documented requirements/negative-test expectation (e.g., `400` validation error on invalid email) | Flag test case expectation for human review (do not spam bug tracker) | No |
| `environment_failure` | Target server down, DNS failure, TLS expired/misconfigured, missing seed data, or local browser crash | Mark `BLOCKED` (if precondition) or env alert; suggest retry after fix | No (Env Warning) |
| `network_failure` | Connection reset, timeout, aborted request, proxy/CORS infrastructure failure, or offline hiccup | Retry safely once (if idempotent); if persistent, mark `BLOCKED` / `inconclusive` | No |
| `auth_failure` | Redirect to login, HTTP `401`/`403` unexpected, expired session token, missing credential, CAPTCHA, or MFA prompt | Pause into `AWAITING_CREDENTIALS` or mark `BLOCKED` with human escalation | No (unless verified RBAC defect) |
| `inconclusive` | Conflicting signals, flaky intermittent timing, unreadable/dynamic canvas, truncated evidence, or assertion failure | Mark `BLOCKED` or keep Bug Status = `suspected` with `reproducibility_status = not_reproduced` | Optional (`suspected` only) |

---

## 10. Failure Modes & Recovery Paths

| Failure Mode | Detection | Recovery Path |
| :--- | :--- | :--- |
| **Target app unreachable / DNS fail / TLS cert error** | `probe_url_connectivity` fails with typed error | Halt in `FAILED_CONN` with actionable message (self-signed TLS override opt-in strictly for `local`/`dev` only — never `prod`). |
| **Server crash / laptop sleep mid-execution** | On boot, `jobs` table finds rows in `running` state with stale heartbeat | Mark interrupted job `interrupted`, retain completed `test_execution_steps` & `evidence_artifacts`, offer **Resume from Checkpoint** in UI. |
| **Playwright browser crash / OOM / hung tab** | Browser `disconnected` event or action timeout | Kill **entire browser process tree** (Windows `taskkill /T /F` / Job Object), release pool semaphore, relaunch browser up to 1 retry, classify as `environment_failure` if retry also fails. |
| **Streaming huge HTTP body / downloads / dialogs** | Byte counter post-decompression exceeds cap, download event, or JS `alert`/`confirm`/`beforeunload` | Abort `aiter_bytes()` / proxy socket mid-stream (`RESPONSE_TOO_LARGE`); `accept_downloads=False` blocks files; auto-dismiss `page.on("dialog")`. |
| **LLM malformed JSON / schema violation** | Pydantic `ValidationError` on model output | 1 automatic repair retry (counted against `TokenBudgetMeter`!) supplying only error paths; on 2nd failure, abort stage safely, log redacted response in `trace_spans`, mark `inconclusive`. |
| **LLM rate limit (`429`) / transient `5xx`** | HTTP status from `google-genai` | Exponential backoff with jitter (max 3 attempts, capped at 30s; retries count toward run budget); if exhausted, checkpoint run and pause cleanly. |
| **Flaky selector / SPA hydration race** | Element detached / timeout on `click`/`fill` | Re-run Step 5 (`browser_snapshot_dom_a11y`), resolve updated semantic locator, retry once; flag `flaky_hint` in `test_execution_steps`. |
| **Prompt injection inside target DOM/API/image** | Hidden CSS stripped + heuristic flags + runtime policy gate | Nonce-fenced envelope isolates text; hidden nodes removed prior to LLM; ToolRouter rejects out-of-scope URLs/tools/approvals; logs `PROMPT_INJECTION_DETECTED` + UI badge. |
| **Runaway crawl / infinite calendar / pagination / volatile clocks** | URL normalization (dates, numeric IDs, UUIDs, pagination params, hash fragments, session IDs), volatile DOM clock stripping, DOM signature hashing, page/HTTP-request/depth/budget caps | Cluster duplicate template URLs (e.g., `/users/:id`, `/cal/:date`, sample max 3 instances per pattern), stop cleanly at `BUDGET_EXHAUSTED` with partial report. |
| **Large artifact disk growth** | Pre-capture check against `VTRON_MAX_PROJECT_DISK_BYTES` (`2 GB` default) | Deduplicate identical screenshots by SHA-256; hard-stop new non-critical writes with `DISK_QUOTA_EXCEEDED`; configurable retention pruning (keep confirmed bug evidence permanently). |
| **Secret accidentally echoed in API response/UI** | `DataSanitizer` active-secret scrubber (raw/b64/url/JSON/HTML) | Redact before DB write, SSE emit, LLM input, or artifact export; write `security_redaction_triggered` audit event (count only, never value). |

---

## 11. Decision Status & Remaining Open Questions

### Locked Decisions (2026-12-29)
- **Stack & Runtime:** **Option B** — Python 3.13 (`>=3.12,<3.14` via `uv`) + FastAPI + Pydantic v2 + SQLAlchemy 2.x/Alembic + SQLite (`-> Postgres` seam) + `playwright.async_api` + `google-genai` + React 19 / Vite / TypeScript / Tailwind CSS (`openapi-typescript`).
- **Q2 — Dashboard Auth Mode:** **Single-operator local mode** (`127.0.0.1` + auto-generated CSPRNG `VTRON_ADMIN_TOKEN` + `Host`/`Origin`/`X-Vtron-CSRF` + `HttpOnly; SameSite=Strict; Path=/api` cookie for SSE).
- **Q3 — Production Testing Policy Default:** **Strictly read-only + typed 7-day expiring authorization + `1 req/s` cap** *(conservative default retained since user left Q3 blank; SQLite `CHECK` enforced; pending any override).*

### Remaining Open Questions (Non-Blocking for Phase 1 Scaffold — Defaults Applied Until Changed)
1. **Q1 — Default Gemini Model IDs & LLM Budgets:** Which model IDs should populate `VTRON_MODEL_REASONING`, `VTRON_MODEL_FAST`, and `VTRON_MODEL_VISION` in `pricing.py` (default cost caps: **`$2.00`/run, `$20.00`/day**; fail closed on unknown model pricing)?
2. **Q4 — Target Test DB Engine Priority (Phase 6+):** First connector to ship (`PostgreSQL`, `MySQL`, `SQLite`, or `SQL Server`)?
3. **Q5 — Self-Signed TLS Toggle:** Confirm per-environment opt-in restricted strictly to `local`/`dev` (never `prod`, enforced by SQLite `CHECK`)?
4. **Q6 — Cross-Browser Default Matrix (Phase 6):** Chromium-only default with Firefox/WebKit opt-in per plan/suite, or install all 3 during Phase 6 setup?
5. **Q7 — Artifact Retention Policy:** Default keeps confirmed bug evidence & reports indefinitely; prunes passed intermediate screenshots after 30 days / `>2 GB` per project.
6. **Q8 — Phase 10 VCS/CI Target:** Priority webhook target (GitHub Actions, GitLab CI, Azure DevOps, or Jira/Linear)?

*(Note on `[F-20]`: The security reviewer's Info-level alignment item maps directly to confirming Q2 [LOCKED], Q3 [conservative default retained], and Q5 [default off, opt-in `local`/`dev` only].)*

---

## 12. Pre-Phase-1 Gate

1. **`security-safety-reviewer` (read-only re-check on Option B):** Verify Python-specific translations — `httpx` `PinnedIPTransport` (SNI + `Host` + HTTP/1.1), Windows `sqlite3` `file:...?mode=ro` + `set_authorizer()` inside spawned `multiprocessing.Process` (scrubbed `env`), `asyncio` egress proxy + `ipaddress` bitmask unwrapping, `playwright.async_api` driver/browser `env` scrubbing, `openpyxl` `data_type='s'` + formula neutralization, and `structlog` redaction.
2. **After security re-check clears:** Start Phase 1 implementation across `backend/`, `frontend/`, `evals/`, and `docs/runbook.md`.
