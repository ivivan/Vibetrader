"""Entry point: streamlit run ui/streamlit_app.py"""

import streamlit as st

st.set_page_config(page_title="Vibetrader", layout="wide")

nav = st.navigation(
    [
        st.Page("pages/daily.py", title="Daily review", default=True),
        st.Page("pages/holdings.py", title="Holdings"),
        st.Page("pages/position.py", title="Position"),
        st.Page("pages/trades.py", title="Trades"),
        st.Page("pages/valuation.py", title="Valuation"),
        st.Page("pages/status.py", title="Data status"),
    ]
)
nav.run()
