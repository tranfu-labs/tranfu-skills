# Stack Pack · Bundler & Cache (Vite / Webpack / CDN)

> 由 `detect_stack.py` 在涉及构建配置、分包或静态资产改动时派发。

## 1. 拆包与长缓存隔离
- **Vite / Rollup `manualChunks`**：严禁把 `commonjsHelpers` 与框架运行时强制绑死导致循环依赖崩溃；用 `getModuleInfo` 确认不会把懒加载重型 SDK 吸进首屏 chunk。
- **Webpack `splitChunks`**：避免过小 `maxSize` 碎成几十个小包；避免低 `minChunks` 把稳定 `node_modules` 与高频 `src/` 业务代码焊死；禁止在薄入口文件提前 prefetch 重页面导致 vendor 重复打包。

## 2. 静态资产替换与回退
- **清理旧格式残留**：将 `.png`/`.gif` 替换为 `.webp`/`.avif` 时，全仓扫描业务源码、CSS 及入口 `index.html`（Vite 在仓库/子包根目录，Webpack 多在 `public/index.html`），杜绝新旧双下载。
- **有意识回退用 `<picture>`**：需兼容旧端动画或格式时使用 `<picture><source type="image/webp" /><img /></picture>`；字体替换为 `local()` 时须覆盖原有 `font-family` 别名与 `font-weight: 100 900` 区间。

## 3. CDN 404 防缓存投毒
- **严禁缓存非 200 响应**：CDN Cache Rules / `_headers` 配置 `immutable` 或 `edge_ttl` 时必须限定 `200` 状态码，确保发版瞬间 `404`/`5xx` 返回 `no-store`。
