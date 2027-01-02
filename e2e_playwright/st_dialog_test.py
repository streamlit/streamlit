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
from playwright.sync_api import FloatRect, Locator, Page, Position, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from e2e_playwright.conftest import ImageCompareFunction, wait_for_app_run, wait_until
from e2e_playwright.shared.app_utils import (
    COMMAND_KEY,
    check_top_level_class,
    click_button,
    expect_exception,
    expect_markdown,
    expect_no_exception,
    expect_prefixed_markdown,
    get_button,
    get_color_picker,
    get_element_by_key,
    get_markdown,
    get_selectbox,
    is_child_bounding_box_inside_parent,
    open_json_path_tooltip,
    reset_focus,
    reset_hovering,
    select_selectbox_option,
    tab_until_focused,
)
from e2e_playwright.shared.dataframe_utils import (
    open_column_menu,
)
from e2e_playwright.shared.react18_utils import wait_for_react_stability
from e2e_playwright.shared.vega_utils import get_vega_graphics_document

modal_test_id = "stDialog"


def open_dialog_with_images(app: Page):
    click_button(app, "Open Dialog with Images")


def open_dialog_without_images(app: Page):
    click_button(app, "Open Dialog without Images")


def open_dialog_with_date_input(app: Page):
    click_button(app, "Open Dialog with Date Input")


def open_dialog_with_icon(app: Page):
    click_button(app, "Open Dialog with Icon")


def open_dialog_with_spinner_icon(app: Page):
    click_button(app, "Open Dialog with Spinner Icon")


def open_dialog_with_material_icon(app: Page):
    click_button(app, "Open Dialog with Material Icon")


def open_large_width_dialog(app: Page):
    click_button(app, "Open large-width Dialog")


def open_medium_width_dialog(app: Page):
    click_button(app, "Open medium-width Dialog")


def open_pixel_width_400_dialog(app: Page):
    click_button(app, "Open 400px Dialog")


def open_pixel_width_200_dialog(app: Page):
    click_button(app, "Open 200px Dialog")


def open_pixel_width_100_dialog(app: Page):
    click_button(app, "Open 100px Dialog")


def open_pixel_width_2000_dialog(app: Page):
    click_button(app, "Open 2000px Dialog")


def open_pixel_width_drawer_dialog(app: Page):
    click_button(app, "Open 420px Left Drawer")
    _wait_for_drawer_enter(app)


def open_headings_dialogs(app: Page):
    click_button(app, "Open headings Dialog")


def open_sidebar_dialog(app: Page):
    click_button(app, "Open Sidebar-Dialog")


def open_dialog_with_internal_error(app: Page):
    click_button(app, "Open Dialog with Key Error")


def open_nested_dialogs(app: Page):
    click_button(app, "Open Nested Dialogs")


def open_submit_button_dialog(app: Page):
    click_button(app, "Open submit-button Dialog")


def open_dialog_with_copy_buttons(app: Page):
    click_button(app, "Open Dialog with Copy Buttons")


def open_dialog_with_deprecation_warning(app: Page):
    click_button(app, "Open Dialog with deprecation warning")


def open_dialog_with_chart(app: Page):
    click_button(app, "Open Chart Dialog")


def open_dialog_with_layered_chart(app: Page):
    click_button(app, "Open Layered Chart Dialog")


def open_dialog_with_rerun(app: Page):
    click_button(app, "Open Dialog with rerun")


def open_dialog_with_long_title(app: Page):
    click_button(app, "Open Dialog with long title")


def open_non_dismissible_dialog(app: Page):
    click_button(app, "Open Non-dismissible Dialog")


def open_on_dismiss_rerun_dialog(app: Page):
    click_button(app, "Open on_dismiss=rerun Dialog")


def open_on_dismiss_callback_dialog(app: Page):
    click_button(app, "Open on_dismiss callback Dialog")


def _wait_for_drawer_enter(app: Page) -> None:
    """Wait until the side-drawer enter animation has finished.

    React Aria keeps ``data-entering`` on the overlay until the CSS animation
    ends. Geometry assertions (flush edges, width) are wrong mid-slide.
    """
    overlay = app.get_by_test_id(modal_test_id)
    expect(overlay).to_be_attached()
    expect(overlay).not_to_have_attribute("data-entering")


def open_left_drawer_dialog(app: Page):
    click_button(app, "Open Left Drawer")
    _wait_for_drawer_enter(app)


def open_right_drawer_dialog(app: Page):
    click_button(app, "Open Right Drawer")
    _wait_for_drawer_enter(app)


def open_tall_left_drawer_dialog(app: Page):
    click_button(app, "Open Tall Left Drawer")
    _wait_for_drawer_enter(app)


def open_dialog_that_blocks_after_close(app: Page):
    click_button(app, "Open dialog that blocks after close")


def click_to_dismiss(app: Page):
    # Click somewhere outside the close popover container:
    app.keyboard.press("Escape")


def test_displays_dialog_properly(app: Page):
    """Test that dialog is displayed properly."""
    open_dialog_with_images(app)
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(1)


def _test_dialog_closes_properly(app: Page):
    """Test that dialog closes after clicking on action button."""
    open_dialog_with_images(app)
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(1)
    close_button = main_dialog.get_by_test_id("stButton").locator("button").first
    close_button.scroll_into_view_if_needed()
    close_button.click()
    wait_for_app_run(app)
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(0)


def test_dialog_closes_properly(app: Page):
    """Test that dialog closes after clicking on action button."""
    _test_dialog_closes_properly(app)


@pytest.mark.performance
def test_dialog_open_and_close_performance(app: Page):
    _test_dialog_closes_properly(app)


def test_dialog_dismisses_properly(app: Page):
    """Test that dialog is dismissed properly after clicking on close (= dismiss)."""
    open_dialog_with_images(app)
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(1)

    click_to_dismiss(app)
    expect(main_dialog).not_to_be_visible()
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(0)


def test_dialog_reopens_properly_after_dismiss(app: Page):
    """Test that dialog reopens after dismiss."""

    # open and close the dialog multiple times
    for _ in range(10):
        open_dialog_without_images(app)

        main_dialog = app.get_by_test_id(modal_test_id)
        expect(main_dialog).to_have_count(1)

        click_to_dismiss(app)
        expect(main_dialog).not_to_be_attached()

        main_dialog = app.get_by_test_id(modal_test_id)
        expect(main_dialog).to_have_count(0)


def test_dialog_reopens_properly_after_close(app: Page):
    """Test that dialog reopens properly after closing by action button click."""
    # open and close the dialog multiple times
    for _ in range(5):
        open_dialog_with_images(app)

        wait_for_app_run(app, wait_delay=250)
        main_dialog = app.get_by_test_id(modal_test_id)

        expect(main_dialog).to_have_count(1)
        close_button = main_dialog.get_by_test_id("stButton").locator("button").first
        close_button.scroll_into_view_if_needed()
        close_button.click()
        wait_for_app_run(app, wait_delay=250)
        main_dialog = app.get_by_test_id(modal_test_id)
        expect(main_dialog).to_have_count(0)


