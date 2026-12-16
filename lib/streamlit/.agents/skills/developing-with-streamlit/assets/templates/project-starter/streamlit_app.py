"""Multipage Streamlit app entry point.

Configures navigation, renders the shared header, and runs the active page
from ``app_pages/``.
"""

from __future__ import annotations

import streamlit as st

# Omit a global page_title so each st.Page sets its own browser tab title.
st.set_page_config(layout="wide")

# Register pages from app_pages/ (not legacy pages/). Use position="sidebar"
# when page links crowd the top bar or section headings should stay visible.
page = st.navigation(
    [
        st.Page(
            "app_pages/home.py",
            title="Home",
            icon=":material/home:",
            default=True,
        ),
        st.Page(
            "app_pages/about.py",
            title="About",
            icon=":material/info:",
        ),
    ],
    position="top",
)

# Elements rendered before page.run() appear on every page.
st.title(page.title, icon=page.icon, anchor=False)

page.run()
