# PM-007 · Warm-Cache / Slow-Network Raw i18n Key Flash Race

- **Severity**: P0 | **Domain**: `i18n-routing` | **Origin**: SPA Async i18n Blind Review
- **Trigger**: Fired `preloadInitialLocale()` and `import('./application')` in parallel without waiting before `root.render()`.
- **Root Cause**: When `application` hits browser disk cache (0ms) while a new locale chunk is uncached over slow 3G, React mounts with empty resources and `useSuspense: false`, flashing raw keys (`nav.home`).
- **Fix Pattern**: Run `Promise.all([preloadInitialLocale(...), import('./application')])` (0 extra RTT), use `Promise.allSettled` inside preload, sync resources (plus background retry for any transiently failed locale) before calling `mountApplication()`.
- **Automated Gate**: Chrome CDP 250ms-throttled warm-cache `MutationObserver` race probe (`rawKeyFlashes == []`).
