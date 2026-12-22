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

import contextlib
import contextvars
import dataclasses
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    TypeAlias,
    TypedDict,
)

from typing_extensions import Unpack

from streamlit import config
from streamlit.errors import (
    NoSessionContext,
    StreamlitAPIException,
)
from streamlit.logger import get_logger
from streamlit.runtime.forward_msg_cache import (
    create_reference_msg,
    populate_hash_if_needed,
)
from streamlit.runtime.parallel_coordinator import ParallelFragmentCoordinator
from streamlit.runtime.scriptrunner_utils.script_run_context_attr import (
    SCRIPT_RUN_CONTEXT_ATTR_NAME,
)
from streamlit.runtime.scriptrunner_utils.shared_run_state import SharedRunState

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from streamlit.cursor import RunningCursor
    from streamlit.proto.ClientState_pb2 import ContextInfo
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
    from streamlit.runtime.fragment import FragmentStorage
    from streamlit.runtime.pages_manager import PagesManager
    from streamlit.runtime.scriptrunner_utils.script_requests import ScriptRequests
    from streamlit.runtime.state import SafeSessionState
    from streamlit.runtime.uploaded_file_manager import UploadedFileManager

OnScriptErrorHandler: TypeAlias = Callable[[Exception], bool | None]

_LOGGER: Final = get_logger(__name__)

UserInfoType: TypeAlias = dict[str, str | bool | dict[str, str] | None]


class RunLocation(Enum):
    """Which phase of Streamlit execution is active on this thread.

    - ``MAIN_SCRIPT`` — the top-level app script body.
    - ``FRAGMENT`` — a ``@st.fragment`` body.
    - ``CALLBACK`` — a widget callback (``on_change``, ``on_click``, etc.).
    """

    MAIN_SCRIPT = "main_script"
    FRAGMENT = "fragment"
    CALLBACK = "callback"


# If true, it indicates that we are in a cached function that disallows the usage of
# widgets. Using contextvars to be thread-safe.
in_cached_function: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "in_cached_function", default=False
)

# True while execution_control enqueues its internal st.empty() yield point,
# so the fragment-callback element warning ignores that write.
_fragment_callback_warning_suppressed: contextvars.ContextVar[bool] = (
    contextvars.ContextVar("fragment_callback_warning_suppressed", default=False)
)


@dataclass(frozen=True)
class FragmentThreadState:
    """Per-thread state for a fragment execution.

    Frozen so that all mutations must go through ThreadState.update() or
    ThreadState.scoped(), which rebind the ContextVar and guarantee context
    isolation when using copy_context().
    """

    fragment_id: str | None = None
    delta_path: tuple[int, ...] | None = None
    run_location: RunLocation = RunLocation.MAIN_SCRIPT
    active_script_hash: str = ""
    # Set on parallel-fragment workers so wrapped_fragment() skips creating a
    # second st.container(); the main thread already pre-allocated one before
    # dispatching the worker.  Cleared after first use.
    pre_allocated_container_fragment_id: str | None = None
    # True while executing inside a parallel fragment worker thread; used by
    # _check_not_parallel_worker() to gate APIs that are unsafe during
    # concurrent execution (e.g. st.dialog, st.switch_page).
    is_parallel_worker: bool = False
    # True while a tracked st.* command runs in this context, so nested
    # commands aren't recorded.
    command_tracking_deactivated: bool = False
    # True while a command listed in the page profile runs in this context, so
    # cached calls inside it aren't added to the run's cache totals. A command past
    # the listing limits deactivates tracking but leaves this False.
    in_listed_command: bool = False
    # True inside a `with st.skeleton()` block, so spinners there don't add a
    # second loading indicator.
    in_skeleton_slot: bool = False

    @property
    def in_fragment_callback(self) -> bool:
        """True while a callback for a widget defined inside a fragment is running."""
        return (
            self.run_location is RunLocation.CALLBACK and self.fragment_id is not None
        )


class _FragmentThreadStateFields(TypedDict, total=False):
    """Keyword-arg shape for ``ThreadState.{initialize, update, scoped}``.

    Mirrors ``FragmentThreadState``'s fields. Using ``TypedDict + Unpack``
    catches typos (e.g., ``fragmentid=`` vs ``fragment_id=``) and wrong
    value types at type-check time rather than as a runtime ``TypeError``.
    """

    fragment_id: str | None
    delta_path: tuple[int, ...] | None
    run_location: RunLocation
    active_script_hash: str
    pre_allocated_container_fragment_id: str | None
    is_parallel_worker: bool
    command_tracking_deactivated: bool
    in_listed_command: bool
    in_skeleton_slot: bool


