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

import type { ReactElement } from "react"

import { act, render } from "@testing-library/react"
import { get } from "lodash-es"

import { PlotlyChart as PlotlyChartProto } from "@streamlit/protobuf"

import ThemeProvider from "~lib/components/core/ThemeProvider"
import { ElementFullscreenContext } from "~lib/components/shared/ElementFullscreen/ElementFullscreenContext"
import { getIncreasingGreen } from "~lib/theme/getColors"
import { darkTheme, lightTheme } from "~lib/theme/themeConfigs"
import type { EmotionTheme } from "~lib/theme/types"
import type { Figure, PlotParams } from "~lib/util/reactPlotlyCompat"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import { PlotlyChart } from "./PlotlyChart"

const MockPlot = vi.fn((_props: unknown) => <div />)

vi.mock("react-plotly.js", () => ({
  default: (props: unknown) => MockPlot(props),
}))

vi.mock("~lib/hooks/useCalculatedDimensions", () => ({
  useCalculatedDimensions: () => ({
    height: 450,
    elementRef: { current: null },
  }),
}))

const ELEMENT = new PlotlyChartProto({
  spec: JSON.stringify({
    data: [
      {
        type: "bar",
        name: "a",
        x: [1, 2],
        y: [3, 4],
        marker: { color: "#000001" },
      },
      {
        type: "bar",
        name: "b",
        x: [1, 2],
        y: [5, 6],
        marker: { color: "#000002" },
      },
      {
        type: "candlestick",
        x: [1],
        open: [1],
        high: [2],
        low: [0],
        close: [2],
      },
    ],
    layout: {
      title: { text: "Sales Overview" },
      template: {
        data: {
          candlestick: [{ increasing: { line: { color: "#000032" } } }],
        },
      },
    },
  }),
  config: JSON.stringify({}),
  selectionMode: [],
  id: "theme_chart_id",
  theme: "streamlit",
})

const FULLSCREEN_CONTEXT = {
  expanded: false,
  width: 600,
  height: 500,
  expand: vi.fn(),
  collapse: vi.fn(),
}

function lastPlotProps(): PlotParams {
  return MockPlot.mock.calls.at(-1)?.[0] as PlotParams
}

function lastFigure(): Figure {
  const { data, layout } = lastPlotProps()
  return { data, layout, frames: null }
}

