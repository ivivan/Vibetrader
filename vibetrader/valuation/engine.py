"""Recompute a valuation file against a price: scenario values, band, implied expectation, checks."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from vibetrader.models import Fact
from vibetrader.valuation.cashcheck import (
    DEFAULT_PREMIUM,
    FCF_ITEMS,
    HIGH_MARGIN,
    LONG_RUN_GROWTH,
    MAX_START_GROWTH,
    fcf_margin_now,
    required_margin,
)
from vibetrader.valuation.models import MODELS, implied, value_per_share
from vibetrader.valuation.params import SCENARIOS, Band, ValuationFile

STALE_DAYS = 7
FAST_GROWTH = 0.40  # yearly revenue growth few companies sustain for several years
SENSITIVITY_STEPS = (0.6, 0.8, 1.0, 1.2, 1.4)
MULTIPLES = ("ev_sales", "ev_ebitda")
DEFAULT_LABELS = ("悲观定价", "合理区间", "需验证区间", "充分乐观定价")


@dataclass(frozen=True)
class Check:
    level: str  # "error" | "warning" | "info"
    message: str


@dataclass(frozen=True)
class CashCheck:
    """Lasting free-cash-flow margin a scenario's value requires (a check only)."""

    margin: float
    rate: float
    rate_is_default: bool  # True: 10-year Treasury + DEFAULT_PREMIUM, the file gave no usable rate


REVENUE_MODELS = ("ev_sales", "risk_adjusted_revenue")  # models with a target-year revenue


@dataclass
class ValuationResult:
    ticker: str
    model: str
    price: float | None
    price_date: date | None
    price_from_file: bool
    what_if: bool
    scenarios: pd.DataFrame  # scenario, value, upside, probability
    weighted: float | None
    bands: list[Band]
    band: str | None
    closest: str | None
    implied: dict[str, float]
    sensitivity: pd.DataFrame | None  # rows: first variable, columns: second, cells: value per share
    sensitivity_vars: tuple[str, str] | None
    checks: list[Check] = field(default_factory=list)
    # reality check against the latest SEC facts (empty when the facts or a target year are missing)
    growth: dict[str, float] = field(default_factory=dict)  # yearly revenue growth needed, per scenario
    share_change: dict[str, float] = field(default_factory=dict)  # diluted shares in file vs outstanding now
    revenue_now: Fact | None = None
    shares_now: Fact | None = None
    # cash-flow check: per scenario; empty with cash_note = "model" | "facts" | "too_close" | "rate" when skipped
    cash: dict[str, CashCheck] = field(default_factory=dict)
    cash_note: str | None = None
    fcf_now: tuple[float, date] | None = None  # today's free-cash-flow margin (12 months) and its period end
    fcf_note: str | None = (
        None  # why fcf_now is missing: "missing" (items not stored) | "period" (dates differ)
    )
    tnx: float | None = None  # 10-year Treasury yield in percent, as passed in (for the default-rate label)

    def value(self, scenario: str) -> float:
        return float(self.scenarios.set_index("scenario").loc[scenario, "value"])


def classify(price: float, bands: list[Band]) -> str | None:
    """Label of the band holding the price (edges inclusive); in a gap → between the two neighbours."""
    if not bands:
        return None
    lo = lambda b: -math.inf if b.low is None else b.low
    hi = lambda b: math.inf if b.high is None else b.high
    ordered = sorted(bands, key=lambda b: (lo(b), hi(b)))
    for b in ordered:
        if lo(b) <= price <= hi(b):
            return b.label
    below = [b for b in ordered if hi(b) < price]
    above = [b for b in ordered if lo(b) > price]
    if below and above:
        return f"介于「{max(below, key=hi).label}」与「{min(above, key=lo).label}」之间"
    if above:
        return f"低于「{above[0].label}」"
    return f"高于「{max(below, key=hi).label}」"


def default_bands(bear: float, base: float, bull: float) -> list[Band]:
    a, b, c = sorted((bear, base, bull))
    return [
        Band(None, a, DEFAULT_LABELS[0]),
        Band(a, b, DEFAULT_LABELS[1]),
        Band(b, c, DEFAULT_LABELS[2]),
        Band(c, None, DEFAULT_LABELS[3]),
    ]


