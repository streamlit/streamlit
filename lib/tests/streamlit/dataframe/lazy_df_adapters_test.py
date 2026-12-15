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

"""Unit tests for the native lazy dataframe adapters.

Snowpark tests use a fluent DataFrame fake so they run without a Snowflake
account (``columns``/``count``/``sort``/``limit``/``to_pandas``).

The Polars ``LazyFrame`` adapter requires the optional ``polars`` dependency, so
its tests are marked ``require_integration`` and import Polars inside the test
functions.

Polars adapter logic is also covered without Polars via a stand-in lazy frame.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cmp_to_key
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pandas as pd
import pyarrow as pa
import pytest

from streamlit import dataframe_util
from streamlit.dataframe import lazy_df_adapters
from streamlit.dataframe.lazy_df_adapters import (
    PolarsLazyFrameSource,
    SnowparkDataframeSource,
    _align_to_schema,
    try_create_native_source,
)
from streamlit.dataframe.lazy_df_source import (
    DEFAULT_PAGE_SIZE,
    AccessMode,
    SortSpec,
)
from streamlit.errors import StreamlitAPIException

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


class _FakeSnowparkSession:
    """Tracks concurrent query execution shared by dataframes from one session."""

    def __init__(self, *, thread_safe: bool = True) -> None:
        self._conn = SimpleNamespace(_thread_safe_session_enabled=thread_safe)
        self.query_barrier: threading.Barrier | None = None
        self.query_counter_lock = threading.Lock()
        self.active_queries = 0
        self.max_active_queries = 0

    def begin_query(self) -> None:
        with self.query_counter_lock:
            self.active_queries += 1
            self.max_active_queries = max(self.max_active_queries, self.active_queries)

        if self.query_barrier is not None:
            try:
                self.query_barrier.wait(timeout=5)
            except threading.BrokenBarrierError:
                pass

    def end_query(self) -> None:
        with self.query_counter_lock:
            self.active_queries -= 1


_UNSET_QUERIES: Any = object()


@dataclass
class _FakeSnowparkState:
    """Data and recorded calls shared across clones of one fake query plan."""

    pdf: pd.DataFrame
    snowpark_columns: list[str]
    explicit_count: int | None = None
    session: _FakeSnowparkSession = field(default_factory=_FakeSnowparkSession)
    snowpark_schema: object | None = None
    queries: dict[str, list[str]] | None = None
    plan: object | None = None
    unorderable_columns: set[str] = field(default_factory=set)
    fail_unordered: bool = False
    query_error: Exception | None = None
    chunk_factory: Callable[[int, int], pd.DataFrame] | None = None
    count_started: threading.Event | None = None
    release_count: threading.Event | None = None
    columns_calls: int = 0
    sort_calls: list[tuple[tuple[str, ...], list[bool] | None]] = field(
        default_factory=list
    )
    limit_calls: list[tuple[int, int]] = field(default_factory=list)
    to_pandas_calls: list[
        tuple[tuple[str, ...] | None, list[bool] | None, int, int]
    ] = field(default_factory=list)
    count_calls: int = 0


class _FakeSnowparkDataFrame:
    """Minimal stand-in for Snowpark's immutable fluent ``DataFrame`` API."""

    def __init__(
        self,
        pdf: pd.DataFrame,
        *,
        row_count: int | None = None,
        session: _FakeSnowparkSession | None = None,
        snowpark_columns: list[str] | None = None,
        snowpark_schema: object | None = None,
        queries: dict[str, list[str]] | None = _UNSET_QUERIES,
        plan: object | None = None,
        unorderable_columns: set[str] | None = None,
        fail_unordered: bool = False,
        query_error: Exception | None = None,
        chunk_factory: Callable[[int, int], pd.DataFrame] | None = None,
        count_started: threading.Event | None = None,
        release_count: threading.Event | None = None,
    ) -> None:
        resolved_columns = snowpark_columns or [str(column) for column in pdf.columns]
        assert len(resolved_columns) == len(pdf.columns)
        resolved_queries: dict[str, list[str]] | None = (
            {"queries": ["SELECT * FROM t"], "post_actions": []}
            if queries is _UNSET_QUERIES
            else queries
        )
        self._state = _FakeSnowparkState(
            pdf=pdf,
            snowpark_columns=resolved_columns,
            explicit_count=row_count,
            session=session or _FakeSnowparkSession(),
            snowpark_schema=snowpark_schema,
            queries=resolved_queries,
            plan=plan,
            unorderable_columns=unorderable_columns or set(),
            fail_unordered=fail_unordered,
            query_error=query_error,
            chunk_factory=chunk_factory,
            count_started=count_started,
            release_count=release_count,
        )
        self._ordering: tuple[tuple[str, ...], list[bool] | None] | None = None
        self._window: tuple[int, int] | None = None

    def _clone(self) -> _FakeSnowparkDataFrame:
        clone = object.__new__(type(self))
        clone._state = self._state
        clone._ordering = self._ordering
        clone._window = self._window
        return clone

    @property
    def columns(self) -> list[str]:
        session = self._state.session
        session.begin_query()
        try:
            self._state.columns_calls += 1
            return self._state.snowpark_columns
        finally:
            session.end_query()

    @property
    def schema(self) -> object | None:
        return self._state.snowpark_schema

    @property
    def queries(self) -> dict[str, list[str]] | None:
        return self._state.queries

    @property
    def _plan(self) -> object | None:
        return self._state.plan

    @property
    def session(self) -> _FakeSnowparkSession:
        return self._state.session

    @property
    def columns_calls(self) -> int:
        return self._state.columns_calls

    @property
    def sort_calls(self) -> list[tuple[tuple[str, ...], list[bool] | None]]:
        return self._state.sort_calls

    @property
    def limit_calls(self) -> list[tuple[int, int]]:
        return self._state.limit_calls

    @property
    def to_pandas_calls(
        self,
    ) -> list[tuple[tuple[str, ...] | None, list[bool] | None, int, int]]:
        return self._state.to_pandas_calls

    @property
    def count_calls(self) -> int:
        return self._state.count_calls

    def count(self) -> int:
        session = self._state.session
        session.begin_query()
        try:
            self._state.count_calls += 1
            if self._state.count_started is not None:
                self._state.count_started.set()
            if self._state.release_count is not None:
                assert self._state.release_count.wait(timeout=5)
            if self._state.explicit_count is not None:
                return self._state.explicit_count
            return len(self._state.pdf)
        finally:
            session.end_query()

    def sort(
        self, *cols: str, ascending: list[bool] | None = None
    ) -> _FakeSnowparkDataFrame:
        self._state.sort_calls.append((cols, ascending))
        clone = self._clone()
        clone._ordering = (cols, ascending)
        return clone

    def limit(self, n: int, offset: int = 0) -> _FakeSnowparkDataFrame:
        self._state.limit_calls.append((n, offset))
        clone = self._clone()
        clone._window = (n, offset)
        return clone

    def to_pandas(self) -> pd.DataFrame:
        session = self._state.session
        session.begin_query()

        try:
            n, offset = self._window or (len(self._state.pdf), 0)
            if self._ordering is None:
                ordered = None
                ascending = None
            else:
                ordered, ascending = self._ordering
            self._state.to_pandas_calls.append((ordered, ascending, n, offset))

            if self._state.query_error is not None:
                raise self._state.query_error

            if ordered is None:
                if self._state.fail_unordered:
                    raise RuntimeError("unordered query failed")
                result = self._state.pdf
            else:
                unorderable = self._state.unorderable_columns.intersection(ordered)
                if unorderable:
                    raise ValueError(
                        f"Columns {sorted(unorderable)} cannot be used in an ORDER BY."
                    )
                ordered_labels = [
                    self._state.pdf.columns[self._state.snowpark_columns.index(column)]
                    for column in ordered
                ]
                result = self._state.pdf.sort_values(
                    ordered_labels,
                    ascending=True if ascending is None else ascending,
                    kind="stable",
                )
            if self._state.chunk_factory is not None:
                return self._state.chunk_factory(offset, n)
            return result.iloc[offset : offset + n].reset_index(drop=True)
        finally:
            session.end_query()


