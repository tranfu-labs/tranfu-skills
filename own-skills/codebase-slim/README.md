---
description: Behavior-preserving codebase, architecture, and test-suite simplification skill driven by deterministic topology scanning, PR/CI hard gates, Chesterton's Fence checks, and dual-Critic zero-regression loops.
prompt_examples:
  - scene: Prune dead code and redundant shims in a module
    prompt: Use $codebase-slim to simplify src/shared and src/features/withdraw while keeping 100% identical behavior and passing all tests.
  - scene: Flatten same-zone pass-through layers and break type cycles
    prompt: Use $codebase-slim to scan our web/ dependency graph, flatten single-caller pass-through wrappers within the same architectural zone, and break circular dependencies.
  - scene: Clean up duplicate tests and brittle mocks
    prompt: Use $codebase-slim in S3 phase to deduplicate redundant test cases and replace brittle mock-internal assertions without losing branch coverage.
---

# Codebase Slim

A topology-driven, behavior-preserving protocol for simplifying codebases, architectures, and test suites. Deterministic checks are extracted into two standalone Python scripts (`scripts/agent_scan.py` for Agent diagnosis and `scripts/pr_gate.py` for PR/CI enforcement), while `SKILL.md` guards engineering judgment, Chesterton's Fence, and a dual-Critic verification loop.

## Core Design

1. **Baseline Snapshot & Immutable Contract**: Locks public APIs, domain invariants, and a quantitative baseline (test count, pass rate, coverage/typecheck/lint) before editing. Automatically shards large repositories (`> 20` files or `> 3,000` LOC) by directory/zone into parallel read-only scouts and zone-isolated workers.
2. **Three Isolated Phases (S1 → S2 → S3)**:
   - **S1 Code & Dead Surface**: Removes dead files, zero-reference exports (respecting TS4023 public-signature types), and dead branches while tests stay strictly read-only.
   - **S2 Architecture & Topology**: Flattens same-zone `1-in-1-out` pass-through wrappers and breaks circular dependencies (`SCC > 1`) without breaching security/architecture zone boundaries or creating dual-SSOT duplicate types.
   - **S3 Test Suite Simplification**: Deduplicates redundant assertions and trims brittle mock internals without introducing mini-DSLs or lowering coverage.
3. **Deterministic Guardrails (`scripts/pr_gate.py`)**: Zero-LLM CI gate checking phase test-locks, cross-zone imports (with `@/` alias resolution), Tarjan SCC cycles, dual-SSOT exported types, escape hatches (`@ts-ignore`, `any`, `eslint-disable`), and accurate `prod` / `dev_support` / `test` LOC accounting.
4. **Automatic Dual-Critic PASS Loop**: Runs an independent read-only Critic (`P1 On-call/Stability` + `P2 Architecture/Long-term`) until `PASS` with zero P0/P1 findings before delivering a plain-language report.

## Included Assets

- `SKILL.md` — Complete behavior-preserving simplification protocol
- `scripts/agent_scan.py` — Agent diagnosis toolkit (`topology`, `blame-fence`, `cochange`)
- `scripts/pr_gate.py` — PR/CI deterministic gate & `--markdown-table` LOC reporter
