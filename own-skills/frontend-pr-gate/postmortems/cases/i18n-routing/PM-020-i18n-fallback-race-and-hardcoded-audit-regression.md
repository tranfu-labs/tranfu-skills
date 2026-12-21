# PM-020 · Async i18n Fallback Overwrite Race & Hardcoded Recovery Copy Breaking `check:i18n`

- **Severity**: P1 | **Domain**: `i18n-routing` | **Origin**: EVM DApp First-Load Optimization PR engineering acceptance review (`P2-02`)
- **Trigger**: User on `/zh-cn/bsc` switches to `/fr-fr/bsc` (fails -> starts async `en-us` fallback load) and switches back to `/zh-cn/bsc` before `en-us` resolves; also running `npm run check:i18n` after adding new error/retry UI.
- **Root Cause**:
  1. `initLanguageFromRoute()` did not capture/re-verify `languageRequest` inside its `catch` fallback branch, so late-resolving `en-us` called `i18n.changeLanguage('en')` on `/zh-cn/bsc`.
  2. Writing inline bilingual `isZh ? '...' : '...'` strings in new recovery panels bypassed the 13-locale JSON registry and triggered 8 failures in `npm run check:i18n` (missed earlier because `rg` wasn't on default `PATH`).
- **Fix Pattern**:
  1. Capture `const requestBefore = languageRequest + 1` before `changeLanguage()`, re-check `languageRequest === requestBefore` both before and after `await loadLocaleResources('en-us')`, and skip `changeLanguage('en')` if both target and fallback fail.
  2. Put ALL new error/loading/retry strings into all 13 locale JSON files and always run `npm run check:i18n` (locating `rg` if needed) before PR submission.
- **Automated Gate**: `run_pr_gate.py:G7_I18N_FALLBACK_RACE`, `npm run check:i18n`, `test/unit/i18nAudit.test.ts`, and 5-step race test in `test/unit/reviewRegressionFixes.test.tsx`.
