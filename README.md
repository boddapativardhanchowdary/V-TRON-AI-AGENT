# Agent V-TRON — Autonomous AI SDET Platform

**Agent V-TRON** is a local-first **Autonomous AI SDET Platform** (Python 3.13 + FastAPI + Playwright + SQLAlchemy/SQLite + `google-genai` + React 19 / Vite / TypeScript / Tailwind CSS) that analyzes web applications by URL, maps modules and workflows, plans test strategies across 12 capabilities, generates deduplicated 12-field test cases behind a human approval gate, executes tests autonomously in a sandboxed browser, detects and reproduces 17-field defects, tracks regressions/diffs, and exports hardened **17-section PDF & 8-sheet Excel (`.xlsx`) reports**.

All **10 Phases** are implemented and verified offline with zero Docker required.

## Quick Start (Local Windows / PowerShell)

1. **Configure environment (first time):**
   ```powershell
   Copy-Item .env.example .env
   cd "d:\Agent V-TRON\backend"
   uv sync --frozen
   uv run python -m vtron.cli init-key   # writes CSPRNG VTRON_MASTER_KEY to .env
   ```
   *(Optional: install Playwright's bundled Chromium with `uv run playwright install chromium`. If omitted, V-TRON automatically uses system headless Google Chrome or Microsoft Edge in ephemeral isolated contexts without touching your personal profile; override via `VTRON_BROWSER_CHANNEL`.)*

2. **Start Backend API (`http://127.0.0.1:8000`):**
   ```powershell
   cd "d:\Agent V-TRON\backend"
   uv run python -m vtron.cli serve
   ```
   On first boot, if `VTRON_ADMIN_TOKEN` is unset, a CSPRNG token is saved to `data\.admin_token`. See [docs/runbook.md](./docs/runbook.md) for NTFS `icacls` lockdown, backups (`VACUUM INTO`), kill-switch reset, and live Gemini setup.

3. **Start Frontend Dashboard (`http://127.0.0.1:5173`):**
   ```powershell
   cd "d:\Agent V-TRON\frontend"
   npm ci
   npm run dev
   ```
   Open `http://127.0.0.1:5173` and sign in using the token from `.env` or `data\.admin_token`.

## Implemented Platform Capabilities (Phases 1–10)

| Phase | Module | Highlights |
| :--- | :--- | :--- |
| 1 | Project Registration & URL Analysis | Multi-project isolation, URL/SSRF guard, AES-256-GCM single-blob Vault, `prod` read-only + 7d expiry gate, pinned `httpx`, auth-wall detection, immutable hash-chained `audit_events` |
| 2 | Intelligent Application Exploration | Sandboxed Playwright BFS crawler, `egress_proxy.py`, `getComputedStyle()` hidden-CSS/injection stripping, URL clustering, live SSE stream, `paused_auth` resume, Knowledge Map |
| 3 | Application Understanding | Domain-agnostic `modules`, `workflows`, `missing_validation_hints`, `traceability_links` |
| 4 | AI Test Planning | Risk-based strategy covering all 12 testing capabilities (`database` excluded without RO DB; mutating tests blocked on `prod`) |
| 5 | Test Case Generation | Deduplicated 12-field cases (`dedup_hash` + Jaccard flag), mandatory human review/edit/approve/reject gate (`STALE_TEST_APPROVAL` on edit) |
| 6 | Autonomous Test Execution | Bounded 11-step loop, unified `ActionSafetyGate`, payload-bound single-use approval tokens, `ASSERTION_REQUIRED_FOR_PASS`, opt-in `sqlglot` + isolated `-I` SQLite RO worker |
| 7 | Bug Detection & Management | 6-class taxonomy, 17-field defects, `N=2` repro replay (`reproduced_intermittent` stays `suspected`), human override audit, automated fix retest |
| 8 | Regression Testing | Knowledge Map diff engine (8 change types), exact `M=5` non-infra `flaky_case_ids`, diff-impact suites |
| 9 | Reporting & Analytics | 17-section SQL-reconciled report (`metrics_source_verified`), deterministic score/verdict (`Critical` confirmed -> `blocked`), CSP/no-network PDF & formula-neutralized 8-sheet `.xlsx` |
| 10 | Multi-Project & Collaboration | Project comparison (`/compare`), traceability graph, `VACUUM INTO` online backups, artifact retention pruning, HMAC/SSRF-guarded webhook seam, end-to-end Orchestrator pipeline |

## Key Documentation & Offline Verification

- **Architecture & ADR:** [docs/adr/0001-stack-and-runtime.md](./docs/adr/0001-stack-and-runtime.md) · [docs/architecture.md](./docs/architecture.md) · [docs/functional-modules.md](./docs/functional-modules.md)
- **Operations Runbook:** [docs/runbook.md](./docs/runbook.md)
- **Evaluation Harness:** [evals/README.md](./evals/README.md) · [evals/run_evals.py](./evals/run_evals.py) · [evals/fixtures/synthetic_app.py](./evals/fixtures/synthetic_app.py)
- **Offline CI Gate:** [.github/workflows/ci.yml](./.github/workflows/ci.yml) (`mock_replay`, zero API keys required)

```powershell
# Backend checks & offline evals
cd "d:\Agent V-TRON\backend"
uv run ruff check .; uv run mypy src; uv run pytest -q; uv run pip-audit
uv run python ../evals/run_evals.py --mode offline

# Frontend checks
cd "d:\Agent V-TRON\frontend"
npx tsc --noEmit; npx vitest run; npm run build; npm audit --audit-level=high
```

## AI Engineering Dev Team Plugin

This workspace includes the persistent Antigravity plugin at [`.agents/plugins/ai-dev-team/`](./.agents/plugins/ai-dev-team/) (`agent-architect`, `prompt-behavior-engineer`, `tools-integration-engineer`, `eval-qa-engineer`, `security-safety-reviewer`, and `agent-ops-engineer`).
