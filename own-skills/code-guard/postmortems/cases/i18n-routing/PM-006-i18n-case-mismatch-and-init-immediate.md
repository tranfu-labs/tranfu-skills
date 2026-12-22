---
id: PM-006-i18n-case-mismatch-and-init-immediate
domain: i18n-routing
severity: P1
severity_calibrated: true
scope: universal
stack_tags: []
status: active
cluster: i18n-init-contract
one_liner: "Async i18next init without initImmediate:false leaves i18n.language undefined on import; using mixed-case (zh-CN) when routes/components check lowercase (zh-cn) triggers first-frame mismatches and double renders."
file_globs:
  - "src/i18n/*"
  - "src/i18n/**/*"
  - "src/locales/*"
diff_patterns:
  - "i18n\\.init\\("
  - "initImmediate"
  - "fallbackLng"
keywords:
  - "i18n"
  - "i18next"
  - "initImmediate"
  - "zh-CN"
  - "zh-cn"
  - "fallbackLng"
  - "double render"
  - "大小写"
l1_check: "i18n unit test asserting lowercase i18n.language synchronously on import"
created_at: "2026-12-21"
---

# PM-006 · Async i18n Case Tear & Undefined Language Before Init

- **Severity**: P0 | **Domain**: `i18n-routing` | **Origin**: Frontend i18n Initialization Red-Team
- **Trigger**: `i18n.init({ lng: 'zh-CN', fallbackLng: 'en-US' })` with async backend and default `initImmediate: true`.
- **Root Cause**: With a backend and empty initial `resources`, `i18n.language` is `undefined` synchronously on import. Using mixed-case `zh-CN` when routes/AppNav/docs maps compare `=== 'zh-cn'` breaks first-frame state and forces a double render when route guards lowercase it.
- **Fix Pattern**: Pass `initImmediate: false`, normalize runtime `lng` and `fallbackLng` to lowercase (`'zh-cn'`, `'en-us'`), and populate both lowercase and canonical keys in resource store.
- **Automated Gate**: Unit test asserting synchronous lowercase `i18n.language` immediately after import.
