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

import contextvars
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from streamlit.errors import NoSessionContext, StreamlitAPIException
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.proto.PageProfile_pb2 import Command
from streamlit.runtime.forward_msg_cache import populate_hash_if_needed
from streamlit.runtime.fragment import MemoryFragmentStorage
from streamlit.runtime.memory_uploaded_file_manager import MemoryUploadedFileManager
from streamlit.runtime.pages_manager import PagesManager
from streamlit.runtime.parallel_coordinator import ParallelFragmentCoordinator
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    SCRIPT_RUN_CONTEXT_ATTR_NAME,
    ScriptRunContext,
    SessionIdentity,
    ThreadState,
    add_script_run_ctx,
    background_identity,
    copy_caller_context,
    enqueue_message,
    get_run_yield_check,
    get_session_identity,
    in_cached_function,
    reject_in_background_work,
)
from streamlit.runtime.scriptrunner_utils.shared_run_state import SharedRunState
from streamlit.runtime.state import SafeSessionState, SessionState
from streamlit.testing.v1.util import patch_config_options
from tests.conftest import enable_mpa_v2_mode
from tests.streamlit.message_mocks import create_dataframe_msg

if TYPE_CHECKING:
    from collections.abc import Callable


def _make_command(name: str) -> Command:
    return Command(name=name)


def _create_script_run_context(
    fake_enqueue: Callable[[ForwardMsg], None],
    pages_manager: PagesManager | None = None,
    cached_message_hashes: frozenset[str] | None = None,
):
    return ScriptRunContext(
        session_id="TestSessionID",
        _enqueue=fake_enqueue,
        query_string="",
        session_state=SafeSessionState(SessionState(), lambda: None),
        uploaded_file_mgr=MemoryUploadedFileManager("/mock/upload"),
        main_script_path="",
        user_info={"email": "test@example.com"},
        fragment_storage=MemoryFragmentStorage(),
        pages_manager=pages_manager or PagesManager(""),
        cached_message_hashes=cached_message_hashes or frozenset(),
    )


