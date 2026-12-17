# Quality check (质量体检) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Six fundamentals measures per US company, built from SEC XBRL facts. They are shown as a new 个股 tab 质量体检 and a 质量 column on 总览.

**Architecture:**
- `market/facts.py` extracts a few more 12-month items and a five-year-old share count, with split/SPAC jump handling.
- A new pure module `analysis/quality.py` turns a facts dict into six graded measures plus a summary string.
- `Service` exposes `quality(ticker)` and adds the overview column. Facts are fetched for every known ticker: held, valued, red-lined and watched.
- `ui/` adds the tab and the column label.

**Tech Stack:** Python 3.12, pandas, Streamlit 1.68 (AppTest), SQLite store, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-17-quality-check-design.md`

## Global Constraints

- **Branch:** work on `feat/quality-check`, never on `main`.
- **Tests:** never hit the network. Use `FakeProvider` and `FakeEvents` with hand-made `Fact`s or companyfacts dicts.
- **Missing data:**
  - Missing data is ⚪ 没有数据 with a reason. Never 0, never green.
  - Profit-based measures (3 and 4) on loss-makers are ⚪ 不适用（还在亏损）.
- **Same period:** amounts combined in one measure must share `period_end`. If they don't, the measure is ⚪ "数据期间不一致".
- **Standards** are fixed in code with no settings. Inclusive bounds:

  | Measure | 🟢 | 🟡 | 🔴 |
  |---|---|---|---|
  | 毛利率 | ≥ 40% | ≥ 20% | otherwise |
  | 自由现金流率 | ≥ 5% | ≥ 0 | otherwise |
  | 利润含金量 | ≥ 1.0 | ≥ 0.7 | otherwise |
  | 利息覆盖 | ≥ 5 | ≥ 2 | otherwise |
  | 5 年股本变化 | ≤ +10% | ≤ +50% | otherwise |
  | 收入增长 | ≥ 20% | ≥ 0 | otherwise |
- **Language:**
  - All user-visible text is Chinese. Tickers, tag names and numbers may stay.
  - Service frames keep English column names; the UI labels them in Chinese.
- **Layering:** `ui/` imports only `vibetrader.services`, `vibetrader.charts`, `vibetrader.models` and `ui.common`. Nothing in `vibetrader/` imports Streamlit.
- **No side effects:** quality never changes valuations, red lines, reports or the briefing. `report.FACT_LABELS` is untouched, so the new facts do not appear in the facts table.
- **Formatting:** run `ruff format vibetrader tests ui` only, never `ruff format .`.

## Review Focus

1. **Stocks with a split in the share history** (e.g. AMZN/GOOGL in 2022). Expect no +1,900% red. The comparison restarts after the jump and the text says "之前有拆股或合并上市". Covered in Task 1, `test_share_history_restarts_after_split`.
2. **Foreign filer with an IFRS-only companyfacts** (fetch OK, zero facts stored). Expect the tab and 总览 to say 没有 SEC 财报数据, not "获取失败". Covered in Task 3, `test_quality_foreign_filer_says_no_sec_data`.
3. **Loss-making company** (net income and operating income ≤ 0). Expect ⚪ 不适用 on measures 3 and 4, never red. 总览 counts only applicable measures. Covered in Task 2, `test_loss_maker_profit_measures_not_applicable` and `test_summary_counts_only_applicable`.
4. **Facts stored before this feature** (no new items). Expect them refetched once, then not on every run. Covered in Task 1, `test_facts_due_when_income_items_missing`.
5. **Mismatched periods** (e.g. a fresh 10-Q revenue but an operating cash flow ending a quarter earlier). Expect ⚪, not a wrong ratio. Covered in Task 2, `test_mismatched_periods_unknown`.

---

### Task 1: More SEC facts (12-month income items, share count about 5 years earlier)

**Files:**
- Modify: `vibetrader/market/facts.py`
- Modify: `vibetrader/update.py` (`_facts_due`)
- Test: `tests/test_facts.py`, `tests/test_update.py`

**Interfaces:**
- Produces new `Fact.item` names, each present only when reported:
  - `gross_profit_ttm`, `cost_of_revenue_ttm`, `operating_income_ttm`, `net_income_ttm`, `interest_expense_ttm`: all USD, built with the existing `_ttm`.
  - `shares_outstanding_5y`: cover-page total (all classes) about 5 years before the latest cover. `period_end` is that cover's date.
  - `shares_history_break`: present only when a jump was found. `value` = the jump ratio (new ÷ old); `period_end` = the first cover after the jump.

- [ ] **Step 0: Branch and commit the spec**

```bash
git checkout -b feat/quality-check
git add docs/superpowers/specs/2026-12-17-quality-check-design.md docs/superpowers/plans/2026-12-17-quality-check.md
git commit -m "docs: quality check design and plan"
```

- [ ] **Step 1: Write the failing tests** in `tests/test_facts.py`. Reuse `_cover`, `_rev` and `_doc`; extend `_doc` with an `extra: dict[str, list]` of us-gaap tag → USD rows.

```python
def test_income_items_ttm():
    rows = lambda v: [_rev("2025-01-01", "2025-12-31", v, "10-K")]
    doc = _doc(revenue=rows(1000), extra={
        "GrossProfit": rows(400), "CostOfRevenue": rows(600), "OperatingIncomeLoss": rows(150),
        "NetIncomeLoss": rows(100), "InterestExpense": rows(30)})
    f = facts_by_item(parse_company_facts("X", doc))
    assert [f[k].value for k in ("gross_profit_ttm", "cost_of_revenue_ttm", "operating_income_ttm",
                                 "net_income_ttm", "interest_expense_ttm")] == [400, 600, 150, 100, 30]

