import math
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from vibetrader.config import Settings
from vibetrader.market.events import FakeEvents
from vibetrader.market.provider import FakeProvider
from vibetrader.models import EarningsEvent, Filing, LedgerError, Split
from vibetrader.services import BAD_FILE, OVERVIEW_COLUMNS, RISK_COLUMNS, WATCH_COLUMNS, Service

TODAY = date(2026, 1, 9)
HEADER = "ticker,shares,avg_cost,sector,account,updated,note\n"
HOLDINGS = [
    "AAPL,10,100,科技,broker-a,2026-01-02,",
    "MSFT,5,200,软件,broker-b,2026-01-05,breakout",
    "CASH,8000,,现金,broker-a,,",
]


def daily(base: float, step: float = 0.0) -> pd.DataFrame:
    days = pd.bdate_range("2025-01-01", TODAY).date
    start = list(days).index(date(2026, 1, 2))
    closes = [base + step * (i - start) for i in range(len(days))]
    return pd.DataFrame(
        {"date": days, "open": closes, "high": closes, "low": closes, "close": closes, "volume": 1.0}
    )


BARS = {
    "AAPL": daily(100, 1),
    "MSFT": daily(200),
    "SPY": daily(400, 4),
    "QQQ": daily(300),
    "AMZN": daily(50),
    "^TNX": daily(4.5),
    "^IRX": daily(4.0),
    "^VIX": daily(15),
}


ET = ZoneInfo("America/New_York")


def _ev(t, d, hour=16, est=1.5, rep=None, surprise=None):
    return EarningsEvent(t, datetime(d.year, d.month, d.day, hour, tzinfo=ET), est, rep, surprise)


def _filing(t, acc, filed, form="8-K", desc="Current report: Results of operations (2.02)"):
    return Filing(t, 1, acc, form, filed, None, "2.02", desc, f"https://www.sec.gov/x/{acc}")


EVENTS = FakeEvents(
    earnings={
        "AAPL": [
            _ev("AAPL", date(2026, 1, 15), hour=7),
            _ev("AAPL", date(2025, 10, 30), rep=1.6, surprise=6.7),
        ],
        "MSFT": [_ev("MSFT", date(2026, 2, 20))],
        "AMZN": [_ev("AMZN", date(2026, 1, 12))],
    },
    filings={
        "AAPL": [
            _filing("AAPL", "a1", date(2026, 1, 7)),
            _filing("AAPL", "a0", date(2025, 12, 1), form="10-Q"),
        ],
        "MSFT": [],
        "AMZN": [_filing("AMZN", "z1", date(2026, 1, 7))],
    },
)


def make(tmp_path, holdings=HOLDINGS, provider=None, events=(EVENTS, EVENTS)):
    (tmp_path / "holdings.csv").write_text(HEADER + "\n".join(holdings) + "\n", encoding="utf-8")
    (tmp_path / "watchlist.csv").write_text("ticker,note\nAMZN,\n", encoding="utf-8")
    svc = Service(
        Settings(tmp_path), provider=provider or FakeProvider(BARS), today=lambda: TODAY, events=events
    )
    svc.run_update()
    return svc


def test_daily_review_end_to_end(tmp_path):
    svc = make(tmp_path)
    assert svc.latest_day() == TODAY
    r = svc.daily_review(date(2026, 1, 5))
    assert r.account["total"] == pytest.approx(10010)
    assert r.account["day_change"] == pytest.approx(10)
    assert r.positions["ticker"].tolist() == ["AAPL", "MSFT"]
    assert r.benchmarks["SPY"] == pytest.approx(0.01) and r.benchmarks["QQQ"] == 0
    assert r.warnings == []


def test_daily_review_warns_on_missing_price(tmp_path):
    svc = make(tmp_path, provider=FakeProvider(BARS, fail={"MSFT"}))
    r = svc.daily_review(date(2026, 1, 5))
    assert any(w.startswith("MSFT 在 2026-01-05 及之前没有价格") for w in r.warnings)
    assert math.isnan(r.account["total"])


def test_split_applied_through_service(tmp_path):
    split = Split("AAPL", date(2026, 1, 6), 2.0)
    svc = make(tmp_path, provider=FakeProvider(BARS, splits={"AAPL": [split]}))
    h = svc.holdings().set_index("ticker")
    assert h.loc["AAPL", "shares"] == 20 and h.loc["AAPL", "avg_cost"] == pytest.approx(50)
    assert "sma50" in h.columns
    prices = svc.position_detail("AAPL")
    assert {"date", "close", "sma50", "sma200"} <= set(prices.columns)


def test_allocation_includes_cash_and_sums_to_one(tmp_path):
    svc = make(tmp_path)
    by_ticker = svc.allocation("ticker")
    assert "现金" in by_ticker["label"].tolist()
    assert by_ticker["weight"].sum() == pytest.approx(1)


def test_allocation_by_sector(tmp_path):
    by_sector = make(tmp_path, holdings=[*HOLDINGS[:2], "AMZN,1,50,,broker-a,,"]).allocation("sector")
    assert set(by_sector["label"]) == {"科技", "软件", "未分类"}  # no CASH row here: no cash slice
    assert by_sector["weight"].sum() == pytest.approx(1)


def test_watchlist_and_status(tmp_path):
    svc = make(tmp_path)
    w = svc.watchlist_table()
    assert w["ticker"].tolist() == ["AMZN"] and w["close"].tolist() == [50]
    st = svc.data_status().set_index("ticker")
    assert {"AAPL", "MSFT", "SPY", "QQQ", "AMZN"} <= set(st.index)
    assert not st["stale"].any()


def test_market_series_get_prices_but_no_events(tmp_path):
    svc = make(tmp_path)
    st = svc.data_status().set_index("ticker")
    assert st.loc["^TNX", "ok"]
    assert "^TNX earnings" not in st.index
    assert "^TNX" not in set(svc.watchlist_table()["ticker"])


def test_account_history_is_the_daily_snapshots(tmp_path):
    h = make(tmp_path).account_history()  # make() ran one update → one snapshot for the latest day
    assert h["date"].tolist() == [TODAY]
    assert h["total"].tolist() == [pytest.approx(10 * 105 + 5 * 200 + 8000)]


def test_missing_holdings_file_is_empty(tmp_path):
    svc = make(tmp_path)
    (tmp_path / "holdings.csv").unlink()
    assert svc.holdings().empty and svc.overview().account is None
    assert svc.universe() == ["AMZN"]


SIGNALS = ["rsi14", "above_sma50", "above_sma200", "macd_above_signal", "atr_pct", "volume_ratio"]


def test_holdings_and_watchlist_have_signal_columns(tmp_path):
    svc = make(tmp_path)
    h = svc.holdings().set_index("ticker")
    assert set(SIGNALS) <= set(h.columns)
    # AAPL was bought recently but still gets a full history, so indicators are available
    assert h.loc["AAPL", "rsi14"] == 100  # rises 1/day in the fake data
    assert bool(h.loc["AAPL", "above_sma50"]) is True
    w = svc.watchlist_table()  # AMZN: a year of flat prices
    assert set(SIGNALS) <= set(w.columns)
    assert w["atr_pct"].tolist() == [0] and w["above_sma200"].tolist() == [False]


def test_position_detail_has_technicals(tmp_path):
    prices = make(tmp_path).position_detail("AAPL")
    assert {"open", "high", "low", "close", "volume", "rsi14", "macd", "bb_upper", "atr14"} <= set(
        prices.columns
    )


def test_benchmark_prices(tmp_path):
    bp = make(tmp_path).benchmark_prices(date(2026, 1, 2), TODAY)
    assert set(bp["ticker"]) == {"SPY", "QQQ"} and bp["date"].min() == date(2026, 1, 2)


