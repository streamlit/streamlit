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

import builtins
import contextlib
import contextvars
import inspect
import itertools
import sys
import threading
import time
import unittest
from collections import Counter
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Final
from unittest.mock import MagicMock, mock_open, patch

import pandas as pd
import pyarrow as pa
import pytest
from parameterized import parameterized

import streamlit as st
import streamlit.components.v1 as components
from streamlit import config, dataframe_util
from streamlit.components.v1.custom_component import CustomComponent
from streamlit.connections import SQLConnection
from streamlit.errors import (
    LocalizableStreamlitException,
    StreamlitAPIException,
    StreamlitIncompatibleParametersError,
    StreamlitInvalidLayoutContextError,
    StreamlitInvalidMinMaxError,
    StreamlitInvalidParameterTypeError,
    StreamlitMissingRequiredParameterError,
    StreamlitValueAssignmentNotAllowedError,
    StreamlitValueError,
    StreamlitValueOutOfRangeError,
    StreamlitWidgetAlreadyInstantiatedError,
)
from streamlit.navigation.page import _create_page
from streamlit.proto.PageProfile_pb2 import (
    FragmentRerun,
    SnowflakeQueries,
    SnowflakeQuery,
    SourceLocation,
)
from streamlit.runtime import metrics_util
from streamlit.runtime.agent import usage as agent_usage
from streamlit.runtime.caching import cache_data_api, cache_resource_api
from streamlit.runtime.media_file_storage import MediaFileStorageError
from streamlit.runtime.scriptrunner import (
    add_script_run_ctx,
    get_script_run_ctx,
    magic_funcs,
)
from streamlit.runtime.scriptrunner_utils import query_run_stats, run_stats
from streamlit.runtime.scriptrunner_utils.exceptions import RerunException
from streamlit.runtime.scriptrunner_utils.query_run_stats import SnowflakeQueryRecord
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    SCRIPT_RUN_CONTEXT_ATTR_NAME,
    ScriptRunContext,
    ThreadState,
)
from streamlit.runtime.scriptrunner_utils.shared_run_state import SharedRunState
from streamlit.testing.v1.util import patch_config_options
from streamlit.web import skills
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.runtime.agent import usage_counts
from tests.testutil import create_mock_script_run_ctx, create_pep649_function

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence
    from pathlib import Path

    from streamlit.proto.PageProfile_pb2 import PageProfile
    from streamlit.runtime.scriptrunner_utils.parallel_fragment_stats import (
        ParallelFragmentRunStats,
    )

MAC = "mac"
UUID = "uuid"
FILENAME = "/some/id/file"
mock_get_path = MagicMock(return_value=FILENAME)


def _mock_script_run_ctx() -> MagicMock:
    """Build a script run context for ``gather_metrics`` tests."""
    ctx = MagicMock()
    ctx.gather_usage_stats = True
    ctx.shared = SharedRunState()
    ctx.fragment_ids_this_run = []
    ThreadState.initialize()
    return ctx


_THREAD_TIMEOUT = 5.0


@pytest.fixture
def tracking_ctx() -> Iterator[ScriptRunContext]:
    """Attach a ScriptRunContext with usage-stats gathering, then restore."""
    thread = threading.current_thread()
    previous_ctx = getattr(thread, SCRIPT_RUN_CONTEXT_ATTR_NAME, None)
    ctx = create_mock_script_run_ctx()
    ctx.gather_usage_stats = True
    add_script_run_ctx(thread, ctx)
    try:
        yield ctx
    finally:
        if previous_ctx is None:
            if hasattr(thread, SCRIPT_RUN_CONTEXT_ATTR_NAME):
                delattr(thread, SCRIPT_RUN_CONTEXT_ATTR_NAME)
        else:
            setattr(thread, SCRIPT_RUN_CONTEXT_ATTR_NAME, previous_ctx)


def _join_threads(threads: Sequence[threading.Thread]) -> None:
    """Join worker threads with a timeout so a hang fails the test."""
    for thread in threads:
        thread.join(timeout=_THREAD_TIMEOUT)
        assert not thread.is_alive()


def _command_names(ctx: ScriptRunContext) -> list[str]:
    return [command.name.split(":")[-1] for command in ctx.shared.tracked_commands]


class MetricsUtilTest(unittest.TestCase):
    def setUp(self):
        self.patch1 = patch("streamlit.file_util.os.stat")
        self.os_stat = self.patch1.start()

    def tearDown(self):
        self.patch1.stop()

    def test_machine_id_v3_from_etc(self):
        """Test getting the machine id from /etc"""
        file_data = "etc"

        with (
            patch("streamlit.runtime.metrics_util.uuid.getnode", return_value=MAC),
            patch(
                "streamlit.runtime.metrics_util.open",
                mock_open(read_data=file_data),
                create=True,
            ),
            patch(
                "streamlit.runtime.metrics_util.os.path.isfile",
                side_effect=lambda path: path == "/etc/machine-id",
            ),
        ):
            machine_id = metrics_util._get_machine_id_v3()
        assert machine_id == file_data

    def test_machine_id_v3_from_dbus(self):
        """Test getting the machine id from /var/lib/dbus"""
        file_data = "dbus"

        with (
            patch("streamlit.runtime.metrics_util.uuid.getnode", return_value=MAC),
            patch(
                "streamlit.runtime.metrics_util.open",
                mock_open(read_data=file_data),
                create=True,
            ),
            patch(
                "streamlit.runtime.metrics_util.os.path.isfile",
                side_effect=lambda path: path == "/var/lib/dbus/machine-id",
            ),
        ):
            machine_id = metrics_util._get_machine_id_v3()
        assert machine_id == file_data

    def test_machine_id_v3_from_node(self):
        """Test getting the machine id as the mac address"""

        with (
            patch("streamlit.runtime.metrics_util.uuid.getnode", return_value=MAC),
            patch("streamlit.runtime.metrics_util.os.path.isfile", return_value=False),
        ):
            machine_id = metrics_util._get_machine_id_v3()
        assert machine_id == MAC

    @patch(
        "streamlit.runtime.metrics_util.file_util.get_streamlit_file_path",
        mock_get_path,
    )
    def test_stable_id_not_exists(self):
        """Test creating a stable id"""

        with (
            patch("streamlit.runtime.metrics_util.os.path.exists", return_value=False),
            patch("streamlit.runtime.metrics_util.uuid.uuid4", return_value=UUID),
            patch("streamlit.file_util.open", mock_open()) as file_open,
            patch("streamlit.file_util.os.makedirs"),
            patch_config_options({"browser.gatherUsageStats": True}),
        ):
            machine_id = metrics_util._get_machine_id_v4()
            file_open().write.assert_called_once_with(UUID)
        assert machine_id == UUID

    @patch(
        "streamlit.runtime.metrics_util.file_util.get_streamlit_file_path",
        mock_get_path,
    )
    def test_stable_id_exists_and_valid(self):
        """Test getting a stable valid id"""

        with (
            patch("streamlit.runtime.metrics_util.os.path.exists", return_value=True),
            patch("streamlit.file_util.open", mock_open(read_data=UUID)) as file_open,
            patch_config_options({"browser.gatherUsageStats": True}),
        ):
            machine_id = metrics_util._get_machine_id_v4()
            file_open().read.assert_called_once()
        assert machine_id == UUID

    @patch(
        "streamlit.runtime.metrics_util.file_util.get_streamlit_file_path",
        mock_get_path,
    )
    def test_stable_id_exists_and_invalid(self):
        """Test getting a stable invalid id"""

        with (
            patch("streamlit.runtime.metrics_util.os.path.exists", return_value=True),
            patch("streamlit.runtime.metrics_util.uuid.uuid4", return_value=UUID),
            patch("streamlit.file_util.open", mock_open(read_data="")) as file_open,
            patch("streamlit.file_util.os.makedirs"),
            patch_config_options({"browser.gatherUsageStats": True}),
        ):
            machine_id = metrics_util._get_machine_id_v4()
            file_open().read.assert_called_once()
            file_open().write.assert_called_once_with(UUID)
        assert machine_id == UUID


