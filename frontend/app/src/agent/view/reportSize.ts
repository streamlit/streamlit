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

import type { McpViewHost } from "@streamlit/connection"

const MAIN_CONTENT_SELECTOR = '[data-testid="stMainBlockContainer"]'
const BOTTOM_CONTENT_SELECTOR = '[data-testid="stBottom"]'
const CONTENT_SELECTORS = [MAIN_CONTENT_SELECTOR, BOTTOM_CONTENT_SELECTOR]

/**
 * The height of the app's content, or 0 while it cannot be told. The app sets
 * the method that measures it once it has mounted, for pages that embed it in
 * an iframe. That method finds nothing to measure when the app has bottom
 * content, such as a chat input, so the main and bottom content are measured
 * directly then.
 */
function measureContentHeight(): number {
  const app = window as Partial<Window>
  const height = app.iFrameResizer?.heightCalculationMethod() ?? 0
  const main = document.querySelector(MAIN_CONTENT_SELECTOR)
  const bottom = document.querySelector(BOTTOM_CONTENT_SELECTOR)
  if (height > 0 || main === null || bottom === null) {
    return height
  }
  /* eslint-disable streamlit-custom/no-force-reflow-access -- Measuring the content is the point. */
  return Math.ceil(
    main.getBoundingClientRect().bottom + bottom.getBoundingClientRect().height
  )
  /* eslint-enable streamlit-custom/no-force-reflow-access */
}

/**
 * Tell the host how tall the app's content is, and again whenever it changes,
 * so the host can fit the view to its content instead of scrolling it.
 */
export function reportSize(
  host: McpViewHost,
  measure: () => number = measureContentHeight
): void {
  let reported = 0
  let scheduled = false
  const observed = new Set<Element>()

  // The content's size changes when the app lays out its elements.
  const resizeObserver = new ResizeObserver(() => {
    schedule()
  })

  function report(): void {
    scheduled = false
    for (const selector of CONTENT_SELECTORS) {
      const content = document.querySelector(selector)
      if (content !== null && !observed.has(content)) {
        observed.add(content)
        resizeObserver.observe(content)
      }
    }
    const height = measure()
    if (height > 0 && height !== reported) {
      reported = height
      host.notifySizeChanged(height)
    }
  }

  function schedule(): void {
    if (!scheduled) {
      scheduled = true
      requestAnimationFrame(report)
    }
  }

  // The content containers appear only as the app renders, and the bottom one
  // can appear after the main one without changing its size.
  const mutationObserver = new MutationObserver(schedule)
  mutationObserver.observe(document.documentElement, {
    childList: true,
    subtree: true,
  })
}
