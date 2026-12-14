# Event-Based Probabilities and Cash-Flow Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Scenario probabilities derived from two named events, and a "required free-cash-flow margin" check per scenario, both shown in report, page and briefing.

**Architecture:** `params` parses an optional `probability_tree`; `engine.evaluate` turns it into probabilities and runs the cash check (pure math in a new `valuation/cashcheck.py`) using new SEC cash-flow facts and a default rate from ^TNX passed in by `Service`. `report` formats both; `services`/`briefing`/`ui` only display.

**Tech Stack:** Python 3.12, pandas, pytest, Streamlit (AppTest). macOS: `.venv/bin/python`.

**Spec:** `docs/superpowers/specs/2026-12-14-probability-tree-and-cash-check-design.md`

## Global Constraints

- All arithmetic in Python; the cash check never changes a value; facts never edit the YAML.
- No new required inputs or settings: `probability_tree` optional; constants built in — long-run growth 3%, fade 10 years, default premium 7 points over ^TNX, warning above 25%.
- A bad or missing rate is never an error: fall back to the default rate, else skip with a note.
- Plain-language Chinese labels in report/page; engine check messages stay English like existing ones.
- Tests never hit the network. Format with `ruff format vibetrader tests ui` (never `.`); `ruff check .` clean.
- Layering: `ui/` imports only `vibetrader.services`, `vibetrader.charts`, `vibetrader.models`.

## Review Focus

- Cash-flow facts from different period ends (e.g. capex from the 10-K, cash flow from the 10-Q) → today's margin not shown, check still runs. Test in Task 3.
- `ev_sales` file with `discount_rate: 0` or none → the check uses the ^TNX default, labelled as default. Test in Task 4.
- No ^TNX stored and no usable rate in the file → check skipped with a note, no error, CLI exit code unchanged. Test in Task 4.
- Target year less than one year after the 12-month revenue (no growth figure) → skipped with a note. Test in Task 4.
- A file with both `probabilities` and `probability_tree` → one clear error, no weighted value. Test in Task 2.

---

### Task 1: Cash-flow facts from SEC

**Files:**
- Modify: `vibetrader/market/facts.py` (`_ttm`, `parse_company_facts`)
- Modify: `vibetrader/valuation/report.py` (`FACT_LABELS`)
- Modify: `tests/fixtures/companyfacts_sample.json`
- Test: `tests/test_facts.py`, `tests/test_valuation_report.py`

**Interfaces:**
- Produces: fact items `"operating_cash_flow_ttm"`, `"capex_ttm"`, `"sbc_ttm"` (same `Fact` shape as `revenue_ttm`).

- [ ] **Step 1: Add fixture rows.** In the sample JSON, add `NetCashProvidedByUsedInOperatingActivities`, `PaymentsToAcquirePropertyPlantAndEquipment`, `ShareBasedCompensation` with the same period layout as the revenue rows (FY 2025, 6M 2025, 6M 2026): values FY −200e6 / 6M-25 −90e6 / 6M-26 −120e6 (cash flow); 100e6 / 40e6 / 60e6 (capex); 50e6 / 20e6 / 30e6 (SBC).
- [ ] **Step 2: Write failing tests**

```python
def test_cash_flow_items_ttm(facts):
    assert facts["operating_cash_flow_ttm"].value == pytest.approx(-200e6 - 120e6 + 90e6)
    assert facts["capex_ttm"].value == pytest.approx(100e6 + 60e6 - 40e6)
    assert facts["sbc_ttm"].value == pytest.approx(50e6 + 30e6 - 20e6)
    assert facts["capex_ttm"].tag == "PaymentsToAcquirePropertyPlantAndEquipment"
    assert facts["sbc_ttm"].period_end == date(2026, 6, 30)
```

Update `test_items_found` to include the three new items. In `test_valuation_report.py`, assert `facts_table` shows rows labelled "近12个月经营现金流", "近12个月资本开支", "近12个月股权激励".

