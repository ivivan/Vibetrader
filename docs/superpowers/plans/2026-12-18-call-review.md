# Call review (判断复核) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A 判断复核 page that scores the app's past calls (建议 changes and red lines turning 🔴) by their 1- and 3-month return relative to QQQ, from the saved `focus_snapshots`.

**Architecture:** Pure functions in `vibetrader/analysis/calls.py` find calls in the snapshots table and measure outcomes against split-adjusted stored closes; `Service.call_review()` assembles the frames; `ui/views/calls.py` shows them. The price update also keeps fetching prices for tickers with a call younger than 63 market days.

**Tech Stack:** Python 3.12, pandas, SQLite (existing store), Streamlit (`AppTest`), pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-18-call-review-design.md`

## Global Constraints

- Horizons: **21** and **63** market days (market days = dates of the QQQ series in the store); benchmark **QQQ**.
- 超额收益 = stock return − QQQ return; return = end close / start close − 1, both from `PriceStore.get_prices` (split-adjusted), never the snapshot's `close`.
- A group shows averages only with **≥ 5** matured calls; otherwise the text `样本太少（N 次），还不能下结论`.
- `—` is never a call and is skipped when finding the previous label; a snapshot with `lines` NULL is skipped for red lines.
- UI text Chinese; `ui/` imports only `vibetrader.services` / `charts` / `models` / `ui.common`; pages live in `ui/views/`.
- No network in tests; format `ruff format vibetrader tests ui`; run with `PYTHONIOENCODING=utf-8`.

## Review Focus

1. A call made today (no later market days): every horizon `未到期`, summary counts it as a call but not matured → Task 1 `test_outcomes_not_matured_and_no_data`.
2. A stock split between the call and its end day: return must use adjusted closes (no −50% artefact) → Task 1 `test_outcomes_use_store_closes_not_snapshot`.
3. A call date that is not a market day in the QQQ series (snapshot saved on a weekend for Friday is stored under Friday, but guard anyway): start = the call date's close if present, else `无数据` → Task 1 `test_outcomes_not_matured_and_no_data`.
4. Snapshots table empty (fresh install): page renders with one plain sentence, no exception → Task 3 `test_calls_page_without_snapshots`.
5. A held stock sold and dropped from every list with a call 10 days old: the update still fetches its prices → Task 2 `test_update_keeps_prices_for_open_calls`.

---

### Task 1: Pure call finding and scoring (`analysis/calls.py`)

**Files:**
- Create: `vibetrader/analysis/calls.py`
- Test: `tests/test_calls.py`

**Interfaces:**
- Produces:
  - `HORIZONS = (21, 63)`, `MIN_MATURED = 5`, `HELD_LABELS = ("可以加仓", "继续持有", "考虑减仓")`, `WATCH_LABELS = ("可以买入", "继续观察", "暂不买入")`.
  - `@dataclass(frozen=True) Call(date: date, ticker: str, kind: str, label: str)`; `kind` is `"review"`, `"overheat"` or `"thesis_broken"`; for red lines `label` is the line text.
  - `find_calls(snapshots: pd.DataFrame) -> list[Call]` — input is `PriceStore.focus_snapshots()` (columns date, ticker, held, close, band, weighted, review, move, lines); output sorted by (date, ticker, kind, label).
  - `outcomes(calls: list[Call], prices: pd.DataFrame, benchmark: str = "QQQ", horizons: tuple[int, ...] = HORIZONS) -> pd.DataFrame` — one row per call: `date, ticker, kind, label, start, ex_21, ex_63, status_21, status_63, superseded`; `status_*` ∈ {"到期", "未到期", "无数据"}; `ex_*` NaN unless 到期; `superseded` = date of the next call of the same kind on the same ticker within the call's 63-day window, else None.
  - `summarize(out: pd.DataFrame, kinds: tuple[str, ...], min_matured: int = MIN_MATURED) -> pd.DataFrame` — one row per group (`label` for review, `kind` for red lines): `group, calls, matured_21, avg_21, beat_21, matured_63, avg_63, beat_63, note`; averages NaN and `note = "样本太少（N 次），还不能下结论"` (N = matured count at that horizon, the 21-day one in the note) when matured < `min_matured`.
  - `open_call_tickers(snapshots: pd.DataFrame, market_days: list[date], horizon: int = 63) -> set[str]` — tickers with any call whose 63-market-day end is not yet in `market_days`.

- [ ] **Step 1: Write the failing tests** in `tests/test_calls.py`. Helper `snap(day, ticker, review="继续持有", lines="[]", held=1)` builds one row; `frame(*rows)` builds the DataFrame (date as `date`). Prices helper `px(ticker, closes, start=date(2026, 1, 2))` builds rows on consecutive business days.

```python
def test_call_only_on_change_and_first_snapshot():
    df = frame(snap(D1, "A"), snap(D2, "A"), snap(D3, "A", review="可以加仓"))
    assert [(c.date, c.label) for c in find_calls(df)] == [(D1, "继续持有"), (D3, "可以加仓")]

