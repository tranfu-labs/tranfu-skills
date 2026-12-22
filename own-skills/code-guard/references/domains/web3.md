---
domain: web3
domain_aliases: [web3, web3-evm, evm, solana, defi, crypto, blockchain]
detect_deps: [ethers, viem, wagmi, "@solana/web3.js", "@solana/wallet-adapter-base", web3, "@web3modal/wagmi", "@rainbow-me/rainbowkit", "@pancakeswap/sdk", "@pancakeswap/universal-router-sdk"]
detect_keywords: [web3, evm, solana, ethers, viem, wagmi, permit2, erc20, erc-20, eip-1559, token-2022, pancakeswap, signtypeddata, sendtransaction, getfeedata, walletprovider, rpc-batch]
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
