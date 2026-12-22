---
id: PM-031-optimistic-i18n-nav-and-empty-defer-seo-links
domain: i18n-routing
severity: P1
scope: stack
stack_tags:
  - react
status: active
cluster: i18n-optimistic-nav
one_liner: "Await async locale chunks before mutating URL/storage on language switch, keep semantic SEO link fallbacks in DeferUntilVisible, and isolate decorative lazy widgets in inline ChunkErrorBoundary."
file_globs:
  - "src/i18n/*"
  - "src/router/*"
  - "src/components/AppNav/*"
diff_patterns:
  - "switchLanguageSafely"
  - "DeferUntilVisible"
  - "setStorageLng"
keywords:
  - "switchLanguageSafely"
  - "setStorageLng"
  - "seo-links"
  - "DeferUntilVisible"
  - "split-brain"
  - "ChunkErrorBoundary"
l1_check: "Fault-injection locale 503 consistency + SEO link parity + inline ChunkErrorBoundary retry check"
created_at: "2026-12-21"
---

# PM-031 · Optimistic Locale Navigation Before Async Bundle Load & Empty `DeferUntilVisible` Hiding SEO Internal Links

- **Severity**: P1 | **Domain**: `i18n-routing` | **Origin**: Frontend i18n & Deferred Homepage Acceptance Remediation (`src/i18n/index.ts`, `src/components/AppNav/index.tsx`, `src/router/index.tsx`)
- **Trigger**: Lazy-loading i18n locale chunks, deferring below-the-fold navigation grids with `DeferUntilVisible`, and code-splitting decorative homepage widgets (`AsyncChart`).
- **Root Cause**:
  1. Calling `setStorageLng(lng)` and `navigate('/en-us/...')` BEFORE awaiting the async locale bundle load causes split-brain UX when the locale chunk persistently returns 503: the URL, `localStorage`, and internal links switch to `/en-us`, while the rendered page stays stuck in Chinese.
  2. Using an empty `placeholder={null}` in `DeferUntilVisible` for below-the-fold tool grids removes 41 internal SEO `<a href>` links from the initial un-scrolled DOM, hurting crawler discovery and first-render link parity.
  3. Leaving a lazy homepage decorative sub-widget (`AsyncChart`) under only the route-level `ChunkErrorBoundary` turns a single chart chunk 503 into a full-page error takeover instead of an isolated inline fallback.
- **Fix Pattern**:
  1. Implement `switchLanguageSafely(lng)` (monotonic `languageRequest` guard checked both before AND after `await rawChangeLanguage`, plus 1 automatic transient retry); only update `setStorageLng` and `navigate` (reading live `window.location`) AFTER bundle load succeeds, and surface a localized retryable toast on persistent failure. Guard `LanguageGuard` storage writes with `i18n.hasResourceBundle(lang, 'translation')`.
  2. Supply a lightweight, dependency-free semantic link directory (`HomeToolLinksFallback`) as `DeferUntilVisible` `placeholder` and `Suspense` `fallback` so 100% of internal links exist in the initial DOM while keeping heavy interactive chunks deferred (`fallback_after_scroll === 0`).
  3. Wrap non-critical lazy widgets with `lazyRetry` + an isolated compact `<ChunkErrorBoundary variant="inline" />` so a 503 affects only the widget box and Retry genuinely re-fetches without a full document reload.
- **Automated Gate**: Chrome CDP fault-injection suite (`verify_acceptance.py`) asserting persistent & transient locale 503 consistency, pre-scroll vs post-scroll `<a href>` exact parity (`93/70/60`), and isolated inline `AsyncChart` 503 + Retry (`docs_after_retry === 1`).
