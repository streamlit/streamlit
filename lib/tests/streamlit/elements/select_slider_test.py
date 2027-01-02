# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

"""slider unit test."""

import re
from dataclasses import dataclass
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.elements.widgets.select_slider import SelectSliderSerde
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitDefaultNotInOptionsError,
    StreamlitInvalidWidthError,
    StreamlitMissingRequiredParameterError,
    StreamlitValueError,
)
from streamlit.proto.LabelVisibility_pb2 import LabelVisibility
from streamlit.proto.WidgetStates_pb2 import WidgetState
from streamlit.runtime.state.widget_checks import Violation
from streamlit.testing.v1.app_test import AppTest
from streamlit.testing.v1.util import patch_config_options
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.data_test_cases import (
    SHARED_TEST_CASES,
    CaseMetadata,
)
from tests.streamlit.elements.layout_test_utils import WidthConfigFields


class SliderTest(DeltaGeneratorTestCase):
    """Test ability to marshall select slider protos."""

    def test_no_value(self):
        """Test that it can be called with no value."""
        st.select_slider("the label", options=["red", "orange", "yellow"])

        c = self.get_delta_from_queue().new_element.slider
        assert c.label == "the label"
        assert (
            c.label_visibility.value == LabelVisibility.LabelVisibilityOptions.VISIBLE
        )
        assert c.default == [0]
        assert c.min == 0
        assert c.max == 2
        assert c.step == 1

    def test_just_disabled(self):
        """Test that it can be called with disabled param."""
        st.select_slider(
            "the label", options=["red", "orange", "yellow"], disabled=True
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.disabled

    @parameterized.expand(
        SHARED_TEST_CASES,
    )
    def test_option_types(self, name: str, input_data: Any, metadata: CaseMetadata):
        """Test that it supports different types of options."""
        if len(metadata.expected_sequence) == 0:
            # Empty option sequences are not supported
            # in select slider -> skip the test
            with pytest.raises(StreamlitAPIException):
                st.select_slider("the label", input_data)
            return

        st.select_slider("the label", input_data)

        c = self.get_delta_from_queue().new_element.slider
        assert c.label == "the label"
        assert {str(item) for item in c.options} == {
            str(item) for item in metadata.expected_sequence
        }

    @parameterized.expand(
        [("red", [1, 2, 3], "red"), (("red", "green"), ["red", 2, 3], "green")]
    )
    def test_invalid_values(self, value, options, missing_value):
        """Test that it names the value that is not among the options."""
        with pytest.raises(
            StreamlitDefaultNotInOptionsError,
            match=re.escape(f"'{missing_value}' is not part of the options"),
        ):
            st.select_slider("the label", value=value, options=options)

    def test_invalid_options(self):
        """Test that it raises an error on an empty options"""
        with pytest.raises(StreamlitMissingRequiredParameterError) as exc:
            st.select_slider("the label", options=[])
        assert "Provide at least one option" in str(exc.value)

    def test_none_value(self):
        """Test that it allows None as a valid option"""
        st.select_slider("the label", options=[1, None, 3])
        c = self.get_delta_from_queue().new_element.slider
        assert c.default == [1]

    def test_range(self):
        """Test that a range is specified correctly."""
        st.select_slider(
            "the label", value=("red", "yellow"), options=["red", "orange", "yellow"]
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.default == [0, 2]

    def test_range_out_of_order(self):
        """Test a range that is out of order."""
        st.select_slider(
            "the label", value=("yellow", "red"), options=["red", "orange", "yellow"]
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.default == [0, 2]

    def test_range_session_state(self):
        """Test a range set by session state."""
        state = st.session_state
        state["colors"] = ("red", "orange")

        colors = st.select_slider(
            "select colors",
            options=["red", "orange", "yellow"],
            key="colors",
        )

        assert colors == ("red", "orange")

    def test_format_func(self):
        """Test that format_func sends down correct strings of the options."""
        DAYS_OF_WEEK = [
            "Sunday",
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
        ]
        st.select_slider(
            "the label",
            value=1,
            options=[0, 1, 2, 3, 4, 5, 6],
            format_func=lambda x: DAYS_OF_WEEK[x],
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.default == [1]
        assert c.options == DAYS_OF_WEEK

    def test_numpy_array_no_value(self):
        """Test that it can be called with options=numpy array, no value"""
        st.select_slider("the label", options=np.array([1, 2, 3, 4]))

        c = self.get_delta_from_queue().new_element.slider
        assert c.default == [0]

    def test_numpy_array_with_value(self):
        """Test that it can be called with options=numpy array"""
        st.select_slider("the label", value=3, options=np.array([1, 2, 3, 4]))

        c = self.get_delta_from_queue().new_element.slider
        assert c.default == [2]

    def test_numpy_array_with_range(self):
        """Test that it can be called with options=numpy array, value=range"""
        st.select_slider(
            "the label", value=(2, 5), options=np.array([1, 2, 3, 4, 5, 6])
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.default == [1, 4]

    def test_numpy_array_with_invalid_value(self):
        """Test that it raises an error on invalid value"""
        with pytest.raises(
            StreamlitDefaultNotInOptionsError, match="'10' is not part of the options"
        ):
            st.select_slider(
                "the label", value=10, options=np.array([1, 2, 3, 4, 5, 6])
            )

    def test_pandas_series_no_value(self):
        """Test that it can be called with options=pandas series, no value"""
        st.select_slider("the label", options=pd.Series([1, 2, 3, 4, 5]))

        c = self.get_delta_from_queue().new_element.slider
        assert c.default == [0]

    def test_pandas_series_with_value(self):
        """Test that it can be called with options=pandas series"""
        st.select_slider("the label", value=3, options=pd.Series([1, 2, 3, 4, 5]))

        c = self.get_delta_from_queue().new_element.slider
        assert c.default == [2]

    def test_pandas_series_with_range(self):
        """Test that it can be called with options=pandas series, value=range"""
        st.select_slider(
            "the label", value=(2, 5), options=pd.Series([1, 2, 3, 4, 5, 6])
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.default == [1, 4]

    def test_pandas_series_with_invalid_value(self):
        """Test that it raises an error on invalid value"""
        with pytest.raises(
            StreamlitDefaultNotInOptionsError, match="'10' is not part of the options"
        ):
            st.select_slider(
                "the label", value=10, options=pd.Series([1, 2, 3, 4, 5, 6])
            )

    def test_outside_form(self):
        """Test that form id is marshalled correctly outside of a form."""

        st.select_slider("foo", ["bar", "baz"])

        proto = self.get_delta_from_queue().new_element.slider
        assert proto.form_id == ""

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_inside_form(self):
        """Test that form id is marshalled correctly inside of a form."""

        with st.form("form"):
            st.select_slider("foo", ["bar", "baz"])

        # 2 elements will be created: form block, widget
        assert len(self.get_all_deltas_from_queue()) == 2

        form_proto = self.get_delta_from_queue(0).add_block
        select_slider_proto = self.get_delta_from_queue(1).new_element.slider
        assert select_slider_proto.form_id == form_proto.form.form_id

    @parameterized.expand(
        [
            ("visible", LabelVisibility.LabelVisibilityOptions.VISIBLE),
            ("hidden", LabelVisibility.LabelVisibilityOptions.HIDDEN),
            ("collapsed", LabelVisibility.LabelVisibilityOptions.COLLAPSED),
        ]
    )
    def test_label_visibility(self, label_visibility_value, proto_value):
        """Test that it can be called with label_visibility param."""
        st.select_slider(
            "the label",
            options=["red", "orange"],
            label_visibility=label_visibility_value,
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.label_visibility.value == proto_value

    def test_label_visibility_wrong_value(self):
        with pytest.raises(StreamlitValueError) as e:
            st.select_slider(
                "the label", options=["red", "orange"], label_visibility="wrong_value"
            )
        assert (
            str(e.value)
            == "Invalid `label_visibility` value. Supported values: 'visible', 'hidden', 'collapsed'."
        )

    def test_shows_cached_widget_replay_warning(self):
        """Test that a warning is shown when this widget is used inside a cached function."""
        st.cache_data(lambda: st.select_slider("the label", ["option 1", "option 2"]))()

        # The widget itself is still created, so we need to go back one element more:
        el = self.get_delta_from_queue(-3).new_element.exception
        assert el.type == "CachedWidgetWarning"
        assert el.is_warning

    def test_stable_id_with_key_non_whitelisted_params(self):
        """Changing non-whitelisted params should not change the ID when key is provided."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.select_slider(
                label="Label 1",
                key="select_slider_key3",
                value="green",
                help="Help 1",
                disabled=False,
                width="stretch",
                on_change=lambda: None,
                args=("arg1", "arg2"),
                kwargs={"kwarg1": "kwarg1"},
                label_visibility="visible",
                options=["red", "green", "blue"],
                format_func=lambda x: x.capitalize(),
            )
            c1 = self.get_delta_from_queue().new_element.slider
            id1 = c1.id

            st.select_slider(
                label="Label 2",
                key="select_slider_key3",
                value="red",
                help="Help 2",
                disabled=True,
                width=300,
                on_change=lambda: None,
                args=("arg_1", "arg_2"),
                kwargs={"kwarg_1": "kwarg_1"},
                label_visibility="hidden",
                format_func=lambda x: x.capitalize(),
                options=["red", "green", "blue"],
            )
            c2 = self.get_delta_from_queue().new_element.slider
            id2 = c2.id
            assert id1 == id2

    def test_stable_id_with_key_when_options_change(self):
        """With key_as_main_identity=True, ID should remain stable when options change."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.select_slider(
                label="Label",
                key="select_slider_key4",
                options=["a", "b", "c", "d"],
            )
            c1 = self.get_delta_from_queue().new_element.slider
            id1 = c1.id

            # Change options - ID should remain stable because key_as_main_identity=True
            st.select_slider(
                label="Label",
                key="select_slider_key4",
                options=["a", "bb", "c"],
            )
            c2 = self.get_delta_from_queue().new_element.slider
            id2 = c2.id
            assert id1 == id2

    def test_stable_id_with_key_when_format_func_changes(self):
        """With key_as_main_identity=True, ID should remain stable when format_func changes."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.select_slider(
                label="Label",
                key="select_slider_key5",
                options=["a", "b", "c"],
                format_func=lambda x: x.lower(),
            )
            c1 = self.get_delta_from_queue().new_element.slider
            id1 = c1.id

            # Change format_func - ID should remain stable
            st.select_slider(
                label="Label",
                key="select_slider_key5",
                options=["a", "b", "c"],
                format_func=lambda x: x.upper(),
            )
            c2 = self.get_delta_from_queue().new_element.slider
            id2 = c2.id
            assert id1 == id2


def test_select_slider_enum_coercion():
    """Test E2E Enum Coercion on a select_slider."""

    def script():
        from enum import Enum

        import streamlit as st

        class EnumA(Enum):
            A = 1
            B = 2
            C = 3

        selected = st.select_slider("my_enum", EnumA, value=EnumA.A)
        st.text(id(selected.__class__))
        st.text(id(EnumA))
        st.text(selected in EnumA)

    at = AppTest.from_function(script).run()

    def test_enum():
        select_slider = at.select_slider[0]
        original_class = select_slider.value.__class__
        select_slider.set_value(original_class.C).run()
        assert at.text[0].value == at.text[1].value, "Enum Class ID not the same"
        assert at.text[2].value == "True", "Not all enums found in class"

    with patch_config_options({"runner.enumCoercion": "nameOnly"}):
        test_enum()
    with (
        patch_config_options({"runner.enumCoercion": "off"}),
        pytest.raises(AssertionError),
    ):
        test_enum()  # expect a failure with the config value off.


def test_select_slider_enum_coercion_multivalue():
    """Test E2E Enum Coercion on a select_slider with range values."""

    def script():
        from enum import Enum

        import streamlit as st

        class EnumA(Enum):
            A = 1
            B = 2
            C = 3

        selected_list = st.select_slider("my_enum", EnumA, value=[EnumA.A, EnumA.C])
        st.text(id(selected_list[0].__class__))
        st.text(id(EnumA))
        st.text(all(selected in EnumA for selected in selected_list))

    at = AppTest.from_function(script).run()

    def test_enum():
        select_slider = at.select_slider[0]
        original_class = select_slider.value[0].__class__
        select_slider.set_value([original_class.A, original_class.B]).run()
        assert at.text[0].value == at.text[1].value, "Enum Class ID not the same"
        assert at.text[2].value == "True", "Not all enums found in class"

    with patch_config_options({"runner.enumCoercion": "nameOnly"}):
        test_enum()
    with (
        patch_config_options({"runner.enumCoercion": "off"}),
        pytest.raises(AssertionError),
    ):
        test_enum()  # expect a failure with the config value off.


class SelectSliderWidthTest(DeltaGeneratorTestCase):
    def test_select_slider_with_width_pixels(self):
        """Test that select_slider can be displayed with a specific width in pixels."""
        st.select_slider("Label", options=["a", "b", "c"], width=500)
        element = self.get_delta_from_queue().new_element
        assert (
            element.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert element.width_config.pixel_width == 500

    def test_select_slider_with_width_stretch(self):
        """Test that select_slider can be displayed with a width of 'stretch'."""
        st.select_slider("Label", options=["a", "b", "c"], width="stretch")
        element = self.get_delta_from_queue().new_element
        assert (
            element.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert element.width_config.use_stretch is True

    def test_select_slider_with_default_width(self):
        """Test that the default width is used when not specified."""
        st.select_slider("Label", options=["a", "b", "c"])
        element = self.get_delta_from_queue().new_element
        assert (
            element.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert element.width_config.use_stretch is True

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
            st.select_slider("the label", options=["a", "b", "c"], width=invalid_width)


def test_select_slider_dynamic_options_preserves_valid_selection():
    """Test that changing options dynamically preserves a valid selection."""

    def script():
        import streamlit as st

        if "use_alt_options" not in st.session_state:
            st.session_state.use_alt_options = False

        if st.session_state.use_alt_options:
            # "alpha" and "delta" are shared between both option sets
            options = ["alpha", "beta", "gamma", "delta"]
        else:
            options = ["alpha", "bravo", "charlie", "delta", "echo"]

        selected = st.select_slider("Test", options=options, key="test_slider")
        st.write(f"Selected: {selected}")

    at = AppTest.from_function(script).run()
    assert at.select_slider[0].value == "alpha"

    # Select "bravo" which only exists in the first option set
    at.select_slider[0].set_value("bravo").run()
    assert at.select_slider[0].value == "bravo"
    assert "Selected: bravo" in at.get("markdown")[-1].value
    # Negative assertion: "alpha" should no longer be selected
    assert at.select_slider[0].value != "alpha"

    # Switch to alternative options - "bravo" doesn't exist, should reset to "alpha"
    at.session_state.use_alt_options = True
    at = at.run()
    assert at.select_slider[0].value == "alpha"
    assert "Selected: alpha" in at.get("markdown")[-1].value
    # Negative assertion: "bravo" should not be preserved
    assert at.select_slider[0].value != "bravo"
    assert "Selected: bravo" not in at.get("markdown")[-1].value

    # Select "delta" which exists in both option sets (and is not the default)
    at.select_slider[0].set_value("delta").run()
    assert at.select_slider[0].value == "delta"

    # Switch back to original options - "delta" should be preserved
    at.session_state.use_alt_options = False
    at = at.run()
    assert at.select_slider[0].value == "delta"


def test_select_slider_dynamic_options_range_resets_when_invalid():
    """Test that range slider resets when options change and values become invalid."""

    def script():
        import streamlit as st

        if "use_alt_options" not in st.session_state:
            st.session_state.use_alt_options = False

        if st.session_state.use_alt_options:
            options = ["x", "y", "z"]
            default = ("x", "z")
        else:
            options = ["a", "b", "c", "d", "e"]
            default = ("a", "e")

        selected = st.select_slider(
            "Test Range", options=options, value=default, key="test_range"
        )
        st.write(f"Range: {selected}")

    at = AppTest.from_function(script).run()
    assert at.select_slider[0].value == ("a", "e")

    # Switch to alternative options - neither "a" nor "e" exists, should reset to default
    at.session_state.use_alt_options = True
    at = at.run()
    assert at.select_slider[0].value == ("x", "z")
    # Negative assertion: old range values should not be preserved
    assert at.select_slider[0].value != ("a", "e")


def test_select_slider_dynamic_options_with_format_func():
    """Test that dynamic options work correctly with format_func."""

    def script():
        import streamlit as st

        if "use_alt_options" not in st.session_state:
            st.session_state.use_alt_options = False

        def fmt(x):
            return f"Option {x}"

        if st.session_state.use_alt_options:
            options = [1, 2, 3]
        else:
            options = [1, 2, 3, 4, 5]

        selected = st.select_slider(
            "Test", options=options, format_func=fmt, key="test_fmt"
        )
        st.write(f"Selected: {selected}")

    at = AppTest.from_function(script).run()
    assert at.select_slider[0].value == 1

    # Select option 4 which only exists in the first option set
    at.select_slider[0].set_value(4).run()
    assert at.select_slider[0].value == 4

    # Switch to alternative options - 4 doesn't exist, should reset to 1
    at.session_state.use_alt_options = True
    at = at.run()
    assert at.select_slider[0].value == 1
    # Negative assertion: value 4 should not be preserved
    assert at.select_slider[0].value != 4


def test_select_slider_dynamic_options_with_enum():
    """Test that dynamic options work correctly with Enum values."""
    from enum import Enum

    # Define enums at module level for serialization
    class ColorA(Enum):
        RED = "red"
        GREEN = "green"
        BLUE = "blue"

    class ColorB(Enum):
        GREEN = "green"
        YELLOW = "yellow"
        PURPLE = "purple"

    def script():
        from enum import Enum

        import streamlit as st

        class ColorA(Enum):
            RED = "red"
            GREEN = "green"
            BLUE = "blue"

        class ColorB(Enum):
            GREEN = "green"
            YELLOW = "yellow"
            PURPLE = "purple"

        if "use_alt_options" not in st.session_state:
            st.session_state.use_alt_options = False

        if st.session_state.use_alt_options:
            options = list(ColorB)
        else:
            options = list(ColorA)

        selected = st.select_slider("Color", options=options, key="color_slider")
        st.write(f"Selected: {selected.name}")

    at = AppTest.from_function(script).run()
    # Initial value is ColorA.RED
    assert "Selected: RED" in at.get("markdown")[-1].value

    # Select ColorA.BLUE which only exists in ColorA
    at.select_slider[0].set_value(ColorA.BLUE).run()
    assert "Selected: BLUE" in at.get("markdown")[-1].value

    # Switch to ColorB - BLUE doesn't exist, should reset to GREEN (first option)
    at.session_state.use_alt_options = True
    at = at.run()
    assert "Selected: GREEN" in at.get("markdown")[-1].value
    # Negative assertion: BLUE should not be preserved
    assert "Selected: BLUE" not in at.get("markdown")[-1].value


def test_select_slider_format_func_multiple_runs():
    """Regression test for GitHub issue #13832.

    Ensures that select_slider with format_func works correctly on subsequent
    AppTest runs. The bug occurred because the testing framework was applying
    format_func to options that were already formatted strings in the proto,
    causing a ValueError on the second run. This test implicitly validates
    that no ValueError is raised during subsequent runs.
    """

    def script():
        import streamlit as st

        st.select_slider(
            "Percentage",
            value=0.40,
            options=(0.00, 0.20, 0.40, 0.45),
            format_func="{:.0%}".format,
        )
        st.select_slider(
            "Range",
            value=(0.20, 0.45),
            options=(0.00, 0.20, 0.40, 0.45),
            format_func="{:.0%}".format,
        )

    # First run
    at = AppTest.from_function(script).run()
    assert at.select_slider[0].value == 0.40
    assert at.select_slider[1].value == (0.20, 0.45)

    # Second run - this failed before the fix with:
    # ValueError: Unknown format code '%' for object of type 'str'
    at = at.run()
    assert at.select_slider[0].value == 0.40
    assert at.select_slider[1].value == (0.20, 0.45)

    # Third run to ensure stability
    at = at.run()
    assert at.select_slider[0].value == 0.40
    assert at.select_slider[1].value == (0.20, 0.45)

    # Test changing values and re-running
    at.select_slider[0].set_value(0.20)
    at.select_slider[1].set_range(0.00, 0.40)
    at = at.run()
    assert at.select_slider[0].value == 0.20
    assert at.select_slider[1].value == (0.00, 0.40)

    # Another run after value change
    at = at.run()
    assert at.select_slider[0].value == 0.20
    assert at.select_slider[1].value == (0.00, 0.40)


class SelectSliderBindQueryParamsTest(DeltaGeneratorTestCase):
    """Tests for select_slider bind='query-params' functionality."""

    def test_bind_query_params_sets_query_param_key(self):
        """Test that bind='query-params' with a key sets query_param_key in proto."""
        st.select_slider(
            "the label",
            options=["a", "b", "c"],
            key="my_key",
            bind="query-params",
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.query_param_key == "my_key"

    def test_bind_query_params_without_key_raises_exception(self):
        """Test that bind='query-params' without a key raises an exception."""
        with pytest.raises(StreamlitAPIException, match=r"must have a unique 'key'"):
            st.select_slider("the label", options=["a", "b", "c"], bind="query-params")

    def test_no_bind_does_not_set_query_param_key(self):
        """Test that without bind parameter, query_param_key is not set."""
        st.select_slider("the label", options=["a", "b", "c"], key="my_key")

        c = self.get_delta_from_queue().new_element.slider
        assert c.query_param_key == ""

    def test_invalid_bind_value_raises_exception(self):
        """Test that an invalid bind value raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError, match=r"Invalid `bind` value"):
            st.select_slider(
                "the label",
                options=["a", "b"],
                key="my_key",
                bind="invalid-value",
            )

    def test_bind_with_format_func(self):
        """Test that bind works with format_func."""
        st.select_slider(
            "the label",
            options=["cat", "dog", "bird"],
            format_func=str.upper,
            key="my_key",
            bind="query-params",
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.query_param_key == "my_key"
        assert list(c.options) == ["CAT", "DOG", "BIRD"]

    def test_bind_with_range_value(self):
        """Test that bind works with range values."""
        st.select_slider(
            "the label",
            options=["a", "b", "c", "d", "e"],
            value=("b", "d"),
            key="my_key",
            bind="query-params",
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.query_param_key == "my_key"
        assert list(c.default) == [1, 3]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # Known single option -> matched via the formatted-index lookup.
        ("b", ["b"]),
        # Unknown single value -> formatted string is returned as a single-item list.
        ("z", ["z"]),
        # Range/sequence value -> each element is formatted individually.
        (["a", "c"], ["a", "c"]),
    ],
)
def test_select_slider_serde_serialize(
    value: str | list[str], expected: list[str]
) -> None:
    """serialize handles known singles, unknown singles, and range sequences."""
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "b", "c"],
        formatted_options=["a", "b", "c"],
        formatted_option_to_index={"a": 0, "b": 1, "c": 2},
        default_indices=[0],
    )
    assert serde.serialize(value) == expected


def test_select_slider_serde_serialize_sequence_when_format_func_rejects_it() -> None:
    """A sequence ``format_func`` cannot label is serialized item by item."""
    labels = {"a": "A", "b": "B"}
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "b"],
        formatted_options=["A", "B"],
        formatted_option_to_index={"A": 0, "B": 1},
        default_indices=[0],
        # Raises KeyError for the tuple itself, but not for its items.
        format_func=lambda option: labels[option],
    )

    assert serde.serialize(("a", "b")) == ["A", "B"]


def test_select_slider_serde_deserialize_none_returns_single_default() -> None:
    """deserialize(None) returns the single-value default for a non-range serde."""
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "b", "c"],
        formatted_options=["a", "b", "c"],
        formatted_option_to_index={"a": 0, "b": 1, "c": 2},
        default_indices=[1],
    )
    assert serde.deserialize(None) == "b"


