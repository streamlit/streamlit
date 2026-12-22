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

"""st.cache_data unit tests."""

from __future__ import annotations

import contextvars
import logging
import os
import pickle
import re
import threading
import unittest
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, Mock, mock_open, patch

import numpy as np
import pytest
from parameterized import parameterized

import streamlit as st
from streamlit import file_util
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitIncompatibleParametersError,
    StreamlitMissingRequiredParameterError,
    StreamlitValueError,
)
from streamlit.proto.Text_pb2 import Text as TextProto
from streamlit.runtime import Runtime
from streamlit.runtime.caching import (
    cache_background_refresh,
    cache_prefetch,
    cache_utils,
    cached_message_replay,
)
from streamlit.runtime.caching.cache_data_api import (
    DataCache,
    _data_caches,
    clear_session_cache,
    get_data_cache_stats_provider,
)
from streamlit.runtime.caching.cache_errors import CacheError, CacheKeyNotFoundError
from streamlit.runtime.caching.cached_message_replay import (
    CachedResult,
    ElementMsgData,
)
from streamlit.runtime.caching.global_cache_budget import GlobalCacheBudget
from streamlit.runtime.caching.hashing import UserHashError
from streamlit.runtime.caching.storage import (
    CacheStorage,
    CacheStorageContext,
    CacheStorageManager,
)
from streamlit.runtime.caching.storage.cache_storage_protocol import (
    CacheStorageError,
    InvalidCacheStorageContextError,
)
from streamlit.runtime.caching.storage.dummy_cache_storage import (
    DummyCacheStorage,
    MemoryCacheStorageManager,
)
from streamlit.runtime.caching.storage.local_disk_cache_storage import (
    LocalDiskCacheStorageManager,
    get_cache_folder_path,
)
from streamlit.runtime.scriptrunner import add_script_run_ctx
from streamlit.runtime.stats import CACHE_MEMORY_FAMILY, CacheStat
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.element_mocks import (
    ELEMENT_PRODUCER,
    NON_WIDGET_ELEMENTS,
    WIDGET_ELEMENTS,
)
from tests.streamlit.runtime.caching.common_cache_test import (
    as_cached_result as _as_cached_result,
)
from tests.testutil import create_mock_script_run_ctx, patch_config_options

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


def as_cached_result(value: Any) -> CachedResult:
    return _as_cached_result(value)


class _Unpicklable:
    """Value whose pickle serialization always fails with PicklingError."""

    def __getstate__(self) -> object:
        raise pickle.PicklingError("intentionally unpicklable")


def as_replay_test_data() -> CachedResult:
    """Creates cached results for a function that returned 1
    and executed `st.text(1)`.
    """
    return CachedResult(
        1,
        [ElementMsgData("text", TextProto(body="1"), st._main._id, "")],
        st._main._id,
        st.sidebar._id,
    )


