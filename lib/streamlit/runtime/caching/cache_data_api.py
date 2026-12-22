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

import functools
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
from streamlit import byte_util, runtime
from streamlit.errors import StreamlitIncompatibleParametersError, StreamlitValueError
from streamlit.logger import get_logger
from streamlit.runtime.caching import cache_utils
from streamlit.runtime.caching.cache_errors import CacheError, CacheKeyNotFoundError
from streamlit.runtime.caching.cache_type import CacheType
from streamlit.runtime.caching.cache_utils import (
    BoundCachedFunc,
    Cache,
    CachedFunc,
    CachedFuncInfo,
    CacheScope,
    RefreshMode,
    get_session_id_or_throw,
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
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.stats import (
    CACHE_MEMORY_FAMILY,
    CacheStat,
    StatsProvider,
    group_cache_stats,
)
from streamlit.time_util import time_to_seconds

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from datetime import timedelta

    from streamlit.runtime.caching.hashing import HashFuncsDict

_LOGGER: Final = get_logger(__name__)

CACHE_DATA_MESSAGE_REPLAY_CTX = CachedMessageReplayContext(CacheType.DATA)

# The cache persistence options we support: "disk" or None
CachePersistType: TypeAlias = Literal["disk"] | None


P = ParamSpec("P")
R = TypeVar("R")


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


class CachedDataFunc(CachedFunc[P, R]):
    """A function decorated with ``st.cache_data``."""

    def __repr__(self) -> str:
        return f"<CachedDataFunc: {self._info.func}>"

    def __get__(self, instance: Any, owner: Any | None = None) -> Any:
        """Bind to an instance, so decorated methods support ``prefetch`` too."""
        if instance is None:
            return self
        bound_func = BoundCachedDataFunc(self, instance)
        return functools.update_wrapper(bound_func, self)

    @gather_metrics("cache_data.prefetch")
    def prefetch(self, *args: P.args, **kwargs: P.kwargs) -> None:
        """Start computing a cache entry in the background.

        ``prefetch`` takes the same arguments as the cached function and returns
        ``None`` immediately. If the entry for these arguments is missing or past
        its ``ttl``, Streamlit computes it on a background thread, so it's ready
        when a later call needs it. Call ``prefetch`` with the arguments of the
        page, tab, or detail view the viewer is likely to open next.

        A prefetch never blocks the script, shows no UI, and never shows errors to
        the viewer:

        - If the entry is fresh, or another caller is already computing it, the
          prefetch does nothing.
        - If the function raises, nothing is stored and Streamlit logs a
          warning. A later call computes the entry as usual and shows any error
          then. Further prefetches of that entry are skipped for a short
          cooldown.
        - A call that reaches the entry while a prefetch computes it waits for
          the prefetch and returns its value. A ``refresh_mode="background"``
          cache returns its stale value at once instead.

        Prefetched entries are normal cache entries: they follow the cache's
        ``ttl``, ``max_entries``, ``max_size``, ``persist``, and ``scope``. With
        ``scope="global"``, one viewer's prefetch fills the entry for every
        viewer.

        A prefetch runs with the identity of the session that requested it, so
        the function can use ``st.user``, ``st.context``, ``st.secrets``,
        ``st.connection`` (including caller's-rights connections), and other
        cached functions. ``st.spinner`` shows nothing in a prefetch. The
        function can't use other display commands, widgets,
        ``st.session_state``, ``st.query_params``, ``st.rerun``,
        ``st.switch_page``, or ``st.navigation``: the prefetch fails and logs
        a warning that says how to fix it. Pass the values the function needs
        as arguments instead.

        A prefetch runs in a copy of the caller's context variables, so a
        setting the app makes around the ``prefetch`` call, such as turning
        off a library's loading UI, applies to the prefetch too.

        Prefetches run on a process-wide pool sized by the
        ``runner.cachePrefetchMaxWorkers`` configuration option. When every
        worker is busy, prefetches wait in a queue. A full queue drops its
        oldest request, and a session's queued requests are dropped when the
        session ends. Set the option to ``0`` to turn prefetching off.

        ``prefetch`` raises an exception if it's called on an ``async def``
        function, inside another cached function, or outside a script run.

        Parameters
        ----------
        *args : Any
            Positional arguments of the cached function.

        **kwargs : Any
            Keyword arguments of the cached function.

        Examples
        --------
        Prefetch the data of the page most viewers open next. If the viewer opens
        the Usage page after the prefetch finishes, the chart appears at once. If
        they open it sooner, the skeleton shows until the prefetch finishes:

        .. code-block:: python
            :filename: data.py

            import time

            import streamlit as st


            @st.cache_data(ttl="12h", show_spinner="Loading usage...")
            def load_usage(account: str) -> list[int]:
                time.sleep(5)  # A slow query.
                return [len(account), 2 * len(account), 3 * len(account)]

        .. code-block:: python
            :filename: home.py

            import streamlit as st

            from data import load_usage

            account = st.selectbox("Account", ["Acme", "Globex"], key="account")
            load_usage.prefetch(account)  # Most viewers open the Usage page next.

        .. code-block:: python
            :filename: usage.py

            import streamlit as st

            from data import load_usage

            with st.skeleton(height=420):
                st.line_chart(load_usage(st.session_state.account), height=420)

        Prefetch the next record in a review queue while the viewer reviews the
        current one:

        >>> if index + 1 < len(ticket_ids):
        ...     st.button("Next ticket", on_click=next_ticket)
        ...     load_ticket.prefetch(ticket_ids[index + 1])

        """
        self._prefetch(args, kwargs)


class BoundCachedDataFunc(BoundCachedFunc[P, R]):
    """A ``CachedDataFunc`` bound to an instance, for decorated methods."""

    _cached_func: CachedDataFunc[P, R]

    def prefetch(self, *args: Any, **kwargs: Any) -> None:
        self._cached_func.prefetch(self._instance, *args, **kwargs)


def _make_cached_data_func_wrapper(
    info: CachedDataFuncInfo[P, R],
) -> CachedDataFunc[P, R]:
    cached_func = CachedDataFunc(info)
    return cast(
        "CachedDataFunc[P, R]", functools.update_wrapper(cached_func, info.func)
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

            cache_context = self.create_cache_storage_context(
                function_key=key,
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
    def __call__(self, func: Callable[P, R]) -> CachedDataFunc[P, R]: ...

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
    ) -> Callable[[Callable[P, R]], CachedDataFunc[P, R]]: ...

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
    ) -> CachedDataFunc[P, R] | Callable[[Callable[P, R]], CachedDataFunc[P, R]]:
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
    ) -> CachedDataFunc[P, R] | Callable[[Callable[P, R]], CachedDataFunc[P, R]]:
        """Decorator to cache functions that return data (e.g. dataframe transforms, database queries, ML inference).

        Cached objects can be global or session-scoped. Global cached data is
        available across all users, sessions, and reruns. Session-scoped cached
        data is only available in the current session and removed when the
        session disconnects.

        Cached objects are stored in "pickled" form, which means that the return
        value of a cached function must be pickleable. Each caller of the cached
        function gets its own copy of the cached data.

        You can clear a function's cache with ``func.clear()`` or clear the entire
        cache with ``st.cache_data.clear()``.

        To compute a value before the viewer needs it, call
        ``func.prefetch()`` with the arguments the next page, tab, or detail
        view will use. ``prefetch`` returns at once and computes a missing or
        expired entry on a background thread, so a later call finds it in the
        cache. For details, see ``func.prefetch``.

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
            removed from the cache when the session disconnects.

            Because a session-scoped cache is cleared when a session disconnects,
            an unstable network connection can cause the cache to populate
            multiple times in a single session. If this is a problem, you might
            consider adjusting the ``server.websocketPingInterval``
            configuration option.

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

        def wrapper(f: Callable[P, R]) -> CachedDataFunc[P, R]:
            return _make_cached_data_func_wrapper(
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

        if func is None:
            return wrapper

        return _make_cached_data_func_wrapper(
            CachedDataFuncInfo(
                func=func,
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

    def has_entry(self, value_key: str) -> bool:
        try:
            return self.storage.has(value_key)
        except CacheStorageError:
            return False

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
