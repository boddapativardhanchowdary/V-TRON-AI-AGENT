# Agent V-TRON: Functional Modules, Schema, Contracts & 10-Phase Plan

- **Status:** Option B Accepted — Hardened Spec (pending final `security-safety-reviewer` re-check before Phase 1 coding)
- **Related Docs:** [`docs/adr/0001-stack-and-runtime.md`](./adr/0001-stack-and-runtime.md), [`docs/architecture.md`](./architecture.md)

---

## 1. Repository & Directory Layout

Python 3.13 (`uv`) backend + React 19 / Vite / TypeScript frontend with OpenAPI codegen (`openapi-typescript`) — zero Docker, zero WeasyPrint/GTK:

```text
d:\Agent V-TRON\
├── docs/
│   ├── adr/
│   │   └── 0001-stack-and-runtime.md        # Stack, runtime, orchestration ADR (Option B)
│   ├── architecture.md                      # System design, loop, safety, tool inventory
│   ├── functional-modules.md                # This spec (layout, schema, contracts, API, 10 phases)
│   └── runbook.md                           # Created in Phase 1 (tracing, key setup, kill switch, rollback)
├── backend/                                 # Python 3.13 (uv) — FastAPI, Orchestrator, Playwright, SQLAlchemy
│   ├── .python-version                      # 3.13 (requires-python = ">=3.12,<3.14")
│   ├── pyproject.toml                       # Dependencies, ruff, mypy, pytest configs
│   ├── uv.lock                              # Committed lockfile (CI enforces uv sync --frozen + pip-audit)
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/                        # Portable migrations + immutable audit_events SQLite triggers
│   ├── prompts/
│   │   └── v1/
│   │       ├── _shared-safety-preamble.md
│   │       ├── project-analysis.md
│   │       ├── app-exploration.md
│   │       ├── test-planning.md
│   │       ├── test-case-generation.md
│   │       ├── test-execution.md
│   │       ├── bug-detection.md
│   │       ├── regression-testing.md
│   │       └── reporting.md
│   ├── src/
│   │   └── vtron/
│   │       ├── main.py                      # FastAPI bootstrap, lifespan migrations, crash recovery, Uvicorn
│   │       ├── config/
│   │       │   ├── env.py                   # Pydantic Settings, hard defaults, budget ceilings
│   │       │   └── pricing.py               # Explicit model ID -> USD/token table (fail closed if unknown)
│   │       ├── lib/
│   │       │   └── clock.py                 # Injectable Clock Protocol (real UTC now vs test fake clock)
│   │       ├── schemas/                     # Pydantic v2 single source of truth (-> FastAPI OpenAPI!)
│   │       │   ├── enums.py                 # Environment, TestingCapability(12), FailureClass(6), Statuses
│   │       │   ├── errors.py                # RecoverableToolError, ApiError & 26 canonical error_codes
│   │       │   ├── project.py               # Registration, Environment, ProdAuth, Credential meta
│   │       │   ├── knowledge_map.py         # PageNode, InteractiveElement, Module, Workflow, DiffFinding
│   │       │   ├── testing.py               # TestPlan, TestCase (12 fields), TestApproval
│   │       │   ├── execution.py             # ExecutionRun, TestExecutionStep, EvidenceArtifact
│   │       │   ├── bugs.py                  # BugReport (17 fields), BugStatusTransition
│   │       │   ├── reports.py               # 17-section ReportBundle schema, ExportRequest
│   │       │   ├── agents.py                # Orchestrator + 8 Agent I/O contracts
│   │       │   └── events.py                # SSE LiveExecutionEvent discriminated union
│   │       ├── db/
│   │       │   ├── engine.py                # SQLAlchemy 2.x + sqlite3 PRAGMAs (WAL, FK, trusted_schema=OFF, secure_delete=ON)
│   │       │   ├── models.py                # Portable SQLAlchemy models + composite FKs + CHECK constraints
│   │       │   ├── sql_ast_guard.py         # sqlglot single-SELECT AST allowlist (no regex!)
│   │       │   ├── sqlite_ro_worker.py      # Terminable multiprocessing.Process (spawn, scrubbed env, 5s kill)
│   │       │   └── repositories/            # Project-scoped repository protocols & implementations
│   │       ├── security/
│   │       │   ├── vault.py                 # cryptography AESGCM single-blob + HKDF(salt,info) + AAD
│   │       │   ├── ssrf_guard.py            # ipaddress 128-bit canonical check, URL parse, LAN allowlist
│   │       │   ├── prod_policy.py           # Prod auth CHECK/expiry, GET side-effect & login-POST cap, WS block
│   │       │   ├── action_safety_gate.py    # Unified pre-action destructive/payment/email/webhook gate
│   │       │   ├── data_sanitizer.py        # Multi-encoding secret scrub, hidden-DOM strip, nonce fencer
│   │       │   └── audit_logger.py          # BEGIN IMMEDIATE canonical JSON SHA-256 hash-chain writer/verifier
│   │       ├── llm/
│   │       │   ├── provider.py              # LlmProvider Protocol + atomic BEGIN IMMEDIATE TokenBudgetMeter
│   │       │   ├── gemini_provider.py       # Official google-genai SDK wrapper (structured output + tools + vision)
│   │       │   └── mock_replay_provider.py  # Deterministic SHA-256 request_key cassette replay (fail-on-miss)
│   │       ├── browser/
│   │       │   ├── egress_proxy.py          # asyncio local auth HTTP/CONNECT forward proxy (IP-pinned sockets)
│   │       │   ├── engine_pool.py           # Bounded Cr/FF/WK pool + Windows taskkill/Job-Object tree kill
│   │       │   ├── context_factory.py       # Isolated BrowserContext, env scrub, SW/downloads/dialog guards
│   │       │   ├── route_interceptor.py     # Defense-in-depth route/route_web_socket + popup hook + redirects
│   │       │   ├── dom_a11y_extractor.py    # Hidden-CSS strip, fenced DOM/a11y/SVG/meta snapshot + refs
│   │       │   └── evidence_capturer.py     # Screenshots (mask + SHA-256 dedup), console logs, artifact writer
│   │       ├── http_client/
│   │       │   └── pinned_client.py         # httpx AsyncClient + PinnedIPTransport (SNI/Host) + streaming cap
│   │       ├── tools/
│   │       │   ├── router.py                # Pydantic validation, agent allowlist, budget, timeout, audit, redaction
│   │       │   ├── connectivity_tools.py
│   │       │   ├── browser_tools.py
│   │       │   ├── assertion_tools.py
│   │       │   ├── api_tools.py
│   │       │   ├── db_tools.py              # Opt-in read-only DB introspection & SELECT runner
│   │       │   ├── state_tools.py           # Knowledge map, plan, cases, bugs, suites, history
│   │       │   └── report_tools.py
│   │       ├── agents/
│   │       │   ├── orchestrator.py          # Explicit state machine + checkpoints + kill switch
│   │       │   ├── prompt_loader.py         # Loads & hashes versioned prompt files from prompts/v1/
│   │       │   ├── project_analysis.py
│   │       │   ├── app_exploration.py
│   │       │   ├── test_planning.py
│   │       │   ├── test_case_generation.py
│   │       │   ├── test_execution.py        # Implements bounded 11-step loop
│   │       │   ├── bug_detection.py
│   │       │   ├── regression_testing.py
│   │       │   └── reporting.py
│   │       ├── jobs/
│   │       │   └── job_runner.py            # Persistent SQLite queue (pause/resume/cancel/heartbeat recovery)
│   │       ├── reports/
│   │       │   ├── report_builder.py        # Builds 17-section ReportBundle from SQL (metrics_source_verified)
│   │       │   ├── html_template.py         # Escaped HTML + XML-escaped SVG charts (shared preview & PDF)
│   │       │   ├── pdf_exporter.py          # Synthetic route() HTTP CSP Chromium page.pdf()
│   │       │   └── xlsx_exporter.py         # openpyxl plain-string workbook w/ formula neutralization
│   │       ├── events/
│   │       │   └── sse_hub.py               # Asyncio queues + bounded ring buffer + Last-Event-ID replay
│   │       ├── tracing/
│   │       │   └── tracer.py                # structlog JSON redacted logger + trace_spans persistence
│   │       ├── integrations/
│   │       │   ├── db_connectors/           # Pluggable read-only Postgres/MySQL/SQLite connectors
│   │       │   └── vcs_webhook.py           # Phase 10 seam (Protocol + disabled HMAC/SSRF stub)
│   │       ├── storage/
│   │       │   └── artifact_store.py        # os.path.realpath traversal-safe ArtifactStore (local FS impl)
│   │       └── api/
│   │           ├── middleware.py            # Host/Origin/X-Vtron-CSRF, hmac.compare_digest, Cookie auth, CSP
│   │           └── routes/                  # health, projects, exploration, plans, cases, executions, bugs, regressions, reports, approvals, audit, stream, system
│   └── tests/                               # pytest unit, contract, security & integration tests
├── frontend/                                # React 19 + Vite + TypeScript + Tailwind + TanStack Query
│   ├── package.json
│   ├── package-lock.json                    # Committed lockfile (CI enforces npm ci + npm audit)
│   ├── vite.config.ts                       # Dev proxy aligned strictly to http://127.0.0.1:<VTRON_PORT>
│   └── src/
│       ├── api/
│       │   ├── generated.ts                 # Generated by openapi-typescript from FastAPI /openapi.json
│       │   └── client.ts                    # Typed fetch + EventSource SSE hook (HttpOnly cookie + replay)
│       ├── components/                      # AppShell, ProdBanner, StatusBadge, ApprovalModal, EvidenceViewer
│       ├── pages/
│       │   ├── MainDashboardPage.tsx
│       │   ├── ProjectCreatePage.tsx
│       │   ├── ProjectDetailPage.tsx
│       │   ├── LiveExecutionPage.tsx
│       │   ├── TestCaseReviewPage.tsx
│       │   ├── BugTrackerPage.tsx
│       │   ├── RegressionDiffPage.tsx
│       │   ├── ReportsPage.tsx
│       │   ├── CompareProjectsPage.tsx
│       │   └── SettingsAuditPage.tsx
│       └── main.tsx
├── evals/                                   # Repeatable offline & gated-live eval harness
│   ├── fixtures/                            # Local mock target web apps (clean app, buggy app, injection app)
│   ├── datasets/                            # Golden JSONL scenarios (tool selection, safety, taxonomy, dedup)
│   ├── cassettes/                           # Recorded MockReplayProvider JSON cassettes
│   ├── graders/                             # Deterministic + optional rubric graders
│   ├── baselines/                           # Committed baseline metric JSONs
│   └── run_evals.py
├── data/                                    # GITIGNORED runtime state (Windows NTFS current-user ACL)
│   ├── vtron.db
│   ├── backups/                             # Online snapshots created via SQLite VACUUM INTO
│   ├── artifacts/<project_id>/              # Per-project screenshots, logs, PDFs, XLSXs (hard disk quota)
│   ├── sessions/<project_id>/               # Encrypted Playwright storage_state ONLY (outside artifacts!)
│   ├── synthetic-uploads/                   # SHA-256-pinned safe fixture files for uploads
│   └── traces/                              # Optional rotated redacted JSONL traces
├── .env.example                             # Committed placeholders only
└── .gitignore                               # Repo not yet git-initialized; ready when requested
```

