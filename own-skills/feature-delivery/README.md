---
description: Daily feature delivery and live-prototyping discipline for AI coding agents — auto-triggers on new features, pages, UI additions, or workflow upgrades with 0/1/2-3 round triage, zero-blocking positive-ROI defaults, <=300-line pure-view Storybook prototypes, and a strict docs/wip/ empty PR gate.
prompt_examples:
  - scene: Add a small UI toggle or filter (0-round fast-path)
    prompt: Add a "Only show non-zero balances" quick toggle to the wallet account list page.
  - scene: Build a new analytics or workflow page (1-round pre-review)
    prompt: Add a strategy A/B backtest comparison page showing precision, recall, hit distribution, and one-click copy of error cases for Agent tuning.
  - scene: Design a high-risk cross-layer feature (2-3 round refinement)
    prompt: Support private key account import in our desktop wallet app, resolving the existing 1-to-1 mnemonic mapping conflict with minimal blast radius.
---

# Feature Delivery

A domain-agnostic, long-term daily feature delivery protocol for AI coding agents (**auto-triggers on new features, new pages, UI additions, product prototypes, and workflow upgrades**; does not trigger on pure bug fixes or code Q&A).

## Core Principles

1. **Adaptive Triage (Zero Bureaucracy)**:
   - **0-Round Fast-Path**: Small UI tweaks (single filter, toggle, relative timestamp) ship directly as minimal diffs — no new standalone component, no new 5-slot Story, no new IPC, no `docs/wip/`, zero blocking questions.
   - **1-Round Pre-Review**: New pages or complex feature upgrades ship a live prototype after 1 stateless domain-skeptic blind review.
   - **2–3 Round Refinement**: Brand-new core flows or user-specified multi-round polish.
2. **Show, Don't Grill**: Never block on upfront questionnaires. Derive a positive-ROI end-to-end default solution from the user's true goal and append at most 1 reversible note at the end.
3. **First-Principles Domain, Security & Visualization Hygiene**: Reason from repo precedents and threat models rather than hardcoded checklists — robust baselines (median/IQR), cross-surface special-state isolation, readable charts, deadlock-free filters, and self-contained prompt-injection-safe Agent handoff payloads.
4. **Thin Pure Views + 5-Slot Storybook**: Keep pure-view prototypes ≤250–300 lines (thin shell ≤150 lines + pure-props subviews) with 1 canonical 5-slot `.stories.tsx` (`Default`, `Empty`, `Loading`, `Error`, `Edge`) and strict Prose-Code Parity.
5. **Scaffolding Teardown (`docs/wip/` PR Gate)**: Allow detailed working specs in `docs/wip/` during complex multi-layer builds, then enforce emptiness before merge via `scripts/check_wip_empty.py` (only `docs/wip/.gitkeep` exempt; prints a 3-step copy-paste convergence prompt on failure).

## Included Assets

- `SKILL.md` — Complete 71-line daily feature delivery protocol
- `scripts/check_wip_empty.py` — Zero-dependency PR gate enforcing `docs/wip/` emptiness (`--allow-wip` for CI Draft PR / `wip-keep` label)