def test_interest_expense_fallback_tag():
    doc = _doc(extra={"InterestExpenseNonoperating": [_rev("2025-01-01", "2025-12-31", 12, "10-K")]})
    assert facts_by_item(parse_company_facts("X", doc))["interest_expense_ttm"].value == 12

def test_cost_of_goods_fallback_tag():
    doc = _doc(extra={"CostOfGoodsAndServicesSold": [_rev("2025-01-01", "2025-12-31", 70, "10-K")]})
    assert facts_by_item(parse_company_facts("X", doc))["cost_of_revenue_ttm"].value == 70

def _quarterly_covers(start_year: int, end_year: int, val, accn="c") -> list[dict]:
    # one cover per quarter-end; val: callable(year, month) -> count
    return [_cover(f"{y}-{m:02d}-28", val(y, m), f"{accn}{y}{m}") for y in range(start_year, end_year + 1)
            for m in (2, 5, 8, 11)]

def test_share_count_five_years_earlier():
    doc = _doc(covers=_quarterly_covers(2019, 2026, lambda y, m: 100 + (y - 2019)))
    f = facts_by_item(parse_company_facts("X", doc))
    old = f["shares_outstanding_5y"]
    assert 4.5 * 365 <= (date(2026, 11, 28) - old.period_end).days <= 5.5 * 365
    assert "shares_history_break" not in f

def test_share_history_restarts_after_split():
    # 20:1 split between 2022-05 and 2022-08
    covers = _quarterly_covers(2019, 2026, lambda y, m: 50 if (y, m) < (2022, 8) else 1000 + y)
    f = facts_by_item(parse_company_facts("X", _doc(covers=covers)))
    assert f["shares_outstanding_5y"].period_end == date(2022, 8, 28)
    assert f["shares_history_break"].period_end == date(2022, 8, 28)
    assert f["shares_history_break"].value == pytest.approx((1000 + 2022) / 50)

def test_reverse_split_also_restarts():
    covers = _quarterly_covers(2019, 2026, lambda y, m: 1000 if y < 2023 else 100)
    f = facts_by_item(parse_company_facts("X", _doc(covers=covers)))
    assert f["shares_outstanding_5y"].period_end == date(2023, 2, 28)

