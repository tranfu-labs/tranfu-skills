---
description: "[已弃用 — 已升级并迁移至 code-guard] 前端低缺陷 PR 交付与渐进式错题本门禁系统：前置解耦与浅嵌套编码规范（L0）、零 Token 本地确定性硬检与 Jest/Vitest 全量单测差集脚本（L1）、基于 JSON 索引的 O(1) 按需错题本召回与 9 条精炼红队清单（L2），以及将新 Bug 沉淀为永久护栏的错题进化飞轮（L3）。"
prompt_examples:
  - scene: 重构前端模块并要求浅嵌套、低耦合交付
    prompt: 使用 $frontend-pr-gate 重构该组件，严格控制新增代码嵌套不超过 3 层、补齐异步错误边界，并在提 PR 前通过全部 L1 硬检与全量单测差集。
  - scene: 提交前端优化或功能 PR 前做上线级自查
    prompt: 对当前分支相对 origin/main 运行 $frontend-pr-gate，排查删 import 引发的全局副作用丢失、替换图片残留、裸 React.lazy 风险并召回相关历史错题。
  - scene: 将代码审查或线上新发现的 Bug 沉淀为长期防线
    prompt: 使用 $frontend-pr-gate（L3）把这次排查出的 Bug 沉淀进结构化错题本，并优先补齐 L1 自动检查规则或单测护栏，防止复犯。
---

# 前端低缺陷门禁与错题本（Frontend PR Gate · 已弃用）

> [!WARNING]
> **已弃用 — 请迁移至 [`code-guard`](../code-guard/SKILL.md)**：本 Skill 已正式升级并更名为 **`code-guard`**（`own-skills/code-guard`），新增自动探栈分级（`PRE/T0/T1/T2`）、Mid 阶段 `<1s` 单文件护栏、工作区感知 L1、用例级单测差集、单文件元数据无冲突协作与毕业制防臃肿架构，并预留多语言扩展能力。本目录仅保留历史归档兼容，请直接安装 [`code-guard`](../code-guard/SKILL.md)（原生兼容旧仓 `.pr-gate/` 错题本目录）。

面向前端日常开发、重构与性能优化 PR 的 **4 层低缺陷交付与渐进式错题本系统**——既在写代码前约束解耦与浅嵌套，又在提 PR 前用确定性脚本自动拦截高危回归，并通过按需索引让错题本越积累越准、却不会拖垮上下文消耗。

## 核心能力

1. **L0 前置解耦与浅嵌套规范（`references/l0-coding-standards.md`）**：要求新增控制流嵌套 ≤ 3 层（优先早返回）、纯工具 0 顶层副作用、异步加载必配 `ErrorBoundary`/`.catch()`/`clearTimeout`、单 PR 聚焦单一目标（建议 ≤ 15 个非测试代码文件）。
2. **L1 确定性本地硬检脚本（`scripts/run_pr_gate.py`、`scripts/diff_full_tests.py`）**：零 LLM Token 消耗，自动扫描新增代码深嵌套、裸 `React.lazy`、无 `.catch()` 的动态 `import()`、未清理 `setTimeout`、删除静态 `import` 链上的隐式顶层副作用（如 `axios.defaults` / `interceptors` / `setDefault`）、替换 `.webp` 后的 `.png/.gif` 残留，并对比 `origin/main` 全量单测差集确保 `0` 新增失败。
3. **L2 渐进式按需错题召回与精炼红队清单（`scripts/match_postmortems.py` + `postmortems/index.json`）**：只读轻量索引按文件 glob、diff 正则与关键词打分，仅返回最相关的 Top-K 历史错题卡片路径按需精读；即使错题本扩到 500+ 条，单次消耗依然恒定极低。
4. **L3 错题进化飞轮（`scripts/add_postmortem.py`）**：每次外部审查或线上发现新 Bug，优先下沉为 L1 自动检测规则或单测护栏，再通过 CLI 结构化入库，避免 `SKILL.md` 无限膨胀。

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

## 更新说明

### v0.2.1（2026-12-22）
- **弃用与迁移公告**：本 Skill 已正式升级并更名为 [`code-guard`](../code-guard/SKILL.md)（`own-skills/code-guard`），后续功能迭代与错题本维护全部在 `code-guard` 进行。本目录保留现有脚本与文件供旧环境兼容，`code-guard` 原生向下兼容仓库已有 `.pr-gate/` 目录。

### v0.2.0（2026-12-21）
- **L1 门禁脚本升级**：`run_pr_gate.py` 新增 `G6_LAZY_IMPORT_AFTER_SIDE_EFFECT`（拦截链上授权/签名后再动态 `import()` SDK）、`G7_I18N_FALLBACK_RACE`（检测缺少请求代次校验的 i18n 异步回退覆盖）、`--run-repo-checks`（自动执行仓库 `package.json` 中 `check:*` 脚本，禁止缺 CLI 静默跳过），并收紧 `G3_LAZY_NO_ERROR_BOUNDARY` 强制布局非核心组件配局部错误边界；`diff_full_tests.py` 支持 Vitest 自动识别、`--reuse-head` 与 git worktree 路径归一化。
- **L0/L2 规范补齐**：`l0-coding-standards.md` 与 `l2-red-team-checklist.md`（精炼至 9 条）补充替换底层核心库边界等价单测、懒加载 Provider/弹窗隐式副作用盘点，以及浏览器 503/慢网超时故障注入要求。
- **结构化错题本扩容（13 → 21 条）**：新增 `PM-014` 至 `PM-021` 案例卡片，覆盖 CDN 404 immutable 缓存投毒、`React.lazy` 假重试、手写 JSON-RPC Gas 零值/批量语义漂移、授权后加载 SDK、侧栏非核心组件 503 冲垮交易页、冷启延迟钱包遗漏隐式功能、i18n 异步回退竞态与 `check:i18n` 回归、以及 barrel 绕过破坏 `vi.mock` 与 Rollup `manualChunks` 陷阱。

### v0.1.0（2026-12-18）
- 初始版本：内置 L0–L3 四层门禁体系、`run_pr_gate.py`/`diff_full_tests.py`/`match_postmortems.py`/`add_postmortem.py` 脚本与 `PM-001`–`PM-013` 错题卡片。
