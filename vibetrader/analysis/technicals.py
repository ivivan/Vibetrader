"""Technical indicators from stored daily OHLCV. Pure pandas; standard textbook definitions."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _wilder(values: pd.Series, n: int) -> pd.Series:
    """Wilder smoothing seeded with the simple average of the first n values (NaN before that)."""
    out = pd.Series(np.nan, index=values.index, dtype=float)
    v = values.to_numpy(dtype=float)
    valid = np.flatnonzero(~np.isnan(v))
    if len(valid) < n:
        return out
    start = valid[0]
    avg = v[start : start + n].mean()
    out.iloc[start + n - 1] = avg
    for i in range(start + n, len(v)):
        avg = (avg * (n - 1) + v[i]) / n
        out.iloc[i] = avg
    return out


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.diff()
    gain = _wilder(delta.clip(lower=0), n)
    loss = _wilder((-delta).clip(lower=0), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = 100 - 100 / (1 + gain / loss)
    r[(loss == 0) & (gain > 0)] = 100.0
    r[(loss == 0) & (gain == 0)] = np.nan  # no movement at all: undefined
    return r


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    ema_fast = close.ewm(span=fast, adjust=False, min_periods=slow).mean()
    ema_slow = close.ewm(span=slow, adjust=False, min_periods=slow).mean()
    line = ema_fast - ema_slow
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return pd.DataFrame({"macd": line, "macd_signal": sig, "macd_hist": line - sig})


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    mid = close.rolling(n).mean()
    std = close.rolling(n).std(ddof=0)
    return pd.DataFrame({"bb_mid": mid, "bb_upper": mid + k * std, "bb_lower": mid - k * std})


def atr(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14) -> pd.Series:
    prev = close.shift()
    # first bar has no previous close: its true range is high - low (NaNs are skipped by max)
    tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
    return _wilder(tr, n)


def add_technicals(bars: pd.DataFrame) -> pd.DataFrame:
    """Add indicator columns to one ticker's date-sorted bars (store format)."""
    # rows without a close (an occasional empty Yahoo row) would poison Wilder's running averages forever
    out = bars.dropna(subset=["close"]).reset_index(drop=True).copy()
    c = out["close"].astype(float)
    out["sma50"] = c.rolling(50).mean()
    out["sma200"] = c.rolling(200).mean()
    out = pd.concat([out, bollinger(c), macd(c)], axis=1)
    out["rsi14"] = rsi(c)
    out["atr14"] = atr(out["high"].astype(float), out["low"].astype(float), c)
    out["vol_avg20"] = out["volume"].astype(float).rolling(20).mean()
    return out


def _flag(a: float, b: float) -> bool | None:
    return None if (a is None or b is None or math.isnan(a) or math.isnan(b)) else bool(a > b)


def latest_signals(t: pd.DataFrame) -> dict:
    nan = float("nan")
    if t.empty:
        return {
            "rsi14": nan,
            "above_sma50": None,
            "above_sma200": None,
            "macd_above_signal": None,
            "atr_pct": nan,
            "volume_ratio": nan,
        }
    last = t.iloc[-1]
    close = float(last["close"])
    return {
        "rsi14": float(last["rsi14"]),
        "above_sma50": _flag(close, last["sma50"]),
        "above_sma200": _flag(close, last["sma200"]),
        "macd_above_signal": _flag(last["macd"], last["macd_signal"]),
        "atr_pct": float(last["atr14"]) / close if close else nan,
        "volume_ratio": float(last["volume"]) / last["vol_avg20"] if last["vol_avg20"] else nan,
    }
