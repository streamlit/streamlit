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

"""audio_input unit test."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.elements.widgets.audio_input import AudioInputSerde
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidWidthError,
    StreamlitValueError,
)
from streamlit.proto.Common_pb2 import FileURLs as FileURLsProto
from streamlit.proto.LabelVisibility_pb2 import LabelVisibility
from streamlit.runtime.uploaded_file_manager import (
    DeletedFile,
    UploadedFile,
    UploadedFileRec,
)
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.elements.layout_test_utils import WidthConfigFields


class AudioInputTest(DeltaGeneratorTestCase):
    def test_just_label(self):
        """Test that it can be called with no other values."""
        st.audio_input("the label")

        c = self.get_delta_from_queue().new_element.audio_input
        assert c.label == "the label"
        assert (
            c.label_visibility.value == LabelVisibility.LabelVisibilityOptions.VISIBLE
        )
        # Default sample_rate should be 16000
        assert c.sample_rate == 16000

    @parameterized.expand(
        [
            ("visible", LabelVisibility.LabelVisibilityOptions.VISIBLE),
            ("hidden", LabelVisibility.LabelVisibilityOptions.HIDDEN),
            ("collapsed", LabelVisibility.LabelVisibilityOptions.COLLAPSED),
        ]
    )
    def test_label_visibility(self, label_visibility_value, proto_value):
        """Test that it can be called with label_visibility parameter."""
        st.audio_input("the label", label_visibility=label_visibility_value)

        c = self.get_delta_from_queue().new_element.audio_input
        assert c.label_visibility.value == proto_value

    def test_label_visibility_wrong_value(self):
        with pytest.raises(StreamlitValueError) as e:
            st.audio_input("the label", label_visibility="wrong_value")

        assert (
            str(e.value)
            == "Invalid `label_visibility` value. Supported values: 'visible', 'hidden', 'collapsed'."
        )

    def test_width_config_stretch(self):
        """Test width config with 'stretch' value."""
        st.audio_input("the label", width="stretch")

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert c.width_config.use_stretch

    def test_width_config_pixel(self):
        """Test width config with pixel value."""
        st.audio_input("the label", width=100)

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert c.width_config.pixel_width == 100

    def test_width_config_default(self):
        """Test width config with default value."""
        st.audio_input("the label")

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert c.width_config.use_stretch

    @parameterized.expand(
        [
            ("invalid_string", "invalid"),
            ("negative", -1),
            ("zero", 0),
            ("float", 100.5),
        ]
    )
    def test_width_config_invalid(self, name, invalid_width):
        """Test width config with various invalid values."""
        with pytest.raises(StreamlitInvalidWidthError):
            st.audio_input("the label", width=invalid_width)

    @parameterized.expand(
        [
            (8000,),
            (11025,),
            (16000,),
            (22050,),
            (24000,),
            (32000,),
            (44100,),
            (48000,),
        ]
    )
    def test_valid_sample_rates(self, sample_rate):
        """Test that valid sample rates are accepted and properly set in the protobuf."""
        st.audio_input("the label", sample_rate=sample_rate)

        c = self.get_delta_from_queue().new_element.audio_input
        assert c.sample_rate == sample_rate

    def test_sample_rate_none(self):
        """Test that None sample_rate means browser default."""
        st.audio_input("the label", sample_rate=None)

        c = self.get_delta_from_queue().new_element.audio_input
        # When sample_rate is None, the field should not be set in protobuf
        assert not c.HasField("sample_rate")

    def test_stable_id_with_key(self):
        """Widget ID is stable when key is provided and non-whitelisted args change."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=True,
        ):
            st.audio_input(
                label="Label 1",
                key="audio_input_key",
                help="Help 1",
                disabled=False,
                width="stretch",
                label_visibility="visible",
                sample_rate=8000,
                on_change=lambda: None,
                args=("arg1", "arg2"),
                kwargs={"kwarg1": "kwarg1"},
            )
            c1 = self.get_delta_from_queue().new_element.audio_input
            id1 = c1.id

            # Change non-whitelisted params
            st.audio_input(
                label="Label 2",
                key="audio_input_key",
                help="Help 2",
                disabled=True,
                width=200,
                label_visibility="hidden",
                sample_rate=16000,
                on_change=lambda: None,
                args=("arg_1", "arg_2"),
                kwargs={"kwarg_1": "kwarg_1"},
            )
            c2 = self.get_delta_from_queue().new_element.audio_input
            id2 = c2.id
            assert id1 == id2

    @parameterized.expand(
        [
            (12345,),
            (9000,),
            (50000,),
            (100000,),
        ]
    )
    def test_invalid_sample_rates(self, sample_rate):
        """Test that invalid sample rates raise an exception."""
        with pytest.raises(StreamlitValueError) as e:
            st.audio_input("the label", sample_rate=sample_rate)
        assert "Invalid `sample_rate` value" in str(e.value)

    @patch("streamlit.elements.widgets.audio_input._get_upload_files")
    def test_not_allowed_file_extension_raise_an_exception_for_camera_input(
        self, get_upload_files_patch
    ):
        rec1 = UploadedFileRec("file1", "file1.mp3", "type", b"123")

        uploaded_files = [
            UploadedFile(
                rec1, FileURLsProto(file_id="file1", delete_url="d1", upload_url="u1")
            ),
        ]

        get_upload_files_patch.return_value = uploaded_files
        with pytest.raises(StreamlitAPIException) as e:
            return_val = st.audio_input("label")
            st.write(return_val)
        assert str(e.value) == "Invalid file extension: `.mp3`. Allowed: ['.wav']"

    @patch("streamlit.elements.widgets.audio_input._get_upload_files")
    def test_deleted_file_returns_none(self, get_upload_files_patch: MagicMock) -> None:
        """``st.audio_input`` returns ``None`` when the widget value is a ``DeletedFile``."""
        get_upload_files_patch.return_value = [DeletedFile("deleted-audio")]

        result = st.audio_input("the label")
        get_upload_files_patch.assert_called()
        assert result is None


