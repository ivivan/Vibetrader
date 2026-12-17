# Holding review (持仓复核) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every valued stock one verdict, 可以加仓 / 继续持有 / 考虑减仓 (watched: 可以买入 / 继续观察 / 暂不买入),
with plain-Chinese reasons. Show it on 总览 (建议 column) and 个股 › 概况. Add two quality measures.

**Architecture:** A pure rule function `analysis/review.verdict` takes the valuation result, the red-line results and
extra reasons, and returns a `Verdict`. `Service.review` and `Service.overview` gather the inputs; the overview reuses
the valuation and red-line results it already computes. Two new 质量体检 measures read a new SEC item.

**Tech Stack:** Python 3.12, pandas, Streamlit 1.68 (AppTest), pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-17-holding-review-design.md`

## Global Constraints

- All user text is Chinese; plain words; no new settings or inputs; missing data never 0.
- Tests never hit the network. UI tests use `streamlit.testing.v1.AppTest`.
- `ui/` imports only `vibetrader.services`, `vibetrader.charts`, `vibetrader.models` and `ui.common`.
- Escape `$` in any `st.markdown` text.
- Format with `.venv/Scripts/python -m ruff format vibetrader tests ui` only; `ruff check .` must pass.
- Position size never affects a verdict. The verdict never edits any file.

## Review Focus

1. **Price from the valuation file** (no stored close): the verdict still comes from the band, and the deciding reason
   ends with `（价格来自估值文件）`. Pinned in Task 2, `test_price_from_file_noted`.
2. **Both neighbours of a between-band agree** (`介于「牛市定价」与「全面成功」之间`) → 考虑减仓, not 继续持有. Pinned in
   Task 2, `test_between_bands`.
3. **A watched stock with a crossed red line** reads 暂不买入, never 考虑减仓. Pinned in Task 2,
   `test_watched_labels`.
4. **The overview must not evaluate each valuation twice.** Pinned in Task 3, `test_overview_evaluates_once`.
5. **A loss-maker with equity ≤ 0** gives ⚪ on ROE, not a negative green or red. Pinned in Task 1,
   `test_roe_loss_or_negative_equity_na`.

---

### Task 1: Two quality measures and the equity fact

**Files:**
- Modify: `vibetrader/market/facts.py` (`INSTANT`, `FACTS_VERSION`)
- Modify: `vibetrader/analysis/quality.py` (two measures, `measures()` docstring "eight")
- Modify: `vibetrader/services.py` (`QUALITY_TTM_ITEMS` unchanged unless a test needs it; docstrings "six" → "eight")
- Modify: `CLAUDE.md` (quality bullet: eight measures, list the two new ones)
- Test: `tests/test_facts.py`, `tests/test_quality.py`, `tests/test_services.py`

**Interfaces:**
- Produces: fact item `stockholders_equity`; `measures(facts)` returns 8 `Measure`s, the new ones last, labels
  `净资产收益率（近 12 个月）` and `有息负债/利润`.

- [ ] **Step 1: Write the failing tests**

`tests/test_facts.py`:
```python
def test_stockholders_equity_with_fallback_tag():
    row = {"end": "2026-06-30", "val": 7e8, "accn": "x", "form": "10-Q", "filed": "2026-08-08"}
    doc = _doc(revenue=_year(1000), extra={"StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": [row]})
    assert facts_by_item(parse_company_facts("X", doc))["stockholders_equity"].value == 7e8


def test_facts_version_is_two():
    from vibetrader.market.facts import FACTS_VERSION

    assert FACTS_VERSION == 2
```

`tests/test_quality.py` (add `F("stockholders_equity", 1000)` to `healthy()`; there net income 150, debt 100):
```python
def _m(f, label):
    return next(m for m in measures(f) if m.label == label)


def test_eight_measures_in_order():
    assert [m.label for m in measures(healthy())][6:] == ["净资产收益率（近 12 个月）", "有息负债/利润"]


