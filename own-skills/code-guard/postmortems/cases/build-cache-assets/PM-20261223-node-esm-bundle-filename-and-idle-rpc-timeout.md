---
id: PM-20261223-node-esm-bundle-filename-and-idle-rpc-timeout
domain: build-cache-assets
severity: P1
scope: stack
stack_tags:
  - node-backend
status: active
cluster: node-esm-bundling
one_liner: "Bundling a Node.js service as ESM without shimming __filename breaks CJS native-addon fallback paths, leaves global error/stack handlers unrestored, and silently causes RPC timeouts after process idle periods."
file_globs: []
diff_patterns:
  - "fileURLToPath|__filename|__dirname|format:\\s*['\\\"]esm['\\\"]"
keywords:
  - "ESM"
  - "bundle"
  - "__filename"
  - "__dirname"
  - "native addon"
  - "idle timeout"
  - "Node.js"
  - "RPC timeout"
  - "fileURLToPath"
  - "空闲超时"
l1_check: "Regression test executing the built production ESM bundle in one process across initial query -> idle wait -> follow-up query"
created_at: "2026-12-23"
---

# PM-20261223 · Node.js ESM Bundle Missing `__filename` Breaks Idle Connection Cleanup

- **Severity**: P1 | **Domain**: `build-cache-assets` | **Scope**: `stack` (`node-backend`)
- **Trigger**: Service starts cleanly and serves immediate RPC queries, but after sitting idle for several minutes subsequent requests time out (while standalone scripts against the same node succeed).
- **Root Cause**: A bundled CJS dependency fails to load its native addon and falls back to code referencing `__filename`, which does not exist in ESM bundles; the unhandled exception aborts before restoring global error/stack handlers, breaking idle-connection cleanup while outer retry loops swallow the initial error without logging.
- **Fix Pattern**:
  1. Shim `__filename` / `__dirname` (via `fileURLToPath(import.meta.url)`) in the ESM bundle entrypoint/banner when dependencies require them, and log the first underlying exception before retrying.
  2. Test against the **actual built production bundle** in a single long-lived process covering initial query, idle window, and subsequent query.
- **Automated Gate**: Production-bundle integration test verifying first query -> idle period -> second query succeeds with zero silent fallback exceptions.
