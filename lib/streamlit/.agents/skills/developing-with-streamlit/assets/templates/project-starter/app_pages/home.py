"""Home page."""

from __future__ import annotations

import streamlit as st

from utils import data

st.markdown(
    "Start editing `streamlit_app.py` and `app_pages/` to build your app. "
    "For help and inspiration, visit [docs.streamlit.io](https://docs.streamlit.io/)."
)

query = st.text_input(
    "Filter starter tips",
    placeholder="Search by topic...",
    type="search",
    live=True,
    icon=":material/search:",
    key="home_search",
)

items = data.filter_items(data.load_starter_items(), query)
if not items:
    st.info("No matching items.")
else:
    with st.grid(3):
        for item in items:
            with st.container(border=True):
                st.markdown(f"**{item['title']}**")
                st.caption(item["description"])
