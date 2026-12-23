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

import pytest

from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.runtime.app_session import AppSession, AppSessionState
from streamlit.runtime.script_data import ScriptData
from streamlit.runtime.session_manager import SessionInfo, SessionStorage
from streamlit.runtime.stats import CounterStat, GaugeStat, Stat
from streamlit.runtime.websocket_session_manager import WebsocketSessionManager
from streamlit.testing.v1.util import patch_config_options

if TYPE_CHECKING:
    from collections.abc import Iterator


class MockSessionStorage(SessionStorage):
    """A simple SessionStorage implementation used for testing.

    Essentially just a thin wrapper around a dict. This class exists so that we don't
    accidentally have our WebsocketSessionManager tests rely on a real SessionStorage
    implementation.
    """

    def __init__(self):
        self._cache = {}

    def get(self, session_id):
        return self._cache.get(session_id, None)

    def save(self, session_info):
        self._cache[session_info.session.id] = session_info

    def delete(self, session_id):
        del self._cache[session_id]

    def list(self):
        return list(self._cache.values())


@patch(
    "streamlit.runtime.app_session.asyncio.get_running_loop",
    new=MagicMock(),
)
@patch("streamlit.runtime.app_session.LocalSourcesWatcher", new=MagicMock())
@patch("streamlit.runtime.app_session.ScriptRunner", new=MagicMock())
class WebsocketSessionManagerTests(unittest.TestCase):
    def setUp(self):
        self.session_mgr = WebsocketSessionManager(
            session_storage=MockSessionStorage(),
            uploaded_file_manager=MagicMock(),
            script_cache=MagicMock(),
            message_enqueued_callback=MagicMock(),
        )

    def connect_session(
        self,
        existing_session_id=None,
        session_id_override=None,
        client=None,
        user_info=None,
    ):
        return self.session_mgr.connect_session(
            client=client or MagicMock(),
            script_data=ScriptData("/fake/script_path.py", is_hello=False),
            user_info={} if user_info is None else user_info,
            existing_session_id=existing_session_id,
            session_id_override=session_id_override,
        )

    def test_connect_session(self):
        session_id = self.connect_session()
        session_info = self.session_mgr._active_session_info_by_id[session_id]

        assert session_info.session.id == session_id

    def test_connect_session_check(self):
        with pytest.raises(
            RuntimeError,
            match=r"Only one of existing_session_id and session_id_override should be truthy. "
            r"This should never happen.",
        ):
            self.connect_session(
                existing_session_id="existing_session_id",
                session_id_override="session_id_override",
            )

    def test_connect_session_with_session_id_override(self):
        self.connect_session(session_id_override="my_session_id")
        session_info = self.session_mgr._active_session_info_by_id["my_session_id"]

        assert session_info.session.id == "my_session_id"

    def test_session_id_override_closes_stored_session_with_same_id(self) -> None:
        """Reusing a stored session's ID shuts that session down before the new one."""
        self.connect_session(session_id_override="my_session_id")
        old_session = self.session_mgr.get_session_info("my_session_id").session
        self.session_mgr.disconnect_session("my_session_id")
        assert self.session_mgr._session_storage.get("my_session_id") is not None

        self.connect_session(session_id_override="my_session_id")

        new_session = self.session_mgr.get_session_info("my_session_id").session
        assert new_session is not old_session
        assert old_session._state == AppSessionState.SHUTDOWN_REQUESTED
        assert new_session._state != AppSessionState.SHUTDOWN_REQUESTED
        assert self.session_mgr._session_storage.get("my_session_id") is None

    def test_connect_session_on_invalid_session_id(self):
        """Test that connect_session gives us a new session if existing_session_id is invalid."""
        session_id = self.connect_session(existing_session_id="not a valid session")
        session_info = self.session_mgr._active_session_info_by_id[session_id]

        assert session_info.session.id == session_id
        assert session_info.session.id != "not a valid session"

    @patch("streamlit.runtime.websocket_session_manager._LOGGER")
    def test_logs_when_reconnect_cannot_find_its_session(
        self, mock_logger: MagicMock
    ) -> None:
        """A reconnect that loses its session state is logged; other connects aren't."""
        session_id = self.connect_session()
        self.session_mgr.disconnect_session(session_id)
        assert self.connect_session(existing_session_id=session_id) == session_id
        mock_logger.info.assert_not_called()

        self.connect_session(existing_session_id="unknown-id")

        mock_logger.info.assert_called_once()
        assert "no longer available" in mock_logger.info.call_args.args[0]
        # The id is unverified client input, so it must stay out of the log.
        assert "unknown-id" not in str(mock_logger.info.call_args)
        mock_logger.warning.assert_not_called()

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    @patch("streamlit.runtime.websocket_session_manager._LOGGER.warning")
    def test_connect_session_reconnects_if_already_connected(self, patched_warning):
        original_client = MagicMock()
        session_id = self.connect_session(client=original_client)
        active_session_info = self.session_mgr._active_session_info_by_id[session_id]
        original_session = active_session_info.session
        # Simulate some runs so we can verify state is preserved across the handoff.
        active_session_info.script_run_count = 5

        new_client = MagicMock()
        reconnected_session_id = self.connect_session(
            existing_session_id=session_id, client=new_client
        )
        reconnected_session_info = self.session_mgr.get_session_info(
            reconnected_session_id
        )

        assert reconnected_session_id == session_id
        assert reconnected_session_info.session == original_session
        assert reconnected_session_info.client == new_client
        # The still-active session is reused, so its state (e.g. run count) is
        # preserved rather than discarded for a brand-new session.
        assert reconnected_session_info.script_run_count == 5
        # The stale connection's script is stopped during the handoff.
        original_session.request_script_stop.assert_called_once()
        # The session is moved back out of storage into the active pool.
        assert session_id in self.session_mgr._active_session_info_by_id
        assert session_id not in self.session_mgr._session_storage._cache

        patched_warning.assert_called_with(
            "Session with id %s is already connected! Reconnecting to existing session.",
            session_id,
        )

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    @patch("streamlit.runtime.websocket_session_manager._LOGGER.warning")
    def test_connect_session_ignores_active_reconnect_on_identity_mismatch(
        self, patched_warning
    ):
        """A reconnect to a still-active session owned by a different user is ignored.

        The reconnecting connection must get a brand-new session while the
        original session and its client are left completely untouched, so a
        different user cannot take over an active session by presenting its id.
        """
        original_client = MagicMock()
        session_id = self.connect_session(
            client=original_client, user_info={"email": "alice@example.com"}
        )
        original_session_info = self.session_mgr._active_session_info_by_id[session_id]
        original_session = original_session_info.session

        new_client = MagicMock()
        new_session_id = self.connect_session(
            existing_session_id=session_id,
            client=new_client,
            user_info={"email": "bob@example.com"},
        )

        # A new session ID is returned to the reconnecting client.
        assert new_session_id != session_id
        new_session_info = self.session_mgr.get_session_info(new_session_id)
        assert new_session_info.client == new_client

        # The original session remains active, with its original client attached.
        assert session_id in self.session_mgr._active_session_info_by_id
        assert (
            self.session_mgr._active_session_info_by_id[session_id]
            is original_session_info
        )
        assert original_session_info.client == original_client

        # The original session is never torn down: request_script_stop and
        # disconnect_file_watchers are not called, and it is not moved to storage.
        original_session.request_script_stop.assert_not_called()
        original_session.disconnect_file_watchers.assert_not_called()
        assert self.session_mgr._session_storage.get(session_id) is None

        # The event is counted as a new connection, not a reconnect.
        assert self.session_mgr._connect_count == 2
        assert self.session_mgr._reconnect_count == 0

        patched_warning.assert_called_with(
            "Ignoring reconnect to active session id %s: user identity "
            "mismatch. Connecting to a new session instead.",
            session_id,
        )

    def test_connect_session_explodes_if_ID_collission(self):
        session_id = self.connect_session()
        with (
            pytest.raises(RuntimeError),
            patch("streamlit.runtime.app_session.uuid.uuid4", return_value=session_id),
        ):
            self.connect_session()

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    def test_disconnect_and_reconnect_session(self):
        session_id = self.connect_session()
        original_session_info = self.session_mgr.get_session_info(session_id)
        original_client = original_session_info.client

        # File watchers are registered on AppSession creation.
        original_session_info.session.register_file_watchers.assert_called_once()

        self.session_mgr.disconnect_session(session_id)

        assert session_id not in self.session_mgr._active_session_info_by_id
        assert session_id in self.session_mgr._session_storage._cache
        original_session_info.session.disconnect_file_watchers.assert_called_once()
        original_session_info.session.request_script_stop.assert_called_once()

        # Call disconnect_session again to verify that disconnect_session is idempotent.
        self.session_mgr.disconnect_session(session_id)

        assert session_id not in self.session_mgr._active_session_info_by_id
        assert session_id in self.session_mgr._session_storage._cache
        original_session_info.session.disconnect_file_watchers.assert_called_once()
        original_session_info.session.request_script_stop.assert_called_once()

        # Reconnect to the existing session.
        reconnected_session_id = self.connect_session(existing_session_id=session_id)
        reconnected_session_info = self.session_mgr.get_session_info(
            reconnected_session_id
        )

        assert reconnected_session_id == session_id
        assert reconnected_session_info.session == original_session_info.session
        assert reconnected_session_info != original_session_info
        assert reconnected_session_info.client != original_client
        # File watchers are registered on AppSession creation and again on AppSession
        # reconnect.
        assert reconnected_session_info.session.register_file_watchers.call_count == 2

    @patch_config_options({"server.fileWatcherType": "none"})
    def test_reconnect_does_not_create_local_sources_watcher_if_file_watching_disabled(
        self,
    ) -> None:
        """Reconnect must not construct a LocalSourcesWatcher when watching is off.

        Uses the real register_file_watchers and patches LocalSourcesWatcher
        locally, overriding the class-level mock, so the test can check whether
        it is constructed.
        """
        with patch(
            "streamlit.runtime.app_session.LocalSourcesWatcher"
        ) as patched_local_sources_watcher:
            session_id = self.connect_session()
            self.session_mgr.disconnect_session(session_id)
            reconnected_session_id = self.connect_session(
                existing_session_id=session_id
            )
            session = self.session_mgr.get_session_info(reconnected_session_id).session

            assert reconnected_session_id == session_id
            patched_local_sources_watcher.assert_not_called()
            assert session._local_sources_watcher is None

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    @patch("streamlit.runtime.websocket_session_manager._LOGGER.warning")
    def test_logged_out_active_session_is_not_resumed(
        self, patched_warning: MagicMock
    ) -> None:
        """connect_session gives a new connection its own session after logout.

        The original client stays attached and can still enqueue messages.
        """
        alice = {"email": "alice@example.com"}
        original_client = MagicMock()
        session_id = self.connect_session(client=original_client, user_info=alice)
        original_session_info = self.session_mgr._active_session_info_by_id[session_id]
        original_session = original_session_info.session
        original_session_state = original_session.session_state

        original_session.clear_user_info()

        new_client = MagicMock()
        new_session_id = self.connect_session(
            existing_session_id=session_id, client=new_client, user_info={}
        )

        assert new_session_id != session_id
        assert self.session_mgr._reconnect_count == 0
        new_session_info = self.session_mgr.get_session_info(new_session_id)
        assert new_session_info is not None
        assert new_session_info.session.session_state is not original_session_state
        assert new_session_info.client == new_client

        assert session_id in self.session_mgr._active_session_info_by_id
        assert (
            self.session_mgr._active_session_info_by_id[session_id]
            is original_session_info
        )
        assert original_session_info.client is original_client

        original_session.request_script_stop.assert_not_called()
        original_session.disconnect_file_watchers.assert_not_called()
        assert self.session_mgr._session_storage.get(session_id) is None

        assert self.session_mgr._connect_count == 2

        patched_warning.assert_called_with(
            "Ignoring reconnect to logged-out session id %s. "
            "Connecting to a new session instead.",
            session_id,
        )

        # The original session stays open so logout can still flush messages.
        msg = ForwardMsg()
        original_session._enqueue_forward_msg(msg)
        assert original_session.flush_browser_queue() == [msg]
        assert original_session._state != AppSessionState.SHUTDOWN_REQUESTED

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    @patch("streamlit.runtime.websocket_session_manager._LOGGER.warning")
    def test_logout_mark_blocks_same_user_handoff(
        self, patched_warning: MagicMock
    ) -> None:
        """A logout mark stops a same-user reconnect from disconnecting the original."""
        alice = {"email": "alice@example.com"}
        original_client = MagicMock()
        session_id = self.connect_session(client=original_client, user_info=alice)
        original_session_info = self.session_mgr._active_session_info_by_id[session_id]
        original_session = original_session_info.session

        self.session_mgr.mark_session_nonresumable(session_id)
        new_session_id = self.connect_session(
            existing_session_id=session_id,
            client=MagicMock(),
            user_info=alice,
        )

        assert new_session_id != session_id
        assert (
            self.session_mgr._active_session_info_by_id[session_id]
            is original_session_info
        )
        assert original_session_info.client is original_client
        original_session.request_script_stop.assert_not_called()
        patched_warning.assert_called_with(
            "Ignoring reconnect to logged-out session id %s. "
            "Connecting to a new session instead.",
            session_id,
        )

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    def test_logged_out_id_is_not_reused_as_session_id_override(self) -> None:
        """A logged-out id is not assigned to a newly created session."""
        alice = {"email": "alice@example.com"}
        session_id = self.connect_session(user_info=alice)
        self.session_mgr.disconnect_session(session_id)
        self.session_mgr.mark_session_nonresumable(session_id)

        new_session_id = self.connect_session(
            session_id_override=session_id, user_info={}
        )

        assert new_session_id != session_id
        assert self.session_mgr._session_storage.get(session_id) is not None

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    def test_disconnect_keeps_session_caches_for_reconnect(self) -> None:
        """disconnect_session leaves session-scoped caches to the session's shutdown."""
        session_id = self.connect_session()
        session_info = self.session_mgr.get_session_info(session_id)
        assert session_info is not None

        with patch.object(session_info.session, "clear_session_caches") as clear:
            self.session_mgr.disconnect_session(session_id)

        stored_session_info = self.session_mgr._session_storage.get(session_id)
        assert stored_session_info is not None
        assert stored_session_info.session is session_info.session
        clear.assert_not_called()

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    def test_disconnect_shuts_down_logged_out_session(self) -> None:
        """disconnect_session shuts down a logged-out session instead of saving it."""
        alice = {"email": "alice@example.com"}
        session_id = self.connect_session(user_info=alice)
        session_info = self.session_mgr.get_session_info(session_id)
        assert session_info is not None
        session = session_info.session
        original_session_state = session.session_state

        session.clear_user_info()
        self.session_mgr.disconnect_session(session_id)

        assert session_id not in self.session_mgr._active_session_info_by_id
        assert self.session_mgr._session_storage.get(session_id) is None
        assert self.session_mgr._disconnect_count == 1
        assert session._state == AppSessionState.SHUTDOWN_REQUESTED

        new_session_id = self.connect_session(
            existing_session_id=session_id, user_info={}
        )
        assert new_session_id != session_id
        new_session_info = self.session_mgr.get_session_info(new_session_id)
        assert new_session_info is not None
        assert new_session_info.session.session_state is not original_session_state
        assert self.session_mgr._reconnect_count == 0

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    def test_disconnect_deletes_stored_session_when_logout_runs_mid_disconnect(
        self,
    ) -> None:
        """A logout that runs during disconnect_session does not leave the session in storage."""
        alice = {"email": "alice@example.com"}
        session_id = self.connect_session(user_info=alice)
        session_info = self.session_mgr.get_session_info(session_id)
        assert session_info is not None
        session = session_info.session

        # The first read still sees a resumable session, which is the window
        # where disconnect would save it. Logout then clears the flag.
        with patch.object(session, "is_resumable", side_effect=[True, False]):
            self.session_mgr.disconnect_session(session_id)

        assert session_id not in self.session_mgr._active_session_info_by_id
        assert self.session_mgr._session_storage.get(session_id) is None
        assert session._state == AppSessionState.SHUTDOWN_REQUESTED

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    def test_close_session_removes_logged_out_stored_session(self) -> None:
        """close_session deletes a logged-out session that is only in storage."""
        alice = {"email": "alice@example.com"}
        session_id = self.connect_session(user_info=alice)
        self.session_mgr.disconnect_session(session_id)
        assert self.session_mgr._session_storage.get(session_id) is not None

        stored = self.session_mgr.get_session_info(session_id)
        assert stored is not None
        stored.session.clear_user_info()
        assert not self.session_mgr.is_active_session(session_id)
        self.session_mgr.close_session(session_id)

        assert self.session_mgr.get_session_info(session_id) is None
        new_session_id = self.connect_session(
            existing_session_id=session_id, user_info={}
        )
        assert new_session_id != session_id

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    def test_same_logged_in_user_reconnects_to_same_session(self) -> None:
        """The same logged-in user reconnects to the original session state."""
        alice = {"email": "alice@example.com"}
        session_id = self.connect_session(user_info=alice)
        original = self.session_mgr.get_session_info(session_id)
        assert original is not None
        original_session_state = original.session.session_state

        self.session_mgr.disconnect_session(session_id)
        reconnected_id = self.connect_session(
            existing_session_id=session_id, user_info=alice
        )

        assert reconnected_id == session_id
        reconnected = self.session_mgr.get_session_info(reconnected_id)
        assert reconnected is not None
        assert reconnected.session.session_state is original_session_state

    def test_disconnect_session_on_invalid_session_id(self):
        # Just check that no error is thrown.
        self.session_mgr.disconnect_session("nonexistent_session")

    def test_get_active_session_info(self):
        session_id = self.connect_session()

        active_session_info = self.session_mgr.get_active_session_info(session_id)
        assert active_session_info.session.id == session_id

    def test_get_active_session_info_on_invalid_session_id(self):
        assert self.session_mgr.get_active_session_info("nonexistent_session") is None

    def test_get_active_session_info_on_disconnected_session(self):
        session_id = self.connect_session()
        self.session_mgr.disconnect_session(session_id)

        assert self.session_mgr.get_active_session_info(session_id) is None

    def test_is_active_session(self):
        session_id = self.connect_session()
        assert self.session_mgr.is_active_session(session_id)

    def test_is_active_session_on_invalid_session_id(self):
        assert not self.session_mgr.is_active_session("nonexistent_session")

    def test_is_active_session_on_disconnected_session(self):
        session_id = self.connect_session()
        self.session_mgr.disconnect_session(session_id)

        assert not self.session_mgr.is_active_session(session_id)

    def test_list_active_sessions(self):
        session_ids = []
        for _ in range(3):
            session_ids.append(self.connect_session())

        assert [
            s.session.id for s in self.session_mgr.list_active_sessions()
        ] == session_ids

    @patch("streamlit.runtime.app_session.AppSession.shutdown", new=MagicMock())
    def test_close_session_on_active_session(self):
        session_id = self.connect_session()
        session_info = self.session_mgr.get_session_info(session_id)
        self.session_mgr.close_session(session_id)

        assert session_id not in self.session_mgr._active_session_info_by_id
        assert session_id not in self.session_mgr._session_storage._cache
        session_info.session.shutdown.assert_called_once()

    @patch("streamlit.runtime.app_session.AppSession.shutdown", new=MagicMock())
    def test_close_session_on_inactive_session(self):
        session_id = self.connect_session()
        session_info = self.session_mgr.get_session_info(session_id)
        self.session_mgr.disconnect_session(session_id)

        # Sanity check.
        assert not self.session_mgr.is_active_session(session_id)

        self.session_mgr.close_session(session_id)

        assert session_id not in self.session_mgr._active_session_info_by_id
        assert session_id not in self.session_mgr._session_storage._cache
        session_info.session.shutdown.assert_called_once()

    def test_close_session_on_invalid_session_id(self):
        self.session_mgr.close_session("nonexistent_session")

    def test_clear_cache_on_last_session_disconnect(self):
        """Test that script cache is cleared on last session disconnect."""
        session_id_1 = self.connect_session()
        session_id_2 = self.connect_session()

        self.session_mgr.disconnect_session(session_id_1)
        self.session_mgr._script_cache.clear.assert_not_called()

        self.session_mgr.disconnect_session(session_id_2)
        self.session_mgr._script_cache.clear.assert_called_once()

    @patch("streamlit.runtime.app_session.AppSession.shutdown", new=MagicMock())
    def test_clear_cache_on_last_session_close(self):
        """Test that script cache is cleared on last session close."""
        session_id_1 = self.connect_session()
        session_id_2 = self.connect_session()

        self.session_mgr.close_session(session_id_1)
        self.session_mgr._script_cache.clear.assert_not_called()

        self.session_mgr.close_session(session_id_2)
        self.session_mgr._script_cache.clear.assert_called_once()

    def test_get_session_info_on_active_session(self):
        session_id = self.connect_session()
        session_info = self.session_mgr.get_session_info(session_id)

        assert session_info.session.id == session_id

    def test_get_session_info_on_inactive_session(self):
        session_id = self.connect_session()
        self.session_mgr.disconnect_session(session_id)

        # Sanity check.
        assert not self.session_mgr.is_active_session(session_id)

        session_info = self.session_mgr.get_session_info(session_id)
        assert session_info.session.id == session_id

    def test_get_session_info_on_invalid_session_id(self):
        assert self.session_mgr.get_session_info("nonexistent_session") is None

    def test_list_sessions(self):
        session_ids = []
        for _ in range(3):
            session_ids.append(self.connect_session())

        self.session_mgr.disconnect_session(session_ids[1])

        # Sanity check.
        assert self.session_mgr.is_active_session(session_ids[0])
        assert not self.session_mgr.is_active_session(session_ids[1])
        assert self.session_mgr.is_active_session(session_ids[2])

        assert {s.session.id for s in self.session_mgr.list_sessions()} == set(
            session_ids
        )


