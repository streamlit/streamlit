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

"""number_input unit test."""

import math
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.elements.lib.js_number import JSNumber
from streamlit.elements.widgets.number_input import _LOGGER, NumberInputSerde
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidMinMaxError,
    StreamlitInvalidWidthError,
    StreamlitMixedNumericTypesError,
    StreamlitValueAboveMaxError,
    StreamlitValueBelowMinError,
    StreamlitValueError,
)
from streamlit.proto.LabelVisibility_pb2 import LabelVisibility
from streamlit.proto.NumberInput_pb2 import NumberInput
from streamlit.proto.WidgetStates_pb2 import WidgetState
from streamlit.runtime.state.widget_checks import Violation
from streamlit.testing.v1.app_test import AppTest
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.elements.layout_test_utils import WidthConfigFields


class NumberInputTest(DeltaGeneratorTestCase):
    def test_data_type(self):
        """Test that NumberInput.type is set to the proper
        NumberInput.DataType value
        """
        st.number_input("Label", value=0)
        c = self.get_delta_from_queue().new_element.number_input
        assert c.data_type == NumberInput.INT
        # No user-provided bounds, so has_min/has_max are False even though the
        # proto still carries the safe-number sentinels for the input's attrs.
        assert not c.has_min
        assert c.min == JSNumber.MIN_SAFE_INTEGER
        assert not c.has_max
        assert c.max == JSNumber.MAX_SAFE_INTEGER

        st.number_input("Label", value=0.5)
        c = self.get_delta_from_queue().new_element.number_input
        assert c.data_type == NumberInput.FLOAT
        assert not c.has_min
        assert c.min == JSNumber.MIN_NEGATIVE_VALUE
        assert not c.has_max
        assert c.max == JSNumber.MAX_VALUE

    def test_min_value_zero_sets_default_value(self):
        st.number_input("Label", 0, 10)
        c = self.get_delta_from_queue().new_element.number_input
        assert c.default == 0  # the 0 we provided, not 0.0!

    def test_just_label(self):
        """Test that it can be called with no value."""
        st.number_input("the label")

        c = self.get_delta_from_queue().new_element.number_input
        assert c.label == "the label"
        assert (
            c.label_visibility.value == LabelVisibility.LabelVisibilityOptions.VISIBLE
        )
        assert c.default == 0.0
        assert c.HasField("default")
        assert not c.disabled
        assert not c.required
        assert c.placeholder == ""

    def test_just_disabled(self):
        """Test that it can be called with disabled param."""
        st.number_input("the label", disabled=True)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.disabled

    @parameterized.expand([(True,), (False,)])
    def test_required_sets_proto_field(self, required: bool) -> None:
        """Test that required is marshalled to the proto field."""
        st.number_input("the label", required=required)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.required is required

    def test_required_is_in_unkeyed_widget_id(self) -> None:
        """Test that toggling required without a key changes the widget ID."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.number_input("the label", required=False)
            id1 = self.get_delta_from_queue().new_element.number_input.id
            st.number_input("the label", required=True)
            id2 = self.get_delta_from_queue().new_element.number_input.id
            assert id1 != id2

    def test_required_not_in_keyed_widget_id(self) -> None:
        """With `key_as_main_identity`, the widget ID derives from the user key rather
        than command parameters. Changing `required` therefore preserves this ID.
        """
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.number_input("the label", key="number_input_key", required=False)
            id1 = self.get_delta_from_queue().new_element.number_input.id
            st.number_input("the label", key="number_input_key", required=True)
            id2 = self.get_delta_from_queue().new_element.number_input.id
            assert id1 == id2

    def test_placeholder(self):
        """Test that it can be called with placeholder param."""
        st.number_input("the label", placeholder="Type a number...")

        c = self.get_delta_from_queue().new_element.number_input
        assert c.placeholder == "Type a number..."

    def test_emoji_icon(self):
        """Test that it can be called with an emoji icon."""
        st.number_input("the label", icon="💵")

        c = self.get_delta_from_queue().new_element.number_input
        assert c.icon == "💵"

    def test_material_icon(self):
        """Test that it can be called with a material icon."""
        st.number_input("the label", icon=":material/attach_money:")

        c = self.get_delta_from_queue().new_element.number_input
        assert c.icon == ":material/attach_money:"

    def test_none_value(self):
        """Test that it can be called with None as value."""
        st.number_input("the label", value=None)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.label == "the label"
        # If a proto property is null is not determined by this value,
        # but by the check via the HasField method:
        assert c.default == 0.0
        assert not c.HasField("default")

    def test_none_value_with_int_min(self):
        """Test that it can be called with None as value and
        will be interpreted as integer if min_value is set to int."""
        st.number_input("the label", value=None, min_value=1)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.label == "the label"
        # If a proto property is null is not determined by this value,
        # but by the check via the HasField method:
        assert c.default == 0.0
        assert not c.HasField("default")
        assert c.has_min
        assert c.min == 1
        assert c.data_type == NumberInput.INT

    def test_default_value_when_min_is_passed(self):
        st.number_input("the label", min_value=1, max_value=10)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.label == "the label"
        assert c.default == 1

    def test_mixed_numeric_types_raises(self):
        """Mixing an int bound with a float bound raises a mixed-types error."""
        with pytest.raises(StreamlitMixedNumericTypesError):
            st.number_input("the label", min_value=1, max_value=2.0)

    def test_default_value_is_int_zero_with_only_int_step(self):
        """With only an int ``step`` (no value/min), the default value is int 0."""
        st.number_input("the label", step=1)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.default == 0
        assert c.format == "%d"

    def test_default_value_is_float_zero_with_only_float_step(self):
        """With only a float ``step`` (no value/min), the default value is float 0.0."""
        st.number_input("the label", step=1.0)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.default == 0.0

    def test_value_between_range(self):
        st.number_input("the label", 0, 11, 10)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.label == "the label"
        assert c.default == 10
        assert c.min == 0
        assert c.max == 11
        assert c.has_min
        assert c.has_max

    def test_default_step_when_a_value_is_int(self):
        st.number_input("the label", value=10)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.step == 1.0

    def test_default_step_when_a_value_is_float(self):
        st.number_input("the label", value=10.5)

        c = self.get_delta_from_queue().new_element.number_input
        assert f"{c.step:0.2f}" == "0.01"

    def test_default_format_int(self):
        st.number_input("the label", value=10)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.format == "%d"

    def test_default_format_float(self):
        st.number_input("the label", value=10.5)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.format == "%0.2f"

    def test_format_int_and_default_step(self):
        st.number_input("the label", value=10, format="%d")

        c = self.get_delta_from_queue().new_element.number_input
        assert c.format == "%d"
        assert c.step == 1

    def test_format_float_and_default_step(self):
        st.number_input("the label", value=10.0, format="%f")

        c = self.get_delta_from_queue().new_element.number_input
        assert c.format == "%f"
        assert f"{c.step:0.2f}" == "0.01"

    def test_accept_valid_formats(self):
        # note: We decided to accept %u even though it is slightly problematic.
        #       See https://github.com/streamlit/streamlit/pull/943
        SUPPORTED = "adifFeEgGuXxo"
        for char in SUPPORTED:
            st.number_input("any label", format="%" + char)
            c = self.get_delta_from_queue().new_element.number_input
            assert c.format == "%" + char

    def test_logs_warning_on_float_type_with_int_format(self):
        """Integer format with a float value logs a warning and still uses that format."""
        with self.assertLogs(_LOGGER) as logs:
            st.number_input("the label", value=5.0, format="%d")

        assert (
            "st.number_input value has type float, but format %d displays as integer."
            in logs.records[0].getMessage()
        )
        assert logs.records[0].stack_info is not None
        assert not any(
            delta.new_element.WhichOneof("type") == "alert"
            for delta in self.get_all_deltas_from_queue()
        )
        c = self.get_delta_from_queue().new_element.number_input
        assert c.format == "%d"

    def test_logs_warning_on_int_type_with_float_format(self):
        """Float format with an int value logs a warning and still uses that format."""
        with self.assertLogs(_LOGGER) as logs:
            st.number_input("the label", value=5, format="%0.2f")

        assert (
            "st.number_input value has type int so is displayed as int despite "
            "format string %0.2f." in logs.records[0].getMessage()
        )
        assert logs.records[0].stack_info is not None
        assert not any(
            delta.new_element.WhichOneof("type") == "alert"
            for delta in self.get_all_deltas_from_queue()
        )
        c = self.get_delta_from_queue().new_element.number_input
        assert c.format == "%0.2f"

    def test_error_on_unsupported_formatters(self):
        UNSUPPORTED = "pAn"
        for char in UNSUPPORTED:
            with pytest.raises(StreamlitAPIException):
                st.number_input("any label", value=3.14, format="%" + char)

    def test_error_on_invalid_formats(self):
        BAD_FORMATS = [
            "blah",
            "a%f",
            "a%.3f",
            "%d%d",
        ]
        for fmt in BAD_FORMATS:
            with pytest.raises(StreamlitAPIException):
                st.number_input("any label", value=3.14, format=fmt)

    def test_value_out_of_bounds(self):
        # Max int
        with pytest.raises(StreamlitAPIException) as exc:
            int_value = JSNumber.MAX_SAFE_INTEGER + 1
            st.number_input("Label", value=int_value)
        assert f"`value` ({int_value}) must be <= (1 << 53) - 1" == str(exc.value)

        # Min int
        with pytest.raises(StreamlitAPIException) as exc:
            int_value = JSNumber.MIN_SAFE_INTEGER - 1
            st.number_input("Label", value=int_value)
        assert f"`value` ({int_value}) must be >= -((1 << 53) - 1)" == str(exc.value)

        # Max float
        with pytest.raises(StreamlitAPIException) as exc:
            float_val = 2e308
            st.number_input("Label", value=float_val)
        assert f"`value` ({float_val}) must be <= 1.797e+308" == str(exc.value)

        # Min float
        with pytest.raises(StreamlitAPIException) as exc:
            float_val = -2e308
            st.number_input("Label", value=float_val)
        assert f"`value` ({float_val}) must be >= -1.797e+308" == str(exc.value)

    def test_min_and_max_setting_for_integer_inputs(self):
        """Test min & max set by user respected, otherwise use defaults."""
        st.number_input("Label", value=2, step=1, min_value=0, max_value=10)
        c = self.get_delta_from_queue().new_element.number_input
        assert c.min == 0
        assert c.max == 10

        st.number_input("Label", value=2, step=1, min_value=0)
        c = self.get_delta_from_queue().new_element.number_input
        assert c.min == 0
        assert c.max == JSNumber.MAX_SAFE_INTEGER

        st.number_input("Label", value=2, step=1, max_value=10)
        c = self.get_delta_from_queue().new_element.number_input
        assert c.min == JSNumber.MIN_SAFE_INTEGER
        assert c.max == 10

        st.number_input("Label", value=2, step=1)
        c = self.get_delta_from_queue().new_element.number_input
        assert c.min == JSNumber.MIN_SAFE_INTEGER
        assert c.max == JSNumber.MAX_SAFE_INTEGER

    def test_has_min_max_reflect_user_intent(self):
        """has_min/has_max must reflect whether the user explicitly set bounds,
        not the safe-number sentinels used to backfill unset bounds."""
        # No bounds provided: both flags are False.
        st.number_input("Label")
        c = self.get_delta_from_queue().new_element.number_input
        assert not c.has_min
        assert not c.has_max

        # Only min_value provided: has_min True, has_max False.
        st.number_input("Label", min_value=0)
        c = self.get_delta_from_queue().new_element.number_input
        assert c.has_min
        assert c.min == 0
        assert not c.has_max

        # Only max_value provided: has_max True, has_min False.
        st.number_input("Label", max_value=10)
        c = self.get_delta_from_queue().new_element.number_input
        assert not c.has_min
        assert c.has_max
        assert c.max == 10

        # Both bounds provided: both flags True.
        st.number_input("Label", min_value=0, max_value=10)
        c = self.get_delta_from_queue().new_element.number_input
        assert c.has_min
        assert c.has_max

    def test_outside_form(self):
        """Test that form id is marshalled correctly outside of a form."""

        st.number_input("foo")

        proto = self.get_delta_from_queue().new_element.number_input
        assert proto.form_id == ""

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_inside_form(self):
        """Test that form id is marshalled correctly inside of a form."""

        with st.form("form"):
            st.number_input("foo")

        # 2 elements will be created: form block, widget
        assert len(self.get_all_deltas_from_queue()) == 2

        form_proto = self.get_delta_from_queue(0).add_block
        number_input_proto = self.get_delta_from_queue(1).new_element.number_input
        assert number_input_proto.form_id == form_proto.form.form_id

    def test_inside_column(self):
        """Test that it works correctly inside of a column."""

        col1, _col2 = st.columns(2)
        with col1:
            st.number_input("foo", 0, 10)

        all_deltas = self.get_all_deltas_from_queue()

        # 4 elements will be created: 1 horizontal block, 2 columns, 1 widget
        assert len(all_deltas) == 4
        number_input_proto = self.get_delta_from_queue().new_element.number_input

        assert number_input_proto.label == "foo"
        assert number_input_proto.step == 1.0
        assert number_input_proto.default == 0

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    @patch("streamlit.elements.lib.policies.get_session_state")
    def test_no_warning_with_value_set_in_state(self, patched_get_session_state):
        mock_session_state = MagicMock()
        mock_session_state.is_new_state_value.return_value = True
        patched_get_session_state.return_value = mock_session_state

        st.number_input("the label", min_value=1, max_value=10, key="number_input")

        c = self.get_delta_from_queue().new_element.number_input
        assert c.label == "the label"
        assert c.default == 1

        # Assert that no warning delta is enqueued when setting the widget
        # value via st.session_state.
        assert len(self.get_all_deltas_from_queue()) == 1

    @parameterized.expand(
        [
            ("visible", LabelVisibility.LabelVisibilityOptions.VISIBLE),
            ("hidden", LabelVisibility.LabelVisibilityOptions.HIDDEN),
            ("collapsed", LabelVisibility.LabelVisibilityOptions.COLLAPSED),
        ]
    )
    def test_label_visibility(self, label_visibility_value, proto_value):
        """Test that it can be called with label_visibility param."""
        st.number_input("the label", label_visibility=label_visibility_value)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.label_visibility.value == proto_value

    def test_label_visibility_wrong_value(self):
        with pytest.raises(StreamlitValueError) as e:
            st.number_input("the label", label_visibility="wrong_value")  # type: ignore[call-arg]
        assert (
            str(e.value)
            == "Invalid `label_visibility` value. Supported values: 'visible', 'hidden', 'collapsed'."
        )

    def test_width_config_default(self):
        """Test that default width is 'stretch'."""
        st.number_input("the label")

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert c.width_config.use_stretch

    def test_width_config_pixel(self):
        """Test that pixel width works properly."""
        st.number_input("the label", width=100)

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert c.width_config.pixel_width == 100

    def test_width_config_stretch(self):
        """Test that 'stretch' width works properly."""
        st.number_input("the label", width="stretch")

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
            st.number_input("the label", width=width)

    def test_should_keep_type_of_return_value_after_rerun(self):
        # set the initial page script hash
        self.script_run_ctx.reset(page_script_hash=self.script_run_ctx.page_script_hash)
        # Generate widget id and reset context
        st.number_input("a number", min_value=1, max_value=100, key="number")
        widget_id = self.script_run_ctx.session_state.get_widget_states()[0].id
        self.script_run_ctx.reset(page_script_hash=self.script_run_ctx.page_script_hash)

        # Set the state of the widgets to the test state
        widget_state = WidgetState()
        widget_state.id = widget_id
        widget_state.double_value = 42.0
        self.script_run_ctx.session_state._state._new_widget_state.set_widget_from_proto(
            widget_state
        )

        # Render widget again with the same parameters
        number = st.number_input("a number", min_value=1, max_value=100, key="number")

        # Assert output
        assert number == 42
        assert type(number) is int

    @parameterized.expand(
        [
            # Integer tests
            (6, -10, 0, StreamlitValueAboveMaxError),
            (-11, -10, 0, StreamlitValueBelowMinError),
            # Float tests
            (6.0, -10.0, 0.0, StreamlitValueAboveMaxError),
            (-11.0, -10.0, 0.0, StreamlitValueBelowMinError),
        ]
    )
    def test_should_raise_exception_when_default_out_of_bounds_min_and_max_defined(
        self, value, min_value, max_value, expected_error
    ):
        with pytest.raises(expected_error):
            st.number_input(
                "My Label", value=value, min_value=min_value, max_value=max_value
            )

    def test_should_raise_exception_when_default_lt_min_and_max_is_none(self):
        value = -11.0
        min_value = -10.0
        with pytest.raises(StreamlitValueBelowMinError):
            st.number_input("My Label", value=value, min_value=min_value)

    def test_should_raise_exception_when_default_gt_max_and_min_is_none(self):
        value = 11
        max_value = 10
        with pytest.raises(StreamlitValueAboveMaxError):
            st.number_input("My Label", value=value, max_value=max_value)

    @parameterized.expand(
        [
            # Integer: value="min", an in-range-looking value, and None.
            (10, 1, "min"),
            (10, 1, 5),
            (10, 1, None),
            # Float: same value variants.
            (10.5, 1.0, "min"),
            (10.5, 1.0, 5.0),
            (10.5, 1.0, None),
        ]
    )
    def test_min_max_exception(self, min_value, max_value, value):
        """Inverted bounds raise StreamlitInvalidMinMaxError."""
        with pytest.raises(StreamlitInvalidMinMaxError, match="cannot be greater than"):
            st.number_input(
                "the label", min_value=min_value, max_value=max_value, value=value
            )

    @parameterized.expand(
        [
            (10, 10, "min"),
            (10, 10, 10),
            (10, 10, None),
            (1.5, 1.5, "min"),
            (1.5, 1.5, 1.5),
            (1.5, 1.5, None),
        ]
    )
    def test_min_equals_max_is_allowed(self, min_value, max_value, value):
        """Equal bounds remain a valid single-value range."""
        st.number_input(
            "the label", min_value=min_value, max_value=max_value, value=value
        )

        c = self.get_delta_from_queue().new_element.number_input
        assert c.min == min_value
        assert c.max == max_value

    def test_session_state_value_out_of_range_resets_to_default(self):
        """Test that out of range session_state values reset to default.

        When session_state is set to a value outside min/max bounds, the widget
        should reset to its default value (similar to dynamic options in selectbox).
        This supports dynamic min/max value changes.
        """
        # Value above max - should reset to default (min_value since value="min")
        st.session_state.number_input = 10
        result = st.number_input(
            "number_input", min_value=1, max_value=5, key="number_input"
        )
        assert result == 1  # Reset to min_value (default when value="min")

        # Value below min - should reset to default
        st.session_state.number_input_1 = 10
        result = st.number_input(
            "number_input_1", min_value=15, max_value=20, key="number_input_1"
        )
        assert result == 15  # Reset to min_value (default when value="min")

    def test_shows_cached_widget_replay_warning(self):
        """Test that a warning is shown when this widget is used inside a cached function."""
        st.cache_data(lambda: st.number_input("the label"))()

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
            st.number_input(
                label="Label 1",
                key="number_input_key",
                value=3,
                help="Help 1",
                disabled=False,
                width="stretch",
                on_change=lambda: None,
                args=("arg1", "arg2"),
                kwargs={"kwarg1": "kwarg1"},
                label_visibility="visible",
                placeholder="placeholder 1",
                format="%0.2f",
                icon=":material/attach_money:",
                min_value=0,
                max_value=10,
                step=1,
            )
            c1 = self.get_delta_from_queue().new_element.number_input
            id1 = c1.id

            # Second render with different params but same key - ID should be stable
            st.number_input(
                label="Label 2",
                key="number_input_key",
                value=7,
                help="Help 2",
                disabled=True,
                width=200,
                on_change=lambda: None,
                args=("arg_1", "arg_2"),
                kwargs={"kwarg_1": "kwarg_1"},
                label_visibility="hidden",
                placeholder="placeholder 2",
                format="%d",
                icon="💵",
                # Also change min_value, max_value, step - ID should still be stable
                min_value=1,
                max_value=20,
                step=2,
                required=True,
            )
            c2 = self.get_delta_from_queue().new_element.number_input
            id2 = c2.id
            assert id1 == id2


def test_number_input_interaction():
    """Test interactions with an empty number input widget."""

    def script():
        import streamlit as st

        st.number_input("the label", value=None)

    at = AppTest.from_function(script).run()
    number_input = at.number_input[0]
    assert number_input.value is None

    # Set the value to 10
    at = number_input.set_value(10).run()
    number_input = at.number_input[0]
    assert number_input.value == 10

    # # Increment the value
    at = number_input.increment().run()
    number_input = at.number_input[0]
    assert number_input.value == 10.01

    # # Clear the value
    at = number_input.set_value(None).run()
    number_input = at.number_input[0]
    assert number_input.value is None


def test_None_session_state_value_retained():
    def script():
        import streamlit as st

        if "number_input" not in st.session_state:
            st.session_state["number_input"] = None

        st.number_input("number_input", key="number_input")
        st.button("button")

    at = AppTest.from_function(script).run()
    at = at.button[0].click().run()
    assert at.number_input[0].value is None


def test_dynamic_min_value_resets_value_when_below_new_min():
    """Test that value resets to default when dynamically changing min_value makes current value invalid."""

    def script():
        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # New min_value=50 makes the previous value of 25 invalid
            value = st.number_input(
                "number", min_value=50, max_value=100, key="number", value=75
            )
        else:
            value = st.number_input(
                "number", min_value=0, max_value=100, key="number", value=50
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.number_input[0].value == 50

    # Set value to 25 (valid with min_value=0)
    at = at.number_input[0].set_value(25).run()
    assert at.number_input[0].value == 25

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # Now min_value=50, so 25 is invalid and should reset to default (75)
    assert at.number_input[0].value == 75


def test_dynamic_max_value_resets_value_when_above_new_max():
    """Test that value resets to default when dynamically changing max_value makes current value invalid."""

    def script():
        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # New max_value=50 makes the previous value of 75 invalid
            value = st.number_input(
                "number", min_value=0, max_value=50, key="number", value=25
            )
        else:
            value = st.number_input(
                "number", min_value=0, max_value=100, key="number", value=50
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.number_input[0].value == 50

    # Set value to 75 (valid with max_value=100)
    at = at.number_input[0].set_value(75).run()
    assert at.number_input[0].value == 75

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # Now max_value=50, so 75 is invalid and should reset to default (25)
    assert at.number_input[0].value == 25


def test_dynamic_bounds_preserves_valid_value():
    """Test that value is preserved when it remains valid after bound changes."""

    def script():
        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # Changing bounds but 50 is still valid (between 25-75)
            value = st.number_input(
                "number", min_value=25, max_value=75, key="number", value=50
            )
        else:
            value = st.number_input(
                "number", min_value=0, max_value=100, key="number", value=50
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.number_input[0].value == 50

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # 50 is still valid (between 25 and 75), so it should be preserved
    assert at.number_input[0].value == 50


def test_dynamic_bounds_with_float_values():
    """Test dynamic min/max value changes with float values."""

    def script():
        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # New min_value=5.0 makes the previous value of 2.5 invalid
            value = st.number_input(
                "number", min_value=5.0, max_value=10.0, key="number", value=7.5
            )
        else:
            value = st.number_input(
                "number", min_value=0.0, max_value=10.0, key="number", value=5.0
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.number_input[0].value == 5.0

    # Set value to 2.5 (valid with min_value=0.0)
    at = at.number_input[0].set_value(2.5).run()
    assert at.number_input[0].value == 2.5

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # Now min_value=5.0, so 2.5 is invalid and should reset to default (7.5)
    assert at.number_input[0].value == 7.5


class NumberInputBindQueryParamsTest(DeltaGeneratorTestCase):
    """Tests for number_input bind='query-params' functionality."""

    def test_bind_query_params_sets_query_param_key(self):
        """Test that bind='query-params' with a key sets query_param_key in proto."""
        st.number_input("the label", key="my_key", bind="query-params")

        c = self.get_delta_from_queue().new_element.number_input
        assert c.query_param_key == "my_key"

    def test_bind_query_params_without_key_raises_exception(self):
        """Test that bind='query-params' without a key raises an exception."""
        with pytest.raises(StreamlitAPIException, match=r"must have a unique 'key'"):
            st.number_input("the label", bind="query-params")

    def test_no_bind_does_not_set_query_param_key(self):
        """Test that without bind parameter, query_param_key is not set."""
        st.number_input("the label", key="my_key", value=0)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.query_param_key == ""
        assert c.label == "the label"
        assert c.default == 0

    def test_invalid_bind_value_raises_exception(self):
        """Test that an invalid bind value raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError, match=r"Invalid `bind` value"):
            st.number_input("the label", key="my_key", bind="invalid-value")

    def test_bind_query_params_with_int_value(self):
        """Test that bind works with integer values."""
        st.number_input("the label", value=42, key="my_key", bind="query-params")

        c = self.get_delta_from_queue().new_element.number_input
        assert c.query_param_key == "my_key"
        assert c.data_type == NumberInput.INT

    def test_bind_query_params_with_float_value(self):
        """Test that bind works with float values."""
        st.number_input("the label", value=3.14, key="my_key", bind="query-params")

        c = self.get_delta_from_queue().new_element.number_input
        assert c.query_param_key == "my_key"
        assert c.data_type == NumberInput.FLOAT

    def test_bind_query_params_with_min_max(self):
        """Test that bind works with min/max constraints."""
        st.number_input(
            "the label",
            min_value=0,
            max_value=100,
            value=50,
            key="my_key",
            bind="query-params",
        )

        c = self.get_delta_from_queue().new_element.number_input
        assert c.query_param_key == "my_key"
        assert c.has_min
        assert c.min == 0
        assert c.has_max
        assert c.max == 100


