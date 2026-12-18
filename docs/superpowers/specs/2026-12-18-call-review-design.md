# Call review (判断复核, strategy review B) — design

Date: 2026-12-18. Status: draft for the owner's approval.

## Intent

The owner is not a finance expert and relies on the app's 建议 column and red lines. This page answers: **were the
app's calls right, afterwards?** — so the owner knows how much to trust them. It is about the app's judgement, not the
owner's own trades (version A, which needs broker trade records, is not now).

Data: the daily `focus_snapshots` table (focus list, 2026-12-18) — what the app said about every 总览 stock on each
market day. It started on 2026-12-17 with 13 stocks, so for months the page will mostly say the sample is too small;
that is the honest answer and the page must say it plainly.

## Decisions by the owner

- **What counts as right (option A):** the stock's return minus QQQ's return over the same period ("超额收益"),
  over **21 trading days (1 个月)** and **63 trading days (3 个月)** after the call.
- **What counts as a call (option 2):** a call is counted only on the day it appears or changes, never once per day:
  - a stock's 建议 differs from its previous snapshot's 建议 (or the stock's first snapshot);
  - a red line becomes 🔴 (`hit`) when it was not hit in the previous snapshot (or is already hit in the stock's first
    snapshot, or is a new line that is already hit).

## Goals

- A new page **判断复核** after 每日复盘 (`ui/views/calls.py`, `url_path="calls"`).
- Summary by 建议 label: number of calls, how many have matured, average 超额收益 at 1 and 3 months, and how many beat
  QQQ. Held labels (可以加仓 / 继续持有 / 考虑减仓) and watched labels (可以买入 / 继续观察 / 暂不买入) are separate rows.
- Summary of red-line calls: 过热 and 论文 lines separately, same columns (did the stock lag QQQ after a line turned 🔴?).
- Detail table: every call, newest first — date, ticker, the call (label, or `论文红线越线：「text」`), price that day,
  1-month and 3-month 超额收益, or `未到期` when the period has not passed yet.
- A group with fewer than **5 matured calls** shows `样本太少（N 次），还不能下结论` instead of averages
  (my call: 5 is the smallest count where an average is worth a glance; still not proof).
- One plain explanation line at the top: what 超额收益 means, and that results are a check on the app, not advice.

## Non-goals

- No backfill from git history (only about a week of bands could be rebuilt and no 建议): owner agreed.
- No change to any rule, verdict, red line or valuation because of these results; the page only reports.
- No statistics beyond counts and averages (no p-values, no charts in this version).
- `—` (no verdict) is never a call. Price bands are not scored separately (建议 already follows the band).

## Anti-goals

- Counting the same call every day (inflates the sample).
- Showing an average from 1–4 matured calls as if it meant something.
- Wording that reads as a trading instruction.

## Approaches considered

1. Every day × stock is a sample: rejected — the days overlap, the sample looks large and the result looks surer
   than it is.
2. **Only the day a call appears or changes** (chosen by the owner).
3. One sample per stock at each month end: rejected — measures "holding a label for a month", not the call.

## Computation

- **Calls** come from `PriceStore.focus_snapshots()` (rows per date × ticker; `lines` JSON). Per ticker, snapshots in
  date order; compare each with the ticker's previous snapshot (gaps in dates are fine: compare with the previous
  saved one). Label calls skip `—`. A held↔watched switch that changes the label counts as a new call (the label set
  changed, so it is a new judgement).
- **Gaps (my call, after the builder check):** a `—` day is skipped when finding the previous label: 继续持有 → `—` →
  继续持有 is one call, not two (a `—` usually means a missing price or a file broken for a day). Likewise a snapshot
  whose red-lines file was unusable (`lines` NULL) is skipped: a line 🔴 before and after that day is one call.
- **Overlapping calls (my call):** each call is measured over its full 21 / 63 days even when a newer call on the same
  stock arrives inside that window — "was this call right after a month" needs equal horizons, the standard way rating
  changes are scored. The detail table shows `之后又有新判断（<date>）` for such calls so the overlap is visible.
- **Stocks that leave 总览 (my call):** the price update keeps fetching prices (prices only: no events, facts or red
  lines) for any ticker with a call less than 63 market days old, so dropped stocks are still scored. Without this,
  stocks the owner drops after a fall would vanish as `无数据` and the results would look better than they are.
  Implementation: `Service._tracked()`'s price list adds `call_tickers_open()` from the snapshots table.
- **Prices** come from the price store (split-adjusted closes), never from the snapshot's `close` column (a later split
  would make the two disagree). Start = close on the call date; end = close on the 21st / 63rd market day after it
  (market days from the QQQ series). Return = end / start − 1; 超额收益 = stock return − QQQ return.
- **Matured**: the end day exists in the store. Not matured → `未到期`. A missing stock price on either day → `无数据`
  (counted as neither matured nor right).
- **Beat QQQ** = 超额收益 > 0. Shown as "跑赢 QQQ 的次数 / 已到期次数". What "right" means per label is left to the reader
  in this version, with one fixed sentence: 「可以加仓 / 可以买入」希望跑赢，「考虑减仓 / 暂不买入」希望跑输，「继续持有 / 继续观察」
  没有方向。

## Where the code goes

- `vibetrader/analysis/calls.py` (pure): `Call` (date, ticker, kind `"review"|"overheat"|"thesis_broken"`, label),
  `find_calls(snapshots: pd.DataFrame) -> list[Call]`, `outcomes(calls, prices: pd.DataFrame, benchmark="QQQ",
  horizons=(21, 63)) -> pd.DataFrame`, `summarize(outcomes, min_matured=5) -> pd.DataFrame`.
- `services.py`: `Service.call_review() -> CallReview(summary, red_lines, details, first_day, note)`.
- `ui/views/calls.py` + navigation entry in `ui/streamlit_app.py` after 每日复盘; labels via `column_config`.
- CLAUDE.md bullet and roadmap row.

## Testing

Pure tests: a call only on change; first snapshot counts; `—` skipped and not used as the previous label; unusable
red-lines day skipped; overlapping calls both measured, the older marked; held↔watched; red line turning hit, staying hit
(one call), new line already hit; 21/63-day ends on market days; split-adjusted prices used; `未到期` and `无数据`;
summary hides averages under 5 matured. Service test with `FakeProvider` and hand-saved snapshots, including a called ticker no longer in 总览 still getting
prices from the update. `AppTest`: the page
renders with one snapshot day and says the sample is too small.

## Left to the builder

Exact column names of the frames, number formatting, ordering of summary rows (suggest held labels, then watched).
