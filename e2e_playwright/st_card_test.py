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

from playwright.sync_api import FloatRect, Locator, Page, expect

from e2e_playwright.conftest import ImageCompareFunction, wait_for_app_run
from e2e_playwright.shared.app_utils import (
    click_toggle,
    expect_help_tooltip,
    expect_markdown,
    get_element_by_key,
    get_segment_button,
)
from e2e_playwright.shared.dataframe_utils import (
    click_on_cell,
    expect_canvas_to_be_visible,
)
from e2e_playwright.shared.toolbar_utils import (
    FLOATING_OVERLAY_PORTAL_ID,
    get_element_toolbar,
)
from e2e_playwright.shared.vega_utils import get_vega_graphics_document

LONG_LABEL = "A very long card label that does not fit on one line of a narrow card"
LONG_CAPTION = (
    "A long caption that runs over more than two lines of the card, so "
    "that it ends in an ellipsis and shows its full text in a tooltip "
    "when the pointer rests on it."
)
SURFACES = [
    "outlined",
    "elevated",
    "outlined_and_elevated",
    "frameless",
]
# Header variants are drawn on the main page and in the sidebar.
HEADER_PREFIXES = ["header", "sidebar"]


def _card(app: Page, key: str) -> Locator:
    return get_element_by_key(app, key).get_by_test_id("stCard").first


def _box(locator: Locator) -> FloatRect:
    box = locator.bounding_box()
    assert box is not None
    return box


def _css_px(locator: Locator, prop: str) -> float:
    return float(locator.evaluate(f"el => parseFloat(getComputedStyle(el)['{prop}'])"))


def _label_offset(card: Locator) -> float:
    """Distance from the top of the card to the top of its label."""
    return _box(card.get_by_test_id("stCardLabel"))["y"] - _box(card)["y"]


def test_header_variants_in_main_and_sidebar(app: Page):
    for prefix in HEADER_PREFIXES:
        full = _card(app, f"{prefix}_full_header")
        truncated = _card(app, f"{prefix}_truncated_header")
        label_only = _card(app, f"{prefix}_label_only")

        # A card is a group named by its label and described by its caption.
        # It is neither a heading nor focusable.
        expect(full).to_have_attribute("role", "group")
        expect(full).to_have_accessible_name("Revenue")
        expect(full).to_have_accessible_description("Monthly recurring revenue")
        expect(full.get_by_test_id("stCardLabel")).to_have_text("Revenue")
        expect(full.get_by_role("heading")).to_have_count(0)
        expect(label_only).to_have_accessible_name("Label only")
        expect(label_only.get_by_test_id("stCardCaption")).to_have_count(0)
        expect_help_tooltip(
            app, full.get_by_test_id("stCardHeader"), "Revenue per month"
        )

        # A clipped label and caption show their full text as a native title.
        expect(truncated.get_by_test_id("stCardLabel")).to_have_attribute(
            "title", LONG_LABEL
        )
        expect(truncated.get_by_test_id("stCardCaption")).to_have_attribute(
            "title", LONG_CAPTION
        )
        # Text that fits has no title.
        expect(full.get_by_test_id("stCardLabel")).not_to_have_attribute(
            "title", re.compile(r".*")
        )

        # The label stays at the same place whether or not there is a caption.
        offsets = [_label_offset(c) for c in (full, truncated, label_only)]
        assert max(offsets) - min(offsets) < 1, (prefix, offsets)

    # Label: 16px, extra bold, no extra line height. Caption: 14px with a 1.2 line
    # height.
    full = _card(app, "header_full_header")
    label = full.get_by_test_id("stCardLabel")
    caption = full.get_by_test_id("stCardCaption").locator("p").first
    expect(label).to_have_css("font-size", "16px")
    expect(caption).to_have_css("font-size", "14px")
    assert abs(_css_px(label, "lineHeight") - 16) < 0.1
    assert abs(_css_px(caption, "lineHeight") - 16.8) < 0.1


