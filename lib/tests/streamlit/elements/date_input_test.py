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

"""date_input unit test."""

import json
import re
from datetime import date, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.elements.lib import agent_spec
from streamlit.elements.widgets.time_widgets import (
    DateInputSerde,
    _DateInputValues,
    _normalize_date_filter,
    _parse_date_availability,
    _resolve_today_to_selectable,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidMinMaxError,
    StreamlitInvalidParameterTypeError,
    StreamlitInvalidWidthError,
    StreamlitValueAboveMaxError,
    StreamlitValueBelowMinError,
    StreamlitValueError,
)
from streamlit.proto.DateInput_pb2 import DateInput as DateInputProto
from streamlit.proto.LabelVisibility_pb2 import LabelVisibility
from streamlit.proto.WidgetStates_pb2 import WidgetState
from streamlit.runtime.state import get_session_state
from streamlit.runtime.state.widget_checks import Violation
from streamlit.testing.v1.app_test import AppTest
from tests import testutil
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.elements.layout_test_utils import WidthConfigFields

TODAY = datetime.today()


class DateInputTest(DeltaGeneratorTestCase):
    """Test ability to marshall date_input protos."""

    def test_just_label(self):
        """Test that it can be called with no value."""
        st.date_input("the label")

        c = self.get_delta_from_queue().new_element.date_input
        assert c.label == "the label"
        assert (
            c.label_visibility.value == LabelVisibility.LabelVisibilityOptions.VISIBLE
        )
        assert (
            datetime.strptime(c.default[0], "%Y-%m-%d").date() <= datetime.now().date()
        )
        assert not c.disabled
        assert not c.required

    def test_just_disabled(self):
        """Test that it can be called with disabled param."""
        st.date_input("the label", disabled=True)

        c = self.get_delta_from_queue().new_element.date_input
        assert c.disabled

    def test_none_value(self):
        """Test that it can be called with None as value."""
        st.date_input("the label", value=None)

        c = self.get_delta_from_queue().new_element.date_input
        assert c.label == "the label"
        # If a proto property is null is not determined by this value,
        # but by the check via the HasField method:
        assert c.default == []

    def test_today_bound_keeps_widget_id_stable_across_days(self) -> None:
        """Test that a ``"today"`` bound resolves per run but stays symbolic in the ID."""

        def render_on(day: date) -> DateInputProto:
            class FixedDateTime(datetime):
                @classmethod
                def now(cls, tz: Any = None) -> datetime:
                    return datetime(day.year, day.month, day.day, 12, 0)

            with patch(
                "streamlit.elements.widgets.time_widgets.datetime", FixedDateTime
            ):
                st.date_input(
                    "the label",
                    value=date(2024, 6, 1),
                    min_value="today",
                    max_value=date(2024, 12, 31),
                )
            return self.get_delta_from_queue().new_element.date_input

        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            first = render_on(date(2024, 3, 9))
            second = render_on(date(2024, 3, 10))

        assert first.min == "2024-03-09"
        assert second.min == "2024-03-10"
        assert first.id == second.id

    @parameterized.expand([(True,), (False,)])
    def test_required_sets_proto_field(self, required: bool) -> None:
        """Test that required is marshalled to the proto field."""
        st.date_input("the label", required=required)

        c = self.get_delta_from_queue().new_element.date_input
        assert c.required is required

    def test_required_is_in_unkeyed_widget_id(self) -> None:
        """Test that toggling required without a key changes the widget ID."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.date_input("the label", required=False)
            id1 = self.get_delta_from_queue().new_element.date_input.id
            st.date_input("the label", required=True)
            id2 = self.get_delta_from_queue().new_element.date_input.id
            assert id1 != id2

    def test_required_not_in_keyed_widget_id(self) -> None:
        """Test that toggling required with a key keeps the widget ID.

        Unlike format, required cannot make a stored date illegal, so it is
        not on the keyed-identity allowlist.
        """
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.date_input("the label", key="date_input_key", required=False)
            id1 = self.get_delta_from_queue().new_element.date_input.id
            st.date_input("the label", key="date_input_key", required=True)
            id2 = self.get_delta_from_queue().new_element.date_input.id
            assert id1 == id2

    def test_required_does_not_change_today_default(self) -> None:
        """required=True does not replace the today default with an empty value."""
        st.date_input("the label", required=True)

        c = self.get_delta_from_queue().new_element.date_input
        assert len(c.default) == 1
        assert c.required

    def test_required_with_none_value_stays_empty(self) -> None:
        """Empty required fields still need an explicit empty value."""
        st.date_input("the label", value=None, required=True)

        c = self.get_delta_from_queue().new_element.date_input
        assert c.default == []
        assert c.required

    @parameterized.expand(
        [
            # Epoch
            (date(1970, 1, 1), ["1970-01-01"]),
            # All scalar types
            (date(1971, 2, 3), ["1971-02-03"]),
            (datetime(2019, 7, 6, 21, 15), ["2019-07-06"]),
            ("1971-02-03", ["1971-02-03"]),
            ("1971-02-03 12:34:56", ["1971-02-03"]),
            # Lists
            ([], []),
            ([datetime(2019, 7, 6, 21, 15)], ["2019-07-06"]),
            (
                [date(2019, 7, 6), date(2020, 8, 7)],
                ["2019-07-06", "2020-08-07"],
            ),
            (
                [datetime(2019, 7, 6, 21, 15), datetime(2020, 8, 7, 21, 15)],
                ["2019-07-06", "2020-08-07"],
            ),
            (
                ["2019-07-06", "2020-08-07"],
                ["2019-07-06", "2020-08-07"],
            ),
            # Mixed list
            (
                [date(2019, 7, 6), datetime(2020, 8, 7, 21, 15)],
                ["2019-07-06", "2020-08-07"],
            ),
        ]
    )
    def test_value_types(self, arg_value, proto_value):
        """Test that it supports different types of values."""
        st.date_input("the label", arg_value)

        c = self.get_delta_from_queue().new_element.date_input
        assert c.label == "the label"
        assert c.default == proto_value

    @parameterized.expand(
        [
            ("2000-01-02", "1999-10-11", "2001-02-03"),
            ("2000-01-02", "1999-10-11 12:34:56", "2001-02-03 11:22:33"),
            ("2000-01-02", date(1999, 10, 11), date(2001, 2, 3)),
            ("2000-01-02", datetime(1999, 10, 11), datetime(2001, 2, 3)),
        ]
    )
    def test_min_max_value_types(self, arg_value, min_date_value, max_date_value):
        """Test the datatypes accepted by min_value/max_value."""
        st.date_input("the label", arg_value, min_date_value, max_date_value)

        c = self.get_delta_from_queue().new_element.date_input
        assert c.label == "the label"
        assert c.min == "1999-10-11"
        assert c.max == "2001-02-03"

    @parameterized.expand(
        [
            (date(1961, 4, 12), "1951-04-12", "1971-04-12"),
            (date(2020, 2, 29), "2010-02-28", "2030-02-28"),
            # TODO: Find a way to mock date.today()
            #       Add test for empty value list case
            ([date(2021, 4, 26)], "2011-04-26", "2031-04-26"),
            ([date(2007, 2, 4), date(2012, 1, 3)], "1997-02-04", "2022-01-03"),
            # GH#7427: date.max / date.min clamp instead of overflowing
            (date.max, "9989-12-31", "9999-12-31"),
            (date.min, "0001-01-01", "0011-01-01"),
        ]
    )
    def test_min_max_values(self, arg_value, min_date_value, max_date_value):
        """Test that it calculates min, max date value range if not provided"""
        st.date_input("the label", arg_value)

        c = self.get_delta_from_queue().new_element.date_input
        assert c.label == "the label"
        assert c.min == min_date_value
        assert c.max == max_date_value

    @parameterized.expand(
        [
            (
                TODAY,
                TODAY + timedelta(days=7),
                TODAY + timedelta(days=14),
                StreamlitValueBelowMinError,
            ),
            (
                TODAY + timedelta(days=8),
                TODAY,
                TODAY + timedelta(days=7),
                StreamlitValueAboveMaxError,
            ),
            (
                [TODAY, TODAY + timedelta(2)],
                TODAY + timedelta(days=7),
                TODAY + timedelta(days=14),
                StreamlitValueBelowMinError,
            ),
            (
                [TODAY, TODAY + timedelta(8)],
                TODAY + timedelta(days=7),
                TODAY + timedelta(days=14),
                StreamlitValueBelowMinError,
            ),
            (
                [TODAY, TODAY + timedelta(8)],
                TODAY,
                TODAY + timedelta(days=7),
                StreamlitValueAboveMaxError,
            ),
        ]
    )
    def test_value_out_of_range(self, value, min_date, max_date, expected_error):
        with pytest.raises(expected_error):
            st.date_input(
                "the label", value=value, min_value=min_date, max_value=max_date
            )

    @parameterized.expand(
        [
            (TODAY, TODAY, TODAY + timedelta(days=14)),
            (
                TODAY + timedelta(days=14),
                TODAY,
                TODAY + timedelta(days=14),
            ),
            (
                TODAY + timedelta(days=10),
                TODAY,
                TODAY + timedelta(days=14),
            ),
            (
                [TODAY + timedelta(1), TODAY + timedelta(2)],
                TODAY,
                TODAY + timedelta(days=14),
            ),
            (
                [TODAY, TODAY + timedelta(14)],
                TODAY,
                TODAY + timedelta(days=14),
            ),
            (TODAY, TODAY, TODAY),
        ]
    )
    def test_value_in_range(self, value, min_date, max_date):
        st.date_input("the label", value=value, min_value=min_date, max_value=max_date)
        # No need to assert anything. Testing if not throwing an error.

    def test_min_max_exception(self):
        """min_value after max_value raises StreamlitInvalidMinMaxError."""
        with pytest.raises(StreamlitInvalidMinMaxError, match="cannot be greater than"):
            st.date_input(
                "the label",
                min_value=date(2022, 1, 1),
                max_value=date(2020, 1, 1),
            )

    def test_default_min_if_today_is_before_min(self):
        min_date = date(9998, 2, 28)
        st.date_input("the label", min_value=min_date, max_value=date(9999, 2, 28))

        c = self.get_delta_from_queue().new_element.date_input
        assert datetime.strptime(c.default[0], "%Y-%m-%d").date() == min_date

    def test_default_max_if_today_is_after_min(self):
        max_date = date(1001, 2, 28)
        st.date_input("the label", min_value=date(1000, 2, 28), max_value=max_date)

        c = self.get_delta_from_queue().new_element.date_input
        assert datetime.strptime(c.default[0], "%Y-%m-%d").date() == max_date

    def test_range_session_state(self):
        """Test a range set by session state."""
        date_range_input = [date(2024, 1, 15), date(2024, 1, 15) + timedelta(2)]
        state = st.session_state
        state["date_range"] = date_range_input.copy()

        date_range = st.date_input(
            "select a date range",
            key="date_range",
        )

        c = self.get_delta_from_queue().new_element.date_input

        assert date_range == date_range_input

        assert c.value == ["2024-01-15", "2024-01-17"]
        assert c.is_range

    def test_inside_column(self):
        """Test that it works correctly inside a column."""
        col1, _col2 = st.columns(2)

        with col1:
            st.date_input("foo")

        all_deltas = self.get_all_deltas_from_queue()

        # 4 elements will be created: 1 horizontal block, 2 columns, 1 widget
        assert len(all_deltas) == 4
        date_input_proto = self.get_delta_from_queue().new_element.date_input

        assert date_input_proto.label == "foo"

    @parameterized.expand(
        [
            ("visible", LabelVisibility.LabelVisibilityOptions.VISIBLE),
            ("hidden", LabelVisibility.LabelVisibilityOptions.HIDDEN),
            ("collapsed", LabelVisibility.LabelVisibilityOptions.COLLAPSED),
        ]
    )
    def test_label_visibility(self, label_visibility_value, proto_value):
        """Test that it can be called with label_visibility param."""
        st.date_input("the label", label_visibility=label_visibility_value)

        c = self.get_delta_from_queue().new_element.date_input
        assert c.label_visibility.value == proto_value

    def test_label_visibility_wrong_value(self):
        with pytest.raises(StreamlitValueError) as e:
            st.date_input("the label", label_visibility="wrong_value")
        assert (
            str(e.value)
            == "Invalid `label_visibility` value. Supported values: 'visible', 'hidden', 'collapsed'."
        )

    @parameterized.expand(
        [
            ("YYYY/MM/DD"),
            ("DD/MM/YYYY"),
            ("MM/DD/YYYY"),
            ("YYYY.MM.DD"),
            ("DD.MM.YYYY"),
            ("MM.DD.YYYY"),
            ("YYYY-MM-DD"),
            ("DD-MM-YYYY"),
            ("MM-DD-YYYY"),
        ]
    )
    def test_supported_date_format_values(self, format: str):
        """Test that it can be called with supported date formats."""
        st.date_input("the label", format=format)
        msg = self.get_delta_from_queue().new_element.date_input
        assert msg.label == "the label"
        assert msg.format == format

    @parameterized.expand(
        [
            ("YYYY:MM:DD"),  # Unexpected separator
            ("DD:MM:YYYY"),  # Unexpected separator
            ("MM:DD:YYYY"),  # Unexpected separator
            ("YYYY/DD/MM"),  # Incorrect order
            ("DD/YYYY/MM"),  # Incorrect order
            ("MM/YYYY/DD"),  # Incorrect order
            ("YYYY/MM/DDo"),  # Unsupported format
            ("DDo/MM/YYYY"),  # Unsupported format
            ("Mo/DD/YYYY"),  # Unsupported format
            ("Q/DD/YYYY"),  # Unsupported format
            ("YYYY/QQ/DD"),  # Unsupported format
            ("YYYY/Q/DD"),  # Unsupported format
            ("YYYY/MM/DD HH:mm:ss"),  # Unsupported format
            ("YYYY/MM-DD"),  # Mixed separators are not supported
            (""),  # Empty not allowed
        ]
    )
    def test_invalid_date_format_values(self, format: str):
        """Test that it raises an exception for invalid date formats."""
        with pytest.raises(StreamlitValueError):
            st.date_input("the label", format=format)

    def test_invalid_date_format_type(self) -> None:
        """Non-string format values raise StreamlitInvalidParameterTypeError."""
        with pytest.raises(StreamlitInvalidParameterTypeError):
            st.date_input("the label", format=123)  # type: ignore[arg-type]

    def test_shows_cached_widget_replay_warning(self):
        """Test that a warning is shown when this widget is used inside a cached function."""
        st.cache_data(lambda: st.date_input("the label"))()

        # The widget itself is still created, so we need to go back one element more:
        el = self.get_delta_from_queue(-3).new_element.exception
        assert el.type == "CachedWidgetWarning"
        assert el.is_warning

    def test_width_config_default(self):
        """Test that default width is 'stretch'."""
        st.date_input("the label")

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert c.width_config.use_stretch

    def test_width_config_pixel(self):
        """Test that pixel width works properly."""
        st.date_input("the label", width=200)

        c = self.get_delta_from_queue().new_element
        assert (
            c.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert c.width_config.pixel_width == 200

    def test_width_config_stretch(self):
        """Test that 'stretch' width works properly."""
        st.date_input("the label", width="stretch")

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
            st.date_input("the label", width=width)

    def test_stable_id_with_key_single(self):
        """Test that the widget ID is stable for single date when a stable key is provided."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            # First render with certain params (keep format stable as it's whitelisted)
            st.date_input(
                label="Label 1",
                key="date_input_key",
                value=date(2020, 1, 1),
                help="Help 1",
                disabled=False,
                width="stretch",
                on_change=lambda: None,
                args=("arg1", "arg2"),
                kwargs={"kwarg1": "kwarg1"},
                label_visibility="visible",
                min_value=date(2010, 1, 1),
                max_value=date(2030, 1, 1),
                # Whitelisted kwargs:
                format="YYYY/MM/DD",
            )
            c1 = self.get_delta_from_queue().new_element.date_input
            id1 = c1.id

            # Second render with different params including min/max (dynamic changes supported)
            st.date_input(
                label="Label 2",
                key="date_input_key",
                value=date(2021, 1, 1),
                help="Help 2",
                disabled=True,
                width=200,
                on_change=lambda: None,
                args=("arg_1", "arg_2"),
                kwargs={"kwarg_1": "kwarg_1"},
                label_visibility="hidden",
                min_value=date(2015, 1, 1),
                max_value=date(2025, 1, 1),
                # Whitelisted kwargs:
                format="YYYY/MM/DD",
                # Not on the format allowlist; must not change keyed identity.
                required=True,
            )
            c2 = self.get_delta_from_queue().new_element.date_input
            id2 = c2.id
            assert id1 == id2

    def test_whitelisted_stable_key_kwargs_single(self):
        """Test that the widget ID changes for single mode when format changes even
        when the key is provided. min_value and max_value are not whitelisted since
        they support dynamic changes."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            # Test that format change causes ID to change
            st.date_input(
                label="Label",
                key="date_input_key_1",
                value=date(2020, 1, 1),
                min_value=date(2010, 1, 1),
                max_value=date(2030, 1, 1),
                format="YYYY/MM/DD",
            )
            c1 = self.get_delta_from_queue().new_element.date_input
            id1 = c1.id

            st.date_input(
                label="Label",
                key="date_input_key_1",
                value=date(2020, 1, 1),
                min_value=date(2010, 1, 1),
                max_value=date(2030, 1, 1),
                format="DD/MM/YYYY",  # Changed format
            )
            c2 = self.get_delta_from_queue().new_element.date_input
            id2 = c2.id
            assert id1 != id2

            # Verify min_value/max_value changes do NOT cause ID to change
            st.date_input(
                label="Label",
                key="date_input_key_2",
                value=date(2020, 1, 1),
                min_value=date(2010, 1, 1),
                max_value=date(2030, 1, 1),
                format="YYYY/MM/DD",
            )
            c3 = self.get_delta_from_queue().new_element.date_input
            id3 = c3.id

            st.date_input(
                label="Label",
                key="date_input_key_2",
                value=date(2020, 1, 1),
                min_value=date(2015, 1, 1),  # Changed min_value
                max_value=date(2025, 1, 1),  # Changed max_value
                format="YYYY/MM/DD",
            )
            c4 = self.get_delta_from_queue().new_element.date_input
            id4 = c4.id
            assert id3 == id4  # ID should NOT change when min/max changes

    def test_whitelisted_stable_key_kwargs_range(self):
        """Test that the widget ID changes for range mode when format changes
        even when the key is provided. min_value and max_value are not whitelisted
        since they support dynamic changes."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            # Test that format change causes ID to change
            st.date_input(
                label="Label",
                key="date_input_key_range_1",
                value=(date(2019, 7, 6), date(2019, 7, 8)),
                min_value=date(2009, 7, 6),
                max_value=date(2029, 7, 8),
                format="YYYY/MM/DD",
            )
            c1 = self.get_delta_from_queue().new_element.date_input
            id1 = c1.id

            st.date_input(
                label="Label",
                key="date_input_key_range_1",
                value=(date(2019, 7, 6), date(2019, 7, 8)),
                min_value=date(2009, 7, 6),
                max_value=date(2029, 7, 8),
                format="DD/MM/YYYY",  # Changed format
            )
            c2 = self.get_delta_from_queue().new_element.date_input
            id2 = c2.id
            assert id1 != id2

            # Verify min_value/max_value changes do NOT cause ID to change
            st.date_input(
                label="Label",
                key="date_input_key_range_2",
                value=(date(2019, 7, 6), date(2019, 7, 8)),
                min_value=date(2009, 7, 6),
                max_value=date(2029, 7, 8),
                format="YYYY/MM/DD",
            )
            c3 = self.get_delta_from_queue().new_element.date_input
            id3 = c3.id

            st.date_input(
                label="Label",
                key="date_input_key_range_2",
                value=(date(2019, 7, 6), date(2019, 7, 8)),
                min_value=date(2015, 7, 6),  # Changed min_value
                max_value=date(2025, 7, 8),  # Changed max_value
                format="YYYY/MM/DD",
            )
            c4 = self.get_delta_from_queue().new_element.date_input
            id4 = c4.id
            assert id3 == id4  # ID should NOT change when min/max changes


