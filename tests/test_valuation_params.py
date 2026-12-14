from datetime import date
from pathlib import Path

import pytest

from vibetrader.valuation.params import Band, Param, ValuationError, load_valuation, parse_number

FIXTURE = Path(__file__).parent / "fixtures" / "rklb_2026-09-23.yaml"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (6, 6.0),
        (72.5, 72.5),
        ("2.2B", 2.2e9),
        ("750M", 750e6),
        ("35K", 35e3),
        ("1.5T", 1.5e12),
        ("2.2e9", 2.2e9),
        ("25%", 0.25),
        ("$1,234.5", 1234.5),
        ("-1.2B", -1.2e9),
        (" 3.0 b ", 3.0e9),
    ],
)
def test_parse_number(raw, expected):
    assert parse_number(raw) == pytest.approx(expected)


@pytest.mark.parametrize("raw", ["abc", "", None, True, "1.2X"])
def test_parse_number_rejects(raw):
    with pytest.raises(ValueError):
        parse_number(raw)


def test_load_fixture():
    vf = load_valuation(FIXTURE)
    assert vf.ticker == "RKLB"
    assert vf.as_of == date(2026, 9, 23)
    assert vf.model == "ev_sales"
    assert vf.target_year == 2028
    assert vf.price == Param(72.0, "fact", "9/22 close $71.98", date(2026, 9, 22))
    assert list(vf.scenarios) == ["bear", "base", "bull"]
    assert vf.scenarios["bear"]["revenue"] == Param(2.2e9, "assumption", "2028 combined revenue", None)
    assert vf.scenarios["base"]["diluted_shares"].value == 700e6
    assert vf.scenarios["bull"]["ev_sales"] == Param(14.0)
    assert vf.inputs("bull") == {
        "revenue": 5.0e9,
        "ev_sales": 14.0,
        "net_debt": 1.2e9,
        "diluted_shares": 660e6,
    }
    assert vf.probabilities is None
    assert vf.bands[0] == Band(None, 40.0, "明显悲观")
    assert vf.bands[-1] == Band(150.0, None, "全面成功")
    assert vf.sensitivity == ("revenue", "ev_sales")
    assert len(vf.watch) == 5
    assert vf.notes["rating"] == "hold"
    assert vf.narratives["bear"].startswith("Neutron")


def _write(tmp_path, text):
    p = tmp_path / "valuation.yaml"
    p.write_text(text, encoding="utf-8")
    return p


MINIMAL = """
ticker: abc
as_of: 2026-01-02
model: ev_sales
scenarios:
  bear: {revenue: 1B, ev_sales: 2, net_debt: 0, diluted_shares: 100M}
  base: {revenue: 2B, ev_sales: 3, net_debt: 0, diluted_shares: 100M}
  bull: {revenue: 3B, ev_sales: 4, net_debt: 0, diluted_shares: 100M}
"""


def test_minimal_file_defaults(tmp_path):
    vf = load_valuation(_write(tmp_path, MINIMAL))
    assert vf.ticker == "ABC"
    assert vf.price is None
    assert vf.bands == []
    assert vf.sensitivity is None
    assert vf.watch == [] and vf.invalidation == [] and vf.notes == {} and vf.narratives == {}


def test_probabilities_parsed(tmp_path):
    vf = load_valuation(_write(tmp_path, MINIMAL + "probabilities: {bear: 25%, base: 0.5, bull: 25%}\n"))
    assert vf.probabilities == pytest.approx({"bear": 0.25, "base": 0.5, "bull": 0.25})


@pytest.mark.parametrize(
    ("text", "field"),
    [
        (MINIMAL.replace("model: ev_sales", "model: dcf"), "model"),
        (MINIMAL.replace("as_of: 2026-01-02", "as_of: soon"), "as_of"),
        (MINIMAL.replace("ticker: abc\n", ""), "ticker"),
        (MINIMAL.replace("revenue: 2B", "revenue: lots"), "scenarios.base.revenue"),
        (
            MINIMAL.replace("  bull: {revenue: 3B, ev_sales: 4, net_debt: 0, diluted_shares: 100M}\n", ""),
            "scenarios.bull",
        ),
        (MINIMAL + "bands:\n  - {low: 5}\n", "bands[0].label"),
        (MINIMAL + "probabilities: {bear: x}\n", "probabilities.bear"),
        ("ticker: [unclosed", "YAML"),
    ],
)
def test_errors_name_the_field(tmp_path, text, field):
    with pytest.raises(
        ValuationError, match=field.replace("[", r"\[").replace("]", r"\]").replace(".", r"\.")
    ):
        load_valuation(_write(tmp_path, text))


def test_missing_file_is_valuation_error(tmp_path):
    with pytest.raises(ValuationError, match="not found"):
        load_valuation(tmp_path / "nope.yaml")


def test_yaml_boolean_ticker_and_datetime_as_of(tmp_path):
    text = MINIMAL.replace("ticker: abc", "ticker: ON").replace(
        "as_of: 2026-01-02", "as_of: 2026-01-02 10:00:00"
    )
    vf = load_valuation(_write(tmp_path, text))
    assert vf.ticker == "ON"
    assert vf.as_of == date(2026, 1, 2) and type(vf.as_of) is date


TREE = (
    "probability_tree:\n"
    '  avoid_bear: {event: "Neutron 2027 年底前完成首飞", p: 70%}\n'
    '  bull_if: {event: "Neutron 2028 年稳定发射", p: 35%}\n'
)


def test_probability_tree_parsed(tmp_path):
    from vibetrader.valuation.params import TreeStep

    vf = load_valuation(_write(tmp_path, MINIMAL + TREE))
    assert vf.probability_tree == (
        TreeStep("Neutron 2027 年底前完成首飞", pytest.approx(0.70)),
        TreeStep("Neutron 2028 年稳定发射", pytest.approx(0.35)),
    )
    assert vf.probabilities is None


def test_probability_tree_needs_event_and_p(tmp_path):
    text = MINIMAL + TREE.replace('event: "Neutron 2028 年稳定发射", ', "")
    with pytest.raises(ValuationError, match=r"probability_tree\.bull_if\.event"):
        load_valuation(_write(tmp_path, text))
    with pytest.raises(ValuationError, match=r"probability_tree\.avoid_bear"):
        load_valuation(_write(tmp_path, MINIMAL + "probability_tree:\n  bull_if: {event: x, p: 10%}\n"))
