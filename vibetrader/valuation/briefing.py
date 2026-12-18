"""What changed since a valuation file was written: price, market, filings, earnings, reported figures.

Pure functions over the store's frames; `render_briefing` turns a `ChangesView` into Markdown for a Claude Code
session (and the owner) to work from. Local data only, no network.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta

import pandas as pd

from vibetrader.config import BENCHMARKS, MARKET_SERIES, YIELD_SERIES
from vibetrader.market.events import earnings_timing
from vibetrader.models import Fact, LeadDoc
from vibetrader.redlines.checks import is_new
from vibetrader.redlines.params import RedLinesFile
from vibetrader.valuation.engine import ValuationResult
from vibetrader.valuation.params import SCENARIOS, ValuationFile
from vibetrader.valuation.report import (
    SCENARIO_LABELS,
    _markdown_table,
    _money,
    _price,
    fmt_input,
    net_debt_from_facts,
)

MISSING = "—"
FILINGS_KEPT_DAYS = 365  # update.FILINGS_LOOKBACK_DAYS
INSIDER_FORMS = {"4", "4/A"}
MARKET_COLUMNS = ["项目", "起点", "起点日期", "最新", "最新日期", "变化"]
COMPARE_COLUMNS = ["项目", "情景", "文件数值", "最新财报", "差异", "截至", "XBRL 标签"]
AVG_DILUTED_LABEL = "上季度平均稀释股数（非情景股数）"


def base_date(vf: ValuationFile) -> date:
    """The day the file's numbers describe: its price date, else `as_of`."""
    return vf.price.date if vf.price is not None and vf.price.date is not None else vf.as_of


def _close_on_or_before(prices: pd.DataFrame, ticker: str, day: date) -> tuple[float, date | None]:
    """Last non-blank close on or before `day` (Yahoo sometimes stores a bar with a blank close)."""
    s = prices.loc[(prices["ticker"] == ticker) & (prices["date"] <= day), ["date", "close"]].dropna()
    if s.empty:
        return math.nan, None
    row = s.sort_values("date").iloc[-1]
    return float(row["close"]), row["date"]


def _level(ticker: str, v: float) -> str:
    if math.isnan(v):
        return MISSING
    if ticker in YIELD_SERIES:
        return f"{v:.2f}%"
    if ticker in MARKET_SERIES:
        return f"{v:.2f}"
    return f"${v:,.2f}"


def _change(ticker: str, a: float, b: float) -> str:
    if math.isnan(a) or math.isnan(b):
        return MISSING
    if ticker in YIELD_SERIES:
        return f"{b - a:+.2f} 个百分点"
    if ticker in MARKET_SERIES:
        return f"{b - a:+.2f} 点"
    return f"{b / a - 1:+.1%}"


def market_table(prices: pd.DataFrame, ticker: str, start: date, end: date) -> pd.DataFrame:
    """The stock, the benchmarks and the market series at `start` and now, with the change."""
    rows = []
    for t in (ticker, *BENCHMARKS, *MARKET_SERIES):
        a, da = _close_on_or_before(prices, t, start)
        b, db = _close_on_or_before(prices, t, end)
        rows.append(
            {
                "项目": MARKET_SERIES.get(t, t),
                "起点": _level(t, a),
                "起点日期": str(da) if da else MISSING,
                "最新": _level(t, b),
                "最新日期": str(db) if db else MISSING,
                "变化": _change(t, a, b),
            }
        )
    return pd.DataFrame(rows, columns=MARKET_COLUMNS)


def relative_moves(prices: pd.DataFrame, ticker: str, start: date, end: date) -> list[str]:
    """The stock's move minus each benchmark's, in percentage points; omitted when either side is missing."""

    def move(t: str) -> float:
        a, _ = _close_on_or_before(prices, t, start)
        b, _ = _close_on_or_before(prices, t, end)
        return b / a - 1

    own = move(ticker)
    out = []
    for b in BENCHMARKS:
        other = move(b)
        if not (math.isnan(own) or math.isnan(other)):
            out.append(f"{ticker} 相对 {b}：{(own - other) * 100:+.1f} 个百分点")
    return out


def filings_since(filings: pd.DataFrame, since: date, today: date) -> tuple[pd.DataFrame, list[str]]:
    """Filings on or after `since`, newest first, without Form 4s; notes summarise Form 4s and storage limits."""
    cols = ["filed", "form", "description", "accession", "url"]
    recent = filings[filings["filed"] >= since] if not filings.empty else filings
    insider = recent[recent["form"].isin(INSIDER_FORMS)]
    other = recent[~recent["form"].isin(INSIDER_FORMS)].sort_values("filed", ascending=False, kind="stable")
    notes = []
    if not insider.empty:
        notes.append(
            f"内部人交易（Form 4）{len(insider)} 笔，{min(insider['filed'])} 至 {max(insider['filed'])}"
        )
    kept_from = today - timedelta(days=FILINGS_KEPT_DAYS)
    if since < kept_from:
        notes.append(f"只保存了最近一年的申报文件，{since} 至 {kept_from} 之间的文件未列出")
    return other.reindex(columns=cols).reset_index(drop=True), notes


