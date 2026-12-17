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

import itertools
import re
from typing import TYPE_CHECKING

from playwright.sync_api import Locator, Page, Response, expect

from e2e_playwright.conftest import ImageCompareFunction, wait_until
from e2e_playwright.shared.app_utils import (
    get_element_by_key,
    get_expander,
    goto_app,
    is_child_bounding_box_inside_parent,
    reset_hovering,
)

if TYPE_CHECKING:
    from playwright.sync_api import ConsoleMessage

# pdf.js can take a while to start its worker and render the first page,
# especially in parallel CI runs.
PDF_RENDER_TIMEOUT_MS = 15000


def _get_viewer(app: Page, key: str) -> Locator:
    return get_element_by_key(app, key).get_by_test_id("stPdf")


def _get_page_canvas(viewer: Locator) -> Locator:
    return viewer.locator('[data-page-number="1"] canvas')


def _get_zoom_controls(viewer: Locator) -> Locator:
    """Return the container of the zoom buttons, which carries their opacity."""
    return viewer.get_by_test_id("stPdfZoomControls")


def _expect_page_rendered(viewer: Locator) -> None:
    """Wait until pdf.js has drawn the first page.

    react-pdf keeps the canvas hidden until the page has finished rendering.
    """
    expect(_get_page_canvas(viewer)).to_be_visible(timeout=PDF_RENDER_TIMEOUT_MS)
    expect(viewer.get_by_test_id("stPdfLoading")).not_to_be_attached()
    expect(viewer.get_by_text(re.compile(r"^Loading page"))).to_have_count(0)


def _get_width(locator: Locator) -> float:
    box = locator.bounding_box()
    assert box is not None
    return box["width"]


def _get_height(locator: Locator) -> float:
    box = locator.bounding_box()
    assert box is not None
    return box["height"]


def _get_vertical_overflow(locator: Locator) -> int:
    """Return how far the content of `locator` overflows it vertically, in px."""
    return int(locator.evaluate("el => el.scrollHeight - el.clientHeight"))


def test_pdf_renders_document(
    themed_app: Page, assert_snapshot: ImageCompareFunction
) -> None:
    """Test that st.pdf renders a document from a path with an accessible name."""
    # `key` adds the `st-key-pdf_path` class to the element container.
    expect(get_element_by_key(themed_app, "pdf_path")).to_have_count(1)
    viewer = _get_viewer(themed_app, "pdf_path")
    _expect_page_rendered(viewer)

    # `alt` names the viewer as a region.
    expect(viewer).to_have_attribute("role", "region")
    expect(viewer).to_have_accessible_name("Sample PDF document")
    expect(themed_app.get_by_role("region", name="Sample PDF document")).to_be_visible()

    # A viewer without `alt` gets neither a role nor a name.
    unnamed_viewer = _get_viewer(themed_app, "pdf_bytes")
    expect(unnamed_viewer).to_be_visible()
    expect(unnamed_viewer).not_to_have_attribute("role", re.compile(r".*"))
    expect(unnamed_viewer).not_to_have_attribute("aria-label", re.compile(r".*"))
    expect(unnamed_viewer).to_have_accessible_name("")

    # Snapshot with the zoom controls hidden (they only show while hovered).
    reset_hovering(themed_app)
    expect(_get_zoom_controls(viewer)).to_have_css("opacity", "0")
    assert_snapshot(viewer, name="st_pdf-default")


def test_pdf_inputs_and_errors(app: Page) -> None:
    """Test that bytes and binary streams render and invalid bytes show an error."""
    for key in ("pdf_bytes", "pdf_bytesio", "pdf_file"):
        _expect_page_rendered(_get_viewer(app, key))

    invalid_viewer = _get_viewer(app, "pdf_invalid")
    error = invalid_viewer.get_by_test_id("stPdfError")
    expect(error).to_be_visible(timeout=PDF_RENDER_TIMEOUT_MS)
    expect(error).to_contain_text("Invalid PDF file")
    # A failed document has no pages and no zoom controls.
    expect(invalid_viewer.get_by_test_id("stPdfLoading")).not_to_be_attached()
    expect(invalid_viewer.locator("canvas")).to_have_count(0)
    expect(invalid_viewer.get_by_role("button", name="Zoom in")).to_have_count(0)


