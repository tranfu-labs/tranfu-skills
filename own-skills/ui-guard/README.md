---
description: Long-horizon UI consistency, UX hierarchy, and anti-drift guardian for repositories with an established design style and Storybook — anchoring to existing Primitives & a Canonical Benchmark, enforcing 5-slot pure-view stories with real play assertions, 6-way Chrome render/overflow/duplicate-story hard gates, and side-by-side visual blind review.
prompt_examples:
  - scene: Build a new page without drifting from the existing design system
    prompt: Use $ui-guard to build the new BatchWithdrawPageView anchored to WithdrawPageView, with a single canonical 5-slot Story, Chrome capture hard gate, and side-by-side visual blind review.
  - scene: Audit and fix a component's Storybook coverage and visual edge cases
    prompt: Use $ui-guard to add canonical 5-slot stories with play assertions for CoinbaseAddressTable and verify zero cell/row overflow in Chrome.
  - scene: Safely refine a shared Primitive without breaking sibling pages
    prompt: Use $ui-guard (L2) to add an opt-in neutral total tone to PlanPanel while keeping all sibling pages visually unchanged.
---

# UI Guard

Long-horizon UI consistency, UX hierarchy, and anti-drift workflow for repositories that already have an established design style and Storybook.

## What It Does

1. **Anchor First (L0 / L1 / L2)**: Locks changes to existing Primitives and one Canonical Benchmark Story; trivial <10-line tweaks take the L0 fast path.
2. **Controlled Implementation**: Enforces pure-view isolation, non-breaking opt-in changes to shared Primitives, single-focus primary CTA color, multi-account suffix preservation, and single canonical 5-slot ASCII stories with real anti-tautology `play` assertions.
3. **Deterministic 6-Way Hard Gate (`scripts/capture_stories.mjs`)**: Captures real Chrome screenshots (including React Aria / Portal modals) and fails hard on `consoleErrors`, `pageErrors`, `docOverflow`, `cellOverflows`, `brokenImages`, or `duplicateComponentStories`.
4. **Side-by-Side Visual & UX Blind Review**: Reviews real rendered screenshots side-by-side against the Canonical Benchmark.
