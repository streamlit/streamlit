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

"""slider unit test."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.elements.lib.js_number import JSNumber
from streamlit.elements.widgets.slider import (
    _MAX_SAFE_DAY,
    _MIN_SAFE_DAY,
    SliderSerde,
    _date_to_datetime,
    _datetime_to_micros,
    _delta_to_micros,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidMinMaxError,
    StreamlitInvalidParameterTypeError,
    StreamlitInvalidWidthError,
    StreamlitJSNumberBoundsError,
    StreamlitValueAboveMaxError,
    StreamlitValueBelowMinError,
    StreamlitValueError,
)
from streamlit.proto.LabelVisibility_pb2 import LabelVisibility
from streamlit.proto.Slider_pb2 import Slider as SliderProto
from streamlit.proto.WidgetStates_pb2 import WidgetState
from streamlit.runtime.state.query_params import parse_url_param
from streamlit.runtime.state.widget_checks import Violation
from streamlit.runtime.state.widgets import register_widget_from_metadata
from streamlit.testing.v1.app_test import AppTest
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.elements.layout_test_utils import WidthConfigFields


class SliderTest(DeltaGeneratorTestCase):
    """Test ability to marshall slider protos."""

    def test_just_label(self):
        """Test that it can be called with no value."""
        st.slider("the label")

        c = self.get_delta_from_queue().new_element.slider
        assert c.label == "the label"
        assert (
            c.label_visibility.value == LabelVisibility.LabelVisibilityOptions.VISIBLE
        )
        assert c.default == [0]
        assert not c.disabled

    def test_just_disabled(self):
        """Test that it can be called with disabled param."""
        st.slider("the label", disabled=True)

        c = self.get_delta_from_queue().new_element.slider
        assert c.disabled

    PST = timezone(timedelta(hours=-8), "PST")
    AWARE_DT = datetime(2020, 1, 1, tzinfo=PST)
    AWARE_DT_END = datetime(2020, 1, 5, tzinfo=PST)
    AWARE_TIME = time(12, 00, tzinfo=PST)
    AWARE_TIME_END = time(21, 00, tzinfo=PST)
    # datetimes are serialized in proto as micros since epoch
    AWARE_DT_MICROS = 1577836800000000
    AWARE_DT_END_MICROS = 1578182400000000
    AWARE_TIME_MICROS = 946728000000000
    AWARE_TIME_END_MICROS = 946760400000000

    @parameterized.expand(
        [
            (1, [1], 1),  # int
            ((0, 1), [0, 1], (0, 1)),  # int tuple
            ([0, 1], [0, 1], (0, 1)),  # int list
            (0.5, [0.5], 0.5),  # float
            ((0.2, 0.5), [0.2, 0.5], (0.2, 0.5)),  # float tuple
            ([0.2, 0.5], [0.2, 0.5], (0.2, 0.5)),  # float list
            (np.int64(1), [1], 1),  # numpy int
            (np.int32(1), [1], 1),  # numpy int
            (np.single(0.5), [0.5], 0.5),  # numpy float
            (np.double(0.5), [0.5], 0.5),  # numpy float
            (AWARE_DT, [AWARE_DT_MICROS], AWARE_DT),  # datetime
            (
                (AWARE_DT, AWARE_DT_END),  # datetime tuple
                [AWARE_DT_MICROS, AWARE_DT_END_MICROS],
                (AWARE_DT, AWARE_DT_END),
            ),
            (
                [AWARE_DT, AWARE_DT_END],  # datetime list
                [AWARE_DT_MICROS, AWARE_DT_END_MICROS],
                (AWARE_DT, AWARE_DT_END),
            ),
            (AWARE_TIME, [AWARE_TIME_MICROS], AWARE_TIME),  # datetime
            (
                (AWARE_TIME, AWARE_TIME_END),  # datetime tuple
                [AWARE_TIME_MICROS, AWARE_TIME_END_MICROS],
                (AWARE_TIME, AWARE_TIME_END),
            ),
            (
                [AWARE_TIME, AWARE_TIME_END],  # datetime list
                [AWARE_TIME_MICROS, AWARE_TIME_END_MICROS],
                (AWARE_TIME, AWARE_TIME_END),
            ),
        ]
    )
    def test_value_types(self, value, proto_value, return_value):
        """Test that it supports different types of values."""
        ret = st.slider("the label", value=value)

        assert ret == return_value

        c = self.get_delta_from_queue().new_element.slider
        assert c.label == "the label"
        assert c.default == proto_value

    @parameterized.expand(
        [
            "5",  # str
            5j,  # complex
            b"5",  # bytes
        ]
    )
    def test_invalid_types(self, value):
        """Test that it rejects invalid types, specifically things that are *almost* numbers"""
        with pytest.raises(StreamlitInvalidParameterTypeError):
            st.slider("the label", value=value)

    @parameterized.expand(
        [
            (1, 2, 1, 1),
            (np.int64(1), 2, 1, 1),
            (1, np.int64(2), 1, 1),
            (1, 2, np.int64(1), 1),
            (np.single(0.5), 1.5, 0.5, 0.5),
        ]
    )
    def test_matching_types(self, min_value, max_value, value, return_value):
        """Test that NumPy types are seen as compatible with numerical Python types"""
        ret = st.slider(
            "the label", min_value=min_value, max_value=max_value, value=value
        )
        assert ret == return_value

    NAIVE_DT = datetime(2020, 2, 1)
    NAIVE_DT_END = datetime(2020, 2, 4)
    NAIVE_TIME = time(6, 20, 34)
    NAIVE_TIME_END = time(20, 6, 43)
    DATE_START = date(2020, 4, 5)
    DATE_END = date(2020, 6, 6)

    @parameterized.expand(
        [
            (NAIVE_DT, NAIVE_DT),  # naive datetime
            ((NAIVE_DT, NAIVE_DT_END), (NAIVE_DT, NAIVE_DT_END)),
            ([NAIVE_DT, NAIVE_DT_END], (NAIVE_DT, NAIVE_DT_END)),
            (NAIVE_TIME, NAIVE_TIME),  # naive time
            ((NAIVE_TIME, NAIVE_TIME_END), (NAIVE_TIME, NAIVE_TIME_END)),
            ([NAIVE_TIME, NAIVE_TIME_END], (NAIVE_TIME, NAIVE_TIME_END)),
            (DATE_START, DATE_START),  # date (always naive)
            ((DATE_START, DATE_END), (DATE_START, DATE_END)),
            ([DATE_START, DATE_END], (DATE_START, DATE_END)),
        ]
    )
    def test_naive_timelikes(self, value, return_value):
        """Ignore proto values (they change based on testing machine's timezone)"""
        ret = st.slider("the label", value=value)
        c = self.get_delta_from_queue().new_element.slider

        assert ret == return_value
        assert c.label == "the label"

    def test_range_session_state(self):
        """Test a range set by session state."""
        state = st.session_state
        state["slider"] = [10, 20]

        slider = st.slider(
            "select a range",
            min_value=0,
            max_value=100,
            key="slider",
        )

        assert slider == [10, 20]

    def test_value_greater_than_min(self):
        ret = st.slider("Slider label", 10, 100, 0)
        c = self.get_delta_from_queue().new_element.slider

        assert ret == 0
        assert c.min == 0

    def test_value_smaller_than_max(self):
        ret = st.slider("Slider label", 10, 100, 101)
        c = self.get_delta_from_queue().new_element.slider

        assert ret == 101
        assert c.max == 101

    def test_max_min(self):
        ret = st.slider("Slider label", 101, 100, 101)
        c = self.get_delta_from_queue().new_element.slider

        assert ret == 101
        assert c.min == 100
        assert c.max == 101

    def test_min_equals_max(self):
        with pytest.raises(StreamlitInvalidMinMaxError, match="must not be equal"):
            st.slider("oh no", min_value=10, max_value=10)
        with pytest.raises(StreamlitInvalidMinMaxError, match="must not be equal"):
            date = datetime(2024, 4, 3)
            st.slider("datetime", min_value=date, max_value=date)

    @parameterized.expand(
        [
            ("omitted", None, 10, 1, 10),
            ("at_swapped_min", 1, 1, 1, 10),
            ("inside", 5, 5, 1, 10),
            ("at_swapped_max", 10, 10, 1, 10),
            ("below_swapped_min", 0, 0, 0, 10),
            ("above_swapped_max", 20, 20, 1, 20),
        ]
    )
    def test_reversed_int_bounds(
        self,
        _name: str,
        value: int | None,
        expected_return: int,
        expected_min: int,
        expected_max: int,
    ) -> None:
        """Reversed int min/max are swapped; out-of-range values widen the proto range."""
        if value is None:
            ret = st.slider("the label", 10, 1)
        else:
            ret = st.slider("the label", min_value=10, max_value=1, value=value)

        assert ret == expected_return

        c = self.get_delta_from_queue().new_element.slider
        assert c.min == expected_min
        assert c.max == expected_max
        assert c.default == [expected_return]

    def test_reversed_float_bounds(self) -> None:
        """Reversed float min/max are swapped so the proto range is [1.0, 10.0]."""
        ret = st.slider("the label", min_value=10.0, max_value=1.0, value=1.0)

        assert ret == 1.0

        c = self.get_delta_from_queue().new_element.slider
        assert c.min == 1.0
        assert c.max == 10.0

    def test_reversed_range_bounds(self) -> None:
        """Reversed outer bounds are swapped so a range value keeps max at 10."""
        ret = st.slider("the label", min_value=10, max_value=1, value=(5, 8))

        assert ret == (5, 8)

        c = self.get_delta_from_queue().new_element.slider
        assert c.min == 1
        assert c.max == 10
        assert list(c.default) == [5, 8]

    @parameterized.expand(
        [
            (
                "date",
                date(2024, 1, 10),
                date(2024, 1, 1),
                date(2024, 1, 5),
                date(2024, 1, 1),
                date(2024, 1, 10),
            ),
            (
                "datetime",
                datetime(2024, 1, 10),
                datetime(2024, 1, 1),
                datetime(2024, 1, 5),
                datetime(2024, 1, 1),
                datetime(2024, 1, 10),
            ),
        ]
    )
    def test_reversed_timelike_bounds(
        self,
        _name: str,
        min_value: date | datetime,
        max_value: date | datetime,
        value: date | datetime,
        expected_min: date | datetime,
        expected_max: date | datetime,
    ) -> None:
        """Reversed date and datetime bounds are swapped; the value is unchanged."""
        ret = st.slider(
            "the label",
            min_value=min_value,
            max_value=max_value,
            value=value,
        )

        def to_micros(v: date | datetime) -> int:
            # Check datetime first; date is a parent type, and
            # _date_to_datetime would drop the time.
            return _datetime_to_micros(
                v if isinstance(v, datetime) else _date_to_datetime(v)
            )

        c = self.get_delta_from_queue().new_element.slider
        assert ret == value
        assert c.min == to_micros(expected_min)
        assert c.max == to_micros(expected_max)
        assert c.step == _delta_to_micros(timedelta(days=1))

    def test_value_out_of_bounds(self):
        # Max int
        with pytest.raises(StreamlitJSNumberBoundsError) as exc:
            max_value = JSNumber.MAX_SAFE_INTEGER + 1
            st.slider("Label", max_value=max_value)
        assert f"`max_value` ({max_value}) must be <= (1 << 53) - 1" == str(exc.value)

        # Min int
        with pytest.raises(StreamlitJSNumberBoundsError) as exc:
            min_value = JSNumber.MIN_SAFE_INTEGER - 1
            st.slider("Label", min_value=min_value)
        assert f"`min_value` ({min_value}) must be >= -((1 << 53) - 1)" == str(
            exc.value
        )

        # Max float
        with pytest.raises(StreamlitJSNumberBoundsError) as exc:
            max_value = 2e308
            st.slider("Label", value=0.5, max_value=max_value)
        assert f"`max_value` ({max_value}) must be <= 1.797e+308" == str(exc.value)

        # Min float
        with pytest.raises(StreamlitJSNumberBoundsError) as exc:
            min_value = -2e308
            st.slider("Label", value=0.5, min_value=min_value)
        assert f"`min_value` ({min_value}) must be >= -1.797e+308" == str(exc.value)

    @parameterized.expand(
        [
            ("historical", date(1600, 1, 1), date(1700, 1, 1)),
            ("far_future", date(2300, 1, 1), date(2400, 1, 1)),
            ("date_min", date(1, 1, 1), date(2, 1, 1)),
            ("date_max", date(9998, 1, 1), date(9999, 12, 31)),
            (
                "datetime_far_future",
                datetime(2300, 1, 1),
                datetime(2400, 1, 1),
            ),
        ]
    )
    def test_timelike_value_out_of_js_bounds(self, _name, min_value, max_value):
        """Timelike bounds beyond JS safe-integer microseconds are rejected.

        Dates are serialized as microseconds since the epoch, which the frontend holds
        in a JavaScript number. Past MAX_SAFE_INTEGER the value cannot round-trip, so
        it has to fail rather than silently shift to a different instant.
        """
        with pytest.raises(StreamlitJSNumberBoundsError) as exc:
            st.slider(
                "Label", min_value=min_value, max_value=max_value, value=min_value
            )
        assert "too far from 1970" in str(exc.value)
        # The message has to name a usable range, not just reject the input.
        assert f"{_MIN_SAFE_DAY:%Y-%m-%d}" in str(exc.value)
        assert f"{_MAX_SAFE_DAY:%Y-%m-%d}" in str(exc.value)

    @parameterized.expand(
        [
            ("as_date", lambda d: d),
            ("as_datetime_midnight", lambda d: datetime.combine(d, time())),
            ("as_datetime_end_of_day", lambda d: datetime.combine(d, time(23, 59))),
        ]
    )
    def test_advertised_range_is_actually_accepted(self, _name, to_value):
        """The bounds named in the error message must themselves be accepted.

        The representable limit lands mid-day, so naming the limit's calendar days
        would recommend values that are then rejected -- following the error message
        would produce another error. Both ends are checked at the end of the day too,
        since a datetime may carry any time.
        """
        min_value = to_value(_MIN_SAFE_DAY)
        max_value = to_value(_MAX_SAFE_DAY)

        st.slider("Label", min_value=min_value, max_value=max_value, value=min_value)

        proto = self.get_delta_from_queue().new_element.slider
        assert abs(proto.min) <= JSNumber.MAX_SAFE_INTEGER
        assert abs(proto.max) <= JSNumber.MAX_SAFE_INTEGER

    @parameterized.expand(
        [
            ("min_as_date", lambda: _MIN_SAFE_DAY),
            ("max_as_date", lambda: _MAX_SAFE_DAY),
            ("min_as_datetime", lambda: datetime.combine(_MIN_SAFE_DAY, time(12))),
            ("max_as_datetime", lambda: datetime.combine(_MAX_SAFE_DAY, time(12))),
        ]
    )
    def test_advertised_bound_works_without_explicit_bounds(self, _name, make_value):
        """A bare ``value=`` at either advertised bound is accepted.

        ``min_value``/``max_value`` default to ``value`` +/- 14 days, which at the edge
        of the representable range lands outside it. Without clamping, following the
        error message's own advice raised a second error naming a bound the caller
        never passed.
        """
        st.slider("Label", value=make_value())

        proto = self.get_delta_from_queue().new_element.slider
        assert abs(proto.min) <= JSNumber.MAX_SAFE_INTEGER
        assert abs(proto.max) <= JSNumber.MAX_SAFE_INTEGER

    @parameterized.expand([("lower", _MIN_SAFE_DAY), ("upper", _MAX_SAFE_DAY)])
    def test_advertised_bound_works_for_aware_datetimes(self, _name, day):
        """The clamped default window keeps the ``tzinfo`` of an aware ``value``.

        ``_window_around`` rebuilds the limits it clamps to, so an aware ``anchor``
        would raise on the comparison if they came back naive.
        """
        value = datetime.combine(day, time(12), tzinfo=self.PST)

        st.slider("Label", value=value)

        proto = self.get_delta_from_queue().new_element.slider
        assert abs(proto.min) <= JSNumber.MAX_SAFE_INTEGER
        assert abs(proto.max) <= JSNumber.MAX_SAFE_INTEGER

    @parameterized.expand(
        [
            # A zone whose offset varies by date, and the two extreme fixed offsets.
            ("dst_zone", ZoneInfo("America/Los_Angeles")),
            ("plus_14", ZoneInfo("Pacific/Kiritimati")),
            ("minus_12", ZoneInfo("Etc/GMT+12")),
        ]
    )
    def test_advertised_bounds_survive_offset_extremes(self, _name, tz):
        """Zone offset never pushes an advertised bound out of range.

        The clamp compares wall-clock datetimes while ``_datetime_to_micros`` reads
        wall-clock fields as UTC, so for a zone whose offset varies by date the two can
        disagree -- by at most that offset. The whole-day slack in ``_MIN_SAFE_DAY`` /
        ``_MAX_SAFE_DAY`` has to be wider than any real offset for that to stay safe.
        """
        for day in (_MIN_SAFE_DAY, _MAX_SAFE_DAY):
            for tod in (time.min, time(23, 59)):
                st.slider("Label", value=datetime.combine(day, tod, tzinfo=tz))

                proto = self.get_delta_from_queue().new_element.slider
                assert abs(proto.min) <= JSNumber.MAX_SAFE_INTEGER
                assert abs(proto.max) <= JSNumber.MAX_SAFE_INTEGER

    def test_advertised_range_is_the_widest_whole_day_span(self):
        """One day beyond either advertised bound is rejected by the range check.

        Guards the advertised range from drifting inward and needlessly narrowing what
        callers are told they can use.

        Each end needs the opposite time of day: the limit falls at 00:12 on the first
        day and 23:47 on the last, so it is midnight that overflows below and
        end-of-day that overflows above. The pairing bound stays in range so the
        earlier ``min_value < max_value`` check cannot mask the result, and the message
        is asserted so a rejection for some other reason does not count.
        """
        just_below = datetime.combine(_MIN_SAFE_DAY - timedelta(days=1), time())
        just_above = datetime.combine(_MAX_SAFE_DAY + timedelta(days=1), time(23, 59))
        in_range = datetime.combine(_MIN_SAFE_DAY, time(12))

        with pytest.raises(StreamlitJSNumberBoundsError) as exc:
            st.slider("Label", min_value=just_below, max_value=in_range, value=in_range)
        assert "`min_value` is too far from 1970" in str(exc.value)

        with pytest.raises(StreamlitJSNumberBoundsError) as exc:
            st.slider("Label", min_value=in_range, max_value=just_above, value=in_range)
        assert "`max_value` is too far from 1970" in str(exc.value)

    @parameterized.expand(
        [
            ("epoch_adjacent", date(1970, 1, 1), date(1971, 1, 1)),
            ("historical_but_safe", date(1700, 1, 1), date(1800, 1, 1)),
            ("just_inside_lower", date(1685, 1, 1), date(1686, 1, 1)),
            ("just_inside_upper", date(2254, 1, 1), date(2255, 1, 1)),
        ]
    )
    def test_timelike_value_within_js_bounds_is_accepted(
        self, _name, min_value, max_value
    ):
        """Dates inside the representable range are unaffected by the bounds check."""
        st.slider("Label", min_value=min_value, max_value=max_value, value=min_value)

        proto = self.get_delta_from_queue().new_element.slider
        assert abs(proto.min) <= JSNumber.MAX_SAFE_INTEGER
        assert abs(proto.max) <= JSNumber.MAX_SAFE_INTEGER

    @parameterized.expand(
        [
            ("date_min", date(1, 1, 1)),
            ("date_max", date(9999, 12, 31)),
            ("datetime_min", datetime(1, 1, 1)),
            ("datetime_max", datetime(9999, 12, 31, 23, 59)),
        ]
    )
    def test_timelike_value_near_type_limits_reports_the_range(self, _name, value):
        """A bare ``value`` near ``date``/``datetime``'s limits reports the range.

        The default ``min_value``/``max_value`` are ``value`` +/- 14 days, and next to
        the type's own limits that arithmetic overflowed before validation could run,
        surfacing as a bare ``OverflowError``. It should report the representable range
        instead.
        """
        with pytest.raises(StreamlitJSNumberBoundsError) as exc:
            st.slider("Label", value=value)
        assert "too far from 1970" in str(exc.value)

    def test_step_zero(self):
        with pytest.raises(StreamlitValueError) as exc:
            st.slider("Label", min_value=0, max_value=10, step=0)
        assert "Zero is not allowed" in str(exc.value)
        with pytest.raises(StreamlitValueError) as exc:
            st.slider(
                "Label",
                min_value=datetime(2020, 1, 1),
                max_value=datetime(2020, 1, 2),
                step=timedelta(0),
            )
        assert "Zero is not allowed" in str(exc.value)

    def test_outside_form(self):
        """Test that form id is marshalled correctly outside of a form."""

        st.slider("foo")

        proto = self.get_delta_from_queue().new_element.slider
        assert proto.form_id == ""

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_inside_form(self):
        """Test that form id is marshalled correctly inside of a form."""

        with st.form("form"):
            st.slider("foo")

        # 2 elements will be created: form block, widget
        assert len(self.get_all_deltas_from_queue()) == 2

        form_proto = self.get_delta_from_queue(0).add_block
        slider_proto = self.get_delta_from_queue(1).new_element.slider
        assert slider_proto.form_id == form_proto.form.form_id

    def test_inside_column(self):
        """Test that it works correctly inside of a column."""
        col1, _col2 = st.columns(2)

        with col1:
            st.slider("foo")

        all_deltas = self.get_all_deltas_from_queue()

        # 4 elements will be created: 1 horizontal block, 2 columns, 1 widget
        assert len(all_deltas) == 4
        slider_proto = self.get_delta_from_queue().new_element.slider

        assert slider_proto.label == "foo"

    @parameterized.expand(
        [
            ("visible", LabelVisibility.LabelVisibilityOptions.VISIBLE),
            ("hidden", LabelVisibility.LabelVisibilityOptions.HIDDEN),
            ("collapsed", LabelVisibility.LabelVisibilityOptions.COLLAPSED),
        ]
    )
    def test_label_visibility(self, label_visibility_value, proto_value):
        """Test that it can be called with label_visibility param."""
        st.slider("the label", label_visibility=label_visibility_value)

        c = self.get_delta_from_queue().new_element.slider
        assert c.label_visibility.value == proto_value

    def test_label_visibility_wrong_value(self):
        with pytest.raises(StreamlitValueError) as e:
            st.slider("the label", label_visibility="wrong_value")
        assert (
            str(e.value)
            == "Invalid `label_visibility` value. Supported values: 'visible', 'hidden', 'collapsed'."
        )

    def test_format_none(self):
        """Test that slider works with default format=None."""
        st.slider("the label", value=5)

        c = self.get_delta_from_queue().new_element.slider
        assert c.label == "the label"
        assert c.format == "%d"  # Default format for integers

    @parameterized.expand(
        [
            # Predefined numeric formats
            ("plain", "plain"),
            ("localized", "localized"),
            ("percent", "percent"),
            ("dollar", "dollar"),
            ("euro", "euro"),
            ("yen", "yen"),
            ("accounting", "accounting"),
            ("compact", "compact"),
            ("scientific", "scientific"),
            ("engineering", "engineering"),
            ("bytes", "bytes"),
            # Printf-style format strings
            ("%d", "%d"),
            ("%.2f", "%.2f"),
            ("$%d", "$%d"),
        ]
    )
    def test_format_numeric_values(self, format_value: str, expected_proto_value: str):
        """Test that slider can be called with valid numeric format values."""
        st.slider(
            "the label", min_value=0.0, max_value=100.0, value=50.0, format=format_value
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.label == "the label"
        assert c.format == expected_proto_value

    @parameterized.expand(
        [
            # Predefined datetime formats
            ("localized", "localized"),
            ("distance", "distance"),
            ("calendar", "calendar"),
            ("iso8601", "iso8601"),
            # MomentJS format strings
            ("YYYY-MM-DD", "YYYY-MM-DD"),
            ("ddd ha", "ddd ha"),
        ]
    )
    def test_format_datetime_values(self, format_value: str, expected_proto_value: str):
        """Test that slider can be called with valid datetime format values."""
        st.slider(
            "the label",
            min_value=datetime(2020, 1, 1),
            max_value=datetime(2020, 12, 31),
            value=datetime(2020, 6, 15),
            format=format_value,
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.label == "the label"
        assert c.format == expected_proto_value

    def test_shows_cached_widget_replay_warning(self):
        """Test that a warning is shown when this widget is used inside a cached function."""
        st.cache_data(lambda: st.slider("the label"))()

        # The widget itself is still created, so we need to go back one element more:
        el = self.get_delta_from_queue(-3).new_element.exception
        assert el.type == "CachedWidgetWarning"
        assert el.is_warning

    def test_should_raise_exception_when_session_state_value_out_of_range(self):
        """Test out of range using st.session_state to set slider values beyond min/max."""
        # Test for integer values
        with pytest.raises(StreamlitValueAboveMaxError) as e:
            st.session_state.slider = 10
            st.slider("slider", min_value=1, max_value=5, key="slider")
        assert str(e.value) == "The `value` 10 is greater than the `max_value` 5."
        with pytest.raises(StreamlitValueBelowMinError) as e:
            st.session_state.slider_1 = 10
            st.slider("slider_1", min_value=15, max_value=20, key="slider_1")
        assert str(e.value) == "The `value` 10 is less than the `min_value` 15."

        # Test for dates
        with pytest.raises(StreamlitValueAboveMaxError) as e:
            st.session_state.slider_2 = date(2025, 1, 1)
            st.slider(
                "slider_2",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 12, 31),
                key="slider_2",
            )
        assert (
            str(e.value)
            == "The `value` 2025-01-01 is greater than the `max_value` 2024-12-31."
        )

        with pytest.raises(StreamlitValueBelowMinError) as e:
            st.session_state.slider_3 = date(2023, 1, 1)
            st.slider(
                "slider_3",
                min_value=date(2024, 1, 1),
                max_value=date(2024, 12, 31),
                key="slider_3",
            )
        assert (
            str(e.value)
            == "The `value` 2023-01-01 is less than the `min_value` 2024-01-01."
        )


class SliderWidthTest(DeltaGeneratorTestCase):
    def test_slider_with_width_pixels(self):
        """Test that slider can be displayed with a specific width in pixels."""
        st.slider("Label", min_value=0, max_value=10, width=500)
        element = self.get_delta_from_queue().new_element
        assert (
            element.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert element.width_config.pixel_width == 500

    def test_slider_with_width_stretch(self):
        """Test that slider can be displayed with a width of 'stretch'."""
        st.slider("Label", min_value=0, max_value=10, width="stretch")
        element = self.get_delta_from_queue().new_element
        assert (
            element.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert element.width_config.use_stretch is True

    def test_slider_with_default_width(self):
        """Test that the default width is used when not specified."""
        st.slider("Label", min_value=0, max_value=10)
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
            st.slider("the label", width=invalid_width)


def test_id_stability():
    def script():
        import streamlit as st

        st.slider("slider", key="slider")

    at = AppTest.from_function(script).run()
    s1 = at.slider[0]
    at = s1.set_value(5).run()
    s2 = at.slider[0]

    assert s1.id == s2.id


def test_slider_on_change_callback_is_invoked() -> None:
    """Test that a callable on_change runs when the slider value changes."""

    def script() -> None:
        import streamlit as st

        def on_change() -> None:
            st.session_state["called"] = True

        st.slider("slider", value=0, key="slider", on_change=on_change)

    at = AppTest.from_function(script).run()
    assert "called" not in at.session_state
    at = at.slider[0].set_value(5).run()
    assert at.session_state["called"] is True


class SliderStableIdTest(DeltaGeneratorTestCase):
    def test_stable_id_with_key(self):
        """Test that the widget ID is stable when a stable key is provided, unless whitelisted kwargs change."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            st.slider(
                label="Label 1",
                key="slider_key",
                value=5,
                format="%0.2f",
                help="help 1",
                width="stretch",
                on_change=lambda: None,
                args=("arg1", "arg2"),
                kwargs={"kwarg1": "kwarg1"},
                label_visibility="visible",
                disabled=False,
                # Whitelisted kwargs
                min_value=0,
                max_value=10,
                step=1,
            )
            c1 = self.get_delta_from_queue().new_element.slider
            id1 = c1.id

            st.slider(
                label="Label 2",
                key="slider_key",
                value=7,
                format="%d",
                help="help 2",
                width=300,
                on_change=lambda: None,
                args=("arg_1", "arg_2"),
                kwargs={"kwarg_1": "kwarg_1"},
                label_visibility="hidden",
                disabled=True,
                # Whitelisted kwargs
                min_value=0,
                max_value=10,
                step=1,
            )
            c2 = self.get_delta_from_queue().new_element.slider
            id2 = c2.id
            assert id1 == id2

    @parameterized.expand(
        [
            ("min_value", 0, 1),
            ("max_value", 10, 20),
            ("step", 1, 2),
        ]
    )
    def test_whitelisted_stable_key_kwargs(
        self, kwarg_name: str, value1: object, value2: object
    ):
        """Changing whitelisted kwargs should change the ID even when a key is provided."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            base_kwargs = {
                "label": "Label",
                "key": "slider_key2",
                "min_value": 0,
                "max_value": 10,
                "value": 5,
                "step": 1,
            }
            base_kwargs[kwarg_name] = value1
            st.slider(**base_kwargs)
            c1 = self.get_delta_from_queue().new_element.slider
            id1 = c1.id

            base_kwargs[kwarg_name] = value2
            st.slider(**base_kwargs)
            c2 = self.get_delta_from_queue().new_element.slider
            id2 = c2.id
            assert id1 != id2


class SliderBindQueryParamsTest(DeltaGeneratorTestCase):
    """Tests for slider bind='query-params' functionality."""

    def test_bind_query_params_sets_query_param_key(self):
        """Test that bind='query-params' with a key sets query_param_key in proto."""
        st.slider("the label", key="my_key", bind="query-params")

        c = self.get_delta_from_queue().new_element.slider
        assert c.query_param_key == "my_key"

    def test_bind_query_params_without_key_raises_exception(self):
        """Test that bind='query-params' without a key raises an exception."""
        with pytest.raises(StreamlitAPIException, match=r"must have a unique 'key'"):
            st.slider("the label", bind="query-params")

    def test_no_bind_does_not_set_query_param_key(self):
        """Test that without bind parameter, query_param_key is not set."""
        st.slider("the label", key="my_key")

        c = self.get_delta_from_queue().new_element.slider
        assert c.query_param_key == ""

    def test_invalid_bind_value_raises_exception(self):
        """Test that an invalid bind value raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError, match=r"Invalid `bind` value"):
            st.slider("the label", key="my_key", bind="invalid-value")

    def test_persist_state_passed_to_metadata(self) -> None:
        """Test that persist_state is threaded onto the widget's WidgetMetadata."""
        with patch(
            "streamlit.runtime.state.widgets.register_widget_from_metadata",
            wraps=register_widget_from_metadata,
        ) as patched:
            st.slider("the label", key="my_key", persist_state="session")

        metadata = patched.call_args[0][0]
        assert metadata.persist_state == "session"

    def test_persist_state_without_key_raises(self) -> None:
        """Test that persist_state without a key raises an exception."""
        with pytest.raises(StreamlitAPIException, match=r"must have a unique 'key'"):
            st.slider("the label", persist_state="session")

    def test_bind_with_int_slider(self):
        """Test that bind works with integer slider."""
        st.slider(
            "the label",
            min_value=0,
            max_value=100,
            value=50,
            key="my_key",
            bind="query-params",
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.query_param_key == "my_key"
        assert c.data_type == 0  # INT

    def test_bind_with_float_slider(self):
        """Test that bind works with float slider."""
        st.slider(
            "the label",
            min_value=0.0,
            max_value=1.0,
            value=0.5,
            key="my_key",
            bind="query-params",
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.query_param_key == "my_key"
        assert c.data_type == 1  # FLOAT

    def test_bind_with_range_slider(self):
        """Test that bind works with range slider."""
        st.slider(
            "the label",
            min_value=0,
            max_value=100,
            value=(25, 75),
            key="my_key",
            bind="query-params",
        )

        c = self.get_delta_from_queue().new_element.slider
        assert c.query_param_key == "my_key"
        assert list(c.default) == [25, 75]


class SliderOnChangeModeTest(DeltaGeneratorTestCase):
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
        st.slider("the label", on_change=on_change)

        c = self.get_delta_from_queue().new_element.slider
        assert c.ignore_rerun is expected_ignore_rerun

    def test_on_change_invalid_mode_raises_exception(self):
        """Test that invalid on_change mode raises StreamlitValueError."""
        with pytest.raises(st.errors.StreamlitValueError) as exc_info:
            st.slider("the label", on_change="invalid")

        assert "on_change" in str(exc_info.value)
        assert "'rerun'" in str(exc_info.value)
        assert "'ignore'" in str(exc_info.value)
        assert "a callback function" in str(exc_info.value)

    def test_on_change_unhashable_value_raises_exception(self):
        """Test that unhashable on_change value raises StreamlitValueError."""
        # Passing a list (unhashable) should raise StreamlitValueError,
        # not TypeError from a membership test.
        with pytest.raises(st.errors.StreamlitValueError) as exc_info:
            st.slider("the label", on_change=[])  # type: ignore[arg-type]

        assert "on_change" in str(exc_info.value)


def _make_int_serde(
    value: list[float],
    *,
    single_value: bool = True,
    min_value: float = 0,
    max_value: float = 100,
) -> SliderSerde:
    """Construct a ``SliderSerde`` for INT data with the provided defaults."""
    return SliderSerde(
        value=value,
        data_type=SliderProto.INT,
        single_value=single_value,
        orig_tz=None,
        min_value=min_value,
        max_value=max_value,
    )


def _make_float_serde(
    value: list[float],
    *,
    single_value: bool = True,
    min_value: float = 0.0,
    max_value: float = 1.0,
) -> SliderSerde:
    """Construct a ``SliderSerde`` for FLOAT data with the provided defaults."""
    return SliderSerde(
        value=value,
        data_type=SliderProto.FLOAT,
        single_value=single_value,
        orig_tz=None,
        min_value=min_value,
        max_value=max_value,
    )


def test_slider_serde_deserialize_returns_default_when_ui_value_none() -> None:
    """A None ui_value falls back to the default."""
    assert _make_int_serde(value=[42]).deserialize(None) == 42


@pytest.mark.parametrize(
    ("default", "single_value", "ui_value", "expected"),
    [
        ([7], True, [1, 2], (1, 2)),
        ([3, 8], False, [5], (5,)),
        ([3, 8], False, [], ()),
    ],
    ids=["single_value_too_many", "range_too_few", "range_empty"],
)
def test_slider_serde_deserialize_passes_a_wrong_length_through(
    default: list[float],
    single_value: bool,
    ui_value: list[float],
    expected: tuple[int, ...],
) -> None:
    """A wrong number of values reads as a tuple, never as the default."""
    serde = _make_int_serde(value=default, single_value=single_value)
    assert serde.deserialize(ui_value) == expected


@pytest.mark.parametrize(
    ("value", "ui_value", "expected"),
    [([20], [5], 5), ([20], [200.0], 200), ([20, 30], [80, 20], (80, 20))],
    ids=["below_min", "above_max", "reversed"],
)
def test_slider_serde_deserialize_converts_and_never_replaces(
    value: list[float], ui_value: list[float], expected: int | tuple[int, int]
) -> None:
    """Out-of-range and reversed values are validate's to refuse."""
    serde = _make_int_serde(
        value=value, single_value=len(value) == 1, min_value=10, max_value=100
    )
    assert serde.deserialize(ui_value) == expected


def test_slider_serde_deserialize_passes_a_non_finite_value_through() -> None:
    """NaN and infinity reach validate, also for an integer slider."""
    assert math.isinf(_make_int_serde(value=[20]).deserialize([math.inf]))
    assert math.isnan(_make_float_serde(value=[0.5]).deserialize([math.nan]))


def test_slider_serde_deserialize_raises_for_text() -> None:
    """URL seeding relies on a TypeError for a value that is not a number."""
    with pytest.raises(TypeError):
        _make_int_serde(value=[20]).deserialize(["abc"])  # type: ignore[list-item]


def _doubles(*values: float) -> Any:
    """Values as a validator receives them: a protobuf array, not a list."""
    return WidgetState(
        double_array_value={"data": list(values)}
    ).double_array_value.data


@pytest.mark.parametrize(
    ("single_value", "ui_value", "expected"),
    [
        (True, None, None),
        (True, _doubles(50.0), None),
        (True, _doubles(10.0), None),
        (True, _doubles(100.0), None),
        (
            True,
            _doubles(5.0),
            Violation("out_of_range", {"min_value": 10, "max_value": 100}),
        ),
        (
            True,
            _doubles(12.5),
            Violation("malformed", {"expected": "a whole number"}),
        ),
        (
            True,
            _doubles(math.inf),
            Violation("malformed", {"expected": "a finite number"}),
        ),
        (True, _doubles(20.0, 30.0), Violation("bad_shape", {"item_counts": (1,)})),
        (True, _doubles(), Violation("bad_shape", {"item_counts": (1,)})),
        (False, _doubles(20.0, 30.0), None),
        (False, _doubles(30.0, 30.0), None),
        (False, _doubles(30.0, 20.0), Violation("bad_shape", {"order": True})),
        (False, _doubles(20.0), Violation("bad_shape", {"item_counts": (2,)})),
        (
            False,
            _doubles(20.0, 30.0, 40.0),
            Violation("bad_shape", {"item_counts": (2,)}),
        ),
    ],
)
def test_slider_serde_validate(
    single_value: bool, ui_value: Any, expected: Violation | None
) -> None:
    """One value or an ordered range, each a whole number within the bounds."""
    serde = _make_int_serde(
        value=[20] if single_value else [20, 30],
        single_value=single_value,
        min_value=10,
        max_value=100,
    )
    assert serde.validate(ui_value) == expected


def test_slider_serde_validate_takes_the_count_from_a_one_item_list_default() -> None:
    """``value=[20]`` renders one thumb, so the browser sends one value."""
    serde = _make_int_serde(value=[20], single_value=False)
    assert serde.validate(_doubles(30.0)) is None
    assert serde.validate(_doubles(20.0, 30.0)) == Violation(
        "bad_shape", {"item_counts": (1,)}
    )


def test_slider_serde_validate_reports_temporal_bounds_in_their_own_type() -> None:
    """A date slider's bounds are microseconds on the wire, but dates in a refusal."""
    serde = SliderSerde(
        value=[0.0],
        data_type=SliderProto.DATE,
        single_value=True,
        orig_tz=None,
        min_value=0.0,
        max_value=86_400_000_000.0,
    )

    assert serde.validate(_doubles(86_400_000_000.0)) is None
    assert serde.validate(_doubles(2 * 86_400_000_000.0)) == Violation(
        "out_of_range",
        {"min_value": date(1970, 1, 1), "max_value": date(1970, 1, 2)},
    )
    # Only an integer slider refuses a fraction. A date slider truncates a
    # fraction of a microsecond instead.
    assert serde.validate(_doubles(0.5)) is None


def test_slider_serde_deserialize_passes_through_in_range_value() -> None:
    """In-range ui_values are returned and converted to the slider's data type."""
    serde = _make_int_serde(value=[20])
    assert serde.deserialize([42.0]) == 42


@pytest.mark.parametrize(
    ("sent", "expected"),
    [
        # A browser commits each bound itself, also where React Aria rounds it
        # to the step's precision, so a rounded bound is out of range.
        (0.12, Violation("out_of_range", {"min_value": 0.123, "max_value": 0.9996})),
        (1.0, Violation("out_of_range", {"min_value": 0.123, "max_value": 0.9996})),
        (0.123, None),
        (0.9996, None),
    ],
)
def test_a_float_slider_holds_values_to_the_bounds_as_written(
    sent: float, expected: Violation | None
) -> None:
    """Bounds with more decimals than the step get no rounding allowance."""
    serde = SliderSerde(
        value=[0.5],
        data_type=SliderProto.FLOAT,
        single_value=True,
        orig_tz=None,
        min_value=0.123,
        max_value=0.9996,
    )

    assert serde.validate(_doubles(sent)) == expected
    assert serde.deserialize([sent]) == sent


@pytest.mark.parametrize(
    ("data_type", "value", "expected"),
    [
        (SliderProto.DATE, date(2024, 2, 1), "2024-02-01"),
        (SliderProto.DATE, date(1969, 7, 20), "1969-07-20"),
        (SliderProto.TIME, time(9, 30), "09:30"),
        (SliderProto.TIME, time(9, 30, 15, 500000), "09:30:15"),
        (SliderProto.DATETIME, datetime(2024, 3, 1, 12, 30), "2024-03-01T12:30"),
        (
            SliderProto.DATETIME,
            datetime(2024, 3, 1, 12, 30, 15, 250000),
            "2024-03-01T12:30:15",
        ),
        # The slider shows a timezone-aware value's wall-clock time, and the
        # frontend writes it without an offset.
        (
            SliderProto.DATETIME,
            datetime(2024, 3, 1, 12, 30, tzinfo=ZoneInfo("Asia/Kolkata")),
            "2024-03-01T12:30",
        ),
    ],
    ids=[
        "date",
        "date_before_epoch",
        "time",
        "time_with_seconds",
        "datetime",
        "datetime_with_seconds",
        "datetime_with_timezone",
    ],
)
def test_slider_serde_format_for_url_writes_frontend_iso(
    data_type: int, value: date | time | datetime, expected: str
) -> None:
    """Timelike wire values format as the frontend's ISO strings, which parse back."""
    serde = SliderSerde(
        value=[0],
        data_type=data_type,
        single_value=True,
        orig_tz=getattr(value, "tzinfo", None),
        min_value=0,
        max_value=0,
    )
    wire_value = serde.serialize(value)

    assert serde.format_for_url(wire_value) == [expected]
    # URL seeding parses it back to the value without fractional seconds.
    micros = wire_value[0]
    assert parse_url_param(expected, "double_array_value") == [
        micros - micros % 1_000_000
    ]


@pytest.mark.parametrize(
    ("slider_args", "new_value", "expected_param"),
    [
        (
            "value=(date(2024, 1, 1), date(2024, 12, 31))",
            "(date(2024, 2, 1), date(2024, 9, 1))",
            ["2024-02-01", "2024-09-01"],
        ),
        ("time(0, 0), time(23, 59), value=time(8, 0)", "time(9, 30)", "09:30"),
        (
            "datetime(2024, 1, 1), datetime(2024, 12, 31), value=datetime(2024, 1, 1)",
            "datetime(2024, 3, 1, 12, 30, 15)",
            "2024-03-01T12:30:15",
        ),
        ("0, 100, value=50", "42", "42"),
    ],
    ids=["date_range", "time", "datetime", "int"],
)
def test_apptest_bound_slider_writes_session_state_value_to_url(
    slider_args: str, new_value: str, expected_param: str | list[str]
) -> None:
    """A value set in session state reaches a bound slider's URL as the frontend writes it."""
    script = (
        "from datetime import date, datetime, time\n"
        "import streamlit as st\n"
        'if st.button("Set"):\n'
        f"    st.session_state.q = {new_value}\n"
        f'st.slider("Slider", {slider_args}, key="q", bind="query-params")\n'
    )
    at = AppTest.from_string(script).run()
    at.button[0].click().run()

    assert not at.exception
    assert at.query_params["q"] == expected_param


@pytest.mark.parametrize(
    ("slider_args", "held_value", "url_value", "expected_value", "expected_param"),
    [
        (
            "date(2024, 1, 1), date(2024, 12, 31)",
            None,
            "2024-02-01T06:00",
            date(2024, 2, 1),
            "2024-02-01",
        ),
        ("0, 100", None, "5.5", 5, "5"),
        # A disabled slider ignores the URL and keeps its session state value.
        (
            "date(2024, 1, 1), date(2024, 12, 31), disabled=True",
            date(2024, 2, 1),
            "2024-03-01",
            date(2024, 2, 1),
            "2024-02-01",
        ),
    ],
    ids=["date", "int", "disabled_date"],
)
def test_apptest_bound_slider_corrects_url_value(
    slider_args: str,
    held_value: date | None,
    url_value: str,
    expected_value: date | int,
    expected_param: str,
) -> None:
    """The server rewrites truncated or ignored URL values in the slider's format."""
    script = (
        "from datetime import date\n"
        "import streamlit as st\n"
        f'st.slider("Slider", {slider_args}, key="q", bind="query-params")\n'
    )
    at = AppTest.from_string(script)
    if held_value is not None:
        at.session_state["q"] = held_value
    at.query_params["q"] = url_value
    at.run()

    assert not at.exception
    assert at.slider[0].value == expected_value
    assert at.query_params["q"] == expected_param


class SliderEdgeCasesTest(DeltaGeneratorTestCase):
    """Tests for slider parameter validation edge cases."""

    def test_overlong_value_sequence_raises(self):
        """A list or tuple longer than two items raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError, match="containing up to two"):
            st.slider("the label", value=[1, 2, 3])

    def test_mixed_number_and_date_value_raises(self) -> None:
        """A list mixing numbers and dates raises StreamlitInvalidParameterTypeError."""
        with pytest.raises(
            StreamlitInvalidParameterTypeError,
            match="list or tuple containing values of the same type",
        ):
            st.slider("the label", value=[1, date(2020, 1, 1)])

    @parameterized.expand(
        [
            ("int_value", {"min_value": 0.0, "max_value": 60.0, "value": 25}, 25.0),
            ("int_step", {"min_value": 0.0, "max_value": 10.0, "step": 1}, 0.0),
            ("float_step_only", {"step": 1.0}, 0.0),
            ("int_min", {"min_value": 0, "max_value": 1.5}, 0.0),
            ("numpy_int", {"max_value": 10.0, "value": np.int64(3)}, 3.0),
            ("mixed_range", {"value": [1, 2.5]}, (1.0, 2.5)),
        ]
    )
    def test_mixed_int_and_float_args_make_float_slider(
        self, _: str, kwargs: dict[str, Any], expected: float | tuple[float, float]
    ) -> None:
        """Ints are promoted to floats when any numeric argument is a float."""
        ret = st.slider("label", **kwargs)

        assert ret == expected
        values = ret if isinstance(ret, tuple) else (ret,)
        assert all(type(v) is float for v in values)
        c = self.get_delta_from_queue().new_element.slider
        assert c.data_type == SliderProto.FLOAT

    def test_numeric_step_with_date_value_raises(self) -> None:
        """A numeric step with a date value raises StreamlitInvalidParameterTypeError."""
        with pytest.raises(
            StreamlitInvalidParameterTypeError,
            match="matching numeric types",
        ):
            st.slider("label", value=date(2020, 1, 1), step=1.5)

    def test_date_value_with_numeric_args_raises(self) -> None:
        """A date value with numeric bounds raises StreamlitInvalidParameterTypeError."""
        with pytest.raises(
            StreamlitInvalidParameterTypeError,
            match="value and arguments with matching types",
        ):
            st.slider(
                "label", value=date(2020, 1, 1), min_value=0, max_value=10, step=1
            )

    def test_reversed_range_swaps_start_end(self):
        """A reversed range (start > end) gets swapped automatically."""
        assert st.slider("label", value=(80, 20), min_value=0, max_value=100) == (
            20,
            80,
        )

    def test_empty_value_list_uses_outer_bounds(self):
        """An empty value list uses min_value and max_value as bounds."""
        assert st.slider("label", value=[], min_value=0, max_value=100) == (0, 100)
