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

import inspect
import json
import os
import sys
import threading
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest import mock
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from parameterized import parameterized

import streamlit as st
import streamlit.components.v1 as components
from streamlit.components.lib.local_component_registry import LocalComponentRegistry
from streamlit.components.types.base_component_registry import BaseComponentRegistry
from streamlit.components.v1 import component_arrow
from streamlit.components.v1.component_arrow import _maybe_tuple_to_list
from streamlit.components.v1.component_registry import (
    ComponentRegistry,
    _get_module_name,
)
from streamlit.components.v1.custom_component import (
    CustomComponent,
    MarshallComponentException,
)
from streamlit.dataframe_util import (
    is_pandas_version_less_than,
    is_pyarrow_version_less_than,
)
from streamlit.elements.lib import agent_spec
from streamlit.errors import (
    DuplicateWidgetID,
    StreamlitAPIException,
    StreamlitInvalidParameterTypeError,
    StreamlitValueError,
)
from streamlit.proto.Components_pb2 import ArrowTable as ArrowTableProto
from streamlit.proto.Components_pb2 import SpecialArg
from streamlit.proto.WidgetStates_pb2 import WidgetState, WidgetStates
from streamlit.runtime import Runtime, RuntimeConfig
from streamlit.runtime.memory_media_file_storage import MemoryMediaFileStorage
from streamlit.runtime.memory_uploaded_file_manager import MemoryUploadedFileManager
from streamlit.runtime.scriptrunner import add_script_run_ctx
from streamlit.testing.v1.util import patch_config_options
from streamlit.type_util import to_bytes
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.testutil import create_mock_script_run_ctx

if TYPE_CHECKING:
    from streamlit.components.types.base_custom_component import BaseCustomComponent

URL = "http://not.a.real.url:3001"
PATH = "not/a/real/path"


def test_components_v1_compat_module_reexports_public_symbols() -> None:
    """Legacy ``components.py`` re-exports keep older custom components working."""
    from streamlit.components.v1 import components as compat
    from streamlit.components.v1.component_registry import declare_component
    from streamlit.runtime.state import register_widget

    assert compat.declare_component is declare_component
    assert compat.CustomComponent is CustomComponent
    assert compat.MarshallComponentException is MarshallComponentException
    assert compat.register_widget is register_widget
    assert set(compat.__all__) == {
        "CustomComponent",
        "MarshallComponentException",
        "declare_component",
        "register_widget",
    }


def _serialize_dataframe_arg(key: str, value: Any) -> SpecialArg:
    special_arg = SpecialArg()
    special_arg.key = key
    component_arrow.marshall(special_arg.arrow_dataframe.data, value)
    return special_arg


def _serialize_bytes_arg(key: str, value: Any) -> SpecialArg:
    special_arg = SpecialArg()
    special_arg.key = key
    special_arg.bytes = to_bytes(value)
    return special_arg