_TIMING_ZH = {
    "before open": "盘前",
    "after close": "盘后",
    "during market": "盘中",
    "time not announced": "时间未公布",
}


def timing_zh(when) -> str:
    """Earnings time of day in Chinese (the briefing is a Chinese document)."""
    en = earnings_timing(when)
    return _TIMING_ZH.get(en, en)


def _num(v) -> float | str:
    return MISSING if v is None or (isinstance(v, float) and math.isnan(v)) else v


def earnings_since(earnings: pd.DataFrame, since: date, today: date) -> tuple[pd.DataFrame, str | None]:
    """Earnings reported between `since` and today, and the next scheduled date as text (None if unknown)."""
    rows, upcoming = [], []
    for _, e in earnings.iterrows():
        day = e["when"].date()
        if since <= day <= today:
            rows.append(
                {
                    "日期": str(day),
                    "时间": timing_zh(e["when"]),
                    "EPS 预期": _num(e["eps_estimate"]),
                    "EPS 实际": _num(e["eps_reported"]),
                    "意外%": _num(e["surprise_pct"]),
                }
            )
        elif day > today:
            upcoming.append(e["when"])
    nxt = min(upcoming) if upcoming else None
    text = f"{nxt.date()}（{timing_zh(nxt)}）" if nxt is not None else None
    return pd.DataFrame(rows, columns=["日期", "时间", "EPS 预期", "EPS 实际", "意外%"]), text


def _signed_money(v: float) -> str:
    return ("+" if v > 0 else "") + _money(v)


def inputs_vs_facts(vf: ValuationFile, facts: dict[str, Fact]) -> pd.DataFrame | None:
    """The file's share count and net debt per scenario next to the latest reported figures (None: no facts)."""
    if not facts:
        return None
    rows = []
    shares = facts.get("shares_outstanding")
    net_debt, why = net_debt_from_facts(facts)
    for name in SCENARIOS:
        inputs = vf.inputs(name)
        label = SCENARIO_LABELS[name]
        if "diluted_shares" in inputs and shares is not None:
            mine = inputs["diluted_shares"]
            rows.append(
                {
                    "项目": "稀释后股数",
                    "情景": label,
                    "文件数值": fmt_input("diluted_shares", mine),
                    "最新财报": fmt_input("diluted_shares", shares.value),
                    "差异": f"{mine / shares.value - 1:+.1%}",
                    "截至": str(shares.period_end),
                    "XBRL 标签": shares.tag,
                }
            )
        if "net_debt" in inputs:
            mine = inputs["net_debt"]
            rows.append(
                {
                    "项目": "净债务",
                    "情景": label,
                    "文件数值": _money(mine),
                    "最新财报": MISSING if net_debt is None else _money(net_debt),
                    "差异": MISSING if net_debt is None else _signed_money(mine - net_debt),
                    "截至": str(facts["cash"].period_end) if "cash" in facts else MISSING,
                    "XBRL 标签": "计算" if net_debt is not None else why,
                }
            )
    avg = facts.get("diluted_shares")
    if avg is not None:
        rows.append(
            {
                "项目": AVG_DILUTED_LABEL,
                "情景": MISSING,
                "文件数值": MISSING,
                "最新财报": fmt_input("diluted_shares", avg.value),
                "差异": MISSING,
                "截至": str(avg.period_end),
                "XBRL 标签": avg.tag,
            }
        )
    return pd.DataFrame(rows, columns=COMPARE_COLUMNS)


@dataclass
class ChangesView:
    file: ValuationFile
    since: date  # base_date(file)
    then: ValuationResult  # the file evaluated at its own price
    now: ValuationResult  # the file evaluated at the latest stored close (with facts)
    market: pd.DataFrame
    relative: list[str]
    filings: pd.DataFrame
    filing_notes: list[str]
    earnings: pd.DataFrame
    next_earnings: str | None
    comparison: pd.DataFrame | None
    reality: list[str]
    facts_note: str | None
    redlines: RedLinesFile | None = (
        None  # research/<T>/redlines.yaml; its written lines need a status each update
    )
    redlines_error: str | None = None  # the file exists but cannot be read
    leads: dict[str, list[LeadDoc]] = field(default_factory=dict)  # line text → stored leads, newest first


TYPE_ZH = {"Rule": "规则", "Proposed Rule": "规则提案", "Notice": "通知", "Presidential Document": "总统文件"}


def lead_type(kind: str) -> str:
    return TYPE_ZH.get(kind, kind)


