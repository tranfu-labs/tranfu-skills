---
domain: web3
domain_aliases: [web3, web3-evm, evm, solana, defi, crypto, blockchain]
detect_deps: [ethers, viem, wagmi, "@solana/web3.js", "@solana/kit", "@solana/spl-token", "@solana/wallet-adapter-base", web3, "@web3modal/wagmi", "@rainbow-me/rainbowkit", "@pancakeswap/sdk", "@pancakeswap/universal-router-sdk"]
detect_keywords: [web3, evm, solana, ethers, viem, wagmi, permit2, erc20, erc-20, eip-1559, token-2022, transferhook, wsol, multisigauthority, loadedaccountsdatasizelimit, ata, pancakeswap, signtypeddata, signTransaction, sendTransaction, getAssociatedTokenAddress, parseUnits, formatUnits, parseEther, eth_call, eth_chainId, getfeedata, walletprovider, walletruntimegate, rpc-batch, PublicKey, simulateTransaction, getAccountInfo, getLatestBlockhash]
detect_strong_keywords: [solana, getTokenAccountsByOwner, getParsedTokenAccountsByOwner, getGenesisHash, token-2022, transferhook, wsol, lamports, VersionedTransaction, eip-1559, permit2, erc20, erc-20, signtypeddata, eth_sendRawTransaction, eth_sendTransaction, eth_getBalance, eth_call, eth_chainId, gwei]
irreversible_calls: [ensurePermit2Approval, preparePermit2, buildPermit2Permits, approveERC20, approveToken, approveTokenIfNeeded, batchErc20Approve, signApproveToken, signTypedData, signMessage, sendTransaction]
forbidden_wire_methods:
  - {"method": "getParsedTokenAccountsByOwner", "replacement": "getTokenAccountsByOwner + { encoding: \"jsonParsed\" }", "protocol": "solana-json-rpc"}
probe_allow_methods: [getGenesisHash, getVersion, getTokenAccountsByOwner, getAccountInfo, getMultipleAccounts, getBalance, simulateTransaction, eth_chainId, eth_call, eth_getCode, eth_feeHistory, eth_getBalance]
allow_http_modes: [head, get]
probe_param_guards:
  - {"method": "simulateTransaction", "require": {"path": "params.1.sigVerify", "equals": false}}
canonical_probe_urls: {"solana-json-rpc": "https://api.devnet.solana.com"}
---
# Domain Pack · Web3 / On-Chain Frontend & Protocol Core

> 仅在 `PRE`/`T2` 或 diff 实际命中 `web3` 特征时按需加载；非 Web3 仓库及 Web3 仓纯 UI 小改零注入。

## 1. 不可逆签名、授权与交易前序边界（资金铁律）
- **SDK 异步预加载先于授权/签名**：所有动态 `import()` 必须在 `approve` / `Permit2` / `signTypedData` / `sendTransaction` 前幂等完成；上游页面以 `approvalMode: 'skip'` 自行预授权时亦须前置预加载，禁靠可选 `routeHint` 放行。
- **签名域、授权对象与滑点截止校验**：核验 `spender` / 收款方 / 链 ID / EIP-712 `domain`，禁默认无限授权或跨链重放；交易前显式校验滑点上限、`amountOutMin`、`deadline` 及发起账户归属权。
- **防双击重发与未知广播态**：交易提交互斥锁用单次 `Symbol` 令牌（禁共享布尔值）；广播超时或回执未知时绝不记失败或自动重发，防止双扣资金。

## 2. 链标识实网核验、线缆协议等价与限流防放大
- **严禁靠域名猜链与共用 `'custom'` 缓存**：绝不凭代理 URL 含 `-dev`/`test` 判定测试网；须经 `getGenesisHash` / `eth_chainId` 实网核验，并以 `custom:<hash>` 分桶缓存防主网/测试网串账。
- **线缆协议真值与请求体断言**：手写 JSON-RPC 须严格对齐真实节点 wire 方法（如 Solana 禁发 `getParsedTokenAccountsByOwner`，须用 `getTokenAccountsByOwner` + `{ encoding: "jsonParsed" }`），单测必须断言 `JSON.parse(init.body)`。
- **批量回退与 429/5xx 防放大**：批量 RPC 回退单次仅限非数组响应或 HTTP `400/405/501`，对 `403/429/5xx` 立即透传并遵守 `Retry-After`；校验批量返回长度与请求长度一致。

## 3. 金额大数精度、零值语义与主 ATA 推导
- **全程 BigInt / 最小单位计算**：金额换算统一用 `BigInt` 与链上真实 `decimals`，严禁浮点 `Number`/`parseFloat`/`10 ** decimals` 舍入，严禁缺精度时猜 `?? 9` / `?? 18`。
- **严格区分 `0n` 与 `null`/`undefined`**：费率与余额用 `!= null` 判断，防止 `0n` priorityFee 被误判缺失或放大 50%。
- **默认按 PDA 推导主 ATA（禁猜 `accounts[0]`）**：未传自定义 `resolvePrimaryAta` 时必须按标准 PDA `(wallet, mint, tokenProgram)` 推导主账户，严禁盲取 `accounts[0]`。

## 4. Solana Token-2022、V1 上限、多跳与 WSOL 角色归因
- **可写 ATA 与多跳归属**：路由显式声明辅助 ATA，执行器按 `(wallet, mint, tokenProgram)` 校验归属且可卖额仅取目标币余额；多跳优先共享中间账户，区分账户校验失败与临时报价失败防死循环。
- **Token-2022 扩展按配置值判定**：解码 `TransferHook` 的 `programId`，仅配置非空执行程序时拦截；RPC 失败禁将 Token-2022 静默回退旧 Program。
- **V1 交易显式加载上限**：公共 V1 构建入口显式设 `loadedAccountsDataSizeLimit`，回归经 `simulateTransaction`（`sigVerify: false`）核对加载字节（防默认 0 字节前置失败）。
- **WSOL 划转与来源按角色归因**：沿同一 WSOL 账户核对持有人、`SyncNative` 与 `CloseAccount` 退款去向（第三方退款必告警）；来源归因须核验签名/代付费/授权（含 `multisigAuthority`）或自付费 Memo + 收款增量，禁凭只读账户列表误判。

## 5. 未知态诚实传播、链下隔离与延迟挂载钱包保活
- **未知/残缺态禁伪装确认 0**：RPC 失败、畸形账户、错网、中途取消（`aborted`）或 `includeSol: false` 须保留 `unknown`/`partial`/`stale`/`wrong_cluster`，严禁向下游或旧版视图投影成确认 `0` 余额。
- **链下资源禁覆盖链上真值**：链下元数据/Logo/价格外链须设 `redirect: 'manual'`、`credentials: 'omit'` 并防 SSRF，且永不覆盖链上真实 `decimals`/余额/合约归属。
- **延迟挂载 `WalletProvider` 保活**：首页懒加载钱包运行时前，保留匿名功能入口（清缓存）、跨标签 `storage` 同步、慢网超时恢复面板与后台订阅清理定时器。
