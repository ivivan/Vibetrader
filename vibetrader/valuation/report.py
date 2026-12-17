"""Markdown report in the scenario-valuation skill's template. Numbers from the engine, words from the file."""

from __future__ import annotations

import itertools
import math

import pandas as pd

from vibetrader.models import Fact
from vibetrader.valuation.engine import ValuationResult
from vibetrader.valuation.models import MODELS, ebitda_reference
from vibetrader.valuation.params import SCENARIO_LABELS, SCENARIOS, ValuationFile

INPUT_LABELS = {
    "revenue": "目标年度收入",
    "ebitda": "远期 EBITDA",
    "ev_sales": "EV/Sales",
    "ev_ebitda": "EV/EBITDA",
    "net_debt": "净债务",
    "remaining_cash": "剩余现金",
    "diluted_shares": "稀释后股数",
    "discount_rate": "折现率",
    "years": "年数",
    "success_rate": "成功率",
    "segment_revenue": "第二业务收入",
    "segment_ev_sales": "第二业务 EV/Sales",
    "balance": "平均存量",
    "yield_rate": "储备收益率",
    "payout_share": "分给渠道的比例",
    "other_income": "其他收入",
    "operating_costs": "运营成本",
    "ev_gross_profit": "毛利倍数",
}
_MONEY = {
    "revenue",
    "ebitda",
    "net_debt",
    "remaining_cash",
    "segment_revenue",
    "balance",
    "other_income",
    "operating_costs",
}
_MULTIPLE = {"ev_sales", "ev_ebitda", "ev_gross_profit", "segment_ev_sales"}
CORE_LABELS = {
    "revenue": "核心业务收入",
    "ev_sales": "核心 EV/Sales",
}  # when a second segment is valued separately


def has_segment(vf: ValuationFile) -> bool:
    return any("segment_revenue" in vf.scenarios[s] for s in SCENARIOS)


def input_label(vf: ValuationFile | None, name: str) -> str:
    """Plain label of an input; revenue and the multiple read as the core business when a segment is split off."""
    if vf is not None and has_segment(vf) and name in CORE_LABELS:
        return CORE_LABELS[name]
    return INPUT_LABELS.get(name, name)


_RATE = {"discount_rate", "success_rate", "yield_rate", "payout_share"}
CHECK_MARK = {"error": "❌", "warning": "⚠", "info": "ℹ"}
DISCLAIMER = (
    "本报告为情景化研究框架，不构成投资建议。高波动、早期商业化和高杠杆/高稀释标的应特别重视仓位、流动性、"
    "事件风险和模型假设失效风险。"
)


def _money(v: float) -> str:
    sign, a = ("-" if v < 0 else ""), abs(v)
    if a >= 1e9:
        return f"{sign}${a / 1e9:.2f}B"
    if a >= 1e6:
        return f"{sign}${a / 1e6:.1f}M"
    return f"{sign}${a:,.0f}"


def fmt_input(name: str, value: float) -> str:
    if name in _MONEY:
        return _money(value)
    if name in _MULTIPLE:
        return f"{value:.1f}×"
    if name == "yield_rate":  # quarter-point moves matter
        return f"{value:.2%}"
    if name in _RATE:
        return f"{value:.1%}"
    if name == "diluted_shares":
        return f"{value / 1e9:.2f}B" if value >= 1e9 else f"{value / 1e6:.0f}M"
    return f"{value:g}"


def _in_band(band: str) -> str:
    """ "位于「X」"; a price between, below or above bands already reads as a phrase (介于「A」与「B」之间)."""
    return band if band.startswith(("介于", "低于", "高于")) else f"位于「{band}」"


def _price(v: float) -> str:
    return "—" if v is None or math.isnan(v) else f"${v:,.2f}"


def _pct(v: float) -> str:
    return "—" if math.isnan(v) else f"{v:+.1%}"


def _columns(vf: ValuationFile) -> list[str]:
    """Model inputs in model order, then optional ones any scenario sets."""
    spec = MODELS[vf.model]
    cols = [c for c in spec.required]
    for name in spec.optional:
        if any(name in vf.scenarios[s] for s in SCENARIOS):
            cols.append(name)
    return cols


