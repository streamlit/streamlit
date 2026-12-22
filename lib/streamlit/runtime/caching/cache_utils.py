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

"""Common cache logic shared by st.cache_data and st.cache_resource."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import functools
import inspect
import math
import threading
import time
from abc import abstractmethod
from collections import OrderedDict, defaultdict
from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Generic,
    Literal,
    TypeAlias,
    TypeVar,
    cast,
    overload,
)

from typing_extensions import ParamSpec

from streamlit import type_util, util
from streamlit.dataframe_util import is_unevaluated_data_object
from streamlit.delta_generator_singletons import get_dg_singleton_instance
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitMissingRequiredParameterError,
    StreamlitValueError,
)
from streamlit.logger import get_logger
from streamlit.runtime.caching import (
    cache_background_refresh,
    cache_call_timer,
    cache_metrics,
    cache_prefetch,
)
from streamlit.runtime.caching.cache_errors import (
    CachedFunctionReturnedAwaitableError,
    CachedStFunctionInBackgroundModeWarning,
    CacheError,
    CacheKeyNotFoundError,
    PrefetchArgumentsChangedError,
    PrefetchDisplayError,
    UnevaluatedDataFrameError,
    UnhashableParamError,
    UnhashableTypeError,
    UnserializableReturnValueError,
    get_cached_func_name_md,
)
from streamlit.runtime.caching.cached_message_replay import (
    CachedMessageReplayContext,
    CachedResult,
    ElementMsgData,
    MsgData,
    replay_cached_messages,
)
from streamlit.runtime.caching.hashing import HashFuncsDict, update_hash
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    SessionIdentity,
    background_identity,
    copy_caller_context,
    get_run_yield_check,
    get_script_run_ctx,
    get_session_identity,
    in_cached_function,
    is_in_skeleton_slot,
)

if TYPE_CHECKING:
    from types import FunctionType

    from streamlit.runtime.caching.cache_type import CacheType
    from streamlit.runtime.scriptrunner_utils.script_run_context import (
        ScriptRunContext,
    )

_LOGGER: Final = get_logger(__name__)

# The timer function we use with TTLCache. This is the default timer func, but
# is exposed here as a constant so that it can be patched in unit tests.
TTLCACHE_TIMER = time.monotonic

# Type-annotate the cached function.
P = ParamSpec("P")
R = TypeVar("R")

# A function called with a cache entry as the argument when cache entries are removed.
OnRelease: TypeAlias = Callable[[Any], None]


# The scope of a cache.
CacheScope: TypeAlias = Literal["global", "session"]


# How a cache entry is refreshed once its ttl expires.
RefreshMode: TypeAlias = Literal["foreground", "background"]


# Unset or invalid config still hard-expires background caches at 2 * ttl.
_DEFAULT_BACKGROUND_REFRESH_TTL_MULTIPLIER: Final = 2.0

# Configured multipliers we have already warned about. Many cached functions can
# be created under one misconfiguration, so warning on every read would flood
# the log.
_warned_background_refresh_ttl_multipliers: Final[set[str]] = set()

# How long (in seconds) to wait before retrying a background refresh after a failure,
# so a persistently failing upstream isn't retried on every rerun.
_FAILURE_COOLDOWN_SECONDS: Final = 60.0

# How often a cache miss waiting on another thread checks whether its run
# should stop or rerun.
_COMPUTE_LOCK_POLL_SECONDS: Final = 0.1

# How many unread prefetched keys each cache tracks for the prefetch read metric.
# Older keys are forgotten, so a read of one isn't counted.
_MAX_TRACKED_PREFETCHES: Final = 1000


@contextlib.contextmanager
def _hold_compute_lock(
    lock: threading.Lock,
    *,
    call_timer: cache_call_timer.CacheCallTimer | None = None,
) -> Generator[None, None, None]:
    """Acquire a compute lock while allowing a waiting run to stop or rerun.

    If ``call_timer`` is given, it times how long this call is blocked on a lock
    another caller holds, including a wait that a stop or rerun ends.
    """
    yield_check = None
    if not lock.acquire(blocking=False):
        if call_timer is not None:
            call_timer.begin_wait()
        # Stopping inside a cached function would discard its outer computation.
        # A thread without a script run has no stop/rerun callback.
        yield_check = None if in_cached_function.get() else get_run_yield_check()
        if yield_check is None:
            lock.acquire()
        else:
            while not lock.acquire(timeout=_COMPUTE_LOCK_POLL_SECONDS):
                yield_check()
        if call_timer is not None:
            call_timer.end_wait()

    try:
        # A stop or rerun may arrive during the timed acquire just before the
        # lock becomes available.
        if yield_check is not None:
            yield_check()
        yield
    finally:
        lock.release()


@dataclass
class CacheReadResult(Generic[R]):
    """The result of a cache read together with its freshness.

    ``is_stale`` is ``True`` only when a ``refresh_mode="background"`` entry is past
    its freshness TTL but still within the configured hard-expiration TTL. Fresh hits
    and foreground-mode reads report ``is_stale=False``.
    """

    result: CachedResult[R]
    is_stale: bool


@dataclass(frozen=True)
class CacheInvalidationToken:
    """The cache and key generations observed before a computation starts."""

    generation: int
    key_generation: int


AsyncComputeClaim: TypeAlias = tuple[
    concurrent.futures.Future[None], bool, CacheInvalidationToken | None
]


def _reject_awaitable_return_value(
    cache_type: CacheType, func: Callable[..., Any], value: Any
) -> None:
    """Raise if a synchronous cached function returned an awaitable.

    Closes unstarted native coroutines so Python does not warn that they were
    never awaited. Leaves started coroutines and other awaitables untouched
    because the caller may still own their lifecycle.
    """
    if not inspect.isawaitable(value):
        return

    if (
        inspect.iscoroutine(value)
        and inspect.getcoroutinestate(value) == inspect.CORO_CREATED
    ):
        value.close()

    raise CachedFunctionReturnedAwaitableError(cache_type, func, value)


def _warn_background_refresh_ttl_multiplier(configured: object, reason: str) -> None:
    """Warn that the TTL multiplier is being ignored, once per distinct value.

    Keyed on the repr so a quoted and an unquoted TOML value are reported as the
    user wrote them, and so an unhashable value cannot raise from here.
    """
    key = repr(configured)
    if key in _warned_background_refresh_ttl_multipliers:
        return
    _warned_background_refresh_ttl_multipliers.add(key)
    _LOGGER.warning(
        "Ignoring runner.cacheBackgroundRefreshTTLMultiplier=%s: %s Falling "
        "back to the default multiplier of %s.",
        key,
        reason,
        _DEFAULT_BACKGROUND_REFRESH_TTL_MULTIPLIER,
    )


def _resolve_background_refresh_ttl_multiplier() -> tuple[float, object]:
    """Return ``(multiplier, configured)`` for the hard-expiration bound.

    Invalid values fall back to the default so malformed configuration cannot break
    cache creation or make the hard TTL shorter than the freshness TTL. The raw
    configured value is returned so overflow warnings can log it as the user wrote it.
    """
    from streamlit import config

    # Callers hold `_caches_lock` while `config.get_option` takes `_config_lock`.
    # Safe because no `_on_config_parsed` receiver acquires a cache-registry lock.
    configured = config.get_option("runner.cacheBackgroundRefreshTTLMultiplier")
    try:
        multiplier = float(configured)
    except (TypeError, ValueError, OverflowError):
        multiplier = None

    if multiplier is None or not math.isfinite(multiplier) or multiplier <= 1.0:
        _warn_background_refresh_ttl_multiplier(
            configured,
            "it must be a finite number greater than 1.0.",
        )
        return _DEFAULT_BACKGROUND_REFRESH_TTL_MULTIPLIER, configured

    return multiplier, configured


def _get_background_refresh_hard_ttl(fresh_ttl_seconds: float) -> float:
    """Return the configured hard-expiration TTL for a background cache."""
    multiplier, configured = _resolve_background_refresh_ttl_multiplier()
    hard_ttl_seconds = fresh_ttl_seconds * multiplier
    # A huge-but-finite multiplier can overflow the product to inf.
    if math.isfinite(fresh_ttl_seconds) and not math.isfinite(hard_ttl_seconds):
        _warn_background_refresh_ttl_multiplier(
            configured,
            "ttl * multiplier overflows to infinity.",
        )
        return fresh_ttl_seconds * _DEFAULT_BACKGROUND_REFRESH_TTL_MULTIPLIER
    return hard_ttl_seconds


@overload
def get_hard_ttl_seconds(
    refresh_mode: RefreshMode, fresh_ttl_seconds: float
) -> float: ...


@overload
def get_hard_ttl_seconds(
    refresh_mode: RefreshMode, fresh_ttl_seconds: float | None
) -> float | None: ...


def get_hard_ttl_seconds(
    refresh_mode: RefreshMode, fresh_ttl_seconds: float | None
) -> float | None:
    """Return the eviction TTL for a cache.

    Background caches use a later hard-expiration TTL so stale values can still be
    served while a refresh runs. Foreground caches use the freshness TTL as-is.
    """
    if refresh_mode != "background" or fresh_ttl_seconds is None:
        return fresh_ttl_seconds
    return _get_background_refresh_hard_ttl(fresh_ttl_seconds)


def validate_refresh_mode(refresh_mode: str, ttl_seconds: float | None) -> None:
    """Validate the ``refresh_mode`` parameter shared by both cache decorators.

    Parameters
    ----------
    refresh_mode : str
        The user-provided ``refresh_mode`` value.
    ttl_seconds : float or None
        The resolved ttl in seconds (``None`` if no ttl was provided).

    Raises
    ------
    StreamlitValueError
        Raised if ``refresh_mode`` is not a valid value, or if
        ``refresh_mode="background"`` is used with a non-positive ttl.
    StreamlitMissingRequiredParameterError
        Raised if ``refresh_mode="background"`` is used without a ttl.
    """
    if refresh_mode not in {"foreground", "background"}:
        raise StreamlitValueError("refresh_mode", ["foreground", "background"])

    if refresh_mode == "background":
        if ttl_seconds is None:
            raise StreamlitMissingRequiredParameterError(
                "ttl",
                detail=(
                    'Set a positive `ttl` (for example `ttl="1h"`) or use '
                    '`refresh_mode="foreground"`.'
                ),
            )
        if ttl_seconds <= 0:
            raise StreamlitValueError(
                "ttl",
                ["a positive duration"],
                detail=(
                    "Background refresh requires a positive `ttl` (for example "
                    '`ttl="1h"`) or `refresh_mode="foreground"`.'
                ),
            )


def _capture_session_identity() -> SessionIdentity | None:
    """Snapshot the current session's identity for work on another thread.

    On the script thread this snapshots the run context. On a prefetch or refresh
    thread, which has no run context, it passes on the identity that thread
    already runs with.
    """
    ctx = get_session_identity()
    if ctx is None or isinstance(ctx, SessionIdentity):
        return ctx
    return SessionIdentity.from_ctx(ctx)


def get_session_id_or_throw() -> str:
    """Returns the active session ID from the run context or background identity.

    Raises
    ------
    StreamlitAPIException
        Raised if the thread has neither a run context nor a background identity.
    """
    ctx = get_session_identity()
    if ctx is None:
        raise StreamlitAPIException(
            "A session-scoped cache was accessed outside of the app execution thread. "
            "Make sure all session-scoped caches are read during rendering and not "
            "read in background threads.",
            error_id="session-scoped-cache-outside-app-thread",
        )
    return ctx.session_id


class Cache(Generic[R]):
    """Function cache interface. Caches persist across script runs."""

    # How long an entry stays fresh before a background refresh is due, or None for
    # no freshness limit. Set by subclasses.
    fresh_ttl_seconds: float | None

    def __init__(self) -> None:
        self._value_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._value_locks_lock = threading.Lock()
        # Async computations cannot hold a threading.Lock across an await because
        # another task on the same event loop would block the thread while waiting.
        # A loop-independent Future lets same-key callers await one computation from
        # any thread or event loop.
        self._async_compute_futures: dict[str, concurrent.futures.Future[None]] = {}
        self._async_compute_futures_lock = threading.Lock()
        # Whether this cache is still attached to its manager. Set to False when the
        # cache is replaced (param change), or when the owning session / all caches
        # are cleared. In-flight writes to a detached cache are discarded.
        self._active = True
        # Bumped whenever the *whole* cache is cleared. An async foreground computation
        # or background refresh captures the generation before running user code and
        # discards its write if the generation changed.
        self._generation = 0
        # Maps value_key -> a counter bumped each time that key is individually cleared
        # (func.clear(*args)). In-flight writes capture the counter before running user
        # code and are discarded if it changed. Absent keys read as 0.
        self._key_generations: dict[str, int] = {}
        # Guards invalidation state and the per-key refresh failure cooldowns.
        self._invalidation_lock = threading.Lock()
        # Maps value_key -> monotonic time until which a failed refresh won't retry.
        self._refresh_cooldowns: dict[str, float] = {}
        # Maps value_key -> (trigger time, write time) of the latest background refresh
        # that wrote its result, in write order. A cached entry stored before the
        # trigger time was already replaced, so a caller holding it must not refresh
        # again.
        self._refresh_written: OrderedDict[str, tuple[float, float]] = OrderedDict()
        # Keys written by a prefetch that no call has read yet, oldest first. Read
        # without the lock on every hit, so caches that are never prefetched pay
        # only an emptiness check.
        self._prefetched: OrderedDict[str, None] = OrderedDict()

    @property
    def is_active(self) -> bool:
        """Whether this cache is still attached to its manager."""
        with self._invalidation_lock:
            return self._active

    @property
    def generation(self) -> int:
        """A counter that increments each time the whole cache is cleared."""
        with self._invalidation_lock:
            return self._generation

    def key_generation(self, value_key: str) -> int:
        """The per-key clear counter, captured when a background refresh is triggered."""
        with self._invalidation_lock:
            return self._key_generations.get(value_key, 0)

    def mark_detached(self) -> None:
        """Mark this cache as detached so in-flight writes are discarded."""
        with self._invalidation_lock:
            self._active = False

    def capture_invalidation_token(self, value_key: str) -> CacheInvalidationToken:
        """Capture the cache and key generations at a computation's start."""
        with self._invalidation_lock:
            return CacheInvalidationToken(
                generation=self._generation,
                key_generation=self._key_generations.get(value_key, 0),
            )

    @abstractmethod
    def read_result(self, value_key: str) -> CachedResult[R]:
        """Read a value and associated messages from the cache.

        Raises
        ------
        CacheKeyNotFoundError
            Raised if value_key is not in the cache.
        StreamlitAPIException
            Raised when a thread attempts to read from a session-scoped cache but that
            thread does not have a session associated with it.
        """
        raise NotImplementedError

    def read_result_and_freshness(self, value_key: str) -> CacheReadResult[R]:
        """Read a value together with its freshness.

        Delegates to ``read_result`` and to ``_is_stale``. Foreground caches are never
        stale; background-mode caches override ``_is_stale`` to detect entries that are
        past their freshness TTL. Hard-expired keys never reach this method: the
        storage layer treats them as missing.

        Raises
        ------
        CacheKeyNotFoundError
            Raised if value_key is not in the cache (or, for ``cache_resource``, if a
            configured ``validate`` callable rejects the cached value).
        """
        result = self.read_result(value_key)
        return CacheReadResult(result, is_stale=self._is_stale(result))

    # Positional-only so subclasses can name the parameter freely (e.g. result).
    def _is_stale(self, _result: CachedResult[R], /) -> bool:
        """Whether a present entry is past its freshness TTL.

        Always ``False`` for foreground caches. Background-mode caches override this.
        Hard-expired keys never reach this method: the storage layer treats them as
        missing.
        """
        return False

    @abstractmethod
    def write_result(self, value_key: str, value: R, messages: list[MsgData]) -> None:
        """Write a value and associated messages to the cache, overwriting any existing
        result that uses the value_key.

        Raises
        ------
        StreamlitAPIException
            Raised when a thread attempts to write to a session-scoped cache but that
            thread does not have a session associated with it.
        """
        # We *could* `del self._value_locks[value_key]` here, since nobody will be taking
        # a compute_value_lock for this value_key after the result is written.
        raise NotImplementedError

    def write_result_if_current(
        self,
        value_key: str,
        value: R,
        messages: list[MsgData],
        *,
        invalidation_token: CacheInvalidationToken,
    ) -> bool:
        """Write a foreground result only if its invalidation token is still current.

        The token check and write must be atomic with respect to cache clearing.
        Returns whether the result was written.
        """
        raise NotImplementedError

    def write_background_refresh_result(
        self,
        value_key: str,
        value: R,
        *,
        expected_generation: int,
        expected_key_generation: int,
    ) -> bool:
        """Write back the result of a background refresh, unless it is orphaned.

        The write is discarded (not applied) if the cache was detached, the whole
        cache or the specific key was cleared since the refresh was triggered, or the
        entry is no longer present (hard-evicted, LRU-evicted, or cleared).
        ``cache_resource`` also releases the replaced resource on success and the
        freshly produced resource on a discard so nothing leaks.
        Returns whether the result was written.
        """
        raise NotImplementedError

    def _invalidation_token_is_current(
        self,
        value_key: str,
        invalidation_token: CacheInvalidationToken,
    ) -> bool:
        """Whether an in-flight computation may still write its result."""
        with self._invalidation_lock:
            return (
                self._active
                and self._generation == invalidation_token.generation
                and self._key_generations.get(value_key, 0)
                == invalidation_token.key_generation
            )

    def _refresh_is_orphaned(
        self, value_key: str, *, expected_generation: int, expected_key_generation: int
    ) -> bool:
        """Whether an in-flight background refresh must be discarded on write-back.

        ``True`` if the cache detached, the whole cache was cleared, or this specific
        key was individually cleared since the refresh was triggered.
        """
        return not self._invalidation_token_is_current(
            value_key,
            CacheInvalidationToken(expected_generation, expected_key_generation),
        )

    def in_refresh_cooldown(self, value_key: str) -> bool:
        """Whether a recent background-refresh failure is still on cooldown."""
        with self._invalidation_lock:
            cooldown_until = self._refresh_cooldowns.get(value_key)
            if cooldown_until is None:
                return False
            if TTLCACHE_TIMER() < cooldown_until:
                return True
            # Cooldown elapsed: forget it so a retry can run.
            del self._refresh_cooldowns[value_key]
            return False

    def mark_refresh_failed(self, value_key: str) -> None:
        """Record a background-refresh failure and start its retry cooldown."""
        with self._invalidation_lock:
            self._refresh_cooldowns[value_key] = (
                TTLCACHE_TIMER() + _FAILURE_COOLDOWN_SECONDS
            )

    def clear_refresh_cooldown(self, value_key: str) -> None:
        """Clear any failure cooldown for a key after a successful refresh."""
        with self._invalidation_lock:
            self._refresh_cooldowns.pop(value_key, None)

    def record_refresh_written(self, value_key: str, triggered_at: float) -> None:
        """Record that a background refresh triggered at ``triggered_at`` wrote its
        result, and drop records older than one fresh TTL.
        """
        lifetime = self.fresh_ttl_seconds
        with self._invalidation_lock:
            records = self._refresh_written
            now = TTLCACHE_TIMER()
            records.pop(value_key, None)
            records[value_key] = (triggered_at, now)
            if lifetime is None:
                return
            # Keep each record for one fresh TTL after its write. After that, the
            # entry the refresh wrote is stale too, so the record can no longer flag
            # a duplicate. Records are in write order, so expired ones are at the
            # front.
            while records:
                oldest_key, (_, written_at) = next(iter(records.items()))
                if now - written_at < lifetime:
                    break
                del records[oldest_key]

    def refreshed_since(self, value_key: str, stored_at: float) -> bool:
        """Whether an entry stored at ``stored_at`` was already replaced by a
        background refresh.

        Lets a caller that read a stale entry tell a lock that is free because an
        earlier refresh already finished from one where no refresh has run yet.
        """
        with self._invalidation_lock:
            record = self._refresh_written.get(value_key)
            # Strictly before the trigger: the value this refresh wrote is stamped at
            # or after triggered_at and must stay eligible for a later refresh.
            return record is not None and stored_at < record[0]

    def has_entry(self, value_key: str) -> bool:
        """Whether an unexpired entry is stored, without reading its value."""
        raise NotImplementedError

    def record_prefetched(self, value_key: str) -> None:
        """Record that a prefetch wrote ``value_key``, so a later read is counted."""
        with self._invalidation_lock:
            self._prefetched.pop(value_key, None)
            self._prefetched[value_key] = None
            while len(self._prefetched) > _MAX_TRACKED_PREFETCHES:
                self._prefetched.popitem(last=False)

    def consume_prefetched(self, value_key: str) -> bool:
        """Whether ``value_key`` was prefetched and not read since. Forgets the key."""
        if not self._prefetched:
            return False
        with self._invalidation_lock:
            if value_key not in self._prefetched:
                return False
            del self._prefetched[value_key]
            return True

    def compute_value_lock(self, value_key: str) -> threading.Lock:
        """Return the lock that should be held while computing a new cached value.
        In a popular app with a cache that hasn't been pre-warmed, many sessions may try
        to access a not-yet-cached value simultaneously. We use a lock to ensure that
        only one of those sessions computes the value, and the others block until
        the value is computed.
        """
        with self._value_locks_lock:
            return self._value_locks[value_key]

    def claim_async_compute(self, value_key: str) -> AsyncComputeClaim:
        """Claim a same-key async computation and capture its invalidation token."""
        with self._async_compute_futures_lock:
            future = self._async_compute_futures.get(value_key)
            if future is not None:
                return future, False, None

            future = concurrent.futures.Future()
            self._async_compute_futures[value_key] = future
            # Capturing while the claim lock is held makes this owner either entirely
            # before a clear (and therefore invalidated) or entirely after it.
            invalidation_token = self.capture_invalidation_token(value_key)
            return future, True, invalidation_token

    def complete_async_compute(
        self, value_key: str, future: concurrent.futures.Future[None]
    ) -> None:
        """Wake callers waiting for an async computation to finish."""
        with self._async_compute_futures_lock:
            if self._async_compute_futures.get(value_key) is not future:
                return
            del self._async_compute_futures[value_key]
        self._wake_async_compute_waiters(future)

    @staticmethod
    def _wake_async_compute_waiters(
        future: concurrent.futures.Future[None],
    ) -> None:
        """Complete an async computation signal without masking the owner result."""
        with contextlib.suppress(concurrent.futures.InvalidStateError):
            future.set_result(None)

    def clear(self, key: str | None = None) -> None:
        """Clear values from this cache.
        If no argument is passed, all items are cleared from the cache.
        A key can be passed to clear that key from the cache only.
        """
        with self._value_locks_lock:
            if not key:
                self._value_locks.clear()
            elif key in self._value_locks:
                del self._value_locks[key]
        with self._async_compute_futures_lock:
            # Use the same lock ordering as claim_async_compute so claiming ownership
            # and advancing the generation are atomic with respect to each other.
            with self._invalidation_lock:
                if not key:
                    # A whole-cache clear invalidates every earlier in-flight write.
                    self._generation += 1
                    self._refresh_cooldowns.clear()
                    self._key_generations.clear()
                    self._refresh_written.clear()
                    self._prefetched.clear()
                else:
                    # A per-key clear invalidates only earlier writes for this key.
                    self._key_generations[key] = self._key_generations.get(key, 0) + 1
                    self._refresh_cooldowns.pop(key, None)
                    self._refresh_written.pop(key, None)
                    self._prefetched.pop(key, None)
        self._clear(key=key)

    @abstractmethod
    def _clear(self, key: str | None = None) -> None:
        """Subclasses must implement this to perform cache-clearing logic."""
        raise NotImplementedError