def test_date_input_interaction():
    """Test interactions with an empty date_input widget."""

    def script():
        import streamlit as st

        st.date_input("the label", value=None)

    at = AppTest.from_function(script).run()
    date_input = at.date_input[0]
    assert date_input.value is None

    # Set the value to a specific date (must be within min/max bounds)
    at = date_input.set_value(date(2025, 6, 15)).run()
    date_input = at.date_input[0]
    assert date_input.value == date(2025, 6, 15)

    # # Clear the value
    at = date_input.set_value(None).run()
    date_input = at.date_input[0]
    assert date_input.value is None


def test_None_session_state_value_retained():
    def script():
        import streamlit as st

        if "date_input" not in st.session_state:
            st.session_state["date_input"] = None

        st.date_input("date_input", key="date_input")
        st.button("button")

    at = AppTest.from_function(script).run()
    at = at.button[0].click().run()
    assert at.date_input[0].value is None


def _prefilled_date_input_script(value: "Any", prefill: "Any") -> None:
    import streamlit as st

    if "d" not in st.session_state:
        st.session_state.d = prefill

    st.date_input("Date", value=value, key="d")


@pytest.mark.parametrize(
    ("value", "prefill", "warns"),
    [
        (None, date(2026, 1, 15), False),
        ([], (date(2026, 1, 1), date(2026, 1, 31)), False),
        ((), (date(2026, 1, 1), date(2026, 1, 31)), False),
        ([date(2026, 1, 1)], (date(2026, 1, 1), date(2026, 1, 31)), True),
    ],
)
@patch("streamlit.elements.lib.policies._shown_default_value_warning", new=False)
@patch("streamlit.elements.lib.policies._LOGGER")
@testutil.patch_config_options({"global.disableWidgetStateDuplicationWarning": False})
def test_session_state_prefill_warns_only_for_non_empty_value(
    patched_logger: MagicMock, value: Any, prefill: Any, warns: bool
) -> None:
    """Prefilling through Session State warns only when ``value`` is a non-empty default."""
    at = AppTest.from_function(
        _prefilled_date_input_script, args=(value, prefill)
    ).run()

    assert at.date_input(key="d").value == prefill
    assert patched_logger.warning.called is warns


