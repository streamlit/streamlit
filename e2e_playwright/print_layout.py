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

import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk

import streamlit as st

# An int sets the sidebar width in pixels, wider than the printed minimum.
st.set_page_config(initial_sidebar_state=480)

with st.sidebar:
    st.text("Sidebar filter")
    st.markdown("Sidebar_label_without_any_spaces_that_could_wrap_onto_lines")
    st.metric("Sidebar metric", "1,234,567,890", "12%")
    st.bar_chart(pd.DataFrame({"value": [4, 2, 3]}), height=160)
    st.dataframe(
        pd.DataFrame({f"column {index}": [index * 100] for index in range(8)}),
        hide_index=True,
    )

left, right = st.columns(2)
with left:
    with st.container(key="plain"):
        st.markdown("Plain column")
with right:
    with st.container(border=True, key="bordered"):
        st.markdown("Bordered column")

with st.container(key="metric_row"):
    for index, column in enumerate(st.columns(4, border=True)):
        column.metric(f"Metric {index}", f"{index * 1000:,}", f"{index}%")

with st.container(border=True, key="chart_card"):
    st.markdown("Chart card")
    st.line_chart(pd.DataFrame({"value": [3, 1, 2]}), height=160)

with st.container(horizontal_alignment="center", key="centered"):
    st.markdown("Centered line")

with st.container(horizontal_alignment="center", key="centered_chart"):
    st.bar_chart(pd.DataFrame({"value": [2, 1, 3]}), height=160)

st.markdown("After the centered chart")

with st.container(height=120, vertical_alignment="center", key="vertically_centered"):
    st.markdown("Vertically centered")

with (
    st.container(height=200, key="stretch_parent"),
    st.container(height="stretch", vertical_alignment="center", key="stretch_centered"),
):
    st.markdown("Stretch centered")

with st.expander("Chart expander", expanded=True):
    st.bar_chart(pd.DataFrame({"value": [3, 2, 1]}), height=160)

st.markdown("After the expander chart")

with st.container(key="chart_row_group"):
    with st.container(key="chart_row"):
        chart_column, second_column = st.columns(2)
        with chart_column:
            st.bar_chart(pd.DataFrame({"value": [1, 3, 2]}), height=160)
        with second_column:
            st.line_chart(pd.DataFrame({"value": [2, 1, 3]}), height=160)

    st.markdown("After the chart row")

with st.container(key="metric_extras"):
    content_column, chart_column = st.columns(2, border=True)
    content_column.metric(
        "Content width",
        "123,456,789,012,345,678,901,234,567,890",
        "12%",
        width="content",
    )
    chart_column.metric(
        "Sparkline", "42", "3%", chart_data=[1, 5, 2, 6, 3, 7, 4], chart_type="area"
    )

with st.container(key="plotly_row"):
    plotly_column, text_column = st.columns(2)
    plotly_column.plotly_chart(
        go.Figure(go.Bar(x=["a", "b", "c"], y=[1, 3, 2])), height=200
    )
    text_column.markdown("Beside the Plotly chart")

st.markdown("After the Plotly row")

with st.container(key="echarts_row"):
    echarts_column, echarts_text_column = st.columns(2)
    with echarts_column:
        st.echarts_chart(
            {
                "xAxis": {"type": "category", "data": ["a", "b", "c"]},
                "yAxis": {"type": "value"},
                "series": [{"type": "bar", "data": [2, 1, 3]}],
                "animation": False,
            },
            height=200,
        )
    echarts_text_column.markdown("Beside the ECharts chart")

st.markdown("After the ECharts row")

with st.container(key="deck_row"):
    deck_column, deck_text_column = st.columns(2)
    deck_column.pydeck_chart(
        pdk.Deck(
            map_style=None,
            initial_view_state=pdk.ViewState(latitude=37.76, longitude=-122.4, zoom=11),
            layers=[
                pdk.Layer(
                    "ScatterplotLayer",
                    data=pd.DataFrame({"lat": [37.76], "lon": [-122.4]}),
                    get_position="[lon, lat]",
                    get_radius=200,
                    get_fill_color=[255, 0, 0],
                )
            ],
        ),
        height=200,
    )
    deck_text_column.markdown("Beside the DeckGL chart")

