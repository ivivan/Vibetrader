import math

import numpy as np
import pandas as pd
import pytest

from vibetrader.analysis.technicals import add_technicals, atr, bollinger, latest_signals, macd, rsi

# StockCharts RSI worked example
SC = [
    44.34,
    44.09,
    44.15,
    43.61,
    44.33,
    44.83,
    45.10,
    45.42,
    45.84,
    46.08,
    45.89,
    46.03,
    45.61,
    46.28,
    46.28,
    46.00,
]


def bars(close, high=None, low=None, volume=1000.0):
    close = pd.Series(close, dtype=float)
    days = pd.bdate_range("2025-01-01", periods=len(close)).date
    return pd.DataFrame(
        {
            "ticker": "T",
            "date": days,
            "open": close,
            "high": close if high is None else high,
            "low": close if low is None else low,
            "close": close,
            "volume": volume,
        }
    )


def test_rsi_reference_values():
    r = rsi(pd.Series(SC))
    assert math.isnan(r.iloc[13])
    # first 14 changes: gains sum 3.34, losses sum 1.40 (StockCharts shows 70.53/66.32 from rounded averages)
    g, l = 3.34 / 14, 1.40 / 14
    assert r.iloc[14] == pytest.approx(100 - 100 / (1 + g / l))  # 70.46
    g, l = g * 13 / 14, (l * 13 + 0.28) / 14  # next change is -0.28
    assert r.iloc[15] == pytest.approx(100 - 100 / (1 + g / l))  # 66.25


def test_rsi_all_gains_is_100():
    assert rsi(pd.Series(range(1, 40), dtype=float)).iloc[-1] == 100


def test_macd_hist_and_constant():
    s = pd.Series(np.linspace(10, 50, 60))
    m = macd(s)
    assert list(m.columns) == ["macd", "macd_signal", "macd_hist"]
    assert (m["macd_hist"] - (m["macd"] - m["macd_signal"])).abs().max() < 1e-12
    assert m["macd"].iloc[-1] > 0  # rising series: fast EMA above slow
    flat = macd(pd.Series([5.0] * 60))
    assert flat.abs().max().max() == 0


def test_bollinger_population_std():
    s = pd.Series([1.0, 2.0, 3.0, 4.0])
    b = bollinger(s, n=4, k=2)
    std = np.std([1, 2, 3, 4])  # ddof=0
    assert b["bb_mid"].iloc[-1] == 2.5
    assert b["bb_upper"].iloc[-1] == pytest.approx(2.5 + 2 * std)
    assert b["bb_lower"].iloc[-1] == pytest.approx(2.5 - 2 * std)
    assert math.isnan(b["bb_mid"].iloc[2])


def test_atr_constant_range():
    n = 30
    close = pd.Series([10.0] * n)
    a = atr(close + 1, close - 1, close)
    assert math.isnan(a.iloc[12]) and a.iloc[13] == pytest.approx(2) and a.iloc[-1] == pytest.approx(2)


def test_atr_uses_gap_from_previous_close():
    close = pd.Series([10.0] * 15 + [20.0])
    a = atr(close, close, close)  # zero intraday range; one gap of 10
    assert a.iloc[-1] == pytest.approx((0 * 13 + 10) / 14)


def test_add_technicals_and_latest_signals():
    close = list(np.linspace(100, 200, 260))
    vol = [1000.0] * 259 + [3000.0]
    t = add_technicals(bars(close, high=[c + 2 for c in close], low=[c - 2 for c in close], volume=vol))
    for col in [
        "sma50",
        "sma200",
        "bb_mid",
        "bb_upper",
        "bb_lower",
        "rsi14",
        "macd",
        "macd_signal",
        "macd_hist",
        "atr14",
        "vol_avg20",
    ]:
        assert col in t.columns
    sig = latest_signals(t)
    assert sig["above_sma50"] is True and sig["above_sma200"] is True
    assert sig["rsi14"] == 100 and sig["macd_above_signal"] in (True, False)
    assert sig["atr_pct"] == pytest.approx(t["atr14"].iloc[-1] / 200)
    assert sig["volume_ratio"] == pytest.approx(3000 / ((1000 * 19 + 3000) / 20))


def test_flat_series():
    sig = latest_signals(add_technicals(bars([50.0] * 60)))
    assert sig["atr_pct"] == 0 and sig["above_sma50"] is False


def test_short_history_nan():
    sig = latest_signals(add_technicals(bars([10.0, 11.0, 12.0])))
    assert sig["above_sma50"] is None and sig["macd_above_signal"] is None
    assert math.isnan(sig["rsi14"]) and sig["above_sma200"] is None


def test_empty_bars():
    sig = latest_signals(add_technicals(bars([])))
    assert sig["above_sma50"] is None and math.isnan(sig["atr_pct"])


def test_one_missing_close_does_not_blank_indicators():
    close = list(np.linspace(100, 160, 80))
    close[40] = np.nan  # Yahoo occasionally returns an empty row
    sig = latest_signals(add_technicals(bars(close, high=[c + 1 for c in close], low=[c - 1 for c in close])))
    assert not math.isnan(sig["rsi14"]) and not math.isnan(sig["atr_pct"])