class CachedFuncInfo(Generic[P, R]):
    """Encapsulates data for a cached function instance.

    CachedFuncInfo instances are scoped to a single script run - they're not
    persistent.
    """

    def __init__(
        self,
        func: Callable[P, R],
        hash_funcs: HashFuncsDict | None,
        show_spinner: bool | str,
        show_time: bool = False,
        scope: CacheScope = "global",
        refresh_mode: RefreshMode = "foreground",
    ) -> None:
        self.func = func
        self.hash_funcs = hash_funcs
        self.show_spinner = show_spinner
        self.show_time = show_time
        self.scope = scope
        self.refresh_mode = refresh_mode
        if inspect.isasyncgenfunction(func):
            raise StreamlitAPIException(
                "Async-generator functions cannot be cached. Async generators produce "
                "streams that are one-shot iterators, rather than a single cacheable "
                "result. Consume the async generator and return a materialized result "
                "from an ordinary coroutine function if appropriate.",
                error_id="async-generator-function-not-cacheable",
            )
        self.is_async = inspect.iscoroutinefunction(func)
        if self.is_async and refresh_mode == "background":
            raise StreamlitValueError(
                "refresh_mode",
                ['"foreground"'],
                detail=(
                    "Background refresh is not supported for coroutine functions "
                    '(`async def`). Use `refresh_mode="foreground"` instead.'
                ),
            )

    @property
    def cache_type(self) -> CacheType:
        raise NotImplementedError

    @property
    def cached_message_replay_ctx(self) -> CachedMessageReplayContext:
        raise NotImplementedError

    @property
    def display_name(self) -> str:
        """A human-readable name for the cached function."""
        # self.func is typed as Callable, which does not expose these attributes.
        module = getattr(self.func, "__module__", "?")
        qualname = getattr(self.func, "__qualname__", "?")
        return f"{module}.{qualname}"

    def get_function_cache(self, function_key: str) -> Cache[R]:
        """Get or create the function cache for the given key.

        This is responsible for handling cache scope correctly.
        """
        raise NotImplementedError


