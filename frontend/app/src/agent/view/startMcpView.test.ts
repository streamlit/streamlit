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

import { beforeEach, describe, expect, it, vi } from "vitest"

import { loadBlobImagesAsDataUrls } from "@streamlit/app/src/agent/view/blobImages"
import { loadMediaThroughHost } from "@streamlit/app/src/agent/view/media"
import { rasterBasemap } from "@streamlit/app/src/agent/view/rasterBasemap"
import { reportSize } from "@streamlit/app/src/agent/view/reportSize"
import { showNoticeWhenSessionEnds } from "@streamlit/app/src/agent/view/sessionEnded"
import { startMcpView } from "@streamlit/app/src/agent/view/startMcpView"
import {
  connectToMcpViewHost,
  registerMcpViewHost,
} from "@streamlit/connection"
import { overrideEmbedSearch, overrideMapStyle } from "@streamlit/lib"

const host = { name: "host" }

vi.mock("@streamlit/connection", () => ({
  connectToMcpViewHost: vi.fn(() => host),
  registerMcpViewHost: vi.fn(),
}))
vi.mock("@streamlit/lib", () => ({
  overrideEmbedSearch: vi.fn(),
  overrideMapStyle: vi.fn(),
}))
vi.mock("@streamlit/app/src/agent/view/blobImages", () => ({
  loadBlobImagesAsDataUrls: vi.fn(),
}))
vi.mock("@streamlit/app/src/agent/view/media", () => ({
  loadMediaThroughHost: vi.fn(),
}))
vi.mock("@streamlit/app/src/agent/view/reportSize", () => ({
  reportSize: vi.fn(),
}))
vi.mock("@streamlit/app/src/agent/view/sessionEnded", () => ({
  showNoticeWhenSessionEnds: vi.fn(),
}))

describe("startMcpView", () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it("registers the host the app's connection finds", () => {
    startMcpView()

    expect(connectToMcpViewHost).toHaveBeenCalledOnce()
    expect(registerMcpViewHost).toHaveBeenCalledWith(host)
  })

  it("embeds the app and draws maps with a raster basemap", () => {
    startMcpView()

    expect(overrideEmbedSearch).toHaveBeenCalledWith("?embed=true")
    expect(overrideMapStyle).toHaveBeenCalledWith(rasterBasemap)
  })

  it("keeps the frame's URL out of the history", () => {
    const url = window.location.href

    startMcpView()
    window.history.pushState({}, "", "/page?embed=true")
    window.history.replaceState({}, "", "/other")

    expect(window.location.href).toBe(url)
  })

  it("connects the page's size, session end, images and media to the host", () => {
    startMcpView()

    expect(reportSize).toHaveBeenCalledWith(host)
    expect(showNoticeWhenSessionEnds).toHaveBeenCalledWith(host)
    expect(loadBlobImagesAsDataUrls).toHaveBeenCalledOnce()
    expect(loadMediaThroughHost).toHaveBeenCalledWith(host)
  })
})
