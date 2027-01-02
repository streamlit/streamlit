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

from playwright.sync_api import Page, expect

from e2e_playwright.conftest import (
    ImageCompareFunction,
    wait_for_app_loaded,
    wait_for_app_run,
    wait_until,
)
from e2e_playwright.shared.app_utils import (
    check_top_level_class,
    click_button,
    click_form_button,
    click_toggle,
    expect_help_tooltip,
    expect_markdown,
    expect_prefixed_markdown,
    get_element_by_key,
    get_text_input,
)
from e2e_playwright.shared.input_utils import (
    expect_global_hotkeys_not_fired,
    type_common_characters_into_input,
)

TEXT_INPUT_ELEMENTS = 48


def test_text_input_widget_rendering(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the st.text_input widgets are correctly rendered via screenshot matching."""
    text_input_widgets = themed_app.get_by_test_id("stTextInput")
    expect(text_input_widgets).to_have_count(TEXT_INPUT_ELEMENTS)

    assert_snapshot(
        get_text_input(themed_app, "text input 1 (default)"),
        name="st_text_input-default",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 2 (value='some text')"),
        name="st_text_input-value_some_text",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 3 (value=1234)"),
        name="st_text_input-value_1234",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 4 (value=None)"),
        name="st_text_input-value_None",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 5 (placeholder)"),
        name="st_text_input-placeholder",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 6 (disabled)"),
        name="st_text_input-disabled",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 6b (disabled empty placeholder)"),
        name="st_text_input-disabled_empty_placeholder",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 7 (hidden label)"),
        name="st_text_input-hidden_label",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 8 (collapsed label)"),
        name="st_text_input-collapsed_label",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "text_input_9"),
        name="st_text_input-callback_help",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 10 (max_chars=5)"),
        name="st_text_input-max_chars_5",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 11 (type=password)"),
        name="st_text_input-type_password",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "text_input_14"),
        name="st_text_input-markdown_label",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 15 - emoji icon"),
        name="st_text_input-emoji_icon",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 16 - material icon"),
        name="st_text_input-material_icon",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "email_input"),
        name="st_text_input-type_email",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "url_input"),
        name="st_text_input-type_url",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "phone_input"),
        name="st_text_input-type_phone",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "search_input"),
        name="st_text_input-type_search",
    )
    assert_snapshot(
        get_element_by_key(themed_app, "email_override_input"),
        name="st_text_input-type_email_overrides",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 17 (width=200px)"),
        name="st_text_input-width_200px",
    )
    assert_snapshot(
        get_text_input(themed_app, "text input 18 (width='stretch')"),
        name="st_text_input-width_stretch",
    )


def test_text_input_has_correct_initial_values(app: Page):
    """Test that st.text_input has the correct initial values."""
    expect_markdown(app, "value 1: ")
    expect_markdown(app, "value 2: some text")
    expect_markdown(app, "value 3: 1234")
    expect_markdown(app, "value 4: None")
    expect_markdown(app, "value 5: ")
    expect_markdown(app, "value 6: default text")
    expect_markdown(app, "value 7: default text")
    expect_markdown(app, "value 8: default text")
    expect_markdown(app, "value 9: ")
    expect_markdown(app, "text input changed: False")
    expect_markdown(app, "value 10: 1234")
    expect_markdown(app, "value 11: my password")
    expect_markdown(app, "text input 12 (value from state) - value: xyz")
    expect_markdown(app, "text input 13 (value from form) - value:")
    expect(app.get_by_text("Rerun counter: 1", exact=True)).to_be_visible()
    expect_markdown(app, "validated regex value: ")
    expect_markdown(app, "validated custom value: ")
    expect_markdown(app, "invalid regex value: ")
    expect_markdown(app, "validated form submitted: False")
    expect_markdown(app, "validated form value: ")
    expect_markdown(app, "Validation rerun counter: 1")


def test_text_input_typing_common_characters_does_not_trigger_global_hotkeys(
    app: Page,
) -> None:
    """Typing into st.text_input must not trigger global hotkeys (e.g. c/r)."""
    text_input_field = (
        get_text_input(app, "text input 1 (default)").locator("input").first
    )
    rerun_counter = app.get_by_text("Rerun counter: 1", exact=True)

    expect_global_hotkeys_not_fired(app, expected_runs=1, runs_locator=rerun_counter)
    typed = type_common_characters_into_input(
        text_input_field,
        after_each=lambda _ch: expect_global_hotkeys_not_fired(
            app,
            expected_runs=1,
            runs_locator=rerun_counter,
        ),
    )
    expect(text_input_field).to_have_value(typed)


def test_text_input_shows_instructions_when_dirty(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that st.text_input shows the instructions correctly when dirty."""
    text_input = get_text_input(app, "text input 10 (max_chars=5)")

    text_input_field = text_input.locator("input").first
    expect(text_input_field).to_be_visible()
    text_input_field.fill("123")
    expect(text_input.get_by_test_id("InputInstructions")).to_have_text(
        "Press Enter to apply3/5"
    )

    assert_snapshot(text_input, name="st_text_input-input_instructions")


def test_text_input_limits_input_via_max_chars(app: Page):
    """Test that st.text_input correctly limits the number of characters via max_chars."""
    text_input_field = (
        get_text_input(app, "text input 10 (max_chars=5)").locator("input").first
    )
    expect(text_input_field).to_be_visible()
    text_input_field.clear()
    expect(text_input_field).to_have_value("")
    text_input_field.type("12345678")
    text_input_field.press("Enter")

    expect_markdown(app, "value 10: 12345")

    # Try filling in everything at once:
    text_input_field.focus()
    text_input_field.fill("12345678")
    text_input_field.press("Enter")

    expect_markdown(app, "value 10: 12345")


def test_text_input_has_correct_value_on_blur(app: Page):
    """Test that st.text_input has the correct value on blur."""

    first_text_input_field = (
        get_text_input(app, "text input 1 (default)").locator("input").first
    )
    first_text_input_field.focus()
    first_text_input_field.fill("hello world")
    first_text_input_field.blur()

    expect_markdown(app, "value 1: hello world")


def test_text_input_has_correct_value_on_enter(app: Page):
    """Test that st.text_input has the correct value on enter."""

    first_text_input_field = (
        get_text_input(app, "text input 1 (default)").locator("input").first
    )
    first_text_input_field.focus()
    first_text_input_field.fill("hello world")
    first_text_input_field.press("Enter")

    expect_markdown(app, "value 1: hello world")


def test_text_input_has_correct_value_on_click_outside(app: Page):
    """Test that st.text_input has the correct value on click outside."""

    first_text_input_field = (
        get_text_input(app, "text input 1 (default)").locator("input").first
    )
    first_text_input_field.focus()
    first_text_input_field.fill("hello world")
    app.get_by_test_id("stMarkdown").first.click()

    expect_markdown(app, "value 1: hello world")


def test_text_input_validation_blocks_invalid_commits_and_recovers(app: Page):
    """Client-side validation blocks invalid commits and allows valid ones."""
    validated_input = (
        get_element_by_key(app, "validated_regex_input").locator("input").first
    )

    validated_input.fill("123")
    validated_input.blur()

    expect_markdown(app, "validated regex value: ")
    expect_markdown(app, "Validation rerun counter: 1")

    error_icon = get_element_by_key(app, "validated_regex_input").get_by_test_id(
        "stTooltipErrorHoverTarget"
    )
    expect(error_icon).to_be_visible()

    validated_input.fill("abc")
    validated_input.press("Enter")
    wait_for_app_run(app)

    expect_markdown(app, "validated regex value: abc")
    expect_markdown(app, "Validation rerun counter: 2")
    expect(error_icon).not_to_be_visible()


def test_text_input_validation_custom_and_invalid_regex_messages(app: Page):
    """Custom validation and invalid regex config surface the right tooltip text."""
    custom_input = (
        get_element_by_key(app, "validated_custom_input").locator("input").first
    )
    custom_input.fill("123")
    custom_input.blur()

    custom_error_icon = get_element_by_key(
        app, "validated_custom_input"
    ).get_by_test_id("stTooltipErrorHoverTarget")
    expect(custom_error_icon).to_be_visible()
    custom_error_icon.hover()
    expect(app.get_by_test_id("stTooltipErrorContent")).to_contain_text(
        "Lowercase only"
    )

    invalid_regex_widget = get_element_by_key(app, "invalid_validate_regex_input")
    invalid_regex_error_icon = invalid_regex_widget.get_by_test_id(
        "stTooltipErrorHoverTarget"
    )
    # The invalid-regex config error is surfaced immediately, even before any
    # user interaction.
    expect(invalid_regex_error_icon).to_be_visible()
    invalid_regex_error_icon.hover()
    expect(app.get_by_test_id("stTooltipErrorContent")).to_contain_text(
        "Invalid validate regex: [. Error:"
    )

    # An invalid validation regex must block commits rather than silently
    # accepting the value.
    invalid_regex_widget.locator("input").first.fill("anything")
    invalid_regex_widget.locator("input").first.press("Enter")
    expect_markdown(app, "invalid regex value: ")


def test_text_input_validation_error_state_rendering(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the validation error state is rendered correctly via screenshot."""
    validated_widget = get_element_by_key(themed_app, "validated_regex_input")
    validated_input = validated_widget.locator("input").first

    validated_input.fill("123")
    validated_input.blur()

    error_icon = validated_widget.get_by_test_id("stTooltipErrorHoverTarget")
    expect(error_icon).to_be_visible()

    assert_snapshot(validated_widget, name="st_text_input-validation_error")


def test_text_input_specialized_types_attributes(app: Page):
    """Specialized types set the native input type and their smart defaults."""
    email_widget = get_element_by_key(app, "email_input")
    email_input = email_widget.locator("input").first
    expect(email_input).to_have_attribute("type", "email")
    expect(email_input).to_have_attribute("placeholder", "you@example.com")
    expect(email_input).to_have_attribute("autocomplete", "email")
    expect(email_widget.get_by_test_id("stTextInputIcon")).to_be_visible()
    expect(email_widget.get_by_test_id("stIconMaterial")).to_have_text("mail")

    url_input = get_element_by_key(app, "url_input").locator("input").first
    expect(url_input).to_have_attribute("type", "url")
    expect(url_input).to_have_attribute("placeholder", "https://example.com")
    expect(url_input).to_have_attribute("autocomplete", "url")

    phone_input = get_element_by_key(app, "phone_input").locator("input").first
    expect(phone_input).to_have_attribute("type", "tel")
    expect(phone_input).to_have_attribute("placeholder", "+1 234 567 8900")
    expect(phone_input).to_have_attribute("autocomplete", "tel")

    search_input = get_element_by_key(app, "search_input").locator("input").first
    expect(search_input).to_have_attribute("type", "search")
    expect(search_input).to_have_attribute("placeholder", "Search")
    expect(search_input).to_have_attribute("autocomplete", "off")

    # Explicit overrides win over the type defaults (icon, placeholder,
    # autocomplete, and custom validate message).
    override_widget = get_element_by_key(app, "email_override_input")
    override_input = override_widget.locator("input").first
    expect(override_input).to_have_attribute("type", "email")
    expect(override_input).to_have_attribute("placeholder", "name@company.com")
    expect(override_input).to_have_attribute("autocomplete", "off")
    expect(override_widget.get_by_test_id("stIconMaterial")).to_have_text("work")

    override_input.fill("user@example.com")
    override_input.blur()
    expect(
        app.get_by_text("override value: user@example.com", exact=True)
    ).to_have_count(0)
    override_error_icon = override_widget.get_by_test_id("stTooltipErrorHoverTarget")
    expect(override_error_icon).to_be_visible()
    override_error_icon.hover()
    expect(app.get_by_test_id("stTooltipErrorContent")).to_have_text(
        "Use your @company.com address."
    )


def test_text_input_search_clear_button(app: Page):
    """The search type shows a clear (x) button that empties the input on click.

    ``search_input`` is ``bind="query-params"``, so the clear-button path (which
    bypasses the Enter/blur commit flow) must also drop the value from the URL.
    """
    search_widget = get_element_by_key(app, "search_input")
    search_field = search_widget.locator("input").first

    clear_button = search_widget.get_by_test_id("stTextInputClearButton")
    # Empty search input: no clear button yet, and no bound query param.
    expect(clear_button).not_to_be_visible()
    expect(app).not_to_have_url(re.compile(r"[?&]search_input="))

    # Commit a value so it is reflected in the bound query param.
    search_field.fill("laptops")
    search_field.press("Enter")
    wait_for_app_run(app)
    expect(clear_button).to_be_visible()
    expect(app).to_have_url(re.compile(r"search_input=laptops"))

    clear_button.click()
    wait_for_app_run(app)

    expect(search_field).to_have_value("")
    expect(clear_button).not_to_be_visible()
    # Clearing via the button also removes the value from the bound query param.
    expect(app).not_to_have_url(re.compile(r"[?&]search_input="))


def test_text_input_email_default_validation(app: Page):
    """The email type validates by default: it blocks invalid and commits valid values."""
    email_widget = get_element_by_key(app, "email_input")
    email_field = email_widget.locator("input").first

    # An invalid value is blocked from committing and surfaces an error. The
    # committed value stays empty, so the invalid text must not appear in the
    # `st.write` output.
    email_field.fill("abc")
    email_field.blur()
    expect(app.get_by_text("email value: abc", exact=True)).to_have_count(0)

    error_icon = email_widget.get_by_test_id("stTooltipErrorHoverTarget")
    expect(error_icon).to_be_visible()
    # Streamlit owns the single error treatment: tooltip text is the shipped
    # email message (not a native constraint bubble).
    error_icon.hover()
    expect(app.get_by_test_id("stTooltipErrorContent")).to_have_text(
        "Enter a valid email address."
    )
    expect(email_widget.get_by_test_id("stTextInputErrorIcon")).to_have_count(1)

    # A valid value commits and clears the error.
    email_field.fill("a@b.co")
    email_field.press("Enter")
    wait_for_app_run(app)

    expect_markdown(app, "email value: a@b.co")
    expect(error_icon).not_to_be_visible()


def test_text_input_url_default_validation(app: Page):
    """The url type validates by default: it blocks invalid and commits valid values."""
    url_widget = get_element_by_key(app, "url_input")
    url_field = url_widget.locator("input").first

    url_field.fill("not a url")
    url_field.blur()
    expect(app.get_by_text("url value: not a url", exact=True)).to_have_count(0)

    error_icon = url_widget.get_by_test_id("stTooltipErrorHoverTarget")
    expect(error_icon).to_be_visible()
    error_icon.hover()
    expect(app.get_by_test_id("stTooltipErrorContent")).to_have_text(
        "Enter a valid URL."
    )

    url_field.fill("example.com")
    url_field.press("Enter")
    wait_for_app_run(app)

    expect_markdown(app, "url value: example.com")
    expect(error_icon).not_to_be_visible()


def test_text_input_validation_blocks_form_submit_and_recovers(app: Page):
    """Form submission is blocked when validation fails and succeeds after correction."""
    form_input = get_element_by_key(app, "validated_form_input").locator("input").first
    submit_button = app.get_by_role(
        "button", name="Submit validated text input form", exact=True
    )

    form_input.fill("12")
    submit_button.click()

    expect_markdown(app, "validated form value: ")
    expect_markdown(app, "Validation rerun counter: 1")

    form_error_icon = get_element_by_key(app, "validated_form_input").get_by_test_id(
        "stTooltipErrorHoverTarget"
    )
    expect(form_error_icon).to_be_visible()
    form_error_icon.hover()
    expect(app.get_by_test_id("stTooltipErrorContent")).to_contain_text(
        "Enter exactly four digits."
    )

    form_input.fill("1234")
    submit_button.click()
    wait_for_app_run(app)

    expect_markdown(app, "validated form value: 1234")
    expect_markdown(app, "validated form submitted: True")
    expect_markdown(app, "Validation rerun counter: 2")
    expect(form_error_icon).not_to_be_visible()


def test_text_input_does_not_trigger_rerun_when_value_does_not_change_and_click_outside(
    app: Page,
):
    """Test that st.text_input has the correct value on click outside."""

    expect(app.get_by_text("Rerun counter: 1", exact=True)).to_be_visible()

    first_text_input_field = (
        get_text_input(app, "text input 1 (default)").locator("input").first
    )
    first_text_input_field.focus()
    first_text_input_field.fill("hello world")
    app.get_by_test_id("stMarkdown").first.click()

    expect_markdown(app, "value 1: hello world")
    expect(app.get_by_text("Rerun counter: 2", exact=True)).to_be_visible()

    first_text_input_field.focus()
    app.get_by_test_id("stMarkdown").first.click()
    expect(app.get_by_text("Rerun counter: 2", exact=True)).to_be_visible()


def test_regular_button_leaves_unfocused_text_input_values_pending(app: Page):
    field = get_element_by_key(app, "text_input_9").get_by_role("textbox")
    bound_field = get_element_by_key(app, "bound_text").get_by_role("textbox")
    expect(app.get_by_text("Rerun counter: 1", exact=True)).to_be_visible()

    for input_field in (field, bound_field):
        input_field.evaluate("(input) => { input.value = 'name@example.test' }")
        expect(input_field).to_have_value("name@example.test")
        expect(input_field).not_to_be_focused()

    click_button(app, "Trigger text input rerun")

    expect(app.get_by_text("Rerun counter: 2", exact=True)).to_be_visible()
    expect_markdown(app, "text input changed: False")
    expect(app).not_to_have_url(re.compile(r"[?&]bound_text="))


def test_text_input_keeps_a_silent_fill_on_hover(app: Page):
    field = get_element_by_key(app, "text_input_13").get_by_role("textbox")
    submit = app.get_by_role("button", name="submit", exact=True)

    field.evaluate("(input) => { input.value = 'first fill' }")
    field.hover()
    expect(field).to_have_value("first fill")

    field.evaluate("(input) => { input.value = 'second fill' }")
    submit.hover()
    expect(field).to_have_value("second fill")
    expect(field).not_to_be_focused()
    expect(app.get_by_text("Rerun counter: 1", exact=True)).to_be_visible()

    submit.click()
    wait_for_app_run(app)

    expect_prefixed_markdown(
        app, "text input 13 (value from form) - value:", "second fill"
    )
    expect(app.get_by_text("Rerun counter: 2", exact=True)).to_be_visible()


def test_text_input_commits_a_silent_fill_on_tab_after_a_click(app: Page):
    field = get_text_input(app, "text input 11 (type=password)").get_by_test_id(
        "stTextInputField"
    )
    field.click()
    field.evaluate("(input) => { input.value = 'filled password' }")

    # The first Tab moves focus to the password visibility button.
    # The second Tab leaves the widget and commits the value.
    field.press("Tab")
    expect(field).to_have_value("filled password")
    app.keyboard.press("Tab")

    expect_markdown(app, "value 11: filled password")


def test_text_input_form_submits_a_silent_fill_after_keyboard_focus(app: Page):
    field = get_element_by_key(app, "text_input_13").get_by_role("textbox")
    # Use Tab to trigger :focus-visible before the fill.
    field.focus()
    field.press("Shift+Tab")
    app.keyboard.press("Tab")
    expect(field).to_be_focused()

    field.evaluate("(input) => { input.value = 'form fill' }")
    click_form_button(app, re.compile(r"^submit$"))

    expect_prefixed_markdown(
        app, "text input 13 (value from form) - value:", "form fill"
    )


def test_text_input_password_toggle_keeps_a_silent_fill(app: Page):
    widget = get_text_input(app, "text input 11 (type=password)")
    field = widget.get_by_test_id("stTextInputField")

    for button, input_type, value in (
        ("Show password", "text", "first fill"),
        ("Hide password", "password", "second fill"),
    ):
        field.evaluate("(input, value) => { input.value = value }", value)
        expect(field).to_have_value(value)
        widget.get_by_role("button", name=button).click()
        expect(field).to_have_attribute("type", input_type)
        expect(field).to_have_value(value)
        expect(app.get_by_text("Rerun counter: 1", exact=True)).to_be_visible()

    field.press("Enter")
    wait_for_app_run(app)
    expect_markdown(app, "value 11: second fill")


def test_empty_text_input_behaves_correctly(app: Page):
    """Test that st.text_input behaves correctly when empty."""
    # Should return None as value:
    expect_markdown(app, "value 4: None")

    # Enter value in the empty widget:
    empty_text_input = get_text_input(app, "text input 4 (value=None)")
    empty_text_input_field = empty_text_input.locator("input").first
    empty_text_input_field.fill("hello world")
    empty_text_input_field.press("Enter")

    expect_markdown(app, "value 4: hello world")

    # Press escape to clear value:
    empty_text_input_field.focus()
    empty_text_input_field.clear()
    empty_text_input_field.press("Enter")

    # Should be set to empty string (we don't clear to None for text input):
    expect_markdown(app, "value 4: ")


def test_text_input_shows_state_value(app: Page):
    expect(get_element_by_key(app, "text_input_12").locator("input")).to_have_value(
        "xyz"
    )


def test_calls_callback_on_change(app: Page):
    """Test that it correctly calls the callback on change."""
    text_input_field = get_element_by_key(app, "text_input_9").locator("input").first
    expect(text_input_field).to_be_visible()

    text_input_field.fill("hello world")
    text_input_field.press("Enter")
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "value 9:", "hello world")
    expect_prefixed_markdown(app, "text input changed:", "True")

    # Change different widget to trigger delta path change
    first_text_input_field = (
        get_text_input(app, "text input 1 (default)").locator("input").first
    )
    expect(first_text_input_field).to_be_visible()

    first_text_input_field.fill("hello world")
    first_text_input_field.press("Enter")
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "value 1:", "hello world")

    # Test if value is still correct after delta path change
    expect_prefixed_markdown(app, "value 9:", "hello world")
    expect_prefixed_markdown(app, "text input changed:", "False")


def test_text_input_in_form_with_submit_by_enter(app: Page):
    """Test that text area in form can be submitted by pressing Command+Enter."""
    text_area_field = (
        get_text_input(app, "text input 13 (value from form)").locator("input").first
    )
    text_area_field.fill("hello world")
    text_area_field.press("Enter")
    expect_markdown(app, "text input 13 (value from form) - value: hello world")


def test_help_tooltip_works(app: Page):
    """Test that the help tooltip is displayed on hover."""
    element_with_help = get_element_by_key(app, "text_input_9")
    expect_help_tooltip(app, element_with_help, "Help text")


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    check_top_level_class(app, "stTextInput")


def test_custom_css_class_via_key(app: Page):
    """Test that the element can have a custom css class via the key argument."""
    expect(get_element_by_key(app, "text_input_9")).to_be_visible()


def test_dynamic_text_input_props(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that the text input can be updated dynamically while keeping the state."""
    dynamic_text_input = get_element_by_key(app, "dynamic_text_input_with_key")
    expect(dynamic_text_input).to_be_visible()

    expect(dynamic_text_input).to_contain_text("Initial dynamic text input")

    expect_prefixed_markdown(app, "Initial text input value:", "initial")
    assert_snapshot(dynamic_text_input, name="st_text_input-dynamic_initial")

    # Check that the help tooltip is correct:
    expect_help_tooltip(app, dynamic_text_input, "initial help")

    # Type something and submit
    input_field = dynamic_text_input.locator("input").first
    input_field.fill("foo")
    input_field.press("Enter")
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "Initial text input value:", "foo")

    # Click the toggle to update the text input props
    click_toggle(app, "Update text input props")

    # new text input is visible:
    expect(dynamic_text_input).to_contain_text("Updated dynamic text input")

    # Ensure the previously entered value remains visible
    expect_prefixed_markdown(app, "Updated text input value:", "foo")

    dynamic_text_input.scroll_into_view_if_needed()
    assert_snapshot(dynamic_text_input, name="st_text_input-dynamic_updated")

    # Check that the help tooltip is correct:
    expect_help_tooltip(app, dynamic_text_input, "updated help")

    # Type something different and submit
    input_field.fill("bar")
    input_field.press("Enter")
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "Updated text input value:", "bar")