def make_cached_func_wrapper(info: CachedFuncInfo[P, R]) -> CachedFunc[P, R]:
    """Create a callable wrapper around a CachedFunctionInfo.

    Calling the wrapper will return the cached value if it's already been
    computed, and will call the underlying function to compute and cache the
    value otherwise.

    The wrapper also has a `clear` function that can be called to clear
    some or all of the wrapper's cached values.
    """
    cached_func = CachedFunc(info)
    return cast("CachedFunc[P, R]", functools.update_wrapper(cached_func, info.func))


class BoundCachedFunc(Generic[P, R]):
    """A wrapper around a CachedFunc that binds it to a specific instance in case of
    decorated function is a class method.
    """

    def __init__(self, cached_func: CachedFunc[P, R], instance: Any) -> None:
        self._cached_func = cached_func
        self._instance = instance

    def __call__(self, *args: P.args, **kwargs: P.kwargs) -> R:
        return self._cached_func(self._instance, *args, **kwargs)

    def __repr__(self) -> str:
        return f"<BoundCachedFunc: {self._cached_func._info.func} of {self._instance}>"

    def clear(self, *args: Any, **kwargs: Any) -> None:
        if args or kwargs:
            # The instance is required as first parameter to allow
            # args to be correctly resolved to the parameter names:
            self._cached_func.clear(self._instance, *args, **kwargs)
        else:
            # if no args/kwargs are specified, we just want to clear the
            # entire cache of this method:
            self._cached_func.clear()