def test_dynamic_min_value_resets_value_when_below_new_min():
    """Test that value resets to default when dynamically changing min_value makes current value invalid."""

    def script():
        from datetime import date

        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # New min_value makes the previous value invalid
            value = st.date_input(
                "date",
                min_value=date(2024, 6, 1),
                max_value=date(2024, 12, 31),
                key="date",
                value=date(2024, 7, 15),
            )
        else:
            value = st.date_input(
                "date",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 12, 31),
                key="date",
                value=date(2024, 5, 15),
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.date_input[0].value == date(2024, 5, 15)

    # Set value to March 1 (valid with min_value=Jan 1)
    at = at.date_input[0].set_value(date(2024, 3, 1)).run()
    assert at.date_input[0].value == date(2024, 3, 1)

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # Now min_value=June 1, so March 1 is invalid and should reset to default (July 15)
    assert at.date_input[0].value == date(2024, 7, 15)


def test_dynamic_max_value_resets_value_when_above_new_max():
    """Test that value resets to default when dynamically changing max_value makes current value invalid."""

    def script():
        from datetime import date

        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # New max_value makes the previous value invalid
            value = st.date_input(
                "date",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 6, 30),
                key="date",
                value=date(2024, 3, 15),
            )
        else:
            value = st.date_input(
                "date",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 12, 31),
                key="date",
                value=date(2024, 5, 15),
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.date_input[0].value == date(2024, 5, 15)

    # Set value to October 1 (valid with max_value=Dec 31)
    at = at.date_input[0].set_value(date(2024, 10, 1)).run()
    assert at.date_input[0].value == date(2024, 10, 1)

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # Now max_value=June 30, so October 1 is invalid and should reset to default (March 15)
    assert at.date_input[0].value == date(2024, 3, 15)


def test_dynamic_bounds_preserves_valid_value():
    """Test that value is preserved when it remains valid after bound changes."""

    def script():
        from datetime import date

        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # Changing bounds but May 15 is still valid (between Apr 1 and Sep 30)
            value = st.date_input(
                "date",
                min_value=date(2024, 4, 1),
                max_value=date(2024, 9, 30),
                key="date",
                value=date(2024, 5, 15),
            )
        else:
            value = st.date_input(
                "date",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 12, 31),
                key="date",
                value=date(2024, 5, 15),
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.date_input[0].value == date(2024, 5, 15)

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # Value should be preserved because it's still within the new bounds
    assert at.date_input[0].value == date(2024, 5, 15)


def test_dynamic_bounds_with_range_resets_when_start_below_min():
    """Test that range date input resets when start date becomes invalid."""

    def script():
        from datetime import date

        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # New min_value makes the start date of the previous range invalid
            value = st.date_input(
                "date",
                min_value=date(2024, 6, 1),
                max_value=date(2024, 12, 31),
                key="date",
                value=(date(2024, 7, 1), date(2024, 8, 1)),
            )
        else:
            value = st.date_input(
                "date",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 12, 31),
                key="date",
                value=(date(2024, 5, 1), date(2024, 6, 1)),
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.date_input[0].value == (date(2024, 5, 1), date(2024, 6, 1))

    # Set value to a range starting Feb 1 (valid with min_value=Jan 1)
    at = at.date_input[0].set_value((date(2024, 2, 1), date(2024, 3, 1))).run()
    assert at.date_input[0].value == (date(2024, 2, 1), date(2024, 3, 1))

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # Now min_value=June 1, so Feb 1 - Mar 1 range is invalid and should reset
    assert at.date_input[0].value == (date(2024, 7, 1), date(2024, 8, 1))


def test_dynamic_bounds_with_range_resets_when_end_above_max():
    """Test that range date input resets when end date becomes invalid."""

    def script():
        from datetime import date

        import streamlit as st

        if "update_bounds" not in st.session_state:
            st.session_state["update_bounds"] = False

        if st.session_state["update_bounds"]:
            # New max_value makes the end date of the previous range invalid
            value = st.date_input(
                "date",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 6, 30),
                key="date",
                value=(date(2024, 3, 1), date(2024, 4, 1)),
            )
        else:
            value = st.date_input(
                "date",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 12, 31),
                key="date",
                value=(date(2024, 5, 1), date(2024, 6, 1)),
            )
        st.write(f"value: {value}")

        if st.button("Toggle bounds"):
            st.session_state["update_bounds"] = not st.session_state["update_bounds"]

    at = AppTest.from_function(script).run()
    assert at.date_input[0].value == (date(2024, 5, 1), date(2024, 6, 1))

    # Set value to a range ending Nov 1 (valid with max_value=Dec 31)
    at = at.date_input[0].set_value((date(2024, 9, 1), date(2024, 11, 1))).run()
    assert at.date_input[0].value == (date(2024, 9, 1), date(2024, 11, 1))

    # Toggle bounds - the click updates session_state["update_bounds"] to True
    at = at.button[0].click().run()
    # AppTest requires an additional run to process the widget with the new bounds
    at = at.run()
    # Now max_value=June 30, so Sep 1 - Nov 1 range is invalid and should reset
    assert at.date_input[0].value == (date(2024, 3, 1), date(2024, 4, 1))


def test_session_state_value_out_of_range_resets_to_default():
    """Test that out of range session_state values reset to default.

    When session_state is set to a value outside min/max bounds, the widget
    should reset to its default value (similar to dynamic options in selectbox).
    This supports dynamic min/max value changes.
    """
    # Value below min - should reset to default
    st.session_state.date_input_below_min = date(2024, 1, 1)
    result = st.date_input(
        "date_input",
        min_value=date(2024, 6, 1),
        max_value=date(2024, 12, 31),
        key="date_input_below_min",
        value=date(2024, 7, 15),
    )
    assert result == date(2024, 7, 15)  # Reset to default value

    # Value above max - should reset to default
    st.session_state.date_input_above_max = date(2024, 12, 15)
    result = st.date_input(
        "date_input",
        min_value=date(2024, 1, 1),
        max_value=date(2024, 6, 30),
        key="date_input_above_max",
        value=date(2024, 3, 15),
    )
    assert result == date(2024, 3, 15)  # Reset to default value


