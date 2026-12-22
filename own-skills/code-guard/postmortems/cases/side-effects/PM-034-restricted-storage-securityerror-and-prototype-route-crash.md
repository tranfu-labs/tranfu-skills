---
id: PM-034-restricted-storage-securityerror-and-prototype-route-crash
domain: side-effects
severity: P0
scope: universal
stack_tags: []
status: active
cluster: storage-security
one_liner: "In strict privacy / sandboxed iframe contexts, merely reading the window.sessionStorage or window.localStorage getter throws synchronous SecurityError — always put getter access inside try/catch, pair clear-state locks with try/finally, and guard plain-object route lookup maps with hasOwnProperty."
file_globs:
  - "src/router/prefetchRoute.ts"
  - "src/utils/*storage*"
diff_patterns:
  - "window\\.sessionStorage"
  - "window\\.localStorage"
  - "globalThis\\.localStorage"
  - "pauseForClear"
  - "ROUTE_PREFETCHERS\\["
keywords:
  - "SecurityError"
  - "sessionStorage"
  - "localStorage"
  - "try-finally"
  - "sandboxed-iframe"
  - "hasOwnProperty"
  - "prototype-pollution"
  - "prefetchRoute"
l1_check: "Unit tests mocking window.sessionStorage/localStorage getters throwing DOMException('SecurityError') + Object.prototype.toString spy on prefetchRoute"
created_at: "2026-12-22"
---

# PM-034 · Restricted-Storage Getter `SecurityError` Deadlocks/Crashes & Plain-Object Prototype Route Lookup Crash

- **Severity**: P0 | **Domain**: `side-effects` | **Origin**: Frontend Sandboxed-Storage & Route Prefetch Blind Audit
- **Trigger**:
  1. Accessing `window.sessionStorage` or `window.localStorage` OUTSIDE `try/catch` (e.g., `if (!window.sessionStorage)` in `ChunkErrorBoundary.tryOneShotChunkReload`, `globalThis.sessionStorage` in `clearSiteData.ts`, `isBrowser()` in `feature/index.ts`, or `event.storageArea !== localStorage` in `AuthRuntimeGate.tsx`) throws synchronous `DOMException('SecurityError')` in strict privacy browsers / sandboxed iframes — crashing `componentDidCatch` into a white screen or skipping `reconnectPolicy.finishClear()` so all primary action buttons permanently deadlock.
  2. Looking up URL path segments in a plain object (`ROUTE_PREFETCHERS[routeKey]`) at top level of `main.tsx` without `hasOwnProperty` hit `Object.prototype.toString` on `/en-us/toString` and threw synchronous `TypeError` white-screening the entire app before `renderApp()`.
- **Root Cause**: Assuming storage globals are readable without throwing and assuming plain JS objects only contain own keys for untrusted URL segments.
- **Fix Pattern**:
  1. Never touch `window.localStorage` / `window.sessionStorage` outside `try { const s = window.sessionStorage; ... } catch { ... }`.
  2. Always pair state locks like `reconnectPolicy.pauseForClear()` with `try { ... } finally { reconnectPolicy.finishClear(); }`.
  3. Always guard URL-segment maps with `Object.prototype.hasOwnProperty.call(map, key)` (or `Map`) and invoke loaders safely via `Promise.resolve().then(() => loader()).catch(() => {})`.
- **Automated Gate**: Unit tests defining throwing `SecurityError` getters on `window.sessionStorage` and `window.localStorage`, plus spying on `Object.prototype.toString` during `prefetchRouteForPathname('/en-us/toString')`.
