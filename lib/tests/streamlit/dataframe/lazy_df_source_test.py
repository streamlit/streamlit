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

"""Unit tests for the internal lazy dataframe source protocol and adapters."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from streamlit import dataframe_util
from streamlit.dataframe import lazy_df_source as dataframe_source
from streamlit.dataframe.lazy_df_adapters import SnowparkDataframeSource
from streamlit.dataframe.lazy_df_source import (
    AUTO_LAZY_ROW_THRESHOLD,
    FORCED_LAZY_MIN_ROWS,
    UNEVALUATED_AUTO_LAZY_ROW_THRESHOLD,
    AccessMode,
    EagerDataframeFallback,
    InMemoryDataframeSource,
    SortSpec,
    resolve_lazy_source,
)
from streamlit.dataframe_util import (
    convert_arrow_bytes_to_pandas_df,
    convert_arrow_table_to_arrow_bytes,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitIncompatibleParametersError,
)


def _make_table(num_rows: int) -> pa.Table:
    """Build a simple two-column Arrow table with ``num_rows`` rows."""
    return pa.table({"a": list(range(num_rows)), "b": [x * 2 for x in range(num_rows)]})


class _UnknownRowCountSource:
    """Minimal native-like source that reserves row_count=None for future phases."""

    @property
    def row_count(self) -> int | None:
        return None

    @property
    def schema(self) -> pa.Schema:
        return pa.schema([("a", pa.int64())])

    @property
    def sortable(self) -> bool:
        return False

    @property
    def access_mode(self) -> AccessMode:
        return AccessMode.SEQUENTIAL

    def load_rows(
        self, offset: int, limit: int, *, sort: SortSpec | None = None
    ) -> pa.Table:
        return pa.table({"a": []}, schema=self.schema)


class _FakeSnowparkObject:
    """Minimal Snowpark-like object exercising real native-adapter resolution."""

    def __init__(
        self,
        row_count: int,
        *,
        count_raises: bool = False,
        thread_safe: bool = True,
        queries: dict[str, list[str]] | None = None,
    ) -> None:
        self._row_count = row_count
        self._count_raises = count_raises
        self.session = SimpleNamespace(
            _conn=SimpleNamespace(_thread_safe_session_enabled=thread_safe)
        )
        self.queries = (
            {"queries": ["SELECT * FROM t"], "post_actions": []}
            if queries is None
            else queries
        )
        self.count_calls = 0

    def count(self) -> int:
        self.count_calls += 1
        if self._count_raises:
            raise RuntimeError("Snowflake count query failed")
        return self._row_count


def test_in_memory_source_exposes_metadata() -> None:
    """The in-memory source reports row count, schema, and capability flags."""
    source = InMemoryDataframeSource(_make_table(10))
    assert source.row_count == 10
    assert source.schema.names == ["a", "b"]
    assert source.sortable is True
    assert source.access_mode is AccessMode.RANDOM_ACCESS


def test_in_memory_source_load_rows_slices() -> None:
    """``load_rows`` returns the requested row range with a stable schema."""
    source = InMemoryDataframeSource(_make_table(100))
    chunk = source.load_rows(10, 5)
    assert chunk.num_rows == 5
    assert chunk.column("a").to_pylist() == [10, 11, 12, 13, 14]
    assert chunk.schema.equals(source.schema)


def test_in_memory_source_load_rows_clamps_offset_and_limit() -> None:
    """Negative offsets/limits are clamped instead of raising."""
    source = InMemoryDataframeSource(_make_table(20))
    assert source.load_rows(-5, -5).num_rows == 0
    # Requesting beyond the end returns the available tail only.
    assert source.load_rows(18, 100).num_rows == 2


def test_in_memory_source_sorts_descending() -> None:
    """Server-side descending sort returns rows in the expected order."""
    source = InMemoryDataframeSource(_make_table(50))
    chunk = source.load_rows(0, 3, sort=SortSpec("a", descending=True))
    assert chunk.column("a").to_pylist() == [49, 48, 47]


def test_in_memory_source_computes_concurrent_sort_once() -> None:
    """Concurrent chunks with one sort state share the cached full-table sort."""
    source = InMemoryDataframeSource(_make_table(50))
    original_sort = source._sort_table
    sort_started = threading.Event()
    release_sort = threading.Event()
    call_count = 0

    def slow_sort(sort: SortSpec) -> pa.Table:
        nonlocal call_count
        call_count += 1
        sort_started.set()
        assert release_sort.wait(timeout=5)
        return original_sort(sort)

    source._sort_table = slow_sort  # type: ignore[method-assign]
    sort = SortSpec("a", descending=True)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(source.load_rows, 0, 3, sort=sort)
        assert sort_started.wait(timeout=5)
        second = executor.submit(source.load_rows, 3, 3, sort=sort)
        release_sort.set()
        assert first.result().column("a").to_pylist() == [49, 48, 47]
        assert second.result().column("a").to_pylist() == [46, 45, 44]

    assert call_count == 1


def test_in_memory_source_unsupported_sort_raises() -> None:
    """Unsupported Arrow sorts fail instead of presenting unsorted rows as sorted."""
    source = InMemoryDataframeSource(pa.table({"nested": [[1], [2]]}))

    with pytest.raises(pa.ArrowTypeError, match="Sorting not supported"):
        source.load_rows(0, 2, sort=SortSpec("nested"))


def test_in_memory_source_unknown_sort_column_returns_unsorted() -> None:
    """An unknown sort column is ignored rather than raising."""
    source = InMemoryDataframeSource(_make_table(10))
    chunk = source.load_rows(0, 3, sort=SortSpec("does_not_exist"))
    assert chunk.column("a").to_pylist() == [0, 1, 2]


def test_in_memory_source_not_sortable_ignores_sort() -> None:
    """A non-sortable source ignores the sort state."""
    source = InMemoryDataframeSource(_make_table(10), sortable=False)
    chunk = source.load_rows(0, 3, sort=SortSpec("a", descending=True))
    assert chunk.column("a").to_pylist() == [0, 1, 2]


def test_resolve_returns_none_for_none_data() -> None:
    """``None`` data always renders eagerly."""
    assert resolve_lazy_source(None, True, is_selection_activated=False) is None


def test_resolve_lazy_false_always_eager() -> None:
    """``lazy=False`` keeps eager rendering even for large dataframes."""
    df = pd.DataFrame({"a": np.arange(AUTO_LAZY_ROW_THRESHOLD + 1)})
    assert resolve_lazy_source(df, False, is_selection_activated=False) is None


def test_resolve_auto_lazy_large_pandas() -> None:
    """Large in-memory pandas dataframes auto-switch to lazy for ``lazy=None``."""
    df = pd.DataFrame({"a": np.arange(AUTO_LAZY_ROW_THRESHOLD + 1)})
    source = resolve_lazy_source(df, None, is_selection_activated=False)
    assert isinstance(source, InMemoryDataframeSource)
    assert source.row_count == AUTO_LAZY_ROW_THRESHOLD + 1


def test_resolve_small_pandas_eager_for_auto() -> None:
    """Small in-memory dataframes keep eager rendering for ``lazy=None``."""
    df = pd.DataFrame({"a": np.arange(100)})
    assert resolve_lazy_source(df, None, is_selection_activated=False) is None


def test_resolve_forced_lazy_small_data_short_circuits() -> None:
    """``lazy=True`` keeps eager rendering for inputs at/below the small threshold."""
    df = pd.DataFrame({"a": np.arange(FORCED_LAZY_MIN_ROWS)})
    assert resolve_lazy_source(df, True, is_selection_activated=False) is None


def test_resolve_forced_lazy_medium_data() -> None:
    """``lazy=True`` uses a lazy source for inputs above the small threshold."""
    df = pd.DataFrame({"a": np.arange(FORCED_LAZY_MIN_ROWS + 1)})
    source = resolve_lazy_source(df, True, is_selection_activated=False)
    assert isinstance(source, InMemoryDataframeSource)


def test_in_memory_pandas_source_carries_absolute_index() -> None:
    """Chunks from a pandas source keep absolute index values (not per-chunk 0).

    A default RangeIndex is materialized so a chunk at offset N displays the
    index starting at N rather than restarting at 0.
    """
    df = pd.DataFrame({"a": np.arange(2000)})
    source = resolve_lazy_source(df, True, is_selection_activated=False)
    assert isinstance(source, InMemoryDataframeSource)

    chunk = source.load_rows(500, 5)
    result = convert_arrow_bytes_to_pandas_df(convert_arrow_table_to_arrow_bytes(chunk))
    assert list(result.index) == [500, 501, 502, 503, 504]


def test_in_memory_pandas_source_index_follows_sort() -> None:
    """The materialized index travels with rows through server-side sorting."""
    df = pd.DataFrame({"a": np.arange(2000)})
    source = resolve_lazy_source(df, True, is_selection_activated=False)
    assert isinstance(source, InMemoryDataframeSource)

    chunk = source.load_rows(0, 3, sort=SortSpec("a", descending=True))
    result = convert_arrow_bytes_to_pandas_df(convert_arrow_table_to_arrow_bytes(chunk))
    # Descending sort: the first rows are the last original positions.
    assert list(result.index) == [1999, 1998, 1997]


def test_resolve_forced_lazy_pyarrow_table() -> None:
    """``lazy=True`` works with a pyarrow.Table input."""
    table = _make_table(FORCED_LAZY_MIN_ROWS + 1)
    source = resolve_lazy_source(table, True, is_selection_activated=False)
    assert isinstance(source, InMemoryDataframeSource)


def test_pyarrow_pandas_range_index_is_materialized_for_lazy_chunks() -> None:
    """A metadata-only Arrow RangeIndex keeps absolute values across chunks."""
    table = pa.Table.from_pandas(pd.DataFrame({"a": np.arange(2000)}))
    source = resolve_lazy_source(table, True, is_selection_activated=False)
    assert isinstance(source, InMemoryDataframeSource)

    chunk = source.load_rows(500, 3)
    result = convert_arrow_bytes_to_pandas_df(convert_arrow_table_to_arrow_bytes(chunk))
    assert list(result.index) == [500, 501, 502]

    sorted_chunk = source.load_rows(0, 3, sort=SortSpec("a", descending=True))
    sorted_result = convert_arrow_bytes_to_pandas_df(
        convert_arrow_table_to_arrow_bytes(sorted_chunk)
    )
    assert list(sorted_result.index) == [1999, 1998, 1997]


def _make_multiindex_pandas(num_rows: int) -> pd.DataFrame:
    """Build a pandas DataFrame with two-level (MultiIndex) column headers."""
    columns = pd.MultiIndex.from_tuples(
        [("group1", "a"), ("group1", "b")], names=["level_0", "level_1"]
    )
    return pd.DataFrame(np.arange(num_rows * 2).reshape(num_rows, 2), columns=columns)


@pytest.mark.parametrize("num_rows", [10, FORCED_LAZY_MIN_ROWS + 1])
def test_resolve_multiindex_columns_lazy_true_raises(num_rows: int) -> None:
    """``lazy=True`` rejects MultiIndex columns regardless of input size."""
    df = _make_multiindex_pandas(num_rows)
    with pytest.raises(StreamlitAPIException, match="multi-level"):
        resolve_lazy_source(df, True, is_selection_activated=False)


def test_resolve_multiindex_columns_lazy_none_falls_back_to_eager() -> None:
    """A large MultiIndex-column pandas DataFrame stays eager for ``lazy=None``."""
    df = _make_multiindex_pandas(AUTO_LAZY_ROW_THRESHOLD + 1)
    assert resolve_lazy_source(df, None, is_selection_activated=False) is None


def test_resolve_multiindex_columns_pyarrow_lazy_true_raises() -> None:
    """``lazy=True`` rejects Arrow tables carrying MultiIndex metadata."""
    df = _make_multiindex_pandas(FORCED_LAZY_MIN_ROWS + 1)
    table = pa.Table.from_pandas(df)
    with pytest.raises(StreamlitAPIException, match="multi-level"):
        resolve_lazy_source(table, True, is_selection_activated=False)


def test_resolve_multiindex_columns_pyarrow_lazy_none_falls_back_to_eager() -> None:
    """Arrow tables carrying MultiIndex metadata stay eager for ``lazy=None``."""
    df = _make_multiindex_pandas(AUTO_LAZY_ROW_THRESHOLD + 1)
    table = pa.Table.from_pandas(df)
    assert resolve_lazy_source(table, None, is_selection_activated=False) is None


def test_resolve_single_level_columns_stay_lazy() -> None:
    """A regular (single-level) column DataFrame is still served lazily.

    Guards against the MultiIndex check accidentally excluding normal
    dataframes.
    """
    df = pd.DataFrame(np.arange(2 * (FORCED_LAZY_MIN_ROWS + 1)).reshape(-1, 2))
    source = resolve_lazy_source(df, True, is_selection_activated=False)
    assert isinstance(source, InMemoryDataframeSource)


def test_resolve_forced_lazy_numpy_fallback() -> None:
    """``lazy=True`` converts an arbitrary supported eager input to pandas."""
    data = np.arange(FORCED_LAZY_MIN_ROWS + 1).reshape(-1, 1)
    source = resolve_lazy_source(data, True, is_selection_activated=False)
    assert isinstance(source, InMemoryDataframeSource)
    assert source.row_count == FORCED_LAZY_MIN_ROWS + 1


def test_resolve_small_generator_returns_converted_eager_fallback() -> None:
    """A one-shot input is returned after counting so eager rendering can reuse it."""
    data = ({"a": value} for value in range(3))

    resolved = resolve_lazy_source(data, True, is_selection_activated=False)

    assert isinstance(resolved, EagerDataframeFallback)
    assert resolved.data["a"].tolist() == [0, 1, 2]


def test_resolve_styler_lazy_true_raises() -> None:
    """``lazy=True`` raises for a pandas Styler."""
    styler = pd.DataFrame({"a": [1, 2, 3]}).style
    with pytest.raises(StreamlitAPIException, match="Styler"):
        resolve_lazy_source(styler, True, is_selection_activated=False)


def test_resolve_styler_lazy_none_eager() -> None:
    """``lazy=None`` falls back to eager for a pandas Styler."""
    styler = pd.DataFrame({"a": [1, 2, 3]}).style
    assert resolve_lazy_source(styler, None, is_selection_activated=False) is None


def test_resolve_selection_lazy_true_raises() -> None:
    """``lazy=True`` raises when selections are activated."""
    df = pd.DataFrame({"a": np.arange(FORCED_LAZY_MIN_ROWS + 1)})
    with pytest.raises(
        StreamlitIncompatibleParametersError,
        match=r"`on_select` cannot be used together",
    ):
        resolve_lazy_source(df, True, is_selection_activated=True)


def test_resolve_selection_lazy_none_eager() -> None:
    """``lazy=None`` falls back to eager when selections are activated."""
    df = pd.DataFrame({"a": np.arange(AUTO_LAZY_ROW_THRESHOLD + 1)})
    assert resolve_lazy_source(df, None, is_selection_activated=True) is None


def test_resolve_auto_lazy_native_source_above_unevaluated_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Supported unevaluated objects auto-lazy above the capped-preview threshold."""
    native_source = InMemoryDataframeSource(
        _make_table(UNEVALUATED_AUTO_LAZY_ROW_THRESHOLD + 1)
    )
    monkeypatch.setattr(
        dataframe_source,
        "_try_create_native_source",
        lambda _data, **_kwargs: native_source,
    )

    source = resolve_lazy_source(object(), None, is_selection_activated=False)

    assert source is native_source


