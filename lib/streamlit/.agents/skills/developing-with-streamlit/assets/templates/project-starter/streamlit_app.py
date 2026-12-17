"""Multipage Streamlit app entry point.

Configures navigation, renders the shared header and global filters, and runs
the active page from ``app_pages/``.
"""

from __future__ import annotations

import streamlit as st

from utils import data

# Omit a global page_title so each st.Page sets its own browser tab title.
st.set_page_config(layout="wide")


def reset_filters() -> None:
    """Reset URL-bound global filters."""
    # Assign (rather than delete) keys in a callback so URL-bound widgets clear
    # both Session State and their query parameters.
    st.session_state.regions = []


# Register pages from app_pages/ (not legacy pages/). Use position="sidebar"
# when page links crowd the top bar or section headings should stay visible.
page = st.navigation(
    [
        st.Page(
            "app_pages/overview.py",
            title="Overview",
            icon=":material/insights:",
            default=True,
            help=(
                "High-level KPI metrics and monthly revenue trends by region. "
                "Use the global region filter to compare performance across markets."
            ),
        ),
        st.Page(
            "app_pages/explorer.py",
            title="Data explorer",
            icon=":material/table_chart:",
            help=(
                "Filterable regional sales table with monthly detail and CSV export. "
                "Inspect underlying records behind the overview charts."
            ),
        ),
    ],
    position="top",
)

# Elements rendered before page.run() appear on every page, so scripts in
# app_pages/ don't repeat st.title or global filter controls.
with st.container(horizontal=True, vertical_alignment="center"):
    with st.container(gap=None):
        st.title(page.title, icon=page.icon, anchor=False)
        # Reserve a slot under the title; summary.caption() fills it after st.pills runs below.
        summary = st.empty()
    st.button(
        "Reset filters",
        icon=":material/restart_alt:",
        type="tertiary",
        on_click=reset_filters,
    )

# bind="query-params" syncs this filter to the URL so filtered views are shareable.
selected_regions = st.pills(
    "Regions",
    data.REGIONS,
    selection_mode="multi",
    key="regions",
    bind="query-params",
    help="Leave empty to include all regions.",
)
active_label = ", ".join(selected_regions) if selected_regions else "All regions"
summary.caption(f"{active_label} · 2026 synthetic dataset")

page.run()
