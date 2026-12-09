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

import { loadMediaThroughHost } from "@streamlit/app/src/view/media"
import type { McpViewHost } from "@streamlit/connection"

describe("loadMediaThroughHost", () => {
  const callTool = vi.fn()
  const host = {
    callTool,
    sessionId: Promise.resolve("s_1"),
  } as unknown as McpViewHost
  const url = "http://streamlit-view.invalid/media/abc.png"

  beforeEach(() => {
    callTool.mockImplementation((_name: string, args: { part: number }) =>
      Promise.resolve({
        mime_type: "image/png",
        part: args.part,
        parts: 2,
        data: args.part === 0 ? "AAAA" : "BBBB",
      })
    )
    loadMediaThroughHost(host)
  })

  afterEach(() => {
    vi.clearAllMocks()
    document.body.replaceChildren()
  })

  it("gives an image of the app a data URL with the file's parts joined", async () => {
    const image = document.createElement("img")
    image.setAttribute("src", url)
    document.body.append(image)

    await vi.waitFor(() => {
      expect(image.getAttribute("src")).toBe("data:image/png;base64,AAAABBBB")
    })
    expect(callTool).toHaveBeenCalledWith("view_asset", {
      session_id: "s_1",
      name: url,
      part: 1,
    })
  })

  it("reads a file once for the elements that name it", async () => {
    for (let count = 0; count < 2; count++) {
      const image = document.createElement("img")
      image.setAttribute("src", url)
      document.body.append(image)
    }

    await vi.waitFor(() => {
      expect(
        [...document.querySelectorAll("img")].every(
          image => image.getAttribute("src")?.startsWith("data:") === true
        )
      ).toBe(true)
    })
    expect(callTool).toHaveBeenCalledTimes(2)
  })

  it("follows an element whose source changes and loads a video's poster", async () => {
    const video = document.createElement("video")
    document.body.append(video)

    video.setAttribute("poster", url)

    await vi.waitFor(() => {
      expect(video.getAttribute("poster")).toMatch(/^data:image\/png/)
    })
  })

  it("reads an image of the build by its name, without the session", async () => {
    const image = document.createElement("img")
    image.setAttribute(
      "src",
      "http://streamlit-view.invalid/asset/flake-0.png"
    )
    document.body.append(image)

    await vi.waitFor(() => {
      expect(image.getAttribute("src")).toMatch(/^data:image\/png/)
    })
    expect(callTool).toHaveBeenCalledWith("view_asset", {
      name: "flake-0.png",
      part: 0,
    })
  })

  it("leaves other URLs alone", async () => {
    const image = document.createElement("img")
    image.setAttribute("src", "data:image/gif;base64,R0lG")
    document.body.append(image)
    await Promise.resolve()

    expect(image.getAttribute("src")).toBe("data:image/gif;base64,R0lG")
    expect(callTool).not.toHaveBeenCalled()
  })
})
