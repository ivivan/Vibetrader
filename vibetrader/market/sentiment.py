"""Crowd sentiment (Yahoo: analyst targets, estimate revisions, short interest) and stablecoin supply (DefiLlama).

Design: docs/superpowers/specs/2026-12-17-sentiment-and-supply-checks-design.md. Only ticker symbols go to Yahoo and
only a coin symbol / id goes to DefiLlama. Parsing is pure and tested; the providers hold the network calls.
"""

from __future__ import annotations

import json
import math
import urllib.request
from datetime import UTC, date, datetime
from typing import Protocol

import pandas as pd

from vibetrader.models import Sentiment

LLAMA_LIST_URL = "https://stablecoins.llama.fi/stablecoins?includePrices=false"
LLAMA_COIN_URL = "https://stablecoins.llama.fi/stablecoin/{id}"


def _num(v: object) -> float | None:
    try:
        x = float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _epoch_day(v: object) -> date | None:
    x = _num(v)
    return None if x is None else datetime.fromtimestamp(x, UTC).date()


def parse_yahoo(
    ticker: str,
    day: date,
    targets: dict | None,
    info: dict | None,
    revisions: pd.DataFrame | None,
    trend: pd.DataFrame | None = None,
) -> Sentiment:
    """One day's snapshot. Missing pieces stay None; next fiscal year (+1y) revisions and average EPS estimate
    (today and 30 days ago)."""
    targets, info = targets or {}, info or {}
    up = down = eps_now = eps_30d = None
    if revisions is not None and not revisions.empty and "+1y" in revisions.index:
        row = revisions.loc["+1y"]
        up, down = _num(row.get("upLast30days")), _num(row.get("downLast30days"))
    if trend is not None and not trend.empty and "+1y" in trend.index:
        row = trend.loc["+1y"]
        eps_now, eps_30d = _num(row.get("current")), _num(row.get("30daysAgo"))
    analysts = _num(info.get("numberOfAnalystOpinions"))
    return Sentiment(
        ticker=ticker.upper(),
        date=day,
        target_mean=_num(targets.get("mean")),
        target_high=_num(targets.get("high")),
        target_low=_num(targets.get("low")),
        analysts=None if analysts is None else int(analysts),
        short_pct=_num(info.get("shortPercentOfFloat")),
        short_date=_epoch_day(info.get("dateShortInterest")),
        revisions_up=None if up is None else int(up),
        revisions_down=None if down is None else int(down),
        eps_now=eps_now,
        eps_30d=eps_30d,
    )


def llama_id(listing: dict, symbol: str) -> str | None:
    """DefiLlama's id for a stablecoin symbol (the largest one when several share it)."""
    matches = [
        a for a in listing.get("peggedAssets", []) if str(a.get("symbol", "")).upper() == symbol.upper()
    ]
    if not matches:
        return None
    best = max(matches, key=lambda a: _num((a.get("circulating") or {}).get("peggedUSD")) or 0.0)
    return str(best["id"])


def parse_llama_history(doc: dict) -> list[tuple[date, float]]:
    out = []
    for p in doc.get("tokens", []):
        day, value = _epoch_day(p.get("date")), _num((p.get("circulating") or {}).get("peggedUSD"))
        if day is not None and value is not None:
            out.append((day, value))
    return out


class SentimentProvider(Protocol):
    def snapshot(self, ticker: str, day: date) -> Sentiment: ...


class SupplyProvider(Protocol):
    def history(self, coin: str) -> list[tuple[date, float]]: ...


class YahooSentiment:
    def snapshot(self, ticker: str, day: date) -> Sentiment:
        import yfinance as yf

        t = yf.Ticker(ticker)
        return parse_yahoo(ticker, day, t.analyst_price_targets, t.info, t.eps_revisions, t.eps_trend)


class LlamaSupply:
    def _get(self, url: str) -> dict:
        req = urllib.request.Request(url, headers={"User-Agent": "Vibetrader personal research"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())

    def history(self, coin: str) -> list[tuple[date, float]]:
        cid = llama_id(self._get(LLAMA_LIST_URL), coin)
        if cid is None:
            raise LookupError(f"DefiLlama has no stablecoin {coin}")
        return parse_llama_history(self._get(LLAMA_COIN_URL.format(id=cid)))


class FakeSentiment:
    """In-memory sentiment provider for tests."""

    def __init__(self, snapshots: dict[str, Sentiment] | None = None, fail: set[str] = frozenset()):
        self._snapshots = snapshots or {}
        self.fail = set(fail)
        self.calls = 0

    def snapshot(self, ticker: str, day: date) -> Sentiment:
        self.calls += 1
        if ticker in self.fail:
            raise RuntimeError(f"sentiment failed for {ticker}")
        s = self._snapshots.get(ticker)
        return s if s is not None else parse_yahoo(ticker, day, None, None, None)


class FakeSupply:
    def __init__(
        self, series: dict[str, list[tuple[date, float]]] | None = None, fail: set[str] = frozenset()
    ):
        self._series = series or {}
        self.fail = set(fail)

    def history(self, coin: str) -> list[tuple[date, float]]:
        if coin in self.fail:
            raise RuntimeError(f"supply failed for {coin}")
        return list(self._series.get(coin, []))
