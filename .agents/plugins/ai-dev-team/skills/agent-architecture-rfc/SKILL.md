---
name: agent-architecture-rfc
description: Runs the Phase 0/1 Architecture RFC for Agent V-TRON to lock scope, persona, tool inventory, memory strategy, safety boundaries, and a stack ADR before coding begins. Use when starting the agent design, selecting a tech stack, or making a major architectural change.
---

# Agent Architecture RFC

Use this workflow to produce an approved architecture baseline before scaffolding production code.

## Steps

1. **Gather core constraints (ask the user if unknown)**
   - Primary user tasks and explicit non-goals (3–5 concrete examples of what Agent V-TRON *must* do and *must not* do in v1).
   - Target interface/surface (CLI, API/service, desktop/web UI, headless automation, etc.).
   - Preferred language/ecosystem, model provider(s), budget/latency expectations, and where the agent will run (local vs cloud).
   - Risk tolerance and which actions require human approval.

2. **Delegate design & stack evaluation to `agent-architect`**
   - Create `docs/adr/0001-stack-and-runtime.md` comparing 2–3 realistic options (e.g., Python + SDK, TypeScript + SDK, minimal loop vs orchestration framework) with Context, Options, Decision, Consequences, and Revisit Trigger.
   - Create `docs/architecture.md` covering:
     - System diagram (input → loop → planner/model → tool router → memory/state → output).
     - Agent loop type and hard stop conditions (max steps, tool calls, timeouts, cost cap).
     - Short-term context budgeting and long-term memory strategy.
     - Initial v1 tool inventory with side-effect classification (`read-only`, `reversible-write`, `irreversible/external`).
     - Failure modes and recovery paths.

3. **Early security & eval check (in parallel)**
   - Ask `security-safety-reviewer` to review the proposed tool boundaries, trust boundaries, and confirmation gates in `docs/architecture.md`.
   - Ask `eval-qa-engineer` to draft 10–15 initial acceptance scenarios (including failure and prompt-injection cases) before writing implementation code.

4. **Confirm with the user**
   - Present the ADR recommendation, open questions, and v1 milestone breakdown.
   - Only after the user approves the stack and scope, hand implementation tickets to `tools-integration-engineer`, `prompt-behavior-engineer`, and `agent-ops-engineer`.

## Verification

- `docs/adr/0001-stack-and-runtime.md` and `docs/architecture.md` exist with no unresolved placeholders in critical decisions (or open questions explicitly flagged for user sign-off).
- Every v1 tool has a side-effect class and approval-gate decision.