_thread_state: contextvars.ContextVar[FragmentThreadState] = contextvars.ContextVar(
    "fragment_thread_state",
)


class ThreadState:
    """Encapsulates all access to the per-thread FragmentThreadState ContextVar.

    The ContextVar ``_thread_state`` is module-private. External code interacts
    exclusively through this class. The frozen dataclass ensures callers cannot
    bypass the API — in-place mutation raises ``FrozenInstanceError``.
    """

    @staticmethod
    def initialize(**kwargs: Unpack[_FragmentThreadStateFields]) -> None:
        """Create a fresh FragmentThreadState and bind it in the current context.

        Called from ``reset()`` at the start of every script run, and from
        parallel fragment worker setup to seed the worker's copied context
        with the parent's snapshot.
        """
        _thread_state.set(FragmentThreadState(**kwargs))

    @staticmethod
    def get() -> FragmentThreadState:
        """Read the current context's FragmentThreadState.

        Returns a frozen object — callers can read fields but cannot mutate
        them. Raises ``RuntimeError`` if called before ``initialize()``.
        """
        try:
            return _thread_state.get()
        except LookupError:
            raise RuntimeError(
                "FragmentThreadState not initialized — "
                "ScriptRunContext.reset() or add_script_run_ctx() must be "
                "called on this thread first."
            ) from None

    @staticmethod
    def update(**kwargs: Unpack[_FragmentThreadStateFields]) -> None:
        """Update one or more fields on the current context's state.

        Creates a new frozen dataclass via ``dataclasses.replace()`` and
        rebinds the ContextVar, ensuring context isolation.
        """
        _thread_state.set(dataclasses.replace(ThreadState.get(), **kwargs))

    @staticmethod
    @contextlib.contextmanager
    def scoped(
        **overrides: Unpack[_FragmentThreadStateFields],
    ) -> Generator[None, None, None]:
        """Temporarily override fields, automatically restore on exit.

        Uses ``ContextVar.reset(token)`` to atomically restore the entire
        previous state. Used for nesting within a single thread (e.g. nested
        fragments) where ``copy_context()`` is not involved.
        """
        token = _thread_state.set(dataclasses.replace(ThreadState.get(), **overrides))
        try:
            yield
        finally:
            _thread_state.reset(token)


def is_in_skeleton_slot() -> bool:
    """Whether the current code runs inside a `with st.skeleton()` block."""
    try:
        return ThreadState.get().in_skeleton_slot
    except RuntimeError:  # A thread that isn't attached to a script run.
        return False


def is_fragment_callback_warning_suppressed() -> bool:
    """Whether the fragment-callback element warning is suppressed for this write."""
    return _fragment_callback_warning_suppressed.get()


@contextlib.contextmanager
def suppress_fragment_callback_warning() -> Generator[None, None, None]:
    """Suppress the fragment-callback element warning within this block."""
    token = _fragment_callback_warning_suppressed.set(True)
    try:
        yield
    finally:
        _fragment_callback_warning_suppressed.reset(token)


