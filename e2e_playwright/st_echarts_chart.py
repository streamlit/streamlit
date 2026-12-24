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

"""E2E app script for st.echarts_chart.

Charts that are targeted individually below are wrapped in
``st.container(key=...)`` so a single locator reaches the chart together with
the surrounding element, and so the locators stay stable for charts rendered
without a ``key`` of their own.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from typing import Any

import numpy as np
import pandas as pd

import streamlit as st

# Seed the RNG so any generated data is deterministic across runs.
np.random.seed(0)

if "echarts_script_runs" not in st.session_state:
    st.session_state.echarts_script_runs = 0
st.session_state.echarts_script_runs += 1

# ECharts plays entry animations on init, which makes canvas snapshots
# non-deterministic. Disable animations for the display charts we render.
_NO_ANIM: dict[str, Any] = {"animation": False}

# Keep charts short so snapshots aren't clipped by the app header.
_HEIGHT = 300


class _FakeEChart:
    """A minimal pyecharts-like object that exposes ``dump_options``.

    ``st.echarts_chart`` detects pyecharts charts via duck typing (a callable
    ``dump_options`` method), so this stands in for pyecharts without importing
    it (pyecharts is not installed in this environment).
    """

    def __init__(self, spec: dict[str, Any]) -> None:
        self._spec = spec

    def dump_options(self) -> str:
        return json.dumps(self._spec)


# 1) Basic bar chart with the Streamlit theme (display only).
with st.container(key="c_basic_bar"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["A", "B", "C", "D", "E"]},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "data": [5, 20, 36, 10, 10]}],
            **_NO_ANIM,
        },
        key="basic_bar",
        height=_HEIGHT,
    )

# An unrelated widget: clicking it reruns the app. Used to verify that a
# display-only chart is not remounted / duplicated / reset by unrelated reruns.
# Do not write extra markdown here: inserting a block above later charts
# shifts them onto a fractional Y and makes snapshots 1px taller.
st.button("rerun helper")

# 2) A chart with theme=None (uses ECharts' built-in default theme; the spec is
#    left untouched).
st.echarts_chart(
    {
        "xAxis": {"type": "category", "data": ["A", "B", "C", "D", "E"]},
        "yAxis": {"type": "value"},
        "series": [{"type": "bar", "data": [10, 22, 28, 15, 30]}],
        **_NO_ANIM,
    },
    theme=None,
    key="none_theme",
    height=_HEIGHT,
)

# 3) Multi-series line chart with a tooltip and a legend (themed defaults).
with st.container(key="c_line_multi"):
    st.echarts_chart(
        {
            "tooltip": {"trigger": "axis"},
            "legend": {"data": ["Revenue", "Cost"]},
            "xAxis": {"type": "category", "data": ["Q1", "Q2", "Q3", "Q4"]},
            "yAxis": {"type": "value"},
            "series": [
                {"name": "Revenue", "type": "line", "data": [820, 932, 901, 934]},
                {"name": "Cost", "type": "line", "data": [500, 610, 550, 700]},
            ],
            **_NO_ANIM,
        },
        key="line_multi",
        height=_HEIGHT,
    )

# 4) A gauge chart (a chart type not available in Plotly/Vega).
with st.container(key="c_gauge"):
    st.echarts_chart(
        {
            "series": [
                {
                    "type": "gauge",
                    "progress": {"show": True},
                    "detail": {"formatter": "{value}%"},
                    "data": [{"value": 72, "name": "Utilization"}],
                }
            ],
            **_NO_ANIM,
        },
        key="gauge",
        height=_HEIGHT,
    )

# 4b) A radar chart (a non-cartesian coordinate system). Guards against the
#     radar split-area / axis-name theming regressing in dark mode.
with st.container(key="c_radar"):
    st.echarts_chart(
        {
            "legend": {"data": ["Allocated", "Actual"]},
            "radar": {
                "indicator": [
                    {"name": "Sales", "max": 6500},
                    {"name": "Admin", "max": 16000},
                    {"name": "Tech", "max": 30000},
                    {"name": "Support", "max": 38000},
                    {"name": "Dev", "max": 52000},
                    {"name": "Marketing", "max": 25000},
                ]
            },
            "series": [
                {
                    "type": "radar",
                    "data": [
                        {
                            "value": [4200, 3000, 20000, 35000, 50000, 18000],
                            "name": "Allocated",
                        },
                        {
                            "value": [5000, 14000, 28000, 26000, 42000, 21000],
                            "name": "Actual",
                        },
                    ],
                }
            ],
            **_NO_ANIM,
        },
        key="radar",
        height=_HEIGHT,
    )

# 5) A chart driven by a pandas DataFrame passed as dataset.source.
dataset_df = pd.DataFrame(
    {
        "product": ["Matcha", "Milk Tea", "Cocoa"],
        "2015": [43.3, 83.1, 86.4],
        "2016": [85.8, 73.4, 65.2],
    }
)
st.echarts_chart(
    {
        "legend": {},
        "tooltip": {},
        "dataset": {"source": dataset_df},
        "xAxis": {"type": "category"},
        "yAxis": {},
        "series": [{"type": "bar"}, {"type": "bar"}],
        **_NO_ANIM,
    },
    key="dataset_df",
    height=_HEIGHT,
)

# 5b) A dataset.source DataFrame with date, naive datetime, and NaN columns.
#     The frame ships as Arrow; dates must render as wall-clock labels in any
#     browser timezone, and "Show data" swaps the chart for a table of it.
arrow_dataset_df = pd.DataFrame(
    {
        "day": [dt.date(2020, 1, 1) + dt.timedelta(days=i) for i in range(5)],
        "ts": pd.date_range("2020-01-01 08:30", periods=5, freq="D"),
        "sales": [12, 20, 15, 8, 18],
        "cost": [5.5, 7.25, np.nan, 4.0, 6.75],
    }
)
with st.container(key="c_dataset_arrow"):
    st.echarts_chart(
        {
            "dataset": {"source": arrow_dataset_df},
            "xAxis": {"type": "category"},
            "yAxis": {"type": "value"},
            "series": [
                {"type": "bar", "encode": {"x": "day", "y": "sales"}},
                {"type": "line", "encode": {"x": "day", "y": "cost"}},
            ],
            **_NO_ANIM,
        },
        renderer="svg",
        key="dataset_arrow",
        height=_HEIGHT,
    )

# 6) A chart built from a JSON string input.
st.echarts_chart(
    json.dumps(
        {
            "xAxis": {"type": "category", "data": ["Mon", "Tue", "Wed", "Thu", "Fri"]},
            "yAxis": {"type": "value"},
            "series": [{"type": "line", "data": [120, 200, 150, 80, 70]}],
            **_NO_ANIM,
        }
    ),
    key="json_string",
    height=_HEIGHT,
)

# 7) A chart built from an inline pyecharts-like object (dump_options()).
st.echarts_chart(
    _FakeEChart(
        {
            "xAxis": {"type": "category", "data": ["Shirts", "Cardigans", "Chiffon"]},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "data": [40, 30, 20]}],
            **_NO_ANIM,
        }
    ),
    key="pyecharts_like",
    height=_HEIGHT,
)

# 8) A chart rendered with the SVG renderer (produces real DOM <svg> nodes).
with st.container(key="c_svg_renderer"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["A", "B", "C", "D"]},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "data": [8, 16, 24, 12]}],
            **_NO_ANIM,
        },
        renderer="svg",
        key="svg_renderer",
        height=_HEIGHT,
    )

# 9) Custom colors: an explicit series color that must survive Streamlit theming.
with st.container(key="c_custom_colors"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["A", "B", "C", "D"]},
            "yAxis": {"type": "value"},
            "series": [
                {
                    "type": "bar",
                    "data": [5, 20, 36, 10],
                    "itemStyle": {"color": "#ff00ff"},
                }
            ],
            **_NO_ANIM,
        },
        key="custom_colors",
        height=_HEIGHT,
    )

# 10) A chart with a dataZoom component (a mixed interaction component).
st.echarts_chart(
    {
        "xAxis": {"type": "category", "data": [str(i) for i in range(20)]},
        "yAxis": {"type": "value"},
        "dataZoom": [{"type": "slider", "start": 0, "end": 50}],
        "series": [{"type": "line", "data": [(i * 7) % 23 + 5 for i in range(20)]}],
        **_NO_ANIM,
    },
    key="datazoom",
    height=_HEIGHT,
)

# 11) A selection chart (a widget). Point selection is enabled in the spec via
#     `selectedMode`, with a `select` style so the selection is visible. A
#     single, chart-filling bar makes a point-click land reliably on the item.
selection_event = st.echarts_chart(
    {
        "xAxis": {"type": "category", "data": ["Selected"]},
        "yAxis": {"type": "value", "max": 100},
        "series": [
            {
                "type": "bar",
                "data": [100],
                "barWidth": "90%",
                "selectedMode": "multiple",
                "select": {"itemStyle": {"color": "#ff4b4b"}},
            }
        ],
        **_NO_ANIM,
    },
    key="selection_chart",
    on_select="rerun",
    height=_HEIGHT,
)
selection_groups = selection_event["selection"]["selected"]
selection_indices = selection_groups[0]["data_indices"] if selection_groups else []
st.write(f"echarts selection groups: {len(selection_groups)}")
st.write(f"echarts selection indices: {selection_indices}")

# 11b) A brush-selection chart. Rect brush is enabled via the toolbox; the E2E
#      test draws a box, checks persistence across rerun, then clears it.
brush_event = st.echarts_chart(
    {
        "toolbox": {
            "orient": "vertical",
            "left": 8,
            "top": "middle",
            "itemSize": 32,
            "feature": {"brush": {"type": ["rect"]}},
        },
        "brush": {
            "xAxisIndex": "all",
            "throttleType": "debounce",
            "throttleDelay": 0,
        },
        "grid": {
            "containLabel": True,
            "left": 56,
            "top": 24,
            "bottom": 32,
            "right": 16,
        },
        "xAxis": {"type": "category", "data": ["A", "B", "C", "D"]},
        "yAxis": {"type": "value", "max": 100},
        "series": [
            {
                "type": "bar",
                "data": [80, 80, 80, 80],
                "barWidth": "70%",
            }
        ],
        **_NO_ANIM,
    },
    key="brush_chart",
    on_select="rerun",
    height=_HEIGHT,
)
st.write(f"echarts brush areas: {len(brush_event['selection']['areas'])}")

# 12) A tooltip/label XSS payload: the data item name is an HTML/script payload.
#     Under theme="streamlit" it must render as escaped text and never execute.
_XSS_PAYLOAD = "<img src=x onerror=alert(1)>"
_XSS_LINES_PAYLOAD = "<img src=x onerror=alert(2)>"
with st.container(key="c_xss_chart"):
    st.echarts_chart(
        {
            # Give the generated HTML tooltip a stable locator for the E2E test.
            "tooltip": {"trigger": "item", "className": "echarts-xss-tooltip"},
            "xAxis": {"type": "category", "data": ["payload"]},
            "yAxis": {"type": "value", "max": 100},
            "series": [
                {
                    "type": "bar",
                    "barWidth": "90%",
                    "data": [{"value": 100, "name": _XSS_PAYLOAD}],
                    # SVG text makes it possible to positively assert that the
                    # payload is rendered literally instead of interpreted as HTML.
                    "label": {"show": True, "formatter": "{b}"},
                },
            ],
            "animation": False,
        },
        theme="streamlit",
        renderer="svg",
        key="xss_chart",
        height=_HEIGHT,
    )

# 12b) The echarts@^6.1.0 advisory is in the ``series.type="lines"`` tooltip
#      path; exercise it on its own chart so hover cannot hit a bar instead.
with st.container(key="c_xss_lines_chart"):
    st.echarts_chart(
        {
            "tooltip": {
                "trigger": "item",
                "className": "echarts-xss-lines-tooltip",
            },
            "xAxis": {"type": "value", "min": 0, "max": 100, "show": False},
            "yAxis": {"type": "value", "min": 0, "max": 100, "show": False},
            "series": [
                {
                    "type": "lines",
                    "coordinateSystem": "cartesian2d",
                    "polyline": True,
                    "lineStyle": {"width": 24, "opacity": 1},
                    "data": [
                        {
                            "coords": [[0, 0], [100, 100]],
                            "name": _XSS_LINES_PAYLOAD,
                        }
                    ],
                },
            ],
            "animation": False,
        },
        theme="streamlit",
        renderer="svg",
        key="xss_lines_chart",
        height=_HEIGHT,
    )

# 13) A display-only chart inside a collapsed expander (remount scenario).
with st.expander("Chart in expander", expanded=False):
    with st.container(key="c_expander_chart"):
        st.echarts_chart(
            {
                "xAxis": {"type": "category", "data": ["A", "B", "C"]},
                "yAxis": {"type": "value"},
                "series": [{"type": "bar", "data": [12, 24, 18]}],
                **_NO_ANIM,
            },
            key="expander_chart",
            height=_HEIGHT,
        )

# 14) A selection chart inside a form. ``clear_on_submit=True`` so submit
#     delivers the pending selection and then clears the overlay (Python still
#     reports the last submitted value until the next submit).
with st.form("echarts_form", clear_on_submit=True):
    form_event = st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["Selected"]},
            "yAxis": {"type": "value", "max": 100},
            "series": [
                {
                    "type": "bar",
                    "data": [100],
                    "barWidth": "90%",
                    "selectedMode": "multiple",
                }
            ],
            **_NO_ANIM,
        },
        key="form_selection_chart",
        on_select="rerun",
        height=_HEIGHT,
    )
    st.form_submit_button("Submit selection")
st.write(f"echarts form groups: {len(form_event['selection']['selected'])}")
# Keep this out of the first block so chart snapshots stay 300px tall.
st.write(f"echarts script runs: {st.session_state.echarts_script_runs}")

# Stretch height outside a sized parent: the chart must still get the 350px
# content-height floor so ECharts can initialize.
with st.container(key="c_stretch_height"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["A", "B", "C"]},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "data": [12, 24, 18]}],
            **_NO_ANIM,
        },
        key="stretch_height",
        height="stretch",
    )

# Accessible-name scenarios (labeled, unlabeled, and alt overriding an author
# description). One E2E test covers all three.
with st.container(key="c_echarts_alt"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["A", "B", "C"]},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "data": [12, 24, 18]}],
            **_NO_ANIM,
        },
        key="echarts_alt",
        height=_HEIGHT,
        alt="Bar chart of categories A, B, and C",
    )

with st.container(key="c_echarts_no_alt"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["A", "B", "C"]},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "data": [12, 24, 18]}],
            **_NO_ANIM,
        },
        key="echarts_no_alt",
        height=_HEIGHT,
    )

with st.container(key="c_echarts_alt_overrides_description"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["A", "B", "C"]},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "data": [12, 24, 18]}],
            "aria": {"label": {"description": "Author ECharts description"}},
            **_NO_ANIM,
        },
        key="echarts_alt_overrides_description",
        height=_HEIGHT,
        alt="Streamlit alt overrides description",
    )

# A funnel with outside labels. Guards the stage separators (white by default
# in ECharts) and the themed outside label color.
with st.container(key="c_funnel"):
    st.echarts_chart(
        {
            "series": [
                {
                    "type": "funnel",
                    "data": [
                        {"name": "Leads", "value": 100},
                        {"name": "Qualified", "value": 70},
                        {"name": "Proposal", "value": 45},
                        {"name": "Won", "value": 30},
                    ],
                }
            ],
            **_NO_ANIM,
        },
        key="funnel",
        height=_HEIGHT,
    )

# Tooltip formatting without JavaScript. One item fills each chart, so hovering
# the chart center lands on it.
# - The template chart expands a ``{@[n]}`` placeholder, which ECharts expands
#   only in labels. Streamlit builds that HTML itself, so the cell also carries
#   an HTML payload that ``{@[3]}`` must print as text.
# - Its ``visualMap.dimension`` points at the value column, because it defaults
#   to the last column (the text payload) and would leave the cell undrawn.
# - The bar chart formats its value with the ``"dollar"`` number format.
_XSS_TEMPLATE_PAYLOAD = "<img src=x onerror=alert(3)>"
with st.container(key="c_tooltip_template"):
    st.echarts_chart(
        {
            "tooltip": {
                "trigger": "item",
                "className": "echarts-template-tooltip",
                "formatter": "{a} · {@[2]} sessions · {@[3]}",
            },
            "xAxis": {"type": "category", "data": ["11:00"]},
            "yAxis": {"type": "category", "data": ["Mon"]},
            "visualMap": {"min": 0, "max": 1000, "show": False, "dimension": 2},
            "series": [
                {
                    "type": "heatmap",
                    "name": "Mon",
                    "data": [[0, 0, 654, _XSS_TEMPLATE_PAYLOAD]],
                }
            ],
            **_NO_ANIM,
        },
        key="tooltip_template",
        height=_HEIGHT,
    )

# A pie series reads ``{@mrr}`` by the dataframe's column name. ECharts gives
# pie tooltips no dimension names (cartesian series such as the heatmap get
# them), so Streamlit reads them from the dataset.
with st.container(key="c_tooltip_pie_template"):
    st.echarts_chart(
        {
            "dataset": {"source": pd.DataFrame({"industry": ["Media"], "mrr": [40.1]})},
            "tooltip": {
                "trigger": "item",
                "className": "echarts-pie-template-tooltip",
            },
            "series": [
                {
                    "type": "pie",
                    "encode": {"itemName": "industry", "value": "mrr"},
                    "tooltip": {"formatter": "{b}: {@mrr} · {@[1]}"},
                }
            ],
            **_NO_ANIM,
        },
        key="tooltip_pie_template",
        height=_HEIGHT,
    )

with st.container(key="c_tooltip_value_format"):
    st.echarts_chart(
        {
            "tooltip": {
                "trigger": "item",
                "className": "echarts-value-format-tooltip",
                "valueFormatter": "dollar",
            },
            "xAxis": {"type": "category", "data": ["Revenue"]},
            "yAxis": {"type": "value", "max": 1300},
            "series": [{"type": "bar", "barWidth": "90%", "data": [1234.567]}],
            **_NO_ANIM,
        },
        key="tooltip_value_format",
        height=_HEIGHT,
    )

# A month of daily naive datetimes on a time axis. ECharts' own axis tooltip
# header prints "00:00:00" for daily data that spans less than about five
# months.
with st.container(key="c_daily_time_tooltip"):
    st.echarts_chart(
        {
            "dataset": {
                "source": pd.DataFrame(
                    {
                        "date": pd.date_range("2026-07-20", periods=30, freq="D"),
                        "sessions": np.arange(30) * 10 + 100,
                    }
                )
            },
            "xAxis": {"type": "time"},
            "yAxis": {"type": "value"},
            "tooltip": {"trigger": "axis", "className": "echarts-daily-tooltip"},
            "series": [{"type": "line", "name": "Sessions"}],
            **_NO_ANIM,
        },
        key="daily_time_tooltip",
        height=_HEIGHT,
    )

# An item tooltip that lists several dataframe columns through
# ``encode.tooltip``. The single symbol is large enough to cover the plot
# center, so hovering the chart opens its tooltip.
with st.container(key="c_encode_tooltip"):
    st.echarts_chart(
        {
            "dataset": {
                "source": pd.DataFrame(
                    {
                        "date": pd.to_datetime(["2026-01-02"]),
                        "pct": [0.045],
                        "size": [10_545_470.2],
                        "sha": ["aaa1111"],
                    }
                )
            },
            "xAxis": {"type": "time"},
            "yAxis": {"type": "value", "min": 0, "max": 0.09},
            "tooltip": {
                "trigger": "item",
                "className": "echarts-encode-tooltip",
                "valueFormatter": "percent",
            },
            "series": [
                {
                    "type": "scatter",
                    "symbolSize": 150,
                    "encode": {
                        "x": "date",
                        "y": "pct",
                        "tooltip": ["pct", "date", "sha"],
                    },
                }
            ],
            **_NO_ANIM,
        },
        key="encode_tooltip",
        height=_HEIGHT,
        renderer="svg",
    )

# Large-data defaults. The SVG renderer makes the drawn shapes countable: large
# mode draws a bar series as a few paths, and hidden line symbols draw nothing.
_dense_rng = np.random.default_rng(17)
_dense_bars = pd.DataFrame({"x": np.arange(2001), "y": _dense_rng.random(2001)})
_dense_line = pd.DataFrame(
    {
        "x": pd.date_range("2024-01-01", periods=2001, freq="min"),
        "y": np.cumsum(_dense_rng.standard_normal(2001)),
    }
)


def _dense_option(
    df: pd.DataFrame, series: dict[str, Any], x_type: str
) -> dict[str, Any]:
    return {
        "dataset": {"source": df},
        "xAxis": {"type": x_type},
        "yAxis": {"type": "value"},
        "series": [{"encode": {"x": "x", "y": "y"}, **series}],
        **_NO_ANIM,
    }


with st.container(key="c_dense_bar"):
    st.echarts_chart(
        _dense_option(_dense_bars, {"type": "bar"}, "value"),
        renderer="svg",
        height=_HEIGHT,
    )

with st.container(key="c_dense_bar_opt_out"):
    st.echarts_chart(
        _dense_option(_dense_bars, {"type": "bar", "large": False}, "value"),
        renderer="svg",
        height=_HEIGHT,
    )

with st.container(key="c_dense_line"):
    st.echarts_chart(
        {
            **_dense_option(_dense_line, {"type": "line"}, "time"),
            "tooltip": {"trigger": "axis", "className": "echarts-dense-tooltip"},
        },
        renderer="svg",
        height=_HEIGHT,
    )

with st.container(key="c_dense_line_opt_out"):
    st.echarts_chart(
        _dense_option(_dense_line, {"type": "line", "showSymbol": True}, "time"),
        renderer="svg",
        height=_HEIGHT,
    )

# Point selection on a dataset.source DataFrame: data_indices address that
# DataFrame's rows. Two full-height bars, one per half of the chart, so a click
# at 75% width lands on the second bar.
_selection_df = pd.DataFrame({"day": ["Mon", "Tue"], "sales": [100, 100]})
dataset_selection_event = st.echarts_chart(
    {
        "dataset": {"source": _selection_df},
        "xAxis": {"type": "category"},
        "yAxis": {"type": "value", "max": 100},
        "series": [{"type": "bar", "barWidth": "90%", "selectedMode": "multiple"}],
        **_NO_ANIM,
    },
    key="dataset_selection_chart",
    on_select="rerun",
    height=_HEIGHT,
)
_dataset_rows = [
    i
    for group in dataset_selection_event.selection.selected
    for i in group["data_indices"]
]
_selected_days = ", ".join(_selection_df.iloc[_dataset_rows]["day"]) or "none"
st.write(f"echarts dataset selection: {_selected_days}")

# A per-minute time axis in a narrow container. ECharts spaces time ticks by
# the data range, not the chart width, so the theme's `hideOverlap` default
# has to drop the labels that would collide.
_minutes = pd.DataFrame(
    {
        "minute": pd.date_range("2026-11-03 13:25", periods=30, freq="min"),
        "orders": np.arange(30) % 7 + 20,
    }
)
with st.container(key="c_narrow_time_axis", width=320):
    st.echarts_chart(
        {
            "dataset": {"source": _minutes},
            "xAxis": {"type": "time"},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "encode": {"x": "minute", "y": "orders"}}],
            **_NO_ANIM,
        },
        renderer="svg",
        height=_HEIGHT,
    )

# A default treemap. ECharts turns on wheel roam for treemaps unless the spec
# sets ``roam: false``.
with st.container(key="c_treemap"):
    st.echarts_chart(
        {
            "series": [
                {
                    "type": "treemap",
                    "data": [
                        {"name": "Alpha", "value": 40},
                        {"name": "Beta", "value": 30},
                        {"name": "Gamma", "value": 20},
                        {"name": "Delta", "value": 10},
                    ],
                }
            ],
            **_NO_ANIM,
        },
        height=_HEIGHT,
    )

# Layout defaults: a top legend moves below a centered title and subtitle, a
# treemap fills the chart above its breadcrumb, and a horizontal reference
# line keeps its end label inside the plot.
with st.container(key="c_title_top_legend"):
    st.echarts_chart(
        {
            "title": {"text": "Revenue", "subtext": "per quarter"},
            "legend": {"top": "top"},
            "xAxis": {"type": "category", "data": ["Q1", "Q2", "Q3", "Q4"]},
            "yAxis": {"type": "value"},
            "series": [
                {"name": "Revenue", "type": "line", "data": [820, 932, 901, 934]},
                {"name": "Cost", "type": "line", "data": [500, 610, 550, 700]},
            ],
            **_NO_ANIM,
        },
        height=_HEIGHT,
    )

with st.container(key="c_treemap_layout"):
    st.echarts_chart(
        {
            "series": [
                {
                    "type": "treemap",
                    "data": [
                        {"name": "vendor", "value": 60},
                        {"name": "app", "value": 25},
                        {"name": "lib", "value": 15},
                    ],
                }
            ],
            **_NO_ANIM,
        },
        height=_HEIGHT,
    )

with st.container(key="c_reference_lines"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["Q1", "Q2", "Q3", "Q4"]},
            "yAxis": {"type": "value"},
            "series": [
                {
                    "type": "line",
                    "data": [820, 932, 901, 934],
                    "markLine": {
                        "symbol": "none",
                        "label": {"formatter": "{b}"},
                        "data": [
                            {"yAxis": 750, "name": "target"},
                            {"type": "average", "name": "average"},
                            {"xAxis": "Q3", "name": "launch"},
                        ],
                    },
                }
            ],
            **_NO_ANIM,
        },
        height=_HEIGHT,
    )

# A heatmap with ECharts' default bottom-left vertical visualMap. The plot must
# leave room for the piece labels instead of drawing over them.
_cells = pd.DataFrame(
    [(str(x), str(y), (x * 7 + y * 3) % 10) for x in range(8) for y in range(5)],
    columns=["x", "y", "value"],
)
with st.container(key="c_piecewise_heatmap"):
    st.echarts_chart(
        {
            "dataset": {"source": _cells},
            "xAxis": {"type": "category"},
            "yAxis": {"type": "category"},
            "visualMap": {"type": "piecewise", "min": 0, "max": 9},
            "series": [
                {
                    "type": "heatmap",
                    "encode": {"x": "x", "y": "y", "value": "value"},
                }
            ],
            **_NO_ANIM,
        },
        height=_HEIGHT,
    )

# A multi-series scatter whose visualMap maps only the symbol size. Each series
# must keep its categorical color, matching the legend.
_bubble_rng = np.random.default_rng(1)
_bubbles = pd.DataFrame(
    {
        "x": _bubble_rng.uniform(0, 100, 60),
        "y": _bubble_rng.uniform(0, 100, 60),
        "size": _bubble_rng.uniform(0, 1, 60),
        "group": np.repeat(["A", "B", "C"], 20),
    }
)
with st.container(key="c_size_visual_map"):
    st.echarts_chart(
        {
            "legend": {},
            "dataset": [
                {"source": _bubbles},
                *(
                    {
                        "transform": {
                            "type": "filter",
                            "config": {"dimension": "group", "=": group},
                        }
                    }
                    for group in "ABC"
                ),
            ],
            "visualMap": {
                "show": False,
                "dimension": "size",
                "min": 0,
                "max": 1,
                "inRange": {"symbolSize": [6, 30]},
            },
            "xAxis": {},
            "yAxis": {},
            "series": [
                {
                    "name": group,
                    "type": "scatter",
                    "datasetIndex": index + 1,
                    "encode": {"x": "x", "y": "y"},
                }
                for index, group in enumerate("ABC")
            ],
            **_NO_ANIM,
        },
        height=_HEIGHT,
    )

# Theme defaults for marks and areas: the data series marks are neutral, the
# empty series keeps its explicit color on its marks, and the unstacked area
# fill is softened.
with st.container(key="c_marks_and_area"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["Q1", "Q2", "Q3", "Q4", "Q5"]},
            "yAxis": {"type": "value"},
            "legend": {"data": ["Revenue"]},
            "series": [
                {
                    "type": "line",
                    "name": "Revenue",
                    "areaStyle": {},
                    "data": [820, 932, 901, 934, 1010],
                    "markLine": {
                        "symbol": "none",
                        "data": [{"xAxis": "Q2", "name": "launch"}],
                    },
                    "markArea": {
                        "data": [[{"name": "forecast", "xAxis": "Q4"}, {"xAxis": "Q5"}]]
                    },
                },
                {
                    "type": "line",
                    "name": "marks",
                    "data": [],
                    "itemStyle": {"color": "#e45756"},
                    "markLine": {
                        "symbol": "none",
                        "data": [{"yAxis": 750, "name": "target"}],
                    },
                },
            ],
            **_NO_ANIM,
        },
        height=_HEIGHT,
    )

# Number formats in axis and series labels. The SVG renderer puts the tick and
# label text in the DOM.
with st.container(key="c_label_number_formats"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["A", "B"]},
            "yAxis": {"type": "value", "max": 1, "axisLabel": {"formatter": "percent"}},
            "series": [
                {
                    "type": "bar",
                    "data": [0.25, 0.5],
                    "label": {"show": True, "position": "top", "formatter": "%.2f pts"},
                }
            ],
            **_NO_ANIM,
        },
        renderer="svg",
        height=_HEIGHT,
    )

# Stretch height in a bounded parent: a card in a two-row pixel grid cell. The
# chart fills the card body instead of keeping its 350px default.
with st.container(key="c_stretch_bounded"):
    bounded_grid = st.grid(3, row_height=150)
    with (
        bounded_grid.cell(column_span=2, row_span=2),
        st.card("Bounded card"),
    ):
        st.echarts_chart(
            {
                "xAxis": {"type": "category", "data": ["A", "B", "C"]},
                "yAxis": {"type": "value"},
                "series": [{"type": "bar", "data": [12, 24, 18]}],
                **_NO_ANIM,
            },
            height="stretch",
        )
    bounded_grid.metric("A", "1", border=True, height="stretch")
    bounded_grid.metric("B", "2", border=True, height="stretch")

# A visualMap centered on zero without its own colors takes the diverging
# palette, first entry at -1 and last at 1. The SVG renderer puts the cell
# fills in the DOM.
with st.container(key="c_diverging_visual_map"):
    st.echarts_chart(
        {
            "xAxis": {"type": "category", "data": ["neg", "zero", "pos"]},
            "yAxis": {"type": "category", "data": ["r"]},
            "visualMap": {"min": -1, "max": 1, "show": False},
            "series": [{"type": "heatmap", "data": [[0, 0, -1], [1, 0, 0], [2, 0, 1]]}],
            **_NO_ANIM,
        },
        renderer="svg",
        height=_HEIGHT,
    )

# The theme outlines a preselected treemap tile and sunburst segment in the
# text color. The preselected pie slice moves out without an outline, and the
# app background separates the pie slices.
_selection_demo_data: list[dict[str, Any]] = [
    {"name": "Alpha", "value": 40},
    {"name": "Beta", "value": 30, "selected": True},
    {"name": "Gamma", "value": 20},
]
with st.container(key="c_selected_outlines"):
    st.echarts_chart(
        {
            "series": [
                {
                    "type": "treemap",
                    "selectedMode": "single",
                    "nodeClick": False,
                    "breadcrumb": {"show": False},
                    "left": "2%",
                    "right": "68%",
                    "top": "10%",
                    "bottom": "10%",
                    "data": _selection_demo_data,
                },
                {
                    "type": "sunburst",
                    "selectedMode": "single",
                    "nodeClick": False,
                    "radius": [0, "40%"],
                    "label": {"show": False},
                    "data": [
                        {
                            "name": "Alpha",
                            "children": [
                                {"name": "Alpha 1", "value": 25},
                                {"name": "Alpha 2", "value": 15},
                            ],
                        },
                        *_selection_demo_data[1:],
                    ],
                },
                {
                    "type": "pie",
                    "selectedMode": "single",
                    "center": ["83%", "50%"],
                    "radius": [0, "35%"],
                    "label": {"show": False},
                    "data": _selection_demo_data,
                },
            ],
            **_NO_ANIM,
        },
        height=_HEIGHT,
    )

# Point selection on a treemap: data_indices address series.data.
_treemap_items = [{"name": "Large", "value": 60}, {"name": "Small", "value": 40}]
treemap_event = st.echarts_chart(
    {
        "series": [
            {
                "type": "treemap",
                "selectedMode": "single",
                "nodeClick": False,
                "breadcrumb": {"show": False},
                "left": 0,
                "right": 0,
                "top": 0,
                "bottom": 0,
                "data": _treemap_items,
            }
        ],
        **_NO_ANIM,
    },
    key="treemap_selection_chart",
    on_select="rerun",
    height=_HEIGHT,
)
_treemap_names = [
    _treemap_items[index]["name"]
    for group in treemap_event.selection.selected
    for index in group["data_indices"]
]
st.write(f"echarts treemap selection: {_treemap_names}")

# Selections set from Python. Appended last so that the charts above keep their
# position. The default selects a point, because an area would add a rerun.
if "echarts_set_callbacks" not in st.session_state:
    st.session_state.echarts_set_callbacks = 0


def _count_set_callback() -> None:
    st.session_state.echarts_set_callbacks += 1


def _set_selection(**selection: Any) -> None:
    st.session_state.set_selection_chart = {"selection": selection}
    # Set a widget below the chart and pause in between so the brush hit report
    # arrives while the script is still running, proving it waits instead of
    # interrupting the checkbox update.
    st.session_state.echarts_below = bool(selection.get("areas"))
    st.session_state.echarts_slow_run = True


with st.container(horizontal=True):
    st.button(
        "Select third",
        on_click=_set_selection,
        kwargs={"selected": [{"series_index": 0, "data_indices": [2]}]},
    )
    st.button(
        "Brush first two",
        on_click=_set_selection,
        kwargs={"areas": [{"brush_type": "lineX", "coord_range": [-0.4, 1.4]}]},
    )
    st.button("Clear selection", on_click=_set_selection)

set_event = st.echarts_chart(
    {
        "xAxis": {"type": "category", "data": ["A", "B", "C"]},
        "yAxis": {"type": "value"},
        "brush": {"xAxisIndex": "all", "toolbox": ["lineX", "clear"]},
        "series": [
            {
                "type": "bar",
                "selectedMode": "multiple",
                "barWidth": "90%",
                "data": [80, 80, 80],
            }
        ],
        **_NO_ANIM,
    },
    key="set_selection_chart",
    on_select=_count_set_callback,
    selection_default={
        "selection": {"selected": [{"series_index": 0, "data_indices": [1]}]}
    },
    height=_HEIGHT,
)
set_indices = [i for g in set_event.selection.selected for i in g["data_indices"]]
st.write(
    f"echarts set: {set_indices}, areas: {len(set_event.selection.areas)}, "
    f"callbacks: {st.session_state.echarts_set_callbacks}"
)
if st.session_state.pop("echarts_slow_run", False):
    time.sleep(0.5)
st.checkbox("Below set chart", key="echarts_below")
