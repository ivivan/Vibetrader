# Valuation Update Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give a Claude Code session everything it needs to propose a valuation update from evidence — market
series, a "what changed" briefing, filing text, and recompute of a proposed file — with the skill describing the
approve-before-write workflow.

**Architecture:** New pure functions in `vibetrader/valuation/briefing.py` and `vibetrader/market/filing_text.py`;
`Service` gains `changes()`, `filing_text()` and a `file=` argument on `valuation()`; the valuation CLI gains
`--changes`, `--read-filing`, `--file`. Market series ride the existing price update.

**Tech Stack:** Python 3.12, pandas, stdlib `html.parser`/`urllib`, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-11-valuation-update-workflow-design.md`

## Global Constraints

- Commands: on this Mac use `.venv/bin/python` (CLAUDE.md shows the Windows form `.venv/Scripts/python`).
- Free end-of-day data only; only ticker symbols go to Yahoo; the SEC contact goes only to sec.gov and never
  appears in output, logs, caches or tracked files.
- `ui/` is not touched. Nothing in `vibetrader/` imports Streamlit.
- Tests never hit the network: `FakeProvider`, `FakeEvents` (extended in Task 5).
- Missing data is shown as missing (`—`), never as 0.
- Output text is Chinese like the reports (headings, labels); tickers, forms and tags stay as they are.
- `ruff check .` and `ruff format .` clean; line length 110.
- Commits: only if the owner has said to commit; otherwise leave changes staged-free in the working tree.

## Review Focus

1. A stored bar with a blank close (Yahoo, 2026-12-10) → every "latest close" skips it and shows the date of the
   last real close. Test in Task 3 (`test_market_table_skips_blank_close`).
2. A market series that failed to fetch or has no data at the base date → `—` in that cell, other rows intact.
   Test in Task 3 (`test_market_table_missing_series`).
3. `as_of` more than 365 days ago → filings section says only the last year is stored. Test in Task 3
   (`test_filings_since_old_as_of_note`).
4. `--read-filing` with an accession not in the store, or SEC not configured → one plain sentence, exit 2, no
   network call. Tests in Task 5.
5. `--file` pointing at a missing path or a YAML with another ticker → exit 2 / error check, never a traceback.
   Tests in Task 2.

---

### Task 1: Market series in the daily update

**Files:**
- Modify: `vibetrader/config.py` (after `BENCHMARKS`), `vibetrader/update.py:48-60` (`tickers_to_update`)
- Test: `tests/test_update.py`, fixtures in `tests/test_services.py` (`BARS`)

**Interfaces:**
- Produces: `config.MARKET_SERIES: dict[str, str] = {"^TNX": "10年期美债收益率", "^IRX": "3个月美债收益率", "^VIX": "VIX 波动率指数"}`
  and `config.YIELD_SERIES = ("^TNX", "^IRX")` (shown as percentage-point changes).

- [ ] **Step 1: Write the failing test** in `tests/test_update.py`

```python
def test_market_series_tracked_like_benchmarks():
    starts = tickers_to_update([], ["RKLB"], TODAY)
    default = TODAY - timedelta(days=HISTORY_DAYS)
    for s in ("^TNX", "^IRX", "^VIX"):
        assert starts[s] == starts["SPY"] == default