class CacheDataTest(unittest.TestCase):
    def setUp(self) -> None:
        # Caching functions rely on an active script run ctx
        add_script_run_ctx(threading.current_thread(), create_mock_script_run_ctx())
        mock_runtime = MagicMock(spec=Runtime)
        mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
        Runtime._instance = mock_runtime

    def tearDown(self):
        # Some of these tests reach directly into _cache_info and twiddle it.
        # Reset default values on teardown.
        st.cache_data.clear()

    def test_cache_drop_paths_unregister_global_budget_storage(self) -> None:
        """Replacement, session clear, and clear-all remove accounted bytes."""
        budget = GlobalCacheBudget(max_bytes=1_000_000)
        common = {
            "persist": None,
            "max_entries": None,
            "ttl": None,
            "display_name": "budgeted",
        }

        with patch(
            "streamlit.runtime.caching.storage."
            "in_memory_cache_storage_wrapper.get_global_cache_budget",
            return_value=budget,
        ):
            original = _data_caches.get_cache(key="replace", **common)
            original.write_result("value", 1, [])
            assert budget.total_bytes > 0

            replacement = _data_caches.get_cache(
                key="replace", max_size_bytes=1024, **common
            )
            assert budget.total_bytes == 0
            replacement.write_result("value", 2, [])
            assert budget.total_bytes > 0

            with patch(
                "streamlit.runtime.caching.cache_data_api.get_session_id_or_throw",
                return_value="session",
            ):
                session_cache = _data_caches.get_cache(
                    key="session", scope="session", **common
                )
            session_cache.write_result("value", 3, [])
            before_session_clear = budget.total_bytes
            clear_session_cache("session")
            assert 0 < budget.total_bytes < before_session_clear

            _data_caches.clear_all()
            assert budget.total_bytes == 0

    def test_session_clear_continues_cleanup_after_cache_clear_error(self) -> None:
        """A failed cache clear does not leak any session storage registrations."""
        budget = GlobalCacheBudget(max_bytes=1_000_000)
        common = {
            "persist": None,
            "max_entries": None,
            "ttl": None,
            "display_name": "budgeted",
            "scope": "session",
        }

        with (
            patch(
                "streamlit.runtime.caching.storage."
                "in_memory_cache_storage_wrapper.get_global_cache_budget",
                return_value=budget,
            ),
            patch(
                "streamlit.runtime.caching.cache_data_api.get_session_id_or_throw",
                return_value="session",
            ),
        ):
            first = _data_caches.get_cache(key="first", **common)
            second = _data_caches.get_cache(key="second", **common)
            first.write_result("value", 1, [])
            second.write_result("value", 2, [])

            with (
                patch.object(first, "clear", side_effect=RuntimeError("clear failed")),
                patch.object(
                    first.storage, "close", wraps=first.storage.close
                ) as first_close,
                patch.object(
                    second.storage, "close", wraps=second.storage.close
                ) as second_close,
                pytest.raises(RuntimeError, match="clear failed"),
            ):
                clear_session_cache("session")

        first_close.assert_called_once()
        second_close.assert_called_once()
        assert budget.total_bytes == 0

    def test_clear_all_continues_cleanup_after_manager_error(self) -> None:
        """A failed manager clear still closes caches and detaches the registry."""
        budget = GlobalCacheBudget(max_bytes=1_000_000)
        common = {
            "persist": None,
            "max_entries": None,
            "ttl": None,
            "display_name": "budgeted",
        }

        with patch(
            "streamlit.runtime.caching.storage."
            "in_memory_cache_storage_wrapper.get_global_cache_budget",
            return_value=budget,
        ):
            first = _data_caches.get_cache(key="first", **common)
            second = _data_caches.get_cache(key="second", **common)
            first.write_result("value", 1, [])
            second.write_result("value", 2, [])

            with (
                patch.object(
                    Runtime.instance().cache_storage_manager,
                    "clear_all",
                    side_effect=RuntimeError("manager failed"),
                ),
                patch.object(
                    first.storage, "close", wraps=first.storage.close
                ) as first_close,
                patch.object(
                    second.storage, "close", wraps=second.storage.close
                ) as second_close,
                pytest.raises(RuntimeError, match="manager failed"),
            ):
                _data_caches.clear_all()

            replacement = _data_caches.get_cache(key="first", **common)

        first_close.assert_called_once()
        second_close.assert_called_once()
        assert replacement is not first
        assert budget.total_bytes == 0

    def test_clear_all_continues_cleanup_after_storage_close_error(self) -> None:
        """A failed storage close does not skip later storage cleanup."""
        budget = GlobalCacheBudget(max_bytes=1_000_000)
        common = {
            "persist": None,
            "max_entries": None,
            "ttl": None,
            "display_name": "budgeted",
        }

        with patch(
            "streamlit.runtime.caching.storage."
            "in_memory_cache_storage_wrapper.get_global_cache_budget",
            return_value=budget,
        ):
            first = _data_caches.get_cache(key="first", **common)
            second = _data_caches.get_cache(key="second", **common)
            first.write_result("value", 1, [])
            second.write_result("value", 2, [])
            original_first_close = first.storage.close

            def fail_after_first_close() -> None:
                original_first_close()
                raise RuntimeError("close failed")

            with (
                patch.object(first.storage, "close", fail_after_first_close),
                patch.object(
                    second.storage, "close", wraps=second.storage.close
                ) as second_close,
                pytest.raises(RuntimeError, match="close failed"),
            ):
                _data_caches.clear_all()

        second_close.assert_called_once()
        assert budget.total_bytes == 0

    @patch.object(st, "exception")
    def test_mutate_return(self, exception):
        """Mutating a memoized return value is legal, and *won't* affect
        future accessors of the data."""

        @st.cache_data
        def f():
            return [0, 1]

        r1 = f()

        r1[0] = 1

        r2 = f()

        exception.assert_not_called()

        assert r1 == [1, 1]
        assert r2 == [0, 1]

    def test_cached_member_function_with_hash_func(self):
        """@st.cache_data can be applied to class member functions
        with corresponding hash_func.
        """

        class TestClass:
            @st.cache_data(
                hash_funcs={
                    "tests.streamlit.runtime.caching.cache_data_api_test."
                    "CacheDataTest.test_cached_member_function_with_hash_func."
                    "<locals>.TestClass": id
                }
            )
            def member_func(self):
                return "member func!"

            @classmethod
            @st.cache_data
            def class_method(cls):
                return "class method!"

            @staticmethod
            @st.cache_data
            def static_method():
                return "static method!"

        obj = TestClass()
        assert obj.member_func() == "member func!"
        assert obj.class_method() == "class method!"
        assert obj.static_method() == "static method!"

    def test_function_name_does_not_use_hashfuncs(self):
        """Hash funcs should only be used on arguments to a function,
        and not when computing the key for a function's unique MemCache.
        """

        str_hash_func = Mock(return_value=None)

        @st.cache_data(hash_funcs={str: str_hash_func})
        def foo(string_arg):
            return []

        # If our str hash_func is called multiple times, it's probably because
        # it's being used to compute the function's function_key (as opposed to
        # the value_key). It should only be used to compute the value_key!
        foo("ahoy")
        str_hash_func.assert_called_once_with("ahoy")

    def test_user_hash_error(self):
        class MyObj:
            # we specify __repr__ here, to avoid `MyObj object at 0x1347a3f70`
            # in error message
            def __repr__(self):
                return "MyObj class"

        def bad_hash_func(x):
            x += 10  # Throws a TypeError since x has type MyObj.
            return x

        @st.cache_data(hash_funcs={MyObj: bad_hash_func})
        def user_hash_error_func(x):
            pass

        with pytest.raises(UserHashError) as ctx:
            my_obj = MyObj()
            user_hash_error_func(my_obj)

        expected_message = """unsupported operand type(s) for +=: 'MyObj' and 'int'

This error is likely due to a bug in `bad_hash_func()`, which is a
user-defined hash function that was passed into the `@st.cache_data` decorator of
`user_hash_error_func()`.

`bad_hash_func()` failed when hashing an object of type
`tests.streamlit.runtime.caching.cache_data_api_test.CacheDataTest.test_user_hash_error.<locals>.MyObj`.  If you don't know where that object is coming from,
try looking at the hash chain below for an object that you do recognize, then
pass that to `hash_funcs` instead:

```
Object of type tests.streamlit.runtime.caching.cache_data_api_test.CacheDataTest.test_user_hash_error.<locals>.MyObj: MyObj class
```

If you think this is actually a Streamlit bug, please
[file a bug report here](https://github.com/streamlit/streamlit/issues/new/choose)."""  # noqa: E501
        assert str(ctx.value) == expected_message

    def test_cached_st_function_clear_args(self):
        self.x = 0

        @st.cache_data()
        def foo(y):
            self.x += y
            return self.x

        assert foo(1) == 1
        foo.clear(2)
        assert foo(1) == 1
        foo.clear(1)
        assert foo(1) == 2

    def test_cached_class_method_clear_args(self):
        self.x = 0

        class ExampleClass:
            @st.cache_data
            def foo(_self, y):
                self.x += y
                return self.x

        example_instance = ExampleClass()
        # Calling method foo produces the side effect of incrementing self.x
        # and returning it as the result.

        # calling foo(1) should return 1
        assert example_instance.foo(1) == 1
        # calling foo.clear(2) should clear the cache for the argument 2,
        # and keep the cache for the argument 1, therefore calling foo(1) should return
        # cached value 1
        example_instance.foo.clear(2)
        assert example_instance.foo(1) == 1
        # calling foo.clear(1) should clear the cache for the argument 1,
        # therefore calling foo(1) should return the new value 2
        example_instance.foo.clear(1)
        assert example_instance.foo(1) == 2

        # Try the same with a keyword argument:
        example_instance.foo.clear(y=1)
        assert example_instance.foo(1) == 3

    def test_cached_class_method_clear(self):
        self.x = 0

        class ExampleClass:
            @st.cache_data
            def foo(_self, y):
                self.x += y
                return self.x

        example_instance = ExampleClass()
        # Calling method foo produces the side effect of incrementing self.x
        # and returning it as the result.

        # calling foo(1) should return 1
        assert example_instance.foo(1) == 1
        example_instance.foo.clear()
        # calling foo.clear() should clear all cached values:
        # So the call to foo() should return the new value 2
        assert example_instance.foo(1) == 2

    def test_max_size_evicts_by_serialized_bytes(self) -> None:
        """A per-function byte limit evicts entries by serialized size."""
        executions: dict[str, int] = {}

        @st.cache_data(max_size="1MiB")
        def foo(key: str) -> bytes:
            executions[key] = executions.get(key, 0) + 1
            return bytes(400_000)

        foo("a")
        foo("b")
        foo("a")
        foo("c")
        foo("a")
        foo("b")

        assert executions == {"a": 1, "b": 2, "c": 1}

    def test_oversized_value_remains_cached(self) -> None:
        """A single value larger than max_size remains cached."""
        executions = 0

        @st.cache_data(max_size=1)
        def foo() -> bytes:
            nonlocal executions
            executions += 1
            return bytes(100)

        assert foo() == bytes(100)
        assert foo() == bytes(100)
        assert executions == 1

    def test_numpy_integer_max_size(self) -> None:
        """A NumPy integer is accepted as a max_size byte count."""

        @st.cache_data(max_size=np.int64(1024))  # type: ignore[arg-type]
        def foo() -> int:
            return 1

        assert foo() == 1

    def test_cache_recreated_when_max_size_changes(self) -> None:
        """A changed max_size replaces the previous function cache."""
        common_kwargs = {
            "key": "max_size_change",
            "persist": None,
            "max_entries": None,
            "ttl": None,
            "display_name": "max_size_change",
        }
        with self.assertLogs(
            "streamlit.runtime.caching.cache_data_api", level=logging.DEBUG
        ) as logs:
            first = _data_caches.get_cache(**common_kwargs, max_size_bytes=100)
            second = _data_caches.get_cache(**common_kwargs, max_size_bytes=200)

        assert second is not first
        assert first.is_active is False
        output = "\n".join(logs.output)
        assert "max_size_bytes=100" in output
        assert "max_size_bytes=200" in output

    def test_max_size_is_propagated_to_custom_storage_manager(self) -> None:
        """Custom storage managers receive the parsed limit during validation and use."""
        manager = RecordingMaxSizeStorageManager()
        Runtime._instance.cache_storage_manager = manager
        executions = 0

        @st.cache_data(max_entries=7, max_size="2KiB")
        def foo() -> int:
            nonlocal executions
            executions += 1
            return executions

        assert foo() == 1
        assert foo() == 1

        assert len(manager.checked_contexts) == 1
        checked_context = manager.checked_contexts[0]
        assert checked_context.function_key == "DUMMY_KEY"
        assert checked_context.function_display_name == "foo"
        assert checked_context.max_entries == 7
        assert checked_context.max_size_bytes == 2048

        assert len(manager.created_contexts) == 1
        created_context = manager.created_contexts[0]
        assert created_context.function_key != "DUMMY_KEY"
        assert created_context.function_display_name.endswith(".foo")
        assert created_context.max_entries == 7
        assert created_context.max_size_bytes == 2048
        assert executions == 1


