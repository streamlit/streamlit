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


import re
from datetime import date, datetime, timedelta

from playwright.sync_api import Locator, Page, expect

from e2e_playwright.conftest import (
    ImageCompareFunction,
    build_app_url,
    wait_for_app_loaded,
    wait_for_app_run,
    wait_until,
)
from e2e_playwright.shared.app_utils import (
    check_top_level_class,
    clear_date_segments,
    click_button,
    click_toggle,
    copy_from,
    expect_help_tooltip,
    expect_markdown,
    expect_prefixed_markdown,
    get_date_input,
    get_element_by_key,
    paste_into,
    reset_focus,
    reset_hovering,
    type_date,
)

NUM_DATE_INPUTS = 43


def test_date_input_rendering(themed_app: Page, assert_snapshot: ImageCompareFunction):
    """Test that st.date_input renders correctly via screenshots matching."""
    expect(themed_app.get_by_test_id("stDateInput")).to_have_count(NUM_DATE_INPUTS)

    assert_snapshot(
        get_date_input(themed_app, "Single date"), name="st_date_input-single_date"
    )
    assert_snapshot(
        get_date_input(themed_app, "Single datetime"),
        name="st_date_input-single_datetime",
    )
    assert_snapshot(
        get_date_input(themed_app, "Range, no date"),
        name="st_date_input-range_no_date",
    )
    assert_snapshot(
        get_date_input(themed_app, "Range, one date"),
        name="st_date_input-range_one_date",
    )
    assert_snapshot(
        get_date_input(themed_app, "Range, two dates"),
        name="st_date_input-range_two_dates",
    )
    assert_snapshot(
        get_date_input(themed_app, "Disabled, no date"),
        name="st_date_input-disabled_no_date",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "date_input_7"),
        name="st_date_input-label_hidden",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "date_input_8"),
        name="st_date_input-label_collapsed",
    )
    assert_snapshot(
        get_date_input(themed_app, "Single date with format"),
        name="st_date_input-single_date_format",
    )
    assert_snapshot(
        get_date_input(themed_app, "Range, two dates with format"),
        name="st_date_input-range_two_dates_format",
    )
    assert_snapshot(
        get_date_input(themed_app, "Range, no date with format"),
        name="st_date_input-range_no_date_format",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "date_input_12"),
        name="st_date_input-single_date_callback",
    )
    assert_snapshot(
        get_date_input(themed_app, "Empty value"), name="st_date_input-empty_value"
    )
    assert_snapshot(
        get_date_input(themed_app, "Value from state"),
        name="st_date_input-value_from_state",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "date_input_15"),
        name="st_date_input-markdown_label",
    )
    assert_snapshot(
        get_date_input(themed_app, "Date input 16 (width=200px)"),
        name="st_date_input-width_200px",
    )
    assert_snapshot(
        get_date_input(themed_app, "Date input 17 (width='stretch')"),
        name="st_date_input-width_stretch",
    )


def test_date_input_narrow_rendering(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that date inputs render correctly in narrow containers."""
    narrow_single = get_element_by_key(app, "narrow_single")
    assert_snapshot(narrow_single, name="st_date_input-narrow_single")

    narrow_range = get_element_by_key(app, "narrow_range")
    assert_snapshot(narrow_range, name="st_date_input-narrow_range")

    # Field must not overflow its container border
    for key in ("narrow_single", "narrow_range"):
        container = get_element_by_key(app, key).get_by_test_id("stDateInput")
        field = container.get_by_test_id("stDateInputField")
        container_box = container.bounding_box()
        field_box = field.bounding_box()
        assert container_box is not None
        assert field_box is not None
        assert field_box["width"] <= container_box["width"]

    # Trailing controls stay pinned while the wider segments scroll separately.
    date_input = get_element_by_key(app, "narrow_clearable_bounded")
    field = date_input.get_by_test_id("stDateInputField")
    type_date(field, "2021", "01", "01", commit=False)

    scroller = date_input.get_by_test_id("stDateInputFieldsScroller")
    error_icon = date_input.get_by_test_id("stDateInputError")
    clear_button = date_input.get_by_test_id("stDateInputClearButton")
    expect(error_icon).to_be_visible()
    expect(clear_button).to_be_visible()
    wait_until(
        app,
        lambda: bool(scroller.evaluate("el => el.scrollWidth > el.clientWidth")),
    )

    field_box = field.bounding_box()
    assert field_box is not None
    field_left = field_box["x"]
    field_right = field_left + field_box["width"]

    # Allow 1px for subpixel rounding in bounding boxes.
    for control in (error_icon, clear_button):
        control_box = control.bounding_box()
        assert control_box is not None
        assert control_box["x"] >= field_left - 1
        assert control_box["x"] + control_box["width"] <= field_right + 1


def test_help_tooltip_works(app: Page):
    leading_indent_regular_text_tooltip = """
    This is a regular text block!
    Test1
    Test2

    """
    element_with_help = get_date_input(app, "Single date")
    expect_help_tooltip(app, element_with_help, leading_indent_regular_text_tooltip)


def test_date_input_has_correct_initial_values(app: Page):
    """Test that st.date_input has the correct initial values."""
    expect_markdown(app, "Value 1: 1970-01-01")
    expect_markdown(app, "Value 2: 2019-07-06")
    expect_markdown(app, "Value 3: ()")
    expect_markdown(app, "Value 4: (datetime.date(2019, 7, 6),)")
    expect_markdown(
        app, "Value 5: (datetime.date(2019, 7, 6), datetime.date(2019, 7, 8))"
    )
    expect_markdown(app, "Value 6: ()")
    expect_markdown(app, "Value 7: 2019-07-06")
    expect_markdown(app, "Value 8: 2019-07-06")
    expect_markdown(app, "Value 9: 1970-01-01")
    expect_markdown(
        app, "Value 10: (datetime.date(2019, 7, 6), datetime.date(2019, 7, 8))"
    )
    expect_markdown(app, "Value 11: ()")
    expect_markdown(app, "Value 12: 1970-01-01")
    expect_markdown(app, "Date Input Changed: False")
    expect_markdown(app, "Value 13: None")
    expect_markdown(app, "Value 14: 1970-02-03")


def test_handles_date_selection(app: Page):
    """Test that selection of a date on the calendar works as expected."""
    date_field = get_date_input(app, "Single date").get_by_test_id("stDateInputField")
    date_field.get_by_role("spinbutton").first.click()

    # Select '1970/01/02':
    app.get_by_test_id("stDateInputCalendar").get_by_label(
        "Friday, January 2, 1970"
    ).click()

    expect_markdown(app, "Value 1: 1970-01-02")


def test_handle_value_changes(app: Page):
    """Test that st.date_input has the correct value after typing in a date."""
    date_field = get_date_input(app, "Single date").get_by_test_id("stDateInputField")
    type_date(date_field, "1970", "01", "02")
    reset_focus(app)
    expect_markdown(app, "Value 1: 1970-01-02")


def test_handle_value_changes_non_default_format(app: Page):
    """Test typing in a date input with MM-DD-YYYY format."""
    date_field = get_date_input(app, "Single date with format").get_by_test_id(
        "stDateInputField"
    )
    # MM-DD-YYYY format: segments are month, day, year (left-to-right)
    # Use a date within the widget's allowed range (1960/01/01 - 1980/01/01)
    type_date(date_field, "03", "15", "1975")
    reset_focus(app)
    expect_markdown(app, "Value 9: 1975-03-15")


def test_empty_date_input_behaves_correctly(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that st.date_input behaves correctly when empty."""
    empty_date_element = get_date_input(app, "Empty value")
    empty_date_field = empty_date_element.get_by_test_id("stDateInputField")
    # Since no min value set, min selectable date 10 years before today
    type_date(empty_date_field, "2025", "01", "02")
    wait_for_app_run(app)
    expect_markdown(app, "Value 13: 2025-01-02")

    reset_focus(app)

    empty_date_element.scroll_into_view_if_needed()
    # Screenshot match clearable input:
    assert_snapshot(
        empty_date_element,
        name="st_date_input-clearable_input",
        image_threshold=0.035,
    )

    # Click the clear button because the segmented DateField does not clear the
    # entire value when Escape is pressed on a focused input.
    empty_date_element.get_by_test_id("stDateInputClearButton").click()
    wait_for_app_run(app)

    # Should be empty again:
    expect_markdown(app, "Value 13: None")


def test_form_clear_empties_segments_and_restores_focus(app: Page):
    """Incomplete segments clear on reset; focus returns only if previously focused."""
    range_field = get_date_input(app, "Range date in form").get_by_test_id(
        "stDateInputField"
    )
    range_start_year = range_field.get_by_role("spinbutton").first
    range_start_year.press_sequentially("2020")
    expect(range_start_year).to_have_text("2020")

    app.get_by_role("button", name="Submit date form").click()
    wait_for_app_run(app)
    expect_markdown(app, "Range date form value: ()")

    reset_range_start = range_field.get_by_role("spinbutton").first
    expect(reset_range_start).to_have_attribute("data-placeholder", "true")
    expect(reset_range_start).not_to_be_focused()

    single_field = get_date_input(app, "Single date in form").get_by_test_id(
        "stDateInputField"
    )
    single_year = single_field.get_by_role("spinbutton").first
    single_year.press_sequentially("2020")
    expect(single_year).to_have_text("2020")

    # Submit without moving focus first, so the reset arrives while the field
    # is still focused (a Playwright click would focus the button).
    app.get_by_role("button", name="Submit date form").evaluate(
        "button => button.click()"
    )
    wait_for_app_run(app)
    expect_markdown(app, "Single date form value: None")

    reset_single_year = single_field.get_by_role("spinbutton").first
    expect(reset_single_year).to_have_attribute("data-placeholder", "true")
    expect(reset_single_year).to_be_focused()


def test_handles_range_end_date_changes(app: Page):
    """Test that it correctly handles changes to the end date of a range."""
    date_field = get_date_input(app, "Range, one date").get_by_test_id(
        "stDateInputField"
    )
    date_field.get_by_role("spinbutton").first.click()

    # Select '2019/07/10'
    app.get_by_test_id("stDateInputCalendar").get_by_label(
        "Wednesday, July 10, 2019"
    ).click()

    expect_markdown(
        app, "Value 4: (datetime.date(2019, 7, 6), datetime.date(2019, 7, 10))"
    )


def test_handles_range_start_end_date_changes(app: Page):
    """Test that clicking a day of a complete range starts a new range on it.

    Covers a day inside the range, the current start date, and a month change
    from the header picker before the end date is picked.
    """
    date_field = get_date_input(app, "Range, two dates").get_by_test_id(
        "stDateInputField"
    )
    date_field.get_by_role("spinbutton").first.click()

    calendar = app.get_by_test_id("stDateInputCalendar")

    # Select start date: '2019/07/10' — clicking any date when a complete
    # range is already selected starts a new range rather than editing it
    calendar.get_by_label("Wednesday, July 10, 2019").click()

    expect_markdown(app, "Value 5: (datetime.date(2019, 7, 10),)")

    # Select end date: '2019/07/12'
    calendar.get_by_label("Friday, July 12, 2019").click()

    expect_markdown(
        app, "Value 5: (datetime.date(2019, 7, 10), datetime.date(2019, 7, 12))"
    )

    # --- Clicking the current start date starts the new range on it ---
    date_field.get_by_role("spinbutton").first.click()
    # Pressing the start anchors React Aria on the current end (July 12) until
    # the click ends, so this must not commit July 12.
    calendar.get_by_label(re.compile(r"Wednesday, July 10, 2019 selected$")).click()

    expect_markdown(app, "Value 5: (datetime.date(2019, 7, 10),)")

    # --- The start date survives a month change from the header picker ---
    # The picker renders outside the calendar, so focusing it makes React
    # Aria drop the anchor.
    month_trigger = calendar.get_by_role("button", name="month", exact=True)
    month_trigger.click()
    app.get_by_test_id("stDateInputHeaderPickerPopover").get_by_role(
        "option", name="August"
    ).click()
    expect(month_trigger).to_have_text("August")

    # The start stays anchored, so the hovered day may already read "selected".
    calendar.get_by_label(re.compile(r"Friday, August 2, 2019( selected)?$")).click()

    expect_markdown(
        app, "Value 5: (datetime.date(2019, 7, 10), datetime.date(2019, 8, 2))"
    )


def test_calls_callback_on_change(app: Page):
    """Test that it correctly calls the callback on change."""
    date_input_12_field = get_element_by_key(app, "date_input_12").get_by_test_id(
        "stDateInputField"
    )
    date_input_12_field.get_by_role("spinbutton").first.click()

    # Select '1970/01/02'
    calendar = app.get_by_test_id("stDateInputCalendar").get_by_label(
        "Friday, January 2, 1970"
    )
    expect(calendar).to_be_visible()
    calendar.click()
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "Value 12:", "1970-01-02")
    expect_prefixed_markdown(app, "Date Input Changed:", "True")

    # Change different date input to trigger delta path change
    first_date_field = get_date_input(app, "Single date").get_by_test_id(
        "stDateInputField"
    )
    type_date(first_date_field, "1971", "01", "03")
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "Value 1:", "1971-01-03")

    # Test if value is still correct after delta path change
    expect_prefixed_markdown(app, "Value 12:", "1970-01-02")
    expect_prefixed_markdown(app, "Date Input Changed:", "False")


