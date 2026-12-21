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

import { getContrast, parseToRgba, transparentize } from "color2k"
import * as echarts from "echarts"
import type { EChartsOption, EChartsType } from "echarts"

import { mockTheme } from "~lib/mocks/mockTheme"
import {
  createEmotionColors,
  getDecreasingRed,
  getIncreasingGreen,
} from "~lib/theme/getColors"
import { darkTheme, lightTheme } from "~lib/theme/themeConfigs"
import { convertRemToPx } from "~lib/theme/utils"

import {
  applyAltToOption,
  applyStreamlitOptionDefaults,
  buildStreamlitEChartsTheme,
  type EChartsOptionObject,
  formatEChartsTooltipValue,
  insideDataZoomCapturesWheel,
  insideDataZoomConsumesWheelEvent,
  insideDataZoomWheelSkipsSettle,
  optionHasWheelRoam,
  STREAMLIT_THEME,
  themeRadiusToPx,
  usesDivergingColorScale,
  wheelRoamSkipsSettle,
  withDefaultSeriesCursor,
} from "./CustomTheme"

const theme = mockTheme.emotion
const gridLeft = convertRemToPx(theme.spacing.sm)
const gridRight = convertRemToPx(theme.spacing.twoXL)
const gridTop = convertRemToPx(theme.spacing.lg)
const gridBottom = convertRemToPx(theme.spacing.sm)
const controlBand = convertRemToPx(theme.spacing.threeXL)
const controlGap = convertRemToPx(theme.spacing.xs)
const controlEdge = convertRemToPx(theme.spacing.sm)
const legendBelowTitle =
  convertRemToPx(theme.spacing.lg) +
  convertRemToPx(theme.fontSizes.sm) +
  convertRemToPx(theme.spacing.lg)
const legendRow =
  convertRemToPx(theme.spacing.twoXL) + convertRemToPx(theme.spacing.twoXS)

