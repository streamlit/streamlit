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

"""datetime_input unit test."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.elements.widgets.time_widgets import DateTimeInputSerde
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidMinMaxError,
    StreamlitInvalidParameterTypeError,
    StreamlitInvalidWidthError,
    StreamlitValueAboveMaxError,
    StreamlitValueBelowMinError,
    StreamlitValueError,
    StreamlitValueOutOfRangeError,
)
from streamlit.proto.LabelVisibility_pb2 import LabelVisibility
from streamlit.proto.WidgetStates_pb2 import WidgetState
from streamlit.runtime.state import get_session_state
from streamlit.testing.v1.app_test import AppTest
from streamlit.testing.v1.element_tree import DateTimeInput
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.elements.layout_test_utils import WidthConfigFields

DATETIME_FORMAT = "%Y-%m-%dT%H:%M"


class DateTimeInputTest(DeltaGeneratorTestCase):
    """Test ability to marshall datetime_input protos."""

    def test_just_label(self):
        """Test rendering with default value."""
        st.datetime_input("the label")

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.label == "the label"
        assert (
            proto.label_visibility.value
            == LabelVisibility.LabelVisibilityOptions.VISIBLE
        )
        assert proto.format == "YYYY/MM/DD"
        assert proto.step == timedelta(minutes=15).seconds
        assert not proto.disabled
        assert not proto.required
        assert len(proto.default) == 1
        assert proto.default[0] is not None

        parsed_default = datetime.strptime(proto.default[0], DATETIME_FORMAT)
        assert parsed_default <= datetime.now()

        parsed_min = datetime.strptime(proto.min, DATETIME_FORMAT)
        parsed_max = datetime.strptime(proto.max, DATETIME_FORMAT)
        assert parsed_min < parsed_default < parsed_max

    def test_none_value(self):
        """Test that it can be called with None as initial value."""
        st.datetime_input("the label", value=None)

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.label == "the label"
        assert not proto.default

    @parameterized.expand([(True,), (False,)])
    def test_required_sets_proto_field(self, required: bool) -> None:
        """Test that required is marshalled to the proto field."""
        st.datetime_input("the label", required=required)

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.required is required

    def test_required_is_in_unkeyed_widget_id(self) -> None:
        """Test that toggling required without a key changes the widget ID."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.datetime_input("the label", required=False)
            id1 = self.get_delta_from_queue().new_element.date_time_input.id
            st.datetime_input("the label", required=True)
            id2 = self.get_delta_from_queue().new_element.date_time_input.id
            assert id1 != id2

    def test_required_not_in_keyed_widget_id(self) -> None:
        """Test that toggling required with a key keeps the widget ID.

        Unlike format and step, required cannot make a stored datetime
        illegal, so it is not on the keyed-identity allowlist.
        """
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.datetime_input("the label", key="datetime_input_key", required=False)
            id1 = self.get_delta_from_queue().new_element.date_time_input.id
            st.datetime_input("the label", key="datetime_input_key", required=True)
            id2 = self.get_delta_from_queue().new_element.date_time_input.id
            assert id1 == id2

    def test_required_does_not_change_now_default(self) -> None:
        """required=True does not replace the "now" default with an empty value."""
        st.datetime_input("the label", required=True)

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert len(proto.default) == 1
        assert proto.required

    def test_required_with_none_value_stays_empty(self) -> None:
        """`value=None` with `required=True` sends an empty default."""
        st.datetime_input("the label", value=None, required=True)

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert not proto.default
        assert proto.required

    def test_required_with_disabled_does_not_raise(self) -> None:
        """`required=True` combines with `disabled=True` without raising."""
        st.datetime_input("the label", value=None, disabled=True, required=True)

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.disabled
        assert proto.required

    @parameterized.expand(
        [
            (
                datetime(2025, 11, 19, 16, 45),
                datetime(2025, 11, 19, 16, 45),
            ),
            (
                date(2025, 11, 19),
                datetime(2025, 11, 19, 0, 0),
            ),
            (
                "2025-11-19 16:45:00",
                datetime(2025, 11, 19, 16, 45),
            ),
        ]
    )
    def test_value_types(self, arg_value: datetime | date | str, expected: datetime):
        """Test that it supports different types of values."""
        st.datetime_input("the label", arg_value)

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.label == "the label"
        assert proto.default[0] == expected.strftime(DATETIME_FORMAT)

    def test_time_value_uses_current_date(self) -> None:
        """Test that a time value uses the current date."""

        # A fixed date keeps the result stable when the tests run past midnight.
        class FixedDate(date):
            @classmethod
            def today(cls) -> date:
                return date(2025, 11, 19)

        with patch("streamlit.elements.widgets.time_widgets.date", FixedDate):
            st.datetime_input("the label", time(16, 45))

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.default == ["2025-11-19T16:45"]

    def test_min_max_values(self):
        """Test custom min/max values."""
        min_value = datetime(2020, 1, 1, 8, 0)
        max_value = datetime(2030, 1, 1, 18, 0)
        st.datetime_input(
            "Range",
            datetime(2025, 1, 1, 12, 0),
            min_value=min_value,
            max_value=max_value,
        )

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.min == min_value.strftime(DATETIME_FORMAT)
        assert proto.max == max_value.strftime(DATETIME_FORMAT)

    def test_min_max_values_clamp_at_year_limits(self):
        """Test that default bounds clamp and serialize with a four-digit year (GH#7427)."""
        st.datetime_input("the label", datetime.min)

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.min == "0001-01-01T00:00"
        assert proto.max == "0011-01-01T23:59"

    def test_label_visibility(self):
        """Test that label visibility works."""
        st.datetime_input("the label", label_visibility="hidden")

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert (
            proto.label_visibility.value
            == LabelVisibility.LabelVisibilityOptions.HIDDEN
        )

    def test_label_visibility_wrong_value(self):
        """Test that invalid label visibility raises."""
        with pytest.raises(StreamlitValueError):
            st.datetime_input("the label", label_visibility="wrong_value")

    def test_step_validation(self):
        """Test invalid step values."""
        with pytest.raises(StreamlitInvalidParameterTypeError):
            st.datetime_input("The label", step=True)
        with pytest.raises(StreamlitInvalidParameterTypeError):
            st.datetime_input("The label", step=(1, 0))
        with pytest.raises(
            StreamlitValueOutOfRangeError, match=r"\[1 second, 23 hours\]"
        ):
            st.datetime_input("The label", step=0)
        with pytest.raises(
            StreamlitValueOutOfRangeError, match=r"\[1 second, 23 hours\]"
        ):
            st.datetime_input("The label", step=timedelta(hours=24))

    def test_sub_minute_step_preserves_seconds(self):
        """Sub-minute steps keep seconds in the wire value and returned datetime."""
        value = datetime(2024, 5, 10, 13, 47, 30)
        result = st.datetime_input("The label", value=value, step=30)

        assert result == value
        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.step == 30
        assert proto.default == ["2024-05-10T13:47:30"]

    def test_default_step_strips_seconds(self):
        """Default minute-aligned step strips seconds from value and wire."""
        value = datetime(2024, 5, 10, 13, 47, 30)
        result = st.datetime_input("The label", value=value)

        assert result == datetime(2024, 5, 10, 13, 47, 0)
        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.default == ["2024-05-10T13:47"]

    def test_date_only_max_value_keeps_seconds_for_sub_minute_step(self):
        """A date-only max_value with step=30 serializes through 23:59:59."""
        st.datetime_input(
            "The label",
            value=datetime(2024, 5, 10, 13, 47, 30),
            max_value=date(2024, 12, 31),
            step=30,
        )

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.max == "2024-12-31T23:59:59"

    def test_default_max_keeps_seconds_for_sub_minute_step(self):
        """When max_value is None, sub-minute steps keep :59 on the default max."""
        value = datetime(2024, 5, 10, 13, 47, 30)
        st.datetime_input("The label", value=value, step=30)

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.max.endswith("T23:59:59")

    def test_format_validation(self):
        """Test invalid format raises."""
        with pytest.raises(StreamlitValueError, match="YYYY/MM/DD"):
            st.datetime_input("the label", format="YY/MM/DD")

    def test_invalid_format_type(self) -> None:
        """Non-string format values raise StreamlitInvalidParameterTypeError."""
        with pytest.raises(StreamlitInvalidParameterTypeError):
            st.datetime_input("the label", format=123)  # type: ignore[arg-type]

    def test_width_config_default(self):
        """Test that default width is 'stretch'."""
        st.datetime_input("the label")

        proto = self.get_delta_from_queue().new_element
        assert (
            proto.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert proto.width_config.use_stretch

    def test_width_config_pixel(self):
        """Test that pixel width works properly."""
        st.datetime_input("the label", width=200)

        proto = self.get_delta_from_queue().new_element
        assert (
            proto.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert proto.width_config.pixel_width == 200

    def test_invalid_width(self):
        """Test that invalid width raises."""
        with pytest.raises(StreamlitInvalidWidthError):
            st.datetime_input("the label", width="invalid")  # type: ignore[arg-type]

    def test_inside_column(self):
        """Test that it works correctly inside of a column."""
        col1, _ = st.columns([3, 2])

        with col1:
            st.datetime_input("foo")

        all_deltas = self.get_all_deltas_from_queue()
        assert len(all_deltas) == 4
        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.label == "foo"

    def test_stable_id_with_key(self):
        """Test ID stability when key provided."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.datetime_input(
                label="Label 1",
                key="datetime_key",
                value=datetime(2025, 1, 1, 9, 0),
                min_value=datetime(2020, 1, 1, 0, 0),
                max_value=datetime(2030, 1, 1, 0, 0),
                format="YYYY/MM/DD",
                step=timedelta(minutes=15),
            )
            proto1 = self.get_delta_from_queue().new_element.date_time_input
            id1 = proto1.id

            st.datetime_input(
                label="Label 2",
                key="datetime_key",
                value=datetime(2025, 1, 2, 9, 0),
                min_value=datetime(2020, 1, 1, 0, 0),
                max_value=datetime(2030, 1, 1, 0, 0),
                format="YYYY/MM/DD",
                step=timedelta(minutes=15),
                # Not on the format/step allowlist; must not change keyed identity.
                required=True,
            )
            proto2 = self.get_delta_from_queue().new_element.date_time_input
            id2 = proto2.id
            assert id1 == id2

    def test_whitelisted_key_changes(self):
        """Test that whitelisted kwargs update the ID."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            base_kwargs = {
                "label": "Label",
                "key": "datetime_key",
                "value": datetime(2025, 1, 1, 9, 0),
                "min_value": datetime(2020, 1, 1, 0, 0),
                "max_value": datetime(2030, 1, 1, 0, 0),
                "format": "YYYY/MM/DD",
                "step": timedelta(minutes=15),
            }

            st.datetime_input(**base_kwargs)
            proto1 = self.get_delta_from_queue().new_element.date_time_input
            id1 = proto1.id

            base_kwargs["step"] = timedelta(minutes=30)
            st.datetime_input(**base_kwargs)
            proto2 = self.get_delta_from_queue().new_element.date_time_input
            id2 = proto2.id
            assert id1 != id2

    def test_min_value_now(self):
        """Test min_value='now'."""

        class MockDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2024, 1, 1, 12, 0, 0)

        with patch("streamlit.elements.widgets.time_widgets.datetime", MockDatetime):
            # We must use MockDatetime for the value passed in, because time_widgets.datetime
            # is patched to MockDatetime, so isinstance(val, datetime) checks against MockDatetime.
            # Real datetime objects would fail this check.
            val = MockDatetime(2024, 1, 1, 13, 0, 0)
            st.datetime_input("min_now", value=val, min_value="now")
            proto = self.get_delta_from_queue().new_element.date_time_input

            # min should be exactly the mocked now
            assert proto.min == "2024-01-01T12:00"

    def test_max_value_now(self):
        """Test max_value='now'."""

        class MockDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2024, 1, 1, 12, 0, 0)

        with patch("streamlit.elements.widgets.time_widgets.datetime", MockDatetime):
            val = MockDatetime(2024, 1, 1, 11, 0, 0)
            st.datetime_input("max_now", value=val, max_value="now")
            proto = self.get_delta_from_queue().new_element.date_time_input

            # max should be exactly the mocked now
            assert proto.max == "2024-01-01T12:00"

    def test_min_max_exception(self):
        """min_value after max_value raises StreamlitInvalidMinMaxError."""
        min_value = datetime(2030, 1, 1, 12, 0)
        max_value = datetime(2020, 1, 1, 12, 0)
        with pytest.raises(StreamlitInvalidMinMaxError, match="cannot be greater than"):
            st.datetime_input("Label", min_value=min_value, max_value=max_value)

    def test_min_equals_max_is_allowed(self):
        """Equal bounds remain a valid single-instant range."""
        equal = datetime(2024, 1, 1, 12, 0)
        st.datetime_input("Label", value=equal, min_value=equal, max_value=equal)

    def test_initial_value_out_of_bounds_exception(self):
        """Test that initial value out of min/max bounds raises an exception."""
        min_value = datetime(2020, 1, 1, 12, 0)
        max_value = datetime(2030, 1, 1, 12, 0)

        with pytest.raises(StreamlitValueBelowMinError):
            st.datetime_input(
                "Label",
                value=datetime(2010, 1, 1),
                min_value=min_value,
                max_value=max_value,
            )

        with pytest.raises(StreamlitValueAboveMaxError):
            st.datetime_input(
                "Label",
                value=datetime(2040, 1, 1),
                min_value=min_value,
                max_value=max_value,
            )

    def test_timezone_handling(self):
        """Test that timezone-aware datetimes are normalized to naive."""
        # Create a timezone-aware datetime
        dt_aware = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

        st.datetime_input("Label", value=dt_aware)

        proto = self.get_delta_from_queue().new_element.date_time_input
        # Proto string should not contain timezone info
        assert proto.default[0] == "2025-01-01T12:00"

    def test_invalid_value_exception(self):
        """Test that passing an invalid value raises an exception."""
        with pytest.raises(StreamlitAPIException):
            st.datetime_input("Label", value="invalid-date-string")

    def test_help_and_disabled(self):
        """Test help and disabled parameters."""
        st.datetime_input("Label", help="The help text", disabled=True)

        proto = self.get_delta_from_queue().new_element.date_time_input
        assert proto.help == "The help text"
        assert proto.disabled is True


