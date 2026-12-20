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

import type { ReactElement, ReactNode } from "react"

import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import userEvent, {
  PointerEventsCheckLevel,
} from "@testing-library/user-event"
import { pdfjs } from "react-pdf"
import type { MockInstance } from "vitest"

import { Pdf as PdfProto } from "@streamlit/protobuf"

import { mockEndpoints } from "~lib/mocks/mocks"
import type { StreamlitEndpoints } from "~lib/StreamlitEndpoints"
import { render, renderWithContexts } from "~lib/test_util"

import Pdf, { type PdfProps } from "./Pdf"
import { PDF_SEARCH_CURRENT_MATCH_CLASS } from "./pdfSearchText"

vi.mock("@streamlit/utils", async () => {
  const actual = await vi.importActual("@streamlit/utils")
  return {
    ...actual,
    get StreamlitConfig() {
      return globalThis.__mockStreamlitConfig
    },
  }
})

/** The parts of a pdf.js document the viewer uses. */
interface MockPdfDocument {
  numPages: number
  getData: () => Promise<Uint8Array>
  getPage: (pageNumber: number) => Promise<{
    getTextContent: () => Promise<{ items: { str: string }[] }>
  }>
}

interface MockDocumentProps {
  file: string
  options: Record<string, unknown>
  onLoadSuccess: (pdf: MockPdfDocument) => void
  onLoadError: (error: Error) => void
  onPassword: (
    callback: (password: string | null) => void,
    reason: number
  ) => void
  externalLinkTarget?: string
  externalLinkRel?: string
  onItemClick?: (args: { pageIndex: number; pageNumber: number }) => void
  children?: ReactNode
}

type MockTextRenderer = (props: {
  pageIndex: number
  pageNumber: number
  itemIndex: number
  str: string
}) => string

interface MockPageProps {
  pageNumber: number
  scale: number
  renderTextLayer?: boolean
  renderAnnotationLayer?: boolean
  renderForms?: boolean
  customTextRenderer?: MockTextRenderer
  onLoadSuccess: (page: {
    originalWidth: number
    originalHeight: number
  }) => void
  onRenderTextLayerSuccess?: () => void
  loading: ReactNode
}

/**
 * Controls the mocked react-pdf: whether documents and pages load on mount,
 * the error a document fails with, each page's text items, and the props
 * each component received.
 */
const mockPdf = vi.hoisted(() => ({
  autoLoadDocument: true,
  autoLoadPages: true,
  numPages: 3,
  loadError: null as Error | null,
  /** Text items of each page, by page index. */
  pageTexts: [] as string[][],
  /** While set, reading page text waits for this promise. */
  textGate: null as Promise<void> | null,
  /** Number of `getTextContent()` calls. */
  textReads: 0,
  getData: vi.fn(() => Promise.resolve(new Uint8Array([37, 80, 68, 70]))),
  documentMounts: 0,
  documentProps: [] as MockDocumentProps[],
  pageProps: [] as MockPageProps[],
}))

/** Creates a document whose pages return the text in `mockPdf.pageTexts`. */
const createMockDocument = vi.hoisted(
  () =>
    (numPages: number): MockPdfDocument => ({
      numPages,
      getData: mockPdf.getData,
      getPage: pageNumber =>
        Promise.resolve({
          getTextContent: async () => {
            mockPdf.textReads += 1
            if (mockPdf.textGate) {
              await mockPdf.textGate
            }
            const texts = mockPdf.pageTexts[pageNumber - 1] ?? []
            return { items: texts.map(str => ({ str })) }
          },
        }),
    })
)

vi.mock("react-pdf", async () => {
  const { useEffect, useLayoutEffect, useRef } = await import("react")

  function Document(props: MockDocumentProps): ReactElement {
    mockPdf.documentProps.push(props)
    const { file, onLoadError, onLoadSuccess } = props
    useEffect(() => {
      mockPdf.documentMounts += 1
    }, [])
    useEffect(() => {
      if (mockPdf.loadError) {
        onLoadError(mockPdf.loadError)
      } else if (mockPdf.autoLoadDocument) {
        onLoadSuccess(createMockDocument(mockPdf.numPages))
      }
      // Load once per file, as react-pdf does.
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [file])
    return <div data-testid="mockPdfDocument">{props.children}</div>
  }

  function Page(props: MockPageProps): ReactElement {
    mockPdf.pageProps.push(props)
    const {
      pageNumber,
      scale,
      onLoadSuccess,
      customTextRenderer,
      onRenderTextLayerSuccess,
    } = props
    const textLayerRef = useRef<HTMLDivElement>(null)
    useEffect(() => {
      if (mockPdf.autoLoadPages) {
        onLoadSuccess({ originalWidth: 612, originalHeight: 792 })
      }
      // react-pdf reports the page on load and on every scale change.
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [scale])
    // Like react-pdf, (re)render the text layer outside React whenever the
    // renderer or the success callback changes, then report success. The
    // renderer's output is inserted as HTML, so escaping is its job.
    useLayoutEffect(() => {
      const layer = textLayerRef.current
      if (!layer || !mockPdf.autoLoadPages) {
        return
      }
      const spans = (mockPdf.pageTexts[pageNumber - 1] ?? []).map(
        (str, itemIndex) => {
          const span = document.createElement("span")
          if (customTextRenderer) {
            span.innerHTML = customTextRenderer({
              pageIndex: pageNumber - 1,
              pageNumber,
              itemIndex,
              str,
            })
          } else {
            span.textContent = str
          }
          return span
        }
      )
      layer.replaceChildren(...spans)
      onRenderTextLayerSuccess?.()
    }, [customTextRenderer, onRenderTextLayerSuccess, pageNumber, scale])
    return (
      <div data-page-number={pageNumber} data-scale={scale}>
        {mockPdf.autoLoadPages ? `Page ${pageNumber}` : props.loading}
        <div data-testid="mockTextLayer" ref={textLayerRef} />
      </div>
    )
  }

  return {
    Document,
    Page,
    PasswordResponses: { NEED_PASSWORD: 1, INCORRECT_PASSWORD: 2 },
    pdfjs: { GlobalWorkerOptions: { workerSrc: "" } },
  }
})

interface MockVirtualizerOptions {
  count: number
  estimateSize: (index: number) => number
  measureElement: (
    element: Element,
    entry: ResizeObserverEntry | undefined,
    instance: unknown
  ) => number
}

/** A virtualizer that shows up to three items, the way a viewport would. */
const mockVirtualizer = vi.hoisted(() => {
  const state = { options: null as MockVirtualizerOptions | null }
  const instance = {
    measure: vi.fn(),
    measureElement: vi.fn(),
    scrollToIndex: vi.fn(),
    getTotalSize: (): number => (state.options?.count ?? 0) * 800,
    getVirtualItems: (): {
      key: number
      index: number
      start: number
    }[] =>
      Array.from(
        { length: Math.min(state.options?.count ?? 0, 3) },
        (_, index) => ({ key: index, index, start: index * 800 })
      ),
  }
  return { state, instance, defaultMeasureElement: vi.fn(() => 900) }
})

vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: (options: MockVirtualizerOptions) => {
    mockVirtualizer.state.options = options
    return mockVirtualizer.instance
  },
  measureElement: mockVirtualizer.defaultMeasureElement,
}))

