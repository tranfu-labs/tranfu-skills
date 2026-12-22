---
id: PM-005-reload-timer-race-unmount
domain: async-resilience
severity: P1
scope: universal
stack_tags: []
status: active
cluster: timer-cleanup
one_liner: "Using bare setTimeout in async click handlers without ref-based clearTimeout, unmount cleanup, try/catch, and local @keyframes causes rapid-click stop races, post-unmount setState, and fragile animations."
file_globs:
  - "src/components/**/*Reload*"
  - "src/components/**/*Refresh*"
diff_patterns:
  - "^\\+.*setTimeout\\s*\\("
  - "^\\+.*animation:.*rotate"
keywords:
  - "setTimeout"
  - "clearTimeout"
  - "keyframes"
  - "framer-motion"
  - "刷新动画"
l1_check: "partial: run_pr_gate.py:G3_SETTIMEOUT_NO_CLEANUP (bare/missing clearTimeout); React unmount cleanup, try/catch & @keyframes animation stay active in L2"
created_at: "2026-12-21"
---

# PM-005 · Uncleaned setTimeout & Implicit Global @keyframes in Reload Buttons

- **Severity**: P1 | **Domain**: `async-resilience` | **Origin**: Frontend UI Refactor Red-Team & Audit
- **Trigger**: Replaced `framer-motion` with `animation: rotate` and bare `setTimeout(() => setIsRotating(false), 600)` in `finally`.
- **Root Cause**: Rapid double-clicks let timer #1 stop click #2 early; closing Popover before 600ms triggers post-unmount `setState`; missing `catch` leaks async API rejections; `rotate` relied implicitly on `public/index.html` inline `<style>`.
- **Fix Pattern**: Define scoped `@keyframes` in component `.less`, wrap async action in `try/catch/finally`, store `timerRef` + `mountedRef`, clear before re-scheduling and on unmount.
- **Automated Gate**: `scripts/run_pr_gate.py` (`G3_SETTIMEOUT_NO_CLEANUP`).
