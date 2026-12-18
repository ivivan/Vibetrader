"""Call review (判断复核): the app's calls from the saved focus snapshots, scored by their return relative to QQQ
(design: docs/superpowers/specs/2026-12-18-call-review-design.md).

A call is counted only on the day it appears or changes: a 建议 label that differs from the stock's previous label
(`—` days skipped), or a red line turning 🔴 (days with an unusable red-lines file skipped). Pure functions, no I/O.
"""

from __future__ import annotations

import json
import math
from bisect import bisect_left
from dataclasses import dataclass
from datetime import date

import pandas as pd

HORIZONS = (21, 63)
MIN_MATURED = 5
HELD_LABELS = ("可以加仓", "继续持有", "考虑减仓")
WATCH_LABELS = ("可以买入", "继续观察", "暂不买入")
NO_VERDICT = "—"
MATURED, NOT_YET, NO_DATA = "到期", "未到期", "无数据"


@dataclass(frozen=True)
class Call:
    date: date
    ticker: str
    kind: str  # "review" | "overheat" | "thesis_broken"
    label: str  # the 建议 label, or the red line's text


def _hits(text) -> set[tuple[str, str]] | None:
    """(group, text) of the lines that are hit; None for an unusable red-lines file."""
    if text is None or (isinstance(text, float) and math.isnan(text)):
        return None
    return {(x["group"], x["text"]) for x in json.loads(text) if x["state"] == "hit"}


def find_calls(snapshots: pd.DataFrame) -> list[Call]:
    calls: list[Call] = []
    if snapshots.empty:
        return calls
    for ticker, rows in snapshots.sort_values("date").groupby("ticker", sort=True):
        label = None
        hits: set[tuple[str, str]] | None = None  # None until the first usable red-lines day
        for r in rows.itertuples():
            if r.review != NO_VERDICT and r.review != label:
                calls.append(Call(r.date, ticker, "review", r.review))
            if r.review != NO_VERDICT:
                label = r.review
            now = _hits(r.lines)
            if now is None:
                continue
            for group, text in sorted(now - (hits or set())):
                calls.append(Call(r.date, ticker, group, text))
            hits = now
    return sorted(calls, key=lambda c: (c.date, c.ticker, c.kind, c.label))


def _closes(prices: pd.DataFrame, ticker: str) -> dict[date, float]:
    p = prices[prices["ticker"] == ticker]
    return dict(zip(p["date"], p["close"], strict=True))


def outcomes(
    calls: list[Call], prices: pd.DataFrame, benchmark: str = "QQQ", horizons: tuple[int, ...] = HORIZONS
) -> pd.DataFrame:
    """One row per call: start close, excess return per horizon (到期 only), status, and the date of a newer call of
    the same kind on the same stock inside the longest window."""
    bench = _closes(prices, benchmark)
    days = sorted(bench)
    cache: dict[str, dict[date, float]] = {}
    longest = max(horizons)
    rows = []
    for c in calls:
        own = cache.setdefault(c.ticker, _closes(prices, c.ticker))
        row = {"date": c.date, "ticker": c.ticker, "kind": c.kind, "label": c.label, "start": float("nan")}
        i = bisect_left(days, c.date)
        start_ok = i < len(days) and days[i] == c.date and c.date in own
        if start_ok:
            row["start"] = own[c.date]
        for h in horizons:
            ex, status = float("nan"), NO_DATA
            if start_ok:
                if i + h >= len(days):
                    status = NOT_YET
                elif days[i + h] in own:
                    end = days[i + h]
                    ex = (own[end] / own[c.date] - 1) - (bench[end] / bench[c.date] - 1)
                    status = MATURED
            row[f"ex_{h}"], row[f"status_{h}"] = ex, status
        window_end = days[i + longest] if start_ok and i + longest < len(days) else date.max
        newer = [
            d.date
            for d in calls
            if d.ticker == c.ticker and d.kind == c.kind and c.date < d.date <= window_end
        ]
        row["superseded"] = min(newer) if newer else None
        rows.append(row)
    columns = ["date", "ticker", "kind", "label", "start"]
    for h in horizons:
        columns += [f"ex_{h}", f"status_{h}"]
    return pd.DataFrame(rows, columns=[*columns, "superseded"])


def summarize(
    out: pd.DataFrame,
    kinds: tuple[str, ...],
    min_matured: int = MIN_MATURED,
    horizons: tuple[int, ...] = HORIZONS,
) -> pd.DataFrame:
    """One row per group: the 建议 label for "review", else the red-line kind. Averages only with enough matured
    calls; otherwise a plain note (with the first horizon's matured count)."""
    sel = out[out["kind"].isin(kinds)]
    key = "label" if kinds == ("review",) else "kind"
    order = [*HELD_LABELS, *WATCH_LABELS] if key == "label" else list(kinds)
    groups = [g for g in order if g in set(sel[key])] + sorted(set(sel[key]) - set(order))
    rows = []
    for g in groups:
        part = sel[sel[key] == g]
        row: dict = {"group": g, "calls": len(part)}
        for h in horizons:
            done = part[part[f"status_{h}"] == MATURED][f"ex_{h}"]
            enough = len(done) >= min_matured
            row[f"matured_{h}"] = len(done)
            row[f"avg_{h}"] = float(done.mean()) if enough else float("nan")
            row[f"beat_{h}"] = int((done > 0).sum())
        first = row[f"matured_{horizons[0]}"]
        row["note"] = None if first >= min_matured else f"样本太少（{first} 次），还不能下结论"
        rows.append(row)
    columns = ["group", "calls"]
    for h in horizons:
        columns += [f"matured_{h}", f"avg_{h}", f"beat_{h}"]
    return pd.DataFrame(rows, columns=[*columns, "note"])


def open_call_tickers(
    snapshots: pd.DataFrame, market_days: list[date], horizon: int = max(HORIZONS)
) -> set[str]:
    """Tickers with a call whose last horizon has not been reached yet (their prices are still needed)."""
    days = sorted(market_days)
    out = set()
    for c in find_calls(snapshots):
        i = bisect_left(days, c.date)
        if i + horizon >= len(days):
            out.add(c.ticker)
    return out
