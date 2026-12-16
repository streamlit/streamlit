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

import json
import threading
from typing import TYPE_CHECKING, Any, Final, NamedTuple

from streamlit import dataframe_util
from streamlit.dataframe.lazy_df_source import DEFAULT_PAGE_SIZE, AccessMode
from streamlit.errors import StreamlitAPIException
from streamlit.logger import get_logger

if TYPE_CHECKING:
    from collections.abc import Iterator

    import pyarrow as pa

    from streamlit.dataframe.lazy_df_source import DataframeSource, SortSpec

_LOGGER: Final = get_logger(__name__)

# Snowpark datatype class names that Snowflake cannot use in ORDER BY.
# Columns of these types are excluded from default ordering, and their presence
# disables server-side sorting.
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

# Snowpark logical plan node names that represent DDL/DML commands or writes
# rather than pure read-only queries safe to re-execute across chunks. These
# act as secondary guards when Snowpark's SQL simplifier is disabled (when
# enabled, compiled SQL checks on ``DataFrame.queries`` enforce eligibility).
_UNSAFE_SNOWPARK_PLAN_NODES: Final[frozenset[str]] = frozenset(
    {
        "BatchInsert",
        "CopyIntoLocationNode",
        "CopyIntoTableNode",
        "CreateDynamicTableCommand",
        "CreateViewCommand",
        "SnowflakeCreateTable",
        "TableDelete",
        "TableMerge",
        "TableUpdate",
    }
)

# Exception class names that indicate a transport, session, auth, or fetch
# failure rather than an ORDER BY compatibility failure. These fail fast instead
# of retrying with a weaker ordering or disabling deterministic tiebreakers.
_NON_ORDERING_EXCEPTION_NAMES: Final[frozenset[str]] = frozenset(
    {
        "BadGatewayError",
        "ForbiddenError",
        "GatewayTimeoutError",
        "InterfaceError",
        "InternalServerError",
        "OperationalError",
        "RequestTimeoutError",
        "ServiceUnavailableError",
        "SnowparkFetchDataException",
        "SnowparkSessionException",
    }
)

# Substrings in Snowflake / Snowpark exception messages that may be resolved by
# retrying with a weaker ORDER BY (SQL compilation errors rather than transport
# or session failures; unrelated compilation errors fail again on the fallback
# and propagate).
_ORDERING_ERROR_SUBSTRINGS: Final[tuple[str, ...]] = (
    "sql compilation error",
    "order by",
)

# Top-level SQL keywords that can start a read-only query safe to re-execute.
_READ_ONLY_QUERY_START_TOKENS: Final[frozenset[str]] = frozenset(
    {
        "(",
        "SELECT",
        "TABLE",
        "VALUES",
        "WITH",
    }
)

# Base field name for the materialized row index. The frontend hides the header
# of any index field starting with "__index_level_".
_SNOWPARK_INDEX_COLUMN_NAME: Final = "__index_level_0__"

_UNVERIFIABLE_PLAN_ERROR_MESSAGE: Final = (
    "`lazy=True` could not verify that this Snowpark query is safe to "
    "re-execute across chunks. Use `lazy=False`."
)
_TOP_LEVEL_LIMIT_ERROR_MESSAGE: Final = (
    "`lazy=True` is not supported for Snowpark queries with a top-level "
    "`LIMIT` because Snowpark nests offsets and does not preserve outer "
    "ordering. Use `lazy=False`."
)


class _SnowparkIneligible(NamedTuple):
    error_id: str
    debug_reason: str
    api_error_message: str


def _is_ordering_error(ex: Exception) -> bool:
    """Return ``True`` if a weaker ``ORDER BY`` might avoid ``ex``.

    Matches SQL compilation errors rather than transport or session failures.
    """
    # OSError covers TimeoutError, ConnectionError, and PermissionError;
    # TypeError covers signature mismatches (e.g. older Snowpark without
    # ``limit(..., offset=...)``). Check the full MRO so subclasses of known
    # transport/session exceptions also fail fast.
    if isinstance(ex, (OSError, TypeError)) or any(
        cls.__name__ in _NON_ORDERING_EXCEPTION_NAMES for cls in type(ex).__mro__
    ):
        return False

    message = str(ex).lower()
    return any(substring in message for substring in _ORDERING_ERROR_SUBSTRINGS)


