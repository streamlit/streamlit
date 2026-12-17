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

"""Tests that are common to both st.cache_data and st.cache_resource"""

from __future__ import annotations

import asyncio
import inspect
import threading
import time
import unittest
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, Mock, call, patch

import numpy as np
import pandas as pd
import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.errors import StreamlitValueError
from streamlit.runtime import Runtime
from streamlit.runtime.caching import (
    cache_background_refresh,
    cache_data,
    cache_data_api,
    cache_prefetch,
    cache_resource,
    cache_resource_api,
    cache_utils,
    clear_session_data_cache,
    clear_session_resource_cache,
)
from streamlit.runtime.caching.cache_errors import (
    CachedFunctionReturnedAwaitableError,
    CachedStFunctionInBackgroundModeWarning,
    CacheReplayClosureError,
)
from streamlit.runtime.caching.cache_utils import _LOGGER, CachedResult
from streamlit.runtime.caching.storage.dummy_cache_storage import (
    MemoryCacheStorageManager,
)
from streamlit.runtime.forward_msg_queue import ForwardMsgQueue
from streamlit.runtime.fragment import MemoryFragmentStorage
from streamlit.runtime.memory_uploaded_file_manager import MemoryUploadedFileManager
from streamlit.runtime.pages_manager import PagesManager
from streamlit.runtime.scriptrunner import (
    ScriptRunContext,
    add_script_run_ctx,
    get_script_run_ctx,
)
from streamlit.runtime.scriptrunner_utils import script_run_context
from streamlit.runtime.scriptrunner_utils.exceptions import StopException
from streamlit.runtime.state import SafeSessionState, SessionState
from streamlit.testing.v1.app_test import AppTest
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.exception_capturing_thread import call_on_threads
from tests.streamlit.elements.image_test import create_image
from tests.testutil import create_mock_script_run_ctx, patch_config_options

if TYPE_CHECKING:
    from collections.abc import Callable


def get_text_or_block(delta):
    if delta.WhichOneof("type") == "new_element":
        element = delta.new_element
        if element.WhichOneof("type") == "text":
            return element.text.body
        return None
    if delta.WhichOneof("type") == "add_block":
        return "new_block"
    return None


def as_cached_result(value: Any) -> CachedResult:
    """Creates cached results for a function that returned `value`
    and did not execute any elements.
    """
    return CachedResult(value, [], st._main._id, st.sidebar._id)