def test_roe_grades():
    assert _m(healthy(), "净资产收益率（近 12 个月）").state == "ok"  # 15%
    f = {**healthy(), "net_income_ttm": F("net_income_ttm", 100)}
    assert _m(f, "净资产收益率（近 12 个月）").state == "near"  # 10%
    f = {**healthy(), "net_income_ttm": F("net_income_ttm", 40)}
    assert _m(f, "净资产收益率（近 12 个月）").state == "hit"  # 4%


def test_roe_loss_or_negative_equity_na():
    loss = {**healthy(), "net_income_ttm": F("net_income_ttm", -5)}
    assert _m(loss, "净资产收益率（近 12 个月）").state == "na"
    neg = {**healthy(), "stockholders_equity": F("stockholders_equity", -10)}
    assert _m(neg, "净资产收益率（近 12 个月）").state == "na"
    missing = {k: v for k, v in healthy().items() if k != "stockholders_equity"}
    assert _m(missing, "净资产收益率（近 12 个月）").state == "unknown"
    old = {**healthy(), "stockholders_equity": F("stockholders_equity", 1000, date(2025, 12, 31))}
    assert _m(old, "净资产收益率（近 12 个月）").state == "unknown"


def test_debt_years_grades():
    assert _m(healthy(), "有息负债/利润").state == "ok"  # 0.7 years
    f = {**healthy(), "debt": F("debt", 600)}
    assert _m(f, "有息负债/利润").state == "near"  # 4 years
    f = {**healthy(), "debt": F("debt", 900)}
    assert _m(f, "有息负债/利润").state == "hit"  # 6 years


def test_debt_years_loss_first_then_no_debt():
    loss = {**healthy(), "net_income_ttm": F("net_income_ttm", -5), "debt": F("debt", 0)}
    assert _m(loss, "有息负债/利润").state == "na"
    none = {**healthy(), "debt": F("debt", 0)}
    m = _m(none, "有息负债/利润")
    assert m.state == "ok" and "没有有息负债" in m.note
    missing = {k: v for k, v in healthy().items() if k != "debt"}
    assert _m(missing, "有息负债/利润").state == "unknown"
```
Update `test_quality.py:74` to `"🟢 8/8"` and `test_services.py:793` to `len(q.measures) == 8`.

- [ ] **Step 2: Run them**

Run: `.venv/Scripts/python -m pytest tests/test_facts.py tests/test_quality.py tests/test_services.py -q`
Expected: the new tests and the two updated counts FAIL.

- [ ] **Step 3: Implement**

- `facts.INSTANT["stockholders_equity"] = [["StockholdersEquity"], ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]]`;
  `FACTS_VERSION = 2`.
- `quality._roe(f)`: standard `≥ 15%`, thresholds 0.15 / 0.05; net income missing or equity missing → `_unknown`;
  net income ≤ 0 → `na` with `LOSS` and "公司还在亏损，这一项不适用。"; equity ≤ 0 → `na`, "净资产为负，这一项不适用。";
  net income and equity must share `period_end` (`_same_period`), else `_unknown(..., MISMATCH)`; value `f"{x:.0%}"`.
  Sentence: "每 100 元股东的钱一年赚多少；巴菲特和段永平看重长期在 15% 以上。只看最近 12 个月，不是 5 年平均。"
- `quality._debt_years(f)`: standard `≤ 3 年`, `_grade(x, 3.0, 5.0, False)`; net income missing → `_unknown`; net
  income ≤ 0 → `na` first; debt missing → `_unknown` ("没有找到借款数据。"); debt ≤ 0 → `ok`, value `无借款`, note
  ends "没有有息负债。"; otherwise debt and net income must share `period_end`, else `_unknown(..., MISMATCH)`;
  value `f"{x:.1f} 年"`. Sentence: "按现在的利润，几年能还清有息负债；越短越安全。"
- Append both to the `checks` tuple in `measures()`.

- [ ] **Step 4: Run the full suite**

Run: `.venv/Scripts/python -m pytest -q`
Expected: all pass (fix any other test that counts six measures to eight).

- [ ] **Step 5: Commit**

```bash
git add vibetrader/market/facts.py vibetrader/analysis/quality.py vibetrader/services.py CLAUDE.md tests/test_facts.py tests/test_quality.py tests/test_services.py
git commit -m "feat: quality measures ROE and debt in years of profit; equity fact"
```

---

### Task 2: The rule function

**Files:**
- Create: `vibetrader/analysis/review.py`
- Test: `tests/test_review.py`

**Interfaces:**
- Consumes: `vibetrader.valuation.engine.ValuationResult` (`band`, `price`, `weighted`, `price_from_file`,
  `checks` with `Check.level == "error"`), `vibetrader.redlines.checks.LineResult` (`text`, `state`, `message`,
  `review_due`).
- Produces:
```python
VerdictKind = Literal["add", "hold", "trim"]

