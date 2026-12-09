"""Derive positions, realized P&L and cash from the trade list (average-cost method)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date

from vibetrader.models import Action, LedgerError, Position, Split, Trade

_EPS = 1e-9


def adjust_for_splits(trades: list[Trade], splits: list[Split]) -> list[Trade]:
    """Put trades dated before a split on the post-split basis (same basis as Yahoo's close)."""
    out = []
    for tr in trades:
        for s in splits:
            if tr.ticker == s.ticker and tr.date < s.date and tr.shares is not None:
                tr = replace(tr, shares=tr.shares * s.ratio, price=tr.price / s.ratio)
        out.append(tr)
    return out


@dataclass
class _Book:
    shares: float = 0.0
    cost: float = 0.0
    realized: float = 0.0
    strategies: list[str] = field(default_factory=list)


def _books(trades: list[Trade], as_of: date) -> dict[str, _Book]:
    books: dict[str, _Book] = {}
    for tr in sorted(trades, key=lambda x: x.date):
        if tr.date > as_of or tr.ticker is None:
            continue
        b = books.setdefault(tr.ticker, _Book())
        if tr.action == Action.BUY:
            if b.shares <= _EPS:
                b.shares, b.cost, b.strategies = 0.0, 0.0, []
            b.shares += tr.shares
            b.cost += tr.shares * tr.price + tr.fees
            if tr.strategy and tr.strategy not in b.strategies:
                b.strategies.append(tr.strategy)
        elif tr.action == Action.SELL:
            if tr.shares > b.shares + _EPS:
                raise LedgerError(tr.row, f"sell of {tr.shares:g} exceeds held {b.shares:g} for {tr.ticker}")
            avg = b.cost / b.shares
            b.realized += tr.shares * (tr.price - avg) - tr.fees
            b.shares -= tr.shares
            b.cost -= tr.shares * avg
            if b.shares <= _EPS:
                b.shares, b.cost = 0.0, 0.0
    return books


def positions_as_of(trades: list[Trade], as_of: date) -> dict[str, Position]:
    return {
        t: Position(t, b.shares, b.cost / b.shares, b.realized, tuple(b.strategies))
        for t, b in _books(trades, as_of).items()
        if b.shares > _EPS
    }


def realized_pnl_as_of(trades: list[Trade], as_of: date) -> dict[str, float]:
    return {t: b.realized for t, b in _books(trades, as_of).items()}


def cash_delta(tr: Trade) -> float:
    """Cash effect of one trade row (negative for a buy)."""
    match tr.action:
        case Action.DEPOSIT:
            return tr.amount
        case Action.WITHDRAW:
            return -tr.amount
        case Action.BUY:
            return -(tr.shares * tr.price + tr.fees)
        case Action.SELL:
            return tr.shares * tr.price - tr.fees


def cash_as_of(trades: list[Trade], as_of: date) -> float:
    return sum(cash_delta(tr) for tr in trades if tr.date <= as_of)


def net_cash_flow_on(trades: list[Trade], day: date) -> float:
    return sum(cash_delta(tr) for tr in trades if tr.date == day and tr.ticker is None)
