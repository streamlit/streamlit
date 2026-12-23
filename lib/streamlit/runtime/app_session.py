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
import json
import os
import sys
import threading
import uuid
from enum import Enum
from typing import TYPE_CHECKING, Any, Final

from google.protobuf.json_format import ParseDict

import streamlit.elements.exception as exception_utils
from streamlit import config, env_util, runtime
from streamlit.errors import StreamlitAPIException
from streamlit.logger import get_logger
from streamlit.proto.ClientState_pb2 import ClientState
from streamlit.proto.Common_pb2 import FileURLs, FileURLsRequest
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.proto.GitInfo_pb2 import GitInfo
from streamlit.proto.NewSession_pb2 import (
    Config,
    CustomThemeConfig,
    FontFace,
    NewSession,
    UserInfo,
)
from streamlit.runtime import caching
from streamlit.runtime.backend_operation_handler import (
    BackendOperationDispatcher,
    DeferredFileHandler,
    DismissSkillsNudgeHandler,
    InstallSkillsHandler,
)
from streamlit.runtime.dataframe_chunk_handler import DataframeChunkHandler
from streamlit.runtime.forward_msg_queue import ForwardMsgQueue
from streamlit.runtime.fragment import FragmentStorage, MemoryFragmentStorage
from streamlit.runtime.metrics_util import Installation
from streamlit.runtime.pages_manager import PagesManager
from streamlit.runtime.scriptrunner import (
    RerunData,
    RunDescriptor,
    ScriptRunContext,
    ScriptRunner,
    ScriptRunnerEvent,
)
from streamlit.runtime.secrets import secrets_singleton
from streamlit.runtime.state.query_params import sanitize_query_string
from streamlit.runtime.theme_util import parse_fonts_with_source
from streamlit.string_util import to_snake_case
from streamlit.version import STREAMLIT_VERSION_STRING
from streamlit.watcher import LocalSourcesWatcher

if TYPE_CHECKING:
    from collections.abc import Callable

    from google.protobuf.internal.containers import RepeatedScalarFieldContainer

    from streamlit.proto.BackMsg_pb2 import (
        BackendOperationRequest,
        BackMsg,
    )
    from streamlit.proto.ClientState_pb2 import ContextInfo
    from streamlit.runtime.script_data import ScriptData
    from streamlit.runtime.scriptrunner.script_cache import ScriptCache
    from streamlit.runtime.scriptrunner_utils.script_run_context import (
        OnScriptErrorHandler,
        UserInfoType,
    )
    from streamlit.runtime.state import SessionState
    from streamlit.runtime.uploaded_file_manager import UploadedFileManager
    from streamlit.source_util import PageHash, PageInfo

_LOGGER: Final = get_logger(__name__)

# Skills-nudge suppression reasons worth reporting to telemetry: the ones that
# tell us something actionable about adoption. The rest are deliberately dropped
# to ``""`` — ``headless`` alone fires for every deployed app and would swamp the
# metric, and "no agent harness" / "already installed" / "user dismissed" are
# either already measurable from the page profile or simply not interesting.
_REPORTED_NUDGE_SUPPRESSION_REASONS: Final = frozenset(
    {"conflict", "check_failed", "check_unreadable"}
)


def _close_script_event_loop(loop: asyncio.AbstractEventLoop) -> None:
    """Best-effort close the AppSession-owned loop at session teardown.

    Resource owners must release loop-bound resources before session teardown
    and must not close this shared loop themselves. Streamlit installs the loop
    but does not run it continuously, although user or library code may drive
    it explicitly.

    If another runner is still driving the loop, closure is deferred because
    tasks cannot be safely inspected or cancelled cross-thread. Otherwise,
    pending tasks, async generators, and the default executor are drained when
    Python permits the loop to be driven on this thread.
    """
    if env_util.IS_EMSCRIPTEN:
        # On Emscripten, the session reuses the host's event loop (see
        # AppSession), which it doesn't own. Pyodide's loop also ignores
        # close() and always reports itself as running.
        return
    if loop.is_closed():
        return
    if loop.is_running():
        _LOGGER.warning(
            "Deferring script event loop closure because the loop is still running"
        )
        return

    tasks_to_cancel = asyncio.all_tasks(loop)
    for task in tasks_to_cancel:
        task.cancel()
    try:
        running_loop = asyncio.get_running_loop()
    except RuntimeError:
        running_loop = None
    if running_loop is None:
        # No other loop is running on this thread; safe to drive the loop.
        if tasks_to_cancel:
            loop.run_until_complete(
                asyncio.gather(*tasks_to_cancel, return_exceptions=True)
            )
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.run_until_complete(loop.shutdown_default_executor())

    # The loop can start on another thread after the check above.
    if loop.is_running():
        _LOGGER.warning(
            "Deferring script event loop closure because the loop is still running"
        )
        return
    try:
        loop.close()
    except RuntimeError:
        # BaseEventLoop.close() raises RuntimeError only when the loop is
        # running. Re-check state so unrelated RuntimeErrors still propagate.
        if not loop.is_running():
            raise
        _LOGGER.warning(
            "Deferring script event loop closure because the loop started running"
        )


class AppSessionState(Enum):
    APP_NOT_RUNNING = "APP_NOT_RUNNING"
    APP_IS_RUNNING = "APP_IS_RUNNING"
    SHUTDOWN_REQUESTED = "SHUTDOWN_REQUESTED"


