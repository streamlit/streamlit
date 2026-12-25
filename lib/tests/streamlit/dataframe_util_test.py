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

import enum
import json
import os
import sqlite3
import unittest
from collections.abc import Callable, Generator, Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import date
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest
from pandas.api.types import infer_dtype
from parameterized import parameterized

from streamlit import dataframe_util
from streamlit.errors import StreamlitDataframeConversionError
from streamlit.type_util import get_fqn_type
from tests.streamlit.data_mocks.snowpandas_mocks import DataFrame as SnowpandasDataFrame
from tests.streamlit.data_mocks.snowpandas_mocks import Index as SnowpandasIndex
from tests.streamlit.data_mocks.snowpandas_mocks import Series as SnowpandasSeries
from tests.streamlit.data_mocks.snowpark_mocks import DataFrame as SnowparkDataFrame
from tests.streamlit.data_mocks.snowpark_mocks import Row as SnowparkRow
from tests.streamlit.data_test_cases import (
    SHARED_TEST_CASES,
    CaseMetadata,
    TestObject,
)
from tests.testutil import create_snowpark_session


class DataframeUtilTest(unittest.TestCase):
    def test_convert_pandas_df_to_arrow_bytes(self):
        df1 = pd.DataFrame(["foo", "bar"])
        df2 = pd.DataFrame(df1.dtypes)

        try:
            dataframe_util.convert_pandas_df_to_arrow_bytes(df2)
        except Exception as ex:
            self.fail(f"Converting dtype dataframes to Arrow should not fail: {ex}")

    def test_convert_pandas_df_to_arrow_bytes_downcasts_large_types(self):
        """Test that downcast_large_types converts large Arrow types to standard ones."""
        import pyarrow as pa

        df = pd.DataFrame(
            {"col": pd.array(["hello", "world"], dtype="string[pyarrow]")}
        )
        result_bytes = dataframe_util.convert_pandas_df_to_arrow_bytes(
            df, downcast_large_types=True
        )
        result_table = pa.ipc.open_stream(result_bytes).read_all()
        assert result_table.schema.field("col").type == pa.string()

    def test_convert_pandas_df_to_arrow_bytes_no_downcast_by_default(self):
        """Test that large types are preserved when downcast_large_types is False."""
        import pyarrow as pa

        df = pd.DataFrame(
            {"col": pd.array(["hello", "world"], dtype="string[pyarrow]")}
        )
        result_bytes = dataframe_util.convert_pandas_df_to_arrow_bytes(df)
        result_table = pa.ipc.open_stream(result_bytes).read_all()
        # The default ArrowDtype("string[pyarrow]") uses large_string on
        # pandas >= 3.0. Without downcasting the type should be preserved.
        col_type = result_table.schema.field("col").type
        assert col_type in {pa.string(), pa.large_string()}

    def test_convert_pandas_df_to_arrow_table_preserve_index(self):
        """preserve_index=True materializes a default RangeIndex as a column."""
        import pyarrow as pa

        df = pd.DataFrame({"col": [1, 2, 3]})

        with_index = dataframe_util.convert_pandas_df_to_arrow_table(
            df, preserve_index=True
        )
        without_index = dataframe_util.convert_pandas_df_to_arrow_table(df)

        assert isinstance(with_index, pa.Table)
        # With preserve_index=True the RangeIndex becomes a physical column; the
        # default keeps it as schema metadata only.
        assert without_index.num_columns == 1
        assert with_index.num_columns == 2

    def test_convert_pandas_df_to_arrow_table_applies_column_fixes(self):
        """Arrow-incompatible columns are fixed and the conversion still succeeds."""
        import pyarrow as pa

        # A dataframe of dtypes is not natively Arrow-serializable and exercises
        # the fix-and-retry fallback.
        df = pd.DataFrame(pd.DataFrame(["foo", "bar"]).dtypes)

        table = dataframe_util.convert_pandas_df_to_arrow_table(df)
        assert isinstance(table, pa.Table)

    def test_convert_pandas_df_to_arrow_table_placeholder_in_numeric_column(
        self,
    ) -> None:
        """The fallback stringifies a placeholder string in a numeric column."""
        df = pd.DataFrame({"price": [1.5, "—", 3.0], "qty": [1, 2, 3]})

        table = dataframe_util.convert_pandas_df_to_arrow_table(df)

        price_type = table.schema.field("price").type
        assert pa.types.is_string(price_type) or pa.types.is_large_string(price_type)
        assert table.schema.field("qty").type == pa.int64()
        assert table.column("price").to_pylist() == ["1.5", "—", "3.0"]
        assert table.column("qty").to_pylist() == [1, 2, 3]

    @parameterized.expand([("INFO", False), ("DEBUG", True)])
    def test_convert_pandas_df_to_arrow_table_fallback_logs_traceback_only_at_debug(
        self, level: str, expect_traceback: bool
    ) -> None:
        """The fallback logs the conversion error in one INFO line and attaches the
        traceback only at debug level."""
        df = pd.DataFrame({"price": [1.5, "—", 3.0]})

        with self.assertLogs(logger="streamlit.dataframe_util", level=level) as cm:
            dataframe_util.convert_pandas_df_to_arrow_table(df)

        assert len(cm.records) == 1
        record = cm.records[0]
        assert record.levelname == "INFO"
        assert "Conversion failed for column price" in record.getMessage()
        if expect_traceback:
            assert record.exc_info
            assert isinstance(record.exc_info[1], pa.ArrowInvalid)
        else:
            assert not record.exc_info

    def test_convert_pandas_df_to_arrow_table_retry_failure_raises(self):
        """A second from_pandas failure raises StreamlitDataframeConversionError."""
        df = pd.DataFrame({"col": [1, 2, 3]})
        arrow_error = pa.ArrowInvalid("still incompatible")
        fake_pa = MagicMock()
        fake_pa.ArrowTypeError = pa.ArrowTypeError
        fake_pa.ArrowInvalid = pa.ArrowInvalid
        fake_pa.ArrowNotImplementedError = pa.ArrowNotImplementedError
        fake_pa.Table.from_pandas.side_effect = arrow_error

        with (
            # pa.Table is a C-extension type, so from_pandas cannot be patched
            # on the class. Replace the local ``import pyarrow`` instead.
            patch.dict("sys.modules", {"pyarrow": fake_pa}),
            pytest.raises(
                StreamlitDataframeConversionError,
                match="Unable to convert dataframe to Arrow table",
            ) as exc_info,
        ):
            dataframe_util.convert_pandas_df_to_arrow_table(df)

        assert exc_info.value.__cause__ is arrow_error

    def test_convert_arrow_table_to_arrow_bytes_downcasts_large_list(self):
        """Test that convert_arrow_table_to_arrow_bytes downcasts large_list to list."""
        table = pa.table(
            {
                "list_col": pa.array(
                    [[1, 2], [3, 4, 5]], type=pa.large_list(pa.int64())
                ),
                "str_col": pa.array(["a", "b"], type=pa.large_string()),
            }
        )

        result_bytes = dataframe_util.convert_arrow_table_to_arrow_bytes(table)
        result_table = pa.ipc.open_stream(result_bytes).read_all()

        # large_list should be downcast to list
        list_field = result_table.schema.field("list_col")
        assert pa.types.is_list(list_field.type)
        assert not pa.types.is_large_list(list_field.type)

        # large_string should be preserved (Arrow JS supports it)
        str_field = result_table.schema.field("str_col")
        assert pa.types.is_large_string(str_field.type)

    @parameterized.expand(
        SHARED_TEST_CASES,
    )
    def test_convert_anything_to_pandas_df(
        self,
        name: str,
        input_data: Any,
        metadata: CaseMetadata,
    ):
        """Test that `convert_anything_to_pandas_df` correctly converts
        a variety of types to a DataFrame.
        """
        converted_df = dataframe_util.convert_anything_to_pandas_df(input_data)
        assert isinstance(converted_df, pd.DataFrame)
        assert converted_df.shape[0] == metadata.expected_rows
        assert converted_df.shape[1] == metadata.expected_cols

    @parameterized.expand(
        SHARED_TEST_CASES,
    )
    def test_unevaluated_dataframe_handling(
        self,
        name: str,
        input_data: Any,
        metadata: CaseMetadata,
    ):
        """Test that unevaluated data objects are correctly detected and
        handled by limiting the number of rows to be displayed.
        """
        with patch("streamlit.dataframe_util._show_data_information") as mock:
            if metadata.is_unevaluated:
                assert dataframe_util.is_unevaluated_data_object(input_data) is True
                converted_df = dataframe_util.convert_anything_to_pandas_df(
                    input_data, max_unevaluated_rows=1
                )
                assert isinstance(converted_df, pd.DataFrame)
                assert converted_df.shape[0] <= 1
                mock.assert_called_once()
            else:
                assert dataframe_util.is_unevaluated_data_object(input_data) is False
                converted_df = dataframe_util.convert_anything_to_pandas_df(
                    input_data, max_unevaluated_rows=1
                )
                assert converted_df.shape[0] == metadata.expected_rows
                mock.assert_not_called()

    def test_convert_anything_to_pandas_df_ensure_copy(self):
        """Test that `convert_anything_to_pandas_df` creates a copy of the original
        dataframe if `ensure_copy` is True.
        """
        original_df = pd.DataFrame(
            {
                "integer": [1, 2, 3],
                "float": [1.0, 2.1, 3.2],
                "string": ["foo", "bar", None],
            },
            index=[1.0, "foo", 3],
        )

        converted_df = dataframe_util.convert_anything_to_pandas_df(
            original_df, ensure_copy=True
        )
        # Apply a change
        converted_df.loc[:, "integer"] = [4, 5, 6]
        # Ensure that the original dataframe is not changed
        assert original_df["integer"].to_list() == [1, 2, 3]

        converted_df = dataframe_util.convert_anything_to_pandas_df(
            original_df, ensure_copy=False
        )
        # Apply a change
        converted_df.loc[:, "integer"] = [4, 5, 6]
        # The original dataframe should be changed here since ensure_copy is False
        assert original_df["integer"].to_list() == [4, 5, 6]

    @pytest.mark.usefixtures("benchmark")
    def test_convert_anything_to_pandas_df_ensure_copy_performance(self):
        """Performance test for `convert_anything_to_pandas_df` with `ensure_copy`."""
        self.benchmark(
            DataframeUtilTest.test_convert_anything_to_pandas_df_ensure_copy, self
        )

    def test_convert_anything_to_pandas_df_supports_key_value_dicts(self):
        """Test that `convert_anything_to_pandas_df` correctly converts
        key-value dicts to a dataframe.
        """
        data = {"a": 1, "b": 2}
        df = dataframe_util.convert_anything_to_pandas_df(data)
        pd.testing.assert_frame_equal(
            df, pd.DataFrame.from_dict(data, orient="index", columns=["value"])
        )

    def test_convert_anything_to_pandas_df_converts_stylers(self):
        """Test that `convert_anything_to_pandas_df` correctly converts Stylers to DF,
        without cloning the data.
        """
        original_df = pd.DataFrame(
            {
                "integer": [1, 2, 3],
                "float": [1.0, 2.1, 3.2],
                "string": ["foo", "bar", None],
            },
            index=[1.0, "foo", 3],
        )

        original_styler = original_df.style.highlight_max(axis=0)

        out = dataframe_util.convert_anything_to_pandas_df(original_styler)
        assert id(original_styler) != id(out)
        assert id(original_df) == id(out)
        pd.testing.assert_frame_equal(original_df, out)

    def test_convert_anything_to_pandas_df_converts_stylers_and_clones_data(self):
        """Test that `convert_anything_to_pandas_df` correctly converts Stylers to DF, cloning the data."""
        original_df = pd.DataFrame(
            {
                "integer": [1, 2, 3],
                "float": [1.0, 2.1, 3.2],
                "string": ["foo", "bar", None],
            },
            index=[1.0, "foo", 3],
        )

        original_styler = original_df.style.highlight_max(axis=0)

        out = dataframe_util.convert_anything_to_pandas_df(
            original_styler, ensure_copy=True
        )
        assert id(original_styler) != id(out)
        assert id(original_df) != id(out)
        pd.testing.assert_frame_equal(original_df, out)

    def test_convert_anything_to_pandas_df_calls_to_pandas_when_available(self):
        class DataFrameIsh:
            def to_pandas(self):
                return pd.DataFrame([])

        converted = dataframe_util.convert_anything_to_pandas_df(DataFrameIsh())
        assert isinstance(converted, pd.DataFrame)
        assert converted.empty

    @pytest.mark.skipif(
        not hasattr(pa.Table.from_pydict({"col": [1]}), "__arrow_c_stream__"),
        reason="PyArrow version does not support __arrow_c_stream__ on Table",
    )
    def test_convert_anything_to_pandas_df_uses_arrow_pycapsule_interface(self):
        """Test that objects implementing __arrow_c_stream__ are converted via
        the Arrow PyCapsule Interface.
        """

        class ArrowStreamObject:
            """Mock object that implements __arrow_c_stream__ via a PyArrow Table."""

            def __init__(self):
                self._table = pa.Table.from_pydict({"col": [1, 2, 3]})
                self.stream_called = False

            def __arrow_c_stream__(self, requested_schema=None):
                self.stream_called = True
                return self._table.__arrow_c_stream__(requested_schema)

        obj = ArrowStreamObject()
        result = dataframe_util.convert_anything_to_pandas_df(obj)

        assert obj.stream_called
        assert isinstance(result, pd.DataFrame)
        assert list(result.columns) == ["col"]
        assert list(result["col"]) == [1, 2, 3]

        # Test ensure_copy behavior
        obj2 = ArrowStreamObject()
        dataframe_util.convert_anything_to_pandas_df(obj2, ensure_copy=False)
        result_with_copy = dataframe_util.convert_anything_to_pandas_df(
            obj2, ensure_copy=True
        )
        # Modifying the copy should not affect future conversions
        result_with_copy["col"] = [10, 20, 30]
        result_fresh = dataframe_util.convert_anything_to_pandas_df(
            obj2, ensure_copy=False
        )
        assert list(result_fresh["col"]) == [1, 2, 3]

    @pytest.mark.skipif(
        not hasattr(pa.Table.from_pydict({"col": [1]}), "__arrow_c_stream__"),
        reason="PyArrow version does not support __arrow_c_stream__ on Table",
    )
    def test_convert_anything_to_pandas_df_pycapsule_fallback_on_arrow_error(self):
        """Test that ArrowInvalid errors from __arrow_c_stream__ fall back to
        other conversion methods.
        """

        class BrokenArrowStreamObject:
            """Mock object with __arrow_c_stream__ that raises ArrowInvalid,
            but has a to_pandas fallback.
            """

            def __init__(self):
                self.stream_called = False
                self.to_pandas_called = False

            def __arrow_c_stream__(self, requested_schema=None):
                """Raise ArrowInvalid to simulate an object with incompatible schema."""
                self.stream_called = True
                import pyarrow as pa

                raise pa.ArrowInvalid("Test: simulated non-struct type export")

            def to_pandas(self):
                """Fallback via to_pandas method (checked before __arrow_c_stream__)."""
                self.to_pandas_called = True
                return pd.DataFrame({"values": [1, 2, 3]})

        # Note: to_pandas is checked BEFORE __arrow_c_stream__ in the conversion code,
        # so we need to test the fallback by ensuring to_pandas is used.
        obj = BrokenArrowStreamObject()
        result = dataframe_util.convert_anything_to_pandas_df(obj)

        # Since to_pandas is checked first, it should be called
        assert obj.to_pandas_called
        # __arrow_c_stream__ should NOT be called since to_pandas succeeded first
        assert not obj.stream_called
        # Verify result is correct
        assert isinstance(result, pd.DataFrame)
        assert list(result["values"]) == [1, 2, 3]

    @pytest.mark.skipif(
        not hasattr(pa.Table.from_pydict({"col": [1]}), "__arrow_c_stream__"),
        reason="PyArrow version does not support __arrow_c_stream__ on Table",
    )
    def test_pycapsule_arrow_error_falls_back_to_next_converter(self):
        """Test that ArrowInvalid from __arrow_c_stream__ causes fallback to
        later conversion methods (interchange protocol or pandas constructor).
        """

        class PyCapsuleOnlyObject:
            """Object with only __arrow_c_stream__ (no to_pandas or __dataframe__).

            This tests that when PyCapsule fails with ArrowInvalid, the code
            continues to later fallback paths.
            """

            def __init__(self):
                self.stream_called = False

            def __arrow_c_stream__(self, requested_schema=None):
                self.stream_called = True
                import pyarrow as pa

                raise pa.ArrowInvalid("Test: non-struct schema")

        obj = PyCapsuleOnlyObject()

        # Should raise because there's no fallback after PyCapsule fails
        with pytest.raises(
            StreamlitDataframeConversionError, match="Unable to convert"
        ):
            dataframe_util.convert_anything_to_pandas_df(obj)

        # Verify the PyCapsule path was attempted
        assert obj.stream_called

    @parameterized.expand(
        SHARED_TEST_CASES,
    )
    def test_convert_anything_to_arrow_bytes(
        self,
        name: str,
        input_data: Any,
        metadata: CaseMetadata,
    ):
        """Test that `convert_anything_to_arrow_bytes` correctly converts
        a variety of types to Arrow bytes.
        """
        converted_bytes = dataframe_util.convert_anything_to_arrow_bytes(input_data)
        assert isinstance(converted_bytes, bytes)

        # Load bytes back into a DataFrame and check the shape.
        reconstructed_df = dataframe_util.convert_arrow_bytes_to_pandas_df(
            converted_bytes
        )
        assert reconstructed_df.shape[0] == metadata.expected_rows
        assert reconstructed_df.shape[1] == metadata.expected_cols

    @parameterized.expand(
        [
            # Complex numbers:
            (pd.Series([1 + 2j, 3 + 4j, 5 + 6 * 1j], dtype=np.complex64), "string"),
            (pd.Series([1 + 2j, 3 + 4j, 5 + 6 * 1j], dtype=np.complex128), "string"),
            # Mixed-integer types:
            (pd.Series([1, 2, "3"]), "string"),
            # Mixed:
            (pd.Series([1, 2.1, "3", True]), "string"),
            # Frozenset (converted to list, not string):
            (pd.Series([frozenset([1, 2]), frozenset([3, 4])]), "list"),
            # Dicts serialize fine in PyArrow, but are stringified because of
            # Arrow JS issues (see comments in Quiver.ts). This check has to stay
            # ahead of the trial conversion, which would let dicts through:
            (pd.Series([{"a": 1}, {"b": 2}]), "string"),
            # Complex types:
            (pd.Series([TestObject(), TestObject()]), "string"),
            # Lists with inconsistent nesting levels are not serializable by
            # PyArrow, in either order:
            (pd.Series([[1, 2], [[1, 2], [3, 4]]]), "string"),
            (pd.Series([[[1, 2], [3, 4]], [1, 2]]), "string"),
            # Same, with a leading null so the first value is found via dropna():
            (pd.Series([None, [1, 2], [[3, 4]]]), "string"),
            # GeoJSON-shaped coordinates (Polygon next to MultiPolygon):
            (
                pd.Series(
                    [
                        [[[0, 0], [1, 0], [1, 1], [0, 0]]],
                        [[[[0, 0], [1, 0], [1, 1], [0, 0]]]],
                    ]
                ),
                "string",
            ),
            # A list next to a dict: the first value isn't dict-like, so only the
            # trial conversion catches this:
            (pd.Series([[1, 2], {"a": 1}]), "string"),
            # Values PyArrow rejects without one of its own error types (an int
            # that doesn't fit into int64 raises ``OverflowError``):
            (pd.Series([[2**70], [1]]), "string"),
            # Supported types:
            #
            # Consistently nested lists are serializable by PyArrow:
            (pd.Series([[[1, 2], [3, 4]], [[5, 6], [7, 8]]]), None),
            (pd.Series([[[[1]]], [[[2]]]]), None),
            # Tuples mix with lists, lengths may differ, and nulls are fine:
            (pd.Series([(1, 2), [3, 4]]), None),
            (pd.Series([[1, 2, 3], [4]]), None),
            (pd.Series([[1, 2], None]), None),
            (pd.Series([1, 2, 3]), None),
            (pd.Series([1, 2, 3.0]), None),
            (pd.Series(["foo", "bar"]), None),
            (pd.Series([True, False, None]), None),
            (pd.Series(["foo", "bar", None]), None),
            (pd.Series([[1, 2], [3, 4]]), None),
            (pd.Series(["a", "b", "c", "a"], dtype="category"), None),
            (pd.Series([date(2020, 1, 1), date(2020, 1, 2)]), None),
            (pd.Series([Decimal("1.1"), Decimal("2.2")]), None),
            (pd.Series([np.timedelta64(1, "D"), np.timedelta64(2, "D")]), None),
            (pd.Series([pd.Timedelta("1 days"), pd.Timedelta("2 days")]), None),
        ]
    )
    def test_determine_arrow_column_fix(self, column: pd.Series, fix_type: str | None):
        assert dataframe_util.determine_arrow_column_fix(column) == fix_type, (
            f"Expected {column} to have fix_type={fix_type!r}."
        )

    @parameterized.expand(
        [
            (pd.Series([[1, 2], [[1, 2], [3, 4]]]),),
            (pd.Series([[1, 2], {"a": 1}]),),
            (pd.Series([[2**70], [1]]),),
        ]
    )
    def test_determine_arrow_column_fix_without_trial_conversion(
        self, column: pd.Series
    ) -> None:
        """Test that `trial_conversion=False` skips the trial PyArrow conversion.

        Callers that serialize right after pass ``trial_conversion=False`` to keep
        the check cheap (see `st.data_editor`), so these columns must stay
        undetected here and be caught by the failing serialization instead.
        """
        assert (
            dataframe_util.determine_arrow_column_fix(column, trial_conversion=False)
            is None
        ), f"Expected {column.tolist()} to require a trial conversion."
        assert dataframe_util.determine_arrow_column_fix(column) == "string"

    @parameterized.expand(
        [
            # Complex numbers:
            (pd.Series([1 + 2j, 3 + 4j, 5 + 6 * 1j]), True),
            # Mixed-integer types:
            (pd.Series([1, 2, "3"]), True),
            # Mixed:
            (pd.Series([1, 2.1, "3", True]), True),
            # Dicts:
            (pd.Series([{"a": 1}, {"b": 2}]), True),
            # Complex types:
            (pd.Series([TestObject(), TestObject()]), True),
            # Supported types:
            (pd.Series([1, 2, 3]), False),
            (pd.Series([1, 2, 3.0]), False),
            (pd.Series(["foo", "bar"]), False),
            (pd.Series([True, False, None]), False),
            (pd.Series(["foo", "bar", None]), False),
            (pd.Series([[1, 2], [3, 4]]), False),
            (pd.Series(["a", "b", "c", "a"], dtype="category"), False),
            (pd.Series([date(2020, 1, 1), date(2020, 1, 2)]), False),
            (pd.Series([Decimal("1.1"), Decimal("2.2")]), False),
            (pd.Series([pd.Timedelta("1 days"), pd.Timedelta("2 days")]), False),
            (pd.Series([np.timedelta64(1, "D"), np.timedelta64(2, "D")]), False),
        ]
    )
    def test_fix_arrow_incompatible_column_types(
        self, column: pd.Series, incompatible: bool
    ):
        """Test that `fix_arrow_incompatible_column_types` correctly fixes
        columns containing unsupported types by converting them to string and
        leaves supported columns unchanged.
        """
        df = pd.DataFrame({"c1": column})
        fixed_df = dataframe_util.fix_arrow_incompatible_column_types(df)
        col_dtype = fixed_df["c1"].dtype
        inferred_type = infer_dtype(fixed_df["c1"])

        if incompatible:
            # Column should have been converted to string.
            assert isinstance(col_dtype, pd.StringDtype)
            assert inferred_type == "string"
        else:
            # Column should have the original type.
            assert col_dtype == df["c1"].dtype
            assert inferred_type == infer_dtype(df["c1"])

    def test_fix_no_columns(self):
        """Test that `fix_arrow_incompatible_column_types` does not
        modify a DataFrame if all columns are compatible with Arrow.
        """

        df = pd.DataFrame(
            {
                "integer": [1, 2, 3],
                "float": [1.1, 2.2, 3.3],
                "string": ["foo", "bar", None],
                "boolean": [True, False, None],
            }
        )

        fixed_df = dataframe_util.fix_arrow_incompatible_column_types(df)
        pd.testing.assert_frame_equal(df, fixed_df)

    def test_fix_mixed_column_types(self):
        """Test that `fix_arrow_incompatible_column_types` correctly fixes
        columns containing mixed types by converting them to string.
        """
        df = pd.DataFrame(
            {
                "mixed-integer": [1, "foo", 3],
                "mixed": [1.0, "foo", 3],
                "integer": [1, 2, 3],
                "float": [1.0, 2.1, 3.2],
                "string": ["foo", "bar", None],
            },
            index=[1.0, "foo", 3],
        )

        fixed_df = dataframe_util.fix_arrow_incompatible_column_types(df)

        # Check dtypes
        assert isinstance(fixed_df["mixed-integer"].dtype, pd.StringDtype)
        assert isinstance(fixed_df["mixed"].dtype, pd.StringDtype)
        assert pd.api.types.is_integer_dtype(fixed_df["integer"].dtype)
        assert pd.api.types.is_float_dtype(fixed_df["float"].dtype)
        # pandas 3.x infers string columns as StringDtype instead of object
        assert pd.api.types.is_object_dtype(
            fixed_df["string"].dtype
        ) or pd.api.types.is_string_dtype(fixed_df["string"].dtype)
        assert fixed_df.index.dtype.kind == "O"

        # Check inferred types:
        assert infer_dtype(fixed_df["mixed-integer"]) == "string"
        assert infer_dtype(fixed_df["mixed"]) == "string"
        assert infer_dtype(fixed_df["integer"]) == "integer"
        assert infer_dtype(fixed_df["float"]) == "floating"
        assert infer_dtype(fixed_df["string"]) == "string"
        assert infer_dtype(fixed_df.index) == "string"

    def test_data_frame_with_unsupported_column_types(self):
        """Test that `data_frame_to_bytes` correctly handles dataframes
        with unsupported column types by converting those types to string.
        """
        df = pd.DataFrame(
            {
                "mixed-integer": [1, "foo", 3],
                "mixed": [1.0, "foo", 3],
                "complex": [1 + 2j, 3 + 4j, 5 + 6 * 1j],
                "integer": [1, 2, 3],
                "float": [1.0, 2.1, 3.2],
                "string": ["foo", "bar", None],
            },
            index=[1.0, "foo", 3],
        )

        try:
            dataframe_util.convert_pandas_df_to_arrow_bytes(df)
        except Exception as ex:
            self.fail(
                "No exception should have been thrown here. "
                f"Unsupported types of this dataframe should have been automatically fixed: {ex}"
            )

    @parameterized.expand(
        [
            ("flat_and_nested_lists", [[1, 2], [[1, 2], [3, 4]]]),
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
    def test_arrow_conversion_stringifies_unserializable_list_columns(
        self, _name: str, values: list[Any]
    ) -> None:
        """Test that columns of lists that PyArrow cannot serialize are stringified.

        Regression test for https://github.com/streamlit/streamlit/issues/9380
        """
        df = pd.DataFrame({"c1": values})

        converted_bytes = dataframe_util.convert_pandas_df_to_arrow_bytes(df)

        reconstructed_df = dataframe_util.convert_arrow_bytes_to_pandas_df(
            converted_bytes
        )
        assert reconstructed_df["c1"].tolist() == [str(value) for value in values]

    @pytest.mark.skipif(
        dataframe_util.is_pandas_version_less_than("3.0.0"),
        reason="groupby().agg('unique') returns ArrowStringArray only in pandas 3+",
    )
    def test_extension_array_in_cells_detected_as_incompatible(self) -> None:
        """Test that columns with ExtensionArrays are detected as incompatible.

        In pandas 3+, groupby().agg("unique") on string columns returns ArrowStringArray
        objects in cells, which PyArrow cannot serialize directly.
        """
        df = pd.DataFrame({"col1": [1, 2, 1, 1], "col2": ["a", "b", "c", "d"]})
        df_grouped = df.groupby("col1").agg({"col2": "unique"})

        assert dataframe_util.determine_arrow_column_fix(df_grouped["col2"]) == "list"

    def test_fix_frozenset_in_cells_converts_to_list(self) -> None:
        """Test that fix_arrow_incompatible_column_types converts frozensets to lists."""
        df = pd.DataFrame({"c1": [frozenset([1, 2]), frozenset([3, 4])]})
        fixed_df = dataframe_util.fix_arrow_incompatible_column_types(df)

        # Frozenset values should be converted to lists.
        # Use sorted() since frozenset iteration order is implementation-defined.
        assert [sorted(x) for x in fixed_df["c1"].tolist()] == [[1, 2], [3, 4]]

        # The fixed dataframe should serialize to Arrow without error
        dataframe_util.convert_pandas_df_to_arrow_bytes(fixed_df)

    def test_fix_frozenset_with_nan_values(self) -> None:
        """Test that fix_arrow_incompatible_column_types handles NaN with frozensets."""
        df = pd.DataFrame({"c1": [frozenset([1, 2]), None, frozenset([3, 4])]})
        fixed_df = dataframe_util.fix_arrow_incompatible_column_types(df)

        # Frozenset values should be converted to lists, None preserved.
        # Use sorted() since frozenset iteration order is implementation-defined.
        result = fixed_df["c1"].tolist()
        assert sorted(result[0]) == [1, 2]
        assert result[1] is None
        assert sorted(result[2]) == [3, 4]

        # The fixed dataframe should serialize to Arrow without error
        dataframe_util.convert_pandas_df_to_arrow_bytes(fixed_df)

    @pytest.mark.skipif(
        dataframe_util.is_pandas_version_less_than("3.0.0"),
        reason="groupby().agg('unique') returns ArrowStringArray only in pandas 3+",
    )
    def test_fix_extension_array_in_cells_converts_to_list(self) -> None:
        """Test that fix_arrow_incompatible_column_types converts ExtensionArrays to lists."""
        df = pd.DataFrame({"col1": [1, 2, 1, 1], "col2": ["a", "b", "c", "d"]})
        df_grouped = df.groupby("col1").agg({"col2": "unique"})

        fixed_df = dataframe_util.fix_arrow_incompatible_column_types(df_grouped)

        # ExtensionArray values should be converted to lists
        assert isinstance(fixed_df["col2"].iloc[0], list)
        assert set(fixed_df["col2"].iloc[0]) == {"a", "c", "d"}
        assert fixed_df["col2"].iloc[1] == ["b"]

        # The fixed dataframe should serialize to Arrow without error
        dataframe_util.convert_pandas_df_to_arrow_bytes(fixed_df)

    @pytest.mark.skipif(
        dataframe_util.is_pandas_version_less_than("3.0.0"),
        reason="groupby().agg('unique') returns ArrowStringArray only in pandas 3+",
    )
    def test_fix_extension_array_with_nan_values(self) -> None:
        """Test that fix_arrow_incompatible_column_types handles NaN values gracefully.

        Regression test for columns containing both ExtensionArray values and NaN/None
        values (e.g., from reindexing a grouped DataFrame).
        """
        df = pd.DataFrame({"col1": [1, 2, 1, 1], "col2": ["a", "b", "c", "d"]})
        df_grouped = df.groupby("col1").agg({"col2": "unique"})
        # Reindex with [3, 1, 2] so the first row is NaN - this tests that the
        # detection logic properly handles NaN at iloc[0] by using dropna().
        df_reindexed = df_grouped.reindex([3, 1, 2])

        fixed_df = dataframe_util.fix_arrow_incompatible_column_types(df_reindexed)

        # With reindex([3, 1, 2]): iloc[0] is NaN (group 3 doesn't exist),
        # iloc[1] and iloc[2] are ExtensionArrays that should be converted to lists.
        assert pd.isna(fixed_df["col2"].iloc[0])
        assert isinstance(fixed_df["col2"].iloc[1], list)
        assert isinstance(fixed_df["col2"].iloc[2], list)

        # The fixed dataframe should serialize to Arrow without error
        dataframe_util.convert_pandas_df_to_arrow_bytes(fixed_df)

    def test_is_pandas_data_object(self):
        """Test that `is_pandas_data_object` correctly detects pandas data objects."""
        assert dataframe_util.is_pandas_data_object(pd.DataFrame()) is True
        assert dataframe_util.is_pandas_data_object(pd.Series(dtype="float64")) is True
        assert dataframe_util.is_pandas_data_object(pd.Index(["a", "b"])) is True
        assert dataframe_util.is_pandas_data_object(pd.array(["a", "b"])) is True
        assert dataframe_util.is_pandas_data_object(["a", "b"]) is False

    def test_is_snowpandas_data_object(self):
        df = pd.DataFrame([1, 2, 3])

        assert not dataframe_util.is_snowpandas_data_object(df)

        # Our mock objects should be detected as snowpandas data objects:
        assert dataframe_util.is_snowpandas_data_object(SnowpandasDataFrame(df))
        assert dataframe_util.is_snowpandas_data_object(SnowpandasSeries(df))
        assert dataframe_util.is_snowpandas_data_object(SnowpandasIndex(df))

    def test_is_snowpark_row_list(self):
        class DummyClass:
            """DummyClass for testing purposes"""

        # empty list should not be snowpark dataframe
        assert not dataframe_util.is_snowpark_row_list([])

        # list with items should not be snowpark dataframe
        assert not dataframe_util.is_snowpark_row_list(["any text"])
        assert not dataframe_util.is_snowpark_row_list([123])
        assert not dataframe_util.is_snowpark_row_list([DummyClass()])

        # list with SnowparkRow should be SnowparkDataframe
        assert dataframe_util.is_snowpark_row_list(
            [
                SnowparkRow({"col1": 1, "col2": "foo"}),
                SnowparkRow({"col1": 2, "col2": "bar"}),
            ]
        )

    def test_is_snowpark_dataframe(self):
        df = pd.DataFrame(
            {
                "mixed-integer": [1, "foo", 3],
                "mixed": [1.0, "foo", 3],
                "complex": [1 + 2j, 3 + 4j, 5 + 6 * 1j],
                "integer": [1, 2, 3],
                "float": [1.0, 2.1, 3.2],
                "string": ["foo", "bar", None],
            },
            index=[1.0, "foo", 3],
        )

        # pandas dataframe should not be SnowparkDataFrame
        assert not dataframe_util.is_snowpark_data_object(df)

        # if snowflake.snowpark.dataframe.DataFrame def is_snowpark_data_object should return true
        assert dataframe_util.is_snowpark_data_object(SnowparkDataFrame(df))

    def test_verify_sqlite3_integration(self):
        """Verify that sqlite3 cursor can be used as a data source."""

        with closing(sqlite3.connect("file::memory:", uri=True)) as con:
            cur = con.cursor()
            cur.execute("CREATE TABLE movie(title, year, score)")
            cur.execute("""
                INSERT INTO movie VALUES
                    ('Monty Python and the Holy Grail', 1975, 8.2),
                    ('And Now for Something Completely Different', 1971, 7.5)
            """)
            con.commit()
            db_cursor = cur.execute("SELECT * FROM movie")
            assert dataframe_util.is_dbapi_cursor(db_cursor) is True
            assert (
                dataframe_util.determine_data_format(db_cursor)
                is dataframe_util.DataFormat.DBAPI_CURSOR
            )
            converted_df = dataframe_util.convert_anything_to_pandas_df(db_cursor)
            assert isinstance(
                converted_df,
                pd.DataFrame,
            )
            assert converted_df.shape == (2, 3)

    @pytest.mark.require_integration
    def test_verify_duckdb_db_api_integration(self):
        """Test that duckdb cursor can be used as a data source.

        https://duckdb.org/docs/api/python/dbapi
        """
        import duckdb

        con = duckdb.connect(database=":memory:")
        con.execute(
            "CREATE TABLE items (item VARCHAR, value DECIMAL(10, 2), count INTEGER)"
        )
        con.execute("INSERT INTO items VALUES ('jeans', 20.0, 1), ('hammer', 42.2, 2)")
        con.execute("SELECT * FROM items")

        assert dataframe_util.is_dbapi_cursor(con) is True
        assert (
            dataframe_util.determine_data_format(con)
            is dataframe_util.DataFormat.DBAPI_CURSOR
        )
        converted_df = dataframe_util.convert_anything_to_pandas_df(con)
        assert isinstance(
            converted_df,
            pd.DataFrame,
        )
        assert converted_df.shape == (2, 3)
        con.close()

    @pytest.mark.require_integration
    def test_verify_duckdb_relational_api_integration(self):
        """Test that duckdb relational API can be used as a data source.

        https://duckdb.org/docs/api/python/relational_api
        """
        import duckdb

        items = pd.DataFrame([["foo", 1], ["bar", 2]], columns=["name", "value"])
        db_relation = duckdb.sql("SELECT * from items")

        assert dataframe_util.is_duckdb_relation(db_relation) is True, (
            "Object is not a known DuckDB relation: " + get_fqn_type(db_relation)
        )
        assert (
            dataframe_util.determine_data_format(db_relation)
            is dataframe_util.DataFormat.DUCKDB_RELATION
        )
        converted_df = dataframe_util.convert_anything_to_pandas_df(db_relation)
        assert isinstance(
            converted_df,
            pd.DataFrame,
        )
        assert converted_df.shape == items.shape

    @pytest.mark.require_integration
    @pytest.mark.skipif(
        not os.environ.get("SNOWFLAKE_ACCOUNT")
        or not os.environ.get("SNOWFLAKE_PASSWORD"),
        reason="SNOWFLAKE_ACCOUNT and SNOWFLAKE_PASSWORD secrets must be set for this test to run.",
    )
    def test_verify_snowpark_integration(self):
        """Integration test snowpark object handling.
        This is in addition to the tests using the mocks to verify that
        the latest version of the library is still supported.
        """
        with create_snowpark_session() as snowpark_session:
            snowpark_df = snowpark_session.sql("SELECT 40+2 as COL1")

            assert dataframe_util.is_snowpark_data_object(snowpark_df) is True
            assert isinstance(
                dataframe_util.convert_anything_to_pandas_df(snowpark_df),
                pd.DataFrame,
            )

            snowpark_cached_result = snowpark_session.sql(
                "SELECT 40+2 as COL1"
            ).cache_result()
            assert (
                dataframe_util.is_snowpark_data_object(snowpark_cached_result) is True
            )
            assert isinstance(
                dataframe_util.convert_anything_to_pandas_df(snowpark_cached_result),
                pd.DataFrame,
            )

            snowpark_row_list = snowpark_session.sql("SELECT 40+2 as COL1").collect()
            assert dataframe_util.is_snowpark_row_list(snowpark_row_list) is True
            assert isinstance(
                dataframe_util.convert_anything_to_pandas_df(snowpark_row_list),
                pd.DataFrame,
            )

    @pytest.mark.require_integration
    def test_verify_dask_integration(self):
        """Integration test dask object handling.

        This is in addition to the tests using the mocks to verify that
        the latest version of the library is still supported.
        """
        import dask

        dask_df = dask.datasets.timeseries()

        assert dataframe_util.is_dask_object(dask_df) is True, (
            f"Failed to detect dask dataframe with type {get_fqn_type(dask_df)}"
        )
        assert isinstance(
            dataframe_util.convert_anything_to_pandas_df(dask_df),
            pd.DataFrame,
        )

        dask_series = dask_df["x"]
        assert dataframe_util.is_dask_object(dask_series) is True, (
            f"Failed to detect dask series with type {get_fqn_type(dask_series)}"
        )
        assert isinstance(
            dataframe_util.convert_anything_to_pandas_df(dask_series),
            pd.DataFrame,
        )

        dask_index = dask_df.index
        assert dataframe_util.is_dask_object(dask_index) is True, (
            f"Failed to detect dask index with type {get_fqn_type(dask_index)}"
        )
        assert isinstance(
            dataframe_util.convert_anything_to_pandas_df(dask_index),
            pd.DataFrame,
        )

    @parameterized.expand(
        SHARED_TEST_CASES,
    )
    def test_determine_data_format(
        self,
        name: str,
        input_data: Any,
        metadata: CaseMetadata,
    ):
        """Test that `determine_data_format` correctly determines the
        data format of a variety of data structures/types.
        """
        data_format = dataframe_util.determine_data_format(input_data)
        assert data_format == metadata.expected_data_format, (
            f"{input_data} is expected to be {metadata.expected_data_format} but was {data_format}."
        )

    @parameterized.expand(
        SHARED_TEST_CASES,
    )
    def test_convert_pandas_df_to_data_format(
        self,
        name: str,
        input_data: Any,
        metadata: CaseMetadata,
    ):
        """Test that `convert_pandas_df_to_data_format` correctly converts a
        DataFrame to the specified data format.
        """
        converted_df = dataframe_util.convert_anything_to_pandas_df(input_data)
        assert converted_df.shape[0] == metadata.expected_rows
        assert converted_df.shape[1] == metadata.expected_cols

        if metadata.expected_data_format == dataframe_util.DataFormat.UNKNOWN:
            with pytest.raises(
                StreamlitDataframeConversionError,
                match=r"Unsupported input data format: DataFormat.UNKNOWN",
            ):
                dataframe_util.convert_pandas_df_to_data_format(
                    converted_df, metadata.expected_data_format
                )
        else:
            converted_data = dataframe_util.convert_pandas_df_to_data_format(
                converted_df, metadata.expected_data_format
            )

            expected_type = (
                type(input_data)
                if metadata.expected_type is None
                else metadata.expected_type
            )
            # For pyarrow arrays, use isinstance check since pandas 3.x may return
            # LargeStringArray instead of StringArray for string columns
            if metadata.expected_data_format == dataframe_util.DataFormat.PYARROW_ARRAY:
                import pyarrow as pa

                assert isinstance(converted_data, pa.Array)
            else:
                assert type(converted_data) is expected_type

            if isinstance(converted_data, pd.DataFrame):
                assert converted_data.shape[0] == metadata.expected_rows
                assert converted_data.shape[1] == metadata.expected_cols
            elif (
                # Sets in python are unordered, so we can't compare them this way.
                metadata.expected_data_format != dataframe_util.DataFormat.SET_OF_VALUES
                and metadata.expected_type is None
            ):
                assert str(converted_data) == str(input_data)
                pd.testing.assert_frame_equal(
                    converted_df,
                    dataframe_util.convert_anything_to_pandas_df(converted_data),
                )

    def test_convert_to_unknown_format_raises_error(self):
        """Test that convert_pandas_df_to_data_format raises an exception if it is
        passed an unknown data format.
        """
        with pytest.raises(
            StreamlitDataframeConversionError,
            match=r"Unsupported input data format: DataFormat.UNKNOWN",
        ):
            dataframe_util.convert_pandas_df_to_data_format(
                pd.DataFrame({"a": [1, 2, 3]}), dataframe_util.DataFormat.UNKNOWN
            )

    def test_convert_df_with_missing_values(self):
        """Test that `convert_df_to_data_format` correctly converts
        all types of missing values to None.
        """

        # Add dataframe with different missing values:
        df = pd.DataFrame(
            {
                "missing": [None, pd.NA, np.nan, pd.NaT],
            }
        )

        assert dataframe_util.convert_pandas_df_to_data_format(
            df, dataframe_util.DataFormat.LIST_OF_VALUES
        ) == [None, None, None, None]
        assert dataframe_util.convert_pandas_df_to_data_format(
            df, dataframe_util.DataFormat.TUPLE_OF_VALUES
        ) == (None, None, None, None)
        assert dataframe_util.convert_pandas_df_to_data_format(
            df, dataframe_util.DataFormat.SET_OF_VALUES
        ) == {None}
        assert dataframe_util.convert_pandas_df_to_data_format(
            df, dataframe_util.DataFormat.LIST_OF_ROWS
        ) == [[None], [None], [None], [None]]
        assert dataframe_util.convert_pandas_df_to_data_format(
            df, dataframe_util.DataFormat.LIST_OF_RECORDS
        ) == [
            {"missing": None},
            {"missing": None},
            {"missing": None},
            {"missing": None},
        ]
        assert dataframe_util.convert_pandas_df_to_data_format(
            df, dataframe_util.DataFormat.COLUMN_VALUE_MAPPING
        ) == {"missing": [None, None, None, None]}
        assert dataframe_util.convert_pandas_df_to_data_format(
            df, dataframe_util.DataFormat.COLUMN_INDEX_MAPPING
        ) == {"missing": {0: None, 1: None, 2: None, 3: None}}
        assert dataframe_util.convert_pandas_df_to_data_format(
            df, dataframe_util.DataFormat.KEY_VALUE_DICT
        ) == {0: None, 1: None, 2: None, 3: None}

    def test_convert_df_preserves_none_after_row_assignment(self):
        """Regression test for https://github.com/streamlit/streamlit/issues/14693.

        In pandas 3.0+, infer_objects() converts None back to np.nan. This test
        verifies that None values assigned via df.loc[] are preserved as None.
        """
        # Simulate how data_editor adds new rows
        df = pd.DataFrame([{"Text": "Row 1"}])
        df.loc[1] = {"Text": None}

        result = dataframe_util.convert_pandas_df_to_data_format(
            df, dataframe_util.DataFormat.LIST_OF_RECORDS
        )
        # None must be preserved, not converted to np.nan
        assert result == [{"Text": "Row 1"}, {"Text": None}]

    def test_convert_anything_to_sequence_object_is_indexable(self):
        l1 = ["a", "b", "c"]
        l2 = dataframe_util.convert_anything_to_list(l1)

        # Assert that l1 was shallow copied into l2.
        assert l1 is not l2
        assert l1 == l2

    def test_convert_anything_to_sequence_object_not_indexable(self):
        converted_list = dataframe_util.convert_anything_to_list({"a", "b", "c"})
        assert "a" in converted_list
        assert "b" in converted_list
        assert "c" in converted_list

    def test_convert_anything_to_sequence_enum_is_indexable(self):
        """Test Enums are indexable"""

        class Opt(enum.Enum):
            OPT1 = 1
            OPT2 = 2

        class StrOpt(str, enum.Enum):  # noqa: UP042
            OPT1 = "a"
            OPT2 = "b"

        converted_list = dataframe_util.convert_anything_to_list(Opt)
        assert list(Opt) == converted_list

        converted_list = dataframe_util.convert_anything_to_list(StrOpt)
        assert list(StrOpt) == converted_list

    @parameterized.expand(
        SHARED_TEST_CASES,
    )
    def test_convert_anything_to_sequence(
        self,
        name: str,
        input_data: Any,
        metadata: CaseMetadata,
    ):
        """Test that `convert_anything_to_sequence` correctly converts
        a variety of types to a sequence.
        """
        converted_sequence = dataframe_util.convert_anything_to_list(input_data)

        # We convert to a set for the check since some of the formats don't
        # have a guaranteed order.
        assert {str(item) for item in converted_sequence} == {
            str(item) for item in metadata.expected_sequence
        }
        # Check that it is a new object and not the same as the input:
        assert converted_sequence is not input_data

    @parameterized.expand(
        [
            (
                "default_range_index",
                pd.DataFrame([[1, 2], [3, 4]], columns=["a", "b"]),
                True,
            ),
            (
                "explicit_range_index",
                pd.DataFrame(
                    [[1, 2], [3, 4]], columns=["a", "b"], index=pd.RangeIndex(5, 7)
                ),
                True,
            ),
            (
                "string_index",
                pd.DataFrame([[1, 2], [3, 4]], columns=["a", "b"], index=["x", "y"]),
                False,
            ),
            (
                "int64index",
                pd.DataFrame([[1, 2], [3, 4]], columns=["a", "b"], index=[0, 1]),
                False,
            ),
            (
                "multiindex",
                pd.DataFrame(
                    [[1, 2], [3, 4]],
                    columns=["a", "b"],
                    index=pd.MultiIndex.from_product([[0, 1], ["x", "y"]])[:2],
                ),
                False,
            ),
        ]
    )
    def test_has_range_index(
        self, _name: str, df: pd.DataFrame, expected: bool
    ) -> None:
        """Test `has_range_index` correctly identifies RangeIndex vs others."""
        assert dataframe_util.has_range_index(df) is expected


@pytest.mark.parametrize(
    ("iterable", "max_iterations", "expected"),
    [
        ([1, 2, 3], None, [1, 2, 3]),
        (range(5), None, [0, 1, 2, 3, 4]),
        (range(10), 3, [0, 1, 2]),
    ],
    ids=["list_full", "range_full", "range_capped"],
)
def test_iterable_to_list(
    iterable: Any, max_iterations: int | None, expected: list[Any]
) -> None:
    """_iterable_to_list copies iterables and honors ``max_iterations`` when set."""
    kwargs = {} if max_iterations is None else {"max_iterations": max_iterations}
    assert dataframe_util._iterable_to_list(iterable, **kwargs) == expected


def test_convert_numpy_zero_dimensional_array_to_empty_dataframe() -> None:
    """A 0-D numpy array is converted to an empty DataFrame (not a 1x1 frame)."""
    arr = np.array(42)
    assert arr.shape == ()
    out = dataframe_util.convert_anything_to_pandas_df(arr)
    assert isinstance(out, pd.DataFrame)
    assert out.empty


@pytest.mark.parametrize(
    ("factory", "read_values"),
    [
        (lambda: pd.Series([1, 2, 3]), list),
        (lambda: pd.Index([1, 2, 3]), list),
        (lambda: pd.array([1, 2, 3], dtype="Int64"), list),
        (lambda: np.array([1, 2, 3]), lambda a: a.tolist()),
        (lambda: np.array([[1, 2], [3, 4], [5, 6]]), lambda a: a.tolist()),
        (lambda: pa.array([1, 2, 3]), lambda a: a.to_pylist()),
        (
            lambda: {0: pd.Series([1, 2, 3], dtype="Int64")},
            lambda d: list(d[0]),
        ),
    ],
    ids=[
        "series",
        "index",
        "extension_array",
        "ndarray_1d",
        "ndarray_2d",
        "pyarrow_array",
        "dict_of_unnamed_extension_series",
    ],
)
def test_convert_anything_to_pandas_df_ensure_copy_does_not_share_data(
    factory: Callable[[], Any], read_values: Callable[[Any], Any]
) -> None:
    """With ``ensure_copy=True``, the result is writable and independent of the
    input data."""
    original = factory()
    before = read_values(original)

    df = dataframe_util.convert_anything_to_pandas_df(original, ensure_copy=True)
    # Mirror the cell write st.data_editor uses to apply edits.
    df.iat[0, 0] = 99

    assert read_values(original) == before


def test_convert_series_to_pandas_df_ensure_copy_does_not_share_index() -> None:
    """With ``ensure_copy=True``, renaming the result's index does not rename the
    input Series' index."""
    series = pd.Series([1, 2, 3])

    df = dataframe_util.convert_anything_to_pandas_df(series, ensure_copy=True)
    df.index.name = "renamed"

    assert series.index.name is None


def test_determine_arrow_column_fix_geometry_str_dtype() -> None:
    """Treat columns whose string dtype is 'geometry' as needing string conversion."""
    # Mimic a GeoPandas-style dtype without pulling in optional geospatial deps.

    class _GeomDtype:
        kind = "i"

        def __str__(self) -> str:
            return "geometry"

    class _Column:
        dtype = _GeomDtype()

    assert dataframe_util.determine_arrow_column_fix(_Column()) == "string"  # type: ignore[arg-type]


def test_fix_arrow_incompatible_column_types_stringifies_mixed_index_only() -> None:
    """When columns are Arrow-safe, a mixed index is still cast to string."""
    df = pd.DataFrame({"ints": [1, 2, 3]}, index=[1.0, "x", 2])
    fixed = dataframe_util.fix_arrow_incompatible_column_types(df)
    assert infer_dtype(fixed.index) == "string"


def test_convert_dict_fallback_failure_raises_dataframe_conversion_error() -> None:
    """If both the default and key-value dict conversions fail, raise a clear error."""
    bad: dict[int, list[int]] = {0: [1], 1: [2, 3]}
    with (
        pytest.raises(
            StreamlitDataframeConversionError, match="Unable to convert object"
        ),
        patch.object(
            dataframe_util,
            "_dict_to_pandas_df",
            side_effect=ValueError("forced failure"),
        ),
    ):
        dataframe_util.convert_anything_to_pandas_df(bad)


def test_convert_anything_custom_streamlit_mapping_uses_to_dict() -> None:
    """Objects that look like Streamlit CustomDict are converted via ``to_dict``."""

    class _StreamlitLikeMapping(Mapping[str, int]):
        def __init__(self, data: dict[str, int]) -> None:
            self._data = data

        def __getitem__(self, key: str) -> int:
            return self._data[key]

        def __iter__(self) -> Iterator[str]:
            return iter(self._data)

        def __len__(self) -> int:
            return len(self._data)

        def to_dict(self) -> dict[str, int]:
            return dict(self._data)

    _StreamlitLikeMapping.__module__ = "streamlit.runtime.state.test"

    m = _StreamlitLikeMapping({"a": 1, "b": 2})
    assert dataframe_util.is_custom_dict(m) is True
    df = dataframe_util.convert_anything_to_pandas_df(m)
    expected = pd.DataFrame({"value": [1, 2]}, index=["a", "b"])
    pd.testing.assert_frame_equal(df.sort_index(), expected.sort_index())


def test_convert_sequence_pydantic_path_attribute_error_falls_through() -> None:
    """AttributeError from ``dump_pydantic_sequence`` falls back to generic conversion."""
    data = [object(), object()]
    with (
        patch.object(
            dataframe_util, "is_sequence_of_pydantic_models", return_value=True
        ),
        patch.object(
            dataframe_util,
            "dump_pydantic_sequence",
            side_effect=AttributeError("forced"),
        ),
    ):
        df = dataframe_util.convert_anything_to_pandas_df(data)
    assert len(df) == 2


@pytest.mark.parametrize(
    ("module_name", "expected"),
    [
        # DuckDB 2.0
        ("duckdb._relation", True),
        # DuckDB 1.x
        ("_duckdb", True),
        # Older DuckDB releases
        ("duckdb.duckdb", True),
        # A similarly named type from another module is not a relation.
        ("duckdb", False),
    ],
)
def test_is_duckdb_relation_accepts_known_type_paths(
    module_name: str, expected: bool
) -> None:
    """Recognize DuckDB relations from the current and older module paths."""

    class DuckDBPyRelation:
        pass

    DuckDBPyRelation.__module__ = module_name
    DuckDBPyRelation.__qualname__ = "DuckDBPyRelation"

    assert dataframe_util.is_duckdb_relation(DuckDBPyRelation()) is expected


def test_convert_duckdb_relation_row_cap_triggers_caption() -> None:
    """DuckDB relations respect max_unevaluated_rows and may show an info caption."""

    class _FakeRelation:
        def __init__(self) -> None:
            self._lim = 0

        def limit(self, n: int) -> _FakeRelation:
            self._lim = n
            return self

        def df(self) -> pd.DataFrame:
            return pd.DataFrame({"x": list(range(self._lim))})

    rel = _FakeRelation()
    with (
        patch.object(dataframe_util, "is_duckdb_relation", lambda o: o is rel),
        patch.object(dataframe_util, "_show_data_information") as mock_info,
    ):
        out = dataframe_util.convert_anything_to_pandas_df(rel, max_unevaluated_rows=4)
    assert len(out) == 4
    mock_info.assert_called_once()


def test_convert_dbapi_cursor_row_cap_triggers_caption() -> None:
    """DB-API cursors that return a full fetchmany batch may show a row-limit caption."""
    with closing(sqlite3.connect("file::memory:", uri=True)) as con:
        cur = con.cursor()
        cur.execute("CREATE TABLE t(x INTEGER)")
        cur.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(6)])
        con.commit()
        db_cursor = cur.execute("SELECT * FROM t")
        with patch.object(dataframe_util, "_show_data_information") as mock_info:
            out = dataframe_util.convert_anything_to_pandas_df(
                db_cursor, max_unevaluated_rows=3
            )
        assert len(out) == 3
        mock_info.assert_called_once()