```

And in `tests/test_services.py`, a test that market series are not companies:

```python
def test_market_series_get_prices_but_no_events(tmp_path):
    svc = make(tmp_path)
    st = svc.data_status().set_index("ticker")
    assert st.loc["^TNX", "ok"]
    assert "^TNX earnings" not in st.index
    assert "^TNX" not in set(svc.watchlist_table()["ticker"])
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_update.py::test_market_series_tracked_like_benchmarks tests/test_services.py::test_market_series_get_prices_but_no_events -v`
Expected: FAIL (`KeyError: '^TNX'`).

- [ ] **Step 3: Implement** — add the two constants; in `tickers_to_update` give every `MARKET_SERIES` key the
  same start as the benchmarks. Add `"^TNX": daily(4.5), "^IRX": daily(4.0), "^VIX": daily(15)` to `BARS` in
  `tests/test_services.py` so existing service tests don't gain FAIL rows. `event_tickers` needs no change
  (series never come from trades or watchlist) — confirm by the test.

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass (fix any test that asserted the exact `tickers_to_update` dict by adding the series).

- [ ] **Step 5: Commit** `feat: fetch 10y/3m yields and VIX with the daily update`

---

### Task 2: Recompute a proposed file (`--file`)

**Files:**
- Modify: `vibetrader/services.py` (`Service.valuation`), `vibetrader/valuation/__main__.py`
- Test: `tests/test_services.py`, `tests/test_valuation_cli.py`

**Interfaces:**
- Produces: `Service.valuation(ticker: str, price: float | None = None, file: Path | None = None) -> ValuationView`
  — `file=None` keeps today's behavior; otherwise loads that YAML instead of `research/<T>/valuation.yaml`
  (changelog still from the research folder). The existing ticker-mismatch error check covers a file for
  another ticker.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_services.py
def test_valuation_from_proposed_file(tmp_path):
    svc = make_research(tmp_path)
    proposed = tmp_path / "proposed.yaml"
    proposed.write_text(VALUATION.replace("ev_sales: 10", "ev_sales: 12"), encoding="utf-8")
    view = svc.valuation("NVDA", file=proposed)
    assert view.result.value("base") == pytest.approx((1800e9 + 50e9) / 25e9)
    assert svc.valuation("NVDA").result.value("base") == pytest.approx((1500e9 + 50e9) / 25e9)

def test_valuation_file_for_other_ticker_is_error(tmp_path):
    svc = make_research(tmp_path)
    other = tmp_path / "other.yaml"
    other.write_text(VALUATION.replace("ticker: NVDA", "ticker: AMD"), encoding="utf-8")
    assert any(c.level == "error" for c in svc.valuation("NVDA", file=other).result.checks)
```

```python
# tests/test_valuation_cli.py
def test_cli_file_same_as_normal(research, capsys):
    assert main(["RKLB"]) == 0
    normal = capsys.readouterr().out
    assert main(["RKLB", "--file", str(research / "RKLB" / "valuation.yaml")]) == 0
    assert capsys.readouterr().out == normal

def test_cli_file_missing(research, capsys):
    assert main(["RKLB", "--file", "nope.yaml"]) == 2

def test_cli_file_refuses_write(research):
    with pytest.raises(SystemExit):
        main(["RKLB", "--file", str(research / "RKLB" / "valuation.yaml"), "--write"])
```


- [ ] **Step 2: Run to verify they fail** — `.venv/bin/python -m pytest tests/test_services.py tests/test_valuation_cli.py -q -k "file"` → FAIL.

- [ ] **Step 3: Implement** the `file` parameter and `--file PATH` (`parser.error` when combined with `--write`;
  `FileNotFoundError` already maps to exit 2).

- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q` → all pass.

- [ ] **Step 5: Commit** `feat: recompute a proposed valuation file with --file`

---

### Task 3: Briefing building blocks (`vibetrader/valuation/briefing.py`)

Pure functions over frames; no store, no network.

**Files:**
- Create: `vibetrader/valuation/briefing.py`
- Modify: `vibetrader/valuation/report.py` (rename `_net_debt` → `net_debt_from_facts`, update its callers)
- Test: `tests/test_briefing.py`

**Interfaces:**
- Consumes: `config.MARKET_SERIES`, `config.YIELD_SERIES`, `config.BENCHMARKS` (Task 1); `report.fmt_input`,
  `report.net_debt_from_facts(facts) -> tuple[float | None, str]`.
- Produces:
  - `base_date(vf: ValuationFile) -> date` — `vf.price.date` if set, else `vf.as_of`.
  - `market_table(prices: pd.DataFrame, ticker: str, start: date, end: date) -> pd.DataFrame` — columns
    `项目, 起点, 起点日期, 最新, 最新日期, 变化`; rows in order: ticker, SPY, QQQ, ^TNX, ^IRX, ^VIX (label from
    `MARKET_SERIES` for series). Values are the last non-blank close on or before `start` / `end`. `变化`: `+x.x%`
    for prices, `+0.21 个百分点` for yields, `+11.05 点` for VIX; any missing side → `—`.
  - `relative_moves(market: pd.DataFrame, ticker: str) -> list[str]` — e.g. `RKLB 相对 SPY：-11.8 个百分点`; omitted
    when either side is missing.
  - `filings_since(filings: pd.DataFrame, since: date, today: date) -> tuple[pd.DataFrame, list[str]]` — frame of
    non-Form-4 filings (columns `filed, form, description, accession, url`, newest first) filed on/after `since`;
    notes list holds the Form 4 summary (`内部人交易（Form 4）12 笔，2026-10-02 至 2026-12-04`) and, when
    `since < today - 365 days`, `只保存了最近一年的申报文件，{since} 至 {today-365d} 之间的文件未列出`.
  - `earnings_since(earnings: pd.DataFrame, since: date, today: date) -> tuple[pd.DataFrame, str | None]` —
    reported rows on/after `since` (date, 时间 via `events.earnings_timing`, EPS 预期/实际/意外%) and the next
    future date as text, or None.
  - `inputs_vs_facts(vf: ValuationFile, facts: dict[str, Fact]) -> pd.DataFrame | None` — columns
    `项目, 情景, 文件数值, 最新财报, 差异, 截至, XBRL 标签`; rows: for each scenario `diluted_shares` vs
    `shares_outstanding` (差异 as %), `net_debt` vs `net_debt_from_facts` (差异 in $), and one row
    `average diluted shares` labelled `上季度平均稀释股数（非情景股数）`. None when facts are empty.
  - `render_briefing(view: ChangesView) -> str` (ChangesView defined in Task 4; render in this module, test in Task 4).

Net debt follows the existing report (debt − cash − short-term investments) so briefing and report agree;
minority interest is listed as its own fact, not added. (Deliberate deviation from the spec's formula.)

- [ ] **Step 1: Write the failing tests** in `tests/test_briefing.py` (build frames inline with
  `pd.bdate_range`, same columns as `PriceStore.get_prices`):

```python
def test_market_table_values_and_changes():
    t = market_table(PRICES, "RKLB", date(2026, 9, 22), date(2026, 12, 9))
    row = t.set_index("项目")
    assert row.loc["RKLB", "变化"] == "-19.4%"          # 72.00 → 58.06
    assert row.loc["10年期美债收益率", "变化"] == "-0.18 个百分点"
    assert row.loc["VIX 波动率指数", "变化"] == "+11.05 点"

def test_market_table_skips_blank_close():           # 2026-12-10 bar with NaN close
    t = market_table(PRICES_WITH_BLANK, "RKLB", date(2026, 9, 22), date(2026, 12, 10)).set_index("项目")
    assert t.loc["RKLB", "最新日期"] == "2026-12-09"

def test_market_table_missing_series():              # no ^IRX rows at all
    t = market_table(PRICES.query("ticker != '^IRX'"), "RKLB", date(2026, 9, 22), date(2026, 12, 9))
    assert t.set_index("项目").loc["3个月美债收益率", "变化"] == "—"

def test_filings_since_collapses_form4():
    df, notes = filings_since(FILINGS, date(2026, 9, 23), date(2026, 12, 11))
    assert list(df["form"]) == ["10-Q", "8-K", "8-K"] and "Form 4）12 笔" in notes[0]

def test_filings_since_old_as_of_note():
    _, notes = filings_since(FILINGS, date(2025, 1, 2), date(2026, 12, 11))
    assert any("只保存了最近一年" in n for n in notes)

def test_earnings_since_and_next():
    df, nxt = earnings_since(EARNINGS, date(2026, 9, 23), date(2026, 12, 11))
    assert len(df) == 1 and nxt.startswith("2027-02-25")