def test_select_slider_serde_deserialize_none_returns_range_default() -> None:
    """deserialize(None) returns the range default for a range serde."""
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "b", "c", "d"],
        formatted_options=["a", "b", "c", "d"],
        formatted_option_to_index={"a": 0, "b": 1, "c": 2, "d": 3},
        default_indices=[0, 3],
    )
    assert serde.deserialize(None) == ("a", "d")


@pytest.mark.parametrize(
    ("default_indices", "labels", "expected"),
    [
        ([0, 3], ["b"], ("b",)),
        ([0, 3], ["a", "b", "c"], ("a", "b", "c")),
        ([0, 3], [], ()),
        ([1], ["a", "b"], ("a", "b")),
        ([1], [], ()),
    ],
)
def test_select_slider_serde_deserialize_passes_a_wrong_length_through(
    default_indices: list[int], labels: list[str], expected: tuple[str, ...]
) -> None:
    """A wrong number of labels reads as a tuple of them, never as the default."""
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "b", "c", "d"],
        formatted_options=["a", "b", "c", "d"],
        formatted_option_to_index={"a": 0, "b": 1, "c": 2, "d": 3},
        default_indices=default_indices,
    )
    assert serde.deserialize(labels) == expected


def test_select_slider_serde_deserialize_unknown_value_passes_through() -> None:
    """deserialize keeps a label that names no option, which validate refuses."""
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "b", "c"],
        formatted_options=["a", "b", "c"],
        formatted_option_to_index={"a": 0, "b": 1, "c": 2},
        default_indices=[1],
    )
    assert serde.deserialize(["unknown"]) == "unknown"