class CachedFunc(Generic[P, R]):
    def __init__(self, info: CachedFuncInfo[P, R]) -> None:
        self._info = info
        self._function_key = _make_function_key(info.cache_type, info.func)
        self._metrics = cache_metrics.get_cache_metrics().get_function_metrics(
            info.cache_type, info.display_name
        )
        if info.refresh_mode == "background":
            self._metrics.enable_background_refresh()

    def __repr__(self) -> str:
        return f"<CachedFunc: {self._info.func}>"

    def __get__(self: CachedFunc[P, R], instance: Any, owner: Any | None = None) -> Any:
        """CachedFunc implements descriptor protocol to support cache methods."""
        if instance is None:
            return self

        bound_func = BoundCachedFunc(self, instance)
        return functools.update_wrapper(bound_func, self)

    def __call__(self, *args: P.args, **kwargs: P.kwargs) -> R:
        """The wrapper. We'll only call our underlying function on a cache miss."""

        spinner_message: str | None = None
        if isinstance(self._info.show_spinner, str):
            spinner_message = self._info.show_spinner
        elif self._info.show_spinner is True and not is_in_skeleton_slot():
            # Inside a skeleton slot, the skeleton is already the loading
            # indicator. Custom text still shows, as the skeleton's label.
            name = cast("FunctionType", self._info.func).__qualname__
            if len(args) == 0 and len(kwargs) == 0:
                spinner_message = f"Running `{name}()`."
            else:
                spinner_message = f"Running `{name}(...)`."

        if self._info.is_async:
            # For a coroutine function, return an awaitable. Awaiting it performs the
            # cache lookup and, on a miss, awaits the underlying coroutine and caches
            # its awaited result.
            return cast(
                "R",
                self._get_or_create_cached_value_async(args, kwargs, spinner_message),
            )

        call_timer = cache_call_timer.start_call(self._info.cache_type, self._metrics)
        try:
            return self._get_or_create_cached_value(
                args, kwargs, spinner_message, call_timer
            )
        finally:
            call_timer.finish()

    def _get_or_create_cached_value(
        self,
        func_args: tuple[Any, ...],
        func_kwargs: dict[str, Any],
        spinner_message: str | None,
        call_timer: cache_call_timer.CacheCallTimer,
    ) -> R:
        # Retrieve the function's cache object. We must do this "just-in-time"
        # (as opposed to in the constructor), because caches can be invalidated
        # at any time.
        cache = self._info.get_function_cache(self._function_key)

        # Generate the key for the cached value. This is based on the
        # arguments passed to the function.
        value_key = _make_value_key(
            cache_type=self._info.cache_type,
            func=self._info.func,
            func_args=func_args,
            func_kwargs=func_kwargs,
            hash_funcs=self._info.hash_funcs,
        )

        # Only a hit is recorded here. `_handle_cache_miss` records a miss just before
        # it runs the function, and a hit if another caller's computation filled the
        # entry while this call waited for the compute lock.
        try:
            read = cache.read_result_and_freshness(value_key)
        except CacheKeyNotFoundError:
            # Not stored (never computed or past the hard-eviction bound): fall
            # through to a blocking foreground compute below.
            pass
        else:
            # A stale value served during a background refresh is still a hit.
            call_timer.record_hit(is_stale=read.is_stale)
            self._record_prefetch_read(cache, value_key)
            if read.is_stale:
                # Background mode, stale grace window: return the stale value now and
                # kick off a single deduplicated background refresh (no spinner).
                self._maybe_trigger_background_refresh(
                    cache, value_key, read.result.stored_at, func_args, func_kwargs
                )
            return self._handle_cache_hit(read.result)

        # only show spinner if there is a message to show and always only for the
        # outermost cache function if cache functions are nested, because the outermost
        # function has to wait for the inner functions anyways. This avoids surprising
        # users with slowdowned apps in case the inner functions are called very often,
        # which would lead to a ton of (empty/spinner) proto messages that will make the
        # app slow (see https://github.com/streamlit/streamlit/issues/9951). This is
        # basically like auto-setting "show_spinner=False" on the @st.cache_data
        # and @st.cache_resource decorators on behalf of the user.
        is_nested_cache_function = in_cached_function.get()

        spinner_or_no_context = (
            get_dg_singleton_instance().main_dg.spinner(
                spinner_message, _cache=True, show_time=self._info.show_time
            )
            if spinner_message is not None and not is_nested_cache_function
            else contextlib.nullcontext()
        )
        with spinner_or_no_context:
            return self._handle_cache_miss(
                cache, value_key, func_args, func_kwargs, call_timer
            )

    def _record_prefetch_read(self, cache: Cache[R], value_key: str) -> None:
        if cache.consume_prefetched(value_key):
            self._metrics.record_prefetch_read()

    def _handle_cache_hit(self, result: CachedResult[R]) -> R:
        """Handle a cache hit: replay the result's cached messages, and return its
        value.
        """
        # In background mode we never replay cached st.* output (the stored messages
        # are empty anyway); output only renders live during the actual miss/refresh.
        if self._info.refresh_mode != "background":
            replay_cached_messages(
                result,
                self._info.cache_type,
                self._info.func,
            )
        return result.value

    def _handle_cache_miss(
        self,
        cache: Cache[R],
        value_key: str,
        func_args: tuple[Any, ...],
        func_kwargs: dict[str, Any],
        call_timer: cache_call_timer.CacheCallTimer,
    ) -> R:
        """Handle a cache miss: compute a new cached value, write it back to the cache,
        and return that newly-computed value.
        """

        # Implementation notes:
        # - We take a "compute_value_lock" before computing our value. This ensures that
        #   multiple sessions don't try to compute the same value simultaneously.
        #
        # - We use a different lock for each value_key, as opposed to a single lock for
        #   the entire cache, so that unrelated value computations don't block on each other.
        #
        # - When retrieving a cache entry that may not yet exist, we use a "double-checked locking"
        #   strategy: first we try to retrieve the cache entry without taking a value lock. (This
        #   happens in `_get_or_create_cached_value()`.) If that fails because the value hasn't
        #   been computed yet, we take the value lock and then immediately try to retrieve cache entry
        #   *again*, while holding the lock. If the cache entry exists at this point, it means that
        #   another thread computed the value before us.
        #
        #   This means that the happy path ("cache entry exists") is a wee bit faster because
        #   no lock is acquired. But the unhappy path ("cache entry needs to be recomputed") is
        #   a wee bit slower, because we do two lookups for the entry.

        with _hold_compute_lock(
            cache.compute_value_lock(value_key), call_timer=call_timer
        ):
            # We've acquired the lock - but another thread may have acquired it first
            # and already computed the value. So we need to test for a cache hit again,
            # before computing.
            try:
                cached_result = cache.read_result(value_key)
                # Another thread computed the value before us. Early exit!
                call_timer.record_hit()
                self._record_prefetch_read(cache, value_key)
                return self._handle_cache_hit(cached_result)
            except CacheKeyNotFoundError:
                # No cache hit -> we will call the cached function
                # below.
                pass

            # We acquired the lock before any other thread. Compute the value!
            call_timer.begin_compute()
            try:
                with self._info.cached_message_replay_ctx.calling_cached_function(
                    self._info.func
                ):
                    computed_value = self._info.func(*func_args, **func_kwargs)
            finally:
                call_timer.end_compute()

            _reject_awaitable_return_value(
                self._info.cache_type, self._info.func, computed_value
            )
            return self._store_computed_value(cache, value_key, computed_value)

    def _store_computed_value(
        self,
        cache: Cache[R],
        value_key: str,
        computed_value: R,
        *,
        invalidation_token: CacheInvalidationToken | None = None,
    ) -> R:
        """Write a freshly computed value back to the cache and return it.

        Shared by the sync and async cache-miss paths. The value has already been
        computed (or awaited); this captures any replay messages, applies the
        background-mode display rules, conditionally writes async results from the
        current cache generation, and translates serialization failures into the
        user-facing cache errors.
        """
        # We've computed our value, and now we need to write it back to the cache
        # along with any "replay messages" that were generated during value computation.
        captured_messages = self._info.cached_message_replay_ctx._most_recent_messages
        if self._info.refresh_mode == "background":
            # Background mode never replays cached st.* output. If the function
            # issued any display commands, warn the user (they render live now but
            # won't reappear on later hits), and store no messages.
            if captured_messages:
                self._emit_background_display_warning()
            messages: list[MsgData] = []
        else:
            messages = captured_messages
        try:
            if invalidation_token is None:
                cache.write_result(value_key, computed_value, messages)
                was_written = True
            else:
                was_written = cache.write_result_if_current(
                    value_key,
                    computed_value,
                    messages,
                    invalidation_token=invalidation_token,
                )
            if not was_written:
                return computed_value
            # A successful (re)compute clears any prior background-refresh failure
            # cooldown, so a later stale window can refresh again even if an earlier
            # refresh failed and the entry then hard-expired and recomputed here.
            cache.clear_refresh_cooldown(value_key)
            return computed_value
        except (CacheError, RuntimeError) as ex:
            # An exception was thrown while we tried to write to the cache. Report
            # it to the user. (We catch `RuntimeError` here because it will be
            # raised by Apache Spark if we do not collect dataframe before
            # using `st.cache_data`.)
            if is_unevaluated_data_object(computed_value):
                # If the returned value is an unevaluated dataframe, raise an error.
                # Unevaluated dataframes are not yet in the local memory, which also
                # means they cannot be properly cached (serialized).
                raise UnevaluatedDataFrameError(
                    f"The function {get_cached_func_name_md(self._info.func)} is "
                    "decorated with `st.cache_data` but it returns an unevaluated "
                    f"data object of type `{type_util.get_fqn_type(computed_value)}`. "
                    "Please convert the object to a serializable format "
                    "(e.g. Pandas DataFrame) before returning it, so "
                    "`st.cache_data` can serialize and cache it."
                ) from ex
            raise UnserializableReturnValueError(
                return_value=computed_value, func=self._info.func
            ) from ex

    async def _get_or_create_cached_value_async(
        self,
        func_args: tuple[Any, ...],
        func_kwargs: dict[str, Any],
        spinner_message: str | None = None,
    ) -> R:
        """Await-aware counterpart of ``_get_or_create_cached_value``.

        Returns the cached result on a hit; on a miss, awaits the underlying
        coroutine and caches its awaited result. Background refresh of stale entries
        is intentionally not driven here (it recomputes off the script thread, which
        cannot await a coroutine); async caches use the foreground path only.
        """
        call_timer = cache_call_timer.start_call(self._info.cache_type, self._metrics)
        try:
            return await self._lookup_or_compute_async(
                func_args, func_kwargs, spinner_message, call_timer
            )
        finally:
            call_timer.finish()

    async def _lookup_or_compute_async(
        self,
        func_args: tuple[Any, ...],
        func_kwargs: dict[str, Any],
        spinner_message: str | None,
        call_timer: cache_call_timer.CacheCallTimer,
    ) -> R:
        cache = self._info.get_function_cache(self._function_key)

        value_key = _make_value_key(
            cache_type=self._info.cache_type,
            func=self._info.func,
            func_args=func_args,
            func_kwargs=func_kwargs,
            hash_funcs=self._info.hash_funcs,
        )

        # As in the sync path, a call is a miss only once it runs the function.
        try:
            cached_result = cache.read_result(value_key)
        except CacheKeyNotFoundError:
            # Hard miss: fall through to the awaiting compute below.
            pass
        else:
            call_timer.record_hit()
            return self._handle_cache_hit(cached_result)

        is_nested_cache_function = in_cached_function.get()
        spinner_or_no_context = (
            get_dg_singleton_instance().main_dg.spinner(
                spinner_message, _cache=True, show_time=self._info.show_time
            )
            if spinner_message is not None and not is_nested_cache_function
            else contextlib.nullcontext()
        )
        with spinner_or_no_context:
            return await self._handle_cache_miss_async(
                cache, value_key, func_args, func_kwargs, call_timer
            )

    async def _handle_cache_miss_async(
        self,
        cache: Cache[R],
        value_key: str,
        func_args: tuple[Any, ...],
        func_kwargs: dict[str, Any],
        call_timer: cache_call_timer.CacheCallTimer,
    ) -> R:
        """Await the underlying coroutine on a miss and cache its awaited result.

        Same-key callers share one computation without blocking an event-loop thread.
        The shared signal is independent of any one event loop, so callers from
        different script threads can wait for the same result. A failed or cancelled
        owner wakes waiters, and one waiter retries the computation.
        """
        while True:
            compute_future, is_owner, invalidation_token = cache.claim_async_compute(
                value_key
            )
            if not is_owner:
                # Shield the shared signal because cancelling one task otherwise
                # propagates through wrap_future and cancels it for the owner and all
                # other waiters.
                call_timer.begin_wait()
                await asyncio.shield(asyncio.wrap_future(compute_future))
                call_timer.end_wait()
                try:
                    cached_result = cache.read_result(value_key)
                except CacheKeyNotFoundError:
                    # The owner failed, was cancelled, or its result was cleared.
                    # Compete to become the owner of the retry.
                    continue
                call_timer.record_hit()
                return self._handle_cache_hit(cached_result)

            try:
                # A result may have been stored after the first optimistic read but
                # before this caller registered as the owner.
                try:
                    cached_result = cache.read_result(value_key)
                except CacheKeyNotFoundError:
                    pass
                else:
                    call_timer.record_hit()
                    return self._handle_cache_hit(cached_result)

                # Owners capture their invalidation token atomically with the claim.
                if invalidation_token is None:  # pragma: no cover - defensive
                    raise RuntimeError(
                        "Async computation owner has no invalidation token"
                    )
                call_timer.begin_compute()
                try:
                    with self._info.cached_message_replay_ctx.calling_cached_function(
                        self._info.func
                    ):
                        # `is_async` guarantees the call returns a coroutine; cast so
                        # the type checker allows awaiting it (the wrapper's `R` is the
                        # coroutine type for an `async def`, not the awaited value type).
                        computed_value = await cast(
                            "Any", self._info.func(*func_args, **func_kwargs)
                        )
                finally:
                    call_timer.end_compute()

                return self._store_computed_value(
                    cache,
                    value_key,
                    computed_value,
                    invalidation_token=invalidation_token,
                )
            finally:
                cache.complete_async_compute(value_key, compute_future)

    def _maybe_trigger_background_refresh(
        self,
        cache: Cache[R],
        value_key: str,
        stale_stored_at: float | None,
        func_args: tuple[Any, ...],
        func_kwargs: dict[str, Any],
    ) -> None:
        """Trigger a deduplicated background refresh for a stale entry.

        Skips the refresh if a recent failure's cooldown is still active, another
        compute/refresh already holds the per-key lock, or a refresh already replaced
        the stale entry (stored at ``stale_stored_at``) after this caller read it. The
        per-key compute lock doubles as the "refresh in flight" flag and is handed to
        the worker, which releases it when done.
        """
        if cache.in_refresh_cooldown(value_key):
            return

        # A non-blocking acquire of the per-key compute lock deduplicates refreshes: a
        # failure means a foreground compute or another refresh is already in flight.
        lock = cache.compute_value_lock(value_key)
        if not lock.acquire(blocking=False):
            return

        if stale_stored_at is not None and cache.refreshed_since(
            value_key, stale_stored_at
        ):
            lock.release()
            return

        # Triggering must never fail the stale-serve path or leak the per-key lock. When
        # the task is scheduled, the worker owns the lock and releases it; otherwise we
        # release it here (in the finally) so the key can be retried on a later access.
        scheduled = False
        try:
            triggered_at = TTLCACHE_TIMER()
            expected_generation = cache.generation
            expected_key_generation = cache.key_generation(value_key)
            # Refreshing a global entry with one viewer's identity would write that
            # viewer's results for everyone, so only session-scoped refreshes get one.
            identity = (
                _capture_session_identity() if self._info.scope == "session" else None
            )
            scheduled = (
                cache_background_refresh.get_background_refresh_manager().submit(
                    lambda: self._run_background_refresh(
                        cache,
                        value_key,
                        func_args,
                        func_kwargs,
                        lock,
                        triggered_at,
                        expected_generation,
                        expected_key_generation,
                        identity,
                    )
                )
            )
        except Exception:
            _LOGGER.warning(
                "Failed to trigger background cache refresh.", exc_info=True
            )
        finally:
            if not scheduled:
                # Saturated pool, degraded runtime, or scheduling error: keep serving
                # stale and retry on a later access.
                lock.release()
                self._metrics.record_background_refresh("skipped")

    def _run_background_refresh(
        self,
        cache: Cache[R],
        value_key: str,
        func_args: tuple[Any, ...],
        func_kwargs: dict[str, Any],
        lock: threading.Lock,
        triggered_at: float,
        expected_generation: int,
        expected_key_generation: int,
        identity: SessionIdentity | None = None,
    ) -> None:
        """Recompute a stale entry off the script thread and write it back.

        Runs without a ScriptRunContext, so st.* display commands and APIs that
        need a live run don't work here. A session-scoped refresh runs with the
        ``identity`` of the session that triggered it, so it can read session-scoped
        caches, caller's-rights connections, ``st.user``, and ``st.context``. Never
        raises: failures log a warning and start a per-key retry cooldown. The
        compute lock is always released.
        """
        try:
            compute_start = time.perf_counter()
            try:
                with background_identity(identity):
                    new_value = self._info.func(*func_args, **func_kwargs)
            finally:
                self._metrics.record_compute_duration(
                    time.perf_counter() - compute_start, trigger="refresh"
                )
            _reject_awaitable_return_value(
                self._info.cache_type, self._info.func, new_value
            )
            if cache.write_background_refresh_result(
                value_key,
                new_value,
                expected_generation=expected_generation,
                expected_key_generation=expected_key_generation,
            ):
                # Record the write before releasing the compute lock so the next
                # caller that acquires it sees the record.
                cache.record_refresh_written(value_key, triggered_at)
            cache.clear_refresh_cooldown(value_key)
            self._metrics.record_background_refresh("success")
        except Exception as ex:
            cache.mark_refresh_failed(value_key)
            self._metrics.record_background_refresh("error")
            _LOGGER.warning(
                "Background cache refresh failed for %s: %s",
                getattr(self._info.func, "__qualname__", "?"),
                ex,
            )
        finally:
            lock.release()

    def _prefetch(
        self, func_args: tuple[Any, ...], func_kwargs: dict[str, Any]
    ) -> None:
        """Queue a background computation of an entry unless it is already fresh.

        Validates the call and hashes the arguments on the calling thread, so
        mistakes raise at the call site. Everything else happens on a prefetch
        worker and never raises.
        """
        ctx = self._validate_prefetch_call()
        manager = cache_prefetch.get_prefetch_manager()
        if not manager.is_enabled:
            return

        cache = self._info.get_function_cache(self._function_key)
        value_key = _make_value_key(
            cache_type=self._info.cache_type,
            func=self._info.func,
            func_args=func_args,
            func_kwargs=func_kwargs,
            hash_funcs=self._info.hash_funcs,
        )

        # A present entry in a foreground cache is fresh, since expired entries read
        # as missing. A background cache can hold a stale entry, and telling it apart
        # means unpickling it, so the worker checks those.
        if self._info.refresh_mode == "foreground" and cache.has_entry(value_key):
            self._metrics.record_prefetch("fresh")
            return
        # Viewer calls ignore this cooldown, which background refresh shares.
        if cache.in_refresh_cooldown(value_key):
            self._metrics.record_prefetch("cooldown")
            return

        manager.request(
            # Session-scoped requests from different sessions fill different caches,
            # so the key includes the cache to keep them apart.
            key=(cache, value_key),
            identity=SessionIdentity.from_ctx(ctx),
            task=lambda identity: self._run_prefetch(
                cache, value_key, func_args, func_kwargs, identity
            ),
            on_drop=lambda: self._metrics.record_prefetch("dropped"),
            # Settings the app makes around the call, such as turning off a
            # framework's loading UI, apply to the prefetch too.
            context=copy_caller_context(),
        )

    def _validate_prefetch_call(self) -> ScriptRunContext:
        """Raise for a prefetch() call that would fail the same way on every run."""
        func_name = getattr(self._info.func, "__qualname__", "?")
        if self._info.is_async:
            raise StreamlitAPIException(
                f"`{func_name}.prefetch()` isn't supported because `{func_name}` is "
                "an `async def` function. Call the function directly instead.",
                error_id="cache-prefetch-async-function",
            )
        if in_cached_function.get():
            raise StreamlitAPIException(
                f"`{func_name}.prefetch()` can't be called inside another cached "
                "function, because a cache hit on that function would skip the "
                "prefetch. Call `prefetch()` from your app script instead.",
                error_id="cache-prefetch-in-cached-function",
            )
        ctx = get_script_run_ctx(suppress_warning=True)
        if ctx is None:
            raise StreamlitAPIException(
                f"`{func_name}.prefetch()` can only be called while a script runs, "
                "because a prefetch runs on behalf of a session. To fill the cache "
                f"outside a script run, call `{func_name}()` directly.",
                error_id="cache-prefetch-outside-script-run",
            )
        return ctx

    def _run_prefetch(
        self,
        cache: Cache[R],
        value_key: str,
        func_args: tuple[Any, ...],
        func_kwargs: dict[str, Any],
        identity: SessionIdentity,
    ) -> None:
        """Compute an entry on a prefetch worker and store it unless it is fresh.

        Never raises: failures log a warning and start the per-key cooldown.
        """
        # Taken here rather than at request time, so a viewer who reaches the entry
        # while the request is still queued computes it instead of waiting.
        lock = cache.compute_value_lock(value_key)
        if not lock.acquire(blocking=False):
            self._metrics.record_prefetch("in_progress")
            return
        try:
            # A viewer may have filled the entry while the request was queued, or a
            # background entry may still be fresh.
            try:
                if not cache.read_result_and_freshness(value_key).is_stale:
                    self._metrics.record_prefetch("fresh")
                    return
            except CacheKeyNotFoundError:
                pass
            # Arguments the script mutated after prefetch() would be computed with
            # the new value and stored under the old key.
            current_key = _make_value_key(
                cache_type=self._info.cache_type,
                func=self._info.func,
                func_args=func_args,
                func_kwargs=func_kwargs,
                hash_funcs=self._info.hash_funcs,
            )
            if current_key != value_key:
                raise PrefetchArgumentsChangedError()  # noqa: TRY301

            token = cache.capture_invalidation_token(value_key)
            triggered_at = TTLCACHE_TIMER()
            replay_ctx = self._info.cached_message_replay_ctx
            compute_start = time.perf_counter()
            try:
                with (
                    background_identity(identity),
                    replay_ctx.calling_cached_function(self._info.func),
                ):
                    value = self._info.func(*func_args, **func_kwargs)
            finally:
                self._metrics.record_compute_duration(
                    time.perf_counter() - compute_start, trigger="prefetch"
                )
            if messages := replay_ctx._most_recent_messages:
                first = messages[0]
                raise PrefetchDisplayError(  # noqa: TRY301
                    f"a `{first.delta_type}` element"
                    if isinstance(first, ElementMsgData)
                    else "a container"
                )
            _reject_awaitable_return_value(
                self._info.cache_type, self._info.func, value
            )

            if cache.write_result_if_current(
                value_key, value, [], invalidation_token=token
            ):
                cache.clear_refresh_cooldown(value_key)
                cache.record_prefetched(value_key)
                if self._info.refresh_mode == "background":
                    # Lets a viewer that read the stale entry just before this write
                    # skip triggering a duplicate refresh.
                    cache.record_refresh_written(value_key, triggered_at)
            self._metrics.record_prefetch("computed")
        except Exception as ex:
            cache.mark_refresh_failed(value_key)
            self._metrics.record_prefetch("error")
            # Argument values stay out of the log.
            _LOGGER.warning(
                "Prefetch failed for %s: %s",
                getattr(self._info.func, "__qualname__", "?"),
                ex,
            )
        finally:
            lock.release()

    def _emit_background_display_warning(self) -> None:
        """Warn that display output won't replay on hits in background mode."""
        from streamlit import exception

        # Mirrors the cached-widget warning: st.exception surfaces it in the
        # app, the log surfaces it in the console.
        warning = CachedStFunctionInBackgroundModeWarning(
            self._info.cache_type, self._info.func
        )
        _LOGGER.warning("%s", warning, stack_info=True)
        exception(warning)

    @overload
    def clear(self) -> None: ...

    @overload
    def clear(self, *args: P.args, **kwargs: P.kwargs) -> None: ...

    @overload
    def clear(self, *args: Any, **kwargs: Any) -> None: ...

    def clear(self, *args: Any, **kwargs: Any) -> None:
        """Clear the cached function's associated cache.

        If no arguments are passed, Streamlit will clear all values cached for
        the function. If arguments are passed, Streamlit will clear the cached
        value for these arguments only.

        Parameters
        ----------
        *args: Any
            Arguments of the cached functions.

        **kwargs: Any
            Keyword arguments of the cached function.

        Examples
        --------
        >>> import streamlit as st
        >>> import time
        >>>
        >>> @st.cache_data
        >>> def foo(bar):
        >>>     time.sleep(2)
        >>>     st.write(f"Executed foo({bar}).")
        >>>     return bar
        >>>
        >>> if st.button("Clear all cached values for `foo`", on_click=foo.clear):
        >>>     foo.clear()
        >>>
        >>> if st.button("Clear the cached value of `foo(1)`"):
        >>>     foo.clear(1)
        >>>
        >>> foo(1)
        >>> foo(2)

        """
        cache = self._info.get_function_cache(self._function_key)
        if args or kwargs:
            key = _make_value_key(
                cache_type=self._info.cache_type,
                func=self._info.func,
                func_args=args,
                func_kwargs=kwargs,
                hash_funcs=self._info.hash_funcs,
            )
        else:
            key = None
        cache.clear(key=key)