@dataclass
class ScriptRunContext:
    """A context object that contains data for a "script run" - that is,
    data that's scoped to a single ScriptRunner execution (and therefore also
    scoped to a single connected "session").

    ScriptRunContext is used internally by virtually every `st.foo()` function.
    It is accessed only from the script thread that's created by ScriptRunner,
    or from app-created helper threads that have been "attached" to the
    ScriptRunContext via `add_script_run_ctx`.

    Streamlit code typically retrieves the active ScriptRunContext via the
    `get_script_run_ctx` function.

    Note: ``__post_init__`` adds a non-field ``_main_thread_ident`` used
    by ``reset()``'s thread guard.
    """

    session_id: str
    _enqueue: Callable[[ForwardMsg], None]
    query_string: str
    session_state: SafeSessionState
    uploaded_file_mgr: UploadedFileManager
    main_script_path: str
    user_info: UserInfoType
    fragment_storage: FragmentStorage
    pages_manager: PagesManager
    on_script_error: OnScriptErrorHandler | None = None

    # Hashes of messages that are cached in the client browser:
    cached_message_hashes: frozenset[str] = field(default_factory=frozenset)
    context_info: ContextInfo | None = None
    gather_usage_stats: bool = False
    _has_script_started: bool = False
    shared: SharedRunState = field(default_factory=SharedRunState)
    cursors: dict[int, RunningCursor] = field(default_factory=dict)
    script_requests: ScriptRequests | None = None
    fragment_ids_this_run: list[str] | None = None
    # True when this rerun was triggered by browser back/forward (popstate).
    is_history_navigation: bool = False
    # we allow only one dialog to be open at the same time
    has_dialog_opened: bool = False
    parallel_coordinator: ParallelFragmentCoordinator | None = None
    # Raises StopException or RerunException when this run should end. Read by
    # contended cache waits via get_run_yield_check().
    yield_check: Callable[[], None] = lambda: None

    def __post_init__(self) -> None:
        # Capture the main script thread's identity so reset() can refuse to
        # run from worker threads.
        self._main_thread_ident = threading.get_ident()

    @property
    def page_script_hash(self) -> str:
        return self.pages_manager.current_page_script_hash

    @property
    def main_script_parent(self) -> Path:
        return self.pages_manager.main_script_parent

    @contextlib.contextmanager
    def run_with_active_hash(self, page_hash: str) -> Generator[None, None, None]:
        with ThreadState.scoped(active_script_hash=page_hash):
            yield

    def set_mpa_v2_page(self, page_script_hash: str) -> None:
        ThreadState.update(active_script_hash=self.pages_manager.main_script_hash)
        self.pages_manager.set_current_page_script_hash(page_script_hash)

    def reset(
        self,
        query_string: str = "",
        page_script_hash: str = "",
        fragment_ids_this_run: list[str] | None = None,
        cached_message_hashes: frozenset[str] | None = None,
        context_info: ContextInfo | None = None,
        is_history_navigation: bool = False,
        # Called by fragment workers and contended cache waits to cease execution.
        yield_check: Callable[[], None] = lambda: None,
    ) -> None:
        if threading.get_ident() != self._main_thread_ident:
            raise RuntimeError(
                "ScriptRunContext.reset() must only be called from the main "
                "script thread"
            )
        # Check if this is a same-page rerun BEFORE updating page_script_hash
        is_same_page = self.page_script_hash == page_script_hash

        self.cursors = {}
        self.shared.reset()
        self.query_string = query_string
        self.context_info = context_info
        self.pages_manager.set_current_page_script_hash(page_script_hash)
        ThreadState.initialize(
            active_script_hash=self.pages_manager.main_script_hash,
        )
        self.yield_check = yield_check
        self.parallel_coordinator = ParallelFragmentCoordinator(
            yield_check=yield_check,
            max_workers=config.get_option("runner.parallelMaxWorkers"),
        )
        self._has_script_started = False
        self.fragment_ids_this_run = fragment_ids_this_run
        self.is_history_navigation = is_history_navigation
        self.has_dialog_opened = False
        self.cached_message_hashes = frozenset(cached_message_hashes or ())

        in_cached_function.set(False)

        with self.session_state.query_params() as qp:
            # For same-page reruns (widget interactions), populate _query_params from URL
            # and set initial params for widget seeding.
            # For page transitions, both populate_from_query_string() AND
            # set_initial_query_params_from_current() are called in script_runner.py
            # BEFORE reset() to ensure filtering is applied to both _query_params
            # AND _initial_query_params, preventing stale params from previous pages
            # from seeding widgets on the new page.
            if is_same_page:
                qp.set_initial_query_params(query_string)
                qp.populate_from_query_string(query_string)

    @property
    def has_script_started(self) -> bool:
        """Whether this run reached its script body.

        False when a widget callback queued an ``st.rerun()`` that preempted the run
        before its body. ``SessionState.on_script_finished`` then skips stale-widget
        cleanup, which assumes the body re-registered its widgets.
        """
        return self._has_script_started

    def on_script_start(self) -> None:
        self._has_script_started = True

    def enqueue(self, msg: ForwardMsg) -> None:
        """Enqueue a ForwardMsg for this context's session."""
        msg.metadata.active_script_hash = ThreadState.get().active_script_hash

        # We populate the hash and cacheable field for all messages.
        # Besides the forward message cache, the hash might also be used
        # for other aspects within the frontend.
        populate_hash_if_needed(msg)
        msg_to_send = msg
        if (
            msg.metadata.cacheable
            and msg.hash
            and msg.hash in self.cached_message_hashes
        ):
            _LOGGER.debug("Sending cached message ref (hash=%s)", msg.hash)
            msg_to_send = create_reference_msg(msg)

        # Pass the message up to our associated ScriptRunner.
        self._enqueue(msg_to_send)


