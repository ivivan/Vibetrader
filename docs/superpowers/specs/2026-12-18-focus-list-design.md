# Focus list (今天要看的) — design

Date: 2026-12-18. Status: draft for the owner's approval.

## Intent

The app now produces many signals per stock (price band, 过热, 论文, 待复核 and leads, 建议, 异动, earnings, data
problems), spread over 总览's columns and each stock's tabs. Finding the one thing that changed means scanning 13+ rows
and opening pages. The owner is not a finance expert and wants one short list at the top of 总览: **what changed since
the previous update**, most urgent first, one plain sentence per stock, a link to the stock. A quiet day says so in one
line.

Second purpose: each update saves what the app said about every stock that day. That history is what strategy review
B (next project: did 可以加仓 stocks do better than 考虑减仓 ones? did crossed red lines come before drops?) will need.

## Goals

- A 今天要看的 block at the top of 总览, above the account metrics' table sections (below the title and 数据截至 line).
- Changes are against the **previous update** (owner's choice, option A): the live state now versus the saved snapshot
  of the latest market day before the current one. Skipping days shows the net change; no "seen" buttons.
- Covers held and watched stocks (every row of 总览).
- Every update (the app's button and `python -m vibetrader.update`) saves one snapshot row per stock for the latest
  market day; a re-run the same day replaces that day's rows.

## Non-goals

- No notifications, e-mail or scheduled runs.
- No new settings or thresholds for the owner; all rules are fixed in code.
- No changes to how any signal is computed; the focus list only reads what 总览 already computes.
- Strategy review B itself (only its data starts here).

## Anti-goals

- A list that repeats everything that is true every day (it must be about change; only two kinds of standing items).
- A list that says "nothing changed" when the comparison could not be made (first run, missing snapshot): say why.
- Any wording that reads as a trading instruction beyond the existing 建议 labels.

## Approaches considered

1. **Snapshot table at each update, live state compared with the previous market day's snapshot** (chosen). Cheap; the
   live side means an approval made after the update (e.g. a new red-line status) shows at once.
2. Recompute the previous day on demand: rejected. Red-line files, valuation files, analyst estimates and SEC facts
   are not kept as history, so yesterday cannot be rebuilt honestly.
3. Save the whole 总览 frame as one JSON blob per day: rejected. Same cost to write, awkward for strategy review B.

## What is saved (table `focus_snapshots`)

One row per (market day, ticker), for every row of 总览 (held and watched):

| Field | Meaning |
|---|---|
| `date`, `ticker` | primary key; date = `Service.latest_day()` at save time |
| `held` | 1 if held that day |
| `close` | that day's close (NaN/NULL if none) |
| `band` | price band label (e.g. 基准区间), NULL without a usable valuation |
| `weighted` | probability-weighted value per share, NULL without one |
| `review` | the 建议 label (e.g. 继续持有, 可以买入, —) |
| `move` | the 异动 short label (— on a quiet day) |
| `lines` | JSON list, one item per red line: `{"group": "overheat"|"thesis_broken", "text", "state", "review_due", "new_leads"}`; `[]` without a red-lines file; NULL when the file is unusable |

Saved by `Service.run_update()` after `record_account_snapshot`. One code path (my call): `update.main()` becomes a
thin wrapper that builds `Service(Settings.from_env())`, calls `run_update()`, prints the same `OK`/`FAIL` lines and
exits 1 when anything failed; its own wiring is deleted. A missing holdings.csv already gives an empty book in the
service (`_raw_book`). The builder confirms the fetched ticker set is unchanged (holdings + watchlist + valuation and
red-line folders; SEC facts for all of them). Skipped when there is no market day yet.

## What counts as a change (fixed rules)

Compare each ticker's live state with its row in the baseline snapshot (latest `date` < live day). Red lines are
matched by `(group, text)`.

| Priority | Item | Sentence pattern (Chinese, examples) |
|---|---|---|
| 1 | A red line newly 🔴 (state became hit) | `论文红线越线：「<text>」` / `过热红线越线：「<text>」` |
| 2 | 建议 changed | `建议 继续持有 → 考虑减仓` |
| 3 | Price band changed | `价格带 需验证 → 基准区间` |
| 4 | A red line newly 🟡 (became near), or back to 🟢 from 🔴/🟡 | `论文红线接近：「<text>」` / `红线解除：「<text>」` |
| 5 | A written line newly 待复核, or new leads appeared (count went up) | `待复核：「<text>」（有 3 条新线索）` |
| 6 | 异动 on the live day (label not —) | `异动 个股 -5.7% · 有公告` |
| 7 | Red-line file added, removed or became unusable; stock newly in or out of 总览 | `新加入观察` / `不再出现在总览` / `红线文件有误` |
| standing | Earnings within 7 days (my call: 7, not the 14 used on 每日复盘, to keep the list short) | `3 天后发布财报（盘前）` |
| standing | A fetch that failed in the latest update (fetch-log rows with ok = False) | one line: `数据：TEM 价格、CRCL 线索获取失败（见 数据状态）` |

Lines whose text changed (a new line or a removed one) count as added/removed: a new line already 🔴 counts under
priority 1, otherwise it is not listed (my call: an edited line is the owner's own approval, not news).

Red-line state changes, complete rule (my call, after the builder check):

| Before → now | Listed as | Priority |
|---|---|---|
| any → hit | 越线 | 1 |
| ok / unknown / hit → near | 接近 (hit → near reads `红线从越线回到接近`) | 4 |
| hit / near → ok | 解除 | 4 |
| hit / near → unknown | `红线无法检查：「<text>」（缺少数据）` — a warning line must not vanish silently | 4 |
| ok → unknown, unknown → ok | not listed (the data line explains failures; a check that starts working is not news) | — |

Held ↔ watched (my call): a stock bought or sold since the baseline gets one ⚪ item, `新买入` or `已不再持有`
(priority 7), and its 建议 is **not** compared that day: the held and watched label sets differ, so `继续持有 → 继续观察`
would read like a signal when it is bookkeeping. The other comparisons (red lines, band, 异动) still apply.

Failed fetches (my call): a data problem is a `fetch_status()` row with ok = False whose last fetch is on the same
calendar day as the newest fetch-log row (i.e. the latest update), and whose name belongs to something still fetched
(held, watched, valued or red-lined tickers and their event / facts / insider / sentiment / leads rows, the
benchmarks, market series and coins). Old failures for names no longer tracked do not show. The `"SEC filings"` setup
row counts (it is a real problem and goes away once the contact is set). No schema change to `fetch_log`.

## How it shows

One entry per stock, ordered by its most urgent item, held before watched at the same priority; inside an entry, its
items in priority order. Icon = the most urgent item's colour (🔴 1, 🟠 2–3, 🟡 4–6, ⚪ 7 and standing). Each entry
links to the stock page (`?t=`). Under the entries: `其余 N 只没有变化`. Data problems are one line at the end.

```
今天要看的（与 12-17 相比）
🔴 HOOD  持仓 · 论文红线越线：「盈利预测下调…」 · 建议 继续持有 → 考虑减仓
🟠 CRCL  持仓 · 价格带 需验证 → 基准区间 · 建议 继续持有 → 可以加仓
⚪ CCJ   持仓 · 3 天后发布财报（盘前）
⚪ 数据：TEM 价格获取失败（见 数据状态）
其余 9 只没有变化
```

No baseline (first run, or only today's snapshot): show the standing items only, with
`还没有上一次更新的记录，从下次更新开始比较变化。` Nothing changed and nothing standing: `与 <date> 相比没有变化。`

Wording rules as elsewhere: Chinese sentences, tickers and red-line text as written.

## Where the code goes

- `vibetrader/analysis/focus.py` (pure): `FocusItem`, `FocusEntry`, `compare(live_rows, baseline_rows, ...) ->
  list[FocusEntry]`; all rules above; no I/O.
- `store/sqlite.py`: table, `save_focus_snapshot(day, rows)`, `focus_snapshot_before(day) -> (date, rows) | None`,
  `focus_snapshots()` for strategy review B later.
- `services.py`: a single method that builds the snapshot rows from what `overview()` already computes (no second
  computation path; refactor `overview()` so both share it), `Service.focus() -> FocusView`, and the save call in
  `run_update()`.
- `ui/views/overview.py`: the block, rendered with plain markdown links.

## Testing

Pure tests for every rule in `compare` (each priority, every row of the red-line state table, ordering,
held-before-watched, bought/sold with 建议 not compared, no baseline, removed/added stocks and lines, unusable file);
data-problem filter (latest update only, untracked names left out); store round-trip and same-day replace; service test with `FakeProvider` (two updates
on two market days, a red-line file edited between them → the change appears); `AppTest` that 总览 shows the block and
the quiet-day line.

## Left to the builder

Exact dataclass fields, JSON encoding details, how many entries to show before folding the rest (suggest all; the
list is short by design).
