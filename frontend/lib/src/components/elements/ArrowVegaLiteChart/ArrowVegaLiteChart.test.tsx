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

import { type ReactElement, useMemo } from "react"

import { act, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

import { VegaLiteChart as VegaLiteChartProto } from "@streamlit/protobuf"

const vegaEmbedMock = vi.hoisted(() => {
  const createdHeights: Array<number | undefined> = []
  return {
    exportToPng: vi.fn(),
    isViewReady: false,
    lastSpec: undefined as { height?: number } | undefined,
    createdHeights,
    // Keep these callbacks stable, like the real hook's, so the chart's
    // effects don't rerun and createdHeights counts only real view rebuilds.
    createView: (_container: unknown, spec: { height?: number }) => {
      createdHeights.push(spec?.height)
      return Promise.resolve(null)
    },
    finalizeView: () => {},
  }
})
const mockWriteText = vi.fn()

// Avoid real Vega embedding side-effects in tests
vi.mock("./useVegaEmbed", () => ({
  useVegaEmbed: (element: { spec: { height?: number } }) => {
    vegaEmbedMock.lastSpec = element.spec
    // Satisfy hooks rule by calling a React hook in this mock
    const _memo = useMemo(() => null, [])
    return {
      createView: vegaEmbedMock.createView,
      updateView: () => Promise.resolve(null),
      finalizeView: vegaEmbedMock.finalizeView,
      resizeView: () => Promise.resolve(false),
      exportToPng: vegaEmbedMock.exportToPng,
      isViewReady: vegaEmbedMock.isViewReady,
    }
  },
}))

import {
  FlexContext,
  type IFlexContext,
} from "~lib/components/core/Layout/FlexContext"
import { Direction } from "~lib/components/core/Layout/utils"
import ThemeProvider from "~lib/components/core/ThemeProvider"
import { PRINT_INTRINSIC_WIDTH_GRAPHIC_CLASS } from "~lib/components/shared/printWidthCap"
import * as UseResizeObserver from "~lib/hooks/useResizeObserver"
import { UNICODE } from "~lib/mocks/arrow/types/unicode"
import { mockWindowLocation, render, renderWithContexts } from "~lib/test_util"
import { darkTheme, lightTheme } from "~lib/theme/themeConfigs"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import ArrowVegaLiteChart, {
  getSpecWidth,
  hasNestedComposition,
  isFacetChart,
  isSingleViewChart,
  type Props,
} from "./ArrowVegaLiteChart"
import {
  getLastTooltipRule,
  getLastTooltipRuleTextColor,
  normalizeCssColor,
} from "./testUtils"

const getProps = (
  elementProps: Partial<VegaLiteChartProto> = {},
  props: Partial<Props> = {}
): Props => ({
  element: VegaLiteChartProto.create({
    id: "1",
    useContainerWidth: false,
    datasets: [],
    selectionMode: [],
    formId: "",
    spec: JSON.stringify({
      data: {
        values: [
          { category: "A", group: "x", value: 0.1 },
          { category: "A", group: "y", value: 0.6 },
          { category: "A", group: "z", value: 0.9 },
          { category: "B", group: "x", value: 0.7 },
          { category: "B", group: "y", value: 0.2 },
          { category: "B", group: "z", value: 1.1 },
          { category: "C", group: "x", value: 0.6 },
          { category: "C", group: "y", value: 0.1 },
          { category: "C", group: "z", value: 0.2 },
        ],
      },
      mark: "bar",
      encoding: {
        x: { field: "category" },
        y: { field: "value", type: "quantitative" },
      },
    }),
    theme: "streamlit",
    ...elementProps,
  }),
  elementHash: "test-hash",
  widgetMgr: new WidgetStateManager({
    sendRerunBackMsg: vi.fn(),
    formsDataChanged: vi.fn(),
  }),
  widthConfig: null,
  heightConfig: null,
  ...props,
})

describe("ArrowVegaLiteChart", () => {
  // Load the grid's DataFrame module up front, so the first "Show data"
  // click doesn't spend the `findBy*` timeout on importing it.
  beforeAll(async () => {
    await import("~lib/components/widgets/DataFrame/ReadOnlyGrid")
  })

  beforeEach(() => {
    mockWindowLocation("localhost")
    vegaEmbedMock.exportToPng.mockResolvedValue("data:image/png;base64,mock")
    vegaEmbedMock.isViewReady = false
    vegaEmbedMock.createdHeights.length = 0
    mockWriteText.mockReset()
    mockWriteText.mockResolvedValue(undefined)
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        writeText: mockWriteText,
      },
    })
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [250],
    })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: undefined,
    })
  })

  it("renders without crashing", () => {
    render(<ArrowVegaLiteChart {...getProps()} />)
    const vegaLiteChart = screen.getByTestId("stVegaLiteChart")
    expect(vegaLiteChart).toBeInTheDocument()
    expect(vegaLiteChart).toHaveClass("stVegaLiteChart")
  })

  it("shows data grid when 'Show data' is clicked for inline data, and toggles back to chart", async () => {
    const user = userEvent.setup()

    render(
      <ArrowVegaLiteChart
        {...getProps({ data: { data: UNICODE }, datasets: [] })}
      />
    )

    // Initially, the chart container should be present
    expect(screen.getByTestId("stVegaLiteChart")).toBeVisible()
    expect(screen.queryByTestId("stDataFrame")).not.toBeInTheDocument()

    // The toolbar action should be present when data exists
    const showDataButton = screen.getByRole("button", { name: "Show data" })

    // Click to show the data grid
    await user.click(showDataButton)

    // Should switch to grid view (Show chart action appears) and chart container hidden
    expect(await screen.findByTestId("stDataFrame")).toBeVisible()
    await screen.findByRole("button", { name: "Show chart" })
    expect(screen.queryByTestId("stVegaLiteChart")).toBeNull()

    // Click the custom toolbar action to show the chart again
    const showChartButton = await screen.findByRole("button", {
      name: "Show chart",
    })
    await user.click(showChartButton)

    // Chart should be shown again
    expect(await screen.findByTestId("stVegaLiteChart")).toBeInTheDocument()
    expect(screen.queryByTestId("stDataFrame")).toBeNull()
  })

  it("shows data grid when 'Show data' is clicked for first dataset", () => {
    render(
      <ArrowVegaLiteChart
        {...getProps({
          data: null,
          datasets: [
            {
              name: "dataset0",
              hasName: true,
              data: { data: UNICODE },
            },
          ],
        })}
      />
    )

    // Initially, the chart container should be present
    expect(screen.getByTestId("stVegaLiteChart")).toBeVisible()

    // The toolbar action should be present when data exists
    expect(
      screen.queryByRole("button", { name: "Show data" })
    ).toBeInTheDocument()
  })

  it("keeps the view when new data only renames the datasets", () => {
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: document.createElement("div") },
      values: [250],
    })
    // Altair names each dataset by a hash of its contents.
    const altairProps = (name: string, mark = "bar"): Props =>
      getProps({
        spec: JSON.stringify({
          data: { name },
          mark,
          encoding: { x: { field: "c1" } },
        }),
        datasets: [{ name, hasName: true, data: { data: UNICODE } }],
      })

    const { rerender } = render(
      <ArrowVegaLiteChart {...altairProps("3f2a")} />
    )
    expect(vegaEmbedMock.createdHeights).toHaveLength(1)

    rerender(<ArrowVegaLiteChart {...altairProps("7d4e")} />)
    expect(vegaEmbedMock.createdHeights).toHaveLength(1)

    // A spec change along with the data still rebuilds the view.
    rerender(<ArrowVegaLiteChart {...altairProps("9c1b", "point")} />)
    expect(vegaEmbedMock.createdHeights).toHaveLength(2)
  })

  describe("stretch height sizing", () => {
    const stretchConfigs = {
      widthConfig: { useStretch: true },
      heightConfig: { useStretch: true },
    }
    const definiteHeightContext: IFlexContext = {
      direction: Direction.VERTICAL,
      isInHorizontalLayout: false,
      isDirectlyInColumn: false,
      isInRoot: false,
      isInContentWidthContainer: false,
      hasDefiniteHeight: true,
    }

    it("size-contains a stretch chart and falls back to the default chart height", () => {
      render(<ArrowVegaLiteChart {...getProps({}, stretchConfigs)} />)

      const chart = screen.getByTestId("stVegaLiteChart")
      expect(chart).not.toHaveClass(PRINT_INTRINSIC_WIDTH_GRAPHIC_CLASS)
      expect(chart).toHaveStyle("contain: size;")
      expect(chart).toHaveStyle("contain-intrinsic-height: 21.875rem;")
      expect(chart).not.toHaveStyle("contain-intrinsic-height: none;")
      // vega-embed adds this class. As an inline-block, the chart's baseline
      // would still grow its parent.
      chart.classList.add("vega-embed")
      expect(chart).toHaveStyle("display: block;")
    })

    it("claims no fallback height inside a container with a definite height", () => {
      render(
        <FlexContext.Provider value={definiteHeightContext}>
          <ArrowVegaLiteChart {...getProps({}, stretchConfigs)} />
        </FlexContext.Provider>
      )

      const chart = screen.getByTestId("stVegaLiteChart")
      expect(chart).toHaveStyle("contain: size;")
      expect(chart).toHaveStyle("contain-intrinsic-height: none;")
      expect(chart).not.toHaveStyle("contain-intrinsic-height: 21.875rem;")
    })

    const mockContainerHeight = (height: number): void => {
      vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
        elementRef: { current: null },
        values: [250, height],
      })
    }

    it("hides the chart while a definite-height parent leaves it no height", () => {
      const renderChart = (): ReactElement => (
        <FlexContext.Provider value={definiteHeightContext}>
          <ArrowVegaLiteChart {...getProps({}, stretchConfigs)} />
        </FlexContext.Provider>
      )
      const getCopySpecButton = (): HTMLElement | null =>
        screen.queryByRole("button", { name: "Copy Vega-Lite spec" })
      mockContainerHeight(200)
      const { rerender } = render(renderChart())
      const chart = screen.getByTestId("stVegaLiteChart")
      expect(chart).toBeVisible()
      expect(getCopySpecButton()).toBeInTheDocument()

      mockContainerHeight(0)
      rerender(renderChart())
      expect(chart).not.toBeVisible()
      // Clipping keeps the last drawing out of a scrolling parent's area.
      expect(chart).toHaveStyle("overflow: hidden")
      // No hidden toolbar buttons stay in the tab order.
      expect(screen.queryAllByRole("button")).toHaveLength(0)

      mockContainerHeight(200)
      rerender(renderChart())
      expect(chart).toBeVisible()
      expect(chart).not.toHaveStyle("overflow: hidden")
      expect(getCopySpecButton()).toBeInTheDocument()
    })

    it("keeps the chart visible at 0px without a definite-height parent", () => {
      // The fallback height keeps the chart sized here, so 0px is only a
      // transient measurement.
      mockContainerHeight(0)
      render(<ArrowVegaLiteChart {...getProps({}, stretchConfigs)} />)

      expect(screen.getByTestId("stVegaLiteChart")).toBeVisible()
    })

    const contentWidthConfigs = {
      widthConfig: { useContent: true },
      heightConfig: { useStretch: true },
    }

    it("size-contains a content-width chart with the default chart width", () => {
      render(<ArrowVegaLiteChart {...getProps({}, contentWidthConfigs)} />)

      const chart = screen.getByTestId("stVegaLiteChart")
      expect(chart).toHaveClass(PRINT_INTRINSIC_WIDTH_GRAPHIC_CLASS)
      expect(chart).toHaveStyle("contain: size;")
      expect(chart).toHaveStyle("contain-intrinsic-width: 25rem;")
      expect(chart).toHaveStyle("contain-intrinsic-height: 21.875rem;")
    })

    it("uses the spec width as the intrinsic width of a content-width chart", () => {
      render(
        <ArrowVegaLiteChart
          {...getProps(
            { spec: JSON.stringify({ mark: "bar", width: 250 }) },
            contentWidthConfigs
          )}
        />
      )

      const chart = screen.getByTestId("stVegaLiteChart")
      expect(chart).toHaveStyle("contain-intrinsic-width: 250px;")
      expect(chart).not.toHaveStyle("contain-intrinsic-width: 25rem;")
    })

    it("uses the default chart width for a content-width chart with a step width", () => {
      render(
        <ArrowVegaLiteChart
          {...getProps(
            { spec: JSON.stringify({ mark: "bar", width: { step: 20 } }) },
            contentWidthConfigs
          )}
        />
      )

      const chart = screen.getByTestId("stVegaLiteChart")
      expect(chart).toHaveStyle("contain-intrinsic-width: 25rem;")
      expect(chart).not.toHaveStyle("contain-intrinsic-width: 20px;")
    })

    it("gives a facet chart with a pixel height a full-height toolbar wrapper", () => {
      render(
        <ArrowVegaLiteChart
          {...getProps(
            {
              spec: JSON.stringify({
                facet: { row: { field: "group" } },
                spec: { mark: "bar" },
              }),
            },
            { heightConfig: { pixelHeight: 300 } }
          )}
        />
      )

      // The facet chart isn't size-contained, but it still needs a definite
      // height to measure. A fit-content wrapper would leave it at 0px.
      const chart = screen.getByTestId("stVegaLiteChart")
      expect(chart).not.toHaveStyle("contain: size;")
      expect(chart.parentElement).toHaveStyle("height: 100%;")
      expect(chart.parentElement).not.toHaveStyle("height: fit-content;")
    })

    it("size-contains a content-width chart with a pixel height", () => {
      render(
        <ArrowVegaLiteChart
          {...getProps(
            {},
            {
              widthConfig: { useContent: true },
              heightConfig: { pixelHeight: 200 },
            }
          )}
        />
      )

      const chart = screen.getByTestId("stVegaLiteChart")
      expect(chart).toHaveStyle("contain: size;")
      expect(chart).toHaveStyle("contain-intrinsic-width: 25rem;")
      expect(chart).toHaveStyle("height: 100%;")
    })

    it("does not size-contain a content-width composition", () => {
      render(
        <ArrowVegaLiteChart
          {...getProps(
            {
              spec: JSON.stringify({
                hconcat: [{ mark: "bar" }, { mark: "line" }],
              }),
            },
            contentWidthConfigs
          )}
        />
      )

      const chart = screen.getByTestId("stVegaLiteChart")
      expect(chart).not.toHaveStyle("contain: size;")
      // A fit-content wrapper keeps a sibling's height from being applied to
      // every concat child.
      expect(chart).toHaveStyle("height: auto;")
      expect(chart.parentElement).toHaveStyle("height: fit-content;")
      expect(chart.parentElement).not.toHaveStyle("height: 100%;")
      chart.classList.add("vega-embed")
      expect(chart).toHaveStyle("display: inline-block;")
    })

    it("still passes a container height to a composition in a definite-height container", () => {
      render(
        <FlexContext.Provider value={definiteHeightContext}>
          <ArrowVegaLiteChart
            {...getProps(
              {
                spec: JSON.stringify({
                  hconcat: [{ mark: "bar" }, { mark: "line" }],
                }),
              },
              contentWidthConfigs
            )}
          />
        </FlexContext.Provider>
      )

      const chart = screen.getByTestId("stVegaLiteChart")
      expect(chart).not.toHaveStyle("contain: size;")
      expect(chart).toHaveStyle("height: 100%;")
      expect(chart.parentElement).toHaveStyle("height: 100%;")
      expect(chart.parentElement).not.toHaveStyle("height: fit-content;")
    })

    it("does not set an intrinsic width on a stretch-width chart", () => {
      render(<ArrowVegaLiteChart {...getProps({}, stretchConfigs)} />)

      expect(screen.getByTestId("stVegaLiteChart")).not.toHaveStyle(
        "contain-intrinsic-width: 25rem;"
      )
    })

    it("marks a stretch-width, content-height chart as intrinsic-width for print", () => {
      render(
        <ArrowVegaLiteChart
          {...getProps(
            {},
            { widthConfig: { useStretch: true }, heightConfig: null }
          )}
        />
      )

      const chart = screen.getByTestId("stVegaLiteChart")
      expect(chart).not.toHaveStyle("contain: size;")
      expect(chart).toHaveClass(PRINT_INTRINSIC_WIDTH_GRAPHIC_CLASS)
    })

    describe("with parameter bindings", () => {
      const OriginalResizeObserver = globalThis.ResizeObserver
      const observedCallbacks = new Map<Element, ResizeObserverCallback>()

      beforeEach(() => {
        observedCallbacks.clear()
        globalThis.ResizeObserver = class {
          private readonly callback: ResizeObserverCallback

          constructor(callback: ResizeObserverCallback) {
            this.callback = callback
          }

          observe(target: Element): void {
            observedCallbacks.set(target, this.callback)
          }

          unobserve = vi.fn()
          disconnect = vi.fn()
        }
        vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
          elementRef: { current: null },
          values: [250, 400],
        })
      })

      afterEach(() => {
        globalThis.ResizeObserver = OriginalResizeObserver
      })

      /** Vega appends the bindings form to the chart container with the view. */
      const appendBindingsForm = (withControl: boolean): HTMLFormElement => {
        const bindingsForm = document.createElement("form")
        bindingsForm.className = "vega-bindings"
        if (withControl) {
          const binding = document.createElement("div")
          binding.className = "vega-bind"
          bindingsForm.appendChild(binding)
        }
        screen.getByTestId("stVegaLiteChart").appendChild(bindingsForm)
        return bindingsForm
      }

      it("leaves room for the binding controls in a container-driven height", () => {
        const { rerender } = render(
          <ArrowVegaLiteChart {...getProps({}, stretchConfigs)} />
        )
        expect(vegaEmbedMock.lastSpec?.height).toBe(400)

        const bindingsForm = appendBindingsForm(true)
        vegaEmbedMock.isViewReady = true
        rerender(<ArrowVegaLiteChart {...getProps({}, stretchConfigs)} />)

        const resizeBindings = observedCallbacks.get(bindingsForm)
        expect(resizeBindings).toBeDefined()
        act(() => {
          resizeBindings?.(
            [
              { borderBoxSize: [{ blockSize: 68, inlineSize: 250 }] },
            ] as unknown as ResizeObserverEntry[],
            {} as ResizeObserver
          )
        })

        expect(vegaEmbedMock.lastSpec?.height).toBe(332)

        // Entries without borderBoxSize fall back to the content rect.
        act(() => {
          resizeBindings?.(
            [
              { contentRect: { height: 50 } },
            ] as unknown as ResizeObserverEntry[],
            {} as ResizeObserver
          )
        })

        expect(vegaEmbedMock.lastSpec?.height).toBe(350)
      })

      it("keeps the spec height of a content-height chart with binding controls", () => {
        const getContentHeightProps = (): Props =>
          getProps(
            { spec: JSON.stringify({ mark: "bar", height: 200 }) },
            { widthConfig: { useStretch: true }, heightConfig: null }
          )
        const { rerender } = render(
          <ArrowVegaLiteChart {...getContentHeightProps()} />
        )

        const bindingsForm = appendBindingsForm(true)
        vegaEmbedMock.isViewReady = true
        rerender(<ArrowVegaLiteChart {...getContentHeightProps()} />)

        expect(observedCallbacks.has(bindingsForm)).toBe(false)
        expect(vegaEmbedMock.lastSpec?.height).toBe(200)
      })

      it("does not keep a previous binding height when the spec changes", () => {
        const container = document.createElement("div")
        vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
          elementRef: { current: container },
          values: [250, 400],
        })
        const { rerender } = render(
          <ArrowVegaLiteChart {...getProps({}, stretchConfigs)} />
        )
        expect(vegaEmbedMock.createdHeights.at(-1)).toBe(400)

        const bindingsForm = appendBindingsForm(true)
        vegaEmbedMock.isViewReady = true
        rerender(<ArrowVegaLiteChart {...getProps({}, stretchConfigs)} />)
        const resizeBindings = observedCallbacks.get(bindingsForm)
        act(() => {
          resizeBindings?.(
            [
              { borderBoxSize: [{ blockSize: 68, inlineSize: 250 }] },
            ] as unknown as ResizeObserverEntry[],
            {} as ResizeObserver
          )
        })
        expect(vegaEmbedMock.lastSpec?.height).toBe(332)

        bindingsForm.remove()
        const createdBefore = vegaEmbedMock.createdHeights.length
        rerender(
          <ArrowVegaLiteChart
            {...getProps(
              { spec: JSON.stringify({ mark: "line" }) },
              stretchConfigs
            )}
          />
        )

        const created = vegaEmbedMock.createdHeights.slice(createdBefore)
        expect(created.length).toBeGreaterThan(0)
        expect(created.every(height => height === 400)).toBe(true)
      })

      it("ignores a bindings form without binding controls", () => {
        const { rerender } = render(
          <ArrowVegaLiteChart {...getProps({}, stretchConfigs)} />
        )

        const bindingsForm = appendBindingsForm(false)
        vegaEmbedMock.isViewReady = true
        rerender(<ArrowVegaLiteChart {...getProps({}, stretchConfigs)} />)

        expect(observedCallbacks.has(bindingsForm)).toBe(false)
        expect(vegaEmbedMock.lastSpec?.height).toBe(400)
      })
    })
  })

  describe("isSingleViewChart", () => {
    it.each([
      [{ mark: "bar" }, true],
      [{ layer: [{ mark: "bar" }] }, true],
      [{ facet: { row: { field: "a" } }, spec: { mark: "bar" } }, false],
      [{ mark: "bar", encoding: { column: { field: "a" } } }, false],
      [{ hconcat: [{ mark: "bar" }] }, false],
      [{ vconcat: [{ mark: "bar" }] }, false],
      [{ concat: [{ mark: "bar" }] }, false],
      [{ repeat: ["a"], spec: { mark: "bar" } }, false],
    ])("returns the expected result for %j", (spec, expected) => {
      expect(isSingleViewChart(JSON.stringify(spec))).toBe(expected)
    })

    it("returns false for an invalid spec", () => {
      expect(isSingleViewChart("not json")).toBe(false)
    })
  })

  describe("getSpecWidth", () => {
    it.each([
      [{ width: 250 }, 250],
      [{ width: 0 }, undefined],
      [{ width: "container" }, undefined],
      [{ width: { step: 20 } }, undefined],
      [{ mark: "bar" }, undefined],
    ])("returns the numeric width for %j", (spec, expected) => {
      expect(getSpecWidth(JSON.stringify(spec))).toBe(expected)
    })
  })

  it("does not show 'Show data' when neither data nor datasets are provided", () => {
    render(<ArrowVegaLiteChart {...getProps({ data: null, datasets: [] })} />)

    expect(screen.queryByRole("button", { name: "Show data" })).toBeNull()
  })

  it("renders download and copy actions to the right of the show data action", () => {
    vegaEmbedMock.isViewReady = true

    render(
      <ArrowVegaLiteChart
        {...getProps({ data: { data: UNICODE }, datasets: [] })}
      />
    )

    // Selecting by accessible name also asserts each button exists.
    const showDataButton = screen.getByRole("button", { name: "Show data" })
    const downloadButton = screen.getByRole("button", {
      name: "Download as PNG",
    })
    const copyButton = screen.getByRole("button", {
      name: "Copy Vega-Lite spec",
    })

    // DOCUMENT_POSITION_FOLLOWING (4) means the argument node comes after the
    // reference node in the DOM, confirming left-to-right toolbar order.
    expect(
      showDataButton.compareDocumentPosition(downloadButton) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
    expect(
      downloadButton.compareDocumentPosition(copyButton) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
  })

  it("hides CSV export in table view and PNG download when data export is disabled", async () => {
    const user = userEvent.setup()
    vegaEmbedMock.isViewReady = true

    renderWithContexts(
      <ArrowVegaLiteChart
        {...getProps({ data: { data: UNICODE }, datasets: [] })}
      />,
      {
        libConfigContext: { disableDataExport: true },
      }
    )

    // The toolbar is only shown (opacity > 0) on hover, so assert presence in
    // the DOM rather than visibility here.
    expect(
      screen.queryByRole("button", { name: "Download as PNG" })
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole("button", { name: "Show data" })
    ).toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Show data" }))

    expect(
      await screen.findByRole("button", { name: "Show chart" })
    ).toBeInTheDocument()
    expect(
      screen.queryByRole("button", { name: "Download as CSV" })
    ).not.toBeInTheDocument()
  })

  it("keeps alt context on Show data and Show chart toolbar actions", async () => {
    const user = userEvent.setup()
    vegaEmbedMock.isViewReady = true

    render(
      <ArrowVegaLiteChart
        {...getProps({
          alt: "Revenue by product",
          data: { data: UNICODE },
          datasets: [],
        })}
      />
    )

    expect(
      screen.getByRole("button", {
        name: /^Show data: Revenue by product$/,
      })
    ).toBeInTheDocument()

    await user.click(
      screen.getByRole("button", {
        name: /^Show data: Revenue by product$/,
      })
    )

    expect(
      await screen.findByRole("button", {
        name: /^Show chart: Revenue by product$/,
      })
    ).toBeInTheDocument()
  })

  it("downloads the chart as a PNG when the toolbar action is clicked", async () => {
    vi.useFakeTimers()
    // Construct the pinned time via local-time components (not a UTC ISO string)
    // so the expected filename below matches regardless of the runner's timezone.
    vi.setSystemTime(new Date(2026, 6, 2, 16, 1, 0))
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    let downloadFilename: string | null = null
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
      function (this: HTMLAnchorElement) {
        downloadFilename = this.getAttribute("download")
      }
    )
    vegaEmbedMock.isViewReady = true

    render(<ArrowVegaLiteChart {...getProps()} />)

    await user.click(screen.getByRole("button", { name: "Download as PNG" }))

    await waitFor(() => expect(vegaEmbedMock.exportToPng).toHaveBeenCalled())
    expect(downloadFilename).toBe("2026-07-02T16-01_chart.png")
  })

  it("hides the copy spec toolbar action when data export is disabled", () => {
    renderWithContexts(<ArrowVegaLiteChart {...getProps()} />, {
      libConfigContext: { disableDataExport: true },
    })

    expect(
      screen.queryByRole("button", { name: "Copy Vega-Lite spec" })
    ).not.toBeInTheDocument()
  })

  it("shows the copy spec toolbar action on localhost", () => {
    render(<ArrowVegaLiteChart {...getProps()} />)

    expect(
      screen.getByRole("button", { name: "Copy Vega-Lite spec" })
    ).toBeInTheDocument()
  })

  it("does not show the copy spec toolbar action away from localhost", () => {
    mockWindowLocation("example.com")

    render(<ArrowVegaLiteChart {...getProps()} />)

    expect(
      screen.queryByRole("button", { name: "Copy Vega-Lite spec" })
    ).toBeNull()
  })

  it("copies the rendered Vega-Lite spec to the clipboard", async () => {
    const user = userEvent.setup()
    // userEvent.setup() installs its own clipboard stub, so re-establish our
    // spy afterwards to assert the exact text written to the clipboard.
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: mockWriteText },
    })
    render(<ArrowVegaLiteChart {...getProps()} />)

    const copyButton = screen.getByRole("button", {
      name: "Copy Vega-Lite spec",
    })
    const checkIconPath =
      "M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41L9 16.17z"

    expect(copyButton.querySelector(`path[d="${checkIconPath}"]`)).toBeNull()

    await user.click(copyButton)

    await waitFor(() =>
      expect(mockWriteText).toHaveBeenCalledWith(
        expect.stringContaining('"mark": "bar"')
      )
    )

    // After a successful copy the accessible name switches to "Copied!" so
    // assistive tech announces the state change (not just the icon swap).
    const copiedButton = await screen.findByRole("button", { name: "Copied!" })
    expect(
      copiedButton.querySelector(`path[d="${checkIconPath}"]`)
    ).toBeInTheDocument()
    expect(
      screen.queryByRole("button", { name: "Copy Vega-Lite spec" })
    ).toBeNull()
  })
})