class NumberInputOnChangeModeTest(DeltaGeneratorTestCase):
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
    ):
        """Test that on_change modes correctly set the ignore_rerun proto field."""
        st.number_input("the label", on_change=on_change)

        c = self.get_delta_from_queue().new_element.number_input
        assert c.ignore_rerun is expected_ignore_rerun

    def test_on_change_invalid_mode_raises_exception(self):
        """Test that invalid on_change mode raises StreamlitValueError."""
        with pytest.raises(st.errors.StreamlitValueError) as exc_info:
            st.number_input("the label", on_change="invalid")

        assert "on_change" in str(exc_info.value)
        assert "'rerun'" in str(exc_info.value)
        assert "'ignore'" in str(exc_info.value)
        assert "a callback function" in str(exc_info.value)

    def test_on_change_non_string_value_raises_exception(self):
        """Test that a non-string, non-callable on_change raises StreamlitValueError."""
        with pytest.raises(st.errors.StreamlitValueError) as exc_info:
            st.number_input("the label", on_change=[])  # type: ignore[arg-type]

        assert "on_change" in str(exc_info.value)

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_on_change_ignore_allowed_inside_form(self):
        """Test that on_change='ignore' inside a form does not raise."""
        with st.form("form"):
            st.number_input("the label", on_change="ignore")

        c = self.get_delta_from_queue(1).new_element.number_input
        assert c.ignore_rerun is True


