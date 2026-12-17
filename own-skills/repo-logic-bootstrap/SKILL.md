---
name: repo-logic-bootstrap
display_name: Repo Logic Bootstrap
display_name_zh: 仓库逻辑管理冷启动
description: >-
  Bootstrap or audit lightweight, code-verified repository logic management
  (root AGENTS.md map + <=60-line core module AGENTS.md with Golden Path,
  Hard Red Lines, and Tiered Verification + 10-second PR drift check) for any
  codebase, verified by deterministic path checks and 3-role blind review.
version: 0.1.0
author: aquarius-wing
updated_at: 2026-12-17
origin: own
---

# Repo Logic Bootstrap — 跨仓库轻量逻辑管理冷启动协议

> **核心原则**：只写代码表达不出来的 10%（**抄哪个模板、绝不能破的红线、怎么校验**），把机械清单下沉到类型/单测/Lint；严禁不查源码直接总结旧文档，严禁把治理做成拖慢小 PR 的官僚流程。

---

## 一、先侦察真实代码（严禁盲信旧 README / ADR）

在目标仓库（建议在干净分支或新 worktree）并行核实 4 类一手事实：
1. **目录与高频改动区**：`git log -n 20 --stat` 找出真正高频演进的 1–3 个稳定核心目录（探索/一次性脚本区不建红线）。
2. **构建、Lint 与 CI 真相**：读 `.github/workflows/`、`package.json` / `go.mod` / `pyproject.toml`、`Dockerfile`、`.dockerignore`，以及**自定义 Lint / 编译期穷举守门**（如 `eslint.config.*`、`eslint-rules/`、TS `Record<Union, ...>` 穷举表）——明确哪些规则已被机器硬卡、本地能跑什么、CI 漏跑了什么。
3. **跨层耦合点**：找出新增一个核心业务对象（如新渠道、新榜单、新任务类型）时，后端/前端/数据库/配置/单测/Mock 必须联动的精确文件与符号，并区分**生产实现**与 `mock/` / `stories` 原型目录。
4. **已有文档与惯例**：检查是否已有根 `AGENTS.md`、子目录 `AGENTS.md`、PR 规范或 ADR 标记惯例（中英文风格保持一致）。

---

## 二、落盘最小治理三件套（严控篇幅，冷冻历史旧债）

不重写历史文档或旧 ADR，只落地以下最小集合：

### 1. 核心模块 `AGENTS.md`（每仓先建 1–3 份，单份严控 ≤60 行）
固定三段结构：
- **1. 黄金参考模板**：点名“同类新需求唯一抄哪个文件/模块”，明确标注不要抄的历史旧写法。
- **2. 现行硬红线**：只写代码无法自证的禁止项、数据/资金/安全护栏、以及**精确到文件路径与符号名**的跨层联动清单（绝不写 `web/` 这类大泛指路径）。
- **3. 分级校验方式**：区分高风险改动（必跑单测/构建）与 10 行以内小修（无本地环境时允许如实注明，切勿伪称通过）；给出的命令必须考虑 `.dockerignore`/夹具/环境变量，保证可直接复制跑通。

### 2. 根 `AGENTS.md` 索引（≤100 行）
只做渐进式披露导航地图（项目定位 + 核心边界 + 各模块 `AGENTS.md` 与 PR 规范路径），不堆砌实现细节。

### 3. PR 10 秒逻辑防漂移自检（并入现有 PR Skill 或 PR 模板）
- **单问触发**：扫一眼 `git diff --stat`，只问“本次是否**新增或推翻**了对应模块的黄金模板、业务口径或硬红线？”
  - **否**（绝大多数小修或按既有模板实现）→ **直接跳过**，无需翻查旧 ADR，交付汇报**直接省略**逻辑同步行（禁止凑字数）。
  - **是** → 顺手在对应目录 `AGENTS.md` 改那 1 行（删旧补新，保持 ≤60 行）；若推翻旧 ADR，仅在旧 ADR 顶部按仓库惯例补一行取代标注。
- **校验口径统一**：PR 预检直接引用模块 `AGENTS.md` 第 3 节，禁止两份文档松紧打架。

---

## 三、强制自动化硬检 + 3 角色并发盲审（不可跳过，取代人工复核）

> **零人工复核铁律**：用户实战时不会逐行复核文档。以下两道门禁全部通过才允许交付，否则必须修复并重跑。

1. **确定性脚本硬检（必跑，exit 0 才允许进入盲审）**：
   ```bash
   python3 ~/.agents/skills/repo-logic-bootstrap/scripts/verify_agents.py --repo <repo-root>
   ```
   自动校验：根 `AGENTS.md` ≤100 行、模块 `AGENTS.md` ≤60 行、文档中所有反引号文件路径 100% 磁盘存在、`package.json` 脚本真实存在。
2. **3 位独立并发 `flash` Subagent 盲审**（1 角色 = 1 无状态 `research` Subagent，可只读抽查真实源码）：
   - **P1 · 陌生接需求 Agent**：优先给 **1–2 个用户当前真实待做需求**（无则模拟 1 个常见扩展需求），检验能否 30–60 秒找准唯一模板、不漏跨层文件，并顺手提前暴露真实需求的隐藏架构冲突。
   - **P2 · 反官僚小 PR 工程师**：模拟 1 行样式/文案改动 + 5 行参数小修，检验小 PR 是否 10 秒内零摩擦跳过且无口径矛盾。
   - **P3 · 硬核实据审查者**：逐条核对文档路径、符号、CI/Docker/单测命令与真实代码是否严丝合缝，专抓“文档说能跑、实际必挂”的假命令与泛指路径。
3. **硬退出条件与交付收据**：
   - 必须满足：`verify_agents.py` 返回 `HARD_GATE_PASS` + 3 位盲审均 `accept` 且 `hard_constraint_failures == 0`、`hallucinations == 0`。
   - 交付时只输出 **3 行自证收据**（脚本实测文件与路径数 + 3 角色盲审结果与修复摘要 + 实际跑过的校验命令），让用户 5 秒可放心合入。