class ScriptRunContextTest(unittest.TestCase):
    def setUp(self):
        try:
            # clear context variable as it otherwise would be carried over between tests
            delattr(threading.current_thread(), SCRIPT_RUN_CONTEXT_ATTR_NAME)
        except AttributeError:
            pass
        ThreadState.initialize()

    def test_allow_set_page_config_once(self):
        """st.set_page_config can be called once"""

        def fake_enqueue(msg):
            return None

        ctx = _create_script_run_context(fake_enqueue)

        msg = ForwardMsg()
        msg.page_config_changed.title = "foo"
        ctx.enqueue(msg)

    def test_allow_set_page_config_twice(self):
        """st.set_page_config can be called twice"""

        def fake_enqueue(msg):
            return None

        ctx = _create_script_run_context(fake_enqueue)

        msg = ForwardMsg()
        msg.page_config_changed.title = "foo"
        ctx.enqueue(msg)

        same_msg = ForwardMsg()
        same_msg.page_config_changed.title = "bar"
        ctx.enqueue(same_msg)

    def test_active_script_hash(self):
        """ensures active script hash is set correctly when enqueueing messages"""

        fake_path = "my/custom/script/path"
        pg_mgr = PagesManager(fake_path)

        def fake_enqueue(msg):
            return None

        ctx = _create_script_run_context(fake_enqueue, pages_manager=pg_mgr)
        ctx.reset(page_script_hash="main_script_hash")

        ctx.on_script_start()

        msg = ForwardMsg()
        msg.delta.new_element.markdown.body = "foo"

        ctx.enqueue(msg)
        assert msg.metadata.active_script_hash == ThreadState.get().active_script_hash

        ctx.set_mpa_v2_page("new_hash")

        with ctx.run_with_active_hash("new_hash"):
            new_msg = ForwardMsg()
            new_msg.delta.new_element.markdown.body = "bar"

            ctx.enqueue(new_msg)
            assert new_msg.metadata.active_script_hash == "new_hash"

    def test_enqueue_message_raise_if_ctx_is_none(self):
        msg = ForwardMsg()
        msg.delta.new_element.markdown.body = "foo"

        with pytest.raises(NoSessionContext):
            enqueue_message(msg)

    def test_enqueue_message(self):
        fake_enqueue_result: dict[str, ForwardMsg] = {}

        def fake_enqueue(msg: ForwardMsg):
            fake_enqueue_result["msg"] = msg

        ctx = _create_script_run_context(fake_enqueue)
        add_script_run_ctx(ctx=ctx)
        msg = ForwardMsg()
        msg.delta.new_element.markdown.body = "foo"
        enqueue_message(msg)
        assert fake_enqueue_result is not None
        assert (
            fake_enqueue_result["msg"].delta.new_element.markdown.body
            == msg.delta.new_element.markdown.body
        )

    def test_enqueue_message_sets_cacheable_flag(self):
        """Test that the metadata.cacheable flag is set correctly on outgoing ForwardMsgs."""
        fake_enqueue_result: dict[str, ForwardMsg] = {}

        def fake_enqueue(msg: ForwardMsg):
            fake_enqueue_result["msg"] = msg

        ctx = _create_script_run_context(fake_enqueue)
        add_script_run_ctx(ctx=ctx)

        with patch_config_options({"global.minCachedMessageSize": 0}):
            cacheable_msg = create_dataframe_msg([1, 2, 3])
            enqueue_message(cacheable_msg)
            assert fake_enqueue_result is not None
            assert fake_enqueue_result["msg"].metadata.cacheable

        with patch_config_options({"global.minCachedMessageSize": 1000}):
            cacheable_msg = create_dataframe_msg([4, 5, 6])
            enqueue_message(cacheable_msg)
            assert fake_enqueue_result is not None
            assert not fake_enqueue_result["msg"].metadata.cacheable

    def test_enqueue_reference_message_if_cached(self):
        """Test that a reference message is enqueued if the original message is cached."""
        fake_enqueue_result: dict[str, ForwardMsg] = {}

        def fake_enqueue(msg: ForwardMsg):
            fake_enqueue_result["msg"] = msg

        with patch_config_options({"global.minCachedMessageSize": 0}):
            cacheable_msg = create_dataframe_msg([1, 2, 3])
            populate_hash_if_needed(cacheable_msg)
            assert bool(cacheable_msg.hash)
            ctx = _create_script_run_context(
                fake_enqueue, cached_message_hashes=frozenset({cacheable_msg.hash})
            )
            add_script_run_ctx(ctx=ctx)
            enqueue_message(cacheable_msg)
            assert fake_enqueue_result is not None
            assert fake_enqueue_result["msg"].WhichOneof("type") == "ref_hash"

    def test_enqueue_message_with_fragment_id(self):
        fake_enqueue_result = {}

        def fake_enqueue(msg: ForwardMsg):
            fake_enqueue_result["msg"] = msg

        ThreadState.update(fragment_id="my_fragment_id")
        ctx = _create_script_run_context(fake_enqueue)
        add_script_run_ctx(ctx=ctx)
        msg = ForwardMsg()
        msg.delta.new_element.markdown.body = "foo"
        enqueue_message(msg)
        assert fake_enqueue_result is not None
        assert (
            fake_enqueue_result["msg"].delta.new_element.markdown.body
            == msg.delta.new_element.markdown.body
        )
        assert fake_enqueue_result["msg"].delta.fragment_id == "my_fragment_id"

    def test_run_with_active_hash(self):
        """Ensure the active script is set correctly"""
        pages_manager = PagesManager("")
        ctx = _create_script_run_context(
            lambda _msg: None,
            pages_manager=pages_manager,
        )

        ctx.reset(page_script_hash=pages_manager.main_script_hash)
        assert ThreadState.get().active_script_hash == pages_manager.main_script_hash

        enable_mpa_v2_mode(pages_manager)
        ctx.set_mpa_v2_page("new_hash")
        assert ThreadState.get().active_script_hash == pages_manager.main_script_hash

        with ctx.run_with_active_hash("new_hash"):
            assert ThreadState.get().active_script_hash == "new_hash"

        assert ThreadState.get().active_script_hash == pages_manager.main_script_hash

    def test_add_script_run_ctx_self_attach_seeds_thread_state(self):
        """Worker thread self-attach: ``add_script_run_ctx(ctx=...)`` from
        inside a worker thread (with no prior ThreadState bound) should seed
        ThreadState from ``ctx`` so subsequent ``ThreadState.get()`` calls
        don't crash. ``fragment_id`` / ``delta_path`` are not recoverable in
        this mode and must remain at their defaults.
        """
        pages_manager = PagesManager("/main/script/path")
        enable_mpa_v2_mode(pages_manager)  # populate main_script_hash
        ctx = _create_script_run_context(lambda _msg: None, pages_manager=pages_manager)

        result: dict[str, object] = {}

        def worker() -> None:
            try:
                add_script_run_ctx(ctx=ctx)
                ts = ThreadState.get()
                result["ts"] = ts
                result["attached_ctx"] = getattr(
                    threading.current_thread(),
                    SCRIPT_RUN_CONTEXT_ATTR_NAME,
                    None,
                )
            except Exception as exc:
                result["exc"] = exc

        t = threading.Thread(target=worker)
        t.start()
        t.join()

        assert result.get("exc") is None, f"worker raised: {result.get('exc')!r}"
        ts = result["ts"]
        assert ts.active_script_hash == pages_manager.main_script_hash
        assert ts.fragment_id is None
        assert ts.delta_path is None
        assert ts.in_fragment_callback is False
        assert result["attached_ctx"] is ctx

    def test_add_script_run_ctx_self_attach_does_not_propagate_fragment_id(self):
        """Self-attached workers (``add_script_run_ctx(ctx=...)`` from inside
        the worker) do NOT inherit the parent's ``fragment_id``.
        """
        pages_manager = PagesManager("/main/script/path")
        enable_mpa_v2_mode(pages_manager)
        ctx = _create_script_run_context(lambda _msg: None, pages_manager=pages_manager)
        ThreadState.update(fragment_id="parent_fragment")

        result: dict[str, object] = {}

        def worker() -> None:
            add_script_run_ctx(ctx=ctx)
            result["fragment_id"] = ThreadState.get().fragment_id

        t = threading.Thread(target=worker)
        t.start()
        t.join()

        assert result["fragment_id"] is None

    def test_add_script_run_ctx_self_attach_uses_main_script_hash_not_page_hash(
        self,
    ):
        """Self-attached workers seed ``active_script_hash`` from
        ``ctx.pages_manager.main_script_hash``, NOT the parent's current
        ``ThreadState.active_script_hash``.

        Concretely: inside an MPA v1 ``run_with_active_hash(page_hash)`` scope
        the parent observes the page hash, but a self-attaching worker still
        sees the main hash.
        """
        pages_manager = PagesManager("/main/script/path")
        enable_mpa_v2_mode(pages_manager)
        ctx = _create_script_run_context(lambda _msg: None, pages_manager=pages_manager)

        captured: dict[str, object] = {}

        with ctx.run_with_active_hash("page_hash"):
            assert ThreadState.get().active_script_hash == "page_hash"

            def worker() -> None:
                add_script_run_ctx(ctx=ctx)
                captured["active_script_hash"] = ThreadState.get().active_script_hash

            t = threading.Thread(target=worker)
            t.start()
            t.join()

        assert captured["active_script_hash"] == pages_manager.main_script_hash
        assert captured["active_script_hash"] != "page_hash"

    def test_add_script_run_ctx_double_attach_is_last_wins(self):
        """Repeat ``add_script_run_ctx`` calls on a not-yet-started thread
        are last-wins for the parent ``FragmentThreadState`` snapshot.
        """
        pages_manager = PagesManager("/main/script/path")
        enable_mpa_v2_mode(pages_manager)
        ctx = _create_script_run_context(lambda _msg: None, pages_manager=pages_manager)

        captured: dict[str, object] = {}

        def worker_target() -> None:
            captured["fragment_id"] = ThreadState.get().fragment_id

        t = threading.Thread(target=worker_target)

        ThreadState.update(fragment_id="frag1")
        add_script_run_ctx(t, ctx)

        ThreadState.update(fragment_id="frag2")
        add_script_run_ctx(t, ctx)

        t.start()
        t.join()

        assert captured["fragment_id"] == "frag2"

    def test_reset_raises_when_called_from_non_main_thread(self):
        """``reset()`` may only be called from the script thread that
        constructed the context. Worker threads (parallel fragments) must
        not be able to mutate the context's coordinator out from under the
        main thread."""
        ctx = _create_script_run_context(lambda _msg: None)
        captured: list[Exception] = []

        def worker() -> None:
            try:
                ctx.reset()
            except RuntimeError as e:
                captured.append(e)

        t = threading.Thread(target=worker)
        t.start()
        t.join()
        assert len(captured) == 1
        assert "main script thread" in str(captured[0])

    def test_reset_creates_fresh_coordinator_each_run(self):
        """Each ``reset()`` constructs a new coordinator. Reusing one across
        runs would let a previous run's stop event / worker exception leak
        into the next run."""
        pages_manager = PagesManager("/main/script/path")
        enable_mpa_v2_mode(pages_manager)
        ctx = _create_script_run_context(lambda _msg: None, pages_manager=pages_manager)

        ctx.reset(page_script_hash=pages_manager.main_script_hash)
        first = ctx.parallel_coordinator
        assert isinstance(first, ParallelFragmentCoordinator)

        ctx.reset(page_script_hash=pages_manager.main_script_hash)
        second = ctx.parallel_coordinator
        assert isinstance(second, ParallelFragmentCoordinator)
        assert first is not second

    def test_reset_passes_yield_check_to_coordinator(self):
        """The yield_check supplied to ``reset()`` is wired into the
        coordinator so ``join()`` can drive the script runner's
        execution-control hook."""
        ctx = _create_script_run_context(lambda _msg: None)
        calls: list[int] = []
        ctx.reset(yield_check=lambda: calls.append(1))
        assert ctx.parallel_coordinator is not None
        ctx.parallel_coordinator._yield_check()
        assert calls == [1]

    def test_get_run_yield_check_returns_latest_reset_callback(self):
        """The helper returns the yield check from the most recent reset."""
        ctx = _create_script_run_context(lambda _msg: None)

        def first_callback() -> None:
            pass

        def second_callback() -> None:
            pass

        add_script_run_ctx(ctx=ctx)

        ctx.reset(yield_check=first_callback)
        assert get_run_yield_check() is first_callback

        ctx.reset(yield_check=second_callback)
        assert get_run_yield_check() is second_callback

    def test_get_run_yield_check_returns_none_off_thread_without_warning(self):
        """The helper quietly returns None on a thread without a run context."""
        result: list[Callable[[], None] | None] = []

        with patch(
            "streamlit.runtime.scriptrunner_utils.script_run_context._LOGGER.warning"
        ) as warning:
            thread = threading.Thread(
                target=lambda: result.append(get_run_yield_check())
            )
            thread.start()
            thread.join(timeout=1)

        assert not thread.is_alive()
        assert result == [None]
        warning.assert_not_called()

    def test_add_script_run_ctx_propagates_thread_state_to_child(self):
        """Child threads observe the parent's ``FragmentThreadState``
        snapshot on start; child mutations stay isolated from the parent's
        ContextVar.
        """
        pages_manager = PagesManager("/main/script/path")
        enable_mpa_v2_mode(pages_manager)
        ctx = _create_script_run_context(lambda _msg: None, pages_manager=pages_manager)

        ThreadState.initialize(
            fragment_id="parent_fragment",
            delta_path=(1, 2, 3),
            active_script_hash="parent_hash",
        )

        captured: dict[str, object] = {}

        def child_target() -> None:
            ts_before = ThreadState.get()
            captured["before"] = (
                ts_before.fragment_id,
                ts_before.delta_path,
                ts_before.active_script_hash,
            )
            ThreadState.update(fragment_id="child_changed_it")
            captured["after_child_update"] = ThreadState.get().fragment_id

        t = threading.Thread(target=child_target)
        add_script_run_ctx(t, ctx)
        t.start()
        t.join()

        assert captured["before"] == ("parent_fragment", (1, 2, 3), "parent_hash")
        assert captured["after_child_update"] == "child_changed_it"

        parent_ts = ThreadState.get()
        assert parent_ts.fragment_id == "parent_fragment"
        assert parent_ts.delta_path == (1, 2, 3)
        assert parent_ts.active_script_hash == "parent_hash"

    def test_add_script_run_ctx_does_not_copy_command_tracking_deactivated(self):
        """Helper threads start with tracking on even if the parent is nested.

        ``command_tracking_deactivated`` and ``in_listed_command`` are per
        execution stack. Copying a parent's ``True`` would leave helper-thread
        commands untracked for the thread's life because the snapshot is not
        live-shared.
        """
        pages_manager = PagesManager("/main/script/path")
        enable_mpa_v2_mode(pages_manager)
        ctx = _create_script_run_context(lambda _msg: None, pages_manager=pages_manager)

        ThreadState.initialize(
            command_tracking_deactivated=True, in_listed_command=True
        )
        captured: dict[str, object] = {}
        try:

            def child_target() -> None:
                captured["flag"] = ThreadState.get().command_tracking_deactivated
                captured["listed"] = ThreadState.get().in_listed_command

            t = threading.Thread(target=child_target)
            add_script_run_ctx(t, ctx)
            t.start()
            t.join(timeout=5)

            assert not t.is_alive()
            assert captured["flag"] is False
            assert captured["listed"] is False
            assert ThreadState.get().command_tracking_deactivated is True
            assert ThreadState.get().in_listed_command is True
        finally:
            ThreadState.initialize()

    def test_add_script_run_ctx_self_attach_clears_inherited_command_tracking(
        self,
    ):
        """Self-attach in a copied context starts tracking even if the parent is nested."""
        pages_manager = PagesManager("/main/script/path")
        enable_mpa_v2_mode(pages_manager)
        ctx = _create_script_run_context(lambda _msg: None, pages_manager=pages_manager)

        ThreadState.initialize(
            command_tracking_deactivated=True, in_listed_command=True
        )
        copied = contextvars.copy_context()
        captured: dict[str, object] = {}
        try:

            def in_copied_context() -> None:
                add_script_run_ctx(ctx=ctx)
                captured["flag"] = ThreadState.get().command_tracking_deactivated
                captured["listed"] = ThreadState.get().in_listed_command

            copied.run(in_copied_context)

            assert captured["flag"] is False
            assert captured["listed"] is False
            assert ThreadState.get().command_tracking_deactivated is True
        finally:
            ThreadState.initialize()

    def test_ctx_construction_creates_shared(self):
        """A freshly constructed ScriptRunContext owns its own SharedRunState."""
        ctx_a = _create_script_run_context(lambda _msg: None)
        ctx_b = _create_script_run_context(lambda _msg: None)

        assert isinstance(ctx_a.shared, SharedRunState)
        assert ctx_a.shared is not ctx_b.shared

    def test_reset_resets_shared_state(self):
        """``ctx.reset()`` clears the shared mutable state container."""
        pages_manager = PagesManager("/main/script/path")
        enable_mpa_v2_mode(pages_manager)
        ctx = _create_script_run_context(lambda _msg: None, pages_manager=pages_manager)

        ctx.shared.widget_ids_this_run.check_and_add("widget")
        ctx.shared.widget_user_keys_this_run.check_and_add("key")
        ctx.shared.form_ids_this_run.check_and_add("form")
        ctx.shared.new_fragment_ids.check_and_add("fragment")
        ctx.shared.track_command(
            _make_command("markdown"), max_per_command=5, max_total=10
        )

        ctx.reset(page_script_hash=pages_manager.main_script_hash)

        assert "widget" not in ctx.shared.widget_ids_this_run
        assert "key" not in ctx.shared.widget_user_keys_this_run
        assert "form" not in ctx.shared.form_ids_this_run
        assert "fragment" not in ctx.shared.new_fragment_ids
        assert ctx.shared.tracked_commands == ()
        assert ctx.shared.tracked_commands_count == 0

    def test_run_wrapper_tolerates_extra_positional_arg_from_thread_wrapper(self):
        """The wrapper must tolerate an extra positional argument without
        forwarding it to the already-bound original run().

        Regression test for GitHub issues #15374 and #16139, where a thread
        wrapper (Sentry's ThreadingIntegration) re-invokes the wrapper with the
        thread as an extra positional arg; forwarding it raised a TypeError.
        """
        pages_manager = PagesManager("/main/script/path")
        enable_mpa_v2_mode(pages_manager)
        ctx = _create_script_run_context(lambda _msg: None, pages_manager=pages_manager)

        ThreadState.initialize(fragment_id="test_fragment")

        run_calls: list[object] = []

        class NoArgRunThread(threading.Thread):
            """Thread whose run() takes no args, like threading.Thread/Timer."""

            def run(self) -> None:
                run_calls.append(ThreadState.get().fragment_id)

        t = NoArgRunThread()
        add_script_run_ctx(t, ctx)

        # Simulate the Sentry ThreadingIntegration calling pattern: the wrapper
        # is invoked with the thread instance as an extra positional argument.
        t.run(t)

        assert run_calls == ["test_fragment"]


