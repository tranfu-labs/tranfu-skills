---
id: PM-018-noncore-lazy-widget-crashes-parent-boundary
domain: async-resilience
severity: P1
scope: stack
stack_tags:
  - react
status: active
cluster: lazy-error-boundary
one_liner: "Lazy-loading a non-core layout widget (e.g. sidebar card) without its own silent local ErrorBoundary lets a 503 bubble to the outer page boundary, reloading and wiping active forms; per-mount useMemo(lazy) also causes 40+ retry storms."
file_globs:
  - "src/router/*Layout*"
  - "src/components/*Sider*"
  - "src/components/*Header*"
diff_patterns:
  - "useMemo\\(\\s*\\(\\)\\s*=>\\s*(React\\.)?lazy"
  - "SidebarWidget"
keywords:
  - "Sider"
  - "ErrorBoundary"
  - "non-core"
  - "retry storm"
  - "侧栏卡片"
l1_check: "partial: run_pr_gate.py:G3_LAZY_NO_ERROR_BOUNDARY (useMemo/render-body lazy & missing local boundary); isolating non-core lazy widget from an existing outer ErrorBoundary stays active in L2"
created_at: "2026-12-21"
---

# PM-018 · Unisolated Non-Core Lazy Widget Crashes & Reloads Active Form Pages on 503

- **Severity**: P1 | **Domain**: `async-resilience` | **Origin**: Frontend First-Load Optimization PR Acceptance Review
- **Trigger**: Making a non-core sidebar widget (`SidebarWidget`) lazy without a dedicated local `ErrorBoundary`, then returning HTTP 503 for its chunk while on `/zh-cn/dashboard/feature`.
- **Root Cause**:
  1. Uncaught chunk failure bubbled from `Sider` up to `App.tsx`'s outer `<ChunkErrorBoundary>`, which triggered `tryOneShotChunkReload()` (wiping user-entered `FeatureForm` parameters and draft state) and rendered a full-page error screen blocking the form.
  2. Creating `useMemo(() => lazy(loader), [v])` inside a child mounted under Suspense caused 42 repeated 503 fetches in 5s when parent Suspense re-rendered.
- **Fix Pattern**:
  1. Wrap every non-core chrome widget (`Sider` cards, ads, support widgets) in module-level `createRetryableLazy(loader)` + local `<ChunkErrorBoundary silent autoReloadOnChunkError={false}>` so a 503 hides only that widget (1 fetch, 0 page reload, 0 error alert).
  2. Tighten L1 gate so ONLY route tables (`src/router/index.*`) may inherit outer shell `ErrorBoundary`; layout chrome files (`MainLayout/Sider`, `Header`, etc.) must define a local boundary.
- **Automated Gate**: `run_pr_gate.py:G3_LAZY_NO_ERROR_BOUNDARY` + live Chrome CDP 503 fault-injection asserting `widget_503_hits == 1`, `document_loads == 1`, `fatal_alerts == []`, and intact `FeatureForm` inputs.
