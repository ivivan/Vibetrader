"""Quality check (质量体检): eight fundamentals measures from SEC facts, each green / yellow / red.

Pure functions over a facts dict (`market.facts.facts_by_item`). Missing data is "unknown" with the reason, never
green; profit-based measures on a loss-making company are "na" (不适用). Reference only: nothing here changes a
valuation or a red line. Standards are fixed (design: docs/superpowers/specs/2026-12-17-quality-check-design.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from vibetrader.models import Fact

QualityState = Literal["ok", "near", "hit", "na", "unknown"]
QUALITY_ICONS = {"ok": "🟢", "near": "🟡", "hit": "🔴", "na": "⚪", "unknown": "⚪"}
NO_DATA = "没有数据"
LOSS = "不适用（还在亏损）"
MISMATCH = "数据期间不一致，暂不比较。"


@dataclass(frozen=True)
class Measure:
    label: str
    state: QualityState
    value: str
    standard: str
    note: str


def _grade(x: float, green: float, yellow: float, higher_is_better: bool = True) -> QualityState:
    x = round(x, 6)  # 0.2 computed as 0.19999999999999996 is still 20%
    if higher_is_better:
        return "ok" if x >= green else "near" if x >= yellow else "hit"
    return "ok" if x <= green else "near" if x <= yellow else "hit"


def _same_period(*facts: Fact) -> bool:
    return len({f.period_end for f in facts}) == 1


def _unknown(label: str, standard: str, sentence: str, why: str) -> Measure:
    return Measure(label, "unknown", NO_DATA, standard, f"{sentence}{why}")


def _gross_margin(f: dict[str, Fact]) -> Measure:
    label, std, say = "毛利率", "≥ 40%", "每卖 100 元留下多少毛利；高毛利说明产品有定价能力。"
    rev = f.get("revenue_ttm")
    if rev is None or rev.value <= 0:
        return _unknown(label, std, say, "缺少最近 12 个月的收入。")
    gp, cost = f.get("gross_profit_ttm"), f.get("cost_of_revenue_ttm")
    if gp is None and cost is None:
        return _unknown(label, std, say, "公司没有报告毛利或营业成本（银行、券商和部分平台公司常见）。")
    # a company can stop tagging one of the two (Amazon's gross profit ends in 2009): use the one that is current
    if gp is not None and _same_period(rev, gp):
        gross = gp.value
    elif cost is not None and _same_period(rev, cost):
        gross = rev.value - cost.value
    else:
        return _unknown(label, std, say, MISMATCH)
    x = gross / rev.value
    return Measure(label, _grade(x, 0.40, 0.20), f"{x:.0%}", std, say)


def _fcf_margin(f: dict[str, Fact]) -> Measure:
    label, std, say = "自由现金流率", "≥ 5%", "扣掉设备投入和股票报酬后，收入里真正剩下的现金。"
    items = ["revenue_ttm", "operating_cash_flow_ttm", "capex_ttm", "sbc_ttm"]
    if any(i not in f for i in items) or f["revenue_ttm"].value <= 0:
        return _unknown(label, std, say, "缺少收入、经营现金流、设备投入或股票报酬中的一项。")
    rev, ocf, capex, sbc = (f[i] for i in items)
    if not _same_period(rev, ocf, capex, sbc):
        return _unknown(label, std, say, MISMATCH)
    x = (ocf.value - capex.value - sbc.value) / rev.value
    return Measure(label, _grade(x, 0.05, 0.0), f"{x:.0%}", std, say)


def _cash_conversion(f: dict[str, Fact]) -> Measure:
    label, std, say = "利润含金量", "≥ 1.0", "利润有多少是真金白银；低于 1 说明利润里有很多还没收到的钱。"
    ni, ocf = f.get("net_income_ttm"), f.get("operating_cash_flow_ttm")
    if ni is None or ocf is None:
        return _unknown(label, std, say, "缺少净利润或经营现金流。")
    if ni.value <= 0:
        return Measure(label, "na", LOSS, std, f"{say}公司还在亏损，这一项不适用。")
    if not _same_period(ni, ocf):
        return _unknown(label, std, say, MISMATCH)
    x = ocf.value / ni.value
    return Measure(label, _grade(x, 1.0, 0.7), f"{x:.1f}", std, say)


def _interest_cover(f: dict[str, Fact]) -> Measure:
    label, std, say = "利息覆盖", "≥ 5×", "经营利润能付几次利息；越低越怕加息和经济下行。"
    op = f.get("operating_income_ttm")
    if op is None:
        return _unknown(label, std, say, "缺少经营利润。")
    if op.value <= 0:
        return Measure(label, "na", LOSS, std, f"{say}公司经营还在亏损，这一项不适用。")
    interest = f.get("interest_expense_ttm")
    if interest is None or interest.value <= 0:
        debt = f.get("debt")
        if debt is not None and debt.value <= 0:
            return Measure(label, "ok", "无利息", std, f"{say}没有借款或利息支出。")
        if debt is None:  # "not found" can mean a tag we do not read: never green
            return _unknown(label, std, say, "没有找到利息支出和借款数据。")
        return _unknown(label, std, say, "公司有借款，但没有报告利息支出。")
    if not _same_period(op, interest):
        return _unknown(label, std, say, MISMATCH)
    x = op.value / interest.value
    return Measure(label, _grade(x, 5.0, 2.0), f"{x:.1f}×", std, say)


def _share_change(f: dict[str, Fact]) -> Measure:
    label, std = "5 年股本变化", "≤ +10%"
    say = "老股东被稀释了多少；不满 5 年的按同样速度折算成 5 年来评级，并注明年数。"
    now, old = f.get("shares_outstanding"), f.get("shares_outstanding_5y")
    if now is None or old is None or old.value <= 0:
        return _unknown(label, std, say, "可比的股数历史不足两年或没有数据。")
    years = round((now.period_end - old.period_end).days / 365.25, 1)
    g = now.value / old.value - 1
    five = (1 + g) ** (5 / years) - 1
    tail = "，之前有拆股或合并上市" if "shares_history_break" in f else ""
    return Measure(label, _grade(five, 0.10, 0.50, False), f"{g:+.0%}（{years:.1f} 年{tail}）", std, say)


def _revenue_growth(f: dict[str, Fact]) -> Measure:
    label, std, say = "收入增长", "≥ 20%", "最近一年的收入比前一年增长多少。"
    q = [f.get(f"revenue_q{i}") for i in range(1, 9)]
    if any(x is None for x in q):
        return _unknown(label, std, say, "需要连续 8 个季度的收入。")
    for newer, older in pairwise(q):  # a skipped quarter would compare the wrong years
        if newer.period_start is None or abs((newer.period_start - older.period_end).days - 1) > 7:
            return _unknown(label, std, say, MISMATCH)
    recent, before = sum(x.value for x in q[:4]), sum(x.value for x in q[4:])
    if before <= 0:
        return _unknown(label, std, say, "前一年的收入为零，无法计算增长。")
    x = recent / before - 1
    return Measure(label, _grade(x, 0.20, 0.0), f"{x:+.0%}", std, say)


def _roe(f: dict[str, Fact]) -> Measure:
    label, std = "净资产收益率（近 12 个月）", "≥ 15%"
    say = "每 100 元股东的钱一年赚多少；巴菲特和段永平看重长期在 15% 以上。只看最近 12 个月，不是 5 年平均。"
    ni, eq = f.get("net_income_ttm"), f.get("stockholders_equity")
    if ni is None or eq is None:
        return _unknown(label, std, say, "缺少净利润或净资产。")
    if ni.value <= 0:
        return Measure(label, "na", LOSS, std, f"{say}公司还在亏损，这一项不适用。")
    if eq.value <= 0:
        return Measure(label, "na", "净资产为负", std, f"{say}净资产为负，这一项不适用。")
    if not _same_period(ni, eq):
        return _unknown(label, std, say, MISMATCH)
    x = ni.value / eq.value
    return Measure(label, _grade(x, 0.15, 0.05), f"{x:.0%}", std, say)


def _debt_years(f: dict[str, Fact]) -> Measure:
    label, std, say = "有息负债/利润", "≤ 3 年", "按现在的利润，几年能还清有息负债；越短越安全。"
    ni = f.get("net_income_ttm")
    if ni is None:
        return _unknown(label, std, say, "缺少净利润。")
    if ni.value <= 0:
        return Measure(label, "na", LOSS, std, f"{say}公司还在亏损，这一项不适用。")
    debt = f.get("debt")
    if debt is None:  # "not found" can mean a tag we do not read: never green
        return _unknown(label, std, say, "没有找到借款数据。")
    if debt.value <= 0:
        return Measure(label, "ok", "无借款", std, f"{say}没有有息负债。")
    if debt.period_end < ni.period_end:  # a tag no longer reported: the debt may be repaid or filed elsewhere
        return _unknown(label, std, say, "最新的借款数据比利润早很多，可能已经还清或换了科目。")
    if not _same_period(ni, debt):
        return _unknown(label, std, say, MISMATCH)
    x = debt.value / ni.value
    return Measure(label, _grade(x, 3.0, 5.0, False), f"{x:.1f} 年", std, say)


def measures(facts: dict[str, Fact]) -> list[Measure]:
    """The eight measures, always in the same order."""
    checks = (
        _gross_margin,
        _fcf_margin,
        _cash_conversion,
        _interest_cover,
        _share_change,
        _revenue_growth,
        _roe,
        _debt_years,
    )
    return [c(facts) for c in checks]


def quality_summary(ms: list[Measure]) -> str:
    """Green count over applicable measures, e.g. "🟡 3/5". 🟢: ≥ 80% green and no red; 🔴: half or more red."""
    applicable = [x for x in ms if x.state in ("ok", "near", "hit")]
    if not applicable:
        return f"⚪ {NO_DATA}"
    n = len(applicable)
    green = sum(x.state == "ok" for x in applicable)
    red = sum(x.state == "hit" for x in applicable)
    if red * 2 >= n:
        icon = "🔴"
    elif red == 0 and green >= 0.8 * n:
        icon = "🟢"
    else:
        icon = "🟡"
    return f"{icon} {green}/{n}"
