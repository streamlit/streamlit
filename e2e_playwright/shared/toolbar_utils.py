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

from __future__ import annotations

from typing import TYPE_CHECKING

from playwright.sync_api import Locator, Page, expect

from e2e_playwright.shared.react18_utils import (
    take_stable_snapshot,
)

if TYPE_CHECKING:
    from e2e_playwright.conftest import ImageCompareFunction

# Keep in sync with frontend/lib/src/components/core/Portal/constants.ts
FLOATING_OVERLAY_PORTAL_ID = "stFloatingOverlayPortal"


def get_element_toolbar(app: Page, widget_element: Locator) -> Locator:
    """Return the toolbar for an element.

    Floating toolbars are descendants of the element. Beside toolbars inside
    cards are portaled to ``#stFloatingOverlayPortal`` and linked to the
    in-tree anchor via ``data-st-toolbar-id``. Callers must hover or lock the
    element first so the bar is revealed (computed opacity 1).

    Playwright's ``:visible`` treats ``opacity: 0`` as visible, so the portal
    path waits for the matching bar's computed opacity to become ``1`` rather
    than relying on ``:visible``.
    """
    in_tree = widget_element.get_by_test_id("stElementToolbar")
    anchor = widget_element.get_by_test_id("stElementToolbarAnchor")

    # Wait for either mode before branching. A bare ``count()`` races React
    # attaching the in-tree toolbar or beside anchor.
    expect(
        widget_element.locator(
            '[data-testid="stElementToolbar"], [data-testid="stElementToolbarAnchor"]'
        )
    ).not_to_have_count(0)

    if in_tree.count() > 0:
        return in_tree

    expect(anchor.first).to_be_attached()
    toolbar_id = anchor.first.get_attribute("data-st-toolbar-id")
    assert toolbar_id, "beside toolbar anchor is missing data-st-toolbar-id"

    portaled = app.locator(
        f"#{FLOATING_OVERLAY_PORTAL_ID} "
        f"[data-testid='stElementToolbar'][data-st-toolbar-id='{toolbar_id}']"
    )
    expect(portaled).to_have_count(1)
    expect(portaled).to_have_css("opacity", "1")
    return portaled


def assert_fullscreen_toolbar_button_interactions(
    app: Page,
    assert_snapshot: ImageCompareFunction,
    widget_test_id: str,
    filename_prefix: str = "",
    nth: int = 0,
    pixel_threshold: float = 0.05,
    fullscreen_wrapper_nth: int | None = None,
) -> None:
    """
    Shared test function to assert that clicking on fullscreen toolbar button
    expands the map into fullscreen.
    """

    widget_element = app.get_by_test_id(widget_test_id).nth(nth)
    if fullscreen_wrapper_nth is not None:
        fullscreen_wrapper = app.get_by_test_id("stFullScreenFrame").nth(
            fullscreen_wrapper_nth
        )
    else:
        fullscreen_wrapper = app.get_by_test_id("stFullScreenFrame").nth(nth)

    # Activate toolbar (reveals a floating or portaled beside bar):
    widget_element.hover()
    widget_toolbar = get_element_toolbar(app, widget_element)
    # In-tree bars stay attached at opacity 0, so check opacity to confirm the
    # hover actually revealed the bar.
    expect(widget_toolbar).to_have_css("opacity", "1")

    fullscreen_toolbar_button = widget_toolbar.get_by_test_id(
        "stElementToolbarButton"
    ).last

    # Click on expand to fullscreen button:
    fullscreen_toolbar_button.click()

    # Fullscreen keeps the same toolbar (portaled beside bars stay mounted;
    # overlay bars remain in-tree on the expanded frame).
    widget_toolbar = get_element_toolbar(app, fullscreen_wrapper)

    # Make sure that the button shows the close fullscreen button
    expect(
        widget_toolbar.get_by_role("button", name="Close fullscreen")
    ).to_be_visible()

    # Check that it is visible
    take_stable_snapshot(
        app,
        app,
        assert_snapshot=assert_snapshot,
        name=f"{filename_prefix if filename_prefix != '' else widget_test_id}-fullscreen_expanded",
        pixel_threshold=pixel_threshold,
    )

    # Click again on fullscreen button to close fullscreen mode:
    fullscreen_toolbar_button = widget_toolbar.get_by_test_id(
        "stElementToolbarButton"
    ).last
    fullscreen_toolbar_button.click()

    widget_element.hover()
    widget_toolbar = get_element_toolbar(app, widget_element)

    # Make sure that the button shows the open fullscreen button
    expect(widget_toolbar.get_by_role("button", name="Fullscreen")).to_be_visible()

    take_stable_snapshot(
        app,
        fullscreen_wrapper,
        assert_snapshot=assert_snapshot,
        name=f"{filename_prefix if filename_prefix != '' else widget_test_id}-fullscreen_collapsed",
        pixel_threshold=pixel_threshold,
    )