class DateInputBindQueryParamsTest(DeltaGeneratorTestCase):
    """Tests for date_input bind='query-params' functionality."""

    def test_bind_query_params_sets_query_param_key(self):
        """Test that bind='query-params' with a key sets query_param_key in proto."""
        st.date_input("the label", key="my_key", bind="query-params")

        c = self.get_delta_from_queue().new_element.date_input
        assert c.query_param_key == "my_key"

    def test_bind_query_params_without_key_raises_exception(self):
        """Test that bind='query-params' without a key raises an exception."""
        with pytest.raises(StreamlitAPIException, match=r"must have a unique 'key'"):
            st.date_input("the label", bind="query-params")

    def test_no_bind_does_not_set_query_param_key(self):
        """Test that without bind parameter, query_param_key is not set."""
        st.date_input("the label", key="my_key")

        c = self.get_delta_from_queue().new_element.date_input
        assert c.query_param_key == ""

    def test_invalid_bind_value_raises_exception(self):
        """Test that an invalid bind value raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError, match=r"Invalid `bind` value"):
            st.date_input("the label", key="my_key", bind="invalid-value")

    def test_bind_query_params_with_explicit_value(self):
        """Test that bind works when value is explicitly set."""
        st.date_input(
            "the label",
            value=date(2025, 1, 15),
            key="my_key",
            bind="query-params",
        )

        c = self.get_delta_from_queue().new_element.date_input
        assert c.query_param_key == "my_key"
        assert c.default == ["2025-01-15"]

    def test_bind_query_params_with_none_value(self):
        """Test that bind works with value=None (clearable)."""
        st.date_input("the label", value=None, key="my_key", bind="query-params")

        c = self.get_delta_from_queue().new_element.date_input
        assert c.query_param_key == "my_key"
        assert list(c.default) == []

    def test_bind_query_params_with_range(self):
        """Test that bind works with range mode."""
        st.date_input(
            "the label",
            value=[date(2025, 3, 1), date(2025, 3, 15)],
            key="my_key",
            bind="query-params",
        )

        c = self.get_delta_from_queue().new_element.date_input
        assert c.query_param_key == "my_key"
        assert c.is_range is True
        assert list(c.default) == ["2025-03-01", "2025-03-15"]


def _wire(dates: list[str] | None) -> Any:
    """Dates as a validator receives them: a protobuf array, or None when unset."""
    if dates is None:
        return None
    return WidgetState(string_array_value={"data": dates}).string_array_value.data


class TestDateInputSerdeISO:
    """Tests for DateInputSerde ISO 8601 format parsing."""

    def test_deserialize_iso_format_single(self):
        """Test that the ISO YYYY-MM-DD wire format is correctly parsed."""
        values = _DateInputValues(
            value=(date(2025, 1, 15),),
            is_range=False,
            min=date(2020, 1, 1),
            max=date(2030, 12, 31),
        )
        serde = DateInputSerde(values)
        result = serde.deserialize(["2025-01-15"])
        assert result == date(2025, 1, 15)

    def test_deserialize_iso_format_range(self):
        """Test that ISO format works for range mode."""
        values = _DateInputValues(
            value=(date(2025, 3, 1), date(2025, 3, 15)),
            is_range=True,
            min=date(2020, 1, 1),
            max=date(2030, 12, 31),
        )
        serde = DateInputSerde(values)
        result = serde.deserialize(["2025-03-01", "2025-03-15"])
        assert result == (date(2025, 3, 1), date(2025, 3, 15))

    def test_deserialize_invalid_format_raises(self) -> None:
        """Unparseable text raises, which URL seeding catches and clears."""
        values = _DateInputValues(
            value=(date(2025, 1, 15),),
            is_range=False,
            min=date(2020, 1, 1),
            max=date(2030, 12, 31),
        )
        serde = DateInputSerde(values)
        with pytest.raises(ValueError, match="Unable to parse") as raised:
            serde.deserialize(["not-a-date"])
        assert "not-a-date" not in str(raised.value)

    def test_deserialize_reads_the_legacy_layout(self) -> None:
        """The legacy YYYY/MM/DD layout of old links is still read."""
        values = _DateInputValues(
            value=(date(2025, 1, 15),),
            is_range=False,
            min=date(2020, 1, 1),
            max=date(2030, 12, 31),
        )
        serde = DateInputSerde(values)
        assert serde.deserialize(["2025/01/16"]) == date(2025, 1, 16)

    def test_deserialize_none_returns_default(self):
        """Test that None ui_value returns the default value."""
        values = _DateInputValues(
            value=(date(2025, 1, 15),),
            is_range=False,
            min=date(2020, 1, 1),
            max=date(2030, 12, 31),
        )
        serde = DateInputSerde(values)
        result = serde.deserialize(None)
        assert result == date(2025, 1, 15)

    def test_deserialize_empty_range(self):
        """Test that empty array for range mode returns empty tuple."""
        values = _DateInputValues(
            value=None,
            is_range=True,
            min=date(2020, 1, 1),
            max=date(2030, 12, 31),
        )
        serde = DateInputSerde(values)
        result = serde.deserialize([])
        assert result == ()

    def test_deserialize_passes_out_of_bounds_dates_through(self) -> None:
        """Out-of-bounds and reversed dates are validate's to refuse."""
        single = DateInputSerde(
            _DateInputValues(
                value=(date(2025, 1, 15),),
                is_range=False,
                min=date(2020, 1, 1),
                max=date(2026, 12, 31),
            )
        )
        span = DateInputSerde(
            _DateInputValues(
                value=(date(2025, 3, 1), date(2025, 3, 15)),
                is_range=True,
                min=date(2020, 1, 1),
                max=date(2026, 12, 31),
            )
        )
        assert single.deserialize(["2030-06-15"]) == date(2030, 6, 15)
        assert span.deserialize(["2025-03-15", "2019-01-01"]) == (
            date(2025, 3, 15),
            date(2019, 1, 1),
        )

    @pytest.mark.parametrize(
        ("is_range", "ui_value", "expected"),
        [
            (False, None, None),
            (False, [], None),
            (False, ["2024-06-15"], None),
            # The bounds are inclusive.
            (False, ["2020-01-01"], None),
            (False, ["2026-12-31"], None),
            (False, ["2024-06-15", "2024-06-16"], {"item_counts": (0, 1)}),
            (False, ["2027-01-01"], "out_of_range"),
            (False, ["2019-12-31"], "out_of_range"),
            # The legacy layout is only read from links, never sent.
            (False, ["2024/06/15"], "malformed"),
            (False, ["2024-6-15"], "malformed"),
            (False, ["2024-06-15T00:00"], "malformed"),
            # A range may be empty or hold only its start, as while picking.
            (True, [], None),
            (True, ["2024-06-15"], None),
            (True, ["2024-06-15", "2024-06-15"], None),
            (True, ["2024-06-15", "2024-06-20"], None),
            (True, ["2024-06-20", "2024-06-15"], {"order": True}),
            (
                True,
                ["2024-06-15", "2024-06-16", "2024-06-17"],
                {"item_counts": (0, 1, 2)},
            ),
            (True, ["2024-06-15", "2027-01-01"], "out_of_range"),
        ],
    )
    def test_validate(
        self, is_range: bool, ui_value: list[str] | None, expected: Any
    ) -> None:
        """Dates in the browser's layout, within the bounds, in a valid shape."""
        serde = DateInputSerde(
            _DateInputValues(
                value=None,
                is_range=is_range,
                min=date(2020, 1, 1),
                max=date(2026, 12, 31),
            )
        )
        violation = serde.validate(_wire(ui_value))
        if expected is None:
            assert violation is None
        elif isinstance(expected, dict):
            assert violation == Violation("bad_shape", expected)
        else:
            assert violation is not None
            assert violation.kind == expected

    @pytest.mark.parametrize(
        ("is_range", "default", "ui_value", "empty"),
        [
            (False, None, ["2024-06-15"], False),
            # `[]` is no date, even with a default.
            (False, (date(2024, 6, 1),), [], True),
            # An unset value reads as the default.
            (False, (date(2024, 6, 1),), None, False),
            (False, None, None, True),
            # A range is empty until both ends are set, as in the browser.
            (True, None, ["2024-06-15", "2024-06-20"], False),
            (True, None, ["2024-06-15"], True),
            (True, None, [], True),
            (True, (date(2024, 6, 1),), None, True),
            (True, (date(2024, 6, 1), date(2024, 6, 5)), None, False),
        ],
    )
    def test_validate_refuses_emptying_a_required_input(
        self,
        is_range: bool,
        default: tuple[date, ...] | None,
        ui_value: list[str] | None,
        empty: bool,
    ) -> None:
        """A required date input needs a date, or a range with both ends."""
        values = _DateInputValues(
            value=default,
            is_range=is_range,
            min=date(2020, 1, 1),
            max=date(2026, 12, 31),
        )
        wire = _wire(ui_value)

        violation = DateInputSerde(values, required=True).validate(wire)

        assert violation == (Violation("empty_required") if empty else None)
        assert DateInputSerde(values).validate(wire) is None

    def test_validate_names_the_bounds(self) -> None:
        """An out-of-range date reports both bounds."""
        serde = DateInputSerde(
            _DateInputValues(
                value=None, is_range=False, min=date(2020, 1, 1), max=date(2026, 12, 31)
            )
        )
        assert serde.validate(["2027-01-01"]) == Violation(
            "out_of_range",
            {"min_value": date(2020, 1, 1), "max_value": date(2026, 12, 31)},
        )

    def test_reversed_range_is_refused_not_reordered(self) -> None:
        """A reversed range is read as sent and refused by validate."""
        values = _DateInputValues(
            value=(date(2025, 3, 1), date(2025, 3, 15)),
            is_range=True,
            min=date(2020, 1, 1),
            max=date(2026, 12, 31),
        )
        serde = DateInputSerde(values)
        reversed_range = ["2025-03-15", "2025-03-01"]
        assert serde.deserialize(reversed_range) == (
            date(2025, 3, 15),
            date(2025, 3, 1),
        )
        assert serde.validate(reversed_range) == Violation("bad_shape", {"order": True})

    def test_deserialize_equal_range_is_accepted(self) -> None:
        """A range with equal start and end dates is accepted unchanged."""
        values = _DateInputValues(
            value=(date(2025, 3, 1), date(2025, 3, 15)),
            is_range=True,
            min=date(2020, 1, 1),
            max=date(2026, 12, 31),
        )
        serde = DateInputSerde(values)
        assert serde.deserialize(["2025-03-10", "2025-03-10"]) == (
            date(2025, 3, 10),
            date(2025, 3, 10),
        )

    def test_deserialize_single_mode_ignores_extra_reversed_url_value(self) -> None:
        """Single-date mode keeps the first URL value even if a second is earlier."""
        values = _DateInputValues(
            value=(date(2025, 1, 15),),
            is_range=False,
            min=date(2020, 1, 1),
            max=date(2026, 12, 31),
        )
        serde = DateInputSerde(values)
        assert serde.deserialize(["2025-06-01", "2025-01-01"]) == date(2025, 6, 1)

    def test_deserialize_in_bounds_succeeds(self):
        """Test that a date within bounds is accepted."""
        values = _DateInputValues(
            value=(date(2025, 1, 15),),
            is_range=False,
            min=date(2020, 1, 1),
            max=date(2026, 12, 31),
        )
        serde = DateInputSerde(values)
        assert serde.deserialize(["2024-06-15"]) == date(2024, 6, 15)
        # Boundary values should be accepted
        assert serde.deserialize(["2020-01-01"]) == date(2020, 1, 1)
        assert serde.deserialize(["2026-12-31"]) == date(2026, 12, 31)

    def test_serialize_produces_iso_format(self):
        """Test that serialize produces ISO 8601 dates."""
        values = _DateInputValues(
            value=(date(2025, 1, 15),),
            is_range=False,
            min=date(2020, 1, 1),
            max=date(2030, 12, 31),
        )
        serde = DateInputSerde(values)
        assert serde.serialize(date(2025, 1, 15)) == ["2025-01-15"]
        assert serde.serialize((date(2025, 3, 1), date(2025, 3, 15))) == [
            "2025-03-01",
            "2025-03-15",
        ]
        assert serde.serialize(None) == []


def test_datetime_session_state_value_with_date_bounds():
    """Test that datetime values in session_state can be compared with date bounds.

    Regression test for https://github.com/streamlit/streamlit/issues/14109
    When a datetime.datetime value is stored in session_state and compared against
    datetime.date min/max bounds, the validation should not raise TypeError.
    """
    from datetime import datetime as dt

    def script():
        from datetime import date, datetime

        import streamlit as st

        # Initialize session_state with a datetime value
        if "date" not in st.session_state:
            st.session_state["date"] = datetime(2025, 6, 15, 12, 30, 0)

        # Use date_input with date bounds - this should not raise TypeError
        result = st.date_input(
            "Select date",
            key="date",
            min_value=date(2025, 1, 1),
            max_value=date(2025, 12, 31),
        )
        st.write(f"result: {result}")

    at = AppTest.from_function(script).run()
    # This should not raise TypeError (the bug being fixed)
    assert not at.exception
    # The widget preserves the datetime type from session_state
    assert at.date_input[0].value == dt(2025, 6, 15, 12, 30, 0)


class DateInputOnChangeModeTest(DeltaGeneratorTestCase):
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
        st.date_input("the label", on_change=on_change)

        c = self.get_delta_from_queue().new_element.date_input
        assert c.ignore_rerun is expected_ignore_rerun

    def test_on_change_invalid_mode_raises_exception(self) -> None:
        """Test that invalid on_change mode raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.date_input("the label", on_change="invalid")

        assert "on_change" in str(exc_info.value)
        assert "'rerun'" in str(exc_info.value)
        assert "'ignore'" in str(exc_info.value)
        assert "a callback function" in str(exc_info.value)

    def test_on_change_non_string_value_raises_exception(self) -> None:
        """Test that a non-string, non-callable on_change raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.date_input("the label", on_change=[])  # type: ignore[arg-type]

        assert "on_change" in str(exc_info.value)

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_on_change_ignore_allowed_inside_form(self) -> None:
        """Test that on_change='ignore' inside a form does not raise."""
        with st.form("form"):
            st.date_input("the label", on_change="ignore")

        c = self.get_delta_from_queue(1).new_element.date_input
        assert c.ignore_rerun is True


