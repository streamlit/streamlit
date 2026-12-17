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

import asyncio
import concurrent.futures
import sqlite3
import sys
import threading
from typing import TYPE_CHECKING, Any
from unittest import TestCase
from unittest.mock import MagicMock, patch

import pytest

import streamlit as st
from streamlit.errors import StreamlitAPIException
from streamlit.runtime.caching import cache_background_refresh, cache_utils
from streamlit.runtime.caching.cache_errors import (
    CacheKeyNotFoundError,
    UnevaluatedDataFrameError,
    UnserializableReturnValueError,
)
from streamlit.runtime.caching.cache_type import CacheType
from streamlit.runtime.caching.cache_utils import (
    BoundCachedFunc,
    Cache,
    CachedFunc,
    CachedFuncInfo,
    _get_positional_arg_name,
    get_session_id_or_throw,
)
from streamlit.runtime.caching.cached_message_replay import CachedResult
from streamlit.runtime.scriptrunner_utils import script_run_context
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    SessionIdentity,
    background_identity,
)
from tests.testutil import patch_config_options

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from types import FrameType

_CACHE_DECORATORS = [
    pytest.param(st.cache_data, id="cache_data"),
    pytest.param(st.cache_resource, id="cache_resource"),
]


@pytest.fixture(autouse=True)
def _reset_multiplier_warnings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate the warn-once set so a failed test cannot leak into later ones."""
    monkeypatch.setattr(
        cache_utils, "_warned_background_refresh_ttl_multipliers", set()
    )


def test_background_refresh_ttl_multiplier_defaults_to_two() -> None:
    """The default background-refresh TTL multiplier is 2.0."""
    assert cache_utils._get_background_refresh_hard_ttl(10) == 20


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(3, 3.0, id="integer"),
        pytest.param(3.5, 3.5, id="float"),
        pytest.param("4.5", 4.5, id="float_string"),
    ],
)
def test_background_refresh_ttl_multiplier_accepts_numeric_representations(
    value: object, expected: float
) -> None:
    """Quoted and unquoted TOML numbers must produce the same multiplier.

    ``config.get_option`` returns the raw parsed value rather than coercing it to
    the declared type.
    """
    with patch_config_options({"runner.cacheBackgroundRefreshTTLMultiplier": value}):
        assert cache_utils._get_background_refresh_hard_ttl(10) == expected * 10


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(True, id="bool_true"),
        pytest.param(None, id="none"),
        pytest.param("not-a-number", id="text"),
        pytest.param(float("nan"), id="nan"),
        pytest.param(float("inf"), id="infinity"),
        pytest.param(1, id="one"),
        pytest.param(0, id="zero"),
        pytest.param(-1, id="negative"),
    ],
)
def test_background_refresh_ttl_multiplier_falls_back_for_invalid_values(
    value: object,
) -> None:
    """Malformed values fall back to 2.0 and warn, rather than breaking cache creation."""
    with (
        patch.object(cache_utils._LOGGER, "warning") as mock_warning,
        patch_config_options({"runner.cacheBackgroundRefreshTTLMultiplier": value}),
    ):
        assert cache_utils._get_background_refresh_hard_ttl(10) == 20

    mock_warning.assert_called_once()


def test_background_refresh_ttl_multiplier_warns_once_per_invalid_value() -> None:
    """One bad value can be read for many cache creations, so it must not flood the log."""
    with (
        patch.object(cache_utils._LOGGER, "warning") as mock_warning,
        patch_config_options(
            {"runner.cacheBackgroundRefreshTTLMultiplier": "bad-repeat"}
        ),
    ):
        assert cache_utils._get_background_refresh_hard_ttl(10) == 20
        assert cache_utils._get_background_refresh_hard_ttl(10) == 20

    mock_warning.assert_called_once_with(
        "Ignoring runner.cacheBackgroundRefreshTTLMultiplier=%s: %s Falling "
        "back to the default multiplier of %s.",
        "'bad-repeat'",
        "it must be a finite number greater than 1.0.",
        2.0,
    )


def test_background_refresh_ttl_multiplier_overflow_uses_default() -> None:
    """A finite multiplier that overflows ``ttl * multiplier`` falls back to the default."""
    with (
        patch.object(cache_utils._LOGGER, "warning") as mock_warning,
        patch_config_options({"runner.cacheBackgroundRefreshTTLMultiplier": 1e308}),
    ):
        assert cache_utils._get_background_refresh_hard_ttl(10) == 20

    mock_warning.assert_called_once_with(
        "Ignoring runner.cacheBackgroundRefreshTTLMultiplier=%s: %s Falling "
        "back to the default multiplier of %s.",
        "1e+308",
        "ttl * multiplier overflows to infinity.",
        2.0,
    )


@pytest.fixture
def clear_st_caches() -> Iterator[None]:
    """Clear both caches around a test so entries don't leak between tests."""
    st.cache_data.clear()
    st.cache_resource.clear()
    yield
    st.cache_data.clear()
    st.cache_resource.clear()