def _skip_sql_whitespace_and_comments(sql: str, pos: int) -> int:
    """Return the index of the next non-whitespace, non-comment character."""
    n = len(sql)
    i = pos
    while i < n:
        if sql[i].isspace():
            i += 1
            continue
        if sql.startswith("--", i):
            newline = sql.find("\n", i + 2)
            i = n if newline == -1 else newline + 1
            continue
        if sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        return i
    return n


def _next_non_comment_char(sql: str, pos: int) -> str:
    """Return the next non-whitespace, non-comment character at or after ``pos``."""
    idx = _skip_sql_whitespace_and_comments(sql, pos)
    return sql[idx] if idx < len(sql) else ""


def _iter_sql_tokens(
    sql: str, *, top_level_only: bool = True
) -> Iterator[tuple[str, int]]:
    """Yield ``(token, end_index)`` for SQL tokens, skipping literals and comments.

    Words are uppercased and quoted literals/identifiers yield ``""``. When
    ``top_level_only`` is ``True``, only depth-0 tokens and outer parentheses
    are yielded.
    """
    depth = 0
    i = 0
    n = len(sql)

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
            if not top_level_only or depth == 0:
                yield ("", i)
            continue

        # Skip SQL line comments (-- ...) and block comments (/* ... */).
        if sql.startswith("--", i):
            newline = sql.find("\n", i + 2)
            i = n if newline == -1 else newline + 1
            continue
        if sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue

        if ch == "(":
            if not top_level_only or depth == 0:
                yield ("(", i + 1)
            depth += 1
            i += 1
            continue

        if ch == ")":
            depth = max(0, depth - 1)
            i += 1
            if not top_level_only or depth == 0:
                yield (")", i)
            continue

        if ch.isalpha() or ch == "_":
            start = i
            i += 1
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
            if not top_level_only or depth == 0:
                yield (sql[start:i].upper(), i)
            continue

        if not ch.isspace() and (not top_level_only or depth == 0):
            yield (ch, i + 1)
        i += 1


def _references_relative_result_scan(sql: str) -> bool:
    """Return ``True`` if ``sql`` calls ``LAST_QUERY_ID()`` or relative ``RESULT_SCAN``.

    Running ``count()`` replaces Snowflake's ``LAST_QUERY_ID()``, so queries
    calling ``LAST_QUERY_ID()`` or ``RESULT_SCAN(-1)`` / ``RESULT_SCAN()``
    cannot be safely counted or re-executed across chunks. Fixed string query
    IDs (``RESULT_SCAN('<uuid>')``) remain allowed.
    """
    for word, end in _iter_sql_tokens(sql, top_level_only=False):
        if word == "LAST_QUERY_ID":
            if _next_non_comment_char(sql, end) == "(":
                return True
        elif word == "RESULT_SCAN":
            pos = _skip_sql_whitespace_and_comments(sql, end)
            if (
                pos < len(sql)
                and sql[pos] == "("
                and _next_non_comment_char(sql, pos + 1) != "'"
            ):
                return True
    return False


def _is_read_only_query_sql(sql: str) -> bool:
    """Return ``True`` if ``sql`` is a single read-only query.

    Accepts ``SELECT``, ``VALUES``, ``TABLE``, a parenthesized query, or
    ``WITH`` followed by one of these (rejecting ``WITH ... AS PROCEDURE`` /
    ``CALL`` anonymous stored procedures).
    """
    first_word: str | None = None
    prev_word = ""
    saw_semicolon = False
    saw_with_query_body = False

    for word, _end in _iter_sql_tokens(sql):
        if word == ";":
            saw_semicolon = True
            prev_word = word
            continue
        if saw_semicolon:
            # Reject multi-statement SQL strings.
            return False
        if first_word is None:
            first_word = word
            if first_word not in _READ_ONLY_QUERY_START_TOKENS:
                return False
        elif first_word == "WITH" and not saw_with_query_body:
            # Reject Snowflake anonymous stored procedures
            # (``WITH <name> AS PROCEDURE ... CALL <name>(...)``) before the
            # main query body, without flagging ``SELECT call, x AS procedure``.
            if word == "CALL" or (prev_word == "AS" and word == "PROCEDURE"):
                return False
            if word in {"SELECT", "VALUES", "TABLE"}:
                saw_with_query_body = True
        prev_word = word

    if first_word is None:
        return False
    return first_word != "WITH" or saw_with_query_body


