# Vibetrader v1 End-of-Day Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local Streamlit app that shows a daily review, holdings, per-position history, the trade log and data status, computed from a hand-filled trades CSV and daily Yahoo prices stored in SQLite.

**Architecture:** A UI-free core package `vibetrader/` (ledger → market data → store → analysis → `services.py`) with a thin Streamlit layer in `ui/` that imports only `vibetrader.services` and `vibetrader.charts`. Charts are Plotly figures so they survive the planned move to FastAPI.

**Tech Stack:** Python 3.12, pandas, yfinance, SQLite (stdlib `sqlite3`), Streamlit, Plotly, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-09-eod-review-v1-design.md`

## Global Constraints

- Nothing under `vibetrader/` imports `streamlit`. `ui/` imports only `vibetrader.services`, `vibetrader.charts`, `vibetrader.models`.
- Only ticker symbols leave the machine. `data/` is personal and must be listed in `.gitignore`.
- Tests never call Yahoo; they use `FakeProvider` (Task 4).
- Missing/stale prices produce NaN plus an explicit flag, never 0 or a silently carried value.
- Benchmarks default: `("SPY", "QQQ")`. Watchlist-only backfill: 365 days.
- USD only; actions limited to `BUY`, `SELL`, `DEPOSIT`, `WITHDRAW`.
- Realized P&L uses the average-cost method.
- Git is not initialized yet: commit steps are skipped until the owner runs `git init`; then commit per task.
- Windows: commands use `.venv/Scripts/python`.

## Review Focus

1. A deposit or withdrawal on a day must not show up as gain/loss in that day's change (Task 5: `test_cash_flow_excluded_from_day_change`).
2. A trade dated on a weekend/holiday, or a review date with no market data, uses the last close on or before that date (Task 5: `test_weekend_trade_and_date`).
3. A split announced after prices were already stored triggers a full re-fetch for that ticker (Task 4: `test_new_split_triggers_full_refetch`).
4. A ticker Yahoo can't fetch (typo, delisted) is logged, the rest still update, and its value shows as missing, not zero (Task 4: `test_failing_ticker_does_not_stop_others`; Task 5: `test_missing_price_flags_total`).
5. Selling a whole position and buying again starts a fresh average cost (Task 2: `test_close_and_reopen_resets_cost`); messy CSV input (lowercase tickers, spaces, blank optional cells) loads cleanly (Task 1: `test_normalizes_messy_rows`).

---

## File Structure

```
pyproject.toml, .gitignore, README.md
vibetrader/
  __init__.py
  config.py            Settings (paths), BENCHMARKS, WATCHLIST_BACKFILL_DAYS
  models.py            Action, Trade, Split, Position, LedgerError
  importers/base.py    BrokerImporter protocol (placeholder for broker CSVs)
  importers/manual_csv.py  ManualCsvImporter, load_watchlist
  ledger/positions.py  adjust_for_splits, positions_as_of, cash_as_of, net_cash_flow_on
  store/sqlite.py      PriceStore
  market/provider.py   PriceProvider protocol, FakeProvider
  market/yahoo.py      YahooProvider
  update.py            run_update, UpdateReport, main (CLI)
  analysis/snapshot.py account_history, positions_table, benchmark_changes
  analysis/indicators.py  indicators
  services.py          Service facade
  charts.py            Plotly figure builders
ui/
  streamlit_app.py     entry + navigation
  pages/daily.py, holdings.py, position.py, trades.py, status.py
  common.py            get_service(), show_errors()
