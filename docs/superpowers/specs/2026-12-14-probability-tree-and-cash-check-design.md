# Event-Based Probabilities and Cash-Flow Check — Design

Date: 2026-12-14. Status: approved by owner 2026-12-14 (including the four calls at the end).
Follows: `2026-12-09-valuation-engine-design.md`, `2026-12-09-sec-facts-design.md`,
`2026-12-11-valuation-update-workflow-design.md`.

## Intent

Two weaknesses surfaced by comparing our RKLB valuation with the Northwise report (2026-12-05):

1. **Scenario probabilities are a bare judgement** (RKLB 30/45/25). Nobody can check them, and nothing says
   which news should move them. Northwise derives its weights from two named events (Neutron flies in 2027: 72%;
   a paid mission if it flies: 25%). Tying weights to events the owner can watch makes them auditable and tells
   each update what to re-check.
2. **No cash-flow cross-check.** The skill requires at least one cross-check; RKLB has none. A sales multiple can
   drift away from what the business could ever earn in cash. Northwise's own cash-flow method gave $27 against
   its $55 headline, which is exactly the kind of gap that should be visible.

Rule from the owner (memory: external reports improve the method, not the numbers): adopt the ideas, not
Northwise's figures, multiples or 80/20 blend.

## Goals

### 1. Probabilities from two events (`probability_tree`)

Optional YAML block, used instead of `probabilities`:

```yaml
probability_tree:
  avoid_bear: {event: "Neutron 2027 年底前完成首飞", p: 70%}
  bull_if:    {event: "Neutron 2028 年进入稳定发射节奏（≥ 4 次）", p: 35%}
```

- Engine computes, in Python: bear = 1 − p₁; bull = p₁ × p₂; base = p₁ × (1 − p₂). These become the scenario
  probabilities everywhere probabilities are used today (weighted value, report, page).
- Checks (errors): both `probabilities` and `probability_tree` given; a `p` outside 0–100%; a missing `event`
  text or `p`.
- Report and page show the tree in plain words, e.g.
  "避免熊市：Neutron 2027 年底前完成首飞（70%）→ 熊市 30%；若做到，再实现牛市：…（35%）→ 牛市 24.5%，基准 45.5%".
- `--changes` briefing lists the two events with their current `p` in its "to verify" section, so every update
  re-checks them against the new filings and news.
- Plain `probabilities:` keeps working unchanged (CRCL keeps 30/50/20 until its own next update).

### 2. Cash-flow check, worked backwards ("check only")

For each scenario, the engine answers: *to be worth what the scenario says, what lasting free-cash-flow margin
must the company earn?* It is shown beside the scenarios and never changes any value.

**Data (all already fetched with company facts; only new items are stored):**

| New fact item | XBRL tag | Use |
|---|---|---|
| operating cash flow, 12 months | `NetCashProvidedByUsedInOperatingActivities` | today's margin |
| capital spending, 12 months | `PaymentsToAcquirePropertyPlantAndEquipment` | today's margin |
| stock-based pay, 12 months | `ShareBasedCompensation` | today's margin |

12-month values use the same method as `revenue_ttm` (`_ttm`, generalised to any duration tag and item name).
Verified 2026-12-14: RKLB and CRCL both report all three (RKLB 6 fiscal years + 9M 2026; CRCL 3 + 9M 2026).
Today's free-cash-flow margin = (operating cash flow − capital spending − stock-based pay) ÷ 12-month revenue,
stock-based pay subtracted because it is a real cost to shareholders (same judgement as the CRCL valuation).
Shown only when all four come from the same period end.

**Method (per scenario, models with a target-year `revenue`: `ev_sales`, `risk_adjusted_revenue`):**

