# ui-guard

Long-horizon UI consistency, UX hierarchy, and anti-drift workflow for repositories that already have an established design style and Storybook.

## What It Does

1. **Anchor First (L0 / L1 / L2)**: Locks changes to existing Primitives and one Canonical Benchmark Story; trivial <10-line tweaks take the L0 fast path.
2. **Controlled Implementation**: Enforces pure-view isolation, non-breaking opt-in changes to shared Primitives, single-focus primary CTA color, multi-account suffix preservation, and single canonical 5-slot ASCII stories with real anti-tautology `play` assertions.
3. **Deterministic 6-Way Hard Gate (`scripts/capture_stories.mjs`)**: Captures real Chrome screenshots (including React Aria / Portal modals) and fails hard on `consoleErrors`, `pageErrors`, `docOverflow`, `cellOverflows`, `brokenImages`, or `duplicateComponentStories`.
4. **Side-by-Side Visual & UX Blind Review**: Reviews real rendered screenshots side-by-side against the Canonical Benchmark.
