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

"""Session state unit tests."""

from __future__ import annotations

import json
import logging
import unittest
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as hst
from parameterized import parameterized

import streamlit as st
import tests.streamlit.runtime.state.strategies as stst
from streamlit.components.v2.bidi_component.main import _make_trigger_id
from streamlit.components.v2.presentation import make_bidi_component_presenter
from streamlit.elements.widgets.chat import ChatInputSerde, ChatInputValue
from streamlit.errors import (
    StreamlitWidgetAlreadyInstantiatedError,
    UnserializableSessionStateError,
)
from streamlit.proto.Common_pb2 import (
    ChatInputValue as ChatInputValueProto,
)
from streamlit.proto.Common_pb2 import (
    FileUploaderState as FileUploaderStateProto,
)
from streamlit.proto.Common_pb2 import (
    FileURLs as FileURLsProto,
)
from streamlit.proto.Common_pb2 import (
    StringArray as StringArrayProto,
)
from streamlit.proto.Common_pb2 import (
    StringTriggerValue as StringTriggerValueProto,
)
from streamlit.proto.WidgetStates_pb2 import WidgetState as WidgetStateProto
from streamlit.proto.WidgetStates_pb2 import WidgetStates as WidgetStatesProto
from streamlit.runtime import runtime_util
from streamlit.runtime.fragment import MemoryFragmentStorage, _FragmentLifetime
from streamlit.runtime.runtime_util import WidgetStateSizeError
from streamlit.runtime.scriptrunner import RerunData, RerunException, get_script_run_ctx
from streamlit.runtime.scriptrunner_utils.script_requests import (
    ScriptRequests,
    ScriptRequestType,
)
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    RunLocation,
    ThreadState,
)
from streamlit.runtime.scriptrunner_utils.shared_run_state import SharedRunState
from streamlit.runtime.state import SessionState, get_session_state, widget_checks
from streamlit.runtime.state.common import (
    GENERATED_ELEMENT_ID_PREFIX,
    TESTING_KEY,
    BindOption,
    PersistStateOption,
    WidgetMetadata,
    WidgetUrlRepairer,
    WidgetValidator,
)
from streamlit.runtime.state.session_state import (
    MISSING_SESSION_STATE_VALUE,
    KeyIdMapper,
    Serialized,
    SessionStateStatProvider,
    Value,
    WStates,
    _CallbackRerunVotes,
    _is_stale_widget,
    _sanitize_url_array,
)
from streamlit.runtime.stats import CACHE_MEMORY_FAMILY, CacheStat
from streamlit.runtime.uploaded_file_manager import UploadedFile, UploadedFileRec
from streamlit.testing.v1.app_test import AppTest
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.testutil import patch_config_options

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from streamlit.runtime.state.common import ValueFieldName


def identity(x):
    return x


def _changed_ids(ss: SessionState) -> list[str]:
    """The staged widget values that differ from the previous run's.

    Tests that stage values directly and call ``_call_callbacks`` bypass the
    boundary check, which is what reports the changed IDs.
    """
    return [
        widget_id
        for widget_id in ss._new_widget_state
        if ss._new_widget_state.get(widget_id) != ss._old_state.get(widget_id)
    ]


def _render(ss: SessionState, *widget_ids: str) -> None:
    """Mark widgets as rendered, as registering them in a run does.

    Tests that set metadata directly need it for a change to pass the
    boundary check.
    """
    ss._new_widget_state.rendered_ids.update(widget_ids)


def _raw_session_state() -> SessionState:
    """Return the SessionState instance within the current ScriptRunContext's
    SafeSessionState wrapper.
    """
    return get_session_state()._state


def _create_test_widget_metadata(
    widget_id: str,
    value_type: str = "string_value",
    deserializer=None,
    serializer=None,
    formatted_options: list[str] | None = None,
    clearable: bool = False,
    max_array_length: int | None = None,
    validator: WidgetValidator | None = None,
    url_repairer: WidgetUrlRepairer | None = None,
) -> WidgetMetadata:
    """Helper to create widget metadata for query param binding tests."""
    return WidgetMetadata(
        id=widget_id,
        deserializer=deserializer or (lambda x: x if x is not None else "default"),
        serializer=serializer or (lambda x: x),
        value_type=value_type,
        bind="query-params",
        formatted_options=formatted_options,
        clearable=clearable,
        max_array_length=max_array_length,
        validator=validator,
        url_repairer=url_repairer,
    )


def _create_persist_state_metadata(
    widget_id: str,
    persist_state: PersistStateOption,
    value_type: str = "string_value",
    bind: BindOption = None,
    fragment_id: str | None = None,
) -> WidgetMetadata:
    """Helper to create widget metadata for persist_state tests."""
    return WidgetMetadata(
        id=widget_id,
        deserializer=lambda x: x if x is not None else "default",
        serializer=lambda x: x,
        value_type=value_type,
        bind=bind,
        persist_state=persist_state,
        fragment_id=fragment_id,
    )


class WStateTests(unittest.TestCase):
    def setUp(self):
        wstates = WStates()
        self.wstates = wstates
        # WStates.call_callback uses ThreadState.scoped, which requires ThreadState to
        # be initialized on the current thread.
        ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

        widget_state = WidgetStateProto()
        widget_state.id = "widget_id_1"
        widget_state.int_value = 5
        wstates.set_widget_from_proto(widget_state)
        wstates.set_widget_metadata(
            WidgetMetadata(
                id="widget_id_1",
                deserializer=str,
                serializer=int,
                value_type="int_value",
            )
        )

        wstates.set_from_value("widget_id_2", 5)
        wstates.set_widget_metadata(
            WidgetMetadata(
                id="widget_id_2",
                deserializer=lambda x: x,
                serializer=identity,
                value_type="int_value",
            )
        )

    def test_get_from_json_value(self):
        widget_state = WidgetStateProto()
        widget_state.id = "widget_id_3"
        widget_state.json_value = '{"foo":5}'

        self.wstates.set_widget_from_proto(widget_state)
        self.wstates.set_widget_metadata(
            WidgetMetadata(
                id="widget_id_3",
                deserializer=lambda x: x,
                serializer=identity,
                value_type="json_value",
            )
        )

        assert self.wstates["widget_id_3"] == {"foo": 5}

    def test_getitem_nonexistent(self):
        with pytest.raises(KeyError):
            self.wstates["nonexistent_widget_id"]

    def test_getitem_no_metadata(self):
        del self.wstates.widget_metadata["widget_id_1"]
        with pytest.raises(KeyError):
            self.wstates["widget_id_1"]

    def test_getitem_serialized(self):
        assert isinstance(self.wstates.states["widget_id_1"], Serialized)
        assert self.wstates["widget_id_1"] == "5"
        assert self.wstates.states["widget_id_1"] == Value("5", "int_value")

    def test_getitem_keeps_the_registered_value_type(self) -> None:
        """Reading a value that arrived in another field leaves value_type alone."""
        widget_state = WidgetStateProto(id="widget_id_1", double_value=5.0)
        self.wstates.set_widget_from_proto(widget_state)

        assert self.wstates["widget_id_1"] == "5.0"
        assert self.wstates.widget_metadata["widget_id_1"].value_type == "int_value"
        assert self.wstates.states["widget_id_1"] == Value("5.0", "double_value")

    def test_get_serialized_component_bytes(self) -> None:
        """A Components v1 value that arrived as bytes is serialized as bytes."""
        self.wstates.set_widget_metadata(
            WidgetMetadata(
                id="component",
                deserializer=lambda x: x,
                serializer=identity,
                value_type="json_value",
            )
        )
        self.wstates.set_widget_from_proto(
            WidgetStateProto(id="component", bytes_value=b"\x00\x01")
        )
        assert self.wstates["component"] == b"\x00\x01"

        serialized = self.wstates.get_serialized("component")

        assert serialized.bytes_value == b"\x00\x01"

    def test_drop(self) -> None:
        """drop forgets a value and ignores an unknown ID."""
        self.wstates.drop("widget_id_2")
        self.wstates.drop("unknown")

        assert "widget_id_2" not in self.wstates.states
        assert "widget_id_2" in self.wstates.widget_metadata

    def test_getitem_value(self):
        assert self.wstates["widget_id_2"] == 5

    def test_len(self):
        assert len(self.wstates) == 2

    def test_iter(self):
        wstate_iter = iter(self.wstates)
        assert next(wstate_iter) == "widget_id_1"
        assert next(wstate_iter) == "widget_id_2"
        with pytest.raises(StopIteration):
            next(wstate_iter)

    def test_keys(self):
        assert self.wstates.keys() == {"widget_id_1", "widget_id_2"}

    def test_items(self):
        assert self.wstates.items() == {("widget_id_1", "5"), ("widget_id_2", 5)}

    def test_values(self):
        assert self.wstates.values() == {"5", 5}

    def test_remove_stale_widgets(self):
        self.wstates.remove_stale_widgets({"widget_id_1"}, None)
        assert "widget_id_1" in self.wstates
        assert "widget_id_2" not in self.wstates

    def test_remove_stale_widgets_fragment_run(self):
        widget_data = [
            ("widget_id_1", "my_fragment_id"),
            ("widget_id_2", "my_fragment_id"),
            ("widget_id_3", "some_other_fragment_id"),
        ]
        for widget_id, fragment_id in widget_data:
            widget_state1 = WidgetStateProto()
            widget_state1.id = widget_id
            widget_state1.int_value = 7
            self.wstates.set_widget_from_proto(widget_state1)
            self.wstates.set_widget_metadata(
                WidgetMetadata(
                    id=widget_id,
                    deserializer=lambda x: x,
                    serializer=identity,
                    value_type="int_value",
                    fragment_id=fragment_id,
                )
            )

        self.wstates.remove_stale_widgets({"widget_id_1"}, {"my_fragment_id"})
        assert "widget_id_1" in self.wstates  # Active widget in fragment, not removed
        assert "widget_id_2" not in self.wstates  # Stale widget in fragment, removed
        assert "widget_id_3" in self.wstates  # Unrelated widget, not removed

    def test_get_serialized_nonexistent_id(self):
        assert self.wstates.get_serialized("nonexistent_id") is None

    def test_get_serialized_no_metadata(self):
        del self.wstates.widget_metadata["widget_id_2"]
        assert self.wstates.get_serialized("widget_id_2") is None

    def test_get_serialized_already_serialized(self):
        serialized = self.wstates.get_serialized("widget_id_2")
        assert serialized.id == "widget_id_2"
        assert serialized.int_value == 5

    def test_get_serialized(self):
        serialized = self.wstates.get_serialized("widget_id_1")
        assert serialized.id == "widget_id_1"
        assert serialized.int_value == 5

    def test_get_serialized_array_value(self):
        widget_state = WidgetStateProto()
        widget_state.id = "widget_id_1"
        widget_state.int_array_value.data.extend([1, 2, 3, 4])
        self.wstates.set_widget_from_proto(widget_state)
        self.wstates.set_widget_metadata(
            WidgetMetadata(
                id="widget_id_1",
                deserializer=lambda x: x,
                serializer=identity,
                value_type="int_array_value",
            )
        )

        serialized = self.wstates.get_serialized("widget_id_1")
        assert serialized.id == "widget_id_1"
        assert list(serialized.int_array_value.data) == [1, 2, 3, 4]

    def test_get_serialized_json_value(self):
        self.wstates.set_from_value("widget_id_3", {"foo": 5})
        self.wstates.set_widget_metadata(
            WidgetMetadata(
                id="widget_id_3",
                deserializer=lambda x: x,
                serializer=identity,
                value_type="json_value",
            )
        )

        serialized = self.wstates.get_serialized("widget_id_3")
        assert serialized.id == "widget_id_3"
        assert serialized.json_value == '{"foo": 5}'

    def test_as_widget_states(self):
        widget_states = self.wstates.as_widget_states()
        assert len(widget_states) == 2
        assert widget_states[0].id == "widget_id_1"
        assert widget_states[0].int_value == 5
        assert widget_states[1].id == "widget_id_2"
        assert widget_states[1].int_value == 5

    def test_call_callback(self):
        metadata = WidgetMetadata(
            id="widget_id_1",
            deserializer=str,
            serializer=int,
            value_type="int_value",
            callback=MagicMock(),
            callback_args=(1,),
            callback_kwargs={"y": 2},
        )
        self.wstates.widget_metadata["widget_id_1"] = metadata
        self.wstates.call_callback("widget_id_1")

        metadata.callback.assert_called_once_with(1, y=2)

    def test_call_callback_with_no_callback_returns_none(self):
        """``call_callback`` returns None for widgets without a registered callback."""
        # widget_id_1 has metadata but no callback
        assert self.wstates.call_callback("widget_id_1") is None

    def test_call_callback_unknown_widget_raises(self):
        """``call_callback`` raises ``RuntimeError`` for an unknown widget ID."""
        with pytest.raises(RuntimeError, match=r"Widget unknown not found\."):
            self.wstates.call_callback("unknown")

    def test_get_serialized_file_uploader_state_value(self):
        """``get_serialized`` returns a widget proto for ``file_uploader_state_value``."""
        uploaded_state = FileUploaderStateProto()
        self.wstates.set_from_value("file_widget_id", uploaded_state)
        self.wstates.set_widget_metadata(
            WidgetMetadata(
                id="file_widget_id",
                deserializer=lambda x: x,
                serializer=identity,
                value_type="file_uploader_state_value",
            )
        )

        serialized = self.wstates.get_serialized("file_widget_id")
        assert serialized is not None
        assert serialized.id == "file_widget_id"
        assert serialized.WhichOneof("value") == "file_uploader_state_value"

    def test_get_serialized_string_trigger_value(self):
        """``get_serialized`` returns a widget proto for ``string_trigger_value``."""
        trigger_state = StringTriggerValueProto()
        trigger_state.data = "submit"
        self.wstates.set_from_value("trigger_widget_id", trigger_state)
        self.wstates.set_widget_metadata(
            WidgetMetadata(
                id="trigger_widget_id",
                deserializer=lambda x: x,
                serializer=identity,
                value_type="string_trigger_value",
            )
        )

        serialized = self.wstates.get_serialized("trigger_widget_id")
        assert serialized is not None
        assert serialized.string_trigger_value.data == "submit"

    def test_get_serialized_chat_input_value(self):
        """``get_serialized`` returns a widget proto for ``chat_input_value``."""
        chat_value = ChatInputValueProto()
        chat_value.data = "hello"
        self.wstates.set_from_value("chat_widget_id", chat_value)
        self.wstates.set_widget_metadata(
            WidgetMetadata(
                id="chat_widget_id",
                deserializer=lambda x: x,
                serializer=identity,
                value_type="chat_input_value",
            )
        )

        serialized = self.wstates.get_serialized("chat_widget_id")
        assert serialized is not None
        assert serialized.chat_input_value.data == "hello"

    def test_wstates_repr_includes_class_and_field_names(self):
        """``repr(WStates)`` includes the class name and field names so it is
        useful for debugging.
        """
        result = repr(self.wstates)
        assert "WStates" in result
        assert "states" in result

    def test_fragment_callback_warning(self):
        """Test that a warning is logged when modifying elements during a fragment callback."""
        # Create a mock script run context with in_fragment_callback=True
        # Patch get_script_run_ctx to return our mock context
        with patch("streamlit.delta_generator.logger.get_logger") as mock_get_logger:
            # Setup mock logger
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger

            def script():
                import streamlit as st

                def callback():
                    st.session_state["message"] = "ran callback"
                    st.write("Hello")

                @st.fragment
                def test_fragment():
                    st.checkbox("cb", on_change=callback)

                test_fragment()

            at = AppTest.from_function(script).run()
            at.checkbox[0].check().run()
            assert at.session_state["message"] == "ran callback"

            # Verify the warning was logged
            mock_logger.warning.assert_called()
            warning_msg = mock_logger.warning.call_args[0]

            assert any("fragment rerun" in msg for msg in warning_msg), (
                "Expected fragment rerun in warning message"
            )
            assert any(
                "callback that displays one or more elements" in msg
                for msg in warning_msg
            ), "Expected callback display elements warning message"
            assert any("not officially supported" in msg for msg in warning_msg), (
                "Expected 'not officially supported' in warning message"
            )
            assert any(
                "replace the existing elements at the top of your app" in msg
                for msg in warning_msg
            ), "Expected elements replacement warning in message"

    def test_no_warning_without_element_update_fragment_callback(self):
        """Test that no warning is logged when modifying session state without st.write in a fragment callback."""

        with patch("streamlit.delta_generator.logger.get_logger") as mock_get_logger:
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger

            def script():
                import streamlit as st

                def callback():
                    st.session_state["message"] = "ran callback"

                @st.fragment
                def test_fragment():
                    st.checkbox("cb", on_change=callback)

                test_fragment()

            at = AppTest.from_function(script).run()
            at.checkbox[0].check().run()
            assert at.session_state["message"] == "ran callback"

            # Verify no warning was logged
            mock_logger.warning.assert_not_called()

    def test_no_warning_outside_fragment_callback(self):
        """Test that no warning is logged when not in a fragment callback context."""

        with patch("streamlit.delta_generator.logger.get_logger") as mock_get_logger:
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger

            def script():
                import streamlit as st

                def callback():
                    st.session_state["message"] = "ran callback"

                def test_fragment():
                    st.checkbox("cb", on_change=callback)

                test_fragment()

            at = AppTest.from_function(script).run()
            at.checkbox[0].check().run()
            assert at.session_state["message"] == "ran callback"

            # Verify no warning was logged
            mock_logger.warning.assert_not_called()

    def test_fragment_callback_rerun_does_not_warn(self):
        """st.rerun() from a fragment callback displays nothing, so it must not warn."""
        with patch("streamlit.delta_generator.logger.get_logger") as mock_get_logger:
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger

            def script():
                import streamlit as st

                @st.fragment
                def frag():
                    def cb():
                        st.rerun()

                    st.button("go", on_click=cb)

                frag()

            at = AppTest.from_function(script).run()
            at.button[0].click().run()

            mock_logger.warning.assert_not_called()

    def test_fragment_callback_switch_page_does_not_warn(self):
        """st.switch_page() from a fragment callback must not warn about its yield point."""
        with patch("streamlit.delta_generator.logger.get_logger") as mock_get_logger:
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger

            def script():
                import streamlit as st

                def other():
                    st.text("other page")

                def home():
                    @st.fragment
                    def frag():
                        def go():
                            st.switch_page(
                                st.Page(other, title="Other", url_path="other")
                            )

                        st.button("go", on_click=go)

                    frag()

                st.navigation(
                    [
                        st.Page(home, title="Home", url_path="home", default=True),
                        st.Page(other, title="Other", url_path="other"),
                    ]
                ).run()

            at = AppTest.from_function(script).run()
            at.button[0].click().run()
            assert [text.value for text in at.text] == ["other page"]

            mock_logger.warning.assert_not_called()

    def test_fragment_callback_stop_does_not_warn(self):
        """st.stop() from a fragment callback must not warn about its yield point."""
        with patch("streamlit.delta_generator.logger.get_logger") as mock_get_logger:
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger

            def script():
                import streamlit as st

                @st.fragment
                def frag():
                    def cb():
                        st.stop()

                    st.button("go", on_click=cb)
                    st.text("after")

                frag()

            at = AppTest.from_function(script).run()
            at.button[0].click().run()
            assert [text.value for text in at.text] == []
            assert len(at.exception) == 0

            mock_logger.warning.assert_not_called()

    def test_fragment_callback_element_before_switch_page_still_warns(self):
        """A real element write still warns when the callback then calls st.switch_page()."""
        with patch("streamlit.delta_generator.logger.get_logger") as mock_get_logger:
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger

            def script():
                import streamlit as st

                def other():
                    st.text("other page")

                def home():
                    @st.fragment
                    def frag():
                        def go():
                            st.write("from callback")
                            st.switch_page(
                                st.Page(other, title="Other", url_path="other")
                            )

                        st.button("go", on_click=go)

                    frag()

                st.navigation(
                    [
                        st.Page(home, title="Home", url_path="home", default=True),
                        st.Page(other, title="Other", url_path="other"),
                    ]
                ).run()

            at = AppTest.from_function(script).run()
            at.button[0].click().run()

            mock_logger.warning.assert_called_once()
            warning_msg = mock_logger.warning.call_args[0]
            assert any(
                "callback that displays one or more elements" in msg
                for msg in warning_msg
            )

    def test_fragment_callback_element_before_rerun_still_warns(self):
        """A real element write in a fragment callback still warns, even if it then reruns."""
        with patch("streamlit.delta_generator.logger.get_logger") as mock_get_logger:
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger

            def script():
                import streamlit as st

                @st.fragment
                def frag():
                    def cb():
                        st.write("from callback")
                        st.rerun()

                    st.button("go", on_click=cb)

                frag()

            at = AppTest.from_function(script).run()
            at.button[0].click().run()

            mock_logger.warning.assert_called()
            warning_msg = mock_logger.warning.call_args[0]
            assert any(
                "callback that displays one or more elements" in msg
                for msg in warning_msg
            )


@patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
class SessionStateUpdateTest(DeltaGeneratorTestCase):
    def test_widget_creation_updates_state(self):
        state = st.session_state
        assert "c" not in state

        st.checkbox("checkbox", value=True, key="c")

        assert state.c is True

    def test_setting_before_widget_creation(self):
        state = st.session_state
        state.c = True
        assert state.c is True

        c = st.checkbox("checkbox", key="c")
        assert c is True


@patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
class SessionStateTest(DeltaGeneratorTestCase):
    def test_widget_presence(self):
        state = st.session_state

        assert "foo" not in state

        state.foo = "foo"

        assert "foo" in state
        assert state.foo == "foo"

    def test_widget_outputs_dont_alias(self):
        color = st.select_slider(
            "Select a color of the rainbow",
            options=[
                ["red", "orange"],
                ["yellow", "green"],
                ["blue", "indigo"],
                ["violet"],
            ],
            key="color",
        )

        ctx = get_script_run_ctx()
        assert ctx.session_state["color"] is not color


def test_callback_rerun_runs_the_script_body_once():
    """st.rerun() in a widget callback interrupts that callback and reruns the script once.

    Product behavior for the interaction:
    1. Callbacks run (``st.rerun()`` stops the callback it is in — later statements
       in that callback do not run).
    2. The widget-driven run's script body is preempted.
    3. The re-queued ``st.rerun()`` performs one main-script body execution.

    Without post-callback preemption, the stale widget-driven body would also run,
    so ``body_runs`` would be 3 after the interaction sequence below.
    """

    def script():
        import streamlit as st

        st.session_state["body_runs"] = st.session_state.get("body_runs", 0) + 1

        def callback():
            st.session_state["message"] = "ran callback"
            st.rerun()
            # Unreachable: st.rerun() interrupts this callback immediately.
            st.session_state["after_rerun"] = True

        st.checkbox("cb", on_change=callback)

    at = AppTest.from_function(script).run()
    assert at.session_state["body_runs"] == 1

    at.checkbox[0].check().run()
    assert at.session_state["message"] == "ran callback"
    assert "after_rerun" not in at.session_state
    assert len(at.warning) == 0
    # Initial body + one body from st.rerun() — not an extra stale widget-driven body.
    assert at.session_state["body_runs"] == 2


def test_callback_rerun_keeps_widget_values() -> None:
    """A callback-queued st.rerun() must not discard the interaction's widget values.

    The preempted run never executes its body, so no widget re-registers. Stale-widget
    cleanup would therefore treat every widget as unseen and drop the values that
    ``set_widgets_from_proto`` just applied — including widgets the user never touched.
    """

    def script():
        import streamlit as st

        def callback():
            st.rerun()

        st.text_input("touched", key="touched", on_change=callback)
        st.text_input("untouched", key="untouched")
        st.checkbox("box", key="box")

    at = AppTest.from_function(script).run()
    at.text_input(key="untouched").input("keep me").run()
    at.checkbox(key="box").check().run()

    at.text_input(key="touched").input("hello").run()

    assert at.text_input(key="touched").value == "hello"
    assert at.session_state["touched"] == "hello"
    # An unrelated widget's value must survive the rerun too.
    assert at.session_state["untouched"] == "keep me"
    # A dropped bool reverts to its falsy default instead of raising, which is how
    # this bug was originally reported.
    assert at.session_state["box"] is True
    assert at.checkbox(key="box").value is True


def test_callback_rerun_resets_triggers() -> None:
    """A trigger fires its callback once and is not replayed to the rerun's body.

    ``st.rerun()`` counts as a script completion so triggers reset (see
    ``exec_func_with_error_handling``). The click is delivered to the callback; the
    body of the resulting rerun belongs to a new interaction and must see False.
    """

    def script():
        import streamlit as st

        def on_click():
            st.session_state["clicks"] = st.session_state.get("clicks", 0) + 1
            st.rerun()

        st.session_state["body_saw_click"] = st.button("go", on_click=on_click)

    at = AppTest.from_function(script).run()

    at.button[0].click().run()
    assert at.session_state["clicks"] == 1
    assert at.session_state["body_saw_click"] is False

    # The trigger is not stuck: a second click still fires the callback.
    at.button[0].click().run()
    assert at.session_state["clicks"] == 2


def test_body_level_rerun_keeps_widget_values() -> None:
    """Widgets after a body-level st.rerun() must keep the values set this run.

    ``st.rerun()`` stops the script before later widgets register, so
    ``widget_ids_this_run`` is incomplete. Dropping those ids would re-seed
    them from defaults on the follow-up run (GitHub issue #3533).
    """

    def script():
        import streamlit as st

        st.radio("Select1", ["Egg", "Spam", "Bacon", "Sausage"], key="select1")
        if st.button("Rerun"):
            st.rerun()
        st.radio("Select2", ["Egg", "Spam", "Bacon", "Sausage"], key="select2")
        st.radio("Select3", ["Egg", "Spam", "Bacon", "Sausage"], key="select3")
        st.toggle("Toggle after rerun", key="toggle_after")

    at = AppTest.from_function(script).run()
    at.radio(key="select1").set_value("Spam").run()
    at.radio(key="select2").set_value("Bacon").run()
    at.radio(key="select3").set_value("Sausage").run()
    at.toggle(key="toggle_after").set_value(True).run()

    at.button[0].click().run()

    assert at.radio(key="select1").value == "Spam"
    assert at.radio(key="select2").value == "Bacon"
    assert at.radio(key="select3").value == "Sausage"
    assert at.toggle(key="toggle_after").value is True
    assert at.session_state["select1"] == "Spam"
    assert at.session_state["select2"] == "Bacon"
    assert at.session_state["select3"] == "Sausage"
    assert at.session_state["toggle_after"] is True


def test_body_level_rerun_resets_triggers() -> None:
    """A body-level st.rerun() from a button must not loop.

    ``st.rerun()`` counts as a script completion so triggers reset (see
    ``exec_func_with_error_handling``). The follow-up body belongs to a new
    interaction and must see the button as False.
    """

    def script():
        import streamlit as st

        st.session_state["body_runs"] = st.session_state.get("body_runs", 0) + 1
        clicked = st.button("Rerun")
        st.session_state["body_saw_click"] = clicked
        if clicked:
            st.rerun()

    at = AppTest.from_function(script).run()
    assert at.session_state["body_runs"] == 1

    at.button[0].click().run()
    # Click runs the body once, then st.rerun() runs it again.
    assert at.session_state["body_runs"] == 3
    assert at.session_state["body_saw_click"] is False

    # The trigger is not stuck: a second click still advances the body.
    at.button[0].click().run()
    assert at.session_state["body_runs"] == 5


def test_st_rerun_inside_fragment_keeps_widget_values() -> None:
    """A widget after st.rerun() inside a fragment must keep its value.

    Same incomplete ``widget_ids_this_run`` as the body-level case; the
    rerun originates inside a fragment (GitHub issue #11266).
    """

    def script():
        import streamlit as st

        @st.fragment
        def my_fragment():
            if st.button("Rerun"):
                st.rerun()
            st.text_input("t", value="foo", key="t")

        my_fragment()

    at = AppTest.from_function(script).run()
    at.text_input(key="t").input("bar").run()
    assert at.text_input(key="t").value == "bar"

    at.button[0].click().run()
    assert at.text_input(key="t").value == "bar"
    assert at.session_state["t"] == "bar"


def test_follow_up_completed_run_drops_unrendered_widgets() -> None:
    """A widget hidden on the follow-up completed run is still dropped.

    The interrupted ``st.rerun()`` defers stale cleanup; the next run that
    completes must still remove widgets that were not re-registered.
    """

    def script():
        import streamlit as st

        if not st.session_state.get("hide"):
            st.text_input("hidden", key="hidden")
            if st.button("Rerun"):
                st.session_state["hide"] = True
                st.rerun()

    at = AppTest.from_function(script).run()
    at.text_input(key="hidden").input("keep?").run()
    assert at.session_state["hidden"] == "keep?"

    at.button[0].click().run()
    assert "hidden" not in at.session_state


def test_callback_rerun_does_not_abort_other_callbacks() -> None:
    """One callback's st.rerun() must not silently kill the others in the interaction.

    The requests are queued only after the last callback returns. Queued mid-dispatch,
    the next callback's first ``st.*`` call would pick the pending request up at a yield
    point and raise — indistinguishable from its own ``st.rerun()``, so it was swallowed
    just as silently and the callback's ``session_state`` writes were lost.

    Both callbacks rerun, so the test does not depend on which one is dispatched first.
    """

    def script():
        import streamlit as st

        st.session_state["body_runs"] = st.session_state.get("body_runs", 0) + 1

        def cb_a():
            st.empty()  # a yield point: enqueuing an element checks for a pending rerun
            st.session_state["a_done"] = True
            st.rerun()

        def cb_b():
            st.empty()
            st.session_state["b_done"] = True
            st.rerun()

        st.text_input("a", key="a", on_change=cb_a)
        st.text_input("b", key="b", on_change=cb_b)

    at = AppTest.from_function(script).run()

    # Both widgets change in one interaction, so both callbacks are dispatched.
    at.text_input(key="a").input("x")
    at.text_input(key="b").input("y")
    at.run()

    assert at.session_state["a_done"] is True
    assert at.session_state["b_done"] is True
    assert len(at.exception) == 0
    # The two reruns coalesce into one, so the body runs once more than the initial run.
    assert at.session_state["body_runs"] == 2


