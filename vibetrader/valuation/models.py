"""The valuation models from the scenario-valuation skill. All money in USD, per-share output."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class ModelSpec:
    name: str
    label: str
    required: tuple[str, ...]
    optional: dict[str, float]  # input → default
    formula: Callable[[dict[str, float]], float]  # equity value (before dividing by shares)
    default_sensitivity: tuple[str, str]
    solve: tuple[str, ...]  # inputs the implied expectation solves for, most important first


def _discount(i: dict[str, float]) -> float:
    return (1 + i["discount_rate"]) ** i["years"]


def _yield_ebitda(i: dict[str, float]) -> float:
    """EBITDA = balance × yield × (1 − share paid to distributors) + other income − operating costs."""
    return _gross_profit(i) - i["operating_costs"]


def _gross_profit(i: dict[str, float]) -> float:
    """What the company keeps: balance × yield × (1 − share paid to distributors) + other income."""
    return i["balance"] * i["yield_rate"] * (1 - i["payout_share"]) + i["other_income"]


MODELS: dict[str, ModelSpec] = {
    "ev_ebitda": ModelSpec(
        "ev_ebitda",
        "EV/EBITDA",
        ("ebitda", "ev_ebitda", "net_debt", "diluted_shares"),
        {},
        lambda i: i["ebitda"] * i["ev_ebitda"] - i["net_debt"],
        ("ebitda", "ev_ebitda"),
        ("ebitda", "ev_ebitda"),
    ),
    # model A built from its drivers, for income earned on a balance (e.g. a stablecoin issuer's reserves)
    "yield_ebitda": ModelSpec(
        "yield_ebitda",
        "收益率驱动 EV/EBITDA",
        (
            "balance",
            "yield_rate",
            "payout_share",
            "other_income",
            "operating_costs",
            "ev_ebitda",
            "net_debt",
            "diluted_shares",
        ),
        {"discount_rate": 0.0, "years": 0.0},
        lambda i: _yield_ebitda(i) * i["ev_ebitda"] / _discount(i) - i["net_debt"],
        ("balance", "yield_rate"),
        ("balance", "yield_rate", "ev_ebitda"),
    ),
    # same drivers, valued on gross profit: an EBITDA multiple breaks when fixed costs push EBITDA near zero.
    # operating_costs is optional and never enters the value (the report shows EBITDA beside it).
    "yield_gross_profit": ModelSpec(
        "yield_gross_profit",
        "收益率驱动毛利倍数",
        (
            "balance",
            "yield_rate",
            "payout_share",
            "other_income",
            "ev_gross_profit",
            "net_debt",
            "diluted_shares",
        ),
        {"operating_costs": 0.0, "discount_rate": 0.0, "years": 0.0},
        lambda i: _gross_profit(i) * i["ev_gross_profit"] / _discount(i) - i["net_debt"],
        ("balance", "yield_rate"),
        ("balance", "yield_rate", "ev_gross_profit"),
    ),
    "ev_sales": ModelSpec(
        "ev_sales",
        "远期 EV/Sales",
        ("revenue", "ev_sales", "net_debt", "diluted_shares"),
        # segment_*: an optional second business valued at its own multiple (e.g. an acquired, slower-growing one)
        {"segment_revenue": 0.0, "segment_ev_sales": 0.0, "discount_rate": 0.0, "years": 0.0},
        lambda i: (
            (i["revenue"] * i["ev_sales"] + i["segment_revenue"] * i["segment_ev_sales"]) / _discount(i)
            - i["net_debt"]
        ),
        ("revenue", "ev_sales"),
        ("revenue", "ev_sales"),
    ),
    "risk_adjusted_revenue": ModelSpec(
        "risk_adjusted_revenue",
        "风险调整远期收入",
        (
            "revenue",
            "ev_sales",
            "discount_rate",
            "years",
            "success_rate",
            "remaining_cash",
            "net_debt",
            "diluted_shares",
        ),
        {},
        lambda i: (
            i["revenue"] * i["ev_sales"] / _discount(i) * i["success_rate"]
            + i["remaining_cash"]
            - i["net_debt"]
        ),
        ("success_rate", "diluted_shares"),
        ("success_rate", "revenue"),
    ),
}


def _complete(model: str, inputs: dict[str, float]) -> dict[str, float]:
    spec = MODELS[model]
    missing = [name for name in spec.required if name not in inputs]
    if missing:
        raise ValueError(f"missing input: {', '.join(missing)}")
    if inputs["diluted_shares"] <= 0:
        raise ValueError("diluted_shares must be > 0")
    full = {**spec.optional, **inputs}
    if full.get("discount_rate", 0) <= -1 or full.get("years", 0) < 0:
        raise ValueError("discount_rate must be above -100% and years >= 0")
    return full


def ebitda_reference(model: str, inputs: dict[str, float]) -> float | None:
    """EBITDA beside a gross-profit value (gross profit − operating costs); None if the model or file has none."""
    if model != "yield_gross_profit" or "operating_costs" not in inputs:
        return None
    try:
        return _yield_ebitda(_complete(model, inputs))
    except ValueError:
        return None


def value_per_share(model: str, inputs: dict[str, float]) -> float:
    i = _complete(model, inputs)
    return MODELS[model].formula(i) / i["diluted_shares"]


def implied(model: str, base: dict[str, float], price: float) -> dict[str, float]:
    """For each input in MODELS[model].solve: the value that makes the base case worth `price`, others held.

    Each solved input enters the formula linearly, so two evaluations give the exact answer.
    An input with no effect (e.g. revenue when the multiple is 0) is left out.
    """
    out = {}
    for name in MODELS[model].solve:
        v0 = value_per_share(model, {**base, name: 0.0})
        v1 = value_per_share(model, {**base, name: 1.0})
        if v1 != v0:
            out[name] = (price - v0) / (v1 - v0)
    return out