def test_text_input_query_param_seeding(page: Page, app_port: int):
    """Test that text input value can be seeded from URL query params."""
    page.goto(f"http://localhost:{app_port}/?bound_text=seeded_value")
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "bound text value:", "seeded_value")


def test_text_input_query_param_updates_url(app: Page):
    """Test that changing a bound text input updates the URL."""
    # Initially empty, no query param in URL
    expect_prefixed_markdown(app, "bound text value:", "")
    expect(app).not_to_have_url(re.compile(r"[?&]bound_text="))

    # Type a value and press Enter
    text_input = get_text_input(app, "Bound no default")
    text_input.locator("input").fill("test_value")
    text_input.locator("input").press("Enter")
    wait_for_app_run(app)

    # URL should now contain the query param
    expect(app).to_have_url(re.compile(r"bound_text=test_value"))
    expect_prefixed_markdown(app, "bound text value:", "test_value")

    # Clear the value
    text_input.locator("input").fill("")
    text_input.locator("input").press("Enter")
    wait_for_app_run(app)

    # Query param should be removed since value is back to default (empty)
    expect(app).not_to_have_url(re.compile(r"[?&]bound_text="))


def test_text_input_query_param_default_override(page: Page, app_port: int):
    """Test text input with default value: seeding and param removal."""
    # Load app with query param overriding the "hello" default
    page.goto(f"http://localhost:{app_port}/?bound_text_default=world")
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "bound text default value:", "world")

    # Change back to default ("hello")
    text_input = get_text_input(page, "Bound with default")
    text_input.locator("input").fill("hello")
    text_input.locator("input").press("Enter")
    wait_for_app_run(page)

    # Query param should be removed since value is back to default
    expect(page).not_to_have_url(re.compile(r"[?&]bound_text_default="))
    expect_prefixed_markdown(page, "bound text default value:", "hello")