class DateInputAvailabilityTest(DeltaGeneratorTestCase):
    """Tests for enabled_dates / disabled_dates."""

    def test_disabled_weekends_proto(self) -> None:
        """BLOCK mode serializes weekend ISO weekdays and no exact dates."""
        st.date_input("day", disabled_dates=["saturday", "sunday"])
        c = self.get_delta_from_queue().new_element.date_input
        assert c.availability_mode == DateInputProto.AvailabilityMode.BLOCK
        assert list(c.filter_weekdays) == [6, 7]
        assert list(c.filter_dates) == []

    def test_enabled_dates_proto(self) -> None:
        """ALLOW mode serializes exact dates and weekdays into filter_* fields."""
        st.date_input(
            "day",
            value=date(2026, 8, 25),
            enabled_dates=[date(2026, 8, 24), date(2026, 8, 25), "monday"],
        )
        c = self.get_delta_from_queue().new_element.date_input
        assert c.availability_mode == DateInputProto.AvailabilityMode.ALLOW
        assert list(c.filter_weekdays) == [1]
        assert list(c.filter_dates) == ["2026-08-24", "2026-08-25"]

    def test_both_parameters_raise(self) -> None:
        """Passing enabled_dates and disabled_dates together is an error."""
        with pytest.raises(StreamlitAPIException, match="cannot be used together"):
            st.date_input(
                "day",
                enabled_dates=["monday"],
                disabled_dates=["saturday"],
            )

    def test_empty_enabled_with_none_value(self) -> None:
        """An empty allowlist is valid when value is None."""
        result = st.date_input("day", value=None, enabled_dates=[])
        c = self.get_delta_from_queue().new_element.date_input
        assert result is None
        assert c.availability_mode == DateInputProto.AvailabilityMode.ALLOW
        assert list(c.default) == []

    def test_range_available_endpoints_accepted(self) -> None:
        """Range mode allows values whose endpoints are selectable."""
        result = st.date_input(
            "period",
            value=(date(2026, 8, 24), date(2026, 8, 28)),  # Mon-Fri
            disabled_dates=["saturday", "sunday"],
        )
        assert result == (date(2026, 8, 24), date(2026, 8, 28))
        c = self.get_delta_from_queue().new_element.date_input
        assert c.is_range is True
        assert c.availability_mode == DateInputProto.AvailabilityMode.BLOCK
        assert list(c.filter_weekdays) == [6, 7]

    @parameterized.expand(
        [
            (
                (date(2026, 8, 22), date(2026, 8, 28)),  # Sat-Fri
                date(2026, 8, 22),
            ),
            (
                (date(2026, 8, 24), date(2026, 8, 29)),  # Mon-Sat
                date(2026, 8, 29),
            ),
        ]
    )
    def test_range_unavailable_endpoint_raises(
        self,
        value: tuple[date, date],
        expected_endpoint: date,
    ) -> None:
        """Unavailable range endpoints raise and name the blocked date."""
        with pytest.raises(
            StreamlitAPIException,
            match=(
                rf"The range `value` endpoint {re.escape(str(expected_endpoint))} "
                r"is not selectable because of `disabled_dates`\. "
                r"Pass a range whose start and end are both selectable\."
            ),
        ):
            st.date_input(
                "period",
                value=value,
                disabled_dates=["saturday", "sunday"],
            )

    def test_range_partial_unavailable_start_raises(self) -> None:
        """The start of a partial range must be selectable."""
        with pytest.raises(StreamlitAPIException, match="not selectable"):
            st.date_input(
                "period",
                value=(date(2026, 8, 22),),  # Saturday
                disabled_dates=["saturday", "sunday"],
            )

    def test_empty_enabled_with_empty_range(self) -> None:
        """An empty allowlist is valid with an empty range value."""
        result = st.date_input("period", value=(), enabled_dates=[])
        assert result == ()
        c = self.get_delta_from_queue().new_element.date_input
        assert c.is_range is True
        assert list(c.default) == []

    def test_explicit_unavailable_value_raises(self) -> None:
        """An explicit unavailable value raises instead of snapping."""
        with pytest.raises(StreamlitAPIException, match="not selectable"):
            st.date_input(
                "day",
                value=date(2024, 3, 9),  # Saturday
                disabled_dates=["saturday", "sunday"],
            )

    def test_out_of_window_exact_dates_dropped_from_proto(self) -> None:
        """Proto omits out-of-window exact dates; element ID still hashes them."""
        st.date_input(
            "day",
            value=date(2026, 8, 25),
            min_value=date(2026, 8, 1),
            max_value=date(2026, 8, 31),
            enabled_dates=[date(2026, 8, 25), date(2020, 1, 1)],
        )
        c = self.get_delta_from_queue().new_element.date_input
        assert list(c.filter_dates) == ["2026-08-25"]

        id_with_oob = c.id
        st.date_input(
            "day",
            value=date(2026, 8, 25),
            min_value=date(2026, 8, 1),
            max_value=date(2026, 8, 31),
            enabled_dates=[date(2026, 8, 25)],
        )
        id_without_oob = self.get_delta_from_queue().new_element.date_input.id
        assert id_with_oob != id_without_oob

    def test_series_and_numpy_unique_accepted(self) -> None:
        """Series, Index.unique(), and NumPy datetime64 arrays are accepted."""
        series = pd.Series([date(2026, 8, 24), date(2026, 8, 25)])
        st.date_input("day", value=date(2026, 8, 25), enabled_dates=series)
        c = self.get_delta_from_queue().new_element.date_input
        assert list(c.filter_dates) == ["2026-08-24", "2026-08-25"]

        unique = pd.Series(
            [pd.Timestamp("2026-08-24"), pd.Timestamp("2026-08-25")]
        ).unique()
        st.date_input("day2", value=date(2026, 8, 25), enabled_dates=unique)
        c2 = self.get_delta_from_queue().new_element.date_input
        assert list(c2.filter_dates) == ["2026-08-24", "2026-08-25"]

        arr = np.array(["2026-08-24", "2026-08-25"], dtype="datetime64[D]")
        st.date_input("day3", value=date(2026, 8, 25), enabled_dates=arr)
        c3 = self.get_delta_from_queue().new_element.date_input
        assert list(c3.filter_dates) == ["2026-08-24", "2026-08-25"]

    def test_availability_in_unkeyed_id(self) -> None:
        """Unkeyed widgets include availability in the element ID."""
        st.date_input("day", disabled_dates=["saturday"])
        id1 = self.get_delta_from_queue().new_element.date_input.id
        st.date_input("day", disabled_dates=["sunday"])
        id2 = self.get_delta_from_queue().new_element.date_input.id
        assert id1 != id2

    def test_availability_id_stable_for_equivalent_filters(self) -> None:
        """Semantically equivalent filters keep a stable unkeyed ID and proto."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.date_input(
                "day",
                value=date(2026, 8, 25),
                enabled_dates=[
                    date(2026, 8, 25),
                    "monday",
                    "2026-08-24",
                    date(2026, 8, 25),
                    "monday",
                ],
            )
            first = self.get_delta_from_queue().new_element.date_input

            st.date_input(
                "day",
                value=date(2026, 8, 25),
                enabled_dates=["monday", "2026-08-25", date(2026, 8, 24)],
            )
            second = self.get_delta_from_queue().new_element.date_input

        assert first.id == second.id
        assert list(first.filter_dates) == ["2026-08-24", "2026-08-25"]
        assert list(second.filter_dates) == ["2026-08-24", "2026-08-25"]
        assert list(first.filter_weekdays) == [1]
        assert list(second.filter_weekdays) == [1]

    def test_availability_not_in_keyed_id(self) -> None:
        """Keyed widgets keep a stable ID when only availability changes."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.date_input("day", key="k", disabled_dates=["saturday"])
            id1 = self.get_delta_from_queue().new_element.date_input.id
            st.date_input("day", key="k", disabled_dates=["sunday"])
            id2 = self.get_delta_from_queue().new_element.date_input.id
            assert id1 == id2

    def test_today_value_snaps_when_unavailable(self) -> None:
        """value='today' on a weekend snaps forward to the next weekday."""

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return datetime(2024, 3, 9, 12, 0, 0)  # Saturday

        with patch(
            "streamlit.elements.widgets.time_widgets.datetime",
            FixedDateTime,
        ):
            result = st.date_input(
                "day",
                value="today",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 12, 31),
                disabled_dates=["saturday", "sunday"],
            )
        assert result == date(2024, 3, 11)  # Monday

    def test_today_literal_in_enabled_dates(self) -> None:
        """enabled_dates=['today'] materializes today's date in the proto."""
        today = datetime.now().date()
        result = st.date_input("day", value="today", enabled_dates=["today"])
        c = self.get_delta_from_queue().new_element.date_input
        assert result == today
        assert list(c.filter_dates) == [today.isoformat()]

    def test_today_in_filter_keeps_symbolic_id_token(self) -> None:
        """'today' is hashed as the literal token, not the resolved ISO date."""
        normalized = _normalize_date_filter(
            ["today", "monday"],
            "enabled_dates",
            DateInputProto.AvailabilityMode.ALLOW,
        )
        assert normalized.id_exact_entries == ("today",)
        assert normalized.id_weekdays == (1,)
        assert normalized.exact_dates == frozenset({datetime.now().date()})

    def test_scalar_filter_accepted(self) -> None:
        """A bare date or weekday string is accepted without wrapping in a list."""
        st.date_input("day", value=date(2026, 8, 25), enabled_dates=date(2026, 8, 25))
        c = self.get_delta_from_queue().new_element.date_input
        assert list(c.filter_dates) == ["2026-08-25"]

        st.date_input("day2", value=date(2026, 8, 25), disabled_dates="saturday")
        c2 = self.get_delta_from_queue().new_element.date_input
        assert list(c2.filter_weekdays) == [6]

    def test_date_subclass_accepted(self) -> None:
        """date subclasses (e.g. freezegun FakeDate) normalize to datetime.date."""

        class FakeDate(date):
            pass

        st.date_input(
            "day",
            value=date(2026, 8, 25),
            enabled_dates=[FakeDate(2026, 8, 25)],
        )
        c = self.get_delta_from_queue().new_element.date_input
        assert list(c.filter_dates) == ["2026-08-25"]

    def test_generator_rejected(self) -> None:
        """Generators are rejected so availability cannot be consumed once."""

        def gen():
            yield date(2026, 8, 25)

        with pytest.raises(
            StreamlitInvalidParameterTypeError, match="Generators are not accepted"
        ):
            st.date_input("day", enabled_dates=gen())

    def test_dataframe_rejected(self) -> None:
        """DataFrames are rejected; pass a Series or column instead."""

        df = pd.DataFrame({"d": [date(2026, 8, 25)]})
        with pytest.raises(
            StreamlitInvalidParameterTypeError, match="DataFrames are not accepted"
        ):
            st.date_input("day", enabled_dates=df)

    def test_invalid_filter_entry_rejected(self) -> None:
        """Non-date / unknown weekday entries raise a typed parameter error."""
        with pytest.raises(StreamlitInvalidParameterTypeError, match="Could not parse"):
            st.date_input("day", enabled_dates=[123])

        with pytest.raises(
            StreamlitInvalidParameterTypeError, match="Could not parse 'satruday'"
        ):
            st.date_input("day", disabled_dates=["satruday"])

    def test_nat_in_filter_rejected(self) -> None:
        """Missing pandas timestamps raise a Streamlit type error, not a native crash."""

        with pytest.raises(StreamlitInvalidParameterTypeError, match="Could not parse"):
            st.date_input(
                "day",
                value=date(2026, 8, 25),
                enabled_dates=pd.Series([pd.Timestamp("2026-08-25"), pd.NaT]),
            )

    def test_serde_refuses_an_unavailable_date(self) -> None:
        """Validate refuses an unavailable date, naming the parameter, not the date."""
        values = _DateInputValues(
            value=(date(2024, 3, 8),),
            is_range=False,
            min=date(2024, 1, 1),
            max=date(2024, 12, 31),
        )
        availability = _parse_date_availability(
            enabled_dates=None,
            disabled_dates=["saturday", "sunday"],
        )
        serde = DateInputSerde(values, availability=availability)
        assert serde.validate(["2024-03-09"]) == Violation(
            "unavailable", {"parameter": "disabled_dates"}
        )
        assert serde.validate(["2024-03-11"]) is None
        # The deserializer reads the date as sent; validate decides.
        assert serde.deserialize(["2024-03-09"]) == date(2024, 3, 9)

    def test_keyed_today_keeps_stored_bounds_with_empty_disabled_dates(
        self,
    ) -> None:
        """Empty disabled_dates keeps historical Session State bounds around the stored date."""

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return datetime(2024, 3, 9, 12, 0, 0)

        st.session_state.day = date(1970, 1, 2)
        with patch(
            "streamlit.elements.widgets.time_widgets.datetime",
            FixedDateTime,
        ):
            result = st.date_input("day", key="day", disabled_dates=[])
        c = self.get_delta_from_queue().new_element.date_input
        assert result == date(1970, 1, 2)
        assert c.min == "1960-01-02"
        assert c.max == "1980-01-02"

    def test_keyed_default_today_resets_unavailable_session_state(self) -> None:
        """Keyed value='today' resets an unavailable stored date instead of raising."""

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return datetime(2024, 3, 9, 12, 0, 0)  # Saturday

        st.session_state.day = date(2024, 3, 9)  # Saturday
        with patch(
            "streamlit.elements.widgets.time_widgets.datetime",
            FixedDateTime,
        ):
            result = st.date_input(
                "day",
                key="day",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 12, 31),
                disabled_dates=["saturday", "sunday"],
            )
        assert result == date(2024, 3, 11)
        assert st.session_state.day == date(2024, 3, 11)

    def test_keyed_range_resets_when_endpoint_becomes_unavailable(self) -> None:
        """Keyed range with an unavailable endpoint resets to the default range."""
        st.session_state.period = (date(2024, 3, 8), date(2024, 3, 9))  # Fri-Sat
        result = st.date_input(
            "period",
            key="period",
            value=(date(2024, 3, 8), date(2024, 3, 11)),
            disabled_dates=["saturday", "sunday"],
        )
        assert result == (date(2024, 3, 8), date(2024, 3, 11))
        assert st.session_state.period == (date(2024, 3, 8), date(2024, 3, 11))

    def test_keyed_range_keeps_selectable_list_session_state(self) -> None:
        """List-valued Session State ranges stay when endpoints remain selectable.

        Explicit bounds exercise the list-valued branch in ``_validate_date_value``.
        """
        st.session_state.period = [date(2024, 3, 12), date(2024, 3, 13)]
        result = st.date_input(
            "period",
            key="period",
            value=(date(2024, 3, 8), date(2024, 3, 11)),
            min_value=date(2024, 1, 1),
            max_value=date(2024, 12, 31),
            disabled_dates=["saturday", "sunday"],
        )
        assert result == [date(2024, 3, 12), date(2024, 3, 13)]
        assert st.session_state.period == [date(2024, 3, 12), date(2024, 3, 13)]

    def test_keyed_range_keeps_datetime_endpoints_on_exact_allowlist(self) -> None:
        """Datetime Session State endpoints still match exact enabled_dates."""
        st.session_state.period = (
            datetime(2024, 3, 8, 9, 30, 0),
            datetime(2024, 3, 11, 17, 0, 0),
        )
        result = st.date_input(
            "period",
            key="period",
            value=(date(2024, 3, 8), date(2024, 3, 11)),
            enabled_dates=[date(2024, 3, 8), date(2024, 3, 11)],
        )
        assert result == (
            datetime(2024, 3, 8, 9, 30, 0),
            datetime(2024, 3, 11, 17, 0, 0),
        )
        assert st.session_state.period == (
            datetime(2024, 3, 8, 9, 30, 0),
            datetime(2024, 3, 11, 17, 0, 0),
        )

    def test_keyed_range_resets_datetime_endpoint_on_exact_disabled_date(
        self,
    ) -> None:
        """A datetime endpoint on an exact disabled holiday resets the range."""
        st.session_state.period = (
            datetime(2024, 3, 8, 9, 30, 0),
            datetime(2024, 3, 11, 17, 0, 0),
        )
        result = st.date_input(
            "period",
            key="period",
            value=(date(2024, 3, 8), date(2024, 3, 12)),
            disabled_dates=[date(2024, 3, 11)],
        )
        assert result == (date(2024, 3, 8), date(2024, 3, 12))
        assert st.session_state.period == (date(2024, 3, 8), date(2024, 3, 12))

    def test_keyed_range_resets_non_date_string_endpoints(self) -> None:
        """ISO-string Session State endpoints reset instead of crashing.

        Explicit min/max matter: bounds validation runs before availability and
        must not compare strings to ``date`` bounds.
        """
        st.session_state.period = ("2024-03-08", "2024-03-11")
        result = st.date_input(
            "period",
            key="period",
            value=(date(2024, 3, 8), date(2024, 3, 11)),
            min_value=date(2024, 1, 1),
            max_value=date(2024, 12, 31),
            disabled_dates=["saturday", "sunday"],
        )
        assert result == (date(2024, 3, 8), date(2024, 3, 11))
        assert st.session_state.period == (date(2024, 3, 8), date(2024, 3, 11))

    def test_keyed_today_preserves_range_mode_on_unavailable_reset(self) -> None:
        """Unavailable stored range with value='today' stays in range mode."""

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return datetime(2024, 3, 9, 12, 0, 0)  # Saturday

        st.session_state.period = (date(2024, 3, 8), date(2024, 3, 9))
        with patch(
            "streamlit.elements.widgets.time_widgets.datetime",
            FixedDateTime,
        ):
            result = st.date_input(
                "period",
                key="period",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 12, 31),
                disabled_dates=["saturday", "sunday"],
            )
        assert result == (date(2024, 3, 11),)
        assert st.session_state.period == (date(2024, 3, 11),)
        c = self.get_delta_from_queue().new_element.date_input
        assert c.is_range is True

    def test_keyed_today_keeps_historical_range_with_enabled_dates(self) -> None:
        """Historical allowlisted ranges keep stored endpoints under value='today'."""

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return datetime(2024, 3, 9, 12, 0, 0)

        stored = (date(2000, 3, 8), date(2000, 3, 9))
        st.session_state.period = stored
        with patch(
            "streamlit.elements.widgets.time_widgets.datetime",
            FixedDateTime,
        ):
            result = st.date_input(
                "period",
                key="period",
                enabled_dates=[date(2000, 3, 8), date(2000, 3, 9)],
            )
        c = self.get_delta_from_queue().new_element.date_input
        assert result == stored
        assert st.session_state.period == stored
        assert c.is_range is True
        assert list(c.filter_dates) == ["2000-03-08", "2000-03-09"]
        assert c.min <= "2000-03-08"
        assert c.max >= "2000-03-09"

    def test_range_serde_refuses_an_unavailable_end_only(self) -> None:
        """Validate checks a range's ends, not the dates between them."""
        values = _DateInputValues(
            value=(date(2024, 3, 8), date(2024, 3, 11)),
            is_range=True,
            min=date(2024, 1, 1),
            max=date(2024, 12, 31),
        )
        availability = _parse_date_availability(
            enabled_dates=None,
            disabled_dates=["saturday", "sunday"],
        )
        serde = DateInputSerde(values, availability=availability)
        assert serde.validate(["2024-03-08", "2024-03-09"]) == Violation(
            "unavailable", {"parameter": "disabled_dates"}
        )
        # Only its start is set, and it is unavailable.
        assert serde.validate(["2024-03-09"]) == Violation(
            "unavailable", {"parameter": "disabled_dates"}
        )
        # Friday to Monday spans a weekend, but both ends are available.
        assert serde.validate(["2024-03-08", "2024-03-11"]) is None
        assert serde.validate(["2024-03-12", "2024-03-13"]) is None

    def test_today_empty_allowlist_resolves_to_empty_range_when_range_mode(
        self,
    ) -> None:
        """A keyed ``value="today"`` widget with an empty allowlist resets a stored range to ``()``."""

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return datetime(2024, 3, 9, 12, 0, 0)

        st.session_state.period = (date(2024, 3, 8), date(2024, 3, 11))
        with patch(
            "streamlit.elements.widgets.time_widgets.datetime",
            FixedDateTime,
        ):
            result = st.date_input(
                "period",
                key="period",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 12, 31),
                enabled_dates=[],
            )
        assert result == ()
        assert st.session_state.period == ()
        c = self.get_delta_from_queue().new_element.date_input
        assert c.is_range is True
        assert list(c.default) == []

    def test_query_param_unavailable_value_is_cleared(self) -> None:
        """Unavailable URL-bound values reset and drop the query param."""

        st.session_state["day"] = date(2024, 3, 9)  # Saturday
        with get_session_state().query_params() as qp:
            qp.set_initial_query_params("day=2024-03-09")
        result = st.date_input(
            "day",
            key="day",
            value=date(2024, 3, 8),
            disabled_dates=["saturday", "sunday"],
            bind="query-params",
        )
        assert result == date(2024, 3, 8)
        assert st.session_state.day == date(2024, 3, 8)
        assert "day" not in st.query_params

    @parameterized.expand(
        [
            (
                {
                    "enabled_dates": [
                        date(2026, 8, 25),
                        date(2020, 1, 1),
                        "monday",
                    ]
                },
                "enabled_dates",
                "disabled_dates",
                ["monday", "2026-08-25"],
            ),
            (
                {
                    "disabled_dates": [
                        date(2026, 8, 25),
                        date(2020, 1, 1),
                        "saturday",
                    ]
                },
                "disabled_dates",
                "enabled_dates",
                ["saturday", "2026-08-25"],
            ),
        ]
    )
    def test_agent_props_report_availability_without_out_of_window_dates(
        self,
        kwargs: dict[str, object],
        present: str,
        absent: str,
        expected: list[str],
    ) -> None:
        """Agent descriptions report availability and omit out-of-window dates."""

        agent_spec.register_agent_session(self.script_run_ctx.session_id)
        try:
            st.date_input(
                "day",
                value=date(2026, 8, 24),
                min_value=date(2026, 8, 1),
                max_value=date(2026, 8, 31),
                **kwargs,  # type: ignore[arg-type]
            )
            props = json.loads(self.get_message_from_queue().metadata.agent_props)
        finally:
            agent_spec.forget_agent_session(self.script_run_ctx.session_id)

        assert props["props"][present] == expected
        assert absent not in props["props"]


