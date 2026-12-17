import math
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from vibetrader.valuation.engine import evaluate
from vibetrader.valuation.params import Band, Param, load_valuation

FIXTURE = Path(__file__).parent / "fixtures" / "rklb_2026-09-23.yaml"
TODAY = date(2026, 9, 23)


@pytest.fixture
def vf():
    return load_valuation(FIXTURE)


def _levels(result, level):
    return [c.message for c in result.checks if c.level == level]


def test_rklb_at_72(vf):
    r = evaluate(vf, 72.0, date(2026, 9, 22), TODAY)
    values = dict(zip(r.scenarios["scenario"], r.scenarios["value"], strict=True))
    assert values == pytest.approx({"bear": 13.6, "base": 45.714, "bull": 104.242}, abs=0.001)
    upside = dict(zip(r.scenarios["scenario"], r.scenarios["upside"], strict=True))
    assert upside["base"] == pytest.approx(45.714 / 72 - 1, abs=1e-4)
    assert r.price == 72.0 and r.price_date == date(2026, 9, 22) and r.price_from_file is False
    assert r.band == "需验证区间"
    assert r.closest == "base"
    assert r.implied["revenue"] == pytest.approx(5.24e9)
    assert r.implied["ev_sales"] == pytest.approx(15.41, abs=0.005)
    assert r.weighted is None
    assert _levels(r, "error") == []


def test_price_in_band_gap(vf):
    r = evaluate(vf, 92.0, TODAY, TODAY)
    assert r.band == "介于「需验证区间」与「牛市定价」之间"


def test_band_edges_and_open_ends(vf):
    assert evaluate(vf, 30.0, TODAY, TODAY).band == "明显悲观"
    assert evaluate(vf, 45.0, TODAY, TODAY).band == "基准区间"
    assert evaluate(vf, 200.0, TODAY, TODAY).band == "全面成功"


def test_default_bands_from_scenarios(vf):
    vf = replace(vf, bands=[])
    r = evaluate(vf, 72.0, TODAY, TODAY)
    assert r.band == "需验证区间"
    assert r.bands[0] == Band(None, pytest.approx(13.6), "悲观定价")
    assert r.bands[-1].label == "充分乐观定价"
    assert evaluate(vf, 10.0, TODAY, TODAY).band == "悲观定价"
    assert evaluate(vf, 30.0, TODAY, TODAY).band == "合理区间"
    assert evaluate(vf, 150.0, TODAY, TODAY).band == "充分乐观定价"


def test_closest_scenario(vf):
    assert evaluate(vf, 80.0, TODAY, TODAY).closest == "bull"
    assert evaluate(vf, 20.0, TODAY, TODAY).closest == "bear"


def test_probability_weighted(vf):
    vf = replace(vf, probabilities={"bear": 0.25, "base": 0.5, "bull": 0.25})
    r = evaluate(vf, 72.0, TODAY, TODAY)
    assert r.weighted == pytest.approx(0.25 * 13.6 + 0.5 * 45.7143 + 0.25 * 104.2424, abs=1e-3)
    assert list(r.scenarios["probability"]) == [0.25, 0.5, 0.25]


def test_probabilities_not_summing_is_error(vf):
    vf = replace(vf, probabilities={"bear": 0.3, "base": 0.5, "bull": 0.3})
    r = evaluate(vf, 72.0, TODAY, TODAY)
    assert r.weighted is None
    assert any("110%" in m for m in _levels(r, "error"))


def test_sensitivity_grid(vf):
    r = evaluate(vf, 72.0, TODAY, TODAY)
    assert r.sensitivity_vars == ("revenue", "ev_sales")
    grid = r.sensitivity
    assert grid.shape == (5, 5)
    assert grid.loc[3.4e9, 10.0] == pytest.approx(45.714, abs=1e-3)
    assert grid.loc[3.4e9 * 1.4, 10.0 * 1.4] == pytest.approx((4.76e9 * 14 - 2e9) / 700e6)


def test_stale_parameters_warned(vf):
    r = evaluate(vf, 72.0, date(2026, 12, 8), date(2026, 12, 9))
    assert any("76 天" in m for m in _levels(r, "warning"))
    assert not any("days" in m for m in _levels(evaluate(vf, 72.0, date(2026, 9, 29), TODAY), "warning"))


