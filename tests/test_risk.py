import math
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd
import pytest

from vibetrader.analysis.risk import daily_sd, earnings_reaction, market_fit, month_range, own_groups

rng = np.random.default_rng(1)


def _series(returns, start=date(2025, 1, 2)) -> pd.Series:
    """Closes compounding `returns` from 100 over business days (one more close than returns)."""
    days = list(pd.bdate_range(start, periods=len(returns) + 1).date)
    closes = 100 * np.cumprod(np.concatenate([[1.0], 1 + np.asarray(returns, dtype=float)]))
    return pd.Series(closes, index=days)


def test_daily_sd_needs_60_returns():
    assert math.isnan(daily_sd(_series(rng.normal(0, 0.02, 59))))
    assert daily_sd(_series(np.tile([0.01, -0.01], 40))) == pytest.approx(0.01, rel=0.02)


def test_month_range():
    assert month_range(0.01) == pytest.approx(0.01 * math.sqrt(21))


def test_market_fit_beta_and_own_share():
    m = rng.normal(0, 0.01, 300)
    beta, own = market_fit(_series(2 * m), _series(m))
    assert beta == pytest.approx(2.0, abs=1e-6) and own == pytest.approx(0.0, abs=1e-6)
    _, own = market_fit(_series(rng.normal(0, 0.03, 300)), _series(m))
    assert own > 0.9


def test_market_fit_short_history():
    m = rng.normal(0, 0.01, 50)
    assert all(math.isnan(x) for x in market_fit(_series(m), _series(m)))


def test_market_fit_flat_series():
    m = rng.normal(0, 0.01, 100)
    assert all(math.isnan(x) for x in market_fit(_series(np.zeros(100)), _series(m)))


def test_earnings_reaction_before_and_after():
    s = _series(np.zeros(30))
    days = list(s.index)
    s.loc[days[10] :] *= 1.10  # +10% on day 10's close
    s.loc[days[20] :] *= 0.95  # −5% on day 20's close
    before_open = datetime.combine(days[10], time(8, 0))
    after_close = datetime.combine(days[19], time(16, 5))
    move, n = earnings_reaction(s, [before_open, after_close], days[-1])
    assert n == 2 and move == pytest.approx((0.10 + 0.05) / 2)


def test_earnings_reaction_skips_unknown_time_and_future():
    s = _series(np.zeros(30))
    days = list(s.index)
    unknown = datetime.combine(days[5], time(0, 0))
    future = datetime.combine(days[-1], time(16, 5))  # reaction day after last_day
    move, n = earnings_reaction(s, [unknown, future], days[-1])
    assert math.isnan(move) and n == 0


def test_earnings_reaction_weekend():
    s = _series(np.zeros(30))
    days = list(s.index)
    monday = next(d for d in days[1:] if d.weekday() == 0)
    s.loc[monday:] *= 1.08
    sunday = datetime.combine(monday - timedelta(days=1), time(17, 0))
    move, n = earnings_reaction(s, [sunday], days[-1])
    assert n == 1 and move == pytest.approx(0.08)


def test_earnings_reaction_last_eight():
    s = _series(np.zeros(60))
    days = list(s.index)
    whens = [datetime.combine(days[i], time(8, 0)) for i in range(2, 50, 4)]  # 12 announcements
    assert earnings_reaction(s, whens, days[-1])[1] == 8


def test_own_groups():
    m = rng.normal(0, 0.01, 200)
    theme = rng.normal(0, 0.02, 200)
    a = _series(m + theme + rng.normal(0, 0.005, 200))
    b = _series(m + theme + rng.normal(0, 0.005, 200))
    c = _series(m + rng.normal(0, 0.02, 200))  # only the market in common
    groups, short, count = own_groups({"A": a, "B": b, "C": c}, _series(m))
    assert [g for g, _ in groups] == [["A", "B"]] and groups[0][1] > 0.5
    assert short == [] and count == 2


def test_groups_too_short_ticker():
    m = rng.normal(0, 0.01, 200)
    new = _series(rng.normal(0, 0.02, 40), start=date(2025, 9, 1))
    _, short, count = own_groups({"A": _series(m * 2), "NEW": new}, _series(m))
    assert short == ["NEW"] and count == 2


def test_groups_pair_needs_shared_days():
    m = rng.normal(0, 0.01, 300)
    theme = rng.normal(0, 0.02, 300)
    market = _series(m)
    z = _series(m + theme + rng.normal(0, 0.002, 300))
    x = z.iloc[:280] * 1.0  # stops 20 days early: under 60 days shared with y inside the last 120
    y = z.iloc[230:] * 1.0  # only the last 70 returns: beta measurable
    groups, short, count = own_groups({"X": x, "Y": y, "Z": z}, market)
    assert short == [] and [g for g, _ in groups] == [["X", "Y", "Z"]] and count == 1  # linked through Z only


def test_earnings_reaction_counts_each_day_once():
    s = _series(np.zeros(30))
    days = list(s.index)
    s.loc[days[10] :] *= 1.10
    twice = [
        datetime.combine(days[9], time(16, 5)),
        datetime.combine(days[9], time(17, 0)),
    ]  # same report, two times
    assert earnings_reaction(s, twice, days[-1]) == (pytest.approx(0.10), 1)


def test_market_fit_ignores_non_finite_returns():
    """A zero close makes the next return infinite; it is skipped, not turned into a numpy warning and NaN."""
    import warnings

    import numpy as np

    idx = pd.bdate_range("2026-01-01", periods=200)
    rng = np.random.default_rng(1)
    m = pd.Series(100 * np.cumprod(1 + rng.normal(0, 0.01, 200)), index=idx)
    s = m * 2
    s.iloc[50] = 0.0
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        beta, own = market_fit(s, m)
    assert np.isfinite(beta) and np.isfinite(own)
