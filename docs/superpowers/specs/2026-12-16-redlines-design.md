# Thesis and red lines (论文与红线) — design

Status: draft for the owner's approval. Roadmap step 2 (`docs/roadmap.md`).

## Why

The owner buys by theme (AI, space, crypto), on news that looks good, at a price that looks right. What is missing
is a written answer to "when do I sell?". Two things should make the owner stop and think:

1. **Overheating (过热):** the price keeps running up while everyone is very optimistic. In the owner's words, that is
   when they think they should sell.
2. **Thesis broken (论文破裂):** the reason for owning the stock is gone (a delay, heavy dilution, cash running out,
   insiders selling).

The owner named four sources for red lines: market mood, breaking news, policy expectations, and insider selling.

Success: every holding has a short list of red lines; the app shows at a glance which are fine, close or crossed;
and the owner never has to remember what to check.

## Goals

- One file per stock with its red lines, drafted by Claude and approved by the owner (the same flow as valuations).
- Lines the data can check are checked automatically every time the app opens; written lines are checked by Claude at
  each update, with the date and a one-line reason recorded.
- A 论文与红线 tab on 个股 and a red-line column on 总览.
- The `watch` and `invalidation` lists now inside `valuation.yaml` move into the new file, so there is one place to track.

## Non-goals

- No trading, alerts, e-mail or push notifications. The app shows; the owner decides.
- No new data sources beyond SEC insider filings (free, same SEC access as today).
- Policy expectations and news monitoring: not checked in this step (see "Left for later").
- Red lines never change a valuation, and checks never edit files.

## Anti-goals (a failure even if it works)

- A 🟢 shown when the data is missing. Missing data is ⚪ with the reason, never "fine".
- So many lines, or such twitchy thresholds, that everything is 🟡 and the owner stops looking.
- Any new setting or required input for the owner.

## Approaches considered

1. **Fixed menu of automatic checks plus written lines** (chosen by the owner). Each automatic line names a check type
   from a small menu with its numbers; anything else is a written line checked by Claude. Exact and testable; a new
   kind of check is a small code change.
2. Formulas such as `rsi > 70 and price > bull`. Very flexible, but needs a small formula language and typos only show
   up as errors. Too much for the need.
3. Everything in words, checked by Claude at each update. Almost no code, but nothing is checked between updates; the
   overheating signal needs a daily check.

