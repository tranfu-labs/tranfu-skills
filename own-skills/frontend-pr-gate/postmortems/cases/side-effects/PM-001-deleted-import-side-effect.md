# PM-001 · Deleted Import Drops Transitive Top-Level Side Effects

- **Severity**: P0 | **Domain**: `side-effects` | **Origin**: SPA First-Load Optimization Audit
- **Trigger**: Removed unused `import { getTokenUsdtPrice } from '@/request/token'` from shell component `NetworkSelector`.
- **Root Cause**: `request/token.ts` transitively imported `src/request/index.ts`, which executed `axios.defaults.timeout = 100000` and `axios.interceptors.request.use(...)` at module load time. Eight unrelated tool pages imported `axios` directly and implicitly depended on that global setup.
- **Fix Pattern**: Explicitly `import './request'` in the app entrypoint (`src/application.tsx`) with a boundary test asserting it stays present. Never hide global config inside barrel/leaf helper imports.
- **Automated Gate**: `scripts/run_pr_gate.py` (`G4_DELETED_IMPORT_SIDE_EFFECT`) scans transitive imports of every deleted static `import` for `axios.defaults`, `interceptors`, `setDefault`, `registerPlugin`, `window.*`, and `prototype.*`.
