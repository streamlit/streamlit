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

from playwright.sync_api import Locator, Page, expect

from e2e_playwright.conftest import ImageCompareFunction, wait_until
from e2e_playwright.shared.app_utils import get_element_by_key

CONTAINER_KEYS = [
    "container-horizontal-basic",
    "container-vertical-basic",
    "container-horizontal-fixed-width-and-stretch-element",
    "container-horizontal-fixed-height-element",
    "container-vertical-fixed-width-and-stretch-element",
    "container-vertical-fixed-height-element",
    "container-horizontal-no-wrap",
    "container-horizontal-wrap",
]


def test_layouts_container_directions(app: Page, assert_snapshot: ImageCompareFunction):
    """Snapshot test for each top-level container in st_layouts_container_directions.py."""
    for key in CONTAINER_KEYS:
        locator = get_element_by_key(app, key)
        assert_snapshot(locator, name=f"st_layouts_container_directions-{key}")


def test_horizontal_no_wrap_container_scrolls(app: Page):
    """A horizontal container with wrap=False scrolls horizontally instead of wrapping."""
    no_wrap_container = get_element_by_key(app, "container-horizontal-no-wrap")
    # The no-wrap container keeps its elements in a single, horizontally
    # scrollable row.
    expect(no_wrap_container).to_have_css("overflow-x", "auto")
    expect(no_wrap_container).to_have_css("flex-wrap", "nowrap")
    # Assert the row actually overflows its container (and is therefore
    # scrollable), not just that the CSS intent is set. Wait for the overflow to
    # settle so scrollWidth / clientWidth are stable before measuring.
    app.wait_for_function(
        "el => el && el.scrollWidth > el.clientWidth",
        arg=no_wrap_container.element_handle(),
    )

    # The comparison container with wrap=True wraps onto additional rows and
    # must not become horizontally scrollable.
    wrap_container = get_element_by_key(app, "container-horizontal-wrap")
    expect(wrap_container).to_have_css("flex-wrap", "wrap")
    expect(wrap_container).not_to_have_css("overflow-x", "auto")
    # The wrapped container fits its content within its own width, so it must
    # not overflow horizontally. Wait for the layout to settle rather than
    # taking a one-shot measurement, to avoid flaking on a still-settling layout.
    app.wait_for_function(
        "el => el && el.scrollWidth <= el.clientWidth",
        arg=wrap_container.element_handle(),
    )


def test_horizontal_no_wrap_container_keeps_stretch_elements_usable(app: Page):
    """Stretch elements with wrap=False keep a usable width, so the container
    scrolls on screen and fits its elements in print.
    """
    container = get_element_by_key(app, "container-horizontal-no-wrap-stretch")
    metrics = container.get_by_test_id("stMetric")
    expect(metrics).to_have_count(4)
    text_inputs = container.get_by_test_id("stTextInput")
    expect(text_inputs).to_have_count(2)

    def overflows(locator: Locator) -> bool:
        return bool(locator.evaluate("el => el.scrollWidth > el.clientWidth + 1"))

    def width(locator: Locator) -> float:
        return float(locator.evaluate("el => el.getBoundingClientRect().width"))

    wait_until(app, lambda: overflows(container))
    # The text and inputs have an 8rem minimum, and each metric fits its value.
    assert width(container.get_by_test_id("stHeading")) >= 127
    assert width(container.get_by_test_id("stMarkdown")) >= 127
    for i in range(4):
        value = metrics.nth(i).get_by_test_id("stMetricValue")
        expect(value).to_be_visible()
        assert width(value) > 60
    for i in range(2):
        assert width(text_inputs.nth(i)) >= 127

    text_inputs.last.scroll_into_view_if_needed()
    expect(text_inputs.last).to_be_in_viewport(ratio=0.9)
    expect(metrics.first).not_to_be_in_viewport()

    # The first element of a right-aligned row isn't cut off on the left.
    right_aligned_container = get_element_by_key(
        app, "container-horizontal-no-wrap-right"
    )
    wait_until(app, lambda: overflows(right_aligned_container))
    first_metric = right_aligned_container.get_by_test_id("stMetric").first
    first_metric.scroll_into_view_if_needed()
    expect(first_metric).to_be_in_viewport(ratio=0.9)

    fixed_height_container = get_element_by_key(
        app, "container-horizontal-no-wrap-fixed-height"
    )
    wait_until(app, lambda: overflows(fixed_height_container))

    # Print can't scroll. The elements wrap onto additional rows, or shrink when
    # the container's height is fixed.
    app.emulate_media(media="print")
    wait_until(app, lambda: not overflows(container))
    expect(container).to_have_css("flex-wrap", "wrap")
    wait_until(app, lambda: not overflows(fixed_height_container))
    expect(fixed_height_container).to_have_css("flex-wrap", "nowrap")


def test_horizontal_no_wrap_container_fits_its_blocks(app: Page):
    """A content-width container with wrap=False is as wide as its blocks, and
    tabs aren't wider than a narrow container.
    """
    content_width_container = get_element_by_key(
        app, "container-horizontal-no-wrap-content-width"
    )
    narrow_container = get_element_by_key(app, "container-horizontal-no-wrap-tabs")
    for container in (content_width_container, narrow_container):
        expect(container.get_by_test_id("stTabs")).to_be_visible()

        def fits(locator: Locator = container) -> bool:
            return bool(locator.evaluate("el => el.scrollWidth <= el.clientWidth + 1"))

        wait_until(app, fits)

    # Two boxes with an 8rem minimum, tabs with a 14rem minimum, and the gaps.
    box = content_width_container.bounding_box()
    assert box is not None
    assert box["width"] >= 2 * 128 + 224