def test_text_input_query_param_special_chars(page: Page, app_port: int):
    """Test that URL-encoded special characters work in query params."""
    page.goto(f"http://localhost:{app_port}/?bound_text=hello%20world%21")
    wait_for_app_loaded(page)

    expect_prefixed_markdown(page, "bound text value:", "hello world!")


def test_text_input_query_param_max_chars_truncation(page: Page, app_port: int):
    """Test that URL-seeded values exceeding max_chars are truncated."""
    page.goto(f"http://localhost:{app_port}/?bound_max=verylongtext")
    wait_for_app_loaded(page)

    # Should be truncated to 5 characters
    expect_prefixed_markdown(page, "bound text max value:", "veryl")


def test_text_input_query_param_programmatic_session_state_syncs_url(app: Page):
    """Programmatic session_state updates sync bind=query-params to the URL."""
    expect_prefixed_markdown(app, "bound text ss value:", "default")
    expect(app).not_to_have_url(re.compile(r"[?&]bound_text_ss="))

    app.get_by_role("button", name="Set bound_text_ss via session_state").click()
    wait_for_app_run(app)

    expect(app).to_have_url(re.compile(r"bound_text_ss="))
    expect_prefixed_markdown(app, "bound text ss value:", "arbitrary value")

    app.reload()
    wait_for_app_loaded(app)
    expect_prefixed_markdown(app, "bound text ss value:", "arbitrary value")

    app.get_by_role("button", name="Reset bound_text_ss to default").click()
    wait_for_app_run(app)

    expect(app).not_to_have_url(re.compile(r"[?&]bound_text_ss="))
    expect_prefixed_markdown(app, "bound text ss value:", "default")


