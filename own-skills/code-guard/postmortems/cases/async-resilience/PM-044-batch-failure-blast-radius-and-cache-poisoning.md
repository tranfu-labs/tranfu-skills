---
id: PM-044-batch-failure-blast-radius-and-cache-poisoning
domain: async-resilience
severity: P0
scope: universal
stack_tags: []
status: active
cluster: resilience-isolation
one_liner: "Escalating a single-endpoint 429/403 to global circuit-breaking, blocking whole-batch snapshots on one slow item, dropping sibling successes, caching empty results when all calls failed, or reporting 0-success batches as 'partial success' amplifies localized faults into outages."
file_globs: []
diff_patterns:
  - "circuitBreaker|cooldown|partial.?success|negativeCache|emptyCache|cache\\.set"
keywords:
  - "rate limit"
  - "circuit breaker"
  - "blast radius"
  - "429"
  - "partial success"
  - "empty cache"
  - "negative cache"
  - "single failure"
  - "熔断"
  - "限流"
  - "空缓存"
  - "部分成功"
l1_check: "Fault-injection tests for single-method 429, slow single subscription, partial row failure, all-upstream-500 with skipped optional branch, and 0-success batch summary"
created_at: "2026-12-22"
---

# PM-044 · Localized Failure Blast Radius, Empty-on-Error Cache Poisoning & False Partial Success

- **Severity**: P0 | **Domain**: `async-resilience` | **Scope**: `universal`
- **Trigger**: One stats endpoint gets 429/403 and cools down healthy queries/streams; one slow subscription delays all initial rows; one failed field blocks a sibling balance update; all upstream calls return 500 while an optional branch is skipped, caching an empty success; or an all-failed/cancelled batch displays "Partial success".
- **Root Cause**:
  1. Method-level errors trip a shared provider/connection circuit breaker; batch logic couples "can update cell" with "whole row succeeded".
  2. Aggregators conflate "optional branch skipped" with "executed and returned 0 hits", writing empty responses or missing-image metadata into long-TTL caches without a recovery path.
  3. Batch summary checks `failed < total` or falls through cancellation paths without requiring `0 < succeeded < total`.
- **Fix Pattern**:
  1. Scope cooldowns by supplier + endpoint capability; launch snapshots and subscriptions in parallel and write each succeeded item (including `0`) independently while keeping failed items queued.
  2. Count only actually executed upstream calls; never cache empty results on total failure; give negative/partial-metadata caches short TTL and emit revision events to reset failed image states.
  3. Tally `succeeded`, `failed`, `cancelled`, and `pending` explicitly; report "partial success" ONLY when `0 < succeeded < total` and no cancelled branch falls through to success.
- **Automated Gate**: Fault-injection unit tests covering single-method 429 isolation, skipped-optional + all-500 no-cache assertion, image retry-on-revision, and empty/all-fail/mixed/cancelled batch summaries.
