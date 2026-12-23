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

"""text_area unit test."""

import re
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidHeightError,
    StreamlitInvalidWidthError,
    StreamlitValueError,
)
from streamlit.proto.LabelVisibility_pb2 import LabelVisibility
from streamlit.testing.v1.app_test import AppTest
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.elements.layout_test_utils import (
    HeightConfigFields,
    WidthConfigFields,
)


class TextAreaTest(DeltaGeneratorTestCase):
    """Test ability to marshall text_area protos."""

    def test_just_label(self):
        """Test that it can be called with no value."""
        st.text_area("the label")

        c = self.get_delta_from_queue().new_element.text_area
        assert c.label == "the label"
        assert (
            c.label_visibility.value == LabelVisibility.LabelVisibilityOptions.VISIBLE
        )
        assert c.default == ""
        assert c.HasField("default")
        assert not c.disabled
        assert not c.required

    def test_just_disabled(self):
        """Test that it can be called with disabled param."""
        st.text_area("the label", disabled=True)

        c = self.get_delta_from_queue().new_element.text_area
        assert c.disabled

    @parameterized.expand([(True,), (False,)])
    def test_required_sets_proto_field(self, required: bool) -> None:
        """Test that required is marshalled to the proto field."""
        st.text_area("the label", required=required)

        c = self.get_delta_from_queue().new_element.text_area
        assert c.required is required

    def test_required_is_in_unkeyed_widget_id(self) -> None:
        """Test that toggling required without a key changes the widget ID."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.text_area("the label", required=False)
            id1 = self.get_delta_from_queue().new_element.text_area.id
            st.text_area("the label", required=True)
            id2 = self.get_delta_from_queue().new_element.text_area.id
            assert id1 != id2

    def test_required_not_in_keyed_widget_id(self) -> None:
        """Test that toggling required with a key keeps the widget ID.

        Unlike max_chars, required cannot make a stored value incompatible, so
        it is not on the keyed-identity allowlist.
        """
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.text_area("the label", key="text_area_key", required=False)
            id1 = self.get_delta_from_queue().new_element.text_area.id
            st.text_area("the label", key="text_area_key", required=True)
            id2 = self.get_delta_from_queue().new_element.text_area.id
            assert id1 == id2

    def test_required_with_disabled_does_not_raise(self) -> None:
        """Test that required can be combined with disabled."""
        st.text_area("the label", disabled=True, required=True)

        c = self.get_delta_from_queue().new_element.text_area
        assert c.disabled
        assert c.required

    def test_value_types(self):
        """Test that it supports different types of values."""
        arg_values = ["some str", 123, {}, SomeObj()]
        proto_values = ["some str", "123", "{}", ".*SomeObj.*"]

        for arg_value, proto_value in zip(arg_values, proto_values, strict=False):
            st.text_area("the label", arg_value)

            c = self.get_delta_from_queue().new_element.text_area
            assert c.label == "the label"
            assert re.match(proto_value, c.default)

    def test_none_value(self):
        """Test that it can be called with None as initial value."""
        st.text_area("the label", value=None)

        c = self.get_delta_from_queue().new_element.text_area
        assert c.label == "the label"
        # If a proto property is null, it is not determined by
        # this value, but by the check via the HasField method:
        assert c.default == ""
        assert not c.HasField("default")

    def test_placeholder(self):
        """Test that it can be called with placeholder"""
        st.text_area("the label", "", placeholder="testing")

        c = self.get_delta_from_queue().new_element.text_area
        assert c.label == "the label"
        assert c.default == ""
        assert c.placeholder == "testing"

    def test_outside_form(self):
        """Test that form id is marshalled correctly outside of a form."""

        st.text_area("foo")

        proto = self.get_delta_from_queue().new_element.text_area
        assert proto.form_id == ""

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_inside_form(self):
        """Test that form id is marshalled correctly inside of a form."""

        with st.form("form"):
            st.text_area("foo")

        # 2 elements will be created: form block, widget
        assert len(self.get_all_deltas_from_queue()) == 2

        form_proto = self.get_delta_from_queue(0).add_block
        text_area_proto = self.get_delta_from_queue(1).new_element.text_area
        assert text_area_proto.form_id == form_proto.form.form_id

    def test_inside_column(self):
        """Test that it works correctly inside of a column."""
        col1, _col2, _col3 = st.columns([2.5, 1.5, 8.3])

        with col1:
            st.text_area("foo")

        all_deltas = self.get_all_deltas_from_queue()

        # 5 elements will be created: 1 horizontal block, 3 columns, 1 widget
        assert len(all_deltas) == 5
        text_area_proto = self.get_delta_from_queue().new_element.text_area

        assert text_area_proto.label == "foo"

    @parameterized.expand(
        [
            ("visible", LabelVisibility.LabelVisibilityOptions.VISIBLE),
            ("hidden", LabelVisibility.LabelVisibilityOptions.HIDDEN),
            ("collapsed", LabelVisibility.LabelVisibilityOptions.COLLAPSED),
        ]
    )
    def test_label_visibility(self, label_visibility_value, proto_value):
        """Test that it can be called with label_visibility param."""
        st.text_area("the label", label_visibility=label_visibility_value)
        c = self.get_delta_from_queue().new_element.text_area
        assert c.label_visibility.value == proto_value

    def test_label_visibility_wrong_value(self):
        with pytest.raises(StreamlitValueError) as e:
            st.text_area("the label", label_visibility="wrong_value")
        assert (
            str(e.value)
            == "Invalid `label_visibility` value. Supported values: 'visible', 'hidden', 'collapsed'."
        )

    def test_width_config_default(self):
        """Test that default width is 'stretch'."""
        st.text_area("the label")

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert c.width_config.use_stretch

    def test_width_config_pixel(self):
        """Test that pixel width works properly."""
        st.text_area("the label", width=100)

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert c.width_config.pixel_width == 100

    def test_width_config_stretch(self):
        """Test that 'stretch' width works properly."""
        st.text_area("the label", width="stretch")

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert c.width_config.use_stretch

    @parameterized.expand(
        [
            "invalid",
            -100,
            0,
            100.5,
            None,
        ]
    )
    def test_invalid_width(self, width):
        """Test that invalid width values raise exceptions."""
        with pytest.raises(StreamlitInvalidWidthError):
            st.text_area("the label", width=width)

    def test_height_config_default(self):
        """Test that default height is 122 pixels."""
        st.text_area("the label")

        c = self.get_delta_from_queue().new_element
        # Default height should be set to 122 pixels.
        assert c.height_config.pixel_height == 122

    def test_height_config_pixel(self):
        """Test that pixel height works properly."""
        st.text_area("the label", height=150)

        c = self.get_delta_from_queue().new_element
        assert (
            c.height_config.WhichOneof("height_spec")
            == HeightConfigFields.PIXEL_HEIGHT.value
        )
        assert c.height_config.pixel_height == 150

    def test_height_config_content(self):
        """Test that 'content' height works properly."""
        st.text_area("the label", height="content")

        c = self.get_delta_from_queue().new_element
        assert (
            c.height_config.WhichOneof("height_spec")
            == HeightConfigFields.USE_CONTENT.value
        )
        assert c.height_config.use_content

    def test_height_config_stretch(self):
        """Test that 'stretch' height works properly."""
        st.text_area("the label", height="stretch")

        c = self.get_delta_from_queue().new_element
        assert (
            c.height_config.WhichOneof("height_spec")
            == HeightConfigFields.USE_STRETCH.value
        )
        assert c.height_config.use_stretch

    @parameterized.expand(
        [
            100.5,
            "invalid",
            0,
            -100,
        ]
    )
    def test_invalid_height(self, height):
        """Test that invalid height values raise exceptions."""
        with pytest.raises(StreamlitInvalidHeightError):
            st.text_area("the label", height=height)

    def test_help_dedents(self):
        """Test that help properly dedents"""
        st.text_area(
            "the label",
            value="TESTING",
            help="""\
        Hello World!
        This is a test


        """,
        )

        c = self.get_delta_from_queue().new_element.text_area
        assert c.label == "the label"
        assert c.default == "TESTING"
        assert c.help == """Hello World!\nThis is a test\n\n\n"""

    def test_shows_cached_widget_replay_warning(self):
        """Test that a warning is shown when this widget is used inside a cached function."""
        st.cache_data(lambda: st.text_area("the label"))()

        # The widget itself is still created, so we need to go back one element more:
        el = self.get_delta_from_queue(-3).new_element.exception
        assert el.type == "CachedWidgetWarning"
        assert el.is_warning

    def test_stable_id_with_key(self):
        """Test that the widget ID is stable when a stable key is provided."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            # First render with certain params
            st.text_area(
                label="Label 1",
                key="text_area_key",
                value="abc",
                help="Help 1",
                disabled=False,
                width="stretch",
                on_change=lambda: None,
                args=("arg1", "arg2"),
                kwargs={"kwarg1": "kwarg1"},
                label_visibility="visible",
                placeholder="placeholder 1",
                max_chars=50,
                height=200,
            )
            c1 = self.get_delta_from_queue().new_element.text_area
            id1 = c1.id

            # Second render with different params but same key (keep max_chars the same)
            st.text_area(
                label="Label 2",
                key="text_area_key",
                value="def",
                help="Help 2",
                disabled=True,
                width=200,
                on_change=lambda: None,
                args=("arg_1", "arg_2"),
                kwargs={"kwarg_1": "kwarg_1"},
                label_visibility="hidden",
                placeholder="placeholder 2",
                max_chars=50,
                height="content",
            )
            c2 = self.get_delta_from_queue().new_element.text_area
            id2 = c2.id
            assert id1 == id2

    @parameterized.expand(
        [
            ("max_chars", 100, 200),
        ]
    )
    def test_whitelisted_stable_key_kwargs(
        self, kwarg_name: str, value1: object, value2: object
    ):
        """Test that the widget ID changes when a whitelisted kwarg changes even when the key is provided."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.text_area(
                label="Label 1",
                key="text_area_key",
                **{kwarg_name: value1},
            )
            c1 = self.get_delta_from_queue().new_element.text_area
            id1 = c1.id

            st.text_area(
                label="Label 2",
                key="text_area_key",
                **{kwarg_name: value2},
            )
            c2 = self.get_delta_from_queue().new_element.text_area
            id2 = c2.id
            assert id1 != id2

    def test_bind_query_params_sets_query_param_key(self) -> None:
        """Test that bind='query-params' with a key sets query_param_key in proto."""
        st.text_area("the label", key="my_text", bind="query-params")

        c = self.get_delta_from_queue().new_element.text_area
        assert c.query_param_key == "my_text"

    def test_bind_query_params_without_key_raises_exception(self) -> None:
        """Test that bind='query-params' without a key raises an exception."""
        with pytest.raises(StreamlitAPIException) as exc:
            st.text_area("the label", bind="query-params")

        assert "must have a unique 'key' parameter" in str(exc.value)

    def test_no_bind_does_not_set_query_param_key(self) -> None:
        """Test that without bind parameter, query_param_key is not set."""
        st.text_area("the label", key="my_text")

        c = self.get_delta_from_queue().new_element.text_area
        assert c.query_param_key == ""

    def test_invalid_bind_value_raises_exception(self) -> None:
        """Test that an invalid bind value raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc:
            st.text_area("the label", key="my_text", bind="invalid-value")

        assert "Invalid `bind` value" in str(exc.value)
        assert "query-params" in str(exc.value)

    def test_bind_query_params_with_default_value(self) -> None:
        """Test that bind works with a default value."""
        st.text_area("the label", value="hello", key="my_text", bind="query-params")

        c = self.get_delta_from_queue().new_element.text_area
        assert c.query_param_key == "my_text"
        assert c.default == "hello"

    def test_bind_query_params_with_max_chars(self) -> None:
        """Test that bind works with max_chars."""
        st.text_area("the label", key="my_text", bind="query-params", max_chars=5)

        c = self.get_delta_from_queue().new_element.text_area
        assert c.query_param_key == "my_text"
        assert c.max_chars == 5

    @parameterized.expand(
        [
            ("non_none_string", "updated text"),
            ("none_value", None),
        ]
    )
    def test_session_state_update_sets_proto_value(
        self,
        _name: str,
        session_value: str | None,
    ) -> None:
        """Updating ``st.text_area`` via ``st.session_state`` sets proto ``value`` and ``set_value``."""
        st.session_state["updated_text_area"] = session_value
        val = st.text_area("the label", key="updated_text_area")

        c = self.get_delta_from_queue().new_element.text_area
        assert val == session_value
        assert c.set_value is True
        if session_value is None:
            assert not c.HasField("value")
        else:
            assert c.HasField("value")
            assert c.value == session_value

    def test_unchanged_session_state_does_not_set_proto_value(self) -> None:
        """Without a ``st.session_state`` update, ``set_value`` is ``False`` and ``value`` is unset."""
        val = st.text_area("the label", key="unchanged_text_area")

        c = self.get_delta_from_queue().new_element.text_area
        assert val == ""
        assert c.set_value is False
        assert not c.HasField("value")


