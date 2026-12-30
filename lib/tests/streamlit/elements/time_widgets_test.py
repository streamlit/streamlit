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

"""Unit tests for internal helpers of the time_widgets module."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time
from typing import TYPE_CHECKING
from unittest.mock import patch

import numpy as np
import pytest

from streamlit.elements.widgets.time_widgets import (
    TimeInputSerde,
    _as_real_calendar_date,
    _convert_datetimelike_to_datetime,
    _convert_numpy_datetime64_to_date,
    _DateAvailability,
    _DateInputValues,
    _DateTimeInputValues,
    _is_date_selectable,
    _normalize_date_filter,
    _parse_date_filter_entry,
    _parse_max_date,
    _parse_min_date,
    _read_iso_date,
    _read_iso_datetime,
    _read_iso_time,
    _resolve_today_to_selectable,
    _validate_date_availability,
    _validate_date_value,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidMinMaxError,
    StreamlitInvalidParameterTypeError,
)
from streamlit.proto.DateInput_pb2 import DateInput as DateInputProto
from streamlit.runtime.state.widget_checks import Violation

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.elements.widgets.time_widgets import DateWidgetReturn


@pytest.mark.parametrize("parse_fn", [_parse_min_date, _parse_max_date])
def test_parse_date_bound_rejects_invalid_type(parse_fn: Callable[..., date]) -> None:
    """Test that a non-date/datetime/None bound raises StreamlitInvalidParameterTypeError."""
    with pytest.raises(StreamlitInvalidParameterTypeError):
        parse_fn(123, None)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # Slash-separated datetime format (not accepted by ``fromisoformat``).
        ("2021/05/06 14:30", datetime(2021, 5, 6, 14, 30)),
        # Time-only ISO string combines with the fallback date.
        ("14:30", datetime(2020, 1, 1, 14, 30)),
    ],
)
def test_convert_datetimelike_string_fallbacks(value: str, expected: datetime) -> None:
    """Test that slash-separated datetimes and time-only ISO strings are parsed.

    These inputs are not handled by ``datetime.fromisoformat`` and instead fall
    through to the ``strptime`` formats and the ``time.fromisoformat`` branch.
    """
    result = _convert_datetimelike_to_datetime(
        value,
        fallback_date=date(2020, 1, 1),
        fallback_time=time(9, 0),
    )
    assert result == expected


def test_convert_datetimelike_rejects_unparseable_string() -> None:
    """Test that a string matching no supported format raises an exception."""
    with pytest.raises(StreamlitAPIException):
        _convert_datetimelike_to_datetime(
            "not-a-date",
            fallback_date=date(2020, 1, 1),
            fallback_time=time(9, 0),
        )


def test_date_input_values_rejects_min_after_max() -> None:
    """min after max raises StreamlitInvalidMinMaxError; equal bounds are allowed."""
    with pytest.raises(StreamlitInvalidMinMaxError, match="cannot be greater than"):
        _DateInputValues(
            value=None,
            is_range=False,
            min=date(2022, 1, 1),
            max=date(2020, 1, 1),
        )
    _DateInputValues(
        value=None,
        is_range=False,
        min=date(2022, 1, 1),
        max=date(2022, 1, 1),
    )


@pytest.mark.parametrize(
    ("parse_fn", "parsed_dates", "expected"),
    [
        (_parse_max_date, [date.max], date.max),
        (_parse_max_date, [date.today(), datetime.max.date()], date.max),
        (_parse_min_date, [date.min], date.min),
        (_parse_min_date, [date.min, date.today()], date.min),
    ],
)
def test_parse_date_bound_clamps_at_year_limits(
    parse_fn: Callable[..., date], parsed_dates: list[date], expected: date
) -> None:
    """Test that default bounds clamp instead of overflowing the year range (GH#7427)."""
    assert parse_fn(None, parsed_dates) == expected


@pytest.mark.parametrize(
    ("value", "expected_min", "expected_max"),
    [
        (datetime.max, datetime(9989, 12, 31, 0, 0), datetime(9999, 12, 31, 23, 59)),
        (datetime.min, datetime(1, 1, 1, 0, 0), datetime(11, 1, 1, 23, 59)),
    ],
)
def test_datetime_input_bounds_clamp_at_year_limits(
    value: datetime, expected_min: datetime, expected_max: datetime
) -> None:
    """Test that default datetime bounds clamp instead of overflowing (GH#7427)."""
    values = _DateTimeInputValues.from_raw_values(
        value=value, min_value=None, max_value=None
    )
    assert values.min == expected_min
    assert values.max == expected_max


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (datetime(2021, 5, 6, 14, 30), "14:30"),
        (None, None),
    ],
    ids=["datetime", "none"],
)
def test_time_input_serde_serialize(
    value: datetime | None, expected: str | None
) -> None:
    """Test that a datetime serializes to its time component and ``None`` to ``None``."""
    serde = TimeInputSerde(value=None, step=900)
    assert serde.serialize(value) == expected


