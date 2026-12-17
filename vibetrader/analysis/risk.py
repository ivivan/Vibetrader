"""Risk board (风险): per-stock risk figures for single-stock hedging, and the groups that move together.

Inputs are close series indexed by date (ascending). NaN means "not enough history": never 0.
Design: docs/superpowers/specs/2026-12-17-risk-board-design.md
"""

from __future__ import annotations

import math
from datetime import date, datetime, time

import numpy as np
import pandas as pd

from vibetrader.analysis.moves import _local

SD_DAYS = 60  # typical daily move: std of the last 60 returns
MONTH_DAYS = 21  # about one month of market days (an option's life)
FIT_DAYS = 250  # beta and own share against QQQ …
FIT_MIN = 60  # … need at least this many joined returns
GROUP_DAYS = 120  # correlation window for the move-together groups
GROUP_LINK = 0.5  # own parts correlated at least this much are linked
GROUP_MIN_SHARED = 60  # a pair needs this many shared dates to be compared
EARNINGS_N = 8  # average over the last 8 earnings with a known time
_OPEN = time(9, 30)
_NAN = float("nan")


def daily_sd(closes: pd.Series) -> float:
    """Population std of the last SD_DAYS close-to-close returns; NaN with fewer."""
    r = closes.pct_change().dropna()
    if len(r) < SD_DAYS:
        return _NAN
    return float(r.tail(SD_DAYS).std(ddof=0))


def month_range(sd: float) -> float:
    """The usual one-month move: about two months in three stay inside it."""
    return sd * math.sqrt(MONTH_DAYS)


def market_fit(stock: pd.Series, market: pd.Series) -> tuple[float, float]:
    """(beta, own share = 1 − R²) over the last FIT_DAYS joined returns; NaNs with too little history or no variance."""
    returns = pd.concat([stock, market], axis=1, join="inner").pct_change()
    joined = returns[np.isfinite(returns).all(axis=1)].tail(FIT_DAYS)  # a zero close gives an infinite return
    if len(joined) < FIT_MIN:
        return _NAN, _NAN
    s, m = joined.iloc[:, 0].to_numpy(), joined.iloc[:, 1].to_numpy()
    vs, vm = s.var(), m.var()
    if vs <= 0 or vm <= 0:
        return _NAN, _NAN
    cov = float(((s - s.mean()) * (m - m.mean())).mean())
    return cov / vm, 1 - cov * cov / (vs * vm)


def earnings_reaction(closes: pd.Series, whens: list[datetime], last_day: date) -> tuple[float, int]:
    """Mean |return| on the reaction day of the last EARNINGS_N announcements with a known time, and their count.

    Before the open → that market day; during or after the session (or on a non-market day) → the next market day."""
    days = list(closes.index)
    moves: list[tuple[date, float]] = []
    for w in whens:
        if w is None or pd.isna(w):
            continue
        when = _local(w)
        if when.time() == time(0, 0):  # time not announced: the reaction day is unknown
            continue
        d = when.date()
        later = [i for i, x in enumerate(days) if (x >= d if when.time() < _OPEN else x > d)]
        if not later or later[0] == 0:
            continue
        i = later[0]
        if days[i] > last_day:
            continue
        moves.append((days[i], abs(float(closes.iloc[i] / closes.iloc[i - 1] - 1))))
    recent = sorted(set(moves))[-EARNINGS_N:]  # one report stored at two times is one reaction day
    if not recent:
        return _NAN, 0
    return sum(x for _, x in recent) / len(recent), len(recent)


def own_groups(
    closes: dict[str, pd.Series], market: pd.Series
) -> tuple[list[tuple[list[str], float]], list[str], int]:
    """Groups (≥ 2 stocks) whose own parts (return − beta × QQQ return) move together, with their all-pairs average
    correlation; tickers too short to group; and M, the number of groups counting single stocks."""
    m = market.pct_change().dropna()
    own: dict[str, pd.Series] = {}
    short: list[str] = []
    for tk in sorted(closes):
        beta, _ = market_fit(closes[tk], market)
        if math.isnan(beta):
            short.append(tk)
            continue
        r = closes[tk].pct_change().dropna()
        joined = pd.concat([r, m], axis=1, join="inner")
        own[tk] = joined.iloc[:, 0] - beta * joined.iloc[:, 1]
    frame = pd.DataFrame(own).reindex(m.index[-GROUP_DAYS:])
    names = list(own)

    corr: dict[tuple[str, str], float] = {}
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            pair = frame[[a, b]].dropna()
            if len(pair) >= GROUP_MIN_SHARED and pair[a].std() > 0 and pair[b].std() > 0:
                corr[(a, b)] = float(np.corrcoef(pair[a], pair[b])[0, 1])

    # connected components over links
    parent = {n: n for n in names}

    def root(n: str) -> str:
        while parent[n] != n:
            n = parent[n]
        return n

    for (a, b), c in corr.items():
        if c >= GROUP_LINK:
            parent[root(a)] = root(b)
    members: dict[str, list[str]] = {}
    for n in names:
        members.setdefault(root(n), []).append(n)

    groups = []
    for g in members.values():
        if len(g) < 2:
            continue
        g = sorted(g)
        pairs = [corr[(a, b)] for i, a in enumerate(g) for b in g[i + 1 :] if (a, b) in corr]
        groups.append((g, sum(pairs) / len(pairs)))
    groups.sort(key=lambda x: (-len(x[0]), x[0]))
    return groups, short, len(members) + len(short)
