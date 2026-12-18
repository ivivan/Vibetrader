# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Vibetrader is a personal (single-user) toolkit for the owner's US stock trading. v1 is an end-of-day review:
daily Yahoo prices + a hand-kept holdings snapshot (`holdings.csv`) → a local Streamlit app. Scope is expected to grow (strategy review,
risk view, focus list, broker CSV import, FastAPI UI). Design and plan: `docs/superpowers/specs/`,
`docs/superpowers/plans/`. What comes next (steps 2–4, deferred issues): `docs/roadmap.md`. Not yet a git repo (owner will init later).

## Commands (Windows, Python 3.12, run from repo root)

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -e ".[dev]"   # setup
.venv/Scripts/python -m pytest -q                                          # all tests
.venv/Scripts/python -m pytest tests/test_positions.py::test_cash -v       # single test
.venv/Scripts/python -m ruff check . && .venv/Scripts/python -m ruff format .
.venv/Scripts/python -m vibetrader.update                                  # fetch prices (network)
.venv/Scripts/python -m streamlit run ui/streamlit_app.py                  # web app
.venv/Scripts/python -m vibetrader.valuation RKLB [--price 80] [--write]  # recompute a valuation
```

`VIBETRADER_DATA_DIR` picks the data folder (default `data/`, git-ignored); `examples/` holds sample data.
`VIBETRADER_RESEARCH_DIR` picks the research folder (default `research/`, tracked: valuation files and reports).
Run Streamlit from the repo root so `.streamlit/config.toml` applies (localhost only, no telemetry).

## Architecture

Data flows: `holdings.csv` → `ledger/holdings.py` (`read_holdings` → `Book`: one merged row per stock + cash;
`positions_frame`, `account_value`) and `update.py` + `market/` (Yahoo → `store/sqlite.py`) → `analysis/` (pure
functions over pandas frames) → `services.py` → `ui/`. Design: `docs/superpowers/specs/2026-12-16-holdings-snapshot-design.md`.

- **holdings.csv** (`ticker,shares,avg_cost,sector,account,updated,note`): what is held now, no trade log. avg_cost
  includes fees (broker's figure). The `CASH` row puts the amount in `shares`. Same ticker in two accounts → merged
  (weighted cost). Dates `YYYY-MM-DD` or `M/D/YYYY` (Excel). `sector` holds Chinese industry labels kept by Claude
  (the 按行业 allocation). The old trade ledger (`importers/manual_csv.py`, `ledger/positions.py`, `snapshot`'s
  trade functions) is kept, with its tests, but the app doesn't use it.

- **Layering rule:** `ui/` imports only `vibetrader.services`, `vibetrader.charts` and `vibetrader.models`;
  nothing in `vibetrader/` imports Streamlit. `services.Service` is the seam for the planned FastAPI move —
  keep logic out of pages. Charts are Plotly figures (`vibetrader/charts.py`) for the same reason.
- **Split handling:** Yahoo's `close` is split-adjusted (not dividend-adjusted). Holdings are stored as the broker
  shows them on `updated`; `adjust_holdings_for_splits` (inside `Service._book()`) applies splits after that date.
  When `update.py` sees a split not yet in the store, it re-fetches that ticker's full history.
- **Missing data is explicit:** a held ticker with no price makes account totals NaN with a `missing` column /
  warning; never substitute 0.
- **Day change** assumes today's holdings were also held at the previous market close: per position
  `day_pnl = shares × (close − previous close)`, summed for the account. There is no deposit adjustment: deposits are
  not recorded.
- **Account history** = `account_snapshots` table: each price update stores the latest market day's total, cash and
  invested (`update.record_account_snapshot`; that day's row is replaced on re-run; skipped while a held price is
  missing). 每日复盘's chart shows once there are 2 snapshots. Its day picker (`Service.review_days`) starts at the
  file's newest `updated` date (cash row included): earlier days would value today's holdings at old prices.
- **Update job** (`update._update_one`): first download or a newly seen split → full replace of that ticker's
  prices with splits recorded in the same transaction (`PriceStore.replace_history`); otherwise re-fetch from
  the last stored day (corrects bars saved mid-session) and backfill if an older trade moved the start earlier.
  An empty incremental fetch (weekend/pre-market) is "up to date", not a failure.
- **Technical indicators** (`analysis/technicals.py`): computed locally from stored OHLCV, no TA library.
  Wilder RSI/ATR seeded with a simple average; MACD EMAs `adjust=False` with `min_periods=slow`; Bollinger uses
  population std. Values are NaN (flags `None`) until enough history exists. Every ticker gets at least
  `config.HISTORY_DAYS` (400) of history so recently bought stocks still have a 200-day average.
- **Company events** (`market/events.py`): earnings from `yfinance.get_earnings_dates` (time of day kept:
  before open / after close), SEC filings from EDGAR submissions API via stdlib `urllib`. SEC needs a contact
  in the User-Agent, read from `data/settings.toml` (`[sec] contact`, git-ignored; never hard-code or log it).
  Missing contact → filings skipped with a "SEC filings" setup row in the fetch log. Funds/non-filers are not
  failures (`NotAFiler`). Event fetch results are logged as `"<T> earnings"` / `"<T> filings"`;
  `Service.data_status()` tags rows with `kind` and only price rows can be stale. Benchmarks get no events.
  Tests pass `events=(FakeEvents(...), FakeEvents(...) | None)` to `Service` so nothing hits the network.
- **Don't cache `Service` (or anything holding `vibetrader` objects) with `st.cache_resource`:** Streamlit
  reloads edited modules on the next rerun, but a cached instance keeps running the old code (this caused
  stale-code errors twice). `ui.common.get_service()` builds a fresh one per run. Even uncached, edits under `vibetrader/` (outside the app's
  `ui/` folder) are not always reloaded by a running server: restart Streamlit after changing engine code.
- **Pages (stock-centred, design `docs/superpowers/specs/2026-12-16-stock-centred-ui-design.md`):** 总览
  (`views/overview.py`, default; `Service.overview()`: holdings by weight + watched/valued stocks, band and weighted
  value; a row click opens the stock page), 个股 (`views/stock.py`, ticker in `?t=`; tabs 概况 / 估值 / 检验 /
  消息与财报; `Service.universe()` lists every ticker, `Service.facts()` works without a valuation file), 风险 (`views/risk.py`), 每日复盘,
  数据状态. New per-stock features get their own tab, not more sections in 估值. UI text is Chinese
  (labels via `column_config`; service frames keep English column names); error details may stay English.
- `ui/` is an installed package (`ui.common`) so pages work both under `st.navigation` and `AppTest`.
  Page scripts live in `ui/views/`, never `ui/pages/`: a `pages/` folder beside the entry script switches Streamlit
  to legacy multipage mode, so `streamlit_app.py` (st.navigation, wide layout) never runs (`test_no_legacy_pages_folder`).
- **Valuation** (`vibetrader/valuation/`, design `docs/superpowers/specs/2026-12-09-valuation-engine-design.md`):
  `research/<TICKER>/valuation.yaml` (bear/base/bull inputs, bands, watch list, narrative) → `params.load_valuation`
  → `engine.evaluate` against the latest stored close (none → the file's price, flagged) → `report.render_report`.
  All arithmetic is Python; narrative comes only from the file. Models A `ev_ebitda`, A′ `yield_ebitda`
  (EBITDA built from balance × yield × (1 − payout) + other income − costs, e.g. CRCL), A″ `yield_gross_profit`
  (same drivers, valued on gross profit × `ev_gross_profit`; optional `operating_costs` only gives an EBITDA line and a
  loss warning), B `ev_sales` (optional
  `segment_*` second business at its own multiple, e.g. RKLB + Iridium), C `risk_adjusted_revenue`; implied expectation
  solves inputs that enter linearly. Any scenario whose
  enterprise value is ≤ 0 (value ≤ net cash per share) gets a warning: the multiple means nothing there. Optional `probability_tree` (avoid_bear, bull_if: event + p) gives the
  probabilities (bear = 1 − p₁, bull = p₁p₂). `valuation/cashcheck.py`: per scenario, the lasting free-cash-flow margin
  the value requires (check only; revenue models; growth fades to 3% over 10 years; warning above 25%). The owner's reports are
  `reports/<date>-valuation.md`; generated ones are `<date>-recompute.md` (never overwrite the owner's).
  Tickers with a valuation file join the price/event update. The `scenario-valuation` skill
  (`.claude/skills/`) is the method for parameter proposals: propose YAML diffs + `changelog.md` rows, the owner
  approves, then recompute with the CLI. `Settings(dir)` has no research folder; `from_env()` does.
- **Update workflow** (step 3, design `docs/superpowers/specs/2026-12-11-valuation-update-workflow-design.md`):
  `python -m vibetrader.valuation <T> --changes` (briefing since the file's price date: price/band, market table,
  filings, earnings, reported figures vs inputs with XBRL tags; `valuation/briefing.py`, `Service.changes`),
  `--read-filing <accession>` (EDGAR complete-submission text → main document + EX-99 as text, cached in
  `data/filings/<T>/`; `market/filing_text.py`, `Service.filing_text`), `--file <yaml>` (recompute a proposal).
  Proposals live in `research/<T>/proposals/` and need the owner's approval before `valuation.yaml` or
  `changelog.md` change; the skill has the steps. `config.MARKET_SERIES` (^TNX, ^IRX, ^VIX) are fetched like the
  benchmarks but are not companies: no events, never in holdings or watchlist; evidence only, never auto-applied to
  parameters (the one computed use: ^TNX + 7 points is the default rate inside the cash-flow check, which never
  changes a value).
- **Red lines (论文与红线)** (`vibetrader/redlines/`, design `docs/superpowers/specs/2026-12-16-redlines-design.md`):
  `research/<T>/redlines.yaml` (optional `buy_reason`; `overheat` and `thesis_broken` lines; `watch`) →
  `params.load_redlines`. A line has `check` (automatic: `price_above_value`, `hot_momentum`, `share_growth`,
  `revenue_growth`, `cash_runway`, `insider_selling`; menu in `params.CHECK_TYPES`) or a written `status` (state, checked,
  note) set by Claude at each update. `checks.check_line` → ok/near/hit/unknown + one Chinese sentence; "near" rules
  are in code; missing data is unknown, never ok. `Service.redlines()` → 个股 tab 论文与红线; 总览 columns 过热 / 论文
  (`checks.summary`, e.g. `🔴 1/3`). Watch lists moved here from `valuation.yaml` (the loader still accepts the old
  fields; report and briefing point to the red lines). Red-line tickers join the price/event update, get SEC facts,
  and their Form 4s from the last 90 days are parsed once (`market/insider.py`, tables `insider_trades` /
  `insider_parsed`, fetch-log rows `"<T> insider"`). Facts also keep `shares_outstanding_prior` (about a year
  earlier) and `revenue_q1`…`revenue_q10` (newest first; a fourth quarter = year − nine months).
- **Sentiment and supply checks** (step 7 batch 1, `market/sentiment.py`, design
  `docs/superpowers/specs/2026-12-17-sentiment-and-supply-checks-design.md`): three more red-line checks.
  `crowd_optimism` (price vs analysts' mean target + short % of float, Yahoo), `estimate_cuts` (next-year EPS
  revisions down vs up over 30 days, and 🔴 only if the average estimate also fell ≥ `min_drop` (3%); design
  `2026-12-18-estimate-cuts-size-design.md`; Yahoo), `stablecoin_supply` (`coin`, `min`, `days`; daily circulation from
  DefiLlama, no key, only the coin id is sent). Fewer than 3 analysts → unknown. Red-line tickers get one sentiment
  snapshot a day (table `sentiment`, fetch-log `"<T> sentiment"`); coins named by any `stablecoin_supply` line get
  their history (table `series`, fetch-log `"<COIN> supply"`). Tests pass
  `sentiment=(FakeSentiment(...), FakeSupply(...))` to `Service`; real providers are used only when `provider` is None.
- **Federal Register leads** (step 7 batch 2, `market/fedreg.py`, design
  `docs/superpowers/specs/2026-12-18-federal-register-leads-design.md`): a written red line may carry
  `leads: [{source: federal_register, terms: [...], agencies: [...]}]` (written lines only; any term matches; a term
  with a space is a quoted phrase). Each update searches the Federal Register (no key; only terms and agency slugs are
  sent): 90 days back the first time per (ticker, line text), then from the newest stored lead − 7 days; table `leads`,
  fetch-log `"<T> leads"`. A lead published or first fetched after the line's `checked` date is new: the line shows 待复核 and "有 N 条新线索",
  总览 论文 gets `· 线索 N`, `--changes` section 6 lists them. Leads never change a state or the holding verdict.
  Tests pass `leads=FakeLeads(...)` to `Service`. SEC full-text search and court records were skipped (owner, 2026-12-18).
- **Focus list (今天要看的)** (`analysis/focus.py`, design `docs/superpowers/specs/2026-12-18-focus-list-design.md`):
  top of 总览. Every update (`Service.run_update()`; `python -m vibetrader.update` is a thin wrapper over it) saves one
  row per 总览 stock in table `focus_snapshots` (close, band, weighted value, 建议, 异动, every red line's state /
  待复核 / new leads) for the latest market day, replacing that day's rows. `Service.focus()` compares the live state
  with the newest snapshot before the live day: red line newly 🔴 → 建议 change → band change → other red-line
  changes, 待复核/leads → 异动 → bought/sold, added/removed stocks, red-lines file broken/deleted; standing items:
  earnings within 7 days and fetches that failed in the latest update for things still tracked. Rules are fixed in
  code; the snapshots are the history strategy review B will use.
- **Call review (判断复核)** (`analysis/calls.py`, page `views/calls.py` after 每日复盘, design
  `docs/superpowers/specs/2026-12-18-call-review-design.md`): strategy review B. Scores the app's own calls from
  `focus_snapshots`: a call is counted only on the day a 建议 label appears or changes (`—` days skipped) or a red line
  turns 🔴 (unusable-file days skipped; a 🔴 line that reads ⚪ for a day stays 🔴, only ok/near resets it).
  The summary counts 无数据 calls per horizon so missing prices never hide quietly. Outcome = stock return − QQQ return over 21 and 63 market days (QQQ dates),
  from split-adjusted stored closes, never the snapshot's close; `未到期` / `无数据` otherwise. Each call keeps its full
  window even when a newer call arrives (marked `之后又有新判断`). Groups with fewer than 5 matured calls show
  `样本太少` instead of averages. The price update keeps fetching prices for tickers with a call younger than 63
  market days (`Service._open_call_tickers`), so stocks dropped from 总览 are still scored. Reporting only.
- **Institutional holders (机构持仓)** (`market/holders.py`, `analysis/holders.py`, design
  `docs/superpowers/specs/2026-12-18-institutional-holders-design.md`): reference only. Red-line stocks' 13D/13G filings
  (already in `filings`) are downloaded once and parsed from XML (`filings.url` without the `xsl…/` folder): the
  reporting person with the largest percent (a group's total), shares, percent, event date; table `holder_filings`,
  fetch-log `"<T> holders"`; unreadable → kept with `parsed=0`, shown 无法读取. Filings about another company (issuer CIK in the XML ≠ the
  stock's CIK, e.g. Robinhood filing on its own funds) are kept as `other_issuer` and never shown. An exit to below 5%
  whose fund family (first word, e.g. VANGUARD) still files ≥ 5% later or is in Yahoo's top 10 reads 转由关联机构申报, not an exit. Yahoo `major_holders` +
  `institutional_holders` (top 10) at most weekly; tables `institution_snapshots` / `institution_holders`, fetch-log
  `"<T> institutions"`; tests pass `institutions=FakeInstitutions(...)` (real Yahoo only when `provider` is None). Events
  (fixed): below 5% on a `/A`; ≥ 1 point lower than the same holder's previous filing; a new 13D or 13G → 13D; one per
  filing. They reach 今天要看的 when their accession is not in the previous snapshot (`focus_snapshots.holder_alerts`;
  NULL = before this feature → nothing new) and the filing was filed at most 14 days before that snapshot (old filings
  parsed late, e.g. a newly red-lined stock, are not news). 个股 tab 机构持仓 (`Service.holders`).
- **Order levels (挂单参考)** (`analysis/levels.py`, design `docs/superpowers/specs/2026-12-18-order-levels-design.md`):
  on 概况 below the price metrics, buy / sell. Reference prices on the right side of the latest close: 20/60-day low
  (high), close ∓ 1 and 2 ATR14, 20/50/200-day averages, the valuation file's band edges (`<label>下沿/上沿`); only
  within 25% of the close (farther is for the valuation to judge); merged within 0.3%, nearest first, max 8. Fill rate = share of the last 250 days on which an order at the same % distance from
  that day's close filled within 1 / 5 trading days (bars with missing or non-positive prices skipped; < 60 samples → —).
  Earnings within 7 days → a warning. Never a single suggested price. The K-line, averages and indicator panels sit in
  a collapsed 「K 线与指标」 expander (`Service.order_levels`).
- On macOS use `.venv/bin/python` instead of `.venv/Scripts/python`. `ruff format .` also rewrites code blocks in
  Markdown docs: format `vibetrader tests ui` only.
- **Move attribution (异动) and flip test (翻转测试)** (`analysis/moves.py`, `valuation/flip.py`, design
  `docs/superpowers/specs/2026-12-17-moves-and-flip-design.md`): sharp = |day change| ≥ max(3%, 1.5 × ATR%) or |own part| ≥ max(3%, 2 × its 60-day std);
  beta to QQQ over 250 days (≥ 60, else 1); market-led when |change − beta × QQQ| < ½ |change|. Causes only from
  the record between the previous market close and D's close: earnings (New York time; no time announced → hedged),
  8-K / 10-Q / 10-K by Chinese names (`moves.ITEMS_8K`), Form 4 open-market sales (red-line stocks only). 总览 and 每日复盘
  show a short 异动 label (`Service.move_cell`, e.g. `个股 -5.7% · 有公告`); the stock page shows the full plain
  sentences with SEC filing links (`Service.move_detail` on 概况 for the latest day, 最近的异动 in 消息与财报). Flip test: multiples ±20%, `discount_rate` ±2 points →
  weighted-value range vs price, one line in 检验; never changes the valuation.
- **Quality check (质量体检)** (`analysis/quality.py`, design `docs/superpowers/specs/2026-12-17-quality-check-design.md`):
  eight measures from SEC facts (毛利率, 自由现金流率, 利润含金量, 利息覆盖, 5 年股本变化, 收入增长,
  净资产收益率 (12 months, not a 5-year average), 有息负债/利润 (years of profit)), fixed standards,
  🟢🟡🔴; ⚪ for missing data, mismatched periods, or profit measures on a loss-maker. Reference only: never changes a
  valuation or red line. `Service.quality()` → 个股 tab 质量体检; 总览 column 质量 (`quality_summary`, e.g. `🟡 3/5`).
  Cover-page share counts aren't split-adjusted: after a ×1.8 jump between two covers (split, reverse split, SPAC
  listing) the share history restarts (`shares_history_break`); under 2 years left → no five-year share change.
- **Risk board (风险)** (`analysis/risk.py`, page `views/risk.py` after 总览, design
  `docs/superpowers/specs/2026-12-17-risk-board-design.md`): for single-stock hedging. Per held stock: 平时一天 (std of
  the last 60 returns), 一个月常见范围 (× √21, also in $), next earnings, 过去财报后一天 (mean |move| on the reaction day of
  the last 8 earnings with a known time), 个股自身占比 (1 − R² vs QQQ) and beta (250 days, ≥ 60). Summary: QQQ −5% →
  account $ and %; groups = own parts (return − beta × QQQ) correlated ≥ 0.5 over 120 days (≥ 60 shared), connected;
  each row shows its group as colour + number (组别, e.g. 🔵 第 1 组; 单独 when alone). Every column has a help tooltip.
  No verdicts, no option prices, no diversify wording; too little history → —.
- **Holding review (持仓复核)** (`analysis/review.py`, design `docs/superpowers/specs/2026-12-17-holding-review-design.md`):
  fixed rules borrowed from the ai-berkshire masters' checklist, no AI role play. Per valued stock: a red line crossed →
  考虑减仓; valuation unusable (no/bad file, no price, no band, engine error) → —; otherwise the stock's own price band
  (基准区间 or lower → 可以加仓, 需验证 → 继续持有, 牛市定价 or higher → 考虑减仓), with red lines that can't be checked
  capping 可以加仓 at 继续持有. Watched stocks read 可以买入 / 继续观察 / 暂不买入. Position size never counts.
  `Service.review()` → 总览 column 建议 and the 建议 line on 概况; reasons only (quality, near red lines, 异动, buy reason)
  never decide.
- **SEC company facts** (`market/facts.py`, step 2): XBRL companyfacts → latest value per item (shares, cash,
  short-term investments, debt, minority interest, quarterly and 12-month revenue, 12-month operating cash flow,
  capex and stock-based pay) with form, filing and tag.
  Fallback tags: the newest period wins, the preferred tag on a tie. Revenue prefers `Revenues` (the total) over contract revenue, which
  leaves out e.g. a stablecoin issuer's reserve interest. Fetched for every known ticker (held, valued,
  red-lined, watched), after filings, and only when due (`update._facts_due`: never fetched, a newer 10-Q/10-K, 30 days old, or
  stored by an older parser: raise `facts.FACTS_VERSION` when adding items so every store refetches once). Facts are
  shown beside the valuation and feed the engine's reality check (`evaluate(..., facts=)`: yearly revenue
  growth needed, share-count change vs today; warning above 40%/yr). Facts never edit the YAML.
- The owner is not a finance expert: no new settings or required inputs; plain-language labels on facts/checks.
- Valuation report, briefing and check messages are Chinese only: every sentence Chinese (names, tickers, YAML field
  names in backticks may stay). `test_check_messages_are_chinese_sentences` guards the engine's checks.
- Tests never hit the network: use `market.provider.FakeProvider`. UI tests use `streamlit.testing.v1.AppTest`.

## Constraints

- Free, end-of-day data only; no real-time/intraday or paid sources unless the owner asks.
- Holdings stay local; only ticker symbols go to Yahoo.
- `importers/base.py` `BrokerImporter` is a placeholder for per-broker CSV importers (owner uses several brokers).