def _fake_snowpark_type(name: str, **attrs: Any) -> object:
    """Create a lightweight object whose class name matches a Snowpark type."""
    return type(name, (), attrs)()


def _fake_snowpark_schema(*fields: tuple[str, object]) -> object:
    """Build a ``StructType``-shaped object with ``fields`` for Snowpark tests."""
    return SimpleNamespace(
        fields=[
            SimpleNamespace(name=name, datatype=datatype) for name, datatype in fields
        ]
    )


def _capture_warnings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Capture formatted warning messages emitted by ``lazy_df_adapters``."""
    warnings: list[str] = []
    monkeypatch.setattr(
        lazy_df_adapters._LOGGER,
        "warning",
        lambda message, *args, **_kwargs: warnings.append(message % args),
    )
    return warnings


def _make_pandas_df(num_rows: int = 10) -> pd.DataFrame:
    return pd.DataFrame(
        {"a": list(range(num_rows)), "b": [value * 2 for value in range(num_rows)]}
    )


def _make_fake_snowpark_df(num_rows: int = 10) -> _FakeSnowparkDataFrame:
    return _FakeSnowparkDataFrame(_make_pandas_df(num_rows))


def test_snowpark_row_count_uses_count_once() -> None:
    """``row_count`` delegates to ``count()`` and caches the result."""
    fake = _FakeSnowparkDataFrame(_make_pandas_df(), row_count=42)
    source = SnowparkDataframeSource(fake)

    assert source.row_count == 42
    assert source.row_count == 42
    assert fake.count_calls == 1


def test_snowpark_row_count_is_fresh_for_each_source() -> None:
    """A new source recounts because the same query plan may have changed."""
    first = _make_fake_snowpark_df(10)
    second = _make_fake_snowpark_df(11)

    assert SnowparkDataframeSource(first).row_count == 10
    assert SnowparkDataframeSource(second).row_count == 11
    assert first.count_calls == 1
    assert second.count_calls == 1


def test_snowpark_row_count_is_thread_safe() -> None:
    """Concurrent first row-count reads issue only one Snowflake count query."""
    count_started = threading.Event()
    release_count = threading.Event()
    fake = _FakeSnowparkDataFrame(
        _make_pandas_df(),
        count_started=count_started,
        release_count=release_count,
    )
    source = SnowparkDataframeSource(fake)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(lambda: source.row_count)
        assert count_started.wait(timeout=5)
        second = executor.submit(lambda: source.row_count)
        try:
            assert fake.count_calls == 1
        finally:
            release_count.set()
        assert first.result() == 10
        assert second.result() == 10

    assert fake.count_calls == 1


def test_snowpark_schema_caches_first_page_and_exposes_capabilities() -> None:
    """The first page defines the cached schema and source capabilities."""
    fake = _make_fake_snowpark_df()
    source = SnowparkDataframeSource(fake)

    assert source.schema.names == ["a", "b", "__index_level_0__"]
    _ = source.schema  # A second access must reuse the cache, not re-query.
    assert fake.limit_calls == [(DEFAULT_PAGE_SIZE, 0)]
    assert source.sortable is True
    assert source.access_mode is AccessMode.RANDOM_ACCESS


def test_snowpark_load_rows_returns_requested_rows() -> None:
    """load_rows sends the requested range and returns it as an Arrow table."""
    fake = _make_fake_snowpark_df(10)
    source = SnowparkDataframeSource(fake)

    chunk = source.load_rows(2, 3)

    assert isinstance(chunk, pa.Table)
    assert chunk.column("a").to_pylist() == [2, 3, 4]
    assert fake.limit_calls[-1] == (3, 2)


def test_snowpark_load_rows_clamps_negative_range() -> None:
    """Direct source calls clamp negative offsets and limits."""
    fake = _make_fake_snowpark_df()
    source = SnowparkDataframeSource(fake)

    assert source.load_rows(-5, -5).num_rows == 0


def test_snowpark_orders_by_all_columns_when_unsorted() -> None:
    """Unsorted paging applies a deterministic ORDER BY over every column."""
    fake = _make_fake_snowpark_df()
    source = SnowparkDataframeSource(fake)

    source.load_rows(2, 2)

    assert fake.sort_calls[-1] == (("a", "b"), [True, True])


@pytest.mark.parametrize(
    ("descending", "expected_ascending", "expected_values"),
    [
        (False, [True, True], [0, 2]),
        (True, [False, True], [18, 16]),
    ],
    ids=["ascending", "descending"],
)
def test_snowpark_sort_puts_active_column_first(
    descending: bool,
    expected_ascending: list[bool],
    expected_values: list[int],
) -> None:
    """The active sort column leads, with all others as ascending tiebreakers."""
    fake = _make_fake_snowpark_df()
    source = SnowparkDataframeSource(fake)

    chunk = source.load_rows(0, 2, sort=SortSpec("b", descending=descending))

    assert fake.sort_calls[-1] == (("b", "a"), expected_ascending)
    assert chunk.column("b").to_pylist() == expected_values


@pytest.mark.parametrize(
    ("snowpark_name", "arrow_name"),
    [
        ('"lower"', "lower"),
        ('"id with space"', "id with space"),
        ('"embedded""quote"', 'embedded"quote'),
    ],
    ids=["lowercase", "with_space", "embedded_quote"],
)
def test_snowpark_sort_maps_arrow_names_to_quoted_identifiers(
    snowpark_name: str,
    arrow_name: str,
) -> None:
    """Frontend sort names map back to Snowpark's quoted identifiers."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({arrow_name: [1, 3, 2], "VALUE": [10, 20, 30]}),
        snowpark_columns=[snowpark_name, "VALUE"],
    )
    source = SnowparkDataframeSource(fake)

    chunk = source.load_rows(0, 3, sort=SortSpec(arrow_name, descending=True))

    assert chunk.column(arrow_name).to_pylist() == [3, 2, 1]
    assert fake.sort_calls[-1] == (
        (snowpark_name, "VALUE"),
        [False, True],
    )


def test_snowpark_unknown_sort_column_uses_default_order() -> None:
    """An unknown sort column is ignored in favor of deterministic base order."""
    fake = _make_fake_snowpark_df()
    source = SnowparkDataframeSource(fake)

    source.load_rows(2, 2, sort=SortSpec("missing", descending=True))

    assert fake.sort_calls[-1] == (("a", "b"), [True, True])


def test_snowpark_falls_back_to_primary_sort_column_on_order_error() -> None:
    """A full-order failure degrades to only the valid active sort column.

    ``load_rows`` first resolves the schema, whose unsorted probe already
    discovers that a full ORDER BY fails, so the sorted chunk skips the
    known-bad full ordering and queries with just the active sort column.
    """
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"a": [1, 2, 3], "b": [3, 2, 1]}),
        unorderable_columns={"a"},
    )
    source = SnowparkDataframeSource(fake)

    chunk = source.load_rows(0, 3, sort=SortSpec("b"))

    assert chunk.column("b").to_pylist() == [1, 2, 3]
    assert (("b", "a"), [True, True]) not in fake.sort_calls
    assert fake.sort_calls[-1] == (("b",), [True])


def test_snowpark_memoizes_full_order_failure_across_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Once a full ORDER BY fails, later chunks skip it and warn only once."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"a": [1, 2, 3], "b": [3, 2, 1]}),
        unorderable_columns={"a"},
    )
    source = SnowparkDataframeSource(fake)
    warnings = _capture_warnings(monkeypatch)

    source.load_rows(0, 2, sort=SortSpec("b"))
    source.load_rows(2, 2, sort=SortSpec("b"))

    # The known-bad full ordering is never attempted for either sorted chunk.
    assert [call for call in fake.sort_calls if call[0] == ("b", "a")] == []
    assert sum("by all columns" in warning for warning in warnings) == 1


