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

from __future__ import annotations

import altair as alt
import numpy as np
import numpy.typing as npt
import pandas as pd
import plotly.express as px
import pydeck as pdk

import streamlit as st

with st.container(
    horizontal=True,
    border=True,
    horizontal_alignment="left",
    key="container-horizontal-align-left",
):
    st.html('<div style="background:lightblue;">One</div>', width="content")
    st.html('<div style="background:lightblue;">Two</div>', width="content")
    st.html('<div style="background:lightblue;">Three</div>', width="content")

with st.container(
    horizontal=True,
    border=True,
    horizontal_alignment="center",
    key="container-horizontal-align-center",
):
    st.html('<div style="background:lightblue;">One</div>', width="content")
    st.html('<div style="background:lightblue;">Two</div>', width="content")
    st.html('<div style="background:lightblue;">Three</div>', width="content")

with st.container(
    horizontal=True,
    border=True,
    horizontal_alignment="right",
    key="container-horizontal-align-right",
):
    st.html('<div style="background:lightblue;">One</div>', width="content")
    st.html('<div style="background:lightblue;">Two</div>', width="content")
    st.html('<div style="background:lightblue;">Three</div>', width="content")

with st.container(
    horizontal=True,
    border=True,
    horizontal_alignment="distribute",
    key="container-horizontal-align-distribute",
):
    st.html('<div style="background:lightblue;">One</div>', width="content")
    st.html('<div style="background:lightblue;">Two</div>', width="content")
    st.html('<div style="background:lightblue;">Three</div>', width="content")

with st.container(
    horizontal=True,
    border=True,
    vertical_alignment="top",
    key="container-horizontal-vertical-align-top",
):
    st.container(border=True, height=70)
    st.container(border=True, height=125)
    st.container(border=True, height=25)

with st.container(
    horizontal=True,
    border=True,
    vertical_alignment="center",
    key="container-horizontal-vertical-align-center",
):
    st.container(border=True, height=70)
    st.container(border=True, height=125)
    st.container(border=True, height=25)

with st.container(
    horizontal=True,
    border=True,
    vertical_alignment="bottom",
    key="container-horizontal-vertical-align-bottom",
):
    st.container(border=True, height=70)
    st.container(border=True, height=125)
    st.container(border=True, height=25)

with st.container(
    horizontal=False,
    border=True,
    vertical_alignment="top",
    height=300,
    key="container-vertical-vertical-align-top",
):
    st.html('<div style="background:lightblue;">One</div>')
    st.html('<div style="background:lightblue;">Two</div>')
    st.html('<div style="background:lightblue;">Three</div>')

with st.container(
    horizontal=False,
    border=True,
    vertical_alignment="center",
    height=300,
    key="container-vertical-vertical-align-center",
):
    st.html('<div style="background:lightblue;">One</div>')
    st.html('<div style="background:lightblue;">Two</div>')
    st.html('<div style="background:lightblue;">Three</div>')

with st.container(
    horizontal=False,
    border=True,
    vertical_alignment="bottom",
    height=300,
    key="container-vertical-vertical-align-bottom",
):
    st.html('<div style="background:lightblue;">One</div>')
    st.html('<div style="background:lightblue;">Two</div>')
    st.html('<div style="background:lightblue;">Three</div>')

with st.container(
    horizontal=False,
    border=True,
    vertical_alignment="distribute",
    height=300,
    key="container-vertical-vertical-align-distribute",
):
    st.html('<div style="background:lightblue;">One</div>')
    st.html('<div style="background:lightblue;">Two</div>')
    st.html('<div style="background:lightblue;">Three</div>')

with st.container(
    horizontal=False,
    border=True,
    horizontal_alignment="left",
    key="container-vertical-horizontal-align-left",
):
    st.html('<div style="background:lightblue;">One</div>', width="content")
    st.html('<div style="background:lightblue;">Two</div>', width="content")
    st.html('<div style="background:lightblue;">Three</div>', width="content")

with st.container(
    horizontal=False,
    border=True,
    horizontal_alignment="center",
    key="container-vertical-horizontal-align-center",
):
    st.html('<div style="background:lightblue;">One</div>', width="content")
    st.html('<div style="background:lightblue;">Two</div>', width="content")
    st.html('<div style="background:lightblue;">Three</div>', width="content")

with st.container(
    horizontal=False,
    border=True,
    horizontal_alignment="right",
    key="container-vertical-horizontal-align-right",
):
    st.html('<div style="background:lightblue;">One</div>', width="content")
    st.html('<div style="background:lightblue;">Two</div>', width="content")
    st.html('<div style="background:lightblue;">Three</div>', width="content")

with st.container(
    horizontal_alignment="center",
    key="container-horizontal-centered-elements",
    border=True,
):
    df = pd.DataFrame(
        {
            "x": list(range(3)),
            "y": [i * i for i in range(3)],
        }
    )
    img: npt.NDArray[np.int64] = np.repeat(0, 2500).reshape(50, 50)
    st.image(img)
    st.dataframe(
        df,
        width="content",
    )
    st.bar_chart(df, x="x", y="y", width="content")

