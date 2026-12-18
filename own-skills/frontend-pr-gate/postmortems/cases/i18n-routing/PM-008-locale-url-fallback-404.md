# PM-008 · Non-Canonical Locale Fallback ('/en') Causes Route Guard 404

- **Severity**: P1 | **Domain**: `i18n-routing` | **Origin**: SPA First-Load Optimization Red-Team
- **Trigger**: `const safeLocale = locale || 'en'` in `src/config/hotChains.ts`.
- **Root Cause**: `'en'` is not in `i18n_langs` (`['en-us', ...]`); links like `/en/bsc` get rewritten to `/<browserLang>/en/bsc` and fall through to 404.
- **Fix Pattern**: Validate and lowercase against canonical `i18n_langs`, falling back strictly to `'en-us'`.
- **Automated Gate**: Unit test asserting empty/mixed-case/invalid locales always normalize to valid `i18n_langs`.
