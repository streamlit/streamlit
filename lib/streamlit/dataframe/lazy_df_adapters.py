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

"""Native lazy adapters for unevaluated data objects.

These adapters let ``st.dataframe`` render unevaluated objects lazily without
materializing the full dataset up front. Each adapter normalizes its backend to
the internal :class:`~streamlit.dataframe.lazy_df_source.DataframeSource` protocol.

Available adapters:
- Polars ``LazyFrame``: ``.slice(offset, limit).collect()`` per chunk.
- Snowpark ``DataFrame`` / ``Table``: queries chunks with ``ORDER BY`` and
  ``LIMIT/OFFSET``.

Adapters use optional detection only and never require new dependencies.
"""

from __future__ import annotations

import threading
from contextlib import nullcontext
from typing import TYPE_CHECKING, Any, Final
from weakref import WeakKeyDictionary

from streamlit import dataframe_util
from streamlit.dataframe.lazy_df_source import DEFAULT_PAGE_SIZE, AccessMode
from streamlit.logger import get_logger

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

    import pyarrow as pa

    from streamlit.dataframe.lazy_df_source import DataframeSource, SortSpec

_LOGGER: Final = get_logger(__name__)

# Serialize queries per non-thread-safe Snowpark session while letting
# independent and thread-safe sessions run concurrently. Weak keys avoid
# pinning sessions in memory, and the fallback lock covers sessions that
# cannot be weak-referenced.
_SNOWPARK_SESSION_LOCKS: Final[WeakKeyDictionary[object, threading.Lock]] = (
    WeakKeyDictionary()
)
_SNOWPARK_SESSION_LOCKS_GUARD: Final = threading.Lock()
_SNOWPARK_FALLBACK_QUERY_LOCK: Final = threading.Lock()

# Snowpark datatype class names that Snowflake cannot include in an ORDER BY
# clause. Excluding them proactively from tiebreaker columns avoids paying for
# a guaranteed failed compilation round-trip on every render.
_UNORDERABLE_SNOWPARK_TYPES: Final[frozenset[str]] = frozenset(
    {
        "GeographyType",
        "GeometryType",
        "ArrayType",
        "MapType",
        "StructType",
        "VectorType",
    }
)

# Exception class names that indicate a transport, session, or fetch failure
# rather than an ORDER BY compatibility failure. These fail fast instead of
# retrying with a weaker ordering or disabling deterministic tiebreakers.
_NON_ORDERING_EXCEPTION_NAMES: Final[frozenset[str]] = frozenset(
    {
        "SnowparkSessionException",
        "SnowparkFetchDataException",
        "OperationalError",
        "InterfaceError",
    }
)


def _get_snowpark_query_lock(
    snowpark_df: object,
) -> AbstractContextManager[object]:
    """Return a context manager serializing queries on non-thread-safe sessions."""
    session = getattr(snowpark_df, "session", None)
    if session is None:
        # Older Snowpark releases only exposed the private ``_session``
        # attribute.
        session = getattr(snowpark_df, "_session", None)
    if session is None:
        return _SNOWPARK_FALLBACK_QUERY_LOCK

    # Skip client-side locking on thread-safe sessions so shared sessions (such
    # as Streamlit in Snowflake's ``get_active_session()``) do not block other
    # viewers. Snowpark >= 1.24 sets this flag on ``session._conn`` (see
    # ``connections/query_telemetry.py``).
    server_connection = getattr(session, "_conn", None)
    if getattr(server_connection, "_thread_safe_session_enabled", False) is True:
        return nullcontext()

    with _SNOWPARK_SESSION_LOCKS_GUARD:
        try:
            query_lock = _SNOWPARK_SESSION_LOCKS.get(session)
            if query_lock is None:
                query_lock = threading.Lock()
                _SNOWPARK_SESSION_LOCKS[session] = query_lock
            return query_lock
        except TypeError:
            # WeakKeyDictionary requires weak-referenceable, hashable keys.
            return _SNOWPARK_FALLBACK_QUERY_LOCK


def _is_non_ordering_error(ex: Exception) -> bool:
    """Return ``True`` when ``ex`` clearly reflects a non-ordering failure."""
    # OSError covers TimeoutError, ConnectionError, and PermissionError;
    # TypeError covers signature mismatches (e.g. older Snowpark without
    # ``limit(..., offset=...)``).
    return (
        isinstance(ex, (OSError, TypeError))
        or type(ex).__name__ in _NON_ORDERING_EXCEPTION_NAMES
    )


