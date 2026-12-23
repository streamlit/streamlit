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

import unittest
from datetime import date, datetime, time
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.dataframe_util import DataFormat
from streamlit.elements.lib.column_config_utils import (
    _EDITING_COMPATIBILITY_MAPPING,
    INDEX_IDENTIFIER,
    ColumnConfigMapping,
    ColumnConfigMappingInput,
    ColumnDataKind,
    _convert_column_config_to_json,
    _determine_data_kind,
    _determine_data_kind_via_arrow,
    _determine_data_kind_via_inferred_type,
    _determine_data_kind_via_pandas_dtype,
    apply_data_specific_configs,
    described_column_config,
    described_hide_index,
    determine_dataframe_schema,
    extract_button_column_configs,
    is_type_compatible,
    process_config_mapping,
    register_button_column_widgets,
    update_column_config,
)
from streamlit.elements.lib.column_types import ButtonColumn
from streamlit.errors import StreamlitAPIException
from streamlit.proto.Dataframe_pb2 import Dataframe as DataframeProto
from tests.delta_generator_test_case import DeltaGeneratorTestCase

if TYPE_CHECKING:
    from streamlit.elements.lib.column_types import ColumnConfig


class TestObject:
    def __str__(self):
        return "TestObject"


def _get_arrow_schema_field(column: pd.Series) -> pa.Field | None:
    """Get the Arrow schema field for a pandas Series."""
    try:
        arrow_schema = pa.Table.from_pandas(column.to_frame()).schema
        return arrow_schema.field(0)
    except (pa.ArrowTypeError, pa.ArrowInvalid, pa.ArrowNotImplementedError):
        return None


SHARED_DATA_KIND_TEST_CASES = [
    (pd.Series(["a", "b", "c"], dtype=pd.StringDtype()), ColumnDataKind.STRING),
    # We need to use Int64 here, otherwise it gets converted to float if a None is added:
    (pd.Series([1, 2, -3], dtype="Int64"), ColumnDataKind.INTEGER),
    (pd.Series([1.1, 2.2, -3.3]), ColumnDataKind.FLOAT),
    (pd.Series([1, 2.2, 3]), ColumnDataKind.FLOAT),  # mixed-integer-float
    (
        pd.Series([pd.Timestamp("2000-01-01"), pd.Timestamp("2000-01-02")]),
        ColumnDataKind.DATETIME,
    ),
    (
        pd.Series([datetime(2000, 1, 1), datetime(2000, 1, 2)]),
        ColumnDataKind.DATETIME,
    ),
    (
        pd.Series(
            [
                pd.Timestamp("2000-01-01", tz="America/Chicago"),
                pd.Timestamp("2000-01-02", tz="America/Chicago"),
            ]
        ),
        ColumnDataKind.DATETIME,
    ),
    (pd.Series([True, False]), ColumnDataKind.BOOLEAN),
    (
        pd.Series([pd.Timedelta("1 day"), pd.Timedelta("2 days")]),
        ColumnDataKind.TIMEDELTA,
    ),
    (
        pd.Series([np.timedelta64(1, "D"), np.timedelta64(2, "D")]),
        ColumnDataKind.TIMEDELTA,
    ),
]