def test_callback_switch_page_wins_over_a_competing_callback_rerun() -> None:
    """A callback st.switch_page() navigates even when another callback reruns.

    Both requests are parked until the last callback returns, and coalescing them takes
    the page and query params from whichever is queued last. Queueing the plain
    ``st.rerun()`` last therefore pointed the rerun back at the page the user asked to
    leave — a silent no-op with no error and no log line.
    """

    def script():
        import streamlit as st

        def other():
            st.text("other page")

        def home():
            def go():
                st.switch_page(
                    st.Page(other, title="Other", url_path="other"),
                    query_params={"utm_source": "home"},
                )

            def just_rerun():
                st.rerun()

            st.text_input("nav", key="nav", on_change=go)
            st.text_input("plain", key="plain", on_change=just_rerun)

        st.navigation(
            [
                st.Page(home, title="Home", url_path="home", default=True),
                st.Page(other, title="Other", url_path="other"),
            ]
        ).run()

    at = AppTest.from_function(script).run()

    # Both widgets change in one interaction, so both callbacks are dispatched.
    at.text_input(key="nav").input("x")
    at.text_input(key="plain").input("y")
    at.run()

    assert len(at.exception) == 0
    assert [text.value for text in at.text] == ["other page"]
    assert at.query_params == {"utm_source": "home"}


def _state_with_unregistered_widgets() -> SessionState:
    """Build state holding one value widget and one fired trigger, neither registered.

    Mimics the end of a run that rendered nothing: the values sit in
    ``_new_widget_state``, but no widget id was collected, so cleanup sees them
    all as stale.
    """
    ss = SessionState()
    for wid, value_type, value in [
        ("w-val", "int_value", 5),
        ("w-trig", "trigger_value", True),
    ]:
        ss._set_widget_metadata(
            WidgetMetadata(
                id=wid,
                deserializer=lambda v: v,
                serializer=lambda v: v,
                value_type=value_type,
            )
        )
        ss._new_widget_state.set_from_value(wid, value)
    return ss


def test_on_script_finished_keeps_widget_values_when_stale_removal_skipped() -> None:
    """``remove_stale_widgets=False`` resets triggers but keeps unseen widget values."""
    ss = _state_with_unregistered_widgets()

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MagicMock(fragment_ids_this_run=None),
    ):
        ss.on_script_finished(frozenset(), remove_stale_widgets=False)

    assert ss["w-val"] == 5
    assert ss["w-trig"] is False


def test_on_script_finished_removes_stale_widgets_by_default() -> None:
    """A run that rendered still drops widget state that no widget re-registered.

    The counterpart to the skip case above. ``has_script_started`` picks between the two,
    so without this test a gate stuck at False would leak stale widget state after
    every run while the skip test kept passing.
    """
    ss = _state_with_unregistered_widgets()

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MagicMock(fragment_ids_this_run=None),
    ):
        ss.on_script_finished(frozenset())

    with pytest.raises(KeyError):
        ss["w-val"]
    with pytest.raises(KeyError):
        ss["w-trig"]


def test_rerun_exception_requeues_and_restores_run_location() -> None:
    """ThreadState leaves CALLBACK after a callback raises RerunException.

    ``ThreadState.scoped`` must restore the prior ``run_location`` so a raised
    rerun cannot leave later code stuck in callback context.
    """

    ss = SessionState()
    wid = "w-frag"

    def cb() -> None:
        raise RerunException(RerunData())

    meta = WidgetMetadata(
        id=wid,
        deserializer=lambda v: v,
        serializer=lambda v: v,
        value_type="int_value",
        callback=cb,  # The single-callback path, not the `callbacks` event dict.
        fragment_id="frag-1",
    )

    ss._set_widget_metadata(meta)
    ss._old_state[wid] = 1
    ss._new_widget_state.set_from_value(wid, 2)  # a changed value

    mock_ctx = MagicMock()
    # Self-contained: initialize ThreadState so this test doesn't depend on
    # test ordering or another fixture having seeded the ContextVar.
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    assert ThreadState.get().in_fragment_callback is False
    # Rerun is re-queued rather than swallowed.
    mock_ctx.script_requests.request_rerun_batch.assert_called_once()


def test_on_change_callback_rerun_is_requeued() -> None:
    """st.rerun() in a single-callback widget re-queues the rerun."""

    requeue_calls: list[RerunData] = []

    def cb() -> None:
        raise RerunException(RerunData())

    ss = SessionState()
    wid = "w1"
    meta = WidgetMetadata(
        id=wid,
        deserializer=lambda v: v,
        serializer=lambda v: v,
        value_type="int_value",
        callback=cb,
    )
    ss._set_widget_metadata(meta)
    ss._old_state[wid] = 0
    ss._new_widget_state.set_from_value(wid, 1)

    mock_ctx = MagicMock()
    mock_ctx.script_requests.request_rerun_batch.side_effect = lambda batch: (
        requeue_calls.extend(batch)
    )
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    assert len(requeue_calls) == 1


def test_normal_callback_return_queues_no_rerun() -> None:
    """A callback returning normally does not itself queue a rerun request."""
    ss = SessionState()
    wid = "w1"
    meta = WidgetMetadata(
        id=wid,
        deserializer=lambda v: v,
        serializer=lambda v: v,
        value_type="int_value",
        callback=lambda: None,
    )
    ss._set_widget_metadata(meta)
    ss._old_state[wid] = 0
    ss._new_widget_state.set_from_value(wid, 1)

    mock_ctx = MagicMock()
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    mock_ctx.script_requests.request_rerun_batch.assert_not_called()


def test_plain_rerun_plus_normal_callback_queues_one_rerun() -> None:
    """One plain st.rerun() and one normal return produce a single re-queued rerun.

    Neither callback asked for a targeted fragment rerun, so no extra full-app
    rerun is forced.
    """

    ss = SessionState()
    wid1, wid2 = "w1", "w2"

    def cb_rerun() -> None:
        raise RerunException(RerunData())

    for wid, cb in [(wid1, cb_rerun), (wid2, lambda: None)]:
        meta = WidgetMetadata(
            id=wid,
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="int_value",
            callback=cb,
        )
        ss._set_widget_metadata(meta)
        ss._old_state[wid] = 0
        ss._new_widget_state.set_from_value(wid, 1)

    mock_ctx = MagicMock()
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    # Only the re-queued rerun from the explicit st.rerun() call. No extra forced
    # rerun because neither callback requested a targeted rerun — no conflict.
    mock_ctx.script_requests.request_rerun_batch.assert_called_once()


def test_fragment_widget_callback_rerun_is_requeued() -> None:
    """A fragment widget callback calling st.rerun() re-queues the rerun."""

    requeue_calls: list[RerunData] = []

    def cb() -> None:
        raise RerunException(RerunData())

    ss = SessionState()
    wid = "w-frag"
    meta = WidgetMetadata(
        id=wid,
        deserializer=lambda v: v,
        serializer=lambda v: v,
        value_type="int_value",
        callback=cb,
        fragment_id="frag-1",
    )
    ss._set_widget_metadata(meta)
    ss._old_state[wid] = 0
    ss._new_widget_state.set_from_value(wid, 1)

    mock_ctx = MagicMock()
    mock_ctx.script_requests.request_rerun_batch.side_effect = lambda batch: (
        requeue_calls.extend(batch)
    )
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    assert len(requeue_calls) == 1


# The page the interaction is running on. A mocked ctx has to pin it and every
# non-navigating request has to carry it: a bare MagicMock attribute never equals a
# RerunData's page_script_hash, so an unpinned ctx makes every request look like an
# st.switch_page() to somewhere else.
_CURRENT_PAGE_HASH = "current-page-hash"


def _state_with_changed_widgets(
    widgets: list[tuple[str, Callable[[], None] | None]],
) -> SessionState:
    """Build a SessionState where every listed widget changed, with the given callbacks."""
    ss = SessionState()
    for wid, cb in widgets:
        ss._set_widget_metadata(
            WidgetMetadata(
                id=wid,
                deserializer=lambda v: v,
                serializer=lambda v: v,
                value_type="int_value",
                callback=cb,
            )
        )
        ss._old_state[wid] = 0
        ss._new_widget_state.set_from_value(wid, 1)
    return ss


def _call_callbacks_in_main_script(ss: SessionState) -> list[RerunData]:
    """Run ss._call_callbacks() as a main-script interaction, returning queued requests."""
    requeue_calls: list[RerunData] = []

    mock_ctx = MagicMock()
    # No fragment is running, so the interaction's default rerun is the full app. Pin
    # this explicitly: a bare MagicMock attribute is truthy and would read as a
    # fragment interaction.
    mock_ctx.fragment_ids_this_run = None
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    mock_ctx.script_requests.request_rerun_batch.side_effect = lambda batch: (
        requeue_calls.extend(batch)
    )
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    return requeue_calls


def _raise_targeted_rerun() -> None:
    """Simulate ``st.rerun("<key>")`` from a main-script widget callback.

    ``is_fragment_scoped_rerun=True`` tells the runner to preempt the current
    run and execute the targeted fragment immediately.
    """
    raise RerunException(
        RerunData(
            page_script_hash=_CURRENT_PAGE_HASH,
            fragment_id_queue=["other-frag"],
            is_fragment_scoped_rerun=True,
        )
    )


def _raise_fragment_origin_targeted_rerun() -> None:
    """Simulate ``st.rerun("<key>")`` from a fragment widget callback.

    ``is_fragment_scoped_rerun=True`` — keyed targets always preempt the
    interaction's default rerun, regardless of where the widget lives.
    """
    raise RerunException(
        RerunData(
            page_script_hash=_CURRENT_PAGE_HASH,
            fragment_id_queue=["other-frag"],
            is_fragment_scoped_rerun=True,
        )
    )


def test_contextless_callback_dispatch_does_not_raise() -> None:
    """A contextless callback dispatch cannot queue full-app escalation."""
    normal_callback = MagicMock()
    ss = _state_with_changed_widgets(
        [("target", _raise_targeted_rerun), ("normal", normal_callback)]
    )
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=None,
    ):
        ss._call_callbacks(_changed_ids(ss))

    normal_callback.assert_called_once_with()


def test_changed_widget_without_callback_does_not_escalate() -> None:
    """A callback-less widget change does not override a targeted rerun.

    The developer's intent is expressed by the callback (``st.rerun("<key>")``).
    A passive value change on a callback-less widget (e.g. a form field) should
    not escalate to a full-app rerun — the value is already in session state.
    """

    ss = _state_with_changed_widgets(
        [("field", None), ("submit", _raise_targeted_rerun)]
    )

    requeue_calls = _call_callbacks_in_main_script(ss)

    # Only the targeted re-queue; no full-app escalation from the callback-less field.
    assert len(requeue_calls) == 1
    assert requeue_calls[0].fragment_id_queue == ["other-frag"]


def test_fragment_origin_target_with_callback_less_change_does_not_escalate() -> None:
    """A callback-less widget change does not escalate a fragment-origin targeted rerun.

    When the interaction originates inside a fragment, a keyed targeted
    rerun replaces the default fragment-scoped rerun.  A callback-less
    widget change should NOT trigger ``_request_full_app_rerun``.
    """

    requeue_calls: list[RerunData] = []

    ss = _state_with_changed_widgets(
        [("field", None), ("submit", _raise_fragment_origin_targeted_rerun)]
    )

    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = ["enclosing-frag"]
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    mock_ctx.script_requests.request_rerun_batch.side_effect = lambda batch: (
        requeue_calls.extend(batch)
    )
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    # Only the composing targeted re-queue; no full-app escalation.
    assert len(requeue_calls) == 1
    targeted = requeue_calls[0]
    assert targeted.fragment_id_queue == ["other-frag"]
    assert targeted.is_fragment_scoped_rerun is True


def test_changed_widgets_without_callbacks_queue_no_rerun() -> None:
    """Callback-less widget changes alone do not queue any extra rerun.

    The interaction's own run is already underway, so a changed callback-less widget
    needs no extra request — its values are already in session state.
    """

    ss = _state_with_changed_widgets([("field", None), ("other_field", None)])

    assert _call_callbacks_in_main_script(ss) == []


def test_forced_full_app_rerun_carries_only_replay_trigger_states() -> None:
    """Only ephemeral triggers are replayed by a forced full-app rerun.

    Non-trigger state already contains callback mutations, so replaying fresh browser
    values could overwrite them.

    Escalation requires a callback that explicitly wants the default (returns normally)
    alongside a targeted rerun.
    """

    requeue_calls: list[RerunData] = []

    ss = SessionState()
    # targeted_btn uses trigger_value (a button); normal_btn uses int_value (non-trigger)
    ss._set_widget_metadata(
        WidgetMetadata(
            id="targeted_btn",
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="trigger_value",
            callback=_raise_targeted_rerun,
        )
    )
    ss._old_state["targeted_btn"] = False
    ss._new_widget_state.set_from_value("targeted_btn", True)

    ss._set_widget_metadata(
        WidgetMetadata(
            id="normal_btn",
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="int_value",
            callback=lambda: None,
        )
    )
    ss._old_state["normal_btn"] = 0
    ss._new_widget_state.set_from_value("normal_btn", 1)

    # Simulate on_script_will_rerun stashing the proto.
    proto_states = WidgetStatesProto()
    trigger_ws = proto_states.widgets.add()
    trigger_ws.id = "targeted_btn"
    trigger_ws.trigger_value = True
    nontrigger_ws = proto_states.widgets.add()
    nontrigger_ws.id = "normal_btn"
    nontrigger_ws.int_value = 1
    file_chat_ws = proto_states.widgets.add()
    file_chat_ws.id = "file_chat"
    file_chat_ws.chat_input_value.data = ""
    file_chat_ws.chat_input_value.file_uploader_state.uploaded_file_info.add().file_id = "file"
    ss._current_interaction_widget_states = proto_states

    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = None
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    mock_ctx.script_requests.request_rerun_batch.side_effect = lambda batch: (
        requeue_calls.extend(batch)
    )
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    assert len(requeue_calls) == 2
    forced = requeue_calls[-1]
    assert not forced.fragment_id_queue
    assert not forced.is_fragment_scoped_rerun
    assert forced.widget_states is None
    assert forced.replay_trigger_states is None
    replay_carrier = requeue_calls[0]
    assert replay_carrier.replay_trigger_states is not None
    assert [state.id for state in replay_carrier.replay_trigger_states.widgets] == [
        "targeted_btn",
        "file_chat",
    ]
    assert replay_carrier.replay_trigger_states.widgets[0].trigger_value is True


def test_callback_session_state_mutation_survives_escalation_replay() -> None:
    """Escalation does not overwrite callback mutations with stale browser state.

    A text input callback normalizes its value while a submit callback targets a
    fragment. The full-app rerun replays only the submit trigger, not the original
    unnormalized input from the browser.
    """

    requeue_calls: list[RerunData] = []

    ss = SessionState()

    # text_input widget: callback mutates session state
    ss._set_widget_metadata(
        WidgetMetadata(
            id="text_input_wid",
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="string_value",
            callback=lambda: ss.__setitem__("name", "stripped"),
        )
    )
    ss._old_state["text_input_wid"] = "old"
    ss._new_widget_state.set_from_value("text_input_wid", "  not stripped  ")

    # submit button: targets a fragment
    ss._set_widget_metadata(
        WidgetMetadata(
            id="submit_btn_wid",
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="trigger_value",
            callback=_raise_targeted_rerun,
        )
    )
    ss._old_state["submit_btn_wid"] = False
    ss._new_widget_state.set_from_value("submit_btn_wid", True)

    # Proto that the frontend sent (before callbacks ran)
    proto_states = WidgetStatesProto()
    ws_text = proto_states.widgets.add()
    ws_text.id = "text_input_wid"
    ws_text.string_value = "  not stripped  "
    ws_submit = proto_states.widgets.add()
    ws_submit.id = "submit_btn_wid"
    ws_submit.trigger_value = True
    ss._current_interaction_widget_states = proto_states

    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = None
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    mock_ctx.query_string = ""
    mock_ctx.cached_message_hashes = frozenset()
    mock_ctx.context_info = None
    mock_ctx.script_requests.request_rerun_batch.side_effect = lambda batch: (
        requeue_calls.extend(batch)
    )
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    # The escalated rerun must NOT include the text_input's string_value.
    assert len(requeue_calls) == 2
    forced = requeue_calls[-1]
    assert forced.widget_states is None
    assert forced.replay_trigger_states is None
    replay_carrier = requeue_calls[0]
    assert replay_carrier.replay_trigger_states is not None
    forwarded_ids = [w.id for w in replay_carrier.replay_trigger_states.widgets]
    assert "submit_btn_wid" in forwarded_ids
    assert "text_input_wid" not in forwarded_ids

    # Verify the callback's mutation is in session state.
    assert ss["name"] == "stripped"


def test_replay_only_state_applies_values_without_callbacks() -> None:
    """Consumed replay triggers remain visible without dispatching callbacks again."""
    ss = SessionState()
    trigger_wid = "submit_btn"
    meta = WidgetMetadata(
        id=trigger_wid,
        deserializer=lambda v: v,
        serializer=lambda v: v,
        value_type="trigger_value",
        callback=lambda: (_ for _ in ()).throw(AssertionError("should not fire")),
    )
    ss._set_widget_metadata(meta)

    proto_states = WidgetStatesProto()
    ws = proto_states.widgets.add()
    ws.id = trigger_wid
    ws.trigger_value = True

    ss.on_script_will_rerun(None, replay_trigger_states=proto_states)

    assert ss[trigger_wid] is True
    assert ss._current_interaction_widget_states is None


def test_fresh_callbacks_run_before_replay_overlay() -> None:
    """Fresh input dispatches once while replay input remains body-visible."""
    calls: list[str] = []
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)
    ss = SessionState()
    for wid in ("fresh", "replay"):
        ss._set_widget_metadata(
            WidgetMetadata(
                id=wid,
                deserializer=lambda v: v,
                serializer=lambda v: v,
                value_type="trigger_value",
                callback=lambda wid=wid: calls.append(wid),
            )
        )
        ss._old_state[wid] = False
    _render(ss, "fresh", "replay")

    fresh = WidgetStatesProto()
    fresh.widgets.add(id="fresh", trigger_value=True)
    replay = WidgetStatesProto()
    replay.widgets.add(id="replay", trigger_value=True)

    ss.on_script_will_rerun(fresh, replay_trigger_states=replay)

    assert calls == ["fresh"]
    assert ss["fresh"] is True
    assert ss["replay"] is True


def test_active_fresh_trigger_wins_over_replay_with_same_id() -> None:
    """An active fresh trigger takes precedence over replay for the same widget."""
    calls: list[str] = []
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)
    ss = SessionState()
    ss._set_widget_metadata(
        WidgetMetadata(
            id="trigger",
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="string_trigger_value",
            callback=lambda: calls.append("fresh"),
        )
    )
    ss._old_state["trigger"] = None
    _render(ss, "trigger")
    fresh = WidgetStatesProto()
    fresh.widgets.add(id="trigger").string_trigger_value.data = "new"
    replay = WidgetStatesProto()
    replay.widgets.add(id="trigger").string_trigger_value.data = "old"

    ss.on_script_will_rerun(fresh, replay_trigger_states=replay)

    assert calls == ["fresh"]
    assert ss["trigger"] == "new"


def test_active_fresh_chat_wins_over_hydrated_replay_with_same_id() -> None:
    """Fresh chat input is not overwritten by an older hydrated replay value."""
    calls: list[str] = []
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)
    ss = SessionState()
    ss._set_widget_metadata(
        WidgetMetadata(
            id="chat",
            deserializer=lambda value: value.data,
            serializer=lambda value: ChatInputValueProto(data=value),
            value_type="chat_input_value",
            callback=lambda: calls.append("fresh"),
        )
    )
    ss._old_state["chat"] = None
    _render(ss, "chat")
    fresh = WidgetStatesProto()
    fresh.widgets.add(id="chat").chat_input_value.data = "new"
    replay = WidgetStatesProto()
    replay.widgets.add(id="chat").chat_input_value.data = "old"

    ss.on_script_will_rerun(
        fresh,
        replay_trigger_states=replay,
        replay_trigger_values={"chat": "hydrated-old"},
    )

    assert calls == ["fresh"]
    assert ss["chat"] == "new"


def test_session_state_value_precedes_serialized_chat_proto() -> None:
    """A session-state value wins over a still-serialized chat proto.

    The read returns the proto's text without running its deserializer. A
    value written through session state is returned instead, and the proto
    stays serialized.
    """
    ss = SessionState()
    ss._key_id_mapper["prompt"] = "chat"
    proto = WidgetStateProto(id="chat")
    proto.chat_input_value.data = "from-proto"
    ss._new_widget_state.states["chat"] = Serialized(proto)

    assert ss.get_widget_value("chat") == "from-proto"

    ss._new_session_state["prompt"] = "from-session"

    assert ss.get_widget_value("chat") == "from-session"
    assert isinstance(ss._new_widget_state.states["chat"], Serialized)


def test_get_widget_value_reads_unfired_chat_proto_as_none() -> None:
    """A chat proto without data reads as None, not ``""``, and stays serialized."""
    ss = SessionState()
    proto = WidgetStateProto(id="chat")
    proto.chat_input_value.SetInParent()
    ss._new_widget_state.states["chat"] = Serialized(proto)

    assert ss.get_widget_value("chat") is None
    assert isinstance(ss._new_widget_state.states["chat"], Serialized)


def test_get_widget_value_falls_back_to_previous_run() -> None:
    """The previous run's value is returned when this run has not stored one."""
    ss = SessionState()
    ss._key_id_mapper["prompt"] = "chat"
    ss._old_state["chat"] = "previous"

    assert ss.get_widget_value("chat") == "previous"

    with pytest.raises(KeyError):
        ss.get_widget_value("missing")


def test_get_widget_id_from_key_returns_the_registered_id() -> None:
    """A user key maps to the element ID it last registered under, else None."""
    ss = SessionState()
    ss._set_key_widget_mapping("$$ID-old-prompt", "prompt")
    ss._set_key_widget_mapping("$$ID-new-prompt", "prompt")

    assert ss.get_widget_id_from_key("prompt") == "$$ID-new-prompt"
    assert ss.get_widget_id_from_key("$$ID-new-prompt") is None
    assert ss.get_widget_id_from_key("missing") is None


def test_callback_mutation_survives_replay_overlay() -> None:
    """A replay overlay does not overwrite mutations made by fresh callbacks."""
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)
    ss = SessionState()
    ss["result"] = "before"
    ss._set_widget_metadata(
        WidgetMetadata(
            id="fresh",
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="trigger_value",
            callback=lambda: ss.__setitem__("result", "after"),
        )
    )
    ss._old_state["fresh"] = False
    ss._set_widget_metadata(
        WidgetMetadata(
            id="replay",
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="trigger_value",
            callback=lambda: (_ for _ in ()).throw(
                AssertionError("replay callback should not run")
            ),
        )
    )
    ss._old_state["replay"] = False
    _render(ss, "fresh", "replay")
    fresh = WidgetStatesProto()
    fresh.widgets.add(id="fresh", trigger_value=True)
    replay = WidgetStatesProto()
    replay.widgets.add(id="replay", trigger_value=True)

    ss.on_script_will_rerun(fresh, replay_trigger_states=replay)

    assert ss["result"] == "after"
    assert ss["replay"] is True


def test_preempting_callback_batch_carries_incoming_replay_state() -> None:
    """A second callback preemption forwards replay state from the interrupted run."""
    ss = _state_with_changed_widgets([("target", _raise_targeted_rerun)])
    replay = WidgetStatesProto()
    replay.widgets.add(id="already-processed", trigger_value=True)
    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = ["source"]
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss), incoming_replay_trigger_states=replay)

    mock_ctx.script_requests.request_rerun.assert_not_called()
    mock_ctx.script_requests.request_rerun_batch.assert_called_once()
    batch = mock_ctx.script_requests.request_rerun_batch.call_args.args[0]
    assert batch[0].replay_trigger_states == replay


def test_preempting_callback_batch_carries_hydrated_chat_replay() -> None:
    """A second callback preemption forwards a hydrated chat replay value."""
    ss = _state_with_changed_widgets([("target", _raise_targeted_rerun)])
    replay = WidgetStatesProto()
    replay.widgets.add(id="chat").chat_input_value.data = ""
    hydrated_chat = object()
    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = ["source"]
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(
            _changed_ids(ss),
            incoming_replay_trigger_states=replay,
            incoming_replay_trigger_values={"chat": hydrated_chat},
        )

    batch = mock_ctx.script_requests.request_rerun_batch.call_args.args[0]
    assert batch[0].replay_trigger_states == replay
    assert batch[0].replay_trigger_values == {"chat": hydrated_chat}


def test_targeted_callback_batch_replays_current_interaction_trigger() -> None:
    """A targeted callback rerun carries the current interaction trigger."""
    ss = _state_with_changed_widgets([("target", _raise_targeted_rerun)])
    interaction = WidgetStatesProto()
    interaction.widgets.add(id="submit", trigger_value=True)
    ss._current_interaction_widget_states = interaction
    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = ["source"]
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    batch = mock_ctx.script_requests.request_rerun_batch.call_args.args[0]
    assert batch[0].replay_trigger_states == interaction


def test_targeted_chat_replay_preserves_hydrated_uploaded_files() -> None:
    """A targeted callback rerun restores chat files without deserializing twice."""
    file_rec = UploadedFileRec("file", "payload.txt", "text/plain", b"contents")
    uploaded_file = UploadedFile(
        file_rec,
        FileURLsProto(file_id="file", delete_url="delete", upload_url="upload"),
    )
    audio_rec = UploadedFileRec("audio", "recording.wav", "audio/wav", b"audio")
    uploaded_audio = UploadedFile(
        audio_rec,
        FileURLsProto(file_id="audio", delete_url="delete", upload_url="upload"),
    )
    chat_value = ChatInputValue(
        text="",
        files=[uploaded_file],
        audio=uploaded_audio,
        _include_files=True,
        _include_audio=True,
    )

    ss = SessionState()
    ss._set_widget_metadata(
        WidgetMetadata(
            id="chat",
            deserializer=lambda _: (_ for _ in ()).throw(
                AssertionError("hydrated replay must not deserialize again")
            ),
            serializer=lambda value: ChatInputValueProto(data=value.text),
            value_type="chat_input_value",
            callback=_raise_targeted_rerun,
        )
    )
    ss._old_state["chat"] = None
    ss._new_widget_state.set_from_value("chat", chat_value)
    interaction = WidgetStatesProto()
    interaction_chat = interaction.widgets.add(id="chat").chat_input_value
    interaction_chat.data = ""
    interaction_chat.file_uploader_state.uploaded_file_info.add().file_id = "file"
    ss._current_interaction_widget_states = interaction

    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = ["source"]
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    batch = mock_ctx.script_requests.request_rerun_batch.call_args.args[0]
    rerun_data = batch[0]
    assert rerun_data.replay_trigger_values == {"chat": chat_value}

    ss.on_script_will_rerun(
        None,
        replay_trigger_states=rerun_data.replay_trigger_states,
        replay_trigger_values=rerun_data.replay_trigger_values,
    )

    replayed_value = ss._new_widget_state["chat"]
    assert replayed_value is chat_value
    assert replayed_value.files[0].name == "payload.txt"
    assert replayed_value.files[0].getvalue() == b"contents"
    assert replayed_value.audio is uploaded_audio
    assert replayed_value.audio.getvalue() == b"audio"


class TargetedChatAttachmentReplayIntegrationTest(DeltaGeneratorTestCase):
    def test_targeted_chat_attachment_replay_survives_deserialization_and_request_queue(
        self,
    ) -> None:
        """An attachment-only chat value survives targeted replay as a real object."""
        ctx = self.script_run_ctx
        session_state = ctx.session_state._state
        script_requests = ctx.script_requests
        assert script_requests is not None

        widget_id = "chat-widget"
        user_key = "replay_chat"
        file_id = "replay-file"
        file_bytes = b"replayed contents"
        ctx.uploaded_file_mgr.add_file(
            session_id=ctx.session_id,
            file=UploadedFileRec(
                file_id,
                "replay.txt",
                "text/plain",
                file_bytes,
            ),
        )
        ctx.fragment_storage.register(
            "result-fragment-id",
            lambda: None,
            target_key="chat-result",
        )
        ctx.fragment_ids_this_run = ["source-fragment-id"]

        callback_count = 0

        def rerun_result_fragment() -> None:
            nonlocal callback_count
            callback_count += 1
            st.rerun("chat-result")

        serde = ChatInputSerde(accept_files=True, accept_audio=False)
        session_state.register_widget(
            WidgetMetadata(
                id=widget_id,
                deserializer=serde.deserialize,
                serializer=serde.serialize,
                value_type="chat_input_value",
                callback=rerun_result_fragment,
                fragment_id="source-fragment-id",
            ),
            user_key=user_key,
        )

        fresh_states = WidgetStatesProto()
        fresh_chat = fresh_states.widgets.add(id=widget_id).chat_input_value
        fresh_chat.data = ""
        file_info = fresh_chat.file_uploader_state.uploaded_file_info.add()
        file_info.file_id = file_id
        file_info.file_urls.file_id = file_id
        file_info.file_urls.upload_url = "upload"
        file_info.file_urls.delete_url = "delete"
        assert fresh_chat.HasField("data")

        session_state.on_script_will_rerun(fresh_states)

        assert callback_count == 1
        assert ctx.uploaded_file_mgr.get_files(ctx.session_id, [file_id]) == []

        request = script_requests.on_scriptrunner_yield()
        assert request is not None
        assert request.type is ScriptRequestType.RERUN
        assert request.rerun_data.replay_trigger_states is not None
        hydrated_value = request.rerun_data.replay_trigger_values[widget_id]
        assert isinstance(hydrated_value, ChatInputValue)

        session_state.on_script_will_rerun(
            request.rerun_data.widget_states,
            replay_trigger_states=request.rerun_data.replay_trigger_states,
            replay_trigger_values=request.rerun_data.replay_trigger_values,
        )

        assert callback_count == 1
        replayed_value = session_state[user_key]
        assert replayed_value is hydrated_value
        assert replayed_value.text == ""
        assert len(replayed_value.files) == 1
        assert replayed_value.files[0].name == "replay.txt"
        assert replayed_value.files[0].type == "text/plain"
        assert replayed_value.files[0].getvalue() == file_bytes


def test_app_wide_escalation_preserves_hydrated_chat_through_request_queue() -> None:
    """A later full-app batch item does not discard the chat replay payload."""
    hydrated_chat = object()
    ss = SessionState()
    ss._set_widget_metadata(
        WidgetMetadata(
            id="chat",
            deserializer=lambda _: (_ for _ in ()).throw(
                AssertionError("hydrated replay must not deserialize again")
            ),
            serializer=lambda value: value,
            value_type="chat_input_value",
            callback=_raise_targeted_rerun,
        )
    )
    ss._old_state["chat"] = None
    ss._new_widget_state.set_from_value("chat", hydrated_chat)
    ss._set_widget_metadata(
        WidgetMetadata(
            id="normal",
            deserializer=lambda value: value,
            serializer=lambda value: value,
            value_type="int_value",
            callback=lambda: None,
        )
    )
    ss._old_state["normal"] = 0
    ss._new_widget_state.set_from_value("normal", 1)
    interaction = WidgetStatesProto()
    interaction.widgets.add(id="chat").chat_input_value.data = ""
    ss._current_interaction_widget_states = interaction

    script_requests = ScriptRequests()
    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = None
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    mock_ctx.script_requests = script_requests
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    request = script_requests.on_scriptrunner_yield()
    assert request is not None
    assert request.rerun_data.fragment_id_queue == []
    assert request.rerun_data.replay_trigger_values == {"chat": hydrated_chat}


