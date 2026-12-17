from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from vibetrader.valuation.engine import evaluate
from vibetrader.valuation.flip import flip_test
from vibetrader.valuation.params import Param, load_valuation

FIXTURE = Path(__file__).parent / "fixtures" / "rklb_2026-09-23.yaml"
TODAY = date(2026, 9, 23)
PROBS = {"bear": 0.25, "base": 0.5, "bull": 0.25}


@pytest.fixture
def vf():
    return replace(load_valuation(FIXTURE), probabilities=PROBS)


def weighted(vf, price=72.0):
    return evaluate(vf, price, TODAY, TODAY).weighted


def test_flip_range_brackets_weighted(vf):
    r = flip_test(vf, 72.0, TODAY, TODAY)
    assert r.low < weighted(vf) < r.high


def test_price_below_range_is_stable_cheap(vf):
    r = flip_test(vf, 1.0, TODAY, TODAY)
    assert r.verdict == "cheap"
    assert "结论稳定（偏便宜）" in r.text and "倍数上下浮动 20%" in r.text and "折现率" not in r.text


def test_price_above_range_is_stable_dear(vf):
    r = flip_test(vf, 10_000.0, TODAY, TODAY)
    assert r.verdict == "dear" and "结论稳定（偏贵）" in r.text


def test_price_inside_range_flips(vf):
    r = flip_test(vf, weighted(vf), TODAY, TODAY)
    assert r.verdict == "flips" and "结论会翻转" in r.text


def _risk_adjusted(vf):
    def s(revenue):
        return {
            "revenue": Param(revenue),
            "ev_sales": Param(10.0),
            "discount_rate": Param(0.14),
            "years": Param(5.0),
            "success_rate": Param(0.5),
            "remaining_cash": Param(1e9),
            "net_debt": Param(0.0),
            "diluted_shares": Param(2e8),
        }

    scenarios = {"bear": s(1e8), "base": s(5e8), "bull": s(1.2e9)}
    return replace(vf, model="risk_adjusted_revenue", scenarios=scenarios, sensitivity=None)


def test_discount_rate_shifted_when_present(vf):
    ra = _risk_adjusted(vf)
    r = flip_test(ra, 10.0, TODAY, TODAY)
    assert "折现率 ±2 个百分点" in r.text
    multiples_only = {
        n: {k: (replace(p, value=p.value * 0.8) if k == "ev_sales" else p) for k, p in sc.items()}
        for n, sc in ra.scenarios.items()
    }
    assert r.low < weighted(replace(ra, scenarios=multiples_only), 10.0)


def test_flip_without_probabilities_uses_base(vf):
    r = flip_test(replace(vf, probabilities=None), 72.0, TODAY, TODAY)
    assert "用基准情景" in r.text


def test_file_not_changed(vf):
    before = vf.inputs("base")
    flip_test(vf, 72.0, TODAY, TODAY)
    assert vf.inputs("base") == before


def test_flip_moves_gross_profit_multiple():
    from vibetrader.valuation.flip import MULTIPLE_INPUTS

    assert "ev_gross_profit" in MULTIPLE_INPUTS
