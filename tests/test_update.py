from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from vibetrader.config import HISTORY_DAYS
from vibetrader.market.provider import FakeProvider
from vibetrader.models import Action, Split, Trade
from vibetrader.store.sqlite import PriceStore
from vibetrader.update import run_update, tickers_to_update

NOW = datetime(2026, 1, 9, 17)
TODAY = date(2026, 1, 9)
START = date(2026, 1, 1)


def daily(start: date, end: date, close=100.0) -> pd.DataFrame:
    days = pd.bdate_range(start, end).date
    return pd.DataFrame(
        {"date": days, "open": close, "high": close, "low": close, "close": close, "volume": 1.0}
    )


@pytest.fixture
def store(tmp_path):
    return PriceStore(tmp_path / "m.db")


def test_first_run_backfills_from_start(store):
    fp = FakeProvider({"AAPL": daily(START, TODAY)})
    rep = run_update(fp, store, {"AAPL": START}, TODAY, NOW)
    assert fp.calls == [("AAPL", START, TODAY)]
    assert rep.results[0].ok and rep.results[0].rows == 7
    assert store.last_date("AAPL") == TODAY


def test_first_run_with_old_splits_is_plain_backfill(store):
    old = Split("AAPL", date(2020, 8, 31), 4.0)
    fp = FakeProvider({"AAPL": daily(START, TODAY)}, splits={"AAPL": [old]})
    rep = run_update(fp, store, {"AAPL": START}, TODAY, NOW)
    assert "split" not in rep.results[0].message and rep.results[0].rows == 7
    assert store.get_splits("AAPL") == [old]


def test_second_run_fetches_from_last_stored_day(store):
    store.upsert_prices("AAPL", daily(date(2026, 1, 2), date(2026, 1, 5)))
    fp = FakeProvider({"AAPL": daily(START, TODAY)})
    rep = run_update(fp, store, {"AAPL": date(2026, 1, 2)}, TODAY, NOW)
    assert fp.calls == [("AAPL", date(2026, 1, 5), TODAY)]  # overlaps the last stored day
    assert store.last_date("AAPL") == TODAY
    assert rep.results[0].rows == 4  # only genuinely new days are counted


def test_up_to_date(store):
    store.upsert_prices("AAPL", daily(date(2026, 1, 2), TODAY))
    fp = FakeProvider({"AAPL": daily(START, TODAY)})
    rep = run_update(fp, store, {"AAPL": date(2026, 1, 2)}, TODAY, NOW)
    assert rep.results[0].message == "up to date" and rep.results[0].ok


def test_weekend_run_is_up_to_date_not_failed(store):
    store.upsert_prices("AAPL", daily(date(2026, 1, 2), TODAY))  # through Friday
    fp = FakeProvider({"AAPL": daily(START, TODAY)})
    rep = run_update(fp, store, {"AAPL": date(2026, 1, 2)}, date(2026, 1, 10), NOW)  # Saturday
    assert rep.failed == [] and rep.results[0].message == "up to date"


def test_partial_bar_corrected_next_run(store):
    store.upsert_prices("AAPL", daily(date(2026, 1, 2), date(2026, 1, 8)))
    store.upsert_prices("AAPL", daily(TODAY, TODAY, close=50))  # stored mid-session
    run_update(FakeProvider({"AAPL": daily(START, TODAY)}), store, {"AAPL": date(2026, 1, 2)}, TODAY, NOW)
    assert store.get_prices(["AAPL"], start=TODAY)["close"].tolist() == [100]


def test_earlier_start_backfills_history(store):
    store.upsert_prices("AAPL", daily(date(2026, 1, 6), TODAY))
    fp = FakeProvider({"AAPL": daily(START, TODAY)})
    run_update(fp, store, {"AAPL": START}, TODAY, NOW)
    assert store.get_prices(["AAPL"])["date"].min() == date(2026, 1, 1)
    assert ("AAPL", START, date(2026, 1, 5)) in fp.calls


