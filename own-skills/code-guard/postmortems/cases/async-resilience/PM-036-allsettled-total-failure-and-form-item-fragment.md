---
id: PM-036-allsettled-total-failure-and-form-item-fragment
domain: async-resilience
severity: P1
scope: stack
stack_tags:
  - react
status: active
cluster: async-init
one_liner: "启动预加载用 Promise.allSettled 未对全失败抛错会绕过崩溃恢复页；AntD Form.Item name 直接子元素用 Fragment 会触发 cloneElement 告警；并发与阻断单测必须测在途挂起 Promise 与点击提交入口。"
file_globs:
  - "src/i18n/index.*"
  - "src/components/*FormModal*"
diff_patterns:
  - "Promise\\.allSettled"
  - "Form\\.Item"
  - "createDeferred"
keywords:
  - "allSettled"
  - "Form.Item"
  - "React.Fragment"
  - "mutation test"
  - "cancelled"
l1_check: "unit test: all-rejected allSettled throws; real AntD Form zero Fragment warning; deferred in-flight race & submit button block"
created_at: "2026-12-22"
---

# PM-036 · `Promise.allSettled` 全失败静默吞错、AntD `Form.Item` Fragment 包装与在途异步变异盲区

## 事故 / 盲审触发场景
1. **冷启全失败静默吞错（A1）**：`preloadInitialLocale` 为支持部分 chunk 容错改用 `Promise.allSettled`，但未判断 `results.every(r => r.status === 'rejected')`，导致全量语言包 404/503 时正常 resolve，绕过入口 `handleBootstrapError` 单次重载与兜底恢复页，前端直接渲染满屏裸 i18n key。
2. **AntD `Form.Item` + `React.Fragment` 告警（A15）**：为在 `<Form.Item name={...}>` 内同时渲染选择器与网络报错 `<div role="alert">`，把直接子元素改成了 `<> <Control /> {alert} </>`，导致 AntD `Form.Item` 调用 `React.cloneElement(fragment, { id, value, onChange })` 触发 React 运行时告警并破坏表单控件受控注入。
3. **顺序等待假绿单测（A13/A17）**：单测在账号 A 请求已 settle 后才切账号 B、或仅对纯函数 `canExecuteBatchAction` 做枚举断言而未真实点击提交按钮，导致删掉异步 `if (cancelled) return;` 或提交前拦截守卫时测试照样全绿。

## 标准防线
1. 任何关键启动路径使用 `Promise.allSettled` 时，必须显式检查 `results.every(r => r.status === 'rejected')` 并抛出首个 `reason`，触发上层恢复兜底。
2. AntD `<Form.Item name={...}>` 的直接子元素必须保持单一合法组件节点；错误提示改走 `extra` 属性或置于 `<Form.Item>` 外侧同级，弹窗（`Modal`）置于 `<Form.Item>` 之外，并用真实 `<Form>` + `console.error` 断言锁死零告警。
3. 并发竞态单测必须使用 `createDeferred()` 卡住在途慢请求再切换/断连/卸载；关键资金门禁单测必须真实点击提交按钮验证端到端阻断。
