# Roadmap

Where the project stands and what comes next. Update this file when a step starts or finishes.

Last updated: 2026-12-18.

## Background: the ai-berkshire follow-up

On 2026-12-16 we reviewed github.com/xbtlin/ai-berkshire (MIT licence), a set of value-investing research prompts
for Claude Code. It is good at judging the business; we are good at pricing it. AI Berkshire researches with AI web
search and writes its numbers inside the reports. We use stored Yahoo + SEC data and compute every number in Python.

The owner decided:

1. Borrow some of its ideas, built on our own SEC + Yahoo data, not on web search.
2. Give each new feature its own place in the UI, not more sections in the valuation report.
3. Build on our data strength.
4. Keep to US stocks.

**Not borrowed:**
- The four-master role play and the multi-agent teams: they cost many tokens and the results vary from run to run.
- Web search as a data source.
- Its report library, which is mostly Chinese companies.
- The course site and the evaluation system.
- Its install method: it copies skills globally and suggests `--dangerously-skip-permissions`.

## Steps

| Step | What | Status |
|---|---|---|
| 1 | Stock-centred UI: 总览 + 个股 with tabs | Done, merged (`2026-12-16-stock-centred-ui-design.md`) |
| — | holdings.csv instead of a trade log; 按行业 allocation; daily account snapshots | Done, merged (`2026-12-16-holdings-snapshot-design.md`) |
| — | 每日复盘 day picker starts at the holdings file's newest date | Done, merged |
| 2 | Thesis and red lines (论文与红线) | Done, merged (`2026-12-16-redlines-design.md`); red lines for all 13 stocks, valuations for NTDOY, UUUU, OKLO, QBTS, ORCL |
| 3 | Quality check (质量体检) | Done, merged (`2026-12-17-quality-check-design.md`) |
| 4 | Small checks and move attribution | Done, merged (`2026-12-17-moves-and-flip-design.md`; plain-sentence text and short labels: `2026-12-17-move-text-design.md`); the r − g check was dropped (it could never fail: the only long-run growth is 3% against a rate of 10-year Treasury + 7 points) |
| 5 | Holding review (持仓复核): the masters' buy/hold/sell idea as fixed rules over price bands and red lines; ROE and debt-years quality measures | Done, merged (`2026-12-17-holding-review-design.md`) |
| 6 | Risk board (风险): per-stock risk for single-stock option hedges, QQQ −5% account line, move-together groups on own parts | Done, merged (`2026-12-17-risk-board-design.md`); summary names the independent directions (groups + single stocks) |
| — | Outside articles: originals kept locally in `data/articles/<T>/`, `research/<T>/sources.md` log, compare then propose | Done (skill section); used for NOK, CRCL, HOOD on 2026-12-17 |
| — | Gross-profit valuation (`yield_gross_profit`) and the EV ≤ 0 warning; method rule: back out the remaining quarter from full-year guidance | Done, merged (`2026-12-17-gross-profit-basis-design.md`); CRCL moved to it |
| 7 | News and sentiment sources for red lines the stored data can't check (policy, lawsuits, sentiment, breaking news) | Batch 1 done (crowd_optimism, estimate_cuts, stablecoin_supply; Yahoo + DefiLlama). Added to 12 stocks' red lines (2026-12-18); estimate_cuts also needs the average estimate to fall ≥ 3% for 🔴 (`2026-12-18-estimate-cuts-size-design.md`). Batch 2 done: Federal Register leads on written red lines (`2026-12-18-federal-register-leads-design.md`); SEC full-text search and court records skipped by the owner. Leads added to OKLO, HOOD, CRCL, CCJ (2026-12-18; UUUU skipped: no relevant results) and the first 22 leads reviewed. Step 7 complete |
| 8 | Focus list (今天要看的): what changed since the previous update, top of 总览; daily per-stock snapshots | Done (`2026-12-18-focus-list-design.md`). Broker CSV import not now; web front end last (owner, 2026-12-18) |
| 9 | Call review (判断复核, strategy review B): the app's calls scored by 1- and 3-month return relative to QQQ | Done (`2026-12-18-call-review-design.md`); meaningful once calls mature (first 1-month results around 2027-01-20) |
| 10 | Institutional holders (机构持仓): who owns each stock, big holders leaving | Done (`2026-12-18-institutional-holders-design.md`): 13D/13G parsed, Yahoo top 10; exits and activists in 今天要看的; reference only |
| 11 | Order levels (挂单参考): reference limit-order prices with past fill rates on the stock page; K-line folded | Done (`2026-12-18-order-levels-design.md`) |