def _has_top_level_order_by(sql: str) -> bool:
    """Return ``True`` if ``sql`` has a top-level ``ORDER BY`` clause."""
    depth = 0
    i = 0
    n = len(sql)
    prev_word = ""

    while i < n:
        ch = sql[i]

        # Skip single-quoted string literals (including '' and \' escapes) and
        # double-quoted identifiers (including "" escapes).
        if ch in {"'", '"'}:
            i += 1
            while i < n:
                if ch == "'" and sql[i] == "\\":
                    i += 2
                    continue
                if sql[i] == ch:
                    i += 1
                    if i < n and sql[i] == ch:
                        i += 1
                        continue
                    break
                i += 1
            if depth == 0:
                prev_word = ""
            continue

        # Skip SQL line comments (-- ...).
        if sql.startswith("--", i):
            newline = sql.find("\n", i + 2)
            i = n if newline == -1 else newline + 1
            continue

        # Skip SQL block comments (/* ... */).
        if sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue

        if ch == "(":
            depth += 1
            i += 1
            continue

        if ch == ")":
            depth = max(0, depth - 1)
            i += 1
            if depth == 0:
                prev_word = ""
            continue

        if ch.isalpha() or ch == "_":
            start = i
            i += 1
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
            if depth == 0:
                word = sql[start:i].upper()
                if prev_word == "ORDER" and word == "BY":
                    return True
                prev_word = word
            continue

        if not ch.isspace() and depth == 0:
            prev_word = ""
        i += 1

    return False


def _has_existing_ordering(snowpark_df: object) -> bool:
    """Return ``True`` if ``snowpark_df`` already defines a top-level ordering."""
    plan = getattr(snowpark_df, "_plan", None)
    source_plan = getattr(plan, "source_plan", None)
    if type(source_plan).__name__ == "Sort":
        return True

    try:
        # Snowpark compiles the logical plan lazily when reading ``queries``;
        # treat compilation failures as unknown ordering.
        queries = getattr(snowpark_df, "queries", None)
    except Exception:
        return False

    if isinstance(queries, dict):
        sql_list = queries.get("queries")
        if isinstance(sql_list, (list, tuple)) and sql_list:
            # Preceding statements are setup DDL (e.g. temp tables); the final
            # statement is the SELECT that produces rows.
            return _has_top_level_order_by(str(sql_list[-1]))

    return False


def _snowpark_datatype_to_arrow(datatype: object) -> pa.DataType | None:
    """Map a Snowpark field datatype object to a stable Arrow type, if known."""
    import pyarrow as pa

    match type(datatype).__name__:
        case "ByteType" | "ShortType" | "IntegerType" | "LongType":
            return pa.int64()
        case "FloatType" | "DoubleType":
            return pa.float64()
        case "DecimalType":
            return pa.int64() if getattr(datatype, "scale", 0) == 0 else pa.float64()
        case "BooleanType":
            return pa.bool_()
        case (
            "StringType"
            | "VariantType"
            | "ArrayType"
            | "MapType"
            | "StructType"
            | "GeographyType"
            | "GeometryType"
        ):
            return pa.string()
        case "BinaryType":
            return pa.binary()
        case "DateType":
            return pa.date32()
        case "TimeType":
            return pa.time64("us")
        case "TimestampType":
            # Snowflake defaults to nanosecond precision and Snowpark's
            # ``to_pandas()`` emits ``datetime64[ns]``. Skip timezone-aware
            # timestamps (LTZ/TZ) because ``TimestampType`` does not carry the
            # concrete timezone name needed for an Arrow ``tz`` parameter.
            tz = getattr(datatype, "tz", None)
            tz_value = str(getattr(tz, "value", tz)).lower() if tz is not None else ""
            if tz_value in {"", "default", "ntz"}:
                return pa.timestamp("ns")
            return None
        case _:
            return None


