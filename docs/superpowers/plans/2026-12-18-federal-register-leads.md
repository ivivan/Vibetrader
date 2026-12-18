# Federal Register Leads Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Written red lines can carry Federal Register searches; matching new documents show as leads under the line (stock tab, 总览, `--changes` briefing) and mark the line 待复核 until Claude next checks it.

**Architecture:** `leads` parsed in `redlines/params.py`; a `market/fedreg.py` provider (stdlib `urllib`) feeds `update.run_leads_update` → new `leads` table; `checks.check_line` counts leads published after `status.checked`; `Service` passes stored leads into the checks, the overview cell and the briefing.

**Tech Stack:** Python 3.12, stdlib urllib/json, pandas, SQLite, Streamlit, pytest.

**Spec:** `docs/superpowers/specs/2026-12-18-federal-register-leads-design.md`

## Global Constraints

- Source: `https://www.federalregister.gov/api/v1/documents.json`, no key. Only search terms and agency slugs are sent.
- `leads` only under written lines (no `check`); `source` must be `federal_register`; `terms` required (non-empty list, any one matches); `agencies` optional (Federal Register slugs, e.g. `nuclear-regulatory-commission`).
- New = publication date > the line's `status.checked`; a line with no status: every lead is new.
- Leads never change a line's state and never change the holding verdict.
- First search of a (ticker, line text) looks back 90 days; later ones start 7 days before that search's newest stored publication date.
- Fetch-log name `"<T> leads"`; a failed fetch keeps showing stored leads.
- Chinese UI text; `ui/` imports only services/charts/models/ui.common; tests never hit the network.
- Document types in Chinese: Rule → 规则, Proposed Rule → 规则提案, Notice → 通知, Presidential Document → 总统文件; anything else shown as-is.

## Review Focus

1. A line's text is edited → its old stored leads no longer attach to it, and its search starts over with 90 days (test in Task 2: `latest_lead_date` is per line text).
2. The Federal Register fetch fails → fetch log shows FAIL, stored leads still appear (Task 2 update test + Task 3 service test use stored rows only).
3. A written line with no `status` yet → all its leads count as new, line stays 待复核 (Task 3).
4. Multi-word terms (`event contracts`) must be sent as a quoted phrase, or the search matches either word (Task 2 URL test).
5. One document matched by two terms of the same line is stored once; a document over the page limit doesn't loop forever (Task 2: dedupe test; pages capped at 5 × 100).

---

### Task 1: `leads` in the red-lines file

**Files:**
- Modify: `vibetrader/redlines/params.py`
- Test: `tests/test_redlines_params.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True) class LeadSearch: source: str; terms: tuple[str, ...]; agencies: tuple[str, ...] = ()`;
  `RedLine.leads: tuple[LeadSearch, ...] = ()`;
  `lead_searches(research_dir: Path | None) -> list[tuple[str, str, LeadSearch]]` — (ticker, line text, search) for every readable file, sorted by ticker then file order; unreadable files skipped (like `redline_coins`).
- `LEAD_SOURCES = ("federal_register",)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_written_line_with_leads(tmp_path):
    text = (
        "thesis_broken:\n"
        "  - text: NRC 审批出现重大挫折\n"
        "    status: {state: ok, checked: 2026-12-17, note: 无}\n"
        "    leads:\n"
        "      - {source: federal_register, terms: [Oklo, event contracts], agencies: [nuclear-regulatory-commission]}\n"
    )
    line = load_redlines(write(tmp_path, text)).thesis_broken[0]
    assert line.leads == (LeadSearch("federal_register", ("Oklo", "event contracts"), ("nuclear-regulatory-commission",)),)

def test_leads_errors(tmp_path):
    bad = {
        "under a check": "  - text: x\n    check: {type: share_growth, max: 0.1}\n    leads: [{source: federal_register, terms: [a]}]\n",
        "unknown source": "  - text: x\n    leads: [{source: courtlistener, terms: [a]}]\n",
        "no terms": "  - text: x\n    leads: [{source: federal_register}]\n",
        "empty terms": "  - text: x\n    leads: [{source: federal_register, terms: []}]\n",
        "not a list": "  - text: x\n    leads: {source: federal_register, terms: [a]}\n",
    }
    for case, body in bad.items():
        with pytest.raises(RedLinesError):
            load_redlines(write(tmp_path, "thesis_broken:\n" + body)), case

def test_lead_searches_lists_every_file(tmp_path):
    # two tickers with leads, one broken file → skipped; order: ticker, then file order
    ...
    assert [(t, txt) for t, txt, _ in lead_searches(tmp_path)] == [("HOOD", "预测市场被禁"), ("OKLO", "NRC 挫折")]
```

