import streamlit as st

from ui.common import (
    EARNINGS_CONFIG,
    FILING_CONFIG,
    TRADE_LABELS,
    get_service,
    guard,
    money,
    pct,
    require_data,
)
from vibetrader import charts

svc = get_service()
st.title("每日复盘")
require_data(svc)

days = svc.trading_days()
day = st.selectbox("交易日", options=days[::-1], index=0)
r = guard(lambda: svc.daily_review(day))

for w in r.warnings:
    st.warning(w)

acct = r.account or {}
c = st.columns(4)
c[0].metric("账户总值", money(acct.get("total")))
c[1].metric("今日变化", money(acct.get("day_change")), pct(acct.get("day_change_pct")))
for col, (tk, ch) in zip(c[2:], r.benchmarks.items(), strict=False):
    col.metric(f"{tk} 今日", pct(ch))
if acct.get("net_cash_flow"):
    st.caption(f"今日净存取款：{money(acct['net_cash_flow'])}（不计入今日变化）。")

left, right = st.columns(2)
with left:
    st.subheader("即将发布财报（持仓，未来 14 天）")
    if r.upcoming_earnings.empty:
        st.caption("未来 14 天没有持仓发布财报。")
    else:
        st.dataframe(r.upcoming_earnings, hide_index=True, column_config=EARNINGS_CONFIG)
with right:
    st.subheader("上个收盘以来的 SEC 申报文件")
    if r.new_filings.empty:
        st.caption("持仓和观察名单没有新的申报文件。")
    else:
        st.dataframe(r.new_filings, hide_index=True, column_config=FILING_CONFIG)

st.subheader("上个收盘以来的交易")
if r.trades.empty:
    st.caption("上个收盘以来没有交易。")
else:
    st.dataframe(
        r.trades.drop(columns=["date"]),
        hide_index=True,
        column_config=TRADE_LABELS,
    )

st.subheader("持仓今日盈亏")
if r.positions.empty:
    st.caption("这一天没有持仓。")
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
            "ticker": st.column_config.TextColumn("代码"),
            "shares": st.column_config.NumberColumn("股数", format="%.2f"),
            "close": st.column_config.NumberColumn("收盘价", format="dollar"),
            "day_change_pct": st.column_config.NumberColumn("今日涨跌", format="percent"),
            "day_pnl": st.column_config.NumberColumn("今日盈亏", format="dollar"),
            "market_value": st.column_config.NumberColumn("市值", format="dollar"),
            "weight": st.column_config.NumberColumn("仓位", format="percent"),
            "unrealized_pnl": st.column_config.NumberColumn("浮动盈亏", format="dollar"),
            "unrealized_pct": st.column_config.NumberColumn("浮动盈亏 %", format="percent"),
            "strategies": st.column_config.TextColumn("策略"),
        },
    )

st.subheader("账户与基准指数（起点 = 100）")
hist = guard(lambda: svc.account_history(end=day))
st.plotly_chart(charts.account_chart(hist, svc.benchmark_prices(end=day)), width="stretch")
