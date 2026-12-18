# Focus list (今天要看的) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A 今天要看的 block at the top of 总览 listing what changed since the previous update, backed by a daily per-stock snapshot table that strategy review B will reuse.

**Architecture:** Pure rules in `vibetrader/analysis/focus.py` compare live per-stock states with the previous market day's saved states. `store/sqlite.py` keeps table `focus_snapshots`. `Service` builds the states from the same cells `overview()` computes, saves them in `run_update()`, and serves `focus()`; `update.main()` becomes a thin wrapper over `Service.run_update()`. 总览 renders the block.

**Tech Stack:** Python 3.12, SQLite (stdlib), pandas, Streamlit (`AppTest` for UI tests), pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-18-focus-list-design.md`

## Global Constraints

- All user-facing text is Chinese sentences; tickers and red-line text as written (CLAUDE.md).
- `ui/` imports only `vibetrader.services`, `vibetrader.charts`, `vibetrader.models` (and `ui.common`); nothing in `vibetrader/` imports Streamlit.
- No new settings or inputs for the owner; all rules fixed in code.
- Tests never hit the network: `FakeProvider`, `FakeEvents`, `FakeSentiment`/`FakeSupply`, `FakeLeads`.
- Earnings window for the focus list: **7 days** (constant `FOCUS_EARNINGS_DAYS = 7`), not `EARNINGS_SOON_DAYS` (14).
- Baseline = the newest snapshot with `date` < the live day; live day = `Service.latest_day()`.
- Format with `ruff format vibetrader tests ui` only; run with `PYTHONIOENCODING=utf-8`.
- `update.py` is imported by `services.py`: import `Service` inside `update.main()`, never at module level.

## Review Focus

1. A stock whose valuation file breaks between updates (band/weighted become None, 建议 becomes —): expect a 建议 change item, no crash. → Task 1 test `test_band_lost_is_listed_not_crash`.
2. A red-lines file that becomes unusable (`lines=None`) or is deleted (`lines=()`) while the baseline had lines: expect one ⚪ item (`红线文件有误` / `红线文件已删除`), never a flood of per-line items. → Task 1 test `test_unusable_or_removed_file`.
3. Two updates on the same market day: the second replaces that day's rows, and the baseline is still the previous market day (not the same day). → Task 2 `test_focus_snapshot_same_day_replace_and_before`, Task 3 `test_focus_compares_with_previous_market_day`.
4. NaN close / weighted from pandas cells must be stored as NULL and read back as None (no `nan` text, no comparison noise). → Task 2 `test_focus_snapshot_nan_as_none`.
5. Fetch-log rows for names no longer tracked, or failures from an older update, must not appear in the data line. → Task 1 `test_data_problems_latest_update_and_tracked_only`.

---

### Task 1: Pure comparison rules (`analysis/focus.py`)

**Files:**
- Create: `vibetrader/analysis/focus.py`
- Test: `tests/test_focus.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) LineState(group: str, text: str, state: str, review_due: bool = False, new_leads: int = 0)`; `group` is `"overheat"` or `"thesis_broken"`; `state` is `"ok"|"near"|"hit"|"unknown"`.
  - `@dataclass(frozen=True) StockState(ticker: str, held: bool, close: float | None, band: str | None, weighted: float | None, review: str, move: str, lines: tuple[LineState, ...] | None)`; `lines=()` no red-lines file, `None` unusable file.
  - `@dataclass(frozen=True) FocusItem(priority: int, text: str)`.
  - `@dataclass(frozen=True) FocusEntry(ticker: str, held: bool, items: tuple[FocusItem, ...])` with property `icon -> str`: priority 1 → 🔴, 2–3 → 🟠, 4–6 → 🟡, otherwise ⚪.
  - `compare(live: list[StockState], baseline: list[StockState] | None, earnings: dict[str, tuple[int, str]], no_move: str = "—") -> list[FocusEntry]` — `earnings` maps ticker → (days until, timing in English as `earnings_timing` gives it).
  - `data_problems(status: pd.DataFrame, tracked: set[str]) -> list[str]` — the problem phrases, e.g. `"TEM 价格"`.
  - `data_line(problems: list[str]) -> str | None` — `"数据：TEM 价格、CRCL 线索获取失败（见 数据状态）"`; None when empty.
  - `FOCUS_EARNINGS_DAYS = 7`.

Rules (spec, "What counts as a change"): baseline `None` → only standing items (earnings ≤ 7 days, days ≥ 0). Red lines matched by `(group, text)`; state-change table exactly as the spec's "complete rule". Texts:
- 1: `论文红线越线：「<text>」` / `过热红线越线：「<text>」` (also for a new line already hit).
- 2: `建议 <old> → <new>` (skipped when `held` changed).
- 3: `价格带 <old or —> → <new or —>` (only when both differ and at least one is not None).
- 4: `论文红线接近：「<text>」` / `过热红线接近：「<text>」`; hit→near `红线从越线回到接近：「<text>」`; →ok `红线解除：「<text>」`; hit/near→unknown `红线无法检查：「<text>」（缺少数据）`.
- 5: `待复核：「<text>」` when review_due became True, with `（有 N 条新线索）` appended when new_leads rose (N = live count); leads rising alone gives `新线索：「<text>」（N 条）`.
- 6: `异动 <move>` when live move ≠ `no_move`.
- 7: `新买入` / `已不再持有` (held changed); `新加入总览` (ticker not in baseline); `红线文件有误` (lines became None); `红线文件已删除` (had lines, now `()`); a ticker in baseline but not live gives an entry `不再出现在总览`.
- standing: `<d> 天后发布财报（盘前|盘后）` — timing map `{"before open": "盘前", "after close": "盘后"}`, other timings no parenthesis; `d == 0` → `今天发布财报…`. Priority 8.

Ordering: entries by (lowest item priority, not held, ticker); items by priority then text order of discovery.

`data_problems`: rows with `ok is False`, `last_fetch_at` on the same calendar date as the max `last_fetch_at`, and name tracked: `name == "SEC filings"` → `"SEC 联系人未设置"`; otherwise first token (before the first space, or the whole name) must be in `tracked`. Kind words: prices 价格, earnings 财报日期, filings 申报文件, facts 财报数据, insider 内部人交易, sentiment 分析师数据, supply 流通量, leads 线索. Reuse the classification of `services._status_kind` by moving it to `focus.py` as `status_kind(name) -> str` and importing it back into services (no behaviour change; existing `test_status_kind_*` keep passing).

- [ ] **Step 1: Write the failing tests** in `tests/test_focus.py` with a helper `S(ticker, held=True, band="基准区间", review="继续持有", move="—", lines=(), close=10.0, weighted=12.0)`:

```python
def test_no_baseline_lists_only_earnings():
    out = compare([S("AAA"), S("BBB")], None, {"AAA": (3, "before open"), "BBB": (9, "after close")})
    assert [(e.ticker, [i.text for i in e.items]) for e in out] == [("AAA", ["3 天后发布财报（盘前）"])]