- [ ] **Step 3: Run** `.venv/bin/python -m pytest tests/test_facts.py -q` → FAIL (KeyError).
- [ ] **Step 4: Implement.** Change `_ttm(doc, ticker, cik, tag)` to `_ttm(doc, ticker, cik, tag, item="revenue_ttm")` and pass `item` to `_fact`. Add `CASH_FLOW_TTM = {"operating_cash_flow_ttm": "NetCashProvidedByUsedInOperatingActivities", "capex_ttm": "PaymentsToAcquirePropertyPlantAndEquipment", "sbc_ttm": "ShareBasedCompensation"}` and append `_ttm(...)` for each in `parse_company_facts`. Add `FACT_LABELS` entries (label, plain explanation): 经营现金流 "经营活动带来的现金（负数为流出）"; 资本开支 "购买厂房设备等的支出"; 股权激励 "以股票支付的员工报酬，是股东的真实成本".
- [ ] **Step 5: Run** full suite `.venv/bin/python -m pytest -q` → PASS.
- [ ] **Step 6: Commit** `feat: store 12-month operating cash flow, capex and stock pay from SEC facts`.

### Task 2: Probability tree

**Files:**
- Modify: `vibetrader/valuation/params.py`, `vibetrader/valuation/engine.py` (`_probabilities`)
- Test: `tests/test_valuation_params.py`, `tests/test_valuation_engine.py`

**Interfaces:**
- Produces: `params.TreeStep(event: str, p: float)` (frozen dataclass); `ValuationFile.probability_tree: tuple[TreeStep, TreeStep] | None = None` (order: avoid_bear, bull_if). `ValuationResult.scenarios["probability"]` filled from the tree.

- [ ] **Step 1: Write failing tests**

```python
# test_valuation_params.py — YAML block:
# probability_tree:
#   avoid_bear: {event: "Neutron 2027 年底前完成首飞", p: 70%}
#   bull_if: {event: "Neutron 2028 年稳定发射", p: 35%}
def test_probability_tree_parsed(tmp_path): ...
    assert vf.probability_tree == (TreeStep("Neutron 2027 年底前完成首飞", 0.70), TreeStep("Neutron 2028 年稳定发射", 0.35))

def test_probability_tree_needs_event_and_p(tmp_path):
    # bull_if without event → ValuationError mentioning "probability_tree.bull_if.event"

# test_valuation_engine.py
def test_tree_gives_probabilities(vf):
    r = evaluate(replace(vf, probability_tree=(TreeStep("a", 0.7), TreeStep("b", 0.35))), 72.0, TODAY, TODAY)
    p = dict(zip(r.scenarios["scenario"], r.scenarios["probability"], strict=True))
    assert p == pytest.approx({"bear": 0.30, "base": 0.455, "bull": 0.245})
    assert r.weighted == pytest.approx(0.30 * 13.6 + 0.455 * 45.714 + 0.245 * 104.242, abs=0.01)

def test_tree_and_probabilities_together_is_error(vf): ...  # error contains "probabilities and probability_tree"; weighted is None
def test_tree_p_outside_range_is_error(vf): ...  # p=1.2 → error "probability_tree: p must be between 0% and 100%"
```

- [ ] **Step 2: Run** → FAIL (ImportError TreeStep).
- [ ] **Step 3: Implement** parsing (`r.number` for `p`, both keys required, `event` non-empty text) and in `_probabilities`: both given → error, return None; any `p` outside [0, 1] → error, None; else bear = 1 − p₁, base = p₁(1 − p₂), bull = p₁p₂.
- [ ] **Step 4: Run** full suite → PASS.
- [ ] **Step 5: Commit** `feat: scenario probabilities from a two-event probability tree`.

### Task 3: Cash-check math

**Files:**
- Create: `vibetrader/valuation/cashcheck.py`
- Test: `tests/test_cashcheck.py`

**Interfaces:**
- Produces:
  - `LONG_RUN_GROWTH = 0.03`, `FADE_YEARS = 10`, `DEFAULT_PREMIUM = 0.07`, `HIGH_MARGIN = 0.25`
  - `required_margin(value: float, revenue: float, growth: float, rate: float, segment_revenue: float = 0.0) -> float` — `value` is the undiscounted multiple value; year 1 = target year (core `revenue`, `segment_revenue`); core growth in year k+1 is gₖ = growth − (growth − 3%)·k/10 for k = 1…10, segment grows 3%; years 1–11 explicit, then a growing perpetuity at 3% from year 11's revenue; returns value ÷ PV(revenue stream). Raises `ValueError` if rate ≤ 3%.
  - `fcf_margin_now(facts: dict[str, Fact]) -> tuple[float, date] | None` — (operating_cash_flow_ttm − capex_ttm − sbc_ttm) ÷ revenue_ttm and the shared period end; None unless all four exist with the same `period_end` and revenue > 0.

