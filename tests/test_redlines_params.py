from datetime import date
from pathlib import Path

import pytest

from vibetrader.redlines.params import (
    LeadSearch,
    LineStatus,
    RedLinesError,
    lead_searches,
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
    with pytest.raises(RedLinesError, match="论文破裂第 1 条的 check.type"):
        load_redlines(write(tmp_path, "thesis_broken:\n  - text: x\n    check: {type: moon_phase}\n"))


def test_missing_required_field(tmp_path):
    text = "overheat:\n  - text: a\n    check: {type: share_growth, max: 0.1}\n  - text: b\n    check: {type: hot_momentum, above_ma200: 0.5}\n"
    with pytest.raises(RedLinesError, match="过热第 2 条的 check.rsi：缺少"):
        load_redlines(write(tmp_path, text))


def test_bad_scenario_name(tmp_path):
    with pytest.raises(RedLinesError, match="过热第 1 条的 check.scenario"):
        load_redlines(
            write(tmp_path, "overheat:\n  - text: a\n    check: {type: price_above_value, scenario: moon}\n")
        )


def test_line_needs_check_or_status_not_both(tmp_path):
    text = (
        "overheat:\n  - text: a\n    check: {type: share_growth, max: 0.1}\n"
        "    status: {state: ok, checked: 2026-12-16, note: x}\n"
    )
    with pytest.raises(RedLinesError, match="过热第 1 条：同时有 check 和 status"):
        load_redlines(write(tmp_path, text))


def test_bad_status_state_and_date(tmp_path):
    with pytest.raises(RedLinesError, match="status.state"):
        load_redlines(
            write(
                tmp_path,
                "thesis_broken:\n  - text: a\n    status: {state: bad, checked: 2026-12-16, note: x}\n",
            )
        )
    with pytest.raises(RedLinesError, match="status.checked：不是日期"):
        load_redlines(
            write(tmp_path, "thesis_broken:\n  - text: a\n    status: {state: ok, checked: 12/16, note: x}\n")
        )


def test_line_needs_text(tmp_path):
    with pytest.raises(RedLinesError, match="过热第 1 条：缺少文字"):
        load_redlines(write(tmp_path, "overheat:\n  - check: {type: share_growth, max: 0.1}\n"))


def test_list_redline_tickers(tmp_path):
    write(tmp_path, EXAMPLE, "rklb")
    write(tmp_path, EXAMPLE, "CRCL")
    (tmp_path / "BE").mkdir()
    assert list_redline_tickers(tmp_path) == ["CRCL", "RKLB"]
    assert list_redline_tickers(None) == []


def test_bad_calendar_date_is_a_file_error(tmp_path):
    text = "thesis_broken:\n  - text: a\n    status: {state: ok, checked: 2026-13-01, note: x}\n"
    with pytest.raises(RedLinesError):
        load_redlines(write(tmp_path, text))


def test_wrong_encoding_is_a_file_error(tmp_path):
    p = write(tmp_path, "")
    p.write_bytes("buy_reason: 航天\n".encode("gbk"))
    with pytest.raises(RedLinesError, match="UTF-8"):
        load_redlines(p)


def test_errors_are_chinese_with_a_short_path(tmp_path):
    with pytest.raises(RedLinesError) as e:
        load_redlines(write(tmp_path, "overheat:\n  - text: a\n    check: {type: moon}\n"))
    msg = str(e.value)
    assert msg.startswith("RKLB/redlines.yaml：") and str(tmp_path) not in msg
    assert "必须是以下之一" in msg


def test_insider_window_longer_than_download_rejected(tmp_path):
    text = "thesis_broken:\n  - text: a\n    check: {type: insider_selling, min_usd: 1e7, days: 180}\n"
    with pytest.raises(RedLinesError, match="最多 90 天"):
        load_redlines(write(tmp_path, text))


def test_revenue_growth_quarters_capped(tmp_path):
    text = EXAMPLE.replace(
        "{type: revenue_growth, min: 0.15}", "{type: revenue_growth, min: 0.15, quarters: 7}"
    )
    with pytest.raises(RedLinesError, match="最多 6"):
        load_redlines(write(tmp_path, text))


def test_sentiment_and_supply_checks_load(tmp_path):
    text = EXAMPLE.replace(
        "watch:",
        "  - text: 人群过度乐观\n    check: {type: crowd_optimism}\n"
        "  - text: 盈利预测被下调\n    check: {type: estimate_cuts, ratio: 3}\n"
        "  - text: USDC 跌破 600 亿\n    check: {type: stablecoin_supply, coin: usdc, min: 60B}\n"
        "watch:",
    )
    rf = load_redlines(write(tmp_path, text))
    crowd, cuts, supply = rf.thesis_broken[-3:]
    assert crowd.fields == {"above_target": 0.0, "max_short": 0.02}
    assert cuts.fields == {"ratio": 3.0, "min_drop": 0.03}
    assert supply.fields == {"coin": "USDC", "min": 60e9, "days": 90}


def test_stablecoin_supply_needs_a_coin(tmp_path):
    text = EXAMPLE.replace(
        "watch:", "  - text: 流通量\n    check: {type: stablecoin_supply, min: 60B}\nwatch:"
    )
    with pytest.raises(RedLinesError, match="coin"):
        load_redlines(write(tmp_path, text))


def test_written_line_with_leads(tmp_path):
    text = (
        "thesis_broken:\n"
        "  - text: NRC 审批出现重大挫折\n"
        "    status: {state: ok, checked: 2026-12-17, note: 无}\n"
        "    leads:\n"
        "      - {source: federal_register, terms: [Oklo, ' event contracts '], "
        "agencies: [nuclear-regulatory-commission]}\n"
        "  - text: 没有线索的文字红线\n"
    )
    f = load_redlines(write(tmp_path, text))
    assert f.thesis_broken[0].leads == (
        LeadSearch("federal_register", ("Oklo", "event contracts"), ("nuclear-regulatory-commission",)),
    )
    assert f.thesis_broken[1].leads == ()


@pytest.mark.parametrize(
    "body",
    [
        (
            "  - text: x\n    check: {type: share_growth, max: 0.1}\n"
            "    leads: [{source: federal_register, terms: [a]}]\n"
        ),
        "  - text: x\n    leads: [{source: courtlistener, terms: [a]}]\n",
        "  - text: x\n    leads: [{source: federal_register}]\n",
        "  - text: x\n    leads: [{source: federal_register, terms: []}]\n",
        "  - text: x\n    leads: [{source: federal_register, terms: ['  ']}]\n",
        "  - text: x\n    leads: {source: federal_register, terms: [a]}\n",
        "  - text: x\n    leads: [{source: federal_register, terms: [a], agency: [x]}]\n",
    ],
)
def test_leads_errors(tmp_path, body):
    with pytest.raises(RedLinesError, match="leads"):
        load_redlines(write(tmp_path, "thesis_broken:\n" + body))


def test_lead_searches_lists_every_file(tmp_path):
    lead = "    leads: [{source: federal_register, terms: [a]}]\n"
    write(tmp_path, "thesis_broken:\n  - text: NRC 挫折\n" + lead, "OKLO")
    write(tmp_path, "thesis_broken:\n  - text: 预测市场被禁\n" + lead + "  - text: 无线索\n", "HOOD")
    write(tmp_path, "thesis_broken: [unclosed", "BAD")
    found = lead_searches(tmp_path)
    assert [(t, txt) for t, txt, _ in found] == [("HOOD", "预测市场被禁"), ("OKLO", "NRC 挫折")]
    assert found[0][2] == LeadSearch("federal_register", ("a",))
    assert lead_searches(None) == []
