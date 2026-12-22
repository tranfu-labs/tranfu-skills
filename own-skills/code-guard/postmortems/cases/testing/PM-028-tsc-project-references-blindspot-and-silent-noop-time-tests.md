---
id: PM-028-tsc-project-references-blindspot-and-silent-noop-time-tests
domain: testing
severity: P1
scope: stack
stack_tags:
  - typescript
status: active
cluster: ts-project-refs-tests
one_liner: "In repos with tsconfig Project References, bare `tsc --noEmit` exits 0 without checking app code (always run `tsc --noEmit -p <ref_tsconfig>` for each entry in `references[].path`, never combine `-b` with `--noEmit`), and never guard time-based tests with `if (!expired) return;` — use deterministic fake timers."
file_globs:
  - "tsconfig*.json"
  - "test/*.test.*"
  - "src/**/*.test.*"
diff_patterns:
  - "if\\s*\\(!.*expired.*\\)\\s*return"
  - "tsc\\s+--noEmit"
  - "ReturnType<typeof setTimeout>"
keywords:
  - "tsc"
  - "tsconfig.app.json"
  - "project-references"
  - "fake-timers"
  - "noop-test"
  - "typecheck"
l1_check: "partial: G8_TYPECHECK_FAILED (tsc --noEmit -p <ref>); silent no-op time test stays active in L2"
created_at: "2026-12-21"
---

# PM-028 · `tsc --noEmit` Project-References Blindspot & Silent No-Op Time-Based Unit Tests

- **Severity**: P1 | **Domain**: `testing` | **Origin**: TypeScript Project References & Vitest Time-Test Acceptance Review
- **Trigger**:
  1. Running bare `npx tsc --noEmit` on a Vite + React repo whose root `tsconfig.json` has `"files": []` and `"references": [{ "path": "./tsconfig.app.json" }]` exited 0 with empty output, hiding 3 PR-introduced TS errors (`setModalOpen({ visible: false })` missing `type`, `window.setTimeout` assigned to `ReturnType<typeof setTimeout>`).
  2. An expiry unit test wrote `if (!expiredConfig) return;` against live config dates (all expiring in 2027), causing the test to silently pass with 0 assertions executed.
- **Root Cause**:
  1. `tsc --noEmit` does not typecheck referenced projects unless `-b` or `-p tsconfig.app.json` is passed.
  2. Early-returning when dynamic fixture data doesn't satisfy a wall-clock condition turns a regression test into a permanent no-op.
- **Fix Pattern**:
  1. Always inspect root `tsconfig.json` for `"references"` and run `npx tsc -p tsconfig.app.json --noEmit` diffed against `git merge-base HEAD origin/<main>` (requiring **0 new diagnostics** in PR-touched files).
  2. For expiry / schedule / timeout tests, assert fixture presence (`expect(timedConfig).toBeDefined()`) and pin deterministic clocks with `vi.useFakeTimers()` + `vi.setSystemTime(endTimeMs ± delta)` (covering both already-expired-on-mount and expires-while-open paths).
- **Automated Gate**: Merge-base `tsc -p tsconfig.app.json --noEmit` diff check + deterministic fake-timer tests with explicit `expect(...)` counts.
