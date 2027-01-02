/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

import { act, screen } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"
import {
  Float64,
  Table,
  tableToIPC,
  Utf8,
  vectorFromArray,
} from "apache-arrow"
import { getLogger } from "loglevel"

import {
  type ArrowNamedDataSet,
  EChartsChart as EChartsChartProto,
  streamlit,
} from "@streamlit/protobuf"

import {
  FlexContext,
  type IFlexContext,
} from "~lib/components/core/Layout/FlexContext"
import { Direction } from "~lib/components/core/Layout/utils"
import { ElementFullscreenContext } from "~lib/components/shared/ElementFullscreen/ElementFullscreenContext"
import type * as LazyReadOnlyGridModule from "~lib/components/widgets/DataFrame/LazyReadOnlyGrid"
import { mockTheme } from "~lib/mocks/mockTheme"
import { render, renderWithContexts } from "~lib/test_util"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import { EChartsChart } from "./EChartsChart"
import { resetPageWheelClockForTests } from "./insideDataZoomWheel"
import { resetChartFontsForTests } from "./useChartFontsReady"

const LOG = getLogger("EChartsChart")

const { mockInit, mockChart } = vi.hoisted(() => {
  const mockChart = {
    setOption: vi.fn(),
    setTheme: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
    isDisposed: vi.fn(() => false),
    getDataURL: vi.fn(() => "data:image/png;base64,AAA"),
    on: vi.fn(),
    off: vi.fn(),
    getZr: vi.fn(() => ({ on: vi.fn(), off: vi.fn() })),
    dispatchAction: vi.fn(),
    convertFromPixel: vi.fn(),
    getOption: vi.fn(() => ({})),
  }
  return {
    mockInit: vi.fn(
      (_dom?: unknown, _theme?: unknown, _opts?: unknown) => mockChart
    ),
    mockChart,
  }
})

const { mockContainerRef } = vi.hoisted(() => ({
  mockContainerRef: { current: null as HTMLDivElement | null },
}))

/** Lets a test override the emotion theme to simulate a runtime theme switch. */
const { themeHolder } = vi.hoisted(() => {
  const themeHolder: { override: unknown } = { override: null }
  return { themeHolder }
})

vi.mock("echarts", () => ({
  init: mockInit,
  // Registered chart types; the tests use "notAChart" for an unknown one.
  ComponentModel: {
    getClass: (_mainType: string, subType?: string) =>
      subType === "notAChart" ? undefined : Object,
  },
}))

/** The props of the last rendered data table (the real grid still renders). */
const { gridPropsHolder } = vi.hoisted(() => ({
  gridPropsHolder: { last: undefined as { height?: number } | undefined },
}))

vi.mock(
  "~lib/components/widgets/DataFrame/LazyReadOnlyGrid",
  async importOriginal => {
    const actual = await importOriginal<typeof LazyReadOnlyGridModule>()
    return {
      ...actual,
      LazyReadOnlyGrid: (
        props: Parameters<typeof actual.LazyReadOnlyGrid>[0]
      ): ReactElement => {
        gridPropsHolder.last = props
        return <actual.LazyReadOnlyGrid {...props} />
      },
    }
  }
)

/** Lets a test change the measured size to simulate a container resize. */
const { dimensionsHolder } = vi.hoisted(() => ({
  dimensionsHolder: { width: 600, height: 400 },
}))

vi.mock("~lib/hooks/useCalculatedDimensions", () => ({
  useCalculatedDimensions: () => ({
    width: dimensionsHolder.width,
    height: dimensionsHolder.height,
    elementRef: mockContainerRef,
  }),
}))

vi.mock("~lib/hooks/useEmotionTheme", () => ({
  useEmotionTheme: () => themeHolder.override ?? mockTheme.emotion,
}))

const DEFAULT_SPEC = JSON.stringify({
  xAxis: { type: "category", data: ["A", "B", "C"] },
  yAxis: { type: "value" },
  series: [{ type: "bar", data: [1, 2, 3] }],
})

function createElement(
  overrides: Partial<EChartsChartProto> = {}
): EChartsChartProto {
  return new EChartsChartProto({
    spec: DEFAULT_SPEC,
    theme: "streamlit",
    renderer: EChartsChartProto.Renderer.CANVAS,
    id: "",
    formId: "",
    ...overrides,
  })
}

function applyMockEchartsAria(option: Record<string, unknown>): void {
  const dom = mockContainerRef.current
  if (!dom) {
    return
  }
  const aria = option.aria as
    | {
        enabled?: boolean
        label?: { enabled?: boolean; description?: string }
      }
    | undefined
  const enabled = aria?.enabled !== false
  if (!enabled) {
    // ECharts 6.1 leaves stale role/aria-label behind when ARIA is disabled.
    return
  }
  // ECharts setLabel returns before writing role/aria-label when label.enabled
  // is false.
  if (aria?.label?.enabled === false) {
    return
  }
  dom.setAttribute("role", "img")
  const description = aria?.label?.description
  if (typeof description === "string" && description.length > 0) {
    dom.setAttribute("aria-label", description)
    return
  }
  const series = option.series
  const seriesList = Array.isArray(series) ? series : series ? [series] : []
  const hasPoints = seriesList.some(entry => {
    if (!entry || typeof entry !== "object") {
      return false
    }
    const data = (entry as { data?: unknown }).data
    return Array.isArray(data) && data.length > 0
  })
  if (hasPoints) {
    dom.setAttribute("aria-label", "This is a chart.")
  }
  // ECharts 6.1 returns without clearing aria-label when seriesCnt < 1.
}