def test_header_extras_top_aligned_with_centered_badge(app: Page):
    """The slot sits at the top of the header, a badge centers in the slot, and
    text around a badge stays in normal flow.
    """
    card = _card(app, "extras_badge")
    header_box = _box(card.get_by_test_id("stCardHeader"))
    extras_box = _box(card.get_by_test_id("stCardHeaderExtras"))
    assert abs(header_box["y"] - extras_box["y"]) < 1

    badge_box = _box(card.locator(".stMarkdownBadge").first)
    badge_center = badge_box["y"] + badge_box["height"] / 2
    extras_center = extras_box["y"] + extras_box["height"] / 2
    assert abs(badge_center - extras_center) < 1

    # Text around a badge keeps its normal inline flow and spacing.
    text_extras = _card(app, "extras_badge_text").get_by_test_id("stCardHeaderExtras")
    expect(text_extras.locator("p")).to_have_css("display", "block")
    expect(text_extras.locator("p")).to_have_text("Status Live now")


def test_header_extras_sizes_and_keyboard_order(app: Page):
    card = _card(app, "extras_sizes")
    extras = card.get_by_test_id("stCardHeaderExtras")
    expect(extras).to_be_visible()

    # small is 1.5rem (24px) and large is 2.5rem (40px) at the default root
    # size. An explicit size wins, and buttons in the body keep the standard size.
    expect(extras.get_by_role("button", name="Refresh")).to_have_css(
        "min-height", "24px"
    )
    expect(extras.get_by_role("button", name="Large")).to_have_css("min-height", "40px")
    expect(card.get_by_role("button", name="Body size button")).to_have_css(
        "min-height", "40px"
    )

    # Help icon, then the header extras, then the body.
    card.get_by_test_id("stTooltipHoverTarget").get_by_role("button").focus()
    for name in ("Refresh", "Large", "Body size button"):
        app.keyboard.press("Tab")
        expect(card.get_by_role("button", name=name)).to_be_focused()


def test_header_extras_dashboard_controls(app: Page):
    mrr = _card(app, "extras_mrr")
    mrr_extras = mrr.get_by_test_id("stCardHeaderExtras")
    expect_markdown(mrr, "View: $")
    get_segment_button(mrr_extras, "%").click()
    expect_markdown(mrr, "View: %")
    expect(mrr_extras.get_by_role("button", name="More")).to_be_visible()

    # Slot sits on the right of a wide-enough card, level with the label.
    # The extras wrapper has a few pixels of focus-ring padding, so compare the
    # controls themselves to the label and header rather than the wrapper box.
    label = _box(mrr.get_by_test_id("stCardLabel"))
    control = _box(get_segment_button(mrr_extras, "$"))
    more = _box(mrr_extras.get_by_role("button", name="More"))
    header = _box(mrr.get_by_test_id("stCardHeader"))
    assert abs(control["y"] - label["y"]) < 4
    assert control["x"] > label["x"]
    assert abs((more["x"] + more["width"]) - (header["x"] + header["width"])) < 6

    funnel = _card(app, "extras_funnel")
    funnel_extras = funnel.get_by_test_id("stCardHeaderExtras")
    expect_markdown(funnel, "Channel: All")
    funnel_extras.locator("button[data-variant='pills']").filter(
        has_text="Sales"
    ).click()
    expect_markdown(funnel, "Channel: Sales")

    # Opening the popover keeps its body widgets at the standard size.
    funnel_extras.get_by_role("button", name="Filters").click()
    popover = app.get_by_test_id("stPopoverBody")
    expect(popover).to_be_visible()
    expect(popover.get_by_role("button", name="Apply")).to_have_css(
        "min-height", "40px"
    )


def test_header_extras_wrap_under_title_on_a_narrow_card(app: Page):
    card = _card(app, "extras_narrow")
    extras = card.get_by_test_id("stCardHeaderExtras")
    expect(extras).to_be_visible()

    # The label is not clipped, and the extras stay inside the card without
    # widening the page.
    expect(card.get_by_test_id("stCardLabel")).not_to_have_attribute(
        "title", re.compile(r".*")
    )
    card_box = _box(card)
    extras_box = _box(extras)
    assert (
        extras_box["x"] + extras_box["width"] <= card_box["x"] + card_box["width"] + 1
    )
    assert app.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )

    # Wide controls stay on one row (scrolling inside the slot if needed),
    # not stacked into multiple rows under the title. Start-side controls must
    # stay reachable: end-justified overflow would clip them with no scroll.
    first = _box(extras.get_by_role("button", name="Export report"))
    second = _box(extras.get_by_role("button", name="Open filters"))
    third = _box(extras.get_by_role("button", name="More options"))
    assert abs(first["y"] - second["y"]) < 2
    assert abs(second["y"] - third["y"]) < 2
    assert second["x"] > first["x"]
    assert first["x"] >= card_box["x"] - 1

    # The slot wraps under the title instead of sitting beside a squeezed label.
    label = _box(card.get_by_test_id("stCardLabel"))
    assert extras_box["y"] >= label["y"] + label["height"] - 2