def test_nothing_changed_is_empty():
    assert compare([S("AAA")], [S("AAA")], {}) == []

def test_red_line_newly_hit_is_first_and_red():
    hit = (LineState("thesis_broken", "收入下降", "hit"),)
    ok = (LineState("thesis_broken", "收入下降", "ok"),)
    out = compare([S("BBB", band="需验证"), S("AAA", lines=hit, review="考虑减仓")],
                  [S("BBB"), S("AAA", lines=ok)], {})
    assert out[0].ticker == "AAA" and out[0].icon == "🔴"
    assert [i.text for i in out[0].items] == ["论文红线越线：「收入下降」", "建议 继续持有 → 考虑减仓"]
    assert out[1].icon == "🟠" and out[1].items[0].text == "价格带 基准区间 → 需验证"

@pytest.mark.parametrize("before,now,text", [
    ("ok", "near", "论文红线接近：「X」"),
    ("unknown", "near", "论文红线接近：「X」"),
    ("hit", "near", "红线从越线回到接近：「X」"),
    ("hit", "ok", "红线解除：「X」"),
    ("near", "ok", "红线解除：「X」"),
    ("hit", "unknown", "红线无法检查：「X」（缺少数据）"),
    ("near", "unknown", "红线无法检查：「X」（缺少数据）"),
])
def test_line_state_table(before, now, text):
    out = compare([S("A", lines=(LineState("thesis_broken", "X", now),))],
                  [S("A", lines=(LineState("thesis_broken", "X", before),))], {})
    assert [i.text for i in out[0].items] == [text] and out[0].icon == "🟡"

@pytest.mark.parametrize("before,now", [("ok", "unknown"), ("unknown", "ok")])
def test_line_state_not_listed(before, now):
    assert compare([S("A", lines=(LineState("overheat", "X", now),))],
                   [S("A", lines=(LineState("overheat", "X", before),))], {}) == []

def test_review_due_and_new_leads():
    a = LineState("thesis_broken", "X", "ok")
    b = LineState("thesis_broken", "X", "ok", review_due=True, new_leads=3)
    out = compare([S("A", lines=(b,))], [S("A", lines=(a,))], {})
    assert [i.text for i in out[0].items] == ["待复核：「X」（有 3 条新线索）"]

