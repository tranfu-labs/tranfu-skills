---
id: PM-20261224-solana-rpc-wire-method-genesis-and-ata
domain: async-resilience
severity: P1
scope: stack
stack_tags:
  - solana
  - web3
status: active
cluster: solana-rpc-wire-and-cluster-truth
one_liner: "Raw Solana JSON-RPC clients fail with -32601 when sending SDK method getParsedTokenAccountsByOwner instead of getTokenAccountsByOwner+jsonParsed; proxy -dev hostnames can return Mainnet genesisHash; and omitting canonical ATA derivation or per-mint account validation corrupts spendable balances."
file_globs:
  - "**/*rpc*.ts"
  - "**/*wallet*.ts"
  - "**/*solana*.ts"
  - "**/*balance*.ts"
diff_patterns:
  - "getParsedTokenAccountsByOwner|getTokenAccountsByOwner|getGenesisHash|resolvePrimaryAta"
keywords:
  - "solana"
  - "json-rpc"
  - "getTokenAccountsByOwner"
  - "getParsedTokenAccountsByOwner"
  - "getGenesisHash"
  - "clusterScope"
  - "ATA"
  - "token2022"
l1_check: "partial: run_pr_gate.py:G13_FORBIDDEN_WIRE_METHOD (wire method literal warning; genesis/ATA/account validation enforced via unit tests & L2)"
created_at: "2026-12-24"
---

# PM-20261224 · Solana Raw JSON-RPC Wire Method, Proxy Genesis Verification, and Canonical ATA Validation

- **Severity**: P1 | **Domain**: `async-resilience` | **Scope**: `stack`
- **Trigger**: Building a pure-TypeScript Solana wallet-holdings and cluster-scoping core using raw `fetch` JSON-RPC instead of `@solana/web3.js` `Connection`, combined with hostname-based cluster heuristics and an optional primary-ATA resolver.
- **Root Cause**:
  1. Sent the JS SDK helper name `getParsedTokenAccountsByOwner` directly over JSON-RPC; standard Solana RPC nodes only implement `getTokenAccountsByOwner` with `{ encoding: 'jsonParsed' }` and return `-32601 Method not found` (masked when unit mocks accepted the wrong method string).
  2. Short-circuited `getGenesisHash` for proxy hostnames containing `-dev` (e.g. `rpc-dev.example.com`), even though dev-named proxies can route to Mainnet (`5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d`), and collapsed distinct private chains into a single bare `'custom'` cache bucket.
  3. Fell back to `accounts[0]` when `resolvePrimaryAta` was omitted, allowing auxiliary-only or reordered token accounts to spoof primary-ATA spendable balance; duplicated parsing across full/targeted/batch paths left `account.owner`, `parsed.type === 'account'`, `info.owner`, pubkey dedup, and per-mint program/decimals uniqueness unchecked.
- **Fix Pattern**:
  1. Centralize raw Solana RPC calls in one typed transport module using official wire method `getTokenAccountsByOwner` + `{ encoding: 'jsonParsed' }`, and assert raw `JSON.parse(fetchInit.body)` payloads across all entry points (full, targeted, batch).
  2. Short-circuit `getGenesisHash` ONLY for canonical foundation endpoints; verify all proxy/custom RPCs via `getGenesisHash` and partition private chains as `custom:<genesisHash>` (rejecting bare `'custom'`).
  3. Default primary ATA derivation to deterministic PDA calculation (`PublicKey.findProgramAddressSync` with `.toBytes()`); when unresolvable, set `primaryAtaResolution: 'unknown'` and `null` primary amounts rather than guessing `accounts[0]`. Share one strict validator across full, targeted, and batch paths enforcing `parsed.type === 'account'`, wallet ownership, program/mint validity, WSOL-only-SPL, pubkey uniqueness, and per-mint single-program/single-decimals consistency.
- **Automated Gate**: `run_pr_gate.py` (`G13_FORBIDDEN_WIRE_METHOD`) flags forbidden wire method literals in added code; pair with unit tests asserting serialized `JSON.parse(init.body)` payloads, `getGenesisHash` proxy override + `custom:<hash>` cache isolation, and malformed-account matrices across full/targeted/batch paths.
