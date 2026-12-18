import math
from datetime import date, timedelta

import pandas as pd

from vibetrader.analysis.levels import fill_rate, order_levels


def frame(rows):
    """rows: (close, low, high) per day."""
    start = date(2026, 1, 1)
    return pd.DataFrame(
        {
            "date": [start + timedelta(days=i) for i in range(len(rows))],
            "close": [r[0] for r in rows],
            "low": [r[1] for r in rows],
            "high": [r[2] for r in rows],
        }
    )


SIX = frame([(100, 99, 101), (100, 96, 101), (98, 97, 99), (99, 95, 103), (100, 99, 102), (101, 100, 104)])


def test_fill_rate_by_hand():
    assert fill_rate(SIX, -0.03, "buy", 1, min_samples=1) == 3 / 5
    assert fill_rate(SIX, -0.03, "buy", 5, min_samples=1) == 1.0  # only day 0 has a full 5-day window
    assert fill_rate(SIX, 0.02, "sell", 1, min_samples=1) == 3 / 5


def test_fill_rate_too_few_samples():
    assert fill_rate(SIX, -0.03, "buy", 1) is None  # default needs 60 samples


def test_fill_rate_skips_bad_lows():
    bad = SIX.copy()
    bad.loc[2, "low"] = 0.0  # a broken bar must not count as a fill
    bad.loc[4, "low"] = float("nan")
    # samples whose next day is a bad bar (i=1, i=3) are skipped: i0 hit, i2 hit, i4 no → 2/3
    assert fill_rate(bad, -0.03, "buy", 1, min_samples=1) == 2 / 3


def bars(n=80, close=100.0, atr=2.0, sma50=95.0, sma200=90.0):
    b = frame([(close, close - 1, close + 1)] * n)
    b.loc[n - 30, "low"] = 92.0  # 60-day low
    b.loc[n - 5, "low"] = 97.0  # 20-day low
    b.loc[n - 10, "high"] = 104.0  # 20-day high
    b["atr14"], b["sma50"], b["sma200"] = atr, sma50, sma200
    return b


def test_buy_levels_below_close_sorted_and_merged():
    levels = order_levels(bars(), "buy", [("基准区间上沿", 98.05), ("明显悲观上沿", 80.0)])
    prices = [lv.price for lv in levels]
    assert all(p < 100 for p in prices) and prices == sorted(prices, reverse=True) and len(levels) <= 8
    # close − 1 ATR = 98.0 and the band edge 98.05 are within 0.3%: one row, both sources
    merged = [lv for lv in levels if "现价 − 1 个平常日波动" in lv.sources]
    assert len(merged) == 1 and "基准区间上沿" in merged[0].sources
    sources = {s for lv in levels for s in lv.sources}
    assert {"20 日最低", "60 日最低", "50 日均线", "200 日均线", "现价 − 2 个平常日波动"} <= sources
    assert math.isclose(merged[0].distance, -0.02, abs_tol=0.001)


def test_sell_levels_above_close():
    levels = order_levels(bars(), "sell", [("需验证区间下沿", 110.0)])
    assert levels and all(lv.price > 100 for lv in levels)
    assert {"20 日最高", "现价 + 1 个平常日波动", "需验证区间下沿"} <= {
        s for lv in levels for s in lv.sources
    }
    assert [lv.price for lv in levels] == sorted(lv.price for lv in levels)


def test_nan_indicators_left_out():
    levels = order_levels(bars(atr=float("nan"), sma50=float("nan"), sma200=float("nan")), "buy", [])
    sources = {s for lv in levels for s in lv.sources}
    assert not sources & {"50 日均线", "200 日均线", "现价 − 1 个平常日波动"}
    assert "20 日最低" in sources


def test_level_equal_to_close_left_out():
    levels = order_levels(bars(sma50=100.0), "buy", [("基准区间上沿", 100.0)])
    assert all(lv.price < 100 for lv in levels)
    assert "50 日均线" not in {s for lv in levels for s in lv.sources}


def test_levels_more_than_25_percent_away_are_left_out():
    levels = order_levels(
        bars(), "buy", [("基准区间上沿", 76.0), ("基准区间下沿", 30.0)]
    )  # 76 = -24%, 30 = -70%
    sources = {s for lv in levels for s in lv.sources}
    assert "基准区间上沿" in sources and "基准区间下沿" not in sources
    assert all(lv.distance >= -0.25 for lv in levels)
    sell = order_levels(bars(), "sell", [("牛市定价下沿", 126.0)])  # +26%
    assert "牛市定价下沿" not in {s for lv in sell for s in lv.sources}