def test_dash_is_skipped_not_a_previous_label():
    df = frame(snap(D1, "A"), snap(D2, "A", review="—"), snap(D3, "A"))
    assert [(c.date, c.label) for c in find_calls(df)] == [(D1, "继续持有")]

def test_held_to_watched_is_new_call():
    df = frame(snap(D1, "A"), snap(D2, "A", review="继续观察", held=0))
    assert [c.label for c in find_calls(df)] == ["继续持有", "继续观察"]

def test_red_line_hit_once_and_unusable_day_skipped():
    hit = '[{"group":"thesis_broken","text":"X","state":"hit","review_due":false,"new_leads":0}]'
    ok = hit.replace('"hit"', '"ok"')
    df = frame(snap(D1, "A", lines=ok), snap(D2, "A", lines=hit), snap(D3, "A", lines=None), snap(D4, "A", lines=hit))
    assert [(c.date, c.kind, c.label) for c in find_calls(df) if c.kind != "review"] == [(D2, "thesis_broken", "X")]

def test_red_line_already_hit_on_first_snapshot_counts():
    hit = '[{"group":"overheat","text":"Y","state":"hit","review_due":false,"new_leads":0}]'
    assert [(c.kind, c.label) for c in find_calls(frame(snap(D1, "A", lines=hit))) if c.kind != "review"] == [("overheat", "Y")]

def test_outcomes_excess_over_21_days():
    prices = pd.concat([px("A", [100] + [110] * 70), px("QQQ", [100] + [105] * 70)])
    out = outcomes([Call(date(2026, 1, 2), "A", "review", "可以加仓")], prices)
    r = out.iloc[0]
    assert r.status_21 == "到期" and r.ex_21 == pytest.approx(0.05) and r.status_63 == "到期"

def test_outcomes_not_matured_and_no_data():
    prices = pd.concat([px("A", [100] * 10), px("QQQ", [100] * 10)])
    out = outcomes([Call(date(2026, 1, 2), "A", "review", "继续持有"),
                    Call(date(2026, 1, 2), "B", "review", "继续持有"),
                    Call(date(2026, 1, 3), "A", "review", "继续持有")], prices)   # 1/3 is a Saturday
    assert list(out.status_21) == ["未到期", "无数据", "无数据"]

def test_outcomes_use_store_closes_not_snapshot():
    # the store holds adjusted closes (a 2:1 split already applied); the call's start is the adjusted close
    prices = pd.concat([px("A", [50] + [55] * 70), px("QQQ", [100] * 71)])
    out = outcomes([Call(date(2026, 1, 2), "A", "review", "可以加仓")], prices)
    assert out.iloc[0].ex_21 == pytest.approx(0.10)