def test_select_slider_serde_deserialize_range_with_unknown_value() -> None:
    """A range with an unknown end keeps it, in the order it arrived."""
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "b", "c", "d"],
        formatted_options=["a", "b", "c", "d"],
        formatted_option_to_index={"a": 0, "b": 1, "c": 2, "d": 3},
        default_indices=[0, 3],
    )
    assert serde.deserialize(["c", "unknown"]) == ("c", "unknown")
    assert serde.deserialize(["unknown", "b"]) == ("unknown", "b")


_SHARED_OPTIONS_MISSING = {"options": ("a", "b", "X", "c")}


@pytest.mark.parametrize(
    ("is_range", "labels", "expected"),
    [
        (False, None, None),
        (False, ["b"], None),
        # A shared label is accepted in a browser session.
        (False, ["X"], Violation("ambiguous_option", {"positions": (0,)})),
        # The empty label a browser sends for an index past the options.
        (
            False,
            [""],
            Violation("not_an_option", {**_SHARED_OPTIONS_MISSING, "positions": (0,)}),
        ),
        (False, ["a", "b"], Violation("bad_shape", {"item_counts": (1,)})),
        (False, [], Violation("bad_shape", {"item_counts": (1,)})),
        (True, ["a", "c"], None),
        # An empty range lists one label twice.
        (True, ["b", "b"], None),
        (True, ["c", "a"], Violation("bad_shape", {"order": True})),
        (
            True,
            ["b", "zz"],
            Violation("not_an_option", {**_SHARED_OPTIONS_MISSING, "positions": (1,)}),
        ),
        (True, ["b"], Violation("bad_shape", {"item_counts": (2,)})),
        (True, ["a", "b", "c"], Violation("bad_shape", {"item_counts": (2,)})),
        # A shared label can stand for any option that shows it, so a range is
        # ordered if some choice of options is.
        (True, ["X", "c"], Violation("ambiguous_option", {"positions": (0,)})),
        (True, ["b", "X"], Violation("ambiguous_option", {"positions": (1,)})),
        (True, ["X", "X"], Violation("ambiguous_option", {"positions": (0,)})),
        (True, ["c", "X"], Violation("bad_shape", {"order": True})),
        (True, ["X", "b"], Violation("bad_shape", {"order": True})),
    ],
)
def test_select_slider_serde_validate(
    is_range: bool, labels: list[str] | None, expected: Violation | None
) -> None:
    """Each label names an option, in the shape and order the slider sends."""
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "b", "x1", "x2", "c"],
        formatted_options=["a", "b", "X", "X", "c"],
        formatted_option_to_index={"a": 0, "b": 1, "X": 3, "c": 4},
        default_indices=[0, 4] if is_range else [0],
    )
    ui_value = (
        None
        if labels is None
        else WidgetState(string_array_value={"data": labels}).string_array_value.data
    )
    assert serde.validate(ui_value) == expected


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        # The browser holds jan1 to mar1 and sends their labels, and "jan" is
        # the label of jan2 too, which comes after mar1.
        (["jan", "mar"], Violation("ambiguous_option", {"positions": (0,)})),
        (["feb", "jan"], Violation("ambiguous_option", {"positions": (1,)})),
        (["mar", "jan"], Violation("ambiguous_option", {"positions": (1,)})),
        (["mar", "feb"], Violation("bad_shape", {"order": True})),
    ],
)
def test_select_slider_serde_validate_orders_a_shared_label_by_any_option(
    labels: list[str], expected: Violation
) -> None:
    """A shared label that is not the last option with it still orders a range."""
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["jan1", "feb1", "mar1", "jan2"],
        formatted_options=["jan", "feb", "mar", "jan"],
        formatted_option_to_index={"jan": 3, "feb": 1, "mar": 2},
        default_indices=[0, 2],
    )
    ui_value = WidgetState(string_array_value={"data": labels}).string_array_value.data

    assert serde.validate(ui_value) == expected


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        (["jan", "mar"], ("jan1", "mar1")),
        (["jan", "jan"], ("jan1", "jan2")),
        (["mar", "jan"], ("mar1", "jan2")),
        (["jan"], "jan2"),
    ],
)
def test_select_slider_serde_deserialize_reads_a_shared_label_range_in_order(
    labels: list[str], expected: str | tuple[str, str]
) -> None:
    """A range's lower end takes the first option with a shared label, any other end the last."""
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["jan1", "feb1", "mar1", "jan2"],
        formatted_options=["jan", "feb", "mar", "jan"],
        formatted_option_to_index={"jan": 3, "feb": 1, "mar": 2},
        default_indices=[0, 2] if len(labels) == 2 else [0],
    )

    assert serde.deserialize(labels) == expected