@dataclass(frozen=True)
class Verdict:
    kind: VerdictKind | None   # None: no verdict
    label: str                 # e.g. "可以加仓", "暂不买入", or "—"
    reasons: list[str]         # deciding reason first

LABELS = {"add": ("可以加仓", "可以买入"), "hold": ("继续持有", "继续观察"), "trim": ("考虑减仓", "暂不买入")}
NO_VERDICT = "—"

def verdict(
    held: bool,
    valuation: ValuationResult | str | None,   # str: why the file can't be read; None: no valuation file
    lines: list[LineResult] | str | None,      # overheat + thesis_broken; str: red-line file error; None: no file
    extra: list[str] = (),                     # quality, move, buy reason: appended as given
) -> Verdict: ...
```

Rules, in order (spec, "The rules"):
1. any line `state == "hit"` → trim; reason `红线越过：{text}。{message}`.
2. valuation None → `—`, `没有估值文件`; str → `—`, `估值文件有误：{str}`; `price is None` → `—`, `没有价格`;
   `band is None` → `—`, `没有价格带`; any error check → `—`, `估值输入有误：{message}`.
3. band verdict from the table below; then, if it is add and (lines is None, or a str, or any line `unknown`), it
   becomes hold, with a second reason `没有红线文件` / `红线文件有误` / `无法检查红线：{text}` (one per unknown line).
4. Band table (exact match on the label, regex on the three wrappers):
   - add: `明显悲观`, `基准区间`, `悲观定价`, `合理区间`, `低于「…」`;
   - hold: `需验证区间`;
   - trim: `牛市定价`, `全面成功`, `充分乐观定价`, `高于「…」`;
   - `介于「A」与「B」之间`: A's verdict if A and B agree, else hold;
   - any other label → hold, reason `价格带名称无法识别：{band}`.

Band reason: `现价 ${price:,.2f} {where}{ratio}：{ending}。{tail}` where `where` is `在「{band}」` for a plain label and the
band text itself for the wrappers, `ratio` is `，相当于加权价值的 {price/weighted:.2f} 倍` when weighted is set and > 0,
`ending` is `只需要基准情景兑现` / `需要事情往好的方向发展` / `已经按牛市情景定价`, `tail` is `（价格来自估值文件）` when
`price_from_file`.

After the deciding (and cap) reasons, always add: `接近红线：{text}` per `near` line, `待复核：{text}` per
`review_due` line, then `extra`. Rule 1 and rule 2 verdicts still carry these other reasons.

- [ ] **Step 1: Write the failing tests** (`tests/test_review.py`; build `ValuationResult` with a small helper that
  fills the required fields: `scenarios=pd.DataFrame()`, `bands=[]`, `implied={}`, `sensitivity=None`,
  `sensitivity_vars=None`, `closest=None`, `model="ev_sales"`, `what_if=False`, `price_date=None`)

```python
def test_band_add_hold_trim():
    assert verdict(True, _v("基准区间", 18.6, 18.17), []).label == "可以加仓"
    assert verdict(True, _v("需验证区间"), []).label == "继续持有"
    assert verdict(True, _v("牛市定价"), []).label == "考虑减仓"
    assert verdict(True, _v("低于「明显悲观」"), []).kind == "add"
    assert verdict(True, _v("高于「全面成功」"), []).kind == "trim"
    assert verdict(True, _v("合理区间"), []).kind == "add" and verdict(True, _v("充分乐观定价"), []).kind == "trim"