@pytest.mark.parametrize(
    "fmt",
    [
        dataframe_util.DataFormat.PYARROW_ARRAY,
        dataframe_util.DataFormat.PANDAS_SERIES,
        dataframe_util.DataFormat.LIST_OF_VALUES,
    ],
    ids=["pyarrow_array", "pandas_series", "list_of_values"],
)
def test_convert_pandas_df_to_data_format_requires_single_column_for_series_like_outputs(
    fmt: dataframe_util.DataFormat,
) -> None:
    """Series-like targets reject multi-column frames."""
    df = pd.DataFrame({"a": [1], "b": [2]})
    with pytest.raises(StreamlitDataframeConversionError, match="single column"):
        dataframe_util.convert_pandas_df_to_data_format(df, fmt)


@pytest.mark.require_integration
def test_determine_data_format_polars_types() -> None:
    """determine_data_format recognizes Polars DataFrame, Series, and LazyFrame."""
    import polars as pl

    df = pl.DataFrame({"a": [1, 2]})
    cases: tuple[tuple[Any, dataframe_util.DataFormat], ...] = (
        (df, dataframe_util.DataFormat.POLARS_DATAFRAME),
        (pl.Series("b", [3, 4]), dataframe_util.DataFormat.POLARS_SERIES),
        (df.lazy(), dataframe_util.DataFormat.POLARS_LAZYFRAME),
    )
    for obj, expected in cases:
        assert dataframe_util.determine_data_format(obj) is expected