def test_surfaces(app: Page):
    for surface in SURFACES:
        expect(_card(app, f"surface_{surface}")).to_be_visible()
        expect(_card(app, f"sidebar_{surface}")).to_be_visible()

    # Only the elevated cards draw a shadow and paint a background; the others
    # are transparent.
    styles = {
        surface: _card(app, f"sidebar_{surface}").evaluate(
            """el => {
                const style = getComputedStyle(el)
                return {
                    shadow: style.boxShadow,
                    background: style.backgroundColor,
                    border: style.borderTopColor,
                }
            }"""
        )
        for surface in SURFACES
    }
    assert styles["outlined"]["shadow"] == "none"
    assert styles["frameless"]["shadow"] == "none"
    assert styles["outlined"]["background"] == "rgba(0, 0, 0, 0)"
    assert styles["frameless"]["background"] == "rgba(0, 0, 0, 0)"
    assert styles["elevated"]["shadow"] != "none"
    assert styles["outlined_and_elevated"]["shadow"] == styles["elevated"]["shadow"]
    assert (
        styles["elevated"]["background"]
        == styles["outlined_and_elevated"]["background"]
    )
    # In a light theme, the elevated fill is the sidebar's own background.
    sidebar_background = app.get_by_test_id("stSidebar").evaluate(
        "el => getComputedStyle(el).backgroundColor"
    )
    assert styles["elevated"]["background"] == sidebar_background

    # An unset border follows elevation: elevated cards have no visible outline
    # unless the caller passes border=True.
    assert styles["elevated"]["border"] == "rgba(0, 0, 0, 0)"
    assert styles["outlined"]["border"] != "rgba(0, 0, 0, 0)"
    assert styles["outlined_and_elevated"]["border"] != "rgba(0, 0, 0, 0)"

    # Only the frameless card has no frame, so it is the shortest.
    heights = {s: _box(_card(app, f"sidebar_{s}"))["height"] for s in SURFACES}
    assert heights["frameless"] < heights["outlined"]
    # The transparent border of an elevated card keeps its size.
    assert abs(heights["outlined"] - heights["elevated"]) < 1


def _surface(card: Locator) -> dict[str, str]:
    surface: dict[str, str] = card.evaluate(
        """el => {
            const style = getComputedStyle(el)
            return {
                background: style.backgroundColor,
                color: style.color,
                padding: style.paddingTop,
                radius: style.borderTopLeftRadius,
                shadow: style.boxShadow,
            }
        }"""
    )
    return surface


