---
id: PM-040-timeout-treated-as-failure-duplicate-submit
domain: async-resilience
severity: P0
scope: universal
stack_tags: []
status: active
cluster: idempotent-submit-retry
one_liner: "Treating confirmation timeout, polling exhaustion, missing final push, or response-schema parse failure as definitive execution failure causes users or retry loops to re-submit already-executed operations; keep an idempotent ID and query status before retrying."
file_globs: []
diff_patterns:
  - "timeout.*status\\s*[:=]\\s*['\\\"]fail|poll.*exhaust|maxRetries.*fail|confirmationStatus"
keywords:
  - "timeout"
  - "duplicate submit"
  - "idempotent"
  - "receipt"
  - "回执"
  - "超时"
  - "重复提交"
  - "pending"
  - "unknown"
  - "polling exhaustion"
  - "retry loop"
  - "batch recheck"
l1_check: "Unit test simulating receipt timeout, double-click retry, late success, definitive per-item failure, and schema mismatch after server write"
created_at: "2026-12-22"
---

# PM-040 · Timeout / Parse Error Treated as Execution Failure Causes Duplicate Submission

- **Severity**: P0 | **Domain**: `async-resilience` | **Scope**: `universal`
- **Trigger**: Submission already obtained an operation/transaction ID (or succeeded server-side), then confirmation times out, polling hits max attempts, final WebSocket push is dropped, or SDK fails to parse a newer response schema; clicking Retry or letting the loop continue sends a second operation.
- **Root Cause**:
  1. Exception/timeout handlers overwrite `pending` with `failed`, bypassing the "query existing ID first" branch on retry.
  2. Batch retry loops track only `succeeded` IDs and re-send every non-succeeded item—including items that already returned a definitive failure receipt or cancelled status.
  3. Recheck triggers look up records by target object instead of verifying batch ID across UI, cache, and task manager, re-checking newer batches or cancelled items.
- **Fix Pattern**:
  1. Persist a stable idempotency/operation ID before sending; transition timeouts, 429s, dropped pushes, and response-parse errors to `unknown/pending` and poll the original ID (never auto-recreate while pending).
  2. Track per-item terminal states (`pending` / `succeeded` / `failed` / `cancelled`) so definitive failures stop immediately while sibling items continue.
  3. Re-verify batch ID across UI, cache, and manager before any recheck and exclude cancelled items.
- **Automated Gate**: Deterministic tests covering timeout + double-click + late receipt, mixed failed/succeeded batches, dropped final WS push + poll fallback, and server-created + parse-error recovery asserting `send` executes at most once.
