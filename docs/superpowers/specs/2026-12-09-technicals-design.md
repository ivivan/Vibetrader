# Candlestick charts and technical indicators — Design

Date: 2026-12-09. Status: approved by owner. Builds on `2026-12-09-eod-review-v1-design.md`.

## Intent

Step 1 of the agreed data roadmap (then: earnings dates + SEC filings, news, fundamentals). Help the owner
judge the health of each holding/watchlist ticker (≤ 50 tickers) from data already stored: daily OHLCV.

## Goals

- Position page: candlestick chart with volume, RSI and MACD panels sharing the date axis; 50/200-day
  averages (on by default) and Bollinger bands (off by default) as overlays; buy/sell markers; range buttons
  3M / 6M / 1Y / All.
- Holdings and watchlist tables gain: RSI(14), above 50-day avg, above 200-day avg, MACD above signal,
  ATR % (ATR(14) / close), volume ÷ 20-day average volume.

## Non-goals

Buy/sell signals, alerts, health scores (later, with the risk view). Intraday data. New data sources.
Batch downloading (not needed at ≤ 50 tickers).

## Approach

Indicators computed locally with pandas in `vibetrader/analysis/technicals.py`; no TA library (poorly
maintained, and each indicator is a few lines verified by tests). Standard definitions:

- RSI(14): Wilder smoothing, seeded with the simple average of the first 14 changes.
- MACD(12, 26, 9): EMAs with `adjust=False`; histogram = MACD − signal.
- Bollinger(20, 2): 20-day SMA ± 2 population standard deviations.
- ATR(14): Wilder smoothing of true range, seeded with the simple average of the first 14 true ranges.

Indicators are computed on full stored history, then the chart range is applied, so a 3M view has warmed-up
values. Layering unchanged: pages call `Service`; charts are Plotly (`charts.candlestick_chart` replaces
`price_chart`).
