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

"""Geometry helpers for layout/composition QA and e2e assertions.

Use these when a claim is about size, scroll, wrap, stretch, overflow, or
nesting — not when "element is visible" would be enough.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypedDict

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page


class BoundingBox(TypedDict):
    x: float
    y: float
    width: float
    height: float


def get_box(locator: Locator) -> BoundingBox:
    """Return the element's bounding box; raise if missing or zero-area unexpected."""
    locator.wait_for(state="visible")
    box = locator.bounding_box()
    if box is None:
        raise AssertionError(f"No bounding box for locator: {locator}")
    return BoundingBox(
        x=box["x"],
        y=box["y"],
        width=box["width"],
        height=box["height"],
    )


def is_inside(
    child: BoundingBox,
    parent: BoundingBox,
    *,
    tolerance: float = 1.0,
) -> bool:
    """True when child's box stays within parent's box (with pixel tolerance)."""
    return (
        child["x"] >= parent["x"] - tolerance
        and child["y"] >= parent["y"] - tolerance
        and child["x"] + child["width"] <= parent["x"] + parent["width"] + tolerance
        and child["y"] + child["height"] <= parent["y"] + parent["height"] + tolerance
    )


def assert_inside(
    child_loc: Locator,
    parent_loc: Locator,
    *,
    tolerance: float = 1.0,
    label: str = "",
) -> None:
    """Fail if the child paints outside the parent."""
    child = get_box(child_loc)
    parent = get_box(parent_loc)
    if not is_inside(child, parent, tolerance=tolerance):
        prefix = f"{label}: " if label else ""
        raise AssertionError(
            f"{prefix}child box {child} is not inside parent box {parent} "
            f"(tolerance={tolerance})"
        )


def assert_min_size(
    locator: Locator,
    *,
    min_width: float | None = None,
    min_height: float | None = None,
    label: str = "",
) -> None:
    """Fail if the element is smaller than the usable minimum."""
    box = get_box(locator)
    prefix = f"{label}: " if label else ""
    if min_width is not None and box["width"] < min_width:
        raise AssertionError(
            f"{prefix}width {box['width']:.1f}px < min_width {min_width}px ({box})"
        )
    if min_height is not None and box["height"] < min_height:
        raise AssertionError(
            f"{prefix}height {box['height']:.1f}px < min_height {min_height}px ({box})"
        )


def scroll_metrics(locator: Locator) -> dict[str, float]:
    """Return scroll/client metrics for overflow checks."""
    return locator.evaluate(
        """el => ({
            clientWidth: el.clientWidth,
            clientHeight: el.clientHeight,
            scrollWidth: el.scrollWidth,
            scrollHeight: el.scrollHeight,
            overflowX: getComputedStyle(el).overflowX,
            overflowY: getComputedStyle(el).overflowY,
        })"""
    )


def is_horizontally_scrollable(
    locator: Locator, *, min_overflow_px: float = 2.0
) -> bool:
    """True when content is wider than the client and can scroll horizontally."""
    m = scroll_metrics(locator)
    return (m["scrollWidth"] - m["clientWidth"]) >= min_overflow_px


def is_vertically_scrollable(locator: Locator, *, min_overflow_px: float = 2.0) -> bool:
    """True when content is taller than the client and can scroll vertically."""
    m = scroll_metrics(locator)
    return (m["scrollHeight"] - m["clientHeight"]) >= min_overflow_px


def assert_horizontally_scrollable(
    locator: Locator,
    *,
    min_overflow_px: float = 2.0,
    label: str = "",
) -> None:
    """Fail when content should scroll horizontally but does not."""
    m = scroll_metrics(locator)
    if (m["scrollWidth"] - m["clientWidth"]) < min_overflow_px:
        prefix = f"{label}: " if label else ""
        raise AssertionError(
            f"{prefix}expected horizontal overflow >= {min_overflow_px}px, got {m}"
        )


def assert_not_collapsed(
    locator: Locator,
    *,
    min_width: float = 8.0,
    min_height: float = 8.0,
    label: str = "",
) -> None:
    """Fail when an element has effectively disappeared (near-zero box)."""
    assert_min_size(
        locator,
        min_width=min_width,
        min_height=min_height,
        label=label or "collapsed element",
    )


def set_viewport(page: Page, width: int, height: int = 900) -> None:
    """Resize the page viewport for constraint scenarios."""
    page.set_viewport_size({"width": width, "height": height})


def boxes_overlap(a: BoundingBox, b: BoundingBox, *, tolerance: float = 0.0) -> bool:
    """True when two boxes intersect (used to detect paint-over)."""
    return not (
        a["x"] + a["width"] <= b["x"] + tolerance
        or b["x"] + b["width"] <= a["x"] + tolerance
        or a["y"] + a["height"] <= b["y"] + tolerance
        or b["y"] + b["height"] <= a["y"] + tolerance
    )


def assert_no_overlap(
    a_loc: Locator,
    b_loc: Locator,
    *,
    tolerance: float = 0.0,
    label: str = "",
) -> None:
    """Fail when two elements' boxes overlap."""
    a = get_box(a_loc)
    b = get_box(b_loc)
    if boxes_overlap(a, b, tolerance=tolerance):
        prefix = f"{label}: " if label else ""
        raise AssertionError(f"{prefix}overlapping boxes: {a} vs {b}")


def summarize_locator(locator: Locator) -> dict[str, Any]:
    """Debug helper: box + scroll metrics in one dict."""
    return {"box": get_box(locator), "scroll": scroll_metrics(locator)}
