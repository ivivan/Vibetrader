from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
import yaml

from vibetrader.valuation.engine import evaluate
from vibetrader.valuation.params import load_valuation
from vibetrader.valuation.report import fmt_input, render_report, scenario_table

FIXTURE = Path(__file__).parent / "fixtures" / "rklb_2026-09-23.yaml"
DAY = date(2026, 9, 22)


@pytest.fixture
def vf():
    return load_valuation(FIXTURE)


@pytest.mark.parametrize(
    ("name", "value", "text"),
    [
        ("revenue", 3.4e9, "$3.40B"),
        ("net_debt", -1.2e9, "-$1.20B"),
        ("remaining_cash", 250e6, "$250.0M"),
        ("ev_sales", 10, "10.0×"),
        ("diluted_shares", 700e6, "700M"),
        ("diluted_shares", 1.25e9, "1.25B"),
        ("success_rate", 0.35, "35.0%"),
        ("discount_rate", 0.12, "12.0%"),
        ("years", 2, "2"),
    ],
)
def test_fmt_input(name, value, text):
    assert fmt_input(name, value) == text


def test_scenario_table(vf):
    t = scenario_table(vf, evaluate(vf, 72.0, DAY, DAY))
    assert list(t.columns) == [
        "情景",
        "目标年度收入",
        "EV/Sales",
        "净债务",
        "稀释后股数",
        "每股价值",
        "相对现价",
    ]
    assert t.iloc[1].tolist() == ["基准", "$3.40B", "10.0×", "$2.00B", "700M", "$45.71", "-36.5%"]
    assert t.iloc[2]["相对现价"] == "+44.8%"


def test_report_numbers_and_frontmatter(vf):
    md = render_report(vf, evaluate(vf, 72.0, DAY, DAY))
    front = yaml.safe_load(md.split("---")[1])
    assert front["ticker"] == "RKLB"
    assert front["date"] == DAY
    assert front["parameters_as_of"] == date(2026, 9, 23)
    assert front["base_case_target"] == 45.71
    assert front["bear_case_target"] == 13.6
    assert front["bull_case_target"] == 104.24
    assert front["rating"] == "hold"
    assert "| 基准 | $3.40B | 10.0× | $2.00B | 700M | $45.71 | -36.5% |" in md
    assert "需验证区间" in md
    assert "$5.24B" in md and "15.4×" in md
    assert "观察项与证伪条件见 `redlines.yaml`" in md  # watch lists moved to redlines.yaml
    assert vf.narratives["base"] in md
    assert vf.notes["conclusion"] in md
    assert "不构成投资建议" in md


def test_report_lists_checks_and_file_price(vf):
    md = render_report(vf, evaluate(vf, None, None, date(2026, 12, 9)))
    assert "参数文件价格" in md
    assert "⚠" in md and "参数文件中的价格" in md


def test_report_without_price(vf):
    vf = replace(vf, price=None)
    md = render_report(vf, evaluate(vf, None, None, DAY))
    assert "无价格" in md
    assert "$45.71" in md


def test_report_probability_weighted(vf):
    vf = replace(vf, probabilities={"bear": 0.25, "base": 0.5, "bull": 0.25})
    md = render_report(vf, evaluate(vf, 72.0, DAY, DAY))
    assert "概率加权" in md and "$52.32" in md


def test_implied_lines_and_sensitivity_table(vf):
    from vibetrader.valuation.report import implied_lines, sensitivity_table

    r = evaluate(vf, 72.0, DAY, DAY)
    assert implied_lines(vf, r) == [
        "目标年度收入需 $5.24B：熊市 $2.20B · 基准 $3.40B · 牛市 $5.00B → 高于牛市",
        "EV/Sales 需 15.4×：熊市 6.0× · 基准 10.0× · 牛市 14.0× → 高于牛市",
    ]
    t = sensitivity_table(r)
    assert t.columns[0] == "目标年度收入 ↓ · EV/Sales →" and t.columns[3] == "10.0×"
    assert t.iloc[2].tolist()[0] == "$3.40B" and t.iloc[2, 3] == "$45.71"


