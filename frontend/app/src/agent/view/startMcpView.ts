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

import { loadBlobImagesAsDataUrls } from "@streamlit/app/src/agent/view/blobImages"
import { loadMediaThroughHost } from "@streamlit/app/src/agent/view/media"
import { rasterBasemap } from "@streamlit/app/src/agent/view/rasterBasemap"
import { reportSize } from "@streamlit/app/src/agent/view/reportSize"
import { showNoticeWhenSessionEnds } from "@streamlit/app/src/agent/view/sessionEnded"
import {
  connectToMcpViewHost,
  registerMcpViewHost,
} from "@streamlit/connection"
import { overrideEmbedSearch, overrideMapStyle } from "@streamlit/lib"

/**
 * Prepares the app to run as the view of an MCP Apps host, which embeds it in
 * an iframe that has no server of its own to connect to. It must run before
 * the app starts, so the app's `ConnectionManager` finds the host and connects
 * through it instead of a WebSocket.
 */
export function startMcpView(): void {
  const host = connectToMcpViewHost()
  registerMcpViewHost(host)

  // The view is a part of the host's page, so the app drops its own header and
  // footer and trims its padding, as it does when embedded in another page.
  // The view's frame has no URL to carry the option.
  overrideEmbedSearch("?embed=true")
  // For the same reason, the app keeps its page and query params in its own
  // state only. A frame such as `about:srcdoc` cannot rewrite its URL, so the
  // history API would throw.
  window.history.pushState = () => {}
  window.history.replaceState = () => {}

  overrideMapStyle(rasterBasemap)

  reportSize(host)
  showNoticeWhenSessionEnds(host)
  loadBlobImagesAsDataUrls()
  loadMediaThroughHost(host)
}
