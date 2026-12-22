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

import { act, fireEvent, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { render, renderWithContexts } from "~lib/test_util"

import { MermaidChart } from "./MermaidChart"

const SAMPLE_SOURCE = "flowchart TD\nA-->B"

const SAMPLE_SVG_WITH_VIEWBOX =
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><rect width="200" height="100"/></svg>'

const SAMPLE_SVG_WITH_DIMENSIONS =
  '<svg xmlns="http://www.w3.org/2000/svg" width="150" height="80"><rect width="150" height="80"/></svg>'

const mockWriteText = vi.fn().mockResolvedValue(undefined)

// One module mock for the whole file. Vitest 5.1 keeps a mocked "mermaid"
// module cached, so a later vi.doMock does not replace it.
const mermaidMock = vi.hoisted(() => ({
  importError: null as Error | null,
  initialize: vi.fn(),
  render: vi.fn(),
}))

vi.mock("mermaid", () => ({
  get default(): {
    initialize: ReturnType<typeof vi.fn>
    render: ReturnType<typeof vi.fn>
  } {
    if (mermaidMock.importError) {
      throw mermaidMock.importError
    }
    return {
      initialize: mermaidMock.initialize,
      render: mermaidMock.render,
    }
  },
}))

function mockMermaidSuccess(svg = SAMPLE_SVG_WITH_VIEWBOX): {
  initialize: ReturnType<typeof vi.fn>
  render: ReturnType<typeof vi.fn>
} {
  mermaidMock.importError = null
  mermaidMock.initialize.mockReset()
  mermaidMock.render.mockReset()
  mermaidMock.render.mockResolvedValue({ svg })
  return {
    initialize: mermaidMock.initialize,
    render: mermaidMock.render,
  }
}

async function waitForChartImage(): Promise<HTMLElement> {
  return waitFor(
    () => {
      const img = screen.getByRole("img")
      expect(img).toBeVisible()
      return img
    },
    { timeout: 5000 }
  )
}

async function waitForMermaidError(): Promise<HTMLElement> {
  return waitFor(
    () => {
      const error = screen.getByTestId("stMermaidError")
      expect(error).toBeVisible()
      return error
    },
    { timeout: 5000 }
  )
}

function stubImageLoad(mode: "load" | "error"): void {
  class MockImage {
    naturalWidth = mode === "load" ? 200 : 0
    naturalHeight = mode === "load" ? 100 : 0
    private readonly listeners = new Map<string, ((ev: Event) => void)[]>()
    addEventListener(type: string, listener: (ev: Event) => void): void {
      const existing = this.listeners.get(type) ?? []
      existing.push(listener)
      this.listeners.set(type, existing)
    }
    set src(_value: string) {
      const event = new Event(mode)
      this.listeners.get(mode)?.forEach(listener => listener(event))
    }
  }
  vi.stubGlobal("Image", MockImage)
}

describe("MermaidChart", () => {
  // Capture the original clipboard descriptor (if any) so the mock installed
  // below can be fully restored in afterEach and does not leak across tests.
  const originalClipboardDescriptor = Object.getOwnPropertyDescriptor(
    navigator,
    "clipboard"
  )

  beforeEach(() => {
    mermaidMock.importError = null
    mermaidMock.initialize.mockReset()
    mermaidMock.render.mockReset()
    mermaidMock.render.mockResolvedValue({ svg: SAMPLE_SVG_WITH_VIEWBOX })
    global.URL.createObjectURL = vi.fn(() => "blob:mermaid-test")
    global.URL.revokeObjectURL = vi.fn()
    mockWriteText.mockClear()
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: mockWriteText },
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    if (originalClipboardDescriptor) {
      Object.defineProperty(
        navigator,
        "clipboard",
        originalClipboardDescriptor
      )
    } else {
      Reflect.deleteProperty(navigator, "clipboard")
    }
  })

  it("renders loading skeleton initially and error element is not present", async () => {
    // Keep mermaid pending so loading UI stays visible for this assertion.
    let resolveRender: (value: { svg: string }) => void = () => {}
    const pendingRender = new Promise<{ svg: string }>(resolve => {
      resolveRender = resolve
    })
    mermaidMock.render.mockReturnValue(pendingRender)

    render(<MermaidChart source="graph TD\nA-->B" />)
    expect(screen.getByTestId("stMermaidChart")).toBeVisible()
    // Verify loading state is indicated via aria-busy
    expect(screen.getByTestId("stMermaidChart")).toHaveAttribute(
      "aria-busy",
      "true"
    )
    // The loading placeholder uses the internal "stSkeleton" test ID (tracked
    // by the app-loaded gate), not the public "stSkeletonElement" element.
    expect(screen.getByTestId("stSkeleton")).toBeVisible()
    expect(screen.queryByTestId("stSkeletonElement")).not.toBeInTheDocument()
    // Negative assertion: error element should not be present during loading
    expect(screen.queryByTestId("stMermaidError")).not.toBeInTheDocument()

    // Settle the render so a later test does not join a hung mermaid.render().
    await act(async () => {
      resolveRender({ svg: SAMPLE_SVG_WITH_VIEWBOX })
      await pendingRender
    })
  })

  it("shows error state when mermaid import fails", async () => {
    // The cached module cannot be replaced per test on Vitest 5.1. Throwing
    // from the default export is the failure the component catches.
    mermaidMock.importError = new Error("Failed to load mermaid")

    render(<MermaidChart source="graph TD\nA-->B" />)

    const error = await waitForMermaidError()
    expect(error).toHaveTextContent("Mermaid diagram error")
    expect(screen.queryByRole("img")).not.toBeInTheDocument()
  })

  it("shows a generic error message when render rejects with a non-Error", async () => {
    mermaidMock.render.mockRejectedValue("boom")

    render(<MermaidChart source="graph TD\nA-->B" />)

    await waitForMermaidError()
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Mermaid diagram error: Failed to render diagram"
    )
    expect(screen.queryByRole("img")).not.toBeInTheDocument()
  })

  it("locks security-sensitive config keys against %%{init}%% directive overrides", async () => {
    const { initialize } = mockMermaidSuccess()

    render(<MermaidChart source="graph TD\nA-->B" />)

    await waitFor(
      () => {
        expect(initialize).toHaveBeenCalled()
      },
      { timeout: 5000 }
    )

    const config = initialize.mock.calls[0][0]
    expect(config.securityLevel).toBe("strict")
    // Mermaid 12's per-diagram default is the neo skin. Pin classic so the
    // Streamlit palette stays flat; front matter can still override `look`.
    expect(config.look).toBe("classic")
    // Locked set must include Mermaid defaults plus Streamlit hardening keys.
    expect(config.secure).toEqual([
      // Mermaid defaults
      "secure",
      "securityLevel",
      "startOnLoad",
      "maxTextSize",
      "suppressErrorRendering",
      "maxEdges",
      // Streamlit hardening
      "htmlLabels",
      "themeCSS",
      "fontFamily",
      "altFontFamily",
      "dompurifyConfig",
    ])
  })

  it.each([
    {
      name: "drops web fonts that the diagram image cannot load",
      webFonts: ['"Source Sans"'],
      expected: "sans-serif",
    },
    {
      name: "keeps the full stack when none of its fonts are web fonts",
      webFonts: ["Some Other Font"],
      expected: '"Source Sans", sans-serif',
    },
  ])("$name", async ({ webFonts, expected }) => {
    const { initialize } = mockMermaidSuccess()
    Object.defineProperty(document, "fonts", {
      configurable: true,
      value: new Set(webFonts.map(family => ({ family }))),
    })

    try {
      render(<MermaidChart source={SAMPLE_SOURCE} />)
      await waitForChartImage()
    } finally {
      Reflect.deleteProperty(document, "fonts")
    }

    const config = initialize.mock.calls[0][0]
    expect(config.fontFamily).toBe(expected)
    expect(config.themeVariables.fontFamily).toBe(expected)
  })

  it.each([
    {
      name: "a successful mermaid render",
      svg: SAMPLE_SVG_WITH_VIEWBOX,
      assertExtra: () => {
        expect(screen.queryByTestId("stMermaidError")).not.toBeInTheDocument()
        expect(screen.queryByTestId("stSkeleton")).not.toBeInTheDocument()
      },
    },
    {
      name: "SVG with width/height but no viewBox",
      svg: SAMPLE_SVG_WITH_DIMENSIONS,
      assertExtra: () => {
        expect(global.URL.createObjectURL).toHaveBeenCalled()
      },
    },
    {
      name: "markup without an svg root",
      svg: "<div>not an svg</div>",
      assertExtra: undefined,
    },
  ])("renders the diagram image for $name", async ({ svg, assertExtra }) => {
    mockMermaidSuccess(svg)

    render(<MermaidChart source={SAMPLE_SOURCE} />)

    const img = await waitForChartImage()
    expect(img).toHaveAttribute("src", "blob:mermaid-test")
    assertExtra?.()
  })

  describe("accessible alt text", () => {
    beforeEach(() => {
      mockMermaidSuccess()
    })

    it.each([
      {
        name: "Streamlit stAlt marker before diagram type",
        source: [
          "%% stAlt: Streamlit taxonomy",
          "mindmap",
          "root((App))",
        ].join("\n"),
        expectedAlt: "Streamlit taxonomy",
      },
      {
        name: "Streamlit stAlt marker after diagram type",
        source: [
          "mindmap",
          "%% stAlt: Streamlit taxonomy",
          "root((App))",
        ].join("\n"),
        expectedAlt: "Streamlit taxonomy",
      },
      {
        name: "stAlt preferred over accTitle",
        source: [
          "flowchart TD",
          "%% stAlt: From Streamlit",
          "accTitle: From Mermaid",
          "A-->B",
        ].join("\n"),
        expectedAlt: "From Streamlit",
      },
      {
        name: "empty stAlt does not capture the next line",
        source: [
          "%% stAlt:",
          "accTitle: Checkout",
          "flowchart TD",
          "A-->B",
        ].join("\n"),
        expectedAlt: "Checkout",
      },
      {
        name: "title and description",
        source: [
          "flowchart TD",
          "accTitle: Checkout flow",
          "accDescr: Steps from cart to payment",
          "A-->B",
        ].join("\n"),
        expectedAlt: "Checkout flow: Steps from cart to payment",
      },
      {
        name: "title only",
        source: ["flowchart TD", "accTitle: Order status", "A-->B"].join("\n"),
        expectedAlt: "Order status",
      },
      {
        name: "single-line description only",
        source: [
          "flowchart TD",
          "accDescr: User authentication path",
          "A-->B",
        ].join("\n"),
        expectedAlt: "User authentication path",
      },
      {
        name: "multi-line brace description only",
        source: [
          "flowchart TD",
          "accDescr {",
          "  First line",
          "  Second line",
          "}",
          "A-->B",
        ].join("\n"),
        expectedAlt: "First line Second line",
      },
    ])("uses $name for the image alt", async ({ source, expectedAlt }) => {
      render(<MermaidChart source={source} />)

      const img = await waitForChartImage()
      expect(img).toHaveAttribute("alt", expectedAlt)
    })

    it.each([
      {
        keyword: "flowchart",
        source: "flowchart TD\nA-->B",
        expectedAlt: "Mermaid flowchart",
      },
      {
        keyword: "graph",
        source: "graph TD\nA-->B",
        expectedAlt: "Mermaid flowchart",
      },
      {
        keyword: "sequenceDiagram",
        source: "sequenceDiagram\nA->>B: Hi",
        expectedAlt: "Mermaid sequence diagram",
      },
      {
        keyword: "classDiagram",
        source: "classDiagram\nAnimal <|-- Duck",
        expectedAlt: "Mermaid class diagram",
      },
      {
        keyword: "pie",
        source: 'pie\ntitle Pets\n"Dogs": 386',
        expectedAlt: "Mermaid pie chart",
      },
      {
        keyword: "unknown",
        source: "notARealDiagram\nA-->B",
        expectedAlt: "Mermaid diagram",
      },
    ])(
      "falls back to diagram-type alt text for $keyword",
      async ({ source, expectedAlt }) => {
        render(<MermaidChart source={source} />)

        const img = await waitForChartImage()
        expect(img).toHaveAttribute("alt", expectedAlt)
      }
    )
  })

  describe("toolbar actions", () => {
    beforeEach(() => {
      mockMermaidSuccess()
    })

    it("copies the mermaid source when the copy toolbar action is clicked", async () => {
      render(<MermaidChart source={SAMPLE_SOURCE} />)
      await waitForChartImage()

      // Toolbar is opacity:0 until hover; fireEvent avoids userEvent visibility checks.
      // eslint-disable-next-line testing-library/prefer-user-event -- opacity:0 toolbar blocks userEvent
      fireEvent.click(
        screen.getByRole("button", { name: /Copy to clipboard/ })
      )

      await waitFor(() => {
        expect(mockWriteText).toHaveBeenCalledWith(SAMPLE_SOURCE)
      })
    })

    it("hides PNG download and copy source when data export is disabled", async () => {
      renderWithContexts(<MermaidChart source={SAMPLE_SOURCE} />, {
        libConfigContext: { disableDataExport: true },
      })
      await waitForChartImage()

      expect(
        screen.queryByRole("button", { name: /^Download as PNG$/ })
      ).not.toBeInTheDocument()
      expect(
        screen.queryByRole("button", { name: /Copy to clipboard/ })
      ).not.toBeInTheDocument()
      expect(
        screen.getByRole("button", { name: /^Fullscreen$/ })
      ).toBeInTheDocument()
    })

    it("exposes download and copy toolbar actions after render", async () => {
      render(<MermaidChart source={SAMPLE_SOURCE} />)
      await waitForChartImage()

      // Toolbar is opacity:0 until hover — presence in the DOM is enough.
      // Unlabeled diagrams keep generic chrome names (author alt only).
      expect(
        screen.getByRole("button", { name: /^Download as PNG$/ })
      ).toBeInTheDocument()
      expect(
        screen.getByRole("button", { name: /^Copy to clipboard$/ })
      ).toBeInTheDocument()
      expect(
        screen.getByRole("button", { name: /^Fullscreen$/ })
      ).toBeInTheDocument()
    })

    it("composes an author-provided diagram name into toolbar aria-labels", async () => {
      const source = ["flowchart TD", "%% stAlt: Checkout flow", "A-->B"].join(
        "\n"
      )
      render(<MermaidChart source={source} />)
      await waitForChartImage()

      expect(
        screen.getByRole("button", {
          name: /^Download as PNG: Checkout flow$/,
        })
      ).toBeInTheDocument()
      expect(
        screen.getByRole("button", {
          name: /^Fullscreen: Checkout flow$/,
        })
      ).toBeInTheDocument()
    })

    it("drops author context from the accessible name while showing Copied", async () => {
      const source = ["flowchart TD", "%% stAlt: Checkout flow", "A-->B"].join(
        "\n"
      )
      render(<MermaidChart source={source} />)
      await waitForChartImage()

      // Toolbar is opacity:0 until hover; fireEvent avoids userEvent visibility checks.
      // eslint-disable-next-line testing-library/prefer-user-event -- opacity:0 toolbar blocks userEvent
      fireEvent.click(
        screen.getByRole("button", {
          name: /^Copy to clipboard: Checkout flow$/,
        })
      )

      await waitFor(() => {
        expect(mockWriteText).toHaveBeenCalledWith(source)
      })

      expect(
        await screen.findByRole("button", { name: /^Copied$/ })
      ).toBeInTheDocument()
      expect(
        screen.queryByRole("button", {
          name: /Copied: Checkout flow/,
        })
      ).not.toBeInTheDocument()
    })

    it("downloads a PNG when the download toolbar action succeeds", async () => {
      stubImageLoad("load")

      const drawImage = vi.fn()
      vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
        fillStyle: "",
        fillRect: vi.fn(),
        scale: vi.fn(),
        drawImage,
      } as unknown as CanvasRenderingContext2D)
      vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockReturnValue(
        "data:image/png;base64,abc"
      )
      const anchorClick = vi
        .spyOn(HTMLAnchorElement.prototype, "click")
        .mockImplementation(() => undefined)

      render(<MermaidChart source={SAMPLE_SOURCE} />)
      await waitForChartImage()

      // eslint-disable-next-line testing-library/prefer-user-event -- opacity:0 toolbar blocks userEvent
      fireEvent.click(screen.getByRole("button", { name: /Download as PNG/ }))

      await waitFor(() => {
        expect(anchorClick).toHaveBeenCalled()
      })
      expect(drawImage).toHaveBeenCalled()
      expect(HTMLCanvasElement.prototype.toDataURL).toHaveBeenCalledWith(
        "image/png"
      )
    })

    it("handles PNG download image load failures without throwing", async () => {
      stubImageLoad("error")
      const anchorClick = vi.spyOn(HTMLAnchorElement.prototype, "click")

      render(<MermaidChart source={SAMPLE_SOURCE} />)
      await waitForChartImage()

      // eslint-disable-next-line testing-library/prefer-user-event -- opacity:0 toolbar blocks userEvent
      fireEvent.click(screen.getByRole("button", { name: /Download as PNG/ }))

      // load/error listeners are synchronous via the MockImage setter; no download link click.
      expect(anchorClick).not.toHaveBeenCalled()
    })
  })
})
