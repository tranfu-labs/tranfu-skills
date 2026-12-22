---
id: PM-045-shared-subscription-and-client-lifecycle-leak
domain: side-effects
severity: P1
scope: universal
stack_tags: []
status: active
cluster: resource-lifecycle
one_liner: "Creating fresh clients on periodic refresh without unregistering from global Sets leaks memory; un-refcounted linked streams outlive closed panels; and binding primary streams to page mount tears them down on intra-app navigation."
file_globs: []
diff_patterns:
  - "new\\s+Set\\s*\\(|subscribe|EventSource|WebSocket|unregister|refCount"
keywords:
  - "memory leak"
  - "client leak"
  - "global Set"
  - "shared subscription"
  - "refCount"
  - "SSE"
  - "WebSocket"
  - "route navigation"
  - "资源泄漏"
  - "共享订阅"
l1_check: "Lifecycle tests asserting stable registry size across repeated refreshes, zero active linked streams after last consumer closes, and single persistent primary stream across route switches"
created_at: "2026-12-22"
---

# PM-045 · Repeated Client Registration Leak & Mis-Scoped Shared Subscription Lifecycle

- **Severity**: P1 | **Domain**: `side-effects` | **Scope**: `universal`
- **Trigger**: Periodic refresh creates a new RPC client every 10s without unregistering old instances from a global rate-limiter `Set`; closing the last panel leaves linked activity streams holding subscription quota until idle timeout; or navigating between pages in the same login session closes the primary push stream and forces a full reload on return.
- **Root Cause**:
  1. Global `Set` strongly retains every instantiated client and only sweeps on rate-limit errors, leaving healthy instances leaked indefinitely.
  2. Primary stream and linked sub-streams manage independent timers instead of consumer reference counts; conversely, session-wide primary streams are erroneously owned by page-level `useEffect` cleanup.
- **Fix Pattern**:
  1. Reuse clients per config and define an explicit unregister/dispose owner on config switch or last-consumer exit.
  2. Reference-count linked subscription groups so closing the last consumer immediately cancels streams, timers, and reconnects without disturbing other active consumers.
  3. Scope primary account streams and list state to the auth session (closed on logout), while pages manage only page-specific auxiliary subscriptions.
- **Automated Gate**: Lifecycle tests checking registry size remains bounded across 100+ refreshes, ref-count drops to 0 on last close, and intra-app navigation keeps 1 primary stream without refetching initial data.