- Value V = what the multiple says before discounting: `revenue × ev_sales (+ segment_revenue × segment_ev_sales)`.
  A forward multiple on target-year revenue is what the market pays at the **end of the year before** the target
  year (the rule behind RKLB's approved `years: 1`), so V is a value at end-(target year − 1) and the first cash
  flow is the target year itself (t = 1 → target-year revenue × m). This holds whatever `years` a file uses. For `risk_adjusted_revenue` this is the success
  case (before `success_rate`). Net debt and the discount to today are left out on both sides, so cash burn in the
  years before the target year (already in the scenario's net debt) is not counted twice.
- Revenue after the target year: g₀ = the scenario's own yearly growth from today's 12-month revenue to the
  target-year revenue (the reality-check number). Growth in the k-th year after the target year is
  gₖ = g₀ − (g₀ − 3%) × k / 10 for k = 1…10 (so year 10 grows at 3%), then 3% for ever (closing value at year 11
  onward by the growing-perpetuity formula). If g₀ < 3% the same formula moves growth up to 3%. A second business (`segment_revenue`) grows at 3% from the start.
- Required margin m solves: V = Σ (revenue in year t × m) ÷ (1 + r)ᵗ, t = 1 (target year), 2, … with the
  closing value above. m enters linearly, so it is exact (one division). The figures in the output example below
  are illustrations, not test targets; tests use a small hand-checked series.
- Discount rate r: the scenario's `discount_rate` when it is present and above 3%; otherwise the latest stored
  10-year Treasury yield (^TNX) + 7 percentage points, labelled "默认：10 年期美债 4.93% + 7 个百分点". This is
  the only use of a market series in a computed number, allowed because the check never changes a value;
  CLAUDE.md's "evidence only, never auto-applied" line is updated to say so. No usable rate (no ^TNX stored and
  none in the file) → the check is skipped with an info line; it is never an error, so the CLI exit code and the
  briefing's error list are unaffected.
- Built-in constants (no settings): long-run growth 3%, fade 10 years, default premium 7 points, warning above
  25% (few companies keep a free-cash-flow margin above 25% for long).

**Output, plain words, in the report (after the reality check) and on the page:**

- "现金流检验：基准情景值 $30.49，需要公司在 2028 年后长期保持 12% 的自由现金流率；目前为 −30%（近 12 个月）。"
- Warning (check list) when a scenario needs more than 25%; info line when today's facts are missing ("no
  cash-flow facts yet: run Update").
- Skipped with one plain line for models without a target-year revenue (`ev_ebitda`, `yield_ebitda`), e.g.
  "现金流检验：收益率驱动模型没有目标年度收入，暂不适用。" — and when TTM revenue is missing or the scenario's
  growth cannot be computed (target year under one year away).

### 3. Skill and workflow

- `scenario-valuation` SKILL.md §4b: when a file uses `probability_tree`, every update re-assesses both events
  (filings, news) and states old → new `p` with the evidence; prefer the tree over bare probabilities for new
  files. A cash-flow-check warning must be addressed in the proposal (why the margin is achievable, or lower the
  multiple / revenue).
- After the code: an RKLB proposal (`research/RKLB/proposals/<date>-*`) switching 30/45/25 to a tree with the
  events and `p` justified from our own evidence (8-K 10/14 Neutron delay, 10-Q, news), plus the first cash-flow
  check result. Owner approves as usual.

## Non-goals

- Blending the cash-flow result into any value (owner chose "check only").
- A forward cash-flow valuation with typed margins or yearly cash flows (approaches B and C).
- Cash-flow check for `ev_ebitda` / `yield_ebitda` models (CRCL) in this step.
- Trees with more than two events, or events that feed parameters (dates, revenue) rather than weights.
- Fetching probabilities from anywhere: `p` is always the owner's judgement, evidenced in proposals.

## Constraints

- All arithmetic in Python; facts never edit the YAML; no new required inputs or settings (both blocks
  optional, constants built in); plain-language labels; tests never hit the network (fixture company facts gain
  the three cash-flow tags).
- Layering unchanged: engine computes, `report`/`services` format, `ui/views/valuation.py` only displays.

## Approaches considered

- **Probabilities:** (a) two-event ladder — chosen: two questions cover the RKLB case and stay readable;
  (b) free-form formulas per scenario — flexible but unreadable for the owner; (c) keep bare judgement — the
  weakness we are fixing.
- **Cash check:** (A) required margin worked backwards — chosen by owner: no new inputs, answer is a margin that
  can be compared with today and with what companies sustain; (B) forward value from an assumed margin — adds
  three inputs to maintain; (C) typed yearly cash flows — heaviest, spreadsheet-like.
- **Use of the result:** check only — chosen by owner; blending (as Northwise's 80/20) needs an arbitrary weight.

## Left to the builder

- Exact data shapes (`ValuationResult` fields, `ValuationView` fields), report placement wording, page layout of
  the two new pieces (keep it to a short block; the page redesign is a separate, later project).
- How the default discount rate reaches the engine (e.g. `evaluate(..., market_rate=)` from the service).
- Test fixtures and cases (including: tree arithmetic, both-blocks error, margin solved exactly against a
  hand-checked series, skipped models, missing facts, r ≤ 3%).

## Calls made after the builder check (owner to confirm while reading)

1. Timing: V is a value one year before the target year; the first cash flow is the target year (consistent with
   the approved RKLB discount rule).
2. Fade: gₖ = g₀ − (g₀ − 3%) × k/10, k = 1…10, then 3%.
3. A bad or missing rate never raises an error: the check falls back to the default rate or is skipped (info).
4. ^TNX + 7 points as the default rate inside the check only; CLAUDE.md wording updated.