def test_ledger_error_propagates(tmp_path):
    svc = make(tmp_path)
    (tmp_path / "holdings.csv").write_text(HEADER + "AAPL,abc,1,,,,\n", encoding="utf-8")
    with pytest.raises(LedgerError):
        svc.holdings()


def test_empty_store(tmp_path):
    svc = Service(Settings(tmp_path), provider=FakeProvider({}), today=lambda: TODAY, events=(EVENTS, None))
    assert svc.latest_day() is None and svc.trading_days() == []
    assert svc.review_days() == []


def test_review_days_start_at_the_newest_file_date(tmp_path):
    # earlier days would value today's holdings at old prices
    svc = make(tmp_path)
    assert svc.review_days() == [date(2026, 1, d) for d in (5, 6, 7, 8, 9)]


def test_review_days_count_the_cash_row_date(tmp_path):
    svc = make(tmp_path, holdings=[*HOLDINGS[:2], "CASH,8000,,现金,broker-a,2026-01-08,"])
    assert svc.review_days() == [date(2026, 1, 8), date(2026, 1, 9)]


def test_review_days_without_dates_or_after_the_last_close_show_the_latest_day(tmp_path):
    svc = make(tmp_path, holdings=["AAPL,10,100,科技,broker-a,,"])
    assert svc.review_days() == [TODAY]
    svc = make(tmp_path, holdings=["AAPL,10,100,科技,broker-a,2026-01-10,"])  # a Saturday
    assert svc.review_days() == [TODAY]


# --- events ---------------------------------------------------------------------------------------------


def test_update_fetches_events_for_traded_and_watched_not_benchmarks(tmp_path):
    svc = make(tmp_path)
    assert set(svc.store.get_earnings()["ticker"]) == {"AAPL", "MSFT", "AMZN"}
    st = svc.data_status().set_index("ticker")
    assert st.loc["AAPL earnings", "kind"] == "earnings" and st.loc["AAPL", "kind"] == "prices"
    assert not st["stale"].any()


def test_next_earnings_columns_in_holdings_and_watchlist(tmp_path):
    svc = make(tmp_path)
    h = svc.holdings().set_index("ticker")
    assert h.loc["AAPL", "next_earnings"] == date(2026, 1, 15)
    assert h.loc["AAPL", "days_to_earnings"] == 6 and h.loc["AAPL", "earnings_timing"] == "before open"
    w = svc.watchlist_table().set_index("ticker")
    assert w.loc["AMZN", "days_to_earnings"] == 3


def test_daily_review_upcoming_earnings_and_new_filings(tmp_path):
    svc = make(tmp_path)
    r = svc.daily_review(date(2026, 1, 7))
    assert r.upcoming_earnings["ticker"].tolist() == ["AAPL"]  # held, within 14 days; AMZN is watch-only
    assert r.upcoming_earnings["days"].tolist() == [8]
    assert sorted(r.new_filings["ticker"]) == ["AAPL", "AMZN"]  # filed since previous close
    assert "url" in r.new_filings.columns


def test_earnings_history_and_filings_for_position(tmp_path):
    svc = make(tmp_path)
    eh = svc.earnings_history("AAPL")
    assert eh["date"].tolist() == [date(2026, 1, 15), date(2025, 10, 30)]
    assert eh["surprise_pct"].iloc[1] == 6.7
    assert svc.filings(["AAPL"])["accession"].tolist() == ["a1", "a0"]


def test_without_sec_contact_status_explains(tmp_path):
    svc = make(tmp_path, events=(EVENTS, None))
    st = svc.data_status().set_index("ticker")
    assert st.loc["SEC filings", "ok"] is False and "settings.toml" in st.loc["SEC filings", "message"]
    assert svc.sec_configured() is False


def test_sec_configured_reads_settings(tmp_path):
    svc = make(tmp_path)
    svc.settings.settings_path.write_text("[sec]\ncontact = 'Jo jo@mail.test'\n", encoding="utf-8")
    assert svc.sec_configured() is True


def test_sec_setup_row_kind(tmp_path):
    st = make(tmp_path, events=(EVENTS, None)).data_status().set_index("ticker")
    assert st.loc["SEC filings", "kind"] == "setup"


VALUATION = """
ticker: NVDA
as_of: 2026-01-08
model: ev_sales
price: {value: 90, date: 2026-01-07}
scenarios:
  bear: {revenue: 100B, ev_sales: 5, net_debt: -50B, diluted_shares: 25B}
  base: {revenue: 150B, ev_sales: 10, net_debt: -50B, diluted_shares: 25B}
  bull: {revenue: 200B, ev_sales: 15, net_debt: -50B, diluted_shares: 25B}
"""


def make_research(tmp_path, provider=None, events=(EVENTS, EVENTS)):
    research = tmp_path / "research"
    (research / "NVDA").mkdir(parents=True)
    (research / "NVDA" / "valuation.yaml").write_text(VALUATION, encoding="utf-8")
    (research / "NVDA" / "changelog.md").write_text("| 日期 |\n", encoding="utf-8")
    (research / "notes").mkdir()  # a folder without valuation.yaml is ignored
    (tmp_path / "holdings.csv").write_text(HEADER + "\n".join(HOLDINGS) + "\n", encoding="utf-8")
    (tmp_path / "watchlist.csv").write_text("ticker,note\nAMZN,\n", encoding="utf-8")
    bars = {**BARS, "NVDA": daily(62)}
    svc = Service(
        Settings(tmp_path, research_dir=research),
        provider=provider or FakeProvider(bars),
        today=lambda: TODAY,
        events=events,
    )
    svc.run_update()
    return svc


def test_settings_research_dir_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("VIBETRADER_RESEARCH_DIR", str(tmp_path))
    assert Settings.from_env().research_dir == tmp_path
    monkeypatch.delenv("VIBETRADER_RESEARCH_DIR")
    assert Settings.from_env().research_dir == Path("research")
    assert Settings(tmp_path).research_dir is None


def test_valuation_tickers_join_update(tmp_path):
    svc = make_research(tmp_path)
    assert svc.valuation_tickers() == ["NVDA"]
    st = svc.data_status().set_index("ticker")
    assert "NVDA" in st.index and "NVDA earnings" in st.index


def test_valuation_uses_stored_close(tmp_path):
    svc = make_research(tmp_path)
    view = svc.valuation("NVDA")
    assert view.result.price == 62 and view.result.price_date == TODAY
    assert view.result.value("base") == pytest.approx((1500e9 + 50e9) / 25e9)
    assert view.table.iloc[1]["每股价值"] == "$62.00"
    assert view.changelog.startswith("| 日期 |")


def test_valuation_falls_back_to_file_price(tmp_path):
    bars = {**BARS, "NVDA": daily(62)}
    svc = make_research(tmp_path, provider=FakeProvider(bars, fail={"NVDA"}))
    view = svc.valuation("NVDA")
    assert view.result.price == 90 and view.result.price_from_file


def test_write_report(tmp_path):
    svc = make_research(tmp_path)
    path = svc.write_report("NVDA")
    assert path == tmp_path / "research" / "NVDA" / "reports" / f"{TODAY}-recompute.md"
    assert "# NVDA 估值更新" in path.read_text(encoding="utf-8")


def test_no_research_dir_means_no_valuations(tmp_path):
    svc = make(tmp_path)
    assert svc.valuation_tickers() == []


def test_what_if_price_labelled_and_written_separately(tmp_path):
    svc = make_research(tmp_path)
    real = svc.write_report("NVDA")
    what_if = svc.write_report("NVDA", price=80)
    assert what_if != real and what_if.name == f"{TODAY}-whatif-80.md"
    text = what_if.read_text(encoding="utf-8")
    assert "假设价格" in text and "what_if: true" in text
    assert "收盘价" in real.read_text(encoding="utf-8")


