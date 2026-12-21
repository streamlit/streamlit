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

"""data_editor unit test."""

from __future__ import annotations

import copy
import json
import unittest
from datetime import date, datetime, time
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from unittest.mock import ANY, MagicMock, patch

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.dataframe_util import (
    DataFormat,
    convert_arrow_bytes_to_pandas_df,
    is_pandas_version_less_than,
)
from streamlit.elements.lib.column_config_utils import (
    INDEX_IDENTIFIER,
    ColumnDataKind,
    determine_dataframe_schema,
)
from streamlit.elements.widgets.data_editor import (
    DataEditorSerde,
    DataEditorState,
    _apply_cell_edits,
    _apply_dataframe_edits,
    _apply_row_additions,
    _apply_row_deletions,
    _check_column_names,
    _check_type_compatibilities,
    _compute_data_editor_signature,
    _parse_value,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitDataframeConversionError,
    StreamlitIncompatibleParametersError,
    StreamlitInvalidLayoutContextError,
    StreamlitInvalidParameterTypeError,
    StreamlitMissingRequiredParameterError,
)
from streamlit.proto.Dataframe_pb2 import Dataframe as DataframeProto
from streamlit.proto.WidgetStates_pb2 import WidgetStates as WidgetStatesProto
from streamlit.runtime.state.common import RegisterWidgetResult
from streamlit.testing.v1 import AppTest
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.data_test_cases import SHARED_TEST_CASES, CaseMetadata
from tests.streamlit.elements.layout_test_utils import (
    HeightConfigFields,
    WidthConfigFields,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


def _get_arrow_schema(df: pd.DataFrame) -> pa.Schema:
    """Get the Arrow schema for a DataFrame."""
    return pa.Table.from_pandas(df).schema


def _get_data_editor_signature(
    df: pd.DataFrame,
    *,
    data_format: DataFormat = DataFormat.PANDAS_DATAFRAME,
    disabled: bool | list[str | int] = False,
    include_row_count: bool = True,
    disabled_columns: tuple[str | int, ...] = (),
) -> str:
    """Get the data editor schema signature for tests."""
    arrow_schema = _get_arrow_schema(df)
    return _compute_data_editor_signature(
        data_df=df,
        data_format=data_format,
        arrow_schema=arrow_schema,
        dataframe_schema=determine_dataframe_schema(df, arrow_schema),
        disabled=disabled,
        include_row_count=include_row_count,
        disabled_columns=disabled_columns,
    )


class DataEditorUtilTest(unittest.TestCase):
    @parameterized.expand(
        [
            (None, ColumnDataKind.STRING, None),
            ("hello", ColumnDataKind.STRING, "hello"),
            (123, ColumnDataKind.STRING, "123"),
            (123.1234, ColumnDataKind.STRING, "123.1234"),
            (None, ColumnDataKind.INTEGER, None),
            ("123", ColumnDataKind.INTEGER, 123),
            (123, ColumnDataKind.INTEGER, 123),
            (123.1234, ColumnDataKind.INTEGER, 123),
            (None, ColumnDataKind.FLOAT, None),
            ("123.45", ColumnDataKind.FLOAT, 123.45),
            (123.45, ColumnDataKind.FLOAT, 123.45),
            (123, ColumnDataKind.FLOAT, 123),
            (None, ColumnDataKind.BOOLEAN, None),
            (True, ColumnDataKind.BOOLEAN, True),
            ("true", ColumnDataKind.BOOLEAN, True),
            (None, ColumnDataKind.DATETIME, None),
            (
                "2021-01-01T10:20:30",
                ColumnDataKind.DATETIME,
                pd.Timestamp(
                    "2021-01-01T10:20:30",
                ),
            ),
            (
                "2021-01-01",
                ColumnDataKind.DATETIME,
                pd.Timestamp("2021-01-01T00:00:00"),
            ),
            (
                "2021-01-01T10:20:30Z",
                ColumnDataKind.DATETIME,
                pd.Timestamp("2021-01-01T10:20:30Z"),
            ),
            (
                "2021-01-01T10:20:30.123456",
                ColumnDataKind.DATETIME,
                pd.Timestamp("2021-01-01T10:20:30.123456"),
            ),
            (
                "2021-01-01T10:20:30.123456Z",
                ColumnDataKind.DATETIME,
                pd.Timestamp("2021-01-01T10:20:30.123456Z"),
            ),
            (None, ColumnDataKind.TIME, None),
            ("10:20:30", ColumnDataKind.TIME, time(10, 20, 30)),
            ("10:20:30.123456", ColumnDataKind.TIME, time(10, 20, 30, 123456)),
            (
                "2021-01-01T10:20:30.123456Z",
                ColumnDataKind.TIME,
                time(10, 20, 30, 123456),
            ),
            (
                "1970-01-01T10:20:30.123456Z",
                ColumnDataKind.TIME,
                time(10, 20, 30, 123456),
            ),
            (None, ColumnDataKind.DATE, None),
            ("2021-01-01", ColumnDataKind.DATE, date(2021, 1, 1)),
            (
                "2021-01-01T10:20:30.123456Z",
                ColumnDataKind.DATE,
                date(2021, 1, 1),
            ),
            (
                7200,
                ColumnDataKind.TIMEDELTA,
                pd.Timedelta(hours=2),
            ),
            (
                1.5,
                ColumnDataKind.TIMEDELTA,
                pd.Timedelta(seconds=1.5),
            ),
            (
                # Rounds to the nearest nanosecond instead of truncating
                # 1.005 s to 1.004999999 s.
                1.005,
                ColumnDataKind.TIMEDELTA,
                pd.Timedelta(milliseconds=1005),
            ),
            (
                -7200,
                ColumnDataKind.TIMEDELTA,
                pd.Timedelta(hours=-2),
            ),
            (
                "2 hours",
                ColumnDataKind.TIMEDELTA,
                pd.Timedelta(hours=2),
            ),
            (
                [1, 2, 3],
                ColumnDataKind.LIST,
                [1, 2, 3],
            ),
            (
                ("1", "2", "3"),
                ColumnDataKind.LIST,
                ["1", "2", "3"],
            ),
            (
                "foo",
                ColumnDataKind.LIST,
                ["foo"],
            ),
            (
                ["foo"],
                ColumnDataKind.EMPTY,
                ["foo"],
            ),
            # Scalar values with EMPTY data kind should remain scalars (fix for #13305, #13307)
            (
                None,
                ColumnDataKind.EMPTY,
                None,
            ),
            (
                42,
                ColumnDataKind.EMPTY,
                42,
            ),
            (
                "text",
                ColumnDataKind.EMPTY,
                "text",
            ),
            (
                3.14,
                ColumnDataKind.EMPTY,
                3.14,
            ),
            (
                True,
                ColumnDataKind.EMPTY,
                True,
            ),
            # Invalid / edge-case inputs that should normalize to None or pass through.
            ("not_a_number", ColumnDataKind.INTEGER, None),
            ("not-a-date", ColumnDataKind.DATETIME, None),
            (float("nan"), ColumnDataKind.DATETIME, None),
            ("anything", ColumnDataKind.UNKNOWN, "anything"),
            ([1, 2, 3], ColumnDataKind.INTEGER, None),
        ]
    )
    def test_parse_value(
        self,
        value: str | int | float | bool | None,
        column_data_kind: ColumnDataKind,
        expected: Any,
    ):
        """Test that _parse_value parses the input to the correct type."""
        result = _parse_value(value, column_data_kind)
        assert result == expected

    @parameterized.expand(
        [(float("inf"),), (float("-inf"),), (float("nan"),), (1e300,)]
    )
    def test_parse_value_raises_for_out_of_range_timedelta_seconds(self, value: float):
        """An out-of-range duration raises so callers skip it instead of storing NaT."""
        with pytest.raises((OverflowError, ValueError)):
            _parse_value(value, ColumnDataKind.TIMEDELTA)

    def test_data_editor_serde_serialize_round_trips(self):
        """``DataEditorSerde.serialize`` produces JSON containing all editing-state keys."""
        state = DataEditorState(
            {
                "edited_rows": {0: {"col1": 1}},
                "added_rows": [],
                "deleted_rows": [],
            }
        )
        decoded = json.loads(DataEditorSerde().serialize(state))
        assert decoded == {
            "edited_rows": {"0": {"col1": 1}},
            "added_rows": [],
            "deleted_rows": [],
        }

    def test_data_editor_serde_deserialize_none_returns_empty_state(self):
        """A None ui_value should produce an empty editing state."""
        result = DataEditorSerde().deserialize(None)
        assert isinstance(result, DataEditorState)
        assert result == {
            "edited_rows": {},
            "added_rows": [],
            "deleted_rows": [],
        }

    def test_data_editor_serde_deserialize_partial_payload_fills_defaults(self):
        """Missing payload keys are filled with empty defaults and row keys become ints."""
        payload = json.dumps({"edited_rows": {"0": {"col1": 1}}})
        assert DataEditorSerde().deserialize(payload) == {
            "edited_rows": {0: {"col1": 1}},
            "added_rows": [],
            "deleted_rows": [],
        }

    def test_data_editor_serde_converts_string_keys_to_int(self):
        """String row position keys from JSON are converted to ints."""
        payload = json.dumps(
            {
                "edited_rows": {"5": {"col1": 1}, "10": {"col1": 2}},
                "added_rows": [],
                "deleted_rows": [],
            }
        )
        result = DataEditorSerde().deserialize(payload)
        assert result["edited_rows"] == {5: {"col1": 1}, 10: {"col1": 2}}

    def test_data_editor_serde_returns_typed_state_class(self):
        """``deserialize`` returns a typed ``DataEditorState`` with attribute access."""
        result = DataEditorSerde().deserialize(
            json.dumps(
                {
                    "edited_rows": {"0": {"col1": 1}},
                    "added_rows": [{"col1": 2}],
                    "deleted_rows": [1],
                }
            )
        )

        assert isinstance(result, DataEditorState)
        assert result.edited_rows == {0: {"col1": 1}}
        assert result["added_rows"] == [{"col1": 2}]
        assert result.deleted_rows == [1]

    def test_data_editor_state_is_read_only(self):
        """Pending edit state rejects top-level and nested-dict mutation.

        It also keeps its typed class through deepcopy, since Session State
        deep-copies widget values. List fields are ordinary lists and are not
        frozen (same as other list-bearing widget states).
        """
        result = DataEditorSerde().deserialize(None)

        with pytest.raises(TypeError, match="Widget state is read-only"):
            result["edited_rows"] = {}
        with pytest.raises(TypeError, match="Widget state is read-only"):
            result.edited_rows = {}  # type: ignore[misc]
        with pytest.raises(TypeError, match="Widget state is read-only"):
            result["edited_rows"][0] = {"col1": 1}

        # Read access still works, and deepcopy preserves the concrete type.
        assert result.edited_rows == {}
        assert isinstance(copy.deepcopy(result), DataEditorState)

    def test_apply_cell_edits(self):
        """Test applying cell edits to a DataFrame."""
        df = pd.DataFrame(
            {
                "col1": [1, 2, 3],
                "col2": ["a", "b", "c"],
                "col3": [True, False, True],
                "col4": [
                    datetime.now(),
                    datetime.now(),
                    datetime.now(),
                ],
                "col5": [
                    Decimal("1.1"),
                    Decimal("-12.3456"),
                    Decimal(123456),
                ],
            }
        )

        edited_rows: Mapping[int, Mapping[str, str | int | float | bool | None]] = {
            0: {
                "col1": 10,
                "col2": "foo",
                "col3": False,
                "col4": "2020-03-20T14:28:23",
                "col5": "2.3",
            },
            1: {"col2": None},
        }

        _apply_cell_edits(
            df, edited_rows, determine_dataframe_schema(df, _get_arrow_schema(df))
        )

        assert df.iat[0, 0] == 10
        assert df.iat[0, 1] == "foo"
        # pandas 3.x uses NA instead of None for missing values in string columns
        assert pd.isna(df.iat[1, 1])
        assert not df.iat[0, 2]
        assert df.iat[0, 3] == pd.Timestamp("2020-03-20T14:28:23")
        assert df.iat[0, 4] == Decimal("2.3")

    def test_apply_cell_edits_empty_columns(self):
        """Test applying cell edits to empty (None-only) columns.

        Regression test for issues #13305 and #13307 where scalar values
        were incorrectly wrapped in lists when editing empty columns.
        """
        # Create DataFrame with None values in all columns
        df = pd.DataFrame(
            {
                "number_col": [None],
                "text_col": [None],
                "list_col": [None],
            }
        )

        edited_rows: Mapping[
            int, Mapping[str, str | int | float | bool | list[str] | None]
        ] = {
            0: {
                "number_col": 42,
                "text_col": "hello",
                "list_col": ["a", "b"],
            },
        }

        _apply_cell_edits(
            df, edited_rows, determine_dataframe_schema(df, _get_arrow_schema(df))
        )

        # Scalar values should remain scalars, not be wrapped in lists
        assert df.iat[0, 0] == 42
        assert not isinstance(df.iat[0, 0], list)

        assert df.iat[0, 1] == "hello"
        assert not isinstance(df.iat[0, 1], list)

        # List values should remain lists
        assert df.iat[0, 2] == ["a", "b"]
        assert isinstance(df.iat[0, 2], list)

    def test_apply_cell_edits_incompatible_timedelta_does_not_raise(self):
        """A finer-than-dtype duration edit must not crash the app."""
        df = pd.DataFrame(
            {"duration": pd.Series([pd.Timedelta(seconds=5)], dtype="timedelta64[s]")}
        )
        dataframe_schema = determine_dataframe_schema(df, _get_arrow_schema(df))

        _apply_cell_edits(df, {0: {"duration": 90}}, dataframe_schema)
        assert df.iat[0, 0] == pd.Timedelta(seconds=90)
        # pandas 2+ may ignore 90.5s; older pandas may accept or upcast it.
        _apply_cell_edits(df, {0: {"duration": 90.5}}, dataframe_schema)
        # Either way, the cell holds the old or the new value, never a
        # cleared or truncated one.
        assert df.iat[0, 0] in {pd.Timedelta(seconds=90), pd.Timedelta(seconds=90.5)}

    # Pandas 3.1 warns when the 90.5s row widens the timedelta64[s] column.
    @pytest.mark.filterwarnings("ignore:Setting an item of incompatible dtype")
    def test_apply_row_additions_incompatible_timedelta_does_not_raise(self):
        """A finer-than-dtype duration row add must not crash the app."""
        df = pd.DataFrame(
            {"duration": pd.Series([pd.Timedelta(seconds=5)], dtype="timedelta64[s]")}
        )
        dataframe_schema = determine_dataframe_schema(df, _get_arrow_schema(df))

        _apply_row_additions(df, [{"duration": 90}], dataframe_schema)
        assert len(df) == 2
        assert df.iat[1, 0] == pd.Timedelta(seconds=90)
        # pandas 2+ may skip 90.5s; older pandas may accept or upcast it.
        _apply_row_additions(df, [{"duration": 90.5}], dataframe_schema)
        # Either way, existing rows are unchanged and an added row (if any)
        # holds exactly 90.5 seconds.
        assert list(df["duration"].iloc[:2]) == [
            pd.Timedelta(seconds=5),
            pd.Timedelta(seconds=90),
        ]
        assert len(df) in {2, 3}
        assert df["duration"].iloc[2:].eq(pd.Timedelta(seconds=90.5)).all()

    @parameterized.expand(["timedelta64[ms]", "timedelta64[us]", "timedelta64[ns]"])
    def test_apply_cell_edits_fractional_seconds_on_timedelta(self, dtype: str):
        """A fractional second edit that the column unit can store is applied exactly."""
        df = pd.DataFrame(
            {"duration": pd.Series([pd.Timedelta(seconds=5)], dtype=dtype)}
        )
        dataframe_schema = determine_dataframe_schema(df, _get_arrow_schema(df))

        _apply_cell_edits(df, {0: {"duration": 1.005}}, dataframe_schema)
        assert df.iat[0, 0] == pd.Timedelta(milliseconds=1005)

    @parameterized.expand(["timedelta64[ms]", "timedelta64[us]", "timedelta64[ns]"])
    def test_apply_row_additions_fractional_seconds_on_timedelta(self, dtype: str):
        """A fractional second row value that the column unit can store is added exactly."""
        df = pd.DataFrame(
            {"duration": pd.Series([pd.Timedelta(seconds=5)], dtype=dtype)}
        )
        dataframe_schema = determine_dataframe_schema(df, _get_arrow_schema(df))

        _apply_row_additions(df, [{"duration": 1.005}], dataframe_schema)
        assert len(df) == 2
        assert df.iat[1, 0] == pd.Timedelta(milliseconds=1005)

    def test_apply_cell_edits_out_of_range_timedelta_keeps_value(self):
        """An out-of-range duration edit is skipped instead of clearing the cell."""
        df = pd.DataFrame({"duration": [pd.Timedelta(seconds=5)]})
        dataframe_schema = determine_dataframe_schema(df, _get_arrow_schema(df))

        _apply_cell_edits(df, {0: {"duration": 1e300}}, dataframe_schema)
        assert df.iat[0, 0] == pd.Timedelta(seconds=5)
        _apply_cell_edits(df, {0: {"duration": float("nan")}}, dataframe_schema)
        assert df.iat[0, 0] == pd.Timedelta(seconds=5)

        # A real clear still stores a missing value.
        _apply_cell_edits(df, {0: {"duration": None}}, dataframe_schema)
        assert pd.isna(df.iat[0, 0])

    def test_apply_cell_edits_skips_index_edit_that_fails_to_parse(self):
        """An index edit whose value cannot be parsed is skipped, not raised."""
        df = pd.DataFrame(
            {"col": [1, 2]},
            index=pd.TimedeltaIndex([pd.Timedelta(seconds=1), pd.Timedelta(seconds=2)]),
        )
        dataframe_schema = determine_dataframe_schema(df, _get_arrow_schema(df))

        _apply_cell_edits(
            df,
            {0: {INDEX_IDENTIFIER: 1e300, "col": 10}},
            dataframe_schema,
        )
        assert df.index[0] == pd.Timedelta(seconds=1)
        # Other edits in the same row still apply.
        assert df.iat[0, 0] == 10

    def test_apply_cell_edits_index_edit_changes_only_edited_row(self):
        """An index edit relabels only the edited row, even if labels repeat."""
        df = pd.DataFrame(
            {"col": [1, 2, 3]}, index=pd.Index(["a", "b", "a"], name="key")
        )
        dataframe_schema = determine_dataframe_schema(df, _get_arrow_schema(df))

        _apply_cell_edits(df, {2: {INDEX_IDENTIFIER: "c"}}, dataframe_schema)

        assert df.index.tolist() == ["a", "b", "c"]
        assert df.index.name == "key"
        assert df["col"].tolist() == [1, 2, 3]

    def test_apply_row_additions_out_of_range_timedelta_skips_row(self):
        """An added row with an out-of-range duration is skipped, later rows are kept."""
        df = pd.DataFrame({"duration": [pd.Timedelta(seconds=5)]})
        dataframe_schema = determine_dataframe_schema(df, _get_arrow_schema(df))

        _apply_row_additions(
            df, [{"duration": 1e300}, {"duration": 90}], dataframe_schema
        )
        assert len(df) == 2
        assert df.iat[1, 0] == pd.Timedelta(seconds=90)

    def test_apply_row_additions(self):
        """Test applying row additions to a DataFrame."""
        df = pd.DataFrame(
            {
                "col1": [1, 2, 3],
                "col2": ["a", "b", "c"],
                "col3": [True, False, True],
                "col4": [
                    datetime.now(),
                    datetime.now(),
                    datetime.now(),
                ],
                "col5": [["x"], ["y"], ["z"]],
            }
        )

        added_rows: list[dict[str, Any]] = [
            {
                "col1": 10,
                "col2": "foo",
                "col3": False,
                "col4": "2020-03-20T14:28:23",
                "col5": ["x", "y"],
            },
            {
                "col1": 11,
                "col2": "bar",
                "col3": True,
                "col4": "2023-03-20T14:28:23",
                "col5": ["z"],
            },
        ]

        _apply_row_additions(
            df, added_rows, determine_dataframe_schema(df, _get_arrow_schema(df))
        )

        assert len(df) == 5
        assert df.loc[3, "col5"] == ["x", "y"]
        assert df.loc[4, "col5"] == ["z"]
        assert pd.api.types.is_bool_dtype(df["col3"])

    def test_apply_row_deletions(self):
        """Test applying row deletions to a DataFrame."""
        df = pd.DataFrame(
            {
                "col1": [1, 2, 3],
                "col2": ["a", "b", "c"],
                "col3": [True, False, True],
            }
        )

        deleted_rows: list[int] = [0, 2]

        df = _apply_row_deletions(df, deleted_rows)

        assert len(df) == 1, f"Only one row should be left, but has {len(df)}."
        assert df.iloc[0].to_list() == [2, "b", False]

    def test_apply_dataframe_edits(self):
        """Test applying edits to a DataFrame."""
        df = pd.DataFrame(
            {
                "col1": [1, 2, 3],
                "col2": ["a", "b", "c"],
                "col3": [True, False, True],
            }
        )

        deleted_rows: list[int] = [0, 2]
        added_rows: list[dict[str, Any]] = [
            {"col1": 10, "col2": "foo", "col3": False},
            {"col1": 11, "col2": "bar", "col3": True},
        ]

        edited_rows: dict[int, dict[str, str | int | float | bool | None]] = {
            1: {
                "col1": 123,
            }
        }

        df = _apply_dataframe_edits(
            df,
            DataEditorState(
                {
                    "deleted_rows": deleted_rows,
                    "added_rows": added_rows,
                    "edited_rows": edited_rows,
                }
            ),
            determine_dataframe_schema(df, _get_arrow_schema(df)),
        )

        assert df.to_dict(orient="list") == {
            "col1": [123, 10, 11],
            "col2": ["b", "foo", "bar"],
            "col3": [False, False, True],
        }

    def test_apply_dataframe_edits_handles_index_changes(self):
        """Test applying edits to a DataFrame correctly handles index changes.

        See: https://github.com/streamlit/streamlit/issues/8854
        """
        df = pd.DataFrame(
            {
                "A": [1, 2, 3, 4, 5],
                "B": [10, 20, 30, 40, 50],
            }
        ).set_index("A")

        deleted_rows: list[int] = [4]
        added_rows: list[dict[str, Any]] = [{"_index": 5, "B": 123}]
        edited_rows: dict[int, Any] = {}

        df = _apply_dataframe_edits(
            df,
            DataEditorState(
                {
                    "deleted_rows": deleted_rows,
                    "added_rows": added_rows,
                    "edited_rows": edited_rows,
                }
            ),
            determine_dataframe_schema(df, _get_arrow_schema(df)),
        )

        assert df.to_dict(orient="list") == {"B": [10, 20, 30, 40, 123]}

    def test_apply_row_additions_range_index(self):
        """Test adding rows to a DataFrame with a RangeIndex."""
        df = pd.DataFrame({"col1": [1, 2]}, index=pd.RangeIndex(0, 2, 1))
        added_rows: list[dict[str, Any]] = [
            {"col1": 10},
            {"col1": 11},
        ]

        _apply_row_additions(
            df, added_rows, determine_dataframe_schema(df, _get_arrow_schema(df))
        )

        expected_df = pd.DataFrame(
            {"col1": [1, 2, 10, 11]}, index=pd.RangeIndex(0, 4, 1)
        )
        pd.testing.assert_frame_equal(df, expected_df, check_dtype=False)

    def test_apply_row_additions_int_index_non_contiguous(self):
        """Test adding rows to a DataFrame with a non-contiguous integer index."""
        df = pd.DataFrame({"col1": [1, 3]}, index=pd.Index([0, 2], dtype="int64"))
        added_rows: list[dict[str, Any]] = [
            {"col1": 10},
            {"col1": 11},
        ]

        _apply_row_additions(
            df, added_rows, determine_dataframe_schema(df, _get_arrow_schema(df))
        )

        expected_df = pd.DataFrame(
            {"col1": [1, 3, 10, 11]}, index=pd.Index([0, 2, 3, 4], dtype="int64")
        )
        pd.testing.assert_frame_equal(df, expected_df, check_dtype=False)

    def test_apply_row_additions_empty_df(self):
        """Test adding rows to an empty DataFrame."""
        df = pd.DataFrame(
            {"col1": pd.Series(dtype="int")}, index=pd.RangeIndex(0, 0, 1)
        )
        assert df.empty
        added_rows: list[dict[str, Any]] = [
            {"col1": 10},
            {"col1": 11},
        ]

        _apply_row_additions(
            df, added_rows, determine_dataframe_schema(df, _get_arrow_schema(df))
        )

        expected_df = pd.DataFrame({"col1": [10, 11]}, index=pd.RangeIndex(0, 2, 1))
        pd.testing.assert_frame_equal(df, expected_df, check_dtype=False)

    @patch("streamlit.elements.widgets.data_editor._LOGGER")
    def test_apply_row_additions_other_index_no_value_logs_warning(self, mock_logger):
        """Test adding to non-auto-increment index without value logs warning."""
        df = pd.DataFrame(
            {"col1": [1, 2]},
            index=pd.to_datetime(["2023-01-01", "2023-01-02"]),
        )
        added_rows: list[dict[str, Any]] = [
            {"col1": 10},  # No _index provided
        ]
        original_len = len(df)

        _apply_row_additions(
            df, added_rows, determine_dataframe_schema(df, _get_arrow_schema(df))
        )

        # Verify row was NOT added
        assert len(df) == original_len
        # Verify warning was logged
        mock_logger.warning.assert_called_once()
        assert "Cannot automatically add row" in mock_logger.warning.call_args[0][0]

    def test_apply_row_additions_other_index_with_value(self):
        """Test adding to non-auto-increment index with provided value."""
        index = pd.to_datetime(["2023-01-01", "2023-01-02"])
        df = pd.DataFrame({"col1": [1, 2]}, index=index)
        added_rows: list[dict[str, Any]] = [
            {"_index": "2023-01-03", "col1": 10},
        ]

        _apply_row_additions(
            df, added_rows, determine_dataframe_schema(df, _get_arrow_schema(df))
        )

        expected_index = pd.to_datetime(["2023-01-01", "2023-01-02", "2023-01-03"])
        expected_df = pd.DataFrame({"col1": [1, 2, 10]}, index=expected_index)
        pd.testing.assert_frame_equal(df, expected_df, check_dtype=False)

    @patch("streamlit.elements.widgets.data_editor._LOGGER")
    def test_apply_row_additions_existing_index_is_skipped(self, mock_logger):
        """Test that an added row cannot overwrite an existing index value."""
        df = pd.DataFrame(
            {
                "role": ["viewer", "viewer"],
                "balance": [100, 200],
            },
            index=["victim@corp.com", "other@corp.com"],
        )
        original_df = df.copy()
        added_rows: list[dict[str, Any]] = [
            {
                "_index": "victim@corp.com",
                "role": "admin",
                "balance": 0,
            },
        ]

        _apply_row_additions(
            df, added_rows, determine_dataframe_schema(df, _get_arrow_schema(df))
        )

        pd.testing.assert_frame_equal(df, original_df)
        mock_logger.warning.assert_called_once_with(
            "Cannot add row because its index value already exists. "
            "Row addition skipped."
        )

    @patch("streamlit.elements.widgets.data_editor._LOGGER")
    def test_apply_row_additions_skips_only_duplicate_in_batch(self, mock_logger):
        """Test that a duplicate index is skipped while other additions still apply."""
        df = pd.DataFrame(
            {
                "role": ["viewer", "viewer"],
                "balance": [100, 200],
            },
            index=["victim@corp.com", "other@corp.com"],
        )
        added_rows: list[dict[str, Any]] = [
            {"_index": "victim@corp.com", "role": "admin", "balance": 0},
            {"_index": "new@corp.com", "role": "viewer", "balance": 300},
        ]

        _apply_row_additions(
            df, added_rows, determine_dataframe_schema(df, _get_arrow_schema(df))
        )

        # The colliding row is skipped, but the unique row is still added.
        expected_df = pd.DataFrame(
            {
                "role": ["viewer", "viewer", "viewer"],
                "balance": [100, 200, 300],
            },
            index=["victim@corp.com", "other@corp.com", "new@corp.com"],
        )
        pd.testing.assert_frame_equal(df, expected_df, check_dtype=False)
        mock_logger.warning.assert_called_once_with(
            "Cannot add row because its index value already exists. "
            "Row addition skipped."
        )

    def test_apply_dataframe_edits_delete_then_re_add_same_index(self):
        """Test re-adding a deleted index value succeeds (deletions run first)."""
        df = pd.DataFrame(
            {
                "role": ["viewer", "viewer"],
                "balance": [100, 200],
            },
            index=["victim@corp.com", "other@corp.com"],
        )

        # Delete the first row and re-add a row reusing its index value in the
        # same batch. Deletions run before additions, so the re-added label is
        # no longer present and the addition must not be rejected as a duplicate.
        df = _apply_dataframe_edits(
            df,
            DataEditorState(
                {
                    "deleted_rows": [0],
                    "added_rows": [
                        {"_index": "victim@corp.com", "role": "admin", "balance": 0},
                    ],
                    "edited_rows": {},
                }
            ),
            determine_dataframe_schema(df, _get_arrow_schema(df)),
        )

        expected_df = pd.DataFrame(
            {
                "role": ["viewer", "admin"],
                "balance": [200, 0],
            },
            index=["other@corp.com", "victim@corp.com"],
        )
        pd.testing.assert_frame_equal(df, expected_df, check_dtype=False)

    def test_apply_row_additions_range_index_with_value(self):
        r"""Test adding row to RangeIndex with explicit _index provided
        (should still auto-increment)."""
        # This tests the `index_type != \"range\"` condition in the first branch.
        df = pd.DataFrame({"col1": [1, 2]}, index=pd.RangeIndex(0, 2, 1))
        added_rows: list[dict[str, Any]] = [
            {"_index": 99, "col1": 10},  # Provide an index value
        ]

        _apply_row_additions(
            df, added_rows, determine_dataframe_schema(df, _get_arrow_schema(df))
        )

        # Even though _index=99 was provided, it should auto-increment the RangeIndex.
        expected_df = pd.DataFrame({"col1": [1, 2, 10]}, index=pd.RangeIndex(0, 3, 1))
        pd.testing.assert_frame_equal(df, expected_df, check_dtype=False)

    def test_apply_dataframe_edits_delete_and_add_range_index(self):
        """Test applying edits involving deletion and addition on a RangeIndex."""
        # Initial DF with RangeIndex
        df = pd.DataFrame({"col1": [1, 2, 3, 4]}, index=pd.RangeIndex(0, 4, 1))

        # Delete row at index 1 (value 2)
        deleted_rows: list[int] = [1]
        # Add a new row
        added_rows: list[dict[str, Any]] = [
            {"col1": 10},
        ]
        # No cell edits for this test
        edited_rows: dict[int, Any] = {}

        # Expected state after edits:
        # - Row 1 (value 2) deleted.
        # - Index becomes integer index [0, 2, 3].
        # - New row added with index max+1 = 4.
        # - Final index: integer index [0, 2, 3, 4]
        # - Final values: [1, 3, 4, 10]
        expected_df = pd.DataFrame(
            {"col1": [1, 3, 4, 10]}, index=pd.Index([0, 2, 3, 4], dtype="int64")
        )

        df = _apply_dataframe_edits(
            df,
            DataEditorState(
                {
                    "deleted_rows": deleted_rows,
                    "added_rows": added_rows,
                    "edited_rows": edited_rows,
                }
            ),
            determine_dataframe_schema(df, _get_arrow_schema(df)),
        )

        # Check dtypes=False because deletion/addition might change column dtypes
        pd.testing.assert_frame_equal(df, expected_df, check_dtype=False)

    def test_apply_dataframe_edits_string_index_delete_and_edit(self):
        """Test applying edits with string index: delete last two rows and edit first row index.

        Related issue: https://github.com/streamlit/streamlit/pull/11448
        """
        # Create DataFrame with 10 rows and string index
        df = pd.DataFrame(
            {"col1": list(range(10)), "col2": [f"value_{i}" for i in range(10)]},
            index=[f"row_{i}" for i in range(10)],
        )

        # Delete the last two rows (indices 8 and 9)
        deleted_rows: list[int] = [8, 9]
        # Edit the index value of the first row (row 0)
        edited_rows: dict[int, dict[str, str | int | float | bool | None]] = {
            0: {
                INDEX_IDENTIFIER: "edited_row_0",
            }
        }
        # No row additions for this test
        added_rows: list[dict[str, Any]] = []

        df = _apply_dataframe_edits(
            df,
            DataEditorState(
                {
                    "deleted_rows": deleted_rows,
                    "added_rows": added_rows,
                    "edited_rows": edited_rows,
                }
            ),
            determine_dataframe_schema(df, _get_arrow_schema(df)),
        )

        # Expected results:
        # - Rows 8 and 9 should be deleted (original rows with values 8,9)
        # - Index of first row should be changed from "row_0" to "edited_row_0"
        # - Should have 8 rows remaining (0-7, with 8-9 deleted)
        assert len(df) == 8

        # Check that the index was properly edited
        assert df.index[0] == "edited_row_0"

        # Check that the remaining indices are correct (excluding the edited first one)
        expected_remaining_indices = ["edited_row_0"] + [
            f"row_{i}" for i in range(1, 8)
        ]
        assert df.index.tolist() == expected_remaining_indices

        # Check that the data values are correct
        expected_col1_values = list(range(8))  # 0-7, since rows 8-9 were deleted
        expected_col2_values = [f"value_{i}" for i in range(8)]
        assert df["col1"].tolist() == expected_col1_values
        assert df["col2"].tolist() == expected_col2_values


class DataEditorSignatureTest(unittest.TestCase):
    def test_signature_stable_when_only_values_change(self):
        df1 = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
        df2 = pd.DataFrame({"a": [10, 20], "b": ["foo", "bar"]})

        assert _get_data_editor_signature(df1) == _get_data_editor_signature(df2)

    @parameterized.expand(
        [
            ("column_name", pd.DataFrame({"renamed": [1, 2]})),
            ("arrow_type", pd.DataFrame({"a": [1.0, 2.5]})),
            ("index_type", pd.DataFrame({"a": [1, 2]}, index=["x", "y"])),
            ("row_count", pd.DataFrame({"a": [1, 2, 3]})),
        ]
    )
    def test_signature_changes_for_schema_changes(
        self, _name: str, changed_df: pd.DataFrame
    ):
        df = pd.DataFrame({"a": [1, 2]})

        assert _get_data_editor_signature(df) != _get_data_editor_signature(changed_df)

    @parameterized.expand(
        [
            (False, True),
            (False, ["a"]),
            (["a"], ["b"]),
        ]
    )
    def test_signature_changes_for_disabled_config(
        self, disabled1: bool | list[str], disabled2: bool | list[str]
    ):
        df = pd.DataFrame({"a": [1, 2], "b": [3, 4]})

        assert _get_data_editor_signature(
            df, disabled=disabled1
        ) != _get_data_editor_signature(df, disabled=disabled2)

    def test_signature_stable_for_disabled_false_and_empty_list(self):
        """An empty ``disabled`` list means the same as ``disabled=False``
        (nothing disabled), so both must produce the same signature to avoid
        needless widget resets when toggling between them."""
        df = pd.DataFrame({"a": [1, 2], "b": [3, 4]})

        assert _get_data_editor_signature(
            df, disabled=False
        ) == _get_data_editor_signature(df, disabled=[])

    def test_signature_changes_when_column_disabled_via_config(self):
        """A column disabled via column_config must change the signature even
        when the top-level ``disabled`` argument is unchanged."""
        df = pd.DataFrame({"a": [1, 2], "b": [3, 4]})

        assert _get_data_editor_signature(df) != _get_data_editor_signature(
            df, disabled_columns=("a",)
        )

    def test_signature_changes_when_disabled_column_set_changes(self):
        """Changing which columns are disabled via config must change the
        signature."""
        df = pd.DataFrame({"a": [1, 2], "b": [3, 4]})

        assert _get_data_editor_signature(
            df, disabled_columns=("a",)
        ) != _get_data_editor_signature(df, disabled_columns=("b",))

    def test_signature_can_exclude_row_count(self):
        df1 = pd.DataFrame({"a": [1, 2]})
        df2 = pd.DataFrame({"a": [1, 2, 3]})

        assert _get_data_editor_signature(
            df1, include_row_count=False
        ) == _get_data_editor_signature(df2, include_row_count=False)

    def test_signature_hashes_meaningful_index_values(self):
        df = pd.DataFrame({"a": [1, 2, 3]}, index=["x", "y", "z"])
        reordered_df = df.iloc[::-1]

        assert _get_data_editor_signature(df) != _get_data_editor_signature(
            reordered_df
        )

    def test_signature_ignores_default_range_index_values(self):
        df1 = pd.DataFrame({"a": [1, 2]})
        df2 = pd.DataFrame({"a": [10, 20]})

        assert _get_data_editor_signature(df1) == _get_data_editor_signature(df2)

    def test_signature_distinguishes_column_name_boundaries(self):
        """Column names that concatenate to the same characters but are split
        differently must yield different signatures, so adjacent names cannot be
        silently merged across their boundary."""
        df1 = pd.DataFrame([[1, 2]], columns=["a", "bc"])
        df2 = pd.DataFrame([[1, 2]], columns=["ab", "c"])

        assert _get_data_editor_signature(df1) != _get_data_editor_signature(df2)


class DataEditorStableIdTest(DeltaGeneratorTestCase):
    def _get_id(self, df: pd.DataFrame, **kwargs: Any) -> str:
        # Patch element ID registration so the same key can be reused across
        # multiple calls within a single test without raising a duplicate error.
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.data_editor(df, **kwargs)
        return self.get_delta_from_queue().new_element.dataframe.id

    def test_keyed_fixed_editor_id_stable_when_only_values_change(self):
        id1 = self._get_id(pd.DataFrame({"a": [1, 2], "b": ["x", "y"]}), key="editor")
        id2 = self._get_id(
            pd.DataFrame({"a": [10, 20], "b": ["foo", "bar"]}), key="editor"
        )

        assert id1 == id2

    @parameterized.expand(
        [
            ("columns", pd.DataFrame({"renamed": [1, 2]})),
            ("dtypes", pd.DataFrame({"a": [1.0, 2.0]})),
            ("row_count", pd.DataFrame({"a": [1, 2, 3]})),
        ]
    )
    def test_keyed_fixed_editor_id_changes_for_schema_changes(
        self, _name: str, changed_df: pd.DataFrame
    ):
        id1 = self._get_id(pd.DataFrame({"a": [1, 2]}), key="editor")
        id2 = self._get_id(changed_df, key="editor")

        assert id1 != id2

    def test_keyed_fixed_editor_id_changes_when_column_config_disables_column(self):
        """Disabling a column via column_config must reset the widget identity
        so pending edits to the now read-only column do not survive."""
        df = pd.DataFrame({"a": [1, 2], "b": [3, 4]})

        id1 = self._get_id(df, key="editor")
        id2 = self._get_id(
            df,
            key="editor",
            column_config={"a": st.column_config.Column(disabled=True)},
        )

        assert id1 != id2

    def test_keyed_fixed_editor_id_ignores_cosmetic_params(self):
        df = pd.DataFrame({"a": [1, 2], "b": [3, 4]})

        id1 = self._get_id(
            df,
            key="editor",
            width=300,
            height=200,
            column_order=["a", "b"],
            column_config={"a": "A"},
            row_height=25,
            placeholder="Empty",
            alt="First description",
        )
        id2 = self._get_id(
            df,
            key="editor",
            width=500,
            height=400,
            column_order=["b", "a"],
            column_config={"a": "Renamed A"},
            row_height=35,
            placeholder="Nothing here",
            alt="A totally different description",
        )

        assert id1 == id2

    def test_unkeyed_editor_id_changes_when_values_change(self):
        id1 = self._get_id(pd.DataFrame({"a": [1, 2]}))
        id2 = self._get_id(pd.DataFrame({"a": [10, 20]}))

        assert id1 != id2

    @parameterized.expand(["dynamic", "add", "delete"])
    def test_keyed_non_fixed_editor_id_changes_when_values_change(self, num_rows: str):
        id1 = self._get_id(pd.DataFrame({"a": [1, 2]}), key="editor", num_rows=num_rows)
        id2 = self._get_id(
            pd.DataFrame({"a": [10, 20]}), key="editor", num_rows=num_rows
        )

        assert id1 != id2

    def test_keyed_editor_id_changes_when_num_rows_mode_changes(self):
        df = pd.DataFrame({"a": [1, 2]})

        id1 = self._get_id(df, key="editor", num_rows="fixed")
        id2 = self._get_id(df, key="editor", num_rows="dynamic")

        assert id1 != id2


class DataEditorTest(DeltaGeneratorTestCase):
    def test_default_params(self):
        """Test that it can be called with a dataframe."""
        df = pd.DataFrame({"a": [1, 2, 3]})
        st.data_editor(df)

        # Get the element from the queue
        el = self.get_delta_from_queue().new_element
        proto = el.dataframe
        pd.testing.assert_frame_equal(
            convert_arrow_bytes_to_pandas_df(proto.arrow_data.data), df
        )

        # Test default width configuration (should be 'stretch')
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert el.width_config.use_stretch is True

        # Test other default values
        assert proto.editing_mode == DataframeProto.EditingMode.FIXED
        assert proto.selection_mode == []
        assert not proto.disabled
        assert proto.column_order == []
        assert proto.row_height == 0
        assert proto.form_id == ""
        assert proto.columns == "{}"
        # ID should be set
        assert proto.id != ""
        # Row height should not be set if not specified
        assert not proto.HasField("row_height")
        assert not proto.HasField("placeholder")

    def test_just_disabled_true(self):
        """Test that it can be called with disabled=True param."""
        st.data_editor(pd.DataFrame(), disabled=True)

        proto = self.get_delta_from_queue().new_element.dataframe
        assert proto.disabled

    def test_just_disabled_false(self):
        """Test that it can be called with disabled=False param."""
        st.data_editor(pd.DataFrame(), disabled=False)

        proto = self.get_delta_from_queue().new_element.dataframe
        assert not proto.disabled

    def test_just_width_height(self):
        """Test that it can be called with width and height."""
        st.data_editor(pd.DataFrame(), width=300, height=400)

        # Get the element from the queue
        el = self.get_delta_from_queue().new_element

        # Test width configuration (should be pixel width)
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert el.width_config.pixel_width == 300

        assert el.height_config.WhichOneof("height_spec") == "pixel_height"
        assert el.height_config.pixel_height == 400

    @parameterized.expand(
        [
            ("fixed", DataframeProto.EditingMode.FIXED),
            ("dynamic", DataframeProto.EditingMode.DYNAMIC),
            ("add", DataframeProto.EditingMode.ADD_ONLY),
            ("delete", DataframeProto.EditingMode.DELETE_ONLY),
        ]
    )
    def test_num_rows_parameter(self, num_rows_value: str, expected_mode: int):
        """Test that it can be called with the given num_rows value."""
        st.data_editor(pd.DataFrame(), num_rows=num_rows_value)

        proto = self.get_delta_from_queue().new_element.dataframe
        assert proto.editing_mode == expected_mode

    def test_column_order_parameter(self):
        """Test that it can be called with column_order."""
        st.data_editor(pd.DataFrame(), column_order=["a", "b"])

        proto = self.get_delta_from_queue().new_element.dataframe
        assert proto.column_order == ["a", "b"]

    def test_row_height_parameter(self):
        """Test that it can be called with row_height."""
        st.data_editor(pd.DataFrame(), row_height=100)

        proto = self.get_delta_from_queue().new_element.dataframe
        assert proto.row_height == 100

    def test_placeholder_parameter(self):
        """Test that it can be called with placeholder."""
        st.data_editor(pd.DataFrame(), placeholder="N/A")

        proto = self.get_delta_from_queue().new_element.dataframe
        assert proto.placeholder == "N/A"

    def test_data_editor_marshals_nonempty_alt_and_omits_blank_values(self) -> None:
        """A non-empty alt is stored on the proto; omitted/None/blank leave it unset."""
        df = pd.DataFrame({"A": [1, 2]})

        st.data_editor(df, alt="Editable customer list")
        el = self.get_delta_from_queue().new_element.dataframe
        assert el.HasField("alt")
        assert el.alt == "Editable customer list"

        # Each call below produces the same element ID, so clear the registry
        # to avoid a duplicate-ID error.
        self.script_run_ctx.shared.widget_ids_this_run.clear()
        st.data_editor(df)
        assert not self.get_delta_from_queue().new_element.dataframe.HasField("alt")

        self.script_run_ctx.shared.widget_ids_this_run.clear()
        st.data_editor(df, alt=None)
        assert not self.get_delta_from_queue().new_element.dataframe.HasField("alt")

        self.script_run_ctx.shared.widget_ids_this_run.clear()
        st.data_editor(df, alt="")
        assert not self.get_delta_from_queue().new_element.dataframe.HasField("alt")

        self.script_run_ctx.shared.widget_ids_this_run.clear()
        st.data_editor(df, alt="  ")
        assert not self.get_delta_from_queue().new_element.dataframe.HasField("alt")

    def test_data_editor_alt_strips_whitespace(self) -> None:
        """Leading and trailing whitespace is stripped from alt."""
        st.data_editor(pd.DataFrame({"A": [1]}), alt="  Editable list  ")
        el = self.get_delta_from_queue().new_element.dataframe
        assert el.HasField("alt")
        assert el.alt == "Editable list"

    def test_data_editor_alt_is_included_in_element_id(self) -> None:
        """Changing only alt remounts the data editor."""
        df = pd.DataFrame({"A": [1, 2]})

        def editor_id(**kwargs: object) -> str:
            # Each call below produces the same element ID, so clear the registry
            # to avoid a duplicate-ID error.
            self.script_run_ctx.shared.widget_ids_this_run.clear()
            st.data_editor(df, **kwargs)
            return self.get_delta_from_queue().new_element.dataframe.id

        with_alt = editor_id(alt="First description")
        with_other_alt = editor_id(alt="A totally different description")

        assert with_alt != ""
        assert with_alt != with_other_alt
        assert editor_id(alt="First description") == with_alt

    def test_just_use_container_width(self):
        """Test that use_container_width parameter works and shows deprecation warning."""
        with patch(
            "streamlit.elements.widgets.data_editor.show_deprecation_warning"
        ) as mock_warning:
            st.data_editor(pd.DataFrame(), use_container_width=True)

            # Check deprecation warning is shown
            mock_warning.assert_called_once()
            assert "use_container_width" in mock_warning.call_args[0][0]

        el = self.get_delta_from_queue().new_element
        # When use_container_width=True, it should set width='stretch'
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert el.width_config.use_stretch is True

    def test_use_container_width_false(self):
        """Test use_container_width=False sets width='content'."""
        with patch(
            "streamlit.elements.widgets.data_editor.show_deprecation_warning"
        ) as mock_warning:
            st.data_editor(pd.DataFrame({"a": [1, 2, 3]}), use_container_width=False)

            # Check deprecation warning is shown
            mock_warning.assert_called_once()

        el = self.get_delta_from_queue().new_element
        # When use_container_width=False, it should set width='content'
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_CONTENT.value
        )
        assert el.width_config.use_content is True

    def test_use_container_width_false_with_integer_width(self):
        """Test use_container_width=False with integer width preserves the integer."""
        with patch("streamlit.elements.widgets.data_editor.show_deprecation_warning"):
            st.data_editor(pd.DataFrame(), width=400, use_container_width=False)

        el = self.get_delta_from_queue().new_element
        # When use_container_width=False with integer width, keep the integer width
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert el.width_config.pixel_width == 400

    def test_disable_individual_columns(self):
        """Test that disable can be used to disable individual columns."""
        data_df = pd.DataFrame(
            {
                "a": pd.Series([1, 2]),
                "b": pd.Series(["foo", "bar"]),
                "c": pd.Series([1, 2]),
                "d": pd.Series(["foo", "bar"]),
            }
        )

        st.data_editor(data_df, disabled=["a", "b"])

        proto = self.get_delta_from_queue().new_element.dataframe
        assert not proto.disabled
        assert proto.columns == json.dumps(
            {"a": {"disabled": True}, "b": {"disabled": True}}
        )

    def test_outside_form(self):
        """Test that form id is marshalled correctly outside of a form."""
        st.data_editor(pd.DataFrame())

        proto = self.get_delta_from_queue().new_element.dataframe
        assert proto.form_id == ""

    def test_hide_index_true(self):
        """Test that it can be called with hide_index=True param."""
        data_df = pd.DataFrame(
            {
                "a": pd.Series([1, 2]),
                "b": pd.Series(["foo", "bar"]),
            }
        )

        st.data_editor(data_df, hide_index=True)

        proto = self.get_delta_from_queue().new_element.dataframe
        assert proto.columns == json.dumps({INDEX_IDENTIFIER: {"hidden": True}})

    def test_hide_index_false(self):
        """Test that it can be called with hide_index=False param."""
        data_df = pd.DataFrame(
            {
                "a": pd.Series([1, 2]),
                "b": pd.Series(["foo", "bar"]),
            }
        )

        st.data_editor(data_df, hide_index=False)

        proto = self.get_delta_from_queue().new_element.dataframe
        assert proto.columns == json.dumps({INDEX_IDENTIFIER: {"hidden": False}})

    @patch("streamlit.elements.widgets.data_editor._LOGGER")
    def test_hide_index_true_dynamic_non_range_index_logs_warning(
        self, mock_logger: MagicMock
    ):
        """Test that hide_index=True with dynamic rows and non-range index logs a warning."""
        df = pd.DataFrame({"a": [1, 2]}, index=["row_0", "row_1"])

        st.data_editor(df, hide_index=True, num_rows="dynamic")

        mock_logger.warning.assert_called_once()
        warning_message = mock_logger.warning.call_args[0][0]
        assert "hide_index=True" in warning_message
        # The warning message includes the mode via a format placeholder
        assert "num_rows" in warning_message

    @patch("streamlit.elements.widgets.data_editor._LOGGER")
    def test_hide_index_true_add_only_non_range_index_logs_warning(
        self, mock_logger: MagicMock
    ):
        """Test that hide_index=True with add-only rows and non-range index logs a warning."""
        df = pd.DataFrame({"a": [1, 2]}, index=["row_0", "row_1"])

        st.data_editor(df, hide_index=True, num_rows="add")

        mock_logger.warning.assert_called_once()
        warning_message = mock_logger.warning.call_args[0][0]
        assert "hide_index=True" in warning_message
        assert "num_rows" in warning_message

    @patch("streamlit.elements.widgets.data_editor._LOGGER")
    def test_hide_index_true_delete_only_non_range_index_no_warning(
        self, mock_logger: MagicMock
    ):
        """Test that hide_index=True with delete-only mode does not log a warning.

        Unlike dynamic and add modes, delete-only mode doesn't need index values
        for adding rows, so hiding the index should work without issues.
        """
        df = pd.DataFrame({"a": [1, 2]}, index=["row_0", "row_1"])

        st.data_editor(df, hide_index=True, num_rows="delete")

        mock_logger.warning.assert_not_called()

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_inside_form(self):
        """Test that form id is marshalled correctly inside of a form."""
        with st.form("form"):
            st.data_editor(pd.DataFrame())

        # 2 elements will be created: form block, widget
        assert len(self.get_all_deltas_from_queue()) == 2

        form_proto = self.get_delta_from_queue(0).add_block
        dataframe_proto = self.get_delta_from_queue(1).new_element.dataframe
        assert dataframe_proto.form_id == form_proto.form.form_id

    def test_with_dataframe_data(self):
        """Test that it can be called with a dataframe."""
        df = pd.DataFrame(
            {
                "col1": [1, 2, 3],
                "col2": ["a", "b", "c"],
                "col3": [True, False, True],
            }
        )

        return_df = st.data_editor(df)

        proto = self.get_delta_from_queue().new_element.dataframe
        pd.testing.assert_frame_equal(
            convert_arrow_bytes_to_pandas_df(proto.arrow_data.data), df
        )
        pd.testing.assert_frame_equal(return_df, df)

    @parameterized.expand(SHARED_TEST_CASES)
    def test_with_compatible_data(
        self,
        name: str,
        input_data: Any,
        metadata: CaseMetadata,
    ):
        """Test that it can be called with compatible data."""
        if metadata.expected_data_format == DataFormat.UNKNOWN:
            # We can skip formats where the expected format is unknown
            # since these cases are not expected to work.
            return

        return_data = st.data_editor(input_data)

        proto = self.get_delta_from_queue().new_element.dataframe
        reconstructed_df = convert_arrow_bytes_to_pandas_df(proto.arrow_data.data)
        assert reconstructed_df.shape[0] == metadata.expected_rows
        assert reconstructed_df.shape[1] == metadata.expected_cols

        expected_type = (
            type(input_data)
            if metadata.expected_type is None
            else metadata.expected_type
        )
        # For pyarrow arrays, use isinstance check since pandas 3.x may return
        # LargeStringArray instead of StringArray for string columns
        if metadata.expected_data_format == DataFormat.PYARROW_ARRAY:
            import pyarrow as pa

            assert isinstance(return_data, pa.Array)
        else:
            assert type(return_data) is expected_type

        if isinstance(return_data, pd.DataFrame):
            assert return_data.shape[0] == metadata.expected_rows
            assert return_data.shape[1] == metadata.expected_cols
        elif (
            # Sets in python are unordered, so we can't compare them this way.
            metadata.expected_data_format != DataFormat.SET_OF_VALUES
            and metadata.expected_type is None
        ):
            assert str(return_data) == str(input_data)

    @parameterized.expand(
        [
            (True,),
            (123,),
            ("foo",),
            (datetime.now(),),
            (st,),
        ]
    )
    def test_with_invalid_data(self, input_data: Any):
        """Test that it raises an exception when called with invalid data."""
        with pytest.raises(StreamlitAPIException):
            st.data_editor(input_data)

    def test_disables_columns_when_incompatible(self):
        """Test that Arrow incompatible columns are disabled (configured as non-editable)."""
        data_df = pd.DataFrame(
            {
                "a": pd.Series([1, 2]),
                "b": pd.Series(["foo", "bar"]),
                "c": pd.Series([1, "foo"]),  # Incompatible
                "d": pd.Series([1 + 2j, 3 + 4j]),  # Incompatible
            }
        )
        st.data_editor(data_df)

        proto = self.get_delta_from_queue().new_element.dataframe
        columns_config = json.loads(proto.columns)

        assert "a" not in columns_config
        assert "b" not in columns_config
        assert columns_config["c"]["disabled"]
        assert columns_config["d"]["disabled"]

    def test_disables_columns_with_inconsistently_nested_lists(self) -> None:
        """Test that columns of lists PyArrow cannot serialize are disabled.

        Regression test for https://github.com/streamlit/streamlit/issues/9380
        """
        data_df = pd.DataFrame(
            {
                "a": pd.Series([[1, 2], [3, 4]]),
                # PyArrow cannot mix list nesting levels within one column:
                "b": pd.Series([[1, 2], [[1, 2], [3, 4]]]),
            }
        )
        st.data_editor(data_df)

        proto = self.get_delta_from_queue().new_element.dataframe
        columns_config = json.loads(proto.columns)

        assert "a" not in columns_config
        assert columns_config["b"]["disabled"]

    @parameterized.expand(
        [
            (
                "polygon_and_multipolygon",
                [
                    [[[0, 0], [1, 0], [1, 1], [0, 0]]],
                    [[[[0, 0], [1, 0], [1, 1], [0, 0]]]],
                ],
            ),
            # PyArrow raises OverflowError instead of one of its own errors here:
            ("int_too_large_for_int64", [[2**70], [1]]),
        ]
    )
    def test_disables_and_stringifies_columns_detected_by_arrow_retry(
        self, _name: str, values: list[Any]
    ) -> None:
        """Test that columns fixed after a failed Arrow conversion are stringified
        and disabled.

        These columns are only detected once the Arrow serialization fails, so the
        column config has to be updated from that retry as well.
        """
        data_df = pd.DataFrame({"col1": pd.Series(values)})
        expected_values = [str(value) for value in values]

        return_df = st.data_editor(data_df)

        proto = self.get_delta_from_queue().new_element.dataframe
        columns_config = json.loads(proto.columns)

        assert columns_config["col1"]["disabled"]
        reconstructed_df = convert_arrow_bytes_to_pandas_df(proto.arrow_data.data)
        assert reconstructed_df["col1"].tolist() == expected_values
        assert return_df["col1"].tolist() == expected_values

    @parameterized.expand([("INFO", False), ("DEBUG", True)])
    def test_arrow_retry_logs_traceback_only_at_debug(
        self, level: str, expect_traceback: bool
    ) -> None:
        """Test that the Arrow retry logs the conversion error in one line and only
        includes the traceback at debug level."""
        data_df = pd.DataFrame({"col1": pd.Series([[2**70], [1]])})

        with self.assertLogs(
            logger="streamlit.elements.widgets.data_editor", level=level
        ) as cm:
            st.data_editor(data_df)

        retry_records = [
            record
            for record in cm.records
            if "is not Arrow-compatible" in record.getMessage()
        ]
        assert len(retry_records) == 1
        assert retry_records[0].levelname == "INFO"
        assert "too large to convert" in retry_records[0].getMessage()
        assert bool(retry_records[0].exc_info) is expect_traceback

    def test_disables_incompatible_columns_under_flattened_multiindex_name(
        self,
    ) -> None:
        """Test that the disabled config uses the flattened MultiIndex column name.

        Hierarchical column headers are flattened for editing, so a config keyed by
        the original tuple would not match any column on the frontend.
        """
        data_df = pd.DataFrame(
            {
                ("a", "b"): pd.Series([1, "foo"]),  # Incompatible
                ("c", "d"): pd.Series([1, 2]),
            }
        )
        assert isinstance(data_df.columns, pd.MultiIndex)

        st.data_editor(data_df)

        proto = self.get_delta_from_queue().new_element.dataframe
        columns_config = json.loads(proto.columns)

        assert columns_config["a_b"]["disabled"]
        assert "c_d" not in columns_config

    def test_raises_when_arrow_retry_cannot_fix_the_dataframe(self) -> None:
        """Test that a dataframe that stays Arrow incompatible raises.

        The retry only stringifies columns, so a mixed-type index still fails the
        second Arrow conversion.
        """
        data_df = pd.DataFrame({"a": [1, 2]}, index=pd.Index([1, "x"]))

        with pytest.raises(
            StreamlitDataframeConversionError, match="Unable to convert dataframe"
        ):
            st.data_editor(data_df)

    @parameterized.expand(
        [
            (pd.PeriodIndex(["2020-01-01", "2020-01-02", "2020-01-03"], freq="D"),),
            (pd.TimedeltaIndex(["1 day", "2 days", "3 days"]),),
            (pd.MultiIndex.from_tuples([("a", "b"), ("c", "d"), ("e", "f")]),),
        ]
    )
    def test_with_unsupported_index(self, index: pd.Index):
        """Test that it raises an exception when called with data that has an unsupported index."""
        df = pd.DataFrame(
            {
                "col1": [1, 2, 3],
                "col2": ["a", "b", "c"],
                "col3": [True, False, True],
            }
        )
        df = df.set_index(index)

        with pytest.raises(StreamlitAPIException):
            st.data_editor(df)

    @parameterized.expand(
        [
            (pd.RangeIndex(0, 3, 1),),
            (pd.Index([1, 2, -3], dtype="int64"),),
            (pd.Index([1, 2, 3], dtype="uint64"),),
            (pd.Index([1.0, 2.0, 3.0], dtype="float"),),
            (pd.Index(["a", "b", "c"]),),
            (pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-03"]),),
            (pd.CategoricalIndex(["a", "b", "c"], categories=["a", "b", "c"]),),
        ]
    )
    def test_with_supported_index(self, index: pd.Index):
        """Test that supported indices raise no exceptions."""
        df = pd.DataFrame(
            {
                "col1": [1, 2, 3],
                "col2": ["a", "b", "c"],
                "col3": [True, False, True],
            }
        )
        df = df.set_index(index)
        # This should run without an issue and return a valid dataframe
        return_df = st.data_editor(df)
        assert isinstance(return_df, pd.DataFrame)

    def test_check_type_compatibilities(self):
        """Test that _check_type_compatibilities raises an exception when called with incompatible data."""
        df = pd.DataFrame({"col1": [1, 2, 3], "col2": ["a", "b", "c"]})

        schema = {
            INDEX_IDENTIFIER: ColumnDataKind.INTEGER,
            "col1": ColumnDataKind.INTEGER,
            "col2": ColumnDataKind.STRING,
        }

        with pytest.raises(StreamlitAPIException):
            _check_type_compatibilities(
                df,
                {
                    "col1": {"type_config": {"type": "text"}},
                    "col2": {"type_config": {"type": "text"}},
                },
                schema,
            )

        with pytest.raises(StreamlitAPIException):
            _check_type_compatibilities(
                df,
                {
                    "col1": {"type_config": {"type": "date"}},
                    "col2": {"type_config": {"type": "text"}},
                },
                schema,
            )

        # This one should work
        _check_type_compatibilities(
            df,
            {
                "col1": {"type_config": {"type": "checkbox"}},
                "col2": {"type_config": {"type": "text"}},
            },
            schema,
        )

    @unittest.skipIf(
        is_pandas_version_less_than("2.0.0") is False,
        "This test only runs if pandas is < 2.0.0",
    )
    def test_with_old_supported_index(self):
        """Test that supported old index types raise no exceptions.

        Int64Index, UInt64Index, Float64Index were deprecated in pandas 2.x, but we
        still support them for older versions of pandas.
        """

        for index in [
            pd.Int64Index([1, 2, -3]),
            pd.UInt64Index([1, 2, 3]),
            pd.Float64Index([1.0, 2.0, 3.0]),
        ]:
            df = pd.DataFrame(
                {
                    "col1": [1, 2, 3],
                    "col2": ["a", "b", "c"],
                    "col3": [True, False, True],
                }
            )
            df = df.set_index(index)
            # This should run without an issue and return a valid dataframe
            return_df = st.data_editor(df)
            assert isinstance(return_df, pd.DataFrame)

    def test_works_with_multiindex_column_headers(self):
        """Test that it works with multiindex column headers."""
        df = pd.DataFrame(
            index=[0, 1],
            columns=[[2, 3, 4], ["c1", "c2", "c3"]],
            data=np.arange(0, 6, 1).reshape(2, 3),
        )

        return_df = st.data_editor(df)

        proto = self.get_delta_from_queue().new_element.dataframe
        pd.testing.assert_frame_equal(
            convert_arrow_bytes_to_pandas_df(proto.arrow_data.data), return_df
        )
        assert return_df.columns.to_list() == ["2_c1", "3_c2", "4_c3"]

    def test_pandas_styler_support(self):
        """Test that it supports Pandas styler styles."""
        df = pd.DataFrame(
            index=[0, 1],
            columns=[[2, 3, 4], ["c1", "c2", "c3"]],
            data=np.arange(0, 6, 1).reshape(2, 3),
        )
        styler = df.style
        styler.highlight_max(axis=None)
        st.data_editor(styler, key="styler_editor")

        proto = self.get_delta_from_queue().new_element.dataframe
        assert (
            proto.arrow_data.styler.styles
            == "#T_be55047acf_row1_col2 { background-color: yellow }"
        )

        # Check that different delta paths lead to different element ids
        st.container().data_editor(styler, width=99)
        # delta path is: [0, 1, 0]
        proto = self.get_delta_from_queue().new_element.dataframe
        assert (
            proto.arrow_data.styler.styles
            == "#T_f74f894054_row1_col2 { background-color: yellow }"
        )

        st.container().container().data_editor(styler, width=100)
        # delta path is: [0, 2, 0, 0]
        proto = self.get_delta_from_queue().new_element.dataframe
        assert (
            proto.arrow_data.styler.styles
            == "#T_8b1f1a9d3a_row1_col2 { background-color: yellow }"
        )

    def test_duplicate_column_names_raise_exception(self):
        """Test that duplicate column names raise an exception."""
        # create a dataframe with duplicate columns
        df = pd.DataFrame({"duplicated": [1, 2, 3], "col2": [4, 5, 6]})
        df.columns = ["duplicated", "duplicated"]

        # StreamlitAPIException should be raised
        with pytest.raises(StreamlitAPIException):
            _check_column_names(df)

    def test_non_string_column_names_are_converted_to_string(self):
        """Test that non-string column names are converted to string."""
        # create a dataframe with non-string columns
        df = pd.DataFrame(
            0, ["John", "Sarah", "Jane"], pd.Index(range(1, 4), name="year")
        )
        assert pd.api.types.infer_dtype(df.columns) != "string"
        return_df = st.data_editor(df)
        assert pd.api.types.infer_dtype(return_df.columns) == "string"
        # The column axis name (for example, from a pivot) is kept.
        assert return_df.columns.name == "year"

    @patch(
        "streamlit.elements.widgets.data_editor.register_widget",
        MagicMock(
            return_value=RegisterWidgetResult(
                {"edited_rows": {}, "added_rows": [], "deleted_rows": [0, 2]},
                False,
            )
        ),
    )
    def test_returns_dataframe_without_deleted_rows(self):
        """Test that the returned dataframe excludes rows deleted in the editor."""
        df = pd.DataFrame({"col": [1, 2, 3]})

        return_df = st.data_editor(df, num_rows="dynamic")

        assert return_df["col"].tolist() == [2]
        # The input dataframe is not modified.
        assert df["col"].tolist() == [1, 2, 3]

    @parameterized.expand(
        [
            ("series", lambda: pd.Series([1, 2, 3]), list),
            (
                "ndarray_2d",
                lambda: np.array([[1, 2], [3, 4]]),
                lambda a: a[:, 0].tolist(),
            ),
            ("pyarrow_array", lambda: pa.array([1, 2, 3]), lambda a: a.to_pylist()),
        ]
    )
    @patch(
        "streamlit.elements.widgets.data_editor.register_widget",
        MagicMock(
            return_value=RegisterWidgetResult(
                {"edited_rows": {0: {"0": 99}}, "added_rows": [], "deleted_rows": []},
                False,
            )
        ),
    )
    def test_returns_edits_without_modifying_input(
        self,
        _name: str,
        factory: Callable[[], Any],
        first_column: Callable[[Any], list[Any]],
    ) -> None:
        """Test that cell edits change the returned data, not the input data."""
        data = factory()
        before = first_column(data)

        return_data = st.data_editor(data)

        assert first_column(return_data)[0] == 99
        assert first_column(data) == before

    def test_index_column_name_raises_exception(self):
        """Test that an index column name raises an exception."""
        # create a dataframe with a column named "_index"
        df = pd.DataFrame({INDEX_IDENTIFIER: [1, 2, 3], "col2": [4, 5, 6]})

        # StreamlitAPIException should be raised
        with pytest.raises(StreamlitAPIException):
            _check_column_names(df)

    def test_column_names_are_unique(self):
        """Test that unique column names do not raise an exception."""
        # create a dataframe with unique columns
        df = pd.DataFrame({"col1": [1, 2, 3], "col2": [4, 5, 6]})

        # no exception should be raised here
        _check_column_names(df)

    def test_shows_cached_widget_replay_warning(self):
        """Test that a warning is shown when this widget is used inside a cached function."""
        st.cache_data(lambda: st.data_editor(pd.DataFrame()))()

        # The widget itself is still created, so we need to go back one element more:
        el = self.get_delta_from_queue(-3).new_element.exception
        assert el.type == "CachedWidgetWarning"
        assert el.is_warning

    def test_width_content(self):
        """Test that width='content' sets widthConfig correctly."""
        st.data_editor(pd.DataFrame({"a": [1, 2, 3]}), width="content")

        el = self.get_delta_from_queue().new_element
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_CONTENT.value
        )
        assert el.width_config.use_content is True

    def test_width_stretch_explicit(self):
        """Test that width='stretch' sets widthConfig correctly."""
        st.data_editor(pd.DataFrame({"a": [1, 2, 3]}), width="stretch")

        el = self.get_delta_from_queue().new_element
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert el.width_config.use_stretch is True

    def test_height_auto_default(self):
        """Test that default height='auto' doesn't set heightConfig."""
        st.data_editor(pd.DataFrame({"a": [1, 2, 3]}))

        el = self.get_delta_from_queue().new_element
        # height="auto" is the default and shouldn't set heightConfig
        assert el.height_config.WhichOneof("height_spec") is None

    def test_height_integer(self):
        """Test that integer height sets heightConfig correctly."""
        st.data_editor(pd.DataFrame({"a": [1, 2, 3]}), height=500)

        el = self.get_delta_from_queue().new_element
        assert el.height_config.WhichOneof("height_spec") == "pixel_height"
        assert el.height_config.pixel_height == 500

    def test_height_stretch(self):
        """Test that height='stretch' sets heightConfig correctly."""
        st.data_editor(pd.DataFrame({"a": [1, 2, 3]}), height="stretch")

        el = self.get_delta_from_queue().new_element
        assert (
            el.height_config.WhichOneof("height_spec")
            == HeightConfigFields.USE_STRETCH.value
        )
        assert el.height_config.use_stretch is True

    def test_height_content(self):
        """Test that height='content' sets heightConfig correctly."""
        st.data_editor(pd.DataFrame({"a": [1, 2, 3]}), height="content")

        el = self.get_delta_from_queue().new_element
        assert (
            el.height_config.WhichOneof("height_spec")
            == HeightConfigFields.USE_CONTENT.value
        )
        assert el.height_config.use_content is True