class AppSession:
    """
    Contains session data for a single "user" of an active app
    (that is, a connected browser tab).

    Each AppSession has its own ScriptData, root DeltaGenerator, ScriptRunner,
    and widget state.

    An AppSession is attached to each thread involved in running its script.

    """

    def __init__(
        self,
        script_data: ScriptData,
        uploaded_file_manager: UploadedFileManager,
        script_cache: ScriptCache,
        message_enqueued_callback: Callable[[], None] | None,
        user_info: UserInfoType,
        session_id_override: str | None = None,
        on_script_error: OnScriptErrorHandler | None = None,
    ) -> None:
        """Initialize the AppSession.

        Parameters
        ----------
        script_data
            Object storing parameters related to running a script

        uploaded_file_manager
            Used to manage files uploaded by users via the Streamlit web client.

        script_cache
            The app's ScriptCache instance. Stores cached user scripts. ScriptRunner
            uses the ScriptCache to avoid having to reload user scripts from disk
            on each rerun.

        message_enqueued_callback
            After enqueuing a message, this callable notification will be invoked.

        user_info
            A dict that contains information about the current user. For now,
            it only contains the user's email address.

            {
                "email": "example@example.com"
            }

            Information about the current user is optionally provided when a
            websocket connection is initialized via the "X-Streamlit-User" header.

        session_id_override
            The ID to assign to this session. Setting this can be useful when the
            service that a Streamlit Runtime is running in wants to tie the lifecycle of
            a Streamlit session to some other session-like object that it manages.

        on_script_error
            Callback to invoke when an uncaught exception occurs in user script code.
            Returns True to suppress the default exception display, or False/None
            to show the exception normally.
        """

        # Each AppSession has a unique string ID.
        self.id = session_id_override or str(uuid.uuid4())

        self._event_loop = asyncio.get_running_loop()

        # AppSession owns one persistent event loop for its script thread.
        # Streamlit installs the loop but does not run it continuously. The
        # loop outlives individual ScriptRunners so loop-bound session and
        # cache resources remain valid when a runner is replaced.
        # On Emscripten (Pyodide), the session reuses the host's loop instead: a
        # new loop would become the running loop and strand every task already
        # scheduled on the host's loop.
        self._script_event_loop: asyncio.AbstractEventLoop = (
            self._event_loop if env_util.IS_EMSCRIPTEN else asyncio.new_event_loop()
        )
        self._script_data = script_data
        self._uploaded_file_mgr = uploaded_file_manager
        self._script_cache = script_cache
        self._on_script_error = on_script_error
        self._pages_manager = PagesManager(
            script_data.main_script_path,
            self._script_cache,
            disable_pages_directory=script_data.script_entrypoint is not None,
        )

        # The browser queue contains messages that haven't yet been
        # delivered to the browser. Periodically, the server flushes
        # this queue and delivers its contents to the browser.
        self._browser_queue = ForwardMsgQueue()
        self._message_enqueued_callback = message_enqueued_callback

        self._state = AppSessionState.APP_NOT_RUNNING

        # Need to remember the client state here because when a script reruns
        # due to the source code changing we need to pass in the previous client state.
        self._client_state = ClientState()

        self._local_sources_watcher: LocalSourcesWatcher | None = None
        self._stop_config_listener: Callable[[], None] | None = None
        self._stop_pages_listener: Callable[[], None] | None = None

        self.register_file_watchers()

        self._run_on_save = config.get_option("server.runOnSave")

        self._scriptrunner: ScriptRunner | None = None
        # Set while the session is settled: no run chain is going, and every
        # message the last one produced has been sent to the client. The agent
        # API answers a request only then, because nothing in the message
        # stream says so: `script_finished` also arrives between the runs of one
        # chain (a callback, `st.rerun()`), and the Runtime sends messages after
        # they are enqueued. None until `track_settling` is called, so a browser
        # session, which nothing waits on, skips the bookkeeping.
        self._settled: asyncio.Event | None = None
        # True once the last run chain has ended, until the Runtime confirms
        # that every message the chain enqueued has been sent to the client.
        self._settle_pending = False

        # This needs to be lazily imported to avoid a dependency cycle.
        from streamlit.runtime.state import SessionState

        self._session_state = SessionState()
        self._user_info = user_info
        self._resumable = True
        # Pairs the resume flag with the owner dict. clear_user_info() and
        # matches_user_info() must observe both together.
        self._user_info_lock = threading.Lock()

        self._fragment_storage: FragmentStorage = MemoryFragmentStorage()
        self._pending_freshness_updates: dict[str, int] = {}
        self._freshness_precompute_plan: Any | None = None
        self._freshness_precompute_updates: dict[str, int] | None = None
        self._freshness_rerun_outstanding = False
        self._freshness_rerun_acknowledged = False

        self._backend_operation_dispatcher = self._create_backend_operation_dispatcher()

        # Store references to background tasks to prevent garbage collection.
        # Tasks are removed via add_done_callback when they complete.
        self._background_tasks: set[asyncio.Task[None]] = set()

        _LOGGER.debug("AppSession initialized (id=%s)", self.id)

    def __del__(self) -> None:
        """Ensure that we call shutdown() when an AppSession is garbage collected."""
        self.shutdown()

    def _create_backend_operation_dispatcher(self) -> BackendOperationDispatcher:
        """Create and configure the backend operation dispatcher.

        Registers handlers for all supported backend operation request types.
        """
        dispatcher = BackendOperationDispatcher()

        dispatcher.register(
            "deferred_file",
            DeferredFileHandler(lambda: runtime.get_instance().media_file_mgr),
        )

        dispatcher.register(
            "dataframe_chunk",
            DataframeChunkHandler(lambda: runtime.get_instance().dataframe_source_mgr),
        )

        # Bind the app dir via the ScriptData (not ``self``) so the handler's
        # closure does not capture the AppSession, which would create a
        # reference cycle the disconnect ref-leak test guards against.
        script_data = self._script_data
        dispatcher.register(
            "install_skills",
            InstallSkillsHandler(lambda: os.path.dirname(script_data.main_script_path)),
        )
        dispatcher.register("dismiss_skills_nudge", DismissSkillsNudgeHandler())

        return dispatcher

    def register_file_watchers(self) -> None:
        """Register handlers to be called when various files are changed.

        Files that we watch include:
          - source files that already exist (for edits)
          - `.py` files in the main script's `pages/` directory (for file additions
            and deletions)
          - project and user-level config.toml files
          - the project-level secrets.toml files

        Callable entrypoint sessions only register config.toml and secrets.toml
        listeners (skipping LocalSourcesWatcher).

        AppSession calls this on construction, and WebsocketSessionManager calls it
        again when a disconnected session reconnects. Does nothing when
        ``server.fileWatcherType`` is ``"none"``.
        """
        if config.get_option("server.fileWatcherType") == "none":
            return

        # Callable entrypoints skip source watching: the session holds the callable
        # for the process lifetime, so reloading its module on edit would only rerun
        # the stale function.
        if self._script_data.script_entrypoint is None:
            if self._local_sources_watcher is None:
                self._local_sources_watcher = LocalSourcesWatcher(self._pages_manager)

            self._local_sources_watcher.register_file_change_callback(
                self._on_source_file_changed
            )
        self._stop_config_listener = config.on_config_parsed(
            self._on_source_file_changed, force_connect=True
        )
        secrets_singleton.file_change_listener.connect(self._on_secrets_file_changed)

    def disconnect_file_watchers(self) -> None:
        """Disconnect the file watcher handlers registered by register_file_watchers."""
        if self._local_sources_watcher is not None:
            self._local_sources_watcher.close()
        if self._stop_config_listener is not None:
            self._stop_config_listener()
        if self._stop_pages_listener is not None:
            self._stop_pages_listener()

        secrets_singleton.file_change_listener.disconnect(self._on_secrets_file_changed)

        self._local_sources_watcher = None
        self._stop_config_listener = None
        self._stop_pages_listener = None

    def clear_session_caches(self) -> None:
        """Release this session's cached data and resources at shutdown, which
        frees their memory and runs their release hooks.
        """
        from streamlit.runtime import freshness

        freshness.clear_session(self.id)
        caching.clear_session_data_cache(self.id)
        caching.clear_session_resource_cache(self.id)

    def flush_browser_queue(self) -> list[ForwardMsg]:
        """Clear the forward message queue and return the messages it contained.

        The Server calls this periodically to deliver new messages
        to the browser connected to this app.

        Returns
        -------
        list[ForwardMsg]
            The messages that were removed from the queue and should
            be delivered to the browser.

        """
        return self._browser_queue.flush()

    def on_flushed_messages_sent(self) -> None:
        """Settle a tracked session once its last run chain's messages are sent.

        The Runtime loop calls this after it has sent the session's client
        every message that ``flush_browser_queue`` returned. A tracked session
        whose run chain has ended settles here if nothing has been enqueued
        since that flush. Otherwise, the enqueue has already requested another
        flush cycle, which ends with another call.

        Notes
        -----
        Threading: UNSAFE. Must be called on the session's event loop.
        """
        if (
            self._settle_pending
            and self._settled is not None
            and self._browser_queue.is_empty()
        ):
            self._settle_pending = False
            self._settled.set()

    def track_settling(self) -> None:
        """Start tracking whether the session is settled.

        ``is_settled`` and ``wait_until_settled`` need this. Call it before the
        session's first run. A session that never calls it skips the
        bookkeeping, including the extra flush cycle the end of each run chain
        requests.

        Notes
        -----
        Threading: UNSAFE. Must be called on the session's event loop. The
        settle state is only kept consistent on that loop, so a tracked session
        should not rerun on source file changes, which a file watcher thread
        starts.
        """
        if self._settled is None:
            self._settled = asyncio.Event()
            if self._scriptrunner is None:
                self._settled.set()

    @property
    def is_settled(self) -> bool:
        """Whether the session's last run chain is over and fully delivered.

        A session is settled when no ScriptRunner exists or is queued to run,
        and every message the last run chain enqueued has been sent to the
        session's client. A run chain is everything one ScriptRunner runs
        before it shuts down, including reruns from callbacks, ``st.rerun``,
        ``st.switch_page``, and queued fragment runs.

        Raises
        ------
        RuntimeError
            If ``track_settling`` was not called.
        """
        return self._tracked_settled().is_set()

    async def wait_until_settled(self) -> None:
        """Wait until the session is settled or shut down.

        Returns at once if the session is already settled. The wait has no
        bound of its own, because a run that never finishes never settles, so
        callers should bound it, for example with ``asyncio.timeout``.

        Raises
        ------
        RuntimeError
            If ``track_settling`` was not called.

        Notes
        -----
        Threading: UNSAFE. Must be called on the session's event loop.
        """
        settled = self._tracked_settled()
        # A new run can start between the event being set and this coroutine
        # resuming, so recheck before returning.
        while not settled.is_set():
            await settled.wait()

    def _tracked_settled(self) -> asyncio.Event:
        if self._settled is None:
            raise RuntimeError(
                "This session does not track settling; call track_settling() first."
            )
        return self._settled

    def _unsettle(self) -> None:
        """Mark a tracked session as not settled until its next run chain ends."""
        if self._settled is not None:
            self._settle_pending = False
            self._settled.clear()

    def _settle_once_delivered(self) -> None:
        """Settle a tracked session once every queued message has been sent to the client."""
        if self._settled is None:
            return
        self._settle_pending = True
        # The Runtime loop only runs a flush cycle after a message is enqueued,
        # and the session settles at the end of one. When the run chain's last
        # messages were already flushed, nothing else may be enqueued, so ask
        # for a cycle here.
        if self._message_enqueued_callback:
            self._message_enqueued_callback()

    def shutdown(self) -> None:
        """Shut down the AppSession.

        It's an error to use a AppSession after it's been shut down.

        """
        if self._state != AppSessionState.SHUTDOWN_REQUESTED:
            _LOGGER.debug("Shutting down (id=%s)", self.id)
            # Clear any unused session files in upload file manager and media
            # file manager
            self._uploaded_file_mgr.remove_session_files(self.id)

            if runtime.exists():
                rt = runtime.get_instance()
                rt.media_file_mgr.clear_session_refs(self.id)
                rt.media_file_mgr.remove_orphaned_files()
                rt.dataframe_source_mgr.clear_all_for_session(self.id)

            # Shut down the ScriptRunner, if one is active.
            # self._state must not be set to SHUTDOWN_REQUESTED until
            # *after* this is called.
            self.request_script_stop()

            self._state = AppSessionState.SHUTDOWN_REQUESTED

            # A closed session is never flushed again, so nothing may keep
            # waiting for it to settle.
            if self._settled is not None:
                self._settle_pending = False
                self._settled.set()

            # Disconnect all file watchers if we haven't already, although we will have
            # generally already done so by the time we get here.
            self.disconnect_file_watchers()

            # Clear any session caches. This ensures shutdown hooks are called. A
            # failing on_release hook must not skip the rest of the shutdown, or
            # stop the server from shutting down its other sessions.
            try:
                self.clear_session_caches()
            except Exception:
                _LOGGER.exception("Failed to clear the caches of a shut down session")

            # Close the script-thread event loop only when there is no active
            # ScriptRunner to wait for. When a runner exists, its SHUTDOWN event
            # fires after script execution has unwound and the runner has
            # detached the loop, so we defer the close there to avoid a race
            # with in-flight user code.
            if self._scriptrunner is None:
                _close_script_event_loop(self._script_event_loop)

    def _enqueue_forward_msg(self, msg: ForwardMsg) -> None:
        """Enqueue a new ForwardMsg to our browser queue.

        Call this only on this session's event loop (``self._event_loop``).
        ForwardMsgQueue is not thread-safe, so callers on other threads, such
        as ScriptRunner or file-watcher threads, must schedule the call with
        ``_call_soon_on_event_loop``.

        Parameters
        ----------
        msg : ForwardMsg
            The message to enqueue

        """
        self._browser_queue.enqueue(msg)
        if self._message_enqueued_callback:
            self._message_enqueued_callback()

    def handle_backmsg(self, msg: BackMsg) -> None:
        """Process a BackMsg."""
        try:
            msg_type = msg.WhichOneof("type")
            if msg_type == "rerun_script":
                self._handle_rerun_script_request(msg.rerun_script)
            elif msg_type == "load_git_info":
                self._handle_git_information_request()
            elif msg_type == "clear_cache":
                self._handle_clear_cache_request()
            elif msg_type == "app_heartbeat":
                self._handle_app_heartbeat_request()
            elif msg_type == "set_run_on_save":
                self._handle_set_run_on_save_request(msg.set_run_on_save)
            elif msg_type == "stop_script":
                self._handle_stop_script_request()
            elif msg_type == "file_urls_request":
                self._handle_file_urls_request(msg.file_urls_request)
            elif msg_type == "backend_operation_request":
                task = asyncio.create_task(
                    self._handle_backend_operation_request(
                        msg.backend_operation_request
                    )
                )
                task.set_name(f"backend_op_{msg.backend_operation_request.request_id}")
                # Store task reference to prevent garbage collection.
                # Remove from set when done via callback.
                self._background_tasks.add(task)
                task.add_done_callback(self._background_tasks.discard)
            else:
                _LOGGER.warning('No handler for "%s"', msg_type)

        except Exception as ex:
            _LOGGER.exception("Error processing back message")
            self.handle_backmsg_exception(ex)

    def handle_backmsg_exception(self, e: BaseException) -> None:
        """Handle an Exception raised while processing a BackMsg from the browser."""
        # This does a few things:
        # 1) Clears the current app in the browser.
        # 2) Marks the current app as "stopped" in the browser.
        # 3) HACK: Resets any script params that may have been broken (e.g. the
        # command-line when rerunning with wrong argv[0])

        # Ends whatever run was in progress. Only that run's ScriptRunner knows
        # its descriptor, so this script_finished carries no run identity.
        self._on_scriptrunner_event(
            self._scriptrunner, ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS
        )
        error_run_descriptor = RunDescriptor.create()
        self._on_scriptrunner_event(
            self._scriptrunner,
            ScriptRunnerEvent.SCRIPT_STARTED,
            page_script_hash="",
            run_descriptor=error_run_descriptor,
        )
        self._on_scriptrunner_event(
            self._scriptrunner,
            ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
            run_descriptor=error_run_descriptor,
        )

        # Send an Exception message to the frontend.
        # Because _on_scriptrunner_event does its work in an eventloop callback,
        # this exception ForwardMsg *must* also be enqueued in a callback,
        # so that it will be enqueued *after* the various ForwardMsgs that
        # _on_scriptrunner_event sends.
        self._call_soon_on_event_loop(
            lambda: self._enqueue_forward_msg(self._create_exception_message(e))
        )

    def request_rerun(self, client_state: ClientState | None) -> None:
        """Signal that we're interested in running the script.

        If the script is not already running, it will be started immediately.
        Otherwise, a rerun will be requested.

        Parameters
        ----------
        client_state : streamlit.proto.ClientState_pb2.ClientState | None
            The ClientState protobuf to run the script with, or None
            to use previous client state.

        """

        if self._state == AppSessionState.SHUTDOWN_REQUESTED:
            _LOGGER.warning("Discarding rerun request after shutdown")
            return

        if client_state:
            if client_state.is_freshness_rerun:
                if not self._freshness_rerun_outstanding:
                    return
                self._freshness_rerun_acknowledged = True

            fragment_ids = list(client_state.fragment_ids)
            fragment_id = client_state.fragment_id
            if fragment_id:
                fragment_ids.insert(0, fragment_id)

            # Early check whether this fragment still exists in the fragment storage or
            # might have been removed by a full app run. This is not merely a
            # performance optimization, but also fixes following potential situation:
            # A fragment run might create a new ScriptRunner when the current
            # ScriptRunner is in state STOPPED (in this case, the 'success' variable
            # below is false and the new ScriptRunner is created). This will lead to all
            # events that were not sent / received from the previous script runner to be
            # ignored in _handle_scriptrunner_event_on_event_loop, because the
            # _script_runner changed. When the full app rerun ScriptRunner is done
            # (STOPPED) but its events are not processed before the new ScriptRunner is
            # created, its finished message is not sent to the frontend and no
            # full-app-run cleanup is happening. This scenario can be triggered by the
            # example app described in
            # https://github.com/streamlit/streamlit/issues/9921, where the dialog
            # sometimes stays open.
            missing_fragment_id = next(
                (
                    candidate
                    for candidate in fragment_ids
                    if not self.has_fragment(candidate)
                ),
                None,
            )
            if missing_fragment_id is not None:
                _LOGGER.info(
                    "The fragment with id %s does not exist anymore - "
                    "it might have been removed during a preceding full-app rerun.",
                    missing_fragment_id,
                )
                if client_state.is_freshness_rerun:
                    self._freshness_rerun_outstanding = False
                    self._freshness_rerun_acknowledged = False
                    self._process_pending_freshness_updates()
                return

            if client_state.HasField("context_info"):
                self._client_state.context_info.CopyFrom(client_state.context_info)

            query_string = sanitize_query_string(client_state.query_string)
            rerun_data = RerunData(
                query_string=query_string,
                widget_states=client_state.widget_states,
                page_script_hash=client_state.page_script_hash,
                page_name=client_state.page_name,
                fragment_id_queue=list(dict.fromkeys(fragment_ids)),
                is_auto_rerun=client_state.is_auto_rerun,
                is_history_navigation=client_state.is_history_navigation,
                cached_message_hashes=frozenset(client_state.cached_message_hashes),
                # None, not an empty proto, when the client sent no browser
                # context, so the run and its saved client state keep saying so.
                context_info=client_state.context_info
                if client_state.HasField("context_info")
                else None,
            )
        else:
            rerun_data = RerunData()

        if self._scriptrunner is not None:
            if (
                bool(config.get_option("runner.fastReruns"))
                and not rerun_data.fragment_id
                and not rerun_data.fragment_id_queue
            ):
                # If fastReruns is enabled and this is *not* a rerun of a fragment,
                # we don't send rerun requests to our existing ScriptRunner. Instead, we
                # tell it to shut down. We'll then spin up a new ScriptRunner, below, to
                # handle the rerun immediately.
                self._scriptrunner.request_stop()
                self._scriptrunner = None
            else:
                # Either fastReruns is not enabled or this RERUN request is a request to
                # run a fragment. We send our current ScriptRunner a rerun request, and
                # if it's accepted, we're done.
                success = self._scriptrunner.request_rerun(rerun_data)
                if success:
                    return

        # If we are here, then either we have no ScriptRunner, or our
        # current ScriptRunner is shutting down and cannot handle a rerun
        # request - so we'll create and start a new ScriptRunner.
        self._create_scriptrunner(rerun_data)

    def request_script_stop(self) -> None:
        """Request that the scriptrunner stop execution.

        Does nothing if no scriptrunner exists.
        """
        if self._scriptrunner is not None:
            self._scriptrunner.request_stop()

    def is_resumable(self) -> bool:
        """Return whether a later connection may resume this session."""
        with self._user_info_lock:
            return self._resumable

    def clear_user_info(self) -> None:
        """Clear this session's user info so later connections cannot resume it."""
        # Hold the flag and the dict together. A reconnect must not observe a
        # resumable flag and then compare the dict after it has been cleared.
        with self._user_info_lock:
            self._resumable = False
            self._user_info.clear()

    def matches_user_info(self, user_info: UserInfoType) -> bool:
        """Return whether ``user_info`` matches this session's owner identity.

        Used to bind a session to the identity of the connection that created
        it. A reconnect (via ``existing_session_id``) may only reuse this
        session when the reconnecting connection presents the same
        ``user_info``; otherwise a different user could take over the session
        merely by presenting its id. The comparison is intentionally strict
        (full equality) so any identity difference fails closed to a fresh
        session rather than allowing a takeover.

        After ``clear_user_info`` runs, this returns ``False`` for every
        identity, including the anonymous ``{}``.
        """
        with self._user_info_lock:
            if not self._resumable:
                return False
            return self._user_info == user_info

    def _create_scriptrunner(self, initial_rerun_data: RerunData) -> None:
        """Create and run a new ScriptRunner with the given RerunData."""
        # Defensive recovery: if the session loop closed mid-session, replace it
        # so the new ScriptRunner gets a working one.
        if self._script_event_loop.is_closed():
            _LOGGER.warning(
                "The session-owned script event loop is closed. AppSession is "
                "creating a replacement; objects bound to the previous loop may no "
                "longer work. Code using the session-owned loop must not close it."
            )
            self._script_event_loop = asyncio.new_event_loop()

        self._scriptrunner = ScriptRunner(
            session_id=self.id,
            main_script_path=self._script_data.main_script_path,
            session_state=self._session_state,
            uploaded_file_mgr=self._uploaded_file_mgr,
            script_cache=self._script_cache,
            initial_rerun_data=initial_rerun_data,
            user_info=self._user_info,
            fragment_storage=self._fragment_storage,
            pages_manager=self._pages_manager,
            on_script_error=self._on_script_error,
            local_sources_watcher=self._local_sources_watcher,
            event_loop=self._script_event_loop,
            script_entrypoint=self._script_data.script_entrypoint,
        )
        self._scriptrunner.on_event.connect(self._on_scriptrunner_event)
        try:
            self._scriptrunner.start()
        except Exception:
            # A runner that never started would still accept rerun requests
            # when fastReruns is off, and they would never run.
            self._scriptrunner = None
            raise
        # Only once the runner has started, so a runner that fails to start
        # leaves the session settled. Its events reach this loop later, so none
        # can settle the session before this line runs.
        self._unsettle()

    @property
    def session_state(self) -> SessionState:
        return self._session_state

    @property
    def is_script_running(self) -> bool:
        """Whether a script run, including a fragment run, is in progress."""
        return self._state == AppSessionState.APP_IS_RUNNING

    @property
    def page_script_hash(self) -> PageHash:
        """The script hash of the page the latest run is on, or "" before any run."""
        return self._client_state.page_script_hash

    def get_pages(self) -> dict[PageHash, PageInfo]:
        """Return a copy of the app's pages, keyed by page script hash.

        Before ``st.navigation`` has run, this holds a single default entry for
        the main script.
        """
        return self._pages_manager.get_pages()

    def has_fragment(self, fragment_id: str) -> bool:
        """Return whether this session still holds the fragment ``fragment_id``.

        A full run drops every fragment it did not register, and
        ``request_rerun`` ignores a rerun of a fragment this session no longer
        holds.

        Notes
        -----
        Threading: SAFE. The fragment storage takes its own lock.
        """
        return self._fragment_storage.contains(fragment_id)

    def resolve_freshness_fragment_keys(
        self, fragment_keys: tuple[str, ...]
    ) -> list[str]:
        """Resolve the fragment keys that currently exist in this session."""
        resolved: dict[str, None] = {}
        for key in fragment_keys:
            try:
                for fragment_id in self._fragment_storage.resolve_target(key):
                    resolved[fragment_id] = None
            except StreamlitAPIException:
                continue
        return list(resolved)

    def request_freshness_update(self, signal_id: str, generation: int) -> None:
        """Queue a live update after a process-level signal moves."""
        self._call_soon_on_event_loop(
            lambda: self._handle_freshness_update(signal_id, generation)
        )

    def _handle_freshness_update(self, signal_id: str, generation: int) -> None:
        current = self._pending_freshness_updates.get(signal_id, 0)
        self._pending_freshness_updates[signal_id] = max(current, generation)
        self._process_pending_freshness_updates()

    def _process_pending_freshness_updates(self) -> None:
        if (
            not self._pending_freshness_updates
            or self._state != AppSessionState.APP_NOT_RUNNING
            or self._freshness_precompute_plan is not None
            or self._freshness_rerun_outstanding
        ):
            return

        from streamlit.runtime import freshness

        updates = dict(self._pending_freshness_updates)
        plan = freshness.prepare_session_update(self, updates)
        if plan is None or plan.fragment_ids == ():
            self._pending_freshness_updates.clear()
            return

        if plan.precompute_calls:
            self._freshness_precompute_plan = plan
            self._freshness_precompute_updates = updates
            scheduled = freshness.schedule_session_precompute(
                plan,
                lambda success: self._call_soon_on_event_loop(
                    lambda: self._finish_freshness_precompute(success)
                ),
            )
            if scheduled:
                return
            self._freshness_precompute_plan = None
            self._freshness_precompute_updates = None

        self._pending_freshness_updates.clear()
        self._enqueue_freshness_rerun(plan.fragment_ids)

    def _finish_freshness_precompute(self, success: bool) -> None:  # noqa: ARG002
        """Send the live update, falling back to foreground cache misses on failure."""
        plan = self._freshness_precompute_plan
        updates = self._freshness_precompute_updates
        self._freshness_precompute_plan = None
        self._freshness_precompute_updates = None
        if plan is None or updates is None:
            return
        if (
            self._state != AppSessionState.APP_NOT_RUNNING
            or updates != self._pending_freshness_updates
        ):
            self._process_pending_freshness_updates()
            return

        self._pending_freshness_updates.clear()
        self._enqueue_freshness_rerun(plan.fragment_ids)

    def _enqueue_freshness_rerun(self, fragment_ids: tuple[str, ...] | None) -> None:
        self._freshness_rerun_outstanding = True
        self._freshness_rerun_acknowledged = False
        msg = ForwardMsg()
        if fragment_ids:
            msg.freshness_rerun.fragment_ids.extend(fragment_ids)
        else:
            msg.freshness_rerun.SetInParent()
        self._enqueue_forward_msg(msg)

    def set_run_on_save(self, enabled: bool) -> None:
        """Set whether a change to a source file reruns the script.

        Unlike the ``set_run_on_save`` BackMsg, this does not notify the
        client. The next ``new_session`` message carries the value.

        Parameters
        ----------
        enabled : bool
            Whether a source file change reruns the script. When this is
            ``False``, the client is told that the script changed on disk.
        """
        self._run_on_save = enabled

    def create_detached_script_run_ctx(
        self, *, query_string: str, context_info: ContextInfo | None
    ) -> ScriptRunContext:
        """Create a script context for reading this session's state outside a run.

        App code that reads ``st.session_state`` or ``st.context``, such as a
        widget's ``format_func``, needs a script context to find its session.
        The returned context shares this session's state, user info, fragment
        storage, pages, and upload manager. It drops every message enqueued
        through it, cannot request a rerun, and is not attached to any thread.

        Its session state wrapper has its own lock, which does not exclude a
        running ScriptRunner. Only read through it while no run can start.

        Parameters
        ----------
        query_string : str
            The query string the context reports.
        context_info : ContextInfo or None
            The browser context that ``st.context`` reports, or ``None`` when
            the client stated none.

        Returns
        -------
        ScriptRunContext
            A new context for this session.
        """
        # This needs to be lazily imported to avoid a dependency cycle.
        from streamlit.runtime.state import SafeSessionState

        return ScriptRunContext(
            session_id=self.id,
            _enqueue=lambda _msg: None,
            query_string=query_string,
            session_state=SafeSessionState(
                self._session_state, yield_callback=lambda: None
            ),
            uploaded_file_mgr=self._uploaded_file_mgr,
            main_script_path=self._script_data.main_script_path,
            user_info=self._user_info,
            fragment_storage=self._fragment_storage,
            pages_manager=self._pages_manager,
            context_info=context_info,
        )

    def _should_rerun_on_file_change(self, filepath: str) -> bool:
        pages = self._pages_manager.get_pages()

        changed_page_script_hash = next(
            filter(lambda k: pages[k]["script_path"] == filepath, pages),
            None,
        )

        if changed_page_script_hash is not None:
            current_page_script_hash = self._client_state.page_script_hash
            return changed_page_script_hash == current_page_script_hash

        return True

    def _on_source_file_changed(self, filepath: str | None = None) -> None:
        """One of our source files changed. Clear the cache and schedule a rerun if
        appropriate.
        """
        self._script_cache.clear()

        if filepath is not None and not self._should_rerun_on_file_change(filepath):
            return

        if self._run_on_save:
            self.request_rerun(self._client_state)
        else:
            # File watchers run off the event loop, and ForwardMsgQueue is
            # single-threaded. This handoff prevents delta coalescing from
            # overwriting the notification.
            self._call_soon_on_event_loop(
                lambda: self._enqueue_forward_msg(self._create_file_change_message())
            )

    def _on_secrets_file_changed(self, _: Any) -> None:
        """Called when `secrets.file_change_listener` emits a Signal."""

        # NOTE: At the time of writing, this function only calls
        # `_on_source_file_changed`. The reason behind creating this function instead of
        # just passing `_on_source_file_changed` to `connect` / `disconnect` directly is
        # that every function that is passed to `connect` / `disconnect` must have at
        # least one argument for `sender` (in this case we don't really care about it,
        # thus `_`), and introducing an unnecessary argument to
        # `_on_source_file_changed` just for this purpose sounded finicky.
        self._on_source_file_changed()

    def _clear_queue(self, fragment_ids_this_run: list[str] | None = None) -> None:
        self._browser_queue.clear(
            retain_lifecycle_msgs=True, fragment_ids_this_run=fragment_ids_this_run
        )

    def _on_scriptrunner_event(
        self,
        sender: ScriptRunner | None,
        event: ScriptRunnerEvent,
        forward_msg: ForwardMsg | None = None,
        exception: BaseException | None = None,
        client_state: ClientState | None = None,
        page_script_hash: str | None = None,
        fragment_ids_this_run: list[str] | None = None,
        pages: dict[PageHash, PageInfo] | None = None,
        run_descriptor: RunDescriptor | None = None,
    ) -> None:
        """Called when our ScriptRunner emits an event.

        This is generally called from the sender ScriptRunner's script thread.
        We forward the event on to _handle_scriptrunner_event_on_event_loop,
        which will be called on the main thread.
        """
        self._call_soon_on_event_loop(
            lambda: self._handle_scriptrunner_event_on_event_loop(
                sender,
                event,
                forward_msg,
                exception,
                client_state,
                page_script_hash,
                fragment_ids_this_run,
                pages,
                run_descriptor,
            )
        )

    def _call_soon_on_event_loop(self, callback: Callable[[], None]) -> None:
        """Schedule ``callback`` on the session event loop.

        ScriptRunner events can arrive after the loop is closed (process
        shutdown or test teardown). Drop them instead of raising
        ``RuntimeError: Event loop is closed``.
        """
        try:
            self._event_loop.call_soon_threadsafe(callback)
        except RuntimeError:
            if not self._event_loop.is_closed():
                raise
            _LOGGER.debug("Dropped event-loop callback", exc_info=True)

    def _handle_scriptrunner_event_on_event_loop(
        self,
        sender: ScriptRunner | None,
        event: ScriptRunnerEvent,
        forward_msg: ForwardMsg | None = None,
        exception: BaseException | None = None,
        client_state: ClientState | None = None,
        page_script_hash: str | None = None,
        fragment_ids_this_run: list[str] | None = None,
        pages: dict[PageHash, PageInfo] | None = None,
        run_descriptor: RunDescriptor | None = None,
    ) -> None:
        """Handle a ScriptRunner event.

        This function must only be called on our eventloop thread.

        Parameters
        ----------
        sender : ScriptRunner | None
            The ScriptRunner that emitted the event. (This may be set to
            None when called from `handle_backmsg_exception`, if no
            ScriptRunner was active when the backmsg exception was raised.)

        event : ScriptRunnerEvent
            The event type.

        forward_msg : ForwardMsg | None
            The ForwardMsg to send to the frontend. Set only for the
            ENQUEUE_FORWARD_MSG event.

        exception : BaseException | None
            An exception thrown during compilation. Set only for the
            SCRIPT_STOPPED_WITH_COMPILE_ERROR event.

        client_state : streamlit.proto.ClientState_pb2.ClientState | None
            The ScriptRunner's final ClientState. Set only for the SHUTDOWN
            event, and None if the runner has no run state to report, for
            example because it stopped before its first run.

        page_script_hash : str | None
            A hash of the script path corresponding to the page currently being
            run. Set only for the SCRIPT_STARTED event.

        fragment_ids_this_run : list[str] | None
            The fragment IDs of the fragments being executed in this script run. Only
            set for the SCRIPT_STARTED event. If this value is falsy, this script run
            must be for the full script.

        pages : dict[PageHash, PageInfo] | None
            The app's pages at the start of the run. Set only for the
            SCRIPT_STARTED event.

        run_descriptor : RunDescriptor | None
            The run that the event starts or finishes, which AppSession copies
            into the new_session or script_finished metadata.

            - ScriptRunner always sends it, on SCRIPT_STARTED and on that
              run's finish event.
            - It is None only when the server fails to handle a request from
              the browser, for example a rerun or "Clear caches" request that
              raises. The app then replaces its content with the error, and
              handle_backmsg_exception first ends whatever run was in progress
              with a SCRIPT_STOPPED_WITH_SUCCESS. Only that run's ScriptRunner
              holds its descriptor.

            A script_finished without it has no metadata.run, so nothing can
            tell which run it ended. Neither the frontend nor the agent client
            reads run identity from script_finished, so they handle it like
            any other finish.
        """

        if (
            self._event_loop != asyncio.get_running_loop()
        ):  # pragma: no cover - defensive
            raise RuntimeError(
                "This function must only be called on the eventloop thread the AppSession was created on. "
                "This should never happen."
            )

        if sender is not self._scriptrunner:
            # This event was sent by a non-current ScriptRunner; ignore it.
            # This can happen after sppinng up a new ScriptRunner (to handle a
            # rerun request, for example) while another ScriptRunner is still
            # shutting down. The shutting-down ScriptRunner may still
            # emit events.
            _LOGGER.debug("Ignoring event from non-current ScriptRunner: %s", event)
            return

        prev_state = self._state

        if event == ScriptRunnerEvent.SCRIPT_STARTED:
            if self._state != AppSessionState.SHUTDOWN_REQUESTED:
                self._state = AppSessionState.APP_IS_RUNNING
            if page_script_hash is None:  # pragma: no cover - defensive
                raise RuntimeError(
                    "page_script_hash must be set for the SCRIPT_STARTED event. This should never happen."
                )
            if run_descriptor is None:  # pragma: no cover - defensive
                raise RuntimeError(
                    "run_descriptor must be set for the SCRIPT_STARTED event. This should never happen."
                )

            # Update the client state with the new page_script_hash if
            # necessary. This handles an edge case where a script is never
            # finishes (eg. by calling st.rerun()), but the page has changed
            # via st.navigation()
            if page_script_hash != self._client_state.page_script_hash:
                self._client_state.page_script_hash = page_script_hash

            self._clear_queue(fragment_ids_this_run)

            msg = self._create_new_session_message(
                page_script_hash, run_descriptor, pages
            )

            self._enqueue_forward_msg(msg)

        elif event in {
            ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
            ScriptRunnerEvent.SCRIPT_STOPPED_WITH_COMPILE_ERROR,
            ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS,
        }:
            if self._state != AppSessionState.SHUTDOWN_REQUESTED:
                self._state = AppSessionState.APP_NOT_RUNNING

            if event == ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS:
                status = ForwardMsg.FINISHED_SUCCESSFULLY
            elif event == ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS:
                status = ForwardMsg.FINISHED_FRAGMENT_RUN_SUCCESSFULLY
            else:
                status = ForwardMsg.FINISHED_WITH_COMPILE_ERROR

            self._enqueue_forward_msg(
                self._create_script_finished_message(status, run_descriptor)
            )

            if event in {
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS,
            }:
                # The script completed successfully: update our
                # LocalSourcesWatcher to account for any source code changes
                # that change which modules should be watched.
                if self._local_sources_watcher:
                    self._local_sources_watcher.update_watched_modules()
                    self._local_sources_watcher.update_watched_pages()
            else:
                # The script didn't complete successfully: send the exception
                # to the frontend.
                if exception is None:  # pragma: no cover - defensive
                    raise RuntimeError(
                        "exception must be set for the SCRIPT_STOPPED_WITH_COMPILE_ERROR event. "
                        "This should never happen."
                    )
                msg = ForwardMsg()
                exception_utils.marshall(
                    msg.session_event.script_compilation_exception, exception
                )
                self._enqueue_forward_msg(msg)

        elif event == ScriptRunnerEvent.SCRIPT_STOPPED_FOR_RERUN:
            self._state = AppSessionState.APP_NOT_RUNNING
            self._enqueue_forward_msg(
                self._create_script_finished_message(
                    ForwardMsg.FINISHED_EARLY_FOR_RERUN, run_descriptor
                )
            )
            if self._local_sources_watcher:
                self._local_sources_watcher.update_watched_modules()

        elif event == ScriptRunnerEvent.SHUTDOWN:
            try:
                if self._state == AppSessionState.SHUTDOWN_REQUESTED:
                    # Only clear media files and session caches if the script is done
                    # running AND the session is actually shutting down.
                    runtime.get_instance().media_file_mgr.clear_session_refs(self.id)
                    runtime.get_instance().dataframe_source_mgr.clear_all_for_session(
                        self.id
                    )
                    self.clear_session_caches()
                    _close_script_event_loop(self._script_event_loop)
            finally:
                if client_state is not None:
                    self._client_state = client_state
                # Final runner state must be retained and the completed runner
                # released even when best-effort teardown cannot close the loop.
                self._scriptrunner = None
                if self._state != AppSessionState.SHUTDOWN_REQUESTED:
                    # No script runs once the current runner is gone. Reset the
                    # state here because a runner stopped before its run started
                    # sends no stop event; the resulting status message ends the
                    # browser's "Stopping..." state.
                    self._state = AppSessionState.APP_NOT_RUNNING
                    # The run chain's messages were all enqueued before this
                    # event, since every runner event reaches this loop in order.
                    self._settle_once_delivered()

        elif event == ScriptRunnerEvent.ENQUEUE_FORWARD_MSG:
            if forward_msg is None:  # pragma: no cover - defensive
                raise RuntimeError(
                    "null forward_msg in ENQUEUE_FORWARD_MSG event. This should never happen."
                )
            self._enqueue_forward_msg(forward_msg)

        # Send a message if our run state changed
        app_was_running = prev_state == AppSessionState.APP_IS_RUNNING
        app_is_running = self._state == AppSessionState.APP_IS_RUNNING
        if app_is_running != app_was_running:
            self._enqueue_forward_msg(self._create_session_status_changed_message())
        if self._freshness_rerun_acknowledged and event in {
            ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
            ScriptRunnerEvent.SCRIPT_STOPPED_WITH_COMPILE_ERROR,
            ScriptRunnerEvent.FRAGMENT_STOPPED_WITH_SUCCESS,
        }:
            self._freshness_rerun_outstanding = False
            self._freshness_rerun_acknowledged = False
        if not app_is_running and event != ScriptRunnerEvent.SCRIPT_STOPPED_FOR_RERUN:
            self._process_pending_freshness_updates()

    def _create_session_status_changed_message(self) -> ForwardMsg:
        """Create and return a session_status_changed ForwardMsg."""
        msg = ForwardMsg()
        msg.session_status_changed.run_on_save = self._run_on_save
        msg.session_status_changed.script_is_running = (
            self._state == AppSessionState.APP_IS_RUNNING
        )
        return msg

    def _create_file_change_message(self) -> ForwardMsg:
        """Create and return a 'script_changed_on_disk' ForwardMsg."""
        msg = ForwardMsg()
        msg.session_event.script_changed_on_disk = True
        return msg

    def _create_new_session_message(
        self,
        page_script_hash: str,
        run_descriptor: RunDescriptor,
        pages: dict[PageHash, PageInfo] | None = None,
    ) -> ForwardMsg:
        """Create and return a new_session ForwardMsg."""
        msg = ForwardMsg()
        _set_run_identity(msg, run_descriptor)

        msg.new_session.name = self._script_data.name
        msg.new_session.main_script_path = self._pages_manager.main_script_path
        msg.new_session.main_script_hash = self._pages_manager.main_script_hash
        msg.new_session.page_script_hash = page_script_hash

        self._populate_app_pages(
            msg.new_session, pages or self._pages_manager.get_pages()
        )
        _populate_config_msg(
            msg.new_session.config,
            is_callable_entrypoint=self._script_data.script_entrypoint is not None,
        )

        # Handles theme sections
        # [theme] configs
        _populate_theme_msg(msg.new_session.custom_theme)
        # [theme.light] configs
        _populate_theme_msg(
            msg.new_session.custom_theme.light,
            f"theme.{config.CustomThemeCategories.LIGHT.value}",
        )
        # [theme.dark] configs
        _populate_theme_msg(
            msg.new_session.custom_theme.dark,
            f"theme.{config.CustomThemeCategories.DARK.value}",
        )
        # [theme.sidebar] configs
        _populate_theme_msg(
            msg.new_session.custom_theme.sidebar,
            f"theme.{config.CustomThemeCategories.SIDEBAR.value}",
        )
        # [theme.light.sidebar] configs
        _populate_theme_msg(
            msg.new_session.custom_theme.light.sidebar,
            f"theme.{config.CustomThemeCategories.LIGHT_SIDEBAR.value}",
        )
        # [theme.dark.sidebar] configs
        _populate_theme_msg(
            msg.new_session.custom_theme.dark.sidebar,
            f"theme.{config.CustomThemeCategories.DARK_SIDEBAR.value}",
        )

        # Immutable session data. We send this every time a new session is
        # started, to avoid having to track whether the client has already
        # received it. It does not change from run to run; it's up to the
        # to perform one-time initialization only once.
        imsg = msg.new_session.initialize

        _populate_user_info_msg(imsg.user_info)

        imsg.environment_info.streamlit_version = STREAMLIT_VERSION_STRING
        imsg.environment_info.python_version = ".".join(map(str, sys.version_info))
        imsg.environment_info.server_os = env_util.SYSTEM
        imsg.environment_info.has_display = (
            "DISPLAY" in os.environ or "WAYLAND_DISPLAY" in os.environ
        )

        imsg.session_status.run_on_save = self._run_on_save
        imsg.session_status.script_is_running = (
            self._state == AppSessionState.APP_IS_RUNNING
        )

        imsg.is_hello = self._script_data.is_hello
        imsg.session_id = self.id

        # Recommend installing the bundled agent skills when running locally
        # with an AI agent present, no skills installed yet, and the browser on a
        # direct-loopback connection, so the frontend can surface a one-click
        # "install skills" nudge. ``suppressed_reason`` records (for telemetry)
        # why an otherwise-eligible nudge was withheld.
        recommend, suppressed_reason = self._compute_skills_nudge_state()
        imsg.recommend_skills_install = recommend
        imsg.skills_nudge_suppressed_reason = suppressed_reason

        return msg

    def _compute_skills_nudge_state(self) -> tuple[bool, str]:
        """Compute the in-app skills-nudge state for the NewSession message.

        Returns ``(recommend, suppressed_reason)``:

        - ``recommend`` is ``True`` only when the nudge is eligible
          (``skills.nudge_suppression_reason`` returns ``""``) AND the browser is
          connected directly over loopback. The loopback requirement is an
          intentionally conservative eligibility rule: Docker/VM/reverse-proxy/SSH-tunnel
          setups are legitimate local dev but also where the app may be
          shared/deployed, so we don't surface an in-app CTA there.
        - ``suppressed_reason`` is why an otherwise-eligible nudge was withheld,
          else ``""`` — recorded purely so adoption telemetry can measure
          suppression instead of it being silent. Only the informative reasons are
          reported (see ``_REPORTED_NUDGE_SUPPRESSION_REASONS``); the high-volume
          uninteresting ones, above all ``headless`` (every deployed app), would
          swamp the metric.

        Recomputed on each NewSession rather than memoized: the heavy filesystem
        detection is cached in ``skills`` (and invalidated when skills are
        installed in-app), so a stale per-session value would otherwise keep
        recommending the nudge after a successful install. Guarded so this
        non-essential nudge can never break session creation.
        """
        try:
            # Never nudge in the bundled ``streamlit hello`` demo: its script
            # lives inside the Streamlit package, so a one-click install would
            # write skills into the install tree (e.g. site-packages), and a
            # call-to-action card is inappropriate on the demo app anyway.
            if self._script_data.is_hello:
                return False, ""

            from streamlit.runtime.backend_operation_handler import (
                connection_locality,
            )
            from streamlit.web import skills

            app_dir = os.path.dirname(self._script_data.main_script_path)
            reason = skills.nudge_suppression_reason(app_dir)
            if reason:
                return False, (
                    reason if reason in _REPORTED_NUDGE_SUPPRESSION_REASONS else ""
                )
            locality = connection_locality(self.id)
            if locality == "loopback":
                return True, ""
            # Eligible, but the browser is not on a direct-loopback connection:
            # withhold the nudge and record the topology for adoption telemetry.
            return False, f"non_loopback_{locality}"
        except Exception as ex:  # pragma: no cover - defensive
            _LOGGER.debug("Failed to compute skills nudge state", exc_info=ex)
            return False, ""

    def _create_script_finished_message(
        self,
        status: ForwardMsg.ScriptFinishedStatus.ValueType,
        run_descriptor: RunDescriptor | None = None,
    ) -> ForwardMsg:
        """Create a script_finished ForwardMsg, tagged with run_descriptor's run when given."""
        msg = ForwardMsg()
        if run_descriptor is not None:
            _set_run_identity(msg, run_descriptor)
        msg.script_finished = status
        return msg

    def _create_exception_message(self, e: BaseException) -> ForwardMsg:
        """Create and return an Exception ForwardMsg."""
        msg = ForwardMsg()
        # The apply_show_error_details flag applies the client.showErrorDetails
        # redaction. Without this flag, the session sends the internal message,
        # type, and stack trace of the error to the browser.
        try:
            exception_utils.marshall(
                msg.delta.new_element.exception, e, apply_show_error_details=True
            )
        except Exception:
            # Marshalling the error must not replace the original failure.
            _LOGGER.exception("Failed to marshall exception for the frontend")
        return msg

    def _handle_git_information_request(self) -> None:
        msg = ForwardMsg()

        try:
            from streamlit.git_util import GitRepo

            repo = GitRepo(self._script_data.main_script_path)

            repo_info = repo.get_repo_info()
            if repo_info is None:
                return

            repository_name, branch, module = repo_info

            repository_name = repository_name.removesuffix(".git")

            msg.git_info_changed.repository = repository_name
            msg.git_info_changed.branch = branch
            msg.git_info_changed.module = module

            msg.git_info_changed.untracked_files[:] = repo.untracked_files or []
            msg.git_info_changed.uncommitted_files[:] = repo.uncommitted_files or []

            if repo.is_head_detached:
                msg.git_info_changed.state = GitInfo.GitStates.HEAD_DETACHED
            elif repo.ahead_commits and len(repo.ahead_commits) > 0:
                msg.git_info_changed.state = GitInfo.GitStates.AHEAD_OF_REMOTE
            else:
                msg.git_info_changed.state = GitInfo.GitStates.DEFAULT

            _LOGGER.debug(
                "Git information found. Name: %s, Branch: %s, Module: %s",
                repository_name,
                branch,
                module,
            )
            self._enqueue_forward_msg(msg)
        except Exception as ex:
            # Users may never even install Git in the first place, so this
            # error requires no action. It can be useful for debugging.
            _LOGGER.debug("Obtaining Git information produced an error", exc_info=ex)

    def _handle_rerun_script_request(
        self, client_state: ClientState | None = None
    ) -> None:
        """Tell the ScriptRunner to re-run its script.

        Parameters
        ----------
        client_state : streamlit.proto.ClientState_pb2.ClientState | None
            The ClientState protobuf to run the script with, or None
            to use previous client state.

        """
        self.request_rerun(client_state)

    def _handle_stop_script_request(self) -> None:
        """Tell the ScriptRunner to stop running its script."""
        self.request_script_stop()

    def _handle_clear_cache_request(self) -> None:
        """Clear this app's cache.

        Because this cache is global, it will be cleared for all users.

        """
        caching.cache_data.clear()
        caching.cache_resource.clear()
        self._session_state.clear()

    def _handle_app_heartbeat_request(self) -> None:
        """Handle an incoming app heartbeat.

        The heartbeat indicates the frontend is active and keeps the
        websocket from going idle and disconnecting.

        We respond with a heartbeat_ack so the frontend can verify the
        connection is healthy and detect network issues.
        """
        msg = ForwardMsg()
        msg.heartbeat_ack = True
        self._enqueue_forward_msg(msg)

    def _handle_set_run_on_save_request(self, new_value: bool) -> None:
        """Change our run_on_save flag to the given value.

        The browser will be notified of the change.

        Parameters
        ----------
        new_value : bool
            New run_on_save value

        """
        self.set_run_on_save(new_value)
        self._enqueue_forward_msg(self._create_session_status_changed_message())

    def _handle_file_urls_request(self, file_urls_request: FileURLsRequest) -> None:
        """Handle a file_urls_request BackMsg sent by the client."""
        msg = ForwardMsg()
        msg.file_urls_response.response_id = file_urls_request.request_id

        upload_url_infos = self._uploaded_file_mgr.get_upload_urls(
            self.id, file_urls_request.file_names
        )

        for upload_url_info in upload_url_infos:
            msg.file_urls_response.file_urls.append(
                FileURLs(
                    file_id=upload_url_info.file_id,
                    upload_url=upload_url_info.upload_url,
                    delete_url=upload_url_info.delete_url,
                )
            )

        self._enqueue_forward_msg(msg)

    async def _handle_backend_operation_request(
        self, request: BackendOperationRequest
    ) -> None:
        """Handle a backend_operation_request BackMsg sent by the client.

        Dispatches the request to the appropriate handler and sends the
        response back to the frontend.
        """
        if request.session_id != self.id:
            _LOGGER.warning(
                "Rejecting backend operation request %s: session ID mismatch "
                "(request=%s, expected=%s)",
                request.request_id,
                request.session_id[:8] if request.session_id else "<none>",
                self.id[:8] if self.id else "<none>",
            )
            msg = ForwardMsg()
            msg.backend_operation_response.request_id = request.request_id
            msg.backend_operation_response.error_msg = (
                "Invalid session ID for backend operation request"
            )
            self._enqueue_forward_msg(msg)
            return

        response = await self._backend_operation_dispatcher.dispatch(request, self.id)
        msg = ForwardMsg()
        msg.backend_operation_response.CopyFrom(response)
        self._enqueue_forward_msg(msg)

    def _populate_app_pages(
        self, msg: NewSession, pages: dict[PageHash, PageInfo]
    ) -> None:
        for page_script_hash, page_info in pages.items():
            page_proto = msg.app_pages.add()

            page_proto.page_script_hash = page_script_hash
            page_proto.page_name = page_info["page_name"].replace("_", " ")
            page_proto.url_pathname = page_info["page_name"]
            page_proto.icon = page_info["icon"]


