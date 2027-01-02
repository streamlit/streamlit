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

from e2e_playwright.conftest import ImageCompareFunction, wait_for_app_run
from e2e_playwright.shared.app_utils import (
    check_top_level_class,
    click_button,
    click_checkbox,
    click_form_button,
    click_toggle,
    expect_label_truncated,
    expect_markdown,
    expect_prefixed_markdown,
    get_element_by_key,
    get_selectbox,
    get_text_input,
    reset_hovering,
    select_selectbox_option,
    type_time,
)


@pytest.mark.performance
def test_form_input_performance(app: Page):
    """Tests the re-render performance when typing in an input that is in a form."""
    form_1 = app.get_by_test_id("stForm").nth(0)
    form_1.get_by_test_id("stTextArea").locator("textarea").press_sequentially(
        "this is some text", delay=100
    )
    wait_for_app_run(app)


def change_widget_values(app: Page):
    """Change the checkbox value."""
    # Get the first form:
    form_1 = app.get_by_test_id("stForm").nth(0)
    click_checkbox(app, "Checkbox")

    # Change the date input value.
    form_1.get_by_test_id("stDateInput").get_by_test_id("stDateInputField").get_by_role(
        "spinbutton"
    ).first.click()
    app.get_by_test_id("stDateInputCalendar").get_by_label(
        "Wednesday, July 17, 2019"
    ).click()

    # Change the multiselect value.
    form_1.get_by_test_id("stMultiSelect").locator("input").click()
    app.get_by_role("option").first.click()

    # Change the number input value.
    form_1.get_by_test_id("stNumberInput").locator("input").fill("42")

    # Change the radio value.
    form_1.get_by_test_id("stRadio").get_by_test_id("stRadioOption").nth(1).click(
        force=True
    )

    # Change the selectbox value.
    select_selectbox_option(app, "Selectbox", "bar")

    # Change the select slider value.
    form_1.get_by_test_id("stSlider").nth(0).get_by_role("slider").press("ArrowRight")

    # Change the slider value.
    form_1.get_by_test_id("stSlider").nth(1).get_by_role("slider").press("ArrowRight")

    # Change the text area value.
    form_1.get_by_test_id("stTextArea").locator("textarea").fill("bar")

    # Change the text input value.
    form_1.get_by_test_id("stTextInput").locator("input").fill("bar")

    # Change the time input value.
    time_display = form_1.get_by_test_id("stTimeInput").get_by_test_id(
        "stTimeInputTimeDisplay"
    )
    type_time(time_display, "00", "00")

    # Change the toggle value.
    click_toggle(app, "Toggle Input")


def test_does_not_change_values_before_form_submitted(app: Page):
    """Query for markdown elements after the form."""
    markdown_elements = app.get_by_test_id("stMarkdown")

    # Change widget values without submitting the form.
    change_widget_values(app)

    # Assert that the values did not change.
    expect(markdown_elements.nth(0)).to_have_text("Checkbox: False")
    expect(markdown_elements.nth(1)).to_have_text("Date Input: 2019-07-06")
    expect(markdown_elements.nth(2)).to_have_text("Multiselect: foo")
    expect(markdown_elements.nth(3)).to_have_text("Number Input: 0.0")
    expect(markdown_elements.nth(4)).to_have_text("Radio: foo")
    expect(markdown_elements.nth(5)).to_have_text("Selectbox: foo")
    expect(markdown_elements.nth(6)).to_have_text("Select Slider: foo")
    expect(markdown_elements.nth(7)).to_have_text("Slider: 0")
    expect(markdown_elements.nth(8)).to_have_text("Text Area: foo")
    expect(markdown_elements.nth(9)).to_have_text("Text Input: foo")
    expect(markdown_elements.nth(10)).to_have_text("Time Input: 08:45:00")
    expect(markdown_elements.nth(11)).to_have_text("Toggle Input: False")


