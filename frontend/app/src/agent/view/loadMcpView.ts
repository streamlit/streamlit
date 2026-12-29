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

import { getLogger } from "loglevel"

declare global {
  // oxlint-disable-next-line no-var -- A global of the page is declared with `var`.
  var __WEBPACK_PUBLIC_PATH_OVERRIDE: string | undefined
}

const LOG = getLogger("loadMcpView")

/**
 * Imports the view's startup code, runs it, and renders the app. The startup
 * code is a separate chunk, so `importStartMcpView` must stay a dynamic
 * import. If the import fails, the view shows the same text as the shell's
 * `error` listener, since a rejected import fires no `error` event on the
 * shell's elements.
 */
export async function loadMcpView({
  importStartMcpView,
  render,
}: {
  importStartMcpView: () => Promise<{ startMcpView: () => void }>
  render: () => void
}): Promise<void> {
  let startMcpView: () => void
  try {
    ;({ startMcpView } = await importStartMcpView())
  } catch (error) {
    LOG.error("Could not load the MCP view's startup code.", error)
    const root = document.getElementById("root")
    if (root) {
      // `textContent`, so the URL cannot add markup.
      root.textContent = `Streamlit could not load its frontend from ${String(
        globalThis.__WEBPACK_PUBLIC_PATH_OVERRIDE
      )}`
    }
    return
  }
  startMcpView()
  render()
}
