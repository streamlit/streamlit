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

import { createElement as createReactElement } from "react"

import { act, renderHook } from "@testing-library/react"
import * as echarts from "echarts"
import { getLogger } from "loglevel"
import type { Mock, Mocked, MockInstance } from "vitest"

import { EChartsChart as EChartsChartProto } from "@streamlit/protobuf"

import {
  ScriptRunContext,
  type ScriptRunContextProps,
} from "~lib/components/core/ScriptRunContext"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

import {
  type EChartsSelectionInstance,
  useEChartsSelections,
} from "./useEChartsSelections"

const DEBOUNCE_TIME_MS = 150
const WRITE_OPTIONS = {
  formId: "",
  fragmentId: undefined,
  fromUser: true,
}

interface FakeChart extends EChartsSelectionInstance {
  zr: { on: Mock; off: Mock }
  trigger: (event: string, params: unknown) => void
}

interface TestSelectedEntry {
  seriesIndex: number
  dataType?: string
  dataIndex: number[]
}

interface TestBrushArea {
  brushType: string
  coordRange?: unknown
  range?: unknown
  [key: string]: unknown
}

interface TestBrushSelection {
  brushId: string
  brushIndex: number
  areas: TestBrushArea[]
  selected: TestSelectedEntry[]
}

function createFakeChart(): Mocked<FakeChart> {
  // Chart-level and zrender-level handlers share a registry so tests can
  // trigger either layer through the same helper.
  const handlers = new Map<string, Set<(params: unknown) => void>>()
  const on = (event: string, handler: (params: unknown) => void): void => {
    const eventHandlers = handlers.get(event) ?? new Set()
    eventHandlers.add(handler)
    handlers.set(event, eventHandlers)
  }
  const off = (event: string, handler?: (params: unknown) => void): void => {
    if (handler) {
      handlers.get(event)?.delete(handler)
    } else {
      handlers.delete(event)
    }
  }
  const chart = {
    on: vi.fn(on),
    off: vi.fn(off),
    zr: { on: vi.fn(on), off: vi.fn(off) },
    getZr: vi.fn(() => chart.zr),
    isDisposed: vi.fn(() => false),
    dispatchAction: vi.fn(),
    getOption: vi.fn(() => ({})),
    trigger: (event: string, params: unknown) => {
      for (const handler of handlers.get(event) ?? []) {
        handler(params)
      }
    },
  }
  return chart as unknown as Mocked<FakeChart>
}

function captureBrushAreas(
  chart: echarts.ECharts,
  areas: Array<Record<string, unknown>>
): Array<Record<string, unknown>> {
  let captured: Array<Record<string, unknown>> | undefined
  const onBrushSelected = (event: unknown): void => {
    const batch = (
      event as {
        batch?: Array<{ areas?: Array<Record<string, unknown>> }>
      }
    ).batch
    const eventAreas = batch?.[0]?.areas
    if (!eventAreas || eventAreas.length === 0) {
      return
    }
    captured = eventAreas.map(area => {
      const geometry = { ...area }
      // Drop fields ECharts adds when storing the area. brushEnd carries the
      // geometry from setOutputRanges, not this enriched copy.
      delete geometry.brushMode
      delete geometry.transformable
      delete geometry.brushStyle
      delete geometry.removeOnClick
      delete geometry.z
      return geometry
    })
  }
  chart.on("brushSelected", onBrushSelected)
  chart.dispatchAction({ type: "brush", areas })
  chart.off("brushSelected", onBrushSelected)
  if (!captured) {
    throw new Error("brushSelected did not report areas")
  }
  return captured
}

function readBrushModel(chart: echarts.ECharts): {
  id: string
  option: { throttleType?: string; throttleDelay?: number }
} {
  const model = (
    chart as unknown as {
      getModel: () => {
        eachComponent: (
          query: { mainType: string },
          callback: (component: {
            id: string
            option: { throttleType?: string; throttleDelay?: number }
          }) => void
        ) => void
      }
    }
  ).getModel()
  let component:
    | {
        id: string
        option: { throttleType?: string; throttleDelay?: number }
      }
    | undefined
  model.eachComponent({ mainType: "brush" }, item => {
    component = item
  })
  if (!component) {
    throw new Error("missing brush component")
  }
  return component
}

function createElement(id = "chart-id", formId = ""): EChartsChartProto {
  return new EChartsChartProto({
    id,
    formId,
    selectionActivated: Boolean(id),
  })
}

function emptySelectedPlaceholders(): TestSelectedEntry[] {
  return [
    { seriesIndex: 0, dataIndex: [] },
    { seriesIndex: 0, dataType: "node", dataIndex: [] },
    { seriesIndex: 0, dataType: "edge", dataIndex: [] },
    { seriesIndex: 1, dataIndex: [] },
  ]
}

function selectedWithMainHits(
  dataIndex: number[],
  seriesIndex = 0
): TestSelectedEntry[] {
  return [
    { seriesIndex, dataIndex },
    ...emptySelectedPlaceholders().filter(
      entry =>
        entry.seriesIndex !== seriesIndex || entry.dataType !== undefined
    ),
  ]
}

function createBrushSelection({
  brushId = "brush-0",
  brushIndex = 0,
  areas,
  selected = emptySelectedPlaceholders(),
}: {
  brushId?: string
  brushIndex?: number
  areas: TestBrushArea[]
  selected?: TestSelectedEntry[]
}): TestBrushSelection {
  return { brushId, brushIndex, areas, selected }
}

function triggerBrushGesture(
  chart: Mocked<FakeChart>,
  brush: TestBrushSelection,
  order:
    | readonly ["brushSelected", "brushEnd"]
    | readonly ["brushEnd", "brushSelected"] = ["brushSelected", "brushEnd"]
): void {
  const events = {
    brushSelected: { batch: [brush] },
    brushEnd: { brushId: brush.brushId, areas: brush.areas },
  }
  for (const eventName of order) {
    chart.trigger(eventName, events[eventName])
  }
}

