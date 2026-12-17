# Risk board (风险) — design

Status: draft for the owner's approval.

## Intent

The owner wants a single board to keep open and monitor. Its main use is deciding **single-stock option hedges**
(for example RKLB puts before earnings). The second use is seeing hidden concentration, meaning holdings that rise and
fall together. The worst case matters least.

The owner deliberately runs a concentrated account and may concentrate further. So the board does not push toward
diversifying. It shows what each position's risk means in dollars, so that concentration and hedges are chosen
knowingly.

The owner usually hedges stock by stock, not with index options. A QQQ put does not cover a stock's own moves: on
2026-12-16 RKLB fell 5.7% while QQQ rose 2%. The per-stock table therefore comes first, and the account-level figures
are a short summary.

## Goals

- A new page **风险**, in the sidebar after 总览 (`ui/views/risk.py`, `st.Page(..., title="风险", url_path="risk")`).
- **Per-stock table** (held stocks only, largest position first), one row per stock:

| Column (Chinese label) | Meaning | How |
|---|---|---|
| 代码 | ticker | — |
| 仓位 | position value today, $ | from holdings |
| 平时一天 | typical daily move, % | population std of close-to-close returns over the last 60 trading days |
| 一个月常见范围 | usual one-month move, % and $ | daily std × √21; the $ figure is position value × that % |
| 下次财报 | next earnings date and timing | existing `Service.next_earnings` (date + 盘前/盘后) |
| 过去财报后一天 | average absolute move on the reaction day of past earnings, % and count | see "Earnings reaction" |
| 个股自身占比 | share of the stock's daily variance not explained by QQQ, % | 1 − R² of daily returns on QQQ over 250 days, at least 60 days |
| 相对大盘 | beta to QQQ | the same regression (`moves._beta` method) |

- **Account summary** at the top, in one or two plain sentences:
  - `QQQ 跌 5% → 账户约 −$X（−Y%）`, where X = Σ position value × beta × 5% and Y = X ÷ account value (cash
    included);
  - `N 只股票，走势上分成 M 组` (see groups).
- **Groups that move together, beyond the market:** each stock's own part of the daily return (return − beta × QQQ
  return, beta as in the table) is correlated over the last 120 trading days. Stocks with a correlation of at least 0.5
  are linked, and links join into connected groups. The board lists each group of two or more with its tickers and the
  average correlation over all pairs in the group (e.g. `CCJ · OKLO · QBTS · RKLB · UUUU（组内平均相关 0.47）`). Stocks in
  no group count as their own group in M. One plain caption line: `去掉大盘的共同涨跌后，同一组的股票仍然一起涨跌，
  往往是同一个主题或消息在推动。` *(Claude's call, after the builder check: on 2026-12-17 data, raw returns chained 9
  of the 10 holdings into one group, because they all partly follow QQQ. The own part gave five groups: CRCL · HOOD;
  CCJ · OKLO · QBTS · RKLB · UUUU; NOK; ORCL; NTDOY. The market part is already the account summary's QQQ line.)*
- A caption under the table explains each column in one plain sentence, including how to use it:
  - 一个月常见范围: about two months in three stay inside it; compare with the put price at your broker;
  - 过去财报后一天: if the broker's options imply a much bigger move, the hedge is expensive by this stock's history;
  - 个股自身占比: when high, only a hedge on the stock itself helps, not a QQQ hedge.
- The page updates with every price update and asks nothing of the owner.

## Non-goals

- No option prices, strikes, implied volatility or Greeks: free end-of-day data only. The owner looks those up at the
  broker.
- No verdicts, no "trim" or "hedge" advice. The 建议 column on 总览 stays the only verdict.
- Watched (not held) stocks are not on the board.
- No worst-past-day figure. The owner said it matters least.
- No per-stock 风险 tab for now.
- Options the owner already holds are not counted (holdings.csv has stocks only).

## Anti-goals

- **Numbers that look exact but rest on too little history.** A figure that needs more history than exists shows
  `—`, with the reason in the caption. It is never 0 and never computed from a handful of days.
- **A page that argues against concentration.** No red colouring of large positions, no "diversify" wording.

## Approaches (chosen by the owner: A)

- **A. A new 风险 page** (chosen). One board, room for the table, no new data or settings. Trade-off: one more page.
- B. More columns on 总览. Dropped: the owner said 总览's columns are too small for detail, and the table needs 7+ columns.
- C. A 风险 tab on each stock page. Dropped as the main design: it means opening stocks one by one, not one board.
  It could be added later.

## Details

**Prices:** stored daily closes (split-adjusted, `close`), up to the latest market day (`Service.latest_day()`).

**Minimum history:**
- 平时一天 and 一个月常见范围 need 60 returns, else `—`.
- Beta and 个股自身占比 need 60 joined returns with QQQ (as `moves.BETA_MIN`), else `—`. Then the account summary uses
  beta 1.0 for that stock and says so (`N 只股票上市不久，按与大盘同幅度估算`), the same rule 异动 uses.
- **Groups:**
  - A stock without a measured beta (fewer than 60 joined returns with QQQ) has no own part. It counts as its own
    group, and the caption says `<T> 历史太短，未参与分组`.
  - Each pair's correlation uses the dates both stocks have within the 120-day window. A pair sharing fewer than 60
    such dates is not linked, but each stock can still link to others.
  - The group average covers all pairs in the group with at least 60 shared dates.
  - *(Claude's call.)*

**Earnings reaction** (过去财报后一天): the last 8 stored earnings whose date is before the latest market day. The
reaction day uses New York time (`moves._local`):
- before the open (time < 09:30) → that day's close vs the previous close;
- during or after the session → the next market day's close vs that day's close;
- no announced time (midnight) → skipped, because the reaction day is unknown.

The value is the average absolute move with the count, e.g. `±11.2%（8 次）`. With no usable earnings → `—`. Funds and
foreign stocks without earnings dates show `—`.

**Account value** for the % in the summary: `account_value` total (cash included). If a held price is missing, the
summary shows the missing-data warning, as 总览 does, and no total: never 0.

## Where it lives

- `vibetrader/analysis/risk.py`: pure functions over a prices frame (and an earnings frame). They reuse `moves._closes`
  and the beta method; if `_beta`'s signature doesn't fit, extract a shared helper rather than copy it.
- `Service.risk() -> RiskView` (dataclass in `services.py`): `day`, `table` (DataFrame, English column names),
  `summary` (list of plain sentences), `groups` (list of (tickers, average correlation)), `notes`.
- `ui/views/risk.py` renders it with `column_config` Chinese labels; escape `$` in Markdown.
- CLAUDE.md: one bullet; the page list in the architecture bullet gains 风险.

## Constraints

- All user text is Chinese. Plain words, no new settings, missing data never 0.
- Free end-of-day data only. Tests never hit the network (`FakeProvider`). UI tests use AppTest, and
  `test_no_legacy_pages_folder` still holds (the page lives in `ui/views/`).
- Layering: `ui/` imports only `vibetrader.services`, `charts`, `models` and `ui.common`.

## Left to the builder

- Number formatting and column widths.
- Whether the groups section is a list or a small table.
- Sorting ties.