def test_share_history_under_two_years_after_jump_absent():
    covers = _quarterly_covers(2019, 2026, lambda y, m: 40 if y < 2025 else 400)  # SPAC-like jump in 2025
    f = facts_by_item(parse_company_facts("X", _doc(covers=covers)))
    assert "shares_outstanding_5y" not in f and "shares_history_break" in f
```

In `tests/test_update.py`, following `test_facts_due_when_quarterly_history_missing`:

```python
def test_facts_due_when_income_items_missing(store):
    # facts fetched just now with revenue_ttm and revenue_q1 but none of the income items → due
    # after storing operating_income_ttm too → not due
```

- [ ] **Step 2: Run them and watch them fail**

Run: `.venv/Scripts/python -m pytest tests/test_facts.py tests/test_update.py -q`
Expected: the new tests FAIL with KeyError / AssertionError. The existing tests pass.

- [ ] **Step 3: Implement in `vibetrader/market/facts.py`**
  - Add `INCOME_TTM` (same shape as `CASH_FLOW_TTM`). Tag order = preference:
    - `gross_profit_ttm`: `["GrossProfit"]`
    - `cost_of_revenue_ttm`: `["CostOfRevenue", "CostOfGoodsAndServicesSold"]`
    - `operating_income_ttm`: `["OperatingIncomeLoss"]`
    - `net_income_ttm`: `["NetIncomeLoss"]`
    - `interest_expense_ttm`: `["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"]`
  - Parse `INCOME_TTM` in `parse_company_facts` exactly like `CASH_FLOW_TTM`.
  - Add `FIVE_YEARS_MAX_DAYS = 2009` (5.5 years), `FIVE_YEARS_MIN_DAYS = 730` and `SHARE_JUMP = 1.8`.
  - Add `_shares_long_ago(doc, ticker, cik) -> list[Fact]`:
    1. Build the cover totals: one per `end`, latest `filed`, summed over classes of the same accession via `_cover_total`. Sort by `end`.
    2. Find the last consecutive pair whose ratio is ≥ `SHARE_JUMP` or ≤ 1/`SHARE_JUMP`. Covers before it are dropped, and a `shares_history_break` Fact (ratio, first cover after it) is emitted.
    3. Among the remaining covers aged ≤ `FIVE_YEARS_MAX_DAYS` before the latest, take the oldest. If it is aged ≥ `FIVE_YEARS_MIN_DAYS`, emit `shares_outstanding_5y` with tag `dei:EntityCommonStockSharesOutstanding`.

- [ ] **Step 4: Implement in `vibetrader/update.py` `_facts_due`.** Add the rule: `"revenue_ttm" in items` and none of `{"gross_profit_ttm", "operating_income_ttm", "net_income_ttm"}` → due. Comment: fetched before the quality items existed.

- [ ] **Step 5: Run the tests and watch them pass**

Run: `.venv/Scripts/python -m pytest -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add vibetrader/market/facts.py vibetrader/update.py tests/test_facts.py tests/test_update.py
git commit -m "feat: SEC facts for the quality check (income items, share count five years back)"
```

---

### Task 2: The quality measures (pure)

**Files:**
- Create: `vibetrader/analysis/quality.py`
- Test: `tests/test_quality.py`

**Interfaces:**
- Consumes: the `Fact` items from Task 1, plus the existing items `revenue_ttm`, `operating_cash_flow_ttm`, `capex_ttm`, `sbc_ttm`, `shares_outstanding`, `debt` and `revenue_q1`…`revenue_q8`.
- Produces:

```python
QualityState = Literal["ok", "near", "hit", "na", "unknown"]
QUALITY_ICONS = {"ok": "🟢", "near": "🟡", "hit": "🔴", "na": "⚪", "unknown": "⚪"}