def _make_value_key(
    cache_type: CacheType,
    func: Callable[..., Any],
    func_args: tuple[Any, ...],
    func_kwargs: dict[str, Any],
    hash_funcs: HashFuncsDict | None,
) -> str:
    """Create the key for a value within a cache.

    This key is generated from the function's arguments. All arguments
    will be hashed, except for those named with a leading "_".

    Raises
    ------
    StreamlitAPIException
        Raised (with a nicely-formatted explanation message) if we encounter
        an un-hashable arg.
    """

    # Create a (name, value) list of all *args and **kwargs passed to the
    # function.
    arg_pairs: list[tuple[str | None, Any]] = []
    for arg_idx in range(len(func_args)):
        arg_name = _get_positional_arg_name(func, arg_idx)
        arg_pairs.append((arg_name, func_args[arg_idx]))

    for kw_name, kw_val in func_kwargs.items():
        # **kwargs ordering is preserved, per PEP 468
        # https://www.python.org/dev/peps/pep-0468/, so this iteration is
        # deterministic.
        arg_pairs.append((kw_name, kw_val))

    # Create the hash from each arg value, except for those args whose name
    # starts with "_". (Underscore-prefixed args are deliberately excluded from
    # hashing.)
    args_hasher = util.create_fast_hasher()
    for arg_name, arg_value in arg_pairs:
        if arg_name is not None and arg_name.startswith("_"):
            _LOGGER.debug("Not hashing %s because it starts with _", arg_name)
            continue

        try:
            update_hash(
                arg_name,
                hasher=args_hasher,
                cache_type=cache_type,
                hash_source=func,
            )
            # we call update_hash twice here, first time for `arg_name`
            # without `hash_funcs`, and second time for `arg_value` with hash_funcs
            # to evaluate user defined `hash_funcs` only for computing `arg_value` hash.
            update_hash(
                arg_value,
                hasher=args_hasher,
                cache_type=cache_type,
                hash_funcs=hash_funcs,
                hash_source=func,
            )
        except UnhashableTypeError as exc:
            raise UnhashableParamError(cache_type, func, arg_name, arg_value, exc)

    value_key = args_hasher.hexdigest()
    _LOGGER.debug("Cache key: %s", value_key)

    return value_key


