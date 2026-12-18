"""Entry point: streamlit run ui/streamlit_app.py"""

import streamlit as st

st.set_page_config(page_title="Vibetrader", layout="wide")

nav = st.navigation(
    [
        st.Page("views/overview.py", title="总览", url_path="overview", default=True),
        st.Page("views/risk.py", title="风险", url_path="risk"),
        st.Page("views/stock.py", title="个股", url_path="stock"),
        st.Page("views/daily.py", title="每日复盘", url_path="daily"),
        st.Page("views/calls.py", title="判断复核", url_path="calls"),
        st.Page("views/status.py", title="数据状态", url_path="status"),
    ]
)
nav.run()
