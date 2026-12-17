# Risk board (风险) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A 风险 page that shows each held stock's typical move, usual one-month range, earnings reaction, own share
and beta, plus an account summary and the groups that move together beyond the market.

**Architecture:** Pure functions in `vibetrader/analysis/risk.py` over close series and earnings times;
`Service.risk() -> RiskView` gathers holdings, prices and earnings; `ui/views/risk.py` renders it; the page joins
`st.navigation` after 总览.

**Tech Stack:** Python 3.12, pandas, numpy, Streamlit 1.68 (AppTest), pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-17-risk-board-design.md`

## Global Constraints

- All user text is Chinese; plain words; no new settings; missing data never 0 (NaN → `—`).
- Free end-of-day data only; tests never hit the network (`FakeProvider`); UI tests use AppTest.
- `ui/` imports only `vibetrader.services`, `vibetrader.charts`, `vibetrader.models` and `ui.common`; page lives in
  `ui/views/` (never `ui/pages/`).
- Escape `$` in `st.markdown` text.
- Format with `.venv/Scripts/python -m ruff format vibetrader tests ui` only; `ruff check .` must pass.
- No verdicts, no option prices, no "diversify" wording, no red colouring of large positions.

## Review Focus

1. **Announcement on a weekend or holiday** (e.g. Sunday): the reaction day is the next market day, compared with the
   last close before it. Pinned in Task 1, `test_earnings_reaction_weekend`.
2. **A held ticker with no prices at all** (new buy, fetch failed): its row shows `—` everywhere, and the account
   summary says a price is missing instead of a total. Pinned in Task 2, `test_risk_missing_price`.
3. **No holdings** (empty holdings.csv or cash only): the page renders an info line, no exception. Pinned in Task 2,
   `test_risk_no_holdings` and the UI page test.
4. **Two stocks with fewer than 60 shared days** are not linked, but each still links to others. Pinned in Task 1,
   `test_groups_pair_needs_shared_days`.
5. **A single stock with a constant price** (zero variance): no division by zero; beta/own share are `—`. Pinned in
   Task 1, `test_market_fit_flat_series`.

---

### Task 1: Risk calculations

**Files:**
- Create: `vibetrader/analysis/risk.py`
- Test: `tests/test_risk.py`

**Interfaces:**
- Produces (all inputs are `pd.Series` of closes indexed by `date`, ascending; NaN means "not enough history"):
```python
SD_DAYS = 60; MONTH_DAYS = 21; FIT_DAYS = 250; FIT_MIN = 60
GROUP_DAYS = 120; GROUP_LINK = 0.5; GROUP_MIN_SHARED = 60; EARNINGS_N = 8

def daily_sd(closes: pd.Series) -> float
    # population std of the last SD_DAYS close-to-close returns; NaN with fewer than SD_DAYS returns
def month_range(sd: float) -> float
    # sd * sqrt(MONTH_DAYS)
def market_fit(stock: pd.Series, market: pd.Series) -> tuple[float, float]
    # (beta, own_share = 1 − R²) over the last FIT_DAYS joined returns; (NaN, NaN) with fewer than FIT_MIN,
    # or when either series has zero variance
def earnings_reaction(closes: pd.Series, whens: list[datetime], last_day: date) -> tuple[float, int]
    # mean |return| on the reaction day of the last EARNINGS_N usable announcements, and their count; (NaN, 0) if none
def own_groups(closes: dict[str, pd.Series], market: pd.Series) -> tuple[list[tuple[list[str], float]], list[str], int]
    # (groups of ≥ 2 with their all-pairs average correlation, tickers too short to group, M = number of groups
    #  counting singletons and too-short tickers)
