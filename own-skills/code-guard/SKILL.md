---
name: code-guard
display_name: Code Guard
display_name_zh: 全链路代码防错与错题进化守卫
description: >
  面向全栈/多语言扩展架构的代码全链路防错与渐进式错题进化底座（内置现代前端 React / Vue / Next.js / Svelte / Vite / Webpack / Monorepo + Node.js 后端 / PostgreSQL / Prisma / Redis 切片；其他语言栈按需扩展 stacks/ 切片，避免非目标仓库误触发）。
  覆盖自动探栈分级（PRE/T0/T1/T2）、Pre → Mid（<1s 单文件护栏）→ Post（工作区感知 L1 + 用例级单测差集 + 有界自愈 + 三态浏览器契约 + L2）→ L3（单文件元数据无冲突协作 + 毕业制防臃肿）。
  Use when 准备编写、重构、优化或提交前端或 Node.js 全栈代码/PR，或要求“做好代码规范防嵌套”“用 code-guard / 错题本排查 PR”“沉淀新 Bug 进错题本”时触发。
version: 1.1.1
author: 06666666
updated_at: 2026-12-23
origin: own
---

# Code Guard · 全链路代码防错与错题进化守卫

> **术语**：`L0` 写前规范、`L1` 脚本硬检、`L2` 精炼红队、`L3` 错题进化；`PRE/T0/T1/T2` 风险分层。`<skill>` 为本目录，脚本仅用 Python 3.9+ 标准库。
> - **写前必探栈**：`--phase pre` 消除干净仓 0-diff 跳过预警；只读命中规范包与 Top-3 错题，禁全量读 `postmortems/cases/`。
> - **工作区感知与防假绿**：L1 默认合并 staged/unstaged/untracked（净仓回退 `base...HEAD`）；缺编译器或 0 用例绝不静默通过。
> - **防臃肿与无冲突协作**：已静态化规则标 `compiled_to_l1` 移出日常检索（仅 L1 命中且栈匹配时附卡片），私坑写 `<repo>/.code-guard/postmortems/`（向下兼容 `.pr-gate/`；团队共享提交 Git，个人可 `.gitignore`）。

## 风险分级路由（`detect_stack.py` 判定，`--tier` 可覆盖）

| 级别 | 触发条件 | 必执行 | 豁免 |
| :--- | :--- | :--- | :--- |
| **PRE** | `--phase pre` 或干净仓 0-diff（未传计划参数） | 读 `Load Packs` + 跑 `Pre-Write Postmortem Cmd`（或替换 `Pre-Write Query Template` 中 `<topic>`）查 Top-3 | 改完按实际 diff 定级 |
| **T0** | ≤3 非测代码文件且 ≤60 行，无敏感入口/配置/共享子包/导出签名/分包/删副作用 import/换图/异步定时器 | `run_pr_gate.py --repo <repo>`（`<2s`）+ 关联单测（`<10s`） | 免 `--run-repo-checks`/全量差集/构建/L2/浏览器 |
| **T1** | 4–12 文件、>60 行、共享子包、改 `export` 签名，或新增 `useEffect`/`watch`/`$effect`/`async`/`Promise`/`fetch`/定时器 | Pre Pack + Top-3 + L1 `--run-repo-checks` + 全量单测差集 | 免完整 L2 红队 |
| **T2** | >12 文件，或触及根入口/路由/构建/鉴权支付逻辑/共享包契约/i18n 初始化/分包/删副作用 import/换图 | L1 `--run-repo-checks --strict-degraded` + 单测差集 + 构建 + L2 + 浏览器验收 | 禁跳 L1 或伪造浏览器态 |

## 四阶段闭环（Pre → Mid → Post → L3）

### 1. Pre · 写前定栈与预警
1. 写前探测技术栈、包管理器、默认基线与推荐 Pack（已知纯样式/文档/测试或明确微改动可直接附 `--planned-files` / `--intent` 直入 `T0`）：
   ```bash
   python3 <skill>/scripts/detect_stack.py --repo <repo> --phase pre
   # 已知微改动直入 T0：--planned-files src/Button.tsx --intent "fix typo in label"
   ```
   未传计划参数时返回 `tier=PRE` 与 `Pre-Write Query Template`（`--json` 对应 `pre_postmortem_template`，此时 `pre_postmortem_cmd=null`）；普通组件与单条 locale 不误升 `T2`。
2. 只读 [`references/core-universal.md`](references/core-universal.md) 与终端 `Load Packs` 列表（`--json` 对应 `recommended_packs`）。
3. 非确认 `T0`（`PRE/T1/T2`）查 Top-3 错题：有 `Pre-Write Postmortem Cmd`（`--json`: `pre_postmortem_cmd`）直接执行；未传计划参数时把 `Pre-Write Query Template` 中的 `<topic>` 替换为关键词再执行（多词空格分隔，勿整句加引号）：
   ```bash
   python3 <skill>/scripts/match_postmortems.py --repo <repo> --no-git --keywords i18n --top 3
   ```
   无 git 仓改用 `--no-git --stack vue,vite --keywords cache --top 3`。

### 2. Mid · 写中微护栏（`<1s` 单文件）
常规编码静默；仅触发以下 4 类操作时单文件快检（不跑全量单测/构建/红队）：
- 删本地静态 `import`（防丢传递副作用）
- 新增 `React.lazy` / 重试包装（如 `lazyRetry`，非内置）/ `defineAsyncComponent` / `next/dynamic` / `import()` / `setTimeout` / `setInterval`
- 新函数 > 50 行或嵌套 > 3 层（Mid/Post 统一口径）
- 替换静态图（`.png`/`.gif` → `.webp`/`.avif`）或改路由/构建/入口/鉴权支付/i18n 初始化（`[INFO]` 提醒）
```bash
python3 <skill>/scripts/run_pr_gate.py --repo <repo> --mid --file <relative-path>
```

