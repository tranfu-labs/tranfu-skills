# PM-021 · Barrel Bypass Breaking `vi.mock`, Vite `manualChunks` Barrel Pull-In & Cloudflare `_headers` Stacking

- **Severity**: P1 | **Domain**: `build-cache-assets` | **Origin**: EVM DApp First-Load Optimization PR V3/V7/V9 & full Vitest verification
- **Trigger**: (a) Switching `SEOManager`/`Sider`/`Header` from `@/hooks` to `@/hooks/useChainConfigInfo`; (b) using package-name `manualChunks` on `antd`/`viem`/`wagmi`/`@reown`; (c) pinning `commonjsHelpers` into `vendor-utils` alongside `react-i18next`; (d) overriding `/*` `no-cache` in Cloudflare Pages `public/_headers`.
- **Root Cause**:
  1. Six upstream SEO/Layout Vitest suites mocked `vi.mock('@/hooks')` without wrapping in Redux `<Provider>`; bypassing `@/hooks` broke all 6 suites even though `src/hooks/index.ts` only had 1 heavy import (`PlatformAuthContext` -> easily pointed to lightweight `platformAuthContextBase`).
  2. Package-name `manualChunks` pulls dynamically imported submodules of barrel SDKs into eager boot chunks (+852 KiB regression in V3).
  3. Pinning Rollup's `commonjsHelpers` into a chunk importing React creates a circular chunk evaluation crash (`TypeError: createContext` in real Chrome).
  4. Cloudflare Pages `_headers` rules accumulate rather than replace; subpath rules must include `! Cache-Control` before setting a new `Cache-Control`.
- **Fix Pattern**:
  1. Prefer decoupling heavy imports **inside** shared barrels (`src/hooks/index.ts`) over rewriting consumer import paths that tests mock; always run full-repo test diff (`diff_full_tests.py`).
  2. Guard `manualChunks` with Rollup `getModuleInfo` static-reachability walk, never pin `commonjsHelpers` with React, and run a post-build static JS chunk circular-dependency check.
  3. Use explicit `! Cache-Control` overrides on `/assets/*`, `/img/*`, `/fonts/*` in `public/_headers`.
- **Automated Gate**: `diff_full_tests.py` (0 new failures across all 360 test files) + post-build 0-cycle JS chunk graph verifier.
