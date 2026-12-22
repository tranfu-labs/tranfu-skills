---
description: "[Deprecated — upgraded and migrated to code-guard] Low-defect frontend PR delivery gate with shift-left decoupling & shallow-nesting standards (L0), deterministic static & full-test-diff hard-gate scripts (L1), O(1)-token progressive postmortem recall & lean red-team checklist (L2), and a structured bug-evolution flywheel (L3)."
prompt_examples:
  - scene: Refactor a frontend module with clean decoupling and shallow nesting
    prompt: Use $frontend-pr-gate to refactor this component with nesting <= 3, explicit async error boundaries, and pass all L1 static & full-test-diff gates before opening a PR.
  - scene: Audit a frontend performance or feature PR before asking teammates to review
    prompt: Run $frontend-pr-gate against origin/main on my current branch to catch deleted-import side effects, leftover replaced assets, missing ErrorBoundaries, and matched historical postmortems.
  - scene: Turn a newly discovered code-review or production bug into a permanent guardrail
    prompt: Use $frontend-pr-gate (L3) to record this bug into the structured postmortem catalog and add an automated check so we never repeat it.
---

# Frontend PR Gate (Deprecated)

> [!WARNING]
> **Deprecated — Migrated to [`code-guard`](../code-guard/SKILL.md)**: This skill has been upgraded and renamed to **`code-guard`** (`own-skills/code-guard`), adding automatic stack detection (`PRE/T0/T1/T2`), `<1s` mid-coding single-file guardrails, workspace-aware L1 checks, case-level test diffing, conflict-free single-file postmortem metadata, and a multi-language extensible architecture. Existing files here are preserved for backward compatibility only; please install [`code-guard`](../code-guard/SKILL.md) (which seamlessly reads existing `.pr-gate/` directories).

A 4-layer low-defect frontend delivery & progressive postmortem gate system that shifts quality left into coding standards, automates deterministic defect checks with zero LLM token waste, recalls only the Top-K matching historical postmortems per diff, and turns every escaped bug into a permanent guardrail.

## What It Does

1. **L0 Shift-Left Coding Standards (`references/l0-coding-standards.md`)**: Enforces control-flow nesting <= 3 via early-return guard clauses, pure helpers free of top-level side effects, explicit async boundaries (`ErrorBoundary` + `.catch()` + timer cleanup), and small atomic PRs (<= 15 code files).
2. **L1 Deterministic Hard-Gate Scripts (`scripts/run_pr_gate.py`, `scripts/diff_full_tests.py`)**: Scans `git diff` locally for deep added nesting, bare `React.lazy`, unguarded dynamic `import()`, uncleaned `setTimeout`, transitive top-level side effects on deleted imports (e.g. `axios.defaults`, `interceptors`, `setDefault`), leftover replaced assets (`.png`/`.gif` after `.webp` migration), and diffs the **full** test suite against `origin/main` (`new_failures == 0`).
3. **L2 O(1)-Token Progressive Postmortem Recall (`scripts/match_postmortems.py` + `postmortems/index.json`)**: Scores `git diff` or pre-coding keywords against a lightweight JSON index and returns only Top-K matching case cards so context cost stays flat even with 500+ postmortems, paired with a lean 9-item red-team checklist (`references/l2-red-team-checklist.md`).
4. **L3 Bug-Evolution Flywheel (`scripts/add_postmortem.py`)**: Compiles new bugs into L1 checks/unit guardrails first, then registers concise structured cards into `postmortems/cases/` without bloating `SKILL.md`.

## 同类 Skill 对比

> 由 tranfu-publish 起草, 作者签字. 帮助阅读者横向决定要装哪个 / 跳到更合适的同类.

### 公司库内
- [code-guard](../code-guard/SKILL.md) — **本 Skill 的正式升级替代版**：全链路代码防错与错题进化底座（自动探栈分级 `PRE/T0/T1/T2`、Mid 单文件护栏、工作区感知 L1、用例级单测差集与毕业制防臃肿），向下兼容 `.pr-gate/`，请优先迁移安装。
- [ui-guard](../ui-guard/SKILL.md) — 面向已有设计系统与 Storybook 的视觉/UX 截屏防跑偏守护; **本 skill 区别**: 本 skill 聚焦前端代码结构、异步容错、隐式副作用与全量单测差集硬门禁，两者互补。
- [agent-iter-craft](../agent-iter-craft/SKILL.md) — 领域无关的多轮自主迭代与独立盲审方法论; **本 skill 区别**: 本 skill 提供前端 PR 专属的 L0 编码规范、L1 本地脚本硬检与按需错题本，可作为其前置门禁。
- [codebase-slim](../codebase-slim/SKILL.md) — 面向存量仓库的架构瘦身与代码删减流程; **本 skill 区别**: 本 skill 面向日常前端 PR 交付防回归，重点抓删 import 副作用、异步白屏与按需错题召回。

