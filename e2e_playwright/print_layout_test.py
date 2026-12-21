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

import itertools

from playwright.sync_api import Locator, Page, ViewportSize, expect

from e2e_playwright.conftest import ImageCompareFunction, wait_until
from e2e_playwright.shared.app_utils import (
    end_browser_print,
    get_element_by_key,
    get_expander,
    start_browser_print,
)

# Same A4 ratio as the hello-app print tests, wide enough that columns would
# sit side by side on screen. Print CSS decides which rows stack.
_PORTRAIT: ViewportSize = {"width": 1240, "height": 1754}


def _break_inside(locator: Locator) -> str:
    return str(locator.evaluate("element => getComputedStyle(element).breakInside"))


def _metric_text_scale(metric_value: Locator) -> float:
    """Font size of the printed figure relative to the value's own size."""
    return float(
        metric_value.evaluate(
            """element => {
                const text = element.querySelector(".stMarkdownEllipsis");
                return parseFloat(getComputedStyle(text).fontSize) /
                    parseFloat(getComputedStyle(element).fontSize);
            }"""
        )
    )


def test_print_stacks_chart_rows_without_overlap(
    app: Page, assert_snapshot: ImageCompareFunction
) -> None:
    """Only rows with a chart stack, and nothing overlaps.

    Print forces colors, so a dark theme would snapshot the same pixels.
    """
    expect(app.get_by_text("Plain column")).to_be_visible()
    expect(app.get_by_text("Bordered column")).to_be_visible()

    app.set_viewport_size(_PORTRAIT)
    sidebar = app.get_by_test_id("stSidebar")
    expect(sidebar).to_be_visible()
    screen_sidebar = sidebar.bounding_box()
    assert screen_sidebar is not None
    assert abs(screen_sidebar["width"] - 480) < 2
    chart_row = get_element_by_key(app, "chart_row")
    chart_column = chart_row.get_by_test_id("stColumn").first
    screen_chart_column = chart_column.bounding_box()
    assert screen_chart_column is not None

    start_browser_print(app)

    # Print ignores the configured sidebar width and uses the minimum
    # (12.5rem), so the main column keeps most of the page.
    def sidebar_prints_at_minimum_width() -> None:
        print_sidebar = sidebar.bounding_box()
        assert print_sidebar is not None
        assert abs(print_sidebar["width"] - 200) < 2

    wait_until(app, sidebar_prints_at_minimum_width)

    # At that width, wide sidebar content stays inside the sidebar and the
    # main column starts to its right, so nothing overlaps. Text wraps or
    # shrinks to fit. A dataframe prints an HTML table of its visible rows,
    # clipped at the columns that do not fit.
    main_content = app.get_by_test_id("stMainBlockContainer")
    sidebar_text = [
        sidebar.get_by_text("Sidebar_label_without", exact=False),
        sidebar.get_by_test_id("stMetricValue"),
    ]
    sidebar_parts = [
        *sidebar_text,
        sidebar.get_by_test_id("stVegaLiteChart"),
        sidebar.get_by_test_id("stDataFrame"),
    ]
    for part in sidebar_parts:
        expect(part).to_be_visible()

    def sidebar_content_stays_in_the_sidebar() -> None:
        sidebar_box = sidebar.bounding_box()
        main_box = main_content.bounding_box()
        assert sidebar_box is not None
        assert main_box is not None
        sidebar_right = sidebar_box["x"] + sidebar_box["width"]
        assert main_box["x"] >= sidebar_right - 1
        for part in sidebar_text:
            assert part.evaluate(
                "element => element.scrollWidth <= element.clientWidth + 1"
            )
        for part in sidebar_parts:
            box = part.bounding_box()
            assert box is not None
            assert box["x"] + box["width"] <= sidebar_right + 1
        # The dataframe prints a table in place of its canvas. The table can
        # be wider than the sidebar, so the dataframe clips its painting.
        assert sidebar.get_by_test_id("stDataFramePrintTable").count() == 1
        assert not sidebar.get_by_test_id("stDataFrameResizable").is_visible()
        assert (
            sidebar.get_by_test_id("stDataFrame").evaluate(
                "element => getComputedStyle(element).clipPath"
            )
            == "inset(0px)"
        )
        # Charts paint into SVG, so that surface must end inside the sidebar.
        graphics = sidebar.locator("[data-testid='stVegaLiteChart'] svg")
        assert graphics.count() > 0
        for graphic_right in graphics.evaluate_all(
            "elements => elements.map(element => element.getBoundingClientRect().right)"
        ):
            assert graphic_right <= sidebar_right + 1

    wait_until(app, sidebar_content_stays_in_the_sidebar)
    # The sidebar metric's figure is wider than the printed sidebar, so it
    # shrinks instead of wrapping.
    assert _metric_text_scale(sidebar.get_by_test_id("stMetricValue")) < 1

    plain = get_element_by_key(app, "plain")
    bordered = get_element_by_key(app, "bordered")
    metric_row = get_element_by_key(app, "metric_row").get_by_test_id(
        "stHorizontalBlock"
    )
    metric_columns = metric_row.get_by_test_id("stColumn")
    expect(metric_columns).to_have_count(4)

    def text_and_metric_rows_stay_side_by_side() -> None:
        # A border alone does not stack a row. Text wraps and metrics
        # shrink to fit, so neither overflows its column.
        plain_box = plain.bounding_box()
        bordered_box = bordered.bounding_box()
        assert plain_box is not None
        assert bordered_box is not None
        assert abs(plain_box["y"] - bordered_box["y"]) < 2
        assert bordered_box["x"] > plain_box["x"] + plain_box["width"] - 1

        row_box = metric_row.bounding_box()
        assert row_box is not None
        boxes = []
        for index in range(4):
            box = metric_columns.nth(index).bounding_box()
            assert box is not None
            boxes.append(box)
        for box in boxes:
            assert abs(box["y"] - boxes[0]["y"]) < 2
            assert box["width"] < row_box["width"] / 3
        for left, right in itertools.pairwise(boxes):
            assert right["x"] >= left["x"] + left["width"] - 1

    wait_until(app, text_and_metric_rows_stay_side_by_side)

    # A side-by-side row of bordered cards, and a bordered card with a chart,
    # each stay on one page. A text-only card can split like normal text.
    assert _break_inside(metric_row) == "avoid"
    assert _break_inside(get_element_by_key(app, "chart_card")) == "avoid"
    assert _break_inside(bordered) == "auto"

    # A horizontally centered container keeps flex, because display:block
    # would drop align-items. A fixed-height container keeps flex, so its
    # vertical alignment still has free space to center in.
    centered = get_element_by_key(app, "centered")
    expect(centered).to_be_visible()
    centered_style = centered.evaluate(
        """element => {
            const style = getComputedStyle(element)
            return { display: style.display, alignItems: style.alignItems }
        }"""
    )
    assert centered_style["display"] == "flex"
    assert centered_style["alignItems"] == "center"

    vertically_centered = get_element_by_key(app, "vertically_centered")
    vertical_style = vertically_centered.evaluate(
        """element => {
            const style = getComputedStyle(element)
            return { display: style.display, justifyContent: style.justifyContent }
        }"""
    )
    assert vertical_style["display"] == "flex"
    assert vertical_style["justifyContent"] == "center"

    # A stretch-height container in a fixed-height parent still fills it, so
    # its vertical alignment has free space to center in.
    stretch_centered = get_element_by_key(app, "stretch_centered")
    stretch_style = stretch_centered.evaluate(
        """element => {
            const style = getComputedStyle(element)
            return {
                display: style.display,
                wrapperDisplay: getComputedStyle(element.parentElement).display,
            }
        }"""
    )
    assert stretch_style["display"] == "flex"
    assert stretch_style["wrapperDisplay"] == "flex"
    stretch_box = stretch_centered.bounding_box()
    text_box = stretch_centered.get_by_text("Stretch centered").bounding_box()
    assert stretch_box is not None
    assert text_box is not None
    assert stretch_box["height"] > 2 * text_box["height"]

    # An expander's content block is height 100% of a content-height parent.
    # It prints as a block, so its chart does not cover the next element.
    expander_chart = get_expander(app, "Chart expander").get_by_test_id(
        "stVegaLiteChart"
    )
    after_expander = app.get_by_text("After the expander chart", exact=True)
    expect(expander_chart).to_be_visible()

    def expander_chart_does_not_overlap() -> None:
        chart_box = expander_chart.bounding_box()
        after_box = after_expander.bounding_box()
        assert chart_box is not None
        assert after_box is not None
        assert chart_box["y"] + chart_box["height"] <= after_box["y"] + 1

    wait_until(app, expander_chart_does_not_overlap)

    # A centered container keeps flex even when it holds a chart. The chart
    # stays inside the container without covering the next element.
    centered_chart = get_element_by_key(app, "centered_chart")
    centered_parts = [
        centered_chart.get_by_test_id("stVegaLiteChart"),
        app.get_by_text("After the centered chart", exact=True),
    ]
    for part in centered_parts:
        expect(part).to_be_visible()

    def centered_chart_does_not_overlap() -> None:
        container_box = centered_chart.bounding_box()
        assert container_box is not None
        chart_box, after_box = (part.bounding_box() for part in centered_parts)
        assert chart_box is not None
        assert after_box is not None
        assert chart_box["y"] + chart_box["height"] <= after_box["y"] + 1
        assert chart_box["x"] >= container_box["x"] - 1
        assert chart_box["x"] + chart_box["width"] <= (
            container_box["x"] + container_box["width"] + 1
        )

    wait_until(app, centered_chart_does_not_overlap)

    chart = chart_column.get_by_test_id("stVegaLiteChart")
    second_chart = (
        chart_row.get_by_test_id("stColumn").nth(1).get_by_test_id("stVegaLiteChart")
    )
    after_chart = app.get_by_text("After the chart row", exact=True)
    expect(chart).to_be_visible()
    expect(second_chart).to_be_visible()
    expect(after_chart).to_be_visible()

    def charts_stack_above_the_heading() -> None:
        chart_box = chart.bounding_box()
        second_box = second_chart.bounding_box()
        after_box = after_chart.bounding_box()
        content = (
            chart_row.get_by_test_id("stColumn")
            .first.get_by_test_id("stVerticalBlock")
            .first
        )
        display = content.evaluate("element => getComputedStyle(element).display")
        assert chart_box is not None
        assert second_box is not None
        assert after_box is not None
        # The column content block is height 100%. Once the column stacks,
        # that percentage is auto, so the block has to leave flex or the
        # chart paints over the heading.
        assert display == "block"
        # The second column stacks below the first, left-aligned with it.
        assert chart_box["y"] + chart_box["height"] <= second_box["y"] + 1
        assert abs(second_box["x"] - chart_box["x"]) <= 1
        assert second_box["y"] + second_box["height"] <= after_box["y"] + 1

    wait_until(app, charts_stack_above_the_heading)

    # A stacked column takes the full width, and its chart stays inside it.
    def stacked_chart_fits_its_column() -> None:
        column_box = chart_column.bounding_box()
        graphic_box = chart.locator("svg.marks, canvas.marks").first.bounding_box()
        assert column_box is not None
        assert graphic_box is not None
        assert column_box["width"] > screen_chart_column["width"]
        assert graphic_box["x"] + graphic_box["width"] <= (
            column_box["x"] + column_box["width"] + 1
        )

    wait_until(app, stacked_chart_fits_its_column)

    # The geometry checks above cover the relevant layout scenarios. The
    # snapshot shows the stacked chart row with the heading after it.
    assert_snapshot(
        get_element_by_key(app, "chart_row_group"),
        name="print_layout-stacked_chart_row",
    )

    end_browser_print(app)
    # The print table is removed again, so the interactive grid is unchanged.
    expect(sidebar.get_by_test_id("stDataFramePrintTable")).to_have_count(0)


