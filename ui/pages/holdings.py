import streamlit as st

from ui.common import (
    MONEY,
    NEXT_EARNINGS_CONFIG,
    NUM,
    PCT,
    SIGNAL_CONFIG,
    get_service,
    guard,
    require_data,
)
from vibetrader import charts

svc = get_service()
st.title("Holdings")
require_data(svc)

h = guard(svc.holdings)
st.caption(f"As of {svc.latest_day()}")
if h.empty:
    st.caption("No open positions.")
else:
    stale = h[h["stale"]]
    for t in stale.itertuples():
        st.warning(
            f"{t.ticker}: latest price is from {t.price_date}" if t.price_date else f"{t.ticker}: no price"
        )
    cols = [
        "ticker",
        "shares",
        "avg_cost",
        "close",
        "market_value",
        "weight",
        "unrealized_pnl",
        "unrealized_pct",
        "realized_pnl",
        "day_change_pct",
        *SIGNAL_CONFIG,
        *NEXT_EARNINGS_CONFIG,
        "pct_from_high",
        "pct_from_low",
        "strategies",
    ]
    st.dataframe(
        h[cols],
        hide_index=True,
        column_config={
            "shares": NUM,
            "avg_cost": MONEY,
            "close": MONEY,
            "market_value": MONEY,
            "weight": PCT,
            "unrealized_pnl": MONEY,
            "unrealized_pct": PCT,
            "realized_pnl": MONEY,
            "day_change_pct": PCT,
            "pct_from_high": PCT,
            "pct_from_low": PCT,
            **SIGNAL_CONFIG,
            **NEXT_EARNINGS_CONFIG,
        },
    )

st.subheader("Allocation")
by = st.radio("Group by", ["ticker", "strategy"], horizontal=True, label_visibility="collapsed")
st.plotly_chart(charts.allocation_chart(guard(lambda: svc.allocation(by))), width="stretch")

st.subheader("Watchlist")
w = svc.watchlist_table()
if w.empty:
    st.caption("Add tickers to watchlist.csv to see them here.")
else:
    st.dataframe(
        w,
        hide_index=True,
        column_config={
            "close": MONEY,
            "day_change_pct": PCT,
            "sma50": MONEY,
            "sma200": MONEY,
            "high_52w": MONEY,
            "low_52w": MONEY,
            "pct_from_high": PCT,
            "pct_from_low": PCT,
            **SIGNAL_CONFIG,
            **NEXT_EARNINGS_CONFIG,
        },
    )