def test_apply_row_additions_is_noop_for_empty_added_rows() -> None:
    """An empty additions list leaves the dataframe unchanged."""
    df = pd.DataFrame({"a": [1, 2]})
    original = df.copy()
    schema = determine_dataframe_schema(df, pa.Table.from_pandas(df).schema)
    _apply_row_additions(df, [], schema)
    pd.testing.assert_frame_equal(df, original)


def test_check_type_compatibilities_skips_type_config_without_type() -> None:
    """A type_config mapping with no ``type`` is ignored rather than raising."""
    df = pd.DataFrame({"col1": [1, 2, 3]})
    schema = {
        INDEX_IDENTIFIER: ColumnDataKind.INTEGER,
        "col1": ColumnDataKind.INTEGER,
    }
    _check_type_compatibilities(df, {"col1": {"type_config": {}}}, schema)


def test_data_editor_signature_falls_back_when_index_hash_raises() -> None:
    """Unhashable index values fall back to a string encoding of the index."""
    df_a = pd.DataFrame({"a": [1, 2]})
    df_a.index = pd.Index([[1], [2]], dtype=object)
    df_b = pd.DataFrame({"a": [1, 2]})
    df_b.index = pd.Index([[9], [8]], dtype=object)
    with patch(
        "pandas.util.hash_pandas_object",
        side_effect=TypeError("unhashable"),
    ):
        sig_a = _get_data_editor_signature(df_a)
        sig_a_again = _get_data_editor_signature(df_a)
        sig_b = _get_data_editor_signature(df_b)
    assert sig_a == sig_a_again
    assert sig_a != sig_b