def test_inputs_vs_facts_shares_and_net_debt():
    t = inputs_vs_facts(RKLB_FILE, RKLB_FACTS)       # 632.0M outstanding; cash 4.45B, sti 0.16B, debt 1.7M
    base = t[(t["项目"] == "稀释后股数") & (t["情景"] == "base")].iloc[0]
    assert base["差异"] == "+10.8%"                     # 700M vs 632.0M
    nd = t[(t["项目"] == "净债务") & (t["情景"] == "base")].iloc[0]
    assert nd["最新财报"] == "-$4.61B"                  # match report._money formatting

def test_inputs_vs_facts_none_without_facts():
    assert inputs_vs_facts(RKLB_FILE, {}) is None
```

Fixtures: `RKLB_FILE = load_valuation(Path("tests/fixtures/rklb_2026-09-23.yaml"))`; `RKLB_FACTS` built from
`Fact(...)` with the values above; `FILINGS` with one 10-Q (2026-11-09), two 8-Ks (2026-11-09, 2026-10-14), 12
Form 4s between 2026-10-02 and 2026-12-04, and one 8-K before 2026-09-23. Adjust expected strings to the
existing `_money`/`_pct` formatting if they differ by a character — the values must not change.

- [ ] **Step 2: Run to verify they fail** — `.venv/bin/python -m pytest tests/test_briefing.py -q` → ImportError.

- [ ] **Step 3: Implement** the functions above (reuse `snapshot`-style "last non-NaN close on or before").

- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q` → all pass.

- [ ] **Step 5: Commit** `feat: briefing building blocks for valuation updates`

---

### Task 4: `Service.changes` and `--changes`

**Files:**
- Modify: `vibetrader/services.py`, `vibetrader/valuation/briefing.py` (`render_briefing`), `vibetrader/valuation/__main__.py`
- Test: `tests/test_services.py`, `tests/test_valuation_cli.py`

**Interfaces:**
- Consumes: Task 3 functions; `Service.valuation` (Task 2); `engine.evaluate`.
- Produces:

```python
@dataclass
class ChangesView:            # in vibetrader/valuation/briefing.py
    file: ValuationFile
    since: date               # base_date(file)
    then: ValuationResult     # evaluate(file, file price, file price date, today)
    now: ValuationResult      # Service.valuation(ticker).result (latest close, with facts)
    market: pd.DataFrame
    relative: list[str]
    filings: pd.DataFrame
    filing_notes: list[str]
    earnings: pd.DataFrame
    next_earnings: str | None
    comparison: pd.DataFrame | None   # inputs_vs_facts
    reality: list[str]                # report.reality_lines(file, now)
    facts_note: str | None
```

  `Service.changes(ticker: str) -> ChangesView`; `render_briefing(view) -> str` with sections
  `## 1. 价格与估值位置` (file price/date, latest close/date, % change, band then → now, closest then → now,
  upside to each scenario now), `## 2. 市场环境`, `## 3. SEC 申报文件`, `## 4. 财报`, `## 5. 最新财报数据与参数文件对比`,
  `## 6. 待网络核实（观察清单与失效条件）` (watch + invalidation as `- [ ]` lines). Title
  `# {TICKER} 自 {since} 以来的变化`. No stored price for the ticker → section 1 says so plainly and the rest still renders.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_services.py
def test_changes_view(tmp_path):
    svc = make_research(tmp_path)
    v = svc.changes("NVDA")
    assert v.since == date(2026, 1, 7)
    assert v.now.price == 62 and v.then.price == 90
    assert "SPY" in set(v.market["项目"])
    text = render_briefing(v)
    assert text.startswith("# NVDA 自") and "## 6. 待网络核实" in text
```

```python
# tests/test_valuation_cli.py
def test_cli_changes_without_data(research, capsys):
    assert main(["RKLB", "--changes"]) == 0
    out = capsys.readouterr().out
    assert "# RKLB 自 2026-09-22 以来的变化" in out and "没有已保存的收盘价" in out
