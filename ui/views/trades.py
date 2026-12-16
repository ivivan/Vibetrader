import streamlit as st

from ui.common import TRADE_LABELS, get_service, guard

svc = get_service()
st.title("交易记录")

all_trades = guard(svc.trades)
if all_trades.empty:
    st.info("还没有交易：在数据文件夹里的 trades.csv 填写。")
    st.stop()

ALL = "全部"


def options(col: str) -> list[str]:
    return [ALL] + sorted(v for v in all_trades[col].dropna().unique() if v)


c = st.columns(4)
dates = c[0].date_input("日期范围", value=(all_trades["date"].min(), all_trades["date"].max()))
ticker = c[1].selectbox("代码", options("ticker"))
strategy = c[2].selectbox("策略", options("strategy"))
account = c[3].selectbox("账户", options("account"))

start, end = (dates[0], dates[1]) if len(dates) == 2 else (dates[0], None)
df = svc.trades(
    start=start,
    end=end,
    ticker=None if ticker == ALL else ticker,
    strategy=None if strategy == ALL else strategy,
    account=None if account == ALL else account,
)
st.caption(f"显示 {len(df)} 行，共 {len(all_trades)} 行")
st.dataframe(df, hide_index=True, column_config=TRADE_LABELS)