class ColumnConfigUtilsTest(unittest.TestCase):
    @parameterized.expand(
        [
            *SHARED_DATA_KIND_TEST_CASES,
            (pd.Series([b"a", b"b", b"c"]), ColumnDataKind.BYTES),
            (pd.Series([Decimal("1.1"), Decimal("2.2")]), ColumnDataKind.DECIMAL),
            (pd.Series([], dtype="object"), ColumnDataKind.EMPTY),
            (pd.Series([None, None]), ColumnDataKind.EMPTY),
            (pd.Series([pd.NA, pd.NA]), ColumnDataKind.EMPTY),
            (pd.Series([1 + 2j, 2 + 3j]), ColumnDataKind.COMPLEX),
            (
                pd.Series([pd.Period("2000Q1"), pd.Period("2000Q2")]),
                ColumnDataKind.PERIOD,
            ),
            (pd.Series(["a", "b", "c"]), ColumnDataKind.STRING),
            (pd.Series(["a", "b", "c"], dtype="category"), ColumnDataKind.STRING),
            (pd.Series([1, 2, 3], dtype="category"), ColumnDataKind.INTEGER),
            (pd.Series([True, False], dtype="category"), ColumnDataKind.BOOLEAN),
            (
                pd.Series([pd.Interval(0, 1), pd.Interval(1, 2)]),
                ColumnDataKind.INTERVAL,
            ),
            (pd.Series([{"a": 1}, {"b": 2}]), ColumnDataKind.DICT),
            (pd.Series([[1, 2], [3, 4]]), ColumnDataKind.LIST),
            (pd.Series([["a", "b"], ["c", "d", "e"]]), ColumnDataKind.LIST),
            # Unsupported types:
            (pd.Series([pd.Timestamp("2000-01-01"), "a"]), ColumnDataKind.UNKNOWN),
            (pd.Series([1, "a"]), ColumnDataKind.UNKNOWN),
            (pd.Series([TestObject(), TestObject()]), ColumnDataKind.UNKNOWN),
        ]
    )
    # Pandas 3.1 warns when appending None upcasts the bool and
    # interval[int64] columns.
    @pytest.mark.filterwarnings("ignore:Setting an item of incompatible dtype")
    def test_determine_data_kind(
        self, column: pd.Series, expected_data_kind: ColumnDataKind
    ):
        """Test that _determine_data_kind() returns the expected data kind for a given column."""
        # Create copy to not interfere with other tests:
        column = column.copy()

        assert (
            _determine_data_kind(column, _get_arrow_schema_field(column))
            == expected_data_kind
        ), f"Expected {column} to be determined as {expected_data_kind} data kind."

        # Attach a missing value to the end of the column and re-test.
        column.loc[column.index.max() + 1] = None
        assert (
            _determine_data_kind(column, _get_arrow_schema_field(column))
            == expected_data_kind
        ), (
            f"Expected {column} with missing value to be determined as {expected_data_kind} data kind."
        )

    @parameterized.expand(
        [
            (pd.Index(["a", "b", "c"]), ColumnDataKind.STRING),
            (pd.Index([1, 2, 3]), ColumnDataKind.INTEGER),
            (pd.Index([1.1, 2.2, 3.3]), ColumnDataKind.FLOAT),
            (pd.Index([1, 2.2, 3]), ColumnDataKind.FLOAT),  # mixed-integer-float
            (
                pd.Index([date(2000, 1, 1), date(2000, 1, 2)]),
                ColumnDataKind.DATE,
            ),
            (
                pd.Index([time(0, 0, 0), time(0, 0, 1)]),
                ColumnDataKind.TIME,
            ),
            (pd.RangeIndex(0, 3), ColumnDataKind.INTEGER),
            (pd.TimedeltaIndex(["1 day", "2 days"]), ColumnDataKind.TIMEDELTA),
            (
                pd.DatetimeIndex([datetime(2000, 1, 1), datetime(2000, 1, 2)]),
                ColumnDataKind.DATETIME,
            ),
            (
                pd.PeriodIndex([pd.Period("2000Q1"), pd.Period("2000Q2")]),
                ColumnDataKind.PERIOD,
            ),
            (pd.IntervalIndex.from_breaks([0, 1, 2]), ColumnDataKind.INTERVAL),
            (pd.CategoricalIndex(["a", "b", "c"]), ColumnDataKind.STRING),
            (pd.CategoricalIndex([1, 2, 3]), ColumnDataKind.INTEGER),
            (pd.CategoricalIndex([1.1, 2.2, 3.3]), ColumnDataKind.FLOAT),
        ]
    )
    def test_determine_data_kind_with_index(
        self, index: pd.Index, expected_data_kind: ColumnDataKind
    ):
        """Test that _determine_data_kind() returns the expected data kind for a given index."""
        assert _determine_data_kind(index, None) == expected_data_kind, (
            f"Expected {index} to be determined as {expected_data_kind} data kind."
        )

    @parameterized.expand(
        [
            *SHARED_DATA_KIND_TEST_CASES,
            (pd.Series([b"a", b"b", b"c"]), ColumnDataKind.BYTES),
            (pd.Series([1, 2, 3]), ColumnDataKind.INTEGER),
            (pd.Series([1 + 2j, 2 + 3j]), ColumnDataKind.COMPLEX),
            (
                pd.Series([pd.Period("2000Q1"), pd.Period("2000Q2")]),
                ColumnDataKind.PERIOD,
            ),
            (pd.Series(["a", "b", "c"]), ColumnDataKind.STRING),
            (pd.Series([Decimal("1.1"), Decimal("2.2")]), ColumnDataKind.DECIMAL),
            (
                pd.Series([date(2000, 1, 1), date(2000, 1, 2)]),
                ColumnDataKind.DATE,
            ),
            (
                pd.Series([time(12, 0), time(13, 0)]),
                ColumnDataKind.TIME,
            ),
            (
                pd.Series([pd.Interval(0, 1), pd.Interval(1, 2)]),
                ColumnDataKind.INTERVAL,
            ),
            (pd.Series([], dtype="object"), ColumnDataKind.EMPTY),
            (pd.Series([None, None]), ColumnDataKind.EMPTY),
            (pd.Series([pd.NA, pd.NA]), ColumnDataKind.EMPTY),
            (pd.Series([[1, 2], [3, 4]]), ColumnDataKind.UNKNOWN),
            (pd.Series([["a", "b"], ["c", "d", "e"]]), ColumnDataKind.UNKNOWN),
            (pd.Series([{"a": 1}, {"b": 2}]), ColumnDataKind.UNKNOWN),
            (pd.Series([pd.Timestamp("2000-01-01"), "a"]), ColumnDataKind.UNKNOWN),
            (pd.Series([1, "a"]), ColumnDataKind.UNKNOWN),
            (pd.Series([TestObject(), TestObject()]), ColumnDataKind.UNKNOWN),
        ]
    )
    def test_determine_data_kind_via_inferred_type(
        self, column: pd.Series, expected_data_kind: ColumnDataKind
    ):
        """Test the data kind determination via the inferred type of the column."""
        # Create copy to not interfere with other tests:
        column = column.copy()
        assert _determine_data_kind_via_inferred_type(column) == expected_data_kind, (
            f"Expected {column} to be determined as {expected_data_kind} data kind."
        )

    @parameterized.expand(
        [
            *SHARED_DATA_KIND_TEST_CASES,
            (pd.Series([1, 2, 3]), ColumnDataKind.INTEGER),
            (pd.Series([1 + 2j, 2 + 3j]), ColumnDataKind.COMPLEX),
            (
                pd.Series([pd.Period("2000Q1"), pd.Period("2000Q2")]),
                ColumnDataKind.PERIOD,
            ),
            (
                pd.Series([pd.Interval(0, 1), pd.Interval(1, 2)]),
                ColumnDataKind.INTERVAL,
            ),
            (pd.Series([[1, 2], [3, 4]]), ColumnDataKind.UNKNOWN),
            (pd.Series([["a", "b"], ["c", "d", "e"]]), ColumnDataKind.UNKNOWN),
            (pd.Series([{"a": 1}, {"b": 2}]), ColumnDataKind.UNKNOWN),
            (pd.Series([pd.Timestamp("2000-01-01"), "a"]), ColumnDataKind.UNKNOWN),
            (pd.Series([1, "a"]), ColumnDataKind.UNKNOWN),
            (pd.Series([TestObject(), TestObject()]), ColumnDataKind.UNKNOWN),
        ]
    )
    def test_determine_data_kind_via_pandas_dtype(
        self, column: pd.Series, expected_data_kind: ColumnDataKind
    ):
        """Test that the data kind is correctly determined via the pandas dtype."""
        # Create copy to not interfere with other tests:
        column = column.copy()
        assert _determine_data_kind_via_pandas_dtype(column) == expected_data_kind, (
            f"Expected {column} to be determined as {expected_data_kind} data kind."
        )

    @parameterized.expand(
        [
            *SHARED_DATA_KIND_TEST_CASES,
            (pd.Series([1, 2, 3]), ColumnDataKind.INTEGER),
            (pd.Series([b"a", b"b", b"c"]), ColumnDataKind.BYTES),
            (pd.Series(["a", "b", "c"]), ColumnDataKind.STRING),
            (
                pd.Series([date(2000, 1, 1), date(2000, 1, 2)]),
                ColumnDataKind.DATE,
            ),
            (
                pd.Series([time(12, 0), time(13, 0)]),
                ColumnDataKind.TIME,
            ),
            (pd.Series([Decimal("1.1"), Decimal("2.2")]), ColumnDataKind.DECIMAL),
            (pd.Series([[1, 2], [3, 4]]), ColumnDataKind.LIST),
            (pd.Series([["a", "b"], ["c", "d", "e"]]), ColumnDataKind.LIST),
            (pd.Series([{"a": 1}, {"b": 2}]), ColumnDataKind.DICT),
            (pd.Series([], dtype="object"), ColumnDataKind.EMPTY),
            (pd.Series([None, None]), ColumnDataKind.EMPTY),
            (pd.Series([pd.NA, pd.NA]), ColumnDataKind.EMPTY),
        ]
    )
    def test_determine_data_kind_via_arrow(
        self, column: pd.Series, expected_data_kind: ColumnDataKind
    ):
        """Test that the _determine_data_kind_via_arrow function correctly determines
        the data kind of a column based on the Arrow schema field.
        """
        # Create copy to not interfere with other tests:
        column = column.copy()
        arrow_field = _get_arrow_schema_field(column)

        assert arrow_field is not None, (
            f"Expected Arrow field to be detected for {column} ({expected_data_kind})."
        )

        assert _determine_data_kind_via_arrow(arrow_field) == expected_data_kind, (
            f"Expected {column} to be determined as {expected_data_kind} data kind."
        )

    def test_determine_dataframe_schema(self):
        """Test that the determine_dataframe_schema function correctly determines the
        schema of a dataframe.
        """

        df = pd.DataFrame(
            {
                "int": [1, 2, 3],
                "float": [1.1, 2.2, 3.3],
                "bool": [True, False, True],
                "str": ["a", "b", "c"],
                "empty": [None, None, None],
            }
        )

        arrow_schema = pa.Table.from_pandas(df).schema

        assert determine_dataframe_schema(df, arrow_schema) == {
            INDEX_IDENTIFIER: ColumnDataKind.INTEGER,  # This is the type of the index
            "int": ColumnDataKind.INTEGER,
            "float": ColumnDataKind.FLOAT,
            "bool": ColumnDataKind.BOOLEAN,
            "str": ColumnDataKind.STRING,
            "empty": ColumnDataKind.EMPTY,
        }

    def test_is_type_compatible(self):
        """Test that the is_type_compatible function correctly checks for compatibility
        based on the _EDITING_COMPATIBILITY_MAPPING.
        """
        for column_type, data_kinds in _EDITING_COMPATIBILITY_MAPPING.items():
            for data_kind in data_kinds:
                assert is_type_compatible(column_type, data_kind), (
                    f"Expected {column_type} to be compatible with {data_kind}"
                )
            assert not is_type_compatible(column_type, ColumnDataKind.UNKNOWN), (
                f"Expected {column_type} to not be compatible with {data_kind}"
            )

        # Check that non-editable column types are compatible to all data kinds:
        for data_kind in list(ColumnDataKind):
            assert is_type_compatible("image", data_kind), (
                f"Expected image to be compatible with {data_kind}"
            )

    def test_process_config_mapping_is_clone(self):
        """Test that the process_config_mapping function clones the config object."""
        config_1: ColumnConfigMappingInput = {
            "index": {"label": "Index", "width": "medium"},
            "col1": {
                "label": "Column 1",
                "width": "small",
                "required": True,
                "type_config": {"type": "link"},
            },
        }

        processed_config = process_config_mapping(config_1)
        processed_config["col1"]["label"] = "Changed label"

        assert processed_config["col1"]["label"] != config_1["col1"]["label"], (
            "The labels should be different."
        )

    def test_process_config_mapping(self):
        """Test that the process_config_mapping function correctly processes a config mapping."""
        config_1: ColumnConfigMappingInput = {
            "index": {"label": "Index", "width": "medium"},
            "col1": {
                "label": "Column 1",
                "width": "small",
                "required": True,
                "type_config": {"type": "link"},
            },
        }
        assert process_config_mapping(config_1) == config_1, (
            "Expected no changes to config mapping."
        )

        config_2: ColumnConfigMappingInput = {
            "index": {"label": "Index", "width": "medium"},
            "col1": "Column 1",
        }

        assert process_config_mapping(config_2) == {
            "index": {"label": "Index", "width": "medium"},
            "col1": {"label": "Column 1"},
        }, (
            "Expected string to be converted to valid column config dict with string as label."
        )

        config_3: ColumnConfigMappingInput = {
            "index": {"label": "Index", "width": "medium"},
            "col1": None,
        }
        # The None should be converted to a valid column config dict:
        assert process_config_mapping(config_3) == {
            "index": {"label": "Index", "width": "medium"},
            "col1": {"hidden": True},
        }, "Expected None to be converted to valid column config dict with hidden=True."

        config_4: ColumnConfigMappingInput = None  # type: ignore

        assert process_config_mapping(config_4) == {}, (
            "Expected None to be converted to empty dict."
        )

        with pytest.raises(StreamlitAPIException):
            process_config_mapping({"col1": ["a", "b"]})  # type: ignore

    def test_process_config_mapping_copies_button_column_result(self) -> None:
        """ButtonColumnResult configs are copied so later mutation is isolated."""
        button_result = ButtonColumn("Actions", key="action_click")
        processed_button = process_config_mapping({"actions": button_result})
        assert processed_button["actions"] == button_result.config
        processed_button["actions"]["label"] = "Changed"
        assert button_result.config["label"] != "Changed"

    def test_extract_button_column_configs(self):
        """Test extraction of interactive ButtonColumn wrapper configs."""
        button_column = ButtonColumn("Actions", key="action_click")
        processed_config, button_columns = extract_button_column_configs(
            {
                "name": "Name",
                2: button_column,
            }
        )

        assert processed_config == {
            "name": "Name",
            2: button_column.config,
        }
        assert button_columns == {"_pos:2": button_column}

    def test_extract_button_column_configs_with_none(self):
        """Test that a None column config returns (None, {})."""
        processed_config, button_columns = extract_button_column_configs(None)

        assert processed_config is None
        assert button_columns == {}

    def test_extract_button_column_configs_with_empty_dict(self):
        """Test that an empty column config returns ({}, {})."""
        processed_config, button_columns = extract_button_column_configs({})

        assert processed_config == {}
        assert button_columns == {}

    def test_extract_button_column_configs_with_string_key(self):
        """Test that a string-keyed ButtonColumn is extracted under its raw name."""
        button_column = ButtonColumn("Actions", key="action_click")
        processed_config, button_columns = extract_button_column_configs(
            {"actions": button_column}
        )

        assert processed_config == {"actions": button_column.config}
        # String keys are used as-is, without the positional "_pos:" prefix.
        assert button_columns == {"actions": button_column}

    def test_extract_button_column_configs_with_mixed_config_types(self):
        """Test extraction with multiple button columns alongside other config value types."""
        str_button = ButtonColumn("Edit", key="edit_click")
        pos_button = ButtonColumn("Delete", key="delete_click")
        processed_config, button_columns = extract_button_column_configs(
            {
                "name": "Name",  # str config
                "details": {"label": "Details"},  # ColumnConfig dict
                "hidden_col": None,  # None config
                "edit": str_button,  # string-keyed button
                1: pos_button,  # positional button
            }
        )

        # Non-button configs pass through unchanged, button configs are replaced
        # with their serializable .config attribute.
        assert processed_config == {
            "name": "Name",
            "details": {"label": "Details"},
            "hidden_col": None,
            "edit": str_button.config,
            1: pos_button.config,
        }
        # Both button columns are extracted, keyed by name (str) or "_pos:" prefix (int).
        assert button_columns == {
            "edit": str_button,
            "_pos:1": pos_button,
        }

    def test_update_column_config(self):
        """Test that the update_column_config function correctly updates a column's configuration."""

        # Create an initial column config mapping
        initial_column_config: ColumnConfigMapping = {
            "index": {"label": "Index", "width": "medium"},
            "col1": {"label": "Column 1", "width": "small"},
        }

        # Define the column and new column config to update
        column_to_update = "col1"
        new_column_config: ColumnConfig = {"width": "large", "disabled": True}

        # Call the update_column_config method
        update_column_config(initial_column_config, column_to_update, new_column_config)

        # Check if the column config was updated correctly
        expected_column_config: ColumnConfig = {
            "label": "Column 1",
            "width": "large",
            "disabled": True,
        }
        assert initial_column_config[column_to_update] == expected_column_config

        # Test updating a column that doesn't exist in the initial column config mapping
        column_to_update = "col2"
        new_column_config: ColumnConfig = {"label": "Column 2", "width": "medium"}

        # Call the update_column_config method
        update_column_config(initial_column_config, column_to_update, new_column_config)

        # Check if the new column config was added correctly
        assert initial_column_config[column_to_update] == new_column_config

    @parameterized.expand(
        [
            (DataFormat.COLUMN_VALUE_MAPPING, True),
            (DataFormat.LIST_OF_RECORDS, True),
            (DataFormat.LIST_OF_ROWS, True),
            (DataFormat.LIST_OF_VALUES, True),
            (DataFormat.NUMPY_LIST, True),
            (DataFormat.NUMPY_MATRIX, True),
            (DataFormat.PANDAS_ARRAY, True),
            (DataFormat.PANDAS_INDEX, True),
            (DataFormat.POLARS_DATAFRAME, True),
            (DataFormat.POLARS_LAZYFRAME, True),
            (DataFormat.POLARS_SERIES, True),
            (DataFormat.PYARROW_ARRAY, True),
            (DataFormat.SET_OF_VALUES, True),
            (DataFormat.TUPLE_OF_VALUES, True),
            # Some data formats which should not hide the index:
            (DataFormat.COLUMN_INDEX_MAPPING, False),
            (DataFormat.COLUMN_SERIES_MAPPING, False),
            (DataFormat.DASK_OBJECT, False),
            (DataFormat.KEY_VALUE_DICT, False),
            (DataFormat.MODIN_OBJECT, False),
            (DataFormat.PANDAS_DATAFRAME, False),
            (DataFormat.PANDAS_SERIES, False),
            (DataFormat.PANDAS_STYLER, False),
            (DataFormat.PYARROW_TABLE, False),
            (DataFormat.PYSPARK_OBJECT, False),
            (DataFormat.SNOWPANDAS_OBJECT, False),
            (DataFormat.SNOWPARK_OBJECT, False),
            (DataFormat.XARRAY_DATA_ARRAY, False),
            (DataFormat.XARRAY_DATASET, False),
        ]
    )
    def test_apply_data_specific_configs_hides_index(
        self, data_format: DataFormat, hidden: bool
    ):
        """Test that the index is hidden for some data formats."""
        columns_config: ColumnConfigMapping = {}
        apply_data_specific_configs(columns_config, data_format)

        if hidden:
            assert columns_config[INDEX_IDENTIFIER]["hidden"] == hidden, (
                f"Data of type {data_format} should be hidden."
            )
        else:
            assert INDEX_IDENTIFIER not in columns_config

    def test_nan_as_value_raises_exception(self):
        """Test that the usage of `nan` as value in column config raises an exception."""

        with pytest.raises(StreamlitAPIException):
            _convert_column_config_to_json(
                {
                    "label": "Col1",
                    "type_config": {
                        "type": "selectbox",
                        "options": ["a", "b", "c", np.nan],
                    },
                },
            )