def test_unknown_ticker_first_run_fails(store):
    rep = run_update(FakeProvider({}), store, {"TYPO": START}, TODAY, NOW)
    assert [r.ticker for r in rep.failed] == ["TYPO"]


class FlakyBars(FakeProvider):
    """daily_bars fails on the first call only."""

    def daily_bars(self, ticker, start, end):
        if not self.calls:
            self.calls.append((ticker, start, end))
            raise RuntimeError("yahoo hiccup")
        return super().daily_bars(ticker, start, end)


def test_failed_refetch_after_split_retries_next_run(store):
    store.upsert_prices("AAPL", daily(START, date(2026, 1, 5), close=400))
    split = Split("AAPL", date(2026, 1, 7), 4.0)
    fp = FlakyBars({"AAPL": daily(START, TODAY, close=100)}, splits={"AAPL": [split]})
    assert run_update(fp, store, {"AAPL": START}, TODAY, NOW).failed
    assert store.get_splits("AAPL") == []  # not recorded until prices are replaced
    rep = run_update(fp, store, {"AAPL": START}, TODAY, NOW)
    assert "split" in rep.results[0].message
    assert set(store.get_prices(["AAPL"])["close"]) == {100}


def test_new_split_triggers_full_refetch(store):
    store.upsert_prices("AAPL", daily(START, date(2026, 1, 5), close=400))
    split = Split("AAPL", date(2026, 1, 7), 4.0)
    fp = FakeProvider({"AAPL": daily(START, TODAY, close=100)}, splits={"AAPL": [split]})
    rep = run_update(fp, store, {"AAPL": START}, TODAY, NOW)
    assert fp.calls == [("AAPL", START, TODAY)]
    assert "split" in rep.results[0].message
    assert set(store.get_prices(["AAPL"])["close"]) == {100}
    assert store.get_splits("AAPL") == [split]
    # next run: split known, incremental again
    fp2 = FakeProvider({"AAPL": daily(START, TODAY)}, splits={"AAPL": [split]})
    run_update(fp2, store, {"AAPL": START}, TODAY + timedelta(days=3), NOW)
    assert fp2.calls[0][1] == TODAY  # back to incremental (overlapping last stored day)


def test_failing_ticker_does_not_stop_others(store):
    fp = FakeProvider({"AAPL": daily(START, TODAY)}, fail={"BADX"})
    rep = run_update(fp, store, {"BADX": START, "AAPL": START}, TODAY, NOW)
    assert [r.ticker for r in rep.failed] == ["BADX"]
    assert store.last_date("AAPL") == TODAY
    assert store.fetch_status().set_index("ticker").loc["BADX", "ok"] is False


def test_tickers_to_update_starts():
    trades = [
        Trade(date(2025, 3, 1), Action.DEPOSIT, None, None, None, 1000),
        Trade(date(2024, 3, 2), Action.BUY, "AAPL", 1, 1, None),
        Trade(date(2025, 5, 2), Action.BUY, "AAPL", 1, 1, None),
        Trade(date(2025, 12, 20), Action.BUY, "MSFT", 1, 1, None),  # recent buy
    ]
    floor = TODAY - timedelta(days=HISTORY_DAYS)
    starts = tickers_to_update(trades, ["MSFT", "AMZN"], TODAY)
    assert starts["AAPL"] == date(2024, 3, 2)  # older than the history floor: from first trade
    assert starts["MSFT"] == floor  # recent buy still gets enough history for indicators
    assert starts["AMZN"] == floor
    assert starts["SPY"] == starts["QQQ"] == date(2024, 3, 2)  # earliest of all starts


def test_tickers_to_update_no_trades():
    floor = TODAY - timedelta(days=HISTORY_DAYS)
    assert tickers_to_update([], [], TODAY) == dict.fromkeys(["SPY", "QQQ", "^TNX", "^IRX", "^VIX"], floor)


def test_history_days_covers_200_day_average():
    assert HISTORY_DAYS >= 300  # ~200 trading days plus holidays


