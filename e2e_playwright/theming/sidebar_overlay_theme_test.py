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

import pytest
from playwright.sync_api import Page, expect

from e2e_playwright.shared.app_utils import get_date_input

# Computed colors of the dark sidebar theme set in app_server_extra_env. The
# page keeps the light base theme, so its text color differs.
SIDEBAR_BACKGROUND_COLOR_RGB = "rgb(30, 30, 46)"
SIDEBAR_SECONDARY_BACKGROUND_COLOR_RGB = "rgb(49, 50, 68)"
SIDEBAR_TEXT_COLOR_RGB = "rgb(245, 224, 220)"


@pytest.fixture(scope="module")
def app_server_extra_env() -> dict[str, str]:
    return {
        "STREAMLIT_THEME_BASE": "light",
        "STREAMLIT_THEME_SIDEBAR_BACKGROUND_COLOR": "#1e1e2e",
        "STREAMLIT_THEME_SIDEBAR_SECONDARY_BACKGROUND_COLOR": "#313244",
        "STREAMLIT_THEME_SIDEBAR_TEXT_COLOR": "#f5e0dc",
    }


def test_sidebar_overlays_use_sidebar_text_color(app: Page):
    """Verify sidebar overlays use sidebar colors without recoloring the main area."""
    sidebar = app.get_by_test_id("stSidebar")
    expect(app.get_by_test_id("stMain").get_by_text("Main area text")).not_to_have_css(
        "color", SIDEBAR_TEXT_COLOR_RGB
    )

    sidebar.get_by_role("button", name="Sidebar popover").click()
    body = app.get_by_test_id("stPopoverBody")
    text = body.get_by_text("Markdown inside the sidebar popover")
    expect(text).to_be_visible()
    expect(body).to_have_css("background-color", SIDEBAR_BACKGROUND_COLOR_RGB)
    expect(text).to_have_css("color", SIDEBAR_TEXT_COLOR_RGB)

    app.keyboard.press("Escape")
    expect(body).not_to_be_visible()

    sidebar.get_by_role("button", name="Sidebar menu").click()
    menu = app.get_by_test_id("stMenuButtonBody")
    option = menu.get_by_text("Alpha option")
    expect(option).to_be_visible()
    expect(option).to_have_css("color", SIDEBAR_TEXT_COLOR_RGB)

    app.keyboard.press("Escape")
    expect(menu).not_to_be_visible()

    get_date_input(app, "Sidebar date").get_by_role(
        "button", name="Choose date"
    ).click()
    calendar = app.get_by_test_id("stDateInputCalendar")
    # An unselected day, so its color comes from the calendar's text color.
    day = calendar.get_by_text("15", exact=True)
    expect(day).to_be_visible()
    expect(calendar).to_have_css(
        "background-color", SIDEBAR_SECONDARY_BACKGROUND_COLOR_RGB
    )
    expect(calendar).to_have_css("color", SIDEBAR_TEXT_COLOR_RGB)
    expect(day).to_have_css("color", SIDEBAR_TEXT_COLOR_RGB)