@pytest.mark.require_integration
def test_convert_polars_with_ensure_copy_and_lazyframe_limit_message() -> None:
    """Polars inputs honor ensure_copy; lazy frames respect row limits and may warn."""
    import polars as pl

    pdf = pl.DataFrame({"a": [1, 2, 3]})
    out1 = dataframe_util.convert_anything_to_pandas_df(pdf, ensure_copy=True)
    assert isinstance(out1, pd.DataFrame)
    assert list(out1["a"]) == [1, 2, 3]

    ser = pl.Series("s", [10, 20])
    out2 = dataframe_util.convert_anything_to_pandas_df(ser, ensure_copy=True)
    assert isinstance(out2, pd.DataFrame)
    assert out2.shape == (2, 1)
    # The copy is writable and independent of the Polars buffer.
    out2.iat[0, 0] = 99
    assert ser.to_list() == [10, 20]

    lf = pl.LazyFrame({"x": range(50)})
    with patch.object(dataframe_util, "_show_data_information") as mock_info:
        out3 = dataframe_util.convert_anything_to_pandas_df(lf, max_unevaluated_rows=5)
    assert len(out3) == 5
    mock_info.assert_called_once()


@pytest.mark.require_integration
def test_convert_pandas_df_to_polars_and_xarray_formats() -> None:
    """convert_pandas_df_to_data_format can emit Polars and xarray objects."""
    import polars as pl
    import xarray as xr

    pdf = pd.DataFrame({"c": [1.0, 2.0]})
    pl_df = dataframe_util.convert_pandas_df_to_data_format(
        pdf, dataframe_util.DataFormat.POLARS_DATAFRAME
    )
    assert isinstance(pl_df, pl.DataFrame)

    pl_ser = dataframe_util.convert_pandas_df_to_data_format(
        pdf, dataframe_util.DataFormat.POLARS_SERIES
    )
    assert isinstance(pl_ser, pl.Series)

    ds = dataframe_util.convert_pandas_df_to_data_format(
        pdf, dataframe_util.DataFormat.XARRAY_DATASET
    )
    assert isinstance(ds, xr.Dataset)

    da = dataframe_util.convert_pandas_df_to_data_format(
        pdf, dataframe_util.DataFormat.XARRAY_DATA_ARRAY
    )
    assert isinstance(da, xr.DataArray)


