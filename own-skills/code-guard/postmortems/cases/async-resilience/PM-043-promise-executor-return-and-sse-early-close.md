---
id: PM-043-promise-executor-return-and-sse-early-close
domain: async-resilience
severity: P1
scope: universal
stack_tags: []
status: active
cluster: stream-promise-lifecycle
one_liner: "Returning a recursive Promise inside new Promise() hangs callers forever; emitting SSE end-frames from the fastest parallel branch drops slower results; and serial gateway fallbacks block fast mirrors behind a hung primary."
file_globs: []
diff_patterns:
  - "new\\s+Promise\\s*\\(|text/event-stream|updating\\s*:\\s*false|EventSource|ReadableStream"
keywords:
  - "new Promise"
  - "executor return"
  - "pagination hang"
  - "SSE"
  - "event-stream"
  - "early close"
  - "updating false"
  - "hedged fallback"
  - "serial fallback"
  - "游标分页"
  - "流式响应"
l1_check: "partial: run_pr_gate.py:G10_ASYNC_OR_RETURN_PROMISE_EXECUTOR + unit tests for cursor pagination, swapped parallel SSE completion order, and hedged fallback"
created_at: "2026-12-22"
---

# PM-043 · Promise Executor Return Hang, Parallel SSE Early End-Frame & Serial Fallback Stall

- **Severity**: P1 | **Domain**: `async-resilience` | **Scope**: `universal`
- **Trigger**: Recursive paginated fetch hangs forever after processing the last page; SSE streaming client returns empty or JSON parse error; faster parallel branch emits `updating: false` so client drops slower branch results; or image/gateway fallback waits for full primary timeout before trying a fast mirror.
- **Root Cause**:
  1. `new Promise((resolve, reject) => { if (next) return fetchPage(next); })` ignores executor return values so the outer Promise never settles.
  2. Client parses SSE responses as a single JSON body or reads only one schema field; parallel branches emit end-frames independently without coordinating remaining in-flight tasks.
  3. Serial `for (const url of mirrors) await fetch(url)` stalls the whole chain on the slowest primary source.
- **Fix Pattern**:
  1. Replace `new Promise` recursion with a plain `async` `while` loop + duplicate-cursor cycle guard (also statically blocked by `G10_ASYNC_OR_RETURN_PROMISE_EXECUTOR`).
  2. Branch parsing on HTTP status + `Content-Type`, assemble text across chunk/event boundaries, and emit the single terminal frame (`updating: false` / `[DONE]`) ONLY from a central coordinator after all spawned tasks settle.
  3. Use hedged fallback (launch a backup mirror after a short hedge delay, accept first content-validated response, abort the rest within a total deadline).
- **Automated Gate**: `run_pr_gate.py:G10_ASYNC_OR_RETURN_PROMISE_EXECUTOR` + unit tests for multi-page/duplicate-cursor pagination, swapped parallel branch completion order, chunk-split SSE, and slow-primary/fast-backup hedging.