# Thread-attached storage used by add_script_run_ctx:
# - Fields slot: parent FragmentThreadState snapshot, applied at run() time.
# - Install slot: sentinel that prevents thread.run from being wrapped
#   more than once across repeated add_script_run_ctx() calls.
_FRAGMENT_THREAD_STATE_FIELDS_ATTR: Final = "_streamlit_fragment_thread_state_fields"
_FRAGMENT_THREAD_STATE_WRAP_INSTALLED_ATTR: Final = (
    "_streamlit_fragment_thread_state_wrap_installed"
)


def add_script_run_ctx(
    thread: threading.Thread | None = None, ctx: ScriptRunContext | None = None
) -> threading.Thread:
    """Attach the current ScriptRunContext to a thread and propagate the
    parent's FragmentThreadState snapshot.

    Normal usage: call from the parent thread, before the child starts.
    Repeat attaches on the same not-yet-started thread are last-wins for
    both ``ctx`` and the FragmentThreadState snapshot.

    ``command_tracking_deactivated`` and ``in_listed_command`` always start as
    ``False`` on the child, because the child runs its own command stack. The
    child receives a one-time copy of the parent's state, so inheriting
    ``True`` would suppress telemetry for every command on the child. Self-attach
    on a thread that already has ``ThreadState`` (a copied context) also starts
    tracking on, for the same reason.

    Self-attach fallback: when called from inside the thread it is
    attaching to (current thread, or ``thread`` omitted with explicit
    ``ctx``), ``ThreadState`` is seeded directly from ``ctx``. The
    parent's ContextVar is not visible from another thread, so:

    - ``fragment_id`` and ``delta_path`` are NOT propagated; worker
      writes won't be stamped with the parent's ``fragment_id``.
    - ``active_script_hash`` is seeded from
      ``ctx.pages_manager.main_script_hash``. MPA v1 page bodies will
      therefore see the main hash, not the page hash; migrate to MPA v2
      / ``st.navigation`` if that matters. Locked in by
      ``test_add_script_run_ctx_self_attach_uses_main_script_hash_not_page_hash``.

    Parameters
    ----------
    thread : threading.Thread or None
        Thread to attach to. Defaults to the current thread.
    ctx : ScriptRunContext or None
        Context to attach. Defaults to the caller's current
        ScriptRunContext.

    Returns
    -------
    threading.Thread
        The same thread that was passed in, for chaining.

    """
    if thread is None:
        thread = threading.current_thread()
    if ctx is None:
        ctx = get_script_run_ctx()
    if ctx is not None:
        setattr(thread, SCRIPT_RUN_CONTEXT_ATTR_NAME, ctx)

    # ContextVars don't cross thread boundaries, so capture the parent's
    # FragmentThreadState and initialize it when the child thread starts.
    try:
        parent_ts = ThreadState.get()
    except RuntimeError:
        parent_ts = None

    if parent_ts is not None:
        # Store the parent snapshot on the thread; the run() wrapper below
        # reads it at start time. Repeat add_script_run_ctx() calls refresh
        # the snapshot — last attach wins, matching the ctx attachment above.
        fields = dataclasses.asdict(parent_ts)
        # The child runs its own command stack; see the docstring.
        fields["command_tracking_deactivated"] = False
        fields["in_listed_command"] = False
        setattr(
            thread,
            _FRAGMENT_THREAD_STATE_FIELDS_ATTR,
            fields,
        )
        # Skip the wrap if the target is already running: run() has
        # already been called, and setting the sentinel here would
        # pollute the main thread across tests.
        if thread is not threading.current_thread() and not getattr(
            thread, _FRAGMENT_THREAD_STATE_WRAP_INSTALLED_ATTR, False
        ):
            original_run = thread.run

            # Accept but ignore extra args: ``original_run`` is already bound and
            # takes none. Some thread wrappers (e.g. Sentry's ThreadingIntegration)
            # re-invoke our replacement ``run`` with the thread as a positional
            # arg; forwarding it would raise "run() takes 1 positional argument
            # but 2 were given" (GitHub issues #15374, #16139).
            def _run_with_thread_state(*_args: object, **_kwargs: object) -> None:
                fields = getattr(thread, _FRAGMENT_THREAD_STATE_FIELDS_ATTR, None)
                if fields is not None:
                    ThreadState.initialize(**fields)
                original_run()

            thread.run = _run_with_thread_state  # type: ignore[method-assign]  # ty: ignore[invalid-assignment]
            setattr(thread, _FRAGMENT_THREAD_STATE_WRAP_INSTALLED_ATTR, True)
        elif thread is threading.current_thread():
            ThreadState.update(
                command_tracking_deactivated=False, in_listed_command=False
            )
    elif ctx is not None and thread is threading.current_thread():
        # Caller is attaching ctx from inside the currently-running
        # thread, so the thread.run wrap above is moot. Seed ThreadState
        # directly from ctx so subsequent ThreadState.get() /
        # enqueue_message() calls don't crash. See the add_script_run_ctx
        # docstring for the self-attach behaviour contract.
        #
        # Two callers exercise this branch:
        #   1. ScriptRunner._run_script_thread, before ctx.reset() reseeds.
        #   2. User code calling add_script_run_ctx(ctx=saved_ctx) from
        #      inside a worker thread (documented against, but a real
        #      pattern).
        ThreadState.initialize(
            active_script_hash=ctx.pages_manager.main_script_hash,
        )

    return thread


