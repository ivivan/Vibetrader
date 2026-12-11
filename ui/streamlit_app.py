"""Entry point: streamlit run ui/streamlit_app.py"""

import streamlit as st

st.set_page_config(page_title="Vibetrader", layout="wide")

nav = st.navigation(
    [
        st.Page("views/daily.py", title="Daily review", default=True),
        st.Page("views/holdings.py", title="Holdings"),
        st.Page("views/position.py", title="Position"),
        st.Page("views/trades.py", title="Trades"),
        st.Page("views/valuation.py", title="Valuation"),
        st.Page("views/status.py", title="Data status"),
    ]
)
nav.run()
