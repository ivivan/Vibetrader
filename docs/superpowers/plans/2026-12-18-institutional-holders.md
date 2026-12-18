# Institutional Holders (机构持仓) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Read 13D/13G filings and Yahoo institutional holders, show them in a new 个股 tab 机构持仓, and put big-holder exits and new activists into 今天要看的.

**Architecture:** `market/holders.py` parses SEC Schedule 13D/13G XML (pure) and fetches Yahoo holders (provider + fake);
`store/sqlite.py` keeps parsed filings and Yahoo snapshots; `update.py` runs two jobs; `analysis/holders.py` applies the
fixed event rules; `Service.holders()` feeds the tab; focus snapshots gain the alert list.

**Tech Stack:** Python 3.12, stdlib `xml.etree`, `yfinance`, SQLite, pandas, Streamlit (`AppTest` for UI tests).

**Spec:** `docs/superpowers/specs/2026-12-18-institutional-holders-design.md`

## Global Constraints

- Reference only: never changes a valuation, red-line state or 建议; no new settings.
- Tests never hit the network (fixture XML, `FakeEvents`, `FakeInstitutions`).
- Only ticker symbols go to Yahoo; SEC requests go through `SecFilings` (contact User-Agent; never log the contact).
- UI text Chinese; holder names stay as filed. `ui/` imports only `vibetrader.services`, `vibetrader.charts`, `vibetrader.models`.
- Missing numbers are `None` and show as `—` / 无法读取, never 0.
- Stocks covered: `Service.redline_tickers()` (same as insider trades).
- Event rules (fixed): below 5% = percent < 5 on a `/A`; large cut = ≥ 1 point lower than the same holder's previous
  filing and still ≥ 5; activist = a 13D that is not `/A`, or the same holder's previous filing was a 13G. One event per
  filing, precedence below-5 > activist > cut. Only these three reach 今天要看的.
- Yahoo fetched at most once per 7 days per ticker; top-10 change ≤ −10% is marked 本季减持 in the tab only.
- Ruling (plan vs spec): the spec says "first reporting person"; real 13D group filings list members with different
  pieces (DOCN sample: 15.86% … 0.10%), so take the reporting person with the **largest percent** (the group total; ties →
  first). Update the spec's line when committing Task 1.

## Review Focus

1. A group 13D whose members hold different pieces → the group total (largest percent), not a sub-entity's 0.10%.
2. A filing with a blank percent → `percent=None`; the below-5 rule never fires on `None`.
3. The same holder written two ways (`FMR LLC` / `FMR, LLC.`) → treated as one holder when comparing.
4. The first update after launch (baseline snapshot without the new column) → no holder items in 今天要看的.
5. Yahoo returns `None` or an empty frame (thinly covered stock) → snapshot with `None` fields; the tab says so.

---

### Task 1: Schedule 13D/13G parser

**Files:**
- Create: `vibetrader/market/holders.py`
- Create: `tests/fixtures/schedule13g_nok.xml`, `tests/fixtures/schedule13d_docn.xml` (public SEC filings downloaded
  2026-12-18 to `/tmp/h13/`: NOK 13G/A accession 0000315066-26-002801; DOCN 13D/A 0001193125-26-337970)
- Modify: `vibetrader/models.py` (add `HolderFiling`)
- Test: `tests/test_holders.py`