def test_snowpark_primary_sort_error_propagates() -> None:
    """Explicit sort failures propagate instead of serving unsorted rows."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"a": [1, 2, 3], "b": [3, 2, 1]}),
        unorderable_columns={"a"},
    )
    source = SnowparkDataframeSource(fake)

    with pytest.raises(ValueError, match="cannot be used in an ORDER BY"):
        source.load_rows(0, 2, sort=SortSpec("a"))

    assert fake.sort_calls[-1] == (("a",), [True])
    # After the schema probe fell back to unordered, the explicit sort must not
    # fall back to an unordered query.
    assert fake.to_pandas_calls[-1][0] == ("a",)


def test_snowpark_final_unordered_query_error_propagates() -> None:
    """A genuine failure in the final unordered attempt reaches the caller."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"a": [1, 2], "b": [2, 1]}),
        unorderable_columns={"a"},
        fail_unordered=True,
    )
    source = SnowparkDataframeSource(fake)

    with pytest.raises(RuntimeError, match="unordered query failed"):
        _ = source.schema


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("Snowflake query timed out"),
        type("SnowparkSessionException", (Exception,), {})("Session closed"),
        type(
            "CustomSessionException",
            (type("SnowparkSessionException", (Exception,), {}),),
            {},
        )("Session expired"),
        TypeError("limit() got an unexpected keyword argument 'offset'"),
        RuntimeError("Warehouse is suspended"),
        type("SnowparkSQLException", (Exception,), {})(
            "Statement reached its statement or warehouse timeout"
        ),
    ],
    ids=[
        "timeout",
        "snowpark_session_exception",
        "snowpark_session_exception_subclass",
        "type_error",
        "unclassified_runtime_error",
        "snowpark_sql_timeout",
    ],
)
def test_snowpark_non_ordering_error_fails_fast_without_retry(
    error: Exception,
) -> None:
    """Non-ordering and transient errors fail immediately without retrying."""
    fake = _FakeSnowparkDataFrame(_make_pandas_df(), query_error=error)
    source = SnowparkDataframeSource(fake)

    with pytest.raises(type(error)):
        _ = source.schema

    # Only the initial full-ordering query ran; no fallback retry occurred.
    assert len(fake.to_pandas_calls) == 1
    assert fake.to_pandas_calls[0][0] == ("a", "b")
    assert source._tiebreaker_ordering_enabled is True


def test_snowpark_excludes_unorderable_schema_types_proactively(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Known unorderable Snowpark types are omitted from tiebreakers and disable sort."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame(
            {
                "id": [2, 1],
                "geo": ["POINT(0 0)", "POINT(1 1)"],
                "vec": ["[1, 2]", "[3, 4]"],
            }
        ),
        snowpark_schema=_fake_snowpark_schema(
            ("id", _fake_snowpark_type("LongType")),
            ("geo", _fake_snowpark_type("GeographyType")),
            ("vec", _fake_snowpark_type("VectorType")),
        ),
        unorderable_columns={"geo", "vec"},
    )
    source = SnowparkDataframeSource(fake)
    warnings = _capture_warnings(monkeypatch)

    assert source.sortable is False
    chunk = source.load_rows(0, 2)

    assert chunk.column("id").to_pylist() == [1, 2]
    assert fake.sort_calls == [(("id",), [True])]
    assert warnings == []


def test_snowpark_ignores_sort_when_unorderable_schema_types_disable_sortable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When unorderable column types disable ``sortable``, ``load_rows`` ignores sort."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"id": [2, 1], "geo": ["POINT(0 0)", "POINT(1 1)"]}),
        snowpark_schema=_fake_snowpark_schema(
            ("id", _fake_snowpark_type("LongType")),
            ("geo", _fake_snowpark_type("GeographyType")),
        ),
        unorderable_columns={"geo"},
    )
    source = SnowparkDataframeSource(fake)
    warnings = _capture_warnings(monkeypatch)
    _ = source.schema

    assert source.sortable is False
    chunk = source.load_rows(0, 2, sort=SortSpec("geo"))

    assert chunk.column("id").to_pylist() == [1, 2]
    assert source._tiebreaker_ordering_enabled is True
    assert warnings == []


def test_snowpark_keeps_tiebreakers_enabled_when_both_sort_attempts_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing explicit sort does not disable tiebreakers when fallback also fails."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"a": [1, 2, 3], "b": [3, 2, 1]}),
        queries={"queries": ["SELECT a, b FROM t ORDER BY b DESC"]},
        unorderable_columns={"a"},
    )
    source = SnowparkDataframeSource(fake)
    warnings = _capture_warnings(monkeypatch)
    _ = source.schema
    assert source._tiebreaker_ordering_enabled is True

    with pytest.raises(ValueError, match="cannot be used in an ORDER BY"):
        source.load_rows(0, 3, sort=SortSpec("a"))

    assert source._tiebreaker_ordering_enabled is True
    assert warnings == []


def test_snowpark_has_existing_ordering_handles_queries_error() -> None:
    """Treat failed plan inspection as unknown user ordering."""

    class _BrokenQueriesDf:
        @property
        def queries(self) -> dict[str, list[str]]:
            raise RuntimeError("plan compilation failed")

    assert lazy_df_adapters._has_existing_ordering(_BrokenQueriesDf()) is False


@pytest.mark.parametrize(
    ("queries", "plan", "expect_user_order_preserved"),
    [
        (
            {"queries": ["SELECT a, b FROM t ORDER BY b DESC"]},
            None,
            True,
        ),
        (
            {"queries": ["SELECT a, b FROM t ORDER\n  BY b DESC"]},
            None,
            True,
        ),
        (
            None,
            SimpleNamespace(source_plan=_fake_snowpark_type("Sort")),
            True,
        ),
        (
            {"queries": ["SELECT * FROM (SELECT a, b FROM t ORDER BY b DESC)"]},
            None,
            False,
        ),
        (
            {"queries": ["SELECT ROW_NUMBER() OVER (ORDER BY a) AS rn, b FROM t"]},
            None,
            False,
        ),
        (
            {"queries": ["SELECT 'ORDER BY a' AS a, b FROM t -- ORDER BY b"]},
            None,
            False,
        ),
        (
            {"queries": ["SELECT 'it''s ORDER BY a' AS a, /* ORDER BY b */ b FROM t"]},
            None,
            False,
        ),
        (
            {"queries": [r"SELECT 'it\'s ORDER BY a' AS a, b FROM t"]},
            None,
            False,
        ),
    ],
    ids=[
        "top_level_order_by",
        "multiline_order_by",
        "sort_plan_node",
        "subquery_order_by",
        "window_order_by",
        "quoted_string_and_line_comment",
        "escaped_quote_and_block_comment",
        "backslash_escaped_quote",
    ],
)
def test_snowpark_preserves_existing_user_ordering(
    queries: dict[str, list[str]] | None,
    plan: object | None,
    expect_user_order_preserved: bool,
) -> None:
    """Unsorted paging keeps a top-level user ORDER BY; UI sort overrides it."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"a": [3, 1, 2], "b": [30, 10, 20]}),
        queries=queries,
        plan=plan,
    )
    source = SnowparkDataframeSource(fake)

    chunk = source.load_rows(0, 3)

    if expect_user_order_preserved:
        assert fake.sort_calls == []
        assert chunk.column("a").to_pylist() == [3, 1, 2]
    else:
        assert fake.sort_calls == [(("a", "b"), [True, True])]
        assert chunk.column("a").to_pylist() == [1, 2, 3]

    # An explicit UI sort always applies the user-requested column ordering.
    sorted_chunk = source.load_rows(0, 3, sort=SortSpec("b", descending=True))
    assert sorted_chunk.column("b").to_pylist() == [30, 20, 10]
    assert fake.sort_calls[-1] == (("b", "a"), [False, True])


def test_snowpark_converts_arrow_incompatible_columns_without_retrying() -> None:
    """Arrow-incompatible pandas values are fixed without retrying ORDER BY."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"a": [1, 2], "mixed": [1, "two"]}),
    )
    source = SnowparkDataframeSource(fake)

    chunk = source.load_rows(0, 2)

    assert chunk.column("mixed").to_pylist() == ["1", "two"]
    # Exactly one Snowflake query ran (no false ORDER BY fallback retries).
    assert len(fake.to_pandas_calls) == 1
    assert source._tiebreaker_ordering_enabled is True


