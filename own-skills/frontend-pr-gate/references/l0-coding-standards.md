# L0 · 前置编码规范（写代码时就解耦、降嵌套、防连坐）

> 核心原则：**与其写完一坨深层嵌套代码再靠 Review 抓 Bug，不如落笔时就按高内聚、低耦合、浅嵌套写干净。**
> 以下规则仅约束**本次新增或重构的代码**，禁止为了修规范顺手大改无关存量文件。

---

## 1. 浅嵌套铁律（控制流嵌套 ≤ 3 层）

- **早返回（Guard Clauses）代替金字塔 `if/else`**：参数非法、空态、未就绪状态一律在函数顶部直接 `return` / `throw`。
- **禁止深层三元嵌套**：超过 1 层三元表达式（`a ? (b ? c : d) : e`）一律抽成具名纯函数或 `switch` / 映射表。
- **单个新增函数建议 ≤ 50 行**：超过 50 行或同时做“数据转换 + 副作用请求 + UI 渲染”时，拆为：
  1. 纯数据/格式化函数（零 React/DOM 依赖，可直接单测）；
  2. 异步/副作用 hook 或 loader（显式处理 loading / error / cleanup）；
  3. 轻量展示组件（只负责渲染与事件转发）。

```ts
// ❌ 反面：4 层嵌套 + 逻辑混写
function handleAction(user, item) {
  if (user) {
    if (item && item.enabled) {
      if (item.balance > 0) {
        return submit(item);
      }
    }
  }
}

// ✅ 正面：平铺早返回，最多 1 层嵌套
function handleAction(user, item) {
  if (!user || !item?.enabled) return null;
  if (item.balance <= 0) return null;
  return submit(item);
}
```

## 2. 模块解耦与副作用显式化

- **纯工具文件严禁顶层副作用**：纯 helper（如 `numberFormat.ts`、`base58.ts`、`hotChains.ts`）不得在模块顶层修改全局状态（`axios.defaults`、`moment.tz.setDefault`、`window.*`、`prototype`）。
- **全局初始化集中挂在应用入口**：凡是全站依赖的全局初始化（如 `import './request'` 设置超时/拦截器、polyfill、i18n 初始化），必须显式集中在 `src/index.tsx` / `src/application.tsx`，绝不寄生在业务组件或 barrel 文件的间接引用上。
- **禁止新建“大杂烩 Barrel”**：不要把重型 SDK（如交易 SDK、图表库、moment-timezone、lodash）和轻量纯工具混在同一个 `utils/index.ts` 里；新增工具按领域独立建小文件。
- **单向依赖 + 内部相对路径优先**：新拆出的叶级纯模块在同仓引用时，若项目 Jest 未配置 `@/` `moduleNameMapper`，优先使用相对路径（如 `../utils/numberFormat`），防止测试环境路径解析失败。

## 3. 异步、资源与生命周期显式边界

- **每一个 `React.lazy` 必配 `ErrorBoundary` + 局部 `<Suspense>`**：不得裸包 `<Suspense>`；壳子内的 `<Outlet />` 必须有局部 `<Suspense>` 保护外层导航不卸载。
- **每一个动态 `import()` 必配 `.catch()`**：hover 预加载用 `.catch(() => {})`；UI 交互依赖的 `import()`（如动画库）在 `.catch()` 中提供原生样式/逻辑降级；启动入口的 `import()` 必须移除全屏 loading 遮罩并提供重试按钮。
- **每一个 `setTimeout` / `setInterval` / 订阅必配清理**：用 `useRef` 保存 timer 与 `mountedRef`，重复触发前先 `clearTimeout`，组件卸载时统一清理。
- **复制三方静态配置必配契约单测**：为了解耦首屏包而抽离三方库静态配置时，必须补充一条测试直接对比上游包导出，防止依赖升级后静默漂移。
- **替换底层核心库必做边界等价单测**：用轻量实现替代重型库（如 `ethers.getFeeData`、`moment-timezone`）时，必须逐项对照旧实现验证 `0` / `null` / `undefined` / 单接口失败 / 批量请求语义等价。
- **懒加载全局 Provider/弹窗前先盘点隐式副作用**：切为按需挂载前，核对原组件的匿名态功能入口（如清缓存）、挂载即弹 toast、跨标签页 `storage` 监听与后台到期定时器，防止静默丢失。

## 4. 原子化 PR 范围控制

- **1 个 PR = 1 个清晰目标**（推荐非测试代码文件变更 ≤ 15 个）：静态资源优化、单个组件懒加载、公共依赖拆包、构建配置调优尽量拆分提交，降低审查面与回滚风险。
- **改现有文件时严禁顺手改无关业务文案与样式**，保持 diff 最小且可归因。
