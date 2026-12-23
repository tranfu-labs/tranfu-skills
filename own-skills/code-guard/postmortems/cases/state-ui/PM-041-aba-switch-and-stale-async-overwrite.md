---
id: PM-041-aba-switch-and-stale-async-overwrite
domain: state-ui
severity: P0
scope: universal
stack_tags: []
status: active
cluster: async-stale-race
one_liner: "Comparing only target/parameter values misses A->B->A switches and re-imports, letting stale previews, authorizations, account queries, or background backfills overwrite newer state or pair old totals with new units/decimals."
file_globs: []
diff_patterns:
  - "activeAccount|selectedAsset|stale|generation|requestId|backfill|decimals\\s*\\?\\?"
keywords:
  - "ABA"
  - "stale response"
  - "account switch"
  - "swap quote"
  - "re-import"
  - "generation"
  - "epoch"
  - "backfill overwrite"
  - "unit mismatch"
  - "decimals reset"
  - "切换账户"
  - "旧响应覆盖"
l1_check: "Concurrency test covering A->B->A switch, account disconnect/switch, re-import during refresh, and out-of-order background backfill"
created_at: "2026-12-22"
---

# PM-041 · A->B->A Switch, Account Change & Background Backfill Stale Overwrite

- **Severity**: P0 | **Domain**: `state-ui` | **Scope**: `universal`
- **Trigger**: Switching target `A -> B -> A`, switching/disconnecting accounts, re-importing records while a refresh is in flight, or receiving a slow background price backfill after newer data arrived.
- **Root Cause**:
  1. Matching responses solely by parameter/record ID fails across `A -> B -> A` round-trips and full re-imports that reuse IDs; checking only `isMounted` allows previous-account responses to overwrite the new account.
  2. Summaries read units from the current selector while summing stale rows from the previous query; account reset wipes asset metadata (e.g. 8-decimal precision), causing downstream fallback to a hardcoded 6-decimal default.
  3. Permission/status UI renders ambiguous defaults (`false` vs `true`) before the query completes instead of an explicit loading state.
- **Fix Pattern**:
  1. Stamp every async request, preview, authorization, and refresh with a monotonic generation/batch epoch + account/network tuple; re-check at every async boundary (including before signing/error toasts).
  2. Bind query parameters, items, and unit together in one snapshot; hide mismatched summaries; separate immutable asset metadata (decimals) from per-account holdings.
  3. Merge background backfills by record ID + version, filling only still-missing fields without rolling back newer values; distinguish `idle / loading / ready / error` explicitly.
- **Automated Gate**: Controlled-Promise tests verifying `A -> B -> A`, account switch/disconnect, import-then-late-refresh, and non-default precision across zero-holding accounts.