class AudioInputSerdeTest(DeltaGeneratorTestCase):
    """Test AudioInputSerde serialization and deserialization."""

    def test_serialize_with_uploaded_audio(self):
        """Test serialization of a recorded audio file."""
        serde = AudioInputSerde()

        # Create a mock uploaded audio file
        rec = UploadedFileRec("audio123", "recording.wav", "audio/wav", b"audio_data")
        file_urls = FileURLsProto(
            file_id="audio123", delete_url="delete_url", upload_url="upload_url"
        )
        uploaded_file = UploadedFile(rec, file_urls)

        # Serialize the file
        result = serde.serialize(uploaded_file)

        # Verify the serialized proto
        assert len(result.uploaded_file_info) == 1
        file_info = result.uploaded_file_info[0]
        assert file_info.file_id == "audio123"
        assert file_info.name == "recording.wav"
        assert file_info.size == len(b"audio_data")

    def test_serialize_with_none(self):
        """Test serialization when no audio is recorded."""
        serde = AudioInputSerde()
        result = serde.serialize(None)

        # Should return empty state
        assert len(result.uploaded_file_info) == 0

    def test_serialize_with_deleted_file(self):
        """Test serialization with a deleted audio file."""
        serde = AudioInputSerde()
        deleted = DeletedFile("audio123")
        result = serde.serialize(deleted)

        # Should return empty state for deleted file
        assert len(result.uploaded_file_info) == 0


class AudioInputOnChangeModeTest(DeltaGeneratorTestCase):
    """Test on_change mode functionality (rerun, ignore, callable)."""

    @parameterized.expand(
        [
            ("ignore", "ignore", True),
            ("rerun", "rerun", False),
            ("none", None, False),
            ("callback", lambda: None, False),
        ]
    )
    def test_on_change_mode_sets_ignore_rerun_proto_field(
        self, _name: str, on_change: Any, expected_ignore_rerun: bool
    ) -> None:
        """Test that on_change modes correctly set the ignore_rerun proto field."""
        st.audio_input("the label", on_change=on_change)

        c = self.get_delta_from_queue().new_element.audio_input
        assert c.ignore_rerun is expected_ignore_rerun

    def test_on_change_invalid_mode_raises_exception(self) -> None:
        """Test that invalid on_change mode raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.audio_input("the label", on_change="invalid")

        assert "on_change" in str(exc_info.value)
        assert "'rerun'" in str(exc_info.value)
        assert "'ignore'" in str(exc_info.value)
        assert "a callback function" in str(exc_info.value)

    def test_on_change_non_string_value_raises_exception(self) -> None:
        """Test that a non-string, non-callable on_change raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.audio_input("the label", on_change=[])  # type: ignore[arg-type]

        assert "on_change" in str(exc_info.value)

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_on_change_ignore_allowed_inside_form(self) -> None:
        """Test that on_change='ignore' inside a form does not raise."""
        with st.form("form"):
            st.audio_input("the label", on_change="ignore")

        c = self.get_delta_from_queue(1).new_element.audio_input
        assert c.ignore_rerun is True
