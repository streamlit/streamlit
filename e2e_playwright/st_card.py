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
from streamlit.typing import ThemeConfig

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

SURFACES: list[tuple[str, bool | None, bool]] = [
    ("Outlined", None, False),
    ("Elevated", None, True),
    ("Outlined and elevated", True, True),
    ("Frameless", False, False),
]


def surface_card(prefix: str, name: str, border: bool | None, elevated: bool) -> None:
    with st.card(
        name,
        border=border,
        elevated=elevated,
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
for column, (name, border, elevated) in zip(st.columns(4), SURFACES, strict=True):
    with column:
        surface_card("surface", name, border, elevated)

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
with grid.card("Data", key="grid_data", elevated=True):
    st.dataframe(
        pd.DataFrame(np.arange(60).reshape(20, 3), columns=["a", "b", "c"]),
        height="stretch",
    )

st.header("Elevated contents")
with st.card("Table and code", key="elevated_contents", elevated=True):
    st.dataframe(df, height=150)
    st.code("revenue = sum(df.revenue)", language="python")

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

# Size defaults: small in the slot unless size is set; body stays large.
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

# Scoped themes. They sit after the other snapshotted sections so they don't
# shift those snapshots; `themed_cards` has its own snapshot.
with st.container(key="themed_cards"):
    themed_cols = st.columns(5)
    themed_specs: list[tuple[str, bool, bool, ThemeConfig]] = [
        (
            "Outlined",
            True,
            False,
            {
                "background_color": "#fff7e6",
                "text_color": "#3b2f1e",
                "primary_color": "#c2410c",
            },
        ),
        (
            "Elevated",
            True,
            True,
            {"background_color": "#1a1a2e", "text_color": "#e8e8ff"},
        ),
        (
            "Borderless",
            False,
            False,
            {"background_color": "#ecfdf5", "text_color": "#14532d"},
        ),
        ("Primary only", True, True, {"primary_color": "#15803d"}),
        ("Base dark", True, True, {"base": "dark"}),
    ]
    for col, (name, border, elevated, theme) in zip(
        themed_cols, themed_specs, strict=True
    ):
        with col:
            key = f"themed_{name.lower().replace(' ', '_')}"
            with st.card(
                name,
                key=key,
                border=border,
                elevated=elevated,
                theme=theme,
            ):
                st.write("Card body text")
                st.button("Primary", type="primary", key=f"{key}_button")
                st.text_input("Input", "value", key=f"{key}_input")

# Per-card themes in a grid: cards of different heights stay equally tall.
with st.container(key="themed_grid"):
    with st.grid(3):
        with st.card(
            "Healthy",
            key="themed_grid_healthy",
            elevated=True,
            theme={"primary_color": "#15803d", "background_color": "#ecfdf5"},
        ):
            st.metric("Uptime", "99.9%")
        with st.card(
            "Degraded",
            key="themed_grid_degraded",
            elevated=True,
            theme={"primary_color": "#c2410c", "background_color": "#fff7ed"},
        ):
            st.metric("Uptime", "97.2%")
            st.write("Extra line one")
            st.write("Extra line two")
        with st.card(
            "Down",
            key="themed_grid_down",
            elevated=True,
            theme={"primary_color": "#b91c1c", "background_color": "#fef2f2"},
        ):
            st.metric("Uptime", "80%")

# The header extras and the chart inside a themed card use the card's theme.
with st.card(
    "Themed extras",
    key="themed_extras",
    theme={
        "primary_color": "#15803d",
        "chart_categorical_colors": ["#7c3aed", "#0e7490"],
    },
) as extras_card:
    extras_card.header_extras.button(
        "Action", type="primary", key="themed_extras_button"
    )
    st.bar_chart(pd.DataFrame({"a": [1, 3, 2], "b": [2, 1, 3]}), height=150)

# An elevated dark card keeps the input and code fills its scope sets.
with st.card(
    "Elevated dark fills",
    key="themed_elevated_dark_fills",
    elevated=True,
    theme={
        "base": "dark",
        "secondary_background_color": "#4a1d6b",
        "code_background_color": "#6b3a1d",
    },
):
    st.text_input("Input", "value", key="themed_elevated_dark_input")
    st.code("print('hello')", language="python")

# A scope can be added on a rerun without remounting the card's contents.
if st.toggle("Theme the card", key="themed_toggle"):
    toggled_theme: ThemeConfig | None = {"background_color": "#fff7e6"}
else:
    toggled_theme = None
with st.card("Toggled theme", key="themed_toggled", theme=toggled_theme):
    st.button("Primary", type="primary", key="themed_toggled_button")
    st.text_input("Kept input", key="themed_toggled_input")

with st.sidebar:
    with st.container(key="sidebar_surfaces"):
        for name, border, elevated in SURFACES:
            surface_card("sidebar", name, border, elevated)
    header_cards("sidebar", [st.sidebar] * 3, with_chart=False)

# Trailing control for page-boundary Tab checks (beside bars must not steal focus).
st.button("After cards", key="after_cards")