class TextAreaOnChangeModeTest(DeltaGeneratorTestCase):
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
        st.text_area("the label", on_change=on_change)

        c = self.get_delta_from_queue().new_element.text_area
        assert c.ignore_rerun is expected_ignore_rerun

    def test_on_change_invalid_mode_raises_exception(self) -> None:
        """Test that invalid on_change mode raises StreamlitValueError."""
        with pytest.raises(st.errors.StreamlitValueError) as exc_info:
            st.text_area("the label", on_change="invalid")

        assert "on_change" in str(exc_info.value)
        assert "'rerun'" in str(exc_info.value)
        assert "'ignore'" in str(exc_info.value)
        assert "a callback function" in str(exc_info.value)

    def test_on_change_non_string_value_raises_exception(self) -> None:
        """Test that a non-string, non-callable on_change raises StreamlitValueError."""
        with pytest.raises(st.errors.StreamlitValueError) as exc_info:
            st.text_area("the label", on_change=[])  # type: ignore[arg-type]

        assert "on_change" in str(exc_info.value)

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_on_change_ignore_allowed_inside_form(self) -> None:
        """Test that on_change='ignore' inside a form does not raise."""
        with st.form("form"):
            st.text_area("the label", on_change="ignore")

        c = self.get_delta_from_queue(1).new_element.text_area
        assert c.ignore_rerun is True

    def test_on_change_ignore_composes_with_required(self) -> None:
        """Test that on_change='ignore' and required set both proto fields."""
        st.text_area("the label", on_change="ignore", required=True)

        c = self.get_delta_from_queue().new_element.text_area
        assert c.ignore_rerun is True
        assert c.required is True