def test_targeted_preemption_combines_incoming_and_current_replay_triggers() -> None:
    """Targeted preemption combines incoming and current replay triggers."""
    ss = _state_with_changed_widgets([("target", _raise_targeted_rerun)])
    incoming_replay = WidgetStatesProto()
    incoming_replay.widgets.add(id="already-processed", trigger_value=True)
    current_interaction = WidgetStatesProto()
    current_interaction.widgets.add(id="submit", trigger_value=True)
    ss._current_interaction_widget_states = current_interaction
    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = ["source"]
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(
            _changed_ids(ss), incoming_replay_trigger_states=incoming_replay
        )

    batch = mock_ctx.script_requests.request_rerun_batch.call_args.args[0]
    replay = batch[0].replay_trigger_states
    assert replay is not None
    assert [(state.id, state.trigger_value) for state in replay.widgets] == [
        ("already-processed", True),
        ("submit", True),
    ]


def test_disabled_widget_change_does_not_force_app_wide_rerun() -> None:
    """A disabled widget's reported change is forged or stale, so it is ignored.

    The boundary check refuses it, so its callback cannot vote for the
    interaction's default rerun and escalate the targeted one.
    """
    requeue_calls: list[RerunData] = []
    ss = SessionState()
    for wid, callback, disabled in [
        ("field", lambda: None, True),
        ("submit", _raise_targeted_rerun, False),
    ]:
        ss._set_widget_metadata(
            WidgetMetadata(
                id=wid,
                deserializer=lambda v: v,
                serializer=lambda v: v,
                value_type="int_value",
                callback=callback,
                disabled=disabled,
            )
        )
        ss._old_state[wid] = 0
    _render(ss, "field", "submit")
    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = None
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    mock_ctx.script_requests.request_rerun_batch.side_effect = lambda batch: (
        requeue_calls.extend(batch)
    )
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss.on_script_will_rerun(
            WidgetStatesProto(
                widgets=[
                    WidgetStateProto(id="field", int_value=1),
                    WidgetStateProto(id="submit", int_value=1),
                ]
            )
        )

    assert len(requeue_calls) == 1
    assert requeue_calls[0].fragment_id_queue == ["other-frag"]


def test_main_script_interaction_escalates_targeted_rerun_to_full_app() -> None:
    """A main-script interaction's default is app-wide, so it trumps the targets.

    - One callback requests a fragment-scoped rerun; another returns normally.
    - After both run: the targeted re-queue plus one forced full-app request.
    - The forced request has no fragment scope and no widget_states.
    """

    requeue_calls: list[RerunData] = []

    def cb_targeted() -> None:
        raise RerunException(
            RerunData(
                page_script_hash=_CURRENT_PAGE_HASH,
                fragment_id_queue=["frag-1"],
                is_fragment_scoped_rerun=True,
            )
        )

    ss = SessionState()
    wid1, wid2 = "w1", "w2"
    for wid, cb in [(wid1, cb_targeted), (wid2, lambda: None)]:
        meta = WidgetMetadata(
            id=wid,
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="int_value",
            callback=cb,
        )
        ss._set_widget_metadata(meta)
        ss._old_state[wid] = 0
        ss._new_widget_state.set_from_value(wid, 1)

    mock_ctx = MagicMock()
    # Main-script interaction; see _call_callbacks_in_main_script for why this is pinned.
    mock_ctx.fragment_ids_this_run = None
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    mock_ctx.script_requests.request_rerun_batch.side_effect = lambda batch: (
        requeue_calls.extend(batch)
    )
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    # The targeted re-queue plus one forced full-app rerun.
    assert len(requeue_calls) == 2
    forced = requeue_calls[-1]
    assert forced.fragment_id_queue == []
    assert forced.is_fragment_scoped_rerun is False
    assert forced.widget_states is None


def test_fragment_interaction_does_not_escalate_targeted_rerun() -> None:
    """A fragment interaction is not widened to the whole app by a normal return.

    The interacting widget lives inside a fragment, so the rerun a normally-returning
    callback leaves in place covers only that fragment. The targeted rerun replaces it,
    per specs/2026-06-23-event-scoped-fragment-reruns/product-spec.md ("A targeted rerun
    replaces the interaction's default rerun") — forcing a full-app rerun here would
    discard the partial update instead.
    """

    requeue_calls: list[RerunData] = []

    def cb_targeted() -> None:
        raise RerunException(
            RerunData(fragment_id_queue=["frag-1"], is_fragment_scoped_rerun=True)
        )

    ss = SessionState()
    for wid, cb in [("w1", cb_targeted), ("w2", lambda: None)]:
        meta = WidgetMetadata(
            id=wid,
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="int_value",
            callback=cb,
            fragment_id="frag-1",
        )
        ss._set_widget_metadata(meta)
        ss._old_state[wid] = 0
        ss._new_widget_state.set_from_value(wid, 1)

    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = ["frag-1"]
    mock_ctx.script_requests.request_rerun_batch.side_effect = lambda batch: (
        requeue_calls.extend(batch)
    )
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    # Only the targeted re-queue: the fragment-scoped default was not escalated.
    assert len(requeue_calls) == 1
    assert requeue_calls[0].fragment_id_queue == ["frag-1"]


def test_callbacks_all_targeted_do_not_force_full_app_rerun() -> None:
    """All-targeted callbacks only re-queue; no extra full-app rerun is forced.

    When every callback requests a fragment-scoped rerun, there is no conflicting
    default to satisfy, so the code only re-queues each request.
    """

    requeue_calls: list[RerunData] = []

    def cb_frag_1() -> None:
        raise RerunException(
            RerunData(fragment_id_queue=["frag-1"], is_fragment_scoped_rerun=True)
        )

    def cb_frag_2() -> None:
        raise RerunException(
            RerunData(fragment_id_queue=["frag-2"], is_fragment_scoped_rerun=True)
        )

    ss = SessionState()
    for wid, cb in [("w1", cb_frag_1), ("w2", cb_frag_2)]:
        meta = WidgetMetadata(
            id=wid,
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="int_value",
            callback=cb,
        )
        ss._set_widget_metadata(meta)
        ss._old_state[wid] = 0
        ss._new_widget_state.set_from_value(wid, 1)

    mock_ctx = MagicMock()
    # Pin a main-script interaction, whose default rerun is the full app: the "no
    # force" result then comes from no callback voting for the default, not from the
    # fragment gate suppressing it.
    mock_ctx.fragment_ids_this_run = None
    mock_ctx.script_requests.request_rerun_batch.side_effect = lambda batch: (
        requeue_calls.extend(batch)
    )
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    # Only the two targeted re-queues; no forced full-app rerun was added.
    assert len(requeue_calls) == 2
    assert all(d.is_fragment_scoped_rerun for d in requeue_calls)


_TARGET_PAGE_HASH = "target-page-hash"
_CURRENT_QUERY_STRING = "from=current"
_TARGET_QUERY_STRING = "utm_source=nav"


def _raise_switch_page() -> None:
    """Raise what ``st.switch_page()`` sends: a full-app rerun of another page.

    It carries its own ``query_string`` because ``st.switch_page`` rewrites the query
    params before requesting the rerun.
    """
    raise RerunException(
        RerunData(
            query_string=_TARGET_QUERY_STRING,
            page_script_hash=_TARGET_PAGE_HASH,
        )
    )


def _raise_plain_rerun() -> None:
    """Raise what a plain ``st.rerun()`` sends: a full-app rerun of the current page."""
    raise RerunException(
        RerunData(
            query_string=_CURRENT_QUERY_STRING,
            page_script_hash=_CURRENT_PAGE_HASH,
        )
    )


def _raise_fragment_scoped_rerun() -> None:
    """Raise what ``st.rerun(scope="fragment")`` sends: this page, one fragment."""
    raise RerunException(
        RerunData(
            query_string=_CURRENT_QUERY_STRING,
            page_script_hash=_CURRENT_PAGE_HASH,
            fragment_id_queue=["frag-1"],
            is_fragment_scoped_rerun=True,
        )
    )


def _coalesce_callback_requests(
    callbacks: list[Callable[[], None]],
    *,
    fragment_ids_this_run: list[str] | None = None,
) -> RerunData:
    """Run an interaction's callbacks against a real ``ScriptRequests``.

    Returns the single request the ScriptRunner would then pick up, so a test sees what
    coalescing actually produced rather than what ``_call_callbacks`` passed in.
    ``callbacks`` are dispatched in the order given: dispatch order within an
    interaction is not guaranteed, so each shape has to hold for either order.
    """
    ss = SessionState()
    for index, callback in enumerate(callbacks):
        wid = f"w{index}"
        ss._set_widget_metadata(
            WidgetMetadata(
                id=wid,
                deserializer=lambda v: v,
                serializer=lambda v: v,
                value_type="int_value",
                callback=callback,
            )
        )
        ss._old_state[wid] = 0
        ss._new_widget_state.set_from_value(wid, 1)

    script_requests = ScriptRequests()
    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = fragment_ids_this_run
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    mock_ctx.query_string = _CURRENT_QUERY_STRING
    mock_ctx.cached_message_hashes = frozenset()
    mock_ctx.context_info = None
    mock_ctx.script_requests = script_requests
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss._call_callbacks(_changed_ids(ss))

    request = script_requests.on_scriptrunner_ready()
    assert request.type is ScriptRequestType.RERUN
    return request.rerun_data


def test_callback_switch_page_keeps_its_target_page() -> None:
    """A lone st.switch_page() in a callback navigates.

    The ordinary case, and the baseline the two-callback tests below must match:
    the coalesced request names the target page and carries the query params
    ``st.switch_page`` set.
    """
    rerun_data = _coalesce_callback_requests([_raise_switch_page])

    assert rerun_data.page_script_hash == _TARGET_PAGE_HASH
    assert rerun_data.query_string == _TARGET_QUERY_STRING


@pytest.mark.parametrize("switch_page_first", [True, False])
def test_callback_switch_page_survives_a_second_plain_rerun(
    switch_page_first: bool,
) -> None:
    """st.switch_page() and st.rerun() in one interaction still navigate.

    Both requests are parked until the last callback returns and then replayed into
    ``ScriptRequests``, where coalescing takes ``page_script_hash`` and ``query_string``
    from whichever request came last. Replaying the plain st.rerun() last therefore
    silently redirected the app back to the page the user asked to leave, dropping the
    navigation and its query params with no error anywhere.
    """
    callbacks = [_raise_switch_page, _raise_plain_rerun]
    if not switch_page_first:
        callbacks.reverse()

    rerun_data = _coalesce_callback_requests(callbacks)

    assert rerun_data.page_script_hash == _TARGET_PAGE_HASH
    assert rerun_data.query_string == _TARGET_QUERY_STRING


@pytest.mark.parametrize("switch_page_first", [True, False])
def test_callback_switch_page_survives_a_fragment_scoped_rerun(
    switch_page_first: bool,
) -> None:
    """st.switch_page() beats a fragment-scoped rerun from the same interaction.

    Navigating reruns the whole app, so the fragment target is dropped either way —
    but the target page and its query params must survive. Runs as a fragment
    interaction because that is the only way ``st.rerun(scope="fragment")`` is reachable.
    """
    callbacks = [_raise_switch_page, _raise_fragment_scoped_rerun]
    if not switch_page_first:
        callbacks.reverse()

    rerun_data = _coalesce_callback_requests(
        callbacks, fragment_ids_this_run=["frag-1"]
    )

    assert rerun_data.page_script_hash == _TARGET_PAGE_HASH
    assert rerun_data.query_string == _TARGET_QUERY_STRING
    assert rerun_data.fragment_id_queue == []
    assert rerun_data.is_fragment_scoped_rerun is False


@pytest.mark.parametrize("switch_page_first", [True, False])
def test_pending_navigation_suppresses_forced_full_app_rerun(
    switch_page_first: bool,
) -> None:
    """A pending navigation stands in for the forced full-app rerun.

    The forced request exists to guarantee an app-wide rerun when a targeted one would
    otherwise preempt the body, but it always names the *current* page. Navigating is
    already app-wide, so queueing it on top would only undo the navigation.
    """
    callbacks = [_raise_switch_page, _raise_targeted_rerun]
    if not switch_page_first:
        callbacks.reverse()

    rerun_data = _coalesce_callback_requests(callbacks)

    assert rerun_data.page_script_hash == _TARGET_PAGE_HASH
    assert rerun_data.query_string == _TARGET_QUERY_STRING
    assert rerun_data.fragment_id_queue == []


def test_targeted_rerun_without_navigation_still_forces_full_app_rerun() -> None:
    """Without a navigation the forced full-app rerun still fires.

    The counterpart to the suppression test above: the guard keys on a pending
    navigation only, so a targeted rerun competing with a normal return must still get
    the app-wide request queued on top of it, on the page already running.
    """
    ss = _state_with_changed_widgets(
        [("w1", _raise_targeted_rerun), ("w2", lambda: None)]
    )

    requeue_calls = _call_callbacks_in_main_script(ss)

    assert len(requeue_calls) == 2
    forced = requeue_calls[-1]
    assert forced.page_script_hash == _CURRENT_PAGE_HASH
    assert forced.fragment_id_queue == []


def test_reruns_without_navigation_keep_their_dispatch_order() -> None:
    """Reordering is a no-op when nothing navigates.

    Every request names the current page, so the sort that moves a navigating request
    last must leave the queue exactly as the callbacks produced it.
    """
    ss = _state_with_changed_widgets(
        [("w1", _raise_fragment_scoped_rerun), ("w2", _raise_plain_rerun)]
    )

    requeue_calls = _call_callbacks_in_main_script(ss)

    # The two callback requests in dispatch order, then the forced app-wide default.
    assert [data.fragment_id_queue for data in requeue_calls] == [["frag-1"], [], []]


@pytest.mark.parametrize("reverse", [False, True])
def test_two_fragment_targets_from_two_callbacks_both_run(reverse: bool) -> None:
    """Two targeted callbacks still contribute both fragments to the coalesced queue.

    Reordering only moves navigating requests, and there are none here, so the union
    ``ScriptRequests`` builds must keep both targets in dispatch order.
    """

    def cb_frag_2() -> None:
        raise RerunException(
            RerunData(
                page_script_hash=_CURRENT_PAGE_HASH,
                fragment_id_queue=["frag-2"],
                is_fragment_scoped_rerun=True,
            )
        )

    callbacks = [_raise_fragment_scoped_rerun, cb_frag_2]
    if reverse:
        callbacks.reverse()

    rerun_data = _coalesce_callback_requests(
        callbacks, fragment_ids_this_run=["frag-1", "frag-2"]
    )

    expected = ["frag-2", "frag-1"] if reverse else ["frag-1", "frag-2"]
    assert rerun_data.fragment_id_queue == expected
    assert rerun_data.page_script_hash == _CURRENT_PAGE_HASH


def test_updates():
    at = AppTest.from_file("test_data/linked_sliders.py").run()
    assert at.slider.values == [-100.0, -148.0]
    assert at.markdown.values == ["Celsius `-100.0`", "Fahrenheit `-148.0`"]

    # Both sliders update when first is changed
    at.slider[0].set_value(0.0).run()
    assert at.slider.values == [0.0, 32.0]
    assert at.markdown.values == ["Celsius `0.0`", "Fahrenheit `32.0`"]

    # Both sliders update when second is changed
    at.slider[1].set_value(212.0).run()
    assert at.slider.values == [100.0, 212.0]
    assert at.markdown.values == ["Celsius `100.0`", "Fahrenheit `212.0`"]

    # Sliders update when one is changed repeatedly
    at.slider[0].set_value(0.0).run()
    assert at.slider.values == [0.0, 32.0]
    at.slider[0].set_value(100.0).run()
    assert at.slider.values == [100.0, 212.0]


def test_serializable_check():
    """When the config option is on, adding unserializable data to session
    state should result in an exception.
    """
    with patch_config_options({"runner.enforceSerializableSessionState": True}):

        def script():
            import streamlit as st

            def unserializable_data():
                return lambda x: x

            st.session_state.unserializable = unserializable_data()

        at = AppTest.from_function(script).run()
        assert at.exception
        assert "pickle" in at.exception[0].value


def test_serializable_check_off():
    """When the config option is off, adding unserializable data to session
    state should work without errors.
    """
    with patch_config_options({"runner.enforceSerializableSessionState": False}):

        def script():
            import streamlit as st

            def unserializable_data():
                return lambda x: x

            st.session_state.unserializable = unserializable_data()

        at = AppTest.from_function(script).run()
        assert not at.exception


def check_roundtrip(widget_id: str, value: Any) -> None:
    session_state = _raw_session_state()
    wid = session_state._get_widget_id(widget_id)
    metadata = session_state._new_widget_state.widget_metadata[wid]
    serializer = metadata.serializer
    deserializer = metadata.deserializer

    assert deserializer(serializer(value)) == value


@patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
class SessionStateSerdeTest(DeltaGeneratorTestCase):
    def test_checkbox_serde(self):
        cb = st.checkbox("cb", key="cb")
        check_roundtrip("cb", cb)

    def test_color_picker_serde(self):
        cp = st.color_picker("cp", key="cp")
        check_roundtrip("cp", cp)

    def test_date_input_serde(self):
        date = st.date_input("date", key="date")
        check_roundtrip("date", date)

        date_interval = st.date_input(
            "date_interval",
            value=[datetime.now().date(), datetime.now().date() + timedelta(days=1)],
            key="date_interval",
        )
        check_roundtrip("date_interval", date_interval)

    def test_feedback_serde(self):
        feedback = st.feedback("stars", key="feedback")
        check_roundtrip("feedback", feedback)

    @patch("streamlit.elements.widgets.file_uploader._get_upload_files")
    def test_file_uploader_serde(self, get_upload_files_patch):
        file_rec = UploadedFileRec("file1", "file1", "type", b"123")
        uploaded_files = [
            UploadedFile(
                file_rec, FileURLsProto(file_id="1", delete_url="d1", upload_url="u1")
            )
        ]

        get_upload_files_patch.return_value = uploaded_files

        uploaded_file = st.file_uploader("file_uploader", key="file_uploader")
        check_roundtrip("file_uploader", uploaded_file)

    def test_multiselect_serde(self):
        multiselect = st.multiselect(
            "multiselect", options=["a", "b", "c"], key="multiselect"
        )
        check_roundtrip("multiselect", multiselect)

        multiselect_multiple = st.multiselect(
            "multiselect_multiple",
            options=["a", "b", "c"],
            default=["b", "c"],
            key="multiselect_multiple",
        )
        check_roundtrip("multiselect_multiple", multiselect_multiple)

    def test_number_input_serde(self):
        number = st.number_input("number", key="number")
        check_roundtrip("number", number)

        number_int = st.number_input("number_int", value=16777217, key="number_int")
        check_roundtrip("number_int", number_int)

    def test_radio_input_serde(self):
        radio = st.radio("radio", options=["a", "b", "c"], key="radio")
        check_roundtrip("radio", radio)

        radio_nondefault = st.radio(
            "radio_nondefault",
            options=["a", "b", "c"],
            index=1,
            key="radio_nondefault",
        )
        check_roundtrip("radio_nondefault", radio_nondefault)

    def test_selectbox_serde(self):
        selectbox = st.selectbox("selectbox", options=["a", "b", "c"], key="selectbox")
        check_roundtrip("selectbox", selectbox)

    def test_select_slider_serde(self):
        select_slider = st.select_slider(
            "select_slider", options=["a", "b", "c"], key="select_slider"
        )
        check_roundtrip("select_slider", select_slider)

        select_slider_range = st.select_slider(
            "select_slider_range",
            options=["a", "b", "c"],
            value=["a", "b"],
            key="select_slider_range",
        )
        check_roundtrip("select_slider_range", select_slider_range)

    def test_slider_serde(self):
        slider = st.slider("slider", key="slider")
        check_roundtrip("slider", slider)

        slider_float = st.slider("slider_float", value=0.5, key="slider_float")
        check_roundtrip("slider_float", slider_float)

        slider_date = st.slider(
            "slider_date",
            value=date.today(),
            key="slider_date",
        )
        check_roundtrip("slider_date", slider_date)

        slider_time = st.slider(
            "slider_time",
            value=datetime.now().time(),
            key="slider_time",
        )
        check_roundtrip("slider_time", slider_time)

        slider_datetime = st.slider(
            "slider_datetime",
            value=datetime.now(),
            key="slider_datetime",
        )
        check_roundtrip("slider_datetime", slider_datetime)

        slider_interval = st.slider(
            "slider_interval",
            value=[-1.0, 1.0],
            key="slider_interval",
        )
        check_roundtrip("slider_interval", slider_interval)

    def test_text_area_serde(self):
        text_area = st.text_area("text_area", key="text_area")
        check_roundtrip("text_area", text_area)

        text_area_default = st.text_area(
            "text_area_default",
            value="default",
            key="text_area_default",
        )
        check_roundtrip("text_area_default", text_area_default)

    def test_text_input_serde(self):
        text_input = st.text_input("text_input", key="text_input")
        check_roundtrip("text_input", text_input)

        text_input_default = st.text_input(
            "text_input_default",
            value="default",
            key="text_input_default",
        )
        check_roundtrip("text_input_default", text_input_default)

    def test_time_input_serde(self):
        time = st.time_input("time", key="time")
        check_roundtrip("time", time)

        time_datetime = st.time_input(
            "datetime",
            value=datetime.now(),
            key="time_datetime",
        )
        check_roundtrip("time_datetime", time_datetime)


def _compact_copy(state: SessionState) -> SessionState:
    """Return a compacted copy of the given SessionState."""
    state_copy = deepcopy(state)
    state_copy._compact_state()
    return state_copy


def _sorted_items(state: SessionState) -> list[tuple[str, Any]]:
    """Return all key-value pairs in the SessionState.
    The returned list is sorted by key for easier comparison.
    """
    return [(key, state[key]) for key in sorted(state._keys())]


class SessionStateMethodTests(unittest.TestCase):
    def setUp(self):
        self.old_state = {"foo": "bar", "baz": "qux", "corge": "grault"}
        self.new_session_state = {"foo": "bar2"}
        new_widget_state = WStates(
            {
                "baz": Value("qux2"),
                f"{GENERATED_ELEMENT_ID_PREFIX}-foo-None": Value("bar"),
            },
        )
        self.session_state = SessionState(
            self.old_state, self.new_session_state, new_widget_state
        )

    def test_compact(self):
        self.session_state._compact_state()
        assert self.session_state._old_state == {
            "foo": "bar2",
            "baz": "qux2",
            "corge": "grault",
            f"{GENERATED_ELEMENT_ID_PREFIX}-foo-None": "bar",
        }
        assert self.session_state._new_session_state == {}
        assert self.session_state._new_widget_state == WStates()

    # https://github.com/streamlit/streamlit/issues/7206
    def test_ignore_key_error_within_compact_state(self):
        wstates = WStates()

        widget_state = WidgetStateProto()
        widget_state.id = "widget_id_1"
        widget_state.int_value = 5
        wstates.set_widget_from_proto(widget_state)
        session_state = SessionState(self.old_state, self.new_session_state, wstates)
        # KeyError should be thrown from grabbing a key with no metadata
        # but _compact_state catches it so no KeyError should be thrown
        session_state._compact_state()
        with pytest.raises(KeyError):
            wstates["baz"]

    def test_compact_state_drops_values_without_metadata(self) -> None:
        """Compaction drops every widget value, including ones it cannot read."""
        wstates = WStates()
        wstates.set_widget_from_proto(WidgetStateProto(id="no_metadata", int_value=1))
        wstates.set_from_value("readable", 2)
        session_state = SessionState({}, {}, wstates)

        session_state._compact_state()

        assert wstates.states == {}
        assert session_state._old_state == {"readable": 2}

    def test_set_widgets_from_proto_rejects_oversized_widget_state(self):
        widget_state = WidgetStateProto()
        widget_state.id = "large_widget"
        widget_state.json_value = "x" * 1_100_000
        widget_states = WidgetStatesProto(widgets=[widget_state])

        with (
            patch_config_options({"server.maxWidgetStateSize": 1}),
            patch.object(runtime_util, "_max_widget_state_size_bytes", None),
            pytest.raises(WidgetStateSizeError, match="widget state size limit"),
        ):
            self.session_state.set_widgets_from_proto(widget_states)

        assert "large_widget" not in self.session_state._new_widget_state.states

    def test_set_widgets_from_proto_rejects_oversized_aggregate_widget_state(self):
        widget_states = WidgetStatesProto()
        for idx in range(2):
            widget_state = widget_states.widgets.add()
            widget_state.id = f"large_widget_{idx}"
            widget_state.string_value = "x" * 600_000

        with (
            patch_config_options({"server.maxWidgetStateSize": 1}),
            patch.object(runtime_util, "_max_widget_state_size_bytes", None),
            pytest.raises(WidgetStateSizeError, match="widget state size limit"),
        ):
            self.session_state.set_widgets_from_proto(widget_states)

        assert self.session_state._new_widget_state.states == {
            "baz": Value("qux2"),
            f"{GENERATED_ELEMENT_ID_PREFIX}-foo-None": Value("bar"),
        }

    def test_set_widgets_from_proto_accepts_widget_state_at_limit(self):
        """Widget state exactly at the size limit is accepted (boundary condition)."""
        widget_state = WidgetStateProto()
        widget_state.id = "boundary_widget"
        widget_state.string_value = "x" * 1000
        widget_states = WidgetStatesProto(widgets=[widget_state])

        # Set the limit to exactly the serialized size so the boundary (==) passes.
        with patch.object(
            runtime_util,
            "_max_widget_state_size_bytes",
            widget_states.ByteSize(),
        ):
            self.session_state.set_widgets_from_proto(widget_states)

        assert "boundary_widget" in self.session_state._new_widget_state.states

    def test_clear_state(self):
        # Sanity test
        keys = {"foo", "baz", "corge", f"{GENERATED_ELEMENT_ID_PREFIX}-foo-None"}
        assert keys == self.session_state._keys()

        # Clear state
        self.session_state.clear()

        # Keys should be empty
        assert set() == self.session_state._keys()

    def test_filtered_state(self):
        assert self.session_state.filtered_state == {
            "foo": "bar2",
            "baz": "qux2",
            "corge": "grault",
        }

    def test_filtered_state_resilient_to_missing_metadata(self):
        old_state = {"foo": "bar", "corge": "grault"}
        new_session_state = {}
        new_widget_state = WStates(
            {f"{GENERATED_ELEMENT_ID_PREFIX}-baz": Serialized(WidgetStateProto())},
        )
        self.session_state = SessionState(
            old_state, new_session_state, new_widget_state
        )

        assert self.session_state.filtered_state == {
            "foo": "bar",
            "corge": "grault",
        }

    def is_new_state_value(self):
        assert self.session_state.is_new_state_value("foo")
        assert not self.session_state.is_new_state_value("corge")

    def test_getitem(self):
        assert self.session_state["foo"] == "bar2"

    def test_getitem_error(self):
        with pytest.raises(KeyError):
            self.session_state["nonexistent"]

    def test_setitem(self):
        assert not self.session_state.is_new_state_value("corge")
        self.session_state["corge"] = "grault2"
        assert self.session_state["corge"] == "grault2"
        assert self.session_state.is_new_state_value("corge")

    def test_setitem_disallows_setting_created_widget(self):
        mock_ctx = MagicMock()
        mock_ctx.shared = SharedRunState()
        mock_ctx.shared.widget_ids_this_run.check_and_add("widget_id")

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=mock_ctx,
        ):
            with pytest.raises(StreamlitWidgetAlreadyInstantiatedError) as e:
                self.session_state._key_id_mapper.set_key_id_mapping(
                    {"widget_id": "widget_id"}
                )
                self.session_state["widget_id"] = "blah"
            message = str(e.value)
            assert "`st.session_state['widget_id']` cannot be modified" in message
            assert "before creating the widget" in message

    def test_setitem_disallows_setting_created_form(self):
        mock_ctx = MagicMock()
        mock_ctx.shared = SharedRunState()
        mock_ctx.shared.form_ids_this_run.check_and_add("form_id")

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=mock_ctx,
        ):
            with pytest.raises(StreamlitWidgetAlreadyInstantiatedError) as e:
                self.session_state["form_id"] = "blah"
            message = str(e.value)
            assert "`st.session_state['form_id']` cannot be modified" in message
            assert "before creating the widget" in message

    def test_reset_state_value(self):
        """Test that reset_state_value correctly sets a new state value.

        This test verifies that:
        1. A non-existent key can be set using reset_state_value
        2. The value is correctly stored in the session state
        3. The key is properly marked as a new state value
        """
        assert "corge" not in self.session_state._new_session_state
        self.session_state.reset_state_value("corge", "grault2")
        assert self.session_state["corge"] == "grault2"
        assert self.session_state.is_new_state_value("corge")

    def test_reset_state_value_allows_setting_created_widget(self):
        mock_ctx = MagicMock()
        mock_ctx.shared = SharedRunState()
        mock_ctx.shared.widget_ids_this_run.check_and_add("widget_id")

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=mock_ctx,
        ):
            self.session_state._key_id_mapper.set_key_id_mapping(
                {"widget_id": "widget_id"}
            )
            # This would normally fail with setitem, but reset_state_value bypasses this check.
            self.session_state.reset_state_value("widget_id", "blah")
            assert self.session_state["widget_id"] == "blah"

    def test_delitem(self):
        del self.session_state["foo"]
        assert "foo" not in self.session_state

    def test_delitem_errors(self):
        for key in ["_new_session_state", "_new_widget_state", "_old_state"]:
            with pytest.raises(KeyError):
                del self.session_state[key]

        with pytest.raises(KeyError):
            del self.session_state["nonexistent"]

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MagicMock(fragment_ids_this_run=None),
    )
    def test_remove_stale_widgets(self, mock_ctx: MagicMock):
        existing_widget_key = f"{GENERATED_ELEMENT_ID_PREFIX}-existing_widget"
        generated_widget_key = f"{GENERATED_ELEMENT_ID_PREFIX}-removed_widget"

        self.session_state._old_state = {
            existing_widget_key: True,
            generated_widget_key: True,
            "val_set_via_state": 5,
        }

        wstates = WStates()
        wstates.set_widget_metadata(
            WidgetMetadata(
                id=existing_widget_key,
                deserializer=str,
                serializer=bool,
                value_type="bool_value",
            )
        )
        wstates.set_widget_metadata(
            WidgetMetadata(
                id=generated_widget_key,
                deserializer=str,
                serializer=bool,
                value_type="bool_value",
            )
        )
        self.session_state._new_widget_state = wstates

        self.session_state._remove_stale_widgets({existing_widget_key})

        assert self.session_state[existing_widget_key] is True
        assert generated_widget_key not in self.session_state
        assert self.session_state["val_set_via_state"] == 5

    def test_should_set_frontend_state_value_new_widget(self):
        # The widget is being registered for the first time, so there's no need
        # to have the frontend update with a new value.
        wstates = WStates()
        self.session_state._new_widget_state = wstates

        WIDGET_VALUE = 123

        metadata = WidgetMetadata(
            id=f"{GENERATED_ELEMENT_ID_PREFIX}-0-widget_id_1",
            deserializer=lambda _: WIDGET_VALUE,
            serializer=identity,
            value_type="int_value",
        )
        wsr = self.session_state.register_widget(
            metadata=metadata,
            user_key="widget_id_1",
        )
        assert not wsr.value_changed
        assert self.session_state["widget_id_1"] == WIDGET_VALUE

    def test_detect_unserializable(self):
        # Doesn't error when only serializable data is present
        self.session_state._check_serializable()

        def nested():
            return lambda x: x

        lam_func = nested()
        self.session_state["unserializable"] = lam_func
        with pytest.raises(UnserializableSessionStateError):
            self.session_state._check_serializable()


