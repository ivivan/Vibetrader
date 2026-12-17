"""Recompute a valuation file against a price: scenario values, band, implied expectation, checks."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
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
from vibetrader.valuation.models import MODELS, ebitda_reference, implied, value_per_share
from vibetrader.valuation.params import SCENARIO_LABELS, SCENARIOS, Band, ValuationFile

STALE_DAYS = 7
FAST_GROWTH = 0.40  # yearly revenue growth few companies sustain for several years
SENSITIVITY_STEPS = (0.6, 0.8, 1.0, 1.2, 1.4)
MULTIPLES = ("ev_sales", "ev_ebitda", "ev_gross_profit")
DEFAULT_LABELS = ("悲观定价", "合理区间", "需验证区间", "充分乐观定价")
SHARE_ITEMS = ("shares_outstanding", "diluted_shares")
THOUSANDS_RATIO = (500, 2000)  # file's share count ÷ reported count that means "filed in thousands"
THOUSANDS_NOTE = "（公司按千股申报，已乘以 1000）"


def fix_share_scale(vf: ValuationFile, facts: dict[str, Fact]) -> dict[str, Fact]:
    """Scale share counts a filer put in XBRL in thousands (e.g. Tempus: 181,311 for 181.3M).

    The file's own share count is the yardstick: a reported count about a thousandth of it is taken as
    thousands. A small count alone proves nothing (some large companies have under a million shares).
    """
    mine = sorted(v for name in SCENARIOS if (v := vf.inputs(name).get("diluted_shares", 0)) > 0)
    if not mine:
        return facts
    ref = mine[len(mine) // 2]
    out = dict(facts)
    for item in SHARE_ITEMS:
        f = facts.get(item)
        if f is not None and f.value > 0 and THOUSANDS_RATIO[0] <= ref / f.value <= THOUSANDS_RATIO[1]:
            out[item] = replace(f, value=f.value * 1000, tag=f.tag + THOUSANDS_NOTE)
    return out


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
        zh = SCENARIO_LABELS[name]
        missing = [k for k in spec.required if k not in inputs]
        if missing:
            checks.append(Check("error", f"{zh}：缺少输入 {'、'.join(missing)}"))
        unknown = sorted(set(inputs) - known)
        if unknown:
            checks.append(Check("warning", f"{zh}：输入 {'、'.join(unknown)} 在 {vf.model} 模型中不会用到"))
        if inputs.get("diluted_shares", 1) <= 0:
            checks.append(Check("error", f"{zh}：`diluted_shares` 必须大于 0"))
        for m in MULTIPLES:
            if m in inputs and inputs[m] <= 0:
                checks.append(Check("error", f"{zh}：倍数 `{m}` 必须大于 0"))
        if inputs.get("discount_rate", 0) <= -1:
            checks.append(Check("error", f"{zh}：`discount_rate` 必须高于 −100%"))
        if inputs.get("years", 0) < 0:
            checks.append(Check("error", f"{zh}：`years` 不能为负数"))
        for share in ("success_rate", "payout_share"):
            if share in inputs and not 0 <= inputs[share] <= 1:
                checks.append(Check("error", f"{zh}：`{share}` 必须在 0% 到 100% 之间"))
        if inputs.get("net_debt", 0) < 0:
            checks.append(Check("info", f"{zh}：净债务为负表示净现金，会增加股权价值"))


def _probabilities(vf: ValuationFile, checks: list[Check]) -> dict[str, float] | None:
    tree = vf.probability_tree
    if tree is not None:
        if vf.probabilities is not None:
            checks.append(Check("error", "同时给了 `probabilities` 和 `probability_tree`：只保留一个"))
            return None
        if not all(0 <= step.p <= 1 for step in tree):
            checks.append(Check("error", "`probability_tree`：概率 p 必须在 0% 到 100% 之间"))
            return None
        avoid, bull = tree[0].p, tree[1].p
        return {"bear": 1 - avoid, "base": avoid * (1 - bull), "bull": avoid * bull}
    p = vf.probabilities
    if p is None:
        return None
    if set(p) != set(SCENARIOS):
        checks.append(Check("error", "`probabilities` 必须正好给出熊市、基准、牛市三项"))
        return None
    total = sum(p.values())
    if abs(total - 1) > 1e-6:
        checks.append(Check("error", f"概率合计 {total:.0%}，不是 100%"))
        return None
    return p


def _sensitivity(vf: ValuationFile, base: dict[str, float], checks: list[Check]):
    variables = vf.sensitivity or MODELS[vf.model].default_sensitivity
    absent = [v for v in variables if v not in base]
    if absent:
        checks.append(Check("warning", f"敏感性：基准情景没有输入 {'、'.join(absent)}"))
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
    fast = [f"{SCENARIO_LABELS[s]}每年 {g:.0%}" for s, g in growth.items() if g > FAST_GROWTH]
    if fast:
        checks.append(
            Check(
                "warning",
                f"收入需要快速增长才能达到 {vf.target_year} 年目标：{'、'.join(fast)}"
                f"（很少有公司能连续多年每年增长 {FAST_GROWTH:.0%} 以上）",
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
    high = [f"{SCENARIO_LABELS[s]}需要长期 {c.margin:.0%}" for s, c in out.items() if c.margin > HIGH_MARGIN]
    if high:
        checks.append(
            Check(
                "warning",
                f"现金流检验：{'、'.join(high)}的自由现金流率（很少有公司能长期保持 {HIGH_MARGIN:.0%} 以上）",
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
                f"没有 {vf.ticker} 的已保存收盘价：使用参数文件中的价格"
                f"（{price:.2f}，{price_date or vf.as_of}）",
            )
        )
    if price is not None and not (math.isfinite(price) and price > 0):
        checks.append(Check("error", f"价格 {price} 无法使用：必须是大于 0 的数字"))
        price = None
    if price is None:
        checks.append(Check("error", f"没有 {vf.ticker} 的价格：先更新价格，或在参数文件中填写 price"))

    _input_checks(vf, checks)

    values = {}
    for name in SCENARIOS:
        try:
            values[name] = value_per_share(vf.model, vf.inputs(name))
        except ValueError:
            values[name] = math.nan  # reported by _input_checks
    complete = all(math.isfinite(v) for v in values.values())
    for name in SCENARIOS:
        if math.isfinite(values[name]):
            inputs = vf.inputs(name)
            if values[name] * inputs["diluted_shares"] + inputs["net_debt"] <= 0:
                checks.append(
                    Check(
                        "warning",
                        f"{SCENARIO_LABELS[name]}：企业价值为负或为零，倍数在这里没有意义；"
                        "这个情景的价值只剩净现金",
                    )
                )
        ebitda = ebitda_reference(vf.model, vf.inputs(name))
        if ebitda is not None and ebitda <= 0:
            checks.append(
                Check(
                    "warning",
                    f"{SCENARIO_LABELS[name]}：毛利扣除运营成本后为负或为零，公司按假设会亏损；"
                    "毛利倍数没有反映这一点",
                )
            )
    if complete and not values["bear"] <= values["base"] <= values["bull"]:
        checks.append(Check("warning", "情景价值没有按 熊市 ≤ 基准 ≤ 牛市 排列"))

    probs = _probabilities(vf, checks)
    growth, share_change, revenue_now, shares_now = _reality(vf, facts or {}, checks)
    cash, cash_note = _cash_check(vf, growth, facts or {}, tnx, checks)
    weighted = sum(probs[s] * values[s] for s in SCENARIOS) if probs and complete else None

    if price_date is not None:
        gap = (price_date - vf.as_of).days
        if abs(gap) > STALE_DAYS:
            older = "早" if gap > 0 else "晚"
            checks.append(
                Check(
                    "warning",
                    f"参数日期比价格日期{older} {abs(gap)} 天"
                    f"（参数 {vf.as_of}，价格 {price_date}）：请复核参数",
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
