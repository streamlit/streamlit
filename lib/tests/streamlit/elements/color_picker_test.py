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

"""color_picker unit test."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.elements.widgets.color_picker import ColorPickerSerde
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidParameterTypeError,
    StreamlitValueError,
)
from streamlit.proto.LabelVisibility_pb2 import LabelVisibility
from streamlit.runtime.state.widget_checks import Violation
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.elements.layout_test_utils import WidthConfigFields


class ColorPickerTest(DeltaGeneratorTestCase):
    def test_just_label(self):
        """Test that it can be called with no value."""
        st.color_picker("the label")

        c = self.get_delta_from_queue().new_element.color_picker
        assert c.label == "the label"
        assert (
            c.label_visibility.value == LabelVisibility.LabelVisibilityOptions.VISIBLE
        )
        assert c.default == "#000000"
        assert not c.disabled

    def test_just_disabled(self):
        """Test that it can be called with disabled param."""
        st.color_picker("the label", disabled=True)

        c = self.get_delta_from_queue().new_element.color_picker
        assert c.disabled

    @parameterized.expand([("#333333", "#333333"), ("#333", "#333"), (None, "#000000")])
    def test_value_types(self, arg_value, proto_value):
        """Test that it supports different types of values."""
        st.color_picker("the label", arg_value)

        c = self.get_delta_from_queue().new_element.color_picker
        assert c.label == "the label"
        assert c.default == proto_value

    def test_invalid_value_type_error(self):
        """Tests that when the value type is invalid, an exception is generated"""
        with pytest.raises(StreamlitInvalidParameterTypeError):
            st.color_picker("the label", 1234567)

    def test_invalid_string(self):
        """Tests that when the string doesn't match regex, an exception is generated"""
        with pytest.raises(StreamlitAPIException):
            st.color_picker("the label", "#invalid-string")

    def test_outside_form(self):
        """Test that form id is marshalled correctly outside of a form."""

        st.color_picker("foo")

        proto = self.get_delta_from_queue().new_element.color_picker
        assert proto.form_id == ""

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_inside_form(self):
        """Test that form id is marshalled correctly inside of a form."""

        with st.form("form"):
            st.color_picker("foo")

        # 2 elements will be created: form block, widget
        assert len(self.get_all_deltas_from_queue()) == 2

        form_proto = self.get_delta_from_queue(0).add_block
        color_picker_proto = self.get_delta_from_queue(1).new_element.color_picker
        assert color_picker_proto.form_id == form_proto.form.form_id

    @parameterized.expand(
        [
            ("visible", LabelVisibility.LabelVisibilityOptions.VISIBLE),
            ("hidden", LabelVisibility.LabelVisibilityOptions.HIDDEN),
            ("collapsed", LabelVisibility.LabelVisibilityOptions.COLLAPSED),
        ]
    )
    def test_label_visibility(self, label_visibility_value, proto_value):
        """Test that it can be called with label_visibility param."""
        st.color_picker("the label", label_visibility=label_visibility_value)

        c = self.get_delta_from_queue().new_element.color_picker
        assert c.label == "the label"
        assert c.label_visibility.value == proto_value

    def test_label_visibility_wrong_value(self):
        with pytest.raises(StreamlitValueError) as e:
            st.color_picker("the label", label_visibility="wrong_value")
        assert (
            str(e.value)
            == "Invalid `label_visibility` value. Supported values: 'visible', 'hidden', 'collapsed'."
        )

    def test_shows_cached_widget_replay_warning(self):
        """Test that a warning is shown when this widget is used inside a cached function."""
        st.cache_data(lambda: st.color_picker("the label"))()

        # The widget itself is still created, so we need to go back one element more:
        el = self.get_delta_from_queue(-3).new_element.exception
        assert el.type == "CachedWidgetWarning"
        assert el.is_warning

    def test_color_picker_with_width(self):
        """Test st.color_picker with different width types."""
        test_cases = [
            (500, WidthConfigFields.PIXEL_WIDTH.value, "pixel_width", 500),
            ("stretch", WidthConfigFields.USE_STRETCH.value, "use_stretch", True),
            ("content", WidthConfigFields.USE_CONTENT.value, "use_content", True),
        ]

        for index, (
            width_value,
            expected_width_spec,
            field_name,
            field_value,
        ) in enumerate(test_cases):
            with self.subTest(width_value=width_value):
                st.color_picker(f"test label {index}", width=width_value)

                el = self.get_delta_from_queue().new_element
                assert el.color_picker.label == f"test label {index}"

                assert el.width_config.WhichOneof("width_spec") == expected_width_spec
                assert getattr(el.width_config, field_name) == field_value

    def test_color_picker_with_invalid_width(self):
        """Test st.color_picker with invalid width values."""
        test_cases = [
            (
                "invalid",
                "Width must be either a positive integer (pixels), 'stretch', or 'content'.",
            ),
            (
                100.5,
                "Width must be either a positive integer (pixels), 'stretch', or 'content'.",
            ),
        ]

        for width_value, expected_error_message in test_cases:
            with self.subTest(width_value=width_value):
                with pytest.raises(StreamlitAPIException) as exc:
                    st.color_picker("test label", width=width_value)

                assert expected_error_message in str(exc.value)

    def test_color_picker_default_width(self):
        """Test that st.color_picker defaults to content width."""
        st.color_picker("test label")

        el = self.get_delta_from_queue().new_element
        assert el.color_picker.label == "test label"
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_CONTENT.value
        )
        assert el.width_config.use_content is True

    def test_color_picker_enforces_minimum_width(self):
        """Test that st.color_picker enforces minimum width of 40px."""
        test_cases = [
            (10, 40),  # Below minimum -> enforced to 40
            (40, 40),  # Exactly minimum -> stays 40
            (100, 100),  # Above minimum -> stays as specified
        ]

        for specified_width, expected_width in test_cases:
            with self.subTest(specified_width=specified_width):
                st.color_picker(f"test label {specified_width}", width=specified_width)

                el = self.get_delta_from_queue().new_element
                assert (
                    el.width_config.WhichOneof("width_spec")
                    == WidthConfigFields.PIXEL_WIDTH.value
                )
                assert el.width_config.pixel_width == expected_width

    def test_stable_id_with_key(self):
        """Test that the widget ID is stable when a stable key is provided."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            # First render with certain params
            st.color_picker(
                label="Label 1",
                key="color_picker_key",
                value="#112233",
                help="Help 1",
                disabled=False,
                width="content",
                on_change=lambda: None,
                args=("arg1", "arg2"),
                kwargs={"kwarg1": "kwarg1"},
                label_visibility="visible",
            )
            c1 = self.get_delta_from_queue().new_element.color_picker
            id1 = c1.id

            # Second render with different params but same key
            st.color_picker(
                label="Label 2",
                key="color_picker_key",
                value="#abcdef",
                help="Help 2",
                disabled=True,
                width="stretch",
                on_change=lambda: None,
                args=("arg_1", "arg_2"),
                kwargs={"kwarg_1": "kwarg_1"},
                label_visibility="hidden",
            )
            c2 = self.get_delta_from_queue().new_element.color_picker
            id2 = c2.id
            assert id1 == id2

    def test_bind_query_params_sets_query_param_key(self):
        """Test that bind='query-params' with a key sets query_param_key in proto."""
        st.color_picker("the label", key="my_color", bind="query-params")

        c = self.get_delta_from_queue().new_element.color_picker
        assert c.query_param_key == "my_color"

    def test_bind_query_params_without_key_raises_exception(self):
        """Test that bind='query-params' without a key raises an exception."""
        with pytest.raises(StreamlitAPIException) as exc:
            st.color_picker("the label", bind="query-params")

        assert "must have a unique 'key' parameter" in str(exc.value)

    def test_no_bind_does_not_set_query_param_key(self):
        """Test that without bind parameter, query_param_key is not set."""
        st.color_picker("the label", key="my_color")

        c = self.get_delta_from_queue().new_element.color_picker
        assert c.query_param_key == ""

    def test_invalid_bind_value_raises_exception(self):
        """Test that an invalid bind value raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc:
            st.color_picker("the label", key="my_color", bind="invalid-value")

        assert "Invalid `bind` value" in str(exc.value)
        assert "query-params" in str(exc.value)

    def test_empty_key_raises_exception(self) -> None:
        """Test that an empty key raises an exception."""
        with pytest.raises(
            StreamlitValueError, match=r"Invalid `key` value.*a non-empty string"
        ):
            st.color_picker("the label", key="")

    def test_session_state_update_sets_proto_value(self) -> None:
        """Updating ``st.color_picker`` via ``st.session_state`` sets proto ``value`` and ``set_value``."""
        st.session_state["updated_color"] = "#ff0000"
        val = st.color_picker("the label", key="updated_color")

        c = self.get_delta_from_queue().new_element.color_picker
        assert val == "#ff0000"
        assert c.value == "#ff0000"
        assert c.set_value is True
        assert c.default == "#000000"

    def test_unchanged_session_state_does_not_set_proto_value(self) -> None:
        """Without a ``st.session_state`` update, ``set_value`` is ``False`` and ``value`` is empty."""
        val = st.color_picker("the label", key="unchanged_color")

        c = self.get_delta_from_queue().new_element.color_picker
        assert val == "#000000"
        assert c.value == ""
        assert c.set_value is False