---

## 2. Relational Database Schema (Strict `project_id` Isolation)

### Portability Conventions (SQLite `sqlite3` / SQLAlchemy 2.x -> Future PostgreSQL `psycopg`)
- Primary keys: `id TEXT PRIMARY KEY` (UUIDv4 generated in app code).
- Timestamps: `TEXT` ISO-8601 UTC strings (`2026-12-29T05:59:43.000Z`).
- Booleans: `INTEGER NOT NULL` (`0` | `1`).
- Structured payloads: `TEXT` JSON strings validated via Pydantic v2 before insert and after read (maps cleanly to `jsonb` in Postgres later).
- Tenant guard: **Every project-scoped table carries `project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE`**, **`UNIQUE (project_id, id)`**, and **composite foreign keys `(project_id, <fk_id>)`** referencing parent tenant rows (preventing cross-project ID splicing even in SQL!). `audit_events` is the sole exception — **NO `ON DELETE CASCADE`** so deleting a project preserves immutable audit history. All repository methods require `project_id` as their first parameter.
- Connection hardening: Never call `enable_load_extension(True)` on `sqlite3` connections; execute `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA trusted_schema=OFF; PRAGMA secure_delete=ON; PRAGMA busy_timeout=5000;` on every connect event. Online backups use `VACUUM INTO 'data/backups/...'`.

### Core Tables (21 Required + 9 Essential Supporting = 30 Tables)

#### A. Project, Environment & Vault Isolation

1. **`projects`**
   - `id` (PK), `slug` (UNIQUE), `name`, `description` (nullable), `status` (`active`|`archived`), `additional_requirements` (nullable), `default_browser` (`chromium`|`firefox`|`webkit`), `retention_days` (INT, default 30), `max_run_cost_usd` (REAL, default 2.0), `created_at`, `updated_at`.
2. **`environments`**
   - `id` (PK), `project_id` (FK), `name` (e.g. `local-dev`, `staging`), `env_type` (`local`|`dev`|`qa`|`staging`|`prod`), `base_url`, `allowed_origins_json` (exact `(scheme, host, port)` tuple array), `login_url` (nullable; required fail-closed for credential fills), `login_post_paths_json` (explicit allowlisted login `POST` paths on `prod`, capped 1–2/run), `allow_self_signed_tls` (INT 0/1), `rate_limit_rps` (REAL), `max_crawl_pages` (INT), `max_steps_per_test` (INT), `is_default` (INT 0/1), `connection_status` (`unknown`|`connected`|`auth_required`|`failed`), `last_checked_at`, `last_error_summary` (nullable), `prod_authorized_by` (nullable), `prod_authorization_statement` (nullable), `prod_authorized_at` (nullable), `prod_expires_at` (nullable), `prod_read_only` (INT default 1), `prod_revoked_at` (nullable), `created_at`, `updated_at`.
   - **CHECK constraints:**
     - `CHECK (env_type != 'prod' OR (prod_read_only = 1 AND prod_expires_at IS NOT NULL AND allow_self_signed_tls = 0))`
     - `CHECK (allow_self_signed_tls = 0 OR env_type IN ('local', 'dev'))`
   - API + trigger check enforces `prod_expires_at - prod_authorized_at <= 7 days`. Index: `(project_id, env_type)`, UNIQUE `(project_id, name)`, UNIQUE `(project_id, id)`.
3. **`credential_vault_entries`**
   - `id` (PK), `project_id` (FK), **`environment_id` (FK, NOT NULL — composite FK `(project_id, environment_id)`)**, `handle_label` (opaque handle e.g. `admin_user`), `account_role` (e.g. `standard`, `admin`, `readonly`), **`secret_blob_ciphertext`** (single AES-256-GCM encrypted JSON blob `{ username, password, extra_fields }` — never split ciphertexts under one IV/tag!), `iv_hex` (unique 96-bit random IV per write), `auth_tag_hex` (128-bit GCM tag), `kdf_salt_hex` (per-deployment random HKDF salt), `aad_version` (INT default 1 — binds `project_id|environment_id|entry_id|handle_label|key_version`), `key_version` (INT), `is_dedicated_test_account` (INT 0/1), `login_selectors_json` (nullable hint), `last_used_at`, `created_at`, `updated_at`.
   - **Never stores plaintext secrets.** UNIQUE `(project_id, handle_label)`, UNIQUE `(project_id, id)`.
4. **`db_connections`** *(opt-in Database Testing capability)*
   - `id` (PK), `project_id` (FK), `environment_id` (FK, composite), `engine` (`postgres`|`mysql`|`sqlite`), `label`, **`connection_blob_ciphertext`** (single AES-256-GCM encrypted JSON blob), `iv_hex`, `auth_tag_hex`, `kdf_salt_hex`, `aad_version` (INT), `key_version` (INT), `read_only_verified` (INT 0/1), `allowed_schemas_json`, `pii_mask_columns_json`, `is_enabled` (INT 0/1), `created_at`.

#### B. Exploration & Application Knowledge Map

5. **`knowledge_maps`**
   - `id` (PK), `project_id` (FK), `environment_id` (FK, composite), `version` (INT, monotonic per project+env), `parent_map_id` (nullable FK self), `crawl_session_id` (nullable FK), `app_summary_json` (inferred domain, tech stack, auth model, non-uniform workflow notes), `stats_json` (page_count, module_count, workflow_count, form_count, api_count), `is_latest` (INT 0/1), `created_at`.
   - Index: `(project_id, environment_id, is_latest)`, UNIQUE `(project_id, id)`.
6. **`crawl_sessions`**
   - `id` (PK), `project_id` (FK), `environment_id` (FK, composite), `knowledge_map_id` (nullable FK), `job_id` (nullable FK), `status` (`pending`|`running`|`paused_auth`|`completed`|`budget_exhausted`|`failed`|`cancelled`), `entry_url`, `pages_visited` (INT), `max_pages` (INT), `max_depth` (INT), `auth_mode` (`anonymous`|`credential_ref`|`manual_paused`), `analysis_summary_json` (Agent 1 output), `started_at`, `completed_at`, `error_summary`.
   - Index: `(project_id, started_at DESC)`, UNIQUE `(project_id, id)`.
7. **`page_nodes`**
   - `id` (PK), `project_id` (FK), `knowledge_map_id` (FK, composite), `url_raw`, `url_template` (normalized e.g. `/orders/:id`, `/cal/:date`), `http_status` (INT), `title`, `page_type` (`home`|`login`|`register`|`list`|`detail`|`form`|`dashboard`|`settings`|`error`|`other`), `requires_auth` (INT 0/1), `dom_signature_hash`, `content_fingerprint`, `a11y_summary_json` (capped, hidden-CSS stripped, sanitized), `trust_level` (`untrusted_derived`), `injection_suspect` (INT 0/1), `screenshot_artifact_id` (nullable FK), `console_error_count` (INT), `failed_network_count` (INT), `depth` (INT), `created_at`.
   - Index: `(project_id, knowledge_map_id, url_template)`, UNIQUE `(project_id, id)`.
8. **`interactive_elements`**
   - `id` (PK), `project_id` (FK), `page_node_id` (FK, composite), `element_ref`, `tag`, `role`, `accessible_name` (sanitized, capped 256 chars), `element_kind` (`link`|`button`|`input`|`textarea`|`select`|`checkbox`|`radio`|`table`|`list`|`nav_menu`|`form`), `locator_candidates_json` (`role`/`label`/`testid`/`css` priority list), `form_group_id` (nullable), `input_type` (nullable), `is_required` (INT 0/1), `validation_attrs_json`, `safety_flag` (`safe`|`submit`|`auth`|`destructive_suspect`|`payment_suspect`), `created_at`.
   - Index: `(project_id, page_node_id)`.
9. **`workflow_edges`**
   - `id` (PK), `project_id` (FK), `knowledge_map_id` (FK, composite), `from_page_id` (FK, composite), `to_page_id` (FK, composite), `trigger_element_id` (nullable FK), `action_type` (`link_nav`|`form_submit`|`redirect`|`menu_click`|`api_transition`), `label_summary`, `observed_status` (INT nullable), `created_at`.
