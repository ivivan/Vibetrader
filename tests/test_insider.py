from datetime import date, datetime, timedelta

import pytest

from vibetrader.market.events import FakeEvents
from vibetrader.market.insider import parse_form4, raw_form4_url
from vibetrader.models import Filing, InsiderTrade
from vibetrader.store.sqlite import PriceStore
from vibetrader.update import run_insider_update


def form4(
    symbol="OKLO",
    plan="<aff10b5One>1</aff10b5One>",
    rows=None,
    owner="Jane Doe",
    rel="<isOfficer>1</isOfficer><officerTitle>CEO</officerTitle>",
):
    if rows is None:
        rows = [("2026-12-10", "S", "10000", "55.5")]
    txs = "".join(
        f"""<nonDerivativeTransaction>
          <securityTitle><value>Common Stock</value></securityTitle>
          <transactionDate><value>{d}</value></transactionDate>
          <transactionCoding><transactionFormType>4</transactionFormType><transactionCode>{c}</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>{n}</value></transactionShares>
            <transactionPricePerShare><value>{p}</value></transactionPricePerShare>
            <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode>
          </transactionAmounts>
        </nonDerivativeTransaction>"""
        for d, c, n, p in rows
    )
    return f"""<?xml version="1.0"?>
    <ownershipDocument>
      <schemaVersion>X0508</schemaVersion>
      <documentType>4</documentType>
      {plan}
      <issuer><issuerCik>0001849056</issuerCik><issuerName>Oklo Inc.</issuerName>
        <issuerTradingSymbol>{symbol}</issuerTradingSymbol></issuer>
      <reportingOwner>
        <reportingOwnerId><rptOwnerCik>1</rptOwnerCik><rptOwnerName>{owner}</rptOwnerName></reportingOwnerId>
        <reportingOwnerRelationship>{rel}</reportingOwnerRelationship>
      </reportingOwner>
      <nonDerivativeTable>{txs}</nonDerivativeTable>
    </ownershipDocument>"""


FILED = date(2026, 12, 12)


def test_parse_open_market_sale():
    [t] = parse_form4("OKLO", "acc-1", FILED, form4())
    assert t == InsiderTrade(
        "OKLO", "acc-1", 0, FILED, date(2026, 12, 10), "Jane Doe", "CEO", "S", 10000.0, 55.5, True
    )


def test_plan_box_unticked_is_false():
    [t] = parse_form4("OKLO", "acc-1", FILED, form4(plan="<aff10b5One>0</aff10b5One>"))
    assert t.planned is False


def test_missing_plan_box_is_none():
    [t] = parse_form4("OKLO", "acc-1", FILED, form4(plan=""))
    assert t.planned is None


def test_director_role_and_missing_price():
    xml = form4(rel="<isDirector>1</isDirector>", rows=[("2026-12-10", "G", "500", "")])
    [t] = parse_form4("OKLO", "acc-1", FILED, xml)
    assert t.role == "Director" and t.price is None and t.code == "G"


def test_lines_numbered_in_order():
    rows = [("2026-12-10", "S", "100", "50"), ("2026-12-11", "S", "200", "51")]
    trades = parse_form4("OKLO", "acc-1", FILED, form4(rows=rows))
    assert [(t.line, t.shares) for t in trades] == [(0, 100.0), (1, 200.0)]


def test_only_derivative_rows_gives_nothing():
    assert parse_form4("OKLO", "acc-1", FILED, form4(rows=[])) == []


def test_other_issuer_gives_nothing():
    assert parse_form4("OKLO", "acc-1", FILED, form4(symbol="NVDA")) == []


def test_raw_url_drops_stylesheet_folder():
    base = "https://www.sec.gov/Archives/edgar/data/1849056/000214768026000026"
    assert raw_form4_url(f"{base}/xslF345X06/wk-form4_1.xml") == f"{base}/wk-form4_1.xml"
    assert raw_form4_url(f"{base}/wk-form4_1.xml") == f"{base}/wk-form4_1.xml"


# --- store --------------------------------------------------------------------------------------------------
@pytest.fixture
def store(tmp_path):
    return PriceStore(tmp_path / "m.db")


NOW = datetime(2026, 12, 16, 18, 0)


def test_store_marks_empty_filing_parsed(store):
    store.save_insider("acc-0", "OKLO", [], NOW)
    assert store.parsed_insider("OKLO") == {"acc-0"}
    assert store.get_insider("OKLO", date(2026, 1, 1)).empty


def test_store_round_trip(store):
    trades = parse_form4("OKLO", "acc-1", FILED, form4(plan=""))
    store.save_insider("acc-1", "OKLO", trades, NOW)
    df = store.get_insider("OKLO", date(2026, 12, 1))
    assert list(df["code"]) == ["S"] and df.iloc[0]["trade_date"] == date(2026, 12, 10)
    assert df.iloc[0]["planned"] is None
    assert store.get_insider("OKLO", date(2026, 12, 11)).empty  # since filters on trade date