class RegisterButtonColumnWidgetsTest(DeltaGeneratorTestCase):
    """Tests for registering interactive button-column widgets."""

    def test_register_button_column_widgets_attaches_widget_ids(self) -> None:
        """Each ButtonColumn is registered and mapped onto the dataframe proto."""
        button_col = ButtonColumn("Actions", key="action_click")
        proto = DataframeProto()
        register_button_column_widgets(
            dg=st._main,
            proto=proto,
            button_columns={"actions": button_col},
            ctx=self.script_run_ctx,
        )

        widget_id = proto.button_click_widgets["actions"]
        assert widget_id
        assert widget_id in self.script_run_ctx.shared.widget_ids_this_run


def test_described_column_config_drops_presentation_and_keeps_index_meaning() -> None:
    """The agent view keeps column meaning, including the index, and drops layout."""
    described = described_column_config(
        {
            "notes": {
                "label": "Notes",
                "width": 100,
                "alignment": "left",
                "pinned": True,
                "hidden": False,
            },
            INDEX_IDENTIFIER: {
                "label": "Month",
                "type": "date",
                "format": "MMM YYYY",
                "width": 20,
                "hidden": False,
            },
            "secret": {"hidden": True},
            "width_only": {"width": 40},
        }
    )

    assert described == {
        "notes": {"label": "Notes", "hidden": False},
        INDEX_IDENTIFIER: {"label": "Month", "type": "date", "format": "MMM YYYY"},
        "secret": {"hidden": True},
    }
    assert (
        described_column_config({INDEX_IDENTIFIER: {"width": 1, "hidden": True}})
        is None
    )
    assert described_column_config("unchanged") == "unchanged"