def test_snowpark_stabilizes_narrow_int_and_nullable_float_chunks() -> None:
    """Chunk-0 narrow numeric types widen so later wider/nullable chunks align."""

    def make_chunk(offset: int, _limit: int) -> pd.DataFrame:
        if offset == 0:
            return pd.DataFrame(
                {
                    "n": pd.Series([1, 2], dtype="int8"),
                    "u": pd.Series([1, 2], dtype="uint8"),
                    "f": pd.Series([1.5, 2.5], dtype="float32"),
                }
            )
        return pd.DataFrame(
            {
                "n": pd.Series([1000.0, float("nan")], dtype="float64"),
                "u": pd.Series([1000, 2000], dtype="uint16"),
                "f": pd.Series([1e100, float("nan")], dtype="float64"),
            }
        )

    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"n": [1, 2, 1000], "u": [1, 2, 1000], "f": [1.5, 2.5, 3.5]}),
        chunk_factory=make_chunk,
    )
    source = SnowparkDataframeSource(fake)

    assert source.schema.field("n").type == pa.int64()
    assert source.schema.field("u").type == pa.uint64()
    assert source.schema.field("f").type == pa.float64()
    pandas_meta = json.loads((source.schema.metadata or {})[b"pandas"])
    assert pandas_meta["index_columns"] == ["__index_level_0__"]
    assert len(pandas_meta["column_indexes"]) == 1
    assert [col["field_name"] for col in pandas_meta["columns"]] == [
        "__index_level_0__"
    ]

    chunk1 = source.load_rows(2, 2)
    assert chunk1.schema.equals(source.schema, check_metadata=True)
    assert chunk1.column("n").to_pylist() == [1000, None]
    assert chunk1.column("u").to_pylist() == [1000, 2000]
    assert chunk1.column("f").to_pylist() == [1e100, None]


def test_snowpark_sort_tiebreaker_failure_degrades_after_user_ordered_probe() -> None:
    """Sorted paging degrades to the primary sort column when a tiebreaker fails."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"a": [1, 2, 3], "b": [3, 2, 1]}),
        queries={"queries": ["SELECT a, b FROM t ORDER BY b DESC"]},
        unorderable_columns={"a"},
    )
    source = SnowparkDataframeSource(fake)
    # Chunk 0 preserved user ordering without attempting full ORDER BY.
    _ = source.schema
    assert source._tiebreaker_ordering_enabled is True

    chunk = source.load_rows(0, 3, sort=SortSpec("b"))

    assert chunk.column("b").to_pylist() == [1, 2, 3]
    assert fake.sort_calls == [(("b", "a"), [True, True]), (("b",), [True])]
    assert source._tiebreaker_ordering_enabled is False


@pytest.mark.parametrize(
    ("snowpark_type", "expected_arrow_type"),
    [
        (_fake_snowpark_type("IntegerType"), pa.int64()),
        (_fake_snowpark_type("DoubleType"), pa.float64()),
        (_fake_snowpark_type("DecimalType", precision=10, scale=2), pa.float64()),
        (_fake_snowpark_type("BooleanType"), pa.bool_()),
        (_fake_snowpark_type("BinaryType"), pa.binary()),
        (_fake_snowpark_type("TimeType"), pa.time64("us")),
        (_fake_snowpark_type("TimestampType"), pa.timestamp("ns")),
        (
            _fake_snowpark_type("TimestampType", tz=SimpleNamespace(value="ntz")),
            pa.timestamp("ns"),
        ),
        (
            _fake_snowpark_type("TimestampType", tz=SimpleNamespace(value="ltz")),
            None,
        ),
        (
            _fake_snowpark_type("TimestampType", tz=SimpleNamespace(value="tz")),
            None,
        ),
        (_fake_snowpark_type("CustomUnknownType"), None),
    ],
    ids=[
        "integer",
        "double",
        "decimal_nonzero_scale",
        "boolean",
        "binary",
        "time",
        "timestamp_default",
        "timestamp_ntz",
        "timestamp_ltz",
        "timestamp_tz",
        "unknown",
    ],
)
def test_snowpark_datatype_to_arrow_mapping(
    snowpark_type: object, expected_arrow_type: pa.DataType | None
) -> None:
    """Snowpark field datatypes map to the expected canonical Arrow types."""
    assert lazy_df_adapters._snowpark_datatype_to_arrow(snowpark_type) == (
        expected_arrow_type
    )


def test_snowpark_stabilizes_all_null_first_page_using_snowpark_schema() -> None:
    """All-NULL columns in chunk 0 resolve their Arrow types from Snowpark schema."""
    ns_timestamp = pd.Timestamp("2026-01-02 03:04:05.123456789")

    def make_chunk(offset: int, _limit: int) -> pd.DataFrame:
        if offset == 0:
            return pd.DataFrame(
                {
                    "label": [None, None],
                    "qty": [None, None],
                    "day": [None, None],
                    "ts": [None, None],
                }
            )
        return pd.DataFrame(
            {
                "label": ["alpha", None],
                "qty": pd.Series([500, 600], dtype="int16"),
                "day": [dt.date(2026, 1, 2), None],
                "ts": pd.Series([ns_timestamp, pd.NaT]),
            }
        )

    fake = _FakeSnowparkDataFrame(
        pd.DataFrame(
            {
                "label": ["x"],
                "qty": [1],
                "day": [dt.date(2026, 1, 1)],
                "ts": [ns_timestamp],
            }
        ),
        snowpark_schema=_fake_snowpark_schema(
            ("label", _fake_snowpark_type("StringType")),
            ("qty", _fake_snowpark_type("DecimalType", precision=10, scale=0)),
            ("day", _fake_snowpark_type("DateType")),
            ("ts", _fake_snowpark_type("TimestampType")),
        ),
        chunk_factory=make_chunk,
    )
    source = SnowparkDataframeSource(fake)

    assert source.schema.field("label").type == pa.string()
    assert source.schema.field("qty").type == pa.int64()
    assert source.schema.field("day").type == pa.date32()
    assert source.schema.field("ts").type == pa.timestamp("ns")

    chunk1 = source.load_rows(2, 2)
    assert chunk1.schema.equals(source.schema)
    assert chunk1.column("label").to_pylist() == ["alpha", None]
    assert chunk1.column("qty").to_pylist() == [500, 600]
    assert chunk1.column("day").to_pylist() == [dt.date(2026, 1, 2), None]
    assert chunk1.column("ts").to_pandas().iloc[0] == ns_timestamp
    assert pd.isna(chunk1.column("ts").to_pandas().iloc[1])


def test_snowpark_stabilizes_decimal_precision_across_chunks() -> None:
    """Decimal columns widen to precision 38 so wider values in later chunks fit."""

    def make_chunk(offset: int, _limit: int) -> pd.DataFrame:
        if offset == 0:
            return pd.DataFrame({"amt": [Decimal("1.23"), Decimal("4.56")]})
        return pd.DataFrame({"amt": [Decimal("123456.78"), None]})

    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"amt": [Decimal("1.23")]}),
        chunk_factory=make_chunk,
    )
    source = SnowparkDataframeSource(fake)

    assert source.schema.field("amt").type == pa.decimal128(38, 2)

    chunk1 = source.load_rows(2, 2)
    assert chunk1.schema.equals(source.schema)
    assert chunk1.column("amt").to_pylist() == [Decimal("123456.78"), None]


def test_snowpark_limit_zero_short_circuits_without_query_or_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A zero-limit request returns an empty table without querying Snowflake."""
    fake = _make_fake_snowpark_df()
    source = SnowparkDataframeSource(fake)
    _ = source.schema
    warnings = _capture_warnings(monkeypatch)

    chunk = source.load_rows(200_000, 0)

    assert chunk.num_rows == 0
    assert chunk.schema.equals(source.schema)
    assert len(fake.limit_calls) == 1
    assert warnings == []


