"""Account and position snapshots from (split-adjusted) trades and stored prices. Pure functions."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import pandas as pd

from vibetrader.ledger.positions import cash_as_of, cash_delta, net_cash_flow_on, positions_as_of
from vibetrader.models import Trade

_NAN = float("nan")

POSITION_COLUMNS = [
    "ticker",
    "shares",
    "avg_cost",
    "close",
    "price_date",
    "stale",
    "market_value",
    "weight",
    "unrealized_pnl",
    "unrealized_pct",
    "realized_pnl",
    "prev_close",
    "day_change_pct",
    "day_pnl",
    "strategies",
]
HISTORY_COLUMNS = [
    "date",
    "cash",
    "market_value",
    "total",
    "net_cash_flow",
    "day_change",
    "day_change_pct",
    "missing",
]


def _series(prices: pd.DataFrame, ticker: str) -> pd.Series:
    s = prices.loc[prices["ticker"] == ticker, ["date", "close"]].dropna()
    return pd.Series(s["close"].to_numpy(), index=list(s["date"])).sort_index()


def _on_or_before(s: pd.Series, day: date) -> tuple[float, date | None, float]:
    """(close, its date, previous close) for the last close on or before `day`."""
    idx = s.index.searchsorted(day, side="right") - 1 if len(s) else -1
    if idx < 0:
        return _NAN, None, _NAN
    prev = float(s.iloc[idx - 1]) if idx >= 1 else _NAN
    return float(s.iloc[idx]), s.index[idx], prev


def close_on_or_before(prices: pd.DataFrame, ticker: str, day: date) -> tuple[float, date | None]:
    c, d, _ = _on_or_before(_series(prices, ticker), day)
    return c, d


def account_history(trades: list[Trade], prices: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    days = {d for d in prices["date"] if start <= d <= end} | {
        t.date for t in trades if start <= t.date <= end
    }
    cache: dict[str, pd.Series] = {}
    rows, prev_total = [], _NAN
    for day in sorted(days):
        cash = cash_as_of(trades, day)
        mv, missing = 0.0, []
        for tk, pos in positions_as_of(trades, day).items():
            s = cache.setdefault(tk, _series(prices, tk))
            c, _, _ = _on_or_before(s, day)
            if pd.isna(c):
                missing.append(tk)
            else:
                mv += pos.shares * c
        if missing:
            mv = total = _NAN
        else:
            total = cash + mv
        flow = net_cash_flow_on(trades, day)
        change = total - prev_total - flow
        pct = change / prev_total if prev_total else _NAN
        rows.append([day, cash, mv, total, flow, change, pct, ",".join(sorted(missing))])
        prev_total = total
    return pd.DataFrame(rows, columns=HISTORY_COLUMNS)


def market_days(prices: pd.DataFrame, as_of: date) -> tuple[date | None, date | None]:
    """(latest market day <= as_of, the market day before it), from all stored price dates."""
    days = sorted({d for d in prices["date"] if d <= as_of})
    return (days[-1] if days else None), (days[-2] if len(days) >= 2 else None)


def _window(trades: list[Trade], prev: date | None, as_of: date) -> list[Trade]:
    return [t for t in trades if (prev is None or t.date > prev) and t.date <= as_of]


def day_pnl(trades: list[Trade], prices: pd.DataFrame, as_of: date) -> dict[str, float]:
    """P&L per ticker since the previous market close, counting trades made in between.

    value now - value at previous close - net cash put into the ticker since then. Sums to the
    account's day change (which excludes deposits/withdrawals).
    """
    _, prev = market_days(prices, as_of)
    now = positions_as_of(trades, as_of)
    before = positions_as_of(trades, prev) if prev else {}
    window = _window(trades, prev, as_of)
    out = {}
    for tk in sorted(set(now) | set(before) | {t.ticker for t in window if t.ticker}):
        s = _series(prices, tk)
        v1 = now[tk].shares * _on_or_before(s, as_of)[0] if tk in now else 0.0
        v0 = before[tk].shares * _on_or_before(s, prev)[0] if tk in before else 0.0
        flow = sum(-cash_delta(t) for t in window if t.ticker == tk)
        out[tk] = v1 - v0 - flow
    return out


def account_on(trades: list[Trade], prices: pd.DataFrame, as_of: date) -> dict:
    """Account snapshot for one day, with change since the previous market close."""
    _, prev = market_days(prices, as_of)
    hist = account_history(trades, prices, prev or as_of, as_of).set_index("date")
    if as_of not in hist.index:
        hist = account_history(trades, prices, as_of, as_of).set_index("date")
    row = hist.loc[as_of]
    flow = sum(cash_delta(t) for t in _window(trades, prev, as_of) if t.ticker is None)
    prev_total = hist.loc[prev, "total"] if prev in hist.index else _NAN
    change = row["total"] - prev_total - flow
    return {
        "date": as_of,
        "cash": row["cash"],
        "market_value": row["market_value"],
        "total": row["total"],
        "net_cash_flow": flow,
        "day_change": change,
        "day_change_pct": change / prev_total if prev_total else _NAN,
        "missing": row["missing"],
    }


def positions_table(trades: list[Trade], prices: pd.DataFrame, as_of: date) -> pd.DataFrame:
    positions = positions_as_of(trades, as_of)
    if not positions:
        return pd.DataFrame(columns=POSITION_COLUMNS)
    latest, prev_day = market_days(prices, as_of)
    pnl = day_pnl(trades, prices, as_of)
    rows = []
    for tk, p in sorted(positions.items()):
        s = _series(prices, tk)
        close, pdate, _ = _on_or_before(s, as_of)
        prev = _on_or_before(s, prev_day)[0] if prev_day else _NAN
        mv = p.shares * close
        cost = p.shares * p.avg_cost
        rows.append(
            {
                "ticker": tk,
                "shares": p.shares,
                "avg_cost": p.avg_cost,
                "close": close,
                "price_date": pdate,
                "stale": pdate is None or (latest is not None and pdate < latest),
                "market_value": mv,
                "unrealized_pnl": mv - cost,
                "unrealized_pct": (mv - cost) / cost if cost else _NAN,
                "realized_pnl": p.realized_pnl,
                "prev_close": prev,
                "day_change_pct": close / prev - 1 if prev else _NAN,
                "day_pnl": pnl[tk],
                "strategies": ", ".join(p.strategies),
            }
        )
    df = pd.DataFrame(rows)
    total = df["market_value"].sum(skipna=False) + cash_as_of(trades, as_of)
    df["weight"] = df["market_value"] / total
    return df[POSITION_COLUMNS]


def benchmark_changes(prices: pd.DataFrame, tickers: Sequence[str], day: date) -> dict[str, float]:
    out = {}
    for tk in tickers:
        c, _, prev = _on_or_before(_series(prices, tk), day)
        out[tk] = c / prev - 1 if prev and not pd.isna(prev) else _NAN
    return out