def test_changes_widget_values_after_form_submitted(app: Page):
    # Change widget values and submit the form.
    change_widget_values(app)
    app.get_by_test_id("stFormSubmitButton").nth(0).locator("button").click()
    wait_for_app_run(app)

    # Query for markdown elements after the form
    markdown_elements = app.get_by_test_id("stMarkdown")

    # Assert that the values have changed.
    expect(markdown_elements.nth(0)).to_have_text("Checkbox: True")
    expect(markdown_elements.nth(1)).to_have_text("Date Input: 2019-07-17")
    expect(markdown_elements.nth(2)).to_have_text("Multiselect: foo, bar")
    expect(markdown_elements.nth(3)).to_have_text("Number Input: 42.0")
    expect(markdown_elements.nth(4)).to_have_text("Radio: bar")
    expect(markdown_elements.nth(5)).to_have_text("Selectbox: bar")
    expect(markdown_elements.nth(6)).to_have_text("Select Slider: bar")
    expect(markdown_elements.nth(7)).to_have_text("Slider: 1")
    expect(markdown_elements.nth(8)).to_have_text("Text Area: bar")
    expect(markdown_elements.nth(9)).to_have_text("Text Input: bar")
    expect(markdown_elements.nth(10)).to_have_text("Time Input: 00:00:00")
    expect(markdown_elements.nth(11)).to_have_text("Toggle Input: True")

    expect_prefixed_markdown(app, "Submit button session state:", "True")


