import streamlit as st

from ui.common import get_service
from vibetrader import charts

SCENARIO = {"bear": "熊市", "base": "基准", "bull": "牛市"}

svc = get_service()

tickers = svc.valuation_tickers()
if not tickers:
    st.info(
        f"No valuation files in `{svc.settings.research_dir}`. Add `<TICKER>/valuation.yaml` "
        "(see research/RKLB/valuation.yaml)."
    )
    st.stop()

ticker = st.selectbox("Stock", tickers)
try:
    view = svc.valuation(ticker)
except ValueError as e:  # ValuationError: the message names the file and the field
    st.error(f"Cannot use the valuation file. {e}")
    st.stop()

vf, r = view.file, view.result
st.title(f"{vf.ticker} 估值 · 参数版本 {vf.as_of}")
price_text = "—" if r.price is None else f"${r.price:,.2f}"
price_source = "参数文件价格" if r.price_from_file else "收盘"
basis = f"价格 {price_text}（{r.price_date or vf.as_of} {price_source}）· 模型 {view.model_label}" + (
    f" · 目标年度 {vf.target_year}" if vf.target_year else ""
)
if view.history is not None:
    latest = view.history.iloc[0]
    previous = f"（上一版 {view.history.iloc[1, 0]}）" if len(view.history) > 1 else ""
    st.info(f"**本版 {latest.iloc[0]}**：{latest.iloc[1]}{previous}\n\n{basis}")
else:
    st.info(f"**参数日期 {vf.as_of}**（changelog.md 还没有记录）\n\n{basis}")

for c in r.checks:
    {"error": st.error, "warning": st.warning, "info": st.info}[c.level](c.message)

m = st.columns(4)
if r.price is None:
    m[0].metric("Price", "—")
else:
    m[0].metric("Price", f"${r.price:,.2f}", help="From the valuation file" if r.price_from_file else None)
    m[0].caption(f"{'file price' if r.price_from_file else 'close'} {r.price_date or vf.as_of}")
m[1].metric("Band", r.band or "—")
m[2].metric("Closest scenario", SCENARIO.get(r.closest, "—"))
m[3].metric("Probability-weighted", f"${r.weighted:,.2f}" if r.weighted is not None else "—")
st.plotly_chart(charts.valuation_bands_chart(r), width="stretch")
st.markdown("**价格带**")
st.caption(
    (
        "价格带是你在参数文件里手动设定的区间"
        if view.bands_from_file
        else "参数文件没有设定价格带：按熊/基/牛价值自动划分"
    )
    + "，用来判断现价处于什么定价状态；熊市、基准、牛市是模型算出的每股价值。两者相互独立，"
    "价格带之间的空档不属于任何一档。"
)
st.dataframe(view.bands, hide_index=True)

st.subheader("Scenarios")
st.dataframe(view.table, hide_index=True)
for s, text in vf.narratives.items():
    st.markdown(f"**{SCENARIO.get(s, s)}**：{text}")
if view.tree:
    st.markdown("**概率来自两个事件**")
    st.markdown("\n".join(f"- {line}" for line in view.tree))

if view.implied:
    st.subheader(f"现价 {price_text}（{r.price_date or vf.as_of} {price_source}）意味着什么")
    st.markdown("其他基准参数不变时，要让基准情景值这个价，需要：")
    st.markdown("\n".join(f"- {line}" for line in view.implied))

if view.reality:
    st.subheader("Reality check")
    st.caption("What each scenario assumes compared with the company's latest reported numbers.")
    st.markdown("\n".join(f"- {line}" for line in view.reality))

if view.cash:
    st.subheader("现金流检验")
    st.caption("只作对照，不改变估值：每个情景要值这个价，公司需要长期保持多高的自由现金流率。")
    st.markdown("\n".join(f"- {line}" for line in view.cash))

if view.sensitivity is not None:
    st.subheader("Sensitivity (base case, value per share)")
    st.dataframe(view.sensitivity, hide_index=True)

left, right = st.columns(2)
with left:
    st.subheader("Watch list")
    st.markdown("\n".join(f"{i}. {w}" for i, w in enumerate(vf.watch, 1)) or "—")
with right:
    st.subheader("Invalidation")
    st.markdown("\n".join(f"- {w}" for w in vf.invalidation) or "—")

st.subheader("Change log（最新在前）")
if view.history is not None:
    st.dataframe(view.history, hide_index=True)
else:
    st.markdown(view.changelog or "No changelog.md yet.")

if st.button("Write report", help="Save the Markdown report to research/<TICKER>/reports/"):
    st.success(f"Written: {svc.write_report(ticker)}")

st.subheader("Latest reported facts (SEC)")
if view.facts is None:
    st.caption(view.facts_note)
else:
    st.caption(
        "From the company's own filings (XBRL). Shown for comparison; they never change the valuation file."
    )
    st.dataframe(
        view.facts,
        hide_index=True,
        column_config={"链接": st.column_config.LinkColumn("链接", display_text="filing")},
    )
