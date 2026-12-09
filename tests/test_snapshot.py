import math
from datetime import date

import pandas as pd
import pytest

from vibetrader.analysis.snapshot import (
    account_history,
    account_on,
    benchmark_changes,
    close_on_or_before,
    day_pnl,
    positions_table,
)
from vibetrader.models import Action, Trade

D = date.fromisoformat


def px(data: dict[str, dict[str, float]]) -> pd.DataFrame:
    rows = [
        {"ticker": t, "date": D(d), "open": c, "high": c, "low": c, "close": c, "volume": 1.0}
        for t, series in data.items()
        for d, c in series.items()
    ]
    return pd.DataFrame(rows).sort_values(["ticker", "date"]).reset_index(drop=True)


def t(d, action, ticker=None, shares=None, price=None, amount=None, strategy=""):
    return Trade(D(d), Action(action), ticker, shares, price, amount, strategy=strategy)


BASE = [t("2026-01-02", "DEPOSIT", amount=1000), t("2026-01-02", "BUY", "AAPL", 10, 100)]
PRICES = px({"AAPL": {"2026-01-02": 100, "2026-01-05": 110}})


def test_close_on_or_before():
    assert close_on_or_before(PRICES, "AAPL", D("2026-01-04")) == (100, D("2026-01-02"))
    c, d = close_on_or_before(PRICES, "AAPL", D("2026-01-01"))
    assert math.isnan(c) and d is None


def test_account_value_and_day_change():
    h = account_history(BASE, PRICES, D("2026-01-02"), D("2026-01-05")).set_index("date")
    assert h.loc[D("2026-01-02"), "total"] == pytest.approx(1000)
    assert h.loc[D("2026-01-05"), "total"] == pytest.approx(1100)
    assert h.loc[D("2026-01-05"), "day_change"] == pytest.approx(100)
    assert h.loc[D("2026-01-05"), "day_change_pct"] == pytest.approx(0.1)
    assert math.isnan(h.loc[D("2026-01-02"), "day_change"])
    assert h.loc[D("2026-01-05"), "missing"] == ""


def test_cash_flow_excluded_from_day_change():
    tr = BASE + [t("2026-01-05", "DEPOSIT", amount=500)]
    h = account_history(tr, PRICES, D("2026-01-02"), D("2026-01-05")).set_index("date")
    row = h.loc[D("2026-01-05")]
    assert row["total"] == pytest.approx(1600)
    assert row["net_cash_flow"] == pytest.approx(500)
    assert row["day_change"] == pytest.approx(100)


def test_weekend_trade_and_date():
    tr = BASE + [t("2026-01-03", "BUY", "AAPL", 1, 100)]  # Saturday
    h = account_history(tr, PRICES, D("2026-01-02"), D("2026-01-05")).set_index("date")
    assert D("2026-01-03") in h.index
    # 11 shares valued at Friday's close 100, cash 1000-1000-100
    assert h.loc[D("2026-01-03"), "market_value"] == pytest.approx(1100)
    assert h.loc[D("2026-01-03"), "total"] == pytest.approx(1000)


def test_missing_price_flags_total():
    tr = BASE + [t("2026-01-02", "BUY", "BADX", 1, 10)]
    h = account_history(tr, PRICES, D("2026-01-02"), D("2026-01-05")).set_index("date")
    assert h.loc[D("2026-01-05"), "missing"] == "BADX"
    assert math.isnan(h.loc[D("2026-01-05"), "total"])
    assert math.isnan(h.loc[D("2026-01-05"), "day_change"])


def test_positions_table_columns_and_values():
    tr = [
        t("2026-01-02", "DEPOSIT", amount=3000),
        t("2026-01-02", "BUY", "AAPL", 10, 100, strategy="swing"),
        t("2026-01-02", "BUY", "MSFT", 5, 200, strategy="long-term"),
    ]
    prices = px(
        {"AAPL": {"2026-01-02": 100, "2026-01-05": 110}, "MSFT": {"2026-01-02": 200, "2026-01-05": 190}}
    )
    pt = positions_table(tr, prices, D("2026-01-05")).set_index("ticker")
    a = pt.loc["AAPL"]
    assert a["market_value"] == pytest.approx(1100)
    assert a["unrealized_pnl"] == pytest.approx(100) and a["unrealized_pct"] == pytest.approx(0.1)
    assert a["prev_close"] == 100 and a["day_change_pct"] == pytest.approx(0.1)
    assert a["day_pnl"] == pytest.approx(100)
    # account = cash 1000 + 1100 + 950
    assert a["weight"] == pytest.approx(1100 / 3050)
    assert a["strategies"] == "swing" and not a["stale"]
    assert pt.loc["MSFT", "day_pnl"] == pytest.approx(-50)


