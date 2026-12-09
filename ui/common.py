"""Shared page helpers. Pages talk to vibetrader only through Service."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import TypeVar

import streamlit as st

from vibetrader.config import Settings
from vibetrader.models import LedgerError
from vibetrader.services import Service

T = TypeVar("T")

MONEY = st.column_config.NumberColumn(format="dollar")
PCT = st.column_config.NumberColumn(format="percent")
NUM = st.column_config.NumberColumn(format="%.2f")

# technical signal columns shared by the holdings and watchlist tables
SIGNAL_CONFIG = {
    "rsi14": st.column_config.NumberColumn("RSI(14)", format="%.0f"),
    "above_sma50": st.column_config.CheckboxColumn("> 50d avg"),
    "above_sma200": st.column_config.CheckboxColumn("> 200d avg"),
    "macd_above_signal": st.column_config.CheckboxColumn("MACD > signal"),
    "atr_pct": st.column_config.NumberColumn("ATR %", format="percent"),
    "volume_ratio": st.column_config.NumberColumn("Vol / 20d avg", format="%.2fx"),
}


def get_service() -> Service:
    # Deliberately not cached: a cached instance survives Streamlit's code reload and keeps running the old
    # code after an edit. Construction is cheap (paths + CREATE TABLE IF NOT EXISTS).
    return Service(Settings.from_env())


def guard[T](fn: Callable[[], T]) -> T:
    """Run a service call; show trades.csv problems as an error instead of a traceback."""
    try:
        return fn()
    except LedgerError as e:
        st.error(f"Problem in trades.csv, {e}. Fix the file and refresh.")
        st.stop()
    except FileNotFoundError as e:
        st.error(f"Missing file: {e.filename}")
        st.stop()


def require_data(svc: Service) -> None:
    if svc.latest_day() is None:
        st.info("No price data yet. Open **Data status** and press **Update prices**.")
        st.stop()


def money(v: float | None) -> str:
    return "—" if v is None or (isinstance(v, float) and math.isnan(v)) else f"${v:,.2f}"


def pct(v: float | None) -> str:
    return "—" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:+.2%}"


FILING_CONFIG = {
    "url": st.column_config.LinkColumn("Document", display_text="open"),
    "description": st.column_config.TextColumn("What", width="large"),
    "accession": None,  # hide
}
EARNINGS_CONFIG = {
    "eps_estimate": st.column_config.NumberColumn("EPS estimate", format="%.2f"),
    "eps_reported": st.column_config.NumberColumn("EPS reported", format="%.2f"),
    "surprise_pct": st.column_config.NumberColumn("Surprise %", format="%.1f%%"),
}
NEXT_EARNINGS_CONFIG = {
    "next_earnings": st.column_config.DateColumn("Next earnings"),
    "earnings_timing": st.column_config.TextColumn("When"),
    "days_to_earnings": st.column_config.NumberColumn("Days to earnings", format="%d"),
}


def fmt(v, pattern: str, transform=None) -> str:
    """Format a possibly-missing number for a metric tile ("—" when missing)."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    return pattern.format(transform(v) if transform else v)
