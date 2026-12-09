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

import type { ReactElement } from "react"

import { Global } from "@emotion/react"

import { AlertElement, AlertKind } from "@streamlit/lib"

// The container of a map has the map's height and flex basis, which the
// warning does not need.
const SHRINK_CONTAINER = {
  '.stElementContainer:has([data-testid="stUnsupportedMap"])': {
    height: "auto !important",
    minHeight: "0 !important",
    flex: "0 0 auto !important",
  },
}

/**
 * Stands in for the map chart in the view, which cannot show one: a map needs
 * its basemap from the network, and the host lets the view load nothing from
 * there.
 */
export default function DeckGlJsonChart(): ReactElement {
  return (
    <div data-testid="stUnsupportedMap">
      <Global styles={SHRINK_CONTAINER} />
      <AlertElement
        kind={AlertKind.WARNING}
        body="Maps are not supported in MCP Apps. Open the app in a browser to see this map."
      />
    </div>
  )
}