class PageTelemetryTest(DeltaGeneratorTestCase):
    def setUp(self):
        super().setUp()
        ctx = get_script_run_ctx()
        assert ctx is not None

        ctx.reset()
        ctx.gather_usage_stats = True

    @parameterized.expand(
        [
            (10, "int"),
            (0.01, "float"),
            (True, "bool"),
            (None, "NoneType"),
            (["1"], "list"),
            ({"foo": "bar"}, "dict"),
            ("foo", "str"),
            (date.today(), "datetime.date"),
            (datetime.today().time(), "datetime.time"),
            (pd.DataFrame(), "DataFrame"),
            (pd.Series(dtype="float64"), "PandasSeries"),
            # Also support classes as input
            (date, "datetime.date"),
            (pd.DataFrame, "DataFrame"),
            (SQLConnection, "SQLConnection"),
        ]
    )
    def test_get_type_name(self, obj: object, expected_type: str):
        """Test getting the type name via _get_type_name"""
        assert metrics_util._get_type_name(obj) == expected_type

    def test_get_command_telemetry(self):
        """Test getting command telemetry via _get_command_telemetry."""
        # Test with dataframe command:
        command_metadata = metrics_util._get_command_telemetry(
            st.dataframe, "dataframe", pd.DataFrame(), width=250
        )

        assert command_metadata.name == "dataframe"
        assert len(command_metadata.args) == 2
        assert (
            str(command_metadata.args[0]).strip()
            == 'k: "data"\nt: "DataFrame"\nm: "len:0"'
        )
        assert str(command_metadata.args[1]).strip() == 'k: "width"\nt: "int"'

        # Test with text_input command:
        command_metadata = metrics_util._get_command_telemetry(
            st.text_input, "text_input", label="text input", value="foo", disabled=True
        )

        assert command_metadata.name == "text_input"
        assert len(command_metadata.args) == 3
        assert (
            str(command_metadata.args[0]).strip() == 'k: "label"\nt: "str"\nm: "len:10"'
        )
        assert (
            str(command_metadata.args[1]).strip() == 'k: "value"\nt: "str"\nm: "len:3"'
        )
        assert (
            str(command_metadata.args[2]).strip()
            == 'k: "disabled"\nt: "bool"\nm: "val:True"'
        )

    @patch("pathlib.Path.is_file", MagicMock(return_value=True))
    def test_page_constructor_telemetry(self) -> None:
        """Page records the same command name and argument metadata as the
        previous function-based st.Page."""
        st.Page(
            "foo.py",
            title="Title",
            icon="🔥",
            url_path="foo",
            default=False,
            visibility="hidden",
            help="Secret text",
        )

        ctx = get_script_run_ctx()
        assert ctx is not None
        assert len(ctx.shared.tracked_commands) == 1
        command = ctx.shared.tracked_commands[0]
        assert command.name == "Page"
        assert len(command.args) == 7
        assert str(command.args[0]).strip() == 'k: "page"\nt: "str"\nm: "len:6"'
        # ``_positional_arg_offset=1`` must place the first real argument at
        # position 0 (like a plain function), not 1 (shifted by ``self``).
        # ``str()`` above omits the proto default ``p: 0``, so assert it directly.
        assert command.args[0].p == 0
        assert str(command.args[1]).strip() == 'k: "title"\nt: "str"\nm: "len:5"'
        assert str(command.args[2]).strip() == 'k: "icon"\nt: "str"\nm: "len:1"'
        assert str(command.args[3]).strip() == 'k: "url_path"\nt: "str"\nm: "len:3"'
        assert str(command.args[4]).strip() == 'k: "default"\nt: "bool"\nm: "val:False"'
        assert str(command.args[5]).strip() == 'k: "visibility"\nt: "str"\nm: "len:6"'
        # Help is recorded by length only, never by content.
        assert str(command.args[6]).strip() == 'k: "help"\nt: "str"\nm: "len:11"'
        assert "Secret" not in str(command)

    def test_page_constructor_exception_is_tracked(self) -> None:
        """Page constructor failures retain the existing telemetry event."""
        with pytest.raises(StreamlitValueError):
            st.Page("foo.py", visibility="invalid")

        ctx = get_script_run_ctx()
        assert ctx is not None
        assert len(ctx.shared.tracked_commands) == 1
        assert ctx.shared.tracked_commands[0].name == "Page"

    @patch("pathlib.Path.is_file", MagicMock(return_value=True))
    def test_internal_page_creation_is_not_tracked(self) -> None:
        """Legacy pages-directory bootstrapping does not emit Page commands."""
        _create_page("foo.py")

        ctx = get_script_run_ctx()
        assert ctx is not None
        assert ctx.shared.tracked_commands == ()

    def test_decorated_method_positional_metadata_is_unchanged(self) -> None:
        """The Page-specific position offset does not affect other methods."""

        class Example:
            @metrics_util.gather_metrics("tracked_method")
            def tracked_method(self, value: str) -> None:
                pass

        Example().tracked_method("value")

        ctx = get_script_run_ctx()
        assert ctx is not None
        assert len(ctx.shared.tracked_commands) == 1
        assert (
            str(ctx.shared.tracked_commands[0].args[0]).strip()
            == 'k: "value"\nt: "str"\nm: "len:5"\np: 1'
        )

    def test_get_command_telemetry_custom_component_v2(self):
        """Test getting command telemetry for Custom Components v2 via _get_command_telemetry."""

        def fake_bidi_component(
            self, component_name: str, **_kwargs: Any
        ) -> None:  # pragma: no cover - never executed
            del self, component_name, _kwargs

        fake_bidi_component.__module__ = "streamlit.components.v2.bidi_component"

        # Test with a Custom Components v2 call
        command_metadata = metrics_util._get_command_telemetry(
            fake_bidi_component,
            "_bidi_component",
            MagicMock(name="delta_generator_instance"),
            "my_custom_component",
            key="test",
        )

        assert command_metadata.name == "component_v2:my_custom_component"
        assert len(command_metadata.args) == 2
        assert (
            str(command_metadata.args[0]).strip()
            == 'k: "component_name"\nt: "str"\nm: "len:19"\np: 1'
        )
        assert str(command_metadata.args[1]).strip() == 'k: "key"\nt: "str"\nm: "len:4"'

    def test_create_page_profile_message(self):
        """Test creating the page profile message via create_page_profile_message."""
        forward_msg = metrics_util.create_page_profile_message(
            commands=[
                metrics_util._get_command_telemetry(
                    st.dataframe, "dataframe", pd.DataFrame(), width=250
                )
            ],
            exec_time=1000,
            prep_time=2000,
        )

        assert len(forward_msg.page_profile.commands) == 1
        assert forward_msg.page_profile.exec_time == 1000
        assert forward_msg.page_profile.prep_time == 2000
        assert forward_msg.page_profile.commands[0].name == "dataframe"
        assert not forward_msg.page_profile.is_fragment_run

    def test_create_page_profile_message_is_fragment_run(self):
        ctx = get_script_run_ctx()
        ctx.fragment_ids_this_run = ["some_fragment_id"]

        forward_msg = metrics_util.create_page_profile_message(
            commands=[
                metrics_util._get_command_telemetry(
                    st.dataframe, "dataframe", pd.DataFrame(), width=250
                )
            ],
            exec_time=1000,
            prep_time=2000,
        )

        assert forward_msg.page_profile.is_fragment_run

    def test_gather_metrics_decorator(self):
        """The gather_metrics decorator works as expected."""
        ctx = get_script_run_ctx()
        assert ctx is not None

        @metrics_util.gather_metrics("test_function")
        def test_function(param1: int, param2: str, param3: float = 0.1) -> str:
            st.markdown("This command should not be tracked")
            st.text_input("This command should also not be tracked")
            st.text("This command should also not be tracked")
            return "foo"

        test_function(param1=10, param2="foobar")

        assert len(ctx.shared.tracked_commands) == 1
        assert ctx.shared.tracked_commands[0].name.endswith("test_function")
        assert ctx.shared.tracked_commands[0].name.startswith("external:")

        st.markdown("This function should be tracked")

        assert len(ctx.shared.tracked_commands) == 2
        assert ctx.shared.tracked_commands[0].name.endswith("test_function")
        assert ctx.shared.tracked_commands[0].name.startswith("external:")
        assert ctx.shared.tracked_commands[1].name == "markdown"

        ctx.reset()
        # Deactivate usage stats gathering
        ctx.gather_usage_stats = False

        assert len(ctx.shared.tracked_commands) == 0
        test_function(param1=10, param2="foobar")
        assert len(ctx.shared.tracked_commands) == 0

    @parameterized.expand(
        [
            (magic_funcs.transparent_write, "magic"),
            (st.cache_data.clear, "clear_data_caches"),
            (st.cache_resource.clear, "clear_resource_caches"),
            (st.session_state.__setattr__, "session_state.set_attr"),
            (st.session_state.__setitem__, "session_state.set_item"),
            (cache_data_api.DataCache.write_result, "_cache_data_object"),
            (
                cache_resource_api.ResourceCache.write_result,
                "_cache_resource_object",
            ),
            (components.html, "_html"),
            (components.iframe, "_iframe"),
            (st.query_params.__setattr__, "query_params.set_attr"),
            (st.query_params.__getattr__, "query_params.get_attr"),
            (st.query_params.__setitem__, "query_params.set_item"),
            (st.query_params.__getitem__, "query_params.get_item"),
        ]
    )
    def test_internal_api_commands(
        self, command: Callable[..., Any], expected_name: str
    ):
        """Some internal functions are also tracked and should use the correct name."""
        ctx = get_script_run_ctx()
        assert ctx is not None

        # This will always throw an exception because of missing arguments
        # This is fine since the command still get tracked
        with contextlib.suppress(Exception):
            command()

        assert len(ctx.shared.tracked_commands) > 0, (
            f"No command tracked for {expected_name}"
        )

        # Sometimes multiple commands are executed
        # so we check the full list of tracked commands
        assert expected_name in [
            tracked_commands.name for tracked_commands in ctx.shared.tracked_commands
        ], f"Command {expected_name} was not tracked."

    def test_public_api_commands(self):
        """All commands of the public API should be tracked with the correct name."""
        # Some commands are currently not tracked for various reasons:
        ignored_commands = {
            # We need to ignore `connection` because the `@gather_metrics` decorator is
            # attached to a helper function rather than the publicly-exported function,
            # which causes it not to be executed before an Exception is raised due to a
            # lack of required arguments.
            "connection",
            "spinner",
            "progress",
            "context",
            "login",
            "logout",
            # st.App is a class for creating ASGI applications, not a tracked command
            "App",
        }

        # Create a list of all public API names in the `st` module (minus
        # the ignored commands from above).
        public_api_names = sorted(
            [
                k
                for k, v in st.__dict__.items()
                if not k.startswith("_")
                and not isinstance(v, type(st))
                and k not in ignored_commands
            ]
        )

        for api_name in public_api_names:
            st_func = getattr(st, api_name)
            if not callable(st_func):
                continue

            # Reset tracked stats from previous calls.
            ctx = get_script_run_ctx()
            assert ctx is not None
            ctx.reset()
            ctx.gather_usage_stats = True

            # Call the API. This will often throw an exception due to missing
            # arguments. But that's fine: the command will still be tracked.
            with contextlib.suppress(Exception):
                st_func()

            # Assert that the API name is in the list of tracked commands.
            # (It's possible for multiple tracked commands to be issued as
            # the result of a single API call.)
            assert api_name in [cmd.name for cmd in ctx.shared.tracked_commands], (
                (
                    f"When executing `st.{api_name}()`, we expect the string "
                    f'"{api_name}" to be in the list of tracked commands.'
                ),
            )

    def test_column_config_commands(self):
        """All commands of the public column config API should be tracked with the correct name."""
        # Create a list of all public API names in the `st` module (minus
        # the ignored commands from above).
        public_api_names = sorted(
            [
                k
                for k, v in st.column_config.__dict__.items()
                if not k.startswith("_") and not isinstance(v, type(st.column_config))
            ]
        )

        for api_name in public_api_names:
            st_func = getattr(st.column_config, api_name)
            if not callable(st_func):
                continue

            # Reset tracked stats from previous calls.
            ctx = get_script_run_ctx()
            assert ctx is not None
            ctx.reset()
            ctx.gather_usage_stats = True

            # Call the API. This will often throw an exception due to missing
            # arguments. But that's fine: the command will still be tracked.
            with contextlib.suppress(Exception):
                st_func()

            # Assert that the API name is in the list of tracked commands.
            # (It's possible for multiple tracked commands to be issued as
            # the result of a single API call.)
            assert f"column_config.{api_name}" in [
                cmd.name for cmd in ctx.shared.tracked_commands
            ], (
                (
                    f"When executing `st.{api_name}()`, we expect the string "
                    f'"{api_name}" to be in the list of tracked commands.'
                ),
            )

    def test_command_tracking_limits(self):
        """Command tracking limits should be respected.

        Current limits are _MAX_TRACKED_PER_COMMAND (25) per unique command
        and _MAX_TRACKED_COMMANDS (400) in total.
        """
        ctx = get_script_run_ctx()
        assert ctx is not None
        ctx.reset()
        ctx.gather_usage_stats = True

        # Create enough unique command names to exceed _MAX_TRACKED_COMMANDS
        # when each is called _MAX_TRACKED_PER_COMMAND + 1 times.
        # With 20 commands * 25 per command = 500, which exceeds the 400 limit.
        num_unique_commands = 20
        funcs = []
        for i in range(num_unique_commands):

            def test_function() -> str:
                return "foo"

            funcs.append(
                metrics_util.gather_metrics(f"test_function_{i}", test_function)
            )

        for _ in range(metrics_util._MAX_TRACKED_PER_COMMAND + 1):
            for func in funcs:
                func()

        assert len(ctx.shared.tracked_commands) <= metrics_util._MAX_TRACKED_COMMANDS

        # Test that no individual command is tracked more than _MAX_TRACKED_PER_COMMAND
        command_counts = Counter(
            [command.name for command in ctx.shared.tracked_commands]
        ).most_common()
        assert command_counts[0][1] <= metrics_util._MAX_TRACKED_PER_COMMAND


def test_get_arg_keywords_includes_positional_only_params() -> None:
    """Include positional-only and positional-or-keyword names like ``getfullargspec().args``."""

    def func_with_posonly(a: int, b: str, /, c: float, d: bool) -> None:
        pass

    def func_without_posonly(a: int, b: str, c: float, d: bool) -> None:
        pass

    expected = ["a", "b", "c", "d"]
    assert metrics_util._get_arg_keywords(func_with_posonly) == expected
    assert metrics_util._get_arg_keywords(func_without_posonly) == expected


def test_get_arg_keywords_caches_results_and_handles_bound_methods() -> None:
    """Verify caching works and bound methods include 'self' for backwards compatibility."""
    metrics_util._get_arg_keywords_cached.cache_clear()
    try:

        def simple_func(a: int, b: str) -> None:
            pass

        class MyClass:
            def my_method(self, x: int, y: str) -> None:
                pass

        # Test regular function caching
        result1 = metrics_util._get_arg_keywords(simple_func)
        result2 = metrics_util._get_arg_keywords(simple_func)
        assert result1 == ["a", "b"]
        assert result1 == result2
        cache_info = metrics_util._get_arg_keywords_cached.cache_info()
        assert cache_info.hits >= 1, "Cache should have hits for repeated calls"

        # Test bound method includes 'self' (backwards compatibility)
        obj = MyClass()
        bound_result = metrics_util._get_arg_keywords(obj.my_method)
        assert bound_result == ["self", "x", "y"], "Bound methods must include 'self'"

        # Test different bound instances share cache via __func__
        obj2 = MyClass()
        hits_before = metrics_util._get_arg_keywords_cached.cache_info().hits
        metrics_util._get_arg_keywords(obj2.my_method)
        hits_after = metrics_util._get_arg_keywords_cached.cache_info().hits
        assert hits_after > hits_before, (
            "Different instances should share cache via __func__"
        )
    finally:
        metrics_util._get_arg_keywords_cached.cache_clear()