@patch(
    "streamlit.runtime.app_session.asyncio.get_running_loop",
    new=MagicMock(),
)
@patch("streamlit.runtime.app_session.LocalSourcesWatcher", new=MagicMock())
@patch("streamlit.runtime.app_session.ScriptRunner", new=MagicMock())
class WebsocketSessionManagerMetricsTests(unittest.TestCase):
    """Tests for session metrics collection in WebsocketSessionManager."""

    def setUp(self) -> None:
        self.session_mgr = WebsocketSessionManager(
            session_storage=MockSessionStorage(),
            uploaded_file_manager=MagicMock(),
            script_cache=MagicMock(),
            message_enqueued_callback=MagicMock(),
        )

    def connect_session(
        self,
        existing_session_id: str | None = None,
        session_id_override: str | None = None,
    ) -> str:
        return self.session_mgr.connect_session(
            client=MagicMock(),
            script_data=ScriptData("/fake/script_path.py", is_hello=False),
            user_info={},
            existing_session_id=existing_session_id,
            session_id_override=session_id_override,
        )

    def _get_stat_value(
        self,
        stats_dict: dict[str, list[Stat]],
        family_name: str,
        label_type: str | None = None,
    ) -> int:
        """Helper to extract a stat value from the stats dict."""
        if family_name not in stats_dict:
            raise ValueError(f"Family not found: {family_name}")
        for stat in stats_dict[family_name]:
            if label_type is None:
                # For GaugeStat or CounterStat without labels
                if isinstance(stat, (GaugeStat, CounterStat)) and not stat.labels:
                    return stat.value
            # For CounterStat with labels
            elif (
                isinstance(stat, CounterStat)
                and stat.labels
                and stat.labels.get("type") == label_type
            ):
                return stat.value
        raise ValueError(f"Stat not found: {family_name}, {label_type}")

    def test_initial_stats_are_zero(self) -> None:
        """Stats should all be zero initially."""
        stats = self.session_mgr.get_stats()

        assert self._get_stat_value(stats, "session_events", "connect") == 0
        assert self._get_stat_value(stats, "session_events", "reconnect") == 0
        assert self._get_stat_value(stats, "session_events", "disconnect") == 0
        assert self._get_stat_value(stats, "session_duration_seconds") == 0
        assert self._get_stat_value(stats, "active_sessions") == 0

    def test_new_connection_increments_counter(self) -> None:
        """Creating a new session should increment connection counter."""
        self.connect_session()
        stats = self.session_mgr.get_stats()

        assert self._get_stat_value(stats, "session_events", "connect") == 1
        assert self._get_stat_value(stats, "session_events", "reconnect") == 0
        assert self._get_stat_value(stats, "session_events", "disconnect") == 0
        assert self._get_stat_value(stats, "active_sessions") == 1

    def test_multiple_connections(self) -> None:
        """Multiple new sessions should increment connection counter."""
        self.connect_session()
        self.connect_session()
        self.connect_session()
        stats = self.session_mgr.get_stats()

        assert self._get_stat_value(stats, "session_events", "connect") == 3
        assert self._get_stat_value(stats, "active_sessions") == 3

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    def test_reconnection_increments_counter(self) -> None:
        """Reconnecting an existing session should increment reconnection counter."""
        session_id = self.connect_session()
        self.session_mgr.disconnect_session(session_id)
        self.connect_session(existing_session_id=session_id)
        stats = self.session_mgr.get_stats()

        assert self._get_stat_value(stats, "session_events", "connect") == 1
        assert self._get_stat_value(stats, "session_events", "reconnect") == 1
        assert self._get_stat_value(stats, "active_sessions") == 1

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.register_file_watchers",
        new=MagicMock(),
    )
    def test_still_active_reconnect_emits_disconnect_and_reconnect(self) -> None:
        """Reconnecting to a still-active session emits a disconnect + reconnect pair.

        When a new connection reuses an ``existing_session_id`` that is still active
        (the previous connection's cleanup has not run yet), the handoff disconnects
        the stale connection and reconnects the new client, so both a disconnect and
        a reconnect event are recorded while the session stays active.
        """
        session_id = self.connect_session()
        self.connect_session(existing_session_id=session_id)
        stats = self.session_mgr.get_stats()

        assert self._get_stat_value(stats, "session_events", "connect") == 1
        assert self._get_stat_value(stats, "session_events", "disconnect") == 1
        assert self._get_stat_value(stats, "session_events", "reconnect") == 1
        assert self._get_stat_value(stats, "active_sessions") == 1

    def test_disconnect_session_increments_disconnection(self) -> None:
        """Disconnecting a session should increment disconnection counter."""
        session_id = self.connect_session()
        self.session_mgr.disconnect_session(session_id)
        stats = self.session_mgr.get_stats()

        assert self._get_stat_value(stats, "session_events", "connect") == 1
        assert self._get_stat_value(stats, "session_events", "disconnect") == 1
        assert self._get_stat_value(stats, "active_sessions") == 0

    def test_disconnect_session_on_invalid_session_does_not_increment(self) -> None:
        """Disconnecting an invalid session should not increment disconnection counter."""
        self.session_mgr.disconnect_session("nonexistent_session")
        stats = self.session_mgr.get_stats()

        assert self._get_stat_value(stats, "session_events", "disconnect") == 0

    @patch("streamlit.runtime.app_session.AppSession.shutdown", new=MagicMock())
    def test_close_active_session_increments_disconnection(self) -> None:
        """Closing an active session should increment disconnection counter."""
        session_id = self.connect_session()
        self.session_mgr.close_session(session_id)
        stats = self.session_mgr.get_stats()

        assert self._get_stat_value(stats, "session_events", "connect") == 1
        assert self._get_stat_value(stats, "session_events", "disconnect") == 1
        assert self._get_stat_value(stats, "active_sessions") == 0

    @patch("streamlit.runtime.app_session.AppSession.shutdown", new=MagicMock())
    def test_close_stored_session_does_not_increment_disconnection(self) -> None:
        """Closing a session from storage should not increment disconnection counter.

        The disconnect was already counted when disconnect_session was called.
        """
        session_id = self.connect_session()
        # Disconnect moves session to storage and increments counter
        self.session_mgr.disconnect_session(session_id)
        stats_after_disconnect = self.session_mgr.get_stats()
        disconnect_count = self._get_stat_value(
            stats_after_disconnect, "session_events", "disconnect"
        )

        # Close the stored session - should not increment counter again
        self.session_mgr.close_session(session_id)
        stats_after_close = self.session_mgr.get_stats()

        assert (
            self._get_stat_value(stats_after_close, "session_events", "disconnect")
            == disconnect_count
        )

    def test_get_stats_returns_correct_format(self) -> None:
        """get_stats should return stats in the correct format."""
        self.connect_session()
        stats_dict = self.session_mgr.get_stats()

        assert len(stats_dict) == 3
        assert "session_events" in stats_dict
        assert "session_duration_seconds" in stats_dict
        assert "active_sessions" in stats_dict

        # Check session_events counters
        session_events = stats_dict["session_events"]
        assert len(session_events) == 3
        for stat in session_events:
            assert isinstance(stat, CounterStat)
            assert stat.family_name == "session_events"
            assert stat.type == "counter"
            assert stat.labels is not None
            assert "type" in stat.labels
            assert stat.to_metric_str().startswith("session_events_total")

        # Check session_duration_seconds counter
        session_duration = stats_dict["session_duration_seconds"]
        assert len(session_duration) == 1
        assert isinstance(session_duration[0], CounterStat)
        assert session_duration[0].family_name == "session_duration_seconds"
        assert session_duration[0].type == "counter"
        assert session_duration[0].unit == "seconds"
        assert session_duration[0].to_metric_str() == "session_duration_seconds_total 0"

        # Check active_sessions gauge
        active_sessions = stats_dict["active_sessions"]
        assert len(active_sessions) == 1
        assert isinstance(active_sessions[0], GaugeStat)
        assert active_sessions[0].family_name == "active_sessions"
        assert active_sessions[0].type == "gauge"

    @patch("streamlit.runtime.app_session.AppSession.shutdown", new=MagicMock())
    @patch("streamlit.runtime.websocket_session_manager.time.monotonic")
    def test_session_duration_accumulated_on_close(
        self, mock_monotonic: MagicMock
    ) -> None:
        """Session duration should be accumulated when a session is closed."""
        # Simulate 10 seconds of session time
        mock_monotonic.side_effect = [0.0, 10.0]

        session_id = self.connect_session()
        self.session_mgr.close_session(session_id)

        stats = self.session_mgr.get_stats()
        assert self._get_stat_value(stats, "session_duration_seconds") == 10

    @patch("streamlit.runtime.app_session.AppSession.shutdown", new=MagicMock())
    @patch("streamlit.runtime.websocket_session_manager.time.monotonic")
    def test_session_duration_accumulated_from_multiple_sessions(
        self, mock_monotonic: MagicMock
    ) -> None:
        """Session duration should accumulate across multiple closed sessions."""
        # Session 1 length: 10 seconds, Session 2 length: 20 seconds
        mock_monotonic.side_effect = [0.0, 10.0, 11.0, 31.0]

        session_id_1 = self.connect_session()
        self.session_mgr.close_session(session_id_1)
        session_id_2 = self.connect_session()
        self.session_mgr.close_session(session_id_2)

        stats = self.session_mgr.get_stats()
        assert self._get_stat_value(stats, "session_duration_seconds") == 30

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch("streamlit.runtime.websocket_session_manager.time.monotonic")
    def test_session_duration_accumulated_on_disconnect(
        self, mock_monotonic: MagicMock
    ) -> None:
        """Session duration should be accumulated when a session disconnects."""
        # Connect at 0, disconnect at 10
        mock_monotonic.side_effect = [0.0, 10.0]

        session_id = self.connect_session()
        self.session_mgr.disconnect_session(session_id)

        stats = self.session_mgr.get_stats()
        assert self._get_stat_value(stats, "session_duration_seconds") == 10

    @patch(
        "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
        new=MagicMock(),
    )
    @patch(
        "streamlit.runtime.app_session.AppSession.request_script_stop",
        new=MagicMock(),
    )
    @patch("streamlit.runtime.app_session.AppSession.shutdown", new=MagicMock())
    @patch("streamlit.runtime.websocket_session_manager.time.monotonic")
    def test_session_duration_not_double_counted_on_close_from_storage(
        self, mock_monotonic: MagicMock
    ) -> None:
        """Duration accumulated on disconnect should not be double-counted on close."""
        # Connect at 0, disconnect at 5, close at 15
        mock_monotonic.side_effect = [0.0, 5.0, 15.0]

        session_id = self.connect_session()
        self.session_mgr.disconnect_session(session_id)
        self.session_mgr.close_session(session_id)

        stats = self.session_mgr.get_stats()
        # Duration from connect (0) to disconnect (5) = 5 seconds
        # The time before the session was closed should not add more duration
        # since no reconnect happened in between.
        assert self._get_stat_value(stats, "session_duration_seconds") == 5

    @patch("streamlit.runtime.app_session.AppSession.shutdown", new=MagicMock())
    @patch("streamlit.runtime.websocket_session_manager.time.monotonic")
    def test_session_duration_with_reconnect(self, mock_monotonic: MagicMock) -> None:
        """Session duration should accumulate across disconnect and reconnect cycles."""
        # Connect at 0, disconnect at 5, reconnect at 6, close at 16
        mock_monotonic.side_effect = [0.0, 5.0, 6.0, 16.0]

        session_id = self.connect_session()
        self.session_mgr.disconnect_session(session_id)
        session_id = self.connect_session(session_id)
        self.session_mgr.close_session(session_id)

        stats = self.session_mgr.get_stats()
        # Duration from connect (0) to disconnect (5) = 5 seconds
        # Duration from reconnect (6) to close (16) = 10 seconds
        assert self._get_stat_value(stats, "session_duration_seconds") == 15


