---
id: PM-039-falsy-zero-drops-valid-updates
domain: state-ui
severity: P0
scope: universal
stack_tags: []
status: active
cluster: state-data-integrity
one_liner: "Using truthiness checks like if (balance) or requiring confirmations > 0 drops legitimate numeric 0 updates (leaving stale positive values on screen) and misclassifies finalized receipts with null confirmations as failures."
file_globs: []
diff_patterns:
  - "\\bif\\s*\\(\\s*!?(?:balance|amount|lamports|confirmations|qty|quantity|count)\\s*\\)|confirmations\\s*>\\s*0"
keywords:
  - "falsy"
  - "zero"
  - "balance"
  - "lamports"
  - "0"
  - "归零"
  - "confirmations"
  - "finalized"
  - "websocket"
  - "subscription"
  - "Number.isFinite"
  - "stale value"
l1_check: "Unit test replaying positive -> 0 -> missing -> negative payloads and finalized receipt with null confirmations"
created_at: "2026-12-22"
---

# PM-039 · Falsy Zero Guard Drops Valid Zero-Balance Updates & Finalized Receipts

- **Severity**: P0 | **Domain**: `state-ui` | **Scope**: `universal`
- **Trigger**: A balance transitions from a positive number to `0` over a WebSocket/subscription channel (or a finalized receipt arrives with `confirmationStatus: 'finalized'`, `err: null`, `confirmations: null`).
- **Root Cause**:
  1. Subscription handlers guard presence with `if (value)` / `if (balance)`, where JavaScript treats numeric `0` identically to `undefined`/`null`, silently skipping the state update and leaving stale positive balances on screen.
  2. Receipt polling requires `confirmations > 0` even when `confirmationStatus === 'finalized'` returns `confirmations: null`, causing succeeded operations to hang until timeout.
- **Fix Pattern**:
  1. Share a single validator across all subscription channels: `typeof v === 'number' && Number.isFinite(v) && v >= 0` (or explicit `v !== null && v !== undefined`).
  2. For receipts, check execution errors first, then check target confirmation level without requiring non-null `confirmations` once finalized.
- **Automated Gate**: Unit tests replaying `5 -> 0 -> missing -> -1` through every subscription parser, plus finalized-with-null-confirmations receipt sequences.