def test_bought_skips_review_comparison():
    out = compare([S("A", held=True, review="继续持有")], [S("A", held=False, review="继续观察")], {})
    assert [i.text for i in out[0].items] == ["新买入"]

def test_added_removed_and_move():
    out = compare([S("NEW"), S("A", move="个股 -5.7% · 有公告")], [S("A"), S("OLD", held=False)], {})
    texts = {e.ticker: [i.text for i in e.items] for e in out}
    assert texts == {"A": ["异动 个股 -5.7% · 有公告"], "NEW": ["新加入总览"], "OLD": ["不再出现在总览"]}

def test_new_line_already_hit_counts_other_new_lines_do_not():
    out = compare([S("A", lines=(LineState("overheat", "新线", "hit"), LineState("overheat", "另一条", "near")))],
                  [S("A", lines=())], {})
    assert [i.text for i in out[0].items] == ["过热红线越线：「新线」"]

def test_unusable_or_removed_file():
    had = (LineState("thesis_broken", "X", "hit"), LineState("thesis_broken", "Y", "near"))
    out = compare([S("A", lines=None), S("B", lines=())], [S("A", lines=had), S("B", lines=had)], {})
    assert {e.ticker: [i.text for i in e.items] for e in out} == {"A": ["红线文件有误"], "B": ["红线文件已删除"]}

def test_band_lost_is_listed_not_crash():
    out = compare([S("A", band=None, weighted=None, review="—")], [S("A")], {})
    assert [i.text for i in out[0].items] == ["建议 继续持有 → —", "价格带 基准区间 → —"]

def test_held_before_watched_at_same_priority():
    out = compare([S("A", held=False, move="大盘带动"), S("Z", move="大盘带动")], [S("A", held=False), S("Z")], {})
    assert [e.ticker for e in out] == ["Z", "A"]

def test_data_problems_latest_update_and_tracked_only():
    st = pd.DataFrame({
        "ticker": ["TEM", "CRCL leads", "OLD", "SEC filings", "TEM earnings"],
        "last_fetch_at": ["2026-12-18T17:00:00", "2026-12-18T17:05:00", "2026-12-18T17:00:00",
                          "2026-12-18T17:00:00", "2026-12-10T17:00:00"],
        "ok": [False, False, False, False, False],
    })
    probs = data_problems(st, {"TEM", "CRCL"})
    assert probs == ["TEM 价格", "CRCL 线索", "SEC 联系人未设置"]
    assert data_line(probs) == "数据：TEM 价格、CRCL 线索、SEC 联系人未设置获取失败（见 数据状态）"
    assert data_line([]) is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/test_focus.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'vibetrader.analysis.focus'`

- [ ] **Step 3: Implement `vibetrader/analysis/focus.py`** with the interfaces above; move `_status_kind` there as `status_kind` and import it in `services.py` under the old name.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest tests/test_focus.py tests/test_fedreg.py tests/test_services.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add vibetrader/analysis/focus.py vibetrader/services.py tests/test_focus.py
git commit -m "feat: focus list comparison rules"
```

### Task 2: Snapshot storage (`focus_snapshots`)

**Files:**
- Modify: `vibetrader/store/sqlite.py` (schema string near line 39; methods beside `save_account_snapshot`)
- Test: `tests/test_store.py`

**Interfaces:**
- Consumes: `StockState`, `LineState` (Task 1).
- Produces:
  - table `focus_snapshots(date TEXT, ticker TEXT, held INTEGER, close REAL, band TEXT, weighted REAL, review TEXT, move TEXT, lines TEXT, PRIMARY KEY(date, ticker))`; `lines` is JSON (list of `{"group","text","state","review_due","new_leads"}`) or NULL for an unusable file.
  - `PriceStore.save_focus_snapshot(day: date, rows: list[StockState]) -> None` — deletes that day's rows first, then inserts (a ticker gone from the list disappears from that day).
  - `PriceStore.focus_snapshot_before(day: date) -> tuple[date, list[StockState]] | None` — newest date strictly before `day`.
  - `PriceStore.focus_snapshots() -> pd.DataFrame` — all rows, columns as the table, `date` as `date`, `lines` left as JSON text (for strategy review B).

- [ ] **Step 1: Write the failing tests**