@given(state=stst.session_state())
@settings(deadline=400)
def test_compact_idempotent(state):
    assert _compact_copy(state) == _compact_copy(_compact_copy(state))


@given(state=stst.session_state())
@settings(deadline=400)
def test_compact_len(state):
    assert len(state) >= len(_compact_copy(state))


@given(state=stst.session_state())
@settings(deadline=400)
def test_compact_presence(state):
    assert _sorted_items(state) == _sorted_items(_compact_copy(state))


@given(
    m=stst.session_state(),
    key=stst.USER_KEY,
    value1=hst.integers(),
    value2=hst.integers(),
)
def test_map_set_set(m, key, value1, value2):
    m[key] = value1
    l1 = len(m)
    m[key] = value2
    assert m[key] == value2
    assert len(m) == l1


@given(m=stst.session_state(), key=stst.USER_KEY, value1=hst.integers())
def test_map_set_del(m, key, value1):
    m[key] = value1
    l1 = len(m)
    del m[key]
    assert key not in m
    assert len(m) == l1 - 1


@given(state=stst.session_state())
def test_key_wid_lookup_equiv(state: SessionState):
    k_wid_map = state._key_id_mapper._key_id_mapping
    for k, wid in k_wid_map.items():
        assert state[k] == state[wid]


def test_map_set_del_3837_regression():
    """A regression test for `test_map_set_del` that involves too much setup
    to conveniently use the hypothesis `example` decorator."""

    meta1 = stst.mock_metadata(
        "   $$GENERATED_WIDGET_ID-e3e70682-c209-4cac-629f-6fbed82c07cd-None", 0
    )
    meta2 = stst.mock_metadata(
        "$$GENERATED_WIDGET_ID-f728b4fa-4248-5e3a-0a5d-2f346baa9455-0", 0
    )
    m = SessionState()
    m["0"] = 0
    m.register_widget(metadata=meta1, user_key=None)
    m._compact_state()

    m.register_widget(metadata=meta2, user_key="0")
    key = "0"
    value1 = 0

    m[key] = value1
    l1 = len(m)
    del m[key]
    assert key not in m
    assert len(m) == l1 - 1


class IsStaleWidgetTests(unittest.TestCase):
    def test_is_stale_widget_metadata_is_None(self):
        assert _is_stale_widget(None, {}, {})

    def test_is_stale_widget_active_id(self):
        metadata = WidgetMetadata(
            id="widget_id_1",
            deserializer=str,
            serializer=int,
            value_type="int_value",
        )
        assert not _is_stale_widget(metadata, {"widget_id_1"}, {})

    def test_is_stale_widget_unrelated_fragment(self):
        metadata = WidgetMetadata(
            id="widget_id_1",
            deserializer=str,
            serializer=int,
            value_type="int_value",
            fragment_id="my_fragment",
        )
        assert not _is_stale_widget(metadata, {"widget_id_2"}, {"some_other_fragment"})

    def test_is_stale_widget_actually_stale_fragment(self):
        metadata = WidgetMetadata(
            id="widget_id_1",
            deserializer=str,
            serializer=int,
            value_type="int_value",
            fragment_id="my_fragment",
        )
        assert _is_stale_widget(metadata, {"widget_id_2"}, {"my_fragment"})

    def test_is_stale_widget_actually_stale_no_fragment(self):
        metadata = WidgetMetadata(
            id="widget_id_1",
            deserializer=str,
            serializer=int,
            value_type="int_value",
            fragment_id="my_fragment",
        )
        assert _is_stale_widget(metadata, {"widget_id_2"}, {})


class SessionStateStatProviderTests(DeltaGeneratorTestCase):
    def test_session_state_stats_use_fast_proxy_by_default(self):
        state = _raw_session_state()

        with patch(
            "streamlit.runtime.stats.safe_sizeof",
            side_effect=AssertionError("safe_sizeof should not be called"),
        ):
            stat = state.get_stats()[CACHE_MEMORY_FAMILY][0]
            assert stat.category_name == "st_session_state"
            assert stat.byte_length == 0

            state["foo"] = 2
            assert state.get_stats()[CACHE_MEMORY_FAMILY][0].byte_length == 1

            st.checkbox("checkbox", key="checkbox")
            assert state.get_stats()[CACHE_MEMORY_FAMILY][0].byte_length == 2

    def test_session_state_stats(self):
        # TODO: document the values used here. They're somewhat arbitrary -
        #  we don't care about actual byte values, but rather that our
        #  SessionState isn't getting unexpectedly massive.
        with patch_config_options({"server.enableExpensiveMemoryStats": True}):
            state = _raw_session_state()
            stat = state.get_stats()[CACHE_MEMORY_FAMILY][0]
            assert stat.category_name == "st_session_state"

            # The expected size of the session state in bytes.
            # It composes of the session_state's fields, including the empty
            # sets the client value checks keep per session.
            expected_session_state_size_bytes = 3500

            init_size = stat.byte_length
            assert init_size < expected_session_state_size_bytes

            state["foo"] = 2
            new_size = state.get_stats()[CACHE_MEMORY_FAMILY][0].byte_length
            assert new_size > init_size
            assert new_size < expected_session_state_size_bytes

            state["foo"] = 1
            new_size_2 = state.get_stats()[CACHE_MEMORY_FAMILY][0].byte_length
            assert new_size_2 == new_size

            st.checkbox("checkbox", key="checkbox")
            new_size_3 = state.get_stats()[CACHE_MEMORY_FAMILY][0].byte_length
            assert new_size_3 > new_size_2
            assert new_size_3 - new_size_2 < expected_session_state_size_bytes

            state._compact_state()
            new_size_4 = state.get_stats()[CACHE_MEMORY_FAMILY][0].byte_length
            assert new_size_4 <= new_size_3


def test_session_state_repr_includes_class_and_field_names() -> None:
    """``repr(SessionState())`` includes the class name and at least one
    field name so it is useful for debugging.
    """
    result = repr(SessionState())
    # Class name and a known dataclass field should appear.
    assert "SessionState" in result
    assert "_new_widget_state" in result


def test_session_state_stat_provider_returns_empty_for_no_sessions() -> None:
    """``SessionStateStatProvider.get_stats`` returns an empty mapping with no sessions."""
    session_mgr = MagicMock()
    session_mgr.list_active_sessions.return_value = []

    provider = SessionStateStatProvider(_session_mgr=session_mgr)

    assert provider.get_stats() == {}
    assert provider.stats_families == (CACHE_MEMORY_FAMILY,)


def test_session_state_stat_provider_aggregates_session_stats() -> None:
    """``SessionStateStatProvider.get_stats`` aggregates stats across sessions."""
    session_info_1 = MagicMock()
    session_info_1.session.session_state.get_stats.return_value = {
        CACHE_MEMORY_FAMILY: [CacheStat("st_session_state", "k1", 100)],
    }
    session_info_2 = MagicMock()
    session_info_2.session.session_state.get_stats.return_value = {
        CACHE_MEMORY_FAMILY: [CacheStat("st_session_state", "k2", 200)],
    }
    session_mgr = MagicMock()
    session_mgr.list_active_sessions.return_value = [session_info_1, session_info_2]

    provider = SessionStateStatProvider(_session_mgr=session_mgr)

    result = provider.get_stats()
    assert CACHE_MEMORY_FAMILY in result
    assert sum(stat.byte_length for stat in result[CACHE_MEMORY_FAMILY]) == 300


class KeyIdMapperTest(unittest.TestCase):
    def test_key_id_mapping(self):
        key_id_mapper = KeyIdMapper()
        key_id_mapper.set_key_id_mapping({"key": "wid"})
        assert key_id_mapper.get_id_from_key("key") == "wid"
        assert key_id_mapper.get_key_from_id("wid") == "key"

    def test_key_id_mapping_errors(self):
        key_id_mapper = KeyIdMapper()
        key_id_mapper.set_key_id_mapping({"key": "wid"})
        assert key_id_mapper.get_id_from_key("nonexistent") is None
        with pytest.raises(KeyError):
            key_id_mapper.get_key_from_id("nonexistent")

    def test_key_id_mapping_clear(self):
        key_id_mapper = KeyIdMapper()
        key_id_mapper.set_key_id_mapping({"key": "wid"})
        assert key_id_mapper.get_id_from_key("key") == "wid"
        assert key_id_mapper.get_key_from_id("wid") == "key"
        key_id_mapper.clear()
        assert key_id_mapper.get_id_from_key("key") is None
        with pytest.raises(KeyError):
            key_id_mapper.get_key_from_id("wid")

    def test_key_id_mapping_delete(self):
        key_id_mapper = KeyIdMapper()
        key_id_mapper.set_key_id_mapping({"key": "wid"})
        assert key_id_mapper.get_id_from_key("key") == "wid"
        assert key_id_mapper.get_key_from_id("wid") == "key"
        del key_id_mapper["key"]
        assert key_id_mapper.get_id_from_key("key") is None
        with pytest.raises(KeyError):
            key_id_mapper.get_key_from_id("wid")

    def test_key_id_mapping_set_key_id_mapping(self):
        key_id_mapper = KeyIdMapper()
        key_id_mapper.set_key_id_mapping({"key": "wid"})
        key_id_mapper["key2"] = "wid2"
        assert key_id_mapper.get_id_from_key("key") == "wid"
        assert key_id_mapper.get_key_from_id("wid") == "key"
        assert key_id_mapper.get_id_from_key("key2") == "wid2"
        assert key_id_mapper.get_key_from_id("wid2") == "key2"

    def test_key_id_mapping_update(self):
        key_id_mapper = KeyIdMapper()
        key_id_mapper.set_key_id_mapping({"key": "wid"})
        assert key_id_mapper.get_id_from_key("key") == "wid"
        assert key_id_mapper.get_key_from_id("wid") == "key"

        key_id_mapper2 = KeyIdMapper()
        key_id_mapper2.set_key_id_mapping({"key2": "wid2"})
        key_id_mapper.update(key_id_mapper2)
        assert key_id_mapper.get_id_from_key("key2") == "wid2"
        assert key_id_mapper.get_key_from_id("wid2") == "key2"

        key_id_mapper3 = KeyIdMapper()
        key_id_mapper3.set_key_id_mapping({"key": "wid3"})
        key_id_mapper.update(key_id_mapper3)
        assert key_id_mapper.get_id_from_key("key") == "wid3"
        assert key_id_mapper.get_key_from_id("wid3") == "key"
        assert key_id_mapper.get_id_from_key("key2") == "wid2"
        assert key_id_mapper.get_key_from_id("wid2") == "key2"
        assert key_id_mapper.get_id_from_key("key") == "wid3"
        assert key_id_mapper.get_key_from_id("wid") == "key"


def test_key_id_mapper_tracks_previous_ids_after_retarget_and_delete() -> None:
    """Track the IDs that still map back after a key changes or disappears."""
    mapper = KeyIdMapper()
    mapper["first"] = "old"
    mapper["first"] = "current"
    assert mapper.get_previous_ids("first") == {"old"}

    mapper["second"] = "old"
    assert not mapper.get_previous_ids("first")
    mapper["second"] = "other"
    mapper["second"] = "old"
    assert mapper.get_previous_ids("second") == {"other"}

    del mapper["second"]
    assert mapper.get_previous_ids("second") == {"other"}


def test_key_id_mapper_rebuilds_previous_ids_after_bulk_changes() -> None:
    """Include both sets of previous IDs after an update and remove them on reset."""
    mapper = KeyIdMapper()
    mapper["key"] = "first"
    mapper["key"] = "second"
    incoming = KeyIdMapper()
    incoming["key"] = "third"
    incoming["key"] = "fourth"

    mapper.update(incoming)
    assert mapper.get_previous_ids("key") == {"first", "second", "third"}

    mapper.set_key_id_mapping({"key": "fifth"})
    assert not mapper.get_previous_ids("key")

    mapper["key"] = "sixth"
    mapper.clear()
    assert not mapper.get_previous_ids("key")


# region Multiple callbacks


def test_per_key_callbacks_only_fire_for_changed_keys() -> None:
    """Test that per-key callbacks only fire for changed keys."""
    calls: list[str] = []

    def cb_a() -> None:
        calls.append("a")

    def cb_b() -> None:
        calls.append("b")

    wid = "w-json"
    meta = WidgetMetadata(
        id=wid,
        deserializer=lambda v: v,
        serializer=lambda v: v,
        value_type="json_value",
        callbacks={"a": cb_a, "b": cb_b},
    )

    # Old state: {value: {a:1, b:2}}
    ss = _session_with(meta, old_state={wid: {"value": {"a": 1, "b": 2}}})
    # New state: {value: {a:1, b:3}}
    ss._new_widget_state.set_from_value(wid, {"value": {"a": 1, "b": 3}})

    ss._call_callbacks(_changed_ids(ss))
    assert calls == ["b"]


@pytest.mark.parametrize(
    ("old_value", "new_value", "expected_calls"),
    [
        pytest.param(None, {"value": {"a": 1}}, ["a"], id="no_previous_value"),
        pytest.param({"a": 1, "b": 2}, "not-a-mapping", ["a", "b"], id="non_dict_new"),
    ],
)
def test_json_change_callbacks_treat_non_dict_values_as_empty(
    old_value: Any, new_value: Any, expected_calls: list[str]
) -> None:
    """A non-dict JSON value counts as empty, so every key on the other side fires."""
    calls: list[str] = []
    wid = "w-json"
    ss = _session_with(
        WidgetMetadata(
            id=wid,
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="json_value",
            callbacks={
                "a": lambda: calls.append("a"),
                "b": lambda: calls.append("b"),
                "c": lambda: calls.append("c"),
            },
        ),
        old_state={wid: old_value},
    )
    ss._new_widget_state.set_from_value(wid, new_value)

    ss._call_callbacks(_changed_ids(ss))

    assert sorted(calls) == expected_calls


def test_json_trigger_aggregator_routes_to_named_callback() -> None:
    """Test that JSON trigger values are routed to the correct named callback.

    This test verifies that for widgets using `json_trigger_value`, the
    `event` field in the JSON payload is used to look up and execute the
    corresponding callback from the `callbacks` dictionary.
    """
    called: list[str] = []

    def cb_click() -> None:
        called.append("click")

    def cb_submit() -> None:
        called.append("submit")

    wid = "w-trig"
    meta = WidgetMetadata(
        id=wid,
        # Convert JSON string from proto into a dict
        deserializer=lambda s: json.loads(s) if s else None,
        serializer=lambda v: v,
        value_type="json_trigger_value",
        callbacks={"click": cb_click, "submit": cb_submit},
    )
    ss = _session_with(meta)

    # Emulate serialized proto received from frontend
    ws = WidgetStateProto(id=wid)
    ws.json_trigger_value = json.dumps({"event": "submit"})
    ss._new_widget_state.set_widget_from_proto(ws)

    ss._call_callbacks(_changed_ids(ss))
    assert called == ["submit"]


def test_json_trigger_aggregator_dispatches_each_event_in_a_list() -> None:
    """A list payload runs each named callback in order and skips other entries."""
    called: list[str] = []
    wid = "w-trig"
    ss = _session_with(
        WidgetMetadata(
            id=wid,
            deserializer=lambda s: json.loads(s) if s else None,
            serializer=lambda v: v,
            value_type="json_trigger_value",
            callbacks={
                "click": lambda: called.append("click"),
                "submit": lambda: called.append("submit"),
            },
        )
    )
    ws = WidgetStateProto(id=wid)
    ws.json_trigger_value = json.dumps(
        [{"event": "submit"}, "not-an-event", {"event": "unknown"}, {"event": "click"}]
    )
    ss._new_widget_state.set_widget_from_proto(ws)

    ss._call_callbacks(_changed_ids(ss))

    assert called == ["submit", "click"]


def test_json_trigger_ignores_payload_whose_deserializer_raises_key_error() -> None:
    """A trigger payload that fails to deserialize with KeyError runs no callback.

    The boundary check refuses the payload as unreadable, so it never reaches
    callback dispatch.
    """
    called: list[str] = []

    def failing_deserializer(value: str | None) -> Any:
        if value is None:
            return None
        raise KeyError("event")

    wid = "w-trig"
    ss = _session_with(
        WidgetMetadata(
            id=wid,
            deserializer=failing_deserializer,
            serializer=lambda v: v,
            value_type="json_trigger_value",
            callbacks={"submit": lambda: called.append("submit")},
        )
    )
    ws = WidgetStateProto(id=wid)
    ws.json_trigger_value = json.dumps({"event": "submit"})

    ss.on_script_will_rerun(_message(ws))

    assert called == []
    assert wid not in ss._new_widget_state.states


def test_trigger_dispatch_ignores_widget_without_state() -> None:
    """Trigger dispatch runs no callback for a widget that has no stored state."""
    called: list[str] = []
    ss = SessionState()
    metadata = WidgetMetadata(
        id="w-trig",
        deserializer=lambda s: json.loads(s) if s else None,
        serializer=lambda v: v,
        value_type="json_trigger_value",
        callbacks={"submit": lambda: called.append("submit")},
    )

    # _call_callbacks only dispatches widgets that have state, so this guards
    # against inconsistent internal state.
    ss._dispatch_trigger_callbacks(_CallbackRerunVotes(), "w-trig", metadata, (), {})

    assert called == []


def _dummy_serializer(x):
    return x


def _dummy_deserializer(x):
    return x


def test_json_trigger_value_gets_reset():
    """Ensure json_trigger_value fields are cleared to None after _reset_triggers."""
    ss = SessionState()

    widget_id = "comp__event"

    meta = WidgetMetadata(
        id=widget_id,
        deserializer=_dummy_deserializer,
        serializer=_dummy_serializer,
        value_type="json_trigger_value",
        callbacks=None,
        callback_args=None,
        callback_kwargs=None,
        fragment_id=None,
    )

    # Register metadata and set initial trigger payload
    ss._set_widget_metadata(meta)
    payload = {"clicked": True}
    ss._new_widget_state[widget_id] = Value(json.dumps(payload))
    ss._old_state[widget_id] = payload

    # Act
    ss._reset_triggers()

    # Assert: value should now be None in both new and old state mappings
    # `_reset_triggers()` sets the new state to `Value(None)`
    new_value = ss._new_widget_state.states[widget_id]
    assert isinstance(new_value, Value)
    assert new_value.value is None
    assert ss._old_state[widget_id] is None


def test_reset_triggers_resets_a_button_read_from_another_field() -> None:
    """A button stays a trigger after reading a value sent in another field."""
    ss = SessionState()
    ss._set_widget_metadata(
        WidgetMetadata(
            id="button",
            deserializer=lambda value: value,
            serializer=lambda value: value,
            value_type="trigger_value",
        )
    )
    ss._new_widget_state.set_widget_from_proto(
        WidgetStateProto(id="button", string_value="x")
    )
    assert ss._new_widget_state["button"] == "x"

    ss._reset_triggers()

    assert ss._new_widget_state["button"] is False
    assert ss._get_widget_metadata("button").value_type == "trigger_value"


# endregion Multiple callbacks


def test_filtered_state_excludes_trigger_widgets() -> None:
    """Test that filtered_state excludes trigger widgets from session state.

    Trigger widgets should not appear when users access st.session_state,
    even though they exist internally for handling events.
    """

    session_state = SessionState()

    # Create some regular session state entries
    session_state["regular_key"] = "regular_value"
    session_state["user_counter"] = 42

    # Simulate trigger widgets being registered (this would normally happen
    # through the bidi_component registration process)
    component_id = "my_component_123"
    click_trigger_id = _make_trigger_id(component_id, "click")
    change_trigger_id = _make_trigger_id(component_id, "change")

    # Add trigger widgets to internal widget state
    session_state._new_widget_state.states[click_trigger_id] = Value(True)
    session_state._new_widget_state.states[change_trigger_id] = Value(None)

    # Add metadata for the trigger widgets
    click_metadata = WidgetMetadata(
        id=click_trigger_id,
        deserializer=lambda x: x or False,
        serializer=lambda x: x,
        value_type="json_trigger_value",
    )
    change_metadata = WidgetMetadata(
        id=change_trigger_id,
        deserializer=lambda x: x,
        serializer=lambda x: x,
        value_type="json_trigger_value",
    )

    session_state._new_widget_state.widget_metadata[click_trigger_id] = click_metadata
    session_state._new_widget_state.widget_metadata[change_trigger_id] = change_metadata

    # Get filtered state (what users see via st.session_state)
    filtered = session_state.filtered_state

    # Regular keys should be present
    assert "regular_key" in filtered
    assert "user_counter" in filtered
    assert filtered["regular_key"] == "regular_value"
    assert filtered["user_counter"] == 42

    # Trigger widgets should be filtered out
    assert click_trigger_id not in filtered
    assert change_trigger_id not in filtered

    # Verify the trigger widgets still exist internally
    assert click_trigger_id in session_state._new_widget_state.states
    assert change_trigger_id in session_state._new_widget_state.states


def test_filtered_state_includes_keyed_widgets() -> None:
    """Test that filtered_state includes regular keyed widgets.

    Regular widgets with user keys should still appear in session state,
    even after adding trigger widget filtering.
    """
    session_state = SessionState()

    # Create a regular widget with a user key
    widget_id = "$$ID-my_button-my_key"
    user_key = "my_key"

    # Set up key mapping
    session_state._key_id_mapper[user_key] = widget_id

    # Add widget state
    session_state._new_widget_state.states[widget_id] = Value(False)

    # Add metadata
    metadata = WidgetMetadata(
        id=widget_id,
        deserializer=lambda x: x or False,
        serializer=lambda x: x,
        value_type="bool_value",
    )
    session_state._new_widget_state.widget_metadata[widget_id] = metadata

    # Get filtered state
    filtered = session_state.filtered_state

    # The widget should appear under its user key
    assert user_key in filtered
    assert filtered[user_key] is False


def test_filtered_state_excludes_internal_keyed_widgets() -> None:
    """Test that filtered_state excludes keyed widgets that are internal.

    If a trigger widget somehow had a user key, it should still be
    filtered out because it has the internal key prefix.
    """
    session_state = SessionState()

    # Create a trigger widget that hypothetically has a user key
    component_id = "my_component_123"
    trigger_id = _make_trigger_id(component_id, "click")
    user_key = "trigger_key"  # This shouldn't happen in practice

    # Set up key mapping
    session_state._key_id_mapper[user_key] = trigger_id

    # Add widget state
    session_state._new_widget_state.states[trigger_id] = Value(True)

    # Add metadata
    metadata = WidgetMetadata(
        id=trigger_id,
        deserializer=lambda x: x or False,
        serializer=lambda x: x,
        value_type="json_trigger_value",
    )
    session_state._new_widget_state.widget_metadata[trigger_id] = metadata

    # Get filtered state
    filtered = session_state.filtered_state

    # The trigger widget should be filtered out even if it has a user key
    assert user_key not in filtered
    assert trigger_id not in filtered


def test_get_filtered_value_distinguishes_empty_and_hidden_values() -> None:
    """Return stored None for visible keys and the sentinel for other keys."""
    state = SessionState()
    state["empty"] = None
    state[TESTING_KEY] = True
    raw_id_key = f"{GENERATED_ELEMENT_ID_PREFIX}-raw"
    state[raw_id_key] = True
    unkeyed_id = f"{GENERATED_ELEMENT_ID_PREFIX}-widget-None"
    state._new_widget_state[unkeyed_id] = Value(None)
    state._key_id_mapper["None"] = unkeyed_id

    assert state.get_filtered_value("empty") is None
    assert state.get_filtered_value("missing") is MISSING_SESSION_STATE_VALUE
    assert state.get_filtered_value(TESTING_KEY) is MISSING_SESSION_STATE_VALUE
    assert state.get_filtered_value(raw_id_key) is MISSING_SESSION_STATE_VALUE
    assert state.get_filtered_value("None") is MISSING_SESSION_STATE_VALUE


@pytest.mark.parametrize("current_value_exists", [False, True])
@pytest.mark.parametrize("previous_value_is_new", [False, True])
def test_get_filtered_value_matches_snapshot_for_remapped_key(
    current_value_exists: bool,
    previous_value_is_new: bool,
) -> None:
    """Read the same value as the snapshot when a previous ID still has state."""
    state = SessionState()
    old_id = f"{GENERATED_ELEMENT_ID_PREFIX}-old-entry"
    current_id = f"{GENERATED_ELEMENT_ID_PREFIX}-current-entry"
    state._key_id_mapper["entry"] = old_id
    if previous_value_is_new:
        state._new_widget_state[old_id] = Value("old")
    else:
        state._old_state[old_id] = "old"
    state._key_id_mapper["entry"] = current_id
    if current_value_exists:
        state._new_widget_state[current_id] = Value("current")

    assert state.get_filtered_value("entry") == state.filtered_state["entry"]


def test_get_filtered_value_uses_presenter_when_previous_id_has_no_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Read the current value without taking a snapshot after old state is gone."""
    state = SessionState()
    old_id = f"{GENERATED_ELEMENT_ID_PREFIX}-old-entry"
    current_id = f"{GENERATED_ELEMENT_ID_PREFIX}-current-entry"
    state._key_id_mapper["entry"] = old_id
    state._key_id_mapper["entry"] = current_id
    state._new_widget_state[current_id] = Value("current")
    state._set_widget_metadata(
        WidgetMetadata(
            id=current_id,
            deserializer=identity,
            serializer=identity,
            value_type="string_value",
            presenter=lambda value, _state: value.upper(),
        )
    )

    def unexpected_snapshot(_state: SessionState) -> dict[str, Any]:
        pytest.fail("A previous ID without state must not cause a snapshot")

    monkeypatch.setattr(SessionState, "filtered_state", property(unexpected_snapshot))

    assert state.get_filtered_value("entry") == "CURRENT"
    assert state.get_filtered_value(current_id) is MISSING_SESSION_STATE_VALUE


def test_get_filtered_value_bounds_previous_id_checks() -> None:
    """Take a snapshot when there are more older IDs than stored entries."""
    state = SessionState()
    state._key_id_mapper["entry"] = f"{GENERATED_ELEMENT_ID_PREFIX}-first-entry"
    state._key_id_mapper["entry"] = f"{GENERATED_ELEMENT_ID_PREFIX}-second-entry"
    current_id = f"{GENERATED_ELEMENT_ID_PREFIX}-current-entry"
    state._key_id_mapper["entry"] = current_id
    state._new_widget_state[current_id] = Value("current")

    with patch.object(
        SessionState,
        "filtered_state",
        new_callable=PropertyMock,
        return_value=state.filtered_state,
    ) as snapshot:
        assert state.get_filtered_value("entry") == "current"
    snapshot.assert_called_once()


def test_date_input_preserves_previous_range_after_key_deletion() -> None:
    """Restore a range when its older widget ID still has state on rerun."""

    def app() -> None:
        from datetime import date

        import streamlit as st

        if not st.toggle("Change format"):
            st.date_input("Dates", (date(2025, 1, 1), date(2025, 1, 2)), key="dates")
        elif not st.session_state.get("new_format"):
            st.date_input("Dates", date(2025, 2, 1), format="DD/MM/YYYY", key="dates")
            del st.session_state["dates"]
            st.session_state.new_format = True
            st.rerun()
        else:
            st.date_input("Dates", format="DD/MM/YYYY", key="dates")

    at = AppTest.from_function(app).run()
    at.toggle[0].set_value(True).run()

    assert not at.exception
    widget = at.date_input[0]
    assert widget.proto.is_range
    assert widget.value == (date(2025, 1, 1), date(2025, 1, 2))


def test_get_filtered_value_hides_id_retargeted_to_another_key() -> None:
    """Show a retargeted widget ID only under the key in its reverse mapping."""
    state = SessionState()
    widget_id = f"{GENERATED_ELEMENT_ID_PREFIX}-widget-entry"
    state._key_id_mapper["entry"] = widget_id
    state._key_id_mapper["other"] = widget_id
    state._old_state[widget_id] = "old"

    assert state.get_filtered_value("entry") is MISSING_SESSION_STATE_VALUE
    assert state.get_filtered_value("other") == "old"


def test_widget_defaults_do_not_scan_session_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Read widget defaults and shapes without building the full state snapshot."""
    scans = 0
    snapshot = SessionState.__dict__["filtered_state"]

    def count_snapshot(state: SessionState) -> dict[str, Any]:
        nonlocal scans
        scans += 1
        return snapshot.__get__(state)

    monkeypatch.setattr(SessionState, "filtered_state", property(count_snapshot))

    def app() -> None:
        from datetime import date

        import streamlit as st

        for key in ("text", "area", "number", "radio", "select", "time", "datetime"):
            st.session_state.setdefault(key, None)
        date_range = (date(2025, 1, 1), date(2025, 1, 2))
        st.session_state.setdefault("date", date_range)
        st.session_state.setdefault("slider", (1, 2))

        assert st.text_input("Text", key="text") is None
        assert st.text_area("Text area", key="area") is None
        assert st.number_input("Number", key="number") is None
        assert st.radio("Radio", ["A", "B"], key="radio") is None
        assert st.selectbox("Select", ["A", "B"], key="select") is None
        assert st.time_input("Time", key="time") is None
        assert st.datetime_input("Date and time", key="datetime") is None
        assert st.date_input("Date", key="date") == date_range
        assert st.slider("Slider", key="slider") == (1, 2)
        assert st.text_input("No key", value="default") == "default"

    at = AppTest.from_function(app).run()
    assert not at.exception
    at.run()
    assert not at.exception
    assert scans == 0