st.markdown("After the DeckGL row")

with st.container(key="content_height_chart_row"):
    content_chart_column, content_text_column = st.columns(2, border=True)
    content_chart_column.bar_chart(pd.DataFrame({"value": [3, 1, 2]}))
    content_text_column.markdown("Beside the content-height chart")

with st.container(horizontal=True, height=180, key="horizontal_chart"):
    st.bar_chart(pd.DataFrame({"value": [2, 3, 1]}), height=160)
    with st.container():
        st.markdown("Beside the horizontal chart")

st.markdown("After the horizontal chart")

st.markdown(
    """
    <style>
    .st-key-fixed_height_chart_row {
        background: linear-gradient(
            to right,
            #1010f0 0 44px,
            transparent 44px 72px,
            #00b83f 72px 108px,
            transparent 108px
        );
        forced-color-adjust: none;
        print-color-adjust: exact;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

with st.container(height=420, key="fixed_height_chart_row"):
    fixed_left, fixed_right = st.columns(2)
    fixed_left.bar_chart(pd.DataFrame({"value": [3, 1, 2]}), height=160)
    fixed_right.dataframe(
        pd.DataFrame({"name": ["a", "b"], "value": [1, 2]}),
        hide_index=True,
        height=160,
    )
    st.area_chart(pd.DataFrame({"value": [2, 3, 1]}), height="stretch")

st.markdown("After the fixed-height chart row")

with st.container(key="fixed_height_cards_row"):
    fixed_card_left, fixed_card_right = st.columns(2)
    with fixed_card_left:
        with st.container(height=220, border=True, key="fixed_height_card_left"):
            st.bar_chart(pd.DataFrame({"value": [2, 1, 3]}), height=160)
    with fixed_card_right:
        with st.container(height=220, border=True, key="fixed_height_card_right"):
            st.line_chart(pd.DataFrame({"value": [1, 3, 2]}), height=160)

st.markdown("After the fixed-height cards row")

with st.container(key="page_links"):
    st.page_link("http://www.example.com", label="First page link")
    st.page_link("http://www.example.com", label="Second page link")
    st.markdown("After the page links")

with st.container(horizontal=True, key="horizontal_buttons"):
    st.button("First button")
    st.button("Second button")

with st.container(horizontal=True, height=180, key="horizontal_stretch_chart"):
    st.bar_chart(pd.DataFrame({"value": [1, 2, 3]}), height="stretch")
    st.line_chart(pd.DataFrame({"value": [3, 2, 1]}), height=120)
    st.plotly_chart(go.Figure(go.Bar(x=["a", "b", "c"], y=[2, 1, 3])), height="stretch")

st.markdown("After the horizontal stretch chart")

with st.container(key="hidden_chart_row"):
    tab_column, expander_column = st.columns(2)
    with tab_column:
        visible_tab, hidden_tab = st.tabs(["Visible tab", "Hidden tab"])
        visible_tab.markdown("Visible tab text")
        hidden_tab.bar_chart(pd.DataFrame({"value": [1, 2, 3]}), height=160)
    with expander_column, st.expander("Closed expander"):
        st.line_chart(pd.DataFrame({"value": [3, 2, 1]}), height=160)

with st.container(key="table_row"):
    table_column, text_column = st.columns(2)
    table_column.table(pd.DataFrame({"name": ["a", "b"], "value": [1, 2]}))
    text_column.markdown("Beside the table")

# A grid.cell() fills its content-height row and keeps flex in print, like a
# column.
grid_cell_grid = st.grid(2, key="grid_cell_chart")
with grid_cell_grid.cell():
    st.bar_chart(pd.DataFrame({"value": [2, 3, 1]}), height=160)
    st.markdown("Below the grid cell chart")
grid_cell_grid.markdown("Beside the grid cell chart")

st.markdown("After the grid cell chart")

with st.container(horizontal=True, height=180, key="horizontal_stretch_echarts"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["a", "b", "c"]},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "data": [3, 1, 2]}],
            "animation": False,
        },
        height="stretch",
    )
    st.markdown("Beside the stretch ECharts chart")

st.markdown("After the horizontal stretch ECharts chart")