describe("buildStreamlitEChartsTheme", () => {
  it("maps the Emotion palette, fonts, and dark mode", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    expect(echartsTheme.color).toEqual([
      ...theme.colors.chartCategoricalColors,
    ])
    expect(echartsTheme.backgroundColor).toBe("transparent")
    expect(echartsTheme.darkMode).toBe(false)

    const textStyle = echartsTheme.textStyle as Record<string, unknown>
    expect(textStyle.fontFamily).toBe(theme.genericFonts.bodyFont)
    expect(textStyle.color).toBe(theme.colors.fadedText70)
  })

  it("derives axis text and line colors from the theme text color", () => {
    const customTextTheme = {
      ...theme,
      colors: createEmotionColors({ ...theme.colors, bodyText: "#D6246E" }),
    }
    const echartsTheme = buildStreamlitEChartsTheme(customTextTheme)

    const fadedText70 = transparentize("#D6246E", 0.3)
    expect(echartsTheme.categoryAxis).toMatchObject({
      axisLabel: { color: fadedText70 },
      nameTextStyle: { color: fadedText70 },
      axisLine: { lineStyle: { color: transparentize("#D6246E", 0.9) } },
    })
  })

  it("themes title, tooltip, legend, and axes", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    const title = echartsTheme.title as Record<string, unknown>
    const titleText = title.textStyle as Record<string, unknown>
    expect(titleText.fontFamily).toBe(theme.genericFonts.headingFont)
    expect(titleText.color).toBe(theme.colors.headingColor)
    expect(titleText.fontSize).toBe(convertRemToPx(theme.fontSizes.sm))
    expect(titleText.fontWeight).toBe("normal")
    expect(title.padding).toEqual([0, 0, convertRemToPx(theme.spacing.lg), 0])

    const tooltip = echartsTheme.tooltip as Record<string, unknown>
    // Same 95% opaque background and corner radius as Vega-Lite's
    // `#vg-tooltip-element`.
    expect(tooltip.backgroundColor).toBe(
      transparentize(theme.colors.bgColor, 0.05)
    )
    expect(tooltip.borderColor).toBe(theme.colors.borderColor)
    expect(tooltip.borderRadius).toBe(convertRemToPx(theme.radii.default))
    const tooltipText = tooltip.textStyle as Record<string, unknown>
    expect(tooltipText.fontFamily).toBe(theme.genericFonts.bodyFont)
    expect(tooltipText.fontSize).toBe(convertRemToPx(theme.fontSizes.twoSm))
    // ECharts paints tooltip values at weight 900 when fontWeight is unset.
    expect(tooltipText.fontWeight).toBe(theme.fontWeights.normal)
    expect(tooltip.valueFormatter).toBe(formatEChartsTooltipValue)
    expect(tooltip.formatter).toBeUndefined()

    const categoryAxis = echartsTheme.categoryAxis as Record<
      string,
      Record<string, unknown>
    >
    const axisLabel = categoryAxis.axisLabel
    expect(axisLabel.color).toBe(theme.colors.fadedText70)
    expect(axisLabel.margin).toBe(convertRemToPx(theme.spacing.sm))
    expect(axisLabel.textBorderColor).toBe(theme.colors.bgColor)
    expect(axisLabel.textBorderWidth).toBe(2)
  })

  it("dims toggled-off legend entries and the inactive page arrow", () => {
    const { colors } = darkTheme.emotion
    const legend = buildStreamlitEChartsTheme(darkTheme.emotion).legend as {
      textStyle: { color: string }
      inactiveColor: string
      lineStyle: { inactiveColor: string }
      pageIconColor: string
      pageIconInactiveColor: string
    }

    // ECharts' fixed light gray barely differs from an active dark-mode label.
    expect(legend.inactiveColor).toBe(colors.fadedText20)
    expect(legend.inactiveColor).not.toBe(legend.textStyle.color)
    expect(legend.lineStyle.inactiveColor).toBe(colors.fadedText20)
    // The active page arrow must stand out from the disabled one.
    expect(legend.pageIconColor).toBe(legend.textStyle.color)
    expect(legend.pageIconInactiveColor).toBe(colors.fadedText20)
  })

  it.each([
    ["sequential", undefined, theme.colors.chartSequentialColors],
    [
      "diverging",
      { divergingColorScale: true },
      theme.colors.chartDivergingColors,
    ],
  ] as const)(
    "seeds the default visualMap color scale from the %s palette",
    (_name, themeOptions, palette) => {
      const echartsTheme = buildStreamlitEChartsTheme(theme, themeOptions)

      expect(echartsTheme.gradientColor).toEqual([...palette])
      // Must NOT happen: the theme sets an inRange, which ECharts would merge
      // into every visualMap, including size-only ones.
      expect(echartsTheme.visualMap).not.toHaveProperty("inRange")
    }
  )

  it("themes the non-cartesian axes (polar, parallel, single)", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    // Polar and single axes reuse the shared cartesian axis defaults.
    expect(echartsTheme.angleAxis).toBe(echartsTheme.categoryAxis)
    expect(echartsTheme.radiusAxis).toBe(echartsTheme.categoryAxis)
    expect(echartsTheme.singleAxis).toBe(echartsTheme.categoryAxis)

    // Parallel axes also theme the axis name text.
    const parallelAxis = echartsTheme.parallelAxis as Record<
      string,
      Record<string, unknown>
    >
    expect(parallelAxis.axisLabel.color).toBe(theme.colors.fadedText70)
    expect(parallelAxis.nameTextStyle.color).toBe(theme.colors.fadedText70)
  })

  it("themes the radar coordinate (rings, spokes, and names)", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    const radar = echartsTheme.radar as {
      splitLine: { lineStyle: { color: string } }
      axisLine: { lineStyle: { color: string } }
      splitArea: { areaStyle: { color: string[] } }
      axisName: { color: string }
    }
    expect(radar.splitLine.lineStyle.color).toBe(theme.colors.fadedText05)
    expect(radar.axisLine.lineStyle.color).toBe(theme.colors.fadedText05)
    // Split-area rings are a faint but visible pair (non-zero alpha).
    expect(radar.splitArea.areaStyle.color).toEqual([
      transparentize(theme.colors.bodyText, 0.97),
      transparentize(theme.colors.bodyText, 0.93),
    ])
    expect(
      radar.splitArea.areaStyle.color.map(c => parseToRgba(c)[3])
    ).toEqual([0.03, 0.07])
    // Indicator names use the faded secondary text color.
    expect(radar.axisName.color).toBe(theme.colors.fadedText70)
  })

  it.each([
    // The light ramp runs from near-white to dark blue, so its light end goes.
    ["light", lightTheme.emotion, 6],
    // The dark ramp runs from dark blue to near-white, so its dark end goes.
    ["dark", darkTheme.emotion, 2],
  ] as const)(
    "seeds %s sankey nodes from the sequential palette entries that contrast with the background",
    (_name, emotionTheme, droppedEntries) => {
      const { colors } = emotionTheme
      const echartsTheme = buildStreamlitEChartsTheme(emotionTheme)

      const sankey = echartsTheme.sankey as {
        color: string[]
        lineStyle: Record<string, unknown>
      }
      expect(sankey.color).toEqual(
        colors.chartSequentialColors.slice(droppedEntries)
      )
      for (const color of sankey.color) {
        expect(getContrast(color, colors.bgColor)).toBeGreaterThanOrEqual(3)
      }
      // Must NOT happen: the visualMap scale loses its low end too.
      expect(echartsTheme.gradientColor).toEqual([
        ...colors.chartSequentialColors,
      ])
      expect(sankey.lineStyle.color).toBe(colors.fadedText70)
    }
  )

  it.each([
    [
      "keeps the two highest-contrast entries when only one passes",
      lightTheme.emotion,
      ["#fff7ec", "#fee8c8", "#fdd49e", "#fdbb84", "#fc8d59", "#e34a33"],
      ["#fc8d59", "#e34a33"],
    ],
    [
      "keeps the two highest-contrast entries when none passes",
      lightTheme.emotion,
      ["#f7fbff", "#deebf7", "#c6dbef", "#9ecae1", "#6baed6"],
      ["#9ecae1", "#6baed6"],
    ],
    [
      "drops the dark end of a ramp on a dark background",
      darkTheme.emotion,
      ["#08306b", "#08519c", "#2171b5", "#4292c6", "#6baed6", "#9ecae1"],
      ["#2171b5", "#4292c6", "#6baed6", "#9ecae1"],
    ],
    [
      "keeps a ramp it can't parse as configured",
      lightTheme.emotion,
      ["#f7fbff", "color-mix(in srgb, #f7fbff, #08306b)", "#08306b"],
      ["#f7fbff", "color-mix(in srgb, #f7fbff, #08306b)", "#08306b"],
    ],
  ] as const)(
    "sankey contrast floor %s",
    (_name, emotionTheme, sequential, expected) => {
      const customTheme = {
        ...emotionTheme,
        colors: {
          ...emotionTheme.colors,
          chartSequentialColors: [...sequential],
        },
      }

      const sankey = buildStreamlitEChartsTheme(customTheme).sankey as {
        color: string[]
      }
      expect(sankey.color).toEqual(expected)
    }
  )

  it.each([
    ["Light", lightTheme.emotion, false, 0.2],
    ["Dark", darkTheme.emotion, true, 0.35],
  ] as const)(
    "sets darkMode and sankey opacity for the %s theme",
    (_name, emotionTheme, darkMode, sankeyOpacity) => {
      const echartsTheme = buildStreamlitEChartsTheme(emotionTheme)
      expect(echartsTheme.darkMode).toBe(darkMode)
      const sankey = echartsTheme.sankey as {
        lineStyle: { opacity: number }
      }
      expect(sankey.lineStyle.opacity).toBe(sankeyOpacity)
    }
  )

  it("themes the treemap breadcrumb surface, text, and parent label band", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    const treemap = echartsTheme.treemap as {
      breadcrumb: {
        itemStyle: { color: string; textStyle: { color: string } }
      }
      itemStyle: { borderColor: string }
    }
    expect(treemap.breadcrumb.itemStyle.color).toBe(theme.colors.secondaryBg)
    expect(treemap.breadcrumb.itemStyle.textStyle.color).toBe(
      theme.colors.fadedText70
    )
    // The parent-node header band otherwise renders as an opaque white slab.
    expect(treemap.itemStyle.borderColor).toBe(theme.colors.bgColor)
  })

  it("themes axis names and opt-in split areas", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    const valueAxis = echartsTheme.valueAxis as {
      nameTextStyle: { color: string }
      splitArea: { areaStyle: { color: unknown[] } }
    }
    expect(valueAxis.nameTextStyle.color).toBe(theme.colors.fadedText70)
    // ECharts' default split areas are opaque light gray, which covers the plot
    // on a dark background, so they are replaced by a faint but visible pair.
    expect(valueAxis.splitArea.areaStyle.color).toEqual([
      transparentize(theme.colors.bodyText, 0.97),
      transparentize(theme.colors.bodyText, 0.93),
    ])
  })

  it("hides overlapping labels on time, value, and log axes only", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)
    const axisLabelOf = (key: string): Record<string, unknown> =>
      (echartsTheme[key] as { axisLabel: Record<string, unknown> }).axisLabel

    const categoryLabel = axisLabelOf("categoryAxis")
    for (const key of ["timeAxis", "valueAxis", "logAxis"]) {
      // Same label styling as category axes, plus hideOverlap.
      expect(axisLabelOf(key)).toEqual({ ...categoryLabel, hideOverlap: true })
    }
    // Must NOT happen: the flag leaks into the shared axisDefaults that
    // category axes use.
    expect(categoryLabel.hideOverlap).toBeUndefined()
  })

  it("themes components that keep fixed light-mode defaults", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    const timeline = echartsTheme.timeline as {
      label: { color: string }
      checkpointStyle: { color: string }
    }
    expect(timeline.label.color).toBe(theme.colors.fadedText70)
    expect(timeline.checkpointStyle.color).toBe(theme.colors.primary)

    // The visualMap's range labels should match the themed axis labels.
    const visualMap = echartsTheme.visualMap as {
      textStyle: { color: string }
    }
    expect(visualMap.textStyle.color).toBe(theme.colors.fadedText70)

    const calendar = echartsTheme.calendar as {
      dayLabel: { color: string }
    }
    expect(calendar.dayLabel.color).toBe(theme.colors.fadedText70)

    // A boxplot's box is filled opaque white by default, which glares against a
    // dark app background.
    const boxplot = echartsTheme.boxplot as {
      itemStyle: { color: string }
    }
    expect(boxplot.itemStyle.color).toBe(theme.colors.bgColor)
  })

  it("separates funnel stages, sunburst segments, and pie slices with the app background", () => {
    const { colors } = darkTheme.emotion
    const echartsTheme = buildStreamlitEChartsTheme(darkTheme.emotion)

    for (const seriesType of ["funnel", "sunburst", "pie"]) {
      const series = echartsTheme[seriesType] as {
        itemStyle: { borderColor: string }
      }
      expect(series.itemStyle.borderColor).toBe(colors.bgColor)
      // ECharts' white separators glare on a dark background.
      expect(series.itemStyle.borderColor).not.toBe(colors.white)
    }
  })

  it.each([
    "bar",
    "pictorialBar",
    "scatter",
    "heatmap",
    "funnel",
    "sankey",
    "graph",
    "sunburst",
  ])("outlines a selected %s item in the body text color", seriesType => {
    // ECharts' fixed near-black outline barely shows in dark mode.
    for (const emotionTheme of [lightTheme.emotion, darkTheme.emotion]) {
      const series = buildStreamlitEChartsTheme(emotionTheme)[seriesType] as {
        select: { itemStyle: { borderColor: string } }
      }
      expect(series.select.itemStyle.borderColor).toBe(
        emotionTheme.colors.bodyText
      )
    }
  })

  it("keeps ECharts' select style on pies, whose selected slice moves out", () => {
    const pie = buildStreamlitEChartsTheme(theme).pie as Record<
      string,
      unknown
    >
    expect(pie).not.toHaveProperty("select")
  })

  it.each(["heatmap", "funnel", "sunburst"])(
    "outlines a selected %s item 2px wide over its 1px background separator",
    seriesType => {
      for (const emotionTheme of [lightTheme.emotion, darkTheme.emotion]) {
        const series = buildStreamlitEChartsTheme(emotionTheme)[
          seriesType
        ] as { select: { itemStyle: { borderWidth: number } } }
        expect(series.select.itemStyle.borderWidth).toBe(2)
      }
    }
  )

  it.each(["bar", "scatter"])(
    "keeps ECharts' own select outline width on %s items",
    seriesType => {
      const series = buildStreamlitEChartsTheme(theme)[seriesType] as {
        select: { itemStyle: Record<string, unknown> }
      }
      expect(series.select.itemStyle).not.toHaveProperty("borderWidth")
    }
  )

  it("outlines a selected treemap tile with the tile's own stroke", () => {
    for (const emotionTheme of [lightTheme.emotion, darkTheme.emotion]) {
      const treemap = buildStreamlitEChartsTheme(emotionTheme).treemap as {
        select: { itemStyle: Record<string, unknown> }
      }
      // No select `borderColor`: it only fills the rect behind the tile,
      // which the tile covers, so it would draw nothing.
      expect(treemap.select.itemStyle).toEqual({
        strokeColor: emotionTheme.colors.bodyText,
        strokeWidth: 2,
      })
    }
  })

  it.each(["funnel", "pie", "tree"])(
    "styles %s labels for the default position on the app background",
    seriesType => {
      const echartsTheme = buildStreamlitEChartsTheme(darkTheme.emotion)

      const series = echartsTheme[seriesType] as {
        label: Record<string, unknown>
      }
      // These labels sit on the app background, so they use the plain themed
      // label style instead of ECharts' fixed grays or an on-fill halo.
      expect(series.label.color).toBe(darkTheme.emotion.colors.fadedText70)
      expect(series.label.textBorderWidth).toBeUndefined()
    }
  )

  it("styles axis pointer labels like the tooltip", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    const axisPointer = echartsTheme.axisPointer as {
      label: Record<string, unknown>
    }
    const tooltip = echartsTheme.tooltip as Record<string, unknown>
    expect(axisPointer.label.backgroundColor).toBe(tooltip.backgroundColor)
    expect(axisPointer.label.borderColor).toBe(tooltip.borderColor)
    expect(axisPointer.label.color).toBe(theme.colors.bodyText)
  })

  it.each([
    ["light", lightTheme.emotion],
    ["dark", darkTheme.emotion],
  ] as const)(
    "colors rising candles green and falling ones red (%s)",
    (_name, emotionTheme) => {
      const candlestick = buildStreamlitEChartsTheme(emotionTheme)
        .candlestick as { itemStyle: Record<string, unknown> }

      // ECharts names the rising candle `color` and the falling one `color0`.
      expect(candlestick.itemStyle).toEqual({
        color: getIncreasingGreen(emotionTheme),
        borderColor: getIncreasingGreen(emotionTheme),
        color0: getDecreasingRed(emotionTheme),
        borderColor0: getDecreasingRed(emotionTheme),
      })
    }
  )

  it("colors candles with the theme's configured greenColor and redColor", () => {
    const customColorsTheme = {
      ...theme,
      colors: { ...theme.colors, greenColor: "#1a7f37", redColor: "#cf222e" },
    }
    const candlestick = buildStreamlitEChartsTheme(customColorsTheme)
      .candlestick as { itemStyle: Record<string, unknown> }

    expect(candlestick.itemStyle).toEqual({
      color: "#1a7f37",
      borderColor: "#1a7f37",
      color0: "#cf222e",
      borderColor0: "#cf222e",
    })
  })

  it("fills line markers on a dark background only", () => {
    // ECharts fills its hollow default marker with white, which reads as a
    // white dot in dark mode but as hollow on a light background.
    expect(buildStreamlitEChartsTheme(darkTheme.emotion).line).toEqual({
      symbol: "circle",
    })
    expect(buildStreamlitEChartsTheme(lightTheme.emotion).line).toBeUndefined()
  })

  it("shortens the marker line and point entry animations", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    // ECharts' default draws a marker line over 1s at a constant speed.
    const entry = { animationDuration: 300, animationEasing: "cubicOut" }
    expect(echartsTheme.markLine).toMatchObject(entry)
    expect(echartsTheme.markPoint).toEqual(entry)
    // A markArea is fixed to the plot and isn't animated.
    expect(echartsTheme.markArea).not.toHaveProperty("animationDuration")
  })

  it.each([
    ["light", lightTheme.emotion],
    ["dark", darkTheme.emotion],
  ])("gives marks a neutral color in %s mode", (_mode, emotionTheme) => {
    const echartsTheme = buildStreamlitEChartsTheme(emotionTheme) as {
      markLine: { itemStyle: { color: string } }
      markArea: { itemStyle: { color: string } }
    }

    expect(echartsTheme.markLine.itemStyle.color).toBe(
      emotionTheme.colors.fadedText70
    )
    // A faint body-text fill, so the label (the fill at full opacity) reads.
    expect(echartsTheme.markArea.itemStyle.color).toBe(
      transparentize(emotionTheme.colors.bodyText, 0.92)
    )
    expect(echartsTheme.markLine.itemStyle.color).not.toBe(
      emotionTheme.colors.chartCategoricalColors[0]
    )
  })

  it("separates heatmap cells with the app background", () => {
    for (const emotionTheme of [lightTheme.emotion, darkTheme.emotion]) {
      const heatmap = buildStreamlitEChartsTheme(emotionTheme).heatmap as {
        itemStyle: { borderColor: string; borderWidth: number }
      }
      expect(heatmap.itemStyle).toEqual({
        borderColor: emotionTheme.colors.bgColor,
        borderWidth: 1,
      })
    }
  })

  it("themes components that ECharts renders with its own fixed tokens", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    // Band names beside a themeRiver ignore the surrounding axis theming.
    const themeRiver = echartsTheme.themeRiver as { label: { color: string } }
    expect(themeRiver.label.color).toBe(theme.colors.fadedText70)

    // Chord ribbons are too faint on a dark background at ECharts' default 0.2.
    const chord = echartsTheme.chord as {
      lineStyle: { color?: string; opacity: number }
    }
    expect(chord.lineStyle.opacity).toBeGreaterThan(0.2)
    // The color must stay unset so ECharts' `"source"` keyword keeps tinting
    // each ribbon with its palette-colored source node; a literal paints black.
    expect(chord.lineStyle.color).toBeUndefined()

    // Matrix cell dividers and headers otherwise read dimmer than everything else.
    const matrix = echartsTheme.matrix as {
      x: { label: { color: string }; itemStyle: { borderColor: string } }
      body: { itemStyle: { borderColor: string } }
    }
    expect(matrix.x.label.color).toBe(theme.colors.fadedText70)
    expect(matrix.body.itemStyle.borderColor).toBe(theme.colors.fadedText05)
  })

  it("keeps the dataZoom preview visible against the app background", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    // The gridline color is too faint here, since the slider sits outside the plot.
    const dataZoom = echartsTheme.dataZoom as {
      dataBackground: { lineStyle: { color: string } }
    }
    expect(dataZoom.dataBackground.lineStyle.color).toBe(
      theme.colors.fadedText70
    )
    expect(dataZoom.dataBackground.lineStyle.color).not.toBe(
      theme.colors.fadedText05
    )
  })

  it("themes the toolbox hover state, not just its resting icons", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    const toolbox = echartsTheme.toolbox as {
      iconStyle: { borderColor: string }
      emphasis: {
        iconStyle: {
          borderColor: string
          textFill: string
          textBackgroundColor: string
        }
      }
    }
    expect(toolbox.iconStyle.borderColor).toBe(theme.colors.fadedText70)
    // ECharts' hover state is a fixed light blue that is hard to read on a dark
    // background, for both the icon and the feature title it reveals.
    const hovered = toolbox.emphasis.iconStyle
    expect(hovered.textFill).toBe(theme.colors.bodyText)
    expect(hovered.textBackgroundColor).toBe(theme.colors.secondaryBg)
    // A hovered icon must be distinguishable from a resting one.
    expect(hovered.borderColor).not.toBe(toolbox.iconStyle.borderColor)
  })

  it("converts px theme radii to pixel numbers", () => {
    const pxTheme = {
      ...theme,
      radii: { ...theme.radii, default: "10px", sm: "5px" },
    }
    const echartsTheme = buildStreamlitEChartsTheme(pxTheme)

    const tooltip = echartsTheme.tooltip as { borderRadius: number }
    expect(tooltip.borderRadius).toBe(10)
    const toolbox = echartsTheme.toolbox as {
      emphasis: { iconStyle: { textBorderRadius: number } }
    }
    expect(toolbox.emphasis.iconStyle.textBorderRadius).toBe(5)
  })

  it("themes the toolbox data view panel", () => {
    const { colors } = darkTheme.emotion
    const toolbox = buildStreamlitEChartsTheme(darkTheme.emotion).toolbox as {
      feature: { dataView: Record<string, unknown> }
    }

    const { dataView } = toolbox.feature
    expect(dataView.backgroundColor).toBe(colors.bgColor)
    expect(dataView.textColor).toBe(colors.bodyText)
    expect(dataView.textareaColor).toBe(colors.secondaryBg)
    expect(dataView.buttonColor).toBe(colors.primary)
  })

  it("adds a readable halo to sunburst labels", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    const sunburst = echartsTheme.sunburst as Record<
      string,
      Record<string, unknown>
    >
    expect(sunburst.label.textBorderColor).toBe(theme.colors.white)
    expect(sunburst.label.textBorderWidth).toBeGreaterThan(0)
  })

  it("themes gauge text and track (readable in dark mode)", () => {
    const echartsTheme = buildStreamlitEChartsTheme(theme)

    const gauge = echartsTheme.gauge as Record<string, Record<string, unknown>>
    // Name and value text use themed (theme-adapting) colors instead of the
    // fixed dark defaults that vanish on a dark background.
    expect(gauge.title.color).toBe(theme.colors.fadedText70)
    expect(gauge.detail.color).toBe(theme.colors.bodyText)
    // The background track is a faint text-derived color, as an array of [stop, color]
    // segments (so an explicit user color array replaces it wholesale).
    const axisLine = gauge.axisLine as Record<string, Record<string, unknown>>
    expect(axisLine.lineStyle.color).toEqual([[1, theme.colors.fadedText05]])
  })
})

