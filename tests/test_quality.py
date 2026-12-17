import re
from dataclasses import replace
from datetime import date

from vibetrader.analysis.quality import Measure, measures, quality_summary
from vibetrader.models import Fact

END = date(2026, 9, 30)


def F(item: str, value: float, end: date = END) -> Fact:
    return Fact("X", 1, item, value, end, "10-Q", "a", end, "Tag")


def _quarter_end(i: int) -> date:
    """revenue_q1 ends 2026-09-30, each older quarter three months earlier."""
    months = 2026 * 12 + 9 - 3 * (i - 1)
    y, mo = divmod(months - 1, 12)
    nxt = date(y + (mo + 1) // 12, (mo + 1) % 12 + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1)


def _q(i: int, value: float) -> Fact:
    end = _quarter_end(i)
    start = date.fromordinal(_quarter_end(i + 1).toordinal() + 1)
    return Fact("X", 1, f"revenue_q{i}", value, end, "10-Q", "a", end, "Revenues", start)


def healthy() -> dict[str, Fact]:
    f = [
        F("revenue_ttm", 1000),
        F("gross_profit_ttm", 500),
        F("operating_cash_flow_ttm", 200),
        F("capex_ttm", 50),
        F("sbc_ttm", 20),
        F("net_income_ttm", 150),
        F("operating_income_ttm", 180),
        F("interest_expense_ttm", 10),
        F("debt", 100),
        F("stockholders_equity", 1000),
        F("shares_outstanding", 105, date(2026, 10, 31)),
        F("shares_outstanding_5y", 100, date(2021, 10, 31)),
    ]
    f += [_q(i, 300 if i <= 4 else 200) for i in range(1, 9)]
    return {x.item: x for x in f}


def with_(facts: dict[str, Fact], **values) -> dict[str, Fact]:
    out = dict(facts)
    for item, v in values.items():
        if v is None:
            out.pop(item, None)
        elif isinstance(v, Fact):
            out[item] = v
        else:
            out[item] = replace(out.get(item) or F(item, 0), value=v)
    return out


def m(facts: dict[str, Fact], label: str) -> Measure:
    return next(x for x in measures(facts) if x.label == label)


def test_all_green():
    ms = measures(healthy())
    assert [x.label for x in ms] == [
        "毛利率",
        "自由现金流率",
        "利润含金量",
        "利息覆盖",
        "5 年股本变化",
        "收入增长",
        "净资产收益率（近 12 个月）",
        "有息负债/利润",
    ]
    assert [x.state for x in ms] == ["ok"] * 8
    assert quality_summary(ms) == "🟢 8/8"


def test_gross_margin_bands():
    states = [m(with_(healthy(), gross_profit_ttm=v), "毛利率").state for v in (400, 390, 200, 190)]
    assert states == ["ok", "near", "near", "hit"]


def test_gross_margin_from_cost_of_revenue():
    x = m(with_(healthy(), gross_profit_ttm=None, cost_of_revenue_ttm=700), "毛利率")
    assert (x.state, x.value) == ("near", "30%")


def test_gross_margin_missing():
    x = m(with_(healthy(), gross_profit_ttm=None), "毛利率")
    assert (x.state, x.value) == ("unknown", "没有数据")


def test_fcf_negative_is_red():
    assert m(with_(healthy(), operating_cash_flow_ttm=10, capex_ttm=100), "自由现金流率").state == "hit"


def test_loss_maker_profit_measures_not_applicable():
    f = with_(healthy(), net_income_ttm=-5, operating_income_ttm=-20)
    for label in ("利润含金量", "利息覆盖"):
        x = m(f, label)
        assert (x.state, x.value) == ("na", "不适用（还在亏损）")


def test_reported_zero_debt_and_no_interest_is_green():
    x = m(with_(healthy(), interest_expense_ttm=None, debt=0), "利息覆盖")
    assert x.state == "ok" and "没有借款或利息支出" in x.note


def test_no_interest_and_no_debt_fact_is_unknown():
    # "not found" may mean a tag we do not read, so it is never green
    assert m(with_(healthy(), interest_expense_ttm=None, debt=None), "利息覆盖").state == "unknown"


def test_interest_missing_with_debt_unknown():
    assert m(with_(healthy(), interest_expense_ttm=None), "利息覆盖").state == "unknown"


def test_share_growth_bands():
    states = [m(with_(healthy(), shares_outstanding=v), "5 年股本变化").state for v in (110, 111, 151)]
    assert states == ["ok", "near", "hit"]


def test_share_growth_short_history_scaled():
    f = with_(healthy(), shares_outstanding_5y=F("shares_outstanding_5y", 100, date(2024, 4, 30)))
    x = m(with_(f, shares_outstanding=125), "5 年股本变化")  # +25% in 2.5 years ≈ +56% in five
    assert x.state == "hit" and "（2.5 年" in x.value and "+25%" in x.value


def test_share_growth_after_break_says_so():
    f = with_(healthy(), shares_history_break=F("shares_history_break", 20, date(2021, 10, 31)))
    assert "之前有拆股或合并上市" in m(f, "5 年股本变化").value


def test_share_growth_missing_history_unknown():
    assert m(with_(healthy(), shares_outstanding_5y=None), "5 年股本变化").state == "unknown"


def test_revenue_growth_needs_eight_quarters():
    assert m(with_(healthy(), revenue_q8=None), "收入增长").state == "unknown"


def test_revenue_growth_bands():
    up20 = {f"revenue_q{i}": 240 for i in range(1, 5)}
    down = {f"revenue_q{i}": 198 for i in range(1, 5)}
    assert m(with_(healthy(), **up20), "收入增长").state == "ok"
    assert m(with_(healthy(), **down), "收入增长").state == "hit"


def test_mismatched_periods_unknown():
    f = with_(healthy(), operating_cash_flow_ttm=F("operating_cash_flow_ttm", 200, date(2026, 6, 30)))
    x = m(f, "利润含金量")
    assert x.state == "unknown" and "数据期间不一致" in x.note


def _ms(states: list[str]) -> list[Measure]:
    return [Measure(str(i), s, "", "", "") for i, s in enumerate(states)]


def test_summary_counts_only_applicable():
    assert quality_summary(_ms(["ok", "ok", "na", "unknown", "near", "hit"])) == "🟡 2/4"


def test_summary_icon_rule():
    assert quality_summary(_ms(["ok", "ok", "ok", "ok", "near"])) == "🟢 4/5"
    assert quality_summary(_ms(["ok", "hit", "near", "hit"])) == "🔴 1/4"
    assert quality_summary(_ms(["ok", "hit", "ok", "ok", "ok"])) == "🟡 4/5"


def test_summary_nothing_applicable():
    assert quality_summary(_ms(["na", "unknown"])) == "⚪ 没有数据"


def test_messages_are_chinese():
    cases = [healthy(), {}, with_(healthy(), net_income_ttm=-1, operating_income_ttm=-1)]
    for f in cases:
        for x in measures(f):
            assert re.search(r"[一-鿿]", x.note), x.note


def test_gross_margin_uses_cost_when_gross_profit_is_stale():
    stale = F("gross_profit_ttm", 5, date(2009, 12, 31))  # e.g. Amazon stopped tagging gross profit
    x = m(with_(healthy(), gross_profit_ttm=stale, cost_of_revenue_ttm=600), "毛利率")
    assert (x.state, x.value) == ("ok", "40%")


def test_revenue_growth_needs_consecutive_quarters():
    f = healthy()
    for i in range(8, 4, -1):  # a skipped quarter: q5…q8 move one quarter further back
        f[f"revenue_q{i}"] = replace(_q(i + 1, 200), item=f"revenue_q{i}")
    x = m(f, "收入增长")
    assert x.state == "unknown" and "数据期间不一致" in x.note


ROE, DEBT_YEARS = "净资产收益率（近 12 个月）", "有息负债/利润"


def test_roe_grades():
    assert m(healthy(), ROE).state == "ok"  # 15%
    assert m(with_(healthy(), net_income_ttm=100), ROE).state == "near"  # 10%
    assert m(with_(healthy(), net_income_ttm=40), ROE).state == "hit"  # 4%


def test_roe_loss_or_negative_equity_na():
    assert m(with_(healthy(), net_income_ttm=-5), ROE).state == "na"
    assert m(with_(healthy(), stockholders_equity=-10), ROE).state == "na"
    assert m(with_(healthy(), stockholders_equity=None), ROE).state == "unknown"
    old = with_(healthy(), stockholders_equity=F("stockholders_equity", 1000, date(2025, 12, 31)))
    assert m(old, ROE).state == "unknown"


def test_debt_years_grades():
    assert m(healthy(), DEBT_YEARS).state == "ok"  # 0.7 years
    assert m(with_(healthy(), debt=600), DEBT_YEARS).state == "near"  # 4 years
    assert m(with_(healthy(), debt=900), DEBT_YEARS).state == "hit"  # 6 years


def test_debt_years_loss_first_then_no_debt():
    assert m(with_(healthy(), net_income_ttm=-5, debt=0), DEBT_YEARS).state == "na"
    none = m(with_(healthy(), debt=0), DEBT_YEARS)
    assert none.state == "ok" and "没有有息负债" in none.note
    assert m(with_(healthy(), debt=None), DEBT_YEARS).state == "unknown"


def test_debt_years_stale_debt_says_why():
    old = with_(healthy(), debt=F("debt", 100, date(2025, 12, 31)))
    x = m(old, DEBT_YEARS)
    assert x.state == "unknown" and "最新的借款数据比利润早很多，可能已经还清或换了科目。" in x.note
