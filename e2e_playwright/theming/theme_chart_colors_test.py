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

"""E2E coverage for chart color theming across theme sections.

Uses a single module-scoped early fixture so light/dark/sidebar env config is
applied before the shared app server starts (mixing multiple early fixtures in
one module is unsafe under xdist).
"""

import json
import os
import re

import pytest
from playwright.sync_api import Locator, Page, expect

from e2e_playwright.conftest import ImageCompareFunction
from e2e_playwright.shared.app_utils import (
    expand_sidebar,
    expect_no_skeletons,
    reset_hovering,
)
from e2e_playwright.shared.vega_utils import get_vega_graphics_document

LIGHT_TEXT_COLOR = "#d6246e"
# Plotly draws the faded text color as an opaque `fill` plus `fill-opacity`, so
# the computed fill is the plain RGB of LIGHT_TEXT_COLOR.
LIGHT_TEXT_COLOR_RGB = "rgb(214, 36, 110)"


@pytest.fixture(scope="module")
@pytest.mark.early
def configure_section_chart_colors():
    """Configure distinct chart colors for light, dark, and sidebar sections."""
    os.environ["STREAMLIT_THEME_PRIMARY_COLOR"] = "#1a6ce7"
    # Custom text colors; chart text and lines derive from them.
    os.environ["STREAMLIT_THEME_LIGHT_TEXT_COLOR"] = LIGHT_TEXT_COLOR
    os.environ["STREAMLIT_THEME_DARK_TEXT_COLOR"] = "#7dd3fc"

    os.environ["STREAMLIT_THEME_LIGHT_CHART_CATEGORICAL_COLORS"] = json.dumps(
        [
            "#0077bb",
            "#33bbee",
            "#009988",
            "#ee7733",
            "#cc3311",
            "#ee3377",
            "#bbbbbb",
            "#000000",
            "#0077bb",
            "#33bbee",
        ]
    )
    os.environ["STREAMLIT_THEME_LIGHT_CHART_SEQUENTIAL_COLORS"] = json.dumps(
        [
            "#f7fbff",
            "#deebf7",
            "#c6dbef",
            "#9ecae1",
            "#6baed6",
            "#4292c6",
            "#2171b5",
            "#08519c",
            "#08306b",
            "#041c3a",
        ]
    )
    os.environ["STREAMLIT_THEME_LIGHT_CHART_DIVERGING_COLORS"] = json.dumps(
        [
            "#b2182b",
            "#d6604d",
            "#f4a582",
            "#fddbc7",
            "#f7f7f7",
            "#d1e5f0",
            "#92c5de",
            "#4393c3",
            "#2166ac",
            "#053061",
        ]
    )

    os.environ["STREAMLIT_THEME_DARK_CHART_CATEGORICAL_COLORS"] = json.dumps(
        [
            "#ffd700",
            "#ff7f00",
            "#ff1493",
            "#00fa9a",
            "#00bfff",
            "#da70d6",
            "#ffa07a",
            "#7fffd4",
            "#ffd700",
            "#ff7f00",
        ]
    )
    os.environ["STREAMLIT_THEME_DARK_CHART_SEQUENTIAL_COLORS"] = json.dumps(
        [
            "#ffffcc",
            "#ffeda0",
            "#fed976",
            "#feb24c",
            "#fd8d3c",
            "#fc4e2a",
            "#e31a1c",
            "#bd0026",
            "#800026",
            "#4d0014",
        ]
    )
    os.environ["STREAMLIT_THEME_DARK_CHART_DIVERGING_COLORS"] = json.dumps(
        [
            "#00ffff",
            "#66ffff",
            "#99ffff",
            "#ccffff",
            "#ffffff",
            "#ffccff",
            "#ff99ff",
            "#ff66ff",
            "#ff00ff",
            "#990099",
        ]
    )

    os.environ["STREAMLIT_THEME_SIDEBAR_CHART_CATEGORICAL_COLORS"] = json.dumps(
        [
            "#e41a1c",
            "#377eb8",
            "#4daf4a",
            "#984ea3",
            "#ff7f00",
            "#ffff33",
            "#a65628",
            "#f781bf",
            "#e41a1c",
            "#377eb8",
        ]
    )
    os.environ["STREAMLIT_THEME_SIDEBAR_CHART_SEQUENTIAL_COLORS"] = json.dumps(
        [
            "#f7fcf5",
            "#e5f5e0",
            "#c7e9c0",
            "#a1d99b",
            "#74c476",
            "#41ab5d",
            "#238b45",
            "#006d2c",
            "#00441b",
            "#002910",
        ]
    )
    os.environ["STREAMLIT_THEME_SIDEBAR_CHART_DIVERGING_COLORS"] = json.dumps(
        [
            "#7f3b08",
            "#b35806",
            "#e08214",
            "#fdb863",
            "#fee0b6",
            "#d8daeb",
            "#b2abd2",
            "#8073ac",
            "#542788",
            "#2d004b",
        ]
    )
    yield
    del os.environ["STREAMLIT_THEME_PRIMARY_COLOR"]
    del os.environ["STREAMLIT_THEME_LIGHT_TEXT_COLOR"]
    del os.environ["STREAMLIT_THEME_DARK_TEXT_COLOR"]
    del os.environ["STREAMLIT_THEME_LIGHT_CHART_CATEGORICAL_COLORS"]
    del os.environ["STREAMLIT_THEME_LIGHT_CHART_SEQUENTIAL_COLORS"]
    del os.environ["STREAMLIT_THEME_LIGHT_CHART_DIVERGING_COLORS"]
    del os.environ["STREAMLIT_THEME_DARK_CHART_CATEGORICAL_COLORS"]
    del os.environ["STREAMLIT_THEME_DARK_CHART_SEQUENTIAL_COLORS"]
    del os.environ["STREAMLIT_THEME_DARK_CHART_DIVERGING_COLORS"]
    del os.environ["STREAMLIT_THEME_SIDEBAR_CHART_CATEGORICAL_COLORS"]
    del os.environ["STREAMLIT_THEME_SIDEBAR_CHART_SEQUENTIAL_COLORS"]
    del os.environ["STREAMLIT_THEME_SIDEBAR_CHART_DIVERGING_COLORS"]


