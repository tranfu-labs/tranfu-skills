---
description: 面向已有设计风格与 Storybook 代码仓库的长程 UI 一致性、UX 信息层级与防退化守护协议：先锁定既有 Primitives 与唯一标杆 Story，规范单一 5 槽位纯视图 Story 与反恒真 play 断言，执行 6 维 Chrome 真渲染硬检并对照标杆真图做并排盲审。
prompt_examples:
  - scene: 在已有设计语言下开发新页面并防视觉跑偏
    prompt: 使用 $ui-guard 对标 WithdrawPageView 开发新的中转转账页面，补齐唯一 5 槽位 Story 与 play 断言，跑完 Chrome 截屏硬检并做并排真图盲审。
  - scene: 为存量组件补齐标准 Story 并排查表格/弹窗边界溢出
    prompt: 使用 $ui-guard 为 CoinbaseAddressTable 补齐 5 槽位纯视图 Story 与搜索过滤 play 断言，并用 Chrome 硬检验证零纵向溢出。
  - scene: 修改共享基础组件并防止改 A 崩 B
    prompt: 使用 $ui-guard（L2）为共享组件 PlanPanel 新增显式 opt-in 样式参数，确保不破坏既有兄弟页面的视觉基线。
---

# 长程 UI 与 UX 防崩守护（UI Guard）

面向**已有设计风格与 Storybook 的代码仓库**的长程 UI 一致性、UX 信息层级与防退化守护协议（不做 0→1 创意发散）。

## 核心闭环

1. **锁锚点与分级（L0 / L1 / L2）**：先锁定既有 `Primitives` 与唯一同类标杆 Story；10 行以内的微小文案/样式调整走 L0 快速通道，不繁重。
2. **受控实现与防乱 5 规矩**：纯视图隔离、共享原语非破坏显式 opt-in、单屏主色唯一焦点、多账户截断保留末尾账户号、唯一 ASCII 5 槽位 Story 与反恒真 `play` 断言。
3. **6 维 Chrome 真渲染机器硬检（`scripts/capture_stories.mjs`）**：兼容 Portal 弹窗，强制拦截 `consoleErrors`、`pageErrors`、`docOverflow`、`cellOverflows`（固定行高表格纵向溢出）、`brokenImages` 与 `duplicateComponentStories`（同 `componentPath` 重复 Story）。
4. **并排标杆真图盲审**：独立盲审员对照标杆真图与新页 5 槽位真图核查视觉同源性、UX 层级与边界承压。
