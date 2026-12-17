# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2026)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from typing import Any

import numpy as np
import pandas as pd

import streamlit as st

st.set_page_config(layout="wide")

df = pd.DataFrame(
    {"month": [f"M{i}" for i in range(1, 7)], "revenue": [4, 6, 5, 8, 7, 9]}
)

LONG_LABEL = "A very long card label that does not fit on one line of a narrow card"
LONG_CAPTION = (
    "A long caption that runs over more than two lines of the card, so "
    "that it ends in an ellipsis and shows its full text in a tooltip "
    "when the pointer rests on it."
)

SURFACES = [
    ("Outlined", True, False),
    ("Filled with outline", True, True),
    ("Filled without outline", False, True),
    ("Frameless", False, False),
]


def surface_card(prefix: str, name: str, border: bool, background: bool) -> None:
    with st.card(
        name,
        border=border,
        background=background,
        key=f"{prefix}_{name.lower().replace(' ', '_')}",
    ):
        st.write("Body text")


def header_cards(prefix: str, slots: list[Any], with_chart: bool) -> None:
    """Draw the header variants, one per slot."""
    with slots[0]:
        with st.card(
            "Revenue",
            icon=":material/monetization_on:",
            caption="Monthly recurring revenue",
            help="Revenue **per month**",
            key=f"{prefix}_full_header",
        ):
            if with_chart:
                st.bar_chart(df, x="month", y="revenue", height=160)
            else:
                st.write("Body")
    with slots[1]:
        with st.card(
            LONG_LABEL, caption=LONG_CAPTION, key=f"{prefix}_truncated_header"
        ):
            st.write("Body")
    with slots[2]:
        with st.card("Label only", key=f"{prefix}_label_only"):
            st.write("Body")


st.header("Surfaces")
for column, (name, border, background) in zip(st.columns(4), SURFACES, strict=True):
    with column:
        surface_card("surface", name, border, background)

st.header("Header")
header_cards("header", list(st.columns(3)), with_chart=True)

st.header("Sizing")
sizing_columns = st.columns(3)
with sizing_columns[0]:
    with st.card("Short", key="equal_short"):
        st.write("One line")
with sizing_columns[1]:
    with st.card("Tall", key="equal_tall"):
        st.write("One line")
        st.write("Two lines")
        st.write("Three lines")
        st.write("Four lines")
with sizing_columns[2]:
    with st.card("Stretch chart", key="equal_chart"):
        st.bar_chart(df, x="month", y="revenue", height="stretch")

with st.card("Fixed height", height=180, key="fixed_height", caption="Body scrolls"):
    for i in range(12):
        st.write(f"Row {i}")

with st.card("Empty body", key="empty_body", height="content"):
    pass

with st.card("Content width", width="content", key="content_width"):
    st.write("Fits the content")

st.header("Grid")
# Focus anchor directly before the first grid card (below-the-fold Tab check).
st.button("Before grid", key="before_grid")
grid = st.grid(2, row_height=320)
with grid.card("Trend", key="grid_trend", caption="Last six months"):
    st.line_chart(df, x="month", y="revenue", height="stretch")
with grid.card("Data", key="grid_data", background=True):
    st.dataframe(
        pd.DataFrame(np.arange(60).reshape(20, 3), columns=["a", "b", "c"]),
        height="stretch",
    )

st.header("Filled contents")
with st.card("Table and code", key="filled_contents", background=True, border=False):
    st.dataframe(df, height=150)
    st.code("revenue = sum(df.revenue)", language="python")

st.header("Nested")
with st.card("Outer", background=True, key="nested_outer"):
    with st.card("Inner", border=False, background=True, key="nested_inner"):
        st.write("Inner body")

# Keep this section below the sections that have snapshots. Adding content
# above them shifts their page offsets.
st.header("Header extras")
# Two wide columns so dashboard-style extras stay on the title row.
extras_columns = st.columns(2)
with extras_columns[0]:
    # Dashboard-style header: view switch + menu on the right of the title.
    with st.card(
        "MRR by plan",
        icon=":material/area_chart:",
        caption="Monthly recurring revenue",
        help="Share toggles the chart units",
        key="extras_mrr",
    ) as card:
        view = card.header_extras.segmented_control(
            "View",
            ["$", "%"],
            default="$",
            label_visibility="collapsed",
            key="extras_mrr_view",
        )
        card.header_extras.menu_button(
            "More",
            ["Export", "Open report"],
            type="tertiary",
            key="extras_mrr_menu",
        )
        st.write(f"View: {view}")
        st.button("Body button", key="extras_body_button")
with extras_columns[1]:
    # Filters as pills; a popover holds denser filter UI at body size.
    with st.card(
        "Conversion funnel",
        icon=":material/filter_alt:",
        caption="Visit to paid",
        key="extras_funnel",
    ) as card:
        channel = card.header_extras.pills(
            "Channel",
            ["All", "Self-serve", "Sales"],
            default="All",
            label_visibility="collapsed",
            key="extras_funnel_channel",
        )
        with card.header_extras.popover("Filters", key="extras_funnel_filters"):
            st.selectbox("Region", ["US", "EU", "APAC"], key="extras_funnel_region")
            st.button("Apply", key="extras_funnel_apply")
        st.write(f"Channel: {channel}")

# Narrow card: the whole extras slot wraps under the title; controls stay on
# one row (and scroll if they still overflow) instead of stacking.
with st.card("Narrow", width=240, key="extras_narrow") as card:
    for name, key in (
        ("Export report", "export"),
        ("Open filters", "filters"),
        ("More options", "more"),
    ):
        card.header_extras.button(name, key=f"extras_narrow_{key}")
    st.write("Body")

# Size defaults: xsmall in the slot unless size is set; body stays large.
with st.card("Size defaults", key="extras_sizes", help="Size probe") as card:
    card.header_extras.button(
        "Refresh", icon=":material/refresh:", key="extras_refresh"
    )
    card.header_extras.button("Large", size="large", key="extras_large")
    st.button("Body size button", key="extras_body_size_button")

# Badge in the slot: it must center vertically within header_extras.
with st.card("Badge", caption="Status badge in the slot", key="extras_badge") as card:
    card.header_extras.badge("Certified", icon=":material/verified:", color="green")
    st.write("Body")

# A badge between plain text keeps its surrounding spaces.
with st.card("Badge with text", key="extras_badge_text") as card:
    card.header_extras.markdown("Status :green-badge[Live] now")
    st.write("Body")

# Fixed-height cards with beside bars (below the snapshotted sections).
with st.card(
    "Fixed height chart",
    height=220,
    key="fixed_height_chart",
    caption="Beside toolbar in scroll body",
):
    st.line_chart(df, x="month", y="revenue", height=120)
    for i in range(8):
        st.write(f"Chart row {i}")

with st.card(
    "Fixed height dataframe",
    height=220,
    key="fixed_height_df",
    caption="Selected cell keeps focus in the table",
):
    st.dataframe(
        pd.DataFrame(np.arange(60).reshape(20, 3), columns=["a", "b", "c"]),
        height=120,
    )
    for i in range(8):
        st.write(f"Table row {i}")

with st.sidebar:
    with st.container(key="sidebar_surfaces"):
        for name, border, background in SURFACES:
            surface_card("sidebar", name, border, background)
    header_cards("sidebar", [st.sidebar] * 3, with_chart=False)

# Trailing control for page-boundary Tab checks (beside bars must not steal focus).
st.button("After cards", key="after_cards")
