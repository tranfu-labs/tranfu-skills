# Stack Pack · Testing & Typecheck

> 由 `detect_stack.py` 在 T1/T2 或测试/类型配置改动时派发。

## 1. 全量用例级差集原则
- **严禁只跑自选测试子集**：重构工具/barrel 或改路径别名时，自选单测极易漏掉 AST 源码单测与上游 mock 回归；必须运行 `diff_full_tests.py --generate-base` 验证 `new_failures == []` 且 `new_assertion_failures == []`。
- **先查 Barrel 调用方与 Mock 绑定**：修改 `index.ts` barrel 导出或绕过 barrel 导入前，先核对全仓 `vi.mock` / `jest.mock` 与 `tsconfig` / 测试器路径别名（`@/`）配置。

## 2. TypeScript 工程引用盲区与时间确定性
- **警惕 Project References 空转**：根 `tsconfig.json` 若含 `"references"` 与 `"files": []`，裸跑 `tsc --noEmit` 会直接退出 0 而不检查应用源码；必须解析 `references[].path` 并逐项执行 `tsc --noEmit -p <ref_tsconfig>`（如 `tsc --noEmit -p tsconfig.app.json`，注意 `-b` 不可与 `--noEmit` 共用）。
- **禁止静默无操作时间测试**：涉及超时、缓存过期或倒计时的测试严禁写 `if (!expired) return;` 静默跳过，必须使用 `useFakeTimers` + `setSystemTime` 做确定性断言。

## 3. 请求体真实性、反伪断言与多入口覆盖
- **断言真实序列化请求体（防 Mock 自嗨）**：封装 `fetch`/HTTP/RPC 请求的模块，单测必须解析并断言真实发出的序列化请求体（如 `JSON.parse(String(init?.body))` 中的方法名、参数、`headers`、`redirect` 与 `credentials`），禁止 Mock 无条件返回成功而忽略请求入参。
- **严禁早退空跑、恒真伪断言、`catch` 吞错与空循环断言**：禁止未前置有效断言即 `if (...) return;`、禁止 `expect(true).toBe(true)` / `expect('a').toBe('a')` 等恒真字面量断言、禁止 `try { ... } catch {}` 吞异常或仅在可能为空的循环体内写断言；合法 TS 收窄必须先 `expect(x).toBeDefined()` 再判断。
- **测试标题与断言语义一致**：核对 `it`/`test` 标题宣称的失败退避、降级或边界行为是否在断言中实际验证，防“标题写满边界、断言仅测成功路径”。
- **多入口一致性矩阵**：同一核心底座暴露全量/定点/批量或单条/并发多入口时，单测矩阵必须对齐覆盖全部入口的校验规则、取消信号与部分失败降级语义。