def _set_run_identity(msg: ForwardMsg, run_descriptor: RunDescriptor) -> None:
    """Tag a lifecycle message (new_session or script_finished) with its run."""
    msg.metadata.run.script_run_id = run_descriptor.script_run_id
    msg.metadata.run.fragment_ids.extend(run_descriptor.fragment_ids)


# Config.ToolbarMode.ValueType does not exist at runtime (only in the pyi stubs), so
# we need to use quotes.
# This field will be available at runtime as of protobuf 3.20.1, but
# we are using an older version.
# For details, see: https://github.com/protocolbuffers/protobuf/issues/8175
def _get_toolbar_mode() -> Config.ToolbarMode.ValueType:
    config_key = "client.toolbarMode"
    config_value = config.get_option(config_key)
    enum_value: Config.ToolbarMode.ValueType | None = getattr(
        Config.ToolbarMode, config_value.upper()
    )
    if enum_value is None:
        allowed_values = ", ".join(k.lower() for k in Config.ToolbarMode.keys())  # noqa: SIM118
        raise ValueError(
            f"Config {config_key!r} expects to have one of "
            f"the following values: {allowed_values}. "
            f"Current value: {config_value}"
        )
    return enum_value


def _get_show_error_links() -> Config.ShowErrorLinks.ValueType:
    config_key = "client.showErrorLinks"
    config_value = config.get_option(config_key)

    # Handle boolean values (from st.set_option or programmatic setting)
    if config_value is True:
        return Config.ShowErrorLinks.SHOW_ERROR_LINKS_TRUE
    if config_value is False:
        return Config.ShowErrorLinks.SHOW_ERROR_LINKS_FALSE

    # Handle string values (from config.toml or command-line)
    allowed_values = ["auto", "true", "false"]
    value_to_enum = {
        "auto": Config.ShowErrorLinks.SHOW_ERROR_LINKS_AUTO,
        "true": Config.ShowErrorLinks.SHOW_ERROR_LINKS_TRUE,
        "false": Config.ShowErrorLinks.SHOW_ERROR_LINKS_FALSE,
    }
    if config_value not in allowed_values:
        raise ValueError(
            f"Config {config_key!r} expects to have one of "
            f"the following values: {', '.join(allowed_values)}. "
            f"Current value: {config_value}"
        )
    return value_to_enum[config_value]


