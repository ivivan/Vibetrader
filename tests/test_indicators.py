import math

import pandas as pd
import pytest

from vibetrader.analysis.indicators import indicators


def series(n):
    return pd.Series(range(1, n + 1), index=pd.bdate_range("2025-01-01", periods=n).date, dtype=float)


def test_sma_and_52w():
    ind = indicators(series(260))
    assert ind["sma50"] == pytest.approx(sum(range(211, 261)) / 50)
    assert ind["sma200"] == pytest.approx(sum(range(61, 261)) / 200)
    assert ind["high_52w"] == 260 and ind["low_52w"] == 9
    assert ind["pct_from_high"] == 0 and ind["pct_from_low"] == pytest.approx(260 / 9 - 1)


def test_short_history_gives_nan():
    ind = indicators(series(30))
    assert math.isnan(ind["sma50"]) and math.isnan(ind["sma200"])
    assert ind["high_52w"] == 30


def test_empty_series_all_nan():
    assert all(math.isnan(v) for v in indicators(pd.Series(dtype=float)).values())
