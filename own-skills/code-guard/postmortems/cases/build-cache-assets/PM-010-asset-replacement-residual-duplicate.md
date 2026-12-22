---
id: PM-010-asset-replacement-residual-duplicate
domain: build-cache-assets
severity: P1
scope: universal
stack_tags: []
status: compiled_to_l1
cluster: asset-residual
one_liner: "Replacing .png/.gif assets with .webp in main styles while missing a fallback/dark-mode selector causes duplicate downloads of both the old .png and new .webp."
file_globs:
  - "src/**/*.less"
  - "src/**/*.css"
  - "index.html"
  - "public/index.html"
diff_patterns:
  - "\\.webp"
  - "dark/bg"
keywords:
  - "webp"
  - "dark mode"
  - "duplicate image"
  - "background"
  - "暗色模式"
  - "重复加载"
l1_check: "run_pr_gate.py:G5_REPLACED_ASSET_RESIDUAL"
created_at: "2026-12-21"
---

# PM-010 · Missed CSS Selector Causes Duplicate PNG + WebP Download

- **Severity**: P1 | **Domain**: `build-cache-assets` | **Origin**: Frontend Asset Migration Engineering Audit
- **Trigger**: Replaced 3 occurrences of `bg.png` with `bg.webp` in `Index/index.less` but missed line 461 (`[data-theme="dark"] .home-route-fallback`).
- **Root Cause**: Manual diff inspection missed one selector; in dark mode the fallback downloaded 217 KB `dark/bg.png` before the mounted view downloaded 64 KB `dark/bg.webp`.
- **Fix Pattern**: After replacing any static asset, run repo-wide grep and verify `build/static/media/` emits zero copies of the replaced `.png`/`.gif`.
- **Automated Gate**: `scripts/run_pr_gate.py` (`G5_REPLACED_ASSET_RESIDUAL`).