def get_script_run_ctx(suppress_warning: bool = False) -> ScriptRunContext | None:
    """
    Parameters
    ----------
    suppress_warning : bool
        If True, don't log a warning if there's no ScriptRunContext.

    Returns
    -------
    ScriptRunContext | None
        The current thread's ScriptRunContext, or None if it doesn't have one.

    """
    thread = threading.current_thread()
    ctx: ScriptRunContext | None = getattr(thread, SCRIPT_RUN_CONTEXT_ATTR_NAME, None)
    if ctx is None and not suppress_warning:
        # Only warn about a missing ScriptRunContext if suppress_warning is False, and
        # we were started via `streamlit run`. Otherwise, the user is likely running a
        # script "bare", and doesn't need to be warned about streamlit
        # bits that are irrelevant when not connected to a session.
        _LOGGER.warning(
            "Thread '%s': missing ScriptRunContext! This warning can be ignored when "
            "running in bare mode.",
            thread.name,
        )

    return ctx


@dataclass(frozen=True)
class SessionIdentity:
    """A snapshot of a session's identity for work that runs off the script thread.

    Prefetches and session-scoped background refreshes run on pool threads that
    have no ``ScriptRunContext``. They carry this snapshot instead, which lets the
    readers behind session-scoped caches, caller's-rights connections, ``st.user``,
    and ``st.context`` resolve the requesting session. It holds nothing that can
    draw or change the session.
    """

    session_id: str
    user_info: Mapping[str, str | bool | dict[str, str] | None]
    context_info: ContextInfo | None
    # The URL st.context.url returns. Computed on the script thread because it
    # needs the session's pages manager.
    url: str | None

    @classmethod
    def from_ctx(cls, ctx: ScriptRunContext) -> SessionIdentity:
        """Snapshot the identity of the session that owns ``ctx``."""
        from streamlit.runtime.context_util import (
            maybe_add_page_path,
            maybe_trim_page_path,
        )

        url: str | None = None
        if ctx.context_info is not None and ctx.context_info.HasField("url"):
            url = maybe_add_page_path(
                maybe_trim_page_path(ctx.context_info.url, ctx.pages_manager),
                ctx.pages_manager,
            )
        return cls(
            session_id=ctx.session_id,
            user_info=MappingProxyType(ctx.user_info.copy()),
            context_info=ctx.context_info,
            url=url,
        )


_background_identity: contextvars.ContextVar[SessionIdentity | None] = (
    contextvars.ContextVar("background_identity", default=None)
)