class CacheDataPersistTest(DeltaGeneratorTestCase):
    """st.cache_data disk persistence tests"""

    def setUp(self) -> None:
        super().setUp()
        mock_runtime = MagicMock(spec=Runtime)
        mock_runtime.cache_storage_manager = LocalDiskCacheStorageManager()
        Runtime._instance = mock_runtime

    def tearDown(self) -> None:
        st.cache_data.clear()
        super().tearDown()

    @patch("streamlit.runtime.caching.storage.local_disk_cache_storage.streamlit_write")
    def test_dont_persist_by_default(self, mock_write):
        @st.cache_data
        def foo():
            return "data"

        foo()
        mock_write.assert_not_called()

    @patch("streamlit.runtime.caching.storage.local_disk_cache_storage.streamlit_write")
    def test_persist_path(self, mock_write):
        """Ensure we're writing to ~/.streamlit/cache/*.memo"""

        @st.cache_data(persist="disk")
        def foo():
            return "data"

        foo()
        mock_write.assert_called_once()

        write_path = mock_write.call_args[0][0]
        match = re.fullmatch(
            r"/mock/home/folder/.streamlit/cache/.*?\.memo", write_path
        )
        assert match is not None

    @patch("streamlit.file_util.os.stat", MagicMock())
    @patch(
        "streamlit.file_util.open",
        mock_open(read_data=pickle.dumps(as_cached_result("mock_pickled_value"))),
    )
    @patch(
        "streamlit.runtime.caching.storage.local_disk_cache_storage.streamlit_read",
        wraps=file_util.streamlit_read,
    )
    def test_read_persisted_data(self, mock_read):
        """We should read persisted data from disk on cache miss."""

        @st.cache_data(persist="disk")
        def foo():
            return "actual_value"

        data = foo()
        mock_read.assert_called_once()
        assert data == "mock_pickled_value"

    @patch("streamlit.file_util.os.stat", MagicMock())
    @patch("streamlit.file_util.open", mock_open(read_data="bad_pickled_value"))
    @patch(
        "streamlit.runtime.caching.storage.local_disk_cache_storage.streamlit_read",
        wraps=file_util.streamlit_read,
    )
    def test_read_bad_persisted_data(self, mock_read):
        """If our persisted data is bad, we raise an exception."""

        @st.cache_data(persist="disk")
        def foo():
            return "actual_value"

        with pytest.raises(CacheError) as error:
            foo()
        mock_read.assert_called_once()
        assert str(error.value) == "Unable to read from cache"

    @patch("streamlit.file_util.os.stat", MagicMock())
    @patch("streamlit.file_util.open", mock_open(read_data=b"bad_binary_pickled_value"))
    @patch(
        "streamlit.runtime.caching.storage.local_disk_cache_storage.streamlit_read",
        wraps=file_util.streamlit_read,
    )
    def test_read_bad_persisted_binary_data(self, mock_read):
        """If our persisted data is bad, we raise an exception."""

        @st.cache_data(persist="disk")
        def foo():
            return "actual_value"

        with pytest.raises(CacheError) as error:
            foo()
        mock_read.assert_called_once()
        assert "Failed to unpickle" in str(error.value)

    def test_bad_persist_value(self):
        """Throw an error if an invalid value is passed to 'persist'."""
        with pytest.raises(StreamlitValueError) as e:

            @st.cache_data(persist="yesplz")
            def foo():
                pass

        assert (
            str(e.value) == "Invalid `persist` value. Supported values: 'disk', None."
        )

    @patch("shutil.rmtree")
    def test_clear_all_disk_caches(self, mock_rmtree):
        """`clear_all` should remove the disk cache directory if it exists."""

        # If the cache dir exists, we should delete it.
        with patch("os.path.isdir", MagicMock(return_value=True)):
            st.cache_data.clear()
            mock_rmtree.assert_called_once_with(get_cache_folder_path())

        mock_rmtree.reset_mock()

        # If the cache dir does not exist, we shouldn't try to delete it.
        with patch("os.path.isdir", MagicMock(return_value=False)):
            st.cache_data.clear()
            mock_rmtree.assert_not_called()

    @patch("streamlit.file_util.os.stat", MagicMock())
    @patch(
        "streamlit.file_util.open",
        wraps=mock_open(read_data=pickle.dumps(as_cached_result("mock_pickled_value"))),
    )
    @patch("streamlit.runtime.caching.storage.local_disk_cache_storage.os.remove")
    def test_clear_one_disk_cache(self, mock_os_remove: Mock, mock_open: Mock):
        """A memoized function's clear_cache() property should just clear
        that function's cache."""

        @st.cache_data(persist="disk")
        def foo(val):
            return "actual_value"

        foo(0)
        foo(1)

        # We should've opened two files, one for each distinct "foo" call.
        assert mock_open.call_count == 2

        # Get the names of the two files that were created. These will look
        # something like '/mock/home/folder/.streamlit/cache/[long_hash].memo'
        created_filenames = {
            mock_open.call_args_list[0][0][0],
            mock_open.call_args_list[1][0][0],
        }

        created_files_base_names = [
            os.path.basename(filename) for filename in created_filenames
        ]

        mock_os_remove.assert_not_called()

        with (
            patch("os.listdir", MagicMock(return_value=created_files_base_names)),
            patch("os.path.isdir", MagicMock(return_value=True)),
        ):
            # Clear foo's cache
            foo.clear()

        # os.remove should have been called once for each of our created cache files
        assert mock_os_remove.call_count == 2

        removed_filenames = {
            mock_os_remove.call_args_list[0][0][0],
            mock_os_remove.call_args_list[1][0][0],
        }

        # The two files we removed should be the same two files we created.
        assert created_filenames == removed_filenames

    @patch("streamlit.file_util.os.stat", MagicMock())
    @patch(
        "streamlit.file_util.open",
        wraps=mock_open(read_data=pickle.dumps(as_replay_test_data())),
    )
    def test_cached_st_function_replay(self, _):
        @st.cache_data(persist="disk")
        def foo(i):
            st.text(i)
            return i

        foo(1)

        deltas = self.get_all_deltas_from_queue()
        text = [
            element.text.body
            for element in (delta.new_element for delta in deltas)
            if element.WhichOneof("type") == "text"
        ]
        assert text == ["1"]

    @patch("streamlit.file_util.os.stat", MagicMock())
    @patch(
        "streamlit.runtime.caching.storage.local_disk_cache_storage.streamlit_write",
        MagicMock(),
    )
    @patch(
        "streamlit.file_util.open",
        wraps=mock_open(read_data=pickle.dumps(1)),
    )
    def test_cached_st_function_clear_args_persist(self, _):
        self.x = 0

        @st.cache_data(persist="disk")
        def foo(y):
            self.x += y
            return self.x

        assert foo(1) == 1
        foo.clear(2)
        assert foo(1) == 1
        foo.clear(1)
        assert foo(1) == 2

    @patch("streamlit.file_util.os.stat", MagicMock())
    @patch(
        "streamlit.runtime.caching.storage.local_disk_cache_storage.streamlit_write",
        MagicMock(),
    )
    @patch(
        "streamlit.file_util.open",
        wraps=mock_open(read_data=pickle.dumps(1)),
    )
    def test_cached_format_migration(self, _):
        @st.cache_data(persist="disk")
        def foo(i):
            st.text(i)
            return i

        # Executes normally, without raising any errors
        foo(1)

    @patch("streamlit.runtime.caching.storage.local_disk_cache_storage.streamlit_write")
    def test_warning_memo_ttl_persist(self, _):
        """Using @st.cache_data with ttl and persist produces a warning."""
        with self.assertLogs(
            "streamlit.runtime.caching.storage.local_disk_cache_storage",
            level=logging.WARNING,
        ) as logs:

            @st.cache_data(ttl=60, persist="disk")
            def user_function():
                return 42

            st.write(user_function())

            output = "".join(logs.output)
            assert (
                "The cached function 'user_function' has a TTL that will be ignored."
                in output
            )

    @parameterized.expand(
        [
            ("disk", "disk", True),
            ("True", True, True),
            ("None", None, False),
            ("False", False, False),
        ]
    )
    @patch("streamlit.runtime.caching.storage.local_disk_cache_storage.streamlit_write")
    def test_persist_param_value(
        self,
        _,
        persist_value: str | bool | None,
        should_persist: bool,
        mock_write: Mock,
    ):
        """Passing "disk" or `True` enables persistence; `None` or `False` disables it."""

        @st.cache_data(persist=persist_value)
        def foo():
            return "data"

        foo()

        if should_persist:
            mock_write.assert_called_once()
        else:
            mock_write.assert_not_called()


