# Order Levels (挂单参考) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A 挂单参考 table on the stock page (buy / sell) listing reference price levels with 1- and 5-day historical fill rates; the K-line moves into a collapsed section.

**Architecture:** Pure functions in `analysis/levels.py` over the bars `Service.position_detail` already returns (with
technicals); `Service.order_levels` adds the valuation bands and the earnings note; the page renders it.

**Tech Stack:** Python 3.12, pandas, Streamlit (`AppTest`).

**Spec:** `docs/superpowers/specs/2026-12-18-order-levels-design.md`

## Global Constraints

- Reference only: no single suggested price; never changes valuation, red lines or 建议; no settings.
- Only stored daily bars; no network. UI text Chinese; `ui/` imports only `vibetrader.services`, `charts`, `models`.
- Fill rate: last 250 trading days, base = that day's close, same % distance; hit if the min low (buy) / max high (sell)
  of the next 1 or 5 trading days reaches it; fewer than 60 samples → None (shown —).
- Levels only on the correct side of the close; merge levels within 0.3% (sources joined with “、”); nearest first; max 8.
- Earnings within 7 calendar days → note row text: `财报前后价格可能跳空，挂单可能以远离预期的价格成交或完全错过`.

## Review Focus

1. A stock with under 60 days of history → fill rates —, table still shows levels.
2. NaN moving averages / ATR (young stock) → those levels left out, no crash.
3. No valuation file or a broken one → band levels left out, other levels shown.
4. A level exactly equal to the close → left out (not on either side).
5. A split-adjusted history with a zero or missing low → the day is skipped from the sample, never counted as a fill.

---

### Task 1: `analysis/levels.py`

**Files:** Create `vibetrader/analysis/levels.py`; Modify `vibetrader/models.py`; Test `tests/test_levels.py`

**Interfaces:**
- Produces: `OrderLevel(price: float, sources: tuple[str, ...], distance: float, fill_1d: float | None, fill_5d: float | None)`
  (models; `distance` signed fraction, e.g. -0.042); `fill_rate(bars, distance, side, horizon, lookback=250, min_samples=60) -> float | None`;
  `order_levels(bars: pd.DataFrame, side: str, bands: list[tuple[str, float]]) -> list[OrderLevel]` where `bands` are
  named band edges (`("基准区间上沿", 58.0)`), `side` ∈ {"buy","sell"}; sources in Chinese: `20 日最低`, `60 日最低`,
  `20 日最高`, `60 日最高`, `现价 − 1 个平常日波动`, `现价 − 2 个平常日波动` (sell: `+`), `20 日均线`, `50 日均线`, `200 日均线`.

- [ ] **Step 1:** Failing tests: `test_fill_rate_by_hand` (6-bar frame, hand-computed 1-day and 5-day buy and sell rates with
  `min_samples=1`); `test_fill_rate_too_few_samples` (→ None); `test_fill_rate_skips_bad_lows` (Review Focus 5);
  `test_buy_levels_below_close_sorted_and_merged` (levels within 0.3% merge, nearest first, ≤ 8);
  `test_sell_levels_above_close`; `test_nan_indicators_left_out` (Review Focus 2); `test_level_equal_to_close_left_out` (4).
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_levels.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. `bars` has `date, high, low, close, atr14, sma50, sma200` (from `add_technicals`); compute the
  20-day average and 20/60-day highs/lows here from the last rows (including the latest day).
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: order levels with historical fill rates`.

### Task 2: Service and page

**Files:** Modify `vibetrader/services.py`, `vibetrader/models.py`, `ui/views/stock.py`, `CLAUDE.md`, `docs/roadmap.md`;
Test `tests/test_services.py`, `tests/test_ui.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `OrderLevelsView(ticker: str, side: str, close: float | None, date: date | None, levels: list[OrderLevel],
  earnings_note: str | None, reason: str | None)`; `Service.order_levels(ticker: str, side: str = "buy") -> OrderLevelsView`
  (band edges from the valuation file's bands: each band's `low` → `<label>下沿`, `high` → `<label>上沿`; unusable file → none).

- [ ] **Step 1:** Failing tests: `test_order_levels_view` (service with valuation → band edge level present, sorted, side
  respected); `test_order_levels_without_valuation` (Review Focus 3); `test_order_levels_earnings_note`;
  UI `test_stock_page_shows_order_levels` (texts `挂单参考`, `1 天内成交率`, `不是建议价`; K-line inside an expander
  labelled `K 线与指标`).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; on 概况 put the price metrics, then 挂单参考 (radio 买入/卖出, table 价位 / 来源 / 离现价 /
  1 天内成交率 / 5 天内成交率, note line, caption `这些是参考价位，不是建议价；成交率是过去一年的统计，不保证将来。`),
  then `st.expander("K 线与指标", expanded=False)` holding the existing range radio, toggles and chart.
- [ ] **Step 4:** Run full suite `-W error::RuntimeWarning` and ruff. Expected: all pass.
- [ ] **Step 5:** Commit `feat: 挂单参考 on the stock page; K-line folded; docs`.