def _has_top_level_limit(sql: str) -> bool:
    """Return ``True`` if ``sql`` has a top-level ``LIMIT``, ``FETCH``, or ``TOP``."""
    prev_word = ""
    for word, end in _iter_sql_tokens(sql):
        if word in {"LIMIT", "FETCH"}:
            return True
        if word == "TOP" and prev_word in {"SELECT", "ALL", "DISTINCT"}:
            # Distinguish Snowflake's "SELECT TOP <n>" / "TOP (<n>)" clause
            # from a column named "top".
            next_char = _next_non_comment_char(sql, end)
            if next_char.isdigit() or next_char == "(":
                return True
        prev_word = word
    return False


def _has_top_level_order_by(sql: str) -> bool:
    """Return ``True`` if ``sql`` has a top-level ``ORDER BY`` clause."""
    prev_word = ""
    for word, _end in _iter_sql_tokens(sql):
        if prev_word == "ORDER" and word == "BY":
            return True
        prev_word = word
    return False


def _has_ordering_in_plan_or_sql(source_plan_name: str, final_sql: str | None) -> bool:
    """Return ``True`` if the plan node or compiled SQL defines top-level ordering."""
    return source_plan_name == "Sort" or (
        final_sql is not None and _has_top_level_order_by(final_sql)
    )