```

- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** `Service.changes`, `render_briefing`, and `--changes` (prints the briefing, exit 0;
  `ValuationError`/`FileNotFoundError` → exit 2; mutually exclusive with `--facts`, `--write`, `--price`, `--file`).
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q` → all pass.
- [ ] **Step 5: Commit** `feat: valuation --changes briefing`

---

### Task 5: Filing text (`--read-filing`)

**Files:**
- Create: `vibetrader/market/filing_text.py`
- Modify: `vibetrader/market/events.py` (`FilingsProvider`, `SecFilings`, `FakeEvents`), `vibetrader/services.py`,
  `vibetrader/valuation/__main__.py`
- Test: `tests/test_filing_text.py`, `tests/test_services.py`, `tests/test_valuation_cli.py`

**Interfaces:**
- Produces:
  - `filing_text.split_submission(raw: str) -> list[tuple[str, str]]` — EDGAR complete-submission text →
    `(type, body)` per `<DOCUMENT>` block (`<TYPE>` line, body between `<TEXT>` and `</TEXT>`).
  - `filing_text.wanted(doc_type: str, form: str) -> bool` — True for the filing's own form (with or without
    `/A`) and any `EX-99*`.
  - `filing_text.html_to_text(html: str) -> str` — `html.parser`-based; drops `script`, `style` and `ix:header`
    content; newline after block tags (`p, div, br, tr, li, h1–h6, table`), ` | ` between `td/th`; collapses
    blank runs; unescapes entities. Non-HTML bodies pass through.
  - `FilingsProvider.submission_text(cik: int, accession: str) -> str`; `SecFilings` implements it with URL
    `https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/{accession}.txt` using the same User-Agent and
    pause as `_get` (add a bytes/text variant of `_get`, decode UTF-8 with `errors="replace"`).
    `FakeEvents(..., documents: dict[str, str] | None = None)` keyed by accession; unknown → `KeyError`;
    counts calls in `documents_calls`.
  - `Service.filing_text(ticker: str, accession: str) -> tuple[Path, list[tuple[str, int]]]` — path
    `data/filings/<TICKER>/<accession>.txt` and `(type, characters)` per part. Looks the accession up in stored
    filings (gives `cik` and `form`); not found → `LookupError("… 不在已保存的申报文件中，先运行 update")`;
    SEC not configured (`self.events` is None and no contact) → `LookupError` with the existing setup message;
    existing file → reused without a fetch (parts re-read from `=== <type> ===` headers written into the file).
- CLI: `--read-filing ACCESSION` prints the path and one line per part; `LookupError` → stderr, exit 2.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_filing_text.py
SUB = "<SEC-DOCUMENT>\n<DOCUMENT>\n<TYPE>8-K\n<TEXT>\n<html><body><p>Item 2.02</p></body></html>\n</TEXT>\n</DOCUMENT>\n" \
      "<DOCUMENT>\n<TYPE>EX-99.1\n<TEXT>\n<html><p>Revenue of $267.8 million</p><table><tr><td>Q3</td><td>267.8</td></tr></table></html>\n</TEXT>\n</DOCUMENT>\n" \
      "<DOCUMENT>\n<TYPE>GRAPHIC\n<TEXT>\nbegin 644 x.jpg\n</TEXT>\n</DOCUMENT>\n"

def test_split_and_filter():
    parts = [(t, b) for t, b in split_submission(SUB) if wanted(t, "8-K")]
    assert [t for t, _ in parts] == ["8-K", "EX-99.1"]

def test_html_to_text_blocks_and_cells():
    text = html_to_text('<div style="display:none"><ix:header>hidden</ix:header></div><p>A&amp;B</p><table><tr><td>Q3</td><td>267.8</td></tr></table>')
    assert "hidden" not in text and "A&B" in text and "Q3 | 267.8" in text
