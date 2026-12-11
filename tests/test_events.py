from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from vibetrader.config import Settings, load_user_settings, sec_contact
from vibetrader.market.events import (
    describe_filing,
    earnings_timing,
    parse_earnings,
    parse_submissions,
    ticker_cik_map,
)

ET = ZoneInfo("America/New_York")


def test_parse_earnings_from_yfinance_frame():
    idx = pd.DatetimeIndex(
        [datetime(2027, 1, 28, 16, tzinfo=ET), datetime(2026, 11, 2, 16, tzinfo=ET)], name="Earnings Date"
    )
    df = pd.DataFrame(
        {"EPS Estimate": [2.92, 1.98], "Reported EPS": [np.nan, 2.10], "Surprise(%)": [np.nan, 5.80]},
        index=idx,
    )
    ev = parse_earnings("AAPL", df)
    assert [e.when.date() for e in ev] == [date(2027, 1, 28), date(2026, 11, 2)]
    assert ev[0].eps_estimate == 2.92 and ev[0].eps_reported is None and ev[0].surprise_pct is None
    assert ev[1].surprise_pct == 5.80 and ev[1].ticker == "AAPL"


def test_parse_earnings_none_or_empty():
    assert parse_earnings("SPY", None) == []
    assert parse_earnings("SPY", pd.DataFrame()) == []


def test_earnings_timing():
    assert earnings_timing(datetime(2027, 1, 28, 16, 0, tzinfo=ET)) == "after close"
    assert earnings_timing(datetime(2027, 1, 28, 7, 0, tzinfo=ET)) == "before open"
    assert earnings_timing(datetime(2027, 1, 28, 12, 0, tzinfo=ET)) == "during market"


def test_ticker_cik_map_normalizes_share_classes():
    m = ticker_cik_map(
        {
            "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple"},
            "1": {"cik_str": 1067983, "ticker": "BRK-B", "title": "Berkshire"},
            "2": {"cik_str": 1, "ticker": "abc.d", "title": "X"},
        }
    )
    assert m["AAPL"] == 320193 and m["BRK-B"] == 1067983 and m["ABC-D"] == 1


SUBMISSIONS = {
    "cik": "320193",
    "filings": {
        "recent": {
            "accessionNumber": [
                "0000320193-26-000101",
                "0000320193-26-000100",
                "0000320193-26-000090",
                "0000320193-25-000010",
            ],
            "filingDate": ["2026-11-03", "2026-11-02", "2026-10-15", "2025-01-02"],
            "reportDate": ["2026-09-27", "2026-11-02", "", ""],
            "form": ["10-K", "8-K", "S-8", "4"],
            "items": ["", "2.02,9.01", "", ""],
            "primaryDocument": ["aapl-20260927.htm", "a8-k.htm", "s8.htm", "xslF345X05/wk-form4.xml"],
            "primaryDocDescription": ["10-K", "8-K", "S-8", "FORM 4"],
        }
    },
}


def test_parse_submissions_filters_forms_and_dates():
    f = parse_submissions("AAPL", 320193, SUBMISSIONS, since=date(2026, 1, 1))
    assert [x.form for x in f] == ["10-K", "8-K"]  # S-8 not tracked; the Form 4 is older than `since`
    k8 = f[1]
    assert k8.filed == date(2026, 11, 2) and k8.items == "2.02,9.01"
    assert k8.url == "https://www.sec.gov/Archives/edgar/data/320193/000032019326000100/a8-k.htm"
    assert f[0].report_date == date(2026, 9, 27) and k8.accession == "0000320193-26-000100"
    assert "Results of operations" in k8.description


def test_describe_filing():
    assert (
        describe_filing("8-K", "2.02,9.01") == "Current report: Results of operations (2.02), Exhibits (9.01)"
    )
    assert describe_filing("4", "") == "Insider transaction (Form 4)"
    assert describe_filing("10-Q/A", "") == "Quarterly report (amended)"
    assert describe_filing("8-K", "9.99") == "Current report: Item 9.99"


def test_sec_contact(tmp_path):
    s = Settings(tmp_path)
    assert sec_contact(load_user_settings(s.settings_path)) is None  # no file
    s.settings_path.write_text('[sec]\ncontact = "Your Name your.email@example.com"\n', encoding="utf-8")
    assert sec_contact(load_user_settings(s.settings_path)) is None  # placeholder
    s.settings_path.write_text('[sec]\ncontact = "  Jo Trader jo@mail.test  "\n', encoding="utf-8")
    assert sec_contact(load_user_settings(s.settings_path)) == "Jo Trader jo@mail.test"


def _write(tmp_path, text):
    s = Settings(tmp_path)
    s.settings_path.write_text(text, encoding="utf-8")
    return s.settings_path


def test_malformed_settings_do_not_crash(tmp_path):
    from vibetrader.config import sec_setup_problem

    p = _write(tmp_path, "[sec]\ncontact = Jo jo@mail.test\n")  # missing quotes
    assert sec_contact(load_user_settings(p)) is None
    assert "not valid" in sec_setup_problem(p)
    p = _write(tmp_path, 'sec = "oops"\n')  # wrong type
    assert sec_contact(load_user_settings(p)) is None


def test_non_ascii_contact_rejected_with_reason(tmp_path):
    from vibetrader.config import sec_setup_problem

    p = _write(tmp_path, '[sec]\ncontact = "张三 zhang@mail.test"\n')
    assert sec_contact(load_user_settings(p)) is None
    assert "English letters" in sec_setup_problem(p)


def test_setup_problem_none_when_configured(tmp_path):
    from vibetrader.config import sec_setup_problem

    assert "not found" in sec_setup_problem(Settings(tmp_path).settings_path)
    assert sec_setup_problem(_write(tmp_path, '[sec]\ncontact = "Jo jo@mail.test"\n')) is None


def test_sec_map_failure_not_retried_and_paced(monkeypatch):
    import urllib.error

    import pytest

    from vibetrader.market import events as ev

    calls, sleeps = [], []

    def refuse(req, timeout):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)

    monkeypatch.setattr(ev.urllib.request, "urlopen", refuse)
    monkeypatch.setattr(ev.time, "sleep", sleeps.append)
    sec = ev.SecFilings("Jo jo@mail.test")
    for t in ["AAPL", "MSFT", "NVDA"]:
        with pytest.raises(urllib.error.HTTPError):
            sec.filings(t, date(2026, 1, 1))
    assert len(calls) == 1  # the ticker map is not re-downloaded for every ticker after a refusal
    assert len(sleeps) == 1  # and even the failed request was followed by the fair-use pause


def test_earnings_without_time_of_day():
    assert earnings_timing(datetime(2027, 1, 28, 0, 0, tzinfo=ET)) == "time not announced"


def test_submission_text_url_and_user_agent(monkeypatch):
    import io

    from vibetrader.market import events as ev

    seen = []

    def fake(req, timeout):
        seen.append((req.full_url, req.get_header("User-agent")))
        return io.BytesIO(b"<SEC-DOCUMENT>")

    monkeypatch.setattr(ev.urllib.request, "urlopen", fake)
    monkeypatch.setattr(ev.time, "sleep", lambda s: None)
    text = ev.SecFilings("Jo jo@mail.test").submission_text(1819994, "0001819994-26-000073")
    assert text == "<SEC-DOCUMENT>"
    assert seen[0][0] == (
        "https://www.sec.gov/Archives/edgar/data/1819994/000181999426000073/0001819994-26-000073.txt"
    )
    assert "jo@mail.test" in seen[0][1]