class DataEditorOnChangeModeTest(DeltaGeneratorTestCase):
    """Test on_change mode functionality (rerun, ignore, callable)."""

    @parameterized.expand(
        [
            ("ignore", "ignore", True),
            ("rerun", "rerun", False),
            ("none", None, False),
            ("callback", lambda: None, False),
        ]
    )
    def test_on_change_mode_sets_ignore_rerun_proto_field(
        self, _name: str, on_change: Any, expected_ignore_rerun: bool
    ) -> None:
        """Test that on_change modes correctly set the ignore_rerun proto field."""
        st.data_editor(pd.DataFrame({"a": [1]}), on_change=on_change)

        c = self.get_delta_from_queue().new_element.dataframe
        assert c.ignore_rerun is expected_ignore_rerun

    def test_on_change_invalid_mode_raises_exception(self) -> None:
        """Test that invalid on_change mode raises StreamlitValueError."""
        with pytest.raises(st.errors.StreamlitValueError) as exc_info:
            st.data_editor(pd.DataFrame({"a": [1]}), on_change="invalid")

        assert "on_change" in str(exc_info.value)
        assert "'rerun'" in str(exc_info.value)
        assert "'ignore'" in str(exc_info.value)
        assert "a callback function" in str(exc_info.value)

    def test_on_change_non_string_value_raises_exception(self) -> None:
        """Test that a non-string, non-callable on_change raises StreamlitValueError."""
        with pytest.raises(st.errors.StreamlitValueError) as exc_info:
            st.data_editor(
                pd.DataFrame({"a": [1]}),
                on_change=[],  # type: ignore[arg-type]
            )

        assert "on_change" in str(exc_info.value)

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_on_change_ignore_allowed_inside_form(self) -> None:
        """Test that on_change='ignore' inside a form does not raise."""
        with st.form("form"):
            st.data_editor(pd.DataFrame({"a": [1]}), on_change="ignore")

        c = self.get_delta_from_queue(1).new_element.dataframe
        assert c.ignore_rerun is True