const MEDIA_URL = "/media/doc.pdf"
const BUILT_MEDIA_URL = "http://localhost:8501/media/doc.pdf"

const lastDocumentProps = (): MockDocumentProps => {
  const props = mockPdf.documentProps.at(-1)
  if (!props) {
    throw new Error("Expected the Document to have rendered")
  }
  return props
}

const lastPageProps = (pageNumber?: number): MockPageProps => {
  const props = mockPdf.pageProps.findLast(
    page => pageNumber === undefined || page.pageNumber === pageNumber
  )
  if (!props) {
    throw new Error("Expected a Page to have rendered")
  }
  return props
}

/**
 * user-event dispatches `mouseout` without a `relatedTarget`, so moving the
 * pointer onto a zoom button makes React fire `onMouseLeave` on the viewer
 * and hide the controls for a moment. Browsers set `relatedTarget`, so this
 * skips the resulting pointer-events check. Visibility has its own tests.
 */
const setupUser = (): ReturnType<typeof userEvent.setup> =>
  userEvent.setup({ pointerEventsCheck: PointerEventsCheckLevel.Never })

const getVirtualizerOptions = (): MockVirtualizerOptions => {
  const { options } = mockVirtualizer.state
  if (!options) {
    throw new Error("Expected the virtualizer to have been created")
  }
  return options
}

const makeEndpoints = (
  overrides: Partial<StreamlitEndpoints> = {}
): StreamlitEndpoints =>
  mockEndpoints({
    buildMediaURL: vi.fn((url: string) =>
      url.startsWith("/media/") ? `http://localhost:8501${url}` : url
    ),
    buildDownloadUrl: vi.fn((url: string) =>
      url.startsWith("/media/") ? `https://downloads.example.com${url}` : url
    ),
    ...overrides,
  })

const getProps = (
  elementProps: Partial<PdfProto> = {},
  endpoints: StreamlitEndpoints = makeEndpoints()
): PdfProps => ({
  element: PdfProto.create({ url: MEDIA_URL, ...elementProps }),
  endpoints,
})

