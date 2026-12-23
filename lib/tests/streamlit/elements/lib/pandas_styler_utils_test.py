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

"""Unit tests for pandas_styler_utils."""

from __future__ import annotations

import pandas as pd

from streamlit.dataframe_util import convert_arrow_bytes_to_pandas_df
from streamlit.elements.lib.pandas_styler_utils import (
    _marshall_display_values,
    _marshall_uuid,
)
from streamlit.proto.ArrowData_pb2 import ArrowData as ArrowDataProto


def test_marshall_uuid_uses_default_when_styler_uuid_is_none() -> None:
    """``_marshall_uuid`` assigns ``default_uuid`` when ``styler.uuid`` is ``None``."""
    df = pd.DataFrame({"a": [1, 2]})
    styler = df.style
    styler.uuid = None  # type: ignore[attr-defined]  # ty: ignore[missing-attribute]
    proto = ArrowDataProto()

    _marshall_uuid(proto, styler, "fallback-uuid")

    assert styler.uuid == "fallback-uuid"  # type: ignore[attr-defined]  # ty: ignore[missing-attribute]
    assert proto.styler.uuid == "fallback-uuid"


def test_marshall_display_values_skips_cells_with_missing_or_invalid_id() -> None:
    """``_marshall_display_values`` ignores cells with missing, empty, or non-cell IDs."""
    df = pd.DataFrame({"a": [1, 2], "b": [3, 4]})
    proto = ArrowDataProto()
    styles = {
        "body": [
            [
                {"display_value": "missing-id"},
                {"id": "", "display_value": "empty-id"},
                {"id": "row0_col0", "display_value": "formatted-val"},
                {"id": "not-a-cell-selector", "display_value": "ignored"},
            ]
        ]
    }

    _marshall_display_values(proto, df, styles)

    result_df = convert_arrow_bytes_to_pandas_df(proto.styler.display_values)
    assert result_df.iloc[0, 0] == "formatted-val"
    assert result_df.iloc[0, 1] == "3"
    assert result_df.iloc[1, 0] == "2"
    assert result_df.iloc[1, 1] == "4"