@pytest.mark.parametrize("error_type", [TypeError, ValueError, OverflowError])
def test_apply_row_additions_skips_row_rejected_on_assignment(
    error_type: type[Exception],
) -> None:
    """A row pandas rejects on assignment is skipped and does not consume an index."""
    df = pd.DataFrame({"col": [1, 2, 3]})
    dataframe_schema = determine_dataframe_schema(df, _get_arrow_schema(df))
    loc_indexer_type = type(df.loc)
    original_setitem = loc_indexer_type.__setitem__
    rejected_rows: list[Any] = []

    def reject_first_row(indexer: Any, key: Any, value: Any) -> None:
        if not rejected_rows:
            rejected_rows.append(value)
            raise error_type("rejected")
        original_setitem(indexer, key, value)

    with (
        patch.object(loc_indexer_type, "__setitem__", reject_first_row),
        patch("streamlit.elements.widgets.data_editor._LOGGER") as mock_logger,
    ):
        _apply_row_additions(df, [{"col": 4}, {"col": 5}], dataframe_schema)

    assert rejected_rows == [{"col": 4}]
    assert df.index.tolist() == [0, 1, 2, 3]
    assert df["col"].tolist() == [1, 2, 3, 5]
    mock_logger.warning.assert_called_once_with(
        "Failed to add row. Row addition skipped.", exc_info=ANY
    )


