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

import math
from collections.abc import Callable
from typing import cast

import pytest
from playwright.sync_api import Locator, Page, expect

from e2e_playwright.conftest import ImageCompareFunction, build_app_url, wait_until
from e2e_playwright.shared.app_utils import (
    check_top_level_class,
    get_selectbox,
    goto_app,
)
from e2e_playwright.shared.vega_utils import get_vega_graphics_document


def create_sidebar_collapsed_checker(sidebar: Locator) -> Callable[[], bool]:
    """Helper to create a function that checks if sidebar is collapsed."""

    def check_sidebar_collapsed() -> bool:
        return sidebar.get_attribute("data-collapsed") == "true"

    return check_sidebar_collapsed


def create_sidebar_expanded_checker(sidebar: Locator) -> Callable[[], bool]:
    """Helper to create a function that checks if sidebar is expanded."""

    def check_sidebar_expanded() -> bool:
        return sidebar.get_attribute("data-collapsed") == "false"

    return check_sidebar_expanded


def create_sidebar_exists_checker(sidebar: Locator) -> Callable[[], bool]:
    """Helper to create a function that checks if sidebar element exists."""

    def check_sidebar_exists() -> bool:
        return sidebar.count() > 0

    return check_sidebar_exists


def get_sidebar_width(sidebar: Locator) -> int:
    """Helper to get the current width of the sidebar."""
    return cast("int", sidebar.evaluate("el => el.getBoundingClientRect().width"))


