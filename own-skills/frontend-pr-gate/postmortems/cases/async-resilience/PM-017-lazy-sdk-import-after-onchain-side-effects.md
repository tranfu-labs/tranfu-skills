# PM-017 · Dynamic Protocol SDK Import Placed After On-Chain Approval / Permit2 Signing

- **Severity**: P0 | **Domain**: `async-resilience` | **Origin**: EVM DApp First-Load Optimization PR engineering acceptance review (`P1-02`)
- **Trigger**: Converting a heavy DEX SDK (`@pancakeswap/infinity-sdk`) from static import to `await import("./pancakeInfinity")` inside `buildUniversalRouterTrade`, placed right before `buildPancakeInfinitySwapTransaction` — AFTER `preparePermit2` (ERC-20 approve) and `buildPermit2Permits` (`signTypedData`).
- **Root Cause**: Static imports guaranteed SDK availability before any wallet interaction. Moving the dynamic import down to the call site reversed the lifecycle from `Load SDK -> Approve -> Sign -> Build` to `Approve -> Sign -> Load SDK -> Fail`, stranding users with spent approval gas and unused signatures on chunk failure.
- **Fix Pattern**: Always `await loadProtocolSdk()` at the **very start** of the routed branch (before ANY `ensurePermit2Approval`, `approveERC20`, `signTypedData`, or `sendTransaction`), and keep an injectable loader param for unit testing.
- **Automated Gate**: `run_pr_gate.py:G6_LAZY_IMPORT_AFTER_SIDE_EFFECT` blocks `await import(...)` appearing after approval/signing calls; unit test verifies `ensurePermit2Approval` and `signTypedData` are called **0 times** when the SDK loader rejects.
