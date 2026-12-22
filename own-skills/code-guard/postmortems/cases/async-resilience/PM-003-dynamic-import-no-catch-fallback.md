---
id: PM-003-dynamic-import-no-catch-fallback
domain: async-resilience
severity: P0
scope: universal
stack_tags: []
status: compiled_to_l1
cluster: dynamic-import-catch
one_liner: "Dynamic import() for UI actions (e.g. mobile drawer animation) or hover preloads without .catch() causes unhandled promise rejections and permanently freezes UI controls on flaky networks."
file_globs:
  - "src/router/*"
  - "src/routes/*"
diff_patterns:
  - "^\\+.*\\bimport\\s*\\("
keywords:
  - "dynamic import"
  - "gsap"
  - "preload"
  - "onMouseEnter"
  - "drawer"
  - "移动端菜单"
l1_check: "run_pr_gate.py:G3_DYNAMIC_IMPORT_NO_CATCH"
created_at: "2026-12-21"
---

# PM-003 · Dynamic import() Without .catch() Freezes UI or Leaks Rejections

- **Severity**: P0 | **Domain**: `async-resilience` | **Origin**: Frontend Code-Splitting Red-Team & Audit
- **Trigger**: Lazy-loaded `import('gsap')` for mobile sidebar drawer and `void loadRegionSelector()` on hover without `.catch()`.
- **Root Cause**: If chunk fetch fails on flaky networks or deploy cutover, hover preloads fire unhandled promise rejections, and mobile drawers initialized with `display: 'none'` stay permanently stuck closed.
- **Fix Pattern**: Every hover/focus preload uses `.catch(() => {})`; every UI-critical `import()` provides a direct CSS/DOM fallback inside `.catch()` and calls `gsap.killTweensOf(...)` before animating.
- **Automated Gate**: `scripts/run_pr_gate.py` (`G3_DYNAMIC_IMPORT_NO_CATCH`).
