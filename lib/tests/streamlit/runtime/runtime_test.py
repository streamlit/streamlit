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
import os
import shutil
import tempfile
import threading
import unittest
from typing import TYPE_CHECKING, Any
from unittest.mock import ANY, MagicMock, call, patch

import pytest
from parameterized import parameterized

from streamlit.components.lib.local_component_registry import LocalComponentRegistry
from streamlit.components.v2.component_manager import BidiComponentManager
from streamlit.components.v2.component_registry import (
    BidiComponentDefinition,
)
from streamlit.runtime import (
    Runtime,
    RuntimeConfig,
    RuntimeState,
    SessionClient,
    SessionClientDisconnectedError,
)
from streamlit.runtime.caching.storage.dummy_cache_storage import (
    MemoryCacheStorageManager,
)
from streamlit.runtime.caching.storage.local_disk_cache_storage import (
    LocalDiskCacheStorageManager,
)
from streamlit.runtime.forward_msg_cache import populate_hash_if_needed
from streamlit.runtime.memory_media_file_storage import MemoryMediaFileStorage
from streamlit.runtime.memory_session_storage import MemorySessionStorage
from streamlit.runtime.memory_uploaded_file_manager import MemoryUploadedFileManager
from streamlit.runtime.runtime import AsyncObjects, RuntimeStoppedError
from streamlit.runtime.scriptrunner import ScriptRunnerEvent
from streamlit.runtime.session_manager import ActiveSessionInfo
from streamlit.runtime.websocket_session_manager import WebsocketSessionManager
from streamlit.watcher import event_based_path_watcher
from tests.streamlit.message_mocks import (
    create_dataframe_msg,
)
from tests.streamlit.runtime.runtime_test_case import RuntimeTestCase

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg


class MockSessionClient(SessionClient):
    """A SessionClient that captures all its ForwardMsgs into a list."""

    def __init__(self):
        self.forward_msgs: list[ForwardMsg] = []

    def write_forward_msg(self, msg: ForwardMsg) -> None:
        self.forward_msgs.append(msg)


class RuntimeConfigTests(unittest.TestCase):
    def test_runtime_config_defaults(self):
        config = RuntimeConfig(
            "/my/script.py",
            MemoryMediaFileStorage("/mock/media"),
            MemoryUploadedFileManager("/mock/upload"),
        )

        assert isinstance(config.cache_storage_manager, LocalDiskCacheStorageManager)
        assert config.session_manager_class is WebsocketSessionManager
        assert isinstance(config.session_storage, MemorySessionStorage)


class RuntimeSingletonTest(unittest.TestCase):
    def tearDown(self) -> None:
        Runtime._instance = None

    def test_runtime_constructor_sets_instance(self):
        """Creating a Runtime instance sets Runtime.instance"""
        assert Runtime._instance is None
        _ = Runtime(MagicMock())
        assert Runtime._instance is not None

    def test_multiple_runtime_error(self):
        """Creating multiple Runtimes raises an error."""
        Runtime(MagicMock())
        with pytest.raises(RuntimeError):
            Runtime(MagicMock())

    def test_instance_class_method(self):
        """Runtime.instance() returns our singleton instance."""
        with pytest.raises(RuntimeError):
            # No Runtime: error
            Runtime.instance()

        # Runtime instantiated: no error
        _ = Runtime(MagicMock())
        Runtime.instance()

    def test_exists(self):
        """Runtime.exists() returns True iff the Runtime singleton exists."""
        assert not Runtime.exists()
        _ = Runtime(MagicMock())
        assert Runtime.exists()

    def test_cache_storage_manager_property_exposes_config_value(self):
        """Runtime.cache_storage_manager returns the manager from RuntimeConfig.

        We construct a RuntimeConfig with a sentinel ``MemoryCacheStorageManager``
        and verify the property returns the same instance.
        """

        sentinel_manager = MemoryCacheStorageManager()
        config = RuntimeConfig(
            "/my/script.py",
            MemoryMediaFileStorage("/mock/media"),
            MemoryUploadedFileManager("/mock/upload"),
            cache_storage_manager=sentinel_manager,
        )
        runtime = Runtime(config)

        assert runtime.cache_storage_manager is sentinel_manager


