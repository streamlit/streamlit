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

import copy
import datetime as dt
import inspect
import json
import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Literal,
    TypeAlias,
    TypeVar,
    Union,
    cast,
    overload,
)

from streamlit import dataframe_util
from streamlit import logger as _logger
from streamlit.deprecation_util import (
    make_deprecated_name_warning,
    show_deprecation_warning,
)
from streamlit.elements.lib import agent_data, agent_spec
from streamlit.elements.lib.column_config_utils import (
    INDEX_IDENTIFIER,
    ColumnConfigMapping,
    ColumnConfigMappingInput,
    ColumnDataKind,
    DataframeSchema,
    apply_data_specific_configs,
    described_column_config,
    described_hide_index,
    determine_dataframe_schema,
    extract_button_column_configs,
    is_editable_column_type,
    is_type_compatible,
    marshall_column_config,
    process_config_mapping,
    register_button_column_widgets,
    update_column_config,
)
from streamlit.elements.lib.form_utils import current_form_id, is_in_form
from streamlit.elements.lib.layout_utils import (
    Height,
    LayoutConfig,
    Width,
    validate_height,
    validate_width,
)
from streamlit.elements.lib.pandas_styler_utils import marshall_styler
from streamlit.elements.lib.policies import check_widget_policies
from streamlit.elements.lib.utils import (
    Key,
    compute_and_register_element_id,
    normalize_alt,
    to_key,
)
from streamlit.error_util import handle_user_script_exception
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitDataframeConversionError,
    StreamlitIncompatibleParametersError,
    StreamlitInvalidLayoutContextError,
    StreamlitInvalidParameterTypeError,
    StreamlitMissingRequiredParameterError,
)
from streamlit.proto.Dataframe_pb2 import Dataframe as DataframeProto
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx
from streamlit.runtime.state import (
    OnChangeMode,
    WidgetArgs,
    WidgetCallback,
    WidgetKwargs,
    register_widget,
    validate_on_change_mode,
)
from streamlit.type_util import is_list_like, is_type
from streamlit.util import ReadOnlyAttributeDictionary, calc_hash, create_fast_hasher

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    import numpy as np
    import pandas as pd
    import pyarrow as pa
    from pandas.io.formats.style import Styler

    from streamlit.delta_generator import DeltaGenerator

_LOGGER: Final = _logger.get_logger(__name__)

_ARROW_INTEGER_TYPES: Final[frozenset[str]] = frozenset(
    {"int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64"}
)
_ARROW_FLOAT_TYPES: Final[frozenset[str]] = frozenset({"halffloat", "float", "double"})

T = TypeVar("T")

# Dataframe-like inputs return the same type. List, dict, and set inputs use
# dedicated overloads that preserve inner type parameters but return the plain
# builtin, matching the runtime conversion (a dict subclass in returns a plain
# dict out). The bound's tuple[Any] matches only 1-tuples, so longer tuples hit
# the data: Any overload and return pd.DataFrame.
EditableData = TypeVar(
    "EditableData",
    bound=dataframe_util.DataFrameGenericAlias[Any] | tuple[Any],
)


# All data types supported by the data editor.
DataTypes: TypeAlias = Union[
    "pd.DataFrame",
    "pd.Series[Any]",
    "pd.Index[Any]",
    "Styler",
    "pa.Table",
    "np.ndarray[Any, np.dtype[np.float64]]",
    tuple[Any],
    list[Any],
    set[Any],
    dict[str, Any],
]


class DataEditorState(ReadOnlyAttributeDictionary):
    """The schema for the data editor state.

    To use this type in an annotation, import it from ``streamlit.typing``.

    The state is stored in a read-only dictionary-like object that
    supports both key and attribute notation. Top-level assignment and
    nested dict mutation raise ``TypeError``. List fields (``added_rows``,
    ``deleted_rows``) are ordinary lists and are not frozen. Data editor
    states cannot be programmatically changed or set through Session State.

    Attributes
    ----------
    edited_rows : dict[int, dict[str, str | int | float | bool | list[str] | None]]
        A hierarchical mapping of edited cells based on row position ->
        column name -> value. Row positions refer to the original source
        dataframe before pending edits are applied.

    added_rows : list[dict[str, str | int | float | bool | list[str] | None]]
        A list of added rows, where each row is a mapping from column name to
        the cell value.

    deleted_rows : list[int]
        A list of deleted rows, where each entry is the numerical position of
        the deleted row in the original source dataframe.
    """

    edited_rows: dict[int, dict[str, str | int | float | bool | list[str] | None]]
    added_rows: list[dict[str, str | int | float | bool | list[str] | None]]
    deleted_rows: list[int]

    @overload
    def __getitem__(
        self, key: Literal["edited_rows"]
    ) -> dict[int, dict[str, str | int | float | bool | list[str] | None]]: ...

    @overload
    def __getitem__(
        self, key: Literal["added_rows"]
    ) -> list[dict[str, str | int | float | bool | list[str] | None]]: ...

    @overload
    def __getitem__(self, key: Literal["deleted_rows"]) -> list[int]: ...

    @overload
    def __getitem__(self, key: Any) -> Any: ...

    def __getitem__(self, key: Any) -> Any:
        return super().__getitem__(key)


@dataclass
class DataEditorSerde:
    """DataEditorSerde is used to serialize and deserialize the data editor state."""

    def deserialize(self, ui_value: str | None) -> DataEditorState:
        # Keep the payload as a plain dict until the end so missing-key and
        # row-key mutations below can still run before we wrap.
        data_editor_state: dict[str, Any] = (
            {
                "edited_rows": {},
                "added_rows": [],
                "deleted_rows": [],
            }
            if ui_value is None
            else json.loads(ui_value)
        )

        # Strip the frontend's transport-only submission tokens before exposing
        # edits. SessionState and data_editor use them to distinguish stale
        # replays and unacknowledged clears from fresh user edits.
        data_editor_state.pop("_submission_id", None)
        data_editor_state.pop("_last_cleared_submission_id", None)
        data_editor_state.setdefault("edited_rows", {})
        data_editor_state.setdefault("added_rows", [])
        data_editor_state.setdefault("deleted_rows", [])

        # Convert the keys (numerical row positions) to integers.
        # The keys are strings because they are serialized to JSON.
        data_editor_state["edited_rows"] = {
            int(k): v for k, v in data_editor_state["edited_rows"].items()
        }
        return DataEditorState(data_editor_state)

    def serialize(self, editing_state: DataEditorState) -> str:
        return json.dumps(editing_state, default=str)


def _compute_data_editor_signature(
    data_df: pd.DataFrame,
    data_format: dataframe_util.DataFormat,
    arrow_schema: pa.Schema,
    dataframe_schema: DataframeSchema,
    disabled: bool | Iterable[str | int],
    include_row_count: bool,
    disabled_columns: Iterable[str | int] = (),
    *,
    include_index_values: bool = True,
    include_column_types: bool = True,
) -> str:
    """Compute a stable signature over the data's schema for keyed editor identity.

    Value-only changes keep the same signature. Set ``include_row_count=False``,
    ``include_index_values=False``, or ``include_column_types=False`` to keep
    widget identity when row counts, index labels, or column types change
    across commits (for example, an empty column whose inferred type becomes
    concrete).
    """
    import pandas as pd

    h = create_fast_hasher()

    def add_to_signature(label: str, value: object) -> None:
        # Prefix with the label and terminate with a NUL byte so distinct
        # (label, value) pairs can never hash to the same bytes.
        h.update(f"{label}:".encode())
        h.update(repr(value).encode("utf-8"))
        h.update(b"\0")

    add_to_signature("format", data_format.name)
    add_to_signature("columns", tuple(data_df.columns))
    add_to_signature("index_type", type(data_df.index).__name__)
    # Encode each index name as a (is_none, name) pair so an unnamed index
    # (None) can never collide with an index whose name is a sentinel string.
    add_to_signature(
        "index_names",
        tuple((name is None, name) for name in data_df.index.names),
    )

    if include_index_values and (
        not isinstance(data_df.index, pd.RangeIndex)
        or data_df.index.start != 0
        or data_df.index.stop != len(data_df.index)
        or data_df.index.step != 1
    ):
        h.update(b"index_values:")
        try:
            h.update(
                pd.util.hash_pandas_object(data_df.index, index=False)
                .to_numpy()
                .tobytes()
            )
        except TypeError:
            h.update(str(data_df.index.tolist()).encode("utf-8"))
        h.update(b"\0")

    if include_column_types:
        for field in arrow_schema:
            add_to_signature(
                "field",
                (
                    field.name,
                    str(field.type),
                    field.nullable,
                ),
            )

        for column_name, data_kind in sorted(dataframe_schema.items()):
            add_to_signature("kind", (column_name, data_kind.value))

    if include_row_count:
        add_to_signature("rows", len(data_df))

    if disabled is True:
        add_to_signature("disabled", "all")
    elif disabled is False:
        add_to_signature("disabled", "none")
    else:
        # An empty iterable means "nothing is disabled", which is semantically
        # the same as disabled=False, so normalize it to the same signature to
        # avoid needless widget resets when toggling between the two.
        disabled_names = tuple(sorted(disabled, key=repr))
        add_to_signature("disabled", disabled_names or "none")

    # Per-column disabled state (from column_config or auto-disabled incompatible
    # columns) affects which edits are valid: disabling a column must reset
    # pending edits so the backend does not keep applying an edit for a now
    # read-only column that the frontend no longer paints.
    add_to_signature("disabled_columns", tuple(sorted(disabled_columns, key=repr)))

    return h.hexdigest()


def _parse_value(
    value: str | int | float | bool | list[str] | None,
    column_data_kind: ColumnDataKind,
    *,
    strict: bool = False,
) -> Any:
    """Convert a value to the correct type.

    Parameters
    ----------
    value : str | int | float | bool | list[str] | None
        The value to convert.

    column_data_kind : ColumnDataKind
        The determined data kind of the column. The column data kind refers to the
        shared data type of the values in the column (e.g. int, float, str).

    strict : bool, default False
        When ``True`` (commit mode), propagate parse failures instead of
        logging and returning ``None``.

    Returns
    -------
    The converted value, or ``None`` if the value cannot be parsed (when
    ``strict=False``).

    Raises
    ------
    ValueError, OverflowError, TypeError
        If a numeric timedelta value is non-finite or outside the pandas
        Timedelta range (``OutOfBoundsTimedelta`` is a ``ValueError``), or if
        ``strict=True`` and the value cannot be parsed as ``column_data_kind``.
    """
    if value is None:
        return None

    import pandas as pd

    if column_data_kind == ColumnDataKind.TIMEDELTA and isinstance(value, (int, float)):
        # NumberColumn sends durations as seconds. pd.Timedelta(int) reads ints
        # as nanoseconds, and pd.Timedelta(seconds=float) truncates
        # (1.005 -> 1.004999999 s), so pass unit="s" to round to the nearest
        # nanosecond. Invalid values raise so callers skip the edit instead of
        # storing NaT.
        if not math.isfinite(value):
            # pd.Timedelta(nan, unit="s") returns NaT instead of raising.
            raise ValueError("Duration seconds must be finite.")
        return pd.Timedelta(value, unit="s")

    try:
        if column_data_kind == ColumnDataKind.LIST:
            return list(value) if is_list_like(value) else [value]  # ty: ignore[invalid-argument-type]

        if column_data_kind == ColumnDataKind.EMPTY:
            # For empty columns, preserve the value type from the frontend.
            # If it's a list (e.g., from multiselect), return as list.
            # If it's a scalar (e.g., from number input), return as scalar.
            return list(value) if is_list_like(value) else value  # ty: ignore[invalid-argument-type]

        if column_data_kind == ColumnDataKind.STRING:
            return str(value)

        # List values aren't supported for anything else than list column data kind.
        # To make the type checker happy, we raise a TypeError here. However,
        # This isn't expected to happen.
        if isinstance(value, list):
            raise TypeError(  # noqa: TRY301
                "List values are only supported by list, string and empty columns."
            )

        if column_data_kind == ColumnDataKind.INTEGER:
            if strict:
                if isinstance(value, bool):
                    raise ValueError(  # noqa: TRY301
                        f"Boolean value {value!r} is not a valid integer."
                    )
                if isinstance(value, float) and (
                    not math.isfinite(value) or not value.is_integer()
                ):
                    raise ValueError(  # noqa: TRY301
                        f"Non-integral float value {value!r} is not a valid integer."
                    )
            return int(value)

        if column_data_kind == ColumnDataKind.FLOAT:
            return float(value)

        if column_data_kind == ColumnDataKind.BOOLEAN:
            return bool(value)

        if column_data_kind == ColumnDataKind.DECIMAL:
            # Decimal theoretically can also be initialized via number values.
            # However, using number values here seems to cause issues with Arrow
            # serialization, once you try to render the returned dataframe.
            return Decimal(str(value))

        if column_data_kind == ColumnDataKind.TIMEDELTA:
            return pd.Timedelta(value)

        if column_data_kind in {
            ColumnDataKind.DATETIME,
            ColumnDataKind.DATE,
            ColumnDataKind.TIME,
        }:
            datetime_value = pd.Timestamp(value)

            if pd.isna(datetime_value):
                if strict:  # type: ignore[unreachable]
                    raise ValueError(  # noqa: TRY301
                        f"Failed to parse value {value!r} as {column_data_kind.value}."
                    )
                return None

            if column_data_kind == ColumnDataKind.DATETIME:
                return datetime_value

            if column_data_kind == ColumnDataKind.DATE:
                return datetime_value.date()

            if column_data_kind == ColumnDataKind.TIME:
                return datetime_value.time()

    except (ValueError, pd.errors.ParserError, TypeError, OverflowError) as ex:
        if strict:
            raise
        _LOGGER.warning(
            "Failed to parse value %s as %s.",
            value,
            column_data_kind,
            exc_info=ex,
        )
        return None
    return value


