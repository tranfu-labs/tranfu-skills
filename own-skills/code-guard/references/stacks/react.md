# Stack Pack · React

> 由 `detect_stack.py` 在检测到 React 依赖时自动派发。

## 1. 懒加载与错误边界
- **每个 `React.lazy()` 必配 `ErrorBoundary` + 局部 `<Suspense>`**：外壳内的 `<Outlet />` 须有局部 `<Suspense>` 避免导航栏整体卸载。
- **区分真重试与假重试**：`React.lazy` 会永久缓存 rejected Promise，仅 `setState({ hasError: false })` 不会重新拉包；必须使用自定义重试包装模式（非 React 内置 API，如自封装 `lazyRetry` + `resetKey` / 重试 Context），且绝不在 `useMemo` 或组件体内新建 `lazy()`。
- **非核心组件静默隔离**：侧栏、广告、装饰图表等非核心 `lazy()` 组件必须包在独立 inline `ErrorBoundary` 内，防止单个分片 503 触发整页报错清空用户输入。

## 2. Effect 稳定性与清理
- **禁止不稳定内联引用直接进 `useEffect` 依赖**：内联数组/对象默认参数（如 `items = []`）须提取模块常量或稳定 key，防止死循环请求。
- **异步竞态与卸载清理**：`useEffect` 内的 `setTimeout`/请求须用 `AbortController` 或单调递增请求序号防旧响应覆盖，并在 cleanup 中 `clearTimeout` / `abort`。
- **加载态计数与陈旧写保护解耦**：并发查询的 loading 状态用独立活跃计数维护，不要复用易被外部递增打断的共享 `seqRef`。
