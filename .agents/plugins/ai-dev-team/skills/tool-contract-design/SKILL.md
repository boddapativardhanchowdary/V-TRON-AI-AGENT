---
name: tool-contract-design
description: Guides designing, reviewing, and documenting safe, model-friendly tools for Agent V-TRON. Use whenever adding, modifying, splitting, or auditing an agent tool, MCP integration, or function-calling schema.
---

# Tool Contract Design

Use this workflow before implementing or changing any tool exposed to Agent V-TRON.

## Contract Checklist

For every tool, define:

1. **Purpose & Scope**
   - Single cohesive responsibility (split broad "do everything" tools).
   - Clear verb-noun name (e.g., `search_notes`, `read_file_range`, `create_ticket_draft`).
   - Side-effect class: `read-only` | `reversible-write` | `irreversible/external`.

2. **Model-Facing Description**
   - State *what* it does, *when* to use it vs similar tools, key limitations, and side effects.
   - Avoid vague marketing language or hidden prerequisites.

3. **Strict Input Schema**
   - Typed parameters, explicit enums/bounds/formats, minimal required fields, and clear descriptions with examples where ambiguous.
   - Reject unknown fields and out-of-range values at runtime before executing anything.

4. **Bounded Output Shape**
   - Stable structured fields containing only data the model needs.
   - Explicit truncation limit + continuation hint (e.g., `truncated: true`, `next_cursor`) so one call cannot flood the context window.
   - Redact secrets and sensitive fields before returning to the model or logs.

5. **Recoverable Error Contract**
   - Return structured errors instead of raw stack traces:
     - `error_code` (stable identifier)
     - `message` (concise human/model explanation)
     - `retryable` (boolean)
     - `suggested_next_action` (e.g., narrow query, ask user, retry after delay)

6. **Safety & Execution Controls**
   - Explicit timeout and safe retry policy (only retry idempotent operations on transient errors).
   - Path/URL/command allowlists and canonicalization as applicable.
   - Runtime-enforced human confirmation gate for `irreversible/external` actions.

## Cross-Role Sync

- After changing a schema, update `prompt-behavior-engineer`'s tool guidance if usage expectations change.
- Add unit/contract tests (`tools-integration-engineer`) and at least one tool-selection + error-path eval case (`eval-qa-engineer`).
- Have `security-safety-reviewer` inspect any new filesystem, shell, network, or write-capable tool.