def test_falls_back_to_file_price(vf):
    r = evaluate(vf, None, None, TODAY)
    assert r.price == 72.0 and r.price_date == date(2026, 9, 22) and r.price_from_file is True
    assert any("参数文件中的价格" in m for m in _levels(r, "warning"))


def test_no_price_at_all(vf):
    vf = replace(vf, price=None)
    r = evaluate(vf, None, None, TODAY)
    assert r.price is None and r.band is None and r.implied == {}
    assert math.isnan(r.scenarios["upside"].iloc[0])
    assert r.scenarios["value"].iloc[1] == pytest.approx(45.714, abs=1e-3)
    assert _levels(r, "error")


def test_missing_input_is_error_not_crash(vf):
    vf.scenarios["bull"].pop("diluted_shares")
    r = evaluate(vf, 72.0, TODAY, TODAY)
    assert math.isnan(r.scenarios["value"].iloc[2])
    assert any("牛市" in m and "diluted_shares" in m for m in _levels(r, "error"))


def test_bad_inputs_are_errors(vf):
    vf.scenarios["bear"]["ev_sales"] = Param(0.0)
    vf.scenarios["base"]["diluted_shares"] = Param(-5.0)
    r = evaluate(vf, 72.0, TODAY, TODAY)
    errors = " | ".join(_levels(r, "error"))
    assert "熊市" in errors and "ev_sales" in errors
    assert "基准" in errors and "diluted_shares" in errors


def test_scenario_order_warning(vf):
    vf.scenarios["bear"]["ev_sales"] = Param(20.0)
    r = evaluate(vf, 72.0, TODAY, TODAY)
    assert any("熊市 ≤ 基准 ≤ 牛市" in m for m in _levels(r, "warning"))


def test_unknown_input_warned(vf):
    vf.scenarios["base"]["revenu"] = Param(1.0)
    r = evaluate(vf, 72.0, TODAY, TODAY)
    assert any("revenu" in m for m in _levels(r, "warning"))


def test_net_cash_noted(vf):
    vf.scenarios["bull"]["net_debt"] = Param(-1e9)
    r = evaluate(vf, 72.0, TODAY, TODAY)
    assert any("净现金" in m for m in _levels(r, "info"))


@pytest.mark.parametrize("bad", [float("nan"), 0.0, -5.0, float("inf")])
def test_unusable_price_is_error(vf, bad):
    r = evaluate(vf, bad, TODAY, TODAY)
    assert r.price is None and r.band is None and r.implied == {}
    assert any("price" in m for m in _levels(r, "error"))


def test_discount_rate_at_or_below_minus_100_is_error(vf):
    vf.scenarios["base"]["discount_rate"] = Param(-1.0)
    vf.scenarios["base"]["years"] = Param(2.0)
    r = evaluate(vf, 72.0, TODAY, TODAY)
    assert math.isnan(r.value("base"))
    assert any("discount_rate" in m for m in _levels(r, "error"))


def _sample_facts():
    import json

    from vibetrader.market.facts import facts_by_item, parse_company_facts

    doc = json.loads(
        (Path(__file__).parent / "fixtures" / "companyfacts_sample.json").read_text(encoding="utf-8")
    )
    return facts_by_item(parse_company_facts("RKLB", doc))


def test_reality_check_growth_and_shares(vf):
    r = evaluate(vf, 72.0, TODAY, TODAY, facts=_sample_facts())
    years = (date(2028, 12, 31) - date(2026, 6, 30)).days / 365.25
    assert r.growth["base"] == pytest.approx((3.4e9 / 769e6) ** (1 / years) - 1)
    assert r.share_change["bear"] == pytest.approx(750 / 598 - 1)
    assert r.revenue_now.value == 769e6 and r.shares_now.value == 598e6
    warnings = [m for m in _levels(r, "warning") if "快速增长" in m]
    assert len(warnings) == 1 and "基准" in warnings[0] and "40%" in warnings[0]


def test_reality_check_omitted(vf):
    assert evaluate(vf, 72.0, TODAY, TODAY).growth == {}
    no_year = replace(vf, target_year=None)
    r = evaluate(no_year, 72.0, TODAY, TODAY, facts=_sample_facts())
    assert r.growth == {} and r.share_change  # share change needs no target year
    assert not any("a year" in m for m in _levels(r, "warning"))