def test_script_run_context_attr_name_reexported_from_leaf_module() -> None:
    """SCRIPT_RUN_CONTEXT_ATTR_NAME stays importable from script_run_context,
    re-exporting the same object defined in the script_run_context_attr leaf
    module, so existing import paths keep working."""
    from streamlit.runtime.scriptrunner_utils import script_run_context_attr

    assert (
        SCRIPT_RUN_CONTEXT_ATTR_NAME
        is script_run_context_attr.SCRIPT_RUN_CONTEXT_ATTR_NAME
    )


def _make_identity(session_id: str = "BackgroundSession") -> SessionIdentity:
    return SessionIdentity(
        session_id=session_id,
        user_info={"email": "bg@example.com"},
        context_info=None,
        url=None,
    )


def _run_on_new_thread(fn: Callable[[], object]) -> object:
    """Run ``fn`` on a fresh thread with no script run context and return its result."""
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(fn).result()


class TestSessionIdentity:
    def test_real_context_wins_over_background_identity(self) -> None:
        ctx = _create_script_run_context(lambda _msg: None)
        add_script_run_ctx(threading.current_thread(), ctx)
        try:
            with background_identity(_make_identity()):
                assert get_session_identity() is ctx
                # The script thread can use every API, so nothing is rejected.
                reject_in_background_work("st.session_state")
        finally:
            delattr(threading.current_thread(), SCRIPT_RUN_CONTEXT_ATTR_NAME)

    def test_background_identity_is_returned_without_context(self) -> None:
        identity = _make_identity()

        def read() -> object:
            with background_identity(identity):
                return get_session_identity()

        assert _run_on_new_thread(read) is identity

    def test_identity_is_reset_after_exit_and_on_exception(self) -> None:
        def read() -> tuple[object, object]:
            with background_identity(_make_identity()):
                pass
            after_exit = get_session_identity()
            with (
                pytest.raises(ValueError, match="boom"),
                background_identity(_make_identity()),
            ):
                raise ValueError("boom")
            return after_exit, get_session_identity()

        assert _run_on_new_thread(read) == (None, None)

    def test_identity_does_not_leak_to_next_task_on_reused_thread(self) -> None:
        def first() -> str:
            with background_identity(_make_identity()):
                return threading.current_thread().name

        def second() -> tuple[str, object]:
            return threading.current_thread().name, get_session_identity()

        with ThreadPoolExecutor(max_workers=1) as executor:
            first_thread = executor.submit(first).result()
            second_thread, identity = executor.submit(second).result()

        assert first_thread == second_thread
        assert identity is None

    def test_from_ctx_copies_user_info(self) -> None:
        ctx = _create_script_run_context(lambda _msg: None)
        identity = SessionIdentity.from_ctx(ctx)
        ctx.user_info["email"] = "changed@example.com"

        assert identity.session_id == "TestSessionID"
        assert identity.user_info == {"email": "test@example.com"}
        assert identity.url is None

    def test_reject_in_background_work_raises_only_with_identity(self) -> None:
        def reject() -> None:
            with background_identity(_make_identity()):
                reject_in_background_work("st.rerun")

        with pytest.raises(
            StreamlitAPIException,
            match=r"st\.rerun isn't available .* pass it as an argument",
        ):
            _run_on_new_thread(reject)
        # A plain thread with no identity keeps its existing behavior.
        assert _run_on_new_thread(lambda: reject_in_background_work("st.rerun")) is None


