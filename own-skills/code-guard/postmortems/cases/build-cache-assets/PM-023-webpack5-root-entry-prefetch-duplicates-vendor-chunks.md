---
id: PM-023-webpack5-root-entry-prefetch-duplicates-vendor-chunks
domain: build-cache-assets
severity: P1
scope: stack
stack_tags:
  - webpack
status: active
cluster: webpack-chunkgraph
one_liner: "Prefetching page chunks via dynamic import() from a thin root entry outside the main shell forces Webpack 5 to duplicate large shared vendors into async page chunks; move prefetch under the shell and unify webpackChunkName."
file_globs:
  - "src/index.*"
  - "config-overrides.*"
  - "webpack.config.*"
diff_patterns:
  - "webpackChunkName"
  - "webpackPrefetch"
keywords:
  - "webpack"
  - "chunkgraph"
  - "webpackChunkName"
  - "duplicate chunk"
  - "prefetch"
  - "cold boot"
l1_check: "Async chunk size audit + cold-boot transfer check"
created_at: "2026-12-21"
---

# PM-023 · Webpack 5 Root-Entry Prefetch Duplicates `react-dom`/`antd` Across Async Chunks

- **Severity**: P1 | **Domain**: `build-cache-assets` | **Origin**: Webpack 5 Homepage Cold-Boot Optimization (`src/index.tsx` vs `src/application.tsx`)
- **Trigger**: Adding parallel dynamic `import('./pages/Index/PCHome')` / `import('./pages/Index/MBHome')` prefetch calls inside a thin root entry (`src/index.tsx`) that only dynamically imports `./application` (where `react-dom` and `antd` live), or using mismatched/omitted `webpackChunkName` annotations across two call sites.
- **Root Cause**:
  1. In Webpack 5's ChunkGraph, a dynamic `import()` child only inherits parent modules that exist in **every** chunk group reaching it. Reaching `MBHome` / `Index` directly from `src/index.tsx` (which lacks `react-dom` and `rc-dialog`) forces Webpack to duplicate `128 KB` of `react-dom` into `home-mb` and `79 KB` of `rc-dialog` into `home-index`.
  2. Referencing the same module from two entry paths without unified `/* webpackChunkName: "home-*" */` produces duplicate chunks (`4` chunks instead of `2`) and bloats initial download size.
- **Fix Pattern**:
  1. Place page/route prefetch helpers inside the main application shell (`src/application.tsx` / `mountApplication()`) that already owns `react-dom`, router, and UI kit chunks—never in the thin pre-shell `src/index.tsx`.
  2. Use identical `webpackChunkName` comments at every dynamic import site targeting the same page module, and keep viewport prefetch breakpoints strictly aligned with runtime device detection (`< 1200px`).
- **Automated Gate**: Post-build chunk size & count assertion (`ls -lh build/static/js/*home-*`: `home-index` ~`2.6K`, `home-mb` ~`5.4K`, `home-pc` ~`69K`; `PCHome`/`MBHome` chunk count == `2`) + Chrome CDP cold-boot JS transfer verification.