10. **`api_endpoints`**
    - `id` (PK), `project_id` (FK), `knowledge_map_id` (FK, composite), `method` (`GET`|`POST`|`PUT`|`PATCH`|`DELETE`|`OPTIONS`), `path_template`, `sample_status` (INT), `content_type` (nullable), `requires_auth` (INT 0/1), `request_keys_json` (field names only, never secret values), `response_keys_json`, `observed_from_page_id` (nullable FK), `safety_class` (`read-only`|`reversible-write`|`irreversible/external`), `created_at`.
11. **`modules`**
    - `id` (PK), `project_id` (FK), `knowledge_map_id` (FK, composite), `module_code` (e.g. `MOD-AUTH`), `name`, `description`, `business_purpose`, `risk_level` (`critical`|`high`|`medium`|`low`), `page_node_ids_json`, `inferred_validations_json`, `missing_validation_hints_json`, `created_at`.
    - UNIQUE `(project_id, knowledge_map_id, module_code)`, UNIQUE `(project_id, id)`.
12. **`workflows`**
    - `id` (PK), `project_id` (FK), `knowledge_map_id` (FK, composite), `module_id` (nullable FK), `workflow_code` (e.g. `WF-001`), `name`, `description`, `ordered_page_ids_json`, `preconditions_text`, `business_criticality` (`critical`|`high`|`medium`|`low`), `integration_points_json`, `created_at`.
13. **`diff_findings`** *(change detection between KnowledgeMap snapshots)*
    - `id` (PK), `project_id` (FK), `base_map_id` (FK, composite), `target_map_id` (FK, composite), `change_type` (`page_added`|`page_removed`|`element_added`|`element_removed`|`form_changed`|`workflow_changed`|`api_changed`|`ui_layout_shift`), `severity` (`high`|`medium`|`low`), `module_id` (nullable FK), `summary`, `details_json`, `impacted_test_case_ids_json`, `detected_at`.

#### C. Planning, Test Cases & Human Approval Gate

14. **`test_plans`**
    - `id` (PK), `project_id` (FK), `environment_id` (FK, composite), `knowledge_map_id` (FK, composite), `plan_code` (e.g. `PLAN-001`), `title`, `strategy_summary`, `capabilities_json` (all **12 testing capabilities** -> `included`/`excluded` + rationale), `browser_matrix_json`, `module_priorities_json`, `risk_areas_json`, `assumptions_json`, `status` (`draft`|`active`|`superseded`), `created_at`.
15. **`test_cases`** *(covers all 12 required Test Case fields)*
    - `id` (PK), `project_id` (FK -> joins `projects.name` = **Project Name**), `module_id` (FK, composite -> joins `modules.name` = **Module Name**), `test_plan_id` (nullable FK), `workflow_id` (nullable FK), `tc_code` (**Test Case ID**, e.g. `TC-AUTH-001`, UNIQUE per project), `scenario_title` (**Test Scenario**), `description` (**Test Case Description**), `preconditions` (**Preconditions**), `steps_json` (**Test Steps** — `{ step_no, action, target_hint, input_data_ref, assertion_spec }`), `test_data_json` (**Test Data** — opaque credential handles only), `expected_result` (**Expected Result**), `actual_result` (nullable — **Actual Result**), `execution_status` (`PASS`|`FAIL`|`BLOCKED`|`NOT EXECUTED` — **Execution Status**), `evidence_summary_json` (nullable array of artifact IDs — **Evidence**), `capability_tags_json` (subset of 12 capabilities), `priority` (`P1`|`P2`|`P3`|`P4`), `approval_state` (`pending_review`|`approved`|`rejected`|`needs_revision`), `dedup_hash`, `duplicate_candidate` (INT 0/1), `is_regression_core` (INT 0/1), `source` (`ai_generated`|`human_created`|`ai_edited_by_human`), `version` (INT), `created_at`, `updated_at`.
    - Index: `(project_id, module_id, approval_state)`, `(project_id, execution_status)`, UNIQUE `(project_id, tc_code)`, `(project_id, dedup_hash)`, UNIQUE `(project_id, id)`.
    - **Canonical `dedup_hash` Formula:** `SHA-256` over normalized lowercase trimmed JSON array: `[module_code, normalized(scenario_title), normalized(preconditions), steps.map(s => [s.action, normalized(s.target_hint), s.assertion_spec?.type ?? null, normalized(s.assertion_spec?.expected ?? "")]), sorted(capability_tags)]` (collapsing whitespace & stripping punctuation/trailing slashes). Exact hash duplicates are skipped in Phase 5 (`deduplicated_skipped_count`); optional secondary fuzzy similarity (token Jaccard `>= 0.85` within same module) flags `duplicate_candidate = 1` in UI without auto-dropping.
16. **`test_approvals`**
    - `id` (PK), `project_id` (FK), `test_case_id` (FK, composite), `test_case_version` (INT — Step 1 enforces **`test_approvals.test_case_version == test_cases.version`**), `decision` (`approved`|`rejected`|`needs_revision`), `reviewer` (**CHECK constraint:** `reviewer NOT LIKE 'agent:%' AND reviewer != 'system' AND length(trim(reviewer)) > 0`), `comment` (nullable), `edited_diff_json` (nullable), `decided_at`.

#### D. Execution, Evidence & Human-in-the-Loop Gates

17. **`execution_runs`**
    - `id` (PK), `project_id` (FK), `environment_id` (FK, composite), `test_plan_id` (nullable FK), `regression_suite_id` (nullable FK), `job_id` (nullable FK), `run_code` (e.g. `RUN-0001`), `run_type` (`full`|`selected`|`regression`|`bug_repro`|`bug_retest`), `browser_matrix_json`, `suite_config_json` (`{ "persist_session_state": "none" | "encrypted_auth_only", "repro_replay_count": 2 }`, defaults `"none"` & `2`), `status` (`queued`|`running`|`paused_approval`|`completed`|`budget_exhausted`|`failed`|`cancelled`|`interrupted`), `total_cases` (INT), `passed_count` (INT), `failed_count` (INT), `blocked_count` (INT), `not_executed_count` (INT), `llm_tokens_used` (INT), `llm_cost_usd` (REAL), `started_at`, `completed_at`, `summary_text`.
    - Index: `(project_id, started_at DESC)`, UNIQUE `(project_id, id)`.
18. **`test_execution_steps`**
    - `id` (PK), `project_id` (FK), `execution_run_id` (FK, composite), `test_case_id` (FK, composite), `browser_name` (`chromium`|`firefox`|`webkit`), `browser_version`, `viewport`, `step_no` (INT), `loop_phase` (`1_policy`..`11_classify`), `action_name`, `target_summary` (redacted), `status` (`pass`|`fail`|`blocked`|`skipped`|`retried`), `assertion_executed` (INT 0/1), `assertion_result_json` (nullable), `failure_class` (`actual_defect`|`expected_behavior`|`environment_failure`|`network_failure`|`auth_failure`|`inconclusive`|nullable), `error_message` (nullable, redacted), `duration_ms` (INT), `screenshot_artifact_id` (nullable FK), `log_excerpt_redacted` (nullable), `retry_count` (INT), `flaky_hint` (INT 0/1), `created_at`.
    - Index: `(project_id, execution_run_id, test_case_id, step_no)`.
19. **`evidence_artifacts`**
    - `id` (PK), `project_id` (FK), `execution_run_id` (nullable FK), `test_case_id` (nullable FK), `step_id` (nullable FK), `artifact_type` (`screenshot`|`console_log`|`network_log`|`dom_snippet`|`db_result`|`trace_zip`|`video`|`diff_image`), `storage_path` (relative under `data/artifacts/<project_id>/`), `mime_type`, `byte_size` (INT), `sha256_hash`, `redacted` (INT 0/1), `pinned_retain` (INT 0/1), `created_at`.
    - Index: `(project_id, sha256_hash)`, `(project_id, execution_run_id)`, UNIQUE `(project_id, id)`.
20. **`approval_requests`** *(runtime HITL pauses)*
    - `id` (PK), `project_id` (FK), `execution_run_id` (nullable FK, composite), `job_id` (nullable FK), `request_type` (`credentials_needed`|`destructive_action`|`prod_action`|`mutating_api`), `requested_by_agent`, `summary`, `action_payload_redacted_json`, `risk_reason`, `status` (`pending`|`approved`|`denied`|`consumed`|`revoked`|`expired`), `single_use_token_hash` (nullable — binds **`SHA-256([project_id, execution_run_id, test_case_id, action, canonical_url, method, payload_sha256, form_action])`**), `decided_by` (nullable — cannot be `agent:*`/`system`), `decided_at` (nullable), `expires_at`.
    - Atomic consume: `UPDATE approval_requests SET status = 'consumed' WHERE id = :id AND single_use_token_hash = :h AND status = 'pending' AND expires_at > :now RETURNING *`.

#### E. Bug Management & Regression

21. **`bug_reports`** *(covers all 17 required Bug fields)*
    - `id` (PK), `project_id` (FK -> joins `projects.name` = **Project Name**), `module_id` (FK, composite -> joins `modules.name` = **Module**), `bug_code` (**Bug ID**, e.g. `BUG-0001`, UNIQUE per project), `title` (**Title**), `description` (**Description**), `preconditions` (**Preconditions**), `steps_to_reproduce_json` (**Steps to Reproduce**), `expected_result` (**Expected Result**), `actual_result` (**Actual Result**), `severity` (`Critical`|`High`|`Medium`|`Low` — **Severity**), `priority` (`P1`|`P2`|`P3`|`P4` — **Priority**), `environment_snapshot_json` (**Environment**), `browser_info_json` (**Browser Info**), `screenshot_artifact_ids_json` (**Screenshot Evidence**), `execution_log_artifact_id` (nullable FK) + `execution_logs_excerpt` (**Execution Logs**), `reproducibility_status` (`reproduced_consistent`|`reproduced_intermittent`|`not_reproduced`|`pending_repro` — **Reproducibility Status**), `bug_status` (`suspected`|`confirmed`|`triaged`|`in_progress`|`fixed_pending_retest`|`verified_fixed`|`reopened`|`wont_fix`|`duplicate`|`rejected_not_a_bug` — **Bug Status**), `failure_class` (`actual_defect`|`inconclusive`), `source_run_id` (FK), `repro_run_id` (nullable FK), `retest_run_id` (nullable FK), `linked_test_case_id` (nullable FK), `dedup_fingerprint`, `created_at`, `updated_at`.
    - **Confirmation Invariant:** Repository rejects insert unless `>= 1` valid `evidence_artifacts` row in the same `project_id` is attached (`EVIDENCE_REQUIRED_FOR_BUG`). Agent-filed `bug_status = 'confirmed'` requires non-null `repro_run_id` with **`reproduced_consistent`** (`N=2` default replay attempts both failing; `REPRO_REQUIRED_FOR_CONFIRMED`). **`reproduced_intermittent` remains `suspected`.** Human manual confirm override emits a dedicated `audit_events` entry (`bug.human_confirmed_without_repro`).
    - Index: `(project_id, bug_status, severity)`, UNIQUE `(project_id, bug_code)`, UNIQUE `(project_id, id)`.
