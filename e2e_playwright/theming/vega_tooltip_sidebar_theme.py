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

import altair as alt
import pandas as pd

import streamlit as st

# One rectangle that covers the whole plot area, so a hover in the middle of the
# chart always lands on a mark with a tooltip.
data = pd.DataFrame({"x0": [0.0], "x1": [1.0], "y0": [0.0], "y1": [1.0]})
chart = (
    alt.Chart(data)
    .mark_rect()
    .encode(
        x=alt.X("x0:Q", scale=alt.Scale(domain=[0, 1])),
        x2="x1:Q",
        y=alt.Y("y0:Q", scale=alt.Scale(domain=[0, 1])),
        y2="y1:Q",
        tooltip=["x0", "x1", "y0", "y1"],
    )
)

with st.sidebar:
    st.altair_chart(chart, width="stretch")

st.altair_chart(chart, width="stretch")
