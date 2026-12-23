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

import inspect
import threading
import time
import weakref
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from streamlit import config, env_util, runtime
from streamlit.errors import StreamlitAPIException, StreamlitValueError
from streamlit.logger import get_logger
from streamlit.runtime.caching import cache_background_refresh
from streamlit.runtime.caching.cache_type import CacheType
from streamlit.runtime.caching.cache_utils import _make_function_key
from streamlit.time_util import time_to_seconds

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable, Mapping, Sequence

    from streamlit.runtime.app_session import AppSession
    from streamlit.runtime.caching.cache_utils import (
        Cache,
        CachedFunc,
        CacheInvalidationToken,
    )
    from streamlit.runtime.caching.cached_message_replay import MsgData

_LOGGER: Final = get_logger(__name__)
_IDLE_POLL_WAIT_SECONDS: Final = 0.25


@dataclass(frozen=True)
class FreshnessSignal:
    """An internal, process-shared data-change signal."""

    signal_id: str
    reader: Callable[[], Hashable] = field(compare=False, hash=False, repr=False)


@dataclass(frozen=True)
class FreshnessBinding:
    """The freshness configuration attached to one cached function."""

    function_id: str
    signal_id: str
    fragment_keys: tuple[str, ...] | None = None


@dataclass(frozen=True)
class _FreshnessCacheKey:
    signal_id: str
    value: Hashable


@dataclass
class _SignalState:
    signal: FreshnessSignal
    poll_seconds: float
    value: Hashable | None = None
    has_value: bool = False
    generation: int = 0
    activated: bool = False
    paused: bool = True
    last_check: float = 0.0
    stop_event: threading.Event = field(default_factory=threading.Event)
    wake_event: threading.Event = field(default_factory=threading.Event)
    check_lock: threading.Lock = field(default_factory=threading.Lock)
    thread: threading.Thread | None = None


@dataclass
class _FunctionState:
    binding: FreshnessBinding
    cached_func_ref: weakref.ReferenceType[CachedFunc[Any, Any]]
    refresh_in_background: bool
    poll_seconds: float
    caches: weakref.WeakSet[Cache[Any]] = field(default_factory=weakref.WeakSet)


@dataclass(frozen=True)
class _RecordedCall:
    function_id: str
    signal_generation: int
    cache: Cache[Any]
    value_key: str
    args: tuple[Any, ...]
    kwargs: dict[str, Any]


@dataclass
class _SessionState:
    calls_by_fragment: dict[str | None, dict[tuple[str, int, str], _RecordedCall]] = (
        field(default_factory=dict)
    )
    explicit_fragments: dict[str, set[str]] = field(default_factory=dict)
    warned_locations: set[tuple[str, str | None]] = field(default_factory=set)


@dataclass(frozen=True)
class SessionUpdatePlan:
    """A session rerun and the calls to precompute before sending it."""

    fragment_ids: tuple[str, ...] | None
    precompute_calls: tuple[_RecordedCall, ...]


def create_lookup_signal(reader: Callable[[], Hashable]) -> FreshnessSignal:
    """Create a stable signal for a zero-argument lookup function."""
    try:
        signature = inspect.signature(reader)
    except (TypeError, ValueError) as ex:
        raise StreamlitAPIException(
            "The freshness lookup must be a function whose signature can be inspected.",
            error_id="freshness-lookup-signature-unavailable",
        ) from ex

    if signature.parameters:
        raise StreamlitAPIException(
            "The freshness lookup must take no arguments.",
            error_id="freshness-lookup-has-arguments",
        )

    return FreshnessSignal(
        signal_id=f"lookup:{_make_function_key(CacheType.DATA, reader)}",
        reader=reader,
    )


def create_signal(signal_id: str, reader: Callable[[], Hashable]) -> FreshnessSignal:
    """Create a signal whose stable identity is supplied by an integration."""
    return FreshnessSignal(signal_id=signal_id, reader=reader)


def create_snowflake_object_signal(objects: str | Sequence[str]) -> FreshnessSignal:
    """Create a signal for objects on the default Snowflake connection."""
    from streamlit.runtime.connection_factory import connection_factory

    try:
        connection = connection_factory("snowflake")
    except StreamlitAPIException as ex:
        if ex.error_id != "snowflake-missing-connection-config":
            raise
        raise StreamlitAPIException(
            "Snowflake object freshness requires a configured default Snowflake "
            'connection. Configure `st.connection("snowflake")` or use a '
            "zero-argument lookup function.",
            error_id="freshness-snowflake-connection-not-configured",
        ) from ex
    return connection.last_change(objects)


