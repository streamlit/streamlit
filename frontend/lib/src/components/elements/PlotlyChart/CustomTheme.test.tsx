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

import { transparentize } from "color2k"
import { get } from "lodash-es"
import { getLogger } from "loglevel"
import { vi } from "vitest"

import { mockTheme } from "~lib/mocks/mockTheme"
import {
  createEmotionColors,
  getDecreasingRed,
  getIncreasingGreen,
} from "~lib/theme/getColors"
import { darkTheme, lightTheme } from "~lib/theme/themeConfigs"
import type { Figure as PlotlyFigureType } from "~lib/util/reactPlotlyCompat"

import {
  applyStreamlitTheme,
  applyStreamlitThemeTemplateLayout,
  findTemporaryColorLocations,
  replaceTemporaryColors,
} from "./CustomTheme"
import { applyTheming } from "./utils"

const theme = mockTheme.emotion

describe("PlotlyChart CustomTheme", () => {
  describe("applyStreamlitThemeTemplateLayout", () => {
    it("applies streamlit theme to layout", () => {
      const layout = {}
      applyStreamlitThemeTemplateLayout(layout, theme)

      expect(layout).toEqual(
        expect.objectContaining({
          font: expect.objectContaining({
            color: expect.any(String),
            family: theme.genericFonts.bodyFont,
          }),
          paper_bgcolor: theme.colors.bgColor,
          plot_bgcolor: theme.colors.bgColor,
          xaxis: expect.objectContaining({
            showgrid: false,
            zeroline: false,
            automargin: true,
          }),
          yaxis: expect.objectContaining({
            automargin: true,
            ticklabelposition: "outside",
          }),
        })
      )
    })

    it("derives text and line colors from the theme text color", () => {
      const customTextTheme = {
        ...theme,
        colors: createEmotionColors({ ...theme.colors, bodyText: "#D6246E" }),
      }
      const layout = {}
      applyStreamlitThemeTemplateLayout(layout, customTextTheme)

      const fadedText70 = transparentize("#D6246E", 0.3)
      expect(layout).toMatchObject({
        font: { color: fadedText70 },
        legend: { font: { color: "#D6246E" } },
        yaxis: {
          tickfont: { color: fadedText70 },
          gridcolor: transparentize("#D6246E", 0.9),
        },
        xaxis: { title: { font: { color: fadedText70 } } },
        coloraxis: { colorbar: { tickfont: { color: fadedText70 } } },
      })
    })
  })

  describe("replaceTemporaryColors", () => {
    it("replaces categorical colors for streamlit theme", () => {
      // #000001 is CATEGORY_0
      const spec = JSON.stringify({ color: "#000001" })
      const result = replaceTemporaryColors(spec, theme, "streamlit")

      expect(result).toContain(theme.colors.chartCategoricalColors[0])
      expect(result).not.toContain("#000001")
    })

    it("cycles a short categorical palette instead of writing undefined", () => {
      const shortPaletteTheme = {
        ...theme,
        colors: {
          ...theme.colors,
          chartCategoricalColors: ["#aa0000", "#00aa00"],
        },
      }
      // Mirror the ten colorway placeholders (#000001 to #000010) in
      // streamlit_plotly_theme.py.
      const colorway = Array.from(
        { length: 10 },
        (_, index) => `#0000${String(index + 1).padStart(2, "0")}`
      )
      // Plotly Express sets placeholders on traces, so cover those too.
      const spec = JSON.stringify({
        data: [{ marker: { color: "#000003" } }],
        layout: { template: { layout: { colorway } } },
      })
      const result = replaceTemporaryColors(
        spec,
        shortPaletteTheme,
        "streamlit"
      )

      const figure = JSON.parse(result)
      expect(figure.layout.template.layout.colorway).toEqual(
        Array.from({ length: 5 }, () => ["#aa0000", "#00aa00"]).flat()
      )
      expect(figure.data[0].marker.color).toBe("#aa0000")
    })

    it("replaces categorical colors for default theme", () => {
      const spec = JSON.stringify({ color: "#000001" })
      const result = replaceTemporaryColors(spec, theme, "default")

      // Default plotly color for CATEGORY_0 is #636efa
      expect(result).toContain("#636efa")
      expect(result).not.toContain("#000001")
    })

    it("replaces sequential colors", () => {
      // #000011 is SEQUENTIAL_0
      const spec = JSON.stringify({ color: "#000011" })
      const result = replaceTemporaryColors(spec, theme, "streamlit")

      expect(result).toContain(theme.colors.chartSequentialColors[0])
      expect(result).not.toContain("#000011")
    })

    it("replaces diverging colors", () => {
      // #000021 is DIVERGING_0
      const spec = JSON.stringify({ color: "#000021" })
      const result = replaceTemporaryColors(spec, theme, "streamlit")

      // We check if it replaced it with *something* different than the placeholder
      expect(result).not.toContain("#000021")
    })

    it("maps rising and falling placeholders to the theme's green and red", () => {
      // #000032 is INCREASING and #000033 is DECREASING.
      const spec = JSON.stringify({
        increasing: { line: { color: "#000032" } },
        decreasing: { line: { color: "#000033" } },
      })
      const customColorsTheme = {
        ...theme,
        colors: {
          ...theme.colors,
          greenColor: "#1a7f37",
          redColor: "#cf222e",
        },
      }
      const result = JSON.parse(
        replaceTemporaryColors(spec, customColorsTheme, "streamlit")
      )

      expect(result.increasing.line.color).toBe("#1a7f37")
      expect(result.decreasing.line.color).toBe("#cf222e")
    })

    it("maps text placeholders to theme text colors", () => {
      const spec = JSON.stringify({
        sankey: { textfont: { color: "#000036" } },
        cells: { font: { color: "#000037" } },
      })
      const result = JSON.parse(
        replaceTemporaryColors(spec, theme, "streamlit")
      )

      expect(result.sankey.textfont.color).toBe(theme.colors.fadedText70)
      expect(result.cells.font.color).toBe(theme.colors.bodyText)
    })

    it("maps graph-object placeholders to Plotly defaults when theme is empty", () => {
      // A dark app theme must not leak into theme=None placeholders; they should
      // resolve to Plotly defaults that stay readable on white paper:
      // - #000036 FADED_TEXT_70 (Sankey text, table headers, waterfall connectors) -> #2a3f5f
      // - #000038 BG_COLOR (table cells) -> #EBF0F8
      // - #000034 TOTAL (waterfall totals) -> #4499FF
      const darkAppTheme = {
        ...theme,
        colors: {
          ...theme.colors,
          bgColor: "#0e1117",
          bodyText: "#fafafa",
        },
      }
      const spec = JSON.stringify({
        textfont: { color: "#000036" },
        cells: { fill: { color: "#000038" } },
        totals: { marker: { color: "#000034" } },
      })
      const result = replaceTemporaryColors(spec, darkAppTheme, "")

      expect(result).toContain("#2a3f5f")
      expect(result).toContain("#EBF0F8")
      expect(result).toContain("#4499FF")
      expect(result).not.toContain("#000036")
      expect(result).not.toContain("#000038")
      expect(result).not.toContain("#000034")
      expect(result).not.toContain("#fafafa")
      expect(result).not.toContain("#0e1117")
    })
  })

  describe("applyStreamlitTheme", () => {
    it("applies theme to layout template and bolds title", () => {
      const spec = {
        layout: {
          title: {
            text: "My Chart",
          },
          template: {
            layout: {},
          },
        },
      }

      applyStreamlitTheme(spec, theme)

      expect(spec.layout.title.text).toBe("<b>My Chart</b>")
      // Verify that template.layout was modified with theme properties
      expect(spec.layout.template.layout).toHaveProperty("paper_bgcolor")
    })

    it("bolds layout.title when it is a plain string", () => {
      const spec: Record<string, unknown> = {
        layout: {
          title: "My Chart",
          template: {
            layout: {},
          },
        },
      }

      applyStreamlitTheme(spec, theme)

      expect((spec.layout as { title: { text: string } }).title.text).toBe(
        "<b>My Chart</b>"
      )
    })

    it("does not nest <b> when applyStreamlitTheme runs again", () => {
      const spec = {
        layout: {
          title: { text: "My Chart" },
          template: { layout: {} },
        },
      }

      applyStreamlitTheme(spec, theme)
      applyStreamlitTheme(spec, theme)
      applyStreamlitTheme(spec, theme)

      expect(spec.layout.title.text).toBe("<b>My Chart</b>")
    })

    it("leaves an already-bold title unchanged", () => {
      const spec = {
        layout: {
          title: { text: "<b>Already Bold</b>" },
          template: { layout: {} },
        },
      }

      applyStreamlitTheme(spec, theme)

      expect(spec.layout.title.text).toBe("<b>Already Bold</b>")
    })

    it("wraps titles that have separate bold sections", () => {
      const spec = {
        layout: {
          title: { text: "<b>First</b> middle <b>Last</b>" },
          template: { layout: {} },
        },
      }

      applyStreamlitTheme(spec, theme)
      expect(spec.layout.title.text).toBe(
        "<b><b>First</b> middle <b>Last</b></b>"
      )

      applyStreamlitTheme(spec, theme)
      expect(spec.layout.title.text).toBe(
        "<b><b>First</b> middle <b>Last</b></b>"
      )
    })

    it("does not nest <b> around an attributed bold title", () => {
      const spec = {
        layout: {
          title: { text: '<b style="color:red">Attributed</b>' },
          template: { layout: {} },
        },
      }

      applyStreamlitTheme(spec, theme)
      applyStreamlitTheme(spec, theme)

      expect(spec.layout.title.text).toBe(
        '<b style="color:red">Attributed</b>'
      )
    })

    it("creates a template when missing so Streamlit colors still apply", () => {
      const errorSpy = vi
        .spyOn(getLogger("PlotlyChart:CustomTheme"), "error")
        .mockImplementation(() => {})
      const spec: Record<string, unknown> = {
        layout: {
          title: { text: "My Chart" },
          // missing template — raw figure JSON / plotly.js v4 defaults
        },
      }

      expect(() => applyStreamlitTheme(spec, theme)).not.toThrow()
      const layout = spec.layout as {
        title: { text: string }
        template: { layout: { paper_bgcolor: string; plot_bgcolor: string } }
      }
      expect(layout.title.text).toBe("<b>My Chart</b>")
      expect(layout.template.layout.paper_bgcolor).toBe(theme.colors.bgColor)
      expect(layout.template.layout.plot_bgcolor).toBe(theme.colors.bgColor)
      expect(errorSpy).not.toHaveBeenCalled()

      errorSpy.mockRestore()
    })

    it("replaces a named string template with Streamlit layout colors", () => {
      const spec: Record<string, unknown> = {
        layout: {
          template: "plotly",
        },
      }

      applyStreamlitTheme(spec, theme)

      const layout = spec.layout as {
        template: { layout: { paper_bgcolor: string } }
      }
      expect(layout.template.layout.paper_bgcolor).toBe(theme.colors.bgColor)
    })

    it("creates layout and template when both are missing", () => {
      const spec: Record<string, unknown> = {}

      applyStreamlitTheme(spec, theme)

      const layout = spec.layout as {
        template: { layout: { paper_bgcolor: string } }
      }
      expect(layout.template.layout.paper_bgcolor).toBe(theme.colors.bgColor)
    })

    it("scrubs sankey template textfont.color when user set layout.font.color", () => {
      // Reproduces https://github.com/streamlit/streamlit/issues/11031:
      // fig.update_layout(font=dict(color="red")) must survive the Streamlit
      // theme merge and win over Sankey's template `textfont.color` default.
      // The realistic template shape only injects `textfont.color` (no
      // `.family`) — see `streamlit_plotly_theme.py`.
      const spec = {
        layout: {
          font: { family: "Times New Roman", color: "red", size: 18 },
          template: {
            layout: {},
            data: {
              sankey: [{ textfont: { color: theme.colors.fadedText70 } }],
            },
          },
        },
      }

      applyStreamlitTheme(spec, theme)

      // User's layout.font is untouched.
      expect(spec.layout.font).toEqual({
        family: "Times New Roman",
        color: "red",
        size: 18,
      })
      // The shadowing Streamlit default is removed so the user's color wins.
      expect(spec.layout.template.data.sankey[0].textfont).not.toHaveProperty(
        "color"
      )
    })

    it("scrubs icicle template textfont.color when user set layout.font.color", () => {
      const spec = {
        layout: {
          font: { color: "red" },
          template: {
            layout: {},
            data: {
              icicle: [{ textfont: { color: "white" } }],
            },
          },
        },
      }

      applyStreamlitTheme(spec, theme)

      expect(spec.layout.template.data.icicle[0].textfont).not.toHaveProperty(
        "color"
      )
    })

    it("leaves template textfont alone when user did not set font", () => {
      const spec = {
        layout: {
          template: {
            layout: {},
            data: {
              sankey: [{ textfont: { color: theme.colors.fadedText70 } }],
            },
          },
        },
      }

      applyStreamlitTheme(spec, theme)

      // Without a user-provided layout.font, the theme's Sankey textfont color
      // must still be respected so charts pick up the Streamlit theme colors.
      expect(spec.layout.template.data.sankey[0].textfont.color).toBe(
        theme.colors.fadedText70
      )
    })

    it("does not scrub template textfont when only layout.font.family is set", () => {
      // Streamlit does not inject `textfont.family` on any trace type, so
      // `layout.font.family` inherits via Plotly's normal cascade; the
      // frontend does not need to touch the template.
      const sankeyColor = theme.colors.fadedText70
      const spec = {
        layout: {
          font: { family: "Times New Roman" },
          template: {
            layout: {},
            data: {
              sankey: [{ textfont: { color: sankeyColor } }],
            },
          },
        },
      }

      applyStreamlitTheme(spec, theme)

      expect(spec.layout.template.data.sankey[0].textfont.color).toBe(
        sankeyColor
      )
    })

    it("preserves user-owned custom sankey template textfont.color under theme=streamlit", () => {
      // A user-supplied custom Plotly template may define its own `sankey`
      // trace with a `textfont.color` that differs from Streamlit's injected
      // default. In that case the user's color must win — matching Plotly's
      // standard template precedence and `fig.show()`. Only Streamlit's own
      // injected default (theme.colors.fadedText70) is scrubbed.
      const spec = {
        layout: {
          font: { color: "red" },
          template: {
            layout: {},
            data: {
              sankey: [
                { textfont: { color: "#ABCDEF", family: "CustomFam" } },
              ],
            },
          },
        },
      }

      applyStreamlitTheme(spec, theme)

      // Custom textfont is preserved verbatim.
      expect(spec.layout.template.data.sankey[0].textfont).toEqual({
        color: "#ABCDEF",
        family: "CustomFam",
      })
    })

    it("preserves user-owned custom icicle template textfont.color under theme=streamlit", () => {
      const spec = {
        layout: {
          font: { color: "red" },
          template: {
            layout: {},
            data: {
              icicle: [{ textfont: { color: "#123456" } }],
            },
          },
        },
      }

      applyStreamlitTheme(spec, theme)

      expect(spec.layout.template.data.icicle[0].textfont).toEqual({
        color: "#123456",
      })
    })

    it("preserves textfont on non-Streamlit-owned custom template traces", () => {
      // Trace types outside the Streamlit-owned set (scatter, bar, ...) must
      // always have their custom `textfont` preserved, even when the user
      // sets `layout.font`.
      const spec = {
        layout: {
          font: { family: "Times New Roman", color: "red" },
          template: {
            layout: {},
            data: {
              scatter: [
                { textfont: { family: "CustomFamily", color: "CustomColor" } },
              ],
              bar: [
                { textfont: { family: "CustomFamily", color: "CustomColor" } },
              ],
              // Streamlit-owned trace with the injected default color — this
              // one should still be scrubbed.
              sankey: [{ textfont: { color: theme.colors.fadedText70 } }],
            },
          },
        },
      }

      applyStreamlitTheme(spec, theme)

      expect(spec.layout.template.data.scatter[0].textfont).toEqual({
        family: "CustomFamily",
        color: "CustomColor",
      })
      expect(spec.layout.template.data.bar[0].textfont).toEqual({
        family: "CustomFamily",
        color: "CustomColor",
      })
      expect(spec.layout.template.data.sankey[0].textfont).not.toHaveProperty(
        "color"
      )
    })
  })

  describe("applyTheming with theme=None", () => {
    const themeWithLightText = {
      ...theme,
      colors: {
        ...theme.colors,
        bodyText: "#fafafa",
      },
    }

    it("leaves unset font and backgrounds unset", () => {
      const figure = {
        data: [{}],
        layout: {},
        frames: [],
      }

      const result = applyTheming(figure, "", themeWithLightText)
      const layout = result.layout as Record<string, unknown>

      expect(layout.font).toBeUndefined()
      expect(layout.paper_bgcolor).toBeUndefined()
      expect(layout.plot_bgcolor).toBeUndefined()
    })

    it("preserves explicit layout font and backgrounds", () => {
      const figure = {
        data: [{}],
        layout: {
          font: { color: "#111111", family: "Courier" },
          paper_bgcolor: "white",
          plot_bgcolor: "white",
        },
        frames: [],
      }

      const result = applyTheming(figure, "", themeWithLightText)
      const layout = result.layout as Record<string, unknown>
      const font = layout.font as Record<string, unknown>

      expect(font).toEqual({ color: "#111111", family: "Courier" })
      expect(layout.paper_bgcolor).toBe("white")
      expect(layout.plot_bgcolor).toBe("white")
    })
  })

  describe("temporary color locations", () => {
    const lightEmotion = lightTheme.emotion
    const darkEmotion = darkTheme.emotion

    const createSpec = (): PlotlyFigureType =>
      ({
        data: [
          { type: "bar", name: "a", marker: { color: "#000001" } },
          { type: "bar", name: "b", marker: { color: "#000002" } },
          {
            type: "scatter",
            marker: {
              colorscale: [
                [0, "#000011"],
                [1, "#000020"],
              ],
            },
          },
        ],
        layout: {
          xaxis: { title: { text: "#000001 is not a color here" } },
          template: {
            data: {
              candlestick: [
                {
                  increasing: { line: { color: "#000032" } },
                  decreasing: { line: { color: "#000033" } },
                },
              ],
            },
            layout: { colorway: ["#000001", "#000002", "#123456"] },
          },
        },
        frames: null,
      }) as unknown as PlotlyFigureType

    it("records the path and original value of each stand-in color", () => {
      const locations = findTemporaryColorLocations(createSpec())

      expect(locations).toEqual([
        { path: ["data", 0, "marker", "color"], originalValue: "#000001" },
        { path: ["data", 1, "marker", "color"], originalValue: "#000002" },
        {
          path: ["data", 2, "marker", "colorscale", 0, 1],
          originalValue: "#000011",
        },
        {
          path: ["data", 2, "marker", "colorscale", 1, 1],
          originalValue: "#000020",
        },
        {
          path: ["layout", "xaxis", "title", "text"],
          originalValue: "#000001 is not a color here",
        },
        {
          path: [
            "layout",
            "template",
            "data",
            "candlestick",
            0,
            "increasing",
            "line",
            "color",
          ],
          originalValue: "#000032",
        },
        {
          path: [
            "layout",
            "template",
            "data",
            "candlestick",
            0,
            "decreasing",
            "line",
            "color",
          ],
          originalValue: "#000033",
        },
        {
          path: ["layout", "template", "layout", "colorway", 0],
          originalValue: "#000001",
        },
        {
          path: ["layout", "template", "layout", "colorway", 1],
          originalValue: "#000002",
        },
      ])
    })

    it("ignores colors outside the stand-in range", () => {
      expect(
        findTemporaryColorLocations({ a: "#000000", b: "#000041", c: 1 })
      ).toEqual([])
    })

    it("recolors a themed figure for a new theme without touching user state", () => {
      const spec = createSpec()
      const locations = findTemporaryColorLocations(spec)
      const lightFigure = applyTheming(spec, "streamlit", lightEmotion)

      // Simulate user interaction recorded in Plotly's live figure.
      const liveFigure = structuredClone(lightFigure) as unknown as {
        data: Array<Record<string, unknown>>
        layout: Record<string, unknown>
      }
      liveFigure.data[0].selectedpoints = [1, 3]
      liveFigure.data[1].visible = "legendonly"
      liveFigure.layout.xaxis = {
        ...(liveFigure.layout.xaxis as object),
        range: [2, 5],
        autorange: false,
      }
      liveFigure.layout.selections = [{ type: "rect", x0: 1, x1: 2 }]

      const darkFigure = applyTheming(
        liveFigure as unknown as PlotlyFigureType,
        "streamlit",
        darkEmotion,
        locations,
        lightEmotion
      )

      const lightCategorical = lightEmotion.colors.chartCategoricalColors
      const darkCategorical = darkEmotion.colors.chartCategoricalColors
      expect(lightCategorical[0]).not.toBe(darkCategorical[0])
      expect(get(darkFigure, "data[0].marker.color")).toBe(darkCategorical[0])
      expect(get(darkFigure, "data[1].marker.color")).toBe(darkCategorical[1])
      expect(get(darkFigure, "data[2].marker.colorscale[0][1]")).toBe(
        darkEmotion.colors.chartSequentialColors[0]
      )
      const template = darkFigure.layout.template
      expect(get(template, "data.candlestick[0].increasing.line.color")).toBe(
        getIncreasingGreen(darkEmotion)
      )
      expect(get(template, "data.candlestick[0].decreasing.line.color")).toBe(
        getDecreasingRed(darkEmotion)
      )
      expect(get(template, "layout.colorway")).toEqual([
        darkCategorical[0],
        darkCategorical[1],
        "#123456",
      ])
      expect(get(template, "layout.paper_bgcolor")).toBe(
        darkEmotion.colors.bgColor
      )

      // User interaction state is untouched.
      expect(get(darkFigure, "data[0].selectedpoints")).toEqual([1, 3])
      expect(get(darkFigure, "data[1].visible")).toBe("legendonly")
      expect(darkFigure.layout.xaxis?.range).toEqual([2, 5])
      expect(darkFigure.layout.xaxis?.autorange).toBe(false)
      expect(darkFigure.layout.selections).toEqual([
        { type: "rect", x0: 1, x1: 2 },
      ])
    })

    it("keeps values that chart controls changed since the previous theme", () => {
      const spec = createSpec()
      const locations = findTemporaryColorLocations(spec)
      const liveFigure = applyTheming(spec, "streamlit", lightEmotion)
      liveFigure.data[0] = {
        ...liveFigure.data[0],
        marker: { color: [1, 2, 3] },
      } as PlotlyFigureType["data"][number]

      const darkFigure = applyTheming(
        liveFigure,
        "streamlit",
        darkEmotion,
        locations,
        lightEmotion
      )

      expect(get(darkFigure, "data[0].marker.color")).toEqual([1, 2, 3])
      expect(get(darkFigure, "data[1].marker.color")).toBe(
        darkEmotion.colors.chartCategoricalColors[1]
      )
    })

    it("skips locations that no longer exist in the live figure", () => {
      const spec = createSpec()
      const locations = findTemporaryColorLocations(spec)
      const liveFigure = applyTheming(spec, "streamlit", lightEmotion)
      liveFigure.data = liveFigure.data.slice(0, 1)

      const darkFigure = applyTheming(
        liveFigure,
        "streamlit",
        darkEmotion,
        locations
      )

      expect(darkFigure.data).toHaveLength(1)
      expect(get(darkFigure, "data[0].marker.color")).toBe(
        darkEmotion.colors.chartCategoricalColors[0]
      )
    })

    it("keeps Plotly default colors with theme=None", () => {
      const spec = createSpec()
      const locations = findTemporaryColorLocations(spec)
      const lightFigure = applyTheming(spec, "", lightEmotion)

      const darkFigure = applyTheming(lightFigure, "", darkEmotion, locations)

      expect(get(darkFigure, "data[0].marker.color")).toBe("#636efa")
      expect(darkFigure).toEqual(lightFigure)
    })
  })
})
