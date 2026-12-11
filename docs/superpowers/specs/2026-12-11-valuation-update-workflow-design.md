# Valuation Update Workflow (step 3) — Design

Date: 2026-12-11. Status: draft for owner approval.
Builds on `2026-12-09-valuation-engine-design.md` (roadmap step 3) and `2026-12-09-sec-facts-design.md`.

## Intent

Keep each valuation file current without the model doing arithmetic or silently changing inputs. A Claude Code
session, following the `scenario-valuation` skill, gathers everything that changed since the file's `as_of`,
maps each item to model inputs, and writes a **proposal**. The owner reads it and approves (all, part, or none);
only then does the session change `valuation.yaml`, add the change-log row and write the recomputed report.
All numbers in the proposal (old and new scenario values, bands, implied expectation) come from Python.

First real run: RKLB, whose file is dated 2026-09-23 (since then: Q3 results and 10-Q on 2026-11-09, an 8-K on
2026-10-14, price $72 → $58.06, cash up to $4.45B, 632M shares outstanding).

## Decisions made with the owner

- **News source: web search inside the Claude Code session** (no news API, no new cost). Every claim carries a
  link and date and is labelled fact / guidance / consensus / assumption. Primary sources (SEC filings) come first.
- **Approach B**: a local "what changed" briefing command + a proposal written to a file; the owner approves in
  the conversation. No machine-applied patches and no Approve button (approach C) for now.
- **Market context**: 10-year Treasury yield, 3-month T-bill and VIX are fetched daily from Yahoo, like SPY/QQQ,
  and shown in the briefing. They are evidence for the proposal (e.g. a rate move may justify a different
  multiple or discount rate); they never change an input automatically.