def test_no_growth_when_target_year_is_within_a_year(vf):
    from dataclasses import replace as dc_replace

    facts = _sample_facts()
    facts["revenue_ttm"] = dc_replace(facts["revenue_ttm"], period_end=date(2028, 3, 31))
    r = evaluate(vf, 72.0, TODAY, TODAY, facts=facts)
    assert r.growth == {}
    assert not any("a year" in m for m in _levels(r, "warning"))


def test_payout_share_must_be_a_share(tmp_path):
    case = (
        "{balance: 70B, yield_rate: 3.5%, payout_share: P, other_income: 0.3B, operating_costs: 0.6B,"
        " ev_ebitda: 15, net_debt: -2B, diluted_shares: 270M}"
    )
    f = tmp_path / "valuation.yaml"
    f.write_text(
        "ticker: CRCL\nas_of: 2026-12-12\nmodel: yield_ebitda\nscenarios:\n"
        f"  bear: {case.replace('P', '120%')}\n  base: {case.replace('P', '60%')}\n  bull: {case.replace('P', '55%')}\n",
        encoding="utf-8",
    )
    r = evaluate(load_valuation(f), 44.0, date(2026, 12, 11), date(2026, 12, 12))
    assert any("`payout_share` 必须在 0% 到 100% 之间" in m for m in _levels(r, "error"))


def _tree(p1, p2):
    from vibetrader.valuation.params import TreeStep

    return (TreeStep("a", p1), TreeStep("b", p2))


def test_tree_gives_probabilities(vf):
    r = evaluate(replace(vf, probabilities=None, probability_tree=_tree(0.7, 0.35)), 72.0, TODAY, TODAY)
    p = dict(zip(r.scenarios["scenario"], r.scenarios["probability"], strict=True))
    assert p == pytest.approx({"bear": 0.30, "base": 0.455, "bull": 0.245})
    assert r.weighted == pytest.approx(0.30 * 13.6 + 0.455 * 45.714 + 0.245 * 104.242, abs=0.01)


def test_tree_and_probabilities_together_is_error(vf):
    both = replace(
        vf, probabilities={"bear": 0.3, "base": 0.4, "bull": 0.3}, probability_tree=_tree(0.7, 0.35)
    )
    r = evaluate(both, 72.0, TODAY, TODAY)
    assert any("`probabilities` 和 `probability_tree`" in m for m in _levels(r, "error"))
    assert r.weighted is None


def test_tree_p_outside_range_is_error(vf):
    r = evaluate(replace(vf, probabilities=None, probability_tree=_tree(1.2, 0.35)), 72.0, TODAY, TODAY)
    assert any("概率 p 必须在 0% 到 100% 之间" in m for m in _levels(r, "error"))
    assert r.weighted is None


def _fact(item, value, end=date(2026, 6, 30)):
    from vibetrader.models import Fact

    return Fact("RKLB", 1, item, value, end, "10-Q", "a", date(2026, 8, 8), "tag")


def _with_rate(tmp_path, rate):
    text = FIXTURE.read_text(encoding="utf-8")
    for m in ("6", "10", "14"):
        text = text.replace(f"    ev_sales: {m}\n", f"    ev_sales: {m}\n    discount_rate: {rate}\n")
    f = tmp_path / "valuation.yaml"
    f.write_text(text, encoding="utf-8")
    return load_valuation(f)


REVENUE_NOW = {"revenue_ttm": _fact("revenue_ttm", 0.77e9)}


def test_cash_check_uses_file_rate(tmp_path):
    from vibetrader.valuation.cashcheck import required_margin

    r = evaluate(_with_rate(tmp_path, "12%"), 72.0, TODAY, TODAY, facts=REVENUE_NOW, tnx=4.93)
    c = r.cash["base"]
    assert c.rate == pytest.approx(0.12) and not c.rate_is_default
    assert c.margin == pytest.approx(required_margin(3.4e9 * 10, 3.4e9, min(r.growth["base"], 0.40), 0.12))
    assert r.cash_note is None and r.tnx == 4.93


