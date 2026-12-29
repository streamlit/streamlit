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

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { reportSize } from "@streamlit/app/src/agent/view/reportSize"
import type { McpViewHost } from "@streamlit/connection"

describe("reportSize", () => {
  let resizeCallback: () => void
  const observe = vi.fn()
  const notifySizeChanged = vi.fn()
  const host = { notifySizeChanged } as unknown as McpViewHost

  beforeEach(() => {
    vi.stubGlobal(
      "ResizeObserver",
      class {
        public constructor(callback: () => void) {
          resizeCallback = callback
        }
        public observe = observe
      }
    )
    vi.stubGlobal("requestAnimationFrame", (callback: () => void) => {
      callback()
      return 0
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.clearAllMocks()
    document.body.replaceChildren()
  })

  function addContent(): void {
    const content = document.createElement("div")
    content.dataset.testid = "stMainBlockContainer"
    document.body.append(content)
  }

  it("reports the height once the app's content appears", async () => {
    reportSize(host, () => 240)

    addContent()

    await vi.waitFor(() => {
      expect(notifySizeChanged).toHaveBeenCalledWith(240)
    })
    expect(observe).toHaveBeenCalledTimes(1)
  })

  it("reports a changed height but not an unchanged one", async () => {
    let height = 240
    reportSize(host, () => height)
    addContent()
    await vi.waitFor(() => {
      expect(notifySizeChanged).toHaveBeenCalledTimes(1)
    })

    resizeCallback()
    expect(notifySizeChanged).toHaveBeenCalledTimes(1)

    height = 300
    resizeCallback()
    expect(notifySizeChanged).toHaveBeenCalledTimes(2)
    expect(notifySizeChanged).toHaveBeenLastCalledWith(300)
  })

  it("measures the main and bottom content when the app has bottom content", async () => {
    vi.stubGlobal("iFrameResizer", { heightCalculationMethod: () => 0 })
    reportSize(host)
    addContent()
    const content = document.querySelector(
      '[data-testid="stMainBlockContainer"]'
    ) as HTMLElement
    vi.spyOn(content, "getBoundingClientRect").mockReturnValue({
      bottom: 400,
    } as DOMRect)
    await vi.waitFor(() => {
      expect(observe).toHaveBeenCalledWith(content)
    })
    expect(notifySizeChanged).not.toHaveBeenCalled()

    // The bottom content appears later, without changing the main content.
    const bottom = document.createElement("div")
    bottom.dataset.testid = "stBottom"
    vi.spyOn(bottom, "getBoundingClientRect").mockReturnValue({
      height: 80.4,
    } as DOMRect)
    document.body.append(bottom)

    await vi.waitFor(() => {
      expect(notifySizeChanged).toHaveBeenCalledWith(481)
    })
    expect(observe).toHaveBeenCalledWith(bottom)
  })

  it("reports nothing while the height cannot be measured", async () => {
    reportSize(host, () => 0)

    addContent()
    await vi.waitFor(() => {
      expect(observe).toHaveBeenCalled()
    })

    expect(notifySizeChanged).not.toHaveBeenCalled()
  })
})