@pytest.mark.require_integration
def test_direct_polars_to_arrow_bytes_dataframe() -> None:
    """Direct Polars DataFrame to Arrow IPC produces valid bytes with correct schema."""
    import polars as pl

    df = pl.DataFrame(
        {
            "int_col": [1, 2, 3],
            "str_col": ["hello", "world", "test"],
            "float_col": [1.5, 2.5, 3.5],
        }
    )

    result = dataframe_util.convert_anything_to_arrow_bytes(df)
    assert isinstance(result, bytes)

    reader = pa.RecordBatchStreamReader(result)
    table = reader.read_all()
    assert table.num_rows == 3
    assert table.num_columns == 3
    assert table.column_names == ["int_col", "str_col", "float_col"]
    # Polars uses large_string by default
    assert table.schema.field("str_col").type == pa.large_string()


@pytest.mark.require_integration
def test_direct_polars_to_arrow_bytes_series() -> None:
    """Direct Polars Series to Arrow IPC produces valid single-column bytes."""
    import polars as pl

    series = pl.Series("values", ["a", "b", "c"])

    result = dataframe_util.convert_anything_to_arrow_bytes(series)
    assert isinstance(result, bytes)

    reader = pa.RecordBatchStreamReader(result)
    table = reader.read_all()
    assert table.num_rows == 3
    assert table.num_columns == 1
    assert "values" in table.column_names