class CommonCacheTest(DeltaGeneratorTestCase):
    def tearDown(self):
        # Clear caches
        st.cache_data.clear()
        st.cache_resource.clear()

        # And some tests create widgets, and can result in DuplicateWidgetID
        # errors on subsequent runs.
        ctx = script_run_context.get_script_run_ctx()
        if ctx is not None:
            ctx.shared.widget_ids_this_run.clear()
            ctx.shared.widget_user_keys_this_run.clear()

        super().tearDown()

    def get_text_delta_contents(self) -> list[str]:
        deltas = self.get_all_deltas_from_queue()
        return [
            element.text.body
            for element in (delta.new_element for delta in deltas)
            if element.WhichOneof("type") == "text"
        ]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_simple(self, _, cache_decorator):
        @cache_decorator
        def foo():
            return 42

        assert foo() == 42
        assert foo() == 42

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_multiple_int_like_floats(self, _, cache_decorator):
        @cache_decorator
        def foo(x):
            return x

        assert foo(1.0) == 1.0
        assert foo(3.0) == 3.0

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_return_cached_object(self, _, cache_decorator):
        """If data has been cached, the cache function shouldn't be called."""
        with patch.object(st, "exception") as mock_exception:
            called = [False]

            @cache_decorator
            def f(x):
                called[0] = True
                return x

            assert not called[0]
            f(0)

            assert called[0]

            called = [False]  # Reset called

            f(0)
            assert not called[0]

            f(1)
            assert called[0]

            mock_exception.assert_not_called()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_mutate_args(self, _, cache_decorator):
        """Mutating an argument inside a cached function doesn't throw
        an error (but it's probably not a great idea)."""
        with patch.object(st, "exception") as mock_exception:

            @cache_decorator
            def foo(d):
                d["answer"] += 1
                return d["answer"]

            d = {"answer": 0}

            assert foo(d) == 1
            assert foo(d) == 2

            mock_exception.assert_not_called()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_ignored_args(self, _, cache_decorator):
        """Args prefixed with _ are not used as part of the cache key."""
        call_count = [0]

        @cache_decorator
        def foo(arg1, _arg2, *args, kwarg1, _kwarg2=None, **kwargs):
            call_count[0] += 1

        foo(1, 2, 3, kwarg1=4, _kwarg2=5, kwarg3=6, _kwarg4=7)
        assert call_count == [1]

        # Call foo again, but change the values for _arg2, _kwarg2, and _kwarg4.
        # The call count shouldn't change, because these args will not be part
        # of the hash.
        foo(1, None, 3, kwarg1=4, _kwarg2=None, kwarg3=6, _kwarg4=None)
        assert call_count == [1]

        # Changing the value of any other argument will increase the call
        # count. We test each argument type:

        # > arg1 (POSITIONAL_OR_KEYWORD)
        foo(None, 2, 3, kwarg1=4, _kwarg2=5, kwarg3=6, _kwarg4=7)
        assert call_count == [2]

        # > *arg (VAR_POSITIONAL)
        foo(1, 2, None, kwarg1=4, _kwarg2=5, kwarg3=6, _kwarg4=7)
        assert call_count == [3]

        # > kwarg1 (KEYWORD_ONLY)
        foo(1, 2, 3, kwarg1=None, _kwarg2=5, kwarg3=6, _kwarg4=7)
        assert call_count == [4]

        # > **kwarg (VAR_KEYWORD)
        foo(1, 2, 3, kwarg1=4, _kwarg2=5, kwarg3=None, _kwarg4=7)
        assert call_count == [5]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_cached_member_function(self, _, cache_decorator):
        """Our cache decorators can be applied to class member functions."""

        class TestClass:
            @cache_decorator
            def member_func(_self):
                # We underscore-prefix `_self`, because our class is not hashable.
                return "member func!"

            @classmethod
            @cache_decorator
            def class_method(cls):
                return "class method!"

            @staticmethod
            @cache_decorator
            def static_method():
                return "static method!"

        obj = TestClass()
        assert obj.member_func() == "member func!"
        assert obj.class_method() == "class method!"
        assert obj.static_method() == "static method!"

    @parameterized.expand(
        [
            ("cache_data", cache_data),
            ("cache_resource", cache_resource),
        ]
    )
    def test_cached_st_function_warning(self, _, cache_decorator):
        """Ensure we properly warn when interactive st.foo functions are called
        inside a cached function.
        """
        forward_msg_queue = ForwardMsgQueue()
        orig_report_ctx = get_script_run_ctx()
        add_script_run_ctx(
            threading.current_thread(),
            ScriptRunContext(
                session_id="test session id",
                _enqueue=forward_msg_queue.enqueue,
                query_string="",
                session_state=SafeSessionState(SessionState(), lambda: None),
                uploaded_file_mgr=MemoryUploadedFileManager("/mock/upload"),
                main_script_path="",
                user_info={"email": "test@example.com"},
                fragment_storage=MemoryFragmentStorage(),
                pages_manager=PagesManager(""),
            ),
        )

        with patch.object(st, "exception") as warning:
            st.text("foo")
            warning.assert_not_called()

            @cache_decorator
            def cached_func():
                st.text("Inside cached func")

            cached_func()
            warning.assert_not_called()

            warning.reset_mock()

            # Make sure everything got reset properly
            st.text("foo")
            warning.assert_not_called()

            # Test nested cached functions
            @cache_decorator
            def outer():
                @cache_decorator
                def inner():
                    st.text("Inside nested cached func")

                return inner()

            outer()
            warning.assert_not_called()

            warning.reset_mock()

            # Test cached functions that raise errors
            with pytest.raises(RuntimeError):

                @cache_decorator
                def cached_raise_error():
                    st.text("About to throw")
                    raise RuntimeError("avast!")

                cached_raise_error()

            warning.assert_not_called()
            warning.reset_mock()

            # Make sure everything got reset properly
            st.text("foo")
            warning.assert_not_called()

            # Test cached functions with widgets
            @cache_decorator
            def cached_widget():
                st.button("Press me!")

            cached_widget()

            warning.assert_called()
            warning.reset_mock()

            # Make sure everything got reset properly
            st.text("foo")
            warning.assert_not_called()

            add_script_run_ctx(threading.current_thread(), orig_report_ctx)

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_cached_st_function_replay(self, _, cache_decorator):
        @cache_decorator
        def foo_replay(i):
            st.text(i)
            return i

        foo_replay(1)
        st.text("---")
        foo_replay(1)

        text = self.get_text_delta_contents()

        assert text == ["1", "---", "1"]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_async_cached_st_function_replay_isolated(self, _, cache_decorator) -> None:
        """Concurrent async cache misses capture only their own display messages."""

        async def run_concurrent_misses() -> None:
            first_started = asyncio.Event()
            second_finished = asyncio.Event()

            @cache_decorator(show_spinner=False)
            async def cached_text(label: str) -> str:
                st.text(f"{label}-before")
                if label == "first":
                    first_started.set()
                    await second_finished.wait()
                else:
                    await first_started.wait()
                    st.text(f"{label}-after")
                    second_finished.set()
                    return label
                st.text(f"{label}-after")
                return label

            await asyncio.gather(cached_text("first"), cached_text("second"))

            self.clear_queue()
            await cached_text("first")
            st.text("---")
            await cached_text("second")

        asyncio.run(run_concurrent_misses())

        assert self.get_text_delta_contents() == [
            "first-before",
            "first-after",
            "---",
            "second-before",
            "second-after",
        ]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_async_cached_st_function_replay_includes_child_tasks(
        self, _, cache_decorator
    ) -> None:
        """Child tasks contribute display messages to their cached parent."""

        async def run_miss_and_hit() -> None:
            async def write_text(label: str) -> None:
                await asyncio.sleep(0)
                st.text(label)

            @cache_decorator(show_spinner=False)
            async def cached_text() -> None:
                await asyncio.gather(write_text("first"), write_text("second"))

            await cached_text()
            self.clear_queue()
            await cached_text()

        asyncio.run(run_miss_and_hit())

        assert self.get_text_delta_contents() == ["first", "second"]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_detached_child_cannot_mutate_cached_replay(
        self, _, cache_decorator
    ) -> None:
        """A child writing after its parent returns cannot alter cached replay."""

        async def run_detached_child_then_hit() -> None:
            child_started = asyncio.Event()
            allow_child_write = asyncio.Event()
            child_task: asyncio.Task[None] | None = None

            async def write_late() -> None:
                child_started.set()
                await allow_child_write.wait()
                st.text("late")

            @cache_decorator(show_spinner=False)
            async def cached_text() -> None:
                nonlocal child_task
                st.text("captured")
                child_task = asyncio.create_task(write_late())
                await child_started.wait()

            await cached_text()
            assert child_task is not None

            allow_child_write.set()
            await child_task

            self.clear_queue()
            await cached_text()

        asyncio.run(run_detached_child_then_hit())

        assert self.get_text_delta_contents() == ["captured"]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_async_cached_widget_policy_resets_after_success_and_error(
        self, name, cache_decorator
    ) -> None:
        """Widget policy applies inside async caches and resets on every exit path."""

        @cache_decorator(show_spinner=False)
        async def cached_widget(should_raise: bool) -> None:
            st.button(f"inside-{name}-{should_raise}")
            await asyncio.sleep(0)
            if should_raise:
                raise RuntimeError("boom")

        with patch.object(st, "exception") as warning:
            asyncio.run(cached_widget(False))
            warning.assert_called_once()

            warning.reset_mock()
            st.button(f"outside-success-{name}")
            warning.assert_not_called()

            with pytest.raises(RuntimeError, match="boom"):
                asyncio.run(cached_widget(True))
            warning.assert_called_once()

            warning.reset_mock()
            st.button(f"outside-error-{name}")
            warning.assert_not_called()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_mixed_nested_cache_replay_resets_after_inner_error(
        self, _, cache_decorator
    ) -> None:
        """Nested sync output, blocks, and media replay through an async outer cache."""

        @cache_decorator(show_spinner=False)
        def inner(label: str, should_raise: bool) -> None:
            with st.container():
                st.text(f"inner-{label}")
                st.image(create_image(5))
            if should_raise:
                raise RuntimeError("inner boom")

        @cache_decorator(show_spinner=False)
        async def outer(label: str, inner_raises: bool) -> None:
            st.text(f"outer-{label}-before")
            try:
                inner(label, inner_raises)
            except RuntimeError:
                st.text(f"outer-{label}-handled")
            await asyncio.sleep(0)
            st.text(f"outer-{label}-after")

        async def populate_and_replay() -> None:
            await outer("success", False)
            await outer("error", True)

            self.clear_queue()
            await outer("success", False)
            st.text("---")
            await outer("error", True)

        asyncio.run(populate_and_replay())

        assert self.get_text_delta_contents() == [
            "outer-success-before",
            "inner-success",
            "outer-success-after",
            "---",
            "outer-error-before",
            "inner-error",
            "outer-error-handled",
            "outer-error-after",
        ]
        replayed_images = [
            delta.new_element.imgs
            for delta in self.get_all_deltas_from_queue()
            if delta.HasField("new_element")
            and delta.new_element.WhichOneof("type") == "imgs"
        ]
        assert len(replayed_images) == 2
        assert all(image_list.imgs[0].url for image_list in replayed_images)

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_cached_st_function_replay_nested(self, _, cache_decorator):
        @cache_decorator
        def inner(i):
            st.text(i)

        @cache_decorator
        def outer(i):
            inner(i)
            st.text(i + 10)

        outer(1)
        outer(1)
        st.text("---")
        inner(2)
        outer(2)
        st.text("---")
        outer(3)
        inner(3)

        text = self.get_text_delta_contents()
        assert text == [
            "1",
            "11",
            "1",
            "11",
            "---",
            "2",
            "2",
            "12",
            "---",
            "3",
            "13",
            "3",
        ]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_cached_st_function_replay_outer_blocks(self, _, cache_decorator):
        @cache_decorator
        def foo(i):
            st.text(i)
            return i

        with st.container():
            foo(1)
            st.text("---")
            foo(1)

        text = self.get_text_delta_contents()
        assert text == ["1", "---", "1"]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_cached_st_function_replay_sidebar(self, _, cache_decorator):
        @cache_decorator(show_spinner=False)
        def foo(i):
            st.sidebar.text(i)
            return i

        foo(1)  # [1,0]
        st.text("---")  # [0,0]
        foo(1)  # [1,1]

        text = [
            get_text_or_block(delta)
            for delta in self.get_all_deltas_from_queue()
            if get_text_or_block(delta) is not None
        ]
        assert text == ["1", "---", "1"]

        paths = [
            msg.metadata.delta_path
            for msg in self.forward_msg_queue._queue
            if msg.HasField("delta")
        ]
        assert paths == [[1, 0], [0, 0], [1, 1]]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_cached_st_function_replay_inner_blocks(self, _, cache_decorator):
        @cache_decorator(show_spinner=False)
        def foo(i):
            with st.container():
                st.text(i)
                return i

        with st.container():  # [0,0]
            st.text(0)  # [0,0,0]
        st.text("---")  # [0,1]
        with st.container():  # [0,2]
            st.text(0)  # [0,2,0]

        foo(1)  # [0,3] and [0,3,0]
        st.text("---")  # [0,4]
        foo(1)  # [0,5] and [0,5,0]

        paths = [
            msg.metadata.delta_path
            for msg in self.forward_msg_queue._queue
            if msg.HasField("delta")
        ]
        assert paths == [
            [0, 0],
            [0, 0, 0],
            [0, 1],
            [0, 2],
            [0, 2, 0],
            [0, 3],
            [0, 3, 0],
            [0, 4],
            [0, 5],
            [0, 5, 0],
        ]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_cached_st_function_replay_inner_direct(self, _, cache_decorator):
        @cache_decorator(show_spinner=False)
        def foo(i):
            cont = st.container()
            cont.text(i)
            return i

        foo(1)  # [0,0] and [0,0,0]
        st.text("---")  # [0,1]
        foo(1)  # [0,2] and [0,2,0]

        text = self.get_text_delta_contents()
        assert text == ["1", "---", "1"]

        paths = [
            msg.metadata.delta_path
            for msg in self.forward_msg_queue._queue
            if msg.HasField("delta")
        ]
        assert paths == [[0, 0], [0, 0, 0], [0, 1], [0, 2], [0, 2, 0]]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_cached_st_function_replay_outer_direct(self, _, cache_decorator):
        cont = st.container()

        @cache_decorator
        def foo(i):
            cont.text(i)
            return i

        with pytest.raises(CacheReplayClosureError):
            foo(1)
            st.text("---")
            foo(1)

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_cached_st_image_replay(self, _, cache_decorator):
        """Basic sanity check that nothing blows up. This test assumes that
        actual caching/replay functionality are covered by e2e tests that
        can more easily test them.
        """

        @cache_decorator
        def img_fn():
            st.image(create_image(10))

        img_fn()
        img_fn()

        @cache_decorator
        def img_fn_multi():
            st.image([create_image(5), create_image(15), create_image(100)])

        img_fn_multi()
        img_fn_multi()

    @parameterized.expand(
        [
            ("cache_data", cache_data, cache_data.clear),
            ("cache_resource", cache_resource, cache_resource.clear),
        ]
    )
    def test_clear_all_caches(self, _, cache_decorator, clear_cache_func):
        """Calling a cache's global `clear_all` function should remove all
        items from all caches of the appropriate type.
        """
        foo_vals = []

        @cache_decorator
        def foo(x):
            foo_vals.append(x)
            return x

        bar_vals = []

        @cache_decorator
        def bar(x):
            bar_vals.append(x)
            return x

        foo(0), foo(1), foo(2)
        bar(0), bar(1), bar(2)
        assert foo_vals == [0, 1, 2]
        assert bar_vals == [0, 1, 2]

        # Clear the cache and access our original values again. They
        # should be recomputed.
        clear_cache_func()

        foo(0), foo(1), foo(2)
        bar(0), bar(1), bar(2)
        assert foo_vals == [0, 1, 2, 0, 1, 2]
        assert bar_vals == [0, 1, 2, 0, 1, 2]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_clear_single_cache(self, _, cache_decorator):
        foo_call_count = [0]

        @cache_decorator
        def foo():
            foo_call_count[0] += 1

        bar_call_count = [0]

        @cache_decorator
        def bar():
            bar_call_count[0] += 1

        foo(), foo(), foo()
        bar(), bar(), bar()
        assert foo_call_count[0] == 1
        assert bar_call_count[0] == 1

        # Clear just foo's cache, and call the functions again.
        foo.clear()

        foo(), foo(), foo()
        bar(), bar(), bar()

        # Foo will have been called a second time, and bar will still
        # have been called just once.
        assert foo_call_count[0] == 2
        assert bar_call_count[0] == 1

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_without_spinner(self, _, cache_decorator):
        """If the show_spinner flag is not set, the report queue should be
        empty.
        """

        @cache_decorator(show_spinner=False)
        def function_without_spinner(x: int) -> int:
            return x

        function_without_spinner(3)
        assert self.forward_msg_queue.is_empty()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_with_spinner(self, _, cache_decorator):
        """If the show_spinner flag is set, there should be one element in the
        report queue.
        """

        @cache_decorator(show_spinner=True)
        def function_with_spinner(x: int) -> int:
            return x

        function_with_spinner(3)
        assert not self.forward_msg_queue.is_empty()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_default_spinner_is_hidden_in_skeleton_slot(self, _, cache_decorator):
        """Inside a skeleton slot, only a spinner with custom text is shown."""

        @cache_decorator(show_spinner=True)
        def function_with_default_spinner(x: int) -> int:
            return x

        @cache_decorator(show_spinner="CUSTOM_TEXT")
        def function_with_custom_text(x: int) -> int:
            return x

        with script_run_context.ThreadState.scoped(in_skeleton_slot=True):
            function_with_default_spinner(3)
            assert self.forward_msg_queue.is_empty()

            function_with_custom_text(3)
            assert not self.forward_msg_queue.is_empty()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_with_custom_text_spinner(self, _, cache_decorator):
        """If the show_spinner flag is set, there should be one element in the
        report queue.
        """

        @cache_decorator(show_spinner="CUSTOM_TEXT")
        def function_with_spinner_custom_text(x: int) -> int:
            return x

        function_with_spinner_custom_text(3)
        assert not self.forward_msg_queue.is_empty()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_with_empty_text_spinner(self, _, cache_decorator):
        """If the show_spinner flag is set, even if it is empty text,
        there should be one element in the report queue.
        """

        @cache_decorator(show_spinner="")
        def function_with_spinner_empty_text(x: int) -> int:
            return x

        function_with_spinner_empty_text(3)
        assert not self.forward_msg_queue.is_empty()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_spinner_with_nested_cached_functions(self, _, cache_decorator):
        """If a cached function calls another cached function, only one spinner
        should be created.
        """

        @cache_decorator(show_spinner="")
        def inner(x: int) -> int:
            return x

        @cache_decorator(show_spinner="")
        def outer(x: int) -> int:
            return inner(x)

        outer(3)
        assert not self.forward_msg_queue.is_empty()

        # The spinner uses a transient element and shows the spinner only
        # after a timeout. Instead of mocking the time and waiting for the
        # timeout, we check for the transient element with an empty set
        # of elements. This represents the spinner element disappearing.
        transient_elements_count = 0
        for msg in self.forward_msg_queue._queue:
            if (
                msg.HasField("delta")
                and msg.delta.HasField("new_transient")
                and len(msg.delta.new_transient.elements) == 0
            ):
                transient_elements_count += 1
        # Since we automatically prevent spinners for nested cached functions,
        # there should only be a single transient spinner element.
        assert transient_elements_count == 1

    @parameterized.expand(
        [
            ("cache_data", cache_data, cache_data_api),
            (
                "cache_resource",
                cache_resource,
                cache_resource_api,
            ),
        ]
    )
    def test_session_scope_handles_lookup(self, _, cache_decorator, cache_module):
        """A cache should work with session scoping."""

        counter = 0
        curr_session_id: str

        @cache_decorator(scope="session")
        def get_value(val: str) -> str:
            nonlocal counter, curr_session_id
            counter += 1
            return f"{val}-{curr_session_id}-{counter}"

        # Simulate one session.
        curr_session_id = "aaa"
        with patch.object(
            cache_module, "get_session_id_or_throw"
        ) as mock_get_session_id:
            mock_get_session_id.return_value = curr_session_id

            # Validate function is called twice for new args.
            result_a_first = get_value("first")
            assert result_a_first == "first-aaa-1"
            result_a_second = get_value("second")
            assert result_a_second == "second-aaa-2"

            # Validate function is not called again for same args.
            assert result_a_first == get_value("first")
            assert result_a_second == get_value("second")

        # Simulate a second session.
        curr_session_id = "bbbb"
        with patch.object(
            cache_module, "get_session_id_or_throw"
        ) as mock_get_session_id:
            mock_get_session_id.return_value = curr_session_id

            # Validate function is called twice for new args.
            result_b_first = get_value("first")
            assert result_b_first == "first-bbbb-3"
            result_b_second = get_value("second")
            assert result_b_second == "second-bbbb-4"

            # Validate function is not called again for same args.
            assert result_b_first == get_value("first")
            assert result_b_second == get_value("second")

        # Validate the first session still has a cache.
        # Simulate one session.
        curr_session_id = "aaa"
        with patch.object(
            cache_module, "get_session_id_or_throw"
        ) as mock_get_session_id:
            mock_get_session_id.return_value = curr_session_id

            assert result_a_first == get_value("first")
            assert result_a_second == get_value("second")

    @parameterized.expand(
        [
            ("cache_data", cache_data, cache_data_api, clear_session_data_cache),
            (
                "cache_resource",
                cache_resource,
                cache_resource_api,
                clear_session_resource_cache,
            ),
        ]
    )
    def test_session_scope_handles_clear(
        self, _, cache_decorator, cache_module, clear_session_cache
    ):
        """Clearing a single session's scope should work."""
        counter = 0
        curr_session_id: str

        @cache_decorator(scope="session")
        def get_value(val: str) -> str:
            nonlocal counter, curr_session_id
            counter += 1
            return f"{val}-{curr_session_id}-{counter}"

        # Simulate one session.
        curr_session_id = "aaa"
        with patch.object(
            cache_module, "get_session_id_or_throw"
        ) as mock_get_session_id:
            mock_get_session_id.return_value = curr_session_id

            assert get_value("first") == "first-aaa-1"
            assert get_value("second") == "second-aaa-2"

        # Simulate a second session.
        curr_session_id = "bbbb"
        with patch.object(
            cache_module, "get_session_id_or_throw"
        ) as mock_get_session_id:
            mock_get_session_id.return_value = curr_session_id

            result_b_first = get_value("first")
            assert result_b_first == "first-bbbb-3"
            result_b_second = get_value("second")
            assert result_b_second == "second-bbbb-4"

        # Clear the first session, and assert we get new values.
        curr_session_id = "aaa"
        clear_session_cache(curr_session_id)
        with patch.object(
            cache_module, "get_session_id_or_throw"
        ) as mock_get_session_id:
            mock_get_session_id.return_value = curr_session_id

            assert get_value("first") == "first-aaa-5"
            assert get_value("second") == "second-aaa-6"

        # Validate that the second session remained unchanged.
        curr_session_id = "bbbb"
        with patch.object(
            cache_module, "get_session_id_or_throw"
        ) as mock_get_session_id:
            mock_get_session_id.return_value = curr_session_id

            assert result_b_first == get_value("first")
            assert result_b_second == get_value("second")

    @parameterized.expand(
        [
            ("cache_data", cache_data),
            ("cache_resource", cache_resource),
        ]
    )
    def test_bad_scope_raises_exception(self, _, cache_decorator):
        """A bad scope argument should raise an exception."""

        with pytest.raises(StreamlitValueError) as e:

            @cache_decorator(scope="request")
            def get_foo() -> None:
                pass

        e.match(r"Invalid `scope` value")


