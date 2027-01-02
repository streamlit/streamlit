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

"""Tests ScriptRunner functionality"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import time
import unittest
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, PropertyMock, call, patch

import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.delta_generator import DeltaGenerator
from streamlit.delta_generator_singletons import context_dg_stack
from streamlit.elements.exception import _GENERIC_UNCAUGHT_EXCEPTION_TEXT
from streamlit.proto.WidgetStates_pb2 import WidgetState, WidgetStates
from streamlit.runtime import Runtime
from streamlit.runtime.caching.storage.dummy_cache_storage import (
    MemoryCacheStorageManager,
)
from streamlit.runtime.forward_msg_queue import ForwardMsgQueue
from streamlit.runtime.fragment import (
    MemoryFragmentStorage,
    _fragment,
)
from streamlit.runtime.media_file_manager import MediaFileManager
from streamlit.runtime.memory_media_file_storage import MemoryMediaFileStorage
from streamlit.runtime.memory_uploaded_file_manager import MemoryUploadedFileManager
from streamlit.runtime.pages_manager import PagesManager
from streamlit.runtime.parallel_coordinator import ParallelFragmentCoordinator
from streamlit.runtime.scriptrunner import (
    RerunData,
    RerunException,
    RunDescriptor,
    ScriptRunner,
    ScriptRunnerEvent,
    StopException,
)
from streamlit.runtime.scriptrunner import script_runner as script_runner_module
from streamlit.runtime.scriptrunner.script_cache import ScriptCache
from streamlit.runtime.scriptrunner.script_runner import (
    _clean_problem_modules,
    _log_if_error,
    _recording_parallel_fragment_wait,
)
from streamlit.runtime.scriptrunner_utils.script_requests import (
    ScriptRequest,
    ScriptRequests,
    ScriptRequestType,
)
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    ThreadState,
    get_script_run_ctx,
)
from streamlit.runtime.state.session_state import SessionState
from tests import testutil

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from streamlit.proto.Delta_pb2 import Delta
    from streamlit.proto.Element_pb2 import Element
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
    from streamlit.proto.PageProfile_pb2 import PageProfile

text_utf = "complete! 👨‍🎤"
text_utf2 = "complete2! 👨‍🎤"
text_no_encoding = text_utf
text_latin = "complete! ð\x9f\x91¨â\x80\x8dð\x9f\x8e¤"

# Cache-waiter tests disable runner.postScriptGC because its gc.collect(2)
# runs on the script thread after every execution (including between reruns)
# and can outlast these tests' waits under coverage. This timeout is only
# slack for a busy runner.
_CACHE_WAITER_THREAD_TIMEOUT_SECS = 5
# CPU clocks advance in steps of about 15.6 ms on Windows, so readings from
# different clocks can differ by a step.
_CPU_CLOCK_SLACK_US = 20_000


def _create_widget(id: str, states: WidgetStates) -> WidgetState:
    """
    Returns
    -------
    streamlit.proto.WidgetStates_pb2.WidgetState

    """
    states.widgets.add().id = id
    return states.widgets[-1]


def _is_control_event(event: ScriptRunnerEvent) -> bool:
    """True if the given ScriptRunnerEvent is a 'control' event, as opposed
    to a 'data' event.
    """
    # There's only one data event type.
    return event != ScriptRunnerEvent.ENQUEUE_FORWARD_MSG


def _finished_run_ctx(*, has_script_started: bool) -> MagicMock:
    """A ScriptRunContext stand-in for calling ``_on_script_finished`` directly."""
    ctx = MagicMock()
    ctx.has_script_started = has_script_started
    ctx.shared.widget_ids_this_run.snapshot.return_value = frozenset()
    return ctx


class ScriptRunnerTest(unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        mock_runtime = MagicMock(spec=Runtime)
        mock_runtime.media_file_mgr = MediaFileManager(
            MemoryMediaFileStorage("/mock/media")
        )
        mock_runtime.media_file_mgr.hold_session_refs = MagicMock()
        Runtime._instance = mock_runtime

    def tearDown(self) -> None:
        super().tearDown()
        Runtime._instance = None

    def test_startup_shutdown(self):
        """Test that we can create and shut down a ScriptRunner."""
        scriptrunner = TestScriptRunner("good_script.py")

        # Request that the ScriptRunner stop before it even starts, so that
        # it doesn't start the script at all.
        scriptrunner.request_stop()

        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        self._assert_control_events(scriptrunner, [ScriptRunnerEvent.SHUTDOWN])
        self._assert_text_deltas(scriptrunner, [])

    def test_stop_during_source_watcher_hook_skips_the_run(self) -> None:
        """A runner stopped while the source watcher's hook waits doesn't start its run.

        A fastRerun replacement may already be running by then, so the stopped
        runner must not move the session's media references aside. It puts
        back the refs it still holds, which a callback rerun leaves held for
        the next run, because AppSession ignores a replaced runner's SHUTDOWN.
        Its context was never filled, so SHUTDOWN reports no client state.
        """
        mock_runtime = Runtime._instance
        assert mock_runtime is not None
        mock_runtime.media_file_mgr.release_held_refs = MagicMock()
        scriptrunner = TestScriptRunner("good_script.py")
        watcher = MagicMock()
        watcher.on_script_run.side_effect = scriptrunner.request_stop
        scriptrunner._local_sources_watcher = watcher

        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        watcher.on_script_run.assert_called_once()
        self._assert_control_events(scriptrunner, [ScriptRunnerEvent.SHUTDOWN])
        assert scriptrunner.event_data[-1]["client_state"] is None
        mock_runtime.media_file_mgr.hold_session_refs.assert_not_called()
        for manager in (mock_runtime.media_file_mgr, mock_runtime.dataframe_source_mgr):
            manager.release_held_refs.assert_called_once_with(
                holder=scriptrunner._ref_holder, restore=True
            )

    def test_script_thread_is_daemon(self) -> None:
        """The script thread must be a daemon so the process can exit when the
        user script is stuck in a tight loop with no st.* interrupt points.
        """
        scriptrunner = TestScriptRunner("good_script.py")
        # Stop before the script runs so we don't actually execute it; we only
        # care about the thread's daemon flag, which is set in start().
        scriptrunner.request_stop()
        scriptrunner.start()
        try:
            assert scriptrunner._script_thread is not None
            assert scriptrunner._script_thread.daemon is True
        finally:
            scriptrunner.join()

    def test_start_raises_if_already_started(self) -> None:
        """ScriptRunner.start() may be called only once."""
        scriptrunner = TestScriptRunner("good_script.py")
        scriptrunner.request_stop()
        scriptrunner.start()
        try:
            with pytest.raises(RuntimeError, match="already started"):
                scriptrunner.start()
        finally:
            scriptrunner.join()

    def test_yield_on_enqueue(self):
        """Make sure we try to handle execution control requests whenever
        our _enqueue_forward_msg function is called.
        """
        # Create a TestScriptRunner. We won't actually be starting its
        # script thread - instead, we'll manually call _enqueue_forward_msg on it, and
        # pretend we're in the script thread.
        runner = TestScriptRunner("not_a_script.py")
        runner._is_in_script_thread = MagicMock(return_value=True)

        # Mock the call to _maybe_handle_execution_control_request.
        # This is what we're testing gets called or not.
        maybe_handle_execution_control_request_mock = MagicMock()
        runner._maybe_handle_execution_control_request = (
            maybe_handle_execution_control_request_mock
        )

        # Enqueue a ForwardMsg on the runner
        mock_msg = MagicMock()
        runner._enqueue_forward_msg(mock_msg)

        # Ensure the ForwardMsg was delivered to event listeners.
        self._assert_forward_msgs(runner, [mock_msg])

        # maybe_handle_execution_control_request should be called by the
        # enqueue function.
        assert maybe_handle_execution_control_request_mock.call_count == 1

    def test_dont_enqueue_with_pending_script_request(self):
        """No ForwardMsgs are enqueued when the ScriptRunner has
        a STOP or RERUN request.
        """
        # Create a ScriptRunner and pretend that we've already started
        # executing.
        runner = TestScriptRunner("not_a_script.py")
        runner._is_in_script_thread = MagicMock(return_value=True)
        runner._execing = True
        runner._requests._state = ScriptRequestType.CONTINUE

        # Enqueue a ForwardMsg on the runner, and ensure it's delivered
        # to event listeners. (We're not stopped yet.)
        mock_msg = MagicMock()
        runner._enqueue_forward_msg(mock_msg)
        self._assert_forward_msgs(runner, [mock_msg])

        runner.clear_forward_msgs()

        # Now, "stop" our ScriptRunner. Enqueuing should result in
        # a StopException being raised, and no message enqueued.
        runner._requests.request_stop()
        with pytest.raises(StopException):
            runner._enqueue_forward_msg(MagicMock())
        self._assert_forward_msgs(runner, [])

        # And finally, request a rerun. Enqueuing should result in
        # a RerunException being raised and no message enqueued.
        runner._requests = ScriptRequests()
        runner.request_rerun(RerunData())
        with pytest.raises(RerunException):
            runner._enqueue_forward_msg(MagicMock())
        self._assert_forward_msgs(runner, [])

    def test_maybe_handle_execution_control_request(self):
        """maybe_handle_execution_control_request should no-op if called
        from another thread.
        """
        runner = TestScriptRunner("not_a_script.py")
        runner._execing = True

        # Mock ScriptRequests.on_scriptrunner_yield(). It will return a fake
        # rerun request.
        requests_mock = MagicMock()
        requests_mock.on_scriptrunner_yield = MagicMock(
            return_value=ScriptRequest(ScriptRequestType.RERUN, RerunData())
        )
        runner._requests = requests_mock

        # If _is_in_script_thread is False, our request shouldn't get popped
        runner._is_in_script_thread = MagicMock(return_value=False)
        runner._maybe_handle_execution_control_request()
        requests_mock.on_scriptrunner_yield.assert_not_called()

        # If _is_in_script_thread is True, our rerun request should get
        # popped (and this will result in a RerunException being raised).
        runner._is_in_script_thread = MagicMock(return_value=True)
        with pytest.raises(RerunException):
            runner._maybe_handle_execution_control_request()
        requests_mock.on_scriptrunner_yield.assert_called_once()

    def test_run_script_in_loop(self):
        """_run_script_thread should continue re-running its script
        while it has pending rerun requests."""
        scriptrunner = TestScriptRunner("not_a_script.py")

        # ScriptRequests.on_scriptrunner_ready will return 3 rerun requests,
        # and then stop.
        on_scriptrunner_ready_mock = MagicMock()
        on_scriptrunner_ready_mock.side_effect = [
            ScriptRequest(ScriptRequestType.RERUN, RerunData()),
            ScriptRequest(ScriptRequestType.RERUN, RerunData()),
            ScriptRequest(ScriptRequestType.RERUN, RerunData()),
            ScriptRequest(ScriptRequestType.STOP),
        ]

        scriptrunner._requests.on_scriptrunner_ready = on_scriptrunner_ready_mock

        run_script_mock = MagicMock()
        scriptrunner._run_script = run_script_mock

        scriptrunner.start()
        scriptrunner.join()

        # _run_script should have been called 3 times, once for each
        # RERUN request.
        self._assert_no_exceptions(scriptrunner)
        assert run_script_mock.call_count == 3

    def test_internal_base_exception_emits_shutdown_once(self):
        """An unexpected BaseException emits exactly one SHUTDOWN.

        It fails before any run fills the context, so SHUTDOWN reports no
        client state.
        """
        scriptrunner = TestScriptRunner("not_a_script.py")
        primary_error = BaseException("internal failure")
        scriptrunner._requests.on_scriptrunner_ready = MagicMock(
            side_effect=primary_error
        )

        try:
            scriptrunner.start()
            scriptrunner.join()

            assert scriptrunner.script_thread_exceptions == [primary_error]
            assert scriptrunner.events == [ScriptRunnerEvent.SHUTDOWN]
            assert scriptrunner.event_data[0]["client_state"] is None
        finally:
            scriptrunner._test_event_loop.close()

    @parameterized.expand(
        [
            ("system_exit", SystemExit),
            ("keyboard_interrupt", KeyboardInterrupt),
        ]
    )
    def test_user_control_exception_emits_shutdown_once(
        self, _name: str, exception_type: type[BaseException]
    ):
        """User control exceptions escape as primary errors after SHUTDOWN."""
        scriptrunner = TestScriptRunner("not_a_script.py")
        user_code = compile(
            f"raise {exception_type.__name__}('user interrupt')",
            scriptrunner._main_script_path,
            "exec",
        )
        scriptrunner._script_cache.get_bytecode = MagicMock(return_value=user_code)

        scriptrunner.start()
        scriptrunner.join()

        assert len(scriptrunner.script_thread_exceptions) == 1
        assert type(scriptrunner.script_thread_exceptions[0]) is exception_type
        assert str(scriptrunner.script_thread_exceptions[0]) == "user interrupt"
        assert scriptrunner.events.count(ScriptRunnerEvent.SHUTDOWN) == 1

    def test_context_setup_failure_emits_shutdown_without_client_state(self):
        """Context setup failure emits SHUTDOWN without client state."""
        scriptrunner = TestScriptRunner("not_a_script.py")
        setup_error = RuntimeError("context setup failed")

        try:
            with patch.object(
                script_runner_module, "ScriptRunContext", side_effect=setup_error
            ):
                scriptrunner.start()
                scriptrunner.join()

            assert scriptrunner.script_thread_exceptions == [setup_error]
            assert scriptrunner.events == [ScriptRunnerEvent.SHUTDOWN]
            assert scriptrunner.event_data[0]["client_state"] is None
        finally:
            scriptrunner._test_event_loop.close()

    def test_shutdown_receiver_failure_does_not_mask_primary_exception(self):
        """Receiver RuntimeError does not replace an escaping runner error."""
        scriptrunner = TestScriptRunner("not_a_script.py")
        primary_error = RuntimeError("primary failure")
        dispatch_error = RuntimeError("dispatch failure")
        scriptrunner._requests.on_scriptrunner_ready = MagicMock(
            side_effect=primary_error
        )

        def fail_on_shutdown(
            _sender: ScriptRunner | None, event: ScriptRunnerEvent, **_kwargs: Any
        ) -> None:
            if event == ScriptRunnerEvent.SHUTDOWN:
                raise dispatch_error

        scriptrunner.on_event.connect(fail_on_shutdown, weak=False)

        try:
            with patch.object(script_runner_module, "_LOGGER") as patched_logger:
                scriptrunner.start()
                scriptrunner.join()

            assert scriptrunner.script_thread_exceptions == [primary_error]
            assert scriptrunner.events.count(ScriptRunnerEvent.SHUTDOWN) == 1
            patched_logger.exception.assert_called_once()
        finally:
            scriptrunner._test_event_loop.close()

    def test_shutdown_receiver_failure_propagates_on_normal_termination(self):
        """Receiver RuntimeError propagates when no runner error is active."""
        scriptrunner = TestScriptRunner("not_a_script.py")
        dispatch_error = RuntimeError("dispatch failure")
        scriptrunner.request_stop()

        def fail_on_shutdown(
            _sender: ScriptRunner | None, event: ScriptRunnerEvent, **_kwargs: Any
        ) -> None:
            if event == ScriptRunnerEvent.SHUTDOWN:
                raise dispatch_error

        scriptrunner.on_event.connect(fail_on_shutdown, weak=False)

        try:
            scriptrunner.start()
            scriptrunner.join()

            assert scriptrunner.script_thread_exceptions == [dispatch_error]
            assert scriptrunner.events.count(ScriptRunnerEvent.SHUTDOWN) == 1
        finally:
            scriptrunner._test_event_loop.close()

    def test_shutdown_receiver_base_exception_replaces_primary_exception(self):
        """A receiver BaseException follows normal propagation semantics."""

        class ReceiverControlFlow(BaseException):
            pass

        scriptrunner = TestScriptRunner("not_a_script.py")
        primary_error = RuntimeError("primary failure")
        dispatch_error = ReceiverControlFlow("dispatch control flow")
        scriptrunner._requests.on_scriptrunner_ready = MagicMock(
            side_effect=primary_error
        )

        def fail_on_shutdown(
            _sender: ScriptRunner | None, event: ScriptRunnerEvent, **_kwargs: Any
        ) -> None:
            if event == ScriptRunnerEvent.SHUTDOWN:
                raise dispatch_error

        scriptrunner.on_event.connect(fail_on_shutdown, weak=False)
        scriptrunner.start()
        scriptrunner.join()

        assert scriptrunner.script_thread_exceptions == [dispatch_error]
        assert scriptrunner.events.count(ScriptRunnerEvent.SHUTDOWN) == 1

    def test_shutdown_notification_follows_event_loop_detachment(self):
        """Receivers run after loop references are cleared."""
        scriptrunner = TestScriptRunner("not_a_script.py")
        scriptrunner.request_stop()
        loop_references: list[asyncio.AbstractEventLoop | None] = []
        current_loop_is_detached: list[bool] = []

        def inspect_shutdown(
            _sender: ScriptRunner | None, event: ScriptRunnerEvent, **_kwargs: Any
        ) -> None:
            if event != ScriptRunnerEvent.SHUTDOWN:
                return
            loop_references.append(scriptrunner._event_loop)
            with pytest.raises(RuntimeError):
                asyncio.get_event_loop()
            current_loop_is_detached.append(True)

        scriptrunner.on_event.connect(inspect_shutdown, weak=False)

        try:
            scriptrunner.start()
            scriptrunner.join()

            self._assert_no_exceptions(scriptrunner)
            assert loop_references == [None]
            assert current_loop_is_detached == [True]
        finally:
            scriptrunner._test_event_loop.close()

    @parameterized.expand(
        [
            ("good_script.py", text_utf),
            # These files are .txt to avoid being broken by "make update-headers".
            ("good_script_no_encoding.py.txt", text_no_encoding),
            ("good_script_latin_encoding.py.txt", text_latin),
        ]
    )
    def test_run_script(self, filename, text):
        """Tests that we can run a script to completion."""
        scriptrunner = TestScriptRunner(filename)
        scriptrunner._fragment_storage = MagicMock()

        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        self._assert_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        self._assert_text_deltas(scriptrunner, [text])
        scriptrunner._fragment_storage.clear.assert_called_once()
        # The following check is a requirement for the CodeHasher to
        # work correctly. The CodeHasher is scoped to
        # files contained in the directory of __main__.__file__, which we
        # assume is the main script directory.
        assert os.path.realpath(scriptrunner._main_script_path) == os.path.realpath(
            sys.modules["__main__"].__file__
        ), " ScriptRunner should set the __main__.__file__ attribute correctly"

        Runtime._instance.media_file_mgr.hold_session_refs.assert_called_once()

    def test_run_one_fragment(self):
        """Tests that we can run one fragment."""
        fragment = MagicMock()

        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["my_fragment"])
        )
        scriptrunner._fragment_storage.register("my_fragment", fragment)

        scriptrunner.start()
        scriptrunner.join()

        self._assert_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        script_started_event_data = scriptrunner.event_data[0]
        assert script_started_event_data["fragment_ids_this_run"] == ["my_fragment"]
        assert script_started_event_data["run_descriptor"].fragment_ids == (
            "my_fragment",
        )

        fragment.assert_called_once()

    @parameterized.expand(
        [
            (
                "stopped",
                StopException(),
                True,
                [ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS],
            ),
            (
                "rerun",
                RerunException(RerunData()),
                True,
                [
                    ScriptRunnerEvent.SCRIPT_STOPPED_FOR_RERUN,
                    ScriptRunnerEvent.SCRIPT_STARTED,
                    ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ],
            ),
            (
                "completed",
                None,
                False,
                [ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS],
            ),
        ]
    )
    def test_fragment_run_restores_held_sources_only_when_cut_short(
        self,
        _name: str,
        fragment_error: Exception | None,
        expected_restore: bool,
        expected_finish_events: list[ScriptRunnerEvent],
    ) -> None:
        """A fragment run that a stop or a rerun cut short puts back the
        dataframe sources it held, because the browser keeps what it hadn't
        drawn again. One that completes drops them, so the sources it no
        longer shows can be pruned.
        """
        mock_runtime = Runtime._instance
        assert mock_runtime is not None
        fragment = MagicMock(side_effect=fragment_error)
        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["my_fragment"])
        )
        scriptrunner._fragment_storage.register("my_fragment", fragment)

        scriptrunner.start()
        scriptrunner.join()

        fragment.assert_called_once()
        # The stop or rerun came from the fragment's body, not its callbacks.
        self._assert_control_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                *expected_finish_events,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        # The fragment run's start releases a full run's hold, and its end
        # releases its own; a rerun's full run follows those.
        release = mock_runtime.dataframe_source_mgr.release_held_refs
        assert release.call_args_list[1] == call(
            holder=scriptrunner._ref_holder, restore=expected_restore
        )

    def test_run_multiple_fragments(self):
        """Tests that we can run fragments."""
        fragment = MagicMock()

        scriptrunner = TestScriptRunner(
            "good_script.py",
            RerunData(
                fragment_id_queue=[
                    "my_fragment1",
                    "my_fragment2",
                    "my_fragment3",
                ]
            ),
        )
        scriptrunner._fragment_storage.register("my_fragment1", fragment)
        scriptrunner._fragment_storage.register("my_fragment2", fragment)
        scriptrunner._fragment_storage.register("my_fragment3", fragment)

        scriptrunner.start()
        scriptrunner.join()

        self._assert_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        expected_fragment_ids = ["my_fragment1", "my_fragment2", "my_fragment3"]
        script_started_event_data = scriptrunner.event_data[0]
        assert (
            script_started_event_data["fragment_ids_this_run"] == expected_fragment_ids
        )
        assert script_started_event_data["run_descriptor"].fragment_ids == tuple(
            expected_fragment_ids
        )

        fragment.assert_has_calls([call(), call(), call()])
        Runtime._instance.media_file_mgr.hold_session_refs.assert_not_called()

    def test_run_multiple_fragments_even_if_one_raised_an_exception(self):
        """Tests that fragments continue to run when previous fragment raised an error."""
        fragment = MagicMock()

        raised_exception = {"called": False}

        def raise_exception():
            raised_exception["called"] = True
            raise RuntimeError("this fragment errored out")

        scriptrunner = TestScriptRunner(
            "good_script.py",
            RerunData(
                fragment_id_queue=[
                    "my_fragment1",
                    "my_fragment2",
                    "my_fragment3",
                ]
            ),
        )
        scriptrunner._fragment_storage.register("my_fragment1", raise_exception)
        scriptrunner._fragment_storage.register("my_fragment2", fragment)
        scriptrunner._fragment_storage.register("my_fragment3", fragment)

        scriptrunner.start()
        scriptrunner.join()
        self._assert_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )

        assert raised_exception["called"]
        fragment.assert_has_calls([call(), call()])
        Runtime._instance.media_file_mgr.hold_session_refs.assert_not_called()

    def test_run_descriptor_uses_ordered_fragment_ids(self):
        """SCRIPT_STARTED's run descriptor lists fragments in execution order."""
        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["inner", "outer"])
        )
        scriptrunner._fragment_storage.register(
            "outer", MagicMock(), parent_fragment_id=None
        )
        scriptrunner._fragment_storage.register(
            "inner", MagicMock(), parent_fragment_id="outer"
        )

        scriptrunner.start()
        scriptrunner.join()

        assert scriptrunner.events[0] == ScriptRunnerEvent.SCRIPT_STARTED
        script_started_event_data = scriptrunner.event_data[0]
        assert script_started_event_data["fragment_ids_this_run"] == ["outer", "inner"]
        run_descriptor = script_started_event_data["run_descriptor"]
        assert isinstance(run_descriptor, RunDescriptor)
        assert run_descriptor.fragment_ids == ("outer", "inner")
        assert run_descriptor.script_run_id

    def test_full_app_run_descriptor_has_no_fragment_ids(self):
        """A full-app run's descriptor has no fragment IDs."""
        scriptrunner = TestScriptRunner("good_script.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        scriptrunner.join()

        assert scriptrunner.events[0] == ScriptRunnerEvent.SCRIPT_STARTED
        script_started_event_data = scriptrunner.event_data[0]
        assert script_started_event_data["fragment_ids_this_run"] is None
        assert script_started_event_data["run_descriptor"].fragment_ids == ()

    def test_each_run_gets_a_new_run_descriptor(self):
        """Every rerun loop iteration sends a distinct run descriptor."""
        scriptrunner = TestScriptRunner("rerun_once_then_finish.py")
        scriptrunner.request_rerun(RerunData(rerun_request_id=5))
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        run_descriptors = [
            data["run_descriptor"]
            for event, data in zip(
                scriptrunner.events, scriptrunner.event_data, strict=True
            )
            if event == ScriptRunnerEvent.SCRIPT_STARTED
        ]
        assert len(run_descriptors) == 2
        assert run_descriptors[0].script_run_id != run_descriptors[1].script_run_id
        # The st.rerun() follow-up still answers the same browser request.
        assert [run.rerun_request_id for run in run_descriptors] == [5, 5]

    @parameterized.expand(
        [
            (
                "success",
                "good_script.py",
                None,
                [ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS],
            ),
            (
                "fragment_success",
                "good_script.py",
                ["my_fragment"],
                [ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS],
            ),
            (
                "stopped_for_rerun",
                "rerun_once_then_finish.py",
                None,
                [
                    ScriptRunnerEvent.SCRIPT_STOPPED_FOR_RERUN,
                    ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ],
            ),
            (
                "compile_error",
                "compile_error.py.txt",
                None,
                [ScriptRunnerEvent.SCRIPT_STOPPED_WITH_COMPILE_ERROR],
            ),
        ]
    )
    @patch("streamlit.runtime.scriptrunner.script_runner._LOGGER.exception")
    def test_finish_event_carries_its_runs_descriptor(
        self,
        _name: str,
        script_name: str,
        fragment_id_queue: list[str] | None,
        expected_finish_events: list[ScriptRunnerEvent],
        _patched_logger_exception: MagicMock,
    ):
        """Each finish event sends the descriptor of the run's SCRIPT_STARTED."""
        scriptrunner = TestScriptRunner(
            script_name, RerunData(fragment_id_queue=fragment_id_queue or [])
        )
        if fragment_id_queue:
            for fragment_id in fragment_id_queue:
                scriptrunner._fragment_storage.register(fragment_id, MagicMock())
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        finish_events: list[ScriptRunnerEvent] = []
        current_run_descriptor: RunDescriptor | None = None
        for event, data in zip(
            scriptrunner.events, scriptrunner.event_data, strict=True
        ):
            if event == ScriptRunnerEvent.SCRIPT_STARTED:
                current_run_descriptor = data["run_descriptor"]
            elif event in {
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SCRIPT_STOPPED_FOR_RERUN,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_COMPILE_ERROR,
            }:
                assert current_run_descriptor is not None
                assert data["run_descriptor"] is current_run_descriptor
                finish_events.append(event)
                current_run_descriptor = None

        assert finish_events == expected_finish_events

    @parameterized.expand(
        [
            ("outer_only", ["outer"]),
            ("outer_then_inner", ["outer", "inner"]),
            ("inner_then_outer", ["inner", "outer"]),
        ]
    )
    def test_fragment_queue_skips_stale_inner_after_parent_rerun(
        self,
        _: str,
        fragment_id_queue: list[str],
    ) -> None:
        """A parent rerun removes queued stale descendants before they execute."""
        outer = MagicMock()
        inner = MagicMock()

        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=fragment_id_queue)
        )
        scriptrunner._fragment_storage.register("outer", outer, parent_fragment_id=None)
        scriptrunner._fragment_storage.register(
            "inner", inner, parent_fragment_id="outer"
        )

        scriptrunner.start()
        scriptrunner.join()

        outer.assert_called_once()
        inner.assert_not_called()
        assert not scriptrunner._fragment_storage.contains("inner")
        assert scriptrunner._fragment_storage.contains("outer")

    def test_evicted_fragment_enqueues_stop_auto_rerun(self) -> None:
        """Evicting a stale descendant enqueues a StopAutoRerun so the frontend
        can cancel that fragment's auto-rerun timer."""
        outer = MagicMock()
        inner = MagicMock()

        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["outer"])
        )
        scriptrunner._fragment_storage.register("outer", outer, parent_fragment_id=None)
        scriptrunner._fragment_storage.register(
            "inner", inner, parent_fragment_id="outer"
        )

        scriptrunner.start()
        scriptrunner.join()

        stop_messages = [
            msg
            for msg in scriptrunner.forward_msgs()
            if msg.HasField("stop_auto_rerun")
        ]
        assert len(stop_messages) == 1
        assert list(stop_messages[0].stop_auto_rerun.fragment_ids) == ["inner"]

    def test_fragment_rerun_without_eviction_enqueues_no_stop_auto_rerun(self) -> None:
        """A fragment rerun that evicts nothing must not enqueue a StopAutoRerun."""
        fragment = MagicMock()

        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["my_fragment"])
        )
        scriptrunner._fragment_storage.register("my_fragment", fragment)

        scriptrunner.start()
        scriptrunner.join()

        stop_messages = [
            msg
            for msg in scriptrunner.forward_msgs()
            if msg.HasField("stop_auto_rerun")
        ]
        assert stop_messages == []

    def test_fragment_queue_preserves_fifo_for_unrelated_fragments(self):
        """Unrelated queued fragments keep FIFO ordering across fragment trees."""
        execution_order = []
        outer_a = MagicMock()
        inner_a = MagicMock(side_effect=lambda: execution_order.append("inner_a"))
        outer_b = MagicMock(side_effect=lambda: execution_order.append("outer_b"))

        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["inner_a", "outer_b"])
        )
        scriptrunner._fragment_storage.register(
            "outer_a", outer_a, parent_fragment_id=None
        )
        scriptrunner._fragment_storage.register(
            "inner_a", inner_a, parent_fragment_id="outer_a"
        )
        scriptrunner._fragment_storage.register(
            "outer_b", outer_b, parent_fragment_id=None
        )

        scriptrunner.start()
        scriptrunner.join()

        assert execution_order == ["inner_a", "outer_b"]
        outer_a.assert_not_called()
        inner_a.assert_called_once()
        outer_b.assert_called_once()

    def test_fragment_queue_child_first_keeps_reregistered_inner(self):
        """Parent reruns before a queued child and preserves its re-registration."""

        def run_inner() -> None:
            ctx = get_script_run_ctx()
            assert ctx is not None
            ctx.shared.new_fragment_ids.check_and_add("inner")

        inner = MagicMock(side_effect=run_inner)

        def rerender_outer() -> None:
            ctx = get_script_run_ctx()
            assert ctx is not None
            ctx.shared.new_fragment_ids.check_and_add("inner")
            scriptrunner._fragment_storage.register(
                "inner", inner, parent_fragment_id="outer"
            )
            inner()

        outer = MagicMock(side_effect=rerender_outer)

        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["inner", "outer"])
        )
        scriptrunner._fragment_storage.register("outer", outer, parent_fragment_id=None)
        scriptrunner._fragment_storage.register(
            "inner", inner, parent_fragment_id="outer"
        )

        scriptrunner.start()
        scriptrunner.join()

        outer.assert_called_once()
        # The parent already re-rendered the child inline, so the child's own queue
        # entry is skipped instead of running it a second time (#10719).
        inner.assert_called_once()
        assert scriptrunner._fragment_storage.contains("inner")

    def test_fragment_queue_keeps_live_grandchild_for_later_queued_run(self):
        """A queued child rerun must not prune a live grandchild fragment."""
        grandchild = MagicMock()

        def rerender_middle() -> None:
            ctx = get_script_run_ctx()
            assert ctx is not None
            ctx.shared.new_fragment_ids.check_and_add("grandchild")
            scriptrunner._fragment_storage.register(
                "grandchild", grandchild, parent_fragment_id="middle"
            )
            grandchild()

        middle = MagicMock(side_effect=rerender_middle)

        def rerender_outer() -> None:
            ctx = get_script_run_ctx()
            assert ctx is not None
            ctx.shared.new_fragment_ids.check_and_add("middle")
            scriptrunner._fragment_storage.register(
                "middle", middle, parent_fragment_id="outer"
            )
            middle()

        outer = MagicMock(side_effect=rerender_outer)

        scriptrunner = TestScriptRunner(
            "good_script.py",
            RerunData(fragment_id_queue=["grandchild", "middle", "outer"]),
        )
        scriptrunner._fragment_storage.register("outer", outer, parent_fragment_id=None)
        scriptrunner._fragment_storage.register(
            "middle", middle, parent_fragment_id="outer"
        )
        scriptrunner._fragment_storage.register(
            "grandchild", grandchild, parent_fragment_id="middle"
        )

        scriptrunner.start()
        scriptrunner.join()

        outer.assert_called_once()
        # The outer rerun re-renders the whole chain inline, so the queued
        # descendants are skipped rather than run again (#10719), and the
        # grandchild must survive in storage for later reruns.
        middle.assert_called_once()
        grandchild.assert_called_once()
        assert scriptrunner._fragment_storage.contains("grandchild")

    def test_fragment_queue_nested_widgets_are_not_duplicated(self):
        """Coalesced parent+child auto-reruns must not re-create the child's widgets.

        Regression test for issue #10719: two nested ``run_every`` fragments can have
        their auto-reruns coalesced into a single queue. The parent re-renders the
        child as part of its own body, so also running the child from the queue
        registered its widgets twice and raised StreamlitDuplicateElementId.
        """
        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["inner", "outer"])
        )
        inner_errors: list[Exception] = []

        def render_inner() -> None:
            try:
                st.button("inner button")
            except Exception as e:
                # Recorded rather than raised so the assertion below can name the
                # duplicate-id failure instead of it being swallowed by the runner.
                inner_errors.append(e)

        inner = MagicMock(side_effect=render_inner)

        def render_outer() -> None:
            ctx = get_script_run_ctx()
            assert ctx is not None
            st.button("outer button")
            ctx.shared.new_fragment_ids.check_and_add("inner")
            scriptrunner._fragment_storage.register(
                "inner", inner, parent_fragment_id="outer"
            )
            inner()

        outer = MagicMock(side_effect=render_outer)
        scriptrunner._fragment_storage.register("outer", outer, parent_fragment_id=None)
        scriptrunner._fragment_storage.register(
            "inner", inner, parent_fragment_id="outer"
        )

        scriptrunner.start()
        scriptrunner.join()

        assert inner_errors == []
        inner.assert_called_once()
        button_labels = [
            element.button.label
            for element in scriptrunner.elements()
            if element.WhichOneof("type") == "button"
        ]
        assert button_labels == ["outer button", "inner button"]
        self._assert_no_exceptions(scriptrunner)

    def test_fragment_queue_runs_descendant_when_ancestor_is_gone(self):
        """A queued descendant still runs if its queued ancestor never executed."""
        # "outer" is queued but absent from storage, so it is skipped without running
        # and must not suppress its descendant's own queued rerun.
        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["inner", "outer"])
        )
        inner = MagicMock()

        scriptrunner._fragment_storage.register(
            "inner", inner, parent_fragment_id="outer"
        )

        scriptrunner.start()
        scriptrunner.join()

        inner.assert_called_once()
        self._assert_no_exceptions(scriptrunner)

    def test_fragment_queue_skips_descendant_when_ancestor_raises(self):
        """A failing ancestor must still suppress its queued descendant.

        The ancestor is added to ``executed_fragment_ids`` *before* its own body
        runs, so a descendant reached later in the queue is skipped by
        ``has_ancestor_in`` even when that body raised. The ancestor owns the
        descendant's container either way: rerunning the descendant here would
        render it outside the parent that just failed. Moving that bookkeeping
        after the call would let the descendant run, so this pins the ordering.

        The ancestor re-registers the descendant before raising. Without that,
        ``clear_stale_descendants`` prunes the descendant during cleanup and the
        lookup fails, which would make this pass for the wrong reason.
        """
        inner = MagicMock()

        def register_child_then_explode() -> None:
            ctx = get_script_run_ctx()
            assert ctx is not None
            ctx.shared.new_fragment_ids.check_and_add("inner")
            scriptrunner._fragment_storage.register(
                "inner", inner, parent_fragment_id="outer"
            )
            raise RuntimeError("kaboom")

        outer = MagicMock(side_effect=register_child_then_explode)
        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["inner", "outer"])
        )
        scriptrunner._fragment_storage.register("outer", outer, parent_fragment_id=None)
        scriptrunner._fragment_storage.register(
            "inner", inner, parent_fragment_id="outer"
        )

        scriptrunner.start()
        scriptrunner.join()

        outer.assert_called_once()
        inner.assert_not_called()
        assert scriptrunner._fragment_storage.contains("inner"), (
            "the descendant must survive cleanup, or this test passes vacuously"
        )

    def test_fragment_scoped_rerun_child_first_does_not_rerun_parent(self):
        """A child-scoped rerun must not requeue an already-run parent."""

        def rerun_inner() -> None:
            ctx = get_script_run_ctx()
            assert ctx is not None

            with ThreadState.scoped(fragment_id="inner"):
                if inner.call_count == 1:
                    st.rerun(scope="fragment")

        inner = MagicMock(side_effect=rerun_inner)

        def rerender_outer() -> None:
            ctx = get_script_run_ctx()
            assert ctx is not None
            ctx.shared.new_fragment_ids.check_and_add("inner")
            scriptrunner._fragment_storage.register(
                "inner", inner, parent_fragment_id="outer"
            )
            inner()

        outer = MagicMock(side_effect=rerender_outer)

        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["inner", "outer"])
        )
        scriptrunner._fragment_storage.register("outer", outer, parent_fragment_id=None)
        scriptrunner._fragment_storage.register(
            "inner", inner, parent_fragment_id="outer"
        )

        scriptrunner.start()
        scriptrunner.join()

        outer.assert_called_once()
        assert inner.call_count == 2
        self._assert_no_exceptions(scriptrunner)

    def test_fragment_scoped_rerun_child_first_keeps_pending_child(self):
        """A parent-scoped rerun must preserve children that have not run yet."""
        inner = MagicMock()

        def rerun_outer() -> None:
            ctx = get_script_run_ctx()
            assert ctx is not None
            ctx.shared.new_fragment_ids.check_and_add("inner")
            scriptrunner._fragment_storage.register(
                "inner", inner, parent_fragment_id="outer"
            )

            with ThreadState.scoped(fragment_id="outer"):
                if outer.call_count == 1:
                    st.rerun(scope="fragment")

            inner()

        outer = MagicMock(side_effect=rerun_outer)

        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["inner", "outer"])
        )
        scriptrunner._fragment_storage.register("outer", outer, parent_fragment_id=None)
        scriptrunner._fragment_storage.register(
            "inner", inner, parent_fragment_id="outer"
        )

        scriptrunner.start()
        scriptrunner.join()

        assert outer.call_count == 2
        inner.assert_called_once()
        self._assert_no_exceptions(scriptrunner)

    def test_fragment_queue_inner_only_preserves_outer_registration(self):
        """Running only a child fragment must not delete the parent from storage."""
        outer = MagicMock()
        inner = MagicMock()

        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["inner"])
        )
        scriptrunner._fragment_storage.register("outer", outer, parent_fragment_id=None)
        scriptrunner._fragment_storage.register(
            "inner", inner, parent_fragment_id="outer"
        )

        scriptrunner.start()
        scriptrunner.join()

        inner.assert_called_once()
        outer.assert_not_called()
        assert scriptrunner._fragment_storage.contains("outer")
        assert scriptrunner._fragment_storage.contains("inner")

    @patch("streamlit.runtime.scriptrunner.script_runner.get_script_run_ctx")
    @patch("streamlit.runtime.fragment.handle_user_script_exception")
    def test_regular_KeyError_is_rethrown(
        self, patched_handle_exception, patched_get_script_run_ctx
    ):
        """Test that regular key-errors within a fragment are surfaced
        as such and not caught by the FragmentStorageKeyError.
        """

        ctx = MagicMock()
        # Set to None to prevent MagicMock being returned, which would
        # cause the test to fail with TypeError instead of KeyError.
        ctx.parallel_coordinator.worker_exception = None
        patched_get_script_run_ctx.return_value = ctx

        def non_optional_func():
            raise KeyError("kaboom")

        def fragment():
            # Preserve the active_script_hash that ctx.reset() seeded; we only
            # need to override fragment_id for this test.
            ThreadState.update(fragment_id="my_fragment_id")
            _fragment(non_optional_func)()

        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["my_fragment"])
        )
        scriptrunner._fragment_storage.register("my_fragment", fragment)

        scriptrunner.start()
        scriptrunner.join()

        ex = patched_handle_exception.call_args[0][0]
        assert isinstance(ex, KeyError)

    @patch("streamlit.runtime.scriptrunner.script_runner._LOGGER.exception")
    def test_compile_error(self, patched_logger_exception):
        """Tests that we get an exception event when a script can't compile."""
        mock_runtime = Runtime._instance
        assert mock_runtime is not None
        mock_runtime.media_file_mgr.release_held_refs = MagicMock()
        scriptrunner = TestScriptRunner("compile_error.py.txt")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        # The page keeps its elements, so the held refs come back instead of
        # staying held after the runner exits.
        mock_runtime.media_file_mgr.release_held_refs.assert_called_once_with(
            holder=scriptrunner._ref_holder, restore=True
        )
        self._assert_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_COMPILE_ERROR,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        self._assert_text_deltas(scriptrunner, [])

        # Verify that the exception was logged
        patched_logger_exception.assert_called_once()
        # Verify the logger was called with the correct message
        assert patched_logger_exception.call_args[0][0] == "Script compilation error"
        # Ensure that exc_info parameter was passed (contains the actual exception)
        assert "exc_info" in patched_logger_exception.call_args[1]

    @patch("streamlit.runtime.state.session_state.SessionState._call_callbacks")
    def test_calls_widget_callbacks(self, patched_call_callbacks):
        """Before a script is rerun, we call callbacks for any widgets
        whose value has changed.
        """
        scriptrunner = TestScriptRunner("widgets_script.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()

        # Default widget values
        require_widgets_deltas([scriptrunner])
        self._assert_text_deltas(
            scriptrunner, ["False", "ahoy!", "0", "False", "loop_forever"]
        )

        patched_call_callbacks.assert_not_called()

        # Update widgets
        states = WidgetStates()
        w1_id = scriptrunner.get_widget_id("checkbox", "checkbox")
        _create_widget(w1_id, states).bool_value = True
        w2_id = scriptrunner.get_widget_id("text_area", "text_area")
        _create_widget(w2_id, states).string_value = "matey!"
        w3_id = scriptrunner.get_widget_id("radio", "radio")
        _create_widget(w3_id, states).string_value = "2"
        w4_id = scriptrunner.get_widget_id("button", "button")
        _create_widget(w4_id, states).trigger_value = True

        # Explicitly clear deltas before re-running, to prevent a race
        # condition. (The ScriptRunner will clear the deltas when it
        # starts the re-run, but if that doesn't happen before
        # require_widgets_deltas() starts polling the ScriptRunner's deltas,
        # it will see stale deltas from the last run.)
        scriptrunner.clear_forward_msgs()
        scriptrunner.request_rerun(RerunData(widget_states=states))
        require_widgets_deltas([scriptrunner])

        patched_call_callbacks.assert_called_once()
        self._assert_text_deltas(
            scriptrunner, ["True", "matey!", "2", "True", "loop_forever"]
        )

        scriptrunner.request_stop()
        scriptrunner.join()

    @patch("streamlit.runtime.state.session_state.SessionState._call_callbacks")
    def test_calls_widget_callbacks_on_new_scriptrunner_instance(
        self, patched_call_callbacks
    ):
        """A new ScriptRunner instance will call widget callbacks
        if widget values have changed. (This differs slightly from
        `test_calls_widget_callbacks`, which tests that an *already-running*
        ScriptRunner calls its callbacks on rerun).
        """
        # Create a ScriptRunner and run it once so we can grab its widgets.
        scriptrunner = TestScriptRunner("widgets_script.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        require_widgets_deltas([scriptrunner])
        scriptrunner.request_stop()
        scriptrunner.join()

        patched_call_callbacks.assert_not_called()

        # Set our checkbox's value to True
        states = WidgetStates()
        checkbox_id = scriptrunner.get_widget_id("checkbox", "checkbox")
        _create_widget(checkbox_id, states).bool_value = True

        # Create a *new* ScriptRunner with our new RerunData. Our callbacks
        # should be called this time.
        scriptrunner = TestScriptRunner("widgets_script.py")
        scriptrunner.request_rerun(RerunData(widget_states=states))
        scriptrunner.start()
        require_widgets_deltas([scriptrunner])
        scriptrunner.request_stop()
        scriptrunner.join()

        patched_call_callbacks.assert_called_once()

    @patch("streamlit.runtime.state.session_state.SessionState.on_script_will_rerun")
    def test_replay_only_request_prepares_session_state(
        self, patched_on_script_will_rerun: MagicMock
    ) -> None:
        """A replay-only request prepares session state without fresh widget state."""
        replay = WidgetStates()
        _create_widget("button", replay).trigger_value = True
        scriptrunner = TestScriptRunner(
            "good_script.py",
            RerunData(widget_states=None, replay_trigger_states=replay),
        )

        scriptrunner.start()
        scriptrunner.join()

        patched_on_script_will_rerun.assert_called_once_with(
            None,
            replay_trigger_states=replay,
            replay_trigger_values=None,
            is_history_navigation=False,
        )

    @patch(
        "streamlit.runtime.state.safe_session_state.SafeSessionState.on_script_finished"
    )
    @patch("streamlit.runtime.state.session_state.SessionState.on_script_will_rerun")
    def test_replay_only_preemption_happens_before_script_start(
        self,
        patched_on_script_will_rerun: MagicMock,
        patched_on_script_finished: MagicMock,
    ) -> None:
        """Replay-only preemption restarts before the first script execution."""
        replay = WidgetStates()
        _create_widget("button", replay).trigger_value = True
        scriptrunner = TestScriptRunner(
            "good_script.py",
            RerunData(widget_states=None, replay_trigger_states=replay),
        )
        patched_on_script_will_rerun.side_effect = lambda *_, **__: (
            scriptrunner.request_rerun(RerunData())
        )

        scriptrunner.start()
        scriptrunner.join()

        assert not scriptrunner.script_thread_exceptions
        assert [
            call.kwargs["remove_stale_widgets"]
            for call in patched_on_script_finished.call_args_list
            if "remove_stale_widgets" in call.kwargs
        ] == [False, True]
        assert scriptrunner.text_deltas() == [text_utf]

    @patch("streamlit.elements.exception._exception")
    @patch("streamlit.runtime.state.session_state.SessionState._call_callbacks")
    def test_calls_widget_callbacks_error(
        self, patched_call_callbacks, patched_st_exception
    ):
        """If an exception is raised from a callback function,
        it should result in a call to `streamlit.exception`.
        """
        patched_call_callbacks.side_effect = RuntimeError("Random Error")

        scriptrunner = TestScriptRunner("widgets_script.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()

        # Default widget values
        require_widgets_deltas([scriptrunner])
        self._assert_text_deltas(
            scriptrunner, ["False", "ahoy!", "0", "False", "loop_forever"]
        )

        patched_call_callbacks.assert_not_called()

        # Update widgets
        states = WidgetStates()
        w1_id = scriptrunner.get_widget_id("checkbox", "checkbox")
        _create_widget(w1_id, states).bool_value = True
        w2_id = scriptrunner.get_widget_id("text_area", "text_area")
        _create_widget(w2_id, states).string_value = "matey!"
        w3_id = scriptrunner.get_widget_id("radio", "radio")
        _create_widget(w3_id, states).string_value = "2"
        w4_id = scriptrunner.get_widget_id("button", "button")
        _create_widget(w4_id, states).trigger_value = True

        # Explicitly clear deltas before re-running, to prevent a race
        # condition. (The ScriptRunner will clear the deltas when it
        # starts the re-run, but if that doesn't happen before
        # require_widgets_deltas() starts polling the ScriptRunner's deltas,
        # it will see stale deltas from the last run.)
        scriptrunner.clear_forward_msgs()
        scriptrunner.request_rerun(RerunData(widget_states=states))

        scriptrunner.join()

        patched_call_callbacks.assert_called_once()

        self._assert_control_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.SCRIPT_STOPPED_FOR_RERUN,
                ScriptRunnerEvent.SCRIPT_STARTED,
                # We use the SCRIPT_STOPPED_WITH_SUCCESS event even if the
                # script runs into an error during execution. The user is
                # informed of the error by an `st.exception` box that we check
                # for below.
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )

        patched_st_exception.assert_called_once()

    @patch("streamlit.runtime.state.session_state.SessionState._call_callbacks")
    def test_stop_in_widget_callbacks_skips_the_script(
        self, patched_call_callbacks: MagicMock
    ) -> None:
        """A StopException from a widget callback, as st.stop() raises, ends
        the run before the script body with SCRIPT_STOPPED_IN_CALLBACKS and
        restores the file references the run held.
        """
        patched_call_callbacks.side_effect = StopException()
        mock_runtime = Runtime._instance
        assert mock_runtime is not None
        mock_runtime.media_file_mgr.release_held_refs = MagicMock()

        # The interaction's run is the first one this runner starts, as for a
        # click after the previous runner finished the page.
        scriptrunner = TestScriptRunner("widgets_script.py")
        scriptrunner.request_rerun(RerunData(widget_states=WidgetStates()))
        scriptrunner.start()
        scriptrunner.join()

        patched_call_callbacks.assert_called_once()
        holder = scriptrunner._ref_holder
        mock_runtime.media_file_mgr.hold_session_refs.assert_called_once_with(
            holder=holder
        )
        mock_runtime.media_file_mgr.release_held_refs.assert_called_once_with(
            holder=holder, restore=True
        )
        mock_runtime.dataframe_source_mgr.release_held_refs.assert_called_once_with(
            holder=holder, restore=True
        )
        self._assert_control_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.SCRIPT_STOPPED_IN_CALLBACKS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        # The script body never ran, so it wrote nothing.
        self._assert_text_deltas(scriptrunner, [])

    @patch("streamlit.runtime.state.session_state.SessionState._call_callbacks")
    def test_stop_in_widget_callbacks_reports_fragments_and_collects_orphans(
        self, patched_call_callbacks: MagicMock
    ) -> None:
        """SCRIPT_STOPPED_IN_CALLBACKS lists the fragments whose bodies ran in
        the callbacks, such as a dialog they opened, and the run collects the
        files and sources its callbacks replaced after restoring the rest.
        """

        def open_dialog_and_stop(*_args: Any, **_kwargs: Any) -> None:
            ctx = get_script_run_ctx()
            assert ctx is not None
            # As a dialog's fragment records itself when its body runs.
            ctx.shared.new_fragment_ids.check_and_add("dialog")
            raise StopException()

        patched_call_callbacks.side_effect = open_dialog_and_stop
        mock_runtime = Runtime._instance
        assert mock_runtime is not None
        mock_runtime.media_file_mgr.remove_orphaned_files = MagicMock()

        scriptrunner = TestScriptRunner("widgets_script.py")
        scriptrunner.request_rerun(RerunData(widget_states=WidgetStates()))
        scriptrunner.start()
        scriptrunner.join()

        stopped = [
            data
            for event, data in zip(
                scriptrunner.events, scriptrunner.event_data, strict=True
            )
            if event == ScriptRunnerEvent.SCRIPT_STOPPED_IN_CALLBACKS
        ]
        assert [data["fragment_ids_run_in_callbacks"] for data in stopped] == [
            frozenset({"dialog"})
        ]
        mock_runtime.media_file_mgr.remove_orphaned_files.assert_called_once()
        mock_runtime.dataframe_source_mgr.remove_orphaned_sources.assert_called_once()

    @patch("streamlit.runtime.state.session_state.SessionState._call_callbacks")
    def test_stop_in_widget_callbacks_runs_script_after_cut_short_run(
        self, patched_call_callbacks: MagicMock
    ) -> None:
        """A callback's st.stop() still runs the script when a rerun cut the
        last full run short, so the page isn't left partly drawn.
        """
        patched_call_callbacks.side_effect = StopException()
        mock_runtime = Runtime._instance
        assert mock_runtime is not None
        mock_runtime.media_file_mgr.release_held_refs = MagicMock()

        # widgets_script.py loops forever, so the interaction's rerun request
        # cuts the first run short.
        scriptrunner = TestScriptRunner("widgets_script.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        require_widgets_deltas([scriptrunner])

        states = WidgetStates()
        button_id = scriptrunner.get_widget_id("button", "button")
        _create_widget(button_id, states).trigger_value = True
        scriptrunner.clear_forward_msgs()
        scriptrunner.request_rerun(RerunData(widget_states=states))
        require_widgets_deltas([scriptrunner])
        scriptrunner.request_stop()
        scriptrunner.join()

        patched_call_callbacks.assert_called_once()
        assert mock_runtime.media_file_mgr.release_held_refs.call_args_list == [
            call(holder=scriptrunner._ref_holder, restore=False),
            call(holder=scriptrunner._ref_holder, restore=False),
        ]
        self._assert_control_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.SCRIPT_STOPPED_FOR_RERUN,
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        self._assert_text_deltas(
            scriptrunner, ["False", "ahoy!", "0", "True", "loop_forever"]
        )

    @patch("streamlit.runtime.state.session_state.SessionState._call_callbacks")
    def test_stop_in_fragment_callback_skips_the_fragment_on_incomplete_page(
        self, patched_call_callbacks: MagicMock
    ) -> None:
        """A fragment widget's st.stop() skips the fragment even when a cut-short
        full run left the page partly drawn, since rerunning only the fragment
        can't finish the page. The page stays marked incomplete.
        """
        patched_call_callbacks.side_effect = StopException()
        fragment = MagicMock()
        scriptrunner = TestScriptRunner(
            "good_script.py",
            RerunData(fragment_id_queue=["my_fragment"], widget_states=WidgetStates()),
        )
        scriptrunner._fragment_storage.register("my_fragment", fragment)
        scriptrunner._page_is_incomplete = True

        scriptrunner.start()
        scriptrunner.join()

        patched_call_callbacks.assert_called_once()
        fragment.assert_not_called()
        self._assert_control_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.SCRIPT_STOPPED_IN_CALLBACKS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        assert scriptrunner._page_is_incomplete is True

    def test_completed_full_run_clears_page_is_incomplete(self) -> None:
        """A full run that completes clears the runner's flag, so a later
        _run_script call on the same runner honors a callback's st.stop().
        """
        scriptrunner = TestScriptRunner("good_script.py")
        # As for a runner that replaced one still drawing the page.
        scriptrunner._page_is_incomplete = True
        scriptrunner.start()
        scriptrunner.join()

        self._assert_control_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        assert scriptrunner._page_is_incomplete is False

    def test_missing_script(self):
        """Tests that we get an exception event when a script doesn't exist."""
        scriptrunner = TestScriptRunner("i_do_not_exist.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        self._assert_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_COMPILE_ERROR,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        self._assert_text_deltas(scriptrunner, [])

    @patch("streamlit.runtime.scriptrunner.script_runner.create_page_profile_message")
    def test_uncaught_exception_gets_tracked(self, patched_create_page_profile_message):
        """Tests that we track uncaught exceptions."""
        with testutil.patch_config_options({"browser.gatherUsageStats": True}):
            scriptrunner = TestScriptRunner("runtime_error.py")
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()
            scriptrunner.join()

            patched_create_page_profile_message.assert_called_once()
            call_kwargs = patched_create_page_profile_message.call_args_list[0].kwargs

            # Check the
            assert len(call_kwargs["commands"]) == 2  # text & exception command
            assert call_kwargs["exec_time"] > 0
            assert call_kwargs["prep_time"] > 0
            assert call_kwargs["uncaught_exception"] == "AttributeError"

    @parameterized.expand([(True,), (False,)])
    @patch("streamlit.runtime.scriptrunner.script_runner.create_page_profile_message")
    def test_server_uptime_is_read_only_when_gathering_usage_stats(
        self,
        gather_usage_stats: bool,
        patched_create_page_profile_message: MagicMock,
    ):
        """The run reads the server uptime only when it sends a page profile."""
        uptime_seconds = PropertyMock(return_value=42)
        # Runtime._instance is a MagicMock here, and a PropertyMock only records
        # reads when it is set on the class.
        with (
            patch.object(
                type(Runtime._instance),
                "uptime_seconds",
                new=uptime_seconds,
                create=True,
            ),
            testutil.patch_config_options(
                {"browser.gatherUsageStats": gather_usage_stats}
            ),
        ):
            scriptrunner = TestScriptRunner("good_script.py")
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()
            scriptrunner.join()

        if gather_usage_stats:
            uptime_seconds.assert_called_once()
            call_kwargs = patched_create_page_profile_message.call_args.kwargs
            assert call_kwargs["server_uptime_seconds"] == 42
        else:
            uptime_seconds.assert_not_called()
            patched_create_page_profile_message.assert_not_called()

    def _run_and_get_page_profile(self, script_name: str) -> PageProfile:
        """Run the script with usage stats on and return its page profile."""
        with testutil.patch_config_options({"browser.gatherUsageStats": True}):
            scriptrunner = TestScriptRunner(script_name)
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()
            scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        (page_profile,) = (
            msg.page_profile
            for msg in scriptrunner.forward_msgs()
            if msg.HasField("page_profile")
        )
        return page_profile

    def test_cpu_bound_script_reports_script_cpu_time(self) -> None:
        """A busy loop's CPU time counts toward the script and the process."""
        profile = self._run_and_get_page_profile("cpu_busy_loop.py")
        script_wall_time = profile.exec_time - profile.prep_time

        assert profile.script_cpu_time >= 200_000
        # A thread can't use more CPU time than the wall-clock time it ran for.
        assert profile.script_cpu_time <= script_wall_time + _CPU_CLOCK_SLACK_US
        assert profile.process_cpu_time >= profile.script_cpu_time - _CPU_CLOCK_SLACK_US
        assert profile.command_cpu_time == 0
        assert profile.HasField("parallel_fragment_cpu_time")
        assert profile.parallel_fragment_cpu_time == 0

    def test_command_cpu_time_is_separate_from_user_code(self) -> None:
        """CPU time inside a listed command counts as command CPU time, so
        user code CPU time (script minus command) leaves it out.
        """
        profile = self._run_and_get_page_profile("cpu_in_command.py")

        assert [command.name for command in profile.commands] == [
            "external:__main__:burn_cpu"
        ]
        assert profile.command_cpu_time >= 200_000
        assert profile.script_cpu_time >= profile.command_cpu_time
        assert profile.script_cpu_time - profile.command_cpu_time < 50_000

    def test_attached_thread_cpu_time_is_only_in_process_cpu_time(self) -> None:
        """A listed command on an attached thread isn't in command_cpu_time,
        because its thread's CPU time isn't in script_cpu_time either. The
        script thread, which only waits for it, reports almost no CPU time.
        """
        profile = self._run_and_get_page_profile("cpu_in_attached_thread.py")

        assert [command.name for command in profile.commands] == [
            "external:__main__:burn_cpu"
        ]
        assert profile.commands[0].time >= 200_000
        assert profile.HasField("command_cpu_time")
        assert profile.command_cpu_time == 0
        assert profile.script_cpu_time < 50_000
        assert profile.process_cpu_time >= 200_000 - _CPU_CLOCK_SLACK_US

    def test_parallel_fragment_cpu_time_is_reported_per_run(self) -> None:
        """Each parallel fragment run reports its worker's CPU time, including a
        nested fragment it runs inline, and the runs add up to
        parallel_fragment_cpu_time, which the script thread leaves out.
        """
        profile = self._run_and_get_page_profile("cpu_parallel_fragments.py")
        runs = profile.parallel_fragment_usage.runs

        assert len(runs) == 2
        for run in runs:
            assert run.cpu_time >= 100_000
            assert run.cpu_time <= run.exec_time + _CPU_CLOCK_SLACK_US
        # Each run rounds down to whole microseconds on its own.
        assert sum(run.cpu_time for run in runs) == pytest.approx(
            profile.parallel_fragment_cpu_time, abs=len(runs)
        )
        assert profile.script_cpu_time < 50_000
        assert (
            profile.process_cpu_time
            >= profile.script_cpu_time
            + profile.parallel_fragment_cpu_time
            - _CPU_CLOCK_SLACK_US
        )

    @patch("streamlit.runtime.scriptrunner_utils.run_stats._thread_cpu_clock")
    def test_cpu_clocks_are_not_read_without_usage_stats(
        self, patched_thread_cpu_clock: MagicMock
    ) -> None:
        """With usage stats off, neither the script thread nor parallel
        fragment workers read the CPU clock.
        """
        with testutil.patch_config_options({"browser.gatherUsageStats": False}):
            scriptrunner = TestScriptRunner("cpu_parallel_fragments.py")
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()
            scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        patched_thread_cpu_clock.assert_not_called()

    @parameterized.expand([(True,), (False,)])
    @patch(
        "streamlit.runtime.scriptrunner.script_runner.query_telemetry.install_hooks_for_run"
    )
    def test_query_hooks_are_installed_only_when_gathering_usage_stats(
        self,
        gather_usage_stats: bool,
        patched_install_hooks_for_run: MagicMock,
    ):
        """Each run that sends a page profile installs the query hooks for the
        libraries the app has imported.
        """
        with testutil.patch_config_options(
            {"browser.gatherUsageStats": gather_usage_stats}
        ):
            scriptrunner = TestScriptRunner("good_script.py")
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()
            scriptrunner.join()

        assert patched_install_hooks_for_run.call_count == int(gather_usage_stats)

    @parameterized.expand([(True,), (False,)])
    @patch("streamlit.runtime.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_runtime_error(self, show_error_details: bool):
        """Tests that we correctly handle scripts with runtime errors."""
        with testutil.patch_config_options(
            {"client.showErrorDetails": show_error_details}
        ):
            scriptrunner = TestScriptRunner("runtime_error.py")
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()
            scriptrunner.join()

            self._assert_no_exceptions(scriptrunner)
            self._assert_events(
                scriptrunner,
                [
                    ScriptRunnerEvent.SCRIPT_STARTED,
                    ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,  # text delta
                    ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,  # exception delta
                    ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                    ScriptRunnerEvent.SHUTDOWN,
                ],
            )

            # We'll get two deltas: one for st.text(), and one for the
            # exception that gets thrown afterwards.
            elts = scriptrunner.elements()
            assert elts[0].WhichOneof("type") == "text"

            if show_error_details:
                self._assert_num_deltas(scriptrunner, 2)
                assert elts[1].WhichOneof("type") == "exception"
            else:
                self._assert_num_deltas(scriptrunner, 2)
                assert elts[1].WhichOneof("type") == "exception"
                exc_msg = elts[1].exception.message
                assert exc_msg == _GENERIC_UNCAUGHT_EXCEPTION_TEXT

    @pytest.mark.slow
    def test_stop_script(self):
        """Tests that we can stop a script while it's running."""
        scriptrunner = TestScriptRunner("infinite_loop.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()

        time.sleep(0.1)
        scriptrunner.request_rerun(RerunData())

        # This test will fail if the script runner does not execute the infinite
        # script's write call at least once during the final script run.
        # The script runs forever, and when we enqueue a rerun it forcibly
        # stops execution and runs some cleanup. If we do not wait for the
        # forced GC to finish, the script won't start running before we stop
        # the script runner, so the expected delta is never created.
        time.sleep(1)
        scriptrunner.request_stop()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)

        # We use _assert_control_events, and not _assert_events,
        # because the infinite loop will fire an indeterminate number of
        # ForwardMsg enqueue requests. Those ForwardMsgs will all be ultimately
        # coalesced down to a single message by the ForwardMsgQueue, which is
        # why the "_assert_text_deltas" call, below, just asserts the existence
        # of a single ForwardMsg.
        self._assert_control_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.SCRIPT_STOPPED_FOR_RERUN,
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        self._assert_text_deltas(scriptrunner, ["loop_forever"])

    def test_shutdown(self):
        """Test that we can shutdown while a script is running."""
        scriptrunner = TestScriptRunner("infinite_loop.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()

        time.sleep(0.1)
        scriptrunner.request_stop()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        self._assert_control_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        self._assert_text_deltas(scriptrunner, ["loop_forever"])

    def test_widgets(self):
        """Tests that widget values behave as expected."""
        scriptrunner = TestScriptRunner("widgets_script.py")
        try:
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()

            # Default widget values
            require_widgets_deltas([scriptrunner])
            self._assert_text_deltas(
                scriptrunner, ["False", "ahoy!", "0", "False", "loop_forever"]
            )

            # Update widgets
            states = WidgetStates()
            w1_id = scriptrunner.get_widget_id("checkbox", "checkbox")
            _create_widget(w1_id, states).bool_value = True
            w2_id = scriptrunner.get_widget_id("text_area", "text_area")
            _create_widget(w2_id, states).string_value = "matey!"
            w3_id = scriptrunner.get_widget_id("radio", "radio")
            _create_widget(w3_id, states).string_value = "2"
            w4_id = scriptrunner.get_widget_id("button", "button")
            _create_widget(w4_id, states).trigger_value = True

            # Explicitly clear deltas before re-running, to prevent a race
            # condition. (The ScriptRunner will clear the deltas when it
            # starts the re-run, but if that doesn't happen before
            # require_widgets_deltas() starts polling the ScriptRunner's deltas,
            # it will see stale deltas from the last run.)
            scriptrunner.clear_forward_msgs()
            scriptrunner.request_rerun(RerunData(widget_states=states))

            require_widgets_deltas([scriptrunner])
            self._assert_text_deltas(
                scriptrunner, ["True", "matey!", "2", "True", "loop_forever"]
            )

            # Rerun with previous values. The button should be reset;
            # everything else should be the same.
            scriptrunner.clear_forward_msgs()
            scriptrunner.request_rerun(RerunData())

            require_widgets_deltas([scriptrunner])
            self._assert_text_deltas(
                scriptrunner, ["True", "matey!", "2", "False", "loop_forever"]
            )

        finally:
            scriptrunner.request_stop()
            scriptrunner.join()

            self._assert_no_exceptions(scriptrunner)

    def test_query_string_and_page_script_hash_saved(self):
        scriptrunner = TestScriptRunner("good_script.py")
        scriptrunner.request_rerun(
            RerunData(query_string="foo=bar", page_script_hash="hash1")
        )
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        self._assert_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )

        shutdown_data = scriptrunner.event_data[-1]
        assert shutdown_data["client_state"].query_string == "foo=bar"
        assert shutdown_data["client_state"].page_script_hash == "hash1"

    def test_context_info_saved_in_shutdown(self):
        """Test that context_info is preserved in the SHUTDOWN event."""
        from streamlit.proto.ClientState_pb2 import ContextInfo

        scriptrunner = TestScriptRunner("good_script.py")

        # Create context info
        context_info = ContextInfo()
        context_info.timezone = "Europe/Berlin"
        context_info.locale = "de-DE"
        context_info.url = "http://localhost:8501"
        context_info.is_embedded = False

        scriptrunner.request_rerun(
            RerunData(
                query_string="foo=bar",
                page_script_hash="hash1",
                context_info=context_info,
            )
        )
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        self._assert_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )

        shutdown_data = scriptrunner.event_data[-1]
        client_state = shutdown_data["client_state"]
        assert client_state.query_string == "foo=bar"
        assert client_state.page_script_hash == "hash1"

        # Verify context_info is preserved
        assert client_state.HasField("context_info")
        assert client_state.context_info.timezone == "Europe/Berlin"
        assert client_state.context_info.locale == "de-DE"
        assert client_state.context_info.url == "http://localhost:8501"
        assert client_state.context_info.is_embedded is False

    def test_coalesce_rerun(self):
        """Tests that multiple pending rerun requests get coalesced."""
        scriptrunner = TestScriptRunner("good_script.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.request_rerun(RerunData())
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        self._assert_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        self._assert_text_deltas(scriptrunner, [text_utf])

    def test_remove_nonexistent_elements(self):
        """Tests that nonexistent elements are removed from widget cache after
        script run.
        """

        widget_id = "nonexistent_widget_id"

        # Run script, sending in a WidgetStates containing our fake widget ID.
        scriptrunner = TestScriptRunner("good_script.py")
        states = WidgetStates()
        _create_widget(widget_id, states).string_value = "streamlit"
        scriptrunner.request_rerun(RerunData(widget_states=states))
        scriptrunner.start()
        scriptrunner.join()
        self._assert_no_exceptions(scriptrunner)
        self._assert_text_deltas(scriptrunner, [text_utf])

        # At this point, scriptrunner should have finished running, detected
        # that our widget_id wasn't in the list of widgets found this run, and
        # culled it. Ensure widget cache no longer holds our widget ID.
        with pytest.raises(KeyError):
            scriptrunner._session_state[widget_id]

    def test_orphan_cleanup_skipped_when_body_never_ran(self):
        """A run preempted before its body must not collect what it never re-registered.

        Session refs are cleared at the start of every full-app run, on the assumption
        that the body re-registers whatever is still in use. A callback-queued
        ``st.rerun()`` skips the body, so collecting here would delete files the app is
        still displaying — the media analog of the stale-widget hole.
        """
        scriptrunner = TestScriptRunner("good_script.py")
        Runtime._instance.media_file_mgr.remove_orphaned_files = MagicMock()

        scriptrunner._on_script_finished(
            _finished_run_ctx(has_script_started=False),
            ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
            premature_stop=False,
            run_descriptor=RunDescriptor.create(),
        )

        Runtime._instance.media_file_mgr.remove_orphaned_files.assert_not_called()
        Runtime._instance.dataframe_source_mgr.remove_orphaned_sources.assert_not_called()

    def test_orphan_cleanup_runs_when_body_ran(self):
        """The counterpart to the skip case above.

        Without this, a gate stuck at False would leak every media file and lazy
        dataframe source for the life of the session while the skip test kept passing.
        """
        scriptrunner = TestScriptRunner("good_script.py")
        Runtime._instance.media_file_mgr.remove_orphaned_files = MagicMock()

        scriptrunner._on_script_finished(
            _finished_run_ctx(has_script_started=True),
            ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
            premature_stop=False,
            run_descriptor=RunDescriptor.create(),
        )

        Runtime._instance.media_file_mgr.remove_orphaned_files.assert_called_once()
        Runtime._instance.dataframe_source_mgr.remove_orphaned_sources.assert_called_once()

    def test_orphan_cleanup_skipped_when_runtime_missing(self) -> None:
        """Orphan cleanup is skipped when no Runtime singleton exists.

        Without the gate, ``runtime.get_instance()`` raises ``RuntimeError`` on the
        script thread, which surfaces as an unhandled thread exception rather than a
        clean failure.
        """
        scriptrunner = TestScriptRunner("good_script.py")
        Runtime._instance = None

        # has_script_started=True so only the missing-Runtime gate is under test.
        with patch("streamlit.runtime.get_instance") as mock_get_instance:
            scriptrunner._on_script_finished(
                _finished_run_ctx(has_script_started=True),
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                premature_stop=False,
                run_descriptor=RunDescriptor.create(),
            )

        mock_get_instance.assert_not_called()

    def test_stale_widget_removal_skipped_when_stopped_for_rerun(self):
        """A run stopped for rerun must reset triggers without dropping widgets.

        Later widgets never registered, so ``widget_ids_this_run`` is incomplete.
        ``on_script_finished`` still runs so button triggers reset.
        """
        scriptrunner = TestScriptRunner("good_script.py")
        with patch.object(
            SessionState, "on_script_finished"
        ) as mock_on_script_finished:
            scriptrunner._on_script_finished(
                _finished_run_ctx(has_script_started=True),
                ScriptRunnerEvent.SCRIPT_STOPPED_FOR_RERUN,
                premature_stop=False,
                run_descriptor=RunDescriptor.create(),
            )

        mock_on_script_finished.assert_called_once()
        assert mock_on_script_finished.call_args.kwargs["remove_stale_widgets"] is False

    @parameterized.expand(
        [
            (ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,),
            (ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS,),
        ]
    )
    def test_stale_widget_removal_runs_when_script_completes(self, event):
        """The counterpart to the skip case above.

        Without this, a gate stuck at False would leak stale widget state after
        every completed run while the skip test kept passing.
        """
        scriptrunner = TestScriptRunner("good_script.py")
        with patch.object(
            SessionState, "on_script_finished"
        ) as mock_on_script_finished:
            scriptrunner._on_script_finished(
                _finished_run_ctx(has_script_started=True),
                event,
                premature_stop=False,
                run_descriptor=RunDescriptor.create(),
            )

        mock_on_script_finished.assert_called_once()
        assert mock_on_script_finished.call_args.kwargs["remove_stale_widgets"] is True

    @parameterized.expand([("stopped_by_callback", False), ("replaced", True)])
    def test_stop_in_callbacks_cleans_up_only_fragments_that_ran(
        self, _name: str, stop_requested: bool
    ) -> None:
        """A run that a callback stopped removes stale widgets only of the
        fragments that ran in its callbacks. A runner that was told to stop, as
        when another one replaces it, leaves the shared state alone, because its
        callbacks may not have drawn all their widgets.
        """
        scriptrunner = TestScriptRunner("good_script.py")
        if stop_requested:
            scriptrunner.request_stop()
        ctx = _finished_run_ctx(has_script_started=False)
        ctx.shared.new_fragment_ids.snapshot.return_value = frozenset({"dialog"})
        with patch.object(
            SessionState, "on_script_finished"
        ) as mock_on_script_finished:
            scriptrunner._on_script_finished(
                ctx,
                ScriptRunnerEvent.SCRIPT_STOPPED_IN_CALLBACKS,
                premature_stop=True,
                run_descriptor=RunDescriptor.create(),
            )

        if stop_requested:
            mock_on_script_finished.assert_not_called()
        else:
            mock_on_script_finished.assert_called_once_with(
                frozenset(), remove_stale_widgets=True, fragment_ids_run=["dialog"]
            )

    def test_dg_stack_preserved_for_fragment_rerun(self):
        """Tests that the dg_stack and cursor are preserved for a fragment rerun.

        Having a fragment rerun that is interrupted by a RerunException triggered by
        another fragment run simulates what we have seen in the issue where the main app
        was rendered inside of a dialog when two fragment-related reruns were handled
        in the same ScriptRunner thread.
        """
        # Pass a fragment_id_queue so the runner keeps fragment_storage instead of
        # clearing it.
        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["my_fragment1"])
        )

        # set the dg_stack from the fragment to simulate a populated dg_stack of
        # a real app
        dg_stack_set_by_fragment = (
            DeltaGenerator(),
            DeltaGenerator(),
            DeltaGenerator(),
            DeltaGenerator(),
        )
        scriptrunner._fragment_storage.register(
            "my_fragment1",
            lambda: context_dg_stack.set(dg_stack_set_by_fragment),
        )

        # yielding a rerun request will raise a RerunException in the script runner
        # with the provided RerunData
        on_scriptrunner_yield_mock = MagicMock()
        on_scriptrunner_yield_mock.side_effect = [
            # the original_dg_stack will be set to the dg_stack populated by the first
            # requested_rerun of the fragment
            ScriptRequest(
                ScriptRequestType.RERUN, RerunData(fragment_id_queue=["my_fragment1"])
            ),
            ScriptRequest(ScriptRequestType.STOP),
        ]
        scriptrunner._requests.on_scriptrunner_yield = on_scriptrunner_yield_mock

        scriptrunner.start()
        scriptrunner.join()

        assert len(scriptrunner.get_runner_thread_dg_stack()) == len(
            dg_stack_set_by_fragment
        )
        assert scriptrunner.get_runner_thread_dg_stack() == dg_stack_set_by_fragment

    def test_dg_stack_reset_for_full_app_rerun(self):
        """Tests that the dg_stack and cursor are reset for a full app rerun."""

        # Pass a fragment_id_queue so the runner keeps fragment_storage instead of
        # clearing it.
        scriptrunner = TestScriptRunner(
            "good_script.py", RerunData(fragment_id_queue=["my_fragment1"])
        )
        # simulate a dg_stack populated by the fragment
        dg_stack_set_by_fragment = (
            DeltaGenerator(),
            DeltaGenerator(),
            DeltaGenerator(),
            DeltaGenerator(),
        )
        scriptrunner._fragment_storage.register(
            "my_fragment1",
            lambda: context_dg_stack.set(dg_stack_set_by_fragment),
        )

        # yielding a rerun request will raise a RerunException in the script runner
        # with the provided RerunData
        on_scriptrunner_yield_mock = MagicMock()
        on_scriptrunner_yield_mock.side_effect = [
            # raise RerunException for full app run
            ScriptRequest(ScriptRequestType.RERUN, RerunData()),
            ScriptRequest(ScriptRequestType.STOP),
        ]
        scriptrunner._requests.on_scriptrunner_yield = on_scriptrunner_yield_mock

        scriptrunner.start()
        scriptrunner.join()

        # for full app run, the dg_stack should have been reset
        assert len(scriptrunner.get_runner_thread_dg_stack()) == 1

    # TODO: re-enable after flakiness is fixed
    def off_test_multiple_scriptrunners(self):
        """Tests that multiple scriptrunners can run simultaneously."""
        # This scriptrunner will run before the other 3. It's used to retrieve
        # the widget id before initializing deltas on other runners.
        scriptrunner = TestScriptRunner("widgets_script.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()

        # Get the widget ID of a radio button and shut down the first runner.
        require_widgets_deltas([scriptrunner])
        radio_widget_id = scriptrunner.get_widget_id("radio", "radio")
        scriptrunner.request_stop()
        scriptrunner.join()
        self._assert_no_exceptions(scriptrunner)

        # Build several runners. Each will set a different string value for
        # its radio button.
        runners = []
        for ii in range(3):
            runner = TestScriptRunner("widgets_script.py")
            runners.append(runner)

            states = WidgetStates()
            _create_widget(radio_widget_id, states).string_value = str(ii)
            runner.request_rerun(RerunData(widget_states=states))

        # Start the runners and wait a beat.
        for runner in runners:
            runner.start()

        require_widgets_deltas(runners)

        # Ensure that each runner's radio value is as expected.
        for ii, runner in enumerate(runners):
            self._assert_text_deltas(
                runner, ["False", "ahoy!", str(ii), "False", "loop_forever"]
            )
            runner.request_stop()

        time.sleep(0.1)

        # Shut 'em all down!
        for runner in runners:
            runner.join()

        for runner in runners:
            self._assert_no_exceptions(runner)
            self._assert_control_events(
                runner,
                [
                    ScriptRunnerEvent.SCRIPT_STARTED,
                    ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                    ScriptRunnerEvent.SHUTDOWN,
                ],
            )

    def test_parallel_coordinator_is_fresh_per_run(self):
        """Each script run constructs a brand new
        ParallelFragmentCoordinator. A leaked instance would carry the
        previous run's stop event / worker exception into the next run.

        ``coordinator_id_capture.py`` calls ``st.rerun()`` once so the
        runner does two full runs in a single start/join cycle —
        back-to-back ``request_rerun`` calls coalesce.
        """
        scriptrunner = TestScriptRunner("coordinator_id_capture.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        ids = scriptrunner._session_state["coordinator_ids"]
        assert len(ids) == 2
        assert ids[0] != ids[1]

    def test_parallel_coordinator_join_called_after_exec(self):
        """The script runner must call ``coordinator.join()`` exactly once
        after a successful full-app run, before clearing fragment storage."""
        join_calls: list[int] = []
        original_join = ParallelFragmentCoordinator.join

        def recording_join(self):
            join_calls.append(1)
            return original_join(self)

        with patch.object(ParallelFragmentCoordinator, "join", recording_join):
            scriptrunner = TestScriptRunner("good_script.py")
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()
            scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        assert len(join_calls) == 1

    @testutil.patch_config_options({"browser.gatherUsageStats": True})
    def test_page_profile_reports_each_parallel_fragment(self) -> None:
        """Each parallel fragment run reports its own times, which are also in
        the run's commands and cache usage.
        """
        st.cache_resource.clear()
        scriptrunner = TestScriptRunner("parallel_fragment_usage.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        (page_profile,) = (
            msg.page_profile
            for msg in scriptrunner.forward_msgs()
            if msg.HasField("page_profile")
        )
        usage = page_profile.parallel_fragment_usage
        assert usage.run_count == 2
        assert not usage.HasField("overflow")
        slow, fast = sorted(usage.runs, key=lambda run: -run.cache_time)

        # The slow fragment computes the cached value for 0.1s, then sleeps 0.1s.
        assert slow.cache_time >= 100_000
        assert slow.exec_time >= 200_000
        assert fast.cache_time == 0
        for run in (slow, fast):
            assert 0 < run.command_time <= run.exec_time
            assert 0 <= run.start_time <= page_profile.exec_time
        # The main script ends long before the slow fragment.
        assert usage.wait_time >= 100_000
        assert slow.start_time + slow.exec_time <= page_profile.exec_time

        assert usage.cache_usage.cache_resource.misses == 1
        assert page_profile.cache_usage.cache_resource.misses == 1
        assert sum(command.time for command in page_profile.commands) >= (
            slow.command_time + fast.command_time
        )

    @testutil.patch_config_options({"browser.gatherUsageStats": True})
    def test_page_profile_wait_time_includes_drain_after_early_stop(self) -> None:
        """When the script stops early, the time spent draining running
        parallel fragments counts as wait time.
        """
        scriptrunner = TestScriptRunner("parallel_fragment_stop.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        (page_profile,) = (
            msg.page_profile
            for msg in scriptrunner.forward_msgs()
            if msg.HasField("page_profile")
        )
        usage = page_profile.parallel_fragment_usage
        assert usage.run_count == 1
        # st.stop() runs right after dispatch, so the drain waits for most of the
        # fragment's 0.2s sleep.
        assert usage.wait_time >= 100_000
        assert usage.wait_time <= page_profile.exec_time

    def _start_cache_compute_owner_and_create_waiter(
        self,
    ) -> tuple[TestScriptRunner, TestScriptRunner, threading.Event, threading.Event]:
        st.cache_data.clear()
        Runtime.instance().cache_storage_manager = MemoryCacheStorageManager()
        owner_compute_started = threading.Event()
        release_compute = threading.Event()
        waiter_call_started = threading.Event()
        owner = TestScriptRunner("cancellable_cache_wait.py")
        waiter = TestScriptRunner("cancellable_cache_wait.py")
        owner._session_state["compute_started"] = owner_compute_started
        owner._session_state["release_compute"] = release_compute
        owner._session_state["cache_call_started"] = threading.Event()
        waiter._session_state["compute_started"] = threading.Event()
        waiter._session_state["release_compute"] = release_compute
        waiter._session_state["cache_call_started"] = waiter_call_started

        owner.start()
        try:
            assert owner_compute_started.wait(timeout=1)
        except BaseException:
            release_compute.set()
            if owner._script_thread is not None:
                owner._script_thread.join(timeout=_CACHE_WAITER_THREAD_TIMEOUT_SECS)
            raise
        return owner, waiter, release_compute, waiter_call_started

    @testutil.patch_config_options({"runner.postScriptGC": False})
    def test_stop_ends_cache_waiter_while_owner_keeps_computing(self):
        """Stopping a cache waiter does not interrupt the compute owner."""
        owner, waiter, release_compute, waiter_call_started = (
            self._start_cache_compute_owner_and_create_waiter()
        )

        try:
            waiter.start()
            assert waiter_call_started.wait(timeout=1)

            waiter.request_stop()
            assert waiter._script_thread is not None
            waiter._script_thread.join(timeout=_CACHE_WAITER_THREAD_TIMEOUT_SECS)
            assert not waiter._script_thread.is_alive()
            assert not release_compute.is_set()
        finally:
            release_compute.set()
            if owner._script_thread is not None:
                owner._script_thread.join(timeout=_CACHE_WAITER_THREAD_TIMEOUT_SECS)
            if waiter._script_thread is not None:
                waiter._script_thread.join(timeout=_CACHE_WAITER_THREAD_TIMEOUT_SECS)

        assert owner._script_thread is not None
        assert not owner._script_thread.is_alive()
        self._assert_no_exceptions(owner)
        self._assert_no_exceptions(waiter)

    @testutil.patch_config_options({"runner.postScriptGC": False})
    def test_rerun_restarts_cache_waiter_before_owner_finishes(self):
        """A slow rerun restarts a cache waiter before the owner finishes."""
        owner, waiter, release_compute, waiter_call_started = (
            self._start_cache_compute_owner_and_create_waiter()
        )

        try:
            waiter.start()
            assert waiter_call_started.wait(timeout=1)
            waiter_call_started.clear()

            # This is the request path used when runner.fastReruns is false.
            waiter.request_rerun(RerunData())
            assert waiter_call_started.wait(timeout=1)
            assert waiter.events.count(ScriptRunnerEvent.SCRIPT_STARTED) == 2
            assert not release_compute.is_set()
        finally:
            release_compute.set()
            if owner._script_thread is not None:
                owner._script_thread.join(timeout=_CACHE_WAITER_THREAD_TIMEOUT_SECS)
            if waiter._script_thread is not None:
                waiter._script_thread.join(timeout=_CACHE_WAITER_THREAD_TIMEOUT_SECS)

        assert owner._script_thread is not None
        assert waiter._script_thread is not None
        assert not owner._script_thread.is_alive()
        assert not waiter._script_thread.is_alive()
        self._assert_no_exceptions(owner)
        self._assert_no_exceptions(waiter)
        self._assert_text_deltas(waiter, ["cached value"])

    def test_parallel_coordinator_drain_on_rerun_exception(self):
        """When ``exec()`` raises RerunException (e.g. user code calls
        ``st.rerun()``), the script runner's try/except must call
        ``coordinator.drain()`` and re-raise so the rerun loop sees the
        exception and runs the script again."""
        drain_calls: list[int] = []
        original_drain = ParallelFragmentCoordinator.drain

        def recording_drain(self):
            drain_calls.append(1)
            return original_drain(self)

        with patch.object(ParallelFragmentCoordinator, "drain", recording_drain):
            scriptrunner = TestScriptRunner("rerun_once_then_finish.py")
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()
            scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        # The first run's st.rerun() raises RerunException -> drain() runs once.
        # The second run completes normally -> no drain call.
        assert len(drain_calls) == 1
        # Two SCRIPT_STARTED events confirm the rerun was honored.
        started_events = [
            e for e in scriptrunner.events if e == ScriptRunnerEvent.SCRIPT_STARTED
        ]
        assert len(started_events) == 2

    @patch("streamlit.runtime.scriptrunner.script_runner.get_script_run_ctx")
    def test_script_thread_yield_check_worker_exception_wins_over_request(
        self, patched_get_script_run_ctx
    ):
        """On the script-thread branch, a stored worker exception is
        re-raised before any external RERUN/STOP request from
        ``ScriptRequests`` is dequeued. The worker's RerunData is preserved
        so the rerun loop honors the worker's intent, not the external
        request that arrived concurrently.
        """
        worker_rerun_data = RerunData(query_string="from_worker")
        worker_exc = RerunException(worker_rerun_data)

        ctx = MagicMock()
        ctx.parallel_coordinator.worker_exception = worker_exc
        patched_get_script_run_ctx.return_value = ctx

        scriptrunner = TestScriptRunner("good_script.py")
        # Queue an external rerun request that should NOT win over the
        # worker's stored exception.
        external_rerun_data = RerunData(query_string="external")
        scriptrunner._requests.request_rerun(external_rerun_data)

        with patch.object(scriptrunner, "_is_in_script_thread", return_value=True):
            scriptrunner._execing = True
            with pytest.raises(RerunException) as excinfo:
                scriptrunner._maybe_handle_execution_control_request()

        assert excinfo.value.rerun_data is worker_rerun_data

    def test_page_script_hash_to_script_path(self):
        scriptrunner = TestScriptRunner("good_navigation_script.py")
        scriptrunner.request_rerun(RerunData(page_name="good_script2"))
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        self._assert_events(
            scriptrunner,
            [
                ScriptRunnerEvent.SCRIPT_STARTED,
                ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,  # Navigation call
                ScriptRunnerEvent.ENQUEUE_FORWARD_MSG,  # text delta
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.SHUTDOWN,
            ],
        )
        self._assert_text_deltas(scriptrunner, [text_utf2])
        assert (
            os.path.join(
                os.path.dirname(__file__), "test_data", "good_navigation_script.py"
            )
            == sys.modules["__main__"].__file__
        ), " ScriptRunner should set the __main__.__file__ attribute correctly"

        shutdown_data = scriptrunner.event_data[-1]
        assert (
            shutdown_data["client_state"].page_script_hash
            == "74c2683ab3d8427292ef911e1e05a630"
        )

    def test_event_loop_installed_on_script_thread(self):
        """asyncio.get_event_loop() succeeds on the script thread because a
        persistent, non-running loop is installed for the session."""
        scriptrunner = TestScriptRunner("asyncio_event_loop.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        captured = scriptrunner._session_state["captured_loops"]
        assert isinstance(captured[0], asyncio.AbstractEventLoop)
        assert captured[0] is scriptrunner._test_event_loop
        # The installed loop is initially idle and can run library async work.
        assert scriptrunner._session_state["loop_running"] is False
        assert scriptrunner._session_state["sync_library_result"] == 42

    def test_closed_caller_loop_fails_without_replacement(self):
        """ScriptRunner does not replace a closed caller-owned loop."""
        loop = asyncio.new_event_loop()
        loop.close()
        scriptrunner = TestScriptRunner("asyncio_event_loop.py", event_loop=loop)
        scriptrunner.start()
        scriptrunner.join()

        assert len(scriptrunner.script_thread_exceptions) == 1
        assert str(scriptrunner.script_thread_exceptions[0]) == (
            "ScriptRunner event loop is closed"
        )
        assert scriptrunner.events == [ScriptRunnerEvent.SHUTDOWN]
        assert scriptrunner._event_loop is None

    def test_missing_event_loop_fails_without_replacement(self) -> None:
        """ScriptRunner raises when its caller-owned loop has been cleared."""
        scriptrunner = TestScriptRunner("good_script.py")
        scriptrunner._event_loop = None
        scriptrunner.start()
        scriptrunner.join()

        assert len(scriptrunner.script_thread_exceptions) == 1
        assert str(scriptrunner.script_thread_exceptions[0]) == (
            "ScriptRunner event loop is no longer available"
        )

    @patch("streamlit.env_util.IS_EMSCRIPTEN", True)
    def test_event_loop_is_neither_installed_nor_cleared_on_emscripten(self) -> None:
        """On Emscripten (Pyodide), the runner leaves the host's loop policy alone.

        Pyodide's loop policy treats ``set_event_loop`` as replacing its default
        loop, so neither the install nor the shutdown detach may call it.
        """
        scriptrunner = TestScriptRunner("good_script.py")
        with patch(
            "streamlit.runtime.scriptrunner.script_runner.asyncio.set_event_loop"
        ) as mock_set_event_loop:
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()
            scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        assert ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS in scriptrunner.events
        mock_set_event_loop.assert_not_called()

    def test_event_loop_persists_across_reruns(self):
        """The same loop object is current on every rerun of a session."""
        scriptrunner = TestScriptRunner("asyncio_event_loop.py")
        scriptrunner.request_rerun(RerunData())
        scriptrunner.start()
        scriptrunner.join()

        self._assert_no_exceptions(scriptrunner)
        captured = scriptrunner._session_state["captured_loops"]
        assert len(captured) == 2
        assert captured[0] is captured[1]
        assert captured[0] is scriptrunner._test_event_loop

    def test_asyncio_run_uses_temporary_loop_without_closing_persistent_loop(self):
        """User code calling asyncio.run() keeps working: our loop never runs,
        so there is no nested-loop conflict, and asyncio.run() closes its own
        temporary loop rather than ours."""
        loop = asyncio.new_event_loop()
        try:
            scriptrunner = TestScriptRunner("asyncio_event_loop.py", event_loop=loop)
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()
            scriptrunner.join()

            self._assert_no_exceptions(scriptrunner)
            assert scriptrunner._session_state["asyncio_run_result"] == 42
            # asyncio.run() must not have closed the persistent loop during
            # the script, and ScriptRunner must not close a caller-owned loop.
            assert (
                scriptrunner._session_state["persistent_loop_closed_mid_run"] is False
            )
            assert not loop.is_closed()
        finally:
            loop.close()

    def test_event_loop_detached_after_scriptrunner_shutdown(self):
        """After the script thread stops the runner's loop reference is cleared,
        but the loop itself remains open — it is owned by AppSession (or the
        test harness) and must survive runner churn."""
        loop = asyncio.new_event_loop()
        try:
            scriptrunner = TestScriptRunner("asyncio_event_loop.py", event_loop=loop)
            scriptrunner.request_rerun(RerunData())
            scriptrunner.start()
            scriptrunner.join()

            # ScriptRunner cleared its own reference but did not close the loop.
            assert scriptrunner._event_loop is None
            assert not loop.is_closed()
        finally:
            loop.close()

    def test_same_loop_across_sequential_scriptrunners(self):
        """A loop shared across multiple sequential ScriptRunners (simulating
        AppSession fastRerun churn) remains the same object throughout."""
        shared_loop = asyncio.new_event_loop()
        try:
            first = TestScriptRunner("asyncio_event_loop.py", event_loop=shared_loop)
            first.request_rerun(RerunData())
            first.start()
            first.join()
            self._assert_no_exceptions(first)

            # First runner captured the loop; it must be our shared_loop.
            first_captured = first._session_state["captured_loops"][0]
            assert first_captured is shared_loop

            # Start a second runner with the same loop (simulates a fastRerun
            # or reconnect where AppSession creates a new ScriptRunner but
            # passes the same _script_event_loop).
            second = TestScriptRunner("asyncio_event_loop.py", event_loop=shared_loop)
            second.request_rerun(RerunData())
            second.start()
            second.join()
            self._assert_no_exceptions(second)

            second_captured = second._session_state["captured_loops"][0]
            assert second_captured is shared_loop
        finally:
            shared_loop.close()

    def _assert_no_exceptions(self, scriptrunner: TestScriptRunner) -> None:
        """Assert that no uncaught exceptions were thrown in the
        scriptrunner's run thread.
        """
        assert scriptrunner.script_thread_exceptions == []

    def _assert_events(
        self, scriptrunner: TestScriptRunner, expected_events: list[ScriptRunnerEvent]
    ) -> None:
        """Assert that the ScriptRunnerEvents emitted by a TestScriptRunner
        are what we expect."""
        assert expected_events == scriptrunner.events

    def _assert_control_events(
        self, scriptrunner: TestScriptRunner, expected_events: list[ScriptRunnerEvent]
    ) -> None:
        """Assert the non-data ScriptRunnerEvents emitted by a TestScriptRunner
        are what we expect. ("Non-data" refers to all events except
        ENQUEUE_FORWARD_MSG.)
        """
        control_events = [
            event for event in scriptrunner.events if _is_control_event(event)
        ]
        assert expected_events == control_events

    def _assert_forward_msgs(
        self, scriptrunner: TestScriptRunner, messages: list[ForwardMsg]
    ) -> None:
        """Assert that the ScriptRunner's ForwardMsgQueue contains the
        given list of ForwardMsgs.
        """
        assert messages == scriptrunner.forward_msgs()

    def _assert_num_deltas(
        self, scriptrunner: TestScriptRunner, num_deltas: int
    ) -> None:
        """Assert that the given number of delta ForwardMsgs were enqueued
        during script execution.

        Parameters
        ----------
        scriptrunner : TestScriptRunner
        num_deltas : int

        """
        assert num_deltas == len(scriptrunner.deltas())

    def _assert_text_deltas(
        self, scriptrunner: TestScriptRunner, text_deltas: list[str]
    ) -> None:
        """Assert that the scriptrunner's ForwardMsgQueue contains text deltas
        with the given contents.
        """
        assert text_deltas == scriptrunner.text_deltas()


class TestScriptRunner(ScriptRunner):
    """Subclasses ScriptRunner to provide some testing features."""

    # PyTest is unable to collect Test classes with __init__,
    # and issues PytestCollectionWarning: cannot collect test class
    # Since class TestScriptRunner is a helper class,
    # there is no need for class TestScriptRunner to be collected by PyTest
    # To prevent PytestCollectionWarning we set __test__ property to False
    __test__ = False

    def __init__(
        self,
        script_name: str,
        initial_rerun_data: RerunData | None = None,
        event_loop: asyncio.AbstractEventLoop | None = None,
        *,
        main_script_path_override: str | None = None,
        script_entrypoint: Callable[[], None] | None = None,
        on_script_error: Callable[[Exception], bool | None] | None = None,
    ):
        """Initialize the ScriptRunner for the given script_name.

        ``initial_rerun_data`` defaults to a full-app rerun; supply data with a
        ``fragment_id_queue`` to begin with a fragment run.

        A supplied ``event_loop`` remains caller-owned. Otherwise, this helper
        creates a loop and closes it when the script thread exits.
        """
        # DeltaGenerator deltas will be enqueued into self.forward_msg_queue.
        self.forward_msg_queue = ForwardMsgQueue()

        main_script_path = (
            main_script_path_override
            if main_script_path_override is not None
            else os.path.join(os.path.dirname(__file__), "test_data", script_name)
        )

        self._owns_test_event_loop = event_loop is None
        if event_loop is None:
            event_loop = asyncio.new_event_loop()
        self._test_event_loop = event_loop

        script_cache = ScriptCache()
        super().__init__(
            session_id="test session id",
            main_script_path=main_script_path,
            session_state=SessionState(),
            uploaded_file_mgr=MemoryUploadedFileManager("/mock/upload"),
            script_cache=script_cache,
            initial_rerun_data=initial_rerun_data
            if initial_rerun_data is not None
            else RerunData(),
            user_info={"email": "test@example.com"},
            fragment_storage=MemoryFragmentStorage(),
            pages_manager=PagesManager(
                main_script_path,
                script_cache,
                disable_pages_directory=script_entrypoint is not None,
            ),
            event_loop=event_loop,
            on_script_error=on_script_error,
            script_entrypoint=script_entrypoint,
        )

        # Accumulates uncaught exceptions thrown by our run thread.
        self.script_thread_exceptions: list[BaseException] = []

        # Accumulates all ScriptRunnerEvents emitted by us.
        self.events: list[ScriptRunnerEvent] = []
        self.event_data: list[Any] = []

        def record_event(
            sender: ScriptRunner | None, event: ScriptRunnerEvent, **kwargs
        ) -> None:
            # Assert that we're not getting unexpected `sender` params
            # from ScriptRunner.on_event
            assert sender is None or sender == self, (
                "Unexpected ScriptRunnerEvent sender!"
            )

            self.events.append(event)
            self.event_data.append(kwargs)

            # Send ENQUEUE_FORWARD_MSGs to our queue
            if event == ScriptRunnerEvent.ENQUEUE_FORWARD_MSG:
                forward_msg = kwargs["forward_msg"]
                self.forward_msg_queue.enqueue(forward_msg)

        self.on_event.connect(record_event, weak=False)

    def _run_script_thread(self) -> None:
        try:
            super()._run_script_thread()
        except BaseException as e:
            self.script_thread_exceptions.append(e)
        finally:
            if self._owns_test_event_loop and not self._test_event_loop.is_closed():
                self._test_event_loop.close()

    def _run_script(self, rerun_data: RerunData) -> None:
        self.clear_forward_msgs()
        super()._run_script(rerun_data)

        # Set the _dg_stack here to the one belonging to the thread context
        self._dg_stack = context_dg_stack.get()

    def join(self) -> None:
        """Join the script_thread if it's running."""
        if self._script_thread is not None:
            self._script_thread.join()

    def clear_forward_msgs(self) -> None:
        """Clear all messages from our ForwardMsgQueue."""
        self.forward_msg_queue.clear()

    def forward_msgs(self) -> list[ForwardMsg]:
        """Return all messages in our ForwardMsgQueue."""
        return self.forward_msg_queue._queue

    def deltas(self) -> list[Delta]:
        """Return the delta messages in our ForwardMsgQueue."""
        return [
            msg.delta for msg in self.forward_msg_queue._queue if msg.HasField("delta")
        ]

    def elements(self) -> list[Element]:
        """Return the delta.new_element messages in our ForwardMsgQueue."""
        return [delta.new_element for delta in self.deltas()]

    def text_deltas(self) -> list[str]:
        """Return the string contents of text deltas in our ForwardMsgQueue"""
        return [
            element.text.body
            for element in self.elements()
            if element.WhichOneof("type") == "text"
        ]

    def get_widget_id(self, widget_type: str, label: str) -> str | None:
        """Returns the id of the widget with the specified type and label"""
        for delta in self.deltas():
            new_element = getattr(delta, "new_element", None)
            widget = getattr(new_element, widget_type, None)
            widget_label = getattr(widget, "label", None)
            if widget_label == label:
                return widget.id
        return None

    def get_runner_thread_dg_stack(self) -> tuple[DeltaGenerator, ...]:
        """The returned stack was set by the ScriptRunner thread and, thus, has its context."""
        return self._dg_stack


def require_widgets_deltas(
    runners: list[TestScriptRunner], timeout: float = 15
) -> None:
    """Wait for the given ScriptRunners to each produce the appropriate
    number of deltas for widgets_script.py before a timeout. If the timeout
    is reached, the runners will all be shutdown and an error will be thrown.
    """
    # widgets_script.py has 8 deltas, then a 1-delta loop. If 9
    # have been emitted, we can proceed with the test..
    NUM_DELTAS = 9

    t0 = time.time()
    num_complete = 0
    while time.time() - t0 < timeout:
        time.sleep(0.1)
        num_complete = sum(
            1 for runner in runners if len(runner.deltas()) >= NUM_DELTAS
        )
        if num_complete == len(runners):
            return

    # If we get here, at least 1 runner hasn't yet completed before our
    # timeout. Create an error string for debugging.
    err_string = f"require_widgets_deltas() timed out after {timeout}s ({num_complete}/{len(runners)} runners complete)"
    for runner in runners:
        if len(runner.deltas()) < NUM_DELTAS:
            err_string += f"\n- incomplete deltas: {runner.text_deltas()}"

    # Shutdown all runners before throwing an error, so that the script
    # doesn't hang forever.
    for runner in runners:
        runner.request_stop()
    for runner in runners:
        runner.join()

    raise RuntimeError(err_string)


def test_scriptrunner_repr_uses_util_repr_format() -> None:
    """ScriptRunner.__repr__ delegates to util.repr_ and exposes its concrete class name."""
    runner = TestScriptRunner("not_a_script.py")
    rendered = repr(runner)
    # util.repr_ formats instances as "<ClassName(field=value, ...)>".
    assert rendered.startswith(f"{type(runner).__name__}(")


@pytest.mark.parametrize(
    "invoke",
    [
        pytest.param(lambda r: r._get_script_run_ctx(), id="get_script_run_ctx"),
        # Call the base implementation directly: TestScriptRunner swallows the
        # exception into script_thread_exceptions, hiding the guard's RuntimeError.
        pytest.param(
            lambda r: ScriptRunner._run_script_thread(r), id="run_script_thread"
        ),
        pytest.param(lambda r: r._run_script(RerunData()), id="run_script"),
    ],
)
def test_script_thread_methods_raise_when_called_off_thread(
    invoke: Callable[[TestScriptRunner], object],
) -> None:
    """Script-thread-only methods must raise when called from another thread."""
    runner = TestScriptRunner("not_a_script.py")
    with pytest.raises(RuntimeError, match="must be called from the script thread"):
        invoke(runner)


def test_set_execing_flag_disallows_nested_calls() -> None:
    """_set_execing_flag raises when nested while already execing."""
    runner = TestScriptRunner("not_a_script.py")
    with runner._set_execing_flag():
        with pytest.raises(RuntimeError, match="Nested set_execing_flag call"):
            with runner._set_execing_flag():
                pass


@pytest.mark.parametrize(
    "side_effect",
    [
        pytest.param(None, id="happy_path"),
        # Failures in optional cleanup must never propagate.
        pytest.param(RuntimeError("boom"), id="swallows_exceptions"),
    ],
)
def test_clean_problem_modules_handles_keras_and_matplotlib(
    side_effect: Exception | None,
) -> None:
    """_clean_problem_modules clears Keras + closes matplotlib, swallowing errors."""
    fake_keras = MagicMock()
    fake_keras.backend.clear_session.side_effect = side_effect
    fake_plt = MagicMock()
    fake_plt.close.side_effect = side_effect

    with patch.dict(
        sys.modules, {"keras": fake_keras, "matplotlib.pyplot": fake_plt}, clear=False
    ):
        _clean_problem_modules()

    fake_keras.backend.clear_session.assert_called_once()
    fake_plt.close.assert_called_once_with("all")


def test_log_if_error_logs_exception_and_does_not_raise() -> None:
    """_log_if_error must catch exceptions and log them instead of propagating."""

    def raises() -> None:
        raise ValueError("kaboom")

    with patch.object(script_runner_module, "_LOGGER") as mock_logger:
        _log_if_error(raises)

    mock_logger.warning.assert_called_once()


def test_parallel_fragment_wait_errors_dont_replace_the_scripts_exception() -> None:
    """A failure while recording the fragment wait never replaces the exception
    the wait block is re-raising, and never raises on its own.
    """
    ctx = MagicMock()
    ctx.gather_usage_stats = True
    ctx.shared.parallel_fragments.add_wait_time.side_effect = RuntimeError("bug")

    with _recording_parallel_fragment_wait(ctx):
        pass
    with (
        pytest.raises(StopException),
        _recording_parallel_fragment_wait(ctx),
    ):
        raise StopException

    assert ctx.shared.parallel_fragments.add_wait_time.call_count == 2


@pytest.fixture
def mock_runtime() -> Iterator[MagicMock]:
    """Install a mocked Runtime singleton, which script runs read."""
    runtime_instance = MagicMock(spec=Runtime)
    runtime_instance.media_file_mgr = MediaFileManager(
        MemoryMediaFileStorage("/mock/media")
    )
    Runtime._instance = runtime_instance
    yield runtime_instance
    Runtime._instance = None


def test_get_script_run_ctx_raises_without_a_context_on_the_script_thread() -> None:
    """_get_script_run_ctx raises when the script thread has no ScriptRunContext."""
    runner = TestScriptRunner("not_a_script.py")

    with (
        patch.object(runner, "_is_in_script_thread", return_value=True),
        patch.object(script_runner_module, "get_script_run_ctx", return_value=None),
        pytest.raises(RuntimeError, match="null ScriptRunContext"),
    ):
        runner._get_script_run_ctx()


@pytest.mark.usefixtures("mock_runtime")
def test_shutdown_is_sent_when_building_the_final_client_state_fails() -> None:
    """A failure while snapshotting the client state at shutdown is logged and
    SHUTDOWN is still sent, without a client state.
    """
    runner = TestScriptRunner("good_script.py")
    # Pretend an earlier run filled the context so SHUTDOWN tries to snapshot it.
    runner._has_reset_context = True
    runner.request_stop()

    with (
        patch.object(
            script_runner_module, "ClientState", side_effect=RuntimeError("boom")
        ),
        patch.object(script_runner_module, "_LOGGER") as mock_logger,
    ):
        runner.start()
        runner.join()

    assert runner.script_thread_exceptions == []
    assert runner.events == [ScriptRunnerEvent.SHUTDOWN]
    assert runner.event_data[-1]["client_state"] is None
    mock_logger.exception.assert_called_once_with(
        "Failed to build client state during ScriptRunner shutdown"
    )


@pytest.mark.usefixtures("mock_runtime")
def test_unresolved_page_sends_page_not_found_and_runs_main_script() -> None:
    """When no script matches the requested page, the runner tells the frontend
    the page was not found and runs the main script instead.
    """
    runner = TestScriptRunner("good_script.py")
    runner.request_rerun(RerunData(page_name="missing_page"))

    with patch.object(
        runner._pages_manager, "get_initial_active_script", return_value=None
    ):
        runner.start()
        runner.join()

    assert runner.script_thread_exceptions == []
    page_not_found_names = [
        msg.page_not_found.page_name
        for msg in runner.forward_msgs()
        if msg.HasField("page_not_found")
    ]
    assert page_not_found_names == ["missing_page"]
    assert runner.text_deltas() == [text_utf]


@pytest.mark.usefixtures("mock_runtime")
def test_page_profile_failure_does_not_affect_the_script_run() -> None:
    """A failure while creating the page profile is logged and the run still
    finishes successfully without a page profile message.
    """
    runner = TestScriptRunner("good_script.py")
    runner.request_rerun(RerunData())

    with (
        testutil.patch_config_options({"browser.gatherUsageStats": True}),
        patch.object(
            script_runner_module,
            "create_page_profile_message",
            side_effect=RuntimeError("telemetry bug"),
        ),
        patch.object(script_runner_module, "_LOGGER") as mock_logger,
    ):
        runner.start()
        runner.join()

    assert runner.script_thread_exceptions == []
    assert ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS in runner.events
    assert not any(msg.HasField("page_profile") for msg in runner.forward_msgs())
    assert runner.text_deltas() == [text_utf]
    assert "Failed to create page profile" in [
        logged.args[0] for logged in mock_logger.debug.call_args_list
    ]


@pytest.mark.usefixtures("mock_runtime")
def test_callable_entrypoint_runs_across_reruns_without_compiling_or_mutating_main(
    tmp_path: Path,
) -> None:
    """Callable entrypoints skip bytecode compile, fake __main__, and modified_sys_path."""
    # Point main_script_path to a distinct dir with an unparseable file to prove
    # neither ScriptCache.get_bytecode nor modified_sys_path runs.
    fake_dir = tmp_path / "callable_pkg"
    fake_dir.mkdir()
    fake_script = fake_dir / "app.py"
    fake_script.write_text("def syntax_error(:\n")

    original_main = sys.modules["__main__"]
    original_sys_path = list(sys.path)
    shared_runs: list[int] = []
    observed_main_is_original: list[bool] = []
    observed_dir_in_sys_path: list[bool] = []

    def entrypoint() -> None:
        local_counter = 0
        local_counter += 1
        shared_runs.append(local_counter)
        observed_main_is_original.append(sys.modules["__main__"] is original_main)
        observed_dir_in_sys_path.append(str(fake_dir) in sys.path)
        st.text(f"run={len(shared_runs)} local={local_counter}")

    runner = TestScriptRunner(
        "unused.py",
        main_script_path_override=str(fake_script),
        script_entrypoint=entrypoint,
    )
    with patch.object(
        runner._script_cache,
        "get_bytecode",
        side_effect=AssertionError("get_bytecode must not be called"),
    ):
        runner.start()
        runner.join()

        # Run a second time on a fresh runner sharing the same callable to
        # verify locals reset while module/closure state persists.
        runner2 = TestScriptRunner(
            "unused.py",
            main_script_path_override=str(fake_script),
            script_entrypoint=entrypoint,
        )
        with patch.object(
            runner2._script_cache,
            "get_bytecode",
            side_effect=AssertionError("get_bytecode must not be called"),
        ):
            runner2.start()
            runner2.join()

    assert runner.script_thread_exceptions == []
    assert runner2.script_thread_exceptions == []
    assert runner.text_deltas() == ["run=1 local=1"]
    assert runner2.text_deltas() == ["run=2 local=1"]
    assert observed_main_is_original == [True, True]
    assert observed_dir_in_sys_path == [False, False]
    assert sys.modules["__main__"] is original_main
    assert sys.path == original_sys_path


@pytest.mark.usefixtures("mock_runtime")
def test_callable_entrypoint_fragment_rerun_does_not_reinvoke_top_level(
    tmp_path: Path,
) -> None:
    """Fragment reruns invoke only the fragment and not the top-level callable."""
    script_file = tmp_path / "app.py"
    script_file.write_text("")

    top_level_calls = 0
    fragment_calls = 0
    captured_fragment_id: list[str] = []

    def entrypoint() -> None:
        nonlocal top_level_calls
        top_level_calls += 1

        @_fragment
        def my_fragment() -> None:
            nonlocal fragment_calls
            fragment_calls += 1
            st.text(f"fragment={fragment_calls}")

        my_fragment()
        ctx = get_script_run_ctx()
        assert ctx is not None
        captured_fragment_id.extend(ctx.shared.new_fragment_ids.snapshot())

    runner = TestScriptRunner(
        "unused.py",
        main_script_path_override=str(script_file),
        script_entrypoint=entrypoint,
    )
    runner.start()
    runner.join()

    assert top_level_calls == 1
    assert fragment_calls == 1
    assert len(captured_fragment_id) == 1

    # Run a fragment-only rerun reusing the runner's fragment storage.
    fragment_runner = TestScriptRunner(
        "unused.py",
        initial_rerun_data=RerunData(fragment_id_queue=[captured_fragment_id[0]]),
        main_script_path_override=str(script_file),
        script_entrypoint=entrypoint,
    )
    fragment_runner._fragment_storage = runner._fragment_storage
    fragment_runner.start()
    fragment_runner.join()

    assert fragment_runner.script_thread_exceptions == []
    assert top_level_calls == 1
    assert fragment_calls == 2
    assert fragment_runner.text_deltas() == ["fragment=2"]


@pytest.mark.usefixtures("mock_runtime")
def test_callable_entrypoint_supports_stop_rerun_and_on_script_error(
    tmp_path: Path,
) -> None:
    """st.stop(), st.rerun(), and on_script_error work with callable entrypoints."""
    script_file = tmp_path / "app.py"
    script_file.write_text("")

    # 1. st.stop() halts execution without triggering on_script_error.
    handled_errors: list[Exception] = []

    def stop_entrypoint() -> None:
        st.text("before stop")
        st.stop()
        st.text("after stop")

    stop_runner = TestScriptRunner(
        "unused.py",
        main_script_path_override=str(script_file),
        script_entrypoint=stop_entrypoint,
        on_script_error=lambda exc: handled_errors.append(exc) or True,
    )
    stop_runner.start()
    stop_runner.join()
    assert stop_runner.text_deltas() == ["before stop"]
    assert handled_errors == []

    # 2. st.rerun() triggers a second invocation of the callable.
    rerun_count = 0

    def rerun_entrypoint() -> None:
        nonlocal rerun_count
        rerun_count += 1
        st.text(f"attempt={rerun_count}")
        if rerun_count == 1:
            st.rerun()

    rerun_runner = TestScriptRunner(
        "unused.py",
        main_script_path_override=str(script_file),
        script_entrypoint=rerun_entrypoint,
    )
    rerun_runner.start()
    rerun_runner.join()
    assert rerun_count == 2
    assert rerun_runner.text_deltas() == ["attempt=2"]

    # 3. Uncaught exceptions reach on_script_error and can be suppressed.
    def failing_entrypoint() -> None:
        raise ValueError("callable error")

    def suppress_error(exc: Exception) -> bool:
        handled_errors.append(exc)
        st.text(f"handled={exc}")
        return True

    error_runner = TestScriptRunner(
        "unused.py",
        main_script_path_override=str(script_file),
        script_entrypoint=failing_entrypoint,
        on_script_error=suppress_error,
    )
    error_runner.start()
    error_runner.join()
    assert len(handled_errors) == 1
    assert isinstance(handled_errors[0], ValueError)
    assert error_runner.text_deltas() == ["handled=callable error"]
    assert not any(
        msg.HasField("delta") and msg.delta.new_element.HasField("exception")
        for msg in error_runner.forward_msgs()
    )


@pytest.mark.usefixtures("mock_runtime")
@pytest.mark.parametrize("kind", ["coroutine", "sync_gen", "async_gen", "future"])
def test_callable_entrypoint_rejects_awaitable_and_generator_returns(
    tmp_path: Path, kind: str
) -> None:
    """Sync wrappers returning awaitables or generators are cleaned up and rejected."""
    script_file = tmp_path / "app.py"
    script_file.write_text("")
    caught: list[Exception] = []
    returned_obj: list[Any] = []

    async def _coro() -> None:
        return None

    def _sync_gen():
        yield 1

    async def _async_gen():
        yield 1

    def wrapper() -> Any:
        if kind == "coroutine":
            obj: Any = _coro()
        elif kind == "sync_gen":
            obj = _sync_gen()
        elif kind == "async_gen":
            obj = _async_gen()
        else:
            obj = asyncio.get_event_loop().create_future()
        returned_obj.append(obj)
        return obj

    def record_error(exc: Exception) -> bool:
        caught.append(exc)
        return True

    runner = TestScriptRunner(
        "unused.py",
        main_script_path_override=str(script_file),
        script_entrypoint=wrapper,
        on_script_error=record_error,
    )
    runner.start()
    runner.join()

    assert len(caught) == 1
    assert getattr(caught[0], "error_id", None) == (
        "app-callable-returns-awaitable-or-generator"
    )
    if kind == "coroutine":
        assert returned_obj[0].cr_frame is None
    elif kind == "sync_gen":
        assert returned_obj[0].gi_frame is None
    elif kind == "future":
        assert returned_obj[0].cancelled() is True


@pytest.mark.usefixtures("mock_runtime")
def test_callable_entrypoint_takes_precedence_over_pages_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Callable entrypoints run directly even when pages/ exists, without mutating class state."""
    (tmp_path / "pages").mkdir()
    script_file = tmp_path / "app.py"
    script_file.write_text("import streamlit as st\nst.text('from file')\n")

    monkeypatch.setattr(PagesManager, "uses_pages_directory", None)

    def entrypoint() -> None:
        st.text("from callable")

    runner = TestScriptRunner(
        "unused.py",
        main_script_path_override=str(script_file),
        script_entrypoint=entrypoint,
    )
    with patch.object(
        script_runner_module,
        "_mpa_v1",
        side_effect=AssertionError("_mpa_v1 must not run for callable entrypoints"),
    ):
        runner.start()
        runner.join()

    assert runner.text_deltas() == ["from callable"]
    assert PagesManager.uses_pages_directory is None


def test_invoke_script_entrypoint_logs_cleanup_error_and_still_rejects() -> None:
    """``_invoke_script_entrypoint`` logs generator cleanup errors and still raises the API error."""

    def failing_close_gen() -> Iterator[int]:
        try:
            yield 1
        finally:
            raise RuntimeError("cleanup boom")

    gen = failing_close_gen()
    next(gen)

    with (
        patch.object(script_runner_module._LOGGER, "debug") as mock_debug,
        pytest.raises(st.errors.StreamlitAPIException) as exc_info,
    ):
        script_runner_module._invoke_script_entrypoint(lambda: gen)

    assert exc_info.value.error_id == "app-callable-returns-awaitable-or-generator"
    mock_debug.assert_called_once_with(
        "Failed to close rejected entrypoint result.", exc_info=True
    )
