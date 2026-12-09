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

import { loadFontsOnUse } from "@streamlit/app/src/view/fonts"
import type { ViewAssetLoader } from "@streamlit/app/src/view/vendorLoader"

describe("loadFontsOnUse", () => {
  const fetchAsset = vi.fn()
  const loader = { fetch: fetchAsset } as unknown as ViewAssetLoader
  const created: { family: string; style: string }[] = []
  const add = vi.fn()

  beforeEach(() => {
    vi.useFakeTimers()
    fetchAsset.mockResolvedValue({ data: btoa("font bytes") })
    vi.stubGlobal(
      "FontFace",
      class {
        public constructor(
          family: string,
          _source: ArrayBuffer,
          descriptors: { style: string }
        ) {
          created.push({ family, style: descriptors.style })
        }
        public load = vi.fn().mockResolvedValue(undefined)
      }
    )
    Object.defineProperty(document, "fonts", {
      value: { add },
      configurable: true,
    })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.clearAllMocks()
    created.length = 0
    document.body.removeAttribute("style")
    document.body.replaceChildren()
    document.head.replaceChildren()
  })

  it("loads a family once the page uses it", async () => {
    loadFontsOnUse(loader)

    document.body.style.fontFamily = '"Source Serif", serif'
    document.body.append(document.createElement("div"))
    await vi.advanceTimersByTimeAsync(50)

    expect(fetchAsset).toHaveBeenCalledWith("source-serif-roman.woff2")
    expect(fetchAsset).toHaveBeenCalledWith("source-serif-italic.woff2")
    expect(created.filter(font => font.family === "Source Serif")).toEqual([
      { family: "Source Serif", style: "normal" },
      { family: "Source Serif", style: "italic" },
    ])
  })

  it("loads nothing while the page uses other fonts", async () => {
    loadFontsOnUse(loader)

    document.body.style.fontFamily = "Source Sans, sans-serif"
    document.body.append(document.createElement("div"))
    await vi.advanceTimersByTimeAsync(50)

    expect(fetchAsset).not.toHaveBeenCalledWith("source-serif-roman.woff2")
  })

  it("loads the icon font at the start, and hides its icons until it has", async () => {
    let finish: (value: { data: string }) => void = () => undefined
    fetchAsset.mockImplementation(
      (file: string) =>
        new Promise(resolve => {
          if (file === "material-symbols-rounded.woff2") {
            finish = resolve
          }
        })
    )

    loadFontsOnUse(loader)

    expect(fetchAsset).toHaveBeenCalledWith("material-symbols-rounded.woff2")
    expect(document.head.textContent).toContain("stIconMaterial")
    finish({ data: btoa("font bytes") })
    await vi.advanceTimersByTimeAsync(50)

    expect(document.head.textContent).not.toContain("stIconMaterial")
    expect(created).toContainEqual({
      family: "Material Symbols Rounded",
      style: "normal",
    })
  })
})