```python
def test_focus_snapshot_round_trip(tmp_path):
    s = PriceStore(tmp_path / "m.db")
    rows = [StockState("A", True, 10.0, "基准区间", 12.0, "继续持有", "—",
                       (LineState("thesis_broken", "X", "near", True, 2),)),
            StockState("B", False, 5.0, None, None, "—", "—", None)]
    s.save_focus_snapshot(date(2026, 12, 17), rows)
    assert s.focus_snapshot_before(date(2026, 12, 18)) == (date(2026, 12, 17), rows)
    assert len(s.focus_snapshots()) == 2

def test_focus_snapshot_same_day_replace_and_before(tmp_path):
    s = PriceStore(tmp_path / "m.db")
    a = StockState("A", True, 10.0, None, None, "—", "—", ())
    s.save_focus_snapshot(date(2026, 12, 17), [a])
    s.save_focus_snapshot(date(2026, 12, 18), [a, replace(a, ticker="B")])
    s.save_focus_snapshot(date(2026, 12, 18), [a])
    assert s.focus_snapshot_before(date(2026, 12, 18)) == (date(2026, 12, 17), [a])
    assert s.focus_snapshot_before(date(2026, 12, 17)) is None
    assert list(s.focus_snapshots()["ticker"]) == ["A", "A"]

def test_focus_snapshot_nan_as_none(tmp_path):
    s = PriceStore(tmp_path / "m.db")
    s.save_focus_snapshot(date(2026, 12, 17), [StockState("A", True, float("nan"), None, float("nan"), "—", "—", ())])
    _, [row] = s.focus_snapshot_before(date(2026, 12, 18))
    assert row.close is None and row.weighted is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/test_store.py -q -k focus`
Expected: FAIL with `AttributeError: 'PriceStore' object has no attribute 'save_focus_snapshot'`

- [ ] **Step 3: Implement** the table (in the `CREATE TABLE IF NOT EXISTS` schema, so old stores gain it) and the three methods; NaN → NULL on write.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python -m pytest tests/test_store.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add vibetrader/store/sqlite.py tests/test_store.py
git commit -m "feat: focus_snapshots table"
```

### Task 3: Service: states, saving, `focus()`; one update path

**Files:**
- Modify: `vibetrader/services.py` (`overview()` ~635-720, `run_update()` ~512-545; new `FocusView`, `_stock_states`, `focus`)
- Modify: `vibetrader/update.py` (`main()` ~384-427)
- Test: `tests/test_services.py`, `tests/test_update.py`

**Interfaces:**
- Consumes: Task 1 (`StockState`, `LineState`, `compare`, `data_problems`, `data_line`, `FOCUS_EARNINGS_DAYS`), Task 2 store methods.
- Produces:
  - `@dataclass FocusView(day: date | None, baseline: date | None, entries: list[FocusEntry], data: str | None, unchanged: int, message: str | None)`; `message` is `"还没有上一次更新的记录，从下次更新开始比较变化。"` when there is no baseline, `"与 <baseline> 相比没有变化。"` when no entries and no data line, else None. `unchanged` = live stocks without an entry.
  - `Service._stock_states(ov: Overview) -> list[StockState]` built from the frames and red-line views `overview()` already computed: refactor `overview()` to keep its per-ticker red-line views (it already holds them in `views`) and expose them via a private attribute or a private helper returning `(Overview, dict[str, RedLinesView | None])` — the builder picks; `overview()`'s public result is unchanged. `lines` = `None` when the view has `error`, `()` when no file, else one `LineState` per overheat then thesis_broken line (state, review_due, new_leads).
  - `Service.focus() -> FocusView` — live states vs `store.focus_snapshot_before(day)`; earnings from `next_earnings` (days ≤ `FOCUS_EARNINGS_DAYS`); data line from `data_problems(self.data_status(), tracked)` with `tracked = {*held, *tracked, *BENCHMARKS, *MARKET_SERIES, *redline_coins()}`.
  - `run_update()` saves `store.save_focus_snapshot(day, self._stock_states(...))` after `record_account_snapshot`, when `latest_day()` is not None.
  - `update.main()`: `from vibetrader.services import Service` inside the function; `report = Service(Settings.from_env()).run_update()`; same print loop; `sys.exit(1 if report.failed else 0)`. Delete its own wiring and any helper only it used (keep helpers that tests or services import).

- [ ] **Step 1: Write the failing tests** (in `tests/test_services.py`, reusing `make_research` and `FakeProvider`; the second update day is produced by giving the provider bars that end one market day later)

```python
def test_run_update_saves_focus_snapshot(tmp_path):
    svc = make_research(tmp_path)
    svc.run_update()
    day = svc.latest_day()
    snap = svc.store.focus_snapshots()
    assert set(snap["date"]) == {day}
    assert set(snap["ticker"]) == {*svc.overview().holdings["ticker"], *svc.overview().watch["ticker"]}

