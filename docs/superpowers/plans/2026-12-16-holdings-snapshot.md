# Holdings Snapshot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The app reads `data/holdings.csv` (one row per stock plus cash, with a sector) instead of a trade log. It
stores a daily account snapshot for history and groups allocation by sector.

**Architecture:** A new `vibetrader/ledger/holdings.py` reads and merges the file and builds the positions frame and
account value. `Service` swaps `_trades()` for `_holdings()`. The update job takes holdings tickers like watchlist
tickers and writes an `account_snapshots` row. The trade-ledger modules stay but the app stops using them.

**Tech Stack:** Python 3.12, pandas, SQLite, Streamlit 1.68, pytest/AppTest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-16-holdings-snapshot-design.md`

## Global Constraints

- Columns: `ticker,shares,avg_cost,sector,account,updated,note`. The CASH row puts the amount in `shares`. Dates are
  `YYYY-MM-DD` or `M/D/YYYY`.
- Missing price → NaN totals with a note, never 0. File errors → `LedgerError(row, message)`. The UI shows them as
  `holdings.csv 有问题：{e}。改好文件后刷新。`.
- UI text Chinese; `ui/` imports only `vibetrader.services/charts/models` + `ui.common`; tests never hit the network.
- Keep `importers/manual_csv.py`, `ledger/positions.py`, `analysis/snapshot.py` and their tests. The app stops
  importing the trade parts. `snapshot.close_on_or_before` and `market_days` stay in use.
- Commands: `.venv/Scripts/python -m pytest -q`; `.venv/Scripts/python -m ruff check vibetrader tests ui &&
  .venv/Scripts/python -m ruff format vibetrader tests ui`.

## Review Focus

- A file saved by Excel: BOM, cp1252, `$1,234.50` numbers, `12/16/2026` dates, trailing blank rows — all must parse
  (reuse `manual_csv._records` and `_number`).
- The same ticker in two accounts: shares summed, average cost weighted by shares. Two CASH rows summed.
- A split after `updated`: shares × ratio, avg cost ÷ ratio. A split on or before `updated`: untouched.
- No holdings file at all (fresh install): pages show the "no data" info, no traceback. The update still fetches
  benchmarks and tracked tickers.
- Running the update twice on the same day writes one snapshot row for that day, with the latest numbers.

---

### Task 1: `ledger/holdings.py` — read, merge, value

**Files:**
- Create: `vibetrader/ledger/holdings.py`, `tests/test_holdings.py`
- Modify: `vibetrader/models.py` (add `Holding`), `vibetrader/config.py` (`Settings.holdings_path` →
  `data_dir / "holdings.csv"`)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Holding: ticker: str; shares: float; avg_cost: float; sector: str; accounts:
    tuple[str, ...]; updated: date | None; note: str`
  - `@dataclass(frozen=True) class Book: holdings: list[Holding]; cash: float`. Holdings are merged by ticker, in
    file order of first appearance.
  - `read_holdings(path: Path) -> Book`: raises `LedgerError`. Row checks:
    - ticker is required;
    - shares are required and positive (CASH allows 0);
    - avg_cost is required and positive for stocks (ignored for CASH);
    - a bad date gives `updated must be YYYY-MM-DD or M/D/YYYY`;
    - the CASH ticker is case-insensitive.
  - `adjust_holdings_for_splits(book: Book, splits: list[Split]) -> Book`: applies splits with `date > updated`. A
    row without `updated` gets no adjustment.
  - `POSITION_COLUMNS = ["ticker", "sector", "shares", "avg_cost", "close", "price_date", "stale", "market_value",
    "unrealized_pnl", "unrealized_pct", "prev_close", "day_change_pct", "day_pnl", "weight"]`
  - `positions_frame(book: Book, prices: pd.DataFrame, day: date) -> pd.DataFrame`. Uses `POSITION_COLUMNS`:
    - close on or before `day`; `stale` when `price_date < latest stored market day`;
    - prev = close on the previous market day (`snapshot.market_days`);
    - `day_pnl = shares × (close − prev)`;
    - `weight = market_value / (Σ market_value + cash)`, NaN when any price is missing.
  - `account_value(book: Book, prices: pd.DataFrame, day: date) -> dict`. Keys: `total`, `cash`, `invested`
    (Σ market value), `day_change` (Σ day_pnl), `day_change_pct` (day_change / (total − day_change)). NaN propagates.