### 3. Post · 写后门禁与验收
1. **定档与 L1 硬检**：已知微改动可直接跑 `run_pr_gate.py --repo <repo>`（内置输出 `tier`），确认 `T0` 即免重跑探栈；若输出 `T1/T2` 补跑 `--run-repo-checks`：
   - T0：`python3 <skill>/scripts/run_pr_gate.py --repo <repo>`（`<2s`）+ 关联单测（`<10s`）
   - T1：`python3 <skill>/scripts/run_pr_gate.py --repo <repo> --run-repo-checks`（跑 `check:*`/`lint`/`typecheck`/`svelte-check`/`vue-tsc`/`tsc --noEmit -p <ref>`；Monorepo 改共享包自动覆盖下游类型检查）
   - T2：追加 `--strict-degraded`（`python3 <skill>/scripts/run_pr_gate.py --repo <repo> --run-repo-checks --strict-degraded`）
   - **状态与熔断**：`[ERROR]` 立即熔断（含超时 `G8_REPO_CHECK_TIMEOUT`），`compiled_to_l1` 卡片按子包栈隔离；缺编译器/linter 报 `DEGRADED_PASS`，未带 `--run-repo-checks` 报 `STATIC_ONLY_PASS`（`--strict-degraded` 下返退出码 `3`，且将 `G9_SUPPRESSION_COMMENT`（`@ts-ignore`/裸 `eslint-disable`）与高置信 `G4` 删副作用 import 升格阻断退出 `1`；合法下线旧库可用 `--allow-deleted-side-effect` 或注释 `code-guard-allow: deleted-side-effect`（兼容 `pr-gate-allow`）豁免，默认模式保持 `WARN`）。
2. **全量用例级单测差集（T1/T2，按 `merge-base` 临时 `git worktree` 生成基线；Monorepo 默认按改动子包收窄，`--all-pkgs` 强制全跑）**：
   ```bash
   python3 <skill>/scripts/diff_full_tests.py --repo <repo> --generate-base
   ```
   须满足 `new_failures`/`new_assertion_failures`/`new_suite_load_crashes`/`new_skipped_from_passed`/`vanished_passed_assertions == []`。0 用例报 `EMPTY_TEST_REPORT`（非 0，`--allow-empty` 自动附 `--passWithNoTests`）；崩溃/删通测（正当改名加 `--allow-shrinkage`）阻断；`.skip()` 回归须独立加 `--allow-skipped`；无 Vitest/Jest 报 `SKIPPED_NO_TEST_RUNNER`。
3. **构建与有界自愈**：T2 跑生产构建；L1/单测/构建失败最多自动修复 **2 轮**（禁靠 `.skip`/删断言/`@ts-ignore` 绕过），仍失败立即停并报堆栈。
4. **L2 红队（T2 且 L1/单测全绿后）**：核对 [`references/l2-red-team-checklist.md`](references/l2-red-team-checklist.md)（≤ 8 条）。
5. **浏览器验收三态契约（T2 必标，禁伪造）**：`VERIFIED_BROWSER`（实测亮暗色/窄屏/非默认语言/404/核心交互与懒分片 503 重试，0 报错/0 本地 404）；`DEGRADED_STATIC_AND_UNIT`（无浏览器时显式降级并附 L1+类型+单测+构建证据）；`BLOCKED`（存在未解错误）。

### 4. L3 · 错题进化与无冲突协作（禁往 `SKILL.md` 堆补丁）
1. **新增项目私坑 / 团队无冲突 PR**（必填：`--domain`/`--severity`/`--one-liner`/`--body-file` + ≥1 项 `--keywords`/`--diff-patterns`；`--scope repo` 必带 `--repo`，优先写 `.code-guard/postmortems/` 并兼容旧 `.pr-gate/`；向共享库多人并行提 PR 用 `--id date` 生成碰撞免疫 `PM-YYYYMMDD-<slug>`，合并后跑 `--rebuild-index` 从单文件 YAML frontmatter 确定性重建 `index.json`）：
   - 可选仓级配置 `.code-guard/config.json`（兼容 `.pr-gate/config.json`）：`{"extra_stack_tags":["pinia"],"error_boundary_components":["AppErrorBoundary"],"lazy_helpers":["lazyWithRetry"],"irreversible_calls":[...]}`。
   ```bash
   python3 <skill>/scripts/add_postmortem.py --print-template > /tmp/pm.md
   python3 <skill>/scripts/add_postmortem.py --domain side-effects --severity P1 \
     --scope repo --repo <repo> --one-liner "一句话根因与修复" --keywords kw1 kw2 --body-file /tmp/pm.md
   # 多人并发提公司库 PR 无冲突模式：--id date --slug short-slug ...，合并前跑 --rebuild-index
   ```
2. **毕业、续期、索引重建与巡检**（仓内加 `--repo <repo>`；`compiled_to_l1` 必须绑定 `[ERROR]` 级门禁，`[WARN]` 保持 `active` 并标 `partial:`；超 180 天用 `--last-reviewed-at YYYY-MM-DD` 续期，过时标 `archived`）：
   ```bash
   python3 <skill>/scripts/add_postmortem.py --set-status <id> --status compiled_to_l1 --l1-check "run_pr_gate.py:G..." [--repo <repo>]
   python3 <skill>/scripts/add_postmortem.py --rebuild-index [--repo <repo>] && python3 <skill>/scripts/add_postmortem.py --audit [--repo <repo>]
   ```
