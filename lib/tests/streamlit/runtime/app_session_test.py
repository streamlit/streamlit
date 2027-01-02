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
import contextvars
import gc
import os
import sys
import threading
import unittest
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from parameterized import parameterized

from streamlit import config
from streamlit.elements.exception import _GENERIC_UNCAUGHT_EXCEPTION_TEXT
from streamlit.errors import StreamlitAPIException
from streamlit.proto.AppPage_pb2 import AppPage
from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ClientState_pb2 import ClientState, ContextInfo
from streamlit.proto.Common_pb2 import FileURLs, FileURLsRequest, FileURLsResponse
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.proto.GitInfo_pb2 import GitInfo
from streamlit.proto.NewSession_pb2 import (
    Config,
    CustomThemeConfig,
    FontFace,
    FontSource,
)
from streamlit.proto.RootContainer_pb2 import RootContainer
from streamlit.runtime import Runtime, app_session, caching
from streamlit.runtime.app_session import (
    AppSession,
    AppSessionState,
    _close_script_event_loop,
)
from streamlit.runtime.caching.storage.dummy_cache_storage import (
    MemoryCacheStorageManager,
)
from streamlit.runtime.forward_msg_queue import ForwardMsgQueue
from streamlit.runtime.fragment import MemoryFragmentStorage
from streamlit.runtime.media_file_manager import MediaFileManager
from streamlit.runtime.memory_media_file_storage import MemoryMediaFileStorage
from streamlit.runtime.pages_manager import PagesManager
from streamlit.runtime.script_data import ScriptData
from streamlit.runtime.scriptrunner import (
    RerunData,
    RunDescriptor,
    ScriptRunContext,
    ScriptRunner,
    ScriptRunnerEvent,
    add_script_run_ctx,
    get_script_run_ctx,
)
from streamlit.runtime.scriptrunner_utils.script_run_context import ThreadState
from streamlit.runtime.state import SessionState
from streamlit.runtime.state.query_params import (
    CLIENT_STATE_QUERY_STRING_MAX_FIELDS,
    CLIENT_STATE_QUERY_STRING_MAX_LENGTH,
)
from streamlit.runtime.uploaded_file_manager import (
    UploadedFileManager,
    UploadFileUrlInfo,
)
from streamlit.watcher import local_sources_watcher
from streamlit.watcher.local_sources_watcher import LocalSourcesWatcher
from tests.streamlit.watcher.test_data import dummy_module1 as dummy_module
from tests.testutil import patch_config_options

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from streamlit.proto.BackMsg_pb2 import BackendOperationRequest


@pytest.fixture
def del_path(monkeypatch):
    monkeypatch.setenv("PATH", "")


_DUMMY_MODULE_FILE = os.path.realpath(dummy_module.__file__)
_WATCHER_TEST_SCRIPT_PATH = os.path.join(
    os.path.dirname(_DUMMY_MODULE_FILE), "not_a_real_script.py"
)


def _create_test_session(
    event_loop: asyncio.AbstractEventLoop | None = None,
    session_id_override: str | None = None,
    is_hello: bool = False,
    message_enqueued_callback: Callable[[], None] | None = None,
) -> AppSession:
    """Create an AppSession instance with some default mocked data."""
    if event_loop is None:
        event_loop = MagicMock()

    with (
        patch(
            "streamlit.runtime.app_session.asyncio.get_running_loop",
            return_value=event_loop,
        ),
        patch(
            "streamlit.runtime.app_session.LocalSourcesWatcher",
            MagicMock(spec=LocalSourcesWatcher),
        ),
    ):
        return AppSession(
            script_data=ScriptData("/fake/script_path.py", is_hello=is_hello),
            uploaded_file_manager=MagicMock(spec=UploadedFileManager),
            script_cache=MagicMock(),
            message_enqueued_callback=message_enqueued_callback,
            user_info={"email": "test@example.com"},
            session_id_override=session_id_override,
        )


def _finalize_leftover_sessions() -> None:
    """Run pending AppSession finalizers before installing shared mocks.

    ``AppSession.__del__`` calls ``shutdown()``, so collecting unreachable
    sessions from earlier tests first prevents their finalizers from hitting
    mocks in the current test.
    """
    gc.collect()


