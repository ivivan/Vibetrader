from dataclasses import replace
from datetime import date, datetime

import pandas as pd
import pytest

from vibetrader.models import LineState, Split, StockState
from vibetrader.store.sqlite import PriceStore


def bars(*rows):
    """rows: (iso_date, close)"""
    return pd.DataFrame(
        [
            {"date": date.fromisoformat(d), "open": c, "high": c, "low": c, "close": c, "volume": 100.0}
            for d, c in rows
        ]
    )


@pytest.fixture
def store(tmp_path):
    return PriceStore(tmp_path / "m.db")


def test_upsert_and_get_roundtrip(store):
    assert store.upsert_prices("AAPL", bars(("2026-01-02", 100), ("2026-01-05", 101))) == 2
    df = store.get_prices(["AAPL"])
    assert list(df.columns) == ["ticker", "date", "open", "high", "low", "close", "volume"]
    assert df["date"].tolist() == [date(2026, 1, 2), date(2026, 1, 5)]
    assert df["close"].tolist() == [100, 101]


def test_upsert_overwrites_same_date(store):
    store.upsert_prices("AAPL", bars(("2026-01-02", 100)))
    store.upsert_prices("AAPL", bars(("2026-01-02", 105)))
    assert store.get_prices(["AAPL"])["close"].tolist() == [105]


def test_replace_prices_removes_old_rows(store):
    store.upsert_prices("AAPL", bars(("2026-01-02", 100), ("2026-01-05", 101)))
    store.replace_prices("AAPL", bars(("2026-01-05", 50)))
    assert store.get_prices(["AAPL"])["close"].tolist() == [50]


def test_get_prices_filters_tickers_and_dates(store):
    store.upsert_prices("AAPL", bars(("2026-01-02", 1), ("2026-01-05", 2), ("2026-01-06", 3)))
    store.upsert_prices("MSFT", bars(("2026-01-05", 9)))
    df = store.get_prices(["AAPL"], start=date(2026, 1, 3), end=date(2026, 1, 5))
    assert df["close"].tolist() == [2]
    assert set(store.get_prices()["ticker"]) == {"AAPL", "MSFT"}


def test_get_prices_empty_has_columns(store):
    assert list(store.get_prices().columns) == ["ticker", "date", "open", "high", "low", "close", "volume"]


def test_last_date_none_when_empty(store):
    assert store.last_date("AAPL") is None
    store.upsert_prices("AAPL", bars(("2026-01-02", 1), ("2026-01-05", 2)))
    assert store.last_date("AAPL") == date(2026, 1, 5)


def test_splits_roundtrip_and_dedupe(store):
    s = Split("NVDA", date(2024, 6, 10), 10.0)
    store.upsert_splits([s])
    store.upsert_splits([s])
    assert store.get_splits() == [s]
    assert store.get_splits("AAPL") == []


def test_fetch_status_latest_entry(store):
    store.upsert_prices("AAPL", bars(("2026-01-05", 2)))
    store.log_fetch("AAPL", False, "boom", datetime(2026, 1, 5, 17))
    store.log_fetch("AAPL", True, "ok", datetime(2026, 1, 6, 17))
    store.log_fetch("BADX", False, "no data", datetime(2026, 1, 6, 17))
    st = store.fetch_status().set_index("ticker")
    assert st.loc["AAPL", "message"] == "ok" and bool(st.loc["AAPL", "ok"]) is True
    assert st.loc["AAPL", "last_date"] == date(2026, 1, 5)
    assert bool(st.loc["BADX", "ok"]) is False and pd.isna(st.loc["BADX", "last_date"])


def _ev(ticker, y, m, d, est=1.0, rep=None):
    from zoneinfo import ZoneInfo

    from vibetrader.models import EarningsEvent

    return EarningsEvent(ticker, datetime(y, m, d, 16, tzinfo=ZoneInfo("America/New_York")), est, rep, None)


def _filing(ticker, acc, filed, form="8-K"):
    from vibetrader.models import Filing

    return Filing(
        ticker, 1, acc, form, date.fromisoformat(filed), None, "", f"{form} desc", f"https://x/{acc}"
    )


def test_replace_earnings_drops_moved_dates(store):
    store.replace_earnings("AAPL", [_ev("AAPL", 2027, 1, 28), _ev("AAPL", 2026, 11, 2, rep=2.1)])
    store.replace_earnings(
        "AAPL", [_ev("AAPL", 2027, 1, 29), _ev("AAPL", 2026, 11, 2, rep=2.1)]
    )  # date moved
    store.replace_earnings("MSFT", [_ev("MSFT", 2027, 1, 20)])
    e = store.get_earnings(["AAPL"])
    assert [w.date() for w in e["when"]] == [date(2026, 11, 2), date(2027, 1, 29)]
    assert e["when"].iloc[0].tzinfo is not None and e["eps_reported"].iloc[0] == 2.1
    assert set(store.get_earnings()["ticker"]) == {"AAPL", "MSFT"}


def test_filings_upsert_and_filter(store):
    store.upsert_filings([_filing("AAPL", "a1", "2026-11-02"), _filing("AAPL", "a2", "2026-11-05")])
    store.upsert_filings(
        [_filing("AAPL", "a2", "2026-11-05", form="8-K/A"), _filing("MSFT", "m1", "2026-11-04")]
    )
    f = store.get_filings()
    assert f["accession"].tolist() == ["a2", "m1", "a1"]  # newest first
    assert f.set_index("accession").loc["a2", "form"] == "8-K/A"
    assert store.get_filings(["AAPL"], since=date(2026, 11, 3))["accession"].tolist() == ["a2"]
    assert store.get_filings(until=date(2026, 11, 4))["accession"].tolist() == ["m1", "a1"]
    assert list(store.get_filings(["NONE"]).columns)[:3] == ["ticker", "cik", "accession"]


