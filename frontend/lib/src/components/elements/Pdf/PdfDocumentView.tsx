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

import {
  memo,
  type ReactElement,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"

import { Minus, Plus } from "@emotion-icons/open-iconic"
import {
  measureElement as measureVirtualItem,
  useVirtualizer,
  type Virtualizer,
} from "@tanstack/react-virtual"
import { Document, Page, PasswordResponses, pdfjs } from "react-pdf"

import { DynamicIcon } from "~lib/components/shared/Icon/DynamicIcon"
import Icon from "~lib/components/shared/Icon/Icon"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import useTimeout from "~lib/hooks/useTimeout"
import { convertRemToPx } from "~lib/theme/utils"

import {
  getPdfLoadErrorMessage,
  PDF_PASSWORD_CANCELLED_MESSAGE,
  type PdfLoadErrorMessage,
} from "./getPdfLoadErrorMessage"
import { getPdfjsDataUrls, PDFJS_WORKER_SRC } from "./pdfjsAssets"
import {
  StyledPdfContainer,
  StyledPdfDocument,
  StyledPdfErrorIcon,
  StyledPdfErrorTitle,
  StyledPdfMessage,
  StyledPdfPageFrame,
  StyledPdfPageList,
  StyledPdfPagePlaceholder,
  StyledPdfScrollArea,
  StyledPdfVirtualPage,
  StyledPdfZoomButton,
  StyledPdfZoomControls,
} from "./styled-components"

// Point pdf.js at the bundled worker. This must run after react-pdf's module,
// which sets its own default workerSrc when it is first evaluated.
pdfjs.GlobalWorkerOptions.workerSrc = PDFJS_WORKER_SRC

export const DEFAULT_ZOOM = 1
const MIN_ZOOM = 0.5
const MAX_ZOOM = 3
const ZOOM_STEP = 0.25

/** Password prompt texts, by the reason pdf.js asks (react-pdf's defaults). */
const PASSWORD_PROMPTS: Record<number, string> = {
  [PasswordResponses.NEED_PASSWORD]:
    "Enter the password to open this PDF file.",
  [PasswordResponses.INCORRECT_PASSWORD]:
    "Invalid password. Please try again.",
}

/** Hide the zoom controls after this long without pointer movement. */
const ZOOM_CONTROLS_INACTIVITY_TIMEOUT_MS = 5000

/** Pages rendered above and below the visible ones. */
const VIRTUAL_OVERSCAN = 3

/**
 * Page size at zoom 1, in CSS pixels, assumed until a page reports its own.
 * Roughly US Letter (612 x 792).
 */
const DEFAULT_PAGE_WIDTH = 612
const DEFAULT_PAGE_HEIGHT = 800

/** Page size in CSS pixels at zoom 1. */
interface PageSize {
  width: number
  height: number
}

interface PdfDocumentViewProps {
  /** Resolved URL pdf.js fetches the document from. */
  url: string
  zoom: number
  onZoomChange: (zoom: number) => void
  /** Whether pdf.js sends credentials with the document request. */
  withCredentials: boolean
  /** Accessible name for the viewer region; omitted when unset. */
  accessibleName?: string
  onLoadError: (error: Error) => void
}

/**
 * Renders one PDF document: loading and error states, the zoom controls, and
 * the pages, virtualized so long documents only render the visible ones.
 * Give it a `key` per document, so loading state and page sizes reset when
 * the document changes.
 */
function PdfDocumentView({
  url,
  zoom,
  onZoomChange,
  withCredentials,
  accessibleName,
  onLoadError,
}: Readonly<PdfDocumentViewProps>): ReactElement {
  const theme = useEmotionTheme()
  const [numPages, setNumPages] = useState(0)
  const [isLoading, setIsLoading] = useState(true)
  const [loadError, setLoadError] = useState<PdfLoadErrorMessage | null>(null)
  const [areZoomControlsVisible, setAreZoomControlsVisible] = useState(false)
  /** Sizes of the pages that have loaded, by page index. */
  const [pageSizes, setPageSizes] = useState<ReadonlyMap<number, PageSize>>(
    () => new Map()
  )
  const [scrollAreaWidth, setScrollAreaWidth] = useState(0)

  const scrollAreaRef = useRef<HTMLDivElement>(null)
  /** Whether the pointer is on the zoom controls (only possible while shown). */
  const isPointerOnZoomControlsRef = useRef(false)

  const { pageGapPx, minPageOffsetPx } = useMemo(
    () => ({
      pageGapPx: convertRemToPx(theme.spacing.md),
      minPageOffsetPx: convertRemToPx(theme.spacing.lg),
    }),
    [theme.spacing.md, theme.spacing.lg]
  )

  // react-pdf reloads the document whenever `options` changes identity.
  const pdfOptions = useMemo(
    () => ({
      ...getPdfjsDataUrls(),
      cMapPacked: true,
      // Skips pdf.js's `new Function` font compiler, so fonts in untrusted
      // PDFs (such as uploads) never become code. Output is unchanged.
      isEvalSupported: false,
      withCredentials,
    }),
    [withCredentials]
  )

  const averagePageHeight = useMemo(() => {
    if (pageSizes.size === 0) {
      return DEFAULT_PAGE_HEIGHT
    }
    let totalHeight = 0
    for (const { height } of pageSizes.values()) {
      totalHeight += height
    }
    return Math.round(totalHeight / pageSizes.size)
  }, [pageSizes])

  const estimateSize = useCallback(
    (index: number): number =>
      (pageSizes.get(index)?.height ?? averagePageHeight) * zoom + pageGapPx,
    [pageSizes, averagePageHeight, zoom, pageGapPx]
  )

  const measureElement = useCallback(
    (
      element: Element,
      entry: ResizeObserverEntry | undefined,
      instance: Virtualizer<HTMLDivElement, Element>
    ): number => {
      const index = Number(element.getAttribute("data-index"))
      // A page still loading shows a placeholder, whose size says nothing
      // about the page, so keep the estimate until the page has loaded.
      return pageSizes.has(index)
        ? measureVirtualItem(element, entry, instance)
        : estimateSize(index)
    },
    [pageSizes, estimateSize]
  )

  const getScrollElement = useCallback(() => scrollAreaRef.current, [])

  // The virtualizer is a mutable instance by design. This component doesn't
  // rely on React Compiler memoization, so skipping it is fine.
  // eslint-disable-next-line react-hooks/incompatible-library
  const virtualizer = useVirtualizer({
    count: numPages,
    getScrollElement,
    estimateSize,
    measureElement,
    overscan: VIRTUAL_OVERSCAN,
  })

  // Every page changes size with the zoom. Re-measure before paint so pages
  // don't overlap or leave gaps for a frame.
  useLayoutEffect(() => {
    virtualizer.measure()
  }, [zoom, virtualizer])

  // Track the scroll area's width to center the pages. A ResizeObserver also
  // catches the width a viewer gets once a collapsed expander or an inactive
  // tab around it opens.
  useEffect(() => {
    const scrollArea = scrollAreaRef.current
    if (!scrollArea) {
      return
    }
    const observer = new ResizeObserver(entries => {
      const entry = entries.at(-1)
      if (entry !== undefined) {
        setScrollAreaWidth(entry.contentRect.width)
      }
    })
    observer.observe(scrollArea)
    return () => {
      observer.disconnect()
    }
  }, [])

  const handleInactivityTimeout = useCallback(() => {
    setAreZoomControlsVisible(false)
  }, [])
  const { clear: clearInactivityTimeout, restart: restartInactivityTimeout } =
    useTimeout(handleInactivityTimeout, ZOOM_CONTROLS_INACTIVITY_TIMEOUT_MS, {
      autoStart: false,
    })

  const handleMouseEnter = (): void => {
    setAreZoomControlsVisible(true)
    restartInactivityTimeout()
  }

  const handleMouseMove = (): void => {
    if (areZoomControlsVisible) {
      restartInactivityTimeout()
    }
  }

  const hideZoomControls = (): void => {
    setAreZoomControlsVisible(false)
    clearInactivityTimeout()
  }

  const handleZoomControlsMouseEnter = (): void => {
    isPointerOnZoomControlsRef.current = true
  }

  const handleZoomControlsMouseLeave = (): void => {
    isPointerOnZoomControlsRef.current = false
  }

  const handleScroll = (): void => {
    // Scrolling hides the controls unless the pointer is on them: zooming
    // resizes the pages, which can scroll the document under the buttons.
    if (!isPointerOnZoomControlsRef.current) {
      hideZoomControls()
    }
  }

  // A cancelled prompt shows an error, and the error state unmounts the
  // Document, which stops the load. react-pdf's default handler passes the
  // cancel on to pdf.js, which asks again right away, endlessly.
  const handlePassword = useCallback(
    (callback: (password: string | null) => void, reason: number): void => {
      const password = window.prompt(
        PASSWORD_PROMPTS[reason] ??
          PASSWORD_PROMPTS[PasswordResponses.NEED_PASSWORD]
      )
      if (password === null) {
        setIsLoading(false)
        setLoadError(PDF_PASSWORD_CANCELLED_MESSAGE)
        return
      }
      callback(password)
    },
    []
  )

  const handleDocumentLoadSuccess = useCallback(
    ({ numPages: loadedNumPages }: { numPages: number }): void => {
      setNumPages(loadedNumPages)
      setIsLoading(false)
      setLoadError(null)
    },
    []
  )

  const handleDocumentLoadError = useCallback(
    (error: Error): void => {
      setIsLoading(false)
      setLoadError(getPdfLoadErrorMessage(error))
      onLoadError(error)
    },
    [onLoadError]
  )

  const handlePageLoadSuccess = useCallback(
    (
      pageIndex: number,
      page: { originalWidth: number; originalHeight: number }
    ): void => {
      const { originalWidth: width, originalHeight: height } = page
      setPageSizes(prev => {
        const known = prev.get(pageIndex)
        // react-pdf reports a page again on every zoom change.
        if (known?.width === width && known.height === height) {
          return prev
        }
        return new Map(prev).set(pageIndex, { width, height })
      })
    },
    []
  )

  const handleZoomIn = (): void => {
    onZoomChange(Math.min(MAX_ZOOM, zoom + ZOOM_STEP))
  }

  const handleZoomOut = (): void => {
    onZoomChange(Math.max(MIN_ZOOM, zoom - ZOOM_STEP))
  }

  const canZoomIn = zoom < MAX_ZOOM
  const canZoomOut = zoom > MIN_ZOOM

  return (
    <StyledPdfContainer
      className="stPdf"
      data-testid="stPdf"
      // A bare div with aria-label may not expose a name in all assistive
      // technologies, so set role="region" only when alt is provided.
      role={accessibleName === undefined ? undefined : "region"}
      aria-label={accessibleName}
      onMouseEnter={handleMouseEnter}
      onMouseMove={handleMouseMove}
      onMouseLeave={hideZoomControls}
    >
      {!isLoading && !loadError && (
        <StyledPdfZoomControls
          data-testid="stPdfZoomControls"
          isVisible={areZoomControlsVisible}
          onMouseEnter={handleZoomControlsMouseEnter}
          onMouseLeave={handleZoomControlsMouseLeave}
        >
          <StyledPdfZoomButton
            type="button"
            aria-label="Zoom in"
            title="Zoom in"
            disabled={!canZoomIn}
            onClick={handleZoomIn}
          >
            <Icon content={Plus} size="sm" />
          </StyledPdfZoomButton>
          <StyledPdfZoomButton
            type="button"
            aria-label="Zoom out"
            title="Zoom out"
            disabled={!canZoomOut}
            onClick={handleZoomOut}
          >
            <Icon content={Minus} size="sm" />
          </StyledPdfZoomButton>
        </StyledPdfZoomControls>
      )}

      <StyledPdfScrollArea
        ref={scrollAreaRef}
        data-testid="stPdfContent"
        onScroll={handleScroll}
      >
        {isLoading && (
          <StyledPdfMessage data-testid="stPdfLoading">
            <DynamicIcon iconValue="spinner" size="twoXL" />
            <div>Loading PDF...</div>
          </StyledPdfMessage>
        )}

        {loadError ? (
          <StyledPdfMessage data-testid="stPdfError" role="alert">
            <StyledPdfErrorIcon aria-hidden="true">⚠️</StyledPdfErrorIcon>
            <StyledPdfErrorTitle>{loadError.title}</StyledPdfErrorTitle>
            <div>{loadError.help}</div>
          </StyledPdfMessage>
        ) : (
          <StyledPdfDocument>
            <Document
              file={url}
              options={pdfOptions}
              onLoadSuccess={handleDocumentLoadSuccess}
              onLoadError={handleDocumentLoadError}
              onPassword={handlePassword}
              loading=""
              error=""
            >
              {numPages > 0 && (
                <StyledPdfPageList
                  style={{ height: `${virtualizer.getTotalSize()}px` }}
                >
                  {virtualizer.getVirtualItems().map(virtualItem => {
                    const pageIndex = virtualItem.index
                    const pageNumber = pageIndex + 1
                    const pageWidth =
                      (pageSizes.get(pageIndex)?.width ?? DEFAULT_PAGE_WIDTH) *
                      zoom
                    const leftOffset = Math.max(
                      minPageOffsetPx,
                      (scrollAreaWidth - pageWidth) / 2
                    )

                    return (
                      <StyledPdfVirtualPage
                        key={virtualItem.key}
                        // The virtualizer reads data-index to match a
                        // measured element to its item.
                        data-index={pageIndex}
                        ref={virtualizer.measureElement}
                        // Inline, because an Emotion prop would generate a
                        // CSS class for every distinct position and width.
                        style={{
                          left: `${leftOffset}px`,
                          width: `${pageWidth}px`,
                          transform: `translateY(${virtualItem.start}px)`,
                        }}
                      >
                        <StyledPdfPageFrame>
                          <Page
                            pageNumber={pageNumber}
                            scale={zoom}
                            renderTextLayer={false}
                            renderAnnotationLayer={false}
                            onLoadSuccess={page => {
                              handlePageLoadSuccess(pageIndex, page)
                            }}
                            loading={
                              <StyledPdfPagePlaceholder
                                heightPx={averagePageHeight * zoom}
                              >
                                Loading page {pageNumber}...
                              </StyledPdfPagePlaceholder>
                            }
                          />
                        </StyledPdfPageFrame>
                      </StyledPdfVirtualPage>
                    )
                  })}
                </StyledPdfPageList>
              )}
            </Document>
          </StyledPdfDocument>
        )}
      </StyledPdfScrollArea>
    </StyledPdfContainer>
  )
}

export default memo(PdfDocumentView)