def test_themed_cards(app: Page):
    outlined_card = _card(app, "themed_outlined")
    outlined = _surface(outlined_card)
    expect(outlined_card).to_have_css("background-color", "rgb(255, 247, 230)")
    expect(outlined_card).to_have_css("color", "rgb(59, 47, 30)")

    # A background color the scope sets is painted as is, even when elevated.
    elevated_card = _card(app, "themed_elevated")
    expect(elevated_card).to_have_css("background-color", "rgb(26, 26, 46)")
    assert _surface(elevated_card)["shadow"] != "none"

    # A card without border and elevation that paints a background is inset
    # like an outlined card.
    borderless_card = _card(app, "themed_borderless")
    expect(borderless_card).to_have_css("background-color", "rgb(236, 253, 245)")
    borderless = _surface(borderless_card)
    assert borderless["padding"] == outlined["padding"] != "0px"
    assert borderless["radius"] == outlined["radius"] != "0px"

    # A scope that sets no surface color keeps the elevated card's fill.
    expect(_card(app, "themed_primary_only")).to_have_css(
        "background-color", "rgb(255, 255, 255)"
    )

    # The card's contents use the scoped theme, and a card without a theme
    # keeps the page's primary color.
    primary = _card(app, "themed_primary_only").get_by_role("button", name="Primary")
    expect(primary).to_have_css("background-color", "rgb(21, 128, 61)")
    scoped = _card(app, "themed_outlined").get_by_role("button", name="Primary")
    expect(scoped).to_have_css("background-color", "rgb(194, 65, 12)")
    plain = _card(app, "themed_toggled").get_by_role("button", name="Primary")
    expect(plain).to_have_css("background-color", "rgb(197, 57, 72)")

    # Per-card themes in a grid: cards of different heights stay equally tall.
    grid_cards = [
        _card(app, f"themed_grid_{name}") for name in ("healthy", "degraded", "down")
    ]
    heights = [_box(card)["height"] for card in grid_cards]
    assert max(heights) - min(heights) < 1, heights
    for card, background in zip(
        grid_cards,
        ["rgb(236, 253, 245)", "rgb(255, 247, 237)", "rgb(254, 242, 242)"],
        strict=True,
    ):
        expect(card).to_have_css("background-color", background)


def test_themed_card_header_extras_and_charts_use_the_scoped_theme(app: Page):
    card = _card(app, "themed_extras")
    action = card.get_by_role("button", name="Action")
    expect(action).to_have_css("background-color", "rgb(21, 128, 61)")
    bars = "svg.marks path[aria-roledescription='bar']"
    expect(card.locator(bars)).to_have_count(6)
    for color in ("#7c3aed", "#0e7490"):
        expect(card.locator(f"{bars}[fill='{color}']")).to_have_count(3)


def test_themed_elevated_dark_card_keeps_the_fills_it_sets(app: Page):
    card = _card(app, "themed_elevated_dark_fills")
    expect(card).to_be_visible()
    # An elevated dark card lightens its own surface, but input and code fills
    # the scope sets are kept.
    expect(card.get_by_test_id("stCode").locator("pre")).to_have_css(
        "background-color", "rgb(107, 58, 29)"
    )
    expect(card.get_by_test_id("stTextInputRootElement")).to_have_css(
        "background-color", "rgb(74, 29, 107)"
    )


def test_adding_a_card_theme_keeps_the_contents_mounted(app: Page):
    card = _card(app, "themed_toggled")
    field = card.get_by_role("textbox", name="Kept input")
    field.fill("typed")
    field.press("Tab")
    wait_for_app_run(app)
    expect(card).not_to_have_css("background-color", "rgb(255, 247, 230)")
    # A remounted textbox would lose this marker.
    field.evaluate("el => { el.dataset.mounted = 'yes' }")

    click_toggle(app, "Theme the card")

    expect(card).to_have_css("background-color", "rgb(255, 247, 230)")
    expect(field).to_have_attribute("data-mounted", "yes")
    expect(field).to_have_value("typed")

    click_toggle(app, "Theme the card")

    expect(card).not_to_have_css("background-color", "rgb(255, 247, 230)")
    expect(field).to_have_attribute("data-mounted", "yes")
    expect(field).to_have_value("typed")