class DateInputKeyedTodayBoundsTest(DeltaGeneratorTestCase):
    """Keyed value='today' resets when changed bounds invalidate Session State."""

    def test_keyed_default_today_resets_when_below_new_min(self) -> None:
        """Keyed value='today' resets a stored date below a raised min_value."""

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return datetime(2024, 7, 15, 12, 0, 0)

        st.session_state.day = date(2024, 3, 1)
        with patch(
            "streamlit.elements.widgets.time_widgets.datetime",
            FixedDateTime,
        ):
            result = st.date_input(
                "day",
                key="day",
                min_value=date(2024, 6, 1),
                max_value=date(2024, 12, 31),
            )
        assert result == date(2024, 7, 15)
        assert st.session_state.day == date(2024, 7, 15)

    def test_keyed_default_today_resets_when_above_new_max(self) -> None:
        """Keyed value='today' resets a stored date above a lowered max_value."""

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return datetime(2024, 3, 15, 12, 0, 0)

        st.session_state.day = date(2024, 9, 1)
        with patch(
            "streamlit.elements.widgets.time_widgets.datetime",
            FixedDateTime,
        ):
            result = st.date_input(
                "day",
                key="day",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 6, 30),
            )
        assert result == date(2024, 3, 15)
        assert st.session_state.day == date(2024, 3, 15)

    def test_keyed_default_today_preserves_range_mode_when_bounds_change(
        self,
    ) -> None:
        """Out-of-bounds stored range with value='today' must not collapse to single-date."""

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return datetime(2024, 7, 15, 12, 0, 0)

        st.session_state.day = (date(2024, 3, 1), date(2024, 3, 15))
        with patch(
            "streamlit.elements.widgets.time_widgets.datetime",
            FixedDateTime,
        ):
            result = st.date_input(
                "day",
                key="day",
                min_value=date(2024, 6, 1),
                max_value=date(2024, 12, 31),
            )
        assert result == (date(2024, 7, 15),)
        assert st.session_state.day == (date(2024, 7, 15),)


