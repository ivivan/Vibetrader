# Earnings dates and SEC filings — Design

Date: 2026-12-09. Status: approved by owner. Step 2 of the data roadmap.

## Intent

Answer "what events could hit my stocks soon, and what did these companies just announce?" for holdings and
watchlist (≤ 50 tickers).

## Goals

- **Earnings** (Yahoo via `yfinance.get_earnings_dates`): next date with time of day (before open / after
  close) and EPS estimate; past quarters with reported EPS and surprise %.
- **SEC filings** (EDGAR submissions API): 10-K, 10-Q, 8-K (with item codes in plain words), Form 4,
  Schedule 13D/13G, and their amendments, filed in the last 365 days, with links.
- Fetched during the price update, stored in SQLite.
- Daily review: upcoming earnings for holdings in the next 14 days; filings since the previous close.
- Holdings/watchlist: next earnings date and days until it.
- Position page: earnings dates marked on the chart; that company's earnings history and filings below.

## Non-goals

Reading filing contents (summaries, insider amounts). Funds (SPY, QQQ) have no company events: skipped.

## Constraints

- SEC requires a contact in the User-Agent. The owner puts it in `data/settings.toml` (git-ignored):
  `[sec] contact = "Name email@domain"`. Missing or placeholder → filings skipped and Data status says how
  to fix it. The contact is sent only to sec.gov.
- SEC fair use: ≤ 10 requests/second; we pace requests and fetch one ticker map per update.
- Event fetch failures never block the price update; each is reported per ticker.

## Approach

`market/events.py`: `YahooEarnings`, `SecFilings` (stdlib `urllib`), pure parsers tested on fixtures, and
a `FakeEvents` for tests. Store gets `earnings` (replaced per ticker each update, since dates move) and
`filings` (upserted by accession number) tables. `Service` exposes the views; layering unchanged.