- [ ] **Step 1: Write the failing tests** in `tests/test_holdings.py` (write CSVs into `tmp_path`; prices as a frame
  with `ticker,date,close` like `test_snapshot.py` uses):
  - `test_reads_rows_and_cash` (two stocks + CASH; `Book.cash == 538.07`; sector kept);
  - `test_excel_formats` (BOM, `$1,234.50`, `12/16/2026`, blank trailing row);
  - `test_same_ticker_two_accounts_merged` (100 @ 10 + 300 @ 20 → 400 @ 17.5; accounts `("A", "B")`);
  - `test_two_cash_rows_summed`;
  - `test_errors_name_the_row` (missing ticker, shares `abc`, bad date, stock without avg_cost → `LedgerError.row`
    equals the data row);
  - `test_split_after_updated_only` (4:1 split after `updated` → shares ×4, cost ÷4; split before → unchanged);
  - `test_positions_frame_values` (`day_pnl`, `weight` with cash in the denominator, `unrealized_pct`);
  - `test_missing_price_makes_weight_and_total_nan`;
  - `test_account_value_day_change`.
- [ ] **Step 2:** Run `.venv/Scripts/python -m pytest tests/test_holdings.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** per Interfaces. Reuse `manual_csv._records` and `_number`; import them, and make them
  public names if ruff complains about private imports.
- [ ] **Step 4:** Run `.venv/Scripts/python -m pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: holdings.csv reader, positions frame and account value`.

---

### Task 2: account snapshots and update job on holdings

**Files:**
- Modify: `vibetrader/store/sqlite.py`, `vibetrader/update.py`, `tests/test_store.py`, `tests/test_update.py`

**Interfaces:**
- Consumes: `read_holdings`, `adjust_holdings_for_splits`, `account_value` (Task 1).
- Produces:
  - Table `account_snapshots(date TEXT PRIMARY KEY, total REAL, cash REAL, invested REAL)`, plus
    `PriceStore.save_account_snapshot(day: date, total: float, cash: float, invested: float) -> None` (upsert) and
    `PriceStore.account_snapshots() -> pd.DataFrame` (columns `date,total,cash,invested`, by date).
  - `update.record_account_snapshot(store: PriceStore, book: Book) -> date | None`: values the split-adjusted book on
    the latest stored market day and upserts. It skips (returns None) when there are no prices, or when `total` is NaN
    (a missing price must not write a false history point).
  - `update.main()` reads holdings, not trades:
    - `starts = tickers_to_update([], [*holding tickers, *watchlist, *valuation tickers], today)`;
    - event tickers = the same list (minus benchmarks, via `event_tickers([], …)`);
    - after the price, events and facts updates, call `record_account_snapshot`;
    - a missing holdings file means an empty book.
- [ ] **Step 1: Write the failing tests:**
  - `test_store`: upsert twice on the same date → one row with the second values.
  - `test_update`: `record_account_snapshot` writes the latest market day's total; it skips when a held ticker has no
    price.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run `.venv/Scripts/python -m pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: daily account snapshots; update job reads holdings.csv`.

---

### Task 3: Service on holdings

**Files:**
- Modify: `vibetrader/services.py`, `tests/test_services.py`

**Interfaces:**
- Consumes: Tasks 1–2.
- Produces (changes to existing `Service`):
  - `_book() -> Book`: the split-adjusted `read_holdings(holdings_path)`, or an empty `Book([], 0.0)` when the file is
    missing. It replaces `_trades()` / `_raw_trades()` everywhere in `services.py`.
  - `holdings(as_of=None)`: the `positions_frame` + indicators/signals + next earnings, as before. No
    `realized_pnl`/`strategies` columns; a `sector` column is added.
  - `allocation(by: Literal["ticker", "sector"])`: labels are tickers or sectors (`未分类` when empty), plus `现金`.
  - `daily_review(day)`:
    - `account = account_value(...)`; `positions = positions_frame(...)` sorted by `day_pnl`;
    - the `trades` field is removed from `DailyReview`;
    - warnings are unchanged (Chinese);
    - upcoming earnings and filings use holding tickers.
  - `account_history()` returns `store.account_snapshots()`.
  - `position_detail(ticker) -> pd.DataFrame` returns bars only (the trades frame is gone).
  - `trades()` is removed. `universe()` = held by market value, valuation tickers, watchlist.
  - `overview().account` = `account_value`, or None when there are no holdings and no cash.
  - `run_update()` mirrors `update.main()` (holdings tickers; `record_account_snapshot` at the end).
- [ ] **Step 1: Rewrite the fixtures first.** `make()` writes `holdings.csv`
  (`AAPL,10,100,科技,broker-a,2026-01-02,` / `MSFT,5,200,科技,broker-b,2026-01-05,` / `CASH,8000,,现金,broker-a,,`)
  instead of `trades.csv`. `make_research` does the same.
  - Delete tests of removed behaviour: sold-out-that-day, the trades section, realized P&L, deposit exclusion, the
    `trades()` filters.
  - Keep and adapt the rest: values change because the cash is now 8000 flat. Recompute the expected numbers by
    hand in each test.
  - Add `test_allocation_by_sector`, `test_account_history_is_snapshots`, `test_run_update_records_snapshot`,
    `test_missing_holdings_file_is_empty`.
- [ ] **Step 2:** Run `.venv/Scripts/python -m pytest tests/test_services.py -q`. Expected: FAIL in the new and
  adapted tests.
- [ ] **Step 3: Implement.** `ui/` breaks after this task until Task 4. Run only `tests/test_services.py` plus the
  non-UI suite here: `-k "not test_ui"`, or `--ignore=tests/test_ui.py`.
- [ ] **Step 4:** Run `.venv/Scripts/python -m pytest -q --ignore=tests/test_ui.py`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: Service reads holdings.csv; sector allocation; snapshot history`.