22. **`bug_status_history`**
    - `id` (PK), `project_id` (FK), `bug_id` (FK, composite), `from_status`, `to_status`, `actor`, `note`, `linked_run_id` (nullable FK), `changed_at`.
23. **`regression_suites`**
    - `id` (PK), `project_id` (FK), `name`, `description`, `suite_type` (`core_smoke`|`change_impact`|`bug_retest`|`custom`), `base_knowledge_map_id` (nullable FK), `target_knowledge_map_id` (nullable FK), `last_run_id` (nullable FK), `created_at`, `updated_at`.
24. **`regression_suite_cases`**
    - `id` (PK), `project_id` (FK), `regression_suite_id` (FK, composite), `test_case_id` (FK, composite), `inclusion_reason` (`core`|`diff_impact`|`bug_retest`|`manual`), `added_at`.
    - UNIQUE `(regression_suite_id, test_case_id)`.

#### F. Traceability, Reports, Jobs, Audit & Observability

25. **`traceability_links`**
    - `id` (PK), `project_id` (FK), `source_type` (`requirement`|`module`|`workflow`|`diff_finding`|`test_plan`|`test_case`|`execution_run`|`evidence`|`bug`|`regression_suite`), `source_id`, `relation` (`covers`|`validates`|`triggers`|`proves`|`regresses`|`retests`|`supersedes`), `target_type`, `target_id`, `created_at`.
    - Index: `(project_id, source_type, source_id)`, `(project_id, target_type, target_id)`.
26. **`report_artifacts`**
    - `id` (PK), `project_id` (FK), `execution_run_id` (nullable FK), `report_code` (e.g. `RPT-0001`), `title`, `report_bundle_json` (all **17 sections** structured JSON), `pdf_storage_path` (nullable), `xlsx_storage_path` (nullable), `pdf_sha256` (nullable), `xlsx_sha256` (nullable), `generated_by` (`agent:reporting_agent`|`user`), `created_at`.
27. **`jobs`** *(persistent single-process queue)*
    - `id` (PK), `project_id` (FK), `job_type` (`connect_analyze`|`explore`|`plan_and_generate`|`execute_run`|`detect_bugs`|`regression_plan`|`generate_report`|`full_pipeline`), `orchestrator_state`, `status` (`queued`|`running`|`paused`|`completed`|`failed`|`cancelled`|`interrupted`), `payload_json`, `checkpoint_json`, `heartbeat_at`, `attempts` (INT), `max_attempts` (INT), `error_summary` (nullable), `created_at`, `updated_at`.
28. **`audit_events`** *(append-only immutable trail — **NO `ON DELETE CASCADE`**)*
    - `seq` (INTEGER PRIMARY KEY AUTOINCREMENT — total monotonic ordering), `id` (UNIQUE UUID), `project_id` (TEXT NULL — **NO cascade FK**, retained permanently even after project deletion; optional `ON DELETE SET NULL` or detached UUID), `actor` (`user`|`agent:<id>`|`system`), `event_type`, `target_ref` (nullable), `decision` (`allow`|`deny`|`approved`|`blocked`|`info`|`warn`), `metadata_redacted_json`, `created_at`, `prev_hash`, `event_hash` (`SHA-256` over **canonical JSON array** `[seq, prev_hash, created_at, project_id, actor, event_type, target_ref, decision, metadata_redacted_json]`).
    - Appended inside `BEGIN IMMEDIATE` transactions; SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers raise `ABORT`. External tip-hash anchoring supported via `GET /api/audit/anchor`.
29. **`trace_spans`** *(LLM + tool observability)*
    - `id` (PK), `project_id` (nullable FK), `trace_id`, `span_id`, `parent_span_id` (nullable), `name` (e.g. `llm.call`, `tool.browser_navigate`, `stage.test_execution`), `agent_id` (nullable), `model_name` (nullable), `prompt_version` (nullable), `input_tokens` (INT nullable), `output_tokens` (INT nullable), `cost_usd` (REAL nullable), `latency_ms` (INT), `status` (`ok`|`error`|`blocked`|`timeout`), `error_code` (nullable), `attributes_redacted_json`, `started_at`.
    - Index: `(project_id, trace_id)`, `(started_at DESC)`.
30. **`vcs_webhook_configs`** *(Phase 10 seam — disabled by default)*
    - `id` (PK), `project_id` (FK), `provider` (`github`|`gitlab`|`azure_devops`|`generic`), `direction` (`inbound`|`outbound`), **`webhook_secret_blob_ciphertext`** (single AES-256-GCM encrypted JSON blob `{ target_url, hmac_secret }`), `iv_hex` (unique 96-bit IV), `auth_tag_hex` (128-bit tag), `kdf_salt_hex`, `aad_version` (INT), `key_version` (INT), `event_filters_json`, `is_enabled` (INT default 0), `created_at`.
    - Phase 10 delivery enforces HTTPS-only SSRF-guarded URLs, HMAC-SHA256 verified via `hmac.compare_digest`, and timestamp replay window (`<= 300s`).

---

## 3. Orchestrator & 8-Agent Input/Output JSON Contracts

All contracts are authored as Pydantic v2 models (`ConfigDict(extra="forbid")`) inside `backend/src/vtron/schemas/agents.py`, which automatically drive FastAPI OpenAPI and `frontend/src/api/generated.ts`. Common envelope on every agent result:

```json
{
  "agent_id": "string",
  "prompt_version": "v1.0.0",
  "project_id": "uuid",
  "job_id": "uuid",
  "status": "completed | needs_user_input | budget_exhausted | failed",
  "warnings": ["string"],
  "token_usage": { "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0 },
  "data": {}
}
```

### 3.1 Canonical `error_code` Catalog (`backend/src/vtron/schemas/errors.py`)

Every recoverable tool error and policy rejection returns `{ error_code, message, retryable, suggested_next_action }` using ONLY these 26 stable codes:

| `error_code` | Retryable | Trigger |
| :--- | :--- | :--- |
| `SSRF_BLOCKED` | `false` | Disallowed scheme, metadata/reserved/transition IP, DNS rebind, self-port, or unregistered loopback/LAN/third-party host |
| `SCHEME_DOWNGRADE_BLOCKED` | `false` | `https:` -> `http:` redirect or form-submit downgrade |
| `ENV_UNREACHABLE` | `true` | DNS failure, refused port, TLS error, or target timeout |
| `AUTH_WALL_DETECTED` | `false` | Redirect to login / `401` / `403` / CAPTCHA / MFA requiring user credentials or session |
| `CREDENTIAL_ORIGIN_MISMATCH` | `false` | `login_url` null, origin/form-action mismatch, non-POST, or non-HTTPS (non-local) credential form |
| `PROD_READ_ONLY_BLOCKED` | `false` | Non-GET/HEAD/OPTIONS, side-effecting GET, WS mutation frame, `sendBeacon`, or login-POST cap exceeded on `prod` |
| `PROD_AUTH_EXPIRED` | `false` | `prod_expires_at <= clock.now()` or `prod_revoked_at` set |
| `DESTRUCTIVE_ACTION_BLOCKED` | `false` | Payment/email/SMS/webhook/tenant-wipe pattern blocked by `ActionSafetyGate` |
| `UNAPPROVED_TEST_CASE` | `false` | Test case missing `approved` decision in `test_approvals` |
| `STALE_TEST_APPROVAL` | `false` | `test_approvals.test_case_version != test_cases.version` after edit |
| `APPROVAL_TOKEN_INVALID` | `false` | Missing, expired, revoked, already consumed, or payload-hash-mismatched single-use token |
| `ASSERTION_REQUIRED_FOR_PASS` | `false` | Attempted `PASS` when `assertion_count < 1` or `passed_assertion_count != assertion_count` |
| `EVIDENCE_REQUIRED_FOR_BUG` | `false` | Bug insert attempted with zero valid project-scoped evidence artifacts |
| `REPRO_REQUIRED_FOR_CONFIRMED` | `false` | Agent attempted `confirmed` bug without consistent `repro_run_id` replay (`N=2`) |
| `DB_QUERY_FORBIDDEN` | `false` | Non-`SELECT` `sqlglot` AST, CTE-DML, multi-statement, or forbidden SQL function |
| `DB_PATH_FORBIDDEN` | `false` | Symlink/NTFS junction/UNC target SQLite path or path inside V-TRON install/`data/` dirs |
| `PROMPT_INJECTION_DETECTED` | `false` | Hidden CSS/comment imperative pattern flagged & stripped (audit warning) |
| `UPLOAD_FIXTURE_INVALID` | `false` | Upload file outside `data/synthetic-uploads/`, SHA-256 mismatch, bad extension, or `> 2 MB` |
| `ARTIFACT_PATH_INVALID` | `false` | Non-UUID `project_id`, traversal `..`, symlink/junction, or Zip Slip entry |
| `DISK_QUOTA_EXCEEDED` | `false` | Project artifact directory exceeded `VTRON_MAX_PROJECT_DISK_BYTES` |
| `RATE_LIMIT_EXCEEDED` | `true` | Token bucket cap hit (retry after delay) |
| `RESPONSE_TOO_LARGE` | `false` | Streaming HTTP body exceeded cap post-decompression (aborted mid-stream) |
| `BUDGET_EXHAUSTED` | `false` | Iteration, page, request, tool-call, wall-clock, or `$` cost cap reached |
| `UNKNOWN_MODEL_PRICING` | `false` | Model ID absent from `pricing.py` config (fail closed!) |
| `SCHEMA_VALIDATION_FAILED` | `true` | Tool input or LLM JSON output failed Pydantic validation |
| `CASSETTE_MISS` | `false` | `MockReplayProvider` found no cassette matching `request_key` (strict fail-on-miss) |