### Step 2: thesis and red lines (论文与红线)

Borrowed from their `/thesis-tracker`.

- **The idea:** before or after buying, the owner writes 3–5 testable assumptions and the sell red lines for a
  stock. Each quarter (after earnings) every line is checked.
- **Our angle:** some red lines can be checked automatically from SEC data we already fetch. For example:
  - the share count grows more than 10% in a year;
  - revenue growth falls below a set level for two quarters in a row;
  - cash covers less than 2 years of cash burn.
- **Owner effort:** a few sentences per stock; the system does the checking.
- **UI:**
  - a new 个股 tab, 论文与红线;
  - an overview column such as `🟢 0/3`, or `—（未写）` when no thesis has been written.
- **Open questions:**
  - where the thesis lives (likely `research/<T>/`, next to `valuation.yaml`);
  - how red lines are written so the code can check them;
  - whether large positions without a thesis get a reminder on 总览 (proposed earlier: positions above about 5%).
- **Constraints:** plain-language labels, no new required settings, Chinese UI text. Facts never edit files: checks
  only report.

### Step 3: quality check (质量体检)

Borrowed from their `/quality-screen`, which has 7 measures.

- **Measures:**
  - free cash flow;
  - operating cash flow compared with profit;
  - gross margin;
  - interest cover;
  - share-count growth over 5 years.
- **Our angle:** they search for these numbers; we compute them from SEC XBRL, which is more accurate and free.
- **Shown as results, not a veto:** most of the owner's stocks are loss-making growth stocks and would fail their
  standard. The results sit next to the valuation.
- **Work needed:**
  - fetch a few more SEC items and 5 years of history;
  - extend facts fetching from valuation tickers to all held stocks. Today facts are fetched only for tickers with a
    valuation file, and 消息与财报 says so.
- **UI:** a new 个股 tab, 质量体检, plus a grade column on 总览.

### Step 4: small checks and move attribution

- **r − g check** (from their `terminal_value.py`): the discount rate minus the growth rate should be at least 5
  points; otherwise the value is too sensitive to the inputs. Today it is 11.8% − 3%, so it passes. Add it as an
  automatic check in the 检验 tab.
- **Flip test:** move the discount rate up and down 2 points and report whether the price's band changes. One line in
  检验.
- **Move attribution** (from their `/news-pulse`): when a stock moves sharply, say whether it followed the market or
  moved on its own, e.g. "今日下跌主要跟随大盘". The briefing already has moves relative to the benchmarks; add a
  one-line conclusion in 消息与财报 (and maybe 每日复盘).
- Their point that one-off big risks (delisting, dilution) belong in a separate scenario, not a higher discount rate,
  is already how our probability tree works.

## Deferred issues

Owner's decision (2026-12-17): UI issues wait for the redesign when the app moves to a proper web front end;
holdings-file issues are not fixed (the owner keeps the file by hand, changes are rare, cash is never negative).
The red-lines review minors (M1–M8) and the numpy warnings in the tests were fixed on 2026-12-17.

**From the step 1 UI review (wait for the web redesign):**
- 观察 rows on 总览 compute 今日 from the last two bars.
- Some work repeats on every rerun.
- Chart legends are English (Price, Volume, Cash …).
- An unexpected error other than ValueError in `changes()` breaks the 个股 page.
- Earnings timing shows "before open" / "after close" in English.

**From the holdings review (not planned; the owner keeps holdings.csv by hand):**
- A stale held price can become a history point when its fetch keeps failing.
- holdings.csv rejects negative cash (margin) and `(1,234.50)` accounting numbers.
- Two-digit years (`12/16/26`) are rejected.
- Conflicting sectors for the same stock in two accounts silently keep the first.
- No AppTest renders the pages without holdings.csv (checked by hand: it works).

## Later ideas (from CLAUDE.md, not scheduled; owner: discuss after step 7)

- Strategy review version A (own trades) needs broker import; version B is done (step 9).
- Risk view.
- Per-broker CSV import (`importers/base.py` placeholder).
- A proper web front end; the `services.Service` seam is the boundary for the FastAPI move.