describe("usesDivergingColorScale", () => {
  const symmetric = { min: -1, max: 1 }

  it.each<[string, EChartsOptionObject]>([
    ["a symmetric continuous map", { visualMap: symmetric }],
    [
      "a symmetric piecewise map",
      { visualMap: { type: "piecewise", min: -2, max: 2 } },
    ],
    [
      "a hidden map on another dimension",
      { visualMap: { ...symmetric, show: false, dimension: 2 } },
    ],
    [
      "a map with only outOfRange",
      { visualMap: { ...symmetric, outOfRange: { color: "#999999" } } },
    ],
    [
      "a map with only controller.inRange",
      {
        visualMap: {
          ...symmetric,
          controller: { inRange: { color: ["red"] } },
        },
      },
    ],
    [
      "a symmetric map beside a size-only map",
      {
        visualMap: [
          symmetric,
          { min: 0, max: 1, inRange: { symbolSize: [6, 30] } },
        ],
      },
    ],
    [
      "a symmetric map beside an asymmetric map with its own colors",
      {
        visualMap: [
          symmetric,
          { min: -0.2, max: 1, inRange: { color: ["#000000", "#ffffff"] } },
        ],
      },
    ],
    [
      "a symmetric timeline baseOption map",
      { baseOption: { visualMap: symmetric }, options: [{ series: [] }] },
    ],
  ])("is true for %s", (_name, option) => {
    expect(usesDivergingColorScale(option)).toBe(true)
  })

  it.each<[string, EChartsOptionObject]>([
    ["no visualMap", { series: [] }],
    ["a non-object visualMap", { visualMap: true }],
    ["an asymmetric signed range", { visualMap: { min: -0.2, max: 1 } }],
    ["an unsigned range", { visualMap: { min: 0, max: 1 } }],
    ["ECharts' default 0 to 200 range", { visualMap: {} }],
    ["numeric strings", { visualMap: { min: "-1", max: "1" } }],
    [
      "a map with its own inRange colors",
      { visualMap: { ...symmetric, inRange: { color: ["#000000"] } } },
    ],
    [
      "a map with only inRange.colorLightness",
      { visualMap: { ...symmetric, inRange: { colorLightness: [0.2, 0.8] } } },
    ],
    [
      "a map with a legacy color list",
      { visualMap: { ...symmetric, color: ["#ffffff", "#000000"] } },
    ],
    [
      "a map with only target.inRange",
      {
        visualMap: {
          ...symmetric,
          target: { inRange: { symbolSize: [6, 30] } },
        },
      },
    ],
    [
      "pieces that straddle zero",
      {
        visualMap: {
          ...symmetric,
          pieces: [
            { min: -1, max: 0 },
            { min: 0, max: 1 },
          ],
        },
      },
    ],
    ["categories", { visualMap: { ...symmetric, categories: ["a", "b"] } }],
    [
      "a symmetric and an asymmetric map that both take the theme colors",
      { visualMap: [symmetric, { min: -0.2, max: 1 }] },
    ],
    [
      "a spec gradientColor",
      { gradientColor: ["#ffffff", "#ff0000"], visualMap: symmetric },
    ],
    [
      "a spec gradientColor on baseOption",
      { baseOption: { gradientColor: ["#ffffff"], visualMap: symmetric } },
    ],
    [
      "a timeline tick that redefines the map",
      {
        baseOption: { visualMap: symmetric },
        options: [{ series: [] }, { visualMap: { min: 0, max: 1 } }],
      },
    ],
    [
      "a root media override that redefines the map",
      {
        visualMap: symmetric,
        media: [{ query: {}, option: { visualMap: { min: 0, max: 1 } } }],
      },
    ],
    [
      "a baseOption media override that redefines the map",
      {
        baseOption: {
          visualMap: symmetric,
          media: [{ query: {}, option: { visualMap: { min: 0, max: 1 } } }],
        },
      },
    ],
  ])("is false for %s", (_name, option) => {
    expect(usesDivergingColorScale(option)).toBe(false)
  })
})

/**
 * These render through real ECharts to pin how its theme merge applies the
 * Streamlit theme: which keys reach which model, and which beat ECharts' own
 * series defaults.
 */
describe("Streamlit theme resolved by ECharts", () => {
  interface ResolvedModel {
    get: (path: string | string[]) => unknown
  }

  const charts: EChartsType[] = []

  afterEach(() => {
    charts.splice(0).forEach(chart => chart.dispose())
  })

  /**
   * Render ``option`` with a Streamlit theme (dark by default) and option
   * defaults. ``themeOptions`` are passed to the theme builder.
   */
  function renderThemed(
    option: EChartsOptionObject,
    emotionTheme = darkTheme.emotion,
    themeOptions: Parameters<typeof buildStreamlitEChartsTheme>[1] = {}
  ): {
    chart: EChartsType
    component: (mainType: string, index?: number) => ResolvedModel
    series: (index: number) => ResolvedModel
  } {
    const chart = echarts.init(
      null,
      buildStreamlitEChartsTheme(emotionTheme, themeOptions),
      { renderer: "svg", ssr: true, width: 400, height: 300 }
    )
    charts.push(chart)
    chart.setOption(
      applyStreamlitOptionDefaults(
        option,
        STREAMLIT_THEME,
        emotionTheme
      ) as EChartsOption
    )
    // Read the model on each call: `setTheme` can rebuild it.
    const model = (): {
      getComponent: (mainType: string, index?: number) => ResolvedModel
      getSeriesByIndex: (index: number) => ResolvedModel
    } =>
      (
        chart as unknown as {
          getModel: () => ReturnType<typeof model>
        }
      ).getModel()
    return {
      chart,
      component: (mainType, index) => model().getComponent(mainType, index),
      series: index => model().getSeriesByIndex(index),
    }
  }

  it("styles the data view panel without enabling a data view button", () => {
    const withDataView = renderThemed({
      toolbox: { feature: { dataView: {} } },
      series: [],
    })
    expect(
      withDataView
        .component("toolbox")
        .get(["feature", "dataView", "backgroundColor"])
    ).toBe(darkTheme.emotion.colors.bgColor)

    // Must NOT happen: the themed feature adds a button the spec didn't enable.
    const withoutDataView = renderThemed({
      toolbox: { feature: { saveAsImage: {} } },
      series: [],
    })
    expect(
      Object.keys(
        withoutDataView.component("toolbox").get("feature") as object
      )
    ).toEqual(["saveAsImage"])
  })

  it("keeps an explicit series color on its marks over the neutral theme color", () => {
    const marks = {
      markLine: { data: [{ yAxis: 1 }] },
      markArea: { data: [[{ xAxis: "A" }, { xAxis: "B" }]] },
    }
    const axes = {
      xAxis: { type: "category", data: ["A", "B"] },
      yAxis: { type: "value" },
    }
    // Marker models hang off their series, so read the drawn colors.
    const neutral = renderThemed({
      ...axes,
      series: [{ type: "line", data: [], ...marks }],
    }).chart.renderToSVGString()
    const colored = renderThemed({
      ...axes,
      series: [
        { type: "line", data: [], itemStyle: { color: "#e45756" }, ...marks },
      ],
    }).chart.renderToSVGString()

    // The SVG renderer splits the translucent theme color into rgb + opacity.
    const [r, g, b, alpha] = parseToRgba(darkTheme.emotion.colors.fadedText70)
    expect(neutral).toContain(
      `stroke="rgb(${r},${g},${b})" stroke-opacity="${alpha}"`
    )
    expect(neutral).not.toContain("#e45756")
    expect(colored).toContain('stroke="#e45756"')
    // ECharts' own alpha for a markArea in the series color.
    expect(colored).toContain('fill="rgb(228,87,86)" fill-opacity="0.4"')
  })

  it("outlines a selected bar in the body text color over ECharts' default", () => {
    const { series } = renderThemed({
      xAxis: { type: "category", data: ["A"] },
      yAxis: { type: "value" },
      series: [{ type: "bar", selectedMode: "single", data: [1] }],
    })

    expect(series(0).get(["select", "itemStyle", "borderColor"])).toBe(
      darkTheme.emotion.colors.bodyText
    )
    // ECharts' own 2px outline width is kept.
    expect(series(0).get(["select", "itemStyle", "borderWidth"])).toBe(2)
  })

  it.each([
    ["light", lightTheme.emotion],
    ["dark", darkTheme.emotion],
  ] as const)(
    "draws a 2px body text outline around a selected treemap tile (%s)",
    (_name, emotionTheme) => {
      const treemapSvg = (selected: boolean): string =>
        renderThemed(
          {
            animation: false,
            series: [
              {
                type: "treemap",
                selectedMode: "single",
                data: [
                  { name: "A", value: 3 },
                  { name: "B", value: 2, selected },
                ],
              },
            ],
          },
          emotionTheme
        )
          .chart.renderToSVGString()
          .toLowerCase()
      const outline = new RegExp(
        `<path[^>]*stroke="${emotionTheme.colors.bodyText.toLowerCase()}"[^>]*stroke-width="2"`
      )

      // The treemap stroke keys aren't in ECharts' docs or typings, so this
      // render catches an ECharts upgrade that stops reading them.
      expect(treemapSvg(true)).toMatch(outline)
      expect(treemapSvg(false)).not.toMatch(outline)
    }
  )

  it("separates pie slices with the app background under a spec border color", () => {
    const { colors } = darkTheme.emotion
    const data = [
      { name: "A", value: 3 },
      { name: "B", value: 2, selected: true },
    ]
    const { series } = renderThemed({
      series: [
        { type: "pie", selectedMode: "single", data },
        { type: "pie", itemStyle: { borderColor: "#e45756" }, data },
      ],
    })

    expect(series(0).get(["itemStyle", "borderColor"])).toBe(colors.bgColor)
    // ECharts' own 1px pie border width is kept.
    expect(series(0).get(["itemStyle", "borderWidth"])).toBe(1)
    // A selected slice keeps ECharts' offset and gets no outline.
    expect(series(0).get("selectedOffset")).toBe(10)
    expect(
      series(0).get(["select", "itemStyle", "borderWidth"])
    ).toBeUndefined()
    expect(series(1).get(["itemStyle", "borderColor"])).toBe("#e45756")
  })

  it.each(["funnel", "pie"])(
    "labels outside %s series plainly and inside ones with the halo",
    seriesType => {
      const emotionTheme = darkTheme.emotion
      const data = [{ name: "A", value: 1 }]
      const { series } = renderThemed({
        series: [
          { type: seriesType, data },
          { type: seriesType, label: { position: "inside" }, data },
        ],
      })

      expect(series(0).get(["label", "color"])).toBe(
        emotionTheme.colors.fadedText70
      )
      expect(series(0).get(["label", "textBorderWidth"])).toBeUndefined()
      expect(series(1).get(["label", "color"])).toBe(
        emotionTheme.colors.gray100
      )
      expect(series(1).get(["label", "textBorderColor"])).toBe(
        emotionTheme.colors.white
      )
    }
  )

  it("gives a funnel data item that moves its label inside the halo", () => {
    const emotionTheme = darkTheme.emotion
    const { series } = renderThemed({
      series: [
        {
          type: "funnel",
          data: [
            { name: "A", value: 2, label: { position: "inside" } },
            { name: "B", value: 1 },
          ],
        },
      ],
    })

    const itemLabelColor = (index: number): unknown =>
      (
        series(0) as unknown as {
          getData: () => { getItemModel: (index: number) => ResolvedModel }
        }
      )
        .getData()
        .getItemModel(index)
        .get(["label", "color"])
    expect(itemLabelColor(0)).toBe(emotionTheme.colors.gray100)
    // Must NOT happen: the halo leaks onto the outside label of another item.
    expect(itemLabelColor(1)).toBe(emotionTheme.colors.fadedText70)
  })

  it("resolves the candlestick colors and dark line markers over ECharts' defaults", () => {
    const emotionTheme = darkTheme.emotion
    const { series } = renderThemed({
      xAxis: { type: "category", data: ["A"] },
      yAxis: { type: "value" },
      series: [
        { type: "candlestick", data: [[1, 2, 0, 3]] },
        { type: "line", data: [1] },
        {
          type: "candlestick",
          itemStyle: { color: "#123456" },
          data: [[1, 2, 0, 3]],
        },
      ],
    })

    expect(series(0).get(["itemStyle", "color"])).toBe(
      getIncreasingGreen(emotionTheme)
    )
    expect(series(0).get(["itemStyle", "color0"])).toBe(
      getDecreasingRed(emotionTheme)
    )
    expect(series(1).get("symbol")).toBe("circle")
    // The spec's rising color wins, and the keys it leaves out stay themed.
    expect(series(2).get(["itemStyle", "color"])).toBe("#123456")
    expect(series(2).get(["itemStyle", "color0"])).toBe(
      getDecreasingRed(emotionTheme)
    )
  })

  it("themes a scrolling legend over its own page arrow defaults", () => {
    const { component } = renderThemed({
      legend: { type: "scroll" },
      series: [],
    })

    expect(component("legend").get("pageIconInactiveColor")).toBe(
      darkTheme.emotion.colors.fadedText20
    )
    expect(component("legend").get("inactiveColor")).toBe(
      darkTheme.emotion.colors.fadedText20
    )
  })

  it("insets a treemap over ECharts' series defaults unless the spec sets them", () => {
    const { spacing } = darkTheme.emotion
    const inset = convertRemToPx(spacing.sm)
    const data = [{ name: "A", value: 1 }]
    const { series } = renderThemed({
      series: [
        { type: "treemap", data },
        { type: "treemap", breadcrumb: { show: false }, data },
        { type: "treemap", top: 40, left: 0, data },
        { type: "treemap", height: 100, breadcrumb: { show: false }, data },
      ],
    })

    const layoutOf = (index: number): unknown[] =>
      ["left", "right", "top", "bottom"].map(key => series(index).get(key))
    // ECharts' own defaults are 20px at the sides and 50px at the top/bottom.
    // The bottom keeps room for the 22px breadcrumb.
    expect(layoutOf(0)).toEqual([inset, inset, inset, inset + 22 + inset])
    expect(series(0).get(["breadcrumb", "bottom"])).toBe(inset)
    // Without a breadcrumb, the bottom drops its room.
    expect(layoutOf(1)).toEqual([inset, inset, inset, inset])
    // Spec values win, and the remaining keys stay themed.
    expect(layoutOf(2)).toEqual([0, inset, 40, inset + 22 + inset])
    // A spec height keeps ECharts anchoring it to the themed top.
    expect(series(3).get("top")).toBe(inset)
    expect(series(3).get("height")).toBe(100)
    expect(series(3).get("bottom")).toBeUndefined()
  })

  it("themes the global axis pointer label that cross tooltips inherit", () => {
    const { component } = renderThemed({
      tooltip: { trigger: "axis", axisPointer: { type: "cross" } },
      xAxis: { type: "category", data: ["A"] },
      yAxis: { type: "value" },
      series: [{ type: "line", data: [1] }],
    })

    const bgColor = transparentize(darkTheme.emotion.colors.bgColor, 0.05)
    const radius = themeRadiusToPx(darkTheme.emotion.radii.sm)
    expect(component("axisPointer").get(["label", "backgroundColor"])).toBe(
      bgColor
    )
    expect(component("axisPointer").get(["label", "borderRadius"])).toBe(
      radius
    )
    // Each axis resolves its chip through its own axisPointer option and the
    // tooltip's before the global one, so an axis-level default would shadow
    // the theme. Check the per-axis models ECharts draws the chips from.
    const { coordSysAxesInfo } = component("axisPointer") as unknown as {
      coordSysAxesInfo: {
        axesInfo: Record<string, { axisPointerModel: ResolvedModel }>
      }
    }
    expect(
      Object.values(coordSysAxesInfo.axesInfo).map(({ axisPointerModel }) =>
        axisPointerModel.get(["label", "backgroundColor"])
      )
    ).toEqual([bgColor, bgColor])
    expect(
      Object.values(coordSysAxesInfo.axesInfo).map(({ axisPointerModel }) =>
        axisPointerModel.get(["label", "borderRadius"])
      )
    ).toEqual([radius, radius])
  })

  it("hides overlapping time axis labels unless the spec turns it off", () => {
    const resolveTimeXAxis = (xAxis: Record<string, unknown>): ResolvedModel =>
      renderThemed({
        xAxis: { type: "time", ...xAxis },
        yAxis: { type: "value" },
        series: [
          {
            type: "line",
            data: [
              [0, 1],
              [60_000, 2],
            ],
          },
        ],
      }).component("xAxis")

    expect(resolveTimeXAxis({}).get(["axisLabel", "hideOverlap"])).toBe(true)
    // ECharts merges the theme under the spec key by key, so a formatter
    // alone keeps the default.
    const formatted = resolveTimeXAxis({
      axisLabel: { formatter: "{HH}:{mm}" },
    })
    expect(formatted.get(["axisLabel", "hideOverlap"])).toBe(true)
    expect(formatted.get(["axisLabel", "formatter"])).toBe("{HH}:{mm}")
    // Must NOT happen: the theme overrides the spec's explicit false.
    expect(
      resolveTimeXAxis({ axisLabel: { hideOverlap: false } }).get([
        "axisLabel",
        "hideOverlap",
      ])
    ).toBe(false)
  })

  it.each([
    ["light", lightTheme.emotion],
    ["dark", darkTheme.emotion],
  ] as const)(
    "maps visualMap colors like ECharts, defaulting to the sequential palette (%s)",
    (_name, emotionTheme) => {
      const legacyColor = ["#d94e5d", "#eac736", "#50a3ba"]
      const { component } = renderThemed(
        {
          visualMap: [
            { min: 0, max: 1 },
            { type: "piecewise", min: 0, max: 1 },
            { min: 0, max: 1, inRange: { symbolSize: [6, 30] } },
            { min: 0, max: 1, color: legacyColor },
            { min: 0, max: 1, inRange: { color: ["#000000", "#ffffff"] } },
          ],
          series: [],
        },
        emotionTheme
      )
      const inRangeColorOf = (index: number): unknown =>
        component("visualMap", index).get(["target", "inRange", "color"])

      const sequential = [...emotionTheme.colors.chartSequentialColors]
      expect(inRangeColorOf(0)).toEqual(sequential)
      expect(inRangeColorOf(1)).toEqual(sequential)
      // Must NOT happen: a visualMap that maps only size also maps color.
      expect(inRangeColorOf(2)).toBeUndefined()
      expect(
        component("visualMap", 2).get(["target", "inRange", "symbolSize"])
      ).toEqual([6, 30])
      // ECharts reads the legacy `color` from high to low value.
      expect(inRangeColorOf(3)).toEqual(legacyColor.toReversed())
      expect(inRangeColorOf(4)).toEqual(["#000000", "#ffffff"])
    }
  )

  it("keeps the categorical series colors under a size-only visualMap", () => {
    const { series } = renderThemed({
      visualMap: {
        show: false,
        dimension: 2,
        min: 0,
        max: 1,
        inRange: { symbolSize: [6, 30] },
      },
      xAxis: {},
      yAxis: {},
      series: [0, 1, 2].map(index => ({
        type: "scatter",
        data: [[index, index, 0.5]],
      })),
    })
    const itemVisualOf = (index: number, key: string): unknown =>
      (
        series(index) as unknown as {
          getData: () => { getItemVisual: (i: number, key: string) => unknown }
        }
      )
        .getData()
        .getItemVisual(0, key)

    expect(
      [0, 1, 2].map(
        index => (itemVisualOf(index, "style") as { fill: string }).fill
      )
    ).toEqual(darkTheme.emotion.colors.chartCategoricalColors.slice(0, 3))
    expect(itemVisualOf(0, "symbolSize")).toBe(18)
  })

  it("retints the default visualMap scale on a light/dark theme switch", () => {
    const { chart, component } = renderThemed(
      { visualMap: { min: 0, max: 1 }, series: [] },
      lightTheme.emotion
    )
    const inRangeColor = (): unknown =>
      component("visualMap").get(["target", "inRange", "color"])
    expect(inRangeColor()).toEqual([
      ...lightTheme.emotion.colors.chartSequentialColors,
    ])

    chart.setTheme(buildStreamlitEChartsTheme(darkTheme.emotion))

    expect(inRangeColor()).toEqual([
      ...darkTheme.emotion.colors.chartSequentialColors,
    ])
  })

  it("maps a zero-centered visualMap through the diverging palette", () => {
    const emotionTheme = darkTheme.emotion
    const { component, series } = renderThemed(
      {
        visualMap: [
          { min: -1, max: 1, seriesIndex: 0 },
          {
            min: 0,
            max: 1,
            seriesIndex: 1,
            inRange: { symbolSize: [6, 30] },
          },
        ],
        xAxis: { type: "category", data: ["A", "B"] },
        yAxis: { type: "category", data: ["r"] },
        series: [
          {
            type: "heatmap",
            data: [
              [0, 0, -1],
              [1, 0, 1],
            ],
          },
          { type: "scatter", data: [[0, 0, 0.5]] },
        ],
      },
      emotionTheme,
      { divergingColorScale: true }
    )
    interface SeriesWithData {
      getData: () => {
        getItemVisual: (index: number, key: "style") => { fill: string }
      }
    }
    // ECharts writes mapped colors as `rgba(...)`, so compare channels.
    const fillOf = (seriesIndex: number, dataIndex: number): number[] =>
      parseToRgba(
        (series(seriesIndex) as unknown as SeriesWithData)
          .getData()
          .getItemVisual(dataIndex, "style").fill
      )

    const diverging = [...emotionTheme.colors.chartDivergingColors]
    expect(
      component("visualMap", 0).get(["target", "inRange", "color"])
    ).toEqual(diverging)
    // The first entry maps to `min` and the last to `max`.
    expect(fillOf(0, 0)).toEqual(parseToRgba(diverging[0]))
    expect(fillOf(0, 1)).toEqual(parseToRgba(diverging[9]))
    // Must NOT happen: the size-only visualMap also maps color.
    expect(
      component("visualMap", 1).get(["target", "inRange", "color"])
    ).toBeUndefined()
    expect(fillOf(1, 0)).toEqual(
      parseToRgba(emotionTheme.colors.chartCategoricalColors[1])
    )
  })

  it("keeps the diverging scale on a light/dark theme switch", () => {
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
    const { chart, component } = renderThemed(
      { visualMap: { min: -1, max: 1 }, series: [] },
      lightTheme.emotion,
      { divergingColorScale: true }
    )
    const inRangeColor = (): unknown =>
      component("visualMap").get(["target", "inRange", "color"])
    expect(inRangeColor()).toEqual([
      ...lightTheme.emotion.colors.chartDivergingColors,
    ])

    // The default diverging palette is the same in both modes, so a custom
    // dark palette makes the retint observable.
    const customDark = {
      ...darkTheme.emotion,
      colors: {
        ...darkTheme.emotion.colors,
        chartDivergingColors: customDiverging,
      },
    }
    chart.setTheme(
      buildStreamlitEChartsTheme(customDark, { divergingColorScale: true })
    )

    expect(inRangeColor()).toEqual(customDiverging)
  })

  it("uses a spec gradientColor as is, without the theme palette", () => {
    const { component } = renderThemed({
      gradientColor: ["#ffffff", "#ff0000"],
      visualMap: [
        { min: 0, max: 1 },
        { min: 0, max: 1, inRange: { symbolSize: [6, 30] } },
        { min: 0, max: 1, target: { inRange: { symbolSize: [6, 30] } } },
      ],
      series: [],
    })

    expect(
      component("visualMap", 0).get(["target", "inRange", "color"])
    ).toEqual(["#ffffff", "#ff0000"])
    // Must NOT happen: a size-only visualMap picks up the gradient.
    for (const index of [1, 2]) {
      expect(
        component("visualMap", index).get(["target", "inRange", "color"])
      ).toBeUndefined()
    }
  })
})

