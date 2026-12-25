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

import { waitFor } from "@testing-library/react"
import type Plotly from "plotly.js"

import type { PlotlyChart as PlotlyChartProto } from "@streamlit/protobuf"

import { mockTheme } from "~lib/mocks/mockTheme"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import { applyStreamlitTheme } from "./CustomTheme"
import {
  applyTheming,
  handleClickEvent,
  handleSelection,
  parseBoxSelection,
  parseLassoPath,
  sendEmptySelection,
} from "./utils"

vi.mock("./CustomTheme", () => ({
  replaceTemporaryColors: vi.fn().mockReturnValue("{}"),
  applyStreamlitTheme: vi.fn(),
  applyTemporaryColorLocations: vi.fn(),
}))

describe("PlotlyChart utils", () => {
  describe("parseLassoPath", () => {
    it("parses a simple lasso path string into x and y coordinates", () => {
      const pathData = "M100,150L200,250L300,350Z"
      const result = parseLassoPath(pathData)
      expect(result).toEqual({
        x: [100, 200, 300],
        y: [150, 250, 350],
      })
    })

    it("does not error with an empty string", () => {
      const result = parseLassoPath("")
      expect(result).toEqual({
        x: [],
        y: [],
      })
    })

    it("handles path with only one point", () => {
      const pathData = "M100,150Z"
      const result = parseLassoPath(pathData)
      expect(result).toEqual({
        x: [100],
        y: [150],
      })
    })

    it("handles decimal coordinates", () => {
      const path =
        "M4.016412414518674,8.071685352641575L4.020620725933719,7.8197516509841165Z"
      expect(parseLassoPath(path)).toEqual({
        x: [4.016412414518674, 4.020620725933719],
        y: [8.071685352641575, 7.8197516509841165],
      })
    })
  })

  describe("parsePlotlySelections", () => {
    describe("parseBoxSelection", () => {
      it("parses a box selection into x and y ranges", () => {
        const selection = { x0: 100, y0: 150, x1: 200, y1: 250 }
        const result = parseBoxSelection(selection)
        expect(result).toEqual({
          x: [100, 200],
          y: [150, 250],
        })
      })

      it("returns an object of empty x and y", () => {
        const selection = {}
        const result = parseBoxSelection(selection)
        expect(result).toEqual({
          x: [],
          y: [],
        })
      })

      it("returns empty arrays when required fields are missing", () => {
        const selection = {
          x0: 0.1,
          y0: 0.3,
        }
        const result = parseBoxSelection(selection)
        expect(result).toEqual({
          x: [],
          y: [],
        })
      })
    })
  })

  describe("applyTheming", () => {
    it("applies Streamlit theme when theme is streamlit", () => {
      const mockPlotlyFigure = { data: [{}], layout: {}, frames: [] }
      const chartTheme = "streamlit"

      applyTheming(mockPlotlyFigure, chartTheme, mockTheme.emotion)

      expect(applyStreamlitTheme).toHaveBeenCalled()
    })

    it("does not apply Streamlit theme when theme is empty (theme=None)", () => {
      const mockPlotlyFigure = { data: [{}], layout: {}, frames: [] }

      applyTheming(mockPlotlyFigure, "", mockTheme.emotion)

      expect(applyStreamlitTheme).not.toHaveBeenCalled()
    })
  })

  const getWidgetMgr = (): WidgetStateManager => {
    const sendRerunBackMsg = vi.fn()
    const formsDataChanged = vi.fn()
    return new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged,
    })
  }

  const EMPTY_SELECTION =
    '{"selection":{"points":[],"point_indices":[],"box":[],"lasso":[]}}'

  /** Store a selection without scheduling a rerun. */
  const storeSelection = (
    widgetMgr: WidgetStateManager,
    plotlyProto: PlotlyChartProto,
    selection = '{"selection":{"points":[{"x":1,"y":2}],"point_indices":[0],"box":[],"lasso":[]}}'
  ): void => {
    widgetMgr.setStringValue(plotlyProto.id, selection, {
      formId: plotlyProto.formId,
      fragmentId: undefined,
      fromUser: false,
    })
  }

  describe("handleSelection", () => {
    const mockFragmentId = "testFragment"
    const proto = {
      id: "plotly_chart",
      selectionMode: [0, 1, 2],
    } as PlotlyChartProto

    it("should return early if no event is provided", () => {
      const widgetMgr = getWidgetMgr()
      vi.spyOn(widgetMgr, "setStringValue")

      handleSelection(undefined, widgetMgr, proto, mockFragmentId)
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
    })

    it("does not commit an empty event when no selection is stored", () => {
      // Plotly emits an empty plotly_selected event on double-click.
      const event = {
        points: undefined,
        selections: undefined,
      } as unknown as Plotly.PlotSelectionEvent
      const widgetMgr = getWidgetMgr()

      vi.spyOn(widgetMgr, "setStringValue")

      handleSelection(event, widgetMgr, proto, mockFragmentId)
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
    })

    it("commits an empty event that clears a stored selection", () => {
      const event = {
        points: undefined,
        selections: undefined,
      } as unknown as Plotly.PlotSelectionEvent
      const widgetMgr = getWidgetMgr()
      storeSelection(widgetMgr, proto)

      vi.spyOn(widgetMgr, "setStringValue")

      handleSelection(event, widgetMgr, proto, mockFragmentId)
      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        proto.id,
        EMPTY_SELECTION,
        expect.objectContaining({ fromUser: true })
      )
    })

    it("ignores the empty event Plotly emits before a click on a heatmap", () => {
      const event = {
        points: [],
        selections: [],
      } as unknown as Plotly.PlotSelectionEvent
      const widgetMgr = getWidgetMgr()
      storeSelection(widgetMgr, proto)

      vi.spyOn(widgetMgr, "setStringValue")

      handleSelection(event, widgetMgr, proto, mockFragmentId)
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
    })

    it("should process events with points correctly", () => {
      const event = {
        points: [
          {
            pointIndex: 1,
            data: { legendgroup: "group1" },
            pointIndices: [1],
            customdata: [10, null, { extraInfo: 7 }],
          },
        ],
      } as unknown as Plotly.PlotSelectionEvent
      const widgetMgr = getWidgetMgr()

      vi.spyOn(widgetMgr, "setStringValue")

      handleSelection(event, widgetMgr, proto, mockFragmentId)
      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        "plotly_chart",
        '{"selection":{"points":[{"point_index":1,"point_indices":[1],"customdata":[10,null,{"extra_info":7}],"legendgroup":"group1"}],"point_indices":[1],"box":[],"lasso":[]}}',
        { formId: undefined, fragmentId: "testFragment", fromUser: true }
      )
    })

    it("should process box selections correctly", () => {
      const event = {
        selections: [
          {
            type: "rect",
            xref: "x",
            yref: "y",
            x0: "0",
            x1: "1",
            y0: "0",
            y1: "1",
          },
        ],
      } as unknown as Plotly.PlotSelectionEvent
      const widgetMgr = getWidgetMgr()

      vi.spyOn(widgetMgr, "setStringValue")

      handleSelection(event, widgetMgr, proto, undefined)
      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        "plotly_chart",
        '{"selection":{"points":[],"point_indices":[],"box":[{"xref":"x","yref":"y","x":["0","1"],"y":["0","1"]}],"lasso":[]}}',
        { formId: undefined, fragmentId: undefined, fromUser: true }
      )
    })

    it("should process lasso selections correctly", () => {
      const event = {
        selections: [
          { type: "path", xref: "x", yref: "y", path: "M4.0,8.0L4.0,7.8Z" },
        ],
      } as unknown as Plotly.PlotSelectionEvent
      const widgetMgr = getWidgetMgr()

      vi.spyOn(widgetMgr, "setStringValue")

      handleSelection(event, widgetMgr, proto, mockFragmentId)
      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        "plotly_chart",
        '{"selection":{"points":[],"point_indices":[],"box":[],"lasso":[{"xref":"x","yref":"y","x":[4,4],"y":[8,7.8]}]}}',
        { formId: undefined, fragmentId: "testFragment", fromUser: true }
      )
    })

    it("should not rerun if lasso selection is present but has no lasso selection mode", () => {
      const event = {
        selections: [
          { type: "path", xref: "x", yref: "y", path: "M4.0,8.0L4.0,7.8Z" },
        ],
      } as unknown as Plotly.PlotSelectionEvent
      const widgetMgr = getWidgetMgr()

      vi.spyOn(widgetMgr, "setStringValue")

      handleSelection(
        event,
        widgetMgr,
        // @ts-expect-error - spread object is not a PlotlyChartProto
        { ...proto, selectionMode: [] },
        mockFragmentId
      )
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
    })

    it("should not rerun if box selection is present but has no box selection mode", () => {
      const event = {
        selections: [
          {
            type: "rect",
            xref: "x",
            yref: "y",
            x0: "0",
            x1: "1",
            y0: "0",
            y1: "1",
          },
        ],
      } as unknown as Plotly.PlotSelectionEvent
      const widgetMgr = getWidgetMgr()

      vi.spyOn(widgetMgr, "setStringValue")

      handleSelection(
        event,
        widgetMgr,
        // @ts-expect-error - spread object is not a PlotlyChartProto
        { ...proto, selectionMode: [] },
        mockFragmentId
      )
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
    })

    it("should not rerun if the return value is the same", () => {
      const event = {
        points: [],
        selections: [],
      } as unknown as Plotly.PlotSelectionEvent
      const widgetMgr = getWidgetMgr()

      vi.spyOn(widgetMgr, "setStringValue")

      widgetMgr.setStringValue(
        proto.id,
        '{"selection":{"points":[],"point_indices":[],"box":[],"lasso":[]}}',
        { formId: proto.formId, fragmentId: undefined, fromUser: true }
      )

      handleSelection(event, widgetMgr, proto, mockFragmentId)
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    })

    it('should rerun if there is a lasso select and a box select when selection_mode=["box", "lasso"]', () => {
      const boxEvent = {
        points: [
          {
            pointIndex: 0,
            data: { legendgroup: "group2" },
            pointIndices: [0],
            x: 0,
            y: 0,
          },
        ],
        selections: [
          {
            type: "rect",
            xref: "x",
            yref: "y",
            x0: "0",
            x1: "1",
            y0: "0",
            y1: "1",
          },
        ],
      } as unknown as Plotly.PlotSelectionEvent

      const widgetMgr = getWidgetMgr()

      vi.spyOn(widgetMgr, "setStringValue")
      handleSelection(
        boxEvent,
        widgetMgr,
        { ...proto, selectionMode: [1, 2] } as PlotlyChartProto,
        undefined
      )
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(1)

      const lassoEventAndBoxEvent = {
        points: [
          {
            pointIndex: 1,
            data: { legendgroup: "group1" },
            pointIndices: [1],
            x: 1,
            y: 1,
          },
          {
            pointIndex: 0,
            data: { legendgroup: "group2" },
            pointIndices: [0],
            x: 0,
            y: 0,
          },
        ],
        selections: [
          { type: "path", xref: "x", yref: "y", path: "M4.0,8.0L4.0,7Z" },
          {
            type: "rect",
            xref: "x",
            yref: "y",
            x0: "0",
            x1: "1",
            y0: "0",
            y1: "1",
          },
        ],
      } as unknown as Plotly.PlotSelectionEvent

      handleSelection(
        lassoEventAndBoxEvent,
        widgetMgr,
        { ...proto, selectionMode: [1, 2] } as PlotlyChartProto,
        undefined
      )
      expect(widgetMgr.setStringValue).toHaveBeenCalledTimes(2)
      expect(widgetMgr.setStringValue).toHaveBeenLastCalledWith(
        "plotly_chart",
        '{"selection":{"points":[{"point_index":1,"point_indices":[1],"x":1,"y":1,"legendgroup":"group1"},{"point_index":0,"point_indices":[0],"x":0,"y":0,"legendgroup":"group2"}],"point_indices":[1,0],"box":[{"xref":"x","yref":"y","x":["0","1"],"y":["0","1"]}],"lasso":[{"xref":"x","yref":"y","x":[4,4],"y":[8,7]}]}}',
        { formId: undefined, fragmentId: undefined, fromUser: true }
      )
    })
  })

  describe("sendEmptySelection", () => {
    it.each([
      ["no selection has been stored", undefined],
      ["the stored selection is already empty", EMPTY_SELECTION],
    ])("does not commit or rerun when %s", async (_desc, storedSelection) => {
      const sendRerunBackMsg = vi.fn()
      const widgetMgr = new WidgetStateManager({
        sendRerunBackMsg,
        formsDataChanged: vi.fn(),
      })
      const plotlyProto = { id: "plotly_chart" } as PlotlyChartProto
      if (storedSelection !== undefined) {
        storeSelection(widgetMgr, plotlyProto, storedSelection)
      }
      const setStringValueSpy = vi.spyOn(widgetMgr, "setStringValue")

      sendEmptySelection(widgetMgr, plotlyProto, undefined)
      await new Promise(resolve => {
        setTimeout(resolve, 0)
      })

      expect(setStringValueSpy).not.toHaveBeenCalled()
      expect(widgetMgr.getStringValue(plotlyProto)).toBe(storedSelection)
      expect(sendRerunBackMsg).not.toHaveBeenCalled()
    })

    it("sets empty selection state", async () => {
      const sendRerunBackMsg = vi.fn()
      const widgetMgr = new WidgetStateManager({
        sendRerunBackMsg,
        formsDataChanged: vi.fn(),
      })
      const plotlyProto = { id: "plotly_chart" } as PlotlyChartProto
      storeSelection(widgetMgr, plotlyProto)

      sendEmptySelection(widgetMgr, plotlyProto, undefined)

      // Verify state is set correctly
      const newState = widgetMgr.getStringValue(plotlyProto)
      expect(newState).toBe(
        '{"selection":{"points":[],"point_indices":[],"box":[],"lasso":[]}}'
      )

      await waitFor(() => {
        // Verify rerun message is sent with correct widget states
        expect(sendRerunBackMsg).toHaveBeenCalledWith(
          {
            widgets: [
              {
                id: "plotly_chart",
                stringValue:
                  '{"selection":{"points":[],"point_indices":[],"box":[],"lasso":[]}}',
              },
            ],
          },
          undefined,
          undefined,
          undefined
        )
      })
    })

    it("sets empty selection state and sends rerun with fragmentId", async () => {
      const sendRerunBackMsg = vi.fn()
      const widgetMgr = new WidgetStateManager({
        sendRerunBackMsg,
        formsDataChanged: vi.fn(),
      })
      const plotlyProto = { id: "plotly_chart" } as PlotlyChartProto
      const fragmentId = "test-fragment"
      storeSelection(widgetMgr, plotlyProto)

      sendEmptySelection(widgetMgr, plotlyProto, fragmentId)

      // Verify state is set correctly
      const newState = widgetMgr.getStringValue(plotlyProto)
      expect(newState).toBe(
        '{"selection":{"points":[],"point_indices":[],"box":[],"lasso":[]}}'
      )

      // Verify rerun message is sent with correct widget states and fragmentId
      await waitFor(() => {
        expect(sendRerunBackMsg).toHaveBeenCalledWith(
          {
            widgets: [
              {
                id: "plotly_chart",
                stringValue:
                  '{"selection":{"points":[],"point_indices":[],"box":[],"lasso":[]}}',
              },
            ],
          },
          fragmentId,
          undefined,
          undefined
        )
      })
    })
  })

  describe("handleClickEvent", () => {
    const mockFragmentId = "testFragment"
    const proto = {
      id: "plotly_chart",
      selectionMode: [0, 1, 2],
    } as PlotlyChartProto

    it.each([
      ["undefined event", undefined],
      ["event with empty points array", { points: [] }],
      [
        "scatter click that already uses plotly_selected",
        {
          points: [
            { x: 100, y: 200, pointIndex: 1, data: { type: "scatter" } },
          ],
        },
      ],
      [
        "point without a trace type",
        { points: [{ label: "A1", value: 10, pointNumber: 0 }] },
      ],
    ])("should return early for %s", (_desc, event) => {
      const widgetMgr = getWidgetMgr()
      vi.spyOn(widgetMgr, "setStringValue")

      handleClickEvent(
        event as unknown as Plotly.PlotMouseEvent,
        widgetMgr,
        proto,
        mockFragmentId
      )
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
    })

    it("should process treemap/sunburst clicks correctly", () => {
      const event = {
        points: [
          {
            label: "China",
            id: "Asia/China",
            parent: "Asia",
            value: 1318683096,
            currentPath: "/Asia/",
            percentRoot: 0.21,
            percentEntry: 0.21,
            percentParent: 0.35,
            pointNumber: 25,
            curveNumber: 0,
          },
        ],
      } as unknown as Plotly.PlotMouseEvent
      const widgetMgr = getWidgetMgr()
      vi.spyOn(widgetMgr, "setStringValue")

      handleClickEvent(event, widgetMgr, proto, mockFragmentId)

      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        proto.id,
        '{"selection":{"points":[{"label":"China","id":"Asia/China","parent":"Asia","value":1318683096,"current_path":"/Asia/","percent_root":0.21,"percent_entry":0.21,"percent_parent":0.35,"point_number":25,"curve_number":0}],"point_indices":[25],"box":[],"lasso":[]}}',
        { formId: proto.formId, fragmentId: mockFragmentId, fromUser: true }
      )
    })

    it("should handle treemap click with undefined pointNumber", () => {
      const event = {
        points: [
          {
            label: "Root",
            id: "",
            parent: "",
            value: 1000,
          },
        ],
      } as unknown as Plotly.PlotMouseEvent
      const widgetMgr = getWidgetMgr()
      vi.spyOn(widgetMgr, "setStringValue")

      handleClickEvent(event, widgetMgr, proto, mockFragmentId)

      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        proto.id,
        expect.stringContaining('"point_indices":[]'),
        { formId: proto.formId, fragmentId: mockFragmentId, fromUser: true }
      )
    })

    it("should process heatmap clicks with a 2d point_number", () => {
      const event = {
        points: [
          {
            x: 10,
            y: 4,
            z: -0.40317694697317963,
            customdata: "cell-4-10",
            pointNumber: [4, 10],
            curveNumber: 0,
            fullData: { type: "heatmap" },
          },
        ],
      } as unknown as Plotly.PlotMouseEvent
      const widgetMgr = getWidgetMgr()
      vi.spyOn(widgetMgr, "setStringValue")

      handleClickEvent(event, widgetMgr, proto, mockFragmentId)

      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        proto.id,
        '{"selection":{"points":[{"x":10,"y":4,"z":-0.40317694697317963,"customdata":"cell-4-10","point_number":[4,10],"curve_number":0}],"point_indices":[],"box":[],"lasso":[]}}',
        { formId: proto.formId, fragmentId: mockFragmentId, fromUser: true }
      )
    })

    it.each([
      ["plain arrays", [180, 18, 101], [180, 18, 101]],
      [
        "typed arrays from a source-backed image",
        new Uint8ClampedArray([180, 18, 101]),
        new Uint8ClampedArray([180, 18, 101]),
      ],
    ])(
      "should process image clicks with color and z as %s",
      (_desc, color, z) => {
        const event = {
          points: [
            {
              x: 80,
              y: 50,
              z,
              color,
              colormodel: "rgb",
              pointNumber: [50, 80],
              curveNumber: 0,
              fullData: { type: "image" },
            },
          ],
        } as unknown as Plotly.PlotMouseEvent
        const widgetMgr = getWidgetMgr()
        vi.spyOn(widgetMgr, "setStringValue")

        handleClickEvent(event, widgetMgr, proto, mockFragmentId)

        expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
          proto.id,
          '{"selection":{"points":[{"x":80,"y":50,"z":[180,18,101],"color":[180,18,101],"colormodel":"rgb","point_number":[50,80],"curve_number":0}],"point_indices":[],"box":[],"lasso":[]}}',
          { formId: proto.formId, fragmentId: mockFragmentId, fromUser: true }
        )
      }
    )

    it("should process histogram2d clicks with the bin and its samples", () => {
      const event = {
        points: [
          {
            x: 1.5,
            y: 2.5,
            z: 3,
            binNumber: [2, 1],
            pointNumbers: [4, 7, 9],
            pointIndices: [4, 7, 9],
            curveNumber: 0,
            fullData: { type: "histogram2d" },
          },
        ],
      } as unknown as Plotly.PlotMouseEvent
      const widgetMgr = getWidgetMgr()
      vi.spyOn(widgetMgr, "setStringValue")

      handleClickEvent(event, widgetMgr, proto, mockFragmentId)

      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        proto.id,
        '{"selection":{"points":[{"x":1.5,"y":2.5,"z":3,"bin_number":[2,1],"point_numbers":[4,7,9],"curve_number":0}],"point_indices":[4,7,9],"box":[],"lasso":[]}}',
        { formId: proto.formId, fragmentId: mockFragmentId, fromUser: true }
      )
    })

    it.each([
      [
        "labeled node",
        { label: "A1", customdata: "node-a1" },
        '{"label":"A1","value":10,"customdata":"node-a1","point_number":0,"curve_number":0}',
      ],
      [
        "node without a label",
        {},
        '{"value":10,"point_number":0,"curve_number":0}',
      ],
    ])("should process Sankey clicks on a %s", (_desc, extra, expected) => {
      const event = {
        points: [
          {
            ...extra,
            value: 10,
            pointNumber: 0,
            curveNumber: 0,
            trace: { type: "sankey" },
          },
        ],
      } as unknown as Plotly.PlotMouseEvent
      const widgetMgr = getWidgetMgr()
      vi.spyOn(widgetMgr, "setStringValue")

      handleClickEvent(event, widgetMgr, proto, mockFragmentId)

      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        proto.id,
        `{"selection":{"points":[${expected}],"point_indices":[0],"box":[],"lasso":[]}}`,
        { formId: proto.formId, fragmentId: mockFragmentId, fromUser: true }
      )
    })

    it("should process Sankey link clicks with source and target", () => {
      const event = {
        points: [
          {
            value: 8,
            pointNumber: 0,
            curveNumber: 0,
            source: { label: "A1", pointNumber: 0 },
            target: { label: "B1", pointNumber: 2 },
            trace: { type: "sankey" },
          },
        ],
      } as unknown as Plotly.PlotMouseEvent
      const widgetMgr = getWidgetMgr()
      vi.spyOn(widgetMgr, "setStringValue")

      handleClickEvent(event, widgetMgr, proto, mockFragmentId)

      expect(widgetMgr.setStringValue).toHaveBeenCalledWith(
        proto.id,
        '{"selection":{"points":[{"value":8,"point_number":0,"curve_number":0,"source":{"label":"A1","point_number":0},"target":{"label":"B1","point_number":2}}],"point_indices":[0],"box":[],"lasso":[]}}',
        { formId: proto.formId, fragmentId: mockFragmentId, fromUser: true }
      )
    })

    it("should not rerun if selection state is unchanged", () => {
      const event = {
        points: [
          {
            label: "China",
            id: "Asia/China",
            parent: "Asia",
            value: 1318683096,
            currentPath: "/Asia/",
            percentRoot: 0.21,
            percentEntry: 0.21,
            percentParent: 0.35,
            pointNumber: 25,
            curveNumber: 0,
          },
        ],
      } as unknown as Plotly.PlotMouseEvent
      const widgetMgr = getWidgetMgr()
      vi.spyOn(widgetMgr, "setStringValue")

      // Pre-set the state to match what the click would produce
      widgetMgr.setStringValue(
        proto.id,
        '{"selection":{"points":[{"label":"China","id":"Asia/China","parent":"Asia","value":1318683096,"current_path":"/Asia/","percent_root":0.21,"percent_entry":0.21,"percent_parent":0.35,"point_number":25,"curve_number":0}],"point_indices":[25],"box":[],"lasso":[]}}',
        { formId: proto.formId, fragmentId: mockFragmentId, fromUser: true }
      )

      // Clear the mock to only count the handleClickEvent call
      vi.clearAllMocks()

      handleClickEvent(event, widgetMgr, proto, mockFragmentId)

      // Should not call setStringValue again since state is unchanged
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
    })
  })
})
