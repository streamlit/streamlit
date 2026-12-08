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

import platform
import re
from typing import Literal, Protocol, cast

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Frame, FrameLocator, Locator, Page, expect

from e2e_playwright.conftest import wait_for_app_loaded, wait_for_app_run, wait_until

# Meta = Apple's Command Key; for complete list see https://developer.mozilla.org/en-US/docs/Web/API/UI_Events/Keyboard_event_key_values#special_values
COMMAND_KEY = "Meta" if platform.system() == "Darwin" else "Control"  # ty: ignore[missing-attribute]


class LocatorContext(Protocol):
    """A minimal DOM-query context for Playwright tests.

    This is intentionally structural (duck-typed) so helpers can accept:
    - `Page` (local mode)
    - `FrameLocator` (external host mode; DOM is inside an iframe)
    - `AppTarget` (our stable abstraction that forwards to `dom`)
    - `Locator` (occasionally useful for scoped queries)
    """

    def get_by_test_id(self, test_id: str) -> Locator: ...


def _resolve_app_root_context(locator: LocatorContext) -> LocatorContext:
    """Resolve a context suitable for querying the app root.

    If callers pass a `Locator`, we want to reset hover/focus relative to the
    owning page rather than within the locator subtree.

    Notes
    -----
    For iframe-hosted apps, prefer passing a `FrameLocator` (or `AppTarget`)
    instead of a `Locator`, since a locator only provides access to the top-level
    `Page` and cannot reliably target the iframe DOM.
    """
    if isinstance(locator, Locator):
        return locator.page
    return locator


def get_chat_input(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a chat input container by its label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stChatInput").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def get_time_input(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a time input with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stTimeInput").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def type_time(
    time_display: Locator,
    hour: str,
    minute: str,
    second: str | None = None,
    *,
    commit: bool = True,
) -> None:
    """Type a time into a TimeInput's spinbutton segments.

    Uses press_sequentially (key events per character) rather than fill() to
    exercise the real keystroke handling path through React Aria's digit
    buffering logic.

    After typing, blurs the last segment so the widget commits the value
    to the backend (commit is deferred to blur, matching st.number_input
    semantics). Pass ``commit=False`` to leave the last segment focused
    without committing.

    Parameters
    ----------
    time_display : Locator
        The stTimeInputTimeDisplay locator containing the spinbuttons.

    hour : str
        Two-digit hour string (e.g. "08").

    minute : str
        Two-digit minute string (e.g. "45").

    second : str or None
        Two-digit second string (e.g. "30"). Only applicable when the widget
        has sub-minute step (seconds granularity). If None, the seconds segment
        is not interacted with.

    commit : bool
        If True (default), blur the last typed segment so the widget commits
        the value. Set to False to keep the edit uncommitted (e.g. to test
        typing without a rerun).
    """
    spinbuttons = time_display.get_by_role("spinbutton")
    spinbuttons.first.press_sequentially(hour)
    spinbuttons.nth(1).press_sequentially(minute)
    if second is not None:
        spinbuttons.nth(2).press_sequentially(second)
        if commit:
            spinbuttons.nth(2).blur()
    elif commit:
        spinbuttons.nth(1).blur()
    # Blur triggers the deferred commit to the backend.