_USER_ATTRS = {"server.unsafeMetricsUserAttributes": ["email"]}


@patch(
    "streamlit.runtime.app_session.asyncio.get_running_loop",
    new=MagicMock(),
)
@patch("streamlit.runtime.app_session.LocalSourcesWatcher", new=MagicMock())
@patch("streamlit.runtime.app_session.ScriptRunner", new=MagicMock())
@patch("streamlit.runtime.app_session.AppSession.shutdown", new=MagicMock())
@patch(
    "streamlit.runtime.app_session.AppSession.disconnect_file_watchers",
    new=MagicMock(),
)
@patch("streamlit.runtime.app_session.AppSession.request_script_stop", new=MagicMock())
@patch(
    "streamlit.runtime.app_session.AppSession.register_file_watchers", new=MagicMock()
)
class WebsocketSessionManagerUserMetricsTests(unittest.TestCase):
    """Tests for per-user session-event metrics in WebsocketSessionManager."""

    def setUp(self) -> None:
        self.session_mgr = WebsocketSessionManager(
            session_storage=MockSessionStorage(),
            uploaded_file_manager=MagicMock(),
            script_cache=MagicMock(),
            message_enqueued_callback=MagicMock(),
        )

    def connect_session(
        self,
        user_info: dict[str, str | bool | None] | None = None,
        existing_session_id: str | None = None,
        session_id_override: str | None = None,
    ) -> str:
        return self.session_mgr.connect_session(
            client=MagicMock(),
            script_data=ScriptData("/fake/script_path.py", is_hello=False),
            user_info={} if user_info is None else user_info,
            existing_session_id=existing_session_id,
            session_id_override=session_id_override,
        )

    @staticmethod
    def _user_event_series(
        stats: dict[str, list[Stat]],
    ) -> dict[frozenset[tuple[str, str]], int]:
        """Map each user_session_events series to {frozenset(labels): value}."""
        series: dict[frozenset[tuple[str, str]], int] = {}
        for stat in stats.get("user_session_events", []):
            assert isinstance(stat, CounterStat)
            assert stat.labels is not None
            series[frozenset(stat.labels.items())] = stat.value
        return series

    def test_disabled_default_emits_no_user_family(self) -> None:
        """With the default empty option, no user_session_events family is emitted."""
        session_id = self.connect_session(user_info={"email": "alice@example.com"})
        self.session_mgr.disconnect_session(session_id)
        self.session_mgr.close_session(session_id)

        stats = self.session_mgr.get_stats()
        assert "user_session_events" not in stats
        # The default endpoint shape is unchanged (still the original 3 families).
        assert len(stats) == 3

    def test_enabled_records_connect(self) -> None:
        """A fresh connect records a connect event labeled with the user's email."""
        with patch_config_options(_USER_ATTRS):
            self.connect_session(user_info={"email": "alice@example.com"})
            stats = self.session_mgr.get_stats()

        series = self._user_event_series(stats)
        assert series == {
            frozenset({("email", "alice@example.com"), ("type", "connect")}): 1
        }

    def test_enabled_records_full_lifecycle(self) -> None:
        """connect -> disconnect -> reconnect -> close records each event type."""
        with patch_config_options(_USER_ATTRS):
            session_id = self.connect_session(user_info={"email": "alice@example.com"})
            self.session_mgr.disconnect_session(session_id)
            self.connect_session(
                user_info={"email": "alice@example.com"},
                existing_session_id=session_id,
            )
            self.session_mgr.close_session(session_id)
            stats = self.session_mgr.get_stats()

        series = self._user_event_series(stats)
        email = ("email", "alice@example.com")
        assert series[frozenset({email, ("type", "connect")})] == 1
        assert series[frozenset({email, ("type", "disconnect")})] == 1
        assert series[frozenset({email, ("type", "reconnect")})] == 1
        assert series[frozenset({email, ("type", "close")})] == 1

    def test_missing_attribute_becomes_empty_string(self) -> None:
        """A configured attribute absent from user_info yields an empty-string label."""
        with patch_config_options(_USER_ATTRS):
            self.connect_session(user_info={})
            stats = self.session_mgr.get_stats()

        series = self._user_event_series(stats)
        assert series == {frozenset({("email", ""), ("type", "connect")}): 1}

    def test_multiple_users_tracked_independently(self) -> None:
        """Distinct users produce distinct labeled series."""
        with patch_config_options(_USER_ATTRS):
            self.connect_session(user_info={"email": "alice@example.com"})
            self.connect_session(user_info={"email": "bob@example.com"})
            self.connect_session(user_info={"email": "alice@example.com"})
            stats = self.session_mgr.get_stats()

        series = self._user_event_series(stats)
        assert (
            series[frozenset({("email", "alice@example.com"), ("type", "connect")})]
            == 2
        )
        assert (
            series[frozenset({("email", "bob@example.com"), ("type", "connect")})] == 1
        )

    def test_reordered_config_attributes_share_series(self) -> None:
        """Same label set with config attrs reordered must not emit duplicate series."""
        user_info = {"email": "alice@example.com", "user_name": "alice"}
        with patch_config_options(
            {"server.unsafeMetricsUserAttributes": ["email", "user_name"]}
        ):
            self.connect_session(user_info=user_info)

        with patch_config_options(
            {"server.unsafeMetricsUserAttributes": ["user_name", "email"]}
        ):
            self.connect_session(user_info=user_info)
            stats = self.session_mgr.get_stats()

        series = self._user_event_series(stats)
        assert series == {
            frozenset(
                {
                    ("email", "alice@example.com"),
                    ("user_name", "alice"),
                    ("type", "connect"),
                }
            ): 2
        }

    def test_families_filter_returns_only_user_family(self) -> None:
        """Requesting only user_session_events returns just that family."""
        with patch_config_options(_USER_ATTRS):
            self.connect_session(user_info={"email": "alice@example.com"})
            stats = self.session_mgr.get_stats(family_names=["user_session_events"])

        assert set(stats.keys()) == {"user_session_events"}

    def test_active_close_records_close_not_disconnect(self) -> None:
        """Closing an active session (no prior disconnect) records close, not disconnect."""
        with patch_config_options(_USER_ATTRS):
            session_id = self.connect_session(user_info={"email": "alice@example.com"})
            self.session_mgr.close_session(session_id)
            stats = self.session_mgr.get_stats()

        series = self._user_event_series(stats)
        email = ("email", "alice@example.com")
        assert series[frozenset({email, ("type", "connect")})] == 1
        assert series[frozenset({email, ("type", "close")})] == 1
        assert frozenset({email, ("type", "disconnect")}) not in series

    def test_runtime_disable_stops_emission_but_pops_cache(self) -> None:
        """Disabling at runtime stops new events but the identity cache is still popped."""
        with patch_config_options(_USER_ATTRS):
            session_id = self.connect_session(user_info={"email": "alice@example.com"})
            assert session_id in self.session_mgr._session_user_labels

        # Now disabled (default empty option). Disconnect + close should not record
        # new per-user events, but must still pop the cached identity.
        self.session_mgr.disconnect_session(session_id)
        self.session_mgr.close_session(session_id)
        assert session_id not in self.session_mgr._session_user_labels

        with patch_config_options(_USER_ATTRS):
            stats = self.session_mgr.get_stats()
        series = self._user_event_series(stats)
        email = ("email", "alice@example.com")
        assert series.get(frozenset({email, ("type", "connect")})) == 1
        assert frozenset({email, ("type", "disconnect")}) not in series
        assert frozenset({email, ("type", "close")}) not in series

    @patch("streamlit.runtime.websocket_session_manager._LOGGER")
    def test_identity_mismatch_on_stored_reconnect_creates_new_session(
        self, mock_logger: MagicMock
    ) -> None:
        """A reconnect id whose identity differs from the stored session is ignored.

        Reconnects are bound to the identity that originally owned the session,
        so a different user presenting the id gets a fresh session (counted as a
        connect, not a reconnect) and the stored session is left untouched.
        """
        with patch_config_options(_USER_ATTRS):
            session_id = self.connect_session(user_info={"email": "alice@example.com"})
            self.session_mgr.disconnect_session(session_id)
            new_session_id = self.connect_session(
                user_info={"email": "bob@example.com"},
                existing_session_id=session_id,
            )
            stats = self.session_mgr.get_stats()

        # Bob did not reconnect to Alice's session; he got a brand-new one.
        assert new_session_id != session_id
        # The log names the mismatch, not a missing session.
        mock_logger.warning.assert_called_once()
        assert "user identity mismatch" in mock_logger.warning.call_args.args[0]
        mock_logger.info.assert_not_called()

        series = self._user_event_series(stats)
        alice = ("email", "alice@example.com")
        bob = ("email", "bob@example.com")
        # Bob's connection is a fresh connect, not a reconnect to Alice's session.
        assert series[frozenset({bob, ("type", "connect")})] == 1
        assert frozenset({bob, ("type", "reconnect")}) not in series
        # Alice's own lifecycle events are unaffected and never attributed to Bob.
        assert series[frozenset({alice, ("type", "connect")})] == 1
        assert series[frozenset({alice, ("type", "disconnect")})] == 1
        assert frozenset({bob, ("type", "disconnect")}) not in series

    def test_fail_open_on_malformed_user_info(self) -> None:
        """A user_info whose .get raises must not break the session lifecycle."""

        class BadUserInfo(dict):
            def get(self, *args: object, **kwargs: object) -> object:
                raise ValueError("boom")

        with patch_config_options(_USER_ATTRS):
            # connect_session must not raise despite the malformed user_info.
            session_id = self.connect_session(user_info=BadUserInfo())
            self.session_mgr.disconnect_session(session_id)
            self.session_mgr.close_session(session_id)

            # No event was recorded since label resolution failed.
            stats = self.session_mgr.get_stats()
        assert self._user_event_series(stats) == {}

    def test_disconnect_does_not_leak_identity_cache(self) -> None:
        """A disconnect without reconnect/close must drop the cached identity.

        Disconnected sessions can be silently evicted from storage without an
        explicit close, so retaining the identity past disconnect would leak.
        """
        with patch_config_options(_USER_ATTRS):
            session_id = self.connect_session(user_info={"email": "alice@example.com"})
            assert session_id in self.session_mgr._session_user_labels
            self.session_mgr.disconnect_session(session_id)
            # The identity cache is bounded: the entry is gone after disconnect.
            assert session_id not in self.session_mgr._session_user_labels

            # The disconnect was still attributed to the connect-time user.
            series = self._user_event_series(self.session_mgr.get_stats())
        email = ("email", "alice@example.com")
        assert series[frozenset({email, ("type", "disconnect")})] == 1


