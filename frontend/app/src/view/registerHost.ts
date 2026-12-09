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

// eslint-disable-next-line no-restricted-imports -- The assets share the whole module.
import * as React from "react"

import { loadBlobImagesAsDataUrls } from "@streamlit/app/src/view/blobImages"
import { adoptFontFacesOfPage } from "@streamlit/app/src/view/fontFaces"
import { loadFontsOnUse } from "@streamlit/app/src/view/fonts"
import { loadMediaThroughHost } from "@streamlit/app/src/view/media"
import { reportSize } from "@streamlit/app/src/view/reportSize"
import { showNoticeWhenSessionEnds } from "@streamlit/app/src/view/sessionEnded"
import { ViewAssetLoader } from "@streamlit/app/src/view/vendorLoader"
import {
  connectToMcpViewHost,
  registerMcpViewHost,
} from "@streamlit/connection"
import { overrideEmbedSearch } from "@streamlit/lib"

// Imported before the app, so the app's `ConnectionManager` finds the host
// that embeds this view and connects through it instead of a WebSocket.
const host = connectToMcpViewHost()
registerMcpViewHost(host)

// The view is a part of the host's page, so the app drops its own header and
// footer and trims its padding, as it does when embedded in another page. The
// view's frame has no URL to carry the option.
overrideEmbedSearch("?embed=true")

reportSize(host)
showNoticeWhenSessionEnds(host)
loadBlobImagesAsDataUrls()
adoptFontFacesOfPage()
loadMediaThroughHost(host)

// What the document leaves out loads through the host when it is needed. The
// build replaces the app's dynamic imports of such libraries with this call.
// The packages that assets use from the document, which `VendorAsset.shared`
// names.
globalThis.__stShared = { react: React }
const assets = new ViewAssetLoader(host)
globalThis.__stLoadVendor = (specifier: string) => assets.loadModule(specifier)
loadFontsOnUse(assets)