def _sample_facts():
    import json

    from vibetrader.market.facts import facts_by_item, parse_company_facts

    doc = json.loads(
        (Path(__file__).parent / "fixtures" / "companyfacts_sample.json").read_text(encoding="utf-8")
    )
    return facts_by_item(parse_company_facts("RKLB", doc))


def test_facts_table_plain_labels_and_net_debt():
    from vibetrader.valuation.report import facts_table

    t = facts_table(_sample_facts()).set_index("项目")
    assert t.loc["现金", "数值"] == "$2.13B"
    assert t.loc["近12个月收入", "数值"] == "$769.0M"
    assert t.loc["净债务", "数值"] == "-$1.85B"
    assert t.loc["已发行股数（总股本）", "数值"] == "598M"
    assert t.loc["现金", "来源"] == "10-Q 2026-08-08"
    assert t.loc["现金", "链接"] == "https://www.sec.gov/Archives/edgar/data/1819994/000126000020/"
    assert all(t["说明"].str.len() > 0)


def test_net_debt_needs_same_period():
    from dataclasses import replace as dc_replace

    from vibetrader.valuation.report import facts_table

    facts = _sample_facts()
    facts["cash"] = dc_replace(facts["cash"], period_end=date(2025, 12, 31))  # no cash at the newest date
    row = facts_table(facts).set_index("项目").loc["净债务"]
    assert row["数值"] == "—" and "日期不同" in row["说明"]


def test_net_debt_treats_items_missing_from_latest_filing_as_zero():
    from dataclasses import replace as dc_replace

    from vibetrader.valuation.report import facts_table

    facts = _sample_facts()
    facts["short_term_investments"] = dc_replace(
        facts["short_term_investments"], period_end=date(2021, 12, 31)
    )
    t = facts_table(facts).set_index("项目")
    assert t.loc["净债务", "数值"] == "-$1.68B"  # 0.45 - 2.13, the 2021 investments are not counted
    assert "未再报告" in t.loc["短期投资", "说明"]


def test_net_debt_without_any_debt():
    from vibetrader.valuation.report import facts_table

    facts = _sample_facts()
    del facts["debt"]
    row = facts_table(facts).set_index("项目").loc["净债务"]
    assert row["数值"] == "-$2.30B" and "未报告债务" in row["说明"]


def test_plain_labels_for_shares_and_falling_revenue(vf):
    from dataclasses import replace as dc_replace

    from vibetrader.valuation.report import facts_table, reality_lines

    facts = _sample_facts()
    t = facts_table(facts).set_index("项目")
    assert "亏损公司" in t.loc["稀释后股数（季度加权）", "说明"]
    facts["revenue_ttm"] = dc_replace(facts["revenue_ttm"], value=3.0e9)
    lines = reality_lines(vf, evaluate(vf, 72.0, DAY, DAY, facts=facts))
    assert any("降至" in line and "熊市" in line for line in lines)


def test_report_has_facts_and_reality(vf):
    facts = _sample_facts()
    md = render_report(vf, evaluate(vf, 72.0, DAY, DAY, facts=facts), facts)
    assert "最新财报数据（SEC）" in md and "$2.13B" in md
    assert "现实检验" in md and "每年" in md and "比现在" in md


def test_implied_lines_between_scenarios(vf):
    from vibetrader.valuation.report import implied_lines

    lines = implied_lines(vf, evaluate(vf, 50.0, DAY, DAY))
    assert lines[0].endswith("→ 介于基准与牛市之间，更接近基准")
    low = implied_lines(vf, evaluate(vf, 5.0, DAY, DAY))
    assert low[0].endswith("→ 低于熊市")


def test_band_table_marks_price_and_ranges(vf):
    from vibetrader.valuation.report import band_table

    t = band_table(evaluate(vf, 72.0, DAY, DAY))
    assert t["价格带"].tolist() == ["明显悲观", "基准区间", "需验证区间", "牛市定价", "全面成功"]
    assert t["范围"].tolist() == ["$40 以下", "$45–$60", "$65–$85", "$100–$120", "$150 以上"]
    assert t["现价"].tolist() == ["", "", "← 现价 $72.00", "", ""]