**Interfaces:**
- Produces: `HolderFiling(ticker: str, accession: str, form: str, filed: date, event_date: date | None, filer: str,
  shares: float | None, percent: float | None, parsed: bool, url: str = "")` (frozen dataclass in `models.py`; `url` = the filing's `filings.url`, set by the update job);
  `raw_xml_url(url: str) -> str` (drops any `/xsl…/` folder); `parse_schedule13(ticker, accession, form, filed, xml) -> HolderFiling`;
  `HOLDER_FORMS: frozenset[str]` = the eight forms `SC 13D`, `SC 13G`, `SCHEDULE 13D`, `SCHEDULE 13G` and their `/A`;
  `normalize_name(name: str) -> str`.

- [ ] **Step 1: Write the failing tests**

```python
def test_parse_13g_amendment():
    f = parse_schedule13("NOK", "0000315066-26-002801", "SCHEDULE 13G/A", date(2026, 11, 5), fixture("schedule13g_nok.xml"))
    assert (f.filer, f.percent, f.shares, f.event_date, f.parsed) == ("FMR LLC", 3.8, 215560014.01, date(2026, 9, 30), True)

def test_parse_13d_group_takes_the_group_total():
    f = parse_schedule13("DOCN", "0001193125-26-337970", "SCHEDULE 13D/A", date(2026, 8, 6), fixture("schedule13d_docn.xml"))
    assert (f.filer, f.percent, f.shares, f.event_date) == ("Access Industries Management, LLC", 15.86, 18653451, date(2026, 8, 4))

def test_blank_percent_is_none():  # Review Focus 2: strip classPercent text from the NOK fixture
    assert parse_schedule13("NOK", "a", "SCHEDULE 13G/A", date(2026, 11, 5), nok_without_percent).percent is None

def test_unreadable_xml_is_kept_unparsed():
    f = parse_schedule13("NOK", "a", "SC 13G", date(2026, 1, 5), "<html>old text filing</html>")
    assert f.parsed is False and f.percent is None

def test_raw_xml_url():
    assert raw_xml_url(".../000031506626002801/xslSCHEDULE_13G_X02/primary_doc.xml") == ".../000031506626002801/primary_doc.xml"

def test_normalize_name():  # Review Focus 3
    assert normalize_name("FMR, LLC.") == normalize_name("fmr llc")
```

- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_holders.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** in `market/holders.py`. Match tags by local name (namespaces differ: `schedule13g` vs `schedule13D`).
  13G: `reportingPersonName`, `reportingPersonBeneficiallyOwnedAggregateNumberOfShares`, `classPercent`,
  `eventDateRequiresFilingThisStatement`. 13D: `reportingPersonName`, `aggregateAmountOwned`, `percentOfClass`,
  `dateOfEvent`. Dates `MM/DD/YYYY`. Read only the cover-page reporting-person blocks (13G: `coverPageHeaderReportingPersonDetails`
  or the elements holding `reportingPersonName`; ignore the later Item 4 / signature repeats). Any parse error → `parsed=False`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `feat: parse Schedule 13D/13G holder filings` (include the spec line fix from the Ruling).

### Task 2: Store and update job for holder filings

**Files:**
- Modify: `vibetrader/store/sqlite.py`, `vibetrader/update.py`, `vibetrader/services.py` (`run_update` wiring)
- Test: `tests/test_store.py`, `tests/test_update.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: table `holder_filings(ticker, accession, form, filed, event_date, filer, shares, percent, parsed, url, at,
  PRIMARY KEY(accession, ticker))`; `PriceStore.save_holder_filing(f: HolderFiling, now: datetime)`,
  `PriceStore.parsed_holder_accessions(ticker: str) -> set[str]`, `PriceStore.holder_filings(ticker: str) -> list[HolderFiling]`
  (oldest event first; `event_date` None sorts by `filed`);
  `run_holders_update(filings: FilingsProvider | None, store, tickers: list[str], now: datetime) -> UpdateReport`,
  fetch-log name `"<T> holders"`. Raw XML via `filings.insider_xml(raw_xml_url(f.url))` (it fetches any EDGAR XML).

- [ ] **Step 1: Failing tests:** `test_holder_filings_round_trip` (save two, read back in event order, `None` fields
  survive); `test_holders_update_parses_each_filing_once` (FakeEvents with one 13G/A filing row and its XML → one row,
  `insider_calls == 1`; second run → still 1); `test_holders_update_without_sec_does_nothing` (filings None → empty report);
  `test_holders_update_one_bad_filing_reports_fail` (fake raises → row `ok=False`, others still parsed).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement; wire `run_holders_update(filings, self.store, self.redline_tickers(), datetime.now())` right
  after the insider job in `Service.run_update` and include its results in the report. `status_kind` in
  `analysis/focus.py` and `services._status_kind` learn `holders` (and `institutions` for Task 3).
- [ ] **Step 4:** Run `tests/test_store.py tests/test_update.py tests/test_services.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: store and fetch 13D/13G holder filings`.

### Task 3: Yahoo institutional holders

**Files:**
- Modify: `vibetrader/market/holders.py`, `vibetrader/models.py`, `vibetrader/store/sqlite.py`, `vibetrader/update.py`, `vibetrader/services.py`
- Test: `tests/test_holders.py`, `tests/test_store.py`, `tests/test_services.py`

**Interfaces:**
- Produces: `InstitutionHolder(name: str, reported: date | None, pct_held: float | None, shares: float | None,
  pct_change: float | None)`; `InstitutionSnapshot(ticker: str, date: date, inst_pct: float | None, inst_count: int | None,
  holders: tuple[InstitutionHolder, ...])`; `parse_yahoo_holders(ticker, day, major: pd.DataFrame | None,
  holders: pd.DataFrame | None) -> InstitutionSnapshot`; `InstitutionsProvider` protocol `fetch(ticker: str) -> InstitutionSnapshot`;
  `YahooInstitutions`, `FakeInstitutions(snapshots: dict[str, InstitutionSnapshot], fail: set[str] = frozenset())` with `.calls`;
  tables `institution_snapshots(ticker, date, inst_pct, inst_count, PK(ticker, date))` and
  `institution_holders(ticker, date, rank, name, reported, pct_held, shares, pct_change, PK(ticker, date, rank))`;
  `PriceStore.save_institutions(s)`, `PriceStore.latest_institutions(ticker) -> InstitutionSnapshot | None`;
  `run_institutions_update(provider, store, tickers, today: date, now) -> UpdateReport` (skip a ticker whose latest snapshot is
  < 7 days old; fetch-log `"<T> institutions"`); `Service(..., institutions: InstitutionsProvider | None = None)` — default
  `YahooInstitutions()` only when `provider is None` (real run), like sentiment.

- [ ] **Step 1: Failing tests:** `test_parse_yahoo_holders` (frames shaped like yfinance: `major_holders` index
  `institutionsPercentHeld`=0.81132, `institutionsCount`=1988; `institutional_holders` row Blackrock 0.0895 / 71029610 / 0.0478 /
  2026-09-30 → `inst_pct == 0.81132`, `inst_count == 1988`, first holder fields); `test_parse_yahoo_holders_empty`
  (Review Focus 5: `None` and empty frames → `inst_pct is None`, `holders == ()`); `test_institutions_round_trip`;
  `test_institutions_fetched_at_most_weekly` (two runs 3 days apart → `calls == 1`; 8 days → 2);
  `test_fake_price_provider_never_fetches_institutions` (Service with FakeProvider and no `institutions` → no Yahoo call; assert
  no `"<T> institutions"` rows).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement; `YahooInstitutions.fetch` reads `yf.Ticker(t).major_holders` and `.institutional_holders`.
- [ ] **Step 4:** Run `tests/test_holders.py tests/test_store.py tests/test_services.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: Yahoo institutional holders, fetched weekly`.

### Task 4: Event rules and `Service.holders()`

**Files:**
- Create: `vibetrader/analysis/holders.py`
- Modify: `vibetrader/models.py`, `vibetrader/services.py`
- Test: `tests/test_holders.py`, `tests/test_services.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces: `HolderRow(filing: HolderFiling, previous: float | None, event: str | None, change: str)` where `event` ∈
  {`"below5"`, `"activist"`, `"cut"`, None} and `change` is the Chinese cell (`降到 5% 以下`, `激进投资者（13D）`,
  `9.1% → 7.6%`, `首次申报`, `无法读取`, `5.2% → 6.0%`); `HolderAlert(accession: str, text: str)`;
  `holder_rows(filings: list[HolderFiling]) -> list[HolderRow]` (newest first in output);
  `holder_alerts(rows) -> tuple[HolderAlert, ...]` (rows with an event; texts exactly as the spec table, e.g.
  `机构减持：FMR LLC 降到 3.8%（5% 以下，事件日 2026-09-30）`, `机构减持：Vanguard 9.1% → 7.6%`,
  `激进投资者：X 持股 6.2%（13D）`); `HoldersView(ticker: str, rows: list[HolderRow], institutions: InstitutionSnapshot | None)`;
  `Service.holders(ticker: str) -> HoldersView`; `Service.holder_alerts(ticker: str) -> tuple[HolderAlert, ...]`.

- [ ] **Step 1: Failing tests:** `test_below_five_on_amendment` (prev 6.1 → 3.8 `/A` → `below5`, single event even though
  the cut is ≥ 1 point); `test_below_five_needs_an_amendment` (a non-`/A` 13G at 4.9 → no event); `test_large_cut`
  (9.1 → 7.6 → `cut`, text `9.1% → 7.6%`); `test_small_cut_is_not_an_event` (9.1 → 8.2); `test_new_13d_is_activist`;
  `test_13g_to_13d_is_activist` (same holder, prev 13G); `test_same_holder_by_normalized_name` (`FMR LLC` then
  `FMR, LLC.`); `test_none_percent_never_fires` (Review Focus 2; change `无法读取` when unparsed, `—` comparisons skipped);
  `test_service_holders_view` (store rows + snapshot → view).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement (compare each filing with the previous filing of the same normalized filer, by event date).
- [ ] **Step 4:** Run `tests/test_holders.py tests/test_services.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: holder event rules and Service.holders()`.

### Task 5: 今天要看的 integration

**Files:**
- Modify: `vibetrader/models.py` (`StockState.holder_alerts: tuple[HolderAlert, ...] | None = None`),
  `vibetrader/store/sqlite.py` (column `holder_alerts TEXT` on `focus_snapshots`, added by the upgrade block like
  sentiment's columns; JSON list of `{accession, text}`; NULL = saved before this feature),
  `vibetrader/services.py` (`_stock_states` fills it: red-line tickers → `holder_alerts(t)`, others → `()`),
  `vibetrader/analysis/focus.py`
- Test: `tests/test_focus.py`, `tests/test_store.py`

**Interfaces:**
- Consumes: Task 4's `HolderAlert`, `Service.holder_alerts`.
- Produces: focus items with priority 5, appended after the red-line items (so after 待复核/线索, before 异动 at 6).

- [ ] **Step 1: Failing tests:** `test_new_holder_alert_is_listed` (baseline alerts `()`, live has one → item text equals the
  alert text); `test_known_holder_alert_is_not_repeated` (same accession in both → nothing);
  `test_no_holder_items_when_baseline_predates_feature` (Review Focus 4: baseline `holder_alerts=None` → nothing);
  `test_focus_snapshot_keeps_holder_alerts` (store round trip; an old row without the column reads `None`).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `tests/test_focus.py tests/test_store.py tests/test_services.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: big-holder exits and activists in 今天要看的`.

### Task 6: 机构持仓 tab and docs

**Files:**
- Modify: `ui/views/stock.py` (tab list adds `机构持仓` after `质量体检`), `CLAUDE.md` (one paragraph like the others),
  `docs/roadmap.md` (new done row), `.claude/skills/scenario-valuation/SKILL.md` (one line: big-holder exits are evidence
  for an update, never auto-applied)
- Test: `tests/test_ui.py`

**Interfaces:**
- Consumes: `Service.holders(ticker)`.

- [ ] **Step 1: Failing tests:** `test_holders_tab_shows_both_tables` (AppTest, seeded store: the tab contains
  `5% 以上的股东`, `FMR LLC`, `降到 5% 以下`, `机构持股 81%`, `Blackrock`); `test_holders_tab_without_data` (texts
  `没有 5% 以上股东的申报` and `Yahoo 没有这只股票的机构数据`).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement per the spec's sketch: caption `参考信息，不影响估值和建议`; SEC table columns 持有人 / 比例 / 变化 /
  事件日 / 申报 (link column to `filing.url`); Yahoo line `机构概况（Yahoo，截至 <latest reported>）：机构持股 81%，1,988 家机构`;
  top-10 table 持有人 / 比例 / 相比上季度 / 报告日期 with `本季减持` marked when change ≤ −10%; the lag note.
- [ ] **Step 4:** Run the full suite `.venv/bin/python -m pytest -q -W error::RuntimeWarning` and
  `.venv/bin/python -m ruff check vibetrader tests ui`. Expected: all pass, ruff clean.
- [ ] **Step 5:** Commit `feat: 机构持仓 tab; docs`.