def test_focus_without_baseline_says_so(tmp_path):
    svc = make_research(tmp_path)
    svc.run_update()
    assert svc.focus().message == "还没有上一次更新的记录，从下次更新开始比较变化。"

def test_focus_compares_with_previous_market_day(tmp_path):
    # update on day D-1, then edit a red-lines file so a line becomes hit, then update on day D (twice)
    ...  # builder: write a red-lines file with a written line whose status is ok, run_update on D-1,
         # change the status to hit, extend bars to D, run_update twice
    view = svc.focus()
    assert view.baseline == previous_day
    assert any(i.text.startswith("论文红线越线") for e in view.entries for i in e.items)

def test_focus_quiet_day_message(tmp_path):
    # same as above without the edit: two updates on two market days, nothing else changes
    assert view.entries == [] and view.message == f"与 {previous_day} 相比没有变化。"
```

In `tests/test_update.py`:

```python
def test_main_delegates_to_service(monkeypatch, capsys):
    # monkeypatch vibetrader.services.Service.run_update to return an UpdateReport with one OK and one FAIL result
    with pytest.raises(SystemExit) as e:
        update.main()
    assert e.value.code == 1
    out = capsys.readouterr().out
    assert "OK   AAPL" in out and "FAIL TEM" in out
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/test_services.py tests/test_update.py -q -k "focus or delegates"`
Expected: FAIL (`AttributeError: 'Service' object has no attribute 'focus'`; `main` still calls Yahoo / does not call `Service.run_update`)

- [ ] **Step 3: Implement** the service pieces and the `main()` wrapper. Check by reading the old `main()` that the fetched set matches `Service.run_update()` (holdings + watchlist + valuation + red-line tickers, benchmarks and market series via `tickers_to_update`, SEC facts for all) and ledger any difference as a ruling.

- [ ] **Step 4: Run the whole suite**

Run: `PYTHONIOENCODING=utf-8 .venv/Scripts/python -m pytest -q`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add vibetrader/services.py vibetrader/update.py tests/test_services.py tests/test_update.py
git commit -m "feat: save focus snapshots at each update; Service.focus(); update CLI uses the service"
```

### Task 4: 总览 block and docs

**Files:**
- Modify: `ui/views/overview.py` (after the `数据截至` caption, before the metrics)
- Modify: `CLAUDE.md` (one Architecture bullet), `docs/roadmap.md` (focus list done; strategy review B next)
- Test: `tests/test_ui.py`

**Interfaces:**
- Consumes: `Service.focus() -> FocusView` (Task 3); `FocusEntry.icon`, `.items`, `.held`.

Render: `st.subheader("今天要看的")`, caption `与 <baseline> 相比` when a baseline exists; one markdown line per entry: `<icon> [<ticker>](/stock?t=<ticker>) <持仓|观察> · <item> · <item>`; then the data line (if any) prefixed `⚪ `; then `其余 N 只没有变化` when entries exist and N > 0; `message` as `st.caption` when set. Guard with `guard(svc.focus)` like the page's other calls.

- [ ] **Step 1: Write the failing tests** in `tests/test_ui.py` using the file's existing AppTest setup for 总览:

```python
def test_overview_shows_focus_block_first_run(...):
    at = ...  # 总览 with data but a single update
    assert any(s.value == "今天要看的" for s in at.subheader)
    assert any("还没有上一次更新的记录" in c.value for c in at.caption)

def test_overview_focus_lists_change(...):
    # two snapshots in the store (save_focus_snapshot directly), live state differs for one ticker
    assert any("价格带" in m.value and "/stock?t=" in m.value for m in at.markdown)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/test_ui.py -q -k focus`
Expected: FAIL (no 今天要看的 subheader)

- [ ] **Step 3: Implement** the block; add the CLAUDE.md bullet ("**Focus list (今天要看的)** … design `2026-12-18-focus-list-design.md` …: table `focus_snapshots` saved at each update, live state vs the previous market day's snapshot, rules in `analysis/focus.py`; `update.main()` wraps `Service.run_update()`") and the roadmap row.

- [ ] **Step 4: Run the whole suite and lint**

Run: `PYTHONIOENCODING=utf-8 .venv/Scripts/python -m pytest -q && .venv/Scripts/python -m ruff check . && .venv/Scripts/python -m ruff format --check vibetrader tests ui`
Expected: all pass, lint clean

- [ ] **Step 5: Commit**

```bash
git add ui/views/overview.py tests/test_ui.py CLAUDE.md docs/roadmap.md
git commit -m "feat: 总览 shows 今天要看的; docs"
```