def _assert_inside(inner: Locator, outer: Locator) -> None:
    inner_box = inner.bounding_box()
    outer_box = outer.bounding_box()
    assert inner_box is not None
    assert outer_box is not None
    assert inner_box["x"] >= outer_box["x"] - 1
    assert inner_box["x"] + inner_box["width"] <= (
        outer_box["x"] + outer_box["width"] + 1
    )


def test_print_fits_metrics_and_stacks_chart_containers(app: Page) -> None:
    """Metric variants fit their card, and chart rows and horizontal
    containers with a chart stack.
    """
    expect(app.get_by_text("After the Plotly row", exact=True)).to_be_visible()
    expect(
        get_element_by_key(app, "horizontal_stretch_echarts").locator("canvas")
    ).to_be_visible()

    app.set_viewport_size(_PORTRAIT)
    start_browser_print(app)

    # A content-width metric is sized by its figure, so print wraps a figure
    # wider than the printed column instead of shrinking it. A metric
    # sparkline is capped to its card.
    metric_columns = get_element_by_key(app, "metric_extras").get_by_test_id("stColumn")
    expect(metric_columns).to_have_count(2)
    content_column, chart_column = metric_columns.nth(0), metric_columns.nth(1)
    content_value = content_column.get_by_test_id("stMetricValue")
    sparkline = chart_column.get_by_test_id("stMetricChart")
    sparkline_graphic = sparkline.locator("svg, canvas").first
    expect(content_value).to_be_visible()
    expect(sparkline_graphic).to_be_visible()

    def metrics_fit_their_columns() -> None:
        _assert_inside(content_value, content_column)
        assert content_value.evaluate(
            "element => element.scrollWidth <= element.clientWidth + 1"
        )
        _assert_inside(sparkline, chart_column)
        _assert_inside(sparkline_graphic, chart_column)

    wait_until(app, metrics_fit_their_columns)
    assert _metric_text_scale(content_value) == 1

    # Plotly, ECharts, and DeckGL charts stack their row like the built-in
    # charts. Their column keeps the full row width instead of collapsing to
    # the chart, each chart and its rendered graphic stay inside the column,
    # and the chart stays above the following element.
    for row_key, chart_test_id, graphic_selector, name in [
        ("plotly_row", "stPlotlyChart", ".main-svg", "Plotly"),
        ("echarts_row", "stEChartsChart", "svg, canvas", "ECharts"),
        ("deck_row", "stDeckGlJsonChart", "canvas", "DeckGL"),
    ]:
        row = get_element_by_key(app, row_key)
        row_column = row.get_by_test_id("stColumn").first
        row_chart = row_column.get_by_test_id(chart_test_id)
        row_graphic = row_chart.locator(graphic_selector).first
        beside_text = row.get_by_text(f"Beside the {name} chart", exact=True)
        after_row = app.get_by_text(f"After the {name} row", exact=True)
        expect(row_chart).to_be_visible()
        expect(row_graphic).to_be_attached()

        def chart_row_stacks(
            row: Locator = row,
            row_chart: Locator = row_chart,
            row_graphic: Locator = row_graphic,
            row_column: Locator = row_column,
            beside_text: Locator = beside_text,
            after_row: Locator = after_row,
        ) -> None:
            row_box = row.bounding_box()
            column_box = row_column.bounding_box()
            chart_box = row_chart.bounding_box()
            beside_box = beside_text.bounding_box()
            after_box = after_row.bounding_box()
            assert row_box is not None
            assert column_box is not None
            assert chart_box is not None
            assert beside_box is not None
            assert after_box is not None
            assert column_box["width"] >= row_box["width"] - 1
            _assert_inside(row_chart, row_column)
            _assert_inside(row_graphic, row_column)
            assert chart_box["y"] + chart_box["height"] <= beside_box["y"] + 1
            assert beside_box["y"] + beside_box["height"] <= after_box["y"] + 1

        wait_until(app, chart_row_stacks)

    # A content-height Vega chart keeps its on-screen width, so its stacked
    # card shrinks to the chart instead of leaving an empty strip. The text
    # column beside it keeps the full row width.
    content_row = get_element_by_key(app, "content_height_chart_row")
    content_columns = content_row.get_by_test_id("stColumn")
    expect(content_columns).to_have_count(2)
    content_chart_column = content_columns.nth(0)
    content_chart_graphic = content_chart_column.locator("svg.marks, canvas.marks")
    expect(content_chart_graphic.first).to_be_visible()

    def content_height_chart_card_shrinks() -> None:
        row_box = content_row.bounding_box()
        chart_column_box = content_chart_column.bounding_box()
        graphic_box = content_chart_graphic.first.bounding_box()
        text_column_box = content_columns.nth(1).bounding_box()
        assert row_box is not None
        assert chart_column_box is not None
        assert graphic_box is not None
        assert text_column_box is not None
        # The card is wider than the chart only by its padding, so neither a
        # full-width card nor a collapsed one passes.
        column_right = chart_column_box["x"] + chart_column_box["width"]
        graphic_right = graphic_box["x"] + graphic_box["width"]
        assert 0 <= column_right - graphic_right <= 40
        assert chart_column_box["width"] < row_box["width"] - 40
        assert text_column_box["width"] >= row_box["width"] - 1

    wait_until(app, content_height_chart_card_shrinks)

    # A horizontal container with a chart stacks like a column row, and the
    # chart spans the container. Its fixed height fits the row but not the
    # stacked children, so it grows to fit them. One without a chart stays
    # side by side.
    horizontal_chart = get_element_by_key(app, "horizontal_chart")
    horizontal_parts = [
        horizontal_chart.get_by_test_id("stVegaLiteChart"),
        horizontal_chart.get_by_text("Beside the horizontal chart", exact=True),
        app.get_by_text("After the horizontal chart", exact=True),
    ]
    for part in horizontal_parts:
        expect(part).to_be_visible()

    def horizontal_chart_stacks() -> None:
        container_box = horizontal_chart.bounding_box()
        assert container_box is not None
        chart_box, beside_box, after_box = (
            part.bounding_box() for part in horizontal_parts
        )
        assert chart_box is not None
        assert beside_box is not None
        assert after_box is not None
        assert chart_box["width"] > container_box["width"] * 0.9
        assert chart_box["y"] + chart_box["height"] <= beside_box["y"] + 1
        assert (
            beside_box["y"] + beside_box["height"]
            <= container_box["y"] + container_box["height"] + 1
        )
        assert beside_box["y"] + beside_box["height"] <= after_box["y"] + 1

    wait_until(app, horizontal_chart_stacks)

    # A pixel-height vertical container keeps its height in print. Its chart
    # and dataframe stay side by side, so the container's custom background
    # does not stretch over the content below. The stretch-height chart under
    # the row still fills the remaining space.
    fixed_height_container = get_element_by_key(app, "fixed_height_chart_row")
    fixed_height_charts = fixed_height_container.get_by_test_id("stVegaLiteChart")
    fixed_height_dataframe = fixed_height_container.get_by_test_id("stDataFrame")
    after_fixed_height = app.get_by_text("After the fixed-height chart row", exact=True)
    expect(fixed_height_charts).to_have_count(2)
    expect(fixed_height_dataframe).to_be_visible()
    expect(after_fixed_height).to_be_visible()

    def fixed_height_container_stays_bounded() -> None:
        container_box = fixed_height_container.bounding_box()
        first_box = fixed_height_charts.nth(0).bounding_box()
        dataframe_box = fixed_height_dataframe.bounding_box()
        stretch_box = fixed_height_charts.nth(1).bounding_box()
        after_box = after_fixed_height.bounding_box()
        assert container_box is not None
        assert first_box is not None
        assert dataframe_box is not None
        assert stretch_box is not None
        assert after_box is not None
        container_bottom = container_box["y"] + container_box["height"]
        assert abs(container_box["height"] - 420) < 2
        assert abs(first_box["y"] - dataframe_box["y"]) < 2
        assert dataframe_box["x"] >= first_box["x"] + first_box["width"] - 1
        assert (
            max(
                first_box["y"] + first_box["height"],
                dataframe_box["y"] + dataframe_box["height"],
            )
            <= stretch_box["y"] + 1
        )
        assert stretch_box["height"] > 100
        assert stretch_box["y"] + stretch_box["height"] <= container_bottom + 1
        assert container_bottom <= after_box["y"] + 1

    wait_until(app, fixed_height_container_stays_bounded)
    fixed_height_style = fixed_height_container.evaluate(
        """element => {
            const style = getComputedStyle(element)
            return {
                backgroundImage: style.backgroundImage,
                overflowY: style.overflowY,
            }
        }"""
    )
    assert fixed_height_style["backgroundImage"].startswith("linear-gradient")
    assert fixed_height_style["overflowY"] == "auto"

    # An outer column row still stacks when its charts are inside fixed-height
    # cards. The cards themselves keep their explicit heights.
    fixed_cards_row = get_element_by_key(app, "fixed_height_cards_row")
    fixed_card_columns = fixed_cards_row.get_by_test_id("stColumn")
    fixed_cards = [
        get_element_by_key(app, "fixed_height_card_left"),
        get_element_by_key(app, "fixed_height_card_right"),
    ]
    after_fixed_cards = app.get_by_text("After the fixed-height cards row", exact=True)
    expect(fixed_card_columns).to_have_count(2)
    for card in fixed_cards:
        expect(card.get_by_test_id("stVegaLiteChart")).to_be_visible()
    expect(after_fixed_cards).to_be_visible()

    def outer_column_row_with_fixed_height_cards_stacks() -> None:
        row_box = fixed_cards_row.bounding_box()
        column_boxes = [fixed_card_columns.nth(i).bounding_box() for i in range(2)]
        card_boxes = [card.bounding_box() for card in fixed_cards]
        after_box = after_fixed_cards.bounding_box()
        assert row_box is not None
        assert after_box is not None
        first_column_box, second_column_box = column_boxes
        first_card_box, second_card_box = card_boxes
        assert first_column_box is not None
        assert second_column_box is not None
        assert first_card_box is not None
        assert second_card_box is not None
        assert first_column_box["y"] + first_column_box["height"] <= (
            second_column_box["y"] + 1
        )
        assert abs(first_card_box["height"] - 220) < 2
        assert abs(second_card_box["height"] - 220) < 2
        assert second_card_box["y"] + second_card_box["height"] <= (after_box["y"] + 1)

    wait_until(app, outer_column_row_with_fixed_height_cards_stacks)

    # Stretch-height charts keep a usable height when their fixed-height
    # horizontal container stacks and grows to fit its children.
    stretch_container = get_element_by_key(app, "horizontal_stretch_chart")
    stretch_charts = stretch_container.get_by_test_id("stVegaLiteChart")
    stretch_plotly = stretch_container.get_by_test_id("stPlotlyChart")
    expect(stretch_charts).to_have_count(2)
    expect(stretch_plotly).to_be_visible()
    after_stretch = app.get_by_text("After the horizontal stretch chart", exact=True)

    def stretch_charts_keep_height() -> None:
        stretch_box = stretch_charts.nth(0).bounding_box()
        line_box = stretch_charts.nth(1).bounding_box()
        plotly_box = stretch_plotly.bounding_box()
        after_box = after_stretch.bounding_box()
        assert stretch_box is not None
        assert line_box is not None
        assert plotly_box is not None
        assert after_box is not None
        assert stretch_box["height"] > 100
        assert plotly_box["height"] > 100
        assert stretch_box["y"] + stretch_box["height"] <= line_box["y"] + 1
        assert line_box["y"] + line_box["height"] <= plotly_box["y"] + 1
        assert plotly_box["y"] + plotly_box["height"] <= after_box["y"] + 1

    wait_until(app, stretch_charts_keep_height)

    # A stretch ECharts chart in a fixed-height horizontal container keeps its
    # default height in print instead of collapsing to 0px.
    echarts_container = get_element_by_key(app, "horizontal_stretch_echarts")
    stretch_echarts = echarts_container.get_by_test_id("stEChartsChart")
    stretch_echarts_canvas = stretch_echarts.locator("canvas").first
    beside_echarts = echarts_container.get_by_text(
        "Beside the stretch ECharts chart", exact=True
    )
    after_echarts = app.get_by_text(
        "After the horizontal stretch ECharts chart", exact=True
    )
    expect(stretch_echarts).to_be_visible()
    expect(stretch_echarts_canvas).to_be_visible()

    def stretch_echarts_keeps_height() -> None:
        chart_box = stretch_echarts.bounding_box()
        canvas_box = stretch_echarts_canvas.bounding_box()
        beside_box = beside_echarts.bounding_box()
        after_box = after_echarts.bounding_box()
        assert chart_box is not None
        assert canvas_box is not None
        assert beside_box is not None
        assert after_box is not None
        assert chart_box["height"] > 100
        # The canvas follows the printed height instead of spilling past it.
        _assert_inside(stretch_echarts_canvas, stretch_echarts)
        assert canvas_box["y"] + canvas_box["height"] <= (
            chart_box["y"] + chart_box["height"] + 1
        )
        assert chart_box["y"] + chart_box["height"] <= beside_box["y"] + 1
        assert beside_box["y"] + beside_box["height"] <= after_box["y"] + 1

    wait_until(app, stretch_echarts_keeps_height)

    # Page links trim the flex gap on screen. In print they still keep a gap
    # to the next element instead of overlapping it.
    page_links = get_element_by_key(app, "page_links").get_by_test_id("stPageLink")
    expect(page_links).to_have_count(2)
    after_page_links = app.get_by_text("After the page links", exact=True)

    def page_links_keep_a_gap() -> None:
        first_box = page_links.nth(0).bounding_box()
        second_box = page_links.nth(1).bounding_box()
        after_box = after_page_links.bounding_box()
        assert first_box is not None
        assert second_box is not None
        assert after_box is not None
        assert first_box["y"] + first_box["height"] < second_box["y"]
        assert second_box["y"] + second_box["height"] < after_box["y"]

    wait_until(app, page_links_keep_a_gap)

    # A chart in a closed tab or a collapsed expander does not print, so its
    # row stays side by side. A static table stacks its row like a chart.
    hidden_chart_columns = get_element_by_key(app, "hidden_chart_row").get_by_test_id(
        "stColumn"
    )
    expect(hidden_chart_columns).to_have_count(2)
    table_row = get_element_by_key(app, "table_row")
    table = table_row.get_by_test_id("stTable")
    beside_table = table_row.get_by_text("Beside the table", exact=True)
    expect(table).to_be_visible()

    def hidden_charts_and_tables_lay_out() -> None:
        tab_box = hidden_chart_columns.nth(0).bounding_box()
        expander_box = hidden_chart_columns.nth(1).bounding_box()
        table_box = table.bounding_box()
        beside_box = beside_table.bounding_box()
        assert tab_box is not None
        assert expander_box is not None
        assert table_box is not None
        assert beside_box is not None
        assert abs(tab_box["y"] - expander_box["y"]) < 2
        assert expander_box["x"] >= tab_box["x"] + tab_box["width"] - 1
        assert table_box["y"] + table_box["height"] <= beside_box["y"] + 1

    wait_until(app, hidden_charts_and_tables_lay_out)

    # A grid.cell() in a content-height row keeps flex in print. Its chart
    # does not cover the text below it, and the cell does not cover the next
    # element.
    grid_cell = get_element_by_key(app, "grid_cell_chart").get_by_test_id("stGridCell")
    grid_cell_block = grid_cell.first.get_by_test_id("stVerticalBlock")
    grid_cell_chart = grid_cell_block.get_by_test_id("stVegaLiteChart")
    below_grid_chart = grid_cell_block.get_by_text(
        "Below the grid cell chart", exact=True
    )
    after_grid = app.get_by_text("After the grid cell chart", exact=True)
    expect(grid_cell_chart).to_be_visible()
    expect(below_grid_chart).to_be_visible()
    expect(grid_cell_block).to_have_css("display", "flex")

    def grid_cell_chart_does_not_overlap() -> None:
        chart_box = grid_cell_chart.bounding_box()
        below_box = below_grid_chart.bounding_box()
        after_box = after_grid.bounding_box()
        assert chart_box is not None
        assert below_box is not None
        assert after_box is not None
        assert chart_box["height"] > 100
        assert chart_box["y"] + chart_box["height"] <= below_box["y"] + 1
        assert below_box["y"] + below_box["height"] <= after_box["y"] + 1

    wait_until(app, grid_cell_chart_does_not_overlap)

    buttons = get_element_by_key(app, "horizontal_buttons").get_by_test_id("stButton")
    expect(buttons).to_have_count(2)
    first_button = buttons.nth(0).bounding_box()
    second_button = buttons.nth(1).bounding_box()
    assert first_button is not None
    assert second_button is not None
    assert abs(first_button["y"] - second_button["y"]) < 2
    assert second_button["x"] >= first_button["x"] + first_button["width"] - 1

    end_browser_print(app)
