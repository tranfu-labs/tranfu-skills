# PM-006 · Async i18n Case Tear & Undefined Language Before Init

- **Severity**: P0 | **Domain**: `i18n-routing` | **Origin**: SPA Async i18n & Bundling Red-Team
- **Trigger**: `i18n.init({ lng: 'zh-CN', fallbackLng: 'en-US' })` with async backend and default `initImmediate: true`.
- **Root Cause**: With a backend and empty initial `resources`, `i18n.language` is `undefined` synchronously on import. Using mixed-case `zh-CN` when routes/NavInner/docs maps compare `=== 'zh-cn'` breaks first-frame state and forces a double render when route guards lowercase it.
- **Fix Pattern**: Pass `initImmediate: false`, normalize runtime `lng` and `fallbackLng` to lowercase (`'zh-cn'`, `'en-us'`), and populate both lowercase and canonical keys in resource store.
- **Automated Gate**: Unit test asserting synchronous lowercase `i18n.language` immediately after import.
