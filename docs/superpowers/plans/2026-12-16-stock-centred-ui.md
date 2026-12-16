# Stock-centred UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the function-organised Streamlit pages with a 总览 page (all stocks, by weight) and a 个股 page (one
stock, four tabs). The whole UI is in Chinese.

**Architecture:** New `Service.overview()`, `Service.universe()` and `Service.facts()` build everything per-ticker in
`vibetrader/`. Pages only call `Service` and format. `ui/views/overview.py` and `ui/views/stock.py` replace
`holdings.py`, `position.py` and `valuation.py`. The stock page keeps the ticker in the `t` query parameter.

**Tech Stack:** Python 3.12, Streamlit 1.68 (`st.navigation`, `st.tabs`, `st.query_params`, dataframe row selection,
`st.switch_page(..., query_params=)`), pandas, pytest + `streamlit.testing.v1.AppTest`, ruff.

**Spec:** `docs/superpowers/specs/2026-12-16-stock-centred-ui-design.md`

## Global Constraints

- `ui/` imports only `vibetrader.services`, `vibetrader.charts`, `vibetrader.models` (and `ui.common`). Nothing in
  `vibetrader/` imports Streamlit.
- Page scripts live in `ui/views/`, never `ui/pages/`.
- `get_service()` stays uncached.
- All page text in Chinese. Tickers, `$` amounts and file names stay as they are. Error details (`LedgerError`,
  `ValuationError`, fetch/update-log messages) may stay English under a Chinese prefix.
- No new settings, data sources or calculations. `update.py` doesn't change. Facts are still fetched only for tickers
  with a valuation file.
- Frames from `Service` keep English column names. Pages set Chinese labels with `column_config`. Valuation tables
  that are already Chinese stay as they are.
- Tests never hit the network. Run commands: `.venv/Scripts/python -m pytest -q`, and
  `.venv/Scripts/python -m ruff check vibetrader tests ui && .venv/Scripts/python -m ruff format vibetrader tests ui`.

## Review Focus

- A held ticker with no stored price: the overview row must show `—` for price and 相对现价 (NaN, never 0). Account
  totals follow the existing NaN rule.
- A valuation file that fails to load: overview note plus `文件有误`; the stock page's 概况 and 消息与财报 still render.
- A `?t=` value in lower case or unknown: lower case resolves (`rklb` → `RKLB`); unknown falls back to the first
  ticker with an info line.
- Empty store (no prices yet): 总览 and 个股 show the Chinese "no data" info, no traceback.
- A ticker with a valuation file but no position and no prices (valuation-only, file price fallback): appears under 观察
  and its stock page renders all tabs.

---

### Task 1: Service — overview, universe, facts; Chinese display strings

**Files:**
- Modify: `vibetrader/services.py`
- Test: `tests/test_services.py`