def test_file_ticker_must_match_folder(tmp_path):
    svc = make_research(tmp_path)
    path = tmp_path / "research" / "NVDA" / "valuation.yaml"
    path.write_text(VALUATION.replace("ticker: NVDA", "ticker: NVDX"), encoding="utf-8")
    view = svc.valuation("NVDA")
    assert view.result.price == 62  # still priced by folder ticker
    assert any(c.level == "error" and "NVDX" in c.message for c in view.result.checks)


def test_update_fetches_facts_for_every_known_ticker(tmp_path):
    svc = make_research(tmp_path)
    st = svc.data_status().set_index("ticker")
    assert st.loc["NVDA facts", "kind"] == "facts"
    assert {"AAPL facts", "MSFT facts", "AMZN facts"} <= set(st.index)  # held and watched too


def test_valuation_shows_facts_and_reality(tmp_path):
    from vibetrader.models import Fact

    rev = Fact(
        "NVDA",
        1045810,
        "revenue_ttm",
        120e9,
        date(2025, 10, 26),
        "10-Q",
        "0001-25-1",
        date(2025, 11, 20),
        "T",
    )
    shares = Fact(
        "NVDA",
        1045810,
        "shares_outstanding",
        24.4e9,
        date(2025, 11, 14),
        "10-Q",
        "0001-25-1",
        date(2025, 11, 20),
        "dei:EntityCommonStockSharesOutstanding",
    )
    filer = FakeEvents(earnings=EVENTS._earnings, filings=EVENTS._filings, facts={"NVDA": [rev, shares]})
    svc = make_research(tmp_path, events=(EVENTS, filer))
    view = svc.valuation("NVDA")
    assert list(view.facts["项目"]) == ["近12个月收入", "已发行股数（总股本）"]
    assert view.result.share_change["base"] == pytest.approx(25 / 24.4 - 1)
    assert any("比现在" in line for line in view.reality)
    assert "最新财报数据（SEC）" in svc.write_report("NVDA").read_text(encoding="utf-8")


def test_valuation_without_facts(tmp_path):
    view = make_research(tmp_path).valuation("NVDA")
    assert view.facts is None and view.reality == []


def test_valuation_explains_why_no_facts(tmp_path):
    view = make_research(tmp_path).valuation("NVDA")  # SEC configured in the fake, NVDA not a filer there
    assert "不是 SEC 申报公司" in view.facts_note


def test_valuation_from_proposed_file(tmp_path):
    svc = make_research(tmp_path)
    proposed = tmp_path / "proposed.yaml"
    proposed.write_text(VALUATION.replace("ev_sales: 10", "ev_sales: 12"), encoding="utf-8")
    view = svc.valuation("NVDA", file=proposed)
    assert view.result.value("base") == pytest.approx((1800e9 + 50e9) / 25e9)
    assert svc.valuation("NVDA").result.value("base") == pytest.approx((1500e9 + 50e9) / 25e9)


def test_valuation_file_for_other_ticker_is_error(tmp_path):
    svc = make_research(tmp_path)
    other = tmp_path / "other.yaml"
    other.write_text(VALUATION.replace("ticker: NVDA", "ticker: AMD"), encoding="utf-8")
    assert any(c.level == "error" for c in svc.valuation("NVDA", file=other).result.checks)


def test_changes_view(tmp_path):
    from vibetrader.valuation.briefing import render_briefing

    svc = make_research(tmp_path)
    v = svc.changes("NVDA")
    assert v.since == date(2026, 1, 7)
    assert v.now.price == 62 and v.then.price == 90
    assert "SPY" in set(v.market["项目"])
    text = render_briefing(v)
    assert text.startswith("# NVDA 自 2026-01-07 以来的变化")
    assert "$90.00" in text and "$62.00" in text and "## 6. 待网络核实" in text


def test_filing_text_cached(tmp_path):
    from test_filing_text import SUB

    ev = FakeEvents(earnings=EVENTS._earnings, filings=EVENTS._filings, documents={"a1": SUB})
    svc = make_research(tmp_path, events=(ev, ev))
    path, parts = svc.filing_text("AAPL", "a1")
    assert path == tmp_path / "filings" / "AAPL" / "a1.txt"
    assert [t for t, _ in parts] == ["8-K", "EX-99.1"]
    assert "Revenue of $267.8 million" in path.read_text(encoding="utf-8")
    again, parts_again = svc.filing_text("AAPL", "a1")
    assert ev.documents_calls == 1 and again == path and parts_again == parts


def test_filing_text_unknown_accession(tmp_path):
    with pytest.raises(LookupError, match="update"):
        make_research(tmp_path).filing_text("AAPL", "zzz")


def test_filing_text_without_sec(tmp_path):
    svc = make_research(tmp_path)  # filings stored by the fake
    no_sec = Service(svc.settings, provider=svc.provider, today=lambda: TODAY, events=(EVENTS, None))
    with pytest.raises(LookupError, match="SEC"):
        no_sec.filing_text("AAPL", "a1")


class _Offline(FakeEvents):
    def submission_text(self, cik, accession):
        import urllib.error

        raise urllib.error.URLError("offline")


def test_filing_text_download_error_is_plain_and_not_cached(tmp_path):
    ev = _Offline(earnings=EVENTS._earnings, filings=EVENTS._filings)
    svc = make_research(tmp_path, events=(ev, ev))
    with pytest.raises(LookupError, match="SEC"):
        svc.filing_text("AAPL", "a1")
    assert not (tmp_path / "filings" / "AAPL" / "a1.txt").exists()


def test_filing_text_unreadable_answer_not_cached(tmp_path):
    ev = FakeEvents(
        earnings=EVENTS._earnings, filings=EVENTS._filings, documents={"a1": "<html>Rate limited</html>"}
    )
    svc = make_research(tmp_path, events=(ev, ev))
    with pytest.raises(LookupError):
        svc.filing_text("AAPL", "a1")
    assert not (tmp_path / "filings" / "AAPL" / "a1.txt").exists()


def test_changes_shows_error_checks(tmp_path):
    from vibetrader.valuation.briefing import render_briefing

    svc = make_research(tmp_path)
    path = tmp_path / "research" / "NVDA" / "valuation.yaml"
    path.write_text(VALUATION.replace("ticker: NVDA", "ticker: AMD"), encoding="utf-8")
    text = render_briefing(svc.changes("NVDA"))
    assert "❌" in text and "所在文件夹是 NVDA" in text


def test_valuation_passes_ten_year_yield_and_tree_in_briefing(tmp_path):
    from vibetrader.valuation.briefing import render_briefing

    bars = {**BARS, "NVDA": daily(62), "^TNX": daily(4.93)}
    svc = make_research(tmp_path, provider=FakeProvider(bars))
    view = svc.valuation("NVDA")
    assert view.result.tnx == pytest.approx(4.93)
    assert view.cash and view.tree == []
    tree = (
        "probability_tree:\n  avoid_bear: {event: 订单兑现, p: 80%}\n  bull_if: {event: 新产品放量, p: 25%}\n"
    )
    path = tmp_path / "research" / "NVDA" / "valuation.yaml"
    path.write_text(VALUATION + tree, encoding="utf-8")
    assert svc.valuation("NVDA").tree[0].startswith("避免熊市：订单兑现（80%）")
    assert (
        "概率事件（每次更新都要重新评估）：避免熊市「订单兑现」80%；牛市条件「新产品放量」25%"
        in render_briefing(svc.changes("NVDA"))
    )