def test_get_arg_keywords_classmethod_returns_cls() -> None:
    """Verify classmethod returns actual first parameter name 'cls', not 'self'."""

    class MyClass:
        @classmethod
        def class_method(cls, x: int) -> None:
            pass

    result = metrics_util._get_arg_keywords(MyClass.class_method)
    assert result == ["cls", "x"]


@pytest.mark.skipif(
    sys.version_info < (3, 14),
    reason="PEP 649 deferred annotation evaluation is only in Python 3.14+",
)
def test_get_arg_keywords_handles_pep649_annotations() -> None:
    """Collect argument names when PEP 649 annotations reference undefined types.

    On Python 3.14+, ``getfullargspec`` may fail on such callables; ``_get_arg_keywords``
    uses string annotations instead. See https://github.com/streamlit/streamlit/issues/14324.
    """

    def base_func(items: object, count: int) -> None:
        pass

    func = create_pep649_function(
        base_func, {"items": "UndefinedType", "count": "int", "return": "None"}
    )

    with pytest.raises((NameError, TypeError)):
        inspect.getfullargspec(func)

    assert metrics_util._get_arg_keywords(func) == ["items", "count"]


@pytest.mark.skipif(
    sys.version_info < (3, 14),
    reason="PEP 649 deferred annotation evaluation is only in Python 3.14+",
)
def test_gather_metrics_decorator_handles_pep649_annotations() -> None:
    """Decorate callables whose annotations break plain ``inspect.signature``.

    On Python 3.14+, undefined deferred annotations can raise ``NameError``; the
    decorator still wraps the callable. See https://github.com/streamlit/streamlit/issues/14324.
    """

    def base_func(items: object) -> str:
        return "result"

    func = create_pep649_function(
        base_func, {"items": "UndefinedType", "return": "str"}
    )

    with pytest.raises(NameError, match="UndefinedType"):
        inspect.signature(func)

    decorated = metrics_util.gather_metrics("test_command", func)
    assert decorated.__name__ == "base_func"
    assert decorated("test_items") == "result"


def test_installation_repr() -> None:
    """``Installation.__repr__`` delegates to ``util.repr_``."""
    inst = object.__new__(metrics_util.Installation)
    inst.installation_id_v3 = "test-v3"
    inst.installation_id_v4 = "test-v4"
    assert (
        repr(inst)
        == "Installation(installation_id_v3='test-v3', installation_id_v4='test-v4')"
    )


class _TypeUsesNameOnly:
    """Marker type; ``hasattr`` is patched to hide ``__qualname__`` in the test."""


def test_get_type_name_falls_back_to_name_without_qualname() -> None:
    """Use ``__name__`` when the type has no ``__qualname__`` (via patched ``hasattr``)."""
    real_hasattr = builtins.hasattr

    def selective_hasattr(obj: object, name: str) -> bool:
        if obj is _TypeUsesNameOnly and name == "__qualname__":
            return False
        return real_hasattr(obj, name)

    with patch("builtins.hasattr", side_effect=selective_hasattr):
        assert metrics_util._get_type_name(_TypeUsesNameOnly()) == (
            f"{_TypeUsesNameOnly.__module__}.{_TypeUsesNameOnly.__name__}"
        )


def test_get_type_name_returns_failed_when_type_introspection_raises() -> None:
    """Return ``failed`` when introspection raises (telemetry must not assume types are well-behaved)."""
    with patch(
        "streamlit.runtime.metrics_util.inspect.isclass",
        side_effect=RuntimeError("broken inspect"),
    ):
        assert metrics_util._get_type_name(object()) == "failed"


@pytest.mark.parametrize(
    "fake_module",
    [
        None,
        MagicMock(__name__=""),
    ],
    ids=["no_module", "empty_module_name"],
)
def test_get_top_level_module_returns_unknown_without_module_name(
    fake_module: object,
) -> None:
    """Return ``unknown`` when ``inspect.getmodule`` is missing or has no ``__name__``."""
    with patch(
        "streamlit.runtime.metrics_util.inspect.getmodule", return_value=fake_module
    ):

        def sample_func() -> None:
            pass

        assert metrics_util._get_top_level_module(sample_func) == "unknown"


def test_get_command_telemetry_maps_create_instance_to_component_name() -> None:
    """``create_instance`` telemetry uses ``component:<name>`` when ``self`` exposes ``name``."""
    self_arg = MagicMock()
    self_arg.name = "my_component"
    cmd = metrics_util._get_command_telemetry(
        CustomComponent.create_instance,
        "create_instance",
        self_arg,
        key="k",
    )
    assert cmd.name == "component:my_component"


def test_gather_metrics_empty_name_logs_warning_and_tracks_as_undefined() -> None:
    """Empty decorator name logs a warning and is normalized to ``undefined`` for tracking."""
    ctx = _mock_script_run_ctx()

    with (
        patch.object(metrics_util._LOGGER, "warning") as mock_warning,
        patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx),
        patch.object(metrics_util, "_get_top_level_module", return_value="streamlit"),
    ):

        @metrics_util.gather_metrics("")
        def tracked() -> str:
            return "x"

        assert tracked() == "x"

    mock_warning.assert_called_once_with("gather_metrics: name is empty")
    assert len(ctx.shared.tracked_commands) == 1
    assert ctx.shared.tracked_commands[0].name == "undefined"


def test_gather_metrics_swallows_command_telemetry_errors() -> None:
    """Failures in ``_get_command_telemetry`` are logged and do not break the wrapped call."""
    ctx = _mock_script_run_ctx()

    with (
        patch.object(metrics_util._LOGGER, "debug") as mock_debug,
        patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx),
        patch.object(
            metrics_util,
            "_get_command_telemetry",
            side_effect=RuntimeError("telemetry failed"),
        ),
    ):

        @metrics_util.gather_metrics("ok_name")
        def inner() -> int:
            return 42

        assert inner() == 42

    mock_debug.assert_called_once()
    assert mock_debug.call_args[0][0] == "Failed to collect command telemetry"
    assert ctx.shared.tracked_commands == ()


def test_gather_metrics_records_time_when_rerun_exception_raised() -> None:
    """``RerunException`` still records elapsed time on the active command telemetry."""
    ctx = _mock_script_run_ctx()

    timer_calls = iter([0.0, 0.25])
    with (
        patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx),
        # Patch the global timeit.default_timer because gather_metrics imports it
        # locally inside the function (not at module level).
        patch("timeit.default_timer", side_effect=lambda: next(timer_calls)),
    ):

        @metrics_util.gather_metrics("raises_rerun")
        def raises_rerun() -> None:
            raise RerunException(None)

        with pytest.raises(RerunException):
            raises_rerun()

    assert len(ctx.shared.tracked_commands) == 1
    assert ctx.shared.tracked_commands[0].time == metrics_util.to_microseconds(0.25)


def test_listed_command_time_goes_to_the_threads_stats(
    tracking_ctx: ScriptRunContext,
) -> None:
    """The thread's stats, which in a parallel fragment are the fragment run's,
    get the time of its listed commands only.
    """
    timer_calls = iter([0.0, 0.25, 1.0, 2.0, 3.0, 3.5])

    @metrics_util.gather_metrics("cmd")
    def cmd() -> None:
        pass

    @metrics_util.gather_metrics("other_cmd")
    def other_cmd() -> None:
        pass

    with (
        patch.object(metrics_util, "_MAX_TRACKED_PER_COMMAND", 1),
        patch("timeit.default_timer", side_effect=lambda: next(timer_calls)),
    ):
        with tracking_ctx.shared.parallel_fragments.recording_run("fragment_id") as run:
            cmd()
            # Past the per-command limit, so not listed.
            cmd()
        other_cmd()

    assert len(tracking_ctx.shared.tracked_commands) == 2
    assert run.stats.command_time == 0.25
    assert tracking_ctx.shared.stats.current_thread_stats().command_time == 0.5


def test_command_time_errors_dont_reach_the_caller(
    tracking_ctx: ScriptRunContext,
) -> None:
    """A failure while recording a command's time leaves its result, or its
    RerunException, unchanged.
    """

    @metrics_util.gather_metrics("cmd")
    def cmd() -> int:
        return 1

    @metrics_util.gather_metrics("rerun_cmd")
    def rerun_cmd() -> None:
        raise RerunException(None)

    with patch.object(
        tracking_ctx.shared.stats,
        "current_thread_stats",
        side_effect=RuntimeError("bug"),
    ) as record:
        assert cmd() == 1
        with pytest.raises(RerunException):
            rerun_cmd()

    assert record.call_count == 2


def test_nested_commands_are_suppressed_in_the_same_context(
    tracking_ctx: ScriptRunContext,
) -> None:
    """Nested commands in one execution context record only the outer command."""
    ctx = tracking_ctx
    assert ThreadState.get().command_tracking_deactivated is False

    @metrics_util.gather_metrics("inner")
    def inner() -> None:
        pass

    @metrics_util.gather_metrics("outer")
    def outer() -> None:
        assert ThreadState.get().command_tracking_deactivated is True
        inner()

    outer()

    assert _command_names(ctx) == ["outer"]
    assert ThreadState.get().command_tracking_deactivated is False


def test_parallel_contexts_record_independent_top_level_commands(
    tracking_ctx: ScriptRunContext,
) -> None:
    """Two copied execution contexts record overlapping top-level commands."""
    ctx = tracking_ctx
    overlap = threading.Barrier(2, timeout=_THREAD_TIMEOUT)
    copied_a = contextvars.copy_context()
    copied_b = contextvars.copy_context()

    @metrics_util.gather_metrics("worker_a")
    def worker_a() -> None:
        overlap.wait()
        overlap.wait()

    @metrics_util.gather_metrics("worker_b")
    def worker_b() -> None:
        overlap.wait()
        overlap.wait()

    errors: list[BaseException] = []

    def run(copied: contextvars.Context, fn: Callable[[], None]) -> None:
        try:
            setattr(threading.current_thread(), SCRIPT_RUN_CONTEXT_ATTR_NAME, ctx)
            copied.run(fn)
        except BaseException as exc:
            errors.append(exc)

    threads = [
        threading.Thread(target=run, args=(copied_a, worker_a)),
        threading.Thread(target=run, args=(copied_b, worker_b)),
    ]
    for thread in threads:
        thread.start()
    _join_threads(threads)
    if errors:
        raise errors[0]

    assert set(_command_names(ctx)) == {"worker_a", "worker_b"}


def test_finishing_one_context_does_not_reactivate_nested_tracking(
    tracking_ctx: ScriptRunContext,
) -> None:
    """One context restoring tracking must not un-suppress another context's nesting."""
    ctx = tracking_ctx
    both_inside = threading.Barrier(2, timeout=_THREAD_TIMEOUT)
    a_finished = threading.Event()
    copied_a = contextvars.copy_context()
    copied_b = contextvars.copy_context()
    errors: list[BaseException] = []

    @metrics_util.gather_metrics("nested_b")
    def nested_b() -> None:
        pass

    @metrics_util.gather_metrics("outer_a")
    def outer_a() -> None:
        both_inside.wait()

    @metrics_util.gather_metrics("outer_b")
    def outer_b() -> None:
        both_inside.wait()
        if not a_finished.wait(timeout=_THREAD_TIMEOUT):
            raise TimeoutError("outer_a did not finish")
        nested_b()

    def run_a() -> None:
        try:
            setattr(threading.current_thread(), SCRIPT_RUN_CONTEXT_ATTR_NAME, ctx)
            copied_a.run(outer_a)
        except BaseException as exc:
            errors.append(exc)
        finally:
            a_finished.set()

    def run_b() -> None:
        try:
            setattr(threading.current_thread(), SCRIPT_RUN_CONTEXT_ATTR_NAME, ctx)
            copied_b.run(outer_b)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=run_a), threading.Thread(target=run_b)]
    for thread in threads:
        thread.start()
    _join_threads(threads)
    if errors:
        raise errors[0]

    assert set(_command_names(ctx)) == {"outer_a", "outer_b"}


