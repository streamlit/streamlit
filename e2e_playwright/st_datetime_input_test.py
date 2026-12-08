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

import re

from playwright.sync_api import Page, expect

from e2e_playwright.conftest import (
    ImageCompareFunction,
    build_app_url,
    wait_for_app_loaded,
    wait_for_app_run,
)
from e2e_playwright.shared.app_utils import (
    check_top_level_class,
    clear_date_segments,
    click_toggle,
    copy_from,
    expect_help_tooltip,
    expect_markdown,
    expect_prefixed_markdown,
    get_datetime_input,
    get_element_by_key,
    paste_into,
    type_date,
)

NUM_DATETIME_INPUTS = 26


def test_datetime_input_widget_rendering(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the datetime input widgets are correctly rendered via screenshot matching."""
    datetime_inputs = app.get_by_test_id("stDateTimeInput")
    expect(datetime_inputs).to_have_count(NUM_DATETIME_INPUTS)

    assert_snapshot(
        get_datetime_input(app, "Datetime input 1 (base)"),
        name="st_datetime_input-base",
    )
    assert_snapshot(
        get_datetime_input(app, "Datetime input 2 (help)"),
        name="st_datetime_input-help",
    )
    assert_snapshot(
        get_datetime_input(app, "Datetime input 3 (disabled)"),
        name="st_datetime_input-disabled",
    )
    assert_snapshot(
        get_datetime_input(app, "Datetime input 4 (hidden label)"),
        name="st_datetime_input-hidden_label",
    )
    assert_snapshot(
        get_datetime_input(app, "Datetime input 5 (collapsed label)"),
        name="st_datetime_input-collapsed_label",
    )
    assert_snapshot(
        get_datetime_input(app, "Datetime input 6 (with callback)"),
        name="st_datetime_input-callback",
    )
    assert_snapshot(
        get_datetime_input(app, "Datetime input 7 (step=60)"),
        name="st_datetime_input-step_60",
    )
    assert_snapshot(
        get_datetime_input(app, "Datetime input 8 (empty)"),
        name="st_datetime_input-empty",
    )
    assert_snapshot(
        get_datetime_input(app, "Datetime input 9 (empty, from state)"),
        name="st_datetime_input-state",
    )
    assert_snapshot(
        get_datetime_input(
            app,
            re.compile(r"^Datetime input 10"),
        ),
        name="st_datetime_input-markdown_label",
    )
    assert_snapshot(
        get_datetime_input(app, "Datetime input 11 (width=200px)"),
        name="st_datetime_input-width_200px",
    )
    assert_snapshot(
        get_datetime_input(app, "Datetime input 12 (width='stretch')"),
        name="st_datetime_input-width_stretch",
    )
    assert_snapshot(
        get_datetime_input(app, "Datetime input step=30"),
        name="st_datetime_input-step_30",
    )


def test_datetime_input_dropdown(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that the datetime input dropdown is correctly rendered."""
    datetime_input = get_datetime_input(app, "Datetime input 1 (base)")
    datetime_input.get_by_test_id("stDateTimeInputField").get_by_role(
        "spinbutton"
    ).first.click()

    # Wait for the calendar to be visible
    calendar = app.get_by_test_id("stDateTimeInputCalendar")
    expect(calendar).to_be_visible()

    assert_snapshot(calendar, name="st_datetime_input-dropdown")


def test_datetime_input_narrow_rendering(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that datetime input renders correctly in a narrow container."""
    assert_snapshot(
        get_element_by_key(app, "narrow_datetime"),
        name="st_datetime_input-narrow",
    )


def test_help_tooltip(app: Page):
    element_with_help = get_datetime_input(app, "Datetime input 2 (help)")
    expect_help_tooltip(app, element_with_help, "Help text")


def test_datetime_input_initial_values(app: Page):
    expect_markdown(app, "Value 1: 2025-11-19 16:45:00")
    expect_markdown(app, "Value 2: 2025-11-19 18:45:00")
    expect_markdown(app, "Value 3: 2025-11-19 16:45:00")
    expect_markdown(app, "Value 4: 2025-11-19 16:45:00")
    expect_markdown(app, "Value 5: 2025-11-19 16:45:00")
    expect_markdown(app, "Value 6: 2025-11-19 16:45:00")
    expect_markdown(app, "datetime input changed: False")
    expect_markdown(app, "Value 7: 2025-11-19 16:45:00")
    expect_markdown(app, "Value 8: None")
    expect_markdown(app, "Value 9: 2025-11-19 16:50:00")


def test_handles_typing_selection(app: Page):
    datetime_field = get_datetime_input(app, "Datetime input 1 (base)").get_by_test_id(
        "stDateTimeInputField"
    )

    # Type into segments: year, month, day, hour, minute
    type_date(datetime_field, "2026", "01", "01", "09", "30")
    wait_for_app_run(app)

    expect_markdown(app, "Value 1: 2026-01-01 09:30:00")


def test_copied_datetime_pastes_into_another_datetime_input(app: Page):
    """Copy yields the displayed datetime and paste accepts it back."""
    source = get_datetime_input(app, "Datetime input 1 (base)").get_by_test_id(
        "stDateTimeInputField"
    )
    copied = copy_from(source.get_by_role("spinbutton").first)
    assert copied == "2025/11/19, 16:45"

    target = get_datetime_input(app, "Datetime input 8 (empty)").get_by_test_id(
        "stDateTimeInputField"
    )
    # An empty field keeps the browser's default copy behavior.
    assert copy_from(target.get_by_role("spinbutton").first) is None

    target_first_segment = target.get_by_role("spinbutton").first
    target_first_segment.click()
    paste_into(target_first_segment, copied)
    wait_for_app_run(app)

    expect_markdown(app, "Value 8: 2025-11-19 16:45:00")


def test_handles_datetime_selection_with_popover(app: Page):
    datetime_input = get_datetime_input(app, "Datetime input 1 (base)")
    datetime_field = datetime_input.get_by_test_id("stDateTimeInputField")

    # Click into segments to open the calendar popover
    datetime_field.get_by_role("spinbutton").first.click()
    calendar = app.get_by_test_id("stDateTimeInputCalendar")
    expect(calendar).to_be_visible()

    # Select a date in the calendar — popover stays open
    calendar.get_by_role("button", name=re.compile(r"November 25")).click()
    expect(calendar).to_be_visible()

    # Edit time via the popover TimeField
    time_row = app.get_by_test_id("stDateTimeInputPopoverTime")
    hour_segment = time_row.get_by_role("spinbutton").first
    hour_segment.click()
    # Decrement hour via keyboard (16 -> 15)
    hour_segment.press("ArrowDown")

    # Close popover by clicking outside
    app.get_by_text("Value 1:").click()
    expect(calendar).not_to_be_visible()
    wait_for_app_run(app)

    expect_markdown(app, "Value 1: 2025-11-25 15:45:00")


def test_popover_time_only_change(app: Page):
    """Test that changing only the time via popover TimeField commits correctly."""
    datetime_input = get_datetime_input(app, "Datetime input 1 (base)")
    datetime_field = datetime_input.get_by_test_id("stDateTimeInputField")

    # Open popover
    datetime_field.get_by_role("spinbutton").first.click()
    calendar = app.get_by_test_id("stDateTimeInputCalendar")
    expect(calendar).to_be_visible()

    # Edit only the time in the popover (don't select a date)
    # Default step=900 (15 min), so ArrowUp on minute snaps 45 → 00 (next 15-min boundary = 17:00)
    time_row = app.get_by_test_id("stDateTimeInputPopoverTime")
    minute_segment = time_row.get_by_role("spinbutton").last
    minute_segment.click()
    minute_segment.press("ArrowUp")

    # Close popover
    app.get_by_text("Value 1:").click()
    expect(calendar).not_to_be_visible()
    wait_for_app_run(app)

    expect_markdown(app, "Value 1: 2025-11-19 17:00:00")


def test_step_interval_applied(app: Page):
    datetime_field = get_datetime_input(
        app, "Datetime input 7 (step=60)"
    ).get_by_test_id("stDateTimeInputField")
    expect(datetime_field.get_by_role("spinbutton")).to_have_count(5)

    # Type into segments: year, month, day, hour, minute
    type_date(datetime_field, "2025", "11", "19", "16", "46")
    wait_for_app_run(app)

    expect_markdown(app, "Value 7: 2025-11-19 16:46:00")


def test_sub_minute_step_shows_seconds_and_snaps(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Sub-minute step shows a seconds segment and ArrowUp snaps by the step."""
    datetime_input = get_datetime_input(app, "Datetime input step=30")
    datetime_field = datetime_input.get_by_test_id("stDateTimeInputField")
    segments = datetime_field.get_by_role("spinbutton")
    expect(segments).to_have_count(6)

    second_segment = segments.last
    second_segment.click()
    # Popover time row should also expose a seconds segment.
    popover_time = app.get_by_test_id("stDateTimeInputPopoverTime")
    expect(popover_time).to_be_visible()
    expect(popover_time.get_by_role("spinbutton")).to_have_count(3)
    assert_snapshot(popover_time, name="st_datetime_input-step_30_popover_time")

    second_segment.press("ArrowUp")
    # Commit by clicking away from the field.
    app.get_by_text("Value step30:").click()
    wait_for_app_run(app)

    expect_markdown(app, "Value step30: 2025-11-19 16:45:30")


def test_clearable_datetime_input(app: Page):
    datetime_input = get_datetime_input(app, "Datetime input 8 (empty)")
    datetime_field = datetime_input.get_by_test_id("stDateTimeInputField")

    # Type into segments: year, month, day, hour, minute
    type_date(datetime_field, "2025", "11", "19", "10", "15")
    wait_for_app_run(app)
    expect_markdown(app, "Value 8: 2025-11-19 10:15:00")

    # Click the clear button to reset to None
    datetime_input.get_by_test_id("stDateTimeInputClearButton").click()
    wait_for_app_run(app)
    expect_markdown(app, "Value 8: None")


def test_keeps_time_given_before_a_date(app: Page):
    """A time given before any date survives the calendar date selection.

    The field reports no value until every segment is filled, so a time entered
    while the date segments are still empty has to be read back out of the
    field's segment state when a date completes the value — otherwise it silently
    becomes midnight. Covers all three entry points: the inline segments, the
    popover TimeField, and a date typed inline with the time given only in the
    popover — the last dismissed by an outside click, which runs the commit path
    twice.
    """
    datetime_input = get_datetime_input(app, "Datetime input 8 (empty)")
    datetime_field = datetime_input.get_by_test_id("stDateTimeInputField")
    calendar = app.get_by_test_id("stDateTimeInputCalendar")
    # Segments follow the default YYYY/MM/DD format: year, month, day, hour, minute.
    segments = datetime_field.get_by_role("spinbutton")

    # --- Time typed into the inline field, with the date left empty ---
    segments.nth(3).press_sequentially("03")
    segments.nth(4).press_sequentially("24")
    expect(calendar).to_be_visible()

    # Any in-month day works: the assertions pin only the preserved time, so
    # they must not depend on which month an empty widget opens on.
    calendar.get_by_role("button", name=re.compile(r"\b15, ")).click()
    app.get_by_text("Value 8:").click()
    expect(calendar).not_to_be_visible()
    wait_for_app_run(app)
    expect_prefixed_markdown(app, "Value 8:", re.compile(r"\d{4}-\d{2}-\d{2} 03:24:00"))

    datetime_input.get_by_test_id("stDateTimeInputClearButton").click()
    wait_for_app_run(app)
    expect_markdown(app, "Value 8: None")

    # --- Time set in the popover TimeField, with no value committed yet ---
    segments.first.click()
    expect(calendar).to_be_visible()

    popover_segments = app.get_by_test_id("stDateTimeInputPopoverTime").get_by_role(
        "spinbutton"
    )
    popover_segments.first.press_sequentially("09")
    popover_segments.last.press_sequentially("45")

    calendar.get_by_role("button", name=re.compile(r"\b15, ")).click()
    app.get_by_text("Value 8:").click()
    expect(calendar).not_to_be_visible()
    wait_for_app_run(app)
    expect_prefixed_markdown(app, "Value 8:", re.compile(r"\d{4}-\d{2}-\d{2} 09:45:00"))

    datetime_input.get_by_test_id("stDateTimeInputClearButton").click()
    wait_for_app_run(app)
    expect_markdown(app, "Value 8: None")

    # --- Date typed inline, time set only in the popover, no calendar click ---
    # Neither control reports a value in this state, so dismissal has to combine
    # what is on screen. Worth covering here rather than only in unit tests: a
    # real outside click commits on pointerdown and then fires blur, running the
    # commit path twice, which jsdom does not reproduce.
    segments.first.click()
    expect(calendar).to_be_visible()
    popover_segments.first.press_sequentially("07")
    popover_segments.last.press_sequentially("30")
    segments.nth(0).press_sequentially("2026")
    segments.nth(1).press_sequentially("01")
    segments.nth(2).press_sequentially("15")

    app.get_by_text("Value 8:").click()
    expect(calendar).not_to_be_visible()
    wait_for_app_run(app)
    expect_markdown(app, "Value 8: 2026-01-15 07:30:00")


def test_callback_invoked(app: Page):
    datetime_field = get_datetime_input(
        app, "Datetime input 6 (with callback)"
    ).get_by_test_id("stDateTimeInputField")

    # Type into segments: year, month, day, hour, minute
    type_date(datetime_field, "2025", "12", "01", "08", "00")
    wait_for_app_run(app)

    expect_markdown(app, "datetime input changed: True")


def test_form_submission_resets_value(app: Page):
    form_field = get_datetime_input(app, "Datetime input 13 (form)").get_by_test_id(
        "stDateTimeInputField"
    )
    # Type into segments (type_date commits via Escape)
    type_date(form_field, "2025", "12", "24", "12", "00")

    # Click submit button to submit the form (no rerun until form submit in st.form)
    app.get_by_role("button", name="Submit datetime form").click()
    wait_for_app_run(app)
    expect_markdown(app, "Form submitted value: 2025-12-24 12:00:00")


def test_form_clear_empties_the_segments_and_keeps_focus(app: Page):
    """A cleared form empties the field's segments, not just its value.

    React Aria keeps display state for segments typed but not completed, so a
    partial time could survive `clear_on_submit` and be committed with a later
    date. Clearing remounts the field, which costs the focused segment — checked
    here rather than only in unit tests, since focus and remount timing are
    browser behavior.
    """
    form_field = get_datetime_input(app, "Datetime input 13 (form)").get_by_test_id(
        "stDateTimeInputField"
    )
    segments = form_field.get_by_role("spinbutton")

    # A time with no date: the field reports no value, so only the segments hold it.
    segments.nth(3).press_sequentially("03")
    segments.nth(4).press_sequentially("24")
    expect(segments.nth(3)).to_have_text("03")

    app.get_by_role("button", name="Submit datetime form").click()
    wait_for_app_run(app)

    # The time must not survive the clear, on screen or in the committed value.
    expect(form_field.get_by_role("spinbutton").nth(3)).to_have_attribute(
        "data-placeholder", "true"
    )
    expect_markdown(app, "Form submitted value: None")

    # Submitting by button leaves focus on the button, so nothing is restored.
    expect(form_field.get_by_role("spinbutton").first).not_to_be_focused()

    # Enter-to-submit is the case where focus is in the field when the clear
    # arrives, and the remount would otherwise drop the user to the page body.
    type_date(form_field, "2025", "12", "24", "12", "00", commit=False)
    form_field.get_by_role("spinbutton").last.press("Enter")
    wait_for_app_run(app)

    expect_markdown(app, "Form submitted value: 2025-12-24 12:00:00")
    expect(form_field.get_by_role("spinbutton").first).to_be_focused()

    # Re-entering the value that was just submitted has to reach widget state
    # again: the clear ends the interaction, so the commit-dedup memory must not
    # carry over. If it did, Enter would submit with the cleared value and the
    # display below would flip to None.
    type_date(form_field, "2025", "12", "24", "12", "00", commit=False)
    form_field.get_by_role("spinbutton").last.press("Enter")
    wait_for_app_run(app)

    expect_markdown(app, "Form submitted value: 2025-12-24 12:00:00")


def test_fragment_reruns(app: Page):
    """Test that datetime input works correctly inside a fragment."""
    fragment_field = get_datetime_input(
        app, "Datetime input 14 (fragment)"
    ).get_by_test_id("stDateTimeInputField")

    # Type a value in the fragment datetime input segments
    type_date(fragment_field, "2025", "11", "19", "09", "00")
    wait_for_app_run(app)

    # Verify that other inputs are not affected (value1 should still be the original)
    expect_markdown(app, "Value 1: 2025-11-19 16:45:00")


def test_top_level_class_for_key(app: Page):
    """Check that custom CSS class is applied via key."""
    datetime_input = get_element_by_key(app, "dynamic_datetime_input_with_key")
    expect(datetime_input).to_be_visible()
    check_top_level_class(app, "stDateTimeInput")


def test_dynamic_props_update(app: Page):
    """Test that the datetime input can be updated dynamically while keeping the state."""
    # First verify the initial state
    expect_prefixed_markdown(
        app, "Initial datetime input value:", "2025-11-19 16:45:00"
    )

    # Verify the dynamic datetime input exists
    dynamic_input = get_element_by_key(app, "dynamic_datetime_input_with_key")
    expect(dynamic_input).to_be_visible()

    # Type a new value into the datetime input via segmented field
    input_field = dynamic_input.get_by_test_id("stDateTimeInputField")
    type_date(input_field, "2025", "12", "01", "14", "30")
    wait_for_app_run(app)
    expect(app.get_by_test_id("stDateTimeInputCalendar")).not_to_be_visible()

    expect_prefixed_markdown(
        app, "Initial datetime input value:", "2025-12-01 14:30:00"
    )

    # Click the toggle to update the datetime input props
    click_toggle(app, "Update datetime input props")

    # new datetime input is visible:
    expect(dynamic_input).to_contain_text("Updated dynamic datetime input")

    # Ensure the previously entered value remains visible
    expect_prefixed_markdown(
        app, "Updated datetime input value:", "2025-12-01 14:30:00"
    )

    # Test dynamic min/max behavior when bounds change:
    # Toggle back to initial bounds (2010-2030)
    click_toggle(app, "Update datetime input props")
    expect_prefixed_markdown(
        app, "Initial datetime input value:", "2025-12-01 14:30:00"
    )

    # Set value to 2028/01/01 which is valid in initial bounds (2010-2030)
    type_date(input_field, "2028", "01", "01", "10", "00")
    wait_for_app_run(app)
    expect_prefixed_markdown(
        app, "Initial datetime input value:", "2028-01-01 10:00:00"
    )

    # Toggle to updated bounds (2020-2025) - value 2028 is outside, should reset to default
    click_toggle(app, "Update datetime input props")
    # The default value for updated state is BASE_DATETIME + 3h15m = 2025-11-19 20:00:00
    expect_prefixed_markdown(
        app, "Updated datetime input value:", "2025-11-19 20:00:00"
    )
    # Anti-regression: ensure the old out-of-bounds value is not retained
    expect(app.get_by_text("2028-01-01")).not_to_be_visible()


# --- Query param binding tests ---


def test_datetime_input_query_param_seeding(page: Page, app_base_url: str):
    """Test that datetime input value can be seeded from URL query params using ISO format."""
    page.goto(build_app_url(app_base_url, query={"bound_datetime": "2025-11-20T10:30"}))
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "Bound datetime:", "2025-11-20 10:30:00")
    expect(page).to_have_url(re.compile(r"bound_datetime=2025-11-20T10%3A30"))


def test_datetime_input_query_param_clearable_empty(page: Page, app_base_url: str):
    """Test that a clearable datetime input (value=None) can be seeded as empty from URL."""
    page.goto(build_app_url(app_base_url, query={"bound_clearable_dt": ""}))
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "Bound clearable datetime:", "None")