describe("EChartsChart", () => {
  let widgetMgr: WidgetStateManager

  const Wrapper = ({
    element,
    isFullScreen = false,
    disabled = false,
    collapse,
    heightConfig,
  }: {
    element: EChartsChartProto
    isFullScreen?: boolean
    disabled?: boolean
    collapse?: () => void
    heightConfig?: streamlit.HeightConfig.$Properties
  }): ReactElement => {
    const contextValue = useMemo(
      () => ({
        expanded: isFullScreen,
        width: 600,
        // Like the real wrapper, the screen height is only set when expanded.
        height: isFullScreen ? 400 : undefined,
        expand: vi.fn(),
        collapse: collapse ?? vi.fn(),
      }),
      [isFullScreen, collapse]
    )
    return (
      <ElementFullscreenContext.Provider value={contextValue}>
        <EChartsChart
          element={element}
          widgetMgr={widgetMgr}
          disabled={disabled}
          heightConfig={heightConfig}
        />
      </ElementFullscreenContext.Provider>
    )
  }

  beforeEach(() => {
    vi.clearAllMocks()
    // Chart errors are logged; keep the expected ones out of the test output.
    vi.spyOn(LOG, "error").mockImplementation(() => {})
    resetPageWheelClockForTests()
    mockContainerRef.current = null
    themeHolder.override = null
    dimensionsHolder.width = 600
    dimensionsHolder.height = 400
    gridPropsHolder.last = undefined
    // Restore the shared-instance default; a test below overrides it locally.
    mockInit.mockImplementation(() => mockChart)
    mockChart.isDisposed.mockReturnValue(false)
    mockChart.setOption.mockImplementation(
      (option: Record<string, unknown>) => {
        applyMockEchartsAria(option)
      }
    )
    widgetMgr = new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    })
  })

  it("initializes an ECharts instance and applies the option", () => {
    render(<Wrapper element={createElement()} />)

    expect(mockInit).toHaveBeenCalledTimes(1)
    const [, themeArg, initOpts] = mockInit.mock.calls[0]
    expect(themeArg).toBeDefined()
    expect(initOpts).toEqual({ renderer: "canvas" })

    expect(mockChart.setOption).toHaveBeenCalledTimes(1)
    const [appliedOption, applyOpts] = mockChart.setOption.mock.calls[0]
    expect(applyOpts).toEqual({ notMerge: true })
    // Streamlit theming defaults were applied non-destructively.
    expect(appliedOption.aria).toEqual({ enabled: true })
    expect(appliedOption.series[0].cursor).toBe("default")
    // The resize that coincides with init is skipped (echarts sizes at init),
    // avoiding a benign "resize during main process" warning.
    expect(mockChart.resize).not.toHaveBeenCalled()
    expect(screen.getByTestId("stEChartsChart")).toBeVisible()
  })

  it("resizes when the container size changes after init", () => {
    const { rerender } = render(<Wrapper element={createElement()} />)
    expect(mockChart.resize).not.toHaveBeenCalled()

    dimensionsHolder.width = 800
    rerender(<Wrapper element={createElement()} />)

    expect(mockChart.resize).toHaveBeenCalledTimes(1)
  })

  it("waits for the theme fonts before the first layout", async () => {
    let resolveLoad: () => void = () => undefined
    Object.defineProperty(document, "fonts", {
      configurable: true,
      value: {
        check: vi.fn(() => false),
        load: vi.fn(
          () =>
            new Promise<void>(resolve => {
              resolveLoad = resolve
            })
        ),
      },
    })

    try {
      render(<Wrapper element={createElement()} />)
      // Measuring text now would cache the fallback font's widths.
      expect(mockInit).not.toHaveBeenCalled()

      await act(async () => {
        resolveLoad()
        await Promise.resolve()
      })

      expect(mockInit).toHaveBeenCalledTimes(1)
      expect(mockChart.setOption).toHaveBeenCalledTimes(1)
    } finally {
      Object.defineProperty(document, "fonts", {
        configurable: true,
        value: undefined,
      })
      resetChartFontsForTests()
    }
  })

  it("doesn't wait for fonts when theme is None", () => {
    Object.defineProperty(document, "fonts", {
      configurable: true,
      value: {
        check: vi.fn(() => false),
        // Never settles, so only a chart that skips the wait can init.
        load: vi.fn(() => new Promise<void>(vi.fn())),
      },
    })

    try {
      // An unthemed chart uses ECharts' own fonts.
      render(<Wrapper element={createElement({ theme: "" })} />)
      expect(mockInit).toHaveBeenCalledTimes(1)
    } finally {
      Object.defineProperty(document, "fonts", {
        configurable: true,
        value: undefined,
      })
      resetChartFontsForTests()
    }
  })

  it("prunes pixel-only brush when a new instance inits at a different size", () => {
    const createIsolatedMockChart = (): typeof mockChart => {
      const chart = {
        setOption: vi.fn((option: Record<string, unknown>) => {
          applyMockEchartsAria(option)
        }),
        setTheme: vi.fn(),
        resize: vi.fn(),
        dispose: vi.fn(() => {
          chart.isDisposed.mockReturnValue(true)
        }),
        isDisposed: vi.fn(() => false),
        getDataURL: vi.fn(() => "data:image/png;base64,AAA"),
        on: vi.fn(),
        off: vi.fn(),
        getZr: vi.fn(() => ({ on: vi.fn(), off: vi.fn() })),
        dispatchAction: vi.fn(),
        convertFromPixel: vi.fn(),
        getOption: vi.fn(() => ({})),
      }
      return chart
    }
    const firstChart = createIsolatedMockChart()
    const secondChart = createIsolatedMockChart()
    mockInit
      .mockImplementationOnce(() => firstChart)
      .mockImplementationOnce(() => secondChart)

    const element = createElement({
      id: "chart-id",
      selectionActivated: true,
    })
    const { rerender } = render(<Wrapper element={element} />)
    expect(mockInit).toHaveBeenCalledTimes(1)
    expect(firstChart.resize).not.toHaveBeenCalled()

    widgetMgr.setElementState("chart-id", "brushSelection", [
      {
        brushId: "brush-0",
        brushIndex: 0,
        areas: [
          {
            brushType: "rect",
            range: [
              [10, 20],
              [30, 40],
            ],
          },
        ],
        selected: [],
      },
    ])

    dimensionsHolder.width = 800
    dimensionsHolder.height = 500
    rerender(
      <Wrapper
        element={createElement({
          id: "chart-id",
          selectionActivated: true,
          renderer: EChartsChartProto.Renderer.SVG,
        })}
      />
    )

    expect(mockInit).toHaveBeenCalledTimes(2)
    expect(secondChart.resize).not.toHaveBeenCalled()
    expect(secondChart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      brushIndex: 0,
      areas: [],
    })
  })

  it("resizes on the first positive size after a 0x0 init", () => {
    const { rerender } = render(<Wrapper element={createElement()} />)
    expect(mockInit).toHaveBeenCalledTimes(1)
    mockChart.resize.mockClear()

    // Recreate the instance (a renderer switch is the one change still fixed
    // at init time) while the hook reports 0x0, as during a layout reflow.
    const svgElement = createElement({
      renderer: EChartsChartProto.Renderer.SVG,
    })
    dimensionsHolder.width = 0
    dimensionsHolder.height = 0
    rerender(<Wrapper element={svgElement} />)
    expect(mockInit).toHaveBeenCalledTimes(2)
    expect(mockChart.resize).not.toHaveBeenCalled()

    dimensionsHolder.width = 600
    dimensionsHolder.height = 400
    rerender(<Wrapper element={svgElement} />)
    expect(mockChart.resize).toHaveBeenCalledTimes(1)
  })

  it("does not dispose the instance when dimensions transiently report 0", () => {
    const { rerender } = render(<Wrapper element={createElement()} />)
    mockChart.resize.mockClear()
    const disposeCalls = mockChart.dispose.mock.calls.length

    dimensionsHolder.width = 0
    dimensionsHolder.height = 0
    rerender(<Wrapper element={createElement()} />)

    expect(mockChart.dispose).toHaveBeenCalledTimes(disposeCalls)
    expect(mockChart.resize).not.toHaveBeenCalled()
  })

  it("does not bind selection handlers when disabled", () => {
    widgetMgr.setElementState("chart-id", "selectedPoints", [
      { seriesIndex: 0, dataIndex: [0] },
    ])
    widgetMgr.setElementState("chart-id", "brushSelection", [
      {
        brushId: "brush-0",
        brushIndex: 0,
        areas: [{ brushType: "lineX", coordRange: [0, 2] }],
        selected: [],
      },
    ])

    render(
      <Wrapper
        element={createElement({ id: "chart-id", selectionActivated: true })}
        disabled={true}
      />
    )

    expect(mockInit).toHaveBeenCalledTimes(1)
    // Only the restore's own hit-test listener is added, and it is removed
    // right away.
    const listeners = mockChart.on.mock.calls
    const eventNames = listeners.map(([eventName]) => eventName)
    expect(eventNames).not.toContain("selectchanged")
    expect(eventNames).not.toContain("brushEnd")
    for (const [eventName, handler] of listeners) {
      expect(mockChart.off).toHaveBeenCalledWith(eventName, handler)
    }
    // Disabled bind still restores the overlay so a disconnect / setOption
    // cannot drop the highlight. Handlers stay unbound.
    expect(mockChart.dispatchAction).toHaveBeenCalledWith({
      type: "select",
      seriesIndex: 0,
      dataIndex: [0],
    })
    expect(mockChart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      brushIndex: 0,
      areas: [{ brushType: "lineX", coordRange: [0, 2] }],
    })
  })

  it("disables pointer events on a disabled selection widget", () => {
    render(
      <Wrapper
        element={createElement({ id: "chart-id", selectionActivated: true })}
        disabled={true}
      />
    )

    expect(screen.getByTestId("stEChartsChart")).toHaveStyle({
      pointerEvents: "none",
    })
  })

  it("keeps pointer events on a display-only chart when the host is disabled", () => {
    render(
      <Wrapper
        element={createElement({ id: "styled_chart" })}
        disabled={true}
      />
    )

    expect(screen.getByTestId("stEChartsChart")).not.toHaveStyle({
      pointerEvents: "none",
    })
  })

  it("does not bind selection handlers for a keyed display-only chart", () => {
    render(
      <Wrapper
        element={createElement({
          id: "styled_chart",
          spec: JSON.stringify({
            xAxis: { type: "category", data: ["A", "B", "C"] },
            yAxis: { type: "value" },
            series: [{ type: "bar", data: [1, 2, 3], selectedMode: true }],
          }),
        })}
      />
    )

    expect(mockInit).toHaveBeenCalledTimes(1)
    expect(mockChart.on).not.toHaveBeenCalled()
  })

  it("binds selection handlers when selection is activated", () => {
    render(
      <Wrapper
        element={createElement({ id: "chart-id", selectionActivated: true })}
      />
    )

    expect(mockChart.on).toHaveBeenCalled()
  })

  it("renders display-only charts (empty id) without binding selection handlers", () => {
    render(<Wrapper element={createElement({ id: "" })} />)

    expect(mockInit).toHaveBeenCalledTimes(1)
    expect(mockChart.on).not.toHaveBeenCalled()
    expect(screen.queryByTestId("stEChartsChartError")).not.toBeInTheDocument()
  })

  it("passes the SVG renderer through to echarts.init", () => {
    render(
      <Wrapper
        element={createElement({ renderer: EChartsChartProto.Renderer.SVG })}
      />
    )

    expect(mockInit.mock.calls[0][2]).toEqual({ renderer: "svg" })
  })

  it("does not pass a theme object when theme is None", () => {
    render(<Wrapper element={createElement({ theme: "" })} />)

    expect(mockInit.mock.calls[0][1]).toBeUndefined()
    // theme=None skips visual styling but keeps the accessibility default.
    const [appliedOption] = mockChart.setOption.mock.calls[0]
    expect(appliedOption.aria).toEqual({ enabled: true })
    expect(appliedOption.grid).toBeUndefined()
  })

  it.each([
    ["the Streamlit theme", "streamlit"],
    ["theme=None", ""],
  ])(
    "turns string tooltip and label formatters into functions with %s",
    (_, theme) => {
      const spec = JSON.stringify({
        ...JSON.parse(DEFAULT_SPEC),
        yAxis: { type: "value", axisLabel: { formatter: "%d pts" } },
        tooltip: { formatter: "{b}: {@[1]}", valueFormatter: "%d units" },
      })
      render(<Wrapper element={createElement({ spec, theme })} />)

      const [appliedOption] = mockChart.setOption.mock.calls[0]
      expect(appliedOption.tooltip.formatter).toBeTypeOf("function")
      expect(appliedOption.tooltip.valueFormatter(5)).toBe("5 units")
      expect(appliedOption.yAxis.axisLabel.formatter(5)).toBe("5 pts")
    }
  )

  it.each([
    ["sets", "the Streamlit theme", "streamlit", "function"],
    ["skips", "theme=None", "", "undefined"],
  ] as const)(
    "%s the time axis label formatter with %s",
    (_action, _case, theme, expectedType) => {
      const spec = JSON.stringify({
        xAxis: { type: "time" },
        yAxis: { type: "value" },
        tooltip: { trigger: "axis" },
        series: [{ type: "line", data: [["2026-08-18", 1]] }],
      })
      render(<Wrapper element={createElement({ spec, theme })} />)

      const [appliedOption] = mockChart.setOption.mock.calls[0]
      expect(appliedOption.xAxis.axisPointer?.label?.formatter).toBeTypeOf(
        expectedType
      )
    }
  )

  it("leaves the chart container's role to ECharts", () => {
    render(<Wrapper element={createElement()} />)

    // ECharts sets role="img" and an aria-label on this same element when
    // aria.enabled is on. We do not declare the role in JSX, so users who
    // opt out can have those attributes reconciled away.
    const chart = screen.getByTestId("stEChartsChart")
    expect(chart).toHaveAttribute("role", "img")
    expect(chart).toHaveAttribute("aria-label")
  })

  it("clears stale ECharts ARIA when a later option disables it", () => {
    const { rerender } = render(<Wrapper element={createElement()} />)
    const chart = screen.getByTestId("stEChartsChart")
    expect(chart).toHaveAttribute("role", "img")

    const spec = JSON.stringify({
      ...JSON.parse(DEFAULT_SPEC),
      aria: { enabled: false },
    })
    rerender(<Wrapper element={createElement({ spec })} />)

    expect(chart).not.toHaveAttribute("role")
    expect(chart).not.toHaveAttribute("aria-label")
  })

  it("drops an unnamed role=img on an empty series", () => {
    const spec = JSON.stringify({
      xAxis: { type: "category", data: [] },
      yAxis: { type: "value" },
      series: [{ type: "bar", data: [] }],
    })
    render(<Wrapper element={createElement({ spec })} />)

    expect(screen.getByTestId("stEChartsChart")).not.toHaveAttribute("role")
  })

  it("sets the accessible name from proto alt", () => {
    render(
      <Wrapper element={createElement({ alt: "Bar chart of categories" })} />
    )

    const [appliedOption] = mockChart.setOption.mock.calls[0]
    expect(appliedOption.aria).toEqual({
      enabled: true,
      label: { enabled: true, description: "Bar chart of categories" },
    })
    const chart = screen.getByTestId("stEChartsChart")
    expect(chart).toHaveAttribute("role", "img")
    expect(chart).toHaveAccessibleName("Bar chart of categories")
  })

  it("keeps an accessible name from alt on an empty series", () => {
    const spec = JSON.stringify({
      xAxis: { type: "category", data: [] },
      yAxis: { type: "value" },
      series: [{ type: "bar", data: [] }],
    })
    render(
      <Wrapper
        element={createElement({ spec, alt: "Empty bar chart placeholder" })}
      />
    )

    const chart = screen.getByTestId("stEChartsChart")
    expect(chart).toHaveAttribute("role", "img")
    expect(chart).toHaveAccessibleName("Empty bar chart placeholder")
  })

  it("clears a previous alt when it is omitted on an empty series", () => {
    // Keyed charts reuse zr.dom. ECharts 6.1 leaves a prior aria-label when
    // the next option has no description and no series data.
    const emptySpec = JSON.stringify({
      xAxis: { type: "category", data: [] },
      yAxis: { type: "value" },
      series: [{ type: "bar", data: [] }],
    })
    const { rerender } = render(
      <Wrapper
        element={createElement({
          spec: emptySpec,
          alt: "Temporary loading label",
          id: "stable_empty",
        })}
      />
    )
    const chart = screen.getByTestId("stEChartsChart")
    expect(chart).toHaveAccessibleName("Temporary loading label")

    rerender(
      <Wrapper
        element={createElement({
          spec: emptySpec,
          id: "stable_empty",
        })}
      />
    )

    expect(chart).not.toHaveAttribute("aria-label")
    expect(chart).not.toHaveAttribute("role")
  })

  it("forces aria.enabled when alt is set even if the option disables it", () => {
    const spec = JSON.stringify({
      ...JSON.parse(DEFAULT_SPEC),
      aria: { enabled: false },
    })
    render(
      <Wrapper
        element={createElement({ spec, alt: "Named despite aria disabled" })}
      />
    )

    const [appliedOption] = mockChart.setOption.mock.calls[0]
    expect(appliedOption.aria.enabled).toBe(true)
    expect(appliedOption.aria.label.enabled).toBe(true)
    expect(appliedOption.aria.label.description).toBe(
      "Named despite aria disabled"
    )
    expect(screen.getByTestId("stEChartsChart")).toHaveAccessibleName(
      "Named despite aria disabled"
    )
  })

  it("overrides an author aria.label.description with alt", () => {
    const spec = JSON.stringify({
      ...JSON.parse(DEFAULT_SPEC),
      aria: {
        enabled: true,
        label: { description: "Author description" },
      },
    })
    render(<Wrapper element={createElement({ spec, alt: "Streamlit alt" })} />)

    const [appliedOption] = mockChart.setOption.mock.calls[0]
    expect(appliedOption.aria.label.enabled).toBe(true)
    expect(appliedOption.aria.label.description).toBe("Streamlit alt")
    expect(screen.getByTestId("stEChartsChart")).toHaveAccessibleName(
      "Streamlit alt"
    )
  })

  it("disposes and re-initializes the instance when the renderer changes", () => {
    const { rerender } = render(<Wrapper element={createElement()} />)
    expect(mockInit).toHaveBeenCalledTimes(1)

    rerender(
      <Wrapper
        element={createElement({ renderer: EChartsChartProto.Renderer.SVG })}
      />
    )

    expect(mockChart.dispose).toHaveBeenCalledTimes(1)
    expect(mockInit).toHaveBeenCalledTimes(2)
    expect(mockInit.mock.calls[1][2]).toEqual({ renderer: "svg" })
  })

  it("re-themes in place instead of recreating the instance on a runtime theme switch", () => {
    // Return a distinct instance per init call, each tracking its own disposed
    // state, so we can assert the new instance (not the disposed old one) is the
    // one that receives the option.
    const charts: Array<ReturnType<typeof createChartInstance>> = []
    function createChartInstance(): typeof mockChart & { disposed: boolean } {
      const chart = {
        ...mockChart,
        disposed: false,
        setOption: vi.fn(),
        on: vi.fn(),
        off: vi.fn(),
      }
      chart.dispose = vi.fn(() => {
        chart.disposed = true
      })
      chart.isDisposed = vi.fn(() => chart.disposed)
      return chart
    }
    mockInit.mockImplementation(() => {
      const chart = createChartInstance()
      charts.push(chart)
      return chart
    })

    const element = createElement()
    const { rerender } = render(<Wrapper element={element} />)
    expect(charts).toHaveLength(1)
    expect(charts[0].setOption).toHaveBeenCalledTimes(1)

    // Simulate a settings-menu theme switch: the emotion theme object identity
    // changes (same colors), so a new theme object is built.
    themeHolder.override = { ...mockTheme.emotion }
    rerender(<Wrapper element={element} />)

    // The instance is re-themed in place rather than recreated, so there is no
    // dispose flash and no entry-animation replay.
    expect(charts[0].setTheme).toHaveBeenCalledTimes(1)
    expect(charts[0].dispose).not.toHaveBeenCalled()
    expect(charts).toHaveLength(1)
    // The option model survives `setTheme`, so it isn't re-applied.
    expect(charts[0].setOption).toHaveBeenCalledTimes(1)
    expect(screen.queryByTestId("stEChartsChartError")).not.toBeInTheDocument()
  })

  it("keeps an active brush when re-theming fires an empty brushSelected", () => {
    vi.useFakeTimers()
    try {
      const brush = {
        brushId: "brush-0",
        brushIndex: 0,
        areas: [{ brushType: "lineX", coordRange: [0, 2] }],
        selected: [],
      }
      widgetMgr.setElementState("chart-id", "brushSelection", [brush])
      const element = createElement({
        id: "chart-id",
        selectionActivated: true,
      })
      const { rerender } = render(<Wrapper element={element} />)
      // The restore's own hit-test listener is removed right away, so the one
      // still bound is the selection handler.
      const boundBrushSelected = mockChart.on.mock.calls.find(
        ([eventName, handler]) =>
          eventName === "brushSelected" &&
          !mockChart.off.mock.calls.some(
            ([offName, offHandler]) =>
              offName === eventName && offHandler === handler
          )
      )?.[1] as ((params: unknown) => void) | undefined
      expect(boundBrushSelected).toBeDefined()
      // Like ECharts, `setTheme` rebuilds the brush model and fires an empty
      // `brushSelected`.
      mockChart.setTheme.mockImplementationOnce(() => {
        boundBrushSelected?.({ batch: [{ ...brush, areas: [] }] })
      })
      const setStringValueSpy = vi.spyOn(widgetMgr, "setStringValue")
      mockChart.dispatchAction.mockClear()

      themeHolder.override = { ...mockTheme.emotion }
      rerender(<Wrapper element={element} />)
      vi.advanceTimersByTime(1_000)

      expect(mockChart.setTheme).toHaveBeenCalledTimes(1)
      // Neither the persisted brush nor the widget value is cleared, and the
      // brush is drawn again.
      expect(widgetMgr.getElementState("chart-id", "brushSelection")).toEqual([
        brush,
      ])
      expect(setStringValueSpy).not.toHaveBeenCalled()
      expect(mockChart.dispatchAction).toHaveBeenCalledWith({
        type: "brush",
        brushIndex: 0,
        areas: brush.areas,
      })
    } finally {
      vi.useRealTimers()
    }
  })

  describe("default visualMap color scale", () => {
    const { colors } = mockTheme.emotion
    const createVisualMapElement = (
      visualMap: Record<string, unknown>
    ): EChartsChartProto =>
      createElement({ spec: JSON.stringify({ visualMap, series: [] }) })

    it("re-themes in place when a spec change centers its visualMap on zero", () => {
      const { rerender } = render(
        <Wrapper element={createVisualMapElement({ min: 0, max: 1 })} />
      )
      expect(mockInit.mock.calls[0][1]).toMatchObject({
        gradientColor: [...colors.chartSequentialColors],
      })

      rerender(
        <Wrapper element={createVisualMapElement({ min: -1, max: 1 })} />
      )

      expect(mockChart.setTheme).toHaveBeenCalledTimes(1)
      expect(mockChart.setTheme.mock.calls[0][0]).toMatchObject({
        gradientColor: [...colors.chartDivergingColors],
      })
      expect(mockInit).toHaveBeenCalledTimes(1)
      expect(mockChart.dispose).not.toHaveBeenCalled()
      expect(mockChart.setOption).toHaveBeenCalledTimes(2)
      // The new theme is in place before the new spec is applied.
      expect(mockChart.setTheme.mock.invocationCallOrder[0]).toBeLessThan(
        mockChart.setOption.mock.invocationCallOrder[1]
      )

      rerender(
        <Wrapper element={createVisualMapElement({ min: -0.2, max: 1 })} />
      )

      expect(mockChart.setTheme).toHaveBeenCalledTimes(2)
      expect(mockChart.setTheme.mock.calls[1][0]).toMatchObject({
        gradientColor: [...colors.chartSequentialColors],
      })
    })

    it("does not re-theme when a spec change keeps its color scale", () => {
      const { rerender } = render(
        <Wrapper element={createVisualMapElement({ min: -1, max: 1 })} />
      )

      rerender(
        <Wrapper element={createVisualMapElement({ min: -2, max: 2 })} />
      )

      expect(mockChart.setOption).toHaveBeenCalledTimes(2)
      // Must NOT happen: every new spec rebuilds the theme.
      expect(mockChart.setTheme).not.toHaveBeenCalled()
    })

    it("keeps the diverging scale across a light/dark switch", () => {
      const customDiverging = [
        "#000001",
        "#000002",
        "#000003",
        "#000004",
        "#000005",
        "#000006",
        "#000007",
        "#000008",
        "#000009",
        "#00000a",
      ]
      const element = createVisualMapElement({ min: -1, max: 1 })
      const { rerender } = render(<Wrapper element={element} />)
      expect(mockInit.mock.calls[0][1]).toMatchObject({
        gradientColor: [...colors.chartDivergingColors],
      })

      themeHolder.override = {
        ...mockTheme.emotion,
        colors: { ...colors, chartDivergingColors: customDiverging },
      }
      rerender(<Wrapper element={element} />)

      expect(mockChart.setTheme).toHaveBeenCalledTimes(1)
      expect(mockChart.setTheme.mock.calls[0][0]).toMatchObject({
        gradientColor: customDiverging,
      })
      expect(mockChart.setOption).toHaveBeenCalledTimes(1)
    })
  })

  it("reverts to ECharts' built-in theme when theme becomes None", () => {
    const { rerender } = render(<Wrapper element={createElement()} />)
    expect(mockChart.setTheme).not.toHaveBeenCalled()

    rerender(<Wrapper element={createElement({ theme: "" })} />)

    expect(mockChart.setTheme).toHaveBeenCalledWith("default")
    expect(mockChart.dispose).not.toHaveBeenCalled()
  })

  it("retries a failed setTheme and clears the error overlay on recovery", () => {
    mockChart.setTheme.mockImplementationOnce(() => {
      throw new Error("theme failed")
    })

    const { rerender } = render(<Wrapper element={createElement()} />)
    expect(screen.queryByTestId("stEChartsChartError")).not.toBeInTheDocument()

    // Keep the option identity stable so a successful setOption cannot mask
    // the theme error. A settings-menu switch rebuilds the theme object.
    themeHolder.override = { ...mockTheme.emotion }
    rerender(<Wrapper element={createElement()} />)
    expect(screen.getByTestId("stEChartsChartError")).toBeVisible()
    expect(mockChart.setTheme).toHaveBeenCalledTimes(1)

    // A new theme object retries setTheme. appliedThemeRef must not have been
    // advanced on the failed attempt, or this retry would be skipped.
    themeHolder.override = { ...mockTheme.emotion }
    rerender(<Wrapper element={createElement()} />)
    expect(mockChart.setTheme).toHaveBeenCalledTimes(2)
    expect(screen.queryByTestId("stEChartsChartError")).not.toBeInTheDocument()
  })

  it("does not clear a theme error when a later resize succeeds", () => {
    mockChart.setTheme.mockImplementationOnce(() => {
      throw new Error("theme failed")
    })

    const { rerender } = render(<Wrapper element={createElement()} />)
    themeHolder.override = { ...mockTheme.emotion }
    rerender(<Wrapper element={createElement()} />)
    expect(screen.getByTestId("stEChartsChartError")).toHaveTextContent(
      "theme failed"
    )

    dimensionsHolder.width = 800
    rerender(<Wrapper element={createElement()} />)
    expect(screen.getByTestId("stEChartsChartError")).toHaveTextContent(
      "theme failed"
    )
  })

  it("skips no-op setOption calls on unrelated reruns", () => {
    const { rerender } = render(<Wrapper element={createElement()} />)
    expect(mockChart.setOption).toHaveBeenCalledTimes(1)

    // A new proto instance with an identical spec simulates an unrelated rerun.
    rerender(<Wrapper element={createElement()} />)

    expect(mockChart.setOption).toHaveBeenCalledTimes(1)
    expect(mockChart.dispose).not.toHaveBeenCalled()
  })

  it("plays marker entry animations only for an instance's first option", () => {
    const createMarkerElement = (
      data: number[],
      overrides: Partial<EChartsChartProto> = {}
    ): EChartsChartProto =>
      createElement({
        spec: JSON.stringify({
          xAxis: { type: "category", data: ["A", "B", "C"] },
          yAxis: { type: "value" },
          series: [
            {
              type: "line",
              data,
              markLine: { data: [{ name: "Launch", xAxis: "B" }] },
              markPoint: { data: [{ type: "max" }] },
            },
          ],
        }),
        ...overrides,
      })
    const appliedSeries = (
      callIndex: number
    ): Record<string, Record<string, unknown>> =>
      mockChart.setOption.mock.calls[callIndex][0].series[0]

    const { rerender } = render(
      <Wrapper element={createMarkerElement([1, 2, 3])} />
    )
    expect(appliedSeries(0).markLine).not.toHaveProperty("animationDuration")
    expect(appliedSeries(0).markPoint).not.toHaveProperty("animationDuration")

    // A rerun with new data replaces the option on the same instance.
    rerender(<Wrapper element={createMarkerElement([3, 2, 1])} />)
    expect(mockInit).toHaveBeenCalledTimes(1)
    expect(appliedSeries(1).markLine.animationDuration).toBe(0)
    expect(appliedSeries(1).markPoint.animationDuration).toBe(0)

    // A recreated instance plays them again.
    const svgElement = createMarkerElement([1, 2, 3], {
      renderer: EChartsChartProto.Renderer.SVG,
    })
    rerender(<Wrapper element={svgElement} />)
    expect(mockInit).toHaveBeenCalledTimes(2)
    expect(mockChart.setOption).toHaveBeenCalledTimes(3)
    expect(appliedSeries(2).markLine).not.toHaveProperty("animationDuration")
  })

  it("renders a styled error instead of throwing when setOption fails", () => {
    mockChart.setOption.mockImplementationOnce(() => {
      throw new Error("invalid option")
    })

    render(<Wrapper element={createElement()} />)

    const error = screen.getByTestId("stEChartsChartError")
    expect(error).toBeVisible()
    expect(error).toHaveTextContent("invalid option")
  })

  it("replaces the instance when a new option follows a failed one", () => {
    mockChart.setOption.mockImplementationOnce(() => {
      throw new Error('yAxis "0" not found')
    })
    const { rerender } = render(<Wrapper element={createElement()} />)
    expect(screen.getByTestId("stEChartsChartError")).toBeVisible()

    // An unrelated rerun with the same spec doesn't retry the failed option.
    rerender(<Wrapper element={createElement()} />)
    expect(mockInit).toHaveBeenCalledTimes(1)

    // ECharts returns a new instance from each `init`.
    const freshChart = {
      ...mockChart,
      setOption: vi.fn(),
      dispose: vi.fn(),
      isDisposed: vi.fn(() => false),
    }
    mockInit.mockImplementationOnce(() => freshChart)
    const fixedSpec = JSON.stringify({
      xAxis: { type: "category", data: ["A"] },
      yAxis: {},
      series: [{ type: "bar", data: [1] }],
    })
    rerender(<Wrapper element={createElement({ spec: fixedSpec })} />)

    expect(mockChart.dispose).toHaveBeenCalledTimes(1)
    expect(mockInit).toHaveBeenCalledTimes(2)
    expect(mockChart.setOption).toHaveBeenCalledTimes(1)
    expect(freshChart.setOption).toHaveBeenCalledTimes(1)
    expect(freshChart.setOption.mock.calls[0][0].yAxis).toEqual(
      expect.any(Object)
    )
    expect(screen.queryByTestId("stEChartsChartError")).not.toBeInTheDocument()
  })

  it("does not resize or re-theme an instance whose option failed", () => {
    mockChart.setOption.mockImplementationOnce(() => {
      throw new Error("invalid option")
    })
    const { rerender } = render(<Wrapper element={createElement()} />)

    dimensionsHolder.width = 800
    themeHolder.override = { ...mockTheme.emotion }
    rerender(<Wrapper element={createElement()} />)

    expect(mockChart.resize).not.toHaveBeenCalled()
    expect(mockChart.setTheme).not.toHaveBeenCalled()
    expect(screen.getByTestId("stEChartsChartError")).toHaveTextContent(
      "invalid option"
    )
  })

  it("renders a styled error instead of throwing when echarts.init fails", () => {
    mockInit.mockImplementationOnce(() => {
      throw new Error("init failed")
    })

    render(<Wrapper element={createElement()} />)

    const error = screen.getByTestId("stEChartsChartError")
    expect(error).toBeVisible()
    expect(error).toHaveTextContent("init failed")
    expect(mockChart.setOption).not.toHaveBeenCalled()
  })

  it("renders a styled error instead of throwing when a resize fails", () => {
    const { rerender } = render(<Wrapper element={createElement()} />)

    // `resize` re-runs the render pipeline, so an option that ECharts cannot
    // render throws here too. Escaping the effect would trip the error boundary
    // and replace the chart with an unrecoverable stack trace.
    mockChart.resize.mockImplementationOnce(() => {
      throw new Error("resize failed")
    })
    dimensionsHolder.width = 800
    rerender(<Wrapper element={createElement()} />)

    expect(mockChart.resize).toHaveBeenCalledTimes(1)
    const error = screen.getByTestId("stEChartsChartError")
    expect(error).toBeVisible()
    expect(error).toHaveTextContent("resize failed")
  })

  it("clears a resize error after a later successful resize", () => {
    mockChart.resize.mockImplementationOnce(() => {
      throw new Error("resize failed")
    })
    const { rerender } = render(<Wrapper element={createElement()} />)
    dimensionsHolder.width = 800
    rerender(<Wrapper element={createElement()} />)
    expect(screen.getByTestId("stEChartsChartError")).toBeVisible()

    dimensionsHolder.width = 900
    rerender(<Wrapper element={createElement()} />)
    expect(screen.queryByTestId("stEChartsChartError")).not.toBeInTheDocument()
  })

  it("renders a styled error for an unparseable spec", () => {
    render(<Wrapper element={createElement({ spec: "{not json" })} />)

    expect(screen.getByTestId("stEChartsChartError")).toBeVisible()
    // No chart should be created for an invalid spec.
    expect(mockInit).not.toHaveBeenCalled()
    expect(screen.queryByTestId("stEChartsChart")).not.toBeInTheDocument()
  })

  it.each(["[]", "null", "42"])(
    "renders a styled error for the non-object spec %s",
    spec => {
      render(<Wrapper element={createElement({ spec })} />)

      expect(screen.getByTestId("stEChartsChartError")).toHaveTextContent(
        "The ECharts option must be a JSON object."
      )
      expect(mockInit).not.toHaveBeenCalled()
    }
  )

  it("renders an empty chart instead of an error for an empty spec", () => {
    render(<Wrapper element={createElement({ spec: "" })} />)

    expect(mockChart.setOption).toHaveBeenCalledTimes(1)
    expect(mockChart.setOption.mock.calls[0][0]).not.toHaveProperty("series")
    expect(screen.queryByTestId("stEChartsChartError")).not.toBeInTheDocument()
  })

  it("clears the selection when its form is cleared, until it unmounts", () => {
    const clearBrush = { type: "brush", areas: [] }
    const widgetInfo = { id: "chart-id", formId: "form" }
    widgetMgr.setFormSubmitBehaviors("form", true)
    const { unmount } = render(
      <Wrapper
        element={createElement({ ...widgetInfo, selectionActivated: true })}
      />
    )
    widgetMgr.setStringValue("chart-id", "previous selection", {
      formId: "form",
      fragmentId: undefined,
      fromUser: true,
    })
    expect(mockChart.dispatchAction).not.toHaveBeenCalledWith(clearBrush)

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })
    expect(mockChart.dispatchAction).toHaveBeenCalledWith(clearBrush)
    expect(widgetMgr.getStringValue(widgetInfo)).toBe(
      JSON.stringify({ selection: { selected: [], areas: [] } })
    )

    unmount()
    widgetMgr.setStringValue("chart-id", "kept", {
      formId: "form",
      fragmentId: undefined,
      fromUser: true,
    })
    widgetMgr.submitForm("form", undefined)
    expect(widgetMgr.getStringValue(widgetInfo)).toBe("kept")
  })

  it.each([
    {
      op: "initialize",
      fail: (): void => {
        mockInit.mockImplementationOnce(() => {
          throw new Error("init failed")
        })
      },
      message: "init failed",
    },
    {
      op: "render its option",
      fail: (): void => {
        mockChart.setOption.mockImplementationOnce(() => {
          throw new Error("invalid option")
        })
      },
      message: "invalid option",
    },
  ])("logs the error when the chart fails to $op", ({ op, fail, message }) => {
    fail()

    render(<Wrapper element={createElement({ alt: "Revenue by day" })} />)

    expect(LOG.error).toHaveBeenCalledTimes(1)
    expect(LOG.error).toHaveBeenCalledWith(
      `ECharts chart "Revenue by day" failed to ${op}: ${message}`,
      expect.objectContaining({ message })
    )
  })

  it("logs the error when the theme fails to apply", () => {
    mockChart.setTheme.mockImplementationOnce(() => {
      throw new Error("theme failed")
    })
    const { rerender } = render(<Wrapper element={createElement()} />)
    themeHolder.override = { ...mockTheme.emotion }
    rerender(<Wrapper element={createElement()} />)

    expect(LOG.error).toHaveBeenCalledTimes(1)
    expect(LOG.error).toHaveBeenCalledWith(
      "ECharts chart failed to apply the theme: theme failed",
      expect.any(Error)
    )
  })

  it("logs an error that repeats on resize only once", () => {
    const failure = (): never => {
      throw new Error("layout failed")
    }
    mockChart.resize
      .mockImplementationOnce(failure)
      .mockImplementationOnce(failure)
    const { rerender } = render(<Wrapper element={createElement()} />)
    dimensionsHolder.width = 800
    rerender(<Wrapper element={createElement()} />)
    dimensionsHolder.width = 900
    rerender(<Wrapper element={createElement()} />)

    expect(mockChart.resize).toHaveBeenCalledTimes(2)
    expect(LOG.error).toHaveBeenCalledTimes(1)
  })

  it("logs a resize error again after a successful resize", () => {
    const { rerender } = render(<Wrapper element={createElement()} />)
    mockChart.resize
      .mockImplementationOnce(() => {
        throw new Error("resize failed")
      })
      .mockImplementationOnce(() => {})
      .mockImplementationOnce(() => {
        throw new Error("resize failed")
      })
    for (const width of [800, 900, 1000]) {
      dimensionsHolder.width = width
      rerender(<Wrapper element={createElement()} />)
    }

    expect(LOG.error).toHaveBeenCalledTimes(2)
  })

  it("logs an unparseable spec once", () => {
    const element = createElement({ spec: "{not json" })
    const { rerender } = render(<Wrapper element={element} />)
    rerender(<Wrapper element={createElement({ spec: "{not json" })} />)

    expect(LOG.error).toHaveBeenCalledTimes(1)
    expect(LOG.error).toHaveBeenCalledWith(
      expect.stringMatching(/^ECharts chart has an invalid spec: /)
    )
  })

  it("logs series types that ECharts doesn't know once", () => {
    const spec = JSON.stringify({
      series: [
        { type: "notAChart", data: [1] },
        { type: "bar", data: [1] },
      ],
      baseOption: { series: [{ type: "notAChart" }] },
    })
    const { rerender } = render(
      <Wrapper element={createElement({ spec, alt: "Sales" })} />
    )
    rerender(<Wrapper element={createElement({ spec, alt: "Sales" })} />)

    expect(LOG.error).toHaveBeenCalledTimes(1)
    expect(LOG.error).toHaveBeenCalledWith(
      `ECharts chart "Sales" has series with an unknown type, which ECharts doesn't draw: "notAChart"`
    )
  })

  it("does not log a chart that renders", () => {
    render(<Wrapper element={createElement()} />)

    expect(mockChart.setOption).toHaveBeenCalledTimes(1)
    expect(LOG.error).not.toHaveBeenCalled()
  })

  it("does not inject a tooltip formatter or renderMode (XSS-safe)", () => {
    const spec = JSON.stringify({
      xAxis: { type: "category", data: ["A"] },
      yAxis: { type: "value" },
      tooltip: { trigger: "axis" },
      series: [
        {
          type: "bar",
          data: [{ value: 1, name: "<img src=x onerror=alert(1)>" }],
        },
      ],
    })

    render(<Wrapper element={createElement({ spec })} />)

    const [appliedOption] = mockChart.setOption.mock.calls[0]
    expect(appliedOption.tooltip.formatter).toBeUndefined()
    expect(appliedOption.tooltip.renderMode).toBeUndefined()
    expect(appliedOption.tooltip).toEqual({ trigger: "axis" })
  })

  it("exports the chart as a PNG with a timestamped filename", async () => {
    const user = userEvent.setup()
    let downloadFilename: string | null = null
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function (this: HTMLAnchorElement) {
        downloadFilename = this.download
      })

    render(<Wrapper element={createElement()} />)

    await user.click(screen.getByRole("button", { name: "Download as PNG" }))

    expect(mockChart.getDataURL).toHaveBeenCalledWith({
      type: "png",
      pixelRatio: 2,
      backgroundColor: mockTheme.emotion.colors.bgColor,
    })
    // Matches the st.vega_lite_chart / st.altair_chart download naming:
    // a local `YYYY-MM-DDTHH-MM` timestamp followed by `_chart.png`.
    expect(downloadFilename).toMatch(
      /^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}_chart\.png$/
    )
    clickSpy.mockRestore()
  })

  it("logs a failed export and keeps the chart without downloading a file", async () => {
    const user = userEvent.setup()
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {})
    const exportError = new Error("tainted canvas")
    mockChart.getDataURL.mockImplementationOnce(() => {
      throw exportError
    })
    render(<Wrapper element={createElement()} />)

    await user.click(screen.getByRole("button", { name: "Download as PNG" }))

    expect(LOG.error).toHaveBeenCalledWith(
      "Failed to export ECharts chart as PNG",
      exportError
    )
    expect(clickSpy).not.toHaveBeenCalled()
    expect(screen.getByTestId("stEChartsChart")).toBeVisible()
    expect(screen.queryByTestId("stEChartsChartError")).not.toBeInTheDocument()
    clickSpy.mockRestore()
  })

  it("does not override the export background when theme is None", async () => {
    const user = userEvent.setup()
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})

    render(<Wrapper element={createElement({ theme: "" })} />)

    await user.click(screen.getByRole("button", { name: "Download as PNG" }))

    expect(mockChart.getDataURL).toHaveBeenCalledWith({
      type: "png",
      pixelRatio: 2,
    })
  })

  it.each([
    {
      name: "root",
      spec: {
        backgroundColor: "#fff",
        series: [{ type: "bar", data: [1] }],
      },
    },
    {
      name: "timeline baseOption",
      spec: {
        baseOption: {
          backgroundColor: "#111",
          series: [{ type: "bar", data: [1] }],
        },
        options: [{}],
      },
    },
    {
      name: "media option",
      spec: {
        series: [{ type: "bar", data: [1] }],
        media: [
          { query: { maxWidth: 500 }, option: { backgroundColor: "#222" } },
        ],
      },
    },
    {
      name: "nested baseOption media",
      spec: {
        baseOption: {
          series: [{ type: "bar", data: [1] }],
          media: [
            {
              query: { maxWidth: 500 },
              option: { backgroundColor: "#333" },
            },
          ],
        },
        options: [{}],
      },
    },
    {
      name: "nested timeline options media",
      spec: {
        baseOption: { series: [{ type: "bar", data: [1] }] },
        options: [
          {
            media: [
              {
                query: { maxWidth: 500 },
                option: { backgroundColor: "#444" },
              },
            ],
          },
        ],
      },
    },
  ])(
    "does not override the export background from a $name backgroundColor",
    async ({ spec }) => {
      const user = userEvent.setup()
      vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
        () => {}
      )

      render(
        <Wrapper element={createElement({ spec: JSON.stringify(spec) })} />
      )

      await user.click(screen.getByRole("button", { name: "Download as PNG" }))

      expect(mockChart.getDataURL).toHaveBeenCalledWith({
        type: "png",
        pixelRatio: 2,
      })
    }
  )

  it("exports an SVG renderer chart with an .svg filename", async () => {
    const user = userEvent.setup()
    mockChart.getDataURL.mockReturnValueOnce("data:image/svg+xml;base64,AAA")
    let downloadFilename: string | null = null
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function (this: HTMLAnchorElement) {
        downloadFilename = this.download
      })

    render(
      <Wrapper
        element={createElement({ renderer: EChartsChartProto.Renderer.SVG })}
      />
    )

    await user.click(screen.getByRole("button", { name: "Download as SVG" }))

    expect(mockChart.getDataURL).toHaveBeenCalledWith({ type: "svg" })
    expect(downloadFilename).toMatch(
      /^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}_chart\.svg$/
    )
    clickSpy.mockRestore()
  })

  describe("stretch height floor", () => {
    const DEFAULT_CHART_HEIGHT_FLOOR = "min-height: 21.875rem;"
    const stretchHeight = { useStretch: true }
    const definiteHeightContext: IFlexContext = {
      direction: Direction.VERTICAL,
      isInHorizontalLayout: false,
      isDirectlyInColumn: false,
      isInRoot: false,
      isInContentWidthContainer: false,
      hasDefiniteHeight: true,
    }

    const PRINT_FLOOR_PATTERN = /@media print\{[^{}]*\{min-height:21\.875rem/

    /** The chart root is the only top-level node while the table is closed. */
    const getChartRoot = (container: HTMLElement): Element | null => {
      const root = container.firstElementChild
      expect(root).toContainElement(screen.getByTestId("stEChartsChart"))
      return root
    }

    /** The CSS rules emotion injected for an element's class names. */
    const getInjectedCss = (element: Element | null): string => {
      const classNames = [...(element?.classList ?? [])]
      return [...document.querySelectorAll("style")]
        .map(style => style.textContent ?? "")
        .filter(css => classNames.some(name => css.includes(`.${name}`)))
        .join("\n")
    }

    it("keeps the default height as a floor without a definite-height parent", () => {
      const { container } = render(
        <Wrapper element={createElement()} heightConfig={stretchHeight} />
      )

      expect(getChartRoot(container)).toHaveStyle(DEFAULT_CHART_HEIGHT_FLOOR)
    })

    it.each([
      ["vertical", definiteHeightContext, false],
      [
        "horizontal",
        {
          ...definiteHeightContext,
          direction: Direction.HORIZONTAL,
          isInHorizontalLayout: true,
        },
        true,
      ],
    ])(
      "drops the on-screen floor inside a definite-height %s parent",
      (_, flexContext, hasPrintFloor) => {
        const { container } = render(
          <FlexContext.Provider value={flexContext}>
            <Wrapper element={createElement()} heightConfig={stretchHeight} />
          </FlexContext.Provider>
        )

        const root = getChartRoot(container)
        expect(root).not.toHaveStyle(DEFAULT_CHART_HEIGHT_FLOOR)
        expect(screen.getByTestId("stEChartsChart")).toBeVisible()
        // Print releases the height of a stacked horizontal container, so
        // only horizontal parents restore the floor in print.
        expect(PRINT_FLOOR_PATTERN.test(getInjectedCss(root))).toBe(
          hasPrintFloor
        )
      }
    )

    it("hides the chart while a definite-height parent leaves it no height", () => {
      const renderChart = (): ReactElement => (
        <FlexContext.Provider value={definiteHeightContext}>
          <Wrapper element={createElement()} heightConfig={stretchHeight} />
        </FlexContext.Provider>
      )
      const getDownloadButton = (): HTMLElement | null =>
        screen.queryByRole("button", { name: "Download as PNG" })
      const { rerender } = render(renderChart())
      const chart = screen.getByTestId("stEChartsChart")
      expect(chart).toBeVisible()
      expect(getDownloadButton()).toBeInTheDocument()
      const initCalls = mockInit.mock.calls.length
      const disposeCalls = mockChart.dispose.mock.calls.length

      dimensionsHolder.height = 0
      rerender(renderChart())
      expect(chart).not.toBeVisible()
      // Clipping keeps the last canvas out of a scrolling parent's area.
      expect(chart).toHaveStyle("overflow: hidden")
      // No hidden toolbar buttons stay in the tab order.
      expect(screen.queryAllByRole("button")).toHaveLength(0)

      // The same instance shows and resizes once the chart has room again.
      mockChart.resize.mockClear()
      dimensionsHolder.height = 200
      rerender(renderChart())
      expect(chart).toBeVisible()
      expect(chart).not.toHaveStyle("overflow: hidden")
      expect(getDownloadButton()).toBeInTheDocument()
      expect(mockChart.resize).toHaveBeenCalledTimes(1)
      expect(mockInit).toHaveBeenCalledTimes(initCalls)
      expect(mockChart.dispose).toHaveBeenCalledTimes(disposeCalls)
    })

    it("keeps the chart visible at 0px without a definite-height parent", () => {
      // The floor keeps the chart sized here, so 0px is only a transient
      // measurement during a reflow.
      const { rerender } = render(
        <Wrapper element={createElement()} heightConfig={stretchHeight} />
      )

      dimensionsHolder.height = 0
      rerender(
        <Wrapper element={createElement()} heightConfig={stretchHeight} />
      )

      expect(screen.getByTestId("stEChartsChart")).toBeVisible()
    })

    it("has no floor for a pixel height", () => {
      const { container } = render(
        <Wrapper
          element={createElement()}
          heightConfig={{ pixelHeight: 200 }}
        />
      )

      expect(getChartRoot(container)).not.toHaveStyle(
        DEFAULT_CHART_HEIGHT_FLOOR
      )
    })
  })

  describe("Arrow datasets", () => {
    // Load the grid's DataFrame module up front, so the first "Show data"
    // click doesn't spend the `findBy*` timeout on importing it.
    beforeAll(async () => {
      await import("~lib/components/widgets/DataFrame/ReadOnlyGrid")
    })

    const SALES_BYTES = tableToIPC(
      new Table({
        product: vectorFromArray(["Matcha", "Latte"], new Utf8()),
        sales: vectorFromArray([43.3, 83.1], new Float64()),
      }),
      "stream"
    )
    const SALES_ROWS = [
      ["Matcha", 43.3],
      ["Latte", 83.1],
    ]
    const NEW_SALES_BYTES = tableToIPC(
      new Table({
        sales: vectorFromArray([1.5, 2.5], new Float64()),
        product: vectorFromArray(["Mocha", "Chai"], new Utf8()),
      }),
      "stream"
    )

    /** A fresh dataset object, as every rerun delivers a new proto. */
    const namedDataset = (
      name: string,
      data: Uint8Array | null
    ): ArrowNamedDataSet.$Properties => ({
      name,
      hasName: true,
      data: { data },
    })

    const datasetSpec = (source: unknown): string =>
      JSON.stringify({
        dataset: { source, dimensions: ["product", "sales"] },
        xAxis: { type: "category" },
        yAxis: {},
        series: [{ type: "bar" }],
      })

    const createDatasetElement = (
      overrides: Partial<EChartsChartProto> = {}
    ): EChartsChartProto =>
      createElement({
        spec: datasetSpec({ name: "h1" }),
        datasets: [namedDataset("h1", SALES_BYTES)],
        ...overrides,
      })

    it("hands setOption the dataset rows instead of the placeholder", () => {
      render(<Wrapper element={createDatasetElement()} />)

      expect(mockChart.setOption).toHaveBeenCalledTimes(1)
      const [appliedOption] = mockChart.setOption.mock.calls[0]
      expect(appliedOption.dataset.source).toEqual(SALES_ROWS)
      expect(appliedOption.dataset.dimensions).toEqual(["product", "sales"])
      expect(
        screen.queryByTestId("stEChartsChartError")
      ).not.toBeInTheDocument()
    })

    it("turns on large mode for a dense Arrow bar chart unless it selects", () => {
      const count = 2001
      const bytes = tableToIPC(
        new Table({
          x: vectorFromArray(
            Array.from({ length: count }, (_, i) => i),
            new Float64()
          ),
          y: vectorFromArray(
            Array.from({ length: count }, (_, i) => i % 7),
            new Float64()
          ),
        }),
        "stream"
      )
      const spec = JSON.stringify({
        dataset: { source: { name: "points" } },
        xAxis: { type: "value" },
        yAxis: { type: "value" },
        series: [{ type: "bar", encode: { x: "x", y: "y" } }],
      })
      const datasets = [namedDataset("points", bytes)]

      const { unmount } = render(
        <Wrapper element={createElement({ spec, datasets })} />
      )
      const [displayOption] = mockChart.setOption.mock.calls[0]
      expect(displayOption.dataset.source).toHaveLength(count)
      expect(displayOption.series[0].large).toBe(true)
      unmount()

      mockChart.setOption.mockClear()
      render(
        <Wrapper
          element={createElement({
            spec,
            datasets: [namedDataset("points", bytes)],
            id: "chart-id",
            selectionActivated: true,
          })}
        />
      )
      const [selectionOption] = mockChart.setOption.mock.calls[0]
      expect(selectionOption.series[0]).not.toHaveProperty("large")
    })

    it("passes a user-authored name source through unchanged", () => {
      render(
        <Wrapper
          element={createDatasetElement({
            spec: datasetSpec({ name: "Matcha" }),
          })}
        />
      )

      const [appliedOption] = mockChart.setOption.mock.calls[0]
      expect(appliedOption.dataset.source).toEqual({ name: "Matcha" })
      expect(
        screen.queryByTestId("stEChartsChartError")
      ).not.toBeInTheDocument()
    })

    it("skips setOption on a rerun with the same spec and re-applies on a new hash", () => {
      const { rerender } = render(<Wrapper element={createDatasetElement()} />)
      expect(mockChart.setOption).toHaveBeenCalledTimes(1)

      // Same spec, new proto and dataset objects (an unrelated rerun).
      rerender(<Wrapper element={createDatasetElement()} />)
      expect(mockChart.setOption).toHaveBeenCalledTimes(1)

      // New data means a new content hash, so the spec string changes.
      rerender(
        <Wrapper
          element={createDatasetElement({
            spec: datasetSpec({ name: "h2" }),
            datasets: [namedDataset("h2", NEW_SALES_BYTES)],
          })}
        />
      )
      expect(mockChart.setOption).toHaveBeenCalledTimes(2)
      const [appliedOption] = mockChart.setOption.mock.calls[1]
      // Rows follow the spec's dimensions, not the dataframe's column order.
      expect(appliedOption.dataset.source).toEqual([
        ["Mocha", 1.5],
        ["Chai", 2.5],
      ])
      expect(mockChart.dispose).not.toHaveBeenCalled()
    })

    it.each([
      {
        name: "missing",
        data: null,
        message: "The data for an ECharts dataset.source is missing.",
      },
      {
        name: "corrupt",
        data: new Uint8Array([1, 2, 3]),
        message: "The data for an ECharts dataset.source could not be read",
      },
    ])(
      "shows an error and creates no chart when the dataset bytes are $name",
      ({ data, message }) => {
        render(
          <Wrapper
            element={createDatasetElement({
              datasets: [namedDataset("h1", data)],
            })}
          />
        )

        const error = screen.getByTestId("stEChartsChartError")
        expect(error).toBeVisible()
        expect(error).toHaveTextContent(`ECharts chart error: ${message}`)
        expect(mockInit).not.toHaveBeenCalled()
        expect(mockChart.setOption).not.toHaveBeenCalled()
        expect(
          screen.queryByRole("button", { name: "Show data" })
        ).not.toBeInTheDocument()
      }
    )

    it.each([
      { name: "without Arrow datasets", createChartElement: createElement },
      {
        name: "for several Arrow datasets",
        createChartElement: () =>
          createDatasetElement({
            spec: JSON.stringify({
              dataset: [
                { source: { name: "h1" } },
                { source: { name: "h2" } },
              ],
              xAxis: { type: "category" },
              yAxis: {},
              series: [
                { type: "bar", datasetIndex: 0 },
                { type: "bar", datasetIndex: 1 },
              ],
            }),
            datasets: [
              namedDataset("h1", SALES_BYTES),
              namedDataset("h2", NEW_SALES_BYTES),
            ],
          }),
      },
    ])("does not offer Show data $name", ({ createChartElement }) => {
      render(<Wrapper element={createChartElement()} />)

      expect(mockChart.setOption).toHaveBeenCalledTimes(1)
      expect(
        screen.queryByRole("button", { name: "Download as PNG" })
      ).toBeInTheDocument()
      expect(
        screen.queryByRole("button", { name: "Show data" })
      ).not.toBeInTheDocument()
    })

    it("hides PNG download when data export is disabled", () => {
      renderWithContexts(<Wrapper element={createElement()} />, {
        libConfigContext: { disableDataExport: true },
      })

      expect(screen.getByTestId("stEChartsChart")).toBeVisible()
      expect(
        screen.queryByRole("button", { name: "Download as PNG" })
      ).not.toBeInTheDocument()
    })

    it("offers Show data before Download for an Arrow dataset", () => {
      render(<Wrapper element={createDatasetElement()} />)

      const showDataButton = screen.getByRole("button", { name: "Show data" })
      const downloadButton = screen.getByRole("button", {
        name: "Download as PNG",
      })
      // DOCUMENT_POSITION_FOLLOWING means Download comes after Show data.
      expect(
        showDataButton.compareDocumentPosition(downloadButton) &
          Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy()
    })

    it("toggles to the data table and back without recreating the chart", async () => {
      const user = userEvent.setup()
      render(<Wrapper element={createDatasetElement()} />)
      const chart = screen.getByTestId("stEChartsChart")
      expect(mockInit).toHaveBeenCalledTimes(1)
      expect(mockChart.setOption).toHaveBeenCalledTimes(1)
      expect(screen.queryByTestId("stDataFrame")).not.toBeInTheDocument()
      expect(gridPropsHolder.last).toBeUndefined()

      await user.click(screen.getByRole("button", { name: "Show data" }))

      expect(await screen.findByTestId("stDataFrame")).toBeVisible()
      // The grid toolbar is only shown (opacity > 0) on hover, so assert
      // presence rather than visibility.
      expect(
        screen.queryByRole("button", { name: "Show chart" })
      ).toBeInTheDocument()
      // The chart is hidden, not unmounted.
      expect(screen.getByTestId("stEChartsChart")).toBe(chart)
      expect(chart).not.toBeVisible()

      await user.click(screen.getByRole("button", { name: "Show chart" }))

      expect(screen.getByTestId("stEChartsChart")).toBe(chart)
      expect(chart).toBeVisible()
      expect(screen.queryByTestId("stDataFrame")).not.toBeInTheDocument()
      expect(mockChart.dispose).not.toHaveBeenCalled()
      expect(mockInit).toHaveBeenCalledTimes(1)
      expect(mockChart.setOption).toHaveBeenCalledTimes(1)
    })

    it("adds the alt context to Show data and Show chart", async () => {
      const user = userEvent.setup()
      render(
        <Wrapper element={createDatasetElement({ alt: "Sales by product" })} />
      )

      await user.click(
        screen.getByRole("button", { name: "Show data: Sales by product" })
      )

      expect(await screen.findByTestId("stDataFrame")).toBeVisible()
      // The grid toolbar is only shown on hover, so assert presence.
      expect(
        screen.queryByRole("button", { name: "Show chart: Sales by product" })
      ).toBeInTheDocument()
      expect(
        screen.queryByRole("button", { name: "Show chart" })
      ).not.toBeInTheDocument()
    })

    it("shows the chart again when a rerun drops the datasets while the table is open", async () => {
      const user = userEvent.setup()
      const { rerender } = render(<Wrapper element={createDatasetElement()} />)
      await user.click(screen.getByRole("button", { name: "Show data" }))
      expect(await screen.findByTestId("stDataFrame")).toBeVisible()

      rerender(
        <Wrapper
          element={createElement({
            spec: datasetSpec(SALES_ROWS),
            datasets: [],
          })}
        />
      )

      expect(screen.getByTestId("stEChartsChart")).toBeVisible()
      expect(screen.queryByTestId("stDataFrame")).not.toBeInTheDocument()
      expect(
        screen.queryByRole("button", { name: "Show data" })
      ).not.toBeInTheDocument()
      // The hidden instance kept receiving option updates.
      expect(mockChart.setOption).toHaveBeenCalledTimes(2)
      expect(mockInit).toHaveBeenCalledTimes(1)
    })

    it("keeps the table closed when a later rerun brings the datasets back", async () => {
      const user = userEvent.setup()
      const { rerender } = render(<Wrapper element={createDatasetElement()} />)
      await user.click(screen.getByRole("button", { name: "Show data" }))
      expect(await screen.findByTestId("stDataFrame")).toBeVisible()

      rerender(
        <Wrapper
          element={createElement({
            spec: datasetSpec(SALES_ROWS),
            datasets: [],
          })}
        />
      )
      rerender(<Wrapper element={createDatasetElement()} />)

      expect(screen.getByTestId("stEChartsChart")).toBeVisible()
      expect(screen.queryByTestId("stDataFrame")).not.toBeInTheDocument()
      // The chart toolbar is only shown on hover, so assert presence.
      expect(
        screen.queryByRole("button", { name: "Show data" })
      ).toBeInTheDocument()
    })

    it("sizes the table to the inline chart height after leaving fullscreen", async () => {
      const user = userEvent.setup()
      dimensionsHolder.height = 300
      const { rerender } = render(<Wrapper element={createDatasetElement()} />)

      // In fullscreen the chart measures the screen, not its inline slot.
      dimensionsHolder.height = 800
      rerender(<Wrapper element={createDatasetElement()} isFullScreen />)
      await user.click(screen.getByRole("button", { name: "Show data" }))
      expect(await screen.findByTestId("stDataFrame")).toBeVisible()
      expect(gridPropsHolder.last?.height).toBe(400)

      // The hidden chart measures 0 once the table shows.
      dimensionsHolder.height = 0
      rerender(<Wrapper element={createDatasetElement()} />)

      expect(gridPropsHolder.last?.height).toBe(300)
    })

    it("resizes the open table when a rerun changes the pixel height", async () => {
      const user = userEvent.setup()
      dimensionsHolder.height = 500
      const { rerender } = render(
        <Wrapper
          element={createDatasetElement()}
          heightConfig={{ pixelHeight: 500 }}
        />
      )
      await user.click(screen.getByRole("button", { name: "Show data" }))
      expect(await screen.findByTestId("stDataFrame")).toBeVisible()
      expect(gridPropsHolder.last?.height).toBe(500)

      // The hidden chart measures 0, so only the layout config knows the new
      // slot height.
      dimensionsHolder.height = 0
      rerender(
        <Wrapper
          element={createDatasetElement()}
          heightConfig={{ pixelHeight: 300 }}
        />
      )

      expect(screen.getByTestId("stDataFrame")).toBeVisible()
      expect(gridPropsHolder.last?.height).toBe(300)
    })

    it("keeps the measured inline height for a stretch-height table", async () => {
      const user = userEvent.setup()
      dimensionsHolder.height = 450
      // Decode a wire message like the real element receives, so the unset
      // `pixelHeight` oneof member keeps its generated default.
      const heightConfig = streamlit.HeightConfig.decode(
        streamlit.HeightConfig.encode({ useStretch: true }).finish()
      )
      const { rerender } = render(
        <Wrapper
          element={createDatasetElement()}
          heightConfig={heightConfig}
        />
      )
      await user.click(screen.getByRole("button", { name: "Show data" }))
      expect(await screen.findByTestId("stDataFrame")).toBeVisible()

      // The hidden chart measures 0 once the table shows.
      dimensionsHolder.height = 0
      rerender(
        <Wrapper
          element={createDatasetElement()}
          heightConfig={heightConfig}
        />
      )

      expect(gridPropsHolder.last?.height).toBe(450)
    })

    it("offers Close fullscreen in the table only while fullscreen", async () => {
      const user = userEvent.setup()
      const collapse = vi.fn()
      const { rerender } = render(
        <Wrapper
          element={createDatasetElement()}
          isFullScreen
          collapse={collapse}
        />
      )

      await user.click(screen.getByRole("button", { name: "Show data" }))
      expect(await screen.findByTestId("stDataFrame")).toBeVisible()
      // The chart's own Close fullscreen button is hidden with the chart, so
      // only the table's button is in the accessibility tree.
      await user.click(
        screen.getByRole("button", { name: "Close fullscreen" })
      )

      expect(collapse).toHaveBeenCalledTimes(1)

      rerender(
        <Wrapper element={createDatasetElement()} collapse={collapse} />
      )

      expect(screen.getByTestId("stDataFrame")).toBeVisible()
      expect(
        screen.queryByRole("button", { name: "Close fullscreen" })
      ).not.toBeInTheDocument()
    })
  })

  describe("inside dataZoom wheel", () => {
    let now = 0
    let nowSpy: ReturnType<typeof vi.spyOn>

    const spec = (
      dataZoom: Record<string, unknown>[],
      extra: Record<string, unknown> = {}
    ): string =>
      JSON.stringify({
        xAxis: {},
        yAxis: {},
        dataZoom,
        series: [{ type: "line", data: [1] }],
        ...extra,
      })

    const renderChart = (
      dataZoom?: Record<string, unknown>[],
      extra: Record<string, unknown> = {}
    ): HTMLElement => {
      render(
        <Wrapper
          element={createElement(
            dataZoom === undefined ? {} : { spec: spec(dataZoom, extra) }
          )}
        />
      )
      return screen.getByTestId("stEChartsChart")
    }

    const dispatchWheel = (
      target: HTMLElement,
      init: WheelEventInit = {}
    ): ReturnType<typeof vi.spyOn> => {
      const event = new WheelEvent("wheel", {
        bubbles: true,
        cancelable: true,
        deltaY: 40,
        ...init,
      })
      const stop = vi.spyOn(event, "stopImmediatePropagation")
      target.dispatchEvent(event)
      expect(event.defaultPrevented).toBe(false)
      return stop
    }

    beforeEach(() => {
      now = 10_000
      nowSpy = vi.spyOn(performance, "now").mockImplementation(() => now)
    })

    afterEach(() => {
      nowSpy.mockRestore()
    })

    it("scrolls the page until the pointer has rested, then lets the chart zoom", () => {
      const chart = renderChart([{ type: "inside" }])
      chart.dispatchEvent(new Event("pointerenter"))

      const stopped = dispatchWheel(chart)
      expect(stopped).toHaveBeenCalled()

      now += 16
      const sameFlick = dispatchWheel(chart)
      expect(sameFlick).toHaveBeenCalled()

      now += 500
      const rested = dispatchWheel(chart)
      expect(rested).not.toHaveBeenCalled()
    })

    it("keeps scrolling when a page-scroll flick runs into the chart", () => {
      const chart = renderChart([{ type: "inside" }])

      // A wheel outside the chart, then the chart slides under the cursor.
      window.dispatchEvent(
        new WheelEvent("wheel", {
          bubbles: true,
          cancelable: true,
          deltaY: 40,
        })
      )
      now += 20
      chart.dispatchEvent(new Event("pointerenter"))

      const intoChart = dispatchWheel(chart)
      expect(intoChart).toHaveBeenCalled()

      now += 250
      const nextFlick = dispatchWheel(chart)
      expect(nextFlick).toHaveBeenCalled()

      now += 400
      const rested = dispatchWheel(chart)
      expect(rested).not.toHaveBeenCalled()
    })

    it("lets a configured modifier zoom before the pointer has rested", () => {
      const chart = renderChart([
        { type: "inside", zoomOnMouseWheel: "shift" },
      ])
      chart.dispatchEvent(new Event("pointerenter"))

      const unmodified = dispatchWheel(chart)
      expect(unmodified).toHaveBeenCalled()

      // A later flick, before the pointer has rested, with the modifier held.
      now += 250
      const withShift = dispatchWheel(chart, { shiftKey: true })
      expect(withShift).not.toHaveBeenCalled()
    })

    it("keeps the wheel away from ECharts when zoomOnMouseWheel is false", () => {
      const chart = renderChart([{ type: "inside", zoomOnMouseWheel: false }])
      chart.dispatchEvent(new Event("pointerenter"))
      now += 1_000

      const stopped = dispatchWheel(chart)
      expect(stopped).toHaveBeenCalled()
    })

    it("lets a rested wheel reach geo roam when inside zoom ignores it", () => {
      const chart = renderChart(
        [{ type: "inside", zoomOnMouseWheel: false }],
        {
          geo: { roam: true },
        }
      )
      chart.dispatchEvent(new Event("pointerenter"))

      const early = dispatchWheel(chart)
      expect(early).toHaveBeenCalled()

      now += 1_000
      const rested = dispatchWheel(chart)
      expect(rested).not.toHaveBeenCalled()
    })

    it("lets a pinch reach geo roam before the pointer has rested", () => {
      const chart = renderChart(
        [{ type: "inside", zoomOnMouseWheel: false }],
        {
          geo: { roam: true },
        }
      )
      chart.dispatchEvent(new Event("pointerenter"))

      const pinch = dispatchWheel(chart, { ctrlKey: true })
      expect(pinch).not.toHaveBeenCalled()
    })

    it("keeps stopping wheels when roam is drag-only", () => {
      const chart = renderChart(
        [{ type: "inside", zoomOnMouseWheel: false }],
        {
          geo: { roam: "move" },
        }
      )
      chart.dispatchEvent(new Event("pointerenter"))
      now += 1_000

      const stopped = dispatchWheel(chart)
      expect(stopped).toHaveBeenCalled()
    })

    it("does not intercept wheel when the chart has no inside dataZoom", () => {
      const chart = renderChart()
      const stopped = dispatchWheel(chart)
      expect(stopped).not.toHaveBeenCalled()
    })

    it("does not intercept wheel when inside zoom is locked to drag", () => {
      const chart = renderChart([{ type: "inside", zoomLock: true }])
      const stopped = dispatchWheel(chart)
      expect(stopped).not.toHaveBeenCalled()
    })

    const renderRoamChart = (series: Record<string, unknown>): HTMLElement => {
      render(
        <Wrapper
          element={createElement({
            spec: JSON.stringify({ series: [series] }),
          })}
        />
      )
      return screen.getByTestId("stEChartsChart")
    }

    it("guards a default treemap without a dataZoom", () => {
      const chart = renderRoamChart({
        type: "treemap",
        data: [{ name: "a", value: 1 }],
      })
      chart.dispatchEvent(new Event("pointerenter"))

      expect(dispatchWheel(chart)).toHaveBeenCalled()

      now += 1_000
      expect(dispatchWheel(chart)).not.toHaveBeenCalled()
    })

    it("lets a pinch roam a treemap before the pointer has rested", () => {
      const chart = renderRoamChart({
        type: "treemap",
        data: [{ name: "a", value: 1 }],
      })
      chart.dispatchEvent(new Event("pointerenter"))

      expect(dispatchWheel(chart, { ctrlKey: true })).not.toHaveBeenCalled()
    })

    it("guards a graph with wheel roam", () => {
      const chart = renderRoamChart({ type: "graph", roam: true, data: [] })
      chart.dispatchEvent(new Event("pointerenter"))

      expect(dispatchWheel(chart)).toHaveBeenCalled()
    })

    it("does not intercept wheel when a treemap turns roam off", () => {
      const chart = renderRoamChart({
        type: "treemap",
        roam: false,
        data: [{ name: "a", value: 1 }],
      })
      chart.dispatchEvent(new Event("pointerenter"))
      expect(dispatchWheel(chart)).not.toHaveBeenCalled()
    })

    it("does not intercept wheel when graph roam is drag-only", () => {
      const chart = renderRoamChart({ type: "graph", roam: "move", data: [] })
      chart.dispatchEvent(new Event("pointerenter"))
      expect(dispatchWheel(chart)).not.toHaveBeenCalled()
    })

    it("waits again after the pointer leaves and re-enters", () => {
      const chart = renderChart([{ type: "inside" }])
      chart.dispatchEvent(new Event("pointerenter"))
      now += 1_000
      expect(dispatchWheel(chart)).not.toHaveBeenCalled()

      chart.dispatchEvent(new Event("pointerleave"))
      chart.dispatchEvent(new Event("pointerenter"))
      expect(dispatchWheel(chart)).toHaveBeenCalled()

      now += 1_000
      expect(dispatchWheel(chart)).not.toHaveBeenCalled()
    })

    it("attaches the guard when an inside dataZoom is added", () => {
      const view = render(<Wrapper element={createElement()} />)
      const chart = screen.getByTestId("stEChartsChart")
      expect(dispatchWheel(chart)).not.toHaveBeenCalled()

      view.rerender(
        <Wrapper
          element={createElement({ spec: spec([{ type: "inside" }]) })}
        />
      )
      const next = screen.getByTestId("stEChartsChart")
      next.dispatchEvent(new Event("pointerenter"))
      expect(dispatchWheel(next)).toHaveBeenCalled()
    })

    it("drops the page-wheel clock only after the last guarded chart unmounts", () => {
      const add = vi.spyOn(window, "addEventListener")
      const remove = vi.spyOn(window, "removeEventListener")
      const inside = createElement({ spec: spec([{ type: "inside" }]) })
      const charts = (count: number): ReactElement => (
        <>
          {Array.from({ length: count }, (_, index) => (
            <Wrapper key={index} element={inside} />
          ))}
        </>
      )
      const view = render(charts(2))
      const captureWheels = (spy: typeof add): unknown[][] =>
        spy.mock.calls.filter(
          call =>
            call[0] === "wheel" &&
            (call[2] as { capture?: boolean } | undefined)?.capture === true
        )
      expect(captureWheels(add)).toHaveLength(1)

      view.rerender(charts(1))
      expect(captureWheels(remove)).toHaveLength(0)

      view.unmount()
      expect(captureWheels(remove)).toHaveLength(1)
      add.mockRestore()
      remove.mockRestore()
    })
  })
})