(`write` is the existing helper in the test file; for the last test create `tmp_path/<T>/redlines.yaml` files directly.)

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_redlines_params.py -q` — Expected: the three new tests FAIL (ImportError / no `leads`).
- [ ] **Step 3: Implement** `_Reader.leads(raw, where) -> tuple[LeadSearch, ...]` (errors in Chinese, naming the line, e.g. `论文破裂第 1 条的 leads 第 1 项.terms：缺少`), call it in `_Reader.lines` (error `自动检验不写 leads` when `check` is present), and `lead_searches`. Terms are stripped strings; empty strings rejected.
- [ ] **Step 4: Run** the file — Expected: all PASS.
- [ ] **Step 5: Commit** `feat: leads searches on written red lines`

### Task 2: Federal Register provider, store and update

**Files:**
- Create: `vibetrader/market/fedreg.py`
- Modify: `vibetrader/models.py`, `vibetrader/store/sqlite.py`, `vibetrader/update.py`, `vibetrader/services.py` (constructor, `run_update`, `_status_kind`)
- Test: `tests/test_fedreg.py` (new)

**Interfaces:**
- Consumes: `LeadSearch`, `lead_searches` (Task 1).
- Produces:
  - `models.LeadDoc(number: str, date: date, type: str, agencies: str, title: str, abstract: str | None, url: str)` (frozen; `agencies` = names joined by "、").
  - `fedreg.search_url(term: str, agencies: tuple[str, ...], since: date, page: int = 1) -> str` (term wrapped in double quotes when it contains a space; `order=newest`, `per_page=100`, fields: document_number, title, type, publication_date, html_url, abstract, agencies).
  - `fedreg.parse_documents(doc: dict) -> list[LeadDoc]` (skips results without number or a valid date).
  - `class LeadsProvider(Protocol): def search(self, s: LeadSearch, since: date) -> list[LeadDoc]` — `FederalRegister` (all terms, ≤ 5 pages each, merged, deduped by number, newest first) and `FakeLeads(docs: dict[tuple[str, ...], list[LeadDoc]] | None, fail: set[str])` keyed by the search's terms; `fail` holds a term that raises.
  - Store: table `leads(ticker TEXT, line TEXT, number TEXT, date TEXT, type TEXT, agencies TEXT, title TEXT, abstract TEXT, url TEXT, PRIMARY KEY(ticker, line, number))`; `save_leads(ticker: str, line: str, docs: list[LeadDoc]) -> None`; `get_leads(ticker: str) -> dict[str, list[LeadDoc]]` (line text → docs, newest first); `latest_lead_date(ticker: str, line: str) -> date | None`.
  - `update.run_leads_update(provider: LeadsProvider | None, store, searches: list[tuple[str, str, LeadSearch]], today: date, now: datetime) -> UpdateReport` — one fetch-log row per ticker `"<T> leads"`, message `"<n> new documents"` or the first error; `since = latest − 7 days` or `today − 90 days`.
  - `Service(..., leads: LeadsProvider | None = None)`; real runs use `FederalRegister()` only when `provider is None` (like sentiment); `_status_kind` → `"leads"` for names ending `" leads"`. `update.main` calls it after the supply update.

- [ ] **Step 1: Write the failing tests** in `tests/test_fedreg.py`:

```python
def test_search_url_quotes_phrases():
    u = search_url("event contracts", ("commodity-futures-trading-commission",), date(2026, 9, 1))
    assert "conditions%5Bterm%5D=%22event+contracts%22" in u or "conditions[term]=%22event%20contracts%22" in u
    assert "commodity-futures-trading-commission" in u and "2026-09-01" in u and "per_page=100" in u