def _check_snowpark_lazy_eligibility(
    snowpark_df: object,
) -> tuple[_SnowparkIneligible | None, bool]:
    """Check Snowpark lazy eligibility and whether the query has top-level ordering.

    Returns ``(ineligible_reason, has_user_ordering)``.
    """
    session = getattr(snowpark_df, "session", None)
    if session is None:
        # Older Snowpark releases only exposed the private ``_session``
        # attribute.
        session = getattr(snowpark_df, "_session", None)
    server_connection = getattr(session, "_conn", None)
    # Chunk loads run on worker threads while reruns execute on the script
    # thread, so non-thread-safe sessions would race on the shared cursor.
    # Snowpark >= 1.24 exposes this private flag on session._conn (also read by
    # streamlit/connections/query_telemetry.py).
    if getattr(server_connection, "_thread_safe_session_enabled", False) is not True:
        return (
            _SnowparkIneligible(
                "lazy-snowpark-requires-thread-safe-session",
                "session does not have thread-safe sessions enabled",
                (
                    "`lazy=True` requires Snowpark 1.24 or newer with thread-safe "
                    "sessions enabled. Enable thread-safe sessions or use "
                    "`lazy=False` for the capped preview."
                ),
            ),
            False,
        )

    plan = getattr(snowpark_df, "_plan", None)
    source_plan = getattr(plan, "source_plan", None)
    source_plan_name = type(source_plan).__name__
    if source_plan_name in _UNSAFE_SNOWPARK_PLAN_NODES:
        return (
            _SnowparkIneligible(
                "lazy-snowpark-command-plan",
                f"plan node {source_plan_name!r} is a command or write operation",
                (
                    "`lazy=True` is not supported for Snowpark command or write plans "
                    "that cannot be safely re-executed across chunks. Use `lazy=False`."
                ),
            ),
            False,
        )
    if source_plan_name == "Limit":
        return (
            _SnowparkIneligible(
                "lazy-snowpark-top-level-limit",
                "plan has a top-level LIMIT",
                _TOP_LEVEL_LIMIT_ERROR_MESSAGE,
            ),
            False,
        )

    try:
        # Inspect compiled SQL before calling count() so command-backed
        # Session.sql() plans (DDL/DML) are never executed twice and top-level
        # LIMIT queries are rejected before paging.
        queries = getattr(snowpark_df, "queries", None)
    except Exception:
        return (
            _SnowparkIneligible(
                "lazy-snowpark-unverifiable-plan",
                "failed to inspect compiled queries",
                _UNVERIFIABLE_PLAN_ERROR_MESSAGE,
            ),
            False,
        )

    if not isinstance(queries, dict):
        return (
            _SnowparkIneligible(
                "lazy-snowpark-unverifiable-plan",
                "compiled queries metadata is missing or has unexpected shape",
                _UNVERIFIABLE_PLAN_ERROR_MESSAGE,
            ),
            False,
        )
    if queries.get("post_actions"):
        return (
            _SnowparkIneligible(
                "lazy-snowpark-command-plan",
                "query has post-action cleanup statements",
                (
                    "`lazy=True` is not supported for Snowpark queries with "
                    "post-action cleanup statements. Use `lazy=False`."
                ),
            ),
            False,
        )
    sql_list = queries.get("queries")
    if not isinstance(sql_list, (list, tuple)) or not sql_list:
        return (
            _SnowparkIneligible(
                "lazy-snowpark-unverifiable-plan",
                "compiled queries list is missing or empty",
                _UNVERIFIABLE_PLAN_ERROR_MESSAGE,
            ),
            False,
        )
    if not all(_is_read_only_query_sql(str(stmt)) for stmt in sql_list):
        return (
            _SnowparkIneligible(
                "lazy-snowpark-command-plan",
                "query is not a pure read-only SELECT statement",
                (
                    "`lazy=True` is not supported for command-backed Snowpark "
                    "queries that cannot be safely re-executed across chunks. "
                    "Use `lazy=False`."
                ),
            ),
            False,
        )
    if any(_references_relative_result_scan(str(stmt)) for stmt in sql_list):
        return (
            _SnowparkIneligible(
                "lazy-snowpark-command-plan",
                "query references LAST_QUERY_ID or relative RESULT_SCAN",
                (
                    "`lazy=True` is not supported for Snowpark queries using "
                    "`LAST_QUERY_ID()` or a relative `RESULT_SCAN(...)` because "
                    "counting and chunking replace the last query ID. Use `lazy=False`."
                ),
            ),
            False,
        )
    final_sql = str(sql_list[-1])
    if _has_top_level_limit(final_sql):
        return (
            _SnowparkIneligible(
                "lazy-snowpark-top-level-limit",
                "query has a top-level LIMIT, FETCH, or TOP clause",
                _TOP_LEVEL_LIMIT_ERROR_MESSAGE,
            ),
            False,
        )

    # Check the composed offset-paginated plan before calling count():
    # 1. Raw SQL with a leading comment can cause Snowpark to execute the full
    #    query as a pre-action and page via RESULT_SCAN(LAST_QUERY_ID()).
    # 2. Raw ``Session.sql("SELECT ... ORDER BY ...")`` is wrapped in a subquery
    #    by ``limit(..., offset=...)``, leaving the outer LIMIT/OFFSET unordered.
    has_existing_order = _has_ordering_in_plan_or_sql(source_plan_name, final_sql)
    if has_existing_order and source_plan_name == "SelectSQL":
        return (
            _SnowparkIneligible(
                "lazy-snowpark-order-not-preserved",
                "raw Session.sql() ORDER BY is nested on OFFSET pagination",
                (
                    "`lazy=True` is not supported for raw `Session.sql()` queries "
                    "with an `ORDER BY` clause because Snowpark wraps them in a "
                    "subquery when paginating with `OFFSET`. Use DataFrame `.sort()` "
                    "or `lazy=False`."
                ),
            ),
            has_existing_order,
        )
    limit_fn = getattr(snowpark_df, "limit", None)
    if callable(limit_fn):
        try:
            paged = limit_fn(1, offset=1)
            paged_queries = getattr(paged, "queries", None)
        except Exception:
            return (
                _SnowparkIneligible(
                    "lazy-snowpark-unverifiable-plan",
                    "failed to build offset-paginated plan",
                    _UNVERIFIABLE_PLAN_ERROR_MESSAGE,
                ),
                has_existing_order,
            )
        if not isinstance(paged_queries, dict):
            return (
                _SnowparkIneligible(
                    "lazy-snowpark-unverifiable-plan",
                    "offset-paginated queries metadata is missing or has unexpected shape",
                    _UNVERIFIABLE_PLAN_ERROR_MESSAGE,
                ),
                has_existing_order,
            )
        if paged_queries.get("post_actions"):
            return (
                _SnowparkIneligible(
                    "lazy-snowpark-command-plan",
                    "offset-paginated plan introduces post-action statements",
                    (
                        "`lazy=True` is not supported for Snowpark queries whose "
                        "paginated plan requires post-action statements. Use "
                        "`lazy=False`."
                    ),
                ),
                has_existing_order,
            )
        paged_sql_list = paged_queries.get("queries")
        if (
            not isinstance(paged_sql_list, (list, tuple))
            or not paged_sql_list
            or len(paged_sql_list) > len(sql_list)
            or any(
                _references_relative_result_scan(str(stmt)) for stmt in paged_sql_list
            )
        ):
            return (
                _SnowparkIneligible(
                    "lazy-snowpark-command-plan",
                    "offset-paginated plan adds pre-action or RESULT_SCAN queries",
                    (
                        "`lazy=True` is not supported for Snowpark queries whose "
                        "paginated plan re-executes the query via `RESULT_SCAN`. "
                        "Use `lazy=False`."
                    ),
                ),
                has_existing_order,
            )
        if has_existing_order and not _has_top_level_order_by(str(paged_sql_list[-1])):
            return (
                _SnowparkIneligible(
                    "lazy-snowpark-order-not-preserved",
                    "offset pagination drops outer ORDER BY",
                    (
                        "`lazy=True` is not supported for Snowpark queries whose "
                        "top-level `ORDER BY` is not preserved when paginating "
                        "with `OFFSET`. Use DataFrame `.sort()` or `lazy=False`."
                    ),
                ),
                has_existing_order,
            )

    return None, has_existing_order