def test_pdf_heights(app: Page) -> None:
    """Test fixed pixel heights and `height="stretch"` in a fixed-height parent."""
    fixed_viewer = _get_viewer(app, "pdf_bytes")
    _expect_page_rendered(fixed_viewer)
    assert abs(_get_height(fixed_viewer) - 250) <= 1
    # The page is taller than the viewer, so the viewer scrolls internally.
    fixed_content = fixed_viewer.get_by_test_id("stPdfContent")
    assert _get_vertical_overflow(fixed_content) > 0

    stretch_parent = get_element_by_key(app, "stretch_parent")
    stretch_viewer = _get_viewer(app, "pdf_stretch")
    stretch_viewer.scroll_into_view_if_needed()
    _expect_page_rendered(stretch_viewer)

    # The viewer fills the 450px parent, less its padding, and stays inside it.
    parent_height = _get_height(stretch_parent)
    assert abs(parent_height - 450) <= 1
    assert _get_height(stretch_viewer) > parent_height * 0.8
    assert is_child_bounding_box_inside_parent(stretch_viewer, stretch_parent)

    # The document scrolls inside the viewer, not the parent.
    stretch_content = stretch_viewer.get_by_test_id("stPdfContent")
    assert _get_vertical_overflow(stretch_content) > 0
    assert _get_vertical_overflow(stretch_parent) == 0


def test_pdf_zoom_controls(app: Page, browser_name: str) -> None:
    """Test that hovering shows the zoom controls and that zooming resizes pages."""
    viewer = _get_viewer(app, "pdf_path")
    _expect_page_rendered(viewer)
    canvas = _get_page_canvas(viewer)
    zoom_controls = _get_zoom_controls(viewer)
    zoom_in = viewer.get_by_role("button", name="Zoom in")
    zoom_out = viewer.get_by_role("button", name="Zoom out")

    # Hidden controls are transparent until the pointer enters the viewer.
    reset_hovering(app)
    expect(zoom_controls).to_have_css("opacity", "0")
    viewer.hover()
    expect(zoom_controls).to_have_css("opacity", "1")

    initial_width = _get_width(canvas)
    zoom_in.click()
    wait_until(app, lambda: _get_width(canvas) > initial_width * 1.2)
    expect(canvas).to_be_visible()

    # Zoom out from 125% to the 50% minimum.
    for _ in range(3):
        expect(zoom_out).to_be_enabled()
        zoom_out.click()
    expect(zoom_out).to_be_disabled()
    expect(zoom_in).to_be_enabled()
    wait_until(app, lambda: _get_width(canvas) < initial_width * 0.6)

    # A clicked button keeps focus in most browsers, but only keyboard focus
    # keeps the controls showing once the pointer leaves.
    reset_hovering(app)
    expect(zoom_controls).to_have_css("opacity", "0")
    # WebKit doesn't move focus to buttons with Tab.
    if browser_name != "webkit":
        zoom_in.focus()
        app.keyboard.press("Shift+Tab")
        app.keyboard.press("Tab")
        expect(zoom_in).to_be_focused()
        expect(zoom_controls).to_have_css("opacity", "1")


def _are_rendered_pages_evenly_spaced(viewer: Locator) -> bool:
    """Return whether the rendered pages follow each other with equal gaps.

    Pages placed by a wrong height estimate overlap or leave uneven gaps.
    """
    # Read all pages at once: the virtualizer unmounts pages while scrolling.
    edges: list[list[float]] = viewer.evaluate(
        """el => [...el.querySelectorAll("[data-page-number]")].map(page => {
            const rect = page.getBoundingClientRect()
            return [rect.top, rect.bottom]
        })"""
    )
    tops_and_bottoms = sorted((top, bottom) for top, bottom in edges)
    gaps = [
        next_top - bottom
        for (_, bottom), (next_top, _) in itertools.pairwise(tops_and_bottoms)
    ]
    return len(gaps) > 1 and min(gaps) >= 0 and max(gaps) - min(gaps) <= 1


