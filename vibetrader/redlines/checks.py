"""Red-line checks: pure functions over prices, valuation values, SEC facts and insider trades.

Each check gives a state (ok / near / hit / unknown) and one Chinese sentence with the numbers. Missing data is
"unknown" with the reason, never "ok". The "near" rules are fixed here, not in the file.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

import pandas as pd

from vibetrader.models import Fact, LeadDoc, Sentiment
from vibetrader.redlines.params import LineStatus, RedLine
from vibetrader.valuation.params import SCENARIO_LABELS

State = Literal["ok", "near", "hit", "unknown"]
ICONS = {"ok": "🟢", "near": "🟡", "hit": "🔴", "unknown": "⚪"}
_WORST = ("hit", "near", "unknown", "ok")
NO_SEC = "没有 SEC 财报数据（外国公司不向 SEC 报送此数据，或尚未获取）。"


@dataclass(frozen=True)
class Inputs:
    today: date
    price: float | None
    price_date: date | None
    values: dict[str, float] | None  # per-share value by scenario; None: no usable valuation
    rsi: float | None
    sma200: float | None
    facts: dict[str, Fact]
    insider: pd.DataFrame  # store.get_insider frame
    latest_filing: date | None  # newest 10-Q / 10-K / 8-K (or amendment)
    insider_fetched: bool  # a Form 4 fetch has succeeded for this ticker at least once
    sentiment: Sentiment | None = None  # newest stored crowd snapshot
    supply: dict[str, pd.Series] = field(
        default_factory=dict
    )  # coin → daily circulating supply, oldest first
    leads: dict[str, list[LeadDoc]] = field(default_factory=dict)  # line text → stored leads, newest first


@dataclass(frozen=True)
class LineResult:
    text: str
    state: State
    message: str
    written: bool  # a written line (checked by Claude), not an automatic check
    review_due: bool  # written line not checked since the latest filing, or a lead came after the check
    leads: tuple[LeadDoc, ...] = ()  # written lines: every stored lead, newest first
    new_leads: int = 0  # leads published after the line's check date (all of them when never checked)


def _missing(x: float | None) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def _usd(v: float) -> str:
    if abs(v) >= 1e8:
        return f"{v / 1e8:.2f} 亿美元"
    if abs(v) >= 1e4:
        return f"{v / 1e4:,.0f} 万美元"
    return f"{v:,.0f} 美元"


def _shares(v: float) -> str:
    return f"{v / 1e8:.2f} 亿股" if abs(v) >= 1e8 else f"{v / 1e4:,.0f} 万股"


def _price_above_value(f: dict, x: Inputs) -> tuple[State, str]:
    if _missing(x.price):
        return "unknown", "没有价格数据。"
    if x.values is None:
        return "unknown", "没有可用的估值文件，无法与情景价值比较。"
    name, v = SCENARIO_LABELS[f["scenario"]], x.values[f["scenario"]]
    when = f"（{x.price_date} 收盘）" if x.price_date else ""
    if x.price > v:
        return "hit", f"股价 ${x.price:.2f}{when}已高于{name}情景价值 ${v:.2f}。"
    gap = v / x.price - 1
    state: State = "near" if x.price >= 0.9 * v else "ok"
    return state, f"股价 ${x.price:.2f}{when}，{name}情景价值 ${v:.2f}，还差 {gap:.0%}。"


def _hot_momentum(f: dict, x: Inputs) -> tuple[State, str]:
    if _missing(x.rsi) or _missing(x.sma200) or _missing(x.price):
        return "unknown", "价格历史不足 200 天，暂时无法计算 RSI 与 200 日均线。"
    gap = x.price / x.sma200 - 1
    hot = [x.rsi >= f["rsi"], gap >= f["above_ma200"]]
    state: State = "hit" if all(hot) else "near" if any(hot) else "ok"
    side = f"高 {gap:.0%}" if gap >= 0 else f"低 {-gap:.0%}"
    when = f"截至 {x.price_date}，" if x.price_date else ""
    return state, (
        f"{when}RSI 为 {x.rsi:.0f}（红线 {f['rsi']:.0f}），股价比 200 日均线{side}（红线：高 {f['above_ma200']:.0%}）。"
    )


def _share_growth(f: dict, x: Inputs) -> tuple[State, str]:
    now, prior = x.facts.get("shares_outstanding"), x.facts.get("shares_outstanding_prior")
    if not x.facts:
        return "unknown", NO_SEC
    if now is None:
        return "unknown", "SEC 数据中没有这家公司的封面流通股数，无法比较。"
    if prior is None or not prior.value:
        return "unknown", "缺少一年前的流通股数，无法比较。"
    g = now.value / prior.value - 1
    state: State = "hit" if g > f["max"] else "near" if g > 0.75 * f["max"] else "ok"
    return state, (
        f"流通股数从 {_shares(prior.value)}（{prior.period_end}）变为 {_shares(now.value)}（{now.period_end}），"
        f"变化 {g:+.1%}（红线 {f['max']:.0%}）。"
    )


def _year_earlier(facts: dict[str, Fact], q: Fact) -> Fact | None:
    target = q.period_end - timedelta(days=365)
    for item, other in facts.items():
        if item.removeprefix("revenue_q").isdigit() and abs((other.period_end - target).days) <= 7:
            return other
    return None


def _revenue_growth(f: dict, x: Inputs) -> tuple[State, str]:
    if "revenue_q1" not in x.facts:
        return "unknown", NO_SEC if not x.facts else "缺少季度收入数据。"
    growth = []
    for i in range(1, f["quarters"] + 1):
        q = x.facts.get(f"revenue_q{i}")
        old = _year_earlier(x.facts, q) if q is not None else None
        if q is None or old is None or not old.value:
            return "unknown", "缺少一年前同季度的收入数据，无法计算同比增长。"
        growth.append((q.period_end, q.value / old.value - 1))
    below = [g < f["min"] for _, g in growth]
    state: State = "hit" if all(below) else "near" if below[0] else "ok"
    shown = "，".join(f"截至 {end} 的季度 {g:+.0%}" for end, g in growth)
    return state, f"季度收入同比增长：{shown}（红线 {f['min']:.0%}，连续 {f['quarters']} 个季度）。"


def _cash_runway(f: dict, x: Inputs) -> tuple[State, str]:
    cash, ocf, capex = (x.facts.get(k) for k in ("cash", "operating_cash_flow_ttm", "capex_ttm"))
    if cash is None or ocf is None or capex is None:
        return "unknown", NO_SEC if not x.facts else "缺少现金或过去 12 个月的现金流数据。"
    sti = x.facts.get("short_term_investments")
    total = cash.value + (sti.value if sti is not None else 0.0)
    fcf = ocf.value - capex.value
    if fcf >= 0:
        return "ok", f"过去 12 个月自由现金流为正（{_usd(fcf)}，截至 {ocf.period_end}），已能自我造血。"
    years = total / -fcf
    state: State = "hit" if years < f["min_years"] else "near" if years < 1.5 * f["min_years"] else "ok"
    return state, (
        f"现金与短期投资 {_usd(total)}（截至 {cash.period_end}），过去 12 个月消耗 {_usd(-fcf)}，"
        f"约可支撑 {years:.1f} 年（红线 {f['min_years']:g} 年）。"
    )


def _insider_selling(f: dict, x: Inputs) -> tuple[State, str]:
    df = x.insider
    if not x.facts and df.empty:
        return "unknown", "没有内部人士交易数据（外国公司不向 SEC 报送此数据，或尚未获取）。"
    if not x.insider_fetched:
        return "unknown", "尚未获取内部人士交易数据：更新价格后会自动下载最近 90 天的申报。"
    since = x.today - timedelta(days=f["days"])
    window = df[(df["code"] == "S") & (df["trade_date"] >= since)] if not df.empty else df
    sales = window[window["price"].notna()] if not window.empty else window
    unpriced = len(window) - len(sales)
    newest = f"（最新申报 {df['filed'].max()}）" if not df.empty else ""
    value = sales["shares"] * sales["price"] if not sales.empty else pd.Series(dtype=float)
    planned_mask = sales["planned"].map(lambda p: p is True) if not sales.empty else pd.Series(dtype=bool)
    unplanned, planned = float(value[~planned_mask].sum()), float(value[planned_mask].sum())
    state: State = "hit" if unplanned >= f["min_usd"] else "near" if unplanned >= 0.5 * f["min_usd"] else "ok"
    tail = f"{unpriced} 笔卖出未注明价格，未计入。" if unpriced else ""
    if unplanned == 0 and planned == 0:
        return (
            state,
            f"近 {f['days']} 天没有内部人士公开市场卖出{newest}（红线 {_usd(f['min_usd'])}）。{tail}",
        )
    msg = (
        f"近 {f['days']} 天内部人士非计划性公开市场卖出 {_usd(unplanned)}{newest}（红线 {_usd(f['min_usd'])}），"
        f"计划内卖出 {_usd(planned)}。{tail}"
    )
    if not sales.empty and sales["planned"].map(lambda p: p is None).any():
        msg += "部分申报未注明是否属于 10b5-1 计划，已按非计划计入。"
    return state, msg


NO_SENTIMENT = "尚未获取分析师与做空数据：更新价格后会自动获取。"
MIN_ANALYSTS = 3


def _crowd_optimism(f: dict, x: Inputs) -> tuple[State, str]:
    s = x.sentiment
    if s is None:
        return "unknown", NO_SENTIMENT
    if s.analysts is None or s.analysts < MIN_ANALYSTS:
        return "unknown", f"跟踪的分析师不足 {MIN_ANALYSTS} 位，平均目标价没有代表性。"
    if _missing(x.price):
        return "unknown", "没有价格数据。"
    if s.target_mean is None or s.short_pct is None:
        return "unknown", "缺少分析师平均目标价或做空比例。"
    line = s.target_mean * (1 + f["above_target"])
    above, quiet = x.price >= line, s.short_pct <= f["max_short"]
    close = (
        x.price >= 0.9 * line
    )  # low short interest alone is normal for large companies: only near the target
    state: State = "hit" if above and quiet else "near" if above or (close and quiet) else "ok"
    gap = x.price / s.target_mean - 1
    side = f"高 {gap:.0%}" if gap >= 0 else f"低 {-gap:.0%}"
    margin = f"高出 {f['above_target']:.0%}" if f["above_target"] else "达到"
    short_when = f"（截至 {s.short_date}）" if s.short_date else ""
    return state, (
        f"截至 {s.date}，股价 ${x.price:.2f}，{s.analysts} 位分析师平均目标价 ${s.target_mean:.2f}（股价{side}；"
        f"红线：{margin}目标价）；做空占流通股 {s.short_pct:.1%}{short_when}（红线 {f['max_short']:.0%} 以下）。"
    )


def _estimate_cuts(f: dict, x: Inputs) -> tuple[State, str]:
    s = x.sentiment
    if s is None:
        return "unknown", NO_SENTIMENT
    if s.analysts is None or s.analysts < MIN_ANALYSTS:
        return "unknown", f"跟踪的分析师不足 {MIN_ANALYSTS} 位，盈利预测修订没有代表性。"
    if s.revisions_up is None or s.revisions_down is None:
        return "unknown", "缺少盈利预测修订数据。"
    up, down = s.revisions_up, s.revisions_down
    counted = down >= 3 and down >= f["ratio"] * up
    known = s.eps_now is not None and s.eps_30d is not None and abs(s.eps_30d) >= 0.01
    drop = (s.eps_30d - s.eps_now) / abs(s.eps_30d) if known else None  # loss-makers: a deeper loss is a drop
    sized = drop is not None and drop >= f["min_drop"]
    state: State = "hit" if counted and sized else "near" if down > up or counted else "ok"
    if drop is not None:
        change = round(-drop, 3) + 0.0  # + 0.0 turns −0.0 into 0.0
        size = f"平均预测 {s.eps_30d:.2f} → {s.eps_now:.2f}（{change:+.1%}）"
    else:
        size = "缺少平均预测数据，无法判断下调幅度"
    return state, (
        f"截至 {s.date}，近 30 天分析师对下一财年盈利预测上调 {up} 次、下调 {down} 次，{size}"
        f"（红线：下调达到上调的 {f['ratio']:g} 倍且至少 3 次，且平均预测下降至少 {f['min_drop']:.0%}）。"
    )


def _yi(v: float) -> str:
    return f"{v / 1e8:,.0f} 亿美元"


def _stablecoin_supply(f: dict, x: Inputs) -> tuple[State, str]:
    coin, floor, days = f["coin"], f["min"], f["days"]
    series = x.supply.get(coin)
    if series is None or series.empty:
        return "unknown", f"尚未获取 {coin} 流通量数据：更新价格后会自动获取。"
    latest, now = series.index[-1], float(series.iloc[-1])
    window = series[series.index > latest - timedelta(days=days)]
    full = series.index[0] <= latest - timedelta(days=days - 1)
    below = bool((window < floor).all())
    state: State = "hit" if below and full else "near" if now < 1.1 * floor else "ok"
    msg = (
        f"截至 {latest}，{coin} 流通量 {_yi(now)}，过去 {days} 天最低 {_yi(float(window.min()))}"
        f"（红线：连续 {days} 天低于 {_yi(floor)}）。数据来自稳定币统计网站，与发行方公布的数字可能相差约 1%。"
    )
    age = (x.today - latest).days
    if age > 7:
        msg += f"数据已 {age} 天没有更新。"
    return state, msg


CHECKS = {
    "price_above_value": _price_above_value,
    "hot_momentum": _hot_momentum,
    "share_growth": _share_growth,
    "revenue_growth": _revenue_growth,
    "cash_runway": _cash_runway,
    "insider_selling": _insider_selling,
    "crowd_optimism": _crowd_optimism,
    "estimate_cuts": _estimate_cuts,
    "stablecoin_supply": _stablecoin_supply,
}


def is_new(d: LeadDoc, status: LineStatus | None) -> bool:
    """Published or first fetched after the line's last check (every lead when never checked)."""
    if status is None:
        return True
    return d.date > status.checked or (d.found is not None and d.found > status.checked)