def test_resolve_today_snaps_forward() -> None:
    """When today is blocked, resolve_today picks the next selectable date."""
    availability = _parse_date_availability(
        enabled_dates=None,
        disabled_dates=["saturday", "sunday"],
    )
    assert _resolve_today_to_selectable(
        date(2024, 3, 9),
        date(2024, 1, 1),
        date(2024, 12, 31),
        availability,
    ) == date(2024, 3, 11)


def test_resolve_today_snaps_forward_for_weekday_allowlist() -> None:
    """ALLOW with weekdays walks day-by-day instead of treating the list as empty."""
    availability = _parse_date_availability(
        enabled_dates=["monday"],
        disabled_dates=None,
    )
    assert _resolve_today_to_selectable(
        date(2024, 3, 9),  # Saturday
        date(2024, 1, 1),
        date(2024, 12, 31),
        availability,
    ) == date(2024, 3, 11)  # Monday


def test_resolve_today_returns_none_when_all_weekdays_blocked() -> None:
    """Blocking every weekday returns None without walking the full calendar."""
    availability = _parse_date_availability(
        enabled_dates=None,
        disabled_dates=[
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        ],
    )
    assert (
        _resolve_today_to_selectable(
            date(2024, 3, 9),
            date.min,
            date.max,
            availability,
        )
        is None
    )


def test_resolve_today_snaps_backward_when_forward_exhausted() -> None:
    """When nothing after today is selectable, resolve_today walks backward."""
    availability = _parse_date_availability(
        enabled_dates=None,
        disabled_dates=[date(2024, 3, 10)],
    )
    assert _resolve_today_to_selectable(
        date(2024, 3, 10),
        date(2024, 3, 1),
        date(2024, 3, 10),
        availability,
    ) == date(2024, 3, 9)


def test_resolve_today_returns_none_when_empty_window() -> None:
    """An empty allowlist yields None when no selectable date exists."""
    availability = _parse_date_availability(enabled_dates=[], disabled_dates=None)
    assert (
        _resolve_today_to_selectable(
            date(2024, 3, 9),
            date(2024, 3, 1),
            date(2024, 3, 31),
            availability,
        )
        is None
    )


def test_resolve_today_returns_none_at_date_max_without_overflow() -> None:
    """Searching past date.max must not raise OverflowError."""
    availability = _parse_date_availability(
        enabled_dates=None,
        disabled_dates=[date.max],
    )
    assert (
        _resolve_today_to_selectable(
            date.max,
            date.max,
            date.max,
            availability,
        )
        is None
    )


def test_resolve_today_returns_none_at_date_min_without_overflow() -> None:
    """Searching before date.min must not raise OverflowError."""
    availability = _parse_date_availability(
        enabled_dates=None,
        disabled_dates=[date.min],
    )
    assert (
        _resolve_today_to_selectable(
            date.min,
            date.min,
            date.min,
            availability,
        )
        is None
    )


def test_resolve_today_exact_allowlist_prefers_next_then_previous() -> None:
    """Exact-date-only ALLOW snaps next, then previous — not nearest by distance."""
    # Saturday: Friday is closer, but Monday is the next selectable date.
    availability = _parse_date_availability(
        enabled_dates=[date(2024, 3, 8), date(2024, 3, 11)],
        disabled_dates=None,
    )
    assert _resolve_today_to_selectable(
        date(2024, 3, 9),
        date(2024, 1, 1),
        date(2024, 12, 31),
        availability,
    ) == date(2024, 3, 11)

    # Only past dates remain: fall back to the latest previous allowlisted day.
    past_only = _parse_date_availability(
        enabled_dates=[date(2020, 1, 1), date(2020, 6, 15)],
        disabled_dates=None,
    )
    assert _resolve_today_to_selectable(
        date(2024, 3, 9),
        date(2010, 1, 1),
        date(2030, 12, 31),
        past_only,
    ) == date(2020, 6, 15)


def test_availability_resets_session_state_without_explicit_bounds() -> None:
    """Unavailable stored values reset even when min/max are omitted."""
    st.session_state.trading = date(2024, 3, 9)  # Saturday
    result = st.date_input(
        "day",
        key="trading",
        value=date(2024, 3, 8),
        disabled_dates=["saturday", "sunday"],
    )
    assert result == date(2024, 3, 8)


def test_availability_change_pushes_set_value_to_frontend() -> None:
    """Blocking a keyed browser value pushes set_value with the resolved default."""

    def script() -> None:
        from datetime import date

        import streamlit as st

        disabled = (
            ["saturday", "sunday"] if st.session_state.get("block_weekends") else None
        )
        value = st.date_input(
            "day",
            value=date(2024, 3, 8),
            key="day",
            disabled_dates=disabled,
        )
        st.text(f"Value: {value}")

    at = AppTest.from_function(script).run()
    at = at.date_input[0].set_value(date(2024, 3, 9)).run()
    assert at.date_input[0].value == date(2024, 3, 9)

    at.session_state["block_weekends"] = True
    at = at.run()
    assert at.date_input[0].proto.set_value is True
    assert list(at.date_input[0].proto.value) == ["2024-03-08"]
    # Session State and the script return value are already reset on this run.
    assert at.date_input[0].value == date(2024, 3, 8)
    assert at.text[0].value == "Value: 2024-03-08"

    at = at.run()
    assert at.date_input[0].proto.set_value is False


def test_range_availability_change_pushes_set_value_to_frontend() -> None:
    """Blocking a keyed range endpoint pushes set_value with the default range."""

    def script() -> None:
        from datetime import date

        import streamlit as st

        disabled = (
            ["saturday", "sunday"] if st.session_state.get("block_weekends") else None
        )
        value = st.date_input(
            "period",
            value=(date(2024, 3, 8), date(2024, 3, 11)),
            key="period",
            disabled_dates=disabled,
        )
        st.text(f"Value: {value}")

    at = AppTest.from_function(script).run()
    at = at.date_input[0].set_value((date(2024, 3, 8), date(2024, 3, 9))).run()
    assert at.date_input[0].value == (date(2024, 3, 8), date(2024, 3, 9))

    at.session_state["block_weekends"] = True
    at = at.run()
    assert at.date_input[0].proto.set_value is True
    assert list(at.date_input[0].proto.value) == ["2024-03-08", "2024-03-11"]
    assert at.date_input[0].value == (date(2024, 3, 8), date(2024, 3, 11))
    assert (
        at.text[0].value
        == "Value: (datetime.date(2024, 3, 8), datetime.date(2024, 3, 11))"
    )

    at = at.run()
    assert at.date_input[0].proto.set_value is False


def test_dynamic_min_value_pushes_set_value_to_frontend() -> None:
    """Raising min_value past a keyed browser date pushes set_value with the default."""

    def script() -> None:
        from datetime import date

        import streamlit as st

        raise_min = st.session_state.get("raise_min", False)
        value = st.date_input(
            "day",
            value=date(2024, 7, 15),
            min_value=date(2024, 6, 1) if raise_min else date(2024, 1, 1),
            max_value=date(2024, 12, 31),
            key="day",
        )
        st.text(f"Value: {value}")

    at = AppTest.from_function(script).run()
    at = at.date_input[0].set_value(date(2024, 3, 1)).run()
    assert at.date_input[0].value == date(2024, 3, 1)

    at.session_state["raise_min"] = True
    at = at.run()
    assert at.date_input[0].proto.set_value is True
    assert list(at.date_input[0].proto.value) == ["2024-07-15"]
    # Session State and the script return value are already reset on this run.
    assert at.date_input[0].value == date(2024, 7, 15)
    assert at.text[0].value == "Value: 2024-07-15"

    at = at.run()
    assert at.date_input[0].proto.set_value is False


@pytest.mark.parametrize(
    ("script_kwargs", "enabled", "disabled"),
    [
        (
            {
                "value": date(2026, 8, 25),
                "enabled_dates": [date(2026, 8, 25), "monday"],
            },
            ["monday", "2026-08-25"],
            None,
        ),
        (
            {
                "value": date(2026, 8, 26),
                "disabled_dates": [date(2026, 8, 25), "saturday"],
            },
            None,
            ["saturday", "2026-08-25"],
        ),
    ],
)
def test_apptest_exposes_availability(
    script_kwargs: dict[str, object],
    enabled: list[str] | None,
    disabled: list[str] | None,
) -> None:
    """AppTest surfaces enabled_dates / disabled_dates from the proto."""

    def script(**widget_kwargs: object) -> None:
        import streamlit as st

        st.date_input("day", **widget_kwargs)

    at = AppTest.from_function(script, kwargs=script_kwargs).run()
    assert at.date_input[0].enabled_dates == enabled
    assert at.date_input[0].disabled_dates == disabled


