# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

import pandas as pd
import plotly.graph_objects as go

import streamlit as st
from streamlit.typing import ThemeConfig

container = st.container(key="first container")

st.write("Line 1")
container.write("Line 2")
with container:
    "Line 3"
st.write("Line 4")

# Ensure widget states persist when React nodes shift
if st.button("Step 2: Press me"):
    st.header("Pressed!")
c = st.container()
if c.checkbox("Step 1: Check me"):
    c.title("Checked!")

with st.container(border=True, key="container_with_border_and_text"):
    st.markdown(
        "This is inside a container with a border. And it doesn't overflow "
        "the borders if the text requires multiple lines."
    )
    st.button("Stretch full width", width="stretch")

with st.container(height=200, key="container_with_scroll_container"):
    st.markdown("This is inside a scrolling container.")
    st.text_input("Widget in scroll container")

    for i in range(10):
        st.markdown(f"Message {i}")

empty_container = st.container(height=100, key="empty_container")

if st.button("Add message"):
    empty_container.chat_message("user").write("Hello world")

with st.container(height=200, key="container_with_chat_messages"):
    for i in range(10):
        st.chat_message("user").write(f"Message {i}")

# Test that an empty container with a border is rendered.
with st.container(border=True, key="container_with_border_and_empty_container"):
    st.container(border=True)

# Test that an empty container with height is rendered.
with st.container(
    border=True, key="container_with_border_and_empty_container_with_height"
):
    st.container(height=200)

# Test that an empty container without height or border is not rendered.
with st.container(
    border=True,
    key="container_with_border_and_empty_container_without_height_or_border",
):
    st.container()

with st.container(
    height=200, border=True, key="nested_containers_with_height_overflow"
):
    st.write("Inside container 1")
    with st.container(height=250, border=True):
        st.write("Inside container 2")

with st.container(height=200, border=True, key="nested_containers_with_no_overflow"):
    st.write("Inside container 3")
    with st.container(border=True):
        st.write("Inside container 4")

code = """
def hello():
    print("Hello, Streamlit!")
"""

with st.container(width=200, border=True, key="container_with_fixed_width"):
    st.write("fixed 200px width container")
    st.code(code)

with st.container(width="stretch", border=True, key="container_with_stretch_width"):
    st.write("stretch width container")
    st.code(code)

with st.container(width="content", border=True, key="container_with_content_width"):
    st.write("content width container")
    st.code(code)

with st.container(
    border=True, height=300, key="container_with_stretch_height_container_inside"
):
    with st.container(height="stretch", border=True):
        st.write("stretch height container")

with st.container(
    border=True, height=300, key="container_with_content_height_container_inside"
):
    with st.container(height="content", border=True):
        st.write("content height container")

col1, col2 = st.columns(2)

with col1:
    with st.container(height=200, border=True):
        st.write("Inside container 5")
    with st.container(border=True):
        st.write("Inside container 6")

with col2:
    with st.container(border=True):
        st.write("Inside container 7")
    with st.container(height=100, border=True):
        st.write("Inside container 8")

# Test explicit autoscroll=True - should enable scroll-to-bottom behavior
with st.container(height=200, autoscroll=True, key="container_with_autoscroll_true"):
    for i in range(10):
        st.markdown(f"Item {i}")

# Test explicit autoscroll=False with chat messages - should disable scroll-to-bottom
with st.container(
    height=200, autoscroll=False, key="container_with_autoscroll_false_and_chat"
):
    for i in range(10):
        st.chat_message("user").write(f"Message {i}")

# Scoped themes
with st.container(theme={"base": "dark"}, border=True, key="container_theme_dark"):
    st.write("Dark scope")
    with st.container(
        theme={"primary_color": "#ff4b4b"}, key="container_theme_nested_primary"
    ):
        st.write("Nested primary-only scope")

with st.container(
    theme={"background_color": "#fff7e6", "text_color": "rgb(59, 47, 30)"},
    border=True,
    key="container_theme_custom",
):
    st.write("Custom surface scope")
    with st.popover("Scoped popover"):
        st.write("Popover content")
    st.selectbox("Scoped select", ["Option A", "Option B"])

with st.container(theme={"primary_color": "#ff4b4b"}, key="container_theme_primary"):
    st.write("Primary-only scope")

theme_toggle = st.checkbox("Apply dark theme", key="container_theme_toggle")
with st.container(
    theme={"base": "dark"} if theme_toggle else None, key="container_theme_toggled"
):
    st.text_input("Toggled input", key="container_theme_toggled_input")

# Side-by-side comparison of the page theme and a scoped theme. The `light` and
# `dark` sections follow the page's color mode.
with st.container(border=True, key="container_theme_compare"):
    default_col, themed_col = st.columns(2)
    scoped_theme: ThemeConfig = {
        "primary_color": "#d6336c",
        "base_radius": "full",
        "light": {
            "background_color": "#fff0f6",
            "secondary_background_color": "#ffd6e7",
            "text_color": "#4a1d33",
        },
        "dark": {
            "background_color": "#2b1020",
            "secondary_background_color": "#4a1d33",
            "text_color": "#ffd6e7",
        },
    }
    for column, theme in ((default_col, None), (themed_col, scoped_theme)):
        with column:
            with st.container(theme=theme, border=True):
                st.write("Default theme" if theme is None else "Scoped theme")
                st.button(
                    "Primary", type="primary", key=f"compare_button_{theme is None}"
                )
                st.text_input("Text", "Value", key=f"compare_text_{theme is None}")
                st.checkbox("Checked", True, key=f"compare_check_{theme is None}")
                st.slider("Slider", 0, 10, 4, key=f"compare_slider_{theme is None}")

# Chart palettes follow the container they are in.
chart_df = pd.DataFrame({"a": [1, 3, 2], "b": [2, 1, 3]})
chart_palette = ["#15803d", "hsl(220, 100%, 50%)"]
plotly_figure = go.Figure(
    [go.Bar(x=["x", "y"], y=[1, 2], name="a"), go.Bar(x=["x", "y"], y=[2, 1], name="b")]
)
chart_scopes: list[tuple[str, ThemeConfig | None]] = [
    ("container_theme_chart_palette", {"chart_categorical_colors": chart_palette}),
    ("container_theme_chart_default", None),
]
with st.container(border=True, key="container_theme_chart_compare"):
    for column, (key, chart_theme) in zip(st.columns(2), chart_scopes, strict=True):
        with column, st.container(theme=chart_theme, key=key):
            st.bar_chart(chart_df, height=150)
            st.plotly_chart(plotly_figure, height=250, key=f"{key}_plotly")

# A scope's palette can change on a rerun while its charts stay mounted.
if st.checkbox("Change chart palette", key="container_theme_chart_rerun_toggle"):
    rerun_palette = ["#b91c1c", "#0e7490"]
else:
    rerun_palette = ["#15803d", "#7c3aed"]
with st.container(
    theme={"chart_categorical_colors": rerun_palette},
    key="container_theme_chart_rerun",
):
    st.bar_chart(chart_df, height=150)
    st.plotly_chart(plotly_figure, height=250, key="container_theme_chart_rerun_plotly")

# Toolbars of elements at the top of a scroll container must not be clipped.
# Appended at the end so it does not shift the snapshotted containers above.
with st.container(height=300, key="container_with_toolbars"):
    st.dataframe(chart_df, key="container_toolbar_df")
    for i in range(10):
        st.markdown(f"Toolbar row {i}")
