---
description: Full-stack extensible code-quality guard & progressive postmortem evolution framework (ships with modern frontend stacks React / Vue / Next.js / Svelte / Vite / Webpack / Monorepo + Node.js backend / PostgreSQL / Prisma / Redis stack pack). Combines dual-mode entry (Mode A local pre-push self-gate / Mode B read-only PR audit), automatic stack & risk-tier detection (PRE/T0/T1/T2), <1s mid-write guardrails, worktree-aware L1 static & declarative read-only probe gates, zero-context sharded L2 red-team audits, assertion-level test diffs, and conflict-free single-file YAML postmortem evolution.
prompt_examples:
  - scene: Plan and implement a frontend feature or refactor with automatic stack detection and shallow nesting
    prompt: Use $code-guard to run pre-write stack detection and Top-3 postmortem lookup before refactoring this module, keep added nesting <= 3, and pass L1 static checks + assertion-level test diff before opening a PR.
  - scene: Run a release-grade pre-PR audit across uncommitted changes or a feature branch
    prompt: Run $code-guard on my current workspace to check deleted-import side effects, unisolated lazy boundaries, leftover replaced assets, repo lint/typecheck, and full test-suite regressions.
  - scene: Record a newly caught bug into the team postmortem catalog without index.json merge conflicts
    prompt: Use $code-guard (L3) with --id date to add this bug as a single-file YAML-frontmatter case card, rebuild the index cleanly, and audit for zero drift.
---

# Code Guard

A full-stack extensible **4-stage low-defect delivery & progressive postmortem evolution framework** (currently shipping with complete modern frontend stack support: React, Vue, Next.js, Svelte, Vite, Webpack, and Monorepo workspaces; additional language stacks plug into `references/stacks/` on demand).

## Architecture (Pre → Mid → Post → L3)

1. **Pre · Stack Detection & Risk Tiering (`scripts/detect_stack.py`)**: Detects frameworks, bundlers, package manager, Monorepo sub-packages, and objective risk tiers (`PRE` / `T0` / `T1` / `T2`) before coding, loading only matched packs (`references/core-universal.md` + `references/stacks/*.md`) and Top-3 matching postmortems.
2. **Mid · `<1s` Single-File Guardrail (`scripts/run_pr_gate.py --mid --file <path>`)**: Silent during routine edits; runs instant checks when deleting static imports, adding lazy/async timers, exceeding 3-level nesting or 50-line functions, or replacing static assets.
3. **Post · Dual-Mode L1 Hard Gate, Declarative Read-Only Probe & Zero-Context Sharded L2 (`scripts/run_pr_gate.py`, `scripts/readonly_probe.py`, `scripts/diff_full_tests.py`)**: Supports **Mode A** (local worktree-aware self-gate with 2-round bounded remediation and `--since-reviewed` incremental re-check) and **Mode B** (`--audit-mode --no-worktree` read-only PR auditing locked to `<base_sha>..<head_sha>` via `RepoReader` with zero worktree mutation and `<untrusted_pr_content>` prompt-injection isolation). Adds advisory gates `G12`–`G15`, a 100% domain-agnostic SSRF-hardened read-only probe (`rpc|head|get`), assertion-level Vitest/Jest test diffs, and lazy-loaded zero-context sharded L2 protocols (`references/l2-pr-audit.md`, Mode B-only `references/l2-report-template.md`).
4. **L3 · Conflict-Free Team Postmortem Evolution (`scripts/add_postmortem.py`)**: Stores canonical metadata inside each case's YAML frontmatter (`postmortems/cases/<domain>/*.md`), supports collision-proof `--id date` (`PM-YYYYMMDD-<slug>`) for concurrent team PRs, rebuilds `index.json` deterministically via `--rebuild-index`, graduates deterministic L1 rules to `compiled_to_l1` to prevent retrieval bloat, and keeps repo-private lessons in `<repo>/.code-guard/postmortems/` (backward-compatible with `.pr-gate/`).

### Team Conflict-Free Postmortem PR Workflow

```bash
# 1. Print template and draft the case card
python3 <skill>/scripts/add_postmortem.py --print-template > /tmp/pm.md

# 2. Register with collision-proof date ID (safe for concurrent team PRs)
python3 <skill>/scripts/add_postmortem.py \
  --id date --slug short-kebab-slug \
  --domain async-resilience --severity P1 \
  --scope stack --stack-tags react \
  --one-liner "Concise root cause and fix invariant" \
  --keywords kw1 kw2 --body-file /tmp/pm.md

# 3. Deterministically rebuild index.json from single-file frontmatter & audit
python3 <skill>/scripts/add_postmortem.py --rebuild-index
python3 <skill>/scripts/add_postmortem.py --audit
```

## 同类 Skill 对比

> 由 tranfu-publish 起草, 作者签字. 帮助阅读者横向决定要装哪个 / 跳到更合适的同类.

