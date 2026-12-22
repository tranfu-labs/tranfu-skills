---
id: PM-020-i18n-fallback-race-and-hardcoded-audit-regression
domain: i18n-routing
severity: P1
scope: universal
stack_tags: []
status: active
cluster: i18n-async-race
one_liner: "Async i18n fallback loading (en-us) inside catch blocks without re-checking a monotonic languageRequest token overwrites a newer user locale switch (zh-cn -> failed fr-fr -> back to zh-cn -> overwritten by en-us); hardcoded copy also breaks repo check:i18n."
file_globs:
  - "src/i18n/*"
  - "src/i18n/**/*"
  - "src/components/ChunkErrorBoundary/*"
diff_patterns:
  - "initLanguageFromRoute"
  - "i18n\\.changeLanguage"
  - "loadLocaleResources"
keywords:
  - "i18n"
  - "changeLanguage"
  - "check:i18n"
  - "languageRequest"
  - "硬编码文案"
  - "异步覆盖"
l1_check: "partial: run_pr_gate.py:G7_I18N_FALLBACK_RACE (WARN) + check:i18n + async fallback race unit test"
created_at: "2026-12-21"
---

# PM-020 · Async i18n Fallback Overwrite Race & Hardcoded Recovery Copy Breaking `check:i18n`

- **Severity**: P1 | **Domain**: `i18n-routing` | **Origin**: Frontend i18n First-Load Optimization Acceptance Review
- **Trigger**: User on `/zh-cn/app` switches to `/fr-fr/app` (fails -> starts async `en-us` fallback load) and switches back to `/zh-cn/app` before `en-us` resolves; also running `npm run check:i18n` after adding new error/retry UI.
- **Root Cause**:
  1. `initLanguageFromRoute()` did not capture/re-verify `languageRequest` inside its `catch` fallback branch, so late-resolving `en-us` called `i18n.changeLanguage('en')` on `/zh-cn/app`.
  2. Writing inline bilingual `isZh ? '...' : '...'` strings in new recovery panels bypassed the multi-locale JSON registry and triggered 8 failures in `npm run check:i18n` (missed earlier because `rg` wasn't on default `PATH`).
- **Fix Pattern**:
  1. Capture `const requestBefore = languageRequest + 1` before `changeLanguage()`, re-check `languageRequest === requestBefore` both before and after `await loadLocaleResources('en-us')`, and skip `changeLanguage('en')` if both target and fallback fail.
  2. Put ALL new error/loading/retry strings into all locale JSON files and always run `npm run check:i18n` (locating `rg` if needed) before PR submission.
- **Automated Gate**: `run_pr_gate.py:G7_I18N_FALLBACK_RACE`, `npm run check:i18n`, `test/unit/i18nAudit.test.ts`, and 5-step race test in `test/unit/reviewRegressionFixes.test.tsx`.
