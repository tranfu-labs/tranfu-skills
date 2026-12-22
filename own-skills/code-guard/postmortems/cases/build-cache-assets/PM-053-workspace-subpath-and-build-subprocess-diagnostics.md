---
id: PM-053-workspace-subpath-and-build-subprocess-diagnostics
domain: build-cache-assets
severity: P1
scope: universal
stack_tags: []
status: active
cluster: monorepo-build
one_liner: "Adding a shared package subpath without updating server bundler path maps, moving workspace components without reinstalling from lockfile, misreading fork-ts-checker OOM as parent RPC abort, or stale Vite dev cache breaks builds and module resolution."
file_globs:
  - "**/package.json"
  - "**/tsconfig*.json"
  - "**/webpack.config.*"
  - "**/vite.config.*"
diff_patterns:
  - "\"exports\"\\s*:|fork-ts-checker|SIGABRT|workspace:"
keywords:
  - "monorepo"
  - "exports subpath"
  - "bundler alias"
  - "workspace reinstall"
  - "fork-ts-checker"
  - "SIGABRT"
  - "RPC closed"
  - "Vite dev cache"
  - "子路径"
  - "子进程内存"
l1_check: "Consumer build + runtime import test from new subpath, clean lockfile install in CI, and chronological child-process exit inspection"
created_at: "2026-12-22"
---

# PM-053 · Monorepo Subpath Map Drift, Workspace Reinstall & Masked Subprocess OOM Diagnostics

- **Severity**: P1 | **Domain**: `build-cache-assets` | **Scope**: `universal`
- **Trigger**: Server build cannot resolve a newly exported shared-package subpath; moving a component between workspace apps fails typecheck until lockfile reinstall; Webpack build ends with "RPC channel closed" hiding an earlier `fork-ts-checker` heap OOM (`SIGABRT`); or Vite dev server keeps requesting an old moved path.
- **Root Cause**:
  1. Server bundler maintains an explicit alias/path map separate from `package.json#exports`; local `node_modules` retains old workspace symlinks after package moves.
  2. Type-checker child process hits its own heap ceiling and aborts first; parent bundler logs an IPC/RPC error last, masking the root OOM and underlying TS errors.
  3. Dev server pre-bundle cache holds pre-refactor module paths even after source imports are updated.
- **Fix Pattern**:
  1. Update both `package.json#exports` and any explicit bundler alias maps in lockstep; verify by importing the subpath in a real consumer production build.
  2. After moving workspace dependencies, reinstall cleanly from the workspace root lockfile and run target-package typecheck (never mask with ad-hoc local path hacks).
  3. Read build logs chronologically for child OOM/`SIGABRT`, raise the checker plugin's memory limit, fix exposed TS errors, and keep typechecking enabled; clear Vite dev cache after grepping zero stale imports.
- **Automated Gate**: Clean workspace install + consumer production build importing new subpaths + full build exit-code verification.
