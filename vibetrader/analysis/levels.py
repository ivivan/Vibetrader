"""挂单参考: reference prices for a limit order and their historical fill rates. Reference only, never a suggested price."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from vibetrader.models import OrderLevel

LOOKBACK = 250  # trading days of history behind a fill rate
MIN_SAMPLES = 60
MERGE_WITHIN = 0.003  # levels closer than 0.3% of the close become one row
MAX_LEVELS = 8
MAX_DISTANCE = 0.25  # farther prices are for the valuation to judge, not for placing an order


def fill_rate(
    bars: pd.DataFrame,
    distance: float,
    side: str,
    horizon: int,
    lookback: int = LOOKBACK,
    min_samples: int = MIN_SAMPLES,
) -> float | None:
    """Share of past days on which an order `distance` from that day's close filled within the next `horizon` days.

    Buy: the lowest low of the window ≤ close × (1 + distance). Sell: the highest high ≥ it. A window with a missing or
    non-positive bar is skipped, never counted as a fill.
    """
    close = bars["close"].to_numpy(dtype=float)
    side_px = bars["low" if side == "buy" else "high"].to_numpy(dtype=float)
    n = len(close)
    last_base = n - 1 - horizon  # the newest day that has a full window after it
    hits = samples = 0
    for i in range(max(0, last_base - lookback + 1), last_base + 1):
        window = side_px[i + 1 : i + 1 + horizon]
        if (
            not math.isfinite(close[i])
            or close[i] <= 0
            or not np.all(np.isfinite(window))
            or np.any(window <= 0)
        ):
            continue
        target = close[i] * (1 + distance)
        hit = window.min() <= target if side == "buy" else window.max() >= target
        samples += 1
        hits += int(hit)
    if samples < min_samples:
        return None
    return hits / samples


def _finite(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 0 else None


def _candidates(bars: pd.DataFrame, side: str, bands: list[tuple[str, float]]) -> list[tuple[float, str]]:
    last = bars.iloc[-1]
    close = float(last["close"])
    buy = side == "buy"
    sign = "−" if buy else "+"
    out: list[tuple[float, str]] = []
    for days in (20, 60):
        tail = bars.tail(days)
        v = tail["low"].min() if buy else tail["high"].max()
        out.append((v, f"{days} 日{'最低' if buy else '最高'}"))
    atr = _finite(last.get("atr14"))
    if atr is not None:
        for k in (1, 2):
            out.append((close - k * atr if buy else close + k * atr, f"现价 {sign} {k} 个平常日波动"))
    if len(bars) >= 20:
        out.append((bars["close"].tail(20).mean(), "20 日均线"))
    for col, label in (("sma50", "50 日均线"), ("sma200", "200 日均线")):
        if col in bars.columns:
            out.append((last[col], label))
    out += [(price, name) for name, price in bands]
    keep = []
    for price, name in out:
        p = _finite(price)
        if p is not None and (p < close if buy else p > close) and abs(p / close - 1) <= MAX_DISTANCE:
            keep.append((p, name))
    return keep


def order_levels(bars: pd.DataFrame, side: str, bands: list[tuple[str, float]]) -> list[OrderLevel]:
    """Reference prices on the right side of the latest close (buy: below, sell: above), within 25%, nearest first,
    merged, at most 8."""
    if bars.empty:
        return []
    close = float(bars["close"].iloc[-1])
    cands = sorted(_candidates(bars, side, bands), key=lambda c: abs(c[0] - close))
    groups: list[tuple[float, list[str]]] = []
    for price, name in cands:
        if groups and abs(price - groups[-1][0]) / close < MERGE_WITHIN:
            if name not in groups[-1][1]:
                groups[-1][1].append(name)
            continue
        groups.append((price, [name]))
    out = []
    for price, names in groups[:MAX_LEVELS]:
        d = price / close - 1
        out.append(
            OrderLevel(
                round(price, 2), tuple(names), d, fill_rate(bars, d, side, 1), fill_rate(bars, d, side, 5)
            )
        )
    return out
