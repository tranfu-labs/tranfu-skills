---
id: PM-20261229-single-flight-follower-abort-race
domain: async-resilience
severity: P1
scope: universal
stack_tags: []
status: active
cluster: single-flight-abort-isolation
one_liner: "Awaiting a shared single-flight Promise without racing the follower's AbortSignal or checking signal.aborted after await lets cancelled followers receive the leader's result and execute stale cache writes or callbacks."
file_globs: []
diff_patterns:
  - "inFlight[A-Za-z0-9_]*\\.get\\(|awaitWithAbortSignal|signal\\?\\.aborted|onMetaUpdated"
keywords:
  - "single-flight"
  - "inFlight"
  - "AbortSignal"
  - "aborted"
  - "follower"
  - "onMetaUpdated"
  - "upsertMeta"
  - "dedupe promise"
l1_check: "Dual single-flight abort unit tests (leader succeeds + follower aborts mid-flight: immediate detach, 0 cache write, 0 callback)"
created_at: "2026-12-29"
---

# PM-20261229 · Single-Flight Follower Abort Race & Post-Await Side-Effect Leakage

- **Severity**: P1 | **Domain**: `async-resilience` | **Scope**: `universal`
- **Trigger**: Two concurrent callers share an in-flight deduplicated Promise (single-flight map such as `inFlightUriFetches` / `inFlightByKey`). The leader continues and succeeds while a follower cancels mid-flight (e.g., account switch, component unmount, or newer refresh). Or a custom transport ignores `AbortSignal` and resolves after cancellation.
- **Root Cause**:
  1. Reusing an existing single-flight Promise via bare `await existing` does not race the follower's own `AbortSignal`; when the leader succeeds, the already-cancelled follower still receives the shared resolved value (and hangs until the leader settles).
  2. Callers omit an immediate post-`await` `if (signal?.aborted) return;` guard before executing side effects (`upsertMeta`, cache writes, callback hooks such as `onMetaUpdated`, retry backoff timestamps, or persistence scheduling).
  3. Existing tests often only test "leader aborts while follower stays active" and miss the dual case "leader succeeds while follower aborts mid-flight".
- **Fix Pattern**:
  1. Race every shared single-flight `await` against the caller's own `AbortSignal` using a listener-cleaning `awaitWithAbortSignal(promise, signal, onAbort)` helper that removes its `abort` listener on settlement and checks `signal.aborted` inside `.then()` for same-tick races.
  2. Immediately check `if (signal?.aborted) return;` after every async boundary (`single-flight`, RPC, off-chain fetch) before mutating shared caches, triggering callbacks, recording backoff/errors, or scheduling persistence.
  3. Always lock the dual regression matrix in unit tests: (a) leader aborts + active follower recovers cleanly; (b) leader succeeds + follower aborts mid-flight -> follower detaches BEFORE leader resolves, returns null/unchanged, performs 0 cache writes / 0 callback invocations, and leader still succeeds; (c) late-resolving transport ignoring `AbortSignal` performs 0 cache writes.
- **Automated Gate**: Unit tests asserting immediate follower detachment before leader release, 0 `upsert` / callback invocations for the cancelled follower, intact leader completion, and 0 cache pollution on ignored-signal late resolution.
