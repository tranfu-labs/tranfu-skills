---
description: Autonomous, evidence-driven AI Agent iterative optimization loop with orthogonal SSR blind review, domain anti-slop catalogs, ML-style rollback, live HTML dashboards, and SHA-256 tamper-proof gates.
prompt_examples:
  - scene: Optimize a web page or product UX
    prompt: Use $agent-iter-craft to iteratively improve our landing page over 5 rounds, using real rendered screenshots, orthogonal user personas, and the live HTML dashboard so I can inspect progress anytime.
  - scene: Refine a content or video script
    prompt: Use $agent-iter-craft to optimize this explainer video script from V0 to a high-craft final draft, purging AI slop, rolling back regressions, and gating release with SHA-256 blind review.
  - scene: Improve an engineering or research workflow
    prompt: Use $agent-iter-craft to iterate on our PR review prompt across Dev/Val/Holdout diffs with honest ledger tracking and early stopping.
---

# Agent Iter Craft

A domain-agnostic protocol that shifts iterative refinement from a manual human loop (`human edits -> human inspects -> human edits`) to a controlled autonomous Agent loop (`human sets intent + protocol -> Agent produces real artifact -> fresh zero-context Agent evaluates -> Agent iterates -> repeats`), while keeping the human outside the grunt loop for high-leverage direction and ruler calibration.

## Core Architecture (4 Orthogonal Layers)

1. **Corpus & Anti-Overfit**: Splits evaluation into `Dev / Val / Holdout` (with Single-Artifact Mode mapping for standalone deliverables) and distills accumulated patches into concise core rules.
2. **Evaluation & Controlled Randomness**: Deterministic hard gates first, real-artifact inspection (never outlines alone), fresh zero-context blind reviewers using SSR (free reaction mapped to 5-level anchors), progressive-disclosure per-domain anti-slop catalogs (`references/anti-slop/*.md`) with on-demand web refresh, and periodic external benchmark 1v1 calibration.
3. **Emergent Exploration & ML Loop Control**: Never pre-plan V1–Vn fixes in advance. Starts with a V0 Framing Check, studies prior art when stuck, changes one primary variable per round, rolls back immediately to `best_ckpt` on regression (`discard`), supports ablation and `patience`-based early stopping, and updates a live auto-refreshing `dashboard.html` after every round.
4. **Scale Stress Test & Tamper-Proof Gate**: Requires full-scale Holdout verification and enforces `scripts/check_blind_gate.py` so any 1-byte post-review edit invalidates the receipt.

## Included Assets

- `SKILL.md` — Complete 4-layer execution protocol
- `references/program-template.md` — Ready-to-copy emergent iteration constitution
- `references/ssr-blind-review.md` — Zero-context SSR blind review & randomized A/B template
- `references/ledger-schema.json` — Honest experiment ledger schema
- `references/anti-slop/` — Per-domain anti-slop checklists (`web-ui`, `ux-interaction`, `writing-copy`, `video-audio`, `code-workflow`, `slides-pitch`, `research-analysis`)
- `scripts/check_blind_gate.py` — Zero-dependency SHA-256 tamper-proof blind-review gate
- `scripts/render_dashboard.py` — Zero-dependency live interactive HTML dashboard renderer