def test_get_insider_drops_amendment_duplicates(store):
    store.upsert_filings([filing("acc-1", FILED), filing("acc-2", date(2026, 12, 14), "4/A")])
    store.save_insider("acc-1", "OKLO", parse_form4("OKLO", "acc-1", FILED, form4()), NOW)
    store.save_insider("acc-2", "OKLO", parse_form4("OKLO", "acc-2", date(2026, 12, 14), form4()), NOW)
    df = store.get_insider("OKLO", date(2026, 12, 1))
    assert len(df) == 1 and df.iloc[0]["accession"] == "acc-2"


# --- update -------------------------------------------------------------------------------------------------
TODAY = date(2026, 12, 16)
BASE = "https://www.sec.gov/Archives/edgar/data/1849056"


def filing(acc: str, filed: date, form: str = "4") -> Filing:
    return Filing(
        "OKLO",
        1849056,
        acc,
        form,
        filed,
        None,
        "",
        "Insider transaction (Form 4)",
        f"{BASE}/{acc}/xslF345X06/f.xml",
    )


def test_insider_update_skips_parsed_and_old(store):
    store.upsert_filings(
        [
            filing("acc-1", TODAY - timedelta(days=4)),
            filing("acc-old", TODAY - timedelta(days=100)),
            filing("acc-k", TODAY, "8-K"),
        ]
    )
    events = FakeEvents(insider={f"{BASE}/acc-1/f.xml": form4()})
    report = run_insider_update(events, store, ["OKLO"], TODAY, NOW)
    assert events.insider_calls == 1
    assert report.results[0].ticker == "OKLO insider" and report.results[0].ok
    assert len(store.get_insider("OKLO", TODAY - timedelta(days=90))) == 1
    run_insider_update(events, store, ["OKLO"], TODAY, NOW)
    assert events.insider_calls == 1  # already parsed: not downloaded again


def test_insider_update_one_bad_filing_continues(store):
    store.upsert_filings(
        [filing("acc-bad", TODAY - timedelta(days=2)), filing("acc-1", TODAY - timedelta(days=3))]
    )
    events = FakeEvents(insider={f"{BASE}/acc-1/f.xml": form4()})  # acc-bad is missing → raises
    report = run_insider_update(events, store, ["OKLO"], TODAY, NOW)
    assert not report.results[0].ok and "acc-bad" in report.results[0].message
    assert store.parsed_insider("OKLO") == {"acc-1"}


def test_insider_update_without_sec_does_nothing(store):
    assert run_insider_update(None, store, ["OKLO"], TODAY, NOW).results == []


def test_identical_trades_in_two_plain_filings_both_count(store):
    """Two real, identical sales filed in two ordinary Form 4s are two trades; only a 4/A repeats a filing."""
    store.upsert_filings([filing("acc-1", FILED), filing("acc-2", date(2026, 12, 14))])
    store.save_insider("acc-1", "OKLO", parse_form4("OKLO", "acc-1", FILED, form4()), NOW)
    store.save_insider("acc-2", "OKLO", parse_form4("OKLO", "acc-2", date(2026, 12, 14), form4()), NOW)
    assert len(store.get_insider("OKLO", date(2026, 12, 1))) == 2


def test_identical_lines_in_one_filing_both_count(store):
    rows = [("2026-12-10", "S", "100", "50"), ("2026-12-10", "S", "100", "50")]
    store.save_insider("acc-1", "OKLO", parse_form4("OKLO", "acc-1", FILED, form4(rows=rows)), NOW)
    assert len(store.get_insider("OKLO", date(2026, 12, 1))) == 2


def test_one_filing_parsed_under_two_tickers(store):
    store.save_insider("acc-1", "OKLO", [], NOW)
    store.save_insider("acc-1", "CRCL", [], NOW)
    assert store.parsed_insider("OKLO") == {"acc-1"} and store.parsed_insider("CRCL") == {"acc-1"}


def test_old_parsed_table_is_upgraded(tmp_path):
    import sqlite3

    db = tmp_path / "market.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE insider_parsed(accession TEXT PRIMARY KEY, ticker TEXT, at TEXT)")
        c.execute("INSERT INTO insider_parsed VALUES ('acc-1', 'OKLO', '2026-12-16T18:00:00')")
    s = PriceStore(db)
    assert s.parsed_insider("OKLO") == {"acc-1"}
    s.save_insider("acc-1", "CRCL", [], NOW)
    assert s.parsed_insider("OKLO") == {"acc-1"} and s.parsed_insider("CRCL") == {"acc-1"}


def test_joint_filing_names_every_owner():
    xml = form4().replace(
        "</reportingOwner>",
        "</reportingOwner><reportingOwner><reportingOwnerId><rptOwnerCik>2</rptOwnerCik>"
        "<rptOwnerName>Fund LP</rptOwnerName></reportingOwnerId>"
        "<reportingOwnerRelationship><isTenPercentOwner>1</isTenPercentOwner></reportingOwnerRelationship>"
        "</reportingOwner>",
        1,
    )
    [t] = parse_form4("OKLO", "acc-1", FILED, xml)
    assert t.owner == "Jane Doe、Fund LP" and t.role == "CEO"
