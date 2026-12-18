from datetime import date, datetime, timedelta
from urllib.parse import unquote_plus

import pytest

from vibetrader.market.fedreg import FakeLeads, parse_documents, search_url
from vibetrader.models import LeadDoc
from vibetrader.redlines.params import LeadSearch
from vibetrader.services import _status_kind
from vibetrader.store.sqlite import PriceStore
from vibetrader.update import run_leads_update

DAY = date(2026, 12, 18)
NOW = datetime(2026, 12, 18, 18, 0)
SEARCH = LeadSearch("federal_register", ("event contracts",), ("commodity-futures-trading-commission",))


def doc(number: str, day: date, title: str = "Prediction Markets") -> LeadDoc:
    return LeadDoc(
        number, day, "Rule", "Commodity Futures Trading Commission", title, None, f"https://fr/{number}"
    )


DOC_A = doc("2026-20001", date(2026, 11, 2))
DOC_B = doc("2026-25001", date(2026, 12, 9))


@pytest.fixture
def store(tmp_path):
    return PriceStore(tmp_path / "market.db")


def test_search_url_quotes_phrases():
    u = unquote_plus(
        search_url("event contracts", ("commodity-futures-trading-commission",), date(2026, 9, 1))
    )
    assert 'conditions[term]="event contracts"' in u
    assert "conditions[agencies][]=commodity-futures-trading-commission" in u
    assert "conditions[publication_date][gte]=2026-09-01" in u and "per_page=100" in u and "order=newest" in u
    plain = unquote_plus(search_url("Oklo", (), date(2026, 9, 1)))
    assert "conditions[term]=Oklo" in plain and "conditions[agencies]" not in plain


def test_parse_documents():
    raw = {
        "results": [
            {
                "document_number": "2026-25001",
                "title": "Prediction Markets; Public Interest Determinations",
                "type": "Rule",
                "publication_date": "2026-12-09",
                "html_url": "https://www.federalregister.gov/d/2026-25001",
                "abstract": None,
                "agencies": [{"name": "Commodity Futures Trading Commission"}, {"raw_name": "X"}],
            },
            {"document_number": "2026-1", "title": "no date", "publication_date": None},
            {"title": "no number", "publication_date": "2026-12-01"},
        ]
    }
    assert parse_documents(raw) == [
        LeadDoc(
            "2026-25001",
            date(2026, 12, 9),
            "Rule",
            "Commodity Futures Trading Commission、X",
            "Prediction Markets; Public Interest Determinations",
            None,
            "https://www.federalregister.gov/d/2026-25001",
        )
    ]
    assert parse_documents({}) == []


def test_store_leads_dedupe_and_latest(store):
    store.save_leads("HOOD", "预测市场被禁", [DOC_A, DOC_B])
    store.save_leads("HOOD", "预测市场被禁", [DOC_A])  # same number again: still one row
    assert store.get_leads("HOOD")["预测市场被禁"] == [DOC_B, DOC_A]  # newest first
    assert store.latest_lead_date("HOOD", "预测市场被禁") == DOC_B.date
    assert store.latest_lead_date("HOOD", "改过的文字") is None  # edited line text starts over
    assert store.get_leads("OKLO") == {}


class Recording(FakeLeads):
    def __init__(self, docs):
        super().__init__(docs)
        self.since: list[date] = []

    def search(self, s, since):
        self.since.append(since)
        return super().search(s, since)


def test_leads_update_windows_and_log(store):
    fake = Recording({SEARCH.terms: [DOC_B, DOC_A]})
    rep = run_leads_update(fake, store, [("HOOD", "L", SEARCH)], DAY, NOW)
    assert fake.since == [DAY - timedelta(days=90)] and not rep.failed
    assert [d.number for d in store.get_leads("HOOD")["L"]] == [DOC_B.number, DOC_A.number]
    run_leads_update(fake, store, [("HOOD", "L", SEARCH)], DAY, NOW)
    assert fake.since[-1] == DOC_B.date - timedelta(days=7)
    assert store.last_ok_fetch("HOOD leads") is not None


def test_leads_update_one_log_row_per_ticker(store):
    other = LeadSearch("federal_register", ("prediction markets",))
    fake = FakeLeads({SEARCH.terms: [DOC_A], other.terms: [DOC_B]})
    rep = run_leads_update(fake, store, [("HOOD", "L1", SEARCH), ("HOOD", "L2", other)], DAY, NOW)
    assert [r.ticker for r in rep.results] == ["HOOD leads"]
    assert "2" in rep.results[0].message


def test_leads_update_failure_keeps_stored(store):
    store.save_leads("HOOD", "L", [DOC_A])
    bad = LeadSearch("federal_register", ("x",))
    rep = run_leads_update(FakeLeads(fail={"x"}), store, [("HOOD", "L", bad)], DAY, NOW)
    assert rep.failed and store.get_leads("HOOD")["L"] == [DOC_A]


def test_no_provider_no_rows(store):
    assert run_leads_update(None, store, [("HOOD", "L", SEARCH)], DAY, NOW).results == []


def test_status_kind_leads():
    assert _status_kind("HOOD leads") == "leads"


def test_store_keeps_first_found_date(store):
    store.save_leads("HOOD", "L", [DOC_A], found=date(2026, 12, 10))
    store.save_leads("HOOD", "L", [DOC_A, DOC_B], found=date(2026, 12, 18))
    got = {d.number: d.found for d in store.get_leads("HOOD")["L"]}
    assert got == {DOC_A.number: date(2026, 12, 10), DOC_B.number: date(2026, 12, 18)}


def test_leads_update_records_found_today(store):
    run_leads_update(FakeLeads({SEARCH.terms: [DOC_A]}), store, [("HOOD", "L", SEARCH)], DAY, NOW)
    assert store.get_leads("HOOD")["L"][0].found == DAY
