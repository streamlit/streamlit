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

import { memo, type ReactElement, useCallback, useState } from "react"

import { getLogger } from "loglevel"

import type { Pdf as PdfProto } from "@streamlit/protobuf"
import { isNullOrEmptyString, StreamlitConfig } from "@streamlit/utils"

import withFullScreenWrapper from "~lib/components/shared/FullScreenWrapper/withFullScreenWrapper"
import { useCrossOriginAttribute } from "~lib/hooks/useCrossOriginAttribute"
import type { StreamlitEndpoints } from "~lib/StreamlitEndpoints"

import PdfDocumentView, { DEFAULT_ZOOM } from "./PdfDocumentView"

const LOG = getLogger("Pdf")

export interface PdfProps {
  element: PdfProto
  endpoints: StreamlitEndpoints
  disableFullscreenMode?: boolean
}

/**
 * Returns the URL pdf.js fetches the document from. Hosts that serve media
 * downloads from another origin set `DOWNLOAD_ASSETS_BASE_URL`; fetching the
 * document is such a download. External URLs pass through unchanged.
 */
function resolvePdfUrl(url: string, endpoints: StreamlitEndpoints): string {
  return isNullOrEmptyString(StreamlitConfig.DOWNLOAD_ASSETS_BASE_URL)
    ? endpoints.buildMediaURL(url)
    : endpoints.buildDownloadUrl(url)
}

/** The zoom level and the document it was set on. */
interface ZoomState {
  url: string
  zoom: number
}

/** The PDF viewer behind `st.pdf`. */
function Pdf({
  element,
  endpoints,
  disableFullscreenMode,
}: Readonly<PdfProps>): ReactElement {
  const url = resolvePdfUrl(element.url, endpoints)
  // pdf.js sends credentials exactly when an `<audio>` element for this URL
  // would get `crossOrigin="use-credentials"`.
  const withCredentials = useCrossOriginAttribute(url) === "use-credentials"
  const trimmedAlt = element.alt?.trim()
  const accessibleName = isNullOrEmptyString(trimmedAlt)
    ? undefined
    : trimmedAlt

  // A keyed viewer keeps its zoom across documents. An unkeyed one resets it
  // whenever it shows a different document.
  const [zoomState, setZoomState] = useState<ZoomState>({
    url,
    zoom: DEFAULT_ZOOM,
  })
  if (!element.id && zoomState.url !== url) {
    // Updating state while rendering makes React render again right away,
    // before the stale zoom reaches the document.
    setZoomState({ url, zoom: DEFAULT_ZOOM })
  }
  const zoom = zoomState.zoom

  const handleZoomChange = useCallback(
    (nextZoom: number): void => {
      setZoomState({ url, zoom: nextZoom })
    },
    [url]
  )

  const handleLoadError = useCallback(
    (error: Error): void => {
      LOG.error(`Client Error: PDF source error - ${url}`)
      // As in the media elements, the URL goes only in `source`. The error
      // name (e.g. "InvalidPDFException") categorizes the failure without
      // repeating the URL, which pdf.js error messages can contain.
      endpoints.sendClientErrorToHost(
        "Pdf",
        "PDF failed to load",
        error.name,
        url
      )
    },
    [endpoints, url]
  )

  return (
    <PdfDocumentView
      // Loading state, errors, and page sizes belong to one document.
      key={url}
      url={url}
      fileName={element.fileName}
      zoom={zoom}
      onZoomChange={handleZoomChange}
      withCredentials={withCredentials}
      accessibleName={accessibleName}
      disableFullscreenMode={disableFullscreenMode}
      onLoadError={handleLoadError}
    />
  )
}

export default memo(withFullScreenWrapper(Pdf))