def scenario_table(vf: ValuationFile, result: ValuationResult) -> pd.DataFrame:
    cols = _columns(vf)
    rows = []
    for _, r in result.scenarios.iterrows():
        inputs = vf.inputs(r["scenario"])
        row = {"情景": SCENARIO_LABELS[r["scenario"]]}
        row |= {input_label(vf, c): fmt_input(c, inputs[c]) if c in inputs else "—" for c in cols}
        row |= {"每股价值": _price(r["value"]), "相对现价": _pct(r["upside"])}
        if result.weighted is not None:
            row["概率"] = f"{r['probability']:.0%}"
        rows.append(row)
    return pd.DataFrame(rows)


def _markdown_table(df: pd.DataFrame) -> str:
    lines = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)]
    lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines)


def sensitivity_table(result: ValuationResult, vf: ValuationFile | None = None) -> pd.DataFrame | None:
    """Base-case value per share over the two sensitivity inputs, formatted; first column = row input."""
    if result.sensitivity is None:
        return None
    row, col = result.sensitivity_vars
    grid = result.sensitivity
    return pd.DataFrame(
        [[fmt_input(row, r), *(_price(v) for v in grid.loc[r])] for r in grid.index],
        columns=[
            f"{input_label(vf, row)} ↓ · {input_label(vf, col)} →",
            *(fmt_input(col, c) for c in grid.columns),
        ],
    )


def _position(value: float, points: dict[str, float]) -> str:
    """Where `value` sits among the scenarios' values of one input, in words."""
    ordered = sorted(points.items(), key=lambda kv: kv[1])
    label = lambda s: SCENARIO_LABELS.get(s, s)
    for s, v in ordered:
        if math.isclose(value, v, rel_tol=0.005):
            return f"约等于{label(s)}"
    if value < ordered[0][1]:
        return f"低于{label(ordered[0][0])}"
    if value > ordered[-1][1]:
        return f"高于{label(ordered[-1][0])}"
    for (s0, v0), (s1, v1) in itertools.pairwise(ordered):
        if v0 < value < v1:
            closer = s0 if value - v0 <= v1 - value else s1
            return f"介于{label(s0)}与{label(s1)}之间，更接近{label(closer)}"
    return ""


def implied_lines(vf: ValuationFile, result: ValuationResult) -> list[str]:
    """What the price requires of each solved input (other base inputs held), next to every scenario's value."""
    out = []
    for k, v in result.implied.items():
        points = {s: vf.inputs(s)[k] for s in SCENARIOS if k in vf.inputs(s)}
        shown = " · ".join(f"{SCENARIO_LABELS[s]} {fmt_input(k, x)}" for s, x in points.items())
        name = input_label(vf, k)
        gap = " " if name[-1].isascii() else ""  # "EV/Sales 需", "目标年度收入需"
        out.append(f"{name}{gap}需 {fmt_input(k, v)}：{shown} → {_position(v, points)}")
    return out


def _edge(v: float) -> str:
    return f"${v:,.0f}" if float(v).is_integer() else f"${v:,.2f}"


def band_range(b) -> str:
    """Short range text for a price band: "$45–$60", "$40 以下", "$150 以上"."""
    if b.low is None:
        return f"{_edge(b.high)} 以下"
    if b.high is None:
        return f"{_edge(b.low)} 以上"
    return f"{_edge(b.low)}–{_edge(b.high)}"


def band_table(result: ValuationResult) -> pd.DataFrame:
    """Price bands low to high with their range; the band holding the price is marked."""
    bands = sorted(result.bands, key=lambda b: -math.inf if b.low is None else b.low)
    rows = []
    for b in bands:
        lo = -math.inf if b.low is None else b.low
        hi = math.inf if b.high is None else b.high
        here = result.price is not None and lo <= result.price <= hi
        rows.append(
            {
                "价格带": b.label,
                "范围": band_range(b),
                "现价": f"← 现价 {_price(result.price)}" if here else "",
            }
        )
    return pd.DataFrame(rows, columns=["价格带", "范围", "现价"])