def _populate_config_msg(msg: Config, *, is_callable_entrypoint: bool = False) -> None:
    msg.gather_usage_stats = config.get_option("browser.gatherUsageStats")
    msg.max_cached_message_age = config.get_option("global.maxCachedMessageAge")
    # Callable sessions don't watch source files, so hide the Auto rerun toggle.
    msg.allow_run_on_save = (
        False if is_callable_entrypoint else config.get_option("server.allowRunOnSave")
    )
    msg.hide_top_bar = config.get_option("ui.hideTopBar")
    if config.get_option("client.showSidebarNavigation") is False:
        msg.hide_sidebar_nav = True
    msg.toolbar_mode = _get_toolbar_mode()
    msg.show_error_links = _get_show_error_links()
    msg.disable_data_export = config.get_option("client.disableDataExport")


def _parse_and_populate_chart_colors(
    theme_opts: dict[str, Any],
    config_key: str,
    msg_field: RepeatedScalarFieldContainer[str],
    required_length: int | None = None,
) -> None:
    """Parse and populate chart colors from theme config to protobuf message field.

    Parameters
    ----------
    theme_opts
        Dictionary of theme options from config.get_options_for_section.
    config_key
        The key in theme_opts to look for (e.g., "chartCategoricalColors").
    msg_field
        The protobuf repeated string field to append colors to.
    required_length
        If provided, log an error if the colors array doesn't have this exact length.
    """
    colors = theme_opts.get(config_key)

    # If colors was configured via config.toml, it's already a list of strings.
    # However, if it was provided via env variable or via CLI arg,
    # it's a JSON string that needs to be parsed.
    if isinstance(colors, str):
        try:
            colors = json.loads(colors)
        except json.JSONDecodeError as e:
            _LOGGER.warning(
                "Failed to parse the theme.%s config option: %s.",
                config_key,
                colors,
                exc_info=e,
            )
            colors = None

    if colors is not None:
        # Check required length if specified
        if required_length is not None and len(colors) != required_length:
            _LOGGER.error(
                "Config theme.%s should have %s color values, "
                "but got %s. Defaulting to Streamlit's default colors.",
                config_key,
                required_length,
                len(colors),
            )
            return  # Don't populate invalid data; let frontend use defaults
        for color in colors:
            try:
                msg_field.append(color)
            except Exception as e:
                _LOGGER.warning(
                    "Failed to parse the theme.%s config option: %s.",
                    config_key,
                    color,
                    exc_info=e,
                )


