"""风险: per-stock risk for single-stock hedging, the account's market exposure, and move-together groups."""

import streamlit as st

from ui.common import get_service, guard, require_data

svc = get_service()
st.title("风险")
require_data(svc)
v = guard(lambda: svc.risk())

if v.table.empty:
    st.info("没有持仓。")
    st.stop()

st.caption(f"数据截至 {v.day} 收盘。只作参考：不给买卖建议，也不含期权价格。")
st.markdown("\n".join(f"- {s}" for s in v.summary).replace("$", "\\$"))

st.subheader("个股风险")
st.dataframe(
    v.table,
    hide_index=True,
    width="stretch",
    column_config={
        "ticker": st.column_config.TextColumn("代码"),
        "market_value": st.column_config.NumberColumn("仓位", format="dollar"),
        "daily_sd": st.column_config.NumberColumn("平时一天", format="percent"),
        "month_sd": st.column_config.NumberColumn("一个月常见范围", format="percent"),
        "month_usd": st.column_config.NumberColumn("一个月 $", format="dollar"),
        "next_earnings": st.column_config.DateColumn("下次财报"),
        "earnings_timing": st.column_config.TextColumn("时间"),
        "earnings_move": st.column_config.NumberColumn("过去财报后一天", format="percent"),
        "earnings_count": st.column_config.NumberColumn("次数", format="%d"),
        "own_share": st.column_config.NumberColumn("个股自身占比", format="percent"),
        "beta": st.column_config.NumberColumn("相对大盘", format="%.2f×"),
    },
)
st.caption(
    "平时一天：最近 60 个交易日的典型日涨跌。"
    "一个月常见范围：大约三个月里有两个月涨跌不超过这个幅度，可以和券商的认沽期权价格对照。"
    "过去财报后一天：最近几次财报公布后第一个交易日的平均涨跌；如果期权隐含的波动大得多，按这只股票的历史，对冲就偏贵。"
    "个股自身占比：涨跌中不能用大盘解释的部分；越高，越只有对这只股票本身的对冲才有用，QQQ 对冲帮不上。"
    "相对大盘：平时涨跌约是 QQQ 的几倍。"
)

st.subheader("一起涨跌的组合")
if v.groups:
    st.markdown("\n".join(f"- {' · '.join(g)}（组内平均相关 {c:.2f}）" for g, c in v.groups))
else:
    st.markdown("没有明显一起涨跌的组合。")
st.caption("去掉大盘的共同涨跌后，同一组的股票仍然一起涨跌，往往是同一个主题或消息在推动。")
for note in v.notes:
    st.caption(note)