def _has_existing_ordering(snowpark_df: object) -> bool:
    """Return ``True`` if ``snowpark_df`` already defines a top-level ordering."""
    plan = getattr(snowpark_df, "_plan", None)
    source_plan = getattr(plan, "source_plan", None)
    source_plan_name = type(source_plan).__name__
    if _has_ordering_in_plan_or_sql(source_plan_name, None):
        return True

    try:
        # Snowpark compiles the logical plan lazily when reading ``queries``;
        # treat compilation failures as unknown ordering.
        queries = getattr(snowpark_df, "queries", None)
    except Exception:
        return False

    final_sql: str | None = None
    if isinstance(queries, dict):
        sql_list = queries.get("queries")
        if isinstance(sql_list, (list, tuple)) and sql_list:
            final_sql = str(sql_list[-1])

    return _has_ordering_in_plan_or_sql(source_plan_name, final_sql)


def _snowpark_datatype_to_arrow(datatype: object) -> pa.DataType | None:
    """Return the Arrow type produced by ``to_pandas()`` for a Snowpark datatype, or ``None``.

    Used to type columns that are all-null in the first page.
    """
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

    return None


def _build_range_index_pandas_metadata(index_column_name: str) -> bytes:
    """Build minimal pandas metadata describing a materialized unnamed RangeIndex.

    Omits data-column entries so the frontend reads stabilized Arrow data types
    directly instead of stale first-chunk pandas dtypes, while keeping a single
    header level and marking ``index_column_name`` as the unnamed index column.
    """
    return json.dumps(
        {
            "index_columns": [index_column_name],
            "column_indexes": [
                {
                    "name": None,
                    "field_name": None,
                    "pandas_type": "unicode",
                    "numpy_type": "str",
                    "metadata": {"encoding": "UTF-8"},
                }
            ],
            "columns": [
                {
                    "name": None,
                    "field_name": index_column_name,
                    "pandas_type": "int64",
                    "numpy_type": "int64",
                    "metadata": None,
                }
            ],
        }
    ).encode()