def test_command_tracking_flag_restored_after_exception(
    tracking_ctx: ScriptRunContext,
) -> None:
    """An exception in a tracked command must restore nested-command tracking."""
    ctx = tracking_ctx

    @metrics_util.gather_metrics("boom")
    def boom() -> None:
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        boom()

    assert ThreadState.get().command_tracking_deactivated is False
    assert _command_names(ctx) == ["boom"]

    @metrics_util.gather_metrics("after_boom")
    def after_boom() -> None:
        pass

    after_boom()
    assert _command_names(ctx) == ["boom", "after_boom"]


def test_command_tracking_flag_restored_after_rerun_exception(
    tracking_ctx: ScriptRunContext,
) -> None:
    """A RerunException must restore nested-command tracking for later commands."""
    ctx = tracking_ctx

    @metrics_util.gather_metrics("rerun_cmd")
    def rerun_cmd() -> None:
        raise RerunException(None)

    with pytest.raises(RerunException):
        rerun_cmd()

    assert ThreadState.get().command_tracking_deactivated is False
    assert _command_names(ctx) == ["rerun_cmd"]


def test_gather_metrics_without_script_run_context_does_not_raise() -> None:
    """Commands without an active ScriptRunContext stay untracked without raising."""
    with patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=None):

        @metrics_util.gather_metrics("no_ctx")
        def no_ctx() -> str:
            return "ok"

        assert no_ctx() == "ok"


def test_helper_thread_started_inside_tracked_command_records_its_own_top_level(
    tracking_ctx: ScriptRunContext,
) -> None:
    """A helper attached during an outer command still records its own top-level commands."""
    done = threading.Event()
    errors: list[BaseException] = []

    @metrics_util.gather_metrics("helper_cmd")
    def helper_cmd() -> None:
        pass

    def helper_target() -> None:
        try:
            helper_cmd()
        except BaseException as exc:
            errors.append(exc)
        finally:
            done.set()

    @metrics_util.gather_metrics("outer")
    def outer() -> None:
        helper = threading.Thread(target=helper_target)
        add_script_run_ctx(helper, tracking_ctx)
        helper.start()
        assert done.wait(timeout=_THREAD_TIMEOUT)
        _join_threads([helper])

    outer()
    if errors:
        raise errors[0]
    assert set(_command_names(tracking_ctx)) == {"outer", "helper_cmd"}


def test_gather_metrics_without_thread_state_does_not_raise() -> None:
    """A ScriptRunContext without ThreadState must not raise into the wrapped call."""
    ctx = MagicMock()
    ctx.gather_usage_stats = True
    ctx.shared = SharedRunState()
    result: list[int] = []
    error: list[BaseException] = []

    def run_in_fresh_thread() -> None:
        try:
            with patch(
                "streamlit.runtime.metrics_util.get_script_run_ctx",
                return_value=ctx,
            ):

                @metrics_util.gather_metrics("no_thread_state")
                def no_thread_state() -> int:
                    return 7

                result.append(no_thread_state())
        except BaseException as exc:
            error.append(exc)

    thread = threading.Thread(target=run_in_fresh_thread)
    thread.start()
    _join_threads([thread])
    if error:
        raise error[0]
    assert result == [7]
    assert ctx.shared.tracked_commands == ()


def _import_error_raised_from(cause: ImportError) -> ImportError:
    """Return a nameless ``ImportError`` explicitly raised from ``cause``."""
    exc = ImportError("pyplot() command requires matplotlib")
    exc.__cause__ = cause
    return exc


@metrics_util.gather_metrics("labeled_command")
def _labeled_command(label: str, *, width: int = 0) -> None:
    """Stand in for a tracked Streamlit command."""


@metrics_util.gather_metrics("callback_command")
def _callback_command(callback: Callable[..., object]) -> None:
    """Stand in for a tracked command that calls app code."""
    callback(height=1)


def _app_function(label: str) -> None:
    """Stand in for an app or third-party function."""


@pytest.mark.parametrize(
    ("func", "kwargs", "expected"),
    [
        (st.button, {"label": "a", "height": 1}, "TypeError:height"),
        (st.columns, {}, "TypeError:missing:spec"),
        (_labeled_command, {"label": "a", "height": 1}, "TypeError:height"),
        (_labeled_command, {}, "TypeError:missing:label"),
        (_app_function, {"label": "a", "height": 1}, "TypeError"),
        (_app_function, {}, "TypeError"),
        (_callback_command, {"callback": _app_function}, "TypeError"),
    ],
    ids=[
        "st-command-unexpected-kwarg",
        "st-command-missing-argument",
        "command-unexpected-kwarg",
        "command-missing-argument",
        "app-function-unexpected-kwarg",
        "app-function-missing-argument",
        "app-function-called-inside-command",
    ],
)
def test_format_uncaught_exception_suffixes_only_command_argument_errors(
    func: Callable[..., object], kwargs: dict[str, Any], expected: str
) -> None:
    """Append argument names only when a Streamlit command rejects them."""
    with pytest.raises(TypeError) as exc_info:
        func(**kwargs)
    assert metrics_util.format_uncaught_exception(exc_info.value) == expected


def test_format_uncaught_exception_ignores_command_style_message_alone() -> None:
    """A message naming a command is not enough: an app can define ``button()``.

    The suffix needs the exception to have been raised by a command call.
    """
    exc = TypeError("button() got an unexpected keyword argument 'height'")
    assert metrics_util.format_uncaught_exception(exc) == "TypeError"


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (
            TypeError("button() takes 2 positional arguments but 3 were given"),
            "TypeError",
        ),
        (
            TypeError("bad argument type for built-in operation"),
            "TypeError",
        ),
        (
            TypeError("a bytes-like object is required, not 'Figure'"),
            "TypeError",
        ),
        (
            StreamlitValueError("width", ["stretch", "content"]),
            "StreamlitValueError:width",
        ),
        (
            StreamlitValueError(
                "scope",
                ["'global'", "'session'"],
                detail="Connection class Foo has an invalid scope.",
            ),
            "StreamlitValueError:scope",
        ),
        (
            StreamlitMissingRequiredParameterError("label"),
            "StreamlitMissingRequiredParameterError:label",
        ),
        (
            StreamlitInvalidParameterTypeError("spec", "str", ["int", "list"]),
            "StreamlitInvalidParameterTypeError:spec",
        ),
        (
            StreamlitInvalidMinMaxError(10, 5),
            "StreamlitInvalidMinMaxError",
        ),
        (
            StreamlitValueOutOfRangeError("index", 5, 0, 2),
            "StreamlitValueOutOfRangeError:index",
        ),
        (
            StreamlitIncompatibleParametersError(
                "wrap=False", "unsafe_allow_html=True"
            ),
            "StreamlitIncompatibleParametersError",
        ),
        (
            StreamlitWidgetAlreadyInstantiatedError("user_key"),
            "StreamlitWidgetAlreadyInstantiatedError",
        ),
        (
            StreamlitValueAssignmentNotAllowedError("user_key"),
            "StreamlitValueAssignmentNotAllowedError",
        ),
        (
            StreamlitInvalidLayoutContextError(
                "Forms cannot be nested in other forms."
            ),
            "StreamlitInvalidLayoutContextError",
        ),
        (
            StreamlitAPIException("Failed to load secrets"),
            "StreamlitAPIException",
        ),
        (
            StreamlitAPIException(
                "Failed to load secrets",
                error_id="failed-loading-secrets-file",
            ),
            "StreamlitAPIException:failed-loading-secrets-file",
        ),
        (
            StreamlitInvalidLayoutContextError(
                "Forms cannot be nested in other forms.",
                error_id="nested-forms-not-allowed",
            ),
            "StreamlitInvalidLayoutContextError:nested-forms-not-allowed",
        ),
        (
            LocalizableStreamlitException(
                "Error parsing secrets file at {path}",
                path="secrets.toml",
                error_id="failed-parsing-secrets-file",
            ),
            "LocalizableStreamlitException:failed-parsing-secrets-file",
        ),
        (
            LocalizableStreamlitException(
                "Invalid {parameter}",
                parameter="width",
                error_id="should-not-appear",
            ),
            "LocalizableStreamlitException:width",
        ),
        (
            ModuleNotFoundError("No module named 'pyarrow'"),
            "ModuleNotFoundError:pyarrow",
        ),
        (
            ImportError("cannot import name 'Table' from 'pyarrow'"),
            "ImportError:pyarrow",
        ),
        (
            ModuleNotFoundError("No module named 'custom_pkg'"),
            "ModuleNotFoundError",
        ),
        (
            ModuleNotFoundError(
                "No module named 'streamlit.runtime.missing'",
                name="streamlit.runtime.missing",
            ),
            "ModuleNotFoundError:streamlit.runtime.missing",
        ),
        (
            ImportError(
                "cannot import name 'Engine' from 'sqlalchemy.engine'",
                name="sqlalchemy.engine",
            ),
            "ImportError:sqlalchemy.engine",
        ),
        (
            ImportError(
                "cannot import name 'Widget' from 'custom_pkg'", name="custom_pkg"
            ),
            "ImportError",
        ),
        (
            ImportError(
                "Missing optional dependency 'matplotlib'. "
                "Styler.background_gradient requires matplotlib. "
                "Use pip or conda to install matplotlib."
            ),
            "ImportError:matplotlib",
        ),
        (
            ImportError("background_gradient requires matplotlib."),
            "ImportError:matplotlib",
        ),
        (
            ImportError(
                "Missing optional dependency 'tabulate'. "
                "Use pip or conda to install tabulate."
            ),
            "ImportError",
        ),
        (
            ImportError("numpy.core.multiarray failed to import"),
            "ImportError:numpy.core.multiarray",
        ),
        (
            _import_error_raised_from(
                ModuleNotFoundError("No module named 'matplotlib'", name="matplotlib")
            ),
            "ImportError:matplotlib",
        ),
        (
            _import_error_raised_from(
                ModuleNotFoundError("No module named 'custom_pkg'", name="custom_pkg")
            ),
            "ImportError",
        ),
        (
            AttributeError(
                "module 'streamlit' has no attribute 'foo'", name="foo", obj=st
            ),
            "AttributeError:foo",
        ),
        (
            AttributeError("module 'streamlit' has no attribute 'bar'"),
            "AttributeError:bar",
        ),
        (
            AttributeError("Widget has no attribute 'foo'", name="foo", obj=object()),
            "AttributeError",
        ),
        (
            MediaFileStorageError("Error opening 'foo.png'"),
            "MediaFileStorageError",
        ),
        (
            MediaFileStorageError("Callable execution failed"),
            "MediaFileStorageError",
        ),
        (ValueError("boom"), "ValueError"),
        (TypeError("other"), "TypeError"),
    ],
    ids=[
        "unsupported-too-many-positional",
        "unsupported-proto-type",
        "unsupported-byteslike",
        "streamlit-value-error",
        "streamlit-value-error-detail",
        "streamlit-missing-required-parameter",
        "invalid-parameter-type",
        "invalid-min-max",
        "value-out-of-range",
        "incompatible-parameters",
        "widget-already-instantiated-no-key-suffix",
        "value-assignment-not-allowed-no-key-suffix",
        "invalid-context-no-command-suffix",
        "streamlit-api-exception-plain",
        "streamlit-api-exception-error-id",
        "streamlit-api-exception-subclass-error-id",
        "localizable-error-id-without-parameter",
        "localizable-parameter-takes-precedence-over-error-id",
        "modulenotfound-message-fallback",
        "import-error-message-fallback",
        "modulenotfound-private-module",
        "modulenotfound-streamlit-module",
        "import-error-feature-dependency",
        "import-error-private-module",
        "import-error-pandas-optional-dependency",
        "import-error-pandas-styler-matplotlib",
        "import-error-pandas-optional-private-module",
        "import-error-numpy-c-api",
        "import-error-raised-from-streamlit-module",
        "import-error-raised-from-private-module",
        "streamlit-attribute-structured",
        "streamlit-attribute-message-fallback",
        "non-streamlit-attribute",
        "media-file-storage",
        "media-file-other",
        "plain-value-error",
        "other-type-error",
    ],
)
def test_format_uncaught_exception(exc: BaseException, expected: str) -> None:
    """Return ``ExceptionType:<param>`` for known parameter failures; otherwise the bare type name."""
    assert metrics_util.format_uncaught_exception(exc) == expected