def get_datetime_input(
    locator: Locator | Page, label: str | re.Pattern[str]
) -> Locator:
    """Get a datetime input with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stDateTimeInput").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def get_camera_input(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a camera input with the given label.

    Parameters
    ----------
    locator : Locator | Page
        The locator to search for the element.

    label : str | re.Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stCameraInput").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def get_color_picker(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a color picker with the given label.

    Parameters
    ----------
    locator : Locator | Page
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stColorPicker").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def get_text_input(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a text input with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stTextInput").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def get_text_area(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a text area with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stTextArea").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def get_selectbox(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a selectbox with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stSelectbox").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def select_selectbox_option(
    locator: Locator | Page,
    label: str | re.Pattern[str],
    option: str,
) -> None:
    """Select an option from a selectbox dropdown by exact text match.

    Parameters
    ----------
    locator : Locator or Page
        The locator or page containing the selectbox.

    label : str or Pattern[str]
        The label of the selectbox.

    option : str
        The exact text of the option to select.
    """
    page = locator.page if isinstance(locator, Locator) else locator

    # Wait for at least one selectbox to be visible before trying to find ours
    page.get_by_test_id("stSelectbox").first.wait_for(state="visible")
    selectbox = get_selectbox(locator, label)

    # Type to filter the dropdown (handles virtualized lists where options
    # may not be rendered until scrolled into view)
    selectbox_input = selectbox.locator("input")

    # Wait for the React component to be fully initialized before interacting
    selectbox_input.wait_for(state="visible")
    selectbox_input.click()
    # ArrowDown is a backup open. The Enter target is already active (the
    # current value, or the first option when the input is empty), so this
    # key moves to the next row. The helper then filters and clicks by name.
    selectbox_input.press("ArrowDown")

    # Wait for dropdown to be visible before typing
    dropdown = page.get_by_test_id("stSelectboxVirtualDropdown")
    expect(dropdown).to_be_visible()

    selectbox_input.fill(option)

    # Select the option by role from the filtered virtual dropdown
    dropdown = page.get_by_test_id("stSelectboxVirtualDropdown")
    dropdown.get_by_role("option", name=option, exact=True).click()

    wait_for_app_run(page)

    # Verify the selection was applied (value is in the input's value attribute)
    expect(selectbox.locator("input")).to_have_value(option)


def get_multiselect(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a multiselect with the given label.

    Parameters
    ----------
    locator : Locator | Page
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    # Prefer matching the widget label exactly to avoid substring collisions
    # like "multiselect 1" also matching "multiselect 11".
    if isinstance(label, re.Pattern):
        label_locator = locator.get_by_test_id("stWidgetLabel").filter(has_text=label)
    else:
        label_locator = locator.get_by_test_id("stWidgetLabel").get_by_text(
            label, exact=True
        )

    element = locator.get_by_test_id("stMultiSelect").filter(has=label_locator)
    expect(element).to_be_visible()
    return element


def get_date_input(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a date input with the given label.

    Parameters
    ----------
    locator : Locator | Page
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    if isinstance(label, re.Pattern):
        label_locator = locator.get_by_test_id("stWidgetLabel").filter(has_text=label)
    else:
        label_locator = locator.get_by_test_id("stWidgetLabel").get_by_text(
            label, exact=True
        )

    element = locator.get_by_test_id("stDateInput").filter(has=label_locator)
    expect(element).to_be_visible()
    return element


def type_date(date_input_field: Locator, *parts: str, commit: bool = True) -> None:
    """Type digits into a DateInput's segments and optionally commit.

    For React Aria segmented ``st.date_input`` fields (single and range),
    values are typed segment-by-segment into ``role="spinbutton"`` segments
    rather than a single free-text ``<input>``.

    Segment edits are buffered locally until the popover closes (the
    commit-on-close pattern). By default this helper closes the popover via
    Escape after typing so the value is committed to widget state — matching
    ``type_time``'s blur-to-commit behavior. Pass ``commit=False`` to keep
    the popover open (e.g. for error-state tests that inspect UI before commit).

    Parameters
    ----------
    date_input_field : Locator
        The ``stDateInputField`` locator (the segmented field container).

    *parts : str
        Digit strings for each segment, in the same left-to-right order the
        segments are rendered in (which follows the widget's ``format``).
        Pass 3 parts for a single-date field, 6 for a range field (start +
        end segments), e.g.
        ``type_date(field, "1970", "01", "02")`` for a `YYYY/MM/DD` field.
        Each part must match the rendered segment text exactly (zero-padded
        months/days and a 4-digit year for current callers), because the
        helper waits with ``to_have_text(part)`` before the next keystroke.

    commit : bool
        If True (default), press Escape after typing to close the popover and
        commit the buffered value to widget state. Set to False when you need
        the popover to remain open (e.g. to test real-time error feedback
        during editing).
    """
    spinbuttons = date_input_field.get_by_role("spinbutton")
    for i, part in enumerate(parts):
        target = spinbuttons.nth(i)
        target.press_sequentially(part)
        # Wait for React Aria to paint the digits before the next segment or
        # Escape. Otherwise close/blur can run before the last bound exists.
        expect(target).to_have_text(part)
    if commit:
        date_input_field.page.keyboard.press("Escape")


def clear_date_segments(date_input_field: Locator) -> None:
    """Backspace every segment of a date or datetime field, then press Escape.

    Escape closes the popover and tries to commit the empty field: optional
    fields commit it, required fields block it, and fields with a non-empty
    default revert.

    Parameters
    ----------
    date_input_field : Locator
        The segmented field container (``stDateInputField`` or
        ``stDateTimeInputField``).
    """
    page = date_input_field.page
    spinbuttons = date_input_field.get_by_role("spinbutton")
    for i in range(spinbuttons.count()):
        spinbuttons.nth(i).click()
        # Four presses cover the year segment; extra presses are harmless
        # after a segment is empty.
        for _ in range(4):
            page.keyboard.press("Backspace")
    page.keyboard.press("Escape")


def paste_into(locator: Locator, text: str) -> None:
    """Dispatch a synthetic ``paste`` event carrying ``text`` on the given element.

    Playwright's ``fill``/``press_sequentially`` never produce a ``paste``
    event, so segmented widgets (``st.date_input``, ``st.time_input``) that
    implement an ``onPaste`` handler need the event synthesized directly.

    Parameters
    ----------
    locator : Locator
        The element to dispatch the paste event on.

    text : str
        The clipboard text to paste.
    """
    locator.evaluate(
        """(el, text) => {
            const dt = new DataTransfer();
            dt.setData('text/plain', text);
            const event = new ClipboardEvent('paste', {
                bubbles: true,
                cancelable: true,
            });
            Object.defineProperty(event, 'clipboardData', { value: dt });
            el.dispatchEvent(event);
        }""",
        text,
    )


def copy_from(locator: Locator) -> str | None:
    """Dispatch a synthetic ``copy`` event and return the text the app copied.

    Counterpart of ``paste_into`` for widgets with an ``onCopy`` handler. It
    avoids the real clipboard, so it works in every browser without
    permissions.

    Parameters
    ----------
    locator : Locator
        The element to dispatch the copy event on.

    Returns
    -------
    str or None
        The ``text/plain`` data the app put on the clipboard, or ``None`` if
        the app left the default copy behavior alone.
    """
    copied: str | None = locator.evaluate(
        """el => {
            const dt = new DataTransfer();
            const event = new ClipboardEvent('copy', {
                bubbles: true,
                cancelable: true,
            });
            Object.defineProperty(event, 'clipboardData', { value: dt });
            el.dispatchEvent(event);
            return event.defaultPrevented ? dt.getData('text/plain') : null;
        }"""
    )
    return copied


def get_slider(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a slider with the given label.

    Parameters
    ----------
    locator : Locator | Page
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    # Prefer matching the widget label exactly to avoid substring collisions
    if isinstance(label, re.Pattern):
        label_locator = locator.get_by_test_id("stWidgetLabel").filter(has_text=label)
    else:
        label_locator = locator.get_by_test_id("stWidgetLabel").get_by_text(
            label, exact=True
        )

    element = locator.get_by_test_id("stSlider").filter(has=label_locator)
    expect(element).to_be_visible()
    return element


def get_checkbox(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a checkbox widget with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stCheckbox").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def get_toggle(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a toggle widget with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stCheckbox").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def get_radio_option(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a radio button widget with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the 'radio' element.

    label : str or Pattern[str]
        The label of the radio element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stRadioOption").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def get_radio(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a radio widget with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.
    """
    # Prefer matching the widget label exactly to avoid substring collisions
    # similar to multiselect/date input helpers.
    if isinstance(label, re.Pattern):
        label_locator = locator.get_by_test_id("stWidgetLabel").filter(has_text=label)
    else:
        label_locator = locator.get_by_test_id("stWidgetLabel").get_by_text(
            label, exact=True
        )

    element = locator.get_by_test_id("stRadio").filter(has=label_locator)
    expect(element).to_be_visible()
    return element


def get_image(locator: Locator | Page, caption: str | re.Pattern[str]) -> Locator:
    """Get an image element with the given caption.

    Parameters
    ----------
    locator : Locator or Page
        The locator to search for the element.

    caption : str or Pattern[str]
        The caption of the image element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stImage").filter(
        has=locator.get_by_test_id("stImageCaption").filter(has_text=caption)
    )
    expect(element).to_be_visible()

    return element


def get_button(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a button widget with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = (
        locator.get_by_test_id("stButton").filter(has_text=label).locator("button")
    )
    expect(element).to_be_visible()
    return element


def get_popover(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a popover with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = locator.get_by_test_id("stPopover").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def open_popover(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Open a popover with the given label and return the popover container.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The popover container.
    """
    get_popover(locator, label).get_by_role("button").first.click()
    popover_container = locator.get_by_test_id("stPopoverBody")
    expect(popover_container).to_be_visible()
    return popover_container


def get_form_submit_button(
    locator: Locator | Page, label: str | re.Pattern[str]
) -> Locator:
    """Get a form submit button with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The element.
    """
    element = (
        locator.get_by_test_id("stFormSubmitButton")
        .filter(has_text=label)
        .locator("button")
    )
    expect(element).to_be_visible()
    return element


def get_expander(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a expander container with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the expander.

    label : str or Pattern[str]
        The label of the expander to get.

    Returns
    -------
    Locator
        The expander container.
    """
    element = locator.get_by_test_id("stExpander").filter(
        has=locator.locator("summary").filter(has_text=label)
    )
    expect(element).to_be_visible()
    return element


def get_number_input(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a number input with the given label.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    label : str or Pattern[str]
        The label of the element to get.

    Returns
    -------
    Locator
        The number input element.
    """
    element = locator.get_by_test_id("stNumberInput").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def get_markdown(
    locator: Locator | Page, text_inside_markdown: str | re.Pattern[str]
) -> Locator:
    """Get a markdown element with the given text inside.

    Parameters
    ----------
    locator : Locator
        The locator to search for the expander.

    text_inside_markdown : str or Pattern[str]
        Some text to use to identify the markdown element. The text should be contained
        in the markdown content.

    Returns
    -------
    Locator
        The expander content.
    """
    if isinstance(text_inside_markdown, str):
        text_inside_markdown = re.compile(text_inside_markdown)

    markdown_element = locator.get_by_test_id("stMarkdownContainer").filter(
        has_text=text_inside_markdown
    )
    expect(markdown_element).to_be_visible()
    return markdown_element


def get_text(locator: Locator | Page, text: str | re.Pattern[str]) -> Locator:
    """Get a text element with the given text."""
    if isinstance(text, str):
        text = re.compile(text)

    text_element = locator.get_by_test_id("stText").filter(has_text=text)

    expect(text_element).to_be_visible()
    return text_element


def get_caption(
    locator: Locator | Page, text_inside_caption: str | re.Pattern[str]
) -> Locator:
    """Get a caption element with the given text inside.

    Parameters
    ----------
    locator : Locator | Page
        The locator to search for the caption.

    text_inside_caption : str or Pattern[str]
        Some text to use to identify the caption element. The text should be contained
        in the caption content.

    Returns
    -------
    Locator
        The caption element.
    """
    if isinstance(text_inside_caption, str):
        text_inside_caption = re.compile(text_inside_caption)

    caption_element = locator.get_by_test_id("stCaptionContainer").filter(
        has_text=text_inside_caption
    )
    expect(caption_element).to_be_visible()
    return caption_element


def get_heading(
    locator: Locator | Page, text_inside_heading: str | re.Pattern[str]
) -> Locator:
    """Get a heading element with the given text inside.

    Works for st.title (h1), st.header (h2), and st.subheader (h3) since they
    all use the same stHeading test ID.

    Parameters
    ----------
    locator : Locator | Page
        The locator to search for the heading.

    text_inside_heading : str or Pattern[str]
        Some text to use to identify the heading element. The text should be contained
        in the heading content.

    Returns
    -------
    Locator
        The heading element container (stHeading).
    """
    if isinstance(text_inside_heading, str):
        text_inside_heading = re.compile(text_inside_heading)

    heading_element = locator.get_by_test_id("stHeading").filter(
        has_text=text_inside_heading
    )
    expect(heading_element).to_be_visible()
    return heading_element


def expect_prefixed_markdown(
    locator: FrameLocator | Locator | Page,
    expected_prefix: str,
    expected_markdown: str | re.Pattern[str],
    exact_match: bool = False,
) -> None:
    """Find the markdown with the prefix and then ensure that the
    `expected_markdown` is in the text as well.

    Splitting it into a `filter` and a `to_have_text` check has the advantage
    that we see the diff in case of a mismatch; this would not be the case if we
    just used the `filter`.

    Only one markdown-element must be returned, otherwise an error is thrown.

    Parameters
    ----------
    locator : Locator
        The locator to search for the markdown element.

    expected_prefix : str
        The prefix of the markdown element.

    expected_markdown : str or Pattern[str]
        The markdown content that should be found. If a pattern is provided,
        the text will be matched against this pattern.

    exact_match : bool, optional
        Whether the markdown should exactly match the `expected_markdown`, by default True.
        Otherwise, the `expected_markdown` must be contained in the markdown content.

    """
    selection_text = locator.get_by_test_id("stMarkdownContainer").filter(
        has_text=expected_prefix
    )
    if exact_match:
        text_to_match: str | re.Pattern[str]
        if isinstance(expected_markdown, re.Pattern):
            # Recompile the pattern with the prefix:
            text_to_match = re.compile(f"{expected_prefix} {expected_markdown.pattern}")
        else:
            text_to_match = f"{expected_prefix} {expected_markdown}"

        expect(selection_text).to_have_text(text_to_match)
    else:
        expect(selection_text).to_contain_text(expected_markdown)


def expect_markdown(
    locator: Locator | Page,
    expected_message: str | re.Pattern[str],
) -> None:
    """Expect markdown with the given message to be displayed in the app.

    Parameters
    ----------
    locator : Locator
        The locator to search for the exception element.

    expected_markdown : str or Pattern[str]
        The expected message to be displayed in the exception.
    """
    markdown_el = (
        locator.get_by_test_id("stMarkdown")
        .get_by_test_id("stMarkdownContainer")
        .filter(has_text=expected_message)
    )
    expect(markdown_el).to_be_visible()


def expect_text(
    locator: Locator | Page,
    expected_message: str | re.Pattern[str],
) -> None:
    """Expect a st.text element with the given message to be visible.

    Parameters
    ----------
    locator : Locator | Page
        The locator to search for the text element.

    expected_message : str or Pattern[str]
        The expected message to be displayed in the text element.
    """
    text_el = locator.get_by_test_id("stText").filter(has_text=expected_message)
    expect(text_el).to_be_visible()


def expect_exception(
    locator: Locator | Page,
    expected_message: str | re.Pattern[str] | None = None,
) -> None:
    """Expect an exception to be displayed in the app.

    Parameters
    ----------
    locator : Locator
        The locator to search for the exception element.

    expected_message : str or Pattern[str] or None
        The expected message to be displayed in the exception.
    """

    if expected_message is None:
        exception_el = locator.get_by_test_id("stException")
    else:
        exception_el = locator.get_by_test_id("stException").filter(
            has_text=expected_message
        )
    expect(exception_el).to_be_visible()


def expect_no_exception(locator: Locator | Page) -> None:
    exception_el = locator.get_by_test_id("stException")
    expect(exception_el).not_to_be_attached()


def expect_warning(
    locator: Locator | Page,
    expected_message: str | re.Pattern[str],
) -> None:
    """Expect a warning to be displayed in the app.

    Parameters
    ----------
    locator : Locator
        The locator to search for the warning element.

    expected_message : str or Pattern[str]
        The expected message to be displayed in the warning.
    """
    warning_el = locator.get_by_test_id("stAlert").filter(has_text=expected_message)
    expect(warning_el).to_be_visible()


def click_checkbox(
    page: Page,
    label: str | re.Pattern[str],
) -> None:
    """Click a checkbox with the given label
    and wait for the app to run.

    Parameters
    ----------
    page : Page
        The page to click the button on.

    label : str or Pattern[str]
        The label of the button to click.
    """
    checkbox_element = get_checkbox(page, label)
    checkbox_element.locator("label").first.click()
    wait_for_app_run(page)
    # Blur the active element after the app run so that focus rings from this
    # interaction don't bleed into subsequent snapshot assertions.
    page.evaluate("document.activeElement?.blur()")


def click_toggle(
    page: Page,
    label: str | re.Pattern[str],
) -> None:
    """Click a toggle with the given label
    and wait for the app to run.

    Parameters
    ----------
    page : Page
        The page to click the toggle on.

    label : str or Pattern[str]
        The label of the toggle to click.
    """
    click_checkbox(page, label)


def fill_number_input(
    locator: Locator | Page,
    label: str | re.Pattern[str],
    value: int,
) -> None:
    """Set the value of a number input.

    Parameters
    ----------
    locator : Locator
        The locator to search for the number input.

    label : str or Pattern[str]
        The label of the number input.

    value : int
        The value to set the number input to.
    """

    number_input_element = get_number_input(locator, label)
    number_input_element.locator("input").fill(str(value))
    # Submit value:
    number_input_element.press("Enter")
    wait_for_app_run(locator)


def select_radio_option(
    page: Page,
    option: str | re.Pattern[str],
    label: str | re.Pattern[str] | None = None,
) -> None:
    """Click a radio option with the given option label
    and wait for the app to run.

    Parameters
    ----------
    page : Page
        The page to click the radio option on.

    option : str or Pattern[str]
        The option label of the radio option to click.

    label : str or Pattern[str] or None
        The label of the radio group. If None, the radio option
        is searched on the full page.
    """
    locator: Page | Locator = page

    if label is not None:
        # Get the radio group widget:
        locator = get_radio(page, label)

    get_radio_option(locator, option).click()
    wait_for_app_run(page)


def click_button(
    page: Page,
    label: str | re.Pattern[str],
) -> None:
    """Click a button with the given label
    and wait for the app to run.

    Parameters
    ----------
    page : Page
        The page to click the button on.

    label : str or Pattern[str]
        The label of the button to click.
    """
    button_element = get_button(page, label)
    button_element.click()
    wait_for_app_run(page)


def click_form_button(
    page: Page,
    label: str | re.Pattern[str],
) -> None:
    """Click a form submit button with the given label
    and wait for the app to run.

    Parameters
    ----------
    page : Page
        The page to click the button on.

    label : str or Pattern[str]
        The label of the button to click.
    """
    button_element = get_form_submit_button(page, label)
    button_element.click()
    wait_for_app_run(page)


def expect_help_tooltip(
    app: LocatorContext,
    element_with_help_tooltip: Locator,
    tooltip_text: str | re.Pattern[str],
) -> None:
    """Expect a tooltip to be displayed when hovering over the help symbol of an element.

    This only works for elements that have our shared help tooltip implemented.
    It doesn't work for elements with a custom tooltip implementation, e.g. st.button.

    The element gets unhovered after the tooltip is checked.

    Parameters
    ----------
    app : LocatorContext
        The Playwright context to search for the tooltip (page, frame, or
        `AppTarget`).

    element_with_help_tooltip : Locator
        The locator of the element with the help tooltip.

    tooltip_text : str or Pattern[str]
        The text of the tooltip to expect.
    """
    # Reset hover state to ensure no stale tooltips are visible
    reset_hovering(app)

    hover_target = element_with_help_tooltip.get_by_test_id("stTooltipHoverTarget")
    expect(hover_target).to_be_visible()

    tooltip_content = app.get_by_test_id("stTooltipContent")
    expect(tooltip_content).not_to_be_attached()

    hover_target.hover()

    expect(tooltip_content).to_be_visible()
    expect(tooltip_content).to_have_text(tooltip_text)

    # reset the hovering in case this method is called multiple times in the same test
    reset_hovering(app)
    expect(tooltip_content).not_to_be_attached()


def expect_label_truncated(element: Locator) -> None:
    """Expect the markdown label inside ``element`` to be ellipsized.

    Verifies the rendered label is actually clipped (its content is wider than the
    space available for it), rather than only checking that a ``wrap``/``title``
    attribute was set. Use this together with a fixed width narrower than the
    label so the truncation is deterministic.

    Parameters
    ----------
    element : Locator
        A locator whose subtree contains a single label markdown or caption
        container (e.g. a button, popover trigger, or ``st.caption``).
    """
    # Ellipsis is applied on the markdown/caption container (and may also be
    # on nested paragraphs). Measure the container so this stays valid when
    # wrap=False flattens leftover block remnants into inline siblings.
    label = element.locator(
        '[data-testid="stMarkdownContainer"], [data-testid="stCaptionContainer"]'
    ).first
    expect(label).to_be_visible()
    # Retry until layout is stable — a one-shot evaluate can race with flex
    # sizing even after the label is visible.
    wait_until(
        element.page,
        lambda: label.evaluate("el => el.scrollWidth > el.clientWidth"),
    )


def reset_hovering(locator: LocatorContext) -> None:
    """Reset the hovering of the app.

    This can be used to ensure that there aren't unexpected UI elements visible
    based on the current mouse position.
    """
    app_root = _resolve_app_root_context(locator)
    app_root.get_by_test_id("stApp").hover(
        position={"x": 0, "y": 0}, no_wait_after=True, force=True
    )


def reset_focus(locator: LocatorContext) -> None:
    """Reset the focus of the app."""
    app_root = _resolve_app_root_context(locator)
    app_root.get_by_test_id("stApp").click(position={"x": 0, "y": 0}, force=True)


def tab_until_focused(page: Page, locator: Locator, max_tabs: int = 50) -> None:
    """Tab through the page until the given locator is focused.

    This is a small utility to make keyboard navigation tests resilient.
    Hard-coding an exact number of <Tab> presses tends to be brittle because tab
    order can change when unrelated UI gains/removes focusable elements.

    Parameters
    ----------
    page : Page
        The Playwright page to send Tab key presses to.

    locator : Locator
        The locator of the element that should eventually receive focus.

    max_tabs : int
        The maximum number of Tab presses before failing the test.

    Notes
    -----
    This helper assumes the page already has a reasonable starting focus state
    (for example, by clicking in the app first or calling `reset_focus()`). If
    nothing in the document is focused, initial <Tab> behavior can vary and the
    test may become flaky.
    """
    expect(locator).to_be_attached()

    consecutive_eval_errors = 0
    for _ in range(max_tabs):
        page.keyboard.press("Tab")
        try:
            if locator.evaluate("el => el.matches(':focus')"):
                return
            consecutive_eval_errors = 0
        except PlaywrightError:
            # Locator may detach during rerenders triggered by focus/hover changes.
            # Keep tabbing until things stabilize (bounded by max_tabs).
            consecutive_eval_errors += 1
            # If the locator stays detached for several iterations, it's likely
            # not a transient re-render anymore. Fail fast with a clearer error.
            if consecutive_eval_errors >= 5:
                raise AssertionError(
                    "Locator became detached repeatedly while tabbing to focus. "
                    "Ensure the element is present and stable in the DOM."
                )

    raise AssertionError(
        "Element did not receive focus after tabbing. "
        f"Attempted {max_tabs} Tab presses."
    )


def expect_script_state(
    page: Page,
    state: Literal[
        "initial",
        "running",
        "notRunning",
        "rerunRequested",
        "stopRequested",
        "compilationError",
    ],
) -> None:
    """Expect the app to be in a specific script state.

    Parameters
    ----------
    page : Page
        The page to search for the script state.

    state :
        The expected script state.
    """
    page.wait_for_selector(
        f"[data-testid='stApp'][data-test-script-state='{state}']",
        timeout=10000,
        state="attached",
    )


def get_element_by_key(locator: Locator | Page, key: str) -> Locator:
    """Get an element with the given user-defined key.

    Parameters
    ----------
    locator : Locator
        The locator to search for the element.

    key : str
        The user-defined key of the element

    Returns
    -------
    Locator
        The element.

    """
    class_name = re.sub(r"[^a-zA-Z0-9_-]", "-", key.strip())
    class_name = f"st-key-{class_name}"
    return locator.locator(f".{class_name}")


def expand_sidebar(app: Page) -> Locator:
    """Expands the sidebar.

    Returns
    -------
    Locator
        The sidebar element.
    """
    app.get_by_test_id("stExpandSidebarButton").click()
    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_be_visible()
    return sidebar


def check_top_level_class(app: Page, test_id: str) -> None:
    """Check that the top level class is correctly set.

    It should be the same as the test id of the element
    and set on the same component.

    Parameters
    ----------
    app : Page
        The page to search for the element.

    test_id : str
        The test id of the element to check.
    """
    expect(app.get_by_test_id(test_id).first).to_have_class(re.compile(test_id))


def register_connection_status_observer(page_or_frame: Page | Frame | None) -> None:
    if page_or_frame is None:
        return

    page_or_frame.evaluate("""async () => {
        window.streamlitPlaywrightDebugConnectionStatuses = [];
        const callback = (mutationList, observer) => {
            if (!mutationList || mutationList.length === 0) {
                return
            }
            const target = mutationList[0].target
            if (!target) {
                return
            }
            let state = target
                            .getAttribute('data-test-connection-state')
                            .toUpperCase();
            window.streamlitPlaywrightDebugConnectionStatuses.push(state);
        }
        const observer = new MutationObserver(callback);
        // Observe app status for changes
        const targetNode = document.querySelector('[data-testid=stApp]')
        if (!targetNode) {
            console.log("stApp not found")
            return
        }
        const config = {
            childList: false,
            subtree: false,
            attributeFilter: ['data-test-connection-state']
        };
        observer.observe(targetNode, config);
    }""")


def get_observed_connection_statuses(page_or_frame: Page | Frame | None) -> list[str]:
    if page_or_frame is None:
        return []

    return cast(
        "list[str]",
        page_or_frame.evaluate(
            "() => window.streamlitPlaywrightDebugConnectionStatuses"
        ),
    )


def expect_connection_status(
    page_or_frame: Page | Frame | None, expected_status: str, callable_action: str
) -> None:
    """Wait for the expected_status to appear in the app's connection-state attribute.

    Uses the browser's MutationObserver API to observe changes to the DOM. This way,
    we will never have a race condition between calling disconnect and checking the
    status.
    If the status is not observed within 1 second, the promise will resolved with an
    error message. We don't use reject because on Firefox this seem to cause an
    undefined error which is not as precise as our error message.
    Otherwise, the promise is resolved with the status.

    The resolved status will be uppercased.
    """

    if page_or_frame is None:
        return

    status = page_or_frame.evaluate(
        """async ([expectedStatus]) => {
                // the first call to resolve will be the one returned to the caller
                // so its either the observed status or the timeout. Subsequent
                // calls are no-ops.
                const p = new Promise((resolve) => {
                    // Define a timeoutId so that we can cancel the timeout in the
                    // callback upon success
                    let timeoutId = null
                    let resolved = false
                    const callback = (mutationList, observer) => {
                        if (!mutationList || mutationList.length === 0) {
                            return
                        }
                        const target = mutationList[0].target
                        if (!target) {
                            return
                        }
                        let state = target
                                        .getAttribute('data-test-connection-state')
                                        .toUpperCase();
                        if (state.indexOf(expectedStatus.toUpperCase()) > -1) {
                            resolved = true
                            if (timeoutId) clearTimeout(timeoutId)
                            if (observer) observer.disconnect()
                            resolve(state)
                        }
                    }
                    const observer = new MutationObserver(callback);
                    // Observe app status for changes
                    const targetNode = document.querySelector('[data-testid=stApp]')
                    if (!targetNode) {
                        resolve("stApp not found")
                        return
                    }
                    const config = {
                        childList: false,
                        subtree: false,
                        attributeFilter: ['data-test-connection-state']
                    };
                    observer.observe(targetNode, config);
            """
        + callable_action
        + """
                    if (!resolved) {
                        timeoutId = setTimeout(() => {
                            if (observer) observer.disconnect()
                            resolve(`timeout: did not observe status '${expectedStatus}'`)
                            return
                        }, 1500);
                    }
                })

                const status = await p
                return status
            }
            """,
        [expected_status],
    )
    assert status == expected_status, status


def expect_no_skeletons(
    locator: Locator | Page | FrameLocator, timeout: int = 10000
) -> None:
    """Expect no skeletons to be visible on the page.

    This is useful to check that all elements have fully loaded.
    """
    expect(locator.get_by_test_id("stSkeleton")).to_have_count(0, timeout=timeout)


def wait_for_all_images_to_be_loaded(page: Page) -> None:
    # Wait to make sure that the images have been loaded
    page.wait_for_function("""() => {
        const images = Array.from(document.querySelectorAll('img'));
        return images.every(img => img.complete && img.naturalHeight !== 0);
    }
    """)


def expect_font(
    page: Page,
    font_family: str,
    style: str = "normal",
    weight: str = "normal",
    timeout: int = 20000,
) -> None:
    """
    Wait until the given font_family is recognized as available by the browser.
    Uses document.fonts.check within a wait_for_function call.

    Only check if the browser supports the Font Loading API.
    If the browser can render 'fontName' at 16px, it returns true.

    Parameters
    ----------
        page: Page
            The Playwright Page object.
        font_family: str
            The name of the font family to check.
        style: str
            The style of the font to check (default: "normal").
        weight: str
            The weight of the font to check (default: "normal").
        timeout: int
            How long to wait in milliseconds (default: 20000).

    Raises
    ------
        TimeoutError: If the font isn't recognized in time
    """
    font = f"{style} {weight} 16px '{font_family}'"
    # Remove single quotes if the font name has a space in it
    if " " in font_family:
        font = font.replace("'", "")

    check_script = """
    (font) => {
    if (!('fonts' in document)) return false;
    return document.fonts.ready.then(() => document.fonts.check(font));
    }
    """
    page.wait_for_function(check_script, arg=font, timeout=timeout)


def is_child_bounding_box_inside_parent(
    child_locator: Locator, parent_locator: Locator
) -> bool:
    """
    Checks if the bounding box of child_locator is fully within
    the bounding box of parent_locator.

    Parameters
    ----------
    child_locator : Locator
        The locator of the child element.

    parent_locator : Locator
        The locator of the parent element.

    Returns
    -------
    bool
        True if the child's bounding box lies completely within
        the parent's bounding box; otherwise, False.
    """
    parent_box = parent_locator.bounding_box()
    child_box = child_locator.bounding_box()

    # bounding_box() can return None if the element is invisible or not rendered.
    if parent_box is None or child_box is None:
        return False

    return (
        child_box["x"] >= parent_box["x"]
        and child_box["y"] >= parent_box["y"]
        and (child_box["x"] + child_box["width"])
        <= (parent_box["x"] + parent_box["width"])
        and (child_box["y"] + child_box["height"])
        <= (parent_box["y"] + parent_box["height"])
    )


def get_button_group(app: Page, key: str) -> Locator:
    """Get a button group with the given key.

    Parameters
    ----------
    app : Page
        The page to search for the button group.

    key : str
        The key of the button group to get.

    Returns
    -------
    Locator
        The button group.
    """
    return get_element_by_key(app, key).get_by_test_id("stButtonGroup").first


def get_button_group_options(app: Page, key: str) -> Locator:
    """Get the option list inside a button group (pills / segmented control).

    This is the horizontal scrollport when ``wrap`` is false.

    Parameters
    ----------
    app : Page
        The page to search for the button group.

    key : str
        The key of the button group.

    Returns
    -------
    Locator
        The option list (``group`` or ``radiogroup`` role).
    """
    button_group = get_button_group(app, key)
    return (
        button_group.get_by_role("group")
        .or_(button_group.get_by_role("radiogroup"))
        .first
    )


def expect_button_group_overflows(options: Locator) -> None:
    """Wait until the option list has local horizontal overflow and an edge fade.

    The fade attributes (``data-can-scroll-start`` / ``data-can-scroll-end``)
    prove the group itself is the scrollport, not the page.

    Parameters
    ----------
    options : Locator
        The option list from :func:`get_button_group_options`.
    """
    wait_until(
        options.page,
        lambda: (
            options.evaluate(
                """el => {
              if (el.scrollWidth <= el.clientWidth) return false
              return (
                el.hasAttribute("data-can-scroll-start")
                || el.hasAttribute("data-can-scroll-end")
              )
            }"""
            )
            is True
        ),
    )


def expect_selected_option_in_view(options: Locator) -> None:
    """Wait until the selected option is fully visible in the option list.

    When an edge is fading (``data-can-scroll-start`` / ``end``), honors
    ``scroll-padding-inline`` so an option sitting in that fade is not
    treated as in view. First/last options can sit flush with a non-fading
    edge because max scroll cannot inset them.

    Parameters
    ----------
    options : Locator
        The option list from :func:`get_button_group_options`.
    """
    expect(options.locator("button[data-selected]").first).to_be_visible()
    wait_until(
        options.page,
        lambda: (
            options.evaluate(
                """el => {
              const selected = el.querySelector('[data-selected]');
              if (!selected) return false;
              const group = el.getBoundingClientRect();
              const sel = selected.getBoundingClientRect();
              const cs = getComputedStyle(el);
              const padStart = el.hasAttribute('data-can-scroll-start')
                ? parseFloat(cs.scrollPaddingInlineStart) || 0
                : 0;
              const padEnd = el.hasAttribute('data-can-scroll-end')
                ? parseFloat(cs.scrollPaddingInlineEnd) || 0
                : 0;
              // ±1px absorbs sub-pixel rounding across browsers.
              return (
                sel.left >= group.left + padStart - 1 &&
                sel.right <= group.right - padEnd + 1
              );
            }"""
            )
            is True
        ),
    )


def get_feedback(app: Page, key: str) -> Locator:
    """Get a feedback widget with the given key.

    Parameters
    ----------
    app : Page
        The page to search for the feedback widget.

    key : str
        The key of the feedback widget to get.

    Returns
    -------
    Locator
        The feedback widget.
    """
    return get_element_by_key(app, key).get_by_test_id("stFeedback").first


def get_segment_button(locator: Locator, text: str) -> Locator:
    """Get a segment button with the given button group.

    Parameters
    ----------
    locator : Locator
        The locator of the button groupto search for the segment button.

    text : str
        The text of the segment button to get.

    Returns
    -------
    Locator
        The segment button.
    """
    return locator.locator("button[data-variant='segmented_control']").filter(
        has_text=text
    )


def goto_app(page: Page, url: str) -> None:
    """Navigate to an app based on a given URL and wait for the app to be loaded.

    Parameters
    ----------
    page : Page
        The page to navigate to the given URL.

    url : str
        The URL to navigate to.
    """
    page.goto(url)
    wait_for_app_loaded(page)


def flush_print_media_change(page: Page) -> None:
    """Yield one task after ``emulate_media`` changes the media.

    Playwright queues media-query ``change`` events for the next task. Yielding
    delivers them before assertions read the printed layout.

    Parameters
    ----------
    page : Page
        The page that emulates print media.
    """
    page.evaluate("() => new Promise(resolve => setTimeout(resolve, 0))")


def start_browser_print(page: Page) -> None:
    """Enter print the way a browser does: ``beforeprint``, then print media.

    A browser fires ``beforeprint`` while screen media is still active and
    switches to print afterwards. Print colors are forced, as in a PDF.

    Parameters
    ----------
    page : Page
        The page to print.
    """
    page.evaluate("() => window.dispatchEvent(new Event('beforeprint'))")
    page.emulate_media(media="print", forced_colors="active")
    flush_print_media_change(page)


def end_browser_print(page: Page) -> None:
    """Fire ``afterprint`` and restore screen media.

    Parameters
    ----------
    page : Page
        The page that was printed.
    """
    page.evaluate("() => window.dispatchEvent(new Event('afterprint'))")
    page.emulate_media(media="screen", forced_colors="none")
    flush_print_media_change(page)


def get_metric(locator: Locator | Page, label: str | re.Pattern[str]) -> Locator:
    """Get a metric element with the given label.

    Parameters
    ----------
    locator : Locator | Page
        The locator to search for the metric element.

    label : str | re.Pattern[str]
        The label of the metric element to get.

    Returns
    -------
    Locator
        The metric element.
    """
    element = locator.get_by_test_id("stMetric").filter(has_text=label)
    expect(element).to_be_visible()
    return element


def wait_for_images_loaded(locator: Locator, timeout: int = 5000) -> None:
    """Wait for all images within a locator to be fully loaded and decoded.

    This is useful for stabilizing snapshot tests that include images,
    especially in browsers like webkit that may have timing variations
    in image loading/decoding.

    Parameters
    ----------
    locator : Locator
        The locator containing the images to wait for.

    timeout : int
        Maximum time to wait in milliseconds. Defaults to 5000ms.
    """
    locator.evaluate(
        """(element) => {
            const images = element.querySelectorAll('img');
            return Promise.all(
                Array.from(images).map(async img => {
                    // Wait for image to load if not complete yet
                    if (!img.complete) {
                        await new Promise((resolve, reject) => {
                            img.addEventListener('load', resolve, { once: true });
                            img.addEventListener('error', reject, { once: true });
                        });
                    }
                    // Check for already-failed images (complete but no content)
                    if (img.naturalWidth === 0) {
                        throw new Error('Image failed to load: ' + img.src);
                    }
                    // Wait for the image to be decoded (ready for rendering)
                    // This is important for webkit which may have timing variations
                    // between load and decode completion
                    await img.decode();
                })
            );
        }""",
        timeout=timeout,
    )


def open_json_path_tooltip(page: Page, json_element: Locator) -> Locator:
    """Click a JSON string value and wait for the path tooltip.

    react-json-view puts a collapse-toggle on ``.string-value`` and the
    path-select handler on the parent ``.variable-value``. On webkit, the
    child re-render can swallow the bubbled click so the tooltip never
    opens. If that happens, click the parent to fire ``onSelect`` directly.
    """
    string_value = json_element.locator(".string-value").first
    expect(string_value).to_be_visible()
    string_value.click()

    tooltip = page.get_by_test_id("stJsonPathTooltip")
    try:
        expect(tooltip).to_be_visible(timeout=1000)
    except AssertionError:
        json_element.locator(".variable-value").first.evaluate("el => el.click()")
        expect(tooltip).to_be_visible()
    return tooltip
