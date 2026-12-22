---
id: PM-001-deleted-import-side-effect
domain: side-effects
severity: P0
scope: universal
stack_tags: []
status: active
cluster: deleted-import-side-effect
one_liner: "Removing an apparently unused static import can drop transitive top-level side effects (e.g. axios.defaults.timeout & interceptors) that other pages implicitly rely on."
file_globs:
  - "src/request/index.*"
  - "src/utils/index.*"
  - "src/main.*"
  - "src/index.*"
diff_patterns:
  - "^-\\s*import\\s+.*(request|utils|axios|moment|polyfill)"
keywords:
  - "axios"
  - "timeout"
  - "interceptor"
  - "barrel"
  - "side-effect"
  - "remove import"
  - "解耦"
l1_check: "partial: run_pr_gate.py:G4_DELETED_IMPORT_SIDE_EFFECT (WARN)"
created_at: "2026-12-21"
---

# PM-001 · Deleted Import Drops Transitive Top-Level Side Effects

- **Severity**: P0 | **Domain**: `side-effects` | **Origin**: Frontend Performance & Refactor Engineering Audit
- **Trigger**: Removed unused `import { fetchPricingQuote } from '@/request/pricing'` from shell component `HeaderStatusButton`.
- **Root Cause**: `request/pricing.ts` transitively imported `src/request/index.ts`, which executed `axios.defaults.timeout = 100000` and `axios.interceptors.request.use(...)` at module load time. Eight unrelated tool pages imported `axios` directly and implicitly depended on that global setup.
- **Fix Pattern**: Explicitly `import './request'` in the app entrypoint (`src/application.tsx`) with a boundary test asserting it stays present. Never hide global config inside barrel/leaf helper imports.
- **Automated Gate**: `scripts/run_pr_gate.py` (`G4_DELETED_IMPORT_SIDE_EFFECT`) scans transitive imports of every deleted static `import` for `axios.defaults`, `interceptors`, `setDefault`, `registerPlugin`, `window.*`, and `prototype.*`.