class TestColorPickerSerde:
    """Tests for the ColorPickerSerde serializer/deserializer."""

    def test_invalid_value_passes_through_for_validate_to_refuse(self) -> None:
        """An invalid color is normalized but never replaced by the default."""
        serde = ColorPickerSerde("#000000")

        assert serde.deserialize("notacolor") == "#notacolor"
        assert serde.validate("#notacolor") == Violation(
            "malformed", {"expected": "a hex color as #rgb or #rrggbb"}
        )

    @pytest.mark.parametrize(
        ("ui_value", "is_valid"),
        [
            (None, True),
            # Only a missing field is unset. The picker never sends "".
            ("", False),
            ("#abc", True),
            ("#ABCDEF", True),
            ("#a1b2c3", True),
            # Matched in full, so a trailing newline is refused.
            ("#ffffff\n", False),
            ("red", False),
            ("ffffff", False),
            ("##000000", False),
            ("#abcd", False),
        ],
    )
    def test_validate(self, ui_value: str | None, is_valid: bool) -> None:
        """#rgb or #rrggbb in either case, as the picker sends them."""
        serde = ColorPickerSerde("#000000")

        assert (serde.validate(ui_value) is None) is is_valid

    def test_validate_accepts_the_authors_value_as_written(self) -> None:
        """The browser sends the author's value back as it received it."""
        serde = ColorPickerSerde("#fff\n")

        assert serde.validate("#fff\n") is None
        assert serde.validate("#000\n") is not None

    def test_value_is_normalized_with_hash_prefix(self) -> None:
        """Test that valid hex values are normalized with a # prefix."""
        serde = ColorPickerSerde("#000000")

        assert serde.deserialize("00ff00") == "#00ff00"

    def test_only_a_missing_value_reads_as_the_default(self) -> None:
        """An empty string is kept, without a "#", for validate to refuse."""
        serde = ColorPickerSerde("#ff0000")

        assert serde.deserialize(None) == "#ff0000"
        assert serde.deserialize("") == ""

    def test_serialize_deserialize_round_trip(self) -> None:
        """Test that serialize/deserialize round-trips correctly."""
        serde = ColorPickerSerde("#000000")

        original = "#abcdef"
        serialized = serde.serialize(original)
        deserialized = serde.deserialize(serialized)

        assert deserialized == original

    def test_double_hash_passes_through(self) -> None:
        """A double hash (##000000) is kept for validate to refuse."""
        serde = ColorPickerSerde("#ff0000")

        assert serde.deserialize("##000000") == "##000000"


