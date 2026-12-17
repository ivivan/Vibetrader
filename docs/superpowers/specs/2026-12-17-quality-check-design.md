# Quality check (质量体检) — design

Status: draft for the owner's approval. Roadmap step 3 (`docs/roadmap.md`).

## Intent

Borrowed as an idea from ai-berkshire's `/quality-screen`: a few plain measures that say whether a company is
fundamentally sound (does it make money, does profit turn into cash, is it heavily indebted, does it keep issuing
shares). They search for the numbers; we compute them from SEC XBRL data we already download, which is more exact,
free and repeatable.

The owner wants it as a reference: for every held stock, shown beside the valuation, and on 总览 as one column. It
is also usable before buying: a candidate added to `watchlist.csv` gets the same check without a valuation file.
It never vetoes anything and never changes a valuation or a red line.

## Goals

- Six measures per US company, each green / yellow / red with the number, the standard and one plain sentence.
- 个股 page: a new tab **质量体检**.
- 总览: a new column **质量**, e.g. `🟡 3/5`.
- Works for any US filer the app knows: held, valued or watched.

## Non-goals

- Foreign companies (NOK, CCJ, NTDOY): no work. They show `没有 SEC 财报数据` (owner's decision: no unnecessary
  work; same as red lines).
- No total score with weights, no letter grades, no ranking of stocks.
- No new settings or inputs for the owner; standards are fixed in code.
- No change to valuations, red lines, reports or the briefing.

## Anti-goals

- A wall of red for growth stocks that says nothing. Measures that make no sense for a loss-making company show
  ⚪ 不适用 with the reason, not red.
- Numbers that look precise but come from a wrong tag. Every value shows its period and source like the facts table;
  missing data is ⚪ 没有数据, never a guess and never 0.

## Approaches (chosen by the owner: A)

- **A. Each measure checked on its own; 总览 shows how many pass** (chosen). Every colour is explainable, and it reads
  like the red lines the owner already uses. Trade-off: all measures weigh the same.
- B. A weighted letter grade A–D. Simplest column, but opaque, and the weights would be Claude's call.
- C. Two rule sets by company stage (profitable vs growth). More differentiated, but scores stop being comparable.
  One idea is kept inside A: measures that need a profit are ⚪ 不适用 for loss-making companies, and revenue growth
  is one of the six so growth companies get credit for growing.

## The six measures

All amounts are the last 12 months (TTM) unless stated, from 10-Q/10-K XBRL (`us-gaap`). Standards are fixed:

| # | 指标 | Formula | 🟢 | 🟡 | 🔴 | ⚪ 不适用 |
|---|---|---|---|---|---|---|
| 1 | 毛利率 | gross profit ÷ revenue | ≥ 40% | 20–40% | < 20% | — |
| 2 | 自由现金流率 | (operating cash flow − capex − stock-based pay) ÷ revenue | ≥ 5% | 0–5% | < 0 | — |
| 3 | 利润含金量 | operating cash flow ÷ net income | ≥ 1.0 | 0.7–1.0 | < 0.7 | net income ≤ 0 |
| 4 | 利息覆盖 | operating income ÷ interest expense | ≥ 5× | 2–5× | < 2× | operating income ≤ 0 |
| 5 | 5 年股本变化 | cover-page shares now ÷ about 5 years earlier − 1 | ≤ +10% | +10–50% | > +50% | — |
| 6 | 收入增长 | last 4 quarters ÷ the 4 before − 1 | ≥ 20% | 0–20% | < 0 | — |

Plain sentences (one per measure, shown in the tab), e.g.:
1. 每卖 100 元留下多少毛利；高毛利说明产品有定价能力。
2. 扣掉设备投入和股票报酬后，收入里真正剩下的现金。
3. 利润有多少是真金白银；低于 1 说明利润里有很多还没收到的钱。
4. 经营利润能付几次利息；越低越怕加息和经济下行。
5. 老股东被稀释了多少；新上市不满 5 年的公司用最早能找到的数据，并注明年数。
6. 最近一年的收入比前一年增长多少。

Edge cases:
- Interest expense missing and no debt reported → 🟢 "没有借款或利息支出"; interest missing but debt reported → ⚪ 没有数据.
- Gross profit missing: use revenue − cost of revenue when those tags exist; otherwise ⚪ 没有数据 (banks, brokers and
  some platforms report no gross profit, e.g. HOOD may).