def test_card_sizing(app: Page):
    # Cards in a row stretch to the tallest one.
    equal = [_card(app, k) for k in ("equal_short", "equal_tall", "equal_chart")]
    expect(equal[2].get_by_test_id("stVegaLiteChart")).to_be_visible()
    heights = [_box(c)["height"] for c in equal]
    assert max(heights) - min(heights) < 1, heights

    # Cards fill a grid row with an integer row height.
    trend = _card(app, "grid_trend")
    data = _card(app, "grid_data")
    expect(trend.get_by_test_id("stVegaLiteChart")).to_be_visible()
    expect(data.get_by_test_id("stDataFrame")).to_be_visible()
    assert abs(_box(trend)["height"] - 320) < 2
    assert abs(_box(data)["height"] - 320) < 2

    # A card without body content is only its header plus padding.
    empty = _card(app, "empty_body")
    expect(empty.get_by_test_id("stCardLabel")).to_have_text("Empty body")
    expect(empty.get_by_test_id("stLayoutWrapper")).to_have_count(0)
    assert _box(empty)["height"] < 90

    # A content-width card hugs its content.
    content_width = _card(app, "content_width")
    expect(content_width.get_by_text("Fits the content")).to_be_visible()
    main_width = _box(app.get_by_test_id("stMain"))["width"]
    assert _box(content_width)["width"] < main_width / 2

    # An integer height pins the header and scrolls only the body.
    fixed = _card(app, "fixed_height")
    fixed.scroll_into_view_if_needed()
    assert abs(_box(fixed)["height"] - 180) < 2
    expect(fixed.get_by_text("Row 0", exact=True)).to_be_visible()
    expect(fixed.get_by_text("Row 11", exact=True)).not_to_be_in_viewport()
    fixed.get_by_test_id("stCardScrollBody").evaluate(
        "el => { el.scrollTop = el.scrollHeight }"
    )
    expect(fixed.get_by_text("Row 11", exact=True)).to_be_in_viewport()
    expect(fixed.get_by_test_id("stCardLabel")).to_be_in_viewport()


