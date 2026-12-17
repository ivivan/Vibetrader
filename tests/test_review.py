import pandas as pd

from vibetrader.analysis.review import verdict
from vibetrader.redlines.checks import LineResult
from vibetrader.valuation.engine import Check, ValuationResult


def _v(band, price=20.0, weighted=20.0, from_file=False, checks=()):
    return ValuationResult(
        ticker="X",
        model="ev_sales",
        price=price,
        price_date=None,
        price_from_file=from_file,
        what_if=False,
        scenarios=pd.DataFrame(),
        weighted=weighted,
        bands=[],
        band=band,
        closest=None,
        implied={},
        sensitivity=None,
        sensitivity_vars=None,
        checks=list(checks),
    )


def _line(state, text="红线", due=False):
    return LineResult(text, state, "说明。", False, due)


def test_band_add_hold_trim():
    assert verdict(True, _v("基准区间", 18.6, 18.17), []).label == "可以加仓"
    assert verdict(True, _v("需验证区间"), []).label == "继续持有"
    assert verdict(True, _v("牛市定价"), []).label == "考虑减仓"
    assert verdict(True, _v("低于「明显悲观」"), []).kind == "add"
    assert verdict(True, _v("高于「全面成功」"), []).kind == "trim"
    assert (
        verdict(True, _v("合理区间"), []).kind == "add"
        and verdict(True, _v("充分乐观定价"), []).kind == "trim"
    )


def test_band_reason_text():
    r = verdict(True, _v("基准区间", 18.6, 18.17), []).reasons[0]
    assert r == "现价 $18.60 在「基准区间」，相当于加权价值的 1.02 倍：只需要基准情景兑现。"


def test_between_bands():
    assert verdict(True, _v("介于「基准区间」与「需验证区间」之间"), []).kind == "hold"
    assert verdict(True, _v("介于「明显悲观」与「基准区间」之间"), []).kind == "add"
    assert verdict(True, _v("介于「牛市定价」与「全面成功」之间"), []).kind == "trim"


def test_red_line_hit_beats_cheap_band():
    v = verdict(True, _v("基准区间"), [_line("hit", "股价高于牛市情景价值")])
    assert v.kind == "trim" and v.reasons[0].startswith("红线越过：股价高于牛市情景价值。")


def test_watched_labels():
    assert verdict(False, _v("基准区间"), []).label == "可以买入"
    assert verdict(False, _v("需验证区间"), []).label == "继续观察"
    assert verdict(False, _v("基准区间"), [_line("hit")]).label == "暂不买入"


def test_unreadable_valuation_gives_no_verdict():
    assert verdict(True, None, []).label == "—"
    assert verdict(True, "缺少 bands", []).reasons[0] == "估值文件有误：缺少 bands"
    assert verdict(True, _v("基准区间", price=None), []).reasons[0] == "没有价格"
    assert verdict(True, _v(None), []).reasons[0] == "没有价格带"
    bad = _v("基准区间", checks=[Check("error", "熊市：`discount_rate` 必须高于 −100%")])
    assert verdict(True, bad, []).kind is None


def test_capped_verdict_headline_says_why():
    r = verdict(True, _v("基准区间", 18.6, 18.17), None).reasons
    assert (
        r[0]
        == "现价 $18.60 在「基准区间」，相当于加权价值的 1.02 倍：只需要基准情景兑现，但红线还不能全部确认，所以先继续持有。"
    )
    assert "只需要基准情景兑现。" not in r[0]


def test_unchecked_red_lines_cap_add_at_hold():
    assert verdict(True, _v("基准区间"), None).reasons[1] == "还没有写红线，无法确认没有越线"
    assert verdict(True, _v("基准区间"), "坏了").kind == "hold"
    v = verdict(True, _v("基准区间"), [_line("unknown", "现金够用两年")])
    assert v.kind == "hold" and "无法检查红线：现金够用两年" in v.reasons
    assert verdict(True, _v("牛市定价"), None).kind == "trim"  # the cap never raises a verdict


def test_other_reasons_follow():
    lines = [_line("near", "股数增长"), _line("ok", "写的红线", due=True)]
    v = verdict(True, _v("需验证区间"), lines, ["质量体检 🟡 3/8"])
    assert v.reasons[1:] == ["接近红线：股数增长", "待复核：写的红线", "质量体检 🟡 3/8"]


def test_price_from_file_noted():
    assert verdict(True, _v("基准区间", from_file=True), []).reasons[0].endswith("（价格来自估值文件）")


def test_unknown_label():
    v = verdict(True, _v("奇怪区间"), [])
    assert v.kind == "hold" and v.reasons[0] == "价格带名称无法识别：奇怪区间"