def test_share_classes_keep_their_own_filings(store):
    # GOOGL and GOOG share one CIK, so SEC returns the same accession numbers for both
    store.upsert_filings([_filing("GOOGL", "g1", "2026-11-02"), _filing("GOOG", "g1", "2026-11-02")])
    assert store.get_filings(["GOOGL"])["accession"].tolist() == ["g1"]
    assert store.get_filings(["GOOG"])["accession"].tolist() == ["g1"]


def test_old_filings_schema_is_upgraded(tmp_path):
    import sqlite3

    db = tmp_path / "old.db"
    with sqlite3.connect(db) as c:  # schema from before the fix: accession alone was the key
        c.execute(
            "CREATE TABLE filings(ticker TEXT, cik INTEGER, accession TEXT PRIMARY KEY, form TEXT, filed TEXT, "
            "report_date TEXT, items TEXT, description TEXT, url TEXT)"
        )
    store = PriceStore(db)
    store.upsert_filings([_filing("GOOGL", "g1", "2026-11-02"), _filing("GOOG", "g1", "2026-11-02")])
    assert len(store.get_filings()) == 2


def _fact(item, value, end="2026-06-30"):
    from vibetrader.models import Fact

    return Fact("RKLB", 1, item, value, date.fromisoformat(end), "10-Q", "a1", date(2026, 8, 8), "Tag")


def test_facts_replace_and_get(store):
    store.replace_facts("RKLB", [_fact("cash", 1.0), _fact("debt", 2.0)])
    store.replace_facts("RKLB", [_fact("cash", 3.0)])  # a refetch replaces the old set
    got = store.get_facts("RKLB")
    assert [(f.item, f.value) for f in got] == [("cash", 3.0)]
    assert got[0].period_end == date(2026, 6, 30) and got[0].period_start is None
    assert store.get_facts("NONE") == []


def test_last_ok_fetch(store):
    assert store.last_ok_fetch("RKLB facts") is None
    store.log_fetch("RKLB facts", True, "ok", datetime(2026, 8, 1, 9))
    store.log_fetch("RKLB facts", False, "boom", datetime(2026, 8, 2, 9))
    assert store.last_ok_fetch("RKLB facts") == datetime(2026, 8, 1, 9)


def test_account_snapshot_upsert_keeps_one_row_per_day(tmp_path):
    from datetime import date

    s = PriceStore(tmp_path / "m.db")
    assert s.account_snapshots().empty
    s.save_account_snapshot(date(2026, 1, 5), 100.0, 10.0, 90.0)
    s.save_account_snapshot(date(2026, 1, 5), 120.0, 10.0, 110.0)  # same day, later numbers
    s.save_account_snapshot(date(2026, 1, 6), 130.0, 10.0, 120.0)
    df = s.account_snapshots()
    assert list(df.columns) == ["date", "total", "cash", "invested"]
    assert list(df["date"]) == [date(2026, 1, 5), date(2026, 1, 6)] and list(df["total"]) == [120.0, 130.0]


def test_focus_snapshot_round_trip(tmp_path):
    s = PriceStore(tmp_path / "m.db")
    rows = [
        StockState(
            "A",
            True,
            10.0,
            "基准区间",
            12.0,
            "继续持有",
            "—",
            (LineState("thesis_broken", "X", "near", True, 2),),
        ),
        StockState("B", False, 5.0, None, None, "—", "—", None),
    ]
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
    snaps = s.focus_snapshots()
    assert list(snaps["ticker"]) == ["A", "A"]
    assert list(snaps["date"]) == [date(2026, 12, 17), date(2026, 12, 18)]


def test_focus_snapshot_nan_as_none(tmp_path):
    s = PriceStore(tmp_path / "m.db")
    s.save_focus_snapshot(
        date(2026, 12, 17), [StockState("A", True, float("nan"), None, float("nan"), "—", "—", ())]
    )
    _, [row] = s.focus_snapshot_before(date(2026, 12, 18))
    assert row.close is None and row.weighted is None


def test_focus_snapshot_keeps_holder_alerts(tmp_path):
    from vibetrader.models import HolderAlert

    s = PriceStore(tmp_path / "m.db")
    alert = HolderAlert("acc-1", "机构减持：FMR LLC 降到 3.8%（5% 以下）")
    rows = [
        StockState("A", True, 10.0, "基准区间", 12.0, "继续持有", "—", (), (alert,)),
        StockState("B", True, 10.0, "基准区间", 12.0, "继续持有", "—", (), ()),
        StockState("C", True, 10.0, "基准区间", 12.0, "继续持有", "—", ()),  # None: not known
    ]
    s.save_focus_snapshot(date(2026, 12, 17), rows)
    assert s.focus_snapshot_before(date(2026, 12, 18)) == (date(2026, 12, 17), rows)


def test_old_focus_snapshot_table_gains_holder_alerts_column(tmp_path):
    import sqlite3

    db = tmp_path / "m.db"
    with sqlite3.connect(db) as c:
        c.execute(
            "CREATE TABLE focus_snapshots(date TEXT, ticker TEXT, held INTEGER, close REAL, band TEXT,"
            " weighted REAL, review TEXT, move TEXT, lines TEXT, PRIMARY KEY(date, ticker))"
        )
        c.execute(
            "INSERT INTO focus_snapshots VALUES ('2026-12-17','A',1,10.0,'基准区间',12.0,'继续持有','—','[]')"
        )
    s = PriceStore(db)
    [row] = s.focus_snapshot_before(date(2026, 12, 18))[1]
    assert row.holder_alerts is None
