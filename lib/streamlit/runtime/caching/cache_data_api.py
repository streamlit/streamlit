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

"""@st.cache_data: pickle-based caching."""

from __future__ import annotations

import pickle  # noqa: S403
import threading
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Literal,
    TypeAlias,
    TypeVar,
    cast,
    overload,
)

from typing_extensions import ParamSpec

import streamlit as st
from streamlit import byte_util, runtime, util
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitIncompatibleParametersError,
    StreamlitValueError,
)
from streamlit.logger import get_logger
from streamlit.runtime.caching import cache_utils
from streamlit.runtime.caching.cache_errors import CacheError, CacheKeyNotFoundError
from streamlit.runtime.caching.cache_miss_reason import CacheMissClassification
from streamlit.runtime.caching.cache_type import CacheType
from streamlit.runtime.caching.cache_utils import (
    Cache,
    CachedFunc,
    CachedFuncInfo,
    CacheScope,
    RefreshMode,
    get_session_id_or_throw,
    make_cached_func_wrapper,
    validate_refresh_mode,
)
from streamlit.runtime.caching.cached_message_replay import (
    CachedMessageReplayContext,
    CachedResult,
    MsgData,
)
from streamlit.runtime.caching.storage import (
    CacheStorage,
    CacheStorageContext,
    CacheStorageError,
    CacheStorageKeyNotFoundError,
    CacheStorageManager,
)
from streamlit.runtime.caching.storage.cache_storage_protocol import (
    InvalidCacheStorageContextError,
)
from streamlit.runtime.caching.storage.dummy_cache_storage import (
    MemoryCacheStorageManager,
)
from streamlit.runtime.caching.storage.in_memory_cache_storage_wrapper import (
    InMemoryCacheStorageWrapper,
)
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.stats import (
    CACHE_MEMORY_FAMILY,
    CacheStat,
    StatsProvider,
    group_cache_stats,
)
from streamlit.time_util import time_to_seconds

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable, Sequence
    from datetime import timedelta

    from streamlit.runtime.caching.hashing import HashFuncsDict
    from streamlit.runtime.freshness import FreshnessSignal

_LOGGER: Final = get_logger(__name__)

CACHE_DATA_MESSAGE_REPLAY_CTX = CachedMessageReplayContext(CacheType.DATA)

# The cache persistence options we support: "disk" or None
CachePersistType: TypeAlias = Literal["disk"] | None


P = ParamSpec("P")
R = TypeVar("R")


class _PollNotSpecified:
    """Sentinel that keeps the public ``poll`` default readable."""

    def __repr__(self) -> str:
        return '"1m"'


_POLL_UNSET = cast("str", _PollNotSpecified())


def _configure_freshness(
    cached_func: CachedFunc[P, R],
    *,
    freshness: (str | list[str] | FreshnessSignal | Callable[[], Hashable] | None),
    poll: float | timedelta | str,
) -> CachedFunc[P, R]:
    """Attach the public freshness declaration to a cached function."""
    if freshness is None:
        if poll is not _POLL_UNSET:
            raise StreamlitAPIException(
                "`poll` can only be used together with `freshness`.",
                error_id="cache-data-poll-without-freshness",
            )
        return cached_func

    from streamlit.runtime import freshness as freshness_runtime

    signal: FreshnessSignal | Callable[[], Hashable]
    if isinstance(freshness, (str, list)):
        signal = freshness_runtime.create_snowflake_object_signal(freshness)
    elif isinstance(freshness, freshness_runtime.FreshnessSignal) or callable(
        freshness
    ):
        signal = freshness
    else:
        raise StreamlitAPIException(
            "`freshness` must be a Snowflake object name, a list of Snowflake "
            "object names, a signal returned by `SnowflakeConnection.last_change()`, "
            "a zero-argument lookup function, or `None`.",
            error_id="cache-data-invalid-freshness",
        )

    freshness_runtime.configure_cached_function(
        cached_func,
        signal=signal,
        poll="1m" if poll is _POLL_UNSET else poll,
    )
    return cached_func


class CachedDataFuncInfo(CachedFuncInfo[P, R]):
    """Implements the CachedFuncInfo interface for @st.cache_data."""

    persist: CachePersistType
    max_entries: int | None
    max_size_bytes: int | None
    ttl: float | timedelta | str | None

    def __init__(
        self,
        func: Callable[P, R],
        persist: CachePersistType,
        max_entries: int | None,
        max_size_bytes: int | None,
        ttl: float | timedelta | str | None,
        show_spinner: bool | str,
        show_time: bool = False,
        hash_funcs: HashFuncsDict | None = None,
        scope: CacheScope = "global",
        refresh_mode: RefreshMode = "foreground",
    ) -> None:
        super().__init__(
            func,
            hash_funcs=hash_funcs,
            show_spinner=show_spinner,
            show_time=show_time,
            scope=scope,
            refresh_mode=refresh_mode,
        )
        self.persist = persist
        self.max_entries = max_entries
        self.max_size_bytes = max_size_bytes
        self.ttl = ttl

        self.validate_params()

    @property
    def cache_type(self) -> CacheType:
        return CacheType.DATA

    @property
    def cached_message_replay_ctx(self) -> CachedMessageReplayContext:
        return CACHE_DATA_MESSAGE_REPLAY_CTX

    def get_function_cache(self, function_key: str) -> Cache[R]:
        return _data_caches.get_cache(
            key=function_key,
            persist=self.persist,
            max_entries=self.max_entries,
            max_size_bytes=self.max_size_bytes,
            ttl=self.ttl,
            display_name=self.display_name,
            scope=self.scope,
            refresh_mode=self.refresh_mode,
        )

    def validate_params(self) -> None:
        """
        Validate the params passed to @st.cache_data are compatible with cache storage.

        When called, this method could log warnings if cache params are invalid
        for current storage.
        """
        # self.func is typed as Callable, which does not expose __name__.
        function_name = getattr(self.func, "__name__", "?")
        _data_caches.validate_cache_params(
            function_name=function_name,
            persist=self.persist,
            max_entries=self.max_entries,
            max_size_bytes=self.max_size_bytes,
            ttl=self.ttl,
        )


