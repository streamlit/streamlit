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
    get_markdown,
    get_segment_button,
)


def _assert_hover_border_snapshot(
    *,
    page: Page,
    key: str,
    hovered_option: str,
    expected_selection_text: str,
    snapshot_name: str,
    assert_snapshot: ImageCompareFunction,
) -> None:
    button_group = get_button_group(page, key)
    button_group.scroll_into_view_if_needed()

    expect_markdown(page, expected_selection_text)
    get_segment_button(button_group, hovered_option).hover()
    # Negative regression check: Hovering must not change widget state.
    expect_markdown(page, expected_selection_text)
    assert_snapshot(button_group, name=snapshot_name)


def _assert_focus_visible_border_snapshot(
    *,
    page: Page,
    key: str,
    focused_option: str,
    expected_selection_text: str,
    snapshot_name: str,
    assert_snapshot: ImageCompareFunction,
) -> None:
    button_group = get_button_group(page, key)
    button_group.scroll_into_view_if_needed()

    expect_markdown(page, expected_selection_text)
    # Ensure keyboard modality before moving focus to capture :focus-visible styles.
    page.keyboard.press("Tab")
    focused_button = get_segment_button(button_group, focused_option)
    focused_button.focus()
    expect(focused_button).to_be_focused()
    # Negative regression check: Keyboard focus must not change widget state.
    expect_markdown(page, expected_selection_text)
    class_name = re.sub(r"[^a-zA-Z0-9_-]", "-", key.strip())
    # Add a small bottom padding so focus-visible ring overflow is fully captured.
    style = (
        f".st-key-{class_name} [data-testid='stButtonGroup'] {{ padding-bottom: 4px; }}"
    )
    assert_snapshot(button_group, name=snapshot_name, style=style)