class AppSessionTest(unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        mock_runtime = MagicMock(spec=Runtime)
        mock_runtime.media_file_mgr = MediaFileManager(
            MemoryMediaFileStorage("/mock/media")
        )
        mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
        Runtime._instance = mock_runtime

    def tearDown(self) -> None:
        super().tearDown()
        Runtime._instance = None

    @patch(
        "streamlit.runtime.app_session.uuid.uuid4", MagicMock(return_value="some_uuid")
    )
    def test_generates_uuid_for_session_id_if_no_override(self):
        session = _create_test_session()

        assert session.id == "some_uuid"

    def test_uses_session_id_override_if_set(self):
        session = _create_test_session(session_id_override="some_custom_session_id")

        assert session.id == "some_custom_session_id"

    def test_shutdown(self):
        """Test that AppSession.shutdown behaves sanely."""
        session = _create_test_session()

        mock_file_mgr = MagicMock(spec=UploadedFileManager)
        session._uploaded_file_mgr = mock_file_mgr

        _finalize_leftover_sessions()

        with (
            patch.object(
                caching, "clear_session_data_cache"
            ) as mock_clear_session_data,
            patch.object(
                caching, "clear_session_resource_cache"
            ) as mock_clear_session_resource,
            patch(
                "streamlit.runtime.app_session.secrets_singleton.file_change_listener.disconnect"
            ) as patched_disconnect,
        ):
            session.shutdown()
            assert session._state == AppSessionState.SHUTDOWN_REQUESTED
            mock_file_mgr.remove_session_files.assert_called_once_with(session.id)
            mock_clear_session_data.assert_called_once_with(session.id)
            mock_clear_session_resource.assert_called_once_with(session.id)
            patched_disconnect.assert_called_once_with(session._on_secrets_file_changed)

            # A 2nd shutdown call should have no effect.
            session.shutdown()
            assert session._state == AppSessionState.SHUTDOWN_REQUESTED

            mock_file_mgr.remove_session_files.assert_called_once_with(session.id)
            mock_clear_session_data.assert_called_once_with(session.id)
            mock_clear_session_resource.assert_called_once_with(session.id)
            patched_disconnect.assert_called_once_with(session._on_secrets_file_changed)

    def test_shutdown_with_running_scriptrunner(self):
        """If we have a running ScriptRunner, shutting down should stop it."""
        session = _create_test_session()
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner

        session.shutdown()
        mock_scriptrunner.request_stop.assert_called_once()

        mock_scriptrunner.reset_mock()

        # A 2nd shutdown call should have no effect.
        session.shutdown()
        mock_scriptrunner.request_stop.assert_not_called()

    def test_request_script_stop(self):
        """Verify that request_script_stop forwards the request to the scriptrunner."""
        session = _create_test_session()
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        loop = session._script_event_loop

        try:
            session.request_script_stop()
            mock_scriptrunner.request_stop.assert_called_once_with()
            assert not loop.is_closed()
        finally:
            loop.close()

    def test_request_script_stop_no_scriptrunner(self):
        """Test that calling request_script_stop when there is no scriptrunner doesn't
        result in an error.
        """
        session = _create_test_session()
        session._scriptrunner = None

        # Nothing else to do here aside from ensuring that no exception is thrown.
        session.request_script_stop()

    def test_unique_id(self):
        """Each AppSession should have a unique ID"""
        session1 = _create_test_session()
        session2 = _create_test_session()
        assert session1.id != session2.id

    def test_creates_session_state_on_init(self):
        session = _create_test_session()
        assert isinstance(session.session_state, SessionState)

    def test_creates_fragment_storage_on_init(self):
        session = _create_test_session()
        # NOTE: We only call assertIsNotNone here because protocols can't be used with
        # isinstance (there's no need to as the static type checker already ensures
        # the field has the correct type), and we don't want to mark
        # MemoryFragmentStorage as @runtime_checkable.
        assert session._fragment_storage is not None

    def test_clear_cache_resets_session_state(self):
        session = _create_test_session()
        session._session_state["foo"] = "bar"
        session._handle_clear_cache_request()
        assert "foo" not in session._session_state

    @patch("streamlit.runtime.caching.cache_data.clear")
    @patch("streamlit.runtime.caching.cache_resource.clear")
    def test_clear_cache_all_caches(self, clear_resource_caches, clear_data_caches):
        session = _create_test_session()
        session._handle_clear_cache_request()
        clear_resource_caches.assert_called_once()
        clear_data_caches.assert_called_once()

    @patch(
        "streamlit.runtime.app_session.secrets_singleton.file_change_listener.connect"
    )
    def test_request_rerun_on_secrets_file_change(self, patched_connect):
        """AppSession should add a secrets listener on creation."""
        session = _create_test_session()
        patched_connect.assert_called_once_with(session._on_secrets_file_changed)

    @patch_config_options({"runner.fastReruns": False})
    @patch("streamlit.runtime.app_session.AppSession._create_scriptrunner")
    def test_rerun_with_no_scriptrunner(self, mock_create_scriptrunner: MagicMock):
        """If we don't have a ScriptRunner, a rerun request will result in
        one being created."""
        session = _create_test_session()
        session.request_rerun(None)
        mock_create_scriptrunner.assert_called_once_with(RerunData())

    @patch_config_options({"runner.fastReruns": False})
    @patch("streamlit.runtime.app_session.AppSession._create_scriptrunner")
    def test_rerun_with_active_scriptrunner(self, mock_create_scriptrunner: MagicMock):
        """If we have an active ScriptRunner, it receives rerun requests."""
        session = _create_test_session()

        mock_active_scriptrunner = MagicMock(spec=ScriptRunner)
        mock_active_scriptrunner.request_rerun = MagicMock(return_value=True)
        session._scriptrunner = mock_active_scriptrunner

        session.request_rerun(None)

        # The active ScriptRunner will accept the rerun request...
        mock_active_scriptrunner.request_rerun.assert_called_once_with(RerunData())

        # So _create_scriptrunner should not be called.
        mock_create_scriptrunner.assert_not_called()

    @patch_config_options({"runner.fastReruns": False})
    @patch("streamlit.runtime.app_session.AppSession._create_scriptrunner")
    def test_rerun_with_stopped_scriptrunner(self, mock_create_scriptrunner: MagicMock):
        """If have a ScriptRunner but it's shutting down and cannot handle
        new rerun requests, we'll create a new ScriptRunner."""
        session = _create_test_session()

        mock_stopped_scriptrunner = MagicMock(spec=ScriptRunner)
        mock_stopped_scriptrunner.request_rerun = MagicMock(return_value=False)
        session._scriptrunner = mock_stopped_scriptrunner

        session.request_rerun(None)

        # The stopped ScriptRunner will reject the request...
        mock_stopped_scriptrunner.request_rerun.assert_called_once_with(RerunData())

        # So we'll create a new ScriptRunner.
        mock_create_scriptrunner.assert_called_once_with(RerunData())

    @patch_config_options({"runner.fastReruns": True})
    @patch("streamlit.runtime.app_session.AppSession._create_scriptrunner")
    def test_fast_rerun(self, mock_create_scriptrunner: MagicMock):
        """If runner.fastReruns is enabled, a rerun request will stop the
        existing ScriptRunner and immediately create a new one.
        """
        session = _create_test_session()

        mock_active_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_active_scriptrunner

        session.request_rerun(None)

        # The active ScriptRunner should be shut down.
        mock_active_scriptrunner.request_rerun.assert_not_called()
        mock_active_scriptrunner.request_stop.assert_called_once()

        # And a new ScriptRunner should be created.
        mock_create_scriptrunner.assert_called_once()

    @parameterized.expand(
        [
            ("running_full_run", AppSessionState.APP_IS_RUNNING, True, True),
            ("running_fragment_run", AppSessionState.APP_IS_RUNNING, False, False),
            ("finished_full_run", AppSessionState.APP_NOT_RUNNING, True, False),
        ]
    )
    @patch_config_options({"runner.fastReruns": True})
    def test_fast_rerun_tracks_cut_short_full_runs(
        self,
        _name: str,
        state: AppSessionState,
        running_full_run: bool,
        expected_incomplete: bool,
    ) -> None:
        """Replacing a runner mid full run hands the next runner an incomplete page."""
        session = _create_test_session()
        session._scriptrunner = MagicMock(spec=ScriptRunner)
        session._state = state
        session._latest_run_is_full_run = running_full_run

        with patch("streamlit.runtime.app_session.ScriptRunner") as mock_scriptrunner:
            session.request_rerun(None)

        assert (
            mock_scriptrunner.call_args.kwargs["page_is_incomplete"]
            is expected_incomplete
        )

    @patch_config_options({"runner.fastReruns": True})
    @patch("streamlit.runtime.app_session.AppSession._create_scriptrunner")
    def test_rerun_fragment_requests_existing_scriptrunner(
        self, mock_create_scriptrunner: MagicMock
    ):
        session = _create_test_session()
        fragment_id = "my_fragment_id"
        session._fragment_storage.register(fragment_id, lambda: None)

        mock_active_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_active_scriptrunner

        session.request_rerun(ClientState(fragment_id=fragment_id))

        # The active ScriptRunner should *not* be shut down or stopped.
        mock_active_scriptrunner.request_rerun.assert_called_once()
        mock_active_scriptrunner.request_stop.assert_not_called()

        # And a new ScriptRunner should *not* be created.
        mock_create_scriptrunner.assert_not_called()

    @patch_config_options({"runner.fastReruns": True})
    @patch("streamlit.runtime.app_session.AppSession._create_scriptrunner")
    def test_rerun_fragment_does_not_request_existing_scriptrunner_when_not_existing(
        self, mock_create_scriptrunner: MagicMock
    ):
        """In case the fragment was removed by a preceding full app run, we want to exit
        early and not request a rerun on the existing ScriptRunner.
        """
        session = _create_test_session()
        fragment_id = "my_fragment_id"

        # leaving the following code line in to show that the fragment id
        # is not set in the fragment storage!
        # session._fragment_storage.register(fragment_id, lambda: None)  # noqa: ERA001

        mock_active_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_active_scriptrunner

        session.request_rerun(ClientState(fragment_id=fragment_id))

        # The active ScriptRunner should *not* be requested at all.
        mock_active_scriptrunner.request_rerun.assert_not_called()
        mock_active_scriptrunner.request_stop.assert_not_called()

        # And a new ScriptRunner should *not* be created.
        mock_create_scriptrunner.assert_not_called()

    @patch("streamlit.runtime.app_session.AppSession._create_scriptrunner")
    def test_reruns_carry_last_browser_request_id(
        self, mock_create_scriptrunner: MagicMock
    ) -> None:
        """Server-initiated reruns reuse the ID of the last browser request."""
        session = _create_test_session()
        session._run_on_save = True

        def last_request_id() -> int:
            return mock_create_scriptrunner.call_args.args[0].rerun_request_id

        session.request_rerun(ClientState(rerun_request_id=3))
        assert last_request_id() == 3

        # No run starts for a removed fragment, but its request still counts.
        session.request_rerun(ClientState(rerun_request_id=4, fragment_id="removed"))
        mock_create_scriptrunner.assert_called_once()

        session._on_source_file_changed()
        assert last_request_id() == 4

        session.request_rerun(None)
        assert last_request_id() == 4

    @patch("streamlit.runtime.app_session.ScriptRunner")
    def test_create_scriptrunner(self, mock_scriptrunner: MagicMock):
        """Verify that ScriptRunner receives the session-owned script event loop."""
        session = _create_test_session()
        assert session._scriptrunner is None

        session._create_scriptrunner(initial_rerun_data=RerunData())

        # Assert that the ScriptRunner constructor was called, including the
        # session-owned event_loop forwarded to the runner.
        mock_scriptrunner.assert_called_once_with(
            session_id=session.id,
            main_script_path=session._script_data.main_script_path,
            session_state=session._session_state,
            uploaded_file_mgr=session._uploaded_file_mgr,
            script_cache=session._script_cache,
            initial_rerun_data=RerunData(),
            user_info={"email": "test@example.com"},
            fragment_storage=session._fragment_storage,
            pages_manager=session._pages_manager,
            on_script_error=None,
            local_sources_watcher=session._local_sources_watcher,
            event_loop=session._script_event_loop,
            script_entrypoint=None,
            page_is_incomplete=False,
        )

        assert session._scriptrunner is not None

        # And that the ScriptRunner was initialized and started.
        scriptrunner: MagicMock = cast("MagicMock", session._scriptrunner)
        scriptrunner.on_event.connect.assert_called_once_with(
            session._on_scriptrunner_event
        )
        scriptrunner.start.assert_called_once()

    @patch("streamlit.runtime.app_session.ScriptRunner")
    def test_closed_script_event_loop_is_replaced_with_warning(
        self, mock_scriptrunner: MagicMock
    ):
        """A closed session loop is replaced and its invalidation is diagnosed."""
        session = _create_test_session()
        closed_loop = session._script_event_loop
        closed_loop.close()
        assert closed_loop.is_closed()

        try:
            with self.assertLogs(
                "streamlit.runtime.app_session", level="WARNING"
            ) as logs:
                session._create_scriptrunner(initial_rerun_data=RerunData())

            replacement_loop = session._script_event_loop
            assert replacement_loop is not closed_loop
            assert not replacement_loop.is_closed()
            assert mock_scriptrunner.call_args.kwargs["event_loop"] is replacement_loop

            warning = " ".join(logs.output)
            assert "creating a replacement" in warning
            assert "objects bound to the previous loop may no longer work" in warning
            assert "must not close it" in warning
        finally:
            if not session._script_event_loop.is_closed():
                session._script_event_loop.close()

    def test_script_event_loop_created_on_init(self):
        """AppSession creates a non-running event loop for the script thread."""
        session = _create_test_session()
        loop = session._script_event_loop
        assert isinstance(loop, asyncio.AbstractEventLoop)
        assert not loop.is_running()
        assert not loop.is_closed()
        loop.close()

    @patch("streamlit.runtime.app_session.ScriptRunner")
    def test_same_event_loop_forwarded_to_each_scriptrunner(
        self, mock_scriptrunner: MagicMock
    ):
        """Every ScriptRunner created by the session receives the same loop."""
        session = _create_test_session()
        expected_loop = session._script_event_loop

        session._create_scriptrunner(initial_rerun_data=RerunData())

        # Clear the first runner reference so AppSession creates a second one.
        session._scriptrunner = None

        session._create_scriptrunner(initial_rerun_data=RerunData())

        # Both ScriptRunner constructors must have received the same loop object.
        for call in mock_scriptrunner.call_args_list:
            assert call.kwargs.get("event_loop") is expected_loop

        expected_loop.close()

    @patch("streamlit.runtime.app_session.AppSession.request_script_stop")
    def test_shutdown_closes_script_event_loop_when_no_runner_is_active(
        self, mock_stop: MagicMock
    ):
        """AppSession closes the script-thread event loop immediately on shutdown
        when no ScriptRunner is active (no runner to wait for)."""
        session = _create_test_session()
        loop = session._script_event_loop
        assert not loop.is_closed()

        session.shutdown()

        assert loop.is_closed()

    @patch("streamlit.runtime.app_session.AppSession.request_script_stop")
    def test_shutdown_completes_when_clearing_caches_fails(
        self, mock_stop: MagicMock
    ) -> None:
        """A failing cache clear, such as an on_release hook that raises, is logged
        and doesn't skip the rest of the shutdown."""
        session = _create_test_session()
        loop = session._script_event_loop

        with (
            patch.object(
                session, "clear_session_caches", side_effect=RuntimeError("boom")
            ),
            patch("streamlit.runtime.app_session._LOGGER") as mock_logger,
        ):
            session.shutdown()

        mock_logger.exception.assert_called_once()
        assert session._state == AppSessionState.SHUTDOWN_REQUESTED
        assert loop.is_closed()

    @patch("streamlit.runtime.app_session.AppSession.request_script_stop")
    def test_script_event_loop_not_closed_during_shutdown_with_runner(
        self, mock_stop: MagicMock
    ):
        """When a ScriptRunner is active, shutdown() must not close the loop;
        closure is deferred to the SHUTDOWN event so we don't race with the
        script thread."""
        session = _create_test_session()
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        loop = session._script_event_loop

        session.shutdown()

        assert not loop.is_closed()
        loop.close()

    @patch("streamlit.runtime.app_session.AppSession.request_script_stop")
    def test_shutdown_without_client_state_completes_cleanup(
        self, mock_stop: MagicMock
    ):
        """Shutdown cleanup does not depend on a final client-state snapshot."""
        session = _create_test_session()
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        loop = session._script_event_loop
        original_client_state = session._client_state

        # Simulate a full shutdown: shutdown() sets state but defers loop close.
        session.shutdown()
        assert not loop.is_closed(), "Loop must still be open before SHUTDOWN event"

        # Script execution has unwound and the runner has detached the loop.
        with patch(
            "streamlit.runtime.app_session.asyncio.get_running_loop",
            return_value=session._event_loop,
        ):
            session._handle_scriptrunner_event_on_event_loop(
                sender=mock_scriptrunner,
                event=ScriptRunnerEvent.SHUTDOWN,
                client_state=None,
            )

        assert loop.is_closed()
        assert session._scriptrunner is None
        assert session._client_state is original_client_state

    def test_shutdown_defers_closure_while_script_loop_is_running(self):
        """SHUTDOWN releases the runner without closing a loop in use elsewhere."""
        session = _create_test_session()
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        session._state = AppSessionState.SHUTDOWN_REQUESTED
        loop = session._script_event_loop
        loop_started = threading.Event()
        loop.call_soon(loop_started.set)
        loop_thread = threading.Thread(target=loop.run_forever)
        loop_thread.start()

        try:
            assert loop_started.wait(timeout=5)
            with (
                patch(
                    "streamlit.runtime.app_session.asyncio.get_running_loop",
                    return_value=session._event_loop,
                ),
                self.assertLogs(
                    "streamlit.runtime.app_session", level="WARNING"
                ) as logs,
            ):
                session._handle_scriptrunner_event_on_event_loop(
                    sender=mock_scriptrunner,
                    event=ScriptRunnerEvent.SHUTDOWN,
                    client_state=ClientState(),
                )

            assert session._scriptrunner is None
            assert loop.is_running()
            assert not loop.is_closed()
            assert any("still running" in message for message in logs.output)
        finally:
            loop.call_soon_threadsafe(loop.stop)
            loop_thread.join(timeout=5)
            assert not loop_thread.is_alive()
            loop.close()

    def test_shutdown_releases_runner_when_loop_closure_raises(self):
        """Final SHUTDOWN state is retained if best-effort loop closure fails."""
        session = _create_test_session()
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        session._state = AppSessionState.SHUTDOWN_REQUESTED
        final_client_state = ClientState()

        with (
            patch(
                "streamlit.runtime.app_session.asyncio.get_running_loop",
                return_value=session._event_loop,
            ),
            patch(
                "streamlit.runtime.app_session._close_script_event_loop",
                side_effect=RuntimeError("unrelated close failure"),
            ),
            pytest.raises(RuntimeError, match="unrelated close failure"),
        ):
            session._handle_scriptrunner_event_on_event_loop(
                sender=mock_scriptrunner,
                event=ScriptRunnerEvent.SHUTDOWN,
                client_state=final_client_state,
            )

        assert session._client_state is final_client_state
        assert session._scriptrunner is None
        session._script_event_loop.close()

    @patch("streamlit.runtime.app_session.ScriptRunner", MagicMock(spec=ScriptRunner))
    @patch("streamlit.runtime.app_session.AppSession._enqueue_forward_msg")
    def test_ignore_events_from_noncurrent_scriptrunner(self, mock_enqueue: MagicMock):
        """If we receive ScriptRunnerEvents from anything other than our
        current ScriptRunner, we should silently ignore them.
        """
        session = _create_test_session()
        session._create_scriptrunner(initial_rerun_data=RerunData())

        # Our test AppSession is created with a mock EventLoop, so
        # we pretend that this function is called on that same mock EventLoop.
        with patch(
            "streamlit.runtime.app_session.asyncio.get_running_loop",
            return_value=session._event_loop,
        ):
            session._handle_scriptrunner_event_on_event_loop(
                sender=session._scriptrunner,
                event=ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,
                forward_msg=ForwardMsg(),
            )
            mock_enqueue.assert_called_once_with(ForwardMsg())

            mock_enqueue.reset_mock()

            non_current_scriptrunner = MagicMock(spec=ScriptRunner)
            session._handle_scriptrunner_event_on_event_loop(
                sender=non_current_scriptrunner,
                event=ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,
                forward_msg=ForwardMsg(),
            )
            mock_enqueue.assert_not_called()

    @patch("streamlit.runtime.app_session.ScriptRunner", MagicMock(spec=ScriptRunner))
    @patch("streamlit.runtime.app_session.AppSession._enqueue_forward_msg", MagicMock())
    def test_sets_state_to_not_running_on_rerun_event(self):
        session = _create_test_session()
        session._create_scriptrunner(initial_rerun_data=RerunData())
        session._state = AppSessionState.APP_IS_RUNNING

        with patch(
            "streamlit.runtime.app_session.asyncio.get_running_loop",
            return_value=session._event_loop,
        ):
            session._handle_scriptrunner_event_on_event_loop(
                sender=session._scriptrunner,
                event=ScriptRunnerEvent.SCRIPT_STOPPED_FOR_RERUN,
                forward_msg=ForwardMsg(),
            )

            assert session._state == AppSessionState.APP_NOT_RUNNING

    def test_passes_client_state_on_run_on_save(self):
        session = _create_test_session()
        session._run_on_save = True
        session.request_rerun = MagicMock()
        session._on_source_file_changed()

        session._script_cache.clear.assert_called_once()
        session.request_rerun.assert_called_once_with(session._client_state)

    def test_schedules_file_change_message_when_run_on_save_disabled(self) -> None:
        """File-change notifications enqueue from the event-loop callback."""
        session = _create_test_session()
        session._run_on_save = False
        session._call_soon_on_event_loop = MagicMock()
        session._enqueue_forward_msg = MagicMock()

        session._on_source_file_changed()

        session._script_cache.clear.assert_called_once()
        session._call_soon_on_event_loop.assert_called_once()
        session._enqueue_forward_msg.assert_not_called()

        scheduled_callback = session._call_soon_on_event_loop.call_args.args[0]
        scheduled_callback()

        session._enqueue_forward_msg.assert_called_once()
        msg = session._enqueue_forward_msg.call_args.args[0]
        assert msg.session_event.script_changed_on_disk is True

    @patch(
        "streamlit.runtime.app_session.AppSession._should_rerun_on_file_change",
        MagicMock(return_value=False),
    )
    def test_does_not_rerun_if_not_current_page(self):
        session = _create_test_session()
        session._run_on_save = True
        session.request_rerun = MagicMock()
        session._on_source_file_changed("/fake/script_path.py")

        # Clearing the cache should still have been called
        session._script_cache.clear.assert_called_once()

        assert not session.request_rerun.called

    @patch("streamlit.runtime.app_session.config.on_config_parsed")
    @patch(
        "streamlit.runtime.app_session.secrets_singleton.file_change_listener.connect"
    )
    @patch.object(
        PagesManager,
        "get_pages",
        MagicMock(return_value={}),
    )
    def test_registers_file_watchers(
        self,
        patched_secrets_connect,
        patched_on_config_parsed,
    ):
        session = _create_test_session()
        try:
            session._local_sources_watcher.register_file_change_callback.assert_called_once_with(
                session._on_source_file_changed
            )
            patched_on_config_parsed.assert_called_once_with(
                session._on_source_file_changed, force_connect=True
            )
            patched_secrets_connect.assert_called_once_with(
                session._on_secrets_file_changed
            )
        finally:
            session.shutdown()

    @patch.object(
        PagesManager,
        "get_pages",
        MagicMock(return_value={}),
    )
    def test_recreates_local_sources_watcher_if_none(self):
        session = _create_test_session()
        session._local_sources_watcher = None

        session.register_file_watchers()
        assert session._local_sources_watcher

    @patch("streamlit.runtime.app_session.config.on_config_parsed")
    @patch(
        "streamlit.runtime.app_session.secrets_singleton.file_change_listener.connect"
    )
    @patch_config_options({"server.fileWatcherType": "none"})
    def test_register_file_watchers_noop_if_file_watching_disabled(
        self,
        patched_secrets_connect: MagicMock,
        patched_on_config_parsed: MagicMock,
    ) -> None:
        """register_file_watchers does nothing when file watching is disabled.

        Covers both construction and the disconnect/register sequence that a
        reconnect runs.
        """
        session = _create_test_session()
        assert session._local_sources_watcher is None

        session.disconnect_file_watchers()
        session.register_file_watchers()

        assert session._local_sources_watcher is None
        patched_on_config_parsed.assert_not_called()
        patched_secrets_connect.assert_not_called()

    def test_disconnect_file_watchers(self):
        session = _create_test_session()
        self.addCleanup(session.shutdown)

        _finalize_leftover_sessions()

        with (
            patch.object(
                session._local_sources_watcher, "close"
            ) as patched_close_local_sources_watcher,
            patch.object(
                session, "_stop_config_listener"
            ) as patched_stop_config_listener,
            patch.object(
                session, "_stop_pages_listener"
            ) as patched_stop_pages_listener,
            patch(
                "streamlit.runtime.app_session.secrets_singleton.file_change_listener.disconnect"
            ) as patched_secrets_disconnect,
        ):
            session.disconnect_file_watchers()

            patched_close_local_sources_watcher.assert_called_once()
            patched_stop_config_listener.assert_called_once()
            patched_stop_pages_listener.assert_called_once()
            patched_secrets_disconnect.assert_called_once_with(
                session._on_secrets_file_changed
            )

            assert session._local_sources_watcher is None
            assert session._stop_config_listener is None
            assert session._stop_pages_listener is None

    def test_disconnect_file_watchers_removes_refs(self):
        """Test that calling disconnect_file_watchers on the AppSession
        removes references to it so it is eligible to be garbage collected after the
        method is called.
        """
        session = _create_test_session()

        # Various listeners should have references to session file/pages/secrets changed
        # handlers.
        assert len(gc.get_referrers(session)) > 0

        session.disconnect_file_watchers()

        # Run the gc to ensure that we don't count refs to session from an object that
        # would have been garbage collected along with the session. We run the gc a few
        # times for good measure as otherwise we've previously seen weirdness in CI
        # where this test would fail for certain Python versions (exact reasons
        # unknown), so it seems like the first gc sweep may not always pick up the
        # session.
        gc.collect(2)
        gc.collect(2)
        gc.collect(2)

        assert len(gc.get_referrers(session)) == 0

    @patch("streamlit.runtime.app_session.AppSession._enqueue_forward_msg")
    def test_handle_file_urls_request(self, mock_enqueue):
        session = _create_test_session()

        upload_file_urls = [
            UploadFileUrlInfo(
                file_id="file_1",
                upload_url="upload_file_url_1",
                delete_url="delete_file_url_1",
            ),
            UploadFileUrlInfo(
                file_id="file_2",
                upload_url="upload_file_url_2",
                delete_url="delete_file_url_2",
            ),
            UploadFileUrlInfo(
                file_id="file_3",
                upload_url="upload_file_url_3",
                delete_url="delete_file_url_3",
            ),
        ]
        session._uploaded_file_mgr.get_upload_urls.return_value = upload_file_urls

        session._handle_file_urls_request(
            FileURLsRequest(
                request_id="my_id",
                file_names=["file_1", "file_2", "file_3"],
                session_id=session.id,
            )
        )

        session._uploaded_file_mgr.get_upload_urls.assert_called_once_with(
            session.id, ["file_1", "file_2", "file_3"]
        )

        expected_msg = ForwardMsg(
            file_urls_response=FileURLsResponse(
                response_id="my_id",
                file_urls=[
                    FileURLs(
                        file_id=url.file_id,
                        upload_url=url.upload_url,
                        delete_url=url.delete_url,
                    )
                    for url in upload_file_urls
                ],
            )
        )

        mock_enqueue.assert_called_once_with(expected_msg)

    def test_manual_rerun_preserves_context_info(self):
        """Test that manual reruns preserve context info."""
        session = _create_test_session()

        # Create a client state with context info (simulating a manual rerun from frontend)
        client_state = ClientState()
        client_state.context_info.timezone = "Europe/Berlin"
        client_state.context_info.locale = "de-DE"
        client_state.query_string = "test_query"
        client_state.page_script_hash = "test_hash"
        client_state.is_auto_rerun = False

        session._create_scriptrunner = MagicMock()
        session.request_rerun(client_state)

        # Verify that _create_scriptrunner was called
        session._create_scriptrunner.assert_called_once()

        # Get the RerunData that was passed to _create_scriptrunner
        rerun_data = session._create_scriptrunner.call_args[0][0]

        # Verify that context_info was preserved
        assert rerun_data.context_info is not None
        assert rerun_data.context_info.timezone == "Europe/Berlin"
        assert rerun_data.context_info.locale == "de-DE"
        assert rerun_data.query_string == "test_query"
        assert rerun_data.page_script_hash == "test_hash"
        assert rerun_data.is_auto_rerun is False

    def test_rerun_without_context_info_passes_none(self) -> None:
        """A client state with no context info reruns without one, not an empty one."""
        session = _create_test_session()
        client_state = ClientState(query_string="a=1")

        session._create_scriptrunner = MagicMock()
        session.request_rerun(client_state)

        rerun_data = session._create_scriptrunner.call_args[0][0]
        assert rerun_data.context_info is None

    @parameterized.expand(
        [
            ("too_long", "foo=" + ("x" * (CLIENT_STATE_QUERY_STRING_MAX_LENGTH + 1))),
            (
                "too_many_fields",
                "&".join(
                    f"key_{idx}=value"
                    for idx in range(CLIENT_STATE_QUERY_STRING_MAX_FIELDS + 1)
                ),
            ),
        ]
    )
    def test_manual_rerun_ignores_unsafe_query_string(
        self, _name: str, query_string: str
    ):
        """Test manual reruns drop query strings that exceed safe limits."""
        session = _create_test_session()
        self.addCleanup(session.shutdown)

        client_state = ClientState()
        client_state.query_string = query_string

        session._create_scriptrunner = MagicMock()
        session.request_rerun(client_state)

        rerun_data = session._create_scriptrunner.call_args[0][0]
        assert rerun_data.query_string == ""

    def test_context_info_preserved_in_client_state_on_shutdown(self):
        """Test that context_info is preserved in client_state during SHUTDOWN event."""
        session = _create_test_session()

        # Set up initial context info in client state
        session._client_state.context_info.timezone = "America/New_York"
        session._client_state.context_info.locale = "en-US"
        session._client_state.query_string = "initial_query"
        session._client_state.page_script_hash = "initial_hash"

        # Create a mock ScriptRunner and simulate SHUTDOWN event
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner

        # Create client state with context info (as would be sent in SHUTDOWN event)
        shutdown_client_state = ClientState()
        shutdown_client_state.context_info.timezone = "Europe/London"
        shutdown_client_state.context_info.locale = "en-GB"
        shutdown_client_state.query_string = "shutdown_query"
        shutdown_client_state.page_script_hash = "shutdown_hash"

        with patch(
            "streamlit.runtime.app_session.asyncio.get_running_loop",
            return_value=session._event_loop,
        ):
            session._handle_scriptrunner_event_on_event_loop(
                sender=mock_scriptrunner,
                event=ScriptRunnerEvent.SHUTDOWN,
                client_state=shutdown_client_state,
            )

        # Verify that the client state was updated with the shutdown data
        assert session._client_state.context_info.timezone == "Europe/London"
        assert session._client_state.context_info.locale == "en-GB"
        assert session._client_state.query_string == "shutdown_query"
        assert session._client_state.page_script_hash == "shutdown_hash"

    def test_clear_session_caches(self) -> None:
        """Tests clear_session_caches."""

        test_session = _create_test_session()

        _finalize_leftover_sessions()

        with patch.object(app_session, "caching") as mock_caching:
            test_session.clear_session_caches()

        mock_caching.clear_session_data_cache.assert_called_with(test_session.id)
        mock_caching.clear_session_resource_cache.assert_called_with(test_session.id)


def _mock_get_options_for_section(
    overrides: dict[str, Any] | None = None,
) -> Callable[..., Any]:
    """Mock config.get_options_for_section for testing.

    Expected override structure:
        {
            "sidebar": {...},        # Options for theme.sidebar
            "light": {               # Options for theme.light
                "sidebar": {...},    # Options for theme.light.sidebar
                ...other options...
            },
            "dark": {                # Options for theme.dark
                "sidebar": {...},    # Options for theme.dark.sidebar
                ...other options...
            },
            ...other theme options...
        }
    """
    if not overrides:
        overrides = {}

    # Default options for sections (excluding main theme which has unique options like base)
    section_default_opts = {
        "backgroundColor": "white",
        "baseRadius": "1.2rem",
        "buttonRadius": "medium",
        "paddingTop": "1rem",
        "paddingBottom": "2rem",
        "borderColor": "#ff0000",
        "dataframeBorderColor": "#280f63",
        "codeFont": "Monaspace Argon",
        "codeFontSize": "12px",
        "codeFontWeight": 500,
        "font": "Inter",
        "headingFont": "Inter Bold",
        "headingFontSizes": ["2.125rem", "2rem", "1.875rem"],
        "headingFontWeights": [700, 700, 600],
        "linkColor": "#2EC163",
        "linkUnderline": False,
        "primaryColor": "red",
        "secondaryBackgroundColor": "blue",
        "showWidgetBorder": True,
        "textColor": "black",
        "codeBackgroundColor": "blue",
        "dataframeHeaderBackgroundColor": "purple",
        "dataframeHeaderTextColor": "white",
        "redColor": "red",
        "orangeColor": "orange",
        "yellowColor": "yellow",
        "blueColor": "blue",
        "greenColor": "green",
        "violetColor": "violet",
        "grayColor": "gray",
        "redBackgroundColor": "#ff8c8c",
        "orangeBackgroundColor": "#ffd16a",
        "yellowBackgroundColor": "#ffff59",
        "blueBackgroundColor": "#60b4ff",
        "greenBackgroundColor": "#5ce488",
        "violetBackgroundColor": "#b27eff",
        "grayBackgroundColor": "#bfc5d3",
        "redTextColor": "#ffabab",
        "orangeTextColor": "#ffe08e",
        "yellowTextColor": "#ffff7d",
        "blueTextColor": "#83c9ff",
        "greenTextColor": "#7defa1",
        "violetTextColor": "#c89dff",
        "grayTextColor": "#d5dae5",
        "codeTextColor": "#7defa1",
    }

    # Main theme options (includes unique options like base, baseFontSize, etc.)
    theme_default_opts = {
        "backgroundColor": "white",
        "base": "dark",
        "baseFontSize": 14,
        "baseFontWeight": 300,
        "baseRadius": "1.2rem",
        "buttonRadius": "medium",
        "paddingTop": "1.5rem",
        "paddingBottom": "3rem",
        "borderColor": "#ff0000",
        "dataframeBorderColor": "#280f63",
        "codeFont": "Monaspace Argon",
        "codeFontSize": "12px",
        "codeFontWeight": 300,
        "headingFontSizes": [
            "2.875rem",
            "2.75rem",
            "2rem",
            "1.75rem",
            "1.5rem",
            "1.25rem",
        ],
        "headingFontWeights": [700, 700, 600, 600],
        "font": "Inter",
        "fontFaces": [
            {
                "family": "Inter Bold",
                "url": "https://raw.githubusercontent.com/rsms/inter/refs/heads/master/docs/font-files/Inter-Bold.woff2",
            },
            {
                "family": "Inter",
                "url": "https://raw.githubusercontent.com/rsms/inter/refs/heads/master/docs/font-files/Inter-Regular.woff2",
                "weight_range": "400",
            },
            {
                "family": "Monaspace Argon",
                "url": "https://raw.githubusercontent.com/githubnext/monaspace/052b3c4eb409e7f026edf5f0609de4ff54db7e23/fonts/Web%20Fonts/Static%20Web%20Fonts/Monaspace%20Argon/MonaspaceArgon-Regular.woff2",
                "weight_range": "400",
            },
        ],
        "headingFont": "Inter Bold",
        "linkColor": "#2EC163",
        "linkUnderline": False,
        "primaryColor": "coral",
        "secondaryBackgroundColor": "blue",
        "showWidgetBorder": True,
        "showSidebarBorder": True,
        "textColor": "black",
        "codeTextColor": "#09ab3b",
        "codeBackgroundColor": "blue",
        "dataframeHeaderBackgroundColor": "purple",
        "dataframeHeaderTextColor": "white",
        "chartCategoricalColors": [
            "#7fc97f",
            "#beaed4",
            "#fdc086",
            "#ffff99",
            "#386cb0",
            "#f0027f",
            "#bf5b17",
            "#666666",
        ],
        "chartSequentialColors": [
            "#dffde9",
            "#c0fcd3",
            "#9ef6bb",
            "#7defa1",
            "#5ce488",
            "#3dd56d",
            "#21c354",
            "#09ab3b",
            "#158237",
            "#177233",
        ],
        "chartDivergingColors": [
            "#7d353b",
            "#bd4043",
            "#ff4b4b",
            "#ff8c8c",
            "#ffc7c7",
            "#a6dcff",
            "#60b4ff",
            "#1c83e1",
            "#0054a3",
            "#004280",
        ],
        "redColor": "#7d353b",
        "orangeColor": "#d95a00",
        "yellowColor": "#916e10",
        "blueColor": "#004280",
        "greenColor": "#177233",
        "violetColor": "#3f3163",
        "grayColor": "#0e1117",
        "redBackgroundColor": "#ff4b4b",
        "orangeBackgroundColor": "#ffa421",
        "yellowBackgroundColor": "#ffe312",
        "blueBackgroundColor": "#1c83e1",
        "greenBackgroundColor": "#21c354",
        "violetBackgroundColor": "#803df5",
        "grayBackgroundColor": "#808495",
        "redTextColor": "#ffabab",
        "orangeTextColor": "#ffe08e",
        "yellowTextColor": "#ffff7d",
        "blueTextColor": "#83c9ff",
        "greenTextColor": "#7defa1",
        "violetTextColor": "#c89dff",
        "grayTextColor": "#d5dae5",
    }

    def _apply_overrides(base: dict, overrides_dict: dict, exclude_keys: set) -> dict:
        """Apply overrides to base dict, excluding specified keys."""
        result = base.copy()
        for k, v in overrides_dict.items():
            if k not in exclude_keys:
                result[k] = v
        return result

    def get_options_for_section(section: str) -> dict:
        if section == "theme":
            # Apply root-level overrides, excluding nested sections
            return _apply_overrides(
                theme_default_opts, overrides, {"sidebar", "light", "dark"}
            )

        if section == "theme.sidebar":
            # Apply sidebar overrides if present
            return _apply_overrides(
                section_default_opts, overrides.get("sidebar", {}), set()
            )

        if section == "theme.light":
            # Apply light overrides, excluding nested sidebar
            return _apply_overrides(
                section_default_opts, overrides.get("light", {}), {"sidebar"}
            )

        if section == "theme.dark":
            # Apply dark overrides, excluding nested sidebar
            return _apply_overrides(
                section_default_opts, overrides.get("dark", {}), {"sidebar"}
            )

        if section == "theme.light.sidebar":
            # Apply light.sidebar overrides if present
            light_sidebar = overrides.get("light", {}).get("sidebar", {})
            return _apply_overrides(section_default_opts, light_sidebar, set())

        if section == "theme.dark.sidebar":
            # Apply dark.sidebar overrides if present
            dark_sidebar = overrides.get("dark", {}).get("sidebar", {})
            return _apply_overrides(section_default_opts, dark_sidebar, set())

        # Fallback to real config for any other sections
        return config.get_options_for_section(section)

    return get_options_for_section


class AppSessionScriptEventTest(unittest.IsolatedAsyncioTestCase):
    """Tests for AppSession's ScriptRunner event handling."""

    @patch(
        "streamlit.runtime.app_session.config.get_options_for_section",
        MagicMock(side_effect=_mock_get_options_for_section()),
    )
    @patch.object(
        PagesManager,
        "get_pages",
        MagicMock(
            return_value={
                "hash1": {"page_name": "page_1", "icon": "", "script_path": "script1"},
                "hash2": {
                    "page_name": "page_2",
                    "icon": "🎉",
                    "script_path": "script2",
                },
            }
        ),
    )
    async def test_enqueue_new_session_message(self):
        """The SCRIPT_STARTED event should enqueue a 'new_session' message."""
        session = _create_test_session(asyncio.get_running_loop())

        orig_ctx = get_script_run_ctx()
        ctx = ScriptRunContext(
            session_id="TestSessionID",
            _enqueue=session._enqueue_forward_msg,
            query_string="",
            session_state=MagicMock(),
            uploaded_file_mgr=MagicMock(),
            main_script_path="",
            user_info={"email": "test@example.com"},
            fragment_storage=MemoryFragmentStorage(),
            pages_manager=PagesManager(""),
        )
        add_script_run_ctx(ctx=ctx)

        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        session._clear_queue = MagicMock()

        run_descriptor = RunDescriptor(script_run_id="mock_scriptrun_id")

        # Send a mock SCRIPT_STARTED event.
        session._on_scriptrunner_event(
            sender=mock_scriptrunner,
            event=ScriptRunnerEvent.SCRIPT_STARTED,
            page_script_hash="",
            run_descriptor=run_descriptor,
        )

        # Yield to let the AppSession's callbacks run.
        await asyncio.sleep(0)

        sent_messages = session._browser_queue._queue
        assert len(sent_messages) == 2  # NewApp and SessionState messages
        session._clear_queue.assert_called_once()

        assert RunDescriptor.from_metadata(sent_messages[0].metadata) == run_descriptor

        # Note that we're purposefully not very thoroughly testing new_session
        # fields below to avoid getting to the point where we're just
        # duplicating code in tests.
        new_session_msg = sent_messages[0].new_session

        assert new_session_msg.HasField("config")
        assert (
            config.get_option("server.allowRunOnSave")
            == new_session_msg.config.allow_run_on_save
        )

        assert new_session_msg.HasField("custom_theme")
        assert new_session_msg.custom_theme.text_color == "black"

        init_msg = new_session_msg.initialize
        assert init_msg.HasField("user_info")

        assert list(new_session_msg.app_pages) == [
            AppPage(
                page_script_hash="hash1",
                page_name="page 1",
                icon="",
                url_pathname="page_1",
            ),
            AppPage(
                page_script_hash="hash2",
                page_name="page 2",
                icon="🎉",
                url_pathname="page_2",
            ),
        ]

        add_script_run_ctx(ctx=orig_ctx)

    async def test_new_session_message_includes_fragment_ids(self):
        session = _create_test_session(asyncio.get_running_loop())

        orig_ctx = get_script_run_ctx()
        ctx = ScriptRunContext(
            session_id="TestSessionID",
            _enqueue=session._enqueue_forward_msg,
            query_string="",
            session_state=MagicMock(),
            uploaded_file_mgr=MagicMock(),
            main_script_path="",
            user_info={"email": "test@example.com"},
            fragment_storage=MemoryFragmentStorage(),
            pages_manager=PagesManager(""),
        )
        add_script_run_ctx(ctx=ctx)

        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        session._clear_queue = MagicMock()

        fragment_ids = ["first_fragment_id", "second_fragment_id"]
        run_descriptor = RunDescriptor.create(fragment_ids)

        # Send a mock SCRIPT_STARTED event.
        session._on_scriptrunner_event(
            sender=mock_scriptrunner,
            event=ScriptRunnerEvent.SCRIPT_STARTED,
            page_script_hash="",
            fragment_ids_this_run=fragment_ids,
            run_descriptor=run_descriptor,
        )

        # Yield to let the AppSession's callbacks run.
        await asyncio.sleep(0)

        sent_messages = session._browser_queue._queue
        assert len(sent_messages) == 2  # NewApp and SessionState messages
        session._clear_queue.assert_called_once_with(fragment_ids)

        run_identity = sent_messages[0].metadata.run
        assert run_identity.script_run_id == run_descriptor.script_run_id
        assert list(run_identity.fragment_ids) == fragment_ids
        assert RunDescriptor.from_metadata(sent_messages[0].metadata) == run_descriptor

        add_script_run_ctx(ctx=orig_ctx)

    async def test_updates_page_script_hash_in_client_state_on_script_start(self):
        session = _create_test_session(asyncio.get_running_loop())
        session._client_state.page_script_hash = "some_page_script_hash"

        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        session._clear_queue = MagicMock()

        # Send a mock SCRIPT_STARTED event.
        session._on_scriptrunner_event(
            sender=mock_scriptrunner,
            event=ScriptRunnerEvent.SCRIPT_STARTED,
            page_script_hash="some_other_page_script_hash",
            fragment_ids_this_run=None,
            run_descriptor=RunDescriptor.create(),
        )

        # Yield to let the AppSession's callbacks run.
        await asyncio.sleep(0)

        assert session._client_state.page_script_hash == "some_other_page_script_hash"

    async def test_events_handled_on_event_loop(self):
        """ScriptRunner events should be handled on the main thread only."""
        session = _create_test_session(asyncio.get_running_loop())

        handle_event_spy = MagicMock(
            side_effect=session._handle_scriptrunner_event_on_event_loop
        )
        session._handle_scriptrunner_event_on_event_loop = handle_event_spy

        # Send a ScriptRunner event from another thread
        thread = threading.Thread(
            target=lambda: session._on_scriptrunner_event(
                sender=MagicMock(), event=ScriptRunnerEvent.SCRIPT_STARTED
            )
        )
        thread.start()
        thread.join()

        # _handle_scriptrunner_event_on_event_loop won't have been called
        # yet, because we haven't yielded the eventloop.
        handle_event_spy.assert_not_called()

        # Yield to let the AppSession's callbacks run.
        # _handle_scriptrunner_event_on_event_loop will be called here.
        await asyncio.sleep(0)

        handle_event_spy.assert_called_once()

    def test_on_scriptrunner_event_when_event_loop_closed(self):
        """A late ScriptRunner event after the loop is closed is dropped."""
        loop = asyncio.new_event_loop()
        loop.close()
        session = _create_test_session(loop)
        handle_event = MagicMock()
        session._handle_scriptrunner_event_on_event_loop = handle_event

        session._on_scriptrunner_event(
            sender=MagicMock(),
            event=ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
        )

        handle_event.assert_not_called()

    def test_handle_backmsg_exception_when_event_loop_closed(self):
        """A late backmsg exception after the loop is closed is dropped."""
        loop = asyncio.new_event_loop()
        loop.close()
        session = _create_test_session(loop)
        handle_event = MagicMock()
        enqueue = MagicMock()
        session._handle_scriptrunner_event_on_event_loop = handle_event
        session._enqueue_forward_msg = enqueue

        session.handle_backmsg_exception(RuntimeError("late exception"))

        handle_event.assert_not_called()
        enqueue.assert_not_called()

    def test_call_soon_on_event_loop_reraises_when_loop_open(self):
        """Unexpected RuntimeError from call_soon_threadsafe is not swallowed."""
        loop = MagicMock()
        loop.is_closed.return_value = False
        loop.call_soon_threadsafe.side_effect = RuntimeError("unexpected")
        session = _create_test_session(loop)

        with pytest.raises(RuntimeError, match="unexpected"):
            session._call_soon_on_event_loop(lambda: None)

    async def test_event_handler_asserts_if_called_off_event_loop(self):
        """AppSession._handle_scriptrunner_event_on_event_loop will assert
        if it's called from another event loop (or no event loop).
        """
        event_loop = asyncio.get_running_loop()
        session = _create_test_session(event_loop)

        # Pretend we're calling this function from a thread with another event_loop.
        with (
            patch(
                "streamlit.runtime.app_session.asyncio.get_running_loop",
                return_value=MagicMock(),
            ),
            pytest.raises(
                RuntimeError,
                match=r"This function must only be called on the eventloop thread "
                r"the AppSession was created on. This should never happen.",
            ),
        ):
            session._handle_scriptrunner_event_on_event_loop(
                sender=MagicMock(), event=ScriptRunnerEvent.SCRIPT_STARTED
            )

    @patch(
        "streamlit.runtime.app_session.config.get_options_for_section",
        MagicMock(side_effect=_mock_get_options_for_section()),
    )
    @patch(
        "streamlit.runtime.scriptrunner_utils.run_descriptor._generate_scriptrun_id",
        MagicMock(return_value="mock_scriptrun_id"),
    )
    async def test_handle_backmsg_exception(self):
        """handle_backmsg_exception is a bit of a hack. Test that it does
        what it says.
        """
        session = _create_test_session(asyncio.get_running_loop())

        # Create a mocked ForwardMsgQueue that tracks "enqueue" and "clear"
        # function calls together in a list. We'll assert the content
        # and order of these calls.
        forward_msg_queue_events: list[Any] = []
        CLEAR_QUEUE = object()

        mock_queue = MagicMock(spec=ForwardMsgQueue)
        mock_queue.enqueue = MagicMock(
            side_effect=lambda msg: forward_msg_queue_events.append(msg)
        )
        mock_queue.clear = MagicMock(
            side_effect=lambda retain_lifecycle_msgs, fragment_ids_this_run: (
                forward_msg_queue_events.append(CLEAR_QUEUE)
            )
        )

        session._browser_queue = mock_queue

        # Create an exception and have the session handle it.
        FAKE_EXCEPTION = RuntimeError("I am error")
        session.handle_backmsg_exception(FAKE_EXCEPTION)

        # Messages get sent in an eventloop callback, which hasn't had a chance
        # to run yet. Our message queue should be empty.
        assert forward_msg_queue_events == []

        # Run callbacks
        await asyncio.sleep(0)

        # Build our "expected events" list. We need to mock different
        # AppSessionState values for our AppSession to build the list.
        expected_events = []

        with patch.object(session, "_state", new=AppSessionState.APP_IS_RUNNING):
            expected_events.extend(
                [
                    session._create_script_finished_message(
                        ForwardMsg.FINISHED_SUCCESSFULLY
                    ),
                    CLEAR_QUEUE,
                    session._create_new_session_message(
                        page_script_hash="",
                        run_descriptor=RunDescriptor(script_run_id="mock_scriptrun_id"),
                    ),
                    session._create_session_status_changed_message(),
                ]
            )

        with patch.object(session, "_state", new=AppSessionState.APP_NOT_RUNNING):
            expected_events.extend(
                [
                    session._create_script_finished_message(
                        ForwardMsg.FINISHED_SUCCESSFULLY,
                        RunDescriptor(script_run_id="mock_scriptrun_id"),
                    ),
                    session._create_session_status_changed_message(),
                    session._create_exception_message(FAKE_EXCEPTION),
                ]
            )

        assert expected_events == forward_msg_queue_events

    async def test_handle_backmsg_exception_run_identity(self):
        """The synthetic run's new_session and script_finished share one identity.

        The first script_finished ends whatever run was in progress, which
        AppSession cannot attribute, so it carries no run identity.
        """
        session = _create_test_session(asyncio.get_running_loop())
        session._clear_queue = MagicMock()

        session.handle_backmsg_exception(RuntimeError("I am error"))
        await asyncio.sleep(0)

        msgs = session._browser_queue._queue
        finished_msgs = [m for m in msgs if m.WhichOneof("type") == "script_finished"]
        new_session_msgs = [m for m in msgs if m.WhichOneof("type") == "new_session"]
        assert len(finished_msgs) == 2
        assert len(new_session_msgs) == 1

        assert not finished_msgs[0].metadata.HasField("run")
        new_session_run = RunDescriptor.from_metadata(new_session_msgs[0].metadata)
        assert new_session_run is not None
        assert RunDescriptor.from_metadata(finished_msgs[1].metadata) == new_session_run

    @parameterized.expand(
        [
            ("full_run_done", ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS, False),
            (
                "stopped_in_callbacks",
                ScriptRunnerEvent.SCRIPT_STOPPED_IN_CALLBACKS,
                True,
            ),
        ]
    )
    async def test_completed_full_run_clears_incomplete_page(
        self, _name: str, event: ScriptRunnerEvent, expected_incomplete: bool
    ) -> None:
        """Only a full run that ends clears the cut-short flag."""
        session = _create_test_session(asyncio.get_running_loop())
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        session._page_is_incomplete = True

        session._handle_scriptrunner_event_on_event_loop(
            sender=mock_scriptrunner,
            event=event,
            run_descriptor=RunDescriptor.create(None),
        )

        assert session._page_is_incomplete is expected_incomplete

    @parameterized.expand(
        [
            (
                "success",
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ForwardMsg.FINISHED_SUCCESSFULLY,
                (),
            ),
            (
                "fragment_success",
                ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS,
                ForwardMsg.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
                ("outer", "inner"),
            ),
            (
                "compile_error",
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_COMPILE_ERROR,
                ForwardMsg.FINISHED_WITH_COMPILE_ERROR,
                (),
            ),
            (
                "stopped_for_rerun",
                ScriptRunnerEvent.SCRIPT_STOPPED_FOR_RERUN,
                ForwardMsg.FINISHED_EARLY_FOR_RERUN,
                (),
            ),
            (
                "stopped_in_callbacks",
                ScriptRunnerEvent.SCRIPT_STOPPED_IN_CALLBACKS,
                ForwardMsg.FINISHED_IN_CALLBACKS,
                (),
            ),
            (
                "fragment_stopped_in_callbacks",
                ScriptRunnerEvent.SCRIPT_STOPPED_IN_CALLBACKS,
                ForwardMsg.FINISHED_IN_CALLBACKS,
                ("frag",),
            ),
        ]
    )
    async def test_script_finished_carries_run_identity(
        self,
        _name: str,
        event: ScriptRunnerEvent,
        expected_status: ForwardMsg.ScriptFinishedStatus.ValueType,
        fragment_ids: tuple[str, ...],
    ):
        """script_finished's metadata.run is the finish event's run descriptor."""
        session = _create_test_session(asyncio.get_running_loop())
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        run_descriptor = RunDescriptor.create(fragment_ids, rerun_request_id=7)

        session._on_scriptrunner_event(
            sender=mock_scriptrunner,
            event=event,
            exception=RuntimeError("compile error"),
            run_descriptor=run_descriptor,
        )
        await asyncio.sleep(0)

        finished_msgs = [
            m
            for m in session._browser_queue._queue
            if m.WhichOneof("type") == "script_finished"
        ]
        assert len(finished_msgs) == 1
        assert finished_msgs[0].script_finished == expected_status
        assert RunDescriptor.from_metadata(finished_msgs[0].metadata) == run_descriptor

    @parameterized.expand(
        [
            ("dialog_opened", frozenset({"dialog", "chart"}), ["chart", "dialog"]),
            ("nothing_ran", frozenset(), []),
        ]
    )
    async def test_stop_in_callbacks_lists_fragments_run_in_them(
        self,
        _name: str,
        fragment_ids_run: frozenset[str],
        expected_ids: list[str],
    ) -> None:
        """FINISHED_IN_CALLBACKS lists the fragments that ran in the callbacks,
        in a stable order, so clients clean up only those. A finish with none
        carries no delivery.
        """
        session = _create_test_session(asyncio.get_running_loop())
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner

        session._on_scriptrunner_event(
            sender=mock_scriptrunner,
            event=ScriptRunnerEvent.SCRIPT_STOPPED_IN_CALLBACKS,
            run_descriptor=RunDescriptor.create(("frag",)),
            fragment_ids_run_in_callbacks=fragment_ids_run,
        )
        await asyncio.sleep(0)

        (finished,) = [
            m
            for m in session._browser_queue._queue
            if m.WhichOneof("type") == "script_finished"
        ]
        assert finished.script_finished == ForwardMsg.FINISHED_IN_CALLBACKS
        delivery = finished.metadata.delivery
        assert list(delivery.fragment_ids_run_in_callbacks) == expected_ids
        assert finished.metadata.HasField("delivery") is bool(expected_ids)

    async def test_script_finished_without_run_descriptor_has_no_run_identity(self):
        """A finish event without a descriptor yields script_finished without run."""
        session = _create_test_session(asyncio.get_running_loop())
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner

        session._on_scriptrunner_event(
            sender=mock_scriptrunner,
            event=ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
        )
        await asyncio.sleep(0)

        finished_msgs = [
            m
            for m in session._browser_queue._queue
            if m.WhichOneof("type") == "script_finished"
        ]
        assert len(finished_msgs) == 1
        assert finished_msgs[0].script_finished == ForwardMsg.FINISHED_SUCCESSFULLY
        assert not finished_msgs[0].metadata.HasField("run")

    async def test_handle_backmsg_handles_exceptions(self):
        """Exceptions raised in handle_backmsg should be sent to
        handle_backmsg_exception.
        """
        session = _create_test_session(asyncio.get_running_loop())
        with (
            patch.object(
                session, "handle_backmsg_exception"
            ) as handle_backmsg_exception,
            patch.object(
                session, "_handle_clear_cache_request"
            ) as handle_clear_cache_request,
        ):
            error = Exception("explode!")
            handle_clear_cache_request.side_effect = error

            msg = BackMsg()
            msg.clear_cache = True
            session.handle_backmsg(msg)

            handle_clear_cache_request.assert_called_once()
            handle_backmsg_exception.assert_called_once_with(error)

    @parameterized.expand(
        [
            ("full", "boom", "RuntimeError", True),
            (True, "boom", "RuntimeError", True),
            ("true", "boom", "RuntimeError", True),
            ("stacktrace", _GENERIC_UNCAUGHT_EXCEPTION_TEXT, "RuntimeError", True),
            (False, _GENERIC_UNCAUGHT_EXCEPTION_TEXT, "RuntimeError", True),
            ("type", _GENERIC_UNCAUGHT_EXCEPTION_TEXT, "RuntimeError", False),
            ("none", _GENERIC_UNCAUGHT_EXCEPTION_TEXT, "", False),
        ]
    )
    async def test_handle_backmsg_exception_redacts_per_show_error_details(
        self,
        show_error_details: str | bool,
        expected_message: str,
        expected_type: str,
        expect_stack_trace: bool,
    ):
        """Test that client.showErrorDetails redacts the Exception ForwardMsg
        that a BackMsg failure produces.
        """
        session = _create_test_session(asyncio.get_running_loop())

        enqueued_msgs: list[ForwardMsg] = []
        mock_queue = MagicMock(spec=ForwardMsgQueue)
        mock_queue.enqueue = MagicMock(side_effect=enqueued_msgs.append)
        session._browser_queue = mock_queue

        with patch_config_options({"client.showErrorDetails": show_error_details}):
            # Raise the error inside handle_backmsg. The traceback then contains
            # Streamlit-internal frames, as it does in production.
            with patch.object(
                session,
                "_handle_clear_cache_request",
                side_effect=RuntimeError("boom"),
            ):
                msg = BackMsg()
                msg.clear_cache = True
                session.handle_backmsg(msg)

            # An eventloop callback enqueues the Exception ForwardMsg.
            await asyncio.sleep(0)

        exception_msgs = [
            msg
            for msg in enqueued_msgs
            if msg.WhichOneof("type") == "delta"
            and msg.delta.new_element.WhichOneof("type") == "exception"
        ]
        assert len(exception_msgs) == 1
        exception_proto = exception_msgs[0].delta.new_element.exception

        assert exception_proto.message == expected_message
        assert exception_proto.type == expected_type
        assert bool(exception_proto.stack_trace) == expect_stack_trace

        # No other field of the payload leaks the error.
        serialized = exception_msgs[0].SerializeToString()
        if expected_message != "boom":
            assert b"boom" not in serialized
        if not expect_stack_trace:
            assert b"app_session.py" not in serialized

    @patch("streamlit.runtime.app_session._LOGGER")
    async def test_handles_app_heartbeat_backmsg(self, patched_logger):
        session = _create_test_session(asyncio.get_running_loop())
        with (
            patch.object(
                session, "handle_backmsg_exception"
            ) as handle_backmsg_exception,
            patch.object(
                session, "_handle_app_heartbeat_request"
            ) as handle_app_heartbeat_request,
        ):
            msg = BackMsg()
            msg.app_heartbeat = True
            session.handle_backmsg(msg)

            handle_app_heartbeat_request.assert_called_once()
            handle_backmsg_exception.assert_not_called()
            patched_logger.warning.assert_not_called()

    async def test_app_heartbeat_sends_ack(self) -> None:
        """Test that _handle_app_heartbeat_request sends a heartbeat_ack ForwardMsg."""
        session = _create_test_session(asyncio.get_running_loop())
        with patch.object(session, "_enqueue_forward_msg") as enqueue_mock:
            session._handle_app_heartbeat_request()

            # Verify that a ForwardMsg with heartbeat_ack was enqueued
            enqueue_mock.assert_called_once()
            msg = enqueue_mock.call_args[0][0]
            assert isinstance(msg, ForwardMsg)
            assert msg.heartbeat_ack is True
            # Verify it's not some other message type
            assert msg.WhichOneof("type") == "heartbeat_ack"

    async def test_event_handler_raises_error_if_page_hash_none_on_script_started(
        self,
    ):
        """Test that _handle_scriptrunner_event_on_event_loop raises RuntimeError
        if page_script_hash is None when event is SCRIPT_STARTED.
        """
        session = _create_test_session(asyncio.get_running_loop())
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner

        with pytest.raises(
            RuntimeError,
            match=r"page_script_hash must be set for the SCRIPT_STARTED event. This should never happen.",
        ):
            session._handle_scriptrunner_event_on_event_loop(
                sender=mock_scriptrunner,
                event=ScriptRunnerEvent.SCRIPT_STARTED,
                page_script_hash=None,  # This is the condition we're testing
            )

    async def test_event_handler_raises_error_if_run_descriptor_none_on_script_started(
        self,
    ):
        """Test that _handle_scriptrunner_event_on_event_loop raises RuntimeError
        if run_descriptor is None when event is SCRIPT_STARTED.
        """
        session = _create_test_session(asyncio.get_running_loop())
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        session._clear_queue = MagicMock()

        with pytest.raises(
            RuntimeError,
            match=r"run_descriptor must be set for the SCRIPT_STARTED event. This should never happen.",
        ):
            session._handle_scriptrunner_event_on_event_loop(
                sender=mock_scriptrunner,
                event=ScriptRunnerEvent.SCRIPT_STARTED,
                page_script_hash="",
                run_descriptor=None,  # This is the condition we're testing
            )

        session._clear_queue.assert_not_called()
        assert len(session._browser_queue._queue) == 0

    async def test_event_handler_raises_error_if_exception_none_on_compile_error(
        self,
    ):
        """Test that _handle_scriptrunner_event_on_event_loop raises RuntimeError
        if exception is None when event is SCRIPT_STOPPED_WITH_COMPILE_ERROR.
        """
        session = _create_test_session(asyncio.get_running_loop())
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner

        with pytest.raises(
            RuntimeError,
            match=r"exception must be set for the SCRIPT_STOPPED_WITH_COMPILE_ERROR event. This should never happen.",
        ):
            session._handle_scriptrunner_event_on_event_loop(
                sender=mock_scriptrunner,
                event=ScriptRunnerEvent.SCRIPT_STOPPED_WITH_COMPILE_ERROR,
                exception=None,  # This is the condition we're testing
            )

    async def test_shutdown_without_client_state_preserves_existing_state(self):
        """An early runner failure clears lifecycle state without fabricating data."""
        session = _create_test_session(asyncio.get_running_loop())
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner
        original_client_state = session._client_state

        try:
            session._handle_scriptrunner_event_on_event_loop(
                sender=mock_scriptrunner,
                event=ScriptRunnerEvent.SHUTDOWN,
                client_state=None,
            )
            # Runner replacement SHUTDOWN must not close the session-owned loop.
            assert not session._script_event_loop.is_closed()
        finally:
            session._script_event_loop.close()

        assert session._scriptrunner is None
        assert session._client_state is original_client_state

    async def test_event_handler_raises_error_if_forward_msg_none_on_enqueue(
        self,
    ):
        """Test that _handle_scriptrunner_event_on_event_loop raises RuntimeError
        if forward_msg is None when event is ENQUEUE_FORWARD_MSG.
        """
        session = _create_test_session(asyncio.get_running_loop())
        mock_scriptrunner = MagicMock(spec=ScriptRunner)
        session._scriptrunner = mock_scriptrunner

        with pytest.raises(
            RuntimeError,
            match=r"null forward_msg in ENQUEUE_FORWARD_MSG event. This should never happen.",
        ):
            session._handle_scriptrunner_event_on_event_loop(
                sender=mock_scriptrunner,
                event=ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,
                forward_msg=None,  # This is the condition we're testing
            )

    @patch.object(PagesManager, "get_pages", MagicMock(return_value={}))
    async def test_sessions_share_module_path_scan_across_reconnects(self):
        """Sessions and reconnects scan a module's paths once but watch it separately."""
        local_sources_watcher._watchable_module_paths.clear()
        self.addCleanup(local_sources_watcher._watchable_module_paths.clear)

        def finish_script_run(session: AppSession) -> None:
            session._scriptrunner = MagicMock(spec=ScriptRunner)
            session._handle_scriptrunner_event_on_event_loop(
                sender=session._scriptrunner,
                event=ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
            )

        with (
            patch_config_options({"server.fileWatcherType": "poll"}),
            patch.dict(sys.modules, {dummy_module.__name__: dummy_module}),
            patch(
                "streamlit.watcher.local_sources_watcher.PathWatcher"
            ) as mock_path_watcher,
            patch.object(
                local_sources_watcher,
                "get_module_paths",
                wraps=local_sources_watcher.get_module_paths,
            ) as scan,
        ):
            sessions = [
                AppSession(
                    script_data=ScriptData(_WATCHER_TEST_SCRIPT_PATH, is_hello=False),
                    uploaded_file_manager=MagicMock(spec=UploadedFileManager),
                    script_cache=MagicMock(),
                    message_enqueued_callback=None,
                    user_info={"email": "test@example.com"},
                )
                for _ in range(2)
            ]
            try:
                for session in sessions:
                    finish_script_run(session)
                reconnected = sessions[1]
                reconnected.disconnect_file_watchers()
                reconnected.register_file_watchers()
                finish_script_run(reconnected)
            finally:
                for session in sessions:
                    # Clear the mock ScriptRunner so shutdown() closes
                    # _script_event_loop immediately instead of waiting for a
                    # SHUTDOWN runner event.
                    session._scriptrunner = None
                    session.shutdown()

        watchers = [
            c.args[1].__self__
            for c in mock_path_watcher.call_args_list
            if c.args[0] == _DUMMY_MODULE_FILE
        ]
        assert len(watchers) == 3
        assert len({id(watcher) for watcher in watchers}) == 3
        assert [c.args for c in scan.call_args_list if c.args[0] is dummy_module] == [
            (dummy_module,)
        ]


class PopulateCustomThemeMsgTest(unittest.TestCase):
    @patch("streamlit.runtime.app_session.config")
    def test_no_custom_theme_prop_if_no_theme(self, patched_config):
        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(
                {
                    "backgroundColor": None,
                    "base": None,
                    "baseFontSize": None,
                    "baseFontWeight": None,
                    "baseRadius": None,
                    "buttonRadius": None,
                    "paddingTop": None,
                    "paddingBottom": None,
                    "borderColor": None,
                    "dataframeBorderColor": None,
                    "codeFont": None,
                    "codeFontSize": None,
                    "codeFontWeight": None,
                    "font": None,
                    "fontFaces": None,
                    "headingFont": None,
                    "headingFontSizes": None,
                    "headingFontWeights": None,
                    "linkColor": None,
                    "linkUnderline": None,
                    "primaryColor": None,
                    "secondaryBackgroundColor": None,
                    "showWidgetBorder": None,
                    "showSidebarBorder": None,
                    "textColor": None,
                    "sidebar": None,
                    "codeTextColor": None,
                    "codeBackgroundColor": None,
                    "dataframeHeaderBackgroundColor": None,
                    "dataframeHeaderTextColor": None,
                    "chartCategoricalColors": None,
                    "chartSequentialColors": None,
                    "chartDivergingColors": None,
                    "redColor": None,
                    "orangeColor": None,
                    "yellowColor": None,
                    "blueColor": None,
                    "greenColor": None,
                    "violetColor": None,
                    "grayColor": None,
                    "redBackgroundColor": None,
                    "orangeBackgroundColor": None,
                    "yellowBackgroundColor": None,
                    "blueBackgroundColor": None,
                    "greenBackgroundColor": None,
                    "violetBackgroundColor": None,
                    "grayBackgroundColor": None,
                    "redTextColor": None,
                    "orangeTextColor": None,
                    "yellowTextColor": None,
                    "blueTextColor": None,
                    "greenTextColor": None,
                    "violetTextColor": None,
                    "grayTextColor": None,
                }
            )
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(new_session_msg.custom_theme)

        assert not new_session_msg.HasField("custom_theme")

    @patch("streamlit.runtime.app_session.config")
    def test_can_specify_false_options(self, patched_config):
        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(
                {
                    "backgroundColor": None,
                    "base": None,
                    "baseFontSize": None,
                    "baseFontWeight": None,
                    "baseRadius": None,
                    "buttonRadius": None,
                    "paddingTop": None,
                    "paddingBottom": None,
                    "borderColor": None,
                    "dataframeBorderColor": None,
                    "codeFont": None,
                    "codeFontSize": None,
                    "codeFontWeight": None,
                    "font": None,
                    "fontFaces": None,
                    "headingFont": None,
                    "headingFontSizes": None,
                    "headingFontWeights": None,
                    "linkColor": None,
                    "linkUnderline": None,
                    "primaryColor": None,
                    "secondaryBackgroundColor": None,
                    "showWidgetBorder": False,
                    "showSidebarBorder": None,
                    "textColor": None,
                    "sidebar": None,
                    "codeTextColor": None,
                    "codeBackgroundColor": None,
                    "dataframeHeaderBackgroundColor": None,
                    "dataframeHeaderTextColor": None,
                    "chartCategoricalColors": None,
                    "chartSequentialColors": None,
                    "chartDivergingColors": None,
                    "redColor": None,
                    "orangeColor": None,
                    "yellowColor": None,
                    "blueColor": None,
                    "greenColor": None,
                    "violetColor": None,
                    "grayColor": None,
                    "redBackgroundColor": None,
                    "orangeBackgroundColor": None,
                    "yellowBackgroundColor": None,
                    "blueBackgroundColor": None,
                    "greenBackgroundColor": None,
                    "violetBackgroundColor": None,
                    "grayBackgroundColor": None,
                    "redTextColor": None,
                    "orangeTextColor": None,
                    "yellowTextColor": None,
                    "blueTextColor": None,
                    "greenTextColor": None,
                    "violetTextColor": None,
                    "grayTextColor": None,
                }
            )
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(new_session_msg.custom_theme)

        assert new_session_msg.HasField("custom_theme")
        assert new_session_msg.custom_theme.show_widget_border is False

    @patch("streamlit.runtime.app_session.config")
    def test_can_specify_some_options(self, patched_config):
        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(
                {
                    # base and primaryColor are not set to None, since we want to
                    # test here if we can set only a few selected options.
                    "backgroundColor": None,
                    "baseRadius": None,
                    "buttonRadius": None,
                    "paddingTop": None,
                    "paddingBottom": None,
                    "baseFontSize": None,
                    "baseFontWeight": None,
                    "borderColor": None,
                    "dataframeBorderColor": None,
                    "codeFont": None,
                    "codeFontSize": None,
                    "codeFontWeight": None,
                    "headingFontSizes": None,
                    "headingFontWeights": None,
                    "font": None,
                    "fontFaces": None,
                    "headingFont": None,
                    "linkColor": None,
                    "linkUnderline": None,
                    "secondaryBackgroundColor": None,
                    "showWidgetBorder": None,
                    "showSidebarBorder": None,
                    "textColor": None,
                    "codeTextColor": None,
                    "codeBackgroundColor": None,
                    "dataframeHeaderBackgroundColor": None,
                    "dataframeHeaderTextColor": None,
                    "chartCategoricalColors": None,
                    "chartSequentialColors": None,
                    "chartDivergingColors": None,
                    "redColor": None,
                    "orangeColor": None,
                    "yellowColor": None,
                    "blueColor": None,
                    "greenColor": None,
                    "violetColor": None,
                    "grayColor": None,
                    "redBackgroundColor": None,
                    "orangeBackgroundColor": None,
                    "yellowBackgroundColor": None,
                    "blueBackgroundColor": None,
                    "greenBackgroundColor": None,
                    "violetBackgroundColor": None,
                    "grayBackgroundColor": None,
                    "redTextColor": None,
                    "orangeTextColor": None,
                    "yellowTextColor": None,
                    "blueTextColor": None,
                    "greenTextColor": None,
                    "violetTextColor": None,
                    "grayTextColor": None,
                    "sidebar": {
                        # primaryColor not set to None
                        "backgroundColor": None,
                        "baseRadius": None,
                        "buttonRadius": None,
                        "paddingTop": None,
                        "paddingBottom": None,
                        "borderColor": None,
                        "dataframeBorderColor": None,
                        "codeFont": None,
                        "codeFontSize": None,
                        "codeFontWeight": None,
                        "font": None,
                        "headingFont": None,
                        "headingFontSizes": None,
                        "headingFontWeights": None,
                        "linkColor": None,
                        "linkUnderline": None,
                        "secondaryBackgroundColor": None,
                        "showWidgetBorder": None,
                        "textColor": None,
                        "codeTextColor": None,
                        "codeBackgroundColor": None,
                        "dataframeHeaderBackgroundColor": None,
                        "dataframeHeaderTextColor": None,
                        "redColor": None,
                        "orangeColor": None,
                        "yellowColor": None,
                        "blueColor": None,
                        "greenColor": None,
                        "violetColor": None,
                        "grayColor": None,
                        "redBackgroundColor": None,
                        "orangeBackgroundColor": None,
                        "yellowBackgroundColor": None,
                        "blueBackgroundColor": None,
                        "greenBackgroundColor": None,
                        "violetBackgroundColor": None,
                        "grayBackgroundColor": None,
                        "redTextColor": None,
                        "orangeTextColor": None,
                        "yellowTextColor": None,
                        "blueTextColor": None,
                        "greenTextColor": None,
                        "violetTextColor": None,
                        "grayTextColor": None,
                    },
                }
            )
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(new_session_msg.custom_theme)

        assert new_session_msg.HasField("custom_theme")
        assert new_session_msg.custom_theme.primary_color == "coral"
        # In proto3, primitive fields are technically always required and are
        # set to the type's zero value when undefined.
        assert new_session_msg.custom_theme.background_color == ""
        assert new_session_msg.custom_theme.heading_font == ""
        assert new_session_msg.custom_theme.code_font == ""
        # The value from `theme.font` will be placed in body_font since
        # font field uses a deprecated enum:
        assert new_session_msg.custom_theme.body_font == ""
        assert not new_session_msg.custom_theme.font_faces

        # Fields that are marked as optional in proto:
        assert not new_session_msg.custom_theme.HasField("base_radius")
        assert not new_session_msg.custom_theme.HasField("button_radius")
        assert not new_session_msg.custom_theme.HasField("padding_top")
        assert not new_session_msg.custom_theme.HasField("padding_bottom")
        assert not new_session_msg.custom_theme.HasField("border_color")
        assert not new_session_msg.custom_theme.HasField("dataframe_border_color")
        assert not new_session_msg.custom_theme.HasField("show_widget_border")
        assert not new_session_msg.custom_theme.HasField("link_color")
        assert not new_session_msg.custom_theme.HasField("link_underline")
        assert not new_session_msg.custom_theme.HasField("base_font_size")
        assert not new_session_msg.custom_theme.HasField("base_font_weight")
        assert not new_session_msg.custom_theme.HasField("code_font_size")
        assert not new_session_msg.custom_theme.HasField("code_font_weight")
        assert not new_session_msg.custom_theme.HasField("show_sidebar_border")
        assert not new_session_msg.custom_theme.HasField("code_background_color")
        assert not new_session_msg.custom_theme.HasField(
            "dataframe_header_background_color"
        )
        assert not new_session_msg.custom_theme.HasField("dataframe_header_text_color")
        assert not new_session_msg.custom_theme.HasField("red_color")
        assert not new_session_msg.custom_theme.HasField("orange_color")
        assert not new_session_msg.custom_theme.HasField("yellow_color")
        assert not new_session_msg.custom_theme.HasField("blue_color")
        assert not new_session_msg.custom_theme.HasField("green_color")
        assert not new_session_msg.custom_theme.HasField("violet_color")
        assert not new_session_msg.custom_theme.HasField("gray_color")

        # Fields that are marked as repeated in proto:
        assert not new_session_msg.custom_theme.heading_font_sizes
        assert not new_session_msg.custom_theme.heading_font_weights
        assert not new_session_msg.custom_theme.chart_categorical_colors
        assert not new_session_msg.custom_theme.chart_sequential_colors
        assert not new_session_msg.custom_theme.chart_diverging_colors

        app_session._populate_theme_msg(
            new_session_msg.custom_theme.sidebar,
            "theme.sidebar",
        )

        assert new_session_msg.custom_theme.HasField("sidebar")
        assert new_session_msg.custom_theme.sidebar.primary_color == "red"
        assert new_session_msg.custom_theme.sidebar.background_color == ""
        assert new_session_msg.custom_theme.sidebar.heading_font == ""
        assert new_session_msg.custom_theme.sidebar.code_font == ""
        assert new_session_msg.custom_theme.sidebar.body_font == ""

        # Fields that are marked as optional in proto:
        assert not new_session_msg.custom_theme.sidebar.HasField("base_radius")
        assert not new_session_msg.custom_theme.sidebar.HasField("button_radius")
        assert not new_session_msg.custom_theme.sidebar.HasField("padding_top")
        assert not new_session_msg.custom_theme.sidebar.HasField("padding_bottom")
        assert not new_session_msg.custom_theme.sidebar.HasField("border_color")
        assert not new_session_msg.custom_theme.sidebar.HasField(
            "dataframe_border_color"
        )
        assert not new_session_msg.custom_theme.sidebar.HasField("show_widget_border")
        assert not new_session_msg.custom_theme.sidebar.HasField("link_color")
        assert not new_session_msg.custom_theme.sidebar.HasField("link_underline")
        assert not new_session_msg.custom_theme.sidebar.HasField("base_font_size")
        assert not new_session_msg.custom_theme.sidebar.HasField("base_font_weight")
        assert not new_session_msg.custom_theme.sidebar.HasField("code_font_size")
        assert not new_session_msg.custom_theme.sidebar.HasField("code_font_weight")
        assert not new_session_msg.custom_theme.sidebar.HasField("show_sidebar_border")
        assert not new_session_msg.custom_theme.sidebar.HasField(
            "code_background_color"
        )
        assert not new_session_msg.custom_theme.sidebar.HasField(
            "dataframe_header_background_color"
        )
        assert not new_session_msg.custom_theme.sidebar.HasField(
            "dataframe_header_text_color"
        )
        assert not new_session_msg.custom_theme.sidebar.HasField("red_color")
        assert not new_session_msg.custom_theme.sidebar.HasField("orange_color")
        assert not new_session_msg.custom_theme.sidebar.HasField("yellow_color")
        assert not new_session_msg.custom_theme.sidebar.HasField("blue_color")
        assert not new_session_msg.custom_theme.sidebar.HasField("green_color")
        assert not new_session_msg.custom_theme.sidebar.HasField("violet_color")
        assert not new_session_msg.custom_theme.sidebar.HasField("gray_color")

        # Fields that are marked as repeated in proto:
        assert not new_session_msg.custom_theme.sidebar.heading_font_sizes
        assert not new_session_msg.custom_theme.sidebar.heading_font_weights
        assert not new_session_msg.custom_theme.sidebar.chart_categorical_colors
        assert not new_session_msg.custom_theme.sidebar.chart_sequential_colors
        assert not new_session_msg.custom_theme.sidebar.chart_diverging_colors

    @patch("streamlit.runtime.app_session.config")
    def test_can_specify_all_options(self, patched_config):
        patched_config.get_options_for_section.side_effect = (
            # Specifies all options by default.
            _mock_get_options_for_section()
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(new_session_msg.custom_theme)

        assert new_session_msg.HasField("custom_theme")
        assert new_session_msg.custom_theme.primary_color == "coral"
        assert new_session_msg.custom_theme.background_color == "white"
        assert new_session_msg.custom_theme.text_color == "black"
        assert new_session_msg.custom_theme.secondary_background_color == "blue"
        assert new_session_msg.custom_theme.base_radius == "1.2rem"
        assert new_session_msg.custom_theme.button_radius == "medium"
        assert new_session_msg.custom_theme.padding_top == "1.5rem"
        assert new_session_msg.custom_theme.padding_bottom == "3rem"
        assert new_session_msg.custom_theme.border_color == "#ff0000"
        assert new_session_msg.custom_theme.dataframe_border_color == "#280f63"
        assert new_session_msg.custom_theme.show_widget_border is True
        assert new_session_msg.custom_theme.link_color == "#2EC163"
        assert new_session_msg.custom_theme.link_underline is False
        assert new_session_msg.custom_theme.base_font_size == 14
        assert new_session_msg.custom_theme.base_font_weight == 300
        assert new_session_msg.custom_theme.code_font_size == "12px"
        assert new_session_msg.custom_theme.code_font_weight == 300
        assert new_session_msg.custom_theme.show_sidebar_border is True
        assert new_session_msg.custom_theme.code_background_color == "blue"
        assert (
            new_session_msg.custom_theme.dataframe_header_background_color == "purple"
        )
        assert new_session_msg.custom_theme.dataframe_header_text_color == "white"
        assert new_session_msg.custom_theme.red_color == "#7d353b"
        assert new_session_msg.custom_theme.orange_color == "#d95a00"
        assert new_session_msg.custom_theme.yellow_color == "#916e10"
        assert new_session_msg.custom_theme.blue_color == "#004280"
        assert new_session_msg.custom_theme.green_color == "#177233"
        assert new_session_msg.custom_theme.violet_color == "#3f3163"
        assert new_session_msg.custom_theme.gray_color == "#0e1117"
        assert new_session_msg.custom_theme.red_background_color == "#ff4b4b"
        assert new_session_msg.custom_theme.orange_background_color == "#ffa421"
        assert new_session_msg.custom_theme.yellow_background_color == "#ffe312"
        assert new_session_msg.custom_theme.blue_background_color == "#1c83e1"
        assert new_session_msg.custom_theme.green_background_color == "#21c354"
        assert new_session_msg.custom_theme.violet_background_color == "#803df5"
        assert new_session_msg.custom_theme.gray_background_color == "#808495"
        assert new_session_msg.custom_theme.red_text_color == "#ffabab"
        assert new_session_msg.custom_theme.orange_text_color == "#ffe08e"
        assert new_session_msg.custom_theme.yellow_text_color == "#ffff7d"
        assert new_session_msg.custom_theme.blue_text_color == "#83c9ff"
        assert new_session_msg.custom_theme.green_text_color == "#7defa1"
        assert new_session_msg.custom_theme.violet_text_color == "#c89dff"
        assert new_session_msg.custom_theme.gray_text_color == "#d5dae5"
        assert new_session_msg.custom_theme.code_text_color == "#09ab3b"
        assert new_session_msg.custom_theme.heading_font_sizes == [
            "2.875rem",
            "2.75rem",
            "2rem",
            "1.75rem",
            "1.5rem",
            "1.25rem",
        ]
        # app_session sets the default value (600) for the missing values, so even with only
        # 4 values set in the config, we should have 6 values
        assert new_session_msg.custom_theme.heading_font_weights == [
            700,
            700,
            600,
            600,
            600,
            600,
        ]

        # The value from `theme.font` will be placed in body_font since
        # font uses a deprecated enum:
        assert new_session_msg.custom_theme.heading_font == "Inter Bold"
        assert new_session_msg.custom_theme.body_font == "Inter"
        assert new_session_msg.custom_theme.code_font == "Monaspace Argon"
        assert list(new_session_msg.custom_theme.chart_categorical_colors) == [
            "#7fc97f",
            "#beaed4",
            "#fdc086",
            "#ffff99",
            "#386cb0",
            "#f0027f",
            "#bf5b17",
            "#666666",
        ]
        assert list(new_session_msg.custom_theme.chart_sequential_colors) == [
            "#dffde9",
            "#c0fcd3",
            "#9ef6bb",
            "#7defa1",
            "#5ce488",
            "#3dd56d",
            "#21c354",
            "#09ab3b",
            "#158237",
            "#177233",
        ]
        assert list(new_session_msg.custom_theme.chart_diverging_colors) == [
            "#7d353b",
            "#bd4043",
            "#ff4b4b",
            "#ff8c8c",
            "#ffc7c7",
            "#a6dcff",
            "#60b4ff",
            "#1c83e1",
            "#0054a3",
            "#004280",
        ]
        assert list(new_session_msg.custom_theme.font_faces) == [
            FontFace(
                family="Inter Bold",
                url="https://raw.githubusercontent.com/rsms/inter/refs/heads/master/docs/font-files/Inter-Bold.woff2",
            ),
            FontFace(
                family="Inter",
                url="https://raw.githubusercontent.com/rsms/inter/refs/heads/master/docs/font-files/Inter-Regular.woff2",
                weight_range="400",
            ),
            FontFace(
                family="Monaspace Argon",
                url="https://raw.githubusercontent.com/githubnext/monaspace/052b3c4eb409e7f026edf5f0609de4ff54db7e23/fonts/Web%20Fonts/Static%20Web%20Fonts/Monaspace%20Argon/MonaspaceArgon-Regular.woff2",
                weight_range="400",
            ),
        ]

        app_session._populate_theme_msg(
            new_session_msg.custom_theme.sidebar,
            "theme.sidebar",
        )
        assert new_session_msg.custom_theme.HasField("sidebar")
        assert new_session_msg.custom_theme.sidebar.primary_color == "red"
        assert new_session_msg.custom_theme.sidebar.background_color == "white"
        assert new_session_msg.custom_theme.sidebar.text_color == "black"
        assert new_session_msg.custom_theme.sidebar.secondary_background_color == "blue"
        assert new_session_msg.custom_theme.sidebar.base_radius == "1.2rem"
        assert new_session_msg.custom_theme.sidebar.button_radius == "medium"
        assert new_session_msg.custom_theme.sidebar.border_color == "#ff0000"
        assert new_session_msg.custom_theme.sidebar.dataframe_border_color == "#280f63"
        assert new_session_msg.custom_theme.sidebar.show_widget_border is True
        assert new_session_msg.custom_theme.sidebar.link_color == "#2EC163"
        assert new_session_msg.custom_theme.sidebar.link_underline is False
        assert new_session_msg.custom_theme.sidebar.code_font_size == "12px"
        assert new_session_msg.custom_theme.sidebar.code_font_weight == 500
        assert new_session_msg.custom_theme.sidebar.heading_font == "Inter Bold"
        assert new_session_msg.custom_theme.sidebar.heading_font_sizes == [
            "2.125rem",
            "2rem",
            "1.875rem",
        ]
        assert new_session_msg.custom_theme.sidebar.heading_font_weights == [
            700,
            700,
            600,
            600,  # default value
            600,  # default value
            600,  # default value
        ]
        assert new_session_msg.custom_theme.sidebar.body_font == "Inter"
        assert new_session_msg.custom_theme.sidebar.code_font == "Monaspace Argon"
        assert new_session_msg.custom_theme.sidebar.code_background_color == "blue"
        assert (
            new_session_msg.custom_theme.sidebar.dataframe_header_background_color
            == "purple"
        )
        assert (
            new_session_msg.custom_theme.sidebar.dataframe_header_text_color == "white"
        )
        assert new_session_msg.custom_theme.sidebar.red_color == "red"
        assert new_session_msg.custom_theme.sidebar.orange_color == "orange"
        assert new_session_msg.custom_theme.sidebar.yellow_color == "yellow"
        assert new_session_msg.custom_theme.sidebar.blue_color == "blue"
        assert new_session_msg.custom_theme.sidebar.green_color == "green"
        assert new_session_msg.custom_theme.sidebar.violet_color == "violet"
        assert new_session_msg.custom_theme.sidebar.gray_color == "gray"
        assert new_session_msg.custom_theme.sidebar.red_background_color == "#ff8c8c"
        assert new_session_msg.custom_theme.sidebar.orange_background_color == "#ffd16a"
        assert new_session_msg.custom_theme.sidebar.yellow_background_color == "#ffff59"
        assert new_session_msg.custom_theme.sidebar.blue_background_color == "#60b4ff"
        assert new_session_msg.custom_theme.sidebar.green_background_color == "#5ce488"
        assert new_session_msg.custom_theme.sidebar.violet_background_color == "#b27eff"
        assert new_session_msg.custom_theme.sidebar.gray_background_color == "#bfc5d3"
        assert new_session_msg.custom_theme.sidebar.red_text_color == "#ffabab"
        assert new_session_msg.custom_theme.sidebar.orange_text_color == "#ffe08e"
        assert new_session_msg.custom_theme.sidebar.yellow_text_color == "#ffff7d"
        assert new_session_msg.custom_theme.sidebar.blue_text_color == "#83c9ff"
        assert new_session_msg.custom_theme.sidebar.green_text_color == "#7defa1"
        assert new_session_msg.custom_theme.sidebar.violet_text_color == "#c89dff"
        assert new_session_msg.custom_theme.sidebar.gray_text_color == "#d5dae5"

        # Default values for unsupported fields in sidebar
        assert new_session_msg.custom_theme.sidebar.base == 0
        assert not new_session_msg.custom_theme.sidebar.font_faces
        assert not new_session_msg.custom_theme.sidebar.HasField("base_font_size")
        assert not new_session_msg.custom_theme.sidebar.HasField("base_font_weight")
        assert not new_session_msg.custom_theme.sidebar.HasField("show_sidebar_border")

    @patch("streamlit.runtime.app_session.config")
    def test_can_specify_light_theme_options(self, patched_config):
        """Test that theme.light section options are populated correctly."""
        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(
                {
                    "light": {
                        "primaryColor": "#ff0000",
                        "backgroundColor": "#ffffff",
                        "textColor": "#000000",
                        "font": "serif",
                    }
                }
            )
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(
            new_session_msg.custom_theme.light, "theme.light"
        )

        assert new_session_msg.custom_theme.light.primary_color == "#ff0000"
        assert new_session_msg.custom_theme.light.background_color == "#ffffff"
        assert new_session_msg.custom_theme.light.text_color == "#000000"
        assert new_session_msg.custom_theme.light.body_font == "serif"

    @patch("streamlit.runtime.app_session.config")
    def test_can_specify_dark_theme_options(self, patched_config):
        """Test that theme.dark section options are populated correctly."""
        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(
                {
                    "dark": {
                        "primaryColor": "#00ff00",
                        "backgroundColor": "#000000",
                        "textColor": "#ffffff",
                        "font": "monospace",
                    }
                }
            )
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(new_session_msg.custom_theme.dark, "theme.dark")

        assert new_session_msg.custom_theme.dark.primary_color == "#00ff00"
        assert new_session_msg.custom_theme.dark.background_color == "#000000"
        assert new_session_msg.custom_theme.dark.text_color == "#ffffff"
        assert new_session_msg.custom_theme.dark.body_font == "monospace"

    @patch("streamlit.runtime.app_session.config")
    def test_can_specify_chart_colors_in_theme_sections(self, patched_config):
        """Chart color options can be set on light, dark, and sidebar sections."""
        light_colors = ["#111111", "#222222"]
        dark_colors = ["#333333", "#444444"]
        sidebar_colors = ["#555555", "#666666"]
        sequential = [f"#{i:02x}0000" for i in range(10)]
        diverging = [f"#00{i:02x}00" for i in range(10)]

        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(
                {
                    "light": {
                        "chartCategoricalColors": light_colors,
                        "chartSequentialColors": sequential,
                        "chartDivergingColors": diverging,
                    },
                    "dark": {
                        "chartCategoricalColors": dark_colors,
                    },
                    "sidebar": {
                        "chartCategoricalColors": sidebar_colors,
                    },
                }
            )
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(
            new_session_msg.custom_theme.light, "theme.light"
        )
        app_session._populate_theme_msg(new_session_msg.custom_theme.dark, "theme.dark")
        app_session._populate_theme_msg(
            new_session_msg.custom_theme.sidebar, "theme.sidebar"
        )

        assert list(new_session_msg.custom_theme.light.chart_categorical_colors) == (
            light_colors
        )
        assert list(new_session_msg.custom_theme.light.chart_sequential_colors) == (
            sequential
        )
        assert list(new_session_msg.custom_theme.light.chart_diverging_colors) == (
            diverging
        )
        assert list(new_session_msg.custom_theme.dark.chart_categorical_colors) == (
            dark_colors
        )
        assert list(new_session_msg.custom_theme.sidebar.chart_categorical_colors) == (
            sidebar_colors
        )
        # Dark/sidebar did not set sequential/diverging; leave empty for frontend inheritance
        assert not new_session_msg.custom_theme.dark.chart_sequential_colors
        assert not new_session_msg.custom_theme.sidebar.chart_diverging_colors

    @patch("streamlit.runtime.app_session.config")
    def test_can_specify_light_sidebar_theme_options(self, patched_config):
        """Test that theme.light.sidebar section options are populated correctly."""
        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(
                {
                    "light": {
                        "sidebar": {
                            "primaryColor": "#0000ff",
                            "backgroundColor": "#f8f9fa",
                            "textColor": "#212529",
                            "font": "sans-serif",
                            "baseRadius": "0.25rem",
                        }
                    }
                }
            )
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(
            new_session_msg.custom_theme.light.sidebar, "theme.light.sidebar"
        )

        assert new_session_msg.custom_theme.light.sidebar.primary_color == "#0000ff"
        assert new_session_msg.custom_theme.light.sidebar.background_color == "#f8f9fa"
        assert new_session_msg.custom_theme.light.sidebar.text_color == "#212529"
        assert new_session_msg.custom_theme.light.sidebar.body_font == "sans-serif"
        assert new_session_msg.custom_theme.light.sidebar.base_radius == "0.25rem"

    @patch("streamlit.runtime.app_session.config")
    def test_can_specify_dark_sidebar_theme_options(self, patched_config):
        """Test that theme.dark.sidebar section options are populated correctly."""
        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(
                {
                    "dark": {
                        "sidebar": {
                            "primaryColor": "#ffff00",
                            "backgroundColor": "#212529",
                            "textColor": "#f8f9fa",
                            "font": "monospace",
                            "baseRadius": "0.5rem",
                        }
                    }
                }
            )
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(
            new_session_msg.custom_theme.dark.sidebar, "theme.dark.sidebar"
        )

        assert new_session_msg.custom_theme.dark.sidebar.primary_color == "#ffff00"
        assert new_session_msg.custom_theme.dark.sidebar.background_color == "#212529"
        assert new_session_msg.custom_theme.dark.sidebar.text_color == "#f8f9fa"
        assert new_session_msg.custom_theme.dark.sidebar.body_font == "monospace"
        assert new_session_msg.custom_theme.dark.sidebar.base_radius == "0.5rem"

    @patch("streamlit.runtime.app_session.config")
    def test_new_theme_sections_handle_none_values(self, patched_config):
        """Test that new theme sections handle None values correctly."""
        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(
                {
                    "light": {
                        "primaryColor": None,
                        "backgroundColor": None,
                        "textColor": None,
                        "font": None,
                        "sidebar": {
                            "primaryColor": None,
                            "backgroundColor": None,
                            "textColor": None,
                            "font": None,
                        },
                    },
                    "dark": {
                        "primaryColor": None,
                        "backgroundColor": None,
                        "textColor": None,
                        "font": None,
                        "sidebar": {
                            "primaryColor": None,
                            "backgroundColor": None,
                            "textColor": None,
                            "font": None,
                        },
                    },
                }
            )
        )

        # Test each new section handles None values
        test_cases = [
            ("theme.light", lambda msg: msg.custom_theme.light),
            ("theme.dark", lambda msg: msg.custom_theme.dark),
            ("theme.light.sidebar", lambda msg: msg.custom_theme.light.sidebar),
            ("theme.dark.sidebar", lambda msg: msg.custom_theme.dark.sidebar),
        ]

        for section, theme_obj_getter in test_cases:
            with self.subTest(section=section):
                msg = ForwardMsg()
                new_session_msg = msg.new_session
                theme_obj = theme_obj_getter(new_session_msg)
                app_session._populate_theme_msg(theme_obj, section)

                # When values are None, string fields are set to empty string (proto3 behavior)
                assert theme_obj.primary_color == ""
                assert theme_obj.background_color == ""
                assert theme_obj.text_color == ""
                assert theme_obj.body_font == ""

    @patch("streamlit.runtime.app_session.config")
    def test_new_theme_sections_support_all_color_options(self, patched_config):
        """Test that new theme sections support all color palette options."""
        chart_categorical = ["#111111", "#222222", "#333333"]
        chart_sequential = [f"#{i:02x}0000" for i in range(10)]
        chart_diverging = [f"#00{i:02x}00" for i in range(10)]
        color_overrides = {
            "redColor": "#ff0000",
            "orangeColor": "#ffa500",
            "yellowColor": "#ffff00",
            "blueColor": "#0000ff",
            "greenColor": "#00ff00",
            "violetColor": "#8a2be2",
            "grayColor": "#808080",
            "redBackgroundColor": "#ffe6e6",
            "orangeBackgroundColor": "#fff2e6",
            "yellowBackgroundColor": "#fffee6",
            "blueBackgroundColor": "#e6e6ff",
            "greenBackgroundColor": "#e6ffe6",
            "violetBackgroundColor": "#f2e6ff",
            "grayBackgroundColor": "#f5f5f5",
            "redTextColor": "#ff0000",
            "orangeTextColor": "#ffa500",
            "yellowTextColor": "#ffff00",
            "blueTextColor": "#0000ff",
            "greenTextColor": "#00ff00",
            "violetTextColor": "#8a2be2",
            "grayTextColor": "#808080",
            "chartCategoricalColors": chart_categorical,
            "chartSequentialColors": chart_sequential,
            "chartDivergingColors": chart_diverging,
        }

        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(
                {
                    "light": {
                        "sidebar": color_overrides,
                        **color_overrides,
                    },
                    "dark": {
                        "sidebar": color_overrides,
                        **color_overrides,
                    },
                },
            )
        )

        # Test that all new sections support the full color palette
        test_cases = [
            ("theme.light", lambda msg: msg.custom_theme.light),
            ("theme.dark", lambda msg: msg.custom_theme.dark),
            ("theme.light.sidebar", lambda msg: msg.custom_theme.light.sidebar),
            ("theme.dark.sidebar", lambda msg: msg.custom_theme.dark.sidebar),
        ]

        for section, theme_obj_getter in test_cases:
            with self.subTest(section=section):
                msg = ForwardMsg()
                new_session_msg = msg.new_session
                theme_obj = theme_obj_getter(new_session_msg)
                app_session._populate_theme_msg(theme_obj, section)

                # Verify all color options are populated
                assert theme_obj.red_color == "#ff0000"
                assert theme_obj.orange_color == "#ffa500"
                assert theme_obj.yellow_color == "#ffff00"
                assert theme_obj.blue_color == "#0000ff"
                assert theme_obj.green_color == "#00ff00"
                assert theme_obj.violet_color == "#8a2be2"
                assert theme_obj.gray_color == "#808080"
                assert theme_obj.red_background_color == "#ffe6e6"
                assert theme_obj.orange_background_color == "#fff2e6"
                assert theme_obj.yellow_background_color == "#fffee6"
                assert theme_obj.blue_background_color == "#e6e6ff"
                assert theme_obj.green_background_color == "#e6ffe6"
                assert theme_obj.violet_background_color == "#f2e6ff"
                assert theme_obj.gray_background_color == "#f5f5f5"
                assert theme_obj.red_text_color == "#ff0000"
                assert theme_obj.orange_text_color == "#ffa500"
                assert theme_obj.yellow_text_color == "#ffff00"
                assert theme_obj.blue_text_color == "#0000ff"
                assert theme_obj.green_text_color == "#00ff00"
                assert theme_obj.violet_text_color == "#8a2be2"
                assert theme_obj.gray_text_color == "#808080"
                assert list(theme_obj.chart_categorical_colors) == chart_categorical
                assert list(theme_obj.chart_sequential_colors) == chart_sequential
                assert list(theme_obj.chart_diverging_colors) == chart_diverging

    @patch("streamlit.runtime.app_session._LOGGER")
    @patch("streamlit.runtime.app_session.config")
    def test_logs_warning_if_base_invalid(self, patched_config, patched_logger):
        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section({"base": "blah"})
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(new_session_msg.custom_theme)

        patched_logger.warning.assert_called_once()

    @patch("streamlit.runtime.app_session.config")
    def test_handles_populating_font_source_for_font_config(self, patched_config):
        patched_config.get_options_for_section.side_effect = _mock_get_options_for_section(
            {
                "font": "Inter:https://fonts.googleapis.com/css2?family=Inter&display=swap"
            }
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(new_session_msg.custom_theme)

        # Font name is added to the body_font field
        assert new_session_msg.custom_theme.body_font == "Inter"

        # Font source is added to the font_sources field
        assert list(new_session_msg.custom_theme.font_sources) == [
            FontSource(
                config_name="font",
                source_url="https://fonts.googleapis.com/css2?family=Inter&display=swap",
            )
        ]

    @patch("streamlit.runtime.app_session.config")
    def test_handles_populating_font_source_for_code_font_config(self, patched_config):
        patched_config.get_options_for_section.side_effect = _mock_get_options_for_section(
            {
                "codeFont": "Tagesschrift:https://fonts.googleapis.com/css2?family=Tagesschrift&display=swap"
            }
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(new_session_msg.custom_theme)

        # Font name is added to the code_font field
        assert new_session_msg.custom_theme.code_font == "Tagesschrift"

        # Font source is added to the font_sources field
        assert list(new_session_msg.custom_theme.font_sources) == [
            FontSource(
                config_name="codeFont",
                source_url="https://fonts.googleapis.com/css2?family=Tagesschrift&display=swap",
            )
        ]

    @patch("streamlit.runtime.app_session.config")
    def test_handles_populating_font_source_for_heading_font_config(
        self, patched_config
    ):
        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(
                {"headingFont": "playwrite-cc-za:https://use.typekit.net/eor5wum.css"}
            )
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        app_session._populate_theme_msg(new_session_msg.custom_theme)

        # Font name is added to the heading_font field
        assert new_session_msg.custom_theme.heading_font == "playwrite-cc-za"

        # Font source is added to the font_sources field
        assert list(new_session_msg.custom_theme.font_sources) == [
            FontSource(
                config_name="headingFont",
                source_url="https://use.typekit.net/eor5wum.css",
            )
        ]

    @patch("streamlit.runtime.app_session.config")
    def test_raises_exception_if_source_contains_multiple_fonts(self, patched_config):
        patched_config.get_options_for_section.side_effect = _mock_get_options_for_section(
            {
                "font": "Inter:https://fonts.googleapis.com/css2?family=Inter&family=Inter+Bold&display=swap"
            }
        )

        msg = ForwardMsg()
        new_session_msg = msg.new_session
        with pytest.raises(StreamlitAPIException) as ctx:
            app_session._populate_theme_msg(new_session_msg.custom_theme)

        assert (
            "The source URL specified in the font property of config.toml contains multiple fonts."
            in str(ctx.value)
        )


@patch.object(
    PagesManager,
    "get_pages",
    MagicMock(
        return_value={
            "hash1": {"page_name": "page1", "script_path": "page1.py"},
            "hash2": {"page_name": "page2", "script_path": "page2.py"},
        }
    ),
)
class ShouldRerunOnFileChangeTest(unittest.TestCase):
    def test_returns_true_if_current_page_changed(self):
        session = _create_test_session()
        session._client_state.page_script_hash = "hash2"

        assert session._should_rerun_on_file_change("page2.py")

    def test_returns_true_if_changed_file_is_not_page(self):
        session = _create_test_session()
        session._client_state.page_script_hash = "hash1"

        assert session._should_rerun_on_file_change("some_other_file.py")

    def test_returns_false_if_different_page_changed(self):
        session = _create_test_session()
        session._client_state.page_script_hash = "hash2"

        assert not session._should_rerun_on_file_change("page1.py")


class BackendOperationRequestTest(unittest.TestCase):
    """Tests for backend operation request handling in AppSession."""

    def setUp(self) -> None:
        super().setUp()
        self.session = _create_test_session(session_id_override="session-id")

    def _create_request(
        self, *, session_id: str = "session-id"
    ) -> BackendOperationRequest:
        from streamlit.proto.BackMsg_pb2 import BackendOperationRequest

        request = BackendOperationRequest()
        request.request_id = "request-id"
        request.session_id = session_id
        request.deferred_file.file_id = "file-id"
        return request

    def test_handle_backend_operation_request_dispatches_valid_session(self) -> None:
        """Test that matching session IDs are dispatched."""
        from streamlit.proto.ForwardMsg_pb2 import (
            BackendOperationResponse,
            DeferredFileResponsePayload,
        )

        request = self._create_request()
        response = BackendOperationResponse(
            request_id="request-id",
            deferred_file=DeferredFileResponsePayload(url="/media/generated"),
        )
        mock_dispatch = AsyncMock(return_value=response)

        with patch.object(
            self.session._backend_operation_dispatcher,
            "dispatch",
            mock_dispatch,
        ):
            asyncio.run(self.session._handle_backend_operation_request(request))

        mock_dispatch.assert_awaited_once_with(request, "session-id")
        msg = self.session._browser_queue._queue[-1]
        assert msg.HasField("backend_operation_response")
        assert msg.backend_operation_response.request_id == "request-id"
        assert msg.backend_operation_response.deferred_file.url == "/media/generated"
        assert msg.backend_operation_response.error_msg == ""

    def test_handle_backend_operation_request_rejects_invalid_session(self) -> None:
        """Test that mismatched session IDs are rejected before dispatch."""
        request = self._create_request(session_id="other-session")
        mock_dispatch = AsyncMock()

        with patch.object(
            self.session._backend_operation_dispatcher,
            "dispatch",
            mock_dispatch,
        ):
            asyncio.run(self.session._handle_backend_operation_request(request))

        mock_dispatch.assert_not_awaited()
        msg = self.session._browser_queue._queue[-1]
        assert msg.HasField("backend_operation_response")
        assert msg.backend_operation_response.request_id == "request-id"
        assert (
            msg.backend_operation_response.error_msg
            == "Invalid session ID for backend operation request"
        )
        assert not msg.backend_operation_response.HasField("deferred_file")

    def test_handle_backmsg_routes_backend_operation_request(self) -> None:
        """Test that handle_backmsg routes backend_operation_request."""

        async def mock_async_handler(_request: BackendOperationRequest) -> None:
            pass

        msg = BackMsg()
        msg.backend_operation_request.request_id = "request-id"
        msg.backend_operation_request.session_id = self.session.id
        msg.backend_operation_request.deferred_file.file_id = "file-id"

        with (
            patch.object(
                self.session,
                "_handle_backend_operation_request",
                side_effect=mock_async_handler,
            ),
            patch(
                "streamlit.runtime.app_session.asyncio.create_task"
            ) as mock_create_task,
        ):
            self.session.handle_backmsg(msg)

        mock_create_task.assert_called_once()
        created_coroutine = mock_create_task.call_args[0][0]
        assert asyncio.iscoroutine(created_coroutine)
        created_coroutine.close()
        mock_create_task.return_value.set_name.assert_called_once_with(
            "backend_op_request-id"
        )


class GetShowErrorLinksTest(unittest.TestCase):
    @patch_config_options({"client.showErrorLinks": "auto"})
    def test_auto(self):
        from streamlit.runtime.app_session import _get_show_error_links

        assert _get_show_error_links() == Config.ShowErrorLinks.SHOW_ERROR_LINKS_AUTO

    @patch_config_options({"client.showErrorLinks": "true"})
    def test_true(self):
        from streamlit.runtime.app_session import _get_show_error_links

        assert _get_show_error_links() == Config.ShowErrorLinks.SHOW_ERROR_LINKS_TRUE

    @patch_config_options({"client.showErrorLinks": "false"})
    def test_false(self):
        from streamlit.runtime.app_session import _get_show_error_links

        assert _get_show_error_links() == Config.ShowErrorLinks.SHOW_ERROR_LINKS_FALSE

    @patch_config_options({"client.showErrorLinks": True})
    def test_bool_true(self):
        """Test that boolean True is handled correctly."""
        from streamlit.runtime.app_session import _get_show_error_links

        assert _get_show_error_links() == Config.ShowErrorLinks.SHOW_ERROR_LINKS_TRUE

    @patch_config_options({"client.showErrorLinks": False})
    def test_bool_false(self):
        """Test that boolean False is handled correctly."""
        from streamlit.runtime.app_session import _get_show_error_links

        assert _get_show_error_links() == Config.ShowErrorLinks.SHOW_ERROR_LINKS_FALSE

    @patch_config_options({"client.showErrorLinks": "invalid"})
    def test_invalid_raises(self):
        from streamlit.runtime.app_session import _get_show_error_links

        with pytest.raises(ValueError, match="auto, true, false"):
            _get_show_error_links()


def test_create_new_session_message_recommends_skills_install() -> None:
    """The new-session Initialize carries the skills-nudge recommendation,
    computed from the directory of the app's main script (the same key the
    page-profile telemetry uses, so both share the cached detection). Recommend
    only when the browser is on a direct-loopback connection."""
    session = _create_test_session()

    with (
        patch(
            "streamlit.web.skills.nudge_suppression_reason", return_value=""
        ) as mock_reason,
        patch(
            "streamlit.runtime.backend_operation_handler.connection_locality",
            return_value="loopback",
        ),
    ):
        msg = session._create_new_session_message(
            page_script_hash="", run_descriptor=RunDescriptor.create()
        )

    assert msg.new_session.initialize.recommend_skills_install is True
    # No suppression telemetry when the nudge is actually recommended.
    assert msg.new_session.initialize.skills_nudge_suppressed_reason == ""
    mock_reason.assert_called_once_with("/fake")


def test_create_new_session_message_skips_skills_install_when_not_recommended() -> None:
    """When detection declines, the recommendation flag stays False so the
    frontend does not show the nudge."""
    session = _create_test_session()

    with patch(
        "streamlit.web.skills.nudge_suppression_reason", return_value="installed"
    ):
        msg = session._create_new_session_message(
            page_script_hash="", run_descriptor=RunDescriptor.create()
        )

    assert msg.new_session.initialize.recommend_skills_install is False
    # "installed" is an uninteresting reason, so it is not reported.
    assert msg.new_session.initialize.skills_nudge_suppressed_reason == ""


def test_create_new_session_message_suppresses_nudge_on_non_loopback() -> None:
    """An otherwise-eligible nudge is NOT recommended when the browser is not on
    a direct-loopback connection (Docker/VM/tunnel). The connection class is
    surfaced for telemetry instead, so we can measure the excluded audience."""
    session = _create_test_session()

    with (
        patch("streamlit.web.skills.nudge_suppression_reason", return_value=""),
        patch(
            "streamlit.runtime.backend_operation_handler.connection_locality",
            return_value="private",
        ),
    ):
        msg = session._create_new_session_message(
            page_script_hash="", run_descriptor=RunDescriptor.create()
        )

    assert msg.new_session.initialize.recommend_skills_install is False
    assert (
        msg.new_session.initialize.skills_nudge_suppressed_reason
        == "non_loopback_private"
    )


@pytest.mark.parametrize("reason", ["conflict", "check_failed", "check_unreadable"])
def test_create_new_session_message_reports_informative_suppression(
    reason: str,
) -> None:
    """A withheld nudge that tells us something actionable is reported, so
    suppression is measurable rather than silent. ``conflict`` shares the
    install-failure reason name for the same cause, so "we withheld the nudge"
    and "we nudged and the install conflicted anyway" compare in one query."""
    session = _create_test_session()

    with patch("streamlit.web.skills.nudge_suppression_reason", return_value=reason):
        msg = session._create_new_session_message(
            page_script_hash="", run_descriptor=RunDescriptor.create()
        )

    assert msg.new_session.initialize.recommend_skills_install is False
    assert msg.new_session.initialize.skills_nudge_suppressed_reason == reason


@pytest.mark.parametrize(
    "reason", ["headless", "welcome_hidden", "dismissed", "no_agent", "installed"]
)
def test_create_new_session_message_drops_high_volume_suppression(
    reason: str,
) -> None:
    """The uninteresting reasons are deliberately NOT reported. ``headless``
    especially: it fires for every deployed app, so reporting it would swamp the
    metric with sessions that were never nudge candidates."""
    session = _create_test_session()

    with patch("streamlit.web.skills.nudge_suppression_reason", return_value=reason):
        msg = session._create_new_session_message(
            page_script_hash="", run_descriptor=RunDescriptor.create()
        )

    assert msg.new_session.initialize.recommend_skills_install is False
    assert msg.new_session.initialize.skills_nudge_suppressed_reason == ""


def test_create_new_session_message_recomputes_skills_recommendation() -> None:
    """The skills-nudge recommendation is recomputed on each NewSession, not
    memoized for the session's lifetime.

    The heavy filesystem detection is cached in ``skills`` (and that cache is
    invalidated when skills are installed in-app), so recomputing here is cheap
    and lets a later NewSession reflect a post-install change instead of a stale
    "recommend" value.
    """
    session = _create_test_session()

    with (
        patch(
            "streamlit.web.skills.nudge_suppression_reason",
            side_effect=["", "installed"],
        ) as mock_reason,
        patch(
            "streamlit.runtime.backend_operation_handler.connection_locality",
            return_value="loopback",
        ),
    ):
        first = session._create_new_session_message(
            page_script_hash="", run_descriptor=RunDescriptor.create()
        )
        second = session._create_new_session_message(
            page_script_hash="", run_descriptor=RunDescriptor.create()
        )

    assert mock_reason.call_count == 2
    assert first.new_session.initialize.recommend_skills_install is True
    # The second NewSession reflects the updated detection (e.g. post-install),
    # not a stale memoized True.
    assert second.new_session.initialize.recommend_skills_install is False


def test_create_new_session_message_skips_skills_install_for_hello_app() -> None:
    """The skills nudge is never recommended for the bundled ``streamlit hello``
    demo: its script lives inside the Streamlit package, so a one-click install
    would write into the install tree. The recommendation short-circuits on
    ``is_hello`` before the detection is consulted."""
    session = _create_test_session(is_hello=True)

    with patch(
        "streamlit.web.skills.nudge_suppression_reason", return_value=""
    ) as mock_reason:
        msg = session._create_new_session_message(
            page_script_hash="", run_descriptor=RunDescriptor.create()
        )

    assert msg.new_session.initialize.recommend_skills_install is False
    # Short-circuited on is_hello before the (would-recommend) detection ran.
    mock_reason.assert_not_called()


# ---- Tests for _handle_git_information_request ----


@patch("streamlit.git_util.GitRepo")
def test_handle_git_information_request_no_repo_info(mock_git_repo: MagicMock) -> None:
    """No ForwardMsg is enqueued when the repo info cannot be determined."""
    mock_git_repo.return_value.get_repo_info.return_value = None
    session = _create_test_session()

    with patch.object(session, "_enqueue_forward_msg") as enqueue_mock:
        session._handle_git_information_request()

    enqueue_mock.assert_not_called()


@pytest.mark.parametrize(
    ("is_head_detached", "ahead_commits", "expected_state"),
    [
        (True, [], GitInfo.GitStates.HEAD_DETACHED),
        (False, ["abc123"], GitInfo.GitStates.AHEAD_OF_REMOTE),
        (False, [], GitInfo.GitStates.DEFAULT),
    ],
)
@patch("streamlit.git_util.GitRepo")
def test_handle_git_information_request_populates_message(
    mock_git_repo: MagicMock,
    is_head_detached: bool,
    ahead_commits: list[str],
    expected_state: GitInfo.GitStates.ValueType,
) -> None:
    """Git metadata and repository state are populated into the enqueued ForwardMsg."""
    repo = mock_git_repo.return_value
    repo.get_repo_info.return_value = ("streamlit/streamlit.git", "develop", "app.py")
    repo.untracked_files = ["untracked.py"]
    repo.uncommitted_files = ["uncommitted.py"]
    repo.is_head_detached = is_head_detached
    repo.ahead_commits = ahead_commits

    session = _create_test_session()
    with patch.object(session, "_enqueue_forward_msg") as enqueue_mock:
        session._handle_git_information_request()

    enqueue_mock.assert_called_once()
    git_info = enqueue_mock.call_args[0][0].git_info_changed
    # The ".git" suffix is stripped from the repository name.
    assert git_info.repository == "streamlit/streamlit"
    assert git_info.branch == "develop"
    assert git_info.module == "app.py"
    assert list(git_info.untracked_files) == ["untracked.py"]
    assert list(git_info.uncommitted_files) == ["uncommitted.py"]
    assert git_info.state == expected_state


@patch("streamlit.git_util.GitRepo")
def test_handle_git_information_request_swallows_errors(
    mock_git_repo: MagicMock,
) -> None:
    """Errors while gathering git info are swallowed and nothing is enqueued."""
    mock_git_repo.side_effect = Exception("git is not installed")
    session = _create_test_session()

    with patch.object(session, "_enqueue_forward_msg") as enqueue_mock:
        session._handle_git_information_request()

    enqueue_mock.assert_not_called()


# ---- Tests for _populate_theme_msg parsing of stringified / edge-case configs ----


def _populate_theme_with_overrides(
    overrides: dict[str, Any],
) -> CustomThemeConfig:
    """Run _populate_theme_msg with mocked config overrides and return the theme msg."""
    with patch("streamlit.runtime.app_session.config") as patched_config:
        patched_config.get_options_for_section.side_effect = (
            _mock_get_options_for_section(overrides)
        )
        msg = ForwardMsg()
        app_session._populate_theme_msg(msg.new_session.custom_theme)
        return msg.new_session.custom_theme


@pytest.mark.parametrize(
    ("config_key", "theme_attr"),
    [
        ("chartCategoricalColors", "chart_categorical_colors"),
        ("fontFaces", "font_faces"),
        ("headingFontSizes", "heading_font_sizes"),
        ("headingFontWeights", "heading_font_weights"),
    ],
    ids=["chart_colors", "font_faces", "heading_font_sizes", "heading_font_weights"],
)
@patch("streamlit.runtime.app_session._LOGGER")
def test_populate_theme_msg_ignores_invalid_json(
    patched_logger: MagicMock, config_key: str, theme_attr: str
) -> None:
    """An invalid JSON string for a list-valued theme option is skipped with a warning."""
    theme = _populate_theme_with_overrides({config_key: "not-valid-json"})
    assert not getattr(theme, theme_attr)
    patched_logger.warning.assert_called_once()


@pytest.mark.parametrize(
    ("config_key", "theme_attr", "invalid_value"),
    [
        ("paddingTop", "padding_top", 0),
        ("paddingBottom", "padding_bottom", 16),
        ("paddingTop", "padding_top", 1.5),
        ("paddingBottom", "padding_bottom", True),
    ],
    ids=[
        "padding_top_int",
        "padding_bottom_int",
        "padding_top_float",
        "padding_bottom_bool",
    ],
)
@patch("streamlit.runtime.app_session._LOGGER")
def test_populate_theme_msg_ignores_non_string_padding(
    patched_logger: MagicMock,
    config_key: str,
    theme_attr: str,
    invalid_value: object,
) -> None:
    """Unquoted TOML numbers for padding options are skipped so session startup survives."""
    theme = _populate_theme_with_overrides({config_key: invalid_value})
    assert not theme.HasField(theme_attr)
    patched_logger.warning.assert_called_once()
    # Format string, then section, option name, value repr.
    assert patched_logger.warning.call_args.args[2] == config_key


def test_populate_theme_msg_parses_chart_colors_from_json_string() -> None:
    """Chart colors provided as a JSON string (e.g. via env var) are parsed."""
    theme = _populate_theme_with_overrides(
        {"chartCategoricalColors": '["#111111", "#222222"]'}
    )
    assert list(theme.chart_categorical_colors) == ["#111111", "#222222"]


@patch("streamlit.runtime.app_session._LOGGER")
def test_populate_theme_msg_rejects_chart_colors_with_wrong_length(
    patched_logger: MagicMock,
) -> None:
    """Sequential chart colors with the wrong number of values are rejected."""
    # chartSequentialColors requires exactly 10 values.
    theme = _populate_theme_with_overrides(
        {"chartSequentialColors": ["#111111", "#222222"]}
    )
    assert not theme.chart_sequential_colors
    patched_logger.error.assert_called_once()


@patch("streamlit.runtime.app_session._LOGGER")
def test_populate_theme_msg_skips_invalid_chart_color_value(
    patched_logger: MagicMock,
) -> None:
    """A chart color value that cannot be appended is skipped with a warning."""
    theme = _populate_theme_with_overrides(
        {"chartCategoricalColors": ["#123456", 12345]}
    )
    assert list(theme.chart_categorical_colors) == ["#123456"]
    patched_logger.warning.assert_called_once()


def test_populate_theme_msg_parses_font_faces_from_json_string() -> None:
    """fontFaces provided as a JSON string are parsed into FontFace protos."""
    theme = _populate_theme_with_overrides(
        {"fontFaces": '[{"family": "Foo", "url": "https://example.com/foo.woff2"}]'}
    )
    assert list(theme.font_faces) == [
        FontFace(family="Foo", url="https://example.com/foo.woff2")
    ]


def test_populate_theme_msg_handles_legacy_font_face_weight() -> None:
    """Legacy 'weight' keys are migrated to 'weight_range' and stringified."""
    theme = _populate_theme_with_overrides(
        {
            "fontFaces": [
                {"family": "A", "url": "https://x/a.woff2", "weight": 700},
                {"family": "B", "url": "https://x/b.woff2", "weight_range": 400},
                {
                    "family": "C",
                    "url": "https://x/c.woff2",
                    "weight": 300,
                    "weight_range": "500",
                },
            ]
        }
    )
    assert list(theme.font_faces) == [
        FontFace(family="A", url="https://x/a.woff2", weight_range="700"),
        FontFace(family="B", url="https://x/b.woff2", weight_range="400"),
        # When both keys are present, the existing weight_range wins.
        FontFace(family="C", url="https://x/c.woff2", weight_range="500"),
    ]


@patch("streamlit.runtime.app_session._LOGGER")
def test_populate_theme_msg_skips_invalid_font_face_entry(
    patched_logger: MagicMock,
) -> None:
    """A font face entry that cannot be parsed is skipped with a warning."""
    theme = _populate_theme_with_overrides({"fontFaces": ["not-a-dict"]})
    assert not theme.font_faces
    patched_logger.warning.assert_called_once()


def test_populate_theme_msg_expands_single_heading_font_size() -> None:
    """A single rem/px headingFontSizes value is applied to all six headings."""
    theme = _populate_theme_with_overrides({"headingFontSizes": "2rem"})
    assert list(theme.heading_font_sizes) == ["2rem"] * 6


def test_populate_theme_msg_parses_heading_font_sizes_json_string() -> None:
    """headingFontSizes provided as a JSON list string are parsed."""
    theme = _populate_theme_with_overrides(
        {"headingFontSizes": '["1rem", "2rem", "3rem"]'}
    )
    assert list(theme.heading_font_sizes) == ["1rem", "2rem", "3rem"]


@pytest.mark.parametrize(
    "value", [[], ["1rem", "2rem", "3rem", "4rem", "5rem", "6rem", "7rem"]]
)
def test_populate_theme_msg_rejects_invalid_heading_font_sizes_length(
    value: list[str],
) -> None:
    """headingFontSizes must have between 1 and 6 values."""
    with pytest.raises(ValueError, match="headingFontSizes should have 1-6 values"):
        _populate_theme_with_overrides({"headingFontSizes": value})


@patch("streamlit.runtime.app_session._LOGGER")
def test_populate_theme_msg_skips_invalid_heading_font_size_value(
    patched_logger: MagicMock,
) -> None:
    """A heading font size value that cannot be appended is skipped with a warning."""
    theme = _populate_theme_with_overrides({"headingFontSizes": [123]})
    assert not theme.heading_font_sizes
    patched_logger.warning.assert_called_once()


def test_populate_theme_msg_parses_heading_font_weights_json_string() -> None:
    """headingFontWeights provided as a JSON list string are parsed and padded."""
    theme = _populate_theme_with_overrides({"headingFontWeights": "[700, 600]"})
    assert list(theme.heading_font_weights) == [700, 600, 600, 600, 600, 600]


def test_populate_theme_msg_expands_single_heading_font_weight() -> None:
    """A single integer headingFontWeights value is applied to all six headings."""
    theme = _populate_theme_with_overrides({"headingFontWeights": 500})
    assert list(theme.heading_font_weights) == [500] * 6


@pytest.mark.parametrize("value", [[], [700, 700, 700, 700, 700, 700, 700]])
def test_populate_theme_msg_rejects_invalid_heading_font_weights_length(
    value: list[int],
) -> None:
    """headingFontWeights must have between 1 and 6 values."""
    with pytest.raises(ValueError, match="headingFontWeights should have 1-6 values"):
        _populate_theme_with_overrides({"headingFontWeights": value})


@patch("streamlit.runtime.app_session._LOGGER")
def test_populate_theme_msg_skips_invalid_heading_font_weight_value(
    patched_logger: MagicMock,
) -> None:
    """A heading font weight value that cannot be appended is skipped with a warning."""
    theme = _populate_theme_with_overrides({"headingFontWeights": ["bad"]})
    # The invalid first value is skipped; the remaining slots use the 600 default.
    assert list(theme.heading_font_weights) == [600, 600, 600, 600, 600]
    patched_logger.warning.assert_called_once()


# ---- Tests for _handle_set_run_on_save_request and _populate_config_msg ----


@pytest.mark.parametrize("new_value", [True, False])
def test_handle_set_run_on_save_request_updates_flag(new_value: bool) -> None:
    """Setting run_on_save updates the flag and notifies the browser."""
    session = _create_test_session()
    with patch.object(session, "_enqueue_forward_msg") as enqueue_mock:
        session._handle_set_run_on_save_request(new_value)

    assert session._run_on_save is new_value
    enqueue_mock.assert_called_once()
    msg = enqueue_mock.call_args[0][0]
    assert msg.session_status_changed.run_on_save is new_value


@pytest.mark.parametrize("enabled", [True, False])
def test_set_run_on_save_decides_whether_a_file_change_reruns(enabled: bool) -> None:
    """set_run_on_save changes what a source edit does without notifying anyone."""
    # Without file watchers, the session does not outlive the test as a config
    # listener that reruns on every later config parse.
    with patch_config_options(
        {"server.runOnSave": not enabled, "server.fileWatcherType": "none"}
    ):
        session = _create_test_session()

    try:
        with patch.object(session, "_enqueue_forward_msg") as enqueue_mock:
            session.set_run_on_save(enabled)
        enqueue_mock.assert_not_called()

        with patch.object(session, "request_rerun") as request_rerun:
            session._on_source_file_changed()
        assert request_rerun.called is enabled
    finally:
        session.shutdown()


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (AppSessionState.APP_IS_RUNNING, True),
        (AppSessionState.APP_NOT_RUNNING, False),
        (AppSessionState.SHUTDOWN_REQUESTED, False),
    ],
)
def test_is_script_running_only_while_a_run_is_in_progress(
    state: AppSessionState, expected: bool
) -> None:
    """is_script_running is true only while a script run is in progress."""
    session = _create_test_session()
    session._state = state

    assert session.is_script_running is expected


