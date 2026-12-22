# Stack Pack · Svelte / SvelteKit

> 由 `detect_stack.py` 在检测到 Svelte / SvelteKit 依赖时自动派发。

## 1. 生命周期清理与异步边界
- **定时器与订阅必配卸载清理**：组件内新建的 `setTimeout`、`setInterval`、`addEventListener` 或手动 `subscribe()` 必须在 `onDestroy` 或 Svelte 5 `$effect` 返回清理函数中释放。
- **异步分片与错误回退**：动态 `import()` 须配 `.catch()` 或 `try/catch` 回退态；SvelteKit 路由级异步加载异常须提供 `+error.svelte` 兜底，避免白屏或表单状态丢失。

## 2. 响应式与 SSR 边界
- **避免循环依赖与无效重算**：Svelte 4 `$:` 与 Svelte 5 `$derived` 保持纯计算，不在派生表达式中直接改写上游状态；副作用统一收敛至 `$effect` 并防异步竞态覆盖。
- **SSR 安全访问**：禁止在模块顶层或服务端渲染路径直接访问 `window`/`document`/`localStorage`，须放入 `onMount` 或 `browser` 守卫内。