```

```python
# tests/test_services.py
def test_filing_text_cached(tmp_path):
    ev = FakeEvents(filings=EVENTS._filings, documents={"a1": SUB})   # import SUB from test_filing_text
    svc = make_research(tmp_path, events=(ev, ev))
    path, parts = svc.filing_text("AAPL", "a1")
    assert path == tmp_path / "filings" / "AAPL" / "a1.txt"
    assert [t for t, _ in parts] == ["8-K", "EX-99.1"] and "Revenue of $267.8 million" in path.read_text()
    svc.filing_text("AAPL", "a1")
    assert ev.documents_calls == 1

def test_filing_text_unknown_accession(tmp_path):
    with pytest.raises(LookupError, match="update"):
        make_research(tmp_path).filing_text("AAPL", "zzz")
```

```python
# tests/test_valuation_cli.py
def test_cli_read_filing_without_sec(research, capsys):
    assert main(["RKLB", "--read-filing", "0001-26-000001"]) == 2
```

- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** as in Interfaces. The contact must not appear in the cache file or output.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q` → all pass.
- [ ] **Step 5: Commit** `feat: read SEC filing text for valuation updates`

---

### Task 6: Skill, CLAUDE.md, README

**Files:**
- Modify: `.claude/skills/scenario-valuation/SKILL.md` (new section before "## 5. 标准报告模板"),
  `CLAUDE.md` (Architecture, after the Valuation bullet), `README.md` (Valuations section)

- [ ] **Step 1: SKILL.md** — add `## 在本项目中的更新流程（Vibetrader）` with: the command sequence (`update` →
  `--changes` → `--read-filing` for each 10-Q/10-K/8-K since `as_of` → web search for what filings don't
  cover, each claim with link + date + kind → write `research/<T>/proposals/<date>-valuation.yaml` (full file,
  new `as_of`, new `price`) → `--file` to recompute → write `<date>-proposal.md` with the sections and
  frontmatter from spec §5 → stop and ask the owner); the after-approval steps (copy YAML over, append changelog
  row, `--write`, set `status`); the rules (no edits to `valuation.yaml`/`changelog.md` before approval; all
  numbers from the CLI; analyst targets reference only; check doubtful SEC figures — tag shown in `--changes` —
  against the 10-Q text; rate/VIX moves are evidence, not automatic changes; same-day second proposal → `-2`).
  Include a proposal skeleton (headings + table headers only).
- [ ] **Step 2: CLAUDE.md** — one bullet "**Update workflow** (step 3)" naming `--changes`, `--read-filing`,
  `--file`, `proposals/`, `MARKET_SERIES`, the `data/filings/` cache, and "Mac: `.venv/bin/python`".
- [ ] **Step 3: README.md** — three CLI lines with one-line explanations.
- [ ] **Step 4: Verify** `.venv/bin/python -m ruff check . && .venv/bin/python -m ruff format --check . && .venv/bin/python -m pytest -q` → clean, all pass.
- [ ] **Step 5: Commit** `docs: valuation update workflow in skill, CLAUDE.md, README`

---

### Task 7: Acceptance on real data

- [ ] **Step 1:** `.venv/bin/python -m vibetrader.update` → `^TNX`, `^IRX`, `^VIX` rows OK.
- [ ] **Step 2:** `.venv/bin/python -m vibetrader.valuation RKLB --changes` → shows the 2026-10-14 and
  2026-11-09 8-Ks, the 10-Q, Q3 EPS −0.12 vs −0.07, Form 4s on one line, $72.00 → latest close with its date,
  the market table, and facts vs inputs with tags (debt $1.7M visible with `LongTermDebtNoncurrent`).
- [ ] **Step 3:** `--read-filing <accession of the 2026-11-09 8-K>` → file under `data/filings/RKLB/` containing
  the Q3 press release (EX-99.1). Confirm the contact string is not in the file (`grep -c` the local-part → 0).
- [ ] **Step 4:** `cp research/RKLB/valuation.yaml /tmp/v.yaml && .venv/bin/python -m vibetrader.valuation RKLB --file /tmp/v.yaml` → identical to the plain command.
- [ ] **Step 5:** Report results to the owner. The first RKLB proposal is the next session task (run the skill).
