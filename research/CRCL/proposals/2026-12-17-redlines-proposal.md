---
ticker: CRCL
date: 2026-12-17
status: approved
---

# CRCL 文字红线核查提案（2026-12-17）

只为每条文字红线写入第一次核查结果（status）；阈值、自动检验和观察清单都不改。
拟议文件：`research/CRCL/proposals/2026-12-17-redlines.yaml`。审批后复制为 `research/CRCL/redlines.yaml`，并在 `changelog.md` 追加一行。

## 6. 红线文件的修改

| 文字红线 | 状态 | 说明 | 来源 |
|---|---|---|---|
| USDC 流通量跌破 $600 亿并持续一个季度 | 🟢 ok | 12 月 10 日当周 USDC 流通量约 683 亿美元，当周净增 12 亿美元，高于 600 亿美元（但低于概率树里 700 亿美元的事件线） | Crypto Briefing（https://cryptobriefing.com/circle-usdc-net-issuance-1-2-billion），二手来源，应以 Circle 透明度页面为准 |
| 监管允许交易平台向稳定币持有人支付收益，导致渠道分成大幅上升 | 🟢 ok | CLARITY 法案仍卡在收益条款上，5 月的妥协文本是限制而不是允许平台支付被动收益；没有放开的立法 | CoinMarketCap Academy、Consumer Federation（2026-05-08）等报道；未找到 12 月的新进展 |
| Coinbase 合作协议重谈，Circle 保留的比例明显下降 | 🟢 ok | 协议已于 2026 年 8 月按原条款自动续约至 2029 年，经济条款不变，只新增了 Coinbase 未达标时的补救条款 | KuCoin、CryptoSlate 对 Coinbase 2026 年第二季度电话会的报道（二手来源） |

## 备注

USDC 约 683 亿美元，已低于概率树「2027 年平均流通量保持在 700 亿美元以上」的事件线。这一点属于估值更新的范围，不在本提案里改。

## 拟写入 changelog 的一行

| 日期 | 新信息 | 影响路径 | 调整参数 | 对估值影响 | 置信度 |
|---|---|---|---|---|---|
| 2026-12-17 | 首次核查 3 条文字红线：越过 0 条，接近 0 条 | 论文与红线 | 红线文件写入 status，阈值不变 | 无 | 中 |