def test_pdf_scrolls_to_later_pages(app: Page) -> None:
    """Test that a long document with mixed page sizes renders its later pages.

    The pages alternate between landscape and portrait, so the viewer has to
    measure each page to place the next one, also after zooming.
    """
    viewer = _get_viewer(app, "pdf_multi_page")
    viewer.scroll_into_view_if_needed()
    _expect_page_rendered(viewer)
    content = viewer.get_by_test_id("stPdfContent")
    last_page_canvas = viewer.locator('[data-page-number="12"] canvas')

    # Only the pages around the visible ones are rendered.
    expect(last_page_canvas).not_to_be_attached()

    def is_last_page_rendered_at_end() -> bool:
        content.evaluate("el => { el.scrollTop = el.scrollHeight }")
        return last_page_canvas.is_visible()

    wait_until(app, is_last_page_rendered_at_end, timeout=PDF_RENDER_TIMEOUT_MS)
    wait_until(app, lambda: _are_rendered_pages_evenly_spaced(viewer))
    expect(viewer.locator('[data-page-number="1"]')).not_to_be_attached()
    initial_width = _get_width(last_page_canvas)

    viewer.hover()
    viewer.get_by_role("button", name="Zoom in").click()
    wait_until(
        app,
        lambda: (
            is_last_page_rendered_at_end()
            and _get_width(last_page_canvas) > initial_width * 1.2
        ),
        timeout=PDF_RENDER_TIMEOUT_MS,
    )
    wait_until(app, lambda: _are_rendered_pages_evenly_spaced(viewer))


def test_pdf_in_collapsed_expander(app: Page) -> None:
    """Test that a PDF in a collapsed expander renders once it is expanded.

    Regression test for https://github.com/streamlit/streamlit/issues/12859.
    """
    expander = get_expander(app, "Collapsed PDF")
    viewer = _get_viewer(app, "pdf_in_expander")
    expect(viewer).not_to_be_visible()

    expander.locator("summary").click()
    _expect_page_rendered(viewer)

    # The page is centered in the scroll area, which shows that the viewer
    # measured its width after the expander opened. Compare against the
    # client width so a vertical scrollbar doesn't skew the right gap.
    content = viewer.get_by_test_id("stPdfContent")
    canvas = _get_page_canvas(viewer)

    def is_page_centered() -> bool:
        content_box = content.bounding_box()
        canvas_box = canvas.bounding_box()
        assert content_box is not None
        assert canvas_box is not None
        content_width = int(content.evaluate("el => el.clientWidth"))
        left_gap = canvas_box["x"] - content_box["x"]
        right_gap = (
            content_box["x"] + content_width - canvas_box["x"] - canvas_box["width"]
        )
        return left_gap > 0 and abs(left_gap - right_gap) <= 2

    wait_until(app, is_page_centered)


def test_pdf_assets_load(page: Page, app_base_url: str) -> None:
    """Test that the pdf.js worker and CMap files load from the app's assets."""
    worker_responses: list[Response] = []
    cmap_responses: list[Response] = []
    console_messages: list[str] = []

    def on_response(response: Response) -> None:
        if "pdf.worker" in response.url:
            worker_responses.append(response)
        elif response.url.endswith(".bcmap"):
            cmap_responses.append(response)

    def on_console(msg: ConsoleMessage) -> None:
        console_messages.append(msg.text)

    page.on("response", on_response)
    page.on("console", on_console)
    goto_app(page, app_base_url)

    cmap_viewer = _get_viewer(page, "pdf_cmap")
    cmap_viewer.scroll_into_view_if_needed()
    _expect_page_rendered(cmap_viewer)

    wait_until(page, lambda: len(worker_responses) > 0)
    worker_response = worker_responses[0]
    assert worker_response.status == 200
    assert worker_response.url.endswith(".js")
    assert "javascript" in worker_response.headers.get("content-type", "")

    wait_until(page, lambda: len(cmap_responses) > 0)
    assert all(response.status == 200 for response in cmap_responses)

    # pdf.js falls back to a slow main-thread "fake worker" when the worker
    # script fails to load.
    assert not [msg for msg in console_messages if "fake worker" in msg.lower()]