examples/trades.csv, examples/watchlist.csv
tests/  (mirrors modules)
```

---

### Task 1: Project scaffold, models, manual CSV import

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `vibetrader/__init__.py`, `vibetrader/config.py`, `vibetrader/models.py`, `vibetrader/importers/__init__.py`, `vibetrader/importers/base.py`, `vibetrader/importers/manual_csv.py`, `examples/trades.csv`, `examples/watchlist.csv`
- Test: `tests/test_manual_csv.py`

**Interfaces:**
- Produces:
  - `Action(StrEnum)`: `BUY, SELL, DEPOSIT, WITHDRAW`
  - `@dataclass(frozen=True) Trade(date: datetime.date, action: Action, ticker: str | None, shares: float | None, price: float | None, amount: float | None, fees: float = 0.0, strategy: str = "", account: str = "", note: str = "", row: int = 0)` — `row` is the 1-based CSV data-row number (header excluded).
  - `@dataclass(frozen=True) Split(ticker: str, date: datetime.date, ratio: float)` — ratio 4.0 means 1 share → 4.
  - `@dataclass Position(ticker: str, shares: float, avg_cost: float, realized_pnl: float, strategies: tuple[str, ...])`
  - `class LedgerError(Exception)` with attributes `row: int | None`, `message: str`; `str()` is `"row {row}: {message}"` or just message.
  - `@dataclass(frozen=True) Settings(data_dir: Path)` with properties `trades_path` (`data_dir/"trades.csv"`), `watchlist_path` (`data_dir/"watchlist.csv"`), `db_path` (`data_dir/"market.db"`); `Settings.from_env()` reads `VIBETRADER_DATA_DIR`, default `Path("data")`.
  - `BENCHMARKS = ("SPY", "QQQ")`, `WATCHLIST_BACKFILL_DAYS = 365`
  - `class BrokerImporter(Protocol): name: str; def read(self, path: Path) -> list[Trade]`
  - `ManualCsvImporter().read(path: Path) -> list[Trade]` (sorted by date, stable), `load_watchlist(path: Path) -> list[str]` (uppercased, deduplicated, `[]` if file missing).

- [ ] **Step 1: Scaffold.** `pyproject.toml` (package `vibetrader`, `requires-python = ">=3.12"`, deps `pandas`, `yfinance`, `streamlit`, `plotly`; extra `dev = ["pytest", "ruff"]`; ruff line-length 110; pytest `testpaths = ["tests"]`). `.gitignore`: `.venv/`, `data/`, `__pycache__/`, `*.db`. Then:

Run: `python -m venv .venv && .venv/Scripts/python -m pip install -e ".[dev]"`
Expected: installs without error.

- [ ] **Step 2: Write failing tests** in `tests/test_manual_csv.py` (write CSVs to `tmp_path`; header `date,action,ticker,shares,price,amount,fees,strategy,account,note`):

```python
def test_reads_buy_and_deposit(tmp_path):
    # rows: 2026-01-02,DEPOSIT,,,,10000,,,ibkr,  /  2026-01-05,BUY,AAPL,10,150,,1,swing,ibkr,first
    trades = ManualCsvImporter().read(p)
    assert [t.action for t in trades] == [Action.DEPOSIT, Action.BUY]
    assert trades[0].amount == 10000 and trades[0].ticker is None
    assert trades[1] == Trade(date(2026,1,5), Action.BUY, "AAPL", 10, 150, None, 1.0, "swing", "ibkr", "first", row=2)

def test_normalizes_messy_rows(tmp_path):
    # " buy ", " aapl ", blank fees/strategy/account/note
    t = ManualCsvImporter().read(p)[0]
    assert (t.action, t.ticker, t.fees, t.strategy) == (Action.BUY, "AAPL", 0.0, "")

def test_sorted_by_date(tmp_path): ...  # rows out of order -> ascending dates, ties keep file order

@pytest.mark.parametrize("row,msg", [
    ("2026-01-05,HOLD,AAPL,1,1,,,,,", "unknown action"),
    ("2026-01-05,BUY,,1,1,,,,,", "ticker"),
    ("2026-01-05,BUY,AAPL,,1,,,,,", "shares"),
    ("2026-01-05,BUY,AAPL,1,,,,,,", "price"),
    ("2026-01-05,DEPOSIT,,,,,,,,", "amount"),
    ("2026-13-05,BUY,AAPL,1,1,,,,,", "date"),
    ("2026-01-05,BUY,AAPL,-1,1,,,,,", "shares"),
])
def test_invalid_row_raises_with_row_number(tmp_path, row, msg):
    with pytest.raises(LedgerError) as e: ManualCsvImporter().read(p)
    assert e.value.row == 1 and msg in e.value.message