@pytest.mark.parametrize(
    ("show_sidebar_navigation", "expected_hide_sidebar_nav"),
    [(False, True), (True, False)],
    ids=["hidden", "visible"],
)
def test_populate_config_msg_sidebar_navigation(
    show_sidebar_navigation: bool, expected_hide_sidebar_nav: bool
) -> None:
    """hide_sidebar_nav is set only when client.showSidebarNavigation is disabled."""
    with patch_config_options(
        {"client.showSidebarNavigation": show_sidebar_navigation}
    ):
        msg = Config()
        app_session._populate_config_msg(msg)

    assert msg.hide_sidebar_nav is expected_hide_sidebar_nav


@pytest.mark.parametrize("disable_data_export", [True, False])
def test_populate_config_msg_disable_data_export(disable_data_export: bool) -> None:
    """disable_data_export mirrors client.disableDataExport."""
    with patch_config_options({"client.disableDataExport": disable_data_export}):
        msg = Config()
        app_session._populate_config_msg(msg)

    assert msg.disable_data_export is disable_data_export


# ---- Tests for handle_backmsg dispatch and small handlers ----


@pytest.mark.parametrize(
    ("field", "handler_name"),
    [
        ("load_git_info", "_handle_git_information_request"),
        ("set_run_on_save", "_handle_set_run_on_save_request"),
        ("stop_script", "_handle_stop_script_request"),
    ],
)
def test_handle_backmsg_dispatches_bool_requests(field: str, handler_name: str) -> None:
    """Test that handle_backmsg routes each boolean BackMsg to its handler."""
    session = _create_test_session()
    msg = BackMsg()
    setattr(msg, field, True)

    with patch.object(session, handler_name) as handler:
        session.handle_backmsg(msg)

    handler.assert_called_once()