def test_click_multiple_segmented_control_button_and_take_snapshot(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test multi-select segmented control and take a screenshot.

    Click on the same button multiple times to test unselect.
    """

    segmented_control = get_button_group(
        themed_app, "segmented_control_multi_selection"
    )
    get_segment_button(segmented_control, "Foobar").click()
    wait_for_app_run(themed_app)

    # click on second element to test multiselect
    get_segment_button(segmented_control, "Charts").click()
    wait_for_app_run(themed_app)
    expect_markdown(themed_app, "Multi selection: ['Foobar', '📊 Charts']")

    # click on same element to test unselect
    get_segment_button(segmented_control, "Charts").click()
    wait_for_app_run(themed_app)
    expect_markdown(themed_app, "Multi selection: ['Foobar']")

    # click on same element and take screenshot of multiple selected segmented control buttons
    get_segment_button(segmented_control, "Charts").click()
    # take away hover focus of button
    themed_app.get_by_test_id("stApp").click(position={"x": 0, "y": 0})
    wait_for_app_run(themed_app)
    expect_markdown(themed_app, "Multi selection: ['Foobar', '📊 Charts']")

    assert_snapshot(segmented_control, name="st_segmented_control-multiselect")


def test_click_single_segment_and_take_snapshot(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test single select segmented control and take a screenshot.

    Click on same element to test unselect.
    Click on two different elements to validate single select.
    """

    segmented_control = get_button_group(
        themed_app, "segmented_control_single_selection"
    )
    get_segment_button(segmented_control, "Foobar").click()
    text = get_markdown(themed_app, "Single selection: Foobar")
    expect(text).to_be_visible()

    assert_snapshot(segmented_control, name="st_segmented_control-singleselect")

    # take away hover focus of button
    themed_app.get_by_test_id("stApp").click(position={"x": 0, "y": 0})
    wait_for_app_run(themed_app)
    text = get_markdown(themed_app, "Single selection: Foobar")
    expect(text).to_be_visible()

    # test unselect in single-select mode
    get_segment_button(segmented_control, "Foobar").click()
    text = get_markdown(themed_app, "Single selection: None")
    expect(text).to_be_visible()


def test_hovered_segmented_control_border_regression_snapshot(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test border layering for hovered segmented control buttons.

    Covers neutral, edge, active-adjacent hover states and keyboard focus-visible.
    """
    _assert_hover_border_snapshot(
        page=themed_app,
        key="segmented_control_hover_border_multi",
        hovered_option="East",
        expected_selection_text="Hover border multi selection: []",
        snapshot_name="st_segmented_control-hover_border_multi",
        assert_snapshot=assert_snapshot,
    )
    _assert_hover_border_snapshot(
        page=themed_app,
        key="segmented_control_hover_border_single",
        hovered_option="East",
        expected_selection_text="Hover border single selection: North",
        snapshot_name="st_segmented_control-hover_border_single_selected_adjacent",
        assert_snapshot=assert_snapshot,
    )
    _assert_hover_border_snapshot(
        page=themed_app,
        key="segmented_control_hover_border_multi",
        hovered_option="West",
        expected_selection_text="Hover border multi selection: []",
        snapshot_name="st_segmented_control-hover_border_multi_last",
        assert_snapshot=assert_snapshot,
    )
    _assert_focus_visible_border_snapshot(
        page=themed_app,
        key="segmented_control_hover_border_single",
        focused_option="East",
        expected_selection_text="Hover border single selection: North",
        snapshot_name="st_segmented_control-focus_visible_single_selected_adjacent",
        assert_snapshot=assert_snapshot,
    )


def test_adjacent_selected_segmented_control_inner_border_regression_snapshot(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Ensure adjacent selected segments keep their inner border visible."""
    button_group = get_button_group(
        themed_app, "segmented_control_adjacent_selected_border_multi"
    )
    button_group.scroll_into_view_if_needed()

    expect_markdown(
        themed_app,
        "Adjacent selected border multi selection: ['North', 'East']",
    )

    assert_snapshot(
        button_group,
        name="st_segmented_control-adjacent_selected_inner_border",
    )


def _is_top_most_at(locator: Locator, x: float, y: float) -> bool:
    """Return whether the element hit at viewport point (x, y) is inside locator."""
    return bool(
        locator.evaluate(
            "(el, [x, y]) => el.contains(document.elementFromPoint(x, y))", [x, y]
        )
    )


def test_element_toolbar_renders_above_selected_segment(app: Page):
    """Ensure an element toolbar paints above the selected segment it overlaps."""
    container = get_element_by_key(app, "segmented_control_toolbar_overlap")
    container.scroll_into_view_if_needed()
    selected_segment = get_segment_button(
        get_button_group(app, "segmented_control_toolbar_overlap_sc"), "Right"
    )
    expect(selected_segment).to_have_attribute("data-selected", "true")

    toolbar = container.get_by_test_id("stElementToolbar")
    dataframe = container.get_by_test_id("stDataFrame")
    expect(toolbar).to_have_css("opacity", "0")

    # Negative check: the hidden toolbar overlaps the top of the dataframe
    # header but must not take clicks from it.
    hidden_button_box = toolbar.get_by_role("button", name="Fullscreen").bounding_box()
    dataframe_box = dataframe.bounding_box()
    assert hidden_button_box is not None
    assert dataframe_box is not None
    hidden_x = hidden_button_box["x"] + hidden_button_box["width"] / 2
    hidden_y = hidden_button_box["y"] + hidden_button_box["height"] / 2
    assert hidden_y > dataframe_box["y"]
    assert not _is_top_most_at(toolbar, hidden_x, hidden_y)

    dataframe.hover()
    expect(toolbar).to_have_css("opacity", "1")

    toolbar_box = toolbar.get_by_test_id(
        "stElementToolbarButtonContainer"
    ).bounding_box()
    segment_box = selected_segment.bounding_box()
    assert toolbar_box is not None
    assert segment_box is not None
    left = max(toolbar_box["x"], segment_box["x"])
    right = min(
        toolbar_box["x"] + toolbar_box["width"],
        segment_box["x"] + segment_box["width"],
    )
    top = max(toolbar_box["y"], segment_box["y"])
    bottom = min(
        toolbar_box["y"] + toolbar_box["height"],
        segment_box["y"] + segment_box["height"],
    )
    # The scenario only covers the regression if the toolbar overlaps the segment.
    assert left < right
    assert top < bottom

    # If the selected segment painted over the toolbar (the bug),
    # elementFromPoint would return the segment instead of a toolbar node.
    # Retry because the z-index switches in after the slide-in transition.
    wait_until(
        app,
        lambda: _is_top_most_at(toolbar, (left + right) / 2, (top + bottom) / 2),
    )

    # Negative check: the raised toolbar must not take clicks on the top edge
    # of its own dataframe.
    toolbar_center_x = toolbar_box["x"] + toolbar_box["width"] / 2
    assert not _is_top_most_at(toolbar, toolbar_center_x, dataframe_box["y"] + 2)


def test_click_single_icon_segment_and_take_snapshot(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test icon only segmented control (via format_func) and take a screenshot.

    Click on same element to test unselect.
    Click on two different elements to validate single select.
    """
    segmented_control = get_button_group(
        themed_app, "segmented_control_single_icon_selection"
    )

    # the icon's span element has the respective text
    # (e.g. :material/zoom_out_map: -> zoom_out_map)
    get_segment_button(segmented_control, "zoom_out_map").click()
    text = get_markdown(themed_app, "Single icon selection: 3")
    expect(text).to_be_visible()

    get_segment_button(segmented_control, "zoom_in").click()
    text = get_markdown(themed_app, "Single icon selection: 1")
    expect(text).to_be_visible()

    assert_snapshot(
        segmented_control, name="st_segmented_control-singleselect_icon_only"
    )

    # take away hover focus of button
    themed_app.get_by_test_id("stApp").click(position={"x": 0, "y": 0})
    wait_for_app_run(themed_app)
    text = get_markdown(themed_app, "Single icon selection: 1")
    expect(text).to_be_visible()

    # test unselect in single-select mode
    get_segment_button(segmented_control, "zoom_in").click()
    text = get_markdown(themed_app, "Single icon selection: None")
    expect(text).to_be_visible()


def test_pass_default_selections(app: Page):
    """Test that passed defaults are rendered correctly."""
    expect_prefixed_markdown(app, "Segmented control with default options:", "[]")

    click_checkbox(app, "Set default values")
    wait_for_app_run(app)
    expect_prefixed_markdown(
        app,
        "Segmented control with default options:",
        "['🧰 General widgets', '🎥 Video']",
    )

    click_checkbox(app, "Set default values")
    wait_for_app_run(app)
    expect_prefixed_markdown(app, "Segmented control with default options:", "[]")


def test_selection_via_on_change_callback(app: Page):
    """Test that the on_change callback is triggered when a segmented control butoon is clicked."""
    segmented_control = get_button_group(app, "segmented_control_on_change")
    get_segment_button(segmented_control, "Sadness").click()
    wait_for_app_run(app)
    expect_markdown(app, "on_change selection: Sadness")
    expect(segmented_control.get_by_text("Select an emotion:")).to_be_visible()


def test_segmented_control_are_disabled_and_label_collapsed(app: Page):
    segmented_control = get_button_group(app, "segmented_control_disabled")
    for button in segmented_control.locator("button").all():
        expect(button).to_have_js_property("disabled", True)
    selected_button = get_segment_button(segmented_control, "Sadness")
    selected_button.click(force=True)
    wait_for_app_run(app)
    expect(selected_button).not_to_have_css(
        "color", re.compile(r"rgb\(\d+, \d+, \d+\)")
    )
    expect_markdown(app, "segmented-control-disabled: None")
    expect(segmented_control.get_by_text("Select an emotion:")).not_to_be_visible()


def test_segmented_control_work_in_forms(app: Page):
    expect_markdown(app, "segmented-control-in-form: []")
    segmented_control = get_button_group(app, "segmented_control_in_form")
    get_segment_button(segmented_control, "Sadness").click()
    click_form_button(app, "Submit")
    wait_for_app_run(app)
    expect_markdown(app, "segmented-control-in-form: ['Sadness']")


def test_segmented_control_work_with_fragments(app: Page):
    expect_markdown(app, "segmented-control-in-fragment: None")
    segmented_control = get_button_group(app, "segmented_control_in_fragment")
    get_segment_button(segmented_control, "Sadness").click()
    wait_for_app_run(app)
    expect_markdown(app, "segmented-control-in-fragment: Sadness")
    expect(app.get_by_text("Runs: 1")).to_be_visible()


def test_segmented_control_remount_keep_value(app: Page):
    expect_markdown(app, "segmented-control-after-sleep: None")
    segmented_control = get_button_group(app, "segmented_control_after_sleep")
    selected_button = get_segment_button(segmented_control, "Sadness")
    selected_button.click()
    wait_for_app_run(app)
    expect_markdown(app, "segmented-control-after-sleep: Sadness")
    click_button(app, "Create some elements to unmount component")
    expect_markdown(app, "segmented-control-after-sleep: Sadness")


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    check_top_level_class(app, "stButtonGroup")


def test_custom_css_class_via_key(app: Page):
    """Test that the element can have a custom css class via the key argument."""
    expect(get_element_by_key(app, "segmented_control_multi_selection")).to_be_visible()


def test_help_tooltip(app: Page):
    expect_help_tooltip(
        app,
        get_button_group(app, "segmented_control_multi_selection"),
        "You can choose multiple options",
    )


def test_segmented_control_width_examples(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test segmented control with different width configurations."""

    content_segmented_control = get_button_group(app, "segmented_control_content_width")
    assert_snapshot(
        content_segmented_control, name="st_segmented_control-width_content"
    )

    stretch_segmented_control = get_button_group(app, "segmented_control_stretch_width")
    assert_snapshot(
        stretch_segmented_control, name="st_segmented_control-width_stretch"
    )

    segmented_control_300px = get_button_group(app, "segmented_control_300px_width")
    assert_snapshot(segmented_control_300px, name="st_segmented_control-width_300px")


def test_dynamic_segmented_control_props(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the segmented control can be updated dynamically while keeping the state.

    This tests that:
    1. Options can be changed dynamically when a key is provided
    2. Format function can be changed dynamically
    3. Selection resets to default when selected value is removed from options
    4. Selection is preserved when the selected value exists in new options

    Note: When using dynamic options with a key, the selection is preserved only
    if the formatted value (after applying format_func) exists in the new options.

    Initial options: [apple, banana, mango, orange] with format_func=capitalize, default=apple
    Updated options: [mango, papaya, grape, apple] with format_func=capitalize, default=papaya
    """
    dynamic_segmented = get_element_by_key(app, "dynamic_segmented_control_with_key")
    expect(dynamic_segmented).to_be_visible()

    # Initial state
    expect(dynamic_segmented).to_contain_text("Initial dynamic segmented control")
    assert_snapshot(dynamic_segmented, name="st_segmented_control-dynamic_initial")
    expect_prefixed_markdown(app, "Initial segmented control value:", "apple")

    # Check that the help tooltip is correct:
    expect_help_tooltip(app, dynamic_segmented, "initial help")

    # --- Test 1: Selection RESETS when value is removed from options ---
    # Select "banana" (only exists in initial options, NOT in updated)
    get_segment_button(dynamic_segmented, "Banana").click()
    wait_for_app_run(app)
    expect_prefixed_markdown(app, "Initial segmented control value:", "banana")

    # Toggle to update props - options change from [apple, banana, mango, orange]
    # to [mango, papaya, grape, apple]. "banana" is NOT in updated options.
    click_toggle(app, "Update segmented control props")

    # Updated segmented control is visible
    expect(dynamic_segmented).to_contain_text("Updated dynamic segmented control")

    # Selection should RESET to "papaya" (default) since "banana" is not in updated options
    expect_prefixed_markdown(app, "Updated segmented control value:", "papaya")
    # Negative assertion: ensure "banana" is NOT selected after toggle (regression check)
    expect(dynamic_segmented).not_to_contain_text("Banana")

    dynamic_segmented.scroll_into_view_if_needed()
    assert_snapshot(dynamic_segmented, name="st_segmented_control-dynamic_updated")

    # Check that the help tooltip is correct:
    expect_help_tooltip(app, dynamic_segmented, "updated help")

    # --- Test 2: Selection PRESERVED when value exists in both option sets ---
    # Select "mango" - it exists in BOTH option sets at different indices:
    # Initial: index 2 (displayed "Mango"), Updated: index 0 (displayed "Mango")
    # Neither is the default. This ensures we're testing true preservation.
    get_segment_button(dynamic_segmented, "Mango").click()
    wait_for_app_run(app)
    expect_prefixed_markdown(app, "Updated segmented control value:", "mango")

    # Toggle back to initial options - "mango" exists in initial too
    click_toggle(app, "Update segmented control props")
    expect(dynamic_segmented).to_contain_text("Initial dynamic segmented control")

    # Selection should be PRESERVED since "mango" is in both option sets
    # If this was reset, it would show "apple" (initial default), not "mango"
    expect_prefixed_markdown(app, "Initial segmented control value:", "mango")


# --- Query parameter binding tests ---


def test_segmented_control_query_param_seeding_single(page: Page, app_base_url: str):
    """Test that single-select segmented control can be seeded from URL."""
    page.goto(build_app_url(app_base_url, query={"bound_sc": "dog"}))
    wait_for_app_loaded(page)

    expect_text(page, "bound_sc: dog")
    expect(page).to_have_url(re.compile(r"\?bound_sc=dog"))


def test_segmented_control_query_param_updates_url(app: Page):
    """Test that selecting a segment updates the URL."""
    bound_group = get_element_by_key(app, "bound_sc")
    get_segment_button(bound_group, "cat").click()
    wait_for_app_run(app)

    expect_text(app, "bound_sc: cat")
    expect(app).to_have_url(re.compile(r"\?bound_sc=cat"))

    # Deselect (toggle off) clears URL param
    get_segment_button(bound_group, "cat").click()
    wait_for_app_run(app)

    expect_text(app, "bound_sc: None")
    expect(app).not_to_have_url(re.compile(r"bound_sc="))


def test_segmented_control_query_param_edge_cases(page: Page, app_base_url: str):
    """Smoke test: invalid value handling for single and multi-select."""
    # Single-select: invalid URL reverts to default (None when no default)
    page.goto(build_app_url(app_base_url, query={"bound_sc": "Invalid"}))
    wait_for_app_loaded(page)
    expect_text(page, "bound_sc: None")
    expect(page).not_to_have_url(re.compile(r"bound_sc="))

    # Multi-select: partial invalid values filtered, valid ones kept
    page.goto(
        build_app_url(
            app_base_url,
            query={"bound_sc_multi": ["Red", "Invalid", "Blue"]},
        )
    )
    wait_for_app_loaded(page)
    expect_text(page, "bound_sc_multi: ['Red', 'Blue']")
    expect(page).to_have_url(re.compile(r"bound_sc_multi=Red&bound_sc_multi=Blue"))
    expect(page).not_to_have_url(re.compile(r"Invalid"))

    # Multi-select: all-invalid clears to empty list
    page.goto(
        build_app_url(
            app_base_url,
            query={"bound_sc_multi": ["Invalid1", "Invalid2"]},
        )
    )
    wait_for_app_loaded(page)
    expect_text(page, "bound_sc_multi: []")
    expect(page).not_to_have_url(re.compile(r"bound_sc_multi="))


def test_segmented_control_query_param_default_override(page: Page, app_base_url: str):
    """Test that URL overrides default, and reverting to default clears URL param."""
    page.goto(build_app_url(app_base_url, query={"bound_sc_default": "Blue"}))
    wait_for_app_loaded(page)

    expect_text(page, "bound_sc_default: Blue")
    expect(page).to_have_url(re.compile(r"bound_sc_default=Blue"))

    bound_group = get_element_by_key(page, "bound_sc_default")
    get_segment_button(bound_group, "Red").click()
    wait_for_app_run(page)

    expect_text(page, "bound_sc_default: Red")
    expect(page).not_to_have_url(re.compile(r"bound_sc_default="))


# --- Required parameter tests ---


def test_required_segmented_control_behavior(app: Page):
    """Test required parameter behavior: deselection prevention, selection changes, and not-required baseline.

    Tests three scenarios in one aggregated test to reduce browser loads:
    1. required=True with default: prevents deselection but allows selection changes
    2. required=True without default: allows initial selection, then prevents deselection
    3. required=False (baseline): allows deselection
    """
    # --- Scenario 1: required=True with default ---
    required_sc = get_element_by_key(app, "sc_required_with_default")

    # Initial state: "Mode A" is selected (from default)
    expect_text(app, "required_sc_with_default: Mode A")

    # Click on the selected option to try to deselect it - should be prevented
    get_segment_button(required_sc, "Mode A").click()
    wait_for_app_run(app)
    expect_text(app, "required_sc_with_default: Mode A")

    # Click on a different option - changing selection should work
    get_segment_button(required_sc, "Mode B").click()
    wait_for_app_run(app)
    expect_text(app, "required_sc_with_default: Mode B")

    # Try to deselect "Mode B" by clicking it again - should be prevented
    get_segment_button(required_sc, "Mode B").click()
    wait_for_app_run(app)
    expect_text(app, "required_sc_with_default: Mode B")

    # --- Scenario 2: required=True without default ---
    required_sc_no_default = get_element_by_key(app, "sc_required_without_default")

    # Initial state: no selection (None)
    expect_text(app, "required_sc_without_default: None")

    # Click to select an option
    get_segment_button(required_sc_no_default, "View").click()
    wait_for_app_run(app)
    expect_text(app, "required_sc_without_default: View")

    # Try to deselect by clicking again - should be prevented
    get_segment_button(required_sc_no_default, "View").click()
    wait_for_app_run(app)
    expect_text(app, "required_sc_without_default: View")

    # --- Scenario 3: required=False allows deselection ---
    not_required_sc = get_element_by_key(app, "sc_not_required")

    # Initial state: "Item 1" is selected (from default)
    expect_text(app, "not_required_sc: Item 1")

    # Click on the selected option to deselect it
    get_segment_button(not_required_sc, "Item 1").click()
    wait_for_app_run(app)

    # Value should be None - deselection is allowed
    expect_text(app, "not_required_sc: None")


def test_segmented_control_wrap_behavior(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test wrap layout and state behavior for segmented control.

    Covers:
    - wrap=False stays one row with local horizontal overflow
    - auto inside a horizontal container stays one row
    - selected option scrolls into view when wrap=False
    - toggling wrap preserves selection
    """
    false_group = get_button_group_options(app, "sc_wrap_false")
    auto_h_group = get_button_group_options(app, "sc_wrap_auto_h")
    selected_group = get_button_group_options(app, "sc_wrap_selected_into_view")

    expect_button_group_overflows(false_group)
    # Overflow is local — the app scroll container must not gain horizontal scroll
    main = app.get_by_test_id("stMain")
    wait_until(
        app,
        lambda: main.evaluate("el => el.scrollWidth <= el.clientWidth") is True,
    )

    expect_button_group_overflows(auto_h_group)
    expect_selected_option_in_view(selected_group)

    assert_snapshot(
        get_element_by_key(app, "sc_wrap_false"),
        name="st_segmented_control-wrap_false_scroll",
    )

    # Changing wrap must not reset widget state
    expect_text(app, "sc_wrap_preserve: Beta")
    click_toggle(app, "Enable SC wrap")
    wait_for_app_run(app)
    expect_text(app, "sc_wrap_preserve: Beta")


def test_segmented_control_on_change_ignore(app: Page):
    """Test that on_change='ignore' suppresses rerun, updates bound query params
    on commit, and sends the buffered value on the next rerun.
    """
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_text(app, "ignore_sc: None")
    expect_text(app, "ignore_sc_multi: []")
    # Empty selection equals the default, so the param is omitted.
    expect(app).not_to_have_url(re.compile(r"ignore_sc="))
    expect(app).not_to_have_url(re.compile(r"ignore_sc_multi="))

    ignore_single = get_element_by_key(app, "ignore_sc")
    ignore_multi = get_element_by_key(app, "ignore_sc_multi")

    # Single select updates the URL without rerunning the app.
    get_segment_button(ignore_single, "beta").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 2", exact=True)).not_to_be_visible()
    expect(get_segment_button(ignore_single, "beta")).to_have_attribute(
        "data-selected", "true"
    )
    expect_text(app, "ignore_sc: None")
    expect(app).to_have_url(re.compile(r"[?&]ignore_sc=beta"))

    # Single deselect (toggle off) clears the param without rerunning.
    get_segment_button(ignore_single, "beta").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(get_segment_button(ignore_single, "beta")).not_to_have_attribute(
        "data-selected"
    )
    expect_text(app, "ignore_sc: None")
    expect(app).not_to_have_url(re.compile(r"ignore_sc="))

    # Reselect so the buffered value is non-empty.
    get_segment_button(ignore_single, "beta").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_text(app, "ignore_sc: None")
    expect(app).to_have_url(re.compile(r"[?&]ignore_sc=beta"))

    # Multi add. Assert each repeated param so order cannot flake.
    get_segment_button(ignore_multi, "Red").click()
    wait_for_app_run(app)
    get_segment_button(ignore_multi, "Green").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_text(app, "ignore_sc_multi: []")
    expect(app).to_have_url(re.compile(r"ignore_sc_multi=Red"))
    expect(app).to_have_url(re.compile(r"ignore_sc_multi=Green"))
    expect(get_segment_button(ignore_multi, "Red")).to_have_attribute(
        "data-selected", "true"
    )
    expect(get_segment_button(ignore_multi, "Green")).to_have_attribute(
        "data-selected", "true"
    )

    # Multi remove.
    get_segment_button(ignore_multi, "Green").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_text(app, "ignore_sc_multi: []")
    expect(app).to_have_url(re.compile(r"ignore_sc_multi=Red"))
    expect(app).not_to_have_url(re.compile(r"ignore_sc_multi=Green"))
    expect(get_segment_button(ignore_multi, "Green")).not_to_have_attribute(
        "data-selected"
    )

    # Click Green again so the buffered list is Red and Green.
    get_segment_button(ignore_multi, "Green").click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_text(app, "ignore_sc_multi: []")

    # A later rerun delivers both buffered values.
    app.get_by_role("button", name="Apply ignore segmented control", exact=True).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 2", exact=True)).to_be_visible()
    expect_text(app, "ignore_sc: beta")
    expect_text(app, "ignore_sc_multi: ['Red', 'Green']")
    expect_text(app, "Applied ignore segmented control: beta")
    expect_text(app, "Applied ignore multi segmented control: ['Red', 'Green']")

    # Bound ignore-mode values persist across reload via the URL.
    app.reload()
    wait_for_app_loaded(app)
    expect(get_segment_button(ignore_single, "beta")).to_have_attribute(
        "data-selected", "true"
    )
    expect(get_segment_button(ignore_multi, "Red")).to_have_attribute(
        "data-selected", "true"
    )
    expect(get_segment_button(ignore_multi, "Green")).to_have_attribute(
        "data-selected", "true"
    )
    expect_text(app, "ignore_sc: beta")
    expect_text(app, "ignore_sc_multi: ['Red', 'Green']")


def test_segmented_control_size_presets_match_snapshot(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Capture all four presets together so relative-height regressions are visible."""
    size_row = get_element_by_key(themed_app, "segmented_control_sizes")
    expect(size_row.get_by_test_id("stButtonGroup")).to_have_count(4)
    assert_snapshot(size_row, name="st_segmented_control-sizes")


def test_segmented_control_size_presets_set_option_height(app: Page):
    """Each size sets its own option height in rem at the default root font size."""
    expected_heights = {"xsmall": 24, "small": 28, "medium": 32, "large": 40}
    for size, expected_height in expected_heights.items():
        option = (
            get_button_group(app, f"segmented_control_size_{size}")
            .locator("button")
            .first
        )
        box = option.bounding_box()
        assert box is not None
        assert box["height"] == pytest.approx(expected_height, abs=0.5)


def test_compact_segmented_control_are_vertically_aligned_in_centered_row(app: Page):
    """Compact groups must not add wrapper height that misaligns horizontal rows."""
    centers = []
    for key in ["compact_text", "compact_icon", "compact_multi"]:
        option = get_button_group(app, key).locator("button").first
        box = option.bounding_box()
        assert box is not None
        assert box["height"] == pytest.approx(24, abs=0.5)
        centers.append(box["y"] + box["height"] / 2)
    assert max(centers) - min(centers) < 0.5


def test_compact_segmented_control_option_keeps_height_with_long_label(app: Page):
    """A compact option truncates a long label instead of growing taller."""
    option = get_button_group(app, "compact_long_label").locator("button").first
    expect(option).to_be_visible()
    box = option.bounding_box()
    assert box is not None
    assert box["height"] == pytest.approx(24, abs=0.5)
    assert box["width"] <= 150.5
