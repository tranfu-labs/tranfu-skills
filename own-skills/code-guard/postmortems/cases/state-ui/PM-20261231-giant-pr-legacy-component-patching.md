---
id: PM-20261231-giant-pr-legacy-component-patching
domain: state-ui
severity: P1
scope: universal
stack_tags: []
status: active
cluster: strangler-vertical-slice
one_liner: "Bundling orthogonal workstreams into a giant PR and patching flags directly inside >500-line legacy components causes multi-round regression churn; split 1 PR per vertical capability and extract a 0-UI pure state machine before thinly wiring pages."
file_globs: []
diff_patterns:
  - "pauseRef\\.current|isStopRequested\\.current|retryVersion"
keywords:
  - "refactor"
  - "巨型组件"
  - "大PR"
  - "拆分PR"
  - "绞杀者"
  - "strangler"
  - "耦合"
  - "状态机"
  - "optimization"
  - "patch"
  - "多页面"
  - "vertical slice"
l1_check: "Pure state-machine invariant unit tests + 1 PR per vertical slice (<=15 code files)"
created_at: "2026-12-31"
---

# PM-20261231 · Patching Giant Legacy Components Inside Bundled Multi-Stream PRs Causes Multi-Round Regression Churn

- **Severity**: P1 | **Domain**: `state-ui` | **Scope**: `universal`
- **Trigger**: Bundling multiple orthogonal workstreams (e.g., static media, caching, i18n, lazy boundaries, RPC, and multi-page business flows) into one large PR (>15 code files) while patching stop/retry/unknown-state flags directly inside giant (>500-line) legacy UI components.
- **Root Cause**:
  1. Orthogonal streams share one review/merge gate, so a single edge defect blocks the entire PR and cross-stream fixes inadvertently expose hidden couplings (e.g., `resetKey` + `retryVersion` double-retry amplification, or pre-step unknown states leaking into main executed counts).
  2. Adding `ref` flags and scattered `if (stopped)` / `try/catch` patches inside giant closures increases nesting and leaves sibling pages inconsistent (fixing one page misses another), making the codebase heavier rather than cleaner.
- **Fix Pattern**:
  1. Enforce **1 PR = 1 vertical capability** (target <= 15 non-test code files); split zero-risk asset/cache wins from runtime/state-machine changes.
  2. Apply the **Strangler Fig rule** on >500-line legacy components: extract a zero-UI, pure TypeScript state machine / execution primitive in a standalone PR with exhaustive invariant unit tests FIRST, then thinly wire one page per PR while deleting legacy inline patches.
  3. Define 2-3 hard invariants before coding (e.g., "1 Retry = max 1 fetch", "0 submits on pre-submit stop", "unknown receipt never counts as failure") and lock them in unit tests.
- **Automated Gate**: `code-guard` Pre/Post tiering (`detect_stack.py` / `run_pr_gate.py`) + pure state-machine invariant unit tests before page wiring.