def test_load_watchlist(tmp_path):  # "ticker,note\nmsft,x\nMSFT,y\n nvda ,\n" -> ["MSFT","NVDA"]
def test_load_watchlist_missing_file(tmp_path): assert load_watchlist(tmp_path/"nope.csv") == []
```

- [ ] **Step 3: Run.** `.venv/Scripts/python -m pytest tests/test_manual_csv.py -v` → FAIL (import errors).
- [ ] **Step 4: Implement** `config.py`, `models.py`, `importers/base.py`, `importers/manual_csv.py` per Interfaces. Parse with the `csv` module (not pandas) so row numbers and error messages are exact; shares/price must be > 0, amount > 0, fees ≥ 0.
- [ ] **Step 5: Run** the same command → all PASS.
- [ ] **Step 6: Examples.** `examples/trades.csv`: one DEPOSIT 50000 on 2025-06-02, BUYs of AAPL, MSFT, NVDA, and one SELL of part of AAPL, with strategies `long-term`/`swing`, accounts `broker-a`/`broker-b`, plus one NVDA BUY dated before NVDA's 2024-06-10 10:1 split (to exercise split handling). `examples/watchlist.csv`: `AMZN`, `GOOGL`. Verify: `.venv/Scripts/python -c "from pathlib import Path; from vibetrader.importers.manual_csv import ManualCsvImporter as M; print(len(M().read(Path('examples/trades.csv'))))"` prints the row count.

---

### Task 2: Ledger — splits, positions, cash

**Files:**
- Create: `vibetrader/ledger/__init__.py`, `vibetrader/ledger/positions.py`
- Test: `tests/test_positions.py`

**Interfaces:**
- Consumes: `Trade`, `Split`, `Position`, `LedgerError`, `Action` (Task 1)
- Produces:
  - `adjust_for_splits(trades: list[Trade], splits: list[Split]) -> list[Trade]` — for each split, trades of that ticker with `trade.date < split.date` get `shares * ratio`, `price / ratio`. Cash rows unchanged.
  - `positions_as_of(trades: list[Trade], as_of: date) -> dict[str, Position]` — only open positions (shares > 1e-9); trades with `date <= as_of`.
  - `realized_pnl_as_of(trades, as_of) -> dict[str, float]` — includes closed tickers.
  - `cash_as_of(trades: list[Trade], as_of: date) -> float`
  - `net_cash_flow_on(trades: list[Trade], day: date) -> float` — DEPOSIT minus WITHDRAW on exactly that day.

Rules: BUY adds `shares*price + fees` to cost; SELL realizes `shares*(price - avg_cost) - fees`, reduces cost by `shares*avg_cost`; selling more than held (tolerance 1e-9) → `LedgerError(row, "sell of N exceeds held M for TICKER")`. Cash: DEPOSIT +amount, WITHDRAW −amount, BUY −(shares·price+fees), SELL +(shares·price−fees). `strategies`: distinct strategy tags of the BUYs since the position was last opened, in first-seen order.

- [ ] **Step 1: Write failing tests** (helper `t(d, action, ticker=None, shares=None, price=None, amount=None, fees=0, strategy="")`):

```python
def test_average_cost_and_realized():
    tr = [t("2026-01-02","BUY","AAPL",10,100), t("2026-01-03","BUY","AAPL",10,120,fees=2),
          t("2026-01-04","SELL","AAPL",5,130,fees=1)]
    p = positions_as_of(tr, date(2026,1,4))["AAPL"]
    assert p.shares == 15 and p.avg_cost == pytest.approx(110.1)
    assert p.realized_pnl == pytest.approx(5*(130-110.1) - 1)