@pytest.mark.require_integration
def test_direct_polars_to_arrow_bytes_lazyframe_with_limit() -> None:
    """Direct Polars LazyFrame to Arrow IPC respects row limits and shows warning."""
    import polars as pl

    lf = pl.LazyFrame({"x": range(100)})

    with patch.object(dataframe_util, "_show_data_information") as mock_info:
        result = dataframe_util.convert_anything_to_arrow_bytes(
            lf, max_unevaluated_rows=50
        )
        mock_info.assert_called_once()

    reader = pa.RecordBatchStreamReader(result)
    table = reader.read_all()
    assert table.num_rows == 50


@pytest.mark.require_integration
def test_direct_polars_to_arrow_bytes_various_types() -> None:
    """Direct Polars conversion handles various data types correctly."""
    from datetime import date, datetime

    import polars as pl

    df = pl.DataFrame(
        {
            "int8": pl.Series([1, 2, 3], dtype=pl.Int8),
            "int64": pl.Series([10, 20, 30], dtype=pl.Int64),
            "float64": pl.Series([1.1, 2.2, 3.3], dtype=pl.Float64),
            "bool": pl.Series([True, False, True], dtype=pl.Boolean),
            "date": pl.Series([date(2020, 1, 1), date(2020, 1, 2), date(2020, 1, 3)]),
            "datetime": pl.Series(
                [datetime(2020, 1, 1, 12, 0), datetime(2020, 1, 2, 12, 0), None]
            ),
            "string": pl.Series(["a", "b", "c"], dtype=pl.Utf8),
            "list": pl.Series([[1, 2], [3, 4], [5, 6]]),
        }
    )

    result = dataframe_util.convert_anything_to_arrow_bytes(df)
    assert isinstance(result, bytes)

    reader = pa.RecordBatchStreamReader(result)
    table = reader.read_all()
    assert table.num_rows == 3
    assert table.num_columns == 8