class DeclareComponentTest(unittest.TestCase):
    """Test component declaration."""

    def setUp(self) -> None:
        config = RuntimeConfig(
            script_path="mock/script/path.py",
            component_registry=LocalComponentRegistry(),
            media_file_storage=MemoryMediaFileStorage("/mock/media"),
            uploaded_file_manager=MemoryUploadedFileManager("/mock/upload"),
        )
        self.runtime = Runtime(config)

        # declare_component needs a script_run_ctx to be set
        add_script_run_ctx(threading.current_thread(), create_mock_script_run_ctx())

    def tearDown(self) -> None:
        Runtime._instance = None

    def mock_isdir(self, path: str) -> bool:
        return path == PATH or path == os.path.abspath(PATH)

    def test_name(self):
        """Test component name generation"""
        # Test a component defined in a module with no package
        component = components.declare_component("foo", url=URL)
        assert component.name == "tests.streamlit.components_test.foo"

        # Test a component defined in __init__.py
        from tests.streamlit.component_test_data import component as init_component

        assert init_component.name == "tests.streamlit.component_test_data.foo"

        # Test a component defined in a module within a package
        from tests.streamlit.component_test_data.outer_module import (
            component as outer_module_component,
        )

        assert (
            outer_module_component.name
            == "tests.streamlit.component_test_data.outer_module.foo"
        )

        # Test a component defined in module within a nested package
        from tests.streamlit.component_test_data.nested.inner_module import (
            component as inner_module_component,
        )

        assert (
            inner_module_component.name
            == "tests.streamlit.component_test_data.nested.inner_module.foo"
        )

    def test_only_path_str(self):
        """Succeed when a path is provided via str."""

        with mock.patch(
            "streamlit.components.v1.component_registry.os.path.isdir",
            side_effect=self.mock_isdir,
        ):
            component = components.declare_component("test", path=PATH)

        assert component.path == PATH
        assert component.url is None

        assert (
            ComponentRegistry.instance().get_component_path(component.name)
            == component.abspath
        )

    def test_only_path_pathlib(self):
        """Succeed when a path is provided via Path."""

        with mock.patch(
            "streamlit.components.v1.component_registry.os.path.isdir",
            side_effect=self.mock_isdir,
        ):
            component = components.declare_component("test", path=Path(PATH))

        assert component.path == PATH
        assert component.url is None

        assert (
            ComponentRegistry.instance().get_component_path(component.name)
            == component.abspath
        )

    def test_only_url(self):
        """Succeed when a URL is provided."""
        component = components.declare_component("test", url=URL)
        assert component.url == URL
        assert component.path is None

        assert (
            ComponentRegistry.instance().get_component_path("components_test")
            == component.abspath
        )

    def test_both_path_and_url_ok(self):
        with mock.patch(
            "streamlit.components.v1.component_registry.os.path.isdir",
            side_effect=self.mock_isdir,
        ):
            component = components.declare_component("test", path=PATH, url=URL)

        assert component.url == URL
        assert component.path == PATH

    @patch_config_options(
        {"server.customComponentBaseUrlPath": "https://example.com/my/custom/component"}
    )
    def test_url_via_base_path_config(self):
        with mock.patch(
            "streamlit.components.v1.component_registry.os.path.isdir",
            side_effect=self.mock_isdir,
        ):
            component = components.declare_component("test", path=PATH)

        assert (
            component.url
            == "https://example.com/my/custom/component/tests.streamlit.components_test.test/"
        )
        assert component.path == PATH

    def test_no_path_and_no_url(self):
        """Fail if neither path nor url is provided."""
        with pytest.raises(StreamlitAPIException) as exception_message:
            components.declare_component("test", path=None, url=None)
        assert str(exception_message.value) == "Either 'path' or 'url' must be set."

    def test_module_name_not_none(self):
        caller_frame = inspect.currentframe()
        assert caller_frame is not None
        module_name = _get_module_name(caller_frame=caller_frame)

        component = components.declare_component("test", url=URL)
        assert (
            ComponentRegistry.instance().get_module_name(component.name) == module_name
        )

    def test_module_name_from_main_uses_filename(self) -> None:
        """Scripts executed as ``__main__`` use the filename as the module name."""
        caller_frame = MagicMock()
        module = MagicMock()
        module.__name__ = "__main__"
        with (
            patch(
                "streamlit.components.v1.component_registry.inspect.getmodule",
                return_value=module,
            ),
            patch(
                "streamlit.components.v1.component_registry.inspect.getfile",
                return_value="/tmp/my_component.py",
            ),
        ):
            assert _get_module_name(caller_frame=caller_frame) == "my_component"

    def test_get_registered_components(self):
        component1 = components.declare_component("test1", url=URL)
        component2 = components.declare_component("test2", url=URL)
        component3 = components.declare_component("test3", url=URL)
        expected_registered_component_names = {
            component1.name,
            component2.name,
            component3.name,
        }

        registered_components = ComponentRegistry.instance().get_components()
        assert len(registered_components) == 3
        registered_component_names = {
            component.name for component in registered_components
        }
        assert registered_component_names == expected_registered_component_names

    def test_when_registry_not_explicitly_initialized_return_defaultregistry(self):
        ComponentRegistry._instance = None
        components.declare_component("test", url=URL)
        assert isinstance(ComponentRegistry.instance(), LocalComponentRegistry)

    @patch("streamlit.components.v1.component_registry.inspect.currentframe")
    def test_declare_component_raises_runtime_error_if_current_frame_is_none(
        self, mock_currentframe
    ):
        """Test that declare_component raises RuntimeError if inspect.currentframe returns None."""
        mock_currentframe.return_value = None
        with pytest.raises(
            RuntimeError, match=r"current_frame is None. This should never happen."
        ):
            components.declare_component("test_component", url="http://example.com")

    @patch("streamlit.components.v1.component_registry.inspect.currentframe")
    def test_declare_component_raises_runtime_error_if_caller_frame_is_none(
        self, mock_currentframe
    ):
        """Test that declare_component raises RuntimeError if inspect.currentframe().f_back is None."""
        mock_frame = MagicMock()
        mock_frame.f_back = None
        mock_currentframe.return_value = mock_frame
        with pytest.raises(
            RuntimeError, match=r"caller_frame is None. This should never happen."
        ):
            components.declare_component("test_component", url="http://example.com")

    @patch("streamlit.components.v1.component_registry.inspect.getmodule")
    def test_declare_component_raises_runtime_error_if_module_is_none(
        self, mock_getmodule
    ):
        """Test that declare_component raises RuntimeError if inspect.getmodule returns None."""
        mock_getmodule.return_value = None
        with pytest.raises(
            RuntimeError, match=r"module is None. This should never happen."
        ):
            components.declare_component("test_component", url="http://example.com")


