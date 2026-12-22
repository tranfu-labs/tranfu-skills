---
id: PM-007-i18n-warm-cache-raw-key-race
domain: i18n-routing
severity: P1
severity_calibrated: true
scope: universal
stack_tags: []
status: active
cluster: i18n-async-race
one_liner: "Fire-and-forget locale preloading alongside app bootstrap import() flashes raw i18n keys under warm-cache or slow-network conditions; await Promise.allSettled before mounting."
file_globs:
  - "src/i18n/*"
  - "src/index.*"
  - "src/main.*"
diff_patterns:
  - "preloadInitialLocale"
  - "mountApplication"
  - "DynamicLocaleBackend"
keywords:
  - "i18n"
  - "preloadInitialLocale"
  - "raw key"
  - "Promise.allSettled"
  - "warm cache"
  - "闪键"
l1_check: "Warm-cache slow-network race unit/browser probe"
created_at: "2026-12-21"
---

# PM-007 · Warm-Cache / Slow-Network Raw i18n Key Flash Race

- **Severity**: P0 | **Domain**: `i18n-routing` | **Origin**: Frontend i18n Cold/Warm-Cache Blind Review
- **Trigger**: Fired `preloadInitialLocale()` and `import('./application')` in parallel without waiting before `root.render()`.
- **Root Cause**: When `application` hits browser disk cache (0ms) while a new locale chunk is uncached over slow 3G, React mounts with empty resources and `useSuspense: false`, flashing raw keys (`nav.home`).
- **Fix Pattern**: Run `Promise.all([preloadInitialLocale(...), import('./application')])` (0 extra RTT), use `Promise.allSettled` inside preload, sync resources (plus background retry for any transiently failed locale) before calling `mountApplication()`.
- **Automated Gate**: Chrome CDP 250ms-throttled warm-cache `MutationObserver` race probe (`rawKeyFlashes == []`).