@pytest.mark.require_integration
def test_direct_polars_to_arrow_bytes_with_nulls() -> None:
    """Direct Polars conversion handles null values correctly."""
    import polars as pl

    df = pl.DataFrame(
        {
            "with_null": [1, None, 3],
            "all_null": [None, None, None],
            "str_null": ["a", None, "c"],
        }
    )

    result = dataframe_util.convert_anything_to_arrow_bytes(df)
    assert isinstance(result, bytes)

    reader = pa.RecordBatchStreamReader(result)
    table = reader.read_all()
    assert table.num_rows == 3
    assert table.column("with_null").null_count == 1
    assert table.column("all_null").null_count == 3
    assert table.column("str_null").null_count == 1


@pytest.mark.require_integration
def test_direct_polars_to_arrow_bytes_downcasts_large_list() -> None:
    """Direct Polars path downcasts large_list to list for Arrow JS compatibility."""
    import polars as pl

    df = pl.DataFrame(
        {"list_col": [[1, 2], [3, 4, 5], [6]], "str_col": ["a", "b", "c"]}
    )

    result = dataframe_util.convert_anything_to_arrow_bytes(df)
    assert isinstance(result, bytes)

    reader = pa.RecordBatchStreamReader(result)
    table = reader.read_all()
    assert table.num_rows == 3

    # large_list should be downcast to list (Arrow JS doesn't support large_list)
    list_field = table.schema.field("list_col")
    assert pa.types.is_list(list_field.type), f"Expected list, got {list_field.type}"
    assert not pa.types.is_large_list(list_field.type)

    # large_string should be preserved (Arrow JS supports it)
    str_field = table.schema.field("str_col")
    assert pa.types.is_large_string(str_field.type)


@pytest.mark.require_integration
def test_direct_polars_to_arrow_bytes_empty_dataframe() -> None:
    """Direct Polars path handles empty DataFrames correctly."""
    import polars as pl

    df = pl.DataFrame({"col": []}).cast({"col": pl.Int64})

    result = dataframe_util.convert_anything_to_arrow_bytes(df)
    assert isinstance(result, bytes)

    reader = pa.RecordBatchStreamReader(result)
    table = reader.read_all()
    assert table.num_rows == 0
    assert table.num_columns == 1


@pytest.mark.require_integration
def test_direct_polars_to_arrow_bytes_lazyframe_no_warning_when_within_limit() -> None:
    """LazyFrame with fewer rows than limit should not show warning."""
    import polars as pl

    lf = pl.LazyFrame({"x": range(30)})

    with patch.object(dataframe_util, "_show_data_information") as mock_info:
        result = dataframe_util.convert_anything_to_arrow_bytes(
            lf, max_unevaluated_rows=50
        )
        mock_info.assert_not_called()

    reader = pa.RecordBatchStreamReader(result)
    table = reader.read_all()
    assert table.num_rows == 30


@pytest.mark.require_integration
def test_direct_polars_to_arrow_bytes_lazyframe_exact_row_count_no_warning() -> None:
    """LazyFrame with exactly max_unevaluated_rows should not show false positive warning."""
    import polars as pl

    lf = pl.LazyFrame({"x": range(50)})

    with patch.object(dataframe_util, "_show_data_information") as mock_info:
        result = dataframe_util.convert_anything_to_arrow_bytes(
            lf, max_unevaluated_rows=50
        )
        # No warning because the LazyFrame has exactly 50 rows, not more
        mock_info.assert_not_called()

    reader = pa.RecordBatchStreamReader(result)
    table = reader.read_all()
    assert table.num_rows == 50


@pytest.mark.require_integration
@pytest.mark.parametrize(
    ("num_rows", "expected_rows", "shows_caption"),
    [(51, 50, True), (50, 50, False), (30, 30, False)],
    ids=["over_limit", "at_limit", "under_limit"],
)
def test_collect_polars_lazyframe(
    num_rows: int, expected_rows: int, shows_caption: bool
) -> None:
    """A LazyFrame is collected up to the limit, with a caption only if truncated."""
    import polars as pl

    lf = pl.LazyFrame({"x": range(num_rows)})

    with patch.object(dataframe_util, "_show_data_information") as mock_info:
        collected = dataframe_util.collect_polars_lazyframe(lf, max_unevaluated_rows=50)

    assert isinstance(collected, pl.DataFrame)
    assert collected["x"].to_list() == list(range(expected_rows))
    assert mock_info.called is shows_caption


@pytest.mark.require_integration
def test_direct_polars_lazyframe_fallback_does_not_collect_twice() -> None:
    """The pandas fallback reuses the collected LazyFrame and its single caption."""
    import polars as pl

    lf = pl.LazyFrame({"x": range(100)})

    with (
        patch.object(
            dataframe_util,
            "_convert_polars_to_arrow_bytes",
            side_effect=RuntimeError("boom"),
        ),
        patch.object(dataframe_util, "_show_data_information") as mock_info,
    ):
        result = dataframe_util.convert_anything_to_arrow_bytes(
            lf, max_unevaluated_rows=50
        )

    mock_info.assert_called_once()
    assert pa.RecordBatchStreamReader(result).read_all().num_rows == 50