- [ ] **Step 1: Write failing tests**

```python
def test_constant_growth_is_a_growing_perpetuity():
    # growth already 3%: PV of 100 growing 3% at 10% = 100 / 0.07
    assert required_margin(100 / 0.07 * 0.10, 100.0, 0.03, 0.10) == pytest.approx(0.10)

def test_segment_counts_as_revenue_at_long_run_growth():
    assert required_margin(150 / 0.07 * 0.10, 100.0, 0.03, 0.10, segment_revenue=50.0) == pytest.approx(0.10)

def test_faster_growth_needs_lower_margin():
    assert required_margin(1000, 100, 0.40, 0.12) < required_margin(1000, 100, 0.10, 0.12)

def test_rate_must_exceed_long_run_growth():
    with pytest.raises(ValueError): required_margin(1000, 100, 0.2, 0.03)

def test_fcf_margin_now_and_mismatched_periods():
    # facts: revenue 1000 / ocf -100 / capex 50 / sbc 50, all 2026-09-30 → (-0.20, date(2026, 9, 30))
    # capex with period_end 2025-12-31 → None
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_cashcheck.py -q` → FAIL.
- [ ] **Step 3: Implement** the two functions as specified.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: required free-cash-flow margin math`.

### Task 4: Cash check in the engine

**Files:**
- Modify: `vibetrader/valuation/engine.py`
- Test: `tests/test_valuation_engine.py`

**Interfaces:**
- Consumes: Task 3 functions; `ValuationResult.growth` (existing, per scenario).
- Produces:
  - `@dataclass(frozen=True) CashCheck: margin: float; rate: float; rate_is_default: bool`
  - `evaluate(..., facts=None, tnx: float | None = None)` — `tnx` is the latest ^TNX close in percent (e.g. 4.93).
  - `ValuationResult.cash: dict[str, CashCheck]` (default empty), `cash_note: str | None` — one of `"model"` (no target-year revenue: `ev_ebitda`, `yield_ebitda`), `"facts"` (no revenue_ttm), `"too_close"` (no growth figure), `"rate"` (no usable rate); `fcf_now: tuple[float, date] | None`; `tnx: float | None` (the value passed in, for the report's default-rate label).
  - Value per scenario: `revenue × ev_sales + segment_revenue × segment_ev_sales` (missing segment = 0); same for `risk_adjusted_revenue` (success case, no `success_rate`).
  - Rate: scenario `discount_rate` if present and > 3%, else `tnx / 100 + DEFAULT_PREMIUM` (rate_is_default=True), else note `"rate"`.
  - Warning when a margin > 25%: `"cash-flow check: bull needs a lasting 31% free-cash-flow margin (few companies keep more than 25%)"` (list every such scenario, one check).

- [ ] **Step 1: Write failing tests** (RKLB fixture with `tmp_path` facts dicts built like `tests/test_valuation_report.py` does):
  - `test_cash_check_uses_file_rate`: scenario discount_rate 12% → `r.cash["base"].rate == 0.12`, not default; margin equals `required_margin(...)` called with the same inputs.
  - `test_cash_check_default_rate_from_tnx`: no/zero discount_rate, `tnx=4.93` → rate 0.1193, `rate_is_default`.
  - `test_cash_check_skipped_without_rate`: no discount_rate, `tnx=None` → `cash == {}`, `cash_note == "rate"`, no error-level checks added.
  - `test_cash_check_skipped_for_yield_model` → note `"model"`; `test_cash_check_needs_growth` (target year < 1 year after revenue period) → `"too_close"`; no revenue_ttm → `"facts"`.
  - `test_high_margin_warns`: a bull case with tiny revenue growth and a big multiple → warning containing "free-cash-flow margin".
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `_cash_check(vf, growth, facts, tnx, checks)` and wire into `evaluate`.
- [ ] **Step 4: Run** full suite → PASS (existing callers pass no `tnx`).
- [ ] **Step 5: Commit** `feat: cash-flow check per scenario in the valuation engine`.

### Task 5: Report, service, briefing, page

**Files:**
- Modify: `vibetrader/valuation/report.py`, `vibetrader/services.py`, `vibetrader/valuation/briefing.py`, `ui/views/valuation.py`
- Test: `tests/test_valuation_report.py`, `tests/test_services.py`, `tests/test_briefing.py`, `tests/test_ui.py`

**Interfaces:**
- Consumes: `ValuationResult.cash`, `cash_note`, `fcf_now`; `ValuationFile.probability_tree`.
- Produces:
  - `report.tree_lines(vf, result) -> list[str]`: `["避免熊市：{event}（{p₁:.0%}）→ 熊市 {bear:.1%}", "若做到，再实现牛市：{event}（{p₂:.0%}）→ 牛市 {bull:.1%}，基准 {base:.1%}"]`; `[]` without a tree.
  - `report.cash_lines(vf, result) -> list[str]`: per scenario `"{熊市|基准|牛市}：值 {value} 需要 {target_year} 年起长期保持 {m:.0%} 的自由现金流率（折现率 {r:.1%}{，默认：10 年期美债 {tnx}% + 7 个百分点}）"`, then `"目前：{now:.0%}（近 12 个月，截至 {date}；经营现金流 − 资本开支 − 股权激励）"` when `fcf_now`; or one skip line by note: model → `"{model label}没有目标年度收入，暂不适用。"`, facts → `"还没有财报收入数据（运行 python -m vibetrader.update）。"`, too_close → `"目标年度离最新财报不足一年，无法计算增长。"`, rate → `"没有可用的折现率（参数文件未给出且没有 10 年期美债数据）。"`. The default-rate label uses `result.tnx`.
  - `render_report`: tree lines under "概率加权估值" as "概率来自两个事件："; cash lines after the reality check under "现金流检验（只作对照，不改变估值）："; plus a one-line method note: "做法：把情景价值看作 2027 年底的企业价值，倒推公司从 2028 年起需要长期保持的自由现金流率；增长从情景增速逐年降到 3%（10 年）。" using `target_year − 1` / `target_year`.
  - `Service.valuation`: read the latest ^TNX close from the store (`snapshot.close_on_or_before`, None if absent) and pass `tnx=`; `ValuationView` gains `tree: list[str]`, `cash: list[str]` (defaults empty).
  - `briefing.render_briefing` section 6: when the file has a tree, first lines `"- 概率事件（每次更新都要重新评估）：避免熊市「{event}」{p:.0%}；牛市条件「{event}」{p:.0%}"`.
  - Page: after the scenario narratives, `st.markdown("**概率来自两个事件**")` + tree lines (only with a tree); after "Reality check", `st.subheader("现金流检验")` + caption "只作对照，不改变估值" + cash lines.

- [ ] **Step 1: Write failing tests**: `tree_lines` exact strings for (0.7, 0.35); `cash_lines` contains "长期保持" and "默认：10 年期美债 4.93% + 7 个百分点" when default; skip line for a `yield_ebitda` file; `render_report` contains "现金流检验（只作对照，不改变估值）"; service test with a stored ^TNX row → `view.cash` non-empty; briefing contains "概率事件"; AppTest on RKLB fixture shows subheader "现金流检验".
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** as specified.
- [ ] **Step 4: Run** full suite and `ruff check .` → PASS.
- [ ] **Step 5: Commit** `feat: show probability tree and cash-flow check in report, page and briefing`.

### Task 6: Skill and docs

**Files:**
- Modify: `.claude/skills/scenario-valuation/SKILL.md` (§4b rules), `CLAUDE.md` (Valuation, market-series and SEC facts lines)

- [ ] **Step 1:** SKILL.md §4b rules, add: prefer `probability_tree` (two events: what avoids the bear case; given that, what makes the bull case) over bare `probabilities` for new files; every update re-assesses both events with evidence and states old → new `p`; a cash-flow-check warning (> 25%) must be answered in the proposal (why the margin is achievable, or lower revenue/multiple). Add the tree to the YAML example if one exists.
- [ ] **Step 2:** CLAUDE.md: market series line → "evidence only, never auto-applied to parameters; ^TNX + 7 points is the default rate inside the cash-flow check, which never changes a value"; Valuation line → mention `probability_tree` and `cashcheck.py`; SEC facts line → add the three cash-flow items.
- [ ] **Step 3:** `.venv/bin/python -m pytest -q` → PASS; commit `docs: skill and CLAUDE.md for probability tree and cash-flow check`.

### After the plan (not code; owner approval)

RKLB proposal per the skill: `research/RKLB/proposals/<date>-valuation.yaml` + `-proposal.md` replacing 30/45/25 with a tree whose events and `p` are justified from our own evidence, and reporting the first cash-flow check. Stop for approval.
