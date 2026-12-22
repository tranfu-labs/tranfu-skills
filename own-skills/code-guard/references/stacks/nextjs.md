# Stack Pack · Next.js

> 由 `detect_stack.py` 在检测到 Next.js 依赖时自动派发。

## 1. Server / Client 边界
- **最小化 `'use client'` 叶子边界**：仅在依赖浏览器 API、状态或事件交互的叶子组件标记 `'use client'`；不要跨 Server → Client props 传递不可序列化对象（函数、类实例、`Map`/`Set`）。
- **SSR 安全访问**：禁止在渲染顶层直接读取 `window`、`document` 或 `localStorage`，必须放入 `useEffect` 或客户端守卫中。

## 2. 动态加载与缓存边界
- **`next/dynamic` 配 `loading` 与错误边界**：动态组件提供轻量 `loading` 占位，关键交互外层配合 `error.tsx` 或局部 `ErrorBoundary`。
- **路由与静态资源缓存头**：在 `next.config.*` / CDN 规则中禁止对 `404`/`5xx` 响应写入 `immutable` 长缓存。