@pytest.mark.require_integration
def test_direct_polars_to_arrow_bytes_fallback_on_error() -> None:
    """Polars fast path falls back to Pandas path when conversion fails."""
    import polars as pl

    df = pl.DataFrame({"x": [1, 2, 3]})

    with patch.object(
        dataframe_util,
        "_convert_polars_to_arrow_bytes",
        side_effect=RuntimeError("boom"),
    ):
        # Should still succeed via the Pandas fallback path
        result = dataframe_util.convert_anything_to_arrow_bytes(df)

    assert isinstance(result, bytes)
    reader = pa.RecordBatchStreamReader(result)
    table = reader.read_all()
    assert table.num_rows == 3


@pytest.mark.parametrize(
    ("input_type", "expected"),
    [
        (pa.int32(), pa.int32()),
        (pa.large_string(), pa.string()),
        (pa.large_binary(), pa.binary()),
        (pa.large_list(pa.large_string()), pa.list_(pa.string())),
    ],
    ids=["int32", "large_string", "large_binary", "nested_large_list"],
)
def test_downcast_large_type(input_type: pa.DataType, expected: pa.DataType) -> None:
    """``_downcast_large_type`` maps large types to their regular counterparts."""
    assert dataframe_util._downcast_large_type(input_type) == expected


def test_downcast_large_arrow_types_no_op_when_no_large_types() -> None:
    """A table without large types is returned unchanged (same instance)."""
    table = pa.table({"a": pa.array([1, 2, 3], type=pa.int32())})
    assert dataframe_util._downcast_large_arrow_types(table) is table


def test_downcast_large_arrow_types_casts_large_columns() -> None:
    """Tables with large_string columns are cast to plain string and keep their values."""
    table = pa.table({"text": pa.array(["a", "b", "c"], type=pa.large_string())})
    result = dataframe_util._downcast_large_arrow_types(table)
    assert result.schema.field("text").type == pa.string()
    assert result.column("text").to_pylist() == ["a", "b", "c"]


def _read_pandas_metadata_as_strict_json(arrow_bytes: bytes) -> Any:
    """Parse the pandas schema metadata, rejecting tokens that JSON.parse rejects."""

    def reject_constant(token: str) -> None:
        raise ValueError(f"Invalid JSON token: {token}")

    metadata = pa.ipc.open_stream(arrow_bytes).schema.metadata[b"pandas"]
    return json.loads(metadata, parse_constant=reject_constant)


def _df_with_nan_column_label() -> pd.DataFrame:
    # A pivot over a key column with missing values produces a NaN column label.
    return pd.pivot_table(
        pd.DataFrame({"key": ["x", np.nan], "row": ["p", "q"], "value": [1.0, 2.0]}),
        index="row",
        columns="key",
        values="value",
        dropna=False,
    )


def _df_with_nan_columns_name() -> pd.DataFrame:
    df = pd.DataFrame({"a": [1]})
    df.columns.name = np.nan
    return df


def _df_with_nan_range_index_name() -> pd.DataFrame:
    df = pd.DataFrame({"a": [1]})
    df.index.name = np.nan
    return df


def _df_with_non_finite_attrs() -> pd.DataFrame:
    df = pd.DataFrame({"a": [1]})
    df.attrs = {"nan": np.nan, "inf": np.inf, "neg_inf": -np.inf}
    return df


@pytest.mark.parametrize(
    "make_df",
    [
        _df_with_nan_column_label,
        _df_with_nan_columns_name,
        _df_with_nan_range_index_name,
        _df_with_non_finite_attrs,
    ],
)
def test_convert_pandas_df_to_arrow_bytes_writes_valid_json_pandas_metadata(
    make_df: Callable[[], pd.DataFrame],
) -> None:
    """The pandas metadata stays valid JSON when it holds non-finite floats."""
    arrow_bytes = dataframe_util.convert_pandas_df_to_arrow_bytes(make_df())
    _read_pandas_metadata_as_strict_json(arrow_bytes)


def test_convert_pandas_df_to_arrow_bytes_keeps_nan_text_in_pandas_metadata() -> None:
    """Strings that spell NaN or Infinity are not replaced."""
    df = pd.DataFrame({"NaN": [1.0], "-Infinity": [np.nan]})
    # The NaN axis name puts a bare NaN token in the metadata on all supported
    # pyarrow versions, so the metadata is rewritten.
    df.columns.name = np.nan
    arrow_bytes = dataframe_util.convert_pandas_df_to_arrow_bytes(df)
    metadata = _read_pandas_metadata_as_strict_json(arrow_bytes)
    assert [column["name"] for column in metadata["columns"]] == ["NaN", "-Infinity"]
    assert metadata["column_indexes"][0]["name"] is None


@pytest.mark.skipif(
    dataframe_util.is_pyarrow_version_less_than("19.0.0"),
    reason="pyarrow < 19 writes a NaN column label as the string 'nan'.",
)
def test_nan_column_label_reads_back_as_missing_label() -> None:
    """A NaN column label reads back from the Arrow bytes as a missing label.

    With a string-dtype column index (pandas 3), the label comes back as NaN.
    With an object-dtype column index (pandas 2), pyarrow takes the label from
    the metadata, where it is null, so it comes back as None.
    """
    arrow_bytes = dataframe_util.convert_pandas_df_to_arrow_bytes(
        _df_with_nan_column_label()
    )
    labels = list(dataframe_util.convert_arrow_bytes_to_pandas_df(arrow_bytes).columns)
    assert labels[0] == "x"
    assert pd.isna(labels[1])


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        (pa.schema([pa.field("col", pa.large_list(pa.int32()))]), True),
        (
            pa.schema([pa.field("a", pa.int64()), pa.field("b", pa.string())]),
            False,
        ),
    ],
    ids=["with_large_list", "plain_schema"],
)
def test_has_large_list_type(schema: pa.Schema, expected: bool) -> None:
    """``_has_large_list_type`` detects LargeListType anywhere in the schema."""
    assert dataframe_util._has_large_list_type(schema) is expected


def test_downcast_large_list_schema_replaces_large_list() -> None:
    """LargeList fields become regular list fields with downcast value types."""
    schema = pa.schema([pa.field("nums", pa.large_list(pa.int32()))])
    result = dataframe_util._downcast_large_list_schema(schema)
    assert result.field("nums").type == pa.list_(pa.int32())


@pytest.mark.parametrize(
    ("input_type", "expected", "values"),
    [
        (
            pa.list_(pa.large_list(pa.int64())),
            pa.list_(pa.list_(pa.int64())),
            [[[1, 2], None], None, [[3]]],
        ),
        (
            pa.large_list(pa.list_(pa.large_list(pa.int64()))),
            pa.list_(pa.list_(pa.list_(pa.int64()))),
            [[[[1, 2], None]], None, [[[3]]]],
        ),
    ],
    ids=["list_of_large_list", "large_list_list_large_list"],
)
def test_convert_arrow_table_to_arrow_bytes_downcasts_nested_large_list(
    input_type: pa.DataType, expected: pa.DataType, values: list[Any]
) -> None:
    """A large_list nested inside a regular list is downcast and keeps its values."""
    table = pa.table({"nested": pa.array(values, type=input_type)})

    result_bytes = dataframe_util.convert_arrow_table_to_arrow_bytes(table)
    result_table = pa.ipc.open_stream(result_bytes).read_all()

    assert result_table.schema.field("nested").type == expected
    assert result_table.column("nested").to_pylist() == values


def test_pandas_df_to_series_raises_on_multi_column() -> None:
    """``_pandas_df_to_series`` raises StreamlitDataframeConversionError on multi-column inputs."""
    df = pd.DataFrame({"a": [1], "b": [2]})
    with pytest.raises(StreamlitDataframeConversionError, match="single column"):
        dataframe_util._pandas_df_to_series(df)


def test_pandas_df_to_series_returns_first_column() -> None:
    """``_pandas_df_to_series`` returns the single column as a Series."""
    df = pd.DataFrame({"a": [1, 2, 3]})
    assert list(dataframe_util._pandas_df_to_series(df)) == [1, 2, 3]


def test_unify_missing_values_replaces_nan_with_none() -> None:
    """``_unify_missing_values`` replaces NaN with None and preserves other values."""
    # Use an object-dtype column so the None replacement is stable across all
    # supported pandas versions. For pure-float columns, pandas < 3.0 coerces
    # None back to NaN via infer_objects(), which is the documented behavior.
    df = pd.DataFrame({"a": ["x", np.nan, "y"]})
    result = dataframe_util._unify_missing_values(df)
    assert result["a"].tolist() == ["x", None, "y"]


class _FakePolarsDataFrame:
    """Stand-in for a Polars DataFrame used to exercise conversion branches."""

    def __init__(self, df: pd.DataFrame, *, fail_arrow: bool = False) -> None:
        self._df = df
        self._fail_arrow = fail_arrow
        self.height = len(df)

    def clone(self) -> _FakePolarsDataFrame:
        return _FakePolarsDataFrame(self._df.copy(), fail_arrow=self._fail_arrow)

    def head(self, n: int) -> _FakePolarsDataFrame:
        return _FakePolarsDataFrame(self._df.head(n), fail_arrow=self._fail_arrow)

    def to_pandas(self) -> pd.DataFrame:
        return self._df.copy()

    def to_arrow(self) -> pa.Table:
        if self._fail_arrow:
            raise RuntimeError("arrow conversion failed")
        return pa.Table.from_pandas(self._df)


class _FakePolarsSeries:
    """Stand-in for a Polars Series (pandas conversion uses ``to_pandas``)."""

    def __init__(self, values: list[int], *, fail_arrow: bool = False) -> None:
        self._values = values
        self._fail_arrow = fail_arrow

    def to_pandas(self) -> pd.Series:
        return pd.Series(self._values, name="s")

    def to_frame(self) -> _FakePolarsDataFrame:
        return _FakePolarsDataFrame(
            pd.DataFrame({"s": self._values}), fail_arrow=self._fail_arrow
        )


class _FakePolarsLazyFrame:
    """Stand-in for a Polars LazyFrame: only ``limit`` / ``collect`` exist."""

    def __init__(self, n: int, *, fail_arrow: bool = False) -> None:
        self._n = n
        self._fail_arrow = fail_arrow

    def limit(self, n: int) -> _FakePolarsLazyFrame:
        return _FakePolarsLazyFrame(min(self._n, n), fail_arrow=self._fail_arrow)

    def collect(self) -> _FakePolarsDataFrame:
        return _FakePolarsDataFrame(
            pd.DataFrame({"a": list(range(self._n))}), fail_arrow=self._fail_arrow
        )


class _FakeXarrayDataset:
    """Stand-in for an xarray Dataset used to exercise pandas conversion."""

    def copy(self, deep: bool = True) -> _FakeXarrayDataset:
        return _FakeXarrayDataset()

    def to_dataframe(self) -> pd.DataFrame:
        return pd.DataFrame({"a": [1, 2]})


class _FakeXarrayDataArray:
    """Stand-in for an xarray DataArray used to exercise pandas conversion."""

    def copy(self, deep: bool = True) -> _FakeXarrayDataArray:
        return _FakeXarrayDataArray()

    def to_series(self) -> pd.Series:
        return pd.Series([1, 2], name="a")


