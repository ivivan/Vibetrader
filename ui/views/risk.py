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
        "group": st.column_config.TextColumn(
            "组别", help="同一组的股票去掉大盘影响后仍然一起涨跌；单独 = 不和别的持仓同组"
        ),
        "market_value": st.column_config.NumberColumn("仓位", format="dollar", help="按最新收盘价的持仓市值"),
        "daily_sd": st.column_config.NumberColumn(
            "平时一天", format="percent", help="最近 60 个交易日，一天的典型涨跌幅"
        ),
        "month_sd": st.column_config.NumberColumn(
            "一个月常见范围",
            format="percent",
            help="一个月的典型涨跌幅：大约三个月里有两个月涨跌不超过这个幅度",
        ),
        "month_usd": st.column_config.NumberColumn(
            "一个月常见范围（$）",
            format="dollar",
            help="按现在的仓位，一个月里常见的涨跌金额 = 仓位 × 一个月常见范围",
        ),
        "next_earnings": st.column_config.DateColumn("下次财报"),
        "earnings_timing": st.column_config.TextColumn("时间", help="盘前 / 盘后发布"),
        "earnings_move": st.column_config.NumberColumn(
            "过去财报后一天", format="percent", help="过去几次财报公布后第一个交易日的平均涨跌幅（不分涨跌）"
        ),
        "earnings_count": st.column_config.NumberColumn(
            "参考次数", format="%d", help="「过去财报后一天」是根据最近几次财报算出来的（最多 8 次）"
        ),
        "own_share": st.column_config.NumberColumn(
            "个股自身占比", format="percent", help="涨跌中不能用大盘（QQQ）解释的部分"
        ),
        "beta": st.column_config.NumberColumn("相对大盘", format="%.2f×", help="平时涨跌约是 QQQ 的几倍"),
    },
)
st.markdown(
    """**怎么看这张表**（鼠标停在列名上也有说明）
- **平时一天**：最近 60 个交易日里，一天的典型涨跌幅。
- **一个月常见范围**：一个月的典型涨跌幅，大约三个月里有两个月不超过它；**（$）** 是按现在的仓位换算成的金额。
  例如仓位 $24,000、范围 ±25%，一个月里常见的涨跌就是约 ±$6,000。可以和券商的认沽期权价格对照：期权费远低于这个金额，保护就相对便宜。
- **过去财报后一天**：过去几次财报公布后第一个交易日的平均涨跌幅；**参考次数** 是算了几次财报（次数少时只作粗略参考）。
  如果期权隐含的财报波动比这个大得多，按这只股票的历史，财报前买保护就偏贵。
- **个股自身占比**：涨跌中不能用大盘解释的部分。越高，越只有对这只股票本身的对冲才有用，QQQ 对冲帮不上。
- **相对大盘**：平时涨跌约是 QQQ 的几倍。
- **组别**：去掉大盘的共同涨跌后，同一组的股票仍然一起涨跌，往往是同一个主题或消息在推动；同组的仓位要合起来看。""".replace(
        "$", "\\$"
    )
)

st.subheader("一起涨跌的组合")
if v.groups:
    st.markdown("\n".join(f"- {label}：{' · '.join(g)}（组内平均相关 {c:.2f}）" for label, g, c in v.groups))
else:
    st.markdown("没有明显一起涨跌的组合。")
st.caption(
    "相关 1.00 表示完全同步，0 表示互不相关。和组里至少一只股票的相关在 0.5 以上就算同组，所以组内平均可能略低于 0.5。"
)
for note in v.notes:
    st.caption(note)
