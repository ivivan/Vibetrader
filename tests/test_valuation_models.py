import pytest

from vibetrader.valuation.models import MODELS, implied, value_per_share
from vibetrader.valuation.params import MODEL_NAMES

RKLB = {
    "bear": {"revenue": 2.2e9, "ev_sales": 6, "net_debt": 3.0e9, "diluted_shares": 750e6},
    "base": {"revenue": 3.4e9, "ev_sales": 10, "net_debt": 2.0e9, "diluted_shares": 700e6},
    "bull": {"revenue": 5.0e9, "ev_sales": 14, "net_debt": 1.2e9, "diluted_shares": 660e6},
}


def test_models_match_param_names():
    assert set(MODELS) == set(MODEL_NAMES)


@pytest.mark.parametrize(("scenario", "expected"), [("bear", 13.6), ("base", 45.71), ("bull", 104.24)])
def test_ev_sales_reproduces_rklb(scenario, expected):
    assert value_per_share("ev_sales", RKLB[scenario]) == pytest.approx(expected, abs=0.005)


def test_ev_sales_discounting():
    inputs = {**RKLB["base"], "discount_rate": 0.10, "years": 2}
    assert value_per_share("ev_sales", inputs) == pytest.approx((34e9 / 1.21 - 2e9) / 700e6)


def test_net_cash_adds_value():
    inputs = {**RKLB["base"], "net_debt": -1.0e9}
    assert value_per_share("ev_sales", inputs) == pytest.approx(35e9 / 700e6)


def test_ev_ebitda():
    inputs = {"ebitda": 500e6, "ev_ebitda": 20, "net_debt": -1e9, "diluted_shares": 220e6}
    assert value_per_share("ev_ebitda", inputs) == pytest.approx(11e9 / 220e6)


def test_risk_adjusted_revenue():
    inputs = {
        "revenue": 2e9,
        "ev_sales": 8,
        "discount_rate": 0.15,
        "years": 5,
        "success_rate": 0.4,
        "remaining_cash": 500e6,
        "net_debt": 0,
        "diluted_shares": 150e6,
    }
    expected = (16e9 / 1.15**5 * 0.4 + 500e6) / 150e6
    assert value_per_share("risk_adjusted_revenue", inputs) == pytest.approx(expected)


def test_missing_input_named():
    with pytest.raises(ValueError, match="diluted_shares"):
        value_per_share("ev_sales", {"revenue": 1e9, "ev_sales": 2, "net_debt": 0})


def test_non_positive_shares_rejected():
    with pytest.raises(ValueError, match="diluted_shares"):
        value_per_share("ev_sales", {**RKLB["base"], "diluted_shares": 0})


def test_implied_ev_sales_at_72():
    got = implied("ev_sales", RKLB["base"], 72.0)
    assert got["revenue"] == pytest.approx(5.24e9)
    assert got["ev_sales"] == pytest.approx(15.41, abs=0.005)


def test_implied_risk_adjusted_solves_success_rate():
    base = {
        "revenue": 2e9,
        "ev_sales": 8,
        "discount_rate": 0.15,
        "years": 5,
        "success_rate": 0.4,
        "remaining_cash": 500e6,
        "net_debt": 0,
        "diluted_shares": 150e6,
    }
    got = implied("risk_adjusted_revenue", base, 40.0)
    assert set(got) == {"success_rate", "revenue"}
    for name, needed in got.items():
        assert value_per_share("risk_adjusted_revenue", {**base, name: needed}) == pytest.approx(40.0)


def test_spec_fields():
    spec = MODELS["ev_sales"]
    assert spec.required == ("revenue", "ev_sales", "net_debt", "diluted_shares")
    assert spec.default_sensitivity == ("revenue", "ev_sales")
    assert spec.solve == ("revenue", "ev_sales")


def test_ev_sales_second_segment_has_its_own_multiple():
    # core 2.0B × 15 + segment 1.0B × 8 = 38B EV, discounted one year at 10%, minus 1B net debt, over 1B shares
    i = {
        "revenue": 2.0e9,
        "ev_sales": 15,
        "segment_revenue": 1.0e9,
        "segment_ev_sales": 8,
        "discount_rate": 0.10,
        "years": 1,
        "net_debt": 1.0e9,
        "diluted_shares": 1.0e9,
    }
    assert value_per_share("ev_sales", i) == pytest.approx(38 / 1.1 - 1, abs=1e-9)
    assert value_per_share("ev_sales", RKLB["base"]) == pytest.approx(
        45.71, abs=0.005
    )  # segment defaults to 0


def test_implied_with_segment_solves_core_inputs():
    base = {
        "revenue": 2.0e9,
        "ev_sales": 15,
        "segment_revenue": 1.0e9,
        "segment_ev_sales": 8,
        "net_debt": 0.0,
        "diluted_shares": 1.0e9,
    }
    got = implied("ev_sales", base, 50.0)  # 50B equity: core must supply 42B
    assert got["revenue"] == pytest.approx(2.8e9) and got["ev_sales"] == pytest.approx(21.0)


YIELD_BASE = {
    "balance": 100e9,  # e.g. average stablecoin in circulation
    "yield_rate": 0.03,
    "payout_share": 0.6,
    "other_income": 0.2e9,
    "operating_costs": 0.6e9,
    "ev_ebitda": 20,
    "net_debt": -2e9,
    "diluted_shares": 250e6,
}


def test_yield_ebitda_builds_ebitda_from_drivers():
    # EBITDA = 100B × 3% × (1 − 60%) + 0.2B − 0.6B = 0.8B; EV 16B; equity 16B + 2B net cash
    assert value_per_share("yield_ebitda", YIELD_BASE) == pytest.approx(18e9 / 250e6)
    discounted = value_per_share("yield_ebitda", {**YIELD_BASE, "discount_rate": 0.25, "years": 1})
    assert discounted == pytest.approx((16e9 / 1.25 + 2e9) / 250e6)


def test_implied_yield_ebitda_solves_balance_and_rate():
    out = implied("yield_ebitda", YIELD_BASE, 72.0)  # value is exactly 72 → inputs unchanged
    assert list(out) == ["balance", "yield_rate", "ev_ebitda"]
    assert out["balance"] == pytest.approx(100e9)
    assert out["yield_rate"] == pytest.approx(0.03)
    out = implied("yield_ebitda", YIELD_BASE, 100.0)
    check = value_per_share("yield_ebitda", {**YIELD_BASE, "balance": out["balance"]})
    assert check == pytest.approx(100.0)
    assert MODELS["yield_ebitda"].default_sensitivity == ("balance", "yield_rate")


GP_BASE = {k: v for k, v in YIELD_BASE.items() if k != "ev_ebitda"} | {"ev_gross_profit": 5}


def test_yield_gross_profit_values_gross_profit_not_ebitda():
    # gross profit = 100B × 3% × 40% + 0.2B = 1.4B; EV 7B; equity 7B + 2B net cash; costs don't enter
    assert value_per_share("yield_gross_profit", GP_BASE) == pytest.approx(9e9 / 250e6)
    no_costs = {k: v for k, v in GP_BASE.items() if k != "operating_costs"}
    assert value_per_share("yield_gross_profit", no_costs) == pytest.approx(9e9 / 250e6)


def test_implied_yield_gross_profit():
    out = implied("yield_gross_profit", GP_BASE, 36.0)
    assert list(out) == ["balance", "yield_rate", "ev_gross_profit"]
    assert out["ev_gross_profit"] == pytest.approx(5)
    assert MODELS["yield_gross_profit"].default_sensitivity == ("balance", "yield_rate")
