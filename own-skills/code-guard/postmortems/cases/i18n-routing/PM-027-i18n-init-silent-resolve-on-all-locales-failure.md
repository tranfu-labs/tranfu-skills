---
id: PM-027-i18n-init-silent-resolve-on-all-locales-failure
domain: i18n-routing
severity: P1
scope: stack
stack_tags:
  - react
status: active
cluster: i18n-init-contract
one_liner: "i18next.init() with a custom backend RESOLVES (never rejects) even when both target and fallback locales return 503; verify hasLoadedAnyLocaleBundle() before mounting App and render a cached-Root Retry/Reload fallback card instead of raw translation keys."
file_globs:
  - "src/i18n/**/*.ts"
  - "src/main.tsx"
diff_patterns:
  - "i18nReady"
  - "localeBackend"
  - "hasResourceBundle"
  - "createRoot"
keywords:
  - "i18next"
  - "localeBackend"
  - "hasResourceBundle"
  - "cold-start"
  - "raw-keys"
  - "createRoot"
  - "i18nReady"
l1_check: "Unit test for hasLoadedAnyLocaleBundle/retryInitialLocaleBootstrap + all-locales-503 fault injection"
created_at: "2026-12-21"
---

# PM-027 · `i18next.init()` Silently Resolves When All Locales Fail, Exposing Raw Translation Keys

- **Severity**: P1 | **Domain**: `i18n-routing` | **Origin**: Frontend i18n Cold-Start Fault-Injection Acceptance Review
- **Trigger**: On cold start with network outage / HTTP 503 on both target locale (`zh-cn`) and fallback (`en-us`), `Promise.race([i18nReady, timeout]).then(renderApp)` mounted `<App />` directly with an empty resource store, displaying raw `nav.*` / `btn.*` keys across the page.
- **Root Cause**: `i18next@23` resolves `i18n.init()` even when `backend.read()` invokes `callback(err, false)`, leaving `i18n.hasResourceBundle(lang, 'translation') === false` without throwing into `.catch()`. Calling `createRoot()` again on retry would also trigger React duplicate-root warnings.
- **Fix Pattern**:
  1. Export `hasLoadedAnyLocaleBundle()` (verifying non-empty bundle on active/fallback languages) and `retryInitialLocaleBootstrap()` from `src/i18n/index.ts` (keeping zero hardcoded UI prose inside files scanned by `check:i18n`).
  2. In `src/main.tsx`, cache a single `Root` instance (`getAppRoot()`). After bootstrap settles, if `!hasLoadedAnyLocaleBundle()`, render a lightweight bilingual Retry/Reload recovery card (and auto-mount `<App />` if a delayed `i18nReady` later succeeds).
  3. Ensure `loadLocaleResources` evicts failed promises from its cache and supports raw hashed JSON fallback so clicking Retry recovers without a full page reload.
- **Automated Gate**: Unit test for empty-bundle detection & recovery + real Chrome CDP cold-start all-locales-503 verification (`hasRawKeys === false`, Retry mounts full homepage).
