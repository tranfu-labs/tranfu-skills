# PM-019 · Deferred Wallet Runtime & Lazy Modals Drop Implicit Shell / Background Behaviors

- **Severity**: P1 | **Domain**: `side-effects` | **Origin**: EVM DApp First-Load Optimization PR engineering acceptance review (`P2-01` & `P2-03`)
- **Trigger**: Deferring `AppKitProvider`/`Connect` on anonymous homepage and converting `<Subscription />` into a `LazyMountedModal`.
- **Root Cause**:
  1. `HeaderConnectSlot` fallback omitted the disconnected dropdown menu ("Clear cache") and `consumeWalletClearSuccess()` reload toast.
  2. Anonymous tabs lost `window.addEventListener('storage', ...)` login sync when another tab signed in.
  3. Non-home tool pages showed an empty blank `<div className="pre-load" />` for 22s when the wallet chunk stalled, with no spinner or timeout recovery.
  4. `<Subscription />` held a background `useEffect` that auto-cleared expired legacy subscription codes even when the modal was never opened.
- **Fix Pattern**:
  1. Audit every deferred component for **disconnected UI actions**, **mount-time toasts**, **cross-tab listeners**, and **background timers** before making it lazy.
  2. Keep anonymous Clear Cache dropdown + `consumeWalletClearSuccess()` in lightweight `HeaderConnectSlot` (lazy-load only the heavy confirmation `Modal`).
  3. Add lightweight cross-tab `storage` listener + visible `<Spin />` loading label + 12s `loadTimeoutMs` Retry/Reload recovery panel in `WalletRuntimeGate`.
  4. Move background legacy expiry cleanup into always-mounted `SubscriptionCodeSync` using a zero-polling `setTimeout` + `storage`/`visibilitychange`.
- **Automated Gate**: Unit tests in `test/unit/reviewRegressionFixes.test.tsx` + live Chrome CDP anonymous Clear Cache dropdown verification.