def test_select_slider_serde_repair_declines_ambiguous_label() -> None:
    """A label several options share is not replaced, so URL seeding clears it."""
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "x1", "x2"],
        formatted_options=["a", "X", "X"],
        formatted_option_to_index={"a": 0, "X": 2},
        default_indices=[0],
    )
    violation = serde.validate(["X"])

    assert violation == Violation("ambiguous_option", {"positions": (0,)})
    assert serde.repair(["X"], violation) is None


def test_select_slider_serde_deserialize_range_sorts_ascending() -> None:
    """deserialize returns an out-of-order range in ascending option order."""
    serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "b", "c", "d"],
        formatted_options=["a", "b", "c", "d"],
        formatted_option_to_index={"a": 0, "b": 1, "c": 2, "d": 3},
        default_indices=[0, 3],
    )
    # Values arrive as (high, low); the result is swapped back to ascending order.
    assert serde.deserialize(["d", "b"]) == ("b", "d")


class SelectSliderOnChangeModeTest(DeltaGeneratorTestCase):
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
        st.select_slider("the label", options=["a", "b", "c"], on_change=on_change)

        c = self.get_delta_from_queue().new_element.slider
        assert c.ignore_rerun is expected_ignore_rerun

    def test_on_change_invalid_mode_raises_exception(self) -> None:
        """Test that invalid on_change mode raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.select_slider("the label", options=["a", "b", "c"], on_change="invalid")

        assert "on_change" in str(exc_info.value)
        assert "'rerun'" in str(exc_info.value)
        assert "'ignore'" in str(exc_info.value)
        assert "a callback function" in str(exc_info.value)

    def test_on_change_list_value_raises_exception(self) -> None:
        """Test that a non-string, non-callable on_change raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.select_slider("the label", options=["a", "b", "c"], on_change=[])  # type: ignore[arg-type]

        assert "on_change" in str(exc_info.value)

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_on_change_ignore_allowed_inside_form(self) -> None:
        """Test that on_change='ignore' inside a form does not raise."""
        with st.form("form"):
            st.select_slider("the label", options=["a", "b", "c"], on_change="ignore")

        c = self.get_delta_from_queue(1).new_element.slider
        assert c.ignore_rerun is True