def test_shares_filed_in_thousands_shown_scaled(tmp_path):
    from vibetrader.models import Fact

    avg = Fact(
        "NVDA",
        1045810,
        "diluted_shares",
        24.4e6,  # filed in thousands: really 24.4B
        date(2025, 10, 26),
        "10-Q",
        "0001-25-1",
        date(2025, 11, 20),
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        date(2025, 7, 28),
    )
    filer = FakeEvents(earnings=EVENTS._earnings, filings=EVENTS._filings, facts={"NVDA": [avg]})
    svc = make_research(tmp_path, events=(EVENTS, filer))
    row = svc.valuation("NVDA").facts.set_index("项目").loc["稀释后股数（季度加权）"]
    assert row["数值"] == "24.40B" and "千股" in row["XBRL 标签"]
    comparison = svc.changes("NVDA").comparison
    assert "24.40B" in set(comparison["最新财报"])


def test_overview_sorted_by_weight_with_valuation_columns(tmp_path):
    ov = make_research(tmp_path).overview()
    assert list(ov.holdings.columns) == OVERVIEW_COLUMNS
    assert list(ov.holdings["ticker"]) == ["AAPL", "MSFT"]  # $1050 vs $1000
    w = ov.holdings["weight"].tolist()
    assert w == sorted(w, reverse=True)
    assert ov.account is not None and "total" in ov.account and ov.day == TODAY
    assert ov.holdings["band"].isna().all()  # no valuation files for holdings


def test_overview_watch_has_valuation_only_tickers(tmp_path):
    ov = make_research(tmp_path).overview()
    assert list(ov.watch.columns) == WATCH_COLUMNS
    assert list(ov.watch["ticker"]) == ["AMZN", "NVDA"]
    nvda = ov.watch.set_index("ticker").loc["NVDA"]
    assert nvda["band"] and nvda["close"] == 62
    # the file has no probabilities: no weighted value, and the gap stays NaN (never 0)
    assert math.isnan(nvda["weighted"]) and math.isnan(nvda["weighted_vs_price"])


def test_overview_weighted_gap_uses_the_valuation_price(tmp_path):
    svc = make_research(tmp_path)
    path = tmp_path / "research" / "NVDA" / "valuation.yaml"
    path.write_text(VALUATION + "probabilities: {bear: 0.25, base: 0.5, bull: 0.25}\n", encoding="utf-8")
    nvda = svc.overview().watch.set_index("ticker").loc["NVDA"]
    assert nvda["weighted"] > 0
    assert nvda["weighted_vs_price"] == pytest.approx(nvda["weighted"] / 62 - 1)


def test_overview_bad_file_is_a_note_not_an_error(tmp_path):
    svc = make_research(tmp_path)
    (tmp_path / "research" / "NVDA" / "valuation.yaml").write_text("ticker: NVDA\n", encoding="utf-8")
    ov = svc.overview()
    assert ov.watch.set_index("ticker").loc["NVDA", "band"] == BAD_FILE
    assert any(n.startswith("NVDA 的估值文件有误") for n in ov.notes)


def test_overview_missing_price_is_nan_and_noted(tmp_path):
    svc = make_research(tmp_path, provider=FakeProvider({**BARS, "NVDA": daily(62)}, fail={"MSFT"}))
    ov = svc.overview()
    msft = ov.holdings.set_index("ticker").loc["MSFT"]
    assert math.isnan(msft["close"]) and "MSFT 没有价格数据" in ov.notes


def test_universe_order_and_dedup(tmp_path):
    svc = make_research(tmp_path, events=(EVENTS, EVENTS))
    u = svc.universe()
    assert u == ["AAPL", "MSFT", "NVDA", "AMZN"]


def test_facts_without_valuation_file_explains(tmp_path):
    svc = make_research(tmp_path)
    table, note = svc.facts("AAPL")
    assert table is None and note == svc._facts_note("AAPL")
    assert "不是 SEC 申报公司" in note  # the fake provider has no facts for AAPL


def test_facts_with_valuation_file_uses_facts_note(tmp_path):
    svc = make_research(tmp_path)
    table, note = svc.facts("nvda")
    assert table is None and note == svc._facts_note("NVDA")


def test_overview_gap_is_nan_when_only_the_file_price_exists(tmp_path):
    svc = make_research(tmp_path, provider=FakeProvider({**BARS}, fail={"NVDA"}))
    path = tmp_path / "research" / "NVDA" / "valuation.yaml"
    path.write_text(VALUATION + "probabilities: {bear: 0.25, base: 0.5, bull: 0.25}\n", encoding="utf-8")
    nvda = svc.overview().watch.set_index("ticker").loc["NVDA"]
    assert math.isnan(nvda["close"]) and nvda["weighted"] > 0
    assert math.isnan(nvda["weighted_vs_price"])  # never a number next to a missing price
    assert nvda["band"].endswith("（按参数文件价格）")


def test_overview_order_by_value_survives_a_missing_price(tmp_path):
    holdings = [*HOLDINGS, "AMZN,100,50,,broker-a,,"]
    svc = make(tmp_path, holdings=holdings, provider=FakeProvider(BARS, fail={"MSFT"}))
    assert list(svc.overview().holdings["ticker"]) == ["AMZN", "AAPL", "MSFT"]  # weights are all NaN here
    assert svc.universe()[:3] == ["AMZN", "AAPL", "MSFT"]


# --- red lines ----------------------------------------------------------------------------------------------
REDLINES = """
buy_reason: 测试
overheat:
  - text: 股价高于熊市情景价值
    check: {type: price_above_value, scenario: bear}
thesis_broken:
  - text: 某事发生
"""


def redlines(svc_or_tmp, ticker, text=REDLINES):
    root = svc_or_tmp / "research" if isinstance(svc_or_tmp, Path) else Path(svc_or_tmp.settings.research_dir)
    (root / ticker).mkdir(parents=True, exist_ok=True)
    (root / ticker / "redlines.yaml").write_text(text, encoding="utf-8")


def test_redlines_view_checks_each_line(tmp_path):
    svc = make_research(tmp_path)
    redlines(svc, "NVDA")
    v = svc.redlines("NVDA")
    assert v.error is None and v.buy_reason == "测试"
    assert v.overheat[0].state == "hit"  # $62 > bear $22
    assert v.thesis_broken[0].state == "unknown" and v.thesis_broken[0].written
    assert svc.redlines("AAPL") is None


def test_redlines_without_valuation_file(tmp_path):
    svc = make_research(tmp_path)
    redlines(svc, "MSFT", REDLINES + "  - text: 一年内股数\n    check: {type: share_growth, max: 0.1}\n")
    v = svc.redlines("MSFT")
    assert v.overheat[0].state == "unknown" and "估值文件" in v.overheat[0].message
    assert v.thesis_broken[1].state == "unknown" and "SEC" in v.thesis_broken[1].message


def test_redlines_broken_valuation_file(tmp_path):
    svc = make_research(tmp_path)
    (tmp_path / "research" / "NVDA" / "valuation.yaml").write_text("ticker: NVDA\n", encoding="utf-8")
    redlines(svc, "NVDA")
    assert svc.redlines("NVDA").overheat[0].state == "unknown"


def test_bad_redlines_file_gives_error_view(tmp_path):
    svc = make_research(tmp_path)
    redlines(svc, "NVDA", "overheat:\n  - text: x\n    check: {type: moon}\n")
    v = svc.redlines("NVDA")
    assert v.error and "过热第 1 条的 check.type" in v.error and v.overheat == []