def _stabilize_snowpark_table(
    table: pa.Table, snowpark_fields: list[Any] | None
) -> pa.Table:
    """Stabilize first-chunk Arrow types so later Snowpark chunks cast cleanly.

    Snowpark's ``to_pandas()`` dynamically picks narrow integer dtypes
    (``int8``/``int16``/``int32``) per batch and produces all-``None`` object
    columns (``pa.null()``) when a column is empty in the first chunk. Widening
    narrow numeric types and resolving ``pa.null()`` columns from Snowpark's
    schema keeps the canonical schema compatible with later chunks.
    """
    import pyarrow as pa

    # Drop pandas schema metadata so the frontend reads the stabilized Arrow
    # field types directly instead of stale first-chunk pandas dtypes (such as
    # ``empty`` or ``int8``).
    table = table.replace_schema_metadata(None)

    fields: list[pa.Field[Any]] = []
    changed = False
    for idx, field in enumerate(table.schema):
        target_type: pa.DataType | None = None
        if pa.types.is_signed_integer(field.type) and field.type != pa.int64():
            target_type = pa.int64()
        elif pa.types.is_unsigned_integer(field.type) and field.type != pa.uint64():
            target_type = pa.uint64()
        elif pa.types.is_float16(field.type) or pa.types.is_float32(field.type):
            target_type = pa.float64()
        elif pa.types.is_decimal128(field.type) and field.type.precision < 38:
            target_type = pa.decimal128(38, field.type.scale)
        elif (
            pa.types.is_null(field.type)
            and snowpark_fields is not None
            and idx < len(snowpark_fields)
        ):
            target_type = _snowpark_datatype_to_arrow(
                getattr(snowpark_fields[idx], "datatype", None)
            )

        if target_type is not None:
            fields.append(field.with_type(target_type))
            changed = True
        else:
            fields.append(field)

    if not changed:
        return table

    canonical_schema = pa.schema(fields)
    try:
        return table.cast(canonical_schema)
    except Exception as ex:
        _LOGGER.warning(
            "Could not stabilize Snowpark initial chunk schema; "
            "keeping inferred chunk schema.",
            exc_info=ex,
        )
        return table


def try_create_native_source(data: object) -> DataframeSource | None:
    """Return a native lazy adapter for ``data``, or ``None`` if unsupported."""
    if dataframe_util.is_polars_lazyframe(data):
        return PolarsLazyFrameSource(data)
    if dataframe_util.is_snowpark_data_object(data):
        return SnowparkDataframeSource(data)
    return None


def _align_to_schema(table: pa.Table, schema: pa.Schema) -> pa.Table:
    """Cast/reorder ``table`` to match ``schema`` so all chunks are consistent.

    Returns the original table if it already matches or if casting fails.
    """
    if table.schema.equals(schema, check_metadata=False):
        return table
    try:
        # Reorder uniquely named columns to the canonical schema order before
        # casting. Skip reordering when names contain duplicates because
        # ``Table.select`` rejects ambiguous field references.
        if (
            len(set(schema.names)) == len(schema.names)
            and set(table.column_names) == set(schema.names)
            and table.column_names != schema.names
        ):
            table = table.select(schema.names)
        return table.cast(schema)
    except Exception as ex:
        _LOGGER.warning(
            "Could not align lazy dataframe chunk to the canonical schema; "
            "serving the chunk as-is.",
            exc_info=ex,
        )
        return table