@dataclass(frozen=True)
class Measure:
    label: str      # 毛利率 / 自由现金流率 / 利润含金量 / 利息覆盖 / 5 年股本变化 / 收入增长
    state: QualityState
    value: str      # "70%", "1.4", "4.1×", "+4%（5.2 年）", "不适用（还在亏损）", "没有数据"
    standard: str   # "≥ 40%", "≥ 5%", "≥ 1.0", "≥ 5×", "≤ +10%", "≥ 20%"
    note: str       # the plain sentence from the spec, plus the reason for ⚪ when there is one

def measures(facts: dict[str, Fact]) -> list[Measure]   # always six, in the spec's order
def quality_summary(ms: list[Measure]) -> str          # "🟡 3/5"; no applicable measure → "⚪ 没有数据"
```

- [ ] **Step 1: Write the failing tests** in `tests/test_quality.py`. Use a helper `F(item, value, end=date(2026, 9, 30))` that builds a `Fact`, and `healthy()` that returns a facts dict where all six are green:
  - revenue 1000
  - gross profit 500
  - OCF 200, capex 50, SBC 20
  - net income 150
  - operating income 180, interest 10
  - shares 105 now vs 100 at a cover 5 years earlier
  - revenue q1–q4 = 300 each, q5–q8 = 200 each

  Tests (each asserts on `state` and, where given, on `value`):
  - `test_all_green` → six `ok`; `quality_summary` == `"🟢 6/6"`.
  - `test_gross_margin_bands`: 0.40 → ok, 0.39 → near, 0.20 → near, 0.19 → hit.
  - `test_gross_margin_from_cost_of_revenue`: no gross_profit_ttm, cost 700 → value "30%", near.
  - `test_gross_margin_missing` → unknown, value "没有数据".
  - `test_fcf_negative_is_red`: OCF 10, capex 100 → hit.
  - `test_loss_maker_profit_measures_not_applicable`: net income −5, operating income −20 → measures 3 and 4 are `na` with value "不适用（还在亏损）".
  - `test_no_debt_no_interest_is_green`: no interest, no debt → ok, and the note contains "没有借款或利息支出".
  - `test_interest_missing_with_debt_unknown` → unknown.
  - `test_share_growth_bands`: +10% over 5 years → ok, +11% → near, +51% → hit.
  - `test_share_growth_short_history_scaled`: +25% over 2.5 years → the five-year equivalent is (1.25)^(5/2.5)−1 = 56% → hit, and the value shows "（2.5 年）".
  - `test_share_growth_after_break_says_so`: a `shares_history_break` is present → the value contains "之前有拆股或合并上市".
  - `test_revenue_growth_needs_eight_quarters`: q8 missing → unknown.
  - `test_revenue_growth_bands`: +20% → ok, −1% → hit.
  - `test_mismatched_periods_unknown`: OCF `period_end` a quarter before net income → measure 3 unknown, and the note contains "数据期间不一致".
  - `test_summary_counts_only_applicable`: states [ok, ok, na, na, near, hit] → `"🟡 2/4"`.
  - `test_summary_icon_rule`: 4 of 5 green and none red → 🟢; 2 of 4 red → 🔴; [ok, hit, ok, ok, ok] → 🟡.
  - `test_summary_nothing_applicable` → `"⚪ 没有数据"`.
  - `test_messages_are_chinese`: every `note` contains CJK characters and no ASCII word longer than 3 letters except tags/tickers.

- [ ] **Step 2: Run them and watch them fail**

Run: `.venv/Scripts/python -m pytest tests/test_quality.py -q`
Expected: FAIL with ModuleNotFoundError.

- [ ] **Step 3: Implement `vibetrader/analysis/quality.py`.** One small function per measure, then `measures()` collects them.
  - **Share change, short history:** grade on the five-year equivalent `(1+g)^(5/years) − 1`, but show the actual change and the years (one decimal) in `value`. This is a ruling beyond the spec: it compares young companies fairly.
  - **Summary icon rule** (from the spec): 🟢 when green ≥ 80% of applicable and no red; 🔴 when red ≥ half of applicable; otherwise 🟡.

- [ ] **Step 4: Run the tests and watch them pass**

Run: `.venv/Scripts/python -m pytest tests/test_quality.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add vibetrader/analysis/quality.py tests/test_quality.py
git commit -m "feat: quality measures (six fundamentals checks, pure functions)"
```

---

### Task 3: Service — quality view, overview column, facts for every known ticker

**Files:**
- Modify: `vibetrader/services.py`, `vibetrader/update.py` (`main`)
- Test: `tests/test_services.py`

**Interfaces:**
- Consumes: `measures`, `quality_summary` and `Measure` from Task 2.
- Produces:

```python
@dataclass(frozen=True)
class QualityView:
    ticker: str
    measures: list[Measure]   # empty when reason is set
    as_of: date | None        # newest period_end among the facts used
    form: str | None          # form of that fact, e.g. "10-Q"
    reason: str | None        # Chinese sentence: why there is no check

