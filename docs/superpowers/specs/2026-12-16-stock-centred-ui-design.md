# Stock-centred UI (step 1 of the ai-berkshire follow-up) — design

## Intent

The owner holds 10+ stocks today and plans to keep fewer than 10. The usual routine: scan all holdings, then
look closely at the largest positions. Today the app is organised by function (Holdings, Position, Valuation …),
and the Valuation page stacks nine sections for one stock. New features are coming (thesis and red lines,
quality check, small checks, move attribution, borrowed as ideas from github.com/xbtlin/ai-berkshire). Each
needs its own clear place, not more sections in the valuation report.

This step reorganises the existing content around stocks: one overview page plus one page per stock with tabs.
It adds no new calculations. Later steps add tabs and overview columns.

Streamlit stays as a working demo. Looks don't matter yet; a proper web front end comes later (the
`services.Service` seam stays the boundary for that move).

## Goals

- **总览** (new default page): every stock in one table, largest positions first, readable in one scan.
- **个股** page: one stock at a time. The content is split into tabs, so valuation, checks and news are separate.
- Every ticker the app knows gets a stock page with no per-ticker code: held (trades.csv), watched
  (watchlist.csv) or with a valuation file (research/). Adding a ticker = adding it to one of those; refresh.
- The whole UI in Chinese (titles, labels, column headers, messages), for this version.

## Non-goals

- No new calculations, data sources or settings. No thesis/red lines, no quality check (later steps).
- No visual polish, theming or custom components.
- No change to reports, the CLI, the valuation files or the engine.
- US stocks only (unchanged).

## Anti-goals

- The overview turning into the old wide Holdings table: it must stay scannable (about a dozen columns at most).
- Anything the owner must configure: thresholds are constants in code.
- Logic in pages: pages call `Service` and format; per-ticker rows are built in `vibetrader/`.

## Approaches considered

1. **Per stock (chosen by the owner):** an overview plus a stock page with tabs. Everything about one stock is in one
   place. Cross-stock questions ("what's in a bull band?") go through the overview.
2. Per function: separate pages for valuation, thesis, quality, each covering all stocks. Easy to compare across stocks,
   but researching one stock means jumping between pages. Rejected by the owner.

How the stock page is built (builder's call made in conversation): **one `个股` page with a ticker selector and
`st.tabs`, the ticker kept in the URL (`?t=RKLB`)**. Rejected: a generated page per ticker. It clutters the sidebar
with 10–20 entries and couples the navigation to the data.

## Navigation

Sidebar, in this order: **总览** (default) · **个股** · **每日复盘** (was Daily review) · **交易记录** (was Trades) ·
**数据状态** (was Data status). The Holdings, Position and Valuation pages go away; their content moves as below.
Page scripts stay in `ui/views/` (never `ui/pages/`). Rename files as convenient, e.g. `overview.py`,
`stock.py`, `daily.py`, `trades.py`, `status.py`.

## 总览

Top: account value and today's change (same numbers as 每日复盘 for the latest day), as of the latest stored day.

**Notes** above the table, one line each:
- a valuation file that fails to load (`XYZ 的估值文件有误：<message>`);
- a held ticker with a stale or missing price (the existing stale warning, translated).

No reminder to write valuation files: the owner asks for valuations when wanted (owner's call, keep this version
simple).

**持仓** table: one row per open position, sorted by weight descending. Columns:

| 列 | 内容 |
|---|---|
| 代码 | ticker; one click opens its stock page |
| 仓位 | weight: market value ÷ account value (holdings + cash), as `Service.holdings()` already computes it |
| 市值 | market value |
| 今日 | day change % |
| 现价 | latest close |
| 浮动盈亏 | unrealized % |
| 估值区间 | band name from the valuation; `—` without a file; `文件有误` when the file fails |
| 加权估值 | probability-weighted value per share |
| 相对现价 | weighted value ÷ price − 1 |
| 下次财报 | next earnings date (and days to it) |

**观察** table: tickers not held but on the watchlist or with a valuation file, same columns minus the position ones
(仓位, 市值, 浮动盈亏). Sorted by ticker.

Below: the allocation chart (by ticker / by strategy), moved from Holdings.

Technical signals (RSI, moving averages, MACD, ATR, volume) leave the overview and go to the stock page's 概况 tab.

## 个股

A selector at the top. The order is: held (by weight), then not-held with a valuation file, then watchlist, then
traded-but-closed. The selected ticker is read from and written to the `t` query parameter, so the overview link,
a bookmark and a refresh all land on the same stock. An unknown `t` falls back to the first ticker with a note.

Tabs:

1. **概况**: position tiles (shares, average cost, market value, weight, unrealized and realized P&L; `未持有`
   when not held), technical tiles, the candlestick chart with range and overlay toggles, and the trades table. This
   is today's Position page plus the ticker's Holdings row.
2. **估值**: today's Valuation page minus what moves to 检验 and 消息与财报: version/basis line, engine checks,
   metric tiles, band chart and table, scenarios with narratives, probability tree, implied expectation, sensitivity,
   watch list and invalidation, change log, the 写报告 button.
3. **检验**: 现实检验 (reality lines) and 现金流检验 (cash lines), each with its existing plain-language caption.
   Later steps put the r − g and flip checks here.
4. **消息与财报**:
   - changes since the valuation file's date (from `Service.changes`: market table, moves relative to the benchmarks)
     when a valuation exists;
   - earnings history and next date;
   - SEC filings;
   - the SEC facts table, or `facts_note` explaining why there are none.

**Reported figures vs the file's inputs** (`ChangesView.comparison`: share count and net debt per scenario next to the
latest SEC figures) goes in **检验**, under the reality and cash lines (designer's call: it is a check against
reality).

