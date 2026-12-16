"""holdings.csv: what is held now (one row per stock, plus cash), and its value on a day. Pure functions.

The file is a snapshot, not a trade log: shares and average cost come straight from the broker (fees included).
Cash is a row with ticker CASH and the amount in `shares` ($1 a share).
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field, replace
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
    # one per file row, before merging (splits apply per row)
    rows: list[Holding] = field(default_factory=list)
    # newest `updated` in the file, cash row included: when it was last brought up to date
    updated: date | None = None


def _merge(rows: list[Holding]) -> list[Holding]:
    """The same stock in several accounts → one holding: shares summed, average cost weighted by shares."""
    merged: dict[str, Holding] = {}
    for h in rows:
        old = merged.get(h.ticker)
        if old is not None:
            total = old.shares + h.shares
            h = Holding(
                h.ticker,
                total,
                (old.shares * old.avg_cost + h.shares * h.avg_cost) / total,
                old.sector or h.sector,
                old.accounts + tuple(a for a in h.accounts if a not in old.accounts),
                max((d for d in (old.updated, h.updated) if d), default=None),
                "; ".join(n for n in (old.note, h.note) if n),
            )
        merged[h.ticker] = h
    return list(merged.values())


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
    """Rows → merged holdings and total cash. Raises LedgerError naming the data row. A row with 0 shares
    (sold out) is skipped."""
    rows: list[Holding] = []
    cash = 0.0
    newest: date | None = None
    for row, rec in _records(path, REQUIRED):
        ticker = _cell(rec, "ticker").upper()
        if not ticker:
            raise LedgerError(row, "ticker is required")
        account = _cell(rec, "account")
        updated = _date(_cell(rec, "updated"), row)
        if updated and (newest is None or updated > newest):
            newest = updated
        if ticker == CASH:
            cash += _number(rec, "shares", row, required=True, positive=False)
            continue
        shares = _number(rec, "shares", row, required=True, positive=False)
        if shares == 0:
            continue
        cost = _number(rec, "avg_cost", row, required=True, positive=True)
        rows.append(
            Holding(
                ticker,
                shares,
                cost,
                _cell(rec, "sector"),
                (account,),
                updated,
                _cell(rec, "note"),
            )
        )
    return Book(_merge(rows), cash, rows, newest)


def adjust_holdings_for_splits(book: Book, splits: list[Split]) -> Book:
    """Apply splits after each row's `updated` date (earlier ones are already in the broker's numbers), per file
    row before merging, so two accounts updated on different sides of a split are each put on today's basis."""
    out = []
    for h in book.rows or book.holdings:
        ratio = 1.0
        if h.updated is not None:
            for s in splits:
                if s.ticker == h.ticker and s.date > h.updated:
                    ratio *= s.ratio
        out.append(h if ratio == 1.0 else replace(h, shares=h.shares * ratio, avg_cost=h.avg_cost / ratio))
    return Book(_merge(out), book.cash, out, book.updated)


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