_ALICE = {"email": "alice@example.com"}


@pytest.fixture
def session_mgr() -> Iterator[WebsocketSessionManager]:
    """Return a WebsocketSessionManager whose sessions run no scripts or file
    watchers.
    """
    with (
        patch("streamlit.runtime.app_session.asyncio.get_running_loop"),
        patch("streamlit.runtime.app_session.LocalSourcesWatcher"),
        patch("streamlit.runtime.app_session.ScriptRunner"),
        patch.object(AppSession, "request_script_stop"),
        patch.object(AppSession, "disconnect_file_watchers"),
        patch.object(AppSession, "register_file_watchers"),
    ):
        yield WebsocketSessionManager(
            session_storage=MockSessionStorage(),
            uploaded_file_manager=MagicMock(),
            script_cache=MagicMock(),
            message_enqueued_callback=MagicMock(),
        )


def _connect(
    session_mgr: WebsocketSessionManager, *, existing_session_id: str | None = None
) -> str:
    return session_mgr.connect_session(
        client=MagicMock(),
        script_data=ScriptData("/fake/script_path.py", is_hello=False),
        user_info=_ALICE,
        existing_session_id=existing_session_id,
    )


@pytest.mark.parametrize("disconnected", [False, True], ids=["active", "stored"])
def test_logout_during_reconnect_starts_a_new_session(
    session_mgr: WebsocketSessionManager, disconnected: bool
) -> None:
    """A logout that lands just after connect_session's first logged-out check
    still gives the same user a new session, and leaves the original session
    where it was without stopping it.
    """
    session_id = _connect(session_mgr)
    if disconnected:
        session_mgr.disconnect_session(session_id)
    original_info = session_mgr.get_session_info(session_id)
    assert original_info is not None
    # Instance mock: the fixture patches AppSession.request_script_stop for
    # every session, so a class-level mock would also see the new session.
    request_script_stop = MagicMock()
    original_info.session.request_script_stop = request_script_stop

    resume_forbidden = session_mgr._session_resume_forbidden

    def logout_after_check(checked_session_id: str) -> bool:
        forbidden = resume_forbidden(checked_session_id)
        session_mgr.mark_session_nonresumable(checked_session_id)
        return forbidden

    with (
        patch.object(
            session_mgr, "_session_resume_forbidden", side_effect=logout_after_check
        ),
        patch("streamlit.runtime.websocket_session_manager._LOGGER.warning") as warning,
    ):
        new_session_id = _connect(session_mgr, existing_session_id=session_id)

    assert new_session_id != session_id
    assert session_mgr.get_session_info(session_id) is original_info
    assert session_mgr.is_active_session(session_id) == (not disconnected)
    assert session_mgr._reconnect_count == 0
    request_script_stop.assert_not_called()
    warning.assert_called_once_with(
        "Ignoring reconnect to logged-out session id %s. "
        "Connecting to a new session instead.",
        session_id,
    )


