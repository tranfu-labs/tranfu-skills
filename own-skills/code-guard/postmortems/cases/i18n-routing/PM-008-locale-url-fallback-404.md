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
- **Trigger**: `const safeLocale = locale || 'en'` in route helpers, or edge redirect middleware replacing a path prefix with a raw short cookie locale (`en`/`zh`) while add-prefix only accepts full canonical locales (`en-us`/`zh-cn`).
- **Root Cause**: `'en'` is not in canonical `i18n_langs` (`['en-us', ...]`); links like `/en/app` get rewritten to `/<browserLang>/en/app` (404), and edge redirects that only validate on add-prefix but copy raw cookie values on replace-prefix stack prefixes infinitely (`/en-us/en/en/...`).
- **Fix Pattern**: Share a single canonical locale mapping/validation helper across add-prefix, replace-prefix, and fallback paths; ignore unrecognized cookie values and normalize strictly to canonical `i18n_langs` (defaulting to `'en-us'`).
- **Automated Gate**: Unit test asserting empty/short-code/mixed-case/invalid locales always normalize to valid `i18n_langs` and revisiting the final redirected URL produces zero additional redirects.
