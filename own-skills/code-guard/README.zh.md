---
description: 面向全栈/多语言扩展架构的代码全链路防错与渐进式错题进化守卫（内置现代前端全栈 React / Vue / Next.js / Svelte / Vite / Webpack / Monorepo + Node.js 后端 / PostgreSQL / Prisma / Redis 切片）。覆盖双模入口（Mode A 本地推前自检 / Mode B 只读 PR 深度审计）、写前自动探栈分级（PRE/T0/T1/T2）、写中 <1s 单文件护栏、写后工作区感知 L1 硬检与声明式只读外部探针、零上下文分片 L2 红队、用例级单测差集，以及基于单文件 YAML 元数据的多人无冲突错题协作飞轮。
prompt_examples:
  - scene: 写代码前自动探栈定级、查相关历史坑并按浅嵌套规范重构
    prompt: 使用 $code-guard 先做写前探栈与 Top-3 错题预警，控制新增代码嵌套 <= 3 层、补齐异步错误边界，并在提 PR 前通过全部 L1 硬检与用例级单测差集。
  - scene: 提交 PR 前对当前工作区或分支做上线级确定性自查
    prompt: 对当前工作区运行 $code-guard，排查删 import 引发的全局副作用丢失、未隔离懒加载、替换静态资源残留、类型/lint 检查以及全量单测回归。
  - scene: 将代码审查或线上新坑以无冲突方式沉淀进团队错题本
    prompt: 使用 $code-guard（L3）的 --id date 模式把这次排查出的问题写入单文件 YAML 元数据错题卡，并执行 --rebuild-index 与 --audit 校验零漂移。
---

# 全链路代码防错与错题进化守卫（Code Guard）

面向全栈/多语言可扩展架构的 **Pre → Mid → Post → L3 四阶段代码防错与渐进式错题进化底座**（当前内置现代前端全栈：React / Vue / Next.js / Svelte / Vite / Webpack / Monorepo；其他语言栈按需扩展 `references/stacks/` 切片，避免非目标仓库误触发）。

## 核心能力（Pre → Mid → Post → L3）

1. **Pre · 写前自动探栈与分级预警（`scripts/detect_stack.py`）**：写代码前自动探测技术栈、包管理器、Monorepo 子包与客观风险档位（`PRE / T0 / T1 / T2`），按需加载 [`references/core-universal.md`](references/core-universal.md) 与命中规范包，并召回 Top-3 历史错题。
2. **Mid · `<1s` 写中单文件护栏（`scripts/run_pr_gate.py --mid --file <path>`）**：常规编码静默；仅在删本地静态 `import`、新增懒加载/动态 `import()`/定时器、函数超 50 行或嵌套超 3 层、替换静态图或改敏感入口时快速提示。
3. **Post · 双模 L1 硬检、声明式只读探针与零上下文分片 L2（`scripts/run_pr_gate.py`、`scripts/readonly_probe.py`、`scripts/diff_full_tests.py`）**：同时支持 **Mode A**（本地工作区感知自检、2 轮有界自愈、大 PR 转绿后 `--since-reviewed` 增量复推）与 **Mode B**（`--audit-mode --no-worktree` 只读 PR 审计，全链路 `RepoReader` 锁定 `<head_sha>` 零脏盘泄漏与 `<untrusted_pr_content>` 防提示词注入）；新增 `G12`–`G15` 提醒门禁、100% 领域无关防 SSRF 只读探针（`rpc|head|get`）、全量用例级单测差集，以及按需懒加载的分片红队协议（`references/l2-pr-audit.md` 与 Mode B 专属 `references/l2-report-template.md`）。
4. **L3 · 单文件元数据无冲突协作与毕业制防臃肿（`scripts/add_postmortem.py`）**：每条错题元数据直接存储在各自 `.md` 顶部 YAML frontmatter 中；多人并行向共享库提 PR 时使用 `--id date` 生成碰撞免疫 ID（`PM-YYYYMMDD-<slug>`），合并前跑 `--rebuild-index` 确定性重建 `index.json` 彻底消除合并冲突；已固化为 `[ERROR]` 级 L1 门禁的错题毕业标 `compiled_to_l1` 移出日常检索；项目私坑写入 `<repo>/.code-guard/postmortems/`（向下兼容 `.pr-gate/`）。

### 团队无冲突贡献错题 PR 流程

