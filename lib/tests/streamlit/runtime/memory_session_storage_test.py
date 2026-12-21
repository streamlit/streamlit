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

import unittest
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

from streamlit.runtime.caching.ttl_cache import TTLCache
from streamlit.runtime.caching.ttl_cleanup_cache import TTLCleanupCache
from streamlit.runtime.memory_session_storage import MemorySessionStorage

if TYPE_CHECKING:
    from streamlit.runtime.session_manager import SessionInfo


class MemorySessionStorageTest(unittest.TestCase):
    """Test MemorySessionStorage.

    These tests check that MemorySessionStorage wraps TTLCache correctly. The
    module-level tests below cover how it shuts down the sessions it drops.
    """

    def test_uses_ttl_cache(self):
        """Verify that the backing cache of a MemorySessionStorage is a TTLCache.

        We do this because we're intentionally avoiding writing tests around cache
        expiry because TTLCache should do this for us. In the case
        that the backing cache for a MemorySessionStorage ever changes, we'll likely be
        responsible for adding our own tests.
        """
        store = MemorySessionStorage()
        assert isinstance(store._cache, TTLCache)

    def test_get(self):
        store = MemorySessionStorage()
        store._cache["foo"] = "bar"

        assert store.get("foo") == "bar"
        assert store.get("baz") is None

    def test_save(self):
        store = MemorySessionStorage()
        session_info = MagicMock()
        session_info.session.id = "foo"

        store.save(session_info)
        assert store.get("foo") == session_info

    def test_delete(self):
        store = MemorySessionStorage()
        store._cache["foo"] = "bar"

        store.delete("foo")
        assert store.get("foo") is None

    def test_list(self):
        store = MemorySessionStorage()
        store._cache["foo"] = "bar"
        store._cache["baz"] = "qux"

        assert store.list() == ["bar", "qux"]


class _FakeClock:
    def __init__(self) -> None:
        self.now = 100.0
        # Seconds the clock moves forward after each read.
        self.step = 0.0

    def __call__(self) -> float:
        now = self.now
        self.now += self.step
        return now


def _create_storage(
    clock: _FakeClock, maxsize: int = 128, ttl: float = 10
) -> MemorySessionStorage:
    store = MemorySessionStorage()
    store._cache = TTLCleanupCache(
        maxsize=maxsize,
        ttl=ttl,
        timer=clock,
        on_release=store._dropped_sessions.append,
    )
    return store


def _create_session_info(session_id: str) -> MagicMock:
    session_info = MagicMock()
    session_info.session.id = session_id
    return session_info


def test_save_shuts_down_expired_sessions() -> None:
    """Saving a session shuts down stored sessions whose TTL has run out."""
    clock = _FakeClock()
    store = _create_storage(clock)
    expired = _create_session_info("expired")
    store.save(expired)

    clock.now += 11
    current = _create_session_info("current")
    store.save(current)

    expired.session.shutdown.assert_called_once()
    current.session.shutdown.assert_not_called()


def test_session_that_expires_during_save_is_shut_down() -> None:
    """A session that expires partway through another session's save is shut down
    later instead of being dropped without a shutdown.
    """
    clock = _FakeClock()
    store = _create_storage(clock)
    expiring = _create_session_info("expiring")
    store.save(expiring)

    # Each clock read moves past the expiry, so "expiring" expires between the
    # reads that one save makes.
    clock.now = 109.9995
    clock.step = 0.001
    store.save(_create_session_info("new"))
    clock.step = 0

    store._expire_sessions()
    expiring.session.shutdown.assert_called_once()


@patch("streamlit.runtime.memory_session_storage.asyncio.get_running_loop")
def test_timer_shuts_down_oldest_session_when_it_expires(
    mock_get_running_loop: MagicMock,
) -> None:
    """One timer shuts down the oldest session at expiry, then waits for the next."""
    loop = mock_get_running_loop.return_value
    clock = _FakeClock()
    store = _create_storage(clock)
    first = _create_session_info("first")
    second = _create_session_info("second")

    store.save(first)
    clock.now += 4
    store.save(second)

    loop.call_later.assert_called_once_with(10, store._expire_sessions)

    clock.now += 7
    store._expire_sessions()

    first.session.shutdown.assert_called_once()
    second.session.shutdown.assert_not_called()
    assert loop.call_later.call_args.args[0] == 3


@patch("streamlit.runtime.memory_session_storage.asyncio.get_running_loop")
def test_timer_does_not_shut_down_resumed_session(
    mock_get_running_loop: MagicMock,
) -> None:
    """The expiry timer doesn't shut down a session that a reconnect removed."""
    loop = mock_get_running_loop.return_value
    clock = _FakeClock()
    store = _create_storage(clock)
    resumed = _create_session_info("resumed")
    store.save(resumed)
    store.delete("resumed")

    clock.now += 11
    store._expire_sessions()

    resumed.session.shutdown.assert_not_called()
    # No new timer is scheduled while the storage is empty.
    loop.call_later.assert_called_once()


@patch("streamlit.runtime.memory_session_storage.asyncio.get_running_loop")
def test_timer_that_fires_early_reschedules_until_session_expires(
    mock_get_running_loop: MagicMock,
) -> None:
    """A timer that fires just before the session expires schedules another one,
    also when the session expires right after the expiry check.
    """
    loop = mock_get_running_loop.return_value
    clock = _FakeClock()
    store = _create_storage(clock)
    session_info = _create_session_info("expiring")
    store.save(session_info)
    original_expire = store._cache.expire

    def expire_then_pass_expiry(
        at_time: float | None = None,
    ) -> list[tuple[str, SessionInfo]]:
        removed = original_expire(at_time)
        clock.now = 110.001
        return removed

    clock.now = 109.999
    with patch.object(store._cache, "expire", side_effect=expire_then_pass_expiry):
        store._expire_sessions()

    session_info.session.shutdown.assert_not_called()
    assert loop.call_later.call_count == 2
    assert loop.call_later.call_args.args == (0, store._expire_sessions)

    store._expire_sessions()
    session_info.session.shutdown.assert_called_once()


