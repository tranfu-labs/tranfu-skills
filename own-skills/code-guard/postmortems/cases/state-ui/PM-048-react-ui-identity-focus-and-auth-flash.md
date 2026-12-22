---
id: PM-048-react-ui-identity-focus-and-auth-flash
domain: state-ui
severity: P1
scope: stack
stack_tags:
  - react
status: active
cluster: react-ui-state
one_liner: "React UI regressions from shared non-unique row keys, un-memoized TanStack Table columns destroying focus on modal close, auth-restore login flashes, bypassed form/Zod error mappers, unscoped global CSS, and single-char/double-click async UI traps."
file_globs: []
diff_patterns:
  - "useReactTable|columns\\s*:\\s*\\[|safeParse|isAuthenticated|transform.*transition"
keywords:
  - "React"
  - "TanStack Table"
  - "useMemo columns"
  - "focus lost"
  - "auth flash"
  - "login flash"
  - "Zod safeParse"
  - "duplicate row key"
  - "global CSS leak"
  - "min-length search"
  - "slider animation"
  - "color contrast"
l1_check: "Component tests for composite row selection, DOM node focus preservation after Escape, auth restore mount count == 1, shared Zod field error mapping, and min-length search guard"
created_at: "2026-12-22"
---

# PM-048 · React UI Identity, Focus Loss, Auth Flash, Shared Form Validation & Style Isolation

- **Severity**: P1 | **Domain**: `state-ui` | **Scope**: `stack` (`react`)
- **Trigger**: Clicking one row highlights sibling rows in the same batch; closing a table detail modal via `Escape` loses focus on the trigger button; refreshing an authenticated page briefly flashes Login and double-mounts the workspace; secondary "Save as preset" entrypoint displays raw Zod JSON errors; or migrating storefront global CSS alters admin table styles.
- **Root Cause**:
  1. List selection/dedupe uses shared batch ID or non-unique display name instead of a composite key (`opId + account + source + leg` or `network + address`).
  2. Recreating `columns` / cell renderers inline on every render causes TanStack Table to unmount/remount the trigger button on modal state toggle, detaching the focused DOM node.
  3. Auth state collapses `restoring` into `unauthenticated`, flashing login and triggering duplicate workspace mounts; secondary form submit paths bypass the shared `safeParse` field error mapper; search boxes fire on 1 char when API requires >= 2; initial batch data goes straight to rendered list leaving scroll playback queue empty; newly mounted slider indicators animate from `x=0` before initial positioning; host theme background breaks 4.5:1 button contrast.
- **Fix Pattern**:
  1. Use composite unique keys for selection & dedupe; memoize table `columns` and callbacks with `useMemo` so trigger button DOM identity persists across modal open/close.
  2. Model auth explicitly as `restoring | authenticated | unauthenticated` with a single gatekeeper; share `safeParse` + field error mapping across all save entrypoints; enforce API min-length before searching and close select modals immediately from already-loaded row data.
  3. Scope storefront CSS to its root container; position indicator sliders with transitions disabled before enabling `transform` transitions; validate foreground + background contrast together.
- **Automated Gate**: React component tests asserting composite selection, `document.activeElement === triggerBtn` after `Escape`, single workspace mount across swapped auth/restore order, and shared Zod field-error rendering.