def test_snowpark_caches_columns_metadata_across_chunks() -> None:
    """Immutable column metadata is read once per source, not on every chunk."""
    fake = _make_fake_snowpark_df(10)
    source = SnowparkDataframeSource(fake)

    source.load_rows(1, 2)
    source.load_rows(3, 2)
    source.load_rows(0, 2, sort=SortSpec("b"))

    assert fake.columns_calls == 1


def test_snowpark_schema_probe_degrades_when_ordering_unsupported() -> None:
    """The first-page schema probe falls back to an unordered query when no column is orderable."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"a": [1, 2], "b": [3, 4]}),
        unorderable_columns={"a", "b"},
    )
    source = SnowparkDataframeSource(fake)

    assert source.schema.names == ["a", "b", "__index_level_0__"]
    assert fake.sort_calls == [(("a", "b"), [True, True])]
    assert fake.to_pandas_calls[-1][0] is None


@pytest.mark.parametrize(
    ("total_rows", "requested_limit", "expected_rows", "expected_limit_calls"),
    [
        (DEFAULT_PAGE_SIZE + 1, 7, 7, [(DEFAULT_PAGE_SIZE, 0)]),
        (
            DEFAULT_PAGE_SIZE + 1,
            DEFAULT_PAGE_SIZE + 1,
            DEFAULT_PAGE_SIZE + 1,
            [(DEFAULT_PAGE_SIZE, 0), (DEFAULT_PAGE_SIZE + 1, 0)],
        ),
        (10, DEFAULT_PAGE_SIZE + 1, 10, [(DEFAULT_PAGE_SIZE, 0)]),
    ],
    ids=[
        "sliced_from_cached_page",
        "oversized_request_requeries",
        "short_cached_page_is_complete",
    ],
)
def test_snowpark_initial_page_cache_behavior(
    total_rows: int,
    requested_limit: int,
    expected_rows: int,
    expected_limit_calls: list[tuple[int, int]],
) -> None:
    """First-page requests reuse the cached schema probe only when it covers them."""
    fake = _make_fake_snowpark_df(total_rows)
    source = SnowparkDataframeSource(fake)
    _ = source.schema

    chunk = source.load_rows(0, requested_limit)

    assert chunk.num_rows == expected_rows
    assert fake.limit_calls == expected_limit_calls


def test_snowpark_later_chunks_align_to_canonical_schema() -> None:
    """Later query results are reordered and cast to the canonical schema."""

    def make_chunk(offset: int, _limit: int) -> pd.DataFrame:
        if offset == 0:
            return pd.DataFrame({"a": [0, 1], "b": [0, 2]})
        return pd.DataFrame(
            {
                "b": pd.Series([4], dtype="int32"),
                "a": pd.Series([2], dtype="int32"),
            }
        )

    fake = _FakeSnowparkDataFrame(_make_pandas_df(), chunk_factory=make_chunk)
    source = SnowparkDataframeSource(fake)
    _ = source.schema

    chunk = source.load_rows(1, 1)

    assert chunk.schema.names == ["a", "b", "__index_level_0__"]
    assert chunk.schema.equals(source.schema, check_metadata=True)
    assert chunk.column("a").to_pylist() == [2]


def test_snowpark_range_index_preserves_page_offsets() -> None:
    """Materialized RangeIndex carries exact page offsets across chunks."""
    fake = _make_fake_snowpark_df(10)
    source = SnowparkDataframeSource(fake)

    page0 = source.load_rows(0, 3)
    page1 = source.load_rows(5, 3)

    df0 = dataframe_util.convert_arrow_bytes_to_pandas_df(
        dataframe_util.convert_arrow_table_to_arrow_bytes(page0)
    )
    df1 = dataframe_util.convert_arrow_bytes_to_pandas_df(
        dataframe_util.convert_arrow_table_to_arrow_bytes(page1)
    )
    assert list(df0.index) == [0, 1, 2]
    assert list(df1.index) == [5, 6, 7]
    assert df0.index.name is None
    assert list(df1.columns) == ["a", "b"]


def test_snowpark_sorted_pages_use_view_position_range_index() -> None:
    """Sorted Snowpark chunks number the RangeIndex by view position."""
    fake = _make_fake_snowpark_df(10)
    source = SnowparkDataframeSource(fake)

    page0 = source.load_rows(0, 3, sort=SortSpec("a", descending=True))
    page1 = source.load_rows(3, 3, sort=SortSpec("a", descending=True))

    df0 = dataframe_util.convert_arrow_bytes_to_pandas_df(
        dataframe_util.convert_arrow_table_to_arrow_bytes(page0)
    )
    df1 = dataframe_util.convert_arrow_bytes_to_pandas_df(
        dataframe_util.convert_arrow_table_to_arrow_bytes(page1)
    )
    assert df0["a"].tolist() == [9, 8, 7]
    assert list(df0.index) == [0, 1, 2]
    assert df1["a"].tolist() == [6, 5, 4]
    assert list(df1.index) == [3, 4, 5]


def test_snowpark_range_index_avoids_column_name_collision() -> None:
    """A data column named ``__index_level_0__`` does not collide with the RangeIndex."""
    fake = _FakeSnowparkDataFrame(
        pd.DataFrame({"__index_level_0__": [10, 20, 30], "b": [1, 2, 3]})
    )
    source = SnowparkDataframeSource(fake)

    chunk = source.load_rows(1, 2)
    df = dataframe_util.convert_arrow_bytes_to_pandas_df(
        dataframe_util.convert_arrow_table_to_arrow_bytes(chunk)
    )
    assert list(df.index) == [1, 2]
    assert list(df.columns) == ["__index_level_0__", "b"]
    assert df["__index_level_0__"].tolist() == [20, 30]


def test_snowpark_warns_once_for_concurrent_deep_offsets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Concurrent deep-offset requests emit one warning per source."""
    source = SnowparkDataframeSource(_make_fake_snowpark_df())
    warnings = _capture_warnings(monkeypatch)
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [
            executor.submit(source.load_rows, 100_001 + offset, 1)
            for offset in range(4)
        ]
        for future in futures:
            future.result()

    assert len(warnings) == 1
    assert "Requesting a deep offset" in warnings[0]


def test_snowpark_concurrent_chunk_loads_run_in_parallel() -> None:
    """Post-init chunk queries run concurrently on thread-safe Snowpark sessions."""
    session = _FakeSnowparkSession(thread_safe=True)
    fake = _FakeSnowparkDataFrame(_make_pandas_df(), session=session)
    source = SnowparkDataframeSource(fake)
    _ = source.schema
    session.query_barrier = threading.Barrier(2)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(source.load_rows, 1, 1)
        second = executor.submit(source.load_rows, 2, 1)
        first.result()
        second.result()

    assert session.max_active_queries == 2