def _input_checks(vf: ValuationFile, checks: list[Check]) -> None:
    spec = MODELS[vf.model]
    known = set(spec.required) | set(spec.optional)
    for name in SCENARIOS:
        inputs = vf.inputs(name)
        missing = [k for k in spec.required if k not in inputs]
        if missing:
            checks.append(Check("error", f"{name}: missing input {', '.join(missing)}"))
        unknown = sorted(set(inputs) - known)
        if unknown:
            checks.append(Check("warning", f"{name}: input {', '.join(unknown)} is not used by {vf.model}"))
        if inputs.get("diluted_shares", 1) <= 0:
            checks.append(Check("error", f"{name}: diluted_shares must be > 0"))
        for m in MULTIPLES:
            if m in inputs and inputs[m] <= 0:
                checks.append(Check("error", f"{name}: {m} multiple must be > 0"))
        if inputs.get("discount_rate", 0) <= -1:
            checks.append(Check("error", f"{name}: discount_rate must be above -100%"))
        if inputs.get("years", 0) < 0:
            checks.append(Check("error", f"{name}: years must be >= 0"))
        for share in ("success_rate", "payout_share"):
            if share in inputs and not 0 <= inputs[share] <= 1:
                checks.append(Check("error", f"{name}: {share} must be between 0% and 100%"))
        if inputs.get("net_debt", 0) < 0:
            checks.append(Check("info", f"{name}: net_debt < 0 means net cash, which adds to equity value"))


def _probabilities(vf: ValuationFile, checks: list[Check]) -> dict[str, float] | None:
    tree = vf.probability_tree
    if tree is not None:
        if vf.probabilities is not None:
            checks.append(Check("error", "probabilities and probability_tree are both given: keep one"))
            return None
        if not all(0 <= step.p <= 1 for step in tree):
            checks.append(Check("error", "probability_tree: p must be between 0% and 100%"))
            return None
        avoid, bull = tree[0].p, tree[1].p
        return {"bear": 1 - avoid, "base": avoid * (1 - bull), "bull": avoid * bull}
    p = vf.probabilities
    if p is None:
        return None
    if set(p) != set(SCENARIOS):
        checks.append(Check("error", "probabilities must give exactly bear, base and bull"))
        return None
    total = sum(p.values())
    if abs(total - 1) > 1e-6:
        checks.append(Check("error", f"probabilities sum to {total:.0%}, not 100%"))
        return None
    return p


def _sensitivity(vf: ValuationFile, base: dict[str, float], checks: list[Check]):
    variables = vf.sensitivity or MODELS[vf.model].default_sensitivity
    absent = [v for v in variables if v not in base]
    if absent:
        checks.append(Check("warning", f"sensitivity: base case has no input {', '.join(absent)}"))
        return None, None
    row, col = variables
    rows = [base[row] * s for s in SENSITIVITY_STEPS]
    cols = [base[col] * s for s in SENSITIVITY_STEPS]
    grid = pd.DataFrame(
        [[value_per_share(vf.model, {**base, row: r, col: c}) for c in cols] for r in rows],
        index=pd.Index(rows, name=row),
        columns=pd.Index(cols, name=col),
    )
    return grid, (row, col)


def _reality(vf: ValuationFile, facts: dict[str, Fact], checks: list[Check]):
    """What each scenario assumes compared with the latest reported revenue and share count."""
    growth, shares = {}, {}
    revenue, outstanding = facts.get("revenue_ttm"), facts.get("shares_outstanding")
    if revenue is not None and revenue.value > 0 and vf.target_year:
        years = (date(vf.target_year, 12, 31) - revenue.period_end).days / 365.25
        if years >= 1:  # a shorter gap overlaps the 12-month window: annualising it is meaningless
            for s in SCENARIOS:
                target = vf.inputs(s).get("revenue")
                if target is not None and target > 0:
                    growth[s] = (target / revenue.value) ** (1 / years) - 1
    if outstanding is not None and outstanding.value > 0:
        for s in SCENARIOS:
            n = vf.inputs(s).get("diluted_shares")
            if n is not None and n > 0:
                shares[s] = n / outstanding.value - 1
    fast = [f"{s} {g:.0%}" for s, g in growth.items() if g > FAST_GROWTH]
    if fast:
        checks.append(
            Check(
                "warning",
                f"revenue must grow fast to reach {vf.target_year}: {', '.join(fast)} a year"
                f" (few companies sustain more than {FAST_GROWTH:.0%} a year for several years)",
            )
        )
    return growth, shares, revenue, outstanding


def _fcf_note(facts: dict[str, Fact]) -> str | None:
    if fcf_margin_now(facts) is not None:
        return None
    return "missing" if any(item not in facts for item in FCF_ITEMS) else "period"