def check_line(line: RedLine, x: Inputs) -> LineResult:
    if line.check_type is None:
        s = line.status
        stored = x.leads.get(line.text, [])
        fresh = [d for d in stored if is_new(d, s)]
        leads = (*fresh, *(d for d in stored if not is_new(d, s)))  # new ones first, each part newest first
        new = len(fresh)
        tail = f"有 {new} 条新线索。" if new else ""
        if s is None:
            return LineResult(line.text, "unknown", "尚未核查。" + tail, True, True, leads, new)
        due = (x.latest_filing is not None and x.latest_filing > s.checked) or new > 0
        message = f"{s.checked} 核查：{s.note}" + (("；" if s.note else "") + tail if tail else "")
        return LineResult(line.text, s.state, message, True, due, leads, new)
    state, message = CHECKS[line.check_type](line.fields, x)
    return LineResult(line.text, state, message, False, False)


def new_lead_count(results: list[LineResult]) -> int:
    return sum(r.new_leads for r in results)


def summary(results: list[LineResult]) -> str:
    """Worst icon and crossed/total, e.g. "🔴 1/3"; "—" without lines."""
    if not results:
        return "—"
    worst = min(results, key=lambda r: _WORST.index(r.state)).state
    hits = sum(r.state == "hit" for r in results)
    return f"{ICONS[worst]} {hits}/{len(results)}"