class ColorPickerOnChangeModeTest(DeltaGeneratorTestCase):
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
        st.color_picker("the label", on_change=on_change)

        c = self.get_delta_from_queue().new_element.color_picker
        assert c.ignore_rerun is expected_ignore_rerun

    def test_on_change_invalid_mode_raises_exception(self) -> None:
        """Test that invalid on_change mode raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.color_picker("the label", on_change="invalid")

        assert "on_change" in str(exc_info.value)
        assert "'rerun'" in str(exc_info.value)
        assert "'ignore'" in str(exc_info.value)
        assert "a callback function" in str(exc_info.value)

    def test_on_change_non_string_value_raises_exception(self) -> None:
        """Test that a non-string, non-callable on_change raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.color_picker("the label", on_change=[])  # type: ignore[arg-type]

        assert "on_change" in str(exc_info.value)

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_on_change_ignore_allowed_inside_form(self) -> None:
        """Test that on_change='ignore' inside a form does not raise."""
        with st.form("form"):
            st.color_picker("the label", on_change="ignore")

        c = self.get_delta_from_queue(1).new_element.color_picker
        assert c.ignore_rerun is True


@pytest.mark.parametrize(
    ("text", "is_color"),
    [
        ("#fff", True),
        ("#FFF", True),
        ("#a1B2c3", True),
        ("#ffffff\n", False),
        ("red", False),
        ("ffffff", False),
        ("#ffff", False),
        ("##fff", False),
        ("", False),
    ],
)
def test_validate_accepts_only_the_colors_the_picker_sends(
    text: str, is_color: bool
) -> None:
    """#rgb and #rrggbb in either case, matched in full."""
    violation = ColorPickerSerde("#000000").validate(text)
    assert (violation is None) is is_color
    if not is_color:
        assert violation == Violation(
            "malformed", {"expected": "a hex color as #rgb or #rrggbb"}
        )