def test_format_uncaught_exception_swallows_enrichment_errors() -> None:
    """Enrichment failures fall back to the bare type name and never raise."""

    class BrokenTypeError(TypeError):
        def __str__(self) -> str:
            raise RuntimeError("broken str")

    class BrokenStreamlitValueError(StreamlitValueError):
        @property
        def exec_kwargs(self) -> dict[str, Any]:  # type: ignore[override]
            raise RuntimeError("broken exec_kwargs")

    assert (
        metrics_util.format_uncaught_exception(BrokenTypeError("unused"))
        == "BrokenTypeError"
    )
    # Bypass StreamlitValueError.__init__; only the type is needed for isinstance.
    broken_value_error = BrokenStreamlitValueError.__new__(BrokenStreamlitValueError)
    assert (
        metrics_util.format_uncaught_exception(broken_value_error)
        == "BrokenStreamlitValueError"
    )


@pytest.mark.parametrize("server_mode", ["tornado", "starlette-app"])
def test_create_page_profile_message_sets_server_mode(server_mode: str) -> None:
    """``server_mode`` is copied from ``config._server_mode`` when it is set."""
    with patch.object(config, "_server_mode", server_mode):
        msg = metrics_util.create_page_profile_message([], 0, 0)
        assert msg.page_profile.server_mode == server_mode


def test_format_uncaught_exception_import_error_without_extractable_module() -> None:
    """An ``ImportError`` with no module name, matching message, or cause stays unsuffixed."""
    exc = ImportError("unexpected dynamic import failure")

    assert metrics_util.format_uncaught_exception(exc) == "ImportError"


def test_create_page_profile_message_sets_uncaught_exception() -> None:
    """``uncaught_exception`` is forwarded into the page profile proto when provided."""
    exc_text = "ValueError: boom"
    msg = metrics_util.create_page_profile_message(
        [], 0, 0, uncaught_exception=exc_text
    )
    assert msg.page_profile.uncaught_exception == exc_text


def test_attributions_to_check_has_no_duplicates() -> None:
    """Every attribution name is listed once."""
    duplicates = [
        name
        for name, count in Counter(metrics_util._ATTRIBUTIONS_TO_CHECK).items()
        if count > 1
    ]
    assert duplicates == []


def test_create_page_profile_message_reports_imported_attributions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Report names from ``_ATTRIBUTIONS_TO_CHECK`` present in ``sys.modules``,
    including dotted submodule names, and exclude everything else.
    """
    # Make sure a listed module is absent even if it is installed and imported.
    monkeypatch.delitem(sys.modules, "pyathena", raising=False)
    monkeypatch.setitem(sys.modules, "trino", MagicMock())
    monkeypatch.setitem(sys.modules, "google.cloud.bigquery", MagicMock())
    monkeypatch.setitem(sys.modules, "not_a_listed_package", MagicMock())

    msg = metrics_util.create_page_profile_message([], 0, 0)

    attributions = set(msg.page_profile.attributions)
    assert {"trino", "google.cloud.bigquery"} <= attributions
    assert "pyathena" not in attributions
    assert "not_a_listed_package" not in attributions
    assert attributions <= set(metrics_util._ATTRIBUTIONS_TO_CHECK)


def test_create_page_profile_message_attributes_psycopg_by_import_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Attribute Psycopg 3 under its actual import name, ``psycopg``."""
    monkeypatch.setitem(sys.modules, "psycopg", MagicMock())
    monkeypatch.setitem(sys.modules, "psycopg3", MagicMock())

    msg = metrics_util.create_page_profile_message([], 0, 0)

    assert "psycopg" in msg.page_profile.attributions
    assert "psycopg3" not in msg.page_profile.attributions


def test_create_page_profile_message_reports_agent_api_usage() -> None:
    """``agent_api_usage`` carries the process's agent API counts, and is unset
    while nothing has been counted.
    """
    with usage_counts.fresh(), patch_config_options(usage_counts.USAGE_STATS_ON):
        before = metrics_util.create_page_profile_message([], 0, 0)
        agent_usage.record_interaction("http")
        agent_usage.record("sessions")
        after = metrics_util.create_page_profile_message([], 0, 0)

    assert not before.page_profile.HasField("agent_api_usage")
    reported = after.page_profile.agent_api_usage
    assert reported.http_interactions == 1
    assert reported.mcp_interactions == 0
    assert reported.sessions == 1
    assert reported.instance_id


def test_create_page_profile_message_reports_server_uptime() -> None:
    """The page profile carries the server uptime passed in for the run."""
    msg = metrics_util.create_page_profile_message([], 0, 0, server_uptime_seconds=42)

    assert msg.page_profile.server_uptime_seconds == 42


def test_create_page_profile_message_reports_cache_usage() -> None:
    """``cache_usage`` carries the run's totals per cache type, in microseconds."""
    ctx = create_mock_script_run_ctx()
    stats = ctx.shared.stats.current_thread_stats().cache
    stats.open_call(0.0)
    stats.cache_data.calls = 5
    stats.cache_data.hits = 2
    stats.cache_data.misses = 3
    stats.cache_data.stale_hits = 1
    stats.cache_data.expired_misses = 1
    stats.cache_data.add_expired_compute_time(1.5, 1.0)
    stats.cache_data.evicted_misses = 2
    stats.cache_data.evicted_miss_compute_time = 0.5
    stats.cache_data.compute_time = 1.5
    stats.cache_data.longest_compute_time = 1.0
    stats.cache_data.wait_time = 0.25
    stats.cache_data.overhead_time = 0.001
    stats.close_call(2.0, 1.751)
    stats.async_overlap_time = 0.125

    with patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx):
        msg = metrics_util.create_page_profile_message([], 0, 0)

    usage = msg.page_profile.cache_usage
    assert not usage.HasField("cache_resource")
    assert usage.cache_data.hits == 2
    assert usage.cache_data.misses == 3
    assert usage.cache_data.stale_hits == 1
    assert usage.cache_data.expired_misses == 1
    assert usage.cache_data.evicted_misses == 2
    assert usage.cache_data.evicted_miss_compute_time == 500_000
    assert list(usage.cache_data.expired_miss_compute_time_by_staleness) == [
        0,
        1_000_000,
        0,
        0,
        0,
    ]
    assert usage.cache_data.compute_time == 1_500_000
    assert usage.cache_data.longest_compute_time == 1_000_000
    assert usage.cache_data.wait_time == 250_000
    assert usage.cache_data.overhead_time == 1_000
    # The compute, wait and overhead times minus the async overlap.
    assert usage.time == pytest.approx(1_626_000, abs=1)


def test_create_page_profile_message_sends_no_staleness_without_expired_misses() -> (
    None
):
    """A cache type with no expired misses sends an empty staleness list."""
    ctx = create_mock_script_run_ctx()
    stats = ctx.shared.stats.current_thread_stats().cache
    stats.cache_resource.calls = 1
    stats.cache_resource.misses = 1
    stats.cache_resource.compute_time = 0.5

    with patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx):
        msg = metrics_util.create_page_profile_message([], 0, 0)

    usage = msg.page_profile.cache_usage.cache_resource
    assert usage.misses == 1
    assert list(usage.expired_miss_compute_time_by_staleness) == []


def test_create_page_profile_message_reports_query_usage() -> None:
    """``query_usage`` carries the run's query totals across threads, with
    times in microseconds.
    """
    ctx = create_mock_script_run_ctx()
    totals = ctx.shared.stats.current_thread_stats().query
    # Distinct values, so that copying one field into another fails.
    totals.queries = 15
    totals.time = 2.5
    totals.time_in_cache = 1.0
    totals.time_in_commands = 0.5
    totals.longest_time = 2.0

    def worker() -> None:
        ctx.shared.stats.current_thread_stats().query.queries = 2

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(5)

    with patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx):
        msg = metrics_util.create_page_profile_message([], 0, 0)

    usage = msg.page_profile.query_usage
    assert usage.queries == 17
    assert usage.time == 2_500_000
    assert usage.time_in_cache == 1_000_000
    assert usage.time_in_commands == 500_000
    assert usage.longest_time == 2_000_000


def test_create_page_profile_message_reports_snowflake_queries() -> None:
    """``snowflake_queries`` lists the run's queries in order, with their app
    frames, and the number dropped past the limit.
    """
    ctx = create_mock_script_run_ctx()
    log = ctx.shared.stats.snowflake_queries
    records = [
        SnowflakeQueryRecord(
            query_id="query-1",
            run_location=SnowflakeQuery.FRAGMENT,
            in_cache=True,
            in_command=False,
            app_frames=(("0123456789ab", 12), ("ba9876543210", 3)),
        ),
        SnowflakeQueryRecord(
            query_id="query-2",
            run_location=SnowflakeQuery.MAIN_SCRIPT,
            in_cache=False,
            in_command=True,
            app_frames=(),
        ),
    ]
    with patch.object(query_run_stats, "MAX_SNOWFLAKE_QUERIES", 2):
        for record in records:
            index = log.reserve()
            assert index is not None
            log.set(index, record)
        assert log.reserve() is None

    with patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx):
        msg = metrics_util.create_page_profile_message([], 0, 0)

    expected = SnowflakeQueries(
        queries=[
            SnowflakeQuery(
                query_id="query-1",
                run_location=SnowflakeQuery.FRAGMENT,
                in_cache=True,
                app_frames=[
                    SourceLocation(file_hash="0123456789ab", line=12),
                    SourceLocation(file_hash="ba9876543210", line=3),
                ],
            ),
            SnowflakeQuery(query_id="query-2", in_command=True),
        ],
        dropped=1,
    )
    assert msg.page_profile.snowflake_queries == expected


def test_create_page_profile_message_lists_fragment_rerun_ids() -> None:
    """``fragment_rerun`` lists the fragment IDs in run order and counts the
    ones past the limit as dropped.
    """
    ctx = create_mock_script_run_ctx()
    ctx.shared.fragment_rerun_ids.extend(["frag-b", "frag-a", "frag-c"])

    with (
        patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx),
        patch.object(metrics_util, "_MAX_FRAGMENT_RERUN_IDS", 2),
    ):
        msg = metrics_util.create_page_profile_message([], 0, 0)

    assert msg.page_profile.fragment_rerun == FragmentRerun(
        fragment_ids=["frag-b", "frag-a"], dropped=1
    )


def test_create_page_profile_message_leaves_usage_and_uptime_unset() -> None:
    """``cache_usage``, ``query_usage``, ``snowflake_queries``,
    ``fragment_rerun`` and ``server_uptime_seconds`` stay unset without cached
    calls, queries, fragment reruns or a known uptime.
    """
    ctx = create_mock_script_run_ctx()

    with patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx):
        msg = metrics_util.create_page_profile_message([], 0, 0)

    assert not msg.page_profile.HasField("cache_usage")
    assert not msg.page_profile.HasField("query_usage")
    assert not msg.page_profile.HasField("snowflake_queries")
    assert not msg.page_profile.HasField("fragment_rerun")
    assert not msg.page_profile.HasField("server_uptime_seconds")


def _record_parallel_fragment_run(
    ctx: ScriptRunContext,
    *,
    command_time: float = 0.0,
    compute_time: float = 0.0,
    wait_time: float = 0.0,
    async_overlap_time: float = 0.0,
    query_time: float = 0.0,
    fragment_id: str = "frag-a",
) -> ParallelFragmentRunStats:
    """Record a finished parallel fragment run with one cached call of each type,
    and two queries taking ``query_time`` between them: three quarters of it in
    cache, and a quarter in commands.
    """
    with ctx.shared.parallel_fragments.recording_run(fragment_id) as run:
        thread_stats = ctx.shared.stats.current_thread_stats()
        thread_stats.command_time = command_time
        stats = thread_stats.cache
        stats.async_overlap_time = async_overlap_time
        stats.cache_data.calls = 1
        stats.cache_data.compute_time = compute_time
        stats.cache_data.overhead_time = 0.001
        stats.cache_resource.calls = 1
        stats.cache_resource.wait_time = wait_time
        stats.cache_resource.overhead_time = 0.001
        query_stats = thread_stats.query
        query_stats.queries = 2
        query_stats.time = query_time
        query_stats.time_in_cache = query_time * 0.75
        query_stats.time_in_commands = query_time * 0.25
    return run


