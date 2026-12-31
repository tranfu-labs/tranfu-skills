---
id: PM-20261231-async-precheck-lock-snapshot-and-back-cancel
domain: async-resilience
severity: P1
scope: universal
stack_tags: []
status: active
cluster: submit-lock-snapshot
one_liner: "Placing async pre-submit checks before acquiring a synchronous Symbol lock, mutating live form/list refs during precheck or multi-batch runs, or leaving pending submits uncancelled on Back/step-switch causes duplicate executions, altered submit amounts, and unintended step jumps."
file_globs: []
diff_patterns:
  - "validateFields\\(|sendLockTokenRef|captureSendSnapshot|cancelPendingSend|isPreparingSend"
keywords:
  - "async precheck"
  - "duplicate submit"
  - "Symbol lock"
  - "submit snapshot"
  - "batch scope"
  - "back cancel"
  - "Form disabled"
  - "live ref"
  - "multi-step form"
  - "异步前置校验"
  - "提交快照"
  - "返回取消"
l1_check: "Unit tests for rapid double-click during slow async precheck (starts strictly once), mid-precheck form edit/Back cancel, and post-submit batch list mutation isolation"
created_at: "2026-12-31"
---

# PM-20261231 · Async Precheck Lock Gap, Unfrozen Submission Snapshot & Uncancelled Back Navigation

- **Severity**: P1 | **Domain**: `async-resilience` | **Scope**: `universal`
- **Trigger**:
  1. Inserting an async precheck (e.g. form validation or remote parameter verification) before flipping `isRunningRef.current = true` lets rapid double-clicks spawn two concurrent execution queues.
  2. During a slow async precheck or multi-batch execution (e.g. batch 1 of 2), editable form fields, refresh buttons, or re-import buttons remain active while execution loops read live `itemsRef.current`, silently altering confirmed amounts or expanding execution scope to newly arrived items.
  3. Clicking "Back" to an earlier wizard step while an async precheck is pending fails to invalidate the submit token; when the precheck later resolves, it forces the UI forward and triggers unintended submission (or surfaces stale error toasts).
- **Root Cause**:
  1. Lock acquisition happens after the first `await` instead of synchronously on click, and only the Submit button is disabled rather than freezing the confirmation form and mutable list entrypoints.
  2. Execution queues read shared mutable refs instead of a deep-cloned immutable snapshot captured at confirmation time, and `useEffect`-synced refs lag by one frame behind immediate clicks.
  3. Step navigation ("Back") and unmount do not invalidate the in-flight precheck token.
- **Fix Pattern**:
  1. Acquire a unique `Symbol` lock synchronously **before the very first `await`** (including `validateFields()`), release it in `finally` only if the token still matches, and hand off atomically to the running-task lock.
  2. Deep-clone an immutable submission snapshot (rows, nested objects, mode, fee/config, and per-item refresh sequence) immediately upon locking; keep refs updated synchronously on edits (`updateItemsSynced`) and key rows by stable `record.key` rather than array index.
  3. Freeze confirmation controls in both UI (`<Form disabled>`, table action `disabled`) and handler/ref guards during `isPreparing || isRunning`, while keeping "Back" / step-switch / unmount wired to invalidate the pending token so late resolutions/rejections exit silently.
  4. In multi-batch execution, verify each item's snapshot and refresh sequence before running and skip drifted items instead of silently widening confirmed scope.
- **Automated Gate**: Real-component integration tests covering slow-precheck double-click (1 run), Back-during-precheck (0 runs, 0 stale toast), edit-then-immediate-submit snapshot fidelity, and post-submit batch list mutation skip.