@pytest.mark.parametrize(
    ("ui_value", "expected"),
    [
        (None, 50),
        (42.0, 42),
        # A conversion, so a URL value of 2.9 still seeds 2.
        (2.9, 2),
        # Out of range is validate's to refuse, so it passes through.
        (150, 150),
        (-50, -50),
    ],
)
def test_serde_deserialize_converts_and_never_replaces(
    ui_value: float | None, expected: int
) -> None:
    """An integer input truncates to int but never falls back to its default."""
    serde = NumberInputSerde(
        value=50, data_type=NumberInput.INT, min_value=0, max_value=100
    )
    result = serde.deserialize(ui_value)
    assert result == expected
    assert type(result) is int


@pytest.mark.parametrize("data_type", [NumberInput.INT, NumberInput.FLOAT])
@pytest.mark.parametrize(
    "ui_value",
    [math.nan, math.inf, -math.inf],
    ids=["nan", "positive_inf", "negative_inf"],
)
def test_serde_deserialize_passes_a_non_finite_number_through(
    data_type: int, ui_value: float
) -> None:
    """NaN and infinity reach validate unconverted, even for an integer input.

    ``int(math.inf)`` would raise ``OverflowError`` for a URL value.
    """
    serde = NumberInputSerde(value=0, data_type=data_type, min_value=0, max_value=1)
    assert serde.deserialize(ui_value) is ui_value