def test_create_page_profile_message_reports_parallel_fragments() -> None:
    """Each parallel fragment run reports its own times, in microseconds."""
    ctx = create_mock_script_run_ctx()
    run_start = time.perf_counter()
    first = _record_parallel_fragment_run(
        ctx,
        command_time=0.25,
        compute_time=1.5,
        async_overlap_time=0.125,
        query_time=1.0,
    )
    second = _record_parallel_fragment_run(ctx, wait_time=0.5, fragment_id="frag-b")
    ctx.shared.parallel_fragments.add_wait_time(0.75)

    with patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx):
        msg = metrics_util.create_page_profile_message([], 0, 0, run_start=run_start)

    usage = msg.page_profile.parallel_fragment_usage
    assert usage.run_count == 2
    assert usage.wait_time == 750_000
    assert not usage.HasField("overflow")
    first_entry, second_entry = usage.runs
    assert (first_entry.fragment_id, second_entry.fragment_id) == ("frag-a", "frag-b")
    assert first_entry.start_time == metrics_util.to_microseconds(
        first.start - run_start
    )
    assert second_entry.start_time >= first_entry.start_time
    assert first_entry.exec_time == metrics_util.to_microseconds(
        first.end - first.start
    )
    # Both cache types are combined, and the async overlap is subtracted.
    assert first_entry.command_time == 250_000
    # Truncating to microseconds can round a time down by one.
    assert first_entry.cache_time == pytest.approx(1_377_000, abs=1)
    assert second_entry.cache_time == pytest.approx(502_000, abs=1)
    assert usage.cache_usage.cache_data.compute_time == 1_500_000
    assert usage.cache_usage.cache_resource.wait_time == 500_000
    assert usage.cache_usage.time == pytest.approx(1_879_000, abs=1)
    assert msg.page_profile.cache_usage.time == pytest.approx(1_879_000, abs=1)
    # The run totals still include the fragments' queries.
    assert (
        first_entry.query_time,
        first_entry.query_time_in_cache,
        first_entry.query_time_in_commands,
    ) == (1_000_000, 750_000, 250_000)
    assert second_entry.query_time == 0
    assert msg.page_profile.query_usage.queries == 4
    assert msg.page_profile.query_usage.time == 1_000_000
    assert second.end is not None


def test_create_page_profile_message_adds_parallel_fragments_past_the_limit() -> None:
    """Runs past the limit are added together into ``overflow``."""
    ctx = create_mock_script_run_ctx()
    run_start = time.perf_counter()
    for command_time in (0.25, 0.5, 1.0):
        _record_parallel_fragment_run(
            ctx,
            command_time=command_time,
            compute_time=command_time,
            async_overlap_time=command_time / 2,
            query_time=command_time,
        )

    with (
        patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx),
        patch.object(metrics_util, "_MAX_PARALLEL_FRAGMENT_RUNS", 1),
    ):
        msg = metrics_util.create_page_profile_message([], 0, 0, run_start=run_start)

    usage = msg.page_profile.parallel_fragment_usage
    assert usage.run_count == 3
    assert [entry.command_time for entry in usage.runs] == [250_000]
    assert usage.overflow.command_time == 1_500_000
    # Compute (0.5s and 1s) plus overhead, minus the overlap (0.25s and 0.5s).
    assert usage.overflow.cache_time == pytest.approx(754_000, abs=1)
    assert usage.overflow.query_time == 1_500_000
    assert usage.overflow.query_time_in_cache == 1_125_000
    assert usage.overflow.query_time_in_commands == 375_000
    assert usage.overflow.start_time == 0
    assert usage.overflow.fragment_id == ""
    assert usage.cache_usage.cache_data.compute_time == 1_750_000


def test_page_profile_reports_main_script_longest_times_separately() -> None:
    """The page-level longest times are the max over every thread, and the main
    script's longest times are still reported when a parallel fragment has the
    longer call.
    """
    ctx = create_mock_script_run_ctx()
    main = ctx.shared.stats.current_thread_stats()
    main.cache.cache_data.calls = 2
    main.cache.cache_data.misses = 2
    main.cache.cache_data.compute_time = 2.0
    main.cache.cache_data.longest_compute_time = 1.5
    main.cache.cache_resource.calls = 1
    main.cache.cache_resource.misses = 1
    main.cache.cache_resource.compute_time = 0.25
    main.cache.cache_resource.longest_compute_time = 0.25
    main.query.queries = 2
    main.query.time = 0.7
    main.query.longest_time = 0.4

    def worker() -> None:
        stats = ctx.shared.stats.current_thread_stats()
        stats.cache.cache_data.calls = 1
        stats.cache.cache_data.misses = 1
        stats.cache.cache_data.compute_time = 2.5
        stats.cache.cache_data.longest_compute_time = 2.5
        stats.query.queries = 1
        stats.query.time = 0.2
        stats.query.longest_time = 0.2

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(5)

    with ctx.shared.parallel_fragments.recording_run("fragment_id"):
        fragment_cache = ctx.shared.stats.current_thread_stats().cache
        fragment_cache.cache_data.calls = 1
        fragment_cache.cache_data.misses = 1
        fragment_cache.cache_data.compute_time = 4.0
        fragment_cache.cache_data.longest_compute_time = 4.0
        fragment_cache.cache_resource.calls = 1
        fragment_cache.cache_resource.misses = 1
        fragment_cache.cache_resource.compute_time = 0.1
        fragment_cache.cache_resource.longest_compute_time = 0.1
        fragment_query = ctx.shared.stats.current_thread_stats().query
        fragment_query.queries = 1
        fragment_query.time = 1.5
        fragment_query.longest_time = 1.5

    with patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx):
        msg = metrics_util.create_page_profile_message(
            [], 0, 0, run_start=time.perf_counter()
        )

    profile = msg.page_profile
    cache_data = profile.cache_usage.cache_data
    assert cache_data.compute_time == 8_500_000
    assert cache_data.longest_compute_time == 4_000_000
    cache_resource = profile.cache_usage.cache_resource
    assert cache_resource.compute_time == 350_000
    assert cache_resource.longest_compute_time == 250_000
    assert profile.query_usage.time == 2_400_000
    assert profile.query_usage.longest_time == 1_500_000

    fragments = profile.parallel_fragment_usage
    assert fragments.cache_usage.cache_data.longest_compute_time == 4_000_000
    assert fragments.cache_usage.cache_resource.longest_compute_time == 100_000
    assert fragments.runs[0].longest_query_time == 1_500_000
    assert fragments.main_cache_data_longest_compute_time == 2_500_000
    assert fragments.main_cache_resource_longest_compute_time == 250_000
    assert fragments.main_longest_query_time == 400_000


def test_page_profile_reports_no_longest_without_misses_or_timed_queries() -> None:
    """A run with only cache hits leaves the longest miss at 0, and a run with
    no queries leaves query usage unset.
    """
    ctx = create_mock_script_run_ctx()
    stats = ctx.shared.stats.current_thread_stats().cache
    stats.cache_data.calls = 1
    stats.cache_data.hits = 1

    with patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx):
        msg = metrics_util.create_page_profile_message([], 0, 0)

    profile = msg.page_profile
    assert profile.cache_usage.cache_data.hits == 1
    assert profile.cache_usage.cache_data.longest_compute_time == 0
    assert profile.cache_usage.cache_data.compute_time == 0
    assert not profile.HasField("query_usage")
    assert not profile.HasField("parallel_fragment_usage")


def test_overflow_longest_query_is_the_max() -> None:
    """Runs combined into overflow keep the longest query, and sum the time."""
    ctx = create_mock_script_run_ctx()
    run_start = time.perf_counter()
    for longest, total in ((0.25, 0.4), (1.5, 2.0), (0.4, 0.4)):
        run = _record_parallel_fragment_run(ctx, query_time=total)
        run.stats.query.longest_time = longest

    with (
        patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx),
        patch.object(metrics_util, "_MAX_PARALLEL_FRAGMENT_RUNS", 1),
    ):
        msg = metrics_util.create_page_profile_message([], 0, 0, run_start=run_start)

    usage = msg.page_profile.parallel_fragment_usage
    assert usage.runs[0].query_time == 400_000
    assert usage.runs[0].longest_query_time == 250_000
    assert usage.overflow.query_time == 2_400_000
    assert usage.overflow.longest_query_time == 1_500_000
    assert msg.page_profile.query_usage.time == 2_800_000
    assert msg.page_profile.query_usage.longest_time == 1_500_000
    assert usage.main_longest_query_time == 0


def test_create_page_profile_message_reports_unfinished_parallel_fragment() -> None:
    """A run still going when the profile is built counts up to then."""
    ctx = create_mock_script_run_ctx()
    run_start = time.perf_counter()
    with (
        ctx.shared.parallel_fragments.recording_run("fragment_id") as run,
        patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx),
    ):
        msg = metrics_util.create_page_profile_message([], 0, 0, run_start=run_start)
        built = time.perf_counter()

    (entry,) = msg.page_profile.parallel_fragment_usage.runs
    assert 0 < entry.exec_time <= metrics_util.to_microseconds(built - run.start)
    assert not entry.HasField("cpu_time")


@pytest.mark.parametrize(
    "run_start", [None, 0.0], ids=["without run_start", "without fragments"]
)
def test_create_page_profile_message_leaves_parallel_fragment_usage_unset(
    run_start: float | None,
) -> None:
    """Unset when no parallel fragment ran, or without the run's start."""
    ctx = create_mock_script_run_ctx()
    if run_start is None:
        _record_parallel_fragment_run(ctx)

    with patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx):
        msg = metrics_util.create_page_profile_message([], 0, 0, run_start=run_start)

    assert not msg.page_profile.HasField("parallel_fragment_usage")


def test_create_page_profile_message_sends_zero_uptime() -> None:
    """An uptime of 0, the server's first second, is still sent."""
    msg = metrics_util.create_page_profile_message([], 0, 0, server_uptime_seconds=0)

    assert msg.page_profile.HasField("server_uptime_seconds")
    assert msg.page_profile.server_uptime_seconds == 0


_CPU_FIELDS: Final = (
    "script_cpu_time",
    "command_cpu_time",
    "parallel_fragment_cpu_time",
    "process_cpu_time",
)


def _fake_cpu_clock() -> MagicMock:
    """A thread CPU clock that advances one second per reading."""
    return MagicMock(side_effect=itertools.count())


def _record_attached_thread_command_cpu_time(
    ctx: ScriptRunContext, command_cpu_time: float | None
) -> None:
    """Record command CPU time on a thread outside the script thread and
    parallel fragment runs, like one attached with ``add_script_run_ctx``.
    """

    def record() -> None:
        ctx.shared.stats.current_thread_stats().command_cpu_time = command_cpu_time

    thread = threading.Thread(target=record)
    thread.start()
    _join_threads([thread])


def _create_profile_with_cpu_times(
    ctx: ScriptRunContext, *, can_read_end_clocks: bool = True
) -> PageProfile:
    """Build a profile whose CPU clocks advanced by 2s on the script thread and
    5s in the process.
    """
    with patch("streamlit.runtime.metrics_util.get_script_run_ctx", return_value=ctx):
        return metrics_util.create_page_profile_message(
            [],
            0,
            0,
            run_start=time.perf_counter(),
            cpu_start=metrics_util.CpuClocks(thread=1.0, process=2.0),
            cpu_end=(
                metrics_util.CpuClocks(thread=3.0, process=7.0)
                if can_read_end_clocks
                else None
            ),
        ).page_profile