@pytest.mark.parametrize(
    ("snowpark_df", "expected_error_match"),
    [
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(), session=_FakeSnowparkSession(thread_safe=False)
            ),
            "thread-safe sessions enabled",
        ),
        (
            SimpleNamespace(session=None),
            "thread-safe sessions enabled",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={"queries": ["CREATE TABLE t (a INT)"]},
            ),
            "command-backed Snowpark",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={
                    "queries": [
                        "INSERT INTO t VALUES (1)",
                        "SELECT * FROM TABLE(RESULT_SCAN(LAST_QUERY_ID()))",
                    ]
                },
            ),
            "command-backed Snowpark",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={"queries": ["SHOW TABLES"]},
            ),
            "command-backed Snowpark",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={"queries": ["SELECT a FROM t; DROP TABLE t"]},
            ),
            "command-backed Snowpark",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={
                    "queries": ["SELECT a, b FROM t"],
                    "post_actions": ["DROP TABLE IF EXISTS tmp"],
                },
            ),
            "post-action",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                plan=SimpleNamespace(
                    source_plan=_fake_snowpark_type("SnowflakeCreateTable")
                ),
            ),
            "command or write plans",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                plan=SimpleNamespace(source_plan=_fake_snowpark_type("Limit")),
            ),
            "top-level `LIMIT`",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={"queries": ["SELECT a, b FROM t ORDER BY b DESC LIMIT 20000"]},
            ),
            "top-level `LIMIT`",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={
                    "queries": [
                        "SELECT a, b FROM t ORDER BY b DESC FETCH NEXT 20000 ROWS ONLY"
                    ]
                },
            ),
            "top-level `LIMIT`",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={
                    "queries": [
                        (
                            "WITH my_proc AS PROCEDURE () RETURNS INT LANGUAGE SQL AS "
                            "$$ BEGIN INSERT INTO t VALUES (1); RETURN 1; END; $$ "
                            "CALL my_proc()"
                        )
                    ]
                },
            ),
            "command-backed Snowpark",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={},
            ),
            "could not verify",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={"queries": []},
            ),
            "could not verify",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={"queries": ["SELECT a, b FROM t ORDER BY b DESC"]},
                plan=SimpleNamespace(source_plan=_fake_snowpark_type("SelectSQL")),
            ),
            "raw `Session.sql\\(\\)` queries",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries=None,
            ),
            "could not verify",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={"queries": ["SELECT * FROM TABLE(RESULT_SCAN(-1))"]},
            ),
            "LAST_QUERY_ID",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={
                    "queries": ["SELECT * FROM TABLE(RESULT_SCAN(LAST_QUERY_ID()))"]
                },
            ),
            "LAST_QUERY_ID",
        ),
        (
            _FakeSnowparkDataFrame(
                _make_pandas_df(),
                queries={"queries": ["SELECT TOP 20000 a, b FROM t ORDER BY b DESC"]},
            ),
            "top-level `LIMIT`",
        ),
    ],
    ids=[
        "non_thread_safe_session",
        "missing_session",
        "create_table_sql",
        "dml_with_result_scan",
        "show_command_sql",
        "multi_statement_sql",
        "post_actions",
        "create_table_plan_node",
        "limit_plan_node",
        "top_level_limit_sql",
        "top_level_fetch_sql",
        "anonymous_stored_procedure_with",
        "missing_queries_key",
        "empty_queries_list",
        "select_sql_with_order_by",
        "none_queries",
        "relative_result_scan",
        "last_query_id_result_scan",
        "select_top_sql",
    ],
)
def test_try_create_native_source_rejects_ineligible_snowpark_plans(
    monkeypatch: pytest.MonkeyPatch,
    snowpark_df: object,
    expected_error_match: str,
) -> None:
    """Ineligible Snowpark plans fall back for auto mode and raise for ``lazy=True``."""
    debug_messages: list[str] = []
    info_messages: list[str] = []
    monkeypatch.setattr(
        lazy_df_adapters._LOGGER,
        "debug",
        lambda message, *args, **_kwargs: debug_messages.append(message % args),
    )
    monkeypatch.setattr(
        lazy_df_adapters._LOGGER,
        "info",
        lambda message, *args, **_kwargs: info_messages.append(message % args),
    )
    monkeypatch.setattr(dataframe_util, "is_polars_lazyframe", lambda _data: False)
    monkeypatch.setattr(
        dataframe_util, "is_snowpark_data_object", lambda data: data is snowpark_df
    )

    assert try_create_native_source(snowpark_df, lazy=None) is None
    assert info_messages == []
    assert len(debug_messages) == 1
    assert "lazy=True" not in debug_messages[0]
    with pytest.raises(StreamlitAPIException, match=expected_error_match):
        try_create_native_source(snowpark_df, lazy=True)