def test_help_tooltip_does_not_reopen_after_dialog_closes(app: Page, browser_name: str):
    """Test that a trigger's help tooltip stays hidden after a mouse close (#17562).

    Closing a dialog returns focus to the button that opened it. That focus must not
    show the button's help tooltip, while keyboard focus still does.
    """
    # Buttons with help render a hidden copy for narrow screens; get_by_role only
    # matches the visible one.
    trigger = get_element_by_key(app, "help-button-dialog-btn").get_by_role(
        "button", name="Open dialog from help button"
    )
    dialog = app.get_by_test_id(modal_test_id)
    tooltip = app.get_by_test_id("stTooltipContent")

    # Close with the dialog's close button.
    trigger.click()
    expect(dialog).to_be_visible()
    dialog.get_by_label("Close").click()
    expect(dialog).not_to_be_attached()
    # WebKit may not focus buttons on click, so there may be no focus to restore.
    if browser_name != "webkit":
        expect(trigger).to_be_focused()
    reset_hovering(app)
    wait_for_react_stability(app)
    expect(tooltip).not_to_be_attached()

    # Close with an inner button that calls st.rerun(), opening the dialog again
    # from the trigger. Whether focus returns to the trigger after this unmount
    # depends on the browser and timing, so it isn't asserted here.
    trigger.click()
    expect(dialog).to_be_visible()
    get_button(dialog, "Done").click()
    expect(dialog).not_to_be_attached()
    wait_for_app_run(app)
    reset_hovering(app)
    wait_for_react_stability(app)
    expect(tooltip).not_to_be_attached()

    # Keyboard focus on the same trigger still shows its tooltip.
    reset_focus(app)
    tab_until_focused(app, trigger, max_tabs=100)
    expect(tooltip).to_be_visible()
    expect(tooltip).to_have_text("Help for the dialog trigger")


def test_dialog_allows_interacting_with_date_input_calendar(app: Page):
    """Test that nested widget overlays render above dialog overlays."""
    open_dialog_with_date_input(app)
    dialog = app.get_by_role("dialog")
    expect(dialog).to_be_visible()

    dialog.get_by_test_id("stDateInput").get_by_test_id("stDateInputField").get_by_role(
        "spinbutton"
    ).first.click()
    calendar = app.get_by_test_id("stDateInputCalendar")
    expect(calendar).to_be_visible()

    calendar.get_by_label("Tuesday, January 2, 2024").click()
    wait_for_app_run(app)

    expect_markdown(dialog, "Due Date Value: 2024-01-02")

    select_selectbox_option(dialog, "Status", "Paid")
    expect_markdown(dialog, "Status Value: Paid")

    dialog.get_by_role("combobox", name="Tags").click()
    app.get_by_role("option", name="Utilities", exact=True).first.click()
    wait_for_app_run(app)

    expect_markdown(dialog, "Tags Value: ['Utilities']")


def test_dialog_keeps_tab_focus_with_open_select_menus(app: Page):
    """Tab from an open selectbox or multiselect closes the menu and keeps focus inside the dialog."""
    open_dialog_with_date_input(app)
    dialog = app.get_by_role("dialog")
    expect(dialog).to_be_visible()

    selectbox_input = get_selectbox(dialog, "Status").locator("input").first
    selectbox_input.click()
    selectbox_input.press("ArrowDown")
    selectbox_dropdown = app.get_by_test_id("stSelectboxVirtualDropdown")
    expect(selectbox_dropdown).to_be_visible()

    selectbox_input.press("Tab")
    expect(selectbox_dropdown).not_to_be_visible()
    expect_markdown(dialog, "Status Value: Draft")
    expect(dialog.get_by_role("combobox", name="Tags")).to_be_focused()

    tags_input = dialog.get_by_role("combobox", name="Tags")
    tags_input.press("ArrowDown")
    multiselect_dropdown = app.get_by_test_id("stMultiSelectDropdown")
    expect(multiselect_dropdown).to_be_visible()

    tags_input.press("Tab")
    expect(multiselect_dropdown).not_to_be_visible()
    expect_markdown(dialog, "Tags Value: []")
    expect(tags_input).not_to_be_focused()
    expect(dialog.locator(":focus")).to_be_visible()


def test_dialog_allows_interacting_with_widget_in_popover(app: Page):
    """Widgets inside an st.popover opened inside an st.dialog must be
    interactable — the popover body must not be occluded by the dialog's
    React Aria overlay (regression coverage for #16005).
    """
    click_button(app, "Open Dialog with Popover")
    dialog = app.get_by_test_id(modal_test_id)
    expect(dialog).to_be_visible()

    dialog.get_by_role("button", name="Open popover").click()
    popover_body = app.get_by_test_id("stPopoverBody")
    expect(popover_body).to_be_visible()

    # The popover body must land above the dialog for hit-testing: its parent
    # container (the FloatingPortal host) must not be `inert`. Without the fix,
    # the popover body's own DIV is above the dialog visually, but its parent
    # is marked inert by React Aria's ModalOverlay — so `elementFromPoint` at
    # the widget's center returns the dialog rather than the widget.
    select_selectbox_option(popover_body, "Fruit", "Banana")
    expect_markdown(popover_body, "picked: Banana")

    # The dialog must not be dismissed by the interaction inside the popover.
    expect(dialog).to_be_visible()


def test_dialog_allows_interacting_with_color_picker(app: Page):
    """A color picker palette opened inside an st.dialog must stay interactive
    without dismissing the dialog (regression coverage for #16538).
    """
    click_button(app, "Open Dialog with Color Picker")
    dialog = app.get_by_test_id(modal_test_id)
    expect(dialog).to_be_visible()

    color_picker = get_color_picker(dialog, "Dialog color picker")
    color_picker.get_by_test_id("stColorPickerBlock").click()

    popover = app.get_by_test_id("stColorPickerPopover")
    expect(popover).to_be_visible()
    popover.locator("input").fill("#1a2b3c")

    # Close the palette with a click that stays inside the dialog, which must
    # remain open.
    dialog.get_by_text("Dialog color picker", exact=True).click()
    wait_for_app_run(app)

    expect_markdown(dialog, "Selected color: #1a2b3c")
    expect(dialog).to_be_visible()


def test_dialog_allows_interacting_with_menu_button(app: Page):
    """A menu button dropdown opened inside an st.dialog must stay interactive
    without dismissing the dialog.
    """
    click_button(app, "Open Dialog with Menu Button")
    dialog = app.get_by_test_id(modal_test_id)
    expect(dialog).to_be_visible()

    dialog.get_by_test_id("stMenuButtonButton").click()
    menu_body = app.get_by_test_id("stMenuButtonBody")
    expect(menu_body).to_be_visible()

    # Click a menu option — this verifies the menu items are not inert
    menu_body.get_by_role("menuitem", name="Beta").click()
    wait_for_app_run(app)

    expect_markdown(dialog, "menu selected: Beta")
    expect(dialog).to_be_visible()


