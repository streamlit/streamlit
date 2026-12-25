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

import {
  afterAll,
  afterEach,
  beforeAll,
  describe,
  expect,
  it,
  vi,
} from "vitest"

import { loadBlobImagesAsDataUrls } from "@streamlit/app/src/agent/view/blobImages"

describe("loadBlobImagesAsDataUrls", () => {
  const original = URL.createObjectURL
  const originalRevoke = URL.revokeObjectURL
  const revoke = vi.fn()
  let created = 0

  beforeAll(() => {
    // jsdom's Blob cannot be read as text.
    Blob.prototype.text ??= function (this: Blob): Promise<string> {
      return new Promise(resolve => {
        const reader = new FileReader()
        reader.addEventListener("load", () => resolve(reader.result as string))
        reader.readAsText(this)
      })
    }
    URL.createObjectURL = vi.fn(() => `blob:https://host/${created++}`)
    URL.revokeObjectURL = revoke
    loadBlobImagesAsDataUrls()
  })

  afterAll(() => {
    URL.createObjectURL = original
    URL.revokeObjectURL = originalRevoke
  })

  afterEach(() => {
    document.body.replaceChildren()
  })

  function showImage(blob: Blob): HTMLImageElement {
    const url = URL.createObjectURL(blob)
    const image = document.createElement("img")
    image.src = url
    document.body.append(image)
    return image
  }

  it("gives an SVG image that fails to load its content as a data URL", async () => {
    const image = showImage(
      new Blob(["<svg>a b</svg>"], { type: "image/svg+xml;charset=utf-8" })
    )

    image.dispatchEvent(new Event("error"))

    await vi.waitFor(() => {
      expect(image.src).toBe(
        "data:image/svg+xml;charset=utf-8,%3Csvg%3Ea%20b%3C%2Fsvg%3E"
      )
    })
  })

  it("forgets the content of a revoked URL", async () => {
    const image = showImage(
      new Blob(["<svg></svg>"], { type: "image/svg+xml;charset=utf-8" })
    )
    const url = image.src

    URL.revokeObjectURL(url)
    image.dispatchEvent(new Event("error"))
    await Promise.resolve()

    expect(image.src).toBe(url)
    expect(revoke).toHaveBeenCalledWith(url)
  })

  it("leaves an image of another type alone", async () => {
    const image = showImage(new Blob(["x"], { type: "text/plain" }))

    image.dispatchEvent(new Event("error"))
    await Promise.resolve()

    expect(image.src).toMatch(/^blob:/)
  })
})