class PolarsLazyFrameSource:
    """Lazy source backed by a Polars ``LazyFrame``."""

    def __init__(self, lazy_frame: object) -> None:
        # Typed as Any because Polars is an optional dependency without stubs in
        # the type-checking environment.
        self._lf: Any = lazy_frame
        self._row_count: int | None = None
        self._schema: pa.Schema | None = None
        # Guards the lazily-initialized properties below. Chunk requests run in
        # worker threads (asyncio.to_thread), so concurrent first accesses could
        # otherwise both run the full Polars query.
        self._lock = threading.Lock()

    @property
    def row_count(self) -> int:
        if self._row_count is None:
            import polars as pl

            with self._lock:
                if self._row_count is None:
                    self._row_count = int(self._lf.select(pl.len()).collect().item())
        return self._row_count

    @property
    def schema(self) -> pa.Schema:
        if self._schema is None:
            with self._lock:
                if self._schema is None:
                    # Collecting zero rows is cheap and yields the full Arrow
                    # schema without materializing data.
                    self._schema = self._lf.head(0).collect().to_arrow().schema
        return self._schema

    @property
    def sortable(self) -> bool:
        return True

    @property
    def access_mode(self) -> AccessMode:
        return AccessMode.RANDOM_ACCESS

    # Temporary column used as a deterministic tiebreaker when sorting. The
    # name is unlikely to collide with a real column and is dropped before the
    # chunk is returned.
    _ROW_INDEX_COLUMN: Final = "__streamlit_lazy_row_index__"

    def load_rows(
        self,
        offset: int,
        limit: int,
        *,
        sort: SortSpec | None = None,
    ) -> pa.Table:
        frame = self._lf
        if sort is not None and sort.column in self.schema.names:
            # Polars' sort is not stable (``maintain_order=False``), so with
            # duplicate values in the sort column, offset pagination across
            # separate chunk requests could return duplicate or skipped rows.
            # Add a synthetic row index as a deterministic tiebreaker (then drop
            # it) so the row order is total and stable across requests. A row
            # index avoids ordering by every column, which could fail for
            # unorderable column types (e.g. nested/struct columns).
            row_index_column = self._ROW_INDEX_COLUMN
            while row_index_column in self.schema.names:
                row_index_column = f"_{row_index_column}"
            with_row_index = getattr(frame, "with_row_index", None)
            if with_row_index is not None:
                frame = with_row_index(row_index_column)
            else:
                # `with_row_index` was introduced in Polars 0.20.4. Older
                # supported versions expose the same behavior as `with_row_count`.
                frame = frame.with_row_count(row_index_column)
            frame = frame.sort(
                [sort.column, row_index_column],
                descending=[sort.descending, False],
            ).drop(row_index_column)
        chunk = frame.slice(max(0, offset), max(0, limit)).collect()
        return _align_to_schema(chunk.to_arrow(), self.schema)


