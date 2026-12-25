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

from playwright.sync_api import Locator, Page, expect

from e2e_playwright.conftest import ImageCompareFunction
from e2e_playwright.shared.app_utils import (
    check_top_level_class,
    click_toggle,
    expect_help_tooltip,
    get_element_by_key,
    get_metric,
    goto_app,
    reset_hovering,
)

# The number of metrics in the app with `chart_data`.
SPARKLINE_COUNT = 8


def test_first_metric_in_first_row(app: Page):
    metric = get_metric(app, "User growth")
    expect(metric.get_by_test_id("stMetricLabel")).to_have_text("User growth")
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("123")
    expect(metric.get_by_test_id("stMetricDelta")).to_have_text("123")
    # Anti-regression: a metric without `icon` must NOT render the icon element.
    expect(metric.get_by_test_id("stMetricIcon")).to_have_count(0)


def test_second_metric_in_first_row(app: Page):
    metric = get_metric(app, "S&P 500")
    expect(metric.get_by_test_id("stMetricLabel")).to_have_text("S&P 500")
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("-4.56$")
    expect(metric.get_by_test_id("stMetricDelta")).to_have_text("-50")
    expect(metric.get_by_test_id("stMetricDeltaDescription")).to_have_text("since open")


def test_third_metric_in_first_row(app: Page):
    metric = get_metric(app, "Apples I've eaten")
    expect(metric.get_by_test_id("stMetricLabel")).to_have_text("Apples I've eaten")
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("23k")
    expect(metric.get_by_test_id("stMetricDelta")).to_have_text(" -20")
    # Long description should be visible (ellipsized due to narrow column)
    expect(metric.get_by_test_id("stMetricDeltaDescription")).to_be_visible()


def test_arrow_overrides(app: Page, assert_snapshot: ImageCompareFunction):
    metric = get_metric(app, "Arrow up override")
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("-10")
    expect(metric.get_by_test_id("stMetricDelta")).to_have_text("-5")
    expect(metric.get_by_test_id("stMetricDeltaIcon-Up")).to_be_visible()

    metric = get_metric(app, "Arrow down override")
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("15")
    expect(metric.get_by_test_id("stMetricDelta")).to_have_text("5")
    expect(metric.get_by_test_id("stMetricDeltaIcon-Down")).to_be_visible()

    metric = get_metric(app, "Arrow hidden")
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("42")
    expect(metric.get_by_test_id("stMetricDelta")).to_have_text("No delta")
    expect(metric.get_by_test_id("stMetricDeltaIcon-Up")).to_have_count(0)
    expect(metric.get_by_test_id("stMetricDeltaIcon-Down")).to_have_count(0)

    assert_snapshot(
        get_element_by_key(app, "metric_arrow_config"),
        name="st_metric-delta_arrow_config",
    )


