import streamlit as st

from ui.common import get_service
from vibetrader import charts

SCENARIO = {"bear": "熊市", "base": "基准", "bull": "牛市"}

svc = get_service()
st.title("Valuation")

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
st.caption(
    f"Parameters as of {vf.as_of} · model {vf.model}"
    + (f" · target year {vf.target_year}" if vf.target_year else "")
)

st.plotly_chart(charts.valuation_bands_chart(r), width="stretch")

st.subheader("Scenarios")
st.dataframe(view.table, hide_index=True)
for s, text in vf.narratives.items():
    st.markdown(f"**{SCENARIO.get(s, s)}**：{text}")

if view.implied:
    st.subheader("What the price implies")
    st.markdown("Holding the other base-case inputs, the current price requires:")
    st.markdown("\n".join(f"- {line}" for line in view.implied))

if view.reality:
    st.subheader("Reality check")
    st.caption("What each scenario assumes compared with the company's latest reported numbers.")
    st.markdown("\n".join(f"- {line}" for line in view.reality))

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

st.subheader("Change log")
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