def _append_range_index(
    table: pa.Table,
    offset: int,
    index_column_name: str,
    metadata: dict[bytes, bytes] | None,
) -> pa.Table:
    """Append a materialized ``RangeIndex`` column with absolute page offsets."""
    import pyarrow as pa

    index_array = pa.array(range(offset, offset + table.num_rows), type=pa.int64())
    return table.append_column(index_column_name, index_array).replace_schema_metadata(
        metadata
    )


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


def try_create_native_source(
    data: object, *, lazy: bool | None = None
) -> DataframeSource | None:
    """Return a native lazy adapter for ``data``, or ``None`` if unsupported.

    Raises ``StreamlitAPIException`` when ``lazy=True`` and a detected Snowpark
    dataframe is ineligible for lazy loading.
    """
    if dataframe_util.is_polars_lazyframe(data):
        return PolarsLazyFrameSource(data)
    if dataframe_util.is_snowpark_data_object(data):
        # ``with df.cache_result() as cached:`` drops its temporary table when
        # the ``with`` block exits, so keep cached results on the eager preview
        # path under auto mode unless the caller explicitly opts into lazy=True.
        if lazy is not True and getattr(data, "is_cached", False) is True:
            _LOGGER.debug(
                "Snowpark cache_result() table may be dropped when its context "
                "exits; falling back to the capped preview."
            )
            return None
        ineligible, has_user_ordering = _check_snowpark_lazy_eligibility(data)
        if ineligible is not None:
            if lazy is True:
                error_id = ineligible.error_id
                raise StreamlitAPIException(
                    ineligible.api_error_message, error_id=error_id
                )
            _LOGGER.debug(
                "Snowpark dataframe is not eligible for lazy loading (%s); "
                "falling back to the capped preview.",
                ineligible.debug_reason,
            )
            return None
        return SnowparkDataframeSource(data, has_user_ordering=has_user_ordering)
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
    pagination preserves it (which keeps paging stable only when the ordering
    is on, or ends with, a unique key). Otherwise, chunks order by all
    orderable columns for deterministic pagination, degrading to a less strict
    ordering if Snowflake rejects an unorderable column type (such as
    ``GEOGRAPHY`` or ``GEOMETRY``). The source disables server-side sorting
    whenever the Snowpark schema includes unorderable column types.

    Each chunk includes a materialized unnamed ``RangeIndex`` reflecting row
    positions within the current view (``[offset, offset + num_rows)``), so
    sorted pages renumber rows from 0 rather than tracking pre-sort positions.
    """

    # Warn when a chunk offset gets deep enough that Snowflake must skip many
    # rows before the requested window.
    _DEEP_OFFSET_WARNING_THRESHOLD: Final = 100_000

    def __init__(
        self,
        snowpark_df: object,
        *,
        has_user_ordering: bool | None = None,
    ) -> None:
        # Typed as Any because Snowpark is an optional dependency without stubs
        # in the type-checking environment.
        self._df: Any = snowpark_df
        self._row_count: int | None = None
        self._schema: pa.Schema | None = None
        # Cache the first page fetched during schema resolution to avoid re-querying it.
        self._initial_table: pa.Table | None = None
        # Data column names (excluding the materialized RangeIndex) and the
        # physical index field name derived during schema initialization.
        self._data_schema_names: list[str] | None = None
        self._index_column_name: str = _SNOWPARK_INDEX_COLUMN_NAME
        # Immutable metadata populated once from ``self._df`` by
        # ``_ensure_df_metadata``.
        self._column_names: list[str] | None = None
        self._snowpark_fields: list[Any] | None = None
        self._orderable_columns: list[str] = []
        self._has_unorderable_columns = False
        self._initial_has_user_ordering = has_user_ordering
        self._has_user_ordering = bool(has_user_ordering)
        self._warned_deep_offset = False
        # False after a full-ordering query fails and a less strict retry
        # succeeds, so later chunks skip tiebreaker ordering instead of
        # retrying and re-logging on every page.
        self._tiebreaker_ordering_enabled = True
        # Guards lazily initialized metadata/properties and one-shot flags.
        # Reentrant because ``schema`` resolution calls ``_ensure_df_metadata``.
        # Post-init chunk queries run concurrently without holding this lock.
        self._lock = threading.RLock()

    @property
    def row_count(self) -> int:
        if self._row_count is None:
            with self._lock:
                if self._row_count is None:
                    self._row_count = int(self._df.count())
        return self._row_count

    @property
    def schema(self) -> pa.Schema:
        if self._schema is None:
            with self._lock:
                if self._schema is None:
                    # Loading (and caching) the first page also derives a stable
                    # Arrow schema and avoids a second query on the initial
                    # render.
                    raw_table = self._query_chunk(0, DEFAULT_PAGE_SIZE, sort=None)
                    stabilized_data = _stabilize_snowpark_table(
                        raw_table, self._snowpark_fields
                    )
                    index_col = _SNOWPARK_INDEX_COLUMN_NAME
                    while index_col in stabilized_data.column_names:
                        index_col = f"{index_col}_"
                    metadata = {
                        b"pandas": _build_range_index_pandas_metadata(index_col)
                    }
                    initial_table = _append_range_index(
                        stabilized_data, 0, index_col, metadata
                    )
                    self._data_schema_names = list(stabilized_data.schema.names)
                    self._index_column_name = index_col
                    self._initial_table = initial_table
                    self._schema = initial_table.schema
        return self._schema

    @property
    def sortable(self) -> bool:
        self._ensure_df_metadata()
        return not self._has_unorderable_columns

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

        if sort is not None and not self.sortable:
            sort = None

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
            with self._lock:
                if not self._warned_deep_offset:
                    self._warned_deep_offset = True
                    should_warn = True
            if should_warn:
                _LOGGER.warning(
                    "Requesting a deep offset (%s) from a Snowpark dataframe. "
                    "Deep offsets can be slow and consume warehouse credits.",
                    offset,
                )

        raw_chunk = self._query_chunk(offset, limit, sort=sort)
        chunk = _append_range_index(
            raw_chunk, offset, self._index_column_name, schema.metadata
        )
        return _align_to_schema(chunk, schema)

    def _ensure_df_metadata(self) -> list[str]:
        """Resolve and cache immutable column, schema, and ordering metadata."""
        if self._column_names is None:
            with self._lock:
                if self._column_names is None:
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
                    has_user_ordering = (
                        self._initial_has_user_ordering
                        if self._initial_has_user_ordering is not None
                        else _has_existing_ordering(self._df)
                    )

                    self._snowpark_fields = snowpark_fields
                    self._has_unorderable_columns = bool(unorderable_indices)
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
        with self._lock:
            return self._tiebreaker_ordering_enabled

    def _disable_tiebreaker_ordering(self, ex: Exception) -> None:
        should_warn = False
        with self._lock:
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
            self._data_schema_names
            if self._data_schema_names is not None
            and len(self._data_schema_names) == len(column_names)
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
            # Skip tiebreakers when the clicked column is known-unorderable so
            # the sort fails fast without disabling tiebreakers for later chunks
            # (defensive guard for direct ``_query_chunk`` calls; ``load_rows``
            # clears ``sort`` when ``sortable`` is False).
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
                if not _is_ordering_error(ex):
                    raise
                full_order_error = ex

        if pandas_df is None:
            # Run the fallback (or only) query:
            # - Explicit sort: only the clicked column (errors propagate so the
            #   UI never shows a sort indicator over unsorted rows).
            # - No sort: no ORDER BY.
            # Skip full ordering on later pages if this less strict retry succeeds.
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
        """Run one ordered ``LIMIT/OFFSET`` query and return the pandas DataFrame."""
        frame = self._df
        if order_by:
            # Pass column names directly to avoid importing
            # ``snowflake.snowpark``; ``DataFrame.sort`` accepts names plus
            # a per-column ``ascending`` flag.
            frame = frame.sort(*order_by, ascending=ascending)

        chunk_df = frame.limit(limit, offset=offset)
        return chunk_df.to_pandas()
