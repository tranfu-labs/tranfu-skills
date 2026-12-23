---
id: PM-046-fixed-point-precision-and-unit-binding
domain: state-ui
severity: P0
scope: universal
stack_tags: []
status: active
cluster: precision-money-units
one_liner: "Scaling decimal strings via Number()/parseFloat() drops least-significant digits beyond 2^53-1; unbounded max-amount subtraction produces negatives; unquoted raw quantities get labeled in target currency; and micro-unit integers get treated as whole units."
file_globs: []
diff_patterns:
  - "(?:Number|parseFloat)\\s*\\([^)]+\\)\\s*\\*\\s*(?:10\\s*\\*\\*|Math\\.pow|1e[689])|maxAvailable|parseUnits|decimals"
keywords:
  - "BigInt"
  - "precision"
  - "fixed-point"
  - "decimals"
  - "Number"
  - "parseFloat"
  - "negative max"
  - "currency label"
  - "micro-unit"
  - "batch byte overflow"
  - "leaderboard valuation"
  - "price snapshot"
  - "高精度"
  - "定点数"
l1_check: "run_pr_gate.py:G11_FLOAT_DECIMAL_SCALING + boundary unit tests for >2^53-1 decimal strings, balance < fee clamp, missing quote unit display, and serialized batch byte limit"
created_at: "2026-12-22"
---

# PM-046 · Floating-Point Precision Loss, Negative Max Clamp, Unbound Currency Units & Batch Size Overflow

- **Severity**: P0 | **Domain**: `state-ui` | **Scope**: `universal`
- **Trigger**: Converting `100000000.000000001` at 9 decimals via `Number(s) * 10 ** 9` loses 1 base unit; clicking "Max" when `balance < reservedFee` fills a negative number; missing FX/asset quote displays raw token count under `$`/target currency; 6-decimal micro-unit counts (`2500000`) are logged as `2500000` whole units instead of `2.5`; or re-merging pre-split instructions overflows serialized payload byte limits.
- **Root Cause**:
  1. IEEE-754 `Number` has only 53 bits of significand (~15–17 decimal digits), truncating low digits before integer conversion.
  2. Max-amount calculation omits `max(0, balance - fee)` clamping; UI renders numbers without binding unit + quote-conversion state; adapter layers fail to convert fixed-point micro-units once at the boundary.
  3. Preview builder re-merges pre-batched instructions into a single message without checking serialized byte length.
- **Fix Pattern**:
  1. Parse decimal strings strictly by string splitting + right-padding to `decimals` and converting directly to `BigInt` (guarded by `G11_FLOAT_DECIMAL_SCALING`).
  2. Compute `maxAvailable = balance > fee ? balance - fee : 0n` in base units and block zero submission.
  3. Bind amount, unit, and quote provenance in one typed object (show raw unit or unknown when quote is missing; never fabricate historical cost with spot prices; convert micro-units once at the API boundary). Keep leaderboard aggregations and detail views aligned on sample window, valuation coverage, and price-snapshot timestamp (explicitly distinguishing valued, estimated, and unpriced records).
  4. Preserve batch boundaries, validate serialized byte lengths, and fall back to sequential signing when batch limits are exceeded.
- **Automated Gate**: `run_pr_gate.py:G11_FLOAT_DECIMAL_SCALING` + unit tests for `100000000.000000001` (9 decimals), `balance = fee - 1 / fee / fee + 1`, missing quote, micro-unit conversion, and max serialized byte boundary.