_OUT_OF_RANGE = Violation("out_of_range", {"min_value": 0, "max_value": 100})
_NOT_FINITE = Violation("malformed", {"expected": "a finite number"})


@pytest.mark.parametrize(
    ("data_type", "ui_value", "expected"),
    [
        (NumberInput.INT, None, None),
        (NumberInput.INT, 50, None),
        # The bounds are inclusive, and a double holding a whole number is fine.
        (NumberInput.INT, 0, None),
        (NumberInput.INT, 100.0, None),
        (NumberInput.INT, 150, _OUT_OF_RANGE),
        (NumberInput.INT, -50, _OUT_OF_RANGE),
        (NumberInput.INT, 2.5, Violation("malformed", {"expected": "a whole number"})),
        (NumberInput.INT, math.inf, _NOT_FINITE),
        (NumberInput.FLOAT, 2.5, None),
        (NumberInput.FLOAT, math.nan, _NOT_FINITE),
        (NumberInput.FLOAT, -math.inf, _NOT_FINITE),
        (NumberInput.FLOAT, 100.5, _OUT_OF_RANGE),
    ],
)
def test_serde_validate(
    data_type: int, ui_value: float | None, expected: Violation | None
) -> None:
    """A finite number within the bounds, and a whole one for an integer input."""
    serde = NumberInputSerde(value=50, data_type=data_type, min_value=0, max_value=100)
    assert serde.validate(ui_value) == expected