class SnowparkDataframeSource:
    """Lazy source backed by a Snowpark ``DataFrame`` or ``Table``.

    Fetches row ranges using ``ORDER BY`` with ``LIMIT/OFFSET``. Deep offsets
    require Snowflake to scan skipped rows, so this supports browsing rather
    than fast arbitrary random access.

    When the Snowpark query already defines a top-level ``ORDER BY``, unsorted
    pagination preserves it. Otherwise, chunks order by all orderable columns
    for deterministic pagination, degrading to a less strict ordering if
    Snowflake rejects an unorderable column type (such as ``GEOGRAPHY`` or
    ``GEOMETRY``).
    """

    # Warn when a chunk offset gets deep enough that Snowflake must skip many
    # rows before the requested window.
    _DEEP_OFFSET_WARNING_THRESHOLD: Final = 100_000

    def __init__(self, snowpark_df: object) -> None:
        # Typed as Any because Snowpark is an optional dependency without stubs
        # in the type-checking environment.
        self._df: Any = snowpark_df
        self._row_count: int | None = None
        self._schema: pa.Schema | None = None
        # Cache the first page fetched during schema resolution to avoid re-querying it.
        self._initial_table: pa.Table | None = None
        # Cached immutable metadata resolved once from ``self._df``.
        self._column_names: list[str] | None = None
        self._snowpark_fields: list[Any] | None = None
        self._orderable_columns: list[str] = []
        self._has_user_ordering = False
        self._warned_deep_offset = False
        # Whether ordering by all orderable tiebreaker columns works for this
        # dataframe. Set to False on the first tiebreaker ordering failure so
        # later chunks skip the known-bad query instead of retrying (and
        # re-logging) it on every page.
        self._tiebreaker_ordering_enabled = True
        # Separate locks keep initialization independent and enforce a strict
        # lock hierarchy (init locks -> ``_metadata_lock`` -> ``_query_lock``;
        # ``_flag_lock`` is leaf-only and never held across I/O).
        self._row_count_lock = threading.Lock()
        self._schema_lock = threading.Lock()
        self._metadata_lock = threading.Lock()
        self._flag_lock = threading.Lock()
        self._query_lock = _get_snowpark_query_lock(snowpark_df)

    @property
    def row_count(self) -> int:
        if self._row_count is None:
            with self._row_count_lock:
                if self._row_count is None:
                    with self._query_lock:
                        self._row_count = int(self._df.count())
        return self._row_count

    @property
    def schema(self) -> pa.Schema:
        if self._schema is None:
            with self._schema_lock:
                if self._schema is None:
                    # Loading (and caching) the first page also derives a stable
                    # Arrow schema and avoids a second query on the initial
                    # render.
                    raw_table = self._query_chunk(0, DEFAULT_PAGE_SIZE, sort=None)
                    initial_table = _stabilize_snowpark_table(
                        raw_table, self._snowpark_fields
                    )
                    self._initial_table = initial_table
                    self._schema = initial_table.schema
        return self._schema

    @property
    def sortable(self) -> bool:
        return True

    @property
    def access_mode(self) -> AccessMode:
        return AccessMode.RANDOM_ACCESS

    def load_rows(
        self,
        offset: int,
        limit: int,
        *,
        sort: SortSpec | None = None,
    ) -> pa.Table:
        # Resolve the schema first; this also caches the unsorted first page.
        schema = self.schema
        offset = max(0, offset)
        limit = max(0, limit)

        if limit == 0:
            return schema.empty_table()

        # Reuse the first page cached during schema resolution when it covers
        # the request (at least ``limit`` rows, or the complete sub-page
        # dataset).
        cached = self._initial_table
        if sort is None and offset == 0 and cached is not None:
            cache_covers_request = (
                limit <= cached.num_rows or cached.num_rows < DEFAULT_PAGE_SIZE
            )
            if cache_covers_request:
                return cached.slice(0, limit)

        if offset > self._DEEP_OFFSET_WARNING_THRESHOLD:
            should_warn = False
            with self._flag_lock:
                if not self._warned_deep_offset:
                    self._warned_deep_offset = True
                    should_warn = True
            if should_warn:
                _LOGGER.warning(
                    "Requesting a deep offset (%s) from a Snowpark dataframe. "
                    "Deep offsets can be slow and consume warehouse credits.",
                    offset,
                )

        chunk = self._query_chunk(offset, limit, sort=sort).replace_schema_metadata(
            None
        )
        return _align_to_schema(chunk, schema)

    def _ensure_df_metadata(self) -> list[str]:
        """Resolve and cache immutable column, schema, and ordering metadata."""
        if self._column_names is None:
            with self._metadata_lock:
                if self._column_names is None:
                    # Resolving ``DataFrame.columns`` or ``schema`` can trigger
                    # session-backed schema analysis in older Snowpark versions,
                    # so protect this metadata access with the query lock.
                    with self._query_lock:
                        column_names = [str(name) for name in self._df.columns]
                        sp_schema = getattr(self._df, "schema", None)
                        fields = getattr(sp_schema, "fields", None)
                        snowpark_fields: list[Any] | None = None
                        unorderable_indices: set[int] = set()
                        if isinstance(fields, (list, tuple)) and len(fields) == len(
                            column_names
                        ):
                            snowpark_fields = list(fields)
                            unorderable_indices = {
                                idx
                                for idx, field in enumerate(snowpark_fields)
                                if type(getattr(field, "datatype", None)).__name__
                                in _UNORDERABLE_SNOWPARK_TYPES
                            }
                        has_user_ordering = _has_existing_ordering(self._df)

                    self._snowpark_fields = snowpark_fields
                    self._orderable_columns = list(
                        dict.fromkeys(
                            name
                            for idx, name in enumerate(column_names)
                            if idx not in unorderable_indices
                        )
                    )
                    self._has_user_ordering = has_user_ordering
                    # Assign last so lock-free readers observe all metadata.
                    self._column_names = column_names
        return self._column_names

    def _can_use_tiebreaker_ordering(self) -> bool:
        with self._flag_lock:
            return self._tiebreaker_ordering_enabled

    def _disable_tiebreaker_ordering(self, ex: Exception) -> None:
        should_warn = False
        with self._flag_lock:
            if self._tiebreaker_ordering_enabled:
                self._tiebreaker_ordering_enabled = False
                should_warn = True
        if should_warn:
            _LOGGER.warning(
                "Failed to order a Snowpark dataframe by all columns; "
                "degrading to a less strict ordering for later chunks. "
                "Pagination may be less deterministic.",
                exc_info=ex,
            )

    def _resolve_sort_column(
        self, column_names: list[str], sort: SortSpec | None
    ) -> str | None:
        """Map a frontend sort column name back to Snowpark's identifier."""
        if sort is None:
            return None
        # Snowpark retains quotes around case-sensitive identifiers in
        # ``DataFrame.columns``, while ``to_pandas`` (and therefore Arrow and
        # SortSpec) exposes the unquoted display name. Once the canonical schema
        # exists, use its positional relationship to map the frontend name back
        # to the exact identifier Snowpark expects.
        schema_names = (
            self._schema.names
            if self._schema is not None and len(self._schema.names) == len(column_names)
            else column_names
        )
        if sort.column not in schema_names:
            return None
        return column_names[schema_names.index(sort.column)]

    def _query_chunk(
        self, offset: int, limit: int, *, sort: SortSpec | None
    ) -> pa.Table:
        """Query one chunk from Snowflake and convert it to a ``pyarrow.Table``.

        Snowflake ``LIMIT/OFFSET`` pagination is non-deterministic without an
        ``ORDER BY``, so chunks choose ordering as follows:

        - Explicit UI sort: order by the clicked column plus orderable
          tiebreakers, propagating errors if the clicked column itself fails.
        - Unsorted with user ``ORDER BY``: preserve the query's top-level order.
        - Unsorted without user ``ORDER BY``: order by all orderable columns for
          deterministic paging, degrading to unordered if Snowflake rejects it.
        """
        column_names = self._ensure_df_metadata()
        sort_column = self._resolve_sort_column(column_names, sort)

        full_order: tuple[list[str], list[bool]] | None = None
        fallback_order: tuple[list[str], list[bool]] = ([], [])

        if sort is not None and sort_column is not None:
            # Snowpark's ``sort`` takes an ``ascending`` flag, the inverse of
            # SortSpec's ``descending``.
            sort_ascending = not sort.descending
            fallback_order = ([sort_column], [sort_ascending])
            # Skip tiebreakers if the clicked column itself is already known to
            # be unorderable so the error fails fast in one query without
            # disabling tiebreaker ordering for later chunks.
            if sort_column in self._orderable_columns:
                tiebreakers = [
                    name for name in self._orderable_columns if name != sort_column
                ]
                if tiebreakers:
                    full_order = (
                        [sort_column, *tiebreakers],
                        [sort_ascending, *([True] * len(tiebreakers))],
                    )
        elif not self._has_user_ordering and self._orderable_columns:
            # No explicit sort and no user top-level ORDER BY: order by all
            # orderable columns for deterministic pagination.
            full_order = (
                self._orderable_columns,
                [True] * len(self._orderable_columns),
            )

        pandas_df: Any | None = None
        full_order_error: Exception | None = None
        if full_order is not None and self._can_use_tiebreaker_ordering():
            try:
                pandas_df = self._execute_chunk(
                    full_order[0], full_order[1], offset, limit
                )
            except Exception as ex:
                if _is_non_ordering_error(ex):
                    raise
                full_order_error = ex

        if pandas_df is None:
            # For an explicit sort, let failures propagate so the UI never
            # displays a sort indicator over unsorted rows. Only disable
            # tiebreaker ordering once the fallback succeeds, proving the
            # tiebreakers (not the clicked column or query itself) caused the
            # failure.
            pandas_df = self._execute_chunk(
                fallback_order[0], fallback_order[1], offset, limit
            )
            if full_order_error is not None:
                self._disable_tiebreaker_ordering(full_order_error)

        # Run Arrow conversion outside the ordering fallback so local conversion
        # issues never trigger redundant Snowflake queries, and use Streamlit's
        # shared converter so Arrow-incompatible pandas values are normalized.
        return dataframe_util.convert_pandas_df_to_arrow_table(
            pandas_df, preserve_index=False
        )

    def _execute_chunk(
        self, order_by: list[str], ascending: list[bool], offset: int, limit: int
    ) -> Any:
        with self._query_lock:
            frame = self._df
            if order_by:
                # Pass column names directly to avoid importing
                # ``snowflake.snowpark``; ``DataFrame.sort`` accepts names plus
                # a per-column ``ascending`` flag.
                frame = frame.sort(*order_by, ascending=ascending)

            chunk_df = frame.limit(limit, offset=offset)
            return chunk_df.to_pandas()
