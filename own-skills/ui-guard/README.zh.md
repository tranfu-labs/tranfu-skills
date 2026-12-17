# ui-guard

面向**已有设计风格与 Storybook 的代码仓库**的长程 UI 一致性、UX 信息层级与防退化守护协议（不做 0→1 创意发散）。

## 核心闭环

1. **锁锚点与分级（L0 / L1 / L2）**：先锁定既有 `Primitives` 与唯一同类标杆 Story；10 行以内的微小文案/样式调整走 L0 快速通道，不繁重。
2. **受控实现与防乱 5 规矩**：纯视图隔离、共享原语非破坏显式 opt-in、单屏主色唯一焦点、多账户截断保留末尾账户号、唯一 ASCII 5 槽位 Story 与反恒真 `play` 断言。
3. **6 维 Chrome 真渲染机器硬检（`scripts/capture_stories.mjs`）**：兼容 Portal 弹窗，强制拦截 `consoleErrors`、`pageErrors`、`docOverflow`、`cellOverflows`（固定行高表格纵向溢出）、`brokenImages` 与 `duplicateComponentStories`（同 `componentPath` 重复 Story）。
4. **并排标杆真图盲审**：独立盲审员对照标杆真图与新页 5 槽位真图核查视觉同源性、UX 层级与边界承压。