def test_parse_documents():  # one good result, one without a date → one LeadDoc
    ...
    assert docs == [LeadDoc("2026-25001", date(2026, 12, 9), "Rule", "Commodity Futures Trading Commission",
                            "Prediction Markets; Public Interest Determinations", None, "https://www.federalregister.gov/d/2026-25001")]

def test_store_leads_dedupe_and_latest(store):
    store.save_leads("HOOD", "预测市场被禁", [DOC_A, DOC_B])
    store.save_leads("HOOD", "预测市场被禁", [DOC_A])          # same number again: still one row
    assert [d.number for d in store.get_leads("HOOD")["预测市场被禁"]] == [DOC_B.number, DOC_A.number]  # newest first
    assert store.latest_lead_date("HOOD", "预测市场被禁") == DOC_B.date
    assert store.latest_lead_date("HOOD", "改过的文字") is None   # edited line text starts over

def test_leads_update_windows_and_log(store):
    fake = RecordingFake(...)   # records `since`
    run_leads_update(fake, store, [("HOOD", "L", SEARCH)], date(2026, 12, 18), NOW)
    assert fake.since == [date(2026, 9, 19)]                     # 90 days back
    run_leads_update(fake, store, [("HOOD", "L", SEARCH)], date(2026, 12, 18), NOW)
    assert fake.since[-1] == DOC_B.date - timedelta(days=7)
    assert store.last_ok_fetch("HOOD leads") is not None

def test_leads_update_failure_keeps_stored(store):
    store.save_leads("HOOD", "L", [DOC_A])
    rep = run_leads_update(FakeLeads(fail={"x"}), store, [("HOOD", "L", LeadSearch("federal_register", ("x",)))], DAY, NOW)
    assert rep.failed and store.get_leads("HOOD")["L"] == [DOC_A]

def test_no_provider_no_rows(store): ...
```

Also in `tests/test_services.py`: `test_status_kind_leads` (`_status_kind("HOOD leads") == "leads"`).

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_fedreg.py tests/test_services.py -q` — Expected: new tests FAIL (ImportError).
- [ ] **Step 3: Implement** as in Interfaces. `FederalRegister._get` uses `urllib.request` with User-Agent `"Vibetrader personal research"`, timeout 60; follow `next_page_url` up to 5 pages.
- [ ] **Step 4: Run** the two files, then the full suite — Expected: all PASS.
- [ ] **Step 5: Commit** `feat: Federal Register lead fetching and storage`

### Task 3: New leads in the checks, overview and briefing

**Files:**
- Modify: `vibetrader/redlines/checks.py`, `vibetrader/services.py`, `vibetrader/valuation/briefing.py`
- Test: `tests/test_redlines_checks.py`, `tests/test_services.py`, `tests/test_briefing.py`

**Interfaces:**
- Consumes: `LeadDoc`, `store.get_leads` (Task 2); `RedLine.leads` (Task 1).
- Produces:
  - `Inputs.leads: dict[str, list[LeadDoc]] = field(default_factory=dict)` (line text → stored docs).
  - `LineResult.leads: tuple[LeadDoc, ...] = ()` (all stored for the line, newest first) and `LineResult.new_leads: int = 0`.
  - `checks.new_lead_count(results: list[LineResult]) -> int`.
  - Overview 论文 cell: `summary(thesis)` + `f" · 线索 {n}"` when `n = new_lead_count(overheat + thesis) > 0`.
  - `ChangesView.leads: dict[str, list[LeadDoc]] = field(default_factory=dict)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_written_line_new_leads_mark_review_due():
    line = RedLine("NRC 挫折", None, {}, LineStatus("ok", date(2026, 12, 10), "无"))
    x = inputs(leads={"NRC 挫折": [doc(date(2026, 12, 12)), doc(date(2026, 12, 1))]}, latest_filing=None)
    r = check_line(line, x)
    assert r.state == "ok" and r.review_due and r.new_leads == 1 and len(r.leads) == 2
    assert r.message.endswith("有 1 条新线索。")

def test_leads_on_checked_day_are_not_new():   # date == checked → not new, not review_due
def test_unchecked_line_all_leads_new():        # status None → new_leads == len(leads), state unknown
def test_automatic_check_ignores_leads():        # check line: new_leads == 0
```