def _apply_cell_edits(
    df: pd.DataFrame,
    edited_rows: Mapping[
        int, Mapping[str, str | int | float | bool | list[str] | None]
    ],
    dataframe_schema: DataframeSchema,
    *,
    strict: bool = False,
) -> None:
    """Apply cell edits to the provided dataframe (inplace).

    Parameters
    ----------
    df : pd.DataFrame
        The dataframe to apply the cell edits to.

    edited_rows : Mapping[int, Mapping[str, str | int | float | bool | None]]
        A hierarchical mapping based on row position -> column name -> value

    dataframe_schema: DataframeSchema
        The schema of the dataframe.

    strict : bool, default False
        When ``True`` (commit mode), raise ``StreamlitAPIException`` instead of
        silently skipping an edit that pandas rejects.
    """
    for row_id, row_changes in edited_rows.items():
        row_pos = int(row_id)
        for col_name, value in row_changes.items():
            try:
                if col_name == INDEX_IDENTIFIER:
                    # The edited cell is part of the index
                    # TODO(lukasmasuch): To support multi-index in the future:
                    # use a tuple of values here instead of a single value
                    new_idx_value = _parse_value(
                        value,
                        dataframe_schema[INDEX_IDENTIFIER],
                        strict=strict,
                    )
                    # Relabel only the edited row, even if other rows share its label.
                    # Assigning df.index edits df in place without copying column data.
                    df.index = df.index.delete(row_pos).insert(row_pos, new_idx_value)
                else:
                    col_pos = df.columns.get_loc(col_name)
                    parsed_value = _parse_value(
                        value,
                        dataframe_schema[col_name],
                        strict=strict,
                    )
                    if strict and parsed_value is None:
                        import numpy as np
                        import pandas as pd

                        col_dtype = df[col_name].dtype
                        if col_dtype in {np.dtype("int64"), np.dtype("uint64")}:
                            # Promote to pandas nullable Int64/UInt64 before
                            # assigning NA so untouched integers > 2**53 are
                            # not silently rounded through float64.
                            nullable_dtype: pd.Int64Dtype | pd.UInt64Dtype = (
                                pd.Int64Dtype()
                                if col_dtype == np.int64
                                else pd.UInt64Dtype()
                            )
                            df[col_name] = df[col_name].astype(nullable_dtype)
                            parsed_value = pd.NA
                    df.iat[row_pos, col_pos] = parsed_value  # type: ignore
            except (TypeError, ValueError, OverflowError) as ex:
                if strict:
                    raise StreamlitAPIException(
                        f"st.data_editor: Failed to apply edit to row {row_pos}, "
                        f"column `{col_name}`: {ex}",
                        error_id="data-editor-commit-edits-invalid-edit",
                    ) from ex
                # Widget state comes from the client. Skip edits that pandas
                # rejects (for example, a duration finer than the column unit
                # or out of range) instead of crashing the run.
                _LOGGER.warning(
                    "Failed to apply edit %r to row %s, column %s (%s). Edit ignored.",
                    value,
                    row_pos,
                    col_name,
                    dataframe_schema.get(col_name),
                    exc_info=ex,
                )


def _parse_added_row(
    df: pd.DataFrame,
    added_row: dict[str, Any],
    dataframe_schema: DataframeSchema,
    *,
    strict: bool = False,
) -> tuple[Any, list[Any]]:
    """Parse the added row into an optional index value and a list of row values."""
    index_value = None
    new_row: list[Any] = [None for _ in range(df.shape[1])]
    for col_name, value in added_row.items():
        if col_name == INDEX_IDENTIFIER:
            # TODO(lukasmasuch): To support multi-index in the future:
            # use a tuple of values here instead of a single value
            index_value = _parse_value(
                value, dataframe_schema[INDEX_IDENTIFIER], strict=strict
            )
        else:
            col_pos = cast("int", df.columns.get_loc(col_name))
            new_row[col_pos] = _parse_value(
                value, dataframe_schema[col_name], strict=strict
            )

    return index_value, new_row


def _assign_row_values(
    df: pd.DataFrame,
    row_label: Any,
    row_values: list[Any],
    *,
    strict: bool = False,
) -> bool:
    """Assign a row via a mapping. Return False if pandas rejects the values.

    Using a mapping keeps numpy from coercing nested sequences (for example,
    lists) into multi-dimensional arrays. Widget state comes from the client,
    so pandas can reject a value (for example, a duration finer than the
    column unit). Log and skip the row when assignment raises, unless
    ``strict=True`` (commit mode) which raises ``StreamlitAPIException``.
    Some pandas versions widen the timedelta dtype instead of raising; in that
    case the widened column is kept.
    """
    import warnings

    import numpy as np
    import pandas as pd

    row_mapping: dict[Any, Any] = {}
    uint64_max = int(np.iinfo(np.uint64).max)
    for col_name, raw_val in zip(df.columns, row_values, strict=True):
        val = raw_val
        col_dtype = df[col_name].dtype
        if (
            strict
            and raw_val is None
            and not df.empty
            and col_dtype in {np.dtype("int64"), np.dtype("uint64")}
        ):
            # Promote to pandas nullable Int64/UInt64 before appending NA so
            # untouched integers > 2**53 are not silently rounded via float64.
            nullable_dtype: pd.Int64Dtype | pd.UInt64Dtype = (
                pd.Int64Dtype() if col_dtype == np.int64 else pd.UInt64Dtype()
            )
            df[col_name] = df[col_name].astype(nullable_dtype)
            val = pd.NA
        elif (
            col_dtype in {np.dtype("uint64"), pd.UInt64Dtype()}
            and isinstance(raw_val, int)
            and not isinstance(raw_val, bool)
        ):
            # Cast in-range Python ints to np.uint64 so pandas does not promote
            # existing uint64/UInt64 values > 2**53 through float64 during concat.
            if 0 <= raw_val <= uint64_max:
                val = np.uint64(raw_val)
            elif strict:
                raise StreamlitAPIException(
                    f"st.data_editor: Value for column `{col_name}` is out of "
                    f"range for `uint64` ([0, {uint64_max}]).",
                    error_id="data-editor-commit-edits-invalid-edit",
                )
        row_mapping[col_name] = val

    # Suppress pandas FutureWarning about dtype inference during concatenation.
    # When assigning to a new row via .loc[], pandas internally performs concat
    # and warns (in pandas 2.1-2.x) about changing how it handles empty/NA columns.
    # The warning is not actionable by users and was removed in pandas 3.x.
    # See: https://github.com/streamlit/streamlit/issues/14321
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                message="The behavior of DataFrame concatenation with empty or all-NA entries is deprecated",
                category=FutureWarning,
            )
            df.loc[row_label] = row_mapping
    except (TypeError, ValueError, OverflowError) as ex:
        if strict:
            raise StreamlitAPIException(
                f"st.data_editor: Failed to add row: {ex}",
                error_id="data-editor-commit-edits-invalid-edit",
            ) from ex
        _LOGGER.warning(
            "Failed to add row. Row addition skipped.",
            exc_info=ex,
        )
        return False
    return True


def _restore_column_dtype_after_append(
    series: pd.Series[Any],
    orig_dtype: Any,
    *,
    col_name: Any,
    strict: bool,
) -> pd.Series[Any]:
    """Restore ``orig_dtype`` after appending rows via ``df.loc[...]`` when the
    conversion is lossless.

    In ``strict=True`` (commit mode), raises ``StreamlitAPIException`` when an
    added value cannot be cast back to ``orig_dtype`` losslessly (for example,
    integer overflow, invalid categories, incompatible types, or truncation);
    in non-strict mode, leaves pandas's widened dtype intact.
    """
    import numpy as np
    import pandas as pd

    if pd.api.types.is_object_dtype(orig_dtype) or series.dtype == orig_dtype:
        return series

    if isinstance(orig_dtype, pd.CategoricalDtype):
        converted = series.astype(orig_dtype)
        if (series.notna() & converted.isna()).any():
            if strict:
                raise StreamlitAPIException(
                    f"st.data_editor: Value for column `{col_name}` is not a "
                    f"valid category for `{orig_dtype}`.",
                    error_id="data-editor-commit-edits-invalid-edit",
                )
            return series
        return converted

    if (
        pd.api.types.is_bool_dtype(orig_dtype)
        and series.isna().any()
        and not isinstance(orig_dtype, pd.api.extensions.ExtensionDtype)
    ):
        # Non-nullable NumPy bool columns cannot store NA (e.g. an untouched
        # CheckboxColumn on an added row); preserve pandas's widened dtype
        # so commit_edits can fill missing values and cast back.
        return series

    if pd.api.types.is_integer_dtype(orig_dtype):
        if series.isna().any() and not isinstance(
            orig_dtype, pd.api.extensions.ExtensionDtype
        ):
            # Non-nullable NumPy integer columns cannot store NA; preserve
            # pandas's widened float dtype (commit mode surfaces the Int64 hint).
            return series
        np_dtype = (
            orig_dtype.numpy_dtype
            if hasattr(orig_dtype, "numpy_dtype")
            else np.dtype(orig_dtype)
        )
        info = np.iinfo(np_dtype.name)
        non_na = series.dropna()
        if not non_na.empty:
            # Check bounds explicitly so astype() never silently wraps around
            # (e.g. 200 -> -56 on int8).
            try:
                in_range = bool(
                    (non_na >= info.min).all() and (non_na <= info.max).all()
                )
            except TypeError:
                in_range = False
            if not in_range:
                if strict:
                    raise StreamlitAPIException(
                        f"st.data_editor: Value for column `{col_name}` is out "
                        f"of range for `{orig_dtype}` ([{info.min}, {info.max}]).",
                        error_id="data-editor-commit-edits-invalid-edit",
                    )
                return series

    try:
        converted = series.astype(orig_dtype)
    except (TypeError, ValueError, OverflowError) as ex:
        if strict:
            raise StreamlitAPIException(
                f"st.data_editor: Value for column `{col_name}` is incompatible "
                f"with dtype `{orig_dtype}`: {ex}",
                error_id="data-editor-commit-edits-invalid-edit",
            ) from ex
        # In ordinary non-strict editors, preserve pandas's widened dtype when
        # the appended value cannot be cast back to the original dtype.
        return series

    # Reject lossy casts (such as timedelta64[ns] -> timedelta64[s] truncation
    # or float -> int truncation); float32 precision rounding is allowed as long
    # as finite values do not overflow to inf.
    non_na_mask = series.notna()
    if pd.api.types.is_float_dtype(orig_dtype):
        if not bool(non_na_mask.any()):
            lossy = False
        else:
            orig_vals = series[non_na_mask].astype(np.float64)
            conv_vals = converted[non_na_mask].astype(np.float64)
            lossy = bool((np.isfinite(orig_vals) & ~np.isfinite(conv_vals)).any())
    elif bool((non_na_mask != converted.notna()).any()):
        lossy = True
    elif bool(non_na_mask.any()):
        try:
            lossy = not bool((converted[non_na_mask] == series[non_na_mask]).all())
        except TypeError:
            lossy = True
    else:
        lossy = False

    if lossy:
        if strict:
            raise StreamlitAPIException(
                f"st.data_editor: Value for column `{col_name}` cannot be "
                f"represented losslessly in dtype `{orig_dtype}`.",
                error_id="data-editor-commit-edits-invalid-edit",
            )
        return series
    return converted


def _has_implicit_empty_default_index(df: pd.DataFrame) -> bool:
    """Return whether ``df`` has pandas 1.x's implicit unnamed empty object Index."""
    import pandas as pd

    return (
        len(df) == 0
        and type(df.index) is pd.Index
        and df.index.name is None
        and df.index.dtype == object
    )


