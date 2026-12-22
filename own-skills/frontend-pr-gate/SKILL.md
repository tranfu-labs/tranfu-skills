---
name: frontend-pr-gate
display_name: Frontend PR Gate (Deprecated)
display_name_zh: 前端低缺陷门禁与错题本（已弃用，请迁移至 code-guard）
description: >-
  [已弃用 / Deprecated：本 Skill 已升级并更名为 code-guard（own-skills/code-guard），新安装与日常使用请迁移至 code-guard，旧仓 .pr-gate/ 错题本可无缝兼容]
  前端低缺陷交付与渐进式错题本门禁系统。涵盖 L0 前置解耦与浅嵌套编码规范（嵌套<=3、早返回、副作用显式化、小粒度 PR）、
  L1 确定性硬检脚本（全量测试差集 vs origin/main、删 import 传递副作用扫描、替换资产残留扫描、异步容错/嵌套扫描）、
  L2 渐进式按需错题本召回（O(1) Token 匹配，不整本塞上下文）与精炼红队审查、以及 L3 错题进化飞轮。
  Use when 准备编写、重构、优化或提交前端 PR，或用户要求“做好代码规范防嵌套”“用错题本/门禁排查 PR 避免遗漏 Bug”“把新 Bug 沉淀进错题本”时触发。
version: 0.2.1
author: 06666666
updated_at: 2026-12-22
origin: own
---

# Frontend PR Gate · 前置规范 + 机器硬检 + 按需错题本（已弃用）

> [!WARNING]
> **已弃用 / Deprecated**：本 Skill 已全面升级为 [**`code-guard`**](../code-guard/SKILL.md)（全链路代码防错与错题进化守卫，内置现代前端全栈并支持多语言扩展），原有脚本与历史文件仅做归档兼容，不再新增功能迭代。
> - **迁移建议**：安装 [`own-skills/code-guard`](../code-guard/SKILL.md) 并卸载旧版 `frontend-pr-gate`。
> - **平滑兼容**：`code-guard` 自动向下兼容目标仓库已有 `.pr-gate/` 错题目录与配置，无需手工迁移历史记录。

> **设计铁律**：
> 1. **前置写干净（L0）**：落笔时就控制嵌套 ≤ 3 层、纯函数与副作用解耦、单 PR 聚焦单一目标。
> 2. **机器兜底（L1）**：凡能脚本检查的（全量测试差集、删 import 副作用、旧资源残留、裸 lazy/import/setTimeout）一律跑脚本，**绝不靠 AI 肉眼记忆**。
> 3. **渐进召回（L2）**：错题本目录按需匹配——**严禁把 `postmortems/cases/` 全量读入上下文**；始终先跑 `match_postmortems.py` 只拉 Top-K 命中的案例卡片，即使错题本长到 500+ 条，单次消耗仍恒定极低。
> 4. **进化飞轮（L3）**：每次出现漏网 Bug，优先编译进 L1 脚本或仓库单测护栏，再用 `add_postmortem.py` 写入结构化索引与案例卡片。

---

## 执行流程（4 步闭环）

### Step 0 · 写代码前（L0 前置规范 + 事前错题预警）
1. 开始改代码前，先用关键词按需查询相关历史错题（不加载无关案例）：
   ```bash
   python3 scripts/match_postmortems.py --no-git --keywords "<模块/技术关键词>"
   ```
   仅对命中的高相关卡片用 `read_file` 精读。
2. 需要细化编码约束时按需阅读 [`references/l0-coding-standards.md`](references/l0-coding-standards.md)：
   - 控制流嵌套 **≤ 3 层**（优先 Guard Clauses 早返回，拆分 ≤ 50 行具名纯函数）。
   - 纯工具文件 **0 顶层副作用**；全局初始化显式挂在应用入口。
   - 每个 `React.lazy` 必配 `ErrorBoundary` + 局部 `<Suspense>`；每个动态 `import()` 必配 `.catch()`；每个 `setTimeout` 必配 `clearTimeout` 与卸载清理。
   - **小粒度原子 PR**：单 PR 只做 1 个清晰目标（建议非测试代码文件 ≤ 15 个）。

