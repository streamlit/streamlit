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

import { memo, type ReactElement, useCallback, useEffect, useRef } from "react"

import { Page, type PageProps } from "react-pdf"

// The text layer makes the page text selectable and readable by assistive
// technologies; the annotation layer makes links clickable and focusable.
// Both are positioned over the canvas, so they don't change the page size.
import "react-pdf/dist/Page/AnnotationLayer.css"
import "react-pdf/dist/Page/TextLayer.css"

import { nameExternalLinks } from "./nameExternalLinks"
import {
  StyledPdfPageFrame,
  StyledPdfPagePlaceholder,
} from "./styled-components"

/** Page size in CSS pixels at zoom 1, as react-pdf reports it on load. */
export interface PdfPageSize {
  originalWidth: number
  originalHeight: number
}

interface PdfPageProps {
  pageIndex: number
  zoom: number
  /** Height of the placeholder shown while the page loads, in CSS pixels. */
  placeholderHeightPx: number
  /** Highlights search matches; undefined renders the plain text. */
  customTextRenderer: PageProps["customTextRenderer"]
  onLoadSuccess: (pageIndex: number, page: PdfPageSize) => void
  onTextLayerRendered: (pageIndex: number) => void
}

/**
 * One page: the canvas plus its text and annotation layers.
 *
 * react-pdf re-renders a text layer whenever its callbacks change identity,
 * so this component binds the page index into stable callbacks.
 */
function PdfPage({
  pageIndex,
  zoom,
  placeholderHeightPx,
  customTextRenderer,
  onLoadSuccess,
  onTextLayerRendered,
}: Readonly<PdfPageProps>): ReactElement {
  const pageNumber = pageIndex + 1

  const handleLoadSuccess = useCallback(
    (page: PdfPageSize): void => {
      onLoadSuccess(pageIndex, page)
    },
    [onLoadSuccess, pageIndex]
  )

  const handleTextLayerRendered = useCallback((): void => {
    onTextLayerRendered(pageIndex)
  }, [onTextLayerRendered, pageIndex])

  const frameRef = useRef<HTMLDivElement>(null)
  // pdf.js adds the annotation layer's links asynchronously, after react-pdf
  // reports the layer as rendered, and again on every zoom change. Name them
  // whenever they appear.
  useEffect(() => {
    const frame = frameRef.current
    if (!frame) {
      return
    }
    const observer = new MutationObserver(() => {
      nameExternalLinks(frame)
    })
    observer.observe(frame, { childList: true, subtree: true })
    return () => {
      observer.disconnect()
    }
  }, [])

  return (
    <StyledPdfPageFrame ref={frameRef}>
      <Page
        pageNumber={pageNumber}
        scale={zoom}
        renderTextLayer
        renderAnnotationLayer
        // Form fields would be editable but never reach the app.
        renderForms={false}
        customTextRenderer={customTextRenderer}
        onLoadSuccess={handleLoadSuccess}
        onRenderTextLayerSuccess={handleTextLayerRendered}
        loading={
          <StyledPdfPagePlaceholder heightPx={placeholderHeightPx}>
            Loading page {pageNumber}...
          </StyledPdfPagePlaceholder>
        }
      />
    </StyledPdfPageFrame>
  )
}

export default memo(PdfPage)