- Fewer than 8 quarters of revenue → measure 6 ⚪ 没有数据.
- Share history shorter than 5 years: use the oldest cover-page count at least 2 years old and say "（N 年）"; under 2
  years → ⚪ 没有数据.
- Sudden jumps in the cover-page count (designer's call, after the builder check): cover-page counts are not
  split-adjusted (AMZN and GOOGL split 20:1 in 2022), and SPAC listings (RKLB, QBTS, OKLO) carry the shell's much
  smaller pre-merger count under the same CIK. Both would show a huge false dilution. Rule: if two consecutive cover
  counts differ by ×1.8 or more (or ÷1.8 or more, reverse splits) the history restarts after the jump. Measure 5 then
  compares against the earliest count after the last jump, says "（N 年，之前有拆股或合并上市）", and follows the
  2-year minimum above. Cost: dilution from one huge all-stock deal inside a single quarter would be hidden. That is
  rare, and the 论文 red line `share_growth` still covers the last year. No new data source is needed: Yahoo's stored
  splits only reach back about 400 days.

## Overview column 质量

`<icon> <green>/<applicable>`, where applicable excludes ⚪. Icon: 🟢 when at least 80% of applicable measures are green
and none is red; 🔴 when half or more are red; otherwise 🟡. Foreign → `—（无 SEC 数据）`; no facts yet → `—`.
(Rule for the icon is the designer's call; the counts are what matter.)

## 个股 tab 质量体检

A table like the red-line tables: 状态 / 指标 / 数值 / 标准 / 说明, plus a caption with the data date and the
sentence "只作参考，不改变估值和红线。" Foreign or not fetched yet → one info line saying why.

```
质量体检 · ORCL（截至 2026-11-30 的 10-Q）           只作参考，不改变估值和红线。
状态  指标          数值      标准      说明
🟢   毛利率        70%       ≥ 40%     每卖 100 元留下多少毛利……
🔴   自由现金流率   −62%      ≥ 5%      扣掉设备投入和股票报酬后……
🟢   利润含金量     1.4       ≥ 1.0     ……
🟡   利息覆盖       4.1×      ≥ 5×      ……
🟢   5 年股本变化   +4%       ≤ +10%    ……
🟢   收入增长       +34%      ≥ 20%     ……
```
(Numbers in the sketch are made up.)

## Data

- Extend `market/facts.py`: new TTM items `gross_profit_ttm` (fallback revenue − `CostOfRevenue` /
  `CostOfGoodsAndServicesSold`), `operating_income_ttm` (`OperatingIncomeLoss`), `net_income_ttm` (`NetIncomeLoss`),
  `interest_expense_ttm` (`InterestExpense`, fallbacks e.g. `InterestExpenseNonoperating`, `InterestExpenseDebt`),
  and `shares_outstanding_5y` (cover-page count about 5 years before the latest, using the existing
  `_prior_shares` approach with a wider window). Same "newest period wins, preferred tag on a tie" rule.
- Facts are fetched for valuation, red-line, **held and watchlist** tickers (today: valuation and red-line only), in
  both `update.main()` and `Service.run_update()`. A newly bought stock gets the check without any file. Foreign
  filers and funds stay `NotAFiler` / "no US-GAAP facts", as now.
- Facts stored before these items existed must be refetched once (the step-2 refetch rule for quarterly history is
  the model).
- One SEC request per ticker as today; no new data source.

## Code shape

- `vibetrader/analysis/quality.py`: pure functions, facts dict → list of results (state, label, value text, standard
  text, sentence, period). No I/O.
- `Service.quality(ticker)` → results or a reason string; overview gains a `quality` column (service frames keep
  English column names; UI labels in Chinese).
- `ui/views/stock.py`: sixth tab 质量体检; `ui/views/overview.py` + `ui.common` column config: 质量.
- Tests: each measure's thresholds and ⚪ cases with hand-made facts; facts parsing for the new tags with a small
  companyfacts fixture; overview column; AppTest for the tab (foreign and not-fetched cases included). No network.

## Left to the builder

- Exact fallback tag lists (check against the 10 US tickers' real companyfacts before finalising).
- The window for "about 5 years earlier" (suggest 4.5–5.5 years) and the 2-year minimum for young companies.
- Column position on 总览 (suggest after 论文).