def test_multiplier_does_not_affect_foreground_caches() -> None:
    """The multiplier only applies to refresh_mode="background"."""
    with patch_config_options({"runner.cacheBackgroundRefreshTTLMultiplier": 4.0}):
        assert cache_utils.get_hard_ttl_seconds("foreground", 100) == 100


def function_for_testing(
    pos_one: int, pos_two: int, _scope: str, pos_three: int
) -> str:
    """Dummy function for testing function caches."""
    return f"{pos_one}-{pos_two}-{_scope}-{pos_three}"


class GetSessionIdOrThrowTest(TestCase):
    def test_returns_session_when_ctx_set(self):
        """A session ID should be returned when there is a context."""
        fake_session_id = "abcd"
        with patch.object(script_run_context, "get_script_run_ctx") as mock_get_ctx:
            mock_get_ctx.return_value.session_id = fake_session_id
            assert get_session_id_or_throw() == fake_session_id

    def test_raises_exception_when_ctx_unset(self):
        """An exception should be thrown when there is no context."""
        with patch.object(script_run_context, "get_script_run_ctx") as mock_get_ctx:
            mock_get_ctx.return_value = None
            with pytest.raises(StreamlitAPIException):
                get_session_id_or_throw()


def _func_positional(first: int, second: str, third: float) -> None:
    pass


def _func_with_kwonly(a: int, *, kwonly: str) -> None:
    pass


def _func_with_varargs(a: int, *args: str) -> None:
    pass


@pytest.mark.parametrize(
    ("func", "arg_index", "expected"),
    [
        (_func_positional, 0, "first"),
        (_func_positional, 1, "second"),
        (_func_positional, 2, "third"),
        (_func_positional, -1, None),
        (_func_positional, 3, None),
        (_func_with_kwonly, 0, "a"),
        (_func_with_kwonly, 1, None),
        (_func_with_varargs, 0, "a"),
        (_func_with_varargs, 1, None),
    ],
    ids=[
        "first_positional",
        "second_positional",
        "third_positional",
        "negative_index",
        "out_of_range",
        "before_kwonly",
        "kwonly_param",
        "before_varargs",
        "varargs_param",
    ],
)
def test_get_positional_arg_name(
    func: Callable[..., Any], arg_index: int, expected: str | None
) -> None:
    """Returns the parameter name for positional args, None otherwise."""
    assert _get_positional_arg_name(func, arg_index) == expected


def _placeholder_func() -> None:
    """Stand-in for a cached function in tests that only need a reference."""


def _make_info() -> CachedFuncInfo[[], None]:
    return CachedFuncInfo(func=_placeholder_func, hash_funcs=None, show_spinner=False)


@pytest.mark.parametrize(
    "call",
    [
        lambda: Cache().read_result("k"),
        lambda: Cache().write_result("k", "v", []),
        lambda: Cache()._clear(key=None),
        lambda: _make_info().cache_type,
        lambda: _make_info().cached_message_replay_ctx,
        lambda: _make_info().get_function_cache("function_key"),
    ],
    ids=[
        "Cache.read_result",
        "Cache.write_result",
        "Cache._clear",
        "CachedFuncInfo.cache_type",
        "CachedFuncInfo.cached_message_replay_ctx",
        "CachedFuncInfo.get_function_cache",
    ],
)
def test_abstract_members_raise_not_implemented(call: Callable[[], Any]) -> None:
    """Abstract members of the base ``Cache`` / ``CachedFuncInfo`` classes raise."""
    with pytest.raises(NotImplementedError):
        call()


def _build_cached_func() -> CachedFunc[..., Any]:
    info = MagicMock(spec=CachedFuncInfo)
    info.func = _placeholder_func
    info.cache_type = CacheType.DATA
    info.display_name = "tests._placeholder_func"
    info.refresh_mode = "foreground"
    return CachedFunc(info)


def test_cached_func_repr_and_descriptor_protocol() -> None:
    """``CachedFunc.__repr__`` includes the wrapped function, and ``__get__``
    on the class (instance is ``None``) returns ``self``."""
    cached_func = _build_cached_func()

    assert "CachedFunc:" in repr(cached_func)
    assert cached_func.__get__(None, owner=object) is cached_func


