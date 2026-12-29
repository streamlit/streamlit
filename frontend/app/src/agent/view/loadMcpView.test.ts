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

import { loadMcpView } from "@streamlit/app/src/agent/view/loadMcpView"

const ASSETS_URL = "https://cdn.example.com/streamlit/1.0.0/"

describe("loadMcpView", () => {
  beforeEach(() => {
    document.body.innerHTML = '<div id="root"></div>'
    globalThis.__WEBPACK_PUBLIC_PATH_OVERRIDE = ASSETS_URL
  })

  afterEach(() => {
    document.body.innerHTML = ""
    globalThis.__WEBPACK_PUBLIC_PATH_OVERRIDE = undefined
  })

  it("starts the view and then renders the app", async () => {
    const calls: string[] = []
    const startMcpView = vi.fn(() => calls.push("start"))
    const render = vi.fn(() => calls.push("render"))

    await loadMcpView({
      importStartMcpView: () => Promise.resolve({ startMcpView }),
      render,
    })

    expect(calls).toEqual(["start", "render"])
    expect(document.getElementById("root")).toHaveTextContent("")
  })

  it("shows the shell's failure text when the import fails", async () => {
    const render = vi.fn()

    await loadMcpView({
      importStartMcpView: () => Promise.reject(new Error("chunk blocked")),
      render,
    })

    expect(document.getElementById("root")).toHaveTextContent(
      `Streamlit could not load its frontend from ${ASSETS_URL}`
    )
    expect(render).not.toHaveBeenCalled()
  })

  it("sets the failure text without parsing markup", async () => {
    globalThis.__WEBPACK_PUBLIC_PATH_OVERRIDE = "<b>x</b>"

    await loadMcpView({
      importStartMcpView: () => Promise.reject(new Error("chunk blocked")),
      render: vi.fn(),
    })

    const root = document.getElementById("root")
    expect(root?.querySelector("b")).toBeNull()
    expect(root).toHaveTextContent(
      "Streamlit could not load its frontend from <b>x</b>"
    )
  })
})