class DataCaches(StatsProvider):
    """Manages all DataCache instances."""

    def __init__(self) -> None:
        self._caches_lock = threading.Lock()
        # Map of session IDs to map of function keys to caches.
        self._function_caches: dict[str | None, dict[str, DataCache[Any]]] = {}

    @property
    def stats_families(self) -> Sequence[str]:
        return (CACHE_MEMORY_FAMILY,)

    def get_cache(
        self,
        key: str,
        persist: CachePersistType,
        max_entries: int | None,
        ttl: int | float | timedelta | str | None,
        display_name: str,
        scope: CacheScope = "global",
        refresh_mode: RefreshMode = "foreground",
        max_size_bytes: int | None = None,
    ) -> DataCache[Any]:
        """Return the mem cache for the given key.

        If it doesn't exist, create a new one with the given params.

        Raises
        ------
        StreamlitAPIException
            Raised when ``scope`` is ``"session"`` and there is no thread-local run
            context.
        """

        fresh_ttl_seconds = time_to_seconds(ttl, coerce_none_to_inf=False)

        # Fetch the session ID. Note that this will throw an exception if there is no
        # session associated with the current thread.
        session_id: str | None
        if scope == "global":
            session_id = None
        else:
            session_id = get_session_id_or_throw()

        # Get the existing cache, if it exists, and validate that its params
        # haven't changed.
        with self._caches_lock:
            session_caches = self._function_caches.get(session_id)
            if session_caches is None:
                session_caches = self._function_caches[session_id] = {}

            cache = session_caches.get(key)
            if (
                cache is not None
                and cache.fresh_ttl_seconds == fresh_ttl_seconds
                and cache.max_entries == max_entries
                and cache.max_size_bytes == max_size_bytes
                and cache.persist == persist
                and cache.refresh_mode == refresh_mode
            ):
                return cache

            # Close the existing cache's storage, if it exists.
            if cache is not None:
                # Detach the old cache so any in-flight background refresh is discarded
                # rather than written back to a replaced cache.
                cache.mark_detached()
                _LOGGER.debug(
                    "Closing existing DataCache storage "
                    "(key=%s, persist=%s, max_entries=%s, max_size_bytes=%s, ttl=%s) "
                    "before creating new one with different params",
                    key,
                    persist,
                    max_entries,
                    max_size_bytes,
                    ttl,
                )
                cache.storage.close()

            # Create a new cache object and put it in our dict
            _LOGGER.debug(
                "Creating new DataCache "
                "(key=%s, persist=%s, max_entries=%s, max_size_bytes=%s, ttl=%s)",
                key,
                persist,
                max_entries,
                max_size_bytes,
                ttl,
            )

            # Resolved after the reuse check so the hot path never reads config.
            hard_ttl_seconds = cache_utils.get_hard_ttl_seconds(
                refresh_mode, fresh_ttl_seconds
            )

            # Persistent storage, such as the disk cache, keys its entries by the
            # function key. Give each session's cache a key of its own, so that
            # sessions can't read or clear each other's persisted entries.
            storage_function_key = (
                key if session_id is None else util.calc_hash(f"{key}:{session_id}")
            )
            cache_context = self.create_cache_storage_context(
                function_key=storage_function_key,
                function_name=display_name,
                ttl_seconds=hard_ttl_seconds,
                max_entries=max_entries,
                max_size_bytes=max_size_bytes,
                persist=persist,
            )
            cache_storage_manager = self.get_storage_manager()
            storage = cache_storage_manager.create(cache_context)

            cache = DataCache(
                key=key,
                storage=storage,
                persist=persist,
                max_entries=max_entries,
                max_size_bytes=max_size_bytes,
                ttl_seconds=hard_ttl_seconds,
                fresh_ttl_seconds=fresh_ttl_seconds,
                display_name=display_name,
                refresh_mode=refresh_mode,
            )
            self._function_caches[session_id][key] = cache
            return cache

    def clear_session(self, session_id: str) -> None:
        """Clears all caches for the given session ID."""
        # Hold the lock while removing the cache, but release it while clearing.
        with self._caches_lock:
            session_caches = self._function_caches.get(session_id)
            if session_caches is not None:
                del self._function_caches[session_id]

        if session_caches is not None:
            first_error: Exception | None = None
            for cache in session_caches.values():
                # Detach so a background refresh that completes after the session
                # ended is discarded rather than repopulating the cache.
                cache.mark_detached()
                try:
                    cache.clear()
                except Exception as ex:
                    if first_error is None:
                        first_error = ex
                try:
                    cache.storage.close()
                except Exception as ex:
                    if first_error is None:
                        first_error = ex
            if first_error is not None:
                raise first_error

    def clear_all(self) -> None:
        """Clear all in-memory and on-disk caches."""
        with self._caches_lock:
            all_caches = [
                cache
                for data_caches in self._function_caches.values()
                for cache in data_caches.values()
            ]
            for cache in all_caches:
                cache.mark_detached()
            # Detach the registry before storage operations so an error cannot leave
            # inactive caches available for reuse.
            self._function_caches = {}

            first_error: Exception | None = None
            clear_individually = False
            try:
                # try to remove in optimal way if such ability provided by
                # storage manager clear_all method;
                # if not implemented, fallback to remove all
                # available storages one by one
                self.get_storage_manager().clear_all()
            except NotImplementedError:
                clear_individually = True
            except Exception as ex:
                first_error = ex

            if clear_individually:
                for cache in all_caches:
                    try:
                        cache.clear()
                    except Exception as ex:
                        if first_error is None:
                            first_error = ex
            for cache in all_caches:
                try:
                    cache.storage.close()
                except Exception as ex:
                    if first_error is None:
                        first_error = ex
            if first_error is not None:
                raise first_error

    def get_stats(
        self,
        family_names: Sequence[str] | None = None,  # noqa: ARG002
    ) -> dict[str, list[CacheStat]]:
        with self._caches_lock:
            # Shallow-clone our caches. We don't want to hold the global
            # lock during stats-gathering.
            function_caches = [
                cache
                for caches in self._function_caches.values()
                for cache in caches.values()
            ]

        stats: list[CacheStat] = []
        for cache in function_caches:
            cache_stats = cache.get_stats()
            for family_stats in cache_stats.values():
                stats.extend(family_stats)
        if not stats:
            return {}
        # In general, get_stats methods need to be able to return only requested stat
        # families, but this method only returns a single family, and we're guaranteed
        # that it was one of those requested if we make it here.
        return {CACHE_MEMORY_FAMILY: group_cache_stats(stats)}

    def validate_cache_params(
        self,
        function_name: str,
        persist: CachePersistType,
        max_entries: int | None,
        ttl: int | float | timedelta | str | None,
        max_size_bytes: int | None = None,
    ) -> None:
        """Validate that the cache params are valid for given storage.

        Raises
        ------
        InvalidCacheStorageContext
            Raised if the cache storage manager is not able to work with provided
            CacheStorageContext.
        """

        ttl_seconds = time_to_seconds(ttl, coerce_none_to_inf=False)

        cache_context = self.create_cache_storage_context(
            function_key="DUMMY_KEY",
            function_name=function_name,
            ttl_seconds=ttl_seconds,
            max_entries=max_entries,
            max_size_bytes=max_size_bytes,
            persist=persist,
        )
        try:
            self.get_storage_manager().check_context(cache_context)
        except InvalidCacheStorageContextError:
            _LOGGER.exception(
                "Cache params for function %s are incompatible with current "
                "cache storage manager.",
                function_name,
            )
            raise

    def create_cache_storage_context(
        self,
        function_key: str,
        function_name: str,
        persist: CachePersistType,
        ttl_seconds: float | None,
        max_entries: int | None,
        max_size_bytes: int | None = None,
    ) -> CacheStorageContext:
        return CacheStorageContext(
            function_key=function_key,
            function_display_name=function_name,
            ttl_seconds=ttl_seconds,
            max_entries=max_entries,
            max_size_bytes=max_size_bytes,
            persist=persist,
        )

    def get_storage_manager(self) -> CacheStorageManager:
        if runtime.exists():
            return runtime.get_instance().cache_storage_manager
        # When running in "raw mode", we can't access the CacheStorageManager,
        # so we're falling back to InMemoryCache.
        _LOGGER.warning("No runtime found, using MemoryCacheStorageManager")
        return MemoryCacheStorageManager()