def test_resolve_auto_lazy_native_source_at_unevaluated_threshold_stays_eager(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Supported unevaluated objects preserve eager/default preview at <=10k rows."""
    native_source = InMemoryDataframeSource(
        _make_table(UNEVALUATED_AUTO_LAZY_ROW_THRESHOLD)
    )
    monkeypatch.setattr(
        dataframe_source,
        "_try_create_native_source",
        lambda _data, **_kwargs: native_source,
    )

    assert resolve_lazy_source(object(), None, is_selection_activated=False) is None


def test_resolve_forced_lazy_native_source_small_short_circuits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``lazy=True`` keeps bounded native sources eager at <=1,000 rows."""
    native_source = InMemoryDataframeSource(_make_table(FORCED_LAZY_MIN_ROWS))
    monkeypatch.setattr(
        dataframe_source,
        "_try_create_native_source",
        lambda _data, **_kwargs: native_source,
    )

    assert resolve_lazy_source(object(), True, is_selection_activated=False) is None


def test_resolve_auto_lazy_unknown_row_count_native_source_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``lazy=None`` falls back when a native source has no known row count."""
    monkeypatch.setattr(
        dataframe_source,
        "_try_create_native_source",
        lambda _data, **_kwargs: _UnknownRowCountSource(),
    )

    assert resolve_lazy_source(object(), None, is_selection_activated=False) is None


def test_resolve_forced_lazy_unknown_row_count_native_source_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``lazy=True`` rejects unknown-size native sources in Phase 1."""
    monkeypatch.setattr(
        dataframe_source,
        "_try_create_native_source",
        lambda _data, **_kwargs: _UnknownRowCountSource(),
    )

    with pytest.raises(StreamlitAPIException, match="known row count"):
        resolve_lazy_source(object(), True, is_selection_activated=False)


@pytest.mark.parametrize(
    ("lazy", "row_count", "expected_lazy"),
    [
        (None, UNEVALUATED_AUTO_LAZY_ROW_THRESHOLD, False),
        (None, UNEVALUATED_AUTO_LAZY_ROW_THRESHOLD + 1, True),
        (True, FORCED_LAZY_MIN_ROWS, False),
        (True, FORCED_LAZY_MIN_ROWS + 1, True),
    ],
    ids=[
        "auto_at_threshold",
        "auto_above_threshold",
        "forced_at_threshold",
        "forced_above_threshold",
    ],
)
def test_resolve_snowpark_native_source_thresholds(
    monkeypatch: pytest.MonkeyPatch,
    lazy: bool | None,
    row_count: int,
    expected_lazy: bool,
) -> None:
    """Detected Snowpark objects resolve through SnowparkDataframeSource."""
    fake = _FakeSnowparkObject(row_count)
    monkeypatch.setattr(
        dataframe_util,
        "is_snowpark_data_object",
        lambda data: data is fake,
    )

    resolved = resolve_lazy_source(fake, lazy, is_selection_activated=False)

    if expected_lazy:
        assert isinstance(resolved, SnowparkDataframeSource)
        assert resolved.row_count == row_count
    else:
        assert resolved is None
    assert fake.count_calls == 1


def test_resolve_snowpark_count_failure_falls_back_for_auto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``lazy=None`` logs and falls back to the preview path when Snowpark ``count()`` fails."""
    fake = _FakeSnowparkObject(0, count_raises=True)
    info_messages: list[str] = []

    def record_info(message: str, *args: object, **_kwargs: object) -> None:
        info_messages.append(message % args)

    monkeypatch.setattr(
        dataframe_util,
        "is_snowpark_data_object",
        lambda data: data is fake,
    )
    monkeypatch.setattr(dataframe_source._LOGGER, "info", record_info)

    resolved = resolve_lazy_source(fake, None, is_selection_activated=False)

    assert resolved is None
    assert fake.count_calls == 1
    assert len(info_messages) == 1
    assert "Could not determine row count" in info_messages[0]


def test_resolve_snowpark_count_failure_raises_when_forced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit lazy request surfaces a failed Snowpark count as an API error."""
    fake = _FakeSnowparkObject(0, count_raises=True)
    monkeypatch.setattr(
        dataframe_util,
        "is_snowpark_data_object",
        lambda data: data is fake,
    )

    with pytest.raises(StreamlitAPIException, match="could not determine"):
        resolve_lazy_source(fake, True, is_selection_activated=False)


def test_resolve_lazy_false_bypasses_snowpark_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """lazy=False preserves the capped preview without calling Snowpark count."""
    fake = _FakeSnowparkObject(UNEVALUATED_AUTO_LAZY_ROW_THRESHOLD + 1)
    monkeypatch.setattr(
        dataframe_util,
        "is_snowpark_data_object",
        lambda data: data is fake,
    )

    assert resolve_lazy_source(fake, False, is_selection_activated=False) is None
    assert fake.count_calls == 0


@pytest.mark.parametrize(
    ("fake", "expected_error_match"),
    [
        (
            _FakeSnowparkObject(
                UNEVALUATED_AUTO_LAZY_ROW_THRESHOLD + 1, thread_safe=False
            ),
            "thread-safe sessions enabled",
        ),
        (
            _FakeSnowparkObject(
                UNEVALUATED_AUTO_LAZY_ROW_THRESHOLD + 1,
                queries={"queries": ["CREATE TABLE t (a INT)"]},
            ),
            "command-backed Snowpark",
        ),
        (
            _FakeSnowparkObject(
                UNEVALUATED_AUTO_LAZY_ROW_THRESHOLD + 1,
                queries={"queries": ["SELECT a FROM t ORDER BY a LIMIT 20000"]},
            ),
            "top-level `LIMIT`",
        ),
    ],
    ids=["non_thread_safe_session", "command_backed_sql", "top_level_limit"],
)
def test_resolve_ineligible_snowpark_skips_count_before_fallback_or_error(
    monkeypatch: pytest.MonkeyPatch,
    fake: _FakeSnowparkObject,
    expected_error_match: str,
) -> None:
    """Ineligible Snowpark plans never execute ``count()`` under auto or forced mode."""
    monkeypatch.setattr(
        dataframe_util,
        "is_snowpark_data_object",
        lambda data: data is fake,
    )

    assert resolve_lazy_source(fake, None, is_selection_activated=False) is None
    assert fake.count_calls == 0

    with pytest.raises(StreamlitAPIException, match=expected_error_match):
        resolve_lazy_source(fake, True, is_selection_activated=False)
    assert fake.count_calls == 0


def test_resolve_lazy_source_stays_eager_inside_cached_function(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cached functions render eagerly so replayed protos never hold pruned source IDs."""
    from streamlit.runtime.scriptrunner_utils.script_run_context import (
        in_cached_function,
    )

    fake_snowpark = _FakeSnowparkObject(UNEVALUATED_AUTO_LAZY_ROW_THRESHOLD + 1)
    large_df = pd.DataFrame({"a": np.arange(FORCED_LAZY_MIN_ROWS + 1)})
    monkeypatch.setattr(
        dataframe_util,
        "is_snowpark_data_object",
        lambda data: data is fake_snowpark,
    )

    token = in_cached_function.set(True)
    try:
        assert (
            resolve_lazy_source(fake_snowpark, None, is_selection_activated=False)
            is None
        )
        assert (
            resolve_lazy_source(fake_snowpark, True, is_selection_activated=False)
            is None
        )
        assert fake_snowpark.count_calls == 0
        assert resolve_lazy_source(large_df, True, is_selection_activated=False) is None
        # Parameter validation still fails fast inside cached functions.
        with pytest.raises(StreamlitIncompatibleParametersError):
            resolve_lazy_source(large_df, True, is_selection_activated=True)
    finally:
        in_cached_function.reset(token)


@pytest.mark.require_integration
def test_resolve_polars_lazyframe_native_adapter() -> None:
    """A Polars LazyFrame uses the native lazy adapter for ``lazy=True``."""
    import polars as pl

    from streamlit.dataframe.lazy_df_adapters import PolarsLazyFrameSource

    lf = pl.LazyFrame({"a": list(range(5000)), "b": list(range(5000))})
    source = resolve_lazy_source(lf, True, is_selection_activated=False)
    assert isinstance(source, PolarsLazyFrameSource)
    assert source.row_count == 5000
    assert source.schema.names == ["a", "b"]
    chunk = source.load_rows(0, 3, sort=SortSpec("a", descending=True))
    assert chunk.column("a").to_pylist() == [4999, 4998, 4997]


@pytest.mark.require_integration
def test_resolve_auto_lazy_large_polars_dataframe() -> None:
    """Large in-memory Polars dataframes auto-switch to lazy for ``lazy=None``."""
    import polars as pl

    df = pl.DataFrame({"a": list(range(AUTO_LAZY_ROW_THRESHOLD + 1))})
    source = resolve_lazy_source(df, None, is_selection_activated=False)
    assert isinstance(source, InMemoryDataframeSource)
    assert source.row_count == AUTO_LAZY_ROW_THRESHOLD + 1


def test_default_page_size() -> None:
    """The default page size balances initial payload size and scrolling runway."""
    assert dataframe_source.DEFAULT_PAGE_SIZE == 1_000
    assert dataframe_source.MAX_CHUNK_ROWS >= dataframe_source.DEFAULT_PAGE_SIZE


def test_should_lazy_load_in_memory_is_false_when_lazy_disabled() -> None:
    """Explicit ``lazy=False`` never switches an in-memory table to lazy delivery."""
    assert dataframe_source._should_lazy_load_in_memory(False, 10**9) is False


def test_in_memory_source_from_polars_wraps_arrow_table() -> None:
    """Polars in-memory sources wrap the table returned by ``to_arrow()``."""
    table = pa.table({"a": [1, 2, 3]})
    fake_df = MagicMock()
    fake_df.to_arrow.return_value = table
    source = dataframe_source._in_memory_source_from_polars(fake_df)
    assert isinstance(source, InMemoryDataframeSource)
    assert source.row_count == 3
    fake_df.to_arrow.assert_called_once()


class _BoomSource:
    """Dataframe source whose ``row_count`` always fails."""

    @property
    def row_count(self) -> int:
        raise RuntimeError("cannot count")


def test_get_native_row_count_raises_when_lazy_is_forced() -> None:
    """``lazy=True`` surfaces a row-count failure as a user-facing API error."""
    with pytest.raises(StreamlitAPIException, match="could not determine"):
        dataframe_source._get_native_row_count(_BoomSource(), lazy=True)  # type: ignore[arg-type]


def test_get_native_row_count_returns_none_when_lazy_is_not_forced() -> None:
    """Default lazy mode falls back to the preview path if the count fails."""
    assert (
        dataframe_source._get_native_row_count(_BoomSource(), lazy=None)  # type: ignore[arg-type]
        is None
    )


def test_materialize_arrow_table_index_avoids_column_name_collision() -> None:
    """A RangeIndex is materialized under a unique name when the default is taken."""
    df = pd.DataFrame({"__streamlit_lazy_index__": [10, 20], "b": [1, 2]})
    table = pa.Table.from_pandas(df)  # RangeIndex stays in pandas metadata.
    result = dataframe_source._materialize_arrow_table_index(table)
    assert result.column("__streamlit_lazy_index__").to_pylist() == [10, 20]
    assert result.column("___streamlit_lazy_index__").to_pylist() == [0, 1]
    assert "__index_level_0__" not in result.column_names


def test_resolve_lazy_source_returns_large_native_source() -> None:
    """A native source above the forced-lazy minimum is used when AppTest is off."""
    native = MagicMock()
    native.row_count = FORCED_LAZY_MIN_ROWS + 1
    with patch.object(
        dataframe_source, "_try_create_native_source", return_value=native
    ):
        result = resolve_lazy_source(object(), True, is_selection_activated=False)
    assert result is native


def test_resolve_lazy_source_uses_in_memory_polars_above_auto_threshold() -> None:
    """Large in-memory Polars frames auto-switch to lazy when AppTest is off."""

    class _FakePolars:
        height = AUTO_LAZY_ROW_THRESHOLD + 1

        def to_arrow(self) -> pa.Table:
            return pa.table({"a": [0]})

    with (
        patch.object(dataframe_source, "_try_create_native_source", return_value=None),
        patch.object(
            dataframe_source.dataframe_util, "is_polars_dataframe", return_value=True
        ),
    ):
        result = resolve_lazy_source(_FakePolars(), None, is_selection_activated=False)
    assert isinstance(result, InMemoryDataframeSource)


def test_resolve_lazy_source_raises_for_unevaluated_object_without_adapter() -> None:
    """``lazy=True`` rejects unevaluated objects that have no native adapter."""
    with (
        patch.object(dataframe_source, "_try_create_native_source", return_value=None),
        patch.object(
            dataframe_source.dataframe_util,
            "is_unevaluated_data_object",
            return_value=True,
        ),
        patch.object(
            dataframe_source.dataframe_util, "is_polars_dataframe", return_value=False
        ),
    ):
        with pytest.raises(StreamlitAPIException, match="no lazy adapter"):
            resolve_lazy_source(object(), True, is_selection_activated=False)