def _cash_check(
    vf: ValuationFile,
    growth: dict[str, float],
    facts: dict[str, Fact],
    tnx: float | None,
    checks: list[Check],
) -> tuple[dict[str, CashCheck], str | None]:
    """Required lasting free-cash-flow margin per scenario; ({}, reason) when it cannot be computed."""
    if vf.model not in REVENUE_MODELS:
        return {}, "model"
    if "revenue_ttm" not in facts:
        return {}, "facts"
    if not growth:
        return {}, "too_close"
    out = {}
    for s in SCENARIOS:
        i = vf.inputs(s)
        if s not in growth or "ev_sales" not in i:
            continue
        rate, default = i.get("discount_rate", 0.0), False
        if rate <= LONG_RUN_GROWTH:
            if tnx is None:
                continue
            rate, default = tnx / 100 + DEFAULT_PREMIUM, True
        value = i["revenue"] * i["ev_sales"] + i.get("segment_revenue", 0.0) * i.get("segment_ev_sales", 0.0)
        start = min(growth[s], MAX_START_GROWTH)
        margin = required_margin(value, i["revenue"], start, rate, i.get("segment_revenue", 0.0))
        out[s] = CashCheck(margin, rate, default)
    if not out:
        return {}, "rate" if tnx is None else "too_close"
    high = [f"{s} needs a lasting {c.margin:.0%}" for s, c in out.items() if c.margin > HIGH_MARGIN]
    if high:
        checks.append(
            Check(
                "warning",
                f"cash-flow check: {', '.join(high)} free-cash-flow margin"
                f" (few companies keep more than {HIGH_MARGIN:.0%})",
            )
        )
    return out, None


def evaluate(
    vf: ValuationFile,
    price: float | None,
    price_date: date | None,
    today: date,
    what_if: bool = False,
    facts: dict[str, Fact] | None = None,
    tnx: float | None = None,
) -> ValuationResult:
    """`what_if`: `price` is a hypothetical, not a close; the report labels it so."""
    checks: list[Check] = []
    from_file = False
    if price is None and vf.price is not None:
        price, price_date, from_file = vf.price.value, vf.price.date, True
        checks.append(
            Check(
                "warning",
                f"no stored price for {vf.ticker}: using the price in the file"
                f" ({price:.2f} as of {price_date or vf.as_of})",
            )
        )
    if price is not None and not (math.isfinite(price) and price > 0):
        checks.append(Check("error", f"price {price} is not usable: it must be a number > 0"))
        price = None
    if price is None:
        checks.append(Check("error", f"no price for {vf.ticker}: run Update prices or add price to the file"))

    _input_checks(vf, checks)

    values = {}
    for name in SCENARIOS:
        try:
            values[name] = value_per_share(vf.model, vf.inputs(name))
        except ValueError:
            values[name] = math.nan  # reported by _input_checks
    complete = all(math.isfinite(v) for v in values.values())
    if complete and not values["bear"] <= values["base"] <= values["bull"]:
        checks.append(Check("warning", "scenario values are not ordered bear ≤ base ≤ bull"))

    probs = _probabilities(vf, checks)
    growth, share_change, revenue_now, shares_now = _reality(vf, facts or {}, checks)
    cash, cash_note = _cash_check(vf, growth, facts or {}, tnx, checks)
    weighted = sum(probs[s] * values[s] for s in SCENARIOS) if probs and complete else None

    if price_date is not None:
        gap = (price_date - vf.as_of).days
        if abs(gap) > STALE_DAYS:
            older = "older" if gap > 0 else "newer"
            checks.append(
                Check(
                    "warning",
                    f"parameters are {abs(gap)} days {older} than the price"
                    f" (as_of {vf.as_of}, price {price_date}): review them",
                )
            )

    scenarios = pd.DataFrame(
        {
            "scenario": list(SCENARIOS),
            "value": [values[s] for s in SCENARIOS],
            "upside": [values[s] / price - 1 if price else math.nan for s in SCENARIOS],
            "probability": [probs[s] if probs else math.nan for s in SCENARIOS],
        }
    )

    bands = vf.bands or (default_bands(*(values[s] for s in SCENARIOS)) if complete else [])
    base_ok = math.isfinite(values["base"])
    base = vf.inputs("base")
    finite = {s: v for s, v in values.items() if math.isfinite(v)}
    if base_ok:
        grid, grid_vars = _sensitivity(vf, base, checks)
    else:
        grid, grid_vars = None, None

    return ValuationResult(
        ticker=vf.ticker,
        model=vf.model,
        price=price,
        price_date=price_date,
        price_from_file=from_file,
        what_if=what_if and price is not None,
        scenarios=scenarios,
        weighted=weighted,
        bands=bands,
        band=classify(price, bands) if price is not None else None,
        closest=min(finite, key=lambda s: abs(finite[s] - price)) if price is not None and finite else None,
        implied=implied(vf.model, base, price) if price is not None and base_ok else {},
        sensitivity=grid,
        sensitivity_vars=grid_vars,
        checks=checks,
        growth=growth,
        share_change=share_change,
        revenue_now=revenue_now,
        shares_now=shares_now,
        cash=cash,
        cash_note=cash_note,
        fcf_now=fcf_margin_now(facts or {}),
        fcf_note=_fcf_note(facts or {}),
        tnx=tnx,
    )