def _prepare_chart_page(app: Page) -> None:
    app.set_viewport_size({"width": 1280, "height": 1000})
    expect_no_skeletons(app, timeout=25000)
    reset_hovering(app)


def _select_theme(app: Page, theme_name: str) -> None:
    """Select Light or Dark from the main menu theme radios.

    After selecting, the page is reloaded so that Plotly charts re-resolve
    placeholder colors against the newly active theme.
    """
    app.get_by_test_id("stMainMenu").click()
    menu = app.get_by_role("menu", name="Main menu")
    menu.get_by_role("menuitemradio", name=theme_name).click()
    app.keyboard.press("Escape")
    expect(app.get_by_test_id("stMainMenuPopover")).not_to_be_visible()
    # Reload so Plotly charts re-resolve placeholders with the new theme.
    app.reload()
    expect_no_skeletons(app, timeout=25000)
    # Allow chart libraries / fonts to settle before snapshotting.
    app.wait_for_timeout(10000)


@pytest.mark.usefixtures("configure_section_chart_colors")
def test_light_section_chart_colors(app: Page, assert_snapshot: ImageCompareFunction):
    """[theme.light] categorical/sequential/diverging colors apply in light mode."""
    _prepare_chart_page(app)
    _select_theme(app, "Light")

    # Tick labels use the custom textColor at 70% opacity.
    tick_label = app.locator(".js-plotly-plot .xtick text").first
    expect(tick_label).to_have_css("fill", LIGHT_TEXT_COLOR_RGB)
    expect(tick_label).to_have_css("fill-opacity", "0.7")

    assert_snapshot(
        app, name="custom_chart_colors-light_section", image_threshold=0.0003
    )


@pytest.mark.usefixtures("configure_section_chart_colors")
def test_dark_section_chart_colors(app: Page, assert_snapshot: ImageCompareFunction):
    """[theme.dark] categorical/sequential/diverging colors apply in dark mode."""
    _prepare_chart_page(app)
    _select_theme(app, "Dark")
    assert_snapshot(
        app, name="custom_chart_colors-dark_section", image_threshold=0.0003
    )