def test_as_of_excludes_later_trades(): ...  # as_of 2026-01-03 -> shares 20, realized 0
def test_close_and_reopen_resets_cost():
    # BUY 10@100, SELL 10@150, BUY 5@200 -> avg_cost 200, strategies only from new BUY
def test_closed_position_absent_but_realized_kept():
    # BUY 10@100, SELL 10@150 -> "AAPL" not in positions_as_of; realized_pnl_as_of(...)["AAPL"] == 500
def test_oversell_raises_with_row(): ...  # LedgerError.row == the SELL's row
def test_cash():
    # DEPOSIT 10000, BUY 10@100 fees 1, SELL 5@120 fees 1, WITHDRAW 500 -> 10000-1001+599-500 == 9098
def test_net_cash_flow_on(): ...  # DEPOSIT 1000 and WITHDRAW 200 same day -> 800; other day -> 0
def test_split_adjusts_earlier_trades_only():
    tr = [t("2024-06-03","BUY","NVDA",10,1200), t("2024-06-12","BUY","NVDA",10,125)]
    adj = adjust_for_splits(tr, [Split("NVDA", date(2024,6,10), 10.0)])
    assert (adj[0].shares, adj[0].price) == (100, 120) and adj[1] == tr[1]
def test_split_other_ticker_untouched(): ...
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_positions.py -v` → FAIL.
- [ ] **Step 3: Implement** per Interfaces (single pass over date-sorted trades; `dataclasses.replace` for split adjustment).
- [ ] **Step 4: Run** → PASS.

---

### Task 3: SQLite price store

**Files:**
- Create: `vibetrader/store/__init__.py`, `vibetrader/store/sqlite.py`
- Test: `tests/test_store.py`

**Interfaces:**
- Consumes: `Split` (Task 1)
- Produces `PriceStore(db_path: Path)` (creates file and tables on init):
  - `upsert_prices(ticker: str, bars: pd.DataFrame) -> int` — `bars` columns `date` (datetime.date), `open, high, low, close, volume`; replaces existing (ticker, date) rows; returns rows written.
  - `replace_prices(ticker: str, bars: pd.DataFrame) -> int` — deletes all rows for ticker, then inserts.
  - `get_prices(tickers: list[str] | None = None, start: date | None = None, end: date | None = None) -> pd.DataFrame` — columns `ticker, date, open, high, low, close, volume`, sorted by ticker, date; `date` as `datetime.date`.
  - `last_date(ticker: str) -> date | None`
  - `upsert_splits(splits: list[Split]) -> None`; `get_splits(ticker: str | None = None) -> list[Split]`
  - `log_fetch(ticker: str, ok: bool, message: str, at: datetime) -> None`
  - `fetch_status() -> pd.DataFrame` — one row per ticker seen in prices or fetch log: `ticker, last_date, last_fetch_at, ok, message` (latest log entry).

Schema: `prices(ticker TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, PRIMARY KEY(ticker,date))`, `splits(ticker TEXT, date TEXT, ratio REAL, PRIMARY KEY(ticker,date))`, `fetch_log(id INTEGER PRIMARY KEY, ticker TEXT, at TEXT, ok INTEGER, message TEXT)`. Dates stored ISO.

- [ ] **Step 1: Write failing tests** (all on `tmp_path / "m.db"`): `test_upsert_and_get_roundtrip`, `test_upsert_overwrites_same_date`, `test_replace_prices_removes_old_rows`, `test_get_prices_filters_tickers_and_dates`, `test_last_date_none_when_empty`, `test_splits_roundtrip_and_dedupe` (upserting same split twice → one), `test_fetch_status_latest_entry` (two log entries → status shows the later message and `ok`).
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_store.py -v` → FAIL.
- [ ] **Step 3: Implement** with stdlib `sqlite3` (one connection per call via a context manager, so Streamlit threads are safe).
- [ ] **Step 4: Run** → PASS.

---

### Task 4: Price providers and the update job

**Files:**
- Create: `vibetrader/market/__init__.py`, `vibetrader/market/provider.py`, `vibetrader/market/yahoo.py`, `vibetrader/update.py`
- Test: `tests/test_update.py`