class DataEditorCommitEditsValidationTest(DeltaGeneratorTestCase):
    """Test call-time validation and proto flags for ``commit_edits``."""

    def test_requires_key(self) -> None:
        """``commit_edits`` without ``key`` raises StreamlitMissingRequiredParameterError."""
        df = pd.DataFrame({"a": [1, 2]})
        with pytest.raises(StreamlitMissingRequiredParameterError) as exc_info:
            st.data_editor(df, commit_edits=lambda s, e, _ed: e)
        assert "key" in str(exc_info.value)

    @parameterized.expand(
        [
            ("on_change_callable", {"on_change": lambda: None}),
            ("on_change_ignore", {"on_change": "ignore"}),
            ("args", {"args": (1,)}),
            ("kwargs", {"kwargs": {"x": 1}}),
        ]
    )
    def test_mutually_exclusive_with_on_change_args_kwargs(
        self, _name: str, bad_kwargs: dict[str, Any]
    ) -> None:
        """``commit_edits`` cannot be combined with on_change, args, or kwargs."""
        df = pd.DataFrame({"a": [1, 2]})
        with pytest.raises(StreamlitIncompatibleParametersError):
            st.data_editor(
                df,
                key="ed",
                commit_edits=lambda s, e, _ed: e,
                **bad_kwargs,
            )

    @parameterized.expand([("rerun", "rerun"), ("none", None)])
    def test_allows_default_on_change_rerun_or_none(
        self, _name: str, on_change_val: Any
    ) -> None:
        """``on_change='rerun'`` and ``on_change=None`` are allowed with commit_edits."""
        df = pd.DataFrame({"a": [1, 2]})
        st.data_editor(
            df,
            key=f"ed_{on_change_val}",
            on_change=on_change_val,
            commit_edits=lambda s, e, _ed: e,
        )
        proto = self.get_delta_from_queue().new_element.dataframe
        assert proto.disable_on_edit is True
        assert proto.clear_editing_state is False

    def test_disallowed_inside_form(self) -> None:
        """``commit_edits`` inside ``st.form`` raises StreamlitInvalidLayoutContextError."""
        df = pd.DataFrame({"a": [1, 2]})
        with (
            st.form("my_form"),
            pytest.raises(StreamlitInvalidLayoutContextError),
        ):
            st.data_editor(df, key="ed_form", commit_edits=lambda s, e, _ed: e)

    def test_disallowed_with_pandas_styler(self) -> None:
        """``commit_edits`` with ``pandas.Styler`` raises StreamlitAPIException."""
        df = pd.DataFrame({"a": [1, 2]})
        with pytest.raises(StreamlitAPIException) as exc_info:
            st.data_editor(df.style, key="ed_styler", commit_edits=lambda s, e, _ed: e)
        assert exc_info.value.error_id == "data-editor-commit-edits-unsupported-styler"

    def test_rejects_non_callable_commit_edits(self) -> None:
        """A non-callable ``commit_edits`` raises StreamlitInvalidParameterTypeError."""
        df = pd.DataFrame({"a": [1, 2]})
        with pytest.raises(StreamlitInvalidParameterTypeError):
            st.data_editor(
                df,
                key="ed_not_callable",
                commit_edits="not_a_fn",  # type: ignore[arg-type]
            )

    def test_rejects_async_function_and_async_callable(self) -> None:
        """Async functions and async ``__call__`` objects raise StreamlitAPIException."""
        df = pd.DataFrame({"a": [1, 2]})

        async def async_fn(
            s: pd.DataFrame, e: pd.DataFrame, _ed: DataEditorState
        ) -> pd.DataFrame:
            return e

        class AsyncCallable:
            async def __call__(
                self, s: pd.DataFrame, e: pd.DataFrame, _ed: DataEditorState
            ) -> pd.DataFrame:
                return e

        for bad in (async_fn, AsyncCallable()):
            with pytest.raises(StreamlitAPIException) as exc_info:
                st.data_editor(
                    df,
                    key="ed_async",
                    commit_edits=bad,  # type: ignore[arg-type]
                )
            assert exc_info.value.error_id == "data-editor-commit-edits-async-callback"

    def test_proto_flags_without_commit_edits(self) -> None:
        """Without ``commit_edits``, disable_on_edit and clear_editing_state are False."""
        df = pd.DataFrame({"a": [1, 2]})
        st.data_editor(df, key="plain")
        proto = self.get_delta_from_queue().new_element.dataframe
        assert proto.disable_on_edit is False
        assert proto.clear_editing_state is False


def test_commit_edits_signature_excludes_row_count_and_index_values() -> None:
    """Signature with commit_edits semantics stays stable across row/index changes."""
    df_a = pd.DataFrame({"a": [1, 2]}, index=pd.Index(["r1", "r2"], name="id"))
    df_b = pd.DataFrame({"a": [10, 20, 30]}, index=pd.Index(["x", "y", "z"], name="id"))
    schema_a = _get_arrow_schema(df_a)
    schema_b = _get_arrow_schema(df_b)
    sig_a = _compute_data_editor_signature(
        data_df=df_a,
        data_format=DataFormat.PANDAS_DATAFRAME,
        arrow_schema=schema_a,
        dataframe_schema=determine_dataframe_schema(df_a, schema_a),
        disabled=False,
        include_row_count=False,
        include_index_values=False,
    )
    sig_b = _compute_data_editor_signature(
        data_df=df_b,
        data_format=DataFormat.PANDAS_DATAFRAME,
        arrow_schema=schema_b,
        dataframe_schema=determine_dataframe_schema(df_b, schema_b),
        disabled=False,
        include_row_count=False,
        include_index_values=False,
    )
    assert sig_a == sig_b


def test_commit_edits_cell_edit_add_delete_and_state_clearing() -> None:
    """Full lifecycle: cell edit, add, delete persist, clear edits, keep stable id."""

    def script() -> None:
        import pandas as pd

        import streamlit as st
        from streamlit.typing import DataEditorState

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame(
                {"id": [101, 102, 103], "name": ["a", "b", "c"], "qty": [1, 2, 3]}
            )
        if "calls" not in st.session_state:
            st.session_state.calls = []

        def commit(
            source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            edits: DataEditorState,
        ) -> pd.DataFrame:
            assert isinstance(edits, DataEditorState)
            # Verify both attribute and bracket access on read-only DataEditorState.
            assert edits.edited_rows == edits["edited_rows"]
            assert edits.added_rows == edits["added_rows"]
            assert edits.deleted_rows == edits["deleted_rows"]
            try:
                edits["edited_rows"] = {}  # type: ignore[index]
                raise AssertionError("DataEditorState must be read-only")
            except TypeError:
                pass

            deleted_ids = [int(source_df.iloc[pos]["id"]) for pos in edits.deleted_rows]
            st.session_state.calls.append(
                {
                    "source_len": len(source_df),
                    "edited_len": len(edited_df),
                    "deleted_ids": deleted_ids,
                    "added_count": len(edits.added_rows),
                    "edited_rows": dict(edits.edited_rows),
                }
            )
            committed = edited_df.reset_index(drop=True)
            # Fill auto-generated id for any added row to simulate DB write-back.
            committed["id"] = committed["id"].fillna(999).astype("int64")
            committed["qty"] = committed["qty"].fillna(0).astype("int64")
            committed["name"] = committed["name"].fillna("")
            st.session_state.df = committed
            return committed

        result = st.data_editor(
            st.session_state.df,
            key="orders",
            num_rows="dynamic",
            commit_edits=commit,
        )
        st.session_state.last_result = result
        st.session_state.post_edits = dict(st.session_state["orders"])

    at = AppTest.from_function(script).run()
    assert not at.exception
    assert at.session_state.calls == []
    first_id = at.dataframe[0].proto.id
    assert at.dataframe[0].proto.disable_on_edit is True
    assert at.dataframe[0].proto.clear_editing_state is False

    # Submit a combined cell edit, deletion, and addition.
    at.session_state["orders"] = {
        "edited_rows": {0: {"qty": 10}},
        "added_rows": [{"name": "d", "qty": 4}],
        "deleted_rows": [1],
    }
    at.run()
    assert not at.exception
    assert len(at.session_state.calls) == 1
    assert at.session_state.calls[0] == {
        "source_len": 3,
        "edited_len": 3,
        "deleted_ids": [102],
        "added_count": 1,
        "edited_rows": {0: {"qty": 10}},
    }
    assert at.dataframe[0].proto.clear_editing_state is True
    assert at.session_state.post_edits == {
        "edited_rows": {},
        "added_rows": [],
        "deleted_rows": [],
    }
    assert at.session_state.last_result["id"].tolist() == [101, 103, 999]
    assert at.session_state.last_result["qty"].tolist() == [10, 3, 4]
    # Verify the rendered proto arrow payload and AppTest .value reflect the committed dataframe.
    rendered = convert_arrow_bytes_to_pandas_df(at.dataframe[0].proto.arrow_data.data)
    assert rendered["id"].tolist() == [101, 103, 999]
    assert at.data_editor[0].value["id"].tolist() == [101, 103, 999]
    # Next rerun with updated dataframe preserves element_id and does not re-run commit.
    at.run()
    assert at.dataframe[0].proto.id == first_id
    assert at.dataframe[0].proto.clear_editing_state is False
    assert len(at.session_state.calls) == 1