@pytest.mark.parametrize(
    ("end_session", "event_type"),
    [("disconnect_session", "disconnect"), ("close_session", "close")],
)
def test_per_user_event_failure_on_session_end_is_logged_and_swallowed(
    session_mgr: WebsocketSessionManager, end_session: str, event_type: str
) -> None:
    """A failure recording a per-user disconnect or close event is logged, and
    the session still ends with its other stats and identity cache updated.
    """
    broken_counts = MagicMock()
    broken_counts.__getitem__.side_effect = RuntimeError("telemetry broke")

    with patch_config_options(_USER_ATTRS):
        session_id = _connect(session_mgr)
        with (
            patch.object(session_mgr, "_user_event_counts", broken_counts),
            patch("streamlit.runtime.websocket_session_manager._LOGGER.debug") as debug,
        ):
            getattr(session_mgr, end_session)(session_id)

    assert not session_mgr.is_active_session(session_id)
    assert session_mgr._disconnect_count == 1
    assert session_id not in session_mgr._session_user_labels
    debug.assert_any_call(
        "Failed to record per-user %s event", event_type, exc_info=True
    )


def test_session_info_to_active_raises_without_client() -> None:
    """``SessionInfo.to_active`` raises ``RuntimeError`` when ``client`` is ``None``."""
    info = SessionInfo(client=None, session=MagicMock(spec=AppSession))

    with pytest.raises(RuntimeError, match="no client cannot be active"):
        info.to_active()


def test_session_manager_num_sessions_counts_all_tracked_sessions(
    session_mgr: WebsocketSessionManager,
) -> None:
    """``SessionManager.num_sessions`` reflects active and disconnected sessions."""
    assert session_mgr.num_sessions() == 0

    first = _connect(session_mgr)
    second = _connect(session_mgr)
    try:
        session_mgr.disconnect_session(first)

        assert session_mgr.num_sessions() == 2
        session_mgr.close_session(second)
        assert session_mgr.num_sessions() == 1
    finally:
        session_mgr.close_session(first)
        session_mgr.close_session(second)
