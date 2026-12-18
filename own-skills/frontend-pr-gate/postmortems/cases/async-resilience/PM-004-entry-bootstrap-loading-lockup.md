# PM-004 · Entrypoint Dynamic Import Failure Locks Full-Screen Splash

- **Severity**: P0 | **Domain**: `async-resilience` | **Origin**: SPA Async i18n & Bundling Red-Team
- **Trigger**: `src/index.tsx` called `Promise.all([preloadInitialLocale(...), import('./application')]).then(...)` with no `.catch()`.
- **Root Cause**: If `application` chunk fails to load, `mountApplication()` never runs and `#initial-page-loading` (`z-index: 9999`) traps the user forever.
- **Fix Pattern**: Attach `.catch(handleBootstrapError)` to all entry branches: one-shot `sessionStorage`-guarded reload on `ChunkLoadError`, otherwise remove `#initial-page-loading` and render a lightweight native Reload Page UI into `#root`.
- **Automated Gate**: `scripts/run_pr_gate.py` (`G3_DYNAMIC_IMPORT_NO_CATCH`) + entry boundary test.