class CommonCacheTTLTest(unittest.TestCase):
    def setUp(self) -> None:
        # Caching functions rely on an active script run ctx
        add_script_run_ctx(threading.current_thread(), create_mock_script_run_ctx())
        mock_runtime = MagicMock(spec=Runtime)
        mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
        Runtime._instance = mock_runtime

    def tearDown(self):
        cache_data.clear()
        cache_resource.clear()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_ttl(self, _, cache_decorator, timer_patch: Mock):
        """Entries should expire after the given ttl."""
        one_day = 60 * 60 * 24

        # Create 2 cached functions to test that they don't interfere
        # with each other.
        foo_vals = []

        @cache_decorator(ttl=one_day)
        def foo(x):
            foo_vals.append(x)
            return x

        bar_vals = []

        @cache_decorator(ttl=one_day * 2)
        def bar(x):
            bar_vals.append(x)
            return x

        # Store a value at time 0
        timer_patch.return_value = 0
        foo(0)
        bar(0)
        assert foo_vals == [0]
        assert bar_vals == [0]

        # Advance our timer, but not enough to expire our value.
        timer_patch.return_value = one_day * 0.5
        foo(0)
        bar(0)
        assert foo_vals == [0]
        assert bar_vals == [0]

        # Advance our timer enough to expire foo, but not bar.
        timer_patch.return_value = one_day * 1.5
        foo(0)
        bar(0)
        assert foo_vals == [0, 0]
        assert bar_vals == [0]

        # Expire bar. Foo's second value was inserted at time=1.5 days,
        # so it won't expire until time=2.5 days
        timer_patch.return_value = (one_day * 2) + 1
        foo(0)
        bar(0)
        assert foo_vals == [0, 0]
        assert bar_vals == [0, 0]

        # Expire foo for a second time.
        timer_patch.return_value = (one_day * 2.5) + 1
        foo(0)
        bar(0)
        assert foo_vals == [0, 0, 0]
        assert bar_vals == [0, 0]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_ttl_timedelta(self, _, cache_decorator, timer_patch: Mock):
        """Entries should expire after the given ttl."""
        one_day_seconds = 60 * 60 * 24
        one_day_timedelta = timedelta(days=1)
        two_days_timedelta = timedelta(days=2)

        # Create 2 cached functions to test that they don't interfere
        # with each other.
        foo_vals = []

        @cache_decorator(ttl=one_day_timedelta)
        def foo(x):
            foo_vals.append(x)
            return x

        bar_vals = []

        @cache_decorator(ttl=two_days_timedelta)
        def bar(x):
            bar_vals.append(x)
            return x

        # Store a value at time 0
        timer_patch.return_value = 0
        foo(0)
        bar(0)
        assert foo_vals == [0]
        assert bar_vals == [0]

        # Advance our timer, but not enough to expire our value.
        timer_patch.return_value = one_day_seconds * 0.5
        foo(0)
        bar(0)
        assert foo_vals == [0]
        assert bar_vals == [0]

        # Advance our timer enough to expire foo, but not bar.
        timer_patch.return_value = one_day_seconds * 1.5
        foo(0)
        bar(0)
        assert foo_vals == [0, 0]
        assert bar_vals == [0]

        # Expire bar. Foo's second value was inserted at time=1.5 days,
        # so it won't expire until time=2.5 days
        timer_patch.return_value = (one_day_seconds * 2) + 1
        foo(0)
        bar(0)
        assert foo_vals == [0, 0]
        assert bar_vals == [0, 0]

        # Expire foo for a second time.
        timer_patch.return_value = (one_day_seconds * 2.5) + 1
        foo(0)
        bar(0)
        assert foo_vals == [0, 0, 0]
        assert bar_vals == [0, 0]