def test_sidebar_displays_correctly(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    sidebar = themed_app.get_by_test_id("stSidebar")
    # Add an except before snapshot assert to ensure that there is time for painting
    # to complete.
    expect(sidebar.get_by_test_id("stVegaLiteChart")).to_be_visible()
    assert_snapshot(sidebar, name="st_sidebar-display")


def test_sidebar_date_input_popover(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Handles z-index of date input popover correctly."""
    date_inputs = themed_app.get_by_test_id("stSidebar").get_by_test_id("stDateInput")
    expect(date_inputs).to_have_count(2)
    expect(date_inputs.first).to_be_visible()
    date_inputs.first.get_by_test_id("stDateInputField").get_by_role(
        "spinbutton"
    ).first.click()
    calendar_popover = themed_app.get_by_test_id("stDateInputCalendar")
    expect(calendar_popover).to_be_visible()
    assert_snapshot(calendar_popover, name="st_sidebar-date_popover")


def test_sidebar_overwriting_elements(app: Page):
    sidebar_text = app.get_by_test_id("stSidebar").get_by_test_id("stText")
    expect(sidebar_text).to_contain_text("overwritten")


def test_sidebar_collapse_on_mobile_resize(app: Page):
    app.set_viewport_size({"width": 800, "height": 400})
    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_have_attribute("data-collapsed", "false")

    app.set_viewport_size({"width": 400, "height": 800})
    expect(sidebar).to_have_attribute("data-collapsed", "true")


def test_sidebar_no_collapse_on_text_input_mobile(app: Page):
    app.set_viewport_size({"width": 400, "height": 800})

    # Expand the sidebar on mobile
    app.get_by_test_id("stExpandSidebarButton").click()

    app.get_by_test_id("stSidebar").get_by_test_id("stTextInput").locator(
        "input"
    ).click()

    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_have_attribute("data-collapsed", "false")


def test_sidebar_chart_and_toolbar(app: Page):
    sidebar = app.get_by_test_id("stSidebar")
    # Check for the chart & tooltip
    chart = sidebar.get_by_test_id("stVegaLiteChart")
    expect(chart).to_be_visible()

    chart.scroll_into_view_if_needed()

    graphics_doc = get_vega_graphics_document(chart)
    expect(graphics_doc).to_be_visible()

    bbox = graphics_doc.bounding_box()

    assert bbox is not None

    hover_x = bbox["width"] / 2
    hover_y = bbox["height"] / 2

    graphics_doc.hover(position={"x": hover_x, "y": hover_y}, force=True)
    expect(app.locator("#vg-tooltip-element")).to_be_visible()


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    check_top_level_class(app, "stSidebar")


def test_sidebar_resize_functionality(app: Page):
    """Test that sidebar can be resized by dragging and not by clicking."""

    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_be_visible()

    initial_width = get_sidebar_width(sidebar)

    resize_handle = app.locator("div[style*='cursor: col-resize']")
    expect(resize_handle).to_be_visible()

    handle_box = resize_handle.bounding_box()

    assert handle_box is not None

    handle_x = handle_box["x"] + handle_box["width"] / 2
    handle_y = handle_box["y"] + handle_box["height"] / 2

    # Drag the handle to the right by 20 pixels
    drag_distance = 20
    app.mouse.move(handle_x, handle_y)
    app.mouse.down()
    app.mouse.move(handle_x + drag_distance, handle_y)
    app.mouse.up()

    def check_width_changed() -> bool:
        return get_sidebar_width(sidebar) > initial_width

    wait_until(app, check_width_changed)

    after_drag_width = get_sidebar_width(sidebar)

    def check_approximate_width_change() -> bool:
        current_width = get_sidebar_width(sidebar)
        width_change = current_width - initial_width
        return math.isclose(width_change, drag_distance, abs_tol=3)

    wait_until(app, check_approximate_width_change)

    # Now just click the resize handle without dragging
    resize_handle.click()

    # Track width changes after clicking to detect stabilization
    last_seen_width = after_drag_width
    stable_count = 0

    def check_width_stabilized() -> bool:
        nonlocal last_seen_width, stable_count
        current_width = get_sidebar_width(sidebar)

        if current_width == last_seen_width:
            stable_count += 1
        else:
            # Width changed, reset counter
            last_seen_width = current_width
            stable_count = 0

        # Consider width stable if it hasn't changed for 3 consecutive checks
        return stable_count >= 3

    wait_until(app, check_width_stabilized)

    # Now get the stable width after clicking
    click_width = get_sidebar_width(sidebar)

    # Finally, test double-click to reset width
    resize_handle.dblclick()

    # Wait for the reset to take effect
    def check_width_reset() -> bool:
        reset_width = get_sidebar_width(sidebar)
        return reset_width != click_width

    wait_until(app, check_width_reset)

    # Measure the width after double-clicking
    after_dblclick_width = get_sidebar_width(sidebar)

    # Verify the width changed (reset to default)
    assert after_dblclick_width != click_width, (
        f"Width didn't reset after double-clicking: {after_dblclick_width} == {click_width}"
    )


def test_sidebar_width_localstorage_persistence(app: Page):
    """Test that sidebar width is saved to localStorage and restored on page reload."""

    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_be_visible()

    default_width = get_sidebar_width(sidebar)

    resize_handle = app.locator("div[style*='cursor: col-resize']")
    expect(resize_handle).to_be_visible()

    handle_box = resize_handle.bounding_box()
    assert handle_box is not None

    handle_x = handle_box["x"] + handle_box["width"] / 2
    handle_y = handle_box["y"] + handle_box["height"] / 2

    # Drag by 50px to make a significant width change
    drag_distance = 50
    app.mouse.move(handle_x, handle_y)
    app.mouse.down()
    app.mouse.move(handle_x + drag_distance, handle_y)
    app.mouse.up()

    def check_width_changed() -> bool:
        current_width = get_sidebar_width(sidebar)
        return abs(current_width - default_width) >= (drag_distance - 5)

    wait_until(app, check_width_changed)

    new_width = get_sidebar_width(sidebar)

    saved_width = app.evaluate("() => window.localStorage.getItem('sidebarWidth')")
    assert saved_width == str(new_width), (
        f"Width not saved to localStorage: expected {new_width}, got {saved_width}"
    )

    app.reload()

    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_be_visible()

    def check_width_restored() -> bool:
        restored_width = get_sidebar_width(sidebar)
        return (
            abs(restored_width - new_width) <= 3
        )  # Allow small tolerance for rendering

    wait_until(app, check_width_restored)

    restored_width = get_sidebar_width(sidebar)
    assert abs(restored_width - new_width) <= 3, (
        f"Width not restored from localStorage: expected ~{new_width}, got {restored_width}"
    )


def test_sidebar_width_double_click_updates_localstorage(app: Page):
    """Test that double-clicking to reset width also updates localStorage."""

    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_be_visible()

    default_width = get_sidebar_width(sidebar)

    resize_handle = app.locator("div[style*='cursor: col-resize']")
    expect(resize_handle).to_be_visible()

    handle_box = resize_handle.bounding_box()
    assert handle_box is not None

    handle_x = handle_box["x"] + handle_box["width"] / 2
    handle_y = handle_box["y"] + handle_box["height"] / 2

    # Drag to make the sidebar wider
    app.mouse.move(handle_x, handle_y)
    app.mouse.down()
    app.mouse.move(handle_x + 40, handle_y)
    app.mouse.up()

    def check_width_increased() -> bool:
        current_width = get_sidebar_width(sidebar)
        return current_width > default_width + 30

    wait_until(app, check_width_increased)

    custom_width_saved = app.evaluate(
        "() => window.localStorage.getItem('sidebarWidth')"
    )
    assert custom_width_saved is not None
    assert int(custom_width_saved) > default_width

    resize_handle.dblclick()

    def check_width_reset() -> bool:
        current_width = get_sidebar_width(sidebar)
        return abs(current_width - default_width) <= 3

    wait_until(app, check_width_reset)

    reset_width_saved = app.evaluate(
        "() => window.localStorage.getItem('sidebarWidth')"
    )
    assert reset_width_saved == str(default_width), (
        f"localStorage not updated after double-click reset: expected {default_width}, got {reset_width_saved}"
    )


def test_sidebar_width_initial_load_from_localstorage(app: Page):
    """Test that sidebar respects width from localStorage on initial load."""

    custom_width = 350
    app.evaluate(f"() => window.localStorage.setItem('sidebarWidth', '{custom_width}')")

    app.reload()

    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_be_visible()

    def check_initial_width() -> bool:
        current_width = get_sidebar_width(sidebar)
        return abs(current_width - custom_width) <= 3

    wait_until(app, check_initial_width)

    actual_width = get_sidebar_width(sidebar)
    assert abs(actual_width - custom_width) <= 3, (
        f"Sidebar didn't use localStorage width on initial load: expected ~{custom_width}, got {actual_width}"
    )


def test_sidebar_toggle_state_localstorage_persistence(app: Page):
    """Test that sidebar toggle state is saved to localStorage and restored on page reload."""

    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_be_visible()

    expect(sidebar).to_have_attribute("data-collapsed", "false")

    sidebar_header = app.get_by_test_id("stSidebarHeader")
    expect(sidebar_header).to_be_visible()
    sidebar_header.hover()

    collapse_button = app.get_by_test_id("stSidebarCollapseButton").get_by_role(
        "button", name="Collapse sidebar"
    )
    expect(collapse_button).to_be_visible()
    expect(collapse_button).to_have_attribute("aria-expanded", "true")
    expect(collapse_button).to_have_attribute("aria-controls", "stSidebar")
    collapse_button.click()

    wait_until(app, create_sidebar_collapsed_checker(sidebar))

    saved_state = app.evaluate(
        "() => window.localStorage.getItem('stSidebarCollapsed-')"
    )
    assert saved_state == "true", (
        f"Collapsed state not saved to localStorage: expected 'true', got {saved_state}"
    )

    app.reload()

    sidebar = app.get_by_test_id("stSidebar")

    wait_until(app, create_sidebar_exists_checker(sidebar))

    wait_until(app, create_sidebar_collapsed_checker(sidebar))

    expand_button = app.get_by_test_id("stExpandSidebarButton")
    expect(expand_button).to_be_visible()
    expect(expand_button).to_have_attribute("aria-expanded", "false")
    expect(expand_button).to_have_attribute("aria-controls", "stSidebar")
    expand_button.click()

    wait_until(app, create_sidebar_expanded_checker(sidebar))

    expect(sidebar).to_be_visible()

    saved_state_expanded = app.evaluate(
        "() => window.localStorage.getItem('stSidebarCollapsed-')"
    )
    assert saved_state_expanded == "false", (
        f"Expanded state not saved to localStorage: expected 'false', got {saved_state_expanded}"
    )


def test_sidebar_toggle_state_initial_load_from_localstorage(app: Page):
    """Test that sidebar respects toggle state from localStorage on initial load."""

    app.evaluate("() => window.localStorage.setItem('stSidebarCollapsed-', 'true')")

    app.reload()

    sidebar = app.get_by_test_id("stSidebar")
    wait_until(app, create_sidebar_exists_checker(sidebar))

    wait_until(app, create_sidebar_collapsed_checker(sidebar))

    app.evaluate("() => window.localStorage.setItem('stSidebarCollapsed-', 'false')")
    app.reload()

    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_be_visible()

    wait_until(app, create_sidebar_expanded_checker(sidebar))


def test_sidebar_toggle_state_invalid_localstorage_fallback(app: Page):
    """Test that sidebar falls back gracefully when localStorage has invalid values."""

    app.evaluate("() => window.localStorage.setItem('stSidebarCollapsed-', 'invalid')")

    app.reload()

    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_be_visible()

    wait_until(app, create_sidebar_expanded_checker(sidebar))


def test_sidebar_toggle_state_overrides_initial_config(app: Page):
    """Test that localStorage toggle state overrides initial sidebar configuration.
    This test verifies that if a user has manually set a preference,
    it takes precedence over any st.set_page_config(initial_sidebar_state=...).
    """

    app.evaluate("() => window.localStorage.setItem('stSidebarCollapsed-', 'true')")

    app.reload()

    sidebar = app.get_by_test_id("stSidebar")
    wait_until(app, create_sidebar_exists_checker(sidebar))

    wait_until(app, create_sidebar_collapsed_checker(sidebar))

    app.evaluate("() => window.localStorage.removeItem('stSidebarCollapsed-')")
    app.reload()

    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_be_visible()

    wait_until(app, create_sidebar_expanded_checker(sidebar))


def test_sidebar_collapses_on_click_outside_on_mobile(app: Page):
    """Test that clicking outside the sidebar (but inside the main app) collapses it on mobile."""
    app.set_viewport_size({"width": 400, "height": 800})

    # Expand the sidebar on mobile
    expand_button = app.get_by_test_id("stExpandSidebarButton")
    expect(expand_button).to_be_visible()
    expand_button.click()

    sidebar = app.get_by_test_id("stSidebar")
    wait_until(app, create_sidebar_expanded_checker(sidebar))

    # Click on the main app area (outside sidebar) using explicit coordinates
    # on the right edge of the viewport to ensure we're outside the sidebar
    # (sidebar is ~264px wide, so clicking at x=380 is safely outside)
    main_app = app.get_by_test_id("stAppViewContainer")
    main_app.click(position={"x": 380, "y": 400})

    # Sidebar should collapse
    wait_until(app, create_sidebar_collapsed_checker(sidebar))


def test_sidebar_stays_open_on_custom_component_popover_click_mobile(app: Page):
    """Test that clicking on a custom component popover doesn't collapse the sidebar on mobile.

    This tests the fix for GitHub issue #13647 where clicking on portaled elements
    (like popovers from custom components) would incorrectly collapse the sidebar on mobile.
    """
    app.set_viewport_size({"width": 400, "height": 800})

    # Expand the sidebar on mobile
    expand_button = app.get_by_test_id("stExpandSidebarButton")
    expect(expand_button).to_be_visible()
    expand_button.click()

    sidebar = app.get_by_test_id("stSidebar")
    wait_until(app, create_sidebar_expanded_checker(sidebar))

    # Find and click the custom component's popover trigger button
    # This opens a popover that renders with position:fixed (portal-like behavior)
    popover_trigger = sidebar.locator("#popover-trigger")
    expect(popover_trigger).to_be_visible()
    popover_trigger.click()

    # Wait for the popover content to appear
    popover_content = app.locator("#popover-content")
    expect(popover_content).to_be_visible()

    # Click on an option in the popover (this is outside the sidebar's DOM tree)
    option_button = popover_content.locator("[data-option='option1']")
    expect(option_button).to_be_visible()
    option_button.click()

    # Sidebar should remain expanded (not collapse due to click on portal-like element)
    expect(sidebar).to_have_attribute("data-collapsed", "false")


def test_sidebar_can_be_collapsed_and_expanded_with_keyboard(app: Page):
    """Test that the keyboard reaches the collapse button and that a collapsed
    sidebar stays out of the Tab order, including after a main-area popup closes.
    """
    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_have_attribute("data-collapsed", "false")
    sidebar_content = app.get_by_test_id("stSidebarContent")
    expect(sidebar_content).not_to_have_attribute("inert", "")

    # The collapse button stays transparent until the pointer hovers the sidebar
    # or the button gets focus.
    collapse_container = app.get_by_test_id("stSidebarCollapseButton")
    collapse_button = collapse_container.get_by_role("button", name="Collapse sidebar")
    expect(collapse_container).to_have_css("opacity", "0")

    # Tab past the skip link to the collapse button, which focus reveals. Firefox
    # also stops on the sidebar's scrollable area first, so don't assume a count.
    for _ in range(4):
        app.keyboard.press("Tab")
        if collapse_button.evaluate("el => el === document.activeElement"):
            break
    expect(collapse_button).to_be_focused()
    expect(collapse_container).to_have_css("opacity", "1")

    app.keyboard.press("Enter")
    wait_until(app, create_sidebar_collapsed_checker(sidebar))
    expect(sidebar_content).to_have_attribute("inert", "")
    # The empty off-screen section isn't exposed as a Sidebar landmark.
    expect(app.get_by_role("region", name="Sidebar")).to_have_count(0)

    # Focus moves to the expand button instead of falling back to the page body.
    expand_button = app.get_by_test_id("stExpandSidebarButton")
    expect(expand_button).to_be_focused()

    # The widgets of the off-screen sidebar are skipped going forward ...
    for _ in range(3):
        app.keyboard.press("Tab")
        expect(sidebar.locator(":focus")).to_have_count(0)

    # ... and still after a main-area selectbox opens and closes. Its dropdown
    # makes React Aria hide the rest of the page and restore it on close.
    get_selectbox(app, "Main select").get_by_role("combobox").click()
    dropdown = app.get_by_test_id("stSelectboxVirtualDropdown")
    expect(dropdown).to_be_visible()
    app.keyboard.press("Escape")
    expect(dropdown).not_to_be_visible()
    expect(sidebar_content).to_have_attribute("inert", "")

    # ... and backward (the sidebar precedes the header in DOM order).
    expand_button.focus()
    app.keyboard.press("Shift+Tab")
    expect(app.get_by_test_id("stSkipToContent")).to_be_focused()

    expand_button.focus()
    app.keyboard.press("Enter")
    wait_until(app, create_sidebar_expanded_checker(sidebar))
    expect(sidebar_content).not_to_have_attribute("inert", "")
    expect(app.get_by_role("region", name="Sidebar")).to_have_count(1)

    # Opening the sidebar moves focus to the collapse button, which stays on
    # screen while focused. It hides again once focus moves on.
    expect(collapse_button).to_be_focused()
    expect(collapse_container).to_have_css("opacity", "1")
    app.keyboard.press("Tab")
    expect(collapse_container).to_have_css("opacity", "0")
    # The desktop sidebar sits beside the page, which stays reachable.
    expect(app.get_by_test_id("stMain")).not_to_have_attribute("inert", "")

    # Collapse with the mouse, then expand with the keyboard. The hover reveal
    # doesn't outlast the pointer leaving, even though Firefox sends no mouseout
    # once the sidebar is inert.
    app.get_by_test_id("stSidebarHeader").hover()
    expect(collapse_container).to_have_css("opacity", "1")
    collapse_button.click()
    wait_until(app, create_sidebar_collapsed_checker(sidebar))
    app.mouse.move(800, 400)
    expand_button.focus()
    app.keyboard.press("Enter")
    wait_until(app, create_sidebar_expanded_checker(sidebar))
    app.keyboard.press("Tab")
    expect(collapse_container).to_have_css("opacity", "0")


def test_sidebar_collapse_button_stays_hidden_after_opening_with_mouse(app: Page):
    """Test that opening the sidebar with the mouse focuses Collapse without
    revealing it once the pointer leaves. That focus doesn't match
    `:focus-visible`, unlike keyboard focus.
    """
    sidebar = app.get_by_test_id("stSidebar")
    expand_button = app.get_by_test_id("stExpandSidebarButton")
    collapse_container = app.get_by_test_id("stSidebarCollapseButton")
    collapse_button = collapse_container.get_by_role("button", name="Collapse sidebar")

    collapse_button.click()
    wait_until(app, create_sidebar_collapsed_checker(sidebar))
    expect(expand_button).to_be_focused()
    expand_button.click()
    wait_until(app, create_sidebar_expanded_checker(sidebar))
    app.mouse.move(800, 400)

    expect(collapse_button).to_be_focused()
    expect(collapse_container).to_have_css("opacity", "0")


def test_sidebar_collapse_button_always_visible_and_inert_when_collapsed_on_overlay(
    app: Page,
):
    """Test that the collapse button doesn't depend on hover where the sidebar is
    an overlay, and that the collapsed overlay is out of the Tab order.
    """
    sidebar = app.get_by_test_id("stSidebar")

    # The sidebar collapses when the window narrows to a phone width.
    app.set_viewport_size({"width": 400, "height": 800})
    wait_until(app, create_sidebar_collapsed_checker(sidebar))
    expect(app.get_by_test_id("stSidebarContent")).to_have_attribute("inert", "")

    # Tab: skip link, then the expand button. No sidebar widget gets focus.
    app.keyboard.press("Tab")
    app.keyboard.press("Tab")
    expect(app.get_by_test_id("stExpandSidebarButton")).to_be_focused()
    expect(sidebar.locator(":focus")).to_have_count(0)

    # The sidebar overlays the page at tablet widths. Keep the pointer outside
    # it and expand with the keyboard, so only the viewport rule can reveal
    # the collapse button.
    app.set_viewport_size({"width": 700, "height": 800})
    app.get_by_test_id("stExpandSidebarButton").focus()
    app.keyboard.press("Enter")
    wait_until(app, create_sidebar_expanded_checker(sidebar))
    app.mouse.move(695, 795)
    collapse_container = app.get_by_test_id("stSidebarCollapseButton")
    # Opening the sidebar focuses the button, which would also reveal it. Tab away
    # so only the viewport rule applies.
    app.keyboard.press("Tab")
    expect(collapse_container.get_by_role("button")).not_to_be_focused()
    expect(collapse_container).to_have_css("opacity", "1")


def test_overlay_sidebar_takes_focus_and_closes_on_escape(app: Page):
    """Test that an open overlay sidebar behaves like a modal drawer: focus moves
    into it, the page behind it is unreachable, and Escape closes it.
    """
    sidebar = app.get_by_test_id("stSidebar")
    main = app.get_by_test_id("stMain")
    header = app.get_by_test_id("stHeader")
    skip_link = app.get_by_test_id("stSkipToContent")
    expand_button = app.get_by_test_id("stExpandSidebarButton")
    collapse_button = app.get_by_test_id("stSidebarCollapseButton").get_by_role(
        "button", name="Collapse sidebar"
    )

    app.set_viewport_size({"width": 400, "height": 800})
    wait_until(app, create_sidebar_collapsed_checker(sidebar))
    expect(main).not_to_have_attribute("inert", "")
    expect(skip_link).to_have_count(1)

    expand_button.focus()
    app.keyboard.press("Enter")
    wait_until(app, create_sidebar_expanded_checker(sidebar))

    # Focus moves into the sidebar and the page behind it is out of reach.
    expect(collapse_button).to_be_focused()
    expect(main).to_have_attribute("inert", "")
    expect(header).to_have_attribute("inert", "")
    # The skip link would target the inert main area, so it isn't rendered.
    expect(skip_link).to_have_count(0)
    for _ in range(14):
        app.keyboard.press("Tab")
        expect(main.locator(":focus")).to_have_count(0)
        expect(main).not_to_be_focused()
        expect(header.locator(":focus")).to_have_count(0)

    # Escape closes a popup inside the sidebar without closing the sidebar, and
    # the page stays unreachable afterward.
    sidebar.get_by_test_id("stDateInput").first.get_by_role("spinbutton").first.click()
    calendar = app.get_by_test_id("stDateInputCalendar")
    expect(calendar).to_be_visible()
    app.keyboard.press("Escape")
    expect(calendar).not_to_be_visible()
    expect(sidebar).to_have_attribute("data-collapsed", "false")
    expect(main).to_have_attribute("inert", "")

    # Escape then closes the sidebar and hands focus back to Expand.
    app.keyboard.press("Escape")
    wait_until(app, create_sidebar_collapsed_checker(sidebar))
    expect(expand_button).to_be_focused()
    expect(main).not_to_have_attribute("inert", "")
    expect(header).not_to_have_attribute("inert", "")
    expect(skip_link).to_have_count(1)


def test_overlay_sidebar_keeps_page_inert_after_selectbox_closes(
    app: Page, app_base_url: str
):
    """Test that closing a selectbox inside an open overlay sidebar doesn't make
    the page behind it reachable again. React Aria hides the siblings of the
    sidebar while the dropdown is open and clears `inert` on them when it closes.
    """
    goto_app(app, build_app_url(app_base_url, query={"sidebar_select": "1"}))
    sidebar = app.get_by_test_id("stSidebar")
    main = app.get_by_test_id("stMain")
    header = app.get_by_test_id("stHeader")
    skip_link = app.get_by_test_id("stSkipToContent")
    collapse_button = app.get_by_test_id("stSidebarCollapseButton").get_by_role(
        "button", name="Collapse sidebar"
    )

    app.set_viewport_size({"width": 400, "height": 800})
    wait_until(app, create_sidebar_collapsed_checker(sidebar))
    app.get_by_test_id("stExpandSidebarButton").focus()
    app.keyboard.press("Enter")
    wait_until(app, create_sidebar_expanded_checker(sidebar))

    # Scroll the selectbox into view first: a scroll while its dropdown is open
    # closes the dropdown.
    combobox = get_selectbox(sidebar, "Sidebar select").get_by_role("combobox")
    combobox.scroll_into_view_if_needed()
    combobox.click()
    dropdown = app.get_by_test_id("stSelectboxVirtualDropdown")
    expect(dropdown).to_be_visible()
    app.keyboard.press("Escape")
    expect(dropdown).not_to_be_visible()

    expect(sidebar).to_have_attribute("data-collapsed", "false")
    expect(main).to_have_attribute("inert", "")
    expect(header).to_have_attribute("inert", "")
    expect(skip_link).to_have_count(0)
    # Focus can't reach the page or a skip link, which couldn't move focus into
    # the inert main area.
    collapse_button.focus()
    app.keyboard.press("Shift+Tab")
    expect(main.locator(":focus")).to_have_count(0)
    expect(main).not_to_be_focused()
    expect(header.locator(":focus")).to_have_count(0)


def test_overlay_sidebar_reopens_with_collapse_button_in_view(app: Page):
    """Test that reopening a scrolled sidebar with the keyboard scrolls the
    focused Collapse button into view instead of leaving it off-screen.
    """
    sidebar = app.get_by_test_id("stSidebar")
    expand_button = app.get_by_test_id("stExpandSidebarButton")
    collapse_button = app.get_by_test_id("stSidebarCollapseButton").get_by_role(
        "button", name="Collapse sidebar"
    )

    app.set_viewport_size({"width": 400, "height": 500})
    wait_until(app, create_sidebar_collapsed_checker(sidebar))
    expand_button.focus()
    app.keyboard.press("Enter")
    wait_until(app, create_sidebar_expanded_checker(sidebar))

    # Scroll the sidebar to the bottom so the Collapse button is out of view.
    sidebar_content = app.get_by_test_id("stSidebarContent")
    sidebar_content.evaluate("el => { el.scrollTop = el.scrollHeight }")
    expect(collapse_button).not_to_be_in_viewport()

    app.keyboard.press("Escape")
    wait_until(app, create_sidebar_collapsed_checker(sidebar))
    expect(expand_button).to_be_focused()
    app.keyboard.press("Enter")
    wait_until(app, create_sidebar_expanded_checker(sidebar))

    expect(collapse_button).to_be_focused()
    expect(collapse_button).to_be_in_viewport()


def test_sidebar_keeps_scroll_position_when_reopened_with_mouse(app: Page):
    """Test that expanding a scrolled sidebar with the mouse keeps its scroll
    position. Only a keyboard open scrolls back to the top.
    """
    sidebar = app.get_by_test_id("stSidebar")
    expand_button = app.get_by_test_id("stExpandSidebarButton")
    collapse_button = app.get_by_test_id("stSidebarCollapseButton").get_by_role(
        "button", name="Collapse sidebar"
    )
    sidebar_content = app.get_by_test_id("stSidebarContent")

    app.set_viewport_size({"width": 1280, "height": 400})
    collapse_button.click()
    wait_until(app, create_sidebar_collapsed_checker(sidebar))
    expect(expand_button).to_be_focused()

    # Scroll while collapsed so the Collapse button stays clickable above.
    sidebar_content.evaluate("el => { el.scrollTop = el.scrollHeight }")
    expect(sidebar_content).not_to_have_js_property("scrollTop", 0)

    expand_button.click()
    wait_until(app, create_sidebar_expanded_checker(sidebar))

    # Content still rendering (such as the chart) can shift the exact offset, so
    # only check that the sidebar wasn't scrolled back to the top.
    expect(collapse_button).to_be_focused()
    expect(collapse_button).not_to_be_in_viewport()


def test_overlay_sidebar_escape_closes_only_open_tooltip(app: Page, app_base_url: str):
    """Test that Escape on an open help tooltip closes the tooltip and leaves the
    overlay sidebar open. A second Escape closes the sidebar.
    """
    goto_app(app, build_app_url(app_base_url, query={"sidebar_help": "1"}))
    sidebar = app.get_by_test_id("stSidebar")
    tooltip_content = app.get_by_test_id("stTooltipContent")

    app.set_viewport_size({"width": 400, "height": 800})
    wait_until(app, create_sidebar_collapsed_checker(sidebar))
    app.get_by_test_id("stExpandSidebarButton").focus()
    app.keyboard.press("Enter")
    wait_until(app, create_sidebar_expanded_checker(sidebar))

    sidebar.get_by_test_id("stTextInput").get_by_test_id("stTooltipIcon").hover()
    expect(tooltip_content).to_be_visible()

    app.keyboard.press("Escape")
    expect(tooltip_content).not_to_be_attached()
    expect(sidebar).to_have_attribute("data-collapsed", "false")

    app.keyboard.press("Escape")
    wait_until(app, create_sidebar_collapsed_checker(sidebar))


@pytest.mark.only_browser("chromium")
@pytest.mark.browser_context_args(
    has_touch=True, is_mobile=True, viewport={"width": 1024, "height": 768}
)
def test_sidebar_collapse_button_always_visible_on_touch_only_devices(app: Page):
    """Test that the collapse button is always visible on a touch-only device, even
    at a width above the overlay breakpoint, where it can't be revealed by hover.
    """
    expect(app.get_by_test_id("stSidebarCollapseButton")).to_have_css("opacity", "1")
