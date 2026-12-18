# PM-009 · Webpack splitChunks Fragmentation vs Vendor-App Cache Coupling

- **Severity**: P1 | **Domain**: `build-cache-assets` | **Origin**: Webpack 5 Bundling Audit
- **Trigger**: Legacy `maxSize: 500000` shattered boot into 26 chunks (41 route fan-out). Removing it while keeping `vendors.minChunks: 2` welded 973 KiB of `node_modules` to `src/App.tsx`.
- **Root Cause**: `maxSize` ignores `maxAsyncRequests`; conversely, `minChunks: 2` prevents entry-only `node_modules` from splitting out of the app chunk, invalidating returning-user cache on every 1-line UI edit.
- **Fix Pattern**: Keep `chunks: 'async'`, drop `maxSize`, set `defaultVendors: false`, `minSize: 150000`, `maxAsyncRequests: 10`, and `vendors: { test: /[\/]node_modules[\/]/, minChunks: 1, minSize: 100000, reuseExistingChunk: true }` (no fixed `name` on async vendors!).
- **Automated Gate**: Build audit verifying boot chunk count, pure `src/` chunk isolation, and zero vendor duplication.
