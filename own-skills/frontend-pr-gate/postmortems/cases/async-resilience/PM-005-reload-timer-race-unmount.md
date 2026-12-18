# PM-005 · Uncleaned setTimeout & Implicit Global @keyframes in Reload Buttons

- **Severity**: P1 | **Domain**: `async-resilience` | **Origin**: SPA First-Load Optimization Red-Team & Audit
- **Trigger**: Replaced `framer-motion` with `animation: rotate` and bare `setTimeout(() => setIsRotating(false), 600)` in `finally`.
- **Root Cause**: Rapid double-clicks let timer #1 stop click #2 early; closing Popover before 600ms triggers post-unmount `setState`; missing `catch` leaks RPC rejections; `rotate` relied implicitly on `public/index.html` inline `<style>`.
- **Fix Pattern**: Define scoped `@keyframes` in component `.less`, wrap async action in `try/catch/finally`, store `timerRef` + `mountedRef`, clear before re-scheduling and on unmount.
- **Automated Gate**: `scripts/run_pr_gate.py` (`G3_SETTIMEOUT_NO_CLEANUP`).
