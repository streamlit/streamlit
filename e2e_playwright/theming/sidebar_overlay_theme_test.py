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

import os

import pytest
from playwright.sync_api import Page, expect

# Light sidebar text on a dark sidebar, on a light page with dark text.
SIDEBAR_BACKGROUND_COLOR_RGB = "rgb(30, 30, 46)"
SIDEBAR_TEXT_COLOR_RGB = "rgb(245, 224, 220)"


@pytest.fixture(scope="module")
@pytest.mark.early
def configure_sidebar_theme():
    os.environ["STREAMLIT_THEME_BASE"] = "light"
    os.environ["STREAMLIT_THEME_SIDEBAR_BACKGROUND_COLOR"] = "#1e1e2e"
    os.environ["STREAMLIT_THEME_SIDEBAR_SECONDARY_BACKGROUND_COLOR"] = "#313244"
    os.environ["STREAMLIT_THEME_SIDEBAR_TEXT_COLOR"] = "#f5e0dc"
    yield
    del os.environ["STREAMLIT_THEME_BASE"]
    del os.environ["STREAMLIT_THEME_SIDEBAR_BACKGROUND_COLOR"]
    del os.environ["STREAMLIT_THEME_SIDEBAR_SECONDARY_BACKGROUND_COLOR"]
    del os.environ["STREAMLIT_THEME_SIDEBAR_TEXT_COLOR"]


@pytest.mark.usefixtures("configure_sidebar_theme")
def test_sidebar_popover_uses_sidebar_text_color(app: Page):
    """A sidebar popover body renders in a portal outside the sidebar, but uses
    the sidebar theme's text color, matching its sidebar background.
    """
    sidebar = app.get_by_test_id("stSidebar")
    sidebar.get_by_role("button", name="Sidebar popover").click()

    body = app.get_by_test_id("stPopoverBody")
    text = body.get_by_text("Markdown inside the sidebar popover")
    expect(text).to_be_visible()

    expect(body).to_have_css("background-color", SIDEBAR_BACKGROUND_COLOR_RGB)
    expect(text).to_have_css("color", SIDEBAR_TEXT_COLOR_RGB)
    expect(app.get_by_test_id("stMain").get_by_text("Main area text")).not_to_have_css(
        "color", SIDEBAR_TEXT_COLOR_RGB
    )


@pytest.mark.usefixtures("configure_sidebar_theme")
def test_sidebar_date_calendar_uses_sidebar_text_color(app: Page):
    """A sidebar date calendar renders in a portal, but its days use the sidebar
    theme's text color.
    """
    date_input = app.get_by_test_id("stSidebar").get_by_test_id("stDateInput")
    date_input.get_by_role("spinbutton").first.click()

    calendar = app.get_by_test_id("stDateInputCalendar")
    day = calendar.get_by_text("15", exact=True)
    expect(day).to_be_visible()
    expect(calendar).to_have_css("color", SIDEBAR_TEXT_COLOR_RGB)
    expect(day).to_have_css("color", SIDEBAR_TEXT_COLOR_RGB)
