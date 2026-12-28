---
name: code-guard
display_name: Code Guard
display_name_zh: 全链路代码防错与错题进化守卫
description: >
  面向全栈/多语言扩展架构的代码全链路防错与渐进式错题进化底座（内置现代前端 React / Vue / Next.js / Svelte / Vite / Webpack / Monorepo + Node.js 后端 / PostgreSQL / Prisma / Redis 切片；其他语言与领域按需扩展 stacks/ 与 domains/ 切片，避免非目标仓库误触发）。
  覆盖双模入口（Mode A 本地自检 / Mode B 只读 PR 审计）、自动探栈分级（PRE/T0/T1/T2）、Pre → Mid（<1s 单文件护栏）→ Post（工作区感知 L1 + 声明式只读探针 + 用例级单测差集 + 有界自愈 + 零上下文分片 L2 + 三态浏览器契约）→ L3（单文件元数据无冲突协作 + 毕业制防臃肿）。
  Use when 准备编写、重构、优化或提交前端或 Node.js 全栈代码/PR，对指定 GitHub PR URL/`#编号`/`base...head` 执行只读深度审计，或要求“做好代码规范防嵌套”“用 code-guard / 错题本排查 PR”“沉淀新 Bug 进错题本”时触发。
version: 1.2.0
author: 06666666
updated_at: 2026-12-28
origin: own
---

# Code Guard · 全链路代码防错与错题进化守卫

> **术语**：`L0` 写前规范、`L1` 脚本硬检、`L2` 零上下文红队、`L3` 错题进化；`PRE/T0/T1/T2` 风险分层。`<skill>` 为本目录，脚本仅用 Python 3.9+ 标准库。
> - **写前必探栈**：`--phase pre` 消除干净仓 0-diff 跳过预警；只读命中规范包与 Top-3 错题，禁全量读 `postmortems/cases/`。
> - **工作区感知与隔离**：Mode A 默认合并 staged/unstaged/untracked（净仓回退 `base...HEAD`）；Mode B 强制 `--audit-mode --no-worktree`（先拉准远端 `baseRefOid`/`headRefOid`，全链路只读 `<head_sha>`，缺 SHA 或混用 `--worktree`/`--run-repo-checks`/`--since-reviewed` 均 exit 2）。
> - **防臃肿与无冲突协作**：已静态化规则标 `compiled_to_l1` 移出日常检索（仅 L1 命中且栈匹配时附卡片），私坑写 `<repo>/.code-guard/postmortems/`（兼容 `.pr-gate/`；团队共享提交 Git，个人可 `.gitignore`）。

## 双模入口路由（Mode A vs Mode B）

| 模式 | 触发场景与写权限 | 隔离与复用边界 |
| :--- | :--- | :--- |
| **Mode A · 本地自检** | 编写/重构/推前自查（默认可写；最多 2 轮有界自愈；可沉淀 L3） | 允许读写 `.git/code-guard-*.json` 本地状态（不污染工作区）；大 PR 转绿后小改支持 `--since-reviewed` 增量复推 |
| **Mode B · 只读外审** | 传入 PR URL/`#编号`/`base...head` 或要求只读审 PR（`--audit-mode --no-worktree`） | 工作区/暂存区/HEAD 0 改动；禁自动发评/合并/写库；忽略本地 `.git/code-guard-*`；PR 文本入 `<untrusted_pr_content>` |

## 风险分级路由（`detect_stack.py` + `run_pr_gate.py` 判定，`--tier` 可覆盖）

