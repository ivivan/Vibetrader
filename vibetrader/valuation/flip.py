"""Flip test (翻转测试): does the valuation's verdict survive small changes in the key assumptions?

Every scenario's multiples move ±20% and its discount rate ±2 points (where the file has one); the weighted value
(base value without probabilities) under the pessimistic and the optimistic set gives a range. A price outside the
range keeps its verdict; a price inside it flips. A check only: the file and the valuation shown never change.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from vibetrader.valuation.engine import evaluate
from vibetrader.valuation.params import ValuationError, ValuationFile

MULTIPLE_INPUTS = ("ev_sales", "ev_ebitda", "ev_gross_profit", "segment_ev_sales")
RATE_INPUT = "discount_rate"
MULTIPLE_SHIFT = 0.20
RATE_SHIFT = 0.02


@dataclass(frozen=True)
class FlipResult:
    low: float
    high: float
    price: float
    verdict: Literal["cheap", "dear", "flips"]
    text: str


def _shifted(vf: ValuationFile, factor: float, rate_delta: float) -> ValuationFile:
    def move(name: str, p):
        if name in MULTIPLE_INPUTS:
            return replace(p, value=p.value * factor)
        if name == RATE_INPUT:
            return replace(p, value=p.value + rate_delta)
        return p

    scenarios = {s: {k: move(k, p) for k, p in inputs.items()} for s, inputs in vf.scenarios.items()}
    return replace(vf, scenarios=scenarios)


def _value(vf: ValuationFile, price: float, price_date: date, today: date) -> tuple[float | None, bool]:
    r = evaluate(vf, price, price_date, today)
    if r.weighted is not None:
        return r.weighted, True
    try:
        base = r.value("base")
    except (KeyError, TypeError):
        return None, False
    return (None if math.isnan(base) else base), False


def flip_test(vf: ValuationFile, price: float, price_date: date, today: date) -> FlipResult | None:
    """None when no scenario has a multiple or a rate, or a shifted file cannot be valued."""
    names = {k for inputs in vf.scenarios.values() for k in inputs}
    has_rate = RATE_INPUT in names
    if not names & {*MULTIPLE_INPUTS, RATE_INPUT}:
        return None
    try:
        low, weighted = _value(_shifted(vf, 1 - MULTIPLE_SHIFT, RATE_SHIFT), price, price_date, today)
        high, _ = _value(_shifted(vf, 1 + MULTIPLE_SHIFT, -RATE_SHIFT), price, price_date, today)
    except (ValuationError, ValueError, ZeroDivisionError):
        return None
    if low is None or high is None:
        return None
    low, high = min(low, high), max(low, high)
    what = "加权估值" if weighted else "基准估值"
    rate = "（折现率 ±2 个百分点）" if has_rate else ""
    head = f"倍数上下浮动 20%{rate}时，{what}在 ${low:,.2f}–${high:,.2f}"
    if not weighted:
        head += "（没有概率，用基准情景）"
    if price < low:
        verdict, tail = "cheap", f"，现价 ${price:,.2f} 始终低于它：结论稳定（偏便宜）。"
    elif price > high:
        verdict, tail = "dear", f"，现价 ${price:,.2f} 始终高于它：结论稳定（偏贵）。"
    else:
        verdict, tail = "flips", f"，现价 ${price:,.2f} 落在这个范围内：结论会翻转，估值对假设很敏感。"
    return FlipResult(low, high, price, verdict, head + tail)
