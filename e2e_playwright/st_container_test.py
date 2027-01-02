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

from playwright.sync_api import Page, expect

from e2e_playwright.conftest import ImageCompareFunction, wait_for_app_run
from e2e_playwright.shared.app_utils import (
    check_top_level_class,
    click_button,
    click_checkbox,
    get_checkbox,
    get_element_by_key,
    reset_focus,
    reset_hovering,
)
from e2e_playwright.shared.dataframe_utils import expect_canvas_to_be_visible
from e2e_playwright.shared.toolbar_utils import get_element_toolbar


def test_permits_multiple_out_of_order_elements(app: Page):
    """Test that st.container permits multiple out-of-order elements."""
    markdown_elements = app.get_by_test_id("stMarkdown")

    expect(markdown_elements.nth(0)).to_have_text("Line 2")
    expect(markdown_elements.nth(1)).to_have_text("Line 3")
    expect(markdown_elements.nth(2)).to_have_text("Line 1")
    expect(markdown_elements.nth(3)).to_have_text("Line 4")


def test_persists_widget_state_across_reruns(app: Page):
    """Test that st.container persists widget state across reruns."""

    click_checkbox(app, "Step 1: Check me")

    expect(app.locator("h1").first).to_have_text("Checked!")

    click_button(app, "Step 2: Press me")

    expect(app.locator("h2").first).to_have_text("Pressed!")
    expect(get_checkbox(app, "Step 1: Check me").locator("input")).to_be_checked()


