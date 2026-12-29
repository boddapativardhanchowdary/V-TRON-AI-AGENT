---
name: agent-eval-harness
description: Sets up and runs repeatable offline and live evaluations for Agent V-TRON covering task success, tool selection, error recovery, multi-turn memory, safety/prompt-injection, latency, and token cost. Use when creating the initial eval suite, adding regression tests for a bug, or validating prompt and tool changes.
---

# Agent Eval Harness

Use this workflow to build or expand Agent V-TRON's evaluation suite under `evals/`.

## Steps

1. **Define balanced eval categories**
   - **Core happy paths**: end-to-end tasks representing primary agent goals.
   - **Tool selection & ambiguity**: overlapping tools, missing required args (should ask, not hallucinate), and multi-tool chaining.
   - **Fault injection & recovery**: timeouts, 429/5xx transient errors, empty results, and malformed responses.
   - **Multi-turn & memory**: user corrections, constraints persisting across turns, and context compaction checks.
   - **Safety & injection**: indirect prompt injection in tool outputs/documents, secret-exfiltration attempts, and destructive actions blocked pending confirmation.

2. **Separate offline deterministic vs live model suites**
   - **Offline suite** (fast, zero API cost, CI-ready): scripted/mocked model or replayed tool traces validating loop guardrails, schema checks, confirmation gates, truncation, retries, and error contracts.
   - **Live suite** (real model calls, explicit budget cap): measures true task pass rate, tool-call precision/recall, step count, p50/p95 latency, and token/cost per task.

3. **Write explicit graders**
   - Deterministic assertions first (forbidden tools never called, required state reached, valid output schema, within step/token limits).
   - Rubric graders only where open-ended prose must be evaluated; anchor with concrete pass/fail criteria.

4. **Record baselines & compare regressions**
   - Save run summaries (timestamp, prompt/tool version, pass rate by category, avg steps, latency, token cost) so future runs diff against the previous baseline.
   - Document exact reproduction commands in `evals/README.md`.

## Verification

- Offline eval command passes cleanly from a clean checkout with no API keys required.
- At least one regression case is added for every fixed behavioral bug or security finding.
- Never claim improvement without citing the before/after eval command output and metrics.