class ComponentRegistryTest(unittest.TestCase):
    """Test component registration."""

    def setUp(self) -> None:
        config = RuntimeConfig(
            script_path="mock/script/path.py",
            component_registry=LocalComponentRegistry(),
            media_file_storage=MemoryMediaFileStorage("/mock/media"),
            uploaded_file_manager=MemoryUploadedFileManager("/mock/upload"),
        )
        self.runtime = Runtime(config)

    def tearDown(self) -> None:
        Runtime._instance = None

    def test_register_component_with_path(self):
        """Registering a component should associate it with its path."""
        test_path = "/a/test/component/directory"

        def isdir(path):
            return path == test_path

        registry = ComponentRegistry.instance()
        with mock.patch(
            "streamlit.components.types.base_custom_component.os.path.isdir",
            side_effect=isdir,
        ):
            registry.register_component(
                CustomComponent("test_component", path=test_path)
            )

        assert test_path == registry.get_component_path("test_component")

    def test_register_component_no_path(self):
        """It's not an error to register a component without a path."""
        registry = ComponentRegistry.instance()

        # Return None when the component hasn't been registered
        assert registry.get_component_path("test_component") is None

        # And also return None when the component doesn't have a path
        registry.register_component(
            CustomComponent("test_component", url="http://not.a.url")
        )
        assert registry.get_component_path("test_component") is None

    def test_register_invalid_path(self):
        """We raise an exception if a component is registered with a
        non-existent path.
        """
        test_path = "/a/test/component/directory"

        registry = ComponentRegistry.instance()
        with pytest.raises(StreamlitAPIException) as ctx:
            registry.register_component(CustomComponent("test_component", test_path))
        assert "No such component directory" in str(ctx.value)

    def test_register_duplicate_path(self):
        """It's not an error to re-register a component.
        (This can happen during development).
        """
        test_path_1 = "/a/test/component/directory"
        test_path_2 = "/another/test/component/directory"

        def isdir(path):
            return path in {test_path_1, test_path_2}

        registry = ComponentRegistry.instance()
        with mock.patch(
            "streamlit.components.types.base_custom_component.os.path.isdir",
            side_effect=isdir,
        ):
            registry.register_component(CustomComponent("test_component", test_path_1))
            registry.register_component(CustomComponent("test_component", test_path_1))
            assert test_path_1 == registry.get_component_path("test_component")

            registry.register_component(CustomComponent("test_component", test_path_2))
            assert test_path_2 == registry.get_component_path("test_component")