def _apply_row_additions(
    df: pd.DataFrame,
    added_rows: list[dict[str, Any]],
    dataframe_schema: DataframeSchema,
    *,
    strict: bool = False,
) -> None:
    """Apply row additions to the provided dataframe (inplace).

    Parameters
    ----------
    df : pd.DataFrame
        The dataframe to apply the row additions to.

    added_rows : List[Dict[str, Any]]
        A list of row additions. Each row addition is a dictionary with the
        column position as key and the new cell value as value.

    dataframe_schema: DataframeSchema
        The schema of the dataframe.

    strict : bool, default False
        When ``True`` (commit mode), raise ``StreamlitAPIException`` instead of
        silently skipping an added row that cannot be parsed, lacks an explicit
        non-range index value, or duplicates an existing custom index.
    """

    if not added_rows:
        return

    import pandas as pd

    source_dtypes = df.dtypes.copy()

    index_type: Literal["range", "integer", "other"] = "other"
    # This is only used if the dataframe has a range or integer index that can be
    # auto incremented:
    index_start: int | None = None
    index_stop: int | None = None
    index_step: int | None = None
    index_name: Any = None

    if isinstance(df.index, pd.RangeIndex):
        # Extract metadata from the range index:
        index_type = "range"
        index_start = df.index.start
        index_stop = df.index.stop
        index_step = df.index.step
        index_name = df.index.name
    elif isinstance(df.index, pd.Index) and pd.api.types.is_integer_dtype(
        df.index.dtype
    ):
        # Get highest integer value and increment it by 1 to get unique index value.
        # Convert to Python int first so uint64 indices >= 2**53 do not promote
        # to float64 on NumPy 1.x when adding 1.
        index_type = "integer"
        index_stop = 0 if df.index.empty else int(df.index.max()) + 1
        index_step = 1

    for added_row in added_rows:
        try:
            index_value, new_row = _parse_added_row(
                df, added_row, dataframe_schema, strict=strict
            )
        except (TypeError, ValueError, OverflowError) as ex:
            if strict:
                raise StreamlitAPIException(
                    f"st.data_editor: Failed to parse added row: {ex}",
                    error_id="data-editor-commit-edits-invalid-edit",
                ) from ex
            # Widget state comes from the client. Skip a row with a value
            # that cannot be parsed (for example, an out-of-range duration).
            _LOGGER.warning(
                "Failed to parse added row. Row addition skipped.",
                exc_info=ex,
            )
            continue

        if index_value is not None and index_type != "range":
            # Case 1: Non-range index with an explicitly provided index value
            # Add row using the user-provided index value.
            # This handles any type of index that cannot be auto incremented.

            # Widget state is client-controlled, so reject duplicate index values
            # instead of letting an "added" row overwrite an existing row.
            if index_value in df.index:
                if strict:
                    raise StreamlitAPIException(
                        f"st.data_editor: Cannot add row because index value "
                        f"`{index_value!r}` already exists.",
                        error_id="data-editor-commit-edits-duplicate-index",
                    )
                _LOGGER.warning(
                    "Cannot add row because its index value already exists. "
                    "Row addition skipped."
                )
                continue

            _assign_row_values(df, index_value, new_row, strict=strict)
            continue

        if index_stop is not None and index_step is not None:
            # Case 2: Range or integer index that can be auto incremented.
            # Advance past any label already inserted explicitly earlier in this
            # batch so generated labels never overwrite an earlier added row.
            while index_stop in df.index:
                index_stop += index_step
            if _assign_row_values(df, index_stop, new_row, strict=strict):
                index_stop += index_step
            continue

        if strict:
            raise StreamlitAPIException(
                "st.data_editor: Cannot automatically add row for index of type "
                f"`{type(df.index).__name__}` without an explicit index value.",
                error_id="data-editor-commit-edits-invalid-edit",
            )
        # Row cannot be added -> skip it and log a warning.
        _LOGGER.warning(
            "Cannot automatically add row for the index "
            "of type %s without an explicit index value. Row addition skipped.",
            type(df.index).__name__,
        )

    # Older pandas versions (1.x) downgrade RangeIndex to Int64Index when rows
    # are appended via df.loc[index_stop] = ...; restore RangeIndex when the
    # resulting length matches the contiguous sequence.
    if (
        index_type == "range"
        and index_start is not None
        and index_stop is not None
        and index_step is not None
        and not isinstance(df.index, pd.RangeIndex)
    ):
        restored = pd.RangeIndex(index_start, index_stop, index_step, name=index_name)
        if len(df) == len(restored):
            df.index = restored

    # Appending rows via df.loc[...] can cause pandas to re-infer wider or
    # degraded dtypes (e.g. Int32 -> int64, float32 -> float64 on empty frames,
    # or Categorical -> object/string on populated frames). Restore explicit
    # non-object source dtypes when the cast is lossless.
    if not df.empty:
        for col_name, orig_dtype in source_dtypes.items():
            if (
                not pd.api.types.is_object_dtype(orig_dtype)
                and df[col_name].dtype != orig_dtype
            ):
                df[col_name] = _restore_column_dtype_after_append(
                    df[col_name], orig_dtype, col_name=col_name, strict=strict
                )


def _apply_row_deletions(
    df: pd.DataFrame,
    deleted_rows: list[int],
    *,
    by_position: bool = False,
) -> pd.DataFrame:
    """Return the dataframe without the deleted rows.

    Parameters
    ----------
    df : pd.DataFrame
        The source dataframe. This function does not modify it.

    deleted_rows : List[int]
        A list of row numbers to delete.

    by_position : bool, default False
        When ``True``, delete rows by 0-based position even when index labels
        repeat, so unrelated rows sharing a label are preserved.

    Returns
    -------
    pd.DataFrame
        A new dataframe without the deleted rows. When ``by_position`` is
        ``False``, rows that share a deleted row's index label are deleted too.
    """
    if by_position and not df.index.is_unique:
        deleted_positions = set(deleted_rows)
        keep_mask = [pos not in deleted_positions for pos in range(len(df))]
        return df.iloc[keep_mask]
    # drop() takes labels, so map the row positions to their index labels.
    return df.drop(df.index[deleted_rows])


def _apply_dataframe_edits(
    df: pd.DataFrame,
    data_editor_state: DataEditorState,
    dataframe_schema: DataframeSchema,
    *,
    delete_by_position: bool = False,
    strict: bool = False,
) -> pd.DataFrame:
    """Return ``df`` with cell edits, row deletions, and row additions applied.

    Cell edits and row additions modify ``df`` in place, but row deletions
    create a new dataframe. Always use the returned dataframe, since ``df``
    may be left partially edited.

    Parameters
    ----------
    df : pd.DataFrame
        The dataframe to apply the edits to.

    data_editor_state : DataEditorState
        The editing state of the data editor component.

    dataframe_schema: DataframeSchema
        The schema of the dataframe.

    delete_by_position : bool, default False
        When ``True``, apply row deletions by 0-based position instead of index
        label so duplicate index labels never drop unrelated rows.

    strict : bool, default False
        When ``True`` (commit mode), raise ``StreamlitAPIException`` instead of
        silently skipping cell edits or added rows that fail validation or
        pandas assignment.

    Returns
    -------
    pd.DataFrame
        The edited dataframe.
    """
    if data_editor_state.get("edited_rows"):
        _apply_cell_edits(
            df,
            data_editor_state["edited_rows"],
            dataframe_schema,
            strict=strict,
        )

    if data_editor_state.get("deleted_rows"):
        df = _apply_row_deletions(
            df,
            data_editor_state["deleted_rows"],
            by_position=delete_by_position,
        )

    if data_editor_state.get("added_rows"):
        # The addition of new rows needs to happen after the deletion to not have
        # unexpected side-effects, like https://github.com/streamlit/streamlit/issues/8854
        _apply_row_additions(
            df,
            data_editor_state["added_rows"],
            dataframe_schema,
            strict=strict,
        )

    return df


def _is_supported_index(df_index: pd.Index[Any]) -> bool:
    """Check if the index is supported by the data editor component.

    Parameters
    ----------
    df_index : pd.Index
        The index to check.

    Returns
    -------
    bool
        True if the index is supported, False otherwise.
    """
    import pandas as pd

    return (
        type(df_index)
        in {
            pd.RangeIndex,
            pd.Index,
            pd.DatetimeIndex,
            pd.CategoricalIndex,
            # Interval type isn't editable currently:
            # pd.IntervalIndex,
            # Period type isn't editable currently:
            # pd.PeriodIndex,
        }
        # We need to check these index types without importing, since they are
        # deprecated and planned to be removed soon.
        or is_type(df_index, "pandas.core.indexes.numeric.Int64Index")
        or is_type(df_index, "pandas.core.indexes.numeric.Float64Index")
        or is_type(df_index, "pandas.core.indexes.numeric.UInt64Index")
    )


def _fix_column_headers(data_df: pd.DataFrame) -> None:
    """Fix the column headers of the provided dataframe inplace to work
    correctly for data editing.
    """
    import pandas as pd

    if isinstance(data_df.columns, pd.MultiIndex):
        # Flatten hierarchical column headers to a single level:
        data_df.columns = [
            "_".join(map(str, header)) for header in data_df.columns.to_flat_index()
        ]
    elif pd.api.types.infer_dtype(data_df.columns) != "string":
        # If the column names are not all strings, we need to convert them to strings
        # to avoid issues with editing:
        data_df.columns = pd.Index(
            [str(column) for column in data_df.columns], name=data_df.columns.name
        )


def _stringify_arrow_incompatible_columns(
    data_df: pd.DataFrame,
    column_config_mapping: ColumnConfigMapping,
    *,
    trial_conversion: bool,
) -> None:
    """Stringify Arrow-incompatible columns in place and disable editing for them.

    A converted column has to be read-only because the frontend sends edits back
    in the column's original type, which the stringified data no longer matches.

    With ``trial_conversion=False``, only the checks that don't require converting
    the column are applied.
    """
    for column_name, column_data in data_df.items():
        if (
            dataframe_util.determine_arrow_column_fix(
                column_data, trial_conversion=trial_conversion
            )
            is not None
        ):
            update_column_config(
                column_config_mapping, str(column_name), {"disabled": True}
            )
            # Every fix becomes a string here, including the ones
            # ``fix_arrow_incompatible_column_types`` would turn into lists: the
            # editor cannot round-trip converted values, so the column is disabled
            # either way and a string is the more readable representation.
            data_df[cast("Any", column_name)] = column_data.astype("string")


def _check_column_names(data_df: pd.DataFrame) -> None:
    """Check if the column names in the provided dataframe are valid.

    It's not allowed to have duplicate column names or column names that are
    named ``_index``. If the column names are not valid, a ``StreamlitAPIException``
    is raised.
    """

    if data_df.columns.empty:
        return

    # Check if the column names are unique and raise an exception if not.
    # Add the names of the duplicated columns to the exception message.
    duplicated_columns = data_df.columns[data_df.columns.duplicated()]
    if len(duplicated_columns) > 0:
        raise StreamlitAPIException(
            f"All column names are required to be unique for usage with data editor. "
            f"The following column names are duplicated: {list(duplicated_columns)}. "
            f"Please rename the duplicated columns in the provided data.",
            error_id="data-editor-duplicate-column-names",
        )

    # Check if the column names are not named "_index" and raise an exception if so.
    if INDEX_IDENTIFIER in data_df.columns:
        raise StreamlitAPIException(
            f"The column name '{INDEX_IDENTIFIER}' is reserved for the index column "
            f"and can't be used for data columns. Please rename the column in the "
            f"provided data.",
            error_id="data-editor-reserved-index-column-name",
        )


def _check_type_compatibilities(
    data_df: pd.DataFrame,
    columns_config: ColumnConfigMapping,
    dataframe_schema: DataframeSchema,
) -> None:
    """Check column type to data type compatibility.

    Iterates the index and all columns of the dataframe to check if
    the configured column types are compatible with the underlying data types.

    Parameters
    ----------
    data_df : pd.DataFrame
        The dataframe to check the type compatibilities for.

    columns_config : ColumnConfigMapping
        A mapping of column to column configurations.

    dataframe_schema : DataframeSchema
        The schema of the dataframe.

    Raises
    ------
    StreamlitAPIException
        If a configured column type is editable and not compatible with the
        underlying data type.
    """
    # TODO(lukasmasuch): Update this here to support multi-index in the future:
    indices = [(INDEX_IDENTIFIER, data_df.index)]

    for column in indices + list(data_df.items()):
        column_name = str(column[0])
        column_data_kind = dataframe_schema[column_name]

        # TODO(lukasmasuch): support column config via numerical index here?
        if column_name in columns_config:
            column_config = columns_config[column_name]
            if column_config.get("disabled") is True:
                # Disabled columns are not checked for compatibility.
                # This might change in the future.
                continue

            type_config = column_config.get("type_config")

            if type_config is None:
                continue

            configured_column_type = type_config.get("type")

            if configured_column_type is None:
                # Just a safeguard, is not expected to happen.
                continue  # type: ignore[unreachable]

            if is_type_compatible(configured_column_type, column_data_kind) is False:
                raise StreamlitAPIException(
                    f"The configured column type `{configured_column_type}` for column "
                    f"`{column_name}` is not compatible for editing the underlying "
                    f"data type `{column_data_kind}`.\n\nYou have following options to "
                    f"fix this: 1) choose a compatible type 2) disable the column "
                    f"3) convert the column into a compatible data type.",
                    error_id="data-editor-incompatible-column-type",
                )


def _empty_data_editor_state() -> DataEditorState:
    """Return an empty read-only ``DataEditorState``."""
    return DataEditorState({"edited_rows": {}, "added_rows": [], "deleted_rows": []})


def _ensure_data_editor_state(value: Any) -> DataEditorState:
    """Normalize a stored widget value into a read-only ``DataEditorState``."""
    if isinstance(value, DataEditorState):
        return value
    if isinstance(value, Mapping):
        edited_rows = value.get("edited_rows", {})
        return DataEditorState(
            {
                "edited_rows": {int(k): v for k, v in edited_rows.items()},
                "added_rows": list(value.get("added_rows", [])),
                "deleted_rows": list(value.get("deleted_rows", [])),
            }
        )
    return _empty_data_editor_state()


