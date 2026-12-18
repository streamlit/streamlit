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

import { act, fireEvent, screen } from "@testing-library/react"
import userEvent, {
  PointerEventsCheckLevel,
} from "@testing-library/user-event"
import { pdfjs } from "react-pdf"

import { Pdf as PdfProto } from "@streamlit/protobuf"

import { mockEndpoints } from "~lib/mocks/mocks"
import type { StreamlitEndpoints } from "~lib/StreamlitEndpoints"
import { render, renderWithContexts } from "~lib/test_util"

import Pdf, { type PdfProps } from "./Pdf"

vi.mock("@streamlit/utils", async () => {
  const actual = await vi.importActual("@streamlit/utils")
  return {
    ...actual,
    get StreamlitConfig() {
      return globalThis.__mockStreamlitConfig
    },
  }
})

interface MockDocumentProps {
  file: string
  options: Record<string, unknown>
  onLoadSuccess: (pdf: { numPages: number }) => void
  onLoadError: (error: Error) => void
  onPassword: (
    callback: (password: string | null) => void,
    reason: number
  ) => void
  children?: ReactNode
}

interface MockPageProps {
  pageNumber: number
  scale: number
  onLoadSuccess: (page: {
    originalWidth: number
    originalHeight: number
  }) => void
  loading: ReactNode
}

/**
 * Controls the mocked react-pdf: whether documents and pages load on mount,
 * the error a document fails with, and the props each component received.
 */
const mockPdf = vi.hoisted(() => ({
  autoLoadDocument: true,
  autoLoadPages: true,
  numPages: 3,
  loadError: null as Error | null,
  documentMounts: 0,
  documentProps: [] as MockDocumentProps[],
  pageProps: [] as MockPageProps[],
}))

vi.mock("react-pdf", async () => {
  const { useEffect } = await import("react")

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
        onLoadSuccess({ numPages: mockPdf.numPages })
      }
      // Load once per file, as react-pdf does.
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [file])
    return <div data-testid="mockPdfDocument">{props.children}</div>
  }

  function Page(props: MockPageProps): ReactElement {
    mockPdf.pageProps.push(props)
    const { scale, onLoadSuccess } = props
    useEffect(() => {
      if (mockPdf.autoLoadPages) {
        onLoadSuccess({ originalWidth: 612, originalHeight: 792 })
      }
      // react-pdf reports the page on load and on every scale change.
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [scale])
    return (
      <div data-page-number={props.pageNumber} data-scale={props.scale}>
        {mockPdf.autoLoadPages ? `Page ${props.pageNumber}` : props.loading}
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
    mockPdf.documentMounts = 0
    mockPdf.documentProps = []
    mockPdf.pageProps = []
    mockVirtualizer.state.options = null
    mockVirtualizer.instance.measure.mockClear()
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
      lastDocumentProps().onLoadSuccess({ numPages: 2 })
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
        lastDocumentProps().onLoadSuccess({ numPages: 1 })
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
        lastDocumentProps().onLoadSuccess({ numPages: 1 })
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
})
