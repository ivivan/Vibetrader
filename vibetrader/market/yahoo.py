"""Yahoo Finance via yfinance (unofficial, free). Close prices are split-adjusted, not dividend-adjusted."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import yfinance as yf

from vibetrader.models import Split


class YahooProvider:
    def daily_bars(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        hist = yf.Ticker(ticker).history(
            start=start, end=end + timedelta(days=1), interval="1d", auto_adjust=False, actions=False
        )
        if hist.empty:  # weekend/holiday/pre-market ranges are legitimately empty; the caller decides
            return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
        df = hist.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
        df.insert(0, "date", [ts.date() for ts in hist.index])
        return df.reset_index(drop=True)

    def splits(self, ticker: str) -> list[Split]:
        s = yf.Ticker(ticker).splits
        return [Split(ticker, ts.date(), float(r)) for ts, r in s.items() if r and r != 1]