class DateInputQuickSelectOptionsTest(DeltaGeneratorTestCase):
    """Tests for the quick_select_options parameter."""

    def test_default_keeps_built_in_behavior(self) -> None:
        """None leaves the mode at DEFAULT and sends no presets."""
        st.date_input("day")
        c = self.get_delta_from_queue().new_element.date_input
        assert c.quick_select_mode == DateInputProto.QuickSelectMode.DEFAULT
        assert len(c.quick_select_options) == 0

    @parameterized.expand([("false", False), ("empty_mapping", {})])
    def test_false_and_empty_mapping_hide_quick_select(
        self, _name: str, options: Any
    ) -> None:
        """False and an empty mapping hide the row in single and range mode."""
        st.date_input("single", quick_select_options=options)
        single = self.get_delta_from_queue().new_element.date_input
        st.date_input("range", value=(), quick_select_options=options)
        range_ = self.get_delta_from_queue().new_element.date_input
        for c in (single, range_):
            assert c.quick_select_mode == DateInputProto.QuickSelectMode.HIDDEN
            assert len(c.quick_select_options) == 0

    def test_single_date_presets_proto(self) -> None:
        """Single-date presets keep mapping order and resolve every date form."""
        st.date_input(
            "day",
            value=date(2026, 8, 25),
            quick_select_options={
                "Zeta": date(2026, 8, 24),
                "Alpha": datetime(2026, 8, 26, 13, 30),
                "ISO": "2026-08-27",
                "Today": "today",
            },
        )
        c = self.get_delta_from_queue().new_element.date_input
        assert c.quick_select_mode == DateInputProto.QuickSelectMode.CUSTOM
        assert [(o.label, list(o.dates)) for o in c.quick_select_options] == [
            ("Zeta", ["2026-08-24"]),
            ("Alpha", ["2026-08-26"]),
            ("ISO", ["2026-08-27"]),
            ("Today", [datetime.now().date().isoformat()]),
        ]

    def test_range_presets_proto(self) -> None:
        """Range presets accept tuples and lists with two dates."""
        st.date_input(
            "period",
            value=(date(2026, 8, 24), date(2026, 8, 25)),
            quick_select_options={
                "Tuple": (date(2026, 8, 1), date(2026, 8, 7)),
                "List": ["2026-08-10", datetime(2026, 8, 12)],
            },
        )
        c = self.get_delta_from_queue().new_element.date_input
        assert c.is_range is True
        assert [(o.label, list(o.dates)) for o in c.quick_select_options] == [
            ("Tuple", ["2026-08-01", "2026-08-07"]),
            ("List", ["2026-08-10", "2026-08-12"]),
        ]

    def test_empty_range_value_implies_range_presets(self) -> None:
        """An empty list value is range mode, so presets need two dates."""
        st.date_input(
            "period",
            value=[],
            quick_select_options={"Week": ("2026-08-01", "2026-08-07")},
        )
        c = self.get_delta_from_queue().new_element.date_input
        assert c.is_range is True
        assert len(c.quick_select_options) == 1

    def test_value_none_implies_single_presets(self) -> None:
        """value=None is single-date mode."""
        st.date_input("day", value=None, quick_select_options={"A": "2026-08-01"})
        c = self.get_delta_from_queue().new_element.date_input
        assert c.is_range is False
        assert list(c.quick_select_options[0].dates) == ["2026-08-01"]

    @parameterized.expand(
        [
            ("true", True),
            ("list", ["2026-08-01"]),
            ("string", "today"),
        ]
    )
    def test_invalid_top_level_raises(self, _name: str, options: Any) -> None:
        """Anything other than None, False, or a mapping is rejected."""
        with pytest.raises(StreamlitInvalidParameterTypeError) as exc:
            st.date_input("day", quick_select_options=options)
        assert "quick_select_options" in str(exc.value)

    @parameterized.expand([("empty", ""), ("blank", "  "), ("non_string", 1)])
    def test_invalid_label_raises(self, _name: str, label: Any) -> None:
        """Labels must be non-empty strings."""
        with pytest.raises(StreamlitValueError) as exc:
            st.date_input("day", quick_select_options={label: "2026-08-01"})
        assert "quick_select_options" in str(exc.value)

    def test_single_mode_rejects_sequence_preset(self) -> None:
        """A single-date input needs one date per preset and names the label."""
        with pytest.raises(StreamlitValueError) as exc:
            st.date_input(
                "day",
                value=date(2026, 8, 1),
                quick_select_options={"Pair": ("2026-08-01", "2026-08-02")},
            )
        assert "'Pair'" in str(exc.value)

    @parameterized.expand(
        [
            ("scalar", "2026-08-01"),
            ("one_date", ("2026-08-01",)),
            ("three_dates", ("2026-08-01", "2026-08-02", "2026-08-03")),
        ]
    )
    def test_range_mode_requires_two_dates(self, _name: str, preset: Any) -> None:
        """A range input needs exactly two dates; a str is a scalar here."""
        with pytest.raises(StreamlitValueError) as exc:
            st.date_input(
                "period",
                value=(date(2026, 8, 1), date(2026, 8, 2)),
                quick_select_options={"Bad": preset},
            )
        assert "'Bad'" in str(exc.value)

    @parameterized.expand(
        [
            ("none", None),
            ("unparseable", "not a date"),
            ("int", 5),
        ]
    )
    def test_invalid_date_raises(self, _name: str, preset: Any) -> None:
        """None and unparseable dates raise, naming the parameter and label."""
        with pytest.raises(StreamlitInvalidParameterTypeError) as exc:
            st.date_input("day", quick_select_options={"Bad": preset})
        message = str(exc.value)
        assert "quick_select_options" in message
        assert "'Bad'" in message

    def test_range_mode_invalid_date_raises(self) -> None:
        """An unparseable endpoint in a range preset raises."""
        with pytest.raises(StreamlitInvalidParameterTypeError):
            st.date_input(
                "period",
                value=(),
                quick_select_options={"Bad": ("2026-08-01", "nope")},
            )

    def test_unselectable_presets_do_not_raise(self) -> None:
        """Bounds, availability, inverted ranges, and duplicates are not errors."""
        st.date_input(
            "period",
            value=(date(2026, 8, 24), date(2026, 8, 28)),
            min_value=date(2026, 8, 1),
            max_value=date(2026, 8, 31),
            disabled_dates=["saturday", "sunday"],
            quick_select_options={
                "Out of bounds": (date(2020, 1, 1), date(2020, 1, 7)),
                "Weekend": (date(2026, 8, 22), date(2026, 8, 23)),
                "Inverted": (date(2026, 8, 20), date(2026, 8, 10)),
                "Same": (date(2026, 8, 10), date(2026, 8, 12)),
                "Same again": (date(2026, 8, 10), date(2026, 8, 12)),
            },
        )
        c = self.get_delta_from_queue().new_element.date_input
        assert c.quick_select_mode == DateInputProto.QuickSelectMode.CUSTOM
        # Presets are sent exactly as given, never snapped or dropped.
        assert [o.label for o in c.quick_select_options] == [
            "Out of bounds",
            "Weekend",
            "Inverted",
            "Same",
            "Same again",
        ]
        assert list(c.quick_select_options[0].dates) == ["2020-01-01", "2020-01-07"]
        assert list(c.quick_select_options[2].dates) == ["2026-08-20", "2026-08-10"]

    def test_unkeyed_id_depends_on_presets(self) -> None:
        """Changing the presets changes the identity of an unkeyed widget."""
        st.date_input("day", quick_select_options={"A": "2026-08-01"})
        id_a = self.get_delta_from_queue().new_element.date_input.id
        st.date_input("day", quick_select_options={"A": "2026-08-02"})
        id_b = self.get_delta_from_queue().new_element.date_input.id
        st.date_input("day", quick_select_options={"B": "2026-08-01"})
        id_c = self.get_delta_from_queue().new_element.date_input.id
        st.date_input("day")
        id_default = self.get_delta_from_queue().new_element.date_input.id
        st.date_input("day", quick_select_options=False)
        id_hidden = self.get_delta_from_queue().new_element.date_input.id
        assert len({id_a, id_b, id_c, id_default, id_hidden}) == 5

    def test_false_and_empty_mapping_share_identity(self) -> None:
        """False and {} both hide the row, so they are the same widget."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.date_input("day", quick_select_options=False)
            id_false = self.get_delta_from_queue().new_element.date_input.id
            st.date_input("day", quick_select_options={})
            id_empty = self.get_delta_from_queue().new_element.date_input.id
        assert id_false == id_empty

    def test_today_preset_keeps_unkeyed_id_stable_across_days(self) -> None:
        """A "today" preset is hashed symbolically, so midnight does not remount."""

        def fixed_datetime(day: int) -> type[datetime]:
            class FixedDateTime(datetime):
                @classmethod
                def now(cls, tz: Any = None) -> datetime:
                    return datetime(2026, 8, day, 12, 0, 0)

            return FixedDateTime

        date_input_protos = []
        for day in (10, 11):
            with (
                patch(
                    "streamlit.elements.lib.utils._register_element_id",
                    return_value=MagicMock(),
                ),
                patch(
                    "streamlit.elements.widgets.time_widgets.datetime",
                    fixed_datetime(day),
                ),
            ):
                st.date_input("day", quick_select_options={"Today": "today"})
            date_input_protos.append(self.get_delta_from_queue().new_element.date_input)
        assert date_input_protos[0].id == date_input_protos[1].id
        # The payload still resolves "today" for the browser.
        assert list(date_input_protos[0].quick_select_options[0].dates) == [
            "2026-08-10"
        ]
        assert list(date_input_protos[1].quick_select_options[0].dates) == [
            "2026-08-11"
        ]

    def test_keyed_widget_keeps_id_when_presets_change(self) -> None:
        """A keyed widget keeps its identity when the presets change."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.date_input("day", key="k", quick_select_options={"A": "2026-08-01"})
            id1 = self.get_delta_from_queue().new_element.date_input.id
            st.date_input("day", key="k", quick_select_options=False)
            id2 = self.get_delta_from_queue().new_element.date_input.id
        assert id1 == id2

    def test_keyed_session_state_range_hides_single_presets(self) -> None:
        """A single-mode "today" default that Session State turned into a range
        hides the presets for that run instead of raising."""
        st.session_state.period = (date(2024, 3, 8), date(2024, 3, 9))
        st.date_input(
            "period",
            key="period",
            min_value=date(2024, 1, 1),
            max_value=date(2024, 12, 31),
            quick_select_options={"Mar 1": "2024-03-01"},
        )
        c = self.get_delta_from_queue().new_element.date_input
        assert c.is_range is True
        assert c.quick_select_mode == DateInputProto.QuickSelectMode.HIDDEN
        assert len(c.quick_select_options) == 0


@pytest.mark.parametrize(
    ("script_kwargs", "expected"),
    [
        ({}, None),
        ({"quick_select_options": False}, False),
        ({"quick_select_options": {}}, False),
        (
            {"quick_select_options": {"A": date(2026, 8, 1), "B": "2026-08-02"}},
            {"A": "2026-08-01", "B": "2026-08-02"},
        ),
        (
            {
                "value": (date(2026, 8, 3), date(2026, 8, 4)),
                "quick_select_options": {"Week": ("2026-08-01", date(2026, 8, 7))},
            },
            {"Week": ["2026-08-01", "2026-08-07"]},
        ),
    ],
)
def test_apptest_exposes_quick_select_options(
    script_kwargs: dict[str, object],
    expected: object,
) -> None:
    """AppTest surfaces quick_select_options as None, False, or a label dict."""

    def script(**widget_kwargs: object) -> None:
        import streamlit as st

        st.date_input("day", **widget_kwargs)

    at = AppTest.from_function(script, kwargs=script_kwargs).run()
    assert at.date_input[0].quick_select_options == expected