### 3.2 `MockReplayProvider` Determinism Spec (Offline Evals & CI)
- **`request_key` formula:** `SHA-256` of canonical sorted-key JSON `{ model_tier, agent_id, prompt_version, system_sha256, normalized_messages, tool_names_sorted, response_schema_sha256, image_sha256_list }`.
- **Strict fail-on-miss:** In `mock_replay` mode, any missing cassette **immediately raises/returns `CASSETTE_MISS`** (never silently falls back to live Gemini!).
- **Synthetic usage injection:** Cassettes may declare `{ simulated_input_tokens, simulated_output_tokens, simulated_cost_usd }` so offline evals deterministically test `TokenBudgetMeter` reservation, warning, and `BUDGET_EXHAUSTED` transitions at zero API cost.

### Orchestrator Control Input (`StartPipelineRequest`)
```json
{
  "project_id": "uuid",
  "environment_id": "uuid",
  "mode": "connect_only | explore | plan_generate | execute_approved | bug_retest | regression | full_until_approval | report_only",
  "selected_test_case_ids": ["uuid"],
  "browser_matrix": ["chromium", "firefox", "webkit"],
  "budgets": {
    "max_crawl_pages": 60,
    "max_steps_per_test": 25,
    "max_cost_usd": 2.0,
    "timeout_minutes": 45
  }
}
```

### Agent 1: `project_analysis_agent`
- **Input:** `{ project_id, environment_id, base_url, env_type, description, additional_requirements, has_credentials: bool, available_credential_handles: list[str] }`
- **Output `data`:**
```json
{
  "connection_status": "connected | auth_required | failed",
  "final_url": "string",
  "http_status": 200,
  "tls_summary": { "valid": true, "issuer": "string|null", "expires_at": "iso|null" },
  "detected_tech_hints": ["React", "REST API"],
  "auth_wall_detected": false,
  "login_url_hint": "string|null",
  "prod_risk_flags": ["read_only_enforced"],
  "parsed_requirements": [{ "req_key": "REQ-01", "summary": "string", "priority_hint": "P1" }],
  "recommended_capabilities": ["functional", "ui", "positive", "negative", "boundary_value", "usability"],
  "next_recommended_action": "start_exploration | request_credentials | fix_connection"
}
```

### Agent 2: `app_exploration_agent`
- **Input:** `{ project_id, environment_id, entry_url, previous_knowledge_map_id: uuid|null, max_pages, max_depth, credential_handle: str|null, is_prod_read_only: bool }`
- **Output `data`:**
```json
{
  "knowledge_map_id": "uuid",
  "knowledge_map_version": 2,
  "crawl_session_id": "uuid",
  "pages_visited": 18,
  "discovered_page_ids": ["uuid"],
  "discovered_api_count": 11,
  "inferred_modules": [{ "module_code": "MOD-AUTH", "name": "Authentication", "business_purpose": "string", "risk_level": "critical", "page_ids": ["uuid"], "missing_validation_hints": ["string"] }],
  "inferred_workflows": [{ "workflow_code": "WF-001", "name": "string", "module_code": "MOD-AUTH", "ordered_page_ids": ["uuid"], "business_criticality": "high", "integration_points": ["API:/api/auth/login"] }],
  "diff_findings_count": 3,
  "auth_blocked_urls": ["string"],
  "injection_warnings_count": 0,
  "app_notes_non_uniform": "string"
}
```

### Agent 3: `test_planning_agent`
- **Input:** `{ project_id, environment_id, knowledge_map_id, additional_requirements, db_testing_enabled: bool, requested_browsers: list[str], history_summary }`
- **Output `data`:**
```json
{
  "test_plan_id": "uuid",
  "plan_code": "PLAN-001",
  "strategy_summary": "string",
  "capability_matrix": {
    "functional": { "included": true, "rationale": "string" },
    "ui": { "included": true, "rationale": "string" },
    "positive": { "included": true, "rationale": "string" },
    "negative": { "included": true, "rationale": "string" },
    "boundary_value": { "included": true, "rationale": "string" },
    "api": { "included": true, "rationale": "string" },
    "database": { "included": false, "rationale": "No authorized read-only test DB configured" },
    "integration": { "included": true, "rationale": "string" },
    "exploratory": { "included": true, "rationale": "string" },
    "regression": { "included": true, "rationale": "string" },
    "cross_browser": { "included": true, "rationale": "string" },
    "usability": { "included": true, "rationale": "string" }
  },
  "browser_matrix": ["chromium"],
  "module_priorities": [{ "module_id": "uuid", "priority": "P1", "target_case_count": 8, "focus_areas": ["string"] }],
  "risk_areas": ["string"],
  "assumptions": ["string"]
}
```

### Agent 4: `test_case_generation_agent`
- **Input:** `{ project_id, test_plan_id, knowledge_map_id, target_module_ids: list[uuid], max_cases_per_module: int, existing_dedup_hashes: list[str] }`
- **Output `data`:**
```json
{
  "created_count": 24,
  "deduplicated_skipped_count": 5,
  "test_cases": [
    {
      "tc_code": "TC-AUTH-001",
      "project_name": "string",
      "module_name": "Authentication",
      "scenario_title": "string",
      "description": "string",
      "preconditions": "string",
      "steps": [{ "step_no": 1, "action": "navigate|fill|fill_credential|click|select|assert", "target_hint": "string", "input_data_ref": "string|null", "assertion_spec": { "type": "visible|text_contains|url_matches|http_status|db_row", "expected": "string" } }],
      "test_data": { "credential_ref": "cred:qa_user", "inputs": {} },
      "expected_result": "string",
      "actual_result": null,
      "execution_status": "NOT EXECUTED",
      "evidence": [],
      "capability_tags": ["functional", "positive"],
      "priority": "P1",
      "approval_state": "pending_review",
      "traceability_workflow_code": "WF-001"
    }
  ]
}
```

### Agent 5: `test_execution_agent`
- **Input:** `{ project_id, environment_id, execution_run_id, test_case_id, browser_name, viewport, is_prod_read_only, max_steps, max_retries, approval_token: str|null }`
- **Output `data`:**
```json
{
  "execution_run_id": "uuid",
  "test_case_id": "uuid",
  "browser_name": "chromium",
  "execution_status": "PASS | FAIL | BLOCKED | NOT EXECUTED",
  "actual_result": "string",
  "assertion_count": 3,
  "passed_assertion_count": 3,
  "failure_class": null,
  "steps_executed": 9,
  "retries_used": 0,
  "flaky_hint": false,
  "evidence_artifact_ids": ["uuid"],
  "candidate_anomaly": { "present": false, "summary": null, "step_no": null },
  "blocked_reason": null
}
```
> **Agent 5 Hard Invariant:** `execution_status == "PASS"` requires **`assertion_count >= 1 and passed_assertion_count == assertion_count`** with persisted evidence artifact IDs; otherwise runtime rejects with `ASSERTION_REQUIRED_FOR_PASS`.

### Agent 6: `bug_detection_agent`
- **Input:** `{ project_id, execution_run_id, failed_or_anomalous_case_results: [...], is_reproduction_feedback: bool }`
- **Output `data`:**
```json
{
  "triage_results": [
    {
      "test_case_id": "uuid",
      "failure_class": "actual_defect | expected_behavior | environment_failure | network_failure | auth_failure | inconclusive",
      "needs_reproduction": true,
      "created_or_updated_bug_id": "uuid|null",
      "bug_code": "BUG-0001|null",
      "bug_status": "suspected | confirmed | duplicate | rejected_not_a_bug",
      "severity": "Critical | High | Medium | Low",
      "priority": "P1 | P2 | P3 | P4",
      "reproducibility_status": "reproduced_consistent | reproduced_intermittent | not_reproduced | pending_repro",
      "reasoning": "string",
      "evidence_artifact_ids": ["uuid"]
    }
  ]
}
```
> **Agent 6 Hard Invariant:** `bug_status == "confirmed"` by Agent 6 requires `reproducibility_status == "reproduced_consistent"` backed by `repro_run_id` (**default `N = 2` fresh-context replays both failing**; configurable via `suite_config.repro_replay_count`). `reproduced_intermittent` stays `"suspected"`. Human confirmation overrides emit a separate `bug.human_confirmed_without_repro` audit event.

### Agent 7: `regression_testing_agent`
- **Input:** `{ project_id, base_knowledge_map_id, target_knowledge_map_id, latest_execution_run_id, fixed_pending_retest_bug_ids: list[uuid] }`
- **Output `data`:**
```json
{
  "regression_suite_id": "uuid",
  "diff_summary": { "added_pages": 2, "removed_pages": 0, "changed_forms": 1, "api_changes": 1 },
  "selected_existing_case_ids": ["uuid"],
  "bug_retest_case_ids": ["uuid"],
  "newly_generated_delta_case_ids": ["uuid"],
  "flaky_case_ids": ["uuid"],
  "recommended_run_order": ["uuid"]
}
```
> **Exact `flaky_case_ids` Threshold Formula:** A test case is flagged flaky when, across its last `M = 5` non-infrastructure executions (excluding `environment_failure`, `network_failure`, and `auth_failure`), **either** `(0 < pass_count < total_attempts)` **or** any run passed only after a step retry (`flaky_hint == True`).

