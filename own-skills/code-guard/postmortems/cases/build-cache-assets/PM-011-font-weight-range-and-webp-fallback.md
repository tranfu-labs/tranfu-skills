---
id: PM-011-font-weight-range-and-webp-fallback
domain: build-cache-assets
severity: P2
severity_calibrated: true
scope: universal
stack_tags: []
status: active
cluster: asset-compat-fallback
one_liner: "Replacing remote .ttf fonts with local() without covering all legacy CSS aliases/weight ranges breaks typography on Win/Linux; bare animated WebP without <picture> fallback or with decoding='async' risks legacy broken icons and first-frame flicker."
file_globs:
  - "index.html"
  - "public/index.html"
  - "src/**/*font*.css"
  - "src/**/*font*.less"
  - "src/**/global*.css"
  - "src/**/global*.less"
diff_patterns:
  - "@font-face"
  - "decoding="
  - "loading.*\\.webp"
keywords:
  - "font-face"
  - "PingFang"
  - "font-weight"
  - "picture"
  - "decoding"
  - "Safari"
  - "webp"
l1_check: "Boundary test asserting font-weight range, font aliases, <picture> WebP-first, no decoding='async'"
created_at: "2026-12-21"
---

# PM-011 · Local Font Weight Mismatches & Bare WebP Without Fallback

- **Severity**: P1 | **Domain**: `build-cache-assets` | **Origin**: Frontend Font & Image Optimization Red-Team
- **Trigger**: Switched `@font-face` to `local()` with single `font-weight: 500`/`600`, omitted `PingFang SC-Regular`, and used bare animated WebP with `decoding="async"` on first-paint loading splash.
- **Root Cause**: Legacy CSS referenced `PingFang SC-Regular` and mixed weights (`400`/`700`), causing fallback mismatches on Win/Linux; `decoding="async"` can flicker above-the-fold splash; Safari <14 breaks on bare animated WebP.
- **Fix Pattern**: Declare `font-weight: 100 900`, include all legacy aliases (`PingFang SC-Regular`) + `Noto Sans SC` fallback; wrap loading WebP layers in `<picture><source type="image/webp"/><img src="...png|gif"/></picture>` without `decoding="async"`.
- **Automated Gate**: Boundary test + Chrome CDP check (`ttf_requests == []`, `legacy_png_gif_loading_requests == []`).