@contextlib.contextmanager
def background_identity(
    identity: SessionIdentity | None,
) -> Generator[None, None, None]:
    """Run the enclosed block with ``identity`` as the session's background identity.

    The identity is reset on exit, so a pool thread reused for other work starts
    without it.
    """
    token = _background_identity.set(identity)
    try:
        yield
    finally:
        _background_identity.reset(token)


def get_session_identity() -> ScriptRunContext | SessionIdentity | None:
    """Return the current session's context, or its background identity.

    The script run context wins when the thread has one. On a prefetch or
    background refresh thread, this returns the identity snapshot of the session
    that requested the work. Returns ``None`` when the thread has neither.
    """
    ctx = get_script_run_ctx(suppress_warning=True)
    return ctx if ctx is not None else _background_identity.get()


def reject_in_background_work(feature: str) -> None:
    """Raise if called from a prefetch or background refresh.

    These APIs need a live script run, which background work doesn't have.
    Without this check they would silently do nothing or read mock state.
    """
    if (
        _background_identity.get() is not None
        and get_script_run_ctx(suppress_warning=True) is None
    ):
        raise StreamlitAPIException(
            f"{feature} isn't available in a prefetch or background refresh. "
            "Read the value where you call the function and pass it as an argument.",
            error_id="unavailable-in-background-work",
        )


def _streamlit_context_vars() -> frozenset[contextvars.ContextVar[Any]]:
    """Return the context variables that describe where Streamlit code runs.

    These hold the container stack, fragment state, cached-call state, and the
    background identity. Every ``ContextVar`` defined under ``lib/streamlit`` must be
    listed here, or in the test's list of variables that are safe to copy.
    """
    from streamlit.delta_generator_singletons import context_dg_stack
    from streamlit.runtime.caching.cache_data_api import (
        CACHE_DATA_MESSAGE_REPLAY_CTX,
    )
    from streamlit.runtime.caching.cache_resource_api import (
        CACHE_RESOURCE_MESSAGE_REPLAY_CTX,
    )

    return frozenset(
        {
            in_cached_function,
            _fragment_callback_warning_suppressed,
            _thread_state,
            _background_identity,
            context_dg_stack._ensure_context_var(),
            *CACHE_DATA_MESSAGE_REPLAY_CTX.context_vars,
            *CACHE_RESOURCE_MESSAGE_REPLAY_CTX.context_vars,
        }
    )


def copy_caller_context() -> contextvars.Context:
    """Copy the calling thread's context variables, except Streamlit's own.

    Work queued from a script run, such as a prefetch, runs inside this copy, so
    settings an app or framework makes around the call reach it. Streamlit's own
    variables are left out and read as unset, as on a thread that never ran a
    script, so the work can't find a container to draw in or think it's inside a
    cached function or fragment.
    """
    caller = contextvars.copy_context()
    excluded = _streamlit_context_vars()
    context = contextvars.Context()

    def copy_vars() -> None:
        for var, value in caller.items():
            if var not in excluded:
                var.set(value)

    context.run(copy_vars)
    return context


def get_run_yield_check() -> Callable[[], None] | None:
    """Return this thread's stop/rerun callback, or None if it has no script run."""
    ctx = get_script_run_ctx(suppress_warning=True)
    return ctx.yield_check if ctx is not None else None


def record_arrow_bytes(num_bytes: int) -> None:
    """Add a serialized Arrow payload's size to the current run's page profile.

    Payloads serialized without a ``ScriptRunContext``, such as lazily loaded
    dataframe chunks after the first, aren't counted.
    """
    try:
        ctx = get_script_run_ctx(suppress_warning=True)
        if ctx is None or not ctx.gather_usage_stats:
            return
        ctx.shared.stats.current_thread_stats().arrow_bytes += num_bytes
    except Exception:
        # Telemetry must never break serializing the payload.
        _LOGGER.debug("Failed to record Arrow payload size", exc_info=True)


def enqueue_message(msg: ForwardMsg) -> None:
    """Enqueues a ForwardMsg proto to send to the app."""
    ctx = get_script_run_ctx()

    if ctx is None:
        raise NoSessionContext()

    ts = ThreadState.get()
    if ts.fragment_id and msg.WhichOneof("type") == "delta":
        msg.delta.fragment_id = ts.fragment_id

    ctx.enqueue(msg)