def configure_cached_function(
    cached_func: CachedFunc[Any, Any],
    *,
    signal: FreshnessSignal | Callable[[], Hashable],
    poll: float | str | Any,
    fragment_keys: Sequence[str] | None = None,
) -> FreshnessBinding:
    """Attach freshness behavior to an ``st.cache_data`` wrapper."""
    freshness_signal = (
        signal if isinstance(signal, FreshnessSignal) else create_lookup_signal(signal)
    )
    poll_seconds = time_to_seconds(poll)
    if poll_seconds is None or poll_seconds <= 0:
        raise StreamlitValueError("poll", ["a positive duration"])

    function_id = cached_func._function_key
    binding = FreshnessBinding(
        function_id=function_id,
        signal_id=freshness_signal.signal_id,
        fragment_keys=None if fragment_keys is None else tuple(fragment_keys),
    )
    cached_func._set_freshness_binding(binding)
    _manager.register_function(
        binding=binding,
        signal=freshness_signal,
        poll_seconds=poll_seconds,
        cached_func=cached_func,
    )
    return binding


def get_cached_function_binding(cached_func: Any) -> FreshnessBinding | None:
    """Return a cached wrapper's freshness binding, if it has one."""
    return getattr(cached_func, "_freshness_binding", None)


def register_fragment_dependency(
    binding_or_func: FreshnessBinding | Any, fragment_id: str | None = None
) -> None:
    """Record an explicit fragment dependency for the current session."""
    binding = (
        binding_or_func
        if isinstance(binding_or_func, FreshnessBinding)
        else get_cached_function_binding(binding_or_func)
    )
    if binding is None:
        raise StreamlitAPIException(
            "Every function listed by a freshness-aware fragment must have a "
            "freshness signal.",
            error_id="fragment-rerun-on-function-without-freshness",
        )

    from streamlit.runtime.scriptrunner_utils.script_run_context import (
        ThreadState,
        get_script_run_ctx,
    )

    ctx = get_script_run_ctx(suppress_warning=True)
    resolved_fragment_id = fragment_id or ThreadState.get().fragment_id
    if ctx is None or resolved_fragment_id is None:
        return
    warning_locations = _manager.register_fragment_dependency(
        session_id=ctx.session_id,
        function_id=binding.function_id,
        fragment_id=resolved_fragment_id,
    )
    for _ in warning_locations:
        _LOGGER.warning(
            "A freshness-enabled function with a fragment list was called "
            "outside its listed fragments. That part of the page will not "
            "update when the signal changes."
        )


def begin_session_run(session_id: str, *, is_full_run: bool) -> None:
    """Start tracking a full-app or fragment session run."""
    _manager.begin_session_run(session_id, is_full_run=is_full_run)


def begin_fragment_run(session_id: str, fragment_id: str) -> None:
    """Replace the recorded reads and declarations for one fragment."""
    _manager.begin_fragment_run(session_id, fragment_id)


def clear_session(session_id: str) -> None:
    """Drop all freshness bookkeeping for a session."""
    _manager.clear_session(session_id)


def get_cache_key(binding: FreshnessBinding) -> tuple[_FreshnessCacheKey | None, int]:
    """Return the signal component for a cache key and its generation."""
    return _manager.get_cache_key(binding)


def record_cached_call(
    binding: FreshnessBinding,
    *,
    cache: Cache[Any],
    value_key: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    signal_generation: int,
) -> None:
    """Record a freshness-enabled cache call for the active page."""
    _manager.record_cached_call(
        binding,
        cache=cache,
        value_key=value_key,
        args=args,
        kwargs=kwargs,
        signal_generation=signal_generation,
    )


def write_cache_result_if_current(
    binding: FreshnessBinding,
    signal_generation: int,
    *,
    cache: Cache[Any],
    value_key: str,
    value: Any,
    messages: list[MsgData],
    invalidation_token: CacheInvalidationToken,
) -> bool:
    """Write only while both the signal and cache invalidation tokens are current."""
    return _manager.write_cache_result_if_current(
        binding,
        signal_generation,
        cache=cache,
        value_key=value_key,
        value=value,
        messages=messages,
        invalidation_token=invalidation_token,
    )


def prepare_session_update(
    app_session: AppSession, updates: Mapping[str, int]
) -> SessionUpdatePlan | None:
    """Build the rerun and precompute plan for one settled session."""
    return _manager.prepare_session_update(app_session, updates)