@pytest.mark.parametrize(
    ("value", "url_value", "expected_value", "expected_param"),
    [
        # format_func reads "2" as the label "02", which is another option's.
        ("1", "2", 1, None),
        ("(1, 3)", ["02", "2"], (2, 3), ["02", "03"]),
    ],
)
def test_apptest_select_slider_checks_url_labels_as_sent(
    value: str, url_value: Any, expected_value: Any, expected_param: Any
) -> None:
    """A URL label that names no option is refused as it was sent."""
    script = (
        "import streamlit as st\n"
        f'st.select_slider("Pick", [1, 2, 3], value={value}, '
        'format_func=lambda x: f"{int(x):02d}", key="pick", '
        'bind="query-params")\n'
    )
    at = AppTest.from_string(script)
    at.query_params["pick"] = url_value
    at.run()

    assert not at.exception
    assert at.select_slider[0].value == expected_value
    assert at.query_params.get("pick") == expected_param


def test_select_slider_serde_serialize_range_with_fallback_format_func() -> None:
    """Range serialization does not collapse when format_func has a fallback."""
    labels = {"a": "Low", "b": "Med", "c": "High"}
    fmt = lambda x: labels.get(x, "Low")  # noqa: E731
    formatted_options = ["Low", "Med", "High"]
    mapping = {"Low": 0, "Med": 1, "High": 2}

    range_serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "b", "c"],
        formatted_options=formatted_options,
        formatted_option_to_index=mapping,
        default_indices=[0, 2],
        format_func=fmt,
    )
    assert range_serde.serialize(("a", "c")) == ["Low", "High"]
    assert range_serde.serialize(("b", "c")) == ["Med", "High"]

    unknown_range = range_serde.deserialize(["Med", "ZZZ"])
    wire = range_serde.serialize(unknown_range)
    assert wire == ["Med", "ZZZ"]
    violation = range_serde.validate(wire)
    assert violation is not None
    assert range_serde.repair(wire, violation) == ["Med", "High"]

    # A range written via session_state on a single-default slider also
    # serializes element-wise rather than calling format_func on the tuple.
    single_serde: SelectSliderSerde[str] = SelectSliderSerde(
        ["a", "b", "c"],
        formatted_options=formatted_options,
        formatted_option_to_index=mapping,
        default_indices=[0],
        format_func=fmt,
    )
    assert single_serde.serialize(("a", "c")) == ["Low", "High"]

    # A single option that is itself a list still serializes as one label, while
    # a tuple range written via session_state does not match a list option even
    # when format_func maps non-strings to that list option's label.
    list_opt_serde: SelectSliderSerde[list[int]] = SelectSliderSerde(
        ([1], [2], [3]),
        formatted_options=["[1]", "[2]", "[3]"],
        formatted_option_to_index={"[1]": 0, "[2]": 1, "[3]": 2},
        default_indices=[0],
    )
    assert list_opt_serde.serialize([2]) == ["[2]"]

    mixed_serde: SelectSliderSerde[Any] = SelectSliderSerde(
        ["a", "b", ["other"]],
        formatted_options=["a", "b", "Other"],
        formatted_option_to_index={"a": 0, "b": 1, "Other": 2},
        default_indices=[0],
        format_func=lambda x: x if isinstance(x, str) else "Other",
    )
    assert mixed_serde.serialize(("a", "b")) == ["a", "b"]
    assert mixed_serde.serialize(["other"]) == ["Other"]


