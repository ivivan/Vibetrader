import streamlit as st

from ui.common import (
    EARNINGS_CONFIG,
    FILING_CONFIG,
    MONEY,
    NUM,
    PCT,
    get_service,
    guard,
    money,
    pct,
    require_data,
)
from vibetrader import charts

svc = get_service()
st.title("Daily review")
require_data(svc)

days = svc.trading_days()
day = st.selectbox("Trading day", options=days[::-1], index=0)
r = guard(lambda: svc.daily_review(day))

for w in r.warnings:
    st.warning(w)

acct = r.account or {}
c = st.columns(4)
c[0].metric("Account value", money(acct.get("total")))
c[1].metric("Day change", money(acct.get("day_change")), pct(acct.get("day_change_pct")))
for col, (tk, ch) in zip(c[2:], r.benchmarks.items(), strict=False):
    col.metric(f"{tk} day change", pct(ch))
if acct.get("net_cash_flow"):
    st.caption(f"Net deposits/withdrawals today: {money(acct['net_cash_flow'])} (excluded from day change).")

left, right = st.columns(2)
with left:
    st.subheader("Upcoming earnings (holdings, next 14 days)")
    if r.upcoming_earnings.empty:
        st.caption("None of your holdings report in the next 14 days.")
    else:
        st.dataframe(r.upcoming_earnings, hide_index=True, column_config=EARNINGS_CONFIG)
with right:
    st.subheader("New SEC filings since previous close")
    if r.new_filings.empty:
        st.caption("No new filings for your holdings or watchlist.")
    else:
        st.dataframe(r.new_filings, hide_index=True, column_config=FILING_CONFIG)

st.subheader("Trades since previous close")
if r.trades.empty:
    st.caption("No trades since the previous close.")
else:
    st.dataframe(
        r.trades.drop(columns=["date"]),
        hide_index=True,
        column_config={"price": MONEY, "amount": MONEY, "fees": MONEY},
    )

st.subheader("Positions by day P&L")
if r.positions.empty:
    st.caption("No open positions on this day.")
else:
    cols = [
        "ticker",
        "shares",
        "close",
        "day_change_pct",
        "day_pnl",
        "market_value",
        "weight",
        "unrealized_pnl",
        "unrealized_pct",
        "strategies",
    ]
    st.dataframe(
        r.positions[cols],
        hide_index=True,
        column_config={
            "shares": NUM,
            "close": MONEY,
            "day_change_pct": PCT,
            "day_pnl": MONEY,
            "market_value": MONEY,
            "weight": PCT,
            "unrealized_pnl": MONEY,
            "unrealized_pct": PCT,
        },
    )

st.subheader("Account vs benchmarks (rebased to 100)")
hist = guard(lambda: svc.account_history(end=day))
st.plotly_chart(charts.account_chart(hist, svc.benchmark_prices(end=day)), width="stretch")
