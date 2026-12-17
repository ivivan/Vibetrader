# Move attribution (异动归因) and flip test (翻转测试) — design

Status: draft for the owner's approval. Roadmap step 4 (`docs/roadmap.md`).

## Intent

When a stock moves sharply, the owner may sell it or trade options on it. Before acting they need one question
answered: did the whole market move it, or is something happening to this company, and if so, what? The app already
stores everything needed to answer from the record: daily prices for every stock and for SPY/QQQ, earnings dates with
time of day, SEC filings, and insider trades. Move attribution turns that into one plain line.

The flip test answers a related question for holding decisions: is the valuation's verdict (price below or above the
weighted value) robust, or does it flip when the key assumptions move a little?

The idea comes from ai-berkshire's `/news-pulse` and its sensitivity checks. Like steps 2 and 3, we compute from
our own stored data; nothing is fetched that isn't fetched today.

## Decisions already made (owner)

- Approach **B**: label plus the likely cause from the app's own records (not labels only; no intraday data).
- The r − g check from the roadmap is **dropped**. Only the cash-flow check has a long-run growth rate (3%), and its
  rate is 10-year Treasury + 7 points, so r − g ≥ 5 points unless the yield falls under 1%. The code already refuses
  r ≤ g. A check that always says 🟢 adds nothing.
- The flip test is changed from "does the band change when the discount rate moves" (bands are fixed prices in all
  13 files, and only 3 files have a discount rate, so the answer would always be "no") to "does the price switch
  sides of the weighted value".

## Goals

1. **Sharp move detection** for every stock with prices (held, valued, red-lined, watched), on each market day.
2. **Attribution label**: 主要跟随大盘 or 个股原因为主, with the numbers.
3. **Likely cause** for a stock-specific move: earnings, 8-K / 10-Q / 10-K, insider sales, found in the record for
   that day; otherwise say nothing was found.
4. **Where it shows:**
   - 总览: a new column **异动** after 今日 (held and watch tables). Empty "—" on a quiet day.
   - 每日复盘: the same text as a column in the holdings day table, for the picked day.
   - 个股 › 消息与财报: a short list **最近的异动** (sharp days in the last 30 market days, newest first).
5. **Flip test**: one line in 个股 › 检验, for every stock with a usable valuation.

## Non-goals

- No intraday or real-time prices; results appear after the close (free end-of-day data only).
- No news articles or sentiment: the app has no news source. "Not found" is said plainly.
- No options analysis or trade suggestions; no alerts or notifications.
- No new settings or inputs. Thresholds are fixed in code.
- Benchmarks and market series (SPY, QQQ, ^TNX, ^IRX, ^VIX) are not attributed.

## Anti-goals

- Calling a move "个股原因" for a high-volatility stock that just did what it always does when the market falls (QBTS
  falling 3× QQQ). The comparison must allow for how strongly each stock usually follows the market.
- Inventing a cause: a filing from a week ago is not today's cause. Only events in the move's window count.
- Noise: a 2% wiggle in a stock that moves 5% on a normal day is not "sharp".

## The rules (fixed in code; designer's calls)

