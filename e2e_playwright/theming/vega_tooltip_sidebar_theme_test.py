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

"""Vega-Lite charts share one tooltip element, so it must use the theme of the hovered chart."""

import os

import pytest
from playwright.sync_api import Page, expect

from e2e_playwright.shared.react18_utils import wait_for_react_stability
from e2e_playwright.shared.vega_utils import get_vega_graphics_document

MAIN_TEXT_COLOR = "#a0b0c0"
SIDEBAR_TEXT_COLOR = "#102030"


@pytest.fixture(scope="module")
@pytest.mark.early
def configure_sidebar_text_color():
    """Give the sidebar a text color that differs from the main area."""
    os.environ["STREAMLIT_THEME_TEXT_COLOR"] = MAIN_TEXT_COLOR
    os.environ["STREAMLIT_THEME_SIDEBAR_TEXT_COLOR"] = SIDEBAR_TEXT_COLOR
    yield
    del os.environ["STREAMLIT_THEME_TEXT_COLOR"]
    del os.environ["STREAMLIT_THEME_SIDEBAR_TEXT_COLOR"]


def _hover_chart_center(app: Page, container_test_id: str) -> None:
    chart = app.get_by_test_id(container_test_id).get_by_test_id("stVegaLiteChart")
    graphics_document = get_vega_graphics_document(chart)
    expect(graphics_document).to_be_visible()
    wait_for_react_stability(app)
    expect(graphics_document).to_be_visible()
    box = graphics_document.bounding_box()
    assert box is not None
    graphics_document.hover(
        position={"x": box["width"] / 2, "y": box["height"] / 2}, force=True
    )


@pytest.mark.usefixtures("configure_sidebar_text_color")
def test_tooltip_uses_theme_of_hovered_chart(app: Page):
    """The tooltip follows the theme of the chart under the pointer."""
    tooltip = app.locator("#vg-tooltip-element")

    _hover_chart_center(app, "stSidebar")
    expect(tooltip).to_be_visible()
    expect(tooltip).to_have_css("color", "rgb(16, 32, 48)")

    _hover_chart_center(app, "stMain")
    expect(tooltip).to_be_visible()
    expect(tooltip).to_have_css("color", "rgb(160, 176, 192)")

    _hover_chart_center(app, "stSidebar")
    expect(tooltip).to_be_visible()
    expect(tooltip).to_have_css("color", "rgb(16, 32, 48)")
