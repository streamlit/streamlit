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

import { useEffect } from "react"

/**
 * Id of the tooltip element that vega-tooltip appends to the page. All Vega
 * charts share this element, and `StyledVegaLiteChartTooltips` styles it.
 */
const VEGA_TOOLTIP_ELEMENT_ID = "vg-tooltip-element"

/**
 * Hides the Vega tooltip when the browser takes over a touch to scroll or
 * zoom the page.
 *
 * Vega's SVG renderer shows its tooltip on `pointermove` but hides it only on
 * `mouseout`, so a tapped tooltip stays open on touch screens (vega/vega#3893).
 * A touch that turns into a scroll, on the chart or anywhere else on the page,
 * fires `pointercancel` but no `mouseout`, so the fixed-position tooltip would
 * stay frozen on screen while the chart scrolls away.
 *
 * Unlike `scroll`, `pointercancel` doesn't fire for wheel, keyboard, or
 * programmatic scrolls, so desktop hover is unaffected, including a hover
 * right after a chart is scrolled into view.
 *
 * @param isEnabled Whether to listen, e.g. only while a chart is rendered.
 */
export function useHideVegaTooltipOnTouchScroll(isEnabled = true): void {
  useEffect(() => {
    if (!isEnabled) {
      return
    }

    // Defined per effect on purpose: the browser ignores a second registration
    // of the same function, so a shared one would be removed for every chart
    // when the first chart unmounts.
    const handlePointerCancel = (): void => {
      // Hide it the way vega-tooltip does; the next pointermove shows it again.
      document
        .getElementById(VEGA_TOOLTIP_ELEMENT_ID)
        ?.classList.remove("visible")
    }

    // Listen in the capture phase so a component that stops propagation can't
    // keep the event from this listener.
    document.addEventListener("pointercancel", handlePointerCancel, {
      capture: true,
    })
    return () => {
      document.removeEventListener("pointercancel", handlePointerCancel, {
        capture: true,
      })
    }
  }, [isEnabled])
}