class CacheDataStatsProviderTest(unittest.TestCase):
    def setUp(self):
        # Caching functions rely on an active script run ctx
        add_script_run_ctx(threading.current_thread(), create_mock_script_run_ctx())
        mock_runtime = MagicMock(spec=Runtime)
        mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
        Runtime._instance = mock_runtime

        # Guard against external tests not properly cache-clearing
        # in their teardowns.
        st.cache_data.clear()

    def tearDown(self):
        st.cache_data.clear()

    def test_no_stats(self):
        assert get_data_cache_stats_provider().get_stats() == {}

    def test_multiple_stats(self):
        @st.cache_data
        def foo(count):
            return [3.14] * count

        @st.cache_data
        def bar():
            return "shivermetimbers"

        foo(1)
        foo(53)
        bar()
        bar()

        foo_cache_name = f"{foo.__module__}.{foo.__qualname__}"
        bar_cache_name = f"{bar.__module__}.{bar.__qualname__}"

        expected = [
            CacheStat(
                category_name="st_cache_data",
                cache_name=foo_cache_name,
                byte_length=(
                    get_byte_length(as_cached_result([3.14] * 53))
                    + get_byte_length(as_cached_result([3.14]))
                ),
            ),
            CacheStat(
                category_name="st_cache_data",
                cache_name=bar_cache_name,
                byte_length=get_byte_length(as_cached_result("shivermetimbers")),
            ),
        ]

        # The order of these is non-deterministic, so check Set equality
        # instead of List equality
        stats_dict = get_data_cache_stats_provider().get_stats()
        assert CACHE_MEMORY_FAMILY in stats_dict
        assert set(expected) == set(stats_dict[CACHE_MEMORY_FAMILY])

    def test_data_cache_get_stats_delegates_to_stats_provider_storage(self) -> None:
        """DataCache.get_stats returns storage stats when storage is a StatsProvider."""
        cache = _data_caches.get_cache(
            key="stats_key",
            persist=None,
            max_entries=None,
            ttl=None,
            display_name="stats_fn",
        )
        cache.write_result("vk", 123, [])
        stats = cache.get_stats()
        family_stats = stats[CACHE_MEMORY_FAMILY]
        assert family_stats
        assert all(stat.byte_length > 0 for stat in family_stats)


class CacheDataValidateParamsTest(DeltaGeneratorTestCase):
    """st.cache_data disk persistence tests"""

    def setUp(self) -> None:
        super().setUp()
        mock_runtime = MagicMock(spec=Runtime)
        mock_runtime.cache_storage_manager = AlwaysFailingTestCacheStorageManager()
        Runtime._instance = mock_runtime

    def test_error_logged_and_raised_on_improperly_configured_cache_data(self):
        with (
            pytest.raises(InvalidCacheStorageContextError) as e,
            self.assertLogs(
                "streamlit.runtime.caching.cache_data_api", level=logging.ERROR
            ) as logs,
        ):

            @st.cache_data(persist="disk")
            def foo():
                return "data"

        assert str(e.value) == "This CacheStorageManager always fails"
        output = "".join(logs.output)
        assert "This CacheStorageManager always fails" in output

    @parameterized.expand(
        [
            ("boolean", True),
            ("zero", 0),
            ("negative", -1),
            ("unitless_string", "10"),
            ("unknown_unit", "10XB"),
            ("float", 1.5),
        ]
    )
    def test_invalid_max_size_fails_at_decoration(
        self, _name: str, max_size: object
    ) -> None:
        """Invalid max_size values fail when the decorator is created."""
        with pytest.raises(StreamlitAPIException):

            @st.cache_data(max_size=max_size)  # type: ignore[arg-type]
            def foo() -> int:
                return 1


