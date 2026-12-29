# Agent V-TRON AI Dev Team Plugin

Workspace Antigravity plugin bundling a 6-role AI engineering team, always-on coordination rules, and 4 reusable workflow skills for building **Agent V-TRON** (a general-purpose autonomous, tool-using AI agent).

## Specialists (`agents/`)

- `agent-architect` — Tech lead for scope, stack selection (ADRs), agent loop, memory model, and tool boundaries.
- `prompt-behavior-engineer` — System prompts, planning instructions, structured outputs, context budgeting, and multi-turn behavior.
- `tools-integration-engineer` — Agent runtime, tool handlers, JSON schemas, validation, MCP integrations, retries, and storage adapters.
- `eval-qa-engineer` — Golden eval suites, tool-call and trajectory grading, mocks, regression checks, and cost/latency budgets.
- `security-safety-reviewer` — Read-only adversarial auditor for prompt injection, tool abuse, SSRF/path/shell risks, secrets, and approval gates.
- `agent-ops-engineer` — Structured tracing, observability, error taxonomy, config/env hygiene, CI gates, and deployment runbooks.

## Workflow Skills (`skills/`)

- `agent-architecture-rfc` — Kick off Phase 0/1 with an ADR (`docs/adr/0001-stack-and-runtime.md`) and `docs/architecture.md`.
- `tool-contract-design` — Design and verify safe, model-friendly tool schemas and error shapes.
- `agent-eval-harness` — Set up automated behavioral, tool-use, safety, and regression evals.
- `agent-ship-review` — Run a multi-role readiness gate before releasing a milestone.

## Rules (`rules/AGENTS.md`)

Always-on team standards covering delegation flow, stack-agnostic decisions until ADR-0001 is approved, bounded autonomy, least-privilege tooling, and eval-driven iteration.