def test_apptest_select_slider_range_with_fallback_format_func() -> None:
    """Range select_slider with a fallback format_func preserves edits and repairs URLs."""
    script = (
        "import streamlit as st\n"
        'LABELS = {"a": "Low", "b": "Med", "c": "High"}\n'
        'st.select_slider("Pick", ["a", "b", "c"], value=("a", "c"), '
        'format_func=lambda x: LABELS.get(x, "Low"), key="pick", '
        'bind="query-params")\n'
    )

    # Valid range edit must not trigger a labels_changed resync that collapses
    # the 2-thumb slider to ["Low"].
    at = AppTest.from_string(script).run()
    at.select_slider[0].set_range("b", "c").run()
    assert not at.exception
    assert at.select_slider[0].value == ("b", "c")
    assert at.select_slider[0].proto.set_value is False

    # Invalid URL endpoint must be repaired to the default end rather than
    # leaking _UnknownLabel("ZZZ") or rewriting the URL to "Low".
    at_url = AppTest.from_string(script)
    at_url.query_params["pick"] = ["Med", "ZZZ"]
    at_url.run()
    assert not at_url.exception
    assert at_url.select_slider[0].value == ("b", "c")
    assert at_url.query_params.get("pick") == ["Med", "High"]
    assert list(at_url.select_slider[0].proto.raw_value) == ["Med", "High"]


