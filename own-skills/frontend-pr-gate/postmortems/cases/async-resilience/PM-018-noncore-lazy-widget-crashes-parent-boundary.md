# PM-018 · Unisolated Non-Core Lazy Widget Crashes & Reloads Active Trading Pages on 503

- **Severity**: P1 | **Domain**: `async-resilience` | **Origin**: EVM DApp First-Load Optimization PR engineering acceptance review (`P1-03`)
- **Trigger**: Making sidebar `ClaimableAssetCard` lazy without a dedicated local `ErrorBoundary`, then returning HTTP 503 for its chunk while on `/zh-cn/batch-swap/bsc`.
- **Root Cause**:
  1. Uncaught chunk failure bubbled from `Sider` up to `App.tsx`'s outer `<ChunkErrorBoundary>`, which triggered `tryOneShotChunkReload()` (wiping user-entered BatchSwap parameters/imported wallets) and rendered a full-page error screen blocking the form.
  2. Creating `useMemo(() => lazy(loader), [v])` inside a child mounted under Suspense caused 42 repeated 503 fetches in 5s when parent Suspense re-rendered.
- **Fix Pattern**:
  1. Wrap every non-core chrome widget (`Sider` cards, ads, support widgets) in module-level `createRetryableLazy(loader)` + local `<ChunkErrorBoundary silent autoReloadOnChunkError={false}>` so a 503 hides only that widget (1 fetch, 0 page reload, 0 error alert).
  2. Tighten L1 gate so ONLY route tables (`src/router/index.*`) may inherit outer shell `ErrorBoundary`; layout chrome files (`MainLayout/Sider`, `Header`, etc.) must define a local boundary.
- **Automated Gate**: `run_pr_gate.py:G3_LAZY_NO_ERROR_BOUNDARY` + live Chrome CDP 503 fault-injection asserting `claimable_503_hits == 1`, `document_loads == 1`, `fatal_alerts == []`, and intact BatchSwap form inputs.
