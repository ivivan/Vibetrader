# Vibetrader

Personal end-of-day review for US stock trading. After the close: fetch daily prices (Yahoo Finance, free),
combine them with your hand-kept trade log, and browse the result in a local web app.

## Setup (Windows)

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
```

## Your data

Put your files in `data/` (ignored by git; override with the `VIBETRADER_DATA_DIR` environment variable).
`examples/` holds a filled-in sample of both files.

`data/holdings.csv`, one row per stock you hold now (totals to date, not individual trades), plus a cash row:

| column | notes |
|---|---|
| ticker | `CASH` for the cash row |
| shares | number of shares; for `CASH`, the cash amount |
| avg_cost | average cost per share, fees included, as your broker shows it; empty for `CASH` |
| sector | industry label for the 按行业 allocation (Claude keeps these) |
| account | optional, broker/account name; the same stock in two accounts can be two rows |
| updated | when you last changed the row (YYYY-MM-DD or M/D/YYYY); later stock splits are applied for you |
| note | optional free text |

When you buy or sell, just edit the row (new share count and the broker's new average cost) and the cash row.
Each price update also saves the day's account value, so the account chart builds up from the first day on.

`data/watchlist.csv`: `ticker,note` for stocks you watch but don't hold. SPY and QQQ are always tracked.

### SEC filings (optional)

SEC requires a contact on every request. Copy `examples/settings.toml` to `data/settings.toml` and put your
name and email in `[sec] contact`. It is sent only to sec.gov. Without it, filings are skipped (Data status
says so); prices and earnings dates still update.

## Valuations

Each stock you value has a folder `research/<TICKER>/` with `valuation.yaml` (bear/base/bull inputs, price
bands, watch list; see `research/RKLB/valuation.yaml`), `changelog.md` and `reports/`. The app's **个股** page (估值 tab)
recomputes it against the latest close; from the command line:

```bash
.venv/Scripts/python -m vibetrader.valuation            # list stocks with a valuation file
.venv/Scripts/python -m vibetrader.valuation RKLB       # print the report
.venv/Scripts/python -m vibetrader.valuation RKLB --price 80 --write   # what-if price; saved as <date>-whatif-80.md
```

To bring a valuation up to date (usually in a Claude Code session using the `scenario-valuation` skill):

```bash
.venv/Scripts/python -m vibetrader.valuation RKLB --changes                 # what changed since the file's date
.venv/Scripts/python -m vibetrader.valuation RKLB --read-filing <number>    # save a filing's text (needs the SEC contact)
.venv/Scripts/python -m vibetrader.valuation RKLB --file research/RKLB/proposals/<date>-valuation.yaml  # recompute a proposal
```

Proposals are written to `research/<TICKER>/proposals/`; nothing in `valuation.yaml` changes until you approve.

Numbers may be written as `2.2B`, `750M`, `25%`. Stocks with a valuation file get prices on **更新价格**,
and, once the SEC contact is set, the latest reported facts from their filings (cash, debt, shares, revenue).
The 检验 tab compares each scenario with them ("base needs revenue to grow 82% a year"); `--facts` prints them.

## Daily routine

```bash
.venv/Scripts/python -m vibetrader.update        # prices, earnings dates, SEC filings (or the button on 数据状态)
.venv/Scripts/python -m streamlit run ui/streamlit_app.py
```

Run from the repo root so `.streamlit/config.toml` applies (app stays on localhost, no usage statistics).
The app opens on **总览** (every stock: holdings by weight, then watched or valued stocks, with the valuation band
and weighted value). Click a row for its **个股** page: tabs 概况 (position, chart), 估值, 检验 (reality
and cash-flow checks, inputs vs latest filings) and 消息与财报 (changes since the valuation, earnings, filings, SEC
facts). Other pages: 每日复盘, 数据状态. Add a stock by putting it in `holdings.csv`, `watchlist.csv` or
`research/<TICKER>/` and refreshing.
Try it on the sample data with `VIBETRADER_DATA_DIR=examples`.