# --- events -----------------------------------------------------------------------------------------------

from zoneinfo import ZoneInfo

from vibetrader.market.events import FakeEvents
from vibetrader.models import EarningsEvent, Filing
from vibetrader.update import SEC_SETUP_MESSAGE, run_events_update

ET = ZoneInfo("America/New_York")


def _ev(t, d):
    return EarningsEvent(
        t, datetime.combine(d, datetime.min.time(), tzinfo=ET).replace(hour=16), 1.0, None, None
    )


def _f(t, acc, filed):
    return Filing(t, 1, acc, "8-K", filed, None, "", "Current report", "https://x")


def test_events_update_stores_earnings_and_filings(store):
    ev = FakeEvents(
        earnings={"AAPL": [_ev("AAPL", date(2026, 1, 29))]},
        filings={"AAPL": [_f("AAPL", "a1", date(2025, 11, 1)), _f("AAPL", "old", date(2024, 1, 1))]},
    )
    rep = run_events_update(ev, ev, store, ["AAPL"], TODAY, NOW)
    assert rep.failed == []
    assert [r.ticker for r in rep.results] == ["AAPL earnings", "AAPL filings", "SEC filings"]
    assert len(store.get_earnings(["AAPL"])) == 1
    assert store.get_filings()["accession"].tolist() == ["a1"]  # only the last 365 days


def test_events_update_non_filer_is_not_a_failure(store):
    ev = FakeEvents(earnings={}, filings={})
    rep = run_events_update(ev, ev, store, ["ARKK"], TODAY, NOW)
    assert rep.failed == [] and "not an SEC filer" in rep.results[1].message


def test_events_update_failure_isolated(store):
    ev = FakeEvents(earnings={"AAPL": [_ev("AAPL", date(2026, 1, 29))]}, filings={"AAPL": []}, fail={"BADX"})
    rep = run_events_update(ev, ev, store, ["BADX", "AAPL"], TODAY, NOW)
    assert [r.ticker for r in rep.failed] == ["BADX earnings", "BADX filings"]
    assert len(store.get_earnings(["AAPL"])) == 1


def test_events_update_empty_earnings_keeps_previous(store):
    store.replace_earnings("AAPL", [_ev("AAPL", date(2026, 1, 29))])
    ev = FakeEvents(earnings={"AAPL": []}, filings={"AAPL": []})
    run_events_update(ev, ev, store, ["AAPL"], TODAY, NOW)
    assert len(store.get_earnings(["AAPL"])) == 1  # a glitchy empty answer must not wipe known dates


def test_events_update_without_sec_contact(store):
    ev = FakeEvents(earnings={"AAPL": []})
    rep = run_events_update(ev, None, store, ["AAPL"], TODAY, NOW)
    assert [r.ticker for r in rep.failed] == ["SEC filings"]
    assert rep.failed[0].message.startswith("skipped") and "settings.toml" in SEC_SETUP_MESSAGE


def test_sec_row_clears_once_configured(store):
    ev = FakeEvents(earnings={"AAPL": []}, filings={"AAPL": []})
    run_events_update(ev, None, store, ["AAPL"], TODAY, NOW)
    run_events_update(ev, ev, store, ["AAPL"], TODAY, NOW)
    row = store.fetch_status().set_index("ticker").loc["SEC filings"]
    assert row["ok"] is True and row["message"] == "contact configured"


def test_sec_setup_message_includes_reason(store):
    ev = FakeEvents(earnings={"AAPL": []})
    rep = run_events_update(ev, None, store, ["AAPL"], TODAY, NOW, sec_problem="settings.toml is not valid")
    assert "settings.toml is not valid" in rep.failed[0].message


def _facts_provider(**kw):
    from vibetrader.market.events import FakeEvents
    from vibetrader.models import Fact

    cash = Fact("RKLB", 1, "cash", 2.13e9, date(2025, 12, 31), "10-Q", "a1", date(2026, 1, 5), "Tag")
    return FakeEvents(facts={"RKLB": [cash]}, **kw)