def test_cash_check_default_rate_from_tnx(tmp_path):
    for vf in (load_valuation(FIXTURE), _with_rate(tmp_path, 0)):
        r = evaluate(vf, 72.0, TODAY, TODAY, facts=REVENUE_NOW, tnx=4.93)
        assert r.cash["bear"].rate == pytest.approx(0.1193) and r.cash["bear"].rate_is_default


def test_cash_check_skipped_without_rate(vf):
    r = evaluate(vf, 72.0, TODAY, TODAY, facts=REVENUE_NOW, tnx=None)
    assert r.cash == {} and r.cash_note == "rate"
    assert _levels(r, "error") == []


def test_cash_check_needs_revenue_facts_and_growth(vf):
    assert evaluate(vf, 72.0, TODAY, TODAY, facts={}, tnx=4.93).cash_note == "facts"
    soon = replace(vf, target_year=2026)
    assert evaluate(soon, 72.0, TODAY, TODAY, facts=REVENUE_NOW, tnx=4.93).cash_note == "too_close"


def test_cash_check_skipped_for_yield_model(tmp_path):
    case = (
        "{balance: 70B, yield_rate: 3.5%, payout_share: 60%, other_income: 0.3B, operating_costs: 0.6B,"
        " ev_ebitda: 15, net_debt: -2B, diluted_shares: 270M}"
    )
    f = tmp_path / "valuation.yaml"
    f.write_text(
        f"ticker: CRCL\nas_of: 2026-12-12\nmodel: yield_ebitda\ntarget_year: 2027\nscenarios:\n"
        f"  bear: {case}\n  base: {case}\n  bull: {case}\n",
        encoding="utf-8",
    )
    r = evaluate(load_valuation(f), 44.0, date(2026, 12, 11), date(2026, 12, 12), facts=REVENUE_NOW, tnx=4.93)
    assert r.cash == {} and r.cash_note == "model"


def test_cash_check_fcf_now_and_high_margin_warning(vf):
    facts = {
        "revenue_ttm": _fact("revenue_ttm", 4.9e9),
        "operating_cash_flow_ttm": _fact("operating_cash_flow_ttm", 0.5e9),
        "capex_ttm": _fact("capex_ttm", 0.1e9),
        "sbc_ttm": _fact("sbc_ttm", 0.1e9),
    }
    r = evaluate(vf, 72.0, TODAY, TODAY, facts=facts, tnx=4.93)
    assert r.fcf_now == (pytest.approx(0.3 / 4.9), date(2026, 6, 30))
    assert any("自由现金流率" in m and "牛市" in m for m in _levels(r, "warning"))


def test_cash_check_caps_starting_growth(tmp_path):
    from vibetrader.valuation.cashcheck import MAX_START_GROWTH, required_margin

    r = evaluate(_with_rate(tmp_path, "12%"), 72.0, TODAY, TODAY, facts=REVENUE_NOW, tnx=4.93)
    assert r.growth["bull"] > MAX_START_GROWTH == 0.40
    assert r.cash["bull"].margin == pytest.approx(required_margin(5.0e9 * 14, 5.0e9, 0.40, 0.12))
    assert r.cash["bull"].margin > r.cash["base"].margin  # a richer multiple must not look easier to justify


def test_fcf_note_missing_or_mismatched(vf):
    assert evaluate(vf, 72.0, TODAY, TODAY, facts=REVENUE_NOW, tnx=4.93).fcf_note == "missing"
    facts = {
        **REVENUE_NOW,
        "operating_cash_flow_ttm": _fact("operating_cash_flow_ttm", 1e8),
        "capex_ttm": _fact("capex_ttm", 1e7, date(2025, 12, 31)),
        "sbc_ttm": _fact("sbc_ttm", 1e7),
    }
    assert evaluate(vf, 72.0, TODAY, TODAY, facts=facts, tnx=4.93).fcf_note == "period"


def test_check_messages_are_chinese_sentences(vf):
    """The report is Chinese: every check reads as a Chinese sentence (YAML field names may stay in backticks)."""
    import re

    vf.scenarios["bear"]["ev_sales"] = Param(20.0)
    vf.scenarios["base"]["diluted_shares"] = Param(-5.0)
    both = replace(
        vf, probabilities={"bear": 0.5, "base": 0.4, "bull": 0.3}, probability_tree=_tree(0.7, 0.35)
    )
    r = evaluate(both, None, None, TODAY, facts=_sample_facts(), tnx=4.93)
    assert len(r.checks) >= 5
    for c in r.checks:
        prose = re.sub(r"`[^`]*`", "", c.message)
        assert re.search(r"[一-鿿]", prose), c.message
        assert not re.search(r"\b(?!RKLB\b)[A-Za-z]{4,}\b", prose), c.message