def test_datetime_input_query_param_invalid_reverts_to_default(
    page: Page, app_base_url: str
):
    """Test that an invalid URL value reverts to the default."""
    page.goto(build_app_url(app_base_url, query={"bound_datetime": "not-a-datetime"}))
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "Bound datetime:", "2025-11-19 16:45:00")
    expect(page).not_to_have_url(re.compile(r"[?&]bound_datetime="))


def test_datetime_input_query_param_out_of_range_resets(page: Page, app_base_url: str):
    """Test that out-of-bounds datetime values revert to default."""
    page.goto(
        build_app_url(app_base_url, query={"bound_minmax_dt": "2024-06-15T12:00"})
    )
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "Bound minmax datetime:", "2025-11-19 16:45:00")
    expect(page).not_to_have_url(re.compile(r"[?&]bound_minmax_dt="))


def test_datetime_input_query_param_sub_minute_seconds(page: Page, app_base_url: str):
    """Sub-minute step keeps URL seconds and round-trips an edit with :ss."""
    page.goto(
        build_app_url(app_base_url, query={"bound_step30_dt": "2025-11-20T10:30:30"})
    )
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "Bound step30 datetime:", "2025-11-20 10:30:30")
    expect(page).to_have_url(re.compile(r"bound_step30_dt=2025-11-20T10%3A30%3A30"))

    datetime_field = get_datetime_input(page, "Bound step30 datetime").get_by_test_id(
        "stDateTimeInputField"
    )
    type_date(datetime_field, "2025", "11", "20", "11", "00", "30")
    wait_for_app_run(page)

    expect_prefixed_markdown(page, "Bound step30 datetime:", "2025-11-20 11:00:30")
    expect(page).to_have_url(re.compile(r"bound_step30_dt=2025-11-20T11%3A00%3A30"))


