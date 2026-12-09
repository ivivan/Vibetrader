# SEC Company Facts (Step 2) — Design

Date: 2026-12-09. Status: approved by owner (2026-12-09), with the additions below.
Roadmap: step 2 of `2026-12-09-valuation-engine-design.md`.

## Intent

Valuation inputs that move most with filings — net debt and share count — should come from the company's own
filings, not from news or memory. Show the latest reported facts beside each valuation file so the owner (and
later the `/update-valuation` routine, step 3) can propose parameter changes with a filing as the source.

## Goals

- Fetch SEC XBRL company facts (`https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json`) for every
  stock with a valuation file, during **Update prices**, using the existing SEC client (contact from
  `data/settings.toml`, fair-use pacing, ticker→CIK map). Without a contact: skipped, as filings are today.
- Keep the latest value of each item, with period end, form, accession, filed date and the XBRL tag it came
  from:

  | Item | Tags tried, in order |
  |---|---|
  | shares outstanding | `dei:EntityCommonStockSharesOutstanding` (cover page; summed over share classes on the same date) |
  | diluted weighted shares (quarter) | `us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding` |
  | cash | `CashAndCashEquivalentsAtCarryingValue`, else `CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents` |
  | short-term investments | `ShortTermInvestments`, else `AvailableForSaleSecuritiesDebtSecuritiesCurrent`, else `MarketableSecuritiesCurrent` |
  | debt | `LongTermDebt` (incl. current part), else `LongTermDebtNoncurrent` + `LongTermDebtCurrent`, else `ConvertibleNotesPayable` (+ current) |
  | minority interest | `MinorityInterest` |
  | revenue (quarter, TTM) | `RevenueFromContractWithCustomerExcludingAssessedTax`, else `Revenues` |

  Derived: net debt = debt − cash − short-term investments, only when all three come from the same period end
  (otherwise shown blank with the reason). TTM revenue = latest fiscal year + current year-to-date − the same
  year-to-date a year earlier (the latest fiscal year itself when it is the newest period); blank when not
  derivable.
- Store them in SQLite (`facts` table: ticker, item, value, period_end, form, accession, filed, tag); log
  `"<T> facts"` in the fetch log like earnings/filings.
- Fetch only when needed: never fetched, or the filings table has a 10-Q/10-K for the ticker filed after the last
  facts fetch, or the last fetch is over 30 days old. Company-facts files can be several MB; this keeps updates
  fast.
- **Scenario reality check** (idea borrowed from StockValuation.io's growth anchors): for each scenario, in plain
  words, what it assumes compared with today's reported facts —
  - yearly revenue growth needed from the latest 12-month revenue to the target-year revenue
    (e.g. "base needs 64% a year: $0.77B → $3.4B by 2028"); a warning above 40% a year, which few companies
    sustain for several years (fixed rule, no setting);
  - share count change from today's shares outstanding (e.g. "bear assumes 25% more shares than today").
  Only when the needed facts exist; otherwise silently omitted.
- Valuation page and report: a "Latest reported facts" table — item, value, period, form + filed date (linked
  to the filing), tag — beside the file's base-case inputs. Facts never change the YAML.
- `python -m vibetrader.valuation RKLB --facts` prints the same table, for Claude Code sessions.

## Keep it simple (owner is not a finance expert)

No new settings and nothing new to type: facts are fetched automatically, the valuation file is unchanged, the
growth threshold is built in. Every fact and check is labelled in plain words (what it is, why it matters).
Facts are shown, never applied.

## Non-goals

Writing parameter proposals (step 3); facts for watchlist-only stocks; segment data; IFRS filers (foreign
private issuers file 20-F with `ifrs-full` tags — shown as "no US-GAAP facts", not a failure); history charts of
facts.

## Approaches considered

1. **SEC company facts API (chosen)** — one JSON per company, every tagged value with its filing. Free,
   primary source, same client and contact as filings.
2. Yahoo balance sheet (`yfinance`) — no contact needed, but a secondary source without accession numbers, and
   field names change; fails the "number with a filing as source" goal.
3. Parse 10-Q HTML — fragile; the XBRL API already carries the same numbers.

## Left to the builder

Exact tag fallbacks beyond the table (record the tag used so a wrong pick is visible); how to show items a
company does not report (blank + "not reported"); tests use recorded JSON fixtures, never the network.

## Note

Live verification needs the owner's SEC contact in `data/settings.toml`. The contact is read at runtime and
sent only to sec.gov; it is never printed or logged.