```
- Earnings reaction day (spec "Earnings reaction"): convert with `moves._local`; midnight → skip; time < 09:30 →
  first market day ≥ the date; otherwise first market day > the date. Return = close(reaction day) ÷ close(previous
  market day) − 1. Only reaction days ≤ `last_day`. Market days = the index of `closes`.
- Groups: own part per stock = return − beta × QQQ return (beta from `market_fit`; a stock with NaN beta is
  "too short"); correlations over the last GROUP_DAYS rows of the joined frame, pairwise on shared non-NaN dates; link
  when shared ≥ GROUP_MIN_SHARED and corr ≥ GROUP_LINK; connected components; group average over pairs with ≥
  GROUP_MIN_SHARED shared dates; groups sorted by size descending, tickers alphabetical.

- [ ] **Step 1: Write the failing tests** (`tests/test_risk.py`; build series with a helper
  `_series(returns, start=date(2025, 1, 2))` that compounds returns from 100 over business days, and seed numpy:
  `rng = np.random.default_rng(1)`)

```python
def test_daily_sd_needs_60_returns():
    r = rng.normal(0, 0.02, 59)
    assert math.isnan(daily_sd(_series(r)))
    s = _series(np.tile([0.01, -0.01], 40))
    assert daily_sd(s) == pytest.approx(0.01, rel=0.02)


def test_month_range():
    assert month_range(0.01) == pytest.approx(0.01 * math.sqrt(21))


def test_market_fit_beta_and_own_share():
    m = rng.normal(0, 0.01, 300)
    stock = 2 * m  # moves exactly twice the market
    beta, own = market_fit(_series(stock), _series(m))
    assert beta == pytest.approx(2.0, abs=1e-6) and own == pytest.approx(0.0, abs=1e-6)
    noise = rng.normal(0, 0.03, 300)
    beta, own = market_fit(_series(noise), _series(m))
    assert own > 0.9


def test_market_fit_short_history():
    m = rng.normal(0, 0.01, 50)
    assert all(math.isnan(x) for x in market_fit(_series(m), _series(m)))


def test_market_fit_flat_series():
    m = rng.normal(0, 0.01, 100)
    assert all(math.isnan(x) for x in market_fit(_series(np.zeros(100)), _series(m)))


def test_earnings_reaction_before_and_after():
    s = _series(np.zeros(30))  # flat …
    days = list(s.index)
    s[days[10]:] *= 1.10      # … +10% on day 10's close
    s[days[20]:] *= 0.95      # … −5% on day 20's close
    before_open = datetime.combine(days[10], time(8, 0))
    after_close = datetime.combine(days[19], time(16, 5))
    move, n = earnings_reaction(s, [before_open, after_close], days[-1])
    assert n == 2 and move == pytest.approx((0.10 + 0.05) / 2)


def test_earnings_reaction_skips_unknown_time_and_future():
    s = _series(np.zeros(30))
    days = list(s.index)
    unknown = datetime.combine(days[5], time(0, 0))
    future = datetime.combine(days[-1], time(16, 5))  # reaction day after last_day
    assert earnings_reaction(s, [unknown, future], days[-1]) == (pytest.approx(math.nan, nan_ok=True), 0)


def test_earnings_reaction_weekend():
    s = _series(np.zeros(30))
    days = list(s.index)
    monday = next(d for d in days[1:] if d.weekday() == 0)
    s[monday:] *= 1.08
    sunday = datetime.combine(monday - timedelta(days=1), time(17, 0))
    assert earnings_reaction(s, [sunday], days[-1]) == (pytest.approx(0.08), 1)


def test_earnings_reaction_last_eight():
    s = _series(np.zeros(60))
    days = list(s.index)
    whens = [datetime.combine(days[i], time(8, 0)) for i in range(2, 50, 4)]  # 12 announcements
    assert earnings_reaction(s, whens, days[-1])[1] == 8


def test_own_groups():
    m = rng.normal(0, 0.01, 200)
    theme = rng.normal(0, 0.02, 200)
    a = _series(m + theme + rng.normal(0, 0.005, 200))
    b = _series(m + theme + rng.normal(0, 0.005, 200))
    c = _series(m + rng.normal(0, 0.02, 200))  # only the market in common
    groups, short, count = own_groups({"A": a, "B": b, "C": c}, _series(m))
    assert [g for g, _ in groups] == [["A", "B"]] and groups[0][1] > 0.5
    assert short == [] and count == 2