def test_band_table_price_in_gap(vf):
    from vibetrader.valuation.report import band_table

    t = band_table(evaluate(vf, 42.0, DAY, DAY))
    assert all(v == "" for v in t["现价"])  # the band metric says "between"; no row is marked


def test_changelog_table_newest_first():
    from vibetrader.valuation.report import changelog_table

    text = (
        "# RKLB 估值变更日志\n\n| 日期 | 新信息 | 置信度 |\n|---|---|---|\n"
        "| 2026-09-23 | 转录 | 中 |\n| 2026-12-11 | Neutron 推迟 | 中 |\n"
    )
    t = changelog_table(text)
    assert t.columns.tolist() == ["日期", "新信息", "置信度"]
    assert t["日期"].tolist() == ["2026-12-11", "2026-09-23"]
    assert changelog_table("") is None and changelog_table("no table here") is None


def test_segment_labels_and_columns(vf):
    from vibetrader.valuation.report import implied_lines, scenario_table

    for s in ("bear", "base", "bull"):
        vf.scenarios[s]["segment_revenue"] = replace(vf.scenarios[s]["revenue"], value=1.0e9)
        vf.scenarios[s]["segment_ev_sales"] = replace(vf.scenarios[s]["ev_sales"], value=8.0)
    r = evaluate(vf, 72.0, DAY, DAY)
    t = scenario_table(vf, r)
    assert {"核心业务收入", "第二业务收入", "第二业务 EV/Sales"} <= set(t.columns)
    assert t.loc[1, "第二业务收入"] == "$1.00B" and t.loc[1, "第二业务 EV/Sales"] == "8.0×"
    assert implied_lines(vf, r)[0].startswith("核心业务收入需 ")
    assert "核心业务收入" in render_report(vf, r)


@pytest.mark.parametrize(
    ("name", "value", "text"),
    [
        ("balance", 73.9e9, "$73.90B"),
        ("yield_rate", 0.035, "3.50%"),
        ("payout_share", 0.62, "62.0%"),
        ("other_income", 0.3e9, "$300.0M"),
        ("operating_costs", 0.58e9, "$580.0M"),
    ],
)
def test_yield_inputs_format_and_labels(name, value, text):
    from vibetrader.valuation.report import INPUT_LABELS

    assert fmt_input(name, value) == text
    assert name in INPUT_LABELS


def test_price_in_band_gap_is_not_quoted_twice(vf):
    from vibetrader.valuation.engine import evaluate

    text = render_report(vf, evaluate(vf, 92.0, date(2026, 9, 22), date(2026, 9, 23)))
    assert "「介于" not in text
    assert "现价介于「需验证区间」与「牛市定价」之间" in text


def test_yield_rate_shows_two_decimals():
    assert fmt_input("yield_rate", 0.0325) == "3.25%"


def test_facts_table_shows_cash_flow_items():
    from vibetrader.valuation.report import facts_table

    t = facts_table(_sample_facts()).set_index("项目")
    assert t.loc["近12个月经营现金流", "数值"] == "-$230.0M"
    assert t.loc["近12个月资本开支", "数值"] == "$120.0M"
    assert t.loc["近12个月股权激励", "数值"] == "$60.0M"


def test_tree_lines(vf):
    from vibetrader.valuation.params import TreeStep
    from vibetrader.valuation.report import tree_lines

    assert tree_lines(vf, evaluate(vf, 72.0, date(2026, 9, 22), date(2026, 9, 23))) == []
    tree = replace(
        vf, probabilities=None, probability_tree=(TreeStep("首飞", 0.7), TreeStep("稳定发射", 0.35))
    )
    r = evaluate(tree, 72.0, date(2026, 9, 22), date(2026, 9, 23))
    assert tree_lines(tree, r) == [
        "避免熊市：首飞（70%）→ 熊市 30.0%",
        "若做到，再实现牛市：稳定发射（35%）→ 牛市 24.5%，基准 45.5%",
    ]
    assert "概率来自两个事件：" in render_report(tree, r)