def test_overview_survives_bad_calendar_date(tmp_path):
    svc = make_research(tmp_path)
    redlines(
        svc, "NVDA", "thesis_broken:\n  - text: a\n    status: {state: ok, checked: 2026-13-01, note: x}\n"
    )
    ov = svc.overview()
    assert ov.watch.set_index("ticker").loc["NVDA", "thesis"] == BAD_FILE
    assert svc.redlines("NVDA").error


def test_insider_line_unknown_until_fetched(tmp_path):
    svc = make_research(tmp_path)
    redlines(
        svc, "MSFT", "thesis_broken:\n  - text: 卖出\n    check: {type: insider_selling, min_usd: 1e6}\n"
    )
    svc.store.replace_facts("MSFT", [])
    from vibetrader.models import Fact

    svc.store.replace_facts("MSFT", [Fact("MSFT", 1, "cash", 1.0, TODAY, "10-Q", "a", TODAY, "T")])
    assert svc.redlines("MSFT").thesis_broken[0].state == "unknown"


def test_overview_redline_columns(tmp_path):
    svc = make_research(tmp_path)
    redlines(svc, "MSFT")
    redlines(svc, "NVDA")
    ov = svc.overview()
    h = ov.holdings.set_index("ticker")
    assert h.loc["MSFT", "overheat"] == "⚪ 0/1" and h.loc["MSFT", "thesis"] == "⚪ 0/1"
    assert h.loc["AAPL", "overheat"] == "—（未写）"
    assert ov.watch.set_index("ticker").loc["NVDA", "overheat"] == "🔴 1/1"
    redlines(svc, "NVDA", "overheat: 3\n")
    ov = svc.overview()
    assert ov.watch.set_index("ticker").loc["NVDA", "thesis"] == BAD_FILE
    assert any(n.startswith("NVDA 的红线文件有误") for n in ov.notes)


def test_update_fetches_facts_and_insider_for_redline_tickers(tmp_path):
    from vibetrader.models import Fact

    redlines(tmp_path, "MSFT")
    fact = Fact("MSFT", 1, "cash", 5e9, date(2025, 12, 31), "10-Q", "q", date(2026, 1, 5), "Cash")
    events = FakeEvents(filings={"MSFT": []}, facts={"MSFT": [fact]})
    (tmp_path / "holdings.csv").write_text(HEADER + "\n".join(HOLDINGS) + "\n", encoding="utf-8")
    svc = Service(
        Settings(tmp_path, research_dir=tmp_path / "research"),
        provider=FakeProvider(BARS),
        today=lambda: TODAY,
        events=(events, events),
    )
    svc.run_update()
    assert svc.redline_tickers() == ["MSFT"]
    assert [f.item for f in svc.store.get_facts("MSFT")] == ["cash"]
    assert svc.store.last_ok_fetch("MSFT insider") is not None
    assert svc.facts("AAPL")[1] == svc._facts_note("AAPL")


def test_briefing_lists_written_red_lines(tmp_path):
    from vibetrader.valuation.briefing import render_briefing

    svc = make_research(tmp_path)
    redlines(
        svc,
        "NVDA",
        REDLINES + "  - text: 另一件事\n    status: {state: near, checked: 2026-12-16, note: 有迹象}\n",
    )
    text = render_briefing(svc.changes("NVDA"))
    assert "- [ ] 某事发生（尚未核查）" in text
    assert "- [ ] 另一件事（上次核查：2026-12-16，有迹象）" in text
    assert "股价高于熊市情景价值" not in text.split("## 6.")[1]  # automatic lines are checked by the app


def test_briefing_without_redlines_file(tmp_path):
    from vibetrader.valuation.briefing import render_briefing

    assert "还没有红线文件。" in render_briefing(make_research(tmp_path).changes("NVDA"))


def test_briefing_with_broken_redlines_file(tmp_path):
    from vibetrader.valuation.briefing import render_briefing

    svc = make_research(tmp_path)
    (tmp_path / "research" / "NVDA" / "redlines.yaml").write_text(
        "ticker: NVDA\nwatch: 3\n", encoding="utf-8"
    )
    text = render_briefing(svc.changes("NVDA"))
    assert "红线文件有误：" in text and "还没有红线文件。" not in text


# --- quality check ------------------------------------------------------------------------------------------
def _healthy_facts(tk: str) -> list:
    from vibetrader.models import Fact

    end = date(2025, 12, 31)

    def f(item, v, when=end):
        return Fact(tk, 1, item, v, when, "10-Q", "a", date(2026, 1, 5), "Tag")

    out = [
        f("revenue_ttm", 1000),
        f("gross_profit_ttm", 500),
        f("operating_cash_flow_ttm", 200),
        f("capex_ttm", 50),
        f("sbc_ttm", 20),
        f("net_income_ttm", 150),
        f("operating_income_ttm", 180),
        f("interest_expense_ttm", 10),
        f("shares_outstanding", 105, date(2026, 1, 31)),
        f("shares_outstanding_5y", 100, date(2021, 1, 31)),
    ]
    quarter_ends = [date(2025, 12, 31), date(2025, 9, 30), date(2025, 6, 30), date(2025, 3, 31)]
    quarter_ends += [
        date(2024, 12, 31),
        date(2024, 9, 30),
        date(2024, 6, 30),
        date(2024, 3, 31),
        date(2023, 12, 31),
    ]
    for i in range(1, 9):  # consecutive quarters: each starts the day after the older one ends
        start = quarter_ends[i] + timedelta(days=1)
        v = 300 if i <= 4 else 200
        out.append(Fact(tk, 1, f"revenue_q{i}", v, quarter_ends[i - 1], "10-Q", "a", end, "Revenues", start))
    return out


def test_quality_from_stored_facts(tmp_path):
    svc = make_research(tmp_path)
    svc.store.replace_facts("MSFT", _healthy_facts("MSFT"))
    q = svc.quality("msft")
    assert q.reason is None and len(q.measures) == 8
    assert (q.as_of, q.form) == (date(2025, 12, 31), "10-Q")


def test_quality_foreign_filer_says_no_sec_data(tmp_path):
    svc = make_research(tmp_path)
    svc.store.replace_facts("NOK", [])
    svc.store.log_fetch("NOK facts", True, "no US-GAAP facts (foreign filer or no XBRL data)", datetime.now())
    q = svc.quality("NOK")
    assert q.measures == [] and "没有 SEC 财报数据" in q.reason and "失败" not in q.reason


def test_quality_not_fetched_yet(tmp_path):
    q = make_research(tmp_path).quality("ZZZZ")
    assert q.measures == [] and "还没有" in q.reason


def test_overview_quality_column(tmp_path):
    svc = make_research(tmp_path)
    svc.store.replace_facts("MSFT", _healthy_facts("MSFT"))
    svc.store.log_fetch(
        "AMZN facts", True, "no US-GAAP facts (foreign filer or no XBRL data)", datetime.now()
    )
    ov = svc.overview()
    assert "quality" in OVERVIEW_COLUMNS and "quality" in WATCH_COLUMNS
    held = ov.holdings.set_index("ticker")["quality"]
    assert held["MSFT"] == "🟢 6/6"
    assert held["AAPL"] == "—（无 SEC 数据）"  # fetched, not a filer in the fake
    watch = ov.watch.set_index("ticker")["quality"]
    assert watch["AMZN"] == "—（无 SEC 数据）"


def test_overview_builds_holdings_once(tmp_path, monkeypatch):
    svc = make_research(tmp_path)
    calls = []
    real = svc.holdings
    monkeypatch.setattr(svc, "holdings", lambda *a, **k: calls.append(1) or real(*a, **k))
    svc.overview()
    assert len(calls) == 1


# --- move attribution and flip test ---------------------------------------------------------------------------
def _dropped(frame: pd.DataFrame, factor: float) -> pd.DataFrame:
    out = frame.astype({c: float for c in ("open", "high", "low", "close")})
    for c in ("open", "high", "low", "close"):
        out.loc[out.index[-1], c] = out[c].iloc[-2] * factor
    return out