class RuntimeTest(RuntimeTestCase):
    async def test_start_stop(self):
        """starting and stopping the Runtime should work as expected."""
        assert self.runtime.state == RuntimeState.INITIAL

        await self.runtime.start()
        assert self.runtime.state == RuntimeState.NO_SESSIONS_CONNECTED

        self.runtime.stop()
        await asyncio.sleep(0)  # Wait 1 tick for the stop to be acknowledged
        assert self.runtime.state == RuntimeState.STOPPING

        await self.runtime.stopped
        assert self.runtime.state == RuntimeState.STOPPED

    async def test_uptime_seconds_is_none_until_start_then_counts_whole_seconds(self):
        """Uptime is unknown until the Runtime starts, then counts whole seconds."""
        assert self.runtime.uptime_seconds is None

        await self.runtime.start()
        assert self.runtime.uptime_seconds is not None

        self.runtime._started_at = 100.0
        with patch("streamlit.runtime.runtime.time.monotonic", return_value=161.9):
            assert self.runtime.uptime_seconds == 61

    async def test_connect_session(self):
        """We can create and remove a single session."""
        await self.runtime.start()

        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info=MagicMock()
        )
        assert self.runtime.state == RuntimeState.ONE_OR_MORE_SESSIONS_CONNECTED

        self.runtime.disconnect_session(session_id)
        assert self.runtime.state == RuntimeState.NO_SESSIONS_CONNECTED

    async def test_connect_session_error_if_both_session_id_args(self):
        """Test that setting both existing_session_id and session_id_override is an error."""
        await self.runtime.start()

        with pytest.raises(
            RuntimeError,
            match=r"Only one of existing_session_id and session_id_override should be set. This should never happen.",
        ):
            self.runtime.connect_session(
                client=MockSessionClient(),
                user_info=MagicMock(),
                existing_session_id="existing_session_id",
                session_id_override="session_id_override",
            )

    async def test_connect_session_existing_session_id_plumbing(self):
        """The existing_session_id parameter is plumbed to _session_mgr.connect_session."""
        await self.runtime.start()

        with patch.object(
            self.runtime._session_mgr, "connect_session", new=MagicMock()
        ) as patched_connect_session:
            client = MockSessionClient()
            user_info = MagicMock()
            existing_session_id = "some_session_id"

            self.runtime.connect_session(
                client=client,
                user_info=user_info,
                existing_session_id=existing_session_id,
            )

            patched_connect_session.assert_called_with(
                client=client,
                script_data=ANY,
                user_info=user_info,
                existing_session_id=existing_session_id,
                session_id_override=None,
            )

    async def test_connect_session_session_id_override_plumbing(self):
        """The session_id_override parameter is plumbed to _session_mgr.connect_session."""
        await self.runtime.start()

        with patch.object(
            self.runtime._session_mgr, "connect_session", new=MagicMock()
        ) as patched_connect_session:
            client = MockSessionClient()
            user_info = MagicMock()
            session_id_override = "some_session_id"

            self.runtime.connect_session(
                client=client,
                user_info=user_info,
                session_id_override=session_id_override,
            )

            patched_connect_session.assert_called_with(
                client=client,
                script_data=ANY,
                user_info=user_info,
                existing_session_id=None,
                session_id_override=session_id_override,
            )

    @patch("streamlit.runtime.runtime._LOGGER")
    async def test_create_session_alias(self, patched_logger):
        """Test that create_session defers to connect_session and logs a warning."""
        await self.runtime.start()

        client = MockSessionClient()
        user_info = MagicMock()

        with patch.object(
            self.runtime, "connect_session", new=MagicMock()
        ) as patched_connect_session:
            self.runtime.create_session(client=client, user_info=user_info)

            patched_connect_session.assert_called_with(
                client=client,
                user_info=user_info,
                existing_session_id=None,
                session_id_override=None,
            )
            patched_logger.warning.assert_called_with(
                "create_session is deprecated! Use connect_session instead."
            )

    async def test_disconnect_session_disconnects_appsession(self):
        """Closing a session should disconnect its associated AppSession."""
        await self.runtime.start()

        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info=MagicMock()
        )

        with (
            patch.object(
                self.runtime._session_mgr, "disconnect_session", new=MagicMock()
            ) as patched_disconnect_session,
            patch.object(
                self.runtime, "_on_session_disconnected", new=MagicMock()
            ) as patched_on_session_disconnected,
        ):
            self.runtime.disconnect_session(session_id)
            patched_disconnect_session.assert_called_once_with(session_id)
            patched_on_session_disconnected.assert_called_once()

    async def test_disconnect_session_with_matching_client_disconnects(self):
        """Passing the session's current client should still disconnect it."""
        await self.runtime.start()

        client = MockSessionClient()
        session_id = self.runtime.connect_session(client=client, user_info=MagicMock())

        with patch.object(
            self.runtime._session_mgr, "disconnect_session", new=MagicMock()
        ) as patched_disconnect_session:
            self.runtime.disconnect_session(session_id, client=client)
            patched_disconnect_session.assert_called_once_with(session_id)

    async def test_disconnect_session_with_stale_client_is_noop(self):
        """A stale websocket should not disconnect a session after reconnect."""
        await self.runtime.start()

        old_client = MockSessionClient()
        session_id = self.runtime.connect_session(
            client=old_client, user_info=MagicMock()
        )
        session_info = self.runtime._session_mgr.get_active_session_info(session_id)
        assert session_info is not None
        session_info.client = MockSessionClient()

        with patch.object(
            self.runtime._session_mgr, "disconnect_session", new=MagicMock()
        ) as patched_disconnect_session:
            self.runtime.disconnect_session(session_id, client=old_client)
            patched_disconnect_session.assert_not_called()

        assert self.runtime.is_active_session(session_id)

    async def test_close_session_closes_appsession(self):
        await self.runtime.start()

        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info=MagicMock()
        )

        with (
            patch.object(
                self.runtime._session_mgr, "close_session", new=MagicMock()
            ) as patched_close_session,
            patch.object(
                self.runtime, "_on_session_disconnected", new=MagicMock()
            ) as patched_on_session_disconnected,
        ):
            self.runtime.close_session(session_id)
            patched_close_session.assert_called_once_with(session_id)
            patched_on_session_disconnected.assert_called_once()

    async def test_multiple_sessions(self):
        """Multiple sessions can be connected."""
        await self.runtime.start()

        session_ids = []
        for _ in range(3):
            session_id = self.runtime.connect_session(
                client=MockSessionClient(),
                user_info=MagicMock(),
            )

            assert self.runtime.state == RuntimeState.ONE_OR_MORE_SESSIONS_CONNECTED
            session_ids.append(session_id)

        for i in range(len(session_ids)):
            self.runtime.disconnect_session(session_ids[i])
            expected_state = (
                RuntimeState.NO_SESSIONS_CONNECTED
                if i == len(session_ids) - 1
                else RuntimeState.ONE_OR_MORE_SESSIONS_CONNECTED
            )
            assert expected_state == self.runtime.state

        assert self.runtime.state == RuntimeState.NO_SESSIONS_CONNECTED

    async def test_disconnect_invalid_session(self):
        """Disconnecting a session that doesn't exist is a no-op: no error raised."""
        await self.runtime.start()

        # Close a session that never existed
        self.runtime.disconnect_session("no_such_session")

        # Close a valid session twice
        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info=MagicMock()
        )
        self.runtime.disconnect_session(session_id)
        self.runtime.disconnect_session(session_id)

    async def test_close_invalid_session(self):
        """Closing a session that doesn't exist is a no-op: no error raised."""
        await self.runtime.start()

        # Close a session that never existed
        self.runtime.close_session("no_such_session")

        # Close a valid session twice
        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info=MagicMock()
        )
        self.runtime.close_session(session_id)
        self.runtime.close_session(session_id)

    async def test_is_active_session(self):
        """`is_active_session` should work as expected."""
        await self.runtime.start()
        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info=MagicMock()
        )
        assert self.runtime.is_active_session(session_id)
        assert not self.runtime.is_active_session("not_a_session_id")

        self.runtime.disconnect_session(session_id)
        assert not self.runtime.is_active_session(session_id)

    async def test_closes_app_sessions_on_stop(self):
        """When the Runtime stops, it should close all AppSessions."""
        await self.runtime.start()

        # Create a few sessions
        app_sessions = []
        for _ in range(3):
            session_id = self.runtime.connect_session(MockSessionClient(), MagicMock())
            session_info = self.runtime._session_mgr.get_active_session_info(session_id)
            assert session_info is not None
            app_session = session_info.session
            app_sessions.append(app_session)

        with patch.object(
            self.runtime._session_mgr, "close_session"
        ) as patched_close_session:
            # Stop the Runtime
            self.runtime.stop()
            await self.runtime.stopped

            assert self.runtime.state == RuntimeState.STOPPED

            # All sessions should be shut down via self._session_mgr.close_session
            patched_close_session.assert_has_calls(call(s.id) for s in app_sessions)

    @patch("streamlit.runtime.app_session.AppSession.handle_backmsg", new=MagicMock())
    async def test_handle_backmsg(self):
        """BackMsgs should be delivered to the appropriate AppSession."""
        await self.runtime.start()
        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info=MagicMock()
        )

        back_msg = MagicMock()
        self.runtime.handle_backmsg(session_id, back_msg)

        session_info = self.runtime._session_mgr.get_active_session_info(session_id)
        assert session_info is not None
        app_session = session_info.session
        app_session.handle_backmsg.assert_called_once_with(back_msg)

    @patch("streamlit.runtime.app_session.AppSession.handle_backmsg", new=MagicMock())
    async def test_handle_backmsg_with_matching_client_is_delivered(self):
        """A BackMsg from the session's current client should still be delivered."""
        await self.runtime.start()

        client = MockSessionClient()
        session_id = self.runtime.connect_session(client=client, user_info=MagicMock())

        back_msg = MagicMock()
        self.runtime.handle_backmsg(session_id, back_msg, client=client)

        session_info = self.runtime._session_mgr.get_active_session_info(session_id)
        assert session_info is not None
        session_info.session.handle_backmsg.assert_called_once_with(back_msg)

    async def test_handle_backmsg_with_stale_client_is_noop(self):
        """A stale websocket should not deliver BackMsgs after reconnect."""
        await self.runtime.start()

        old_client = MockSessionClient()
        session_id = self.runtime.connect_session(
            client=old_client, user_info=MagicMock()
        )
        session_info = self.runtime._session_mgr.get_active_session_info(session_id)
        assert session_info is not None
        session_info.client = MockSessionClient()

        with patch(
            "streamlit.runtime.app_session.AppSession.handle_backmsg"
        ) as patched_handle_backmsg:
            self.runtime.handle_backmsg(session_id, MagicMock(), client=old_client)
            patched_handle_backmsg.assert_not_called()

    async def test_handle_backmsg_invalid_session(self):
        """A BackMsg for an invalid session should get dropped without an error."""
        await self.runtime.start()
        self.runtime.handle_backmsg("not_a_session_id", MagicMock())

    @patch(
        "streamlit.runtime.app_session.AppSession.handle_backmsg_exception",
        new=MagicMock(),
    )
    async def test_handle_backmsg_deserialization_exception(self):
        """BackMsg deserialization Exceptions should be delivered to the
        appropriate AppSession.
        """
        await self.runtime.start()
        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info=MagicMock()
        )

        exception = MagicMock()
        self.runtime.handle_backmsg_deserialization_exception(session_id, exception)

        session_info = self.runtime._session_mgr.get_active_session_info(session_id)
        assert session_info is not None
        app_session = session_info.session
        app_session.handle_backmsg_exception.assert_called_once_with(exception)

    async def test_handle_backmsg_exception_with_stale_client_is_noop(self):
        """A stale websocket should not deliver BackMsg exceptions after reconnect."""
        await self.runtime.start()

        old_client = MockSessionClient()
        session_id = self.runtime.connect_session(
            client=old_client, user_info=MagicMock()
        )
        session_info = self.runtime._session_mgr.get_active_session_info(session_id)
        assert session_info is not None
        session_info.client = MockSessionClient()

        with patch(
            "streamlit.runtime.app_session.AppSession.handle_backmsg_exception"
        ) as patched_handle_backmsg_exception:
            self.runtime.handle_backmsg_deserialization_exception(
                session_id, MagicMock(), client=old_client
            )
            patched_handle_backmsg_exception.assert_not_called()

    async def test_handle_backmsg_exception_invalid_session(self):
        """A BackMsg exception for an invalid session should get dropped without an
        error."""
        await self.runtime.start()
        self.runtime.handle_backmsg_deserialization_exception(
            "not_a_session_id", MagicMock()
        )

    async def test_connect_session_after_stop(self):
        """After Runtime.stop is called, `connect_session` is an error."""
        await self.runtime.start()
        self.runtime.stop()
        await self.tick_runtime_loop()

        with pytest.raises(RuntimeStoppedError):
            self.runtime.connect_session(MagicMock(), MagicMock())

    async def test_handle_backmsg_after_stop(self):
        """After Runtime.stop is called, `handle_backmsg` is an error."""
        await self.runtime.start()
        self.runtime.stop()
        await self.tick_runtime_loop()

        with pytest.raises(RuntimeStoppedError):
            self.runtime.handle_backmsg("not_a_session_id", MagicMock())

    async def test_handle_backmsg_deserialization_exception_after_stop(self):
        """After Runtime.stop is called, BackMsg exception handling is an error."""
        await self.runtime.start()
        self.runtime.stop()
        await self.tick_runtime_loop()

        with pytest.raises(RuntimeStoppedError):
            self.runtime.handle_backmsg_deserialization_exception(
                "not_a_session_id", MagicMock()
            )

    async def test_is_ready_for_browser_connection_when_unavailable(self):
        """The runtime is unavailable for browser connections before start."""
        ready, message = await self.runtime.is_ready_for_browser_connection
        assert ready is False
        assert message == "unavailable"

    async def test_handle_session_client_disconnected(self):
        """Runtime should gracefully handle `SessionClient.write_forward_msg`
        raising a `SessionClientDisconnectedError`.
        """
        await self.runtime.start()

        client = MagicMock(spec=SessionClient)
        session_id = self.runtime.connect_session(client, MagicMock())

        # Send the client a message. All should be well.
        self.enqueue_forward_msg(session_id, create_dataframe_msg([1, 2, 3]))
        await self.tick_runtime_loop()

        client.write_forward_msg.assert_called_once()
        assert self.runtime.is_active_session(session_id)

        # Send another message - but this time the client will raise an error.
        raise_disconnected_error = MagicMock(side_effect=SessionClientDisconnectedError)
        client.write_forward_msg = raise_disconnected_error
        self.enqueue_forward_msg(session_id, create_dataframe_msg([1, 2, 3]))
        await self.tick_runtime_loop()

        # Assert that our error was raised, and that our session was disconnected.
        raise_disconnected_error.assert_called_once()
        assert not self.runtime.is_active_session(session_id)

    async def test_flush_loop_stale_client_error_keeps_reconnected_session(self):
        """A stale client error during the flush loop must not disconnect a
        session that has been reconnected to a new client.

        Regression test for a reconnect-while-flushing race: the outbound flush
        loop can still hold the pre-reconnect ``ActiveSessionInfo`` (old client)
        when a reconnect swaps in a new client for the same session id. A
        ``SessionClientDisconnectedError`` from the old client must be routed
        through the client-aware disconnect guard so the freshly reconnected
        session is preserved.
        """
        await self.runtime.start()

        old_client = MockSessionClient()
        session_id = self.runtime.connect_session(
            client=old_client, user_info=MagicMock()
        )

        session_info = self.runtime._session_mgr.get_active_session_info(session_id)
        assert session_info is not None
        session = session_info.session

        # The flush loop still holds the pre-reconnect session info (old client),
        # while the session manager has swapped in a new client for the same id
        # (as a reconnect would do after the disconnect+restore handoff).
        new_client = MockSessionClient()
        session_info.client = new_client
        stale_session_info = ActiveSessionInfo(old_client, session)

        raise_disconnected_error = MagicMock(side_effect=SessionClientDisconnectedError)
        old_client.write_forward_msg = raise_disconnected_error

        with patch.object(
            self.runtime._session_mgr,
            "list_active_sessions",
            return_value=[stale_session_info],
        ):
            self.enqueue_forward_msg(session_id, create_dataframe_msg([1, 2, 3]))
            await self.tick_runtime_loop()

        # The stale client raised, but the reconnected session stays active and
        # remains bound to the new client instead of being torn down.
        raise_disconnected_error.assert_called_once()
        assert self.runtime.is_active_session(session_id)
        reconnected_info = self.runtime._session_mgr.get_active_session_info(session_id)
        assert reconnected_info is not None
        assert reconnected_info.client is new_client

    async def test_stable_number_of_async_tasks(self):
        """Test that the number of async tasks remains stable.

        This is a regression test for a memory leak issue where the number of
        tasks would grow with every loop.
        """
        await self.runtime.start()

        client = MockSessionClient()
        session_id = self.runtime.connect_session(client=client, user_info=MagicMock())

        for _ in range(100):
            self.enqueue_forward_msg(session_id, create_dataframe_msg([1, 2, 3]))
            await self.tick_runtime_loop()

        # It is expected that there are a couple of tasks, but not one per loop:
        assert len(asyncio.all_tasks()) < 10

    async def test_forwardmsg_hashing(self):
        """Test that outgoing ForwardMsgs contain hashes."""
        await self.runtime.start()

        client = MockSessionClient()
        session_id = self.runtime.connect_session(client=client, user_info=MagicMock())

        # Create a message and ensure its hash is unset; we're testing
        # that _send_message adds the hash before it goes out.
        msg = create_dataframe_msg([1, 2, 3])
        msg.ClearField("hash")
        self.enqueue_forward_msg(session_id, msg)
        await self.tick_runtime_loop()

        received = client.forward_msgs.pop()
        populate_hash_if_needed(msg)
        assert msg.hash == received.hash

    async def test_wait_until_settled_returns_after_client_received_trailing_messages(
        self,
    ) -> None:
        """The settle signal fires only once the Runtime loop has sent every
        message enqueued before the runner's SHUTDOWN.
        """
        await self.runtime.start()
        client = MockSessionClient()
        session_id = self.runtime.connect_session(client=client, user_info=MagicMock())
        session = self.runtime.get_app_session(session_id)
        assert session is not None
        session.track_settling()

        runner = MagicMock()
        with patch("streamlit.runtime.app_session.ScriptRunner", return_value=runner):
            session.request_rerun(None)

        async def received_when_settled() -> list[ForwardMsg]:
            await session.wait_until_settled()
            return list(client.forward_msgs)

        waiter = asyncio.create_task(received_when_settled())
        # More than one message, so a settle on the flush that hands them out
        # would wake the waiter while the loop is still sending them.
        trailing_msgs = [create_dataframe_msg([1, 2, 3], id=i) for i in range(3)]
        for msg in trailing_msgs:
            session._on_scriptrunner_event(
                runner, ScriptRunnerEvent.ENQUEUE_FORWARD_MSG, forward_msg=msg
            )
        session._on_scriptrunner_event(runner, ScriptRunnerEvent.SHUTDOWN)

        assert await asyncio.wait_for(waiter, timeout=5) == trailing_msgs

    async def test_wait_until_settled_returns_when_nothing_is_left_to_send(
        self,
    ) -> None:
        """A run chain whose messages were all sent before its SHUTDOWN still
        settles, through the flush cycle the SHUTDOWN requests.
        """
        await self.runtime.start()
        client = MockSessionClient()
        session_id = self.runtime.connect_session(client=client, user_info=MagicMock())
        session = self.runtime.get_app_session(session_id)
        assert session is not None
        session.track_settling()

        runner = MagicMock()
        with patch("streamlit.runtime.app_session.ScriptRunner", return_value=runner):
            session.request_rerun(None)
        session._on_scriptrunner_event(
            runner,
            ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,
            forward_msg=create_dataframe_msg([1, 2, 3]),
        )
        await self.tick_runtime_loop()
        assert len(client.forward_msgs) == 1

        session._on_scriptrunner_event(runner, ScriptRunnerEvent.SHUTDOWN)

        await asyncio.wait_for(session.wait_until_settled(), timeout=5)

    async def test_get_async_objs(self):
        """Runtime._get_async_objs() will raise an error if called before the
        Runtime is started, and will return the Runtime's AsyncObjects instance otherwise.
        """
        with pytest.raises(RuntimeError):
            # Runtime hasn't started yet: error!
            _ = self.runtime._get_async_objs()

        # Runtime has started: no error
        await self.runtime.start()
        assert isinstance(self.runtime._get_async_objs(), AsyncObjects)

    @pytest.mark.skipif(os.name == "nt", reason="Non-Windows test")
    async def test_stop_works_with_no_sessions_non_windows(self):
        """Test that Runtime.stop() continues to work on non-Windows platforms.

        This ensures our Windows fix doesn't break behavior on other platforms.
        """
        await self.runtime.start()

        # Ensure we're in NO_SESSIONS_CONNECTED state
        assert self.runtime.state == RuntimeState.NO_SESSIONS_CONNECTED

        # Call stop()
        self.runtime.stop()

        # Should stop promptly on non-Windows platforms
        await asyncio.wait_for(self.runtime.stopped, timeout=1.0)
        assert self.runtime.state == RuntimeState.STOPPED

    async def test_stats_mgr_property_exposes_stats_manager(self):
        """Runtime.stats_mgr exposes a StatsManager populated with the default
        providers (data cache, resource cache, session state).
        """
        from streamlit.runtime.stats import StatsManager

        stats_mgr = self.runtime.stats_mgr

        assert isinstance(stats_mgr, StatsManager)
        # Verify that the default registration includes providers for at least
        # one metric family. This checks internal state since StatsManager
        # doesn't expose a public API for querying registered providers.
        assert bool(stats_mgr._providers_by_family)

    async def test_get_client_returns_session_client_for_known_session(self):
        """get_client returns the SessionClient associated with the session_id."""
        await self.runtime.start()
        client = MockSessionClient()
        session_id = self.runtime.connect_session(client=client, user_info=MagicMock())

        assert self.runtime.get_client(session_id) is client

    async def test_get_client_returns_none_for_unknown_session(self):
        """get_client returns None when no session matches session_id."""
        await self.runtime.start()
        assert self.runtime.get_client("not_a_session_id") is None

    async def test_get_app_session_returns_active_sessions_only(self) -> None:
        """get_app_session returns the session while it is active, else None."""
        await self.runtime.start()
        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info=MagicMock()
        )
        session_info = self.runtime._session_mgr.get_session_info(session_id)
        assert session_info is not None

        assert self.runtime.get_app_session(session_id) is session_info.session
        assert self.runtime.get_app_session("not_a_session_id") is None

        self.runtime.close_session(session_id)
        assert self.runtime.get_app_session(session_id) is None

    async def test_clear_user_info_for_session_calls_session(self):
        """clear_user_info_for_session calls clear_user_info on the AppSession."""
        await self.runtime.start()
        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info={"email": "u@example.com"}
        )
        session_info = self.runtime._session_mgr.get_session_info(session_id)
        assert session_info is not None

        with patch.object(
            session_info.session, "clear_user_info", new=MagicMock()
        ) as patched_clear_user_info:
            self.runtime.clear_user_info_for_session(session_id)
            patched_clear_user_info.assert_called_once_with()

    async def test_clear_user_info_for_session_unknown_session_is_noop(self):
        """clear_user_info_for_session is a no-op when the session is unknown."""
        await self.runtime.start()
        # Should not raise.
        self.runtime.clear_user_info_for_session("not_a_session_id")

    async def test_clear_user_info_for_active_session_stays_connected(self) -> None:
        """An active session stays connected after its user info is cleared."""
        await self.runtime.start()
        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info={"email": "alice@example.com"}
        )

        self.runtime.clear_user_info_for_session(session_id)

        assert self.runtime.is_active_session(session_id)
        session_info = self.runtime._session_mgr.get_session_info(session_id)
        assert session_info is not None
        assert session_info.session.is_resumable() is False
        assert session_info.session._user_info == {}

    async def test_start_keeps_sessions_connected_before_loop_starts(self) -> None:
        """Starting the loop does not reset a state that already has sessions.

        Sessions cannot connect before ``start``, so this state is set directly
        to exercise the loop's defensive start-state handling.
        """
        self.runtime._set_state(RuntimeState.ONE_OR_MORE_SESSIONS_CONNECTED)

        await asyncio.wait_for(self.runtime.start(), timeout=5)

        assert self.runtime.state == RuntimeState.ONE_OR_MORE_SESSIONS_CONNECTED

    async def test_loop_shuts_down_on_unexpected_state(self) -> None:
        """The loop exits and closes sessions when it wakes in a non-running state."""
        await self.runtime.start()
        session_id = self.runtime.connect_session(
            client=MockSessionClient(), user_info=MagicMock()
        )
        await self.tick_runtime_loop()

        # Wake the loop without setting must_stop, so only the state check can
        # end it.
        self.runtime._set_state(RuntimeState.STOPPING)
        self.runtime._get_async_objs().need_send_data.set()

        await asyncio.wait_for(self.runtime.stopped, timeout=5)
        assert self.runtime.state == RuntimeState.STOPPED
        assert self.runtime._session_mgr.get_session_info(session_id) is None

    async def test_loop_keeps_running_across_signal_check_timeouts(self) -> None:
        """Periodic signal-check wakeups neither stop the loop nor block sending."""
        real_wait = asyncio.wait
        timed_out_states: list[RuntimeState] = []

        async def recording_wait(*args: Any, **kwargs: Any) -> Any:
            done, pending = await real_wait(*args, **kwargs)
            if not done:
                timed_out_states.append(self.runtime.state)
            return done, pending

        with (
            patch("streamlit.runtime.runtime._SIGNAL_CHECK_INTERVAL", 0.001),
            patch("streamlit.runtime.runtime.asyncio.wait", new=recording_wait),
        ):
            await self.runtime.start()
            # Time out repeatedly while waiting for a connection.
            await asyncio.sleep(0.05)
            assert RuntimeState.NO_SESSIONS_CONNECTED in timed_out_states
            assert self.runtime.state == RuntimeState.NO_SESSIONS_CONNECTED
            assert not self.runtime._get_async_objs().stopped.done()

            client = MockSessionClient()
            session_id = self.runtime.connect_session(
                client=client, user_info=MagicMock()
            )
            # Time out repeatedly while waiting for messages to send.
            await asyncio.sleep(0.05)
            assert RuntimeState.ONE_OR_MORE_SESSIONS_CONNECTED in timed_out_states
            assert self.runtime.state == RuntimeState.ONE_OR_MORE_SESSIONS_CONNECTED

            msg = create_dataframe_msg([1, 2, 3])
            self.enqueue_forward_msg(session_id, msg)
            await self.tick_runtime_loop()

        received = client.forward_msgs.pop()
        populate_hash_if_needed(msg)
        assert received.hash == msg.hash