def test_text_input_setvalue_preserved_on_rerun(app: Page):
    """Test that setValue=True commands are delivered even when the protobuf hash matches.

    This verifies that text_input with a programmatic value is correctly set
    on every rerun, not cached/skipped due to hash matching.
    """
    expect_markdown(app, "Text input counter: 1")
    text_input = get_text_input(app, "Programmatic value input")
    text_input_field = text_input.locator("input").first
    expect(text_input_field).to_have_value("fixed_value")

    for expected_counter in range(2, 5):
        app.get_by_role("button", name="Trigger text input rerun", exact=True).click()
        wait_for_app_run(app)
        expect_markdown(app, f"Text input counter: {expected_counter}")
        expect(text_input_field).to_have_value("fixed_value")


def test_text_input_on_change_ignore(app: Page):
    """Test that on_change='ignore' suppresses rerun and sends value on next rerun."""
    expect(app.get_by_text("Rerun counter: 1", exact=True)).to_be_visible()
    expect_prefixed_markdown(app, "Ignore text value:", "hello")

    text_input = get_text_input(app, "Ignore change text input")
    text_input_field = text_input.locator("input").first

    # Fill without committing - URL should not update until Enter.
    text_input_field.fill("world")
    expect(text_input_field).to_have_value("world")
    wait_for_app_run(app)
    expect(app).not_to_have_url(re.compile(r"[?&]ignore_text="))

    # Commit with Enter - should NOT trigger a rerun, but should update the URL
    text_input_field.press("Enter")

    # Give a spurious rerun a chance to land before asserting the counter.
    wait_for_app_run(app)

    # Verify no rerun occurred (run count should still be 1)
    expect(app.get_by_text("Rerun counter: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Rerun counter: 2", exact=True)).not_to_be_visible()
    expect(text_input_field).to_have_value("world")
    expect_prefixed_markdown(app, "Ignore text value:", "hello")
    expect(app).to_have_url(re.compile(r"[?&]ignore_text=world"))

    # Click button to trigger a rerun - buffered value should be sent
    app.get_by_role("button", name="Apply ignore text", exact=True).click()
    wait_for_app_run(app)

    # Verify the updated value is now visible
    expect(app.get_by_text("Ignore text value: world", exact=True)).to_be_visible()
    expect(
        app.get_by_text("Applied ignore text value: world", exact=True)
    ).to_be_visible()

    # Type-then-click: blur commits the dirty value, then the button reruns.
    text_input_field.fill("blurred")
    expect(text_input_field).to_have_value("blurred")
    app.get_by_role("button", name="Apply ignore text", exact=True).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Ignore text value: blurred", exact=True)).to_be_visible()
    expect(
        app.get_by_text("Applied ignore text value: blurred", exact=True)
    ).to_be_visible()

    # Bound ignore-mode values persist across reload via the URL.
    app.reload()
    wait_for_app_loaded(app)
    expect(
        get_text_input(app, "Ignore change text input").locator("input").first
    ).to_have_value("blurred")
    expect_prefixed_markdown(app, "Ignore text value:", "blurred")