def test_datetime_input_interaction():
    """Test interactions with an empty datetime_input widget."""

    def script():
        import streamlit as st

        st.datetime_input("the label", value=None)

    at = AppTest.from_function(script).run()
    widget = at.datetime_input[0]
    assert widget.value is None

    new_value = datetime(2025, 11, 19, 16, 45)
    DateTimeInput.set_value(widget, new_value)
    at = widget.run()
    widget = at.datetime_input[0]
    assert widget.value == new_value

    at = widget.set_value(None).run()
    widget = at.datetime_input[0]
    assert widget.value is None


def test_datetime_input_apptest_set_value_with_sub_minute_step() -> None:
    """AppTest set_value round-trips seconds when step is sub-minute."""

    def script():
        from datetime import datetime

        import streamlit as st

        st.datetime_input(
            "the label",
            value=datetime(2024, 5, 10, 13, 47, 0),
            step=30,
        )

    at = AppTest.from_function(script).run()
    assert at.datetime_input[0].value == datetime(2024, 5, 10, 13, 47, 0)

    at = at.datetime_input[0].set_value(datetime(2024, 5, 10, 13, 47, 30)).run()
    assert at.datetime_input[0].value == datetime(2024, 5, 10, 13, 47, 30)


def test_datetime_input_required_is_exposed_in_app_test() -> None:
    """AppTest exposes required, and an empty value is refused once filled.

    AppTest sends values through the same check a browser value passes.
    """

    def script():
        import streamlit as st

        st.datetime_input("the label", value=None, required=True)

    at = AppTest.from_function(script).run()
    widget = at.datetime_input[0]
    assert widget.required is True
    assert widget.value is None

    new_value = datetime(2025, 11, 19, 16, 45)
    at = widget.set_value(new_value).run()
    widget = at.datetime_input[0]
    assert widget.value == new_value

    at = widget.set_value(None).run()
    assert at.datetime_input[0].value == new_value


