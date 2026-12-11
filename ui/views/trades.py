import streamlit as st

from ui.common import MONEY, get_service, guard

svc = get_service()
st.title("Trades")

all_trades = guard(svc.trades)
if all_trades.empty:
    st.info("No trades yet. Fill in trades.csv in your data folder.")
    st.stop()

ALL = "All"


def options(col: str) -> list[str]:
    return [ALL] + sorted(v for v in all_trades[col].dropna().unique() if v)


c = st.columns(4)
dates = c[0].date_input("Date range", value=(all_trades["date"].min(), all_trades["date"].max()))
ticker = c[1].selectbox("Ticker", options("ticker"))
strategy = c[2].selectbox("Strategy", options("strategy"))
account = c[3].selectbox("Account", options("account"))

start, end = (dates[0], dates[1]) if len(dates) == 2 else (dates[0], None)
df = svc.trades(
    start=start,
    end=end,
    ticker=None if ticker == ALL else ticker,
    strategy=None if strategy == ALL else strategy,
    account=None if account == ALL else account,
)
st.caption(f"{len(df)} of {len(all_trades)} rows")
st.dataframe(df, hide_index=True, column_config={"price": MONEY, "amount": MONEY, "fees": MONEY})
