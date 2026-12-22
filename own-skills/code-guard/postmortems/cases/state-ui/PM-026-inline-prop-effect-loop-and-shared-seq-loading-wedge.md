---
id: PM-026-inline-prop-effect-loop-and-shared-seq-loading-wedge
domain: state-ui
severity: P1
scope: stack
stack_tags:
  - react
status: active
cluster: react-effect-seq
one_liner: "Stabilize inline array props against useEffect loops, track lastNotifiedItemRef separately for controlled onChange zeroing, and decouple active-query loading counters from shared stale-write seqRefs."
file_globs: []
diff_patterns:
  - "SeqRef"
  - "lastNotifiedItemRef"
  - "defaultItems\\s*=\\s*\\["
keywords:
  - "useEffect"
  - "infinite-loop"
  - "seqRef"
  - "loading-wedge"
  - "externalSeqRef"
  - "inline array prop"
l1_check: "Full test diff covering effect stability, controlled onChange, and concurrent loading counters"
created_at: "2026-12-21"
---

# PM-026 · Inline Array Prop Effect Loops, Controlled Reset Skipping `onChange`, and Shared Seq-Ref Loading Wedges

- **Severity**: P1 | **Domain**: `state-ui` | **Origin**: React Controlled Form & Async Panel Concurrency Blind Review (`FeatureFormModal`, `AccountInfoPanel`, `ItemSelector`)
- **Trigger**: Hardening account-switch state resets and concurrent data refresh race guards across controlled components and parent-child panels.
- **Root Cause**:
  1. Putting a callback derived from an inline array prop (`defaultItems={[mockItemA, mockItemB]}`) in `useEffect` deps and unconditionally calling `setState(newArray)` creates an infinite render loop (breaking existing tests and production forms).
  2. Resetting internal `selectedItem.amount` to `0` on account switch before the async load finishes breaks post-load sync checks like `item.amount !== selectedItem.amount` (`0 !== 0` is false), skipping parent `onChange(item)` so the parent form retains Account A's stale value when Account B has `0` or fails API fetch.
  3. Sharing a monotonic stale-write `seqRef` between parent and child (`externalSeqRef={itemsSeqRef}`) AND gating the parent's `finally { if (seqRef.current === reqSeq) setLoading(false) }` on that same ref causes `loading` to wedge permanently `true` whenever the child increments `externalSeqRef` mid-flight (e.g., user edits/clears input or toggles `inputMode`).
  4. Forgetting to include new render-affecting state (`hasFetchError`) in `useMemo` dependency arrays, or referencing `const` memo values in a `useEffect` dependency list declared above the `useMemo` (TDZ `ReferenceError`).
- **Fix Pattern**:
  1. Stabilize array props via content-equality ref memoization (`areItemListsEqual`) and bail out in state updaters (`prev => equal(prev, next) ? prev : next`).
  2. Track `lastNotifiedItemRef` separately from internal `selectedItem`, notify parent `onChange` immediately on account switch/sign-out when previously non-zero, and compare post-load values against `lastNotifiedItemRef`.
  3. **Always separate stale-write fencing (`seqRef`, shared between parent & child + per-item key/id snapshot) from in-flight loading state (`activeQueriesRef` reference counter incremented on start and unconditionally decremented in `finally`)**.
  4. Declare derived `useMemo` values before all `useEffect`s that read them, and include every rendered flag in JSX `useMemo` deps.
- **Automated Gate**: Full Jest suite diff (`selectionGuard.test.tsx` + `accountSwitch.test.tsx` + `panel.integration.test.tsx`) confirming 0 infinite loops, parent `onChange` receives `0` on Account A → Account B (429/0) & reset, and zero stuck loading flags.