### 公司库内
- [frontend-pr-gate](../frontend-pr-gate/SKILL.md) — 面向前端的初代 L0–L3 交付门禁; **本 skill 区别**: 升级为可扩展多栈底座，新增探栈分级、写中护栏、单测差集与无冲突错题协作。
- [ui-guard](../ui-guard/SKILL.md) — 面向已有设计系统与 Storybook 的视觉/UX 截屏防跑偏守护; **本 skill 区别**: 本 skill 聚焦代码结构、异步容错、隐式副作用与用例级单测差集硬门禁，两者互补。
- [codebase-slim](../codebase-slim/SKILL.md) — 面向存量仓库的架构瘦身与代码删减流程; **本 skill 区别**: 本 skill 面向日常研发全链路防回归，覆盖写前预警、写中快检、写后硬检与错题沉淀。

### 外部世界
- [ESLint](https://eslint.org/) — 通用 JS/TS 语法与代码风格静态检查器; **本 skill 区别**: 跨文件追踪删 import 传递副作用、用例级单测差集并结合按需错题召回。
- [Semgrep](https://semgrep.dev/) — 多语言轻量模式匹配静态分析工具; **本 skill 区别**: 融合写前探栈规范、风险分级路由、有界自愈与团队无冲突错题进化闭环。

### 本 skill 独特价值
- 探栈自动分级，写中快检与写后硬检零 Token 拦截。
- 按 diff/关键词召回 Top-3，绝不撑爆上下文。
- 单文件元数据配索引重建，多人并提错题 PR 零冲突。

## 使用技巧

> 由 tranfu-publish 引导起草 (作者答, AI 整合, 作者签字).
> 帮助阅读者纵向上手 — tacit knowledge 在此. 横向同类对比见上方 §同类 Skill 对比.

### 材料方案
- 错题元数据落单文件头，彻底消除 index.json 冲突。
- 静态检查只扫 diff 新增行，不误伤存量历史大文件。
- 已静态化错题毕业出日常检索，防错题库膨胀拖垮精度。

### 推荐用法
- 开工前跑 `--phase pre` 定级并查 Top-3。
- 高危编辑用 `--mid` 快检，提 PR 跑硬检与单测差集。
- 多人贡献错题用 `--id date`，合入前跑重建索引。

### 已知限制
- 当前内置前端与 Node.js 后端栈，Go/Rust/Python 需扩展 `stacks/` 切片。
- 非全量编译器 AST 分析，需配合类型检查与单测兜底。
- 暗色/弱网渲染仍需结合本地构建与浏览器三态实测。

## Changelog

### v1.2.1 (2026-12-31)
- **Curated 4 sanitized universal postmortems (`49 → 53` total)**:
  - `PM-20261229-single-flight-follower-abort-race`: Race shared single-flight Promises against each follower's `AbortSignal` and re-check `signal?.aborted` immediately after `await` to prevent cancelled followers from executing stale cache writes or callbacks.
  - `PM-20261231-giant-pr-legacy-component-patching`: Split orthogonal workstreams into vertical small PRs (`<=15` code files) and apply the Strangler Fig pattern (extract 0-UI pure state machines with invariant unit tests before thinly wiring `>500`-line legacy components).
  - `PM-20261231-async-precheck-lock-snapshot-and-back-cancel`: Acquire a synchronous `Symbol` lock and freeze an immutable submission snapshot + per-item sequence BEFORE the first `await` (including form validation), disable editing/refresh controls across async precheck & multi-batch execution, and cancel pending submits on Back/step-switch/unmount.
  - `PM-20261231-hidden-selector-onchange-semantic-split`: Classify composite/hidden selector `onChange` callbacks into `value_only` / `selection_switched` / `metadata_changed` so background balance/status refreshes never silently cancel pending submits or invalidate manual refreshes.

### v1.2.0 (2026-12-28)
- **Dual-Mode Architecture (Mode A local self-gate + Mode B `--audit-mode --no-worktree` read-only PR audit)**:
  - Strictly isolates Mode B across all 15 disk-read call sites via `RepoReader(..., audit_mode=True)` (zero dirty-worktree leakage, zero local `.git/code-guard-*` cache trust, exit 2 on unresolved SHA or conflicting flags, `<untrusted_pr_content>` prompt-injection guard).
  - Adds calibrated low-friction tiering (`T2_LITE` for small sensitive fixes/rename refactors, `T2_TARGETED` with `non_ui_logic_loc > 400` single-reviewer guard & `>300L` full-PR widening, `-M95%` pure-rename downgrade, config tamper-guard channel, and `--since-reviewed` Mode A incremental re-check).
- **Acyclic Core Foundation (`_lib/diff_utils.py`, `_lib/audit_plan.py`) & 4 New Non-Blocking Advisory Gates (`G12`–`G15`)**:
  - `G12_SINGLE_FILE_BLOAT` (permanent non-blocking scope advisory; never forces splitting cohesive core PRs), `G13_FORBIDDEN_WIRE_METHOD` (100% declarative domain-pack wire-method literal check), `G14_EXTERNAL_FETCH_NO_REDIRECT` (`G14a` SSRF/redirect + `G14b` `credentials:'omit'`, including `typeof fetch` aliases and `first_party_api_hosts` tightening), `G15_TEST_SILENT_RETURN_GUARD` (dual-pipeline `_iter_test_blocks` catching silent early returns, tautologies, and conditional-only assertions).
- **100% Domain-Agnostic Read-Only Probe (`scripts/readonly_probe.py`)**: Declarative `rpc|head|get` verification with Python 3.9-safe IPv4/IPv6/NAT64 SSRF blocking, Mode B `UNTRUSTED_PROBE_URL` enforcement across all 3 modes (0 outbound packets), honest `401/403` `PROBE_AUTH_REQUIRED` degradation, optional `system_allowlist` proxy, and `--record-manual-proof` 24h local proof cache.
- **Lazy-Loaded Zero-Context Sharded L2 & Pack Hardening**: Added `references/l2-pr-audit.md` (55L) and Mode B-only `references/l2-report-template.md` (59L, 12-chapter report + ≤10-line plain-language executive card); upgraded `references/core-universal.md`, `references/domains/web3.md` (3-channel declarative sniffing + 5 capital-safety pillars), `references/stacks/node-backend.md`, and `references/stacks/testing.md`; added `--shard A|B|C|all` recall with `fix_hint` and 22-test stdlib suite (`tests/test_code_guard_v12.py`).
- **Curated 2 sanitized cross-project postmortems (`47 → 49` total)**: Added `PM-20261224-solana-rpc-wire-method-genesis-and-ata` (`web3`) and `PM-20261224-offchain-fetch-manual-redirect-and-image-ssrf` (`universal`).

### v1.1.1 (2026-12-23)
- **Solana/Web3 domain pack & Node ESM bundling consolidation (PR #334, 11 raw items → 3 distilled cards, `44 → 47` total)**:
  - Expanded `references/domains/web3.md` (`@solana/kit` & `@solana/spl-token` detection + Solana TX safety, Token-2022 `TransferHook` config check, V1 `loadedAccountsDataSizeLimit`, WSOL internal wrap & attribution role verification) and `references/stacks/node-backend.md` (ESM bundle `__filename` shim & idle-connection regression).
  - Added `PM-20261223-solana-tx-...` (`web3`: auxiliary/multi-hop ATA guards, disabled `TransferHook` false-rejection, V1 data limit), `PM-20261223-solana-wsol-...` (`web3`: WSOL internal wrap accounting, `multisigAuthority`, read-only attribution traps), and `PM-20261223-node-esm-...` (`node-backend`: ESM bundle missing `__filename` breaking idle RPC cleanup); enriched `PM-039`, `PM-041`, and `PM-046` (leaderboard vs detail valuation parity).

### v1.1.0 (2026-12-22)
- **First non-frontend stack slice (`references/stacks/node-backend.md`)**: Auto-detected on Express/Fastify/Koa/Hono/NestJS/Prisma/PostgreSQL/Redis/SQLite projects, covering UTC DB connection pools, restricted-role column grants, in-transaction `clock_timestamp()` lease re-checks, Redis Streams `NOGROUP` isolation, parallel SSE end-frame coordination, OAuth atomic challenge consumption, reverse-proxy rate-limit isolation, and release-script guards.
- **2 new zero-FP L1 static gates (`scripts/run_pr_gate.py`)**: Added `G10_ASYNC_OR_RETURN_PROMISE_EXECUTOR` (`[ERROR]`, blocks `new Promise(async ...)` and direct `return call()` inside `new Promise` executors) and `G11_FLOAT_DECIMAL_SCALING` (`[WARN]`, strict-blocking on `Number()/parseFloat() * 10**decimals` precision loss).
- **Team postmortem consolidation (85 raw inbox items → 16 distilled cards, `28 → 44` total)**: Curated and deduplicated team contributions (`PM-039`–`PM-054`) plus enriched `PM-008` and `PM-022`, covering falsy-zero numeric drops, timeout-as-failure duplicate submits, `A->B->A` stale overwrites, cancel/polling overlap starvation, SSE early close, failure blast-radius & empty-on-error cache poisoning, fixed-point precision, prerender `noindex`/sitemap shard cache drift, React focus/auth-flash, DB timezone/grants/leases, OAuth/proxy security, and deterministic testing.

### v1.0.0 (2026-12-22)
- **Full-stack extensible architecture (`code-guard`)**: Evolved from `frontend-pr-gate` into a multi-stack extensible code-quality and postmortem evolution base with automatic `PRE/T0/T1/T2` risk routing, `<1s` mid-write checks, Monorepo-scoped L1 + assertion-level test diffs, and `.code-guard/` config/overlay storage (100% backward-compatible with `.pr-gate/` and `pr-gate-allow`).
- **Conflict-free team postmortem collaboration**: Added zero-dependency YAML frontmatter single-file metadata (`_lib/frontmatter.py`), collision-proof `--id date` (`PM-YYYYMMDD-<slug>`), deterministic `--rebuild-index`, idempotent `--sync-frontmatter`, and frontmatter-drift verification in `--audit`.
- **Curated universal & frontend catalog**: Shipped 28 sanitized, cross-project frontend postmortems (`active=24`, `compiled_to_l1=4`) with zero single-repo or private business leakage.