class InvokeComponentTest(DeltaGeneratorTestCase):
    """Test invocation of a custom component object."""

    def setUp(self):
        super().setUp()
        self.test_component = components.declare_component("test", url=URL)

    def test_only_json_args(self):
        """Test that component with only json args is marshalled correctly."""
        self.test_component(foo="bar")
        proto = self.get_delta_from_queue().new_element.component_instance

        assert self.test_component.name == proto.component_name
        self.assertJSONEqual(
            {"foo": "bar", "key": None, "default": None}, proto.json_args
        )
        assert str(proto.special_args) == "[]"

    def test_agent_recording_reports_bytes_default_and_bytes_args(self) -> None:
        """Recording agent props captures bytes ``default`` and bytes arguments."""
        with patch.object(agent_spec, "is_recording", return_value=True):
            return_val = self.test_component(
                payload=b"abc",
                default=b"raw-default",
            )

        assert return_val == b"raw-default"
        msg = self.get_message_from_queue()
        recorded = json.loads(msg.metadata.agent_props)
        assert recorded["type"] == "components.v1.declare_component"
        assert recorded["props"]["default"] == {"bytes": len(b"raw-default")}
        assert recorded["props"]["args"] == {"payload": {"bytes": len(b"abc")}}

    def test_scalar_args_work_without_pyarrow(self) -> None:
        """A component with only scalar args does not import pyarrow.

        Lists and dicts still go through the dataframe check, which imports it.
        """
        with patch.dict(sys.modules, {"pyarrow": None}):
            self.test_component(foo="bar")
        proto = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual(
            {"foo": "bar", "key": None, "default": None}, proto.json_args
        )

    def test_df_args_raise_the_pyarrow_import_error(self) -> None:
        """A failed pyarrow import surfaces as itself, not as an install hint."""
        with (
            patch.dict(sys.modules, {"pyarrow": None}),
            pytest.raises(ImportError, match="pyarrow"),
        ):
            self.test_component(df=pd.DataFrame({"a": [1]}))

    def test_only_df_args(self):
        """Test that component with only dataframe args is marshalled correctly."""
        raw_data = {
            "First Name": ["Jason", "Molly"],
            "Last Name": ["Miller", "Jacobson"],
            "Age": [42, 52],
        }
        df = pd.DataFrame(raw_data, columns=["First Name", "Last Name", "Age"])
        self.test_component(df=df)
        proto = self.get_delta_from_queue().new_element.component_instance

        assert self.test_component.name == proto.component_name
        self.assertJSONEqual({"key": None, "default": None}, proto.json_args)
        assert len(proto.special_args) == 1
        assert _serialize_dataframe_arg("df", df) == proto.special_args[0]

    def test_only_list_args(self):
        """Test that component with only list args is marshalled correctly."""
        self.test_component(data=["foo", "bar", "baz"])
        proto = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual(
            {"data": ["foo", "bar", "baz"], "key": None, "default": None},
            proto.json_args,
        )
        assert str(proto.special_args) == "[]"

    def test_no_args(self):
        """Test that component with no args is marshalled correctly."""
        self.test_component()
        proto = self.get_delta_from_queue().new_element.component_instance

        assert self.test_component.name == proto.component_name
        self.assertJSONEqual({"key": None, "default": None}, proto.json_args)
        assert str(proto.special_args) == "[]"

    def test_positional_args_need_a_label(self) -> None:
        """Positional arguments are rejected because they need a label."""
        with pytest.raises(MarshallComponentException, match="needs a label"):
            self.test_component("positional")

    def test_unserializable_json_args_raise(self) -> None:
        """Values that cannot be JSON-encoded raise MarshallComponentException."""
        with pytest.raises(
            MarshallComponentException, match="Could not convert component args"
        ):
            self.test_component(bad=object())

    def test_bytes_args(self):
        self.test_component(foo=b"foo", bar=b"bar")
        proto = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual({"key": None, "default": None}, proto.json_args)
        assert len(proto.special_args) == 2
        assert _serialize_bytes_arg("foo", b"foo") == proto.special_args[0]
        assert _serialize_bytes_arg("bar", b"bar") == proto.special_args[1]

    def test_mixed_args(self):
        """Test marshalling of a component with varied arg types."""
        df = pd.DataFrame(
            {
                "First Name": ["Jason", "Molly"],
                "Last Name": ["Miller", "Jacobson"],
                "Age": [42, 52],
            },
            columns=["First Name", "Last Name", "Age"],
        )
        self.test_component(string_arg="string", df_arg=df, bytes_arg=b"bytes")
        proto = self.get_delta_from_queue().new_element.component_instance

        assert self.test_component.name == proto.component_name
        self.assertJSONEqual(
            {"string_arg": "string", "key": None, "default": None},
            proto.json_args,
        )
        assert len(proto.special_args) == 2
        assert _serialize_dataframe_arg("df_arg", df) == proto.special_args[0]
        assert _serialize_bytes_arg("bytes_arg", b"bytes") == proto.special_args[1]

    def test_duplicate_key(self):
        """Two components with the same `key` should throw DuplicateWidgetID exception"""
        self.test_component(foo="bar", key="baz")

        with pytest.raises(DuplicateWidgetID):
            self.test_component(key="baz")

    def test_key_sent_to_frontend(self):
        """We send the 'key' param to the frontend (even if it's None)."""
        # Test a string key
        self.test_component(key="baz")
        proto = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual({"key": "baz", "default": None}, proto.json_args)

        # Test an empty key
        self.test_component()
        proto = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual({"key": None, "default": None}, proto.json_args)

    def test_widget_id_with_key(self):
        """A component with a user-supplied `key` will have a stable widget ID
        even when the component's other parameters change.

        This is important because a component's iframe gets unmounted and remounted - wiping all its
        internal state - when the component's ID changes. We want to be able to pass new data to a
        component's frontend without causing a remount.
        """

        # Create a component instance with a key and some custom data
        self.test_component(key="key", some_data=345)
        proto1 = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual(
            {"key": "key", "default": None, "some_data": 345}, proto1.json_args
        )

        # Clear some ScriptRunCtx data so that we can re-register the same component
        # without getting a DuplicateWidgetID error
        self.script_run_ctx.shared.widget_user_keys_this_run.clear()
        self.script_run_ctx.shared.widget_ids_this_run.clear()

        # Create a second component instance with the same key, and different custom data
        self.test_component(key="key", some_data=678, more_data="foo")
        proto2 = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual(
            {"key": "key", "default": None, "some_data": 678, "more_data": "foo"},
            proto2.json_args,
        )

        # The two component instances should have the same ID, *despite having different
        # data passed to them.*
        assert proto1.id == proto2.id

    def test_widget_id_without_key(self):
        """Like all other widget types, two component instances with different data parameters,
        and without a specified `key`, will have different widget IDs.
        """

        # Create a component instance without a key and some custom data
        self.test_component(some_data=345)
        proto1 = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual(
            {"key": None, "default": None, "some_data": 345}, proto1.json_args
        )

        # Create a second component instance with different custom data
        self.test_component(some_data=678)
        proto2 = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual(
            {"key": None, "default": None, "some_data": 678}, proto2.json_args
        )

        # The two component instances should have different IDs (just like any other widget would).
        assert proto1.id != proto2.id

    def test_simple_default(self):
        """Test the 'default' param with a JSON value."""
        return_value = self.test_component(default="baz")
        assert return_value == "baz"

        proto = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual({"key": None, "default": "baz"}, proto.json_args)

    def test_bytes_default(self):
        """Test the 'default' param with a bytes value."""
        return_value = self.test_component(default=b"bytes")
        assert return_value == b"bytes"

        proto = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual({"key": None}, proto.json_args)
        assert _serialize_bytes_arg("default", b"bytes") == proto.special_args[0]

    def test_df_default(self):
        """Test the 'default' param with a DataFrame value."""
        df = pd.DataFrame(
            {
                "First Name": ["Jason", "Molly"],
                "Last Name": ["Miller", "Jacobson"],
                "Age": [42, 52],
            },
            columns=["First Name", "Last Name", "Age"],
        )
        return_value = self.test_component(default=df)
        assert df.equals(return_value), "df != return_value"

        proto = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual({"key": None}, proto.json_args)
        assert _serialize_dataframe_arg("default", df) == proto.special_args[0]

    def test_on_change_handler(self):
        """Test the 'on_change' callback param."""

        # we use a list here so that we can update it in the lambda; we cannot assign a variable there.
        callback_call_value = []
        expected_element_value = "Called with foo"

        def create_on_change_handler(some_arg: str):
            return lambda: callback_call_value.append("Called with " + some_arg)

        return_value = self.test_component(
            key="key", default="baz", on_change=create_on_change_handler("foo")
        )
        assert return_value == "baz"

        proto = self.get_delta_from_queue().new_element.component_instance
        self.assertJSONEqual({"key": "key", "default": "baz"}, proto.json_args)
        current_widget_states = self.script_run_ctx.session_state.get_widget_states()
        new_widget_state = WidgetState()
        # copy the custom components state and update the value
        new_widget_state.CopyFrom(current_widget_states[0])
        # update the widget's value so that the rerun will execute the callback
        new_widget_state.json_value = '{"key": "key", "default": "baz2"}'
        self.script_run_ctx.session_state.on_script_will_rerun(
            WidgetStates(widgets=[new_widget_state])
        )
        assert callback_call_value[0] == expected_element_value

    def assertJSONEqual(self, a, b):
        """Asserts that two JSON dicts are equal. If either arg is a string,
        it will be first converted to a dict with json.loads()."""
        # Ensure both objects are dicts.
        dict_a = a if isinstance(a, dict) else json.loads(a)
        dict_b = b if isinstance(b, dict) else json.loads(b)
        assert dict_a == dict_b

    def test_outside_form(self):
        """Test that form id is marshalled correctly outside of a form."""

        self.test_component()

        proto = self.get_delta_from_queue().new_element.component_instance
        assert proto.form_id == ""

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_inside_form(self):
        """Test that form id is marshalled correctly inside of a form."""

        with st.form("foo"):
            self.test_component()

        # 2 elements will be created: form block, widget
        assert len(self.get_all_deltas_from_queue()) == 2

        form_proto = self.get_delta_from_queue(0).add_block
        component_instance_proto = self.get_delta_from_queue(
            1
        ).new_element.component_instance
        assert component_instance_proto.form_id == form_proto.form.form_id

    def test_tab_index(self):
        """Test that tab_index parameter is marshalled correctly."""
        self.test_component(tab_index=-1, key="tab_index_neg1")
        proto = self.get_delta_from_queue().new_element.component_instance
        assert proto.tab_index == -1

        self.test_component(tab_index=0, key="tab_index_0")
        proto = self.get_delta_from_queue().new_element.component_instance
        assert proto.tab_index == 0

        self.test_component(tab_index=10, key="tab_index_10")
        proto = self.get_delta_from_queue().new_element.component_instance
        assert proto.tab_index == 10

        # Test with tab_index = None (default)
        # The tab_index field should not be set in the proto
        self.test_component(key="tab_index_none")
        proto = self.get_delta_from_queue().new_element.component_instance
        assert not proto.HasField("tab_index")

    @parameterized.expand(
        [
            ("not_an_int", "invalid_tab_index_not_int"),
            (True, "invalid_tab_index_bool"),
            (1.5, "invalid_tab_index_float"),
        ]
    )
    def test_invalid_tab_index_type(self, tab_index: object, key: str) -> None:
        """Non-integer tab_index values raise StreamlitInvalidParameterTypeError."""
        with pytest.raises(StreamlitInvalidParameterTypeError):
            self.test_component(tab_index=tab_index, key=key)

    def test_invalid_tab_index_value(self) -> None:
        """Integers below -1 raise StreamlitValueError."""
        with pytest.raises(StreamlitValueError):
            self.test_component(tab_index=-2, key="invalid_tab_index_too_small")