def test_zero_delta_has_no_arrow(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    metric = get_metric(themed_app, "Zero delta")
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("100")
    expect(metric.get_by_test_id("stMetricDelta")).to_have_text("0")
    expect(metric.get_by_test_id("stMetricDeltaIcon-Up")).to_have_count(0)
    expect(metric.get_by_test_id("stMetricDeltaIcon-Down")).to_have_count(0)
    assert_snapshot(metric, name="st_metric-zero_delta")

    # A string delta whose digits are all zeros has no arrow either.
    metric = get_metric(themed_app, "Zero string delta")
    expect(metric.get_by_test_id("stMetricDelta")).to_have_text("+0.0 pts")
    expect(metric.get_by_test_id("stMetricDeltaIcon-Up")).to_have_count(0)
    expect(metric.get_by_test_id("stMetricDeltaIcon-Down")).to_have_count(0)


def _get_metric_after_sparkline_draws(page: Page, label: str) -> Locator:
    """Return the metric after its sparkline's Vega SVG is visible.

    The frontend draws the sparkline only after loading the Vega chunk, which
    can finish after the app run.
    """
    metric = get_metric(page, label)
    expect(metric.get_by_test_id("stMetricChart").locator("svg")).to_be_visible()
    return metric


def test_green_up_arrow_render(themed_app: Page, assert_snapshot: ImageCompareFunction):
    assert_snapshot(
        _get_metric_after_sparkline_draws(themed_app, "User growth"),
        name="st_metric-green",
    )


def test_red_down_arrow_render(themed_app: Page, assert_snapshot: ImageCompareFunction):
    assert_snapshot(
        _get_metric_after_sparkline_draws(themed_app, "S&P 500"),
        name="st_metric-red",
    )


def test_gray_down_arrow_render(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    assert_snapshot(
        _get_metric_after_sparkline_draws(themed_app, "Apples I've eaten"),
        name="st_metric-gray",
    )


def test_help_shows_up_without_columns(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    assert_snapshot(
        get_metric(themed_app, "Relatively long title with help"),
        name="st_metric-with_help",
    )


def test_none_results_in_dash_in_value(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    assert_snapshot(
        get_metric(themed_app, "label title"),
        name="st_metric-with_none_value",
    )


def test_border(themed_app: Page, assert_snapshot: ImageCompareFunction):
    metric = get_metric(themed_app, "Test 10")
    # Also tests delta_description with material icon
    expect(metric.get_by_test_id("stMetricDeltaDescription")).to_be_visible()
    assert_snapshot(
        metric,
        name="st_metric-border",
    )


def test_elevated(app: Page):
    """Elevated metrics draw a shadow, and only border=True adds an outline."""
    styles = {
        label: get_metric(app, label).evaluate(
            """el => {
                const style = getComputedStyle(el)
                return {
                    shadow: style.boxShadow,
                    background: style.backgroundColor,
                    border: style.borderTopColor,
                    height: el.getBoundingClientRect().height,
                }
            }"""
        )
        for label in ("Shadow only", "Shadow and outline", "Outline only")
    }
    assert styles["Outline only"]["shadow"] == "none"
    assert styles["Shadow only"]["shadow"] != "none"
    assert styles["Shadow and outline"]["shadow"] == styles["Shadow only"]["shadow"]

    # In a light theme, the elevated fill is the app's own background.
    app_background = app.get_by_test_id("stApp").evaluate(
        "el => getComputedStyle(el).backgroundColor"
    )
    assert styles["Shadow only"]["background"] == app_background
    assert styles["Outline only"]["background"] == "rgba(0, 0, 0, 0)"

    assert styles["Shadow only"]["border"] == "rgba(0, 0, 0, 0)"
    assert styles["Shadow and outline"]["border"] != "rgba(0, 0, 0, 0)"
    # The transparent border keeps an elevated metric the size of a bordered one.
    assert abs(styles["Shadow only"]["height"] - styles["Outline only"]["height"]) < 1

    # Keep the element container non-scrolling so an integer height doesn't
    # clip the shadow.
    fixed_height_metric = get_metric(app, "Shadow fixed height")
    expect(fixed_height_metric).to_have_css(
        "box-shadow", styles["Shadow only"]["shadow"]
    )
    container = app.get_by_test_id("stElementContainer").filter(has=fixed_height_metric)
    expect(container).to_have_css("height", "160px")
    expect(container).to_have_css("overflow", "visible")

    # Content taller than the height scrolls inside the surface.
    short_metric = get_metric(app, "Shadow short height")
    expect(short_metric).to_have_css("overflow-x", "hidden")
    expect(short_metric).to_have_css("overflow-y", "auto")
    assert short_metric.evaluate("el => el.scrollHeight > el.clientHeight")


def test_elevated_snapshot(themed_app: Page, assert_snapshot: ImageCompareFunction):
    _get_metric_after_sparkline_draws(themed_app, "Shadow with chart")
    assert_snapshot(
        get_element_by_key(themed_app, "metric_elevated_row"),
        name="st_metric-elevated",
    )


def test_label_visibility_set_to_hidden(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    metric = get_metric(themed_app, "Test 4")
    expect(metric.get_by_test_id("stMetricLabel")).to_have_text("Test 4")
    assert_snapshot(
        metric,
        name="st_metric-label_hidden",
    )


def test_label_visibility_set_to_collapse(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    metric = get_metric(themed_app, "Test 5")
    expect(metric.get_by_test_id("stMetricLabel")).to_have_text("Test 5")
    assert_snapshot(
        metric,
        name="st_metric-label_collapse",
    )


def test_markdown_label_value_and_delta_support(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    assert_snapshot(
        get_metric(
            themed_app,
            re.compile(r"Test 11.+"),
        ),
        name="st_metric-markdown_support",
    )


def test_ellipses_and_help_shows_up_properly(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    metric_element = get_metric(themed_app, "Example metric")
    expect_help_tooltip(themed_app, metric_element, "Something should feel right")
    assert_snapshot(
        metric_element,
        name="st_metric-help_and_ellipses",
    )


def test_code_in_help_shows_up_properly(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    metric_element = get_metric(themed_app, "Test 9")
    # Also tests delta_description without border
    expect(metric_element.get_by_test_id("stMetricDeltaDescription")).to_have_text(
        "year over year"
    )
    hover_target = metric_element.get_by_test_id("stTooltipHoverTarget")
    tooltip_content = themed_app.get_by_test_id("stTooltipContent")

    expect(hover_target).to_be_visible()
    # Prime the interaction modality to 'pointer' before hovering.
    # React Aria requires a document-level pointermove event before pointerenter
    # to register hover intent. Playwright teleports the cursor when the mouse
    # starts "off-page", so we reset hovering first to ensure correct ordering.
    reset_hovering(themed_app)
    hover_target.hover()
    expect(tooltip_content).to_have_text("Test help with code select * from table")

    assert_snapshot(
        tooltip_content,
        name="st_metric-code_in_help",
    )


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    check_top_level_class(app, "stMetric")


def test_stretch_width(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that stretch width works correctly."""
    metric_element = get_metric(app, "Stretch width")
    expect(metric_element.get_by_test_id("stMetricLabel")).to_have_text("Stretch width")

    assert_snapshot(
        metric_element,
        name="st_metric-stretch_width",
    )


def test_pixel_width(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that pixel width works correctly."""
    metric_element = get_metric(app, "Pixel width (300px)")
    expect(metric_element.get_by_test_id("stMetricLabel")).to_have_text(
        "Pixel width (300px)"
    )

    assert_snapshot(
        metric_element,
        name="st_metric-pixel_width",
    )


def test_content_width(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that content width works correctly."""
    metric_element = get_metric(app, "Content width")
    expect(metric_element.get_by_test_id("stMetricLabel")).to_have_text("Content width")

    assert_snapshot(
        metric_element,
        name="st_metric-content_width",
    )


def test_pixel_height(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that pixel height works correctly."""
    metric_element = get_metric(app, "Pixel height (200px)")
    expect(metric_element.get_by_test_id("stMetricLabel")).to_have_text(
        "Pixel height (200px)"
    )

    assert_snapshot(
        metric_element,
        name="st_metric-pixel_height",
    )


def test_metric_chart_hover(themed_app: Page, assert_snapshot: ImageCompareFunction):
    """Test that hovering over a metric chart shows correctly."""
    # Get the first metric which has a line chart
    metric_element = get_metric(themed_app, "User growth")
    chart_element = metric_element.get_by_test_id("stMetricChart").locator("svg")

    # Ensure the chart is visible and hover over it
    expect(chart_element).to_be_visible()
    chart_element.hover()

    # Take a screenshot of the chart while hovering
    assert_snapshot(
        metric_element,
        name="st_metric-chart_hover",
    )


def test_sparklines_log_no_infinite_extent_warnings(page: Page, app_base_url: str):
    """Sparklines don't log Vega's "Infinite extent" warnings.

    Their hover highlight layer is empty until a point is hovered, including
    on the first run and after the pointer leaves. The test attaches the
    listener before loading the app, so it sees every sparkline's first run.
    """
    messages: list[str] = []
    page.on("console", lambda msg: messages.append(msg.text))
    goto_app(page, app_base_url)

    # Vega draws data marks only after a run with the sparkline's rows.
    sparklines = page.get_by_test_id("stMetricChart")
    expect(sparklines.filter(has=page.locator(".role-mark path"))).to_have_count(
        SPARKLINE_COUNT
    )
    chart = (
        get_metric(page, "User growth").get_by_test_id("stMetricChart").locator("svg")
    )
    highlighted_point = chart.locator("[class*='_highlighted_points_marks'] path")
    expect(highlighted_point).to_have_count(0)

    chart.hover()
    expect(highlighted_point).to_have_count(1)
    # Leaving the chart clears the hover selection and empties the layer again.
    reset_hovering(page)
    expect(highlighted_point).to_have_count(0)

    assert [message for message in messages if "Infinite extent" in message] == []


def test_height_in_container(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that stretch and content height works correctly in a container."""
    container = get_element_by_key(app, "height_test")
    expect(container).to_be_visible()

    stretch_metric = get_metric(container, "Stretch height")
    expect(stretch_metric.get_by_test_id("stMetricLabel")).to_have_text(
        "Stretch height"
    )

    content_metric = get_metric(container, "Content height")
    expect(content_metric.get_by_test_id("stMetricLabel")).to_have_text(
        "Content height"
    )

    assert_snapshot(
        container,
        name="st_metric-height_in_container",
    )


def test_format_rendering(themed_app: Page, assert_snapshot: ImageCompareFunction):
    """Test usage of client-side formatting options."""
    metric = get_metric(themed_app, "Compact format")
    # 1234567 with compact format should show as "1.2M" or similar
    expect(metric.get_by_test_id("stMetricValue")).not_to_have_text("1234567")
    # 50000 with compact format should show as "50K" or similar
    expect(metric.get_by_test_id("stMetricDelta")).not_to_have_text("50000")

    metric = get_metric(themed_app, "Non-numeric (no format)")
    # Non-numeric strings should remain unchanged
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("70 °F")
    expect(metric.get_by_test_id("stMetricDelta")).to_have_text("+5%")

    metric = get_metric(themed_app, "Printf format")
    # Printf format "%.2f%%" should round to 2 decimal places
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("22.57%")
    expect(metric.get_by_test_id("stMetricDelta")).to_have_text("10.13%")

    metric = get_metric(themed_app, "Dollar format")
    # Dollar format should include the $ symbol
    expect(metric.get_by_test_id("stMetricValue")).to_contain_text("$")
    expect(metric.get_by_test_id("stMetricDelta")).to_contain_text("$")

    assert_snapshot(
        get_element_by_key(themed_app, "metric_format_config"),
        name="st_metric-format_options",
    )


def test_custom_delta_color_render(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that custom delta colors render correctly."""
    yellow_metric = _get_metric_after_sparkline_draws(themed_app, "Yellow delta")
    # Also tests delta_description rendering
    expect(yellow_metric.get_by_test_id("stMetricDeltaDescription")).to_have_text(
        "month over month"
    )
    assert_snapshot(
        yellow_metric,
        name="st_metric-yellow_delta",
    )
    assert_snapshot(
        _get_metric_after_sparkline_draws(themed_app, "Primary delta"),
        name="st_metric-primary_delta",
    )


def test_metric_with_icon(themed_app: Page, assert_snapshot: ImageCompareFunction):
    """Test that a metric renders its icon inline before the label."""
    metric = get_metric(themed_app, "Temperature")
    expect(metric.get_by_test_id("stMetricIcon")).to_be_visible()
    assert_snapshot(metric, name="st_metric-with_icon")


def test_metric_chart_renders_after_empty_to_data_transition(app: Page):
    """Empty→data chart_data left the sparkline missing without remount.

    Regression test for https://github.com/streamlit/streamlit/issues/16539
    """
    metric = get_metric(app, "Sparkline toggle")
    chart_svg = metric.get_by_test_id("stMetricChart").locator("svg")
    expect(chart_svg).to_be_visible()
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("42")

    click_toggle(app, "Show sparkline data")
    expect(metric.get_by_test_id("stMetricChart")).to_have_count(0)
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("0")

    click_toggle(app, "Show sparkline data")
    expect(metric.get_by_test_id("stMetricValue")).to_have_text("42")
    expect(chart_svg).to_be_visible()
    # One sparkline, not missing or duplicated.
    expect(chart_svg).to_have_count(1)