def test_session_state_iteration_excludes_trigger_widgets() -> None:
    """Test that iterating over session state excludes trigger widgets.

    When users iterate over st.session_state, trigger widgets should
    not appear in the iteration.
    """
    session_state = SessionState()

    # Add regular session state
    session_state["regular_key"] = "value"

    # Add trigger widget
    component_id = "my_component_123"
    trigger_id = _make_trigger_id(component_id, "click")
    session_state._new_widget_state.states[trigger_id] = Value(True)

    # Add metadata for trigger widget
    metadata = WidgetMetadata(
        id=trigger_id,
        deserializer=lambda x: x or False,
        serializer=lambda x: x,
        value_type="json_trigger_value",
    )
    session_state._new_widget_state.widget_metadata[trigger_id] = metadata

    # Get all keys that would be visible to users
    visible_keys = list(session_state.filtered_state.keys())

    # Only regular keys should be visible
    assert "regular_key" in visible_keys
    assert trigger_id not in visible_keys
    assert (
        len([k for k in visible_keys if k.startswith("$$STREAMLIT_INTERNAL_KEY")]) == 0
    )


# Query Parameter Binding Tests
@dataclass
class MockScriptRunCtx:
    """Mock script run context for testing."""

    fragment_ids_this_run: list[str] | None = None
    page_script_hash: str = "page_1_hash"
    is_history_navigation: bool = False
    # No script requests, so a callback's rerun request is not queued.
    script_requests: None = None
    fragment_storage: MemoryFragmentStorage = field(
        default_factory=MemoryFragmentStorage
    )


class OmitQueryBoundWidgetStatesTest(DeltaGeneratorTestCase):
    """Bound widgets are dropped from incoming proto state so the URL can restore them."""

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()

    def test_omit_query_bound_widget_states(self) -> None:
        """Drop bound widget proto states and keep unbound ones."""
        widget_states = WidgetStatesProto()
        bound = widget_states.widgets.add()
        bound.id = "bound_widget"
        unbound = widget_states.widgets.add()
        unbound.id = "plain_widget"

        self.session_state._query_param_bound_widget_ids.add("bound_widget")

        filtered = self.session_state._omit_query_bound_widget_states(widget_states)

        assert [widget.id for widget in filtered.widgets] == ["plain_widget"]

    def test_omit_query_bound_widget_states_without_bindings_keeps_input(
        self,
    ) -> None:
        """Without bound widgets, the incoming proto state is returned unchanged."""
        widget_states = WidgetStatesProto()
        widget_states.widgets.add().id = "plain_widget"

        filtered = self.session_state._omit_query_bound_widget_states(widget_states)

        assert filtered is widget_states

    def test_on_script_will_rerun_omits_bound_widgets_on_history_navigation(
        self,
    ) -> None:
        """History navigation drops bound widget proto state and keeps unbound values."""
        widget_states = WidgetStatesProto()
        bound = widget_states.widgets.add()
        bound.id = "bound_widget"
        bound.string_value = "stale"
        unbound = widget_states.widgets.add()
        unbound.id = "plain_widget"
        unbound.string_value = "keep"

        bound_callback = MagicMock()
        self.session_state._query_param_bound_widget_ids.add("bound_widget")
        self.session_state._set_widget_metadata(
            WidgetMetadata(
                id="bound_widget",
                deserializer=lambda v: v,
                serializer=lambda v: v,
                value_type="string_value",
                callback=bound_callback,
            )
        )
        self.session_state._set_widget_metadata(
            WidgetMetadata(
                id="plain_widget",
                deserializer=lambda v: v,
                serializer=lambda v: v,
                value_type="string_value",
            )
        )
        self.session_state._old_state["bound_widget"] = "previous"
        self.session_state._old_state["plain_widget"] = "previous"
        _render(self.session_state, "bound_widget", "plain_widget")

        self.session_state.on_script_will_rerun(
            widget_states, is_history_navigation=True
        )

        assert "bound_widget" not in self.session_state._new_widget_state
        assert self.session_state._new_widget_state["plain_widget"] == "keep"
        bound_callback.assert_not_called()


class HandleQueryParamBindingTest(DeltaGeneratorTestCase):
    """Tests for _handle_query_param_binding method."""

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()
        self.query_params = self.session_state.query_params
        ThreadState.update(active_script_hash="main_hash")

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_url_seeds_widget_on_initial_load(self, mock_ctx: MagicMock) -> None:
        """Test that URL value seeds widget state on initial load."""
        self.query_params.set_initial_query_params("my_widget=url_value")

        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is True
        assert self.query_params.is_bound("my_widget")
        assert (
            self.session_state._new_widget_state["$$ID-hash-my_widget"] == "url_value"
        )
        assert self.session_state._new_session_state["my_widget"] == "url_value"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_no_url_param_returns_false(self, mock_ctx: MagicMock) -> None:
        """Test that missing URL param returns False (no seeding)."""
        self.query_params.set_initial_query_params("")

        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is False
        assert self.query_params.is_bound("my_widget")

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_frontend_value_takes_priority(self, mock_ctx: MagicMock) -> None:
        """Test that user interaction (frontend value) wins over URL."""
        self.query_params.set_initial_query_params("my_widget=url_value")

        self.session_state._new_widget_state.set_from_value(
            "$$ID-hash-my_widget", "user_value"
        )

        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is False
        assert (
            self.session_state._new_widget_state["$$ID-hash-my_widget"] == "user_value"
        )

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(is_history_navigation=True),
    )
    def test_url_seeds_widget_on_history_navigation(self, mock_ctx: MagicMock) -> None:
        """Browser history navigation restores bound widgets from the URL."""
        self.session_state._old_state["$$ID-hash-my_widget"] = "stale_value"
        self.session_state._query_param_bound_widget_ids.add("$$ID-hash-my_widget")
        self.query_params.set_initial_query_params("my_widget=url_value")

        self.session_state._new_widget_state.set_from_value(
            "$$ID-hash-my_widget", "stale_value"
        )

        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is True
        assert (
            self.session_state._new_widget_state["$$ID-hash-my_widget"] == "url_value"
        )

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(is_history_navigation=True),
    )
    def test_history_navigation_restores_default_when_param_missing(
        self, mock_ctx: MagicMock
    ) -> None:
        """Browser back to a URL without the param restores the widget default."""
        self.session_state._old_state["$$ID-hash-my_widget"] = "stale_value"
        self.session_state._query_param_bound_widget_ids.add("$$ID-hash-my_widget")
        self.query_params.set_initial_query_params("")

        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is True
        assert self.session_state._new_widget_state["$$ID-hash-my_widget"] == "default"
        assert self.session_state._new_session_state["my_widget"] == "default"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(is_history_navigation=True),
    )
    def test_history_navigation_restores_default_when_param_equals_default(
        self, mock_ctx: MagicMock
    ) -> None:
        """Browser back restores the default when the URL param equals the default."""
        self.session_state._old_state["$$ID-hash-my_widget"] = "stale_value"
        self.session_state._query_param_bound_widget_ids.add("$$ID-hash-my_widget")
        self.query_params.set_initial_query_params("my_widget=default")

        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is True
        assert self.session_state._new_widget_state["$$ID-hash-my_widget"] == "default"
        assert self.session_state._new_session_state["my_widget"] == "default"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(is_history_navigation=True),
    )
    def test_history_navigation_url_wins_over_code_set_session_state(
        self, mock_ctx: MagicMock
    ) -> None:
        """Browser history navigation prefers the URL over code-assigned values."""
        self.session_state._old_state["$$ID-hash-my_widget"] = "old_value"
        self.session_state._new_session_state["my_widget"] = "code_value"
        self.session_state._query_param_bound_widget_ids.add("$$ID-hash-my_widget")
        self.query_params.set_initial_query_params("my_widget=url_value")

        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is True
        assert (
            self.session_state._new_widget_state["$$ID-hash-my_widget"] == "url_value"
        )
        assert self.session_state._new_session_state["my_widget"] == "url_value"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(is_history_navigation=True),
    )
    def test_history_navigation_missing_param_wins_over_code_set_session_state(
        self, mock_ctx: MagicMock
    ) -> None:
        """Missing URL param on history navigation restores the default over code."""
        self.session_state._old_state["$$ID-hash-my_widget"] = "old_value"
        self.session_state._new_session_state["my_widget"] = "code_value"
        self.session_state._query_param_bound_widget_ids.add("$$ID-hash-my_widget")
        self.query_params.set_initial_query_params("")

        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is True
        assert self.session_state._new_widget_state["$$ID-hash-my_widget"] == "default"
        assert self.session_state._new_session_state["my_widget"] == "default"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(is_history_navigation=True),
    )
    def test_history_navigation_discards_preserved_widget_state(
        self, mock_ctx: MagicMock
    ) -> None:
        """History navigation drops preserved widget state before URL seeding."""
        self.session_state._query_param_bound_widget_ids.add("$$ID-hash-my_widget")
        self.session_state._new_widget_state.set_from_value(
            "$$ID-hash-my_widget", "preserved_value"
        )
        self.query_params.set_initial_query_params("my_widget=url_value")

        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is True
        assert (
            self.session_state._new_widget_state["$$ID-hash-my_widget"] == "url_value"
        )

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(is_history_navigation=True),
    )
    def test_history_navigation_restores_default_for_invalid_option(
        self, mock_ctx: MagicMock
    ) -> None:
        """Invalid URL options restore the default on history navigation."""
        self.session_state._old_state["$$ID-hash-my_widget"] = "stale_value"
        self.session_state._query_param_bound_widget_ids.add("$$ID-hash-my_widget")
        self.query_params.set_initial_query_params("my_widget=invalid")

        metadata = _create_test_widget_metadata(
            "$$ID-hash-my_widget",
            formatted_options=["alpha", "beta"],
        )

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is True
        assert self.session_state._new_widget_state["$$ID-hash-my_widget"] == "default"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_session_state_wins_on_rerun(self, mock_ctx: MagicMock) -> None:
        """Test that session_state value wins on subsequent reruns."""
        self.query_params.set_initial_query_params("my_widget=url_value")

        self.session_state._old_state["$$ID-hash-my_widget"] = "old_value"
        self.session_state._new_session_state["my_widget"] = "code_value"

        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is False
        assert self.session_state._new_session_state["my_widget"] == "code_value"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_url_wins_on_initial_load_even_with_session_state(
        self, mock_ctx: MagicMock
    ) -> None:
        """Test that URL wins on initial load even if session_state was set."""
        self.query_params.set_initial_query_params("my_widget=url_value")

        self.session_state._new_session_state["my_widget"] = "developer_default"

        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        seeded = self.session_state._handle_query_param_binding(
            metadata, "my_widget", "$$ID-hash-my_widget"
        )

        assert seeded is True
        assert self.session_state._new_session_state["my_widget"] == "url_value"


class RegisterWidgetQueryParamProgrammaticSyncTest(DeltaGeneratorTestCase):
    """Programmatic session_state updates sync bound widgets to the URL."""

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()
        self.query_params = self.session_state.query_params

    def _page_info_msg_count(self) -> int:
        return sum(
            1 for m in self.forward_msg_queue._queue if m.HasField("page_info_changed")
        )

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_programmatic_set_syncs_query_params_and_forward_msg(
        self, mock_ctx: MagicMock
    ) -> None:
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_test_widget_metadata(widget_id)
        self.query_params.set_initial_query_params("")

        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._compact_state()
        self.session_state._new_session_state["my_widget"] = "arbitrary value"
        self.clear_queue()

        self.session_state.register_widget(metadata, user_key="my_widget")

        assert self.query_params.get("my_widget") == "arbitrary value"
        assert self._page_info_msg_count() == 1
        msg = self.get_message_from_queue(-1)
        assert "my_widget=arbitrary+value" in msg.page_info_changed.query_string

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_programmatic_reset_to_default_sends_forward_msg(
        self, mock_ctx: MagicMock
    ) -> None:
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_test_widget_metadata(widget_id)
        self.query_params.set_initial_query_params("")

        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._compact_state()
        self.query_params.set_with_no_forward_msg("my_widget", "stale")
        self.session_state._new_session_state["my_widget"] = "default"
        self.clear_queue()

        self.session_state.register_widget(metadata, user_key="my_widget")

        assert "my_widget" not in self.query_params._query_params
        assert self._page_info_msg_count() == 1

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_programmatic_set_skips_forward_msg_when_url_already_matches(
        self, mock_ctx: MagicMock
    ) -> None:
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_test_widget_metadata(widget_id)
        self.query_params.set_initial_query_params("")

        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._compact_state()
        self.query_params.set_with_no_forward_msg("my_widget", "same")
        self.session_state._new_session_state["my_widget"] = "same"
        self.clear_queue()

        self.session_state.register_widget(metadata, user_key="my_widget")

        assert self._page_info_msg_count() == 0

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_ui_driven_value_does_not_trigger_programmatic_url_sync(
        self, mock_ctx: MagicMock
    ) -> None:
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_test_widget_metadata(widget_id)
        self.query_params.set_initial_query_params("")

        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._compact_state()
        self.session_state._new_widget_state.set_from_value(widget_id, "from_ui")
        self.clear_queue()

        self.session_state.register_widget(metadata, user_key="my_widget")

        assert self._page_info_msg_count() == 0

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_programmatic_float_scalar_matches_url_string_form(
        self, mock_ctx: MagicMock
    ) -> None:
        widget_id = "$$ID-hash-num"
        metadata = _create_test_widget_metadata(
            widget_id,
            value_type="double_value",
            deserializer=lambda x: float(x) if x is not None else 0.0,
            serializer=lambda x: float(x),
        )
        self.query_params.set_initial_query_params("")

        self.session_state.register_widget(metadata, user_key="num")
        self.session_state._compact_state()
        # Scalar double_value uses str() in set_corrected_value, not whole-number collapse.
        self.query_params.set_with_no_forward_msg("num", "5.0")
        self.session_state._new_session_state["num"] = 5.0
        self.clear_queue()

        self.session_state.register_widget(metadata, user_key="num")

        assert self._page_info_msg_count() == 0

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_programmatic_bool_coercion_matches_url(self, mock_ctx: MagicMock) -> None:
        widget_id = "$$ID-hash-bool"
        metadata = _create_test_widget_metadata(
            widget_id,
            value_type="bool_value",
            deserializer=lambda x: x if x is not None else False,
            serializer=lambda x: bool(x),
        )
        self.query_params.set_initial_query_params("")

        self.session_state.register_widget(metadata, user_key="flag")
        self.session_state._compact_state()
        self.query_params.set_with_no_forward_msg("flag", "true")
        self.session_state._new_session_state["flag"] = True
        self.clear_queue()

        self.session_state.register_widget(metadata, user_key="flag")

        assert self._page_info_msg_count() == 0

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_programmatic_string_array_coercion_matches_url(
        self, mock_ctx: MagicMock
    ) -> None:
        widget_id = "$$ID-hash-arr"
        metadata = _create_test_widget_metadata(
            widget_id,
            value_type="string_array_value",
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: list(x),
        )
        self.query_params.set_initial_query_params("")

        self.session_state.register_widget(metadata, user_key="arr")
        self.session_state._compact_state()
        self.query_params.set_with_no_forward_msg("arr", ["a", "b"])
        self.session_state._new_session_state["arr"] = ["a", "b"]
        self.clear_queue()

        self.session_state.register_widget(metadata, user_key="arr")

        assert self._page_info_msg_count() == 0

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_initial_load_preseeding_does_not_sync_url(
        self, mock_ctx: MagicMock
    ) -> None:
        """Session state pre-seeded before first register must not push to URL.

        The widget_id is absent from _old_state (never compacted), so
        the programmatic-sync branch must not fire on first render.
        """
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_test_widget_metadata(widget_id)
        self.query_params.set_initial_query_params("")

        self.session_state._new_session_state["my_widget"] = "preseed_value"
        self.session_state.register_widget(metadata, user_key="my_widget")

        assert "my_widget" not in self.query_params._query_params
        assert self._page_info_msg_count() == 0

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_url_seeded_initial_load_does_not_trigger_programmatic_sync(
        self, mock_ctx: MagicMock
    ) -> None:
        """URL-seeded initial load must not emit a redundant page_info_changed.

        _seed_widget_from_url writes the URL value into _new_session_state,
        so the not url_value_seeded guard in Branch 1b is the only protection.
        """
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_test_widget_metadata(widget_id)
        self.query_params.set_initial_query_params("my_widget=url_value")
        self.clear_queue()

        with patch.object(self.query_params, "set_corrected_value") as mock_set:
            self.session_state.register_widget(metadata, user_key="my_widget")
            mock_set.assert_not_called()

        assert self._page_info_msg_count() == 0


class RegisterWidgetUnbindTest(DeltaGeneratorTestCase):
    """Tests for register_widget cleaning up stale bindings when bind is removed."""

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()
        self.query_params = self.session_state.query_params

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_register_widget_unbinds_when_bind_removed(
        self, mock_ctx: MagicMock
    ) -> None:
        """Test that re-registering a widget without bind clears the stale binding."""
        widget_id = "$$ID-hash-my_widget"

        # Simulate first run with bind="query-params"
        bound_metadata = _create_test_widget_metadata(widget_id)
        self.session_state.register_widget(bound_metadata, user_key="my_widget")

        self.query_params.set_with_no_forward_msg("my_widget", "42")
        assert self.query_params.is_bound("my_widget")

        # Simulate second run with bind=None (developer removed bind)
        unbound_metadata = WidgetMetadata(
            id=widget_id,
            deserializer=lambda x: x if x is not None else "default",
            serializer=lambda x: x,
            value_type="string_value",
            bind=None,
        )
        self.session_state.register_widget(unbound_metadata, user_key="my_widget")

        assert not self.query_params.is_bound("my_widget")
        assert "my_widget" not in self.query_params._query_params

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_register_widget_without_bind_is_noop_when_never_bound(
        self, mock_ctx: MagicMock
    ) -> None:
        """Test that registering a widget that was never bound does nothing extra."""
        widget_id = "$$ID-hash-plain"
        metadata = WidgetMetadata(
            id=widget_id,
            deserializer=lambda x: x if x is not None else "default",
            serializer=lambda x: x,
            value_type="string_value",
            bind=None,
        )

        self.session_state.register_widget(metadata, user_key="plain")

        assert not self.query_params.is_bound("plain")
        assert len(self.query_params._bindings_by_widget) == 0


class RemoveStaleWidgetsPreservationTest(DeltaGeneratorTestCase):
    """Tests for preserving bound values during stale-widget cleanup."""

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()
        self.query_params = self.session_state.query_params

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_preserves_bound_widget_value_when_metadata_and_binding_are_gone(
        self, mock_ctx: MagicMock
    ) -> None:
        """Preserve stale bound keyed values in realistic MPA cleanup order."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_test_widget_metadata(widget_id)

        # Run 1 on source page: bind and set a non-default value.
        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._new_widget_state.set_from_value(widget_id, "custom_value")

        # Compaction stores under widget_id in _old_state and clears _new_widget_state.
        self.session_state._compact_state()
        assert widget_id in self.session_state._old_state
        assert "my_widget" not in self.session_state._old_state
        # On page transitions, current-run metadata may not contain stale widgets.
        self.session_state._new_widget_state.widget_metadata.clear()
        assert widget_id not in self.session_state._new_widget_state.widget_metadata

        # MPA filtering unbinds stale page widgets before stale cleanup runs.
        self.query_params.unbind_widget(widget_id)
        assert self.query_params.get_binding_for_widget(widget_id) is None

        # Cleanup should still preserve value under user key.
        self.session_state._remove_stale_widgets(frozenset())
        assert widget_id not in self.session_state._old_state
        assert self.session_state._old_state["my_widget"] == "custom_value"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_does_not_preserve_unbound_widget_value(self, mock_ctx: MagicMock) -> None:
        """Unbound stale keyed widgets should not preserve user-key value."""
        widget_id = "$$ID-hash-my_widget"
        metadata = WidgetMetadata(
            id=widget_id,
            deserializer=lambda x: x if x is not None else "default",
            serializer=lambda x: x,
            value_type="string_value",
            bind=None,
        )

        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._new_widget_state.set_from_value(widget_id, "custom_value")
        self.session_state._compact_state()
        self.session_state._remove_stale_widgets(frozenset())

        assert widget_id not in self.session_state._old_state
        assert "my_widget" not in self.session_state._old_state

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_preserves_current_value_from_new_widget_state(
        self, mock_ctx: MagicMock
    ) -> None:
        """When _old_state has a stale value but _new_widget_state has the current
        value (from user interaction after compaction), preservation should capture
        the more recent _new_widget_state value, not the stale _old_state value."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_test_widget_metadata(widget_id)

        # Run 1: register with default.
        self.session_state.register_widget(metadata, user_key="my_widget")

        # Compact (stores default in _old_state).
        self.session_state._compact_state()
        assert self.session_state._old_state[widget_id] == "default"

        # User interaction updates _new_widget_state (simulates set_widgets_from_proto).
        self.session_state._new_widget_state.set_from_value(widget_id, "user_value")
        self.session_state._set_widget_metadata(metadata)

        # Stale cleanup (MPA page change) — _old_state has "default" but
        # _new_widget_state has "user_value". Preservation should capture
        # "user_value".
        self.session_state._remove_stale_widgets(frozenset())

        assert widget_id not in self.session_state._old_state
        assert self.session_state._old_state["my_widget"] == "user_value"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_prunes_unmapped_bound_widget_ids(self, mock_ctx: MagicMock) -> None:
        """Stale bound-intent IDs without a key mapping are pruned."""
        kept_widget_id = "$$ID-hash-kept"
        stale_widget_id = "$$ID-hash-stale"
        self.session_state._set_key_widget_mapping(kept_widget_id, "kept")
        self.session_state._query_param_bound_widget_ids.update(
            {kept_widget_id, stale_widget_id}
        )

        self.session_state._remove_stale_widgets(frozenset())

        assert self.session_state._query_param_bound_widget_ids == {kept_widget_id}