def test_cash_lines_default_rate_and_report(vf):
    from vibetrader.valuation.report import cash_lines

    facts = _sample_facts()
    r = evaluate(vf, 72.0, date(2026, 9, 22), date(2026, 9, 23), facts=facts, tnx=4.93)
    lines = cash_lines(vf, r)
    assert len(lines) == 4  # three scenarios + today's margin
    assert lines[1].startswith("基准：值 $45.71 需要 2028 年起长期保持")
    assert "默认：10 年期美债 4.93% + 7 个百分点" in lines[1]
    assert lines[3].startswith("目前：") and "近 12 个月，截至 2026-06-30" in lines[3]
    text = render_report(vf, r, facts)
    assert "现金流检验（只作对照，不改变估值）：" in text and "2027 年底" in text


def test_cash_lines_skip_reasons(vf):
    from vibetrader.valuation.report import cash_lines

    r = evaluate(vf, 72.0, date(2026, 9, 22), date(2026, 9, 23), facts=_sample_facts(), tnx=None)
    assert cash_lines(vf, r) == ["没有可用的折现率（参数文件未给出且没有 10 年期美债数据）。"]
    r = evaluate(vf, 72.0, date(2026, 9, 22), date(2026, 9, 23))
    assert cash_lines(vf, r) == [
        "还没有 SEC 财报收入数据，因此跳过：美国公司运行 python -m vibetrader.update 即可获取；按国际会计准则报告的外国公司没有这项数据。"
    ]


def test_cash_lines_explain_missing_today_margin(vf):
    from vibetrader.valuation.report import cash_lines

    facts = {k: v for k, v in _sample_facts().items() if k != "capex_ttm"}
    lines = cash_lines(vf, evaluate(vf, 72.0, date(2026, 9, 22), date(2026, 9, 23), facts=facts, tnx=4.93))
    assert lines[-1] == "目前：还没有现金流数据（运行 python -m vibetrader.update）。"


def test_report_points_to_redlines(vf):
    assert vf.watch  # the fixture still has the old lists; the report no longer shows them
    md = render_report(vf, evaluate(vf, 72.0, DAY, DAY))
    assert "观察项与证伪条件见 `redlines.yaml`（论文与红线）。" in md
    assert vf.watch[0] not in md


def test_gross_profit_multiple_label_and_ebitda_line(tmp_path):
    from vibetrader.valuation.engine import evaluate
    from vibetrader.valuation.params import load_valuation
    from vibetrader.valuation.report import INPUT_LABELS

    assert INPUT_LABELS["ev_gross_profit"] == "毛利倍数" and fmt_input("ev_gross_profit", 12) == "12.0×"

    def write(costs: bool):
        c = " operating_costs: 0.6B," if costs else ""
        case = (
            f"{{balance: 70B, yield_rate: 3.5%, payout_share: 70%, other_income: 0.2B,{c}"
            " ev_gross_profit: 6, net_debt: -1.8B, diluted_shares: 277M}"
        )
        f = tmp_path / "valuation.yaml"
        f.write_text(
            "ticker: CRCL\nas_of: 2026-12-17\nmodel: yield_gross_profit\nscenarios:\n"
            f"  bear: {case}\n  base: {case}\n  bull: {case}\n",
            encoding="utf-8",
        )
        vf = load_valuation(f)
        return render_report(vf, evaluate(vf, 40.0, date(2026, 12, 16), date(2026, 12, 17)))

    text = write(True)
    # EBITDA = 70B × 3.5% × 30% + 0.2B − 0.6B = 0.335B
    assert "扣除运营成本后的 EBITDA（只作对照）：熊市 $335.0M · 基准 $335.0M · 牛市 $335.0M" in text
    assert "毛利倍数" in text
    assert "EBITDA（只作对照）" not in write(False)