### 外部世界
- [andrej-karpathy-skills](../../external-skills/andrej-karpathy-skills/SKILL.md) — 通用 LLM 编码克制与防过度工程准则; **本 skill 区别**: 本 skill 自带可执行 Python 门禁脚本、全量单测差集比对与可扩展结构化错题本。

### 本 skill 独特价值
- 本地脚本硬检删 import 副作用、残留旧图与裸异步，零 Token 拦截。
- 按 diff/关键词 O(1) 召回 Top-K 历史错题，500 条也不爆上下文。
- 前置浅嵌套规范 + 错题入库 CLI，同类 Bug 一次踩坑永久免疫。

## 使用技巧

> 由 tranfu-publish 引导起草 (作者答, AI 整合, 作者签字).
> 帮助阅读者纵向上手 — tacit knowledge 在此. 横向同类对比见上方 §同类 Skill 对比.

### 材料方案
- 放弃把错题全塞进 SKILL.md，改用 JSON 索引按 diff 召回 Top-K。
- 嵌套检查只扫 diff 新增行，不误伤存量历史大文件。
- 副作用扫描沿 git ref 追 4 层依赖链，覆盖 barrel 间接引用。

### 推荐用法
- 开工前先跑 `match_postmortems.py --no-git` 查相关历史坑。
- 提 PR 前必跑 `run_pr_gate.py` 与 `diff_full_tests.py` 双硬检。
- 同事 CR 查出新坑后，立刻用 `add_postmortem.py` 入库并补护栏。

### 已知限制
- 副作用与嵌套静态扫描面向 JS/TS/React，非全量 AST 编译分析。
- 全量单测差集需先在基线分支生成一次 JSON 报告作对照。
- 跨浏览器暗色/弱网渲染仍需结合本地构建与浏览器实测验证。

## Changelog

### v0.2.1 (2026-12-22)
- **Deprecated & Migrated**: Marked `frontend-pr-gate` as deprecated in favor of its full successor [`code-guard`](../code-guard/SKILL.md) (`own-skills/code-guard`). Existing scripts and postmortem cards remain intact for backward compatibility, and `code-guard` automatically reads legacy `.pr-gate/` repo directories.

### v0.2.0 (2026-12-21)
- **L1 gate upgrades**: Added `G6_LAZY_IMPORT_AFTER_SIDE_EFFECT` (blocks dynamic `await import()` placed after on-chain approve/sign callbacks), `G7_I18N_FALLBACK_RACE` (flags unguarded `i18n.changeLanguage()` in fallback paths), and `--run-repo-checks` (auto-runs repo `package.json` `check:*` scripts without silently skipping missing CLIs); tightened `G3_LAZY_NO_ERROR_BOUNDARY` to require local boundaries on layout chrome widgets; added Vitest auto-detection, `--reuse-head`, and git worktree path normalization to `diff_full_tests.py`.
- **L0/L2 discipline**: Updated `l0-coding-standards.md`, `SKILL.md`, and `l2-red-team-checklist.md` (9 items) to require old/new boundary parity tests when replacing core libraries, implicit side-effect audits before lazy-loading providers/modals, and 503/slow-network fault injection in browser verification.
- **Postmortem catalog expanded (13 → 21 cases)**: Added `PM-014` through `PM-021` covering CDN 404 immutable cache poisoning, `React.lazy` rejected-promise fake retry, hand-rolled JSON-RPC Gas zero-value/batch parity drift, SDK lazy load after approvals, non-core sidebar 503 crashing trading pages, deferred wallet/modal lifecycle regressions, i18n async fallback overwrite races, and barrel-bypass `vi.mock` / Rollup `manualChunks` pitfalls.

### v0.1.0 (2026-12-18)
- Initial release with L0–L3 gate architecture, deterministic Python scripts, and `PM-001`–`PM-013` postmortem cards.
