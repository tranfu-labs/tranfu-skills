# Stack Pack · Testing & Typecheck

> 由 `detect_stack.py` 在 T1/T2 或测试/类型配置改动时派发。

## 1. 全量用例级差集原则
- **严禁只跑自选测试子集**：重构工具/barrel 或改路径别名时，自选单测极易漏掉 AST 源码单测与上游 mock 回归；必须运行 `diff_full_tests.py --generate-base` 验证 `new_failures == []` 且 `new_assertion_failures == []`。
- **先查 Barrel 调用方与 Mock 绑定**：修改 `index.ts` barrel 导出或绕过 barrel 导入前，先核对全仓 `vi.mock` / `jest.mock` 与 `tsconfig` / 测试器路径别名（`@/`）配置。

## 2. TypeScript 工程引用盲区与时间确定性
- **警惕 Project References 空转**：根 `tsconfig.json` 若含 `"references"` 与 `"files": []`，裸跑 `tsc --noEmit` 会直接退出 0 而不检查应用源码；必须解析 `references[].path` 并逐项执行 `tsc --noEmit -p <ref_tsconfig>`（如 `tsc --noEmit -p tsconfig.app.json`，注意 `-b` 不可与 `--noEmit` 共用）。
- **禁止静默无操作时间测试**：涉及超时、缓存过期或倒计时的测试严禁写 `if (!expired) return;` 静默跳过，必须使用 `useFakeTimers` + `setSystemTime` 做确定性断言。
