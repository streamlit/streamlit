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


from collections.abc import Callable
from typing import Any

import pytest
from playwright.sync_api import FloatRect, Locator, Page, expect

from e2e_playwright.conftest import wait_until

# Bounding boxes can land on fractional pixels.
SUBPIXEL_TOLERANCE = 1

BUTTON_COUNT = 40


def _box(locator: Locator) -> FloatRect:
    box = locator.bounding_box()
    assert box is not None
    return box


def _is_above_bottom(page: Page, locator: Locator) -> Callable[[], bool]:
    # Re-read the bottom container each time: its height can change.
    def check() -> bool:
        box = _box(locator)
        bottom = _box(page.get_by_test_id("stBottom"))
        return box["y"] + box["height"] <= bottom["y"] + SUBPIXEL_TOLERANCE

    return check


def _tab_through_buttons_above_bottom(page: Page) -> None:
    """Tab forward through all buttons, checking each stops above stBottom."""
    start = page.get_by_role("button", name="Button 0", exact=True)
    start.focus()

    for i in range(1, BUTTON_COUNT):
        page.keyboard.press("Tab")
        button = page.get_by_role("button", name=f"Button {i}", exact=True)
        expect(button).to_be_focused()
        wait_until(page, _is_above_bottom(page, button))


@pytest.mark.parametrize(
    "app_with_query_params",
    [{"layout": "auto"}, {"layout": "bottom"}],
    ids=["auto_positioned_chat_input", "chat_input_in_st_bottom"],
    indirect=True,
)
def test_tab_keeps_focused_widget_above_bottom_container(
    app_with_query_params: tuple[Page, dict[str, Any]],
):
    """Moving focus forward never leaves a widget under the bottom container."""
    page, _ = app_with_query_params
    _tab_through_buttons_above_bottom(page)


@pytest.mark.parametrize(
    "app_with_query_params",
    [{"layout": "auto"}, {"layout": "bottom"}],
    ids=["auto_positioned_chat_input", "chat_input_in_st_bottom"],
    indirect=True,
)
def test_tab_clears_grown_bottom_container(
    app_with_query_params: tuple[Page, dict[str, Any]],
):
    """The margin follows the bottom container when the chat input grows."""
    page, _ = app_with_query_params
    bottom = page.get_by_test_id("stBottom")
    initial_height = _box(bottom)["height"]

    chat_input = page.get_by_test_id("stChatInputTextArea")
    chat_input.focus()
    for _ in range(4):
        chat_input.press("Shift+Enter")
    wait_until(page, lambda: _box(bottom)["height"] > initial_height)

    _tab_through_buttons_above_bottom(page)
