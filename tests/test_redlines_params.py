from datetime import date
from pathlib import Path

import pytest

from vibetrader.redlines.params import (
    LineStatus,
    RedLinesError,
    list_redline_tickers,
    load_redlines,
    redlines_path,
)

EXAMPLE = """
ticker: RKLB
buy_reason: 航天主题
overheat:
  - text: 股价高于牛市情景价值
    check: {type: price_above_value, scenario: bull}
  - text: RSI 过热
    check: {type: hot_momentum, rsi: 70, above_ma200: 0.5}
thesis_broken:
  - text: 一年内流通股数增加超过 10%
    check: {type: share_growth, max: 0.10}
  - text: 收入增速放缓
    check: {type: revenue_growth, min: 0.15}
  - text: 内部人士卖出
    check: {type: insider_selling, min_usd: 2e7}
  - text: Neutron 明确延至 2028 以后
    status: {state: ok, checked: 2026-12-16, note: 公司仍称 2027 年首飞}
watch:
  - Iridium FCC 同意
"""


def write(tmp_path: Path, text: str, ticker: str = "RKLB") -> Path:
    p = redlines_path(tmp_path, ticker)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_loads_automatic_and_written_lines(tmp_path):
    f = load_redlines(write(tmp_path, EXAMPLE))
    assert f.ticker == "RKLB"
    assert f.buy_reason == "航天主题"
    assert f.overheat[0].check_type == "price_above_value"
    assert f.overheat[0].fields == {"scenario": "bull"}
    assert f.overheat[1].fields == {"rsi": 70.0, "above_ma200": 0.5}
    assert f.thesis_broken[1].fields == {"min": 0.15, "quarters": 2}
    assert f.thesis_broken[2].fields == {"min_usd": 2e7, "days": 90}
    last = f.thesis_broken[-1]
    assert last.check_type is None
    assert last.status == LineStatus("ok", date(2026, 12, 16), "公司仍称 2027 年首飞")
    assert f.watch == ["Iridium FCC 同意"]


def test_written_line_without_status_is_unchecked(tmp_path):
    f = load_redlines(write(tmp_path, "thesis_broken:\n  - text: 某事发生\n"))
    assert f.thesis_broken[0].status is None
    assert f.thesis_broken[0].check_type is None
    assert f.ticker == "RKLB"  # folder name when the file has none
    assert f.overheat == [] and f.watch == [] and f.buy_reason == ""


def test_unknown_check_type_names_the_line(tmp_path):
    with pytest.raises(RedLinesError, match=r"thesis_broken\[0\]\.check\.type"):
        load_redlines(write(tmp_path, "thesis_broken:\n  - text: x\n    check: {type: moon_phase}\n"))


def test_missing_required_field(tmp_path):
    text = "overheat:\n  - text: a\n    check: {type: share_growth, max: 0.1}\n  - text: b\n    check: {type: hot_momentum, above_ma200: 0.5}\n"
    with pytest.raises(RedLinesError, match=r"overheat\[1\]\.check\.rsi"):
        load_redlines(write(tmp_path, text))


def test_bad_scenario_name(tmp_path):
    with pytest.raises(RedLinesError, match=r"overheat\[0\]\.check\.scenario"):
        load_redlines(
            write(tmp_path, "overheat:\n  - text: a\n    check: {type: price_above_value, scenario: moon}\n")
        )


def test_line_needs_check_or_status_not_both(tmp_path):
    text = (
        "overheat:\n  - text: a\n    check: {type: share_growth, max: 0.1}\n"
        "    status: {state: ok, checked: 2026-12-16, note: x}\n"
    )
    with pytest.raises(RedLinesError, match=r"overheat\[0\]"):
        load_redlines(write(tmp_path, text))


def test_bad_status_state_and_date(tmp_path):
    with pytest.raises(RedLinesError, match=r"status\.state"):
        load_redlines(
            write(
                tmp_path,
                "thesis_broken:\n  - text: a\n    status: {state: bad, checked: 2026-12-16, note: x}\n",
            )
        )
    with pytest.raises(RedLinesError, match=r"status\.checked"):
        load_redlines(
            write(tmp_path, "thesis_broken:\n  - text: a\n    status: {state: ok, checked: 12/16, note: x}\n")
        )


def test_line_needs_text(tmp_path):
    with pytest.raises(RedLinesError, match=r"overheat\[0\]\.text"):
        load_redlines(write(tmp_path, "overheat:\n  - check: {type: share_growth, max: 0.1}\n"))


def test_list_redline_tickers(tmp_path):
    write(tmp_path, EXAMPLE, "rklb")
    write(tmp_path, EXAMPLE, "CRCL")
    (tmp_path / "BE").mkdir()
    assert list_redline_tickers(tmp_path) == ["CRCL", "RKLB"]
    assert list_redline_tickers(None) == []
