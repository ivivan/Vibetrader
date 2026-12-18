from datetime import date, datetime
from pathlib import Path

import pytest

from vibetrader.market.events import FakeEvents
from vibetrader.market.holders import normalize_name, parse_schedule13, raw_xml_url
from vibetrader.models import Filing, HolderFiling
from vibetrader.store.sqlite import PriceStore
from vibetrader.update import run_holders_update

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def test_parse_13g_amendment():
    f = parse_schedule13(
        "NOK", "0000315066-26-002801", "SCHEDULE 13G/A", date(2026, 11, 5), fixture("schedule13g_nok.xml")
    )
    assert (f.filer, f.percent, f.shares, f.event_date, f.parsed) == (
        "FMR LLC",
        3.8,
        215560014.01,
        date(2026, 9, 30),
        True,
    )
    assert (f.ticker, f.accession, f.form, f.filed) == (
        "NOK",
        "0000315066-26-002801",
        "SCHEDULE 13G/A",
        date(2026, 11, 5),
    )


def test_parse_13d_group_takes_the_group_total():
    f = parse_schedule13(
        "DOCN", "0001193125-26-337970", "SCHEDULE 13D/A", date(2026, 8, 6), fixture("schedule13d_docn.xml")
    )
    assert (f.filer, f.percent, f.shares, f.event_date) == (
        "Access Industries Management, LLC",
        15.86,
        18653451,
        date(2026, 8, 4),
    )


def test_blank_percent_is_none():
    xml = fixture("schedule13g_nok.xml").replace(
        "<classPercent>3.8</classPercent>", "<classPercent></classPercent>"
    )
    f = parse_schedule13("NOK", "a", "SCHEDULE 13G/A", date(2026, 11, 5), xml)
    assert f.percent is None
    assert f.filer == "FMR LLC"


def test_unreadable_xml_is_kept_unparsed():
    f = parse_schedule13("NOK", "a", "SC 13G", date(2026, 1, 5), "<html>old text filing")
    assert f.parsed is False
    assert f.percent is None and f.shares is None


def test_raw_xml_url():
    assert (
        raw_xml_url("https://x/000031506626002801/xslSCHEDULE_13G_X02/primary_doc.xml")
        == "https://x/000031506626002801/primary_doc.xml"
    )


def test_normalize_name():
    assert normalize_name("FMR, LLC.") == normalize_name("fmr llc")
    assert normalize_name("Vanguard Group Inc") != normalize_name("Vanguard Capital")


# --- store and update ---------------------------------------------------------------------------------------

NOW = datetime(2026, 12, 18, 18, 0)
BASE = "https://www.sec.gov/Archives/edgar/data/924613"


@pytest.fixture
def store(tmp_path):
    return PriceStore(tmp_path / "m.db")


def sec_filing(acc: str, filed: date, form: str = "SCHEDULE 13G/A") -> Filing:
    return Filing(
        "NOK",
        924613,
        acc,
        form,
        filed,
        None,
        "",
        "Passive stake >5% (13G)",
        f"{BASE}/{acc}/xslSCHEDULE_13G_X02/primary_doc.xml",
    )


def test_holder_filings_round_trip(store):
    later = HolderFiling(
        "NOK", "b", "SCHEDULE 13G/A", date(2026, 11, 5), date(2026, 9, 30), "FMR LLC", 2.1e8, 3.8, True, "u2"
    )
    earlier = HolderFiling("NOK", "a", "SCHEDULE 13G", date(2026, 5, 6), None, "", None, None, False, "u1")
    store.save_holder_filing(later, NOW)
    store.save_holder_filing(earlier, NOW)
    assert store.holder_filings("NOK") == [earlier, later]  # oldest first: event date, else filing date
    assert store.parsed_holder_accessions("NOK") == {"a", "b"}
    assert store.holder_filings("CCJ") == []


def test_holders_update_parses_each_filing_once(store):
    store.upsert_filings(
        [sec_filing("acc-1", date(2026, 11, 5)), sec_filing("acc-4", date(2026, 11, 6), "4")]
    )
    events = FakeEvents(insider={f"{BASE}/acc-1/primary_doc.xml": fixture("schedule13g_nok.xml")})
    report = run_holders_update(events, store, ["NOK"], NOW)
    assert events.insider_calls == 1
    assert report.results[0].ticker == "NOK holders" and report.results[0].ok
    [f] = store.holder_filings("NOK")
    assert (f.filer, f.percent, f.url) == (
        "FMR LLC",
        3.8,
        f"{BASE}/acc-1/xslSCHEDULE_13G_X02/primary_doc.xml",
    )
    run_holders_update(events, store, ["NOK"], NOW)
    assert events.insider_calls == 1  # already parsed: not downloaded again


def test_holders_update_without_sec_does_nothing(store):
    assert run_holders_update(None, store, ["NOK"], NOW).results == []


def test_holders_update_one_bad_filing_reports_fail(store):
    store.upsert_filings([sec_filing("acc-bad", date(2026, 11, 6)), sec_filing("acc-1", date(2026, 11, 5))])
    events = FakeEvents(insider={f"{BASE}/acc-1/primary_doc.xml": fixture("schedule13g_nok.xml")})
    report = run_holders_update(events, store, ["NOK"], NOW)
    assert not report.results[0].ok and "acc-bad" in report.results[0].message
    assert store.parsed_holder_accessions("NOK") == {"acc-1"}