_app_setting: contextvars.ContextVar[str] = contextvars.ContextVar(
    "app_setting", default="default"
)


class TestCopyCallerContext:
    def test_copies_app_variables_at_call_time(self) -> None:
        token = _app_setting.set("at call")
        try:
            context = copy_caller_context()
            _app_setting.set("after call")
        finally:
            _app_setting.reset(token)

        def read_and_write() -> str:
            value = _app_setting.get()
            _app_setting.set("inside")
            return value

        assert _run_on_new_thread(lambda: context.run(read_and_write)) == "at call"
        # Writes inside the copy don't reach the caller.
        assert _app_setting.get() == "default"

    def test_streamlit_variables_are_unset_in_the_copy(self) -> None:
        from streamlit.delta_generator_singletons import context_dg_stack

        ThreadState.initialize(fragment_id="caller_fragment")
        cached_token = in_cached_function.set(True)
        stack_token = context_dg_stack.set(())
        try:
            with background_identity(_make_identity()):
                context = copy_caller_context()
        finally:
            context_dg_stack.reset(stack_token)
            in_cached_function.reset(cached_token)

        def read() -> tuple[object, ...]:
            with pytest.raises(RuntimeError):
                ThreadState.get()
            return (
                in_cached_function.get(),
                get_session_identity(),
                context_dg_stack.get() == (),
            )

        assert _run_on_new_thread(lambda: context.run(read)) == (False, None, False)

    def test_every_streamlit_context_var_is_left_out(self) -> None:
        """A new ContextVar under lib/streamlit needs a decision about copying."""
        import fnmatch
        import re
        from pathlib import Path

        import streamlit
        from streamlit.runtime.scriptrunner_utils.script_run_context import (
            _streamlit_context_vars,
        )

        # Variables that are safe to copy into background work. Empty for now.
        safe_to_copy: set[str] = set()

        root = Path(streamlit.__file__).parent
        definition = re.compile(r"ContextVar(?:WithLazyDefault)?\(\s*f?\"([^\"]+)\"")
        defined = {
            re.sub(r"\{[^}]*\}", "*", name)
            for path in root.rglob("*.py")
            for name in definition.findall(path.read_text(encoding="utf-8"))
        }
        excluded = {var.name for var in _streamlit_context_vars()}

        missing = {
            pattern
            for pattern in defined - safe_to_copy
            if not fnmatch.filter(excluded, pattern)
        }
        assert defined
        assert not missing, f"Decide whether to copy these ContextVars: {missing}"