def test_get_shuts_down_expired_sessions_when_it_finds_none() -> None:
    """A lookup that finds no session shuts down expired sessions, so a caller can
    reuse the ID without a later expiry clearing the new session's files and caches.
    A lookup that finds a session returns it without shutting any down.
    """
    clock = _FakeClock()
    store = _create_storage(clock)
    expired = _create_session_info("expired")
    store.save(expired)
    clock.now += 5
    live = _create_session_info("live")
    store.save(live)

    clock.now += 6
    assert store.get("live") is live
    expired.session.shutdown.assert_not_called()

    assert store.get("expired") is None
    expired.session.shutdown.assert_called_once()
    live.session.shutdown.assert_not_called()


def _advance_clock_on_shutdown(
    session_info: MagicMock, clock: _FakeClock, seconds: float
) -> None:
    def shutdown() -> None:
        clock.now += seconds

    session_info.session.shutdown.side_effect = shutdown


@patch("streamlit.runtime.memory_session_storage.asyncio.get_running_loop")
def test_timer_shuts_down_session_that_expires_during_another_shutdown(
    mock_get_running_loop: MagicMock,
) -> None:
    """The timer also shuts down a session that expired while it shut down another."""
    loop = mock_get_running_loop.return_value
    clock = _FakeClock()
    store = _create_storage(clock)
    slow = _create_session_info("slow")
    _advance_clock_on_shutdown(slow, clock, 2)
    last = _create_session_info("last")
    store.save(slow)
    clock.now += 1
    store.save(last)

    clock.now += 9
    store._expire_sessions()

    slow.session.shutdown.assert_called_once()
    last.session.shutdown.assert_called_once()
    # The storage is empty, so the first timer is the only one.
    loop.call_later.assert_called_once()


def test_get_shuts_down_session_that_expires_during_another_shutdown() -> None:
    """A lookup that finds no session also shuts down a session that expired while
    it shut down another, instead of leaving it stored.
    """
    clock = _FakeClock()
    store = _create_storage(clock)
    slow = _create_session_info("slow")
    _advance_clock_on_shutdown(slow, clock, 2)
    other = _create_session_info("other")
    store.save(slow)
    clock.now += 1
    store.save(other)

    clock.now += 9.5
    assert store.get("slow") is None

    slow.session.shutdown.assert_called_once()
    other.session.shutdown.assert_called_once()


@patch("streamlit.runtime.memory_session_storage.asyncio.get_running_loop")
def test_save_keeps_session_that_expires_during_another_shutdown(
    mock_get_running_loop: MagicMock,
) -> None:
    """A session that expires while a save shuts down another stays stored until the
    timer shuts it down.
    """
    clock = _FakeClock()
    store = _create_storage(clock)
    slow = _create_session_info("slow")
    _advance_clock_on_shutdown(slow, clock, 2)
    expiring = _create_session_info("expiring")
    store.save(slow)
    clock.now += 1
    store.save(expiring)

    clock.now += 9.5
    store.save(_create_session_info("new"))
    expiring.session.shutdown.assert_not_called()

    store._expire_sessions()

    slow.session.shutdown.assert_called_once()
    expiring.session.shutdown.assert_called_once()


def test_failed_shutdown_does_not_skip_other_expired_sessions() -> None:
    """An error shutting down one session is logged, and the others still shut down."""
    clock = _FakeClock()
    store = _create_storage(clock)
    failing = _create_session_info("failing")
    failing.session.shutdown.side_effect = RuntimeError("boom")
    other = _create_session_info("other")
    store.save(failing)
    store.save(other)

    clock.now += 11
    with patch("streamlit.runtime.memory_session_storage._LOGGER") as mock_logger:
        store.save(_create_session_info("new"))

    other.session.shutdown.assert_called_once()
    mock_logger.exception.assert_called_once()


def test_save_shuts_down_session_evicted_from_full_storage() -> None:
    """A full storage shuts down the least recently used session it evicts."""
    clock = _FakeClock()
    store = _create_storage(clock, maxsize=2)
    oldest = _create_session_info("oldest")
    middle = _create_session_info("middle")
    store.save(oldest)
    store.save(middle)
    # Saving a session again replaces it, so it never evicts another session.
    store.save(middle)
    oldest.session.shutdown.assert_not_called()

    store.save(_create_session_info("newest"))

    oldest.session.shutdown.assert_called_once()
    middle.session.shutdown.assert_not_called()
    assert store.get("oldest") is None


@patch("streamlit.runtime.memory_session_storage.asyncio.get_running_loop")
def test_timer_is_scheduled_for_session_saved_with_zero_ttl(
    mock_get_running_loop: MagicMock,
) -> None:
    """A session saved with a TTL of 0 is shut down by the next timer tick."""
    loop = mock_get_running_loop.return_value
    clock = _FakeClock()
    store = _create_storage(clock, ttl=0)
    session_info = _create_session_info("expired-on-save")

    store.save(session_info)

    loop.call_later.assert_called_once_with(0, store._expire_sessions)
    store._expire_sessions()
    session_info.session.shutdown.assert_called_once()
