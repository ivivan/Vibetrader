"""Move attribution (异动归因): was a sharp daily move the market's or the company's own, and what is on record.

Pure functions over stored frames (prices, earnings, filings, insider trades). End-of-day data only: a move on day D
is compared with QQQ over the same two closes, allowing for how strongly the stock usually follows QQQ (beta). Causes
are only events in the move's window (after the previous market close, up to D's close); nothing is guessed.
Design: docs/superpowers/specs/2026-12-17-moves-and-flip-design.md
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pandas as pd

from vibetrader.analysis.technicals import add_technicals

SHARP_MIN = 0.03  # a sharp move is at least 3% …
SHARP_ATR = 1.5  # … and at least 1.5 × the stock's usual daily range (ATR%)
BETA_DAYS = 250
BETA_MIN = 60
BENCHMARK = "QQQ"
OWN_DAYS = 60  # the stock's usual own (non-market) wobble: std of its own part over the last 60 days …
OWN_SD = 2.0  # … and an own part past 2 × that wobble (and past 3%) is sharp too
NOT_FOUND = "没有找到公司公告，可能是新闻或行业消息"
_OPEN, _CLOSE = time(9, 30), time(16, 0)
_NEW_YORK = ZoneInfo("America/New_York")
FILING_FORMS = {"8-K", "8-K/A", "10-Q", "10-Q/A", "10-K", "10-K/A"}
ITEMS_8K = {
    "1.01": "重大合同",
    "1.05": "网络安全事件",
    "2.01": "收购或出售完成",
    "2.02": "业绩公告",
    "2.05": "重组或裁员",
    "2.06": "资产减值",
    "3.01": "退市或不符合上市标准",
    "3.02": "未登记股票发行",
    "4.02": "财报需要重述",
    "5.02": "董事或高管变动",
    "5.07": "股东投票",
    "7.01": "公开披露",
    "8.01": "其他事项",
}


@dataclass(frozen=True)
class DayMove:
    ticker: str
    day: date
    prev_day: date
    change: float  # close(D) / close(previous market day) − 1
    market: float | None  # QQQ over the same two days; None when missing
    beta: float
    sharp: bool
    market_led: bool | None  # None when the market move is missing


def _closes(prices: pd.DataFrame, ticker: str) -> pd.Series:
    rows = prices[prices["ticker"] == ticker].dropna(subset=["close"]).sort_values("date")
    return pd.Series(rows["close"].astype(float).to_numpy(), index=list(rows["date"]))


def _beta(stock: pd.Series, market: pd.Series, prev: date) -> tuple[float, float]:
    """(beta, std of the own part over the last OWN_DAYS); (1.0, NaN) with too little history."""
    joined = pd.concat([stock[stock.index <= prev], market[market.index <= prev]], axis=1, join="inner")
    returns = joined.pct_change().dropna().tail(BETA_DAYS)
    if len(returns) < BETA_MIN:
        return 1.0, math.nan
    s, m = returns.iloc[:, 0], returns.iloc[:, 1]
    var = float(((m - m.mean()) ** 2).mean())
    beta = 1.0 if var <= 0 else float(((s - s.mean()) * (m - m.mean())).mean()) / var
    own = (s - beta * m).tail(OWN_DAYS)
    return beta, float(own.std(ddof=0))


def _atr_pct(prices: pd.DataFrame, ticker: str, prev: date) -> float:
    rows = prices[(prices["ticker"] == ticker) & (prices["date"] <= prev)].sort_values("date")
    if rows.empty:
        return math.nan
    last = add_technicals(rows).iloc[-1]
    return float(last["atr14"]) / float(last["close"]) if last["close"] else math.nan


def day_move(prices: pd.DataFrame, ticker: str, day: date) -> DayMove | None:
    """The move into `day`; None when there is no close on `day` or no earlier close."""
    stock = _closes(prices, ticker)
    if day not in stock.index:
        return None
    earlier = stock[stock.index < day]
    if earlier.empty:
        return None
    prev = earlier.index[-1]
    change = stock[day] / earlier.iloc[-1] - 1
    qqq = _closes(prices, BENCHMARK)
    market = qqq[day] / qqq[prev] - 1 if day in qqq.index and prev in qqq.index else None
    beta, own_sd = _beta(stock, qqq, prev)
    atr = _atr_pct(prices, ticker, prev)
    threshold = SHARP_MIN if math.isnan(atr) else max(SHARP_MIN, SHARP_ATR * atr)
    market = None if market is None else float(market)
    own = None if market is None else change - beta * market
    # sharp: the raw move past the stock's usual range, or its own part past twice its usual own wobble (a volatile
    # stock falling 6% on a +2% market day has an own part of about −10%)
    own_threshold = threshold if math.isnan(own_sd) else max(SHARP_MIN, OWN_SD * own_sd)
    sharp = abs(change) >= threshold - 1e-12 or (own is not None and abs(own) >= own_threshold - 1e-12)
    led = None if own is None else bool(abs(own) < abs(change) / 2)
    return DayMove(ticker, day, prev, float(change), market, float(beta), bool(sharp), led)


def filing_name(form: str, items: str | None) -> str:
    """Chinese name of a filing: 季报, 年报（修订）, 8-K：业绩公告；董事或高管变动 …"""
    base, amended = form.removesuffix("/A"), form.endswith("/A")
    tail = "（修订）" if amended else ""
    if base == "10-Q":
        return f"季报{tail}"
    if base == "10-K":
        return f"年报{tail}"
    codes = [i.strip() for i in str(items or "").split(",") if i.strip() and i.strip() != "9.01"]
    if base == "8-K" and codes:
        return f"8-K{tail}：" + "；".join(ITEMS_8K.get(c, f"项目 {c}") for c in codes)
    return f"{base}{tail}"


def _local(when: datetime) -> datetime:
    """New York wall-clock time without a zone: stored times may carry one, the market hours are local."""
    when = pd.Timestamp(when).to_pydatetime()
    return when.astimezone(_NEW_YORK).replace(tzinfo=None) if when.tzinfo else when


def _as_date(v) -> date:
    return v if isinstance(v, date) and not isinstance(v, datetime) else pd.Timestamp(v).date()


def move_causes(
    prev_day: date, day: date, earnings: pd.DataFrame, filings: pd.DataFrame, insider: pd.DataFrame | None
) -> list[str]:
    """What the record shows between the previous market close and `day`'s close, in plain Chinese."""
    out: list[str] = []
    start, end = datetime.combine(prev_day, _CLOSE), datetime.combine(day, _CLOSE)
    whens = (
        [] if earnings.empty else [_local(w) for w in earnings["when"] if w is not None and not pd.isna(w)]
    )
    for when in sorted(whens):
        if when.time() == time(0, 0):  # time not announced
            if prev_day <= when.date() <= day:
                out.append("财报（时间未公布，可能相关）")
        elif start <= when < end:
            if when.date() == prev_day:
                out.append("盘后发布财报")
            elif when.time() < _OPEN:
                out.append("盘前发布财报")
            else:
                out.append("盘中发布财报")
    if not filings.empty:
        rows = filings[filings["form"].isin(FILING_FORMS)].copy()
        rows["filed_day"] = [_as_date(v) for v in rows["filed"]]
        for r in rows.sort_values("filed_day").itertuples():
            if prev_day <= r.filed_day <= day:
                out.append(filing_name(r.form, None if pd.isna(r.items) else r.items))
    if insider is not None and not insider.empty:
        sales = [
            r
            for r in insider.itertuples()
            if r.code == "S" and r.planned is not True and prev_day <= _as_date(r.filed) <= day
        ]
        amount = sum(r.shares * r.price for r in sales if not pd.isna(r.price))
        if sales and amount > 0:
            out.append(f"内部人士卖出约 {round(amount / 1e4):,} 万美元")
    return out


def describe(m: DayMove, causes: list[str]) -> str:
    """One line, e.g. "-8.2%（大盘 -1.0%）：个股原因为主 — 盘后发布财报"."""
    if m.market is None:
        head = f"{m.change:+.1%}：大盘数据缺失"
    elif m.market_led:
        head = f"{m.change:+.1%}（大盘 {m.market:+.1%}，平时约 {m.beta:.1f} 倍）：主要跟随大盘"
    else:
        own = m.change - m.beta * m.market  # e.g. up 5% on a +7% day for a stock that usually moves 2×: −9%
        head = f"{m.change:+.1%}（大盘 {m.market:+.1%}）：个股原因为主（个股部分约 {own:+.1%}）"
    if causes:
        return f"{head} — {'；'.join(causes)}"
    return head if m.market_led else f"{head} — {NOT_FOUND}"