def test_handle_backmsg_dispatches_file_urls_request() -> None:
    """Test that handle_backmsg routes a file_urls_request to its handler."""
    session = _create_test_session()
    msg = BackMsg()
    msg.file_urls_request.request_id = "some_request_id"

    with patch.object(session, "_handle_file_urls_request") as handler:
        session.handle_backmsg(msg)

    handler.assert_called_once()


def test_handle_backmsg_unknown_type_logs_warning() -> None:
    """Test that an unrecognized BackMsg type logs a warning instead of raising."""
    session = _create_test_session()

    with patch.object(app_session, "_LOGGER") as patched_logger:
        # An empty BackMsg has no oneof "type" set, so no handler matches.
        session.handle_backmsg(BackMsg())

    patched_logger.warning.assert_called_once()


def test_handle_stop_script_request_forwards_to_scriptrunner() -> None:
    """Test that _handle_stop_script_request delegates to request_script_stop."""
    session = _create_test_session()

    with patch.object(session, "request_script_stop") as request_stop:
        session._handle_stop_script_request()

    request_stop.assert_called_once()


def test_request_rerun_after_shutdown_is_discarded() -> None:
    """Test that a rerun request is ignored once shutdown has been requested."""
    session = _create_test_session()
    session._state = AppSessionState.SHUTDOWN_REQUESTED

    with patch.object(session, "_create_scriptrunner") as create_scriptrunner:
        session.request_rerun(None)

    create_scriptrunner.assert_not_called()