def _moves_svc(tmp_path):
    bars = {**BARS, "NVDA": daily(62), "AAPL": _dropped(BARS["AAPL"], 0.91)}
    return make_research(tmp_path, provider=FakeProvider(bars))


def test_move_cell_for_sharp_day(tmp_path):
    assert _moves_svc(tmp_path).move_cell("aapl", TODAY) == "个股 -9.0% · 无公告"


def test_move_cell_quiet_day(tmp_path):
    assert _moves_svc(tmp_path).move_cell("MSFT", TODAY) == "—"


def test_move_cell_with_filing(tmp_path):
    svc = _moves_svc(tmp_path)
    svc.store.upsert_filings([_filing("AAPL", "acc-move", TODAY)])
    assert svc.move_cell("AAPL", TODAY) == "个股 -9.0% · 有公告"


def test_move_detail_full_text(tmp_path):
    svc = _moves_svc(tmp_path)
    assert "所以主要是公司自身的原因" in svc.move_detail("AAPL", TODAY)
    svc.store.upsert_filings([_filing("AAPL", "acc-move", TODAY)])
    assert "[8-K（业绩公告）](https://www.sec.gov/x/acc-move)" in svc.move_detail("AAPL", TODAY)
    assert svc.move_detail("MSFT", TODAY) is None


def test_overview_move_column(tmp_path):
    ov = _moves_svc(tmp_path).overview()
    assert "move" in OVERVIEW_COLUMNS and "move" in WATCH_COLUMNS
    assert ov.holdings.set_index("ticker").loc["AAPL", "move"] == "个股 -9.0% · 无公告"
    assert ov.watch.set_index("ticker").loc["AMZN", "move"] == "—"


def test_overview_move_column_missing_prices(tmp_path):
    svc = _moves_svc(tmp_path)
    (tmp_path / "watchlist.csv").write_text("ticker,note\nAMZN,\nZZZZ,\n", encoding="utf-8")
    assert svc.overview().watch.set_index("ticker").loc["ZZZZ", "move"] == "—"


def test_daily_review_has_move_column(tmp_path):
    positions = _moves_svc(tmp_path).daily_review(TODAY).positions.set_index("ticker")
    assert positions.loc["AAPL", "move"] == "个股 -9.0% · 无公告" and positions.loc["MSFT", "move"] == "—"


def test_recent_moves_lists_sharp_days_newest_first(tmp_path):
    df = _moves_svc(tmp_path).recent_moves("AAPL")
    assert list(df.columns) == ["date", "move"] and list(df["date"]) == [TODAY]
    assert "所以主要是公司自身的原因" in df["move"].iloc[0]
    assert _moves_svc(tmp_path / "b").recent_moves("MSFT").empty


def test_valuation_view_has_flip_line(tmp_path):
    view = make_research(tmp_path).valuation("NVDA")
    assert "倍数上下浮动 20%" in view.flip


# --- holding review ---------------------------------------------------------------------------------------------
BULL_ONLY = (
    "ticker: NVDA\noverheat:\n  - text: 高于牛市\n    check: {type: price_above_value, scenario: bull}\n"
)


def test_review_held_band_verdict(tmp_path):
    svc = make_research(tmp_path)
    (tmp_path / "holdings.csv").write_text(
        HEADER + "\n".join([*HOLDINGS, "NVDA,1,50,科技,broker-a,2026-01-02,"]) + "\n", encoding="utf-8"
    )
    redlines(svc, "NVDA", BULL_ONLY)
    v = svc.review("nvda")
    assert v.label == "可以加仓" and v.reasons[0].startswith("现价 $62.00 在「合理区间」")


def test_review_watched_capped_without_redlines(tmp_path):
    v = make_research(tmp_path).review("NVDA")
    assert v.label == "继续观察" and v.reasons[1] == "还没有写红线，无法确认没有越线"


def test_review_red_line_hit_trims(tmp_path):
    svc = make_research(tmp_path)
    redlines(svc, "NVDA")
    v = svc.review("NVDA")
    assert v.label == "暂不买入" and v.reasons[0].startswith("红线越过：股价高于熊市情景价值。")


def test_review_without_valuation_file(tmp_path):
    v = make_research(tmp_path).review("AAPL")
    assert v.label == "—" and v.reasons[0] == "没有估值文件"


def test_overview_review_column(tmp_path):
    svc = make_research(tmp_path)
    ov = svc.overview()
    assert "review" in OVERVIEW_COLUMNS and "review" in WATCH_COLUMNS
    assert ov.watch.set_index("ticker").loc["NVDA", "review"] == svc.review("NVDA").label == "继续观察"
    assert ov.holdings.set_index("ticker").loc["AAPL", "review"] == "—"


def test_overview_evaluates_once(tmp_path, monkeypatch):
    svc = make_research(tmp_path)
    calls = []
    real = Service._evaluate
    monkeypatch.setattr(
        Service, "_evaluate", lambda self, vf, tk, price=None: calls.append(tk) or real(self, vf, tk, price)
    )
    svc.overview()
    assert calls and len(calls) == len(set(calls))


# --- risk board -------------------------------------------------------------------------------------------------
def _noisy(base: float, seed: int) -> pd.DataFrame:
    frame = daily(base)
    r = np.random.default_rng(seed).normal(0, 0.02, len(frame))
    closes = base * np.cumprod(1 + r)
    return frame.assign(open=closes, high=closes, low=closes, close=closes)


def _risk_svc(tmp_path):
    bars = {**BARS, "AAPL": _noisy(100, 3), "MSFT": _noisy(200, 2), "QQQ": _noisy(300, 3)}  # AAPL follows QQQ
    return make(tmp_path, provider=FakeProvider(bars))


def test_risk_table_rows_and_columns(tmp_path):
    v = _risk_svc(tmp_path).risk()
    assert list(v.table.columns) == RISK_COLUMNS and sorted(v.table["ticker"]) == ["AAPL", "MSFT"]
    assert v.table["market_value"].is_monotonic_decreasing
    assert (v.table["daily_sd"] > 0).all() and (v.table["month_sd"] > v.table["daily_sd"]).all()


def test_risk_summary_sentences(tmp_path):
    v = _risk_svc(tmp_path).risk()
    assert v.summary[0].startswith("QQQ 跌 5% → 账户约 −$")
    assert v.summary[1] == "2 只股票相当于 2 个独立方向：2 只单独的股票（AAPL、MSFT）"


def test_risk_missing_price(tmp_path):
    svc = make(tmp_path, holdings=[*HOLDINGS, "ZZZZ,1,10,科技,broker-a,2026-01-02,"])
    v = svc.risk()
    row = v.table.set_index("ticker").loc["ZZZZ"]
    assert math.isnan(row["daily_sd"]) and v.summary[0] == "有持仓缺少价格，暂不计算账户合计。"


def test_risk_no_holdings(tmp_path):
    v = make(tmp_path, holdings=["CASH,100,,现金,broker-a,,"]).risk()
    assert v.table.empty and v.notes == ["没有持仓"]


def test_risk_summary_when_account_would_gain(tmp_path):
    # an inverse fund: moves against QQQ, so a QQQ fall is a gain
    q = _noisy(300, 3)
    inverse = q.assign(**{c: 600 - q[c] for c in ("open", "high", "low", "close")})
    bars = {**BARS, "QQQ": q, "SQQQ": inverse}
    svc = make(tmp_path, holdings=["SQQQ,100,10,对冲,broker-a,2026-01-02,"], provider=FakeProvider(bars))
    first = svc.risk().summary[0]
    assert first.startswith("QQQ 跌 5% → 账户约 +$") and "−" not in first.split("→")[1]


