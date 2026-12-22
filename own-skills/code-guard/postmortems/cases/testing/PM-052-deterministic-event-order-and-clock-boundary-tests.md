---
id: PM-052-deterministic-event-order-and-clock-boundary-tests
domain: testing
severity: P1
scope: universal
stack_tags: []
status: active
cluster: deterministic-testing
one_liner: "Aggregating same-bucket events by arrival/lexical order corrupts OHLC open/close; wall-clock boundary tests flake when two timestamps hit the same millisecond; untyped vi.fn() passes runtime tests while breaking tsc; and page-wide text selectors click wrong nodes outside virtual lists."
file_globs: []
diff_patterns:
  - "Date\\.now\\(\\)|vi\\.fn\\(\\)|getByText\\(|OHLC|open.*close"
keywords:
  - "deterministic order"
  - "same millisecond"
  - "flaky test"
  - "clock boundary"
  - "vi.fn"
  - "tsc test files"
  - "virtual list"
  - "within container"
  - "OHLC"
  - "同一毫秒"
  - "测试类型检查"
l1_check: "Run tsc over test files too; use fixed boundary timestamps (t0-1, t0, t0+1), verified intra-bucket order, and container-scoped DOM queries (within())"
created_at: "2026-12-22"
---

# PM-052 · Non-Deterministic Event Order, Same-Millisecond Flakes, Untyped Mocks & Unscoped DOM Queries

- **Severity**: P1 | **Domain**: `testing` | **Scope**: `universal`
- **Trigger**: Reversed event arrival inside the same time/block bucket flips OHLC open/close; a recovery test flakes whenever `resumeAt` and `newEventAt` fall in the same wall-clock millisecond; `vitest run` passes while `tsc` fails on `vi.fn().mock.calls[0][0]`; or `getByText('TokenA')` clicks a duplicate label outside a virtualized result list.
- **Root Cause**:
  1. Aggregators trust arrival order or lexical ID instead of verified intra-bucket execution order.
  2. Tests call real `Date.now()` twice under a `<= resumeAt` ignore rule, causing intermittent same-ms equality.
  3. Bare `vi.fn()` infers an empty parameter tuple (`[]`) that `vitest` skips checking at runtime unless `tsc` also checks test files; global `screen.getByText` matches non-interactive duplicates outside the target list.
- **Fix Pattern**:
  1. Sort same-bucket events strictly by verifiable intra-block/sequence index (omit/mark ambiguous buckets instead of guessing lexically).
  2. Inject fixed timestamps and explicitly test `t0 - 1`, `t0`, and `t0 + 1` instead of adding `sleep()` or retries.
  3. Type mocks with real signatures (`vi.fn<Fn>()`) and include test files in typecheck; scope DOM queries with `within(listContainer)` and keep a duplicate non-list node in the test fixture.
- **Automated Gate**: Typecheck covering `*.test.ts(x)` + deterministic reverse-order, fixed-clock boundary, and `within()` scoped selection tests.