def changelog_table(text: str) -> pd.DataFrame | None:
    """The change log's Markdown table, newest entry first (None when there is no table or no rows)."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("|")]
    if len(lines) < 3:
        return None
    cells = lambda ln: [c.strip() for c in ln.strip("|").split("|")]
    header = cells(lines[0])
    rows = [cells(ln) for ln in lines[2:] if not set(ln) <= set("|-: ")]
    rows = [r for r in rows if len(r) == len(header)]
    if not rows:
        return None
    return pd.DataFrame(rows[::-1], columns=header)


def _band_text(b) -> str:
    if b.low is None:
        return f"{_price(b.high)} 以下"
    if b.high is None:
        return f"{_price(b.low)} 以上"
    return f"{_price(b.low)}–{_price(b.high)}"


def _frontmatter(vf: ValuationFile, result: ValuationResult) -> str:
    def target(s: str) -> str:
        v = result.value(s)
        return "" if math.isnan(v) else f"{v:.2f}"

    lines = [
        "---",
        "type: valuation",
        f"ticker: {vf.ticker}",
        f"date: {result.price_date or ''}",
        f"parameters_as_of: {vf.as_of}",
        f"model: {vf.model}",
        f"price: {'' if result.price is None else f'{result.price:.2f}'}",
        *(["what_if: true"] if result.what_if else []),
        f"rating: {vf.notes.get('rating', '')}",
        f"base_case_target: {target('base')}",
        f"bear_case_target: {target('bear')}",
        f"bull_case_target: {target('bull')}",
        f"weighted_target: {'' if result.weighted is None else f'{result.weighted:.2f}'}",
        "generated_by: python -m vibetrader.valuation",
        "---",
    ]
    return "\n".join(lines)


# item → (label, plain explanation); order = display order
FACT_LABELS = {
    "revenue_ttm": ("近12个月收入", "最近 12 个月的销售额"),
    "revenue_quarter": ("最近一季收入", "最近一个季度的销售额"),
    "operating_cash_flow_ttm": ("近12个月经营现金流", "经营活动带来的现金（负数为流出）"),
    "capex_ttm": ("近12个月资本开支", "购买厂房设备等的支出"),
    "sbc_ttm": ("近12个月股权激励", "以股票支付的员工报酬，是股东的真实成本"),
    "cash": ("现金", "账上的现金及等价物"),
    "short_term_investments": ("短期投资", "一年内可变现的投资"),
    "debt": ("债务", "借款与债券（不含租赁）"),
    "net_debt": ("净债务", "债务 − 现金 − 短期投资；负数表示净现金（现金多于债务）"),
    "minority_interest": ("少数股东权益", "子公司中属于其他股东的部分，不归本公司股东"),
    "shares_outstanding": ("已发行股数（总股本）", "财报封面披露的已发行普通股总数"),
    "diluted_shares": (
        "稀释后股数（季度加权）",
        "包含期权、可转债等可能新增的股份；亏损公司通常不计入，因此常与已发行股数接近",
    ),
}
_SHARE_ITEMS = {"shares_outstanding", "diluted_shares"}


def filing_url(f: Fact) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{f.cik}/{f.accession.replace('-', '')}/"


_BALANCE_ITEMS = ("cash", "short_term_investments", "debt", "minority_interest")
STALE_NOTE = "（旧数据：最新财报未再报告此项）"


def _balance_date(facts: dict[str, Fact]):
    dates = [facts[i].period_end for i in _BALANCE_ITEMS if i in facts]
    return max(dates) if dates else None


def net_debt_from_facts(facts: dict[str, Fact]) -> tuple[float | None, str]:
    """Debt − cash − short-term investments at the latest balance-sheet date. An item the latest filing no longer
    reports (paid-off debt, sold investments) counts as 0 instead of blocking the sum with an old value."""
    latest = _balance_date(facts)

    def current(item):
        f = facts.get(item)
        return f if f is not None and f.period_end == latest else None

    cash = current("cash")
    if cash is None:
        if "cash" in facts:
            return None, "现金与债务的截至日期不同，无法直接相减"
        return None, "缺少现金数据，无法计算"
    debt, sti = current("debt"), current("short_term_investments")
    why = FACT_LABELS["net_debt"][1]
    if debt is None:
        why += "；公司最新财报未报告债务，按 0 计"
    return (debt.value if debt else 0.0) - cash.value - (sti.value if sti else 0.0), why


def facts_table(facts: dict[str, Fact]) -> pd.DataFrame:
    """Latest reported facts in plain words: 项目, 数值, 截至, 来源, 说明, 链接, XBRL 标签."""
    rows = []
    for item, (label, meaning) in FACT_LABELS.items():
        if item == "net_debt":
            value, why = net_debt_from_facts(facts)
            if "cash" in facts:
                ref = facts["cash"]
                rows.append(
                    {
                        "项目": label,
                        "数值": "—" if value is None else _money(value),
                        "截至": str(ref.period_end) if value is not None else "",
                        "来源": "计算",
                        "说明": why,
                        "链接": "",
                        "XBRL 标签": "",
                    }
                )
            continue
        f = facts.get(item)
        if f is None:
            continue
        shown = fmt_input("diluted_shares", f.value) if item in _SHARE_ITEMS else _money(f.value)
        if item in _BALANCE_ITEMS and f.period_end < _balance_date(facts):
            meaning = meaning + STALE_NOTE
        rows.append(
            {
                "项目": label,
                "数值": shown,
                "截至": str(f.period_end),
                "来源": f"{f.form} {f.filed}",
                "说明": meaning,
                "链接": filing_url(f),
                "XBRL 标签": f.tag,
            }
        )
    return pd.DataFrame(rows, columns=["项目", "数值", "截至", "来源", "说明", "链接", "XBRL 标签"])


def reality_lines(vf: ValuationFile, result: ValuationResult) -> list[str]:
    """Plain-language comparison of each scenario with today's reported revenue and share count."""
    lines = []
    rev = result.revenue_now
    for s in SCENARIOS:
        name = SCENARIO_LABELS[s]
        if s in result.growth:
            target = vf.inputs(s)["revenue"]
            verb = "增至" if target >= rev.value else "降至"
            lines.append(
                f"{name}：收入需从 {_money(rev.value)}（截至 {rev.period_end} 的 12 个月）{verb} {vf.target_year} 年"
                f" {_money(target)}，约每年 {result.growth[s]:+.0%}。"
            )
        if s in result.share_change:
            now = result.shares_now
            change = result.share_change[s]
            more = "多" if change >= 0 else "少"
            lines.append(
                f"{name}：假设股数 {fmt_input('diluted_shares', vf.inputs(s)['diluted_shares'])}，"
                f"比现在（{fmt_input('diluted_shares', now.value)}，{now.period_end}）{more} {abs(change):.0%}。"
            )
    return lines