def test_groups_too_short_ticker():
    m = rng.normal(0, 0.01, 200)
    new = _series(rng.normal(0, 0.02, 40), start=date(2025, 9, 1))
    groups, short, count = own_groups({"A": _series(m * 2), "NEW": new}, _series(m))
    assert short == ["NEW"] and count == 2


def test_groups_pair_needs_shared_days():
    m = rng.normal(0, 0.01, 300)
    theme = rng.normal(0, 0.02, 300)
    market = _series(m)
    days = list(market.index)
    z = _series(m + theme + rng.normal(0, 0.002, 300))
    x = z.iloc[:280] * 1.0  # stops 20 days early: ~49 days shared with y inside the last 120
    y = z.iloc[230:] * 1.0  # only the last 70 days: 69 returns, beta measurable
    groups, short, count = own_groups({"X": x, "Y": y, "Z": z}, market)
    assert short == [] and [g for g, _ in groups] == [["X", "Y", "Z"]] and count == 1  # linked through Z only
```

- [ ] **Step 2: Run them** — `.venv/Scripts/python -m pytest tests/test_risk.py -q`; Expected: FAIL (no module).
- [ ] **Step 3: Implement `vibetrader/analysis/risk.py`** per the Interfaces block (numpy/pandas only; reuse
  `moves._local`).
- [ ] **Step 4: Run them** — Expected: PASS; `ruff check .` clean.
- [ ] **Step 5: Commit** — `git add vibetrader/analysis/risk.py tests/test_risk.py && git commit -m "feat: risk calculations"`

---

### Task 2: Service, page, navigation

**Files:**
- Modify: `vibetrader/services.py` (`RiskView`, `RISK_COLUMNS`, `Service.risk`)
- Create: `ui/views/risk.py`
- Modify: `ui/streamlit_app.py` (page after 总览), `tests/test_ui.py` (`PAGES` gains `"risk.py"`)
- Modify: `CLAUDE.md` (one bullet; 风险 in the pages bullet), `docs/roadmap.md` (step 5 holding review → done, merged;
  new row 6 风险 on `feat/risk-board`)
- Test: `tests/test_services.py`, `tests/test_ui.py`

**Interfaces:**
- Consumes: Task 1 functions.
- Produces:
```python
RISK_COLUMNS = ["ticker", "market_value", "daily_sd", "month_sd", "month_usd", "next_earnings",
                "earnings_timing", "earnings_move", "earnings_count", "own_share", "beta"]

@dataclass
class RiskView:
    day: date | None
    table: pd.DataFrame                      # RISK_COLUMNS, held stocks, market_value descending
    summary: list[str]                       # plain Chinese sentences
    groups: list[tuple[list[str], float]]
    notes: list[str]                         # e.g. "NEW 历史太短，未参与分组"

def risk(self) -> RiskView
```
- `earnings_timing` in Chinese: `before open` → `盘前`, `after close` → `盘后`, `during market` → `盘中`, else `""`.
- Summary sentence 1: `QQQ 跌 5% → 账户约 −$X（−Y%）` with X = Σ market_value × beta × 0.05 (beta 1.0 where NaN) and
  Y = X ÷ `account_value(...)["total"]`; when any beta was NaN append `（N 只股票上市不久，按与大盘同幅度估算）`; when a
  held price is missing or the total is NaN, the sentence is `有持仓缺少价格，暂不计算账户合计。` instead.
- Summary sentence 2: `{n} 只股票，走势上分成 {M} 组`.
- No holdings → `RiskView(day, empty table, [], [], ["没有持仓"])`.

- [ ] **Step 1: Write the failing tests**

`tests/test_services.py` (helper `_noisy(base, seed)` returning a `daily()`-shaped frame whose closes follow seeded
random returns; `_risk_svc(tmp_path)` = `make(tmp_path, provider=FakeProvider({**BARS, "AAPL": _noisy(100, 1),
"MSFT": _noisy(200, 2), "QQQ": _noisy(300, 3)}))`):
```python
def test_risk_table_rows_and_columns(tmp_path):
    v = _risk_svc(tmp_path).risk()
    assert list(v.table.columns) == RISK_COLUMNS and sorted(v.table["ticker"]) == ["AAPL", "MSFT"]
    assert v.table["market_value"].is_monotonic_decreasing
    assert (v.table["daily_sd"] > 0).all() and (v.table["month_sd"] > v.table["daily_sd"]).all()