describe("formatEChartsTooltipValue", () => {
  it.each([
    [76.23801738559538, "76.2380"],
    [49.19783483864203, "49.1978"],
    [9999999, "9,999,999"],
    [-12.5, "-12.5"],
    [-0, "0"],
  ])("formats %s as %s", (value, expected) => {
    expect(formatEChartsTooltipValue(value)).toBe(expected)
  })

  it.each([
    [0.123456789, "0.123457"],
    [0.000123456, "0.000123456"],
    [0.0001, "0.0001"],
    [9.999e-5, "9.999E-5"],
    [1e-8, "1E-8"],
  ])("formats small %s as %s", (value, expected) => {
    expect(formatEChartsTooltipValue(value)).toBe(expected)
  })

  it.each([
    [1e15, "1,000,000,000,000,000"],
    [12345678901.12345, "12,345,678,901.1235"],
    [1e27, "1,000,000,000,000,000,000,000,000,000"],
    [-1e27, "-1,000,000,000,000,000,000,000,000,000"],
  ])("formats large %s as %s", (value, expected) => {
    expect(formatEChartsTooltipValue(value)).toBe(expected)
  })

  it.each([
    ["2026", "2026"],
    ["76.23801738559538", "76.23801738559538"],
    ["2026-01-02", "2026-01-02"],
    ["2026-01-02T10:00:00", "2026-01-02T10:00:00"],
  ])("leaves the string %s unchanged", (value, expected) => {
    expect(formatEChartsTooltipValue(value)).toBe(expected)
  })

  describe("dataframe datetimes", () => {
    beforeEach(() => {
      // A zone behind UTC, so local and UTC midnight differ.
      process.env.TZ = "America/New_York"
    })

    afterEach(() => {
      process.env.TZ = "UTC"
    })

    it.each([
      ["a naive midnight", "2026-01-02T00:00:00.000", "2026-01-02"],
      ["a naive time", "2026-01-02T14:30:05.250", "2026-01-02 14:30:05"],
      ["almost midnight", "2026-01-02T00:00:00.001", "2026-01-02 00:00:00"],
      // Timezone-aware values show in local time, like a time axis.
      ["a UTC instant", "2026-01-02T05:00:00.000Z", "2026-01-02"],
      ["UTC midnight", "2026-01-02T00:00:00.000Z", "2026-01-01 19:00:00"],
    ])("formats %s like a time axis label", (_label, value, expected) => {
      expect(formatEChartsTooltipValue(value)).toBe(expected)
    })
  })

  it.each([
    ["null", null],
    ["undefined", undefined],
    ["an empty string", ""],
    ["blank text", "  "],
    ["NaN", Number.NaN],
    ["Infinity", Number.POSITIVE_INFINITY],
    ["a non-JSON Date", new Date(2026, 9, 1, 3, 4, 5)],
  ])("renders %s as a dash", (_label, value) => {
    expect(formatEChartsTooltipValue(value)).toBe("-")
  })

  it("formats each entry of a multi-value point", () => {
    expect(formatEChartsTooltipValue([10, 76.23801738559538])).toEqual([
      "10",
      "76.2380",
    ])
  })
})

