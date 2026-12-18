import streamlit as st

from ui.common import get_service, guard, require_data

svc = get_service()
st.title("判断复核")
require_data(svc)

view = guard(svc.call_review)
st.caption(
    "超额收益 = 判断之后股价涨跌减去 QQQ 同期涨跌（1 个月 = 21 个交易日，3 个月 = 63 个交易日）。"
    "「可以加仓 / 可以买入」希望跑赢，「考虑减仓 / 暂不买入」希望跑输，「继续持有 / 继续观察」没有方向。"
    "判断只在出现或改变的那天算一次。这里只检查本工具的判断，不是投资建议。"
)
if view.note:
    st.info(view.note)
    st.stop()
st.caption(f"从 {view.first_day} 开始保存判断。已到期的判断少于 5 次时不显示平均数。")

SUMMARY = {
    "group": st.column_config.TextColumn("分组"),
    "calls": st.column_config.NumberColumn("判断次数"),
    "matured_21": st.column_config.NumberColumn("1 个月已到期"),
    "avg_21": st.column_config.NumberColumn("1 个月平均超额收益", format="percent"),
    "beat_21": st.column_config.NumberColumn("1 个月跑赢 QQQ"),
    "no_data_21": st.column_config.NumberColumn("1 个月无数据", help="判断那天或到期那天没有价格，无法计算"),
    "matured_63": st.column_config.NumberColumn("3 个月已到期"),
    "avg_63": st.column_config.NumberColumn("3 个月平均超额收益", format="percent"),
    "beat_63": st.column_config.NumberColumn("3 个月跑赢 QQQ"),
    "no_data_63": st.column_config.NumberColumn("3 个月无数据", help="判断那天或到期那天没有价格，无法计算"),
    "note": st.column_config.TextColumn("说明"),
}

st.subheader("按建议")
if view.summary.empty:
    st.caption("还没有「建议」类的判断。")
else:
    st.dataframe(view.summary, hide_index=True, column_config=SUMMARY)

st.subheader("红线")
if view.red_lines.empty:
    st.caption("还没有红线变成 🔴。")
else:
    st.dataframe(view.red_lines, hide_index=True, column_config=SUMMARY)

st.subheader("每一次判断")
d = view.details.copy()
d["superseded"] = [f"之后又有新判断（{x}）" if x else "" for x in d["superseded"]]
for h in (21, 63):
    d[f"result_{h}"] = [
        ex if status == "到期" else status for ex, status in zip(d[f"ex_{h}"], d[f"status_{h}"], strict=True)
    ]
    d[f"result_{h}"] = [f"{v:+.1%}" if isinstance(v, float) else v for v in d[f"result_{h}"]]
st.dataframe(
    d[["date", "ticker", "call", "start", "result_21", "result_63", "superseded"]],
    hide_index=True,
    column_config={
        "date": st.column_config.DateColumn("日期"),
        "ticker": st.column_config.TextColumn("股票"),
        "call": st.column_config.TextColumn("判断"),
        "start": st.column_config.NumberColumn("当天收盘价", format="dollar"),
        "result_21": st.column_config.TextColumn("1 个月超额收益"),
        "result_63": st.column_config.TextColumn("3 个月超额收益"),
        "superseded": st.column_config.TextColumn("备注"),
    },
)
