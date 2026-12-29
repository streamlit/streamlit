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

/**
 * When the session the view shows ends, because it sat idle for too long or
 * the server restarted, nothing the view loads from it would arrive anymore.
 * Say so over the app, which is dimmed but stays readable, also to screen
 * readers: its widgets are already disabled in a view.
 */
export function showNoticeWhenSessionEnds(host: McpViewHost): void {
  host.onSessionEnded(() => {
    const app = document.getElementById("root")
    if (app !== null) {
      app.style.opacity = "0.4"
    }
    document.body.prepend(createNotice())
  })
}

function createNotice(): HTMLElement {
  const notice = document.createElement("div")
  notice.setAttribute("role", "alert")
  notice.setAttribute("data-testid", "stViewSessionEnded")
  // The app fills the page with an absolutely positioned layer, so the notice
  // takes a fixed layer above it. Its colors come from the app's theme, which
  // sets them on the page's body: the inherited background keeps it opaque.
  notice.style.cssText =
    "position: fixed; top: 0; left: 0; right: 0; z-index: 2147483647;" +
    "margin: 1rem; padding: 1rem; border-radius: 0.5rem;" +
    "border: 1px solid color-mix(in srgb, currentColor 30%, transparent);" +
    "background-color: inherit;" +
    "background-image: linear-gradient(" +
    "color-mix(in srgb, currentColor 8%, transparent)," +
    "color-mix(in srgb, currentColor 8%, transparent));"

  const title = document.createElement("strong")
  title.textContent = "This session has ended"
  const hint = document.createElement("p")
  hint.style.margin = "0.5rem 0 0"
  hint.textContent =
    "A session ends after it has been idle for a while, or when the " +
    "server restarts. Ask the assistant to show the app again."
  notice.append(title, hint)
  return notice
}