def test_bound_cached_func_repr_includes_instance_and_function() -> None:
    """``BoundCachedFunc.__repr__`` includes both the wrapped function and the
    bound instance for easy debugging when inspecting cached methods."""

    class _Sentinel:
        def __repr__(self) -> str:
            return "instance_repr"

    bound = BoundCachedFunc(_build_cached_func(), _Sentinel())
    repr_str = repr(bound)
    assert "BoundCachedFunc:" in repr_str
    assert "instance_repr" in repr_str


def test_cache_clear_only_removes_specified_key() -> None:
    """``Cache.clear(key=...)`` removes the named lock and dispatches to
    ``_clear``; other locks survive and ``clear()`` removes everything."""
    cleared_keys: list[str | None] = []

    class _ConcreteCache(Cache[Any]):
        def _clear(self, key: str | None = None) -> None:
            cleared_keys.append(key)

    cache = _ConcreteCache()
    cache.compute_value_lock("keep_me")
    cache.compute_value_lock("remove_me")

    cache.clear(key="remove_me")
    assert "remove_me" not in cache._value_locks
    assert "keep_me" in cache._value_locks
    assert cleared_keys == ["remove_me"]

    cache.clear()
    assert cache._value_locks == {}
    assert cleared_keys == ["remove_me", None]


def _stack_depth() -> int:
    depth = 0
    frame: FrameType | None = sys._getframe(1)
    while frame is not None:
        depth += 1
        frame = frame.f_back
    return depth


@pytest.mark.parametrize("cache_decorator", _CACHE_DECORATORS)
def test_cached_call_frame_count_on_miss(cache_decorator: Any) -> None:
    """A cached call adds a fixed, small number of frames between the caller and
    the function, which bounds how deep a memoized recursive function can go."""
    depths: list[int] = []

    @cache_decorator
    def recurse(n: int) -> None:
        depths.append(_stack_depth())
        if n > 0:
            recurse(n - 1)

    recurse(1)

    # Each extra frame lowers the recursion depth that memoized recursion
    # reaches before hitting `sys.getrecursionlimit()`.
    assert depths[1] - depths[0] <= 4


class _DictCache(Cache[Any]):
    """Dict-backed cache that relies on the base-class defaults."""

    def __init__(self, fresh_ttl_seconds: float | None = None) -> None:
        super().__init__()
        self.fresh_ttl_seconds = fresh_ttl_seconds
        self._results: dict[str, CachedResult[Any]] = {}

    def read_result(self, value_key: str) -> CachedResult[Any]:
        try:
            return self._results[value_key]
        except KeyError as ex:
            raise CacheKeyNotFoundError(value_key) from ex

    def write_result(self, value_key: str, value: Any, messages: list[Any]) -> None:
        self._results[value_key] = CachedResult(value, messages, "main", "sidebar")

    def _clear(self, key: str | None = None) -> None:
        self._results.clear()


def test_read_result_and_freshness_is_never_stale_by_default() -> None:
    """A cache that doesn't override ``_is_stale`` reports every entry as fresh,
    and a missing key still raises ``CacheKeyNotFoundError``."""
    cache = _DictCache()
    cache.write_result("vk", 42, [])

    read = cache.read_result_and_freshness("vk")

    assert read.result.value == 42
    assert read.is_stale is False
    with pytest.raises(CacheKeyNotFoundError):
        cache.read_result_and_freshness("missing")


@pytest.mark.parametrize(
    ("fresh_ttl_seconds", "expected_records"),
    [
        pytest.param(None, ["old", "new"], id="no_fresh_ttl_keeps_all"),
        pytest.param(10.0, ["new"], id="fresh_ttl_prunes_expired"),
    ],
)
def test_record_refresh_written_prunes_only_with_fresh_ttl(
    fresh_ttl_seconds: float | None, expected_records: list[str]
) -> None:
    """Refresh records are pruned after one fresh TTL, and kept indefinitely when
    the cache has no freshness limit."""
    cache = _DictCache(fresh_ttl_seconds=fresh_ttl_seconds)

    with patch.object(cache_utils, "TTLCACHE_TIMER", side_effect=[0.0, 1000.0]):
        cache.record_refresh_written("old", 0.0)
        cache.record_refresh_written("new", 1000.0)

    assert list(cache._refresh_written) == expected_records
    assert cache.refreshed_since("new", 999.0)


def test_complete_async_compute_ignores_superseded_future() -> None:
    """Completing a future that is no longer the registered claim neither wakes
    nor unregisters the current owner's computation."""
    cache = _DictCache()
    current_future, is_owner, _ = cache.claim_async_compute("vk")
    assert is_owner
    superseded_future: concurrent.futures.Future[None] = concurrent.futures.Future()

    cache.complete_async_compute("vk", superseded_future)

    assert not current_future.done()
    assert not superseded_future.done()
    assert cache.claim_async_compute("vk") == (current_future, False, None)

    cache.complete_async_compute("vk", current_future)

    assert current_future.done()
    assert cache.claim_async_compute("vk")[1] is True


