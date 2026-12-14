"""Cash-flow check: the lasting free-cash-flow margin a scenario's value requires (never changes a value).

Design: docs/superpowers/specs/2026-12-14-probability-tree-and-cash-check-design.md
"""

from __future__ import annotations

from datetime import date

from vibetrader.models import Fact

LONG_RUN_GROWTH = 0.03  # revenue growth for ever, after the fade
FADE_YEARS = 10  # years over which growth falls to the long-run rate
DEFAULT_PREMIUM = 0.07  # default discount rate = 10-year Treasury + this
HIGH_MARGIN = 0.25  # few companies keep a free-cash-flow margin above this for long
# the fade starts from the scenario's growth but at most this (the reality check's "fast growth" line), so a fast
# ramp to the target year is not also credited with years of very fast growth afterwards
MAX_START_GROWTH = 0.40

FCF_ITEMS = ("revenue_ttm", "operating_cash_flow_ttm", "capex_ttm", "sbc_ttm")


def required_margin(
    value: float, revenue: float, growth: float, rate: float, segment_revenue: float = 0.0
) -> float:
    """Margin m with value = Σ revenue_t × m / (1 + rate)^t, t = 1 being the target year.

    Core revenue grows g_k = growth − (growth − 3%)·k/10 in the k-th year after the target year (k = 1…10),
    then 3% for ever; a second business grows 3% from the start. m enters linearly: one division.
    """
    g, n = LONG_RUN_GROWTH, FADE_YEARS
    if rate <= g:
        raise ValueError(f"discount rate must be above the long-run growth {g:.0%}")
    core, segment = revenue, segment_revenue
    pv = (core + segment) / (1 + rate)
    for k in range(1, n + 1):
        core *= 1 + growth - (growth - g) * k / n
        segment *= 1 + g
        pv += (core + segment) / (1 + rate) ** (k + 1)
    pv += (core + segment) * (1 + g) / (rate - g) / (1 + rate) ** (n + 1)
    return value / pv


def fcf_margin_now(facts: dict[str, Fact]) -> tuple[float, date] | None:
    """(Operating cash flow − capital spending − stock-based pay) ÷ revenue, last 12 months, and its period end.

    None unless all four facts exist for the same period end and revenue is positive.
    """
    found = [facts.get(item) for item in FCF_ITEMS]
    if any(f is None for f in found) or len({f.period_end for f in found}) != 1:
        return None
    revenue, ocf, capex, sbc = found
    if revenue.value <= 0:
        return None
    return (ocf.value - capex.value - sbc.value) / revenue.value, revenue.period_end
