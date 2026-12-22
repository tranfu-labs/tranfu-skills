---
id: PM-013-hardcoded-dep-copy-drift
domain: testing
severity: P2
severity_calibrated: true
scope: universal
stack_tags: []
status: active
cluster: dep-copy-contract
one_liner: "Copying static config out of a heavy third-party package to avoid boot-time import causes silent drift when the package upgrades unless guarded by a contract-alignment unit test."
file_globs:
  - "src/config/*"
diff_patterns:
  - "DEFAULT_.*CONFIG|DEFAULT_.*OPTIONS"
  - "contract.*align"
keywords:
  - "contract test"
  - "config drift"
  - "dep copy"
  - "upstream export"
  - "复制配置"
l1_check: "Contract unit test comparing local static config copy against upstream package export"
created_at: "2026-12-21"
---

# PM-013 · Static Copy of Third-Party Package Config Silently Drifts

- **Severity**: P1 | **Domain**: `testing` | **Origin**: Frontend Dependency Decoupling Red-Team
- **Trigger**: Extracted 5 default items out of a heavy third-party `@acme/ui-kit` package into `src/config/defaultItems.ts` to avoid bundling the full kit on boot.
- **Root Cause**: When the upstream UI kit upgrades later (adding/removing options), the static copy silently diverges from `OptionSelector`.
- **Fix Pattern**: Add a Jest contract test importing the upstream package directly (test-only, 0 prod bundle impact) asserting field-for-field structural parity.
- **Automated Gate**: Jest contract test (`defaultItems.test.ts`).