def _ten_q(filed):
    from vibetrader.models import Filing

    return Filing("RKLB", 1, f"q{filed}", "10-Q", filed, None, "", "Quarterly report", "https://x")


def test_facts_update_first_fetch_then_only_when_needed(store):
    from vibetrader.update import run_facts_update

    fake = _facts_provider()
    r = run_facts_update(fake, store, ["RKLB"], NOW)
    assert [x.ticker for x in r.results] == ["RKLB facts"] and r.results[0].ok
    assert store.get_facts("RKLB")[0].value == 2.13e9
    assert fake.facts_calls == 1

    assert run_facts_update(fake, store, ["RKLB"], NOW + timedelta(days=1)).results == []  # nothing new
    store.upsert_filings([_ten_q(date(2026, 1, 12))])  # a new 10-Q after the last fetch
    assert run_facts_update(fake, store, ["RKLB"], NOW + timedelta(days=4)).results[0].ok
    assert run_facts_update(fake, store, ["RKLB"], NOW + timedelta(days=40)).results  # monthly refresh
    assert fake.facts_calls == 3


def test_facts_update_non_filer_and_failure(store):
    from vibetrader.update import run_facts_update

    r = run_facts_update(_facts_provider(fail={"BAD"}), store, ["SPYX", "BAD"], NOW)
    ok = {x.ticker: x.ok for x in r.results}
    assert ok == {"SPYX facts": True, "BAD facts": False}


def test_facts_update_without_sec(store):
    from vibetrader.update import run_facts_update

    assert run_facts_update(None, store, ["RKLB"], NOW).results == []


def test_market_series_tracked_like_benchmarks():
    starts = tickers_to_update([], ["RKLB"], TODAY)
    default = TODAY - timedelta(days=HISTORY_DAYS)
    for s in ("^TNX", "^IRX", "^VIX"):
        assert starts[s] == starts["SPY"] == default


def test_facts_due_when_revenue_stored_without_cash_flow(store):
    """Stores fetched before the cash-flow items existed refetch on the next update, not a month later."""
    from vibetrader.market.events import FakeEvents
    from vibetrader.models import Fact
    from vibetrader.update import run_facts_update

    rev = Fact("RKLB", 1, "revenue_ttm", 9e8, date(2025, 12, 31), "10-Q", "a1", date(2026, 1, 5), "Revenues")
    ocf = Fact(
        "RKLB", 1, "operating_cash_flow_ttm", -1e8, date(2025, 12, 31), "10-Q", "a1", date(2026, 1, 5), "T"
    )
    old = FakeEvents(facts={"RKLB": [rev]})
    run_facts_update(old, store, ["RKLB"], NOW)
    income = Fact("RKLB", 1, "net_income_ttm", -2e8, date(2025, 12, 31), "10-Q", "a1", date(2026, 1, 5), "T")
    new = FakeEvents(facts={"RKLB": [rev, ocf, income]})
    assert run_facts_update(new, store, ["RKLB"], NOW + timedelta(days=1)).results[0].ok
    assert run_facts_update(new, store, ["RKLB"], NOW + timedelta(days=2)).results == []


def test_facts_due_when_quarterly_history_missing(store):
    """Stores fetched before the red-line history items existed refetch on the next update."""
    from vibetrader.market.events import FakeEvents
    from vibetrader.models import Fact
    from vibetrader.update import run_facts_update

    def f(item):
        return Fact("RKLB", 1, item, 1e8, date(2025, 12, 31), "10-Q", "a1", date(2026, 1, 5), "Revenues")

    run_facts_update(FakeEvents(facts={"RKLB": [f("revenue_quarter")]}), store, ["RKLB"], NOW)
    new = FakeEvents(facts={"RKLB": [f("revenue_quarter"), f("revenue_q1")]})
    assert run_facts_update(new, store, ["RKLB"], NOW + timedelta(days=1)).results[0].ok
    assert run_facts_update(new, store, ["RKLB"], NOW + timedelta(days=2)).results == []