def test_single_date_calendar_picker_rendering(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the single value calendar picker renders correctly via screenshots matching."""
    date_field = get_date_input(themed_app, "Single date").get_by_test_id(
        "stDateInputField"
    )
    date_field.get_by_role("spinbutton").first.click()
    calendar = themed_app.get_by_test_id("stDateInputCalendar").first
    # Wait for the calendar popup to be fully visible before taking screenshot
    expect(calendar).to_be_visible()
    assert_snapshot(
        calendar,
        name="st_date_input-single_date_calendar",
    )


def test_range_date_calendar_picker_rendering(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the range calendar picker renders correctly via screenshots matching."""
    date_field = get_date_input(themed_app, "Range, two dates").get_by_test_id(
        "stDateInputField"
    )
    date_field.get_by_role("spinbutton").first.click()
    calendar = themed_app.get_by_test_id("stDateInputCalendar").first
    # Wait for the calendar popup to be fully visible before taking screenshot
    expect(calendar).to_be_visible()
    assert_snapshot(
        calendar,
        name="st_date_input-range_two_dates_calendar",
    )


def test_today_indicator_in_calendar(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that today's date is visually marked in the calendar popover."""
    app.clock.set_fixed_time(datetime(2026, 3, 7, 12, 0, 0))
    app.reload()
    wait_for_app_loaded(app)

    date_field = get_date_input(app, "Empty value").get_by_test_id("stDateInputField")
    date_field.get_by_role("spinbutton").first.click()

    calendar = app.get_by_test_id("stDateInputCalendar")
    expect(calendar).to_be_visible()

    assert_snapshot(calendar, name="st_date_input-calendar_today_indicator")


def test_single_value_reverts_to_committed_if_calendar_closed_empty(app: Page):
    """Non-clearable widget reverts to last committed value when closed empty."""
    date_input = get_date_input(app, "Single date")
    date_field = date_input.get_by_test_id("stDateInputField")
    date_field.get_by_role("spinbutton").first.click()

    # Select '1970/01/02' — this becomes the committed value
    app.get_by_test_id("stDateInputCalendar").get_by_label(
        "Friday, January 2, 1970"
    ).click()

    expect_markdown(app, "Value 1: 1970-01-02")

    # Clear every segment via the keyboard without selecting a new date. The clear
    # button isn't used because a widget with a non-empty default isn't clearable.
    for segment in date_field.get_by_role("spinbutton").all():
        segment.click()
        # A handful of extra presses is a harmless no-op once the segment is
        # already empty; this just needs to cover the longest segment (year).
        for _ in range(4):
            segment.press("Backspace")

    # Click on the large markdown element at the end to close the popover and
    # submit the cleared value
    reset_focus(app)

    # Value reverts to last committed (1970-01-02), not the element default
    expect_markdown(app, "Value 1: 1970-01-02")


def test_range_is_empty_if_calendar_closed_empty(app: Page):
    """Test that range value is empty if calendar is closed empty."""
    date_field = get_date_input(app, "Range, two dates").get_by_test_id(
        "stDateInputField"
    )
    date_field.get_by_role("spinbutton").first.click()

    calendar = app.get_by_test_id("stDateInputCalendar")

    # Select start date: '2019/07/10'
    calendar.get_by_label("Wednesday, July 10, 2019").click()

    expect_markdown(app, "Value 5: (datetime.date(2019, 7, 10),)")

    # Select end date: '2019/07/12'
    calendar.get_by_label("Friday, July 12, 2019").click()

    expect_markdown(
        app, "Value 5: (datetime.date(2019, 7, 10), datetime.date(2019, 7, 12))"
    )

    # Clear every segment (both start and end fields) via the keyboard —
    # mirrors the single-mode revert-to-committed test — without selecting
    # a new date.
    for segment in date_field.get_by_role("spinbutton").all():
        segment.click()
        for _ in range(4):
            segment.press("Backspace")

    # Click on the large markdown element at the end to close the popover and
    # submit the cleared value
    reset_focus(app)

    # Range should be empty
    expect_markdown(app, "Value 5: ()")


def test_single_date_input_error_state(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the single date input error state works correctly."""
    # The first date input is set to 1970/01/01 by default, with min also set to 1970/01/01
    first_date_input = get_date_input(themed_app, "Single date")
    first_date_field = first_date_input.get_by_test_id("stDateInputField")

    # Set date to 1960/01/01, which is outside of the allowed min date.
    # commit=False: keep popover open so we can check real-time error feedback.
    type_date(first_date_field, "1960", "01", "01", commit=False)

    # Check that the value update is not committed
    expect_markdown(themed_app, "Value 1: 1970-01-01")

    # Press escape to exit calendar picker (reduce snapshot flakiness)
    themed_app.keyboard.press("Escape")

    # Check that the error icon is now shown in the date input
    error_icon = first_date_input.get_by_test_id("stTooltipErrorHoverTarget")
    expect(error_icon).to_be_visible()
    # Hover over the error tooltip target
    reset_hovering(themed_app)
    error_icon.hover()
    # Check that the expected error tooltip message is shown
    tooltip = themed_app.get_by_test_id("stTooltipErrorContent")
    expect(tooltip).to_have_text(
        "Error: Date set outside allowed range. Please select a date between 1970/01/01 and 1980/01/01.",
        use_inner_text=True,
    )

    # Snapshot test of date input in error state
    assert_snapshot(first_date_input, name="st_date_input-single_date_error")


def test_range_date_input_start_error_state(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the range date input error state works correctly."""
    # The fifth date input is set to 2019/07/06 - 2019/07/08 by default, with no explicit
    # min/max, so the auto-computed min is 2009/07/06 (10 years before start date) and the
    # auto-computed max is 2029/07/08 (10 years after end date)
    fifth_date_input = get_date_input(themed_app, "Range, two dates")
    date_field = fifth_date_input.get_by_test_id("stDateInputField")

    # Type date range 2008/07/06 - 2019/07/08 (start segments then end
    # segments, in DOM order), where the start date is outside the allowed
    # min value of the range
    type_date(date_field, "2008", "07", "06", "2019", "07", "08")
    # Press Escape to exit calendar picker (reduce snapshot flakiness)
    themed_app.keyboard.press("Escape")

    # Check that the error icon is now shown in the date input
    error_icon = fifth_date_input.get_by_test_id("stTooltipErrorHoverTarget")
    expect(error_icon).to_be_visible()
    # Hover over the error tooltip target
    reset_hovering(themed_app)
    error_icon.hover()
    # Check the error tooltip when the start date is below the allowed minimum
    tooltip = themed_app.get_by_test_id("stTooltipErrorContent")
    expect(tooltip).to_have_text(
        "Error: Date set outside allowed range. Please select a date on or after 2009/07/06.",
        use_inner_text=True,
    )

    # The committed value should be unchanged (invalid dates are not committed)
    expect_markdown(
        themed_app,
        "Value 5: (datetime.date(2019, 7, 6), datetime.date(2019, 7, 8))",
    )

    # Snapshot test of date input in error state
    assert_snapshot(fifth_date_input, name="st_date_input-range_date_input_error")


def test_range_date_input_end_error_state(themed_app: Page):
    """Test that the range date input error state works correctly."""
    # The fifth date input is set to 2019/07/06 - 2019/07/08 by default, with no explicit
    # min/max, so the auto-computed min is 2009/07/06 (10 years before start date) and the
    # auto-computed max is 2029/07/08 (10 years after end date)
    fifth_date_input = get_date_input(themed_app, "Range, two dates")
    date_field = fifth_date_input.get_by_test_id("stDateInputField")

    # Type date range 2019/07/06 - 2030/07/08 (start segments then end
    # segments, in DOM order), where the end date is outside the allowed
    # max value of the range
    type_date(date_field, "2019", "07", "06", "2030", "07", "08")
    # Press Escape to exit calendar picker (reduce snapshot flakiness)
    themed_app.keyboard.press("Escape")

    # Check that the error icon is now shown in the date input
    error_icon = fifth_date_input.get_by_test_id("stTooltipErrorHoverTarget")
    expect(error_icon).to_be_visible()
    # Hover over the error tooltip target
    reset_hovering(themed_app)
    error_icon.hover()
    # Check the error tooltip when the end date is above the allowed maximum
    tooltip = themed_app.get_by_test_id("stTooltipErrorContent")
    expect(tooltip).to_have_text(
        "Error: Date set outside allowed range. Please select a date on or before 2029/07/08.",
        use_inner_text=True,
    )

    # The committed value should be unchanged (invalid dates are not committed)
    expect_markdown(
        themed_app,
        "Value 5: (datetime.date(2019, 7, 6), datetime.date(2019, 7, 8))",
    )


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    check_top_level_class(app, "stDateInput")


def test_custom_css_class_via_key(app: Page):
    """Test that the element can have a custom css class via the key argument."""
    expect(get_element_by_key(app, "date_input_12")).to_be_visible()


def test_dynamic_date_input_props(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that the date input can be updated dynamically while keeping the state."""
    dynamic_date_input = get_element_by_key(app, "dynamic_date_input_with_key")
    expect(dynamic_date_input).to_be_visible()

    expect(dynamic_date_input).to_contain_text("Initial dynamic date input")
    expect_prefixed_markdown(app, "Initial date input value:", "2020-01-01")
    assert_snapshot(dynamic_date_input, name="st_date_input-dynamic_initial")

    # Check that the help tooltip is correct:
    expect_help_tooltip(app, dynamic_date_input, "initial help")

    # Type something and submit (select same date via typing)
    date_field = dynamic_date_input.get_by_test_id("stDateInputField")
    type_date(date_field, "2020", "01", "02")
    wait_for_app_run(app)
    expect(app.get_by_test_id("stDateInputCalendar")).not_to_be_visible()

    expect_prefixed_markdown(app, "Initial date input value:", "2020-01-02")

    # Click the toggle to update the date input props
    click_toggle(app, "Update date input props")

    # new date input is visible:
    expect(dynamic_date_input).to_contain_text("Updated dynamic date input")

    # Ensure the previously entered value remains visible (value is within new bounds)
    expect_prefixed_markdown(app, "Updated date input value:", "2020-01-02")

    # Use deterministic scroll positioning ('start') to avoid firefox subpixel
    # rendering inconsistency where the element height varies between 66 and 67
    # pixels depending on the fractional scroll offset.
    dynamic_date_input.evaluate(
        "el => el.scrollIntoView({block: 'start', behavior: 'instant'})"
    )
    reset_focus(app)
    assert_snapshot(dynamic_date_input, name="st_date_input-dynamic_updated")

    # Check that the help tooltip is correct:
    expect_help_tooltip(app, dynamic_date_input, "updated help")

    # Type something different and submit
    type_date(date_field, "2020", "01", "03")
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "Updated date input value:", "2020-01-03")

    # Test dynamic min/max behavior when bounds change:
    # Toggle back to initial bounds (2010-2030)
    click_toggle(app, "Update date input props")
    expect_prefixed_markdown(app, "Initial date input value:", "2020-01-03")

    # Set value to 2028/01/01 which is valid in initial bounds (2010-2030)
    type_date(date_field, "2028", "01", "01")
    wait_for_app_run(app)
    expect_prefixed_markdown(app, "Initial date input value:", "2028-01-01")

    # Toggle to updated bounds (2020-2025) - value 2028 is outside, should reset to default (2023-09-10)
    click_toggle(app, "Update date input props")
    expect_prefixed_markdown(app, "Updated date input value:", "2023-09-10")
    # Anti-regression: ensure the old out-of-bounds value is not retained
    expect(app.get_by_text("2028-01-01")).not_to_be_visible()


def test_quick_select_feature_visibility(app: Page):
    """Test that quick select is visible for range inputs and hidden for single inputs."""
    # Test range input — "Range, no date" has no explicit min, so the
    # auto-computed min falls back to 10 years before today, which is
    # always older than 2 years and enables quick select (see
    # enableQuickSelect in DateInput.tsx).
    range_date_input = get_date_input(app, "Range, no date")
    range_date_input.get_by_test_id("stDateInputField").get_by_role(
        "spinbutton"
    ).first.click()

    # Quick select should be visible for range inputs
    quick_select = app.get_by_role("button", name="Quick select a date range")
    expect(quick_select).to_be_visible()

    # Click "Past Week" and verify it commits the correct date range
    quick_select.click()
    app.get_by_role("option", name="Past Week").click()
    wait_for_app_run(app)

    today = date.today()
    past_week = today - timedelta(weeks=1)
    expected = (
        f"Value 3: (datetime.date({past_week.year}, {past_week.month}, {past_week.day}), "
        f"datetime.date({today.year}, {today.month}, {today.day}))"
    )
    expect_markdown(app, expected)

    # Close the calendar
    app.keyboard.press("Escape")

    # Test single date input
    single_date_field = get_date_input(app, "Single date").get_by_test_id(
        "stDateInputField"
    )
    single_date_field.get_by_role("spinbutton").first.click()

    # Quick select should not be visible for single date inputs
    expect(quick_select).not_to_be_visible()


# --- Query param binding tests ---


def test_date_input_query_param_default_cleared_from_url(page: Page, app_base_url: str):
    """Test that reverting a bound date_input to its default clears the URL param.

    Exercises the frontend shouldClearUrlParam / toStringPrimitive(Date) path
    that compares the current string array value against the Date[] default.
    """
    # Seed bound_date (default=2025-01-15) with a non-default value
    page.goto(build_app_url(app_base_url, query={"bound_date": "2025-06-20"}))
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "Bound date:", "2025-06-20")
    expect(page).to_have_url(re.compile(r"bound_date=2025-06-20"))

    # Change the date back to the default via the UI
    date_input = get_element_by_key(page, "bound_date")
    date_field = date_input.get_by_test_id("stDateInputField")
    type_date(date_field, "2025", "01", "15")
    wait_for_app_run(page)

    # Default value should be removed from the URL
    expect_prefixed_markdown(page, "Bound date:", "2025-01-15")
    expect(page).not_to_have_url(re.compile(r"[?&]bound_date="))


def test_date_input_query_param_seeding(page: Page, app_base_url: str):
    """Test that date input value can be seeded from URL query params using ISO format."""
    page.goto(build_app_url(app_base_url, query={"bound_date": "2025-06-20"}))
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "Bound date:", "2025-06-20")
    expect(page).to_have_url(re.compile(r"bound_date=2025-06-20"))


def test_date_input_query_param_clearable_empty(page: Page, app_base_url: str):
    """Test that a clearable date input (value=None) can be seeded as empty from URL."""
    page.goto(build_app_url(app_base_url, query={"bound_clearable_date": ""}))
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "Bound clearable date:", "None")


def test_date_input_query_param_invalid_reverts_to_default(
    page: Page, app_base_url: str
):
    """Test that an invalid URL value reverts to the default."""
    page.goto(build_app_url(app_base_url, query={"bound_date": "not-a-date"}))
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "Bound date:", "2025-01-15")
    expect(page).not_to_have_url(re.compile(r"[?&]bound_date="))


def test_date_input_query_param_range_seeding(page: Page, app_base_url: str):
    """Test that a date range can be seeded from repeated URL query params."""
    page.goto(
        build_app_url(
            app_base_url,
            query={"bound_range": ["2025-04-01", "2025-04-10"]},
        )
    )
    wait_for_app_loaded(page)

    expect_prefixed_markdown(
        page,
        "Bound range:",
        "(datetime.date(2025, 4, 1), datetime.date(2025, 4, 10))",
    )
    expect(page).to_have_url(re.compile(r"bound_range=2025-04-01"))
    expect(page).to_have_url(re.compile(r"bound_range=2025-04-10"))


def test_date_input_query_param_reversed_range_reverts_to_default(
    page: Page, app_base_url: str
):
    """A reversed URL range falls back to the default and is removed from the URL."""
    page.goto(
        build_app_url(
            app_base_url,
            query={"bound_range": ["2025-03-15", "2025-03-01"]},
        )
    )
    wait_for_app_loaded(page)

    expect_prefixed_markdown(
        page,
        "Bound range:",
        "(datetime.date(2025, 3, 1), datetime.date(2025, 3, 15))",
    )
    expect(page).not_to_have_url(re.compile(r"[?&]bound_range="))


def test_date_input_query_param_out_of_range_resets(page: Page, app_base_url: str):
    """Test that out-of-bounds dates revert to default."""
    page.goto(build_app_url(app_base_url, query={"bound_minmax_date": "2024-01-01"}))
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "Bound minmax:", "2025-06-15")
    expect(page).not_to_have_url(re.compile(r"[?&]bound_minmax_date="))


# --- Keyboard navigation (active calendar mode) tests ---


def test_single_date_active_calendar_keyboard_navigation(app: Page):
    """Test keyboard navigation for single date input active calendar mode (Alt+ArrowDown).

    Covers: passive mode has no dialog role, Alt+ArrowDown enters active mode,
    Tab cycles within the calendar, nested picker Escape closes only the picker,
    Escape returns focus to originating segment, date selection closes and returns focus.
    """
    date_input = get_date_input(app, "Single date")
    date_field = date_input.get_by_test_id("stDateInputField")
    first_segment = date_field.get_by_role("spinbutton").first
    second_segment = date_field.get_by_role("spinbutton").nth(1)

    # --- Passive mode: no dialog role ---
    first_segment.click()
    calendar = app.get_by_test_id("stDateInputCalendar")
    expect(calendar).to_be_visible()
    expect(calendar).not_to_have_attribute("role", "dialog")
    expect(calendar).not_to_have_attribute("aria-modal", "true")

    # --- Alt+ArrowDown enters active mode ---
    app.keyboard.press("Alt+ArrowDown")
    expect(calendar).to_have_attribute("role", "dialog")
    expect(calendar).to_have_attribute("aria-modal", "true")
    expect(calendar.locator(":focus")).to_have_attribute("role", "button")

    # --- Tab cycles within the calendar without closing ---
    for _ in range(6):
        app.keyboard.press("Tab")
        expect(calendar).to_be_visible()
    expect(calendar.locator(":focus")).to_be_visible()
    expect(calendar).to_have_attribute("role", "dialog")

    # --- Escape closes and returns focus to originating segment ---
    app.keyboard.press("Escape")
    expect(calendar).not_to_be_visible()
    expect(first_segment).to_be_focused()

    # --- Nested picker Escape closes only the picker ---
    first_segment.click()
    app.keyboard.press("Alt+ArrowDown")
    expect(calendar).to_be_visible()
    # Wait until keyboard focus has moved into the calendar grid.
    expect(calendar.locator(":focus")).to_be_visible()

    # Tab to the month picker trigger and activate it.
    # Note: prev-month button is disabled (min_value=1970-01-01, showing Jan 1970),
    # so the first focusable after the grid is the month picker trigger.
    app.keyboard.press("Tab")
    month_trigger = calendar.get_by_role("button", name="month", exact=True)
    expect(month_trigger).to_be_focused()
    app.keyboard.press("Enter")
    picker_popover = app.get_by_test_id("stDateInputHeaderPickerPopover")
    expect(picker_popover).to_be_visible()

    # Escape should close only the picker, not the outer calendar
    app.keyboard.press("Escape")
    expect(picker_popover).not_to_be_visible()
    expect(calendar).to_be_visible()
    expect(calendar).to_have_attribute("role", "dialog")

    # Close to reset state
    app.keyboard.press("Escape")
    expect(calendar).not_to_be_visible()

    # --- Date selection closes calendar and returns focus ---
    second_segment.click()
    app.keyboard.press("Alt+ArrowDown")
    expect(calendar).to_be_visible()
    # Wait until keyboard focus has moved into the calendar grid.
    expect(calendar.locator(":focus")).to_be_visible()

    # Navigate to a different date and select it with Enter.
    # Wait until React Aria has moved calendar focus to January 2 before Enter.
    # Without this, Enter can fire before the internal focus state updates.
    app.keyboard.press("ArrowRight")
    expect(calendar.locator("td [data-focused]")).to_have_text("2")
    app.keyboard.press("Enter")

    expect(calendar).not_to_be_visible()
    expect(second_segment).to_be_focused()
    wait_for_app_run(app)
    expect_markdown(app, "Value 1: 1970-01-02")


def test_range_date_active_calendar_keyboard_navigation(app: Page):
    """Test keyboard navigation for range date input active calendar mode (Alt+ArrowDown).

    Covers: Alt+ArrowDown enters active mode from start field,
    Escape returns focus to the originating segment (last segment of end field).
    """
    date_input = get_date_input(app, "Range, two dates")
    date_field = date_input.get_by_test_id("stDateInputField")

    # --- Alt+ArrowDown from start field enters active mode ---
    date_field.get_by_role("spinbutton").first.click()
    app.keyboard.press("Alt+ArrowDown")

    calendar = app.get_by_test_id("stDateInputCalendar")
    expect(calendar).to_be_visible()
    expect(calendar).to_have_attribute("role", "dialog")
    expect(calendar).to_have_attribute("aria-modal", "true")
    expect(calendar.locator(":focus")).to_have_attribute("role", "button")

    # Close to reset
    app.keyboard.press("Escape")
    expect(calendar).not_to_be_visible()

    # --- Alt+ArrowDown from last segment of end field, Escape returns there ---
    last_segment = date_field.get_by_role("spinbutton").last
    last_segment.click()
    app.keyboard.press("Alt+ArrowDown")
    expect(calendar).to_be_visible()

    app.keyboard.press("Escape")
    expect(calendar).not_to_be_visible()
    expect(last_segment).to_be_focused()


def test_year_picker_does_not_revert_month(app: Page):
    """Changing the year after changing the month must not revert the month."""
    # "Single datetime" starts at July 6, 2019
    date_input = get_date_input(app, "Single datetime")
    date_field = date_input.get_by_test_id("stDateInputField")
    date_field.get_by_role("spinbutton").first.click()

    calendar = app.get_by_test_id("stDateInputCalendar")
    expect(calendar).to_be_visible()

    # --- Change month from July to March ---
    month_trigger = calendar.get_by_role("button", name="month", exact=True)
    expect(month_trigger).to_have_text("July")
    month_trigger.click()

    picker_popover = app.get_by_test_id("stDateInputHeaderPickerPopover")
    expect(picker_popover).to_be_visible()
    picker_popover.get_by_role("option", name="March").click()

    # Verify month changed
    expect(month_trigger).to_have_text("March")

    # --- Now change the year ---
    year_trigger = calendar.get_by_role("button", name="year", exact=True)
    expect(year_trigger).to_have_text("2019")
    year_trigger.click()

    year_popover = app.get_by_test_id("stDateInputHeaderPickerPopover")
    expect(year_popover).to_be_visible()
    year_popover.get_by_role("option", name="2011").click()

    # --- The month must still be March, NOT reverted to July ---
    expect(month_trigger).to_have_text("March")
    expect(year_trigger).to_have_text("2011")

    # Select a date to commit and verify the output has the correct month
    calendar.get_by_label(re.compile(r"March 6, 2011")).click()
    wait_for_app_run(app)
    expect_markdown(app, "Value 2: 2011-03-06")


def test_calendar_header_with_year_crossing_bounds(app: Page):
    """Exercises the calendar header when the bounds cross a year boundary.

    With `max_value`'s month/day preceding `min_value`'s:

    - the year dropdown offers both years,
    - the header year matches the grid,
    - picking the earlier year clamps into range,
    - disabled month options are visibly distinct from selectable ones,
    - range mode behaves the same.

    Regression test for GitHub issue #16686.
    """
    date_field = get_date_input(app, "Year-crossing single").get_by_test_id(
        "stDateInputField"
    )
    date_field.get_by_role("spinbutton").first.click()

    calendar = app.get_by_test_id("stDateInputCalendar")
    expect(calendar).to_be_visible()

    # The grid opens on February 2025, so the header must agree.
    expect(calendar.get_by_role("button", name="month", exact=True)).to_have_text(
        "February"
    )
    year_trigger = calendar.get_by_role("button", name="year", exact=True)
    expect(year_trigger).to_have_text("2025")

    year_trigger.click()
    year_popover = app.get_by_test_id("stDateInputHeaderPickerPopover")
    expect(year_popover).to_be_visible()
    expect(year_popover.get_by_role("option")).to_have_text(["2024", "2025"])

    # 2024 is reachable. February 2024 precedes `min_value`, so the calendar
    # clamps to the earliest allowed month instead of leaving the valid range.
    year_popover.get_by_role("option", name="2024").click()
    expect(year_trigger).to_have_text("2024")
    expect(calendar.get_by_role("button", name="month", exact=True)).to_have_text(
        "August"
    )
    # --- Months with no reachable day are offered but not selectable ---
    # Selecting a year closes the picker but leaves the calendar open, now on
    # August 2024: August is in range, January-July 2024 are not.
    calendar.get_by_role("button", name="month", exact=True).click()
    month_popover = app.get_by_test_id("stDateInputHeaderPickerPopover")
    expect(month_popover).to_be_visible()
    expect(month_popover.get_by_role("option", name="August")).not_to_have_attribute(
        "aria-disabled", "true"
    )
    expect(month_popover.get_by_role("option", name="January")).to_have_attribute(
        "aria-disabled", "true"
    )

    # The state has to be visible, not just announced: an unselectable month
    # that looks identical to a selectable one reads as a dead click target. The
    # cursor and the fade come from the same rule, so asserting the cursor is
    # enough to prove it matched. December rather than August is the enabled
    # sample, because August is selected and would bring its own styling.
    expect(month_popover.get_by_role("option", name="January")).to_have_css(
        "cursor", "not-allowed"
    )
    expect(month_popover.get_by_role("option", name="December")).to_have_css(
        "cursor", "pointer"
    )

    # Assert each dismissal: if the first Escape missed the picker, the calendar
    # would stay open and the range half below would match two calendars.
    app.keyboard.press("Escape")
    expect(month_popover).not_to_be_attached()
    expect(calendar).to_be_visible()

    app.keyboard.press("Escape")
    expect(calendar).not_to_be_attached()

    # --- Range mode reads a different calendar state, so re-check it there ---
    range_field = get_date_input(app, "Year-crossing range").get_by_test_id(
        "stDateInputField"
    )
    range_field.get_by_role("spinbutton").first.click()

    range_calendar = app.get_by_test_id("stDateInputCalendar")
    expect(range_calendar).to_be_visible()

    range_year_trigger = range_calendar.get_by_role("button", name="year", exact=True)
    expect(range_year_trigger).to_have_text("2025")

    range_year_trigger.click()
    range_year_popover = app.get_by_test_id("stDateInputHeaderPickerPopover")
    expect(range_year_popover).to_be_visible()
    expect(range_year_popover.get_by_role("option")).to_have_text(["2024", "2025"])


def test_range_date_input_whole_range_paste(app: Page):
    """Pasting a full start-end string into the start or end date field commits both dates."""
    date_input = get_date_input(app, "Range, no date")
    date_field = date_input.get_by_test_id("stDateInputField")
    spinbuttons = date_field.get_by_role("spinbutton")
    start_year = spinbuttons.nth(0)
    start_month = spinbuttons.nth(1)
    start_day = spinbuttons.nth(2)
    end_year = spinbuttons.nth(3)
    end_month = spinbuttons.nth(4)
    end_day = spinbuttons.nth(5)
    start_year.click()

    paste_into(start_year, "2024/03/06 \u2013 2024/03/08")
    wait_for_app_run(app)
    expect_markdown(
        app,
        "Value 3: (datetime.date(2024, 3, 6), datetime.date(2024, 3, 8))",
    )
    expect(start_year).to_have_text("2024")
    expect(start_month).to_have_text("03")
    expect(start_day).to_have_text("06")
    expect(end_year).to_have_text("2024")
    expect(end_month).to_have_text("03")
    expect(end_day).to_have_text("08")

    paste_into(start_year, "2024/03/06 \u2013 not-a-date")
    wait_for_app_run(app)
    expect_markdown(
        app,
        "Value 3: (datetime.date(2024, 3, 6), datetime.date(2024, 3, 8))",
    )
    expect(start_year).to_have_text("2024")
    expect(start_month).to_have_text("03")
    expect(start_day).to_have_text("06")

    end_year.click()
    paste_into(end_year, "2025/01/01 \u2013 2025/01/31")
    wait_for_app_run(app)
    expect_markdown(
        app,
        "Value 3: (datetime.date(2025, 1, 1), datetime.date(2025, 1, 31))",
    )
    expect(start_year).to_have_text("2025")
    expect(start_month).to_have_text("01")
    expect(start_day).to_have_text("01")
    expect(end_year).to_have_text("2025")
    expect(end_month).to_have_text("01")
    expect(end_day).to_have_text("31")


def test_date_input_copy_uses_widget_format(app: Page):
    """Copy from any segment yields the displayed value in the widget's format."""
    single_segments = (
        get_date_input(app, "Single date with format")
        .get_by_test_id("stDateInputField")
        .get_by_role("spinbutton")
    )
    assert copy_from(single_segments.first) == "01-01-1970"

    range_segments = (
        get_date_input(app, "Range, two dates with format")
        .get_by_test_id("stDateInputField")
        .get_by_role("spinbutton")
    )
    expected_range = "07/06/2019 \u2013 07/08/2019"
    assert copy_from(range_segments.first) == expected_range
    assert copy_from(range_segments.last) == expected_range

    # An empty field keeps the browser's default copy behavior.
    empty_segments = (
        get_date_input(app, "Range, no date")
        .get_by_test_id("stDateInputField")
        .get_by_role("spinbutton")
    )
    assert copy_from(empty_segments.first) is None


def test_date_input_click_outside_segments_focuses_a_segment(app: Page):
    """Clicking the separator or the field padding focuses a segment so copy and
    paste work from there.
    """
    range_field = get_date_input(app, "Range, two dates").get_by_test_id(
        "stDateInputField"
    )
    range_segments = range_field.get_by_role("spinbutton")
    focused = range_field.locator(":focus")

    # The en dash sits between the start and end dates.
    range_field.get_by_text("\u2013", exact=True).click()
    expect(focused).to_have_attribute("role", "spinbutton")
    assert copy_from(focused) == "2019/07/06 \u2013 2019/07/08"

    # The left padding belongs to the start date and the right edge to the end
    # date.
    range_field.click(position={"x": 3, "y": 10})
    expect(range_segments.first).to_be_focused()
    box = range_field.bounding_box()
    assert box is not None
    range_field.click(position={"x": box["width"] - 3, "y": 10})
    expect(range_segments.last).to_be_focused()

    single_field = get_date_input(app, "Single date with format").get_by_test_id(
        "stDateInputField"
    )
    single_box = single_field.bounding_box()
    assert single_box is not None
    single_field.click(position={"x": single_box["width"] - 3, "y": 10})
    expect(single_field.locator(":focus")).to_have_attribute("role", "spinbutton")


def test_range_date_input_copied_range_pastes_into_end_field(app: Page):
    """A range copied from one date input can be pasted into another one."""
    source = get_date_input(app, "Range, two dates").get_by_test_id("stDateInputField")
    copied = copy_from(source.get_by_role("spinbutton").first)
    assert copied == "2019/07/06 \u2013 2019/07/08"

    target = get_date_input(app, "Range, no date").get_by_test_id("stDateInputField")
    target_end_day = target.get_by_role("spinbutton").last
    target_end_day.click()
    paste_into(target_end_day, copied)
    wait_for_app_run(app)

    expect_markdown(
        app, "Value 3: (datetime.date(2019, 7, 6), datetime.date(2019, 7, 8))"
    )


def test_date_input_on_change_ignore(app: Page):
    """Test that on_change='ignore' suppresses rerun, updates bound query params
    on commit, and sends the buffered value on the next rerun.
    """
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_prefixed_markdown(app, "Ignore date value:", "2025-01-15")
    # Default is omitted from the URL.
    expect(app).not_to_have_url(re.compile(r"[?&]ignore_date="))

    date_field = get_date_input(app, "Ignore change date input").get_by_test_id(
        "stDateInputField"
    )

    # Typing without committing must not update the URL or Python.
    type_date(date_field, "2025", "02", "01", commit=False)
    wait_for_app_run(app)
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_prefixed_markdown(app, "Ignore date value:", "2025-01-15")
    expect(app).not_to_have_url(re.compile(r"[?&]ignore_date="))

    # Escape commits the buffered value without a rerun, and updates the URL.
    app.keyboard.press("Escape")
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 2", exact=True)).not_to_be_visible()
    expect_prefixed_markdown(app, "Ignore date value:", "2025-01-15")
    expect(app).to_have_url(re.compile(r"[?&]ignore_date=2025-02-01"))
    spinbuttons = date_field.get_by_role("spinbutton")
    expect(spinbuttons.nth(0)).to_have_text("2025")
    expect(spinbuttons.nth(1)).to_have_text("02")
    expect(spinbuttons.nth(2)).to_have_text("01")

    # A later rerun should send the buffered value.
    app.get_by_role("button", name="Apply ignore date", exact=True).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 2", exact=True)).to_be_visible()
    expect(app.get_by_text("Ignore date value: 2025-02-01", exact=True)).to_be_visible()
    expect(
        app.get_by_text("Applied ignore date value: 2025-02-01", exact=True)
    ).to_be_visible()

    # Type-then-click: Apply lives in the sidebar so the calendar overlay cannot
    # intercept it. Blur/close commits the dirty value, then the button reruns.
    type_date(date_field, "2025", "02", "10", commit=False)
    app.get_by_role("button", name="Apply ignore date", exact=True).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()
    expect(app.get_by_text("Ignore date value: 2025-02-10", exact=True)).to_be_visible()
    expect(
        app.get_by_text("Applied ignore date value: 2025-02-10", exact=True)
    ).to_be_visible()
    expect(app).to_have_url(re.compile(r"[?&]ignore_date=2025-02-10"))

    # Calendar selection commits immediately without a rerun, and updates the URL.
    date_field.get_by_role("spinbutton").first.click()
    app.get_by_test_id("stDateInputCalendar").get_by_label(
        "Thursday, February 20, 2025"
    ).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 4", exact=True)).not_to_be_visible()
    expect(app.get_by_text("Ignore date value: 2025-02-10", exact=True)).to_be_visible()
    expect(app).to_have_url(re.compile(r"[?&]ignore_date=2025-02-20"))
    expect(spinbuttons.nth(0)).to_have_text("2025")
    expect(spinbuttons.nth(1)).to_have_text("02")
    expect(spinbuttons.nth(2)).to_have_text("20")

    # Paste commits immediately without a rerun, and updates the URL.
    date_field.get_by_role("spinbutton").first.click()
    paste_into(date_field.get_by_role("spinbutton").first, "2025/03/05")
    wait_for_app_run(app)
    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 4", exact=True)).not_to_be_visible()
    expect(app.get_by_text("Ignore date value: 2025-02-10", exact=True)).to_be_visible()
    expect(app).to_have_url(re.compile(r"[?&]ignore_date=2025-03-05"))
    expect(spinbuttons.nth(0)).to_have_text("2025")
    expect(spinbuttons.nth(1)).to_have_text("03")
    expect(spinbuttons.nth(2)).to_have_text("05")

    # Bound ignore-mode values persist across reload via the URL.
    app.reload()
    wait_for_app_loaded(app)
    expect_prefixed_markdown(app, "Ignore date value:", "2025-03-05")
    spinbuttons = date_field.get_by_role("spinbutton")
    expect(spinbuttons.nth(0)).to_have_text("2025")
    expect(spinbuttons.nth(1)).to_have_text("03")
    expect(spinbuttons.nth(2)).to_have_text("05")


def test_date_input_required_blocks_empty_commits_and_form_submits(app: Page):
    """Verify required date inputs block empty form submissions and commits
    while preserving hidden-label accessibility.
    """
    date_widget = get_element_by_key(app, "required_date")
    range_widget = get_element_by_key(app, "required_range")
    date_field = date_widget.get_by_test_id("stDateInputField")

    expect_markdown(app, "required form submitted: False")
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(date_widget.get_by_test_id("stDateInputError")).not_to_be_visible()
    expect(date_field).to_have_attribute("aria-required", "true")
    expect(date_widget.get_by_test_id("stWidgetLabelRequired")).to_be_visible()

    submit_button = app.get_by_role(
        "button", name="Submit required date input form", exact=True
    )
    submit_button.click()
    expect(date_widget.get_by_test_id("stDateInputError")).to_be_visible()
    expect(range_widget.get_by_test_id("stDateInputError")).to_be_visible()
    expect(date_widget.get_by_role("alert")).to_have_text("This field is required.")
    expect(range_widget.get_by_role("alert")).to_have_text("This field is required.")
    expect_markdown(app, "required form submitted: False")
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 2", exact=True)).not_to_be_visible()

    type_date(date_field, "2020", "01", "02")
    submit_button.click()
    expect(date_widget.get_by_test_id("stDateInputError")).not_to_be_visible()
    expect(range_widget.get_by_test_id("stDateInputError")).to_be_visible()
    expect_markdown(app, "required form submitted: False")
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 2", exact=True)).not_to_be_visible()

    range_field = range_widget.get_by_test_id("stDateInputField")
    type_date(range_field, "2020", "01", "01", "2020", "01", "07")
    submit_button.click()
    wait_for_app_run(app)

    expect_markdown(app, "required form submitted: True")
    expect_markdown(app, "required date: 2020-01-02")
    expect_markdown(
        app, "required range: (datetime.date(2020, 1, 1), datetime.date(2020, 1, 7))"
    )
    expect(app.get_by_text("Runs: 2", exact=True)).to_be_visible()
    expect(date_widget.get_by_test_id("stDateInputError")).not_to_be_visible()
    expect(range_widget.get_by_test_id("stDateInputError")).not_to_be_visible()

    standalone_widget = get_element_by_key(app, "required_standalone")
    standalone_field = standalone_widget.get_by_test_id("stDateInputField")
    type_date(standalone_field, "2020", "02", "06")
    wait_for_app_run(app)
    expect_markdown(app, "required standalone: 2020-02-06")
    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()
    expect(standalone_widget.get_by_test_id("stDateInputClearButton")).to_have_count(0)

    clear_date_segments(standalone_field)
    expect(standalone_widget.get_by_test_id("stDateInputError")).to_be_visible()
    expect(standalone_widget.get_by_role("alert")).to_have_text(
        "This field is required."
    )
    expect_markdown(app, "required standalone: 2020-02-06")
    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 4", exact=True)).not_to_be_visible()

    type_date(standalone_field, "2020", "03", "01")
    wait_for_app_run(app)
    expect_markdown(app, "required standalone: 2020-03-01")
    expect(app.get_by_text("Runs: 4", exact=True)).to_be_visible()
    expect(standalone_widget.get_by_test_id("stDateInputError")).not_to_be_visible()

    range_standalone_widget = get_element_by_key(app, "required_standalone_range")
    range_standalone_widget.scroll_into_view_if_needed()
    range_standalone_field = range_standalone_widget.get_by_test_id("stDateInputField")
    type_date(range_standalone_field, "2020", "01", "01", "2020", "01", "10")
    # Escape-only still races React Aria in Linux Playwright; blur is the
    # dedicated fallback that commits the painted complete range.
    app.get_by_test_id("stApp").click(position={"x": 0, "y": 0})
    wait_for_app_run(app)
    expect_markdown(
        app,
        "required standalone range: (datetime.date(2020, 1, 1), datetime.date(2020, 1, 10))",
    )
    expect(app.get_by_text("Runs: 5", exact=True)).to_be_visible()
    expect(
        range_standalone_widget.get_by_test_id("stDateInputError")
    ).not_to_be_visible()

    hidden_widget = get_element_by_key(app, "required_hidden")
    expect(hidden_widget.get_by_test_id("stDateInputField")).to_have_attribute(
        "aria-required", "true"
    )
    expect(hidden_widget.get_by_test_id("stWidgetLabelRequired")).to_have_count(0)


def test_date_input_required_marker_and_error_rendering(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Snapshot the required marker and the required error state."""
    widget = get_element_by_key(themed_app, "required_standalone")
    expect(widget.get_by_test_id("stWidgetLabelRequired")).to_be_visible()
    assert_snapshot(widget, name="st_date_input-required_marker")

    field = widget.get_by_test_id("stDateInputField")
    type_date(field, "2020", "02", "06")
    wait_for_app_run(themed_app)
    clear_date_segments(field)
    expect(widget.get_by_test_id("stDateInputError")).to_be_visible()
    assert_snapshot(widget, name="st_date_input-required_error")


def test_unavailable_dates_calendar_picker_rendering(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Open calendar shows strike-through unavailable weekends (light and dark)."""
    date_input = get_element_by_key(themed_app, "weekdays_only")
    date_input.get_by_test_id("stDateInputCalendarButton").click()
    calendar = themed_app.get_by_test_id("stDateInputCalendar")
    expect(calendar).to_be_visible()
    # Confirm unavailable styling is present before snapshotting.
    expect(
        calendar.get_by_role("button", name=re.compile(r"Saturday, March 9"))
    ).to_have_attribute("data-unavailable", "true")
    assert_snapshot(
        calendar,
        name="st_date_input-unavailable_dates_calendar",
    )


def test_unavailable_range_calendar_picker_rendering(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Range calendar shows a selected span that gaps across unavailable weekends."""
    date_input = get_element_by_key(themed_app, "weekdays_only_range")
    date_input.get_by_test_id("stDateInputCalendarButton").click()
    calendar = themed_app.get_by_test_id("stDateInputCalendar")
    expect(calendar).to_be_visible()
    # Snapshot only the day grid: the quick-select row depends on today's date
    # relative to min/max, so including it would make the image change over time.
    calendar_grid = calendar.get_by_role("grid")
    expect(calendar_grid).to_be_visible()
    # The Friday-to-Monday selection's highlight band skips the unavailable weekend.
    expect(
        calendar_grid.get_by_role("button", name=re.compile(r"Saturday, March 9"))
    ).to_have_attribute("data-unavailable", "true")
    expect(
        calendar_grid.get_by_role(
            "button",
            name=re.compile(r"Friday, March 8, 2024 selected"),
        )
    ).to_be_visible()
    assert_snapshot(
        calendar_grid,
        name="st_date_input-unavailable_range_calendar",
    )


def test_unavailable_weekend_not_selectable(app: Page):
    """Weekends marked unavailable cannot be selected from the calendar."""
    date_input = get_element_by_key(app, "weekdays_only")
    date_input.get_by_test_id("stDateInputCalendarButton").click()
    calendar = app.get_by_test_id("stDateInputCalendar")
    saturday = calendar.get_by_role("button", name=re.compile(r"Saturday, March 9"))
    expect(saturday).to_have_attribute("aria-disabled", "true")
    saturday.click(force=True)
    # Selecting a date closes the popover; an ignored unavailable click must
    # leave it open. Checking markdown alone can race before a bad commit.
    expect(calendar).to_be_visible()
    expect_markdown(app, "Value weekdays only: 2024-03-08")

    # Keyboard path: arrow from Friday onto Saturday, then Enter; value stays.
    friday = calendar.get_by_role("button", name=re.compile(r"Friday, March 8"))
    friday.focus()
    app.keyboard.press("ArrowRight")
    expect(saturday).to_be_focused()
    app.keyboard.press("Enter")
    expect(calendar).to_be_visible()
    expect_markdown(app, "Value weekdays only: 2024-03-08")

    monday = calendar.get_by_role("button", name=re.compile(r"Monday, March 11"))
    monday.click()
    wait_for_app_run(app)
    expect_markdown(app, "Value weekdays only: 2024-03-11")


def test_unavailable_range_endpoint_not_selectable(app: Page):
    """Range mode rejects unavailable endpoints but allows spanning weekends."""
    date_input = get_element_by_key(app, "weekdays_only_range")
    date_input.get_by_test_id("stDateInputCalendarButton").click()
    calendar = app.get_by_test_id("stDateInputCalendar")
    saturday = calendar.get_by_role("button", name=re.compile(r"Saturday, March 9"))
    expect(saturday).to_have_attribute("data-unavailable", "true")
    friday_selected = calendar.get_by_role(
        "button",
        name=re.compile(r"Friday, March 8, 2024 selected"),
    )
    saturday.click(force=True)
    # Selecting a date closes the popover; an ignored unavailable click must
    # leave it open. Assert selection state sync (not only markdown) so a bad
    # commit cannot race past expect_markdown.
    expect(calendar).to_be_visible()
    expect(friday_selected).to_be_visible()
    expect(
        calendar.get_by_role(
            "button",
            name=re.compile(r"Saturday, March 9, 2024 selected"),
        )
    ).to_have_count(0)
    expect_markdown(
        app,
        "Value weekdays only range: (datetime.date(2024, 3, 8), datetime.date(2024, 3, 11))",
    )

    saturday.focus()
    app.keyboard.press("Enter")
    expect(calendar).to_be_visible()
    expect(friday_selected).to_be_visible()
    expect(
        calendar.get_by_role(
            "button",
            name=re.compile(r"Saturday, March 9, 2024 selected"),
        )
    ).to_have_count(0)
    expect_markdown(
        app,
        "Value weekdays only range: (datetime.date(2024, 3, 8), datetime.date(2024, 3, 11))",
    )

    # Only the start cell's label ends in "2024 selected", so this regex skips
    # the end cell.
    friday = friday_selected
    friday.click()
    wait_for_app_run(app)
    expect_markdown(app, "Value weekdays only range: (datetime.date(2024, 3, 8),)")

    monday = calendar.get_by_role(
        "button",
        name=re.compile(r"Monday, March 11, 2024"),
    )
    monday.click()
    wait_for_app_run(app)
    expect_markdown(
        app,
        "Value weekdays only range: (datetime.date(2024, 3, 8), datetime.date(2024, 3, 11))",
    )


def _open_calendar_via_segment(date_input: Locator) -> None:
    date_input.get_by_test_id("stDateInputField").get_by_role(
        "spinbutton"
    ).first.click()
    expect(date_input.page.get_by_test_id("stDateInputCalendar")).to_be_visible()


def test_custom_quick_select_single_commits_and_keeps_calendar_open(app: Page):
    """A custom single-date preset commits the value and closes only the list."""
    date_input = get_element_by_key(app, "custom_quick_select_single")
    _open_calendar_via_segment(date_input)

    quick_select = app.get_by_role("button", name="Quick select a date", exact=True)
    expect(quick_select).to_have_text("Select...")
    quick_select.click()
    expect(app.get_by_role("option")).to_have_text(
        ["Yesterday", "Next Friday", "Next Saturday", "Last year"]
    )
    app.get_by_role("option", name="Next Friday").click()
    wait_for_app_run(app)

    expect_markdown(app, "Value custom quick select single: 2024-03-15")
    expect(app.get_by_role("option")).to_have_count(0)
    expect(app.get_by_test_id("stDateInputCalendar")).to_be_visible()
    expect(
        app.get_by_role("button", name="Quick select a date", exact=True)
    ).to_have_text("Next Friday")


def test_custom_quick_select_single_disables_unselectable_presets(app: Page):
    """Presets on an unavailable day or outside min/max are disabled, not hidden."""
    date_input = get_element_by_key(app, "custom_quick_select_single")
    _open_calendar_via_segment(date_input)
    app.get_by_role("button", name="Quick select a date", exact=True).click()

    for name in ("Next Saturday", "Last year"):
        option = app.get_by_role("option", name=name)
        expect(option).to_have_attribute("aria-disabled", "true")
        option.click(force=True)
        # A committed preset would close the list, so the option staying
        # visible shows the click was ignored.
        expect(option).to_be_visible()
    expect_markdown(app, "Value custom quick select single: 2024-03-13")
    expect(app.get_by_role("option", name="Yesterday")).not_to_have_attribute(
        "aria-disabled", "true"
    )


def test_custom_quick_select_range_commits_and_keeps_calendar_open(app: Page):
    """A custom range preset commits both dates and leaves the calendar open."""
    date_input = get_element_by_key(app, "custom_quick_select_range")
    _open_calendar_via_segment(date_input)

    app.get_by_role("button", name="Quick select a date range").click()
    # Custom presets replace Streamlit's built-in ones.
    expect(app.get_by_role("option")).to_have_text(
        ["Next week", "Friday to Monday", "Through Saturday", "Reversed"]
    )
    app.get_by_role("option", name="Next week").click()
    wait_for_app_run(app)

    expect_markdown(
        app,
        "Value custom quick select range: "
        "(datetime.date(2024, 3, 11), datetime.date(2024, 3, 15))",
    )
    expect(app.get_by_test_id("stDateInputCalendar")).to_be_visible()


def test_custom_quick_select_range_disables_unselectable_endpoints(app: Page):
    """Unavailable endpoints and inverted ranges are disabled; interior gaps are not."""
    date_input = get_element_by_key(app, "custom_quick_select_range")
    _open_calendar_via_segment(date_input)
    app.get_by_role("button", name="Quick select a date range").click()

    for name in ("Through Saturday", "Reversed"):
        expect(app.get_by_role("option", name=name)).to_have_attribute(
            "aria-disabled", "true"
        )
    # Friday to Monday spans a disabled weekend but both endpoints are available.
    friday_to_monday = app.get_by_role("option", name="Friday to Monday")
    expect(friday_to_monday).not_to_have_attribute("aria-disabled", "true")
    friday_to_monday.click()
    wait_for_app_run(app)
    expect_markdown(
        app,
        "Value custom quick select range: "
        "(datetime.date(2024, 3, 8), datetime.date(2024, 3, 11))",
    )


def test_quick_select_options_false_hides_range_quick_select(app: Page):
    """quick_select_options=False hides the control the default rule would show."""
    date_input = get_element_by_key(app, "hidden_quick_select_range")
    _open_calendar_via_segment(date_input)
    expect(app.get_by_role("button", name="Quick select a date range")).to_have_count(0)


def test_custom_quick_select_in_form_commits_on_submit(app: Page):
    """Inside a form, choosing a preset is buffered until the form is submitted."""
    date_input = get_element_by_key(app, "custom_quick_select_form")
    _open_calendar_via_segment(date_input)
    app.get_by_role("button", name="Quick select a date", exact=True).click()
    app.get_by_role("option", name="Pick March 12").click()

    expect(date_input.get_by_test_id("stDateInputField")).to_contain_text("2024/03/12")
    expect_markdown(app, "Value custom quick select form: None")

    app.get_by_role("button", name="Submit quick select form").click()
    wait_for_app_run(app)
    expect_markdown(app, "Value custom quick select form: 2024-03-12")


def test_long_quick_select_label_stays_within_a_narrow_viewport(app: Page):
    """A long preset label is truncated in the trigger and wraps in the list."""
    app.set_viewport_size({"width": 390, "height": 800})
    date_input = get_element_by_key(app, "long_label_quick_select")
    _open_calendar_via_segment(date_input)
    calendar = app.get_by_test_id("stDateInputCalendar")
    quick_select = app.get_by_role("button", name="Quick select a date", exact=True)
    calendar_box = calendar.bounding_box()
    assert calendar_box is not None

    quick_select.click()
    long_option = app.get_by_role("option", name="Supercalifragilistic")
    expect(long_option).to_be_visible()
    # The list is capped to the viewport, so the page doesn't gain a horizontal
    # scrollbar and the popover stays open instead of being dismissed.
    list_box = app.get_by_role("listbox", name="Quick select a date")
    box = list_box.bounding_box()
    assert box is not None
    assert box["x"] >= 0
    assert box["x"] + box["width"] <= 390
    assert app.evaluate("document.documentElement.scrollWidth") <= 390

    long_option.click()
    wait_for_app_run(app)
    expect(list_box).not_to_be_visible()
    expect(calendar).to_be_visible()
    # The selected label is truncated, so the calendar keeps its width.
    expect(quick_select).to_contain_text("Supercalifragilistic")
    new_calendar_box = calendar.bounding_box()
    assert new_calendar_box is not None
    assert new_calendar_box["width"] == calendar_box["width"]
    expect(quick_select.locator("span")).to_have_attribute(
        "title", "Supercalifragilisticexpialidocious_unbroken_label_without_any_spaces"
    )


def test_custom_quick_select_tab_closes_list_and_focuses_trigger(app: Page):
    """Tab inside the open preset list closes it and moves focus to the trigger."""
    for key, trigger_name in (
        ("custom_quick_select_single", "Quick select a date"),
        ("custom_quick_select_range", "Quick select a date range"),
    ):
        date_input = get_element_by_key(app, key)
        _open_calendar_via_segment(date_input)
        trigger = app.get_by_role("button", name=trigger_name, exact=True)
        trigger.click()
        listbox = app.get_by_role("listbox", name=trigger_name)
        expect(listbox).to_be_focused()

        app.keyboard.press("Tab")

        expect(listbox).not_to_be_visible()
        expect(trigger).to_have_attribute("aria-expanded", "false")
        expect(trigger).to_be_focused()
        expect(app.get_by_test_id("stDateInputCalendar")).to_be_visible()
        app.keyboard.press("Escape")
        expect(app.get_by_test_id("stDateInputCalendar")).not_to_be_visible()


def test_date_input_resets_held_range_on_switch_to_single(app: Page) -> None:
    """A keyed input that switches to a single date drops its range and stays usable."""
    date_input = get_element_by_key(app, "switched_mode_date")
    spinbuttons = date_input.get_by_role("spinbutton")
    expect_prefixed_markdown(
        app,
        "Value switched mode:",
        "(datetime.date(2024, 1, 5), datetime.date(2024, 1, 9))",
    )

    expect(spinbuttons).to_have_count(6)

    click_toggle(app, "Switch to single date")
    expect(spinbuttons).to_have_count(3)
    expect_prefixed_markdown(
        app,
        "Value switched mode:",
        "datetime.date(2024, 1, 5)",
        exact_match=True,
    )

    # An unrelated rerun sends the held value back. The test fails if the
    # server refuses it.
    click_button(app, "Rerun switched mode")
    expect_prefixed_markdown(
        app,
        "Value switched mode:",
        "datetime.date(2024, 1, 5)",
        exact_match=True,
    )

    type_date(date_input.get_by_test_id("stDateInputField"), "2024", "01", "12")
    wait_for_app_run(app)
    expect_prefixed_markdown(
        app,
        "Value switched mode:",
        "datetime.date(2024, 1, 12)",
        exact_match=True,
    )
