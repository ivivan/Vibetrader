from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from vibetrader.market.sentiment import (
    FakeSentiment,
    FakeSupply,
    llama_id,
    parse_llama_history,
    parse_yahoo,
)
from vibetrader.models import Sentiment
from vibetrader.store.sqlite import PriceStore
from vibetrader.update import run_sentiment_update, run_supply_update

DAY = date(2026, 12, 16)
NOW = datetime(2026, 12, 16, 18, 0)


@pytest.fixture
def store(tmp_path):
    return PriceStore(tmp_path / "market.db")


def snap(**kw) -> Sentiment:
    base = {
        "ticker": "HOOD",
        "date": DAY,
        "target_mean": 119.3,
        "target_high": 170.0,
        "target_low": 59.0,
        "analysts": 24,
        "short_pct": 0.052,
        "short_date": date(2026, 11, 28),
        "revisions_up": 4,
        "revisions_down": 20,
        "eps_now": 2.90,
        "eps_30d": 2.93,
    }
    base.update(kw)
    return Sentiment(**base)


def test_parse_yahoo():
    revisions = pd.DataFrame(
        {"upLast30days": [4, 1], "downLast30days": [20, 3]}, index=pd.Index(["0y", "+1y"], name="period")
    )
    s = parse_yahoo(
        "hood",
        DAY,
        {"current": 64.6, "mean": 119.3, "high": 170.0, "low": 59.0},
        {"numberOfAnalystOpinions": 24, "shortPercentOfFloat": 0.052, "dateShortInterest": 1795996800},
        revisions,
    )
    assert s.ticker == "HOOD" and s.target_mean == 119.3 and s.analysts == 24
    assert s.short_pct == 0.052 and s.short_date == date(2026, 11, 30)
    assert (s.revisions_up, s.revisions_down) == (1, 3)  # next fiscal year
    assert (s.eps_now, s.eps_30d) == (None, None)  # no trend given


def test_parse_yahoo_reads_next_year_trend():
    trend = pd.DataFrame(
        {"current": [2.08, 2.8995], "30daysAgo": [2.09, 2.9265]}, index=pd.Index(["0y", "+1y"], name="period")
    )
    s = parse_yahoo("HOOD", DAY, None, None, None, trend)
    assert (s.eps_now, s.eps_30d) == (2.8995, 2.9265)


def test_store_adds_eps_columns_to_an_old_table(tmp_path):
    import sqlite3

    db = tmp_path / "market.db"
    with sqlite3.connect(db) as c:
        c.execute(
            "CREATE TABLE sentiment(ticker TEXT, date TEXT, target_mean REAL, target_high REAL, target_low REAL, "
            "analysts INTEGER, short_pct REAL, short_date TEXT, revisions_up INTEGER, revisions_down INTEGER, "
            "PRIMARY KEY(ticker, date))"
        )
        c.execute("INSERT INTO sentiment VALUES ('HOOD','2026-12-15',119.3,170,59,24,0.052,NULL,1,4)")
    store = PriceStore(db)
    old = store.latest_sentiment("HOOD")
    assert old.revisions_down == 4 and old.eps_now is None and old.eps_30d is None
    store.save_sentiment(snap())
    assert store.latest_sentiment("HOOD") == snap()


def test_parse_yahoo_missing_pieces_are_none():
    s = parse_yahoo("X", DAY, None, {"shortPercentOfFloat": "nan"}, pd.DataFrame())
    assert s.target_mean is None and s.short_pct is None and s.revisions_up is None and s.analysts is None


def test_llama_id_picks_largest_match():
    listing = {
        "peggedAssets": [
            {"id": "2", "symbol": "USDC", "circulating": {"peggedUSD": 69e9}},
            {"id": "99", "symbol": "usdc", "circulating": {"peggedUSD": 1e6}},
            {"id": "1", "symbol": "USDT", "circulating": {"peggedUSD": 180e9}},
        ]
    }
    assert llama_id(listing, "USDC") == "2" and llama_id(listing, "DAI") is None


def test_parse_llama_history():
    doc = {"tokens": [{"date": "1797292800", "circulating": {"peggedUSD": 69.61e9}}, {"date": "x"}]}
    assert parse_llama_history(doc) == [(date(2026, 12, 15), 69.61e9)]


def test_store_sentiment_latest_and_rerun_replaces(store):
    store.save_sentiment(snap(date=DAY - timedelta(days=1), target_mean=100.0))
    store.save_sentiment(snap(target_mean=110.0))
    store.save_sentiment(snap(target_mean=119.3))  # same day: replaced
    assert store.latest_sentiment("HOOD") == snap()
    assert store.latest_sentiment("CRCL") is None


def test_store_series(store):
    store.save_series("USDC supply", [(DAY, 69e9), (DAY - timedelta(days=1), 70e9)])
    s = store.get_series("USDC supply")
    assert list(s.index) == [DAY - timedelta(days=1), DAY] and s.iloc[-1] == 69e9
    assert store.get_series("DAI supply").empty


def test_sentiment_update_stores_and_logs(store):
    fake = FakeSentiment({"HOOD": snap()}, fail={"CRCL"})
    report = run_sentiment_update(fake, store, ["HOOD", "CRCL"], DAY, NOW)
    assert [(r.ticker, r.ok) for r in report.results] == [("HOOD sentiment", True), ("CRCL sentiment", False)]
    assert store.latest_sentiment("HOOD") == snap()


def test_supply_update(store):
    fake = FakeSupply({"USDC": [(DAY, 69e9)]}, fail={"DAI"})
    report = run_supply_update(fake, store, ["USDC", "DAI"], NOW)
    assert [(r.ticker, r.ok) for r in report.results] == [("USDC supply", True), ("DAI supply", False)]
    assert store.get_series("USDC supply").iloc[-1] == 69e9


def test_no_providers_no_rows(store):
    assert run_sentiment_update(None, store, ["HOOD"], DAY, NOW).results == []
    assert run_supply_update(None, store, ["USDC"], NOW).results == []
