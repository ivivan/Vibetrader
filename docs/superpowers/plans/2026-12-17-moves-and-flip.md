# Move attribution and flip test Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** For each stock's sharp daily move, one Chinese line saying whether the market or the company moved it, plus the likely cause from stored records. Plus a flip test showing whether the valuation verdict survives multiples ±20% / discount rate ±2 points.

**Architecture:** Two pure modules sit behind `Service`:
- `analysis/moves.py`: move, beta, label, causes, text.
- `valuation/flip.py`: re-runs `engine.evaluate` on shifted copies of the file.

`Service` adds a `move` column to the overview and the daily review, plus `recent_moves()` and `ValuationView.flip`. The UI shows them on 总览, 每日复盘, 消息与财报 and 检验.

**Tech Stack:** Python 3.12, pandas, Streamlit 1.68 (AppTest), SQLite store, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-17-moves-and-flip-design.md`

## Global Constraints

- Work on branch `feat/moves-and-flip`, never on `main`. Commit the spec and plan first.
- Tests never hit the network. Use hand-made price, earnings, filings and insider frames, and `FakeProvider`.
- **Fixed thresholds:**
  - sharp = |change| ≥ max(3%, 1.5 × ATR% on the previous market day);
  - beta over the 250 market days before D, at least 60 paired returns, otherwise 1.0;
  - market-led when |own part| < ½ |change|;
  - flip: multiples × 0.8 / × 1.2, `discount_rate` + / − 0.02.
- **The previous day** is always the previous stored market day of that ticker, never the calendar day before.
- **Language:**
  - All user-visible text is Chinese. Tickers, form names (8-K, 10-Q) and numbers may stay.
  - Service frames keep English column names; `ui/common.py` and the pages give the Chinese labels.
- **Layering:**
  - `ui/` imports only `vibetrader.services`, `vibetrader.charts`, `vibetrader.models` and `ui.common`.
  - Nothing in `vibetrader/` imports Streamlit.
- **Missing data:** never treat missing data as 0.
  - No close on D or the previous day → no line (`—`).
  - QQQ missing → the "大盘数据缺失" text.
- **No side effects:** the flip test never changes a file and never changes the valuation shown.
- **Formatting:** `ruff format vibetrader tests ui` only.

## Review Focus

1. **High-beta stock on a market-wide day:** QBTS −6% when QQQ −2% and beta 3 → 主要跟随大盘, not 个股. Task 1, `test_high_beta_follows_market`.
2. **Earnings after the previous close vs a filing two market days earlier:** the first counts, the second does not. Task 1, `test_cause_window`.
3. **Monday move after a Friday 8-K:** counted, because "the day before" is the previous market day. Task 1, `test_friday_filing_counts_for_monday`.
4. **Valuation without probabilities:** the flip test uses the base value and says so. Task 2, `test_flip_without_probabilities_uses_base`.
5. **Ticker with no prices yet** (just added to the watchlist): 总览 shows `—`, no crash. Task 3, `test_overview_move_column_missing_prices`.

---

### Task 1: `analysis/moves.py` (pure)

**Files:**
- Create: `vibetrader/analysis/moves.py`
- Test: `tests/test_moves.py`

**Interfaces:**
- Consumes:
  - the `store.get_prices` frame (`ticker`, `date`, `open`, `high`, `low`, `close`, `volume`);
  - `technicals.add_technicals` (`atr14` column);
  - the `store.get_earnings` frame (`ticker`, `when` as datetime);
  - the `store.get_filings` frame (`ticker`, `form`, `filed`, `items`);
  - the `store.get_insider(...)` frame (`filed`, `code`, `shares`, `price`, `planned`).
- Produces:

```python
SHARP_MIN = 0.03; SHARP_ATR = 1.5; BETA_DAYS = 250; BETA_MIN = 60; BENCHMARK = "QQQ"
NOT_FOUND = "没有找到公司公告，可能是新闻或行业消息"

@dataclass(frozen=True)
class DayMove:
    ticker: str
    day: date
    prev_day: date
    change: float           # close(D)/close(prev) − 1
    market: float | None    # QQQ change over the same two days; None when missing
    beta: float
    sharp: bool
    market_led: bool | None # None when market is None

def day_move(prices: pd.DataFrame, ticker: str, day: date) -> DayMove | None   # None: no close on day or no earlier close
def filing_name(form: str, items: str | None) -> str                           # "季报", "年报（修订）", "8-K：业绩公告；董事或高管变动"
def move_causes(prev_day: date, day: date, earnings: pd.DataFrame, filings: pd.DataFrame,
                insider: pd.DataFrame | None) -> list[str]