def schedule_session_precompute(
    plan: SessionUpdatePlan, callback: Callable[[bool], None]
) -> bool:
    """Precompute a session's current background-refresh calls."""
    return _manager.schedule_session_precompute(plan, callback)


class _FreshnessManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._signals: dict[str, _SignalState] = {}
        self._functions: dict[str, _FunctionState] = {}
        self._functions_by_signal: dict[str, set[str]] = {}
        self._sessions: dict[str, _SessionState] = {}

    def register_function(
        self,
        *,
        binding: FreshnessBinding,
        signal: FreshnessSignal,
        poll_seconds: float,
        cached_func: CachedFunc[Any, Any],
    ) -> None:
        with self._lock:
            signal_state = self._signals.get(signal.signal_id)
            if signal_state is None:
                signal_state = _SignalState(signal=signal, poll_seconds=poll_seconds)
                self._signals[signal.signal_id] = signal_state
            else:
                signal_state.signal = signal

            old_function = self._functions.get(binding.function_id)
            if old_function is not None:
                self._functions_by_signal.get(
                    old_function.binding.signal_id, set()
                ).discard(binding.function_id)

            self._functions[binding.function_id] = _FunctionState(
                binding=binding,
                cached_func_ref=weakref.ref(cached_func),
                refresh_in_background=(
                    cached_func._info.refresh_mode == "background"
                    and not cached_func._info.is_async
                ),
                poll_seconds=poll_seconds,
                caches=old_function.caches
                if old_function is not None
                else weakref.WeakSet(),
            )
            self._functions_by_signal.setdefault(signal.signal_id, set()).add(
                binding.function_id
            )
            if old_function is not None:
                self._update_signal_poll_seconds(old_function.binding.signal_id)
            self._update_signal_poll_seconds(signal.signal_id)

    def _update_signal_poll_seconds(self, signal_id: str) -> None:
        signal_state = self._signals.get(signal_id)
        if signal_state is None:
            return
        intervals = [
            function_state.poll_seconds
            for function_id in self._functions_by_signal.get(signal_id, ())
            if (function_state := self._functions.get(function_id)) is not None
        ]
        if intervals:
            poll_seconds = min(intervals)
            if poll_seconds != signal_state.poll_seconds:
                signal_state.poll_seconds = poll_seconds
                signal_state.wake_event.set()

    def begin_session_run(self, session_id: str, *, is_full_run: bool) -> None:
        with self._lock:
            session = self._sessions.setdefault(session_id, _SessionState())
            if is_full_run:
                session.calls_by_fragment.clear()
                session.explicit_fragments.clear()
                session.warned_locations.clear()

    def begin_fragment_run(self, session_id: str, fragment_id: str) -> None:
        with self._lock:
            session = self._sessions.setdefault(session_id, _SessionState())
            session.calls_by_fragment[fragment_id] = {}
            for fragments in session.explicit_fragments.values():
                fragments.discard(fragment_id)

    def register_fragment_dependency(
        self, *, session_id: str, function_id: str, fragment_id: str
    ) -> tuple[str | None, ...]:
        with self._lock:
            session = self._sessions.setdefault(session_id, _SessionState())
            listed_fragments = session.explicit_fragments.setdefault(function_id, set())
            listed_fragments.add(fragment_id)
            if not config.get_option("global.developmentMode"):
                return ()

            # Main-script and earlier fragment reads can precede this declaration,
            # so check already-recorded locations as each dependency is registered.
            warning_locations: list[str | None] = []
            for call_fragment_id, calls in session.calls_by_fragment.items():
                warning_key = (function_id, call_fragment_id)
                if (
                    call_fragment_id not in listed_fragments
                    and warning_key not in session.warned_locations
                    and any(call.function_id == function_id for call in calls.values())
                ):
                    session.warned_locations.add(warning_key)
                    warning_locations.append(call_fragment_id)
            return tuple(warning_locations)

    def clear_session(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    def get_cache_key(
        self, binding: FreshnessBinding
    ) -> tuple[_FreshnessCacheKey | None, int]:
        state = self._activate_signal(binding.signal_id)
        self._ensure_current_value(state)
        with self._lock:
            if not state.has_value:
                return None, state.generation
            return (
                _FreshnessCacheKey(binding.signal_id, state.value),
                state.generation,
            )

    def record_cached_call(
        self,
        binding: FreshnessBinding,
        *,
        cache: Cache[Any],
        value_key: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        signal_generation: int,
    ) -> None:
        from streamlit.runtime.scriptrunner_utils.script_run_context import (
            ThreadState,
            get_script_run_ctx,
        )

        with self._lock:
            function_state = self._functions.get(binding.function_id)
            if function_state is None:
                return
            function_state.caches.add(cache)

        ctx = get_script_run_ctx(suppress_warning=True)
        if ctx is None:
            return
        fragment_id = ThreadState.get().fragment_id

        with self._lock:
            session = self._sessions.setdefault(ctx.session_id, _SessionState())
            calls = session.calls_by_fragment.setdefault(fragment_id, {})
            call_key = (binding.function_id, id(cache), value_key)
            calls[call_key] = _RecordedCall(
                function_id=binding.function_id,
                signal_generation=signal_generation,
                cache=cache,
                value_key=value_key,
                args=args,
                kwargs=dict(kwargs),
            )
            should_warn = self._call_is_outside_listed_fragments(
                session=session,
                binding=binding,
                fragment_id=fragment_id,
                fragment_storage=ctx.fragment_storage,
            )
            warning_key = (binding.function_id, fragment_id)
            if should_warn and warning_key not in session.warned_locations:
                session.warned_locations.add(warning_key)
            else:
                should_warn = False

        if should_warn:
            _LOGGER.warning(
                "A freshness-enabled function with a fragment list was called "
                "outside its listed fragments. That part of the page will not "
                "update when the signal changes.",
                stack_info=True,
            )

    def _call_is_outside_listed_fragments(
        self,
        *,
        session: _SessionState,
        binding: FreshnessBinding,
        fragment_id: str | None,
        fragment_storage: Any,
    ) -> bool:
        if not config.get_option("global.developmentMode"):
            return False
        if binding.fragment_keys is not None:
            resolved: set[str] = set()
            for key in binding.fragment_keys:
                try:
                    resolved.update(fragment_storage.resolve_target(key))
                except StreamlitAPIException:
                    continue
            return fragment_id not in resolved
        explicit = session.explicit_fragments.get(binding.function_id)
        return explicit is not None and bool(explicit) and fragment_id not in explicit

    def prepare_session_update(
        self, app_session: AppSession, updates: Mapping[str, int]
    ) -> SessionUpdatePlan | None:
        with self._lock:
            session = self._sessions.get(app_session.id)
            if session is None:
                return None

            affected_function_ids: set[str] = set()
            affected_calls: dict[tuple[str, int, str], _RecordedCall] = {}
            for calls in session.calls_by_fragment.values():
                for call_key, call in calls.items():
                    function_state = self._functions.get(call.function_id)
                    if function_state is None:
                        continue
                    changed_generation = updates.get(function_state.binding.signal_id)
                    if (
                        changed_generation is not None
                        and call.signal_generation < changed_generation
                    ):
                        affected_function_ids.add(call.function_id)
                        affected_calls[call_key] = call

            if not affected_function_ids:
                return None

            full_app = False
            fragment_ids: dict[str, None] = {}
            precompute_calls: dict[tuple[str, int, str], _RecordedCall] = {}
            for function_id in affected_function_ids:
                function_state = self._functions[function_id]
                binding = function_state.binding
                if binding.fragment_keys is not None:
                    for fragment_id in app_session.resolve_freshness_fragment_keys(
                        binding.fragment_keys
                    ):
                        fragment_ids[fragment_id] = None
                else:
                    explicit = session.explicit_fragments.get(function_id)
                    if explicit:
                        for fragment_id in explicit:
                            if app_session.has_fragment(fragment_id):
                                fragment_ids[fragment_id] = None
                    else:
                        full_app = True

                if function_state.refresh_in_background:
                    precompute_calls.update(
                        {
                            call_key: call
                            for call_key, call in affected_calls.items()
                            if call.function_id == function_id
                        }
                    )

            return SessionUpdatePlan(
                fragment_ids=None if full_app else tuple(fragment_ids),
                precompute_calls=tuple(precompute_calls.values()),
            )

    def write_cache_result_if_current(
        self,
        binding: FreshnessBinding,
        signal_generation: int,
        *,
        cache: Cache[Any],
        value_key: str,
        value: Any,
        messages: list[MsgData],
        invalidation_token: CacheInvalidationToken,
    ) -> bool:
        with self._lock:
            signal_state = self._signals.get(binding.signal_id)
            if signal_state is None or signal_state.generation != signal_generation:
                return False
            return cache.write_result_if_current(
                value_key,
                value,
                messages,
                invalidation_token=invalidation_token,
            )

    def schedule_session_precompute(
        self, plan: SessionUpdatePlan, callback: Callable[[bool], None]
    ) -> bool:
        if not plan.precompute_calls:
            return False

        def run() -> None:
            success = True
            for call in plan.precompute_calls:
                with self._lock:
                    function_state = self._functions.get(call.function_id)
                    cached_func = (
                        function_state.cached_func_ref()
                        if function_state is not None
                        else None
                    )
                if cached_func is None:
                    success = False
                    continue
                try:
                    cached_func._precompute_freshness_call(
                        cache=call.cache,
                        args=call.args,
                        kwargs=call.kwargs,
                    )
                except Exception:
                    success = False
                    _LOGGER.warning(
                        "Background freshness precompute failed for %s.",
                        call.function_id,
                        exc_info=True,
                    )
            callback(success)

        return cache_background_refresh.get_background_refresh_manager().submit(run)

    def _activate_signal(self, signal_id: str) -> _SignalState:
        with self._lock:
            state = self._signals[signal_id]
            if state.activated:
                return state
            state.activated = True
            if not env_util.IS_EMSCRIPTEN:
                state.thread = threading.Thread(
                    target=self._poll_signal,
                    args=(state,),
                    name=f"streamlit-freshness-{signal_id[-12:]}",
                    daemon=True,
                )
                state.thread.start()
            return state

    def _ensure_current_value(self, state: _SignalState) -> None:
        should_check = not state.has_value or state.paused
        if env_util.IS_EMSCRIPTEN and state.has_value:
            should_check = time.monotonic() - state.last_check >= state.poll_seconds
        if should_check:
            self._check_signal(
                state,
                wait=True,
                notify_sessions=not env_util.IS_EMSCRIPTEN,
            )

    def _poll_signal(self, state: _SignalState) -> None:
        while not state.stop_event.is_set():
            if not self._has_connected_sessions():
                state.paused = True
                state.wake_event.wait(_IDLE_POLL_WAIT_SECONDS)
                state.wake_event.clear()
                continue

            if state.paused:
                self._check_signal(state)
                state.paused = False
                state.wake_event.wait(state.poll_seconds)
                state.wake_event.clear()
                continue

            started_at = time.monotonic()
            self._check_signal(state)
            elapsed = time.monotonic() - started_at
            if elapsed > state.poll_seconds:
                _LOGGER.warning(
                    "Freshness signal check took %.2fs, longer than its %.2fs "
                    "poll interval.",
                    elapsed,
                    state.poll_seconds,
                )
            state.wake_event.wait(max(0.0, state.poll_seconds - elapsed))
            state.wake_event.clear()

    @staticmethod
    def _has_connected_sessions() -> bool:
        return (
            runtime.exists()
            and runtime.get_instance().state
            == runtime.RuntimeState.ONE_OR_MORE_SESSIONS_CONNECTED
        )

    def _check_signal(
        self,
        state: _SignalState,
        *,
        wait: bool = False,
        notify_sessions: bool = True,
    ) -> None:
        last_check = state.last_check
        if not state.check_lock.acquire(blocking=wait):
            return
        try:
            if wait and state.last_check != last_check:
                return
            try:
                new_value = state.signal.reader()
                hash(new_value)
            except Exception as ex:
                _LOGGER.warning(
                    "Freshness signal check failed; keeping the last value: %s", ex
                )
                return

            state.last_check = time.monotonic()
            with self._lock:
                first_value = not state.has_value
                if first_value:
                    state.value = new_value
                    state.has_value = True
                    state.generation = 1
                else:
                    try:
                        unchanged = bool(state.value == new_value)
                    except Exception as ex:
                        _LOGGER.warning(
                            "Freshness signal values could not be compared; keeping "
                            "the last value: %s",
                            ex,
                        )
                        return
                    if unchanged:
                        return

                function_ids = tuple(
                    self._functions_by_signal.get(state.signal.signal_id, ())
                )
                caches = {
                    cache
                    for function_id in function_ids
                    if (function_state := self._functions.get(function_id)) is not None
                    for cache in function_state.caches
                }
                for cache in caches:
                    try:
                        cache.clear()
                    except Exception:
                        _LOGGER.warning(
                            "Failed to drop entries for a moved freshness signal.",
                            exc_info=True,
                        )
                if not first_value:
                    state.value = new_value
                    state.generation += 1
                generation = state.generation
                session_ids = tuple(self._sessions)

            if notify_sessions:
                for session_id in session_ids:
                    app_session = (
                        runtime.get_instance().get_app_session(session_id)
                        if runtime.exists()
                        else None
                    )
                    if app_session is not None:
                        app_session.request_freshness_update(
                            state.signal.signal_id, generation
                        )
        finally:
            state.check_lock.release()


_manager = _FreshnessManager()