def test_positions_table_stale_flag():
    tr = [t("2026-01-02", "BUY", "AAPL", 1, 100), t("2026-01-02", "BUY", "MSFT", 1, 100)]
    prices = px({"AAPL": {"2026-01-02": 100, "2026-01-05": 110}, "MSFT": {"2026-01-02": 100}})
    pt = positions_table(tr, prices, D("2026-01-05")).set_index("ticker")
    assert bool(pt.loc["MSFT", "stale"]) and pt.loc["MSFT", "price_date"] == D("2026-01-02")
    assert not bool(pt.loc["AAPL", "stale"])


def test_positions_table_empty():
    pt = positions_table([], PRICES, D("2026-01-05"))
    assert pt.empty and "ticker" in pt.columns


PX2 = px({"AAPL": {"2026-01-02": 100, "2026-01-05": 110}, "SPY": {"2026-01-02": 1, "2026-01-05": 1}})


def test_day_pnl_buy_today_counts_from_trade_price():
    tr = [t("2026-01-02", "DEPOSIT", amount=20000), t("2026-01-05", "BUY", "AAPL", 100, 110)]
    assert day_pnl(tr, PX2, D("2026-01-05")) == {"AAPL": pytest.approx(0)}


def test_day_pnl_add_to_position_today():
    tr = [t("2026-01-02", "BUY", "AAPL", 100, 100), t("2026-01-05", "BUY", "AAPL", 100, 105)]
    # old 100 shares +10 each, new 100 shares +5 each
    assert day_pnl(tr, PX2, D("2026-01-05"))["AAPL"] == pytest.approx(1500)


def test_day_pnl_sold_out_today_included():
    tr = [t("2026-01-02", "BUY", "AAPL", 10, 100), t("2026-01-05", "SELL", "AAPL", 10, 115)]
    assert day_pnl(tr, PX2, D("2026-01-05"))["AAPL"] == pytest.approx(150)


def test_day_pnl_weekend_trade_counted_on_next_market_day():
    tr = [t("2026-01-03", "BUY", "AAPL", 10, 105)]  # Saturday
    assert day_pnl(tr, PX2, D("2026-01-05"))["AAPL"] == pytest.approx(50)


def test_account_on_matches_sum_of_day_pnl():
    tr = [
        t("2026-01-02", "DEPOSIT", amount=10000),
        t("2026-01-02", "BUY", "AAPL", 20, 100),
        t("2026-01-03", "DEPOSIT", amount=500),  # Saturday
        Trade(D("2026-01-05"), Action.SELL, "AAPL", 5, 112, None, fees=2),
        Trade(D("2026-01-05"), Action.BUY, "MSFT", 3, 50, None, fees=1),
    ]
    prices = px(
        {"AAPL": {"2026-01-02": 100, "2026-01-05": 110}, "MSFT": {"2026-01-02": 48, "2026-01-05": 49}}
    )
    acct = account_on(tr, prices, D("2026-01-05"))
    assert acct["net_cash_flow"] == pytest.approx(500)
    assert acct["day_change"] == pytest.approx(sum(day_pnl(tr, prices, D("2026-01-05")).values()))
    assert acct["day_change"] == pytest.approx(15 * 10 + 5 * 12 - 2 + 3 * (49 - 50) - 1)
    assert acct["total"] == pytest.approx(10000 + 500 + acct["day_change"])


def test_stale_position_shows_no_move():
    tr = [t("2026-01-02", "BUY", "AAPL", 1, 100), t("2026-01-02", "BUY", "MSFT", 1, 100)]
    prices = px(
        {"AAPL": {"2026-01-02": 100, "2026-01-05": 110}, "MSFT": {"2025-12-31": 90, "2026-01-02": 100}}
    )
    pt = positions_table(tr, prices, D("2026-01-05")).set_index("ticker")
    assert pt.loc["MSFT", "day_change_pct"] == 0 and pt.loc["MSFT", "day_pnl"] == 0


def test_benchmark_changes():
    prices = px({"SPY": {"2026-01-02": 100, "2026-01-05": 102}})
    ch = benchmark_changes(prices, ["SPY", "QQQ"], D("2026-01-05"))
    assert ch["SPY"] == pytest.approx(0.02) and math.isnan(ch["QQQ"])