def _populate_theme_msg(msg: CustomThemeConfig, section: str = "theme") -> None:
    theme_opts = config.get_options_for_section(section)
    if all(val is None for val in theme_opts.values()):
        return

    for option_name, option_val in theme_opts.items():
        # We need to ignore some config options here that need special handling
        # and cannot directly be set on the protobuf.
        if (
            option_name
            in {
                "base",
                "font",
                "fontFaces",
                "codeFont",
                "headingFont",
                "headingFontSizes",
                "headingFontWeights",
                "chartCategoricalColors",
                "chartSequentialColors",
                "chartDivergingColors",
            }
            or option_val is None
        ):
            continue

        # Protobuf string fields reject non-string values, so an unquoted TOML
        # number (e.g. `paddingTop = 0`) would raise TypeError and break
        # session startup.
        if option_name in {"paddingTop", "paddingBottom"} and not isinstance(
            option_val, str
        ):
            _LOGGER.warning(
                'Theme option %s.%s must be a quoted string (for example "0" or '
                '"1rem"), got %r. Ignoring.',
                section,
                option_name,
                option_val,
            )
            continue

        setattr(msg, to_snake_case(option_name), option_val)

    # NOTE: If unset, base will default to the protobuf enum zero value,
    # which is BaseTheme.LIGHT. This is why we don't handle the case
    # explicitly and also only log a warning when receiving invalid base options.
    base_map = {
        "light": msg.BaseTheme.LIGHT,
        "dark": msg.BaseTheme.DARK,
    }
    base = theme_opts.get("base", None)
    if base is not None:
        if base not in base_map:
            _LOGGER.warning(
                '"%s" is an invalid value for theme.base. Allowed values include %s. '
                'Setting theme.base to "light".',
                base,
                list(base_map.keys()),
            )
        else:
            msg.base = base_map[base]

    # Handle font, codeFont, and headingFont config options and if they are
    # specified with a source URL
    msg = parse_fonts_with_source(
        msg,
        theme_opts.get("font", None),
        theme_opts.get("codeFont", None),
        theme_opts.get("headingFont", None),
        section,
    )

    font_faces = theme_opts.get("fontFaces", None)
    # If fontFaces was configured via config.toml, it's already a parsed list of
    # dictionaries. However, if it was provided via env variable or via CLI arg,
    # it's a json string that still needs to be parsed.
    if isinstance(font_faces, str):
        try:
            font_faces = json.loads(font_faces)
        except Exception as e:
            _LOGGER.warning(
                "Failed to parse the theme.fontFaces config option with json.loads: %s.",
                font_faces,
                exc_info=e,
            )
            font_faces = None

    if font_faces is not None:
        for font_face in font_faces:
            try:
                if isinstance(font_face, dict):
                    # Backwards compatibility: accept legacy "weight" or numeric "weight_range".
                    if "weight" in font_face:
                        if "weight_range" not in font_face:
                            font_face["weight_range"] = font_face["weight"]
                        del font_face["weight"]
                    if "weight_range" in font_face and not isinstance(
                        font_face["weight_range"], str
                    ):
                        font_face["weight_range"] = str(font_face["weight_range"])
                msg.font_faces.append(ParseDict(font_face, FontFace()))
            except Exception as e:
                _LOGGER.warning(
                    "Failed to parse the theme.fontFaces config option: %s.",
                    font_face,
                    exc_info=e,
                )

    heading_font_sizes = theme_opts.get("headingFontSizes", None)
    # headingFontSizes is either an single string value (set for all headings) or
    # a list of strings (set specific headings). However, if it was provided via env variable or via CLI arg,
    # it's a json string that needs to be parsed.

    if isinstance(heading_font_sizes, str):
        heading_font_sizes = heading_font_sizes.strip().lower()
        if heading_font_sizes.endswith(("px", "rem")):
            # Handle the case where headingFontSizes is a single string value to be applied to all headings
            heading_font_sizes = [heading_font_sizes] * 6
        else:
            # Handle the case where headingFontSizes is a json string (coming from CLI or env variable)
            try:
                heading_font_sizes = json.loads(heading_font_sizes)
            except Exception as e:
                _LOGGER.warning(
                    "Failed to parse the theme.headingFontSizes config option with json.loads: %s.",
                    heading_font_sizes,
                    exc_info=e,
                )
                heading_font_sizes = None

    if heading_font_sizes is not None:
        # Check that the list has between 1 and 6 values
        if not heading_font_sizes or len(heading_font_sizes) > 6:
            raise ValueError(
                f"Config theme.headingFontSizes should have 1-6 values corresponding to h1-h6, "
                f"but got {len(heading_font_sizes)}"
            )
        for size in heading_font_sizes:
            try:
                msg.heading_font_sizes.append(size)
            except Exception as e:
                _LOGGER.warning(
                    "Failed to parse the theme.headingFontSizes config option: %s.",
                    size,
                    exc_info=e,
                )

    heading_font_weights = theme_opts.get("headingFontWeights", None)
    # headingFontWeights is either an integer (set for all headings) or
    # a list of integers (set specific headings). However, if it was provided via env variable or via CLI arg,
    # it's a json string that needs to be parsed.
    if isinstance(heading_font_weights, str):
        try:
            heading_font_weights = json.loads(heading_font_weights)
        except Exception as e:
            _LOGGER.warning(
                "Failed to parse the theme.headingFontWeights config option with json.loads: %s.",
                heading_font_weights,
                exc_info=e,
            )
            heading_font_weights = None

    if isinstance(heading_font_weights, int):
        # Set all heading font weights to the same value
        for _ in range(1, 7):
            msg.heading_font_weights.append(heading_font_weights)
    elif isinstance(heading_font_weights, list):
        # Check that the list has between 1 and 6 values
        if not heading_font_weights or len(heading_font_weights) > 6:
            raise ValueError(
                f"Config theme.headingFontWeights should have 1-6 values corresponding to h1-h6, "
                f"but got {len(heading_font_weights)}"
            )
        # Ensure we have exactly 6 heading font weights (h1-h6), padding with 600 as default
        heading_weights = heading_font_weights[:6] + [600] * (
            6 - len(heading_font_weights)
        )

        for weight in heading_weights:
            try:
                msg.heading_font_weights.append(weight)
            except Exception as e:
                _LOGGER.warning(
                    "Failed to parse the theme.headingFontWeights config option: %s.",
                    weight,
                    exc_info=e,
                )

    # Handle chart color configurations
    _parse_and_populate_chart_colors(
        theme_opts, "chartCategoricalColors", msg.chart_categorical_colors
    )
    _parse_and_populate_chart_colors(
        theme_opts,
        "chartSequentialColors",
        msg.chart_sequential_colors,
        required_length=10,
    )
    _parse_and_populate_chart_colors(
        theme_opts,
        "chartDivergingColors",
        msg.chart_diverging_colors,
        required_length=10,
    )


def _populate_user_info_msg(msg: UserInfo) -> None:
    inst = Installation.instance()
    msg.installation_id = inst.installation_id
    msg.installation_id_v3 = inst.installation_id_v3
    msg.installation_id_v4 = inst.installation_id_v4
