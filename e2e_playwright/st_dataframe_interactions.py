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

import random
from decimal import Decimal

import numpy as np
import pandas as pd

import streamlit as st

np.random.seed(0)
random.seed(0)

DF_SIZE = 30


random_df = pd.DataFrame(
    np.random.randn(5, 5),
    columns=["Column A", "Column B", "Column C", "Column D", "Column E"],
)

fullscreen_df = pd.DataFrame(
    np.random.randn(DF_SIZE, DF_SIZE),
    columns=[f"Column {i}" for i in range(DF_SIZE)],
)

# Configure all columns to be use small width to allow reliable interaction testing:
st.dataframe(
    random_df,
    column_config={
        "_index": st.column_config.Column(width="small"),
        "Column A": st.column_config.Column(width="small"),
        "Column B": st.column_config.Column(width="small"),
        "Column C": st.column_config.Column(width="small"),
        "Column D": st.column_config.Column(width="small"),
        "Column E": st.column_config.Column(width="small"),
    },
    width="content",
)


cell_overlay_test_df = pd.DataFrame(
    {
        "big_numbers": [1231231.41, 12012],
        "text": ["hello\nworld", "foo"],
        "list": [["hello", "world"], ["c", "d", "e"]],
    }
)

cell_overlay_test_column_config = {
    # the e2e interaction testing logic requires all cells to medium
    # width to calculate the cell positions correctly.
    "big_numbers": st.column_config.NumberColumn(
        width="medium",
    ),
    "text": st.column_config.TextColumn(
        width="medium",
    ),
    "list": st.column_config.ListColumn(
        width="medium",
    ),
}


st.header("Test read-only cell overlay")
st.dataframe(
    cell_overlay_test_df,
    hide_index=True,
    column_config=cell_overlay_test_column_config,
    width="content",
)

st.dataframe(fullscreen_df, width="content")

st.header("Column menu interaction")

st.container(key="column-menu-test").dataframe(
    pd.DataFrame(
        # We need a couple more rows than random_df to fully cover the column menu
        np.random.randn(8, 6),
        columns=[
            "Column A",
            "Column B",
            "Column C",
            "Column D",
            "Column E",
            "Column F",
        ],
    ),
    column_config={
        "_index": st.column_config.Column(width="small"),
        "Column A": st.column_config.Column(width="small"),
        "Column B": st.column_config.Column(width="small"),
        "Column C": st.column_config.Column(width="small"),
        # Test with internal hidden parameter:
        "Column D": {"hidden": True, "width": "small"},
        "Column E": st.column_config.Column(width="small"),
        "Column F": st.column_config.Column(width="small"),
    },
    column_order=["Column A", "Column B", "Column E", "Column C", "Column D"],
    width="content",
)

st.header("Fixed-height fullscreen")

# 40 rows with a 12-row fixed height; fullscreen must grow past it.
FIXED_HEIGHT_FULLSCREEN = (12 + 1) * 35 + 3  # 458
st.container(key="fixed-height-fullscreen").dataframe(
    pd.DataFrame({"a": range(40), "b": range(40)}),
    height=FIXED_HEIGHT_FULLSCREEN,
)

st.header("Categorical column statistics")

# Deterministic text/boolean data so the statistics submenu snapshots are stable.
st.container(key="categorical-statistics-test").dataframe(
    pd.DataFrame(
        {
            "text_col": [
                "Apple",
                "Banana",
                "Apple",
                "Cherry",
                "Apple",
                "Banana",
                "Date",
                "Apple",
            ],
            "bool_col": [True, False, True, True, False, True, False, True],
        }
    ),
    column_config={
        "_index": st.column_config.Column(width="small"),
        "text_col": st.column_config.TextColumn("Text", width="small"),
        "bool_col": st.column_config.CheckboxColumn("Boolean", width="small"),
    },
    width="content",
)

st.header("Decimal column statistics")

# The 18 decimal places of the first value set the scale of the whole column, so the
# unscaled integers exceed JavaScript's safe integer range.
st.container(key="decimal-statistics-test").dataframe(
    pd.DataFrame(
        {"price": [Decimal("1.500000000000000000"), Decimal("2.50"), Decimal("3.50")]}
    ),
    column_config={
        "_index": st.column_config.Column(width="small"),
        "price": st.column_config.Column("Price", width="small"),
    },
    width="content",
)
