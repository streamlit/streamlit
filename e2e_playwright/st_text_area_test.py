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
from playwright.sync_api import Page, expect

from e2e_playwright.conftest import (
    ImageCompareFunction,
    wait_for_app_loaded,
    wait_for_app_run,
    wait_until,
)
from e2e_playwright.shared.app_utils import (
    check_top_level_class,
    click_toggle,
    expect_help_tooltip,
    expect_markdown,
    expect_prefixed_markdown,
    get_element_by_key,
    get_text_area,
)
from e2e_playwright.shared.input_utils import (
    MAX_CHARS_PARITY_MULTILINE,
    MAX_CHARS_PARITY_TEXTS,
    MAX_CHARS_PARITY_TOO_LONG,
    code_points,
)

NUM_TEXT_AREAS = 33


def test_text_area_widget_rendering(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the st.text_area widgets are correctly rendered via screenshot matching."""
    text_area_widgets = themed_app.get_by_test_id("stTextArea")
    expect(text_area_widgets).to_have_count(NUM_TEXT_AREAS)

    assert_snapshot(
        get_text_area(themed_app, "text area 1 (default)"), name="st_text_area-default"
    )
    assert_snapshot(
        get_text_area(themed_app, "text area 2 (value='some text')"),
        name="st_text_area-value_some_text",
    )
    assert_snapshot(
        get_text_area(themed_app, "text area 3 (value=1234)"),
        name="st_text_area-value_1234",
    )
    assert_snapshot(
        get_text_area(themed_app, "text area 4 (value=None)"),
        name="st_text_area-value_None",
    )
    assert_snapshot(
        get_text_area(themed_app, "text area 5 (placeholder)"),
        name="st_text_area-placeholder",
    )
    assert_snapshot(
        get_text_area(themed_app, "text area 6 (disabled)"),
        name="st_text_area-disabled",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "text_area_7"), name="st_text_area-hidden_label"
    )
    assert_snapshot(
        get_element_by_key(themed_app, "text_area_8"),
        name="st_text_area-collapsed_label",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "text_area_9"), name="st_text_area-callback_help"
    )
    assert_snapshot(
        get_text_area(themed_app, "text area 10 (max_chars=5)"),
        name="st_text_area-max_chars_5",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "text_area_16"),
        name="st_text_area-markdown_label",
    )


def test_text_area_dimensions(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that the st.text_area widgets are correctly rendered via screenshot matching."""
    text_area_widgets = app.get_by_test_id("stTextArea")
    expect(text_area_widgets).to_have_count(NUM_TEXT_AREAS)

    assert_snapshot(
        get_text_area(app, "text area 11 (height=250)"), name="st_text_area-height_250"
    )
    assert_snapshot(
        get_text_area(app, "text area 12 (height=75)"), name="st_text_area-height_75"
    )
    # The requested height is clamped to the 68px minimum.
    min_height_text_area = get_text_area(app, "text area 13 (height=60)")
    assert_snapshot(min_height_text_area, name="st_text_area-height_60")
    # The 68px minimum includes the field border, matching other large widgets.
    min_height_field = min_height_text_area.get_by_test_id("stTextAreaRootElement")

    def _field_has_min_height() -> bool:
        box = min_height_field.bounding_box()
        return box is not None and round(box["height"]) == 68

    wait_until(app, _field_has_min_height)
    # gh-12867: Test very small height that produces negative calculation
    # Should clamp to 0px and use minHeight (68px)
    assert_snapshot(
        get_text_area(app, "text area 13.5 (height=10)"), name="st_text_area-height_10"
    )
    assert_snapshot(
        get_text_area(app, "text area 17 (width=200px)"),
        name="st_text_area-width_200px",
    )
    assert_snapshot(
        get_text_area(app, "text area 18 (width='stretch')"),
        name="st_text_area-width_stretch",
    )

    # Snapshot the form containing the stretch height text area
    form_container = app.get_by_test_id("stForm").nth(2)  # Third form (form3)
    assert_snapshot(form_container, name="st_text_area-height_stretch")

    # Snapshot the column area containing both text areas
    column_container = app.get_by_test_id("stHorizontalBlock").nth(1)
    assert_snapshot(column_container, name="st_text_area-columns_layout")

    vertical_layout_container = get_element_by_key(app, "layout-horizontal-text-area")
    assert_snapshot(vertical_layout_container, name="st_text_area-horizontal_layout")

    # content height is tested in test_text_area_content_height_expansion


def test_help_tooltip_works(app: Page):
    element_with_help = get_element_by_key(app, "text_area_9")
    expect_help_tooltip(app, element_with_help, "Help text")


def test_text_area_has_correct_initial_values(app: Page):
    """Test that st.text_area has the correct initial values."""
    expect_markdown(app, "value 1: ")
    expect_markdown(app, "value 2: some text")
    expect_markdown(app, "value 3: 1234")
    expect_markdown(app, "value 4: None")
    expect_markdown(app, "value 5: ")
    expect_markdown(app, "value 6: default text")
    expect_markdown(app, "value 7: default text")
    expect_markdown(app, "value 8: default text")
    expect_markdown(app, "value 9: ")
    expect_markdown(app, "text area changed: False")
    expect_markdown(app, "value 10: 1234")
    expect_markdown(app, "value 11: default text")
    expect_markdown(app, "value 12: default text")
    expect_markdown(app, "value 13: default text")
    expect_markdown(app, "text area 14 (value from state) - value: xyz")
    expect_markdown(app, "text area 15 (value from form) - value: ")


def test_text_area_shows_state_value(app: Page):
    expect(
        get_element_by_key(app, "text_area_14").locator("textarea").first
    ).to_have_text("xyz")


def test_text_area_shows_instructions_when_dirty(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that st.text_area shows the instructions correctly when dirty."""
    text_area = get_text_area(app, "text area 10 (max_chars=5)")

    text_area_field = text_area.locator("textarea").first
    text_area_field.fill("123")

    assert_snapshot(text_area, name="st_text_area-input_instructions")


def test_text_area_limits_input_via_max_chars(app: Page):
    """Test that st.text_area correctly limits the number of characters via max_chars."""
    text_area = get_text_area(app, "text area 10 (max_chars=5)")
    text_area_field = text_area.locator("textarea").first
    # Try typing in char by char:
    text_area_field.clear()
    text_area_field.type("12345678")
    text_area_field.press("Control+Enter")

    expect_markdown(app, "value 10: 12345")

    # Try filling in everything at once:
    text_area_field.focus()
    text_area_field.fill("12345678")
    text_area_field.press("Control+Enter")

    expect_markdown(app, "value 10: 12345")


def test_text_area_max_chars_counts_as_the_server_does(app: Page):
    """Text of exactly max_chars characters reaches the app unchanged.

    The browser and the server both count characters (code points), so astral
    emoji, combining marks, and line breaks at the limit are accepted, and the
    parity gate fails the test if the server refuses one. One character more is
    blocked.
    """
    field = get_text_area(app, "Parity text area (max_chars=8)").locator("textarea")
    for text in (*MAX_CHARS_PARITY_TEXTS, MAX_CHARS_PARITY_MULTILINE):
        field.fill(text)
        expect(field).to_have_value(text)
        field.press("Control+Enter")
        expect_prefixed_markdown(
            app, "Parity text area code points:", code_points(text), exact_match=True
        )

    # The browser keeps the text it held, and the app still has it.
    field.fill(MAX_CHARS_PARITY_TOO_LONG)
    expect(field).to_have_value(MAX_CHARS_PARITY_MULTILINE)
    field.blur()
    expect_prefixed_markdown(
        app,
        "Parity text area code points:",
        code_points(MAX_CHARS_PARITY_MULTILINE),
        exact_match=True,
    )


def test_text_area_has_correct_value_on_blur(app: Page):
    """Test that st.text_area has the correct value on blur."""

    first_text_area = get_text_area(app, "text area 1 (default)")
    first_text_area_field = first_text_area.locator("textarea").first
    first_text_area_field.focus()
    first_text_area_field.fill("hello world")
    first_text_area_field.blur()

    expect_markdown(app, "value 1: hello world")


@pytest.mark.skip_browser(
    "firefox"  # The meta key + enter press doesn't work in the playwright firefox test
)
def test_text_area_has_correct_value_on_enter(app: Page):
    """Test that st.text_area has the correct value on enter."""

    first_text_area = get_text_area(app, "text area 1 (default)")
    first_text_area_field = first_text_area.locator("textarea").first
    # Test control + enter:
    first_text_area_field.focus()
    first_text_area_field.fill("hello world")
    first_text_area_field.press("Control+Enter")

    expect_markdown(app, "value 1: hello world")

    # Test command (Meta key) + enter:
    first_text_area_field.focus()
    first_text_area_field.fill("different value")
    first_text_area_field.press("Meta+Enter")

    expect_markdown(app, "value 1: different value")


def test_text_area_has_correct_value_on_click_outside(app: Page):
    """Test that st.text_area has the correct value on click outside."""

    first_text_area = get_text_area(app, "text area 1 (default)")
    first_text_area_field = first_text_area.locator("textarea").first
    first_text_area_field.focus()
    first_text_area_field.fill("hello world")
    app.get_by_test_id("stMarkdown").first.click()

    expect_markdown(app, "value 1: hello world")


def test_empty_text_area_behaves_correctly(app: Page):
    """Test that st.text_area behaves correctly when empty."""
    # Should return None as value:
    expect_markdown(app, "value 4: None")

    # Enter value in the empty widget:
    empty_text_area = get_text_area(app, "text area 4 (value=None)")
    empty_text_area_field = empty_text_area.locator("textarea").first
    empty_text_area_field.fill("hello world")
    empty_text_area_field.press("Control+Enter")

    expect_markdown(app, "value 4: hello world")

    # Press escape to clear value:
    empty_text_area_field.focus()
    empty_text_area_field.clear()
    empty_text_area_field.press("Control+Enter")

    # Should be set to empty string (we don't clear to None for text area):
    expect_markdown(app, "value 4: ")


def test_calls_callback_on_change(app: Page):
    """Test that it correctly calls the callback on change."""
    text_area = get_element_by_key(app, "text_area_9")
    text_area_field = text_area.locator("textarea").first
    expect(text_area_field).to_be_visible()

    text_area_field.fill("hello world")
    text_area_field.press("Control+Enter")
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "value 9:", "hello world")
    expect_prefixed_markdown(app, "text area changed:", "True")

    # Change different widget to trigger delta path change
    first_text_area = get_text_area(app, "text area 1 (default)")
    first_text_area_field = first_text_area.locator("textarea").first
    expect(first_text_area_field).to_be_visible()

    first_text_area_field.fill("hello world")
    first_text_area_field.press("Control+Enter")
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "value 1:", "hello world")

    # Test if value is still correct after delta path change
    expect_prefixed_markdown(app, "value 9:", "hello world")
    expect_prefixed_markdown(app, "text area changed:", "False")


def test_text_area_in_form_with_submit_by_enter(app: Page):
    """Test that text area in form can be submitted by pressing Command+Enter."""
    text_area = get_element_by_key(app, "text_area_15")
    text_area_field = text_area.locator("textarea").first
    text_area_field.fill("hello world")
    text_area_field.press("Control+Enter")
    expect_markdown(app, "text area 15 (value from form) - value: hello world")


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    check_top_level_class(app, "stTextArea")


def test_custom_css_class_via_key(app: Page):
    """Test that the element can have a custom css class via the key argument."""
    expect(get_element_by_key(app, "text_area_9")).to_be_visible()


def test_dynamic_text_area_props(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that the text area can be updated dynamically while keeping the state."""
    dynamic_text_area = get_element_by_key(app, "dynamic_text_area_with_key")
    expect(dynamic_text_area).to_be_visible()

    expect(dynamic_text_area).to_contain_text("Initial dynamic text area")

    expect_prefixed_markdown(app, "Initial text area value:", "initial")

    assert_snapshot(dynamic_text_area, name="st_text_area-dynamic_initial")

    # Check that the help tooltip is correct:
    expect_help_tooltip(app, dynamic_text_area, "initial help")

    # Type something and submit
    ta_field = dynamic_text_area.locator("textarea").first
    ta_field.fill("foo")
    ta_field.press("Control+Enter")
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "Initial text area value:", "foo")

    # Click the toggle to update the text area props
    click_toggle(app, "Update text area props")

    # new text area is visible:
    expect(dynamic_text_area).to_contain_text("Updated dynamic text area")

    # Ensure the previously entered value remains visible
    expect_prefixed_markdown(app, "Updated text area value:", "foo")

    dynamic_text_area.scroll_into_view_if_needed()
    assert_snapshot(dynamic_text_area, name="st_text_area-dynamic_updated")

    # Check that the help tooltip is correct:
    expect_help_tooltip(app, dynamic_text_area, "updated help")

    # Type something different and submit
    ta_field.fill("bar")
    ta_field.press("Control+Enter")
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "Updated text area value:", "bar")