class ClearUserInfoStoredSessionRuntimeTest(RuntimeTestCase):
    """clear_user_info_for_session deletes a disconnected session from storage.

    Uses WebsocketSessionManager. RuntimeTestCase's MockSessionManager does
    not persist disconnected sessions.
    """

    async def asyncSetUp(self) -> None:
        Runtime._instance = None
        self.runtime = Runtime(
            RuntimeConfig(
                script_path="mock/script/path.py",
                media_file_storage=MemoryMediaFileStorage("/mock/media"),
                uploaded_file_manager=MemoryUploadedFileManager("/mock/upload"),
                cache_storage_manager=MemoryCacheStorageManager(),
                session_manager_class=WebsocketSessionManager,
                session_storage=MemorySessionStorage(),
            )
        )

    async def test_clear_user_info_for_stored_session_drops_it(self) -> None:
        """clear_user_info_for_session deletes a disconnected stored session."""
        await self.runtime.start()
        with patch(
            "streamlit.runtime.app_session.LocalSourcesWatcher", new=MagicMock()
        ):
            session_id = self.runtime.connect_session(
                client=MockSessionClient(),
                user_info={"email": "alice@example.com"},
            )
            self.runtime.disconnect_session(session_id)
            assert self.runtime._session_mgr.get_session_info(session_id) is not None

            self.runtime.clear_user_info_for_session(session_id)
            assert self.runtime._session_mgr.get_session_info(session_id) is None

            new_session_id = self.runtime.connect_session(
                client=MockSessionClient(),
                user_info={},
                existing_session_id=session_id,
            )

        assert new_session_id != session_id

    async def test_clear_user_info_for_stored_session_from_script_thread(self) -> None:
        """A script-thread logout closes a stored session on the event loop."""
        await self.runtime.start()
        with patch(
            "streamlit.runtime.app_session.LocalSourcesWatcher", new=MagicMock()
        ):
            session_id = self.runtime.connect_session(
                client=MockSessionClient(),
                user_info={"email": "alice@example.com"},
            )
            self.runtime.disconnect_session(session_id)

            storage = self.runtime._session_mgr._session_storage
            worker_ids: list[int] = []
            get_callers: list[int] = []
            original_get = storage.get

            def tracking_get(stored_session_id: str):
                get_callers.append(threading.get_ident())
                return original_get(stored_session_id)

            def run_clear() -> None:
                worker_ids.append(threading.get_ident())
                self.runtime.clear_user_info_for_session(session_id)

            with patch.object(storage, "get", side_effect=tracking_get):
                thread = threading.Thread(target=run_clear)
                thread.start()
                thread.join()

                # The script thread publishes the tombstone and does not read
                # storage. The close stays queued until this coroutine yields.
                assert worker_ids
                assert worker_ids[0] not in get_callers
                assert (
                    self.runtime._session_mgr.get_session_info(session_id) is not None
                )
                new_session_id = self.runtime.connect_session(
                    client=MockSessionClient(),
                    user_info={},
                    existing_session_id=session_id,
                )
                assert new_session_id != session_id
                await asyncio.sleep(0)
                assert self.runtime._session_mgr.get_session_info(session_id) is None
                assert worker_ids[0] not in get_callers

    @parameterized.expand(
        [
            ("logged_out", True, {}),
            ("resumable", False, {"email": "alice@example.com"}),
        ]
    )
    async def test_queued_close_keeps_session_that_became_active(
        self,
        _name: str,
        logged_out: bool,
        expected_user_info: dict[str, str],
    ) -> None:
        """A queued logout close leaves a session that became active connected.

        SessionManager is pluggable, so this simulates a manager that does not
        honor the non-resumable mark and lets the session become active again
        before the close runs. Only a logged-out session has its user info
        cleared again. A resumable session that holds the id keeps its owner.
        """
        await self.runtime.start()
        with patch(
            "streamlit.runtime.app_session.LocalSourcesWatcher", new=MagicMock()
        ):
            session_id = self.runtime.connect_session(
                client=MockSessionClient(),
                user_info={"email": "alice@example.com"},
            )
            self.runtime.disconnect_session(session_id)

            # Queue the close from a script thread without publishing the
            # non-resumable mark, as a manager that ignores it would, so the
            # reconnect below can make the session active before the close runs.
            thread = threading.Thread(
                target=self.runtime._close_inactive_session_on_event_loop,
                args=(session_id,),
            )
            thread.start()
            thread.join()
            resumed_id = self.runtime.connect_session(
                client=MockSessionClient(),
                user_info={"email": "alice@example.com"},
                existing_session_id=session_id,
            )
            assert resumed_id == session_id

            session = self.runtime.get_app_session(session_id)
            assert session is not None
            if logged_out:
                session.clear_user_info()

            with patch.object(
                session, "clear_user_info", wraps=session.clear_user_info
            ) as spy_clear_user_info:
                await asyncio.sleep(0)

        assert self.runtime.is_active_session(session_id)
        assert session._user_info == expected_user_info
        assert spy_clear_user_info.call_count == (1 if logged_out else 0)


