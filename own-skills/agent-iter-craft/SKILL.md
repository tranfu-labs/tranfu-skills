---
name: agent-iter-craft
display_name: Agent Iter Craft
display_name_zh: Agent 自主迭代协议
description: >
  Domain-agnostic methodology for autonomous, evidence-driven AI Agent iterative optimization of any product, artifact, workflow, or prompt.
  Shifts from human trial-and-error to an autonomous Agent loop guarded by framing checks, orthogonal SSR blind review, domain anti-slop catalogs, ML-style best-ckpt rollback & early stopping, live HTML dashboards, and SHA-256 tamper-proof gates.
  Use when a user wants to iteratively refine subjective quality across multiple rounds ("帮我迭代优化 X", "效果不好多试几轮").
  Do NOT trigger for single-shot explicit edits, pure Q&A, or tasks fully verified by existing unit tests alone.
version: 0.1.3
author: aquarius-wing
updated_at: 2026-12-15
origin: own
---

# Agent Iter Craft · 轻量自主迭代与防退化协议

> **核心闭环**：`先起一版能干活的提示词 → 轻量对齐核心评审物与角色 → 产出真实产物 → 熔断硬检 + 独立盲审产物 → 针对痛点学标杆并迭代提示词（或产物）→ 扩样本与扩角色验稳定`。
>
> **默认保持宽松轻量**：不要把简单任务包装成沉重仪式；只守住「**审对东西、改得可归因、退步能回滚、看板不出错**」四条底线，把自由度留给现场证据。

---

## 一、开局轻量对齐（开跑前只做 1 次简短确认）

默认先把任务当成一个**制作该任务的提示词**来起步；在启动多轮自动迭代前，用一屏极简摘要和用户确认 4 件事（绝不抛冗长问卷）：

1. **核心评审物（Primary Target）与非重点（Out of Scope）**——**防审偏第一铁律**
   - 明确写死这次评审的主体是什么、什么只是载体。
   - *例*：做一份 HTML 研报时，`核心评审物 = 研报内容本身（洞察、论据、结构）`，`非重点 = HTML 样式细节（只要正常渲染、可读即可，不作为扣分主因）`。
2. **迭代模式（按任务形态自适应，不写死）**
   - **模式 A · 迭代制作提示词（默认）**：每轮改制作提示词 → 重新生成产物 → 盲审产物。适合**可复用生成类任务**（播客、研报、长文、文案、分析流等），最终沉淀稳定的制作提示词。
   - **模式 B · 迭代产物 / 混合模式**：直接在当前成品上增量修改（必要时同步沉淀设计规范/提示词）→ 盲审产物。适合**一次性原型、复杂网页或软件工程**，避免每轮推倒重来。
   - 若用户未指定，Agent 按任务性质推荐一档并在开局一句话确认。
3. **评审角色面板 + 痛点与目标**
   - 围绕**核心评审物**列出 **3–5 位**互相制衡的具体角色（具体消费场景 + 痛点 + 弃用底线，绝不套用万能空泛模板，详见 `references/ssr-blind-review.md`）。
   - 写清当前最想解决的 1–2 个问题与可观察目标（未指定预算时默认最多 **5 轮**，`patience = 2` 早停）。
4. **初始参考标杆（可选）**
   - 顺手问一句用户有没有心里认可的标杆案例（有则入初始池；没有可先跑 V0 暴露痛点后再按需找）。

> 确认无误后进入自主迭代；每跑完一轮就刷新并贴出 HTML 看板链接（不阻塞继续跑）。

---

## 二、按产物形态自适应的「评审方式 + 熔断机制」

不同产物不能一刀切套用“随机抽样”，评审方式和熔断规则必须贴合产物形态：

| 产物形态 | 评审方式（怎么看） | 熔断机制（什么情况直接拦停，不浪费主观盲审） |
|---|---|---|
| **长内容 / 流式产物**<br>（播客、视频、长文、研报） | 按自然章节/分段体验，或**头 + 中 + 尾多点抽样**（专抓后半段规则漂移） | ① 确定性硬检不过（格式、长度、事实红线、AI 套话）；<br>② 评审角色中途 `reject/drop` 触发早退熔断 |
| **网页 / 交互原型 / UI** | **不抽样，按用户主路径顺序枚举**<br>（首屏 → 核心操作流 → 边界/空状态） | 白屏、控制台报错、核心交互失效、严重遮挡错位 → **直接功能熔断**，先修好再盲审 |
| **代码 / 工作流 / 数据管线** | **按用例矩阵遍历**<br>（标准样本 + 边界/脏数据样本） | 单测失败、运行崩溃、输出结构不合法 → **直接确定性熔断** |

### 独立盲审铁律（1 角色 = 1 全新并发 Subagent）
- **严禁写作者自评，也绝不让 1 个 Agent 一人分饰多角**（防同脑串味）。
- 每轮为每位角色各起 1 个全新的无状态 `flash` Subagent 并发盲审，彼此不可见；待评产物必须去标识化（去掉版本号、文件名暗示），只喂最终真实形态的成品。
- **先自由吐槽，再映射 L1–L5 SSR 分**（防 LLM 直接打分扎堆 4.0–4.5），跑完用 `scripts/aggregate_reviews.py` 汇总为标准 `review.json`。
- 反 AI Slop 避雷清单位于 `references/anti-slop/`，按领域按需加载，不要把无关领域的清单塞给评审（尤其不要给审“内容”的角色塞“网页 UI”清单）。

