"""Reads the hand-filled trades.csv and watchlist.csv."""

from __future__ import annotations

import csv
import datetime
import io
from pathlib import Path

from vibetrader.models import Action, LedgerError, Trade

_TRADE_ACTIONS = {Action.BUY, Action.SELL}


def _cell(rec: dict, key: str) -> str:
    return (rec.get(key) or "").strip()


def _number(rec: dict, key: str, row: int, *, required: bool, positive: bool) -> float | None:
    raw = _cell(rec, key)
    if not raw:
        if required:
            raise LedgerError(row, f"{key} is required")
        return None
    try:
        value = float(raw.replace("$", "").replace(",", ""))  # Excel-style "$1,234.50"
    except ValueError:
        raise LedgerError(row, f"{key} is not a number: {raw!r}") from None
    if positive and value <= 0:
        raise LedgerError(row, f"{key} must be positive: {raw!r}")
    if not positive and value < 0:
        raise LedgerError(row, f"{key} must not be negative: {raw!r}")
    return value


def _parse_row(rec: dict, row: int) -> Trade:
    raw_date = _cell(rec, "date")
    try:
        day = datetime.date.fromisoformat(raw_date)
    except ValueError:
        raise LedgerError(row, f"date must be YYYY-MM-DD: {raw_date!r}") from None

    raw_action = _cell(rec, "action").upper()
    try:
        action = Action(raw_action)
    except ValueError:
        raise LedgerError(row, f"unknown action {raw_action!r}") from None

    fees = _number(rec, "fees", row, required=False, positive=False) or 0.0
    common = {
        "fees": fees,
        "strategy": _cell(rec, "strategy"),
        "account": _cell(rec, "account"),
        "note": _cell(rec, "note"),
        "row": row,
    }
    if action in _TRADE_ACTIONS:
        ticker = _cell(rec, "ticker").upper()
        if not ticker:
            raise LedgerError(row, "ticker is required")
        shares = _number(rec, "shares", row, required=True, positive=True)
        price = _number(rec, "price", row, required=True, positive=True)
        return Trade(day, action, ticker, shares, price, None, **common)
    amount = _number(rec, "amount", row, required=True, positive=True)
    return Trade(day, action, None, None, None, amount, **common)


def _records(path: Path, required: tuple[str, ...]) -> list[tuple[int, dict]]:
    """(data row number, record) with lower-cased, trimmed headers; fully blank rows skipped.

    Accepts UTF-8 (with or without BOM) and Excel's Windows-1252 "CSV" encoding.
    """
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    reader.fieldnames = [(h or "").strip().lower() for h in reader.fieldnames or []]
    missing = [c for c in required if c not in reader.fieldnames]
    if missing:
        raise LedgerError(None, f"{Path(path).name} is missing column(s): {', '.join(missing)}")
    return [
        (i, rec)
        for i, rec in enumerate(reader, start=1)
        if any((v or "").strip() for v in rec.values() if isinstance(v, str))
    ]


class ManualCsvImporter:
    name = "manual"

    def read(self, path: Path) -> list[Trade]:
        trades = [_parse_row(rec, i) for i, rec in _records(path, ("date", "action"))]
        return sorted(trades, key=lambda t: t.date)  # stable: ties keep file order


def load_watchlist(path: Path) -> list[str]:
    if not path.exists():
        return []
    out: list[str] = []
    for _, rec in _records(path, ("ticker",)):
        t = _cell(rec, "ticker").upper()
        if t and t not in out:
            out.append(t)
    return out