class MarkSessionNonresumableRuntimeTest(RuntimeTestCase):
    """mark_session_nonresumable with a session manager that resumes sessions."""

    async def asyncSetUp(self) -> None:
        Runtime._instance = None
        self.runtime = Runtime(
            RuntimeConfig(
                script_path="mock/script/path.py",
                media_file_storage=MemoryMediaFileStorage("/mock/media"),
                uploaded_file_manager=MemoryUploadedFileManager("/mock/upload"),
                cache_storage_manager=MemoryCacheStorageManager(),
                session_manager_class=WebsocketSessionManager,
                session_storage=MemorySessionStorage(),
            )
        )

    async def test_reconnect_naming_a_marked_session_gets_a_new_session(
        self,
    ) -> None:
        """A connection naming a marked session's id cannot take it over, and
        closing the session releases the mark.
        """
        await self.runtime.start()
        session_mgr = self.runtime._session_mgr
        assert isinstance(session_mgr, WebsocketSessionManager)
        with patch(
            "streamlit.runtime.app_session.LocalSourcesWatcher", new=MagicMock()
        ):
            original_client = MockSessionClient()
            session_id = self.runtime.connect_session(
                client=original_client, user_info={}
            )
            self.runtime.mark_session_nonresumable(session_id)

            new_session_id = self.runtime.connect_session(
                client=MockSessionClient(), user_info={}, existing_session_id=session_id
            )

        assert new_session_id != session_id
        assert self.runtime.get_client(session_id) is original_client

        self.runtime.close_session(session_id)
        assert session_id not in session_mgr._nonresumable_session_ids


