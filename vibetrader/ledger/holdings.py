"""holdings.csv: what is held now (one row per stock, plus cash), and its value on a day. Pure functions.

The file is a snapshot, not a trade log: shares and average cost come straight from the broker (fees included).
Cash is a row with ticker CASH and the amount in `shares` ($1 a share).
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

import pandas as pd

from vibetrader.analysis.snapshot import close_on_or_before, market_days
from vibetrader.importers.manual_csv import _cell, _number, _records
from vibetrader.models import Holding, LedgerError, Split

CASH = "CASH"
REQUIRED = ("ticker", "shares", "avg_cost")
POSITION_COLUMNS = [
    "ticker",
    "sector",
    "shares",
    "avg_cost",
    "close",
    "price_date",
    "stale",
    "market_value",
    "unrealized_pnl",
    "unrealized_pct",
    "prev_close",
    "day_change_pct",
    "day_pnl",
    "weight",
]
_NAN = float("nan")


@dataclass(frozen=True)
class Book:
    holdings: list[Holding]  # merged by ticker, in file order of first appearance
    cash: float


def _date(raw: str, row: int) -> date | None:
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise LedgerError(row, f"updated must be YYYY-MM-DD or M/D/YYYY: {raw!r}")


def read_holdings(path: Path) -> Book:
    """Rows → merged holdings and total cash. Raises LedgerError naming the data row."""
    merged: dict[str, Holding] = {}
    cash = 0.0
    for row, rec in _records(path, REQUIRED):
        ticker = _cell(rec, "ticker").upper()
        if not ticker:
            raise LedgerError(row, "ticker is required")
        account = _cell(rec, "account")
        if ticker == CASH:
            cash += _number(rec, "shares", row, required=True, positive=False)
            continue
        shares = _number(rec, "shares", row, required=True, positive=True)
        cost = _number(rec, "avg_cost", row, required=True, positive=True)
        h = Holding(
            ticker,
            shares,
            cost,
            _cell(rec, "sector"),
            (account,),
            _date(_cell(rec, "updated"), row),
            _cell(rec, "note"),
        )
        if ticker in merged:  # the same stock in another account
            old = merged[ticker]
            total = old.shares + shares
            h = Holding(
                ticker,
                total,
                (old.shares * old.avg_cost + shares * cost) / total,
                old.sector or h.sector,
                old.accounts + ((account,) if account not in old.accounts else ()),
                max((d for d in (old.updated, h.updated) if d), default=None),
                "; ".join(n for n in (old.note, h.note) if n),
            )
        merged[ticker] = h
    return Book(list(merged.values()), cash)


def adjust_holdings_for_splits(book: Book, splits: list[Split]) -> Book:
    """Apply splits after each row's `updated` date (earlier ones are already in the broker's numbers)."""
    out = []
    for h in book.holdings:
        ratio = 1.0
        if h.updated is not None:
            for s in splits:
                if s.ticker == h.ticker and s.date > h.updated:
                    ratio *= s.ratio
        out.append(h if ratio == 1.0 else replace(h, shares=h.shares * ratio, avg_cost=h.avg_cost / ratio))
    return Book(out, book.cash)


def positions_frame(book: Book, prices: pd.DataFrame, day: date) -> pd.DataFrame:
    """Value of each holding on `day`, and its change since the previous market close."""
    if not book.holdings:
        return pd.DataFrame(columns=POSITION_COLUMNS)
    latest, prev_day = market_days(prices, day)
    rows = []
    for h in book.holdings:
        close, pdate = close_on_or_before(prices, h.ticker, day)
        prev = close_on_or_before(prices, h.ticker, prev_day)[0] if prev_day else _NAN
        mv = h.shares * close
        cost = h.shares * h.avg_cost
        rows.append(
            {
                "ticker": h.ticker,
                "sector": h.sector,
                "shares": h.shares,
                "avg_cost": h.avg_cost,
                "close": close,
                "price_date": pdate,
                "stale": pdate is None or (latest is not None and pdate < latest),
                "market_value": mv,
                "unrealized_pnl": mv - cost,
                "unrealized_pct": (mv - cost) / cost if cost else _NAN,
                "prev_close": prev,
                "day_change_pct": close / prev - 1 if prev else _NAN,
                "day_pnl": h.shares * (close - prev),
            }
        )
    df = pd.DataFrame(rows)
    df["weight"] = df["market_value"] / (df["market_value"].sum(skipna=False) + book.cash)
    return df[POSITION_COLUMNS]


def account_value(book: Book, prices: pd.DataFrame, day: date) -> dict:
    """Total = holdings + cash; day change assumes the same holdings at the previous close (no deposits kept)."""
    df = positions_frame(book, prices, day)
    invested = float(df["market_value"].sum(skipna=False)) if not df.empty else 0.0
    change = float(df["day_pnl"].sum(skipna=False)) if not df.empty else 0.0
    total = invested + book.cash
    before = total - change
    return {
        "date": day,
        "total": total,
        "cash": book.cash,
        "invested": invested,
        "day_change": change,
        "day_change_pct": change / before if before else _NAN,
    }