**SEC facts without a valuation file** (designer's call): this step keeps the fetch rule as it is. Facts are fetched
only for tickers with a valuation file, so `update.py` doesn't change. For other tickers 消息与财报 says
`只有建立了估值文件的股票才会获取 SEC 财报数据`, not the "click update" note. Step 3 (quality check) will extend
fetching to all held stocks. Facts are read through a call that doesn't depend on the valuation file (e.g.
`Service.facts(ticker) -> tuple[DataFrame | None, str | None]`), so a broken file doesn't hide them.

A ticker without a valuation file still shows all four tabs. 估值 and 检验 say `还没有估值文件` plus one line on how
to start one (the `scenario-valuation` skill). 消息与财报 shows whatever it has. A valuation file that fails to load
shows its error in 估值 and 检验. 概况 and 消息与财报 still work.

## Service changes

- `Service.universe() -> list[str]`: held + valuation tickers + watchlist + traded, deduplicated, in the stock-page
  order above.
- `Service.overview() -> Overview` (dataclass): holdings rows, watch rows and note strings, built in
  `vibetrader/`. It evaluates each valuation ticker once. A file that fails to load becomes a note and a
  `文件有误` cell, never an exception. Column names inside the frames stay English; pages map them to Chinese labels
  with `column_config` (the valuation tables that are already Chinese stay as they are).
- Existing methods (`holdings`, `position_detail`, `valuation`, `changes`, `filings`, `earnings_history`, …) are
  reused. No changes to their results beyond what the overview needs.

## Chinese UI

All page text in Chinese: titles, subheaders, captions, metric labels, column headers, buttons, and messages in
`ui/common.py` (`guard`, `require_data`). Tickers, `$` amounts and file names stay as they are.

Designer's call on where translation happens:
- Strings that `vibetrader/` builds for display are changed to Chinese at the source, and `test_services` is updated
  to match. These include `DailyReview.warnings`, the stale-price warnings and the new overview notes. Update-log and
  `data_status` messages are status/error details and stay English under Chinese column headers (owner: errors may be
  English). Pages don't string-match to translate.
- Error *details* from `LedgerError`, `ValuationError` and fetch failures may stay English for this version, under a
  Chinese prefix (e.g. `trades.csv 有问题：row 3: …`).

The new pages' tests assert Chinese labels.

## Tests

- Service: `overview()` sorting by weight, the bad-file note, `facts()` for a ticker without a valuation file,
  watch rows for valuation-only tickers; `universe()` order and dedup.
- AppTest:
  - 总览 renders with populated data (rows sorted by weight, a bad-file note);
  - 个股 renders all tabs for three kinds of ticker: held with a valuation, held without one, valuation-only;
  - `?t=` selects the ticker;
  - empty store shows the existing "no data" info, in Chinese;
  - the main app renders;
  - `test_no_legacy_pages_folder` still holds.
- Existing UI tests for removed pages move to the new pages. Their expectations follow the new labels.

## Left to the builder

The link mechanism from the overview (a link column to `个股?t=…` or row selection plus `st.switch_page`). Exact
column order and widths, and the chart sizes. How tiles are laid out in each tab. Whether to keep thin helper
modules per tab under `ui/`.

## Docs

Update CLAUDE.md (page list, overview/stock structure, the Chinese UI) and the README's UI section.