- **No peer comparison** (other companies' multiples) in this step; analyst and peer views come from web search.

## Approaches considered

| | Approach | Trade-off | Chosen |
|---|---|---|---|
| A | Skill text only; the session queries the database and writes the proposal in chat | No code, but each run gathers facts differently and comparisons of filing figures with the file become model arithmetic | no |
| B | Briefing command + proposal files + skill workflow | Same evidence every run, Python does the numbers, little code; approval happens by reading a file in the conversation | **yes** |
| C | B + structured patch files applied by Python + Approve/Reject on the Valuation page | Cleanest approval, about twice the code; owner approves on screen rather than reading a diff | later, if wanted |

## Goals

### 1. Market series in the daily update

- `config.MARKET_SERIES = {"^TNX": "10-year Treasury yield", "^IRX": "3-month T-bill", "^VIX": "VIX"}`.
- `tickers_to_update` adds them with the same start as the benchmarks. They get no earnings, filings or facts,
  and never appear in holdings, watchlist, daily review or allocation. Data status lists them like other prices.
- Yahoo quotes ^TNX/^IRX as percent (4.93 = 4.93%); VIX is an index level. Changes are shown in percentage
  points for yields and points for VIX, not as % changes.

### 2. Briefing: `python -m vibetrader.valuation RKLB --changes`

`Service.changes(ticker) -> ChangesView` (dataclass of frames/strings, no Streamlit), rendered as Markdown by a
new `vibetrader/valuation/briefing.py`. Local data only, no network. Plain-language labels. Sections:

1. **Price and valuation position**: file price and date; latest stored close and its date (the latest day
   with a close — Yahoo sometimes stores a bar with a blank close, as on 2026-12-10); % change; price band and
   closest scenario at the file price vs now (from `engine.evaluate`, same inputs); upside to each scenario now.
2. **Market since `as_of`**: SPY and QQQ % change, the stock's move relative to each; ^TNX, ^IRX, ^VIX value at
   `as_of`, now, and change. A series without data is shown as missing, never as 0.
3. **SEC filings since `as_of`**: 10-K/10-Q and 8-K listed one per row (date, description incl. 8-K items,
   accession, link); Form 4s collapsed to one line ("12 insider transactions, 2026-10-02 … 2026-12-04"). Filings
   are stored for 365 days; if `as_of` is older, say so.
4. **Earnings since `as_of`**: date, timing, EPS estimate / reported / surprise; then the next earnings date.
5. **Latest reported figures vs the file**: each fact with value, period end, form and XBRL tag, next to the
   matching file inputs per scenario:
   - shares outstanding now vs each scenario's `diluted_shares` (% difference);
   - net debt from filings = debt + minority interest − cash − short-term investments, vs each scenario's
     `net_debt` (negative = net cash);
   - last-12-month revenue vs target-year revenue, with the yearly growth needed (existing reality check).
   The quarter's weighted diluted shares is labelled "average diluted shares last quarter" so it is not read
   as the scenario's future share count. Every figure shows its tag and period, because the tag fallback can
   pick a narrow tag (RKLB's debt currently reads $1.7M from `LongTermDebtNoncurrent`); the proposal must check
   doubtful figures against the 10-Q balance sheet. No facts → the existing plain-language note.
6. **Still to check by web search**: the file's watch list and invalidation conditions, as a checklist.

`--changes` exits 0, or 2 for an unusable file (as the report command). It does not write anything.

### 3. Filing text: `python -m vibetrader.valuation RKLB --read-filing <accession>`

SEC refuses requests without a declared User-Agent, so the session cannot reliably web-fetch sec.gov. This
command uses the existing `SecFilings` client (contact from `data/settings.toml`, never printed or logged): it
downloads the filing's complete submission text (`/Archives/edgar/data/<cik>/<acc>/<accession>.txt`, one
request), keeps the main document and any `EX-99*` exhibits (press releases, investor letters), converts HTML to
text with the standard library, and
writes `data/filings/<TICKER>/<accession>.txt` (git-ignored, cached: an existing file is reused). It prints the
path and the size of each part, not the text, so the session reads only what it needs (e.g. the 10-Q balance
sheet and liquidity sections). SEC not configured → the existing setup message, exit 2.

### 4. What-if on a proposed file: `python -m vibetrader.valuation RKLB --file <path>`

Evaluates another YAML (the proposal's) against the same latest close, with the same report and checks, so the
proposal's numbers come from Python. Its `ticker` must match. Combinable with `--price`; `--write` is refused
with `--file` (reports are written only for the approved file).

### 5. Proposal files

`research/<TICKER>/proposals/<YYYY-MM-DD>-proposal.md` and `<YYYY-MM-DD>-valuation.yaml` (a full proposed
parameter file, so `git diff --no-index` shows every change). Tracked in git, kept after approval or rejection
as the record. The Markdown, in Chinese like the reports, has:

- frontmatter: `ticker`, `date`, `base_file_as_of`, `status: proposed | approved | partly approved | rejected`;
- 本期新信息: one row per item using the skill's table (新信息 / 事实与来源 / 影响路径 / 模型参数变化 / 结论).
  Each item falls into one of the skill's five news types or is marked 「短期情绪影响为主、尚不改模型」; each has a
  link, a date and a kind label;
- 参数变更: 旧值 → 新值 → 理由 → 来源 → kind, for every changed input in all three scenarios (the skill forbids
  updating only the base case), plus `as_of`, `price`, bands, watch list, invalidation, narratives if changed;
- 重算结果: old vs proposed scenario values, weighted value, band, implied expectation, pasted from `--file`
  output, never computed by the model;
- 拟写入 changelog 的一行, in `changelog.md`'s format;
- 未改动及理由: inputs deliberately left unchanged and why (e.g. "rates moved 0.2 pt, multiples unchanged").

On approval the session copies the proposed YAML over `valuation.yaml` (applying any edits the owner asked
for), appends the change-log row, runs `--write` (→ `reports/<date>-recompute.md`), and sets the proposal's
`status`. Rejected → only the status changes.

### 6. Skill update

A new section in `.claude/skills/scenario-valuation/SKILL.md`, "在本项目中的更新流程", listing the steps:
run `python -m vibetrader.update` → `--changes` → `--read-filing` for each 10-Q/10-K/8-K since `as_of` →
web search for what filings don't cover (product milestones, contracts, analyst targets and consensus, macro
and policy) → map items to inputs (skill §4 order: facts first, then impact path, then parameters) → write the
proposed YAML → `--file` to recompute → write the proposal → stop and ask the owner. Rules: never edit
`valuation.yaml` or `changelog.md` before approval; never do arithmetic outside the CLI; analyst targets are
reference only; doubtful SEC figures are checked against filing text. CLAUDE.md gets a short paragraph.

## Non-goals

Peer multiples; a news API; scheduled or automatic runs; UI for briefings or proposals (the Valuation page is
unchanged); alerts (step 4); storing a history of SEC facts (only the latest is kept, so the briefing compares
"now vs the file", not "now vs at `as_of`"); fixing how `update` stores bars with a blank close (the next update
re-fetches that day; the briefing just skips them).

## Anti-goals

- Inputs changed without the owner's approval, or a proposal whose numbers were computed by the model.
- News claims without a link and date, or opinions written as facts.
- The SEC contact appearing in output, logs, filing caches or tracked files.

## Constraints

Free end-of-day data; only ticker symbols go to Yahoo; the SEC contact goes only to sec.gov. Layering rule holds
(`ui/` untouched; new logic in `vibetrader/`). Tests never hit the network: `FakeProvider`, `FakeEvents`, and a
fake for the filing-index/document fetch. Plain-language labels; no new settings or required inputs.

## Acceptance

- After `update`, ^TNX/^IRX/^VIX have ≥ 400 days of history and appear nowhere except Data status and the briefing.
- `--changes RKLB` on today's data lists the 2026-10-14 and 2026-11-09 8-Ks, the 10-Q, Q3 earnings (−$0.12 vs
  −$0.07), Form 4s collapsed, price $72.00 → $58.06 (2026-12-09), the market table, and facts vs file inputs.
- `--read-filing` on the 2026-11-09 8-K writes a text file containing the press release.
- `--file` on a copy of `valuation.yaml` gives the same values as the normal command.
- A first RKLB proposal is written through the skill and stops for the owner's approval.

## Calls made in writing this (owner may override)

- "At `as_of`" for market series and the stock means the last close on or before the file's price date
  (`price.date`), falling back to `as_of` when the price has no date. "Since `as_of`" for filings and earnings
  means filed/reported on or after `as_of`.
- A second proposal on the same day gets a `-2` suffix; earlier proposals are never overwritten.
- `--file` paths are relative to the current directory (the repo root, as for every command).
- The session does not commit to git; the owner commits when they choose.
- Filing text cache lives under `data/` (git-ignored) because it is a download, not research.

## Left to the builder

Module and function names beyond those above; HTML-to-text details; exact table layouts; how `--changes`
handles a ticker with no stored prices (say so plainly, as the report does).