def test_card_element_toolbar_beside(app: Page, assert_snapshot: ImageCompareFunction):
    """Hover toolbars sit beside body elements so they do not cover the header."""
    card = _card(app, "header_full_header")
    chart = card.get_by_test_id("stVegaLiteChart")
    expect(get_vega_graphics_document(chart)).to_be_visible()

    # Beside bars leave an in-tree anchor and stay mounted (hidden) for keyboard.
    expect(card.get_by_test_id("stElementToolbarAnchor")).to_be_attached()
    toolbar = app.locator(
        f"#{FLOATING_OVERLAY_PORTAL_ID} [data-testid='stElementToolbar']"
    ).first
    expect(toolbar).to_be_attached()
    expect(toolbar).to_have_css("opacity", "0")

    chart.hover()
    toolbar = get_element_toolbar(app, card)
    expect(toolbar).to_have_css("opacity", "1")
    expect(toolbar).to_have_css("position", "fixed")
    expect(toolbar.get_by_test_id("stElementToolbarButtonContainer")).to_have_css(
        "flex-direction", "column"
    )

    chart_box = _box(chart)
    toolbar_box = _box(toolbar)
    header_box = _box(card.get_by_test_id("stCardHeader"))
    # Flush with the element top, to the right of its content.
    assert abs(toolbar_box["y"] - chart_box["y"]) < 4
    assert toolbar_box["x"] >= chart_box["x"] + chart_box["width"] - 2
    # Must not cover the card header (the reason for beside placement).
    assert toolbar_box["y"] >= header_box["y"] + header_box["height"] - 1

    # Include the parent row so the beside bar (past the card edge) is in frame.
    row = get_element_by_key(app, "header_full_header").locator(
        "xpath=ancestor::*[@data-testid='stHorizontalBlock'][1]"
    )
    assert_snapshot(row, name="st_card-toolbar_beside")

    # Focus the card help button, then Tab into the chart via the in-tree
    # beside-toolbar entry tab stop (portaled buttons stay out of document-end order).
    card.get_by_test_id("stTooltipHoverTarget").get_by_role("button").focus()
    app.keyboard.press("Tab")
    toolbar = get_element_toolbar(app, card)
    expect(toolbar).to_have_css("opacity", "1")
    expect(toolbar.locator(":focus")).to_have_count(1)

    # Tab past the bar and Shift+Tab back through the entry tab stop.
    for _ in range(12):
        app.keyboard.press("Tab")
        if toolbar.locator(":focus").count() == 0:
            break
    else:
        raise AssertionError("expected to tab past the element toolbar")
    app.keyboard.press("Shift+Tab")
    expect(toolbar.locator(":focus")).to_have_count(1)
    expect(toolbar).to_have_css("opacity", "1")

    # Page boundary: Tab past the last in-flow control must not enter a hidden
    # beside bar in the floating overlay portal (WCAG 2.4.3 focus order).
    after_cards = get_element_by_key(app, "after_cards").get_by_role("button")
    after_cards.focus()
    app.keyboard.press("Tab")
    focused_in_beside_portal = app.evaluate(
        f"""() => {{
          const el = document.activeElement
          return !!el?.closest(
            "#{FLOATING_OVERLAY_PORTAL_ID} [data-testid='stElementToolbar']"
          )
        }}"""
    )
    assert focused_in_beside_portal is False

    # Fixed-height cards also use beside bars; the scroll body reserves no
    # overlay space (header/body spacing comes from the card gap alone).
    fixed = _card(app, "fixed_height")
    padding_top = _css_px(fixed.get_by_test_id("stCardScrollBody"), "padding-top")
    # Only the focus-ring inset, so a focus ring on the first widget isn't clipped.
    assert 0 < padding_top < 8

    fixed_chart_card = _card(app, "fixed_height_chart")
    fixed_chart = fixed_chart_card.get_by_test_id("stVegaLiteChart")
    expect(get_vega_graphics_document(fixed_chart)).to_be_visible()
    expect(fixed_chart_card.get_by_test_id("stElementToolbarAnchor")).to_be_attached()
    fixed_chart.hover()
    fixed_toolbar = get_element_toolbar(app, fixed_chart_card)
    expect(fixed_toolbar).to_have_css("opacity", "1")
    expect(fixed_toolbar).to_have_css("position", "fixed")
    fixed_chart_box = _box(fixed_chart)
    fixed_toolbar_box = _box(fixed_toolbar)
    fixed_header_box = _box(fixed_chart_card.get_by_test_id("stCardHeader"))
    # Allow a few px of shift from Floating UI padding against the scroll body.
    assert abs(fixed_toolbar_box["y"] - fixed_chart_box["y"]) < 8
    assert fixed_toolbar_box["x"] >= fixed_chart_box["x"] + fixed_chart_box["width"] - 2
    assert (
        fixed_toolbar_box["y"] >= fixed_header_box["y"] + fixed_header_box["height"] - 1
    )

    # Hovering the bar holds it open while the body scrolls the chart out of
    # view; the clipped bar must then hide.
    fixed_toolbar.hover()
    fixed_chart_card.get_by_test_id("stCardScrollBody").evaluate(
        "el => { el.scrollTop = el.scrollHeight }"
    )
    expect(fixed_chart).not_to_be_in_viewport()
    expect(fixed_toolbar).to_have_css("opacity", "1")
    expect(fixed_toolbar).to_have_css("visibility", "hidden")

    # Below-fold: keyboard-focusing a clipped element's bar must keep focus
    # (not apply visibility:hidden and drop it to the document).
    below = _card(app, "grid_trend")
    below_chart = below.get_by_test_id("stVegaLiteChart")
    expect(get_vega_graphics_document(below_chart)).to_be_attached()
    app.locator("[data-testid='stMain']").evaluate("el => { el.scrollTop = 0 }")
    expect(below_chart).not_to_be_in_viewport()
    expect(below.get_by_test_id("stElementToolbarAnchor")).to_be_attached()
    # `preventScroll` keeps the chart clipped below the fold while focus moves.
    get_element_by_key(app, "before_grid").get_by_role("button").evaluate(
        "button => button.focus({ preventScroll: true })"
    )
    app.keyboard.press("Tab")
    below_toolbar = get_element_toolbar(app, below)
    expect(below_toolbar.locator(":focus")).to_have_count(1)
    expect(below_toolbar).to_have_css("opacity", "1")
    expect(below_toolbar).to_have_css("visibility", "visible")


def test_card_element_toolbar_beside_fullscreen_click(app: Page):
    """Hover the chart, move onto the beside bar, and click Fullscreen."""
    card = _card(app, "header_full_header")
    chart = card.get_by_test_id("stVegaLiteChart")
    expect(get_vega_graphics_document(chart)).to_be_visible()

    chart.hover()
    toolbar = get_element_toolbar(app, card)
    toolbar.get_by_role("button", name="Fullscreen").click()

    # Every chart has an stFullScreenFrame wrapper; expanded mode uses position:fixed
    # and keeps the portaled beside toolbar (Close fullscreen at top-end).
    frame = card.get_by_test_id("stFullScreenFrame")
    expect(frame).to_have_css("position", "fixed")
    frame_toolbar = get_element_toolbar(app, frame)
    expect(frame_toolbar.get_by_role("button", name="Close fullscreen")).to_be_visible()
    frame_toolbar.get_by_role("button", name="Close fullscreen").click()

    # After collapse, the beside bar is still portaled and clickable again.
    chart.hover()
    toolbar = get_element_toolbar(app, card)
    expect(toolbar.get_by_role("button", name="Fullscreen")).to_be_visible()
    expect(toolbar).to_have_css("position", "fixed")