class IFrameTest(DeltaGeneratorTestCase):
    def test_iframe(self):
        """Test components.iframe"""
        components.iframe("http://not.a.url", width=200, scrolling=True)

        el = self.get_delta_from_queue().new_element
        assert el.iframe.src == "http://not.a.url"
        assert el.iframe.srcdoc == ""
        assert el.iframe.scrolling

        assert el.width_config.pixel_width == 200

    def test_html(self):
        """Test components.html"""
        html = r"<html><body>An HTML string!</body></html>"
        components.html(html, width=200, scrolling=True)

        el = self.get_delta_from_queue().new_element
        assert el.iframe.src == ""
        assert el.iframe.srcdoc == html
        assert el.iframe.scrolling

        assert el.width_config.pixel_width == 200


class AlternativeComponentRegistryTest(unittest.TestCase):
    """Test alternative component registry initialization."""

    class AlternativeComponentRegistry(BaseComponentRegistry):
        def __init__(self):
            """Dummy implementation"""

        def register_component(self, component: BaseCustomComponent) -> None:
            return None

        def get_component_path(self, name: str) -> str | None:
            return None

        def get_module_name(self, name: str) -> str | None:
            return None

        def get_component(self, name: str) -> BaseCustomComponent | None:
            return None

        def get_components(self) -> list[BaseCustomComponent]:
            return []

    def setUp(self) -> None:
        super().setUp()
        registry = AlternativeComponentRegistryTest.AlternativeComponentRegistry()
        assert ComponentRegistry.instance() == registry
        assert isinstance(
            registry, AlternativeComponentRegistryTest.AlternativeComponentRegistry
        )


