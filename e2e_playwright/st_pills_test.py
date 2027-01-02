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

import re

import pytest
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
    click_button,
    click_checkbox,
    click_form_button,
    click_toggle,
    expect_button_group_overflows,
    expect_help_tooltip,
    expect_markdown,
    expect_prefixed_markdown,
    expect_selected_option_in_view,
    expect_text,
    get_button_group,
    get_button_group_options,
    get_element_by_key,
)


def get_pill_button(locator: Locator, text: str, *, exact: bool = False) -> Locator:
    # exact=True anchors the match with a regex (^\s*text\s*$), not Playwright's
    # built-in exact= parameter, so trailing whitespace the button adds is tolerated.
    pills = locator.locator("button[data-variant='pills']")
    if exact:
        # Anchor the match so e.g. "D (1)" does not also match "D (10)". The
        # \s* tolerates whitespace the button rendering may add around the label.
        return pills.filter(has_text=re.compile(rf"^\s*{re.escape(text)}\s*$"))
    return pills.filter(has_text=text)


def test_pills_regression_no_wrap_at_app_start(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test regression for gh-12067: Pills at the start of the app should not wrap.

    The bug caused pills with 3+ options to have their last option wrap to a new line
    when pills were among the first elements rendered in the app. This was due to
    maxWidth: "100%" causing flexbox width calculation errors.
    """
    # This pills is at the very start of the app (before the header)
    # With the bug, the last option ("3") would wrap to a new line
    regression_pills = get_element_by_key(app, "regression_3")

    assert_snapshot(
        regression_pills,
        name="st_pills-regression_no_wrap_3_options",
    )


def test_click_multiple_pills_and_take_snapshot(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test multiselect pills and take a screenshot.

    Click on same pill multiple times to test unselect.
    """

    pills = get_button_group(themed_app, "pills")
    get_pill_button(pills, "📝").click()
    wait_for_app_run(themed_app)
    # click on second element to test multiselect
    get_pill_button(pills, "🪢").click()
    wait_for_app_run(themed_app)
    expect_markdown(themed_app, "Multi selection: ['📝 Text', '🪢 Graphs']")

    # click on same element to test unselect
    get_pill_button(pills, "🪢").click()
    wait_for_app_run(themed_app)
    expect_markdown(themed_app, "Multi selection: ['📝 Text']")

    # click on same element and take screenshot of multiple selected pills
    get_pill_button(pills, "🪢").click()
    # take away hover focus of button
    themed_app.get_by_test_id("stApp").click(position={"x": 0, "y": 0})
    wait_for_app_run(themed_app)
    expect_markdown(themed_app, "Multi selection: ['📝 Text', '🪢 Graphs']")

    assert_snapshot(pills, name="st_pills-multiselect")


def test_click_single_icon_pill_and_take_snapshot(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test icon only pills (via format_func) and take a screenshot.

    Click on same element to test unselect.
    Click on two different elements to validate single select.
    """

    pills = get_button_group(themed_app, "icon_only_pills")

    # the icon's span element has the respective text
    # (e.g. :material/zoom_out_map: -> zoom_out_map)
    get_pill_button(pills, "zoom_out_map").click()
    expect_markdown(themed_app, "Single selection: 3")

    # test unselect in single-select mode
    get_pill_button(pills, "zoom_out_map").click()
    expect_markdown(themed_app, "Single selection: None")

    get_pill_button(pills, "zoom_in").click()
    # take away hover focus of button
    themed_app.get_by_test_id("stApp").click(position={"x": 0, "y": 0})
    wait_for_app_run(themed_app)
    expect_markdown(themed_app, "Single selection: 1")

    assert_snapshot(pills, name="st_pills-singleselect_icon_only")


def test_pills_are_disabled_and_take_screenshot(
    app: Page, assert_snapshot: ImageCompareFunction
):
    pills = get_button_group(app, "pills_disabled")
    for pill in pills.locator("button").all():
        expect(pill).to_have_js_property("disabled", True)
    selected_pill = get_pill_button(pills, "Air")
    selected_pill.click(force=True)
    wait_for_app_run(app)
    expect(selected_pill).not_to_have_css("color", re.compile(r"rgb\(\d+, \d+, \d+\)"))
    expect_markdown(app, "pills-disabled: None")
    assert_snapshot(pills, name="st_pills-disabled")


def test_pills_are_disabled_and_selected_and_take_screenshot(
    app: Page, assert_snapshot: ImageCompareFunction
):
    pills = get_button_group(app, "pills_disabled-selected")
    for pill in pills.locator("button").all():
        expect(pill).to_have_js_property("disabled", True)
    selected_pill = get_pill_button(pills, "Air")
    selected_pill.click(force=True)
    wait_for_app_run(app)
    expect(selected_pill).not_to_have_css("color", re.compile(r"rgb\(\d+, \d+, \d+\)"))
    expect_markdown(app, "pills-disabled-selected: Water")
    assert_snapshot(pills, name="st_pills-disabled-selected")


def test_pass_default_selections(app: Page):
    """Test that passed defaults are rendered correctly."""
    expect_prefixed_markdown(app, "Pills with default options:", "[]")

    click_checkbox(app, "Set default values")
    expect_prefixed_markdown(
        app,
        "Pills with default options:",
        "['🧰 General widgets', '🎥 Video']",
    )

    click_checkbox(app, "Set default values")
    expect_prefixed_markdown(app, "Pills with default options:", "[]")


def test_selection_via_on_change_callback(app: Page):
    """Test that the on_change callback is triggered when a pill is clicked."""
    pills = get_button_group(app, "pills_on_change")
    get_pill_button(pills, "Air").click()
    wait_for_app_run(app)
    expect_markdown(app, "on_change selection: Air")


def test_pills_work_in_forms(app: Page):
    expect_markdown(app, "pills-in-form: None")
    pills = get_button_group(app, "pills_in_form")
    get_pill_button(pills, "Air").click()
    click_form_button(app, "Submit")
    wait_for_app_run(app)
    expect_markdown(app, "pills-in-form: Air")

    # The form cleared the required pills to no selection, which the browser
    # submits. Inside a form, a required widget without a default may return
    # to it, so the server accepts it.
    expect(get_pill_button(pills, "Air")).not_to_have_attribute("data-selected", "true")
    click_form_button(app, "Submit")
    wait_for_app_run(app)
    expect_markdown(app, "pills-in-form: None")


def test_pills_work_with_fragments(app: Page):
    expect_markdown(app, "pills-in-fragment: None")
    pills = get_button_group(app, "pills_in_fragment")
    get_pill_button(pills, "Air").click()
    wait_for_app_run(app)
    expect_markdown(app, "pills-in-fragment: Air")
    expect(app.get_by_text("Runs: 1")).to_be_visible()


def test_pills_remount_keep_value(app: Page):
    expect_markdown(app, "pills-after-sleep: None")
    pills = get_button_group(app, "pills_after_sleep")
    selected_pill = get_pill_button(pills, "Air")
    selected_pill.click()
    wait_for_app_run(app)
    expect_markdown(app, "pills-after-sleep: Air")
    click_button(app, "Create some elements to unmount component")
    expect_markdown(app, "pills-after-sleep: Air")


def test_help_tooltip_works(app: Page):
    expect_help_tooltip(
        app, get_button_group(app, "pills"), "This is for choosing options"
    )


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    check_top_level_class(app, "stButtonGroup")


def test_custom_css_class_via_key(app: Page):
    """Test that the element can have a custom css class via the key argument."""
    expect(get_element_by_key(app, "pills")).to_be_visible()


def test_pills_with_labels(app: Page):
    """Test that labels are rendered correctly."""

    # visible label
    visible_label = app.get_by_test_id("stWidgetLabel").filter(
        has_text="Select some options"
    )
    expect(visible_label).to_be_visible()

    # collapsed label
    markdown_el = app.get_by_test_id("stWidgetLabel").filter(
        has_text="Elements (label collapsed)"
    )
    expect(markdown_el).to_be_attached()
    expect(markdown_el).not_to_be_visible()
    expect(markdown_el).to_have_css("display", "none")

    # hidden label
    markdown_el = app.get_by_test_id("stWidgetLabel").filter(
        has_text="Elements (label hidden)"
    )
    expect(markdown_el).to_be_attached()
    expect(markdown_el).not_to_be_visible()
    expect(markdown_el).to_have_css("display", "flex")
    expect(markdown_el).to_have_css("visibility", "hidden")


def test_pills_width_examples(app: Page, assert_snapshot: ImageCompareFunction):
    """Test pills with different width configurations."""

    # The width examples are addressed via their keys
    content_pills = get_button_group(app, "pills_content_width")
    assert_snapshot(content_pills, name="st_pills-width_content")

    stretch_pills = get_button_group(app, "pills_stretch_width")
    assert_snapshot(stretch_pills, name="st_pills-width_stretch")

    pills_300px = get_button_group(app, "pills_300px_width")
    assert_snapshot(pills_300px, name="st_pills-width_300px")


def test_dynamic_pills_props(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that the pills can be updated dynamically while keeping the state.

    This tests that:
    1. Options can be changed dynamically when a key is provided
    2. Selection resets to default when selected value is removed from options
    3. Selection is preserved when the selected value exists in new options

    Note: When using dynamic options with a key, the selection is preserved only
    if the formatted value (after applying format_func) exists in the new options.

    Initial options: [apple, banana, mango, orange] with format_func=capitalize, default=apple
    Updated options: [mango, papaya, grape, apple] with format_func=capitalize, default=papaya
    """
    dynamic_pills = get_element_by_key(app, "dynamic_pills_with_key")
    expect(dynamic_pills).to_be_visible()

    # Initial state
    expect(dynamic_pills).to_contain_text("Initial dynamic pills")
    assert_snapshot(dynamic_pills, name="st_pills-dynamic_initial")
    expect_prefixed_markdown(app, "Initial pills value:", "apple")

    # Check that the help tooltip is correct:
    expect_help_tooltip(app, dynamic_pills, "initial help")

    # --- Test 1: Selection RESETS when value is removed from options ---
    # Select "banana" (only exists in initial options, NOT in updated)
    get_pill_button(dynamic_pills, "Banana").click()
    wait_for_app_run(app)
    expect_prefixed_markdown(app, "Initial pills value:", "banana")

    # Toggle to update props - options change from [apple, banana, mango, orange]
    # to [mango, papaya, grape, apple]. "banana" is NOT in updated options.
    click_toggle(app, "Update pills props")

    # Updated pills is visible
    expect(dynamic_pills).to_contain_text("Updated dynamic pills")

    # Selection should RESET to "papaya" (default) since "banana" is not in updated options
    expect_prefixed_markdown(app, "Updated pills value:", "papaya")
    # Negative assertion: ensure "banana" is NOT selected after toggle (regression check)
    expect(dynamic_pills).not_to_contain_text("Banana")

    dynamic_pills.scroll_into_view_if_needed()
    assert_snapshot(dynamic_pills, name="st_pills-dynamic_updated")

    # Check that the help tooltip is correct:
    expect_help_tooltip(app, dynamic_pills, "updated help")

    # --- Test 2: Selection PRESERVED when value exists in both option sets ---
    # Select "mango" - it exists in BOTH option sets at different indices:
    # Initial: index 2 (displayed "Mango"), Updated: index 0 (displayed "Mango")
    # Neither is the default. This ensures we're testing true preservation.
    get_pill_button(dynamic_pills, "Mango").click()
    wait_for_app_run(app)
    expect_prefixed_markdown(app, "Updated pills value:", "mango")

    # Toggle back to initial options - "mango" exists in initial too
    click_toggle(app, "Update pills props")
    expect(dynamic_pills).to_contain_text("Initial dynamic pills")

    # Selection should be PRESERVED since "mango" is in both option sets
    # If this was reset, it would show "apple" (initial default), not "mango"
    expect_prefixed_markdown(app, "Initial pills value:", "mango")


# --- Dynamic format_func tests (gh-15493 regression) ---


def test_dynamic_format_func_preserves_selection_and_suppresses_callback(
    app: Page,
):
    """Changing format_func alone must not fire on_change or deselect the pill.

    Regression test for gh-15493: when format_func changes (e.g. a language
    switch) with the same raw options, the on_change callback must NOT fire and
    the pill must remain visually selected at the new translated label.

    Steps
    -----
    1. EN mode: verify "apple" pill is selected, callback_count == 0.
    2. Click "Switch to ES": same raw options, format_func now maps A -> manzana.
       - Pill must show "manzana" as selected (visual fix).
       - callback_count must still be 0 (primary bug fix).
    3. Click "naranja" (option B): callback fires once, value must be "B" (raw
       option key), not the formatted string "naranja".
    """
    dynamic_fmt_section = get_element_by_key(app, "dynamic_fmt_pills")
    expect(dynamic_fmt_section).to_be_visible()

    # Step 1: EN mode - "apple" is selected, no callback yet
    apple_btn = get_pill_button(dynamic_fmt_section, "apple")
    expect(apple_btn).to_have_attribute("data-selected", "true")
    expect_text(app, "dynamic_fmt_pills value: A")
    expect_text(app, "dynamic_fmt_callback_count: 0")

    # Step 2: switch to ES by clicking the button - format_func changes, options don't
    click_button(app, "Switch to ES")

    # "manzana" (translated "apple") must be selected - no deselection flash
    manzana_btn = get_pill_button(dynamic_fmt_section, "manzana")
    expect(manzana_btn).to_have_attribute("data-selected", "true")
    # Negative assertion: "apple" must not appear in the widget (labels changed)
    expect(dynamic_fmt_section).not_to_contain_text("apple")
    # Primary bug fix: callback must NOT have fired
    expect_text(app, "dynamic_fmt_callback_count: 0")
    expect_text(app, "dynamic_fmt_pills value: A")

    # Step 3: user selects "naranja" (option B) - callback should fire once
    get_pill_button(dynamic_fmt_section, "naranja").click()
    wait_for_app_run(app)

    expect_text(app, "dynamic_fmt_callback_count: 1")
    # The callback value must be the original option key "B", not the display string
    expect_text(app, "dynamic_fmt_last_value: B")
    expect_text(app, "dynamic_fmt_pills value: B")
    naranja_btn = get_pill_button(dynamic_fmt_section, "naranja")
    expect(naranja_btn).to_have_attribute("data-selected", "true")


def test_interdependent_format_func_keeps_child_pill_selected(app: Page):
    """A child pill stays selected when a parent filter change alters its label.

    Regression test for gh-16269: when clearing the parent pill changes the
    child's format_func output (a record count embedded in the label) for the
    still-selected option, the child must remain visually selected at its new
    label rather than silently deselecting. The return value must be preserved.
    Clearing the parent also expands the child's option list (mirroring a
    dataframe that is filtered by the parent), so this covers a label change and
    a change to the surrounding options at once.

    Steps
    -----
    1. Select parent "A": the child options become "D (1)" / "E (1)".
    2. Select child "D (1)": it is selected and the value is "D".
    3. Deselect the parent by clicking "A" again: the child label becomes
       "D (3)", a new option "F (4)" appears, and the pill must stay selected at
       "D (3)" with the value still "D".
    """
    parent_section = get_element_by_key(app, "idf_parent")
    child_section = get_element_by_key(app, "idf_child")
    expect(parent_section).to_be_visible()

    # Step 1: select the parent "A" so the child labels reflect the filtered count.
    get_pill_button(parent_section, "A").click()
    wait_for_app_run(app)
    child_d_filtered = get_pill_button(child_section, "D (1)", exact=True)
    expect(child_d_filtered).to_be_visible()

    # Step 2: select the child "D (1)".
    child_d_filtered.click()
    wait_for_app_run(app)
    expect(child_d_filtered).to_have_attribute("data-selected", "true")
    expect_text(app, "idf_child value: D")

    # Step 3: clear the parent by clicking "A" again. The child's label count
    # changes from "D (1)" to "D (3)" and the option list expands to include
    # "F (4)", all without the user touching the child.
    get_pill_button(parent_section, "A").click()
    wait_for_app_run(app)

    # Child stays selected at its new label, keeps its value, renders the newly
    # added option, and no longer shows the stale label (negative assertion).
    child_d_full = get_pill_button(child_section, "D (3)", exact=True)
    expect(child_d_full).to_have_attribute("data-selected", "true")
    expect_text(app, "idf_child value: D")
    expect(get_pill_button(child_section, "F (4)", exact=True)).to_be_visible()
    expect(child_section).not_to_contain_text("D (1)")


# --- Query parameter binding tests ---


def test_pills_query_param_seeding_single(page: Page, app_base_url: str):
    """Test that single-select pills value can be seeded from URL query params."""
    page.goto(build_app_url(app_base_url, query={"bound_pills": "dog"}))
    wait_for_app_loaded(page)

    expect_text(page, "bound_pills: dog")
    expect(page).to_have_url(re.compile(r"\?bound_pills=dog"))
    expect(page).not_to_have_url(re.compile(r"bound_pills_default="))
    expect(page).not_to_have_url(re.compile(r"bound_pills_fmt="))


def test_pills_query_param_seeding_multi(page: Page, app_base_url: str):
    """Test that multi-select pills values can be seeded from URL query params."""
    page.goto(build_app_url(app_base_url, query={"bound_pills_multi": ["Red", "Blue"]}))
    wait_for_app_loaded(page)

    expect_text(page, "bound_pills_multi: ['Red', 'Blue']")
    expect(page).to_have_url(
        re.compile(r"bound_pills_multi=Red&bound_pills_multi=Blue")
    )


def test_pills_query_param_updates_url_single(app: Page):
    """Test that selecting, deselecting, and switching pills updates the URL."""
    bound_group = get_element_by_key(app, "bound_pills")
    get_pill_button(bound_group, "cat").click()
    wait_for_app_run(app)

    expect_text(app, "bound_pills: cat")
    expect(app).to_have_url(re.compile(r"\?bound_pills=cat"))

    # Switch selection: clicking a different pill replaces the URL value
    get_pill_button(bound_group, "dog").click()
    wait_for_app_run(app)

    expect_text(app, "bound_pills: dog")
    expect(app).to_have_url(re.compile(r"\?bound_pills=dog"))
    expect(app).not_to_have_url(re.compile(r"bound_pills=cat"))

    # Deselect (toggle off) clears URL param
    get_pill_button(bound_group, "dog").click()
    wait_for_app_run(app)

    expect_text(app, "bound_pills: None")
    expect(app).not_to_have_url(re.compile(r"bound_pills="))


def test_pills_query_param_updates_url_multi(app: Page):
    """Test that selecting multiple pills updates the URL."""
    bound_group = get_element_by_key(app, "bound_pills_multi")
    get_pill_button(bound_group, "Red").click()
    wait_for_app_run(app)

    expect_text(app, "bound_pills_multi: ['Red']")
    expect(app).to_have_url(re.compile(r"\?bound_pills_multi=Red"))

    get_pill_button(bound_group, "Blue").click()
    wait_for_app_run(app)

    expect_text(app, "bound_pills_multi: ['Red', 'Blue']")
    expect(app).to_have_url(re.compile(r"bound_pills_multi=Red&bound_pills_multi=Blue"))


def test_pills_query_param_default_override(page: Page, app_base_url: str):
    """Test default override: URL overrides default, invalid reverts, revert clears."""
    # Invalid URL reverts to default ("Red"), not to None
    page.goto(build_app_url(app_base_url, query={"bound_pills_default": "Invalid"}))
    wait_for_app_loaded(page)
    expect_text(page, "bound_pills_default: Red")
    expect(page).not_to_have_url(re.compile(r"bound_pills_default="))

    # Valid URL overrides default
    page.goto(build_app_url(app_base_url, query={"bound_pills_default": "Blue"}))
    wait_for_app_loaded(page)

    expect_text(page, "bound_pills_default: Blue")
    expect(page).to_have_url(re.compile(r"bound_pills_default=Blue"))

    # Revert to default by selecting "Red" clears URL param
    bound_group = get_element_by_key(page, "bound_pills_default")
    get_pill_button(bound_group, "Red").click()
    wait_for_app_run(page)

    expect_text(page, "bound_pills_default: Red")
    expect(page).not_to_have_url(re.compile(r"bound_pills_default="))


def test_pills_query_param_single_edge_cases(page: Page, app_base_url: str):
    """Test single-select edge cases: invalid, empty, and multiple URL values."""
    # Invalid URL value reverts to default (None when no default)
    page.goto(build_app_url(app_base_url, query={"bound_pills": "Invalid"}))
    wait_for_app_loaded(page)
    expect_text(page, "bound_pills: None")
    expect(page).not_to_have_url(re.compile(r"bound_pills="))

    # Empty URL param clears to None (clearable widget)
    page.goto(build_app_url(app_base_url, query={"bound_pills": ""}))
    wait_for_app_loaded(page)
    expect_text(page, "bound_pills: None")
    expect(page).not_to_have_url(re.compile(r"bound_pills="))

    # Multiple URL values truncated to first for single-select
    page.goto(build_app_url(app_base_url, query={"bound_pills": ["cat", "dog"]}))
    wait_for_app_loaded(page)
    expect_text(page, "bound_pills: cat")
    expect(page).to_have_url(re.compile(r"\?bound_pills=cat"))
    expect(page).not_to_have_url(re.compile(r"bound_pills=dog"))


def test_pills_query_param_format_func(page: Page, app_base_url: str):
    """Test that formatted option strings work in URL."""
    page.goto(build_app_url(app_base_url, query={"bound_pills_fmt": "DOG"}))
    wait_for_app_loaded(page)

    expect_text(page, "bound_pills_fmt: dog")
    expect(page).to_have_url(re.compile(r"bound_pills_fmt=DOG"))


def test_pills_query_param_multi_default_override(page: Page, app_base_url: str):
    """Test multiselect pills: URL overrides default, reverting clears param."""
    page.goto(
        build_app_url(
            app_base_url,
            query={"bound_pills_multi_default": ["Yellow", "Blue"]},
        )
    )
    wait_for_app_loaded(page)

    expect_text(page, "bound_pills_multi_default: ['Yellow', 'Blue']")
    expect(page).to_have_url(re.compile(r"bound_pills_multi_default="))

    # Revert to default ["Red", "Green"] by deselecting Yellow, Blue
    # then selecting Red, Green
    bound_group = get_element_by_key(page, "bound_pills_multi_default")
    get_pill_button(bound_group, "Yellow").click()
    wait_for_app_run(page)
    get_pill_button(bound_group, "Blue").click()
    wait_for_app_run(page)
    get_pill_button(bound_group, "Red").click()
    wait_for_app_run(page)
    get_pill_button(bound_group, "Green").click()
    wait_for_app_run(page)

    expect_text(page, "bound_pills_multi_default: ['Red', 'Green']")
    expect(page).not_to_have_url(re.compile(r"bound_pills_multi_default="))


def test_pills_query_param_multi_edge_cases(page: Page, app_base_url: str):
    """Test multi-select edge cases: invalid filtering, empty, and duplicates."""
    # Partial invalid values are filtered out, keeping valid ones
    page.goto(
        build_app_url(
            app_base_url,
            query={"bound_pills_multi": ["Red", "Invalid", "Blue"]},
        )
    )
    wait_for_app_loaded(page)
    expect_text(page, "bound_pills_multi: ['Red', 'Blue']")
    expect(page).to_have_url(
        re.compile(r"bound_pills_multi=Red&bound_pills_multi=Blue")
    )
    expect(page).not_to_have_url(re.compile(r"Invalid"))

    # All-invalid URL values clear to empty list and remove param
    page.goto(
        build_app_url(
            app_base_url,
            query={"bound_pills_multi": ["Invalid1", "Invalid2"]},
        )
    )
    wait_for_app_loaded(page)
    expect_text(page, "bound_pills_multi: []")
    expect(page).not_to_have_url(re.compile(r"bound_pills_multi="))

    # Empty URL param on multi-select with no default clears the URL
    page.goto(build_app_url(app_base_url, query={"bound_pills_multi": ""}))
    wait_for_app_loaded(page)
    expect_text(page, "bound_pills_multi: []")
    expect(page).not_to_have_url(re.compile(r"bound_pills_multi="))

    # Duplicate URL values are deduplicated
    page.goto(
        build_app_url(
            app_base_url,
            query={"bound_pills_multi": ["Red", "Blue", "Red"]},
        )
    )
    wait_for_app_loaded(page)
    expect_text(page, "bound_pills_multi: ['Red', 'Blue']")
    expect(page).to_have_url(
        re.compile(r"bound_pills_multi=Red&bound_pills_multi=Blue")
    )
    expect(page).not_to_have_url(
        re.compile(
            r"bound_pills_multi=Red&bound_pills_multi=Blue&bound_pills_multi=Red"
        )
    )


def test_pills_query_param_multi_empty_overrides_nonempty_default(
    page: Page, app_base_url: str
):
    """Test that empty URL param overrides a non-empty default to [] and persists."""
    page.goto(build_app_url(app_base_url, query={"bound_pills_multi_default": ""}))
    wait_for_app_loaded(page)

    expect_text(page, "bound_pills_multi_default: []")
    expect(page).to_have_url(re.compile(r"bound_pills_multi_default="))


def test_required_pills_behavior(app: Page):
    """Test required parameter behavior: deselection prevention, selection changes, and not-required baseline.

    Tests three scenarios in one aggregated test to reduce browser loads:
    1. required=True with default: prevents deselection but allows selection changes
    2. required=True without default: allows initial selection, then prevents deselection
    3. required=False (baseline): allows deselection
    """
    # --- Scenario 1: required=True with default ---
    required_pills = get_element_by_key(app, "pills_required_with_default")

    # Initial state: "Option A" is selected (from default)
    expect_text(app, "required_with_default: Option A")

    # Click on the selected option to try to deselect it - should be prevented
    get_pill_button(required_pills, "Option A").click()
    wait_for_app_run(app)
    expect_text(app, "required_with_default: Option A")

    # Click on a different option - changing selection should work
    get_pill_button(required_pills, "Option B").click()
    wait_for_app_run(app)
    expect_text(app, "required_with_default: Option B")

    # Try to deselect "Option B" by clicking it again - should be prevented
    get_pill_button(required_pills, "Option B").click()
    wait_for_app_run(app)
    expect_text(app, "required_with_default: Option B")

    # --- Scenario 2: required=True without default ---
    required_pills_no_default = get_element_by_key(
        app, "pills_required_without_default"
    )

    # Initial state: no selection (None)
    expect_text(app, "required_without_default: None")

    # Click to select an option
    get_pill_button(required_pills_no_default, "Option X").click()
    wait_for_app_run(app)
    expect_text(app, "required_without_default: Option X")

    # Try to deselect by clicking again - should be prevented
    get_pill_button(required_pills_no_default, "Option X").click()
    wait_for_app_run(app)
    expect_text(app, "required_without_default: Option X")

    # --- Scenario 3: required=False allows deselection ---
    not_required_pills = get_element_by_key(app, "pills_not_required")

    # Initial state: "Choice 1" is selected (from default)
    expect_text(app, "not_required: Choice 1")

    # Click on the selected option to deselect it
    get_pill_button(not_required_pills, "Choice 1").click()
    wait_for_app_run(app)

    # Value should be None - deselection is allowed
    expect_text(app, "not_required: None")


def test_pills_wrap_behavior(app: Page, assert_snapshot: ImageCompareFunction):
    """Test wrap layout and state behavior for pills.

    Covers:
    - wrap=False stays one row with local horizontal overflow
    - wrap=True / auto in vertical layout wrap to multiple rows
    - auto inside a horizontal container stays one row
    - selected option scrolls into view when wrap=False
    - toggling wrap preserves selection
    """
    false_group = get_button_group_options(app, "pills_wrap_false")
    true_group = get_button_group_options(app, "pills_wrap_true")
    auto_v_group = get_button_group_options(app, "pills_wrap_auto_vertical")
    auto_h_group = get_button_group_options(app, "pills_wrap_auto_h")
    selected_group = get_button_group_options(app, "pills_wrap_selected_into_view")
    stretch_group = get_button_group_options(app, "pills_wrap_false_stretch")

    def _height(group: Locator) -> float:
        box = group.bounding_box()
        assert box is not None, "Expected the option group to have a bounding box."
        return box["height"]

    # wrap=False: single row with local horizontal overflow. Poll heights so
    # first-paint / scroll-into-view layout does not flake the comparison.
    wait_until(app, lambda: _height(false_group) < _height(true_group))

    expect_button_group_overflows(false_group)
    # Overflow is local — the app scroll container must not gain horizontal scroll
    main = app.get_by_test_id("stMain")
    wait_until(
        app,
        lambda: main.evaluate("el => el.scrollWidth <= el.clientWidth") is True,
    )

    # Default (auto) in vertical layout wraps like wrap=True
    wait_until(app, lambda: _height(auto_v_group) > _height(false_group))

    # Default (auto) inside horizontal container stays one row and scrolls
    wait_until(app, lambda: _height(auto_h_group) < _height(true_group))
    expect_button_group_overflows(auto_h_group)

    expect_selected_option_in_view(selected_group)
    expect_button_group_overflows(stretch_group)

    assert_snapshot(
        get_element_by_key(app, "pills_wrap_false"),
        name="st_pills-wrap_false_scroll",
    )

    # Changing wrap must not reset widget state
    expect_text(app, "pills_wrap_preserve: Beta")
    click_toggle(app, "Enable wrap")
    wait_for_app_run(app)
    expect_text(app, "pills_wrap_preserve: Beta")


def test_pills_on_change_ignore(app: Page):
    """Test that on_change='ignore' suppresses rerun, updates bound query params
    on commit, and sends the buffered value on the next rerun.
    """
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_text(app, "ignore_pills: None")
    expect_text(app, "ignore_pills_multi: []")
    # Empty selection equals the default, so the param is omitted.
    expect(app).not_to_have_url(re.compile(r"ignore_pills="))
    expect(app).not_to_have_url(re.compile(r"ignore_pills_multi="))

    ignore_single = get_element_by_key(app, "ignore_pills")
    ignore_multi = get_element_by_key(app, "ignore_pills_multi")

    # Single select updates the URL without rerunning the app.
    get_pill_button(ignore_single, "beta").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 2", exact=True)).not_to_be_visible()
    expect(get_pill_button(ignore_single, "beta")).to_be_checked()
    expect_text(app, "ignore_pills: None")
    expect(app).to_have_url(re.compile(r"[?&]ignore_pills=beta"))

    # Single deselect (toggle off) clears the param without rerunning.
    get_pill_button(ignore_single, "beta").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(get_pill_button(ignore_single, "beta")).not_to_be_checked()
    expect_text(app, "ignore_pills: None")
    expect(app).not_to_have_url(re.compile(r"ignore_pills="))

    # Reselect so the buffered value is non-empty.
    get_pill_button(ignore_single, "beta").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_text(app, "ignore_pills: None")
    expect(app).to_have_url(re.compile(r"[?&]ignore_pills=beta"))

    # Multi add. Assert each repeated param so order cannot flake.
    get_pill_button(ignore_multi, "Red").click()
    wait_for_app_run(app)
    get_pill_button(ignore_multi, "Green").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_text(app, "ignore_pills_multi: []")
    expect(app).to_have_url(re.compile(r"ignore_pills_multi=Red"))
    expect(app).to_have_url(re.compile(r"ignore_pills_multi=Green"))
    # Multi-select pills expose the selected state with data-selected.
    expect(get_pill_button(ignore_multi, "Red")).to_have_attribute(
        "data-selected", "true"
    )
    expect(get_pill_button(ignore_multi, "Green")).to_have_attribute(
        "data-selected", "true"
    )

    # Multi remove.
    get_pill_button(ignore_multi, "Green").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_text(app, "ignore_pills_multi: []")
    expect(app).to_have_url(re.compile(r"ignore_pills_multi=Red"))
    expect(app).not_to_have_url(re.compile(r"ignore_pills_multi=Green"))
    expect(get_pill_button(ignore_multi, "Green")).not_to_have_attribute(
        "data-selected"
    )

    # Click Green again so the buffered list is Red and Green.
    get_pill_button(ignore_multi, "Green").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_text(app, "ignore_pills_multi: []")

    # A later rerun delivers both buffered values.
    app.get_by_role("button", name="Apply ignore pills", exact=True).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 2", exact=True)).to_be_visible()
    expect_text(app, "ignore_pills: beta")
    expect_text(app, "ignore_pills_multi: ['Red', 'Green']")
    expect_text(app, "Applied ignore pills: beta")
    expect_text(app, "Applied ignore multi pills: ['Red', 'Green']")

    # Bound ignore-mode values persist across reload via the URL.
    app.reload()
    wait_for_app_loaded(app)
    expect(get_pill_button(ignore_single, "beta")).to_be_checked()
    expect(get_pill_button(ignore_multi, "Red")).to_have_attribute(
        "data-selected", "true"
    )
    expect(get_pill_button(ignore_multi, "Green")).to_have_attribute(
        "data-selected", "true"
    )
    expect_text(app, "ignore_pills: beta")
    expect_text(app, "ignore_pills_multi: ['Red', 'Green']")


def test_pills_size_presets_match_snapshot(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Capture all size presets together so relative-height regressions are visible."""
    size_row = get_element_by_key(themed_app, "pills_sizes")
    expect(size_row.get_by_test_id("stButtonGroup")).to_have_count(3)
    assert_snapshot(size_row, name="st_pills-sizes")


def test_pills_size_layout(app: Page):
    """Options keep their preset height, stay aligned and truncate long labels."""
    # Expected option heights in px at the default 16px root font size.
    expected_heights = {"small": 24, "medium": 32, "large": 40}
    for size, expected_height in expected_heights.items():
        option = get_button_group(app, f"pills_size_{size}").locator("button").first
        expect(option).to_be_visible()
        box = option.bounding_box()
        assert box is not None
        assert box["height"] == pytest.approx(expected_height, abs=0.5)

    # Compact groups must not add wrapper height that misaligns horizontal rows.
    centers = []
    for key in ["compact_text", "compact_icon", "compact_multi"]:
        option = get_button_group(app, key).locator("button").first
        box = option.bounding_box()
        assert box is not None
        assert box["height"] == pytest.approx(24, abs=0.5)
        centers.append(box["y"] + box["height"] / 2)
    assert max(centers) - min(centers) < 0.5

    # A compact option truncates a long label instead of growing taller.
    option = get_button_group(app, "compact_long_label").locator("button").first
    box = option.bounding_box()
    assert box is not None
    assert box["height"] == pytest.approx(24, abs=0.5)
    assert box["width"] <= 150.5


def test_pills_select_options_with_normalized_icon_labels(app: Page):
    """A label the browser rebuilds around its icon still selects its option.

    The browser sends "🔥 Fire" for the label "🔥 Fire " and "🔥 Hot" for
    "🔥- Hot", and the server reads each as its option. " Ice" has no icon, so
    the browser sends it unchanged.
    """
    pills = get_button_group(app, "icon_label_pills")
    expect_text(app, "icon_label_pills: None")

    get_pill_button(pills, "Fire").click()
    wait_for_app_run(app)
    expect_text(app, "icon_label_pills: fire")
    expect(get_pill_button(pills, "Fire")).to_have_attribute("data-selected", "true")

    get_pill_button(pills, "Hot").click()
    wait_for_app_run(app)
    expect_text(app, "icon_label_pills: hot")
    expect(get_pill_button(pills, "Hot")).to_have_attribute("data-selected", "true")

    get_pill_button(pills, "Ice").click()
    wait_for_app_run(app)
    expect_text(app, "icon_label_pills: ice")
    expect(get_pill_button(pills, "Ice")).to_have_attribute("data-selected", "true")
    expect(get_pill_button(pills, "Hot")).not_to_have_attribute("data-selected", "true")