**Interfaces:**
- Produces:
  - `OVERVIEW_COLUMNS: list[str] = ["ticker", "weight", "market_value", "day_change_pct", "close",
    "unrealized_pct", "band", "weighted", "weighted_vs_price", "next_earnings", "earnings_timing",
    "days_to_earnings"]`
  - `WATCH_COLUMNS = [c for c in OVERVIEW_COLUMNS if c not in ("weight", "market_value", "unrealized_pct")]`
  - `BAD_FILE = "文件有误"`
  - `NO_VALUATION_FACTS = "只有建立了估值文件的股票才会获取 SEC 财报数据。"`
  - `@dataclass class Overview: day: date | None; account: dict | None; holdings: pd.DataFrame; watch: pd.DataFrame;
    notes: list[str]`
  - `Service.overview() -> Overview`: `account` is `snapshot.account_on(trades, prices, day)`, or `None` without
    trades or prices. `holdings` uses `OVERVIEW_COLUMNS`, sorted by `weight` descending with NaN last. `watch` uses
    `WATCH_COLUMNS`: watchlist + valuation tickers not held, sorted by ticker. `band` is `None` without a file and
    `BAD_FILE` when `load_valuation` raises `ValueError`. `weighted_vs_price = weighted / result.price - 1` (NaN when
    either is missing). Each valuation is evaluated once.
  - Notes: `f"{tk} 的估值文件有误：{e}"` per bad file; for a held ticker with a missing price
    `f"{tk} 没有价格数据"`; stale price `f"{tk} 的最新价格是 {price_date} 的"`.
  - `Service.universe() -> list[str]`: held (by weight desc), then valuation tickers not held, then watchlist, then
    traded-but-closed. Deduplicated, upper-case.
  - `Service.facts(ticker) -> tuple[pd.DataFrame | None, str | None]`: `(facts_table, None)` when facts are stored,
    else `(None, note)`. The note is `NO_VALUATION_FACTS` when the ticker has no valuation file, else
    `self._facts_note(tk)`. Scale shares with `fix_share_scale(vf, …)` when the file loads; unscaled when it doesn't.
  - `DailyReview.warnings` strings become `f"{tk} 在 {day} 及之前没有价格"` and `f"{tk} 的最新价格是 {price_date} 的"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_services.py`. Reuse `make_research(tmp_path, …)` and the
  existing NVDA/AAPL fixtures (read the file's helpers first).

```python
def test_overview_sorted_by_weight_with_valuation_columns(tmp_path):
    svc = make_research(tmp_path)  # holds AAPL (+ whatever the helper buys); NVDA has a valuation file
    ov = svc.overview()
    assert list(ov.holdings.columns) == OVERVIEW_COLUMNS
    w = ov.holdings["weight"].tolist()
    assert w == sorted(w, reverse=True)
    assert ov.account is not None and "total" in ov.account


def test_overview_watch_has_valuation_only_tickers(tmp_path):
    svc = make_research(tmp_path)
    row = svc.overview().watch.set_index("ticker").loc["NVDA"]
    assert row["band"] and row["weighted"] > 0
    assert list(svc.overview().watch.columns) == WATCH_COLUMNS


def test_overview_bad_file_is_a_note_not_an_error(tmp_path):
    svc = make_research(tmp_path)
    (tmp_path / "research" / "NVDA" / "valuation.yaml").write_text("ticker: NVDA\n", encoding="utf-8")
    ov = svc.overview()
    assert ov.watch.set_index("ticker").loc["NVDA", "band"] == BAD_FILE
    assert any(n.startswith("NVDA 的估值文件有误") for n in ov.notes)


def test_universe_order_and_dedup(tmp_path):
    svc = make_research(tmp_path)
    u = svc.universe()
    held = list(svc.holdings().sort_values("weight", ascending=False)["ticker"])
    assert u[: len(held)] == held and len(u) == len(set(u)) and "NVDA" in u


def test_facts_without_valuation_file_explains(tmp_path):
    table, note = make_research(tmp_path).facts("AAPL")
    assert table is None and note == NO_VALUATION_FACTS


def test_daily_warnings_are_chinese(tmp_path):
    ...  # build a store where a held ticker's last price is older than the day; assert "的最新价格是" in warnings
```

  Adapt the helper names to what `tests/test_services.py` actually provides. The assertions above are the
  contract. For the daily-warning test, reuse whatever existing test produces a stale warning and switch its
  expected text.

- [ ] **Step 2: Run them and watch them fail.** Run `.venv/Scripts/python -m pytest tests/test_services.py -q -k
  "overview or universe or facts_without or daily_warnings"`. Expected: FAIL (ImportError / AttributeError on
  `overview`, `OVERVIEW_COLUMNS`).

- [ ] **Step 3: Implement** the interfaces above in `vibetrader/services.py`. Reuse `holdings()`, `watchlist_table()`
  (for close/day change of watch tickers), `next_earnings()`, `valuation_tickers()`, `load_valuation`/`evaluate`
  as `valuation()` does. Factor out a private `_evaluate(ticker) -> ValuationResult` if that keeps `valuation()`
  and `overview()` from duplicating the price/facts/^TNX wiring. Update any existing test that asserted the old
  English warning strings.

- [ ] **Step 4: Run the whole suite.** Run `.venv/Scripts/python -m pytest -q`. Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add vibetrader/services.py tests/test_services.py
git commit -m "feat: overview, universe and facts service calls for the stock-centred UI"
```

---

### Task 2: 总览 page, navigation, Chinese common helpers

**Files:**
- Create: `ui/views/overview.py`
- Modify: `ui/streamlit_app.py`, `ui/common.py`, `tests/test_ui.py`

**Interfaces:**
- Consumes: `Service.overview()`, `OVERVIEW_COLUMNS`, `WATCH_COLUMNS`, `BAD_FILE` (Task 1); `Service.allocation(by)`.
- Produces:
  - Navigation in `streamlit_app.py`:
    `st.Page("views/overview.py", title="总览", url_path="overview", default=True)`,
    `st.Page("views/stock.py", title="个股", url_path="stock")`, `views/daily.py` "每日复盘", `views/trades.py`
    "交易记录", `views/status.py` "数据状态". During this task `stock.py` doesn't exist yet: create it as a
    one-line placeholder (`st.title("个股")`) so navigation loads. Task 3 replaces it. Keep `holdings.py` and
    `position.py` until Task 3, but remove them from the navigation now.
  - `ui/common.py`: `OVERVIEW_LABELS: dict[str, column_config]` mapping `OVERVIEW_COLUMNS` to Chinese labels (代码,
    仓位, 市值, 今日, 现价, 浮动盈亏, 估值区间, 加权估值, 相对现价, 下次财报, 时间, 距今天数). Also Chinese text for
    `guard` (`trades.csv 有问题：{e}。改好文件后刷新。`, `缺少文件：{filename}`) and `require_data`
    (`还没有价格数据。打开「数据状态」页，点击「更新价格」。`).
  - Row click: `st.dataframe(..., on_select="rerun", selection_mode="single-row", key=...)`. When a row is selected,
    `st.switch_page("views/stock.py", query_params={"t": ticker})`.

- [ ] **Step 1: Write the failing tests** in `tests/test_ui.py`:

```python
def test_overview_renders_holdings_and_watch(populated):
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert at.title[0].value == "总览"
    frames = [df.value for df in at.dataframe]
    assert any("AAPL" in f["ticker"].tolist() for f in frames if "ticker" in f)
    assert any("RKLB" in f["ticker"].tolist() for f in frames if "ticker" in f)  # valuation-only → 观察


def test_overview_shows_bad_file_note(populated, research):
    (research / "RKLB" / "valuation.yaml").write_text("ticker: RKLB\n", encoding="utf-8")
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    assert not at.exception and any("估值文件有误" in w.value for w in at.warning)


def test_main_app_opens_on_overview(populated):
    at = AppTest.from_file(str(UI / "streamlit_app.py")).run(timeout=30)
    assert not at.exception and at.title[0].value == "总览"
```

  Add `"overview.py"` to `PAGES` and to the empty-store parametrisation (expects `len(at.info) > 0`).

- [ ] **Step 2: Run them and watch them fail.** Run `.venv/Scripts/python -m pytest tests/test_ui.py -q -k
  overview`. Expected: FAIL (file not found).

- [ ] **Step 3: Implement** `ui/views/overview.py` as the spec's 总览 section describes:
  - title 总览 and caption `数据截至 {day}`;
  - account metrics 账户总值 and 今日变化 (`money`/`pct` helpers);
  - notes as `st.warning`;
  - subheader 持仓 with the holdings frame and row-click navigation;
  - subheader 观察 with the watch frame;
  - subheader 资产分布 with the allocation radio (按股票 / 按策略 → `"ticker"` / `"strategy"`) and the chart.

  Show `band` `None` as `—`. Update `streamlit_app.py` and `ui/common.py` as in Interfaces.

- [ ] **Step 4: Run the whole suite.** Run `.venv/Scripts/python -m pytest -q`. Expected: all pass. Fix the
  `test_ledger_error_shown` page path (point it at `overview.py`) if it referenced `holdings.py`.

- [ ] **Step 5: Commit**

```bash
git add ui tests/test_ui.py
git commit -m "feat: 总览 page as the default, Chinese navigation and common messages"
```

---

### Task 3: 个股 page with four tabs; remove Holdings/Position/Valuation pages

**Files:**
- Create: `ui/views/stock.py` (replace the Task 2 placeholder)
- Delete: `ui/views/holdings.py`, `ui/views/position.py`, `ui/views/valuation.py`
- Modify: `tests/test_ui.py`

**Interfaces:**
- Consumes: `Service.universe()`, `Service.facts()` (Task 1); existing `holdings()`, `position_detail()`,
  `earnings_history()`, `filings()`, `valuation()`, `changes()`, `write_report()`, `valuation_tickers()`.
- Produces: a page with a selector (`st.selectbox("股票", universe)`) synced to `st.query_params["t"]`, with
  `.upper()` on read. Then `st.tabs(["概况", "估值", "检验", "消息与财报"])`. One function per tab inside
  `stock.py`: `_summary(svc, t)`, `_valuation(svc, t)`, `_checks(svc, t)`, `_news(svc, t)`.

Tab contents (from the spec, all labels in Chinese):

- **概况** = today's `position.py` (range radio 3个月/6个月/1年/全部, the 50/200 日均线 and 布林带 toggles,
  technical tiles, candlestick, trades table). Above it go position tiles from the ticker's `holdings()` row: 持股,
  平均成本, 市值, 仓位, 浮动盈亏, 已实现盈亏. Show `未持有` when the ticker is not held.
- **估值** = today's `valuation.py` from the version/basis info line through the change log and the 写报告 button,
  minus 现实检验, 现金流检验 and the SEC facts. Subheaders become 情景, 敏感性（基准情景，每股价值）, 观察项, 证伪条件,
  变更记录（最新在前）. No file: `st.info("还没有估值文件。需要时让 Claude 用 scenario-valuation 技能建立。")`. Bad file:
  `st.error(f"估值文件有误：{e}")`.
- **检验** = subheaders 现实检验 (caption: 每个情景的假设与公司最新财报数字的对比), 现金流检验 (existing caption), and
  估值参数与最新财报对照 (`svc.changes(t).comparison`, when not None). No file / bad file: same messages as 估值.
- **消息与财报**:
  - when a valuation file loads: subheader 自估值以来的变化, then `changes.market` and the `changes.relative` lines;
  - 财报 (`earnings_history`, Chinese `EARNINGS_CONFIG` labels);
  - SEC 申报文件（近一年） (`filings([t])`, Chinese `FILING_CONFIG` labels);
  - 最新财报数据（SEC） from `svc.facts(t)`: the table, or the note as a caption.

- [ ] **Step 1: Write the failing tests.** Move the valuation-page tests to `stock.py` with `at.query_params["t"] =
  "RKLB"` before `.run()`, and update their expected labels: `Reality check` → `现实检验`, and the first selectbox is
  now 股票. Add:

```python
def _stock(t):
    at = AppTest.from_file(str(UI / "views" / "stock.py"))
    at.query_params["t"] = t
    return at.run(timeout=30)


@pytest.mark.parametrize("t", ["AAPL", "RKLB", "AMZN", "rklb"])  # held, valuation-only, watch-only, lower case
def test_stock_page_tabs_render(populated, t):
    at = _stock(t)
    assert not at.exception, at.exception
    assert [tab.label for tab in at.tabs] == ["概况", "估值", "检验", "消息与财报"]
    assert at.selectbox[0].value == t.upper()


def test_stock_page_without_valuation_says_so(populated):
    at = _stock("AAPL")
    assert any("还没有估值文件" in i.value for i in at.info)
    assert any("只有建立了估值文件" in c.value for c in at.caption)


def test_stock_page_bad_file_keeps_other_tabs(populated, research):
    (research / "RKLB" / "valuation.yaml").write_text("ticker: RKLB\n", encoding="utf-8")
    at = _stock("RKLB")
    assert not at.exception and any("估值文件有误" in e.value for e in at.error)
    assert any(h.value.startswith("SEC 申报文件") for h in at.subheader)


def test_stock_page_unknown_ticker_falls_back(populated):
    at = _stock("ZZZZ")
    assert not at.exception and at.selectbox[0].value == "AAPL"
```

  `PAGES` becomes `["overview.py", "stock.py", "daily.py", "trades.py", "status.py"]`. The empty-store test covers
  `overview.py`, `stock.py` and `daily.py`. `test_no_legacy_pages_folder` asserts `(UI / "views" / "stock.py").exists()`.

- [ ] **Step 2: Run them and watch them fail.** Run `.venv/Scripts/python -m pytest tests/test_ui.py -q -k stock`.
  Expected: FAIL (no tabs on the placeholder).

- [ ] **Step 3: Implement** `ui/views/stock.py` per Interfaces and the tab list. Delete `holdings.py`,
  `position.py` and `valuation.py`. Don't call `svc.valuation()` twice per run: call it once and pass the view (or the
  error) to the 估值 and 检验 tabs. Call `svc.changes()` only when the file loads.

- [ ] **Step 4: Run the whole suite.** Run `.venv/Scripts/python -m pytest -q`. Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add -A ui tests/test_ui.py
git commit -m "feat: 个股 page with 概况/估值/检验/消息与财报 tabs; drop the old pages"
```

---

### Task 4: Chinese 每日复盘, 交易记录, 数据状态; docs

**Files:**
- Modify: `ui/views/daily.py`, `ui/views/trades.py`, `ui/views/status.py`, `ui/common.py` (`SIGNAL_CONFIG`,
  `FILING_CONFIG`, `EARNINGS_CONFIG`, `NEXT_EARNINGS_CONFIG` labels), `tests/test_ui.py`, `CLAUDE.md`, `README.md`

**Interfaces:**
- Consumes: nothing new.
- Produces: Chinese titles 每日复盘 / 交易记录 / 数据状态, subheaders, captions, metric labels, buttons (更新价格),
  filters (全部), and column labels via `column_config`. The SEC-contact warning on 数据状态 is in Chinese and keeps
  the `settings.toml` path and the TOML example verbatim.

- [ ] **Step 1: Update the tests first.** `test_daily_shows_earnings_and_filings` expects subheaders containing `财报`
  and `SEC 申报`. `test_status_explains_missing_sec_contact` still finds `settings.toml`.
  `test_status_page_survives_malformed_settings` keeps matching the English detail `not valid` (an error detail).
  Add:

```python
@pytest.mark.parametrize("page,title", [("daily.py", "每日复盘"), ("trades.py", "交易记录"), ("status.py", "数据状态")])
def test_pages_have_chinese_titles(populated, page, title):
    at = AppTest.from_file(str(UI / "views" / page)).run(timeout=30)
    assert not at.exception and at.title[0].value == title
```

- [ ] **Step 2: Run them and watch them fail.** Run `.venv/Scripts/python -m pytest tests/test_ui.py -q -k
  "chinese_titles or daily_shows"`. Expected: FAIL (English titles).

- [ ] **Step 3: Translate the three pages and the shared column configs.** Then update CLAUDE.md:
  - the page list and the overview/stock structure;
  - "UI text is Chinese; error details may stay English";
  - the `test_no_legacy_pages_folder` note now names `stock.py`.

  Update the README's UI section to match.

- [ ] **Step 4: Run the whole suite and the linters.** Run `.venv/Scripts/python -m pytest -q` and `.venv/Scripts/python
  -m ruff check vibetrader tests ui && .venv/Scripts/python -m ruff format vibetrader tests ui`. Expected: all pass;
  ruff clean.

- [ ] **Step 5: Look at it running.** Restart Streamlit on 8502 (stop the old background server first) and open 总览
  and 个股 for RKLB and one ticker without a valuation file. Clicking a 持仓 row should open its stock page. Fix anything
  that throws.

- [ ] **Step 6: Commit**

```bash
git add ui tests/test_ui.py CLAUDE.md README.md
git commit -m "feat: Chinese 每日复盘/交易记录/数据状态 pages; docs for the stock-centred UI"
```