Who writes the lines: **Claude drafts, owner approves** (owner's choice), not an edit form in the app.

## The file: `research/<T>/redlines.yaml`

Lives beside `valuation.yaml`; a stock does not need a valuation file to have one. All text is Chinese.

```yaml
ticker: RKLB
buy_reason: 航天主题；Neutron 若成功将打开中型发射市场；12 月回落到需验证区间下沿   # optional, one line
overheat:
  - text: 股价高于牛市情景价值
    check: {type: price_above_value, scenario: bull}
  - text: RSI 超过 70 且高于 200 日均线 50% 以上
    check: {type: hot_momentum, rsi: 70, above_ma200: 0.5}
thesis_broken:
  - text: 一年内流通股数增加超过 10%
    check: {type: share_growth, max: 0.10}
  - text: 现金只够支撑不到 2 年的消耗
    check: {type: cash_runway, min_years: 2}
  - text: 90 天内内部人士非计划性公开市场卖出超过 2000 万美元
    check: {type: insider_selling, min_usd: 20000000, days: 90}
  - text: Neutron 明确延至 2028 以后
    status: {state: ok, checked: 2026-12-16, note: 公司仍称 2027 年首飞}
watch:                       # moved from valuation.yaml; things to follow, no status
  - Iridium FCC 同意与外国监管审批；外部截止日 2027-06-28
```

- A line has `text` and either `check` (automatic) or `status` (written). A written line with no `status` yet is ⚪.
- `status.state`: `ok` | `near` | `hit`, with `checked` (date) and `note` (one Chinese sentence).
- Written lines whose `checked` date is older than the latest 10-Q/10-K or 8-K filing date show a small
  "待复核" note: there may be news Claude has not read against this line yet.
- Loading errors name the line and field in Chinese, like `params.load_valuation` does.

## The check menu (v1)

Each check returns a state (🟢 ok, 🟡 near, 🔴 hit, ⚪ unknown) and one Chinese sentence with the numbers, e.g.
"股价 $55.84，牛市情景价值 $66.86，还差 16%". The "near" rule is fixed in code, not in the file.

| type | Fields | Crossed when | Near when | Data |
|---|---|---|---|---|
| `price_above_value` | `scenario`: bull or base | latest close > that scenario's value per share | within 10% below it | valuation result (needs `valuation.yaml`; else ⚪ "没有估值文件") |
| `hot_momentum` | `rsi` (e.g. 70), `above_ma200` (e.g. 0.5) | RSI ≥ `rsi` **and** close ≥ 200-day average × (1 + `above_ma200`) | exactly one of the two | stored prices via `analysis/technicals.py` (⚪ until 200 days exist) |
| `share_growth` | `max` (e.g. 0.10) | shares outstanding up more than `max` vs about one year earlier | above 75% of `max` | SEC facts (new: a year-ago share count) |
| `revenue_growth` | `min` (e.g. 0.15), `quarters` (default 2) | year-on-year quarterly revenue growth below `min` for the last `quarters` quarters in a row | only the latest quarter is below | SEC facts (new: quarterly revenue history) |
| `cash_runway` | `min_years` (e.g. 2) | (cash + short-term investments) ÷ yearly cash burn < `min_years`, burn = −(operating cash flow − capex), last 12 months | under 1.5 × `min_years` | SEC facts (existing items); positive free cash flow → 🟢 "已能自我造血" |
| `insider_selling` | `min_usd`, `days` (default 90) | open-market sales (code S) **not** under a 10b5-1 plan, summed over `days`, ≥ `min_usd` | ≥ half of `min_usd` | SEC Form 4 (new) |

Every check's sentence also states the data date (e.g. "截至 2026-09-30 的 10-Q").
Foreign filers (NOK, CCJ, NTDOY) have no SEC facts and file no Form 4: those checks are ⚪ "外国公司不向 SEC
报送此数据" — Claude should not draft such lines for them.

**Overall state of a section (过热 or 论文破裂):** worst line wins (🔴 > 🟡 > ⚪ > 🟢); the count shown is
crossed/total.

## Data additions

1. **SEC facts history** (`market/facts.py`): keep, besides the latest values, the share count from about one year
   before the latest one, and the quarterly revenue for the last 6 quarters plus the matching quarters a year earlier.
   Stored as facts rows with their own items (the builder picks names), so the existing "latest value" readers are
   unchanged.
2. **Facts for red-line stocks:** facts are fetched today only for tickers with `valuation.yaml`; also fetch them for
   tickers with `redlines.yaml` (same `_facts_due` rule).
3. **Insider trades** (new, `market/insider.py`): for tickers with `redlines.yaml`, every Form 4 (and 4/A) filed in
   the last 90 days that is not yet parsed is downloaded once (raw XML: the stored URL without the `xslF345X06/`
   folder) and parsed: date, insider name and role, transaction code, shares, price, and whether the 10b5-1 box is
   ticked. Kept in a new store table; only rows whose issuer symbol matches the ticker. Runs in the events update,
   after filings, with the existing SEC pause; logged as `"<T> insider"`. Tests use fakes; nothing hits the network.

## Where it shows

- **个股 → new 5th tab 论文与红线:** the buy reason; then 过热 and 论文破裂 lines, each with its icon, text and the
  check's sentence (or the written status, date and note); then the watch list. No file → "还没有红线：让 Claude
  起草一份" and nothing else.
- **总览:** two columns, 过热 and 论文, because they mean different things (take profit vs the reason is gone), each
  like `🔴 1/2` or `🟢 0/4`; `—（未写）` when the stock has no file. Sortable like the others.
- **估值 tab and valuation report:** the watch and invalidation sections now say "见 论文与红线" (old reports in
  `reports/` are not touched).
- **`--changes` briefing:** its checklist lists the written red lines (from `redlines.yaml`) instead of the
  valuation file's lists, so Claude records a status for each at every update.

All UI and report text is Chinese; `Service` frames keep English column names (existing rule).

## Workflow (the `scenario-valuation` skill gains these steps)

- **First red lines for a stock:** Claude drafts `redlines.yaml` as a proposal in `research/<T>/proposals/` with the
  reason for each line and threshold; the owner approves; then it is copied in and a `changelog.md` row added.
  For stocks without a valuation, the same, with only a red-lines changelog row.
- **At each update:** Claude sets `status` on every written line (date + note) and proposes threshold changes
  through the same proposal flow. Status updates on written lines are part of the update proposal, not separate.
- **Migration (one-off, part of this step):** for the 8 stocks with a valuation file, `invalidation` items become
  written `thesis_broken` lines and `watch` items move to `watch`; both lists are removed from `valuation.yaml`.
  `params.load_valuation` keeps accepting the old fields (so older proposal files still load) but nothing shows them.
  The owner approves this move by approving this design; the automatic lines for each stock are proposed afterwards.

## Order of work

1. Build: file format and loader, checks, facts history, insider trades, tab and column, skill update, migration.
2. Claude drafts red lines for all 10 holdings (and the 3 valued stocks not held: BE, DOCN, TEM), one proposal per
   stock, for the owner's approval.
3. Valuations for the holdings without one (NTDOY, UUUU, OKLO, QBTS, ORCL), each with its red lines refreshed.

## Left for later (the owner asked to discuss these at the end)

Red lines our data cannot check yet:
- policy expectations (rates, regulation, subsidies, export rules);
- market mood beyond price (news tone, social media, analyst crowding);
- breaking news between updates (today only read by Claude during an update).

## Left to the builder

Names of the new facts items and the store table; how insider parsing handles amended filings (4/A replaces the
original); exact wording of the Chinese sentences; how the 总览 column sorts.
