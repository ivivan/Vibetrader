import streamlit as st

from ui.common import get_service, guard

svc = get_service()
st.title("Data status")
st.caption(f"Data folder: {svc.settings.data_dir.resolve()}")
if not svc.sec_configured():
    st.warning(
        f"SEC filings are off: {svc.sec_problem()}.\n\n"
        "SEC requires a contact on every request: create "
        f"`{svc.settings.settings_path}` with\n\n"
        '```toml\n[sec]\ncontact = "Your Name you@yourmail.com"\n```\n\n'
        "(see `examples/settings.toml`). It is sent only to sec.gov."
    )

if st.button("Update prices", type="primary"):
    with st.spinner("Fetching prices and earnings (Yahoo) and filings (SEC)..."):
        report = guard(svc.run_update)
    for r in report.failed:
        st.error(f"{r.ticker}: {r.message}")
    ok = len(report.results) - len(report.failed)
    st.success(f"{ok} of {len(report.results)} updates succeeded.")

status = svc.data_status()
latest = svc.latest_day()
st.caption(f"Latest trading day in store: {latest or 'none'}")
if status.empty:
    st.info("Nothing fetched yet. Press **Update prices**.")
else:
    st.dataframe(
        status.style.apply(
            lambda row: (
                ["background-color: #fff4d6" if row["stale"] or row["ok"] is False else ""] * len(row)
            ),
            axis=1,
        ),
        hide_index=True,
    )