```bash
# 1. 打印标准错题卡模板并填写内容
python3 <skill>/scripts/add_postmortem.py --print-template > /tmp/pm.md

# 2. 使用碰撞免疫日期 ID 写入单文件元数据（多人并发提 PR 零编号冲突）
python3 <skill>/scripts/add_postmortem.py \
  --id date --slug short-kebab-slug \
  --domain async-resilience --severity P1 \
  --scope stack --stack-tags react \
  --one-liner "一句话根因与修复防线" \
  --keywords kw1 kw2 --body-file /tmp/pm.md

# 3. 从单文件 frontmatter 确定性重建 index.json 并执行体检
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

## 更新说明

### v1.2.1（2026-12-31）
- **新增 4 张彻底脱敏的通用跨项目错题卡（公共库 `49 → 53` 条）**：
  - `PM-20261229-single-flight-follower-abort-race`：共享 single-flight Promise 须与每个 follower 各自的 `AbortSignal` 竞速并在 `await` 后立即复检 `signal?.aborted`，防止已取消调用方仍拿到 leader 结果并写旧缓存或发回调。
  - `PM-20261231-giant-pr-legacy-component-patching`：垂直拆分小 PR（`≤15` 非测代码文件），改动 `>500` 行老组件时按绞杀者原则先抽 0-UI 纯状态机并用不变量单测锁死再逐页薄接入。
  - `PM-20261231-async-precheck-lock-snapshot-and-back-cancel`：含异步前置校验的提交入口须在首个 `await`（含表单校验）前同步占 `Symbol` 锁并深拷贝提交快照与条目代次，校验及多批执行期双层冻结编辑/刷新入口，点返回/切步/卸载主动取消挂起提交。
  - `PM-20261231-hidden-selector-onchange-semantic-split`：隐藏或复合选择器的 `onChange` 回调须显式三分 `value_only` / `selection_switched` / `metadata_changed`，避免同对象后台状态刷新静默打断待发提交或作废手动刷新。

### v1.2.0（2026-12-28）
- **升级双模统一架构（Mode A 本地推前自检 + Mode B `--audit-mode --no-worktree` 只读 PR 深度审计）**：
  - Mode B 通过强绑定 `RepoReader(..., audit_mode=True)` 封口全部 15 处读盘入口（工作区 0 修改、本地 `.git/code-guard-*` 状态 0 信任、缺 SHA 或互斥参数 exit 2、PR 描述与评论入 `<untrusted_pr_content>` 防注入）。
  - 校准低负担分层路由：新增 `T2_LITE`（敏感小修/轻搬目录单审）、`T2_TARGETED`（`non_ui_logic_loc > 400` 单审、`>300L` 扩整 PR、配置白名单防篡改独立通道）、`-M95%` 纯搬目录降级，以及 Mode A 同分支 `--since-reviewed` 增量复推与 `--trial-log` 灰度计数。
- **严格无环底座（`_lib/diff_utils.py`、`_lib/audit_plan.py`）与 4 条非阻断提醒门禁（`G12`–`G15`）**：
  - `G12_SINGLE_FILE_BLOAT`（永久非阻断、不升格、不强拆单底座 PR）、`G13_FORBIDDEN_WIRE_METHOD`（100% 声明式线缆方法名检测）、`G14_EXTERNAL_FETCH_NO_REDIRECT`（`G14a` SSRF/禁跳转 + `G14b` `credentials:'omit'`，支持 `typeof fetch` 依赖注入别名与 `first_party_api_hosts` 收紧）、`G15_TEST_SILENT_RETURN_GUARD`（双词法管线 `_iter_test_blocks` 拦早退空跑、恒真伪断言与纯条件断言）。
- **100% 领域无关只读外部探针（`scripts/readonly_probe.py`）**：声明式支持 `rpc|head|get` 三模式、Python 3.9 安全 IPv4/IPv6/NAT64 SSRF 防护、Mode B 全三模式未知外链 `UNTRUSTED_PROBE_URL` 0 发包、私有接口 `401/403` 诚实 `PROBE_AUTH_REQUIRED` 降级、企业代理 `system_allowlist` 白名单及 `--record-manual-proof` 24h 本地落盘证明。
- **按需懒加载零上下文分片 L2 与切片增强**：新增 `references/l2-pr-audit.md`（55L，含 `>300L` 100% Hunk 并集不变量、六级验证阶梯、零冲突三类放行表与按生产改动分级复核）与 Mode B 专属 `references/l2-report-template.md`（59L，12 章可转飞书报告 + ≤10 行白话结论 + 可复制评论骨架）；更新 `core-universal.md`、`domains/web3.md`（三通道声明式嗅探 + 5 大资金铁律）、`stacks/node-backend.md`、`stacks/testing.md`；新增 `match_postmortems.py --shard A|B|C|all` 带 `fix_hint` 投喂与 22 项纯标准库单测（`tests/test_code_guard_v12.py`）。
- **新增 2 张彻底脱敏的跨项目精选错题卡（公共库 `47 → 49` 条）**：收录 `PM-20261224-solana-rpc-wire-method-genesis-and-ata`（`web3`：原始 JSON-RPC 线缆方法名、代理 `getGenesisHash` 实网核验与主 ATA 推导校验）与 `PM-20261224-offchain-fetch-manual-redirect-and-image-ssrf`（`universal`：链下/外链 `redirect:'manual'`/`credentials:'omit'` 与图片 URL SSRF 加固）。

### v1.1.1（2026-12-23）
- **收口 PR #334（11 条原料 → 3 张精选卡片，公共库 `44 → 47` 条）**：
  - 扩充 `references/domains/web3.md`（新增 `@solana/kit` / `@solana/spl-token` 探测及 Solana 交易可写 ATA 安全、Token-2022 `TransferHook` 启用状态校验、V1 `loadedAccountsDataSizeLimit`、WSOL 内部划转与来源归因核验）与 `references/stacks/node-backend.md`（Node ESM 打包 `__filename` 与空闲连接回归）。
  - 新增 `PM-20261223-solana-tx-...`（`web3`：辅助/多跳 ATA 误拒与死循环重试、未启用 `TransferHook` 误拒、V1 交易数据加载上限）、`PM-20261223-solana-wsol-...`（`web3`：WSOL 内部划转误记支出、`multisigAuthority` 漏标与只读地址误归因）与 `PM-20261223-node-esm-...`（`node-backend`：ESM 打包漏 `__filename` 致空闲后 RPC 超时）；补充完善 `PM-039`（`lamports` 归零）、`PM-041`（切换交易对旧报价）与 `PM-046`（排行榜与明细页估值口径/时点对齐）。

### v1.1.0（2026-12-22）
- **新增首个非前端技术栈切片（`references/stacks/node-backend.md`）**：检测到 Express / Fastify / Koa / Hono / NestJS / Prisma / PostgreSQL / Redis / SQLite 依赖时自动按需加载，覆盖连接池强制 UTC、受限角色列级权限、事务内 `clock_timestamp()` 双检写租约、Redis Streams `NOGROUP` 容错、并行 SSE 单一汇总结束帧、OAuth 原子消费挑战、反向代理限流隔离及发布脚本防呆。
- **新增 2 条零误报 L1 静态硬检（`scripts/run_pr_gate.py`）**：`G10_ASYNC_OR_RETURN_PROMISE_EXECUTOR`（`[ERROR]`，拦截 `new Promise(async ...)` 与构造器内直接 `return fn()` 挂死）及 `G11_FLOAT_DECIMAL_SCALING`（`[WARN]`，`--strict-degraded` 下阻断 `Number()/parseFloat() * 10**decimals` 浮点精度丢失）。
- **全员 85 条历史踩坑原料去重收口（`28 → 44` 条高密度错题）**：合并 6 位团队成员贡献并提炼为 `PM-039`–`PM-054`（并补充完善 `PM-008` 与 `PM-022`），覆盖数值 `0` 被 falsy 吞掉、超时误判失败致重复提交、`A→B→A` 旧异步覆盖、取消信号/轮询重叠/并发扎堆、SSE 提前发结束帧、单点失败熔断与错误写空缓存、高精度定点与单位绑定、预渲染 `noindex`/站点地图分片缓存漂移、React 焦点/登录闪屏、PostgreSQL 时区与列权限、分布式租约/Redis 恢复流、OAuth/代理限流与确定性测试边界。

### v1.0.0（2026-12-22）
- **正式升级为 `code-guard` 多栈可扩展底座**：在 `frontend-pr-gate` 基础上升级为全链路防错与错题进化架构，涵盖 `PRE/T0/T1/T2` 自动探栈分级、`<1s` 写中单文件护栏、工作区感知与 Monorepo 隔离的 L1 硬检与用例级单测差集，并全面支持 `.code-guard/` 配置/私坑目录（100% 向下兼容 `.pr-gate/` 与 `pr-gate-allow`）。
- **无冲突团队协作错题架构**：内置零依赖 YAML frontmatter 解析/序列化器（`_lib/frontmatter.py`），支持 `--id date` 碰撞免疫日期 ID、`--rebuild-index` 确定性索引重建、`--sync-frontmatter` 幂等同步及 `--audit` 前后元数据漂移校验。
- **精选通用前端错题库**：收录 28 条经完整脱敏的跨项目通用/前端栈高频错题（`active=24`、`compiled_to_l1=4`），0 单仓业务私有词汇泄漏。