@pytest.mark.usefixtures("clear_st_caches")
@pytest.mark.parametrize(
    ("make_value", "expected_error"),
    [
        pytest.param(
            lambda conn: conn.cursor(),
            UnevaluatedDataFrameError,
            id="unevaluated_cursor",
        ),
        pytest.param(
            lambda _conn: threading.Lock(),
            UnserializableReturnValueError,
            id="plain_unpicklable",
        ),
    ],
)
def test_cache_data_unpicklable_return_value_error(
    make_value: Callable[[sqlite3.Connection], Any], expected_error: type[Exception]
) -> None:
    """An unpicklable return value raises an error that explains how to fix it.

    Unevaluated data objects (here a DB API cursor) get a dedicated error that asks
    the user to materialize the data first.
    """
    conn = sqlite3.connect(":memory:")
    try:

        @st.cache_data
        def load() -> Any:
            return make_value(conn)

        with pytest.raises(expected_error):
            load()
    finally:
        conn.close()


@pytest.mark.usefixtures("clear_st_caches")
@pytest.mark.parametrize("cache_decorator", _CACHE_DECORATORS)
def test_async_owner_returns_result_stored_before_claim(
    cache_decorator: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An async owner whose claim races a just-finished computation returns that
    stored result instead of running the function again."""
    calls: list[int] = []
    claimed: list[tuple[Cache[Any], str]] = []
    original_claim = cache_utils.Cache.claim_async_compute

    def claim_after_concurrent_write(
        cache: Cache[Any], value_key: str
    ) -> cache_utils.AsyncComputeClaim:
        # Simulate another caller storing the result between this caller's
        # optimistic read and its claim.
        cache.write_result(value_key, 99, [])
        claimed.append((cache, value_key))
        return original_claim(cache, value_key)

    monkeypatch.setattr(
        cache_utils.Cache, "claim_async_compute", claim_after_concurrent_write
    )

    @cache_decorator
    async def load() -> int:
        calls.append(1)
        return 1

    assert asyncio.run(load()) == 99
    assert calls == []
    # The owner released its claim, so a later miss can compute again.
    cache, value_key = claimed[0]
    future, is_owner, _ = original_claim(cache, value_key)
    assert is_owner is True
    cache.complete_async_compute(value_key, future)


@pytest.mark.usefixtures("clear_st_caches")
@pytest.mark.parametrize("cache_decorator", _CACHE_DECORATORS)
def test_background_refresh_scheduling_error_serves_stale_and_releases_lock(
    cache_decorator: Any,
) -> None:
    """A failure while scheduling a background refresh is logged, the stale value is
    still served, and the per-key lock is released so a later access can retry."""
    calls: list[int] = []

    @cache_decorator(ttl=10, refresh_mode="background", show_spinner=False)
    def load() -> int:
        calls.append(1)
        return len(calls)

    with patch.object(cache_utils, "TTLCACHE_TIMER", return_value=0):
        assert load() == 1

    with (
        patch.object(cache_utils, "TTLCACHE_TIMER", return_value=15),
        patch.object(
            cache_background_refresh,
            "get_background_refresh_manager",
            side_effect=RuntimeError("refresh pool unavailable"),
        ),
        patch.object(cache_utils._LOGGER, "warning") as mock_warning,
    ):
        assert load() == 1

    mock_warning.assert_called_once_with(
        "Failed to trigger background cache refresh.", exc_info=True
    )
    assert calls == [1]

    # A leaked lock would make the next trigger skip the scheduler entirely.
    with (
        patch.object(cache_utils, "TTLCACHE_TIMER", return_value=16),
        patch.object(
            cache_background_refresh.get_background_refresh_manager(),
            "submit",
            return_value=False,
        ) as mock_submit,
    ):
        assert load() == 1

    mock_submit.assert_called_once()


def test_get_session_id_or_throw_uses_background_identity() -> None:
    """A background identity resolves the session, and no identity still raises."""
    identity = SessionIdentity(
        session_id="requesting-session", user_info={}, context_info=None, url=None
    )

    def read_with_identity() -> str:
        with background_identity(identity):
            return get_session_id_or_throw()

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        assert executor.submit(read_with_identity).result() == "requesting-session"
        with pytest.raises(StreamlitAPIException):
            executor.submit(get_session_id_or_throw).result()
