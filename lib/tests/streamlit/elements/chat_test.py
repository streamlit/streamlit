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

"""chat input and message unit tests."""

import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from parameterized import parameterized

import streamlit as st
from streamlit import config
from streamlit.elements.widgets.chat import (
    ChatInputSerde,
    ChatInputValue,
    _pop_audio_file,
    _pop_upload_files,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidHeightError,
    StreamlitInvalidLayoutContextError,
    StreamlitInvalidWidthError,
    StreamlitMissingRequiredParameterError,
    StreamlitValueError,
)
from streamlit.proto.Block_pb2 import Block as BlockProto
from streamlit.proto.ChatInput_pb2 import ChatInput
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
    UploadedFileInfo as UploadedFileInfoProto,
)
from streamlit.proto.RootContainer_pb2 import RootContainer as RootContainerProto
from streamlit.proto.WidgetStates_pb2 import WidgetState
from streamlit.runtime.state.common import WidgetMetadata
from streamlit.runtime.state.widget_checks import Violation, check_client_value
from streamlit.runtime.uploaded_file_manager import (
    UploadedFile,
    UploadedFileRec,
)
from streamlit.type_util import is_custom_dict
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.elements.layout_test_utils import (
    HeightConfigFields,
    WidthConfigFields,
)


class ChatTest(DeltaGeneratorTestCase):
    """Test ability to marshall ChatInput and ChatMessage protos."""

    def test_label_required(self):
        """Test that label is required"""
        with pytest.raises(TypeError):
            st.chat_message()

    def test_nesting_is_allowed(self):
        """Test that it is allowed to be nested."""
        with st.chat_message("user"), st.chat_message("assistant"):
            st.write("hello")

    @parameterized.expand(
        [
            ("user", {"name": "user", "avatar": "user"}),
            ("assistant", {"name": "assistant", "avatar": "assistant"}),
            ("ai", {"name": "ai", "avatar": "assistant"}),
            ("human", {"name": "human", "avatar": "user"}),
        ]
    )
    def test_message_name(self, message_name, expected):
        """Test that message's name param maps to the correct value and avatar."""
        message = st.chat_message(message_name)

        with message:
            pass

        message_block = self.get_delta_from_queue()

        assert message_block.add_block.chat_message.name == expected["name"]
        assert message_block.add_block.chat_message.avatar == expected["avatar"]
        assert (
            message_block.add_block.chat_message.avatar_type
            == BlockProto.ChatMessage.AvatarType.ICON
        )

    @parameterized.expand(
        [
            ("👋", {"avatar": "👋", "type": BlockProto.ChatMessage.AvatarType.EMOJI}),
            (
                "http://not.a.real.url",
                {
                    "avatar": "http://not.a.real.url",
                    "type": BlockProto.ChatMessage.AvatarType.IMAGE,
                },
            ),
        ]
    )
    def test_non_str_avatar_type(self, avatar, expected):
        """Test that it is possible to set an emoji and an image as avatar."""
        message = st.chat_message("test", avatar=avatar)

        with message:
            pass

        message_block = self.get_delta_from_queue()

        assert message_block.add_block.chat_message.name == "test"
        assert message_block.add_block.chat_message.avatar == expected["avatar"]
        assert message_block.add_block.chat_message.avatar_type == expected["type"]

    def test_throws_invalid_avatar_exception(self):
        """Test that chat_message throws an StreamlitAPIException on invalid avatar input."""
        with pytest.raises(StreamlitAPIException):
            st.chat_message("user", avatar="FOOO")

    def test_chat_input(self):
        """Test that it can be called."""
        st.chat_input("Placeholder")

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.placeholder == "Placeholder"
        assert c.default == ""
        assert c.value == ""
        assert not c.set_value
        assert c.max_chars == 0
        assert not c.disabled

    def test_chat_input_disabled(self):
        """Test that it sets disabled correctly."""
        st.chat_input("Placeholder", disabled=True)

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.placeholder == "Placeholder"
        assert c.default == ""
        assert c.value == ""
        assert not c.set_value
        assert c.max_chars == 0
        assert c.disabled

    def test_chat_input_max_chars(self):
        """Test that it sets max chars correctly."""
        st.chat_input("Placeholder", max_chars=100)

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.placeholder == "Placeholder"
        assert c.default == ""
        assert c.value == ""
        assert not c.set_value
        assert c.max_chars == 100
        assert c.accept_file == ChatInput.AcceptFile.NONE
        assert not c.disabled
        assert c.file_type == []

    def test_chat_not_allowed_in_form(self):
        """Test that it disallows being called in a form."""
        with pytest.raises(
            StreamlitInvalidLayoutContextError,
            match=r"`st.chat_input\(\)` can't be used in a `st.form\(\)`",
        ):
            st.form("Form Key").chat_input()

    @parameterized.expand(
        [
            lambda: st.columns(2)[0],
            lambda: st.tabs(["Tab1", "Tab2"])[0],
            lambda: st.expander("Expand Me"),
            lambda: st.chat_message("user"),
            lambda: st.sidebar,
            lambda: st.container(),
        ]
    )
    def test_chat_selects_inline_postion(self, container_call):
        """Test that it selects inline position when nested in any of layout containers."""
        container_call().chat_input()

        message = self.get_message_from_queue()
        assert message.metadata.delta_path[0] != RootContainerProto.BOTTOM
        assert (
            message.delta.new_element.chat_input.is_auto_positioned_at_bottom is False
        )

    @parameterized.expand(
        [
            lambda: st,
            lambda: st._main,
        ]
    )
    def test_chat_selects_bottom_position(self, container_call):
        """Test that it selects bottom position when called in the main dg."""
        container_call().chat_input()

        message = self.get_message_from_queue()
        assert message.metadata.delta_path[0] == RootContainerProto.BOTTOM
        assert message.delta.new_element.chat_input.is_auto_positioned_at_bottom is True

    @parameterized.expand(
        [
            ("context_manager", True),
            ("method_call", False),
        ]
    )
    def test_chat_input_in_explicit_bottom_is_not_auto_positioned(
        self, _name: str, use_context_manager: bool
    ) -> None:
        """Test that explicit bottom placement is not automatic positioning."""
        if use_context_manager:
            with st.bottom:
                st.chat_input()
        else:
            st.bottom.chat_input()

        message = self.get_message_from_queue()
        assert message.metadata.delta_path[0] == RootContainerProto.BOTTOM
        assert (
            message.delta.new_element.chat_input.is_auto_positioned_at_bottom is False
        )

    def test_supports_programmatic_value_assignment(self):
        """Test that it supports programmatically setting the value in session state."""
        st.session_state.my_key = "Foo"
        st.chat_input(key="my_key")

        assert st.session_state.my_key is None

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.default == ""
        assert c.value == "Foo"
        assert c.set_value is True

    def test_rejects_non_str_programmatic_value_assignment(self):
        """Non-str session-state values must not trigger set_value."""
        st.session_state.my_key = ChatInputValue(text="Foo", files=[])
        st.chat_input(key="my_key")

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.set_value is False
        assert c.value == ""

    def test_chat_input_cached_widget_replay_warning(self):
        """Test that a warning is shown when this widget is used inside a cached function."""
        st.cache_data(lambda: st.chat_input("the label"))()

        # The widget itself is still created, so we need to go back one element more:
        el = self.get_delta_from_queue(-3).new_element.exception
        assert el.type == "CachedWidgetWarning"
        assert el.is_warning

    @parameterized.expand(
        [
            (False, ChatInput.AcceptFile.NONE),
            (True, ChatInput.AcceptFile.SINGLE),
            ("multiple", ChatInput.AcceptFile.MULTIPLE),
        ]
    )
    def test_chat_input_accept_file(self, accept_file, expected):
        st.chat_input(accept_file=accept_file)
        c = self.get_delta_from_queue().new_element.chat_input
        assert c.accept_file == expected

    def test_chat_input_invalid_accept_file(self):
        with pytest.raises(StreamlitValueError) as ex:
            st.chat_input(accept_file="invalid")

        assert (
            str(ex.value)
            == "Invalid `accept_file` value. Supported values: True, False, 'multiple', 'directory'. Got 'invalid'."
        )

    def test_file_type(self):
        """Test that it can be called using string(s) for type parameter."""
        st.chat_input(file_type="png")
        c = self.get_delta_from_queue().new_element.chat_input
        assert c.file_type == [".png"]

    @patch("streamlit.elements.widgets.chat.ChatInputSerde.deserialize")
    def test_multiple_files(self, deserialize_patch):
        rec0 = UploadedFileRec("file0", "name0", "type", b"123")
        rec1 = UploadedFileRec("file1", "name1", "type", b"456")

        uploaded_files = [
            UploadedFile(
                rec0, FileURLsProto(file_id="file0", delete_url="d0", upload_url="u0")
            ),
            UploadedFile(
                rec1, FileURLsProto(file_id="file1", delete_url="d1", upload_url="u1")
            ),
        ]

        deserialize_patch.return_value = ChatInputValue(
            text="placeholder", files=uploaded_files, _include_files=True
        )

        return_val = st.chat_input(accept_file="multiple")

        assert return_val.files == uploaded_files
        for actual, expected in zip(return_val.files, uploaded_files, strict=False):
            assert actual.name == expected.name
            assert actual.type == expected.type
            assert actual.size == expected.size
            assert actual.getvalue() == expected.getvalue()

    @patch("streamlit.elements.widgets.chat.ChatInputSerde.deserialize")
    def test_unique_uploaded_file_instance(self, deserialize_patch):
        """We should get a unique UploadedFile instance each time we access
        the chat_input widget."""

        # Patch UploadFileManager to return two files
        rec0 = UploadedFileRec("file0", "name0", "type", b"123")
        rec1 = UploadedFileRec("file1", "name1", "type", b"456")

        uploaded_files = [
            UploadedFile(
                rec0, FileURLsProto(file_id="file0", delete_url="d0", upload_url="u0")
            ),
            UploadedFile(
                rec1, FileURLsProto(file_id="file1", delete_url="d1", upload_url="u1")
            ),
        ]

        deserialize_patch.return_value = ChatInputValue(
            text="placeholder", files=uploaded_files, _include_files=True
        )

        # These file_uploaders have different labels so that we don't cause
        # a DuplicateKey error - but because we're patching the get_files
        # function, both file_uploaders will refer to the same files.
        file0 = st.chat_input(key="key0", accept_file=True).files[0]
        file1 = st.chat_input(key="key1", accept_file=True).files[0]

        assert id(file0) != id(file1)

        # Seeking in one instance should not impact the position in the other.
        file0.seek(2)
        assert file0.read() == b"3"
        assert file1.read() == b"123"

    @patch("streamlit.elements.widgets.chat.ChatInputSerde.deserialize")
    def test_chat_input_value_is_custom_dict(self, deserialize_patch):
        """Test that ChatInputValue is a custom dict."""
        files = [
            UploadedFile(
                UploadedFileRec("file0", "name0", "type", b"123"),
                FileURLsProto(file_id="file0", delete_url="d0", upload_url="u0"),
            ),
        ]
        deserialize_patch.return_value = ChatInputValue(text="placeholder", files=files)

        value = st.chat_input("Placeholder", accept_file=True)
        assert is_custom_dict(value)

        value = st.chat_input("Placeholder", accept_file="multiple")
        assert is_custom_dict(value)

    def test_chat_message_width_config_default(self):
        """Test that default width is 'stretch' for chat_message."""
        with st.chat_message("user"):
            pass

        message_block = self.get_delta_from_queue()
        assert (
            message_block.add_block.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert message_block.add_block.width_config.use_stretch

    def test_chat_message_width_config_pixel(self):
        """Test that pixel width works properly for chat_message."""
        with st.chat_message("user", width=300):
            pass

        message_block = self.get_delta_from_queue()
        assert (
            message_block.add_block.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert message_block.add_block.width_config.pixel_width == 300

    def test_chat_message_width_config_content(self):
        """Test that 'content' width works properly for chat_message."""
        with st.chat_message("user", width="content"):
            pass

        message_block = self.get_delta_from_queue()
        assert (
            message_block.add_block.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_CONTENT.value
        )
        assert message_block.add_block.width_config.use_content

    def test_chat_message_width_config_stretch(self):
        """Test that 'stretch' width works properly for chat_message."""
        with st.chat_message("user", width="stretch"):
            pass

        message_block = self.get_delta_from_queue()
        assert (
            message_block.add_block.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert message_block.add_block.width_config.use_stretch

    @parameterized.expand(
        [
            "invalid",
            -100,
            0,
            100.5,
            None,
        ]
    )
    def test_chat_message_invalid_width(self, width):
        """Test that invalid width values raise exceptions for chat_message."""
        with pytest.raises(StreamlitInvalidWidthError):
            st.chat_message("user", width=width)

    def test_chat_input_width_config_default(self):
        """Test that default width is 'stretch' for chat_input."""
        st.chat_input("Placeholder")

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert c.width_config.use_stretch

    def test_chat_input_width_config_pixel(self):
        """Test that pixel width works properly for chat_input."""
        st.chat_input("Placeholder", width=300)

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert c.width_config.pixel_width == 300

    def test_chat_input_width_config_stretch(self):
        """Test that 'stretch' width works properly for chat_input."""
        st.chat_input("Placeholder", width="stretch")

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert c.width_config.use_stretch

    @parameterized.expand(
        [
            "invalid",
            "content",
            -100,
            0,
            100.5,
            None,
        ]
    )
    def test_chat_input_invalid_width(self, width):
        """Test that invalid width values raise exceptions for chat_input."""
        with pytest.raises(StreamlitInvalidWidthError):
            st.chat_input("Placeholder", width=width)

    def test_chat_input_height_config_default(self):
        """Test that default height is 'content' (use_content: true)."""
        st.chat_input("Placeholder")
        c = self.get_delta_from_queue().new_element
        assert c.height_config.use_content is True

    @parameterized.expand(
        [
            (200, HeightConfigFields.PIXEL_HEIGHT.value, "pixel_height", 200),
            ("stretch", HeightConfigFields.USE_STRETCH.value, "use_stretch", True),
            ("content", HeightConfigFields.USE_CONTENT.value, "use_content", True),
        ]
    )
    def test_chat_input_height_config(
        self, height, expected_spec: str, expected_field: str, expected_value
    ):
        """Test that height parameter sets the correct height_config."""
        st.chat_input("Placeholder", height=height)
        c = self.get_delta_from_queue().new_element
        assert c.height_config.WhichOneof("height_spec") == expected_spec
        assert getattr(c.height_config, expected_field) == expected_value

    @parameterized.expand(
        [
            "invalid",
            -100,
            0,
            100.5,
        ]
    )
    def test_chat_input_invalid_height(self, height):
        """Test that invalid height values raise exceptions for chat_input."""
        with pytest.raises(StreamlitInvalidHeightError):
            st.chat_input("Placeholder", height=height)

    @parameterized.expand(
        [
            (
                "accept_file",
                True,
                "multiple",
            ),
            (
                "file_type",
                ["txt"],
                ["csv"],
            ),
            (
                "max_chars",
                100,
                200,
            ),
            (
                "max_upload_size",
                100,
                200,
            ),
        ]
    )
    def test_whitelisted_stable_key_kwargs(
        self, kwarg_name: str, value1: object, value2: object
    ) -> None:
        """Test that the widget ID changes when a whitelisted kwarg changes even when the key is provided."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            base_kwargs = {
                "placeholder": "Label 1",
                "key": "chat_input_key",
                # Keep other whitelisted params stable depending on the tested kwarg
                "accept_file": True,
                "file_type": ["txt"],
                "max_chars": 100,
            }
            base_kwargs[kwarg_name] = value1

            st.chat_input(**base_kwargs)
            c1 = self.get_delta_from_queue().new_element.chat_input
            id1 = c1.id

            base_kwargs[kwarg_name] = value2
            st.chat_input(**base_kwargs)
            c2 = self.get_delta_from_queue().new_element.chat_input
            id2 = c2.id
            assert id1 != id2

    def test_stable_id_with_key(self):
        """Test that the widget ID is stable when a stable key is provided and only non-whitelisted kwargs change."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            # First render with certain params (keep whitelisted kwargs stable)
            st.chat_input(
                placeholder="Label 1",
                key="chat_input_key",
                disabled=False,
                width="stretch",
                on_submit=lambda: None,
                args=("arg1", "arg2"),
                kwargs={"kwarg1": "kwarg1"},
                # Whitelisted kwargs (keep stable):
                accept_file=True,
                file_type=["txt"],
                max_chars=100,
            )
            c1 = self.get_delta_from_queue().new_element.chat_input
            id1 = c1.id

            # Second render with different non-whitelisted params but same key
            st.chat_input(
                placeholder="Label 2",
                key="chat_input_key",
                disabled=True,
                width=300,
                on_submit=lambda: None,
                args=("arg_1", "arg_2"),
                kwargs={"kwarg_1": "kwarg_1"},
                # Keep whitelisted the same to ensure ID stability
                accept_file=True,
                file_type=["txt"],
                max_chars=100,
            )
            c2 = self.get_delta_from_queue().new_element.chat_input
            id2 = c2.id
            assert id1 == id2

    def test_just_label(self):
        """Test st.chat_input with just a label."""
        st.chat_input("the label")

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.placeholder == "the label"
        assert not c.disabled
        assert c.max_chars == 0

    def test_just_disabled(self):
        """Test st.chat_input with disabled=True."""
        st.chat_input("the label", disabled=True)

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.placeholder == "the label"
        assert c.disabled

    def test_max_chars(self):
        """Test st.chat_input with max_chars set."""
        st.chat_input("the label", max_chars=10)

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.placeholder == "the label"
        assert c.max_chars == 10

    def test_max_upload_size_default(self):
        """Test that chat_input uses the configuration value by default for max upload size."""
        st.chat_input("the label")

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.max_upload_size_mb == config.get_option("server.maxUploadSize")

    def test_max_upload_size_override(self):
        """Test that a per-widget max_upload_size overrides the configuration value for chat_input."""
        st.chat_input("the label", max_upload_size=321, accept_file="multiple")

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.max_upload_size_mb == 321

    @parameterized.expand(
        [
            ("zero", 0),
            ("negative", -1),
            ("float", 1.5),
            ("string", "10"),
            ("true", True),
        ]
    )
    def test_max_upload_size_invalid(self, _: str, max_upload_size: object) -> None:
        """Test that invalid max_upload_size values raise an exception for chat_input."""
        with pytest.raises(StreamlitValueError) as exc:
            st.chat_input("the label", max_upload_size=max_upload_size)
        assert "a positive integer" in str(exc.value)

    def test_accept_file_single(self):
        """Test st.chat_input with accept_file=True."""
        st.chat_input("the label", accept_file=True, file_type=["txt", "csv"])

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.placeholder == "the label"
        assert c.accept_file == ChatInput.AcceptFile.SINGLE
        assert c.file_type == [".txt", ".csv"]

    def test_accept_file_multiple(self):
        """Test st.chat_input with accept_file='multiple'."""
        st.chat_input("the label", accept_file="multiple", file_type=["txt"])

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.placeholder == "the label"
        assert c.accept_file == ChatInput.AcceptFile.MULTIPLE
        assert c.file_type == [".txt"]

    def test_accept_file_directory(self):
        """Test st.chat_input with accept_file='directory'."""
        st.chat_input(
            "the label", accept_file="directory", file_type=["py", "md", "txt"]
        )

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.placeholder == "the label"
        assert c.accept_file == ChatInput.AcceptFile.DIRECTORY
        assert c.file_type == [".py", ".md", ".txt"]

    def test_directory_upload_with_no_file_type(self):
        """Test directory upload without file type restrictions."""
        st.chat_input("Upload any directory", accept_file="directory")

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.accept_file == ChatInput.AcceptFile.DIRECTORY
        assert c.file_type == []  # No restrictions

    def test_directory_upload_with_width(self):
        """Test directory upload with width parameter."""
        st.chat_input("Directory chat", accept_file="directory", width=400)

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.accept_file == ChatInput.AcceptFile.DIRECTORY

    def test_directory_upload_disabled(self):
        """Test disabled directory upload."""
        st.chat_input("Disabled directory", accept_file="directory", disabled=True)

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.accept_file == ChatInput.AcceptFile.DIRECTORY
        assert c.disabled

    def test_directory_upload_with_max_chars(self):
        """Test directory upload with character limit."""
        st.chat_input("Limited text", accept_file="directory", max_chars=100)

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.accept_file == ChatInput.AcceptFile.DIRECTORY
        assert c.max_chars == 100

    def test_accept_file_invalid_value(self):
        """Test that invalid accept_file values raise an error."""
        with pytest.raises(StreamlitValueError) as cm:
            st.chat_input("the label", accept_file="invalid")

        assert "Invalid `accept_file` value" in str(cm.value)

    def test_directory_upload_with_callback(self):
        """Test directory upload with on_submit callback."""

        def callback():
            pass

        st.chat_input(
            "Directory with callback", accept_file="directory", on_submit=callback
        )

        c = self.get_delta_from_queue().new_element.chat_input
        assert c.accept_file == ChatInput.AcceptFile.DIRECTORY

    def test_file_type_normalization_for_directory(self):
        """Test that file types are properly normalized for directory upload."""
        # Test with various file type formats
        st.chat_input("Directory", accept_file="directory", file_type=".txt")
        c1 = self.get_delta_from_queue().new_element.chat_input
        assert c1.file_type == [".txt"]

        st.chat_input(
            "Directory", accept_file="directory", file_type=["py", ".md", "txt"]
        )
        c2 = self.get_delta_from_queue().new_element.chat_input
        assert c2.file_type == [".py", ".md", ".txt"]

    @patch("streamlit.elements.widgets.chat.ChatInputSerde.deserialize")
    def test_audio_file(self, deserialize_patch):
        """Test that audio file is properly handled by ChatInputValue."""
        rec = UploadedFileRec("audio0", "recording.wav", "audio/wav", b"audio data")

        audio_file = UploadedFile(
            rec, FileURLsProto(file_id="audio0", delete_url="d0", upload_url="u0")
        )

        deserialize_patch.return_value = ChatInputValue(
            text="",
            files=[],
            audio=audio_file,
            _include_files=True,
            _include_audio=True,
        )

        return_val = st.chat_input(accept_file="multiple", accept_audio=True)

        assert return_val.audio == audio_file
        assert return_val.audio.name == "recording.wav"
        assert return_val.audio.type == "audio/wav"
        assert return_val.audio.getvalue() == b"audio data"

    @patch("streamlit.elements.widgets.chat.ChatInputSerde.deserialize")
    def test_audio_file_none(self, deserialize_patch):
        """Test that ChatInputValue handles None audio file correctly."""
        deserialize_patch.return_value = ChatInputValue(
            text="hello", files=[], audio=None, _include_files=True, _include_audio=True
        )

        return_val = st.chat_input(accept_file="multiple", accept_audio=True)

        assert return_val.audio is None
        assert return_val.text == "hello"

    @patch("streamlit.elements.widgets.chat.ChatInputSerde.deserialize")
    def test_chat_input_value_with_audio(self, deserialize_patch):
        """Test ChatInputValue dict-like interface with audio field."""
        rec = UploadedFileRec("audio0", "recording.wav", "audio/wav", b"audio data")
        audio_file = UploadedFile(
            rec, FileURLsProto(file_id="audio0", delete_url="d0", upload_url="u0")
        )

        deserialize_patch.return_value = ChatInputValue(
            text="test",
            files=[],
            audio=audio_file,
            _include_files=True,
            _include_audio=True,
        )

        return_val = st.chat_input(accept_file="multiple", accept_audio=True)

        # Test dict-like access
        assert return_val["audio"] == audio_file
        assert return_val["text"] == "test"
        assert "audio" in return_val
        assert len(return_val) == 3  # text, files, audio

        # Test to_dict
        as_dict = return_val.to_dict()
        assert as_dict["audio"] == audio_file
        assert as_dict["text"] == "test"
        assert as_dict["files"] == []

    def test_chat_input_accept_audio_false(self):
        """Test that accept_audio=False correctly sets the proto field."""
        st.chat_input(accept_audio=False)
        c = self.get_delta_from_queue().new_element.chat_input
        assert c.accept_audio is False

    def test_chat_input_accept_audio_true(self):
        """Test that accept_audio=True correctly sets the proto field."""
        st.chat_input(accept_audio=True)
        c = self.get_delta_from_queue().new_element.chat_input
        assert c.accept_audio is True

    def test_chat_input_audio_sample_rate_default(self):
        """Test that audio_sample_rate defaults to 16000."""
        st.chat_input(accept_audio=True)
        c = self.get_delta_from_queue().new_element.chat_input
        assert c.audio_sample_rate == 16000

    @parameterized.expand(
        [
            (8000,),
            (16000,),
            (48000,),
        ]
    )
    def test_chat_input_audio_sample_rate_valid(self, sample_rate: int):
        """Test that valid audio_sample_rate values are set correctly."""
        st.chat_input(accept_audio=True, audio_sample_rate=sample_rate)
        c = self.get_delta_from_queue().new_element.chat_input
        assert c.audio_sample_rate == sample_rate

    def test_chat_input_audio_sample_rate_none(self):
        """Test that audio_sample_rate=None is handled correctly."""
        st.chat_input(accept_audio=True, audio_sample_rate=None)
        c = self.get_delta_from_queue().new_element.chat_input
        assert c.HasField("audio_sample_rate") is False

    def test_chat_input_audio_sample_rate_invalid(self):
        """Test that invalid audio_sample_rate raises an error."""
        with pytest.raises(StreamlitValueError) as exc:
            st.chat_input(accept_audio=True, audio_sample_rate=12345)
        assert "Invalid `audio_sample_rate` value" in str(exc.value)

    @parameterized.expand(
        [
            (False, False, False, False, {"text"}),
            ("multiple", False, True, False, {"text", "files"}),
            (False, True, False, True, {"text", "audio"}),
            ("multiple", True, True, True, {"text", "files", "audio"}),
        ]
    )
    @patch("streamlit.elements.widgets.chat.ChatInputSerde.deserialize")
    def test_chat_input_value_conditional_keys(
        self,
        accept_file,
        accept_audio,
        include_files,
        include_audio,
        expected_keys,
        deserialize_patch,
    ):
        """Test that ChatInputValue only includes keys based on accept_file/accept_audio."""
        deserialize_patch.return_value = ChatInputValue(
            text="test",
            files=[],
            audio=None,
            _include_files=include_files,
            _include_audio=include_audio,
        )

        return_val = st.chat_input(accept_file=accept_file, accept_audio=accept_audio)

        # Verify expected keys are present
        assert set(return_val.keys()) == expected_keys

        # Verify text is always accessible
        assert "text" in return_val
        assert return_val["text"] == "test"
        assert return_val.text == "test"

        # Verify files key behavior
        if "files" in expected_keys:
            assert "files" in return_val
            assert return_val["files"] == []
            assert return_val.files == []
        else:
            assert "files" not in return_val
            with pytest.raises(KeyError):
                _ = return_val["files"]
            with pytest.raises(AttributeError):
                _ = return_val.files

        # Verify audio key behavior
        if "audio" in expected_keys:
            assert "audio" in return_val
            assert return_val["audio"] is None
            assert return_val.audio is None
        else:
            assert "audio" not in return_val
            with pytest.raises(KeyError):
                _ = return_val["audio"]
            with pytest.raises(AttributeError):
                _ = return_val.audio

        # Verify to_dict matches expected keys
        as_dict = return_val.to_dict()
        assert set(as_dict.keys()) == expected_keys


class ChatInputValueDictTest(DeltaGeneratorTestCase):
    """Test ChatInputValue dict-like interface methods."""

    def test_chat_input_value_setitem(self):
        """Test __setitem__ sets value in ChatInputValue."""
        value = ChatInputValue(
            text="original",
            files=[],
            audio=None,
            _include_files=True,
            _include_audio=True,
        )
        value["text"] = "modified"
        assert value.text == "modified"

    def test_chat_input_value_setitem_invalid_key(self):
        """Test __setitem__ raises KeyError for invalid keys."""
        value = ChatInputValue(text="test", files=[], _include_files=False)
        with pytest.raises(KeyError):
            value["files"] = []

    def test_chat_input_value_delitem(self):
        """Test __delitem__ removes attribute from ChatInputValue."""
        value = ChatInputValue(
            text="test", files=[], audio=None, _include_files=True, _include_audio=True
        )
        del value["text"]
        with pytest.raises(AttributeError):
            _ = value.text

    def test_chat_input_value_delitem_invalid_key(self):
        """Test __delitem__ raises KeyError for invalid keys."""
        value = ChatInputValue(text="test", files=[], _include_files=False)
        with pytest.raises(KeyError):
            del value["files"]

    def test_chat_input_value_delitem_nonexistent_attr(self):
        """Test __delitem__ raises KeyError when attribute doesn't exist."""
        value = ChatInputValue(
            text="test", files=[], audio=None, _include_files=True, _include_audio=True
        )
        # First delete the text attribute
        del value["text"]
        # Trying to delete it again should raise KeyError
        with pytest.raises(KeyError):
            del value["text"]


class ChatInputSerdeTest(DeltaGeneratorTestCase):
    """Test ChatInputSerde serialization."""

    def test_serialize_returns_proto_with_data(self):
        """Test serialize creates ChatInputValueProto with data."""
        serde = ChatInputSerde(accept_files=False, accept_audio=False)
        result = serde.serialize("test message")

        assert isinstance(result, ChatInputValueProto)
        assert result.data == "test message"

    def test_serialize_chat_input_value_uses_text(self):
        """Test serialize extracts .text from a ChatInputValue."""
        serde = ChatInputSerde(accept_files=True, accept_audio=False)
        value = ChatInputValue(
            text="structured message",
            files=[],
            _include_files=True,
            _include_audio=False,
        )
        result = serde.serialize(value)

        assert isinstance(result, ChatInputValueProto)
        assert result.data == "structured message"

    def test_serialize_with_none(self):
        """Test serialize handles None value - field is not set."""
        serde = ChatInputSerde(accept_files=False, accept_audio=False)
        result = serde.serialize(None)

        # When None is passed, the data field should not be set in the proto
        assert not result.HasField("data")

    def test_deserialize_returns_none_for_no_data(self):
        """Test deserialize returns None when no data field."""
        serde = ChatInputSerde(accept_files=False, accept_audio=False)
        result = serde.deserialize(None)

        assert result is None

    def test_deserialize_returns_string_when_no_files_or_audio(self):
        """Test deserialize returns string when accept_files and accept_audio are False."""
        serde = ChatInputSerde(accept_files=False, accept_audio=False)
        proto = ChatInputValueProto()
        proto.data = "test message"

        result = serde.deserialize(proto)

        assert result == "test message"

    @parameterized.expand(
        [
            ("past_the_limit", 4, "abcdef", False),
            ("at_the_limit", 6, "abcdef", True),
            ("no_limit", None, "abcdef", True),
            # The browser reads 0 as no limit.
            ("zero_means_no_limit", 0, "abcdef", True),
            # An emoji counts as two UTF-16 code units, as in the browser.
            ("astral_past_the_limit", 3, "😀😀", False),
            ("astral_at_the_limit", 4, "😀😀", True),
        ]
    )
    def test_validate_refuses_text_past_max_chars(
        self, _name: str, max_chars: int | None, sent: str, accepted: bool
    ) -> None:
        """Text past `max_chars` is refused, and the deserializer never cuts it."""
        serde = ChatInputSerde(max_chars=max_chars)
        value = ChatInputValueProto(data=sent)

        assert serde.deserialize(value) == sent
        violation = serde.validate(value)
        if accepted:
            assert violation is None
        else:
            assert violation == Violation("too_long", {"max_chars": max_chars})

    def test_validate_accepts_a_submission_without_text(self) -> None:
        """A submission with only files carries no text to count."""
        serde = ChatInputSerde(accept_files=True, max_chars=2)

        assert serde.validate(ChatInputValueProto()) is None
        assert serde.validate(None) is None

    @parameterized.expand(
        [
            ("no_attachment", True, True, {}, False),
            # The browser always sends the file state, empty when no file
            # uploaded, such as one it rejected.
            ("empty_file_state", True, False, {"file_state": True}, False),
            ("accepted_file", True, False, {"file": True}, True),
            ("accepted_audio", False, True, {"audio": True}, True),
            # A file or audio the widget does not accept is ignored.
            ("ignored_file", False, True, {"file": True}, False),
            ("ignored_audio", True, False, {"audio": True}, False),
        ]
    )
    def test_validate_refuses_empty_text_without_an_attachment(
        self,
        _name: str,
        accept_files: bool,
        accept_audio: bool,
        attached: dict[str, bool],
        accepted: bool,
    ) -> None:
        """The browser sends no text only with a file or audio it accepts."""
        serde = ChatInputSerde(accept_files=accept_files, accept_audio=accept_audio)
        value = ChatInputValueProto(data="")
        if attached.get("file_state"):
            value.file_uploader_state.SetInParent()
        if attached.get("file"):
            value.file_uploader_state.uploaded_file_info.add(file_id="f", name="a.txt")
        if attached.get("audio"):
            value.audio_file_info.file_id = "a"

        violation = serde.validate(value)

        if accepted:
            assert violation is None
        else:
            assert violation == Violation(
                "malformed",
                {"expected": "text, unless the message carries a file or audio"},
            )

    def test_validate_accepts_whitespace_only_text(self) -> None:
        """Text of only whitespace can be sent, as in the browser."""
        assert ChatInputSerde().validate(ChatInputValueProto(data=" \n")) is None

    def test_deserialize_keeps_text_past_max_chars_with_files(self) -> None:
        """A submission that accepts files keeps its text whole too."""
        serde = ChatInputSerde(accept_files=True, max_chars=2)

        result = serde.deserialize(ChatInputValueProto(data="abc"))

        assert isinstance(result, ChatInputValue)
        assert result.text == "abc"


class PopUploadFilesTest(DeltaGeneratorTestCase):
    """Test _pop_upload_files and _pop_audio_file functions."""

    def test_pop_upload_files_returns_empty_list_for_none(self):
        """Test _pop_upload_files returns empty list when files_value is None."""
        result = _pop_upload_files(None)
        assert isinstance(result, list)
        assert len(result) == 0

    def test_pop_upload_files_returns_empty_list_no_ctx(self):
        """Test _pop_upload_files returns empty list when no script context."""
        proto = FileUploaderStateProto()

        with patch(
            "streamlit.elements.widgets.chat.get_script_run_ctx", return_value=None
        ):
            result = _pop_upload_files(proto)
            assert len(result) == 0

    def test_pop_upload_files_returns_empty_list_for_empty_info(self) -> None:
        """Test _pop_upload_files returns empty list when proto has no file info."""
        # An empty FileUploaderStateProto exits before touching the manager.
        proto = FileUploaderStateProto()
        result = _pop_upload_files(proto)
        assert result == []

    def test_pop_upload_files_returns_files_and_removes_from_manager(self) -> None:
        """Test _pop_upload_files returns UploadedFile objects and pops from manager."""
        rec = UploadedFileRec("file42", "name42", "type", b"hello")
        self.script_run_ctx.uploaded_file_mgr.add_file(
            session_id=self.script_run_ctx.session_id, file=rec
        )

        proto = FileUploaderStateProto()
        info = proto.uploaded_file_info.add()
        info.file_id = "file42"
        info.file_urls.file_id = "file42"
        info.file_urls.upload_url = "u"
        info.file_urls.delete_url = "d"

        result = _pop_upload_files(proto)

        assert len(result) == 1
        assert result[0].file_id == "file42"
        assert result[0].name == "name42"
        assert result[0].getvalue() == b"hello"

        # Anti-regression: the file should have been removed from the manager.
        remaining = self.script_run_ctx.uploaded_file_mgr.get_files(
            session_id=self.script_run_ctx.session_id, file_ids=["file42"]
        )
        assert remaining == []

    def test_pop_upload_files_path_works_after_record_is_removed(self) -> None:
        """Test popped chat files still get a path, which is deleted at session end."""
        temp_dir = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(tempfile, "tempdir", temp_dir))
        file_mgr = self.script_run_ctx.uploaded_file_mgr
        session_id = self.script_run_ctx.session_id
        file_mgr.add_file(
            session_id=session_id,
            file=UploadedFileRec("file42", "notes.txt", "text/plain", b"hello"),
        )
        proto = FileUploaderStateProto()
        proto.uploaded_file_info.add(file_id="file42")

        [uploaded_file] = _pop_upload_files(proto)
        path = uploaded_file.path

        assert os.path.basename(path) == "notes.txt"
        assert Path(path).read_bytes() == b"hello"
        file_mgr.remove_session_files(session_id)
        assert not os.path.exists(path)

    def test_pop_upload_files_skips_missing_records(self) -> None:
        """Test _pop_upload_files skips file infos with no matching record."""
        proto = FileUploaderStateProto()
        info = proto.uploaded_file_info.add()
        info.file_id = "missing"
        info.file_urls.file_id = "missing"

        # No file is registered for "missing" so it should be filtered out.
        result = _pop_upload_files(proto)
        assert result == []

    def test_a_refused_submit_consumes_its_attachments(self) -> None:
        """A submit the boundary check refuses still removes its upload records.

        The browser never resends a submit, so nothing could read them later.
        """
        session_id = self.script_run_ctx.session_id
        file_mgr = self.script_run_ctx.uploaded_file_mgr
        file_mgr.add_file(
            session_id=session_id,
            file=UploadedFileRec("file42", "name42.txt", "text/plain", b"hello"),
        )
        serde = ChatInputSerde(accept_files=True, max_chars=2)
        metadata = WidgetMetadata(
            id="chat",
            deserializer=serde.deserialize,
            serializer=serde.serialize,
            value_type="chat_input_value",
            validator=serde.validate,
        )
        state = WidgetState(id="chat")
        state.chat_input_value.data = "abc"
        info = state.chat_input_value.file_uploader_state.uploaded_file_info.add()
        info.file_id = "file42"
        info.file_urls.file_id = "file42"

        result = check_client_value(
            state, metadata=metadata, previous=None, is_rendered=True
        )

        assert result.violation == Violation("too_long", {"max_chars": 2})
        assert file_mgr.get_files(session_id=session_id, file_ids=["file42"]) == []

    def test_pop_audio_file_returns_none_for_none(self):
        """Test _pop_audio_file returns None when audio_file_info is None."""
        result = _pop_audio_file(None)
        assert result is None

    def test_pop_audio_file_returns_none_no_ctx(self):
        """Test _pop_audio_file returns None when no script context."""
        proto = UploadedFileInfoProto()
        proto.file_id = "audio123"

        with patch(
            "streamlit.elements.widgets.chat.get_script_run_ctx", return_value=None
        ):
            result = _pop_audio_file(proto)
            assert result is None

    def test_pop_audio_file_returns_none_when_record_missing(self) -> None:
        """Test _pop_audio_file returns None when no matching record exists."""
        proto = UploadedFileInfoProto()
        proto.file_id = "audio_missing"
        result = _pop_audio_file(proto)
        assert result is None

    def test_pop_audio_file_returns_file_and_pops(self) -> None:
        """Test _pop_audio_file returns the WAV file and removes it from the manager."""
        rec = UploadedFileRec("audio1", "recording.wav", "audio/wav", b"wavdata")
        self.script_run_ctx.uploaded_file_mgr.add_file(
            session_id=self.script_run_ctx.session_id, file=rec
        )

        proto = UploadedFileInfoProto()
        proto.file_id = "audio1"
        proto.file_urls.file_id = "audio1"

        result = _pop_audio_file(proto)

        assert result is not None
        assert result.name == "recording.wav"
        assert result.getvalue() == b"wavdata"

        # Anti-regression: ensure manager no longer has the file.
        remaining = self.script_run_ctx.uploaded_file_mgr.get_files(
            session_id=self.script_run_ctx.session_id, file_ids=["audio1"]
        )
        assert remaining == []

    @parameterized.expand(
        [
            ("bad_extension", "recording.mp3", "audio/wav", "Invalid file extension"),
            ("bad_mime_type", "recording.wav", "audio/mpeg", "Invalid MIME type"),
        ]
    )
    def test_pop_audio_file_rejects_invalid_audio(
        self, _case: str, filename: str, mime_type: str, match: str
    ) -> None:
        """Test _pop_audio_file raises on unsupported extension or MIME type."""
        file_id = f"audio_{_case}"
        self.script_run_ctx.uploaded_file_mgr.add_file(
            session_id=self.script_run_ctx.session_id,
            file=UploadedFileRec(file_id, filename, mime_type, b"x"),
        )

        proto = UploadedFileInfoProto()
        proto.file_id = file_id

        with pytest.raises(StreamlitAPIException, match=match):
            _pop_audio_file(proto)


class ChatInputSerdeFilesAudioTest(DeltaGeneratorTestCase):
    """Test ChatInputSerde.deserialize when files and audio are accepted."""

    def test_deserialize_returns_chat_input_value_with_files(self) -> None:
        """Test deserialize returns ChatInputValue with collected files."""
        rec = UploadedFileRec("file1", "doc.txt", "text/plain", b"abc")
        self.script_run_ctx.uploaded_file_mgr.add_file(
            session_id=self.script_run_ctx.session_id, file=rec
        )

        proto = ChatInputValueProto()
        proto.data = ""
        info = proto.file_uploader_state.uploaded_file_info.add()
        info.file_id = "file1"
        info.file_urls.file_id = "file1"
        info.file_urls.upload_url = "upload"
        info.file_urls.delete_url = "delete"

        serde = ChatInputSerde(accept_files=True, accept_audio=False)
        result = serde.deserialize(proto)

        assert isinstance(result, ChatInputValue)
        assert result.text == ""
        assert len(result.files) == 1
        assert result.files[0].name == "doc.txt"
        assert result.files[0].type == "text/plain"
        assert result.files[0].getvalue() == b"abc"
        assert (
            self.script_run_ctx.uploaded_file_mgr.get_files(
                session_id=self.script_run_ctx.session_id,
                file_ids=["file1"],
            )
            == []
        )
        # Anti-regression: when accept_audio is False, audio access raises.
        with pytest.raises(AttributeError):
            _ = result.audio

    def test_deserialize_returns_chat_input_value_with_audio(self) -> None:
        """Test deserialize collects audio file when accept_audio is True."""
        audio_rec = UploadedFileRec("audio1", "rec.wav", "audio/wav", b"wav")
        self.script_run_ctx.uploaded_file_mgr.add_file(
            session_id=self.script_run_ctx.session_id, file=audio_rec
        )

        proto = ChatInputValueProto()
        proto.data = "hello"
        proto.audio_file_info.file_id = "audio1"

        serde = ChatInputSerde(accept_files=False, accept_audio=True)
        result = serde.deserialize(proto)

        assert isinstance(result, ChatInputValue)
        assert result.text == "hello"
        assert result.audio is not None
        assert result.audio.name == "rec.wav"

    def test_deserialize_enforces_filename_restriction(self) -> None:
        """Test deserialize enforces allowed_types restriction on uploaded files."""
        rec = UploadedFileRec("file2", "doc.exe", "application/octet-stream", b"")
        self.script_run_ctx.uploaded_file_mgr.add_file(
            session_id=self.script_run_ctx.session_id, file=rec
        )

        proto = ChatInputValueProto()
        proto.data = ""
        info = proto.file_uploader_state.uploaded_file_info.add()
        info.file_id = "file2"

        serde = ChatInputSerde(
            accept_files=True, accept_audio=False, allowed_types=[".txt"]
        )

        # An .exe file should not be allowed when only .txt is permitted.
        with pytest.raises(StreamlitAPIException):
            serde.deserialize(proto)


class ChatInputValueExtraTest(DeltaGeneratorTestCase):
    """Extra coverage for ChatInputValue dict-like protocol edge cases."""

    def test_contains_with_non_string_key_returns_false(self) -> None:
        """Test __contains__ returns False when the key is not a string."""
        value = ChatInputValue(text="hi")
        assert (42 in value) is False
        assert ([] in value) is False
        assert value.get([]) is None
        # Anti-regression: a valid string key should still report membership.
        assert "text" in value


@pytest.mark.parametrize(
    ("include_files", "include_audio", "expected"),
    [
        (False, False, "ChatInputValue(text='hi')"),
        (True, False, "ChatInputValue(text='hi', files=[])"),
        (False, True, "ChatInputValue(text='hi', audio=None)"),
        (True, True, "ChatInputValue(text='hi', files=[], audio=None)"),
    ],
)
def test_chat_input_value_repr_includes_only_enabled_keys(
    include_files: bool, include_audio: bool, expected: str
) -> None:
    """repr omits files/audio unless those inputs were accepted."""
    value = ChatInputValue(
        text="hi",
        files=[],
        audio=None,
        _include_files=include_files,
        _include_audio=include_audio,
    )
    assert repr(value) == expected


def test_chat_input_value_repr_skips_deleted_keys() -> None:
    """repr does not raise after an included key is deleted."""
    value = ChatInputValue(
        text="hi",
        files=[],
        audio=None,
        _include_files=True,
        _include_audio=True,
    )
    del value["files"]
    assert "files" not in value
    assert list(value) == ["text", "audio"]
    assert value.to_dict() == {"text": "hi", "audio": None}
    assert repr(value) == "ChatInputValue(text='hi', audio=None)"


def test_chat_input_value_setitem_after_delete() -> None:
    """An accepted key can be set again after it is deleted."""
    value = ChatInputValue(
        text="hi",
        files=[],
        audio=None,
        _include_files=True,
        _include_audio=True,
    )
    del value["text"]
    del value["files"]
    value["text"] = "again"
    value["files"] = []
    assert value["text"] == "again"
    assert value["files"] == []
    assert "audio" in value


class AvatarProcessingTest(DeltaGeneratorTestCase):
    """Cover _process_avatar_input branches for missing avatars and material icons."""

    @parameterized.expand(
        [
            # `:material/...:` strings are passed through as ICON avatars.
            ("material_icon", "user", ":material/thumb_up:", ":material/thumb_up:"),
            # Custom names that are neither presets nor emojis fall through to
            # the empty ICON branch with no avatar string.
            ("custom_name_no_avatar", "bot42", None, ""),
        ]
    )
    def test_chat_message_icon_avatar(
        self, _case: str, name: str, avatar: str | None, expected_avatar: str
    ) -> None:
        """Test chat_message produces ICON avatar_type with the expected avatar."""
        if avatar is None:
            st.chat_message(name)
        else:
            st.chat_message(name, avatar=avatar)

        block = self.get_delta_from_queue()
        assert (
            block.add_block.chat_message.avatar_type
            == BlockProto.ChatMessage.AvatarType.ICON
        )
        assert block.add_block.chat_message.avatar == expected_avatar

    def test_chat_message_raises_when_name_is_none(self) -> None:
        """Test chat_message raises when name is explicitly None."""
        with pytest.raises(
            StreamlitMissingRequiredParameterError,
            match=r"`name` parameter is required",
        ):
            st.chat_message(None)  # type: ignore[arg-type]


class ChatInputSubmitModeTest(DeltaGeneratorTestCase):
    """Test submit_mode parameter for st.chat_input."""

    @parameterized.expand(
        [
            ("submit", ChatInput.SubmitMode.SUBMIT_MODE_SUBMIT, "submit"),
            ("disable", ChatInput.SubmitMode.SUBMIT_MODE_DISABLE, "disable"),
            ("stop", ChatInput.SubmitMode.SUBMIT_MODE_STOP, "stop"),
        ]
    )
    def test_submit_mode_mapping(self, submit_mode, expected, _name):
        """Test that submit_mode parameter maps correctly to proto enum values."""
        st.chat_input("Placeholder", submit_mode=submit_mode)
        c = self.get_delta_from_queue().new_element.chat_input
        assert c.submit_mode == expected

    def test_submit_mode_default(self):
        """Test that submit_mode defaults to SUBMIT_MODE_SUBMIT when not specified."""
        st.chat_input("Placeholder")
        c = self.get_delta_from_queue().new_element.chat_input
        assert c.submit_mode == ChatInput.SubmitMode.SUBMIT_MODE_SUBMIT

    def test_submit_mode_invalid(self):
        """Test that invalid submit_mode values raise an error."""
        with pytest.raises(StreamlitValueError) as exc:
            st.chat_input("Placeholder", submit_mode="invalid")
        assert "Invalid `submit_mode` value" in str(exc.value)

    def test_submit_mode_bool_not_allowed(self):
        """Test that bool values are not accepted for submit_mode."""
        with pytest.raises(StreamlitValueError) as exc:
            st.chat_input("Placeholder", submit_mode=True)
        assert "Invalid `submit_mode` value" in str(exc.value)