def test_text_area_content_height_expansion(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that st.text_area with height='content' expands correctly when content is added."""
    content_height_form = app.get_by_test_id("stForm").nth(1)

    # Take initial snapshot
    assert_snapshot(content_height_form, name="st_text_area-content_height_initial")

    # Add content that should trigger expansion
    content_height_form.locator("textarea").first.fill(
        "Line 1\nLine 2\nLine 3\nLine 4\nLine 5\nLine 6\nLine 7\nLine 8"
    )

    # Take snapshot after expansion
    assert_snapshot(content_height_form, name="st_text_area-content_height_expanded")

    # Test reducing content and verify it shrinks back
    content_height_form.locator("textarea").first.fill("Line 1\nLine 2")
    assert_snapshot(content_height_form, name="st_text_area-content_height_reduced")


def test_text_area_content_height_default_value(app: Page):
    """Test that st.text_area with height='content' sizes correctly to default value.

    Regression test for https://github.com/streamlit/streamlit/issues/14222
    The textarea should auto-expand to fit its default value on initial render,
    not start at minimum height.
    """
    # Get the text area with height='content' and default value "Line 1\nLine 2\nLine 3"
    content_height_form = app.get_by_test_id("stForm").nth(1)
    textarea = content_height_form.locator("textarea").first

    # Get the computed height of the textarea
    height = textarea.evaluate("el => el.offsetHeight")

    # The textarea has 3 lines of content. With height='content', it should be
    # taller than the minimum height (68px). A 3-line textarea should be ~80-120px.
    # We use a conservative check: height should be > 70px to account for the content.
    assert height > 70, (
        f"Textarea with height='content' and default value should auto-expand to fit content. "
        f"Got height={height}px, expected > 70px"
    )


def test_text_area_query_param_seeding(page: Page, app_port: int):
    """Test that text area value can be seeded from URL query params."""
    page.goto(f"http://localhost:{app_port}/?bound_text_area=seeded_value")
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "bound area value:", "seeded_value")


def test_text_area_query_param_updates_url(app: Page):
    """Test that changing a bound text area updates the URL."""
    # Initially empty, no query param in URL
    expect_prefixed_markdown(app, "bound area value:", "")
    expect(app).not_to_have_url(re.compile(r"[?&]bound_text_area="))

    # Type a value and press Ctrl+Enter
    text_area = get_text_area(app, "Bound no default")
    text_area.locator("textarea").fill("test_value")
    text_area.locator("textarea").press("Control+Enter")
    wait_for_app_run(app)

    # URL should now contain the query param
    expect(app).to_have_url(re.compile(r"bound_text_area=test_value"))
    expect_prefixed_markdown(app, "bound area value:", "test_value")

    # Clear the value
    text_area.locator("textarea").fill("")
    text_area.locator("textarea").press("Control+Enter")
    wait_for_app_run(app)

    # Query param should be removed since value is back to default (empty)
    expect(app).not_to_have_url(re.compile(r"[?&]bound_text_area="))


def test_text_area_query_param_default_override(page: Page, app_port: int):
    """Test text area with default value: seeding and param removal."""
    # Load app with query param overriding the "hello" default
    page.goto(f"http://localhost:{app_port}/?bound_area_default=world")
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "bound area default value:", "world")

    # Change back to default ("hello")
    text_area = get_text_area(page, "Bound with default")
    text_area.locator("textarea").fill("hello")
    text_area.locator("textarea").press("Control+Enter")
    wait_for_app_run(page)

    # Query param should be removed since value is back to default
    expect(page).not_to_have_url(re.compile(r"[?&]bound_area_default="))
    expect_prefixed_markdown(page, "bound area default value:", "hello")


def test_text_area_query_param_special_chars(page: Page, app_port: int):
    """Test that URL-encoded special characters work in query params."""
    page.goto(f"http://localhost:{app_port}/?bound_text_area=hello%20world%21")
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "bound area value:", "hello world!")


def test_text_area_query_param_max_chars_truncation(page: Page, app_port: int):
    """Test that URL-seeded values exceeding max_chars are truncated."""
    page.goto(f"http://localhost:{app_port}/?bound_area_max=verylongtext")
    wait_for_app_loaded(page)

    # Should be truncated to 5 characters
    expect_prefixed_markdown(page, "bound area max value:", "veryl")


def test_text_area_on_change_ignore(app: Page):
    """Test that on_change='ignore' suppresses rerun and sends value on next rerun."""
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_prefixed_markdown(app, "Ignore text area value:", "hello")
    expect(app).not_to_have_url(re.compile(r"[?&]ignore_text_area="))

    text_area_field = (
        get_text_area(app, "Ignore change text area").locator("textarea").first
    )

    # Fill without committing - URL should not update until Control+Enter.
    text_area_field.fill("world")
    expect(text_area_field).to_have_value("world")
    # Wait long enough that a keystroke-triggered rerun would have landed.
    wait_for_app_run(app)
    expect(app).not_to_have_url(re.compile(r"[?&]ignore_text_area="))
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_prefixed_markdown(app, "Ignore text area value:", "hello")

    # Commit with Control+Enter - should NOT trigger a rerun, but should update the URL
    text_area_field.press("Control+Enter")

    # Give a spurious rerun a chance to land before asserting the counter.
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 2", exact=True)).not_to_be_visible()
    expect(text_area_field).to_have_value("world")
    expect_prefixed_markdown(app, "Ignore text area value:", "hello")
    expect(app).to_have_url(re.compile(r"[?&]ignore_text_area=world"))

    # Click button to trigger a rerun - buffered value should be sent
    app.get_by_role("button", name="Apply ignore text area", exact=True).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 2", exact=True)).to_be_visible()
    expect(app.get_by_text("Ignore text area value: world", exact=True)).to_be_visible()
    expect(
        app.get_by_text("Applied ignore text area value: world", exact=True)
    ).to_be_visible()

    # Type-then-click: blur commits the dirty value, then the button reruns.
    text_area_field.fill("blurred")
    expect(text_area_field).to_have_value("blurred")
    app.get_by_role("button", name="Apply ignore text area", exact=True).click()
    wait_for_app_run(app)

    expect(
        app.get_by_text("Ignore text area value: blurred", exact=True)
    ).to_be_visible()
    expect(
        app.get_by_text("Applied ignore text area value: blurred", exact=True)
    ).to_be_visible()

    # Bound ignore-mode values persist across reload via the URL.
    app.reload()
    wait_for_app_loaded(app)
    expect(
        get_text_area(app, "Ignore change text area").locator("textarea").first
    ).to_have_value("blurred")
    expect_prefixed_markdown(app, "Ignore text area value:", "blurred")


def test_text_area_required_blocks_empty_commits_and_form_submits(app: Page):
    """Test that required blocks empty form submits and empty commits outside forms."""
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_markdown(app, "required form submitted: False")

    message_widget = get_element_by_key(app, "required_message")
    details_widget = get_element_by_key(app, "required_details")
    message_field = message_widget.locator("textarea").first
    details_field = details_widget.locator("textarea").first
    expect(message_widget.get_by_test_id("stTextAreaErrorIcon")).not_to_be_visible()
    expect(message_field).to_have_attribute("aria-required", "true")
    expect(message_widget.get_by_test_id("stWidgetLabelRequired")).to_be_visible()

    # An empty form submit is blocked and every empty field shows the error.
    submit_button = app.get_by_role(
        "button", name="Submit required text area form", exact=True
    )
    submit_button.click()
    expect(message_widget.get_by_test_id("stTextAreaErrorIcon")).to_be_visible()
    expect(details_widget.get_by_test_id("stTextAreaErrorIcon")).to_be_visible()
    expect(message_widget.get_by_role("alert")).to_have_text("This field is required.")
    expect(details_widget.get_by_role("alert")).to_have_text("This field is required.")
    expect(message_field).to_have_attribute("aria-invalid", "true")
    expect_markdown(app, "required form submitted: False")
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()

    # Filling one field clears its error, but the other one still blocks.
    message_field.fill("Hello\nWorld")
    submit_button.click()
    expect(message_widget.get_by_test_id("stTextAreaErrorIcon")).not_to_be_visible()
    expect(details_widget.get_by_test_id("stTextAreaErrorIcon")).to_be_visible()
    expect(message_field).to_have_value("Hello\nWorld")
    expect_markdown(app, "required form submitted: False")
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()

    # Ctrl+Enter submits the form once every required field has a value.
    details_field.type("Some details")
    details_field.press("Control+Enter")
    wait_for_app_run(app)
    expect_markdown(app, "required form submitted: True")
    expect_prefixed_markdown(app, "required message:", re.compile(r"Hello\s*World"))
    expect(app.get_by_text("Runs: 2", exact=True)).to_be_visible()
    expect(details_widget.get_by_test_id("stTextAreaErrorIcon")).not_to_be_visible()
    # clear_on_submit resets the fields after the successful submit.
    expect(message_field).to_have_value("")

    # Outside a form, a non-empty commit reruns the app.
    notes_widget = get_element_by_key(app, "required_notes")
    notes_field = notes_widget.locator("textarea").first
    notes_field.fill("select 1")
    notes_field.press("Control+Enter")
    wait_for_app_run(app)
    expect_markdown(app, "required notes: select 1")
    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()

    # Clearing and blurring is blocked: no rerun and the last value is kept.
    notes_field.fill("")
    notes_field.blur()
    expect(notes_widget.get_by_test_id("stTextAreaErrorIcon")).to_be_visible()
    expect(notes_widget.get_by_role("alert")).to_have_text("This field is required.")
    expect_markdown(app, "required notes: select 1")
    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()

    # A sibling rerun must not snap the blocked empty value back.
    app.get_by_role("button", name="Apply ignore text area", exact=True).click()
    wait_for_app_run(app)
    expect(app.get_by_text("Runs: 4", exact=True)).to_be_visible()
    expect(notes_field).to_have_value("")
    expect(notes_widget.get_by_test_id("stTextAreaErrorIcon")).to_be_visible()
    expect_markdown(app, "required notes: select 1")

    # Typing clears the error, and the next blur commits the new value.
    notes_field.fill("select 2")
    expect(notes_widget.get_by_test_id("stTextAreaErrorIcon")).not_to_be_visible()
    notes_field.blur()
    wait_for_app_run(app)
    expect_markdown(app, "required notes: select 2")
    expect(app.get_by_text("Runs: 5", exact=True)).to_be_visible()


def test_text_area_required_marker_and_error_rendering(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Snapshot the required marker and the required error chrome."""
    widget = get_element_by_key(themed_app, "required_notes")
    expect(widget.get_by_test_id("stWidgetLabelRequired")).to_be_visible()
    assert_snapshot(widget, name="st_text_area-required_marker")

    field = widget.locator("textarea").first
    field.fill("select 1")
    field.press("Control+Enter")
    wait_for_app_run(themed_app)
    field.fill("")
    field.blur()
    expect(widget.get_by_test_id("stTextAreaErrorIcon")).to_be_visible()
    # The rerun can briefly shorten the page, which clamps the scroll offset. The
    # widget then lands on a different fractional position, and its snapshot is
    # 1px shorter in Firefox. Scroll explicitly to get a deterministic position.
    widget.evaluate("el => el.scrollIntoView({block: 'start', behavior: 'instant'})")
    assert_snapshot(widget, name="st_text_area-required_error")