def test_text_input_live_commits_while_typing(app: Page):
    """Test live=True, custom delay, 0ms, Enter flush, focus, and instructions."""
    live_default = get_text_input(app, "Live default input").locator("input").first
    live_default.click()
    live_default.type("hello")
    expect(app.get_by_text("Press Enter to apply")).to_have_count(0)
    wait_until(app, lambda: app.get_by_text("Live default value: hello").is_visible())
    expect(live_default).to_be_focused()
    live_default.press("ArrowLeft")
    caret_before = live_default.evaluate("el => el.selectionStart")
    live_default.type("x")
    wait_until(app, lambda: app.get_by_text("Live default value: hellxo").is_visible())
    expect(live_default).to_have_value("hellxo")
    expect(live_default).to_have_js_property("selectionStart", caret_before + 1)
    expect(live_default).to_be_focused()
    # Home/End scroll the page on macOS, so move the caret via the selection API.
    live_default.evaluate(
        "el => el.setSelectionRange(el.value.length, el.value.length)"
    )
    live_default.type("!")
    wait_until(app, lambda: app.get_by_text("Live default value: hellxo!").is_visible())
    expect(live_default).to_have_value("hellxo!")

    live_slow = get_text_input(app, "Live 1s input").locator("input").first
    live_slow.type("slow")
    expect(app.get_by_text("Live 1s value: slow")).to_have_count(0)
    # Custom 1s delay: still absent after 750ms so a fallback to the 250ms
    # default would fail. The remaining wait covers the rest of the 1s pause.
    app.wait_for_timeout(750)
    expect(app.get_by_text("Live 1s value: slow")).to_have_count(0)
    wait_until(
        app,
        lambda: app.get_by_text("Live 1s value: slow").is_visible(),
        timeout=4000,
    )
    live_slow.fill("fast")
    live_slow.press("Enter")
    wait_for_app_run(app)
    expect_markdown(app, "Live 1s value: fast")

    live_immediate = get_text_input(app, "Live 0ms input").locator("input").first
    live_immediate.type("x")
    wait_for_app_run(app)
    expect_markdown(app, "Live 0ms value: x")