class ScriptCheckTest(RuntimeTestCase):
    """Tests for Runtime.does_script_run_without_error"""

    def setUp(self) -> None:
        self._home = tempfile.mkdtemp()
        self._old_home = os.environ["HOME"]
        os.environ["HOME"] = self._home

        # The session watches the script's folder recursively. Watching the shared
        # system temp dir makes watchdog warn about unreadable subfolders, so give
        # the script its own private directory.
        self._script_dir = tempfile.mkdtemp()
        self._fd, self._path = tempfile.mkstemp(dir=self._script_dir)

        super().setUp()

    async def asyncSetUp(self):
        # We don't call super().asyncSetUp() here. (Our superclass creates
        # its own Runtime instance with a mock script_path, but we want
        # to specify a non-mocked path.)
        config = RuntimeConfig(
            script_path=self._path,
            component_registry=LocalComponentRegistry(),
            media_file_storage=MemoryMediaFileStorage("/mock/media"),
            uploaded_file_manager=MemoryUploadedFileManager("/mock/upload"),
            session_manager_class=MagicMock,
            session_storage=MagicMock(),
            cache_storage_manager=MagicMock(),
            is_hello=False,
        )
        self.runtime = Runtime(config)
        await self.runtime.start()

    def tearDown(self) -> None:
        if event_based_path_watcher._MultiPathWatcher._singleton is not None:
            event_based_path_watcher._MultiPathWatcher.get_singleton().close()
            event_based_path_watcher._MultiPathWatcher._singleton = None

        os.environ["HOME"] = self._old_home
        shutil.rmtree(self._script_dir)
        shutil.rmtree(self._home)

        super().tearDown()

    @pytest.mark.slow
    async def test_invalid_script(self):
        script = """
import streamlit as st
st.not_a_function('test')
"""

        await self._check_script_loading(script, False, "error")

    @pytest.mark.slow
    async def test_valid_script(self):
        script = """
import streamlit as st
st.write('test')
"""

        await self._check_script_loading(script, True, "ok")

    @pytest.mark.slow
    async def test_timeout_script(self):
        script = """
import time
time.sleep(5)
"""

        with patch("streamlit.runtime.runtime.SCRIPT_RUN_CHECK_TIMEOUT", new=0.1):
            await self._check_script_loading(script, False, "timeout")

    async def _check_script_loading(
        self, script: str, expected_loads: bool, expected_msg: str
    ) -> None:
        with os.fdopen(self._fd, "w") as tmp:
            tmp.write(script)

        ok, msg = await self.runtime.does_script_run_without_error()
        event_based_path_watcher._MultiPathWatcher.get_singleton().close()
        event_based_path_watcher._MultiPathWatcher._singleton = None
        assert expected_loads == ok
        assert expected_msg == msg