def test_renders_container_with_border(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that st.container(border=True) renders correctly with a border."""
    container_with_border = get_element_by_key(
        themed_app, "container_with_border_and_text"
    )
    assert_snapshot(container_with_border, name="st_container-has_border")
    # This one should not have scrolling activated:
    expect(container_with_border).not_to_have_css("overflow", "auto")


def test_renders_scroll_container(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that st.container(height=<pixels>) renders a scroll container."""

    scroll_container = get_element_by_key(app, "container_with_scroll_container")
    expect(scroll_container).to_have_css("overflow", "auto")
    expect(scroll_container).to_have_css("height", "200px")
    expect(scroll_container).to_have_attribute("data-test-scroll-behavior", "normal")
    assert_snapshot(scroll_container, name="st_container-scroll_container")

    scroll_container_empty = get_element_by_key(app, "empty_container")
    expect(scroll_container_empty).to_have_css("overflow", "auto")
    expect(scroll_container_empty).to_have_css("height", "100px")
    expect(scroll_container_empty).to_have_attribute(
        "data-test-scroll-behavior", "normal"
    )
    assert_snapshot(scroll_container_empty, name="st_container-scroll_container_empty")

    # This one should be pinned to the bottom:
    scroll_container_chat = get_element_by_key(app, "container_with_chat_messages")
    expect(scroll_container_chat).to_have_css("overflow", "auto")
    expect(scroll_container_chat).to_have_css("height", "200px")
    expect(scroll_container_chat).to_have_attribute(
        "data-test-scroll-behavior", "scroll-to-bottom"
    )
    assert_snapshot(scroll_container_chat, name="st_container-scroll_container_chat")


def test_correctly_handles_first_chat_message(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that st.container(height=<pixels>) correctly handles the scroll
    behaviour change when adding the first chat message.
    """

    # Click button to add a chat message to the empty container:
    click_button(app, "Add message")

    wait_for_app_run(app)

    # Wait for the stVerticalBlock container to switch to scroll-to-bottom:
    expect(get_element_by_key(app, "empty_container")).to_have_attribute(
        "data-test-scroll-behavior", "scroll-to-bottom"
    )

    assert_snapshot(
        get_element_by_key(app, "empty_container"),
        name="st_container-added_chat_message",
    )


def test_dimensions_are_correctly_applied(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that st.container dimensions are correctly applied."""

    fixed_width_container = get_element_by_key(app, "container_with_fixed_width")
    fixed_width_container.scroll_into_view_if_needed()
    assert_snapshot(fixed_width_container, name="st_container-fixed_width")

    stretch_width_container = get_element_by_key(app, "container_with_stretch_width")
    stretch_width_container.scroll_into_view_if_needed()
    assert_snapshot(stretch_width_container, name="st_container-stretch_width")

    content_width_container = get_element_by_key(app, "container_with_content_width")
    content_width_container.scroll_into_view_if_needed()
    assert_snapshot(content_width_container, name="st_container-content_width")

    stretch_height_container = get_element_by_key(
        app, "container_with_stretch_height_container_inside"
    )
    stretch_height_container.scroll_into_view_if_needed()
    assert_snapshot(
        stretch_height_container, name="st_container-stretch_and_fixed_height"
    )

    content_height_container = get_element_by_key(
        app, "container_with_content_height_container_inside"
    )
    content_height_container.scroll_into_view_if_needed()
    assert_snapshot(
        content_height_container, name="st_container-content_and_fixed_height"
    )


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    check_top_level_class(app, "stVerticalBlock")


def test_custom_css_class_via_key(app: Page):
    """Test that the container can have a custom css class via the key argument."""
    expect(get_element_by_key(app, "first container")).to_be_visible()


def test_empty_containers(app: Page):
    # Test that an empty container with a border is rendered.
    border_outer_container = get_element_by_key(
        app, "container_with_border_and_empty_container"
    )
    expect(
        border_outer_container.get_by_test_id("stVerticalBlock").first
    ).to_be_visible()

    # Test that an empty container with height is rendered.
    height_outer_container = get_element_by_key(
        app, "container_with_border_and_empty_container_with_height"
    )
    expect(
        height_outer_container.get_by_test_id("stVerticalBlock").first
    ).to_be_visible()

    # Test that an empty container without height or border is not rendered.
    empty_outer_container = get_element_by_key(
        app, "container_with_border_and_empty_container_without_height_or_border"
    )
    expect(empty_outer_container.get_by_test_id("stVerticalBlock")).to_have_count(0)


def test_nested_containers(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that nested containers render correctly with different height configurations."""
    # Test first nested container example (outer: height=200, inner: height=250)
    nested_container_1 = get_element_by_key(
        app, "nested_containers_with_height_overflow"
    )
    nested_container_1.scroll_into_view_if_needed()
    assert_snapshot(nested_container_1, name="st_container-nested_overflow")

    # Test second nested container example (outer: height=200, inner: no height)
    nested_container_2 = get_element_by_key(app, "nested_containers_with_no_overflow")
    nested_container_2.scroll_into_view_if_needed()
    assert_snapshot(nested_container_2, name="st_container-nested_content")


def test_containers_in_columns(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that containers render correctly within columns."""
    # Get the columns container and snapshot the entire columns layout
    columns_container = app.get_by_test_id("stHorizontalBlock").filter(
        has_text="Inside container 5"
    )
    columns_container.scroll_into_view_if_needed()
    assert_snapshot(columns_container, name="st_container-columns")


def test_autoscroll_parameter(app: Page):
    """Test that the autoscroll parameter correctly controls scroll-to-bottom behavior."""
    # Test autoscroll=True enables scroll-to-bottom without chat messages
    container_with_autoscroll = get_element_by_key(
        app, "container_with_autoscroll_true"
    )
    expect(container_with_autoscroll).to_have_css("overflow", "auto")
    expect(container_with_autoscroll).to_have_attribute(
        "data-test-scroll-behavior", "scroll-to-bottom"
    )

    # Test autoscroll=False disables scroll-to-bottom even with chat messages
    container_without_autoscroll = get_element_by_key(
        app, "container_with_autoscroll_false_and_chat"
    )
    expect(container_without_autoscroll).to_have_css("overflow", "auto")
    expect(container_without_autoscroll).to_have_attribute(
        "data-test-scroll-behavior", "normal"
    )


def test_theme_paints_only_scopes_that_set_a_surface(app: Page):
    """Scopes that set surface colors paint them; primary-only scopes don't."""
    dark = get_element_by_key(app, "container_theme_dark")
    expect(dark).to_have_css("background-color", "rgb(23, 22, 20)")
    expect(dark).to_have_css("color", "rgb(237, 235, 232)")

    custom = get_element_by_key(app, "container_theme_custom")
    expect(custom).to_have_css("background-color", "rgb(255, 247, 230)")
    expect(custom).to_have_css("color", "rgb(59, 47, 30)")

    # A primary-only scope leaves the surrounding surface showing through.
    primary_only = get_element_by_key(app, "container_theme_primary")
    expect(primary_only).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    nested = get_element_by_key(app, "container_theme_nested_primary")
    expect(nested).to_have_css("background-color", "rgba(0, 0, 0, 0)")


def test_theme_applies_to_portals_opened_inside_the_scope(app: Page):
    """A popover body and a select menu render in portals and use the scope's colors."""
    custom = get_element_by_key(app, "container_theme_custom")
    custom.get_by_test_id("stPopover").get_by_role("button").click()
    popover_body = app.get_by_test_id("stPopoverBody")
    expect(popover_body).to_have_css("color", "rgb(59, 47, 30)")
    app.keyboard.press("Escape")
    expect(popover_body).not_to_be_visible()

    custom.get_by_role("combobox").press("ArrowDown")
    expect(app.get_by_test_id("stSelectboxVirtualDropdown")).to_have_css(
        "background-color", "rgb(255, 247, 230)"
    )
    expect(app.get_by_role("option", name="Option A")).to_have_css(
        "color", "rgb(59, 47, 30)"
    )


def test_theme_toggle_keeps_contents_mounted(app: Page):
    """Adding or removing a theme keeps the container's DOM and widget value."""
    text_input = app.get_by_role("textbox", name="Toggled input")
    text_input.fill("kept")
    text_input.press("Enter")
    wait_for_app_run(app)
    # A remount would replace this element and drop the attribute.
    text_input.evaluate("element => element.setAttribute('data-mounted', 'yes')")

    toggled = get_element_by_key(app, "container_theme_toggled")
    expect(toggled).not_to_have_css("background-color", "rgb(23, 22, 20)")

    click_checkbox(app, "Apply dark theme")
    expect(toggled).to_have_css("background-color", "rgb(23, 22, 20)")
    expect(text_input).to_have_value("kept")
    expect(text_input).to_have_attribute("data-mounted", "yes")

    click_checkbox(app, "Apply dark theme")
    expect(toggled).not_to_have_css("background-color", "rgb(23, 22, 20)")
    expect(text_input).to_have_value("kept")
    expect(text_input).to_have_attribute("data-mounted", "yes")


def test_theme_chart_palette_applies_to_charts_in_the_scope(app: Page):
    """A scope's categorical palette colors its Vega-Lite and Plotly charts only."""
    scoped = get_element_by_key(app, "container_theme_chart_palette")
    default = get_element_by_key(app, "container_theme_chart_default")
    vega_bar = "svg.marks path[aria-roledescription='bar']"
    plotly_points = ".js-plotly-plot .barlayer .point path"

    # The palette's second color is an hsl() value, which both engines read.
    vega_colors = ("#15803d", "hsl(220, 100%, 50%)")
    plotly_colors = ("rgb(21, 128, 61)", "rgb(0, 85, 255)")

    # Wait for all 6 Vega-Lite bars and 4 Plotly bars, so the checks below can't
    # pass on a chart that hasn't rendered.
    for container in (scoped, default):
        expect(container.locator(vega_bar)).to_have_count(6)
        expect(container.locator(plotly_points)).to_have_count(4)

    for color in vega_colors:
        expect(scoped.locator(f"{vega_bar}[fill='{color}']")).to_have_count(3)
        expect(default.locator(f"{vega_bar}[fill='{color}']")).to_have_count(0)

    scoped_traces = scoped.locator(".js-plotly-plot .barlayer .trace")
    for trace, color in zip(
        (scoped_traces.nth(0), scoped_traces.nth(1)), plotly_colors, strict=True
    ):
        for point in trace.locator("path").all():
            expect(point).to_have_css("fill", color)
    for point in default.locator(plotly_points).all():
        for color in plotly_colors:
            expect(point).not_to_have_css("fill", color)


def test_theme_chart_palette_change_recolors_mounted_charts(app: Page):
    """Changing a scope's palette on a rerun recolors its charts without remounting."""
    scoped = get_element_by_key(app, "container_theme_chart_rerun")
    vega_bar = "svg.marks path[aria-roledescription='bar']"
    plotly_plot = scoped.locator(".js-plotly-plot")
    plotly_points = scoped.locator(".js-plotly-plot .barlayer .point path")

    def expect_colors(vega: tuple[str, str], plotly: tuple[str, str]) -> None:
        for color in vega:
            expect(scoped.locator(f"{vega_bar}[fill='{color}']")).to_have_count(3)
        expect(plotly_points).to_have_count(4)
        # Points are drawn in series order, 2 per series.
        for index, color in enumerate((plotly[0], plotly[0], plotly[1], plotly[1])):
            expect(plotly_points.nth(index)).to_have_css("fill", color)

    expect_colors(("#15803d", "#7c3aed"), ("rgb(21, 128, 61)", "rgb(124, 58, 237)"))
    plotly_plot.evaluate("el => { el.dataset.mountedBeforeRerun = 'yes' }")

    click_checkbox(app, "Change chart palette")
    wait_for_app_run(app)

    expect_colors(("#b91c1c", "#0e7490"), ("rgb(185, 28, 28)", "rgb(14, 116, 144)"))
    # Plotly recolored the live figure instead of replacing it.
    expect(plotly_plot).to_have_attribute("data-mounted-before-rerun", "yes")


def test_scoped_chart_palette_renders_next_to_the_page_palette(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """A scope's chart palette renders next to the page palette in light and dark."""
    compare = get_element_by_key(themed_app, "container_theme_chart_compare")
    compare.scroll_into_view_if_needed()
    # Wait until both charts in each container have drawn all of their marks.
    expect(compare.locator("svg.marks path[aria-roledescription='bar']")).to_have_count(
        12
    )
    expect(compare.locator(".js-plotly-plot .barlayer .point path")).to_have_count(8)
    reset_hovering(themed_app)
    themed_app.evaluate("() => document.fonts && document.fonts.ready")
    assert_snapshot(
        compare,
        name="st_container-scoped_chart_palette_side_by_side",
        image_threshold=0.01,
    )


def test_scoped_and_unscoped_containers_render_side_by_side(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """A scoped theme renders next to the unthemed default in light and dark."""
    compare = get_element_by_key(themed_app, "container_theme_compare")
    expect(compare.get_by_role("textbox", name="Text")).to_have_count(2)
    # Scoped primary is fixed in the app script; assert it in CSS so a slightly
    # looser snapshot threshold cannot hide a real theme-wiring regression.
    expect(compare.get_by_role("button", name="Primary").nth(1)).to_have_css(
        "background-color", "rgb(214, 51, 108)"
    )
    # Clear hover/focus so slider thumbs and buttons are not mid-interaction.
    reset_hovering(themed_app)
    reset_focus(themed_app)
    themed_app.evaluate("() => document.fonts && document.fonts.ready")
    # Chromium antialiasing on primary buttons differs slightly between the
    # changed-files (8-core) and full-suite (64-core) runners (~0.6% pixels).
    # Keep the threshold above that noise so we do not chase oscillating snaps.
    assert_snapshot(
        compare,
        name="st_container-scoped_theme_side_by_side",
        image_threshold=0.01,
    )


def test_fixed_height_container_does_not_clip_element_toolbar(app: Page):
    """The toolbar of the first element is usable and follows the scroll position."""
    container = get_element_by_key(app, "container_with_toolbars")
    dataframe = container.get_by_test_id("stDataFrame")
    expect_canvas_to_be_visible(dataframe)
    dataframe.scroll_into_view_if_needed()

    dataframe.hover()
    toolbar = get_element_toolbar(app, dataframe)
    dataframe_box = dataframe.bounding_box()
    toolbar_box = toolbar.bounding_box()
    assert dataframe_box is not None
    assert toolbar_box is not None
    assert toolbar_box["x"] >= dataframe_box["x"] + dataframe_box["width"]

    # A click fails if the container clips or covers the button.
    toolbar.get_by_role("button", name="Fullscreen").click()
    frame = container.get_by_test_id("stFullScreenFrame")
    expect(frame).to_have_css("position", "fixed")
    get_element_toolbar(app, dataframe).get_by_role(
        "button", name="Close fullscreen"
    ).click()
    expect(frame).not_to_have_css("position", "fixed")

    # The toolbar's menu returns focus to its button.
    dataframe.hover()
    menu_button = toolbar.get_by_role("button", name="Show/hide columns")
    menu_button.click()
    menu = app.get_by_test_id("stDataFrameColumnVisibilityMenu")
    expect(menu).to_be_visible()
    app.keyboard.press("Escape")
    expect(menu).not_to_be_visible()
    expect(menu_button).to_be_focused()

    # A focused bar hides while its element is scrolled out of view, and keeps
    # the focus.
    expect(toolbar).to_have_css("opacity", "1")
    container.evaluate("el => { el.scrollTop = el.scrollHeight }")
    expect(toolbar).to_have_css("opacity", "0")
    expect(menu_button).to_be_focused()
    container.evaluate("el => { el.scrollTop = 0 }")
    expect(toolbar).to_have_css("opacity", "1")
    menu_button.blur()

    # Hover the bar so it would stay open, then check that it still hides once
    # its element scrolls out of view. Check its button rather than the CSS
    # visibility, which resets once the hidden bar is no longer hovered.
    dataframe.hover()
    toolbar.hover()
    fullscreen_button = toolbar.get_by_role("button", name="Fullscreen")
    expect(fullscreen_button).to_be_visible()
    container.evaluate("el => { el.scrollTop = el.scrollHeight }")
    expect(fullscreen_button).not_to_be_visible()
