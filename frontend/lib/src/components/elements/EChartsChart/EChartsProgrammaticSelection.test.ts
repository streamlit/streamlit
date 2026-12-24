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

import { createElement as createReactElement, type ReactNode } from "react"

import { act, renderHook } from "@testing-library/react"
import * as echarts from "echarts"
import { getLogger } from "loglevel"
import type { Mock } from "vitest"

import { EChartsChart as EChartsChartProto } from "@streamlit/protobuf"

import {
  ScriptRunContext,
  type ScriptRunContextProps,
} from "~lib/components/core/ScriptRunContext"
import { ScriptRunState } from "~lib/ScriptRunState"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import {
  type EChartsSelectionInstance,
  useEChartsSelections,
} from "./useEChartsSelections"

type Group = [seriesIndex: number, dataType: string, dataIndices: number[]]
type Area = [brushIndex: number, brushType: string, coordRange: unknown]

const SCATTER = {
  animation: false,
  xAxis: { min: 0, max: 5 },
  yAxis: { min: 0, max: 5 },
  brush: { xAxisIndex: "all", throttleType: "debounce", throttleDelay: 300 },
  series: [
    {
      type: "scatter",
      selectedMode: "multiple",
      data: [
        [1, 1],
        [2, 2],
        [4, 4],
      ],
    },
  ],
}

function toJson(selected: Group[] = [], areas: Area[] = []): string {
  return JSON.stringify({
    selection: {
      selected: selected.map(([seriesIndex, dataType, dataIndices]) => ({
        series_index: seriesIndex,
        series_id: null,
        series_name: null,
        data_type: dataType,
        data_indices: dataIndices,
      })),
      areas: areas.map(([brushIndex, brushType, coordRange]) => ({
        brush_index: brushIndex,
        brush_type: brushType,
        coord_range: coordRange,
      })),
    },
  })
}