class BidiComponentManagerTest(unittest.TestCase):
    """Test that the BidiComponentManager is properly initialized in the runtime."""

    def tearDown(self) -> None:
        # Clear the singleton instance after each test
        Runtime._instance = None

    def test_bidi_component_registry_initialization(self):
        """Test that the BidiComponentManager is properly initialized."""
        # Create a mock config with minimum required parameters
        config = RuntimeConfig(
            script_path="test_path",
            media_file_storage=MagicMock(),
            uploaded_file_manager=MagicMock(),
        )

        # Initialize the runtime
        runtime = Runtime(config)

        # Verify that the BidiComponentManager is initialized
        assert runtime.bidi_component_registry is not None
        assert isinstance(runtime.bidi_component_registry, BidiComponentManager)

    def test_custom_bidi_component_registry(self):
        """Test that a custom BidiComponentManager can be provided to the runtime."""
        # Create a custom component manager
        custom_component_manager = BidiComponentManager()
        custom_component_manager.register(
            BidiComponentDefinition(
                name="test_component",
                html="<div>Test</div>",
            )
        )

        # Create a mock config with our custom registry
        config = RuntimeConfig(
            script_path="test_path",
            media_file_storage=MagicMock(),
            uploaded_file_manager=MagicMock(),
            bidi_component_registry=custom_component_manager,
        )

        # Initialize the runtime
        runtime = Runtime(config)

        # Verify that our custom component manager is used
        assert runtime.bidi_component_registry is custom_component_manager
        assert runtime.bidi_component_registry.get("test_component") is not None