# Singleton DataCaches instance
_data_caches = DataCaches()


def clear_session_cache(session_id: str) -> None:
    """Clears all caches for the given session ID."""
    _data_caches.clear_session(session_id)


def get_data_cache_stats_provider() -> StatsProvider:
    """Return the StatsProvider for all @st.cache_data functions."""
    return _data_caches


class CacheDataAPI:
    """Implements the public st.cache_data API: the @st.cache_data decorator, and
    st.cache_data.clear().
    """

    def __init__(self, decorator_metric_name: str) -> None:
        """Create a CacheDataAPI instance.

        Parameters
        ----------
        decorator_metric_name
            The metric name to record for decorator usage.
        """

        # Parameterize the decorator metric name.
        # (Ignore spurious mypy complaints - https://github.com/python/mypy/issues/2427)
        self._decorator = gather_metrics(  # type: ignore
            decorator_metric_name, self._decorator
        )

    # Type-annotate the decorator function.
    # (See https://mypy.readthedocs.io/en/stable/generics.html#decorator-factories)

    # Bare decorator usage
    @overload
    def __call__(self, func: Callable[P, R]) -> CachedFunc[P, R]: ...

    # Decorator with arguments
    @overload
    def __call__(
        self,
        *,
        ttl: float | timedelta | str | None = None,
        max_entries: int | None = None,
        max_size: int | str | None = None,
        show_spinner: bool | str = True,
        show_time: bool = False,
        persist: CachePersistType | bool = None,
        hash_funcs: HashFuncsDict | None = None,
        scope: CacheScope = "global",
        refresh_mode: RefreshMode = "foreground",
        freshness: (
            str | list[str] | FreshnessSignal | Callable[[], Hashable] | None
        ) = None,
        poll: float | timedelta | str = ...,
    ) -> Callable[[Callable[P, R]], CachedFunc[P, R]]: ...

    def __call__(
        self,
        func: Callable[P, R] | None = None,
        *,
        ttl: float | timedelta | str | None = None,
        max_entries: int | None = None,
        max_size: int | str | None = None,
        show_spinner: bool | str = True,
        show_time: bool = False,
        persist: CachePersistType | bool = None,
        hash_funcs: HashFuncsDict | None = None,
        scope: CacheScope = "global",
        refresh_mode: RefreshMode = "foreground",
        freshness: (
            str | list[str] | FreshnessSignal | Callable[[], Hashable] | None
        ) = None,
        poll: float | timedelta | str = _POLL_UNSET,
    ) -> CachedFunc[P, R] | Callable[[Callable[P, R]], CachedFunc[P, R]]:
        return self._decorator(
            func,  # ty: ignore[invalid-argument-type]
            ttl=ttl,
            max_entries=max_entries,
            max_size=max_size,
            persist=persist,
            show_spinner=show_spinner,
            show_time=show_time,
            hash_funcs=hash_funcs,
            scope=scope,
            refresh_mode=refresh_mode,
            freshness=freshness,
            poll=poll,
        )

    def _decorator(
        self,
        func: Callable[P, R] | None = None,
        *,
        ttl: float | timedelta | str | None,
        max_entries: int | None,
        max_size: int | str | None,
        show_spinner: bool | str,
        show_time: bool = False,
        persist: CachePersistType | bool,
        hash_funcs: HashFuncsDict | None = None,
        scope: CacheScope = "global",
        refresh_mode: RefreshMode = "foreground",
        freshness: (
            str | list[str] | FreshnessSignal | Callable[[], Hashable] | None
        ) = None,
        poll: float | timedelta | str = _POLL_UNSET,
    ) -> CachedFunc[P, R] | Callable[[Callable[P, R]], CachedFunc[P, R]]:
        """Decorator to cache functions that return data (e.g. dataframe transforms, database queries, ML inference).

        Cached objects can be global or session-scoped. Global cached data is
        available across all users, sessions, and reruns. Session-scoped cached
        data is only available in the current session and removed when the
        session ends.

        Cached objects are stored in "pickled" form, which means that the return
        value of a cached function must be pickleable. Each caller of the cached
        function gets its own copy of the cached data.

        You can clear a function's cache with ``func.clear()`` or clear the entire
        cache with ``st.cache_data.clear()``.

        A function's arguments must be hashable to cache it. Streamlit makes a
        best effort to hash a variety of objects, but the fallback hashing method
        requires that the argument be pickleable, also. If you have an unhashable
        argument (like a database connection) or an argument you want to exclude
        from caching, use an underscore prefix in the argument name. In this case,
        Streamlit will return a cached value when all other arguments match a
        previous function call. Alternatively, you can declare custom hashing
        functions with ``hash_funcs``.

        Objects cached by ``st.cache_data`` are returned as copies. To cache a
        shared resource or something you want to mutate in place, use
        ``st.cache_resource`` instead. To learn more about caching, see
        `Caching overview
        <https://docs.streamlit.io/develop/concepts/architecture/caching>`_.

        Cached functions can be synchronous or asynchronous. To cache an asynchronous
        function, define it with ``async def``. Calling a cached asynchronous function
        returns an awaitable, which you must await (for example, with ``asyncio.run``).
        On a cache miss, Streamlit runs the function and caches its awaited return
        value. On a cache hit, Streamlit returns the cached value without rerunning
        the function. The caller is responsible for driving the awaitable.

        .. note::
            Calls to a decorated coroutine function remain awaitable, but
            ``inspect.iscoroutinefunction`` does not identify the decorated callable
            as a coroutine function. Callback frameworks that rely on this check
            should receive a separate ``async def`` adapter that awaits the cached
            function. ``inspect.unwrap`` bypasses caching. For details, see GitHub
            issue `#16803
            <https://github.com/streamlit/streamlit/issues/16803>`_.

        Parameters
        ----------
        func : callable
            The function to cache. Streamlit hashes the function's source code.

        ttl : float, timedelta, str, or None
            The maximum age of a returned entry from the cache. Can be one of:

            - ``None`` if cache entries should never expire (default).
            - A number specifying the time in seconds.
            - A string specifying the time in a format supported by `Pandas's
              Timedelta constructor <https://pandas.pydata.org/docs/reference/api/pandas.Timedelta.html>`_,
              e.g. ``"1D"``, ``"1.5 days"``, or ``"1h23s"``.
            - A ``timedelta`` object from `Python's built-in datetime library
              <https://docs.python.org/3/library/datetime.html#timedelta-objects>`_,
              e.g. ``timedelta(days=1)``.

            Streamlit evicts expired entries lazily on subsequent writes to this
            function's cache rather than on a timer. To limit cache growth, pair
            ``ttl`` with ``max_entries`` to cap entry count, or with ``max_size``
            or the ``server.maxCacheDataSize`` configuration option to budget
            serialized cache size.

            Note that ``ttl`` will be ignored if ``persist="disk"`` or ``persist=True``.

        max_entries : int or None
            The maximum number of entries to keep in the cache, or None
            for an unbounded cache. When a new entry is added to a full cache,
            the oldest cached entry will be removed. Defaults to None.

        max_size : int, str, or None
            The maximum serialized (pickled) size of this function's in-memory cache.
            An integer is a number of bytes. A string must include a unit, such as
            ``"500MB"`` or ``"1.5GiB"``. Units are case-insensitive. The ``KB`` /
            ``MB`` / ``GB`` / ``TB`` and ``KiB`` / ``MiB`` / ``GiB`` / ``TiB``
            aliases all use powers of 1024. Fractional values round down to whole
            bytes, so ``"1.1KB"`` is 1126 bytes. If this is ``None`` (default),
            there is no per-function byte limit, but an explicitly configured
            ``server.maxCacheDataSize`` budget may still evict entries.

            When adding a value would exceed the limit, Streamlit drops the
            least-recently-used entries until the new value fits. Reading a cached
            value makes it the most recently used. If one value alone is larger than
            ``max_size``, Streamlit keeps that value, drops the other in-memory
            entries, and logs a warning. The next new value replaces the oversized
            value.

            - With ``persist="disk"``, only the in-memory copy is dropped.
            - With ``scope="session"``, the limit applies to each session separately.
            - The limit counts pickled bytes, not total process memory.

        show_spinner : bool or str
            Enable the spinner. Default is True to show a spinner when there is
            a "cache miss" and the cached data is being created. If string,
            value of show_spinner param will be used for spinner text.

            Inside a ``with st.skeleton()`` block, the skeleton is the loading
            indicator, so Streamlit hides the default spinner there. Custom text
            appears on the skeleton while it's displayed, and as a normal
            spinner after the skeleton clears.

        show_time : bool
            Whether to show the elapsed time next to the spinner text. If this is
            ``False`` (default), no time is displayed. If this is ``True``,
            elapsed time is displayed with a precision of 0.1 seconds. The time
            format is not configurable.

        persist : "disk", bool, or None
            Optional location to persist cached data to. Passing "disk" (or True)
            will persist the cached data to the local disk. None (or False) will disable
            persistence. The default is None.

        hash_funcs : dict or None
            Mapping of types or fully qualified names to hash functions.
            This is used to override the behavior of the hasher inside Streamlit's
            caching mechanism: when the hasher encounters an object, it will first
            check to see if its type matches a key in this dict and, if so, will use
            the provided function to generate a hash for it. See below for an example
            of how this can be used.

        scope : "global" or "session"
            The scope for the data cache. If this is ``"global"`` (default),
            the data is cached globally. If this is ``"session"``, the data is
            removed from the cache when the session ends.

            A session ends once its browser connection has stayed closed for
            ``server.disconnectedSessionTTL`` seconds (120 by default), or
            sooner if the user logs out or the server holds too many
            disconnected sessions. If the browser reconnects before the session
            ends, the cache is kept. Reloading the page starts a new session, so
            session-scoped data can outlive a closed or reloaded browser tab by
            up to ``server.disconnectedSessionTTL``. With ``persist="disk"``,
            each session reads and writes only its own files.

        refresh_mode : "foreground" or "background"
            How to refresh a cache entry once its ``ttl`` expires. This can be one of
            the following:

            - ``"foreground"`` (default): When the ``ttl`` expires, the next access
              runs the cached function synchronously. The app rerun waits until the new
              value is ready.
            - ``"background"``: Return the expired value immediately and update it in
              the background. By default, Streamlit can keep returning the expired
              value for one extra ``ttl``; after that, the next call waits for a new
              value. To change how long expired values can be returned, use the
              ``runner.cacheBackgroundRefreshTTLMultiplier`` configuration option.
              This mode requires a ``ttl`` and can't be used with ``persist``.
              It is not supported for coroutine functions. To upvote support for
              this combination, see GitHub issue `#16800
              <https://github.com/streamlit/streamlit/issues/16800>`_.

            .. note::
                A function that refreshes in the background can't use session-specific
                features such as ``st.session_state``. Pass any required session values
                as arguments instead. The function also shouldn't contain Streamlit
                commands that display elements. Streamlit doesn't replay these elements
                for cached results and shows a warning when the function creates them.

        freshness : str, list of str, callable, or None
            A signal that changes when this function's source data changes. Pass a
            Snowflake table, view, or dynamic table name; a list of such names; a
            signal from ``SnowflakeConnection.last_change()``; or a zero-argument
            lookup function. When the signal changes, Streamlit drops this
            function's cached entries and reruns open sessions that read them.

            The lookup runs on a background thread without a session. It must return
            a hashable value and can't use session-specific features such as
            ``st.session_state`` or ``st.user``. It must read the current value on
            every call instead of returning another cached result. For example, a
            lookup that uses ``SnowflakeConnection.query()`` must pass ``ttl=0``.

            Freshness applies only to the decorated function. An outer cached
            function doesn't inherit the signals of cached functions it calls. If
            the outer result also depends on the data, give it the same freshness
            signal.

        poll : float, timedelta, or str
            How often Streamlit checks ``freshness`` while the app has connected
            sessions. The default is ``"1m"``. A number specifies seconds; strings
            and ``timedelta`` values use the same duration formats as ``ttl``.
            ``poll`` can only be used when ``freshness`` is set.

        Examples
        --------
        >>> import streamlit as st
        >>>
        >>> @st.cache_data
        ... def fetch_and_clean_data(url):
        ...     # Fetch data from URL here, and then clean it up.
        ...     return data
        >>>
        >>> d1 = fetch_and_clean_data(DATA_URL_1)
        >>> # Actually executes the function, since this is the first time it was
        >>> # encountered.
        >>>
        >>> d2 = fetch_and_clean_data(DATA_URL_1)
        >>> # Does not execute the function. Instead, returns its previously computed
        >>> # value. This means that now the data in d1 is the same as in d2.
        >>>
        >>> d3 = fetch_and_clean_data(DATA_URL_2)
        >>> # This is a different URL, so the function executes.

        Refresh cached file data when the file changes, and narrow live updates
        to the fragment that displays it:

        >>> from pathlib import Path
        >>> import streamlit as st
        >>>
        >>> data_path = Path("data.txt")
        >>>
        >>> def data_version():
        ...     return data_path.stat().st_mtime_ns
        >>>
        >>> @st.cache_data(ttl="1d", freshness=data_version, poll="30s")
        ... def load_data():
        ...     return data_path.read_text()
        >>>
        >>> @st.fragment(rerun_on=[load_data])
        ... def show_data():
        ...     st.write(load_data())
        >>>
        >>> show_data()

        Limit a function's in-memory cache by its pickled size:

        >>> @st.cache_data(max_size="500MB")
        ... def load_large_dataset(path):
        ...     return read_dataset(path)

        To cache an async function, await the decorated function from an async entry
        point:

        >>> import asyncio
        >>> import streamlit as st
        >>>
        >>> @st.cache_data
        ... async def load_config():
        ...     await asyncio.sleep(1)
        ...     return {"env": "prod"}
        >>>
        >>> async def main():
        ...     config = await load_config()
        ...     st.write(config)
        >>>
        >>> asyncio.run(main())

        To set the ``persist`` parameter, use this command as follows:

        >>> import streamlit as st
        >>>
        >>> @st.cache_data(persist="disk")
        ... def fetch_and_clean_data(url):
        ...     # Fetch data from URL here, and then clean it up.
        ...     return data

        By default, all parameters to a cached function must be hashable.
        Any parameter whose name begins with ``_`` will not be hashed. You can use
        this as an "escape hatch" for parameters that are not hashable:

        >>> import streamlit as st
        >>>
        >>> @st.cache_data
        ... def fetch_and_clean_data(_db_connection, num_rows):
        ...     # Fetch data from _db_connection here, and then clean it up.
        ...     return data
        >>>
        >>> connection = make_database_connection()
        >>> d1 = fetch_and_clean_data(connection, num_rows=10)
        >>> # Actually executes the function, since this is the first time it was
        >>> # encountered.
        >>>
        >>> another_connection = make_database_connection()
        >>> d2 = fetch_and_clean_data(another_connection, num_rows=10)
        >>> # Does not execute the function. Instead, returns its previously computed
        >>> # value - even though the _database_connection parameter was different
        >>> # in both calls.

        A cached function's cache can be procedurally cleared:

        >>> import streamlit as st
        >>>
        >>> @st.cache_data
        ... def fetch_and_clean_data(_db_connection, num_rows):
        ...     # Fetch data from _db_connection here, and then clean it up.
        ...     return data
        >>>
        >>> fetch_and_clean_data.clear(_db_connection, 50)
        >>> # Clear the cached entry for the arguments provided.
        >>>
        >>> fetch_and_clean_data.clear()
        >>> # Clear all cached entries for this function.

        To override the default hashing behavior, pass a custom hash function.
        You can do that by mapping a type (e.g. ``datetime.datetime``) to a hash
        function (``lambda dt: dt.isoformat()``) like this:

        >>> import streamlit as st
        >>> from datetime import datetime, timezone
        >>>
        >>> @st.cache_data(hash_funcs={datetime: lambda dt: dt.isoformat()})
        ... def convert_to_utc(dt: datetime):
        ...     return dt.astimezone(timezone.utc)

        Alternatively, you can map the type's fully-qualified name
        (e.g. ``"datetime.datetime"``) to the hash function instead:

        >>> import streamlit as st
        >>> from datetime import datetime, timezone
        >>>
        >>> @st.cache_data(hash_funcs={"datetime.datetime": lambda dt: dt.isoformat()})
        ... def convert_to_utc(dt: datetime):
        ...     return dt.astimezone(timezone.utc)

        """

        # Parse our persist value into a string
        persist_string: CachePersistType
        if persist is True:
            persist_string = "disk"
        elif persist is False:
            persist_string = None
        else:
            persist_string = persist

        if persist_string not in {None, "disk"}:
            # We'll eventually have more persist options.
            raise StreamlitValueError("persist", ["'disk'", "None"])

        if scope not in {"global", "session"}:
            raise StreamlitValueError("scope", ["'global'", "'session'"])

        max_size_bytes = byte_util.cache_data_max_size_to_bytes(max_size)

        validate_refresh_mode(
            refresh_mode,
            time_to_seconds(ttl, coerce_none_to_inf=False),
        )

        if refresh_mode == "background" and persist_string is not None:
            raise StreamlitIncompatibleParametersError(
                "refresh_mode='background'",
                f"persist={persist!r}",
                explanation=(
                    "Persisted (disk) caches do not support TTL-based expiration, "
                    "which background refresh requires. Use `persist=None` with "
                    '`refresh_mode="background"`, or use `refresh_mode="foreground"`.'
                ),
            )

        def wrapper(f: Callable[P, R]) -> CachedFunc[P, R]:
            cached_func = make_cached_func_wrapper(
                CachedDataFuncInfo(
                    func=f,
                    persist=persist_string,
                    show_spinner=show_spinner,
                    show_time=show_time,
                    max_entries=max_entries,
                    max_size_bytes=max_size_bytes,
                    ttl=ttl,
                    hash_funcs=hash_funcs,
                    scope=scope,
                    refresh_mode=refresh_mode,
                )
            )
            return _configure_freshness(
                cached_func,
                freshness=freshness,
                poll=poll,
            )

        if func is None:
            return wrapper

        return wrapper(func)

    @gather_metrics("clear_data_caches")
    def clear(self) -> None:
        """Clear all in-memory and on-disk data caches."""
        _data_caches.clear_all()


