---
id: PM-20261223-solana-wsol-accounting-and-attribution-roles
domain: state-ui
severity: P1
scope: stack
stack_tags:
  - web3
status: active
cluster: solana-accounting
one_liner: "Solana balance monitors and trade indexers misclassify own-WSOL wraps as external spend, miss sponsored trades using multisigAuthority, or misattribute swaps from mere read-only account references."
file_globs: []
diff_patterns:
  - "SyncNative|CloseAccount|multisigAuthority|WSOL|feePayer"
keywords:
  - "solana"
  - "WSOL"
  - "SyncNative"
  - "CloseAccount"
  - "multisigAuthority"
  - "attribution"
  - "read-only account"
  - "SPL Token"
  - "balance reconciliation"
  - "Memo"
l1_check: "Replay tests for WSOL wrap/close (plus third-party refund negative case), authority vs multisigAuthority sole-signer matching, and read-only/zero-transfer attribution counterexamples"
created_at: "2026-12-23"
---

# PM-20261223 · Solana WSOL Internal Transfer Accounting & Swap Attribution Role Verification

- **Severity**: P1 | **Domain**: `state-ui` | **Scope**: `stack` (`web3`)
- **Trigger**:
  1. Buy transactions wrapping SOL into the wallet's own WSOL account trigger unclassified external-spend alerts that block subsequent tasks.
  2. Sponsored trades whose parsed SPL Token transfer uses `multisigAuthority` + `signers[]` instead of `authority` lose their source attribution tag.
  3. Swaps that only include a settlement address as a read-only account key get falsely attributed to that channel (while requiring the channel to pay gas misses user-paid trades).
- **Root Cause**:
  1. Spend monitor inspects raw SOL transfer without correlating WSOL account owner, `SyncNative`, and `CloseAccount` refund destination.
  2. Attribution parser reads only `authority`, and channel detection checks address presence instead of verifying signer/payer/transfer roles.
- **Fix Pattern**:
  1. Exclude WSOL transfers as internal ONLY when owner, `SyncNative`, and `CloseAccount` refund destination all match the wallet (still flagging third-party refunds).
  2. Support `multisigAuthority` strictly on verified route versions where payer, authority, and the sole signer match.
  3. Verify swap success first; for sponsored paths require settlement signer + fee payer + transfer auth, and for user-paid paths verify request Memo + positive debit from same input account + recipient balance delta.
- **Automated Gate**: Replay suite covering own-WSOL vs third-party refund, `authority` vs `multisigAuthority` (with wrong/extra signer counterexamples), and read-only reference / zero-amount / unrelated-transfer attribution negatives.