def test_facts_due_when_income_items_missing(store):
    """Stores fetched before the quality-check items existed refetch on the next update."""
    from vibetrader.market.events import FakeEvents
    from vibetrader.models import Fact
    from vibetrader.update import run_facts_update

    def f(item):
        return Fact("RKLB", 1, item, 1e8, date(2025, 12, 31), "10-Q", "a1", date(2026, 1, 5), "T")

    base = [f("revenue_ttm"), f("operating_cash_flow_ttm"), f("revenue_quarter"), f("revenue_q1")]
    run_facts_update(FakeEvents(facts={"RKLB": base}), store, ["RKLB"], NOW)
    new = FakeEvents(facts={"RKLB": [*base, f("operating_income_ttm")]})
    assert run_facts_update(new, store, ["RKLB"], NOW + timedelta(days=1)).results[0].ok
    assert run_facts_update(new, store, ["RKLB"], NOW + timedelta(days=2)).results == []


def test_facts_due_for_pre_revenue_company_without_income_items(store):
    """A company with no revenue yet (e.g. OKLO) still refetches once for the quality-check items."""
    from vibetrader.market.events import FakeEvents
    from vibetrader.models import Fact
    from vibetrader.update import run_facts_update

    def f(item):
        return Fact("OKLO", 1, item, 1e8, date(2025, 12, 31), "10-Q", "a1", date(2026, 1, 5), "T")

    run_facts_update(FakeEvents(facts={"OKLO": [f("shares_outstanding"), f("cash")]}), store, ["OKLO"], NOW)
    new = FakeEvents(facts={"OKLO": [f("shares_outstanding"), f("cash"), f("net_income_ttm")]})
    assert run_facts_update(new, store, ["OKLO"], NOW + timedelta(days=1)).results[0].ok
    assert run_facts_update(new, store, ["OKLO"], NOW + timedelta(days=2)).results == []


def _book(tmp_path, body):
    from vibetrader.ledger.holdings import read_holdings

    path = tmp_path / "holdings.csv"
    path.write_text("ticker,shares,avg_cost,sector,account,updated,note\n" + body, encoding="utf-8")
    return read_holdings(path)


def _bars(close):
    days = [date(2026, 1, 5), date(2026, 1, 6)]
    return pd.DataFrame(
        {"date": days, "open": close, "high": close, "low": close, "close": close, "volume": 1.0}
    )


def test_record_account_snapshot_on_latest_day(store, tmp_path):
    from vibetrader.update import record_account_snapshot

    store.upsert_prices("AAPL", _bars(110.0))
    day = record_account_snapshot(store, _book(tmp_path, "AAPL,10,90,,A,,\nCASH,500,,,A,,\n"))
    snap = store.account_snapshots().iloc[-1]
    assert day == date(2026, 1, 6) and snap["date"] == day
    assert (snap["total"], snap["cash"], snap["invested"]) == (1600.0, 500.0, 1100.0)


def test_record_account_snapshot_skips_missing_price(store, tmp_path):
    from vibetrader.update import record_account_snapshot

    store.upsert_prices("AAPL", _bars(110.0))
    assert record_account_snapshot(store, _book(tmp_path, "AAPL,10,90,,A,,\nMSFT,1,1,,A,,\n")) is None
    assert store.account_snapshots().empty


def test_record_account_snapshot_without_prices(store, tmp_path):
    from vibetrader.update import record_account_snapshot

    assert record_account_snapshot(store, _book(tmp_path, "CASH,500,,,A,,\n")) is None


def test_record_account_snapshot_skips_empty_book(store, tmp_path):
    from vibetrader.update import record_account_snapshot

    # fresh install: no holdings.csv yet; a $0 point would break the chart once holdings exist
    store.upsert_prices("SPY", _bars(110.0))
    assert record_account_snapshot(store, _book(tmp_path, "")) is None
    assert store.account_snapshots().empty