@pytest.fixture
def mock_runtime() -> Iterator[Runtime]:
    """Yield a Runtime whose session manager is a mock with no active sessions."""
    Runtime._instance = None
    runtime = Runtime(MagicMock())
    runtime._session_mgr.get_active_session_info.return_value = None
    yield runtime
    Runtime._instance = None


def _async_objs_for_loop(eventloop: asyncio.AbstractEventLoop) -> AsyncObjects:
    return AsyncObjects(
        eventloop=eventloop,
        must_stop=MagicMock(),
        has_connection=MagicMock(),
        need_send_data=MagicMock(),
        started=MagicMock(),
        stopped=MagicMock(),
    )


@patch("streamlit.runtime.runtime._LOGGER")
def test_logout_close_is_dropped_when_event_loop_is_closed(
    patched_logger: MagicMock, mock_runtime: Runtime
) -> None:
    """A logout after the event loop closed keeps the mark and skips the close."""
    closed_loop = asyncio.new_event_loop()
    closed_loop.close()
    mock_runtime._async_objs = _async_objs_for_loop(closed_loop)

    mock_runtime.clear_user_info_for_session("session-1")

    mock_runtime._session_mgr.mark_session_nonresumable.assert_called_once_with(
        "session-1"
    )
    mock_runtime._session_mgr.close_session.assert_not_called()
    patched_logger.debug.assert_called_once_with(
        "Dropped logout close for session %s because the event loop is closed.",
        "session-1",
    )


