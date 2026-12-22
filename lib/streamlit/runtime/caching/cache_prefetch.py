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

"""Shared, bounded pool and queue for ``prefetch()`` on ``st.cache_data`` functions.

Prefetches run on a single process-wide pool, separate from the background refresh
pool. Unlike a skipped refresh, a skipped prefetch costs the viewer the cold load it
was meant to avoid, so when every worker is busy a prefetch waits in a FIFO queue
instead of being skipped. The queue is bounded: it holds four requests per worker
and drops the oldest when full.

Requests are keyed, so a request for an entry that is already queued joins the
queued one and keeps its place. Each queued request records the sessions that asked
for it, runs with the identity of the earliest one still open, and is dropped once
every requesting session has ended.

The pool size comes from the ``runner.cachePrefetchMaxWorkers`` config option
(default 4). A size of 0 turns prefetching off. On runtimes that forbid thread
creation, the first failed thread start turns it off for the process.
"""

from __future__ import annotations

import threading
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from streamlit.logger import get_logger

if TYPE_CHECKING:
    import contextvars
    from collections.abc import Callable, Hashable

    from streamlit.runtime.scriptrunner_utils.script_run_context import (
        SessionIdentity,
    )

_LOGGER: Final = get_logger(__name__)

# Fallback pool size used only if the config option can't be read.
_DEFAULT_MAX_WORKERS: Final = 4

# How many queued requests each worker allows before the oldest is dropped.
_QUEUED_REQUESTS_PER_WORKER: Final = 4


@dataclass(frozen=True)
class _Requester:
    identity: SessionIdentity
    # The caller's context variables. A Context can only be entered by one thread
    # at a time, so each requester has its own copy.
    context: contextvars.Context | None


@dataclass
class _QueuedPrefetch:
    # Session ID -> every session that requested this prefetch, in request order.
    requesters: dict[str, _Requester]
    # Runs the prefetch with the given requester's identity. Never raises.
    task: Callable[[SessionIdentity], None]
    # Called when the request is dropped before it runs.
    on_drop: Callable[[], None]


