from datetime import date
from pathlib import Path

from vibetrader.market.holders import normalize_name, parse_schedule13, raw_xml_url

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