def test_described_column_config_preserves_non_dict_column_entries() -> None:
    """``described_column_config`` forwards non-dict column entries verbatim and drops layout-only dicts."""
    described = described_column_config(
        {
            "col_label": "Display Name",
            "col_hidden": None,
            "col_layout_only": {"width": 100},
        }
    )

    assert described == {"col_label": "Display Name", "col_hidden": None}


@pytest.mark.parametrize(
    ("mapping", "expected"),
    [
        (None, None),
        ("not-a-dict", None),
        ({INDEX_IDENTIFIER: None}, None),
        ({INDEX_IDENTIFIER: {"label": "Index"}}, None),
        ({INDEX_IDENTIFIER: {"hidden": "yes"}}, None),
        ({INDEX_IDENTIFIER: {"hidden": True}}, True),
        ({INDEX_IDENTIFIER: {"hidden": False}}, False),
    ],
    ids=[
        "none_mapping",
        "non_dict_mapping",
        "non_dict_index_config",
        "missing_hidden_key",
        "non_bool_hidden_value",
        "hidden_true",
        "hidden_false",
    ],
)
def test_described_hide_index_edge_cases(
    mapping: Any,
    expected: bool | None,
) -> None:
    """``described_hide_index`` returns the boolean hidden flag or ``None``."""
    assert described_hide_index(mapping) is expected