class PersistStatePreservationTest(DeltaGeneratorTestCase):
    """Tests for persist_state value preservation during stale-widget cleanup."""

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_persist_state_session_preserves_stale_keyed_value(
        self, mock_ctx: MagicMock
    ) -> None:
        """A persist_state="session" widget keeps its value when not rendered."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, "session")

        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._new_widget_state.set_from_value(widget_id, "custom_value")
        self.session_state._compact_state()
        self.session_state._remove_stale_widgets(frozenset())

        assert widget_id not in self.session_state._old_state
        assert self.session_state._old_state["my_widget"] == "custom_value"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_persist_state_page_preserves_value_on_same_page(
        self, mock_ctx: MagicMock
    ) -> None:
        """A persist_state="page" widget keeps its value while on the same page."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, "page")

        self.session_state.register_widget(metadata, user_key="my_widget")
        assert self.session_state._persist_tracker.page_of(widget_id) == "page_1_hash"
        self.session_state._new_widget_state.set_from_value(widget_id, "custom_value")
        self.session_state._compact_state()
        self.session_state._remove_stale_widgets(frozenset())

        assert self.session_state._old_state["my_widget"] == "custom_value"

    def test_persist_state_page_drops_value_on_page_switch(self) -> None:
        """A persist_state="page" widget loses its value on a different page."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, "page")

        # Page 1: register and set the value (recording page_1 as its home).
        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_1_hash"),
        ):
            self.session_state.register_widget(metadata, user_key="my_widget")
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            self.session_state._compact_state()

        # Page 2: cleanup now runs under a different page, so the value belonging
        # to page 1 must be dropped.
        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_2_hash"),
        ):
            self.session_state._remove_stale_widgets(frozenset())

        assert widget_id not in self.session_state._old_state
        assert "my_widget" not in self.session_state._old_state

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_persist_state_none_does_not_preserve(self, mock_ctx: MagicMock) -> None:
        """A widget without persist_state loses its value when not rendered."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, None)

        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._new_widget_state.set_from_value(widget_id, "custom_value")
        self.session_state._compact_state()
        self.session_state._remove_stale_widgets(frozenset())

        assert "my_widget" not in self.session_state._old_state

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_register_widget_tracks_persisted_ids(self, mock_ctx: MagicMock) -> None:
        """Registration records persisted ids and clears them when persistence stops."""
        widget_id = "$$ID-hash-my_widget"
        page_metadata = _create_persist_state_metadata(widget_id, "page")

        self.session_state.register_widget(page_metadata, user_key="my_widget")
        assert self.session_state._persist_tracker.scope_of(widget_id) == "page"
        assert self.session_state._persist_tracker.page_of(widget_id) is not None

        none_metadata = _create_persist_state_metadata(widget_id, None)
        self.session_state.register_widget(none_metadata, user_key="my_widget")
        assert self.session_state._persist_tracker.scope_of(widget_id) is None
        assert self.session_state._persist_tracker.page_of(widget_id) is None

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_prunes_unmapped_persisted_widget_ids(self, mock_ctx: MagicMock) -> None:
        """Persisted ids without a key mapping are pruned during cleanup."""
        kept_widget_id = "$$ID-hash-kept"
        stale_widget_id = "$$ID-hash-stale"
        self.session_state._set_key_widget_mapping(kept_widget_id, "kept")
        self.session_state._persist_tracker._scopes.update(
            {kept_widget_id: "session", stale_widget_id: "session"}
        )
        self.session_state._persist_tracker._widget_pages[stale_widget_id] = (
            "page_1_hash"
        )

        self.session_state._remove_stale_widgets(frozenset())

        assert self.session_state._persist_tracker._scopes == {
            kept_widget_id: "session"
        }
        assert self.session_state._persist_tracker.page_of(stale_widget_id) is None

    def test_persist_state_page_drops_carried_value_on_remount_other_page(
        self,
    ) -> None:
        """A "page" value preserved on one page is dropped when the widget
        remounts on a different page, and the frontend is told to reset."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, "page")

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_1_hash"),
        ):
            self.session_state.register_widget(metadata, user_key="my_widget")
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            self.session_state._compact_state()
            self.session_state._remove_stale_widgets(frozenset())

        assert self.session_state._persist_tracker.value_page_of("my_widget") == (
            "page_1_hash"
        )

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_2_hash"),
        ):
            result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "default"
        assert result.value_changed is True

    def test_persist_state_page_drops_value_when_other_page_skips_widget(
        self,
    ) -> None:
        """A "page" value is dropped after navigating to a page that does not
        render the widget, and stays dropped when the widget remounts back on
        its origin page even if the frontend resends the stale value."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, "page")

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_1_hash"),
        ):
            self.session_state.register_widget(metadata, user_key="my_widget")
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            self.session_state._compact_state()

        # Navigate to a page that does not render the widget.
        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_2_hash"),
        ):
            self.session_state._remove_stale_widgets(frozenset())

        assert self.session_state._persist_tracker.has_pending_reset(widget_id)
        assert "my_widget" not in self.session_state._old_state

        # Return to the origin page; the frontend resends the cached value for
        # the reused widget id, which must be discarded.
        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_1_hash"),
        ):
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "default"
        assert result.value_changed is True
        assert not self.session_state._persist_tracker.has_pending_reset(widget_id)

    def test_persist_state_page_dropped_after_hide_then_page_switch(self) -> None:
        """A "page" value preserved by hiding the widget on its origin page is
        dropped on a subsequent page switch.

        Without an eager drop the value would linger under the user key in
        _old_state and stay readable via st.session_state on the new page (the
        widget may never re-register there to trigger the registration-time
        reset), contradicting the "page"-scope guarantee.
        """
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, "page")

        # Page 1: render, set value, then hide (value preserved under user key).
        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_1_hash"),
        ):
            self.session_state.register_widget(metadata, user_key="my_widget")
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            self.session_state._compact_state()
            self.session_state._remove_stale_widgets(frozenset())

        # The same-page hide preserves the value.
        assert self.session_state._old_state["my_widget"] == "custom_value"

        # Page 2: navigate to a page that does not render the widget.
        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_2_hash"),
        ):
            self.session_state._remove_stale_widgets(frozenset())

        # The value is dropped on the page switch — not just at re-registration.
        assert "my_widget" not in self.session_state._old_state
        assert self.session_state._persist_tracker.has_pending_reset(widget_id)

        # Returning to the origin page still resolves to the default, even if the
        # frontend resends the stale value for the reused widget id.
        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_1_hash"),
        ):
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "default"
        assert result.value_changed is True

    def test_persist_state_page_same_page_hide_not_marked_for_reset(self) -> None:
        """Hiding a "page" widget on its own page preserves the value and does
        not flag it for a frontend reset."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, "page")

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_1_hash"),
        ):
            self.session_state.register_widget(metadata, user_key="my_widget")
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            self.session_state._compact_state()
            self.session_state._remove_stale_widgets(frozenset())

        assert not self.session_state._persist_tracker.has_pending_reset(widget_id)
        assert self.session_state._old_state["my_widget"] == "custom_value"

    def test_persist_state_page_keeps_carried_value_on_remount_same_page(
        self,
    ) -> None:
        """A "page" value preserved on a page is kept when the widget remounts
        on the same page."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, "page")

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_1_hash"),
        ):
            self.session_state.register_widget(metadata, user_key="my_widget")
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            self.session_state._compact_state()
            self.session_state._remove_stale_widgets(frozenset())
            result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "custom_value"
        assert result.value_changed is True

    def test_persist_state_session_preserved_during_fragment_rerun(self) -> None:
        """A persist_state="session" widget inside a fragment keeps its value
        when it stops rendering during a fragment-scoped rerun.

        Cleanup runs with fragment_ids_this_run set, so the widget is only a
        stale candidate because it belongs to the running fragment. persist_state
        must preserve it just as it would on a full rerun.
        """
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(
            widget_id, "session", fragment_id="frag_1"
        )

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(fragment_ids_this_run=["frag_1"]),
        ):
            self.session_state.register_widget(metadata, user_key="my_widget")
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            self.session_state._compact_state()
            # Widget no longer rendered during this fragment-only rerun.
            self.session_state._remove_stale_widgets(frozenset())

        assert self.session_state._old_state["my_widget"] == "custom_value"

    def test_persist_state_none_dropped_during_fragment_rerun(self) -> None:
        """A non-persisted widget inside the running fragment is still dropped on
        a fragment-scoped rerun when it stops rendering (control for the
        persisted case)."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, None, fragment_id="frag_1")

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(fragment_ids_this_run=["frag_1"]),
        ):
            self.session_state.register_widget(metadata, user_key="my_widget")
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            self.session_state._compact_state()
            self.session_state._remove_stale_widgets(frozenset())

        assert "my_widget" not in self.session_state._old_state

    def test_persist_state_page_kept_during_fragment_rerun_same_page(self) -> None:
        """A persist_state="page" widget keeps its value across a fragment rerun:
        a fragment rerun stays on the same page, so the page-scope drop must not
        fire."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(
            widget_id, "page", fragment_id="frag_1"
        )

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(
                fragment_ids_this_run=["frag_1"], page_script_hash="page_1_hash"
            ),
        ):
            self.session_state.register_widget(metadata, user_key="my_widget")
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            self.session_state._compact_state()
            self.session_state._remove_stale_widgets(frozenset())

        assert self.session_state._old_state["my_widget"] == "custom_value"
        assert not self.session_state._persist_tracker.has_pending_reset(widget_id)

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_persist_state_and_bind_combined_preserves(
        self, mock_ctx: MagicMock
    ) -> None:
        """A widget that is both bound and persisted is preserved, since either
        feature alone would keep its value."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(
            widget_id, "session", bind="query-params"
        )

        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._new_widget_state.set_from_value(widget_id, "custom_value")
        self.session_state._compact_state()
        self.session_state._remove_stale_widgets(frozenset())

        assert self.session_state._old_state["my_widget"] == "custom_value"

    def test_bind_takes_precedence_over_persist_state_page_on_page_switch(
        self,
    ) -> None:
        """bind="query-params" wins over persist_state="page" on a page switch.

        The two options are contradictory on page switch (binding stores the
        value in the URL, which is global; "page" scope wants it dropped). By
        design binding wins, so the URL value is restored on the new page
        instead of being dropped.
        """
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(
            widget_id, "page", bind="query-params"
        )

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_1_hash"),
        ):
            self.session_state.register_widget(metadata, user_key="my_widget")
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            self.session_state._compact_state()
            self.session_state._remove_stale_widgets(frozenset())

        # Binding keeps the value in the URL across the page switch, so it is
        # present in the initial query params seen on the destination page.
        self.session_state.query_params.set_initial_query_params(
            "my_widget=custom_value"
        )

        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_2_hash"),
        ):
            result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "custom_value"

    def test_bind_value_survives_page_switch_without_url_seed(self) -> None:
        """bind="query-params" + persist_state="page" keeps its value across a
        page switch even when navigation dropped the URL param.

        ``st.navigation`` links go to the bare page URL, so a bound widget's
        query param is removed on a page switch and there is nothing to re-seed
        on return. The value is held under the user key by the binding
        preservation path, and binding takes precedence over "page" scope, so
        the page-scope drop/reset must not clobber it. (Plain ``bind`` keeps the
        value here; the combination must behave the same.)
        """
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(
            widget_id, "page", bind="query-params"
        )

        # Page 1 (origin): render, set value, then hide on the same page.
        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_1_hash"),
        ):
            self.session_state.register_widget(metadata, user_key="my_widget")
            self.session_state._new_widget_state.set_from_value(
                widget_id, "custom_value"
            )
            self.session_state._compact_state()
            self.session_state._remove_stale_widgets(frozenset())

        assert self.session_state._old_state["my_widget"] == "custom_value"

        # Page 2: navigate to a page that does not render the widget. No query
        # params are seeded, mirroring navigation dropping the URL param.
        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_2_hash"),
        ):
            self.session_state._remove_stale_widgets(frozenset())

        # Binding wins: the value is preserved and the widget is not flagged for
        # a reset (unlike a non-bound "page" widget, which would be dropped).
        assert self.session_state._old_state["my_widget"] == "custom_value"
        assert not self.session_state._persist_tracker.has_pending_reset(widget_id)

        # Return to the origin page with no URL value to seed: the widget still
        # resolves to the preserved bound value rather than the default.
        with patch(
            "streamlit.runtime.state.session_state.get_script_run_ctx",
            return_value=MockScriptRunCtx(page_script_hash="page_1_hash"),
        ):
            result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "custom_value"


class RegisterWidgetUrlSyncTest(DeltaGeneratorTestCase):
    """Tests for URL sync in register_widget for bound widgets."""

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()
        self.query_params = self.session_state.query_params

    def _setup_remount_state(self, value: str = "custom_value") -> WidgetMetadata:
        """Create remount state where value persists but URL param is missing."""
        self.session_state._old_state["my_widget"] = value
        self.session_state._set_key_widget_mapping("$$ID-hash-my_widget", "my_widget")
        return _create_test_widget_metadata("$$ID-hash-my_widget")

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_syncs_persisted_value_to_url_when_param_missing(
        self, mock_ctx: MagicMock
    ) -> None:
        """Remount with persisted non-default value restores missing URL param."""
        metadata = self._setup_remount_state("custom_value")
        self.session_state.register_widget(metadata, user_key="my_widget")

        assert self.query_params._query_params["my_widget"] == "custom_value"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_skips_url_sync_when_param_already_present(
        self, mock_ctx: MagicMock
    ) -> None:
        """Skip redundant URL writes when param already exists."""
        self.query_params.set_with_no_forward_msg("my_widget", "custom_value")
        metadata = self._setup_remount_state("custom_value")

        with patch.object(
            self.query_params, "set_corrected_value"
        ) as mock_set_corrected:
            self.session_state.register_widget(metadata, user_key="my_widget")
            mock_set_corrected.assert_not_called()

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_skips_url_sync_for_default_value(self, mock_ctx: MagicMock) -> None:
        """Default value should remain collapsed from URL."""
        metadata = self._setup_remount_state("default")
        self.session_state.register_widget(metadata, user_key="my_widget")

        assert "my_widget" not in self.query_params._query_params

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_removes_stale_param_when_value_is_default(
        self, mock_ctx: MagicMock
    ) -> None:
        """Stale URL param for a default-valued widget is cleaned up.

        The backend's _query_params is not updated on same-page reruns, so it
        can hold entries the frontend already cleared.  register_widget must
        remove these to prevent _send_query_param_msg from re-broadcasting
        stale params when another widget's sync fires.
        """
        self.query_params.set_with_no_forward_msg("my_widget", "old_non_default")
        metadata = self._setup_remount_state("default")
        self.session_state.register_widget(metadata, user_key="my_widget")

        assert "my_widget" not in self.query_params._query_params

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_syncs_url_when_session_state_set(self, mock_ctx: MagicMock) -> None:
        """Programmatic st.session_state set this run syncs to URL."""
        metadata = self._setup_remount_state("old_value")
        self.session_state._new_session_state["my_widget"] = "programmatic_value"

        with patch.object(
            self.query_params, "set_corrected_value"
        ) as mock_set_corrected:
            self.session_state.register_widget(metadata, user_key="my_widget")
            mock_set_corrected.assert_called_once_with(
                "my_widget", "programmatic_value", "string_value", url_formatter=None
            )

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_skips_url_sync_for_compacted_programmatic_set(
        self, mock_ctx: MagicMock
    ) -> None:
        """Value from a previous programmatic set (compacted under widget ID only)
        should not sync to URL.  Only values preserved under user keys by
        _remove_stale_widgets trigger URL restore."""
        widget_id = "$$ID-hash-my_widget"
        self.session_state._old_state[widget_id] = "programmatic_value"
        self.session_state._set_key_widget_mapping(widget_id, "my_widget")
        metadata = _create_test_widget_metadata(widget_id)

        with patch.object(
            self.query_params, "set_corrected_value"
        ) as mock_set_corrected:
            self.session_state.register_widget(metadata, user_key="my_widget")
            mock_set_corrected.assert_not_called()

        assert "my_widget" not in self.query_params._query_params


class RegisterWidgetValueChangedTest(DeltaGeneratorTestCase):
    """Tests for widget_value_changed when bound values are restored."""

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()
        self.query_params = self.session_state.query_params

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_value_changed_true_when_bound_value_restored(
        self, mock_ctx: MagicMock
    ) -> None:
        """When a preserved bound value is restored to URL, value_changed
        should be True so the frontend proto carries the correct value."""
        self.session_state._old_state["my_widget"] = "custom_value"
        self.session_state._set_key_widget_mapping("$$ID-hash-my_widget", "my_widget")
        metadata = _create_test_widget_metadata("$$ID-hash-my_widget")

        result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "custom_value"
        assert result.value_changed is True

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_value_changed_false_when_no_restore_needed(
        self, mock_ctx: MagicMock
    ) -> None:
        """On normal same-page rerun with param already present, value_changed
        should be False (no restore needed)."""
        widget_id = "$$ID-hash-my_widget"
        self.session_state._old_state["my_widget"] = "custom_value"
        self.session_state._set_key_widget_mapping(widget_id, "my_widget")
        self.session_state._new_widget_state.set_from_value(widget_id, "custom_value")
        self.query_params.set_with_no_forward_msg("my_widget", "custom_value")
        metadata = _create_test_widget_metadata(widget_id)

        result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "custom_value"
        assert result.value_changed is False

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_value_changed_true_when_persisted_value_restored(
        self, mock_ctx: MagicMock
    ) -> None:
        """A remounted persist_state widget tells the frontend to adopt the
        preserved value instead of the element default."""
        widget_id = "$$ID-hash-my_widget"
        self.session_state._old_state["my_widget"] = "custom_value"
        self.session_state._set_key_widget_mapping(widget_id, "my_widget")
        metadata = _create_persist_state_metadata(widget_id, "session")

        result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "custom_value"
        assert result.value_changed is True

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_value_changed_true_when_widget_first_mounts_with_prior_run_session_state(
        self, mock_ctx: MagicMock
    ) -> None:
        """A previous-run user-key value (setdefault / assignment while the
        widget was unregistered) must set value_changed so the frontend adopts
        it instead of the widget default. See issues #17093 and #9082."""
        widget_id = "$$ID-hash-my_widget"
        self.session_state._old_state["my_widget"] = "custom_value"
        metadata = _create_persist_state_metadata(widget_id, None)

        result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "custom_value"
        assert result.value_changed is True

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_value_changed_true_after_full_preserve_cycle(
        self, mock_ctx: MagicMock
    ) -> None:
        """After a persist_state widget is preserved while unmounted, remounting
        it returns value_changed=True so the frontend adopts the kept value."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, "session")

        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._new_widget_state.set_from_value(widget_id, "custom_value")
        self.session_state._compact_state()
        self.session_state._remove_stale_widgets(frozenset())

        result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "custom_value"
        assert result.value_changed is True

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_value_changed_true_for_programmatic_set_in_old_state(
        self, mock_ctx: MagicMock
    ) -> None:
        """A programmatic value compacted into old state under the user key is
        pushed to a persisted widget on its first mount this run."""
        widget_id = "$$ID-hash-my_widget"
        self.session_state._old_state["my_widget"] = "custom_value"
        self.session_state._set_key_widget_mapping(widget_id, "my_widget")
        metadata = _create_persist_state_metadata(widget_id, "page")

        result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "custom_value"
        assert result.value_changed is True

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_prior_run_user_key_survives_non_persisted_unmount(
        self, mock_ctx: MagicMock
    ) -> None:
        """A user key written before first registration stays in old state after
        a persist_state=None unmount. Remount adopts that original value, not
        the last widget edit or the element default."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, None)

        self.session_state._old_state["my_widget"] = "custom_value"
        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._new_widget_state.set_from_value(widget_id, "edited_value")
        self.session_state._compact_state()
        self.session_state._remove_stale_widgets(frozenset())

        result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "custom_value"
        assert result.value_changed is True

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_value_changed_false_after_non_persisted_unmount(
        self, mock_ctx: MagicMock
    ) -> None:
        """A persist_state=None widget that was registered then hidden resets
        to the default on remount. Cleanup drops the widget id; no independent
        user-key value remains, so the frontend is not told to restore."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, None)

        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._new_widget_state.set_from_value(widget_id, "custom_value")
        self.session_state._compact_state()
        self.session_state._remove_stale_widgets(frozenset())

        result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "default"
        assert result.value_changed is False

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_same_run_user_key_assignment_still_sets_value_changed(
        self, mock_ctx: MagicMock
    ) -> None:
        """A same-run session_state write immediately before the widget still
        sets value_changed, whether or not persist_state is set."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_persist_state_metadata(widget_id, None)
        self.session_state._new_session_state["my_widget"] = "same_run_value"

        result = self.session_state.register_widget(metadata, user_key="my_widget")

        assert result.value == "same_run_value"
        assert result.value_changed is True


class ConditionalRemountBoundBehaviorTest(DeltaGeneratorTestCase):
    """Tests conditional remount behavior for bound vs unbound widgets."""

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()
        self.query_params = self.session_state.query_params

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_bound_conditional_remount_restores_value_and_url(
        self, mock_ctx: MagicMock
    ) -> None:
        """Bound remount restores persisted value and re-syncs URL."""
        widget_id = "$$ID-hash-my_widget"
        metadata = _create_test_widget_metadata(widget_id)

        # Initial mount and user-set value.
        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._new_widget_state.set_from_value(widget_id, "custom_value")
        self.query_params.set_with_no_forward_msg("my_widget", "custom_value")

        self.session_state._compact_state()
        self.session_state._remove_stale_widgets(frozenset())

        assert "my_widget" in self.session_state._old_state
        assert "my_widget" not in self.query_params._query_params

        remounted = self.session_state.register_widget(metadata, user_key="my_widget")
        assert remounted.value == "custom_value"
        assert self.query_params._query_params["my_widget"] == "custom_value"

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_unbound_conditional_remount_still_resets(
        self, mock_ctx: MagicMock
    ) -> None:
        """Unbound remount behavior remains reset to default."""
        widget_id = "$$ID-hash-my_widget"
        metadata = WidgetMetadata(
            id=widget_id,
            deserializer=lambda x: x if x is not None else "default",
            serializer=lambda x: x,
            value_type="string_value",
            bind=None,
        )

        self.session_state.register_widget(metadata, user_key="my_widget")
        self.session_state._new_widget_state.set_from_value(widget_id, "custom_value")

        self.session_state._compact_state()
        self.session_state._remove_stale_widgets(frozenset())

        assert "my_widget" not in self.session_state._old_state

        remounted = self.session_state.register_widget(metadata, user_key="my_widget")
        assert remounted.value == "default"
        assert remounted.value_changed is False
        assert "my_widget" not in self.query_params._query_params


class SeedWidgetFromUrlTest(DeltaGeneratorTestCase):
    """Tests for _seed_widget_from_url method."""

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()
        self.query_params = self.session_state.query_params

    def test_seed_widget_parses_bool_value(self) -> None:
        """Test that boolean URL values are parsed correctly."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="bool_value",
            deserializer=lambda x: x if x is not None else False,
        )

        seeded = self.session_state._seed_widget_from_url(
            metadata, "my_checkbox", "widget_1", "true"
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] is True

    def test_seed_widget_parses_int_value(self) -> None:
        """Test that integer URL values are parsed correctly."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="int_value",
            deserializer=lambda x: x if x is not None else 0,
        )

        seeded = self.session_state._seed_widget_from_url(
            metadata, "my_number", "widget_1", "42"
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] == 42

    def test_seed_widget_clears_invalid_value(self) -> None:
        """Test that invalid URL values are cleared."""
        self.query_params._query_params["my_bool"] = "invalid"

        def bool_deserializer(x):
            if x is None:
                return False
            if isinstance(x, bool):
                return x
            raise ValueError("not a bool")

        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="bool_value",
            deserializer=bool_deserializer,
        )

        seeded = self.session_state._seed_widget_from_url(
            metadata, "my_bool", "widget_1", "invalid"
        )

        assert seeded is False
        assert "my_bool" not in self.query_params._query_params

    def test_seed_widget_clears_a_value_the_validator_refuses(self) -> None:
        """A deserializer passes an invalid value through, and validate refuses it."""
        self.query_params._query_params["color"] = "invalid"

        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_value",
            deserializer=lambda value: "#000000" if value is None else value,
            validator=lambda ui_value, **_kwargs: (
                None
                if ui_value.startswith("#")
                else widget_checks.Violation("malformed")
            ),
        )

        seeded = self.session_state._seed_widget_from_url(
            metadata, "color", "widget_1", "invalid"
        )

        assert seeded is False
        assert "color" not in self.query_params._query_params
        assert "widget_1" not in self.session_state._new_widget_state

    def test_seed_widget_repairs_a_value_with_the_widgets_repairer(self) -> None:
        """A refused URL value is repaired by the widget's repairer and checked again."""
        self.query_params._query_params["span"] = ["80", "20"]

        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="double_array_value",
            deserializer=lambda value: (0.0, 100.0) if value is None else tuple(value),
            serializer=list,
            validator=lambda ui_value, **_kwargs: widget_checks.ordered(ui_value),
            url_repairer=lambda wire, _violation: sorted(wire),
        )

        seeded = self.session_state._seed_widget_from_url(
            metadata, "span", "widget_1", ["80", "20"]
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] == (20.0, 80.0)
        assert self.query_params._query_params["span"] == ["20", "80"]

    def test_seed_widget_clears_a_refused_value_without_a_repairer(self) -> None:
        """A widget without a repairer, such as st.date_input, clears the param."""
        self.query_params._query_params["span"] = ["80", "20"]

        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="double_array_value",
            deserializer=lambda value: (0.0, 100.0) if value is None else tuple(value),
            serializer=list,
            validator=lambda ui_value, **_kwargs: widget_checks.ordered(ui_value),
        )

        seeded = self.session_state._seed_widget_from_url(
            metadata, "span", "widget_1", ["80", "20"]
        )

        assert seeded is False
        assert "span" not in self.query_params._query_params
        assert "widget_1" not in self.session_state._new_widget_state

    def test_seed_widget_clears_valid_value_that_equals_default(self) -> None:
        """Test that valid URL values matching the default are cleared from the URL."""
        self.query_params._query_params["my_bool"] = "false"

        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="bool_value",
            deserializer=lambda x: x if x is not None else False,
            serializer=bool,
        )

        seeded = self.session_state._seed_widget_from_url(
            metadata, "my_bool", "widget_1", "false"
        )

        assert seeded is False
        assert "my_bool" not in self.query_params._query_params

    def test_seed_widget_clears_when_all_options_filtered(self) -> None:
        """Test that URL is cleared when all options are invalid."""
        self.query_params._query_params["tags"] = ["InvalidA", "InvalidB"]

        def filter_deserializer(values):
            if values is None:
                return []
            valid = {"Apple", "Banana", "Cherry"}
            if isinstance(values, list):
                return [v for v in values if v in valid]
            return [values] if values in valid else []

        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            deserializer=filter_deserializer,
            serializer=lambda x: x,
        )

        seeded = self.session_state._seed_widget_from_url(
            metadata, "tags", "widget_1", ["InvalidA", "InvalidB"]
        )

        assert seeded is False
        assert "tags" not in self.query_params._query_params

    def test_seed_widget_clears_all_filtered_options_with_non_empty_default(
        self,
    ) -> None:
        """All-invalid URL options clear the param instead of seeding an empty list."""
        self.query_params._query_params["tags"] = ["InvalidA", "InvalidB"]

        def filter_deserializer(values: list[str] | None) -> list[str]:
            if values is None:
                return ["Apple"]
            return [v for v in values if v in {"Apple", "Banana"}]

        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            deserializer=filter_deserializer,
            serializer=lambda x: x,
        )

        seeded = self.session_state._seed_widget_from_url(
            metadata, "tags", "widget_1", ["InvalidA", "InvalidB"]
        )

        assert seeded is False
        assert "tags" not in self.query_params._query_params
        assert "widget_1" not in self.session_state._new_widget_state
        assert "tags" not in self.session_state._new_session_state

    def test_seed_widget_with_empty_url_and_clearable_true(self) -> None:
        """Test that empty URL values matching the default are cleared, even for clearable widgets."""
        self.query_params._query_params["tags"] = ""

        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            deserializer=lambda x: x if x is not None else [],
            clearable=True,
        )

        # Empty string from URL (e.g., ?tags=) — default is also [], so param is cleared
        seeded = self.session_state._seed_widget_from_url(
            metadata, "tags", "widget_1", ""
        )

        assert seeded is False
        assert "tags" not in self.query_params._query_params

    def test_seed_widget_with_empty_url_and_clearable_true_non_empty_default(
        self,
    ) -> None:
        """Test that empty URL seeds widget when clearable=True and default is non-empty."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            deserializer=lambda x: x if x is not None else ["Python"],
            clearable=True,
        )

        # Empty string from URL (e.g., ?tags=) — default is ["Python"], so [] differs
        seeded = self.session_state._seed_widget_from_url(
            metadata, "tags", "widget_1", ""
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] == []

    def test_seed_widget_with_empty_url_and_clearable_false(self) -> None:
        """Test that empty URL values are ignored and cleared when clearable=False."""
        # First, set the URL param so we can verify it gets cleared
        self.query_params._query_params["toggle"] = ""

        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="bool_value",
            deserializer=lambda x: x if x is not None else False,
            clearable=False,
        )

        # Empty string from URL (e.g., ?toggle=)
        seeded = self.session_state._seed_widget_from_url(
            metadata, "toggle", "widget_1", ""
        )

        assert seeded is False
        assert "widget_1" not in self.session_state._new_widget_state
        # URL param should be cleared (not left as stale ?toggle=)
        assert "toggle" not in self.query_params._query_params

    def test_seed_widget_with_empty_list_and_clearable_true(self) -> None:
        """Test that empty list [''] matching the default is cleared, even for clearable widgets."""
        self.query_params._query_params["items"] = [""]

        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="int_array_value",
            deserializer=lambda x: x if x is not None else [],
            clearable=True,
        )

        # Empty list from URL parsing (e.g., ?items=) — default is also [], so param is cleared
        seeded = self.session_state._seed_widget_from_url(
            metadata, "items", "widget_1", [""]
        )

        assert seeded is False
        assert "items" not in self.query_params._query_params

    def test_seed_widget_with_empty_list_and_clearable_false(self) -> None:
        """Test that empty list [''] is ignored and cleared when clearable=False."""
        # First, set the URL param so we can verify it gets cleared
        self.query_params._query_params["range"] = [""]

        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="double_array_value",
            deserializer=lambda x: x if x is not None else [0.0, 100.0],
            clearable=False,
        )

        # Empty list from URL parsing (e.g., ?range=)
        seeded = self.session_state._seed_widget_from_url(
            metadata, "range", "widget_1", [""]
        )

        assert seeded is False
        assert "widget_1" not in self.session_state._new_widget_state
        # URL param should be cleared (not left as stale ?range=)
        assert "range" not in self.query_params._query_params

    def test_formatted_options_rejects_invalid_option(self) -> None:
        """Test that invalid option is rejected when formatted_options is set."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            formatted_options=["Small", "Medium", "Large"],
        )
        self.query_params._query_params["size"] = "Random"

        seeded = self.session_state._seed_widget_from_url(
            metadata, "size", "widget_1", "Random"
        )

        assert seeded is False
        assert "widget_1" not in self.session_state._new_widget_state
        assert "size" not in self.query_params._query_params

    def test_formatted_options_accepts_valid_option(self) -> None:
        """Test that valid option is accepted when formatted_options is set."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            formatted_options=["Small", "Medium", "Large"],
        )
        self.query_params._query_params["size"] = "Medium"

        seeded = self.session_state._seed_widget_from_url(
            metadata, "size", "widget_1", "Medium"
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] == "Medium"

    def test_no_formatted_options_accepts_any_string(self) -> None:
        """Test that any string is accepted when formatted_options is None.

        This is the behavior for widgets like text_input, or selectbox
        with accept_new_options=True.
        """
        metadata = _create_test_widget_metadata(
            "widget_1",
            formatted_options=None,
        )
        self.query_params._query_params["text"] = "anything"

        seeded = self.session_state._seed_widget_from_url(
            metadata, "text", "widget_1", "anything"
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] == "anything"

    def test_no_formatted_options_accepts_novel_array_values(self) -> None:
        """Test that novel values pass through for string_array_value when
        formatted_options is None (e.g. multiselect with accept_new_options)."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            formatted_options=None,
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: x,
        )
        self.query_params._query_params["tags"] = ["Red", "NewTag", "AnotherNew"]

        seeded = self.session_state._seed_widget_from_url(
            metadata, "tags", "widget_1", ["Red", "NewTag", "AnotherNew"]
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] == [
            "Red",
            "NewTag",
            "AnotherNew",
        ]

    def test_no_formatted_options_still_deduplicates_array_values(self) -> None:
        """Test that deduplication applies even when formatted_options is None."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            formatted_options=None,
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: x,
        )
        self.query_params._query_params["tags"] = ["NewTag", "Red", "NewTag"]

        seeded = self.session_state._seed_widget_from_url(
            metadata, "tags", "widget_1", ["NewTag", "Red", "NewTag"]
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] == ["NewTag", "Red"]

    def test_formatted_options_filters_invalid_array_values(self) -> None:
        """Test that invalid values are filtered from string_array_value URL params."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            formatted_options=["Red", "Green", "Blue"],
            # Deserializer returns the list as-is (valid values pass through)
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: x,
        )
        self.query_params._query_params["colors"] = ["Red", "Invalid", "Blue"]

        seeded = self.session_state._seed_widget_from_url(
            metadata, "colors", "widget_1", ["Red", "Invalid", "Blue"]
        )

        assert seeded is True
        # Only valid values should be stored
        assert self.session_state._new_widget_state["widget_1"] == ["Red", "Blue"]

    def test_formatted_options_clears_all_invalid_array_values(self) -> None:
        """Test that all-invalid array URL values clear the URL param."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            formatted_options=["Red", "Green", "Blue"],
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: x,
        )
        self.query_params._query_params["colors"] = ["Invalid1", "Invalid2"]

        seeded = self.session_state._seed_widget_from_url(
            metadata, "colors", "widget_1", ["Invalid1", "Invalid2"]
        )

        assert seeded is False
        assert "widget_1" not in self.session_state._new_widget_state
        assert "colors" not in self.query_params._query_params

    def test_formatted_options_accepts_all_valid_array_values(self) -> None:
        """Test that all-valid array URL values pass through without filtering."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            formatted_options=["Red", "Green", "Blue"],
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: x,
        )
        self.query_params._query_params["colors"] = ["Red", "Blue"]

        seeded = self.session_state._seed_widget_from_url(
            metadata, "colors", "widget_1", ["Red", "Blue"]
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] == ["Red", "Blue"]

    def test_max_array_length_truncates_excess_values(self) -> None:
        """Test that arrays exceeding max_array_length are truncated."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: x,
            max_array_length=2,
        )
        self.query_params._query_params["colors"] = ["Red", "Green", "Blue", "Yellow"]

        seeded = self.session_state._seed_widget_from_url(
            metadata, "colors", "widget_1", ["Red", "Green", "Blue", "Yellow"]
        )

        assert seeded is True
        # Only the first 2 values should be kept
        assert self.session_state._new_widget_state["widget_1"] == ["Red", "Green"]

    def test_max_array_length_no_truncation_when_within_limit(self) -> None:
        """Test that arrays within max_array_length are not truncated."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: x,
            max_array_length=3,
        )
        self.query_params._query_params["colors"] = ["Red", "Blue"]

        seeded = self.session_state._seed_widget_from_url(
            metadata, "colors", "widget_1", ["Red", "Blue"]
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] == ["Red", "Blue"]

    def test_max_array_length_with_filtering_and_truncation(self) -> None:
        """Test that filtering and truncation compose: filter first, then truncate."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            formatted_options=["Red", "Green", "Blue", "Yellow"],
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: x,
            max_array_length=2,
        )
        # 5 URL values: 2 invalid + 3 valid = after filtering 3, truncate to 2
        self.query_params._query_params["colors"] = [
            "Red",
            "Invalid1",
            "Green",
            "Invalid2",
            "Blue",
        ]

        seeded = self.session_state._seed_widget_from_url(
            metadata,
            "colors",
            "widget_1",
            ["Red", "Invalid1", "Green", "Invalid2", "Blue"],
        )

        assert seeded is True
        # After filtering: ["Red", "Green", "Blue"], then truncated to 2
        assert self.session_state._new_widget_state["widget_1"] == ["Red", "Green"]

    def test_max_array_length_truncation_clears_when_equals_default(self) -> None:
        """Test that truncated value matching default clears the URL param."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            # Default is ["Red"] — truncation to 1 should match default
            deserializer=lambda x: x if x is not None else ["Red"],
            serializer=lambda x: x,
            max_array_length=1,
        )
        self.query_params._query_params["colors"] = ["Red", "Blue"]

        seeded = self.session_state._seed_widget_from_url(
            metadata, "colors", "widget_1", ["Red", "Blue"]
        )

        # Truncated to ["Red"] which equals default — should clear
        assert seeded is False
        assert "widget_1" not in self.session_state._new_widget_state
        assert "colors" not in self.query_params._query_params

    def test_duplicate_array_values_deduplicated(self) -> None:
        """Test that duplicate URL values are deduplicated, preserving order."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            formatted_options=["Red", "Green", "Blue"],
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: x,
        )
        self.query_params._query_params["colors"] = ["Red", "Blue", "Red"]

        seeded = self.session_state._seed_widget_from_url(
            metadata, "colors", "widget_1", ["Red", "Blue", "Red"]
        )

        assert seeded is True
        # Duplicate "Red" should be removed, keeping first occurrence
        assert self.session_state._new_widget_state["widget_1"] == ["Red", "Blue"]

    def test_duplicate_array_values_with_filtering_and_truncation(self) -> None:
        """Test that dedup composes with filtering and truncation."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            formatted_options=["Red", "Green", "Blue"],
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: x,
            max_array_length=2,
        )
        # After filter: ["Red", "Green", "Red", "Blue"] (Invalid removed)
        # After dedup: ["Red", "Green", "Blue"]
        # After truncate: ["Red", "Green"]
        self.query_params._query_params["colors"] = [
            "Red",
            "Invalid",
            "Green",
            "Red",
            "Blue",
        ]

        seeded = self.session_state._seed_widget_from_url(
            metadata,
            "colors",
            "widget_1",
            ["Red", "Invalid", "Green", "Red", "Blue"],
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] == ["Red", "Green"]

    def test_all_duplicate_values_collapse_to_single(self) -> None:
        """Test that all-duplicate URL values collapse to a single value."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="string_array_value",
            formatted_options=["Red", "Green", "Blue"],
            deserializer=lambda x: x if x is not None else [],
            serializer=lambda x: x,
        )
        self.query_params._query_params["colors"] = ["Red", "Red", "Red"]

        seeded = self.session_state._seed_widget_from_url(
            metadata, "colors", "widget_1", ["Red", "Red", "Red"]
        )

        assert seeded is True
        assert self.session_state._new_widget_state["widget_1"] == ["Red"]


class AutoCorrectUrlTest(DeltaGeneratorTestCase):
    """Tests for _auto_correct_url_if_needed method."""

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()
        self.query_params = self.session_state.query_params

    def test_no_correction_when_values_match(self) -> None:
        """Test that no correction happens when serialized == parsed."""
        metadata = _create_test_widget_metadata("widget_1", serializer=lambda x: x)

        assert "my_key" not in self.query_params._query_params

        self.session_state._auto_correct_url_if_needed(
            metadata, "my_key", "same_value", "same_value"
        )

        assert "my_key" not in self.query_params._query_params

    def test_correction_updates_url_for_clamped_value(self) -> None:
        """Test that URL is corrected when value is clamped."""
        metadata = _create_test_widget_metadata(
            "widget_1",
            value_type="int_value",
            serializer=lambda x: x,
        )

        self.session_state._auto_correct_url_if_needed(
            metadata,
            "my_slider",
            100,
            50,
        )

        assert self.query_params._query_params["my_slider"] == "50"


class SanitizeUrlArrayTest(unittest.TestCase):
    """Tests for the _sanitize_url_array helper function."""

    def test_deduplicates_by_default(self):
        """By default, duplicate values are removed."""

        result = _sanitize_url_array(
            ["Red", "Blue", "Red"],
            valid_options=None,
            max_length=None,
        )
        assert result == ["Red", "Blue"]

    def test_allows_duplicates_when_enabled(self):
        """When allow_duplicates=True, duplicate values are preserved."""

        result = _sanitize_url_array(
            ["Red", "Red"],
            valid_options=None,
            max_length=None,
            allow_duplicates=True,
        )
        # No changes needed, so returns None
        assert result is None

    def test_allows_duplicates_preserves_order(self):
        """When allow_duplicates=True, order and duplicates are preserved."""

        result = _sanitize_url_array(
            ["Blue", "Red", "Blue"],
            valid_options=None,
            max_length=None,
            allow_duplicates=True,
        )
        assert result is None

    def test_filters_invalid_options(self):
        """Invalid options are filtered out."""

        result = _sanitize_url_array(
            ["Red", "Invalid", "Blue"],
            valid_options=["Red", "Blue", "Green"],
            max_length=None,
        )
        assert result == ["Red", "Blue"]

    def test_truncates_to_max_length(self):
        """Arrays exceeding max_length are truncated."""

        result = _sanitize_url_array(
            ["Red", "Blue", "Green"],
            valid_options=None,
            max_length=2,
        )
        assert result == ["Red", "Blue"]

    def test_returns_none_when_no_changes(self):
        """Returns None when no sanitization is needed."""

        result = _sanitize_url_array(
            ["Red", "Blue"],
            valid_options=["Red", "Blue", "Green"],
            max_length=None,
        )
        assert result is None

    def test_combined_filter_dedup_truncate(self):
        """All sanitization steps work together."""

        result = _sanitize_url_array(
            ["Red", "Invalid", "Blue", "Red", "Green"],
            valid_options=["Red", "Blue", "Green"],
            max_length=2,
        )
        assert result == ["Red", "Blue"]


def _create_disabled_test_metadata(
    widget_id: str,
    *,
    disabled: bool,
    callback: Any = None,
    bind: BindOption = None,
) -> WidgetMetadata:
    """Create simple string-widget metadata for `disabled` enforcement tests."""
    return WidgetMetadata(
        id=widget_id,
        deserializer=lambda x: x if x is not None else "default",
        serializer=lambda x: x,
        value_type="string_value",
        callback=callback,
        disabled=disabled,
        bind=bind,
    )


class DisabledWidgetEnforcementTest(DeltaGeneratorTestCase):
    """Server-side enforcement of the ``disabled`` widget parameter.

    A disabled widget cannot be interacted with in the browser, so a client
    value sent while it was disabled (e.g. from a stale UI or a forged BackMsg)
    is refused at the boundary, before the widget registers again.
    """

    def setUp(self) -> None:
        super().setUp()
        self.session_state = SessionState()

    def _send(self, widget_id: str, **field: Any) -> None:
        """Deliver a client message holding one widget state."""
        self.session_state.on_script_will_rerun(
            WidgetStatesProto(widgets=[WidgetStateProto(id=widget_id, **field)])
        )

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_discards_incoming_value_for_disabled_widget(
        self, mock_ctx: MagicMock
    ) -> None:
        """A client value for a disabled widget is dropped, keeping the
        widget's previous value, and the frontend is flagged for re-sync.
        """
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(widget_id, disabled=True)

        # Run 1: register (seeds default), then a legit user value is stored.
        self.session_state.register_widget(metadata, user_key="cb")
        self.session_state._new_widget_state.set_from_value(widget_id, "user_value")

        # Run 2: the client sends a (forged) value while the widget is disabled.
        self._send(widget_id, string_value="forged_value")
        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "user_value"
        assert result.value_changed is True
        # The forged value must not linger in the current widget state.
        assert widget_id not in self.session_state._new_widget_state.states

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_accepts_incoming_value_for_enabled_widget(
        self, mock_ctx: MagicMock
    ) -> None:
        """An enabled widget still accepts client values (anti-regression)."""
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(widget_id, disabled=False)

        self.session_state.register_widget(metadata, user_key="cb")
        self.session_state._new_widget_state.set_from_value(widget_id, "user_value")

        self._send(widget_id, string_value="sent_value")
        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "sent_value"
        assert result.value_changed is False

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_disabled_widget_first_run_uses_default(self, mock_ctx: MagicMock) -> None:
        """On first registration a disabled widget falls back to its default,
        even if a client sent a value (e.g. a browser reconnecting to a new
        session). The value is checked against this run's metadata.
        """
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(widget_id, disabled=True)

        self._send(widget_id, string_value="forged_value")
        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "default"
        assert result.value_changed is True

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_disabled_widget_respects_programmatic_session_state(
        self, mock_ctx: MagicMock
    ) -> None:
        """A programmatic st.session_state assignment is honored for a disabled
        widget; only client values are refused.
        """
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(widget_id, disabled=True)
        self.session_state.register_widget(metadata, user_key="cb")

        # The client sends a value, then the app sets one programmatically.
        self._send(widget_id, string_value="forged_value")
        self.session_state._new_session_state["cb"] = "programmatic"
        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "programmatic"
        assert result.value_changed is True

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_disabled_widget_drops_forged_value_alongside_programmatic_set(
        self, mock_ctx: MagicMock
    ) -> None:
        """A forged client value must not linger in widget state (or expose its
        wire label) when a programmatic st.session_state assignment coexists.
        """
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(widget_id, disabled=True)
        self.session_state.register_widget(metadata, user_key="cb")

        self._send(widget_id, string_value="forged_value")
        self.session_state._new_session_state["cb"] = "programmatic"
        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "programmatic"
        assert result.incoming_serialized_value is None
        assert widget_id not in self.session_state._new_widget_state.states

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_disabled_keyless_widget_discards_incoming_value(
        self, mock_ctx: MagicMock
    ) -> None:
        """Keyless disabled widgets also refuse client values."""
        widget_id = "$$ID-hash-None"
        metadata = _create_disabled_test_metadata(widget_id, disabled=True)
        self.session_state.register_widget(metadata, user_key=None)

        self._send(widget_id, string_value="forged_value")
        result = self.session_state.register_widget(metadata, user_key=None)

        assert result.value == "default"
        assert result.value_changed is True

    def _page_info_queries(self) -> list[str]:
        """The query strings of the page_info_changed messages sent so far."""
        return [
            msg.page_info_changed.query_string
            for msg in self.forward_msg_queue._queue
            if msg.HasField("page_info_changed")
        ]

    def _load_url(self, query_string: str) -> None:
        """Set the URL the client reports, as a rerun request does."""
        ThreadState.update(active_script_hash="main_hash")
        self.session_state.query_params.populate_from_query_string(query_string)
        self.session_state.query_params.set_initial_query_params(query_string)

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_disabled_url_bound_widget_ignores_its_param_on_initial_load(
        self, mock_ctx: MagicMock
    ) -> None:
        """A link cannot set a widget the app shows as disabled. The widget keeps
        its default, and the parameter is removed from the browser's URL."""
        self._load_url("cb=url_value&other=1")
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(
            widget_id, disabled=True, bind="query-params"
        )

        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "default"
        assert not self.session_state.query_params.has_param("cb")
        assert self._page_info_queries() == ["other=1"]

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_disabled_url_bound_widget_ignores_url_and_forged_value(
        self, mock_ctx: MagicMock
    ) -> None:
        """Neither the URL nor a client value sets a disabled bound widget that
        registers for the first time."""
        self._load_url("cb=url_value")
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(
            widget_id, disabled=True, bind="query-params"
        )
        self._send(widget_id, string_value="forged_value")

        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "default"
        assert result.value_changed is True
        assert not self.session_state.query_params.has_param("cb")

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(is_history_navigation=True),
    )
    def test_disabled_url_bound_widget_ignores_its_param_on_history_navigation(
        self, mock_ctx: MagicMock
    ) -> None:
        """Back/forward keeps a disabled widget's value and rewrites the URL to it."""
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(
            widget_id, disabled=True, bind="query-params"
        )
        self.session_state._old_state[widget_id] = "previous"
        self.session_state._query_param_bound_widget_ids.add(widget_id)
        self._load_url("cb=from_history")

        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "previous"
        assert self.session_state.query_params.get("cb") == "previous"
        assert self._page_info_queries() == ["cb=previous"]

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(is_history_navigation=True),
    )
    def test_disabled_url_bound_widget_restores_a_param_history_dropped(
        self, mock_ctx: MagicMock
    ) -> None:
        """Back/forward to a URL without the param writes the kept value back."""
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(
            widget_id, disabled=True, bind="query-params"
        )
        self.session_state._old_state[widget_id] = "previous"
        self.session_state._query_param_bound_widget_ids.add(widget_id)
        self._load_url("other=1")

        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "previous"
        assert self._page_info_queries() == ["other=1&cb=previous"]

    @parameterized.expand(
        [
            ("at_default", None, ["other=1"]),
            ("at_a_kept_value", "kept", ["cb=kept&other=1"]),
        ]
    )
    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_disabled_url_bound_widget_corrects_a_param_sent_with_an_unchanged_value(
        self,
        _name: str,
        kept: str | None,
        expected_queries: list[str],
        mock_ctx: MagicMock,
    ) -> None:
        """A same-page link naming a disabled widget is corrected in the URL.

        The browser resends the widget's unchanged value with the link, so the
        URL never has priority, and the param must still be corrected.
        """
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(
            widget_id, disabled=True, bind="query-params"
        )
        self.session_state.register_widget(metadata, user_key="cb")
        if kept is not None:
            self.session_state._new_widget_state.set_from_value(widget_id, kept)
        held = kept or "default"

        self._load_url("cb=link_value&other=1")
        self._send(widget_id, string_value=held)
        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == held
        assert self._page_info_queries() == expected_queries

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_disabled_url_bound_widget_leaves_a_matching_single_value_param(
        self, mock_ctx: MagicMock
    ) -> None:
        """A one-item array param that reads as the held value is not rewritten.

        The URL stores ``?s=50`` as a string, while the widget serializes to a
        one-item list, so they must be compared as values.
        """
        widget_id = "$$ID-hash-s"
        metadata = WidgetMetadata(
            id=widget_id,
            deserializer=lambda x: 10 if x is None else int(x[0]),
            serializer=lambda x: [x],
            value_type="double_array_value",
            disabled=True,
            bind="query-params",
        )
        self.session_state.register_widget(metadata, user_key="s")
        self.session_state._new_widget_state.set_from_value(widget_id, 50)

        self._load_url("s=50")
        held = WidgetStateProto(id=widget_id)
        held.double_array_value.data.append(50)
        self.session_state.on_script_will_rerun(WidgetStatesProto(widgets=[held]))
        result = self.session_state.register_widget(metadata, user_key="s")

        assert result.value == 50
        assert self.session_state.query_params.get("s") == "50"
        assert self._page_info_queries() == []

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_disabled_widget_keeps_a_value_set_before_it_first_registers(
        self, mock_ctx: MagicMock
    ) -> None:
        """A forged default cannot replace a value an earlier run set by key."""
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(widget_id, disabled=True)
        # An earlier run set the key while the widget was not shown.
        self.session_state._new_session_state["cb"] = "programmatic"

        self._send(widget_id, string_value="default")
        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "programmatic"
        assert result.value_changed is True

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_disabled_widget_keeps_a_value_preserved_under_its_key(
        self, mock_ctx: MagicMock
    ) -> None:
        """A forged unset value cannot reset a widget whose value moved to its key.

        A keyed widget that unmounts with ``persist_state`` or ``bind`` keeps its
        value under its user key, while its metadata stays. Compaction copies
        it back under the widget ID before the boundary check reads it.
        """
        widget_id = "$$ID-hash-cb"
        metadata = WidgetMetadata(
            id=widget_id,
            deserializer=lambda x: x,
            serializer=lambda x: x,
            value_type="string_value",
            disabled=True,
        )
        self.session_state._new_widget_state.set_widget_metadata(metadata)
        self.session_state._set_key_widget_mapping(widget_id, "cb")
        self.session_state._old_state["cb"] = "kept"

        self._send(widget_id)
        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "kept"
        assert result.value_changed is True

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_enabled_url_bound_widget_seeds_from_its_param(
        self, mock_ctx: MagicMock
    ) -> None:
        """An enabled bound widget still takes its value from the link (control)."""
        self._load_url("cb=url_value")
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(
            widget_id, disabled=False, bind="query-params"
        )

        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.value == "url_value"
        assert self.session_state.query_params.get("cb") == "url_value"
        assert self._page_info_queries() == []

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_disabled_widget_clears_incoming_serialized_value(
        self, mock_ctx: MagicMock
    ) -> None:
        """When a disabled widget's forged client value is refused, the
        captured wire label must not leak to the caller. Otherwise an
        option-based widget (e.g. st.selectbox) could reconcile options against
        the attacker-controlled label via ``resolve_value_against_options``,
        handing back an option that differs from the preserved value.
        """
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(widget_id, disabled=True)

        # The boundary refuses a value for a widget an earlier run registered.
        self.session_state.register_widget(metadata, user_key="cb")
        self.session_state._new_widget_state.set_from_value(widget_id, "user_value")
        self._send(widget_id, string_value="forged_value")
        refused_at_boundary = self.session_state.register_widget(
            metadata, user_key="cb"
        )

        # Registration refuses a value for a widget this session never
        # registered, which is still in its wire form when the label is read.
        fresh_state = SessionState()
        fresh_state.on_script_will_rerun(
            WidgetStatesProto(
                widgets=[WidgetStateProto(id=widget_id, string_value="forged_value")]
            )
        )
        refused_at_registration = fresh_state.register_widget(metadata, user_key="cb")

        assert refused_at_boundary.value == "user_value"
        assert refused_at_boundary.incoming_serialized_value is None
        assert refused_at_registration.value == "default"
        assert refused_at_registration.incoming_serialized_value is None

    @patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    )
    def test_enabled_widget_exposes_incoming_serialized_value(
        self, mock_ctx: MagicMock
    ) -> None:
        """An enabled widget still exposes the incoming wire label so callers
        can reconcile options against it (anti-regression for the disabled
        wire-label fix, which must not affect the enabled path).
        """
        widget_id = "$$ID-hash-cb"
        metadata = _create_disabled_test_metadata(widget_id, disabled=False)

        incoming_proto = WidgetStateProto()
        incoming_proto.id = widget_id
        incoming_proto.string_value = "incoming_value"
        self.session_state._new_widget_state.set_widget_from_proto(incoming_proto)
        result = self.session_state.register_widget(metadata, user_key="cb")

        assert result.incoming_serialized_value == "incoming_value"