def test_superseded_marks_older_call():
    prices = pd.concat([px("A", [100] * 80), px("QQQ", [100] * 80)])
    calls = [Call(date(2026, 1, 2), "A", "review", "可以加仓"), Call(date(2026, 1, 9), "A", "review", "继续持有")]
    out = outcomes(calls, prices)
    assert out.iloc[0].superseded == date(2026, 1, 9) and out.iloc[1].superseded is None

def test_summarize_hides_averages_under_five():
    out = pd.DataFrame({"kind": "review", "label": ["可以加仓"] * 4, "status_21": "到期", "ex_21": 0.1,
                        "status_63": "未到期", "ex_63": float("nan")})
    row = summarize(out, ("review",)).iloc[0]
    assert row.calls == 4 and row.matured_21 == 4 and math.isnan(row.avg_21)
    assert row.note == "样本太少（4 次），还不能下结论"

def test_summarize_averages_and_beats_with_five():
    out = pd.DataFrame({"kind": "review", "label": ["可以加仓"] * 5, "status_21": "到期",
                        "ex_21": [0.1, -0.1, 0.2, 0.05, 0.0], "status_63": "未到期", "ex_63": float("nan")})
    row = summarize(out, ("review",)).iloc[0]
    assert row.avg_21 == pytest.approx(0.05) and row.beat_21 == 3 and row.note is None

def test_open_call_tickers():
    df = frame(snap(date(2026, 1, 2), "A"), snap(date(2026, 1, 2), "B"))
    days = list(pd.bdate_range("2026-01-02", periods=40).date)
    assert open_call_tickers(df, days) == {"A", "B"}
    assert open_call_tickers(df, list(pd.bdate_range("2026-01-02", periods=70).date)) == set()
```

(D1–D4 = 2026-01-05 … 2026-01-08.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/test_calls.py -q`
Expected: FAIL (`ModuleNotFoundError: No module named 'vibetrader.analysis.calls'`)

- [ ] **Step 3: Implement `vibetrader/analysis/calls.py`.** End day = the market day `horizon` positions after the call date in the sorted QQQ dates (call date must itself be a QQQ date and have a stock close, else `无数据`); fewer later days → `未到期`; end day without a stock close → `无数据`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest tests/test_calls.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add vibetrader/analysis/calls.py tests/test_calls.py
git commit -m "feat: find and score the app's calls"
```

### Task 2: Service `call_review()` and prices for open calls

**Files:**
- Modify: `vibetrader/services.py` (`run_update()` price list; new `CallReview`, `call_review`)
- Test: `tests/test_services.py`

**Interfaces:**
- Consumes: Task 1 (`find_calls`, `outcomes`, `summarize`, `open_call_tickers`, label tuples).
- Produces:
  - `@dataclass CallReview(summary: pd.DataFrame, red_lines: pd.DataFrame, details: pd.DataFrame, first_day: date | None, note: str | None)`; `summary` rows ordered HELD_LABELS then WATCH_LABELS (only labels with calls); `red_lines` groups `过热红线` / `论文红线` (rename of kinds); `details` = outcomes newest first with a Chinese `call` column (`label` for review; `过热红线越线：「text」` / `论文红线越线：「text」`); `note` = `"还没有保存的判断：每次更新会保存一次，之后这里才有内容。"` when there are no snapshots, else None.
  - `Service.call_review() -> CallReview`.
  - `run_update()`: price `starts` built from `[*held, *tracked, *open_call_tickers(...)]` (prices only; events, facts, insider, sentiment, leads unchanged). `focus()`'s `tracked` set also includes them so their price failures show.

- [ ] **Step 1: Write the failing tests**

```python
def test_call_review_empty(tmp_path):
    view = make(tmp_path).call_review()
    assert view.first_day == TODAY and view.note is None    # make() ran one update → one snapshot day
    assert set(view.details["ticker"]) >= {"AAPL", "MSFT"}
    assert (view.details["status_21"] == "未到期").all()