@patch("streamlit.runtime.runtime._LOGGER")
def test_logout_close_reraises_runtime_error_from_open_event_loop(
    patched_logger: MagicMock, mock_runtime: Runtime
) -> None:
    """A scheduling failure on an open event loop is not silently dropped."""
    eventloop = MagicMock()
    eventloop.call_soon_threadsafe.side_effect = RuntimeError("scheduling failed")
    eventloop.is_closed.return_value = False
    mock_runtime._async_objs = _async_objs_for_loop(eventloop)

    with pytest.raises(RuntimeError, match="scheduling failed"):
        mock_runtime.clear_user_info_for_session("session-1")

    patched_logger.debug.assert_not_called()


@pytest.mark.parametrize(
    "start_state",
    [
        RuntimeState.NO_SESSIONS_CONNECTED,
        RuntimeState.STOPPING,
        RuntimeState.STOPPED,
    ],
)
@patch("streamlit.runtime.runtime.traceback.print_exc")
@patch("streamlit.runtime.runtime._LOGGER")
def test_loop_coroutine_fails_stopped_future_on_bad_start_state(
    patched_logger: MagicMock,
    patched_print_exc: MagicMock,
    mock_runtime: Runtime,
    start_state: RuntimeState,
) -> None:
    """The loop reports a bad start state through `stopped` and keeps the state."""

    async def run_loop() -> AsyncObjects:
        async_objs = AsyncObjects(
            eventloop=asyncio.get_running_loop(),
            must_stop=asyncio.Event(),
            has_connection=asyncio.Event(),
            need_send_data=asyncio.Event(),
            started=asyncio.Future(),
            stopped=asyncio.Future(),
        )
        mock_runtime._async_objs = async_objs
        mock_runtime._set_state(start_state)
        await mock_runtime._loop_coroutine()
        return async_objs

    async_objs = asyncio.run(run_loop())

    error = async_objs.stopped.exception()
    assert isinstance(error, RuntimeError)
    assert "Bad Runtime state at start" in str(error)
    assert mock_runtime.state == start_state
    patched_print_exc.assert_called_once_with()
    patched_logger.info.assert_called_once()
    assert "report this bug" in patched_logger.info.call_args.args[0]


@pytest.mark.anyio
async def test_runtime_propagates_script_entrypoint_to_session_and_health_check(
    tmp_path: Path,
) -> None:
    """Runtime forwards script_entrypoint into connect_session and health checks."""
    # Point script_path at a file with invalid syntax to prove health check
    # invokes the callable instead of compiling the file.
    unparseable_script = tmp_path / "broken.py"
    unparseable_script.write_text("def invalid syntax(:\n")

    calls: list[str] = []

    def healthy_main() -> None:
        calls.append("ran")

    Runtime._instance = None
    runtime_instance = Runtime(
        RuntimeConfig(
            script_path=str(unparseable_script),
            media_file_storage=MemoryMediaFileStorage("/mock/media"),
            uploaded_file_manager=MemoryUploadedFileManager("/mock/upload"),
            cache_storage_manager=MemoryCacheStorageManager(),
            script_entrypoint=healthy_main,
        )
    )
    try:
        await runtime_instance.start()
        client = MockSessionClient()
        session_id = runtime_instance.connect_session(
            client=client,
            user_info={"email": "test@example.com"},
        )
        session_info = runtime_instance._session_mgr.get_active_session_info(session_id)
        assert session_info is not None
        assert session_info.session._script_data.script_entrypoint is healthy_main

        ok, msg = await runtime_instance.does_script_run_without_error()
        assert (ok, msg) == (True, "ok")
        assert calls == ["ran"]
    finally:
        runtime_instance.stop()
        await runtime_instance.stopped
        Runtime._instance = None


@pytest.mark.anyio
async def test_runtime_health_check_reports_error_for_failing_callable(
    tmp_path: Path,
) -> None:
    """does_script_run_without_error returns (False, 'error') when callable raises."""
    script_file = tmp_path / "app.py"
    script_file.write_text("")

    def failing_main() -> None:
        raise ValueError("callable boom")

    Runtime._instance = None
    runtime_instance = Runtime(
        RuntimeConfig(
            script_path=str(script_file),
            media_file_storage=MemoryMediaFileStorage("/mock/media"),
            uploaded_file_manager=MemoryUploadedFileManager("/mock/upload"),
            cache_storage_manager=MemoryCacheStorageManager(),
            script_entrypoint=failing_main,
        )
    )
    try:
        await runtime_instance.start()
        ok, msg = await runtime_instance.does_script_run_without_error()
        assert (ok, msg) == (False, "error")
    finally:
        runtime_instance.stop()
        await runtime_instance.stopped
        Runtime._instance = None