def _position(r: ValuationResult) -> str:
    closest = SCENARIO_LABELS.get(r.closest, MISSING) if r.closest else MISSING
    if r.band and r.band.startswith(("介于", "低于", "高于")):  # already a phrase: 介于「A」与「B」之间
        return f"价格{r.band}，最接近{closest}情景"
    return f"价格带「{r.band or MISSING}」，最接近{closest}情景"


def render_briefing(v: ChangesView) -> str:
    """Markdown briefing: what changed since the file, for a valuation update proposal."""
    t = v.file.ticker
    out = [f"# {t} 自 {v.since} 以来的变化", ""]
    errors = [c.message for c in v.now.checks if c.level == "error"]
    if errors:
        out += [f"- ❌ {m}" for m in errors] + ["", "参数文件有错误：先修正，再写提案。", ""]
    out += ["## 1. 价格与估值位置", ""]
    then_price = f"{_price(v.then.price)}（{v.then.price_date or v.since}）" if v.then.price else MISSING
    out.append(f"- 参数文件价格：{then_price}；{_position(v.then)}")
    if v.now.price_from_file or v.now.price is None:
        out.append("- 最新收盘价：没有已保存的收盘价（运行 python -m vibetrader.update 后再看）")
    else:
        change = f"{v.now.price / v.then.price - 1:+.1%}" if v.then.price else MISSING
        out.append(
            f"- 最新收盘价：{_price(v.now.price)}（{v.now.price_date}），变化 {change}；{_position(v.now)}"
        )
        ups = v.now.scenarios.set_index("scenario")
        parts = [
            f"{SCENARIO_LABELS[s]} {_price(ups.loc[s, 'value'])}（{ups.loc[s, 'upside']:+.1%}）"
            for s in SCENARIOS
            if s in ups.index and not math.isnan(ups.loc[s, "value"])
        ]
        if parts:
            out.append("- 按现价的情景价值与空间：" + "；".join(parts))

    out += ["", "## 2. 市场环境", "", _markdown_table(v.market), ""]
    out += [f"- {line}" for line in v.relative]
    out.append("- 利率与 VIX 只作为证据；是否调整倍数或折现率由提案说明理由。")

    out += ["", "## 3. SEC 申报文件", ""]
    if v.filings.empty:
        out.append("自参数日期以来没有 10-K/10-Q/8-K。")
    else:
        rows = v.filings.assign(link=[f"[链接]({u})" for u in v.filings["url"]]).drop(columns=["url"])
        out.append(
            _markdown_table(
                rows.rename(
                    columns={
                        "filed": "日期",
                        "form": "类型",
                        "description": "说明",
                        "accession": "编号",
                        "link": "链接",
                    }
                )
            )
        )
        out.append("")
        out.append("读取全文：python -m vibetrader.valuation " + t + " --read-filing <编号>")
    out += [f"- {n}" for n in v.filing_notes]

    out += ["", "## 4. 财报", ""]
    out.append("自参数日期以来没有已公布的财报。" if v.earnings.empty else _markdown_table(v.earnings))
    out += ["", f"- 下次财报：{v.next_earnings or '未知'}"]

    out += ["", "## 5. 最新财报数据与参数文件对比", ""]
    if v.comparison is None or v.comparison.empty:
        out.append(v.facts_note or "没有 SEC 财报数据。")
    else:
        out.append(_markdown_table(v.comparison))
        out.append("")
        out.append("- 每个数字都标明了 XBRL 标签；看起来不合理的数字（例如债务极小）要用 10-Q 原文核对。")
    out += [f"- {line}" for line in v.reality]

    out += ["", "## 6. 待网络核实（观察清单与失效条件）", ""]
    if v.file.probability_tree is not None:
        avoid, bull = v.file.probability_tree
        out.append(
            f"- 概率事件（每次更新都要重新评估）：避免熊市「{avoid.event}」{avoid.p:.0%}；"
            f"牛市条件「{bull.event}」{bull.p:.0%}"
        )
    if v.redlines_error is not None:
        out.append(f"红线文件有误：{v.redlines_error}")
    elif v.redlines is None:
        out.append("还没有红线文件。")
    else:
        written = [
            line for line in [*v.redlines.overheat, *v.redlines.thesis_broken] if line.check_type is None
        ]
        for line in written:
            s = line.status
            done = f"（上次核查：{s.checked}，{s.note}）" if s else "（尚未核查）"
            out.append(f"- [ ] {line.text}{done}")
            for d in v.leads.get(line.text, []):
                if is_new(d, s):
                    out.append(
                        f"  - 新线索：{d.date} {lead_type(d.type)} · {d.agencies}：[{d.title}]({d.url})"
                    )
        out += [f"- [ ] 观察：{w}" for w in v.redlines.watch]
        if not written and not v.redlines.watch:
            out.append("红线文件里没有需要人工核查的文字红线或观察项。")
    return "\n".join(out) + "\n"
