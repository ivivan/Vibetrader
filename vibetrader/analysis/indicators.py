from __future__ import annotations

import math

import pandas as pd

_NAN = float("nan")


def indicators(closes: pd.Series) -> dict[str, float]:
    """Simple context for the last close. `closes` is indexed by date, ascending."""
    c = closes.dropna()
    if c.empty:
        return dict.fromkeys(
            ("sma50", "sma200", "high_52w", "low_52w", "pct_from_high", "pct_from_low"), _NAN
        )
    last = c.iloc[-1]
    window = c.iloc[-252:]
    high, low = window.max(), window.min()
    return {
        "sma50": c.iloc[-50:].mean() if len(c) >= 50 else _NAN,
        "sma200": c.iloc[-200:].mean() if len(c) >= 200 else _NAN,
        "high_52w": float(high),
        "low_52w": float(low),
        "pct_from_high": last / high - 1 if high else _NAN,
        "pct_from_low": last / low - 1 if low and not math.isnan(low) else _NAN,
    }