def _from_returns(base: float, r) -> pd.DataFrame:
    frame = daily(base)
    closes = base * np.cumprod(1 + r[: len(frame)])
    return frame.assign(open=closes, high=closes, low=closes, close=closes)


def test_risk_table_marks_groups(tmp_path):
    rng = np.random.default_rng(7)
    n = len(daily(1))
    q, theme = rng.normal(0, 0.01, n), rng.normal(0, 0.02, n)
    bars = {
        **BARS,
        "QQQ": _from_returns(300, q),
        "AAPL": _from_returns(100, q + theme + rng.normal(0, 0.004, n)),
        "MSFT": _from_returns(200, q + theme + rng.normal(0, 0.004, n)),
        "AMZN": _from_returns(50, q + rng.normal(0, 0.02, n)),
    }
    holdings = [*HOLDINGS, "AMZN,10,40,电商,broker-a,2026-01-02,"]
    v = make(tmp_path, holdings=holdings, provider=FakeProvider(bars)).risk()
    group = v.table.set_index("ticker")["group"]
    assert group["AAPL"] == group["MSFT"] == "🔵 第 1 组" and group["AMZN"] == "单独"
    assert v.groups == [("🔵 第 1 组", ["AAPL", "MSFT"], pytest.approx(v.groups[0][2]))]
    assert v.summary[1] == "3 只股票相当于 2 个独立方向：1 个一起涨跌的组合 + 1 只单独的股票（AMZN）"


def test_risk_summary_names_short_history(tmp_path):
    svc = make(
        tmp_path,
        holdings=[*HOLDINGS, "ZZZZ,1,10,科技,broker-a,2026-01-02,"],
        provider=FakeProvider(
            {**BARS, "AAPL": _noisy(100, 3), "MSFT": _noisy(200, 2), "QQQ": _noisy(300, 3)}
        ),
    )
    assert svc.risk().summary[1].endswith(" + 1 只历史太短未分组（ZZZZ）")


# --- crowd sentiment and stablecoin supply -------------------------------------------------------------------
def test_sentiment_and_supply_reach_the_red_lines(tmp_path):
    from vibetrader.market.sentiment import FakeSentiment, FakeSupply
    from vibetrader.models import Sentiment

    research = tmp_path / "research"
    redlines(
        tmp_path,
        "NVDA",
        "overheat:\n  - text: 人群过度乐观\n    check: {type: crowd_optimism}\n"
        "thesis_broken:\n  - text: USDC 跌破\n    check: {type: stablecoin_supply, coin: USDC, min: 60B}\n",
    )
    (tmp_path / "holdings.csv").write_text(HEADER + "\n".join(HOLDINGS) + "\n", encoding="utf-8")
    snap = Sentiment("NVDA", TODAY, 55.0, 80.0, 40.0, 20, 0.01, TODAY, 2, 1)
    sentiment = FakeSentiment({"NVDA": snap})
    supply = FakeSupply({"USDC": [(TODAY - timedelta(days=i), 69e9) for i in range(100)]})
    svc = Service(
        Settings(tmp_path, research_dir=research),
        provider=FakeProvider({**BARS, "NVDA": daily(62)}),
        today=lambda: TODAY,
        events=(EVENTS, EVENTS),
        sentiment=(sentiment, supply),
    )
    svc.run_update()
    assert sentiment.calls == 1  # red-lined stocks only
    v = svc.redlines("NVDA")
    assert v.overheat[0].state == "hit"  # $62 ≥ $55 target and 1% short
    assert v.thesis_broken[0].state == "ok" and "690 亿美元" in v.thesis_broken[0].message
    kinds = svc.data_status().set_index("ticker")["kind"]
    assert kinds["NVDA sentiment"] == "sentiment" and kinds["USDC supply"] == "supply"


def test_fake_price_provider_never_fetches_sentiment(tmp_path):
    svc = make_research(tmp_path)  # FakeProvider, no sentiment providers passed: nothing reaches the network
    assert not any(t.endswith((" sentiment", " supply")) for t in svc.data_status()["ticker"])


LEAD_FILE = "thesis_broken:\n  - text: NRC 挫折\n    status: {state: ok, checked: 2026-12-10, note: 无}\n"


def _lead(day, number, title="Prediction Markets; Public Interest Determinations"):
    from vibetrader.models import LeadDoc

    return LeadDoc(
        number, day, "Rule", "Commodity Futures Trading Commission", title, None, f"https://fr/{number}"
    )


def test_overview_thesis_cell_counts_new_leads(tmp_path):
    svc = make_research(tmp_path)
    redlines(svc, "MSFT", LEAD_FILE)
    before = svc.review("MSFT")
    svc.store.save_leads("MSFT", "NRC 挫折", [_lead(date(2026, 12, 12), "a"), _lead(date(2026, 12, 14), "b")])
    svc.store.save_leads("MSFT", "NRC 挫折", [_lead(date(2026, 12, 9), "old")])
    h = svc.overview().holdings.set_index("ticker")
    assert h.loc["MSFT", "thesis"] == "🟢 0/1 · 线索 2"
    after = svc.review("MSFT")
    assert (after.kind, after.label) == (before.kind, before.label)


def test_briefing_lists_leads_since_check(tmp_path):
    from vibetrader.valuation.briefing import render_briefing

    svc = make_research(tmp_path)
    redlines(svc, "NVDA", LEAD_FILE)
    svc.store.save_leads(
        "NVDA", "NRC 挫折", [_lead(date(2026, 12, 12), "a"), _lead(date(2026, 12, 9), "old")]
    )
    six = render_briefing(svc.changes("NVDA")).split("## 6.")[1]
    assert (
        "  - 新线索：2026-12-12 规则 · Commodity Futures Trading Commission："
        "[Prediction Markets; Public Interest Determinations](https://fr/a)"
    ) in six
    assert "https://fr/old" not in six


# --- focus list ---------------------------------------------------------------------------------------------
FOCUS_LINES = """
thesis_broken:
  - text: 某事发生
    status: {{state: {state}, checked: 2026-01-08, note: 测试}}
"""


def make_two_days(tmp_path):
    """make_research with a movable today: the first update runs on 2026-01-08."""
    research = tmp_path / "research"
    (research / "NVDA").mkdir(parents=True)
    (research / "NVDA" / "valuation.yaml").write_text(VALUATION, encoding="utf-8")
    (tmp_path / "holdings.csv").write_text(HEADER + "\n".join(HOLDINGS) + "\n", encoding="utf-8")
    (tmp_path / "watchlist.csv").write_text("ticker,note\nAMZN,\n", encoding="utf-8")
    redlines(tmp_path, "NVDA", FOCUS_LINES.format(state="ok"))
    days = [date(2026, 1, 8)]
    svc = Service(
        Settings(tmp_path, research_dir=research),
        provider=FakeProvider({**BARS, "NVDA": daily(62)}),
        today=lambda: days[0],
        events=(EVENTS, EVENTS),
    )
    svc.run_update()
    return svc, days


def test_run_update_saves_focus_snapshot(tmp_path):
    svc = make_research(tmp_path)
    ov = svc.overview()
    snap = svc.store.focus_snapshots()
    assert set(snap["date"]) == {svc.latest_day()}
    assert set(snap["ticker"]) == {*ov.holdings["ticker"], *ov.watch["ticker"]}
    assert dict(zip(snap["ticker"], snap["held"], strict=True))["AAPL"] == 1


def test_focus_without_baseline_says_so(tmp_path):
    view = make_research(tmp_path).focus()
    assert view.baseline is None
    assert view.message == "还没有上一次更新的记录，从下次更新开始比较变化。"


