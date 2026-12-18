from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from vibetrader.analysis.holders import holder_alerts, holder_rows
from vibetrader.market.events import FakeEvents
from vibetrader.market.holders import (
    FakeInstitutions,
    normalize_name,
    parse_schedule13,
    parse_yahoo_holders,
    raw_xml_url,
)
from vibetrader.models import Filing, HolderFiling, InstitutionHolder
from vibetrader.store.sqlite import PriceStore
from vibetrader.update import run_holders_update, run_institutions_update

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


# --- Yahoo institutional holders -------------------------------------------------------------------------------
def yahoo_frames():
    major = pd.DataFrame(
        {"Value": [0.00742, 0.81132, 0.81738, 1988.0]},
        index=pd.Index(
            [
                "insidersPercentHeld",
                "institutionsPercentHeld",
                "institutionsFloatPercentHeld",
                "institutionsCount",
            ],
            name="Breakdown",
        ),
    )
    holders = pd.DataFrame(
        {
            "Date Reported": [pd.Timestamp("2026-09-30"), pd.Timestamp("2026-06-30")],
            "Holder": ["Blackrock Inc.", "NORGES BANK"],
            "pctHeld": [0.0895, 0.0144],
            "Shares": [71029610, 11407553],
            "Value": [5144674673, 826249067],
            "pctChange": [0.0478, float("nan")],
        }
    )
    return major, holders


def test_parse_yahoo_holders():
    major, holders = yahoo_frames()
    s = parse_yahoo_holders("HOOD", date(2026, 12, 18), major, holders)
    assert (s.ticker, s.date, s.inst_pct, s.inst_count) == ("HOOD", date(2026, 12, 18), 0.81132, 1988)
    assert s.holders[0] == InstitutionHolder("Blackrock Inc.", date(2026, 9, 30), 0.0895, 71029610, 0.0478)
    assert s.holders[1].pct_change is None  # NaN → missing, never 0


def test_parse_yahoo_holders_empty():
    for major, holders in [(None, None), (pd.DataFrame(), pd.DataFrame())]:
        s = parse_yahoo_holders("NTDOY", date(2026, 12, 18), major, holders)
        assert s.inst_pct is None and s.inst_count is None and s.holders == ()


def snap(ticker="HOOD", day=date(2026, 12, 18)):
    major, holders = yahoo_frames()
    return parse_yahoo_holders(ticker, day, major, holders)


def test_institutions_round_trip(store):
    store.save_institutions(snap(day=date(2026, 12, 1)))
    store.save_institutions(snap())
    assert store.latest_institutions("HOOD") == snap()
    assert store.latest_institutions("CCJ") is None


def test_institutions_fetched_at_most_weekly(store):
    fake = FakeInstitutions({"HOOD": snap()})
    day = date(2026, 12, 18)
    report = run_institutions_update(fake, store, ["HOOD"], day, NOW)
    assert fake.calls == 1 and report.results[0].ticker == "HOOD institutions" and report.results[0].ok
    run_institutions_update(fake, store, ["HOOD"], day + timedelta(days=3), NOW)
    assert fake.calls == 1
    run_institutions_update(fake, store, ["HOOD"], day + timedelta(days=8), NOW)
    assert fake.calls == 2


def test_institutions_failure_is_logged(store):
    report = run_institutions_update(
        FakeInstitutions({}, fail={"HOOD"}), store, ["HOOD"], date(2026, 12, 18), NOW
    )
    assert not report.results[0].ok
    assert run_institutions_update(None, store, ["HOOD"], date(2026, 12, 18), NOW).results == []


# --- event rules ------------------------------------------------------------------------------------------------


def hf(acc, ev, pct, form="SCHEDULE 13G/A", filer="FMR LLC", parsed=True):
    return HolderFiling("NOK", acc, form, ev, ev, filer, None, pct, parsed)


def newest(filings):
    return holder_rows(filings)[0]


def test_below_five_on_amendment():
    r = newest([hf("a", date(2026, 6, 30), 6.1, "SCHEDULE 13G"), hf("b", date(2026, 9, 30), 3.8)])
    assert (r.event, r.change, r.previous) == (
        "below5",
        "降到 5% 以下",
        6.1,
    )  # one event, though it is also a big cut
    [a] = holder_alerts(
        holder_rows([hf("a", date(2026, 6, 30), 6.1, "SCHEDULE 13G"), hf("b", date(2026, 9, 30), 3.8)])
    )
    assert a.accession == "b"
    assert a.text == "机构减持：FMR LLC 降到 3.8%（5% 以下，事件日 2026-09-30）"


def test_below_five_needs_an_amendment():
    r = newest([hf("a", date(2026, 9, 30), 4.9, "SCHEDULE 13G")])
    assert r.event is None and r.change == "首次申报"


def test_large_cut():
    rows = holder_rows(
        [hf("a", date(2026, 3, 31), 9.1, filer="Vanguard"), hf("b", date(2026, 9, 30), 7.6, filer="Vanguard")]
    )
    assert (rows[0].event, rows[0].change) == ("cut", "9.1% → 7.6%")
    assert holder_alerts(rows)[0].text == "机构减持：Vanguard 9.1% → 7.6%"
    assert [r.filing.accession for r in rows] == ["b", "a"]  # newest first


def test_small_cut_is_not_an_event():
    r = newest([hf("a", date(2026, 3, 31), 9.1), hf("b", date(2026, 9, 30), 8.2)])
    assert r.event is None and r.change == "9.1% → 8.2%"