class CacheDataMessageReplayTest(DeltaGeneratorTestCase):
    def setUp(self):
        super().setUp()
        # Guard against external tests not properly cache-clearing
        # in their teardowns.
        st.cache_data.clear()

    def tearDown(self):
        st.cache_data.clear()

    def test_media_data_tracking_only_in_cached_functions(self):
        """Test that media data gets tracked only when called inside a cache_data function.

        The test creates:
        1. A cached function that uses st.image (should save media data)
        2. A non-cached function that uses st.image (should NOT save media data)
        """
        # Create some test image data (numpy array) that will trigger media processing
        import numpy as np

        from streamlit.runtime.caching.cache_data_api import (
            CACHE_DATA_MESSAGE_REPLAY_CTX,
        )

        test_image = np.random.randint(0, 255, (64, 64, 3), dtype=np.uint8)

        # Track when media data is actually added vs when it's skipped
        original_save_media_data = CACHE_DATA_MESSAGE_REPLAY_CTX.save_media_data
        media_data_saved = []

        def tracking_save_media_data(media_data, mimetype, media_id):
            # Call original first to check the in_cached_function logic
            list_length_before = len(CACHE_DATA_MESSAGE_REPLAY_CTX._media_data)
            result = original_save_media_data(media_data, mimetype, media_id)
            list_length_after = len(CACHE_DATA_MESSAGE_REPLAY_CTX._media_data)

            # Record whether media data was actually added
            was_added = list_length_after > list_length_before
            media_data_saved.append(was_added)
            return result

        with patch.object(
            CACHE_DATA_MESSAGE_REPLAY_CTX,
            "save_media_data",
            side_effect=tracking_save_media_data,
        ):
            # Test 1: Call a cached function - should add media data
            @st.cache_data
            def cached_function_with_image():
                st.image(test_image, caption="Test Image")
                return "cached_result"

            media_data_saved.clear()
            cached_function_with_image()

            # Should have at least one call where media data was added
            cached_saves = sum(media_data_saved)
            assert cached_saves > 0, (
                f"Media data should be saved when in cached function. "
                f"Got {cached_saves} saves out of {len(media_data_saved)} calls"
            )

            # Test 2: Call a non-cached function - should NOT add media data
            def non_cached_function_with_image():
                st.image(test_image, caption="Test Image")
                return "non_cached_result"

            media_data_saved.clear()
            non_cached_function_with_image()

            # Should have no calls where media data was added
            non_cached_saves = sum(media_data_saved)
            assert non_cached_saves == 0, (
                f"Media data should NOT be saved when not in cached function. "
                f"Got {non_cached_saves} saves out of {len(media_data_saved)} calls"
            )

    @parameterized.expand(WIDGET_ELEMENTS)
    def test_shows_cached_widget_replay_warning(
        self, _widget_name: str, widget_producer: ELEMENT_PRODUCER
    ):
        """Test that a warning is shown when a widget is created inside a cached function."""

        @st.cache_data(show_spinner=False)
        def cache_widget():
            widget_producer()

        cache_widget()

        # There should be only two elements in the queue:
        assert len(self.get_all_deltas_from_queue()) == 2

        # The widget itself is still created, so we need to go back one element more:
        el = self.get_delta_from_queue(-2).new_element.exception
        assert el.type == "CachedWidgetWarning"
        assert el.is_warning is True

    @parameterized.expand(NON_WIDGET_ELEMENTS)
    def test_works_with_element_replay(
        self, element_name: str, element_producer: ELEMENT_PRODUCER
    ):
        """Test that it works with element replay if used as non-widget element."""

        if element_name in {"toast", "spinner", "logo", "echo"}:
            # These elements are not supported in the cache_data API
            #   - toast only corresponds to the event dg
            #   - spinner is transient and not replayed
            #   - logo is not replayed because it's not tied to a specific dg
            #   - echo does not produce an element unless it's executed with code

            return

        @st.cache_data(show_spinner=False)
        def cache_element():
            element_producer()

        with patch(
            "streamlit.runtime.caching.cache_utils.replay_cached_messages",
            wraps=cached_message_replay.replay_cached_messages,
        ) as replay_cached_messages_mock:
            # Call first time:
            cache_element()
            assert self.get_delta_from_queue().HasField("new_element") is True
            # The first time the cached function is called, the replay function is not called
            replay_cached_messages_mock.assert_not_called()

            # Call second time:
            cache_element()
            assert self.get_delta_from_queue().HasField("new_element") is True
            # The second time the cached function is called, the replay function is called
            replay_cached_messages_mock.assert_called()

            # Call third time:
            cache_element()
            assert self.get_delta_from_queue().HasField("new_element") is True
            # The third time the cached function is called, the replay function is called
            replay_cached_messages_mock.assert_called()

    def _assert_layout_config(
        self, element, expected_width: int, expected_height: int, description: str
    ):
        """Helper to assert both width and height config are set correctly."""
        assert element.HasField("width_config"), (
            f"{description} should have width_config"
        )
        assert element.width_config.HasField("pixel_width"), (
            "Should have pixel_width set"
        )
        actual_width = element.width_config.pixel_width
        expected_msg = (
            f"Expected {description.lower()} width {expected_width}, got {actual_width}"
        )
        assert actual_width == expected_width, expected_msg

        assert element.HasField("height_config"), (
            f"{description} should have height_config"
        )
        assert element.height_config.HasField("pixel_height"), (
            "Should have pixel_height set"
        )
        actual_height = element.height_config.pixel_height
        expected_msg = f"Expected {description.lower()} height {expected_height}, got {actual_height}"
        assert actual_height == expected_height, expected_msg

    def test_layout_config_preserved_during_replay(self):
        """Test that width_config and height_config are preserved during cache replay."""
        expected_width = 400
        expected_height = 200

        @st.cache_data(show_spinner=False)
        def cache_code_with_layout():
            st.code(
                "print('Hello, World!')", width=expected_width, height=expected_height
            )

        # Call first time to cache the element
        cache_code_with_layout()
        first_delta = self.get_delta_from_queue()

        assert first_delta.HasField("new_element"), (
            "First call should create new_element"
        )
        first_element = first_delta.new_element
        self._assert_layout_config(
            first_element, expected_width, expected_height, "First element"
        )

        # Call second time to trigger cache replay
        cache_code_with_layout()
        second_delta = self.get_delta_from_queue()

        assert second_delta.HasField("new_element"), (
            "Replayed call should create new_element"
        )
        second_element = second_delta.new_element
        self._assert_layout_config(
            second_element, expected_width, expected_height, "Replayed element"
        )

        # Verify both are identical
        assert (
            first_element.width_config.pixel_width
            == second_element.width_config.pixel_width
        ), "Width config should be identical between original and replayed elements"

        assert (
            first_element.height_config.pixel_height
            == second_element.height_config.pixel_height
        ), "Height config should be identical between original and replayed elements"


def get_byte_length(value):
    """Return the byte length of the pickled value."""
    return len(pickle.dumps(value))


class AlwaysFailingTestCacheStorageManager(CacheStorageManager):
    """A CacheStorageManager that always fails in check_context."""

    def create(self, context: CacheStorageContext) -> CacheStorage:
        return DummyCacheStorage()

    def clear_all(self) -> None:
        pass

    def check_context(self, context: CacheStorageContext) -> None:
        raise InvalidCacheStorageContextError("This CacheStorageManager always fails")


class RecordingMaxSizeStorageManager(CacheStorageManager):
    """Storage manager that records contexts before using the built-in wrapper."""

    def __init__(self) -> None:
        self.checked_contexts: list[CacheStorageContext] = []
        self.created_contexts: list[CacheStorageContext] = []

    def create(self, context: CacheStorageContext) -> CacheStorage:
        self.created_contexts.append(context)
        return MemoryCacheStorageManager().create(context)

    def clear_all(self) -> None:
        pass

    def check_context(self, context: CacheStorageContext) -> None:
        self.checked_contexts.append(context)