with st.container(horizontal=True, key="container-horizontal-stretch-height"):
    with st.container(border=True, key="stretch-height-tallest"):
        for line in range(6):
            st.write(f"Line {line}")
    with st.container(border=True, height="stretch", key="stretch-height-card"):
        st.write("Stretch card")
    st.metric("Stretch metric", "42", border=True, height="stretch")
    with st.container(border=True, key="stretch-height-content-card"):
        st.write("Content card")

# The tallest card must be taller than the default chart height, which a
# stretch chart uses as its minimum in a content-height row.
with st.container(horizontal=True, key="container-horizontal-stretch-height-data"):
    with st.container(border=True, key="stretch-height-data-tallest"):
        for line in range(10):
            st.write(f"Line {line}")
    st.line_chart(df, x="x", y="y", height="stretch")
    st.dataframe(df, height="stretch")

with st.container(horizontal=True, key="container-horizontal-stretch-height-input"):
    with st.container(border=True, key="stretch-height-input-tallest"):
        for line in range(6):
            st.write(f"Line {line}")
    st.text_area("Stretch text area", height="stretch", width=200)

with st.container(
    horizontal=True,
    vertical_alignment="bottom",
    key="container-horizontal-bottom-checkboxes",
):
    st.text_input("Bottom-aligned input")
    st.checkbox("Bottom-aligned checkbox")
    st.toggle("Bottom-aligned toggle")

with st.container(horizontal=True, key="container-horizontal-top-checkboxes"):
    st.text_input("Top-aligned input")
    st.checkbox("Top-aligned checkbox")

# Without a taller sibling, a stretch chart uses its default height.
with st.container(horizontal=True, key="container-horizontal-stretch-chart-fallback"):
    st.line_chart(df, x="x", y="y", height="stretch")
    st.button("Chart neighbor")

with st.container(horizontal=True, key="container-horizontal-content-width-chart"):
    st.line_chart(df, x="x", y="y", width="content", height="stretch")
    st.button("Content-width chart neighbor")

with st.container(
    horizontal=True, key="container-horizontal-content-width-pixel-height-chart"
):
    st.line_chart(df, x="x", y="y", width="content", height=200)
    st.button("Pixel-height chart neighbor")

with st.container(horizontal=True, key="container-horizontal-stretch-plotly-fallback"):
    # 320 is not Plotly's 450px default, so the test can tell them apart.
    plotly_figure = px.line(df, x="x", y="y")
    plotly_figure.update_layout(height=320)
    st.plotly_chart(plotly_figure, height="stretch")
    st.button("Plotly neighbor")

# A multi-view chart has no single height to fall back to. In a content-height
# row it must stay empty instead of reserving one panel and painting the rest
# over the elements below.
_vconcat_spec = {
    "vconcat": [
        {
            "mark": "bar",
            "encoding": {
                "x": {"field": "x", "type": "quantitative"},
                "y": {"field": "y", "type": "quantitative"},
            },
        },
        {
            "mark": "line",
            "encoding": {
                "x": {"field": "x", "type": "quantitative"},
                "y": {"field": "y", "type": "quantitative"},
            },
        },
    ]
}
with st.container(horizontal=True, key="container-horizontal-stretch-composition"):
    st.vega_lite_chart(df, _vconcat_spec, height="stretch")
    st.button("Composition neighbor")

with st.container(key="below-stretch-composition"):
    st.markdown("Below the composition")

# In a container with a definite height, stretch charts shrink to fit their
# siblings instead of claiming their default height.
with st.container(height=300, border=True, key="fixed-card-title-and-chart"):
    st.subheader("Revenue")
    st.line_chart(df, x="x", y="y", height="stretch")

with st.container(horizontal=True, height=250, key="fixed-row-stretch-kpi-cards"):
    for index in range(2):
        with st.container(
            border=True, height="stretch", key=f"stretch-kpi-card-{index}"
        ):
            st.metric(f"KPI {index}", index)
            st.line_chart(df, x="x", y="y", height="stretch")

with st.container(key="fixed-tabs-title-and-chart"):
    with st.tabs(["Revenue tab"], height=300)[0]:
        st.subheader("Revenue")
        st.line_chart(df, x="x", y="y", height="stretch")

# Vega renders parameter-binding controls inside the chart, below the plot.
bindings_chart = (
    alt.Chart(df)
    .mark_line()
    .encode(x="x", y="y")
    .add_params(
        alt.param(
            name="line_width",
            value=2,
            bind=alt.binding_range(min=1, max=5, step=1, name="Line width"),
        )
    )
)
with st.container(height=300, border=True, key="fixed-card-chart-with-bindings"):
    st.altair_chart(bindings_chart, height="stretch")

# Without a definite parent height, a stretch dataframe keeps its default
# height as a minimum. In a definite-height card, it shrinks to fit below the
# title.
tall_df = pd.DataFrame({"a": range(40), "b": range(40)})
with st.container(key="stretch-dataframe-plain"):
    st.dataframe(tall_df, height="stretch")

dataframe_column, chart_column = st.columns(2)
with dataframe_column.container(
    border=True, height="stretch", key="stretch-dataframe-card"
):
    st.dataframe(tall_df, height="stretch")