describe("applyStreamlitOptionDefaults", () => {
  const applyDefaults = (
    option: EChartsOptionObject,
    themeStr: string = STREAMLIT_THEME
  ): EChartsOptionObject =>
    applyStreamlitOptionDefaults(option, themeStr, theme)

  it("skips visual defaults but still enables ARIA when theme is not 'streamlit'", () => {
    const option = {
      xAxis: {},
      yAxis: {},
      series: [{ type: "bar", data: [1] }],
    }
    const result = applyDefaults(option, "")

    // theme=None opts out of visual styling only; the screen-reader
    // description must not disappear along with it.
    expect(result.aria).toEqual({ enabled: true })
    expect(result.grid).toBeUndefined()
    expect(result.series).toBe(option.series)
  })

  it("does not enable ARIA when the user explicitly disabled it and theme is None", () => {
    const result = applyDefaults({ aria: { enabled: false }, series: [] }, "")

    expect(result.aria).toEqual({ enabled: false })
  })

  it("enables ARIA by default when the user hasn't set it", () => {
    const result = applyDefaults({ series: [] }, STREAMLIT_THEME)

    expect(result.aria).toEqual({ enabled: true })
  })

  it("preserves an explicit aria configuration", () => {
    const result = applyDefaults(
      { aria: { enabled: false }, series: [] },
      STREAMLIT_THEME
    )

    expect(result.aria).toEqual({ enabled: false })
  })

  it("preserves user colors (top-level and per-series)", () => {
    const option = {
      color: ["#123456"],
      xAxis: { type: "category" },
      yAxis: { type: "value" },
      series: [{ type: "bar", itemStyle: { color: "#abcdef" }, data: [1] }],
    }
    const result = applyDefaults(option, STREAMLIT_THEME)

    expect(result.color).toEqual(["#123456"])
    const series = result.series as Array<Record<string, unknown>>
    expect(series[0].itemStyle).toEqual({ color: "#abcdef" })
  })

  it("fills in-chart title size, weight, and padding without mutating the spec", () => {
    const title = { text: "Sales" }
    const result = applyDefaults({
      xAxis: {},
      yAxis: {},
      title,
      series: [],
    })

    expect(title).toEqual({ text: "Sales" })
    expect(result.title).toEqual({
      text: "Sales",
      padding: [0, 0, convertRemToPx(theme.spacing.lg), 0],
      textStyle: {
        fontSize: convertRemToPx(theme.fontSizes.sm),
        fontWeight: "normal",
      },
    })
  })

  it("fills missing title textStyle keys around user values", () => {
    const result = applyDefaults({
      title: { text: "Sales", textStyle: { color: "red" } },
      series: [],
    })

    expect(result.title).toEqual({
      text: "Sales",
      padding: [0, 0, convertRemToPx(theme.spacing.lg), 0],
      textStyle: {
        fontSize: convertRemToPx(theme.fontSizes.sm),
        fontWeight: "normal",
        color: "red",
      },
    })
  })

  it("preserves an explicit title padding and textStyle", () => {
    const result = applyDefaults({
      title: {
        text: "Sales",
        padding: 10,
        textStyle: { fontSize: 24, fontWeight: "bold" },
      },
      series: [],
    })

    expect(result.title).toEqual({
      text: "Sales",
      padding: 10,
      textStyle: { fontSize: 24, fontWeight: "bold" },
    })
  })

  it("does not restyle a hidden title or when theme is None", () => {
    const hidden = applyDefaults({
      title: { text: "Sales", show: false },
      series: [],
    })
    expect(hidden.title).toEqual({ text: "Sales", show: false })

    const unthemed = applyDefaults(
      { title: { text: "Sales" }, series: [] },
      ""
    )
    expect(unthemed.title).toEqual({ text: "Sales" })
  })

  it("defaults a container-filling grid for cartesian charts only", () => {
    const cartesian = applyDefaults(
      { xAxis: { type: "category" }, yAxis: { type: "value" }, series: [] },
      STREAMLIT_THEME
    )
    // Tight rem-derived margins so the plot fills the container, with
    // `outerBoundsMode` keeping axis labels and names inside them. With no
    // title/legend, minimal top/bottom room is reserved.
    expect(cartesian.grid).toEqual({
      left: gridLeft,
      right: gridRight,
      top: gridTop,
      bottom: gridBottom,
      outerBoundsMode: "same",
    })

    // A pie chart has no cartesian axes, so no grid should be injected.
    const nonCartesian = applyDefaults(
      { series: [{ type: "pie", data: [] }] },
      STREAMLIT_THEME
    )
    expect(nonCartesian.grid).toBeUndefined()
  })

  it("derives grid insets from rem spacing tokens", () => {
    const scaledTheme = {
      ...theme,
      spacing: {
        ...theme.spacing,
        sm: "1rem",
        lg: "2rem",
        twoXL: "3rem",
      },
    }
    const result = applyStreamlitOptionDefaults(
      { xAxis: {}, yAxis: {}, series: [] },
      STREAMLIT_THEME,
      scaledTheme
    )

    expect(result.grid).toEqual({
      left: convertRemToPx(scaledTheme.spacing.sm),
      right: convertRemToPx(scaledTheme.spacing.twoXL),
      top: convertRemToPx(scaledTheme.spacing.lg),
      bottom: convertRemToPx(scaledTheme.spacing.sm),
      outerBoundsMode: "same",
    })
  })

  it("defers to ECharts' default margin on the side with a title or legend", () => {
    // ECharts places the legend at the bottom by default: leave `bottom` unset
    // (its generous default reserves room) and keep the top tight.
    const withLegend = applyDefaults(
      { xAxis: {}, yAxis: {}, legend: { data: ["a"] }, series: [] },
      STREAMLIT_THEME
    )
    const legendGrid = withLegend.grid as Record<string, unknown>
    expect(legendGrid.bottom).toBeUndefined()
    expect(legendGrid.top).toBe(gridTop)

    // A title sits at the top: leave `top` unset, keep the bottom tight.
    const withTitle = applyDefaults(
      { xAxis: {}, yAxis: {}, title: { text: "Sales" }, series: [] },
      STREAMLIT_THEME
    )
    const titleGrid = withTitle.grid as Record<string, unknown>
    expect(titleGrid.top).toBeUndefined()
    expect(titleGrid.bottom).toBe(gridBottom)

    // A legend explicitly positioned at the top leaves `top` unset.
    const topLegend = applyDefaults(
      { xAxis: {}, yAxis: {}, legend: { top: 0 }, series: [] },
      STREAMLIT_THEME
    )
    const topLegendGrid = topLegend.grid as Record<string, unknown>
    expect(topLegendGrid.top).toBeUndefined()
    expect(topLegendGrid.bottom).toBe(gridBottom)

    // A hidden legend with `top` set must not reserve the default top margin.
    const hiddenLegend = applyDefaults(
      { xAxis: {}, yAxis: {}, legend: { show: false, top: 10 }, series: [] },
      STREAMLIT_THEME
    )
    const hiddenLegendGrid = hiddenLegend.grid as Record<string, unknown>
    expect(hiddenLegendGrid.top).toBe(gridTop)
    expect(hiddenLegendGrid.bottom).toBe(gridBottom)

    // A hidden title is the same: don't treat it as occupying the top strip.
    const hiddenTitle = applyDefaults(
      { xAxis: {}, yAxis: {}, title: { show: false }, series: [] },
      STREAMLIT_THEME
    )
    const hiddenTitleGrid = hiddenTitle.grid as Record<string, unknown>
    expect(hiddenTitleGrid.top).toBe(gridTop)
    expect(hiddenTitleGrid.bottom).toBe(gridBottom)

    // A bottom-placed title occupies the bottom strip, not the top.
    const bottomTitle = applyDefaults(
      {
        xAxis: {},
        yAxis: {},
        title: { text: "Sales", bottom: 0 },
        series: [],
      },
      STREAMLIT_THEME
    )
    const bottomTitleGrid = bottomTitle.grid as Record<string, unknown>
    expect(bottomTitleGrid.top).toBe(gridTop)
    expect(bottomTitleGrid.bottom).toBeUndefined()

    // Title arrays can occupy both strips independently.
    const titleArray = applyDefaults(
      {
        xAxis: {},
        yAxis: {},
        title: [{ text: "Top" }, { text: "Bottom", bottom: 0 }],
        series: [],
      },
      STREAMLIT_THEME
    )
    const titleArrayGrid = titleArray.grid as Record<string, unknown>
    expect(titleArrayGrid.top).toBeUndefined()
    expect(titleArrayGrid.bottom).toBeUndefined()

    // Legend arrays are walked the same way: a top-anchored entry must not
    // fall through to the default bottom slot (which would keep a tight `top`).
    const topLegendArray = applyDefaults(
      {
        xAxis: {},
        yAxis: {},
        legend: [{ data: ["a"], top: 0 }],
        series: [],
      },
      STREAMLIT_THEME
    )
    const topLegendArrayGrid = topLegendArray.grid as Record<string, unknown>
    expect(topLegendArrayGrid.top).toBeUndefined()
    expect(topLegendArrayGrid.bottom).toBe(gridBottom)

    const mixedLegendArray = applyDefaults(
      {
        xAxis: {},
        yAxis: {},
        legend: [{ data: ["a"] }, { data: ["b"], top: 0 }],
        series: [],
      },
      STREAMLIT_THEME
    )
    const mixedLegendArrayGrid = mixedLegendArray.grid as Record<
      string,
      unknown
    >
    expect(mixedLegendArrayGrid.top).toBeUndefined()
    expect(mixedLegendArrayGrid.bottom).toBeUndefined()

    const hiddenLegendArray = applyDefaults(
      {
        xAxis: {},
        yAxis: {},
        legend: [{ show: false, top: 10 }],
        series: [],
      },
      STREAMLIT_THEME
    )
    const hiddenLegendArrayGrid = hiddenLegendArray.grid as Record<
      string,
      unknown
    >
    expect(hiddenLegendArrayGrid.top).toBe(gridTop)
    expect(hiddenLegendArrayGrid.bottom).toBe(gridBottom)

    // Boolean ``false`` hides the legend; do not reserve the default bottom.
    const legendFalse = applyDefaults(
      { xAxis: {}, yAxis: {}, legend: false, series: [] },
      STREAMLIT_THEME
    )
    const legendFalseGrid = legendFalse.grid as Record<string, unknown>
    expect(legendFalseGrid.top).toBe(gridTop)
    expect(legendFalseGrid.bottom).toBe(gridBottom)
  })

  it("fills only the grid gaps the user left unset (user values win)", () => {
    const result = applyDefaults(
      { xAxis: {}, grid: { containLabel: false, left: 40 }, series: [] },
      STREAMLIT_THEME
    )
    // User keys win; the rest are filled from the container-filling defaults.
    expect(result.grid).toEqual({
      left: 40,
      right: gridRight,
      top: gridTop,
      bottom: gridBottom,
      containLabel: false,
      outerBoundsMode: "same",
    })
  })

  it.each([
    ["a dataZoom slider", { dataZoom: [{ type: "slider" }] }],
    ["an untyped dataZoom (slider by default)", { dataZoom: {} }],
    ["a horizontal visualMap", { visualMap: { orient: "horizontal" } }],
    ["a timeline", { timeline: { data: ["2015"] } }],
  ])(
    "defers to ECharts' default bottom margin for %s",
    (_name, bottomComponent) => {
      const result = applyDefaults(
        { xAxis: {}, yAxis: {}, series: [], ...bottomComponent },
        STREAMLIT_THEME
      )

      // A tight `bottom` would let the component overlap the x-axis labels.
      const grid = result.grid as Record<string, unknown>
      expect(grid.bottom).toBeUndefined()
      expect(grid.top).toBe(gridTop)
    }
  )

  it.each([
    ["an inside dataZoom draws nothing", { dataZoom: [{ type: "inside" }] }],
    [
      "a vertical dataZoom sits beside the plot",
      { dataZoom: { orient: "vertical" } },
    ],
    ["a top-anchored slider is out of the way", { dataZoom: { top: 0 } }],
    ["a hidden slider is not rendered", { dataZoom: { show: false } }],
    ["a visualMap defaults to vertical", { visualMap: { min: 0, max: 1 } }],
  ])("keeps the tight bottom margin when %s", (_name, component) => {
    const result = applyDefaults(
      { xAxis: {}, yAxis: {}, series: [], ...component },
      STREAMLIT_THEME
    )

    expect((result.grid as Record<string, unknown>).bottom).toBe(gridBottom)
  })

  describe("leaves room beside the plot for a vertical visualMap", () => {
    // ECharts' padding (15px per side) and bar or symbol width (20px), then
    // the 10px text gap and an estimated label width.
    const glyphPx = convertRemToPx(theme.fontSizes.twoSm) * 0.55
    const withLabel = (chars: number): number =>
      Math.ceil(30 + 20 + 10 + chars * glyphPx)

    it.each([
      ["a continuous map", { min: 0, max: 1 }, "left", 50],
      [
        // Handle overhang (2px) and bar center (10px), then a 24px handle.
        "a calculable map's handle values",
        { min: 0, max: 100, calculable: true },
        "left",
        Math.ceil(30 + 36 + 3 * glyphPx),
      ],
      [
        "end text wider than the bar",
        { min: 0, max: 1, text: ["High temperature", "Low"] },
        "left",
        Math.ceil(30 + 16 * glyphPx),
      ],
      [
        // ECharts drops the piece labels when the map has end text.
        "a piecewise map's end text instead of its piece labels",
        { type: "piecewise", min: 0, max: 9, text: ["High", "Low"] },
        "left",
        Math.ceil(30 + 4 * glyphPx),
      ],
      ["a map offset from the left edge", { left: 100 }, "left", 150],
      [
        "piecewise labels at the auto-raised precision",
        { type: "piecewise", min: 0, max: 9 },
        "left",
        // "9.0 - 9.0"
        withLabel(9),
      ],
      [
        "category labels",
        { categories: ["Low", "Medium", "High"] },
        "left",
        withLabel(6),
      ],
      [
        "piece labels, including open-ended and primitive ones",
        {
          pieces: [
            { min: 0, max: 10 },
            { gt: 10 },
            { value: 5, label: "x" },
            1000000,
          ],
        },
        "left",
        // "1000000"
        withLabel(7),
      ],
      [
        "an empty piece label as its bounds",
        { pieces: [{ min: 0, max: 1000, label: "" }] },
        "left",
        // "0 - 1000"
        withLabel(8),
      ],
      [
        "a map pinned to the right edge",
        { right: 0, padding: 4, itemWidth: 60 },
        "right",
        68,
      ],
      ["a map offset from the right edge", { right: 10 }, "right", 60],
      [
        "an auto left beside a right offset",
        { left: "auto", right: 10 },
        "right",
        60,
      ],
      [
        "a map with auto positions",
        { left: "auto", right: "auto" },
        "left",
        50,
      ],
    ] as const)("fits %s", (_name, visualMap, side, expectedPx) => {
      const result = applyDefaults(
        { xAxis: {}, yAxis: {}, visualMap, series: [] },
        STREAMLIT_THEME
      )

      const grid = result.grid as Record<string, unknown>
      // Must NOT happen: the other side gives up its tight margin.
      const tight = { left: gridLeft, right: gridRight }
      expect({ left: grid.left, right: grid.right }).toEqual({
        ...tight,
        [side]: expectedPx,
      })
    })

    it.each([
      ["hidden", { show: false }],
      ["horizontal", { orient: "horizontal" }],
      ["centered", { left: "center" }],
      ["offset by a percentage", { left: "10%" }],
    ])(
      "keeps the tight side margins when the map is %s",
      (_name, visualMap) => {
        const result = applyDefaults(
          { xAxis: {}, yAxis: {}, visualMap, series: [] },
          STREAMLIT_THEME
        )

        const grid = result.grid as Record<string, unknown>
        expect([grid.left, grid.right]).toEqual([gridLeft, gridRight])
      }
    )

    it("keeps a spec grid.left over the room and uses the widest map", () => {
      const visualMap = [
        { min: 0, max: 1 },
        { min: 0, max: 1, itemWidth: 40 },
      ]
      const fitted = applyDefaults(
        { xAxis: {}, yAxis: {}, visualMap, series: [] },
        STREAMLIT_THEME
      )
      expect((fitted.grid as Record<string, unknown>).left).toBe(70)

      const pinned = applyDefaults(
        { xAxis: {}, yAxis: {}, grid: { left: 5 }, visualMap, series: [] },
        STREAMLIT_THEME
      )
      expect((pinned.grid as Record<string, unknown>).left).toBe(5)
    })
  })

  it("lifts a default-bottom legend off a dataZoom slider", () => {
    const legend = { data: ["a"] }
    const option = {
      xAxis: {},
      yAxis: {},
      legend,
      dataZoom: [{ type: "slider" }],
      series: [],
    }
    const result = applyDefaults(option)

    expect(result.legend).toEqual({ data: ["a"], top: 0 })
    // The input spec is not rewritten in place.
    expect(legend).toEqual({ data: ["a"] })
    const grid = result.grid as Record<string, unknown>
    // Legend now occupies the top; the slider still owns the bottom.
    expect(grid.top).toBeUndefined()
    expect(grid.bottom).toBeUndefined()
  })

  it("clears a title when lifting the legend off bottom controls", () => {
    const result = applyDefaults({
      xAxis: {},
      yAxis: {},
      title: { text: "Sales" },
      legend: { data: ["a"] },
      dataZoom: [{ type: "slider" }],
      series: [],
    })

    expect(result.legend).toEqual({ data: ["a"], top: legendBelowTitle })
    // The plot starts below the title and legend stack.
    expect((result.grid as Record<string, unknown>).top).toBe(
      legendBelowTitle + legendRow
    )
  })

  it.each([
    ["top: 'top'", { top: "top" }],
    ["top: 0", { top: 0 }],
    ["an explicit center", { top: 0, left: "center" }],
  ])("moves a legend at %s below a top title", (_name, legend) => {
    const result = applyDefaults({
      xAxis: {},
      yAxis: {},
      title: { text: "Sales" },
      legend,
      series: [],
    })

    expect(result.legend).toEqual({ ...legend, top: legendBelowTitle })
    expect((result.grid as Record<string, unknown>).top).toBe(
      legendBelowTitle + legendRow
    )
  })

  it("leaves room for a title's subtext above a moved legend", () => {
    const subtextRoom = 10 + convertRemToPx(theme.fontSizes.twoSm)
    const result = applyDefaults({
      xAxis: {},
      yAxis: {},
      title: [
        { text: "Sales", subtext: "per day" },
        // Must NOT count: a hidden or bottom title's subtext.
        { text: "Hidden", subtext: "x", show: false },
        { text: "Bottom", subtext: "y", bottom: 0 },
      ],
      legend: [{ top: "top" }, { top: 0, right: 0 }],
      series: [],
    })

    expect(result.legend).toEqual([
      { top: legendBelowTitle + subtextRoom },
      { top: 0, right: 0 },
    ])
    expect((result.grid as Record<string, unknown>).top).toBe(
      legendBelowTitle + subtextRoom + legendRow
    )
  })

  it.each([
    ["sits to one side", { top: 0, right: 0 }],
    ["is left-aligned", { top: 0, left: "left" }],
    ["sits lower down", { top: 40 }],
    ["is vertical", { top: 0, orient: "vertical" }],
    ["is hidden", { top: 0, show: false }],
  ])("leaves a top legend that %s in place", (_name, legend) => {
    const result = applyDefaults({
      xAxis: {},
      yAxis: {},
      title: { text: "Sales" },
      legend,
      series: [],
    })

    expect(result.legend).toEqual(legend)
    // Nothing was stacked, so the title keeps ECharts' default top margin.
    expect((result.grid as Record<string, unknown>).top).toBeUndefined()
  })

  it("keeps a top legend in place without a top title, a single grid, or theme Streamlit, and keeps a spec grid.top", () => {
    const noTitle = applyDefaults({
      xAxis: {},
      yAxis: {},
      legend: { top: 0 },
      series: [],
    })
    expect(noTitle.legend).toEqual({ top: 0 })
    expect((noTitle.grid as Record<string, unknown>).top).toBeUndefined()

    const bottomTitle = applyDefaults({
      xAxis: {},
      yAxis: {},
      title: { text: "Sales", bottom: 0 },
      legend: { top: 0 },
      series: [],
    })
    expect(bottomTitle.legend).toEqual({ top: 0 })

    // Pie and funnel series don't move down to clear a moved legend.
    const pie = applyDefaults({
      title: { text: "Share" },
      legend: { top: 0 },
      series: [{ type: "pie", data: [] }],
    })
    expect(pie.legend).toEqual({ top: 0 })

    // Array grids aren't given a grid.top, so the legend stays put.
    const multiGrid = applyDefaults({
      xAxis: [{}, { gridIndex: 1 }],
      yAxis: [{}, { gridIndex: 1 }],
      grid: [{ bottom: "55%" }, { top: "55%" }],
      title: { text: "Price" },
      legend: { top: 0 },
      series: [],
    })
    expect(multiGrid.legend).toEqual({ top: 0 })

    // The legend still moves, but the spec's grid.top wins.
    const userGridTop = applyDefaults({
      xAxis: {},
      yAxis: {},
      title: { text: "Sales" },
      legend: { top: 0 },
      grid: { top: 120 },
      series: [],
    })
    expect(userGridTop.legend).toEqual({ top: legendBelowTitle })
    expect((userGridTop.grid as Record<string, unknown>).top).toBe(120)

    const unthemed = applyDefaults(
      {
        xAxis: {},
        yAxis: {},
        title: { text: "Sales" },
        legend: { top: 0 },
        series: [],
      },
      ""
    )
    expect(unthemed.legend).toEqual({ top: 0 })
    expect(unthemed.grid).toBeUndefined()
  })

  it("does not lift a legend the user pinned to the bottom", () => {
    const pinned = applyDefaults({
      xAxis: {},
      yAxis: {},
      legend: { data: ["a"], bottom: 0 },
      dataZoom: [{ type: "slider" }],
      series: [],
    })
    expect(pinned.legend).toEqual({ data: ["a"], bottom: 0 })

    const explicitBottom = applyDefaults({
      xAxis: {},
      yAxis: {},
      legend: { top: "bottom" },
      dataZoom: [{ type: "slider" }],
      series: [],
    })
    expect(explicitBottom.legend).toEqual({ top: "bottom" })
  })

  it("does not lift a legend when there is no bottom-anchored control", () => {
    const result = applyDefaults({
      xAxis: {},
      yAxis: {},
      legend: { data: ["a"] },
      series: [],
    })
    expect(result.legend).toEqual({ data: ["a"] })
    expect((result.grid as Record<string, unknown>).bottom).toBeUndefined()
    expect((result.grid as Record<string, unknown>).top).toBe(gridTop)
  })

  it("does not lift a legend when theme is not streamlit", () => {
    const result = applyDefaults(
      {
        xAxis: {},
        yAxis: {},
        legend: { data: ["a"] },
        dataZoom: [{ type: "slider" }],
        series: [],
      },
      ""
    )
    expect(result.legend).toEqual({ data: ["a"] })
    expect(result.grid).toBeUndefined()
  })

  it("stacks a slider dataZoom and a horizontal visualMap", () => {
    const visualMap = { orient: "horizontal", bottom: 0 }
    const result = applyDefaults({
      xAxis: {},
      yAxis: {},
      dataZoom: [{ type: "slider" }],
      visualMap,
      series: [],
    })

    const dataZoom = result.dataZoom as Array<Record<string, unknown>>
    expect(dataZoom[0].bottom).toBe(controlEdge)
    expect(result.visualMap).toEqual({
      orient: "horizontal",
      bottom: controlEdge + controlBand + controlGap,
    })
    expect(visualMap).toEqual({ orient: "horizontal", bottom: 0 })
    expect((result.grid as Record<string, unknown>).bottom).toBe(
      controlEdge + controlBand + controlGap + controlBand + controlGap
    )
  })

  it("leaves a user-offset visualMap unstacked", () => {
    const result = applyDefaults({
      xAxis: {},
      yAxis: {},
      dataZoom: [{ type: "slider" }],
      visualMap: { orient: "horizontal", bottom: 50 },
      series: [],
    })

    expect(result.visualMap).toEqual({ orient: "horizontal", bottom: 50 })
    expect((result.dataZoom as Array<Record<string, unknown>>)[0].bottom).toBe(
      undefined
    )
    expect((result.grid as Record<string, unknown>).bottom).toBeUndefined()
  })

  it("preserves a user grid.bottom over the stacked default", () => {
    const result = applyDefaults({
      xAxis: {},
      yAxis: {},
      dataZoom: [{ type: "slider" }],
      visualMap: { orient: "horizontal" },
      grid: { bottom: 12 },
      series: [],
    })
    expect((result.grid as Record<string, unknown>).bottom).toBe(12)
  })

  it("lifts the legend and stacks remaining bottom controls together", () => {
    const result = applyDefaults({
      xAxis: {},
      yAxis: {},
      legend: { data: ["a"] },
      dataZoom: [{ type: "slider" }],
      visualMap: { orient: "horizontal" },
      series: [],
    })

    expect(result.legend).toEqual({ data: ["a"], top: 0 })
    expect((result.dataZoom as Array<Record<string, unknown>>)[0].bottom).toBe(
      controlEdge
    )
    expect((result.visualMap as Record<string, unknown>).bottom).toBe(
      controlEdge + controlBand + controlGap
    )
    expect((result.grid as Record<string, unknown>).top).toBeUndefined()
    expect((result.grid as Record<string, unknown>).bottom).toBe(
      controlEdge + controlBand + controlGap + controlBand + controlGap
    )
  })

  it("stacks timeline below a slider dataZoom", () => {
    const result = applyDefaults({
      xAxis: {},
      yAxis: {},
      dataZoom: [{ type: "slider" }],
      timeline: { data: ["2015"] },
      series: [],
    })

    const timelineHeight = controlBand + convertRemToPx(theme.spacing.md)
    expect((result.timeline as Record<string, unknown>).bottom).toBe(
      controlEdge
    )
    expect((result.dataZoom as Array<Record<string, unknown>>)[0].bottom).toBe(
      controlEdge + timelineHeight + controlGap
    )
  })

  it("fills defaults inside baseOption for timeline specs", () => {
    const result = applyDefaults(
      {
        baseOption: { xAxis: {}, yAxis: {}, series: [] },
        options: [{ series: [{ data: [1] }] }],
      },
      STREAMLIT_THEME
    )

    // ECharts reads `aria`/`grid` from `baseOption`, so writing them at the top
    // level of a timeline spec would have no effect.
    const baseOption = result.baseOption as Record<string, unknown>
    expect(baseOption.aria).toEqual({ enabled: true })
    expect((baseOption.grid as Record<string, unknown>).left).toBe(gridLeft)
    expect(result.aria).toBeUndefined()
    expect(result.grid).toBeUndefined()
  })

  it("gives inside funnel labels the on-fill halo without overriding user label keys", () => {
    const insideLabel = { position: "inside", color: "#123456" }
    const result = applyDefaults({
      series: [
        { type: "funnel", data: [] },
        { type: "funnel", label: { position: "outer" }, data: [] },
        { type: "funnel", label: insideLabel, data: [] },
      ],
    })

    const series = result.series as Array<{ label?: Record<string, unknown> }>
    // Outside labels keep the theme's plain body label style.
    expect(series[0].label).toBeUndefined()
    expect(series[1].label).toEqual({ position: "outer" })
    // The user's label color wins, and the halo fills the remaining keys.
    expect(series[2].label).toEqual({
      position: "inside",
      color: "#123456",
      textBorderColor: theme.colors.white,
      textBorderWidth: 2,
    })
    expect(insideLabel).toEqual({ position: "inside", color: "#123456" })
  })

  it("gives inside pie labels the halo but keeps a donut center label plain", () => {
    const centerLabel = { position: "center" }
    const result = applyDefaults({
      series: [
        { type: "pie", label: { position: "inner" }, data: [] },
        { type: "pie", label: centerLabel, data: [] },
        // Must NOT happen: a series type without inside labels gets the halo.
        { type: "bar", label: { position: "inside" }, data: [] },
      ],
    })

    const series = result.series as Array<{ label: Record<string, unknown> }>
    expect(series[0].label).toEqual({
      position: "inner",
      color: theme.colors.gray100,
      textBorderColor: theme.colors.white,
      textBorderWidth: 2,
    })
    // The center label sits in the donut hole, on the app background.
    expect(series[1].label).toBe(centerLabel)
    expect(series[2].label).toEqual({ position: "inside" })
  })

  it("gives inside funnel data item labels the halo under user series label keys", () => {
    const outsideData = [{ name: "A", value: 1 }, 2]
    const insideItem = { name: "B", value: 1, label: { position: "center" } }
    const result = applyDefaults({
      series: [
        { type: "funnel", data: outsideData },
        {
          type: "funnel",
          label: { color: "#123456" },
          data: [{ name: "A", value: 2 }, insideItem, 3],
        },
      ],
    })

    const series = result.series as Array<{ data: unknown[] }>
    // A funnel without inside item labels keeps its data array.
    expect(series[0].data).toBe(outsideData)
    // The item inherits the user's series label color, so the halo adds only
    // the border keys.
    expect(series[1].data[1]).toEqual({
      ...insideItem,
      label: {
        position: "center",
        textBorderColor: theme.colors.white,
        textBorderWidth: 2,
      },
    })
    expect(series[1].data[0]).toEqual({ name: "A", value: 2 })
    expect(series[1].data[2]).toBe(3)
    expect(insideItem.label).toEqual({ position: "center" })
  })

  it("styles inside funnel labels in timeline variants, not when theme is None", () => {
    const funnel = { type: "funnel", label: { position: "center" }, data: [] }
    const typelessTick = { series: [{ label: { position: "inside" } }] }
    const result = applyDefaults({
      baseOption: { series: [funnel] },
      options: [{ series: [funnel] }, typelessTick],
    })

    const labelOf = (target: unknown): Record<string, unknown> =>
      (target as { series: Array<{ label: Record<string, unknown> }> })
        .series[0].label
    expect(labelOf(result.baseOption).textBorderWidth).toBe(2)
    expect(labelOf((result.options as unknown[])[0]).textBorderColor).toBe(
      theme.colors.white
    )
    // A per-tick override without `type` merges into a series by index, so
    // the pass can't tell it is a funnel and leaves it as written.
    expect((result.options as unknown[])[1]).toEqual(typelessTick)

    const unthemed = applyDefaults({ series: [funnel] }, "")
    expect((unthemed.series as unknown[])[0]).toBe(funnel)
  })

  it("drops the breadcrumb room only from a treemap without a breadcrumb", () => {
    const shown = { type: "treemap", data: [] }
    const pinned = {
      type: "treemap",
      breadcrumb: { show: false },
      bottom: 30,
      data: [],
    }
    const sized = {
      type: "treemap",
      breadcrumb: { show: false },
      height: 100,
      data: [],
    }
    const hidden = { type: "treemap", breadcrumb: { show: false }, data: [] }
    const result = applyDefaults({
      series: [shown, pinned, sized, hidden],
    })

    const series = result.series as Array<Record<string, unknown>>
    // The theme covers a treemap with a breadcrumb.
    expect(series[0]).toBe(shown)
    // Must NOT happen: a spec bottom or height is rewritten.
    expect(series[1]).toBe(pinned)
    expect(series[2]).toBe(sized)
    expect(series[3]).toEqual({
      ...hidden,
      bottom: convertRemToPx(theme.spacing.sm),
    })

    const unthemed = applyDefaults({ series: [hidden] }, "")
    expect((unthemed.series as unknown[])[0]).toBe(hidden)
  })

  it("moves a treemap's top inset below a top title or breadcrumb", () => {
    const inset = convertRemToPx(theme.spacing.sm)
    const breadcrumbRoom = inset + 22 + inset
    const plain = { type: "treemap", data: [] }
    const topBreadcrumb = { type: "treemap", breadcrumb: { top: 0 }, data: [] }
    const pinnedTop = { type: "treemap", top: 30, data: [] }

    const titled = applyDefaults({
      title: { text: "Files" },
      series: [plain, topBreadcrumb, pinnedTop],
    })
    const titledSeries = titled.series as Array<Record<string, unknown>>
    expect(titledSeries[0]).toEqual({ ...plain, top: legendBelowTitle })
    // A top breadcrumb takes the breadcrumb room from the bottom to the top.
    expect(titledSeries[1]).toEqual({
      ...topBreadcrumb,
      top: breadcrumbRoom,
      bottom: inset,
    })
    // Must NOT happen: a spec top is rewritten.
    expect(titledSeries[2]).toBe(pinnedTop)

    const timeline = applyDefaults({
      baseOption: { title: { text: "Files" }, timeline: {} },
      options: [{ series: [plain] }],
    })
    expect(
      (timeline.options as Array<{ series: unknown[] }>)[0].series
    ).toEqual([{ ...plain, top: legendBelowTitle }])

    const bottomTitle = applyDefaults({
      title: { text: "Files", bottom: 0 },
      series: [plain],
    })
    expect((bottomTitle.series as unknown[])[0]).toBe(plain)
  })

  describe("mark colors", () => {
    const markOf = (
      result: EChartsOptionObject,
      key: "markLine" | "markArea",
      seriesIndex = 0
    ): Record<string, unknown> =>
      (result.series as Array<Record<string, unknown>>)[seriesIndex][
        key
      ] as Record<string, unknown>

    it("copies an explicit series color onto marks without their own", () => {
      const series = {
        type: "line",
        data: [],
        itemStyle: { color: "#e45756" },
        markLine: { symbol: "none", data: [{ xAxis: 1 }] },
        markArea: {
          itemStyle: { borderWidth: 1 },
          data: [[{ xAxis: 0 }, { xAxis: 1 }]],
        },
      }
      const result = applyDefaults({ series: [series] })

      expect(markOf(result, "markLine")).toEqual({
        symbol: "none",
        data: [{ xAxis: 1 }],
        itemStyle: { color: "#e45756" },
      })
      expect(markOf(result, "markArea").itemStyle).toEqual({
        borderWidth: 1,
        color: "rgba(228,87,86,0.4)",
      })
      // The spec isn't mutated.
      expect(series.markLine).toEqual({ symbol: "none", data: [{ xAxis: 1 }] })
    })

    it("uses a series-level color when itemStyle sets none", () => {
      const result = applyDefaults({
        series: [
          { type: "line", color: "#e45756", markLine: { data: [] } },
          { type: "line", color: ["#29b09d", "red"], markArea: { data: [] } },
          {
            type: "line",
            color: "red",
            itemStyle: { color: "#e45756" },
            markLine: { data: [] },
          },
        ],
      })

      expect(markOf(result, "markLine").itemStyle).toEqual({
        color: "#e45756",
      })
      // A palette's first entry is the series color.
      expect(markOf(result, "markArea", 1).itemStyle).toEqual({
        color: "rgba(41,176,157,0.4)",
      })
      expect(markOf(result, "markLine", 2).itemStyle).toEqual({
        color: "#e45756",
      })
    })

    it("leaves own mark colors, uncolored series, and unthemed charts alone, and copies gradients as is", () => {
      const ownColor = {
        type: "line",
        itemStyle: { color: "#e45756" },
        markLine: { itemStyle: { color: "green" }, data: [{ xAxis: 1 }] },
        markArea: { itemStyle: { color: "blue" }, data: [] },
      }
      const noColor = {
        type: "line",
        markLine: { data: [{ xAxis: 1 }] },
      }
      const gradient = {
        type: "line",
        itemStyle: { color: { type: "linear", colorStops: [] } },
        markArea: { data: [] },
      }
      const result = applyDefaults({ series: [ownColor, noColor, gradient] })

      const resultSeries = result.series as unknown[]
      expect(resultSeries[0]).toBe(ownColor)
      expect(resultSeries[1]).toBe(noColor)
      // A non-string color can't take an alpha, so it's copied as is.
      expect(markOf(result, "markArea", 2).itemStyle).toEqual({
        color: gradient.itemStyle.color,
      })

      const unthemed = applyDefaults(
        { series: [{ ...ownColor, markLine: { data: [] } }] },
        ""
      )
      expect(markOf(unthemed, "markLine")).toEqual({ data: [] })
    })
  })

  describe("area fill", () => {
    const areaStyleOf = (
      result: EChartsOptionObject,
      seriesIndex = 0
    ): unknown =>
      (result.series as Array<Record<string, unknown>>)[seriesIndex].areaStyle

    it("softens the fill of unstacked areas", () => {
      const result = applyDefaults({
        xAxis: { type: "category" },
        yAxis: { type: "value" },
        series: [
          { type: "line", areaStyle: {}, data: [1] },
          { type: "line", stack: "", areaStyle: { origin: "end" }, data: [1] },
        ],
      })

      expect(areaStyleOf(result, 0)).toEqual({ opacity: 0.2 })
      expect(areaStyleOf(result, 1)).toEqual({ origin: "end", opacity: 0.2 })
    })

    it("keeps stacked areas, user fills, and plain lines as written", () => {
      const series = [
        { type: "line", stack: "total", areaStyle: {}, data: [1] },
        { type: "line", areaStyle: { opacity: 0.5 }, data: [1] },
        { type: "line", areaStyle: { color: "rgba(0,0,0,0.3)" }, data: [1] },
        { type: "line", data: [1] },
        { type: "bar", areaStyle: {}, data: [1] },
      ]
      const result = applyDefaults({
        xAxis: { type: "category" },
        yAxis: { type: "value" },
        series,
      })

      const resultSeries = result.series as unknown[]
      series.forEach((entry, index) => {
        expect(resultSeries[index]).toBe(entry)
      })
      // ECharts draws any line with an `areaStyle` as an area, so a plain
      // line must not get one.
      expect(areaStyleOf(result, 3)).toBeUndefined()

      const unthemed = applyDefaults(
        { series: [{ type: "line", areaStyle: {}, data: [1] }] },
        ""
      )
      expect(areaStyleOf(unthemed)).toEqual({})
    })

    it("softens areas in timeline ticks", () => {
      const result = applyDefaults({
        baseOption: { timeline: { data: ["a"] } },
        options: [{ series: [{ type: "line", areaStyle: {}, data: [1] }] }],
      })

      const tick = (result.options as EChartsOptionObject[])[0]
      expect(areaStyleOf(tick)).toEqual({ opacity: 0.2 })
    })
  })

  describe("markLine labels", () => {
    const markLineData = (
      result: EChartsOptionObject,
      seriesIndex = 0
    ): unknown[] =>
      (
        (result.series as Array<Record<string, unknown>>)[seriesIndex]
          .markLine as { data: unknown[] }
      ).data

    it("keeps horizontal line labels inside the plot", () => {
      const target = { yAxis: 0.04, name: "target" }
      const result = applyDefaults({
        xAxis: { type: "time" },
        yAxis: { type: "value" },
        series: [
          {
            type: "line",
            markLine: {
              label: { formatter: "{b}" },
              data: [
                target,
                { xAxis: "2026-01-02", name: "deploy" },
                { type: "average" },
                { yAxis: 1, label: { color: "red" } },
              ],
            },
          },
        ],
      })

      expect(markLineData(result)).toEqual([
        { ...target, label: { position: "insideEndTop" } },
        // A vertical line's end label sits above the plot.
        { xAxis: "2026-01-02", name: "deploy" },
        { type: "average", label: { position: "insideEndTop" } },
        { yAxis: 1, label: { color: "red", position: "insideEndTop" } },
      ])
      expect(target).toEqual({ yAxis: 0.04, name: "target" })
      // The markLine's own label keys stay as written.
      expect(
        (
          (result.series as Array<Record<string, unknown>>)[0].markLine as {
            label: unknown
          }
        ).label
      ).toEqual({ formatter: "{b}" })
    })

    it("keeps author label positions and leaves segments alone", () => {
      const segment = [{ coord: [0, 1] }, { coord: [1, 2] }]
      const positioned = { yAxis: 1, label: { position: "middle" } }
      const statByDim = { type: "max", valueDim: "x" }
      const series = [
        {
          type: "line",
          markLine: { data: [segment, positioned, statByDim] },
        },
        {
          type: "line",
          markLine: { label: { position: "start" }, data: [{ yAxis: 1 }] },
        },
        {
          type: "line",
          coordinateSystem: "polar",
          markLine: { data: [{ yAxis: 1 }] },
        },
      ]
      const result = applyDefaults({
        xAxis: { type: "category" },
        yAxis: { type: "value" },
        series,
      })

      const resultSeries = result.series as unknown[]
      expect(resultSeries[0]).toBe(series[0])
      expect(resultSeries[1]).toBe(series[1])
      expect(resultSeries[2]).toBe(series[2])

      const unthemed = applyDefaults(
        {
          xAxis: { type: "category" },
          yAxis: { type: "value" },
          series: [{ type: "line", markLine: { data: [{ yAxis: 1 }] } }],
        },
        ""
      )
      expect(markLineData(unthemed)).toEqual([{ yAxis: 1 }])
    })

    it.each([
      [
        "a horizontal bar chart",
        { type: "value" },
        { type: "category", data: ["A"] },
        false,
      ],
      ["a category x axis", { data: ["A"] }, { type: "value" }, true],
      ["two value axes", { type: "value" }, {}, true],
      ["a time y axis", { type: "value" }, { type: "time" }, false],
      ["several y axes", { type: "category" }, [{}, {}], false],
    ])(
      "orients statistic lines on %s like ECharts",
      (_name, xAxis, yAxis, horizontal) => {
        const result = applyDefaults({
          xAxis,
          yAxis,
          series: [
            {
              type: "bar",
              markLine: { data: [{ type: "average" }, { xAxis: 1 }] },
            },
          ],
        })

        expect(markLineData(result)[0]).toEqual(
          horizontal
            ? { type: "average", label: { position: "insideEndTop" } }
            : { type: "average" }
        )
        // An `xAxis` entry is always a vertical line.
        expect(markLineData(result)[1]).toEqual({ xAxis: 1 })
      }
    )

    it("labels a category line on a horizontal bar chart inside the plot", () => {
      const result = applyDefaults({
        xAxis: { type: "value" },
        yAxis: { type: "category", data: ["A", "B"] },
        series: [{ type: "bar", markLine: { data: [{ yAxis: "B" }] } }],
      })

      expect(markLineData(result)).toEqual([
        { yAxis: "B", label: { position: "insideEndTop" } },
      ])
    })

    it("labels horizontal lines in timeline variants", () => {
      const markLine = { data: [{ type: "max" }] }
      const result = applyDefaults({
        baseOption: {
          xAxis: { type: "category" },
          yAxis: { type: "value" },
          series: [{ type: "line", markLine }],
        },
        options: [{ series: [{ markLine: { data: [{ yAxis: 2 }] } }] }],
      })

      const expected = { label: { position: "insideEndTop" } }
      expect(markLineData(result.baseOption as EChartsOptionObject)).toEqual([
        { type: "max", ...expected },
      ])
      expect(
        markLineData((result.options as EChartsOptionObject[])[0])
      ).toEqual([{ yAxis: 2, ...expected }])
    })
  })

  it("leaves an array of grids untouched", () => {
    const grids = [{ left: 1 }, { left: 2 }]
    const result = applyDefaults(
      { xAxis: [{}, {}], grid: grids, series: [] },
      STREAMLIT_THEME
    )
    expect(result.grid).toBe(grids)
  })

  it("never injects a tooltip formatter or changes renderMode (XSS-safe)", () => {
    const option = {
      xAxis: { type: "category", data: ["A"] },
      yAxis: { type: "value" },
      tooltip: { trigger: "axis" },
      series: [
        {
          type: "bar",
          data: [{ value: 1, name: "<img src=x onerror=alert(1)>" }],
        },
      ],
    }
    const result = applyDefaults(option, STREAMLIT_THEME)

    // Leave the option tooltip untouched. Shortening is a theme valueFormatter
    // that returns plain text (ECharts escapes it), not an HTML formatter here.
    expect(result.tooltip).toBe(option.tooltip)
    expect(result.tooltip).toEqual({ trigger: "axis" })
    const tooltip = result.tooltip as Record<string, unknown>
    expect(tooltip.formatter).toBeUndefined()
    expect(tooltip.renderMode).toBeUndefined()

    // The malicious payload survives verbatim (ECharts escapes it at render).
    const series = result.series as Array<Record<string, unknown>>
    const data = series[0].data as Array<Record<string, unknown>>
    expect(data[0].name).toBe("<img src=x onerror=alert(1)>")
  })
})