def test_dialog_allows_interacting_with_json_path_tooltip(app: Page):
    """A JSON path tooltip opened inside an st.dialog must stay interactive
    without dismissing the dialog.
    """
    click_button(app, "Open Dialog with JSON Path Tooltip")
    dialog = app.get_by_test_id(modal_test_id)
    expect(dialog).to_be_visible()

    json_element = dialog.get_by_test_id("stJson")
    expect(json_element).to_be_visible()
    tooltip = open_json_path_tooltip(app, json_element)

    # The copy button inside the tooltip must be clickable (not inert)
    copy_button = tooltip.get_by_role("button", name="Copy to clipboard")
    expect(copy_button).to_be_visible()
    copy_button.click()

    # The dialog must not be dismissed by the interaction
    expect(dialog).to_be_visible()


def test_dialog_stays_dismissed_when_interacting_with_different_fragment(app: Page):
    """Dismissing a dialog is a UI-only interaction as of today (the Python backend does
    not know about this). We use a deltaMsgReceivedAt to differentiate React renders
    for dialogs triggered via a new backend message which changes the id vs. other
    interactions. This test ensures that the dialog stays dismissed when interacting
    with a different fragment.
    """

    open_dialog_without_images(app)

    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(1)

    click_to_dismiss(app)
    expect(main_dialog).not_to_be_attached()

    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(0)

    # interact with unrelated fragment
    click_button(app, "Fragment Button")
    expect_markdown(app, "Fragment Button clicked")

    # dialog is still closed and did not reopen
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(0)

    # reopen dialog
    open_dialog_without_images(app)

    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(1)


# The viewport check is flaky on webkit, but the
# videos from the flaky tests look fine.
@pytest.mark.skip_browser("webkit")
def test_dialog_is_scrollable(app: Page):
    """Test that the dialog is scrollable."""
    open_dialog_with_images(app)
    wait_for_app_run(app)
    main_dialog = app.get_by_test_id(modal_test_id)
    close_button = get_button(main_dialog, "Submit")
    expect(close_button).not_to_be_in_viewport()
    close_button.hover()
    close_button.scroll_into_view_if_needed()
    expect(close_button).to_be_in_viewport()


def test_fullscreen_is_disabled_for_dialog_elements(app: Page):
    """Test that elements within the dialog do not show the fullscreen option."""
    open_dialog_with_images(app)
    wait_for_app_run(app)
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(1)

    # check that the dataframe does not have the fullscreen button
    dataframe_toolbar = app.get_by_test_id("stElementToolbarButton")
    # 3 elements are in the toolbar: download, search, column visibility
    expect(dataframe_toolbar).to_have_count(3)


def test_actions_for_dialog_headings(app: Page):
    """Test that dialog headings show the tooltip icon but not the link icon."""
    open_headings_dialogs(app)
    wait_for_app_run(app)
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(1)

    # check that the actions-element is there
    action_elements = main_dialog.get_by_test_id("stHeaderActionElements")
    expect(action_elements).to_have_count(1)

    # check that the tooltip icon is there and hoverable
    tooltip_element = action_elements.get_by_test_id("stTooltipIcon")
    expect(tooltip_element).to_have_count(1)
    tooltip_element.hover()
    expect(app.get_by_text("Some tooltip!")).to_be_visible()

    # check that the link-icon does not exist
    expect(tooltip_element.locator("a")).not_to_be_attached()


def test_dialog_displays_correctly(app: Page, assert_snapshot: ImageCompareFunction):
    open_dialog_without_images(app)
    dialog = app.get_by_role("dialog")
    # click on the dialog title to take away focus of all elements and make the
    # screenshot stable. Then hover over the button for visual effect.
    dialog.get_by_test_id("stMarkdownContainer").filter(
        has_text="Simple Dialog"
    ).click()
    submit_button = get_button(dialog, "Submit")
    submit_button.hover()
    assert_snapshot(dialog, name="st_dialog-default")


def test_dialog_icon_is_displayed(app: Page):
    """Test that a dialog displays the optional icon next to the title."""
    open_dialog_with_icon(app)
    dialog = app.get_by_role("dialog")
    icon = dialog.get_by_test_id("stDialogIcon")
    expect(icon).to_be_visible()
    expect(icon).to_have_text("🌟")


def test_dialog_spinner_icon_is_displayed(app: Page):
    """Test that a dialog displays the spinner icon next to the title."""
    open_dialog_with_spinner_icon(app)
    dialog = app.get_by_role("dialog")
    spinner_icon = dialog.get_by_test_id("stSpinnerIcon")
    expect(spinner_icon).to_be_visible()


def test_dialog_material_icon_is_displayed(app: Page):
    """Test that a dialog displays material icons next to the title."""
    open_dialog_with_material_icon(app)
    dialog = app.get_by_role("dialog")
    material_icon = dialog.get_by_test_id("stIconMaterial")
    expect(material_icon).to_be_visible()
    expect(material_icon).to_have_text("info")


