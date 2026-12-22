---
id: PM-033-react18-render-phase-counter-and-pending-unmount-lazy-race
domain: async-resilience
severity: P0
scope: stack
stack_tags:
  - react
status: active
cluster: lazy-boundary
one_liner: "Never mutate global/module retry counters during React render or class-field init (React 18 concurrent Suspense discards uncommitted instances and triggers infinite 503 fetch loops); advance generation ONLY in committed lifecycle hooks (componentDidMount-gated unmount, resetKey change, retry/dismiss)."
file_globs:
  - "src/components/ChunkErrorBoundary/*"
  - "src/router/index.*"
  - "src/App.tsx"
diff_patterns:
  - "nextRetryToken\\+\\+"
  - "createRetryableLazy"
  - "ChunkErrorBoundary"
  - "failedGeneration"
  - "handleDismiss"
keywords:
  - "react18"
  - "suspense"
  - "concurrent"
  - "lazy"
  - "retryableLazy"
  - "503-loop"
  - "pending-unmount"
  - "ErrorBoundary"
l1_check: "Chrome CDP 503 hit-count check (<=2 requests) + unit tests for pending-unmount-then-reject and Close-without-refetch"
created_at: "2026-12-22"
---

# PM-033 · React 18 Concurrent Render-Phase Counter Mutation (32x 503 Loop) & Pending-Unmount Lazy Race

- **Severity**: P0 | **Domain**: `async-resilience` | **Origin**: React 18 Concurrent Suspense Chrome CDP Blind Audit
- **Trigger**:
  1. Initializing `state.retryKey = nextRetryToken++` in a class field caused React 18 concurrent Suspense (while an outer route chunk suspended) to discard and reconstruct uncommitted `<ChunkErrorBoundary>` instances ~31 times, allocating a new token each frame and triggering **32 consecutive 503 fetches** of `SidebarWidget`.
  2. Initializing `retryKey = 0` on every mount caused `0 === failedGeneration(0)` deadlock when closing and reopening a failed modal; advancing generation only on `hasError` left a pending-unmount race when a lazy chunk rejected after the user had already navigated away.
  3. Resetting `hasError: false` inside `handleDismiss` before the parent flipped `active: false` triggered a duplicate failed fetch on Close.
- **Root Cause**: Mixing render-phase side effects with committed lifecycle identity, and conflating context retry generation (`retryKey`) with subtree remount key (`remountKey`).
- **Fix Pattern**:
  1. Read `currentBoundaryGeneration` purely during render/init (0 mutation during render).
  2. Track `isCommitted = true` in `componentDidMount()`; advance `currentBoundaryGeneration` ONLY in committed transitions (`handleRetry`, `handleDismiss`, `componentDidUpdate` on `resetKey` change, and `componentWillUnmount` when `isCommitted`).
  3. Separate `retryKey` (context generation) from `remountKey` (`Fragment key`, bumped only when recovering from `hasError || dismissed`) and add `dismissed` state returning `null` so Close never re-fetches.
- **Automated Gate**: Real Chrome CDP assertion `widget_503_hits <= 2`, plus unit tests for unmount-before-reject, `resetKey`-change-before-reject, and Close asserting `loader` called once.