_SAFE = 2**53 - 1


@pytest.mark.parametrize(
    ("has_min", "has_max", "ui_value", "expected"),
    [
        # Only the bounds the author set are named.
        (
            True,
            False,
            -1,
            Violation("out_of_range", {"min_value": 0, "max_value": None}),
        ),
        (
            False,
            True,
            2**53,
            Violation("out_of_range", {"min_value": None, "max_value": 100}),
        ),
        # Past a limit that stands in for an unset bound, nothing names a bound.
        (
            True,
            False,
            2**60,
            Violation(
                "malformed",
                {
                    "expected": f"a whole number up to {_SAFE}, the largest a "
                    "browser holds exactly"
                },
            ),
        ),
        (
            False,
            False,
            -(2**60),
            Violation(
                "malformed",
                {
                    "expected": f"a whole number down to {-_SAFE}, the smallest a "
                    "browser holds exactly"
                },
            ),
        ),
        (False, False, _SAFE, None),
    ],
)
def test_serde_validate_names_only_the_bounds_the_author_set(
    has_min: bool, has_max: bool, ui_value: int, expected: Violation | None
) -> None:
    """An unset bound is the JavaScript safe-integer limit, which is no author's bound."""
    serde = NumberInputSerde(
        value=50,
        data_type=NumberInput.INT,
        min_value=0 if has_min else -_SAFE,
        max_value=100 if has_max else _SAFE,
        has_min=has_min,
        has_max=has_max,
    )
    assert serde.validate(ui_value) == expected