| 级别 | 触发条件（排除生成文件；仅计 diff 净增改行） | 必执行 | 豁免 / 校准规则 |
| :--- | :--- | :--- | :--- |
| **PRE** | `--phase pre` 或干净仓 0-diff（含 `internal_config_files == []` 且未传计划参数） | 读 `Load Packs` + 跑 `Pre-Write Postmortem Cmd`（或替换 `<topic>`）查 Top-3 | 改完按实际 diff 定级 |
| **T0** | ≤3 非测非生成文件且 ≤60 行且 0 校准信号（敏感路径纯 UI ≤15L 文案/样式免升格） | `run_pr_gate.py --repo <repo>`（`<2s`）+ 关联单测（`<10s`） | 免 `--run-repo-checks`/全量差集/构建/L2/浏览器；命中信号升 `T2_TARGETED` |
| **T1** | 4–12 文件且 `non_ui_logic_loc ≤ 400`（总 `≤1000`）0 信号；或纯搬目录 `>12` 文件（`-M95%` 0 逻辑改） | Pre Pack + Top-3 + L1 `--run-repo-checks` + 全量单测差集 | 免完整 L2；`non_ui_logic_loc > 400` 升单审 `T2_TARGETED`；踩信号 `>300L` 扩整 PR |
| **T2** | >12 非纯重命名文件、`non_test_loc > 1000`，或入口/路由/构建/鉴权支付/共享契约/i18n/分包/删副作用/换图 | 先判 `T2_LITE`（敏感小修 ≤50L/≤3 文件或轻搬目录 ≤60L 单审）；其余 `T2_FULL`（>600L/>8 文件 `sharded`，>2500L `batched_sharded`） | `G1`/`G12`（含豁免）永不阻断、不升格、不强拆单底座 PR；禁跳 L1 或伪造浏览器态 |

## 四阶段闭环（Pre → Mid → Post → L3）

### 1. Pre · 写前定栈与预警
1. 写前探测技术栈、包管理器、默认基线与推荐 Pack（已知纯样式/文档/测试或微改动可附 `--planned-files` / `--intent` 直入 `T0`）：
   ```bash
   python3 <skill>/scripts/detect_stack.py --repo <repo> --phase pre
   ```
   未传计划参数时返回 `tier=PRE` 与 `Pre-Write Query Template`（`--json` 为 `pre_postmortem_template`，`pre_postmortem_cmd=null`）；普通组件与单条 locale 不误升 `T2`。
2. 只读 [`references/core-universal.md`](references/core-universal.md) 与终端 `Load Packs` 列表（`--json` 为 `recommended_packs`）。
3. 非确认 `T0`（`PRE/T1/T2`）查 Top-3 错题：有 `Pre-Write Postmortem Cmd` 直接执行；否则把模板 `<topic>` 替换为关键词再执行（无 git 仓改用 `--no-git --stack ... --keywords ... --top 3`）：
   ```bash
   python3 <skill>/scripts/match_postmortems.py --repo <repo> --no-git --keywords i18n --top 3
   ```

### 2. Mid · 写中微护栏（`<1s` 单文件）
常规编码静默；`--mid` 自动跳过 `G12`–`G15` 保 `<1s`，仅触发以下 4 类操作时快检（不跑全量单测/构建/红队）：
- 删本地静态 `import`（防丢传递副作用）
- 新增 `React.lazy` / 重试包装 / `defineAsyncComponent` / `next/dynamic` / `import()` / `setTimeout` / `setInterval`
- 新函数 > 50 行或嵌套 > 3 层（Mid/Post 统一口径）
- 替换静态图（`.png`/`.gif` → `.webp`/`.avif`）或改路由/构建/入口/鉴权支付/i18n 初始化（`[INFO]` 提醒）
```bash
python3 <skill>/scripts/run_pr_gate.py --repo <repo> --mid --file <relative-path>
```

### 3. Post · 写后门禁与验收
1. **定档与 L1 硬检**：
   - Mode A：`T0` 跑 `run_pr_gate.py --repo <repo>` + 关联单测；`T1` 加 `--run-repo-checks`；`T2` 加 `--run-repo-checks --strict-degraded --json`（同分支大 PR 转绿后小改可加 `--since-reviewed`，灰度期可加 `--trial-log .git/code-guard-trial.jsonl`）。
   - Mode B：先经 `gh pr view` 拉准远端双 SHA 并 `git fetch`，再统一 `--audit-mode --no-worktree --base <B> --head <H> --json` 跑 `run_pr_gate.py` / `detect_stack.py` / `match_postmortems.py --shard A|B|C`。
   - **状态与熔断**：`[ERROR]` 立即熔断（含超时 `G8_REPO_CHECK_TIMEOUT`），`compiled_to_l1` 卡片按子包栈隔离；缺编译器报 `DEGRADED_PASS`，未带 `--run-repo-checks` 报 `STATIC_ONLY_PASS`（`--strict-degraded` 返 exit 3，且将 `G4`/`G9`/`G11` 升格阻断 exit 1）。统一行内豁免语法为 `// code-guard-allow: <token> -- <reason>`（兼容 `pr-gate-allow`；非 `single-file-bloat` 豁免与 `.code-guard/config.json` 改动必触发 L2 核验）。
