/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2026)
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

import { renderHook } from "@testing-library/react"

import { useHideVegaTooltipOnTouchScroll } from "./useHideVegaTooltipOnTouchScroll"

describe("useHideVegaTooltipOnTouchScroll", () => {
  let tooltip: HTMLDivElement
  let pageContent: HTMLDivElement

  beforeEach(() => {
    tooltip = document.createElement("div")
    tooltip.id = "vg-tooltip-element"
    tooltip.classList.add("vg-tooltip", "visible", "custom-theme")
    document.body.appendChild(tooltip)

    pageContent = document.createElement("div")
    document.body.appendChild(pageContent)
  })

  afterEach(() => {
    tooltip.remove()
    pageContent.remove()
  })

  /** Fires the event a browser sends when it takes over a touch to scroll. */
  function cancelTouch(target: EventTarget = pageContent): void {
    target.dispatchEvent(new Event("pointercancel", { bubbles: true }))
  }

  it("hides the tooltip when a touch on the page turns into a scroll", () => {
    renderHook(() => useHideVegaTooltipOnTouchScroll())

    cancelTouch()

    expect(tooltip).not.toHaveClass("visible")
    // Only the visibility changes; the element stays for the next pointer move.
    expect(tooltip).toHaveClass("vg-tooltip", "custom-theme")
    expect(tooltip).toBeInTheDocument()
  })

  it("hides the tooltip even when a component stops propagation", () => {
    pageContent.addEventListener("pointercancel", event => {
      event.stopPropagation()
    })
    renderHook(() => useHideVegaTooltipOnTouchScroll())

    cancelTouch()

    expect(tooltip).not.toHaveClass("visible")
  })

  it.each(["scroll", "pointerup", "pointerleave", "mouseout"])(
    "does not hide the tooltip on %s",
    eventType => {
      renderHook(() => useHideVegaTooltipOnTouchScroll())

      pageContent.dispatchEvent(new Event(eventType, { bubbles: true }))

      expect(tooltip).toHaveClass("visible")
    }
  )

  it("does not listen when disabled", () => {
    renderHook(() => useHideVegaTooltipOnTouchScroll(false))

    cancelTouch()

    expect(tooltip).toHaveClass("visible")
  })

  it("stops listening after unmount", () => {
    const { unmount } = renderHook(() => useHideVegaTooltipOnTouchScroll())
    unmount()

    cancelTouch()

    expect(tooltip).toHaveClass("visible")
  })

  it("keeps hiding the tooltip for remaining charts after one unmounts", () => {
    const first = renderHook(() => useHideVegaTooltipOnTouchScroll())
    renderHook(() => useHideVegaTooltipOnTouchScroll())
    first.unmount()

    cancelTouch()

    expect(tooltip).not.toHaveClass("visible")
  })

  it("does nothing when no tooltip element exists", () => {
    // dispatchEvent doesn't rethrow listener errors; jsdom reports them as a
    // window error event instead.
    const handleError = vi.fn()
    window.addEventListener("error", handleError)
    try {
      tooltip.remove()
      renderHook(() => useHideVegaTooltipOnTouchScroll())

      cancelTouch()

      expect(handleError).not.toHaveBeenCalled()
      expect(document.getElementById("vg-tooltip-element")).toBeNull()
    } finally {
      window.removeEventListener("error", handleError)
    }
  })
})