def test_text_input_live_search_clear_and_form(app: Page):
    """Test search-clear flushes immediately and form live is a no-op until submit."""
    live_search = get_text_input(app, "Live search input").locator("input").first
    live_search.type("query")
    wait_until(app, lambda: app.get_by_text("Live search value: query").is_visible())
    get_text_input(app, "Live search input").get_by_test_id(
        "stTextInputClearButton"
    ).click()
    wait_for_app_run(app)
    expect(app.get_by_text("Live search value: query")).to_have_count(0)
    expect(live_search).to_have_value("")

    live_form = get_text_input(app, "Live form input").locator("input").first
    live_form.type("inside")
    # Default live debounce is 250ms; wait past it to prove forms don't live-commit.
    wait_for_app_run(app, initial_wait=600)
    expect(app.get_by_text("Live form value: inside")).to_have_count(0)
    click_form_button(app, "Submit live form")
    expect_markdown(app, "Live form value: inside")


def test_text_input_live_ignore_validate_and_fragment(app: Page):
    """Test ignore staging, validate gating, and fragment-scoped reruns."""
    expect_prefixed_markdown(app, "Outside fragment counter:", "1")

    live_fragment = get_text_input(app, "Live fragment input").locator("input").first
    live_fragment.type("frag")
    wait_until(app, lambda: app.get_by_text("Live fragment value: frag").is_visible())
    expect_prefixed_markdown(app, "Outside fragment counter:", "1")

    live_ignore = get_text_input(app, "Live ignore input").locator("input").first
    live_ignore.type("staged")
    # Wait past the 250ms default debounce to prove ignore does not rerun.
    wait_for_app_run(app, initial_wait=600)
    expect(app.get_by_text("Live ignore value: staged")).to_have_count(0)
    expect_prefixed_markdown(app, "Outside fragment counter:", "1")
    click_button(app, "Reveal live ignore")
    expect(
        app.get_by_text("Revealed live ignore value: staged", exact=True)
    ).to_be_visible()
    expect(app.get_by_text("Live ignore value: staged", exact=True)).to_be_visible()

    live_validate = get_text_input(app, "Live validate input").locator("input").first
    live_validate.type("123")
    # Wait past the debounce to prove invalid input is not committed.
    wait_for_app_run(app, initial_wait=600)
    expect(app.get_by_text("Live validate value: 123")).to_have_count(0)
    live_validate.fill("abc")
    wait_until(app, lambda: app.get_by_text("Live validate value: abc").is_visible())