describe("useEChartsSelections", () => {
  let widgetMgr: Mocked<WidgetStateManager>

  beforeEach(() => {
    vi.resetAllMocks()
    vi.useFakeTimers()
    widgetMgr = {
      getStringValue: vi.fn(),
      setStringValue: vi.fn(),
      getElementState: vi.fn(),
      setElementState: vi.fn(),
      deleteElementState: vi.fn(),
      addFormSubmitValidator: vi.fn(),
      removeFormSubmitValidator: vi.fn(),
    } as unknown as Mocked<WidgetStateManager>
  })

  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
  })

  const flush = (): void => {
    act(() => {
      vi.advanceTimersByTime(DEBOUNCE_TIME_MS + 50)
    })
  }

  /** Element-state writes, without the mark that the widget was initialized. */
  const getSelectionStateWrites = (): unknown[][] =>
    widgetMgr.setElementState.mock.calls.filter(
      ([, key]) => key !== "selectionInitialized"
    )

  const expectSelectionWrite = (
    selected: unknown[],
    areas: unknown[],
    callNumber = 1
  ): void => {
    expect(widgetMgr.setStringValue).toHaveBeenNthCalledWith(
      callNumber,
      "chart-id",
      JSON.stringify({ selection: { selected, areas } }),
      WRITE_OPTIONS
    )
  }

  it("binds no handlers for display-only or disabled charts", () => {
    const { result: displayResult } = renderHook(() =>
      useEChartsSelections(createElement(""), widgetMgr)
    )
    const displayChart = createFakeChart()
    let cleanup: () => void = () => {}

    act(() => {
      cleanup = displayResult.current.bindSelections(displayChart)
    })

    expect(displayResult.current.isSelectionActivated).toBe(false)
    expect(displayChart.on).not.toHaveBeenCalled()
    act(() => {
      cleanup()
    })
    expect(displayChart.off).not.toHaveBeenCalled()

    const { result: disabledResult } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr, undefined, true)
    )
    const disabledChart = createFakeChart()
    act(() => {
      disabledResult.current.bindSelections(disabledChart)
    })

    expect(disabledResult.current.isSelectionActivated).toBe(false)
    expect(disabledChart.on).not.toHaveBeenCalled()
  })

  it("does not treat a keyed display-only chart as a selection widget", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(
        new EChartsChartProto({
          id: "styled_chart",
          formId: "",
          selectionActivated: false,
        }),
        widgetMgr
      )
    )
    const chart = createFakeChart()
    act(() => {
      result.current.bindSelections(chart)
    })

    expect(result.current.isSelectionActivated).toBe(false)
    expect(chart.on).not.toHaveBeenCalled()
    expect(
      result.current.configureSelectionOption({ series: [{ type: "bar" }] })
    ).toEqual({
      series: [{ type: "bar", cursor: "default" }],
    })
  })

  it("does not restore leftover selection on a keyed display-only chart", () => {
    widgetMgr.getElementState.mockImplementation(
      (_id: string, key: string) => {
        if (key === "selectedPoints") {
          return [{ seriesIndex: 0, dataIndex: [0] }]
        }
        if (key === "brushSelection") {
          return [
            createBrushSelection({
              areas: [
                {
                  brushType: "rect",
                  coordRange: [
                    [0, 1],
                    [0, 1],
                  ],
                },
              ],
            }),
          ]
        }
        return undefined
      }
    )
    const { result } = renderHook(() =>
      useEChartsSelections(
        new EChartsChartProto({
          id: "styled_chart",
          formId: "",
          selectionActivated: false,
        }),
        widgetMgr
      )
    )
    const chart = createFakeChart()
    act(() => {
      result.current.restoreSelection(chart)
    })

    expect(result.current.isSelectionActivated).toBe(false)
    expect(widgetMgr.getElementState).not.toHaveBeenCalled()
    expect(chart.dispatchAction).not.toHaveBeenCalled()
  })

  it("restores persisted selection on a disabled selection widget", () => {
    widgetMgr.getElementState.mockImplementation(
      (_id: string, key: string) => {
        if (key === "selectedPoints") {
          return [{ seriesIndex: 0, dataIndex: [0] }]
        }
        if (key === "brushSelection") {
          return [
            createBrushSelection({
              areas: [{ brushType: "lineX", coordRange: [0, 2] }],
            }),
          ]
        }
        return undefined
      }
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr, undefined, true)
    )
    const chart = createFakeChart()

    act(() => {
      result.current.restoreSelection(chart)
    })

    expect(result.current.isSelectionActivated).toBe(false)
    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "select",
      seriesIndex: 0,
      dataIndex: [0],
    })
    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      brushIndex: 0,
      areas: [{ brushType: "lineX", coordRange: [0, 2] }],
    })
  })

  it("binds and cleans up all selection listeners", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    let cleanup: () => void = () => {}

    act(() => {
      cleanup = result.current.bindSelections(chart)
    })

    expect(result.current.isSelectionActivated).toBe(true)
    for (const event of ["selectchanged", "brushSelected", "brushEnd"]) {
      expect(chart.on).toHaveBeenCalledWith(event, expect.any(Function))
    }
    expect(chart.on).not.toHaveBeenCalledWith("dblclick", expect.any(Function))
    expect(chart.zr.on).toHaveBeenCalledWith("dblclick", expect.any(Function))

    act(() => {
      cleanup()
    })

    expect(chart.off).toHaveBeenCalledTimes(3)
    expect(chart.zr.off).toHaveBeenCalledWith("dblclick", expect.any(Function))
  })

  it("skips listener cleanup after the chart is disposed", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    let cleanup: () => void = () => {}
    act(() => {
      cleanup = result.current.bindSelections(chart)
    })

    chart.isDisposed.mockReturnValue(true)
    act(() => {
      cleanup()
    })

    expect(chart.off).not.toHaveBeenCalled()
    expect(chart.zr.off).not.toHaveBeenCalled()
  })

  it("keeps bindSelections stable across spec changes and still writes a pending selection", () => {
    const firstSpec = JSON.stringify({
      series: [{ type: "bar", data: [1] }],
    })
    const secondSpec = JSON.stringify({
      series: [{ type: "bar", data: [9] }],
    })
    const { result, rerender } = renderHook(
      ({ spec }) =>
        useEChartsSelections(
          new EChartsChartProto({
            id: "chart-id",
            formId: "",
            spec,
            selectionActivated: true,
          }),
          widgetMgr
        ),
      { initialProps: { spec: firstSpec } }
    )
    const chart = createFakeChart()
    const bindSelections = result.current.bindSelections
    const prune = result.current.prunePixelOnlyBrushAfterResize

    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [0] }],
      })
    })

    rerender({ spec: secondSpec })

    expect(result.current.bindSelections).toBe(bindSelections)
    expect(result.current.prunePixelOnlyBrushAfterResize).toBe(prune)
    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()

    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: null,
          series_name: null,
          data_type: "main",
          data_indices: [0],
        },
      ],
      []
    )
  })

  it("flushes a pending selection write on bindSelections cleanup", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    let cleanup: () => void = () => {}
    act(() => {
      cleanup = result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [0] }],
      })
    })

    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()

    act(() => {
      cleanup()
    })

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: null,
          series_name: null,
          data_type: "main",
          data_indices: [0],
        },
      ],
      []
    )
  })

  it("flushes a pending selection write on cleanup even if the chart is disposed", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    let cleanup: () => void = () => {}
    act(() => {
      cleanup = result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [0] }],
      })
    })

    chart.isDisposed.mockReturnValue(true)
    act(() => {
      cleanup()
    })

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: null,
          series_name: null,
          data_type: "main",
          data_indices: [0],
        },
      ],
      []
    )
    expect(chart.off).not.toHaveBeenCalled()
  })

  it("leaves a selection widget option untouched", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const option = { series: [{ type: "bar", data: [1, 2, 3] }] }

    const configured = result.current.configureSelectionOption(option)

    expect(configured).toBe(option)
    expect(configured.brush).toBeUndefined()
    expect(configured.toolbox).toBeUndefined()
    const series = configured.series as Array<Record<string, unknown>>
    expect(series[0].selectedMode).toBeUndefined()
    expect(series[0].select).toBeUndefined()
  })

  it("does not rewrite a disabled selection widget's option", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr, undefined, true)
    )
    const option = { series: [{ type: "bar", data: [1, 2, 3] }] }

    const configured = result.current.configureSelectionOption(option)

    expect(configured).toBe(option)
    const series = configured.series as Array<Record<string, unknown>>
    expect(series[0].cursor).toBeUndefined()
  })

  it("uses a default cursor only for display-only series without one", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(""), widgetMgr)
    )

    const configured = result.current.configureSelectionOption({
      series: [
        { type: "bar", data: [1] },
        { type: "line", data: [2], cursor: "crosshair" },
      ],
    })
    const series = configured.series as Array<Record<string, unknown>>
    expect(series[0].cursor).toBe("default")
    expect(series[1].cursor).toBe("crosshair")

    const single = result.current.configureSelectionOption({
      series: { type: "pie", data: [] },
    })
    expect((single.series as Record<string, unknown>).cursor).toBe("default")

    const noSeries = {}
    expect(result.current.configureSelectionOption(noSeries)).toBe(noSeries)
  })

  it("applies the default cursor inside timeline baseOption and options", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(""), widgetMgr)
    )

    const configured = result.current.configureSelectionOption({
      baseOption: { series: [{ type: "bar", data: [1] }] },
      options: [{ series: [{ type: "line", data: [2] }] }],
    })

    expect(
      (
        (configured.baseOption as Record<string, unknown>).series as Array<
          Record<string, unknown>
        >
      )[0].cursor
    ).toBe("default")
    expect(
      (
        (configured.options as Array<Record<string, unknown>>)[0]
          .series as Array<Record<string, unknown>>
      )[0].cursor
    ).toBe("default")
  })

  it("reports explicit series metadata and sanitizes invalid metadata", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.getOption.mockReturnValue({
      series: [
        { id: "sales-id", name: "Sales" },
        { id: 42, name: 7 },
        { id: "bad\0id", name: "bad\0name" },
        { id: "", name: null },
      ],
    })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [
          { seriesIndex: 0, dataIndex: [4] },
          { seriesIndex: 1, dataIndex: [3] },
          { seriesIndex: 2, dataIndex: [2] },
          { seriesIndex: 3, dataIndex: [1] },
        ],
      })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: "sales-id",
          series_name: "Sales",
          data_type: "main",
          data_indices: [4],
        },
        {
          series_index: 1,
          series_id: 42,
          series_name: 7,
          data_type: "main",
          data_indices: [3],
        },
        {
          series_index: 2,
          series_id: null,
          series_name: null,
          data_type: "main",
          data_indices: [2],
        },
        {
          series_index: 3,
          series_id: null,
          series_name: null,
          data_type: "main",
          data_indices: [1],
        },
      ],
      []
    )
  })

  it.each([
    [
      "timeline",
      {
        baseOption: { timeline: { data: ["2015"] } },
        options: [{ series: [{ type: "bar" }] }],
      },
    ],
    [
      "media",
      {
        media: [
          {
            query: { maxWidth: 600 },
            option: { series: [{ type: "bar" }] },
          },
        ],
      },
    ],
    ["empty series array", { series: [] }],
  ])(
    "resolves series metadata from getOption for a %s spec",
    (_name, spec) => {
      const { result } = renderHook(() =>
        useEChartsSelections(
          new EChartsChartProto({
            id: "chart-id",
            formId: "",
            spec: JSON.stringify(spec),
            selectionActivated: true,
          }),
          widgetMgr
        )
      )
      const chart = createFakeChart()
      chart.getOption.mockReturnValue({
        series: [{ id: "sales", name: "Sales" }],
      })
      act(() => {
        result.current.bindSelections(chart)
        chart.trigger("selectchanged", {
          selected: [{ seriesIndex: 0, dataIndex: [4] }],
        })
      })
      flush()

      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expectSelectionWrite(
        [
          {
            series_index: 0,
            series_id: "sales",
            series_name: "Sales",
            data_type: "main",
            data_indices: [4],
          },
        ],
        []
      )
    }
  )

  it("resolves series metadata from getOption when media overrides top-level series", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(
        new EChartsChartProto({
          id: "chart-id",
          formId: "",
          spec: JSON.stringify({
            series: [{ type: "bar", id: "desktop", name: "Desktop" }],
            media: [
              {
                query: { maxWidth: 600 },
                option: {
                  series: [{ type: "bar", id: "mobile", name: "Mobile" }],
                },
              },
            ],
          }),
          selectionActivated: true,
        }),
        widgetMgr
      )
    )
    const chart = createFakeChart()
    chart.getOption.mockReturnValue({
      series: [{ id: "mobile", name: "Mobile" }],
    })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [4] }],
      })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: "mobile",
          series_name: "Mobile",
          data_type: "main",
          data_indices: [4],
        },
      ],
      []
    )
  })

  it("groups selections deterministically and sorts and deduplicates indices", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.getOption.mockReturnValue({
      series: [
        { id: "graph", name: "Graph" },
        { id: "other", name: "Other" },
      ],
    })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [
          { seriesIndex: 0, dataType: "node", dataIndex: [3, 1, 3] },
          { seriesIndex: 1, dataType: "edge", dataIndex: [9, 2, 9] },
          { seriesIndex: 0, dataType: "edge", dataIndex: [4] },
          { seriesIndex: 0, dataIndex: [8, 2] },
          { seriesIndex: 0, dataType: "main", dataIndex: [5, 2] },
        ],
      })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: "graph",
          series_name: "Graph",
          data_type: "main",
          data_indices: [2, 5, 8],
        },
        {
          series_index: 0,
          series_id: "graph",
          series_name: "Graph",
          data_type: "node",
          data_indices: [1, 3],
        },
        {
          series_index: 0,
          series_id: "graph",
          series_name: "Graph",
          data_type: "edge",
          data_indices: [4],
        },
        {
          series_index: 1,
          series_id: "other",
          series_name: "Other",
          data_type: "edge",
          data_indices: [2, 9],
        },
      ],
      []
    )
  })

  it.each(["graph", "sankey"] as const)(
    "tracks %s node and edge actions as independent data types",
    seriesType => {
      const { result } = renderHook(() =>
        useEChartsSelections(createElement(), widgetMgr)
      )
      const chart = createFakeChart()
      chart.getOption.mockReturnValue({
        series: [
          {
            id: "network",
            name: "Network",
            type: seriesType,
            selectedMode: "multiple",
            data: [{ id: "a" }, { id: "b" }],
            links: [{ source: "a", target: "b" }],
          },
        ],
      })
      act(() => {
        result.current.bindSelections(chart)
        chart.trigger("selectchanged", {
          fromAction: "select",
          fromActionPayload: {
            seriesIndex: 0,
            dataType: "node",
            dataIndexInside: 0,
          },
          // ECharts repeats its shared internal selection map for both types.
          selected: [
            { seriesIndex: 0, dataType: "node", dataIndex: [0] },
            { seriesIndex: 0, dataType: "edge", dataIndex: [0] },
          ],
        })
      })
      flush()

      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expectSelectionWrite(
        [
          {
            series_index: 0,
            series_id: "network",
            series_name: "Network",
            data_type: "node",
            data_indices: [0],
          },
        ],
        []
      )

      ;(widgetMgr.setStringValue as Mock).mockClear()
      act(() => {
        chart.trigger("selectchanged", {
          fromAction: "select",
          fromActionPayload: {
            seriesIndex: 0,
            dataType: "edge",
            dataIndexInside: 1,
          },
          selected: [
            { seriesIndex: 0, dataType: "node", dataIndex: [0, 1] },
            { seriesIndex: 0, dataType: "edge", dataIndex: [0, 1] },
          ],
        })
      })
      flush()

      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expectSelectionWrite(
        [
          {
            series_index: 0,
            series_id: "network",
            series_name: "Network",
            data_type: "node",
            data_indices: [0],
          },
          {
            series_index: 0,
            series_id: "network",
            series_name: "Network",
            data_type: "edge",
            data_indices: [1],
          },
        ],
        []
      )

      ;(widgetMgr.setStringValue as Mock).mockClear()
      act(() => {
        chart.trigger("selectchanged", {
          fromAction: "unselect",
          fromActionPayload: {
            seriesIndex: 0,
            dataType: "node",
            dataIndexInside: 0,
          },
          selected: [
            { seriesIndex: 0, dataType: "node", dataIndex: [1] },
            { seriesIndex: 0, dataType: "edge", dataIndex: [1] },
          ],
        })
      })
      flush()

      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expectSelectionWrite(
        [
          {
            series_index: 0,
            series_id: "network",
            series_name: "Network",
            data_type: "edge",
            data_indices: [1],
          },
        ],
        []
      )
    }
  )

  it.each(["graph", "sankey"] as const)(
    "replaces the previous %s data type in single-selection mode",
    seriesType => {
      const { result } = renderHook(() =>
        useEChartsSelections(createElement(), widgetMgr)
      )
      const chart = createFakeChart()
      chart.getOption.mockReturnValue({
        series: [
          {
            type: seriesType,
            selectedMode: "single",
            data: [{ id: "a" }],
            links: [{ source: "a", target: "a" }],
          },
        ],
      })
      act(() => {
        result.current.bindSelections(chart)
        chart.trigger("selectchanged", {
          fromAction: "select",
          fromActionPayload: {
            seriesIndex: 0,
            dataType: "node",
            dataIndexInside: 0,
          },
          selected: [
            { seriesIndex: 0, dataType: "node", dataIndex: [0] },
            { seriesIndex: 0, dataType: "edge", dataIndex: [0] },
          ],
        })
      })
      flush()
      ;(widgetMgr.setStringValue as Mock).mockClear()

      act(() => {
        chart.trigger("selectchanged", {
          fromAction: "select",
          fromActionPayload: {
            seriesIndex: 0,
            dataType: "edge",
            dataIndexInside: 0,
          },
          selected: [
            { seriesIndex: 0, dataType: "node", dataIndex: [0] },
            { seriesIndex: 0, dataType: "edge", dataIndex: [0] },
          ],
        })
      })
      flush()

      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expectSelectionWrite(
        [
          {
            series_index: 0,
            series_id: null,
            series_name: null,
            data_type: "edge",
            data_indices: [0],
          },
        ],
        []
      )
    }
  )

  it("uses graph node and edge lengths for whole-series selection", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.getOption.mockReturnValue({
      series: [
        {
          type: "graph",
          selectedMode: "series",
          data: [{ id: "a" }, { id: "b" }, { id: "c" }],
          links: [
            { source: "a", target: "b" },
            { source: "b", target: "c" },
          ],
        },
      ],
    })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        fromAction: "select",
        fromActionPayload: {
          seriesIndex: 0,
          dataType: "node",
          dataIndexInside: 0,
        },
        selected: [
          { seriesIndex: 0, dataType: "node", dataIndex: [0, 1, 2] },
          { seriesIndex: 0, dataType: "edge", dataIndex: [0, 1, 2] },
        ],
      })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: null,
          series_name: null,
          data_type: "node",
          data_indices: [0, 1, 2],
        },
        {
          series_index: 0,
          series_id: null,
          series_name: null,
          data_type: "edge",
          data_indices: [0, 1],
        },
      ],
      []
    )
  })

  it("toggles a graph series selection off on a second click", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.getOption.mockReturnValue({
      series: [
        {
          type: "graph",
          selectedMode: "series",
          data: [{ id: "a" }, { id: "b" }],
          links: [{ source: "a", target: "b" }],
        },
      ],
    })
    const toggleEvent = {
      fromAction: "toggleSelect",
      fromActionPayload: {
        seriesIndex: 0,
        dataType: "node",
        dataIndexInside: 0,
      },
      selected: [
        { seriesIndex: 0, dataType: "node", dataIndex: [0, 1] },
        { seriesIndex: 0, dataType: "edge", dataIndex: [0] },
      ],
    }
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", toggleEvent)
    })
    flush()
    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: null,
          series_name: null,
          data_type: "node",
          data_indices: [0, 1],
        },
        {
          series_index: 0,
          series_id: null,
          series_name: null,
          data_type: "edge",
          data_indices: [0],
        },
      ],
      []
    )

    widgetMgr.getStringValue.mockReturnValue(
      JSON.stringify({
        selection: {
          selected: [
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "node",
              data_indices: [0, 1],
            },
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "edge",
              data_indices: [0],
            },
          ],
          areas: [],
        },
      })
    )
    ;(widgetMgr.setStringValue as Mock).mockClear()
    act(() => {
      chart.trigger("selectchanged", toggleEvent)
    })
    flush()
    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite([], [])
  })

  it("keeps graph node and edge groups when another series is selected", () => {
    const chart = echarts.init(null, null, {
      renderer: "svg",
      ssr: true,
      width: 600,
      height: 400,
    })
    try {
      chart.setOption({
        animation: false,
        xAxis: { type: "category", data: ["x", "y", "z"] },
        yAxis: { type: "value" },
        series: [
          {
            id: "network",
            type: "graph",
            layout: "none",
            selectedMode: "multiple",
            data: [
              { name: "a", x: 0, y: 0 },
              { name: "b", x: 10, y: 10 },
            ],
            links: [{ source: "a", target: "b" }],
          },
          {
            id: "sales",
            type: "bar",
            selectedMode: "multiple",
            data: [1, 2, 3],
          },
        ],
      })
      const { result } = renderHook(() =>
        useEChartsSelections(createElement(), widgetMgr)
      )
      const networkGroups = [
        {
          series_index: 0,
          series_id: "network",
          series_name: null,
          data_type: "node",
          data_indices: [1],
        },
        {
          series_index: 0,
          series_id: "network",
          series_name: null,
          data_type: "edge",
          data_indices: [0],
        },
      ]

      act(() => {
        result.current.bindSelections(chart)
        chart.dispatchAction({
          type: "select",
          seriesIndex: 0,
          dataType: "node",
          dataIndex: 1,
        })
        chart.dispatchAction({
          type: "select",
          seriesIndex: 0,
          dataType: "edge",
          dataIndex: 0,
        })
      })
      flush()
      expectSelectionWrite(networkGroups, [])

      act(() => {
        chart.dispatchAction({ type: "select", seriesIndex: 1, dataIndex: 2 })
      })
      flush()

      // ECharts' snapshot for the bar click repeats the graph's shared
      // selection map (node 1 and edge 0) under both data types.
      expectSelectionWrite(
        [
          ...networkGroups,
          {
            series_index: 1,
            series_id: "sales",
            series_name: null,
            data_type: "main",
            data_indices: [2],
          },
        ],
        [],
        2
      )
      expect(widgetMgr.setElementState).toHaveBeenLastCalledWith(
        "chart-id",
        "selectedPoints",
        [
          { seriesIndex: 0, dataType: "node", dataIndex: [1] },
          { seriesIndex: 0, dataType: "edge", dataIndex: [0] },
          { seriesIndex: 1, dataIndex: [2] },
        ]
      )
    } finally {
      chart.dispose()
    }
  })

  it("persists native points without clearing the brush cache", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const selected = [{ seriesIndex: 0, dataIndex: [2] }]
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", { selected })
    })
    flush()

    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      "chart-id",
      "selectedPoints",
      selected
    )
    expect(widgetMgr.setElementState).not.toHaveBeenCalledWith(
      "chart-id",
      "brushSelection",
      []
    )
    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
  })

  it("persists raw treemap indices but reports data positions", () => {
    const element = createElement()
    element.spec = JSON.stringify({ series: [{ type: "treemap" }] })
    const { result } = renderHook(() =>
      useEChartsSelections(element, widgetMgr)
    )
    const chart = createFakeChart()
    const selected = [{ seriesIndex: 0, dataIndex: [2] }]
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", { selected })
    })
    flush()

    // Restoring dispatches the persisted indices back to ECharts.
    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      "chart-id",
      "selectedPoints",
      selected
    )
    expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
      "chart-id",
      expect.stringContaining('"data_indices":[1]'),
      expect.anything()
    )
  })

  it("emits the deduplicated union of native and brush selections", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.getOption.mockReturnValue({
      series: [
        { id: "sales", name: "Sales" },
        { id: "costs", name: "Costs" },
      ],
    })
    const area = {
      brushType: "rect",
      coordRange: [
        [0, 2],
        [10, 20],
      ],
      xAxisIndex: 0,
    }
    const brush = createBrushSelection({
      areas: [area],
      selected: selectedWithMainHits([3, 2]),
    })

    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [3, 1] }],
      })
      triggerBrushGesture(chart, brush)
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: "sales",
          series_name: "Sales",
          data_type: "main",
          data_indices: [1, 2, 3],
        },
      ],
      [
        {
          brush_index: 0,
          brush_type: "rect",
          coord_range: area.coordRange,
        },
      ]
    )
  })

  it("orders areas by brush index while preserving component area order", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const polygon = {
      brushType: "polygon",
      coordRange: [
        [0, 0],
        [1, 1],
        [2, 0],
      ],
    }
    const line = { brushType: "lineX", coordRange: [2, 4] }
    const zeroHitArea = {
      brushType: "rect",
      coordRange: [
        [5, 6],
        [7, 8],
      ],
    }
    const pixelOnlyArea = {
      brushType: "rect",
      range: [
        [10, 20],
        [30, 40],
      ],
    }
    const brush2 = createBrushSelection({
      brushId: "brush-2",
      brushIndex: 2,
      areas: [pixelOnlyArea],
    })
    const brush0 = createBrushSelection({
      brushId: "brush-0",
      brushIndex: 0,
      areas: [polygon, line],
    })
    const brush1 = createBrushSelection({
      brushId: "brush-1",
      brushIndex: 1,
      areas: [zeroHitArea],
    })

    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushSelected", {
        batch: [brush2, brush0, brush1],
      })
      chart.trigger("brushEnd", {
        brushId: brush1.brushId,
        areas: brush1.areas,
      })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [],
      [
        {
          brush_index: 0,
          brush_type: "polygon",
          coord_range: polygon.coordRange,
        },
        {
          brush_index: 0,
          brush_type: "lineX",
          coord_range: line.coordRange,
        },
        {
          brush_index: 1,
          brush_type: "rect",
          coord_range: zeroHitArea.coordRange,
        },
        // The pixel-only area of brush 2 is deliberately absent: without a
        // coordRange there is nothing an app could map back to its data.
      ]
    )
  })

  it("keeps a pixel-only brush area out of the public payload but still restores it", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const pixelOnly = createBrushSelection({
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
    })

    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushSelected", { batch: [pixelOnly] })
      chart.trigger("brushEnd", {
        brushId: pixelOnly.brushId,
        areas: pixelOnly.areas,
      })
    })
    flush()

    // The public payload stays empty, so there is no rerun for a region the
    // app could not interpret anyway.
    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
    // The geometry is still persisted privately, so the on-screen overlay
    // survives a rerun even though the app never sees the area.
    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      "chart-id",
      "brushSelection",
      [pixelOnly]
    )

    widgetMgr.getElementState.mockImplementation((_id: string, key: string) =>
      key === "brushSelection" ? [pixelOnly] : undefined
    )
    chart.dispatchAction.mockClear()
    act(() => {
      result.current.restoreSelection(chart)
    })
    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      brushIndex: 0,
      areas: pixelOnly.areas,
    })
  })

  it("does not emit an in-progress brush when a point selection writes", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const committedArea = {
      brushType: "lineX" as const,
      coordRange: [0, 2],
    }
    const inProgressArea = {
      brushType: "lineX" as const,
      coordRange: [4, 8],
    }
    const committedBrush = createBrushSelection({
      brushId: "brush-0",
      areas: [committedArea],
    })
    const inProgressBrush = createBrushSelection({
      brushId: "brush-0",
      areas: [inProgressArea],
    })

    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushSelected", { batch: [committedBrush] })
      chart.trigger("brushEnd", {
        brushId: committedBrush.brushId,
        areas: committedBrush.areas,
      })
    })
    flush()
    ;(widgetMgr.setStringValue as Mock).mockClear()

    act(() => {
      chart.trigger("brushSelected", { batch: [inProgressBrush] })
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [1] }],
      })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: null,
          series_name: null,
          data_type: "main",
          data_indices: [1],
        },
      ],
      [
        {
          brush_index: 0,
          brush_type: "lineX",
          coord_range: committedArea.coordRange,
        },
      ]
    )
  })

  it("drops pixel-only brush areas from private state after resize", () => {
    const pixelOnly = createBrushSelection({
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
    })
    const withCoord = createBrushSelection({
      brushId: "brush-1",
      brushIndex: 1,
      areas: [{ brushType: "lineX", coordRange: [1, 3] }],
    })
    widgetMgr.getElementState.mockImplementation((_id: string, key: string) =>
      key === "brushSelection" ? [pixelOnly, withCoord] : undefined
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()

    act(() => {
      result.current.prunePixelOnlyBrushAfterResize(chart)
    })

    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      "chart-id",
      "brushSelection",
      [{ ...pixelOnly, areas: [], selected: [] }, withCoord]
    )
    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      brushIndex: 0,
      areas: [],
    })
    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      brushIndex: 1,
      areas: withCoord.areas,
    })
  })

  it("still prunes pixel-only brush areas while the widget is disabled", () => {
    const pixelOnly = createBrushSelection({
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
    })
    const withCoord = createBrushSelection({
      brushId: "brush-1",
      brushIndex: 1,
      areas: [{ brushType: "lineX", coordRange: [1, 3] }],
    })
    widgetMgr.getElementState.mockImplementation((_id: string, key: string) =>
      key === "brushSelection" ? [pixelOnly, withCoord] : undefined
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr, undefined, true)
    )
    const chart = createFakeChart()

    act(() => {
      result.current.prunePixelOnlyBrushAfterResize(chart)
    })

    expect(result.current.isSelectionActivated).toBe(false)
    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      "chart-id",
      "brushSelection",
      [{ ...pixelOnly, areas: [], selected: [] }, withCoord]
    )
    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      brushIndex: 0,
      areas: [],
    })
  })

  it("prunes mixed brushes after bind without a user-gesture rerun", () => {
    const pixelOnly = createBrushSelection({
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
      selected: selectedWithMainHits([9]),
    })
    const withCoord = createBrushSelection({
      brushId: "brush-1",
      brushIndex: 1,
      areas: [{ brushType: "lineX", coordRange: [1, 3] }],
      selected: selectedWithMainHits([1]),
    })
    widgetMgr.getElementState.mockImplementation(
      (_id: string, key: string) => {
        if (key === "brushSelection") {
          return [pixelOnly, withCoord]
        }
        if (key === "selectedPoints") {
          return []
        }
        return undefined
      }
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()

    act(() => {
      result.current.bindSelections(chart)
      result.current.prunePixelOnlyBrushAfterResize(chart)
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
      "chart-id",
      JSON.stringify({
        selection: {
          selected: [
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "main",
              data_indices: [1],
            },
          ],
          areas: [
            {
              brush_index: 1,
              brush_type: "lineX",
              coord_range: [1, 3],
            },
          ],
        },
      }),
      { formId: "", fragmentId: undefined, fromUser: false }
    )
  })

  it("reruns the first user brush after a prune and rebind", () => {
    const pixelOnly = createBrushSelection({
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
    })
    widgetMgr.getElementState.mockImplementation((_id: string, key: string) =>
      key === "brushSelection" ? [pixelOnly] : undefined
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    let cleanup: () => void = () => {}

    act(() => {
      cleanup = result.current.bindSelections(chart)
      result.current.prunePixelOnlyBrushAfterResize(chart)
    })
    ;(widgetMgr.setStringValue as Mock).mockClear()
    widgetMgr.getElementState.mockReturnValue(undefined)

    const area = { brushType: "lineX", coordRange: [0, 2] }
    const brush = createBrushSelection({ areas: [area] })
    act(() => {
      cleanup()
      result.current.bindSelections(chart)
      triggerBrushGesture(chart, brush)
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
      "chart-id",
      JSON.stringify({
        selection: {
          selected: [],
          areas: [
            {
              brush_index: 0,
              brush_type: "lineX",
              coord_range: area.coordRange,
            },
          ],
        },
      }),
      { formId: "", fragmentId: undefined, fromUser: true }
    )
  })

  it("rebuilds same-component selected hits after pruning a pixel-only area", () => {
    const mixed = createBrushSelection({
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
        { brushType: "lineX", coordRange: [1, 3] },
      ],
      selected: selectedWithMainHits([9, 1]),
    })
    const remaining = createBrushSelection({
      brushId: "brush-0",
      brushIndex: 0,
      areas: [{ brushType: "lineX", coordRange: [1, 3] }],
      selected: selectedWithMainHits([1]),
    })
    widgetMgr.getElementState.mockImplementation(
      (_id: string, key: string) => {
        if (key === "brushSelection") {
          return [mixed]
        }
        if (key === "selectedPoints") {
          return []
        }
        return undefined
      }
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.dispatchAction.mockImplementation(
      (action: Record<string, unknown>) => {
        if (action.type === "brush") {
          chart.trigger("brushSelected", { batch: [remaining] })
        }
      }
    )

    act(() => {
      result.current.bindSelections(chart)
      result.current.prunePixelOnlyBrushAfterResize(chart)
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
      "chart-id",
      JSON.stringify({
        selection: {
          selected: [
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "main",
              data_indices: [1],
            },
          ],
          areas: [
            {
              brush_index: 0,
              brush_type: "lineX",
              coord_range: [1, 3],
            },
          ],
        },
      }),
      { formId: "", fragmentId: undefined, fromUser: false }
    )
  })

  it.each([
    ["enabled", false],
    // No handlers are bound, but prune still has to see the fresh hit-test.
    ["disabled", true],
  ])(
    "hit-tests pruned brush areas on the resize turn despite the user's throttle (%s)",
    (_name, disabled) => {
      const chart = echarts.init(null, null, {
        renderer: "svg",
        ssr: true,
        width: 600,
        height: 400,
      })
      try {
        chart.setOption({
          animation: false,
          xAxis: { type: "value", min: 0, max: 10 },
          yAxis: { type: "value", min: 0, max: 10 },
          brush: { xAxisIndex: "all", yAxisIndex: "all" },
          series: {
            type: "scatter",
            data: [
              [1, 1],
              [2, 2],
              [8, 8],
            ],
          },
        })
        const coordArea = {
          brushType: "rect",
          coordRange: [
            [0, 3],
            [0, 3],
          ],
          xAxisIndex: 0,
          yAxisIndex: 0,
        }
        // A global pixel-space rect around [8, 8] that no longer maps to the
        // chart once it resizes.
        const [left, top] = chart.convertToPixel({ gridIndex: 0 }, [7, 9])
        const [right, bottom] = chart.convertToPixel({ gridIndex: 0 }, [9, 7])
        const pixelOnlyArea = {
          brushType: "rect",
          range: [
            [left, right],
            [top, bottom],
          ],
        }
        const mixed = createBrushSelection({
          areas: [coordArea, pixelOnlyArea],
          selected: [{ seriesIndex: 0, dataIndex: [0, 1, 2] }],
        })
        widgetMgr.getElementState.mockImplementation(
          (_id: string, key: string) =>
            key === "brushSelection" ? [mixed] : undefined
        )
        const brushModel = readBrushModel(chart)
        brushModel.option.throttleType = "debounce"
        brushModel.option.throttleDelay = 10_000

        const { result } = renderHook(() =>
          useEChartsSelections(createElement(), widgetMgr, undefined, disabled)
        )

        act(() => {
          result.current.bindSelections(chart)
          result.current.prunePixelOnlyBrushAfterResize(chart)
        })

        // One write on the resize turn, already carrying the hit-test of the
        // remaining coord area, without a user rerun.
        expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
        const [, json, options] = (widgetMgr.setStringValue as Mock).mock
          .calls[0] as [string, string, unknown]
        const { selection } = JSON.parse(json) as {
          selection: {
            selected: Array<{ data_indices: number[] }>
            areas: Array<{ brush_type: string }>
          }
        }
        expect(selection.selected.map(group => group.data_indices)).toEqual([
          [0, 1],
        ])
        expect(selection.areas).toEqual([
          expect.objectContaining({ brush_index: 0, brush_type: "rect" }),
        ])
        expect(options).toEqual({
          formId: "",
          fragmentId: undefined,
          fromUser: false,
        })
        expect(brushModel.option).toMatchObject({
          throttleType: "debounce",
          throttleDelay: 10_000,
        })

        // The user's throttle had nothing left to deliver.
        act(() => {
          vi.advanceTimersByTime(10_000 + DEBOUNCE_TIME_MS)
        })
        expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      } finally {
        chart.dispose()
      }
    }
  )

  // The last column counts the empty snapshots ECharts delivers: `setTheme`
  // fires one at once with the default throttle, and the restore cancels the
  // one a debounced brush schedules.
  it.each([
    ["ECharts' default brush throttle", {}, 1],
    ["a debounced brush", { throttleType: "debounce", throttleDelay: 300 }, 0],
  ])(
    "keeps an active brush through setTheme with %s",
    (_label, throttle, expectedEmptySnapshots) => {
      const chart = echarts.init(null, null, {
        renderer: "svg",
        ssr: true,
        width: 600,
        height: 400,
      })
      try {
        chart.setOption({
          animation: false,
          xAxis: { type: "value", min: 0, max: 10 },
          yAxis: { type: "value", min: 0, max: 10 },
          brush: { xAxisIndex: "all", yAxisIndex: "all", ...throttle },
          series: {
            type: "scatter",
            data: [
              [1, 1],
              [2, 2],
              [8, 8],
            ],
          },
        })
        const brush = createBrushSelection({
          areas: [
            {
              brushType: "rect",
              coordRange: [
                [0, 3],
                [0, 3],
              ],
              xAxisIndex: 0,
              yAxisIndex: 0,
            },
          ],
          selected: [{ seriesIndex: 0, dataIndex: [0, 1] }],
        })
        widgetMgr.getElementState.mockImplementation(
          (_id: string, key: string) =>
            key === "brushSelection" ? [brush] : undefined
        )
        // Seed a non-empty committed value so clearing the brush would call
        // setStringValue.
        widgetMgr.getStringValue.mockReturnValue("committed brush selection")
        const emptyBrushSnapshots: unknown[] = []
        chart.on("brushSelected", (raw: unknown) => {
          const { batch } = raw as { batch?: Array<{ areas?: unknown[] }> }
          if (batch?.every(item => (item.areas ?? []).length === 0) === true) {
            emptyBrushSnapshots.push(raw)
          }
        })
        const { result } = renderHook(() =>
          useEChartsSelections(createElement(), widgetMgr)
        )
        act(() => {
          result.current.bindSelections(chart)
          result.current.restoreSelection(chart)
        })
        flush()
        widgetMgr.setElementState.mockClear()

        act(() => {
          result.current.runWithoutSelectionEvents(() => {
            chart.setTheme({ color: ["#ff0000"] })
          })
          result.current.restoreSelection(chart)
        })
        act(() => {
          vi.advanceTimersByTime(1_000)
        })

        expect(emptyBrushSnapshots).toHaveLength(expectedEmptySnapshots)
        // Neither the widget value nor the persisted brush is cleared, and the
        // brush is drawn again.
        expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
        expect(widgetMgr.setElementState).not.toHaveBeenCalled()
        const brushModel = readBrushModel(chart) as unknown as {
          areas: unknown[]
        }
        expect(brushModel.areas).toHaveLength(1)
      } finally {
        chart.dispose()
      }
    }
  )

  it("restores without emitting while handlers stay bound across setOption", () => {
    const chart = echarts.init(null, null, {
      renderer: "svg",
      ssr: true,
      width: 600,
      height: 400,
    })
    try {
      const option = {
        animation: false,
        xAxis: { type: "value", min: 0, max: 10 },
        yAxis: { type: "value", min: 0, max: 10 },
        brush: { xAxisIndex: "all", yAxisIndex: "all" },
        series: {
          type: "scatter",
          selectedMode: "multiple",
          data: [
            [1, 1],
            [2, 2],
            [8, 8],
          ],
        },
      }
      chart.setOption(option)
      const brush = createBrushSelection({
        areas: [
          {
            brushType: "rect",
            coordRange: [
              [0, 3],
              [0, 3],
            ],
            xAxisIndex: 0,
            yAxisIndex: 0,
          },
        ],
        selected: [{ seriesIndex: 0, dataIndex: [0, 1] }],
      })
      widgetMgr.getElementState.mockImplementation(
        (_id: string, key: string) => {
          if (key === "brushSelection") {
            return [brush]
          }
          if (key === "selectedPoints") {
            return [{ seriesIndex: 0, dataIndex: [2] }]
          }
          return undefined
        }
      )
      const selectChanged = vi.fn()
      const brushSelected = vi.fn()
      chart.on("selectchanged", selectChanged)
      chart.on("brushSelected", brushSelected)
      const { result } = renderHook(() =>
        useEChartsSelections(createElement(), widgetMgr)
      )
      widgetMgr.setElementState.mockClear()

      act(() => {
        // Bind before the option-replacing setOption and restore, the
        // reverse of a fresh instance's effect order.
        result.current.bindSelections(chart)
        chart.setOption(option, { notMerge: true })
        result.current.restoreSelection(chart)
      })
      flush()

      // Restore really fired ECharts' selection events...
      expect(selectChanged).toHaveBeenCalled()
      expect(brushSelected).toHaveBeenCalled()
      // ...and none of them reached widget or element state.
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
      expect(widgetMgr.setElementState).not.toHaveBeenCalled()
    } finally {
      chart.dispose()
    }
  })

  it("commits new brush hits after a data change and reruns at most once per triggering run", () => {
    const chart = echarts.init(null, null, {
      renderer: "svg",
      ssr: true,
      width: 600,
      height: 400,
    })
    try {
      const optionWithData = (data: number[][]): Record<string, unknown> => ({
        animation: false,
        xAxis: { type: "value", min: 0, max: 10 },
        yAxis: { type: "value", min: 0, max: 10 },
        brush: { xAxisIndex: "all", yAxisIndex: "all" },
        series: { type: "scatter", data },
      })
      const areas = [
        {
          brushType: "rect",
          coordRange: [
            [0, 3],
            [0, 3],
          ],
          xAxisIndex: 0,
          yAxisIndex: 0,
        },
      ]
      const elementState = new Map<string, unknown>([
        [
          "brushSelection",
          [
            createBrushSelection({
              areas,
              selected: [{ seriesIndex: 0, dataIndex: [0, 1] }],
            }),
          ],
        ],
      ])
      widgetMgr.getElementState.mockImplementation(
        (_id: string, key: string) => elementState.get(key)
      )
      widgetMgr.setElementState.mockImplementation(
        (_id: string, key: string, value: unknown) => {
          elementState.set(key, value)
        }
      )
      let scriptRunId = "run-0"
      const { result, rerender } = renderHook(
        () => useEChartsSelections(createElement(), widgetMgr),
        {
          wrapper: ({ children }) =>
            createReactElement(
              ScriptRunContext.Provider,
              {
                value: {
                  scriptRunId,
                  fragmentIdsThisRun: [] as string[],
                } as ScriptRunContextProps,
              },
              children
            ),
        }
      )
      const startRun = (runId: string): void => {
        scriptRunId = runId
        rerender()
      }
      const applyData = (data: number[][]): void => {
        act(() => {
          chart.setOption(optionWithData(data), { notMerge: true })
          result.current.restoreSelection(chart)
        })
      }
      const lastWrite = (): [string, string, unknown] =>
        widgetMgr.setStringValue.mock.lastCall as [string, string, unknown]

      act(() => {
        result.current.bindSelections(chart)
      })
      // The same hits as the stored brush: nothing to commit.
      applyData([
        [1, 1],
        [2, 2],
        [8, 8],
      ])
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()

      // The brush now covers the second and third points.
      startRun("run-1")
      applyData([
        [8, 8],
        [1, 1],
        [2, 2],
      ])
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expect(JSON.parse(lastWrite()[1]).selection.selected).toEqual([
        expect.objectContaining({ series_index: 0, data_indices: [1, 2] }),
      ])
      expect(lastWrite()[2]).toEqual(WRITE_OPTIONS)

      // Data that moves again in the run that rerun started stores the hits
      // without another rerun, however long the script took.
      startRun("run-2")
      applyData([
        [1, 1],
        [8, 8],
        [9, 9],
      ])
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(2)
      expect(JSON.parse(lastWrite()[1]).selection.selected).toEqual([
        expect.objectContaining({ data_indices: [0] }),
      ])
      expect(lastWrite()[2]).toEqual({ ...WRITE_OPTIONS, fromUser: false })

      // A later run, for example from another widget, reruns again.
      startRun("run-3")
      applyData([
        [8, 8],
        [9, 9],
        [2, 2],
      ])
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(3)
      expect(lastWrite()[2]).toEqual(WRITE_OPTIONS)

      // With stable data, the rerun leaves the chart alone, and the next
      // data change still reruns.
      startRun("run-4")
      startRun("run-5")
      applyData([
        [1, 1],
        [8, 8],
        [9, 9],
      ])
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(4)
      expect(lastWrite()[2]).toEqual(WRITE_OPTIONS)
    } finally {
      chart.dispose()
    }
  })

  it("shares the restore rerun guard across charts so they can't take turns rerunning", () => {
    const charts = ["chart-a", "chart-b"].map(() =>
      echarts.init(null, null, {
        renderer: "svg",
        ssr: true,
        width: 600,
        height: 400,
      })
    )
    try {
      const optionWithData = (data: number[][]): Record<string, unknown> => ({
        animation: false,
        xAxis: { type: "value", min: 0, max: 10 },
        yAxis: { type: "value", min: 0, max: 10 },
        brush: { xAxisIndex: "all", yAxisIndex: "all" },
        series: { type: "scatter", data },
      })
      const brush = createBrushSelection({
        areas: [
          {
            brushType: "rect",
            coordRange: [
              [0, 3],
              [0, 3],
            ],
            xAxisIndex: 0,
            yAxisIndex: 0,
          },
        ],
        selected: [{ seriesIndex: 0, dataIndex: [0, 1] }],
      })
      const elementState = new Map<string, unknown>([
        ["chart-a:brushSelection", [brush]],
        ["chart-b:brushSelection", [brush]],
      ])
      widgetMgr.getElementState.mockImplementation((id: string, key: string) =>
        elementState.get(`${id}:${key}`)
      )
      widgetMgr.setElementState.mockImplementation(
        (id: string, key: string, value: unknown) => {
          elementState.set(`${id}:${key}`, value)
        }
      )
      let scriptRunId = "run-0"
      const { result, rerender } = renderHook(
        () => [
          useEChartsSelections(createElement("chart-a"), widgetMgr),
          useEChartsSelections(createElement("chart-b"), widgetMgr),
        ],
        {
          wrapper: ({ children }) =>
            createReactElement(
              ScriptRunContext.Provider,
              {
                value: {
                  scriptRunId,
                  fragmentIdsThisRun: [] as string[],
                } as ScriptRunContextProps,
              },
              children
            ),
        }
      )
      const startRun = (runId: string): void => {
        scriptRunId = runId
        rerender()
      }
      const applyData = (chartIndex: number, data: number[][]): void => {
        act(() => {
          charts[chartIndex].setOption(optionWithData(data), {
            notMerge: true,
          })
          result.current[chartIndex].restoreSelection(charts[chartIndex])
        })
      }
      const lastWriteFromUser = (chartId: string): unknown =>
        (
          widgetMgr.setStringValue.mock.calls.findLast(
            call => call[0] === chartId
          ) as [string, string, { fromUser: boolean }] | undefined
        )?.[2].fromUser

      act(() => {
        result.current[0].bindSelections(charts[0])
        result.current[1].bindSelections(charts[1])
      })

      // Chart A's rerun request stops the run before chart B gets new data.
      startRun("run-1")
      applyData(0, [
        [8, 8],
        [1, 1],
        [2, 2],
      ])
      expect(lastWriteFromUser("chart-a")).toBe(true)
      expect(lastWriteFromUser("chart-b")).toBeUndefined()

      // In the rerun, neither chart reruns again.
      startRun("run-2")
      applyData(0, [
        [1, 1],
        [8, 8],
        [9, 9],
      ])
      applyData(1, [
        [8, 8],
        [1, 1],
        [2, 2],
      ])
      expect(lastWriteFromUser("chart-a")).toBe(false)
      expect(lastWriteFromUser("chart-b")).toBe(false)
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(3)

      // A later run reruns again.
      startRun("run-3")
      applyData(1, [
        [8, 8],
        [9, 9],
        [2, 2],
      ])
      expect(lastWriteFromUser("chart-b")).toBe(true)
    } finally {
      for (const chart of charts) {
        chart.dispose()
      }
    }
  })

  it("stores new brush hits when the union with clicked points is unchanged", () => {
    const chart = echarts.init(null, null, {
      renderer: "svg",
      ssr: true,
      width: 600,
      height: 400,
    })
    try {
      const optionWithData = (data: number[][]): Record<string, unknown> => ({
        animation: false,
        xAxis: { type: "value", min: 0, max: 10 },
        yAxis: { type: "value", min: 0, max: 10 },
        brush: { xAxisIndex: "all", yAxisIndex: "all" },
        series: { type: "scatter", selectedMode: "multiple", data },
      })
      const elementState = new Map<string, unknown>([
        [
          "brushSelection",
          [
            createBrushSelection({
              areas: [
                {
                  brushType: "rect",
                  coordRange: [
                    [0, 3],
                    [0, 3],
                  ],
                  xAxisIndex: 0,
                  yAxisIndex: 0,
                },
              ],
              selected: [{ seriesIndex: 0, dataIndex: [0] }],
            }),
          ],
        ],
        ["selectedPoints", [{ seriesIndex: 0, dataIndex: [0, 1] }]],
      ])
      widgetMgr.getElementState.mockImplementation(
        (_id: string, key: string) => elementState.get(key)
      )
      widgetMgr.setElementState.mockImplementation(
        (_id: string, key: string, value: unknown) => {
          elementState.set(key, value)
        }
      )
      chart.setOption(
        optionWithData([
          [1, 1],
          [8, 8],
        ])
      )
      const { result } = renderHook(() =>
        useEChartsSelections(createElement(), widgetMgr)
      )

      act(() => {
        result.current.bindSelections(chart)
        // The brush now covers the second point instead of the first. Both
        // points stay clicked, so the reported union doesn't change.
        chart.setOption(
          optionWithData([
            [8, 8],
            [1, 1],
          ]),
          { notMerge: true }
        )
        result.current.restoreSelection(chart)
      })
      flush()

      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
      expect(elementState.get("brushSelection")).toEqual([
        expect.objectContaining({
          selected: [expect.objectContaining({ dataIndex: [1] })],
        }),
      ])
    } finally {
      chart.dispose()
    }
  })

  it.each([
    {
      name: "inside a form",
      formId: "form-id",
      disabled: false,
      fromUser: true,
    },
    { name: "while disabled", formId: "", disabled: true, fromUser: false },
  ])(
    "stores the new hits of a restored brush without a rerun $name",
    ({ formId, disabled, fromUser }) => {
      const brush = createBrushSelection({
        areas: [{ brushType: "lineX", coordRange: [0, 2] }],
        selected: [{ seriesIndex: 0, dataIndex: [0] }],
      })
      widgetMgr.getElementState.mockImplementation(
        (_id: string, key: string) =>
          key === "brushSelection" ? [brush] : undefined
      )
      const { result } = renderHook(() =>
        useEChartsSelections(
          createElement("chart-id", formId),
          widgetMgr,
          undefined,
          disabled
        )
      )
      widgetMgr.setElementState.mockClear()
      const chart = createFakeChart()
      chart.dispatchAction.mockImplementation(
        (payload: Record<string, unknown>) => {
          if (payload.type === "brush") {
            chart.trigger("brushSelected", {
              batch: [
                { ...brush, selected: [{ seriesIndex: 0, dataIndex: [1] }] },
              ],
            })
          }
        }
      )

      act(() => {
        result.current.restoreSelection(chart)
      })

      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        "chart-id",
        expect.stringContaining('"data_indices":[1]'),
        { formId, fragmentId: undefined, fromUser }
      )
      expect(widgetMgr.setElementState).toHaveBeenCalledTimes(1)
      expect(widgetMgr.setElementState).toHaveBeenCalledWith(
        "chart-id",
        "brushSelection",
        expect.anything()
      )
    }
  )

  it("reruns a user brushEnd that matches a programmatic prune write", () => {
    const mixed = createBrushSelection({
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
        { brushType: "lineX", coordRange: [1, 3] },
      ],
      selected: selectedWithMainHits([9, 1]),
    })
    const remaining = createBrushSelection({
      brushId: "brush-0",
      brushIndex: 0,
      areas: [{ brushType: "lineX", coordRange: [1, 3] }],
      selected: selectedWithMainHits([1]),
    })
    widgetMgr.setStringValue.mockImplementation(
      (_id: string, value: string | null) => {
        widgetMgr.getStringValue.mockReturnValue(value ?? undefined)
      }
    )
    widgetMgr.getElementState.mockImplementation(
      (_id: string, key: string) => {
        if (key === "brushSelection") {
          return [mixed]
        }
        if (key === "selectedPoints") {
          return []
        }
        return undefined
      }
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    // Prune hit-tests synchronously, so its snapshot arrives inside the
    // dispatch.
    chart.dispatchAction.mockImplementation(
      (action: Record<string, unknown>) => {
        if (action.type === "brush") {
          chart.trigger("brushSelected", { batch: [remaining] })
        }
      }
    )

    act(() => {
      result.current.bindSelections(chart)
      result.current.prunePixelOnlyBrushAfterResize(chart)
    })
    expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
      "chart-id",
      expect.any(String),
      { formId: "", fragmentId: undefined, fromUser: false }
    )
    ;(widgetMgr.setStringValue as Mock).mockClear()

    act(() => {
      chart.trigger("brushEnd", {
        brushId: remaining.brushId,
        areas: remaining.areas,
      })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
      "chart-id",
      JSON.stringify({
        selection: {
          selected: [
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "main",
              data_indices: [1],
            },
          ],
          areas: [
            {
              brush_index: 0,
              brush_type: "lineX",
              coord_range: [1, 3],
            },
          ],
        },
      }),
      { formId: "", fragmentId: undefined, fromUser: true }
    )
  })

  it("routes a form prune write through the pending form dict", () => {
    const mixed = createBrushSelection({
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
        { brushType: "lineX", coordRange: [1, 3] },
      ],
      selected: selectedWithMainHits([1]),
    })
    widgetMgr.getElementState.mockImplementation(
      (_id: string, key: string) => {
        if (key === "brushSelection") {
          return [mixed]
        }
        if (key === "selectedPoints") {
          return []
        }
        return undefined
      }
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement("chart-id", "form-id"), widgetMgr)
    )
    const chart = createFakeChart()

    act(() => {
      result.current.bindSelections(chart)
      result.current.prunePixelOnlyBrushAfterResize(chart)
    })

    expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
      "chart-id",
      JSON.stringify({
        selection: {
          selected: [
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "main",
              data_indices: [1],
            },
          ],
          areas: [
            {
              brush_index: 0,
              brush_type: "lineX",
              coord_range: [1, 3],
            },
          ],
        },
      }),
      { formId: "form-id", fragmentId: undefined, fromUser: true }
    )
  })

  it.each([
    ["brushSelected first", ["brushSelected", "brushEnd"] as const],
    ["brushEnd first", ["brushEnd", "brushSelected"] as const],
  ])(
    "commits one update in either ECharts event order (%s)",
    (_name, order) => {
      const { result } = renderHook(() =>
        useEChartsSelections(createElement(), widgetMgr)
      )
      const chart = createFakeChart()
      const area = {
        brushType: "rect",
        coordRange: [
          [0, 2],
          [10, 20],
        ],
      }
      const brush = createBrushSelection({
        brushId: "brush-order",
        brushIndex: 3,
        areas: [area],
        selected: selectedWithMainHits([2, 1]),
      })
      act(() => {
        result.current.bindSelections(chart)
        triggerBrushGesture(chart, brush, order)
      })
      flush()

      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expectSelectionWrite(
        [
          {
            series_index: 0,
            series_id: null,
            series_name: null,
            data_type: "main",
            data_indices: [1, 2],
          },
        ],
        [
          {
            brush_index: 3,
            brush_type: "rect",
            coord_range: area.coordRange,
          },
        ]
      )
    }
  )

  it("matches brushEnd geometry against model-enriched brush areas", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const eventArea = {
      brushType: "rect",
      panelId: "grid--generated-id",
      range: [
        [10, 20],
        [30, 40],
      ],
      coordRange: [
        [0, 1],
        [2, 3],
      ],
    }
    const modelArea = {
      ...eventArea,
      brushMode: "single",
      transformable: true,
      brushStyle: { color: "red" },
    }
    const brush = createBrushSelection({
      areas: [modelArea],
      selected: selectedWithMainHits([1]),
    })

    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushSelected", { batch: [brush] })
      chart.trigger("brushEnd", {
        brushId: brush.brushId,
        areas: [eventArea],
      })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: null,
          series_name: null,
          data_type: "main",
          data_indices: [1],
        },
      ],
      [
        {
          brush_index: 0,
          brush_type: "rect",
          coord_range: eventArea.coordRange,
        },
      ]
    )
  })

  it("commits a final polygon snapshot whose vertices differ from brushEnd", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const endArea = {
      brushType: "polygon",
      coordRange: [
        [0, 0],
        [1, 0],
        [1, 1],
        [1, 1],
      ],
    }
    const finalArea = {
      brushType: "polygon",
      coordRange: [
        [0, 0],
        [1, 0],
        [1, 1],
      ],
    }
    const finalBrush = createBrushSelection({
      areas: [finalArea],
      selected: selectedWithMainHits([1, 2]),
    })

    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushEnd", {
        brushId: finalBrush.brushId,
        areas: [endArea],
      })
      chart.trigger("brushSelected", { batch: [finalBrush] })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: null,
          series_name: null,
          data_type: "main",
          data_indices: [1, 2],
        },
      ],
      [
        {
          brush_index: 0,
          brush_type: "polygon",
          coord_range: finalArea.coordRange,
        },
      ]
    )
  })

  it("waits for brushEnd before committing a non-empty brush snapshot", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const brush = createBrushSelection({
      areas: [{ brushType: "lineX", coordRange: [1, 3] }],
      selected: selectedWithMainHits([1, 2]),
    })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushSelected", { batch: [brush] })
    })
    flush()
    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()

    act(() => {
      chart.trigger("brushEnd", {
        brushId: brush.brushId,
        areas: brush.areas,
      })
    })
    flush()
    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
  })

  it("does not rerun for an initial empty toolbox-activation snapshot", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const emptyBrush = createBrushSelection({
      areas: [],
    })

    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushSelected", { batch: [emptyBrush] })
    })
    flush()

    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it("handles toolbox clear without brushEnd and preserves native selection", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.getOption.mockReturnValue({
      series: [{ id: "native", name: "Native" }],
    })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [4] }],
      })
    })
    flush()
    ;(widgetMgr.setStringValue as Mock).mockClear()

    const clearedBrushes = [
      createBrushSelection({
        brushId: "brush-0",
        brushIndex: 0,
        areas: [],
      }),
      createBrushSelection({
        brushId: "brush-1",
        brushIndex: 1,
        areas: [],
      }),
    ]
    act(() => {
      chart.trigger("brushSelected", { batch: clearedBrushes })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: "native",
          series_name: "Native",
          data_type: "main",
          data_indices: [4],
        },
      ],
      []
    )
    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      "chart-id",
      "brushSelection",
      clearedBrushes
    )
  })

  it("preserves brush selection when the native selection is cleared", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const area = {
      brushType: "rect",
      coordRange: [
        [0, 1],
        [2, 3],
      ],
    }
    const brush = createBrushSelection({
      areas: [area],
      selected: selectedWithMainHits([2]),
    })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [1] }],
      })
      triggerBrushGesture(chart, brush)
    })
    flush()
    ;(widgetMgr.setStringValue as Mock).mockClear()

    act(() => {
      chart.trigger("selectchanged", { selected: [] })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: null,
          series_name: null,
          data_type: "main",
          data_indices: [2],
        },
      ],
      [
        {
          brush_index: 0,
          brush_type: "rect",
          coord_range: area.coordRange,
        },
      ]
    )
  })

  it("keeps all brush components when one component emits brushEnd", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const brush0 = createBrushSelection({
      brushId: "brush-0",
      brushIndex: 0,
      areas: [{ brushType: "lineX", coordRange: [0, 2] }],
    })
    const brush1 = createBrushSelection({
      brushId: "brush-1",
      brushIndex: 1,
      areas: [{ brushType: "lineY", coordRange: [3, 5] }],
    })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushEnd", {
        brushId: brush1.brushId,
        areas: brush1.areas,
      })
    })
    flush()
    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()

    act(() => {
      chart.trigger("brushSelected", { batch: [brush0, brush1] })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [],
      [
        {
          brush_index: 0,
          brush_type: "lineX",
          coord_range: [0, 2],
        },
        {
          brush_index: 1,
          brush_type: "lineY",
          coord_range: [3, 5],
        },
      ]
    )
    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      "chart-id",
      "brushSelection",
      [brush0, brush1]
    )
  })

  it("restores native points and targets each persisted brush component", () => {
    const selectedPoints = [
      { seriesIndex: 0, dataType: "node", dataIndex: [1, 3] },
    ]
    const brush0 = createBrushSelection({
      brushId: "brush-empty",
      brushIndex: 0,
      areas: [],
    })
    const brush1 = createBrushSelection({
      brushId: "brush-1",
      brushIndex: 1,
      areas: [{ brushType: "lineX", coordRange: [0, 2] }],
    })
    const brush3 = createBrushSelection({
      brushId: "brush-3",
      brushIndex: 3,
      areas: [{ brushType: "lineY", coordRange: [4, 6] }],
    })
    widgetMgr.getElementState.mockImplementation(
      (_id: string, key: string) => {
        if (key === "selectedPoints") {
          return selectedPoints
        }
        if (key === "brushSelection") {
          return [brush0, brush3, brush1]
        }
        return undefined
      }
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()

    act(() => {
      result.current.restoreSelection(chart)
    })

    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "select",
      seriesIndex: 0,
      dataType: "node",
      dataIndex: [1, 3],
    })
    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      brushIndex: 3,
      areas: brush3.areas,
    })
    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      brushIndex: 1,
      areas: brush1.areas,
    })
    expect(chart.dispatchAction).not.toHaveBeenCalledWith({
      type: "brush",
      brushIndex: 0,
      areas: [],
    })
  })

  it("does not emit while restoreSelection dispatches native selection", () => {
    const selectedPoints = [{ seriesIndex: 0, dataIndex: [0] }]
    widgetMgr.getElementState.mockImplementation((_id: string, key: string) =>
      key === "selectedPoints" ? selectedPoints : undefined
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.dispatchAction.mockImplementation(
      (payload: Record<string, unknown>) => {
        if (payload.type === "select") {
          chart.trigger("selectchanged", { selected: selectedPoints })
        }
      }
    )
    act(() => {
      result.current.bindSelections(chart)
      result.current.restoreSelection(chart)
    })
    flush()

    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it("does not emit while restoreSelection dispatches brush selection", () => {
    const brush = createBrushSelection({
      brushId: "brush-0",
      brushIndex: 0,
      areas: [{ brushType: "lineX", coordRange: [0, 2] }],
    })
    widgetMgr.getElementState.mockImplementation((_id: string, key: string) =>
      key === "brushSelection" ? [brush] : undefined
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.dispatchAction.mockImplementation(
      (payload: Record<string, unknown>) => {
        if (payload.type === "brush") {
          chart.trigger("brushSelected", { batch: [brush] })
        }
      }
    )
    act(() => {
      result.current.bindSelections(chart)
      result.current.restoreSelection(chart)
    })
    flush()

    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it("skips no-op widget-state writes", () => {
    const selected = [
      {
        series_index: 0,
        series_id: "sales",
        series_name: "Sales",
        data_type: "main",
        data_indices: [3],
      },
    ]
    widgetMgr.getStringValue.mockReturnValue(
      JSON.stringify({ selection: { selected, areas: [] } })
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.getOption.mockReturnValue({
      series: [{ id: "sales", name: "Sales" }],
    })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [3] }],
      })
    })
    flush()

    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it("seeds native cache on remount so a new brush preserves it", () => {
    const persistedPoints = [{ seriesIndex: 0, dataIndex: [1] }]
    widgetMgr.getElementState.mockImplementation((_id: string, key: string) =>
      key === "selectedPoints" ? persistedPoints : undefined
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.getOption.mockReturnValue({
      series: [{ id: "sales", name: "Sales" }],
    })
    const area = { brushType: "lineX", coordRange: [0, 2] }
    const brush = createBrushSelection({
      areas: [area],
      selected: selectedWithMainHits([2]),
    })
    act(() => {
      result.current.bindSelections(chart)
      triggerBrushGesture(chart, brush)
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: "sales",
          series_name: "Sales",
          data_type: "main",
          data_indices: [1, 2],
        },
      ],
      [
        {
          brush_index: 0,
          brush_type: "lineX",
          coord_range: [0, 2],
        },
      ]
    )
  })

  it("seeds brush cache on remount so a native event preserves it", () => {
    const area = {
      brushType: "rect",
      coordRange: [
        [0, 2],
        [10, 20],
      ],
    }
    const persistedBrush = createBrushSelection({
      areas: [area],
      selected: selectedWithMainHits([2]),
    })
    widgetMgr.getElementState.mockImplementation((_id: string, key: string) =>
      key === "brushSelection" ? [persistedBrush] : undefined
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    chart.getOption.mockReturnValue({
      series: [{ id: "sales", name: "Sales" }],
    })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [0] }],
      })
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [
        {
          series_index: 0,
          series_id: "sales",
          series_name: "Sales",
          data_type: "main",
          data_indices: [0, 2],
        },
      ],
      [
        {
          brush_index: 0,
          brush_type: "rect",
          coord_range: area.coordRange,
        },
      ]
    )
  })

  it("clears visible and persisted selections on double-click", () => {
    const selectedPoints = [{ seriesIndex: 0, dataIndex: [2] }]
    widgetMgr.getElementState.mockImplementation((_id: string, key: string) =>
      key === "selectedPoints" ? selectedPoints : undefined
    )
    widgetMgr.getStringValue.mockReturnValue(
      JSON.stringify({
        selection: {
          selected: [{ series_index: 0, data_indices: [2] }],
          areas: [],
        },
      })
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("dblclick", {})
    })
    flush()

    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      areas: [],
    })
    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "unselect",
      seriesIndex: 0,
      dataIndex: [2],
    })
    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      "chart-id",
      "brushSelection",
      []
    )
    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      "chart-id",
      "selectedPoints",
      []
    )
    expectSelectionWrite([], [])
  })

  it("does not clear a lasso completed by the same double-click", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const polygon = {
      brushType: "polygon",
      coordRange: [
        [0, 0],
        [1, 1],
        [1, 0],
      ],
    }
    const brush = createBrushSelection({ areas: [polygon] })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushSelected", { batch: [brush] })
      chart.trigger("brushEnd", {
        brushId: brush.brushId,
        areas: brush.areas,
      })
      chart.trigger("dblclick", {})
    })
    flush()

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite(
      [],
      [
        {
          brush_index: 0,
          brush_type: "polygon",
          coord_range: polygon.coordRange,
        },
      ]
    )
    expect(chart.dispatchAction).not.toHaveBeenCalledWith({
      type: "brush",
      areas: [],
    })
  })

  it("does not clear when double-click is delivered before brushEnd", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const polygon = {
      brushType: "polygon",
      coordRange: [
        [0, 0],
        [1, 1],
        [1, 0],
      ],
    }
    const brush = createBrushSelection({ areas: [polygon] })
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushSelected", { batch: [brush] })
      chart.trigger("dblclick", {})
      chart.trigger("brushEnd", {
        brushId: brush.brushId,
        areas: brush.areas,
      })
    })
    flush()

    expectSelectionWrite(
      [],
      [
        {
          brush_index: 0,
          brush_type: "polygon",
          coord_range: polygon.coordRange,
        },
      ]
    )
    expect(chart.dispatchAction).not.toHaveBeenCalledWith({
      type: "brush",
      areas: [],
    })
  })

  it("clears a drag-completed lasso on a later double-click", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const polygon = {
      brushType: "polygon",
      coordRange: [
        [0, 0],
        [1, 1],
        [1, 0],
      ],
    }
    const brush = createBrushSelection({ areas: [polygon] })
    act(() => {
      result.current.bindSelections(chart)
      triggerBrushGesture(chart, brush)
    })
    flush()
    expect(chart.dispatchAction).not.toHaveBeenCalledWith({
      type: "brush",
      areas: [],
    })
    ;(widgetMgr.setStringValue as Mock).mockClear()
    widgetMgr.getStringValue.mockReturnValue(
      JSON.stringify({
        selection: {
          selected: [],
          areas: [
            {
              brush_index: 0,
              brush_type: "polygon",
              coord_range: polygon.coordRange,
            },
          ],
        },
      })
    )
    chart.dispatchAction.mockClear()

    // ECharts 6 completes a drag-drawn lasso on mouseup with no paired
    // dblclick. The consume-once flag must expire so a later double-click
    // clears the finished lasso.
    act(() => {
      chart.trigger("dblclick", {})
    })
    flush()

    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      areas: [],
    })
    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite([], [])
  })

  it("clears a finished lasso when the active polygon tool re-commits it", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const polygon = {
      brushType: "polygon",
      coordRange: [
        [0, 0],
        [1, 1],
        [1, 0],
      ],
    }
    const brush = createBrushSelection({ areas: [polygon] })
    act(() => {
      result.current.bindSelections(chart)
      triggerBrushGesture(chart, brush)
    })
    flush()
    ;(widgetMgr.setStringValue as Mock).mockClear()
    widgetMgr.getStringValue.mockReturnValue(
      JSON.stringify({
        selection: {
          selected: [],
          areas: [
            {
              brush_index: 0,
              brush_type: "polygon",
              coord_range: polygon.coordRange,
            },
          ],
        },
      })
    )
    chart.dispatchAction.mockClear()

    // ECharts re-commits the same polygon when the active polygon tool
    // receives a second double-click. It must not be treated as a new polygon.
    act(() => {
      chart.trigger("brushEnd", {
        brushId: brush.brushId,
        areas: brush.areas,
      })
      chart.trigger("dblclick", {})
    })
    flush()

    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      areas: [],
    })
    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expectSelectionWrite([], [])
  })

  it("writes selection immediately when the chart is in a form", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement("chart-id", "form-id"), widgetMgr)
    )
    const chart = createFakeChart()

    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [2] }],
      })
    })

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
      "chart-id",
      JSON.stringify({
        selection: {
          selected: [
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "main",
              data_indices: [2],
            },
          ],
          areas: [],
        },
      }),
      { formId: "form-id", fragmentId: undefined, fromUser: true }
    )
  })

  it("flushes a pending form brush on submit before the delayed snapshot", () => {
    let submitValidator: () => boolean = () => true
    widgetMgr.addFormSubmitValidator.mockImplementation(
      (_formId: string, _widgetId: string, validator: () => boolean) => {
        submitValidator = validator
      }
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement("chart-id", "form-id"), widgetMgr)
    )
    const chart = createFakeChart()
    const area = {
      brushType: "rect",
      coordRange: [
        [0, 1],
        [2, 3],
      ],
    }
    const brush = createBrushSelection({
      areas: [area],
      selected: selectedWithMainHits([2]),
    })
    chart.dispatchAction.mockImplementation(
      (action: Record<string, unknown>) => {
        if (action.type === "brush") {
          chart.trigger("brushSelected", { batch: [brush] })
        }
      }
    )

    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushEnd", {
        brushId: brush.brushId,
        areas: brush.areas,
      })
    })

    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()

    act(() => {
      expect(submitValidator()).toBe(true)
    })

    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      brushId: brush.brushId,
      areas: brush.areas,
    })
    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
      "chart-id",
      JSON.stringify({
        selection: {
          selected: [
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "main",
              data_indices: [2],
            },
          ],
          areas: [
            {
              brush_index: 0,
              brush_type: "rect",
              coord_range: area.coordRange,
            },
          ],
        },
      }),
      { formId: "form-id", fragmentId: undefined, fromUser: true }
    )

    ;(widgetMgr.setStringValue as Mock).mockClear()
    widgetMgr.getStringValue.mockReturnValue(
      JSON.stringify({
        selection: {
          selected: [
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "main",
              data_indices: [2],
            },
          ],
          areas: [
            {
              brush_index: 0,
              brush_type: "rect",
              coord_range: area.coordRange,
            },
          ],
        },
      })
    )

    act(() => {
      chart.trigger("brushSelected", { batch: [brush] })
    })

    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it("does not submit the previous brush indices when the hit-test stays pending", () => {
    let submitValidator: () => boolean = () => true
    widgetMgr.addFormSubmitValidator.mockImplementation(
      (_formId: string, _widgetId: string, validator: () => boolean) => {
        submitValidator = validator
      }
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement("chart-id", "form-id"), widgetMgr)
    )
    const chart = createFakeChart()
    const clearScheduledHitTest = vi.fn()
    ;(
      chart.zr as { __ecBrushSelect?: { clear: () => void } }
    ).__ecBrushSelect = { clear: clearScheduledHitTest }
    const previousArea = {
      brushType: "rect",
      coordRange: [
        [0, 1],
        [0, 1],
      ],
    }
    const nextArea = {
      brushType: "rect",
      coordRange: [
        [4, 5],
        [4, 5],
      ],
    }
    const previous = createBrushSelection({
      areas: [previousArea],
      selected: selectedWithMainHits([1]),
    })
    const next = createBrushSelection({
      areas: [nextArea],
      selected: selectedWithMainHits([4]),
    })

    act(() => {
      result.current.bindSelections(chart)
      triggerBrushGesture(chart, previous)
    })
    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    ;(widgetMgr.setStringValue as Mock).mockClear()

    act(() => {
      chart.trigger("brushEnd", {
        brushId: previous.brushId,
        areas: [nextArea],
      })
    })

    act(() => {
      expect(submitValidator()).toBe(false)
    })

    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      brushIndex: previous.brushIndex,
      areas: [nextArea],
    })
    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
    expect(clearScheduledHitTest).not.toHaveBeenCalled()

    act(() => {
      chart.trigger("brushSelected", { batch: [next] })
    })

    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
      "chart-id",
      JSON.stringify({
        selection: {
          selected: [
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "main",
              data_indices: [4],
            },
          ],
          areas: [
            {
              brush_index: 0,
              brush_type: "rect",
              coord_range: nextArea.coordRange,
            },
          ],
        },
      }),
      { formId: "form-id", fragmentId: undefined, fromUser: true }
    )

    act(() => {
      expect(submitValidator()).toBe(true)
    })
    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
  })

  it("hit-tests a pending form brush with the user's throttle disabled", () => {
    let submitValidator: () => boolean = () => true
    widgetMgr.addFormSubmitValidator.mockImplementation(
      (_formId: string, _widgetId: string, validator: () => boolean) => {
        submitValidator = validator
      }
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement("chart-id", "form-id"), widgetMgr)
    )
    const chart = createFakeChart()
    const brushOption = { throttleType: "debounce", throttleDelay: 400 }
    const brushModel = { option: { ...brushOption } }
    const clearScheduledHitTest = vi.fn()
    ;(chart as unknown as { getModel: () => unknown }).getModel = () => ({
      eachComponent: (
        _query: { mainType: string },
        callback: (model: { option: typeof brushOption }) => void
      ) => {
        callback(brushModel)
      },
    })
    ;(
      chart.zr as { __ecBrushSelect?: { clear: () => void } }
    ).__ecBrushSelect = { clear: clearScheduledHitTest }
    const area = {
      brushType: "rect",
      coordRange: [
        [0, 1],
        [2, 3],
      ],
    }
    const brush = createBrushSelection({
      areas: [area],
      selected: selectedWithMainHits([2]),
    })
    let throttleDuringDispatch:
      | { throttleType?: string; throttleDelay?: number }
      | undefined
    chart.dispatchAction.mockImplementation(action => {
      if (action.type === "brush") {
        throttleDuringDispatch = { ...brushModel.option }
        chart.trigger("brushSelected", { batch: [brush] })
      }
    })

    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("brushEnd", {
        brushId: brush.brushId,
        areas: brush.areas,
      })
    })

    act(() => {
      expect(submitValidator()).toBe(true)
    })

    expect(throttleDuringDispatch).toEqual({
      throttleType: "fixRate",
      throttleDelay: 0,
    })
    expect(brushModel.option).toEqual(brushOption)
    expect(clearScheduledHitTest).toHaveBeenCalledTimes(1)
    expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
      "chart-id",
      JSON.stringify({
        selection: {
          selected: [
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "main",
              data_indices: [2],
            },
          ],
          areas: [
            {
              brush_index: 0,
              brush_type: "rect",
              coord_range: area.coordRange,
            },
          ],
        },
      }),
      { formId: "form-id", fragmentId: undefined, fromUser: true }
    )
  })

  it("submits final indices for a throttled form brush on the submit turn", () => {
    let submitValidator: () => boolean = () => true
    widgetMgr.addFormSubmitValidator.mockImplementation(
      (_formId: string, _widgetId: string, validator: () => boolean) => {
        submitValidator = validator
      }
    )
    const chart = echarts.init(null, null, {
      renderer: "svg",
      ssr: true,
      width: 600,
      height: 400,
    })
    try {
      chart.setOption({
        animation: false,
        xAxis: { type: "value" },
        yAxis: { type: "value" },
        brush: {
          xAxisIndex: "all",
          yAxisIndex: "all",
          throttleType: "fixRate",
          throttleDelay: 0,
        },
        series: {
          type: "scatter",
          data: [
            [0, 0],
            [1, 1],
            [5, 5],
          ],
        },
      })
      // Learn the brushEnd shape ECharts actually emits (pixel range plus
      // panel id). A coordRange-only area does not compare equal to the
      // hit-test snapshot.
      const finishedAreas = captureBrushAreas(chart, [
        {
          brushType: "rect",
          coordRange: [
            [-1, 10],
            [-1, 10],
          ],
          xAxisIndex: 0,
          yAxisIndex: 0,
        },
      ])
      const brushModel = readBrushModel(chart)
      brushModel.option.throttleType = "debounce"
      brushModel.option.throttleDelay = 10_000

      const { result } = renderHook(() =>
        useEChartsSelections(createElement("chart-id", "form-id"), widgetMgr)
      )

      act(() => {
        result.current.bindSelections(chart)
        // Throttled in-progress snapshot. It must not win over the finished
        // areas once submit asks for a fresh hit-test.
        chart.dispatchAction({
          type: "brush",
          brushId: brushModel.id,
          areas: [],
        })
        chart.dispatchAction({
          type: "brushEnd",
          brushId: brushModel.id,
          areas: finishedAreas,
        })
      })

      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()

      act(() => {
        expect(submitValidator()).toBe(true)
      })

      expect(brushModel.option).toMatchObject({
        throttleType: "debounce",
        throttleDelay: 10_000,
      })
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        "chart-id",
        JSON.stringify({
          selection: {
            selected: [
              {
                series_index: 0,
                series_id: null,
                series_name: null,
                data_type: "main",
                data_indices: [0, 1, 2],
              },
            ],
            areas: [
              {
                brush_index: 0,
                brush_type: "rect",
                coord_range: [
                  [-1, 10],
                  [-1, 10],
                ],
              },
            ],
          },
        }),
        { formId: "form-id", fragmentId: undefined, fromUser: true }
      )

      act(() => {
        vi.advanceTimersByTime(10_000)
      })
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    } finally {
      chart.dispose()
    }
  })

  it("commits a throttled brush when its handlers unbind before brushSelected", () => {
    const chart = echarts.init(null, null, {
      renderer: "svg",
      ssr: true,
      width: 600,
      height: 400,
    })
    try {
      chart.setOption({
        animation: false,
        xAxis: { type: "value" },
        yAxis: { type: "value" },
        brush: {
          xAxisIndex: "all",
          yAxisIndex: "all",
          throttleType: "fixRate",
          throttleDelay: 0,
        },
        series: {
          type: "scatter",
          data: [
            [0, 0],
            [1, 1],
            [5, 5],
          ],
        },
      })
      const finishedAreas = captureBrushAreas(chart, [
        {
          brushType: "rect",
          coordRange: [
            [-1, 10],
            [-1, 10],
          ],
          xAxisIndex: 0,
          yAxisIndex: 0,
        },
      ])
      const brushModel = readBrushModel(chart)
      brushModel.option.throttleType = "debounce"
      brushModel.option.throttleDelay = 10_000

      const { result } = renderHook(() =>
        useEChartsSelections(createElement(), widgetMgr)
      )
      let cleanup: () => void = () => {}

      act(() => {
        cleanup = result.current.bindSelections(chart)
        chart.dispatchAction({
          type: "brush",
          brushId: brushModel.id,
          areas: [],
        })
        chart.dispatchAction({
          type: "brushEnd",
          brushId: brushModel.id,
          areas: finishedAreas,
        })
      })
      flush()

      // The finished gesture is still waiting on the throttled snapshot.
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()

      act(() => {
        cleanup()
      })

      expect(brushModel.option).toMatchObject({
        throttleType: "debounce",
        throttleDelay: 10_000,
      })
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expectSelectionWrite(
        [
          {
            series_index: 0,
            series_id: null,
            series_name: null,
            data_type: "main",
            data_indices: [0, 1, 2],
          },
        ],
        [
          {
            brush_index: 0,
            brush_type: "rect",
            coord_range: [
              [-1, 10],
              [-1, 10],
            ],
          },
        ]
      )

      act(() => {
        vi.advanceTimersByTime(10_000)
      })
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    } finally {
      chart.dispose()
    }
  })

  it("does not hit-test a pending brush on cleanup after the chart is disposed", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const brush = createBrushSelection({
      areas: [{ brushType: "lineX", coordRange: [0, 2] }],
    })
    let cleanup: () => void = () => {}

    act(() => {
      cleanup = result.current.bindSelections(chart)
      chart.trigger("brushEnd", {
        brushId: brush.brushId,
        areas: brush.areas,
      })
    })

    chart.isDisposed.mockReturnValue(true)
    act(() => {
      cleanup()
    })

    expect(chart.dispatchAction).not.toHaveBeenCalled()
    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it.each(["select", "unselect"])(
    "keeps updating a chart after a type switch when it would %s a missing edge",
    action => {
      widgetMgr.getElementState.mockImplementation(
        (_id: string, key: string) =>
          key === "selectedPoints"
            ? [{ seriesIndex: 0, dataType: "edge", dataIndex: [0] }]
            : undefined
      )
      const chart = echarts.init(null, null, {
        renderer: "svg",
        ssr: true,
        width: 600,
        height: 400,
      })
      try {
        // The stored edge comes from a graph that this chart showed before.
        chart.setOption({
          series: [{ type: "treemap", data: [{ name: "A", value: 1 }] }],
        })
        const instance = chart as unknown as EChartsSelectionInstance
        const { result } = renderHook(() =>
          useEChartsSelections(createElement("chart-id", "form-id"), widgetMgr)
        )
        act(() => {
          result.current.bindSelections(instance)
          if (action === "select") {
            result.current.restoreSelection(instance)
          } else {
            result.current.onFormCleared()
          }
        })

        // ECharts ignores every later update after it throws for an item.
        chart.setOption({ title: { text: "Updated" } })
        expect(chart.getOption().title).toBeDefined()
      } finally {
        chart.dispose()
      }
    }
  )

  describe("when ECharts throws on a dispatched action", () => {
    const selectedPoints = [
      { seriesIndex: 0, dataIndex: [0] },
      { seriesIndex: 1, dataIndex: [2] },
    ]
    const pixelOnlyBrush = createBrushSelection({
      brushId: "brush-0",
      brushIndex: 0,
      areas: [{ brushType: "lineX", range: [10, 20] }],
    })
    const coordBrush = createBrushSelection({
      brushId: "brush-1",
      brushIndex: 1,
      areas: [{ brushType: "lineX", coordRange: [1, 3] }],
    })
    let warnSpy: MockInstance

    beforeEach(() => {
      warnSpy = vi
        .spyOn(getLogger("useEChartsSelections"), "warn")
        .mockImplementation(() => {})
      widgetMgr.getElementState.mockImplementation(
        (_id: string, key: string) =>
          ({
            selectedPoints,
            brushSelection: [pixelOnlyBrush, coordBrush],
          })[key]
      )
    })

    afterEach(() => {
      warnSpy.mockRestore()
    })

    const renderSelections = (): {
      current: ReturnType<typeof useEChartsSelections>
    } =>
      renderHook(() => useEChartsSelections(createElement(), widgetMgr)).result

    /** Creates a chart whose `dispatchAction` throws for matching payloads. */
    const createThrowingChart = (
      shouldThrow: (payload: Record<string, unknown>) => boolean
    ): Mocked<FakeChart> => {
      const chart = createFakeChart()
      chart.dispatchAction.mockImplementation(
        (payload: Record<string, unknown>) => {
          if (shouldThrow(payload)) {
            throw new Error("dispatch failed")
          }
        }
      )
      return chart
    }

    it("still restores the remaining points and brushes", () => {
      const result = renderSelections()
      const chart = createThrowingChart(
        ({ seriesIndex, brushIndex }) => seriesIndex === 0 || brushIndex === 0
      )

      act(() => {
        result.current.restoreSelection(chart)
      })

      expect(chart.dispatchAction).toHaveBeenCalledWith({
        type: "select",
        ...selectedPoints[1],
      })
      expect(chart.dispatchAction).toHaveBeenCalledWith({
        type: "brush",
        brushIndex: 1,
        areas: coordBrush.areas,
      })
      expect(warnSpy.mock.calls.map(([message]) => message)).toEqual([
        "Failed to select persisted point selection",
        "Failed to update brush areas",
      ])
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
    })

    it("still prunes the remaining brushes and the stored state", () => {
      const result = renderSelections()
      const chart = createThrowingChart(({ brushIndex }) => brushIndex === 0)

      act(() => {
        result.current.prunePixelOnlyBrushAfterResize(chart)
      })

      expect(chart.dispatchAction).toHaveBeenCalledWith({
        type: "brush",
        brushIndex: 1,
        areas: coordBrush.areas,
      })
      expect(widgetMgr.setElementState).toHaveBeenCalledWith(
        "chart-id",
        "brushSelection",
        [{ ...pixelOnlyBrush, areas: [], selected: [] }, coordBrush]
      )
      expect(warnSpy).toHaveBeenCalledTimes(1)
    })

    it("still deselects points and writes an empty selection on clear", () => {
      widgetMgr.getStringValue.mockReturnValue("previous selection")
      const result = renderSelections()
      const chart = createThrowingChart(({ type }) => type === "brush")

      act(() => {
        result.current.bindSelections(chart)
        chart.trigger("dblclick", {})
      })
      flush()

      expect(chart.dispatchAction).toHaveBeenCalledWith({
        type: "unselect",
        ...selectedPoints[1],
      })
      expectSelectionWrite([], [])
      expect(warnSpy).toHaveBeenCalledTimes(1)
    })

    it("still removes its handlers when a pending brush can't be hit-tested", () => {
      const result = renderSelections()
      const chart = createThrowingChart(({ type }) => type === "brush")
      let cleanup: () => void = () => {}
      act(() => {
        cleanup = result.current.bindSelections(chart)
        chart.trigger("brushEnd", {
          brushId: coordBrush.brushId,
          areas: [{ brushType: "lineX", coordRange: [5, 9] }],
        })
      })

      act(() => {
        cleanup()
      })

      expect(warnSpy).toHaveBeenCalledWith(
        "Failed to hit-test the pending brush snapshot",
        expect.any(Error)
      )
      expect(chart.off).toHaveBeenCalledWith("brushEnd", expect.any(Function))
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
    })
  })

  it("ignores a brush gesture fired while selection events are suppressed", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    const brush = createBrushSelection({
      areas: [{ brushType: "lineX", coordRange: [0, 2] }],
    })
    act(() => {
      result.current.bindSelections(chart)
      result.current.runWithoutSelectionEvents(() => {
        triggerBrushGesture(chart, brush)
      })
    })
    flush()
    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()

    act(() => {
      triggerBrushGesture(chart, brush)
    })
    flush()
    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
  })

  it.each([
    { name: "a display-only chart", selectionActivated: false, stored: true },
    { name: "no stored brush", selectionActivated: true, stored: false },
  ])("prunes nothing after a resize with $name", options => {
    const pixelOnly = createBrushSelection({
      areas: [{ brushType: "lineX", range: [10, 20] }],
    })
    widgetMgr.getElementState.mockReturnValue(
      options.stored ? [pixelOnly] : undefined
    )
    const { result } = renderHook(() =>
      useEChartsSelections(
        new EChartsChartProto({
          id: "chart-id",
          selectionActivated: options.selectionActivated,
        }),
        widgetMgr
      )
    )
    const chart = createFakeChart()

    act(() => {
      result.current.prunePixelOnlyBrushAfterResize(chart)
    })

    expect(chart.dispatchAction).not.toHaveBeenCalled()
    expect(getSelectionStateWrites()).toEqual([])
    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it("clears once for repeated double-clicks in the same turn", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("dblclick", {})
      chart.trigger("dblclick", {})
    })
    expect(chart.dispatchAction).not.toHaveBeenCalled()
    flush()

    expect(chart.dispatchAction).toHaveBeenCalledTimes(1)
    expect(chart.dispatchAction).toHaveBeenCalledWith({
      type: "brush",
      areas: [],
    })
  })

  it("drops a double-click clear that is still pending on cleanup", () => {
    const { result } = renderHook(() =>
      useEChartsSelections(createElement(), widgetMgr)
    )
    const chart = createFakeChart()
    act(() => {
      const cleanup = result.current.bindSelections(chart)
      chart.trigger("dblclick", {})
      cleanup()
    })
    flush()

    expect(chart.dispatchAction).not.toHaveBeenCalled()
    expect(getSelectionStateWrites()).toEqual([])
  })

  it("clears the stored selection when its form is cleared before a chart binds", () => {
    widgetMgr.getStringValue.mockReturnValue("previous selection")
    const { result } = renderHook(() =>
      useEChartsSelections(createElement("chart-id", "form-id"), widgetMgr)
    )

    act(() => {
      result.current.onFormCleared()
    })

    expect(getSelectionStateWrites()).toEqual([
      ["chart-id", "brushSelection", []],
      ["chart-id", "selectedPoints", []],
    ])
    expect(widgetMgr.setStringValue).toHaveBeenCalledExactlyOnceWith(
      "chart-id",
      JSON.stringify({ selection: { selected: [], areas: [] } }),
      { formId: "form-id", fragmentId: undefined, fromUser: true }
    )
  })

  it("clears selection state when its form is cleared", () => {
    widgetMgr.getStringValue.mockReturnValue(
      JSON.stringify({
        selection: {
          selected: [{ series_index: 0, data_indices: [1] }],
          areas: [],
        },
      })
    )
    const { result } = renderHook(() =>
      useEChartsSelections(createElement("chart-id", "form-id"), widgetMgr)
    )
    const chart = createFakeChart()

    chart.dispatchAction.mockImplementation(
      (payload: Record<string, unknown>) => {
        if (payload.type === "unselect" || payload.type === "brush") {
          chart.trigger("selectchanged", { selected: [] })
        }
      }
    )
    act(() => {
      result.current.bindSelections(chart)
      chart.trigger("selectchanged", {
        selected: [{ seriesIndex: 0, dataIndex: [2] }],
      })
      result.current.onFormCleared()
    })
    flush()

    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      "chart-id",
      "brushSelection",
      []
    )
    expect(widgetMgr.setElementState).toHaveBeenCalledWith(
      "chart-id",
      "selectedPoints",
      []
    )
    expect(widgetMgr.setStringValue).toHaveBeenNthCalledWith(
      1,
      "chart-id",
      JSON.stringify({
        selection: {
          selected: [
            {
              series_index: 0,
              series_id: null,
              series_name: null,
              data_type: "main",
              data_indices: [2],
            },
          ],
          areas: [],
        },
      }),
      { formId: "form-id", fragmentId: undefined, fromUser: true }
    )
    expect(widgetMgr.setStringValue).toHaveBeenNthCalledWith(
      2,
      "chart-id",
      JSON.stringify({ selection: { selected: [], areas: [] } }),
      { formId: "form-id", fragmentId: undefined, fromUser: true }
    )
    expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(2)
  })
})