def test_create_page_profile_message_reports_cpu_times() -> None:
    """Command CPU time adds up the script thread's and fragment runs' records,
    leaving out attached threads, even one whose clock read failed. Each
    fragment run reports its own CPU time.
    """
    ctx = create_mock_script_run_ctx()
    ctx.shared.stats.current_thread_stats().command_cpu_time = 0.25
    _record_attached_thread_command_cpu_time(ctx, 4.0)
    _record_attached_thread_command_cpu_time(ctx, None)
    with patch.object(run_stats, "_thread_cpu_clock", _fake_cpu_clock()):
        with ctx.shared.parallel_fragments.recording_run("fragment_id"):
            ctx.shared.stats.current_thread_stats().command_cpu_time = 0.5
        _record_parallel_fragment_run(ctx)

    profile = _create_profile_with_cpu_times(ctx)

    assert profile.script_cpu_time == 2_000_000
    assert profile.command_cpu_time == 750_000
    assert profile.parallel_fragment_cpu_time == 2_000_000
    assert profile.process_cpu_time == 5_000_000
    assert [run.cpu_time for run in profile.parallel_fragment_usage.runs] == [
        1_000_000,
        1_000_000,
    ]


def test_create_page_profile_message_sends_zero_cpu_times() -> None:
    """A run without commands or parallel fragments still sends 0."""
    profile = _create_profile_with_cpu_times(create_mock_script_run_ctx())

    assert profile.HasField("command_cpu_time")
    assert profile.command_cpu_time == 0
    assert profile.HasField("parallel_fragment_cpu_time")
    assert profile.parallel_fragment_cpu_time == 0


def test_create_page_profile_message_leaves_cpu_times_unset_without_start() -> None:
    """Without the CPU clocks from the run's start, no CPU field is set."""
    profile = metrics_util.create_page_profile_message([], 0, 0).page_profile

    for field in _CPU_FIELDS:
        assert not profile.HasField(field)


@pytest.mark.parametrize(
    "missing",
    ["end clocks", "script command", "fragment run"],
)
def test_create_page_profile_message_leaves_cpu_times_unset_when_one_is_missing(
    missing: str,
) -> None:
    """The CPU fields are set together, so one missing CPU time leaves them all
    unset.
    """
    ctx = create_mock_script_run_ctx()
    if missing == "script command":
        ctx.shared.stats.current_thread_stats().command_cpu_time = None
    if missing == "fragment run":
        with patch.object(run_stats, "_thread_cpu_clock", None):
            _record_parallel_fragment_run(ctx)

    profile = _create_profile_with_cpu_times(
        ctx, can_read_end_clocks=missing != "end clocks"
    )

    for field in _CPU_FIELDS:
        assert not profile.HasField(field)


def test_create_page_profile_message_adds_overflow_cpu_times() -> None:
    """Runs past the limit add their CPU times into ``overflow``, which is
    unset when any of them has none.
    """
    ctx = create_mock_script_run_ctx()
    with patch.object(run_stats, "_thread_cpu_clock", _fake_cpu_clock()):
        for _ in range(3):
            _record_parallel_fragment_run(ctx)

    with patch.object(metrics_util, "_MAX_PARALLEL_FRAGMENT_RUNS", 1):
        profile = _create_profile_with_cpu_times(ctx)
        with patch.object(run_stats, "_thread_cpu_clock", None):
            _record_parallel_fragment_run(ctx)
        profile_with_missing = _create_profile_with_cpu_times(ctx)

    usage = profile.parallel_fragment_usage
    assert [run.cpu_time for run in usage.runs] == [1_000_000]
    assert usage.overflow.cpu_time == 2_000_000
    assert profile.parallel_fragment_cpu_time == 3_000_000
    usage_with_missing = profile_with_missing.parallel_fragment_usage
    assert usage_with_missing.run_count == 4
    assert not usage_with_missing.overflow.HasField("cpu_time")


def test_gather_metrics_records_command_cpu_time(
    tracking_ctx: ScriptRunContext,
) -> None:
    """Each listed command adds the CPU time between its start and end to its
    thread's stats, and a nested command adds nothing on top of the outer one.
    """

    @metrics_util.gather_metrics("inner")
    def inner() -> None:
        pass

    @metrics_util.gather_metrics("outer")
    def outer() -> None:
        inner()

    with patch.object(run_stats, "_thread_cpu_clock", _fake_cpu_clock()):
        outer()
        outer()

    assert _command_names(tracking_ctx) == ["outer", "outer"]
    assert tracking_ctx.shared.stats.current_thread_stats().command_cpu_time == 2.0


def test_gather_metrics_records_command_cpu_time_on_rerun(
    tracking_ctx: ScriptRunContext,
) -> None:
    """A command stopped by a rerun still records its CPU time, like its time."""

    @metrics_util.gather_metrics("raises_rerun")
    def raises_rerun() -> None:
        raise RerunException(None)

    with (
        patch.object(run_stats, "_thread_cpu_clock", _fake_cpu_clock()),
        pytest.raises(RerunException),
    ):
        raises_rerun()

    assert tracking_ctx.shared.stats.current_thread_stats().command_cpu_time == 1.0


def test_gather_metrics_skips_command_cpu_time_on_other_exceptions(
    tracking_ctx: ScriptRunContext,
) -> None:
    """A command that raises records neither its time nor its CPU time."""

    @metrics_util.gather_metrics("raises")
    def raises() -> None:
        raise ValueError("boom")

    with (
        patch.object(run_stats, "_thread_cpu_clock", _fake_cpu_clock()),
        pytest.raises(ValueError, match="boom"),
    ):
        raises()

    assert tracking_ctx.shared.tracked_commands[0].time == 0
    assert tracking_ctx.shared.stats.current_thread_stats().command_cpu_time == 0.0


def test_gather_metrics_skips_command_cpu_time_beyond_per_command_limit(
    tracking_ctx: ScriptRunContext,
) -> None:
    """Calls left out of the listed commands don't read the CPU clock, so
    command CPU time covers the same calls as the command times.
    """

    @metrics_util.gather_metrics("repeated")
    def repeated() -> None:
        pass

    clock = _fake_cpu_clock()
    with (
        patch.object(metrics_util, "_MAX_TRACKED_PER_COMMAND", 2),
        patch.object(run_stats, "_thread_cpu_clock", clock),
    ):
        for _ in range(5):
            repeated()

    assert _command_names(tracking_ctx) == ["repeated", "repeated"]
    assert clock.call_count == 4
    assert tracking_ctx.shared.stats.current_thread_stats().command_cpu_time == 2.0


@pytest.mark.parametrize(
    "clock_readings",
    [
        pytest.param([RuntimeError("clock"), 1.0], id="at start"),
        pytest.param([0.0, RuntimeError("clock")], id="at end"),
    ],
)
def test_gather_metrics_cpu_clock_failure_doesnt_reach_the_command(
    tracking_ctx: ScriptRunContext, clock_readings: list[Any]
) -> None:
    """A failed CPU clock read leaves the command's result and time unchanged,
    and marks the thread's command CPU time as missing.
    """

    @metrics_util.gather_metrics("command")
    def command() -> str:
        return "result"

    with patch.object(
        run_stats, "_thread_cpu_clock", MagicMock(side_effect=clock_readings)
    ):
        assert command() == "result"

    stats = tracking_ctx.shared.stats.current_thread_stats()
    assert stats.command_time > 0
    assert stats.command_cpu_time is None


def test_read_cpu_clocks_gives_none_if_either_clock_fails() -> None:
    """A missing or failing thread or process clock gives None."""
    with (
        patch.object(run_stats, "_thread_cpu_clock", MagicMock(return_value=1.5)),
        patch.object(metrics_util.time, "process_time", return_value=2.5),
    ):
        assert metrics_util.read_cpu_clocks() == metrics_util.CpuClocks(1.5, 2.5)
    with patch.object(
        run_stats, "_thread_cpu_clock", MagicMock(side_effect=RuntimeError)
    ):
        assert metrics_util.read_cpu_clocks() is None
    with patch.object(
        metrics_util.time, "process_time", side_effect=RuntimeError("clock")
    ):
        assert metrics_util.read_cpu_clocks() is None
    with patch.object(run_stats, "_thread_cpu_clock", None):
        assert metrics_util.read_cpu_clocks() is None


def _make_skill_dir(base: Path, harness_dir: str, skill_name: str) -> Path:
    """Create a ``<skill_name>/SKILL.md`` marker under ``base/harness_dir``."""
    skill_dir = base / harness_dir / skill_name
    skill_dir.mkdir(parents=True)
    marker = skill_dir / "SKILL.md"
    marker.write_text(f"---\nname: {skill_name}\n---\n")
    return marker


@pytest.fixture(autouse=True)
def _clear_skills_cache() -> Iterator[None]:
    """Reset the skill-detection cache around each test in this module section."""
    skills._detect_installed_skills_cached.cache_clear()
    skills._detect_installed_agents_cached.cache_clear()
    yield
    skills._detect_installed_skills_cached.cache_clear()
    skills._detect_installed_agents_cached.cache_clear()


@pytest.mark.parametrize("location", ["home", "app", "repo"])
@pytest.mark.parametrize(
    ("harness", "project_dir", "home_dir"),
    [
        ("agents", ".agents/skills", ".agents/skills"),
        ("claude", ".claude/skills", ".claude/skills"),
        ("codex", ".codex/skills", ".codex/skills"),
        ("copilot", ".github/skills", ".copilot/skills"),
        ("cortex", ".cortex/skills", ".snowflake/cortex/skills"),
        ("cursor", ".cursor/skills", ".cursor/skills"),
        ("devin", ".devin/skills", ".config/devin/skills"),
        ("gemini", ".gemini/skills", ".gemini/skills"),
        ("opencode", ".opencode/skills", ".config/opencode/skills"),
    ],
)
@pytest.mark.parametrize(
    "skill",
    ["developing-with-streamlit", "developing-with-streamlit-in-snowflake"],
)
def test_detect_installed_skills_emits_expected_token(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    location: str,
    harness: str,
    project_dir: str,
    home_dir: str,
    skill: str,
) -> None:
    """Each ``location:harness:skill`` combination is detected and emitted as a token."""
    home = tmp_path / "home"
    app = tmp_path / "repo" / "app"
    repo = tmp_path / "repo"
    home.mkdir()
    app.mkdir(parents=True)
    (repo / ".git").mkdir()

    roots = {"home": home, "app": app, "repo": repo}
    harness_dir = home_dir if location == "home" else project_dir
    _make_skill_dir(roots[location], harness_dir, skill)
    if location == "home":
        # Home skills only count once the harness's own home dir exists, which is
        # not always the skills dir's parent (Devin Desktop keeps ~/.codeium/windsurf).
        agent_home_dir = next(row[3] for row in skills._HARNESSES if row[0] == harness)
        (home / agent_home_dir).mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("HOME", str(home))
    tokens = skills.detect_installed_skills(str(app))

    # Exactly one marker is planted, so assert the full list (``==`` not ``in``)
    # to also catch a spurious extra token bleeding in from another root.
    assert tokens == [f"{location}:{harness}:{skill}"]


def test_detect_installed_skills_empty_when_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Returns an empty list when no skills markers exist anywhere."""
    home = tmp_path / "home"
    app = tmp_path / "app"
    home.mkdir()
    app.mkdir()

    monkeypatch.setenv("HOME", str(home))
    assert skills.detect_installed_skills(str(app)) == []


def test_detect_installed_skills_ignores_unrelated_skill_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Skills with names outside ``_STREAMLIT_SKILL_NAMES`` must not trigger detection."""
    home = tmp_path / "home"
    home.mkdir()
    _make_skill_dir(home, ".claude/skills", "some-other-skill")

    monkeypatch.setenv("HOME", str(home))
    assert skills.detect_installed_skills(str(tmp_path / "app-missing")) == []