_FRIDAY = date(2024, 3, 8)
_SATURDAY = date(2024, 3, 9)
_SUNDAY = date(2024, 3, 10)


def _weekends_blocked() -> _DateAvailability:
    return _normalize_date_filter(
        ["saturday", "sunday"],
        "disabled_dates",
        DateInputProto.AvailabilityMode.BLOCK,
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (np.datetime64("2024-03-09"), _SATURDAY),
        (np.datetime64("2024-03-09T23:59", "ns"), _SATURDAY),
        (np.datetime64("NaT", "D"), None),
        # Beyond Python's ``date`` range: pandas and the ISO-text fallback both fail.
        (np.datetime64("20000-01-01"), None),
        ("2024-03-09", None),
    ],
    ids=["day", "nanoseconds", "nat", "out_of_range", "not_datetime64"],
)
def test_convert_numpy_datetime64_to_date(value: object, expected: date | None) -> None:
    """Test that NumPy datetime64 values convert to dates and unusable values to ``None``."""
    assert _convert_numpy_datetime64_to_date(value) == expected


def test_convert_numpy_datetime64_falls_back_to_iso_text() -> None:
    """Test that the ISO-text fallback is used when pandas cannot convert the value."""
    with patch("pandas.Timestamp", side_effect=TypeError("unsupported")):
        result = _convert_numpy_datetime64_to_date(np.datetime64("2024-03-09T10:00"))
    assert result == _SATURDAY


def test_as_real_calendar_date_rejects_date_subclass_with_invalid_fields() -> None:
    """Test that a ``date`` subclass reporting an invalid year is rejected, not raised."""

    class _YearZeroDate(date):
        @property
        def year(self) -> int:  # type: ignore[override]
            return 0

    assert _as_real_calendar_date(_YearZeroDate(2024, 3, 9)) is None


def test_parse_date_filter_entry_accepts_numpy_datetime64() -> None:
    """Test that a NumPy datetime64 filter entry parses as an exact date."""
    assert _parse_date_filter_entry(np.datetime64("2024-03-09"), "enabled_dates") == (
        _SATURDAY,
        None,
        False,
    )


def test_parse_date_filter_entry_rejects_unsupported_entry() -> None:
    """Test that a non-date, non-string filter entry raises a type error."""
    with pytest.raises(StreamlitInvalidParameterTypeError, match="Could not parse 42"):
        _parse_date_filter_entry(42, "disabled_dates")


def test_date_availability_without_mode_allows_every_date() -> None:
    """Test that an availability config with no mode does not restrict any date."""
    availability = replace(
        _weekends_blocked(), mode=DateInputProto.AvailabilityMode.NONE
    )
    assert availability.is_available(_SATURDAY)


@pytest.mark.parametrize(
    ("value", "availability", "expected"),
    [
        (date(2023, 12, 31), None, False),
        (date(2025, 1, 1), None, False),
        (_SATURDAY, None, True),
        (_SATURDAY, _weekends_blocked(), False),
        (_FRIDAY, _weekends_blocked(), True),
    ],
    ids=[
        "below_min",
        "above_max",
        "no_availability",
        "blocked_weekday",
        "allowed_weekday",
    ],
)
def test_is_date_selectable(
    value: date, availability: _DateAvailability | None, expected: bool
) -> None:
    """Test that a date must be in bounds and allowed by availability to be selectable."""
    assert (
        _is_date_selectable(value, date(2024, 1, 1), date(2024, 12, 31), availability)
        is expected
    )


def test_resolve_today_walks_back_over_multiple_unavailable_days() -> None:
    """Test that today snaps to the nearest earlier selectable date past several blocked days."""
    result = _resolve_today_to_selectable(
        _SUNDAY, date(2024, 1, 1), _SUNDAY, _weekends_blocked()
    )
    assert result == _FRIDAY