def test_text_input_live_dialog_scopes_rerun(app: Page) -> None:
    """Live commits inside st.dialog must rerun the dialog, not the page."""
    expect_prefixed_markdown(app, "Outside fragment counter:", "1")
    click_button(app, "Open live dialog")
    expect_prefixed_markdown(app, "Outside fragment counter:", "2")

    dialog = app.get_by_test_id("stDialog")
    expect(dialog).to_be_visible()
    live_dialog = get_text_input(dialog, "Live dialog input").locator("input").first
    live_dialog.type("hi")
    wait_until(app, lambda: dialog.get_by_text("Live dialog value: hi").is_visible())
    expect_prefixed_markdown(app, "Outside fragment counter:", "2")
    expect(app.get_by_text("Press Enter to apply")).to_have_count(0)


def test_text_input_required_blocks_empty_commits_and_form_submits(app: Page):
    """Test required validation for forms, blur commits, email formats, and search inputs."""
    expect_markdown(app, "required form submitted: False")
    expect_markdown(app, "Required rerun counter: 1")
    expect(
        get_element_by_key(app, "required_name").get_by_test_id("stTextInputErrorIcon")
    ).not_to_be_visible()
    expect(
        get_element_by_key(app, "required_name").locator("input").first
    ).to_have_attribute("aria-required", "true")
    expect(
        get_element_by_key(app, "required_name").get_by_test_id("stWidgetLabelRequired")
    ).to_be_visible()

    submit_button = app.get_by_role(
        "button", name="Submit required text input form", exact=True
    )
    submit_button.click()

    name_widget = get_element_by_key(app, "required_name")
    email_widget = get_element_by_key(app, "required_email")
    expect(name_widget.get_by_test_id("stTextInputErrorIcon")).to_be_visible()
    expect(email_widget.get_by_test_id("stTextInputErrorIcon")).to_be_visible()
    expect(name_widget.get_by_role("alert")).to_have_text("This field is required.")
    expect(email_widget.get_by_role("alert")).to_have_text("This field is required.")
    expect_markdown(app, "required form submitted: False")
    expect_markdown(app, "Required rerun counter: 1")

    name_field = name_widget.locator("input").first
    name_field.fill("Ada")
    submit_button.click()
    expect(name_field).to_have_value("Ada")
    expect(email_widget.get_by_test_id("stTextInputErrorIcon")).to_be_visible()
    expect_markdown(app, "required form submitted: False")
    expect_markdown(app, "Required rerun counter: 1")

    email_widget.locator("input").first.fill("a@b.co")
    submit_button.click()
    wait_for_app_run(app)

    expect_markdown(app, "required form submitted: True")
    expect_markdown(app, "required name: Ada")
    expect_markdown(app, "required form email: a@b.co")
    expect_markdown(app, "Required rerun counter: 2")
    expect(name_widget.get_by_test_id("stTextInputErrorIcon")).not_to_be_visible()
    expect(email_widget.get_by_test_id("stTextInputErrorIcon")).not_to_be_visible()

    sql_widget = get_element_by_key(app, "required_sql")
    sql_field = sql_widget.locator("input").first
    sql_field.fill("select 1")
    sql_field.press("Enter")
    wait_for_app_run(app)
    expect_markdown(app, "required sql: select 1")
    expect_markdown(app, "Required rerun counter: 3")

    sql_field.fill("")
    sql_field.blur()
    expect(sql_widget.get_by_test_id("stTextInputErrorIcon")).to_be_visible()
    expect(sql_widget.get_by_role("alert")).to_have_text("This field is required.")
    expect_markdown(app, "required sql: select 1")
    expect_markdown(app, "Required rerun counter: 3")

    standalone_email = get_element_by_key(app, "required_email_standalone")
    standalone_field = standalone_email.locator("input").first
    standalone_field.fill("x")
    standalone_field.fill("")
    standalone_field.blur()
    expect(standalone_email.get_by_test_id("stTextInputErrorIcon")).to_be_visible()
    expect(standalone_email.get_by_role("alert")).to_have_text(
        "This field is required."
    )
    expect(app.get_by_text("required email: x", exact=True)).to_have_count(0)
    expect_markdown(app, "Required rerun counter: 3")

    standalone_field.fill("abc")
    standalone_field.blur()
    expect(app.get_by_text("required email: abc", exact=True)).to_have_count(0)
    expect_markdown(app, "Required rerun counter: 3")
    expect(standalone_email.get_by_role("alert")).to_have_text(
        "Enter a valid email address."
    )

    standalone_field.fill("a@b.co")
    standalone_field.press("Enter")
    wait_for_app_run(app)
    expect_markdown(app, "required email: a@b.co")
    expect_markdown(app, "Required rerun counter: 4")
    expect(standalone_email.get_by_test_id("stTextInputErrorIcon")).not_to_be_visible()

    search_widget = get_element_by_key(app, "required_search")
    search_field = search_widget.locator("input").first
    search_field.fill("query")
    search_field.press("Enter")
    wait_for_app_run(app)
    expect_markdown(app, "required search: query")
    expect_markdown(app, "Required rerun counter: 5")
    expect(search_widget.get_by_test_id("stTextInputClearButton")).to_have_count(0)
    search_field.fill("")
    search_field.blur()
    expect(search_widget.get_by_test_id("stTextInputErrorIcon")).to_be_visible()
    expect(search_widget.get_by_role("alert")).to_have_text("This field is required.")
    expect_markdown(app, "required search: query")
    expect_markdown(app, "Required rerun counter: 5")


def test_text_input_required_marker_and_error_rendering(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Snapshot the required marker and the required error chrome."""
    widget = get_element_by_key(themed_app, "required_sql")
    expect(widget.get_by_test_id("stWidgetLabelRequired")).to_be_visible()
    assert_snapshot(widget, name="st_text_input-required_marker")

    field = widget.locator("input").first
    field.fill("select 1")
    field.press("Enter")
    wait_for_app_run(themed_app)
    field.fill("")
    field.blur()
    expect(widget.get_by_test_id("stTextInputErrorIcon")).to_be_visible()
    assert_snapshot(widget, name="st_text_input-required_error")
