import streamlit as st

from ui.common import OVERVIEW_LABELS, get_service, guard, money, pct, require_data
from vibetrader import charts

svc = get_service()
st.title("总览")
require_data(svc)

ov, focus = guard(svc.overview_and_focus)
st.caption(f"数据截至 {ov.day}")

st.subheader("今天要看的")
if focus.baseline is not None:
    st.caption(f"与 {focus.baseline} 相比")
for e in focus.entries:
    items = " · ".join(i.text for i in e.items)
    st.markdown(f"{e.icon} [{e.ticker}](/stock?t={e.ticker}) {'持仓' if e.held else '观察'} · {items}")
if focus.data:
    st.markdown(f"⚪ {focus.data}")
if focus.baseline is not None and focus.entries and focus.unchanged:
    st.markdown(f"其余 {focus.unchanged} 只没有变化")
if focus.message:
    st.caption(focus.message)
acct = ov.account or {}
m = st.columns(2)
m[0].metric("账户总值", money(acct.get("total")))
m[1].metric("今日变化", money(acct.get("day_change")), pct(acct.get("day_change_pct")))

for note in ov.notes:
    st.warning(note)


def stock_table(df, key: str) -> None:
    """A stock table; selecting a row opens that stock's page."""
    shown = df.assign(band=df["band"].fillna("—"))
    event = st.dataframe(
        shown,
        hide_index=True,
        column_config=OVERVIEW_LABELS,
        on_select="rerun",
        selection_mode="single-row",
        key=key,
    )
    rows = event.selection.rows if event else []
    if rows:
        st.switch_page("views/stock.py", query_params={"t": shown.iloc[rows[0]]["ticker"]})


st.subheader("持仓")
if ov.holdings.empty:
    st.caption("目前没有持仓。")
else:
    st.caption("按仓位从大到小排列；点一行打开该股票的个股页。")
    stock_table(ov.holdings, "held")

st.subheader("观察")
if ov.watch.empty:
    st.caption("没有观察中的股票：在 watchlist.csv 里添加，或建立估值文件。")
else:
    stock_table(ov.watch, "watch")

st.subheader("资产分布")
by = st.radio("分组", ["按股票", "按行业"], horizontal=True, label_visibility="collapsed")
alloc = guard(lambda: svc.allocation("ticker" if by == "按股票" else "sector"))
st.plotly_chart(charts.allocation_chart(alloc), width="stretch")