describe("isFacetChart", () => {
  it.each([
    {
      name: "spec with facet property",
      spec: { facet: { field: "category" }, spec: { mark: "bar" } },
      expected: true,
    },
    {
      name: "spec with encoding.row",
      spec: { mark: "bar", encoding: { row: { field: "category" } } },
      expected: true,
    },
    {
      name: "spec with encoding.column",
      spec: { mark: "bar", encoding: { column: { field: "category" } } },
      expected: true,
    },
    {
      name: "spec with encoding.facet",
      spec: { mark: "bar", encoding: { facet: { field: "category" } } },
      expected: true,
    },
    {
      name: "simple chart without facet",
      spec: {
        mark: "bar",
        encoding: { x: { field: "a" }, y: { field: "b" } },
      },
      expected: false,
    },
  ])("returns $expected for $name", ({ spec, expected }) => {
    expect(isFacetChart(spec)).toBe(expected)
    expect(isFacetChart(JSON.stringify(spec))).toBe(expected)
  })

  it("returns false for invalid JSON string", () => {
    expect(isFacetChart("invalid json")).toBe(false)
  })
})

describe("hasNestedComposition", () => {
  it.each([
    {
      name: "vconcat containing hconcat",
      spec: {
        vconcat: [
          { mark: "bar", encoding: { x: { field: "a" } } },
          { hconcat: [{ mark: "point" }, { mark: "line" }] },
        ],
      },
      expected: true,
    },
    {
      name: "vconcat containing nested vconcat",
      spec: {
        vconcat: [
          { vconcat: [{ mark: "bar" }, { mark: "point" }] },
          { mark: "line" },
        ],
      },
      expected: true,
    },
    {
      name: "vconcat containing concat",
      spec: {
        vconcat: [
          { concat: [{ mark: "bar" }, { mark: "point" }] },
          { mark: "line" },
        ],
      },
      expected: true,
    },
    {
      name: "vconcat containing layer",
      spec: {
        vconcat: [
          { layer: [{ mark: "line" }, { mark: "point" }] },
          { mark: "bar" },
        ],
      },
      expected: true,
    },
    {
      name: "vconcat containing facet",
      spec: {
        vconcat: [
          {
            facet: { column: { field: "group" } },
            spec: { mark: "line", encoding: { x: { field: "a" } } },
          },
          { mark: "bar" },
        ],
      },
      expected: true,
    },
    {
      name: "vconcat containing repeat",
      spec: {
        vconcat: [
          {
            repeat: { row: ["a", "b"] },
            spec: { mark: "line", encoding: { x: { field: "a" } } },
          },
          { mark: "bar" },
        ],
      },
      expected: true,
    },
    {
      name: "simple vconcat without nested compositions",
      spec: {
        vconcat: [
          { mark: "bar", encoding: { x: { field: "a" }, y: { field: "b" } } },
          {
            mark: "point",
            encoding: { x: { field: "a" }, y: { field: "b" } },
          },
        ],
      },
      expected: false,
    },
    {
      name: "spec without vconcat",
      spec: { mark: "bar", encoding: { x: { field: "a" } } },
      expected: false,
    },
    {
      name: "hconcat at top level (not nested)",
      spec: { hconcat: [{ mark: "bar" }, { mark: "point" }] },
      expected: false,
    },
    {
      name: "vconcat that is not an array",
      spec: { vconcat: "not an array" },
      expected: false,
    },
  ])("returns $expected for $name", ({ spec, expected }) => {
    expect(hasNestedComposition(spec)).toBe(expected)
    expect(hasNestedComposition(JSON.stringify(spec))).toBe(expected)
  })

  it("returns false for invalid JSON string", () => {
    expect(hasNestedComposition("invalid json")).toBe(false)
  })

  it("handles non-object children in vconcat gracefully", () => {
    // Edge case: vconcat with null/primitive children mixed with valid ones
    const specWithNull = { vconcat: [null, { hconcat: [{ mark: "bar" }] }] }
    expect(hasNestedComposition(specWithNull)).toBe(true)

    const specWithPrimitives = {
      vconcat: ["invalid", 123, { layer: [{ mark: "line" }] }],
    }
    expect(hasNestedComposition(specWithPrimitives)).toBe(true)

    // Should still return false if no valid nested compositions
    const specOnlyPrimitives = { vconcat: [null, "string", 123] }
    expect(hasNestedComposition(specOnlyPrimitives)).toBe(false)
  })
})