def test_focus_compares_with_previous_market_day(tmp_path):
    svc, days = make_two_days(tmp_path)
    redlines(svc, "NVDA", FOCUS_LINES.format(state="hit"))
    days[0] = TODAY
    svc.run_update()
    svc.run_update()  # a second update the same day keeps the previous market day as the baseline
    view = svc.focus()
    assert view.day == TODAY and view.baseline == date(2026, 1, 8)
    nvda = next(e for e in view.entries if e.ticker == "NVDA")
    assert nvda.items[0].text == "论文红线越线：「某事发生」" and nvda.icon == "🔴"


def test_focus_quiet_day_message(tmp_path):
    svc, days = make_two_days(tmp_path)
    days[0] = TODAY
    svc.run_update()
    view = svc.focus()
    standing = [e for e in view.entries if any(i.priority < 8 for i in e.items)]
    assert standing == []
    if not view.entries:
        assert view.message == "与 2026-01-08 相比没有变化。"
    ov = svc.overview()
    assert view.unchanged == len(ov.holdings) + len(ov.watch) - len(view.entries)


def test_focus_snapshot_failure_does_not_break_update(tmp_path, monkeypatch):
    svc = make_research(tmp_path)

    def boom(self):
        raise RuntimeError("bad check")

    monkeypatch.setattr(Service, "_overview_full", boom)
    report = svc.run_update()
    failed = {r.ticker: r.message for r in report.failed}
    assert "focus snapshot" in failed and "bad check" in failed["focus snapshot"]
    assert any(r.ok for r in report.results)  # the fetches before it are still reported


def test_overview_and_focus_computes_once(tmp_path, monkeypatch):
    svc = make_research(tmp_path)
    calls = []
    real = Service._overview_full
    monkeypatch.setattr(Service, "_overview_full", lambda self: calls.append(1) or real(self))
    ov, view = svc.overview_and_focus()
    assert len(calls) == 1
    assert list(ov.holdings["ticker"]) == list(svc.overview().holdings["ticker"])
    assert view.message == svc.focus().message


# --- call review --------------------------------------------------------------------------------------------
def test_call_review_after_one_update(tmp_path):
    from vibetrader.analysis.calls import HELD_LABELS, WATCH_LABELS

    view = make_research(tmp_path).call_review()  # one update: one snapshot day; NVDA has a valuation
    assert view.first_day == TODAY and view.note is None
    assert "NVDA" in set(view.details["ticker"]) and "AAPL" not in set(view.details["ticker"])  # AAPL: 建议 —
    assert (view.details["status_21"] == "未到期").all()
    assert set(view.summary["group"]) <= {*HELD_LABELS, *WATCH_LABELS} and not view.summary.empty
    assert view.summary["note"].str.startswith("样本太少").all()


def test_call_review_no_snapshots(tmp_path):
    svc = Service(
        Settings(tmp_path), provider=FakeProvider(BARS), today=lambda: TODAY, events=(EVENTS, EVENTS)
    )
    view = svc.call_review()
    assert view.note == "还没有保存的判断：每次更新会保存一次，之后这里才有内容。"
    assert view.details.empty and view.first_day is None


def test_update_keeps_prices_for_open_calls(tmp_path):
    from vibetrader.models import StockState

    svc = make(tmp_path)
    svc.store.save_focus_snapshot(
        date(2026, 1, 5), [StockState("NFLX", False, 1.0, None, None, "继续观察", "—", ())]
    )
    provider = FakeProvider({**BARS, "NFLX": daily(90)})
    svc.provider = provider
    svc.run_update()
    assert any(t == "NFLX" for t, *_ in provider.calls)


def test_fake_price_provider_never_fetches_institutions(tmp_path, monkeypatch):
    from vibetrader.market import holders

    def boom(self, ticker, day):
        raise AssertionError("Yahoo institutions must not be called in tests")

    monkeypatch.setattr(holders.YahooInstitutions, "fetch", boom)
    svc = make_research(tmp_path)  # FakeProvider and no institutions provider: nothing reaches the network
    redlines(svc, "NVDA")  # a red-line stock, so the job would otherwise run for it
    assert svc.redline_tickers() == ["NVDA"]
    svc.run_update()
    assert not any(t.endswith(" institutions") for t in svc.data_status()["ticker"])


def test_service_holders_view(tmp_path):
    from vibetrader.models import HolderFiling, InstitutionSnapshot

    svc = make_research(tmp_path)
    redlines(svc, "NVDA")
    now = datetime(2026, 12, 18, 18)
    svc.store.save_holder_filing(
        HolderFiling(
            "NVDA", "a", "SCHEDULE 13G", date(2026, 5, 1), date(2026, 3, 31), "FMR LLC", 1e8, 6.0, True
        ),
        now,
    )
    svc.store.save_holder_filing(
        HolderFiling(
            "NVDA", "b", "SCHEDULE 13G/A", date(2026, 11, 1), date(2026, 9, 30), "FMR LLC", 5e7, 3.0, True
        ),
        now,
    )
    svc.store.save_institutions(InstitutionSnapshot("NVDA", date(2026, 12, 18), 0.66, 1500))
    v = svc.holders("NVDA")
    assert v.ticker == "NVDA" and [r.filing.accession for r in v.rows] == ["b", "a"]
    assert v.rows[0].event == "below5" and v.institutions.inst_count == 1500
    assert [a.accession for a in svc.holder_alerts("NVDA")] == ["b"]
    assert svc.holders("AMZN").rows == [] and svc.holders("AMZN").institutions is None


def test_holder_alerts_carry_the_filing_date(tmp_path):
    from vibetrader.models import HolderFiling

    svc = make_research(tmp_path)
    redlines(svc, "NVDA")
    svc.store.save_holder_filing(
        HolderFiling(
            "NVDA", "a", "SCHEDULE 13D", date(2026, 11, 2), date(2026, 10, 30), "Elliott", 1e7, 6.2, True
        ),
        datetime(2026, 12, 18, 18),
    )
    [a] = svc.holder_alerts("NVDA")
    assert a.filed == date(2026, 11, 2)


def test_order_levels_view(tmp_path):
    svc = make_research(tmp_path)
    vf = tmp_path / "research" / "NVDA" / "valuation.yaml"
    vf.write_text(
        VALUATION
        + "bands:\n  - {low: 50, high: 60, label: 基准区间}\n  - {low: 66, high: 74, label: 需验证区间}\n",
        encoding="utf-8",
    )
    buy = svc.order_levels("NVDA", "buy")
    assert buy.ticker == "NVDA" and buy.side == "buy" and buy.close == 62 and buy.reason is None
    assert [lv.sources for lv in buy.levels] == [
        ("基准区间上沿",),
        ("基准区间下沿",),
    ]  # flat bars: no ATR, MAs at the close
    assert buy.earnings_note is None
    sell = svc.order_levels("nvda", "sell")
    assert [lv.sources[0] for lv in sell.levels] == ["需验证区间下沿", "需验证区间上沿"]


def test_order_levels_without_valuation(tmp_path):
    svc = make_research(tmp_path)
    v = svc.order_levels("AAPL", "buy")  # rising bars, no valuation file: technical levels only
    sources = {s for lv in v.levels for s in lv.sources}
    assert v.levels and not any("区间" in s for s in sources)
    assert v.earnings_note == "6 天后发布财报：财报前后价格可能跳空，挂单可能以远离预期的价格成交或完全错过。"


def test_order_levels_without_prices(tmp_path):
    svc = make_research(tmp_path)
    v = svc.order_levels("ZZZZ", "buy")
    assert v.levels == [] and v.reason == "还没有 ZZZZ 的价格数据。"