def test_clear_user_info_rejects_all_reconnect_identities() -> None:
    """Test that clear_user_info empties user info and rejects every reconnect identity."""
    session = _create_test_session()
    assert session._user_info != {}
    assert session.matches_user_info({"email": "test@example.com"}) is True

    session.clear_user_info()

    assert session._user_info == {}
    assert session.matches_user_info({}) is False
    assert session.matches_user_info({"email": "other@example.com"}) is False
    assert session.is_resumable() is False


def test_matches_user_info_does_not_observe_concurrent_clear_as_anonymous() -> None:
    """A clear during identity comparison cannot make the anonymous dict match."""
    session = _create_test_session()
    clear_threads: list[threading.Thread] = []
    raced = False

    class _OwnerDict(dict[str, str | bool | dict[str, str] | None]):
        __hash__ = None  # type: ignore[assignment]

        def __eq__(self, other: object) -> bool:
            nonlocal raced
            if other == {} and not raced:
                raced = True
                thread = threading.Thread(target=session.clear_user_info)
                clear_threads.append(thread)
                thread.start()
                # clear_user_info needs the lock this comparison holds.
                thread.join(timeout=0.05)
                assert thread.is_alive()
                assert "email" in self
            return dict.__eq__(self, other)

    session._user_info = _OwnerDict(session._user_info)

    assert session.matches_user_info({}) is False
    assert len(clear_threads) == 1
    clear_threads[0].join(timeout=1)
    assert not clear_threads[0].is_alive()
    assert session._user_info == {}
    assert session.matches_user_info({}) is False


