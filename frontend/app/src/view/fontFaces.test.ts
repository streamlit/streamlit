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

import {
  adoptFontFaces,
  adoptFontFacesOfPage,
  bytesFromBase64,
} from "@streamlit/app/src/view/fontFaces"

describe("fontFaces", () => {
  const created: { family: string; descriptors: Record<string, string> }[] = []
  const add = vi.fn()
  const dataFont = `url(data:font/woff2;base64,${btoa("bytes")})format("woff2")`

  beforeEach(() => {
    vi.stubGlobal(
      "FontFace",
      class {
        public constructor(
          family: string,
          _source: ArrayBuffer,
          descriptors: Record<string, string>
        ) {
          created.push({ family, descriptors })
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
    vi.unstubAllGlobals()
    vi.clearAllMocks()
    created.length = 0
    document.head.replaceChildren()
  })

  it("decodes base64 to bytes", () => {
    expect(new Uint8Array(bytesFromBase64(btoa("abc")))).toEqual(
      new Uint8Array([97, 98, 99])
    )
  })

  it("registers a font that a stylesheet declares from a data URL", async () => {
    const css = `a{color:red}@font-face{font-family:Source Sans;font-weight:100 900;font-style:italic;src:${dataFont}}b{top:0}`

    const rest = adoptFontFaces(css)

    expect(rest).toBe("a{color:red}b{top:0}")
    expect(created).toEqual([
      {
        family: "Source Sans",
        descriptors: {
          style: "italic",
          weight: "100 900",
          display: "swap",
        },
      },
    ])
    await vi.waitFor(() => {
      expect(add).toHaveBeenCalledTimes(1)
    })
  })

  it("takes the family without its quotes and the font's own display", () => {
    adoptFontFaces(
      `@font-face{font-display:block;font-family:"KaTeX Main";src:${dataFont}}`
    )

    expect(created[0]).toEqual({
      family: "KaTeX Main",
      descriptors: { style: "normal", weight: "400", display: "block" },
    })
  })

  it("leaves a font that loads from another kind of URL", () => {
    const css = '@font-face{font-family:Web;src:url("https://host/web.woff2")}'

    expect(adoptFontFaces(css)).toBe(css)
    expect(created).toEqual([])
  })

  it("adopts the fonts of the page's stylesheets", () => {
    const style = document.createElement("style")
    style.textContent = `@font-face{font-family:Code;src:${dataFont}}p{margin:0}`
    document.head.append(style)

    adoptFontFacesOfPage()

    expect(style.textContent).toBe("p{margin:0}")
    expect(created).toHaveLength(1)
  })
})