def test_risk_summary_sentences(tmp_path):
    v = _risk_svc(tmp_path).risk()
    assert v.summary[0].startswith("QQQ 跌 5% → 账户约 −$")
    assert v.summary[1].startswith("2 只股票，走势上分成 ")


def test_risk_missing_price(tmp_path):
    svc = make(tmp_path, holdings=[*HOLDINGS, "ZZZZ,1,10,科技,broker-a,2026-01-02,"])
    v = svc.risk()
    row = v.table.set_index("ticker").loc["ZZZZ"]
    assert math.isnan(row["daily_sd"]) and v.summary[0] == "有持仓缺少价格，暂不计算账户合计。"


def test_risk_no_holdings(tmp_path):
    v = make(tmp_path, holdings=["CASH,100,,现金,broker-a,,"]).risk()
    assert v.table.empty and v.notes == ["没有持仓"]
```

`tests/test_ui.py`: add `"risk.py"` to `PAGES` (the parametrized render test covers it), and
```python
def test_risk_page_shows_table(populated):
    at = AppTest.from_file(str(UI / "views" / "risk.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert at.title[0].value == "风险"
    assert any("daily_sd" in d.value.columns for d in at.dataframe)


def test_navigation_has_risk_page():
    assert 'title="风险"' in (UI / "streamlit_app.py").read_text(encoding="utf-8")
```

- [ ] **Step 2: Run them** — Expected: FAIL (no `risk`, no page).
- [ ] **Step 3: Implement**
  - `Service.risk()`: `day = latest_day()`; `h = holdings(day)`; closes per held ticker and QQQ from
    `self.store.get_prices([...], end=day)` (via `moves._closes`); `earnings = self.store.get_earnings(tickers)`;
    `next_earnings(tickers)`; Task 1 functions; `account_value(self._book(), prices, day)` for the total.
  - `ui/views/risk.py`: `st.title("风险")`, caption `数据截至 {day} 收盘`; summary sentences as Markdown (escape `$`);
    `st.dataframe(table, hide_index=True, column_config=...)` with labels 代码 / 仓位 / 平时一天 / 一个月常见范围 /
    一个月 $ / 下次财报 / 时间 / 过去财报后一天 / 次数 / 个股自身占比 / 相对大盘 (percent formats for the ratios, dollar for
    money, `%.2f×`-style for beta); a caption with the three usage sentences from the spec's Goals; subheader
    `一起涨跌的组合`, one line per group `CCJ · OKLO（组内平均相关 0.47）`, the group caption sentence from the spec, and the
    notes; `st.info("没有持仓。")` when the table is empty.
  - `streamlit_app.py`: `st.Page("views/risk.py", title="风险", url_path="risk")` right after 总览.
  - CLAUDE.md bullet: `Risk board (风险)` — `analysis/risk.py`, design path, the column methods (60-day sd, ×√21,
    beta/1 − R² over 250 days ≥ 60, earnings reaction from the last 8 with known time), groups on own parts (0.5,
    120 days, ≥ 60 shared), QQQ −5% summary, no verdicts/option prices.
- [ ] **Step 4: Run the full suite and ruff** — Expected: all pass.
- [ ] **Step 5: Real-data check** — scratchpad `pages.py` (add `risk.py` to its page list) and print
  `Service(Settings.from_env()).risk()` summary and groups. Expected: no failures; groups match the spec's
  2026-12-17 example unless prices moved since.
- [ ] **Step 6: Commit** — `git commit -m "feat: 风险 page: per-stock risk, account summary, groups"`
