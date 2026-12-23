---
id: PM-20261223-solana-tx-accounts-token2022-and-v1-data-limit
domain: side-effects
severity: P0
scope: stack
stack_tags:
  - web3
status: active
cluster: solana-tx-safety
one_liner: "Solana swap/sell executors fail or loop when undeclared auxiliary/multi-hop writable ATAs trip pre-sign guards, when Token-2022 TransferHook is rejected by extension name without checking programId, or when V1 versioned transactions omit loadedAccountsDataSizeLimit."
file_globs: []
diff_patterns:
  - "TransferHook|loadedAccountsDataSizeLimit|getAssociatedTokenAddress|sharedAccounts|Token-2022"
keywords:
  - "solana"
  - "ATA"
  - "writable account"
  - "multi-hop"
  - "sharedAccounts"
  - "Token-2022"
  - "TransferHook"
  - "V1 transaction"
  - "loadedAccountsDataSizeLimit"
  - "RPC simulation"
l1_check: "Buy-then-sell ATA replay, direct vs multi-hop writable-account diff, 3-state TransferHook unit test, and V1 RPC simulation loaded-bytes assertion"
created_at: "2026-12-23"
---

# PM-20261223 · Solana Writable ATA Guards, Disabled TransferHook False-Reject & V1 Data Load Limit

- **Severity**: P0 | **Domain**: `side-effects` | **Scope**: `stack` (`web3`)
- **Trigger**:
  1. First buy creates an auxiliary ATA; immediate sell lists it as writable without declaring its role, tripping pre-sign unexpected-writable-account guards (even at zero balance).
  2. Multi-hop swap borrows a wallet's existing intermediate ATA as writable, failing pre-sign checks while the scheduler classifies it as a transient quote error and retries endlessly, blocking downstream wallets.
  3. Token-2022 mint declares a `TransferHook` extension with no configured program ID, yet an extension-name allowlist wrongly rejects the swap.
  4. Migrating a transaction from V0 to V1 omits `loadedAccountsDataSizeLimit` (defaulting to 0 bytes in some envs), failing RPC simulation before the first business instruction.
- **Root Cause**:
  1. Route adapters omit auxiliary ATA declarations, and schedulers conflate permanent pre-sign account-validation errors with retryable quote failures.
  2. Mint validator checks extension names instead of decoding whether `TransferHook.programId` is actually enabled.
  3. V1 transaction builder inherits V0 compute-budget setup without explicitly setting account data load limit.
- **Fix Pattern**:
  1. Have route adapters declare auxiliary accounts; derive and verify ATAs by `(wallet, mint, tokenProgram)` and sell only target token balance; prefer shared-intermediate-account routing on multi-hop paths and separate account-validation failures from transient quote retries.
  2. Decode `TransferHook` extension config and pass mints whose hook program is unset; return the extension name only for unsupported active hooks.
  3. Explicitly set `loadedAccountsDataSizeLimit` in the shared V1 builder and verify simulated loaded bytes against node simulation.
- **Automated Gate**: Buy-then-sell replay (asserting auxiliary balance unchanged and tampered account rejected), direct vs multi-hop unsigned simulation, 3-state `TransferHook` test, and V1 serialized + simulated loaded-bytes test.