---

### Task 4: UI, examples and docs on holdings

**Files:**
- Delete: `ui/views/trades.py`
- Modify:
  - pages: `ui/streamlit_app.py`, `ui/views/overview.py`, `ui/views/stock.py`, `ui/views/daily.py`;
  - `ui/common.py`, `tests/test_ui.py`;
  - `examples/`: `trades.csv` → `holdings.csv`;
  - docs: `CLAUDE.md`, `README.md`.

**Interfaces:**
- Consumes: Task 3 service API.
- Produces:
  - navigation without 交易记录;
  - 总览 allocation radio 按股票 / 按行业 (`"ticker"` / `"sector"`);
  - 个股 › 概况: tiles 持股, 平均成本, 市值, 仓位, 浮动盈亏, plus 行业 (or `未持有`), no realized P&L, no trades
    table, and the candlestick gets an empty trades frame;
  - 每日复盘: no trades section, a 行业 column in the positions table. The chart shows when `len(account_history())
    >= 2`. Otherwise the caption reads `账户走势从开始使用持仓快照的那天起每天记录一次，攒够两天后显示。`
  - `guard` message `holdings.csv 有问题：{e}。改好文件后刷新。`; the stock page's empty-universe info mentions
    holdings.csv; `TRADE_LABELS` is removed.
- [ ] **Step 1: Update the tests first.**
  - The fixture writes `holdings.csv`.
  - `PAGES` drops `trades.py`. Remove the trades-page tests.
  - The ledger-error test writes a bad holdings row and expects `holdings.csv 有问题`.
  - Add `test_overview_allocation_by_sector`: select 按行业 and expect no exception.
  - Add `test_daily_without_history_explains` (caption present).
- [ ] **Step 2:** Run `.venv/Scripts/python -m pytest tests/test_ui.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Convert `examples/trades.csv` to `examples/holdings.csv` (same tickers, made-up sample
  numbers, sectors, one CASH row) and delete the old file. Update CLAUDE.md:
  - the data flow, now `holdings.csv` → `ledger/holdings.py` → services;
  - split handling for holdings;
  - day change without deposits;
  - snapshot history;
  - the "trade ledger kept but unused" note.

  Update the README's data section with the new columns and the CASH row.
- [ ] **Step 4:** Run the full suite and ruff. Expected: all pass, clean.
- [ ] **Step 5: Commit** `feat: UI on holdings.csv — sector allocation, no trades page; examples and docs`.

---

### Task 5: migrate the owner's data and look at it

**Files:** `data/holdings.csv` (new, private, not committed), `data/trades.csv` → `data/trades.csv.bak`.

- [ ] **Step 1: Write `data/holdings.csv`** from the owner's `trades.csv`. Ticker, shares and price become avg_cost,
  with the account kept. `updated` comes from the row date. Sectors follow the spec. The last row is `CASH,538.07,,现金,
  Tiger,2026-12-16,`. Then rename the old file to `trades.csv.bak`. Don't print the file contents into logs or commits.
- [ ] **Step 2: Fetch prices for the new tickers.** Run `.venv/Scripts/python -m vibetrader.update`; this is the
  owner's normal update, which writes prices and the first snapshot to `data/market.db`. Expected: OK rows for UUUU,
  OKLO, QBTS, ORCL and NTDOY. NTDOY (an ADR) may report "not an SEC filer" for filings, which is fine.
- [ ] **Step 3: Render every page headlessly** against the real data with AppTest (总览, 个股 for every ticker,
  每日复盘, 数据状态). Expected: no exceptions; 总览 lists the 10 holdings by market value.
- [ ] **Step 4: Restart Streamlit** on 8502.