def describe(m: DayMove, causes: list[str]) -> str
```

- [ ] **Step 1: Write the failing tests** in `tests/test_moves.py`. Use a helper `prices(series: dict[str, list[float]], start=date(2025, 1, 1))` that builds business-day bars with high = close × 1.01 and low = close × 0.99, so ATR% ≈ 2%. Tests:
  - `test_quiet_day_not_sharp`: stock +1% → `sharp is False`.
  - `test_sharp_needs_three_percent_and_atr`:
    - stock with ~2% ATR, +3.5% day → sharp;
    - stock with ~4% ATR (high/low ±4%), +5% day → not sharp, because 1.5 × 4% = 6%.
  - `test_beta_estimated_from_history`: 120 days where the stock return = 2 × the QQQ return → `beta == pytest.approx(2, rel=0.05)`.
  - `test_beta_defaults_to_one_with_short_history`: 30 days → `beta == 1.0`.
  - `test_own_move_label`: beta 1, stock −8%, QQQ −1% → `market_led is False`.
  - `test_high_beta_follows_market`: beta 3, stock −6%, QQQ −2% → `market_led is True`.
  - `test_missing_benchmark`: no QQQ rows → `market is None`, `market_led is None`; `describe` contains "大盘数据缺失".
  - `test_no_previous_close_returns_none`.
  - `test_cause_window`: D = 2026-12-16 (Wed), prev = 12-15.
    - Earnings 12-15 17:00 → "盘后发布财报".
    - Earnings 12-16 08:00 → "盘前发布财报".
    - An 8-K filed 12-14 → excluded.
    - An 8-K filed 12-16 with items "2.02,9.01" → "8-K：业绩公告" (9.01 left out).
  - `test_untimed_earnings_hedged`: earnings at 12-15 00:00 → "财报（时间未公布，可能相关）".
  - `test_friday_filing_counts_for_monday`: prev = Fri 12-12, D = Mon 12-15, 8-K filed 12-12 → counted.
  - `test_insider_sale_counted_and_plan_excluded`: sale (code "S", planned False/None, 10,000 sh @ $120) filed on D → "内部人士卖出约 120 万美元". The same with `planned=True` → no cause.
  - `test_filing_names`: `("10-Q", "")` → "季报"; `("10-K/A", "")` → "年报（修订）"; `("8-K", "5.02,7.01")` → "8-K：董事或高管变动；公开披露"; `("8-K", "6.03")` → "8-K：项目 6.03".
  - `test_describe_texts`:
    - own move with causes → `"-8.2%（大盘 -1.0%）：个股原因为主 — 盘后发布财报"`;
    - market-led → contains "主要跟随大盘" and "平时约 1.2 倍";
    - own move without causes → ends with `NOT_FOUND`.
  - `test_texts_are_chinese`: every non-empty output of `describe` and `filing_name` contains CJK.

- [ ] **Step 2: Run them and watch them fail**

Run: `.venv/Scripts/python -m pytest tests/test_moves.py -q`
Expected: collection error (module missing).

- [ ] **Step 3: Implement `vibetrader/analysis/moves.py`**
  - **Beta:** daily close-to-close returns of the stock and QQQ, joined on date, over the up to `BETA_DAYS` returns ending at the previous day. With at least `BETA_MIN` pairs and QQQ variance > 0, beta = cov/var (population). Otherwise 1.0.
  - **ATR%:** `add_technicals(ticker rows up to prev_day)`, last `atr14 / close`. NaN → use only `SHARP_MIN`.
  - **Earnings window:** `datetime(prev,16:00) ≤ when < datetime(day,16:00)`. Name the cause by time:
    - when.date() == prev and ≥ 16:00 → 盘后发布财报;
    - < 9:30 on D → 盘前发布财报;
    - otherwise during D → 盘中发布财报.

    Midnight rows dated prev or day → 财报（时间未公布，可能相关）.
  - **Filings and insider window:** `prev ≤ filed ≤ day`. Forms are 8-K, 10-Q, 10-K and their /A.
  - **Insider sales:** code "S" and `planned is not True`. Amount = Σ shares × price, written as `约 N 万美元` (rounded to the nearest 万).
  - **8-K item map:** exactly the spec's list.
  - **`describe` formats:**
    - percentages `f"{x:+.1%}"`;
    - market part `（大盘 {m:+.1%}）`, plus `，平时约 {beta:.1f} 倍` only when market-led;
    - the label;
    - then ` — ` and the causes joined with `；`. When there are no causes: `NOT_FOUND` if not market-led, nothing if market-led.

- [ ] **Step 4: Run the tests and watch them pass**

Run: `.venv/Scripts/python -m pytest tests/test_moves.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add vibetrader/analysis/moves.py tests/test_moves.py
git commit -m "feat: move attribution (sharp moves, market vs own, causes from records)"
```

---

### Task 2: `valuation/flip.py` (pure)

**Files:**
- Create: `vibetrader/valuation/flip.py`
- Test: `tests/test_flip.py`

**Interfaces:**
- Consumes:
  - `ValuationFile` (`scenarios: dict[str, dict[str, Param]]`, `Param.value`);
  - `engine.evaluate(vf, price, price_date, today) -> ValuationResult` (`weighted`, `value(s)`).
- Produces:

```python
MULTIPLE_INPUTS = ("ev_sales", "ev_ebitda", "segment_ev_sales"); RATE_INPUT = "discount_rate"
MULTIPLE_SHIFT = 0.20; RATE_SHIFT = 0.02