def _locked_selector_app(kind: str) -> None:
    import streamlit as st

    labels = st.session_state.get("labels", {"a": "A", "b": "B", "c": "C"})
    getattr(st, kind)(
        "Pick",
        list(labels),
        key="pick",
        bind="query-params",
        format_func=lambda option: labels[option],
        disabled=st.session_state.get("locked", False),
    )


@pytest.mark.parametrize(
    ("kind", "held", "param", "expected_params"),
    [
        ("selectbox", "b", "B", {}),
        ("select_slider", "b", "B", {}),
        ("multiselect", ["b", "c"], ["B", "C"], {"pick": "C"}),
    ],
)
def test_a_disabled_bound_widget_corrects_its_param_after_options_drop_its_value(
    kind: str, held: Any, param: Any, expected_params: dict[str, Any]
) -> None:
    """A cascading filter that locks a selector and drops its value in one run
    corrects the URL to the value the widget falls back to, even when the
    ``format_func`` cannot label the dropped option."""
    at = AppTest.from_function(_locked_selector_app, args=(kind,)).run()
    getattr(at, kind)[0].set_value(held)
    at.query_params["pick"] = param
    at.run()

    at.session_state["labels"] = {"a": "A", "c": "C"}
    at.session_state["locked"] = True
    at.run()

    assert not at.exception
    assert at.query_params == expected_params


class DisabledWidgetCallbackTest(DeltaGeneratorTestCase):
    """A disabled widget's on-change callback must not fire for client
    changes, guarding against forged values triggering side effects.
    """

    def setUp(self) -> None:
        super().setUp()
        ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)
        self.session_state = SessionState()

    def _send_change(self, *, disabled: bool, callback: Any) -> None:
        widget_id = "$$ID-hash-w"
        metadata = _create_disabled_test_metadata(
            widget_id, disabled=disabled, callback=callback
        )
        self.session_state._old_state[widget_id] = "old"
        self.session_state._new_widget_state.set_widget_metadata(metadata)
        _render(self.session_state, widget_id)
        self.session_state.on_script_will_rerun(
            WidgetStatesProto(
                widgets=[WidgetStateProto(id=widget_id, string_value="new")]
            )
        )

    def test_disabled_widget_callback_is_suppressed(self) -> None:
        """The callback of a changed but disabled widget is not invoked."""
        callback = MagicMock()
        self._send_change(disabled=True, callback=callback)

        callback.assert_not_called()
        assert self.session_state["$$ID-hash-w"] == "old"

    def test_enabled_widget_callback_is_called(self) -> None:
        """A changed enabled widget still invokes its callback (control)."""
        callback = MagicMock()
        self._send_change(disabled=False, callback=callback)

        callback.assert_called_once()

    def test_disabled_widget_multi_callback_is_suppressed(self) -> None:
        """Per-key (multi) callbacks are also suppressed for a disabled widget."""
        calls: list[str] = []
        widget_id = "$$ID-hash-json"
        metadata = WidgetMetadata(
            id=widget_id,
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="json_value",
            callbacks={
                "a": lambda: calls.append("a"),
                "b": lambda: calls.append("b"),
            },
            disabled=True,
        )
        self.session_state._set_widget_metadata(metadata)
        self.session_state._old_state[widget_id] = {"value": {"a": 1, "b": 2}}
        _render(self.session_state, widget_id)

        self.session_state.on_script_will_rerun(
            WidgetStatesProto(
                widgets=[
                    WidgetStateProto(
                        id=widget_id, json_value='{"value": {"a": 1, "b": 3}}'
                    )
                ]
            )
        )

        assert calls == []


class DisabledWidgetAppTest(unittest.TestCase):
    """End-to-end server-side enforcement of ``disabled`` via AppTest."""

    def test_disabled_checkbox_ignores_forged_value_and_callback(self) -> None:
        """A disabled checkbox ignores a frontend value and skips its callback."""

        def script() -> None:
            import streamlit as st

            def _on_change() -> None:
                st.session_state["callback_ran"] = True

            st.checkbox(
                "cb", value=False, disabled=True, key="cb", on_change=_on_change
            )

        at = AppTest.from_function(script).run()
        assert at.checkbox[0].value is False

        # Bypass AppTest's disabled-widget guard so we can send a forged
        # frontend value and assert the server still discards it.
        at.checkbox[0]._value = True
        at.run()

        assert at.checkbox[0].value is False
        assert "callback_ran" not in at.session_state

    def test_enabled_checkbox_accepts_value_and_callback(self) -> None:
        """An enabled checkbox accepts the value and runs its callback."""

        def script() -> None:
            import streamlit as st

            def _on_change() -> None:
                st.session_state["callback_ran"] = True

            st.checkbox(
                "cb", value=False, disabled=False, key="cb", on_change=_on_change
            )

        at = AppTest.from_function(script).run()
        at.checkbox[0].set_value(True).run()

        assert at.checkbox[0].value is True
        assert at.session_state["callback_ran"] is True

    def test_disabled_button_ignores_forged_click_and_callback(self) -> None:
        """A disabled button (trigger widget) ignores a forged click and does
        not invoke its on_click callback."""

        def script() -> None:
            import streamlit as st

            def _on_click() -> None:
                st.session_state["clicked"] = True

            st.button("btn", disabled=True, key="btn", on_click=_on_click)

        at = AppTest.from_function(script).run()

        # Bypass AppTest's disabled-widget guard so we can send a forged
        # frontend click and assert the server still discards it.
        at.button[0]._value = True
        at.run()

        assert at.button[0].value is False
        assert "clicked" not in at.session_state

    def test_enabled_button_click_runs_callback(self) -> None:
        """An enabled button reports the click and runs its callback (control)."""

        def script() -> None:
            import streamlit as st

            def _on_click() -> None:
                st.session_state["clicked"] = True

            st.button("btn", disabled=False, key="btn", on_click=_on_click)

        at = AppTest.from_function(script).run()
        at.button[0].click().run()

        assert at.session_state["clicked"] is True

    def test_locking_a_cleared_bound_widget_keeps_its_empty_param(self) -> None:
        """Disabling a cleared bound widget keeps ``?key=`` in the URL, and a
        link naming another value is corrected to it, so reopening the URL
        restores the cleared state rather than the default."""

        def script() -> None:
            import streamlit as st

            locked = st.session_state.get("locked", False)
            options = ["a", "b", "c"]
            st.multiselect(
                "m",
                options,
                default=["a"],
                key="m",
                bind="query-params",
                disabled=locked,
            )
            st.pills(
                "p", options, default="a", key="p", bind="query-params", disabled=locked
            )
            st.segmented_control(
                "sc",
                options,
                default="a",
                key="sc",
                bind="query-params",
                disabled=locked,
            )

        cleared = {"m": "", "p": "", "sc": ""}
        at = AppTest.from_function(script)
        at.query_params.update(cleared)
        at.run()
        at.session_state["locked"] = True
        at.run()
        assert at.query_params == cleared

        at.query_params.update({"m": "b", "p": "b", "sc": "b"})
        at.run()
        assert at.query_params == cleared

        reopened = AppTest.from_function(script)
        reopened.query_params.update(at.query_params)
        reopened.run()
        assert reopened.multiselect[0].value == []
        assert reopened.session_state["p"] is None
        assert reopened.session_state["sc"] is None

    def test_disabled_bound_widget_rewrites_a_link_its_deserializer_maps_back(
        self,
    ) -> None:
        """A link the deserializer would map onto the held value is still
        corrected: an unknown option falls back to the held selection, and an
        overlong text is truncated to it."""

        def script() -> None:
            import streamlit as st

            locked = st.session_state.get("locked", False)
            st.pills("p", ["a", "b"], key="p", bind="query-params", disabled=locked)
            st.text_input(
                "t", key="t", max_chars=3, bind="query-params", disabled=locked
            )

        at = AppTest.from_function(script)
        at.query_params.update({"p": "b", "t": "abc"})
        at.run()
        at.session_state["locked"] = True
        at.run()

        at.query_params.update({"p": "zzz", "t": "abcdef"})
        at.run()

        assert at.session_state["p"] == "b"
        assert at.query_params == {"p": "b", "t": "abc"}

    def test_locking_a_bound_date_slider_keeps_its_iso_param(self) -> None:
        """Disabling a bound date slider leaves its ISO date param as written."""

        def script() -> None:
            from datetime import date

            import streamlit as st

            st.slider(
                "d",
                min_value=date(2025, 1, 1),
                max_value=date(2025, 12, 31),
                value=date(2025, 1, 1),
                key="d",
                bind="query-params",
                disabled=st.session_state.get("locked", False),
            )

        at = AppTest.from_function(script)
        at.query_params["d"] = "2025-06-15"
        at.run()
        at.session_state["locked"] = True
        at.run()

        assert at.slider[0].value == date(2025, 6, 15)
        assert at.query_params == {"d": "2025-06-15"}


# region Client value boundary


def _boundary_metadata(
    widget_id: str,
    *,
    value_type: str = "string_value",
    callback: Callable[[], None] | None = None,
    callbacks: dict[str, Callable[[], None]] | None = None,
    fragment_id: str | None = None,
) -> WidgetMetadata:
    """String-widget metadata whose default is "default"."""
    return WidgetMetadata(
        id=widget_id,
        deserializer=lambda value: "default" if value is None else value,
        serializer=lambda value: value,
        value_type=value_type,
        callback=callback,
        callbacks=callbacks,
        fragment_id=fragment_id,
    )


def _session_with(
    *metadata: WidgetMetadata, old_state: dict[str, Any] | None = None
) -> SessionState:
    """A SessionState that registered ``metadata`` and holds ``old_state``."""
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)
    ss = SessionState()
    for widget_metadata in metadata:
        ss._set_widget_metadata(widget_metadata)
        _render(ss, widget_metadata.id)
    ss._old_state.update(old_state or {})
    return ss


def _message(*states: WidgetStateProto) -> WidgetStatesProto:
    return WidgetStatesProto(widgets=list(states))


@pytest.fixture
def refusal_logs() -> Iterator[list[str]]:
    """Collect the refusal messages widget_checks logs at warning level."""
    collected: list[str] = []

    class _Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if record.levelno >= logging.WARNING:
                collected.append(record.getMessage())

    logger = logging.getLogger(widget_checks.__name__)
    handler = _Collector()
    logger.addHandler(handler)
    try:
        yield collected
    finally:
        logger.removeHandler(handler)


def test_boundary_reports_only_changed_values() -> None:
    """An unchanged value is cached without a callback; a changed one runs it."""
    calls: list[str] = []
    ss = _session_with(
        _boundary_metadata("a", callback=lambda: calls.append("a")),
        _boundary_metadata("b", callback=lambda: calls.append("b")),
        old_state={"a": "old", "b": "same"},
    )

    ss.on_script_will_rerun(
        _message(
            WidgetStateProto(id="b", string_value="same"),
            WidgetStateProto(id="a", string_value="new"),
        )
    )

    assert calls == ["a"]
    assert ss._new_widget_state.states == {
        "b": Value("same", "string_value"),
        "a": Value("new", "string_value"),
    }


def test_boundary_drops_a_value_in_the_wrong_field(
    refusal_logs: list[str],
) -> None:
    """A wrong wire field keeps the previous value, runs no callback, and never raises."""
    callback = MagicMock()
    ss = _session_with(
        _boundary_metadata("w", callback=callback), old_state={"w": "previous"}
    )
    forged = _message(WidgetStateProto(id="w", bool_value=True))

    ss.on_script_will_rerun(forged)
    ss.on_script_will_rerun(forged)

    callback.assert_not_called()
    assert "w" not in ss._new_widget_state.states
    assert ss["w"] == "previous"
    assert ss._pending_resync == {"w"}
    # Logged once per widget, without the value.
    assert len(refusal_logs) == 1
    assert "w (wrong_type, received=bool_value" in refusal_logs[0]
    assert "True" not in refusal_logs[0]


@pytest.mark.parametrize(
    ("first", "last", "accepted"),
    [
        (
            WidgetStateProto(id="w", bool_value=True),
            WidgetStateProto(id="w", string_value="new"),
            True,
        ),
        (
            WidgetStateProto(id="w", string_value="new"),
            WidgetStateProto(id="w", bool_value=True),
            False,
        ),
    ],
    ids=["legal_last", "forged_last"],
)
def test_boundary_judges_a_repeated_id_on_its_last_entry(
    first: WidgetStateProto, last: WidgetStateProto, accepted: bool
) -> None:
    """Only the last entry of a repeated ID is checked, and its callback runs once."""
    callback = MagicMock()
    ss = _session_with(
        _boundary_metadata("w", callback=callback), old_state={"w": "previous"}
    )

    ss.on_script_will_rerun(_message(first, last))

    assert callback.call_count == (1 if accepted else 0)
    assert ss["w"] == ("new" if accepted else "previous")


def test_boundary_leaves_unknown_triggers_and_values_for_registration(
    refusal_logs: list[str],
) -> None:
    """With no metadata, a trigger waits for registration, like a value."""
    ss = _session_with()

    ss.on_script_will_rerun(
        _message(
            WidgetStateProto(id="button", trigger_value=True),
            WidgetStateProto(id="text", string_value="restored"),
        )
    )

    assert isinstance(ss._new_widget_state.states["button"], Serialized)
    assert isinstance(ss._new_widget_state.states["text"], Serialized)
    assert ss._unregistered_client_ids == {"button", "text"}
    assert refusal_logs == []


def _button_metadata(
    widget_id: str,
    *,
    callback: Callable[[], None] | None = None,
    disabled: bool = False,
    validator: Any = None,
) -> WidgetMetadata:
    """Metadata of a button, whose unfired state is False."""
    return WidgetMetadata(
        id=widget_id,
        deserializer=bool,
        serializer=bool,
        value_type="trigger_value",
        callback=callback,
        disabled=disabled,
        validator=validator,
    )


@patch(
    "streamlit.runtime.state.session_state.get_script_run_ctx",
    return_value=MockScriptRunCtx(),
)
def test_a_new_session_counts_a_click_when_its_widget_registers(
    _mock_ctx: MagicMock,
) -> None:
    """A click that is the first interaction after a reconnect is returned.

    No widget had metadata when callbacks ran, so the click's callback does
    not run, and the trigger resets at the end of the run.
    """
    callback = MagicMock()
    ss = _session_with()

    ss.on_script_will_rerun(_message(WidgetStateProto(id="button", trigger_value=True)))
    result = ss.register_widget(_button_metadata("button", callback=callback), None)

    assert result.value is True
    # A trigger resets anyway, so the browser needs no re-sync.
    assert result.value_changed is False
    callback.assert_not_called()
    _finish_run(ss, "button")
    assert ss["button"] is False


@pytest.mark.parametrize(
    ("metadata", "kind"),
    [
        (_button_metadata("button", disabled=True), "disabled"),
        (
            _button_metadata(
                "button",
                validator=lambda *_args, **_kwargs: widget_checks.Violation(
                    "not_an_option"
                ),
            ),
            "not_an_option",
        ),
    ],
)
@patch(
    "streamlit.runtime.state.session_state.get_script_run_ctx",
    return_value=MockScriptRunCtx(),
)
def test_a_new_session_refuses_a_click_its_widget_does_not_accept(
    _mock_ctx: MagicMock,
    metadata: WidgetMetadata,
    kind: str,
    refusal_logs: list[str],
) -> None:
    """The check at registration still applies `disabled` and the validator."""
    ss = _session_with()

    with patch_config_options({"global.e2eTest": True}):
        ss.on_script_will_rerun(
            _message(WidgetStateProto(id="button", trigger_value=True))
        )
        result = ss.register_widget(metadata, None)

    assert result.value is False
    assert result.value_changed is False
    assert len(refusal_logs) == 1
    assert f"button ({kind}" in refusal_logs[0]


def test_a_new_session_drops_a_click_whose_widget_never_registers() -> None:
    """A trigger for a widget the run does not render is gone after the run."""
    ss = _session_with()

    ss.on_script_will_rerun(_message(WidgetStateProto(id="button", trigger_value=True)))
    _finish_run(ss, "other")

    assert "button" not in ss._new_widget_state.states


