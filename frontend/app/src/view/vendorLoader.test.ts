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

import { ViewAssetLoader } from "@streamlit/app/src/view/vendorLoader"
import type { McpViewHost } from "@streamlit/connection"

describe("ViewAssetLoader", () => {
  const callTool = vi.fn()
  const host = { callTool } as unknown as McpViewHost
  const asset = (name: string, data: string): unknown => ({
    name,
    mime_type: "text/plain",
    encoding: "text",
    part: 0,
    parts: 1,
    data,
  })

  beforeEach(() => {
    globalThis.__stVendor = undefined
    // jsdom does not run inline scripts, so a script that is added runs here.
    const append = document.head.append.bind(document.head)
    vi.spyOn(document.head, "append").mockImplementation((...nodes) => {
      for (const node of nodes) {
        if (node instanceof HTMLScriptElement) {
          // eslint-disable-next-line @typescript-eslint/no-implied-eval -- Runs the asset the test serves.
          new Function(node.textContent)()
        }
      }
      append(...nodes)
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    callTool.mockReset()
    document.head.replaceChildren()
  })

  it("runs the group's script and returns the module it registers", async () => {
    callTool.mockResolvedValue(
      asset(
        "mermaid.js",
        'globalThis.__stVendor = { mermaid: { default: "the library" } }'
      )
    )
    const loader = new ViewAssetLoader(host)

    const loaded = await loader.loadModule("mermaid")

    expect(callTool).toHaveBeenCalledWith("view_asset", {
      name: "mermaid.js",
      part: 0,
    })
    expect(loaded).toEqual({ default: "the library" })
  })

  it("fetches a file once however often it is asked for", async () => {
    callTool.mockResolvedValue(
      asset("wavesurfer.js", "globalThis.__stVendor = { 'wavesurfer.js': 1 }")
    )
    const loader = new ViewAssetLoader(host)

    await Promise.all([
      loader.loadModule("wavesurfer.js"),
      loader.loadModule("wavesurfer.js"),
    ])
    await loader.loadModule("wavesurfer.js")

    expect(callTool).toHaveBeenCalledTimes(1)
  })

  it("adds a stylesheet and returns an empty module for it", async () => {
    callTool.mockResolvedValue(asset("katex.css", ".katex{color:red}"))
    const loader = new ViewAssetLoader(host)

    const loaded = await loader.loadModule("katex/dist/katex.min.css")

    expect(loaded).toEqual({})
    expect(document.head.querySelector("style")?.textContent).toBe(
      ".katex{color:red}"
    )
  })

  it("refuses a specifier that no asset holds", async () => {
    const loader = new ViewAssetLoader(host)

    await expect(loader.loadModule("left-pad")).rejects.toThrow(
      'no asset for "left-pad"'
    )
    expect(callTool).not.toHaveBeenCalled()
  })

  it("fails when the script does not register the module", async () => {
    callTool.mockResolvedValue(asset("mermaid.js", "void 0"))
    const loader = new ViewAssetLoader(host)

    await expect(loader.loadModule("mermaid")).rejects.toThrow(
      'did not provide "mermaid"'
    )
  })

  it("tries a failed fetch again on the next request", async () => {
    callTool
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue(
        asset("mermaid.js", "globalThis.__stVendor = { mermaid: 1 }")
      )
    const loader = new ViewAssetLoader(host)

    await expect(loader.loadModule("mermaid")).rejects.toThrow("offline")
    await expect(loader.loadModule("mermaid")).resolves.toBe(1)
  })

  it("joins the parts of a large file", async () => {
    const part = (index: number, data: string): unknown => ({
      name: "big.css",
      mime_type: "text/css",
      encoding: "text",
      part: index,
      parts: 3,
      data,
    })
    callTool
      .mockResolvedValueOnce(part(0, ".a{}"))
      .mockResolvedValueOnce(part(1, ".b{}"))
      .mockResolvedValueOnce(part(2, ".c{}"))
    const loader = new ViewAssetLoader(host)

    const asset = await loader.fetch("big.css")

    expect(asset.data).toBe(".a{}.b{}.c{}")
    expect(callTool).toHaveBeenCalledWith("view_asset", {
      name: "big.css",
      part: 2,
    })
  })
})