def test_dialog_icon_displays_correctly(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that a dialog with a icon displays correctly."""
    open_dialog_with_icon(app)
    dialog = app.get_by_role("dialog")
    dialog.get_by_test_id("stMarkdownContainer").filter(
        has_text="Dialog with Icon"
    ).click()
    assert_snapshot(dialog, name="st_dialog-with_icon")


def test_dialog_material_icon_displays_correctly(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that a dialog with a material icon displays correctly."""
    open_dialog_with_material_icon(app)
    dialog = app.get_by_role("dialog")
    dialog.get_by_test_id("stMarkdownContainer").filter(
        has_text="Dialog with Material Icon"
    ).click()
    assert_snapshot(dialog, name="st_dialog-with_material_icon")


def test_large_width_dialog_displays_correctly(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that a dialog with a large width displays correctly."""
    open_large_width_dialog(app)
    dialog = app.get_by_role("dialog")
    # click on the dialog title to take away focus of all elements and make the
    # screenshot stable. Then hover over the button for visual effect.
    dialog.get_by_test_id("stMarkdownContainer").filter(
        has_text="Large-width Dialog"
    ).click()
    submit_button = get_button(dialog, "Submit")
    submit_button.hover()
    assert_snapshot(dialog, name="st_dialog-with_large_width")


def test_medium_width_dialog_displays_correctly(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that a dialog with a medium width displays correctly."""
    open_medium_width_dialog(app)
    dialog = app.get_by_role("dialog")
    # click on the dialog title to take away focus of all elements and make the
    # screenshot stable. Then hover over the button for visual effect.
    dialog.get_by_test_id("stMarkdownContainer").filter(
        has_text="Medium-width Dialog"
    ).click()

    submit_button = get_button(dialog, "Submit")
    submit_button.hover()
    assert_snapshot(dialog, name="st_dialog-with_medium_width")


@pytest.mark.only_browser("chromium")
def test_medium_width_dialog_keeps_narrow_viewport_gutter(app: Page):
    """Test that a medium dialog preserves the viewport gutter on narrow screens."""
    app.set_viewport_size({"width": 600, "height": 600})
    open_medium_width_dialog(app)
    dialog = app.get_by_role("dialog")
    expect(dialog).to_be_visible()

    dialog_box = dialog.bounding_box()
    assert dialog_box is not None
    assert dialog_box["x"] == pytest.approx(16, abs=1)
    assert dialog_box["y"] == pytest.approx(48, abs=1)
    assert dialog_box["width"] == pytest.approx(568, abs=1)

    # On a viewport narrower than the dialog's minimum width (20rem) plus both
    # gutters, the panel must shrink to keep the gutter instead of overflowing.
    app.set_viewport_size({"width": 320, "height": 600})
    narrow_box = dialog.bounding_box()
    assert narrow_box is not None
    assert narrow_box["x"] == pytest.approx(16, abs=1)
    assert narrow_box["width"] == pytest.approx(288, abs=1)
    # The right edge must stay within the viewport (left gutter + width + right
    # gutter should not exceed the viewport width).
    assert narrow_box["x"] + narrow_box["width"] == pytest.approx(304, abs=1)


@pytest.mark.only_browser("chromium")
def test_pixel_width_dialog(app: Page):
    """Test that an integer width paints in pixels.

    The panel stays inside the viewport and does not shrink below the
    side-drawer minimum.
    """

    def dialog_box() -> FloatRect:
        dialog = app.get_by_role("dialog")
        expect(dialog).to_be_visible()
        box = dialog.bounding_box()
        assert box is not None
        return box

    def close_dialog() -> None:
        app.keyboard.press("Escape")
        expect(app.get_by_role("dialog")).not_to_be_attached()

    app.set_viewport_size({"width": 1280, "height": 720})

    open_pixel_width_400_dialog(app)
    box_400 = dialog_box()
    # Must not fall back to the small preset (500px).
    assert box_400["width"] == pytest.approx(400, abs=2)
    close_dialog()

    open_pixel_width_200_dialog(app)
    box_200 = dialog_box()
    # 200px is below the centered preset floor (20rem / 320px).
    assert box_200["width"] == pytest.approx(200, abs=2)
    close_dialog()

    open_pixel_width_100_dialog(app)
    box_100 = dialog_box()
    # Below the side-drawer drag floor (12.5rem / 200px), so the panel
    # renders at that floor instead of the requested 100px.
    assert box_100["width"] == pytest.approx(200, abs=2)
    close_dialog()

    app.set_viewport_size({"width": 600, "height": 600})
    open_pixel_width_2000_dialog(app)
    box_2000 = dialog_box()
    assert box_2000["width"] == pytest.approx(568, abs=1)
    assert box_2000["x"] == pytest.approx(16, abs=1)
    close_dialog()

    app.set_viewport_size({"width": 1280, "height": 720})
    open_pixel_width_drawer_dialog(app)
    dialog = app.get_by_role("dialog")
    expect(dialog).to_be_visible()
    drawer_width = _drawer_width(dialog)
    # Must not fall back to the small preset (500px) or stretch to the viewport.
    assert drawer_width == pytest.approx(420, abs=2)

    resize_handle = app.get_by_test_id("stDialogResizeHandle")
    expect(resize_handle).to_be_attached()
    # Drag well below the 420px start. The floor is the side-drawer minimum
    # (12.5rem / 200px), not the requested width.
    _drag_handle_horizontally(app, resize_handle, -400)
    wait_until(app, lambda: abs(_drawer_width(dialog) - 200) <= 2)
    resize_handle.dblclick()
    wait_until(app, lambda: abs(_drawer_width(dialog) - 420) <= 2)


# its enough to test this on one browser as showing the error inline is more a backend
# functionality than a frontend one
@pytest.mark.only_browser("chromium")
def test_dialog_shows_error_inline(app: Page, assert_snapshot: ImageCompareFunction):
    """Additional check to the unittests we have to ensure errors thrown during the main
    script execution (not a fragment-only rerun) are rendered within the dialog.
    """
    open_dialog_with_internal_error(app)
    dialog = app.get_by_role("dialog")
    # click on the dialog title to take away focus of all elements and make the
    # screenshot stable. Then hover over the button for visual effect.
    dialog.get_by_test_id("stMarkdownContainer").filter(
        has_text="Dialog with error"
    ).click()
    expect(dialog.get_by_text("TypeError")).to_be_visible()
    assert_snapshot(dialog, name="st_dialog-with_inline_error")


def test_sidebar_dialog_displays_correctly(
    app: Page, assert_snapshot: ImageCompareFunction
):
    open_sidebar_dialog(app)
    wait_for_app_run(app, wait_delay=200)
    dialog = app.get_by_role("dialog")
    submit_button = get_button(dialog, "Submit")
    submit_button.hover()
    assert_snapshot(dialog, name="st_dialog-in_sidebar")


def test_nested_dialogs(app: Page):
    """Test that st.dialog may not be nested inside other dialogs."""
    open_nested_dialogs(app)
    expect_exception(
        app,
        "StreamlitInvalidLayoutContextError: Dialogs may not be nested inside other dialogs.",
    )


# on webkit this test was flaky and manually reproducing the flaky error did not work,
# so we skip it for now
@pytest.mark.skip_browser("webkit")
def test_dialogs_have_different_fragment_ids(app: Page):
    """Test that st.dialog may not be nested inside other dialogs."""
    open_submit_button_dialog(app)
    large_width_dialog_fragment_id = get_markdown(app, "Fragment Id:").text_content()
    dialog = app.get_by_role("dialog")
    submit_button = get_button(dialog, "Submit")
    submit_button.click()
    wait_for_app_run(app)

    open_nested_dialogs(app)
    nested_dialog_fragment_id = get_markdown(app, "Fragment Id:").text_content()
    expect_exception(
        app,
        "StreamlitInvalidLayoutContextError: Dialogs may not be nested inside other dialogs.",
    )

    click_to_dismiss(app)
    # wait after dismiss so that we can open the next dialog
    app.wait_for_timeout(1000)
    expect(app.get_by_test_id(modal_test_id)).not_to_be_attached()
    open_submit_button_dialog(app)
    wait_for_app_run(app)
    dialog = app.get_by_role("dialog")

    submit_button = get_button(dialog, "Submit")
    submit_button.click()
    wait_for_app_run(app)

    expect_no_exception(app)

    assert large_width_dialog_fragment_id != nested_dialog_fragment_id


def test_dialog_copy_buttons_work(app: Page):
    """Test that the copy buttons in the dialog work as expected.

    We paste the copied content into an input field to verify that the copy
    button works.
    """

    open_dialog_with_copy_buttons(app)

    # The JSON viewer has a copy button for each value. When clicked,
    # it copies that value to the clipboard via our custom enableClipboard handler.
    json_element = app.get_by_test_id("stJson")
    expect(json_element).to_be_visible()

    # The copy button is hidden until hover on the variable row.
    # Hover on the variable row to reveal the copy button.
    variable_row = json_element.locator(".variable-row").first
    variable_row.hover()

    # Click the copy button (now visible after hover)
    copy_container = json_element.locator(".copy-to-clipboard-container").first
    copy_container.click()

    # paste the copied content into the input field
    app.get_by_test_id("stTextInput").locator("input").click()
    app.keyboard.press(f"{COMMAND_KEY}+V")
    app.keyboard.press("Enter")

    # we should see the pasted content written to the dialog
    # The first copy button copies the value at index 0, which is "1"
    expect_markdown(app, "1")


def test_dialog_with_chart(app: Page):
    open_dialog_with_chart(app)
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(1)
    expect(main_dialog).to_be_visible()

    # Check for the chart & tooltip
    chart = get_vega_graphics_document(main_dialog.get_by_test_id("stVegaLiteChart"))
    expect(chart).to_be_visible()
    # Wait for the app to fully render (helps webkit where bounding_box can be None initially)
    wait_for_app_run(app)
    # Use chart bounds to hover deterministically (helps Firefox).
    chart_box = chart.bounding_box()
    assert chart_box is not None
    target: Position = {"x": chart_box["width"] * 0.5, "y": chart_box["height"] * 0.5}
    app.mouse.move(chart_box["x"] + target["x"], chart_box["y"] + target["y"])
    chart.hover(position=target)
    tooltip = app.locator("#vg-tooltip-element")
    expect(tooltip).to_be_visible()


def test_dialog_with_layered_chart_shows_tooltips(app: Page):
    """Check that layered Vega-Lite charts positioned in dialogs respond to hover events
    on the lower layers and show the tooltip.
    """
    open_dialog_with_layered_chart(app)
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(1)
    expect(main_dialog).to_be_visible()

    chart = get_vega_graphics_document(main_dialog.get_by_test_id("stVegaLiteChart"))
    expect(chart).to_be_visible()
    wait_for_app_run(app)
    chart.scroll_into_view_if_needed()
    chart_box = chart.bounding_box()
    assert chart_box is not None
    # Hover in the lower-right of the chart where the area polygon is
    target: Position = {"x": chart_box["width"] * 0.75, "y": chart_box["height"] * 0.75}
    app.mouse.move(chart_box["x"] + target["x"], chart_box["y"] + target["y"])
    chart.hover(position=target)
    tooltip = app.locator("#vg-tooltip-element")
    expect(tooltip).to_be_visible()


def test_dialog_with_dataframe_shows_toolbar(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Check that the dataframe toolbar is fully visible when hovering over
    the dataframe.
    """
    click_button(app, "Open Dialog with dataframe")
    dialog = app.get_by_role("dialog")
    expect(dialog).to_be_visible()
    df_element = dialog.get_by_test_id("stDataFrame")
    expect(df_element).to_be_visible()
    df_element.hover(force=True)
    df_toolbar = df_element.get_by_test_id("stElementToolbar")
    expect(df_toolbar).to_have_css("opacity", "1")
    expect(df_toolbar).to_be_visible()
    assert_snapshot(df_toolbar, name="st_dialog-shows_full_dataframe_toolbar")


def test_dialog_with_dataframe_shows_column_menu_correctly(app: Page):
    """Check that the dataframe column menu is fully visible and positioned correctly."""
    click_button(app, "Open Dialog with dataframe")
    dialog = app.get_by_role("dialog")
    expect(dialog).to_be_visible()
    df_element = dialog.get_by_test_id("stDataFrame")
    expect(df_element).to_be_visible()

    open_column_menu(df_element, 2, "small")

    column_menu = app.get_by_test_id("stDataFrameColumnMenu")
    expect(column_menu).to_be_visible()
    expect(column_menu).to_be_in_viewport()
    assert is_child_bounding_box_inside_parent(column_menu, df_element)
    column_menu.get_by_text("Sort ascending").click()
    expect(column_menu).not_to_be_visible()
    expect(dialog).to_be_visible()


# The first click's st.rerun() completes a full run that no longer renders the
# dialog, and the later clicks reach the server before the browser closes it.
# The server refuses them as not rendered, which is the sync race the
# rendered-widget gate accepts.
@pytest.mark.allow_refused_widget_values(
    reason="clicks a button in a dialog again after its rerun closed the dialog"
)
def test_dialog_with_rerun_closes_even_if_button_is_clicked_multiple_times(app: Page):
    """Check that the dialog closes even if the button that calls st.rerun is clicked
    multiple times in fast succession. We want to test this since the button click and
    the st.rerun trigger fragment reruns and full app reruns, respectively. We want
    to ensure that the dialog closes in both cases and fragment-rerun messages do not
    interfere with the full app rerun (finished messages). If they would, we have
    observed the dialog to stay open and never closer again. So this test is more about
    sanity-checking the interplay of fragment runs and full app reruns rather than
    testing something dialog-specific, but with the dialog we have a visual way of
    seeing the issue.

    Important: The behavior is not deterministic as it relies on a race condition.
    This means that the test can succeed even though the underlying issue exists.
    However, the test will not always succeed if the issue exists. So if the test
    sometimes fails, it might point to an underlying issue.
    Performing this test manually triggers the issue much more often.
    """
    import time

    for _ in range(10):
        open_dialog_with_rerun(app)
        dialog = app.get_by_role("dialog")
        expect(dialog).to_be_visible()
        button = (
            app.get_by_test_id("stButton")
            .filter(has_text="Close Dialog")
            .locator("button")
        )
        counter = 0
        # simulate clicking the button multiple times in fast succession
        for _ in range(5):
            counter += 1
            # Nothing has closed the dialog before the first click, so a slow first
            # click means that the dialog is still opening. Under load, WebKit can
            # need more than a second until the button is stable.
            click_timeout = 10000 if counter == 1 else 1000
            try:
                button.click(timeout=click_timeout, no_wait_after=True)
            except PlaywrightTimeoutError:
                # the dialog closed and the button does not exist anymore, so
                # do not try to click it again
                break

            # sleep to mimic human behavior. If the sleep time is too small or too high,
            # I was not able to trigger the behavior; which makes sense given that the
            # original issue that prompted this test to be written was rooted in timing
            # the outgoing message queue flushing / replace behavior in
            # forward_msg_queue.py.
            time.sleep(0.2)

        # ensure that the button was clicked at least twice, otherwise the whole test
        # does not make sense
        assert counter >= 2
        expect(dialog).not_to_be_attached()


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    open_dialog_with_images(app)
    check_top_level_class(app, "stDialog")


def test_dialog_with_long_title_displays_correctly(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that a dialog with a very long title displays correctly without overlapping the close button."""
    open_dialog_with_long_title(app)
    dialog = app.get_by_role("dialog")
    # Take a snapshot to verify the long title doesn't overlap with the close button
    assert_snapshot(dialog, name="st_dialog-with_long_title")


def test_non_dismissible_dialog_displays_cannot_be_dismissed(app: Page):
    """Test that non-dismissible dialogs do not show the close (X) button
    and cannot be dismissed by pressing ESC or by clicking outside the dialog.
    """
    open_non_dismissible_dialog(app)
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_be_visible()
    expect(main_dialog).to_have_count(1)

    # Wait for dialog content so the non-dismissible keyboard handler is armed
    # before we exercise Escape / R (important on WebKit).
    expect(
        main_dialog.get_by_text("This dialog cannot be dismissed", exact=False)
    ).to_be_visible()
    # Opening the dialog is one script rerun (count 2). Any later R-hotkey
    # leak would bump this and unmount the dialog — assert it stays put.
    expect(app.get_by_text("Rerun count: 2", exact=True)).to_be_visible()

    # Verify the close button (X) is not present
    expect(app.get_by_label("Close")).not_to_be_attached()

    # Try to dismiss with ESC key
    app.keyboard.press("Escape")

    # Dialog should still be visible
    expect(main_dialog).to_be_visible()
    expect(main_dialog).to_have_count(1)
    expect(app.get_by_text("Rerun count: 2", exact=True)).to_be_visible()

    # Click on body element outside dialog
    app.locator("body").click(position={"x": 50, "y": 50}, force=True)

    # Dialog should still be visible, and the outside click must not rerun.
    expect(main_dialog).to_be_visible()
    expect(main_dialog).to_have_count(1)
    expect(app.get_by_text("Rerun count: 2", exact=True)).to_be_visible()

    # Press R hotkey — must not rerun/dismiss a non-dismissible dialog
    # (even when focus is outside the dialog after the backdrop click above).
    app.keyboard.press("R")

    # Dialog should still be visible, and R must not have triggered a rerun.
    expect(app.get_by_text("Rerun count: 2", exact=True)).to_be_visible()
    expect(app.get_by_test_id(modal_test_id)).to_have_count(1)
    expect(app.get_by_test_id(modal_test_id)).to_be_visible()


def test_non_dismissible_dialog_can_be_closed_programmatically(app: Page):
    """Test that non-dismissible dialogs can still be closed by action buttons calling st.rerun()."""
    open_non_dismissible_dialog(app)
    main_dialog = app.get_by_test_id(modal_test_id)
    expect(main_dialog).to_have_count(1)

    # Click the "Close Dialog" button inside the dialog
    click_button(app, "Close Dialog")

    # Dialog should now be closed
    expect(main_dialog).to_have_count(0)


def test_dialog_remains_responsive_after_parent_fragment_rerun(app: Page):
    """A dialog outlives the fragment-only rerun of the fragment that opened it."""
    click_button(app, "Open parent fragment rerun dialog")

    dialog = app.get_by_role("dialog")
    expect(dialog).to_be_visible()

    increment_button = get_button(dialog, "Increment parent fragment dialog")
    increment_button.click()
    expect(
        dialog.get_by_text("Parent fragment dialog clicks: 1", exact=True)
    ).to_be_visible()

    nested_increment_button = get_button(dialog, "Increment nested dialog fragment")
    nested_increment_button.click()
    expect(dialog.get_by_text("Nested dialog clicks: 1", exact=True)).to_be_visible()

    expect(app.get_by_text("Dialog parent runs: 2", exact=True)).to_be_visible()

    get_button(dialog, "Rerun dialog parent").click()
    expect(app.get_by_text("Dialog parent runs: 3", exact=True)).to_be_visible()
    expect(dialog).to_be_visible()

    increment_button.click()
    expect(
        dialog.get_by_text("Parent fragment dialog clicks: 2", exact=True)
    ).to_be_visible()

    nested_increment_button.click()
    expect(dialog.get_by_text("Nested dialog clicks: 2", exact=True)).to_be_visible()
    expect_no_exception(app)

    get_button(dialog, "Close parent fragment dialog").click()
    wait_for_app_run(app)
    expect(dialog).not_to_be_attached()


def test_dialog_closes_before_blocking_follow_up_work(app: Page):
    """A dialog closed with st.rerun() must disappear before later blocking work.

    Reproduces issue #9405: stale dialog nodes used to stay visible until the
    next full-app run finished, so time.sleep after submit left the modal up.
    """
    open_dialog_that_blocks_after_close(app)
    dialog = app.get_by_test_id(modal_test_id)
    expect(dialog).to_be_visible()

    # Do not wait_for_app_run: that would wait out the blocking sleep and
    # hide the bug this test is meant to catch.
    get_button(dialog, "Submit then block").click()

    # Wait for the next run to start so we assert hide during the blocking
    # window, not against a timeout that can miss startup or outlast the sleep.
    expect(app.get_by_text("Blocking operation started")).to_be_visible()
    expect(dialog).not_to_be_attached()
    expect(app.get_by_text("Blocking operation done")).not_to_be_attached()

    # The hide only applies while the script is executing. After a successful
    # finish the leftover node is pruned, so the dialog must stay gone.
    expect(app.get_by_text("Blocking operation done")).to_be_visible(timeout=10000)
    expect(dialog).not_to_be_attached()


def test_dialog_on_dismiss_rerun(app: Page):
    """Test that dismissing dialog with on_dismiss='rerun' triggers rerun."""
    # Get initial rerun count for calculating expected values
    initial_count = 1

    # Open the rerun dialog
    open_on_dismiss_rerun_dialog(app)
    wait_for_app_run(app)

    # Dialog should be visible
    dialog = app.get_by_test_id(modal_test_id)
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("This dialog triggers rerun on dismiss")

    # Rerun count should have increased after opening dialog
    expected_after_open = initial_count + 1
    expect_prefixed_markdown(app, "Rerun count:", str(expected_after_open))

    # Dismiss the dialog by pressing Escape
    app.keyboard.press("Escape")
    wait_for_app_run(app)

    # Dialog should be closed
    expect(dialog).not_to_be_attached()

    # Rerun count should have increased after dismiss triggered rerun
    expected_final = expected_after_open + 1
    expect_prefixed_markdown(app, "Rerun count:", str(expected_final))


def test_dialog_on_dismiss_callback(app: Page):
    """Test that dismissing dialog with callback executes callback and triggers rerun."""
    # Open the callback dialog
    open_on_dismiss_callback_dialog(app)
    # Dialog should be visible
    dialog = app.get_by_test_id(modal_test_id)
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("This dialog executes callback on dismiss")

    # Callback should not be executed yet
    expect(
        app.get_by_text(re.compile(r"Callback executions: \d+"))
    ).not_to_be_attached()

    # Dismiss the dialog by pressing Escape
    app.keyboard.press("Escape")
    wait_for_app_run(app)

    # Dialog should be closed
    expect(dialog).not_to_be_attached()

    # Callback should have been executed
    expect_prefixed_markdown(app, "Callback executions:", "1")

    # Test dismissing by clicking the close button
    open_on_dismiss_callback_dialog(app)
    dialog = app.get_by_test_id(modal_test_id)
    expect(dialog).to_be_visible()
    # Dismiss the dialog by pressing Escape
    app.get_by_label("Close").click()
    wait_for_app_run(app)
    # Dialog should be closed
    expect(dialog).not_to_be_attached()
    # Callback should have been executed
    expect_prefixed_markdown(app, "Callback executions:", "2")

    # Test dismissing by clicking outside the dialog
    open_on_dismiss_callback_dialog(app)
    dialog = app.get_by_test_id(modal_test_id)
    expect(dialog).to_be_visible()
    # Dismiss the dialog by clicking outside
    app.locator("body").click(position={"x": 50, "y": 50}, force=True)
    expect(dialog).not_to_be_attached()
    # Callback should have been executed
    expect_prefixed_markdown(app, "Callback executions:", "3")


def test_switching_dialogs_does_not_show_stale_content(app: Page):
    """Test that switching between different dialogs does not show stale content from previous dialog.

    Reproduces issue #10907: When opening dialog 1, closing it, then opening dialog 2,
    the second dialog should NOT show any content from the first dialog while loading.
    """
    # Open the fast dialog first
    click_button(app, "Open Fast Dialog")
    dialog = app.get_by_test_id(modal_test_id)
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("Fast dialog content")
    # Verify the text input from fast dialog is present
    expect(dialog.get_by_test_id("stTextInput")).to_be_visible()

    # Dismiss the fast dialog
    app.keyboard.press("Escape")
    expect(dialog).not_to_be_attached()

    # Now open the slow dialog, without waiting for the app to run to complete:
    get_button(app, "Open Slow Dialog").click()
    dialog = app.get_by_test_id(modal_test_id)
    expect(dialog).to_be_visible()

    # The dialog should NOT contain any elements from the fast dialog
    # Specifically: no "Fast dialog content" text, no text input
    expect(dialog.get_by_text("Fast dialog content")).not_to_be_attached()
    expect(dialog.get_by_test_id("stTextInput")).not_to_be_attached()

    # Wait for the slow dialog to load its content
    expect(dialog.get_by_text("Slow dialog content")).to_be_visible()

    # Verify the slow dialog has its correct content and nothing from fast dialog
    expect(dialog).to_contain_text("Slow dialog content")
    expect(dialog.get_by_text("Fast dialog content")).not_to_be_attached()
    expect(dialog.get_by_test_id("stTextInput")).not_to_be_attached()


def test_side_drawers_display_correctly(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that left- and right-positioned dialogs display as side drawers."""
    open_left_drawer_dialog(app)
    left_dialog = app.get_by_role("dialog")
    left_dialog.get_by_text("Left drawer", exact=True).click()
    get_button(left_dialog, "Submit").hover()
    assert_snapshot(left_dialog, name="st_dialog-position_left")

    app.keyboard.press("Escape")
    expect(left_dialog).not_to_be_attached()

    open_right_drawer_dialog(app)
    right_dialog = app.get_by_role("dialog")
    right_dialog.get_by_text("Right drawer", exact=True).click()
    get_button(right_dialog, "Submit").hover()
    assert_snapshot(right_dialog, name="st_dialog-position_right")


@pytest.mark.only_browser("chromium")
def test_side_drawers_are_flush_full_height(app: Page):
    """Test that left/right drawers are flush to the viewport edge and full height."""
    viewport = app.viewport_size
    assert viewport is not None

    open_left_drawer_dialog(app)
    left_dialog = app.get_by_role("dialog")
    expect(left_dialog).to_be_visible()
    left_box = left_dialog.bounding_box()
    assert left_box is not None
    assert left_box["x"] == pytest.approx(0, abs=1)
    assert left_box["y"] == pytest.approx(0, abs=1)
    assert left_box["height"] == pytest.approx(viewport["height"], abs=1)
    # Default small width is 31.25rem (500px at 16px root), not full viewport.
    assert left_box["width"] == pytest.approx(500, abs=2)

    app.keyboard.press("Escape")
    expect(left_dialog).not_to_be_attached()

    open_right_drawer_dialog(app)
    right_dialog = app.get_by_role("dialog")
    expect(right_dialog).to_be_visible()
    right_box = right_dialog.bounding_box()
    assert right_box is not None
    assert right_box["y"] == pytest.approx(0, abs=1)
    assert right_box["height"] == pytest.approx(viewport["height"], abs=1)
    assert right_box["x"] + right_box["width"] == pytest.approx(
        viewport["width"], abs=1
    )
    assert right_box["width"] == pytest.approx(500, abs=2)


def test_left_drawer_dismisses_like_center_dialog(app: Page):
    """Test that side drawers use the same dismiss contract as centered dialogs."""
    open_left_drawer_dialog(app)
    dialog = app.get_by_role("dialog")
    expect(dialog).to_be_visible()

    app.keyboard.press("Escape")
    expect(dialog).not_to_be_attached()
    expect(app.get_by_test_id(modal_test_id)).to_have_count(0)

    open_left_drawer_dialog(app)
    dialog = app.get_by_role("dialog")
    expect(dialog).to_be_visible()
    overlay = app.get_by_test_id(modal_test_id)
    overlay_box = overlay.bounding_box()
    assert overlay_box is not None
    # Click the uncovered main-app side of the left drawer (right of the panel).
    app.mouse.click(
        overlay_box["x"] + overlay_box["width"] - 20,
        overlay_box["y"] + overlay_box["height"] / 2,
    )
    expect(dialog).not_to_be_attached()
    expect(app.get_by_test_id(modal_test_id)).to_have_count(0)


def test_tall_left_drawer_scrolls_inside(app: Page):
    """Test that tall side-drawer content scrolls inside the panel, not the overlay."""
    open_tall_left_drawer_dialog(app)
    dialog = app.get_by_role("dialog")
    expect(dialog).to_be_visible()

    submit_button = get_button(dialog, "Submit")
    expect(submit_button).not_to_be_in_viewport()

    dialog_box_before = dialog.bounding_box()
    assert dialog_box_before is not None
    assert dialog_box_before["y"] == pytest.approx(0, abs=1)

    submit_button.scroll_into_view_if_needed()
    expect(submit_button).to_be_in_viewport()

    dialog_box_after = dialog.bounding_box()
    assert dialog_box_after is not None
    assert dialog_box_after["y"] == pytest.approx(0, abs=1)


def _drawer_width(dialog: Locator) -> float:
    """Width is applied on the panel, the parent of role=dialog."""
    return float(
        dialog.evaluate("el => el.parentElement.getBoundingClientRect().width")
    )


def _assert_resize_handle_flush_with_inner_edge(
    dialog: Locator, handle: Locator, inner_edge: str
) -> None:
    """The handle must sit on the panel's inner edge, not inset from it."""
    panel = dialog.evaluate(
        """el => {
            const r = el.parentElement.getBoundingClientRect()
            return { x: r.x, width: r.width }
        }"""
    )
    handle_box = handle.bounding_box()
    assert handle_box is not None
    if inner_edge == "right":
        assert handle_box["x"] + handle_box["width"] == pytest.approx(
            panel["x"] + panel["width"], abs=1
        )
    else:
        assert handle_box["x"] == pytest.approx(panel["x"], abs=1)


def _max_drawer_width_px(app: Page) -> float:
    """Painted max: min(JS innerWidth clamp, CSS overlay 100% - twoXL)."""
    return float(
        app.evaluate(
            """() => {
                const rootFontSize = parseFloat(
                    getComputedStyle(document.documentElement).fontSize
                )
                const gutter = 1.5 * rootFontSize
                const overlay = document.querySelector('[data-testid="stDialog"]')
                const overlayWidth = overlay
                    ? overlay.getBoundingClientRect().width
                    : window.innerWidth
                return Math.min(window.innerWidth, overlayWidth) - gutter
            }"""
        )
    )


def _drag_handle_horizontally(app: Page, handle: Locator, delta_x: float) -> None:
    handle.hover()
    box = handle.bounding_box()
    assert box is not None
    start_x = box["x"] + box["width"] / 2
    start_y = box["y"] + box["height"] / 2
    app.mouse.move(start_x, start_y)
    app.mouse.down()
    app.mouse.move(start_x + delta_x, start_y, steps=20)
    app.mouse.up()


def test_side_drawers_are_resizable(app: Page, browser_name: str):
    """Test that left/right drawers can be resized from the inner edge."""
    open_left_drawer_dialog(app)
    dialog = app.get_by_role("dialog")
    expect(dialog).to_be_visible()

    initial_width = _drawer_width(dialog)
    resize_handle = app.get_by_test_id("stDialogResizeHandle")
    expect(resize_handle).to_be_attached()
    _assert_resize_handle_flush_with_inner_edge(dialog, resize_handle, "right")

    drag_distance = 40
    _drag_handle_horizontally(app, resize_handle, drag_distance)

    wait_until(app, lambda: _drawer_width(dialog) > initial_width)
    expect_prefixed_markdown(app, "Rerun count:", "2")

    # Firefox cannot complete a viewport-wide drag of the 8px handle, so the
    # gutter cap is asserted on Chromium/WebKit. Grow, restore, and dismiss
    # still run on all browsers.
    if browser_name != "firefox":
        max_width = _max_drawer_width_px(app)
        _drag_handle_horizontally(app, resize_handle, max_width)
        wait_until(
            app,
            lambda: abs(_drawer_width(dialog) - max_width) <= 8,
            timeout=10000,
        )
        expect_prefixed_markdown(app, "Rerun count:", "2")

    resize_handle.dblclick()
    wait_until(app, lambda: abs(_drawer_width(dialog) - initial_width) <= 2)

    # Clicking the handle should not dismiss the drawer.
    resize_handle.click()
    expect(dialog).to_be_visible()

    app.keyboard.press("Escape")
    expect(dialog).not_to_be_attached()

    open_right_drawer_dialog(app)
    right_dialog = app.get_by_role("dialog")
    expect(right_dialog).to_be_visible()
    right_initial = _drawer_width(right_dialog)
    right_handle = app.get_by_test_id("stDialogResizeHandle")
    _assert_resize_handle_flush_with_inner_edge(right_dialog, right_handle, "left")
    _drag_handle_horizontally(app, right_handle, -drag_distance)

    wait_until(app, lambda: _drawer_width(right_dialog) > right_initial)


def test_dialog_opened_from_main_reopens_from_fragment(app: Page):
    """A dialog dismissed after a main-script open reopens from a fragment."""
    click_button(app, "Open shared dialog from main")
    dialog = app.get_by_role("dialog")
    expect(dialog.get_by_text("Shared dialog content")).to_be_visible()

    app.keyboard.press("Escape")
    expect(dialog).not_to_be_attached()

    click_button(app, "Open shared dialog from fragment")
    expect(dialog.get_by_text("Shared dialog content")).to_be_visible()
    expect(dialog).to_have_count(1)


def test_dialog_opened_from_callback(app: Page):
    """A widget callback opens a dialog, and a fragment trigger skips the full rerun."""
    app_runs = app.get_by_text(re.compile(r"^Callback dialog app runs: \d+$"))
    expect(app_runs).to_have_text("Callback dialog app runs: 1")

    click_button(app, "Open dialog from callback")
    dialog = app.get_by_role("dialog")
    expect(dialog.get_by_text("Opened from main", exact=True)).to_be_visible()
    # The callback runs before the script body increments the app run count.
    expect(dialog.get_by_text("App runs seen by dialog: 1", exact=True)).to_be_visible()
    expect(app_runs).to_have_text("Callback dialog app runs: 2")

    # Widgets in the dialog rerun only the dialog.
    get_button(dialog, "Rerun callback dialog").click()
    expect(dialog.get_by_text("Callback dialog runs: 2", exact=True)).to_be_visible()
    wait_for_app_run(app)
    expect(app_runs).to_have_text("Callback dialog app runs: 2")

    get_button(dialog, "Close callback dialog").click()
    expect(dialog).not_to_be_attached()
    expect(app_runs).to_have_text("Callback dialog app runs: 3")

    # The trigger in a fragment opens the dialog without a full-app rerun.
    click_button(app, "Open dialog from fragment callback")
    expect(dialog.get_by_text("Opened from fragment", exact=True)).to_be_visible()
    expect(app_runs).to_have_text("Callback dialog app runs: 3")

    # A dialog opened from the fragment also reruns on its own.
    get_button(dialog, "Rerun callback dialog").click()
    expect(dialog.get_by_text("Callback dialog runs: 5", exact=True)).to_be_visible()
    wait_for_app_run(app)
    expect(app_runs).to_have_text("Callback dialog app runs: 3")

    app.keyboard.press("Escape")
    expect(dialog).not_to_be_attached()

    # Reopening with other arguments shows the new content, not the old dialog.
    click_button(app, "Open dialog from callback")
    expect(dialog.get_by_text("Opened from main", exact=True)).to_be_visible()
    expect(dialog.get_by_text("Opened from fragment", exact=True)).not_to_be_attached()
    expect(dialog).to_have_count(1)
