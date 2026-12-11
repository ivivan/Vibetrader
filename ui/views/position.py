from datetime import timedelta

import streamlit as st

from ui.common import EARNINGS_CONFIG, FILING_CONFIG, MONEY, fmt, get_service, guard, require_data
from vibetrader import charts

svc = get_service()
st.title("Position")
require_data(svc)

held = list(guard(svc.holdings)["ticker"])
traded = [t for t in guard(svc.trades)["ticker"].dropna().unique() if t not in held]
watched = [t for t in svc.watchlist_table()["ticker"] if t not in held and t not in traded]
options = held + traded + watched
if not options:
    st.info("No tickers yet. Add trades or a watchlist.")
    st.stop()

c = st.columns([2, 3, 1, 1])
ticker = c[0].selectbox("Ticker", options, format_func=lambda t: f"{t} (held)" if t in held else t)
span = c[1].radio("Range", ["3M", "6M", "1Y", "All"], index=2, horizontal=True)
show_ma = c[2].toggle("50/200-day avg", value=True)
show_bb = c[3].toggle("Bollinger", value=False)

bars, trades = guard(lambda: svc.position_detail(ticker))
if bars.empty:
    st.info(f"No stored prices for {ticker}. Run an update on Data status.")
    st.stop()

# indicators are computed on full history first, then the view is narrowed
days = {"3M": 92, "6M": 183, "1Y": 365}.get(span)
if days:
    start = bars["date"].iloc[-1] - timedelta(days=days)
    bars = bars[bars["date"] >= start]
    trades = trades[trades["date"] >= start]

last = bars.iloc[-1]
vol_ratio = last["volume"] / last["vol_avg20"] if last["vol_avg20"] else float("nan")
m = st.columns(5)
m[0].metric("Close", fmt(last["close"], "${:,.2f}"), str(last["date"]), delta_color="off")
m[1].metric("RSI(14)", fmt(last["rsi14"], "{:.0f}"))
m[2].metric("ATR(14), % of price", fmt(last["atr14"] / last["close"], "{:.1%}"))
m[3].metric("Volume vs 20-day avg", fmt(vol_ratio, "{:.2f}x"))
m[4].metric("MACD vs signal", fmt(last["macd_hist"], "{}", lambda v: "above" if v > 0 else "below"))

earnings = svc.earnings_history(ticker)
st.plotly_chart(
    charts.candlestick_chart(
        bars, trades, show_ma=show_ma, show_bb=show_bb, earnings_dates=list(earnings["date"])
    ),
    width="stretch",
)

st.subheader("Trades")
if trades.empty:
    st.caption("No trades in this range.")
else:
    st.dataframe(trades, hide_index=True, column_config={"price": MONEY, "amount": MONEY, "fees": MONEY})

left, right = st.columns(2)
with left:
    st.subheader("Earnings")
    if earnings.empty:
        st.caption("No earnings dates (funds have none; or run an update).")
    else:
        st.dataframe(earnings, hide_index=True, column_config=EARNINGS_CONFIG)
with right:
    st.subheader("SEC filings (last year)")
    filings = svc.filings([ticker])
    if filings.empty:
        st.caption("No filings stored (not an SEC filer, SEC contact not set, or run an update).")
    else:
        st.dataframe(filings.drop(columns=["ticker"]), hide_index=True, column_config=FILING_CONFIG)
