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

import streamlit as st

with st.container(
    horizontal=True,
    border=True,
    key="container-horizontal-basic",
):
    st.html(
        '<div style="background:lightblue">Hello</div>',
        width=300,
    )
    st.html(
        '<div style="background:lightblue">World</div>',
        width=300,
    )

with st.container(horizontal=False, border=True, key="container-vertical-basic"):
    st.html(
        '<div style="background:lightblue">Hello</div>',
        width="stretch",
    )
    st.html(
        '<div style="background:lightblue">World</div>',
        width="stretch",
    )

# # Horizontal layout with a fixed-width element
with st.container(
    horizontal=True,
    border=True,
    key="container-horizontal-fixed-width-and-stretch-element",
):
    st.html(
        '<div style="background:lightyellow">Fixed width element (400px)</div>',
        width=400,
    )
    st.html(
        '<div style="background:lightblue">Stretch width element</div>',
        width="stretch",
    )

# Horizontal layout with a fixed-height element
with st.container(
    horizontal=True,
    border=True,
    key="container-horizontal-fixed-height-element",
):
    with st.container(height=500, border=True):
        st.write("Fixed 500px height container")
    with st.container(border=True):
        st.write("Default height container")

# Vertical layout with a fixed-width element
with st.container(
    horizontal=False,
    key="container-vertical-fixed-width-and-stretch-element",
    border=True,
):
    st.html(
        '<div style="background:lightyellow">Fixed width element (500px)</div>',
        width=500,
    )
    st.html(
        '<div style="background:lightblue">Stretch width element</div>',
        width="stretch",
    )

# Vertical layout with a fixed-height element
with st.container(
    horizontal=False, border=True, key="container-vertical-fixed-height-element"
):
    with st.container(height=500, border=True):
        st.write("Fixed 500px height container")
    with st.container(border=True):
        st.write("Default height container")

_TOOLBAR_LABELS = ("Edit", "Duplicate", "Archive", "Delete", "Export", "Share")

# Horizontal no-wrap container: elements stay in a single row and the container
# scrolls horizontally when they don't fit (fixed width forces the overflow).
with st.container(
    horizontal=True,
    wrap=False,
    border=True,
    width=300,
    key="container-horizontal-no-wrap",
):
    for label in _TOOLBAR_LABELS:
        st.button(label, key=f"no-wrap-{label}")

# Horizontal wrapping container with the same content for comparison: elements
# wrap onto additional rows instead of scrolling.
with st.container(
    horizontal=True,
    wrap=True,
    border=True,
    width=300,
    key="container-horizontal-wrap",
):
    for label in _TOOLBAR_LABELS:
        st.button(label, key=f"wrap-{label}")

# Horizontal no-wrap container with stretch-width elements: they keep a usable
# width, so the container scrolls.
with st.container(
    horizontal=True, wrap=False, width=300, key="container-horizontal-no-wrap-stretch"
):
    st.subheader("Metrics and filters")
    st.write("Text next to elements that don't shrink")
    for i in range(4):
        st.metric(f"Metric {i}", "12,345", "+3%", border=True)
    for i in range(2):
        st.text_input(f"Input {i}", key=f"no-wrap-input-{i}")

# Same with right-aligned elements, which overflow to the right and not to the left.
with st.container(
    horizontal=True,
    wrap=False,
    width=300,
    horizontal_alignment="right",
    key="container-horizontal-no-wrap-right",
):
    for i in range(4):
        st.metric(f"Right {i}", "12,345", border=True)

# Same with a fixed height, which leaves no space for more lines in print.
with st.container(
    horizontal=True,
    wrap=False,
    width=300,
    height=150,
    key="container-horizontal-no-wrap-fixed-height",
):
    for i in range(4):
        with st.container(border=True, height="stretch"):
            st.write(f"Box {i}")

# Content-width no-wrap container: it is wide enough for the minimum widths of its
# blocks, although their content is narrower.
with st.container(
    horizontal=True,
    wrap=False,
    width="content",
    key="container-horizontal-no-wrap-content-width",
):
    for i in range(2):
        with st.container(border=True, key=f"no-wrap-content-width-box-{i}"):
            st.write("A")
    with st.tabs(["A", "B"])[0]:
        st.write("A")

# No-wrap container that is narrower than the minimum width of the tabs.
with (
    st.container(
        horizontal=True, wrap=False, width=180, key="container-horizontal-no-wrap-tabs"
    ),
    st.tabs(["First tab", "Second tab", "Third tab"])[0],
):
    st.write("Tab content")