class ComponentArrowTest(unittest.TestCase):
    """Test component_arrow utilities."""

    @pytest.mark.skipif(
        is_pyarrow_version_less_than("14.0.1"),
        reason="arrow_proto_to_dataframe requires pyarrow >= 14.0.1",
    )
    def test_arrow_proto_to_dataframe(self):
        """Test converting ArrowTable proto to pandas DataFrame."""

        # Create a test DataFrame
        df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})

        # Marshal it to proto
        proto = ArrowTableProto()
        component_arrow.marshall(proto, df)

        # Convert back to DataFrame
        result = component_arrow.arrow_proto_to_dataframe(proto)

        # Verify the roundtrip
        assert list(result.columns) == [("a",), ("b",)]
        assert result.shape == (3, 2)

    @pytest.mark.skipif(
        is_pyarrow_version_less_than("14.0.1"),
        reason="arrow_proto_to_dataframe requires pyarrow >= 14.0.1",
    )
    def test_arrow_proto_to_dataframe_with_empty_df(self):
        """Test converting empty DataFrame to proto and back."""

        # Create an empty DataFrame
        df = pd.DataFrame()

        # Marshal it to proto
        proto = ArrowTableProto()
        component_arrow.marshall(proto, df)

        # Convert back to DataFrame
        result = component_arrow.arrow_proto_to_dataframe(proto)

        # Verify empty result
        assert result.empty

    def test_marshall_with_tuple_index(self):
        """Test marshalling DataFrame with tuple index."""

        # Create DataFrame with tuple index
        df = pd.DataFrame(
            {"a": [1, 2]}, index=pd.MultiIndex.from_tuples([(0, "x"), (1, "y")])
        )

        # Marshal it to proto
        proto = ArrowTableProto()
        component_arrow.marshall(proto, df)

        # Verify proto has data
        assert len(proto.data) > 0
        assert len(proto.index) > 0

    def test_marshall_with_tuple_columns(self):
        """Test marshalling DataFrame with tuple columns."""

        # Create DataFrame with multi-level columns
        df = pd.DataFrame(
            [[1, 2], [3, 4]],
            columns=pd.MultiIndex.from_tuples([("a", "x"), ("b", "y")]),
        )

        # Marshal it to proto
        proto = ArrowTableProto()
        component_arrow.marshall(proto, df)

        # Verify proto has data
        assert len(proto.data) > 0
        assert len(proto.columns) > 0

    @pytest.mark.skipif(
        is_pandas_version_less_than("3.0.0"),
        reason="Downcasting is only enabled for pandas >= 3.0",
    )
    def test_marshall_downcasts_large_string(self):
        """Test that large_string columns are downcast to string for custom components."""
        import pyarrow as pa

        df = pd.DataFrame({"col": pd.array(["a", "b", "c"], dtype="string[pyarrow]")})

        proto = ArrowTableProto()
        component_arrow.marshall(proto, df)

        result_table = pa.ipc.open_stream(proto.data).read_all()
        for field in result_table.schema:
            assert field.type == pa.string(), f"Expected string type, got {field.type}"

    @pytest.mark.skipif(
        is_pandas_version_less_than("3.0.0"),
        reason="Downcasting is only enabled for pandas >= 3.0",
    )
    def test_marshall_downcasts_large_binary(self):
        """Test that large_binary columns are downcast to binary for custom components."""
        import pyarrow as pa

        table = pa.table({"col": pa.array([b"x", b"y", b"z"], type=pa.large_binary())})
        df = table.to_pandas()

        proto = ArrowTableProto()
        component_arrow.marshall(proto, df)

        result_table = pa.ipc.open_stream(proto.data).read_all()
        for field in result_table.schema:
            if field.name == "col":
                assert field.type == pa.binary(), (
                    f"Expected binary type, got {field.type}"
                )

    @pytest.mark.skipif(
        is_pandas_version_less_than("3.0.0"),
        reason="Downcasting is only enabled for pandas >= 3.0",
    )
    def test_marshall_downcasts_large_list(self):
        """Test that large_list columns are downcast to list for custom components."""
        import pyarrow as pa

        large_list_type = pa.large_list(pa.int64())
        table = pa.table({"col": pa.array([[1, 2], [3]], type=large_list_type)})
        df = table.to_pandas()

        proto = ArrowTableProto()
        component_arrow.marshall(proto, df)

        result_table = pa.ipc.open_stream(proto.data).read_all()
        for field in result_table.schema:
            if field.name == "col":
                assert field.type == pa.list_(pa.int64()), (
                    f"Expected list type, got {field.type}"
                )

    @pytest.mark.skipif(
        is_pandas_version_less_than("3.0.0"),
        reason="Downcasting is only enabled for pandas >= 3.0",
    )
    def test_marshall_downcasts_nested_large_list_with_large_string(self):
        """Test that large_list(large_string()) is recursively downcast to list(string)."""
        import pyarrow as pa

        nested_type = pa.large_list(pa.large_string())
        table = pa.table({"col": pa.array([["a", "b"], ["c"]], type=nested_type)})
        df = table.to_pandas()

        proto = ArrowTableProto()
        component_arrow.marshall(proto, df)

        result_table = pa.ipc.open_stream(proto.data).read_all()
        col_field = result_table.schema.field("col")
        assert col_field.type == pa.list_(pa.string()), (
            f"Expected list(string), got {col_field.type}"
        )

    def test_marshall_preserves_non_large_types(self):
        """Test that non-large types are not modified during marshalling."""
        import pyarrow as pa

        df = pd.DataFrame({"int_col": [1, 2, 3], "float_col": [1.0, 2.0, 3.0]})

        proto = ArrowTableProto()
        component_arrow.marshall(proto, df)

        result_table = pa.ipc.open_stream(proto.data).read_all()
        type_names = {field.name: field.type for field in result_table.schema}
        assert pa.types.is_integer(type_names["int_col"])
        assert pa.types.is_floating(type_names["float_col"])


def test_component_arrow_marshall_with_pandas_styler() -> None:
    """Marshalling a pandas Styler populates the styler proto alongside Arrow data."""
    df = pd.DataFrame({"a": [1, 2], "b": [3, 4]})
    styler = df.style.format("{:.1f}").set_uuid("styler-uuid")

    proto = ArrowTableProto()
    component_arrow.marshall(proto, styler)

    assert proto.styler.uuid == "styler-uuid"
    assert len(proto.data) > 0
    assert len(proto.styler.display_values) > 0


@pytest.mark.parametrize(
    ("input_value", "expected"),
    [
        ((1, 2, 3), [1, 2, 3]),
        ([1, 2, 3], [1, 2, 3]),
        ("string", "string"),
        (123, 123),
    ],
)
def test_maybe_tuple_to_list(input_value, expected):
    """Test _maybe_tuple_to_list utility function."""
    assert _maybe_tuple_to_list(input_value) == expected