def test_commit_edits_reject_by_returning_source_df_and_repeat_edit() -> None:
    """Returning source_df clears pending edits and allows repeating the same edit."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        df = pd.DataFrame({"amount": [10, 20]})

        def commit(
            source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            if (edited_df["amount"] < 0).any():
                st.toast("Negative amount rejected")
                return source_df
            return edited_df

        res = st.data_editor(df, key="ed", commit_edits=commit)
        st.session_state.last_res = res

    at = AppTest.from_function(script).run()
    assert at.session_state.calls == 0

    bad_edit = {
        "edited_rows": {0: {"amount": -5}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.session_state["ed"] = bad_edit
    at.run()
    assert not at.exception
    assert at.session_state.calls == 1
    assert at.dataframe[0].proto.clear_editing_state is True
    assert at.session_state.last_res["amount"].tolist() == [10, 20]
    assert dict(at.session_state["ed"]) == {
        "edited_rows": {},
        "added_rows": [],
        "deleted_rows": [],
    }

    # Repeating the exact same edit must invoke commit_edits again.
    at.session_state["ed"] = bad_edit
    at.run()
    assert at.session_state.calls == 2
    assert at.dataframe[0].proto.clear_editing_state is True


def test_commit_edits_exception_preserves_edits_and_skips_unrelated_rerun() -> None:
    """Callback error preserves edits, returns baseline, skips unrelated reruns, and retries on new edit."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame({"val": [1, 2]})
        if "calls" not in st.session_state:
            st.session_state.calls = 0

        st.button("Unrelated")

        def commit(
            source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            # Mutate source_df before raising to verify baseline defensive copy.
            source_df.loc[0, "val"] = 9999
            if int(edited_df.loc[0, "val"]) < 0:
                raise ValueError("Value must be non-negative")
            st.session_state.df = edited_df
            return edited_df

        res = st.data_editor(st.session_state.df, key="ed", commit_edits=commit)
        st.session_state.last_res = res

    at = AppTest.from_function(script).run()
    assert at.session_state.calls == 0

    # Trigger failing commit.
    at.session_state["ed"] = {
        "edited_rows": {0: {"val": -1}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 1
    assert "Value must be non-negative" in at.exception[0].message
    assert at.session_state.calls == 1
    assert at.dataframe[0].proto.clear_editing_state is False
    # Baseline returned untouched despite source_df mutation inside callback.
    assert at.session_state.last_res["val"].tolist() == [1, 2]
    assert at.session_state["ed"]["edited_rows"] == {0: {"val": -1}}

    # Unrelated button click must NOT re-invoke commit_edits.
    at.button[0].click().run()
    assert len(at.exception) == 0
    assert at.session_state.calls == 1
    assert at.session_state["ed"]["edited_rows"] == {0: {"val": -1}}
    assert at.session_state.last_res["val"].tolist() == [1, 2]

    # Making a valid edit re-invokes commit_edits, succeeds, and clears edits.
    at.session_state["ed"] = {
        "edited_rows": {0: {"val": 42}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 0
    assert at.session_state.calls == 2
    assert at.dataframe[0].proto.clear_editing_state is True
    assert at.session_state.last_res["val"].tolist() == [42, 2]
    assert at.session_state["ed"]["edited_rows"] == {}


@pytest.mark.parametrize("control_flow", ["rerun", "stop"])
def test_commit_edits_rerun_or_stop_in_callback_preserves_edits_without_retry(
    control_flow: str,
) -> None:
    """``st.rerun()`` and ``st.stop()`` propagate untouched and preserve pending edits."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        df = pd.DataFrame({"val": [1, 2]})
        mode = st.session_state.get("mode", "stop")

        def commit(
            source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            if mode == "rerun":
                st.rerun()
            st.stop()

        st.data_editor(df, key="ed", commit_edits=commit)
        st.session_state.after_editor = st.session_state.get("after_editor", 0) + 1

    at = AppTest.from_function(script)
    at.session_state["mode"] = control_flow
    at.run()
    assert at.session_state.calls == 0
    assert at.session_state.after_editor == 1

    at.session_state["ed"] = {
        "edited_rows": {0: {"val": 7}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert not at.exception
    # Ran exactly once (no infinite loop for st.rerun) and edits remain preserved.
    assert at.session_state.calls == 1
    assert at.session_state["ed"]["edited_rows"] == {0: {"val": 7}}
    # Editor stays mounted on st.stop() so browser widget state stays in sync,
    # while code after st.data_editor does not execute on the stopped run.
    assert len(at.dataframe) == 1
    assert at.dataframe[0].proto.clear_editing_state is False
    if control_flow == "stop":
        assert at.session_state.after_editor == 1


@pytest.mark.parametrize(
    ("bad_return_kind", "expected_substring"),
    [
        ("none", "pandas.DataFrame"),
        ("dict", "pandas.DataFrame"),
        ("coroutine", "pandas.DataFrame"),
        ("col_added", "column names and order"),
        ("col_reordered", "column names and order"),
        ("range_to_index", "reset_index(drop=True)"),
        ("multi_index", "unsupported index type"),
        ("index_name_changed", "index structure and names"),
        ("dtype_changed", "dtype='Int64'"),
    ],
    ids=[
        "none",
        "dict",
        "coroutine",
        "col_added",
        "col_reordered",
        "range_to_index",
        "multi_index",
        "index_name_changed",
        "dtype_changed",
    ],
)
def test_commit_edits_schema_validation_rejects_incompatible_returns(
    bad_return_kind: str,
    expected_substring: str,
) -> None:
    """Incompatible callback returns raise StreamlitAPIException and preserve edits."""

    def script() -> None:
        from typing import Any  # noqa: F401

        import pandas as pd

        import streamlit as st

        df = pd.DataFrame({"a": [1, 2, 3, 4], "b": ["w", "x", "y", "z"]})
        kind = st.session_state["kind"]

        def commit(
            source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> Any:
            if kind == "none":
                return None
            if kind == "dict":
                return {"a": [1]}
            if kind == "coroutine":

                async def _coro() -> pd.DataFrame:
                    return edited_df

                return _coro()
            if kind == "col_added":
                out = edited_df.copy()
                out["c"] = 0
                return out
            if kind == "col_reordered":
                return edited_df[["b", "a"]]
            if kind == "range_to_index":
                # Dropping a middle row from a RangeIndex downgrades to Index.
                return edited_df.drop(index=[1])
            if kind == "multi_index":
                out = edited_df.copy()
                out.index = pd.MultiIndex.from_tuples([(i, i) for i in range(4)])
                return out
            if kind == "index_name_changed":
                out = edited_df.copy()
                out.index = pd.RangeIndex(0, len(out), name="renamed")
                return out
            if kind == "dtype_changed":
                out = edited_df.copy()
                out["a"] = out["a"].astype("float64")
                return out
            return edited_df

        res = st.data_editor(df, key="ed", commit_edits=commit)
        st.session_state.last_res = res

    at = AppTest.from_function(script)
    at.session_state["kind"] = bad_return_kind
    at.run()

    at.session_state["ed"] = {
        "edited_rows": {0: {"a": 99}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 1
    assert at.exception[0].proto.type == "streamlit.errors.StreamlitAPIException"
    assert expected_substring in at.exception[0].message
    assert at.dataframe[0].proto.clear_editing_state is False
    assert at.session_state["ed"]["edited_rows"] == {0: {"a": 99}}
    # Baseline returned, not the rejected result.
    assert at.session_state.last_res["a"].tolist() == [1, 2, 3, 4]


def test_commit_edits_allows_empty_dataframe_with_matching_dtypes() -> None:
    """Deleting all rows and returning a 0-row typed DataFrame succeeds."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame(
                {
                    "a": pd.Series([1, 2], dtype="int64"),
                    "b": pd.Series(["x", "y"], dtype="string"),
                }
            )

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            committed = edited_df.reset_index(drop=True)
            st.session_state.df = committed
            return committed

        st.session_state.res = st.data_editor(
            st.session_state.df,
            key="ed",
            num_rows="delete",
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    at.session_state["ed"] = {
        "edited_rows": {},
        "added_rows": [],
        "deleted_rows": [0, 1],
    }
    at.run()
    assert not at.exception
    assert at.dataframe[0].proto.clear_editing_state is True
    assert len(at.session_state.res) == 0


@pytest.mark.parametrize(
    ("data_kind", "expected_type"),
    [
        ("list_of_dicts", list),
        ("dict_of_lists", dict),
        ("numpy_array", np.ndarray),
        ("set_of_values", set),
        ("pandas_series", pd.Series),
        ("pyarrow_table", pa.Table),
    ],
    ids=[
        "list_of_dicts",
        "dict_of_lists",
        "numpy_array",
        "set_of_values",
        "pandas_series",
        "pyarrow_table",
    ],
)
def test_commit_edits_preserves_non_pandas_return_types(
    data_kind: str, expected_type: type[Any]
) -> None:
    """Non-pandas inputs pass DataFrames to commit_edits and convert results back."""

    def script() -> None:
        import numpy as np
        import pandas as pd
        import pyarrow as pa

        import streamlit as st

        inputs: dict[str, tuple[object, str]] = {
            "list_of_dicts": ([{"a": 1}, {"a": 2}], "a"),
            "dict_of_lists": ({"a": [1, 2]}, "a"),
            "numpy_array": (np.array([[1, 2], [3, 4]]), "0"),
            "set_of_values": ({1, 2}, "value"),
            "pandas_series": (pd.Series([1, 2], name="a"), "a"),
            "pyarrow_table": (pa.table({"a": [1, 2]}), "a"),
        }
        data, edit_col = inputs[st.session_state["data_kind"]]

        st.session_state.edit_payload = {
            "edited_rows": {0: {edit_col: 10}},
            "added_rows": [],
            "deleted_rows": [],
        }

        def commit(
            source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            assert isinstance(source_df, pd.DataFrame)
            assert isinstance(edited_df, pd.DataFrame)
            return edited_df

        st.session_state.result = st.data_editor(data, key="ed", commit_edits=commit)

    at = AppTest.from_function(script)
    at.session_state["data_kind"] = data_kind
    at.run()
    assert isinstance(at.session_state.result, expected_type)

    at.session_state["ed"] = at.session_state.edit_payload
    at.run()
    assert not at.exception
    assert isinstance(at.session_state.result, expected_type)
    assert at.dataframe[0].proto.clear_editing_state is True


def test_commit_edits_inside_fragment() -> None:
    """``commit_edits`` executes and clears edits inside ``@st.fragment``."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame({"x": [1, 2]})

        @st.fragment
        def editor_fragment() -> None:
            def commit(
                _source_df: pd.DataFrame,
                edited_df: pd.DataFrame,
                _edits: object,
            ) -> pd.DataFrame:
                st.session_state.df = edited_df
                return edited_df

            st.session_state.res = st.data_editor(
                st.session_state.df, key="frag_ed", commit_edits=commit
            )

        editor_fragment()

    at = AppTest.from_function(script).run()
    at.session_state["frag_ed"] = {
        "edited_rows": {0: {"x": 55}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert not at.exception
    assert at.dataframe[0].proto.clear_editing_state is True
    assert at.session_state.res["x"].tolist() == [55, 2]
    assert at.session_state["frag_ed"]["edited_rows"] == {}


def test_commit_edits_disabled_ignores_forged_widget_state() -> None:
    """A disabled data_editor with commit_edits ignores forged widget state."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            return edited_df

        st.session_state.res = st.data_editor(
            pd.DataFrame({"x": [1, 2]}),
            key="disabled_ed",
            disabled=True,
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    wid = at.dataframe[0].proto.id
    # Inject a forged frontend WidgetState directly into the next run.
    ws = WidgetStatesProto()
    w = ws.widgets.add()
    w.id = wid
    w.string_value = json.dumps(
        {"edited_rows": {"0": {"x": 99}}, "added_rows": [], "deleted_rows": []}
    )
    at._run(widget_state=ws)
    assert at.session_state.calls == 0
    assert at.session_state.res["x"].tolist() == [1, 2]


def test_commit_edits_allows_changed_custom_index_values_and_keeps_stable_id() -> None:
    """Custom index values may change across commits while keeping element_id stable."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame(
                {"val": [10, 20]}, index=pd.Index(["k1", "k2"], name="row_key")
            )

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            committed = pd.DataFrame(
                {"val": [100, 200, 300]},
                index=pd.Index(["a1", "a2", "a3"], name="row_key"),
            )
            st.session_state.df = committed
            return committed

        st.session_state.res = st.data_editor(
            st.session_state.df,
            key="custom_idx_ed",
            num_rows="dynamic",
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    first_id = at.dataframe[0].proto.id
    at.session_state["custom_idx_ed"] = {
        "edited_rows": {0: {"val": 99}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert not at.exception
    assert at.dataframe[0].proto.clear_editing_state is True
    assert list(at.session_state.res.index) == ["a1", "a2", "a3"]
    # Subsequent rerun with the new index values keeps the exact same element_id.
    at.run()
    assert at.dataframe[0].proto.id == first_id


@pytest.mark.require_integration
def test_commit_edits_preserves_polars_dataframe_return_type() -> None:
    """Polars DataFrame input receives pd.DataFrame in callback and returns pl.DataFrame."""

    def script() -> None:
        import pandas as pd
        import polars as pl

        import streamlit as st

        data = pl.DataFrame({"a": [1, 2], "b": ["x", "y"]})

        def commit(
            source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            assert isinstance(source_df, pd.DataFrame)
            assert isinstance(edited_df, pd.DataFrame)
            return edited_df

        st.session_state.res = st.data_editor(data, key="pl_ed", commit_edits=commit)

    import polars as pl

    at = AppTest.from_function(script).run()
    assert isinstance(at.session_state.res, pl.DataFrame)
    at.session_state["pl_ed"] = {
        "edited_rows": {0: {"a": 42}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert not at.exception
    assert isinstance(at.session_state.res, pl.DataFrame)
    assert at.session_state.res["a"].to_list() == [42, 2]


def test_commit_edits_allows_empty_and_all_none_source_columns() -> None:
    """Empty or all-None source columns (Arrow null / EMPTY) accept committed types."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame(columns=["name", "qty"])

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            committed = edited_df.reset_index(drop=True)
            st.session_state.df = committed
            return committed

        st.session_state.res = st.data_editor(
            st.session_state.df,
            key="empty_ed",
            num_rows="dynamic",
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    at.session_state["empty_ed"] = {
        "edited_rows": {},
        "added_rows": [{"name": "Widget", "qty": 3}],
        "deleted_rows": [],
    }
    at.run()
    assert not at.exception
    assert at.dataframe[0].proto.clear_editing_state is True
    assert at.session_state.res["name"].tolist() == ["Widget"]
    assert at.session_state.res["qty"].tolist() == [3]


def test_commit_edits_rejects_disallowed_num_rows_and_disabled_columns() -> None:
    """Server-side validation rejects forged num_rows and disabled-column edits before callback."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        df = pd.DataFrame({"id": [1, 2], "name": ["a", "b"]})

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            return edited_df

        st.session_state.res = st.data_editor(
            df,
            key="guarded_ed",
            num_rows=st.session_state.get("num_rows", "fixed"),
            disabled=["id"],
            column_config={"id": st.column_config.NumberColumn(default=99)},
            commit_edits=commit,
        )

    # 1) Adding rows when num_rows="fixed" is rejected without calling commit_edits.
    at = AppTest.from_function(script).run()
    at.session_state["guarded_ed"] = {
        "edited_rows": {},
        "added_rows": [{"name": "forged"}],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 1
    assert "Adding rows is not allowed" in at.exception[0].message
    assert at.session_state.calls == 0

    # 2) Deleting rows when num_rows="fixed" is rejected without calling commit_edits.
    at.session_state["guarded_ed"] = {
        "edited_rows": {},
        "added_rows": [],
        "deleted_rows": [0],
    }
    at.run()
    assert len(at.exception) == 1
    assert "Deleting rows is not allowed" in at.exception[0].message
    assert at.session_state.calls == 0

    # 3) Editing a disabled column is rejected without calling commit_edits.
    at.session_state["guarded_ed"] = {
        "edited_rows": {0: {"id": 999}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 1
    assert "disabled column `id`" in at.exception[0].message
    assert at.session_state.calls == 0

    # 4) In dynamic mode, forged value for disabled column on added_rows is rejected,
    # while the configured column default value is allowed.
    at_dyn = AppTest.from_function(script)
    at_dyn.session_state["num_rows"] = "dynamic"
    at_dyn.run()
    at_dyn.session_state["guarded_ed"] = {
        "edited_rows": {},
        "added_rows": [{"id": 777, "name": "forged"}],
        "deleted_rows": [],
    }
    at_dyn.run()
    assert len(at_dyn.exception) == 1
    assert "disabled column `id`" in at_dyn.exception[0].message
    assert at_dyn.session_state.calls == 0

    at_dyn.session_state["guarded_ed"] = {
        "edited_rows": {},
        "added_rows": [{"id": 99, "name": "valid"}],
        "deleted_rows": [],
    }
    at_dyn.run()
    assert not at_dyn.exception
    assert at_dyn.session_state.calls == 1


def test_commit_edits_deletes_by_position_with_duplicate_index_labels() -> None:
    """Deleting one row with duplicate index labels leaves sibling rows intact."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame(
                {"val": ["first", "second", "third"]},
                index=pd.Index(["dup", "dup", "ok"]),
            )

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.seen_vals = edited_df["val"].tolist()
            st.session_state.df = edited_df
            return edited_df

        st.session_state.res = st.data_editor(
            st.session_state.df,
            key="dup_idx_ed",
            num_rows="delete",
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    at.session_state["dup_idx_ed"] = {
        "edited_rows": {},
        "added_rows": [],
        "deleted_rows": [0],
    }
    at.run()
    assert not at.exception
    assert at.session_state.seen_vals == ["second", "third"]
    assert at.session_state.res["val"].tolist() == ["second", "third"]


def test_commit_edits_failed_mutation_does_not_corrupt_mutable_list_cells() -> None:
    """Mutating a list cell inside commit_edits before raising leaves baseline untouched."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame({"tags": [["a"]], "score": [1]})

        def commit(
            source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            edited_df.at[0, "tags"].append("mutated_edited")
            source_df.at[0, "tags"].append("mutated_source")
            raise ValueError("Commit failed")

        st.session_state.res = st.data_editor(
            st.session_state.df,
            key="list_ed",
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    at.session_state["list_ed"] = {
        "edited_rows": {0: {"score": 2}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 1
    assert "Commit failed" in at.exception[0].message
    assert at.session_state.df.at[0, "tags"] == ["a"]
    assert at.session_state.res.at[0, "tags"] == ["a"]


def test_commit_edits_reject_followed_by_st_rerun_delivers_clear_flag() -> None:
    """Calling st.rerun() right after st.data_editor still delivers clear_editing_state."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        df = pd.DataFrame({"amount": [10, 20]})

        def commit(
            source_df: pd.DataFrame,
            _edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.need_rerun = True
            return source_df

        st.data_editor(df, key="rerun_clear_ed", commit_edits=commit)
        if st.session_state.pop("need_rerun", False):
            st.rerun()

    at = AppTest.from_function(script).run()
    assert at.dataframe[0].proto.clear_editing_state is False

    at.session_state["rerun_clear_ed"] = {
        "edited_rows": {0: {"amount": -5}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert not at.exception
    # The superseding render after st.rerun() must still carry clear_editing_state=True.
    assert at.dataframe[0].proto.clear_editing_state is True
    # Subsequent normal rerun clears the flag again.
    at.run()
    assert at.dataframe[0].proto.clear_editing_state is False


def test_commit_edits_first_run_session_state_seeding_commits() -> None:
    """Assigning edit state on at.session_state before the first .run() triggers commit_edits."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            return edited_df

        st.session_state.res = st.data_editor(
            pd.DataFrame({"val": [1, 2]}),
            key="seeded_ed",
            commit_edits=commit,
        )

    at = AppTest.from_function(script)
    at.session_state["seeded_ed"] = {
        "edited_rows": {0: {"val": 42}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert not at.exception
    assert at.session_state.calls == 1
    assert at.dataframe[0].proto.clear_editing_state is True
    assert at.session_state.res["val"].tolist() == [42, 2]
    assert at.session_state["seeded_ed"]["edited_rows"] == {}


def test_commit_edits_survives_preempting_button_callback_rerun() -> None:
    """An edit submitted alongside a button whose on_click calls st.rerun() still commits."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame({"val": [1, 2]})
        if "calls" not in st.session_state:
            st.session_state.calls = 0

        def on_click() -> None:
            st.session_state.clicked = True
            st.rerun()

        st.button("Preempt", key="preempt_btn", on_click=on_click)

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            st.session_state.df = edited_df
            return edited_df

        st.session_state.res = st.data_editor(
            st.session_state.df,
            key="preempted_ed",
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    btn_id = at.button[0].proto.id
    ed_id = at.dataframe[0].proto.id

    # Stage both the button click (whose callback calls st.rerun()) and the edit together.
    ws = WidgetStatesProto()
    w_btn = ws.widgets.add()
    w_btn.id = btn_id
    w_btn.trigger_value = True
    w_ed = ws.widgets.add()
    w_ed.id = ed_id
    w_ed.string_value = json.dumps(
        {
            "edited_rows": {"0": {"val": 99}},
            "added_rows": [],
            "deleted_rows": [],
            "_submission_id": 1,
        }
    )
    at._run(widget_state=ws)
    assert not at.exception
    assert at.session_state.clicked is True
    assert at.session_state.calls == 1
    assert at.session_state.res["val"].tolist() == [99, 2]
    assert at.dataframe[0].proto.clear_editing_state is True


def test_commit_edits_ignores_stale_queued_snapshot_and_accepts_new_submission() -> (
    None
):
    """Replaying the exact same wire payload (e.g. run_every snapshot) does not re-commit."""

    def script() -> None:
        import pandas as pd

        import streamlit as st
        from streamlit.typing import DataEditorState

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame({"val": [1, 2]})
        if "calls" not in st.session_state:
            st.session_state.calls = 0

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            edits: DataEditorState,
        ) -> pd.DataFrame:
            assert isinstance(edits, DataEditorState)
            # _submission_id must never leak into DataEditorState.
            assert "_submission_id" not in edits
            st.session_state.calls += 1
            st.session_state.df = edited_df
            return edited_df

        st.session_state.res = st.data_editor(
            st.session_state.df,
            key="replay_ed",
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    ed_id = at.dataframe[0].proto.id

    def make_ws(val: int, submission_id: int) -> WidgetStatesProto:
        ws = WidgetStatesProto()
        w = ws.widgets.add()
        w.id = ed_id
        w.string_value = json.dumps(
            {
                "edited_rows": {"0": {"val": val}},
                "added_rows": [],
                "deleted_rows": [],
                "_submission_id": submission_id,
            }
        )
        return ws

    # First submission commits once.
    at._run(widget_state=make_ws(10, 1))
    assert not at.exception
    assert at.session_state.calls == 1
    assert at.session_state.res["val"].tolist() == [10, 2]

    # Replaying the exact same queued snapshot (same _submission_id) is ignored.
    at._run(widget_state=make_ws(10, 1))
    assert not at.exception
    assert at.session_state.calls == 1
    assert at.session_state["replay_ed"]["edited_rows"] == {}

    # A new user edit with a fresh _submission_id commits normally.
    at._run(widget_state=make_ws(10, 2))
    assert not at.exception
    assert at.session_state.calls == 2


def test_commit_edits_empty_table_keeps_stable_id_across_second_commit() -> None:
    """Populating an empty null-typed table keeps element_id stable for commit #2."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame(columns=["name", "qty"])

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            committed = edited_df.reset_index(drop=True)
            st.session_state.df = committed
            return committed

        st.session_state.res = st.data_editor(
            st.session_state.df,
            key="two_step_empty_ed",
            num_rows="dynamic",
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    first_id = at.dataframe[0].proto.id

    # Commit #1 populates empty null-typed columns with string and int64 values.
    ws1 = WidgetStatesProto()
    w1 = ws1.widgets.add()
    w1.id = first_id
    w1.string_value = json.dumps(
        {
            "edited_rows": {},
            "added_rows": [{"name": "Widget", "qty": 3}],
            "deleted_rows": [],
            "_submission_id": 1,
        }
    )
    at._run(widget_state=ws1)
    assert not at.exception
    assert at.dataframe[0].proto.id == first_id
    assert at.session_state.res["name"].tolist() == ["Widget"]

    # Commit #2 submits under the same browser widget ID and succeeds.
    ws2 = WidgetStatesProto()
    w2 = ws2.widgets.add()
    w2.id = first_id
    w2.string_value = json.dumps(
        {
            "edited_rows": {"0": {"qty": 10}},
            "added_rows": [],
            "deleted_rows": [],
            "_submission_id": 2,
        }
    )
    at._run(widget_state=ws2)
    assert not at.exception
    assert at.dataframe[0].proto.id == first_id
    assert at.session_state.res["qty"].tolist() == [10]


def test_commit_edits_positional_disabled_and_name_override() -> None:
    """Positional disabled keys follow frontend table-position and name-override precedence."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        # Columns include a column literally named "0" to verify integer key 0
        # maps ONLY to table position 0 (_index), never to column name "0".
        df = pd.DataFrame(
            {"id": [1, 2], "0": ["x", "y"]},
            index=pd.Index(["r1", "r2"], name="row_id"),
        )

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            return edited_df

        mode = st.session_state["mode"]
        if mode == "pos0_index":
            # Position 0 is _index; column "0" (at position 2) remains editable.
            st.session_state.res = st.data_editor(
                df,
                key="pos_ed",
                disabled=[0],
                commit_edits=commit,
            )
        elif mode == "pos1_first_data_col":
            # Position 1 is "id"; position 2 ("0") remains editable.
            st.session_state.res = st.data_editor(
                df,
                key="pos_ed",
                disabled=[1],
                commit_edits=commit,
            )
        elif mode == "name_overrides_position":
            # Positional disables "id" (position 1), but name config re-enables it.
            st.session_state.res = st.data_editor(
                df,
                key="pos_ed",
                column_config={
                    1: st.column_config.NumberColumn(disabled=True),
                    "id": st.column_config.NumberColumn(disabled=False),
                },
                commit_edits=commit,
            )

    # 1) disabled=[0]: editing _index fails, editing column "0" succeeds.
    at0 = AppTest.from_function(script)
    at0.session_state["mode"] = "pos0_index"
    at0.run()
    at0.session_state["pos_ed"] = {
        "edited_rows": {0: {"_index": "forged"}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at0.run()
    assert len(at0.exception) == 1
    assert at0.session_state.calls == 0

    at0.session_state["pos_ed"] = {
        "edited_rows": {0: {"0": "updated"}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at0.run()
    assert not at0.exception
    assert at0.session_state.calls == 1
    assert at0.session_state.res["0"].tolist() == ["updated", "y"]

    # 2) disabled=[1]: editing "id" (position 1) fails, editing "0" (position 2) succeeds.
    at1 = AppTest.from_function(script)
    at1.session_state["mode"] = "pos1_first_data_col"
    at1.run()
    at1.session_state["pos_ed"] = {
        "edited_rows": {0: {"id": 99}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at1.run()
    assert len(at1.exception) == 1
    assert at1.session_state.calls == 0

    at1.session_state["pos_ed"] = {
        "edited_rows": {0: {"0": "ok"}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at1.run()
    assert not at1.exception
    assert at1.session_state.calls == 1

    # 3) Name config disabled=False overrides positional disabled=True.
    at2 = AppTest.from_function(script)
    at2.session_state["mode"] = "name_overrides_position"
    at2.run()
    at2.session_state["pos_ed"] = {
        "edited_rows": {0: {"id": 42}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at2.run()
    assert not at2.exception
    assert at2.session_state.calls == 1
    assert at2.session_state.res["id"].tolist() == [42, 2]


def test_commit_edits_disabled_datetime_default_allows_iso_milliseconds() -> None:
    """Disabled DatetimeColumn default matches browser toISOString() milliseconds."""

    def script() -> None:
        from datetime import datetime

        import pandas as pd

        import streamlit as st

        df = pd.DataFrame(
            {
                "created_at": [pd.Timestamp("2024-01-01 12:00:00")],
                "name": ["a"],
            }
        )

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            return edited_df.reset_index(drop=True)

        st.session_state.res = st.data_editor(
            df,
            key="dt_ed",
            num_rows="add",
            column_config={
                "created_at": st.column_config.DatetimeColumn(
                    disabled=True,
                    default=datetime(2024, 1, 1, 12, 0, 0),
                )
            },
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    # Browser sends ISO string with ".000" milliseconds for whole-second default.
    at.session_state["dt_ed"] = {
        "edited_rows": {},
        "added_rows": [{"created_at": "2024-01-01T12:00:00.000", "name": "b"}],
        "deleted_rows": [],
    }
    at.run()
    assert not at.exception
    assert len(at.session_state.res) == 2

    # A forged different timestamp is still rejected.
    at.session_state["dt_ed"] = {
        "edited_rows": {},
        "added_rows": [{"created_at": "2025-05-05T00:00:00.000", "name": "forged"}],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 1
    assert "disabled column `created_at`" in at.exception[0].message


def test_commit_edits_allows_delete_to_empty_object_and_empty_multiselect() -> None:
    """Deleting last object text row and populating empty MultiselectColumn both commit."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "df_text" not in st.session_state:
            st.session_state.df_text = pd.DataFrame(
                {"label": pd.Series(["only"], dtype=object)}
            )
        if "df_multi" not in st.session_state:
            st.session_state.df_multi = pd.DataFrame({"tags": [[]]})

        def commit_text(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            committed = edited_df.reset_index(drop=True)
            st.session_state.df_text = committed
            return committed

        def commit_multi(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.df_multi = edited_df
            return edited_df

        st.session_state.res_text = st.data_editor(
            st.session_state.df_text,
            key="obj_del_ed",
            num_rows="delete",
            commit_edits=commit_text,
        )
        st.session_state.res_multi = st.data_editor(
            st.session_state.df_multi,
            key="multi_ed",
            column_config={
                "tags": st.column_config.MultiselectColumn(options=["a", "b"])
            },
            commit_edits=commit_multi,
        )

    at = AppTest.from_function(script).run()
    at.session_state["obj_del_ed"] = {
        "edited_rows": {},
        "added_rows": [],
        "deleted_rows": [0],
    }
    at.session_state["multi_ed"] = {
        "edited_rows": {0: {"tags": ["a"]}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert not at.exception
    assert len(at.session_state.res_text) == 0
    assert at.session_state.res_multi.at[0, "tags"] == ["a"]


def test_commit_edits_duplicate_custom_index_addition_raises_and_preserves_edits() -> (
    None
):
    """Adding a row with an existing custom index raises and preserves pending edits."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        df = pd.DataFrame({"val": [1, 2]}, index=pd.Index(["k1", "k2"], name="id"))

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            return edited_df

        st.session_state.res = st.data_editor(
            df,
            key="dup_add_ed",
            num_rows="add",
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    at.session_state["dup_add_ed"] = {
        "edited_rows": {},
        "added_rows": [{"_index": "k1", "val": 99}],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 1
    assert "already exists" in at.exception[0].message
    assert at.session_state.calls == 0
    assert at.session_state["dup_add_ed"].added_rows == [{"_index": "k1", "val": 99}]


def test_commit_edits_failed_ndarray_mutation_and_apptest_attribute_access() -> None:
    """Failed ndarray mutation preserves baseline, and st.session_state[key] exposes DataEditorState."""

    def script() -> None:
        import numpy as np
        import pandas as pd

        import streamlit as st
        from streamlit.typing import DataEditorState

        if "df" not in st.session_state:
            st.session_state.df = pd.DataFrame(
                {"vec": [np.array([1, 2])], "score": [1]}
            )

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            # Verify st.session_state[key] exposes DataEditorState attribute access under AppTest.
            ss_state = st.session_state["vec_ed"]
            assert isinstance(ss_state, DataEditorState)
            assert ss_state.edited_rows == {0: {"score": 5}}
            edited_df.at[0, "vec"][0] = 999
            raise ValueError("Mutated ndarray then failed")

        st.session_state.res = st.data_editor(
            st.session_state.df,
            key="vec_ed",
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    at.session_state["vec_ed"] = {
        "edited_rows": {0: {"score": 5}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 1
    assert "Mutated ndarray then failed" in at.exception[0].message
    assert at.session_state.df.at[0, "vec"].tolist() == [1, 2]
    assert at.session_state.res.at[0, "vec"].tolist() == [1, 2]
    # Post-failure read on at.session_state also exposes DataEditorState attribute access.
    assert at.session_state["vec_ed"].edited_rows == {0: {"score": 5}}


def test_commit_edits_column_config_none_does_not_clobber_positional_disabled_or_default() -> (
    None
):
    """Named column_config entries with None disabled/default do not clobber positional settings."""

    def script() -> None:
        from datetime import datetime

        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        df = pd.DataFrame(
            {
                "id": [1, 2],
                "ts": [pd.Timestamp("2024-01-01 12:00:00.123456")] * 2,
                "name": ["a", "b"],
            }
        )

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            return edited_df.reset_index(drop=True)

        st.session_state.res = st.data_editor(
            df,
            key="merge_ed",
            num_rows="dynamic",
            disabled=[1],
            column_config={
                # Named config sets label only (emits disabled=None) — must NOT
                # clobber positional disabled=[1] for "id".
                "id": st.column_config.NumberColumn("ID"),
                # Positional default=99 on "id" must NOT be clobbered by named default=None.
                1: st.column_config.NumberColumn(default=99),
                # Sub-millisecond default on disabled DatetimeColumn.
                "ts": st.column_config.DatetimeColumn(
                    disabled=True,
                    default=datetime(2024, 1, 1, 12, 0, 0, 123456),
                ),
            },
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()

    # Editing "id" must still be rejected despite named NumberColumn("ID").
    at.session_state["merge_ed"] = {
        "edited_rows": {0: {"id": 500}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 1
    assert "disabled column `id`" in at.exception[0].message
    assert at.session_state.calls == 0

    # Adding a row with positional default id=99 and millisecond-truncated
    # browser ISO timestamp for sub-millisecond DatetimeColumn default succeeds.
    at.session_state["merge_ed"] = {
        "edited_rows": {},
        "added_rows": [
            {"id": 99, "ts": "2024-01-01T12:00:00.123", "name": "c"},
        ],
        "deleted_rows": [],
    }
    at.run()
    assert not at.exception
    assert at.session_state.calls == 1
    assert len(at.session_state.res) == 3


def test_commit_edits_rejects_partial_batch_on_invalid_categorical_cell_edit() -> None:
    """An invalid cell edit in a mixed batch raises before commit_edits and preserves edits."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        df = pd.DataFrame(
            {
                "status": pd.Categorical(
                    ["open", "closed"], categories=["open", "closed"]
                ),
                "qty": [1, 2],
            }
        )

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            return edited_df

        st.session_state.res = st.data_editor(
            df,
            key="cat_ed",
            commit_edits=commit,
        )

    at = AppTest.from_function(script).run()
    # Mix a valid edit (qty -> 10) with an invalid Categorical value ("bogus").
    at.session_state["cat_ed"] = {
        "edited_rows": {0: {"qty": 10, "status": "bogus"}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 1
    assert "Failed to apply edit" in at.exception[0].message
    assert at.session_state.calls == 0
    assert at.session_state["cat_ed"].edited_rows == {0: {"qty": 10, "status": "bogus"}}


def test_commit_edits_strict_parse_bounds_temporal_empty_and_partial_apptest_dict() -> (
    None
):
    """Verify strict parse errors, row bounds, empty temporal columns, and partial AppTest dicts."""

    def script() -> None:
        import pandas as pd

        import streamlit as st
        from streamlit.typing import DataEditorState

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        mode = st.session_state["mode"]

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            edits: DataEditorState,
        ) -> pd.DataFrame:
            assert isinstance(edits, DataEditorState)
            # Mutate edits.added_rows in place to verify compare-and-clear
            # compares against the pre-callback snapshot.
            edits.added_rows.append({"mutated": True})
            st.session_state.calls += 1
            return edited_df.reset_index(drop=True)

        if mode == "parse_and_bounds":
            df = pd.DataFrame({"qty": pd.Series([1, 2], dtype="Int64")})
            st.session_state.res = st.data_editor(
                df, key="strict_ed", num_rows="delete", commit_edits=commit
            )
        elif mode == "empty_temporal":
            df = pd.DataFrame({"d": [None], "t": [None], "dt": [None]})
            st.session_state.res = st.data_editor(
                df,
                key="temp_ed",
                column_config={
                    "d": st.column_config.DateColumn(),
                    "t": st.column_config.TimeColumn(),
                    "dt": st.column_config.DatetimeColumn(),
                },
                commit_edits=commit,
            )

    # 1) Unparseable value in strict mode raises instead of silently coercing to None,
    #    while negative/out-of-bounds row positions are rejected before commit_edits.
    at = AppTest.from_function(script)
    at.session_state["mode"] = "parse_and_bounds"
    at.run()

    at.session_state["strict_ed"] = {
        "edited_rows": {0: {"qty": "not_an_int"}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run()
    assert len(at.exception) == 1
    assert at.session_state.calls == 0

    for bad_payload in (
        {"edited_rows": {-1: {"qty": 9}}, "added_rows": [], "deleted_rows": []},
        {"edited_rows": {99: {"qty": 9}}, "added_rows": [], "deleted_rows": []},
        {"edited_rows": {}, "added_rows": [], "deleted_rows": [-1]},
        {"edited_rows": {}, "added_rows": [], "deleted_rows": [5]},
    ):
        at.session_state["strict_ed"] = bad_payload
        at.run()
        assert len(at.exception) == 1
        assert "out of bounds" in at.exception[0].message
        assert at.session_state.calls == 0

    # 2) Partial/string-keyed AppTest dict resets cleanly (compare-and-clear
    #    applies presenter AND ignores in-place callback mutation of edits).
    at.session_state["strict_ed"] = {"edited_rows": {"0": {"qty": 42}}}
    at.run()
    assert not at.exception
    assert at.session_state.calls == 1
    assert at.dataframe[0].proto.clear_editing_state is True
    assert dict(at.session_state["strict_ed"]) == {
        "edited_rows": {},
        "added_rows": [],
        "deleted_rows": [],
    }

    # 3) All-null DateColumn, TimeColumn, DatetimeColumn parse browser ISO strings.
    at_temp = AppTest.from_function(script)
    at_temp.session_state["mode"] = "empty_temporal"
    at_temp.run()
    at_temp.session_state["temp_ed"] = {
        "edited_rows": {
            0: {
                "d": "2024-06-15",
                "t": "14:30:00",
                "dt": "2024-06-15T14:30:00.000",
            }
        },
        "added_rows": [],
        "deleted_rows": [],
    }
    at_temp.run()
    assert not at_temp.exception
    assert at_temp.session_state.calls == 1
    assert at_temp.dataframe[0].proto.clear_editing_state is True


def test_data_editor_presenter_preserves_reused_unmounted_session_state_key() -> None:
    """Reusing an unmounted keyed st.data_editor's Session State key keeps unrelated values."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if st.session_state.get("show_editor", True):
            st.data_editor(pd.DataFrame({"a": [1, 2]}), key="shared_key")
        else:
            if "assign_value" in st.session_state:
                st.session_state["shared_key"] = st.session_state.pop("assign_value")
            st.session_state.observed = st.session_state.get("shared_key")

    at = AppTest.from_function(script).run()
    assert not at.exception

    # Unmount the editor and reuse "shared_key" for an unrelated string and dict.
    at.session_state["show_editor"] = False
    at.session_state["assign_value"] = "unrelated_value"
    at.run()
    assert not at.exception
    assert at.session_state.observed == "unrelated_value"
    assert at.session_state["shared_key"] == "unrelated_value"

    at.session_state["assign_value"] = {"custom": 123}
    at.run()
    assert not at.exception
    assert at.session_state.observed == {"custom": 123}
    assert at.session_state["shared_key"] == {"custom": 123}


def test_commit_edits_readonly_column_empty_typed_and_positional_temporal_validation() -> (
    None
):
    """Verify read-only ProgressColumn, empty Int32 insert, empty disabled DatetimeColumn, and positional DateColumn."""

    def script() -> None:
        from datetime import datetime

        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        mode = st.session_state["mode"]

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            if mode == "positional_date_bad_return":
                out = edited_df.copy()
                out["d"] = ["not-a-date"]
                return out
            return edited_df.reset_index(drop=True)

        if mode == "readonly_progress":
            df = pd.DataFrame({"pct": [50, 75], "name": ["a", "b"]})
            st.session_state.res = st.data_editor(
                df,
                key="ro_ed",
                column_config={"pct": st.column_config.ProgressColumn()},
                commit_edits=commit,
            )
        elif mode == "empty_int32_and_dt":
            df = pd.DataFrame(
                {
                    "n": pd.Series(dtype="Int32"),
                    "ts": pd.Series(dtype=object),
                }
            )
            st.session_state.res = st.data_editor(
                df,
                key="typed_empty_ed",
                num_rows="add",
                column_config={
                    "ts": st.column_config.DatetimeColumn(
                        disabled=True,
                        default=datetime(2024, 1, 1, 12, 0, 0),
                    )
                },
                commit_edits=commit,
            )
        elif mode == "positional_date_bad_return":
            df = pd.DataFrame({"d": [None]})
            st.session_state.res = st.data_editor(
                df,
                key="pos_date_ed",
                column_config={1: st.column_config.DateColumn()},
                commit_edits=commit,
            )

    # 1) Forged edit to inherently read-only ProgressColumn is rejected before commit_edits.
    at_ro = AppTest.from_function(script)
    at_ro.session_state["mode"] = "readonly_progress"
    at_ro.run()
    at_ro.session_state["ro_ed"] = {
        "edited_rows": {0: {"pct": 99}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at_ro.run()
    assert len(at_ro.exception) == 1
    assert "disabled column `pct`" in at_ro.exception[0].message
    assert at_ro.session_state.calls == 0

    # 2) Inserting into an empty Int32 + empty disabled DatetimeColumn preserves
    #    Int32 and accepts browser `.000` milliseconds on whole-second default.
    at_empty = AppTest.from_function(script)
    at_empty.session_state["mode"] = "empty_int32_and_dt"
    at_empty.run()
    at_empty.session_state["typed_empty_ed"] = {
        "edited_rows": {},
        "added_rows": [{"n": 7, "ts": "2024-01-01T12:00:00.000"}],
        "deleted_rows": [],
    }
    at_empty.run()
    assert not at_empty.exception
    assert at_empty.session_state.calls == 1
    assert str(at_empty.session_state.res["n"].dtype) == "Int32"
    assert at_empty.session_state.res["n"].tolist() == [7]

    # 3) Positional DateColumn config rejects incompatible string return.
    at_pos = AppTest.from_function(script)
    at_pos.session_state["mode"] = "positional_date_bad_return"
    at_pos.run()
    at_pos.session_state["pos_date_ed"] = {
        "edited_rows": {0: {"d": "2024-06-15"}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at_pos.run()
    assert len(at_pos.exception) == 1
    assert at_pos.dataframe[0].proto.clear_editing_state is False


@pytest.mark.filterwarnings("ignore:Setting an item of incompatible dtype")
def test_empty_int8_overflow_populated_categorical_and_implicit_empty_return() -> None:
    """Verify lossless int8 restoration, populated Categorical append, and implicit empty-index return."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        mode = st.session_state["mode"]

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            if mode == "implicit_empty_return":
                return pd.DataFrame(
                    {"a": pd.Series(dtype="int64")},
                    index=pd.Index([], dtype=object),
                )
            if mode == "named_empty_return":
                return pd.DataFrame(
                    {"a": pd.Series(dtype="int64")},
                    index=pd.Index([], dtype=object, name="custom"),
                )
            return edited_df.reset_index(drop=True)

        if mode == "int8_commit":
            df = pd.DataFrame({"n": pd.Series(dtype="int8")})
            st.session_state.res = st.data_editor(
                df, key="int8_ed", num_rows="add", commit_edits=commit
            )
        elif mode == "int8_plain":
            df = pd.DataFrame({"n": pd.Series(dtype="int8")}, index=pd.RangeIndex(0))
            st.session_state.res = st.data_editor(
                df, key="int8_plain_ed", num_rows="add"
            )
        elif mode == "categorical_populated":
            df = pd.DataFrame(
                {"status": pd.Categorical(["open"], categories=["open", "closed"])}
            )
            st.session_state.res = st.data_editor(
                df, key="cat_ed", num_rows="add", commit_edits=commit
            )
        elif mode in {"implicit_empty_return", "named_empty_return"}:
            df = pd.DataFrame({"a": pd.Series([1], dtype="int64")})
            st.session_state.res = st.data_editor(
                df, key="del_empty_ed", num_rows="delete", commit_edits=commit
            )

    # 1) Out-of-range int8 insert (200) in commit mode raises instead of wrapping to -56.
    at_int8 = AppTest.from_function(script)
    at_int8.session_state["mode"] = "int8_commit"
    at_int8.run()
    at_int8.session_state["int8_ed"] = {
        "edited_rows": {},
        "added_rows": [{"n": 200}],
        "deleted_rows": [],
    }
    at_int8.run()
    assert len(at_int8.exception) == 1
    assert "out of range" in at_int8.exception[0].message
    assert at_int8.session_state.calls == 0

    # 2) Out-of-range int8 insert (200) in ordinary editor preserves 200 (never wraps to -56).
    at_plain = AppTest.from_function(script)
    at_plain.session_state["mode"] = "int8_plain"
    at_plain.run()
    at_plain.session_state["int8_plain_ed"] = {
        "edited_rows": {},
        "added_rows": [{"n": 200}],
        "deleted_rows": [],
    }
    at_plain.run()
    assert not at_plain.exception
    assert at_plain.session_state.res["n"].tolist() == [200]

    # 3) Adding a valid category to a populated Categorical column preserves dtype.
    at_cat = AppTest.from_function(script)
    at_cat.session_state["mode"] = "categorical_populated"
    at_cat.run()
    at_cat.session_state["cat_ed"] = {
        "edited_rows": {},
        "added_rows": [{"status": "closed"}],
        "deleted_rows": [],
    }
    at_cat.run()
    assert not at_cat.exception
    assert at_cat.session_state.calls == 1
    assert isinstance(at_cat.session_state.res["status"].dtype, pd.CategoricalDtype)
    assert at_cat.session_state.res["status"].tolist() == ["open", "closed"]

    # 4) Deleting the last row and returning an implicit unnamed empty object Index
    #    (as pandas 1.x pd.DataFrame(columns=...) produces) is normalized and accepted.
    at_empty_ret = AppTest.from_function(script)
    at_empty_ret.session_state["mode"] = "implicit_empty_return"
    at_empty_ret.run()
    at_empty_ret.session_state["del_empty_ed"] = {
        "edited_rows": {},
        "added_rows": [],
        "deleted_rows": [0],
    }
    at_empty_ret.run()
    assert not at_empty_ret.exception
    assert at_empty_ret.dataframe[0].proto.clear_editing_state is True
    assert isinstance(at_empty_ret.session_state.res.index, pd.RangeIndex)

    # 5) Returning a named empty object Index is still rejected.
    at_named_ret = AppTest.from_function(script)
    at_named_ret.session_state["mode"] = "named_empty_return"
    at_named_ret.run()
    at_named_ret.session_state["del_empty_ed"] = {
        "edited_rows": {},
        "added_rows": [],
        "deleted_rows": [0],
    }
    at_named_ret.run()
    assert len(at_named_ret.exception) == 1
    assert at_named_ret.dataframe[0].proto.clear_editing_state is False


@pytest.mark.filterwarnings("ignore:Setting an item of incompatible dtype")
def test_append_edge_cases_float_bool_uint64_named_index_and_typed_null() -> None:
    """Cover blank float32, bool checkbox, uint64 precision, named index, int collision, and typed null."""

    def script() -> None:
        import numpy as np
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        mode = st.session_state["mode"]

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            if mode == "numpy_bool_add":
                out = edited_df.copy()
                out["done"] = out["done"].fillna(False).astype(bool)
                return out.reset_index(drop=True)
            if mode == "int64_to_object_null":
                return pd.DataFrame(
                    {"n": pd.Series([None], dtype=object)},
                    index=pd.RangeIndex(1),
                )
            if mode == "named_index_override":
                return edited_df
            return edited_df.reset_index(drop=True)

        if mode == "plain_empty_float32":
            df = pd.DataFrame(
                {"x": pd.Series(dtype="float32"), "name": pd.Series(dtype=object)},
                index=pd.RangeIndex(0),
            )
            st.session_state.res = st.data_editor(df, key="f32_plain", num_rows="add")
        elif mode == "numpy_bool_add":
            df = pd.DataFrame({"name": ["a"], "done": pd.Series([True], dtype=bool)})
            st.session_state.res = st.data_editor(
                df, key="bool_ed", num_rows="add", commit_edits=commit
            )
        elif mode == "uint64_precision":
            df = pd.DataFrame(
                {"big": pd.Series([np.uint64(2**53 + 1)], dtype="uint64")}
            )
            st.session_state.res = st.data_editor(
                df, key="u64_ed", num_rows="add", commit_edits=commit
            )
        elif mode == "named_index_disabled":
            df = pd.DataFrame({"v": [1]}, index=pd.Index(["k1"], name="row_id"))
            st.session_state.res = st.data_editor(
                df, key="named_idx_dis", disabled=["row_id"], commit_edits=commit
            )
        elif mode == "named_index_override":
            df = pd.DataFrame({"v": [1]}, index=pd.Index(["k1"], name="row_id"))
            st.session_state.res = st.data_editor(
                df,
                key="named_idx_ovr",
                disabled=["_index"],
                column_config={"row_id": st.column_config.TextColumn(disabled=False)},
                commit_edits=commit,
            )
        elif mode == "int64_to_object_null":
            df = pd.DataFrame({"n": pd.Series([1], dtype="Int64")})
            st.session_state.res = st.data_editor(
                df, key="typed_null_ed", commit_edits=commit
            )

    # 1) Ordinary editor: adding a row with omitted float32 cell does not crash.
    at_f32 = AppTest.from_function(script)
    at_f32.session_state["mode"] = "plain_empty_float32"
    at_f32.run()
    at_f32.session_state["f32_plain"] = {
        "edited_rows": {},
        "added_rows": [{"name": "only_name"}],
        "deleted_rows": [],
    }
    at_f32.run()
    assert not at_f32.exception
    assert len(at_f32.session_state.res) == 1

    # 2) NumPy bool column with omitted checkbox reaches commit_edits cleanly.
    at_bool = AppTest.from_function(script)
    at_bool.session_state["mode"] = "numpy_bool_add"
    at_bool.run()
    at_bool.session_state["bool_ed"] = {
        "edited_rows": {},
        "added_rows": [{"name": "b"}],
        "deleted_rows": [],
    }
    at_bool.run()
    assert not at_bool.exception
    assert at_bool.session_state.calls == 1
    assert at_bool.session_state.res["done"].tolist() == [True, False]

    # 3) uint64 > 2**53 preserves exact precision when appending Python int 0.
    at_u64 = AppTest.from_function(script)
    at_u64.session_state["mode"] = "uint64_precision"
    at_u64.run()
    at_u64.session_state["u64_ed"] = {
        "edited_rows": {},
        "added_rows": [{"big": 0}],
        "deleted_rows": [],
    }
    at_u64.run()
    assert not at_u64.exception
    assert int(at_u64.session_state.res["big"].iloc[0]) == 2**53 + 1
    assert int(at_u64.session_state.res["big"].iloc[1]) == 0

    # 4) Named index disabled via its index name is enforced server-side.
    at_ndis = AppTest.from_function(script)
    at_ndis.session_state["mode"] = "named_index_disabled"
    at_ndis.run()
    at_ndis.session_state["named_idx_dis"] = {
        "edited_rows": {0: {"_index": "forged"}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at_ndis.run()
    assert len(at_ndis.exception) == 1
    assert at_ndis.session_state.calls == 0

    # 5) Named index disabled=False override allows editing _index.
    at_novr = AppTest.from_function(script)
    at_novr.session_state["mode"] = "named_index_override"
    at_novr.run()
    at_novr.session_state["named_idx_ovr"] = {
        "edited_rows": {0: {"_index": "k2"}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at_novr.run()
    assert not at_novr.exception
    assert at_novr.session_state.calls == 1
    assert list(at_novr.session_state.res.index) == ["k2"]

    # 6) Returning untyped all-None object column for typed Int64 source is rejected.
    at_tn = AppTest.from_function(script)
    at_tn.session_state["mode"] = "int64_to_object_null"
    at_tn.run()
    at_tn.session_state["typed_null_ed"] = {
        "edited_rows": {0: {"n": None}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at_tn.run()
    assert len(at_tn.exception) == 1
    assert at_tn.dataframe[0].proto.clear_editing_state is False

    # 7) Mixed explicit/generated integer index additions never overwrite earlier row.
    df_int = pd.DataFrame({"val": ["a", "b"]}, index=pd.Index([10, 20]))
    schema_int = determine_dataframe_schema(df_int, _get_arrow_schema(df_int))
    edited_int = _apply_dataframe_edits(
        df_int.copy(),
        DataEditorState(
            {
                "edited_rows": {},
                "added_rows": [{"_index": 21, "val": "explicit"}, {"val": "generated"}],
                "deleted_rows": [],
            }
        ),
        schema_int,
        strict=True,
    )
    assert list(edited_int.index) == [10, 20, 21, 22]
    assert edited_int["val"].tolist() == ["a", "b", "explicit", "generated"]


def test_commit_edits_int64_clear_precision_bytes_hidden_and_unacked_batch() -> None:
    """Cover int64 > 2**53 clear precision, BYTES/hidden enforcement, and stale unacked batch rejection."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        mode = st.session_state["mode"]

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            if mode == "int64_clear":
                out = edited_df.copy()
                out["id"] = out["id"].fillna(0).astype("int64")
                return out
            return edited_df

        if mode == "int64_clear":
            df = pd.DataFrame({"id": pd.Series([2**53 + 1, 5], dtype="int64")})
            st.session_state.res = st.data_editor(
                df, key="i64_clear_ed", commit_edits=commit
            )
        elif mode == "bytes_col":
            df = pd.DataFrame({"raw": [b"abc"], "name": ["x"]})
            st.session_state.res = st.data_editor(
                df, key="bytes_ed", commit_edits=commit
            )
        elif mode == "hidden_col":
            df = pd.DataFrame({"secret": [10], "name": ["x"]})
            st.session_state.res = st.data_editor(
                df,
                key="hidden_ed",
                column_config={"secret": None},
                commit_edits=commit,
            )
        elif mode == "unacked_delete":
            df = pd.DataFrame({"name": ["row_a", "row_b"]})
            st.session_state.res = st.data_editor(
                df,
                key="unacked_ed",
                num_rows="dynamic",
                commit_edits=commit,
            )

    # 1) Clearing an int64 cell preserves untouched 2**53 + 1 without float64 rounding.
    at_i64 = AppTest.from_function(script)
    at_i64.session_state["mode"] = "int64_clear"
    at_i64.run()
    at_i64.session_state["i64_clear_ed"] = {
        "edited_rows": {1: {"id": None}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at_i64.run()
    assert not at_i64.exception
    assert at_i64.session_state.calls == 1
    assert int(at_i64.session_state.res["id"].iloc[0]) == 2**53 + 1
    assert int(at_i64.session_state.res["id"].iloc[1]) == 0

    # 2) Forged edit to inferred read-only BYTES column is rejected before commit_edits.
    at_bytes = AppTest.from_function(script)
    at_bytes.session_state["mode"] = "bytes_col"
    at_bytes.run()
    at_bytes.session_state["bytes_ed"] = {
        "edited_rows": {0: {"raw": "forged"}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at_bytes.run()
    assert len(at_bytes.exception) == 1
    assert at_bytes.session_state.calls == 0

    # 3) Editing an initially hidden column (column_config={"secret": None}) is
    #    allowed because users can reveal hidden columns via the toolbar menu.
    at_hidden = AppTest.from_function(script)
    at_hidden.session_state["mode"] = "hidden_col"
    at_hidden.run()
    at_hidden.session_state["hidden_ed"] = {
        "edited_rows": {0: {"secret": 999}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at_hidden.run()
    assert not at_hidden.exception
    assert at_hidden.session_state.calls == 1
    assert int(at_hidden.session_state.res["secret"].iloc[0]) == 999

    # 4) A newer submission arriving while an earlier commit's clear delta was
    #    never delivered (unacknowledged reset token "1") must NOT replay the
    #    stale positional delete into commit_edits; it clears and reports error.
    at_unacked = AppTest.from_function(script)
    at_unacked.session_state["mode"] = "unacked_delete"
    at_unacked.run()
    widget_id = at_unacked.dataframe[0].proto.id
    # Simulate a stopped fastReruns commit that recorded reset_token="1" without
    # delivering its clear delta to the browser.
    at_unacked.session_state._state._state._pending_reset_tokens = {widget_id: "1"}
    ws2 = WidgetStatesProto()
    w2 = ws2.widgets.add()
    w2.id = widget_id
    w2.string_value = json.dumps(
        {
            "edited_rows": {"1": {"name": "edited"}},
            "added_rows": [],
            "deleted_rows": [0],
            "_submission_id": 2,
        }
    )
    at_unacked._run(widget_state=ws2)
    assert at_unacked.session_state.calls == 0
    assert len(at_unacked.exception) == 1
    assert "earlier edit batch finished saving" in at_unacked.exception[0].message
    assert at_unacked.dataframe[0].proto.clear_editing_state is True
    assert at_unacked.dataframe[0].proto.cleared_submission_id == "2"

    # 5) When the browser echoes _last_cleared_submission_id matching the still-
    #    armed pending reset token (e.g. after a premature st.stop() or unrelated
    #    run_every fragment), the legitimate new edit succeeds and retires the token.
    at_acked = AppTest.from_function(script)
    at_acked.session_state["mode"] = "unacked_delete"
    at_acked.run()
    acked_wid = at_acked.dataframe[0].proto.id
    at_acked.session_state._state._state._pending_reset_tokens = {acked_wid: "1"}
    ws_acked = WidgetStatesProto()
    w_acked = ws_acked.widgets.add()
    w_acked.id = acked_wid
    w_acked.string_value = json.dumps(
        {
            "edited_rows": {"0": {"name": "fresh_edit"}},
            "added_rows": [],
            "deleted_rows": [],
            "_submission_id": 2,
            "_last_cleared_submission_id": "1",
        }
    )
    at_acked._run(widget_state=ws_acked)
    assert not at_acked.exception
    assert at_acked.session_state.calls == 1
    assert at_acked.session_state.res["name"].iloc[0] == "fresh_edit"


def test_commit_edits_nullable_uint64_dict_column_step_default_and_non_integral_int() -> (
    None
):
    """Cover UInt64 append precision, DICT allowlist, step default, and non-integral ints."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if "calls" not in st.session_state:
            st.session_state.calls = 0

        mode = st.session_state["mode"]

        def commit(
            _source_df: pd.DataFrame,
            edited_df: pd.DataFrame,
            _edits: object,
        ) -> pd.DataFrame:
            st.session_state.calls += 1
            st.session_state.committed_df = edited_df.copy()
            return edited_df

        if mode == "nullable_uint64":
            df = pd.DataFrame({"big": pd.Series([2**53 + 123], dtype="UInt64")})
            st.session_state.res = st.data_editor(
                df, key="nu64_ed", num_rows="add", commit_edits=commit
            )
        elif mode == "dict_col":
            df = pd.DataFrame({"meta": [{"k": "v"}], "name": ["x"]})
            st.session_state.res = st.data_editor(
                df, key="dict_ed", commit_edits=commit
            )
        elif mode == "step_default":
            df = pd.DataFrame({"name": ["a"], "price": [1.0]})
            st.session_state.res = st.data_editor(
                df,
                key="step_ed",
                num_rows="add",
                column_config={
                    "price": st.column_config.NumberColumn(
                        disabled=True, default=1.234567, step=0.01
                    )
                },
                commit_edits=commit,
            )
        elif mode == "int_non_integral":
            df = pd.DataFrame({"count": pd.Series([1], dtype="int64")})
            st.session_state.res = st.data_editor(df, key="int_ed", commit_edits=commit)

    # 1) Nullable UInt64 preserves exact value > 2**53 when appending Python int 0.
    at_u64 = AppTest.from_function(script)
    at_u64.session_state["mode"] = "nullable_uint64"
    at_u64.run()
    at_u64.session_state["nu64_ed"] = {
        "edited_rows": {},
        "added_rows": [{"big": 0}],
        "deleted_rows": [],
    }
    at_u64.run()
    assert not at_u64.exception
    assert at_u64.session_state.calls == 1
    assert int(at_u64.session_state.committed_df["big"].iloc[0]) == 2**53 + 123
    assert int(at_u64.session_state.committed_df["big"].iloc[1]) == 0

    # 2) Forged edit to inferred read-only DICT column is rejected before commit_edits.
    at_dict = AppTest.from_function(script)
    at_dict.session_state["mode"] = "dict_col"
    at_dict.run()
    at_dict.session_state["dict_ed"] = {
        "edited_rows": {0: {"meta": "forged"}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at_dict.run()
    assert len(at_dict.exception) == 1
    assert at_dict.session_state.calls == 0

    # 3) Disabled NumberColumn with default=1.234567 and step=0.01 accepts browser-
    #    truncated 1.23 on added rows, while rejecting mismatched values like 9.99.
    at_step = AppTest.from_function(script)
    at_step.session_state["mode"] = "step_default"
    at_step.run()
    at_step.session_state["step_ed"] = {
        "edited_rows": {},
        "added_rows": [{"name": "b", "price": 1.23}],
        "deleted_rows": [],
    }
    at_step.run()
    assert not at_step.exception
    assert at_step.session_state.calls == 1

    at_step.session_state["step_ed"] = {
        "edited_rows": {},
        "added_rows": [{"name": "c", "price": 9.99}],
        "deleted_rows": [],
    }
    at_step.run()
    assert len(at_step.exception) == 1
    assert at_step.session_state.calls == 1

    # 4) Non-integral float on an integer column is rejected in commit_edits mode
    #    instead of silently truncating 1.5 -> 1.
    at_int = AppTest.from_function(script)
    at_int.session_state["mode"] = "int_non_integral"
    at_int.run()
    at_int.session_state["int_ed"] = {
        "edited_rows": {0: {"count": 1.5}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at_int.run()
    assert len(at_int.exception) == 1
    assert at_int.session_state.calls == 0