describe("Pdf", () => {
  beforeEach(() => {
    mockPdf.autoLoadDocument = true
    mockPdf.autoLoadPages = true
    mockPdf.numPages = 3
    mockPdf.loadError = null
    mockPdf.pageTexts = []
    mockPdf.textGate = null
    mockPdf.textReads = 0
    mockPdf.getData.mockClear()
    mockPdf.documentMounts = 0
    mockPdf.documentProps = []
    mockPdf.pageProps = []
    mockVirtualizer.state.options = null
    mockVirtualizer.instance.measure.mockClear()
    mockVirtualizer.instance.scrollToIndex.mockClear()
    mockVirtualizer.defaultMeasureElement.mockClear()
  })

  afterEach(() => {
    globalThis.__mockStreamlitConfig = {}
  })

  it("renders the viewer with its class and test ID", () => {
    render(<Pdf {...getProps()} />)

    const viewer = screen.getByTestId("stPdf")
    expect(viewer).toBeVisible()
    expect(viewer).toHaveClass("stPdf")
    expect(screen.getByTestId("stPdfContent")).toBeVisible()
  })

  it("shows the loading state until the document loads", () => {
    mockPdf.autoLoadDocument = false
    render(<Pdf {...getProps()} />)

    expect(screen.getByTestId("stPdfLoading")).toBeVisible()
    expect(screen.getByText("Loading PDF...")).toBeVisible()
    expect(
      screen.queryByRole("button", { name: "Zoom in" })
    ).not.toBeInTheDocument()

    act(() => {
      lastDocumentProps().onLoadSuccess(createMockDocument(2))
    })

    expect(screen.queryByTestId("stPdfLoading")).not.toBeInTheDocument()
    expect(screen.getByText("Page 1")).toBeVisible()
    expect(screen.getByText("Page 2")).toBeVisible()
    expect(screen.queryByText("Page 3")).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Zoom in" })).toBeInTheDocument()
  })

  it("renders the virtualized pages with their index and page number", () => {
    const { container } = render(<Pdf {...getProps()} />)

    for (const index of [0, 1, 2]) {
      const item = container.querySelector(`[data-index="${index}"]`)
      expect(item).toBeVisible()
      expect(
        item?.querySelector(`[data-page-number="${index + 1}"]`)
      ).toBeVisible()
    }
    expect(getVirtualizerOptions().count).toBe(3)
    expect(lastPageProps()).toMatchObject({ scale: 1 })
  })

  it("shows a placeholder while a page loads", () => {
    mockPdf.autoLoadPages = false
    render(<Pdf {...getProps()} />)

    expect(screen.getByText("Loading page 1...")).toBeVisible()
    expect(screen.queryByText("Page 1")).not.toBeInTheDocument()
  })

  it("loads the media URL built by buildMediaURL", () => {
    const endpoints = makeEndpoints()
    render(<Pdf {...getProps({}, endpoints)} />)

    expect(endpoints.buildMediaURL).toHaveBeenCalledWith(MEDIA_URL)
    expect(endpoints.buildDownloadUrl).not.toHaveBeenCalled()
    expect(lastDocumentProps().file).toBe(BUILT_MEDIA_URL)
  })

  it("passes external URLs through unchanged", () => {
    render(<Pdf {...getProps({ url: "https://example.com/doc.pdf" })} />)

    expect(lastDocumentProps().file).toBe("https://example.com/doc.pdf")
  })

  it("loads media from DOWNLOAD_ASSETS_BASE_URL when the host sets it", () => {
    globalThis.__mockStreamlitConfig.DOWNLOAD_ASSETS_BASE_URL =
      "https://downloads.example.com"
    const endpoints = makeEndpoints()
    render(<Pdf {...getProps({}, endpoints)} />)

    expect(endpoints.buildDownloadUrl).toHaveBeenCalledWith(MEDIA_URL)
    expect(endpoints.buildMediaURL).not.toHaveBeenCalled()
    expect(lastDocumentProps().file).toBe(
      "https://downloads.example.com/media/doc.pdf"
    )
  })

  it("configures the pdf.js worker, CMaps, standard fonts, and eval", () => {
    render(<Pdf {...getProps()} />)

    const { workerSrc } = pdfjs.GlobalWorkerOptions
    expect(workerSrc).toMatch(/pdfjs-dist\/build\/pdf\.worker\.min\.mjs$/)

    const workerUrl = new URL(workerSrc, document.baseURI)
    expect(lastDocumentProps().options).toEqual({
      cMapUrl: new URL("../cmaps/", workerUrl).href,
      cMapPacked: true,
      standardFontDataUrl: new URL("../standard_fonts/", workerUrl).href,
      isEvalSupported: false,
      withCredentials: false,
    })
    expect(lastDocumentProps().options.cMapUrl).toMatch(/pdfjs-dist\/cmaps\/$/)
    expect(lastDocumentProps().options.standardFontDataUrl).toMatch(
      /pdfjs-dist\/standard_fonts\/$/
    )
  })

  it.each([
    { mode: "use-credentials" as const, url: MEDIA_URL, expected: true },
    { mode: "anonymous" as const, url: MEDIA_URL, expected: false },
    { mode: undefined, url: MEDIA_URL, expected: false },
    {
      mode: "use-credentials" as const,
      url: "https://example.com/doc.pdf",
      expected: false,
    },
  ])(
    "sets withCredentials=$expected for $mode and $url",
    ({ mode, url, expected }) => {
      globalThis.__mockStreamlitConfig.BACKEND_BASE_URL =
        "http://localhost:8501"
      renderWithContexts(<Pdf {...getProps({ url })} />, {
        libConfigContext: { resourceCrossOriginMode: mode },
      })

      expect(lastDocumentProps().options.withCredentials).toBe(expected)
    }
  )

  it("names the viewer region after alt", () => {
    render(<Pdf {...getProps({ alt: "  Q3 2026 financial report " })} />)

    const viewer = screen.getByRole("region", {
      name: "Q3 2026 financial report",
    })
    expect(viewer).toBe(screen.getByTestId("stPdf"))
  })

  it.each([
    ["omitted", undefined],
    ["empty", ""],
    ["blank", "   "],
  ])("has no role or accessible name when alt is %s", (_label, alt) => {
    render(<Pdf {...getProps(alt === undefined ? {} : { alt })} />)

    const viewer = screen.getByTestId("stPdf")
    expect(viewer).not.toHaveAttribute("role")
    expect(viewer).not.toHaveAttribute("aria-label")
    expect(screen.queryByRole("region")).not.toBeInTheDocument()
  })

  describe("load errors", () => {
    it.each([
      [
        "Invalid PDF structure.",
        "Invalid PDF file",
        "The file doesn't appear to be a valid PDF. Please check that the file is not corrupted and is actually a PDF document.",
      ],
      [
        "Failed to fetch",
        "Network error loading PDF",
        "Unable to download the PDF. This could be due to network issues or CORS restrictions. Please check your internet connection.",
      ],
      ["Boom", "Unable to load PDF", "Error details: Boom"],
    ])("shows a friendly message for %j", (message, title, help) => {
      mockPdf.loadError = new Error(message)
      render(<Pdf {...getProps()} />)

      const errorState = screen.getByTestId("stPdfError")
      expect(errorState).toBeVisible()
      // Screen readers announce the error that replaces the loading state.
      expect(screen.getByRole("alert")).toHaveTextContent(title)
      expect(screen.getByText(title)).toBeVisible()
      expect(screen.getByText(help)).toBeVisible()
      expect(screen.queryByTestId("stPdfLoading")).not.toBeInTheDocument()
      expect(screen.queryByTestId("mockPdfDocument")).not.toBeInTheDocument()
      expect(
        screen.queryByRole("button", { name: "Zoom in" })
      ).not.toBeInTheDocument()
    })

    it("reports the error name, not its message, to the host once", () => {
      const endpoints = makeEndpoints()
      const error = new Error(
        `Unexpected server response (403) while retrieving PDF "${BUILT_MEDIA_URL}?token=secret".`
      )
      error.name = "ResponseException"
      mockPdf.loadError = error
      render(<Pdf {...getProps({}, endpoints)} />)

      expect(endpoints.sendClientErrorToHost).toHaveBeenCalledTimes(1)
      expect(endpoints.sendClientErrorToHost).toHaveBeenCalledWith(
        "Pdf",
        "PDF failed to load",
        "ResponseException",
        BUILT_MEDIA_URL
      )
      expect(
        JSON.stringify(vi.mocked(endpoints.sendClientErrorToHost).mock.calls)
      ).not.toContain("token=secret")
    })

    it("does not report successful loads", () => {
      const endpoints = makeEndpoints()
      render(<Pdf {...getProps({}, endpoints)} />)

      expect(endpoints.sendClientErrorToHost).not.toHaveBeenCalled()
      expect(screen.queryByTestId("stPdfError")).not.toBeInTheDocument()
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    })
  })

  describe("password-protected documents", () => {
    afterEach(() => {
      vi.restoreAllMocks()
    })

    it.each([
      [1, "Enter the password to open this PDF file."],
      [2, "Invalid password. Please try again."],
    ])("passes the entered password on (reason %d)", (reason, promptText) => {
      mockPdf.autoLoadDocument = false
      const promptSpy = vi.spyOn(window, "prompt").mockReturnValue("secret")
      const callback = vi.fn()
      render(<Pdf {...getProps()} />)

      act(() => {
        lastDocumentProps().onPassword(callback, reason)
      })

      expect(promptSpy).toHaveBeenCalledWith(promptText)
      expect(callback).toHaveBeenCalledWith("secret")
      expect(screen.getByTestId("stPdfLoading")).toBeVisible()
      expect(screen.queryByTestId("stPdfError")).not.toBeInTheDocument()
    })

    it("shows an error instead of asking again when the prompt is cancelled", () => {
      mockPdf.autoLoadDocument = false
      const endpoints = makeEndpoints()
      vi.spyOn(window, "prompt").mockReturnValue(null)
      const callback = vi.fn()
      render(<Pdf {...getProps({}, endpoints)} />)

      act(() => {
        lastDocumentProps().onPassword(callback, 1)
      })

      expect(callback).not.toHaveBeenCalled()
      expect(screen.getByText("Password-protected PDF")).toBeVisible()
      expect(screen.queryByTestId("stPdfLoading")).not.toBeInTheDocument()
      // Unmounting the Document stops pdf.js from asking again.
      expect(screen.queryByTestId("mockPdfDocument")).not.toBeInTheDocument()
      expect(endpoints.sendClientErrorToHost).not.toHaveBeenCalled()
    })
  })

  describe("zoom", () => {
    it("shows the controls only while hovering", async () => {
      const user = userEvent.setup()
      render(<Pdf {...getProps()} />)

      const zoomIn = screen.getByRole("button", { name: "Zoom in" })
      expect(zoomIn).not.toBeVisible()

      await user.hover(screen.getByTestId("stPdf"))
      expect(zoomIn).toBeVisible()
      expect(screen.getByRole("button", { name: "Zoom out" })).toBeVisible()

      await user.unhover(screen.getByTestId("stPdf"))
      expect(zoomIn).not.toBeVisible()
    })

    it("keeps the hidden controls reachable by keyboard", async () => {
      // JSDOM doesn't apply `:focus-visible` styles, so the E2E test covers
      // the controls showing on focus.
      const user = userEvent.setup()
      render(<Pdf {...getProps()} />)

      // The zoom buttons follow the element toolbar's actions.
      screen.getByRole("button", { name: "Fullscreen" }).focus()
      await user.tab()
      const zoomIn = screen.getByRole("button", { name: "Zoom in" })
      expect(zoomIn).toHaveFocus()

      await user.keyboard("{Enter}")
      expect(lastPageProps().scale).toBe(1.25)

      await user.tab()
      expect(screen.getByRole("button", { name: "Zoom out" })).toHaveFocus()
    })

    it("scales the pages in steps of 0.25", async () => {
      const user = setupUser()
      render(<Pdf {...getProps()} />)
      await user.hover(screen.getByTestId("stPdf"))

      await user.click(screen.getByRole("button", { name: "Zoom in" }))
      expect(lastPageProps().scale).toBe(1.25)
      expect(mockVirtualizer.instance.measure).toHaveBeenCalled()

      await user.click(screen.getByRole("button", { name: "Zoom out" }))
      await user.click(screen.getByRole("button", { name: "Zoom out" }))
      expect(lastPageProps().scale).toBe(0.75)
    })

    it("disables zooming out at 0.5 and zooming in at 3", async () => {
      const user = setupUser()
      render(<Pdf {...getProps()} />)
      await user.hover(screen.getByTestId("stPdf"))
      const zoomIn = screen.getByRole("button", { name: "Zoom in" })
      const zoomOut = screen.getByRole("button", { name: "Zoom out" })

      await user.click(zoomOut)
      await user.click(zoomOut)
      expect(lastPageProps().scale).toBe(0.5)
      expect(zoomOut).toBeDisabled()
      expect(zoomIn).toBeEnabled()

      for (let i = 0; i < 10; i++) {
        await user.click(zoomIn)
      }
      expect(lastPageProps().scale).toBe(3)
      expect(zoomIn).toBeDisabled()
      expect(zoomOut).toBeEnabled()
    })

    it("sizes unrendered pages from the zoom and measured pages", async () => {
      const user = setupUser()
      render(<Pdf {...getProps()} />)
      // 792px pages plus the 12px gap.
      expect(getVirtualizerOptions().estimateSize(0)).toBe(804)
      expect(getVirtualizerOptions().estimateSize(10)).toBe(804)

      await user.hover(screen.getByTestId("stPdf"))
      await user.click(screen.getByRole("button", { name: "Zoom in" }))
      expect(getVirtualizerOptions().estimateSize(10)).toBe(792 * 1.25 + 12)
    })

    it("measures loaded pages and estimates placeholders", () => {
      mockPdf.autoLoadPages = false
      const { container } = render(<Pdf {...getProps()} />)
      const item = container.querySelector('[data-index="0"]') as Element

      // Until a page loads, the default 800px estimate applies.
      expect(getVirtualizerOptions().measureElement(item, undefined, {})).toBe(
        812
      )
      expect(mockVirtualizer.defaultMeasureElement).not.toHaveBeenCalled()

      act(() => {
        lastPageProps(1).onLoadSuccess({
          originalWidth: 612,
          originalHeight: 792,
        })
      })
      expect(getVirtualizerOptions().measureElement(item, undefined, {})).toBe(
        900
      )
      expect(mockVirtualizer.defaultMeasureElement).toHaveBeenCalledTimes(1)
    })

    it("hides the controls after 5 seconds without pointer movement", async () => {
      vi.useFakeTimers()
      try {
        const user = userEvent.setup({
          advanceTimers: vi.advanceTimersByTime.bind(vi),
        })
        render(<Pdf {...getProps()} />)
        const viewer = screen.getByTestId("stPdf")
        const zoomIn = screen.getByRole("button", { name: "Zoom in" })

        await user.pointer({ target: viewer, coords: { x: 10, y: 10 } })
        expect(zoomIn).toBeVisible()

        act(() => {
          vi.advanceTimersByTime(4000)
        })
        await user.pointer({ target: viewer, coords: { x: 20, y: 20 } })
        act(() => {
          vi.advanceTimersByTime(4000)
        })
        // The movement restarted the timer.
        expect(zoomIn).toBeVisible()

        act(() => {
          vi.advanceTimersByTime(1000)
        })
        expect(zoomIn).not.toBeVisible()
      } finally {
        vi.useRealTimers()
      }
    })

    it("hides the controls on scroll", async () => {
      const user = userEvent.setup()
      render(<Pdf {...getProps()} />)
      await user.hover(screen.getByTestId("stPdf"))
      const zoomIn = screen.getByRole("button", { name: "Zoom in" })
      expect(zoomIn).toBeVisible()

      fireEvent.scroll(screen.getByTestId("stPdfContent"))
      expect(zoomIn).not.toBeVisible()
    })

    it("keeps the controls while the pointer is on them during a scroll", async () => {
      // Zooming a scrolled document moves its scroll position.
      const user = setupUser()
      render(<Pdf {...getProps()} />)
      const viewer = screen.getByTestId("stPdf")
      const scrollArea = screen.getByTestId("stPdfContent")
      const zoomIn = screen.getByRole("button", { name: "Zoom in" })

      await user.hover(viewer)
      await user.hover(zoomIn)
      fireEvent.scroll(scrollArea)
      expect(zoomIn).toBeVisible()

      await user.hover(scrollArea)
      expect(zoomIn).toBeVisible()
      fireEvent.scroll(scrollArea)
      expect(zoomIn).not.toBeVisible()
    })
  })

  describe("document changes", () => {
    it("resets an unkeyed viewer's zoom and loading state", async () => {
      const user = setupUser()
      const endpoints = makeEndpoints()
      const { rerender } = render(<Pdf {...getProps({}, endpoints)} />)
      await user.hover(screen.getByTestId("stPdf"))
      await user.click(screen.getByRole("button", { name: "Zoom in" }))
      expect(lastPageProps().scale).toBe(1.25)

      mockPdf.autoLoadDocument = false
      rerender(<Pdf {...getProps({ url: "/media/other.pdf" }, endpoints)} />)
      expect(screen.getByTestId("stPdfLoading")).toBeVisible()
      expect(lastDocumentProps().file).toBe(
        "http://localhost:8501/media/other.pdf"
      )

      act(() => {
        lastDocumentProps().onLoadSuccess(createMockDocument(1))
      })
      expect(lastPageProps().scale).toBe(1)
    })

    it("resets an unkeyed viewer's zoom when it returns to a document", async () => {
      const user = setupUser()
      const endpoints = makeEndpoints()
      const { rerender } = render(<Pdf {...getProps({}, endpoints)} />)
      await user.hover(screen.getByTestId("stPdf"))
      await user.click(screen.getByRole("button", { name: "Zoom in" }))
      expect(lastPageProps().scale).toBe(1.25)

      rerender(<Pdf {...getProps({ url: "/media/other.pdf" }, endpoints)} />)
      expect(lastPageProps().scale).toBe(1)

      const pageRendersBefore = mockPdf.pageProps.length
      rerender(<Pdf {...getProps({}, endpoints)} />)
      expect(lastDocumentProps().file).toBe(BUILT_MEDIA_URL)
      // No page of the returned-to document renders at its earlier zoom.
      const pageRenders = mockPdf.pageProps.slice(pageRendersBefore)
      expect(pageRenders.length).toBeGreaterThan(0)
      expect(pageRenders.map(page => page.scale)).not.toContain(1.25)
    })

    it("keeps a keyed viewer's zoom", async () => {
      const user = setupUser()
      const endpoints = makeEndpoints()
      const id = "$$ID-abc-my_pdf"
      const { rerender } = render(<Pdf {...getProps({ id }, endpoints)} />)
      await user.hover(screen.getByTestId("stPdf"))
      await user.click(screen.getByRole("button", { name: "Zoom in" }))

      mockPdf.autoLoadDocument = false
      rerender(
        <Pdf {...getProps({ id, url: "/media/other.pdf" }, endpoints)} />
      )
      expect(screen.getByTestId("stPdfLoading")).toBeVisible()

      act(() => {
        lastDocumentProps().onLoadSuccess(createMockDocument(1))
      })
      expect(lastPageProps().scale).toBe(1.25)
    })

    it("keeps the document when only alt changes", () => {
      const endpoints = makeEndpoints()
      const { rerender } = render(<Pdf {...getProps({}, endpoints)} />)
      expect(mockPdf.documentMounts).toBe(1)

      rerender(<Pdf {...getProps({ alt: "Report" }, endpoints)} />)
      expect(mockPdf.documentMounts).toBe(1)
      expect(screen.getByRole("region", { name: "Report" })).toBeVisible()
      expect(screen.queryByTestId("stPdfLoading")).not.toBeInTheDocument()
    })
  })

  describe("width tracking", () => {
    const observers: {
      callback: ResizeObserverCallback
      observe: ReturnType<typeof vi.fn>
      disconnect: ReturnType<typeof vi.fn>
    }[] = []

    beforeEach(() => {
      observers.length = 0
      vi.stubGlobal(
        "ResizeObserver",
        class {
          observe = vi.fn()

          unobserve = vi.fn()

          disconnect = vi.fn()

          constructor(callback: ResizeObserverCallback) {
            observers.push({
              callback,
              observe: this.observe,
              disconnect: this.disconnect,
            })
          }
        }
      )
    })

    afterEach(() => {
      vi.unstubAllGlobals()
    })

    it("centers pages in the observed width", () => {
      const { container } = render(<Pdf {...getProps()} />)
      const [observer] = observers
      expect(observer.observe).toHaveBeenCalledWith(
        screen.getByTestId("stPdfContent")
      )

      act(() => {
        observer.callback(
          [{ contentRect: { width: 1000 } } as ResizeObserverEntry],
          {} as ResizeObserver
        )
      })
      const item = container.querySelector('[data-index="0"]') as HTMLElement
      expect(item.style.left).toBe(`${(1000 - 612) / 2}px`)
      expect(item.style.width).toBe("612px")

      // A narrow viewer keeps a minimum 16px offset instead of centering.
      act(() => {
        observer.callback(
          [{ contentRect: { width: 300 } } as ResizeObserverEntry],
          {} as ResizeObserver
        )
      })
      expect(item.style.left).toBe("16px")
    })

    it("disconnects the observer on unmount", () => {
      const { unmount } = render(<Pdf {...getProps()} />)
      const [observer] = observers
      expect(observer.disconnect).not.toHaveBeenCalled()

      unmount()
      expect(observer.disconnect).toHaveBeenCalledTimes(1)
    })
  })

  describe("toolbar", () => {
    const getToolbarButtonLabels = (): (string | null)[] =>
      within(screen.getByTestId("stElementToolbar"))
        .getAllByRole("button")
        .map(button => button.getAttribute("aria-label"))

    it("shows download and search once the document loads", () => {
      mockPdf.autoLoadDocument = false
      render(<Pdf {...getProps()} />)

      // There is nothing to download or search while the document loads.
      expect(getToolbarButtonLabels()).toEqual(["Fullscreen"])

      act(() => {
        lastDocumentProps().onLoadSuccess(createMockDocument(1))
      })
      expect(getToolbarButtonLabels()).toEqual([
        "Download",
        "Search",
        "Fullscreen",
      ])
    })

    it("names the actions after alt", () => {
      render(<Pdf {...getProps({ alt: "Q3 report" })} />)

      expect(getToolbarButtonLabels()).toEqual([
        "Download: Q3 report",
        "Search: Q3 report",
        "Fullscreen: Q3 report",
      ])
    })

    it("hides download and search after a load error", () => {
      mockPdf.loadError = new Error("Invalid PDF structure.")
      render(<Pdf {...getProps()} />)

      expect(getToolbarButtonLabels()).toEqual(["Fullscreen"])
    })

    it("hides download and blocks text selection when the host disables data export", () => {
      renderWithContexts(<Pdf {...getProps()} />, {
        libConfigContext: { disableDataExport: true },
      })

      expect(getToolbarButtonLabels()).toEqual(["Search", "Fullscreen"])
      expect(screen.getByTestId("stPdfContent")).toHaveStyle({
        userSelect: "none",
      })
    })

    it("allows text selection by default", () => {
      render(<Pdf {...getProps()} />)

      expect(screen.getByTestId("stPdfContent")).not.toHaveStyle({
        userSelect: "none",
      })
    })

    it("hides fullscreen when the host disables it", () => {
      render(<Pdf {...getProps()} disableFullscreenMode />)

      expect(getToolbarButtonLabels()).toEqual(["Download", "Search"])
    })

    it("fills the window height in fullscreen", async () => {
      const user = userEvent.setup()
      render(<Pdf {...getProps()} />)
      // The toolbar's container wraps the viewer and carries its height.
      const viewerFrame = screen.getByTestId("stPdf").parentElement
      expect(viewerFrame).toHaveStyle({ height: "100%" })

      await user.click(screen.getByRole("button", { name: "Fullscreen" }))
      expect(screen.getByTestId("stFullScreenFrame")).toHaveAttribute(
        "data-st-expanded",
        "true"
      )
      expect(getComputedStyle(viewerFrame as Element).height).toMatch(
        /^\d+px$/
      )

      await user.click(
        screen.getByRole("button", { name: "Close fullscreen" })
      )
      expect(screen.getByTestId("stFullScreenFrame")).not.toHaveAttribute(
        "data-st-expanded"
      )
      expect(viewerFrame).toHaveStyle({ height: "100%" })
    })
  })

  describe("download", () => {
    const createObjectURL = vi.fn(() => "blob:pdf-download")
    const revokeObjectURL = vi.fn()
    let clickSpy: MockInstance<() => void>

    beforeEach(() => {
      createObjectURL.mockClear()
      revokeObjectURL.mockClear()
      vi.stubGlobal(
        "URL",
        Object.assign(URL, { createObjectURL, revokeObjectURL })
      )
      clickSpy = vi
        .spyOn(HTMLAnchorElement.prototype, "click")
        .mockImplementation(() => {})
    })

    afterEach(() => {
      clickSpy.mockRestore()
      vi.unstubAllGlobals()
    })

    const clickDownload = async (): Promise<HTMLAnchorElement> => {
      const user = setupUser()
      await user.click(screen.getByRole("button", { name: "Download" }))
      await waitFor(() => {
        expect(clickSpy).toHaveBeenCalledTimes(1)
      })
      return clickSpy.mock.contexts[0] as HTMLAnchorElement
    }

    it("saves the loaded bytes under the element's file name", async () => {
      render(<Pdf {...getProps({ fileName: "report.pdf" })} />)

      const link = await clickDownload()
      expect(mockPdf.getData).toHaveBeenCalledTimes(1)
      const blob = createObjectURL.mock.calls[0]?.at(0) as unknown as Blob
      expect(blob.type).toBe("application/pdf")
      expect(link).toHaveAttribute("href", "blob:pdf-download")
      expect(link).toHaveAttribute("download", "report.pdf")
      expect(link).toHaveAttribute("target", "_self")
      // The temporary link doesn't stay in the page.
      expect(link).not.toBeInTheDocument()
    })

    it("falls back to a generic name for documents without one", async () => {
      render(<Pdf {...getProps({ fileName: "" })} />)

      expect(await clickDownload()).toHaveAttribute("download", "document.pdf")
    })

    it("opens the download in a new tab when the host requires it", async () => {
      renderWithContexts(<Pdf {...getProps({ fileName: "report.pdf" })} />, {
        libConfigContext: { enforceDownloadInNewTab: true },
      })

      expect(await clickDownload()).toHaveAttribute("target", "_blank")
    })
  })

  describe("text and annotation layers", () => {
    it("renders selectable text and links, but no form fields", () => {
      render(<Pdf {...getProps()} />)

      expect(lastPageProps()).toMatchObject({
        renderTextLayer: true,
        renderAnnotationLayer: true,
        renderForms: false,
      })
      // Without a search, pdf.js renders the text itself.
      expect(lastPageProps().customTextRenderer).toBeUndefined()
    })

    it("opens external links in a new tab without a referrer", () => {
      render(<Pdf {...getProps()} />)

      expect(lastDocumentProps()).toMatchObject({
        externalLinkTarget: "_blank",
        externalLinkRel: "noopener noreferrer nofollow",
      })
    })

    it("scrolls internal links to their page", () => {
      render(<Pdf {...getProps()} />)

      act(() => {
        lastDocumentProps().onItemClick?.({ pageIndex: 2, pageNumber: 3 })
      })
      expect(mockVirtualizer.instance.scrollToIndex).toHaveBeenCalledWith(2, {
        align: "start",
      })
    })

    it("names external links that pdf.js adds after rendering", async () => {
      render(<Pdf {...getProps()} />)
      const page = screen.getAllByTestId("mockTextLayer")[0].parentElement

      // Like pdf.js, add an empty link once the page is on screen.
      const link = document.createElement("a")
      link.setAttribute("href", "https://example.com/")
      page?.append(link)

      await waitFor(() => {
        expect(link).toHaveAccessibleName("https://example.com/")
      })
    })
  })

  describe("keyboard access", () => {
    it("makes the scroll area focusable once pages show", () => {
      mockPdf.autoLoadDocument = false
      render(<Pdf {...getProps()} />)
      const scrollArea = screen.getByTestId("stPdfContent")
      expect(scrollArea).not.toHaveAttribute("tabindex")

      act(() => {
        lastDocumentProps().onLoadSuccess(createMockDocument(1))
      })
      expect(scrollArea).toHaveAttribute("tabindex", "0")
    })

    it("reaches the scroll area with Tab after the zoom buttons", async () => {
      const user = userEvent.setup()
      render(<Pdf {...getProps()} />)

      screen.getByRole("button", { name: "Zoom out" }).focus()
      await user.tab()
      expect(screen.getByTestId("stPdfContent")).toHaveFocus()
      // The viewer region is the only named landmark; the scroll area isn't
      // a second one.
      expect(screen.getByTestId("stPdfContent")).not.toHaveAttribute("role")
    })

    it("moves focus to the other zoom button when one gets disabled", async () => {
      const user = userEvent.setup()
      render(<Pdf {...getProps()} />)
      const zoomIn = screen.getByRole("button", { name: "Zoom in" })
      const zoomOut = screen.getByRole("button", { name: "Zoom out" })

      zoomOut.focus()
      await user.keyboard("{Enter}")
      expect(zoomOut).toHaveFocus()
      await user.keyboard("{Enter}")
      expect(lastPageProps().scale).toBe(0.5)
      expect(zoomOut).toBeDisabled()
      expect(zoomIn).toHaveFocus()

      // From 50% to 300% in steps of 25%.
      for (let i = 0; i < 10; i++) {
        await user.keyboard("{Enter}")
      }
      expect(lastPageProps().scale).toBe(3)
      expect(zoomIn).toBeDisabled()
      expect(zoomOut).toHaveFocus()
    })
  })

  describe("search", () => {
    const getSearchInput = (): HTMLElement =>
      screen.getByRole("textbox", { name: "Search in PDF" })

    const openSearch = async (
      user: ReturnType<typeof userEvent.setup>
    ): Promise<HTMLElement> => {
      await user.click(screen.getByRole("button", { name: "Search" }))
      return getSearchInput()
    }

    const getMarks = (): HTMLElement[] =>
      Array.from(screen.getByTestId("stPdf").querySelectorAll("mark"))

    const getCurrentMarks = (): HTMLElement[] =>
      getMarks().filter(mark =>
        mark.classList.contains(PDF_SEARCH_CURRENT_MATCH_CLASS)
      )

    const expectStatus = async (text: string): Promise<void> => {
      await waitFor(() => {
        expect(screen.getByRole("status")).toHaveTextContent(text)
      })
    }

    beforeEach(() => {
      mockPdf.pageTexts = [["Fun fun fun."], ["Nothing here"], ["More FUN"]]
    })

    it("opens from the toolbar with the input focused", async () => {
      const user = setupUser()
      render(<Pdf {...getProps()} />)
      expect(screen.queryByTestId("stPdfSearchBar")).not.toBeInTheDocument()

      const input = await openSearch(user)
      expect(input).toHaveFocus()
      expect(screen.getByRole("status")).toHaveTextContent("")
      // The page text is only read once there is a query.
      expect(mockPdf.textReads).toBe(0)
    })

    it("highlights case-insensitive matches on every page", async () => {
      const user = setupUser()
      render(<Pdf {...getProps()} />)

      await user.type(await openSearch(user), "fun")
      await expectStatus("1 of 4")
      expect(getMarks().map(mark => mark.textContent)).toEqual([
        "Fun",
        "fun",
        "fun",
        "FUN",
      ])
      expect(getCurrentMarks()).toEqual([getMarks()[0]])
      // Text around the matches stays in place.
      expect(screen.getAllByTestId("mockTextLayer")[0]).toHaveTextContent(
        "Fun fun fun."
      )
    })

    it("moves between matches and wraps around", async () => {
      const user = setupUser()
      render(<Pdf {...getProps()} />)
      await user.type(await openSearch(user), "fun")
      await expectStatus("1 of 4")

      await user.keyboard("{Enter}")
      await expectStatus("2 of 4")
      expect(getCurrentMarks()).toEqual([getMarks()[1]])

      await user.keyboard("{Shift>}{Enter}{/Shift}")
      await expectStatus("1 of 4")
      await user.keyboard("{Shift>}{Enter}{/Shift}")
      await expectStatus("4 of 4")
      expect(getCurrentMarks()).toEqual([getMarks()[3]])
      await user.keyboard("{Enter}")
      await expectStatus("1 of 4")

      await user.click(screen.getByRole("button", { name: "Next match" }))
      await expectStatus("2 of 4")
      await user.click(screen.getByRole("button", { name: "Previous match" }))
      await expectStatus("1 of 4")
    })

    it("searches right away on Enter instead of after the debounce", async () => {
      vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] })
      try {
        const user = userEvent.setup({
          advanceTimers: vi.advanceTimersByTime.bind(vi),
          pointerEventsCheck: PointerEventsCheckLevel.Never,
        })
        render(<Pdf {...getProps()} />)
        await user.type(await openSearch(user), "fun{Enter}")
        await act(async () => {
          await Promise.resolve()
        })

        expect(screen.getByRole("status")).toHaveTextContent("1 of 4")
      } finally {
        vi.useRealTimers()
      }
    })

    it("shows when nothing matches", async () => {
      const user = setupUser()
      render(<Pdf {...getProps()} />)

      await user.type(await openSearch(user), "zzz")
      await expectStatus("No results")
      expect(getMarks()).toEqual([])
      expect(
        screen.getByRole("button", { name: "Previous match" })
      ).toBeDisabled()
      expect(screen.getByRole("button", { name: "Next match" })).toBeDisabled()
    })

    it("escapes the PDF's text in the highlights", async () => {
      mockPdf.numPages = 1
      mockPdf.pageTexts = [
        ['<img src=x onerror="alert(1)"> img & <b>bold</b>'],
      ]
      const user = setupUser()
      render(<Pdf {...getProps()} />)

      await user.type(await openSearch(user), "img")
      await expectStatus("1 of 2")
      const textLayer = screen.getByTestId("mockTextLayer")
      expect(textLayer.querySelector("img, b")).toBeNull()
      expect(textLayer).toHaveTextContent(
        '<img src=x onerror="alert(1)"> img & <b>bold</b>'
      )
      expect(getMarks().map(mark => mark.textContent)).toEqual(["img", "img"])
    })

    it("scrolls to a match on a page that isn't rendered", async () => {
      mockPdf.numPages = 5
      mockPdf.pageTexts = [["a"], ["b"], ["c"], ["d"], ["needle"]]
      const user = setupUser()
      render(<Pdf {...getProps()} />)

      await user.type(await openSearch(user), "needle")
      await expectStatus("1 of 1")
      // The mocked virtualizer only renders the first three pages.
      expect(mockVirtualizer.instance.scrollToIndex).toHaveBeenCalledWith(4, {
        align: "start",
      })
    })

    it("centers the current match in the viewer", async () => {
      mockPdf.numPages = 1
      mockPdf.pageTexts = [["fun"]]
      const rectSpy = vi
        .spyOn(Element.prototype, "getBoundingClientRect")
        .mockImplementation(function (this: Element) {
          const isMark = this.tagName === "MARK"
          return {
            x: isMark ? 10 : 0,
            y: isMark ? 700 : 100,
            left: isMark ? 10 : 0,
            top: isMark ? 700 : 100,
            width: isMark ? 40 : 400,
            height: isMark ? 20 : 300,
            right: isMark ? 50 : 400,
            bottom: isMark ? 720 : 400,
            toJSON: () => ({}),
          }
        })
      try {
        const user = setupUser()
        render(<Pdf {...getProps()} />)

        await user.type(await openSearch(user), "fun")
        await expectStatus("1 of 1")
        // 700 - 100 - (300 - 20) / 2: the mark's top lands 140px into the
        // 300px high viewer.
        expect(screen.getByTestId("stPdfContent").scrollTop).toBe(460)
        // The mark is horizontally in view, so that doesn't scroll.
        expect(screen.getByTestId("stPdfContent").scrollLeft).toBe(0)
        expect(mockVirtualizer.instance.scrollToIndex).not.toHaveBeenCalled()
      } finally {
        rectSpy.mockRestore()
      }
    })

    it("drops the results of a search that a newer query replaced", async () => {
      // "alpha" only matches page 5, which isn't rendered, so showing its
      // results would scroll the virtualizer there.
      mockPdf.numPages = 5
      mockPdf.pageTexts = [["beta"], [], [], [], ["alpha"]]
      let releaseText = (): void => {}
      mockPdf.textGate = new Promise(resolve => {
        releaseText = resolve
      })
      const user = setupUser()
      render(<Pdf {...getProps()} />)
      const input = await openSearch(user)

      await user.type(input, "alpha")
      await waitFor(() => {
        expect(mockPdf.textReads).toBe(1)
      })
      await user.clear(input)
      await user.type(input, "beta")
      await act(async () => {
        releaseText()
        await Promise.resolve()
      })

      await expectStatus("1 of 1")
      expect(getMarks().map(mark => mark.textContent)).toEqual(["beta"])
      expect(mockVirtualizer.instance.scrollToIndex).not.toHaveBeenCalledWith(
        4,
        expect.anything()
      )
    })

    it("drops a running search as soon as its query is edited", async () => {
      // "alpha" only matches page 5, which isn't rendered, so showing its
      // results would scroll the virtualizer there.
      mockPdf.numPages = 5
      mockPdf.pageTexts = [[], [], [], [], ["alpha"]]
      let releaseText = (): void => {}
      mockPdf.textGate = new Promise(resolve => {
        releaseText = resolve
      })
      const user = setupUser()
      render(<Pdf {...getProps()} />)
      const input = await openSearch(user)

      await user.type(input, "alpha")
      await waitFor(() => {
        expect(mockPdf.textReads).toBe(1)
      })
      // The running search finishes while the edited query is debounced.
      await user.type(input, "x")
      await act(async () => {
        releaseText()
        await Promise.resolve()
      })

      await expectStatus("No results")
      expect(mockVirtualizer.instance.scrollToIndex).not.toHaveBeenCalledWith(
        4,
        expect.anything()
      )
    })

    it("doesn't show cleared results again while the next search runs", async () => {
      const user = setupUser()
      render(<Pdf {...getProps()} />)
      const input = await openSearch(user)
      await user.type(input, "fun")
      await expectStatus("1 of 4")

      await user.clear(input)
      const pageRendersAfterClear = mockPdf.pageProps.length
      await user.type(input, "more")
      await expectStatus("1 of 1")

      // No page rendered with the highlights of "fun" after the clear.
      const firstItem = {
        pageIndex: 0,
        pageNumber: 1,
        itemIndex: 0,
        str: "Fun fun fun.",
      }
      const rendersWithOldHighlights = mockPdf.pageProps
        .slice(pageRendersAfterClear)
        .filter(
          props =>
            props.customTextRenderer?.(firstItem).includes("<mark") === true
        )
      expect(rendersWithOldHighlights).toEqual([])
      expect(getMarks().map(mark => mark.textContent)).toEqual(["More"])
    })

    it("closes on Escape, clears the highlights, and restores focus", async () => {
      const user = setupUser()
      render(<Pdf {...getProps()} />)
      await user.type(await openSearch(user), "fun")
      await expectStatus("1 of 4")
      const documentKeyDown = vi.fn()
      document.addEventListener("keydown", documentKeyDown)

      try {
        await user.keyboard("{Escape}")
      } finally {
        document.removeEventListener("keydown", documentKeyDown)
      }
      expect(screen.queryByTestId("stPdfSearchBar")).not.toBeInTheDocument()
      expect(getMarks()).toEqual([])
      expect(screen.getByRole("button", { name: "Search" })).toHaveFocus()
      // Escape stays in the find bar, so it doesn't also exit fullscreen.
      expect(documentKeyDown).not.toHaveBeenCalled()

      // Reopening starts with an empty query.
      expect(await openSearch(user)).toHaveValue("")
    })

    it("toggles from the toolbar", async () => {
      const user = setupUser()
      render(<Pdf {...getProps()} />)

      await openSearch(user)
      await user.click(screen.getByRole("button", { name: "Search" }))
      expect(screen.queryByTestId("stPdfSearchBar")).not.toBeInTheDocument()
    })

    describe("Ctrl/Cmd+F", () => {
      /** The last "f" keydown, read after the handlers ran. */
      let lastFindKeyDown: KeyboardEvent | undefined
      const recordFindKeyDown = (event: KeyboardEvent): void => {
        if (event.key.toLowerCase() === "f") {
          lastFindKeyDown = event
        }
      }

      beforeEach(() => {
        lastFindKeyDown = undefined
        window.addEventListener("keydown", recordFindKeyDown, true)
      })

      afterEach(() => {
        window.removeEventListener("keydown", recordFindKeyDown, true)
      })

      it("opens the find bar only while focus is in the viewer", async () => {
        const user = setupUser()
        render(<Pdf {...getProps()} />)
        const scrollArea = screen.getByTestId("stPdfContent")

        // Elsewhere, the browser's own search stays available.
        await user.keyboard("{Control>}f{/Control}")
        expect(lastFindKeyDown?.defaultPrevented).toBe(false)
        expect(screen.queryByTestId("stPdfSearchBar")).not.toBeInTheDocument()

        scrollArea.focus()
        await user.keyboard("{Meta>}f{/Meta}")
        expect(lastFindKeyDown?.defaultPrevented).toBe(true)
        const input = getSearchInput()
        expect(input).toHaveFocus()

        // Pressed again, it selects the query.
        await user.type(input, "fun")
        scrollArea.focus()
        await user.keyboard("{Control>}F{/Control}")
        expect(input).toHaveFocus()
        expect(input).toHaveProperty("selectionStart", 0)
        expect(input).toHaveProperty("selectionEnd", 3)

        // Closing returns focus to where the search was opened from.
        await user.click(screen.getByRole("button", { name: "Close search" }))
        expect(scrollArea).toHaveFocus()
      })

      it("leaves Ctrl/Cmd+Shift+F to the browser", async () => {
        const user = setupUser()
        render(<Pdf {...getProps()} />)

        screen.getByTestId("stPdfContent").focus()
        await user.keyboard("{Control>}{Shift>}f{/Shift}{/Control}")
        expect(lastFindKeyDown?.defaultPrevented).toBe(false)
        await user.keyboard("{Meta>}{Shift>}f{/Shift}{/Meta}")
        expect(lastFindKeyDown?.defaultPrevented).toBe(false)
        expect(screen.queryByTestId("stPdfSearchBar")).not.toBeInTheDocument()
      })

      it("leaves the shortcut to the browser while the document loads", async () => {
        mockPdf.autoLoadDocument = false
        const user = setupUser()
        render(<Pdf {...getProps()} />)

        screen.getByRole("button", { name: "Fullscreen" }).focus()
        await user.keyboard("{Control>}f{/Control}")
        expect(lastFindKeyDown?.defaultPrevented).toBe(false)
        expect(screen.queryByTestId("stPdfSearchBar")).not.toBeInTheDocument()
      })
    })
  })
})
