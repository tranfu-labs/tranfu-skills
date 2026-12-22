---
id: PM-009-splitchunks-maxsize-and-vendor-coupling
domain: build-cache-assets
severity: P1
scope: stack
stack_tags:
  - webpack
status: active
cluster: webpack-splitchunks
one_liner: "Webpack splitChunks maxSize:500000 shatters apps into 26-41 shards, while setting vendors minChunks:2 welds node_modules to src/ app code and busts 90% of returning-user cache on every deploy."
file_globs:
  - "config-overrides.*"
  - "webpack.config.*"
diff_patterns:
  - "splitChunks"
  - "maxSize"
  - "cacheGroups"
keywords:
  - "webpack"
  - "splitChunks"
  - "maxSize"
  - "vendors"
  - "minChunks"
  - "cacheGroups"
  - "碎包"
l1_check: "Build audit verifying boot chunk count, pure src/ chunk size, and vendor separation"
created_at: "2026-12-21"
---

# PM-009 · Webpack splitChunks Fragmentation vs Vendor-App Cache Coupling

- **Severity**: P1 | **Domain**: `build-cache-assets` | **Origin**: Webpack Bundle Optimization Red-Team
- **Trigger**: Legacy `maxSize: 500000` shattered boot into 26 chunks (41 route fan-out). Removing it while keeping `vendors.minChunks: 2` welded 973 KiB of `node_modules` to `src/App.tsx`.
- **Root Cause**: `maxSize` ignores `maxAsyncRequests`; conversely, `minChunks: 2` prevents entry-only `node_modules` from splitting out of the app chunk, invalidating returning-user cache on every 1-line UI edit.
- **Fix Pattern**: Keep `chunks: 'async'`, drop `maxSize`, set `defaultVendors: false`, `minSize: 150000`, `maxAsyncRequests: 10`, and `vendors: { test: /[\/]node_modules[\/]/, minChunks: 1, minSize: 100000, reuseExistingChunk: true }` (no fixed `name` on async vendors!).
- **Automated Gate**: Build audit verifying boot chunk count, pure `src/` chunk isolation, and zero vendor duplication.