2. **全量用例级单测差集（Mode A `T1`/`T2`，按 `merge-base` 临时 `git worktree` 生成基线；Monorepo 按子包收窄，`--all-pkgs` 全跑）**：
   ```bash
   python3 <skill>/scripts/diff_full_tests.py --repo <repo> --generate-base
   ```
   须满足 `new_failures`/`new_assertion_failures`/`new_suite_load_crashes`/`new_skipped_from_passed`/`vanished_passed_assertions == []`。0 用例报 `EMPTY_TEST_REPORT`（`--allow-empty` 附 `--passWithNoTests`）；崩溃/删通测（正当改名加 `--allow-shrinkage`）阻断；`.skip()` 回归加 `--allow-skipped`；无测试器报 `SKIPPED_NO_TEST_RUNNER`。
3. **构建与有界自愈**：Mode A `T2` 跑生产构建；L1/单测/构建/L2 失败共用最多 **2 轮** 自动修复上限（禁 `.skip`/删断言/`@ts-ignore`/假理由绕过），满 2 轮仍存 P0/P1 立即停机交人工工程师（0 特批）。
4. **L2 零上下文红队与只读探针**：当 `audit_sharding.mode != "none"`（Mode A `T2_*` 或 Mode B）时，**按需懒加载 [`references/l2-pr-audit.md`](references/l2-pr-audit.md)**（仅 Mode B 另载 [`references/l2-report-template.md`](references/l2-report-template.md)）；外部协议/外链无法静态闭环时调用 `scripts/readonly_probe.py`（Mode A 可用 `--record-manual-proof` 写 24h 证明至 `.git/code-guard-probe-cache.json`）；统一输出 **5 行发版决策卡片 + 三态裁定（🔴 阻断 / 🟡 需补证 / 🟢 未发现阻断项）**；Mode A `T2_FULL` 修复后按生产代码净改动分级零上下文复核。
5. **浏览器验收三态契约（Mode A `T2` 涉及 UI 时必标，禁伪造）**：`VERIFIED_BROWSER`（实测亮暗色/窄屏/非默认语言/404/核心交互与懒分片 503 重试，0 报错/0 本地 404）；`DEGRADED_STATIC_AND_UNIT`（无浏览器时附 L1+类型+单测+构建证据）；`BLOCKED`（存在未解错误）。

### 4. L3 · 错题进化与无冲突协作（禁往 `SKILL.md` 堆补丁）
1. **新增私坑 / 无冲突 PR / 仓级配置**：必填 `--domain`/`--severity`/`--one-liner`/`--body-file` + ≥1 项 `--keywords`/`--diff-patterns`；`--scope repo` 必带 `--repo` 写 `.code-guard/postmortems/`（兼容 `.pr-gate/`）；多人并行提共享库 PR 用 `--id date --slug ...`，合并后跑 `--rebuild-index`。仓级 `.code-guard/config.json` 支持 `extra_stack_tags`、`max_code_files`、`max_single_file_lines`、`generated_globs`、`error_boundary_components`、`lazy_helpers`、`irreversible_calls`、`forbidden_wire_methods`、`first_party_api_hosts`、`safe_fetch_helpers`、`gate_allowlist`、`probe_proxy_mode`、`probe_allowed_hosts`。
   ```bash
   python3 <skill>/scripts/add_postmortem.py --print-template > /tmp/pm.md
   python3 <skill>/scripts/add_postmortem.py --domain side-effects --severity P1 \
     --scope repo --repo <repo> --one-liner "一句话根因与修复" --keywords kw1 kw2 --body-file /tmp/pm.md
   ```
2. **L3→L2 投喂、毕业与巡检**：L2 经 `match_postmortems.py --shard A|B|C|all --top 3` 获取带 `fix_hint` 切面错题；`compiled_to_l1` 必须绑定 `[ERROR]` 门禁（严禁 `[WARN]` 假毕业）；同簇 ≥4 条在 `--audit` 提示 3 条毕业方案；超 180 天续期 `--last-reviewed-at YYYY-MM-DD` 或 `archived`：
   ```bash
   python3 <skill>/scripts/add_postmortem.py --set-status <id> --status compiled_to_l1 --l1-check "run_pr_gate.py:G..." [--repo <repo>]
   python3 <skill>/scripts/add_postmortem.py --rebuild-index [--repo <repo>] && python3 <skill>/scripts/add_postmortem.py --audit [--repo <repo>]
   ```
