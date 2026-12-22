---
id: PM-002-lazy-without-error-boundary
domain: async-resilience
severity: P0
scope: stack
stack_tags:
  - react
status: compiled_to_l1
cluster: lazy-error-boundary
one_liner: "Wrapping React.lazy() in Suspense without an ErrorBoundary crashes the entire app to white-screen on rolling-deploy ChunkLoadError; lazy routes inside a shell also need a local Suspense around Outlet."
file_globs:
  - "src/router/*"
  - "src/routes/*"
diff_patterns:
  - "^\\+.*\\blazy\\s*\\("
keywords:
  - "React.lazy"
  - "Suspense"
  - "ErrorBoundary"
  - "ChunkLoadError"
  - "Outlet"
  - "白屏"
l1_check: "run_pr_gate.py:G3_LAZY_NO_ERROR_BOUNDARY"
created_at: "2026-12-21"
---

# PM-002 · React.lazy Without ErrorBoundary / Local Outlet Suspense

- **Severity**: P0 | **Domain**: `async-resilience` | **Origin**: Frontend Code-Splitting Red-Team & Audit
- **Trigger**: Converted `RegionSelector` and `NotFound` to `React.lazy` wrapped only in `<Suspense>`.
- **Root Cause**: On rolling Cloudflare Pages deploys, stale HTML requesting old chunk hashes throws `ChunkLoadError`. Without an `ErrorBoundary`, React unmounts the entire tree to white-screen. Furthermore, lazy child routes without a local `<Suspense>` around `<Outlet />` suspend the root router and unmount the navigation shell.
- **Fix Pattern**: Wrap every lazy widget and `<Outlet />` in a reusable `<ChunkErrorBoundary>` + local `<Suspense>` with Retry/Reload fallback.
- **Automated Gate**: `scripts/run_pr_gate.py` (`G3_LAZY_NO_ERROR_BOUNDARY`).
