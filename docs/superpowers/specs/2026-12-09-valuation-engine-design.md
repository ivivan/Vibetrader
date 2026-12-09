# Valuation Engine (P2) and Revised Roadmap — Design

Date: 2026-12-09. Status: draft for owner approval.
Inputs: owner's `docs/superpowers/plans/system_design.md` (v1.1), the scenario-valuation skill
(`.claude/skills/scenario-valuation/SKILL.md`), RKLB reports in `research/RKLB/reports/`.

## Intent

Narrow the project to one loop: keep a structured bear/base/bull valuation per stock, recompute it in Python
against the daily price, show where the price sits and what it implies, and update parameters only through
reviewed proposals with a change log. Numbers come only from Python and primary data; judgment (news →
parameters, narrative) comes from Claude Code sessions using the skill, and the owner approves.

## Revised roadmap (replaces the old "news headlines" and "fundamentals" steps)

| Order | Step | Owner doc phase |
|---|---|---|
| 1 | **Valuation engine**: parameter file, three-scenario recompute, price band, implied expectation, sensitivity, quality checks, Markdown report, Valuation page. First stock: RKLB. | P2 |
| 2 | **SEC company facts** (XBRL): shares outstanding, cash, short-term investments, debt, each with period end and source; shown beside the parameter file as proposed values. | P1 rest |
| 3 | **Update workflow via Claude Code**: gather what changed since the last update (filings, earnings, price), apply the skill, write a proposed parameter diff + change-log entry + report; owner approves; Python recomputes. | P3 |
| 4 | Alerts on watch indicators and invalidation conditions; decision log; calibration. | P4 |
| 5 | Portfolio risk: correlation, scenario drawdown, position limits; dilution and cash runway. | P5 |

Kept: manual refresh (no scheduler now; a web-based schedule later — the tool will become web-based and not
Windows-only). SQLite stays (no DuckDB). No local LLM, no Perplexity for now. The existing review pages stay as
supporting views and are not expanded.

## Goals (step 1)

- One YAML parameter file per stock in `research/<TICKER>/valuation.yaml` (tracked; personal trades stay in
  `data/`). Every parameter can carry `value`, `kind` (fact / guidance / consensus / assumption), `source`, `date`.
- Three model types from the skill:
  - **A `ev_ebitda`**: `(forward EBITDA × EV/EBITDA − net debt) / diluted shares`.
  - **B `ev_sales`**: `(target-year revenue × EV/Sales − net debt) / diluted shares`; optional
    `discount_rate` and `years` (default 0 → undiscounted, as in the RKLB reports).
  - **C `risk_adjusted_revenue`**: `([(revenue × EV/Sales) / (1 + r)^n] × success_rate + remaining_cash − net debt)
    / diluted shares`.
- Per scenario: value per share, upside/downside vs price; probability-weighted value when probabilities are given
  (must sum to 100%).
- **Implied expectation** at the current price, holding the other base inputs: required primary driver (e.g. B:
  required revenue at base multiple, and required multiple at base revenue; C: required success rate) and which
  scenario the price is closest to.
- **Price band**: bands from the file when given (the reports set them by hand); otherwise defaults from scenario
  values: < bear "悲观定价", bear–base "合理区间", base–bull "需验证区间", > bull "充分乐观定价".
- **Sensitivity**: two-variable grid (default for B: revenue × EV/Sales) on base inputs.
- **Quality checks** (from the skill's checklist, the mechanical ones): probabilities sum to 100%; bear ≤ base ≤ bull
  values; shares > 0 and multiples > 0; price date within 7 days of `as_of`; net debt sign explained (negative =
  net cash); every scenario sets all required inputs.
- **Output**: Markdown report in the skill's template (numbers filled by Python; narrative fields from the file),
  written to `research/<TICKER>/reports/`; a Valuation page in the app; `python -m vibetrader.valuation RKLB` CLI
  so a Claude Code session can recompute without doing arithmetic itself.
- **Change log** `research/<TICKER>/changelog.md` in the skill's table format (written in step 3; step 1 only reads
  and displays it).

## Acceptance

A parameter file transcribed from `research/RKLB/reports/2026-09-23-valuation.md` reproduces bear $13.6 / base
$45.7 / bull $104.2 (report: $14 / $46 / $104) and, at $72, reports required 2028 revenue ≈ $5.24B at 10× (above
the bull case's $5.0B) and required EV/Sales ≈ 15.4× at $3.4B (above the bull multiple 14×).

## Non-goals (step 1)

Fetching facts (step 2), writing proposals (step 3), alerts, portfolio risk, scheduling.

## Notes

- The reports' frontmatter says `ticker: RKBL` (typo); the file names and content are RKLB.
- The August report uses ranges, not point inputs, so it is kept as history, not as a test case.
