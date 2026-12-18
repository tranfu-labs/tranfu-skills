# PM-013 · Static Copy of Third-Party Package Config Silently Drifts

- **Severity**: P1 | **Domain**: `testing` | **Origin**: SPA First-Load Optimization Red-Team
- **Trigger**: Extracted 5 hot chains out of `a heavy third-party UI kit` into `src/config/hotChains.ts` to avoid bundling the full kit on boot.
- **Root Cause**: When `a heavy third-party UI kit` upgrades later (adding/removing chains), the static copy silently diverges from `ChainSelector`.
- **Fix Pattern**: Add a Jest contract test importing the upstream package directly (test-only, 0 prod bundle impact) asserting field-for-field structural parity.
- **Automated Gate**: Jest contract test (`hotChains.test.ts`).
