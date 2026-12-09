# Candlestick Charts and Technical Indicators Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Candlestick + volume/RSI/MACD chart on the Position page and indicator columns on Holdings/Watchlist.

**Architecture:** Pure indicator functions in `vibetrader/analysis/technicals.py`; `Service` attaches them to
`position_detail`, `holdings`, `watchlist_table`; `charts.candlestick_chart` renders; pages display.

**Tech Stack:** pandas, Plotly (`make_subplots`), Streamlit.

**Spec:** `docs/superpowers/specs/2026-12-09-technicals-design.md`

## Global Constraints

- No new dependencies. `ui/` calls only `Service`/`charts`. Tests offline.
- Not a git repo yet: no commit steps.

## Review Focus

1. Short history (new IPO, < 26 rows): indicators NaN, no crash, flags shown as unknown (Task 1 `test_short_history_nan`).
2. Flat prices (zero losses or zero range): RSI 100/0/NaN handled, ATR 0 not divide-by-zero (Task 1 `test_rsi_all_gains_is_100`, `test_flat_series`).
3. Range button narrower than data / ticker with no trades: chart still renders (Task 3 UI test).

---

### Task 1: Indicator functions

**Files:** Create `vibetrader/analysis/technicals.py`; Test `tests/test_technicals.py`

**Produces:**
- `rsi(close: pd.Series, n: int = 14) -> pd.Series`
- `macd(close: pd.Series, fast=12, slow=26, signal=9) -> pd.DataFrame` columns `macd, macd_signal, macd_hist`
- `bollinger(close: pd.Series, n=20, k=2.0) -> pd.DataFrame` columns `bb_mid, bb_upper, bb_lower`
- `atr(high, low, close: pd.Series, n=14) -> pd.Series`
- `add_technicals(bars: pd.DataFrame) -> pd.DataFrame` — input store-format rows for one ticker (date-sorted);
  adds `sma50, sma200, bb_*, rsi14, macd*, atr14, vol_avg20`.
- `latest_signals(bars_with_technicals: pd.DataFrame) -> dict` keys `rsi14, above_sma50, above_sma200,
  macd_above_signal, atr_pct, volume_ratio` (booleans are `None` when the indicator is NaN).

Tests: StockCharts RSI reference (closes 44.34 … 46.28 → 70.53, then 66.32); all-gains RSI = 100;
MACD hist = macd − signal and constant series → 0; Bollinger constant → bands equal mid, and population std;
ATR constant range 2 → 2; flat series → atr_pct 0, no exception; short history → NaN and `None` flags.

### Task 2: Service wiring

**Files:** Modify `vibetrader/services.py`; Test `tests/test_services.py`

`position_detail` returns `add_technicals` output. `holdings()` and `watchlist_table()` gain the
`latest_signals` columns (computed on prices up to `as_of`).

### Task 3: Chart and pages

**Files:** Modify `vibetrader/charts.py`, `ui/pages/position.py`, `ui/pages/holdings.py`; Tests `tests/test_charts.py`, `tests/test_ui.py`

`candlestick_chart(bars: pd.DataFrame, trades: pd.DataFrame, *, show_ma: bool = True, show_bb: bool = False) -> go.Figure`
— 4 rows (price 0.52, volume 0.14, RSI 0.14, MACD 0.20), shared x, weekend rangebreaks, buy/sell markers named
"Buy"/"Sell". Replaces `price_chart`. Position page: range radio (3M/6M/1Y/All, default 1Y) slicing after
indicators; overlay toggles. Holdings/watchlist tables: new columns with formats.