class CacheDataBackgroundRefreshTest(unittest.TestCase):
    """st.cache_data refresh_mode="background" tests."""

    def setUp(self) -> None:
        add_script_run_ctx(threading.current_thread(), create_mock_script_run_ctx())
        mock_runtime = MagicMock(spec=Runtime)
        mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
        Runtime._instance = mock_runtime

    def tearDown(self) -> None:
        st.cache_data.clear()

    def _cache(self, key: str, **kwargs: Any) -> DataCache[Any]:
        params: dict[str, Any] = {
            "key": key,
            "persist": None,
            "max_entries": None,
            "ttl": None,
            "display_name": key,
        }
        params.update(kwargs)
        return _data_caches.get_cache(**params)

    def _background_cache(self, key: str) -> DataCache[Any]:
        """Return a background-mode cache that already has ``vk`` stored."""
        cache = self._cache(key, ttl=100, refresh_mode="background")
        cache.write_result("vk", 123, [])
        return cache

    def _write_background(self, cache: DataCache[Any], value: object = 456) -> bool:
        return cache.write_background_refresh_result(
            "vk",
            value,
            expected_generation=cache.generation,
            expected_key_generation=cache.key_generation("vk"),
        )

    def test_background_without_ttl_raises(self) -> None:
        """refresh_mode="background" without a ttl requires a positive ttl."""
        with pytest.raises(
            StreamlitMissingRequiredParameterError,
            match=r'Set a positive `ttl` \(for example `ttl="1h"`\)',
        ):

            @st.cache_data(refresh_mode="background")
            def foo() -> int:
                return 1

    def test_background_with_zero_ttl_raises(self) -> None:
        """A non-positive ttl is an invalid value for background refresh."""
        with pytest.raises(
            StreamlitValueError,
            match=r"Background refresh requires a positive `ttl`",
        ):

            @st.cache_data(ttl=0, refresh_mode="background")
            def foo() -> int:
                return 1

    @parameterized.expand(
        [
            ("disk",),
            (True,),
        ]
    )
    def test_background_with_persist_raises(self, persist: str | bool) -> None:
        """refresh_mode="background" with persist raises an incompatibility error."""
        with pytest.raises(
            StreamlitIncompatibleParametersError,
            match=rf"persist={persist!r}",
        ):

            @st.cache_data(ttl="1h", persist=persist, refresh_mode="background")
            def foo() -> int:
                return 1

    def test_invalid_refresh_mode_raises(self) -> None:
        """An unknown refresh_mode value raises a StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc:

            @st.cache_data(ttl="1h", refresh_mode="sideways")
            def foo() -> int:
                return 1

        assert (
            str(exc.value)
            == "Invalid `refresh_mode` value. Supported values: foreground, background."
        )

    def test_hard_ttl_is_double_fresh_ttl(self) -> None:
        """The default hard TTL is twice the user-facing freshness TTL."""
        cache = _data_caches.get_cache(
            key="bg_key",
            persist=None,
            max_entries=None,
            ttl=100,
            display_name="bg",
            refresh_mode="background",
        )
        assert cache.fresh_ttl_seconds == 100
        assert cache.ttl_seconds == 200

    @parameterized.expand(
        [
            ("custom", 3.5, 350),
            ("overflow_fallback", 1e308, 200),
        ]
    )
    # Each case needs a distinct key so it builds a fresh cache rather than reusing one.
    def test_configured_multiplier_sets_background_hard_ttl(
        self, case: str, multiplier: float, expected_hard_ttl: float
    ) -> None:
        """The configured multiplier sets background hard TTL; overflow falls back."""
        with patch_config_options(
            {"runner.cacheBackgroundRefreshTTLMultiplier": multiplier}
        ):
            cache = _data_caches.get_cache(
                key=f"multiplier_{case}",
                persist=None,
                max_entries=None,
                ttl=100,
                display_name=f"multiplier_{case}",
                refresh_mode="background",
            )

        assert cache.fresh_ttl_seconds == 100
        assert cache.ttl_seconds == expected_hard_ttl

    def test_stored_at_set_only_in_background_mode(self) -> None:
        """stored_at is set (and survives pickling) in background mode, and None otherwise."""
        bg_cache = _data_caches.get_cache(
            key="bg",
            persist=None,
            max_entries=None,
            ttl=100,
            display_name="bg",
            refresh_mode="background",
        )
        bg_cache.write_result("vk", 123, [])
        bg_result = bg_cache.read_result("vk")
        assert bg_result.value == 123
        assert isinstance(bg_result.stored_at, float)

        fg_cache = _data_caches.get_cache(
            key="fg",
            persist=None,
            max_entries=None,
            ttl=100,
            display_name="fg",
            refresh_mode="foreground",
        )
        fg_cache.write_result("vk", 456, [])
        assert fg_cache.read_result("vk").stored_at is None

    def test_background_writeback_checks_presence_without_reading_value(self) -> None:
        """A background write-back doesn't deserialize the existing cached value."""
        cache = _data_caches.get_cache(
            key="bg_presence",
            persist=None,
            max_entries=None,
            ttl=100,
            display_name="bg_presence",
            refresh_mode="background",
        )
        cache.write_result("vk", 123, [])

        with (
            patch.object(cache.storage, "has", wraps=cache.storage.has) as mock_has,
            patch.object(cache.storage, "get", wraps=cache.storage.get) as mock_get,
        ):
            assert (
                cache.write_background_refresh_result(
                    "vk",
                    456,
                    expected_generation=cache.generation,
                    expected_key_generation=cache.key_generation("vk"),
                )
                is True
            )
            mock_has.assert_called_once_with("vk")
            mock_get.assert_not_called()

        assert cache.read_result("vk").value == 456

    def test_cache_recreated_on_mode_change(self) -> None:
        """Changing refresh_mode across reruns rebuilds the cache."""
        common_kwargs = {
            "key": "mode_key",
            "persist": None,
            "max_entries": None,
            "ttl": 100,
            "display_name": "mode",
        }
        cache_fg = _data_caches.get_cache(**common_kwargs, refresh_mode="foreground")
        # Same params -> same cache object.
        assert (
            _data_caches.get_cache(**common_kwargs, refresh_mode="foreground")
            is cache_fg
        )
        # Different refresh_mode -> new cache object.
        cache_bg = _data_caches.get_cache(**common_kwargs, refresh_mode="background")
        assert cache_bg is not cache_fg
        # The replaced cache is detached so an in-flight refresh would be discarded.
        assert cache_fg.is_active is False

    def test_write_result_if_current_reraises_pickle_error_when_still_current(
        self,
    ) -> None:
        """A pickle failure is re-raised if the cache was not invalidated during it."""
        cache = self._cache("pickle_still_current")
        token = cache.capture_invalidation_token("vk")
        with (
            patch.object(cache, "_pickle_result", side_effect=CacheError("nope")),
            pytest.raises(CacheError, match="nope"),
        ):
            cache.write_result_if_current("vk", 1, [], invalidation_token=token)

    def test_write_result_if_current_returns_false_if_invalidated_during_pickle(
        self,
    ) -> None:
        """A pickle failure is ignored when a clear landed while serializing."""
        cache = self._cache("pickle_invalidated")
        token = cache.capture_invalidation_token("vk")

        def _pickle_then_clear(*_args: object, **_kwargs: object) -> bytes:
            cache.clear()
            raise CacheError("nope")

        with patch.object(cache, "_pickle_result", side_effect=_pickle_then_clear):
            assert (
                cache.write_result_if_current("vk", 1, [], invalidation_token=token)
                is False
            )

    def test_background_writeback_raises_on_unpicklable_value(self) -> None:
        """Unpicklable background refresh results surface as CacheError."""
        cache = self._background_cache("bg_unpicklable")
        with pytest.raises(CacheError, match="Failed to pickle"):
            self._write_background(cache, _Unpicklable())

    @parameterized.expand(
        [
            ("missing_entry", {"return_value": False}),
            ("storage_error", {"side_effect": CacheStorageError("boom")}),
        ]
    )
    def test_background_writeback_skips_when_presence_check_fails(
        self, case: str, has_kwargs: dict[str, object]
    ) -> None:
        """A failed presence check discards the refresh write-back."""
        cache = self._background_cache(f"bg_{case}")
        with (
            patch.object(cache.storage, "has", **has_kwargs),
            patch.object(cache.storage, "set") as mock_set,
        ):
            assert self._write_background(cache) is False
            mock_set.assert_not_called()

    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_refresh_records_expire_a_fresh_ttl_after_their_write(
        self, timer_patch: Mock
    ) -> None:
        """Refresh records for keys that are never read again don't accumulate."""
        cache = self._cache("bg_records", ttl=100, refresh_mode="background")

        timer_patch.return_value = 0
        cache.record_refresh_written("a", 0)
        timer_patch.return_value = 50
        cache.record_refresh_written("b", 50)
        timer_patch.return_value = 99
        cache.record_refresh_written("a", 99)
        assert cache.refreshed_since("a", 98)
        assert cache.refreshed_since("b", 49)

        timer_patch.return_value = 150
        cache.record_refresh_written("c", 150)
        assert not cache.refreshed_since("b", 49)
        assert cache.refreshed_since("a", 98)
        assert list(cache._refresh_written) == ["a", "c"]

    def test_background_writeback_skips_when_orphaned_under_lock(self) -> None:
        """A refresh that becomes orphaned after pickling is not written."""
        cache = self._background_cache("bg_orphaned_lock")
        with (
            patch.object(cache, "_refresh_is_orphaned", side_effect=[False, True]),
            patch.object(cache.storage, "set") as mock_set,
        ):
            assert self._write_background(cache) is False
            mock_set.assert_not_called()


_COMMON_CACHE_PARAMS: dict[str, Any] = {
    "persist": None,
    "max_entries": None,
    "ttl": None,
    "display_name": "test_cache",
}


@pytest.fixture
def memory_runtime() -> Iterator[None]:
    """Provide a script run context and an in-memory cache storage manager, and
    clear all data caches afterwards."""
    add_script_run_ctx(threading.current_thread(), create_mock_script_run_ctx())
    original_runtime = Runtime._instance
    mock_runtime = MagicMock(spec=Runtime)
    mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
    Runtime._instance = mock_runtime
    try:
        yield
        st.cache_data.clear()
    finally:
        Runtime._instance = original_runtime


@pytest.mark.usefixtures("memory_runtime")
def test_clear_session_raises_storage_close_error_after_closing_all() -> None:
    """A failed storage close during session clear is re-raised only after every
    other session cache was cleared and closed."""
    with patch(
        "streamlit.runtime.caching.cache_data_api.get_session_id_or_throw",
        return_value="session",
    ):
        first = _data_caches.get_cache(
            key="first", scope="session", **_COMMON_CACHE_PARAMS
        )
        second = _data_caches.get_cache(
            key="second", scope="session", **_COMMON_CACHE_PARAMS
        )
    first.write_result("vk", 1, [])
    second.write_result("vk", 2, [])

    with (
        patch.object(first.storage, "close", side_effect=RuntimeError("close failed")),
        patch.object(
            second.storage, "close", wraps=second.storage.close
        ) as second_close,
        pytest.raises(RuntimeError, match="close failed"),
    ):
        clear_session_cache("session")

    second_close.assert_called_once()
    with pytest.raises(CacheKeyNotFoundError):
        second.read_result("vk")