_DATA_EDITOR_STATE_KEYS: Final[frozenset[str]] = frozenset(
    {"edited_rows", "added_rows", "deleted_rows"}
)


def _present_data_editor_state(value: Any, _session_state: Any) -> Any:
    """Present staged data-editor dict payloads as ``DataEditorState`` while
    leaving unrelated Session State values (such as a reused key after the
    editor stops rendering) untouched.
    """
    if isinstance(value, DataEditorState):
        return value
    if (
        isinstance(value, Mapping)
        and value
        and set(value.keys()) <= _DATA_EDITOR_STATE_KEYS
    ):
        return _ensure_data_editor_state(value)
    return value


def _has_pending_edits(edits: DataEditorState) -> bool:
    """Return True if ``edits`` contains at least one cell edit, addition, or deletion."""
    return bool(edits["edited_rows"] or edits["added_rows"] or edits["deleted_rows"])


def _validate_commit_edits_args(
    *,
    commit_edits: Any,
    key: str | None,
    on_change: WidgetCallback | OnChangeMode | None,
    on_change_callback: WidgetCallback | None,
    args: WidgetArgs | None,
    kwargs: WidgetKwargs | None,
    dg: DeltaGenerator,
    data: Any,
) -> None:
    """Validate call-time constraints for ``st.data_editor(..., commit_edits=...)``."""
    if not callable(commit_edits):
        raise StreamlitInvalidParameterTypeError(
            "commit_edits",
            type(commit_edits).__name__,
            ["callable", "None"],
        )

    if inspect.iscoroutinefunction(commit_edits) or inspect.iscoroutinefunction(
        type(commit_edits).__call__
    ):
        raise StreamlitAPIException(
            "st.data_editor: `commit_edits` does not support async callbacks. "
            "Pass a synchronous callable.",
            error_id="data-editor-commit-edits-async-callback",
        )

    if key is None:
        raise StreamlitMissingRequiredParameterError(
            "key",
            detail=(
                "st.data_editor: `commit_edits` requires a stable widget identity. "
                "Pass a `key=` argument so edit state can be preserved across reruns."
            ),
        )

    if on_change_callback is not None:
        raise StreamlitIncompatibleParametersError(
            "commit_edits",
            "on_change",
            explanation="Use `commit_edits` alone for transactional write-back.",
        )

    if on_change == "ignore":
        raise StreamlitIncompatibleParametersError(
            "commit_edits",
            'on_change="ignore"',
            explanation="Use `commit_edits` alone for transactional write-back.",
        )

    if args is not None:
        raise StreamlitIncompatibleParametersError(
            "commit_edits",
            "args",
            explanation="`commit_edits` receives `(source_df, edited_df, edits)` directly.",
        )

    if kwargs is not None:
        raise StreamlitIncompatibleParametersError(
            "commit_edits",
            "kwargs",
            explanation="`commit_edits` receives `(source_df, edited_df, edits)` directly.",
        )

    if is_in_form(dg):
        raise StreamlitInvalidLayoutContextError(
            "st.data_editor: `commit_edits` is not supported inside forms."
        )

    if dataframe_util.is_pandas_styler(data):
        raise StreamlitAPIException(
            "st.data_editor: `commit_edits` does not support `pandas.Styler` input.",
            error_id="data-editor-commit-edits-unsupported-styler",
        )


_IMMUTABLE_CELL_TYPES: Final = (
    str,
    bytes,
    int,
    float,
    bool,
    type(None),
    Decimal,
    dt.date,
    dt.time,
    dt.timedelta,
)


def _deepcopy_mutable_cells(df: pd.DataFrame) -> pd.DataFrame:
    """Deep-copy ``df`` and any mutable objects in object columns (``list``,
    ``dict``, ``set``, ``numpy.ndarray``) so callback mutations cannot leak
    back to the caller's baseline.
    """
    import pandas as pd

    copied = df.copy(deep=True)
    for col_pos in range(copied.shape[1]):
        series = copied.iloc[:, col_pos]
        if series.dtype == object and any(
            not isinstance(v, _IMMUTABLE_CELL_TYPES) for v in series
        ):
            copied[copied.columns[col_pos]] = pd.Series(
                [
                    v if isinstance(v, _IMMUTABLE_CELL_TYPES) else copy.deepcopy(v)
                    for v in series
                ],
                index=copied.index,
                dtype=object,
            )
    return copied


def _extract_submission_metadata(wire_bytes: bytes | None) -> tuple[str, str]:
    """Extract the client-side ``_submission_id`` and
    ``_last_cleared_submission_id`` tokens from serialized ``WidgetStateProto``
    bytes, returning ``("", "")`` when absent.
    """
    if not wire_bytes:
        return "", ""
    from streamlit.proto.WidgetStates_pb2 import WidgetState as WidgetStateProto

    state = WidgetStateProto()
    state.ParseFromString(wire_bytes)
    if state.WhichOneof("value") != "string_value" or not state.string_value:
        return "", ""
    try:
        parsed = json.loads(state.string_value)
    except (TypeError, ValueError):
        return "", ""
    if not isinstance(parsed, dict):
        return "", ""
    sub_id = parsed.get("_submission_id")
    last_cleared_id = parsed.get("_last_cleared_submission_id")
    return (
        str(sub_id) if sub_id is not None else "",
        str(last_cleared_id) if last_cleared_id is not None else "",
    )