with chart_column.container(border=True, height="stretch", key="stretch-chart-card"):
    st.line_chart(df, x="x", y="y", height="stretch")

with st.container(height=300, border=True, key="fixed-card-title-and-dataframe"):
    st.subheader("Orders")
    st.dataframe(tall_df, height="stretch")

tall_card = st.toggle("Tall card", value=True)
with st.container(horizontal=True, key="container-horizontal-stretch-chart-shrink"):
    with st.container(border=True, key="stretch-chart-shrink-card"):
        for line in range(12 if tall_card else 2):
            st.write(f"Line {line}")
    st.line_chart(df, x="x", y="y", height="stretch")

# Stretch containers and forms grow to fit content taller than their
# fixed-height parent, while stretch tabs scroll inside their panel.
with st.container(height=250, key="fixed-parent-stretch-form"):
    with st.form("stretch_form", height="stretch"):
        for index in range(5):
            st.text_input(f"Form input {index}")
        st.form_submit_button("Submit")

with st.container(horizontal=True, height=250, key="fixed-row-stretch-card"):
    with st.container(border=True, height="stretch", key="stretch-card-overflow"):
        for line in range(12):
            st.write(f"Line {line}")
    st.write("Side")

with st.container(height=250, key="fixed-parent-stretch-tabs"):
    stretch_tabs = st.tabs(["Tab A", "Tab B"], height="stretch")
    with stretch_tabs[0]:
        for line in range(12):
            st.write(f"Tab line {line}")

# Short stretch blocks still fill the fixed parent. A stretch code block
# scrolls inside the card instead of growing it to the full source.
with st.container(height=250, key="fixed-parent-short-stretch-form"):
    with st.form("short_stretch_form", height="stretch"):
        st.text_input("Short form input")

with st.container(height=250, key="fixed-parent-short-stretch-card"):
    with st.container(border=True, height="stretch", key="short-stretch-card"):
        st.write("One line")

with st.container(height=300, key="fixed-parent-stretch-code"):
    with st.container(border=True, height="stretch", key="stretch-code-card"):
        st.code("\n".join(str(line) for line in range(80)), height="stretch")

with st.container(horizontal=True, key="container-horizontal-stretch-graphviz"):
    st.graphviz_chart(
        "digraph { run -> intr; intr -> runbl; runbl -> run }", height="stretch"
    )
    st.button("Graph neighbor")

with st.container(
    horizontal=True,
    vertical_alignment="distribute",
    key="container-horizontal-distribute-text-area",
):
    st.text_area("Distribute text area")
    with st.container(border=True):
        for line in range(8):
            st.write(f"Line {line}")

# Without a definite parent height, a stretch map and skeleton keep their
# default heights as a minimum and still grow to match a taller sibling. In a
# definite-height card, they shrink to fit below the title. The deck has no
# base map, so it loads no tiles.
deck = pdk.Deck(
    map_provider=None,
    initial_view_state=pdk.ViewState(latitude=37.76, longitude=-122.4, zoom=11),
    layers=[
        pdk.Layer(
            "ScatterplotLayer",
            data=pd.DataFrame({"lat": [37.76], "lon": [-122.4]}),
            get_position="[lon, lat]",
            get_radius=500,
        )
    ],
)
with st.container(key="stretch-map-and-skeleton-plain"):
    st.pydeck_chart(deck, height="stretch")
    st.skeleton(height="stretch")

map_column, skeleton_column = st.columns(2)
with map_column.container(border=True, height="stretch", key="stretch-map-card"):
    st.pydeck_chart(deck, height="stretch")
with skeleton_column.container(
    border=True, height="stretch", key="stretch-skeleton-card"
):
    st.skeleton(height="stretch")

with st.container(height=300, border=True, key="fixed-card-title-and-map"):
    st.subheader("Stores")
    st.pydeck_chart(deck, height="stretch")
with st.container(height=100, border=True, key="fixed-card-title-and-skeleton"):
    st.markdown("Loading")
    st.skeleton(height="stretch")

# Only one 160px metric fits per line, so each metric wraps onto its own line. In the
# fixed-height card, the wrapped lines share the height of the stretch row.
content_row_column, stretch_row_column, _ = st.columns(3)
with content_row_column.container(horizontal=True, key="wrapped-content-row"):
    for index in range(3):
        st.metric(f"Metric {index}", index, border=True, width=160, height="stretch")
with stretch_row_column.container(height=600, key="fixed-card-wrapped-stretch-row"):
    with st.container(horizontal=True, height="stretch", key="wrapped-stretch-row"):
        for index in range(3):
            st.metric(
                f"Metric {index}", index, border=True, width=160, height="stretch"
            )

# One line on a wide screen. On a narrow screen, the chart wraps onto its own line,
# and the metric lines below use up the height.
with st.container(height=200, key="fixed-card-squeezed-chart"):
    with st.container(horizontal=True, height="stretch"):
        st.line_chart(df, x="x", y="y", width=180, height="stretch")
        for index in range(3):
            st.metric(f"Metric {index}", index, border=True, width=140)