def test_band_reason_text():
    r = verdict(True, _v("基准区间", 18.6, 18.17), []).reasons[0]
    assert r == "现价 $18.60 在「基准区间」，相当于加权价值的 1.02 倍：只需要基准情景兑现。"


def test_between_bands():
    assert verdict(True, _v("介于「基准区间」与「需验证区间」之间"), []).kind == "hold"
    assert verdict(True, _v("介于「明显悲观」与「基准区间」之间"), []).kind == "add"
    assert verdict(True, _v("介于「牛市定价」与「全面成功」之间"), []).kind == "trim"


def test_red_line_hit_beats_cheap_band():
    v = verdict(True, _v("基准区间"), [_line("hit", "股价高于牛市情景价值")])
    assert v.kind == "trim" and v.reasons[0].startswith("红线越过：股价高于牛市情景价值。")


def test_watched_labels():
    assert verdict(False, _v("基准区间"), []).label == "可以买入"
    assert verdict(False, _v("需验证区间"), []).label == "继续观察"
    assert verdict(False, _v("基准区间"), [_line("hit")]).label == "暂不买入"


def test_unreadable_valuation_gives_no_verdict():
    assert verdict(True, None, []).label == "—"
    assert verdict(True, "缺少 bands", []).reasons[0] == "估值文件有误：缺少 bands"
    assert verdict(True, _v("基准区间", price=None), []).reasons[0] == "没有价格"
    assert verdict(True, _v(None), []).reasons[0] == "没有价格带"
    bad = _v("基准区间", checks=[Check("error", "熊市：`discount_rate` 必须高于 −100%")])
    assert verdict(True, bad, []).kind is None


def test_unchecked_red_lines_cap_add_at_hold():
    assert verdict(True, _v("基准区间"), None).reasons[1] == "没有红线文件"
    assert verdict(True, _v("基准区间"), "坏了").kind == "hold"
    v = verdict(True, _v("基准区间"), [_line("unknown", "现金够用两年")])
    assert v.kind == "hold" and "无法检查红线：现金够用两年" in v.reasons
    assert verdict(True, _v("牛市定价"), None).kind == "trim"  # the cap never raises a verdict


def test_other_reasons_follow():
    lines = [_line("near", "股数增长"), _line("ok", "写的红线", due=True)]
    v = verdict(True, _v("需验证区间"), lines, ["质量体检 🟡 3/8"])
    assert v.reasons[1:] == ["接近红线：股数增长", "待复核：写的红线", "质量体检 🟡 3/8"]


def test_price_from_file_noted():
    assert verdict(True, _v("基准区间", from_file=True), []).reasons[0].endswith("（价格来自估值文件）")


def test_unknown_label():
    v = verdict(True, _v("奇怪区间"), [])
    assert v.kind == "hold" and v.reasons[0] == "价格带名称无法识别：奇怪区间"
```

- [ ] **Step 2: Run them** — `.venv/Scripts/python -m pytest tests/test_review.py -q`; Expected: FAIL (no module).
- [ ] **Step 3: Implement `vibetrader/analysis/review.py`** per the Interfaces block.
- [ ] **Step 4: Run them** — Expected: PASS; then `ruff check .`.
- [ ] **Step 5: Commit** — `git add vibetrader/analysis/review.py tests/test_review.py && git commit -m "feat: holding review rules"`

---

### Task 3: Service, 总览 column, 概况 line

**Files:**
- Modify: `vibetrader/services.py` (`_valuation_cells`, `_redline_cells`, `overview`, new `review`, `OVERVIEW_COLUMNS`)
- Modify: `ui/common.py` (`OVERVIEW_LABELS["review"]`), `ui/views/stock.py` (`summary_tab`)
- Modify: `CLAUDE.md` (one bullet), `docs/roadmap.md` (step 4 done; add the holding review row)
- Test: `tests/test_services.py`, `tests/test_ui.py`

**Interfaces:**
- Consumes: Task 2's `verdict`, `Verdict`; Task 1 unchanged APIs.
- Produces: `Service.review(ticker: str) -> Verdict`; overview frames gain column `review` (the label string),
  placed right after `quality` in `OVERVIEW_COLUMNS` (and so in `WATCH_COLUMNS`).

Extra reasons, in this order: `质量体检 {cell}` when the quality cell is not `—` (`没有 SEC 财报数据` for
`NO_SEC_QUALITY`); `异动：{move_cell}` when not `—`; `买入理由：{buy_reason}` when written. `held` = the ticker is in
today's holdings.

- [ ] **Step 1: Write the failing tests**

`tests/test_services.py` (reuse the existing valuation/red-line fixtures used by `test_overview_*`):
```python
def test_review_gives_band_verdict(...):      # a valued, held ticker in 基准区间 → "可以加仓", reasons[0] starts "现价 $"
def test_review_watched_ticker_label(...):    # valued, not held → label in ("可以买入", "继续观察", "暂不买入")
def test_review_without_valuation_file(...):  # a held ticker with no file → label "—", reasons[0] == "没有估值文件"
def test_overview_review_column(...):         # "review" in holdings.columns and watch.columns; value equals svc.review(t).label
def test_overview_evaluates_once(monkeypatch, ...):
    calls = []
    real = Service._evaluate
    monkeypatch.setattr(Service, "_evaluate", lambda self, vf, tk, price=None: calls.append(tk) or real(self, vf, tk, price))
    svc.overview()
    assert len(calls) == len(set(calls))
