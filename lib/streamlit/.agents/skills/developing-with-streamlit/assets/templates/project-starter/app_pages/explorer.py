"""Data explorer page: searchable sales table with CSV export."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from utils import data


def _search_sales(df: pd.DataFrame, query: str) -> pd.DataFrame:
    """Filter sales rows matching a case-insensitive substring in month or region."""
    term = query.strip()
    if not term:
        return df
    return df[
        df["month"].str.contains(term, case=False, regex=False)
        | df["region"].str.contains(term, case=False, regex=False)
    ]


# streamlit_app.py renders the shared page title and `regions` filter.
sales = data.filter_sales(data.load_sales(), st.session_state.get("regions", []))

with st.container(border=True):
    with st.container(horizontal=True, vertical_alignment="center"):
        st.markdown("**Monthly sales records**")
        with st.container(
            horizontal=True, horizontal_alignment="right", width="content"
        ):
            # Keep page widget keys distinct from widgets in the shared
            # entrypoint; both render in the same run.
            query = st.text_input(
                "Filter records",
                placeholder="Search month or region...",
                type="search",
                live=True,
                icon=":material/search:",
                label_visibility="collapsed",
                key="explorer_search",
                width=220,
            )
            filtered = _search_sales(sales, query)
            # Passing a callable generates CSV lazily on click; on_click="ignore"
            # prevents an unnecessary app rerun when downloading.
            st.download_button(
                "Export CSV",
                lambda: filtered.to_csv(index=False).encode("utf-8"),
                file_name="sales.csv",
                mime="text/csv",
                icon=":material/download:",
                on_click="ignore",
            )

    st.dataframe(
        filtered,
        column_config={
            "month": st.column_config.TextColumn("Month"),
            "region": st.column_config.TextColumn("Region"),
            "revenue": st.column_config.NumberColumn("Revenue", format="$%,d"),
            "orders": st.column_config.NumberColumn("Orders", format="%,d"),
        },
        hide_index=True,
        height=420,
        alt="Monthly sales revenue and order counts by region",
    )