@pytest.mark.parametrize(
    ("default", "required", "ui_value", "expected"),
    [
        # An unset value reads as the default, so it empties the input only
        # without one.
        (None, True, None, Violation("empty_required")),
        (5, True, None, None),
        (None, False, None, None),
        # Zero is a number, not an empty value.
        (None, True, 0, None),
    ],
)
def test_serde_validate_refuses_emptying_a_required_input(
    default: int | None,
    required: bool,
    ui_value: int | None,
    expected: Violation | None,
) -> None:
    """A required number input cannot be emptied."""
    serde = NumberInputSerde(
        value=default,
        data_type=NumberInput.INT,
        min_value=0,
        max_value=100,
        required=required,
    )
    assert serde.validate(ui_value) == expected


@pytest.mark.parametrize("raw_value", ["inf", "-inf"])
def test_bound_int_input_resets_non_finite_query_param(raw_value: str) -> None:
    """Test that ?key=inf resets a URL-bound INT input and clears the param."""

    def script():
        import streamlit as st

        st.number_input(
            "n", min_value=0, max_value=100, value=50, key="n", bind="query-params"
        )

    at = AppTest.from_function(script)
    at.query_params["n"] = raw_value
    at.run()

    assert not at.exception
    assert at.number_input(key="n").value == 50
    assert "n" not in at.query_params