**Interfaces:**
- Consumes: `PriceStore` (Task 3), `Split`, `Settings`, `BENCHMARKS`, `WATCHLIST_BACKFILL_DAYS`, `ManualCsvImporter`, `load_watchlist` (Task 1)
- Produces:
  - `class PriceProvider(Protocol)`: `daily_bars(ticker: str, start: date, end: date) -> pd.DataFrame` (store's `bars` format; `end` inclusive), `splits(ticker: str) -> list[Split]`. Raises any exception on failure.
  - `FakeProvider(bars: dict[str, pd.DataFrame], splits: dict[str, list[Split]] | None = None, fail: set[str] = frozenset())` — records calls in `.calls: list[tuple[str, date, date]]`; raises `RuntimeError` for tickers in `fail`. Lives in `provider.py` (used by tests and UI tests).
  - `YahooProvider()` — `yf.Ticker(t).history(start=start, end=end + 1 day, interval="1d", auto_adjust=False)`, lowercase columns, index → `date`; empty frame → raise `ValueError("no data for TICKER")`. `splits()` from `yf.Ticker(t).splits`.
  - `@dataclass UpdateResult(ticker: str, ok: bool, rows: int, message: str)`; `@dataclass UpdateReport(results: list[UpdateResult])` with property `failed -> list[UpdateResult]`.
  - `tickers_to_update(trades: list[Trade], watchlist: list[str], today: date) -> dict[str, date]` — ticker → backfill start: earliest trade date for traded tickers; `today - 365 days` for watchlist and benchmarks not traded; benchmarks start at the earliest of all starts.
  - `run_update(provider: PriceProvider, store: PriceStore, starts: dict[str, date], today: date, now: datetime) -> UpdateReport`
  - `main() -> None` — `python -m vibetrader.update`: builds `starts` from `Settings.from_env()`, runs with `YahooProvider`, prints one line per ticker and exits 1 if any failed.

`run_update` per ticker: fetch splits; if any split not already in store → upsert splits and `replace_prices` from `start` (message `"split detected, full refetch"`); else fetch from `last_date + 1 day` (or `start` if none); skip fetch if that is after `today` (ok, rows 0, message `"up to date"`). Exceptions are caught per ticker, logged via `log_fetch(ok=False)`, and the loop continues. Successful fetches are logged with `ok=True`.

- [ ] **Step 1: Write failing tests:**

```python
def test_first_run_backfills_from_start(tmp_path): ...  # calls == [("AAPL", start, today)], rows stored
def test_second_run_fetches_only_new_days(tmp_path): ...  # store has through 2026-01-05 -> call starts 2026-01-06
def test_up_to_date_skips_fetch(tmp_path): ...  # last_date == today -> no daily_bars call, message "up to date"
def test_new_split_triggers_full_refetch(tmp_path):
    # store has AAPL bars; provider now reports a split not in store
    # -> call starts at `start`, old rows replaced, result.message contains "split"
def test_failing_ticker_does_not_stop_others(tmp_path):
    rep = run_update(FakeProvider(bars, fail={"BADX"}), store, {"BADX": d, "AAPL": d}, today, now)
    assert [r.ticker for r in rep.failed] == ["BADX"] and store.last_date("AAPL") is not None
    assert store.fetch_status().set_index("ticker").loc["BADX", "ok"] == False
def test_tickers_to_update_starts(): ...  # traded -> first trade date; watchlist -> today-365; SPY -> min of all
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_update.py -v` → FAIL.
- [ ] **Step 3: Implement** `provider.py`, `yahoo.py`, `update.py` per Interfaces.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Manual smoke against Yahoo** (network): `set VIBETRADER_DATA_DIR=examples` equivalent in bash: `VIBETRADER_DATA_DIR=examples .venv/Scripts/python -m vibetrader.update` → one OK line per ticker (AAPL, MSFT, NVDA, AMZN, GOOGL, SPY, QQQ), NVDA reports the split; `examples/market.db` created. Delete `examples/market.db` afterwards (and add `examples/*.db` is already covered by `*.db` in `.gitignore`).

---

### Task 5: Analysis — account history, positions table, indicators

**Files:**
- Create: `vibetrader/analysis/__init__.py`, `vibetrader/analysis/snapshot.py`, `vibetrader/analysis/indicators.py`
- Test: `tests/test_snapshot.py`, `tests/test_indicators.py`

**Interfaces:**
- Consumes: ledger functions (Task 2), `get_prices` DataFrame format (Task 3). Trades passed in are already split-adjusted by the caller.
- Produces:
  - `close_on_or_before(prices: pd.DataFrame, ticker: str, day: date) -> tuple[float, date | None]` — `(nan, None)` if no close on/before `day`.
  - `account_history(trades: list[Trade], prices: pd.DataFrame, start: date, end: date) -> pd.DataFrame` — one row per date in `prices.date` within `[start, end]`, plus every trade date in range; columns `date, cash, market_value, total, net_cash_flow, day_change, day_change_pct, missing` where `missing` is a comma-joined string of held tickers with no close on/before that date (empty string if none). If `missing` is non-empty, `market_value`, `total`, `day_change`, `day_change_pct` are NaN. `day_change = total - prev_total - net_cash_flow`; `day_change_pct = day_change / prev_total`; first row NaN.
  - `positions_table(trades: list[Trade], prices: pd.DataFrame, as_of: date) -> pd.DataFrame` — columns `ticker, shares, avg_cost, close, price_date, stale, market_value, weight, unrealized_pnl, unrealized_pct, realized_pnl, prev_close, day_change_pct, day_pnl, strategies` (strategies comma-joined). `stale` = `price_date` older than the latest date in `prices` that is ≤ `as_of`. `weight` = market_value / (sum market_value + cash). `prev_close` = close on the price date before `price_date` for that ticker.
  - `benchmark_changes(prices: pd.DataFrame, tickers: Sequence[str], day: date) -> dict[str, float]` — day % change of close on/before `day` vs previous close; NaN if unavailable.
  - `indicators(closes: pd.Series) -> dict[str, float]` (series indexed by date, ascending) — keys `sma50, sma200, high_52w, low_52w, pct_from_high, pct_from_low`, computed on the last value; NaN when fewer than 50 / 200 / 1 observations respectively; 52-week window = last 252 rows.

- [ ] **Step 1: Write failing tests** (build a small `prices` DataFrame with helper `px({ticker: {date_str: close}})`):

```python
def test_account_value_and_day_change():
    # DEPOSIT 1000 on 01-02; BUY 10 AAPL @100 on 01-02; closes 01-02:100, 01-05:110
    h = account_history(tr, prices, date(2026,1,2), date(2026,1,5)).set_index("date")
    assert h.loc[date(2026,1,5), "total"] == pytest.approx(1100)
    assert h.loc[date(2026,1,5), "day_change"] == pytest.approx(100)
def test_cash_flow_excluded_from_day_change():
    # add DEPOSIT 500 on 01-05 -> total 1600, day_change still 100, net_cash_flow 500
def test_weekend_trade_and_date():
    # BUY dated Saturday 01-03 appears as a row; its market value uses Friday 01-02 close
def test_missing_price_flags_total():
    # hold BADX with no prices -> missing == "BADX", total is NaN
def test_positions_table_columns_and_values(): ...  # weight, unrealized_pnl, day_pnl = shares*(close-prev_close)
def test_positions_table_stale_flag(): ...  # MSFT last close 01-02, AAPL has 01-05, as_of 01-05 -> MSFT stale
def test_benchmark_changes(): ...  # SPY 100 -> 102 -> 0.02; unknown ticker -> nan
```

`tests/test_indicators.py`: `test_sma_and_52w` on 260 rising closes (1..260): `sma50 == mean(211..260)`, `high_52w == 260`, `low_52w == 9`, `pct_from_high == 0`; `test_short_history_gives_nan` (30 rows → sma50 NaN, high_52w defined).

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_snapshot.py tests/test_indicators.py -v` → FAIL.
- [ ] **Step 3: Implement** per Interfaces (pivot prices to a date×ticker close table, forward-fill per ticker for on-or-before lookup).
- [ ] **Step 4: Run** → PASS.

---

### Task 6: Service facade

**Files:**
- Create: `vibetrader/services.py`
- Test: `tests/test_services.py`

**Interfaces:**
- Consumes: everything above.
- Produces `Service(settings: Settings, provider: PriceProvider | None = None, today: Callable[[], date] = date.today)`. Each call reloads the CSVs (they are small, and edits show up on refresh). Ledger problems raise `LedgerError`.
  - `trading_days() -> list[date]` — dates present in stored prices for `BENCHMARKS[0]`, ascending (fallback: all stored dates).
  - `latest_day() -> date | None` — last of `trading_days()`.
  - `daily_review(day: date) -> DailyReview` where `@dataclass DailyReview(day: date, account: dict | None, trades: pd.DataFrame, positions: pd.DataFrame, benchmarks: dict[str, float], warnings: list[str])` — `account` is that day's `account_history` row as a dict (None if no history); `trades` = trades dated `day` (columns `date, action, ticker, shares, price, amount, fees, strategy, account, note`); `positions` = `positions_table` sorted by `day_pnl` descending (NaN last); `warnings` lists missing/stale tickers in plain words, e.g. `"No price for BADX on or before 2026-01-05"`, `"MSFT price is from 2026-01-02"`.
  - `account_history(start: date | None = None, end: date | None = None) -> pd.DataFrame` — defaults: first trade date → `latest_day()`.
  - `holdings(as_of: date | None = None) -> pd.DataFrame` — `positions_table` plus `indicators` columns per ticker.
  - `allocation(by: Literal["ticker", "strategy"]) -> pd.DataFrame` — columns `label, market_value, weight`, including a `Cash` row; for `strategy`, a position with several tags is assigned to its first tag.
  - `position_detail(ticker: str) -> tuple[pd.DataFrame, pd.DataFrame]` — (prices for ticker with `sma50`, `sma200` columns, that ticker's trades in original (unadjusted) form).
  - `trades(start: date | None = None, end: date | None = None, ticker: str | None = None, strategy: str | None = None, account: str | None = None) -> pd.DataFrame`
  - `watchlist_table(as_of: date | None = None) -> pd.DataFrame` — watchlist tickers with `close, day_change_pct` and indicator columns.
  - `data_status() -> pd.DataFrame` — `store.fetch_status()` plus a `stale` column (last_date < latest_day()).
  - `run_update() -> UpdateReport` — uses `provider or YahooProvider()`.

Split adjustment happens once in a private `_trades()` helper: `adjust_for_splits(importer.read(...), store.get_splits())`.

- [ ] **Step 1: Write failing tests** using a `tmp_path` data dir with a small trades.csv/watchlist.csv and a `FakeProvider`; first call `svc.run_update()`:
  - `test_daily_review_end_to_end` — account total, one trade listed for that day, positions sorted by day_pnl, benchmarks has SPY and QQQ.
  - `test_daily_review_warns_on_missing_price` — fake provider fails for one held ticker → warning mentions it, `account["total"]` is NaN.
  - `test_split_applied_through_service` — trade before a fake split shows `shares × ratio` in `holdings()`, while `position_detail()` trades show the original shares.
  - `test_allocation_includes_cash_and_sums_to_one`
  - `test_trades_filters` — by strategy and by account.
  - `test_ledger_error_propagates` — oversell CSV → `LedgerError`.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_services.py -v` → FAIL.
- [ ] **Step 3: Implement** `services.py`.
- [ ] **Step 4: Run full suite** `.venv/Scripts/python -m pytest -q` → all PASS.

---

### Task 7: Charts and Streamlit UI

**Files:**
- Create: `vibetrader/charts.py`, `ui/streamlit_app.py`, `ui/common.py`, `ui/pages/daily.py`, `ui/pages/holdings.py`, `ui/pages/position.py`, `ui/pages/trades.py`, `ui/pages/status.py`, `README.md`
- Modify: `CLAUDE.md` (Commands and Architecture sections)
- Test: `tests/test_charts.py`, `tests/test_ui.py`

**Interfaces:**
- Consumes: `Service` (Task 6).
- Produces:
  - `charts.account_chart(history: pd.DataFrame, benchmarks: pd.DataFrame) -> go.Figure` — account total vs benchmark closes, all rebased to 100 at the first common date.
  - `charts.allocation_chart(alloc: pd.DataFrame) -> go.Figure` — horizontal bar of `weight` by `label`.
  - `charts.price_chart(prices: pd.DataFrame, trades: pd.DataFrame) -> go.Figure` — close line, sma50/sma200 lines, BUY markers (triangle-up) and SELL markers (triangle-down) at trade date/price.
  - `ui/common.py`: `get_service() -> Service` (cached with `st.cache_resource`; reads `Settings.from_env()`), `guard(fn)` — runs fn, shows `st.error(str(e))` for `LedgerError` and stops the page.

Pages (all built from `Service` calls only):
1. **Daily review** — date picker limited to `trading_days()` (default `latest_day()`); metrics row: total, day change $/%, SPY/QQQ day %; `warnings` as `st.warning`; trades of the day; positions table sorted by day P&L.
2. **Holdings** — `holdings()` table; ticker/strategy toggle → `allocation_chart`; `watchlist_table()` below.
3. **Position** — ticker select (held + watchlist + traded) → `price_chart` and that ticker's trades.
4. **Trades** — filters (date range, ticker, strategy, account) → `trades(...)`.
5. **Data status** — `data_status()` table with stale rows highlighted; "Update prices" button → `run_update()`, shows each failure.

Empty store (first run) on every page: an `st.info` telling the user to open Data status and press Update, not an exception.

- [ ] **Step 1: Write failing tests:**
  - `tests/test_charts.py`: `test_price_chart_has_trade_markers` (2 trades → a BUY and a SELL marker trace), `test_account_chart_rebased_to_100` (first y of each trace == 100).
  - `tests/test_ui.py` with `streamlit.testing.v1.AppTest`: set `VIBETRADER_DATA_DIR` to a `tmp_path` populated via `Service(..., provider=FakeProvider(...)).run_update()`; for each page file, `AppTest.from_file(path).run(timeout=30)` → `not at.exception`. Plus `test_pages_with_empty_store_show_info` (no market.db → `at.info` non-empty, no exception) and `test_ledger_error_shown` (oversell CSV → `at.error` non-empty).
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_charts.py tests/test_ui.py -v` → FAIL.
- [ ] **Step 3: Implement** `charts.py`, `ui/common.py`, the pages, and `ui/streamlit_app.py` using `st.navigation([st.Page(...), ...])`. `ui/` must put the repo root on `sys.path` only via the editable install (no path hacks).
- [ ] **Step 4: Run full suite** `.venv/Scripts/python -m pytest -q` and `.venv/Scripts/python -m ruff check .` → all PASS, no lint errors.
- [ ] **Step 5: Run the app on example data:** `VIBETRADER_DATA_DIR=examples .venv/Scripts/python -m streamlit run ui/streamlit_app.py` → open http://localhost:8501, press Update on Data status, then check each page renders with numbers and NVDA's pre-split buy is shown adjusted in Holdings. Delete `examples/market.db` afterwards.
- [ ] **Step 6: Docs.** `README.md`: setup, the trades.csv columns table (copy from spec), daily routine (`python -m vibetrader.update` or the button, then `streamlit run`). Update `CLAUDE.md`: Commands (setup, run app, run update, full tests, single test e.g. `.venv/Scripts/python -m pytest tests/test_positions.py::test_cash -v`, ruff), and an Architecture paragraph stating the layering rule and that `services.py` is the seam for the future FastAPI move.