@pytest.mark.usefixtures("memory_runtime")
def test_clear_all_individual_fallback_raises_first_clear_error() -> None:
    """When the storage manager can't clear everything at once, each cache is
    cleared individually; a failing cache doesn't stop the others from being
    cleared and closed, and its error is re-raised afterwards."""
    first = _data_caches.get_cache(key="first", **_COMMON_CACHE_PARAMS)
    second = _data_caches.get_cache(key="second", **_COMMON_CACHE_PARAMS)
    first.write_result("vk", 1, [])
    second.write_result("vk", 2, [])

    with (
        patch.object(
            Runtime.instance().cache_storage_manager,
            "clear_all",
            side_effect=NotImplementedError,
        ),
        patch.object(first, "clear", side_effect=RuntimeError("clear failed")),
        patch.object(first.storage, "close", wraps=first.storage.close) as first_close,
        patch.object(
            second.storage, "close", wraps=second.storage.close
        ) as second_close,
        pytest.raises(RuntimeError, match="clear failed"),
    ):
        _data_caches.clear_all()

    with pytest.raises(CacheKeyNotFoundError):
        second.read_result("vk")
    first_close.assert_called_once()
    second_close.assert_called_once()


def test_data_cache_get_stats_is_empty_without_stats_provider_storage() -> None:
    """A storage that doesn't report stats contributes no cache stats."""
    cache: DataCache[Any] = DataCache(
        key="no_stats",
        storage=DummyCacheStorage(),
        persist=None,
        max_entries=None,
        ttl_seconds=None,
        display_name="no_stats",
    )
    cache.write_result("vk", 1, [])

    assert cache.get_stats() == {}


@pytest.mark.usefixtures("memory_runtime")
@pytest.mark.parametrize(
    "clear_key",
    [pytest.param(None, id="whole_cache"), pytest.param("vk", id="same_key")],
)
def test_write_result_if_current_discards_result_cleared_during_pickle(
    clear_key: str | None,
) -> None:
    """A clear that lands while the result is being serialized prevents the stale
    result from being written."""
    cache = _data_caches.get_cache(key="cleared_during_pickle", **_COMMON_CACHE_PARAMS)
    token = cache.capture_invalidation_token("vk")
    original_pickle = cache._pickle_result

    def pickle_then_clear(*args: Any, **kwargs: Any) -> bytes:
        pickled = original_pickle(*args, **kwargs)
        cache.clear(key=clear_key)
        return pickled

    with (
        patch.object(cache, "_pickle_result", side_effect=pickle_then_clear),
        patch.object(cache.storage, "set") as mock_set,
    ):
        assert (
            cache.write_result_if_current("vk", 1, [], invalidation_token=token)
            is False
        )

    mock_set.assert_not_called()


_PREFETCH_WAIT = 5.0

# Stands in for a setting a framework makes around a prefetch() call.
_framework_setting: contextvars.ContextVar[str] = contextvars.ContextVar(
    "framework_setting", default="default"
)


