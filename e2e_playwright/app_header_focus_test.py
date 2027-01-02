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

import re
from collections.abc import Callable

from playwright.sync_api import FloatRect, Locator, Page, expect

from e2e_playwright.conftest import wait_until

# Bounding boxes can land on fractional pixels.
SUBPIXEL_TOLERANCE = 1


def _box(locator: Locator) -> FloatRect:
    box = locator.bounding_box()
    assert box is not None
    return box


def _header_bottom(app: Page) -> float:
    box = _box(app.get_by_test_id("stHeader"))
    return box["y"] + box["height"]


def _is_below(locator: Locator, y: float) -> Callable[[], bool]:
    return lambda: _box(locator)["y"] >= y - SUBPIXEL_TOLERANCE


def test_shift_tab_keeps_focused_widget_below_header(app: Page):
    """Moving focus backwards never leaves a widget under the app header."""
    header_bottom = _header_bottom(app)

    start = app.get_by_role("button", name="Button 35", exact=True)
    start.focus()
    expect(start).to_be_in_viewport(ratio=1)

    for i in range(34, -1, -1):
        app.keyboard.press("Shift+Tab")
        button = app.get_by_role("button", name=f"Button {i}", exact=True)
        expect(button).to_be_focused()
        wait_until(app, _is_below(button, header_bottom))


def test_heading_anchor_scrolls_directly_below_header(app: Page):
    """Heading anchor links land directly below the header."""
    header_bottom = _header_bottom(app)
    heading = app.locator("h2#target-heading")

    heading.hover()
    heading.get_by_role("link", name="Link to heading").click()

    expect(app).to_have_url(re.compile(r".*#target-heading$"))
    wait_until(
        app,
        lambda: abs(_box(heading)["y"] - header_bottom) <= SUBPIXEL_TOLERANCE,
    )