def tree_lines(vf: ValuationFile, result: ValuationResult) -> list[str]:
    """The two events behind the scenario probabilities, in plain words; [] without a tree."""
    if vf.probability_tree is None or result.scenarios["probability"].isna().any():
        return []
    p = dict(zip(result.scenarios["scenario"], result.scenarios["probability"], strict=True))
    avoid, bull = vf.probability_tree
    return [
        f"避免熊市：{avoid.event}（{avoid.p:.0%}）→ 熊市 {p['bear']:.1%}",
        f"若做到，再实现牛市：{bull.event}（{bull.p:.0%}）→ 牛市 {p['bull']:.1%}，基准 {p['base']:.1%}",
    ]


CASH_SKIP = {
    "facts": "还没有 SEC 财报收入数据，因此跳过：美国公司运行 python -m vibetrader.update 即可获取；按国际会计准则报告的外国公司没有这项数据。",
    "too_close": "目标年度离最新财报不足一年，无法计算增长。",
    "rate": "没有可用的折现率（参数文件未给出且没有 10 年期美债数据）。",
}


def cash_method_line(vf: ValuationFile) -> str:
    return (
        f"做法：把情景价值看作 {vf.target_year - 1} 年底的企业价值，倒推公司从 {vf.target_year} 年起需要长期保持的"
        "自由现金流率；增长从情景增速（最高按 40%）逐年降到 3%（10 年）。"
    )


def cash_lines(vf: ValuationFile, result: ValuationResult) -> list[str]:
    """Cash-flow check in plain words: the lasting margin each scenario needs, and today's margin."""
    if not result.cash:
        if result.cash_note == "model":
            return [f"「{MODELS[vf.model].label}」模型没有目标年度收入，暂不适用。"]
        return [CASH_SKIP[result.cash_note]] if result.cash_note in CASH_SKIP else []
    lines = []
    for s, c in result.cash.items():
        rate = f"折现率 {c.rate:.1%}"
        if c.rate_is_default:
            rate += f"，默认：10 年期美债 {result.tnx:.2f}% + 7 个百分点"
        lines.append(
            f"{SCENARIO_LABELS[s]}：值 {_price(result.value(s))} 需要 {vf.target_year} 年起长期保持"
            f" {c.margin:.0%} 的自由现金流率（{rate}）"
        )
    if result.fcf_now is not None:
        margin, end = result.fcf_now
        lines.append(f"目前：{margin:.0%}（近 12 个月，截至 {end}；经营现金流 − 资本开支 − 股权激励）")
    elif result.fcf_note == "missing":
        lines.append("目前：还没有现金流数据（运行 python -m vibetrader.update）。")
    elif result.fcf_note == "period":
        lines.append("目前：现金流数据与收入不是同一期，暂不显示。")
    return lines