describe("ArrowVegaLiteChart tooltip theme", () => {
  // Load the grid's DataFrame module up front, so the "Show data" click
  // doesn't spend the `findBy*` timeout on importing it.
  beforeAll(async () => {
    await import("~lib/components/widgets/DataFrame/ReadOnlyGrid")
  })

  const lightTextColor = normalizeCssColor(lightTheme.emotion.colors.bodyText)
  const darkTextColor = normalizeCssColor(darkTheme.emotion.colors.bodyText)

  const renderThemedCharts = (
    darkElementProps: Partial<VegaLiteChartProto> = {}
  ): HTMLElement[] => {
    render(
      <>
        <ThemeProvider theme={lightTheme.emotion}>
          <ArrowVegaLiteChart {...getProps({ id: "light" })} />
        </ThemeProvider>
        <ThemeProvider theme={darkTheme.emotion}>
          <ArrowVegaLiteChart
            {...getProps({ id: "dark", ...darkElementProps })}
          />
        </ThemeProvider>
      </>
    )
    return screen.getAllByTestId("stVegaLiteChart")
  }

  it("styles the tooltip from the chart under the pointer", async () => {
    const user = userEvent.setup()
    const [lightChart, darkChart] = renderThemedCharts()

    // The chart that mounted last inserted the last rule.
    expect(getLastTooltipRuleTextColor()).toBe(darkTextColor)

    await user.hover(lightChart)
    expect(getLastTooltipRuleTextColor()).toBe(lightTextColor)

    await user.hover(darkChart)
    expect(getLastTooltipRuleTextColor()).toBe(darkTextColor)
  })

  it("keeps the rule in place when the pointer enters the chart that owns it", async () => {
    const user = userEvent.setup()
    const [, darkChart] = renderThemedCharts()
    const ruleSheet = getLastTooltipRule()?.parentStyleSheet

    await user.hover(darkChart)

    expect(getLastTooltipRule()?.parentStyleSheet).toBe(ruleSheet)
  })

  it("styles the tooltip from the hovered chart after returning from the data view", async () => {
    const user = userEvent.setup()
    const [lightChart] = renderThemedCharts({
      data: { data: UNICODE },
      datasets: [],
    })

    await user.hover(lightChart)
    expect(getLastTooltipRuleTextColor()).toBe(lightTextColor)

    // The dark chart is the only one with data. Leaving the data view remounts
    // its rule, so it becomes the last rule again.
    await user.click(screen.getByRole("button", { name: "Show data" }))
    await user.click(await screen.findByRole("button", { name: "Show chart" }))
    expect(getLastTooltipRuleTextColor()).toBe(darkTextColor)

    await user.hover(screen.getAllByTestId("stVegaLiteChart")[0])
    expect(getLastTooltipRuleTextColor()).toBe(lightTextColor)
  })
})
