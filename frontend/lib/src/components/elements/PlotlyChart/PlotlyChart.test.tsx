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

import { act, render, screen } from "@testing-library/react"

import { PlotlyChart as PlotlyChartProto } from "@streamlit/protobuf"

import {
  FlexContext,
  type IFlexContext,
} from "~lib/components/core/Layout/FlexContext"
import { Direction } from "~lib/components/core/Layout/utils"
import { ElementFullscreenContext } from "~lib/components/shared/ElementFullscreen/ElementFullscreenContext"
import { mockTheme } from "~lib/mocks/mockTheme"
import { renderWithContexts } from "~lib/test_util"
import type { PlotParams } from "~lib/util/reactPlotlyCompat"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import FullscreenPlotlyChart, { PlotlyChart } from "./PlotlyChart"
import {
  applyTheming,
  handleClickEvent,
  handleSelection,
  sendEmptySelection,
} from "./utils"

// Mock Plotly component to capture props
const MockPlot = vi.fn((_props: unknown) => (
  <div data-testid="stPlotlyChartMock" />
))

vi.mock("react-plotly.js", () => ({
  default: (props: unknown) => MockPlot(props),
}))

// Mock dependencies. Tests override chartDimensions to simulate the measured container size.
const chartDimensions = vi.hoisted(() => ({
  width: 600,
  height: 450,
}))

vi.mock("~lib/hooks/useCalculatedDimensions", () => ({
  useCalculatedDimensions: () => ({
    width: chartDimensions.width,
    height: chartDimensions.height,
    elementRef: { current: null },
  }),
}))

vi.mock("~lib/hooks/useEmotionTheme", () => ({
  useEmotionTheme: () => mockTheme.emotion,
}))

vi.mock("./utils", () => ({
  applyTheming: vi.fn(spec => spec),
  handleSelection: vi.fn(),
  handleClickEvent: vi.fn(),
  sendEmptySelection: vi.fn(),
}))

const formClearHelperMocks = vi.hoisted(() => ({
  manageFormClearListener: vi.fn(),
  disconnect: vi.fn(),
}))

// PlotlyChart constructs a new FormClearHelper inside an effect, so the
// shared formClearHelperMocks spies let tests inspect calls across instances.
vi.mock("~lib/components/widgets/Form/FormClearHelper", () => {
  return {
    FormClearHelper: class FormClearHelper {
      public manageFormClearListener(...args: unknown[]): void {
        formClearHelperMocks.manageFormClearListener(...args)
      }
      public disconnect(): void {
        formClearHelperMocks.disconnect()
      }
    },
  }
})

const createWidgetManager = (): WidgetStateManager => {
  const mgr = new WidgetStateManager({
    sendRerunBackMsg: vi.fn(),
    formsDataChanged: vi.fn(),
  })
  mgr.getElementState = vi.fn()
  mgr.setElementState = vi.fn()
  return mgr
}

function getLastPlotProps(): PlotParams {
  const lastCall = MockPlot.mock.calls.at(-1)
  if (!lastCall) {
    throw new Error("Expected Plot to have been called")
  }
  return lastCall[0] as PlotParams
}

// Static test data - extracted to module level per coding guidelines
const DEFAULT_ELEMENT = new PlotlyChartProto({
  spec: JSON.stringify({
    data: [{ type: "scatter", x: [1, 2], y: [1, 2] }],
    layout: { title: "Test Chart" },
  }),
  config: JSON.stringify({}),
  selectionMode: [],
  id: "test_chart_id",
  theme: "streamlit",
})