def _make_function_key(cache_type: CacheType, func: Callable[..., Any]) -> str:
    """Create the unique key for a function's cache.

    A function's key is stable across reruns of the app, and changes when
    the function's source code changes.
    """
    func_hasher = util.create_fast_hasher()
    func = cast("FunctionType", func)

    # Include the function's __module__ and __qualname__ strings in the hash.
    # This means that two identical functions in different modules
    # will not share a hash.
    # It also means that two identical *nested* functions in the same module
    # *will* share a hash (see https://github.com/streamlit/streamlit/issues/11157).
    update_hash(
        (func.__module__, func.__qualname__),
        hasher=func_hasher,
        cache_type=cache_type,
        hash_source=func,
    )

    # Include the function's source code in its hash. If the source code can't
    # be retrieved, fall back to the function's bytecode instead.
    source_code: str | bytes
    try:
        source_code = inspect.getsource(func)
    except (OSError, TypeError) as ex:  # pragma: no cover - defensive
        _LOGGER.debug(
            "Failed to retrieve function's source code when building its key; "
            "falling back to bytecode.",
            exc_info=ex,
        )
        source_code = func.__code__.co_code

    update_hash(
        source_code, hasher=func_hasher, cache_type=cache_type, hash_source=func
    )

    return func_hasher.hexdigest()


def _get_positional_arg_name(func: Callable[..., Any], arg_index: int) -> str | None:
    """Return the name of a function's positional argument.

    If arg_index is out of range, or refers to a parameter that is not a
    named positional argument (e.g. an *args, **kwargs, or keyword-only param),
    return None instead.
    """
    if arg_index < 0:
        return None

    params = type_util.get_func_parameters(func)
    if arg_index >= len(params):
        return None

    if params[arg_index].kind in {
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.POSITIONAL_ONLY,
    }:
        return params[arg_index].name

    return None
