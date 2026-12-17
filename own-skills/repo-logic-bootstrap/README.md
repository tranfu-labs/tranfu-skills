---
description: Bootstrap or audit lightweight, code-verified repository logic management (root AGENTS.md map + <=60-line core module AGENTS.md with Golden Path, Hard Red Lines, and Tiered Verification + 10-second PR drift check), enforced by deterministic path checks and 3-role blind review.
prompt_examples:
  - scene: Bootstrap logic governance for an existing repo
    prompt: Use $repo-logic-bootstrap to create a lightweight AGENTS.md governance baseline for this repository, verified by verify_agents.py and 3-role blind review.
  - scene: Audit and slim down bloated or stale repo docs
    prompt: Use $repo-logic-bootstrap to audit our core backend and frontend directories, extract Golden Path templates and Hard Red Lines into <=60-line module AGENTS.md files, and add a 10-second PR drift check.
  - scene: Stress-test repo rules against real upcoming requirements
    prompt: Use $repo-logic-bootstrap on this repo and run the P1 blind reviewer against our next two real features to catch cross-layer blind spots before coding.
---

# Repo Logic Bootstrap

A lightweight, evidence-driven protocol for long-term repository logic management without bloated static manuals or bureaucratic PR gates.

## Core Design

1. **Recon Real Code First**: Inspect recent high-churn directories, CI workflows, Dockerfiles/`.dockerignore`, custom ESLint/compiler exhaustiveness gates, and cross-layer touchpoints — never copy stale READMEs or old ADRs blindly.
2. **Minimal 3-Piece Governance Baseline**:
   - **Root `AGENTS.md`** (`<=100` lines): progressive-disclosure navigation map.
   - **Core Module `AGENTS.md`** (`<=60` lines each, 1–3 stable core directories): **1. Golden Reference Template**, **2. Hard Red Lines** (only what code cannot self-express + exact cross-layer coordinates), **3. Tiered Verification**.
   - **10-Second PR Drift Check**: Single yes/no trigger — skip completely and omit the report line when no template/rule changed.
3. **Zero-Manual-Review Self-Verification Gates**:
   - Deterministic script `scripts/verify_agents.py` (line caps, 100% backtick file path existence, `package.json` script checks).
   - 3 independent concurrent `flash` blind reviewers (P1 real-requirement agent, P2 anti-bureaucracy small-PR engineer, P3 code fact-checker) requiring `0 hard_constraint_failures` and `0 hallucinations` before delivery.

## Included Assets

- `SKILL.md` — Complete end-to-end bootstrap & verification protocol
- `scripts/verify_agents.py` — Zero-dependency deterministic hard-gate verifier for `AGENTS.md` files