def test_replay_capture_skips_a_trigger_for_an_unregistered_widget() -> None:
    """A trigger that waits for registration is not replayed past that check."""
    ss = _session_with(
        _boundary_metadata(
            "target", value_type="trigger_value", callback=_raise_targeted_rerun
        ),
        old_state={"target": False},
    )
    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = ["source"]
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss.on_script_will_rerun(
            _message(
                WidgetStateProto(id="unregistered", trigger_value=True),
                WidgetStateProto(id="target", trigger_value=True),
            )
        )

    batch = mock_ctx.script_requests.request_rerun_batch.call_args.args[0]
    replay = batch[0].replay_trigger_states
    assert [state.id for state in replay.widgets] == ["target"]


def test_single_callbacks_run_in_message_order() -> None:
    """Accepted changes run their callbacks in the order the message lists them."""
    calls: list[str] = []
    ss = _session_with(
        *(
            _boundary_metadata(name, callback=lambda name=name: calls.append(name))
            for name in ("x", "y", "z")
        ),
        old_state={"x": "old", "y": "old", "z": "old"},
    )

    ss.on_script_will_rerun(
        _message(
            WidgetStateProto(id="z", string_value="new"),
            WidgetStateProto(id="x", string_value="new"),
            WidgetStateProto(id="y", string_value="new"),
        )
    )

    assert calls == ["z", "x", "y"]


def test_a_refused_components_v2_value_runs_no_key_callback() -> None:
    """A dropped JSON state is not diffed against the old map as every key changing."""
    calls: list[str] = []
    ss = _session_with(
        _boundary_metadata(
            "component",
            value_type="json_value",
            callbacks={"a": lambda: calls.append("a"), "b": lambda: calls.append("b")},
        ),
        old_state={"component": {"value": {"a": 1, "b": 2}}},
    )

    ss.on_script_will_rerun(
        _message(WidgetStateProto(id="component", bytes_value=b"forged"))
    )

    assert calls == []
    assert ss["component"] == {"value": {"a": 1, "b": 2}}


def test_a_single_callback_setting_components_v2_state_runs_its_key_callback() -> None:
    """A Components v2 state set by an earlier callback runs that key's callback.

    A reset button's callback sets the state through ``st.session_state``,
    which the presenter writes straight into the new widget states.
    """
    calls: list[str] = []
    ss: SessionState

    def reset_component() -> None:
        ss["component_key"]["value"] = 0

    ss = _session_with(
        _boundary_metadata(
            "button", value_type="trigger_value", callback=reset_component
        ),
        WidgetMetadata(
            id="component",
            deserializer=lambda value: value,
            serializer=lambda value: value,
            value_type="json_value",
            callbacks={"value": lambda: calls.append("value")},
            presenter=make_bidi_component_presenter("events", "component", {"value"}),
        ),
        _boundary_metadata("events", value_type="json_trigger_value"),
        old_state={"button": False, "component": {"value": 5}},
    )
    ss._key_id_mapper["component_key"] = "component"

    ss.on_script_will_rerun(_message(WidgetStateProto(id="button", trigger_value=True)))

    assert calls == ["value"]
    assert ss["component_key"] == {"value": 0}


def test_replay_capture_skips_a_refused_trigger() -> None:
    """A trigger refused beside a targeted rerun is not replayed in the next run."""
    ss = _session_with(
        _boundary_metadata(
            "target", value_type="trigger_value", callback=_raise_targeted_rerun
        ),
        _boundary_metadata("forged", value_type="trigger_value"),
        old_state={"target": False, "forged": False},
    )
    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = ["source"]
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    forged = WidgetStateProto(id="forged")
    forged.string_trigger_value.data = "x"
    refused_target = WidgetStateProto(id="target")
    refused_target.string_trigger_value.data = "x"

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss.on_script_will_rerun(
            _message(
                # A refused entry for the target comes first, the legal click last.
                refused_target,
                forged,
                WidgetStateProto(id="target", trigger_value=True),
            )
        )

    batch = mock_ctx.script_requests.request_rerun_batch.call_args.args[0]
    replay = batch[0].replay_trigger_states
    assert [(state.id, state.trigger_value) for state in replay.widgets] == [
        ("target", True)
    ]


def test_replay_capture_skips_a_refused_trigger_after_a_clear() -> None:
    """A session state clear during a callback does not let a refused trigger replay.

    A clear cache request clears session state on the event loop thread, so
    it can land while the script thread runs a callback.
    """
    ss: SessionState

    def clear_then_rerun() -> None:
        ss.clear()
        _raise_targeted_rerun()

    ss = _session_with(
        _boundary_metadata(
            "target", value_type="trigger_value", callback=clear_then_rerun
        ),
        _boundary_metadata("forged", value_type="trigger_value"),
        old_state={"target": False, "forged": False},
    )
    mock_ctx = MagicMock()
    mock_ctx.fragment_ids_this_run = ["source"]
    mock_ctx.page_script_hash = _CURRENT_PAGE_HASH
    forged = WidgetStateProto(id="forged")
    forged.string_trigger_value.data = "x"

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=mock_ctx,
    ):
        ss.on_script_will_rerun(
            _message(forged, WidgetStateProto(id="target", trigger_value=True))
        )

    batch = mock_ctx.script_requests.request_rerun_batch.call_args.args[0]
    replay = batch[0].replay_trigger_states
    assert [state.id for state in replay.widgets] == ["target"]


def test_a_refused_fresh_trigger_does_not_block_a_replayed_one() -> None:
    """A replayed trigger is overlaid when the fresh trigger for it was refused."""
    ss = _session_with(
        _boundary_metadata("button", value_type="trigger_value"),
        old_state={"button": False},
    )
    forged = WidgetStateProto(id="button")
    forged.string_trigger_value.data = "x"

    ss.on_script_will_rerun(
        _message(forged),
        replay_trigger_states=_message(
            WidgetStateProto(id="button", trigger_value=True)
        ),
    )

    assert ss["button"] is True


@patch(
    "streamlit.runtime.state.session_state.get_script_run_ctx",
    return_value=MockScriptRunCtx(),
)
def test_registration_checks_a_value_for_a_widget_never_registered(
    _mock_ctx: MagicMock,
) -> None:
    """A browser's map sent to a new session keeps its values and runs no callback."""
    callback = MagicMock()
    ss = _session_with()
    ss.on_script_will_rerun(_message(WidgetStateProto(id="w", string_value="kept")))

    result = ss.register_widget(_boundary_metadata("w", callback=callback), None)

    assert result.value == "kept"
    assert result.value_changed is False
    assert ss._new_widget_state.states["w"] == Value("kept", "string_value")
    assert ss._unregistered_client_ids == set()
    callback.assert_not_called()


@patch(
    "streamlit.runtime.state.session_state.get_script_run_ctx",
    return_value=MockScriptRunCtx(),
)
def test_registration_drops_a_refused_value_for_a_widget_never_registered(
    _mock_ctx: MagicMock, refusal_logs: list[str]
) -> None:
    """A violating value in a new session falls back to the default and re-syncs."""
    ss = _session_with()
    ss.on_script_will_rerun(_message(WidgetStateProto(id="w", bool_value=True)))

    result = ss.register_widget(_boundary_metadata("w"), "w")

    assert result.value == "default"
    assert result.value_changed is True
    assert result.incoming_serialized_value is None
    assert len(refusal_logs) == 1


@patch(
    "streamlit.runtime.state.session_state.get_script_run_ctx",
    return_value=MockScriptRunCtx(),
)
def test_a_refused_value_keeps_the_previous_value_and_resyncs_once(
    _mock_ctx: MagicMock,
) -> None:
    """Registration reports the previous value as changed once, so the browser adopts it."""
    metadata = _boundary_metadata("w")
    ss = _session_with(metadata, old_state={"w": "previous"})
    ss.on_script_will_rerun(_message(WidgetStateProto(id="w", bool_value=True)))

    first = ss.register_widget(metadata, None)
    ss.on_script_will_rerun(_message(WidgetStateProto(id="w", string_value="previous")))
    second = ss.register_widget(metadata, None)

    assert (first.value, first.value_changed) == ("previous", True)
    assert (second.value, second.value_changed) == ("previous", False)


def test_a_stale_widget_leaves_the_resync_set() -> None:
    """A refused widget that stops rendering is no longer waiting for a re-sync."""
    ss = _session_with(_boundary_metadata("w"), old_state={"w": "previous"})
    ss.on_script_will_rerun(_message(WidgetStateProto(id="w", bool_value=True)))

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MagicMock(fragment_ids_this_run=None),
    ):
        ss.on_script_finished(frozenset())

    assert ss._pending_resync == set()


def test_clear_resets_the_pending_client_value_sets() -> None:
    """Clearing session state forgets refusals, warnings, and unchecked values."""
    ss = _session_with(_boundary_metadata("w"), old_state={"w": "previous"})
    ss.on_script_will_rerun(
        _message(
            WidgetStateProto(id="w", bool_value=True),
            WidgetStateProto(id="new", string_value="x"),
        )
    )
    assert ss._warned_widget_ids == {"w"}

    ss.clear()

    assert ss._pending_resync == set()
    assert ss._unregistered_client_ids == set()
    # A widget that registers again after a cache clear warns again.
    assert ss._warned_widget_ids == set()


# endregion Client value boundary

# region Rendered widgets


def _registered(*metadata: WidgetMetadata) -> SessionState:
    """A SessionState in which a run registered ``metadata``."""
    ss = _session_with()
    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    ):
        for widget_metadata in metadata:
            ss.register_widget(widget_metadata, None)
    return ss


def _finish_run(
    ss: SessionState,
    *registered: str,
    fragment_ids_this_run: list[str] | None = None,
    remove_stale_widgets: bool = True,
    fragments: MemoryFragmentStorage | None = None,
) -> None:
    """End a run that registered the widgets ``registered``.

    ``fragments`` holds the session's fragments once the run has ended.
    """
    ctx = MockScriptRunCtx(fragment_ids_this_run=fragment_ids_this_run)
    if fragments is not None:
        ctx.fragment_storage = fragments
    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=ctx,
    ):
        ss.on_script_finished(
            frozenset(registered), remove_stale_widgets=remove_stale_widgets
        )


def test_registration_marks_a_widget_rendered() -> None:
    """Registering adds the ID, and neither compaction nor a cache clear removes it."""
    ss = _registered(_boundary_metadata("w"))

    assert ss._new_widget_state.rendered_ids == {"w"}
    ss.on_script_will_rerun(_message())
    ss.clear()
    assert ss._new_widget_state.rendered_ids == {"w"}


def test_merging_widget_states_keeps_the_rendered_widgets() -> None:
    """``WStates.update`` copies which widgets are rendered with their metadata."""
    merged = _registered(_boundary_metadata("a"))
    other = _registered(_boundary_metadata("b"))

    merged._new_widget_state.update(other._new_widget_state)

    assert merged._new_widget_state.rendered_ids == {"a", "b"}


def test_a_full_run_forgets_the_widgets_it_did_not_register() -> None:
    """A completed full run keeps only the rendered widgets it registered."""
    ss = _registered(_boundary_metadata("shown"), _boundary_metadata("hidden"))

    _finish_run(ss, "shown")

    assert ss._new_widget_state.rendered_ids == {"shown"}


def test_a_fragment_run_forgets_only_its_own_widgets() -> None:
    """A fragment run covers its fragment's widgets, not the rest of the page."""
    ss = _registered(
        _boundary_metadata("outside"),
        _boundary_metadata("kept", fragment_id="f"),
        _boundary_metadata("hidden", fragment_id="f"),
        _boundary_metadata("other_fragment", fragment_id="g"),
    )

    fragments = MemoryFragmentStorage()
    fragments.register("f", MagicMock())
    fragments.register("g", MagicMock())

    _finish_run(ss, "kept", fragment_ids_this_run=["f"], fragments=fragments)

    assert ss._new_widget_state.rendered_ids == {"outside", "kept", "other_fragment"}


def test_a_fragment_run_forgets_the_widgets_of_nested_fragments_it_removed() -> None:
    """A parent fragment that stops calling a nested one hides its widgets too.

    The client asked only for the parent, so the nested fragment's ID is not in
    fragment_ids_this_run, but the run removed it. A dialog the parent opened
    is never removed by a fragment run and stays mounted with its widgets.
    """
    clicked = MagicMock()
    ss = _registered(
        _boundary_metadata(
            "parent_button", value_type="trigger_value", fragment_id="parent"
        ),
        _boundary_metadata(
            "child_button",
            value_type="trigger_value",
            callback=clicked,
            fragment_id="child",
        ),
        _boundary_metadata("dialog_input", fragment_id="dialog"),
        _boundary_metadata("other_input", fragment_id="other"),
    )
    fragments = MemoryFragmentStorage()
    fragments.register("parent", MagicMock())
    fragments.register("child", MagicMock(), parent_fragment_id="parent")
    fragments.register(
        "dialog",
        MagicMock(),
        parent_fragment_id="parent",
        lifetime=_FragmentLifetime.FULL_APP_SCOPED,
    )
    fragments.register("other", MagicMock())
    # The parent reruns without calling the child or opening the dialog.
    assert fragments.clear_stale_descendants("parent", frozenset()) == ["child"]

    _finish_run(
        ss, "parent_button", fragment_ids_this_run=["parent"], fragments=fragments
    )

    assert ss._new_widget_state.rendered_ids == {
        "parent_button",
        "dialog_input",
        "other_input",
    }
    # A forged click for the hidden button runs no callback.
    ss._old_state["child_button"] = False
    ss.on_script_will_rerun(
        _message(WidgetStateProto(id="child_button", trigger_value=True))
    )
    clicked.assert_not_called()
    assert "child_button" not in ss._new_widget_state.states


def test_an_interrupted_run_forgets_no_rendered_widget() -> None:
    """A run whose widget list is incomplete prunes nothing, like the states."""
    ss = _registered(_boundary_metadata("a"), _boundary_metadata("b"))

    _finish_run(ss, remove_stale_widgets=False)

    assert ss._new_widget_state.rendered_ids == {"a", "b"}


def test_client_widget_ids_never_add_a_rendered_widget() -> None:
    """A page change prunes against the client's IDs, so a forged ID stays out."""
    ss = _registered(_boundary_metadata("on_page"), _boundary_metadata("gone"))
    ss._set_widget_metadata(_boundary_metadata("forged"))

    # The page-change cleanup passes the IDs from the client's message.
    _finish_run(ss, "on_page", "forged")

    assert ss._new_widget_state.rendered_ids == {"on_page"}


def test_a_hidden_widget_stops_waiting_for_a_resync() -> None:
    """A hidden widget's pending re-sync is forgotten, and a shown widget's is kept."""
    ss = _registered(_boundary_metadata("shown"), _boundary_metadata("hidden"))
    ss._pending_resync.update({"shown", "hidden"})

    _finish_run(ss, "shown")

    assert ss._pending_resync == {"shown"}


def test_an_early_stop_prunes_rendered_widgets_and_keeps_values() -> None:
    """st.stop() before a widget forgets that it rendered, but not its value."""
    ss = _registered(_boundary_metadata("before"), _boundary_metadata("after"))
    ss._new_widget_state.set_from_value("after", "kept")

    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    ):
        ss.prune_rendered_widgets(frozenset({"before"}))

    assert ss._new_widget_state.rendered_ids == {"before"}
    assert ss["after"] == "kept"


def test_a_change_for_a_widget_the_run_hid_is_refused(
    refusal_logs: list[str],
) -> None:
    """A run that stops rendering a widget refuses its next change, at debug level."""
    callback = MagicMock()
    ss = _registered(
        _boundary_metadata("hidden", callback=callback),
        _boundary_metadata("hidden_button", value_type="trigger_value"),
    )
    _finish_run(ss)
    ss._old_state.update({"hidden": "previous", "hidden_button": False})

    ss.on_script_will_rerun(
        _message(
            WidgetStateProto(id="hidden", string_value="new"),
            WidgetStateProto(id="hidden_button", trigger_value=True),
        )
    )

    callback.assert_not_called()
    assert ss["hidden"] == "previous"
    assert ss["hidden_button"] is False
    assert "hidden" not in ss._new_widget_state.states
    assert "hidden_button" not in ss._new_widget_state.states
    # Nothing to correct in the browser, which removed it.
    assert ss._pending_resync == set()
    assert refusal_logs == []
    assert "hidden" not in ss._warned_widget_ids


def test_an_unchanged_value_for_a_hidden_widget_passes() -> None:
    """The browser resends values for widgets it still shows, unchanged."""
    ss = _registered(_boundary_metadata("hidden"))
    _finish_run(ss)
    ss._old_state["hidden"] = "same"

    ss.on_script_will_rerun(
        _message(WidgetStateProto(id="hidden", string_value="same"))
    )

    assert "hidden" in ss._new_widget_state.states
    assert ss["hidden"] == "same"


def test_a_refusal_for_a_hidden_widget_is_a_warning_under_the_parity_gate(
    refusal_logs: list[str],
) -> None:
    """The e2e parity gate sees a correct browser refused as not rendered."""
    ss = _registered(_boundary_metadata("hidden"))
    _finish_run(ss)

    with patch_config_options({"global.e2eTest": True}):
        ss.on_script_will_rerun(
            _message(WidgetStateProto(id="hidden", string_value="new"))
        )

    assert len(refusal_logs) == 1
    assert "hidden (not_rendered)" in refusal_logs[0]


def test_the_run_every_hide_race_drops_the_click() -> None:
    """A fragment's auto-rerun hides a button just before its click arrives.

    The message order is replayed: the click was made on the page the browser
    still showed, but the fragment run had already removed the button.
    """
    clicked = MagicMock()
    outside_changed = MagicMock()
    ss = _registered(
        _boundary_metadata(
            "button", value_type="trigger_value", callback=clicked, fragment_id="f"
        ),
        _boundary_metadata("outside", callback=outside_changed),
    )
    _finish_run(ss, "button", "outside")
    # The run_every rerun of fragment "f" no longer renders the button.
    _finish_run(ss, fragment_ids_this_run=["f"])
    ss._old_state.update({"button": False, "outside": "old"})

    ss.on_script_will_rerun(
        _message(
            WidgetStateProto(id="button", trigger_value=True),
            WidgetStateProto(id="outside", string_value="new"),
        )
    )

    clicked.assert_not_called()
    outside_changed.assert_called_once()


def test_an_interrupted_run_keeps_accepting_the_widgets_it_did_not_reach() -> None:
    """st.rerun() before a widget registers leaves it rendered, so its change lands."""
    callback = MagicMock()
    ss = _registered(_boundary_metadata("later", callback=callback))
    _finish_run(ss, remove_stale_widgets=False)
    ss._old_state["later"] = "old"

    ss.on_script_will_rerun(_message(WidgetStateProto(id="later", string_value="new")))

    callback.assert_called_once()


def test_a_value_refused_outside_a_fragment_is_corrected_at_the_next_full_run() -> None:
    """A fragment run keeps the re-sync of a widget outside it until it registers."""
    outside = _boundary_metadata("outside")
    ss = _registered(outside)
    ss._old_state["outside"] = "previous"

    # A fragment run receives the browser's whole map, with a refused value.
    ss.on_script_will_rerun(_message(WidgetStateProto(id="outside", bool_value=True)))
    _finish_run(ss, fragment_ids_this_run=["f"])
    assert ss._pending_resync == {"outside"}

    # The next full run registers the widget and tells the browser its value.
    ss.on_script_will_rerun(
        _message(WidgetStateProto(id="outside", string_value="previous"))
    )
    with patch(
        "streamlit.runtime.state.session_state.get_script_run_ctx",
        return_value=MockScriptRunCtx(),
    ):
        result = ss.register_widget(outside, None)

    assert (result.value, result.value_changed) == ("previous", True)
    assert ss._pending_resync == set()


@patch(
    "streamlit.runtime.state.session_state.get_script_run_ctx",
    return_value=MockScriptRunCtx(),
)
def test_a_new_session_checks_its_values_at_registration_not_at_the_gate(
    _mock_ctx: MagicMock, refusal_logs: list[str]
) -> None:
    """A reconnect's widget map has no metadata yet, so nothing is rendered either.

    Its values wait for registration, which renders the widget, and a trigger
    whose widget does not register is dropped without a log line.
    """
    callback = MagicMock()
    ss = _session_with()

    with patch_config_options({"global.e2eTest": True}):
        ss.on_script_will_rerun(
            _message(
                WidgetStateProto(id="w", string_value="restored"),
                WidgetStateProto(id="button", trigger_value=True),
            )
        )
        result = ss.register_widget(_boundary_metadata("w", callback=callback), None)
        ss.on_script_finished(frozenset({"w"}))

    assert result.value == "restored"
    assert ss._new_widget_state.rendered_ids == {"w"}
    assert "button" not in ss._new_widget_state.states
    callback.assert_not_called()
    assert refusal_logs == []
    assert ss._warned_widget_ids == set()


# endregion Rendered widgets


def test_dispatch_trigger_callbacks_handles_missing_metadata_key_error() -> None:
    """Missing widget metadata during JSON trigger deserialization skips callbacks cleanly."""
    called: list[str] = []
    ss = SessionState()
    wid = "w-trig-no-meta"
    ws = WidgetStateProto(id=wid)
    ws.json_trigger_value = json.dumps({"event": "submit"})
    ss._new_widget_state.set_widget_from_proto(ws)
    metadata = WidgetMetadata(
        id=wid,
        deserializer=lambda s: json.loads(s) if s else None,
        serializer=lambda v: v,
        value_type="json_trigger_value",
        callbacks={"submit": lambda: called.append("submit")},
    )

    ss._dispatch_trigger_callbacks(_CallbackRerunVotes(), wid, metadata, (), {})

    assert called == []


def test_dispatch_json_change_callbacks_noops_without_callbacks() -> None:
    """``_dispatch_json_change_callbacks`` returns immediately when no callbacks exist."""
    ss = SessionState()
    ss._old_state["w-json-no-cb"] = {"removed_key": 1}
    metadata = WidgetMetadata(
        id="w-json-no-cb",
        deserializer=lambda s: s,
        serializer=lambda v: v,
        value_type="json_value",
        callbacks=None,
    )
    votes = _CallbackRerunVotes()

    ss._dispatch_json_change_callbacks(votes, "w-json-no-cb", metadata, (), {})

    assert votes.pending_reruns == []
    assert votes.wants_interaction_default is False


def test_call_callbacks_skips_changed_widget_id_without_metadata() -> None:
    """``_call_callbacks`` skips changed widget IDs that have no ``widget_metadata`` entry."""
    called: list[str] = []
    ss = _session_with(
        _boundary_metadata("known", callback=lambda: called.append("known")),
        old_state={"known": "old"},
    )
    ss._new_widget_state.set_from_value("known", "new")

    ss._call_callbacks(["missing_metadata", "known"])

    assert called == ["known"]


@pytest.mark.parametrize(
    "preexisting_value",
    [None, "already_deserialized"],
    ids=["absent", "already_value"],
)
def test_check_unregistered_client_value_returns_false_when_not_serialized(
    preexisting_value: str | None,
) -> None:
    """``_check_unregistered_client_value`` returns False unless state is Serialized."""
    deserializer = MagicMock(side_effect=lambda v: "default" if v is None else v)
    metadata: WidgetMetadata[str] = WidgetMetadata(
        id="w-unreg",
        deserializer=deserializer,
        serializer=lambda v: v,
        value_type="string_value",
    )
    ss = SessionState()
    if preexisting_value is not None:
        ss._new_widget_state.set_from_value(metadata.id, preexisting_value)

    refused = ss._check_unregistered_client_value(metadata, user_key=None)

    assert refused is False
    deserializer.assert_not_called()
    if preexisting_value is None:
        assert metadata.id not in ss._new_widget_state.states
    else:
        assert ss._new_widget_state.states[metadata.id] == Value(preexisting_value)


def test_url_param_matches_rejects_empty_param_for_non_clearable_widget() -> None:
    """Non-clearable disabled bound widgets reject empty URL params and rewrite them."""
    ss = SessionState()
    ss.query_params.populate_from_query_string("k=")
    non_clearable: WidgetMetadata[str] = WidgetMetadata(
        id="w-non-clearable",
        deserializer=lambda v: "default" if v is None else v,
        serializer=lambda v: v,
        value_type="string_value",
        disabled=True,
        bind="query-params",
        clearable=False,
    )
    clearable = replace(non_clearable, id="w-clearable", clearable=True)

    # Non-clearable widgets reject an empty URL param even when their serialized value is "".
    assert ss._url_param_matches(non_clearable, "k", "") is False
    assert ss._url_param_matches(clearable, "k", "") is True

    ss._correct_disabled_param(non_clearable, "k", "kept")

    assert ss.query_params.get("k") == "kept"


@pytest.mark.parametrize(
    ("query_string", "value_type", "default", "held", "expected_param"),
    [
        ("k=notanumber", "double_value", 0.0, 3.5, "3.5"),
        ("k=notabool", "bool_value", False, True, "true"),
    ],
    ids=["unparseable_double", "unparseable_bool"],
)
def test_correct_disabled_param_rewrites_unparseable_url_param(
    query_string: str,
    value_type: ValueFieldName,
    default: Any,
    held: Any,
    expected_param: str,
) -> None:
    """``_correct_disabled_param`` rewrites unparseable URL params to the held value."""
    ss = SessionState()
    ss.query_params.populate_from_query_string(query_string)
    metadata: WidgetMetadata[Any] = WidgetMetadata(
        id="w-disabled-parse",
        deserializer=lambda v: default if v is None else v,
        serializer=lambda v: v,
        value_type=value_type,
        disabled=True,
        bind="query-params",
        clearable=False,
    )

    assert ss._url_param_matches(metadata, "k", held) is False

    ss._correct_disabled_param(metadata, "k", held)

    assert ss.query_params.get("k") == expected_param


def test_correct_disabled_param_keeps_url_when_serializer_raises() -> None:
    """A held value the serializer cannot format leaves the URL parameter as is."""
    ss = SessionState()
    ss.query_params.populate_from_query_string("k=from_url")
    labels = {"a": "A"}
    metadata: WidgetMetadata[str] = WidgetMetadata(
        id="w-dropped-option",
        deserializer=lambda v: "a" if v is None else v,
        serializer=lambda v: labels[v],
        value_type="string_value",
        disabled=True,
        bind="query-params",
    )

    ss._correct_disabled_param(metadata, "k", "dropped")

    assert ss.query_params.get("k") == "from_url"


@patch(
    "streamlit.runtime.state.session_state.get_script_run_ctx",
    return_value=MockScriptRunCtx(),
)
def test_register_widget_preserves_incoming_wire_labels_when_serializer_reads_mutable_state(
    _mock_ctx: MagicMock,
) -> None:
    """Cached client values keep their incoming wire labels across state changes."""
    lang = "en"
    labels = {
        "en": {"A": "apple", "B": "orange"},
        "es": {"A": "manzana", "B": "naranja"},
    }
    single_meta = WidgetMetadata(
        id="w-single",
        deserializer=lambda v: "A" if v in {None, "apple", "manzana"} else "B",
        serializer=lambda v: labels[lang][v],
        value_type="string_value",
        formatted_options=["apple", "orange"],
    )
    array_meta = WidgetMetadata(
        id="w-array",
        deserializer=lambda v: (
            ["A"]
            if v is None
            else ["A" if x in {"apple", "manzana"} else "B" for x in v]
        ),
        serializer=lambda v: [labels[lang][x] for x in v],
        value_type="string_array_value",
    )
    ss = _session_with(
        single_meta, array_meta, old_state={"w-single": "A", "w-array": ["A"]}
    )

    ss.on_script_will_rerun(
        _message(
            WidgetStateProto(id="w-single", string_value="apple"),
            WidgetStateProto(
                id="w-array", string_array_value=StringArrayProto(data=["apple"])
            ),
        )
    )

    # Simulate a callback or earlier widget switching the locale before
    # register_widget runs: the previous serializer would now return Spanish,
    # but incoming_serialized_value(s) must still reflect the English wire data.
    lang = "es"
    single_res = ss.register_widget(single_meta, "single")
    array_res = ss.register_widget(array_meta, "array")

    assert single_res.incoming_serialized_value == "apple"
    assert array_res.incoming_serialized_values == ["apple"]

    # Mutating a cached list in place must still be reflected by get_serialized.
    ss._new_widget_state["w-array"].append("B")
    serialized = ss._new_widget_state.get_serialized("w-array")
    assert serialized is not None
    assert list(serialized.string_array_value.data) == ["manzana", "naranja"]


def test_wstates_cache_value_copies_label_wire_proto() -> None:
    """Only label wire protos are copied; large string/bytes payloads are not retained."""
    ws = WStates()
    ws.set_widget_metadata(
        WidgetMetadata(
            id="w-label",
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="string_value",
            formatted_options=["apple", "orange"],
        )
    )
    incoming = WidgetStateProto(id="w-label", string_value="apple")
    ws.cache_value("w-label", "A", incoming)

    cached = ws.get_incoming_serialized("w-label")
    assert cached is not None
    assert cached is not incoming
    assert cached.string_value == "apple"

    # string_array_value and empty protos are also copied and retained.
    array_proto = WidgetStateProto(
        id="w-array", string_array_value=StringArrayProto(data=["apple"])
    )
    ws.cache_value("w-array", ["A"], array_proto)
    cached_array = ws.get_incoming_serialized("w-array")
    assert cached_array is not None
    assert cached_array is not array_proto
    assert list(cached_array.string_array_value.data) == ["apple"]

    empty_proto = WidgetStateProto(id="w-empty")
    ws.cache_value("w-empty", None, empty_proto)
    cached_empty = ws.get_incoming_serialized("w-empty")
    assert cached_empty is not None
    assert cached_empty is not empty_proto
    assert cached_empty.WhichOneof("value") is None

    # Non-option string_value widgets (such as st.data_editor and st.text_area)
    # do not retain a copy of their potentially large payload.
    ws.set_widget_metadata(
        WidgetMetadata(
            id="w-editor",
            deserializer=lambda v: v,
            serializer=lambda v: v,
            value_type="string_value",
        )
    )
    editor_proto = WidgetStateProto(id="w-editor", string_value='{"edited_rows":{}}')
    ws.cache_value("w-editor", {"edited_rows": {}}, editor_proto)
    editor_state = ws.states["w-editor"]
    assert isinstance(editor_state, Value)
    assert editor_state.wire_proto is None

    # Non-label protos (such as large bytes payloads) are not retained.
    bytes_proto = WidgetStateProto(id="w-bytes", bytes_value=b"payload")
    ws.cache_value("w-bytes", b"payload", bytes_proto)
    cached_state = ws.states["w-bytes"]
    assert isinstance(cached_state, Value)
    assert cached_state.wire_proto is None
