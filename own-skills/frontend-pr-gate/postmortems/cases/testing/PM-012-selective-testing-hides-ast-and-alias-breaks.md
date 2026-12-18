# PM-012 · Selective Testing Misses AST Source Tests & Jest Path Alias Breaks

- **Severity**: P0 | **Domain**: `testing` | **Origin**: SPA First-Load Optimization Audit
- **Trigger**: Ran only 6 hand-picked Jest files; missed 3 broken suites (167 tests).
- **Root Cause**: `helius.ts` used `@/utils/numberFormat` (Jest lacked `@/` `moduleNameMapper`), and two legacy tests (`selection.test.tsx`, `liquidityAmountHandlers.test.ts`) parsed `src/utils/index.ts` with TypeScript AST to extract `multip`/`dividedBy` directly instead of importing re-exports.
- **Fix Pattern**: Use relative imports for internal leaf helpers in Jest-tested modules, update AST test paths when extracting functions, and ALWAYS run full test suite diff against `origin/main`.
- **Automated Gate**: `scripts/diff_full_tests.py` (assert `new_failures == []`).