describe("PlotlyChart theme switching", () => {
  let widgetMgr: WidgetStateManager

  const chart = (theme: EmotionTheme): ReactElement => (
    <ThemeProvider theme={theme}>
      <ElementFullscreenContext.Provider value={FULLSCREEN_CONTEXT}>
        <PlotlyChart
          element={ELEMENT}
          widgetMgr={widgetMgr}
          disabled={false}
          width={600}
        />
      </ElementFullscreenContext.Provider>
    </ThemeProvider>
  )

  beforeEach(() => {
    MockPlot.mockClear()
    widgetMgr = new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    })
  })

  it("updates trace and template colors on a light to dark to light round trip", () => {
    const { rerender } = render(chart(lightTheme.emotion))
    const light = lastFigure()
    expect(get(light, "data[0].marker.color")).toBe(
      lightTheme.emotion.colors.chartCategoricalColors[0]
    )
    expect(get(light, "layout.title.text")).toBe("<b>Sales Overview</b>")

    rerender(chart(darkTheme.emotion))
    const dark = lastFigure()

    expect(get(dark, "data[0].marker.color")).toBe(
      darkTheme.emotion.colors.chartCategoricalColors[0]
    )
    expect(get(dark, "data[1].marker.color")).toBe(
      darkTheme.emotion.colors.chartCategoricalColors[1]
    )
    expect(
      get(dark, "layout.template.data.candlestick[0].increasing.line.color")
    ).toBe(getIncreasingGreen(darkTheme.emotion))
    expect(getIncreasingGreen(darkTheme.emotion)).not.toBe(
      getIncreasingGreen(lightTheme.emotion)
    )
    expect(get(dark, "layout.title.text")).toBe("<b>Sales Overview</b>")

    rerender(chart(lightTheme.emotion))
    const lightAgain = lastFigure()

    expect(get(lightAgain, "data[0].marker.color")).toBe(
      lightTheme.emotion.colors.chartCategoricalColors[0]
    )
    expect(
      get(
        lightAgain,
        "layout.template.data.candlestick[0].increasing.line.color"
      )
    ).toBe(getIncreasingGreen(lightTheme.emotion))
    expect(get(lightAgain, "layout.title.text")).toBe("<b>Sales Overview</b>")
  })

  it("preserves zoom and legend visibility when switching themes", () => {
    const { rerender } = render(chart(lightTheme.emotion))

    // Plotly reports the live figure (with user zoom and hidden traces).
    const live = structuredClone(lastFigure())
    live.layout.xaxis = { range: [1.2, 1.8], autorange: false }
    live.data[1] = { ...live.data[1], visible: "legendonly" }
    act(() => {
      lastPlotProps().onUpdate?.(live, document.createElement("div"))
    })

    rerender(chart(darkTheme.emotion))
    const dark = lastFigure()

    expect(dark.layout.xaxis?.range).toEqual([1.2, 1.8])
    expect(get(dark, "data[1].visible")).toBe("legendonly")
    expect(get(dark, "data[1].marker.color")).toBe(
      darkTheme.emotion.colors.chartCategoricalColors[1]
    )
  })

  it("keeps colors that chart controls changed when the theme changes", () => {
    const { rerender } = render(chart(lightTheme.emotion))

    // An `updatemenus` restyle replaced the first trace's themed color.
    const live = structuredClone(lastFigure())
    live.data[0] = {
      ...live.data[0],
      marker: { color: "red" },
    } as Figure["data"][number]
    act(() => {
      lastPlotProps().onUpdate?.(live, document.createElement("div"))
    })

    rerender(chart(darkTheme.emotion))
    const dark = lastFigure()

    expect(get(dark, "data[0].marker.color")).toBe("red")
    expect(get(dark, "data[1].marker.color")).toBe(
      darkTheme.emotion.colors.chartCategoricalColors[1]
    )
  })

  it.each([
    ["the same theme", lightTheme.emotion],
    ["a new theme", darkTheme.emotion],
  ])(
    "keeps colors that chart controls changed when remounting with %s",
    (_name, remountTheme) => {
      const { unmount } = render(chart(lightTheme.emotion))
      const live = structuredClone(lastFigure())
      live.data[0] = {
        ...live.data[0],
        marker: { color: "red" },
      } as Figure["data"][number]
      act(() => {
        lastPlotProps().onUpdate?.(live, document.createElement("div"))
      })
      unmount()

      render(chart(remountTheme))

      expect(get(lastFigure(), "data[0].marker.color")).toBe("red")
      expect(get(lastFigure(), "data[1].marker.color")).toBe(
        remountTheme.colors.chartCategoricalColors[1]
      )
    }
  )

  it("recolors a figure restored from element state on remount", () => {
    const { unmount } = render(chart(lightTheme.emotion))
    act(() => {
      lastPlotProps().onUpdate?.(lastFigure(), document.createElement("div"))
    })
    unmount()

    const firstRemountCall = MockPlot.mock.calls.length
    render(chart(darkTheme.emotion))
    // The first render after remount already uses the new theme colors.
    const firstProps = MockPlot.mock.calls[firstRemountCall][0] as PlotParams
    expect(get(firstProps, "data[0].marker.color")).toBe(
      darkTheme.emotion.colors.chartCategoricalColors[0]
    )
    expect(get(lastFigure(), "data[0].marker.color")).toBe(
      darkTheme.emotion.colors.chartCategoricalColors[0]
    )
  })
})
