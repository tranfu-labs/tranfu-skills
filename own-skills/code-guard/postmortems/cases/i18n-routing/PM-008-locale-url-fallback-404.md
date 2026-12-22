---
id: PM-008-locale-url-fallback-404
domain: i18n-routing
severity: P2
severity_calibrated: true
scope: universal
stack_tags: []
status: active
cluster: i18n-routing-fallback
one_liner: "Falling back to an invalid locale prefix like '/en' instead of a canonical route locale ('en-us') causes localized links to hit language guards and redirect to 404."
file_globs:
  - "src/config/*"
  - "src/router/*"
  - "src/routes/*"
diff_patterns:
  - "\\{\\{lang\\}\\}"
  - "localizedUrl"
  - "i18n_langs"
keywords:
  - "locale"
  - "en-us"
  - "localizedUrl"
  - "language guard"
  - "路由重定向"
l1_check: "Unit test asserting empty/mixed-case/invalid locales normalize to valid route locales"
created_at: "2026-12-21"
---

# PM-008 · Non-Canonical Locale Fallback ('/en') Causes Route Guard 404

- **Severity**: P1 | **Domain**: `i18n-routing` | **Origin**: Frontend i18n Routing Red-Team
- **Trigger**: `const safeLocale = locale || 'en'` in `src/config/featuredRoutes.ts`.
- **Root Cause**: `'en'` is not in `i18n_langs` (`['en-us', ...]`); links like `/en/app` get rewritten to `/<browserLang>/en/app` and fall through to 404.
- **Fix Pattern**: Validate and lowercase against canonical `i18n_langs`, falling back strictly to `'en-us'`.
- **Automated Gate**: Unit test asserting empty/mixed-case/invalid locales always normalize to valid `i18n_langs`.