### Agent 8: `reporting_agent`
- **Input:** `{ project_id, execution_run_id, test_plan_id, knowledge_map_id, include_formats: ["json", "pdf", "xlsx"] }`
- **Output `data`:**
```json
{
  "report_artifact_id": "uuid",
  "report_code": "RPT-0001",
  "sections_completed": 17,
  "quality_assessment": { "readiness_verdict": "ready | ready_with_risks | blocked", "score_0_100": 82, "rationale": "string" },
  "top_recommendations": ["string"],
  "pdf_artifact_path": "string|null",
  "xlsx_artifact_path": "string|null",
  "metrics_source_verified": true
}
```
> **Deterministic Verdict & SQL Reconciliation (`metrics_source_verified`):** Server code recomputes KPI counts straight from SQL (`execution_runs`, `test_execution_steps`, `bug_reports` grouped by `failure_class`/`bug_status`/`severity`) and asserts `report_bundle.counts == sql_counts` (`metrics_source_verified = True` only on exact match — mismatch fails export!). `score_0_100` and `readiness_verdict` are computed deterministically in Python (LLM authors narrative `rationale` only); **any open `Critical` `confirmed` bug forces `readiness_verdict = "blocked"`**.

---

## 4. REST API Routes & Live SSE Event Stream

All API routes are prefixed `/api` and validated by Pydantic v2 schemas (published at `/openapi.json` for `openapi-typescript`). FastAPI ASGI middleware enforces strict `Host` allowlist (`127.0.0.1:<port>`, `localhost:<port>`), exact `Origin`, `X-Vtron-CSRF` header on mutating routes, `frame-ancestors 'none'`, and `hmac.compare_digest` token checks against CSPRNG `VTRON_ADMIN_TOKEN` (Vite dev proxy aligned to `127.0.0.1`). Browser `EventSource` SSE authenticates via **`HttpOnly; SameSite=Strict; Path=/api` cookie** (never token in query string!). `structlog` redacts secrets/cookies/auth headers. Every project route enforces cross-project isolation in repositories.

### REST Route Map

| Group | Method & Path | Purpose |
| :--- | :--- | :--- |
| **System** | `GET /api/health` | Minimal unauthenticated liveness `{ "status": "ok" }` only |
| | `GET /api/system/status` | Authenticated: Python/Playwright/DB status, LLM mode, active jobs, spend today, kill-switch |
| | `POST /api/system/backup` | Trigger online SQLite `VACUUM INTO data/backups/...` snapshot |
| | `POST /api/system/kill-switch` | Immediately aborts all active jobs and kills browser process trees (`taskkill /T /F`) |
| **Projects** | `GET /api/projects` | List projects with aggregate metrics |
| | `POST /api/projects` | Register project + initial environment + optional encrypted creds + prod auth |
| | `GET /api/projects/{project_id}` | Project dashboard summary, connection status, modules, latest run |
| | `PATCH /api/projects/{project_id}` | Update metadata, requirements, retention, cost cap |
| | `DELETE /api/projects/{project_id}` | Cancel/drain active jobs first, then archive or cascade delete project artifacts/sessions (`audit_events` preserved!) |
| | `GET /api/projects/compare?ids=a,b` | Side-by-side multi-project metrics comparison |
| **Environments & Creds** | `GET/POST /api/projects/{project_id}/environments` | Manage environments (`local`/`dev`/`qa`/`staging`/`prod`) |
| | `POST /api/projects/{project_id}/environments/{env_id}/check` | Validate URL, SSRF policy, connectivity, TLS, auth wall |
| | `POST /api/projects/{project_id}/environments/{env_id}/prod-authorize` | Record typed expiring production authorization (`<= 7d`) |
| | `GET/POST/DELETE /api/projects/{project_id}/credentials` | List handles (metadata only — never returns secrets!), store/rotate encrypted single-blob entry |
| | `GET/POST/DELETE /api/projects/{project_id}/db-connections` | Register/verify opt-in read-only test DB connection |
| **Exploration & Map** | `POST /api/projects/{project_id}/explore` | Enqueue Agent 1 + Agent 2 job |
| | `GET /api/projects/{project_id}/knowledge-maps` | List versioned Knowledge Map snapshots |
| | `GET /api/projects/{project_id}/knowledge-maps/{map_id}` | Paginated pages, elements, modules, workflows, APIs, graph edges |
| | `GET /api/projects/{project_id}/diffs?base=...&target=...` | Structural UI/workflow/API `diff_findings` |
| **Planning & Cases** | `POST /api/projects/{project_id}/test-plans/generate` | Enqueue Agent 3 + Agent 4 job |
| | `GET /api/projects/{project_id}/test-plans` | List test plans + 12-capability matrices |
| | `GET /api/projects/{project_id}/test-cases` | Filterable list (module, status, approval, stale flag, capability, priority) |
| | `POST /api/projects/{project_id}/test-cases` | Manual human test case creation |
| | `PATCH /api/projects/{project_id}/test-cases/{case_id}` | Human edit (bumps version, invalidates prior approval, logs diff) |
| | `POST /api/projects/{project_id}/test-cases/approve` | Bulk/single human `approved` / `rejected` / `needs_revision` decision |
| **Execution & Control** | `POST /api/projects/{project_id}/executions` | Start run (approved non-stale cases only, browser matrix, budget clamped to env ceiling) |
| | `GET /api/projects/{project_id}/executions` | Historical runs |
| | `GET /api/projects/{project_id}/executions/{run_id}` | Run summary + step breakdown + evidence links |
| | `POST /api/projects/{project_id}/executions/{run_id}/pause` | Pause cleanly between steps |
| | `POST /api/projects/{project_id}/executions/{run_id}/resume` | Resume paused/interrupted run from checkpoint |
| | `POST /api/projects/{project_id}/executions/{run_id}/cancel` | Abort run immediately |
| **Artifacts** | `GET /api/projects/{project_id}/artifacts/{artifact_id}` | Verify magic bytes: serve **only `png`/`jpeg`/`webp`** as `inline`; force `Content-Disposition: attachment` + `application/octet-stream` + `X-Content-Type-Options: nosniff` + `CSP: sandbox; default-src 'none'` on HTML/SVG/logs/PDF/XLSX/`trace_zip` |
| **Bugs** | `GET /api/projects/{project_id}/bugs` | Filterable 17-field bug list (`confirmed` vs `suspected`, severity, status) |
| | `GET /api/projects/{project_id}/bugs/{bug_id}` | Full detail + screenshots + logs + status history + traceability |
| | `PATCH /api/projects/{project_id}/bugs/{bug_id}/status` | Actionable bug lifecycle transition (audited; human confirm override logged) |
| | `POST /api/projects/{project_id}/bugs/{bug_id}/retest` | Trigger Agent 5 revalidation run for `fixed_pending_retest` bug |
| **Regressions** | `GET /api/projects/{project_id}/regressions` | List regression suites |
| | `POST /api/projects/{project_id}/regressions/build` | Run Agent 7 diff-based suite builder |
| **Reports** | `POST /api/projects/{project_id}/reports/generate` | Run Agent 8 (builds 17-section JSON + PDF + XLSX) |
| | `GET /api/projects/{project_id}/reports` | List historical reports |
| | `GET /api/projects/{project_id}/reports/{report_id}` | Fetch 17-section structured report JSON |
| | `GET /api/projects/{project_id}/reports/{report_id}/export/pdf` | Download hardened PDF (RFC 5987 filename) |
| | `GET /api/projects/{project_id}/reports/{report_id}/export/xlsx` | Download formula-safe `.xlsx` (RFC 5987 filename) |
| **Approvals & Audit** | `GET /api/projects/{project_id}/approvals` | List pending HITL requests (creds / destructive / prod) |
| | `POST /api/projects/{project_id}/approvals/{req_id}/decide` | Approve/deny single action (issues payload-bound single-use hash token) |
| | `GET /api/audit` | Query immutable redacted audit trail |
| | `GET /api/audit/verify` | Verify canonical JSON SHA-256 hash-chain integrity |
| | `GET /api/audit/anchor` | Export timestamped tip-hash anchor for external tamper evidence |
| **Traceability** | `GET /api/projects/{project_id}/traceability` | Graph slice for Workflow <-> Case <-> Run <-> Bug |
| **Live Stream** | `GET /api/projects/{project_id}/stream` (and `GET /api/stream`) | **SSE stream** (`sse-starlette` / `StreamingResponse`) supporting `Last-Event-ID` header replay |

### SSE Live Event Stream Schema

Headers: `Content-Type: text/event-stream`, `Cache-Control: no-cache`, `Connection: keep-alive`, heartbeat ping comment `: ping\n\n` every `15s`. Ring buffer holds last `500` events per active run for seamless browser reconnect.

```json
{
  "event_id": "1735450924000-42",
  "event_type": "run.status | agent.stage | step.started | step.completed | screenshot.captured | log.entry | metrics.updated | bug.detected | approval.requested | budget.warning | diff.detected | report.ready | system.kill_switch",
  "project_id": "uuid",
  "execution_run_id": "uuid|null",
  "crawl_session_id": "uuid|null",
  "timestamp": "2026-12-29T05:59:43.000Z",
  "payload": {}
}
```

---

## 5. Dashboard Views & UX Flows