class DataCache(Cache[R]):
    """Manages cached values for a single st.cache_data function."""

    def __init__(
        self,
        key: str,
        storage: CacheStorage,
        persist: CachePersistType,
        max_entries: int | None,
        ttl_seconds: float | None,
        display_name: str,
        max_size_bytes: int | None = None,
        fresh_ttl_seconds: float | None = None,
        refresh_mode: RefreshMode = "foreground",
    ) -> None:
        super().__init__()
        self.key = key
        self.display_name = display_name
        self.storage = storage
        # In background mode this is the configured hard-expiration bound; freshness
        # within the fresh window is tracked separately via CachedResult.stored_at.
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self.max_size_bytes = max_size_bytes
        self.persist = persist
        self.refresh_mode = refresh_mode
        # The user-facing freshness ttl (equals ttl_seconds in foreground mode).
        self.fresh_ttl_seconds = (
            fresh_ttl_seconds if fresh_ttl_seconds is not None else ttl_seconds
        )
        # Serializes a background refresh write-back against a concurrent clear so the
        # orphan check (generation/presence) and the write stay atomic relative to a
        # whole-cache or per-key clear (mirrors ResourceCache's _mem_cache_lock).
        self._write_lock = threading.Lock()

    def get_stats(
        self, _family_names: Sequence[str] | None = None
    ) -> dict[str, list[CacheStat]]:
        # In general, get_stats methods need to be able to return only requested stat
        # families, but this method only returns a single family, and we're guaranteed
        # that it was one of those requested if we make it here.
        if isinstance(self.storage, StatsProvider):
            return cast("dict[str, list[CacheStat]]", self.storage.get_stats())
        return {}

    def read_result(self, value_key: str) -> CachedResult[R]:
        """Read a value and messages from the cache. Raise `CacheKeyNotFoundError`
        if the value doesn't exist, and `CacheError` if the value exists but can't
        be unpickled.
        """
        try:
            pickled_entry = self.storage.get(value_key)
        except CacheStorageKeyNotFoundError as e:
            raise CacheKeyNotFoundError(str(e)) from e
        except CacheStorageError as e:
            raise CacheError(str(e)) from e

        try:
            entry = pickle.loads(pickled_entry)  # noqa: S301
            if not isinstance(entry, CachedResult):
                # Loaded an old cache file format, remove it and let the caller
                # rerun the function.
                self.storage.delete(value_key)
                raise CacheKeyNotFoundError()
            return entry
        except pickle.UnpicklingError as exc:
            raise CacheError(f"Failed to unpickle {value_key}") from exc

    def classify_miss(self, value_key: str) -> CacheMissClassification:
        """Classify a miss from the in-memory storage's removal log. Hits do not
        call this.

        Disk persistence and custom storages keep no removal log, so their
        misses are new.
        """
        storage = self.storage
        if not isinstance(storage, InMemoryCacheStorageWrapper):
            return CacheMissClassification("new")
        return storage.classify_miss(value_key, fresh_ttl=self.fresh_ttl_seconds)

    def _is_stale(self, result: CachedResult[R]) -> bool:
        """Whether a present entry is past its freshness TTL.

        Hard-expired keys never reach this method: the storage layer treats them as
        missing.
        """
        if (
            self.refresh_mode != "background"
            or result.stored_at is None
            or self.fresh_ttl_seconds is None
        ):
            return False
        return (
            cache_utils.TTLCACHE_TIMER() - result.stored_at
        ) >= self.fresh_ttl_seconds

    @gather_metrics("_cache_data_object")
    def write_result(self, value_key: str, value: R, messages: list[MsgData]) -> None:
        """Write a value and associated messages to the cache.
        The value must be pickleable.
        """
        pickled_entry = self._pickle_result(value_key, value, messages)
        with self._write_lock:
            # A detached cache's storage is no longer cleared, for example after
            # its session ended, so a write that finishes later would leave its
            # entry behind, such as a file on disk.
            if not self.is_active:
                return
            self.storage.set(value_key, pickled_entry)

    def _pickle_result(
        self, value_key: str, value: R, messages: list[MsgData]
    ) -> bytes:
        """Serialize a value and its replay messages for storage."""
        try:
            main_id = st._main._id
            sidebar_id = st.sidebar._id
            # stored_at is only used by background refresh; foreground mode leaves it
            # None (freshness tracking disabled), which also keeps old pickled entries
            # compatible.
            stored_at = (
                cache_utils.TTLCACHE_TIMER()
                if self.refresh_mode == "background"
                else None
            )
            entry = CachedResult(
                value, messages, main_id, sidebar_id, stored_at=stored_at
            )
            pickled_entry = pickle.dumps(entry)
        except (pickle.PicklingError, TypeError) as exc:
            raise CacheError(f"Failed to pickle {value_key}") from exc
        return pickled_entry

    @gather_metrics("_cache_data_object")
    def write_result_if_current(
        self,
        value_key: str,
        value: R,
        messages: list[MsgData],
        *,
        invalidation_token: cache_utils.CacheInvalidationToken,
    ) -> bool:
        """Write an async foreground result if no relevant clear invalidated it."""
        if not self._invalidation_token_is_current(value_key, invalidation_token):
            return False

        # Serialize outside the lock. If clear wins during serialization, the check
        # under the lock discards the result without touching storage.
        try:
            pickled_entry = self._pickle_result(value_key, value, messages)
        except CacheError:
            # An invalidated result is returned without being cached, so its
            # serializability is no longer relevant.
            if not self._invalidation_token_is_current(value_key, invalidation_token):
                return False
            raise
        with self._write_lock:
            if not self._invalidation_token_is_current(value_key, invalidation_token):
                return False
            self.storage.set(value_key, pickled_entry)
            return True

    def write_background_refresh_result(
        self,
        value_key: str,
        value: R,
        *,
        expected_generation: int,
        expected_key_generation: int,
    ) -> bool:
        """Write back a background-refreshed value unless it is orphaned.

        Discards (does not write) if the cache was detached, the whole cache or the
        specific key was cleared since the refresh was triggered, or the entry is no
        longer present (evicted, hard-expired, or cleared). Returns whether the value
        was written.
        """
        if self._refresh_is_orphaned(
            value_key,
            expected_generation=expected_generation,
            expected_key_generation=expected_key_generation,
        ):
            return False

        # st._main and st.sidebar are process-global DeltaGenerator singletons, so
        # reading their _id is safe here on the background refresh thread even though
        # it has no ScriptRunContext.
        main_id = st._main._id
        sidebar_id = st.sidebar._id
        entry = CachedResult(
            value, [], main_id, sidebar_id, stored_at=cache_utils.TTLCACHE_TIMER()
        )
        try:
            # Pickle before taking the lock to keep the critical section short.
            pickled_entry = pickle.dumps(entry)
        except (pickle.PicklingError, TypeError) as exc:
            raise CacheError(f"Failed to pickle {value_key}") from exc

        # Hold the write lock across the orphan check and the write so a concurrent
        # clear can't slip in between (which would otherwise repopulate a just-cleared
        # entry). _clear takes the same lock.
        with self._write_lock:
            # Re-check the orphan conditions under the lock (a clear may have landed
            # after the early-out check above).
            if self._refresh_is_orphaned(
                value_key,
                expected_generation=expected_generation,
                expected_key_generation=expected_key_generation,
            ):
                return False
            # Presence check: only write back if the entry still exists. A hard-expired
            # / evicted / cleared entry should stay gone so the next access is a miss.
            try:
                if not self.storage.has(value_key):
                    return False
            except CacheStorageError:
                return False
            self.storage.set(value_key, pickled_entry)
            return True

    def _clear(self, key: str | None = None) -> None:
        with self._write_lock:
            if not key:
                self.storage.clear()
            else:
                self.storage.delete(key)
