# Move text: short label on 总览, full sentences on the stock page — short design

Status: approved by the owner in conversation (2026-12-17). Follows `2026-12-17-moves-and-flip-design.md`.

**Why.** The 异动 column on 总览 is narrow: the full line is cut off. And the line itself was hard to read: the
owner did not understand "个股原因为主（个股部分约 −10.3%）", and "8-K：公开披露；其他事项" (item names) says
nothing about what the filing announced (RKLB 12-15: FCC approved the Iridium purchase).

**What changes (owner's decisions).**
1. 总览 and 每日复盘 show only a short label:
   - own move: `个股 −5.7% · 有公告` / `个股 +18.1% · 无公告`
   - market-led: `随大盘 −12.2%` (plus ` · 有公告` when there is a filing or earnings)
   - no market data: `−6.0% · 无大盘数据`
   - quiet day: `—`
2. The full text lives on the stock page, in plain sentences:
   - 概况: one line for the latest market day when it was sharp ("最近一个交易日：…"); nothing on a quiet day.
   - 消息与财报 › 最近的异动: a list (newest first), date in bold, then the full text.
   Example: "下跌 5.7%，同一天大盘上涨 2.0%。RKLB 平时涨跌约是大盘的 2.3 倍，照此本应上涨约 4.6%，实际比这低约
   10.3 个百分点，所以主要是公司自身的原因。当天公告：8-K（公开披露；其他事项）。"
   Market-led: "…照此本应下跌约 16.9%，实际走势与此相近，所以主要是跟随大盘。"
3. Each filing in the stock-page text is a link to the SEC document. The app does not summarise filings; the
   owner asks Claude when a move matters.

**Designer's calls.**
- When beta was not measured (under 60 days of history) the sentence says "上市时间较短，按与大盘同幅度估算"
  instead of a made-up "约 1.0 倍" (fixes a deferred minor).
- Percent signs drop the "+" in sentences (上涨/下跌 carry the direction); the short label keeps the sign.
- Text with links is Markdown; the page escapes `$` (none expected in this text).

**Approaches considered.** (a) Keep one line everywhere, only widen the column: Streamlit columns can't be
widened enough for a sentence, and the line stays cryptic. (b) Tooltip with full text on 总览: dataframe cells have
no per-cell tooltip. (c) Short label + full text on the stock page (chosen by the owner).

**Not changing.** The sharp/market-led rules, the cause window, the flip test.
