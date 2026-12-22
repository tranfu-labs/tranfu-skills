---
id: PM-012-selective-testing-hides-ast-and-alias-breaks
domain: testing
severity: P1
severity_calibrated: true
scope: universal
stack_tags: []
status: active
cluster: full-suite-testing
one_liner: "Running only hand-picked test suites misses breakage in AST-based source tests and path-alias (@/) resolution; always diff the FULL test suite against the base branch."
file_globs:
  - "jest.config.*"
  - "vitest.config.*"
  - "tsconfig*.json"
diff_patterns:
  - "^\\+.*from\\s+['\"]@/"
  - "moduleNameMapper"
keywords:
  - "jest"
  - "vitest"
  - "moduleNameMapper"
  - "path-alias"
  - "re-export"
  - "AST"
  - "全量测试"
l1_check: "diff_full_tests.py --generate-base (assert new_failures == [] and new_assertion_failures == [])"
created_at: "2026-12-21"
---

# PM-012 · Selective Testing Misses AST Source Tests & Jest Path Alias Breaks

- **Severity**: P0 | **Domain**: `testing` | **Origin**: Frontend Testing & Refactor Engineering Audit
- **Trigger**: Ran only 6 hand-picked Jest files; missed 3 broken suites (167 tests).
- **Root Cause**: `dataClient.ts` used `@/utils/numberFormat` (Jest lacked `@/` `moduleNameMapper`), and two legacy tests (`selection.test.tsx`, `amountHandlers.test.ts`) parsed `src/utils/index.ts` with TypeScript AST to extract `multip`/`dividedBy` directly instead of importing re-exports.
- **Fix Pattern**: Use relative imports for internal leaf helpers in Jest-tested modules, update AST test paths when extracting functions, and ALWAYS run full test suite diff against `origin/main`.
- **Automated Gate**: `scripts/diff_full_tests.py` (assert `new_failures == []`).