class SomeObj:
    pass


def test_text_input_interaction():
    """Test interactions with an empty text_area widget."""

    def script():
        import streamlit as st

        st.text_area("the label", value=None)

    at = AppTest.from_function(script).run()
    text_area = at.text_area[0]
    assert text_area.value is None

    # Input a value:
    at = text_area.input("Foo").run()
    text_area = at.text_area[0]
    assert text_area.value == "Foo"

    # # Clear the value
    at = text_area.set_value(None).run()
    text_area = at.text_area[0]
    assert text_area.value is None


def test_None_session_state_value_retained():
    def script():
        import streamlit as st

        if "text_area" not in st.session_state:
            st.session_state["text_area"] = None

        st.text_area("text_area", key="text_area")
        st.button("button")

    at = AppTest.from_function(script).run()
    at = at.button[0].click().run()
    assert at.text_area[0].value is None


def test_text_area_required_is_exposed_in_app_test() -> None:
    """AppTest exposes required, and an empty value is refused once filled.

    AppTest sends values through the same check a browser value passes.
    """

    def script():
        import streamlit as st

        st.text_area("the label", required=True)

    at = AppTest.from_function(script).run()
    text_area = at.text_area[0]
    assert text_area.required is True
    assert text_area.value == ""

    at = text_area.input("Foo").run()
    text_area = at.text_area[0]
    assert text_area.value == "Foo"

    at = text_area.set_value("").run()
    assert at.text_area[0].value == "Foo"
    at = at.text_area[0].set_value(" \n ").run()
    assert at.text_area[0].value == "Foo"
