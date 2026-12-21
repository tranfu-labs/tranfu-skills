# PM-016 · Hand-Rolled JSON-RPC Fee Queries Drift from `ethers.getFeeData()` on Zero Values & Partial Failures

- **Severity**: P0 | **Domain**: `state-ui` | **Origin**: EVM DApp First-Load Optimization PR engineering acceptance review (`P1-01`)
- **Trigger**: Replacing `ethers.getFeeData()` with raw `fetch()` JSON-RPC calls to remove `ethers` from boot bundle, then running against EIP-1559 chains where RPC returns `eth_maxPriorityFeePerGas = 0x0`, `baseFeePerGas = 0x0`, or `eth_gasPrice` errors.
- **Root Cause**:
  1. Checking `rawPriority > 0n ? rawPriority : 1 gwei` overwrote legal explicit `0n` priority fees with `1 gwei`, inflating `maxFeePerGas` & derived `maxPriorityFeePerGas` by +50% vs `master` (`ethers v6` checks `priorityFee != null`).
  2. Awaiting `eth_gasPrice` sequentially before `eth_getBlockByNumber` aborted EIP-1559 updates whenever `eth_gasPrice` errored (`ethers v6` catches `eth_gasPrice` independently).
  3. Coalescing `maxFeePerGas = gasPrice` inside the RPC helper when `baseFee = 0x0` caused downstream `new BigNumber(fees.maxFeePerGas || '0').multipliedBy(0.66)` to emit 66% of `gasPrice` instead of `'0'` (`ethers v6` returns `maxFeePerGas: null`).
  4. Issuing 3 separate HTTP calls instead of 1 JSON-RPC batch POST tripled RPC pressure and lacked in-flight overlap / `AbortController` guards.
- **Fix Pattern**:
  1. Return `{ gasPrice: bigint | null, maxFeePerGas: bigint | null, maxPriorityFeePerGas: bigint | null }` matching `ethers v6`: compute EIP-1559 only when `baseFee !== null && baseFee > 0n`, preserve `rawPriority !== null ? rawPriority : 1_000_000_000n`.
  2. Send 1 JSON-RPC batch HTTP POST with transparent fallback to `Promise.allSettled` single calls if an RPC rejects batching, propagating HTTP 429 rate-limit errors first.
  3. Guard 10s interval polls with `inFlightRef` + `AbortController` cleanup on chain switch/unmount.
- **Automated Gate**: Unit tests in `test/unit/chunkErrorBoundary.test.tsx` & `test/unit/reviewRegressionFixes.test.tsx` asserting bit-for-bit parity with `master` across all 5 RPC edge cases + batch/single fallback.
