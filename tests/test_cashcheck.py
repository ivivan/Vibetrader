from datetime import date

import pytest

from vibetrader.models import Fact
from vibetrader.valuation.cashcheck import fcf_margin_now, required_margin


def test_constant_growth_is_a_growing_perpetuity():
    # growth already at the long-run 3%: PV of 100 a year growing 3% at 10% = 100 / 0.07
    assert required_margin(100 / 0.07 * 0.10, 100.0, 0.03, 0.10) == pytest.approx(0.10)


def test_segment_counts_as_revenue_at_long_run_growth():
    assert required_margin(150 / 0.07 * 0.10, 100.0, 0.03, 0.10, segment_revenue=50.0) == pytest.approx(0.10)


def test_faster_growth_needs_lower_margin():
    assert required_margin(1000, 100, 0.40, 0.12) < required_margin(1000, 100, 0.10, 0.12)


def test_fade_reaches_long_run_growth_after_ten_years():
    # year 1 = 100; years 2..11 grow g_k = g0 − (g0 − 3%)·k/10; then 3% for ever
    g0, r = 0.23, 0.12
    revenue, pv = 100.0, 100.0 / (1 + r)
    for k in range(1, 11):
        revenue *= 1 + g0 - (g0 - 0.03) * k / 10
        pv += revenue / (1 + r) ** (k + 1)
    pv += revenue * 1.03 / (r - 0.03) / (1 + r) ** 11
    assert required_margin(500.0, 100.0, g0, r) == pytest.approx(500.0 / pv)


def test_rate_must_exceed_long_run_growth():
    with pytest.raises(ValueError):
        required_margin(1000, 100, 0.2, 0.03)


def _f(item, value, end=date(2026, 9, 30)):
    return Fact("RKLB", 1, item, value, end, "10-Q", "a", date(2026, 11, 9), "tag")


def test_fcf_margin_now_and_mismatched_periods():
    facts = {
        "revenue_ttm": _f("revenue_ttm", 1000.0),
        "operating_cash_flow_ttm": _f("operating_cash_flow_ttm", -100.0),
        "capex_ttm": _f("capex_ttm", 50.0),
        "sbc_ttm": _f("sbc_ttm", 50.0),
    }
    assert fcf_margin_now(facts) == (pytest.approx(-0.20), date(2026, 9, 30))
    facts["capex_ttm"] = _f("capex_ttm", 50.0, date(2025, 12, 31))
    assert fcf_margin_now(facts) is None
    del facts["capex_ttm"]
    assert fcf_margin_now(facts) is None
