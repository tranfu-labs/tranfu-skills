---
id: PM-015-react-lazy-rejected-cache-fake-retry
domain: async-resilience
severity: P0
scope: stack
stack_tags:
  - react
status: active
cluster: lazy-retry
one_liner: "React.lazy permanently caches rejected promises so ErrorBoundary Retry with setState({hasError:false}) never re-fetches chunks; use lazyRetry + ChunkRetryContext and distinguish chunk errors from ordinary JS crashes."
file_globs:
  - "src/components/*ErrorBoundary*"
  - "src/components/**/*ErrorBoundary*"
  - "src/router/*"
  - "src/routes/*"
diff_patterns:
  - "React\\.lazy"
  - "getDerivedStateFromError"
  - "componentDidCatch"
  - "ChunkErrorBoundary"
  - "lazyRetry"
keywords:
  - "React.lazy"
  - "ChunkErrorBoundary"
  - "lazyRetry"
  - "resetKey"
  - "ErrorBoundary"
  - "假重试"
  - "吞错"
l1_check: "RTL behavioral test verifying Retry re-invokes dynamic import after ChunkLoadError and non-chunk TypeError reports via onError"
created_at: "2026-12-21"
---

# PM-015 · `React.lazy` Permanently Caches Rejected Promises — Fake Retry & Non-Chunk Error Swallowing

- **Severity**: P0 | **Domain**: `async-resilience` | **Origin**: Zero-leak blind audit of `ChunkErrorBoundary` wrapping `React.lazy` modals and `<Outlet />`
- **Trigger**: Clicking "Retry" on a `ChunkErrorBoundary` that only calls `this.setState({ hasError: false })`, or wrapping `<Outlet />` in a boundary whose `componentDidCatch` silently swallows every error and displays "Failed to load page resources".
- **Root Cause**:
  1. React caches the rejected state (`_status = Rejected`) permanently inside each `React.lazy(loader)` object; re-rendering the same lazy component after resetting boundary state immediately re-throws the cached rejection without re-issuing `import()`.
  2. Catching all React render exceptions indiscriminately hides ordinary JS runtime crashes (`TypeError`, bad state) under misleading network-error copy and suppresses error telemetry.
- **Fix Pattern**:
  1. Provide a `ChunkRetryContext` generation counter from `ChunkErrorBoundary` and wrap lazy imports with `lazyRetry(loader)` that instantiates a fresh `React.lazy(loader)` whenever `retryKey` increments (on Retry click, Modal `onCancel`, and `resetKey={location.pathname}` change in `componentDidUpdate`).
  2. Classify errors via `isChunkLoadError(error)` (`ChunkLoadError` or dynamic-import fetch failure regex), distinguish network-chunk copy vs general render-error copy, and always invoke `onError` + `console.error`.
- **Automated Gate**: Real RTL unit test mocking a `loader` that rejects with `ChunkLoadError` on call #1 and resolves on call #2 (assert Retry invokes `loader` twice and renders recovered UI), plus non-chunk `TypeError` telemetry & copy assertions, plus real Chrome CDP block-then-unblock Retry E2E check.