describe("PlotlyChart Component", () => {
  // Create fresh widgetMgr for each test to avoid shared state
  let widgetMgr: WidgetStateManager

  const renderComponent = (
    props: Partial<React.ComponentProps<typeof PlotlyChart>> = {},
    contextValue: Record<string, unknown> = {},
    flexContext: IFlexContext | null = null
  ): ReturnType<typeof render> => {
    const finalContext = {
      expanded: false,
      width: 600,
      height: 500,
      expand: vi.fn(),
      collapse: vi.fn(),
      ...contextValue,
    }

    return render(
      <FlexContext.Provider value={flexContext}>
        <ElementFullscreenContext.Provider
          value={
            finalContext as React.ComponentProps<
              typeof ElementFullscreenContext.Provider
            >["value"]
          }
        >
          <PlotlyChart
            element={DEFAULT_ELEMENT}
            widgetMgr={widgetMgr}
            disabled={false}
            width={600}
            {...props}
          />
        </ElementFullscreenContext.Provider>
      </FlexContext.Provider>
    )
  }

  beforeEach(() => {
    vi.clearAllMocks()
    chartDimensions.width = 600
    chartDimensions.height = 450
    widgetMgr = createWidgetManager()
  })

  it("waits for a measured container width before drawing the plot", () => {
    chartDimensions.width = 0
    const { rerender } = renderWithContexts(
      <FullscreenPlotlyChart
        element={DEFAULT_ELEMENT}
        widgetMgr={widgetMgr}
        disabled={false}
      />
    )
    expect(screen.queryByTestId("stPlotlyChart")).not.toBeInTheDocument()
    expect(MockPlot).not.toHaveBeenCalled()

    chartDimensions.width = 640
    // A new element object bypasses memo() so the mocked width is read again.
    rerender(
      <FullscreenPlotlyChart
        element={new PlotlyChartProto(DEFAULT_ELEMENT)}
        widgetMgr={widgetMgr}
        disabled={false}
      />
    )
    expect(screen.getByTestId("stPlotlyChart")).toBeVisible()
    expect(getLastPlotProps().layout.width).toBe(640)
  })

  it("renders without crashing", () => {
    renderComponent()
    expect(screen.getByTestId("stPlotlyChart")).toBeVisible()
    expect(MockPlot).toHaveBeenCalled()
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

    it("size-contains a stretch chart and falls back to 450px", () => {
      renderComponent(stretchConfigs)

      const chart = screen.getByTestId("stPlotlyChart")
      expect(chart).toHaveStyle("contain: size;")
      expect(chart).toHaveStyle("contain-intrinsic-height: 450px;")
    })

    it("treats a figure height below 10 as a missing height", () => {
      chartDimensions.height = 0
      renderComponent({
        ...stretchConfigs,
        element: new PlotlyChartProto({
          ...DEFAULT_ELEMENT,
          spec: JSON.stringify({ data: [], layout: { height: 5 } }),
        }),
      })

      const chart = screen.getByTestId("stPlotlyChart")
      expect(chart).toHaveStyle("contain-intrinsic-height: 450px;")
      expect(getLastPlotProps().style?.display).toBeUndefined()
      expect(getLastPlotProps().layout?.height).toBe(450)
    })

    it("falls back to the figure's own height when it has one", () => {
      renderComponent({
        ...stretchConfigs,
        element: new PlotlyChartProto({
          ...DEFAULT_ELEMENT,
          spec: JSON.stringify({ data: [], layout: { height: 320 } }),
        }),
      })

      const chart = screen.getByTestId("stPlotlyChart")
      expect(chart).toHaveStyle("contain-intrinsic-height: 320px;")
      expect(chart).not.toHaveStyle("contain-intrinsic-height: 450px;")
    })

    it("claims no fallback height inside a container with a definite height", () => {
      renderComponent(stretchConfigs, {}, definiteHeightContext)

      const chart = screen.getByTestId("stPlotlyChart")
      expect(chart).toHaveStyle("contain: size;")
      expect(chart).toHaveStyle("contain-intrinsic-height: none;")
    })

    it("hides the plot below 10px in a definite-height container", () => {
      chartDimensions.height = 0
      renderComponent(stretchConfigs, {}, definiteHeightContext)

      expect(getLastPlotProps().style?.display).toBe("none")
    })

    it("shows the plot at 10px in a definite-height container", () => {
      chartDimensions.height = 10
      renderComponent(stretchConfigs, {}, definiteHeightContext)

      expect(getLastPlotProps().style?.display).toBeUndefined()
      expect(getLastPlotProps().layout?.height).toBe(10)
    })

    it("does not size-contain a fullscreen chart", () => {
      renderComponent(stretchConfigs, { expanded: true })

      expect(screen.getByTestId("stPlotlyChart")).not.toHaveStyle(
        "contain: size;"
      )
    })

    it("keeps the 450px fallback when a sub-10px box has no definite parent", () => {
      chartDimensions.height = 5
      renderComponent({
        widthConfig: { useStretch: true },
        heightConfig: { pixelHeight: 5 },
      })

      const chart = screen.getByTestId("stPlotlyChart")
      expect(chart).toHaveStyle("contain-intrinsic-height: 450px;")
      expect(getLastPlotProps().style?.display).toBeUndefined()
      expect(getLastPlotProps().layout?.height).toBe(450)
    })
  })

  describe("alt (accessible name)", () => {
    it("sets role=figure and aria-label when alt is provided", () => {
      renderComponent({
        element: new PlotlyChartProto({
          ...DEFAULT_ELEMENT,
          alt: "Scatter plot of three sample points",
        }),
      })
      // figure (not img) keeps descendants non-presentational so Plotly's
      // modebar buttons remain in the accessibility tree.
      expect(
        screen.getByRole("figure", {
          name: "Scatter plot of three sample points",
        })
      ).toBeVisible()
    })

    it("omits role and aria-label entirely when alt is not provided", () => {
      renderComponent()
      // An empty aria-label is worse than none, so the attribute must be
      // absent rather than present-but-empty. Unlabeled charts also omit
      // role so their accessibility tree stays unchanged.
      const chart = screen.getByTestId("stPlotlyChart")
      expect(chart).not.toHaveAttribute("role")
      expect(chart).not.toHaveAttribute("aria-label")
    })

    it.each([
      ["an empty string", ""],
      ["whitespace only", "   "],
    ])("omits role and aria-label when alt is %s", (_label, alt) => {
      renderComponent({
        element: new PlotlyChartProto({ ...DEFAULT_ELEMENT, alt }),
      })
      const chart = screen.getByTestId("stPlotlyChart")
      expect(chart).not.toHaveAttribute("role")
      expect(chart).not.toHaveAttribute("aria-label")
    })
  })

  it("initializes figure state correctly", () => {
    renderComponent()
    expect(applyTheming).toHaveBeenCalledWith(
      expect.objectContaining({
        layout: expect.objectContaining({ title: "Test Chart" }),
      }),
      "streamlit",
      expect.anything()
    )
  })

  it("recovers state from widgetMgr if available", () => {
    const savedFigure = { data: [], layout: { title: "Recovered" } }
    vi.mocked(widgetMgr.getElementState).mockReturnValue(savedFigure)

    renderComponent()

    const lastCallProps = getLastPlotProps()
    expect(lastCallProps.layout.title).toBe("Recovered")
  })

  it("updates dimensions based on context", () => {
    renderComponent({}, { width: 800 })

    const lastCallProps = getLastPlotProps()

    expect(lastCallProps.layout.width).toBe(800)
    expect(lastCallProps.layout.height).toBe(450)
  })

  it("handles fullscreen mode dimensions", () => {
    renderComponent({}, { expanded: true, height: 900, width: 1000 })

    const lastCallProps = getLastPlotProps()

    expect(lastCallProps.layout.width).toBe(1000)
    expect(lastCallProps.layout.height).toBe(900)
  })

  it("configures selection modes correctly (Points)", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      selectionMode: [PlotlyChartProto.SelectionMode.POINTS],
    })

    renderComponent({ element })

    const lastCallProps = getLastPlotProps()

    // Points selection -> clickmode: "event+select", dragmode: "pan"
    expect(lastCallProps.layout.clickmode).toBe("event+select")
    expect(lastCallProps.layout.dragmode).toBe("pan")
  })

  it("configures selection modes correctly (Box)", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      selectionMode: [PlotlyChartProto.SelectionMode.BOX],
    })

    renderComponent({ element })

    const lastCallProps = getLastPlotProps()

    // Box selection -> dragmode: "select"
    expect(lastCallProps.layout.dragmode).toBe("select")
    // clickmode is set to "event" via effect when dragmode is select/lasso
    expect(lastCallProps.layout.clickmode).toBe("event")
  })

  it("configures selection modes correctly (Lasso)", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      selectionMode: [PlotlyChartProto.SelectionMode.LASSO],
    })

    renderComponent({ element })

    const lastCallProps = getLastPlotProps()

    // Lasso selection -> dragmode: "lasso"
    expect(lastCallProps.layout.dragmode).toBe("lasso")
    // clickmode is set to "event" via effect when dragmode is select/lasso
    expect(lastCallProps.layout.clickmode).toBe("event")
  })

  it("disables interactions when disabled prop is true", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      selectionMode: [PlotlyChartProto.SelectionMode.POINTS],
    })

    renderComponent({ element, disabled: true })

    const lastCallProps = getLastPlotProps()

    // When disabled, clickmode should be "none" and dragmode should be "pan"
    expect(lastCallProps.layout.clickmode).toBe("none")
    expect(lastCallProps.layout.dragmode).toBe("pan")
  })

  it("handles empty spec gracefully", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      spec: "",
    })

    renderComponent({ element })

    const lastCallProps = getLastPlotProps()

    expect(lastCallProps.data).toEqual([])
    expect(lastCallProps.layout).toBeDefined()
  })

  it("calls handleSelection on selection event", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      selectionMode: [PlotlyChartProto.SelectionMode.POINTS],
    })

    renderComponent({ element })

    const lastCallProps = getLastPlotProps()
    const mockEvent = {} as Readonly<Plotly.PlotSelectionEvent>

    act(() => {
      lastCallProps.onSelected?.(mockEvent)
    })

    expect(handleSelection).toHaveBeenCalledWith(
      mockEvent,
      widgetMgr,
      expect.objectContaining({ id: DEFAULT_ELEMENT.id }),
      undefined
    )
  })

  it("calls sendEmptySelection on deselect event", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      selectionMode: [PlotlyChartProto.SelectionMode.POINTS],
    })

    renderComponent({ element })

    const lastCallProps = getLastPlotProps()

    act(() => {
      lastCallProps.onDeselect?.()
    })

    // It should call sendEmptySelection
    // And it also calls resetSelectionsCallback(false) inside component
    expect(sendEmptySelection).toHaveBeenCalledWith(
      widgetMgr,
      expect.objectContaining({ id: DEFAULT_ELEMENT.id }),
      undefined
    )
  })

  it("resets selections on double-click when selection is activated", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      selectionMode: [PlotlyChartProto.SelectionMode.POINTS],
    })

    renderComponent({ element })

    const lastCallProps = getLastPlotProps()

    // onDoubleClick should be defined when selection is activated
    expect(lastCallProps.onDoubleClick).toBeDefined()

    act(() => {
      lastCallProps.onDoubleClick?.()
    })

    // Double-click should reset selections by calling sendEmptySelection
    expect(sendEmptySelection).toHaveBeenCalledWith(
      widgetMgr,
      expect.objectContaining({ id: DEFAULT_ELEMENT.id }),
      undefined
    )
  })

  it("does not have double-click handler when selection is not activated", () => {
    // No selection mode means selection is not activated
    renderComponent()

    const lastCallProps = getLastPlotProps()

    // onDoubleClick should be undefined when selection is not activated
    expect(lastCallProps.onDoubleClick).toBeUndefined()
  })

  it("saves figure to widget state on update", () => {
    renderComponent()

    const lastCallProps = getLastPlotProps()
    const newFigure = {
      data: [],
      layout: { title: { text: "New Title" } },
      frames: null,
    }

    act(() => {
      lastCallProps.onUpdate?.(newFigure, document.createElement("div"))
    })

    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      DEFAULT_ELEMENT.id,
      "figure",
      newFigure
    )
  })

  it("adds fullscreen button to toolbar", () => {
    renderComponent()

    const lastCallProps = getLastPlotProps()
    const config = lastCallProps.config

    expect(config?.modeBarButtonsToAdd).toBeDefined()
    const fullscreenButton = config?.modeBarButtonsToAdd?.find(
      b => typeof b === "object" && b.name === "Fullscreen"
    )
    expect(fullscreenButton).toBeDefined()
    expect(fullscreenButton).toEqual(
      expect.objectContaining({ name: "Fullscreen", title: "Fullscreen" })
    )
  })

  it("removes the image download button when data export is disabled", () => {
    renderWithContexts(
      <ElementFullscreenContext.Provider
        value={{
          expanded: false,
          width: 600,
          height: 500,
          expand: vi.fn(),
          collapse: vi.fn(),
        }}
      >
        <PlotlyChart
          element={DEFAULT_ELEMENT}
          widgetMgr={widgetMgr}
          disabled={false}
          width={600}
        />
      </ElementFullscreenContext.Provider>,
      { libConfigContext: { disableDataExport: true } }
    )

    expect(screen.getByTestId("stPlotlyChart")).toBeVisible()
    expect(getLastPlotProps().config?.modeBarButtonsToRemove).toContain(
      "toImage"
    )
  })

  it("keeps the image download button when data export is enabled", () => {
    renderComponent()

    expect(screen.getByTestId("stPlotlyChart")).toBeVisible()
    expect(getLastPlotProps().config?.modeBarButtonsToRemove).not.toContain(
      "toImage"
    )
  })

  it("hides the Plotly Cloud share button by default", () => {
    renderComponent()

    const lastCallProps = getLastPlotProps()
    const config = lastCallProps.config

    expect(config?.showSendToCloud).toBe(false)
    expect(config?.displaylogo).toBe(false)
    expect(config?.modeBarButtonsToRemove).toEqual(
      expect.arrayContaining(["sendChartToCloud", "lasso2d", "select2d"])
    )
  })

  it("respects an explicit showSendToCloud config", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      config: JSON.stringify({ showSendToCloud: true }),
    })
    renderComponent({ element })

    const lastCallProps = getLastPlotProps()
    expect(lastCallProps.config?.showSendToCloud).toBe(true)
    expect(lastCallProps.config?.modeBarButtonsToRemove).not.toContain(
      "sendChartToCloud"
    )
  })

  it("keeps Streamlit toolbar defaults when the user customizes modeBarButtonsToRemove", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      config: JSON.stringify({ modeBarButtonsToRemove: ["zoom"] }),
    })
    renderComponent({ element })

    const lastCallProps = getLastPlotProps()
    expect(lastCallProps.config?.displaylogo).toBe(false)
    expect(lastCallProps.config?.modeBarButtonsToRemove).toEqual([
      "zoom",
      "lasso2d",
      "select2d",
      "sendChartToCloud",
    ])
    expect(lastCallProps.config?.showSendToCloud).toBe(false)
  })

  it("preserves an explicit displaylogo config", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      config: JSON.stringify({ displaylogo: true }),
    })
    renderComponent({ element })

    expect(getLastPlotProps().config?.displaylogo).toBe(true)
  })

  it("handles fullscreen button click", () => {
    const expandMock = vi.fn()
    renderComponent({}, { expanded: false, expand: expandMock })

    const lastCallProps = getLastPlotProps()
    const config = lastCallProps.config
    const fullscreenButton = config?.modeBarButtonsToAdd?.find(
      b => typeof b === "object" && b.name === "Fullscreen"
    )

    act(() => {
      if (typeof fullscreenButton === "object") {
        fullscreenButton.click(
          document.createElement("div") as unknown as Parameters<
            typeof fullscreenButton.click
          >[0],
          new MouseEvent("click")
        )
      }
    })

    expect(expandMock).toHaveBeenCalled()
  })

  it("migrates plotly.js v3 mapbox figures so they render on v4", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      spec: JSON.stringify({
        data: [{ type: "scattermapbox", lon: [0], lat: [51.5] }],
        layout: {
          mapbox: {
            style: "mapbox://styles/mapbox/light-v10",
            accesstoken: "secret",
          },
        },
      }),
      config: JSON.stringify({ mapboxAccessToken: "secret" }),
    })

    renderComponent({ element })

    const lastCallProps = getLastPlotProps()
    expect(lastCallProps.data).toEqual([
      { type: "scattermap", lon: [0], lat: [51.5] },
    ])
    expect(lastCallProps.layout).toEqual(
      expect.objectContaining({
        map: { style: "light" },
      })
    )
    expect(
      (lastCallProps.layout as { mapbox?: unknown }).mapbox
    ).toBeUndefined()
    expect(
      (lastCallProps.config as { mapboxAccessToken?: string } | undefined)
        ?.mapboxAccessToken
    ).toBeUndefined()
  })

  it("hides sharing when the element has no config", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      config: "",
    })
    renderComponent({ element })

    const lastCallProps = getLastPlotProps()
    expect(lastCallProps.config?.showSendToCloud).toBe(false)
    expect(lastCallProps.config?.modeBarButtonsToRemove).toEqual(
      expect.arrayContaining(["sendChartToCloud"])
    )
  })

  it("collapses fullscreen from the plotly toolbar", () => {
    const collapseMock = vi.fn()
    renderComponent({}, { expanded: true, collapse: collapseMock })

    const lastCallProps = getLastPlotProps()
    const config = lastCallProps.config
    const fullscreenButton = config?.modeBarButtonsToAdd?.find(
      b => typeof b === "object" && b.name === "Close fullscreen"
    )
    expect(fullscreenButton).toEqual(
      expect.objectContaining({
        name: "Close fullscreen",
        title: "Close fullscreen",
      })
    )

    act(() => {
      if (typeof fullscreenButton === "object") {
        fullscreenButton.click(
          document.createElement("div") as unknown as Parameters<
            typeof fullscreenButton.click
          >[0],
          new MouseEvent("click")
        )
      }
    })

    expect(collapseMock).toHaveBeenCalled()
    expect(screen.getByTestId("stPlotlyChartMock")).toBeVisible()
  })

  it("forwards clicks when point selection is enabled", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      selectionMode: [PlotlyChartProto.SelectionMode.POINTS],
    })
    renderComponent({ element })

    const lastCallProps = getLastPlotProps()
    const mockEvent = {} as Readonly<Plotly.PlotMouseEvent>

    act(() => {
      lastCallProps.onClick?.(mockEvent)
    })

    expect(handleClickEvent).toHaveBeenCalledWith(
      mockEvent,
      widgetMgr,
      expect.objectContaining({ id: DEFAULT_ELEMENT.id }),
      undefined
    )
  })

  it("ignores the click Plotly emits right after a double-click", () => {
    vi.useFakeTimers()
    try {
      const element = new PlotlyChartProto({
        ...DEFAULT_ELEMENT,
        selectionMode: [PlotlyChartProto.SelectionMode.POINTS],
      })
      renderComponent({ element })
      const mockEvent = {} as Readonly<Plotly.PlotMouseEvent>

      act(() => {
        getLastPlotProps().onDoubleClick?.()
        getLastPlotProps().onClick?.(mockEvent)
      })

      expect(sendEmptySelection).toHaveBeenCalled()
      expect(handleClickEvent).not.toHaveBeenCalled()

      act(() => {
        vi.advanceTimersByTime(0)
        getLastPlotProps().onClick?.(mockEvent)
      })

      expect(handleClickEvent).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it("handles the next click after a double-click off the data", () => {
    vi.useFakeTimers()
    try {
      const element = new PlotlyChartProto({
        ...DEFAULT_ELEMENT,
        selectionMode: [PlotlyChartProto.SelectionMode.POINTS],
      })
      renderComponent({ element })
      const mockEvent = {} as Readonly<Plotly.PlotMouseEvent>

      act(() => {
        getLastPlotProps().onDoubleClick?.()
      })
      act(() => {
        vi.advanceTimersByTime(0)
      })
      act(() => {
        getLastPlotProps().onClick?.(mockEvent)
      })

      expect(handleClickEvent).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it("does not attach a click handler when point selection is not enabled", () => {
    renderComponent()

    expect(getLastPlotProps().onClick).toBeUndefined()
    expect(handleClickEvent).not.toHaveBeenCalled()
  })

  it("clears selected points after the reset selection timeout", () => {
    vi.useFakeTimers()
    try {
      const element = new PlotlyChartProto({
        ...DEFAULT_ELEMENT,
        selectionMode: [PlotlyChartProto.SelectionMode.POINTS],
      })
      renderComponent({ element })

      act(() => {
        getLastPlotProps().onDoubleClick?.()
      })

      act(() => {
        vi.advanceTimersByTime(50)
      })

      const figureData = getLastPlotProps().data
      expect(figureData[0]).toEqual(
        expect.objectContaining({ selectedpoints: null })
      )
    } finally {
      vi.useRealTimers()
    }
  })

  it("registers a form-clear listener that resets selections", () => {
    const element = new PlotlyChartProto({
      ...DEFAULT_ELEMENT,
      formId: "plotly-form",
      selectionMode: [PlotlyChartProto.SelectionMode.POINTS],
    })
    const { unmount } = renderComponent({ element })

    expect(formClearHelperMocks.manageFormClearListener).toHaveBeenCalledWith(
      widgetMgr,
      "plotly-form",
      expect.any(Function)
    )

    const onFormClear = formClearHelperMocks.manageFormClearListener.mock
      .calls[0][2] as () => void
    act(() => {
      onFormClear()
    })

    expect(sendEmptySelection).toHaveBeenCalledWith(
      widgetMgr,
      expect.objectContaining({ id: DEFAULT_ELEMENT.id }),
      undefined
    )

    unmount()
    expect(formClearHelperMocks.disconnect).toHaveBeenCalled()
  })

  it("saves figure to widget state on initialize", () => {
    renderComponent()

    const figure = {
      data: [],
      layout: { title: { text: "Initial" } },
      frames: null,
    }
    act(() => {
      getLastPlotProps().onInitialized?.(figure, document.createElement("div"))
    })

    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      DEFAULT_ELEMENT.id,
      "figure",
      figure
    )
  })
})
