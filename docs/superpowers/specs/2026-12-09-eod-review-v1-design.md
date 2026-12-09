# Vibetrader v1: End-of-Day Review — Design

Date: 2026-12-09
Status: draft for owner approval

## Intent

A personal tool for the owner's US stock trading. After the US market closes, the owner wants to look back on
the day: what they did, what changed in the account, which strategies they followed, how healthy the holdings
are, what the risks are, and which stocks deserve attention. Those are many reviews; v1 lays the foundation:
**get the data collected, stored and displayed clearly in a local web page**, so later analysis has something
solid to build on.

## Goals (v1)

- Record trades and cash movements in a hand-filled CSV, including a strategy tag per trade.
- Derive holdings, cost basis, cash and account value from that CSV.
- Fetch daily (end-of-day) prices from Yahoo Finance for held tickers, a watchlist and benchmarks; store them
  locally so history survives Yahoo outages.
- A local web UI to browse: a daily review, holdings, a single position's history, and the trade log.

## Non-goals (v1)

- Real-time or intraday data. Paid data sources.
- Broker import (placeholder interface only).
- Strategy performance analysis, risk scoring, "what to focus on" recommendations (later phases, built on v1 data).
- Dividends, options, short selling, non-USD assets.
- Automatic scheduling (the update is run by hand for now).
- Multi-user, auth, deployment.

## Anti-goals

- Numbers that look right but are wrong (for example P&L broken by a stock split). Wrong figures are worse than
  missing ones: when data is missing or stale, the UI says so.
- Analysis logic tangled into the UI, which would make the planned move to FastAPI expensive.

## Constraints

- Free data only. Yahoo via `yfinance` is unofficial and may rate-limit or break; all fetching goes through one
  replaceable provider interface.
- Holdings and trades are personal: they stay on the local machine; only ticker symbols go to Yahoo.
- Windows 11, Python 3.12. No git yet (owner will init later).

## Approaches considered

| Option | Trade-off |
|---|---|
| **Streamlit** (chosen for now) | Pure Python, fastest to iterate; limited layout control. |
| FastAPI + HTML/JS (planned end state) | Full control, real app; roughly double the code per screen. |
| Static HTML report per day | No server; no interactivity. |

Owner's decision: **start with Streamlit, move to FastAPI later**, provided the move stays cheap. That
requirement drives the architecture below.

## Architecture

```
vibetrader/
  config.py            paths, benchmark list
  models.py            plain dataclasses (Trade, Position, ...)
  ledger/              read + validate trades CSV; derive positions, cash, realized P&L
  importers/           BrokerImporter interface (placeholder) + the manual CSV importer
  market/              PriceProvider interface + YahooProvider
  store/               SQLite: prices, splits, fetch log
  analysis/            daily snapshot, position metrics (pure functions over DataFrames)
  services.py          the API the UI calls; returns DataFrames / dataclasses
  update.py            `python -m vibetrader.update` — fetch & store latest data
ui/
  streamlit_app.py     + pages/  — display only
tests/
```

Layering rule: `ui/` may import only `services.py`. Nothing under `vibetrader/` imports Streamlit. Charts are
built as Plotly figures in a small helper, since Plotly also renders in plain HTML/JS. Moving to FastAPI then
means: expose `services.py` functions as JSON endpoints and rewrite the pages; the core is untouched.

### Data files (in `data/`, kept out of git)

`trades.csv`, one row per event:

| column | notes |
|---|---|
| date | YYYY-MM-DD (trade date) |
| action | BUY, SELL, DEPOSIT, WITHDRAW |
| ticker | empty for cash rows |
| shares | positive number; empty for cash rows |
| price | per share, USD; empty for cash rows |
| amount | cash rows only, USD |
| fees | optional, USD |
| strategy | free text tag, e.g. `swing`, `long-term`, `earnings` |
| account | optional, broker/account name (owner uses several brokers) |
| note | optional free text |

Opening positions are entered as BUY rows (on the real date, or one start date if history is unknown).
`watchlist.csv`: `ticker,note` for stocks not held but being watched. A filled-in example of both lives in
`examples/`.

Validation on load: unknown action, missing fields, selling more than held → a clear error naming the row; the
UI shows it instead of partial numbers.

### Market data

- Fetch daily OHLCV and split history per ticker, for holdings ∪ watchlist ∪ benchmarks (default SPY, QQQ).
  Yahoo's `Close` is split-adjusted (not dividend-adjusted); that is what we store.
- Backfill from the earliest trade date (or 1 year for watchlist-only tickers); afterwards fetch only missing
  days. When a split appears that the store has not seen, that ticker's full history is re-fetched so stored
  prices stay on one split basis.
- Splits: trade share counts and prices dated before a split are adjusted at calculation time, putting trades
  on the same basis as the stored prices, so P&L stays correct.
- Each fetch is logged; the UI shows the latest available date per ticker and flags stale ones.

### Calculations (v1)

- Positions on any date: shares, average cost (split-adjusted), market value, weight of account, unrealized P&L,
  realized P&L to date (average-cost method).
- Account value per day = cash + market value; daily change in $ and %; compared with SPY/QQQ.
- Per-position daily: close, day change %, plus simple context: 50- and 200-day moving average, distance from
  52-week high/low.

### Pages (v1)

1. **Daily review** — date picker (defaults to last trading day): account value and day change vs benchmarks;
   trades made that day with their strategy; positions sorted by contribution to the day's P&L.
2. **Holdings** — table of current positions with the metrics above; allocation chart by ticker and by
   strategy.
3. **Position** — price chart with buy/sell markers and moving averages; that ticker's trades.
4. **Trades** — full ledger, filterable by date range, ticker, strategy, account.
5. **Data status** — last update per ticker, errors, button to run the update.

## Tooling (builder's call, stated here)

- `venv` + `pip` with `pyproject.toml` (uv not installed); deps: pandas, yfinance, streamlit, plotly.
- pytest for the ledger and analysis (the correctness-critical parts); ruff for lint/format.
- Tests never hit Yahoo: the provider is faked.

## Left to the builder

Exact SQLite schema, page layout details, chart styling, how the update button reports progress.

## Later phases (not v1)

Broker CSV importers per broker; strategy performance review; risk view (concentration, drawdown, volatility,
correlation); focus list (signals across holdings and watchlist); scheduled daily update; FastAPI migration.