class _PrefetchManager:
    """A process-wide, bounded pool with a deduplicating FIFO queue."""

    def __init__(self, max_workers: int | None = None) -> None:
        """Create the manager.

        Parameters
        ----------
        max_workers : int or None
            When ``None`` (the default, used by the process-wide singleton), the pool
            size is read from the ``runner.cachePrefetchMaxWorkers`` config option on
            first use, since config isn't parsed yet at import time. Tests pass an
            explicit value.
        """
        self._configured_max_workers = max_workers
        self._lock = threading.Lock()
        # Notified whenever a session's outstanding count drops.
        self._outstanding_changed = threading.Condition(self._lock)
        self._queue: OrderedDict[Hashable, _QueuedPrefetch] = OrderedDict()
        # Session ID -> number of queued or running requests that list the session.
        self._outstanding: Counter[str] = Counter()
        self._max_workers: int | None = max_workers
        self._workers = 0
        self._executor: ThreadPoolExecutor | None = None
        # Latched once thread creation fails on a restricted runtime.
        self._threads_unavailable = False

    @property
    def max_workers(self) -> int:
        """The resolved pool size. Zero or less means prefetching is off."""
        if self._max_workers is None:
            from streamlit import config

            try:
                self._max_workers = int(
                    config.get_option("runner.cachePrefetchMaxWorkers")
                )
            except (TypeError, ValueError):  # pragma: no cover - defensive
                self._max_workers = _DEFAULT_MAX_WORKERS
        return self._max_workers

    @property
    def is_enabled(self) -> bool:
        """Whether a request can run: the pool has a size and can start threads."""
        return self.max_workers > 0 and not self._threads_unavailable

    def request(
        self,
        key: Hashable,
        identity: SessionIdentity,
        task: Callable[[SessionIdentity], None],
        on_drop: Callable[[], None],
        context: contextvars.Context | None = None,
    ) -> None:
        """Queue a prefetch, or join an already-queued request for the same key.

        Parameters
        ----------
        key : Hashable
            Identifies the cache entry. Requests with equal keys share one queued
            prefetch.
        identity : SessionIdentity
            The requesting session's identity.
        task : Callable[[SessionIdentity], None]
            Runs the prefetch with the identity of the earliest requester still
            open, which may be another session's. Must not raise.
        on_drop : Callable[[], None]
            Called if the request is dropped before it runs.
        context : contextvars.Context or None
            The caller's context variables. The task runs inside the context of
            the requester whose identity it uses. ``None`` runs it in the worker's
            own context.
        """
        if not self.is_enabled:
            return
        session_id = identity.session_id
        requester = _Requester(identity, context)
        dropped: list[_QueuedPrefetch] = []
        with self._lock:
            if self._threads_unavailable:
                return
            item = self._queue.get(key)
            if item is not None:
                if session_id not in item.requesters:
                    item.requesters[session_id] = requester
                    self._outstanding[session_id] += 1
                return
            if len(self._queue) >= _QUEUED_REQUESTS_PER_WORKER * self.max_workers:
                _, oldest = self._queue.popitem(last=False)
                self._finish_locked(oldest)
                dropped.append(oldest)
            self._queue[key] = _QueuedPrefetch({session_id: requester}, task, on_drop)
            self._outstanding[session_id] += 1
            start_worker = self._workers < self.max_workers
            if start_worker:
                self._workers += 1
        _call_on_drop(dropped)
        if start_worker:
            self._start_worker()

    def _start_worker(self) -> None:
        try:
            with self._lock:
                if self._executor is None:
                    self._executor = ThreadPoolExecutor(
                        max_workers=self.max_workers,
                        thread_name_prefix="CachePrefetch",
                    )
                executor = self._executor
            # ThreadPoolExecutor starts threads lazily on submit, so a restricted
            # runtime raises RuntimeError("can't start new thread") here.
            executor.submit(self._drain)
        except RuntimeError:
            _LOGGER.warning(
                "Cache prefetch is unavailable on this runtime. prefetch() calls "
                "will do nothing."
            )
            with self._lock:
                self._threads_unavailable = True
                self._workers -= 1
                # No worker may be left to run what is queued, so drop it rather
                # than leave sessions waiting on it.
                dropped = list(self._queue.values())
                self._queue.clear()
                for item in dropped:
                    self._finish_locked(item)
            _call_on_drop(dropped)

    def _drain(self) -> None:
        """Run queued requests in FIFO order until the queue is empty."""
        while True:
            with self._lock:
                if not self._queue:
                    self._workers -= 1
                    return
                _, item = self._queue.popitem(last=False)
                # Requesters whose sessions ended were removed by drop_session, so
                # the first one left is the earliest still open.
                requester = next(iter(item.requesters.values()))
            try:
                if requester.context is None:
                    item.task(requester.identity)
                else:
                    requester.context.run(item.task, requester.identity)
            except Exception:  # pragma: no cover - tasks handle their own errors
                _LOGGER.warning("Cache prefetch task failed.", exc_info=True)
            finally:
                with self._lock:
                    self._finish_locked(item)

    def drop_session(self, session_id: str) -> None:
        """Remove an ended session from every queued request.

        A request left with no requesters is dropped. Requests that are already
        running finish either way.
        """
        dropped: list[_QueuedPrefetch] = []
        with self._lock:
            for key, item in list(self._queue.items()):
                if item.requesters.pop(session_id, None) is None:
                    continue
                self._decrement_locked(session_id)
                if not item.requesters:
                    del self._queue[key]
                    dropped.append(item)
        _call_on_drop(dropped)

    def wait_for_session(self, session_id: str, timeout: float | None) -> bool:
        """Wait until no queued or running request lists the session.

        Returns ``False`` if ``timeout`` seconds pass first.
        """
        with self._outstanding_changed:
            return self._outstanding_changed.wait_for(
                lambda: self._outstanding[session_id] == 0, timeout
            )

    def _finish_locked(self, item: _QueuedPrefetch) -> None:
        for session_id in item.requesters:
            self._decrement_locked(session_id)

    def _decrement_locked(self, session_id: str) -> None:
        self._outstanding[session_id] -= 1
        if self._outstanding[session_id] <= 0:
            del self._outstanding[session_id]
        self._outstanding_changed.notify_all()

    def shutdown(self) -> None:
        """Drop queued requests, wait for running ones, and reset all state.

        Intended for tests.
        """
        with self._lock:
            self._queue.clear()
            executor = self._executor
            self._executor = None
        if executor is not None:
            executor.shutdown(wait=True)
        with self._lock:
            self._outstanding.clear()
            self._workers = 0
            self._max_workers = self._configured_max_workers
            self._threads_unavailable = False


def _call_on_drop(items: list[_QueuedPrefetch]) -> None:
    for item in items:
        try:
            item.on_drop()
        except Exception:  # pragma: no cover - defensive
            _LOGGER.debug("Prefetch on_drop callback failed.", exc_info=True)


# Process-wide singleton.
_prefetch_manager = _PrefetchManager()


def get_prefetch_manager() -> _PrefetchManager:
    """Return the process-wide prefetch manager."""
    return _prefetch_manager


def reset() -> None:
    """Reset the process-wide manager. Intended for use in tests."""
    _prefetch_manager.shutdown()