@pytest.mark.usefixtures("configure_section_chart_colors")
def test_sidebar_section_chart_colors(app: Page, assert_snapshot: ImageCompareFunction):
    """[theme.sidebar] categorical/sequential/diverging colors apply to sidebar charts."""
    _prepare_chart_page(app)
    _select_theme(app, "Light")

    expand_sidebar(app)
    sidebar_content = app.get_by_test_id("stSidebarContent")
    expect(sidebar_content).to_be_visible()
    expect_no_skeletons(sidebar_content, timeout=25000)
    app.wait_for_timeout(2000)

    assert_snapshot(
        sidebar_content,
        name="custom_chart_colors-sidebar_section",
        image_threshold=0.01,
    )


def _expected_tooltip_background(chart: Locator) -> str:
    """Return the tooltip background expected for a chart.

    That is the background of the chart's nearest painted ancestor at the 95%
    opacity set in `StyledVegaLiteChartTooltips`.
    """
    background = chart.evaluate(
        """el => {
            for (; el; el = el.parentElement) {
                const color = getComputedStyle(el).backgroundColor
                if (color !== "rgba(0, 0, 0, 0)") return color
            }
            return "rgba(0, 0, 0, 0)"
        }"""
    )
    red, green, blue = re.findall(r"\d+", background)[:3]
    return f"rgba({red}, {green}, {blue}, 0.95)"


@pytest.mark.usefixtures("configure_section_chart_colors")
def test_tooltip_follows_hovered_chart_theme(app: Page):
    """The shared Vega tooltip uses the theme of the chart under the pointer.

    The sidebar and the main area have different surface colors, so a tooltip
    styled from the wrong chart has the wrong background.
    """
    _prepare_chart_page(app)
    expand_sidebar(app)

    sidebar_chart = (
        app.get_by_test_id("stSidebar").get_by_test_id("stVegaLiteChart").first
    )
    main_chart = app.get_by_test_id("stMain").get_by_test_id("stVegaLiteChart").first
    expect(sidebar_chart).to_be_visible()
    expect(main_chart).to_be_visible()

    sidebar_background = _expected_tooltip_background(sidebar_chart)
    main_background = _expected_tooltip_background(main_chart)
    assert sidebar_background != main_background

    tooltip = app.locator("#vg-tooltip-element")
    expect(tooltip).not_to_be_visible()
    for chart, background in (
        (sidebar_chart, sidebar_background),
        (main_chart, main_background),
        (sidebar_chart, sidebar_background),
    ):
        graphics = get_vega_graphics_document(chart)
        graphics.hover(position={"x": 100, "y": 100}, force=True)
        # Firefox can drop the first move onto a chart while its hover toolbar
        # appears, so move again to make Vega report the hovered mark.
        graphics.hover(position={"x": 102, "y": 102}, force=True)
        expect(tooltip).to_be_visible()
        expect(tooltip).to_have_css("background-color", background)


@pytest.mark.usefixtures("configure_section_chart_colors")
def test_tooltip_follows_hovered_metric_sparkline_theme(app: Page):
    """`st.metric` sparklines style the shared Vega tooltip from their own theme."""
    _prepare_chart_page(app)
    expand_sidebar(app)
    app.get_by_test_id("stSidebarNav").get_by_text("Page 2").click()

    sidebar_chart = app.get_by_test_id("stSidebar").get_by_test_id("stMetricChart")
    main_chart = app.get_by_test_id("stMain").get_by_test_id("stMetricChart")
    expect(sidebar_chart).to_be_visible()
    expect(main_chart).to_be_visible()

    sidebar_background = _expected_tooltip_background(sidebar_chart)
    main_background = _expected_tooltip_background(main_chart)
    assert sidebar_background != main_background

    tooltip = app.locator("#vg-tooltip-element")
    expect(tooltip).not_to_be_visible()
    for chart, background in (
        (sidebar_chart, sidebar_background),
        (main_chart, main_background),
        (sidebar_chart, sidebar_background),
    ):
        graphics = get_vega_graphics_document(chart)
        graphics.hover(force=True)
        # Move away and back so Vega receives a pointer move over the line and
        # shows the tooltip for the nearest point.
        graphics.hover(position={"x": 5, "y": 5}, force=True)
        graphics.hover(force=True)
        expect(tooltip).to_be_visible()
        expect(tooltip).to_have_css("background-color", background)
