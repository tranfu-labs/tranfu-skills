---
id: PM-20261231-hidden-selector-onchange-semantic-split
domain: async-resilience
severity: P2
scope: universal
stack_tags: []
status: active
cluster: callback-semantic-isolation
one_liner: "Treating background refresh onChange callbacks from a hidden or composite selector unconditionally as a user selection switch silently cancels pending submits and invalidates manual refreshes; classify value_only vs selection_switched vs metadata_changed explicitly."
file_globs: []
diff_patterns:
  - "display:\\s*['\\\"]none['\\\"]|onChange.*cancelPending|classify.*Change|balance_only|value_only"
keywords:
  - "hidden selector"
  - "display none"
  - "composite onChange"
  - "background refresh"
  - "balance_only"
  - "metadata_changed"
  - "selection_switched"
  - "silent cancel"
  - "隐藏选择器"
  - "同对象回调"
  - "语义三分"
l1_check: "Unit tests verifying background same-item refresh triggers 0 submit cancellations and 0 refresh-seq bumps, while real selection/metadata changes cancel with explicit re-confirm notice"
created_at: "2026-12-31"
---

# PM-20261231 · Hidden Composite Selector `onChange` Conflates Background Refresh with Selection Switch

- **Severity**: P2 | **Domain**: `async-resilience` | **Scope**: `universal`
- **Trigger**: Step 1 of a multi-step flow is hidden via CSS (`display: none`) rather than unmounted. While the user is on Step 2 waiting for an async submit precheck or manual list refresh, a background data refresh inside Step 1's composite selector fires `onChange(updatedItem)`. The parent treats every `onChange` as a switch and silently cancels the pending submit or bumps the manual refresh sequence, discarding the user's fresh results.
- **Root Cause**:
  1. Composite selector components emit `onChange` for both genuine user re-selection / metadata mutation AND routine background status/balance refreshes of the exact same selected item.
  2. Parent concurrency guards lump all `onChange` events into one destructive "reset & cancel" branch without checking whether item identity or execution-critical metadata actually changed.
  3. Merging updated objects naively can also carry stale secondary fields (e.g. old type/program flags) when metadata explicitly changes.
- **Fix Pattern**:
  1. Extract a pure classifier separating `onChange` into three explicit kinds: `value_only` (same item ID and identical critical metadata), `selection_switched` (different item ID), and `metadata_changed` (same ID but conflicting precision/type/config metadata, or unknown metadata becoming resolved mid-submit).
  2. On `value_only`, merge display fields while preserving immutable metadata—**never** cancel pending submits or bump manual refresh sequences.
  3. On `selection_switched` or `metadata_changed`, cancel pending submits, bump refresh sequences, and show an explicit user-facing re-confirmation notice instead of failing silently; avoid carrying over stale fields when critical metadata explicitly changes.
- **Automated Gate**: Unit tests asserting 0 cancellations and 0 refresh-seq invalidations on `value_only` background callbacks, plus cancellation + explicit re-confirm toast on `selection_switched` and `metadata_changed`.