/** Uses the real ECharts, because a fake can't hit-test a brush. */
describe("selections set from Python", () => {
  let sendRerunBackMsg: Mock
  let widgetMgr: WidgetStateManager
  let scriptRunId: string
  let scriptRunState: ScriptRunState
  let fragmentIdsThisRun: string[]
  const charts: echarts.ECharts[] = []

  const wrapper = ({ children }: { children: ReactNode }): ReactNode =>
    createReactElement(
      ScriptRunContext.Provider,
      {
        value: {
          scriptRunId,
          scriptRunState,
          fragmentIdsThisRun,
        } as ScriptRunContextProps,
      },
      children
    )

  beforeEach(() => {
    vi.useFakeTimers()
    scriptRunId = "run"
    scriptRunState = ScriptRunState.NOT_RUNNING
    fragmentIdsThisRun = []
    sendRerunBackMsg = vi.fn()
    widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
  })

  afterEach(() => {
    charts.splice(0).forEach(chart => chart.dispose())
    vi.useRealTimers()
  })

  const setup = (
    option: Record<string, unknown>,
    props: EChartsChartProto.$Properties = {},
    disabled = false,
    fragmentId?: string
  ): {
    chart: echarts.ECharts
    instance: EChartsSelectionInstance
    result: { current: ReturnType<typeof useEChartsSelections> }
    update: (nextProps: EChartsChartProto.$Properties) => void
  } => {
    const chart = echarts.init(null, null, {
      renderer: "svg",
      ssr: true,
      width: 600,
      height: 400,
    })
    charts.push(chart)
    chart.setOption(option as echarts.EChartsOption)
    const createElement = (
      elementProps: EChartsChartProto.$Properties
    ): EChartsChartProto =>
      new EChartsChartProto({
        id: "chart-id",
        selectionActivated: true,
        spec: JSON.stringify(option),
        ...elementProps,
      })
    const { result, rerender } = renderHook(
      ({ element }) =>
        useEChartsSelections(element, widgetMgr, fragmentId, disabled),
      { initialProps: { element: createElement(props) }, wrapper }
    )
    const instance = chart as unknown as EChartsSelectionInstance
    act(() => {
      result.current.restoreSelection(instance)
      result.current.bindSelections(instance)
    })
    /** Deliver a new message for the same chart, as a rerun does. */
    const update = (nextProps: EChartsChartProto.$Properties): void => {
      rerender({ element: createElement(nextProps) })
      act(() => {
        result.current.applyProgrammaticSelection(instance)
      })
    }
    return { chart, instance, result, update }
  }

  const flushTimers = (): void => {
    act(() => {
      vi.advanceTimersByTime(1000)
    })
  }

  const getValue = (formId = ""): { selected: Group[]; areas: unknown[] } => {
    const { selection } = JSON.parse(
      widgetMgr.getStringValue({ id: "chart-id", formId }) ?? toJson()
    )
    return {
      selected: selection.selected.map(
        (group: Record<string, unknown>): Group => [
          group.series_index as number,
          group.data_type as string,
          group.data_indices as number[],
        ]
      ),
      areas: selection.areas,
    }
  }

  /** Whether the backend skips the ``on_select`` callback for the value. */
  const isHitReport = (): boolean =>
    JSON.parse(
      widgetMgr.getStringValue({ id: "chart-id", formId: "" }) ?? "{}"
    ).is_hit_report === true

  const getHighlighted = (chart: echarts.ECharts): number[] => {
    const series = (
      chart as unknown as {
        getModel: () => {
          getSeriesByIndex: (index: number) => {
            getSelectedDataIndices: () => number[]
          }
        }
      }
    )
      .getModel()
      .getSeriesByIndex(0)
    return series.getSelectedDataIndices()
  }

  it("selects points without a rerun, then clears them", () => {
    const { chart, update } = setup(SCATTER)

    update({ selectionState: toJson([[0, "main", [2]]]) })
    flushTimers()
    expect(getHighlighted(chart)).toEqual([2])
    expect(getValue().selected).toEqual([[0, "main", [2]]])

    update({ selectionState: toJson() })
    flushTimers()
    expect(getHighlighted(chart)).toEqual([])
    expect(getValue().selected).toEqual([])
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it.each<[string, Area[1], Area[2]]>([
    ["rect", "rect", [[0.5, 2.5], [0.5, 2.5]]], // prettier-ignore
    ["lineX", "lineX", [0.5, 2.5]],
    ["lineY", "lineY", [0.5, 2.5]],
    ["polygon", "polygon", [[0.5, 0.5], [2.5, 0.5], [2.5, 2.5], [0.5, 2.5]]], // prettier-ignore
  ])("draws a %s area and reports its items once", (_, type, range) => {
    const { update } = setup(SCATTER)

    update({ selectionState: toJson([], [[0, type, range]]) })
    flushTimers()

    expect(getValue()).toEqual({
      selected: [[0, "main", [0, 1]]],
      areas: [{ brush_index: 0, brush_type: type, coord_range: range }],
    })
    expect(isHitReport()).toBe(true)
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
  })

  it("waits for the script before one rerun reports the items of all charts", () => {
    scriptRunState = ScriptRunState.RUNNING
    const selectionState = toJson([], [[0, "lineX", [0.5, 2.5]]])
    const first = setup(SCATTER, { id: "chart-id" })
    const second = setup(SCATTER, { id: "other-id" })

    first.update({ selectionState })
    flushTimers()
    second.update({ id: "other-id", selectionState })
    flushTimers()
    // A rerun now would stop the run before it sends the widgets below.
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    // Any other rerun would already include the items.
    expect(getValue().selected).toEqual([[0, "main", [0, 1]]])

    scriptRunState = ScriptRunState.NOT_RUNNING
    act(() => {
      first.update({})
      second.update({ id: "other-id" })
    })
    flushTimers()
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
  })

  it.each([
    ["the full app", [], undefined],
    ["the outer fragment", ["outer"], "outer"],
  ])(
    "reports charts in different fragments with a rerun of %s",
    (_, runFragmentIds, expected) => {
      fragmentIdsThisRun = runFragmentIds
      scriptRunState = ScriptRunState.RUNNING
      const selectionState = toJson([], [[0, "lineX", [0.5, 2.5]]])
      const first = setup(SCATTER, { id: "chart-id" }, false, "first")
      const second = setup(SCATTER, { id: "other-id" }, false, "second")
      first.update({ selectionState })
      second.update({ id: "other-id", selectionState })

      // Another fragment's run must not change the scope of the report.
      fragmentIdsThisRun = ["unrelated"]
      first.update({})
      second.update({ id: "other-id" })

      scriptRunState = ScriptRunState.NOT_RUNNING
      act(() => {
        first.update({})
        second.update({ id: "other-id" })
      })
      flushTimers()

      expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
      expect(sendRerunBackMsg.mock.calls[0][1]).toBe(expected)
    }
  )

  it("applies a returned value without a rerun and keeps clicks apart", () => {
    const { chart, update } = setup(SCATTER)

    update({
      selectionState: toJson(
        [[0, "main", [0, 1, 2]]],
        [[0, "lineX", [0.5, 2.5]]]
      ),
    })
    flushTimers()

    expect(getValue().selected).toEqual([[0, "main", [0, 1, 2]]])
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    // Only the item outside the area was clicked. Moving the brush away must
    // not leave the brushed items selected.
    expect(getHighlighted(chart)).toEqual([2])
  })

  it("applies one message once, and an equal later message again", () => {
    const { chart, instance, result, update } = setup(SCATTER)
    const selectionState = toJson([[0, "main", [1]]])
    update({ selectionState })

    // The user changes the selection before the app sends anything new.
    act(() => {
      chart.dispatchAction({ type: "select", seriesIndex: 0, dataIndex: 2 })
    })
    act(() => {
      result.current.restoreSelection(instance)
    })
    flushTimers()
    expect(getHighlighted(chart)).toEqual([1, 2])
    expect(getValue().selected).toEqual([[0, "main", [1, 2]]])

    update({ selectionState })
    expect(getHighlighted(chart)).toEqual([1])
  })

  it("keeps a selection that arrived before the chart could draw it", () => {
    const selectionState = toJson([[0, "main", [2]]])
    // A chart in a tab that was never opened has no instance yet.
    const createElement = (
      props: EChartsChartProto.$Properties
    ): EChartsChartProto =>
      new EChartsChartProto({
        id: "chart-id",
        selectionActivated: true,
        spec: JSON.stringify(SCATTER),
        ...props,
      })
    const { rerender, unmount } = renderHook(
      ({ element }) => useEChartsSelections(element, widgetMgr),
      { initialProps: { element: createElement({ selectionState }) } }
    )
    expect(getValue().selected).toEqual([[0, "main", [2]]])
    rerender({ element: createElement({}) })
    unmount()

    const { chart } = setup(SCATTER, {
      selectionDefault: toJson([[0, "main", [1]]]),
    })
    expect(getHighlighted(chart)).toEqual([2])
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("reports a deferred brush preset when an unopened tab opens after another chart's rerun", () => {
    const brushSelection = toJson([], [[0, "lineX", [0.5, 2.5]]])
    scriptRunId = "run-1"
    scriptRunState = ScriptRunState.RUNNING

    // Chart A is visible; Chart B sits inside an unopened passive tab/expander
    // and mounts its selection hook without creating an ECharts instance yet.
    const visible = setup(SCATTER, {
      id: "visible-id",
      selectionState: brushSelection,
    })
    const createHiddenElement = (
      props: EChartsChartProto.$Properties
    ): EChartsChartProto =>
      new EChartsChartProto({
        id: "hidden-id",
        selectionActivated: true,
        spec: JSON.stringify(SCATTER),
        ...props,
      })
    const hidden = renderHook(
      ({ element }) => useEChartsSelections(element, widgetMgr),
      {
        initialProps: {
          element: createHiddenElement({ selectionState: brushSelection }),
        },
        wrapper,
      }
    )

    // Run 1 finishes: the visible chart sends its hit report and triggers run 2.
    scriptRunState = ScriptRunState.NOT_RUNNING
    visible.update({ id: "visible-id" })
    hidden.rerender({ element: createHiddenElement({}) })
    flushTimers()
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)

    // Run 2 executes (recording nextRunId = "run-2" in the restore rerun guard).
    scriptRunId = "run-2"
    scriptRunState = ScriptRunState.RUNNING
    visible.update({ id: "visible-id" })
    hidden.rerender({ element: createHiddenElement({}) })
    scriptRunState = ScriptRunState.NOT_RUNNING
    visible.update({ id: "visible-id" })
    hidden.rerender({ element: createHiddenElement({}) })
    flushTimers()
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)

    // The user opens the passive tab/expander without starting a new script run.
    // Chart B initializes its ECharts instance in place, draws its preset from
    // run 1, and must report its hits once.
    const hiddenChart = echarts.init(null, null, {
      renderer: "svg",
      ssr: true,
      width: 600,
      height: 400,
    })
    charts.push(hiddenChart)
    hiddenChart.setOption(SCATTER as echarts.EChartsOption)
    const hiddenInstance = hiddenChart as unknown as EChartsSelectionInstance
    act(() => {
      hidden.result.current.restoreSelection(hiddenInstance)
      hidden.result.current.bindSelections(hiddenInstance)
    })
    flushTimers()
    const hiddenValue = JSON.parse(
      widgetMgr.getStringValue({ id: "hidden-id", formId: "" }) ?? "{}"
    )
    expect(hiddenValue.selection.selected).toEqual([
      expect.objectContaining({ series_index: 0, data_indices: [0, 1] }),
    ])
    expect(hiddenValue.is_hit_report).toBe(true)
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(2)

    // Run 3 follows Chart B's hit report; a same-run preset in run 3 must stay
    // guarded so follow-up adjustments cannot loop.
    scriptRunId = "run-3"
    hidden.rerender({
      element: createHiddenElement({ selectionState: brushSelection }),
    })
    act(() => {
      hidden.result.current.applyProgrammaticSelection(hiddenInstance)
    })
    flushTimers()
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(2)
  })

  it.each([
    ["selectionDefault", (brush: string) => ({ selectionDefault: brush })],
    ["selectionState", (brush: string) => ({ selectionState: brush })],
  ])(
    "holds a form brush %s hit report in pending state until submit",
    (_, buildProps) => {
      const formId = "form"
      const brushSelection = toJson([], [[0, "lineX", [0.5, 2.5]]])
      setup(SCATTER, { formId, ...buildProps(brushSelection) })
      flushTimers()

      // Committed state stays at the Python-requested value, while pending form
      // state holds the browser-computed hits until submit.
      expect(getValue().selected).toEqual([])
      expect(getValue().areas).toHaveLength(1)
      expect(getValue(formId).selected).toEqual([[0, "main", [0, 1]]])
      expect(sendRerunBackMsg).not.toHaveBeenCalled()

      // An unrelated widget rerun outside the form must send the committed
      // Python-requested value, not the pending hit report.
      widgetMgr.setStringValue("outside-widget", "clicked", {
        formId: "",
        fragmentId: undefined,
        fromUser: true,
      })
      flushTimers()
      expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
      const outsideWidgets = sendRerunBackMsg.mock.calls[0][0]
        .widgets as Array<{ id?: string; stringValue?: string }>
      const outsideChartPayload = JSON.parse(
        outsideWidgets.find(w => w.id === "chart-id")?.stringValue ?? "{}"
      )
      expect(outsideChartPayload.selection.selected).toEqual([])
      expect(outsideChartPayload.is_hit_report).toBeUndefined()

      // Submitting the form promotes the pending hit report to committed state.
      widgetMgr.submitForm(formId, undefined)
      expect(sendRerunBackMsg).toHaveBeenCalledTimes(2)
      const submitWidgets = sendRerunBackMsg.mock.calls[1][0]
        .widgets as Array<{ id?: string; stringValue?: string }>
      const submittedChartPayload = JSON.parse(
        submitWidgets.find(w => w.id === "chart-id")?.stringValue ?? "{}"
      )
      expect(submittedChartPayload.selection.selected).toEqual([
        expect.objectContaining({ series_index: 0, data_indices: [0, 1] }),
      ])
      expect(submittedChartPayload.is_hit_report).toBe(true)
    }
  )

  it.each([
    ["the default", toJson([[0, "main", [1]]]), [1]],
    ["no selection", undefined, []],
  ])(
    "resets a form to %s before the chart is drawn",
    (_, selectionDefault, indices) => {
      const formId = "form"
      const element = new EChartsChartProto({
        id: "chart-id",
        formId,
        selectionActivated: true,
        spec: JSON.stringify(SCATTER),
        selectionDefault,
        selectionState: toJson([[0, "main", [2]]]),
      })
      const { result, unmount } = renderHook(() =>
        useEChartsSelections(element, widgetMgr)
      )
      act(() => {
        result.current.onFormCleared()
      })
      const expected = indices.length ? [[0, "main", indices]] : []
      expect(getValue(formId).selected).toEqual(expected)
      unmount()

      const { chart } = setup(SCATTER, { formId, selectionDefault })
      expect(getHighlighted(chart)).toEqual(indices)
      expect(getValue(formId).selected).toEqual(expected)
      // The app keeps the last submitted value until the next submit.
      expect(getValue().selected).toEqual([[0, "main", [2]]])
      expect(sendRerunBackMsg).not.toHaveBeenCalled()
    }
  )

  it("replaces a stale form-reset value when Python assigns before the tab opens", () => {
    const formId = "form"
    const selectionDefault = toJson([[0, "main", [1]]])
    const createElement = (
      props: EChartsChartProto.$Properties
    ): EChartsChartProto =>
      new EChartsChartProto({
        id: "chart-id",
        formId,
        selectionActivated: true,
        spec: JSON.stringify(SCATTER),
        selectionDefault,
        ...props,
      })
    const { result, rerender, unmount } = renderHook(
      ({ element }) => useEChartsSelections(element, widgetMgr),
      {
        initialProps: {
          element: createElement({
            selectionState: toJson([[0, "main", [2]]]),
          }),
        },
        wrapper,
      }
    )

    // First submit with clear_on_submit=True writes selectionDefault into
    // pending form state while the chart is still undrawn.
    act(() => {
      result.current.onFormCleared()
    })
    expect(getValue(formId).selected).toEqual([[0, "main", [1]]])

    // Python assigns a different selection before the tab opens. The pending
    // form value must update so the next submit does not overwrite it.
    rerender({
      element: createElement({ selectionState: toJson([[0, "main", [0]]]) }),
    })
    expect(getValue(formId).selected).toEqual([[0, "main", [0]]])
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    unmount()

    const { chart } = setup(SCATTER, { formId, selectionDefault })
    expect(getHighlighted(chart)).toEqual([0])
    expect(getValue(formId).selected).toEqual([[0, "main", [0]]])
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("reports resolved series metadata for a preset on a baseOption chart", () => {
    const timelineOption = {
      baseOption: {
        animation: false,
        timeline: { data: ["2025"] },
        xAxis: { type: "category", data: ["A", "B", "C"] },
        yAxis: {},
        series: [
          {
            type: "bar",
            id: "sales-id",
            name: "Sales",
            selectedMode: "multiple",
          },
        ],
      },
      options: [{ series: [{ data: [1, 2, 3] }] }],
    }
    const { update } = setup(timelineOption)

    update({ selectionState: toJson([[0, "main", [1]]]) })
    flushTimers()

    const stored = JSON.parse(
      widgetMgr.getStringValue({ id: "chart-id", formId: "" }) ?? "{}"
    )
    expect(stored.selection.selected).toEqual([
      {
        series_index: 0,
        series_id: "sales-id",
        series_name: "Sales",
        data_type: "main",
        data_indices: [1],
      },
    ])
    expect(isHitReport()).toBe(true)
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
  })

  it("does not clone getOption on static point updates or clears", () => {
    const namedScatter = {
      ...SCATTER,
      series: [{ ...SCATTER.series[0], id: "sales-id", name: "Sales" }],
    }
    const { chart, update } = setup(namedScatter)
    const getOptionSpy = vi.spyOn(chart, "getOption")

    const selectionWithMetadata = JSON.stringify({
      selection: {
        selected: [
          {
            series_index: 0,
            series_id: "sales-id",
            series_name: "Sales",
            data_type: "main",
            data_indices: [2],
          },
        ],
        areas: [],
      },
    })
    update({ selectionState: selectionWithMetadata })
    update({ selectionState: toJson() })
    flushTimers()

    expect(getOptionSpy).not.toHaveBeenCalled()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("drops a user gesture that is still waiting to be written", () => {
    const { chart, update } = setup(SCATTER)
    act(() => {
      chart.dispatchAction({ type: "select", seriesIndex: 0, dataIndex: 2 })
    })

    update({ selectionState: toJson() })
    flushTimers()

    expect(getValue().selected).toEqual([])
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("keeps the set points when the user clicks another one", () => {
    const { chart, update } = setup(SCATTER)
    update({ selectionState: toJson([[0, "main", [0]]]) })

    act(() => {
      chart.dispatchAction({
        type: "toggleSelect",
        seriesIndex: 0,
        dataIndex: 2,
      })
    })
    flushTimers()

    expect(getValue().selected).toEqual([[0, "main", [0, 2]]])
    expect(isHitReport()).toBe(false)
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
  })

  it("applies the default only when no selection is stored", () => {
    const selectionDefault = toJson([[0, "main", [1]]])
    const { chart, update } = setup(SCATTER, { selectionDefault })
    expect(getHighlighted(chart)).toEqual([1])
    expect(getValue().selected).toEqual([[0, "main", [1]]])

    update({ selectionDefault, selectionState: toJson() })
    update({ selectionDefault })
    expect(getHighlighted(chart)).toEqual([])
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("ignores a default that is added after the first render", () => {
    const { chart, update } = setup(SCATTER)
    update({ selectionDefault: toJson([[0, "main", [1]]]) })
    flushTimers()

    // The app reads this chart as empty, so the browser must not differ.
    expect(getHighlighted(chart)).toEqual([])
    expect(getValue().selected).toEqual([])
  })

  it("replaces an unsubmitted form value and resets to the default", () => {
    const formId = "form"
    const selectionDefault = toJson([[0, "main", [1]]])
    const { chart, result, update } = setup(SCATTER, {
      formId,
      selectionDefault,
    })
    act(() => {
      chart.dispatchAction({ type: "select", seriesIndex: 0, dataIndex: 2 })
    })
    expect(getValue(formId).selected).toEqual([[0, "main", [1, 2]]])

    update({
      formId,
      selectionDefault,
      selectionState: toJson([[0, "main", [0]]]),
    })
    expect(getValue(formId).selected).toEqual([[0, "main", [0]]])

    act(() => {
      result.current.onFormCleared()
    })
    expect(getHighlighted(chart)).toEqual([1])
    expect(getValue(formId).selected).toEqual([[0, "main", [1]]])
    // The app keeps the last submitted value until the next submit.
    expect(getValue().selected).toEqual([[0, "main", [0]]])
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("shows a selection on a disabled chart without a rerun", () => {
    const { update } = setup(SCATTER, {}, true)
    update({ selectionState: toJson([], [[0, "lineX", [0.5, 2.5]]]) })
    flushTimers()

    expect(getValue().selected).toEqual([[0, "main", [0, 1]]])
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("shifts tree indices to the ones ECharts uses", () => {
    const { chart, update } = setup({
      animation: false,
      series: [
        {
          type: "treemap",
          selectedMode: "multiple",
          data: [
            { name: "A", children: [{ name: "A1", value: 1 }] },
            { name: "B", value: 2 },
          ],
        },
      ],
    })
    update({ selectionState: toJson([[0, "main", [2]]]) })

    expect(getHighlighted(chart)).toEqual([3])
    expect(getValue().selected).toEqual([[0, "main", [2]]])
  })

  it.each([
    ["restoring it", undefined],
    ["Python clears it", toJson()],
  ])(
    "keeps updating a chart whose selected edge is gone when %s",
    (_, selectionState) => {
      const { chart, instance, result, update } = setup({
        animation: false,
        series: [
          {
            type: "graph",
            layout: "circular",
            selectedMode: "multiple",
            data: [{ name: "a" }, { name: "b" }],
            links: [{ source: "a", target: "b" }],
          },
        ],
      })
      act(() => {
        chart.dispatchAction({
          type: "select",
          seriesIndex: 0,
          dataIndex: 0,
          dataType: "edge",
        })
      })
      flushTimers()

      const treemap = {
        animation: false,
        series: [{ type: "treemap", data: [{ name: "A", value: 1 }] }],
      }
      chart.setOption(treemap as echarts.EChartsOption, true)
      if (selectionState !== undefined) {
        update({ spec: JSON.stringify(treemap), selectionState })
      } else {
        act(() => {
          result.current.restoreSelection(instance)
        })
      }

      // ECharts ignores every later update after it fails to select an item.
      chart.setOption({ title: { text: "Updated" } })
      expect(chart.getOption().title).toBeDefined()
    }
  )

  it("keeps graph nodes and edges separate", () => {
    const { update } = setup({
      animation: false,
      series: [
        {
          type: "graph",
          layout: "circular",
          selectedMode: "multiple",
          data: [{ name: "a" }, { name: "b" }, { name: "c" }],
          links: [
            { source: "a", target: "b" },
            { source: "b", target: "c" },
          ],
        },
      ],
    })
    const selected: Group[] = [
      [0, "node", [2]],
      [0, "edge", [0]],
    ]
    update({ selectionState: toJson(selected) })
    flushTimers()

    expect(getValue().selected).toEqual(selected)
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("drops an incompatible edge selection on a treemap without freezing later redraws", () => {
    const treemapOption = {
      animation: false,
      series: [
        {
          type: "treemap",
          selectedMode: "multiple",
          data: [
            { name: "A", value: 1 },
            { name: "B", value: 2 },
          ],
        },
      ],
    }
    const { chart, update } = setup(treemapOption)
    const warnSpy = vi
      .spyOn(getLogger("EChartsSelectionModel"), "warn")
      .mockImplementation(() => {})

    try {
      update({ selectionState: toJson([[0, "edge", [0]]]) })
      flushTimers()

      expect(warnSpy).toHaveBeenCalledOnce()
      expect(warnSpy.mock.calls[0][0]).toContain("edge")
      expect(warnSpy.mock.calls[0][0]).toContain("treemap")
      expect(getHighlighted(chart)).toEqual([])
      expect(getValue().selected).toEqual([])
      expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
    } finally {
      warnSpy.mockRestore()
    }

    // ECharts' internal update guard (__flagInMainProcess) must stay clear so
    // subsequent setOption redraws and valid selections still take effect.
    act(() => {
      chart.setOption(
        {
          animation: false,
          series: [
            {
              type: "treemap",
              selectedMode: "multiple",
              data: [
                { name: "X", value: 10 },
                { name: "Y", value: 20 },
                { name: "Z", value: 30 },
              ],
            },
          ],
        },
        true
      )
    })
    update({ selectionState: toJson([[0, "main", [2]]]) })
    flushTimers()

    expect(getHighlighted(chart)).toEqual([3])
    expect(getValue().selected).toEqual([[0, "main", [2]]])
  })

  it("resolves omitted/main data_type to node for a baseOption graph series", () => {
    const { update } = setup({
      baseOption: {
        animation: false,
        timeline: { data: ["step1"] },
        series: [
          {
            type: "graph",
            layout: "circular",
            selectedMode: "multiple",
            data: [{ name: "a" }, { name: "b" }, { name: "c" }],
            links: [
              { source: "a", target: "b" },
              { source: "b", target: "c" },
            ],
          },
        ],
      },
      options: [{}],
    })

    // Under baseOption, Python defaults an omitted data_type to "main".
    // The frontend must resolve it to "node" so ECharts does not report the
    // same index as both a node and an edge.
    update({ selectionState: toJson([[0, "main", [1]]]) })
    flushTimers()

    expect(getValue().selected).toEqual([[0, "node", [1]]])
  })

  it("removes a user's first brush that is not reported yet when Python clears", () => {
    const { chart, update } = setup(SCATTER)
    const getAreas = (): unknown[] =>
      (
        chart as unknown as {
          getModel: () => {
            getComponent: (type: string) => { areas: unknown[] }
          }
        }
      )
        .getModel()
        .getComponent("brush").areas
    act(() => {
      // ``brushSelected`` waits for the 300 ms throttle of the spec.
      chart.dispatchAction({
        type: "brush",
        areas: [{ brushType: "lineX", coordRange: [0.5, 2.5], gridIndex: 0 }],
      })
    })
    expect(getAreas()).toHaveLength(1)

    update({ selectionState: toJson() })
    flushTimers()

    expect(getAreas()).toEqual([])
    expect(getValue()).toEqual({ selected: [], areas: [] })
  })

  it("skips empty brush dispatches on point-only charts while still clearing active brushes", () => {
    const pointOnly = setup({
      animation: false,
      xAxis: { type: "category", data: ["a", "b", "c"] },
      yAxis: {},
      series: [{ type: "bar", selectedMode: "multiple", data: [1, 2, 3] }],
    })
    const pointOnlyDispatchSpy = vi.spyOn(pointOnly.chart, "dispatchAction")

    pointOnly.update({ selectionState: toJson([[0, "main", [1]]]) })
    pointOnly.update({ selectionState: toJson() })
    flushTimers()

    const brushCalls = pointOnlyDispatchSpy.mock.calls.filter(
      ([payload]) => (payload as { type?: string }).type === "brush"
    )
    expect(brushCalls).toEqual([])

    const withBrush = setup(SCATTER)
    withBrush.update({
      selectionState: toJson([], [[0, "lineX", [0.5, 2.5]]]),
    })
    flushTimers()
    expect(getValue().areas).toHaveLength(1)

    const withBrushDispatchSpy = vi.spyOn(withBrush.chart, "dispatchAction")
    withBrush.update({ selectionState: toJson() })
    flushTimers()

    expect(withBrushDispatchSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "brush",
        areas: [],
      })
    )
    expect(getValue().areas).toEqual([])
  })

  it("reports the corrected value when items don't exist", () => {
    const { update } = setup(SCATTER)
    update({ selectionState: toJson([[0, "main", [1, 99]]]) })
    flushTimers()

    expect(getValue().selected).toEqual([[0, "main", [1]]])
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
  })

  it.each([
    ["a single grid of several", { xAxisIndex: 1 }, [[1, "main", [0]]], 1],
    [
      "an xAxisId on the second grid",
      { xAxisId: "right-x" },
      [[1, "main", [0]]],
      1,
    ],
    [
      "a yAxisId on the second grid",
      { yAxisId: "right-y" },
      [[1, "main", [0]]],
      1,
    ],
    [
      "a gridId and xAxisId on the second grid",
      { gridId: "right-grid", xAxisId: "right-x" },
      [[1, "main", [0]]],
      1,
    ],
    [
      "an xAxisName on the second grid",
      { xAxisName: "Right X" },
      [[1, "main", [0]]],
      1,
    ],
    ["several grids by index", { xAxisIndex: "all" }, [], 0],
    ["several grids by xAxisId", { xAxisId: ["left-x", "right-x"] }, [], 0],
    [
      "two grids via xAxisId and yAxisId",
      { xAxisId: "left-x", yAxisId: "right-y" },
      [],
      0,
    ],
    ["no component", {}, [], 0],
  ])("places an area for a brush on %s", (_, brush, selected, areaCount) => {
    const { update } = setup({
      animation: false,
      grid: [
        { id: "left-grid", width: 200 },
        { id: "right-grid", left: 320, width: 200 },
      ],
      xAxis: [
        { id: "left-x", name: "Left X", min: 0, max: 5 },
        { id: "right-x", name: "Right X", gridIndex: 1, min: 0, max: 5 },
      ],
      yAxis: [{ id: "left-y" }, { id: "right-y", gridIndex: 1 }],
      brush,
      series: [
        { type: "scatter", data: [[1, 1]] },
        { type: "scatter", xAxisIndex: 1, yAxisIndex: 1, data: [[1, 1]] },
      ],
    })
    update({ selectionState: toJson([], [[0, "lineX", [0.5, 2.5]]]) })
    flushTimers()

    expect(getValue().selected).toEqual(selected)
    expect(getValue().areas).toHaveLength(areaCount)

    // Round-tripping the returned value preserves both area and hits.
    const returnedJson = widgetMgr.getStringValue({
      id: "chart-id",
      formId: "",
    })
    update({ selectionState: toJson() })
    flushTimers()
    expect(getValue().areas).toHaveLength(0)

    update({ selectionState: returnedJson })
    flushTimers()
    expect(getValue().selected).toEqual(selected)
    expect(getValue().areas).toHaveLength(areaCount)
  })

  it.each([
    ["a single named grid", { xAxisIndex: 1 }, [[1, "main", [0]]], 1],
    ["several named grids", { xAxisIndex: "all" }, [], 0],
    ["a negative axis index", { xAxisIndex: -1 }, [], 0],
  ])(
    "resolves gridId bindings for a brush on %s",
    (_, brush, selected, areaCount) => {
      const { update } = setup({
        animation: false,
        grid: [
          { id: "top", width: 200 },
          { id: "bottom", left: 320, width: 200 },
        ],
        xAxis: [
          { gridId: "top", min: 0, max: 5 },
          { gridId: "bottom", min: 0, max: 5 },
        ],
        yAxis: [{ gridId: "top" }, { gridId: "bottom" }],
        brush,
        series: [
          { type: "scatter", data: [[1, 1]] },
          { type: "scatter", xAxisIndex: 1, yAxisIndex: 1, data: [[1, 1]] },
        ],
      })
      update({ selectionState: toJson([], [[0, "lineX", [0.5, 2.5]]]) })
      flushTimers()

      expect(getValue().selected).toEqual(selected)
      expect(getValue().areas).toHaveLength(areaCount)
    }
  )
})