@dataclass(frozen=True)
class FlipResult:
    low: float
    high: float
    price: float
    verdict: Literal["cheap", "dear", "flips"]
    text: str

def flip_test(vf: ValuationFile, price: float, price_date: date, today: date) -> FlipResult | None
# None: no multiple or rate in any scenario, or a shifted file cannot be evaluated
```

- [ ] **Step 1: Write the failing tests** in `tests/test_flip.py`. Build files with `params.load_valuation` from YAML strings in `tmp_path`, reusing the `VALUATION` text shape from `tests/test_services.py` (ev_sales, with probabilities). Tests:
  - `test_flip_range_brackets_weighted`: `low < engine weighted < high`.
  - `test_price_below_range_is_stable_cheap`: price 1 → verdict "cheap"; the text contains "结论稳定（偏便宜）" and "倍数上下浮动 20%" but not "折现率".
  - `test_price_above_range_is_stable_dear`: price 10,000 → "dear".
  - `test_price_inside_range_flips`: price = engine weighted → "flips"; the text contains "结论会翻转".
  - `test_discount_rate_shifted_when_present`: a `risk_adjusted_revenue` file → the text contains "折现率 ±2 个百分点". The pessimistic set raises the rate (assert `low` < the value computed with multiples × 0.8 alone).
  - `test_flip_without_probabilities_uses_base`: no probabilities → the text contains "用基准情景".
  - `test_file_not_changed`: `vf.inputs("base")` is unchanged after `flip_test`.

- [ ] **Step 2: Run them and watch them fail**

Run: `.venv/Scripts/python -m pytest tests/test_flip.py -q`
Expected: collection error.

- [ ] **Step 3: Implement `vibetrader/valuation/flip.py`**
  - Build two shifted copies with `dataclasses.replace(vf, scenarios=...)` and `replace(param, value=...)`.
  - Evaluate each copy and take `weighted`, or `value("base")` when `weighted is None`.
  - `low, high = min, max`.
  - **Text:**
    - first part: `倍数上下浮动 20%{（折现率 ±2 个百分点） if any rate}时，加权估值在 ${low:,.2f}–${high:,.2f}`. Say `基准估值` and add `（没有概率，用基准情景）` when unweighted.
    - then, by verdict:
      - cheap: `，现价 ${p:,.2f} 始终低于它：结论稳定（偏便宜）。`
      - dear: `…始终高于它：结论稳定（偏贵）。`
      - flips: `，现价 ${p:,.2f} 落在这个范围内：结论会翻转，估值对假设很敏感。`
  - Catch `ValuationError` / `ValueError` / `ZeroDivisionError` from a shifted evaluate → `None`.

- [ ] **Step 4: Run the tests and watch them pass**

Run: `.venv/Scripts/python -m pytest tests/test_flip.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add vibetrader/valuation/flip.py tests/test_flip.py
git commit -m "feat: flip test (does the verdict survive multiples ±20% / rate ±2 points)"
```

---

### Task 3: Service wiring

**Files:**
- Modify: `vibetrader/services.py`
- Test: `tests/test_services.py`

**Interfaces:**
- Consumes: Task 1 (`day_move`, `move_causes`, `describe`) and Task 2 (`flip_test`).
- Produces:

```python
Service.move_line(ticker: str, day: date) -> str            # "—" when not sharp or no data
Service.recent_moves(ticker: str, days: int = 30) -> pd.DataFrame   # columns date, move; sharp days only, newest first
OVERVIEW_COLUMNS gains "move" right after "day_change_pct" (WATCH_COLUMNS follows)
DailyReview.positions gains a "move" column
ValuationView gains flip: str | None = None
```

- [ ] **Step 1: Write the failing tests** in `tests/test_services.py`. Use the `make_research` / `BARS` helpers. Write a bars helper that makes AAPL drop 9% on the last day while QQQ is flat.
  - `test_move_line_for_sharp_day`: the line contains "个股原因为主".
  - `test_move_line_quiet_day`: `"—"`.
  - `test_move_line_includes_filing`: an 8-K upserted on the last day → the line contains "8-K".
  - `test_overview_move_column` (held and watch).
  - `test_overview_move_column_missing_prices`: a watchlist ticker without prices → `"—"`.
  - `test_daily_review_has_move_column`.
  - `test_recent_moves_lists_sharp_days_newest_first`.
  - `test_valuation_view_has_flip_line`: NVDA → `view.flip` contains "倍数上下浮动".

- [ ] **Step 2: Run them and watch them fail**

Run: `.venv/Scripts/python -m pytest tests/test_services.py -q`
Expected: the new tests FAIL.

- [ ] **Step 3: Implement**
  - **`move_line`:** for the ticker, take prices up to `day` plus QQQ, then `day_move`. If not sharp → `"—"`.
  - **Causes:** earnings `store.get_earnings([tk])`; filings `store.get_filings([tk], since=prev, until=day)`. Insider: `store.get_insider(tk, prev - timedelta(days=30))`, only when the ticker has a red-lines file, otherwise `None`.
  - **`recent_moves`:** loop over the last `days` stored market days of the ticker.
  - **Overview and daily review:** fill `move` from `move_line(tk, day)`.
  - **`valuation()`:** when `result.price is not None`, set `flip = flip_test(vf, result.price, result.price_date, self.today())` (its `.text`). `None` → `flip = None`.

- [ ] **Step 4: Run all tests and watch them pass**

Run: `.venv/Scripts/python -m pytest -q`
Expected: all pass. UI tests that list exact overview columns may need updating in Task 4.

- [ ] **Step 5: Commit**

```bash
git add vibetrader/services.py tests/test_services.py
git commit -m "feat: move lines in overview and daily review, recent moves, flip line in the valuation view"
```

---

### Task 4: UI and docs

**Files:**
- Modify: `ui/common.py`, `ui/views/daily.py`, `ui/views/stock.py`, `tests/test_ui.py`, `CLAUDE.md`, `docs/roadmap.md`

**Interfaces:**
- Consumes: Task 3's `move` columns, `recent_moves` and `ValuationView.flip`.

- [ ] **Step 1: Write the failing tests** in `tests/test_ui.py`:
  - `test_overview_shows_move_column`: the `move` column is present.
  - `test_daily_shows_move_column`: the positions dataframe has `move`.
  - `test_news_tab_shows_recent_moves`: the subheader "最近的异动" is present (a caption when there are none).
  - `test_checks_tab_shows_flip_test`: the subheader "翻转测试" is present on RKLB.

- [ ] **Step 2: Run them and watch them fail**

Run: `.venv/Scripts/python -m pytest tests/test_ui.py -q`
Expected: the new tests FAIL.

- [ ] **Step 3: Implement**
  - **`OVERVIEW_LABELS["move"]`:** `TextColumn("异动", help="大涨大跌时：大盘还是个股原因，以及当天公司公告（收盘后数据）")`.
  - **`daily.py`:** add `"move"` after `"day_change_pct"`, labelled the same way.
  - **`stock.py` `news_tab`:** subheader 最近的异动. Show a dataframe of `recent_moves(t)` with 日期 / 异动, or the caption "最近 30 个交易日没有异动。"
  - **`checks_tab`:** subheader 翻转测试, caption "只作对照：倍数和折现率小幅变动时，结论是否还成立。", then `view.flip` or "—".

- [ ] **Step 4: Docs**
  - **`CLAUDE.md`:** add a bullet "Move attribution and flip test" covering the modules, the fixed rules and where they show.
  - **`docs/roadmap.md`:**
    - step 3 → done (merged);
    - step 4 → built on `feat/moves-and-flip`;
    - mention that r − g was dropped and why.

- [ ] **Step 5: Run everything and check real data**

Run: `.venv/Scripts/python -m pytest -q; .venv/Scripts/python -m ruff check .; .venv/Scripts/python -m ruff format vibetrader tests ui`
Expected: green, ruff clean.

Then run the scratchpad `pages.py` (AppTest of every page on real data) and print `recent_moves` for each held stock.
Expected:
- no exceptions;
- lines read naturally;
- QBTS / OKLO market-wide days are labelled 主要跟随大盘 where QQQ also moved.

- [ ] **Step 6: Commit**

```bash
git add ui tests/test_ui.py CLAUDE.md docs/roadmap.md
git commit -m "feat: 异动 column, 最近的异动 and 翻转测试 on the pages"
```
