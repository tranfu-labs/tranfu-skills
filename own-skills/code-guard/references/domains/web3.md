---
domain: web3
domain_aliases: [web3, web3-evm, evm, solana, defi, crypto, blockchain]
detect_deps: [ethers, viem, wagmi, "@solana/web3.js", "@solana/kit", "@solana/spl-token", "@solana/wallet-adapter-base", web3, "@web3modal/wagmi", "@rainbow-me/rainbowkit", "@pancakeswap/sdk", "@pancakeswap/universal-router-sdk"]
detect_keywords: [web3, evm, solana, ethers, viem, wagmi, permit2, erc20, erc-20, eip-1559, token-2022, transferhook, wsol, multisigauthority, loadedaccountsdatasizelimit, ata, pancakeswap, signtypeddata, sendtransaction, getfeedata, walletprovider, rpc-batch]
irreversible_calls: [ensurePermit2Approval, preparePermit2, buildPermit2Permits, approveERC20, approveToken, approveTokenIfNeeded, batchErc20Approve, signApproveToken, signTypedData, signMessage, sendTransaction]
---
# Domain Pack · Web3 / On-Chain Frontend

> 仅在 `detect_stack.py` 探测到仓库存在 Web3 依赖时按需加载；非 Web3 仓库永不注入本规则。

## 1. 不可逆链上操作前序边界
- **先确保异步协议 SDK 就绪，再触发任何授权或签名**：所有动态 `import()` 必须在 `approve` / `Permit2` / `signTypedData` / `sendTransaction` 之前完成。
- **上游页面预授权一并受控**：当业务页以 `approvalMode: 'skip'` 在调用 adapter 前自行执行 ERC-20 `approve()` 时，必须在每个页面入口前置幂等 SDK 预加载，不得依赖可选 `routeHint` 放行。

## 2. JSON-RPC 语义等价、零值与限流防放大
- **严格区分 `0n` 与 `null`/`undefined`**：手写 RPC 费用逻辑替代 `ethers.getFeeData()` 时用 `!= null` 而非真值判断，防止 `0n` priorityFee 被放大 50%。
- **批量 RPC 禁止静默降级为假零**：校验批量查询返回长度与请求长度一致；不得在 RPC 失败时将 Token-2022 静默回退到旧 Program 或吞错展示 0 余额。
- **防 429/503 1→N 请求放大**：JSON-RPC 批量回退单次仅限非数组响应或 HTTP `400/405/501`，对 `403/429/5xx` 立即透传并遵守 `Retry-After`；轮询锁用单次 `Symbol` 令牌替代共享布尔值。

## 3. 延迟挂载 WalletProvider 保活
- 首页懒加载钱包运行时前，保留匿名态功能入口（如清缓存）、跨标签页 `storage` 同步、慢网超时恢复面板与后台订阅到期定时器。

## 4. Solana 交易安全、Token-2022 与链上对账
- **可写 ATA 与多跳中间账户校验**：路由适配器须显式声明辅助 ATA，执行器按 `(wallet, mint, tokenProgram)` 推导核验归属且可卖额仅取目标币余额；多跳路由优先使用共享中间账户模式，调度层区分**账户校验失败**与**临时报价失败**防止死循环重试。
- **Token-2022 扩展按配置值而非仅按名称判断**：解码 `TransferHook` 扩展的 `programId`，仅在配置了非空执行程序时才拦截不支持的钩子，不误拒声明但未启用的 mint。
- **V1 版本化交易显式设置账户数据加载上限**：在公共 V1 构建入口显式配置 `loadedAccountsDataSizeLimit`，回归时通过节点模拟核对实际加载字节数（防默认 0 字节导致首条指令前失败）。
- **WSOL 内部划转与来源归因按角色核验**：沿同一 WSOL 账户核对持有人、`SyncNative` 与 `CloseAccount` 退款去向（第三方退款必须继续告警）；来源归因不得仅凭地址在只读账户列表出现就判定，须分别核验签名/代付费/授权（含已验证路由的 `multisigAuthority` + 唯一签名者）或用户自付费路径的 Memo 与收款方余额增量。