describe("applyAltToOption", () => {
  it("forces aria.enabled and sets label.description", () => {
    const result = applyAltToOption(
      { aria: { enabled: false }, series: [] },
      "Accessible chart name"
    )

    expect(result.aria).toEqual({
      enabled: true,
      label: { enabled: true, description: "Accessible chart name" },
    })
  })

  it("forces label.enabled when an author disables it", () => {
    const result = applyAltToOption(
      {
        series: [],
        aria: { label: { enabled: false, description: "Author silenced" } },
      },
      "Streamlit alt"
    )

    expect(result.aria).toEqual({
      enabled: true,
      label: { enabled: true, description: "Streamlit alt" },
    })
  })

  it("writes aria onto baseOption for timeline specs", () => {
    const result = applyAltToOption(
      {
        baseOption: { series: [] },
        options: [{ series: [] }],
      },
      "Timeline chart name"
    )

    expect(result.baseOption).toEqual({
      series: [],
      aria: {
        enabled: true,
        label: { enabled: true, description: "Timeline chart name" },
      },
    })
    expect(result.aria).toBeUndefined()
    expect(result.options).toEqual([
      {
        series: [],
        aria: {
          enabled: true,
          label: { enabled: true, description: "Timeline chart name" },
        },
      },
    ])
  })

  it("overrides aria on timeline option ticks", () => {
    const result = applyAltToOption(
      {
        baseOption: {
          series: [],
          aria: { enabled: false, label: { description: "Base author" } },
        },
        options: [
          {
            series: [],
            aria: {
              enabled: false,
              label: { description: "Tick author" },
            },
          },
        ],
      },
      "Streamlit alt"
    )

    expect((result.baseOption as Record<string, unknown>).aria).toEqual({
      enabled: true,
      label: { enabled: true, description: "Streamlit alt" },
    })
    expect((result.options as Array<Record<string, unknown>>)[0].aria).toEqual(
      {
        enabled: true,
        label: { enabled: true, description: "Streamlit alt" },
      }
    )
  })

  it("overrides aria on media option overlays", () => {
    const result = applyAltToOption(
      {
        series: [],
        media: [
          {
            query: { maxWidth: 500 },
            option: {
              series: [],
              aria: {
                enabled: false,
                label: { description: "Narrow author" },
              },
            },
          },
        ],
      },
      "Streamlit alt"
    )

    expect(result.aria).toEqual({
      enabled: true,
      label: { enabled: true, description: "Streamlit alt" },
    })
    expect(
      (
        (result.media as Array<Record<string, unknown>>)[0].option as Record<
          string,
          unknown
        >
      ).aria
    ).toEqual({
      enabled: true,
      label: { enabled: true, description: "Streamlit alt" },
    })
  })
})