def test_on_secrets_file_changed_triggers_source_change() -> None:
    """Test that a secrets file change is handled like a source file change."""
    session = _create_test_session()

    with patch.object(session, "_on_source_file_changed") as on_source_changed:
        session._on_secrets_file_changed(None)

    on_source_changed.assert_called_once_with()


def test_create_file_change_message_marks_script_changed() -> None:
    """Test that _create_file_change_message flags a script change on disk."""
    session = _create_test_session()

    msg = session._create_file_change_message()

    assert msg.session_event.script_changed_on_disk is True


async def _run_close_from_running_loop(loop: asyncio.AbstractEventLoop) -> bool:
    _close_script_event_loop(loop)
    return loop.is_closed()


def test_close_script_event_loop_while_runtime_loop_is_running() -> None:
    """_close_script_event_loop closes the loop even when called from within
    a running asyncio event loop, without raising RuntimeError."""
    script_loop = asyncio.new_event_loop()

    runtime_loop = asyncio.new_event_loop()
    try:
        closed = runtime_loop.run_until_complete(
            _run_close_from_running_loop(script_loop)
        )
    finally:
        runtime_loop.close()

    assert closed, "script_loop must be closed after _close_script_event_loop"


def test_close_script_event_loop_propagates_unrelated_runtime_error() -> None:
    """Best-effort closure does not hide RuntimeErrors from a stopped loop."""
    script_loop = MagicMock(spec=asyncio.AbstractEventLoop)
    script_loop.is_closed.return_value = False
    script_loop.is_running.return_value = False
    script_loop.close.side_effect = RuntimeError("unrelated close failure")

    with (
        patch("streamlit.runtime.app_session.asyncio.all_tasks", return_value=set()),
        patch(
            "streamlit.runtime.app_session.asyncio.get_running_loop",
            return_value=MagicMock(spec=asyncio.AbstractEventLoop),
        ),
        pytest.raises(RuntimeError, match="unrelated close failure"),
    ):
        _close_script_event_loop(script_loop)


