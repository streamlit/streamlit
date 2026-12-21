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
from typing import Final

from streamlit.logger import get_logger
from streamlit.runtime.caching.ttl_cache import TTLCache
from streamlit.runtime.session_manager import SessionInfo, SessionStorage

_LOGGER: Final = get_logger(__name__)


class MemorySessionStorage(SessionStorage):
    """A SessionStorage that stores sessions in memory.

    At most maxsize sessions are stored with a TTL of ttl seconds. This class is a
    thin wrapper around a TTLCache that complies with the SessionStorage protocol.
    It shuts down each session it drops, whether its TTL ran out or a full storage
    evicted it as the least recently used.

    Call it only from the event loop thread, where its expiry timer also runs.
    """

    # NOTE: The defaults for maxsize and ttl are chosen arbitrarily for now. These
    # numbers are reasonable as the main problems we're trying to solve at the moment are
    # caused by transient disconnects that are usually just short network blips. In the
    # future, we may want to increase both to support use cases such as saving state for
    # much longer periods of time. For example, we may want session state to persist if
    # a user closes their laptop lid and comes back to an app hours later.
    def __init__(
        self,
        maxsize: int = 128,
        ttl_seconds: int = 2 * 60,  # 2 minutes
    ) -> None:
        """Instantiate a new MemorySessionStorage.

        Parameters
        ----------
        maxsize
            The maximum number of sessions we allow to be stored in this
            MemorySessionStorage. If an entry needs to be removed because we have
            exceeded this number, either
            - an expired entry is removed, or
            - the least recently used entry is removed (if no entries have expired).
            Either way, the removed session is shut down.

        ttl_seconds
            The time in seconds for an entry added to a MemorySessionStorage to live.
            After this amount of time has passed for a given entry, it becomes
            inaccessible and its session is shut down.
        """

        self._cache: TTLCache[str, SessionInfo] = TTLCache(
            maxsize=maxsize, ttl=ttl_seconds
        )
        self._expiry_timer: asyncio.TimerHandle | None = None

    def get(self, session_id: str) -> SessionInfo | None:
        session_info = self._cache.get(session_id, None)
        if session_info is None:
            # Shut down expired sessions, including one stored under this ID. A
            # caller that finds no session under an ID may reuse the ID, and
            # shutting the old session down later would clear the uploads and
            # caches the new session keeps under it.
            self._shut_down_expired_sessions()
        return session_info

    def save(self, session_info: SessionInfo) -> None:
        # A plain write would drop expired and evicted sessions without shutting
        # them down, so remove them first. Shut them down only after the write:
        # a session that expires during one of these shutdowns then stays stored
        # for the expiry timer.
        removed = self._cache.expire()
        session_id = session_info.session.id
        if session_id not in self._cache and len(self._cache) >= self._cache.maxsize:
            removed.append(self._cache.popitem())
        self._cache[session_id] = session_info
        self._schedule_expiry()
        _shut_down_sessions(removed)

    def delete(self, session_id: str) -> None:
        del self._cache[session_id]

    def list(self) -> list[SessionInfo]:  # ty: ignore[invalid-type-form]
        return list(self._cache.values())

    def _schedule_expiry(self) -> None:
        """Schedule a timer that shuts down the oldest session once it expires.

        An expired session stays stored until a save, or a lookup that finds no
        session, removes it. Without this timer, it would keep its uploaded files
        and session-scoped caches until the next connection or disconnection.
        """
        # Every entry has the same TTL, so a pending timer fires no later than the
        # oldest entry expires.
        if self._expiry_timer is not None:
            return
        # This includes an expired session that is still stored: a timer can fire
        # just before the session expires, and a TTL of 0 stores sessions that
        # have already expired.
        expires_at = self._cache.next_expiration()
        if expires_at is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # Without a running event loop, the next save, or a lookup that finds
            # no session, shuts down expired sessions.
            return
        self._expiry_timer = loop.call_later(
            max(expires_at - self._cache.timer(), 0), self._expire_sessions
        )

    def _expire_sessions(self) -> None:
        """Shut down expired sessions, then schedule the next expiry timer."""
        self._expiry_timer = None
        self._shut_down_expired_sessions()
        self._schedule_expiry()

    def _shut_down_expired_sessions(self) -> None:
        # More sessions can expire while these shut down, so repeat until none
        # are left.
        while expired := self._cache.expire():
            _shut_down_sessions(expired)


def _shut_down_sessions(removed: list[tuple[str, SessionInfo]]) -> None:
    for _, session_info in removed:
        try:
            session_info.session.shutdown()
        except Exception:
            _LOGGER.exception("Failed to shut down a session removed from storage")