describe("withDefaultSeriesCursor", () => {
  it("uses a default cursor only for series without one", () => {
    const configured = withDefaultSeriesCursor({
      series: [
        { type: "bar", data: [1] },
        { type: "line", data: [2], cursor: "crosshair" },
      ],
    })
    const series = configured.series as Array<Record<string, unknown>>
    expect(series[0].cursor).toBe("default")
    expect(series[1].cursor).toBe("crosshair")

    const single = withDefaultSeriesCursor({
      series: { type: "pie", data: [] },
    })
    expect((single.series as Record<string, unknown>).cursor).toBe("default")

    const noSeries = {}
    expect(withDefaultSeriesCursor(noSeries)).toBe(noSeries)
  })

  it("applies the default cursor inside timeline baseOption and options", () => {
    const configured = withDefaultSeriesCursor({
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

  it("applies the default cursor inside media option overrides", () => {
    const configured = withDefaultSeriesCursor({
      series: [{ type: "bar", data: [1] }],
      media: [
        { query: { maxWidth: 500 }, option: { series: [{ type: "line" }] } },
      ],
    })

    expect(
      (
        (
          (configured.media as Array<Record<string, unknown>>)[0]
            .option as Record<string, unknown>
        ).series as Array<Record<string, unknown>>
      )[0].cursor
    ).toBe("default")
  })
})

describe("optionHasWheelRoam", () => {
  it("detects wheel roam on geo, map, and graph", () => {
    expect(optionHasWheelRoam({ geo: { roam: true } })).toBe(true)
    expect(optionHasWheelRoam({ geo: [{ roam: "scale" }] })).toBe(true)
    expect(
      optionHasWheelRoam({
        series: [{ type: "map", roam: "zoom" }],
      })
    ).toBe(true)
    expect(
      optionHasWheelRoam({
        series: { type: "graph", roam: true },
      })
    ).toBe(true)
    expect(
      optionHasWheelRoam({
        baseOption: { geo: { roam: true } },
      })
    ).toBe(true)
  })

  it("counts a treemap's default roam and explicit wheel roam", () => {
    expect(optionHasWheelRoam({ series: [{ type: "treemap" }] })).toBe(true)
    expect(
      optionHasWheelRoam({ series: [{ type: "treemap", roam: "scale" }] })
    ).toBe(true)
    expect(
      optionHasWheelRoam({ series: [{ type: "treemap", roam: false }] })
    ).toBe(false)
    expect(
      optionHasWheelRoam({ series: [{ type: "treemap", roam: "move" }] })
    ).toBe(false)
    expect(
      optionHasWheelRoam({ series: [{ type: "treemap", roam: "pan" }] })
    ).toBe(false)
    expect(
      optionHasWheelRoam({ baseOption: { series: [{ type: "treemap" }] } })
    ).toBe(true)
  })

  it("counts tree and sankey only when they opt into wheel roam", () => {
    expect(optionHasWheelRoam({ series: [{ type: "tree" }] })).toBe(false)
    expect(optionHasWheelRoam({ series: [{ type: "sankey" }] })).toBe(false)
    expect(optionHasWheelRoam({ series: [{ type: "graph" }] })).toBe(false)
    expect(
      optionHasWheelRoam({ series: [{ type: "tree", roam: "zoom" }] })
    ).toBe(true)
    expect(
      optionHasWheelRoam({ series: [{ type: "sankey", roam: true }] })
    ).toBe(true)
    expect(
      optionHasWheelRoam({ series: [{ type: "sankey", roam: "move" }] })
    ).toBe(false)
  })

  it("ignores drag-only roam and charts without it", () => {
    expect(optionHasWheelRoam(null)).toBe(false)
    expect(optionHasWheelRoam({ geo: { roam: false } })).toBe(false)
    expect(optionHasWheelRoam({ geo: { roam: "move" } })).toBe(false)
    expect(optionHasWheelRoam({ geo: { roam: "pan" } })).toBe(false)
    expect(
      optionHasWheelRoam({
        series: [{ type: "map", roam: "move" }],
      })
    ).toBe(false)
    expect(
      optionHasWheelRoam({
        series: [{ type: "line", roam: true }],
      })
    ).toBe(false)
    expect(optionHasWheelRoam({ dataZoom: [{ type: "inside" }] })).toBe(false)
  })

  it("skips settle only for a pinch", () => {
    const roam = { geo: { roam: true } }
    const pinch = { shiftKey: false, ctrlKey: true, altKey: false }
    const plain = { shiftKey: false, ctrlKey: false, altKey: false }
    expect(wheelRoamSkipsSettle(roam, pinch)).toBe(true)
    expect(wheelRoamSkipsSettle(roam, plain)).toBe(false)
    expect(wheelRoamSkipsSettle({ geo: { roam: "move" } }, pinch)).toBe(false)
    expect(
      wheelRoamSkipsSettle({ series: [{ type: "treemap" }] }, pinch)
    ).toBe(true)
    expect(wheelRoamSkipsSettle(null, pinch)).toBe(false)
  })
})

describe("insideDataZoomConsumesWheelEvent", () => {
  const noModifiers = { shiftKey: false, ctrlKey: false, altKey: false }
  const shift = { shiftKey: true, ctrlKey: false, altKey: false }
  const ctrl = { shiftKey: false, ctrlKey: true, altKey: false }
  const alt = { shiftKey: false, ctrlKey: false, altKey: true }

  it("consumes unmodified wheel when zoomOnMouseWheel defaults to true", () => {
    const option = { dataZoom: [{ type: "inside" }] }
    expect(insideDataZoomConsumesWheelEvent(option, noModifiers)).toBe(true)
    expect(insideDataZoomConsumesWheelEvent(option, shift)).toBe(true)
  })

  it("consumes wheel only with the configured modifier", () => {
    const option = {
      dataZoom: [{ type: "inside", zoomOnMouseWheel: "shift" as const }],
    }
    expect(insideDataZoomConsumesWheelEvent(option, noModifiers)).toBe(false)
    expect(insideDataZoomConsumesWheelEvent(option, shift)).toBe(true)
    expect(insideDataZoomConsumesWheelEvent(option, ctrl)).toBe(false)

    expect(
      insideDataZoomConsumesWheelEvent(
        { dataZoom: [{ type: "inside", zoomOnMouseWheel: "ctrl" }] },
        ctrl
      )
    ).toBe(true)
    expect(
      insideDataZoomConsumesWheelEvent(
        { dataZoom: [{ type: "inside", zoomOnMouseWheel: "alt" }] },
        alt
      )
    ).toBe(true)
  })

  it("consumes wheel for moveOnMouseWheel when zoom is off", () => {
    const option = {
      dataZoom: [
        { type: "inside", zoomOnMouseWheel: false, moveOnMouseWheel: true },
      ],
    }
    expect(insideDataZoomConsumesWheelEvent(option, noModifiers)).toBe(true)
  })
})

describe("insideDataZoomCapturesWheel", () => {
  it("is true when ECharts will register a wheel handler", () => {
    expect(
      insideDataZoomCapturesWheel({ dataZoom: [{ type: "inside" }] })
    ).toBe(true)
    // ECharts 6 still calls preventDefault when zoomOnMouseWheel is false.
    expect(
      insideDataZoomCapturesWheel({
        dataZoom: [{ type: "inside", zoomOnMouseWheel: false }],
      })
    ).toBe(true)
    expect(
      insideDataZoomCapturesWheel({
        dataZoom: [{ type: "inside", zoomOnMouseWheel: "shift" }],
      })
    ).toBe(true)
  })

  it("is false when ECharts does not install a wheel handler", () => {
    expect(insideDataZoomCapturesWheel(null)).toBe(false)
    expect(
      insideDataZoomCapturesWheel({ dataZoom: [{ type: "slider" }] })
    ).toBe(false)
    expect(
      insideDataZoomCapturesWheel({
        dataZoom: [{ type: "inside", disabled: true }],
      })
    ).toBe(false)
    expect(
      insideDataZoomCapturesWheel({
        dataZoom: [{ type: "inside", zoomLock: true }],
      })
    ).toBe(false)
  })
})

describe("insideDataZoomWheelSkipsSettle", () => {
  const noModifiers = { shiftKey: false, ctrlKey: false, altKey: false }
  const shift = { shiftKey: true, ctrlKey: false, altKey: false }
  const ctrl = { shiftKey: false, ctrlKey: true, altKey: false }
  const alt = { shiftKey: false, ctrlKey: false, altKey: true }

  it("treats pinch as immediate zoom when the wheel is not modifier-gated", () => {
    const option = { dataZoom: [{ type: "inside" }] }
    expect(insideDataZoomWheelSkipsSettle(option, noModifiers)).toBe(false)
    expect(insideDataZoomWheelSkipsSettle(option, ctrl)).toBe(true)
    expect(insideDataZoomWheelSkipsSettle(option, shift)).toBe(false)
  })

  it("skips settle only for the configured modifier", () => {
    expect(
      insideDataZoomWheelSkipsSettle(
        { dataZoom: [{ type: "inside", zoomOnMouseWheel: "shift" }] },
        shift
      )
    ).toBe(true)
    expect(
      insideDataZoomWheelSkipsSettle(
        { dataZoom: [{ type: "inside", zoomOnMouseWheel: "shift" }] },
        ctrl
      )
    ).toBe(false)
    expect(
      insideDataZoomWheelSkipsSettle(
        { dataZoom: [{ type: "inside", zoomOnMouseWheel: "alt" }] },
        alt
      )
    ).toBe(true)
  })

  it("treats pinch as immediate when pan is on and zoom is off", () => {
    expect(
      insideDataZoomWheelSkipsSettle(
        {
          dataZoom: [
            {
              type: "inside",
              zoomOnMouseWheel: false,
              moveOnMouseWheel: true,
            },
          ],
        },
        ctrl
      )
    ).toBe(true)
  })
})