### Step 1 · 改完代码后，先跑 L1 确定性硬门禁（必做，零上下文浪费）
1. **运行静态硬检 + 仓库自检 + 自动错题本匹配**：
   ```bash
   python3 scripts/run_pr_gate.py --repo <repo-path> --base origin/main --head HEAD --run-repo-checks
   ```
   - 出现 `[ERROR]`（`G3_LAZY_NO_ERROR_BOUNDARY` / `G3_DYNAMIC_IMPORT_NO_CATCH` / `G5_REPLACED_ASSET_RESIDUAL` / `G6_LAZY_IMPORT_AFTER_SIDE_EFFECT` / `G8_REPO_CHECK_FAILED`）→ **直接熔断修复，不进入主观审查**。
   - 出现 `[WARN]`（尤其 `G4_DELETED_IMPORT_SIDE_EFFECT` 删 import 传递副作用、`G2_NESTING_DEPTH` 深嵌套、`G3_SETTIMEOUT_NO_CLEANUP`、`G7_I18N_FALLBACK_RACE`）→ 逐条核实并消除隐患。
   - 查看脚本输出的 **Matched Historical Postmortems（Top-K）**，按需只读命中的 1–3 篇案例卡片确认无复犯。

2. **运行全量单测差集门禁（严禁只跑自选子集）**：
   - 先在 `origin/main` 缓存一次基线 JSON（若不存在），再跑全量差集：
     ```bash
     python3 scripts/diff_full_tests.py \
       --repo <repo-path> \
       --base-json /tmp/base_jest.json \
       --head-json /tmp/head_jest.json
     ```
   - **硬标准**：`new_failures == []`（允许仓库历史存量失败，但本 PR 新增失败套件必须为 **0**）。

3. **真实构建、仓库自检与故障注入核验**：
   - 必须跑通仓库 `package.json` 自有 `check:*` 脚本（如 `check:i18n`），缺工具直接报阻断，严禁静默跳过；生产构建核对无旧资产残留与 chunk 缓存分层。
   - 真实浏览器覆盖 **亮色 + 暗色 + 移动端 + 非默认语言 + 核心交互/404**，0 报错/0 本地 404；凡新增非核心 `lazy()` 分片须做 **503 故障注入**，凡延迟加载 Provider 须做 **慢网超时验证**。

### Step 2 · L2 精炼红队审查（仅在 L1 全绿后触发）
- 读取 [`references/l2-red-team-checklist.md`](references/l2-red-team-checklist.md)（仅 9 条高密度人工/AI 必查项）。
- 涉及中高风险改动或用户要求深度把关时，可配合 `agent-iter-craft` 发起独立无状态红队盲审，把 L1 报告 + 命中的 Top-K 错题卡片一并喂给评审官，避免重复踩坑。

### Step 3 · L3 错题进化飞轮（每次外部审计/线上新发现 Bug 必执行）
收到同事审计或线上新 Bug 后，按顺序固化：
1. **先问能否自动化**：优先补充 1 条 L1 检查规则（`scripts/run_pr_gate.py`）或在目标仓库补 1 条 Jest 边界/契约单测。
2. **注册进结构化错题本**（绝不直接往 `SKILL.md` 里堆流水账）：
   ```bash
   python3 scripts/add_postmortem.py \
     --id PM-XXX-short-slug \
     --domain side-effects|async-resilience|i18n-routing|build-cache-assets|testing|state-ui \
     --severity P0|P1|P2 \
     --one-liner "一句话根因与教训" \
     --file-globs "src/..." \
     --diff-patterns "..." \
     --keywords "..." \
     --l1-check "对应 L1 门禁或单测名" \
     --body-file /tmp/pm_body.md
   ```
3. **定期精炼**：`references/l2-red-team-checklist.md` 永远保持 ≤ 10 条通用模式，防止提示词膨胀导致注意力稀释。