def test_shares_filed_in_thousands_are_scaled(vf):
    from vibetrader.valuation.engine import fix_share_scale

    facts = {"diluted_shares": _fact("diluted_shares", 650_000), "cash": _fact("cash", 5e8)}
    fixed = fix_share_scale(vf, facts)
    assert fixed["diluted_shares"].value == 650e6
    assert "千股" in fixed["diluted_shares"].tag and fixed["diluted_shares"].tag.startswith("tag")
    assert fixed["cash"] is facts["cash"]
    assert facts["diluted_shares"].value == 650_000  # input left alone


@pytest.mark.parametrize("value", [700e6, 100_000, 3e6])
def test_share_counts_not_near_a_thousandth_are_kept(vf, value):
    from vibetrader.valuation.engine import fix_share_scale

    facts = {"shares_outstanding": _fact("shares_outstanding", value)}
    assert fix_share_scale(vf, facts)["shares_outstanding"].value == value


def test_small_real_share_count_is_kept(vf):
    from vibetrader.valuation.engine import fix_share_scale

    small = replace(
        vf, scenarios={n: {**p, "diluted_shares": Param(970_000)} for n, p in vf.scenarios.items()}
    )
    facts = {"diluted_shares": _fact("diluted_shares", 968_000)}
    assert fix_share_scale(small, facts)["diluted_shares"].value == 968_000


def _yield_file(
    tmp_path, model="yield_ebitda", bear_costs="1.2B", costs_field=True, multiple="ev_ebitda: 15"
):
    def case(costs):
        c = f" operating_costs: {costs}," if costs_field else ""
        return (
            f"{{balance: 70B, yield_rate: 3.5%, payout_share: 70%, other_income: 0.2B,{c}"
            f" {multiple}, net_debt: -1.8B, diluted_shares: 277M}}"
        )

    f = tmp_path / "valuation.yaml"
    f.write_text(
        f"ticker: CRCL\nas_of: 2026-12-17\nmodel: {model}\nscenarios:\n"
        f"  bear: {case(bear_costs)}\n  base: {case('0.6B')}\n  bull: {case('0.5B')}\n",
        encoding="utf-8",
    )
    return load_valuation(f)


def test_negative_enterprise_value_warns(tmp_path):
    # bear EBITDA = 70B × 3.5% × 30% + 0.2B − 1.2B = −0.265B → EV < 0; base/bull positive
    r = evaluate(_yield_file(tmp_path), 40.0, date(2026, 12, 16), date(2026, 12, 17))
    hits = [m for m in _levels(r, "warning") if "企业价值为负" in m]
    assert len(hits) == 1 and hits[0].startswith("熊市")


def test_missing_inputs_do_not_trigger_the_ev_warning(vf):
    del vf.scenarios["bear"]["revenue"]
    r = evaluate(vf, 72.0, date(2026, 9, 22), TODAY)
    assert not any("企业价值为负" in m for m in _levels(r, "warning"))


def test_gross_profit_model_warns_when_costs_exceed_gross_profit(tmp_path):
    vf = _yield_file(tmp_path, model="yield_gross_profit", multiple="ev_gross_profit: 6")
    r = evaluate(vf, 40.0, date(2026, 12, 16), date(2026, 12, 17))
    assert not _levels(r, "error")
    hits = [m for m in _levels(r, "warning") if "按假设会亏损" in m]
    assert len(hits) == 1 and hits[0].startswith("熊市")
    assert not any("企业价值为负" in m for m in _levels(r, "warning"))  # gross profit is positive


def test_gross_profit_model_without_costs_is_silent(tmp_path):
    vf = _yield_file(tmp_path, model="yield_gross_profit", costs_field=False, multiple="ev_gross_profit: 6")
    r = evaluate(vf, 40.0, date(2026, 12, 16), date(2026, 12, 17))
    assert not _levels(r, "error")
    assert not any("亏损" in m or "不会用到" in m for m in _levels(r, "warning"))