class CacheDataPrefetchTest(unittest.TestCase):
    """Tests for ``prefetch()`` on ``st.cache_data`` functions."""

    def setUp(self) -> None:
        self.ctx = create_mock_script_run_ctx()
        add_script_run_ctx(threading.current_thread(), self.ctx)
        mock_runtime = MagicMock(spec=Runtime)
        mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
        Runtime._instance = mock_runtime
        self._config = patch_config_options({"runner.cachePrefetchMaxWorkers": 1})
        self._config.__enter__()
        cache_prefetch.reset()

    def tearDown(self) -> None:
        cache_prefetch.reset()
        self._config.__exit__(None, None, None)
        st.cache_data.clear()
        Runtime._instance = None

    def _wait_for_prefetches(self) -> None:
        assert cache_prefetch.get_prefetch_manager().wait_for_session(
            self.ctx.session_id, _PREFETCH_WAIT
        )

    def _block_worker(self) -> threading.Event:
        """Occupy the single prefetch worker until the returned event is set."""
        gate = threading.Event()
        started = threading.Event()

        @st.cache_data(show_spinner=False)
        def blocker() -> None:
            started.set()
            assert gate.wait(_PREFETCH_WAIT)

        blocker.prefetch()
        assert started.wait(_PREFETCH_WAIT)
        return gate

    @staticmethod
    def _call_on_thread(fn: Callable[[], Any]) -> tuple[threading.Thread, list[Any]]:
        """Call ``fn`` on a new thread, as another viewer would."""
        result: list[Any] = []
        thread = threading.Thread(target=lambda: result.append(fn()))
        thread.start()
        return thread, result

    def test_fresh_entry_does_not_queue(self) -> None:
        @st.cache_data(show_spinner=False)
        def load(x: int) -> int:
            return x

        load(1)
        with patch.object(cache_prefetch.get_prefetch_manager(), "request") as request:
            load.prefetch(1)

        request.assert_not_called()
        assert load._metrics._prefetches["fresh"] == 1

    def test_missing_entry_is_computed_and_stored(self) -> None:
        calls: list[str] = []

        @st.cache_data(show_spinner=False)
        def load(x: int) -> int:
            calls.append(threading.current_thread().name)
            return x * 10

        load.prefetch(1)
        self._wait_for_prefetches()

        assert load(1) == 10
        assert len(calls) == 1
        assert calls[0].startswith("CachePrefetch")
        assert load._metrics._prefetches["computed"] == 1
        assert load._metrics._prefetch_reads == 1

    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_stale_background_entry_is_replaced(self, timer: Mock) -> None:
        calls = [0]

        @st.cache_data(ttl=100, refresh_mode="background", show_spinner=False)
        def load() -> int:
            calls[0] += 1
            return calls[0]

        timer.return_value = 0
        assert load() == 1
        timer.return_value = 150
        load.prefetch()
        self._wait_for_prefetches()

        assert load() == 2
        assert calls[0] == 2

    def test_skipped_while_another_caller_holds_the_lock(self) -> None:
        gate = threading.Event()
        started = threading.Event()
        calls = [0]

        @st.cache_data(show_spinner=False)
        def load() -> int:
            calls[0] += 1
            started.set()
            assert gate.wait(_PREFETCH_WAIT)
            return calls[0]

        viewer, result = self._call_on_thread(load)
        assert started.wait(_PREFETCH_WAIT)
        load.prefetch()
        self._wait_for_prefetches()
        gate.set()
        viewer.join(_PREFETCH_WAIT)

        assert result == [1]
        assert calls[0] == 1
        assert load._metrics._prefetches["in_progress"] == 1

    def test_viewer_waits_for_prefetch_of_missing_entry(self) -> None:
        gate = threading.Event()
        started = threading.Event()
        calls = [0]

        @st.cache_data(show_spinner=False)
        def load() -> int:
            calls[0] += 1
            started.set()
            assert gate.wait(_PREFETCH_WAIT)
            return 42

        load.prefetch()
        assert started.wait(_PREFETCH_WAIT)
        viewer, result = self._call_on_thread(load)
        gate.set()
        viewer.join(_PREFETCH_WAIT)

        assert result == [42]
        assert calls[0] == 1
        assert load._metrics._prefetch_reads == 1

    @patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
    def test_viewer_gets_stale_value_while_prefetch_refreshes(
        self, timer: Mock
    ) -> None:
        gate = threading.Event()
        started = threading.Event()
        calls = [0]

        @st.cache_data(ttl=100, refresh_mode="background", show_spinner=False)
        def load() -> int:
            calls[0] += 1
            if calls[0] > 1:
                started.set()
                assert gate.wait(_PREFETCH_WAIT)
            return calls[0]

        timer.return_value = 0
        assert load() == 1
        timer.return_value = 150
        load.prefetch()
        assert started.wait(_PREFETCH_WAIT)
        with patch.object(
            cache_background_refresh.get_background_refresh_manager(), "submit"
        ) as submit:
            assert load() == 1
        submit.assert_not_called()
        gate.set()
        self._wait_for_prefetches()

        assert load() == 2
        assert calls[0] == 2

    def test_viewer_computes_entry_while_prefetch_is_queued(self) -> None:
        calls = [0]

        @st.cache_data(show_spinner=False)
        def load() -> int:
            calls[0] += 1
            return calls[0]

        gate = self._block_worker()
        load.prefetch()
        assert load() == 1
        gate.set()
        self._wait_for_prefetches()

        assert calls[0] == 1
        assert load._metrics._prefetches["fresh"] == 1

    def test_failure_stores_nothing_and_starts_cooldown(self) -> None:
        calls = [0]

        @st.cache_data(show_spinner=False)
        def load(secret: str) -> str:
            calls[0] += 1
            raise ValueError("upstream failed")

        with patch.object(cache_utils._LOGGER, "warning") as warning:
            load.prefetch("secret-argument")
            self._wait_for_prefetches()

        assert "secret-argument" not in str(warning.call_args)
        assert "upstream failed" in str(warning.call_args)
        assert load._metrics._prefetches["error"] == 1

        # The cooldown skips further prefetches without queueing them.
        with patch.object(cache_prefetch.get_prefetch_manager(), "request") as request:
            load.prefetch("secret-argument")
        request.assert_not_called()
        assert load._metrics._prefetches["cooldown"] == 1

        # Viewer calls ignore the cooldown, and nothing was stored.
        with pytest.raises(ValueError, match="upstream failed"):
            load("secret-argument")
        assert calls[0] == 2

    @parameterized.expand(
        [
            ("display_command", lambda: st.text("Loading")),
            ("widget", lambda: st.button("Reload")),
        ]
    )
    def test_display_output_fails_the_prefetch(
        self, _: str, draw: Callable[[], object]
    ) -> None:
        calls = [0]

        @st.cache_data(show_spinner=False)
        def load() -> int:
            calls[0] += 1
            draw()
            return calls[0]

        # Both cases define the same function, so they share its metrics.
        errors_before = load._metrics._prefetches["error"]
        with patch.object(cache_utils._LOGGER, "warning") as warning:
            load.prefetch()
            self._wait_for_prefetches()

        assert load._metrics._prefetches["error"] == errors_before + 1
        message = str(warning.call_args.args[2])
        assert "element" in message
        assert "Move display commands and widgets out of the function" in message
        assert load() == 2

    @parameterized.expand([("main", False), ("container", True)])
    def test_spinner_shows_nothing_and_result_is_stored(
        self, _: str, in_container: bool
    ) -> None:
        @st.cache_data(show_spinner=False)
        def load() -> int:
            with st.spinner("Loading"):
                return 42

        # Both cases define the same function, so they share its metrics.
        computed_before = load._metrics._prefetches["computed"]
        if in_container:
            with st.container():
                load.prefetch()
        else:
            load.prefetch()
        self._wait_for_prefetches()

        assert load._metrics._prefetches["computed"] == computed_before + 1
        assert load() == 42

    def test_prefetch_runs_in_a_copy_of_the_callers_context(self) -> None:
        @st.cache_data(show_spinner=False)
        def load() -> str:
            value = _framework_setting.get()
            _framework_setting.set("changed inside")
            return value

        token = _framework_setting.set("at call")
        try:
            load.prefetch()
            _framework_setting.set("after call")
            self._wait_for_prefetches()
        finally:
            _framework_setting.reset(token)

        assert load() == "at call"
        assert _framework_setting.get() == "default"

    def test_session_state_failure_says_to_pass_an_argument(self) -> None:
        @st.cache_data(show_spinner=False)
        def load() -> object:
            return st.session_state.get("account")

        with patch.object(cache_utils._LOGGER, "warning") as warning:
            load.prefetch()
            self._wait_for_prefetches()

        assert "pass it as an argument" in str(warning.call_args.args[2])
        assert load._metrics._prefetches["error"] == 1

    def test_mutated_argument_is_rejected(self) -> None:
        calls: list[list[int]] = []

        @st.cache_data(show_spinner=False)
        def load(values: list[int]) -> int:
            calls.append(list(values))
            return sum(values)

        gate = self._block_worker()
        values = [1, 2]
        load.prefetch(values)
        values.append(3)
        gate.set()
        self._wait_for_prefetches()

        assert calls == []
        assert load._metrics._prefetches["error"] == 1

    def test_clear_during_computation_discards_the_result(self) -> None:
        gate = threading.Event()
        started = threading.Event()
        calls = [0]

        @st.cache_data(show_spinner=False)
        def load() -> int:
            calls[0] += 1
            if calls[0] == 1:
                started.set()
                assert gate.wait(_PREFETCH_WAIT)
            return calls[0]

        load.prefetch()
        assert started.wait(_PREFETCH_WAIT)
        load.clear()
        gate.set()
        self._wait_for_prefetches()

        assert load() == 2

    @parameterized.expand([("session", 2), ("global", 1)])
    def test_session_end_discards_only_session_scoped_results(
        self, scope: str, expected: int
    ) -> None:
        gate = threading.Event()
        started = threading.Event()
        calls = [0]

        @st.cache_data(scope=scope, show_spinner=False)
        def load() -> int:
            calls[0] += 1
            if calls[0] == 1:
                started.set()
                assert gate.wait(_PREFETCH_WAIT)
            return calls[0]

        load.prefetch()
        assert started.wait(_PREFETCH_WAIT)
        clear_session_cache(self.ctx.session_id)
        gate.set()
        self._wait_for_prefetches()

        assert load() == expected

    def test_session_scoped_prefetch_fills_the_requesting_session(self) -> None:
        @st.cache_data(scope="session", show_spinner=False)
        def load() -> str:
            return st.user.email

        load.prefetch()
        self._wait_for_prefetches()

        assert load._metrics._prefetches["computed"] == 1
        assert load() == "mock@example.com"
        assert load._metrics._prefetch_reads == 1

    def test_async_function_raises(self) -> None:
        @st.cache_data
        async def load() -> int:
            return 1

        with pytest.raises(StreamlitAPIException) as exc_info:
            load.prefetch()
        assert exc_info.value.error_id == "cache-prefetch-async-function"

    def test_prefetch_inside_cached_function_raises(self) -> None:
        @st.cache_data(show_spinner=False)
        def inner() -> int:
            return 1

        @st.cache_data(show_spinner=False)
        def outer() -> int:
            inner.prefetch()
            return 1

        with pytest.raises(StreamlitAPIException) as exc_info:
            outer()
        assert exc_info.value.error_id == "cache-prefetch-in-cached-function"

    def test_prefetch_outside_script_run_raises(self) -> None:
        @st.cache_data(show_spinner=False)
        def load() -> int:
            return 1

        thread, result = self._call_on_thread(lambda: _capture_exception(load.prefetch))
        thread.join(_PREFETCH_WAIT)

        assert result[0].error_id == "cache-prefetch-outside-script-run"

    def test_methods_support_prefetch(self) -> None:
        calls = [0]

        class Loader:
            @st.cache_data(show_spinner=False)
            def load(_self, x: int) -> int:
                calls[0] += 1
                return x * 2

        Loader().load.prefetch(3)
        self._wait_for_prefetches()

        assert Loader().load(3) == 6
        assert calls[0] == 1

    def test_size_zero_turns_prefetching_off(self) -> None:
        calls = [0]

        @st.cache_data(show_spinner=False)
        def load() -> int:
            calls[0] += 1
            return calls[0]

        with patch_config_options({"runner.cachePrefetchMaxWorkers": 0}):
            cache_prefetch.reset()
            load.prefetch()

        assert calls[0] == 0
        assert load() == 1


def _capture_exception(fn: Callable[[], Any]) -> BaseException | None:
    try:
        fn()
    except BaseException as ex:
        return ex
    return None