def test_datetime_input_min_max_validation():
    """Test that datetime_input rejects values outside min/max bounds."""

    def script():
        from datetime import datetime

        import streamlit as st

        min_value = datetime(2020, 1, 1, 8, 0)
        max_value = datetime(2030, 1, 1, 18, 0)
        initial_value = datetime(2025, 1, 1, 12, 0)

        st.datetime_input(
            "the label",
            value=initial_value,
            min_value=min_value,
            max_value=max_value,
        )

    at = AppTest.from_function(script).run()
    widget = at.datetime_input[0]
    assert widget.value == datetime(2025, 1, 1, 12, 0)

    # Try to set a value below min - should keep the current value
    below_min_value = datetime(2019, 12, 31, 23, 0)
    at = widget.set_value(below_min_value).run()
    widget = at.datetime_input[0]
    assert widget.value == datetime(2025, 1, 1, 12, 0)

    # Try to set a value above max - should keep the current value
    above_max_value = datetime(2030, 1, 2, 0, 0)
    at = widget.set_value(above_max_value).run()
    widget = at.datetime_input[0]
    assert widget.value == datetime(2025, 1, 1, 12, 0)

    # Valid value within bounds should work
    valid_value = datetime(2025, 6, 15, 14, 30)
    at = widget.set_value(valid_value).run()
    widget = at.datetime_input[0]
    assert widget.value == valid_value

    # A refused value keeps the previous value, not the default.
    at = widget.set_value(above_max_value).run()
    widget = at.datetime_input[0]
    assert widget.value == valid_value
    assert widget.proto.set_value is True


