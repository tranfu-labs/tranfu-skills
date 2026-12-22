---
id: PM-032-rollup-min-chunk-size-cross-locale-and-boot-contamination
domain: build-cache-assets
severity: P0
scope: stack
stack_tags:
  - vite
status: active
cluster: chunk-cache
one_liner: "Setting Rollup experimentalMinChunkSize (e.g. 100_000) merges small per-locale JSONs into entry or unrelated locale chunks, creating cross-locale static imports; isolate each locale explicitly in manualChunks and audit dist/assets/ import graphs for 0 cross-locale static edges."
file_globs:
  - "vite.config.ts"
  - "vite.config.js"
  - "src/i18n/index.*"
diff_patterns:
  - "experimentalMinChunkSize"
  - "manualChunks"
  - "feature-locales"
keywords:
  - "rollup"
  - "experimentalMinChunkSize"
  - "manualChunks"
  - "locale"
  - "cross-locale"
  - "dist"
  - "chunk-contamination"
l1_check: "Post-build dist/assets/ static ESM graph audit asserting 0 locale leaks in boot entry and 0 non-locale chunks statically importing locale-* chunks"
created_at: "2026-12-22"
---

# PM-032 · Rollup `experimentalMinChunkSize` Causes Cross-Locale Contamination & Boot Entry Inlining

- **Severity**: P0 | **Domain**: `build-cache-assets` | **Origin**: Vite/Rollup Multi-Locale Bundle Graph Blind Audit
- **Trigger**: Adding `experimentalMinChunkSize: 100_000` in `vite.config.ts` to reduce chunk count caused Rollup to inline 11 small `feature-locales/*.json` files (~335 KB) back into the boot entry chunk AND fold `es-es`/`pl-pl` locale strings plus shared UI Checkbox/Radio modules into `zh-hk-*.js` (370 KB), making unrelated business pages statically import Traditional Chinese. Separately, a single `import { formatAmount } from 'heavy-sdk'` inside `pricingHistory.ts` kept the heavy SDK statically reachable from boot, silently defeating the lazy `vendor-heavy-sdk` manualChunk rule.
- **Root Cause**:
  1. `experimentalMinChunkSize` greedily merges unrelated small async chunks across locale and UI boundaries regardless of dynamic import intent.
  2. Build checks only scanned entry bundle size and blacklists without inspecting the non-entry static import graph of `dist/assets/`.
- **Fix Pattern**:
  1. Remove `experimentalMinChunkSize` (never let Rollup merge locale chunks with UI or entry chunks).
  2. Explicitly assign `/src/i18n/(?:feature-)?locales/([^/]+)\.json$/` to `locale-${code}` in `manualChunks`.
  3. Sever incidental static utility imports from heavy SDKs on boot paths (e.g., replace a heavy SDK utility import with a small pure helper).
- **Automated Gate**: Post-build script verifying: (a) 0 locale strings in entry chunks, (b) every `locale-*.js` has `static_deps == []` and 0 non-locale importers, (c) `vendor-heavy-sdk` not in boot closure, (d) 0 circular ESM deps (Tarjan SCC).
