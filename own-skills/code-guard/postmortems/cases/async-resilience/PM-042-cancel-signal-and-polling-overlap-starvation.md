---
id: PM-042-cancel-signal-and-polling-overlap-starvation
domain: async-resilience
severity: P1
scope: universal
stack_tags: []
status: active
cluster: async-cancel-poll
one_liner: "Checking cancel flags only before preflight lets stopped tasks still fire; fixed-interval polling shorter than response latency self-cancels every response; forEach(sleep(N)) bursts requests together; and pause/resume without lock-recheck reuses expired preparations."
file_globs: []
diff_patterns:
  - "AbortController|AbortSignal|setInterval|forEach\\s*\\(\\s*async|resume.*prepare|queueTimeout"
keywords:
  - "AbortController"
  - "cancel"
  - "preflight"
  - "polling overlap"
  - "starvation"
  - "forEach sleep"
  - "burst"
  - "rate limit queue"
  - "pause resume"
  - "轮询间隔"
  - "取消信号"
l1_check: "Fake-timer tests for cancel-during-preflight, slow poll (> interval), concurrency/spacing queue, and long pause/resume under lock"
created_at: "2026-12-22"
---

# PM-042 · Missed Cancel Signal, Overlapping Poll Starvation, Burst Sleep & Stale Resume

- **Severity**: P1 | **Domain**: `async-resilience` | **Scope**: `universal`
- **Trigger**: Stopping a task during preflight still sends afterward; 5s polling against a 6s API yields 0 UI updates; `items.forEach(async () => { await sleep(150); fetch(); })` bursts all requests at 150ms; local rate-limit queues expire tasks before they even acquire a slot; or resuming a paused job reuses stale prepared payloads.
- **Root Cause**:
  1. Cancellation state is checked only once before `await preflight()`, and secondary send/retry branches omit `AbortSignal`.
  2. `setInterval` starts the next request and bumps `seqId` before the prior slower response arrives, invalidating every in-flight response.
  3. Synchronous `.forEach` starts all timers simultaneously, shifting rather than spacing the burst; queue wait time shares the same timeout budget as upstream HTTP execution.
  4. Pause/resume reuses pre-pause preparation without re-reading state and TTL under the job lock.
- **Fix Pattern**:
  1. Create a per-run `AbortController`, pass `signal` to all send/retry paths, and re-check `signal.aborted` immediately before every irreversible send.
  2. Schedule the next poll only in `finally` after the current in-flight poll settles (with timeout + backoff); only invalidate on parameter change.
  3. Use a bounded concurrency queue with dequeue spacing; start response timeout only after acquiring a rate-limit slot.
  4. On resume, acquire the record lock, re-read state/TTL, and refresh only clearly unsubmitted, unsigned stale preparations.
- **Automated Gate**: Fake-clock tests asserting 0 sends after preflight cancel, UI updates when latency > poll interval, bounded concurrency + spacing, and separate queue/execution timers.