---

## 三、单轮自主闭环（严禁提前写死 V1–V5 计划）

> 宪法模板见 `references/program-template.md`；账本规范见 `references/ledger-schema.json`。

1. **绝不提前预设后续轮次方向**：每一轮的靶子，必须由上一轮盲审暴露出的最大硬伤与自省现场生成。
2. **痛点驱动的外部学习案例（按需引入，不盲目乱塞）**：
   - 当盲审暴露明显短板或连续 2 轮涨不动时，**针对该具体痛点**主动寻找 **1 个外部真实顶级案例**（鼓励跨渠道/跨风格）：
     - **拆技法**：只提炼 1–2 条可迁移的底层原子机制，写入下一版提示词（绝不照抄表层形式）；
     - **标杆 1v1 对照（Anti-Goodhart）**：若该案例可匿名化（文本/研报/播客/文案），抽同等体量切片与本轮产物做匿名 1v1 盲测，防止内部自评分数膨胀；若带强品牌辨识度无法匿名（如知名产品网页），则做同视角并排差距拆解，不强行伪盲测。
3. **单变量改动（Ablation 原则）**：从当前 `best_ckpt` 分叉，每轮默认只验证 **1 个清晰主改动**（早期 V0 若顶层方向跑偏可直接重构，方向对了再单变量精修），确保胜负可归因。
4. **固定核心盘 + 增量扩样本 & 扩角色（不加随机，靠扩容验稳定）**：
   - **迭代过程不注入随机噪声**。
   - **固定初始核心角色盘不动**（保证 V0 → Vn 纵向可比）；随着提示词收敛，**递增加入新的未见样本（Holdout）和新的挑剔视角角色**（例如角色从 4 人扩到 6–8 人、换全新输入素材），检验同一套提示词在更广样本、更多角色下是否依然稳定不掉分。
5. **诚实记账与 ML 风格回滚**：
   - 每轮记入 `ledger.json`：
     - **硬检熔断 / 核心退步** → `discard`，**立刻回滚到 `best_ckpt`**，严禁在退步版上继续叠改；
     - **复合改动退步** → `ablate`，退回 `best_ckpt` 拆成单改动重测；
     - **新样本涨、旧样本退** → `adjust`，不覆盖全局 `best_ckpt`，定位冲突边界或按场景轻分叉；
     - **核心改善且无退步** → `keep`，晋升为新 `best_ckpt`；
     - **连续 2 轮无增益（`patience = 2`）** → 先针对瓶颈学 1 个新外部案例破局；仍无增益则 **Early Stopping** 交付当前 `best_ckpt`。
6. **每轮原地刷新同一份带 DOM 自检的统一 HTML 看板**：
   ```bash
   python3 ~/.agents/skills/agent-iter-craft/scripts/render_dashboard.py --dir <exp-dir>
   ```
   - 同一份 `dashboard.html` 有机整合**上方多轮演进总览（V0 → Vn 曲线 + 账本）**与**下方可点击切换的单轮盲审详情（留存曲线、角色热力图、SSR 卡片、1v1 竞技场、P0/P1/P2）**；若直接指向单个轮次目录也能独立渲染。
   - 内置**数据归一化兜底**与 **Node.js DOM 渲染自检**，确保零空白、零 JS 报错；每轮跑完原地刷新并贴出链接（首次可加 `--open` 在浏览器打开）。

---

## 四、收尾对齐与 Skill 升级建议（跑完后必做）

迭代收敛或早停后，不要默默结束，做一次简洁的收尾对齐：

1. **交付最终成果**：给出 `best_ckpt` 对应的最终制作提示词（或产物）、核心演进轨迹（链接到 `dashboard.html`）以及沉淀出的精简通用原则（建议蒸馏到 ≤10 条，避免补丁无限堆砌）。
2. **实事求是建议是否升级为 Skill**：
   - **建议升级为 Skill**：高频复用、流程多步骤、且沉淀出了可复用的确定性硬检/防退化门禁（必要时用 `scripts/check_blind_gate.py` 绑定 SHA-256 盲审硬锁）；
   - **没必要升级为 Skill**：一次性任务、或一份精炼提示词就已经足够稳——**直接坦诚告知用户“没必要做成 Skill，留好这份提示词就行”**，绝不为封装而封装。

---

## 附带资产目录

- `references/program-template.md`：轻量实验宪法模板（含核心评审物锁、迭代模式、扩容稳定性计划）
- `references/ssr-blind-review.md`：独立零上下文 SSR 盲审模板（1 角色 = 1 并发 Subagent，含 `primary_target` 边界锁）
- `references/ledger-schema.json`：诚实实验账本规范（含外部学习案例、扩容样本/角色记录、`best_ckpt` 回滚字段）
- `references/anti-slop/`：按领域拆分、按需加载的 AI Slop 避雷清单（切勿跨领域混塞）
- `scripts/aggregate_reviews.py`：并发单角色盲审 JSON 汇总脚本
- `scripts/render_dashboard.py`：一体化交互式 HTML 看板（整合多轮 V0 → Vn 演进总览 + 单轮盲审详情联动切换，含兜底清洗 + Node DOM 自检）
- `scripts/check_blind_gate.py`：可选的 SHA-256 绑定独立盲审硬锁脚本（用于升级为生产 Skill 时卡点）