**Day change** of a stock on market day D: close(D) ÷ close(previous stored day) − 1 (split-adjusted closes, as
today's 今日 column).

**Sharp:** |day change| ≥ max(3%, 1.5 × the stock's ATR% on the previous day). ATR% = 14-day ATR ÷ close, already
computed in `analysis/technicals.py`. When ATR% is not available yet, 3% alone.
After the final review (designer's call): a day is also sharp when the stock's **own part** (below) reaches the
same threshold, so a volatile stock falling 6% on a +2% market day (own part ≈ −10%) is flagged. Checked on real
data, the intraday-range yardstick was still too wide for that case (RKLB 12-16), so the own part is measured against
its own yardstick: sharp also when |own part| ≥ max(3%, 2 × the std of the stock's own part over the last 60 days).
个股原因为主 lines show the own part, e.g. `（个股部分约 −8.7%）`, so "up 5% on a +7% day" reads clearly.

**Market sensitivity (beta):** slope of the stock's daily returns on QQQ's daily returns over the last 250 market
days before D (at least 60 days; otherwise beta = 1). Plain words in the UI: "平时大约是大盘涨跌的 N 倍".

**Expected move** = beta × QQQ's day change. **Own part** = day change − expected move.

**Label:**
- 主要跟随大盘 when |own part| < half of |day change|.
- 个股原因为主 otherwise.

**Cause window** for a move on D: from the close of the previous market day to the close of D.
- Earnings: an earnings row with time after the previous close and before D's close (after-close on D−1, before-open
  or during D).
- Filings: 8-K, 10-Q, 10-K (and amendments) filed on D−1 or D (filing dates have no time).
- Insider: Form 4 open-market sales (the red-line insider data, not 10b5-1 plans) filed on D−1 or D.
- "D−1" always means the previous **market** day (stored price day), never the calendar day: a Friday-evening 8-K
  counts for a Monday move.
- Earnings with no announced time (Yahoo stores midnight; `events.earnings_timing` says "time not announced") dated
  D−1 or D count, worded with a hedge: `财报（时间未公布，可能相关）`. Dropping them would print "没有找到公司公告"
  on earnings days; the hedge keeps it honest. (Designer's call after the builder check.)
- Filing names are Chinese, built from the stored `items` column, not the English `description`: 10-Q → 季报,
  10-K → 年报, amendments add "（修订）", 8-K → `8-K：` plus the Chinese names of its items from a fixed map of the
  common ones (2.02 业绩公告, 1.01 重大合同, 2.01 收购或出售完成, 3.02 未登记股票发行, 5.02 董事或高管变动,
  7.01 公开披露, 8.01 其他事项, 1.05 网络安全事件, 2.05 重组或裁员, 2.06 资产减值, 3.01 退市或不符合上市标准,
  4.02 财报需要重述, 5.07 股东投票); an unknown item shows as `项目 x.xx`; item 9.01 (exhibits) is left out. Each
  cause is at most about 20 Chinese characters.
- Insider rows whose 10b5-1 flag is unknown count as unplanned, as the red-line `insider_selling` check does.
- Several causes are joined with "；". None found → "没有找到公司公告，可能是新闻或行业消息".
- Causes are listed for 主要跟随大盘 moves too, when present (an 8-K on a market-wide day still matters).

**Text** (examples; all Chinese):
- `−8.2%（大盘 −1.0%）：个股原因为主 — 盘后发布财报；8-K（12/16）`
- `−4.1%（大盘 −3.5%，平时约 1.2 倍）：主要跟随大盘`
- `+11.0%（大盘 +0.3%）：个股原因为主 — 没有找到公司公告，可能是新闻或行业消息`
- 8-K text includes the filing's description when stored (e.g. item names), shortened to about 30 characters.

## Flip test

For a valuation file with a usable result (as the 检验 tab shows today):
- Recompute every scenario with each **multiple** input (`ev_sales`, `ev_ebitda`, `segment_ev_sales`) × 0.8 and
  × 1.2, and each `discount_rate` + 2 points and − 2 points: the "pessimistic" set is multiples × 0.8 with rates +2;
  the "optimistic" set is multiples × 1.2 with rates −2. Other inputs unchanged.
- Weighted value (probability-weighted, as the report) under both sets → a range.
- One line in 检验:
  - price below the whole range → `倍数上下浮动 20%（折现率 ±2 个百分点）时，加权估值在 $a–$b，现价 $p 始终低于它：结论稳定（偏便宜）。`
  - above the whole range → `…现价始终高于它：结论稳定（偏贵）。`
  - inside → `…现价落在这个范围内：结论会翻转，估值对假设很敏感。`
- No weighted value (no probabilities) → use the base scenario's value and say so.
- Rates are shifted only where a file has `discount_rate`; when none is shifted the text leaves out
  "（折现率 ±2 个百分点）". The range is the min and max of the two sets.
- All arithmetic in Python through the engine (no new model code); the files are never changed.

## Code shape

- `vibetrader/analysis/moves.py` (pure): `day_moves(prices, ticker, day)` → move, sharp flag, beta, expected, own,
  label; `move_causes(earnings, filings, insider, day, prev_day)` → list of Chinese cause strings;
  `describe(...)` → the one line. No I/O.
- `vibetrader/valuation/flip.py` (pure): `flip_test(vf, price, today, ...) -> FlipResult` (low, high, verdict, text),
  reusing `engine.evaluate` on modified copies of the file's inputs.
- `Service`: `move_line(ticker, day)`, `recent_moves(ticker, days=30)`; overview and daily review gain a `move`
  column (English frame column names; Chinese labels in `ui/common.py`); `valuation()` result gains the flip line
  for the 检验 tab.
- UI: 总览 column 异动; 每日复盘 holdings table column 异动; 消息与财报 subheader 最近的异动; 检验 shows the flip line.
- Tests (no network): moves with hand-made price frames (sharp vs not, beta 1 vs high beta, missing benchmark,
  not enough history); cause windows (after-close earnings the day before, before-open the same day, a filing two
  days earlier excluded, insider sale counted, 10b5-1 excluded); flip test on the fixture valuation for each model
  type including a file without probabilities; AppTest for each page.

## Data

- Prices, earnings (with time), filings and insider trades are already stored. Insider trades are fetched for
  red-line tickers only today; other stocks simply have no insider cause (stated in code, not shown as an error).
- Missing data: no price on D or the previous day → no line ("—"); QQQ missing → label omitted, move and causes
  still shown, e.g. `−6.0%：大盘数据缺失 — 8-K（12/16）`.

## Left to the builder

- Exact column position on 每日复盘.
- Whether `recent_moves` caches per day (pages are small; a plain loop is fine).
- How the flip test handles models without any multiple or rate (none today): skip the line with a note.