def test_close_script_event_loop_cancels_pending_tasks() -> None:
    """When no other loop is running on this thread, pending tasks are cancelled
    and drained before the script loop is closed."""
    script_loop = asyncio.new_event_loop()

    async def _linger() -> None:
        await asyncio.sleep(3600)

    task = script_loop.create_task(_linger())

    _close_script_event_loop(script_loop)

    assert script_loop.is_closed()
    assert task.done()
    assert task.cancelled() or isinstance(task.exception(), asyncio.CancelledError)


def test_close_script_event_loop_ignores_an_already_closed_loop() -> None:
    """Closing an already closed loop is a no-op instead of failing to drain it."""
    script_loop = asyncio.new_event_loop()
    script_loop.close()

    _close_script_event_loop(script_loop)

    assert script_loop.is_closed()


@patch("streamlit.env_util.IS_EMSCRIPTEN", True)
def test_close_script_event_loop_leaves_the_host_loop_alone_on_emscripten() -> None:
    """On Emscripten (Pyodide), session teardown neither drains nor closes the loop.

    The session reuses the host's loop there, so it is not the session's to close.
    """
    script_loop = MagicMock(spec=asyncio.AbstractEventLoop)
    script_loop.is_closed.return_value = False
    script_loop.is_running.return_value = False

    _close_script_event_loop(script_loop)

    script_loop.run_until_complete.assert_not_called()
    script_loop.close.assert_not_called()


@patch("streamlit.env_util.IS_EMSCRIPTEN", True)
def test_session_reuses_the_running_loop_on_emscripten() -> None:
    """On Emscripten (Pyodide), the session runs scripts on the host's running loop."""
    running_loop = MagicMock(spec=asyncio.AbstractEventLoop)

    with patch(
        "streamlit.runtime.app_session.asyncio.new_event_loop"
    ) as mock_new_event_loop:
        session = _create_test_session(event_loop=running_loop)

    assert session._script_event_loop is running_loop
    mock_new_event_loop.assert_not_called()