def test_apptest_select_slider_two_item_sequence_options() -> None:
    """AppTest preserves single and range edits when options are 2-item sequences."""
    script = """
import streamlit as st

st.select_slider(
    "List pair",
    [[1, 2], [3, 4], [5, 6]],
    format_func=lambda pair: f"{pair[0]}-{pair[1]}",
    key="list_opt",
)
st.select_slider(
    "Raw list pair",
    [[1, 2], [3, 4], [5, 6]],
    key="raw_list_opt",
)
st.select_slider(
    "Range of list pairs",
    [[1, 2], [3, 4], [5, 6]],
    value=([1, 2], [5, 6]),
    format_func=lambda pair: f"{pair[0]}-{pair[1]}",
    key="list_range",
)
"""
    at = AppTest.from_string(script).run()
    assert at.select_slider(key="list_opt").value == [1, 2]
    assert at.select_slider(key="raw_list_opt").value == [1, 2]
    assert at.select_slider(key="list_range").value == ([1, 2], [5, 6])

    at.select_slider(key="list_opt").set_value([3, 4])
    at.select_slider(key="raw_list_opt").set_value([5, 6])
    at.select_slider(key="list_range").set_range([3, 4], [5, 6])
    at.run()

    assert not at.exception
    assert at.select_slider(key="list_opt").value == [3, 4]
    assert at.select_slider(key="raw_list_opt").value == [5, 6]
    assert at.select_slider(key="list_range").value == ([3, 4], [5, 6])

    # Subsequent reruns without new edits must keep the selected 2-item options.
    at.run()
    assert not at.exception
    assert at.select_slider(key="list_opt").value == [3, 4]
    assert at.select_slider(key="raw_list_opt").value == [5, 6]
    assert at.select_slider(key="list_range").value == ([3, 4], [5, 6])

    # SelectSliderSerde.serialize also preserves single 2-tuple and 2-list options.
    tuple_serde: SelectSliderSerde[tuple[str, int]] = SelectSliderSerde(
        [("Low", 1), ("Med", 2), ("High", 3)],
        formatted_options=["Low", "Med", "High"],
        formatted_option_to_index={"Low": 0, "Med": 1, "High": 2},
        default_indices=[0],
        format_func=lambda o: o[0],
    )
    assert tuple_serde.serialize(("Med", 2)) == ["Med"]


