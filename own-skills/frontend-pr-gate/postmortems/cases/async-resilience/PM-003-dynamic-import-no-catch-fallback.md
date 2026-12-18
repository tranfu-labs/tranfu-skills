# PM-003 · Dynamic import() Without .catch() Freezes UI or Leaks Rejections

- **Severity**: P0 | **Domain**: `async-resilience` | **Origin**: SPA First-Load Optimization Red-Team & Audit
- **Trigger**: Lazy-loaded `import('gsap')` for mobile sidebar drawer and `void loadChainSelector()` on hover without `.catch()`.
- **Root Cause**: If chunk fetch fails on flaky networks or deploy cutover, hover preloads fire unhandled promise rejections, and mobile drawers initialized with `display: 'none'` stay permanently stuck closed.
- **Fix Pattern**: Every hover/focus preload uses `.catch(() => {})`; every UI-critical `import()` provides a direct CSS/DOM fallback inside `.catch()` and calls `gsap.killTweensOf(...)` before animating.
- **Automated Gate**: `scripts/run_pr_gate.py` (`G3_DYNAMIC_IMPORT_NO_CATCH`).