class CommonCacheThreadingTest(unittest.TestCase):
    # The number of threads to run our tests on
    NUM_THREADS = 50

    def setUp(self):
        mock_runtime = MagicMock(spec=Runtime)
        mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
        Runtime._instance = mock_runtime

    def tearDown(self):
        # Some of these tests reach directly into CALL_STACK data and twiddle it.
        # Reset default values on teardown.

        # Clear caches
        st.cache_data.clear()
        st.cache_resource.clear()

        # And some tests create widgets, and can result in DuplicateWidgetID
        # errors on subsequent runs.
        ctx = script_run_context.get_script_run_ctx()
        if ctx is not None:
            ctx.shared.widget_ids_this_run.clear()
            ctx.shared.widget_user_keys_this_run.clear()

        super().tearDown()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_get_cache(self, _, cache_decorator):
        """Accessing a cached value is safe from multiple threads."""

        cached_func_call_count = [0]

        @cache_decorator
        def foo():
            cached_func_call_count[0] += 1
            return 42

        def call_foo(_: int) -> None:
            assert foo() == 42

        # Call foo from multiple threads and assert no errors.
        call_on_threads(call_foo, self.NUM_THREADS)

        # The cached function should only be called once (see `test_compute_value_only_once`).
        assert cached_func_call_count[0] == 1

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_compute_value_only_once(self, _, cache_decorator):
        """Cached values should be computed only once, even if multiple sessions read from an
        unwarmed cache simultaneously.
        """
        cached_func_call_count = [0]

        @cache_decorator
        def foo():
            assert cached_func_call_count[0] == 0, (
                "A cached value was computed multiple times!"
            )
            cached_func_call_count[0] += 1

            # Sleep to "guarantee" that our other threads try to access the
            # cached data while it's being computed. (The other threads should
            # block on cache computation, so this function should only
            # be called a single time.)
            time.sleep(0.25)
            return 42

        def call_foo(_: int) -> None:
            assert foo() == 42

        call_on_threads(call_foo, num_threads=self.NUM_THREADS, timeout=0.5)

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_contended_wait_can_be_interrupted(self, _, cache_decorator):
        """An abandoned waiter exits without interrupting the cache owner."""
        compute_started = threading.Event()
        release_compute = threading.Event()
        yield_checked = threading.Event()
        call_count = 0
        owner_results: list[int] = []
        waiter_exceptions: list[BaseException] = []

        @cache_decorator(show_spinner=False)
        def get_value() -> int:
            nonlocal call_count
            call_count += 1
            compute_started.set()
            assert release_compute.wait(timeout=5)
            return 42

        owner = threading.Thread(target=lambda: owner_results.append(get_value()))
        add_script_run_ctx(owner, create_mock_script_run_ctx())
        owner.start()
        assert compute_started.wait(timeout=1)

        def cancel_wait() -> None:
            yield_checked.set()
            raise StopException()

        waiter_ctx = create_mock_script_run_ctx()
        waiter_ctx.reset(yield_check=cancel_wait)

        def wait_for_value() -> None:
            try:
                get_value()
            except BaseException as ex:
                waiter_exceptions.append(ex)

        waiter = threading.Thread(target=wait_for_value)
        add_script_run_ctx(waiter, waiter_ctx)
        try:
            with patch.object(cache_utils, "_COMPUTE_LOCK_POLL_SECONDS", 0.01):
                waiter.start()
                assert yield_checked.wait(timeout=1)
                waiter.join(timeout=0.5)
                assert not waiter.is_alive()
        finally:
            release_compute.set()
            owner.join(timeout=1)
            waiter.join(timeout=1)

        assert not owner.is_alive()
        assert owner_results == [42]
        assert len(waiter_exceptions) == 1
        assert isinstance(waiter_exceptions[0], StopException)
        assert get_value() == 42
        assert call_count == 1

    def test_contended_acquire_checks_for_interruption_before_use(self):
        """A waiter checks for interruption after acquiring a contended lock."""
        lock = MagicMock()
        lock.acquire.side_effect = [False, True]
        yield_check = MagicMock(side_effect=StopException)

        with (
            patch.object(cache_utils, "get_run_yield_check", return_value=yield_check),
            pytest.raises(StopException),
            cache_utils._hold_compute_lock(lock),
        ):
            pytest.fail("An interrupted waiter must not use the compute lock")

        assert lock.acquire.call_args_list == [
            call(blocking=False),
            call(timeout=cache_utils._COMPUTE_LOCK_POLL_SECONDS),
        ]
        yield_check.assert_called_once_with()
        lock.release.assert_called_once_with()

    def test_contended_acquire_reuses_yield_check_while_polling(self):
        """A contended waiter reuses one yield check across every polling timeout."""
        lock = MagicMock()
        lock.acquire.side_effect = [False, False, False, True]
        yield_check = MagicMock()

        with (
            patch.object(
                cache_utils, "get_run_yield_check", return_value=yield_check
            ) as get_yield_check,
            cache_utils._hold_compute_lock(lock),
        ):
            pass

        get_yield_check.assert_called_once_with()
        assert lock.acquire.call_args_list == [
            call(blocking=False),
            call(timeout=cache_utils._COMPUTE_LOCK_POLL_SECONDS),
            call(timeout=cache_utils._COMPUTE_LOCK_POLL_SECONDS),
            call(timeout=cache_utils._COMPUTE_LOCK_POLL_SECONDS),
        ]
        assert yield_check.call_count == 3
        lock.release.assert_called_once_with()

    def test_contended_acquire_without_yield_check_blocks_once(self):
        """A waiter without a yield check uses a blocking lock acquisition."""
        lock = MagicMock()
        lock.acquire.side_effect = [False, True]

        with (
            patch.object(cache_utils, "get_run_yield_check", return_value=None),
            cache_utils._hold_compute_lock(lock),
        ):
            pass

        assert lock.acquire.call_args_list == [call(blocking=False), call()]
        lock.release.assert_called_once_with()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_contended_live_waiter_returns_owner_value(self, _, cache_decorator):
        """A live waiter returns the value computed by the cache owner."""
        compute_started = threading.Event()
        release_compute = threading.Event()
        yield_checked = threading.Event()
        call_count = 0
        waiter_results: list[int] = []

        @cache_decorator(show_spinner=False)
        def get_value() -> int:
            nonlocal call_count
            call_count += 1
            compute_started.set()
            assert release_compute.wait(timeout=5)
            return 42

        owner = threading.Thread(target=get_value)
        add_script_run_ctx(owner, create_mock_script_run_ctx())
        owner.start()
        assert compute_started.wait(timeout=1)

        waiter_ctx = create_mock_script_run_ctx()
        waiter_ctx.reset(yield_check=yield_checked.set)
        waiter = threading.Thread(target=lambda: waiter_results.append(get_value()))
        add_script_run_ctx(waiter, waiter_ctx)
        try:
            with patch.object(cache_utils, "_COMPUTE_LOCK_POLL_SECONDS", 0.01):
                waiter.start()
                assert yield_checked.wait(timeout=1)
                assert waiter.is_alive()
                release_compute.set()
                waiter.join(timeout=1)
        finally:
            release_compute.set()
            owner.join(timeout=1)
            waiter.join(timeout=1)

        assert not owner.is_alive()
        assert not waiter.is_alive()
        assert waiter_results == [42]
        assert call_count == 1

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_nested_cache_wait_is_not_interrupted(self, _, cache_decorator):
        """A nested cached call remains protected from run interruption."""
        inner_compute_started = threading.Event()
        outer_compute_started = threading.Event()
        release_inner_compute = threading.Event()
        yield_checked = threading.Event()
        outer_results: list[int] = []
        outer_exceptions: list[BaseException] = []

        @cache_decorator(show_spinner=False)
        def inner() -> int:
            inner_compute_started.set()
            assert release_inner_compute.wait(timeout=5)
            return 42

        @cache_decorator(show_spinner=False)
        def outer() -> int:
            outer_compute_started.set()
            return inner()

        inner_owner = threading.Thread(target=inner)
        add_script_run_ctx(inner_owner, create_mock_script_run_ctx())
        inner_owner.start()
        assert inner_compute_started.wait(timeout=1)

        def interrupt_if_called() -> None:
            yield_checked.set()
            raise StopException()

        outer_ctx = create_mock_script_run_ctx()
        outer_ctx.reset(yield_check=interrupt_if_called)

        def call_outer() -> None:
            try:
                outer_results.append(outer())
            except BaseException as ex:
                outer_exceptions.append(ex)

        outer_waiter = threading.Thread(target=call_outer)
        add_script_run_ctx(outer_waiter, outer_ctx)
        try:
            with patch.object(cache_utils, "_COMPUTE_LOCK_POLL_SECONDS", 0.01):
                outer_waiter.start()
                assert outer_compute_started.wait(timeout=1)
                time.sleep(0.05)
                assert outer_waiter.is_alive()
                assert not yield_checked.is_set()
                release_inner_compute.set()
                outer_waiter.join(timeout=1)
        finally:
            release_inner_compute.set()
            inner_owner.join(timeout=1)
            outer_waiter.join(timeout=1)

        assert not inner_owner.is_alive()
        assert not outer_waiter.is_alive()
        assert outer_exceptions == []
        assert outer_results == [42]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_uncontended_miss_does_not_resolve_yield_check(self, _, cache_decorator):
        """An uncontended miss does not look up or call the run yield check."""
        callback = MagicMock()
        results: list[int] = []

        @cache_decorator(show_spinner=False)
        def get_value() -> int:
            return 42

        ctx = create_mock_script_run_ctx()
        ctx.reset(yield_check=callback)
        worker = threading.Thread(target=lambda: results.append(get_value()))
        add_script_run_ctx(worker, ctx)

        with patch.object(cache_utils, "get_run_yield_check") as get_yield_check:
            worker.start()
            worker.join(timeout=1)

        assert not worker.is_alive()
        assert results == [42]
        get_yield_check.assert_not_called()
        callback.assert_not_called()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_contended_wait_without_script_context_is_not_interrupted(
        self, _, cache_decorator
    ):
        """A waiter without a script context keeps waiting for the owner."""
        compute_started = threading.Event()
        waiter_started = threading.Event()
        release_compute = threading.Event()
        call_count = 0
        waiter_results: list[int] = []

        @cache_decorator(show_spinner=False)
        def get_value() -> int:
            nonlocal call_count
            call_count += 1
            compute_started.set()
            assert release_compute.wait(timeout=5)
            return 42

        owner = threading.Thread(target=get_value)
        add_script_run_ctx(owner, create_mock_script_run_ctx())
        owner.start()
        assert compute_started.wait(timeout=1)

        def wait_for_value() -> None:
            waiter_started.set()
            waiter_results.append(get_value())

        waiter = threading.Thread(target=wait_for_value)
        try:
            with patch.object(cache_utils, "_COMPUTE_LOCK_POLL_SECONDS", 0.01):
                waiter.start()
                assert waiter_started.wait(timeout=1)
                time.sleep(0.05)
                assert waiter.is_alive()
                release_compute.set()
                waiter.join(timeout=1)
        finally:
            release_compute.set()
            owner.join(timeout=1)
            waiter.join(timeout=1)

        assert not owner.is_alive()
        assert not waiter.is_alive()
        assert waiter_results == [42]
        assert call_count == 1

    @parameterized.expand(
        [
            ("cache_data", cache_data, cache_data.clear),
            ("cache_resource", cache_resource, cache_resource.clear),
        ]
    )
    def test_clear_all_caches(self, _, cache_decorator, clear_cache_func):
        """Clearing all caches is safe to call from multiple threads."""

        @cache_decorator
        def foo():
            return 42

        # Populate the cache
        foo()

        def clear_caches(_: int) -> None:
            clear_cache_func()

        # Clear the cache from a bunch of threads and assert no errors.
        call_on_threads(clear_caches, self.NUM_THREADS)

        # Sanity check: ensure we can still call our cached function.
        assert foo() == 42

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    def test_clear_single_cache(self, _, cache_decorator):
        """It's safe to clear a single function cache from multiple threads."""

        @cache_decorator
        def foo():
            return 42

        # Populate the cache
        foo()

        def clear_foo(_: int) -> None:
            foo.clear()

        # Clear it from a bunch of threads and assert no errors.
        call_on_threads(clear_foo, self.NUM_THREADS)

        # Sanity check: ensure we can still call our cached function.
        assert foo() == 42