def test_call_review_no_snapshots(tmp_path):
    svc = Service(Settings(tmp_path), provider=FakeProvider(BARS), today=lambda: TODAY, events=(EVENTS, EVENTS))
    assert svc.call_review().note == "还没有保存的判断：每次更新会保存一次，之后这里才有内容。"

def test_update_keeps_prices_for_open_calls(tmp_path):
    svc = make(tmp_path)
    svc.store.save_focus_snapshot(TODAY, [StockState("NFLX", False, 1.0, None, None, "继续观察", "—", ())])
    provider = FakeProvider({**BARS, "NFLX": daily(90)})
    svc.provider = provider
    svc.run_update()
    assert any(t == "NFLX" for t, *_ in provider.calls)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONIOENCODING=utf-8 .venv/Scripts/python -m pytest tests/test_services.py -q -k "call_review or open_calls"`
Expected: FAIL (`AttributeError: 'Service' object has no attribute 'call_review'`; NFLX not fetched)

- [ ] **Step 3: Implement** `CallReview`, `call_review()` and the price-list change. Market days for `open_call_tickers` = sorted QQQ dates from the store.

- [ ] **Step 4: Run the whole suite**

Run: `PYTHONIOENCODING=utf-8 .venv/Scripts/python -m pytest -q`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add vibetrader/services.py tests/test_services.py
git commit -m "feat: Service.call_review(); update keeps prices for open calls"
```

### Task 3: 判断复核 page and docs

**Files:**
- Create: `ui/views/calls.py`
- Modify: `ui/streamlit_app.py` (page after 每日复盘: `st.Page("views/calls.py", title="判断复核", url_path="calls")`), `tests/test_ui.py` (`PAGES` gains `"calls.py"`), `CLAUDE.md`, `docs/roadmap.md`
- Test: `tests/test_ui.py`

**Interfaces:**
- Consumes: `Service.call_review() -> CallReview` (Task 2).

Page: title 判断复核; caption 「超额收益 = 判断之后股价涨跌减去 QQQ 同期涨跌。「可以加仓 / 可以买入」希望跑赢，「考虑减仓 / 暂不买入」希望跑输，「继续持有 / 继续观察」没有方向。这里只检查本工具的判断，不是投资建议。」 and 「从 <first_day> 开始保存判断。」; subheaders 按建议, 红线, 每一次判断; tables with Chinese `column_config` labels and percentages; the `note` column shown as-is; `superseded` shown as `之后又有新判断（<date>）`. `note` of the view → `st.info`.

- [ ] **Step 1: Write the failing tests**

```python
def test_calls_page_renders(populated):
    at = AppTest.from_file(str(UI / "views" / "calls.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert at.title[0].value == "判断复核"
    assert [h.value for h in at.subheader] == ["按建议", "红线", "每一次判断"]
    assert any("样本太少" in str(df.value.to_dict()) for df in at.dataframe)

def test_calls_page_without_snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBETRADER_DATA_DIR", str(_data_dir(tmp_path, GOOD, update=False)))
    at = AppTest.from_file(str(UI / "views" / "calls.py")).run(timeout=30)
    assert not at.exception, at.exception
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONIOENCODING=utf-8 .venv/Scripts/python -m pytest tests/test_ui.py -q -k calls`
Expected: FAIL (file `ui/views/calls.py` not found)

- [ ] **Step 3: Implement** the page and navigation entry; add the CLAUDE.md bullet (page, design file, call rule, horizons, ≥ 5 rule, prices kept for open calls) and the roadmap row (step 9 done).

- [ ] **Step 4: Run the whole suite and lint**

Run: `PYTHONIOENCODING=utf-8 .venv/Scripts/python -m pytest -q && .venv/Scripts/python -m ruff check . && .venv/Scripts/python -m ruff format --check vibetrader tests ui`
Expected: all pass, lint clean

- [ ] **Step 5: Commit**

```bash
git add ui/views/calls.py ui/streamlit_app.py tests/test_ui.py CLAUDE.md docs/roadmap.md
git commit -m "feat: 判断复核 page; docs"
```