_SINGLE_VALUES = _DateInputValues(
    value=[_FRIDAY], is_range=False, min=date(2024, 1, 1), max=date(2024, 12, 31)
)
_RANGE_VALUES = _DateInputValues(
    value=[date(2024, 3, 4), _FRIDAY],
    is_range=True,
    min=date(2024, 1, 1),
    max=date(2024, 12, 31),
)


@pytest.mark.parametrize(
    ("current_value", "parsed_values", "expected"),
    [
        (_FRIDAY, _RANGE_VALUES, (date(2024, 3, 4), _FRIDAY)),
        ((), _RANGE_VALUES, (date(2024, 3, 4), _FRIDAY)),
        ((date(2024, 3, 4), _FRIDAY), _SINGLE_VALUES, _FRIDAY),
    ],
    ids=["single_for_range", "empty_range", "range_for_single"],
)
def test_validate_date_value_resets_value_not_matching_widget_mode(
    current_value: DateWidgetReturn,
    parsed_values: _DateInputValues,
    expected: DateWidgetReturn,
) -> None:
    """A stored value that is not a single date, or not a non-empty range, resets to the default."""
    assert _validate_date_value(
        current_value, parsed_values, has_explicit_bounds=True
    ) == (expected, True)


@pytest.mark.parametrize(
    ("current_value", "parsed_values", "expected"),
    [
        (
            ("2024-03-04", "2024-03-05"),
            _RANGE_VALUES,
            (date(2024, 3, 4), _FRIDAY),
        ),
        ((date(2024, 3, 4), _FRIDAY), _SINGLE_VALUES, _FRIDAY),
    ],
    ids=["string_range_endpoints", "range_for_single"],
)
def test_validate_date_availability_resets_values_it_cannot_compare(
    current_value: DateWidgetReturn,
    parsed_values: _DateInputValues,
    expected: DateWidgetReturn,
) -> None:
    """Values that cannot be checked against availability reset to the default."""
    assert _validate_date_availability(
        current_value, parsed_values, _weekends_blocked()
    ) == (expected, True)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-10-29", date(2026, 10, 29)),
        ("0001-01-01", date(1, 1, 1)),
        # The legacy URL layout is read by the deserializer, never sent.
        ("2026/10/29", None),
        ("2026-1-5", None),
        ("20261029", None),
        ("2026-02-30", None),
        ("2026-10-29\n", None),
        ("2026-10-29T00:00", None),
        # Arabic-Indic digits, which `\d` would match.
        (
            "2026-10-29".translate({ord("0") + d: 0x0660 + d for d in range(10)}),
            None,
        ),
    ],
)
def test_iso_date(text: str, expected: date | None) -> None:
    """Only the YYYY-MM-DD layout the browser sends is read."""
    result = _read_iso_date(text)
    if expected is None:
        assert result == Violation("malformed", {"expected": "a date as YYYY-MM-DD"})
    else:
        assert result == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("10:00", time(10, 0)),
        # Seconds are accepted for any step, such as step=60.
        ("10:00:00", time(10, 0)),
        ("23:59:59", time(23, 59, 59)),
        # Python 3.14 reads hour 24 as midnight.
        ("24:00", None),
        ("24:00:00", None),
        ("10:60", None),
        ("10:00:60", None),
        ("1:00", None),
        ("10:00:00.5", None),
        ("10:00\n", None),
        ("10:00+01:00", None),
    ],
)
def test_iso_time(text: str, expected: time | None) -> None:
    """HH:MM and HH:MM:SS are read; nothing else is."""
    result = _read_iso_time(text)
    if expected is None:
        assert isinstance(result, Violation)
        assert result.kind == "malformed"
    else:
        assert result == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-10-29T10:15", datetime(2026, 10, 29, 10, 15)),
        # A step that is not a whole number of minutes adds the seconds.
        ("2026-10-29T10:15:30", datetime(2026, 10, 29, 10, 15, 30)),
        ("2026-10-29T10:15:30.5", None),
        ("2026-10-29 10:15", None),
        ("2026/10/29, 10:15", None),
        ("2026-10-29", None),
        ("2026-10-29T10:15+01:00", None),
        ("2026-10-29T25:00", None),
        # Python 3.14 reads hour 24 as midnight of the next day.
        ("2026-10-29T24:00", None),
    ],
)
def test_iso_datetime(text: str, expected: datetime | None) -> None:
    """Only the layouts the browser sends are read, with or without seconds."""
    result = _read_iso_datetime(text)
    if expected is None:
        assert isinstance(result, Violation)
        assert result.kind == "malformed"
    else:
        assert result == expected
