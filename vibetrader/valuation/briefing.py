"""What changed since a valuation file was written: price, market, filings, earnings, reported figures.

Pure functions over the store's frames; `render_briefing` turns a `ChangesView` into Markdown for a Claude Code
session (and the owner) to work from. Local data only, no network.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

import pandas as pd

from vibetrader.config import BENCHMARKS, MARKET_SERIES, YIELD_SERIES
from vibetrader.market.events import earnings_timing
from vibetrader.models import Fact
from vibetrader.valuation.params import SCENARIOS, ValuationFile
from vibetrader.valuation.report import SCENARIO_LABELS, _money, fmt_input, net_debt_from_facts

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


def earnings_since(earnings: pd.DataFrame, since: date, today: date) -> tuple[pd.DataFrame, str | None]:
    """Earnings reported between `since` and today, and the next scheduled date as text (None if unknown)."""
    rows, upcoming = [], []
    for _, e in earnings.iterrows():
        day = e["when"].date()
        if since <= day <= today:
            rows.append(
                {
                    "日期": str(day),
                    "时间": earnings_timing(e["when"]),
                    "EPS 预期": e["eps_estimate"],
                    "EPS 实际": e["eps_reported"],
                    "意外%": e["surprise_pct"],
                }
            )
        elif day > today:
            upcoming.append(e["when"])
    nxt = min(upcoming) if upcoming else None
    text = f"{nxt.date()}（{earnings_timing(nxt)}）" if nxt is not None else None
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
