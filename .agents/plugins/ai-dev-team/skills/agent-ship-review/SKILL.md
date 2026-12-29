---
name: agent-ship-review
description: Coordinates a pre-release readiness review across eval-qa-engineer, security-safety-reviewer, and agent-ops-engineer before shipping an Agent V-TRON milestone. Use when preparing a release, completing a major feature, or asking if the agent is ready to ship.
---

# Agent Ship Review

Run this structured gate before declaring an Agent V-TRON milestone ready for users.

## Steps

1. **Confirm scope & diff**
   - Gather the exact files, prompt versions, tool schemas, and ADR decisions included in the milestone.

2. **Fan out parallel specialist reviews**
   - **`eval-qa-engineer`**: Execute unit/contract tests and offline evals (plus live evals if authorized and budgeted). Report pass/fail table, baseline diff, step/token/latency metrics, and verdict.
   - **`security-safety-reviewer`** *(read-only)*: Audit prompt/indirect injection paths, tool validation, secret hygiene, runtime approval gates, and loop/cost caps. Return prioritized findings table and verdict.
   - **`agent-ops-engineer`**: Verify structured tracing/redaction, `.env.example` completeness, CI gates, fail-fast config validation, kill switch, and rollback steps in `docs/runbook.md`.

3. **Synthesize the release gate**
   - Combine findings into a single summary:
     - Gate status: `GO` | `GO WITH CONDITIONS` | `NO-GO`
     - Blocking items (any `Critical`/`High` security finding, failing core test/eval, or missing runtime cap/confirmation gate)
     - Non-blocking follow-ups with assigned owner role
     - Commands run and verification artifacts

4. **Resolve blockers before shipping**
   - Route fixes to `tools-integration-engineer`, `prompt-behavior-engineer`, or `agent-ops-engineer`, then re-run only the affected checks to confirm closure.

## Verification

- Every blocking verdict is either resolved with fresh verification output or explicitly accepted by the user with documented risk.
- No live secrets exist in source, fixtures, docs, or logs.