def test_detect_installed_skills_skips_repo_when_same_as_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the app lives directly at the git root, ``repo`` tokens are deduped against ``app``."""
    home = tmp_path / "home"
    app_and_repo = tmp_path / "proj"
    home.mkdir()
    app_and_repo.mkdir()
    (app_and_repo / ".git").mkdir()
    _make_skill_dir(app_and_repo, ".claude/skills", "developing-with-streamlit")

    monkeypatch.setenv("HOME", str(home))
    tokens = skills.detect_installed_skills(str(app_and_repo))

    assert tokens == ["app:claude:developing-with-streamlit"]


def test_detect_installed_skills_walks_up_to_repo_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Skills planted at the git-root ancestor show up under ``repo:``, not ``app:``."""
    home = tmp_path / "home"
    repo = tmp_path / "proj"
    app = repo / "nested" / "app"
    home.mkdir()
    app.mkdir(parents=True)
    (repo / ".git").mkdir()
    _make_skill_dir(repo, ".agents/skills", "developing-with-streamlit-in-snowflake")

    monkeypatch.setenv("HOME", str(home))
    tokens = skills.detect_installed_skills(str(app))

    assert tokens == ["repo:agents:developing-with-streamlit-in-snowflake"]


def test_detect_installed_skills_returns_sorted_deduped_tokens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Multiple hits across locations are returned sorted and without duplicates."""
    home = tmp_path / "home"
    repo = tmp_path / "proj"
    app = repo / "app"
    home.mkdir()
    app.mkdir(parents=True)
    (repo / ".git").mkdir()
    _make_skill_dir(home, ".cursor/skills", "developing-with-streamlit")
    _make_skill_dir(app, ".agents/skills", "developing-with-streamlit-in-snowflake")
    _make_skill_dir(repo, ".claude/skills", "developing-with-streamlit")

    monkeypatch.setenv("HOME", str(home))
    tokens = skills.detect_installed_skills(str(app))

    assert tokens == [
        "app:agents:developing-with-streamlit-in-snowflake",
        "home:cursor:developing-with-streamlit",
        "repo:claude:developing-with-streamlit",
    ]


def test_detect_installed_skills_finds_project_skills_when_home_harness_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Project-level skills are detected even when the user has no harness installed at home.

    Guards against an over-broad short-circuit that would skip app/repo
    harness checks when the corresponding home directory doesn't exist.
    """
    home = tmp_path / "home"
    repo = tmp_path / "proj"
    app = repo / "app"
    home.mkdir()
    app.mkdir(parents=True)
    (repo / ".git").mkdir()
    # Note: no ``~/.claude`` directory is created — the user has never run
    # Claude Code. But the project ships skills under its own .claude dir.
    _make_skill_dir(app, ".claude/skills", "developing-with-streamlit")
    _make_skill_dir(repo, ".claude/skills", "developing-with-streamlit-in-snowflake")

    monkeypatch.setenv("HOME", str(home))
    tokens = skills.detect_installed_skills(str(app))

    assert tokens == [
        "app:claude:developing-with-streamlit",
        "repo:claude:developing-with-streamlit-in-snowflake",
    ]


def test_detect_installed_skills_detects_symlinked_skill_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Symlinked skill directories are detected as if they were real directories."""
    home = tmp_path / "home"
    app = tmp_path / "app"
    home.mkdir()
    app.mkdir()

    # Create a real skill directory elsewhere
    real_skill = tmp_path / "external" / "developing-with-streamlit"
    real_skill.mkdir(parents=True)
    (real_skill / "SKILL.md").write_text("---\nname: developing-with-streamlit\n---\n")

    # Symlink it into the .claude/skills directory
    skills_dir = app / ".claude" / "skills"
    skills_dir.mkdir(parents=True)
    try:
        (skills_dir / "developing-with-streamlit").symlink_to(
            real_skill, target_is_directory=True
        )
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks not supported in this environment")

    monkeypatch.setenv("HOME", str(home))
    tokens = skills.detect_installed_skills(str(app))

    assert tokens == ["app:claude:developing-with-streamlit"]


@pytest.mark.parametrize(
    "detected",
    [[], ["home:claude:developing-with-streamlit"]],
)
def test_create_page_profile_message_sets_installed_skills(
    detected: list[str],
) -> None:
    """``installed_skills`` is populated from the detection helper."""
    with patch(
        "streamlit.web.skills.detect_installed_skills",
        return_value=detected,
    ):
        msg = metrics_util.create_page_profile_message([], 0, 0)
    assert list(msg.page_profile.installed_skills) == detected


@pytest.mark.parametrize(
    ("harness", "marker_dir"),
    [
        ("agents", ".agents"),
        ("claude", ".claude"),
        ("codex", ".codex"),
        ("copilot", ".copilot"),
        ("cortex", ".snowflake/cortex"),
        ("cursor", ".cursor"),
        ("devin", ".codeium/windsurf"),
        ("gemini", ".gemini"),
        ("opencode", ".config/opencode"),
    ],
)
def test_detect_installed_agents_finds_each_harness(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    harness: str,
    marker_dir: str,
) -> None:
    """Each harness is detected when its home-level marker directory exists."""
    home = tmp_path / "home"
    (home / marker_dir).mkdir(parents=True)

    monkeypatch.setenv("HOME", str(home))
    assert skills.detect_installed_agents() == [harness]


def test_detect_installed_agents_empty_when_no_harnesses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Returns an empty list when no harness marker directories exist."""
    home = tmp_path / "home"
    home.mkdir()

    monkeypatch.setenv("HOME", str(home))
    assert skills.detect_installed_agents() == []


def test_detect_installed_agents_ignores_plain_snowflake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``.snowflake`` without a ``cortex`` subdirectory must not count as cortex."""
    home = tmp_path / "home"
    (home / ".snowflake").mkdir(parents=True)

    monkeypatch.setenv("HOME", str(home))
    assert skills.detect_installed_agents() == []


def test_detect_installed_agents_returns_sorted_deduped_tokens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Multiple harnesses are returned sorted and without duplicates."""
    home = tmp_path / "home"
    (home / ".cursor").mkdir(parents=True)
    (home / ".claude").mkdir(parents=True)
    (home / ".config/opencode").mkdir(parents=True)

    monkeypatch.setenv("HOME", str(home))
    assert skills.detect_installed_agents() == ["claude", "cursor", "opencode"]


def test_detect_installed_agents_detects_symlinked_harness_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Symlinked harness directories are detected as if they were real directories."""
    home = tmp_path / "home"
    home.mkdir()

    # Create a real .claude directory elsewhere
    real_claude = tmp_path / "external" / ".claude"
    real_claude.mkdir(parents=True)

    # Symlink it into the home directory
    try:
        (home / ".claude").symlink_to(real_claude, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks not supported in this environment")

    monkeypatch.setenv("HOME", str(home))
    assert skills.detect_installed_agents() == ["claude"]


@pytest.mark.parametrize(
    "detected",
    [[], ["claude", "codex"]],
)
def test_create_page_profile_message_sets_installed_agents(
    detected: list[str],
) -> None:
    """``installed_agents`` is populated from the detection helper."""
    with patch(
        "streamlit.web.skills.detect_installed_agents",
        return_value=detected,
    ):
        msg = metrics_util.create_page_profile_message([], 0, 0)
    assert list(msg.page_profile.installed_agents) == detected


def _arrow_payloads(deltas: list[Any]) -> list[bytes]:
    """Return the Arrow payloads of the dataframe, table and Vega-Lite chart
    elements in ``deltas``, as sent to the browser.
    """
    payloads: list[bytes] = []
    for delta in deltas:
        element = delta.new_element
        element_type = element.WhichOneof("type")
        if element_type in {"dataframe", "table"}:
            payloads.append(getattr(element, element_type).arrow_data.data)
        elif element_type == "vega_lite_chart":
            chart = element.vega_lite_chart
            payloads.extend(dataset.data.data for dataset in chart.datasets)
            if chart.data.data:
                payloads.append(chart.data.data)
    return payloads


def _arrow_rows(payload: bytes) -> int:
    return pa.ipc.open_stream(payload).read_all().num_rows


class PageProfileArrowBytesTest(DeltaGeneratorTestCase):
    """``arrow_bytes`` reports the Arrow payloads that the run's elements sent."""

    def setUp(self) -> None:
        super().setUp()
        ctx = get_script_run_ctx()
        assert ctx is not None
        ctx.reset()
        ctx.gather_usage_stats = True

    def _arrow_bytes(self) -> int:
        return metrics_util.create_page_profile_message(
            [], 0, 0
        ).page_profile.arrow_bytes

    def test_reports_arrow_bytes_across_elements(self) -> None:
        """Dataframes, data editors, tables and charts all count, each payload
        once.
        """
        st.dataframe(pd.DataFrame({"a": range(10)}))
        st.data_editor(pd.DataFrame({"a": range(20), "b": range(20)}))
        st.table(pd.DataFrame({"a": range(3)}))
        st.line_chart(pd.DataFrame({"a": range(500), "b": range(500)}))

        payloads = _arrow_payloads(self.get_all_deltas_from_queue())
        assert len(payloads) == 4
        assert self._arrow_bytes() == sum(len(payload) for payload in payloads)

    def test_a_new_run_counts_only_its_own_payloads(self) -> None:
        """Resetting the context for a new run drops the previous run's bytes."""
        ctx = get_script_run_ctx()
        assert ctx is not None
        st.dataframe(pd.DataFrame({"a": range(100)}))
        ctx.reset()
        st.dataframe(pd.DataFrame({"a": range(3)}))

        payloads = _arrow_payloads(self.get_all_deltas_from_queue())
        assert self._arrow_bytes() == len(payloads[-1])

    def test_reports_zero_for_a_run_without_data(self) -> None:
        """A run without Arrow payloads still sends ``arrow_bytes`` as 0."""
        st.markdown("No data here")

        msg = metrics_util.create_page_profile_message([], 0, 0)

        assert msg.page_profile.HasField("arrow_bytes")
        assert msg.page_profile.arrow_bytes == 0

    def test_counts_nothing_while_usage_stats_are_off(self) -> None:
        """No thread records Arrow bytes while usage stats are off."""
        ctx = get_script_run_ctx()
        assert ctx is not None
        ctx.gather_usage_stats = False

        st.dataframe(pd.DataFrame({"a": range(10)}))

        stats = ctx.shared.stats.all_thread_stats()
        assert all(thread.arrow_bytes == 0 for thread in stats)

    def test_counts_payloads_from_attached_threads_toward_the_run(self) -> None:
        """A thread attached with ``add_script_run_ctx`` records into its own
        stats, which count toward the run's totals.
        """
        df = pd.DataFrame({"a": range(50)})
        thread = threading.Thread(target=lambda: st.dataframe(df))
        add_script_run_ctx(thread)
        thread.start()
        thread.join()

        (payload,) = _arrow_payloads(self.get_all_deltas_from_queue())
        assert self._arrow_bytes() == len(payload)

    def test_ignores_payloads_serialized_outside_a_script_run(self) -> None:
        """Payloads serialized on a thread without a ``ScriptRunContext``, such
        as lazily loaded dataframe chunks, don't count toward any run.
        """
        df = pd.DataFrame({"a": range(10)})
        thread = threading.Thread(
            target=lambda: dataframe_util.convert_pandas_df_to_arrow_bytes(df)
        )
        with patch(
            "streamlit.runtime.scriptrunner_utils.script_run_context._LOGGER"
        ) as logger_mock:
            thread.start()
            thread.join()

        assert self._arrow_bytes() == 0
        # The missing context is expected, not a recording failure.
        logger_mock.debug.assert_not_called()

    def test_recording_failures_dont_reach_the_element(self) -> None:
        """If recording raises, the element is still sent with its data."""
        df = pd.DataFrame({"a": range(10)})
        with patch(
            "streamlit.runtime.scriptrunner_utils.run_stats.RunStats."
            "current_thread_stats",
            side_effect=RuntimeError("boom"),
        ):
            st.dataframe(df)

        (payload,) = _arrow_payloads(self.get_all_deltas_from_queue())
        assert _arrow_rows(payload) == 10
        assert self._arrow_bytes() == 0
