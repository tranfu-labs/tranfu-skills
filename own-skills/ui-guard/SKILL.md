---
name: ui-guard
display_name: UI Guard
display_name_zh: 长程 UI 与 UX 防崩守护
description: >-
  Auto-trigger when building new UI pages/components, refactoring existing views,
  writing Storybook stories, or reviewing visual/UX consistency in repositories
  that already have an established design style and Storybook. Anchors changes
  to existing Primitives and one Canonical Benchmark Story, enforces single
  canonical 5-slot pure-view stories with real play assertions, runs deterministic
  Chrome render/overflow/duplicate-story hard gates, and runs side-by-side
  visual & UX blind review against the benchmark screenshot. Do NOT trigger for
  backend/logic-only tasks, 0->1 creative visual exploration, or trivial <10-line
  copy/style tweaks (L0 fast-path).
version: 0.1.0
author: aquarius-wing
updated_at: 2026-12-17
origin: own
---

# UI Guard — 有既有设计风格下的长程 UI 与 UX 防崩协议

> **核心定位**：不做 0→1 创意发散；专为**已有设计语言的产品**服务，守住**视觉一致性、UX 信息层级克制、交互原语完整、不改 A 崩 B**四条底线。

---

## 一、Step 1 · 锁锚点与定档（Anchor First）

1. **Primitives 清单**：优先连本地 `@storybook/addon-mcp`（`http://localhost:6006/mcp`）查询现成组件与 `argTypes`；无 MCP 时扫描基础组件目录与 ESLint UI 规则（如禁原生 `<button>`/`<input>`）。
2. **唯一同类标杆 Story（Canonical Benchmark）**：锁定 1 个本仓完成度最高的同类页面 Story，提取容器宽度、字阶、间距、卡片与语义色 DNA，并截 1 张标杆真图作为并排对照基准。**只对齐视觉 DNA，严禁机械照搬不适合当前数据结构的图表或控件**（如串行等高数据不画无意义柱状图）。
3. **命中交互原语按需加载**：若本次涉及拖拽、弹窗/抽屉、手风琴、异步表单或 Web3 地址/金额展示，先读 `references/interaction-primitives.md` 对应章节。
4. **定档（防小改动变繁重）**：
   - **L0（直出）**：10 行以内局部文案/微调 → 跑 `lint` + `typecheck` 即可，跳过截图盲审。
   - **L1（标准，默认新页/改版）**：走完整 Step 2–4（确定性截图硬检 + 1 轮并排视觉/UX 盲审）。
   - **L2（改共享 `Primitives/` 或核心标杆）**：除 L1 外，**必跑视觉回归基线**（如 `pnpm test:visual`）防改 A 崩 B。

---

## 二、Step 2 · 受控实现（视觉克制 + UX 取舍 + Story 规范）

1. **纯视图隔离 & 共享原语非破坏演进**：展示组件只收 `props` 与回调，严禁引 `ipc/`/`stores/`/`hooks/`；只用语义 CSS Token 与现有 `Primitives`，禁裸 `#hex` 与原生控件。**修改共享 `Primitives` 视觉基线时，默认保留旧基线并通过可选属性（如 `tone?: 'accent' | 'neutral'`）显式 opt-in**，严禁在未核对兄弟页面截图的情况下静默改变兄弟页基线。
2. **UX 与信息层级硬规矩（防噪、防焦点打架）**：
   - **单屏主色唯一焦点**：高饱和品牌主色只留给全局唯一主 CTA 按钮；右侧摘要卡核心合计数字（紧邻主 CTA 上方）优先用中性深色粗体 + `tabular-nums`（如 `tone: 'neutral'`），不与主 CTA 抢焦点；表单内快捷比例/次数等次级选项一律降噪为浅底/描边选中态。
   - **信息去重、算术精确与跨区一致**：常开表单卡片右上角不贴重复完成胶囊；报错文案全屏不复读（左栏写具体错因、右栏写引导动作，按钮上方不再复读同一句）；**全页同一币种的余额、输入框、警告文案、时间线与右侧合计必须统一小数位数、千分位格式且复利/扣费算术精确可验**（多跳扣费必用脚本核算，严禁口算错阶）。
   - **排版、截断与省略语义**：数字/金额/费用统一 `tabular-nums` 且中英文/单位间留空格；路径/面包屑优先单行弹性截断防折行孤立箭头，省略文案须写明省略数（如 `… 省略 10 跳` 对齐右侧 `… 省略中间 10 段`），错误态节点用语义红底/图标而非在窄胶囊里拼 `（无效）` 致截断；折叠时间线跳过中间段时保留真实段号（`1、2、…、13`），且 `from → to` 独立截断 `from` 防止挤没 `to`；**多账户归属标签（`钱包名 · 账户 N`）只截断前面的钱包名、固定保留末尾 `· 账户 N`（`shrink-0`）**；**含多行/换行自定义单元格的表格严禁沿用刚性固定行高（`h-10` / `h-5`），须通过显式 opt-in `autoRowHeight`（`min-h-* py-*` + 列间距）防纵向穿行与遮挡分页器**。