def test_year_picker_lists_boundary_year_when_bounds_cross_a_year(app: Page):
    """st.datetime_input shares the calendar header with st.date_input, so the
    year dropdown must offer the later year here too.

    Regression test for GitHub issue #16686.
    """
    datetime_field = get_datetime_input(app, "Year-crossing datetime")
    datetime_field.get_by_role("spinbutton").first.click()

    calendar = app.get_by_test_id("stDateTimeInputCalendar")
    expect(calendar).to_be_visible()

    expect(calendar.get_by_role("button", name="month", exact=True)).to_have_text(
        "February"
    )
    year_trigger = calendar.get_by_role("button", name="year", exact=True)
    expect(year_trigger).to_have_text("2025")

    year_trigger.click()
    year_popover = app.get_by_test_id("stDateInputHeaderPickerPopover")
    expect(year_popover).to_be_visible()
    expect(year_popover.get_by_role("option")).to_have_text(["2024", "2025"])


def test_datetime_input_on_change_ignore(app: Page):
    """Test that on_change='ignore' suppresses rerun, updates bound query params
    on commit, and sends the buffered value on the next rerun.
    """
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_prefixed_markdown(app, "Ignore datetime value:", "2025-11-19 16:45:00")
    # Default is omitted from the URL.
    expect(app).not_to_have_url(re.compile(r"[?&]ignore_datetime="))

    datetime_field = get_datetime_input(
        app, "Ignore change datetime input"
    ).get_by_test_id("stDateTimeInputField")

    # Typing without committing must not update the URL or Python.
    type_date(datetime_field, "2025", "11", "20", "09", "30", commit=False)
    wait_for_app_run(app)
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_prefixed_markdown(app, "Ignore datetime value:", "2025-11-19 16:45:00")
    expect(app).not_to_have_url(re.compile(r"[?&]ignore_datetime="))

    # Escape commits the buffered value without a rerun, and updates the URL.
    app.keyboard.press("Escape")
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 2", exact=True)).not_to_be_visible()
    expect_prefixed_markdown(app, "Ignore datetime value:", "2025-11-19 16:45:00")
    expect(app).to_have_url(re.compile(r"[?&]ignore_datetime=2025-11-20T09%3A30"))
    spinbuttons = datetime_field.get_by_role("spinbutton")
    expect(spinbuttons.nth(0)).to_have_text("2025")
    expect(spinbuttons.nth(1)).to_have_text("11")
    expect(spinbuttons.nth(2)).to_have_text("20")
    expect(spinbuttons.nth(3)).to_have_text("09")
    expect(spinbuttons.nth(4)).to_have_text("30")

    # A later rerun should send the buffered value.
    app.get_by_role("button", name="Apply ignore datetime", exact=True).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 2", exact=True)).to_be_visible()
    expect(
        app.get_by_text("Ignore datetime value: 2025-11-20 09:30:00", exact=True)
    ).to_be_visible()
    expect(
        app.get_by_text(
            "Applied ignore datetime value: 2025-11-20 09:30:00", exact=True
        )
    ).to_be_visible()

    # Type-then-click: Apply lives in the sidebar so the calendar overlay cannot
    # intercept it. Blur/close commits the dirty value, then the button reruns.
    type_date(datetime_field, "2025", "11", "21", "10", "00", commit=False)
    app.get_by_role("button", name="Apply ignore datetime", exact=True).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()
    expect(
        app.get_by_text("Ignore datetime value: 2025-11-21 10:00:00", exact=True)
    ).to_be_visible()
    expect(
        app.get_by_text(
            "Applied ignore datetime value: 2025-11-21 10:00:00", exact=True
        )
    ).to_be_visible()
    expect(app).to_have_url(re.compile(r"[?&]ignore_datetime=2025-11-21T10%3A00"))

    # Calendar selection commits when the popover closes, without a rerun.
    # Time typed earlier (10:00) is preserved.
    datetime_field.get_by_role("spinbutton").first.click()
    app.get_by_test_id("stDateTimeInputCalendar").get_by_role(
        "button", name=re.compile(r"November 25")
    ).click()
    app.keyboard.press("Escape")
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 4", exact=True)).not_to_be_visible()
    expect(
        app.get_by_text("Ignore datetime value: 2025-11-21 10:00:00", exact=True)
    ).to_be_visible()
    expect(app).to_have_url(re.compile(r"[?&]ignore_datetime=2025-11-25T10%3A00"))
    expect(spinbuttons.nth(0)).to_have_text("2025")
    expect(spinbuttons.nth(1)).to_have_text("11")
    expect(spinbuttons.nth(2)).to_have_text("25")
    expect(spinbuttons.nth(3)).to_have_text("10")
    expect(spinbuttons.nth(4)).to_have_text("00")

    # Paste commits immediately without a rerun, and updates the URL.
    datetime_field.get_by_role("spinbutton").first.click()
    paste_into(datetime_field.get_by_role("spinbutton").first, "2025-12-01T08:15")
    wait_for_app_run(app)
    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 4", exact=True)).not_to_be_visible()
    expect(
        app.get_by_text("Ignore datetime value: 2025-11-21 10:00:00", exact=True)
    ).to_be_visible()
    expect(app).to_have_url(re.compile(r"[?&]ignore_datetime=2025-12-01T08%3A15"))
    expect(spinbuttons.nth(0)).to_have_text("2025")
    expect(spinbuttons.nth(1)).to_have_text("12")
    expect(spinbuttons.nth(2)).to_have_text("01")
    expect(spinbuttons.nth(3)).to_have_text("08")
    expect(spinbuttons.nth(4)).to_have_text("15")

    # Bound ignore-mode values persist across reload via the URL.
    app.reload()
    wait_for_app_loaded(app)
    expect_prefixed_markdown(app, "Ignore datetime value:", "2025-12-01 08:15:00")
    spinbuttons = datetime_field.get_by_role("spinbutton")
    expect(spinbuttons.nth(0)).to_have_text("2025")
    expect(spinbuttons.nth(1)).to_have_text("12")
    expect(spinbuttons.nth(2)).to_have_text("01")
    expect(spinbuttons.nth(3)).to_have_text("08")
    expect(spinbuttons.nth(4)).to_have_text("15")