def _truncate_to_milliseconds(value: Any) -> Any:
    """Truncate microsecond precision on datetime/time values to browser
    millisecond precision (matching ``Date.prototype.toISOString()``).
    """
    if hasattr(value, "microsecond") and hasattr(value, "replace"):
        return value.replace(microsecond=(value.microsecond // 1000) * 1000)
    return value


def _truncate_number_for_step(value: float, step: float) -> Decimal | None:
    """Truncate ``value`` toward zero to the decimal precision of ``step``,
    matching frontend ``NumberColumn``'s ``truncateDecimals(val, countDecimals(step))``.
    """
    from decimal import ROUND_DOWN

    if not math.isfinite(value) or not math.isfinite(step):
        return None
    step_dec = Decimal(str(step)).normalize()
    exponent = step_dec.as_tuple().exponent
    decimals = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    quant = Decimal(1) if decimals == 0 else Decimal(1).scaleb(-decimals)
    return Decimal(str(value)).quantize(quant, rounding=ROUND_DOWN)


def _values_match_for_column(
    value: Any,
    default_val: Any,
    col_kind: ColumnDataKind | None,
    col_cfg: Mapping[str, Any] | None = None,
) -> bool:
    """Compare a submitted cell value against a configured column default,
    normalizing equivalent formatted representations (such as ISO datetimes
    truncated to millisecond precision or numbers truncated to ``step``
    precision by the browser).
    """
    if value == default_val:
        return True
    if col_kind is None:
        return False
    try:
        parsed_value = _parse_value(value, col_kind)
        parsed_default = _parse_value(default_val, col_kind)
        if col_kind in {ColumnDataKind.DATETIME, ColumnDataKind.TIME}:
            parsed_value = _truncate_to_milliseconds(parsed_value)
            parsed_default = _truncate_to_milliseconds(parsed_default)
        if bool(parsed_value == parsed_default):
            return True
        if (
            col_cfg is not None
            and isinstance(parsed_value, (int, float))
            and not isinstance(parsed_value, bool)
            and isinstance(parsed_default, (int, float))
            and not isinstance(parsed_default, bool)
        ):
            type_cfg = col_cfg.get("type_config")
            step = type_cfg.get("step") if isinstance(type_cfg, Mapping) else None
            if isinstance(step, (int, float)) and not isinstance(step, bool):
                truncated_default = _truncate_number_for_step(
                    float(parsed_default), float(step)
                )
                if truncated_default is not None:
                    return Decimal(str(parsed_value)) == truncated_default
        return False
    except Exception:
        return False


def _merge_non_none(target: dict[str, Any], source: Mapping[str, Any]) -> None:
    """Merge non-``None`` entries from ``source`` into ``target``, matching
    ``marshall_column_config`` (which strips ``None`` values before sending to
    the browser).
    """
    target.update({key: val for key, val in source.items() if val is not None})


_TEMPORAL_CONFIG_TO_KIND: Final[dict[str, ColumnDataKind]] = {
    "date": ColumnDataKind.DATE,
    "time": ColumnDataKind.TIME,
    "datetime": ColumnDataKind.DATETIME,
}

# ColumnDataKind values that map to editable column types on the frontend when
# no explicit editable type_config is configured. All other kinds (such as
# BYTES, DICT, PERIOD, INTERVAL, COMPLEX, UNKNOWN) render as read-only.
_EDITABLE_COLUMN_DATA_KINDS: Final[frozenset[ColumnDataKind]] = frozenset(
    {
        ColumnDataKind.STRING,
        ColumnDataKind.EMPTY,
        ColumnDataKind.INTEGER,
        ColumnDataKind.FLOAT,
        ColumnDataKind.DECIMAL,
        ColumnDataKind.BOOLEAN,
        ColumnDataKind.DATE,
        ColumnDataKind.TIME,
        ColumnDataKind.DATETIME,
        ColumnDataKind.TIMEDELTA,
        ColumnDataKind.LIST,
    }
)


def _resolve_column_config(
    data_df: pd.DataFrame,
    column_config_mapping: ColumnConfigMapping,
) -> dict[str, dict[str, Any]]:
    """Resolve effective merged column configs (by column name and
    ``INDEX_IDENTIFIER``) following frontend ``applyColumnConfig`` precedence.
    """
    resolved: dict[str, dict[str, Any]] = {}
    index_nlevels = data_df.index.nlevels

    index_merged: dict[str, Any] = {}
    if INDEX_IDENTIFIER in column_config_mapping:
        _merge_non_none(index_merged, column_config_mapping[INDEX_IDENTIFIER])
    for idx_pos in range(index_nlevels):
        if idx_pos in column_config_mapping:
            _merge_non_none(index_merged, column_config_mapping[idx_pos])
        pos_key = f"_pos:{idx_pos}"
        if pos_key in column_config_mapping:
            _merge_non_none(index_merged, column_config_mapping[pos_key])
    index_name = data_df.index.name
    if (
        isinstance(index_name, str)
        and index_name != INDEX_IDENTIFIER
        and index_name in column_config_mapping
    ):
        _merge_non_none(index_merged, column_config_mapping[index_name])
    resolved[INDEX_IDENTIFIER] = index_merged

    for col_pos, col_name in enumerate(data_df.columns):
        table_pos = index_nlevels + col_pos
        col_merged: dict[str, Any] = {}
        if table_pos in column_config_mapping:
            _merge_non_none(col_merged, column_config_mapping[table_pos])
        pos_key = f"_pos:{table_pos}"
        if pos_key in column_config_mapping:
            _merge_non_none(col_merged, column_config_mapping[pos_key])
        if col_name != INDEX_IDENTIFIER and col_name in column_config_mapping:
            _merge_non_none(col_merged, column_config_mapping[col_name])
        resolved[col_name] = col_merged

    return resolved


def _resolve_empty_temporal_schema(
    dataframe_schema: DataframeSchema,
    column_config_mapping: ColumnConfigMapping,
    data_df: pd.DataFrame,
) -> DataframeSchema:
    """Return ``dataframe_schema`` with ``ColumnDataKind.EMPTY`` columns that
    have an explicit temporal ``column_config`` mapped to ``DATE``/``TIME``/
    ``DATETIME`` so browser ISO strings parse into temporal Python values.
    """
    if ColumnDataKind.EMPTY not in dataframe_schema.values():
        return dataframe_schema

    resolved_configs = _resolve_column_config(data_df, column_config_mapping)
    updated: dict[Any, ColumnDataKind] | None = None
    for col_name, kind in dataframe_schema.items():
        if kind != ColumnDataKind.EMPTY:
            continue
        type_config = resolved_configs.get(col_name, {}).get("type_config")
        if isinstance(type_config, Mapping):
            temporal_kind = _TEMPORAL_CONFIG_TO_KIND.get(type_config.get("type", ""))
            if temporal_kind is not None:
                if updated is None:
                    updated = dict(dataframe_schema)
                updated[col_name] = temporal_kind

    return updated if updated is not None else dataframe_schema


def _validate_edits_against_config(
    edits: DataEditorState,
    *,
    num_rows: Literal["fixed", "dynamic", "add", "delete"],
    data_df: pd.DataFrame,
    column_config_mapping: ColumnConfigMapping,
    dataframe_schema: DataframeSchema,
) -> None:
    """Enforce server-side ``num_rows``, row-position bounds, and disabled or
    read-only column rules before applying edits or invoking ``commit_edits``.
    """
    import pandas as pd

    if edits.added_rows and num_rows not in {"dynamic", "add"}:
        raise StreamlitAPIException(
            f"st.data_editor: Adding rows is not allowed when `num_rows={num_rows!r}`.",
            error_id="data-editor-commit-edits-disallowed-edit",
        )

    if edits.deleted_rows and num_rows not in {"dynamic", "delete"}:
        raise StreamlitAPIException(
            f"st.data_editor: Deleting rows is not allowed when `num_rows={num_rows!r}`.",
            error_id="data-editor-commit-edits-disallowed-edit",
        )

    n_rows = len(data_df)
    for row_pos in edits.edited_rows:
        if (
            not isinstance(row_pos, int)
            or isinstance(row_pos, bool)
            or not (0 <= row_pos < n_rows)
        ):
            raise StreamlitAPIException(
                f"st.data_editor: Edited row position `{row_pos!r}` is out of bounds "
                f"for table with {n_rows} rows.",
                error_id="data-editor-commit-edits-disallowed-edit",
            )

    for row_pos in edits.deleted_rows:
        if (
            not isinstance(row_pos, int)
            or isinstance(row_pos, bool)
            or not (0 <= row_pos < n_rows)
        ):
            raise StreamlitAPIException(
                f"st.data_editor: Deleted row position `{row_pos!r}` is out of bounds "
                f"for table with {n_rows} rows.",
                error_id="data-editor-commit-edits-disallowed-edit",
            )

    def _is_read_only_config(
        col_cfg: Mapping[str, Any], col_kind: ColumnDataKind | None
    ) -> bool:
        if col_cfg.get("disabled") is True:
            return True
        type_cfg = col_cfg.get("type_config")
        if isinstance(type_cfg, Mapping):
            col_type = type_cfg.get("type")
            if isinstance(col_type, str):
                return not is_editable_column_type(cast("Any", col_type))
        return col_kind is not None and col_kind not in _EDITABLE_COLUMN_DATA_KINDS

    resolved_configs = _resolve_column_config(data_df, column_config_mapping)
    disabled_column_defaults: dict[str, tuple[Any, dict[str, Any]]] = {}
    index_cfg = resolved_configs[INDEX_IDENTIFIER]
    if isinstance(data_df.index, pd.RangeIndex) or _is_read_only_config(
        index_cfg, dataframe_schema.get(INDEX_IDENTIFIER)
    ):
        disabled_column_defaults[INDEX_IDENTIFIER] = (
            index_cfg.get("default"),
            index_cfg,
        )

    for col_name in data_df.columns:
        col_cfg = resolved_configs[col_name]
        if _is_read_only_config(col_cfg, dataframe_schema.get(col_name)):
            disabled_column_defaults[col_name] = (col_cfg.get("default"), col_cfg)

    if not disabled_column_defaults:
        return

    for row_changes in edits.edited_rows.values():
        for col_name in row_changes:
            if col_name in disabled_column_defaults:
                raise StreamlitAPIException(
                    f"st.data_editor: Editing disabled column `{col_name}` is not allowed.",
                    error_id="data-editor-commit-edits-disallowed-edit",
                )

    for added_row in edits.added_rows:
        for col_name, value in added_row.items():
            if col_name in disabled_column_defaults and value is not None:
                default_val, col_cfg = disabled_column_defaults[col_name]
                if default_val is None or not _values_match_for_column(
                    value, default_val, dataframe_schema.get(col_name), col_cfg
                ):
                    raise StreamlitAPIException(
                        "st.data_editor: Setting values for disabled column "
                        f"`{col_name}` on added rows is not allowed.",
                        error_id="data-editor-commit-edits-disallowed-edit",
                    )


def _arrow_field_types_compatible(
    src_type: str,
    dst_type: str,
    *,
    allow_dst_null: bool = True,
) -> bool:
    """Return True if Arrow field types are identical or represent a compatible
    empty/null inference transition (such as empty object columns or empty
    list columns gaining or losing concrete element values).
    """
    if src_type == dst_type:
        return True
    if src_type == "null":
        return True
    if dst_type == "null" and allow_dst_null:
        return True
    for list_prefix in ("list<item: ", "large_list<item: "):
        if src_type.startswith(list_prefix) and dst_type.startswith(list_prefix):
            empty_list = f"{list_prefix}null>"
            if src_type == empty_list or (dst_type == empty_list and allow_dst_null):
                return True
    return False


def _validate_committed_dataframe(
    result: Any,
    *,
    source_df: pd.DataFrame,
    source_arrow_schema: pa.Schema,
    source_dataframe_schema: DataframeSchema,
    column_config_mapping: ColumnConfigMapping | None = None,
) -> tuple[pd.DataFrame, bytes]:
    """Validate that ``result`` returned by ``commit_edits`` is editing-compatible
    with the editor's baseline schema, and return it paired with its Arrow IPC bytes.
    """
    import pandas as pd
    import pyarrow as pa

    if not isinstance(result, pd.DataFrame):
        if inspect.iscoroutine(result):
            result.close()
        raise StreamlitAPIException(
            "st.data_editor: `commit_edits` must return a `pandas.DataFrame`, "
            f"got `{type(result).__name__}`.",
            error_id="data-editor-commit-edits-invalid-return-type",
        )

    if not _is_supported_index(result.index):
        raise StreamlitAPIException(
            "st.data_editor: `commit_edits` returned a DataFrame with an "
            f"unsupported index type `{type(result.index).__name__}`.",
            error_id="data-editor-commit-edits-incompatible-schema",
        )

    if isinstance(result.columns, pd.MultiIndex) or tuple(result.columns) != tuple(
        source_df.columns
    ):
        raise StreamlitAPIException(
            "st.data_editor: `commit_edits` must preserve the column names and "
            f"order. Expected `{list(source_df.columns)}`, got "
            f"`{list(result.columns)}`.",
            error_id="data-editor-commit-edits-incompatible-schema",
        )

    # On pandas 1.x, freshly created empty DataFrames (such as pd.read_sql() or
    # pd.DataFrame(columns=...)) use an implicit unnamed empty object Index
    # instead of RangeIndex(0, 0). Normalize that default index to match a
    # RangeIndex source without weakening checks on custom or named indexes.
    if isinstance(source_df.index, pd.RangeIndex) and _has_implicit_empty_default_index(
        result
    ):
        result = result.copy(deep=False)
        result.index = pd.RangeIndex(0, 0)

    if type(result.index) is not type(source_df.index):
        hint = (
            " If you deleted rows from a RangeIndex DataFrame, call "
            "`reset_index(drop=True)` before returning it."
            if isinstance(source_df.index, pd.RangeIndex)
            else ""
        )
        raise StreamlitAPIException(
            "st.data_editor: `commit_edits` must preserve the index type. "
            f"Expected `{type(source_df.index).__name__}`, got "
            f"`{type(result.index).__name__}`.{hint}",
            error_id="data-editor-commit-edits-incompatible-schema",
        )

    source_index_names = tuple((name is None, name) for name in source_df.index.names)
    result_index_names = tuple((name is None, name) for name in result.index.names)
    if (
        result.index.nlevels != source_df.index.nlevels
        or result_index_names != source_index_names
    ):
        raise StreamlitAPIException(
            "st.data_editor: `commit_edits` must preserve the index structure "
            f"and names. Expected `{list(source_df.index.names)}`, got "
            f"`{list(result.index.names)}`.",
            error_id="data-editor-commit-edits-incompatible-schema",
        )

    arrow_conversion_errors = dataframe_util.get_arrow_conversion_errors()
    try:
        committed_arrow_table = pa.Table.from_pandas(result)
    except arrow_conversion_errors as ex:
        raise StreamlitAPIException(
            "st.data_editor: `commit_edits` returned a DataFrame that cannot be "
            f"converted to an Arrow table: {ex}",
            error_id="data-editor-commit-edits-incompatible-schema",
        ) from ex

    def _is_untyped_source_field(field_name: str) -> bool:
        if field_name in source_df.columns:
            return bool(pd.api.types.is_object_dtype(source_df[field_name].dtype))
        if field_name == source_df.index.name or field_name.startswith(
            "__index_level_"
        ):
            return bool(pd.api.types.is_object_dtype(source_df.index.dtype))
        return False

    source_fields = [(f.name, str(f.type), f.nullable) for f in source_arrow_schema]
    committed_fields = [
        (f.name, str(f.type), f.nullable) for f in committed_arrow_table.schema
    ]
    fields_compatible = len(source_fields) == len(committed_fields) and all(
        src_name == dst_name
        and _arrow_field_types_compatible(
            src_type,
            dst_type,
            allow_dst_null=_is_untyped_source_field(src_name),
        )
        and (src_type == "null" or dst_type == "null" or src_nullable == dst_nullable)
        for (src_name, src_type, src_nullable), (
            dst_name,
            dst_type,
            dst_nullable,
        ) in zip(source_fields, committed_fields, strict=True)
    )
    if not fields_compatible:
        widened_int_to_float = len(source_fields) == len(committed_fields) and any(
            src_name == dst_name
            and src_type in _ARROW_INTEGER_TYPES
            and dst_type in _ARROW_FLOAT_TYPES
            for (src_name, src_type, _), (dst_name, dst_type, _) in zip(
                source_fields, committed_fields, strict=True
            )
        )
        hint = (
            " If an integer column widened to float after adding rows or clearing "
            "cells, use pandas nullable integer dtype (for example "
            "`dtype='Int64'`) or fill missing values and cast back before returning."
            if widened_int_to_float
            else ""
        )
        raise StreamlitAPIException(
            "st.data_editor: `commit_edits` must preserve the Arrow schema "
            "(field names, types, and nullability). "
            f"Expected `{source_fields}`, got `{committed_fields}`.{hint}",
            error_id="data-editor-commit-edits-incompatible-schema",
        )

    committed_dataframe_schema = determine_dataframe_schema(
        result, committed_arrow_table.schema
    )
    populated_empty_columns: list[str] = []
    kinds_compatible = set(committed_dataframe_schema) == set(source_dataframe_schema)
    if kinds_compatible:
        for col_name, src_kind in source_dataframe_schema.items():
            dst_kind = committed_dataframe_schema[col_name]
            if src_kind == ColumnDataKind.EMPTY:
                if dst_kind != ColumnDataKind.EMPTY:
                    populated_empty_columns.append(col_name)
            elif dst_kind == ColumnDataKind.EMPTY:
                # Only untyped object columns may collapse to EMPTY when all
                # values become None; explicitly typed columns (e.g. Int64)
                # must preserve their dtype even when all-null.
                if not (
                    col_name == INDEX_IDENTIFIER
                    and pd.api.types.is_object_dtype(source_df.index.dtype)
                ) and not (
                    col_name in source_df.columns
                    and pd.api.types.is_object_dtype(source_df[col_name].dtype)
                ):
                    kinds_compatible = False
                    break
            elif dst_kind != src_kind:
                kinds_compatible = False
                break

    if not kinds_compatible:
        raise StreamlitAPIException(
            "st.data_editor: `commit_edits` must preserve the column data kinds "
            "used by the editor.",
            error_id="data-editor-commit-edits-incompatible-schema",
        )

    if populated_empty_columns:
        for col_name in populated_empty_columns:
            if (
                col_name != INDEX_IDENTIFIER
                and col_name in result.columns
                and dataframe_util.determine_arrow_column_fix(
                    result[col_name], trial_conversion=False
                )
                is not None
            ):
                raise StreamlitAPIException(
                    f"st.data_editor: `commit_edits` populated column `{col_name}` "
                    "with values that are not directly editable in Arrow.",
                    error_id="data-editor-commit-edits-incompatible-schema",
                )
        if column_config_mapping is not None:
            _check_type_compatibilities(
                result,
                cast(
                    "ColumnConfigMapping",
                    _resolve_column_config(result, column_config_mapping),
                ),
                committed_dataframe_schema,
            )

    committed_arrow_bytes = dataframe_util.convert_arrow_table_to_arrow_bytes(
        committed_arrow_table
    )
    return result, committed_arrow_bytes


class DataEditorMixin:
    # Inner types are echoed. Runtime may convert row/column tuples to lists
    # (e.g. [(1, 2)] becomes list[list[int]]); that mismatch is pre-existing.
    @overload
    def data_editor(
        self,
        data: list[T],
        *,
        width: Width = "stretch",
        height: Height | Literal["auto"] = "auto",
        use_container_width: bool | None = None,
        hide_index: bool | None = None,
        column_order: Iterable[str] | None = None,
        column_config: ColumnConfigMappingInput | None = None,
        num_rows: Literal["fixed", "dynamic", "add", "delete"] = "fixed",
        disabled: bool | Iterable[str | int] = False,
        key: Key | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        row_height: int | None = None,
        placeholder: str | None = None,
        alt: str | None = None,
        commit_edits: Callable[
            [pd.DataFrame, pd.DataFrame, DataEditorState], pd.DataFrame
        ]
        | None = None,
    ) -> list[T]:
        pass

    @overload
    def data_editor(
        self,
        data: dict[str, T],
        *,
        width: Width = "stretch",
        height: Height | Literal["auto"] = "auto",
        use_container_width: bool | None = None,
        hide_index: bool | None = None,
        column_order: Iterable[str] | None = None,
        column_config: ColumnConfigMappingInput | None = None,
        num_rows: Literal["fixed", "dynamic", "add", "delete"] = "fixed",
        disabled: bool | Iterable[str | int] = False,
        key: Key | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        row_height: int | None = None,
        placeholder: str | None = None,
        alt: str | None = None,
        commit_edits: Callable[
            [pd.DataFrame, pd.DataFrame, DataEditorState], pd.DataFrame
        ]
        | None = None,
    ) -> dict[str, T]:
        pass

    @overload
    def data_editor(
        self,
        data: set[T],
        *,
        width: Width = "stretch",
        height: Height | Literal["auto"] = "auto",
        use_container_width: bool | None = None,
        hide_index: bool | None = None,
        column_order: Iterable[str] | None = None,
        column_config: ColumnConfigMappingInput | None = None,
        num_rows: Literal["fixed", "dynamic", "add", "delete"] = "fixed",
        disabled: bool | Iterable[str | int] = False,
        key: Key | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        row_height: int | None = None,
        placeholder: str | None = None,
        alt: str | None = None,
        commit_edits: Callable[
            [pd.DataFrame, pd.DataFrame, DataEditorState], pd.DataFrame
        ]
        | None = None,
    ) -> set[T]:
        pass

    @overload
    def data_editor(
        self,
        data: EditableData,
        *,
        width: Width = "stretch",
        height: Height | Literal["auto"] = "auto",
        use_container_width: bool | None = None,
        hide_index: bool | None = None,
        column_order: Iterable[str] | None = None,
        column_config: ColumnConfigMappingInput | None = None,
        num_rows: Literal["fixed", "dynamic", "add", "delete"] = "fixed",
        disabled: bool | Iterable[str | int] = False,
        key: Key | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        row_height: int | None = None,
        placeholder: str | None = None,
        alt: str | None = None,
        commit_edits: Callable[
            [pd.DataFrame, pd.DataFrame, DataEditorState], pd.DataFrame
        ]
        | None = None,
    ) -> EditableData:
        pass

    @overload
    def data_editor(
        self,
        data: Any,
        *,
        width: Width = "stretch",
        height: Height | Literal["auto"] = "auto",
        use_container_width: bool | None = None,
        hide_index: bool | None = None,
        column_order: Iterable[str] | None = None,
        column_config: ColumnConfigMappingInput | None = None,
        num_rows: Literal["fixed", "dynamic", "add", "delete"] = "fixed",
        disabled: bool | Iterable[str | int] = False,
        key: Key | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        row_height: int | None = None,
        placeholder: str | None = None,
        alt: str | None = None,
        commit_edits: Callable[
            [pd.DataFrame, pd.DataFrame, DataEditorState], pd.DataFrame
        ]
        | None = None,
    ) -> pd.DataFrame:
        pass

    @gather_metrics("data_editor")
    def data_editor(
        self,
        data: DataTypes,
        *,
        width: Width = "stretch",
        height: Height | Literal["auto"] = "auto",
        use_container_width: bool | None = None,
        hide_index: bool | None = None,
        column_order: Iterable[str] | None = None,
        column_config: ColumnConfigMappingInput | None = None,
        num_rows: Literal["fixed", "dynamic", "add", "delete"] = "fixed",
        disabled: bool | Iterable[str | int] = False,
        key: Key | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        row_height: int | None = None,
        placeholder: str | None = None,
        alt: str | None = None,
        commit_edits: Callable[
            [pd.DataFrame, pd.DataFrame, DataEditorState], pd.DataFrame
        ]
        | None = None,
    ) -> DataTypes:
        """Display a data editor widget.

        The data editor widget allows you to edit dataframes and many other data structures in a table-like UI.

        Parameters
        ----------
        data : Anything supported by st.dataframe
            The data to edit in the data editor.

            .. note::
                - Styles from ``pandas.Styler`` will only be applied to non-editable columns.
                - Text and number formatting from ``column_config`` always takes
                  precedence over text and number formatting from ``pandas.Styler``.
                - If your dataframe starts with an empty column, you should set
                  the column datatype in the underlying dataframe to ensure your
                  intended datatype, especially for integers versus floats.
                - Mixing data types within a column can make the column uneditable.
                - Additionally, the following data types are not yet supported for editing:
                  ``complex``, ``tuple``, ``bytes``, ``bytearray``,
                  ``memoryview``, ``dict``, ``set``, ``frozenset``,
                  ``fractions.Fraction``, ``pandas.Interval``, and
                  ``pandas.Period``.
                - Timedelta values are edited as a number of seconds.

        width : "stretch", "content", or int
            The width of the data editor. This can be one of the following:

            - ``"stretch"`` (default): The width of the editor matches the
              width of the parent container.
            - ``"content"``: The width of the editor matches the width of its
              content, but doesn't exceed the width of the parent container.
            - An integer specifying the width in pixels: The editor has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the editor matches the width
              of the parent container.

        height : "auto", "content", "stretch", or int
            The height of the data editor. This can be one of the following:

            - ``"auto"`` (default): Streamlit sets the height to show at most
              ten rows.
            - ``"content"``: The height of the editor matches the height of
              its content. The height is capped at 10,000 pixels to prevent
              performance issues with very large dataframes.
            - ``"stretch"``: The height of the editor expands to fill the
              available vertical space in its parent container. When multiple
              elements with stretch height are in the same vertical container,
              they share the available vertical space evenly. In a fixed-height
              container, or a stretch container that fills one, the editor
              keeps a minimum height that displays up to three rows and shrinks
              to the remaining space when that minimum fits. Otherwise, the
              editor uses its default height (at most ten rows) and still
              grows to match a taller sibling.
            - An integer specifying the height in pixels: The editor has a
              fixed height.

            Vertical scrolling within the editor is enabled when the height
            does not accommodate all rows.

        use_container_width : bool
            Whether to override ``width`` with the width of the parent
            container. If this is ``True`` (default), Streamlit sets the width
            of the data editor to match the width of the parent container. If
            this is ``False``, Streamlit sets the data editor's width according
            to ``width``.

            .. deprecated::
                ``use_container_width`` is deprecated and will be removed in a
                future release. For ``use_container_width=True``, use
                ``width="stretch"``.

        hide_index : bool or None
            Whether to hide the index column(s). If ``hide_index`` is ``None``
            (default), the visibility of index columns is automatically
            determined based on the data.

        column_order : Iterable[str] or None
            The ordered list of columns to display. If this is ``None``
            (default), Streamlit displays all columns in the order inherited
            from the underlying data structure. If this is a list, the
            indicated columns will display in the order they appear within the
            list. Columns may be omitted or repeated within the list.

            For example, ``column_order=("col2", "col1")`` will display
            ``"col2"`` first, followed by ``"col1"``, and will hide all other
            non-index columns.

            ``column_order`` does not accept positional column indices and
            can't move the index column(s).

            .. note::
                Columns omitted from ``column_order`` are hidden by default
                but can still be shown by the user via the column visibility
                menu in the table toolbar. If a column contains sensitive data
                that should not be exposed to the user, remove it from the
                data before passing it to the function.

        column_config : dict or None
            Configuration to customize how columns are displayed. If this is
            ``None`` (default), columns are styled based on the underlying data
            type of each column.

            Column configuration can modify column names, visibility, type,
            width, format, editing properties like min/max, and more. If this
            is a dictionary, the keys are column names (strings) and/or
            positional column indices (integers), and the values are one of the
            following:

            - ``None`` to hide the column. Hidden columns can still be shown
              by the user via the table toolbar.
            - A string to set the display label of the column.
            - One of the column types defined under ``st.column_config``. For
              example, to show a column as dollar amounts, use
              ``st.column_config.NumberColumn("Dollar values", format="$ %d")``.
              See more info on the available column types and config options
              `here <https://docs.streamlit.io/develop/api-reference/data/st.column_config>`_.

            To configure the index column(s), use ``"_index"`` as the column
            name, or use a positional column index where ``0`` refers to the
            first index column.

        num_rows : "fixed", "dynamic", "add", or "delete"
            Specifies if the user can add and/or delete rows in the data editor.

            - ``"fixed"`` (default): The user can't add or delete rows.
            - ``"dynamic"``: The user can add and delete rows, and column
              sorting is disabled.
            - ``"add"``: The user can only add rows (no deleting), and column
              sorting is disabled.
            - ``"delete"``: The user can only delete rows (no adding), and
              column sorting remains enabled.

        disabled : bool or Iterable[str | int]
            Controls the editing of columns. This can be one of the following:

            - ``False`` (default): All columns that support editing are editable.
            - ``True``: All columns are disabled for editing.
            - An Iterable of column names and/or positional indices: The
              specified columns are disabled for editing while the remaining
              columns are editable where supported. For example,
              ``disabled=["col1", "col2"]`` will disable editing for the
              columns named "col1" and "col2".

            To disable editing for the index column(s), use ``"_index"`` as the
            column name, or use a positional column index where ``0`` refers to
            the first index column.

        key : str, int, or None
            An optional string or integer to use as the unique key for
            the widget. If this is ``None`` (default), a key will be
            generated for the widget based on the values of the other
            parameters. No two widgets may have the same key.

            A key lets you access the widget's value via
            ``st.session_state[key]`` (read-only). For more details, see
            `Widget behavior
            <https://docs.streamlit.io/develop/concepts/architecture/widget-behavior>`_.

            The value in Session State is a ``DataEditorState`` object that
            describes the pending edits. To use this type in an annotation,
            import it from ``streamlit.typing``.

            Additionally, if ``key`` is provided, it will be used as a
            CSS class name prefixed with ``st-key-``.

            .. note::
                Assigning a key stabilizes the widget's identity and preserves
                edits across reruns when the data's *values* change. This
                applies only with ``num_rows="fixed"`` and only while the data's
                structure stays the same; edits reset when the columns, column
                types, row count, or index labels change. With ``commit_edits``,
                changes to row count, index labels, or column types alone do
                not reset a keyed editor. Changes to column names or
                order, index structure, disabled columns, or ``num_rows`` can
                still reset it. Pending edits refer to row positions, so keep
                the source row order unchanged while edits are pending. Omit
                ``key`` to reset all edits whenever the data changes.

        on_change : callable, "rerun", "ignore", or None
            How the data editor should respond to value changes. This controls
            whether or not Streamlit reruns the app when the user interacts
            with the data editor. ``on_change`` can be one of the following:

            - ``"rerun"`` (default): Streamlit will rerun the app when the
              user commits a cell edit (Enter, Tab, or leaving the cell),
              pastes, adds a row, deletes a row, or clears cell contents.
              Typing in an open cell editor does not rerun the app until the
              edit is committed.

            - ``"ignore"``: Streamlit will not rerun the app when the user
              commits an edit. The data editor still updates in the UI. The
              new value is available on the next rerun triggered by something
              else, such as another widget interaction. Ignored commits are
              held in the browser and are lost if the page is refreshed
              before that rerun. Inside ``st.form``, this has no effect: the
              form already defers all commits until submit.

            - A ``callable``: Streamlit will rerun the app and execute the
              ``callable`` as a callback function before the rest of the app.

            - ``None``: This is the same as ``on_change="rerun"``. This value
              exists for backwards compatibility and shouldn't be used.

        args : list or tuple
            An optional list or tuple of args to pass to the callback.

        kwargs : dict
            An optional dict of kwargs to pass to the callback.

        row_height : int or None
            The height of each row in the data editor in pixels. If ``row_height``
            is ``None`` (default), Streamlit will use a default row height,
            which fits one line of text.

        placeholder : str or None
            The text that should be shown for missing values. If this is
            ``None`` (default), missing values are displayed as "None". To
            leave a cell empty, use an empty string (``""``). Other common
            values are ``"null"``, ``"NaN"`` and ``"-"``.

        alt : str or None
            A short, plain-text accessible name for the data editor. If this is
            ``None`` (default), the grid has no element-level accessible name.
            Cell values remain available through the grid's own accessibility
            tree.

            An empty or whitespace-only string is treated the same as ``None``.

            Prefer naming what the data is (for example, "Editable customer
            list") rather than pasting cell contents. This is a short name
            for findability, not a full text alternative for the table.

        commit_edits : callable or None
            A function that saves, transforms, or rejects the user's pending
            edits. Streamlit calls it during the rerun triggered by an edit. If
            this is ``None`` (default), edits stay in widget state and are
            applied to the returned data on every rerun.

            The callback must have the signature
            ``(source_df, edited_df, edits) -> pd.DataFrame``:

            - ``source_df``: A normalized ``pandas.DataFrame`` copy of ``data``
              before Streamlit applies pending edits. Use ``source_df.iloc[pos]``
              to map positional row edits or deletions back to original row keys.
            - ``edited_df``: A ``pandas.DataFrame`` copy with all pending edits
              already applied.
            - ``edits``: The read-only ``DataEditorState`` describing pending
              ``edited_rows``, ``added_rows``, and ``deleted_rows`` (supporting
              both attribute and item access).

            Return an Arrow-serializable ``pandas.DataFrame`` with the same
            column names, order, and index structure. Preserve column types,
            except for compatible type inference when values are added to or
            removed from empty columns. Cell values, row count, and index
            labels may change. To preserve a ``RangeIndex`` after deleting
            rows, use
            ``edited_df.reset_index(drop=True).rename_axis(source_df.index.name)``.

            - On a valid return, Streamlit displays the returned DataFrame for
              the current render, clears pending edits in both Session State
              and the browser, and converts the result back to the original
              input format. To reject edits without writing, surface feedback
              (for example with ``st.toast``) and return ``source_df``.
            - The returned DataFrame is the baseline for the current render
              only; your callback remains responsible for persisting changes to
              ``st.session_state``, a database, or an invalidated cache.
              Streamlit validates the returned table but cannot roll back
              external writes. Write each batch atomically, and make retries
              safe if another rerun overlaps a save. Pass the last committed
              table as ``data`` while edits are pending. Reordering or
              replacing its rows can make an edit point to a different record.
            - If the callback raises an exception or returns an incompatible
              result, Streamlit preserves pending edits, displays the normal
              exception UI, and returns ``data`` unchanged from
              ``st.data_editor``. Calling ``st.stop()`` or ``st.rerun()``
              leaves edits pending; return the updated table after saving.
              Streamlit does not retry the callback on unrelated reruns; the
              user must make another edit to trigger it again.
            - While Streamlit commits an edit batch, it temporarily disables
              the editor until the matching full-script or fragment rerun
              finishes.

            .. note::
                ``commit_edits`` requires ``key`` and cannot be combined with
                ``on_change`` (callable or ``"ignore"``), ``args``, ``kwargs``,
                ``st.form``, ``pandas.Styler`` input, or async callbacks.

        Returns
        -------
        pandas.DataFrame, pandas.Series, pyarrow.Table, numpy.ndarray, list, set, tuple, or dict.
            The edited data. With ``commit_edits``, this is the DataFrame your
            callback returned, or ``data`` unchanged when no edit was committed
            in this rerun (including when the callback failed). The result uses
            the original input type when supported; otherwise it is a
            ``pandas.DataFrame``.

        Examples
        --------
        **Example 1: Basic usage**

        >>> import pandas as pd
        >>> import streamlit as st
        >>>
        >>> df = pd.DataFrame(
        >>>     [
        >>>         {"command": "st.selectbox", "rating": 4, "is_widget": True},
        >>>         {"command": "st.balloons", "rating": 5, "is_widget": False},
        >>>         {"command": "st.time_input", "rating": 3, "is_widget": True},
        >>>     ]
        >>> )
        >>> edited_df = st.data_editor(df)
        >>>
        >>> favorite_command = edited_df.loc[edited_df["rating"].idxmax()]["command"]
        >>> st.markdown(f"Your favorite command is **{favorite_command}** 🎈")

        .. output::
           https://doc-data-editor.streamlit.app/
           height: 350px

        **Example 2: Allowing users to add and delete rows**

        You can allow your users to add and delete rows by setting ``num_rows``
        to "dynamic":

        >>> import streamlit as st
        >>> import pandas as pd
        >>>
        >>> df = pd.DataFrame(
        >>>     [
        >>>         {"command": "st.selectbox", "rating": 4, "is_widget": True},
        >>>         {"command": "st.balloons", "rating": 5, "is_widget": False},
        >>>         {"command": "st.time_input", "rating": 3, "is_widget": True},
        >>>     ]
        >>> )
        >>> edited_df = st.data_editor(df, num_rows="dynamic")
        >>>
        >>> favorite_command = edited_df.loc[edited_df["rating"].idxmax()]["command"]
        >>> st.markdown(f"Your favorite command is **{favorite_command}** 🎈")

        .. output::
           https://doc-data-editor1.streamlit.app/
           height: 450px

        **Example 3: Data editor configuration**

        You can customize the data editor via ``column_config``, ``hide_index``,
        ``column_order``, or ``disabled``:

        >>> import pandas as pd
        >>> import streamlit as st
        >>>
        >>> df = pd.DataFrame(
        >>>     [
        >>>         {"command": "st.selectbox", "rating": 4, "is_widget": True},
        >>>         {"command": "st.balloons", "rating": 5, "is_widget": False},
        >>>         {"command": "st.time_input", "rating": 3, "is_widget": True},
        >>>     ]
        >>> )
        >>> edited_df = st.data_editor(
        >>>     df,
        >>>     column_config={
        >>>         "command": "Streamlit Command",
        >>>         "rating": st.column_config.NumberColumn(
        >>>             "Your rating",
        >>>             help="How much do you like this command (1-5)?",
        >>>             min_value=1,
        >>>             max_value=5,
        >>>             step=1,
        >>>             format="%d ⭐",
        >>>         ),
        >>>         "is_widget": "Widget ?",
        >>>     },
        >>>     disabled=["command", "is_widget"],
        >>>     hide_index=True,
        >>> )
        >>>
        >>> favorite_command = edited_df.loc[edited_df["rating"].idxmax()]["command"]
        >>> st.markdown(f"Your favorite command is **{favorite_command}** 🎈")


        .. output::
           https://doc-data-editor-config.streamlit.app/
           height: 350px

        **Example 4: Transactional write-back with ``commit_edits``**

        >>> import pandas as pd
        >>> import streamlit as st
        >>> from streamlit.typing import DataEditorState
        >>>
        >>> if "orders" not in st.session_state:
        >>>     st.session_state.orders = pd.DataFrame(
        >>>         {
        >>>             "item": ["Notebook", "Pen"],
        >>>             "amount": pd.Series([12, 3], dtype="Int64"),
        >>>         }
        >>>     )
        >>>
        >>> def save_orders(
        >>>     source_df: pd.DataFrame,
        >>>     edited_df: pd.DataFrame,
        >>>     edits: DataEditorState,
        >>> ) -> pd.DataFrame:
        >>>     if (edited_df["amount"] < 0).any():
        >>>         st.toast("Amounts can't be negative.", icon=":material/error:")
        >>>         return source_df
        >>>     committed = edited_df.reset_index(drop=True)
        >>>     st.session_state.orders = committed
        >>>     return committed
        >>>
        >>> st.data_editor(
        >>>     st.session_state.orders,
        >>>     key="orders_editor",
        >>>     num_rows="dynamic",
        >>>     commit_edits=save_orders,
        >>> )

        """
        # Lazy-loaded import
        import pandas as pd
        import pyarrow as pa

        key = to_key(key)
        on_change_callback = validate_on_change_mode(
            on_change,
            supported_modes=("rerun", "ignore"),
        )

        if commit_edits is not None:
            _validate_commit_edits_args(
                commit_edits=commit_edits,
                key=key,
                on_change=on_change,
                on_change_callback=on_change_callback,
                args=args,
                kwargs=kwargs,
                dg=self.dg,
                data=data,
            )

        validate_width(width, allow_content=True)
        validate_height(
            height,
            allow_content=True,
            allow_stretch=True,
            additional_allowed=["auto"],
        )

        check_widget_policies(
            self.dg,
            key,
            on_change_callback,
            default_value=None,
            writes_allowed=False,
        )

        if use_container_width is not None:
            show_deprecation_warning(
                make_deprecated_name_warning(
                    "use_container_width",
                    "width",
                    "2025-12-31",
                    "For `use_container_width=True`, use `width='stretch'`. "
                    "For `use_container_width=False`, use `width='content'`.",
                    include_st_prefix=False,
                ),
                show_in_browser=False,
            )
            if use_container_width:
                width = "stretch"
            elif not isinstance(width, int):
                width = "content"

        if column_order is not None:
            column_order = list(column_order)

        column_config_mapping: ColumnConfigMapping = {}

        data_format = dataframe_util.determine_data_format(data)
        if data_format == dataframe_util.DataFormat.UNKNOWN:
            raise StreamlitDataframeConversionError(
                f"The data type ({type(data).__name__}) or format is not supported by "
                "the data editor. Please convert your data into a Pandas Dataframe or "
                "another supported data format."
            )

        # The dataframe should always be a copy of the original data
        # since we will apply edits directly to it.
        data_df = dataframe_util.convert_anything_to_pandas_df(data, ensure_copy=True)

        # Older pandas versions (1.x) create empty DataFrames such as
        # pd.DataFrame(columns=[...]) with an unnamed empty object Index rather
        # than RangeIndex(0, 0). Normalize that implicit default index on pandas
        # 1.x in commit_edits mode so row additions, widget identity, and return
        # schema validation behave identically across pandas 1.x-3.x without
        # overriding an explicit empty object Index on pandas 2.x+.
        if (
            commit_edits is not None
            and dataframe_util.is_pandas_version_less_than("2.0.0")
            and _has_implicit_empty_default_index(data_df)
        ):
            data_df.index = pd.RangeIndex(0, 0)

        # Check if the index is supported.
        if not _is_supported_index(data_df.index):
            raise StreamlitAPIException(
                f"The type of the dataframe index - {type(data_df.index).__name__} - is not "
                "yet supported by the data editor.",
                error_id="data-editor-unsupported-index-type",
            )

        # Check if the column names are valid and unique.
        _check_column_names(data_df)

        processed_column_config, button_columns = extract_button_column_configs(
            column_config
        )

        # Convert the user provided column config into the frontend compatible format:
        column_config_mapping = process_config_mapping(processed_column_config)

        apply_data_specific_configs(column_config_mapping, data_format)

        # Fix the column headers to work correctly for data editing:
        _fix_column_headers(data_df)

        # Deactivate editing for columns that are not compatible with Arrow.
        # This has to run after the column headers are fixed, so that the column
        # config is keyed by the same names the frontend receives.
        # Columns that only a trial conversion can detect are left to the Arrow
        # serialization below: it fails on them anyway, and this way a dataframe
        # that serializes fine never pays for a trial conversion.
        _stringify_arrow_incompatible_columns(
            data_df, column_config_mapping, trial_conversion=False
        )

        has_range_index = isinstance(data_df.index, pd.RangeIndex)

        if not has_range_index:
            # If the index is not a range index, we will configure it as required
            # since the user is required to provide a (unique) value for editing.
            update_column_config(
                column_config_mapping, INDEX_IDENTIFIER, {"required": True}
            )
            if num_rows in {"dynamic", "add"} and hide_index is True:
                _LOGGER.warning(
                    "Setting `hide_index=True` in data editor with a non-range index will not have any effect "
                    "when `num_rows` is '%s'. It is required for the user to fill in index values for "
                    "adding new rows. To hide the index, make sure to set the DataFrame "
                    "index to a range index.",
                    num_rows,
                )

        if hide_index is None and has_range_index and num_rows in {"dynamic", "add"}:
            # Temporary workaround:
            # We hide range indices if num_rows allows adding rows.
            # since the current way of handling this index during editing is a
            # bit confusing. The user can still decide to show the index by
            # setting hide_index explicitly to False.
            hide_index = True

        if hide_index is not None:
            update_column_config(
                column_config_mapping, INDEX_IDENTIFIER, {"hidden": hide_index}
            )

        # If disabled not a boolean, we assume it is a list of columns to disable.
        # This gets translated into the columns configuration:
        if not isinstance(disabled, bool):
            disabled = list(disabled)
            for column in disabled:
                update_column_config(column_config_mapping, column, {"disabled": True})

        # Convert the dataframe to an arrow table which is used as the main
        # serialization format for sending the data to the frontend.
        # We also utilize the arrow schema to determine the data kinds of every column.
        arrow_conversion_errors = dataframe_util.get_arrow_conversion_errors()
        try:
            arrow_table = pa.Table.from_pandas(data_df)
        except arrow_conversion_errors as ex:
            # Log the traceback only at debug level because this expected
            # fallback can run on every rerun.
            _LOGGER.info(
                "The dataframe is not Arrow-compatible, so Arrow-incompatible "
                "columns are converted to read-only strings in the data editor. "
                "Conversion error: %s",
                ex,
                exc_info=_LOGGER.isEnabledFor(logging.DEBUG),
            )
            _stringify_arrow_incompatible_columns(
                data_df, column_config_mapping, trial_conversion=True
            )
            try:
                arrow_table = pa.Table.from_pandas(data_df)
            except arrow_conversion_errors as retry_ex:
                # The retry only stringifies columns, never the index: the data
                # editor identifies rows by their index values.
                raise StreamlitDataframeConversionError(
                    f"Unable to convert dataframe to Arrow table.\n{retry_ex}"
                ) from retry_ex

        # Determine the dataframe schema which is required for parsing edited values
        # and for checking type compatibilities.
        dataframe_schema = determine_dataframe_schema(data_df, arrow_table.schema)

        # Check if all configured column types are compatible with the underlying data.
        # Throws an exception if any of the configured types are incompatible.
        _check_type_compatibilities(data_df, column_config_mapping, dataframe_schema)

        arrow_bytes = dataframe_util.convert_arrow_table_to_arrow_bytes(arrow_table)

        # We want to do this as early as possible to avoid introducing nondeterminism,
        # but it isn't clear how much processing is needed to have the data in a
        # format that will hash consistently, so we do it late here to have it
        # as close as possible to how it used to be.
        ctx = get_script_run_ctx()
        # For keyed editors with a fixed number of rows or commit_edits, base
        # widget identity on the data schema (via a stable signature) instead of
        # the full data. With commit_edits, row counts, index values, and
        # column types may change across commits, so exclude them from the
        # signature as well.
        use_signature_identity = key is not None and (
            num_rows == "fixed" or commit_edits is not None
        )
        signature_kwargs: dict[str, str] = {}
        key_as_main_identity: bool | set[str] = False
        if use_signature_identity:
            key_as_main_identity = {"data_signature", "num_rows"}
            # Columns disabled via `column_config` (or auto-disabled for
            # arrow-incompatible types) are not part of the top-level `disabled`
            # argument, so we derive them from the resolved column config to
            # keep them part of the widget identity.
            disabled_columns = [
                column
                for column, config in column_config_mapping.items()
                if config.get("disabled") is True
            ]
            signature_kwargs["data_signature"] = _compute_data_editor_signature(
                data_df=data_df,
                data_format=data_format,
                arrow_schema=arrow_table.schema,
                dataframe_schema=dataframe_schema,
                disabled=disabled,
                disabled_columns=disabled_columns,
                include_row_count=commit_edits is None,
                include_index_values=commit_edits is None,
                include_column_types=commit_edits is None,
            )

        normalized_alt = normalize_alt(alt)

        element_id = compute_and_register_element_id(
            "data_editor",
            user_key=key,
            key_as_main_identity=key_as_main_identity,
            dg=self.dg,
            data=arrow_bytes,
            width=width,
            height=height,
            use_container_width=use_container_width,
            column_order=column_order,
            column_config_mapping=str(column_config_mapping),
            num_rows=num_rows,
            row_height=row_height,
            placeholder=placeholder,
            alt=normalized_alt,
            **signature_kwargs,
        )

        proto = DataframeProto()
        proto.id = element_id

        if normalized_alt is not None:
            proto.alt = normalized_alt

        if row_height:
            proto.row_height = row_height

        if column_order:
            proto.column_order[:] = column_order

        if placeholder is not None:
            proto.placeholder = placeholder

        # Only set disabled to true if it is actually true
        # It can also be a list of columns, which should result in false here.
        proto.disabled = disabled is True

        if num_rows == "dynamic":
            proto.editing_mode = DataframeProto.EditingMode.DYNAMIC
        elif num_rows == "add":
            proto.editing_mode = DataframeProto.EditingMode.ADD_ONLY
        elif num_rows == "delete":
            proto.editing_mode = DataframeProto.EditingMode.DELETE_ONLY
        else:
            proto.editing_mode = DataframeProto.EditingMode.FIXED

        proto.form_id = current_form_id(self.dg)

        if dataframe_util.is_pandas_styler(data):
            # Pandas styler will only work for non-editable/disabled columns.
            # Get first 10 chars of content hash of the key or delta path as styler uuid
            # and set it as styler uuid.
            # We are only using the first 10 chars to keep the uuid short since
            # it will be used for all the cells in the dataframe. Therefore, this
            # might have a significant impact on the message size. 10 chars
            # should be good enough to avoid  potential collisions in this case.
            # Even on collisions, there should not be a big issue with the
            # rendering in the data editor.
            styler_uuid = calc_hash(key or self.dg._get_delta_path_str())[:10]
            data.set_uuid(styler_uuid)  # ty: ignore[not-callable, missing-attribute]
            marshall_styler(proto.arrow_data, data, styler_uuid)

        proto.arrow_data.data = arrow_bytes

        marshall_column_config(proto, column_config_mapping)

        # Skip registration when the entire data_editor is disabled (disabled=True)
        # since button-column clicks should not fire in that case.
        if disabled is not True:
            register_button_column_widgets(
                dg=self.dg,
                proto=proto,
                button_columns=button_columns,
                ctx=ctx,
            )

        # Create layout configuration
        # For height, only include it in LayoutConfig if it's not "auto"
        # "auto" is the default behavior and doesn't need to be sent
        layout_config = LayoutConfig(
            width=width, height=height if height != "auto" else None
        )

        serde = DataEditorSerde()

        if isinstance(on_change, str) and on_change == "ignore":
            proto.ignore_rerun = True

        proto.disable_on_edit = commit_edits is not None

        widget_state = register_widget(
            proto.id,
            on_change_handler=on_change_callback,
            args=args,
            kwargs=kwargs,
            deserializer=serde.deserialize,
            serializer=serde.serialize,
            ctx=ctx,
            value_type="string_value",
            # `disabled` may be a list of column names for partial disabling;
            # only enforce server-side when the entire editor is disabled.
            disabled=disabled is True,
            # Normalize staged edit dicts (e.g. AppTest at.session_state[key]
            # assignments) into DataEditorState while leaving unrelated values
            # on reused keys untouched.
            presenter=_present_data_editor_state,
            track_incoming_changes=commit_edits is not None,
        )

        edits = _ensure_data_editor_state(widget_state.value)
        baseline_df = data_df
        result_df = baseline_df

        def _build_agent_props(target_dg: DeltaGenerator) -> str | None:
            if not agent_spec.is_recording():
                return None
            # st.dataframe and st.data_editor share this proto. The schema and
            # row preview are derived facts about the payload, not command
            # parameters.
            return agent_spec.element(
                "data_editor",
                key=proto.id or None,
                data_builder=lambda: agent_data.arrow(
                    proto.arrow_data.data,
                    coordinates=target_dg._get_write_delta_path_str(),
                ),
                # A browser user can edit the table. This API only reports it.
                # Kept even when the app locks the editor: unlike a chart
                # without selections, it is still an editor, and a rejection
                # should say this API does not accept the edit.
                support="action_unsupported",
                column_config=described_column_config(column_config_mapping),
                column_order=list(proto.column_order) or None,
                hide_index=described_hide_index(column_config_mapping),
                num_rows=num_rows,
                # A bool locks or unlocks the whole editor. False is reported:
                # omitting it would look like a column list, which is already
                # applied to column_config and left out here.
                disabled=disabled if isinstance(disabled, bool) else None,
                on_change="ignore" if on_change == "ignore" else "rerun",
                # The text shown for missing values, which the preview reports
                # as null.
                placeholder=placeholder,
                alt=normalized_alt,
            )

        converted_result: Any = None
        has_converted_result = False

        if (
            commit_edits is not None
            and disabled is not True
            and widget_state.incoming_value_changed
            and _has_pending_edits(edits)
        ):
            # Capture the exact incoming wire bytes, submission token, and an
            # unmodified copy of edits before running commit_edits so
            # reset_widget_value can compare-and-clear even if the callback
            # mutates edits.added_rows or edits.deleted_rows in place.
            batch_wire_bytes = (
                ctx.session_state.get_incoming_widget_wire_bytes(proto.id)
                if ctx is not None
                else None
            )
            submission_id, last_cleared_submission_id = _extract_submission_metadata(
                batch_wire_bytes
            )
            expected_edits = copy.deepcopy(edits)

            # Render the editor before calling commit_edits so it keeps its
            # position on the page even if the callback raises, stops, or
            # renders its own feedback (such as st.warning).
            editor_dg = self.dg._enqueue(
                "dataframe",
                proto,
                layout_config=layout_config,
                agent_props=_build_agent_props(self.dg),
            )
            # Reject submissions built on top of an earlier committed batch
            # whose clear delta never reached the browser (for example, when
            # fastReruns unlocked the editor before a slow delete finished).
            # If the browser echoes the pending clear token in
            # _last_cleared_submission_id, it has already applied that clear
            # (e.g. before a premature st.stop() or unrelated fragment run).
            unacked_clear_token = (
                ctx.session_state.get_pending_widget_reset_token(proto.id)
                if ctx is not None
                else None
            )
            if (
                ctx is not None
                and unacked_clear_token
                and last_cleared_submission_id == unacked_clear_token
            ):
                ctx.session_state.acknowledge_widget_reset_token(
                    proto.id, unacked_clear_token
                )
                unacked_clear_token = None

            if (
                ctx is not None
                and unacked_clear_token
                and unacked_clear_token != submission_id
            ):
                effective_reset_token = submission_id or unacked_clear_token
                if ctx.session_state.claim_widget_change(proto.id):
                    ctx.session_state.release_widget_change_claim(proto.id)
                ctx.session_state.reset_widget_value(
                    proto.id,
                    _empty_data_editor_state(),
                    expected_value=expected_edits,
                    expected_wire_bytes=batch_wire_bytes,
                    reset_token=effective_reset_token,
                )
                proto.clear_editing_state = True
                if effective_reset_token:
                    proto.cleared_submission_id = effective_reset_token
                editor_dg._enqueue(
                    "dataframe",
                    proto,
                    layout_config=layout_config,
                    has_one_shot_effect=True,
                    agent_props=_build_agent_props(editor_dg),
                )
                ctx.session_state.record_emitted_widget_reset(
                    proto.id, effective_reset_token
                )
                handle_user_script_exception(
                    StreamlitAPIException(
                        "st.data_editor: An earlier edit batch finished saving "
                        "before the table refreshed, so pending edits were cleared "
                        "to prevent replaying stale changes. Please re-apply your "
                        "latest edit.",
                        error_id="data-editor-commit-edits-stale-batch",
                    ),
                    ctx.on_script_error,
                )
            else:
                # Atomically claim the incoming change after the initial enqueue's
                # yield point so:
                # - a fastReruns StopException hitting _enqueue leaves the batch
                #   eligible for the replacement run,
                # - two concurrent fastReruns runners can never both invoke
                #   commit_edits for the same batch, and
                # - a failure inside commit_edits will never auto-retry.
                claimed = (
                    ctx.session_state.claim_widget_change(proto.id)
                    if ctx is not None
                    else True
                )
                if claimed:
                    try:
                        try:
                            effective_schema = _resolve_empty_temporal_schema(
                                dataframe_schema, column_config_mapping, baseline_df
                            )
                            _validate_edits_against_config(
                                edits,
                                num_rows=num_rows,
                                data_df=baseline_df,
                                column_config_mapping=column_config_mapping,
                                dataframe_schema=effective_schema,
                            )
                            edited_df = _apply_dataframe_edits(
                                _deepcopy_mutable_cells(baseline_df),
                                edits,
                                effective_schema,
                                delete_by_position=True,
                                strict=True,
                            )
                            committed = commit_edits(
                                _deepcopy_mutable_cells(baseline_df), edited_df, edits
                            )
                            validated_df, committed_arrow_bytes = (
                                _validate_committed_dataframe(
                                    committed,
                                    source_df=baseline_df,
                                    source_arrow_schema=arrow_table.schema,
                                    source_dataframe_schema=dataframe_schema,
                                    column_config_mapping=column_config_mapping,
                                )
                            )
                            converted_result = (
                                dataframe_util.convert_pandas_df_to_data_format(
                                    validated_df, data_format
                                )
                            )
                            has_converted_result = True
                        except Exception as ex:
                            # Keep pending edits, show the error, and return data unchanged.
                            handle_user_script_exception(
                                ex, ctx.on_script_error if ctx is not None else None
                            )
                        else:
                            reset_succeeded = (
                                ctx.session_state.reset_widget_value(
                                    proto.id,
                                    _empty_data_editor_state(),
                                    expected_value=expected_edits,
                                    expected_wire_bytes=batch_wire_bytes,
                                    reset_token=submission_id,
                                )
                                if ctx is not None
                                else True
                            )
                            if reset_succeeded:
                                proto.arrow_data.data = committed_arrow_bytes
                                proto.clear_editing_state = True
                                if submission_id:
                                    proto.cleared_submission_id = submission_id
                                result_df = validated_df
                                # Overwrite the editor rendered above with the committed data
                                # and tell the browser to drop its pending edits.
                                editor_dg._enqueue(
                                    "dataframe",
                                    proto,
                                    layout_config=layout_config,
                                    has_one_shot_effect=True,
                                    agent_props=_build_agent_props(editor_dg),
                                )
                                if ctx is not None:
                                    ctx.session_state.record_emitted_widget_reset(
                                        proto.id, submission_id
                                    )
                            else:
                                has_converted_result = False
                    finally:
                        if ctx is not None:
                            ctx.session_state.release_widget_change_claim(proto.id)
                elif ctx is not None:
                    # Another concurrent runner already claimed this batch. If it
                    # already finished and armed a pending reset, emit the clear on
                    # this replacement run so the browser drops the committed edits.
                    pending_clear_token = (
                        ctx.session_state.get_pending_widget_reset_token(proto.id)
                    )
                    if pending_clear_token is not None:
                        proto.clear_editing_state = True
                        if pending_clear_token:
                            proto.cleared_submission_id = pending_clear_token
                        editor_dg._enqueue(
                            "dataframe",
                            proto,
                            layout_config=layout_config,
                            has_one_shot_effect=True,
                            agent_props=_build_agent_props(editor_dg),
                        )
                        ctx.session_state.record_emitted_widget_reset(
                            proto.id, pending_clear_token
                        )
                    elif ctx.session_state.is_widget_change_in_flight(proto.id):
                        handle_user_script_exception(
                            StreamlitAPIException(
                                "st.data_editor: A previous save is still in "
                                "progress for this table. Wait for it to finish "
                                "before submitting more edits.",
                                error_id="data-editor-commit-edits-save-in-progress",
                            ),
                            ctx.on_script_error,
                        )
        else:
            if commit_edits is None:
                result_df = _apply_dataframe_edits(baseline_df, edits, dataframe_schema)
            pending_clear_token = (
                ctx.session_state.get_pending_widget_reset_token(proto.id)
                if commit_edits is not None and ctx is not None
                else None
            )
            pending_clear = pending_clear_token is not None
            if pending_clear:
                proto.clear_editing_state = True
                if pending_clear_token:
                    proto.cleared_submission_id = pending_clear_token
            self.dg._enqueue(
                "dataframe",
                proto,
                layout_config=layout_config,
                has_one_shot_effect=pending_clear,
                agent_props=_build_agent_props(self.dg),
            )
            if pending_clear and ctx is not None and pending_clear_token is not None:
                ctx.session_state.record_emitted_widget_reset(
                    proto.id, pending_clear_token
                )

        if has_converted_result:
            return converted_result
        return dataframe_util.convert_pandas_df_to_data_format(result_df, data_format)

    @property
    def dg(self) -> DeltaGenerator:
        """The associated DeltaGenerator."""
        return cast("DeltaGenerator", self)