@pytest.mark.parametrize(
    ("is_running_results", "close_error"),
    [
        pytest.param([False, True], None, id="started_before_close"),
        pytest.param(
            [False, False, True],
            RuntimeError("Cannot close a running event loop"),
            id="started_during_close",
        ),
    ],
)
def test_close_script_event_loop_defers_when_loop_starts_running(
    is_running_results: list[bool], close_error: RuntimeError | None
) -> None:
    """If another thread starts the loop during teardown, closure is deferred
    with a warning instead of raising.
    """
    script_loop = MagicMock(spec=asyncio.AbstractEventLoop)
    script_loop.is_closed.return_value = False
    script_loop.is_running.side_effect = is_running_results
    script_loop.close.side_effect = close_error

    with (
        patch("streamlit.runtime.app_session.asyncio.all_tasks", return_value=set()),
        patch(
            "streamlit.runtime.app_session.asyncio.get_running_loop",
            return_value=MagicMock(spec=asyncio.AbstractEventLoop),
        ),
        patch.object(app_session, "_LOGGER") as patched_logger,
    ):
        _close_script_event_loop(script_loop)

    assert script_loop.close.call_count == (0 if close_error is None else 1)
    patched_logger.warning.assert_called_once()
    assert (
        "Deferring script event loop closure"
        in patched_logger.warning.call_args.args[0]
    )


def test_handle_backmsg_rerun_script_requests_rerun_with_client_state() -> None:
    """A rerun_script BackMsg requests a rerun with the message's client state."""
    session = _create_test_session()
    msg = BackMsg()
    msg.rerun_script.query_string = "foo=bar"
    msg.rerun_script.page_script_hash = "page_hash"

    with patch.object(session, "request_rerun") as request_rerun:
        session.handle_backmsg(msg)

    request_rerun.assert_called_once_with(msg.rerun_script)


@pytest.mark.anyio
@pytest.mark.usefixtures("distinct_scriptrunners")
async def test_heartbeat_reply_survives_full_rerun() -> None:
    """Deliver a queued heartbeat reply once after a full rerun starts."""
    session = _create_test_session(asyncio.get_running_loop())
    session.handle_backmsg(BackMsg(app_heartbeat=True))
    runner = _start_runner(session)

    try:
        session._handle_scriptrunner_event_on_event_loop(
            sender=runner,
            event=ScriptRunnerEvent.SCRIPT_STARTED,
            page_script_hash=session.page_script_hash,
            run_descriptor=RunDescriptor.create(),
        )

        assert [
            msg.heartbeat_ack
            for msg in session.flush_browser_queue()
            if msg.HasField("heartbeat_ack")
        ] == [True]
        assert not session.flush_browser_queue()
    finally:
        _handle_shutdown(session, runner)
        session.shutdown()


def test_enqueue_forward_msg_notifies_message_enqueued_callback() -> None:
    """Enqueuing a message invokes the session's message_enqueued_callback."""
    callback = MagicMock()
    session = _create_test_session(message_enqueued_callback=callback)
    msg = ForwardMsg()
    msg.script_finished = ForwardMsg.FINISHED_SUCCESSFULLY

    session._enqueue_forward_msg(msg)

    callback.assert_called_once_with()
    assert session._browser_queue._queue == [msg]


def test_create_exception_message_survives_marshalling_failure() -> None:
    """A failure while marshalling an exception is logged and an empty message
    is returned instead of replacing the original failure.
    """
    session = _create_test_session()

    with (
        patch.object(
            app_session.exception_utils,
            "marshall",
            side_effect=RuntimeError("marshall failed"),
        ),
        patch.object(app_session, "_LOGGER") as patched_logger,
    ):
        msg = session._create_exception_message(ValueError("original"))

    patched_logger.exception.assert_called_once_with(
        "Failed to marshall exception for the frontend"
    )
    assert not msg.HasField("delta")


def test_create_exception_message_delta_path() -> None:
    """The exception for a failed browser request is the main container's first element.

    ``handle_backmsg_exception`` clears that container with a stand-in run
    before sending this message, so index 0 is the empty slot.
    """
    session = _create_test_session()

    msg = session._create_exception_message(RuntimeError("I am error"))

    assert list(msg.metadata.delta_path) == [RootContainer.MAIN, 0]
    assert msg.delta.new_element.WhichOneof("type") == "exception"


# ---- Tests for the settle signal ----


@pytest.fixture
def distinct_scriptrunners() -> Iterator[MagicMock]:
    """Patch ScriptRunner so each runner a session creates is a distinct mock."""
    with patch(
        "streamlit.runtime.app_session.ScriptRunner",
        side_effect=lambda **_: MagicMock(),
    ) as scriptrunner_class:
        yield scriptrunner_class


@pytest.fixture
def mock_runtime_instance() -> Iterator[MagicMock]:
    """Install a mocked Runtime singleton, which session teardown reads."""
    mock_runtime = MagicMock(spec=Runtime)
    mock_runtime.media_file_mgr = MediaFileManager(
        MemoryMediaFileStorage("/mock/media")
    )
    Runtime._instance = mock_runtime
    yield mock_runtime
    Runtime._instance = None


def _start_runner(session: AppSession) -> ScriptRunner:
    """Start a run on ``session`` and return the runner it created."""
    session.request_rerun(None)
    assert session._scriptrunner is not None
    return session._scriptrunner


def _handle_shutdown(session: AppSession, runner: ScriptRunner) -> None:
    """Handle ``runner``'s SHUTDOWN event as the session's event loop would."""
    session._handle_scriptrunner_event_on_event_loop(
        sender=runner, event=ScriptRunnerEvent.SHUTDOWN
    )


def _handle_enqueue(session: AppSession, runner: ScriptRunner) -> ForwardMsg:
    """Handle a message ``runner`` enqueues and return that message."""
    msg = ForwardMsg()
    msg.script_finished = ForwardMsg.FINISHED_SUCCESSFULLY
    session._handle_scriptrunner_event_on_event_loop(
        sender=runner, event=ScriptRunnerEvent.ENQUEUE_FORWARD_MSG, forward_msg=msg
    )
    return msg


def _create_tracked_session(*args: Any, **kwargs: Any) -> AppSession:
    """Create a test session that tracks settling, as agent sessions do."""
    session = _create_test_session(*args, **kwargs)
    session.track_settling()
    return session


def _flush_and_send(session: AppSession) -> list[ForwardMsg]:
    """Flush the session and confirm the batch was sent, as the Runtime loop does."""
    msgs = session.flush_browser_queue()
    session.on_flushed_messages_sent()
    return msgs


def test_new_session_is_settled() -> None:
    """A session that never ran is settled."""
    assert _create_tracked_session().is_settled


@pytest.mark.usefixtures("distinct_scriptrunners")
def test_creating_a_runner_unsettles_the_session() -> None:
    """Starting a run unsettles the session."""
    session = _create_tracked_session()

    _start_runner(session)

    assert not session.is_settled


@pytest.mark.anyio
@pytest.mark.usefixtures("distinct_scriptrunners")
async def test_shutdown_requests_the_flush_cycle_that_settles() -> None:
    """With nothing queued, the flush cycle SHUTDOWN requests settles the session."""
    on_enqueued = MagicMock()
    session = _create_tracked_session(
        asyncio.get_running_loop(), message_enqueued_callback=on_enqueued
    )
    runner = _start_runner(session)

    _handle_shutdown(session, runner)

    assert not session.is_settled
    on_enqueued.assert_called_once()
    _flush_and_send(session)
    assert session.is_settled


@pytest.mark.anyio
@pytest.mark.usefixtures("distinct_scriptrunners")
async def test_shutdown_settles_only_once_trailing_messages_are_sent() -> None:
    """Neither flushing the trailing messages nor a send confirmed while they
    are still queued settles the session; their own confirmed send does.
    """
    session = _create_tracked_session(asyncio.get_running_loop())
    runner = _start_runner(session)
    trailing_msg = _handle_enqueue(session, runner)
    _handle_shutdown(session, runner)

    # The end of a batch flushed before the trailing message was enqueued.
    session.on_flushed_messages_sent()
    assert not session.is_settled

    assert session.flush_browser_queue() == [trailing_msg]
    assert not session.is_settled

    session.on_flushed_messages_sent()
    assert session.is_settled


@pytest.mark.anyio
@pytest.mark.usefixtures("distinct_scriptrunners")
async def test_shutdown_from_replaced_runner_is_ignored() -> None:
    """Only the current runner's SHUTDOWN settles the session."""
    session = _create_tracked_session(asyncio.get_running_loop())
    with patch_config_options({"runner.fastReruns": True}):
        replaced_runner = _start_runner(session)
        _start_runner(session)

    _handle_shutdown(session, replaced_runner)
    _flush_and_send(session)

    assert not session.is_settled


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("state_before_shutdown", "expected_status_msgs"),
    [
        # The replaced runner's run was still going, and its replacement was
        # stopped before its own run started, so no stop event reset the state.
        (AppSessionState.APP_IS_RUNNING, 1),
        # A run that finished already reported it, so no extra message is sent.
        (AppSessionState.APP_NOT_RUNNING, 0),
    ],
)
@pytest.mark.usefixtures("distinct_scriptrunners")
async def test_shutdown_of_current_runner_reports_not_running(
    state_before_shutdown: AppSessionState, expected_status_msgs: int
) -> None:
    """Handling the current runner's SHUTDOWN marks the session as not running.

    A runner stopped before its first run sends no stop event, so this ends the
    browser's "Stopping..." state. That runner reports no client state, so the
    session keeps the one later run_on_save reruns start from.
    """
    session = _create_test_session(asyncio.get_running_loop())
    session._client_state.query_string = "a=1"
    with patch_config_options({"runner.fastReruns": True}):
        _start_runner(session)
        session._state = state_before_shutdown
        runner = _start_runner(session)
    session.request_script_stop()

    _handle_shutdown(session, runner)

    assert session._state == AppSessionState.APP_NOT_RUNNING
    assert session._client_state.query_string == "a=1"
    status_msgs = [
        msg.session_status_changed
        for msg in session.flush_browser_queue()
        if msg.HasField("session_status_changed")
    ]
    assert len(status_msgs) == expected_status_msgs
    assert not any(status.script_is_running for status in status_msgs)


@pytest.mark.anyio
@pytest.mark.usefixtures("distinct_scriptrunners")
async def test_runner_created_before_the_send_cancels_the_pending_settle() -> None:
    """A new run cancels a pending settle, and its own SHUTDOWN arms a new one."""
    session = _create_tracked_session(asyncio.get_running_loop())
    first_runner = _start_runner(session)
    _handle_shutdown(session, first_runner)

    second_runner = _start_runner(session)
    _flush_and_send(session)
    assert not session.is_settled

    _handle_shutdown(session, second_runner)
    _flush_and_send(session)
    assert session.is_settled


@pytest.mark.anyio
async def test_wait_until_settled_returns_at_once_when_settled() -> None:
    """Waiting on a settled session returns without a run."""
    session = _create_tracked_session(asyncio.get_running_loop())

    await asyncio.wait_for(session.wait_until_settled(), timeout=1)


@pytest.mark.anyio
@pytest.mark.usefixtures("distinct_scriptrunners")
async def test_wait_until_settled_keeps_waiting_through_a_new_run() -> None:
    """A settle that a new run undoes before the waiter resumes does not wake it."""
    session = _create_tracked_session(asyncio.get_running_loop())
    first_runner = _start_runner(session)
    waiter = asyncio.create_task(session.wait_until_settled())
    await asyncio.sleep(0)

    _handle_shutdown(session, first_runner)
    _flush_and_send(session)
    second_runner = _start_runner(session)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert not waiter.done()

    _handle_shutdown(session, second_runner)
    _flush_and_send(session)
    await asyncio.wait_for(waiter, timeout=1)


@pytest.mark.anyio
@pytest.mark.usefixtures("distinct_scriptrunners", "mock_runtime_instance")
async def test_session_shutdown_releases_waiter_and_arms_nothing() -> None:
    """Shutting down wakes waiters, and the runner's late SHUTDOWN arms no settle."""
    on_enqueued = MagicMock()
    session = _create_tracked_session(
        asyncio.get_running_loop(), message_enqueued_callback=on_enqueued
    )
    runner = _start_runner(session)
    waiter = asyncio.create_task(session.wait_until_settled())
    await asyncio.sleep(0)

    session.shutdown()
    await asyncio.wait_for(waiter, timeout=1)

    _handle_shutdown(session, runner)
    on_enqueued.assert_not_called()
    assert session.is_settled


def test_dropped_fragment_rerun_leaves_session_settled(
    distinct_scriptrunners: MagicMock,
) -> None:
    """A rerun of a fragment the storage no longer holds starts nothing."""
    session = _create_tracked_session()

    session.request_rerun(ClientState(fragment_id="removed_fragment"))

    distinct_scriptrunners.assert_not_called()
    assert session.is_settled


@pytest.mark.anyio
async def test_a_runner_that_fails_to_start_leaves_the_session_settled() -> None:
    """A failure to start the run reaches the caller, and the session stays
    settled without that runner, so the next rerun starts a new one even with
    fastReruns off instead of queueing into a runner that never ran.
    """
    session = _create_tracked_session(asyncio.get_running_loop())
    failing_runner = MagicMock()
    failing_runner.start.side_effect = RuntimeError("no thread")
    next_runner = MagicMock()

    with (
        patch_config_options({"runner.fastReruns": False}),
        patch(
            "streamlit.runtime.app_session.ScriptRunner",
            side_effect=[failing_runner, next_runner],
        ),
    ):
        with pytest.raises(RuntimeError, match="no thread"):
            session.request_rerun(None)
        assert session.is_settled

        session.request_rerun(None)

    failing_runner.request_rerun.assert_not_called()
    next_runner.start.assert_called_once()
    assert not session.is_settled


@pytest.mark.anyio
@pytest.mark.usefixtures("distinct_scriptrunners")
async def test_an_untracked_session_skips_the_settle_bookkeeping() -> None:
    """A session that does not track settling, such as a browser's, requests
    no extra flush when its runner shuts down and cannot be asked if settled.
    """
    on_enqueued = MagicMock()
    session = _create_test_session(
        asyncio.get_running_loop(), message_enqueued_callback=on_enqueued
    )
    runner = _start_runner(session)

    _handle_shutdown(session, runner)
    _flush_and_send(session)

    on_enqueued.assert_not_called()
    assert not session._settle_pending
    with pytest.raises(RuntimeError, match="track_settling"):
        _ = session.is_settled
    with pytest.raises(RuntimeError, match="track_settling"):
        await session.wait_until_settled()


# ---- Tests for the public session hooks ----


@pytest.mark.anyio
@pytest.mark.usefixtures("distinct_scriptrunners")
async def test_page_script_hash_follows_script_started() -> None:
    """The page script hash is the one the latest run started on."""
    session = _create_test_session(asyncio.get_running_loop())
    runner = _start_runner(session)

    session._handle_scriptrunner_event_on_event_loop(
        sender=runner,
        event=ScriptRunnerEvent.SCRIPT_STARTED,
        page_script_hash="other_page_hash",
        run_descriptor=RunDescriptor.create(),
    )

    assert session.page_script_hash == "other_page_hash"


def test_get_pages_returns_a_copy_of_the_registry() -> None:
    """get_pages lists the default page before navigation and copies the registry."""
    session = _create_test_session()
    main_script_hash = session._pages_manager.main_script_hash
    assert list(session.get_pages()) == [main_script_hash]

    session._pages_manager.set_pages_and_resolve(
        {
            "page_hash": {
                "page_script_hash": "page_hash",
                "page_name": "report",
                "icon": "",
                "script_path": "/fake/report.py",
                "url_pathname": "report",
            }
        }
    )
    pages = session.get_pages()
    pages.clear()

    assert list(session.get_pages()) == ["page_hash"]


def test_has_fragment_follows_the_fragment_storage() -> None:
    """has_fragment is true while the storage holds the fragment, false once cleared."""
    session = _create_test_session()
    assert session.has_fragment("panel") is False

    session._fragment_storage.register("panel", lambda: None)
    assert session.has_fragment("panel") is True

    session._fragment_storage.clear()
    assert session.has_fragment("panel") is False


def test_create_detached_script_run_ctx_shares_state_and_drops_messages() -> None:
    """The detached context reads the session's data and emits nothing."""
    session = _create_test_session()
    session.session_state["greeting"] = "hello"
    context_info = ContextInfo(timezone="Europe/Berlin")

    ctx = session.create_detached_script_run_ctx(
        query_string="a=1", context_info=context_info
    )

    assert ctx.session_id == session.id
    assert ctx.session_state["greeting"] == "hello"
    assert ctx.user_info == {"email": "test@example.com"}
    assert ctx.query_string == "a=1"
    assert ctx.context_info is context_info
    assert ctx.script_requests is None
    assert get_script_run_ctx(suppress_warning=True) is not ctx

    def enqueue_with_thread_state() -> None:
        ThreadState.initialize()
        msg = ForwardMsg()
        msg.script_finished = ForwardMsg.FINISHED_SUCCESSFULLY
        ctx.enqueue(msg)

    contextvars.copy_context().run(enqueue_with_thread_state)
    assert session.flush_browser_queue() == []


def test_callable_entrypoint_skips_local_sources_watcher_and_wires_session() -> None:
    """Callable entrypoints disable LocalSourcesWatcher and pages/ while keeping config/secrets watchers."""

    def main() -> None:
        return None

    with (
        patch(
            "streamlit.runtime.app_session.asyncio.get_running_loop",
            return_value=MagicMock(),
        ),
        patch("streamlit.runtime.app_session.LocalSourcesWatcher") as mock_watcher,
        patch(
            "streamlit.runtime.app_session.config.on_config_parsed",
            return_value=MagicMock(),
        ) as mock_on_config_parsed,
        patch(
            "streamlit.runtime.app_session.secrets_singleton.file_change_listener.connect"
        ) as mock_secrets_connect,
        patch("streamlit.runtime.app_session.ScriptRunner") as mock_scriptrunner,
    ):
        session = AppSession(
            script_data=ScriptData("/fake/script_path.py", script_entrypoint=main),
            uploaded_file_manager=MagicMock(spec=UploadedFileManager),
            script_cache=MagicMock(),
            message_enqueued_callback=None,
            user_info={"email": "test@example.com"},
        )
        try:
            mock_watcher.assert_not_called()
            assert session._local_sources_watcher is None
            assert session._pages_manager._disable_pages_directory is True
            mock_on_config_parsed.assert_called_once()
            mock_secrets_connect.assert_called_once()

            # Reconnecting (disconnect + register_file_watchers) still does not
            # create LocalSourcesWatcher.
            session.disconnect_file_watchers()
            session.register_file_watchers()
            mock_watcher.assert_not_called()
            assert session._local_sources_watcher is None
            assert mock_on_config_parsed.call_count == 2
            assert mock_secrets_connect.call_count == 2

            session._create_scriptrunner(initial_rerun_data=RerunData())
            assert mock_scriptrunner.call_args.kwargs["script_entrypoint"] is main
            assert mock_scriptrunner.call_args.kwargs["local_sources_watcher"] is None

            # Callable sessions disable allow_run_on_save so the developer menu
            # does not advertise a non-functional Auto rerun toggle.
            with patch_config_options({"server.allowRunOnSave": True}):
                new_session_msg = session._create_new_session_message(
                    page_script_hash="",
                    run_descriptor=RunDescriptor.create(),
                )
            assert new_session_msg.new_session.config.allow_run_on_save is False
        finally:
            session.shutdown()


@pytest.mark.parametrize(
    ("config_value", "expected"),
    [
        ("auto", Config.ToolbarMode.AUTO),
        ("developer", Config.ToolbarMode.DEVELOPER),
        ("viewer", Config.ToolbarMode.VIEWER),
        ("minimal", Config.ToolbarMode.MINIMAL),
    ],
    ids=["auto", "developer", "viewer", "minimal"],
)
def test_get_toolbar_mode_valid_values(
    config_value: str, expected: Config.ToolbarMode.ValueType
) -> None:
    """Valid ``client.toolbarMode`` values resolve to their protobuf enum."""
    with patch_config_options({"client.toolbarMode": config_value}):
        assert app_session._get_toolbar_mode() == expected


def test_get_toolbar_mode_invalid_value_raises() -> None:
    """An invalid ``client.toolbarMode`` raises ValueError listing allowed values."""
    with (
        patch_config_options({"client.toolbarMode": "invalid"}),
        pytest.raises(
            ValueError,
            match=r"client\.toolbarMode.*auto, developer, viewer, minimal.*invalid",
        ),
    ):
        app_session._get_toolbar_mode()
