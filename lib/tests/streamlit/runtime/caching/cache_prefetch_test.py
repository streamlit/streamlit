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

"""Unit tests for the process-wide cache prefetch manager."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from streamlit.runtime.caching import cache_prefetch
from streamlit.runtime.caching.cache_prefetch import _PrefetchManager
from streamlit.runtime.scriptrunner_utils.script_run_context import SessionIdentity
from streamlit.testing.v1.util import patch_config_options

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

_WAIT = 5.0


def _identity(session_id: str) -> SessionIdentity:
    return SessionIdentity(
        session_id=session_id, user_info={}, context_info=None, url=None
    )


class _Recorder:
    """Records which keys ran, with which identity, and which were dropped."""

    def __init__(self) -> None:
        self.ran: list[tuple[str, str]] = []
        self.dropped: list[str] = []
        self._lock = threading.Lock()

    def task(
        self, key: str, gate: threading.Event | None = None
    ) -> Callable[[SessionIdentity], None]:
        def run(identity: SessionIdentity) -> None:
            if gate is not None:
                assert gate.wait(_WAIT)
            with self._lock:
                self.ran.append((key, identity.session_id))

        return run

    def on_drop(self, key: str) -> Callable[[], None]:
        return lambda: self.dropped.append(key)


@pytest.fixture
def manager() -> Iterator[_PrefetchManager]:
    manager = _PrefetchManager(max_workers=1)
    yield manager
    manager.shutdown()


def _request(
    manager: _PrefetchManager,
    recorder: _Recorder,
    key: str,
    session_id: str = "s1",
    gate: threading.Event | None = None,
) -> None:
    manager.request(
        key=key,
        identity=_identity(session_id),
        task=recorder.task(key, gate),
        on_drop=recorder.on_drop(key),
    )


def _block_worker(
    manager: _PrefetchManager, recorder: _Recorder, session_id: str = "blocker"
) -> threading.Event:
    """Occupy the single worker until the returned event is set."""
    gate = threading.Event()
    started = threading.Event()

    def run(identity: SessionIdentity) -> None:
        started.set()
        recorder.task("blocker", gate)(identity)

    manager.request(
        key="blocker", identity=_identity(session_id), task=run, on_drop=lambda: None
    )
    assert started.wait(_WAIT)
    return gate


def test_runs_in_fifo_order_and_duplicate_keeps_its_place(
    manager: _PrefetchManager,
) -> None:
    recorder = _Recorder()
    gate = _block_worker(manager, recorder)
    for key in ("a", "b", "c"):
        _request(manager, recorder, key)
    # A duplicate of "a" from another session joins the queued request.
    _request(manager, recorder, "a", session_id="s2")
    gate.set()

    assert manager.wait_for_session("s1", _WAIT)
    assert [key for key, _ in recorder.ran] == ["blocker", "a", "b", "c"]


def test_full_queue_drops_oldest_and_calls_on_drop(manager: _PrefetchManager) -> None:
    recorder = _Recorder()
    gate = _block_worker(manager, recorder)
    # One worker allows four queued requests.
    for key in ("a", "b", "c", "d", "e"):
        _request(manager, recorder, key)
    gate.set()

    assert manager.wait_for_session("s1", _WAIT)
    assert recorder.dropped == ["a"]
    assert [key for key, _ in recorder.ran] == ["blocker", "b", "c", "d", "e"]


def test_queue_cap_scales_with_workers_and_concurrency_is_bounded() -> None:
    manager = _PrefetchManager(max_workers=2)
    recorder = _Recorder()
    gate = threading.Event()
    running = 0
    max_running = 0
    lock = threading.Lock()

    def task(_identity: SessionIdentity) -> None:
        nonlocal running, max_running
        with lock:
            running += 1
            max_running = max(max_running, running)
        assert gate.wait(_WAIT)
        with lock:
            running -= 1

    try:
        # Two run at once and eight wait, so ten requests drop nothing and the
        # next ones drop the oldest queued requests.
        for i in range(12):
            manager.request(
                key=i,
                identity=_identity("s1"),
                task=task,
                on_drop=recorder.on_drop(str(i)),
            )
        gate.set()
        assert manager.wait_for_session("s1", _WAIT)
    finally:
        manager.shutdown()

    assert max_running == 2
    assert len(recorder.dropped) == 2


def test_drop_session_removes_only_its_requests(manager: _PrefetchManager) -> None:
    recorder = _Recorder()
    gate = _block_worker(manager, recorder)
    _request(manager, recorder, "own", session_id="s1")
    _request(manager, recorder, "other", session_id="s2")
    _request(manager, recorder, "shared", session_id="s1")
    _request(manager, recorder, "shared", session_id="s2")

    manager.drop_session("s1")
    # The shared request survives until its last requester is dropped.
    assert recorder.dropped == ["own"]
    gate.set()

    assert manager.wait_for_session("s2", _WAIT)
    assert recorder.ran[1:] == [("other", "s2"), ("shared", "s2")]


def test_shared_request_is_dropped_with_its_last_requester(
    manager: _PrefetchManager,
) -> None:
    recorder = _Recorder()
    gate = _block_worker(manager, recorder)
    _request(manager, recorder, "shared", session_id="s1")
    _request(manager, recorder, "shared", session_id="s2")

    manager.drop_session("s1")
    manager.drop_session("s2")
    gate.set()

    assert manager.wait_for_session("blocker", _WAIT)
    assert recorder.dropped == ["shared"]
    assert recorder.ran == [("blocker", "blocker")]


def test_shared_request_runs_as_earliest_open_requester(
    manager: _PrefetchManager,
) -> None:
    recorder = _Recorder()
    gate = _block_worker(manager, recorder)
    for session_id in ("s1", "s2", "s3"):
        _request(manager, recorder, "shared", session_id=session_id)
    manager.drop_session("s1")
    gate.set()

    assert manager.wait_for_session("s2", _WAIT)
    assert recorder.ran[1:] == [("shared", "s2")]


def test_outstanding_counts_for_every_requester(manager: _PrefetchManager) -> None:
    recorder = _Recorder()
    gate = _block_worker(manager, recorder)
    _request(manager, recorder, "shared", session_id="s1")
    _request(manager, recorder, "shared", session_id="s2")
    _request(manager, recorder, "own", session_id="s2")

    # Dropping s1 leaves s2's requests outstanding.
    manager.drop_session("s1")
    assert manager.wait_for_session("s1", 0)
    assert not manager.wait_for_session("s2", 0)

    gate.set()
    # A shared request that finishes releases every requester.
    assert manager.wait_for_session("s2", _WAIT)
    assert not manager._outstanding


def test_session_ending_while_its_request_runs(manager: _PrefetchManager) -> None:
    recorder = _Recorder()
    gate = _block_worker(manager, recorder, session_id="s1")

    # A running request isn't in the queue, so dropping the session leaves it
    # outstanding until it finishes.
    manager.drop_session("s1")
    assert not manager.wait_for_session("s1", 0)
    gate.set()

    assert manager.wait_for_session("s1", _WAIT)
    assert not manager._outstanding


def test_wait_for_session_times_out(manager: _PrefetchManager) -> None:
    recorder = _Recorder()
    gate = _block_worker(manager, recorder, session_id="s1")
    try:
        assert manager.wait_for_session("s1", 0.05) is False
    finally:
        gate.set()
    assert manager.wait_for_session("s1", _WAIT) is True


def test_size_zero_disables_manager() -> None:
    manager = _PrefetchManager(max_workers=0)
    recorder = _Recorder()

    _request(manager, recorder, "a")

    assert not manager.is_enabled
    assert manager.wait_for_session("s1", 0)
    assert recorder.ran == []


def test_size_is_read_from_config() -> None:
    with patch_config_options({"runner.cachePrefetchMaxWorkers": 0}):
        manager = _PrefetchManager()
        assert manager.max_workers == 0
        assert not manager.is_enabled


def test_thread_start_failure_latches_off(manager: _PrefetchManager) -> None:
    recorder = _Recorder()
    with patch.object(
        cache_prefetch.ThreadPoolExecutor,
        "submit",
        side_effect=RuntimeError("can't start new thread"),
    ):
        _request(manager, recorder, "a")

    assert not manager.is_enabled
    # The queued request is dropped so nothing waits on it.
    assert recorder.dropped == ["a"]
    assert manager.wait_for_session("s1", 0)

    _request(manager, recorder, "b")
    assert recorder.dropped == ["a"]
    assert recorder.ran == []


def test_reset_restores_the_process_wide_manager() -> None:
    manager = cache_prefetch.get_prefetch_manager()
    with patch.object(
        cache_prefetch.ThreadPoolExecutor,
        "submit",
        side_effect=RuntimeError("can't start new thread"),
    ):
        _request(manager, _Recorder(), "a")
    assert not manager.is_enabled

    cache_prefetch.reset()

    assert manager.is_enabled