def test_datetime_input_required_blocks_empty_commits_and_form_submits(app: Page):
    """Verify required datetime inputs block empty form submissions and commits
    while preserving hidden-label accessibility.
    """
    form_widget = get_element_by_key(app, "required_datetime")
    form_field = form_widget.get_by_test_id("stDateTimeInputField")

    expect_markdown(app, "required form submitted: False")
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(form_widget.get_by_test_id("stDateTimeInputError")).not_to_be_visible()
    expect(form_field).to_have_attribute("aria-required", "true")
    expect(form_widget.get_by_test_id("stWidgetLabelRequired")).to_be_visible()

    submit_button = app.get_by_role(
        "button", name="Submit required datetime input form", exact=True
    )
    submit_button.click()
    expect(form_widget.get_by_test_id("stDateTimeInputError")).to_be_visible()
    expect(form_widget.get_by_role("alert")).to_have_text("This field is required.")
    expect_markdown(app, "required form submitted: False")
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 2", exact=True)).not_to_be_visible()

    type_date(form_field, "2025", "12", "24", "12", "00")
    submit_button.click()
    wait_for_app_run(app)

    expect_markdown(app, "required form submitted: True")
    expect_markdown(app, "required datetime: 2025-12-24 12:00:00")
    expect(app.get_by_text("Runs: 2", exact=True)).to_be_visible()
    expect(form_widget.get_by_test_id("stDateTimeInputError")).not_to_be_visible()

    standalone_widget = get_element_by_key(app, "required_standalone_datetime")
    standalone_field = standalone_widget.get_by_test_id("stDateTimeInputField")
    type_date(standalone_field, "2025", "11", "19", "10", "15")
    wait_for_app_run(app)
    expect_markdown(app, "required standalone datetime: 2025-11-19 10:15:00")
    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()
    expect(
        standalone_widget.get_by_test_id("stDateTimeInputClearButton")
    ).to_have_count(0)

    clear_date_segments(standalone_field)
    expect(standalone_widget.get_by_test_id("stDateTimeInputError")).to_be_visible()
    expect(standalone_widget.get_by_role("alert")).to_have_text(
        "This field is required."
    )
    expect_markdown(app, "required standalone datetime: 2025-11-19 10:15:00")
    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 4", exact=True)).not_to_be_visible()

    type_date(standalone_field, "2025", "11", "20", "08", "30")
    wait_for_app_run(app)
    expect_markdown(app, "required standalone datetime: 2025-11-20 08:30:00")
    expect(app.get_by_text("Runs: 4", exact=True)).to_be_visible()
    expect(standalone_widget.get_by_test_id("stDateTimeInputError")).not_to_be_visible()

    hidden_widget = get_element_by_key(app, "required_hidden_datetime")
    expect(hidden_widget.get_by_test_id("stDateTimeInputField")).to_have_attribute(
        "aria-required", "true"
    )
    expect(hidden_widget.get_by_test_id("stWidgetLabelRequired")).to_have_count(0)


def test_datetime_input_required_marker_and_error_rendering(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Snapshot the required marker and the required error state."""
    widget = get_element_by_key(themed_app, "required_standalone_datetime")
    expect(widget.get_by_test_id("stWidgetLabelRequired")).to_be_visible()
    assert_snapshot(widget, name="st_datetime_input-required_marker")

    field = widget.get_by_test_id("stDateTimeInputField")
    type_date(field, "2025", "11", "19", "10", "15")
    wait_for_app_run(themed_app)
    clear_date_segments(field)
    expect(widget.get_by_test_id("stDateTimeInputError")).to_be_visible()
    assert_snapshot(widget, name="st_datetime_input-required_error")