def test_select_slider_single_list_option_without_eq_survives_rerun() -> None:
    """Single list options with custom objects lacking __eq__ serialize as one label."""

    @dataclass(eq=False)
    class Item:
        name: str

    options = [[Item("a"), Item("b")], [Item("c"), Item("d")]]
    serde: SelectSliderSerde[list[Item]] = SelectSliderSerde(
        options,
        formatted_options=["a-b", "c-d"],
        formatted_option_to_index={"a-b": 0, "c-d": 1},
        default_indices=[0],
        format_func=lambda pair: f"{pair[0].name}-{pair[1].name}",
    )
    # Reconstructed/deepcopied list option fails == against self.options but
    # must still serialize to its single formatted option label.
    assert serde.serialize([Item("c"), Item("d")]) == ["c-d"]

    script = """
import streamlit as st

class Item:
    def __init__(self, name: str) -> None:
        self.name = name

opts = [[Item("a"), Item("b")], [Item("c"), Item("d")], [Item("e"), Item("f")]]
st.select_slider(
    "Pick",
    opts,
    format_func=lambda pair: f"{pair[0].name}-{pair[1].name}",
    key="pick",
)
"""
    at = AppTest.from_string(script).run()
    assert [x.name for x in at.select_slider(key="pick").value] == ["a", "b"]

    # Pick a non-default option and trigger a rerun that reconstructs options.
    at.select_slider(key="pick").set_value(at.select_slider(key="pick").options[1])
    at.run()
    assert not at.exception
    assert [x.name for x in at.select_slider(key="pick").value] == ["c", "d"]

    at.run()
    assert not at.exception
    assert [x.name for x in at.select_slider(key="pick").value] == ["c", "d"]
    assert at.select_slider(key="pick").proto.set_value is False