def test_datetime_input_callback():
    """Test that on_change callback is triggered."""

    def script():
        from datetime import datetime

        import streamlit as st

        if "called" not in st.session_state:
            st.session_state.called = False

        def callback():
            st.session_state.called = True

        st.datetime_input(
            "Label", value=datetime(2020, 1, 1, 10, 0), on_change=callback, key="dt"
        )

    at = AppTest.from_function(script).run()

    new_value = datetime(2025, 1, 1, 12, 0)
    at.datetime_input[0].set_value(new_value).run()

    assert at.session_state.called
    assert at.session_state.dt == new_value


@patch("streamlit.elements.lib.policies._shown_default_value_warning", new=False)
def test_session_state_takes_precedence():
    """Test that session state value takes precedence over default value."""

    def script():
        from datetime import datetime

        import streamlit as st

        if "my_datetime" not in st.session_state:
            st.session_state.my_datetime = datetime(2024, 12, 25, 10, 0)

        st.datetime_input("Label", value=datetime(2025, 1, 1), key="my_datetime")

    at = AppTest.from_function(script).run()
    widget = at.datetime_input[0]
    assert widget.value == datetime(2024, 12, 25, 10, 0)


def test_dynamic_min_value_resets_value_when_below_new_min():
    """Test that value resets to default when dynamically changing min_value makes current value invalid."""

    def script():
        from datetime import datetime

        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # New min_value makes the previous value invalid
            value = st.datetime_input(
                "datetime",
                min_value=datetime(2024, 6, 1, 0, 0),
                max_value=datetime(2024, 12, 31, 23, 59),
                key="datetime",
                value=datetime(2024, 7, 15, 12, 0),
            )
        else:
            value = st.datetime_input(
                "datetime",
                min_value=datetime(2024, 1, 1, 0, 0),
                max_value=datetime(2024, 12, 31, 23, 59),
                key="datetime",
                value=datetime(2024, 5, 15, 12, 0),
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.datetime_input[0].value == datetime(2024, 5, 15, 12, 0)

    # Set value to March 1 (valid with min_value=Jan 1)
    at = at.datetime_input[0].set_value(datetime(2024, 3, 1, 10, 0)).run()
    assert at.datetime_input[0].value == datetime(2024, 3, 1, 10, 0)

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # Now min_value=June 1, so March 1 is invalid and should reset to default (July 15)
    assert at.datetime_input[0].value == datetime(2024, 7, 15, 12, 0)


def test_dynamic_max_value_resets_value_when_above_new_max():
    """Test that value resets to default when dynamically changing max_value makes current value invalid."""

    def script():
        from datetime import datetime

        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # New max_value makes the previous value invalid
            value = st.datetime_input(
                "datetime",
                min_value=datetime(2024, 1, 1, 0, 0),
                max_value=datetime(2024, 6, 30, 23, 59),
                key="datetime",
                value=datetime(2024, 3, 15, 12, 0),
            )
        else:
            value = st.datetime_input(
                "datetime",
                min_value=datetime(2024, 1, 1, 0, 0),
                max_value=datetime(2024, 12, 31, 23, 59),
                key="datetime",
                value=datetime(2024, 5, 15, 12, 0),
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.datetime_input[0].value == datetime(2024, 5, 15, 12, 0)

    # Set value to October 1 (valid with max_value=Dec 31)
    at = at.datetime_input[0].set_value(datetime(2024, 10, 1, 14, 0)).run()
    assert at.datetime_input[0].value == datetime(2024, 10, 1, 14, 0)

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # Now max_value=June 30, so October 1 is invalid and should reset to default (March 15)
    assert at.datetime_input[0].value == datetime(2024, 3, 15, 12, 0)


def test_dynamic_bounds_preserves_valid_value():
    """Test that value is preserved when it remains valid after bound changes."""

    def script():
        from datetime import datetime

        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # Changing bounds but May 15 is still valid (between Apr 1 and Sep 30)
            value = st.datetime_input(
                "datetime",
                min_value=datetime(2024, 4, 1, 0, 0),
                max_value=datetime(2024, 9, 30, 23, 59),
                key="datetime",
                value=datetime(2024, 5, 15, 12, 0),
            )
        else:
            value = st.datetime_input(
                "datetime",
                min_value=datetime(2024, 1, 1, 0, 0),
                max_value=datetime(2024, 12, 31, 23, 59),
                key="datetime",
                value=datetime(2024, 5, 15, 12, 0),
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.datetime_input[0].value == datetime(2024, 5, 15, 12, 0)

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # Value should be preserved because it's still within the new bounds
    assert at.datetime_input[0].value == datetime(2024, 5, 15, 12, 0)


def test_dynamic_bounds_preserves_user_set_valid_value():
    """Test that a user-set value (different from default) is preserved when still valid after bound changes."""

    def script():
        from datetime import datetime

        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # New bounds: Apr 1 to Sep 30 - July 1 is still valid
            value = st.datetime_input(
                "datetime",
                min_value=datetime(2024, 4, 1, 0, 0),
                max_value=datetime(2024, 9, 30, 23, 59),
                key="datetime",
                value=datetime(2024, 5, 15, 12, 0),
            )
        else:
            value = st.datetime_input(
                "datetime",
                min_value=datetime(2024, 1, 1, 0, 0),
                max_value=datetime(2024, 12, 31, 23, 59),
                key="datetime",
                value=datetime(2024, 5, 15, 12, 0),
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.datetime_input[0].value == datetime(2024, 5, 15, 12, 0)

    # Set value to July 1 (different from default May 15, valid in both bound ranges)
    at = at.datetime_input[0].set_value(datetime(2024, 7, 1, 10, 0)).run()
    assert at.datetime_input[0].value == datetime(2024, 7, 1, 10, 0)

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # User-set value (July 1) should be preserved, not reset to default (May 15)
    assert at.datetime_input[0].value == datetime(2024, 7, 1, 10, 0)
    # Ensure it's not reset to the default value
    assert at.datetime_input[0].value != datetime(2024, 5, 15, 12, 0)


class DateTimeInputBindQueryParamsTest(DeltaGeneratorTestCase):
    """Test query param binding for st.datetime_input."""

    def test_bind_query_params_sets_query_param_key(self):
        """Test that bind='query-params' sets query_param_key."""
        st.datetime_input("the label", key="my_key", bind="query-params")

        c = self.get_delta_from_queue().new_element.date_time_input
        assert c.query_param_key == "my_key"

    def test_no_bind_does_not_set_query_param_key(self):
        """Test that query_param_key is empty without bind."""
        st.datetime_input("the label", key="my_key")

        c = self.get_delta_from_queue().new_element.date_time_input
        assert c.query_param_key == ""

    def test_bind_requires_key(self):
        """Test that bind without key raises StreamlitAPIException."""
        with pytest.raises(StreamlitAPIException):
            st.datetime_input("the label", bind="query-params")

    def test_invalid_bind_value_raises_exception(self):
        """Test that an invalid bind value raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError, match=r"Invalid `bind` value"):
            st.datetime_input("the label", key="my_key", bind="invalid-value")

    def test_bind_query_params_with_explicit_value(self):
        """Test that bind works when value is explicitly set."""
        st.datetime_input(
            "the label",
            value=datetime(2025, 11, 19, 16, 45),
            key="my_key",
            bind="query-params",
        )

        c = self.get_delta_from_queue().new_element.date_time_input
        assert c.query_param_key == "my_key"
        assert c.default == ["2025-11-19T16:45"]

    def test_bind_query_params_with_none_value(self):
        """Test that bind works with value=None (clearable)."""
        st.datetime_input("the label", value=None, key="my_key", bind="query-params")

        c = self.get_delta_from_queue().new_element.date_time_input
        assert c.query_param_key == "my_key"
        assert list(c.default) == []

    def test_bind_query_params_out_of_bounds_value_is_cleared(self) -> None:
        """A stored datetime before min_value resets to the default and its query param is removed."""
        st.session_state["dt"] = datetime(2020, 1, 1, 10, 0)
        with get_session_state().query_params() as qp:
            qp.set_initial_query_params("dt=2020-01-01T10:00")

        result = st.datetime_input(
            "the label",
            value=datetime(2024, 6, 1, 12, 0),
            min_value=datetime(2024, 1, 1, 0, 0),
            key="dt",
            bind="query-params",
        )

        assert result == datetime(2024, 6, 1, 12, 0)
        assert st.session_state.dt == datetime(2024, 6, 1, 12, 0)
        assert "dt" not in st.query_params
        c = self.get_delta_from_queue().new_element.date_time_input
        assert list(c.value) == ["2024-06-01T12:00"]


class TestDateTimeInputSerdeISO:
    """Tests for DateTimeInputSerde ISO 8601 format parsing."""

    def test_deserialize_internal_format(self):
        """Test that the internal YYYY/MM/DD, HH:MM format is correctly parsed."""
        serde = DateTimeInputSerde(
            value=datetime(2025, 1, 15, 10, 0),
            min=datetime(2020, 1, 1, 0, 0),
            max=datetime(2030, 12, 31, 23, 59),
        )
        result = serde.deserialize(["2025/01/15, 10:00"])
        assert result == datetime(2025, 1, 15, 10, 0)

    def test_deserialize_iso_format(self):
        """Test that ISO YYYY-MM-DDThh:mm format is correctly parsed."""
        serde = DateTimeInputSerde(
            value=datetime(2025, 1, 15, 10, 0),
            min=datetime(2020, 1, 1, 0, 0),
            max=datetime(2030, 12, 31, 23, 59),
        )
        result = serde.deserialize(["2025-06-20T14:30"])
        assert result == datetime(2025, 6, 20, 14, 30)

    def test_deserialize_iso_with_seconds_round_trips_for_sub_minute_step(self):
        """Sub-minute steps keep seconds when deserializing HH:MM:SS."""
        serde = DateTimeInputSerde(
            value=datetime(2025, 1, 15, 10, 0, 0),
            min=datetime(2020, 1, 1, 0, 0),
            max=datetime(2030, 12, 31, 23, 59, 59),
            step=30,
        )
        result = serde.deserialize(["2025-06-20T14:30:30"])
        assert result == datetime(2025, 6, 20, 14, 30, 30)
        assert serde.serialize(result) == ["2025-06-20T14:30:30"]

    def test_deserialize_iso_without_seconds_defaults_second_for_sub_minute_step(
        self,
    ):
        """Minute-only ISO values deserialize with second=0 under step=30."""
        serde = DateTimeInputSerde(
            value=datetime(2025, 1, 15, 10, 0, 0),
            min=datetime(2020, 1, 1, 0, 0),
            max=datetime(2030, 12, 31, 23, 59, 59),
            step=30,
        )
        result = serde.deserialize(["2025-06-20T14:30"])
        assert result == datetime(2025, 6, 20, 14, 30, 0)

    def test_deserialize_iso_with_seconds_truncates_for_minute_step(self):
        """Minute-aligned steps accept HH:MM:SS URL values and drop seconds."""
        serde = DateTimeInputSerde(
            value=datetime(2025, 1, 15, 10, 0),
            min=datetime(2020, 1, 1, 0, 0),
            max=datetime(2030, 12, 31, 23, 59),
            step=900,
        )
        result = serde.deserialize(["2025-06-20T14:30:30"])
        assert result == datetime(2025, 6, 20, 14, 30, 0)
        assert serde.serialize(result) == ["2025-06-20T14:30"]

    def test_deserialize_invalid_format_raises(self) -> None:
        """Unparseable text raises, which URL seeding catches and clears."""
        serde = DateTimeInputSerde(
            value=datetime(2025, 1, 15, 10, 0),
            min=datetime(2020, 1, 1, 0, 0),
            max=datetime(2030, 12, 31, 23, 59),
        )
        with pytest.raises(ValueError, match="Unable to parse") as raised:
            serde.deserialize(["not-a-datetime"])
        assert "not-a-datetime" not in str(raised.value)

    def test_deserialize_none_returns_default(self):
        """Test that None ui_value returns the default value."""
        serde = DateTimeInputSerde(
            value=datetime(2025, 1, 15, 10, 0),
            min=datetime(2020, 1, 1, 0, 0),
            max=datetime(2030, 12, 31, 23, 59),
        )
        result = serde.deserialize(None)
        assert result == datetime(2025, 1, 15, 10, 0)

    def test_deserialize_empty_returns_default(self):
        """Test that empty list returns the default value."""
        serde = DateTimeInputSerde(
            value=datetime(2025, 1, 15, 10, 0),
            min=datetime(2020, 1, 1, 0, 0),
            max=datetime(2030, 12, 31, 23, 59),
        )
        result = serde.deserialize([])
        assert result == datetime(2025, 1, 15, 10, 0)

    def test_deserialize_passes_out_of_bounds_values_through(self) -> None:
        """Out-of-bounds values are validate's to refuse."""
        serde = DateTimeInputSerde(
            value=datetime(2025, 6, 15, 12, 0),
            min=datetime(2025, 1, 1, 0, 0),
            max=datetime(2025, 12, 31, 23, 59),
        )
        assert serde.deserialize(["2024-06-15T12:00"]) == datetime(2024, 6, 15, 12, 0)
        assert serde.deserialize(["2026-01-01T00:00"]) == datetime(2026, 1, 1, 0, 0)

    @pytest.mark.parametrize(
        ("ui_value", "expected"),
        [
            (None, None),
            ([], None),
            (["2025-06-15T12:00"], None),
            # The bounds are inclusive, to the minute.
            (["2025-01-01T00:00"], None),
            (["2025-12-31T23:59"], None),
            (["2024-12-31T23:59"], "out_of_range"),
            (["2026-01-01T00:00"], "out_of_range"),
            # Seconds come with a sub-minute step, but never a fraction, and
            # the legacy layout only in links.
            (["2025-06-15T12:00:30"], None),
            (["2025-06-15T12:00:00.5"], "malformed"),
            (["2025/06/15, 12:00"], "malformed"),
            (["2025-06-15 12:00"], "malformed"),
            (["2025-06-15T12:00", "2025-06-16T12:00"], "bad_shape"),
        ],
    )
    def test_validate(self, ui_value: list[str] | None, expected: str | None) -> None:
        """One YYYY-MM-DDTHH:MM within the bounds, or nothing."""
        serde = DateTimeInputSerde(
            value=None,
            min=datetime(2025, 1, 1, 0, 0),
            max=datetime(2025, 12, 31, 23, 59),
        )
        violation = serde.validate(
            None
            if ui_value is None
            else WidgetState(
                string_array_value={"data": ui_value}
            ).string_array_value.data
        )
        assert (None if violation is None else violation.kind) == expected

    @pytest.mark.parametrize(
        ("default", "ui_value", "expected"),
        [
            # An unset value and `[]` both read as the default.
            (None, None, "empty_required"),
            (None, [], "empty_required"),
            (datetime(2025, 6, 15, 12, 0), [], None),
            (datetime(2025, 6, 15, 12, 0), None, None),
            (None, ["2025-06-15T12:00"], None),
        ],
    )
    def test_validate_refuses_emptying_a_required_input(
        self,
        default: datetime | None,
        ui_value: list[str] | None,
        expected: str | None,
    ) -> None:
        """A required datetime input is empty only when it reads as no default."""
        serde = DateTimeInputSerde(
            value=default,
            min=datetime(2025, 1, 1, 0, 0),
            max=datetime(2025, 12, 31, 23, 59),
            required=True,
        )
        violation = serde.validate(ui_value)
        assert (None if violation is None else violation.kind) == expected


class DateTimeInputOnChangeModeTest(DeltaGeneratorTestCase):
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
        st.datetime_input("the label", on_change=on_change)

        c = self.get_delta_from_queue().new_element.date_time_input
        assert c.ignore_rerun is expected_ignore_rerun

    def test_on_change_ignore_composes_with_required(self) -> None:
        """Test that on_change="ignore" and required=True set both proto fields."""
        st.datetime_input("the label", on_change="ignore", required=True)

        c = self.get_delta_from_queue().new_element.date_time_input
        assert c.ignore_rerun is True
        assert c.required is True

    def test_on_change_invalid_mode_raises_exception(self) -> None:
        """Test that invalid on_change mode raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.datetime_input("the label", on_change="invalid")

        assert "on_change" in str(exc_info.value)
        assert "'rerun'" in str(exc_info.value)
        assert "'ignore'" in str(exc_info.value)
        assert "a callback function" in str(exc_info.value)

    def test_on_change_non_string_value_raises_exception(self) -> None:
        """Test that a non-string, non-callable on_change raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.datetime_input("the label", on_change=[])  # type: ignore[arg-type]

        assert "on_change" in str(exc_info.value)

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_on_change_ignore_allowed_inside_form(self) -> None:
        """Test that on_change='ignore' inside a form does not raise."""
        with st.form("form"):
            st.datetime_input("the label", on_change="ignore")

        c = self.get_delta_from_queue(1).new_element.date_time_input
        assert c.ignore_rerun is True