```

`tests/test_ui.py`:
```python
def test_overview_shows_review_column(populated):
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    assert not at.exception and "review" in at.dataframe[0].value.columns


def test_summary_tab_shows_review_line(populated):
    at = _stock("RKLB")  # valued in the fixture
    assert not at.exception
    assert any(m.value.startswith("**建议：**") for m in at.markdown)
```

- [ ] **Step 2: Run them** — Expected: FAIL (no `review`).
- [ ] **Step 3: Implement**
  - `_valuation_cells(tk)` also returns the `ValuationResult` or the error string (third tuple item), so the overview
    builds the verdict without a second `_evaluate`. `_redline_cells(tk)` also returns the `RedLinesView | None`.
  - `_verdict(tk, held, valuation, view, quality_cell, move_cell) -> Verdict`: lines = `view.overheat +
    view.thesis_broken`, or `view.error`, or None; builds the extra reasons; calls `verdict`.
  - `review(ticker)`: loads the valuation (`load_valuation` + `_evaluate`, or the `ValueError` text, or None when the
    ticker has no valuation file), `self.redlines(tk)`, `self._quality_cell(tk)`, `self.move_cell(tk, latest_day)`,
    and `held` from `self.holdings()`; returns `_verdict(...)`.
  - `overview()`: add `"review": self._verdict(...).label` to holdings and watch rows from the values it already has.
  - `OVERVIEW_LABELS["review"] = st.column_config.TextColumn("建议", help="持仓复核：按红线与价格带给出的建议，理由见个股页概况")`.
  - `summary_tab`: after the red-line line, `v = guard(lambda: svc.review(t))`; if `v`:
    `st.markdown(f"**建议：** {v.label} — {v.reasons[0]}".replace("$", "\\$"))` and, when more reasons,
    `st.markdown("\n".join(f"- {r}" for r in v.reasons[1:]).replace("$", "\\$"))`.
  - CLAUDE.md bullet: `Holding review (持仓复核)` — `analysis/review.py`, design path, the rule order (red line hit →
    考虑减仓; unreadable valuation → —; unchecked red lines cap 可以加仓 at 继续持有; price band decides), position size
    never counts, 总览 column 建议 and the 概况 line.
  - `docs/roadmap.md`: step 4 → done, merged (plus the 异动 text change); new row "持仓复核" (this design).
- [ ] **Step 4: Run the full suite and ruff** — `.venv/Scripts/python -m pytest -q`; Expected: all pass.
- [ ] **Step 5: Real-data check** — run the scratchpad `pages.py` (every page renders) and print
  `svc.review(t).label` for all 13 valued tickers. Expected: matches the spec's preview except where the new quality
  measures or a red-line change since 2026-12-17 explain a difference.
- [ ] **Step 6: Commit** — `git add` the files above; `git commit -m "feat: 建议 column on 总览 and the review line on 概况"`
