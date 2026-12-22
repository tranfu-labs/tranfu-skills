---
id: PM-004-entry-bootstrap-loading-lockup
domain: async-resilience
severity: P0
scope: universal
stack_tags: []
status: compiled_to_l1
cluster: dynamic-import-catch
one_liner: "Entrypoint dynamic import() without .catch() leaves users permanently trapped behind a full-screen #initial-page-loading splash on ChunkLoadError."
file_globs:
  - "src/index.*"
  - "src/main.*"
  - "index.html"
  - "public/index.html"
diff_patterns:
  - "^\\+.*import\\s*\\(\\s*['\"]\\./(application|app|bootstrap)['\"]"
keywords:
  - "bootstrap"
  - "initial-page-loading"
  - "ChunkLoadError"
  - "sessionStorage reload"
  - "splash"
l1_check: "run_pr_gate.py:G3_DYNAMIC_IMPORT_NO_CATCH"
created_at: "2026-12-21"
---

# PM-004 · Entrypoint Dynamic Import Failure Locks Full-Screen Splash

- **Severity**: P0 | **Domain**: `async-resilience` | **Origin**: Frontend Bootstrap Optimization Red-Team
- **Trigger**: `src/index.tsx` called `Promise.all([preloadInitialLocale(...), import('./application')]).then(...)` with no `.catch()`.
- **Root Cause**: If `application` chunk fails to load, `mountApplication()` never runs and `#initial-page-loading` (`z-index: 9999`) traps the user forever.
- **Fix Pattern**: Attach `.catch(handleBootstrapError)` to all entry branches: one-shot `sessionStorage`-guarded reload on `ChunkLoadError`, otherwise remove `#initial-page-loading` and render a lightweight native Reload Page UI into `#root`.
- **Automated Gate**: `scripts/run_pr_gate.py` (`G3_DYNAMIC_IMPORT_NO_CATCH`) + entry boundary test.