3. **Story 唯一扶正 & 防乱 5 规矩**：
   - **1 纯视图 = 1 同名 `.stories.tsx`**，严禁同目录或 `mock/` 子目录残留被 `.storybook/main.ts` 递归扫到的旧重复 Story（直接删除旧假壳子 Story，用 `index.json` 验证同页只有唯一入口）；
   - `meta.title` 使用纯 ASCII（如 `Pages/TransitTransferPageView`、`Dialogs/ReceiveDialog`、`Tables/CoinbaseAddressTable`），防快照与截图文件名清洗失真；**Story 外层 `frame` 宽度必须锚定该组件在生产容器页中的真实宽度**（严禁拍脑袋估宽导致假阳性折行），弹窗类 Story 的遮罩背景容器用 `min-h-screen`；
   - 使用固定日期字符串或显式 UTC 时钟与真实线上分支 props，确保跨区 CI 零抖动；
   - **按组件真实状态机定 5 槽位**：异步数据页/表格用 `Default / Empty / Loading / Error / Edge`（区分「空数据 `emptyText`」与「搜索无匹配 `noMatchText`」）；同步多步弹窗/向导按真实步骤与边界定 5 槽位；所有槽位全页跨区数据自洽；
   - **至少 1 个 Story 带 `play` 函数与反恒真双向断言**：过滤/切换交互必须**同时断言匹配项可见且未匹配项消失（`queryByText(...) === null`）**，严禁写前后恒真的假阳性断言；截图前 `unhover`/`blur` 触发元素，消除残留悬停灰底或焦点环。

---

## 三、Step 3 · 确定性双硬检（先过机器，再进看图）

1. **静态门禁**：跑 `lint` + `typecheck` + 受影响单测。
2. **真渲染硬检（不可跳过）**：构建或连接 Storybook，用自带脚本对**标杆 Story + 本次目标 Story（5 槽位）**截真实 PNG 并校验 DOM：
   ```bash
   node ~/.agents/skills/ui-guard/scripts/capture_stories.mjs \
     --url http://127.0.0.1:6007 --repo <repo-root> \
     --stories <benchmark-id>,<target-ids> --out <out-dir>
   ```
   硬熔断：任一目标 Story 出现 `consoleErrors > 0`、`pageErrors > 0`、`docOverflow > 2`、`cellOverflows > 0`（固定行高表格纵向溢出）、`brokenImages > 0` 或 `duplicateComponentStories > 0`（`/index.json` 存在多个 `.stories.tsx` 指向同一 `componentPath`）直接 `exit 1`，先修再盲审。

---

## 四、Step 4 · 并排锚定视觉与 UX 盲审

派发独立无状态 `flash` 盲审 Subagent，**同时看「标杆页真图」与「新页 5 槽位真图」**，严禁评抽象主观审美，只核查 4 件事：
1. **视觉一致性**：像不像同一个产品/设计师做的（字阶、间距、圆角、单屏唯一主色焦点）。
2. **UX 与信息层级取舍**：核心数字/风险一眼可达、无等高假图表/重复胶囊/报错三连复读等噪音、Web3 地址有缩写与复制。
3. **交互原语与边界态**：`Empty / Loading / Error / Edge` 与 `play` 展开态无塌缩、无穿帮、无行尾孤立箭头。
4. **回归与纯净度**：唯一同名 `.stories.tsx`、无两份 Story 打架、固定时钟可锁视觉基线。

修完所有 P0/漂移并重截验证后，交付：**Storybook 直达链接 + 标杆/新页真图 + 3 行自证收据**。
