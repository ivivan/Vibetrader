"""Price provider interface, plus an in-memory fake for tests and offline use."""

from __future__ import annotations

from datetime import date
from typing import Protocol

import pandas as pd

from vibetrader.models import Split


class PriceProvider(Protocol):
    def daily_bars(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        """Columns: date (datetime.date), open, high, low, close, volume. `end` is inclusive."""
        ...

    def splits(self, ticker: str) -> list[Split]: ...


class FakeProvider:
    def __init__(
        self,
        bars: dict[str, pd.DataFrame],
        splits: dict[str, list[Split]] | None = None,
        fail: set[str] = frozenset(),
    ):
        self.bars = bars
        self._splits = splits or {}
        self.fail = set(fail)
        self.calls: list[tuple[str, date, date]] = []

    def daily_bars(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        self.calls.append((ticker, start, end))
        if ticker in self.fail or ticker not in self.bars:
            raise RuntimeError(f"no data for {ticker}")
        df = self.bars[ticker]
        return df[(df["date"] >= start) & (df["date"] <= end)].reset_index(drop=True)

    def splits(self, ticker: str) -> list[Split]:
        if ticker in self.fail:
            raise RuntimeError(f"no data for {ticker}")
        return list(self._splits.get(ticker, []))