Service.quality(ticker: str) -> QualityView
OVERVIEW_COLUMNS gains "quality" right after "thesis" (WATCH_COLUMNS follows automatically)
```

- [ ] **Step 1: Write the failing tests** in `tests/test_services.py`:
  - `test_quality_from_stored_facts`: store a healthy fact set for MSFT → `svc.quality("msft")` has six measures, `reason is None`, and `as_of` = the facts' period_end.
  - `test_quality_foreign_filer_says_no_sec_data`: `replace_facts("NOK", [])` plus an ok fetch-log row `"NOK facts"` with message "no US-GAAP facts (foreign filer or no XBRL data)" → `reason` contains "没有 SEC 财报数据". Use the same store call the update job uses to record that row.
  - `test_quality_not_fetched_yet`: no facts and no fetch row → `reason` contains "还没有".
  - `test_overview_quality_column`: a held ticker with facts → the overview `holdings["quality"]` cell starts with an icon and contains "/". A watched ticker with no facts → "—". A foreign one (ok fetch, no facts) → "—（无 SEC 数据）".
  - `test_update_fetches_facts_for_every_known_ticker`: rewrite `test_update_fetches_facts_for_valuation_tickers_only`. The held AAPL and watched AMZN now have `"AAPL facts"` / `"AMZN facts"` fetch rows.
  - Adjust the tests that assert `NO_VALUATION_FACTS`. `facts()` without facts now returns `self._facts_note(tk)`. Remove the constant.

- [ ] **Step 2: Run them and watch them fail**

Run: `.venv/Scripts/python -m pytest tests/test_services.py -q`
Expected: the new and adjusted tests FAIL. Everything else passes.

- [ ] **Step 3: Implement**
  - **`Service._sec_tickers()`** = sorted unique of held, valuation, red-line and watchlist tickers. Use it in `run_update`. In `update.main()`, `sec_tickers = sorted(set(watchlist))` (that list already holds all four sources).
  - **`_facts_note`:** a fetch-log message containing "no US-GAAP facts" → `f"{ticker} 没有 SEC 财报数据：外国公司按国际会计准则报送，本工具不读取。"`.
  - **`quality()`:** facts from the store. If there are none, `reason = self._facts_note(tk)`. Otherwise `measures(facts)`; `as_of`/`form` come from the newest `period_end` fact among the TTM items.
  - **Overview:** add a `_quality_cell(tk)`:
    - summary when there are measures;
    - "—（无 SEC 数据）" when there are no facts but `last_ok_fetch(f"{tk} facts")` exists;
    - "—" otherwise.

    Add it to both holdings and watch rows, and put "quality" in the empty-frame column lists.

- [ ] **Step 4: Run the tests and watch them pass**

Run: `.venv/Scripts/python -m pytest -q`
Expected: all pass. UI tests that assert the old `NO_VALUATION_FACTS` caption may fail; fix them in Task 4 and note it.

- [ ] **Step 5: Commit**

```bash
git add vibetrader/services.py vibetrader/update.py tests/test_services.py
git commit -m "feat: quality view and overview column; SEC facts for every known ticker"
```

---

### Task 4: UI — 质量体检 tab, 质量 column, docs

**Files:**
- Modify: `ui/views/stock.py`, `ui/common.py`, `tests/test_ui.py`, `CLAUDE.md`, `docs/roadmap.md`

**Interfaces:**
- Consumes: `Service.quality(ticker) -> QualityView` (Task 3), `QUALITY_ICONS` re-exported via `vibetrader.models` or passed through the service. UI may import only services, charts and models, so add `QUALITY_ICONS` to the module `stock.py` already uses for `RED_LINE_ICONS`.

- [ ] **Step 1: Write the failing tests** in `tests/test_ui.py`:
  - Set `TABS` to `["概况", "估值", "检验", "消息与财报", "论文与红线", "质量体检"]` (this updates `test_stock_page_tabs_render`).
  - `test_quality_tab_shows_measures(populated, tmp_path)`: `_seed_facts(tmp_path)` (RKLB) → a dataframe with columns `["状态", "指标", "数值", "标准", "说明"]`, six rows, and a caption containing "只作参考，不改变估值和红线。"
  - `test_quality_tab_without_facts(populated)`: AAPL has no facts → `at.info` contains "SEC 财报数据".
  - `test_overview_shows_quality_column(populated)`: the 总览 holdings dataframe has a `quality` column.
  - Update `test_stock_page_without_valuation_says_so` to the new facts caption (the `_facts_note` text, "SEC 财报数据").

- [ ] **Step 2: Run them and watch them fail**

Run: `.venv/Scripts/python -m pytest tests/test_ui.py -q`
Expected: the new tests FAIL.

- [ ] **Step 3: Implement**
  - **`stock.py` `quality_tab(t)`:**
    1. Call `guard(lambda: svc.quality(t))`. When there is a reason, show `st.info(reason)` and return.
    2. Otherwise show the caption `f"截至 {as_of} 的 {form}。只作参考，不改变估值和红线。🟢 好　🟡 一般　🔴 差　⚪ 不适用或没有数据"`.
    3. Then a `st.dataframe` with the five columns, widths like `redlines_tab`.
    4. Add a sixth tab "质量体检".
  - **`ui/common.py` `OVERVIEW_LABELS`:** `"quality": st.column_config.TextColumn("质量", help="质量体检：绿色指标数/适用指标数（只作参考）")`.

- [ ] **Step 4: Docs**
  - **`CLAUDE.md`:** add a "Quality check (质量体检)" bullet with the module, the six measures, the jump rule and "reference only". Change the SEC facts bullet to "fetched for every known ticker (held, valued, red-lined, watched)".
  - **`docs/roadmap.md`:** step 2 → done, step 3 → done on `feat/quality-check`.

- [ ] **Step 5: Run everything and check the real data**

Run: `.venv/Scripts/python -m pytest -q; .venv/Scripts/python -m ruff check .; .venv/Scripts/python -m ruff format vibetrader tests ui`
Expected: all pass, ruff clean.

Then run `.venv/Scripts/python -m vibetrader.update` (network: Yahoo + SEC). Render 总览 and each 个股 page headlessly with the scratchpad `pages.py` (AppTest on real data). Expected:
- no exceptions;
- NOK, CCJ and NTDOY show 没有 SEC 财报数据;
- AMZN and GOOGL show no huge share-change red;
- RKLB, QBTS and OKLO mention 合并上市 or show ⚪.

Record anything surprising (e.g. a missing tag for a real company) and add the fallback tag with a test.

- [ ] **Step 6: Commit**

```bash
git add ui/views/stock.py ui/common.py tests/test_ui.py CLAUDE.md docs/roadmap.md
git commit -m "feat: 质量体检 tab and 质量 column on 总览"
```