@contextmanager
def _as_polars(
    *, dataframe: bool = False, series: bool = False, lazyframe: bool = False
) -> Generator[None, None, None]:
    """Treat objects as the given Polars type for conversion helpers."""
    with (
        patch.object(dataframe_util, "is_polars_dataframe", return_value=dataframe),
        patch.object(dataframe_util, "is_polars_series", return_value=series),
        patch.object(dataframe_util, "is_polars_lazyframe", return_value=lazyframe),
    ):
        yield


def test_convert_polars_dataframe_to_pandas_with_ensure_copy() -> None:
    """Polars DataFrame conversion clones when ``ensure_copy`` is True."""
    fake = _FakePolarsDataFrame(pd.DataFrame({"a": [1, 2, 3]}))
    with (
        patch.object(fake, "clone", wraps=fake.clone) as mock_clone,
        _as_polars(dataframe=True),
    ):
        out = dataframe_util.convert_anything_to_pandas_df(fake, ensure_copy=True)
    mock_clone.assert_called_once()
    assert list(out["a"]) == [1, 2, 3]


def test_convert_polars_series_to_pandas() -> None:
    """Polars Series conversion yields a one-column pandas DataFrame."""
    fake = _FakePolarsSeries([10, 20])
    with _as_polars(series=True):
        out = dataframe_util.convert_anything_to_pandas_df(fake, ensure_copy=True)
    assert out.shape[1] == 1
    assert list(out.iloc[:, 0]) == [10, 20]


def test_convert_polars_lazyframe_to_pandas_shows_truncation_message() -> None:
    """LazyFrame conversion caps rows and surfaces a truncation caption."""
    fake = _FakePolarsLazyFrame(n=8)
    with (
        _as_polars(lazyframe=True),
        patch.object(dataframe_util, "_show_data_information") as mock_info,
    ):
        out = dataframe_util.convert_anything_to_pandas_df(fake, max_unevaluated_rows=5)
    assert len(out) == 5
    mock_info.assert_called_once()


@pytest.mark.parametrize(
    ("factory", "is_dataset"),
    [
        (_FakeXarrayDataset, True),
        (_FakeXarrayDataArray, False),
    ],
    ids=["dataset", "data_array"],
)
def test_convert_xarray_to_pandas(
    factory: type[_FakeXarrayDataset | _FakeXarrayDataArray], is_dataset: bool
) -> None:
    """xarray Dataset and DataArray conversion honor ``ensure_copy``."""
    obj: _FakeXarrayDataset | _FakeXarrayDataArray = factory()
    with (
        patch.object(obj, "copy", wraps=obj.copy) as mock_copy,
        patch.object(dataframe_util, "is_xarray_dataset", return_value=is_dataset),
        patch.object(
            dataframe_util, "is_xarray_data_array", return_value=not is_dataset
        ),
    ):
        out = dataframe_util.convert_anything_to_pandas_df(obj, ensure_copy=True)
    mock_copy.assert_called_once_with(deep=True)
    assert list(out.iloc[:, 0]) == [1, 2]


@pytest.mark.parametrize(
    ("checker", "expected"),
    [
        ("is_polars_series", dataframe_util.DataFormat.POLARS_SERIES),
        ("is_polars_dataframe", dataframe_util.DataFormat.POLARS_DATAFRAME),
        ("is_polars_lazyframe", dataframe_util.DataFormat.POLARS_LAZYFRAME),
        ("is_xarray_dataset", dataframe_util.DataFormat.XARRAY_DATASET),
        ("is_xarray_data_array", dataframe_util.DataFormat.XARRAY_DATA_ARRAY),
        ("is_duckdb_relation", dataframe_util.DataFormat.DUCKDB_RELATION),
    ],
    ids=[
        "polars_series",
        "polars_dataframe",
        "polars_lazyframe",
        "xarray_dataset",
        "xarray_data_array",
        "duckdb_relation",
    ],
)
def test_determine_data_format_optional_dataframe_types(
    checker: str, expected: dataframe_util.DataFormat
) -> None:
    """``determine_data_format`` recognizes optional dataframe-like types."""
    with patch.object(dataframe_util, checker, return_value=True):
        assert dataframe_util.determine_data_format(object()) is expected


def test_convert_anything_to_arrow_bytes_uses_polars_fast_path() -> None:
    """Polars DataFrame Arrow conversion uses ``to_arrow`` without pandas."""
    fake = _FakePolarsDataFrame(pd.DataFrame({"a": [1, 2]}))
    with patch.object(dataframe_util, "is_polars_dataframe", return_value=True):
        result = dataframe_util.convert_anything_to_arrow_bytes(fake)
    table = pa.RecordBatchStreamReader(result).read_all()
    assert table.column("a").to_pylist() == [1, 2]


def test_convert_anything_to_arrow_bytes_falls_back_when_polars_arrow_fails() -> None:
    """A failing Polars ``to_arrow`` path falls back to pandas conversion."""
    fake = _FakePolarsDataFrame(pd.DataFrame({"a": [3, 4]}), fail_arrow=True)
    with _as_polars(dataframe=True):
        result = dataframe_util.convert_anything_to_arrow_bytes(fake)
    table = pa.RecordBatchStreamReader(result).read_all()
    assert table.column("a").to_pylist() == [3, 4]


@pytest.mark.parametrize(
    "fail_arrow", [False, True], ids=["fast_path", "pandas_fallback"]
)
def test_convert_anything_to_arrow_bytes_polars_series(fail_arrow: bool) -> None:
    """Polars Series Arrow conversion uses ``to_frame`` then ``to_arrow``, and
    falls back to pandas conversion when ``to_arrow`` fails."""
    series = _FakePolarsSeries([7, 8], fail_arrow=fail_arrow)
    with (
        _as_polars(series=True),
        patch.object(
            _FakePolarsSeries,
            "to_pandas",
            autospec=True,
            wraps=_FakePolarsSeries.to_pandas,
        ) as to_pandas,
    ):
        series_bytes = dataframe_util.convert_anything_to_arrow_bytes(series)
    series_table = pa.RecordBatchStreamReader(series_bytes).read_all()
    assert series_table.column("s").to_pylist() == [7, 8]
    assert to_pandas.called is fail_arrow


def test_convert_anything_to_arrow_bytes_lazyframe_fallback_collects_once() -> None:
    """A failing LazyFrame fast path converts the already collected frame."""
    lazy = _FakePolarsLazyFrame(n=6, fail_arrow=True)
    with (
        patch.object(
            dataframe_util,
            "is_polars_dataframe",
            side_effect=lambda obj: isinstance(obj, _FakePolarsDataFrame),
        ),
        patch.object(dataframe_util, "is_polars_series", return_value=False),
        patch.object(
            dataframe_util, "is_polars_lazyframe", side_effect=lambda obj: obj is lazy
        ),
        patch.object(lazy, "limit", wraps=lazy.limit) as mock_limit,
        patch.object(dataframe_util, "_show_data_information") as mock_info,
    ):
        lazy_bytes = dataframe_util.convert_anything_to_arrow_bytes(
            lazy, max_unevaluated_rows=3
        )
    lazy_table = pa.RecordBatchStreamReader(lazy_bytes).read_all()
    assert lazy_table.column("a").to_pylist() == [0, 1, 2]
    mock_limit.assert_called_once()
    mock_info.assert_called_once()


def test_show_data_information_writes_caption_to_main_container() -> None:
    """Data information is shown as a caption in the main container."""
    with patch(
        "streamlit.delta_generator_singletons.get_dg_singleton_instance"
    ) as mock_get_instance:
        dataframe_util._show_data_information("Showing only 10k rows.")

    mock_get_instance.return_value.main_dg.caption.assert_called_once_with(
        "Showing only 10k rows."
    )


@pytest.mark.parametrize(
    ("pandas_below_3", "expected_dtype"),
    [(True, np.dtype("int64")), (False, np.dtype(object))],
    ids=["pandas_below_3", "pandas_3_or_newer"],
)
def test_unify_missing_values_infers_objects_only_below_pandas_3(
    pandas_below_3: bool, expected_dtype: np.dtype
) -> None:
    """Object columns are narrowed by ``infer_objects`` only for pandas < 3."""
    df = pd.DataFrame({"a": pd.Series([1, 2], dtype=object)})
    with patch.object(
        dataframe_util, "is_pandas_version_less_than", return_value=pandas_below_3
    ):
        result = dataframe_util._unify_missing_values(df)
    assert result["a"].dtype == expected_dtype
    assert result["a"].tolist() == [1, 2]


def test_convert_anything_to_arrow_bytes_truncates_polars_lazyframe() -> None:
    """Polars LazyFrame Arrow conversion collects a truncated DataFrame."""
    lazy = _FakePolarsLazyFrame(n=6)
    with (
        _as_polars(lazyframe=True),
        patch.object(dataframe_util, "_show_data_information") as mock_info,
    ):
        lazy_bytes = dataframe_util.convert_anything_to_arrow_bytes(
            lazy, max_unevaluated_rows=3
        )
    lazy_table = pa.RecordBatchStreamReader(lazy_bytes).read_all()
    assert lazy_table.column("a").to_pylist() == [0, 1, 2]
    mock_info.assert_called_once()


@pytest.mark.parametrize(
    ("data_format", "expected"),
    [
        (dataframe_util.DataFormat.POLARS_DATAFRAME, "polars-df"),
        (dataframe_util.DataFormat.POLARS_SERIES, "polars-series"),
        (dataframe_util.DataFormat.XARRAY_DATASET, "xr-dataset"),
        (dataframe_util.DataFormat.XARRAY_DATA_ARRAY, "xr-array"),
    ],
    ids=["polars_dataframe", "polars_series", "xarray_dataset", "xarray_data_array"],
)
def test_convert_pandas_df_to_polars_and_xarray_formats_with_mocked_backends(
    data_format: dataframe_util.DataFormat, expected: str
) -> None:
    """Optional Polars/xarray output formats import those backends at conversion time."""
    pdf = pd.DataFrame({"c": [1.0, 2.0]})
    fake_pl = MagicMock()
    fake_pl.from_pandas.side_effect = lambda obj: (
        "polars-series" if isinstance(obj, pd.Series) else "polars-df"
    )
    fake_xr = MagicMock()
    fake_xr.Dataset.from_dataframe.return_value = "xr-dataset"
    fake_xr.DataArray.from_series.return_value = "xr-array"
    with patch.dict("sys.modules", {"polars": fake_pl, "xarray": fake_xr}):
        result = dataframe_util.convert_pandas_df_to_data_format(pdf, data_format)
    assert result == expected
    if data_format == dataframe_util.DataFormat.POLARS_DATAFRAME:
        fake_pl.from_pandas.assert_called_once()
        (arg,) = fake_pl.from_pandas.call_args.args
        pd.testing.assert_frame_equal(arg, pdf)
    elif data_format == dataframe_util.DataFormat.POLARS_SERIES:
        fake_pl.from_pandas.assert_called_once()
        (arg,) = fake_pl.from_pandas.call_args.args
        assert isinstance(arg, pd.Series)
        pd.testing.assert_series_equal(arg, pdf.iloc[:, 0])
    elif data_format == dataframe_util.DataFormat.XARRAY_DATASET:
        fake_xr.Dataset.from_dataframe.assert_called_once_with(pdf)
    else:
        fake_xr.DataArray.from_series.assert_called_once()
        (arg,) = fake_xr.DataArray.from_series.call_args.args
        assert isinstance(arg, pd.Series)
        pd.testing.assert_series_equal(arg, pdf.iloc[:, 0])