def test_form_with_stretched_button(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Tests if the form with stretched submit button renders correctly."""
    form_2 = themed_app.get_by_test_id("stForm").nth(1)

    assert_snapshot(form_2, name="st_form-with_stretched_submit_button")

    submit_buttons = form_2.get_by_test_id("stFormSubmitButton")
    expect(submit_buttons).to_have_count(2)

    submit_button = submit_buttons.nth(0)
    reset_hovering(themed_app)
    submit_button.hover()
    expect(themed_app.get_by_test_id("stTooltipContent")).to_have_text(
        "Submit by clicking"
    )


def test_form_submit_with_emoji_icon(app: Page, assert_snapshot: ImageCompareFunction):
    """Tests if the form submit button with emoji icon renders correctly."""
    form_4 = app.get_by_test_id("stForm").nth(3)

    expect(form_4.get_by_test_id("stFormSubmitButton").first).to_be_visible()

    assert_snapshot(form_4, name="st_form_submit-emoji_icon")


def test_form_submit_with_material_icon(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Tests if the form submit button with material icon renders correctly."""
    form_5 = app.get_by_test_id("stForm").nth(4)

    expect(form_5.get_by_test_id("stFormSubmitButton").first).to_be_visible()

    assert_snapshot(form_5, name="st_form_submit-material_icon")


def test_form_submits_on_enter(app: Page):
    """Tests that submit on enter works when 1st submit button enabled."""
    form_6 = app.get_by_test_id("stForm").nth(5)
    text_input = form_6.get_by_test_id("stTextInput").locator("input")
    text_input.type("Test")
    expect(form_6.get_by_test_id("InputInstructions")).to_have_text(
        "Press Enter to submit form"
    )

    # Submit the form by pressing Enter, check if submitted.
    text_input.press("Enter")
    wait_for_app_run(app)
    expect(form_6.get_by_test_id("stMarkdown").last).to_have_text("Form submitted")


def _form_with_disabled_first_submit(app: Page) -> tuple[Locator, Locator]:
    """Return the form whose first submit is disabled, after both buttons
    are mounted in disabled-then-enabled order.

    The tests below depend on that order. Asserting before both buttons
    mount lets those tests pass for the wrong reason.
    """
    form = app.get_by_test_id("stForm").nth(6)
    submit_buttons = form.get_by_test_id("stFormSubmitButton")
    expect(submit_buttons).to_have_count(2)
    expect(submit_buttons.first.locator("button")).to_be_disabled()
    expect(submit_buttons.last.locator("button")).to_be_enabled()
    return form, submit_buttons


def test_form_disabled_submit_on_enter(app: Page):
    """Tests that submit on enter does not work when 1st submit button disabled."""
    form_7, _ = _form_with_disabled_first_submit(app)
    text_input = form_7.get_by_test_id("stTextInput").locator("input")
    text_input.fill("Test")
    expect(form_7.get_by_test_id("InputInstructions")).to_have_text("")

    # Try to submit the form by pressing Enter, check not submitted.
    text_input.press("Enter")
    wait_for_app_run(app)
    expect(form_7.get_by_test_id("stMarkdown").last).not_to_have_text("Form submitted")


def test_enter_to_submit_false(app: Page):
    """Tests that pressing Enter does not submit form when enter_to_submit=False."""
    form_8 = app.get_by_test_id("stForm").nth(7)
    number_input = form_8.get_by_test_id("stNumberInput").locator("input")
    number_input.fill("42")
    expect(form_8.get_by_test_id("InputInstructions")).to_have_text("")

    # Try to submit the form by pressing Enter, check not submitted.
    number_input.press("Enter")
    wait_for_app_run(app)
    expect(form_8.get_by_test_id("stMarkdown").last).not_to_have_text("Form submitted")


def test_form_submits_on_click(app: Page):
    """Tests that submit via enabled form submit button works."""
    form_6 = app.get_by_test_id("stForm").nth(5)
    text_input = form_6.get_by_test_id("stTextInput").locator("input")
    text_input.fill("Test")
    expect(form_6.get_by_test_id("InputInstructions")).to_have_text(
        "Press Enter to submit form"
    )

    # Submit form with enabled submit button, check submitted
    form_6.get_by_test_id("stFormSubmitButton").first.click()
    wait_for_app_run(app)
    expect(form_6.get_by_test_id("stMarkdown").last).to_have_text("Form submitted")


def test_form_disabled_submit_on_click(app: Page):
    """Tests that submit via disabled form submit button does not work."""
    form_7, submit_buttons = _form_with_disabled_first_submit(app)
    text_input = form_7.get_by_test_id("stTextInput").locator("input")
    text_input.fill("Test")
    expect(form_7.get_by_test_id("InputInstructions")).to_have_text("")

    # Disabled buttons are not actionable; force the click to assert no submit.
    submit_buttons.first.locator("button").click(force=True)
    wait_for_app_run(app)
    expect(form_7.get_by_test_id("stMarkdown").last).not_to_have_text("Form submitted")


def test_secondary_submit_buttons_enabled(app: Page):
    """Tests that secondary submit buttons work when enabled."""
    form_7, submit_buttons = _form_with_disabled_first_submit(app)
    text_input = form_7.get_by_test_id("stTextInput").locator("input")
    text_input.fill("Test")
    expect(form_7.get_by_test_id("InputInstructions")).to_have_text("")

    # Submit form with secondary submit button, check submitted
    submit_buttons.last.locator("button").click()
    wait_for_app_run(app)
    expect(form_7.get_by_test_id("stMarkdown").last).to_have_text("Form submitted")


def test_borderless_form(app: Page, assert_snapshot: ImageCompareFunction):
    """Tests if the borderless form (border=False) renders correctly."""
    form_3 = app.get_by_test_id("stForm").nth(2)

    # Add an except before snapshot assert to ensure that there is time for painting
    # to complete.
    expect(form_3.get_by_test_id("stFormSubmitButton").first).to_be_visible()

    assert_snapshot(form_3, name="st_form-borderless")


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    check_top_level_class(app, "stForm")


def test_check_form_submit_button_types(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Check that the form submit button types are correctly set."""
    form_9 = app.get_by_test_id("stForm").nth(8)
    expect(form_9.get_by_test_id("stFormSubmitButton").first).to_be_visible()
    assert_snapshot(form_9, name="st_form-primary_submit_button")

    form_10 = app.get_by_test_id("stForm").nth(9)
    expect(form_10.get_by_test_id("stFormSubmitButton").first).to_be_visible()
    assert_snapshot(form_10, name="st_form-tertiary_submit_button")

    form_11 = app.get_by_test_id("stForm").nth(10)
    expect(form_11.get_by_test_id("stFormSubmitButton").first).to_be_visible()
    assert_snapshot(form_11, name="st_form-submit_button_just_help")


def test_form_width_configurations(app: Page, assert_snapshot: ImageCompareFunction):
    """Check that forms with different width configurations render correctly."""
    form_12 = app.get_by_test_id("stForm").nth(11)
    expect(form_12.get_by_test_id("stFormSubmitButton").first).to_be_visible()
    assert_snapshot(form_12, name="st_form-pixel_width")

    form_13 = app.get_by_test_id("stForm").nth(12)
    expect(form_13.get_by_test_id("stFormSubmitButton").first).to_be_visible()
    assert_snapshot(form_13, name="st_form-content_width")

    form_14 = app.get_by_test_id("stForm").nth(13)
    expect(form_14.get_by_test_id("stFormSubmitButton").first).to_be_visible()
    assert_snapshot(form_14, name="st_form-stretch_width")


def test_form_height_configurations(app: Page, assert_snapshot: ImageCompareFunction):
    """Check that forms with different height configurations render correctly."""
    form_15 = app.get_by_test_id("stForm").nth(14)
    expect(form_15.get_by_test_id("stFormSubmitButton").first).to_be_visible()
    assert_snapshot(form_15, name="st_form-pixel_height")

    form_16 = app.get_by_test_id("stForm").nth(15)
    expect(form_16.get_by_test_id("stFormSubmitButton").first).to_be_visible()
    assert_snapshot(form_16, name="st_form-content_height")

    # Stretch height is tested inside containers and columns below.


def test_forms_in_columns(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that forms render correctly within columns."""
    # Pick the horizontal block that contains forms. The size row is also a
    # horizontal block, but it sits inside a form and contains no forms.
    columns_container = (
        app.get_by_test_id("stHorizontalBlock")
        .filter(has=app.get_by_test_id("stForm"))
        .last
    )
    columns_container.scroll_into_view_if_needed()
    assert_snapshot(columns_container, name="st_form-columns")


def test_forms_in_container(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that forms render correctly within containers with fixed height."""
    # Get the container with height and snapshot the entire container
    height_container = app.get_by_test_id("stVerticalBlock").nth(24)
    height_container.scroll_into_view_if_needed()
    assert_snapshot(height_container, name="st_form-height_container")


def test_form_with_dataframe(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that a form with a dataframe renders correctly with the toolbar."""
    form_container = app.get_by_test_id("stVerticalBlock").nth(27)
    dataframe = form_container.get_by_test_id("stDataFrame")
    dataframe.hover()

    dataframe_toolbar = dataframe.get_by_test_id("stElementToolbar")
    expect(dataframe_toolbar).to_be_visible()
    expect(dataframe_toolbar).to_have_css("opacity", "1")

    # Take a snapshot of the container that contains the form and the dataframe so
    # that we can see the toolbar.
    assert_snapshot(
        form_container,
        name="st_form-with_dataframe_toolbar",
    )


def test_form_submit_button_width_examples(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test form submit button width examples via screenshot matching."""
    form = get_element_by_key(app, "width_tests")
    submit_elements = form.get_by_test_id("stFormSubmitButton")

    assert_snapshot(submit_elements.nth(0), name="st_form_submit_button-width_content")
    assert_snapshot(submit_elements.nth(1), name="st_form_submit_button-width_stretch")
    assert_snapshot(submit_elements.nth(2), name="st_form_submit_button-width_250px")


def test_submit_button_with_key(app: Page):
    """Test that the submit button can have a custom css class via the key argument."""
    submit_button = get_element_by_key(app, "submit_button_form_1")
    expect(submit_button).to_be_visible()


# Firefox has some issues with sub-pixel flakiness
# but functional everything is working fine with firefox.
@pytest.mark.skip_browser("firefox")
def test_form_submit_button_displays_shortcut(app: Page):
    """Ensure shortcut labels are rendered for form submit buttons."""
    shortcut_button = get_element_by_key(app, "shortcut_submit_button")
    # Use regex to accept both Windows (Ctrl + Alt) and macOS (⌘ + ⌥) representations
    expect(shortcut_button.locator("kbd")).to_have_text(
        re.compile(r"(Ctrl|⌘) \+ (Alt|⌥) \+ S")
    )


# Firefox has some issues with sub-pixel flakiness
# but functional everything is working fine with firefox.
# Webkit keyboard shortcuts are unreliable with Playwright 1.59+
@pytest.mark.skip_browser("firefox")
@pytest.mark.skip_browser("webkit")
def test_form_submit_button_shortcut_triggers(app: Page):
    """Ensure pressing the shortcut activates the form submit button."""
    shortcut_button = get_element_by_key(app, "shortcut_submit_button")
    expect(shortcut_button).to_be_visible()
    # Use regex to accept both Windows (Ctrl + Alt) and macOS (⌘ + ⌥) representations
    expect(shortcut_button.locator("kbd")).to_have_text(
        re.compile(r"(Ctrl|⌘) \+ (Alt|⌥) \+ S")
    )

    # Press hotkey to trigger the button:
    app.keyboard.press("ControlOrMeta+Alt+KeyS")
    wait_for_app_run(app)
    expect(app.get_by_text("Shortcut form submitted!")).to_be_visible()


# Firefox has some issues with sub-pixel flakiness
# but functional everything is working fine with firefox.
@pytest.mark.skip_browser("firefox")
def test_dynamic_submit_button(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that the submit button can be updated dynamically."""
    submit_button = get_element_by_key(app, "dynamic_button_with_key")
    expect(submit_button).to_be_visible()

    expect(submit_button).to_contain_text("Initial dynamic button")
    assert_snapshot(submit_button, name="st_form_submit_button-dynamic_initial")
    # Click the toggle to update the button props
    click_toggle(app, "Update button props")

    expect(submit_button).to_contain_text("Updated dynamic button")
    submit_button.scroll_into_view_if_needed()
    assert_snapshot(submit_button, name="st_form_submit_button-dynamic_updated")

    # Click the submit button:
    submit_button.click()
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "Clicked updated button:", "True")


def test_wrap_false_submit_button_truncates_and_sets_native_title(app: Page):
    """wrap=False ellipsizes the submit-button label and exposes the full label
    via a native title.
    """
    container = get_element_by_key(app, "wrap_false_submit_button")
    expect_label_truncated(container)
    expect(
        container.get_by_title(
            "Regenerate the complete quarterly report now", exact=True
        )
    ).to_be_visible()


def test_form_submit_button_size_presets_match_snapshot(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Capture all size presets together so relative-height regressions are visible."""
    size_row = get_element_by_key(themed_app, "form_submit_button_sizes")
    expect(size_row.get_by_test_id("stFormSubmitButton")).to_have_count(3)
    assert_snapshot(size_row, name="st_form-submit_button_sizes")


@pytest.mark.allow_refused_widget_values(
    reason="The submit carries a staged option that a rerun removed."
)
def test_staged_option_removed_by_a_rerun_keeps_the_previous_value(app: Page):
    """A submit with a staged option a rerun removed keeps the field's value.

    The browser keeps the option staged, and the server refuses it as a value
    the field no longer offers, while the rest of the submit lands.
    """
    # Commit a non-default choice first so a reset to default cannot pass.
    select_selectbox_option(app, "Channel", "lts")
    click_form_button(app, "Save channel")
    expect_prefixed_markdown(app, "Staged channel:", "lts")

    select_selectbox_option(app, "Channel", "beta")
    get_text_input(app, "Note").locator("input").fill("hello")

    # A rerun outside the form removes the staged option.
    click_toggle(app, "Offer beta")
    expect_prefixed_markdown(app, "Staged channel:", "lts")
    # The browser keeps the staged draft visible so submit exercises server refusal.
    expect(get_selectbox(app, "Channel").locator("input")).to_have_value("beta")

    click_form_button(app, "Save channel")

    expect_prefixed_markdown(app, "Staged note:", "hello")
    expect_prefixed_markdown(app, "Staged channel:", "lts")
    expect(get_selectbox(app, "Channel").locator("input")).to_have_value("lts")


def test_label_refresh_in_form_submits_displayed_value(app: Page):
    """A label-only refresh inside a keyed form keeps display and submit in sync."""
    track_input = get_selectbox(app, "Release track").locator("input")

    # Stage "Beta" while committed selection is "Stable".
    select_selectbox_option(app, "Release track", "Beta")
    expect(track_input).to_have_value("Beta")

    # Outside toggle renames committed "Stable" -> "Stable (LTS)".
    click_toggle(app, "Rename stable")
    expect(track_input).to_have_value("Stable (LTS)")

    # Submitting must send the displayed value ("stable"), not stale staged "Beta".
    click_form_button(app, "Save track")
    expect_prefixed_markdown(app, "Relabeled track:", "stable")
    expect(track_input).to_have_value("Stable (LTS)")


def test_remounted_required_field_keeps_its_submitted_value(app: Page):
    """A cleared required field that remounts keeps its submitted value.

    The form holds the cleared value until its next submit, so a rerun from
    outside the form sends the submitted one and the server refuses nothing.
    """
    get_text_input(app, "Remount name").locator("input").fill("Ada")
    click_form_button(app, "Save name")
    expect_prefixed_markdown(app, "Remount name:", "Ada")
    expect_markdown(app, "Saved a name")

    click_button(app, "Rerun outside the form")
    expect_prefixed_markdown(app, "Outside rerun:", "True")
    expect_prefixed_markdown(app, "Remount name:", "Ada")
    expect(get_text_input(app, "Remount name").locator("input")).to_have_value("")