`tests/test_services.py`: `test_overview_thesis_cell_counts_new_leads` — red-lines file with a written line checked 12-10 and two stored leads (12-12, 12-14) → 论文 cell ends `· 线索 2`; the review verdict for that stock is unchanged versus the same file with no leads.

`tests/test_briefing.py`: `test_section_6_lists_leads_since_check` — the written line is followed by `  - 新线索：2026-12-12 规则 · Commodity Futures Trading Commission：Prediction Markets…（链接）` as a Markdown link; leads on or before `checked` are not listed.

- [ ] **Step 2: Run** the three files — Expected: new tests FAIL.
- [ ] **Step 3: Implement.** In `check_line` (written lines): `new = [d for d in leads if status is None or d.date > status.checked]`; `review_due = filing_due or bool(new)`; message gets `f"有 {len(new)} 条新线索。"` appended (after the note, separated by "；" when the note is non-empty). `Service._redline_inputs` passes `leads=self.store.get_leads(tk)`; `_redline_cells` builds the 论文 cell; `changes()` passes `leads=self.store.get_leads(tk)`. Briefing type names via a `TYPE_ZH` map (Global Constraints).
- [ ] **Step 4: Run** the three files, then the full suite — Expected: all PASS.
- [ ] **Step 5: Commit** `feat: new leads mark written red lines for review (checks, 总览, briefing)`

### Task 4: Stock tab, docs

**Files:**
- Modify: `ui/views/stock.py`, `CLAUDE.md`, `.claude/skills/scenario-valuation/SKILL.md`, `docs/roadmap.md`
- Test: `tests/test_ui.py`

**Interfaces:**
- Consumes: `LineResult.leads`, `LineResult.new_leads` via `Service.redlines` (Task 3); `models.LeadDoc`.

- [ ] **Step 1: Write the failing test** `test_stock_redlines_tab_shows_leads` (AppTest, fixture with one written line checked 12-10 and stored leads 12-12 and 12-01): the tab's markdown contains `新线索（1）`, the new lead's title as a link, and `以前的线索（1）`.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_ui.py -q -k leads` — Expected: FAIL.
- [ ] **Step 3: Implement.** Under each section's table, for every line with leads: `st.markdown(f"**{text}**")`, then `新线索（n）` as a bulleted list `日期 · 类型（中文） · 机构：[标题](链接)`, then an `st.expander(f"以前的线索（m）")` with the rest. Add one sentence to the tab caption: `文字红线下的“线索”来自联邦公报：核查日期之后发布的算新线索，Claude 下次更新核查后不再算新。`
  Docs: CLAUDE.md bullet (red lines: `leads`, `market/fedreg.py`, table `leads`, fetch-log `"<T> leads"`, `Service(..., leads=FakeLeads(...))` in tests); skill: how to write `leads` (written lines only, specific terms, agency slugs, through the red-lines proposal; read new leads in `--changes` section 6 and reflect them in the line's new `status`); roadmap row 7: batch 2 done (Federal Register only; SEC full-text search and court records skipped by the owner), next: leads proposal.
- [ ] **Step 4: Run** the full suite and `ruff check vibetrader tests ui` + `ruff format vibetrader tests ui` — Expected: all PASS, clean.
- [ ] **Step 5: Commit** `feat: 论文与红线 tab lists Federal Register leads; docs`
