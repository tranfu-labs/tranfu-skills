# PM-002 · React.lazy Without ErrorBoundary / Local Outlet Suspense

- **Severity**: P0 | **Domain**: `async-resilience` | **Origin**: SPA First-Load Optimization Red-Team & Audit
- **Trigger**: Converted `ChainSelector` and `NotFound` to `React.lazy` wrapped only in `<Suspense>`.
- **Root Cause**: On rolling Cloudflare Pages deploys, stale HTML requesting old chunk hashes throws `ChunkLoadError`. Without an `ErrorBoundary`, React unmounts the entire tree to white-screen. Furthermore, lazy child routes without a local `<Suspense>` around `<Outlet />` suspend the root router and unmount the navigation shell.
- **Fix Pattern**: Wrap every lazy widget and `<Outlet />` in a reusable `<ChunkErrorBoundary>` + local `<Suspense>` with Retry/Reload fallback.
- **Automated Gate**: `scripts/run_pr_gate.py` (`G3_LAZY_NO_ERROR_BOUNDARY`).