def test_arrow_replay():
    """Regression test for https://github.com/streamlit/streamlit/issues/6103"""
    at = AppTest.from_file("test_data/arrow_replay.py").run()

    assert not at.exception


# The fresh ttl (in seconds) used across the background-refresh tests. Default
# hard eviction bound is 2*_BG_TTL; individual tests may override the multiplier.
_BG_TTL = 100


class CommonCacheBackgroundRefreshTest(DeltaGeneratorTestCase):
    """Behavior common to refresh_mode="background" on both cache decorators."""

    def tearDown(self):
        cache_data.clear()
        cache_resource.clear()
        # Shut down the shared executor and clear the degradation latch so tests are
        # isolated from one another.
        cache_background_refresh.reset()
        cache_prefetch.reset()
        super().tearDown()

    @staticmethod
    def _sync_submit(task):
        """Run a submitted background-refresh task inline for deterministic tests."""
        task()
        return True

    def _patch_sync_submit(self):
        """Patch the background manager so refreshes run synchronously and succeed."""
        return patch.object(
            cache_background_refresh.get_background_refresh_manager(),
            "submit",
            side_effect=self._sync_submit,
        )

    def _text_deltas(self) -> list[str]:
        return [
            element.text.body
            for element in (
                delta.new_element for delta in self.get_all_deltas_from_queue()
            )
            if element.WhichOneof("type") == "text"
        ]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_fresh_hit_no_refresh(self, _, cache_decorator, timer_patch: Mock):
        """Within the fresh window, a hit returns the cached value and triggers no refresh."""
        call_count = [0]

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
        def foo() -> int:
            call_count[0] += 1
            return call_count[0]

        timer_patch.return_value = 0
        assert foo() == 1

        with self._patch_sync_submit() as submit_mock:
            timer_patch.return_value = _BG_TTL * 0.5
            assert foo() == 1
            assert call_count[0] == 1
            submit_mock.assert_not_called()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_stale_serves_old_then_refreshes(
        self, _, cache_decorator, timer_patch: Mock
    ):
        """In the stale window the old value is served immediately while a refresh updates it."""
        call_count = [0]

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
        def foo() -> int:
            call_count[0] += 1
            return call_count[0]

        timer_patch.return_value = 0
        assert foo() == 1

        with self._patch_sync_submit() as submit_mock:
            timer_patch.return_value = _BG_TTL * 1.5
            # The stale value is served immediately (not the refreshed one).
            assert foo() == 1
            submit_mock.assert_called_once()

        # The background refresh recomputed a new value and reset the freshness clock.
        assert call_count[0] == 2
        timer_patch.return_value = _BG_TTL * 1.5
        assert foo() == 2
        assert call_count[0] == 2

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_refresh_finishing_after_stale_read_is_not_repeated(
        self, _: str, cache_decorator: Any, timer_patch: Mock
    ) -> None:
        """A caller whose stale read raced a finished refresh doesn't refresh again."""
        call_count = [0]

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
        def foo() -> int:
            call_count[0] += 1
            return call_count[0]

        timer_patch.return_value = 0
        assert foo() == 1

        original_in_refresh_cooldown = cache_utils.Cache.in_refresh_cooldown
        raced = [False]

        def refresh_finishes_after_read(cache: Any, value_key: str) -> bool:
            # Runs after the outer caller read the stale entry but before it tries
            # the refresh lock: another caller's refresh starts and finishes here.
            if not raced[0]:
                raced[0] = True
                assert foo() == 1
            return original_in_refresh_cooldown(cache, value_key)

        with (
            self._patch_sync_submit() as submit_mock,
            patch.object(
                cache_utils.Cache,
                "in_refresh_cooldown",
                autospec=True,
                side_effect=refresh_finishes_after_read,
            ),
        ):
            timer_patch.return_value = _BG_TTL * 1.5
            assert foo() == 1
            submit_mock.assert_called_once()
            assert call_count[0] == 2
            assert foo() == 2

            # The next stale window still refreshes.
            timer_patch.return_value = _BG_TTL * 3
            assert foo() == 2
            assert submit_mock.call_count == 2
            assert call_count[0] == 3

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_background_refresh_rejects_awaitable(
        self, _, cache_decorator, timer_patch: Mock
    ):
        """Streamlit closes the rejected coroutine, serves stale data, and starts cooldown."""
        call_count = [0]
        created_coroutines: list[Any] = []

        async def operation() -> int:
            return 42

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
        def foo() -> Any:
            call_count[0] += 1
            if call_count[0] == 1:
                return 1
            coroutine = operation()
            created_coroutines.append(coroutine)
            return coroutine

        timer_patch.return_value = 0
        assert foo() == 1

        with (
            self._patch_sync_submit(),
            patch.object(_LOGGER, "warning") as warning_mock,
        ):
            timer_patch.return_value = _BG_TTL * 1.5
            assert foo() == 1

        assert call_count[0] == 2
        assert len(created_coroutines) == 1
        assert inspect.getcoroutinestate(created_coroutines[0]) == inspect.CORO_CLOSED
        assert isinstance(
            warning_mock.call_args.args[2], CachedFunctionReturnedAwaitableError
        )
        timer_patch.return_value = _BG_TTL * 1.5
        assert foo() == 1
        assert call_count[0] == 2

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_hard_expiry_blocks_foreground(self, _, cache_decorator, timer_patch: Mock):
        """Past the default 2*ttl hard bound, the call blocks and recomputes."""
        call_count = [0]

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
        def foo() -> int:
            call_count[0] += 1
            return call_count[0]

        timer_patch.return_value = 0
        assert foo() == 1

        with self._patch_sync_submit() as submit_mock:
            timer_patch.return_value = _BG_TTL * 2 + 1
            # Recomputed in the foreground, returning the new value directly.
            assert foo() == 2
            # A hard miss is not a stale serve, so no background refresh is triggered.
            submit_mock.assert_not_called()

        assert call_count[0] == 2

    @parameterized.expand(
        [
            ("cache_data_widen", cache_data, 4.0, _BG_TTL * 2.5, _BG_TTL * 4 + 1),
            (
                "cache_resource_widen",
                cache_resource,
                4.0,
                _BG_TTL * 2.5,
                _BG_TTL * 4 + 1,
            ),
            ("cache_data_shorten", cache_data, 1.5, _BG_TTL * 1.25, _BG_TTL * 1.75),
            (
                "cache_resource_shorten",
                cache_resource,
                1.5,
                _BG_TTL * 1.25,
                _BG_TTL * 1.75,
            ),
        ]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_configured_multiplier_sets_hard_expiry(
        self,
        _name: str,
        cache_decorator: Any,
        multiplier: float,
        stale_at: float,
        expired_at: float,
        timer_patch: Mock,
    ) -> None:
        """The configured multiplier sets when a stale value is served vs hard-expired."""
        call_count = [0]

        with patch_config_options(
            {"runner.cacheBackgroundRefreshTTLMultiplier": multiplier}
        ):

            @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
            def foo() -> int:
                call_count[0] += 1
                return call_count[0]

            timer_patch.return_value = 0
            assert foo() == 1

            # Fail the refresh so the stale value stays until hard expiry.
            with patch.object(
                cache_background_refresh.get_background_refresh_manager(),
                "submit",
                return_value=False,
            ) as submit_mock:
                timer_patch.return_value = stale_at
                assert foo() == 1
                submit_mock.assert_called_once()
                assert call_count[0] == 1

                submit_mock.reset_mock()
                timer_patch.return_value = expired_at
                assert foo() == 2
                submit_mock.assert_not_called()

        assert call_count[0] == 2

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_refresh_deduplicated(self, _, cache_decorator, timer_patch: Mock):
        """Only one background refresh is scheduled per key while one is already in flight."""
        call_count = [0]

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
        def foo() -> int:
            call_count[0] += 1
            return call_count[0]

        timer_patch.return_value = 0
        assert foo() == 1

        captured: list = []

        def capture_submit(task):
            # Capture but don't run: the per-key compute lock stays held, simulating an
            # in-flight refresh.
            captured.append(task)
            return True

        with patch.object(
            cache_background_refresh.get_background_refresh_manager(),
            "submit",
            side_effect=capture_submit,
        ):
            timer_patch.return_value = _BG_TTL * 1.5
            assert foo() == 1
            # A second stale access while the first refresh is "in flight" is deduped.
            assert foo() == 1
            assert len(captured) == 1

        # Running the captured refresh releases the lock and updates the value.
        captured[0]()
        assert call_count[0] == 2
        timer_patch.return_value = _BG_TTL * 1.5
        assert foo() == 2

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_refresh_failure_cooldown(self, _, cache_decorator, timer_patch: Mock):
        """A failed refresh keeps serving stale, logs, and applies a per-key retry cooldown."""
        # Use a long ttl so the 60s failure cooldown fits inside the stale window.
        ttl = 1000
        call_count = [0]
        should_fail = [False]

        @cache_decorator(ttl=ttl, refresh_mode="background", show_spinner=False)
        def foo() -> int:
            call_count[0] += 1
            if should_fail[0]:
                raise RuntimeError("boom")
            return call_count[0]

        timer_patch.return_value = 0
        assert foo() == 1
        should_fail[0] = True

        # First stale access: the refresh runs and fails; the stale value is still served.
        with self._patch_sync_submit():
            timer_patch.return_value = ttl * 1.5
            assert foo() == 1
        assert call_count[0] == 2

        # Within the cooldown window, no new refresh is triggered.
        with patch.object(
            cache_background_refresh.get_background_refresh_manager(), "submit"
        ) as submit_mock:
            timer_patch.return_value = ttl * 1.5 + 30
            assert foo() == 1
            submit_mock.assert_not_called()
        assert call_count[0] == 2

        # After the cooldown elapses, the refresh is retried and now succeeds.
        should_fail[0] = False
        with self._patch_sync_submit():
            timer_patch.return_value = ttl * 1.5 + 61
            assert foo() == 1
        assert call_count[0] == 3
        timer_patch.return_value = ttl * 1.5 + 61
        assert foo() == 3

    def _patch_threaded_submit(self):
        """Run each refresh on a separate thread with no script run context, and wait."""

        def submit(task):
            worker = threading.Thread(target=task)
            worker.start()
            worker.join()
            return True

        return patch.object(
            cache_background_refresh.get_background_refresh_manager(),
            "submit",
            side_effect=submit,
        )

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_session_scoped_refresh_runs_with_session_identity(
        self, _, cache_decorator, timer_patch: Mock
    ):
        """A session-scoped refresh can read a nested session cache and ``st.user``."""
        seen: list[tuple[int, dict[str, Any]]] = []

        @cache_data(scope="session", show_spinner=False)
        def inner() -> int:
            return 42

        @cache_decorator(
            ttl=_BG_TTL, refresh_mode="background", scope="session", show_spinner=False
        )
        def outer() -> int:
            seen.append((inner(), dict(st.user)))
            return len(seen)

        timer_patch.return_value = 0
        assert outer() == 1

        with self._patch_threaded_submit():
            timer_patch.return_value = _BG_TTL * 1.5
            assert outer() == 1
        assert outer() == 2
        # The worker saw the same session cache and user info as the script thread.
        assert seen[1] == seen[0]

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_global_refresh_runs_without_identity(
        self, _, cache_decorator, timer_patch: Mock
    ):
        """A global refresh stays context-free."""
        seen: list[object] = []

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
        def foo() -> int:
            seen.append(script_run_context.get_session_identity())
            return len(seen)

        timer_patch.return_value = 0
        assert foo() == 1
        with self._patch_threaded_submit():
            timer_patch.return_value = _BG_TTL * 1.5
            foo()

        assert seen[0] is not None
        assert seen[1] is None

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_session_state_fails_session_scoped_refresh(
        self, _, cache_decorator, timer_patch: Mock
    ):
        """Reading session state fails the refresh and starts the cooldown."""
        ttl = 1000
        call_count = [0]

        @cache_decorator(
            ttl=ttl, refresh_mode="background", scope="session", show_spinner=False
        )
        def foo() -> int:
            call_count[0] += 1
            if call_count[0] > 1:
                st.session_state.get("account")
            return call_count[0]

        timer_patch.return_value = 0
        assert foo() == 1

        with (
            self._patch_threaded_submit(),
            patch.object(_LOGGER, "warning") as warning_mock,
        ):
            timer_patch.return_value = ttl * 1.5
            assert foo() == 1
        assert call_count[0] == 2
        logged_exception = warning_mock.call_args.args[-1]
        assert logged_exception.error_id == "unavailable-in-background-work"

        with patch.object(
            cache_background_refresh.get_background_refresh_manager(), "submit"
        ) as submit_mock:
            timer_patch.return_value = ttl * 1.5 + 30
            assert foo() == 1
            submit_mock.assert_not_called()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_orphan_refresh_discarded_after_clear(
        self, _, cache_decorator, timer_patch: Mock
    ):
        """A refresh completing after a full cache clear is discarded, not written back."""
        call_count = [0]

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
        def foo() -> int:
            call_count[0] += 1
            return call_count[0]

        timer_patch.return_value = 0
        assert foo() == 1

        captured: list = []

        def capture_submit(task):
            captured.append(task)
            return True

        with patch.object(
            cache_background_refresh.get_background_refresh_manager(),
            "submit",
            side_effect=capture_submit,
        ):
            timer_patch.return_value = _BG_TTL * 1.5
            assert foo() == 1
            assert len(captured) == 1

        # Clear the whole cache before the in-flight refresh writes back.
        foo.clear()

        # The refresh computes a value, but it must be discarded (generation changed /
        # entry gone), so it never repopulates the cleared cache.
        captured[0]()
        assert call_count[0] == 2

        # The next access is a normal miss that recomputes from scratch (not the
        # discarded refresh value).
        timer_patch.return_value = _BG_TTL * 1.5
        assert foo() == 3

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_orphan_refresh_discarded_after_per_key_clear(
        self, _, cache_decorator, timer_patch: Mock
    ):
        """A refresh finishing after a per-key clear + recompute must not clobber the fresh value.

        Unlike a whole-cache clear, ``func.clear(*args)`` does not bump the cache
        generation, so this guards the per-key epoch path specifically.
        """
        call_count = [0]

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
        def foo(_arg: int) -> int:
            call_count[0] += 1
            return call_count[0]

        timer_patch.return_value = 0
        assert foo(1) == 1

        captured: list = []

        def capture_submit(task):
            captured.append(task)
            return True

        with patch.object(
            cache_background_refresh.get_background_refresh_manager(),
            "submit",
            side_effect=capture_submit,
        ):
            timer_patch.return_value = _BG_TTL * 1.5
            # Stale serve schedules a refresh that stays "in flight" (not run yet).
            assert foo(1) == 1
            assert len(captured) == 1

        # Clear just this key and recompute it in the foreground before the in-flight
        # refresh writes back.
        foo.clear(1)
        timer_patch.return_value = _BG_TTL * 1.5
        assert foo(1) == 2

        # The older in-flight refresh now completes: it computes a value but must be
        # discarded because the key was individually cleared since it was triggered.
        captured[0]()
        assert call_count[0] == 3

        # The freshly recomputed value survives; the stale refresh did not clobber it.
        timer_patch.return_value = _BG_TTL * 1.5
        assert foo(1) == 2

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_foreground_recompute_clears_failure_cooldown(
        self, _, cache_decorator, timer_patch: Mock
    ):
        """A successful foreground recompute clears a prior refresh-failure cooldown.

        Covers "failed refresh -> hard expiry -> foreground recompute -> later stale
        window": the later stale window must refresh again rather than stay stuck on the
        old cooldown.
        """
        # A short ttl so the whole cycle stays well within the 60s failure cooldown.
        ttl = 10
        call_count = [0]
        should_fail = [False]

        @cache_decorator(ttl=ttl, refresh_mode="background", show_spinner=False)
        def foo() -> int:
            call_count[0] += 1
            if should_fail[0]:
                raise RuntimeError("boom")
            return call_count[0]

        timer_patch.return_value = 0
        assert foo() == 1

        # A stale access triggers a refresh that fails, arming the 60s cooldown.
        should_fail[0] = True
        with self._patch_sync_submit():
            timer_patch.return_value = ttl * 1.5
            assert foo() == 1
        assert call_count[0] == 2

        # The entry hard-expires (>= 2*ttl) and a foreground recompute succeeds; this
        # must clear the still-active failure cooldown.
        should_fail[0] = False
        timer_patch.return_value = ttl * 2 + 1
        assert foo() == 3

        # A later stale window (still within 60s of the failure) now triggers a
        # background refresh again, proving the cooldown was cleared.
        with self._patch_sync_submit() as submit_mock:
            timer_patch.return_value = ttl * 2 + 1 + ttl * 1.5
            assert foo() == 3
            submit_mock.assert_called_once()
        assert call_count[0] == 4

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_no_spinner_on_stale_serve(self, _, cache_decorator, timer_patch: Mock):
        """A stale serve returns immediately without showing a spinner."""

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background")
        def foo() -> int:
            return 1

        timer_patch.return_value = 0
        foo()
        # A foreground miss shows the spinner; clear it before the stale serve.
        assert not self.forward_msg_queue.is_empty()
        self.clear_queue()

        with self._patch_sync_submit():
            timer_patch.return_value = _BG_TTL * 1.5
            foo()

        assert self.forward_msg_queue.is_empty()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_no_replay_and_warning_on_display(
        self, _, cache_decorator, timer_patch: Mock
    ):
        """Display output renders on the miss (with a warning) but is not replayed on hits."""
        call_count = [0]

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
        def foo() -> int:
            call_count[0] += 1
            st.text("hello")
            return call_count[0]

        with patch.object(st, "exception") as mock_exception:
            timer_patch.return_value = 0
            with self.assertLogs(_LOGGER) as logs:
                assert foo() == 1
            # Display output renders live during the actual miss.
            assert self._text_deltas() == ["hello"]
            # A warning is emitted about background-mode display commands.
            mock_exception.assert_called_once()
            assert isinstance(
                mock_exception.call_args[0][0],
                CachedStFunctionInBackgroundModeWarning,
            )
            assert 'refresh_mode="background"' in logs.records[0].getMessage()
            assert logs.records[0].stack_info is not None

            mock_exception.reset_mock()
            self.clear_queue()

            # A fresh hit does not replay the cached display output and does not warn.
            timer_patch.return_value = _BG_TTL * 0.5
            assert foo() == 1
            assert self._text_deltas() == []
            mock_exception.assert_not_called()

    @parameterized.expand(
        [("cache_data", cache_data), ("cache_resource", cache_resource)]
    )
    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_real_thread_refresh(self, _, cache_decorator, timer_patch: Mock):
        """A stale access triggers a real background-thread refresh that updates the entry."""
        call_count = [0]

        @cache_decorator(ttl=_BG_TTL, refresh_mode="background", show_spinner=False)
        def foo() -> int:
            call_count[0] += 1
            return call_count[0]

        timer_patch.return_value = 0
        assert foo() == 1

        timer_patch.return_value = _BG_TTL * 1.5
        # First stale access serves the old value and schedules a real refresh thread.
        assert foo() == 1

        # Poll until the background refresh completes and the entry becomes fresh again.
        deadline = time.time() + 5
        result = foo()
        while result != 2 and time.time() < deadline:
            time.sleep(0.01)
            result = foo()

        assert result == 2
        assert call_count[0] == 2


_CACHE_HIT_BENCHMARK_ROWS = (10_000, 100_000, 1_000_000)

_CACHE_HIT_BENCHMARK_PARAMS = [
    (f"{name}_{num_rows}_rows", cache_decorator, num_rows)
    for name, cache_decorator in (
        ("cache_data", cache_data),
        ("cache_resource", cache_resource),
    )
    for num_rows in _CACHE_HIT_BENCHMARK_ROWS
]


def _make_mixed_dataframe(num_rows: int) -> pd.DataFrame:
    """Create a DataFrame with integer, float, string, datetime and bool columns."""
    rng = np.random.default_rng(seed=0)
    return pd.DataFrame(
        {
            "id": np.arange(num_rows),
            "value": rng.random(num_rows),
            "label": [f"item-{i}" for i in range(num_rows)],
            "timestamp": pd.date_range("2026-01-01", periods=num_rows, freq="s"),
            "flag": rng.random(num_rows) > 0.5,
        }
    )


class CacheHitPerformanceTest(DeltaGeneratorTestCase):
    """Benchmarks for calls to cached functions that hit the cache.

    Each benchmark primes the cache first, so every timed call is a hit. Benchmarks
    are grouped by DataFrame row count so that st.cache_data and st.cache_resource
    appear side by side.
    """

    def tearDown(self) -> None:
        st.cache_data.clear()
        st.cache_resource.clear()
        super().tearDown()

    @parameterized.expand(_CACHE_HIT_BENCHMARK_PARAMS)
    @pytest.mark.usefixtures("benchmark")
    def test_cache_hit_without_args_performance(
        self, _: str, cache_decorator: Callable[..., Any], num_rows: int
    ) -> None:
        """A hit on a function without arguments that returns a DataFrame."""
        df = _make_mixed_dataframe(num_rows)
        call_count = [0]

        @cache_decorator
        def load_data() -> pd.DataFrame:
            call_count[0] += 1
            return df

        load_data()

        self.benchmark.group = f"cache hit, {num_rows} rows"
        result = self.benchmark(load_data)
        assert len(result) == num_rows
        assert call_count[0] == 1

    @parameterized.expand(_CACHE_HIT_BENCHMARK_PARAMS)
    @pytest.mark.usefixtures("benchmark")
    def test_cache_hit_with_dataframe_arg_performance(
        self, _: str, cache_decorator: Callable[..., Any], num_rows: int
    ) -> None:
        """A hit on a function whose DataFrame and scalar arguments get hashed."""
        source_df = _make_mixed_dataframe(num_rows)
        call_count = [0]

        @cache_decorator
        def filter_data(df: pd.DataFrame, min_value: float) -> pd.DataFrame:
            call_count[0] += 1
            return df[df["value"] >= min_value]

        filter_data(source_df, 0.0)

        self.benchmark.group = f"cache hit, {num_rows} rows"
        result = self.benchmark(filter_data, source_df, 0.0)
        assert len(result) == num_rows
        assert call_count[0] == 1

    @parameterized.expand(
        [(f"{num_rows}_rows", num_rows) for num_rows in _CACHE_HIT_BENCHMARK_ROWS]
    )
    @pytest.mark.usefixtures("benchmark")
    def test_cache_data_hit_with_element_replay_performance(
        self, _: str, num_rows: int
    ) -> None:
        """A hit on a function that draws its result with st.dataframe.

        Above the lazy-loading row threshold, st.dataframe stores only the first
        page of rows in its message, so sizes above the threshold replay a smaller
        message than the eager sizes.
        """
        df = _make_mixed_dataframe(num_rows)
        call_count = [0]

        @st.cache_data
        def load_and_show_data() -> pd.DataFrame:
            call_count[0] += 1
            st.dataframe(df)
            return df

        load_and_show_data()

        self.benchmark.group = f"cache hit, {num_rows} rows"
        # Clearing the queue between rounds keeps replayed elements from piling
        # up in memory.
        result = self.benchmark.pedantic(
            load_and_show_data, setup=self.clear_queue, rounds=50, warmup_rounds=1
        )
        assert len(result) == num_rows
        assert len(self.get_all_deltas_from_queue()) == 1
        assert call_count[0] == 1