def test_fixed_height_card_hides_toolbar_of_focused_dataframe_scrolled_out(
    app: Page,
):
    """A selected cell locks the dataframe's bar open and keeps focus in the
    grid. The bar must still hide once the card body scrolls the table out of view.
    """
    card = _card(app, "fixed_height_df")
    dataframe = card.get_by_test_id("stDataFrame")
    expect_canvas_to_be_visible(dataframe)
    click_on_cell(dataframe, 1, 1)
    toolbar = get_element_toolbar(app, card)
    expect(toolbar).to_have_css("opacity", "1")
    expect(toolbar).to_have_css("visibility", "visible")

    card.get_by_test_id("stCardScrollBody").evaluate(
        "el => { el.scrollTop = el.scrollHeight }"
    )
    expect(dataframe).not_to_be_in_viewport()
    expect(toolbar).to_have_css("opacity", "1")
    expect(toolbar).to_have_css("visibility", "hidden")


def test_fixed_height_card_toolbar_in_fullscreen(app: Page):
    """In fullscreen, a fixed-height card's bar sits at the frame's top-end, not
    inside the card's scroll body.
    """
    card = _card(app, "fixed_height_chart")
    chart = card.get_by_test_id("stVegaLiteChart")
    expect(get_vega_graphics_document(chart)).to_be_visible()
    chart.hover()
    get_element_toolbar(app, card).get_by_role("button", name="Fullscreen").click()

    frame = card.get_by_test_id("stFullScreenFrame")
    expect(frame).to_have_css("position", "fixed")
    frame_toolbar = get_element_toolbar(app, frame)
    close = frame_toolbar.get_by_role("button", name="Close fullscreen")
    expect(close).to_be_visible()
    # Wait for the horizontal top-end layout before measuring the bar.
    expect(frame_toolbar.get_by_test_id("stElementToolbarButtonContainer")).to_have_css(
        "flex-direction", "row"
    )
    frame_box = _box(frame)
    toolbar_box = _box(frame_toolbar)
    assert toolbar_box["y"] < frame_box["y"] + 80
    assert toolbar_box["x"] + toolbar_box["width"] > (
        frame_box["x"] + frame_box["width"] - 80
    )
    close.click()
    expect(frame).not_to_have_css("position", "fixed")


def test_card_snapshots(themed_app: Page, assert_snapshot: ImageCompareFunction):
    for surface in SURFACES:
        expect(_card(themed_app, f"surface_{surface}")).to_be_visible()
        expect(_card(themed_app, f"sidebar_{surface}")).to_be_visible()
    # The chart is part of the header snapshot, so wait for Vega to finish drawing.
    expect(
        get_vega_graphics_document(
            _card(themed_app, "header_full_header").get_by_test_id("stVegaLiteChart")
        )
    ).to_be_visible()

    for key, name in (
        ("surface_outlined", "surfaces"),
        ("header_full_header", "header_variants"),
    ):
        row = get_element_by_key(themed_app, key).locator(
            "xpath=ancestor::*[@data-testid='stHorizontalBlock'][1]"
        )
        assert_snapshot(row, name=f"st_card-{name}")
    assert_snapshot(
        get_element_by_key(themed_app, "sidebar_surfaces"), name="st_card-sidebar"
    )
    themed = get_element_by_key(themed_app, "themed_cards")
    expect(_card(themed_app, "themed_base_dark")).to_be_visible()
    assert_snapshot(themed, name="st_card-themed")

    # The table header and code block stay readable on the elevated fill.
    elevated = _card(themed_app, "elevated_contents")
    expect_canvas_to_be_visible(elevated.get_by_test_id("stDataFrame"))
    expect(elevated.get_by_test_id("stCode")).to_be_visible()
    assert_snapshot(elevated, name="st_card-elevated_contents")
