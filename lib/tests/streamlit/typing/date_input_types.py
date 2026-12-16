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

from __future__ import annotations

from typing import TYPE_CHECKING, assert_type

# Perform some "type checking testing"; mypy should flag any assignments that are
# incorrect.
if TYPE_CHECKING:
    from datetime import date, datetime

    from streamlit.elements.widgets.time_widgets import (
        DateWidgetRangeReturn,
        TimeWidgetsMixin,
    )

    date_input = TimeWidgetsMixin().date_input

    # Single date input
    assert_type(date_input("foo", date(2024, 1, 1)), date)
    assert_type(date_input("foo", datetime(2024, 1, 1)), date)
    assert_type(date_input("foo", value="today"), date)
    assert_type(date_input("foo", value="2024-01-01"), date)

    # Should return date or None if value is None:
    assert_type(date_input("foo", value=None), date | None)
    assert_type(
        date_input(
            "foo", value=None, min_value=date(2024, 1, 1), max_value=date(2024, 1, 31)
        ),
        date | None,
    )

    # Date range input with different sequence types
    assert_type(
        date_input("foo", (date(2024, 1, 1), date(2024, 1, 31))), DateWidgetRangeReturn
    )
    assert_type(
        date_input("foo", (datetime(2024, 1, 1), datetime(2024, 1, 31))),
        DateWidgetRangeReturn,
    )
    assert_type(
        date_input("foo", [datetime(2024, 1, 1), datetime(2024, 1, 31)]),
        DateWidgetRangeReturn,
    )
    assert_type(
        date_input("foo", (datetime(2024, 1, 1),)),
        DateWidgetRangeReturn,
    )
    assert_type(
        date_input("foo", [datetime(2024, 1, 1)]),
        DateWidgetRangeReturn,
    )

    # Test with min_value and max_value
    assert_type(
        date_input(
            "foo",
            date(2024, 1, 1),
            min_value=date(2022, 1, 1),
            max_value=date(2024, 12, 31),
        ),
        date,
    )
    assert_type(
        date_input(
            "foo",
            date(2024, 1, 1),
            min_value=date(2022, 1, 1),
            max_value="today",
        ),
        date,
    )
    assert_type(
        date_input(
            "foo",
            "today",
            min_value="today",
            max_value=date(2050, 12, 31),
        ),
        date,
    )
    assert_type(
        date_input(
            "foo",
            max_value="today",
        ),
        date,
    )
    assert_type(
        date_input(
            "foo",
            (date(2024, 1, 1), date(2024, 12, 31)),
            min_value=date(2022, 1, 1),
            max_value=date(2024, 12, 31),
        ),
        DateWidgetRangeReturn,
    )

    # Test with different formats
    assert_type(date_input("foo", date(2024, 1, 1), format="MM/DD/YYYY"), date)
    assert_type(
        date_input("foo", (date(2024, 1, 1), date(2024, 12, 31)), format="DD.MM.YYYY"),
        DateWidgetRangeReturn,
    )

    # Test with disabled and label_visibility
    assert_type(date_input("foo", date(2024, 1, 1), disabled=True), date)
    assert_type(
        date_input("foo", date(2024, 1, 1), label_visibility="hidden"),
        date,
    )

    # Test with on_change, args, and kwargs
    def on_change_callback(d: date | None) -> None:
        pass

    assert_type(date_input("foo", date(2024, 1, 1), on_change=on_change_callback), date)
    assert_type(
        date_input(
            "foo",
            date(2024, 1, 1),
            on_change=on_change_callback,
            args=(1,),
            kwargs={"key": "value"},
        ),
        date,
    )
    assert_type(date_input("foo", date(2024, 1, 1), on_change=None), date)
    assert_type(date_input("foo", date(2024, 1, 1), on_change="rerun"), date)
    assert_type(date_input("foo", date(2024, 1, 1), on_change="ignore"), date)
    assert_type(date_input("foo", value=None, on_change="ignore"), date | None)
    assert_type(
        date_input("foo", (date(2024, 1, 1), date(2024, 1, 31)), on_change="ignore"),
        DateWidgetRangeReturn,
    )

    # Test with key
    assert_type(date_input("foo", date(2024, 1, 1), key="unique_key"), date)

    # Test with help
    assert_type(
        date_input("foo", date(2024, 1, 1), help="This is a helpful tooltip"), date
    )

    # Edge cases
    assert_type(date_input("foo", (None, date(2024, 12, 31))), DateWidgetRangeReturn)
    assert_type(date_input("foo", (date(2024, 1, 1), None)), DateWidgetRangeReturn)

    # Mixed input types
    assert_type(
        date_input("foo", (date(2024, 1, 1), datetime(2024, 12, 31))),
        DateWidgetRangeReturn,
    )
    assert_type(
        date_input("foo", (datetime(2024, 1, 1), date(2024, 12, 31))),
        DateWidgetRangeReturn,
    )

    # Test with bind parameter
    assert_type(
        date_input("foo", date(2024, 1, 1), key="my_key", bind="query-params"), date
    )
    assert_type(
        date_input("foo", value=None, key="my_key", bind="query-params"),
        date | None,
    )
    assert_type(
        date_input(
            "foo",
            (date(2024, 1, 1), date(2024, 12, 31)),
            key="my_key",
            bind="query-params",
        ),
        DateWidgetRangeReturn,
    )
    assert_type(date_input("foo", date(2024, 1, 1), key="my_key", bind=None), date)

    # Test required parameter (keyword-only). Return types do not narrow.
    assert_type(date_input("foo", required=True), date)
    assert_type(date_input("foo", required=False), date)
    assert_type(date_input("foo", value=None, required=True), date | None)
    assert_type(
        date_input("foo", (date(2024, 1, 1), date(2024, 1, 31)), required=True),
        DateWidgetRangeReturn,
    )

    assert_type(
        date_input(
            "foo",
            date(2024, 1, 1),
            key="required_date",
            help="Pick a date",
            on_change=on_change_callback,
            disabled=False,
            required=True,
            label_visibility="visible",
            width=240,
            persist_state="page",
        ),
        date,
    )

    # Explicit values stay typed date; value=None opts into date | None.
    assert_type(
        date_input("foo", date(2024, 1, 1), disabled_dates=["saturday", "sunday"]),
        date,
    )
    assert_type(
        date_input("foo", date(2024, 1, 1), enabled_dates=[date(2024, 1, 1)]),
        date,
    )
    assert_type(
        date_input("foo", value="today", enabled_dates=["monday"]),
        date,
    )
    assert_type(
        date_input("foo", enabled_dates=["monday", "tuesday", "wednesday"]),
        date,
    )
    empty_dates: list[date] = []
    assert_type(
        date_input("foo", value=None, enabled_dates=empty_dates),
        date | None,
    )

    # quick_select_options follows the widget mode: scalar presets for a single
    # date, (start, end) presets for a range. False hides the control.
    assert_type(
        date_input(
            "foo",
            date(2024, 1, 1),
            quick_select_options={"Today": "today", "Start": date(2024, 1, 1)},
        ),
        date,
    )
    assert_type(
        date_input("foo", quick_select_options={"Yesterday": datetime(2024, 1, 1)}),
        date,
    )
    assert_type(
        date_input("foo", value=None, quick_select_options={"Day": "2024-01-01"}),
        date | None,
    )
    assert_type(
        date_input(
            "foo",
            (date(2024, 1, 1), date(2024, 1, 31)),
            quick_select_options={
                "January": (date(2024, 1, 1), date(2024, 1, 31)),
                "Pair": ["2024-02-01", "today"],
            },
        ),
        DateWidgetRangeReturn,
    )
    assert_type(date_input("foo", date(2024, 1, 1), quick_select_options=False), date)
    assert_type(
        date_input(
            "foo", (date(2024, 1, 1), date(2024, 1, 31)), quick_select_options=False
        ),
        DateWidgetRangeReturn,
    )
    assert_type(date_input("foo", date(2024, 1, 1), quick_select_options=None), date)
    # A range preset on a single-date input and True are rejected.
    date_input(  # ty: ignore[no-matching-overload]
        "foo",
        date(2024, 1, 1),
        quick_select_options={"Pair": ("2024-01-01", "2024-01-02")},  # type: ignore[dict-item]
    )
    date_input("foo", date(2024, 1, 1), quick_select_options=True)  # type: ignore[call-overload]  # ty: ignore[no-matching-overload]