def test_try_create_native_source_rejects_nested_offset_order_by(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Raw SQL plans whose ``limit(..., offset=...)`` drops outer ``ORDER BY`` are rejected."""

    class _NestedLimitSnowpark(_FakeSnowparkDataFrame):
        def limit(self, n: int, offset: int = 0) -> _FakeSnowparkDataFrame:
            inner = (self.queries or {})["queries"][-1]
            return _FakeSnowparkDataFrame(
                self._state.pdf,
                session=self._state.session,
                queries={
                    "queries": [f"SELECT * FROM ({inner}) LIMIT {n} OFFSET {offset}"]
                },
            )

    nested_sql_df = _NestedLimitSnowpark(
        _make_pandas_df(),
        queries={"queries": ["SELECT a, b FROM t ORDER BY b DESC"]},
    )
    monkeypatch.setattr(dataframe_util, "is_polars_lazyframe", lambda _data: False)
    monkeypatch.setattr(
        dataframe_util, "is_snowpark_data_object", lambda data: data is nested_sql_df
    )

    assert try_create_native_source(nested_sql_df, lazy=None) is None
    with pytest.raises(StreamlitAPIException, match="not preserved when paginating"):
        try_create_native_source(nested_sql_df, lazy=True)


def test_try_create_native_source_rejects_broken_snowpark_queries_property(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failed ``queries`` compilation rejects Snowpark lazy loading safely."""

    class _BrokenQueriesSnowpark:
        session = _FakeSnowparkSession(thread_safe=True)

        @property
        def queries(self) -> dict[str, list[str]]:
            raise RuntimeError("plan compilation failed")

    broken = _BrokenQueriesSnowpark()
    monkeypatch.setattr(dataframe_util, "is_polars_lazyframe", lambda _data: False)
    monkeypatch.setattr(
        dataframe_util, "is_snowpark_data_object", lambda data: data is broken
    )

    assert try_create_native_source(broken, lazy=None) is None
    with pytest.raises(StreamlitAPIException, match="could not verify"):
        try_create_native_source(broken, lazy=True)


def test_try_create_native_source_rejects_paginated_pre_action_result_scan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Queries whose offset-paginated plan adds a pre-action RESULT_SCAN are rejected."""

    class _PreActionLimitSnowpark(_FakeSnowparkDataFrame):
        def limit(self, n: int, offset: int = 0) -> _FakeSnowparkDataFrame:
            inner = (self.queries or {})["queries"][-1]
            return _FakeSnowparkDataFrame(
                self._state.pdf,
                session=self._state.session,
                queries={
                    "queries": [
                        inner,
                        f"SELECT * FROM TABLE(RESULT_SCAN(LAST_QUERY_ID())) LIMIT {n} OFFSET {offset}",
                    ]
                },
            )

    commented_df = _PreActionLimitSnowpark(
        _make_pandas_df(),
        queries={"queries": ["-- leading comment\nSELECT a, b FROM t"]},
    )
    monkeypatch.setattr(dataframe_util, "is_polars_lazyframe", lambda _data: False)
    monkeypatch.setattr(
        dataframe_util, "is_snowpark_data_object", lambda data: data is commented_df
    )

    assert try_create_native_source(commented_df, lazy=None) is None
    with pytest.raises(StreamlitAPIException, match="RESULT_SCAN"):
        try_create_native_source(commented_df, lazy=True)


def test_try_create_native_source_rejects_non_dict_paginated_queries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-dict ``paged.queries`` fails closed instead of skipping paginated checks."""

    class _NonDictPagedQueriesSnowpark(_FakeSnowparkDataFrame):
        def limit(self, n: int, offset: int = 0) -> object:
            return SimpleNamespace(queries=None)

    unexpected_df = _NonDictPagedQueriesSnowpark(_make_pandas_df())
    monkeypatch.setattr(dataframe_util, "is_polars_lazyframe", lambda _data: False)
    monkeypatch.setattr(
        dataframe_util, "is_snowpark_data_object", lambda data: data is unexpected_df
    )

    assert try_create_native_source(unexpected_df, lazy=None) is None
    with pytest.raises(StreamlitAPIException, match="could not verify"):
        try_create_native_source(unexpected_df, lazy=True)


def test_try_create_native_source_skips_auto_lazy_for_cache_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Snowpark ``cache_result()`` tables stay eager in auto mode but allow ``lazy=True``."""
    cached_df = _FakeSnowparkDataFrame(_make_pandas_df())
    cached_df.is_cached = True  # type: ignore[attr-defined]
    monkeypatch.setattr(dataframe_util, "is_polars_lazyframe", lambda _data: False)
    monkeypatch.setattr(
        dataframe_util, "is_snowpark_data_object", lambda data: data is cached_df
    )

    assert try_create_native_source(cached_df, lazy=None) is None
    assert isinstance(
        try_create_native_source(cached_df, lazy=True), SnowparkDataframeSource
    )


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM TABLE(RESULT_SCAN /* comment */ (-1))",
        "SELECT * FROM TABLE(RESULT_SCAN -- comment\n (-1))",
    ],
    ids=["block_comment_before_paren", "line_comment_before_paren"],
)
def test_try_create_native_source_rejects_commented_relative_result_scan(
    monkeypatch: pytest.MonkeyPatch,
    sql: str,
) -> None:
    """Comments between ``RESULT_SCAN`` and ``(`` do not bypass the relative-scan guard."""
    fake = _FakeSnowparkDataFrame(_make_pandas_df(), queries={"queries": [sql]})
    monkeypatch.setattr(dataframe_util, "is_polars_lazyframe", lambda _data: False)
    monkeypatch.setattr(
        dataframe_util, "is_snowpark_data_object", lambda data: data is fake
    )

    assert try_create_native_source(fake, lazy=None) is None
    with pytest.raises(StreamlitAPIException, match="RESULT_SCAN"):
        try_create_native_source(fake, lazy=True)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT a, b FROM t;",
        "/* lead */ WITH cte AS (SELECT a FROM t) SELECT a FROM cte",
        "WITH cte AS (SELECT 1 AS call, 2 AS x) SELECT call, x AS procedure FROM cte",
        "SELECT * FROM TABLE(RESULT_SCAN('01b2c3d4-0000-0000-0000-000000000000'))",
        "SELECT * FROM TABLE(RESULT_SCAN /* fixed */ ('01b2c3d4-0000-0000-0000-000000000000'))",
        "SELECT last_query_id, b FROM audit_log",
        "SELECT top, b FROM t",
        "SELECT * FROM (SELECT a, b FROM t LIMIT 100) sub",
        "(SELECT a FROM t1) UNION ALL (SELECT a FROM t2)",
    ],
    ids=[
        "trailing_semicolon",
        "comment_and_cte",
        "cte_selecting_call_and_procedure_alias",
        "fixed_query_id_result_scan",
        "commented_fixed_query_id_result_scan",
        "column_named_last_query_id",
        "column_named_top",
        "subquery_limit",
        "parenthesized_union",
    ],
)
def test_try_create_native_source_accepts_safe_snowpark_read_queries(
    monkeypatch: pytest.MonkeyPatch,
    sql: str,
) -> None:
    """Read-only Snowpark SELECT/WITH queries without top-level LIMIT are eligible."""
    fake = _FakeSnowparkDataFrame(_make_pandas_df(), queries={"queries": [sql]})
    monkeypatch.setattr(dataframe_util, "is_polars_lazyframe", lambda _data: False)
    monkeypatch.setattr(
        dataframe_util, "is_snowpark_data_object", lambda data: data is fake
    )

    assert isinstance(
        try_create_native_source(fake, lazy=None), SnowparkDataframeSource
    )


def test_snowpark_schema_from_empty_result() -> None:
    """Schema derivation and paging work when the first page returns no rows."""
    fake = _make_fake_snowpark_df(0)
    source = SnowparkDataframeSource(fake)

    assert source.schema.names == ["a", "b", "__index_level_0__"]
    assert source.load_rows(0, 5).num_rows == 0


def test_align_to_schema_handles_duplicate_column_names() -> None:
    """_align_to_schema does not crash on tables with duplicate column names."""
    schema = pa.schema([("a", pa.int64()), ("a", pa.int64())])
    table = pa.Table.from_arrays(
        [pa.array([1], type=pa.int32()), pa.array([2], type=pa.int32())],
        names=["a", "a"],
    )

    aligned = _align_to_schema(table, schema)

    assert aligned.schema.equals(schema)
    assert aligned.column(0).to_pylist() == [1]
    assert aligned.column(1).to_pylist() == [2]


class _FakeCollected:
    """Minimal Polars ``collect()`` result used by ``PolarsLazyFrameSource``."""

    def __init__(self, table: pa.Table, item: int = 0) -> None:
        self._table = table
        self._item = item

    def item(self) -> int:
        return self._item

    def to_arrow(self) -> pa.Table:
        return self._table


class _FakeLazyFrame:
    """Stand-in for a Polars LazyFrame that Streamlit's adapter can drive."""

    def __init__(
        self,
        table: pa.Table,
        *,
        support_with_row_index: bool = True,
        sort_calls: list[tuple[list[str], list[bool] | None]] | None = None,
    ) -> None:
        self._table = table
        self._row_count = table.num_rows
        self.collect_count = 0
        self.sort_calls = sort_calls if sort_calls is not None else []
        if support_with_row_index:
            self.with_row_index = self._with_row_index

    def _clone(self, table: pa.Table) -> _FakeLazyFrame:
        return _FakeLazyFrame(
            table,
            support_with_row_index=hasattr(self, "with_row_index"),
            sort_calls=self.sort_calls,
        )

    def select(self, _expr: object) -> _FakeLazyFrame:
        return self

    def collect(self) -> _FakeCollected:
        self.collect_count += 1
        return _FakeCollected(self._table, item=self._row_count)

    def head(self, n: int) -> _FakeLazyFrame:
        return self._clone(self._table.slice(0, n))

    def slice(self, offset: int, limit: int) -> _FakeLazyFrame:
        return self._clone(self._table.slice(offset, limit))

    def _with_row_index(self, name: str) -> _FakeLazyFrame:
        index = pa.array(range(self._table.num_rows), type=pa.int64())
        return self._clone(self._table.append_column(name, index))

    def with_row_count(self, name: str) -> _FakeLazyFrame:
        return self._with_row_index(name)

    def sort(
        self, columns: list[str], descending: list[bool] | None = None
    ) -> _FakeLazyFrame:
        desc_flags = (
            list(descending) if descending is not None else [False] * len(columns)
        )
        self.sort_calls.append((list(columns), list(desc_flags)))
        column_values = [self._table.column(name).to_pylist() for name in columns]

        def _compare(left: int, right: int) -> int:
            for values, desc in zip(column_values, desc_flags, strict=True):
                left_key = (values[left] is None, values[left])
                right_key = (values[right] is None, values[right])
                if left_key == right_key:
                    continue
                # None sorts last when ascending and first when descending.
                less = left_key < right_key  # type: ignore[operator]
                if desc:
                    return 1 if less else -1
                return -1 if less else 1
            return 0

        order = sorted(range(self._table.num_rows), key=cmp_to_key(_compare))
        return self._clone(self._table.take(pa.array(order)))

    def drop(self, name: str) -> _FakeLazyFrame:
        keep = [col for col in self._table.column_names if col != name]
        return self._clone(self._table.select(keep))


def _sample_table() -> pa.Table:
    return pa.table({"k": [2, 1, 2], "v": [10, 20, 30]})


def _source(
    table: pa.Table | None = None, *, support_with_row_index: bool = True
) -> PolarsLazyFrameSource:
    return PolarsLazyFrameSource(
        _FakeLazyFrame(
            _sample_table() if table is None else table,
            support_with_row_index=support_with_row_index,
        )
    )


@pytest.fixture
def fake_polars() -> Iterator[None]:
    """Install a tiny ``polars`` module so ``row_count`` can import it."""
    with patch.dict("sys.modules", {"polars": SimpleNamespace(len=lambda: object())}):
        yield


def test_align_to_schema_reorders_columns() -> None:
    """_align_to_schema reorders columns to match the canonical schema."""
    schema = pa.schema([("a", pa.int64()), ("b", pa.int64())])
    table = pa.table({"b": [1, 2], "a": [3, 4]})
    aligned = _align_to_schema(table, schema)
    assert aligned.schema.names == ["a", "b"]
    assert aligned.column("a").to_pylist() == [3, 4]


def test_align_to_schema_returns_as_is_on_mismatch() -> None:
    """Incompatible columns are returned as-is rather than raising."""
    schema = pa.schema([("a", pa.int64()), ("missing", pa.int64())])
    table = pa.table({"a": [1, 2], "b": [3, 4]})
    aligned = _align_to_schema(table, schema)
    assert set(aligned.schema.names) == {"a", "b"}


def test_align_to_schema_returns_original_when_already_matching() -> None:
    """Matching schemas skip the cast/reorder path."""
    schema = pa.schema([("a", pa.int64()), ("b", pa.int64())])
    table = pa.table({"a": [1], "b": [2]}, schema=schema)
    assert _align_to_schema(table, schema) is table


def test_try_create_native_source_returns_none_for_plain_object() -> None:
    """Unsupported objects have no native adapter."""
    assert try_create_native_source(object()) is None
    assert try_create_native_source([1, 2, 3]) is None


@pytest.mark.parametrize(
    ("is_polars", "is_snowpark", "expected_type"),
    [
        (False, True, SnowparkDataframeSource),
        (True, True, PolarsLazyFrameSource),
    ],
    ids=["snowpark_detected", "polars_takes_precedence"],
)
def test_try_create_native_source_adapter_selection(
    monkeypatch: pytest.MonkeyPatch,
    is_polars: bool,
    is_snowpark: bool,
    expected_type: type[object],
) -> None:
    """``try_create_native_source`` selects the expected adapter from detectors."""
    monkeypatch.setattr(dataframe_util, "is_polars_lazyframe", lambda _data: is_polars)
    monkeypatch.setattr(
        dataframe_util, "is_snowpark_data_object", lambda _data: is_snowpark
    )

    assert isinstance(try_create_native_source(_make_fake_snowpark_df()), expected_type)


@pytest.mark.require_integration
def test_try_create_native_source_detects_polars_lazyframe() -> None:
    """A Polars LazyFrame yields a PolarsLazyFrameSource."""
    import polars as pl

    source = try_create_native_source(pl.LazyFrame({"a": [1, 2, 3]}))
    assert isinstance(source, PolarsLazyFrameSource)
    assert source.access_mode is AccessMode.RANDOM_ACCESS


@pytest.mark.require_integration
def test_polars_lazyframe_sort_is_deterministic_across_chunks() -> None:
    """Paginated sort over a tie-heavy column returns stable, non-overlapping rows.

    The synthetic row-index tiebreaker orders equal values by their original
    position, so consecutive chunk requests never overlap or skip rows and the
    tiebreaker column does not leak into the returned schema.
    """
    import polars as pl

    # Every value in the sort column "k" is a tie, forcing the tiebreaker.
    lf = pl.LazyFrame({"k": [0] * 100, "v": list(range(100))})
    source = PolarsLazyFrameSource(lf)

    first = source.load_rows(0, 10, sort=SortSpec("k"))
    second = source.load_rows(10, 10, sort=SortSpec("k"))
    first_v = first.column("v").to_pylist()
    second_v = second.column("v").to_pylist()

    assert first_v == list(range(10))
    assert second_v == list(range(10, 20))
    assert set(first_v).isdisjoint(second_v)
    # The tiebreaker column must not leak into the returned schema.
    assert first.schema.names == ["k", "v"]
    assert source.schema.names == ["k", "v"]


@pytest.mark.require_integration
def test_polars_lazyframe_sort_avoids_row_index_name_collision() -> None:
    """Sorting preserves a user column matching the internal tiebreaker name."""
    import polars as pl

    internal_name = PolarsLazyFrameSource._ROW_INDEX_COLUMN
    source = PolarsLazyFrameSource(
        pl.LazyFrame(
            {
                "k": [2, 1, 3],
                internal_name: ["user-a", "user-b", "user-c"],
            }
        )
    )

    chunk = source.load_rows(0, 3, sort=SortSpec("k"))

    assert chunk.schema.names == ["k", internal_name]
    assert chunk.column("k").to_pylist() == [1, 2, 3]
    assert chunk.column(internal_name).to_pylist() == [
        "user-b",
        "user-a",
        "user-c",
    ]


def test_try_create_native_source_builds_polars_adapter_when_detected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """try_create_native_source returns a Polars adapter when detection succeeds."""
    fake = object()
    monkeypatch.setattr(
        dataframe_util,
        "is_polars_lazyframe",
        lambda data: data is fake,
    )
    source = try_create_native_source(fake)
    assert isinstance(source, PolarsLazyFrameSource)


def test_polars_lazyframe_source_exposes_schema_and_row_count(
    fake_polars: None,
) -> None:
    """Schema and row count are cached from the unevaluated frame."""
    source = _source()
    schema = source.schema

    assert source.sortable is True
    assert source.access_mode is AccessMode.RANDOM_ACCESS
    assert schema.names == ["k", "v"]
    # Schema collection uses a cloned frame (``head(0)``), so this counter
    # only records ``row_count``'s ``select(pl.len()).collect()``.
    assert source._lf.collect_count == 0
    assert source.row_count == 3
    assert source._lf.collect_count == 1
    assert source.schema is schema
    # A later read must reuse the cached count instead of collecting again.
    assert source.row_count == 3
    assert source._lf.collect_count == 1


def test_polars_lazyframe_source_load_rows_without_sort() -> None:
    """Unsorted chunks are sliced from the original row order."""
    chunk = _source().load_rows(1, 2)
    assert chunk.column("v").to_pylist() == [20, 30]
    assert chunk.schema.names == ["k", "v"]


def test_polars_lazyframe_source_load_rows_clamps_negative_offset() -> None:
    """Negative offsets and limits are treated as zero."""
    chunk = _source().load_rows(-5, -1)
    assert chunk.num_rows == 0
    assert chunk.schema.names == ["k", "v"]


def test_polars_lazyframe_source_sort_drops_synthetic_row_index() -> None:
    """Sorting adds a synthetic index, then drops it before returning."""
    source = _source()
    chunk = source.load_rows(0, 3, sort=SortSpec("k"))
    assert chunk.column("k").to_pylist() == [1, 2, 2]
    # Tied k=2 rows keep original order via the synthetic row-index key.
    assert chunk.column("v").to_pylist() == [20, 10, 30]
    assert chunk.schema.names == ["k", "v"]
    assert source._lf.sort_calls == [
        (["k", PolarsLazyFrameSource._ROW_INDEX_COLUMN], [False, False])
    ]


def test_polars_lazyframe_source_sort_falls_back_to_with_row_count() -> None:
    """Older Polars APIs without ``with_row_index`` still sort via ``with_row_count``."""
    source = _source(support_with_row_index=False)
    assert not hasattr(source._lf, "with_row_index")
    chunk = source.load_rows(0, 3, sort=SortSpec("k", descending=True))
    assert chunk.column("k").to_pylist() == [2, 2, 1]
    # Tied k=2 rows keep original order via the synthetic row-index key.
    assert chunk.column("v").to_pylist() == [10, 30, 20]
    assert chunk.schema.names == ["k", "v"]
    assert source._lf.sort_calls == [
        (["k", PolarsLazyFrameSource._ROW_INDEX_COLUMN], [True, False])
    ]


def test_polars_lazyframe_source_sort_skips_unknown_column() -> None:
    """A sort column missing from the schema is ignored."""
    chunk = _source().load_rows(0, 3, sort=SortSpec("missing"))
    assert chunk.column("v").to_pylist() == [10, 20, 30]


def test_polars_lazyframe_source_sort_avoids_user_column_name_collision() -> None:
    """A user column matching the internal tiebreaker name is preserved."""
    internal_name = PolarsLazyFrameSource._ROW_INDEX_COLUMN
    chunk = _source(
        pa.table({"k": [2, 1], internal_name: ["user-a", "user-b"]})
    ).load_rows(0, 2, sort=SortSpec("k"))
    assert chunk.schema.names == ["k", internal_name]
    assert chunk.column("k").to_pylist() == [1, 2]
    assert chunk.column(internal_name).to_pylist() == ["user-b", "user-a"]
