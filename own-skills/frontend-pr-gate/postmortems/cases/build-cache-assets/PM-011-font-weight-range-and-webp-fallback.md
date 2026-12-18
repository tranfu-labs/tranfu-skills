# PM-011 · Local Font Weight Mismatches & Bare WebP Without Fallback

- **Severity**: P1 | **Domain**: `build-cache-assets` | **Origin**: SPA First-Load Optimization Red-Team
- **Trigger**: Switched `@font-face` to `local()` with single `font-weight: 500`/`600`, omitted `PingFang SC-Regular`, and used bare animated WebP with `decoding="async"` on first-paint loading splash.
- **Root Cause**: Legacy CSS referenced `PingFang SC-Regular` and mixed weights (`400`/`700`), causing fallback mismatches on Win/Linux; `decoding="async"` can flicker above-the-fold splash; Safari <14 breaks on bare animated WebP.
- **Fix Pattern**: Declare `font-weight: 100 900`, include all legacy aliases (`PingFang SC-Regular`) + `Noto Sans SC` fallback; wrap loading WebP layers in `<picture><source type="image/webp"/><img src="...png|gif"/></picture>` without `decoding="async"`.
- **Automated Gate**: Boundary test + Chrome CDP check (`ttf_requests == []`, `legacy_png_gif_loading_requests == []`).