def render_report(vf: ValuationFile, result: ValuationResult, facts: dict[str, Fact] | None = None) -> str:
    spec = MODELS[vf.model]
    if result.price is None:
        price_line = "无价格"
    else:
        origin = "假设价格" if result.what_if else "参数文件价格" if result.price_from_file else "收盘价"
        price_line = f"{_price(result.price)}（{origin}，{result.price_date or vf.as_of}）"
    out = [
        _frontmatter(vf, result),
        "",
        f"# {vf.ticker} 估值更新",
        "",
        f"**数据截至：** {result.price_date or vf.as_of}；**现价：** {price_line}；**参数日期：** {vf.as_of}；"
        f"**主模型：** {spec.label}" + (f"（目标年度 {vf.target_year}）" if vf.target_year else "") + "。",
        "",
        "## 1. 一句话结论",
        "",
        vf.notes.get("conclusion", "（参数文件未填写 notes.conclusion）"),
    ]
    if result.price is not None and result.band:
        closest = SCENARIO_LABELS.get(result.closest, "—")
        out += [
            "",
            f"现价{_in_band(result.band)}，最接近{closest}情景（{_price(result.value(result.closest))}）。",
        ]

    out += ["", "## 2. 投资命题", ""]
    out.append(f"- 核心命题：{vf.notes.get('thesis', '（未填写 notes.thesis）')}")
    for key, text in vf.notes.items():
        if key not in ("conclusion", "thesis", "rating"):
            out.append(f"- {key}：{text}")

    out += ["", "## 3. 新消息与模型影响", "", "见 `changelog.md`。", ""]

    if facts:
        table = facts_table(facts)
        table["来源"] = [
            f"[{src}]({url})" if url else src for src, url in zip(table["来源"], table["链接"], strict=True)
        ]
        out += [
            "## 4. 最新财报数据（SEC）",
            "",
            "来自公司向 SEC 提交的财报（XBRL），仅供对照，不会自动修改参数。",
            "",
            _markdown_table(table.drop(columns=["链接"])),
            "",
        ]

    out += [
        "## 5. 三情景估值",
        "",
        f"主模型：{spec.label}。",
        "",
        _markdown_table(scenario_table(vf, result)),
        "",
    ]
    ebitda = {s: ebitda_reference(vf.model, vf.inputs(s)) for s in SCENARIOS}
    if any(v is not None for v in ebitda.values()):
        parts = [f"{SCENARIO_LABELS[s]} {_money(v) if v is not None else '—'}" for s, v in ebitda.items()]
        out += ["扣除运营成本后的 EBITDA（只作对照）：" + " · ".join(parts), ""]
    for s in SCENARIOS:
        if s in vf.narratives:
            out.append(f"- **{SCENARIO_LABELS[s]}**：{vf.narratives[s]}")
    if result.weighted is not None:
        out += ["", f"概率加权估值：**{_price(result.weighted)}**。"]
    tree = tree_lines(vf, result)
    if tree:
        out += ["", "概率来自两个事件："] + [f"- {line}" for line in tree]
    reality = reality_lines(vf, result)
    if reality:
        out += ["", "现实检验（与最新财报对比）："] + [f"- {line}" for line in reality]
    cash = cash_lines(vf, result)
    if cash:
        out += ["", "现金流检验（只作对照，不改变估值）："] + [f"- {line}" for line in cash]
        if result.cash:
            out.append(f"- {cash_method_line(vf)}")
    table = sensitivity_table(result, vf)
    if table is not None:
        out += ["", "敏感性（基准情景，每股价值）：", "", _markdown_table(table)]

    out += ["", "## 6. 价格带与市场隐含预期", ""]
    out += [f"- {_band_text(b)}：{b.label}" for b in result.bands]
    if result.price is not None:
        out += ["", f"当前价格 {_price(result.price)} {_in_band(result.band)}。"]
        needs = implied_lines(vf, result)
        if needs:
            out.append("在其他基准参数不变时，现价要求：" + "；或 ".join(needs) + "。")

    out += ["", "## 7. 后续观察清单与失效条件", ""]
    out.append("观察项与证伪条件见 `redlines.yaml`（论文与红线）。")

    if result.checks:
        out += ["", "## 质量检查", ""]
        out += [f"- {CHECK_MARK[c.level]} {c.message}" for c in result.checks]

    out += ["", "## 8. 风险声明", "", DISCLAIMER, ""]
    return "\n".join(out)
