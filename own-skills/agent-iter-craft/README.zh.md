---
description: 领域无关的 AI Agent 自主迭代与防退化协议：以独立无状态 SSR 盲审、分领域反 AI Slop 清单、机器学习回滚与早停、实时交互 HTML 看板和 SHA-256 防篡改硬锁，把「人肉改稿循环」升级为可控的 Agent 自主进化闭环。
prompt_examples:
  - scene: 迭代优化网页或产品体验
    prompt: 使用 $agent-iter-craft 对我们的官网落地页跑 5 轮自主迭代，每轮截真图做独立盲审并更新实时 HTML 看板，方便我随时抽检。
  - scene: 打磨视频脚本或内容稿件
    prompt: 使用 $agent-iter-craft 帮我把这份讲解脚本迭代到高水准，清掉 AI slop、退步自动回滚，最后过 SHA-256 盲审硬锁。
  - scene: 优化工程提示词或研究流程
    prompt: 使用 $agent-iter-craft 按 Dev/Val/Holdout 划分历史样本迭代我们的代码审查提示词，诚实记账并在收敛时早停。
---

# Agent 自主迭代协议（Agent Iter Craft）

将传统「人改方案 → 人看结果 → 人再改」的人肉循环，升级为「人定意图与协议 → Agent 产真成品 → 独立无状态 Agent 盲审诊断 → Agent 修改产品进入下一轮」的自主进化闭环；人退到环外做高杠杆的方向拍板与尺子校准。

## 四层正交设计

1. **测试材料层（防过拟合）**：借鉴机器学习 `Dev / Val / Holdout` 三分法（附单作品模式映射），收敛后将冗长补丁蒸馏为极简底座。
2. **审查机制层（先硬后软 + 反 AI Slop）**：硬红线脚本前置拦截；体验维度必看最终真成品；全新无状态独立盲审（SSR 先大白话自由反馈再映射 5 级锚点）；内置 7 个分领域反 AI Slop 清单（`references/anti-slop/*.md`）+ 平台期自动联网扩充；视情况注入可控随机性与外部标杆 1v1 校准。
3. **涌现探索与 ML 止损层**：严禁提前写死后续轮次路线图；V0 先过顶层立意闸门；卡壳主动调研外部论文与真实案例；每轮单变量改动，退步立刻回滚 `best_ckpt`，支持消融拆解与 `patience` 早停；每轮自动刷新可点击的实时 HTML 看板（含 10 秒自动刷新、角色×版本总表、演进曲线与逐轮吐槽）。
4. **全量压测与防篡改硬锁**：拒绝玩具 Demo 验收，上线前用 `scripts/check_blind_gate.py` 将独立盲审收据与成品 `SHA-256` 哈希强绑定，改一字节即作废拦截。

## 包含资产

- `SKILL.md`：完整 4 层执行协议
- `references/program-template.md`：开箱即用的涌现式探索宪法模板
- `references/ssr-blind-review.md`：独立零上下文 SSR 盲审与随机 A/B 对比模板
- `references/ledger-schema.json`：诚实实验账本 JSON 规范
- `references/anti-slop/`：7 个按需加载的分领域反 AI Slop 清单（网页 UI / UX 交互 / 文案长文 / 视频口播 / 代码工作流 / PPT 汇报 / 实证研究）
- `scripts/check_blind_gate.py`：零依赖通用 `SHA-256` 盲审硬锁校验脚本
- `scripts/render_dashboard.py`：零依赖实时交互 HTML 看板渲染脚本