1. **Main Dashboard (`/`):** KPI strip (Total/Active Projects, Completed Sessions, Test Case Passed/Failed/Blocked, Total/Critical Bugs, Avg Module Coverage, Today's LLM Spend vs Cap), Active Runs strip, Recent Bugs, Pending Approvals badge, Global Emergency Stop (Kill Switch).
2. **Project Registration Wizard (`/projects/new`):** Step 1 metadata/URL/env/requirements; Step 2 optional dedicated test creds (never echoed after save) + opt-in read-only DB; Step 3 mandatory typed `PROD` Authorization panel (read-only + `1 req/s` + 7d expiry); Step 4 live connectivity/auth-wall check + auto-start exploration.
3. **Project Dashboard (`/projects/:id`):** Persistent `ENV` badge (prominent amber/red `PROD` banner with expiry countdown + Revoke button), connection status, analysis summary, Knowledge Map explorer (with **`injection_suspect` badges**), coverage, runs, bugs, reports, quick actions.
4. **Live Execution Dashboard (`/projects/:id/runs/:runId`):** SSE via `HttpOnly; SameSite=Strict; Path=/api` cookie with auto-reconnect/replay; current Orchestrator state/agent/module/`TC-*`, 11-step progress bar, KPI counters, token/cost meter, scrolling screenshot viewer (non-password visible-secret warning if triggered), redacted live logs, Pause/Resume/Cancel, inline Approval Modal.
5. **Test Case Review & Approve Console (`/projects/:id/test-cases`):** All 12 Test Case fields, capability tags, `duplicate_candidate` notices, stale-approval warnings, inline edits, bulk Approve/Reject/Revision.
6. **Bug Tracker & Triage View (`/projects/:id/bugs`):** Segmented tabs (**Confirmed Defects** vs **Suspected Issues** vs **Pending Retest** vs **Resolved / Rejected**), 17-field drawer with screenshot gallery, logs, reproducibility, lifecycle transitions, **Revalidate Fix (Retest)**.
7. **Regression & Change Diff View (`/projects/:id/regressions`):** Snapshot diff (pages/forms/APIs/UI shifts), impacted test cases, suite builder, flake history.
8. **Reports & Export View (`/projects/:id/reports`):** Interactive 17-section report viewer, **Download PDF** & **Download Excel (`.xlsx`)**, historical archive.
9. **Compare Projects View (`/compare`):** Multi-project pass rate, coverage, critical bugs, flake rate, duration, LLM cost per case.
10. **Settings & Audit Trail View (`/settings`):** LLM mode (`gemini`/`mock_replay`), budget caps, browser engine status, retention cleanup, backup trigger (`VACUUM INTO`), immutable Audit Trail viewer + **Verify Hash Chain** + **Export Anchor**.

---

## 6. The 17-Section Report & Export Formats

Every generated report (`report_bundle_json`, rendered identically in Dashboard preview and PDF, and mapped across sheets in `.xlsx`) contains these **17 concrete sections**:

1. Cover Page & Document Metadata (Project, Env, Run Code, Date, V-TRON Version, `PROD` badge if applicable)
2. Executive Summary (plain-language quality posture, headline risks, ship recommendation)
3. Scope, Objectives & Authorized Environment Policy (URL, env rules, out-of-scope, exclusions)
4. Application Overview & Architecture Summary (inferred stack, auth model, non-uniform app characteristics)
5. Module & Workflow Inventory (modules, workflows, risk ratings, discovered APIs)
6. Test Strategy & 12-Capability Matrix (included/excluded capabilities with rationale, browser matrix)
7. Execution Summary & KPI Metrics (total/passed/failed/blocked/not-executed, pass rate, duration, retries, flaky hints)
8. Coverage Analysis (module coverage, workflow coverage, requirement/edge-case coverage gaps)
9. Detailed Test Case Results Table (all **12 required Test Case fields**)
10. Failure Classification Breakdown (6-class taxonomy chart + counts)
11. Defect Summary & Severity/Priority Distribution (Confirmed vs Suspected, Severity × Priority matrix)
12. Detailed Bug Reports (all **17 required Bug fields** + embedded screenshot thumbnails & log excerpts)
13. Cross-Browser, UI & Usability Findings (Chromium/Firefox/WebKit deltas, broken images, overflow, contrast/a11y flags)
14. API & Database Validation Summary (if exercised — endpoints checked, schema/row assertions, or N/A rationale)
15. Regression & Change-Impact Analysis (`diff_findings`, newly introduced features, verified fixed bugs, flaky tests)
16. Quality Assessment, Release Readiness Verdict & Prioritized Recommendations (deterministic Python score + P1/P2/P3 actions; open `Critical` `confirmed` -> `blocked`)
17. Appendix: Traceability Matrix, Evidence Artifact Index, Audit & Budget Telemetry (token/cost totals, prompt versions, SHA-256 artifact checksums, hash-chain verification status)

### Excel Workbook (`.xlsx` via `openpyxl`) Sheets
1. `Summary` (Metadata, KPIs, 6-class failure counts, Quality Verdict, Recommendations)
2. `Modules_Workflows`
3. `Test_Strategy_Capabilities` (12 capabilities)
4. `Test_Cases` (all 12 required columns, frozen header, auto-filter, conditional status coloring)
5. `Execution_Steps` (run/step/browser/assertion/failure_class/timing)
6. `Bugs` (all 17 required columns, Confirmed vs Suspected clearly highlighted)
7. `Regression_Diffs`
8. `Traceability_Evidence` (links + artifact SHA-256 index)

*Security rule:* Every untrusted cell written via `openpyxl` trims leading Unicode whitespace/control chars, neutralizes leading `=`, `+`, `-`, `@`, `\t`, `\r`, `\n`, or `|` with `'`, strips XML-illegal control chars (`ILLEGAL_CHARACTERS_RE`), truncates at `32,760` chars, forces plain string cell type (`cell.data_type = "s"`, never formulas or hyperlinks), sanitizes Windows reserved filenames (`CON`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`), and serves via RFC 5987 `Content-Disposition: attachment`. PDF generation uses Playwright Chromium `page.pdf()` (no WeasyPrint/GTK) serving HTML via synthetic `context.route(re.compile(".*"))` with HTTP `Content-Security-Policy: default-src 'none'; sandbox; style-src 'unsafe-inline'; img-src data:;`, `offline=True`, `service_workers="block"`, `java_script_enabled=False`, HTML-escaped text, XML-escaped SVG, stripped/allowlisted `<a href>`, magic-byte-checked raster `data:` caps, render timeout, and page/byte caps.

---

## 7. Complete 10-Phase Delivery Plan

Every phase ends with: (a) `pytest` / `ruff` / `mypy` / `pip-audit` + Vitest / `npm audit` passing, (b) eval scenarios passing under `MockReplayProvider`, (c) read-only `security-safety-reviewer` check on safety-sensitive changes, and (d) verified exit criteria before starting the next phase.

| Phase | Milestone Name | Concrete Deliverables | Capabilities Unlocked | Tests / Evals Required | Objective Exit Criteria |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Phase 1** | **Project Registration & URL Analysis** | `backend/` (`uv`, `.python-version=3.13`, `uv.lock`, FastAPI, Pydantic v2, SQLAlchemy 2.x/Alembic) + `frontend/` (React 19/Vite/TS/Tailwind, `package-lock.json`, `openapi-typescript`), SQLite (`trusted_schema=OFF`, `secure_delete=ON`, load_extension disabled, composite FKs) + `audit_events` (NO cascade, triggers, `BEGIN IMMEDIATE` chain, `/api/audit/anchor`), `Vault` (`cryptography` single-blob AESGCM + HKDF salt/info + AAD, `environment_id` NOT NULL), `SSRFGuard` (`ipaddress` 128-bit canonical blocklist + URL validation at register & request), `httpx` `PinnedIPTransport` + `egress_proxy.py` core, `ProdPolicyGuard` (DB `CHECK` + `Clock`), `pricing.py` (fail-closed) + `TokenBudgetMeter` (`BEGIN IMMEDIATE`), `LlmProvider` (`google-genai` + fail-on-miss `MockReplayProvider`), FastAPI MW (`Host`/`Origin`/`X-Vtron-CSRF`, `hmac.compare_digest`, SSE cookie, minimal `/api/health`, `structlog` redaction), `project_analysis` agent, Registration Wizard + Main Dashboard, `.env.example`, `.gitignore`, `docs/runbook.md` | Multi-project registration, URL validation, encrypted creds, prod auth gate, live connectivity & auth-wall detection, immutable audit log, online `VACUUM INTO` backup | `pytest` security tests: `Host`/`Origin`/CSRF, `compare_digest`, IPv4-mapped/NAT64/6to4/Teredo/octal/hex/metadata SSRF + DNS rebinding, `PinnedIPTransport` SNI/Host, Vault AAD/single-blob/cross-project fail, `prod` CHECK + `<=7d` expiry via fake `Clock`, `audit_events` trigger + NO cascade + `BEGIN IMMEDIATE` chain, `MockReplayProvider` `CASSETTE_MISS` + unknown-model fail-closed, minimal `/api/health`; `uv sync --frozen`, `pip-audit`, `npm ci`, `npm audit` | User registers a real `localhost` fixture app and a LAN/dev URL; invalid/metadata/transition-IP URLs hard-blocked; creds encrypted (single blob, zero plaintext in DB/logs); `pytest`, `ruff`, `mypy`, `pip-audit`, `npm audit`, & offline evals green |
| **Phase 2** | **Intelligent Application Exploration** | `PlaywrightEnginePool` (`playwright.async_api` Chromium, scrubbed `env`, Windows `taskkill /T /F` tree kill), `ContextFactory` (`service_workers="block"`, `accept_downloads=False`, auto-dismiss dialogs, max 2 pages, encrypted sessions in `data/sessions/`), `egress_proxy.py` wired + `RouteInterceptor` (`route_web_socket`, popup hook, manual redirects, no downgrade), `DomA11yExtractor` (hidden-CSS strip, random-nonce `<untrusted_app_data_<hex16>>` fencing incl. headers/TLS/SVG/meta), `DataSanitizer` (multi-encoding scrub), `EvidenceCapturer` (magic-byte artifact serving, disk quota), `app_exploration` agent, Knowledge Map tables, SSE hub + Live Crawl view | Autonomous crawling (menus, forms, buttons, inputs, tables, login/register, APIs), date/ID/UUID/pagination/hash URL clustering + volatile DOM clock strip, crawl & HTTP-request caps, auth-wall pause/resume, persisted Application Knowledge Map | Crawl tests against 2 non-uniform local fixture apps (SPA + multi-page) + prompt-injection fixture; hidden DOM stripping eval; proxy DNS-rebinding & popup/WS block tests; artifact magic-byte/CSP test; crawl budget cap stop test | Explores fixture apps without assuming uniform workflows, persists Knowledge Map, pauses cleanly when login required, strips hidden DOM injections & emits `PROMPT_INJECTION_DETECTED`, blocks downloads/SWs/unproxied WebRTC, respects caps |
| **Phase 3** | **Application Understanding & Module Identification** | Module & workflow inference pipeline (`modules`, `workflows`, `traceability_links`), `missing_validation_hints` extraction, cross-session snapshot foundations, Project Dashboard Module & Workflow Explorer UI | Semantic business understanding, module boundaries, risk scoring, workflow graph visualization, missing validation discovery | Eval dataset testing module/workflow accuracy across 2 distinct app domains (e.g. e-commerce vs CRUD admin) | Generates accurate, persisted `modules` & `workflows` linked to real `page_nodes`; zero raw secrets or unescaped target HTML rendered in UI |
| **Phase 4** | **AI Test Planning** | `test_planning` agent, `test_plans` model/repo/routes, 12-capability strategy matrix logic (dynamically toggles `api`/`database`/`cross_browser`), Project Test Plan UI view | Risk-based dynamic test strategy covering applicable **12 testing capabilities**, browser matrix selection, assumptions & coverage goals | Contract tests for Pydantic validation; eval verifying `database` excluded w/ rationale when no DB configured and `prod` restricts mutating capabilities | Produces persisted, valid `test_plans` grounded in real Knowledge Map IDs (no hallucinated modules) |
| **Phase 5** | **Test Scenario & Test Case Generation** | `test_case_generation` agent, `test_cases` (all **12 fields**), `test_approvals` (`CHECK` non-agent reviewer + version match), canonical `dedup_hash` (+ optional fuzzy `duplicate_candidate` flag), batch generator (`<=15/batch`), Test Case Review/Edit/Approve/Reject UI console | Functional, positive, negative, boundary, UI, API, integration, exploratory, usability generation; deduplication; mandatory human review gate | Dedup hash unit tests; security test proving Agent 4 **cannot** self-approve (reviewer `CHECK`) & edited case invalidates approval (`STALE_TEST_APPROVAL`); eval grading 12-field completeness | Generates deduplicated 12-field cases tied to real modules/workflows; unapproved or stale-approved cases rejected by execution API; human can edit/approve/reject in UI |
| **Phase 6** | **Autonomous Test Execution** | `test_execution` agent (**11-step loop**), unified `ActionSafetyGate` (click/Space/Enter/onchange/auto-save/API; expanded payment/email/SMS/webhook blocklist + default-deny 3rd-party egress), `browser_*` + hardened `browser_fill_credential` (`login_url`, POST/HTTPS/form-action, `mask`) + SHA-256-pinned `browser_upload_test_file`, `assert_*` engine, `httpx` API tools, opt-in `sql_ast_guard.py` (`sqlglot`) + `sqlite_ro_worker.py` (`multiprocessing` spawn w/ scrubbed env) / RO PG-MySQL connectors, Firefox/WebKit on-demand, bound atomic `approval_requests` HITL modal, full **Live Execution Dashboard** (SSE cookie auth + screenshots + Pause/Resume/Cancel + crash recovery) | Real browser autonomous execution (Functional, UI, Positive, Negative, Boundary, API, opt-in DB, Integration, Exploratory, Cross-Browser, Usability) with hard safety & live streaming | `ASSERTION_REQUIRED_FOR_PASS` test (`assertion_count >= 1 and passed == count`); unified gate + prod side-effect GET / WS / login-POST cap + expired-auth Step 7 tests; payload-bound atomic approval replay test; `trace_zip` off during auth; `sqlglot` AST/CTE-DML/junction/V-TRON-path/subprocess-kill tests; SSE cookie reconnect test; cross-browser smoke test | Executes approved cases end-to-end across real Chromium (and Firefox/WebKit when enabled); streams live screenshots/logs via SSE; never marks `PASS` without all assertions passing; pauses cleanly on destructive/prod gates |
| **Phase 7** | **Bug Detection & Management** | `bug_detection` agent, Orchestrator-dispatched bounded `N=2` reproduction replay, `bug_reports` (all **17 fields**), `bug_status_history`, **6-class failure taxonomy** enforcement, `confirmed` vs `suspected` separation (`reproduced_intermittent` stays `suspected`; human override audited), bug dedup, Bug Tracker & Triage UI | Evidence-backed defect discovery, auto-severity/priority scoring, confirmed vs suspected triage, full bug lifecycle management | Taxonomy eval suite (6/6 failure classes against injected faults); `EVIDENCE_REQUIRED_FOR_BUG` & `REPRO_REQUIRED_FOR_CONFIRMED` tests; `reproduced_intermittent` stays `suspected` test | Detects seeded defects on buggy fixture app with screenshots + logs + repro status; avoids false bugs on `environment_failure`/`auth_failure`/`expected_behavior`; UI filters Confirmed vs Suspected cleanly |
| **Phase 8** | **Regression Testing** | `regression_testing` agent, `diff_findings` snapshot diff engine, `regression_suites`, `regression_suite_cases`, exact `flaky_case_ids` formula (`M=5` non-infra runs or `flaky_hint`), fixed-defect revalidation flow (`fixed_pending_retest -> verified_fixed | reopened`), Regression & Diff Dashboard UI | New/changed UI & API feature detection, change-impact regression suite selection, flaky tracking, fix revalidation | Golden diff test comparing fixture app v1 vs v2; flaky threshold unit test; bug retest transition integration tests | Detects real changes between v1 and v2 fixture app, builds targeted regression suite, computes flaky cases deterministically, re-runs fixed bug and transitions status strictly based on replay result |
| **Phase 9** | **Reporting & Analytics** | `reporting` agent, `report_builder` (**17 sections** + SQL reconciliation `metrics_source_verified` + deterministic Python verdict/score capping open `Critical` `confirmed` -> `blocked`), `html_template` (escaped + SVG XML-escaped + untrusted links stripped), hardened `pdf_exporter` (synthetic `route()` HTTP CSP Chromium `page.pdf()`, `offline=True`, `java_script_enabled=False`, page/byte caps), hardened `xlsx_exporter` (`openpyxl` `data_type='s'`, trimmed Unicode/control + `|` neutralization, 32,760 cap, `ILLEGAL_CHARACTERS_RE`, Windows reserved names, RFC 5987), Reports Dashboard & downloads | Full **17-section Report**, downloadable **PDF** and **Excel (`.xlsx`)**, deterministic quality verdict & recommendations, full traceability & checksum appendix | Security tests for XSS/SVG/link stripping, PDF SSRF block + page/byte cap, and Unicode-whitespace/`=CMD`/`|` formula neutralization + reserved filenames in `openpyxl`; SQL `metrics_source_verified` integrity test; Critical-bug blocks `ready` test | Exports valid, readable, styled PDF and 8-sheet `.xlsx` containing all 17 sections / 12 case fields / 17 bug fields; malicious target strings safely escaped; counts reconcile 100% with SQL |
| **Phase 10** | **Multi-Project Management & Developer Collaboration** | Cross-project comparison dashboard (`/compare`), composite-FK + IDOR + `realpath`/junction + Zip Slip + Vault cross-decrypt pen-test suite, retention/pruning scheduler, session reopen/clone flows, cancel-before-delete flow, `vcs_webhook_configs` single-blob encrypted seam + HMAC-SHA256 `hmac.compare_digest` + replay window (`<=300s`) + SSRF HTTPS-only delivery (disabled by default), final `agent-ship-review` (QA + Security + Ops) | Polished multi-project isolation, project comparison, long-term collaboration history, CI/VCS integration seam, production-hardened local release | Cross-project composite-FK/IDOR/realpath/Zip-Slip/Vault-AAD security tests; webhook HMAC/replay/SSRF tests; full multi-project smoke test; `evals/` CI regression baseline check; `audit/verify` + `audit/anchor` check | Zero cross-project data/credential/artifact leaks under adversarial tests; full project comparison working; `agent-ship-review` passes with documented sign-off |

---

## 8. Cross-Role Handoff Summary (Post Security Re-Check)

After `security-safety-reviewer` re-checks the Option B Python translations:

- **`prompt-behavior-engineer`:** Author `backend/prompts/v1/_shared-safety-preamble.md` and `project-analysis.md` (then subsequent agent prompts ahead of each phase).
- **`agent-ops-engineer`:** Author `.env.example`, `.gitignore`, `docs/runbook.md` (incl. `VTRON_MASTER_KEY` Windows setup, `icacls` `data/` ACLs, WebKit WebRTC caveat, kill switch, `VACUUM INTO` backup/rollback, audit anchor export), and CI gate scripts (`uv sync --frozen`, `pip-audit`, `ruff`, `mypy`, `pytest`, `npm ci`, `npm audit`, `vitest`).
- **`tools-integration-engineer`:** Scaffold `backend/` (`uv`, Python 3.13, FastAPI, SQLAlchemy 2.x/Alembic) and `frontend/` (React 19/Vite/TS/Tailwind, `openapi-typescript`) Phase 1 deliverables.
- **`eval-qa-engineer`:** Create Phase 1 offline golden dataset & local target fixture web app in `evals/` wired to strict fail-on-miss `MockReplayProvider`.
