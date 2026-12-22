# Stack Pack · Vue 3

> 由 `detect_stack.py` 在检测到 Vue / Nuxt 依赖时自动派发。

## 1. 异步组件与路由分片容错
- **`defineAsyncComponent` 必配 `errorComponent` 与 `timeout`**：禁止裸写 `defineAsyncComponent(() => import('./Heavy.vue'))`；须显式配置 `errorComponent`、`timeout` 与有上限的 `onError` 重试回调。
- **路由切包与局部错误隔离**：在 `vue-router` 中注册 `router.onError()` 处理 chunk 加载失败（配单次防循环刷新保护）；非核心异步子树使用 `onErrorCaptured` 拦截并降级渲染。

## 2. `<script setup>` 生命周期与响应式边界
- **副作用必须注册 `onUnmounted` / `onScopeDispose` 清理**：组件内新增的 `setTimeout`、`setInterval`、`addEventListener` 必须在卸载钩子中释放句柄。
- **异步 `watch` / `watchEffect` 防竞态覆盖**：利用 `onCleanup` 参数取消前一次请求或标记 `cancelled = true`，避免慢请求回写覆盖新输入。
- **保持响应式连接**：不要直接解构 `reactive()` 对象或 `props`（需响应式时使用 `toRefs()` / `storeToRefs()`）；严禁直接原地修改传入的 `props`。