def test_new_13d_is_activist():
    r = newest([hf("a", date(2026, 9, 30), 6.2, "SCHEDULE 13D", filer="Elliott")])
    assert (r.event, r.change) == ("activist", "激进投资者（13D）")
    assert holder_alerts([r])[0].text == "激进投资者：Elliott 持股 6.2%（13D）"


def test_13g_to_13d_is_activist():
    r = newest([hf("a", date(2026, 3, 31), 5.5, "SC 13G"), hf("b", date(2026, 9, 30), 5.6, "SCHEDULE 13D/A")])
    assert r.event == "activist"


def test_13d_amendment_alone_is_not_activist():
    r = newest(
        [
            hf("a", date(2026, 3, 31), 15.9, "SCHEDULE 13D/A", filer="Access"),
            hf("b", date(2026, 9, 30), 15.8, "SCHEDULE 13D/A", filer="Access"),
        ]
    )
    assert r.event is None


def test_same_holder_by_normalized_name():
    r = newest(
        [hf("a", date(2026, 3, 31), 9.1, filer="FMR LLC"), hf("b", date(2026, 9, 30), 7.0, filer="FMR, LLC.")]
    )
    assert r.previous == 9.1 and r.event == "cut"


def test_none_percent_never_fires():
    rows = holder_rows([hf("a", date(2026, 3, 31), 9.1), hf("b", date(2026, 9, 30), None)])
    assert rows[0].event is None and rows[0].change == "—"
    unread = holder_rows([hf("c", date(2026, 9, 30), None, filer="", parsed=False)])
    assert unread[0].event is None and unread[0].change == "无法读取"
    assert holder_alerts(rows + unread) == ()


# --- real-data fixes ---------------------------------------------------------------------------------------------
def test_parse_reads_the_issuer_cik():
    assert (
        parse_schedule13(
            "NOK", "a", "SCHEDULE 13G/A", date(2026, 11, 5), fixture("schedule13g_nok.xml")
        ).issuer_cik
        == 924613
    )
    assert (
        parse_schedule13(
            "DOCN", "b", "SCHEDULE 13D/A", date(2026, 8, 6), fixture("schedule13d_docn.xml")
        ).issuer_cik
        == 1582961
    )


def test_filing_about_another_company_is_left_out(store):
    # Robinhood (HOOD, CIK 1783879) filed as a holder of its own fund: EDGAR lists it under HOOD's CIK.
    hood = Filing(
        "HOOD",
        1783879,
        "acc-x",
        "SCHEDULE 13G",
        date(2026, 11, 2),
        None,
        "",
        "",
        f"{BASE}/acc-x/xslSCHEDULE_13G_X02/primary_doc.xml",
    )
    store.upsert_filings([hood])
    events = FakeEvents(insider={f"{BASE}/acc-x/primary_doc.xml": fixture("schedule13g_other_issuer.xml")})
    run_holders_update(events, store, ["HOOD"], NOW)
    assert store.holder_filings("HOOD") == []
    assert store.parsed_holder_accessions("HOOD") == {"acc-x"}  # remembered, not downloaded again
    run_holders_update(events, store, ["HOOD"], NOW)
    assert events.insider_calls == 1


def test_handover_to_an_affiliate_is_not_an_exit():
    rows = holder_rows(
        [
            hf("a", date(2026, 3, 13), 0.0, filer="The Vanguard Group"),
            hf("b", date(2026, 3, 31), 7.48, "SCHEDULE 13G", filer="Vanguard Capital Management"),
        ]
    )
    exit_row = next(r for r in rows if r.filing.accession == "a")
    assert (exit_row.event, exit_row.change) == (None, "转由关联机构申报")
    assert holder_alerts(rows) == ()


def test_handover_seen_in_yahoo_holders_is_not_an_exit():
    rows = holder_rows(
        [hf("a", date(2026, 3, 13), 0.0, filer="The Vanguard Group")],
        related=["Vanguard Portfolio Management LLC"],
    )
    assert (rows[0].event, rows[0].change) == (None, "转由关联机构申报")


def test_unrelated_names_do_not_cancel_an_exit():
    rows = holder_rows(
        [hf("a", date(2026, 9, 30), 3.8, filer="FMR LLC")],
        related=["Blackrock Inc.", "Vanguard Capital Management LLC"],
    )
    assert rows[0].event == "below5"


def test_old_holder_table_is_read_again_once(tmp_path):
    import sqlite3

    db = tmp_path / "m.db"
    with sqlite3.connect(db) as c:
        c.execute(
            "CREATE TABLE holder_filings(ticker TEXT, accession TEXT, form TEXT, filed TEXT, event_date TEXT,"
            " filer TEXT, shares REAL, percent REAL, parsed INTEGER, url TEXT, at TEXT, PRIMARY KEY(accession, ticker))"
        )
        c.execute(
            "INSERT INTO holder_filings VALUES ('HOOD','x','SCHEDULE 13G','2026-11-02',NULL,'Robinhood Markets, Inc.',1,12.0,1,'u','t')"
        )
    s = PriceStore(db)
    assert s.parsed_holder_accessions("HOOD") == set()  # cleared: downloaded and checked again
    s.save_holder_filing(
        HolderFiling("HOOD", "y", "SCHEDULE 13G", date(2026, 4, 30), None, "V", 1, 7.5, True, "u", 1783879),
        NOW,
    )
    assert PriceStore(db).parsed_holder_accessions("HOOD") == {"y"}  # a second open keeps the new rows
