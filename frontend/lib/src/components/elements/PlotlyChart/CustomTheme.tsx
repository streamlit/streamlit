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

import { merge } from "lodash-es"
import { getLogger } from "loglevel"

import {
  getBlue80,
  getDecreasingRed,
  getIncreasingGreen,
} from "~lib/theme/getColors"
import type { EmotionTheme } from "~lib/theme/types"
import { convertRemToPx } from "~lib/theme/utils"
import { ensureError } from "~lib/util/ErrorHandling"
import { notNullOrUndefined } from "~lib/util/utils"

const LOG = getLogger("PlotlyChart:CustomTheme")

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

/** Plotly accepts `layout.title` as a string or `{ text, ... }`. */
function plotlyTitleObject(title: unknown): Record<string, unknown> {
  if (typeof title === "string") {
    return { text: title }
  }
  if (isRecord(title)) {
    return title
  }
  return {}
}

/**
 * Length of a `<b>` / `<b ...>` open tag at `i`, or 0 if there isn't one.
 * Rejects lookalikes such as `<br>` and `<button>`.
 */
function boldOpenTagLength(titleText: string, i: number): number {
  if (!titleText.startsWith("<b", i)) {
    return 0
  }
  const afterB = titleText[i + 2]
  if (afterB === ">") {
    return 3
  }
  if (
    afterB !== " " &&
    afterB !== "\t" &&
    afterB !== "\n" &&
    afterB !== "\r"
  ) {
    return 0
  }
  const gt = titleText.indexOf(">", i + 3)
  return gt === -1 ? 0 : gt - i + 1
}

/**
 * True when `titleText` is a single outer `<b>...</b>` whose matching close is
 * the end of the string. Separate sections like `<b>A</b> B <b>C</b>` are not.
 */
function isFullyWrappedInBold(titleText: string): boolean {
  if (boldOpenTagLength(titleText, 0) === 0 || !titleText.endsWith("</b>")) {
    return false
  }
  let depth = 0
  for (let i = 0; i < titleText.length;) {
    const openLen = boldOpenTagLength(titleText, i)
    if (openLen > 0) {
      depth += 1
      i += openLen
      continue
    }
    if (titleText.startsWith("</b>", i)) {
      depth -= 1
      i += 4
      if (depth === 0) {
        return i === titleText.length
      }
      continue
    }
    i += 1
  }
  return false
}

/**
 * Wraps a Plotly title in `<b>...</b>` for the Streamlit theme, without nesting
 * when `applyStreamlitTheme` runs again (theme switches, remount restores).
 */
function withStreamlitBoldTitle(titleText: string): string {
  if (isFullyWrappedInBold(titleText)) {
    return titleText
  }
  return `<b>${titleText}</b>`
}

/**
 * This applies general layout changes to things such as x axis,
 * y axis, legends, titles, grid changes, background, etc.
 * @param layout - spec.layout.template.layout
 * @param theme - Theme from useEmotionTheme()
 */
export function applyStreamlitThemeTemplateLayout(
  layout: Record<string, unknown>,
  theme: EmotionTheme
): void {
  const { genericFonts, colors, fontSizes } = theme
  // Secondary text and lines derive from the theme's text color so charts
  // follow a custom `textColor`, like other secondary text in the app.
  const secondaryTextColor = colors.fadedText70
  const lineColor = colors.fadedText05

  const streamlitTheme = {
    font: {
      color: secondaryTextColor,
      family: genericFonts.bodyFont,
      size: convertRemToPx(fontSizes.twoSm),
      weight: theme.fontWeights.normal,
    },
    title: {
      color: colors.headingColor,
      subtitleColor: colors.bodyText,
      font: {
        family: genericFonts.headingFont,
        size: convertRemToPx(fontSizes.md),
        color: colors.headingColor,
      },
      pad: {
        l: convertRemToPx(theme.spacing.twoXS),
      },
      xanchor: "left",
      x: 0,
    },
    legend: {
      title: {
        font: {
          size: convertRemToPx(fontSizes.twoSm),
          color: secondaryTextColor,
        },
        side: "top",
      },
      valign: "top",
      bordercolor: colors.transparent,
      borderwidth: 0,
      font: {
        size: convertRemToPx(fontSizes.twoSm),
        color: colors.bodyText,
      },
    },
    paper_bgcolor: colors.bgColor,
    plot_bgcolor: colors.bgColor,
    yaxis: {
      ticklabelposition: "outside",
      zerolinecolor: lineColor,
      title: {
        font: {
          color: secondaryTextColor,
          size: convertRemToPx(fontSizes.sm),
        },
        standoff: convertRemToPx(theme.spacing.twoXL),
      },
      tickcolor: lineColor,
      tickfont: {
        color: secondaryTextColor,
        size: convertRemToPx(fontSizes.twoSm),
      },
      gridcolor: lineColor,
      minor: {
        gridcolor: lineColor,
      },
      automargin: true,
    },
    xaxis: {
      zerolinecolor: lineColor,
      gridcolor: lineColor,
      showgrid: false,
      tickfont: {
        color: secondaryTextColor,
        size: convertRemToPx(fontSizes.twoSm),
      },
      tickcolor: lineColor,
      title: {
        font: {
          color: secondaryTextColor,
          size: convertRemToPx(fontSizes.sm),
        },
        standoff: convertRemToPx(theme.spacing.xl),
      },
      minor: {
        gridcolor: lineColor,
      },
      zeroline: false,
      automargin: true,
      rangeselector: {
        bgcolor: colors.bgColor,
        bordercolor: lineColor,
        // eslint-disable-next-line streamlit-custom/no-hardcoded-theme-values
        borderwidth: 1,
        x: 0,
      },
    },
    margin: {
      pad: convertRemToPx(theme.spacing.sm),
      r: 0,
      l: 0,
    },
    hoverlabel: {
      bgcolor: colors.bgColor,
      bordercolor: colors.borderColor,
      font: {
        color: secondaryTextColor,
        family: genericFonts.bodyFont,
        size: convertRemToPx(fontSizes.twoSm),
      },
    },
    coloraxis: {
      colorbar: {
        thickness: 16,
        xpad: convertRemToPx(theme.spacing.twoXL),
        ticklabelposition: "outside",
        outlinecolor: colors.transparent,
        outlinewidth: 8,
        len: 0.75,
        y: 0.5745,
        title: {
          font: {
            color: secondaryTextColor,
            size: convertRemToPx(fontSizes.sm),
          },
        },
        tickfont: {
          color: secondaryTextColor,
          size: convertRemToPx(fontSizes.twoSm),
        },
      },
    },
    // Ternary plots use the secondary text color for grid and axis lines,
    // keeping them stronger than the faint cartesian gridlines.
    ternary: {
      gridcolor: secondaryTextColor,
      bgcolor: colors.bgColor,
      title: {
        font: {
          family: genericFonts.bodyFont,
          size: convertRemToPx(fontSizes.sm),
        },
      },
      color: secondaryTextColor,
      aaxis: {
        gridcolor: secondaryTextColor,
        linecolor: secondaryTextColor,
        tickfont: {
          family: genericFonts.bodyFont,
          size: convertRemToPx(fontSizes.twoSm),
        },
      },
      baxis: {
        linecolor: secondaryTextColor,
        gridcolor: secondaryTextColor,
        tickfont: {
          family: genericFonts.bodyFont,
          size: convertRemToPx(fontSizes.twoSm),
        },
      },
      caxis: {
        linecolor: secondaryTextColor,
        gridcolor: secondaryTextColor,
        tickfont: {
          family: genericFonts.bodyFont,
          size: convertRemToPx(fontSizes.twoSm),
        },
      },
    },
  }

  merge(layout, streamlitTheme)
}

/**
 * Replace the colors that we are using from streamlit_plotly_theme.py.
 * This is done so that we change colors based on the background color
 * as the backend has no idea of the background color.
 * @param spec the spec that we want to update
 * @param theme
 * @param elementTheme element.theme
 * @returns the updated spec with the correct theme colors
 */
function replaceCategoricalColors(
  spec: string,
  theme: EmotionTheme,
  elementTheme: string
): string {
  // All the placeholder constants defined here are matching the placeholders in the python implementation.
  const CATEGORY_0 = "#000001"
  const CATEGORY_1 = "#000002"
  const CATEGORY_2 = "#000003"
  const CATEGORY_3 = "#000004"
  const CATEGORY_4 = "#000005"
  const CATEGORY_5 = "#000006"
  const CATEGORY_6 = "#000007"
  const CATEGORY_7 = "#000008"
  const CATEGORY_8 = "#000009"
  const CATEGORY_9 = "#000010"

  if (elementTheme === "streamlit") {
    const categoryColors = theme.colors.chartCategoricalColors
    // Reuse short palettes cyclically, as documented for
    // theme.chartCategoricalColors (validated non-empty).
    const colorAt = (index: number): string =>
      categoryColors[index % categoryColors.length]
    spec = spec.replaceAll(CATEGORY_0, colorAt(0))
    spec = spec.replaceAll(CATEGORY_1, colorAt(1))
    spec = spec.replaceAll(CATEGORY_2, colorAt(2))
    spec = spec.replaceAll(CATEGORY_3, colorAt(3))
    spec = spec.replaceAll(CATEGORY_4, colorAt(4))
    spec = spec.replaceAll(CATEGORY_5, colorAt(5))
    spec = spec.replaceAll(CATEGORY_6, colorAt(6))
    spec = spec.replaceAll(CATEGORY_7, colorAt(7))
    spec = spec.replaceAll(CATEGORY_8, colorAt(8))
    spec = spec.replaceAll(CATEGORY_9, colorAt(9))
  } else {
    // Default plotly colors
    spec = spec.replaceAll(CATEGORY_0, "#636efa")
    spec = spec.replaceAll(CATEGORY_1, "#EF553B")
    spec = spec.replaceAll(CATEGORY_2, "#00cc96")
    spec = spec.replaceAll(CATEGORY_3, "#ab63fa")
    spec = spec.replaceAll(CATEGORY_4, "#FFA15A")
    spec = spec.replaceAll(CATEGORY_5, "#19d3f3")
    spec = spec.replaceAll(CATEGORY_6, "#FF6692")
    spec = spec.replaceAll(CATEGORY_7, "#B6E880")
    spec = spec.replaceAll(CATEGORY_8, "#FF97FF")
    spec = spec.replaceAll(CATEGORY_9, "#FECB52")
  }
  return spec
}

function replaceSequentialColors(
  spec: string,
  theme: EmotionTheme,
  elementTheme: string
): string {
  // All the placeholder constants defined here are matching the placeholders in the python implementation.
  const SEQUENTIAL_0 = "#000011"
  const SEQUENTIAL_1 = "#000012"
  const SEQUENTIAL_2 = "#000013"
  const SEQUENTIAL_3 = "#000014"
  const SEQUENTIAL_4 = "#000015"
  const SEQUENTIAL_5 = "#000016"
  const SEQUENTIAL_6 = "#000017"
  const SEQUENTIAL_7 = "#000018"
  const SEQUENTIAL_8 = "#000019"
  const SEQUENTIAL_9 = "#000020"

  if (elementTheme === "streamlit") {
    const sequentialColors = theme.colors.chartSequentialColors
    spec = spec.replaceAll(SEQUENTIAL_0, sequentialColors[0])
    spec = spec.replaceAll(SEQUENTIAL_1, sequentialColors[1])
    spec = spec.replaceAll(SEQUENTIAL_2, sequentialColors[2])
    spec = spec.replaceAll(SEQUENTIAL_3, sequentialColors[3])
    spec = spec.replaceAll(SEQUENTIAL_4, sequentialColors[4])
    spec = spec.replaceAll(SEQUENTIAL_5, sequentialColors[5])
    spec = spec.replaceAll(SEQUENTIAL_6, sequentialColors[6])
    spec = spec.replaceAll(SEQUENTIAL_7, sequentialColors[7])
    spec = spec.replaceAll(SEQUENTIAL_8, sequentialColors[8])
    spec = spec.replaceAll(SEQUENTIAL_9, sequentialColors[9])
  } else {
    // Default plotly colors
    spec = spec.replaceAll(SEQUENTIAL_0, "#0d0887")
    spec = spec.replaceAll(SEQUENTIAL_1, "#46039f")
    spec = spec.replaceAll(SEQUENTIAL_2, "#7201a8")
    spec = spec.replaceAll(SEQUENTIAL_3, "#9c179e")
    spec = spec.replaceAll(SEQUENTIAL_4, "#bd3786")
    spec = spec.replaceAll(SEQUENTIAL_5, "#d8576b")
    spec = spec.replaceAll(SEQUENTIAL_6, "#ed7953")
    spec = spec.replaceAll(SEQUENTIAL_7, "#fb9f3a")
    spec = spec.replaceAll(SEQUENTIAL_8, "#fdca26")
    spec = spec.replaceAll(SEQUENTIAL_9, "#f0f921")
  }
  return spec
}

function replaceDivergingColors(
  spec: string,
  theme: EmotionTheme,
  elementTheme: string
): string {
  // All the placeholder constants defined here are matching the placeholders in the python implementation.
  const DIVERGING_0 = "#000021"
  const DIVERGING_1 = "#000022"
  const DIVERGING_2 = "#000023"
  const DIVERGING_3 = "#000024"
  const DIVERGING_4 = "#000025"
  const DIVERGING_5 = "#000026"
  const DIVERGING_6 = "#000027"
  const DIVERGING_7 = "#000028"
  const DIVERGING_8 = "#000029"
  const DIVERGING_9 = "#000030"

  if (elementTheme === "streamlit") {
    const divergingColors = theme.colors.chartDivergingColors
    spec = spec.replaceAll(DIVERGING_0, divergingColors[0])
    spec = spec.replaceAll(DIVERGING_1, divergingColors[1])
    spec = spec.replaceAll(DIVERGING_2, divergingColors[2])
    spec = spec.replaceAll(DIVERGING_3, divergingColors[3])
    spec = spec.replaceAll(DIVERGING_4, divergingColors[4])
    spec = spec.replaceAll(DIVERGING_5, divergingColors[5])
    spec = spec.replaceAll(DIVERGING_6, divergingColors[6])
    spec = spec.replaceAll(DIVERGING_7, divergingColors[7])
    spec = spec.replaceAll(DIVERGING_8, divergingColors[8])
    spec = spec.replaceAll(DIVERGING_9, divergingColors[9])
  } else {
    // Default plotly colors (PiYG scale)
    spec = spec.replaceAll(DIVERGING_0, "#8e0152")
    spec = spec.replaceAll(DIVERGING_1, "#c51b7d")
    spec = spec.replaceAll(DIVERGING_2, "#de77ae")
    spec = spec.replaceAll(DIVERGING_3, "#f1b6da")
    spec = spec.replaceAll(DIVERGING_4, "#fde0ef")
    spec = spec.replaceAll(DIVERGING_5, "#e6f5d0")
    spec = spec.replaceAll(DIVERGING_6, "#b8e186")
    spec = spec.replaceAll(DIVERGING_7, "#7fbc41")
    spec = spec.replaceAll(DIVERGING_8, "#4d9221")
    spec = spec.replaceAll(DIVERGING_9, "#276419")
  }
  return spec
}

/**
 * Replaces stand-in colors on graph-object template traces (candlestick,
 * waterfall, Sankey, table). `Template.layout` does not reach those traces.
 * When `elementTheme` is `"streamlit"`, the app theme supplies the colors.
 * Otherwise Plotly's light-theme colors are used.
 */
function replaceGOSpecificColors(
  spec: string,
  theme: EmotionTheme,
  elementTheme: string
): string {
  // All the placeholder constants defined here are matching the placeholders in the python implementation.
  const INCREASING = "#000032"
  const DECREASING = "#000033"
  const TOTAL = "#000034"

  const FADED_TEXT_70 = "#000036"
  const BODY_TEXT = "#000037"
  const BG_COLOR = "#000038"
  const FADED_TEXT_05 = "#000039"
  const BG_MIX = "#000040"

  if (elementTheme === "streamlit") {
    spec = spec.replaceAll(INCREASING, getIncreasingGreen(theme))
    spec = spec.replaceAll(DECREASING, getDecreasingRed(theme))
    spec = spec.replaceAll(TOTAL, getBlue80(theme))

    spec = spec.replaceAll(FADED_TEXT_70, theme.colors.fadedText70)
    spec = spec.replaceAll(BODY_TEXT, theme.colors.bodyText)

    spec = spec.replaceAll(BG_COLOR, theme.colors.bgColor)
    spec = spec.replaceAll(FADED_TEXT_05, theme.colors.fadedText05)
    spec = spec.replaceAll(BG_MIX, theme.colors.bgMix)
  } else {
    // Plotly light-theme colors, so theme=None stays readable on white paper.
    // - Candlestick increasing/decreasing and waterfall totals: plotly.js supplyDefaults.
    // - Table fills, lines, and font colors: the built-in "plotly" template.
    spec = spec.replaceAll(INCREASING, "#3D9970")
    spec = spec.replaceAll(DECREASING, "#FF4136")
    spec = spec.replaceAll(TOTAL, "#4499FF")

    spec = spec.replaceAll(FADED_TEXT_70, "#2a3f5f")
    spec = spec.replaceAll(BODY_TEXT, "#2a3f5f")

    spec = spec.replaceAll(BG_COLOR, "#EBF0F8")
    spec = spec.replaceAll(FADED_TEXT_05, "white")
    spec = spec.replaceAll(BG_MIX, "#C8D4E3")
  }
  return spec
}

export function replaceTemporaryColors(
  spec: string,
  theme: EmotionTheme,
  elementTheme: string
): string {
  spec = replaceGOSpecificColors(spec, theme, elementTheme)
  spec = replaceCategoricalColors(spec, theme, elementTheme)
  spec = replaceSequentialColors(spec, theme, elementTheme)
  spec = replaceDivergingColors(spec, theme, elementTheme)
  return spec
}

/** Matches the stand-in color range (#000001 to #000040) resolved by `replaceTemporaryColors`. */
const TEMPORARY_COLOR_PATTERN = /#0000(?:0[1-9]|[1-3]\d|40)/

/** Where a string with stand-in colors sits in the original figure spec. */
export interface TemporaryColorLocation {
  /** Keys and array indices from the figure root to the string. */
  path: ReadonlyArray<string | number>
  /** The original string, with its stand-ins unresolved. */
  originalValue: string
}

/** Whether `value` is a string or container, the only values that can hold colors. */
function canContainColors(value: unknown): boolean {
  return (
    typeof value === "string" || (typeof value === "object" && value !== null)
  )
}

function collectTemporaryColorLocations(
  value: unknown,
  path: Array<string | number>,
  locations: TemporaryColorLocation[]
): void {
  if (typeof value === "string") {
    if (TEMPORARY_COLOR_PATTERN.test(value)) {
      locations.push({ path: [...path], originalValue: value })
    }
  } else if (Array.isArray(value)) {
    // Skip numbers and other primitives so large data arrays are cheap to scan.
    for (let index = 0; index < value.length; index++) {
      const item: unknown = value[index]
      if (canContainColors(item)) {
        path.push(index)
        collectTemporaryColorLocations(item, path, locations)
        path.pop()
      }
    }
  } else if (isRecord(value)) {
    for (const [key, item] of Object.entries(value)) {
      if (canContainColors(item)) {
        path.push(key)
        collectTemporaryColorLocations(item, path, locations)
        path.pop()
      }
    }
  }
}

/**
 * Lists every string in the figure spec that contains stand-in colors,
 * with its path and original value. Theme changes use these locations to
 * recolor the live figure, which no longer contains the stand-ins.
 */
export function findTemporaryColorLocations(
  spec: unknown
): TemporaryColorLocation[] {
  const locations: TemporaryColorLocation[] = []
  collectTemporaryColorLocations(spec, [], locations)
  return locations
}

function getOwnProperty(node: unknown, key: string | number): unknown {
  return typeof node === "object" && node !== null && Object.hasOwn(node, key)
    ? (node as Record<string | number, unknown>)[key]
    : undefined
}

/**
 * Recolors, in place, each stand-in location in `spec` for the current theme,
 * skipping locations missing from `spec`. With `previousTheme`, it also skips
 * values that no longer match that theme's color, since a chart control (such
 * as an `updatemenus` restyle) changed them, and does nothing when
 * `previousTheme` is `theme`.
 */
export function applyTemporaryColorLocations(
  spec: Record<string, unknown>,
  locations: readonly TemporaryColorLocation[],
  theme: EmotionTheme,
  elementTheme: string,
  previousTheme?: EmotionTheme
): void {
  if (previousTheme === theme) {
    return
  }
  for (const { path, originalValue } of locations) {
    const parent = path
      .slice(0, -1)
      .reduce<unknown>((node, key) => getOwnProperty(node, key), spec)
    const lastKey = path.at(-1)
    if (
      lastKey === undefined ||
      typeof parent !== "object" ||
      parent === null ||
      !Object.hasOwn(parent, lastKey)
    ) {
      continue
    }
    if (
      previousTheme &&
      (parent as Record<string | number, unknown>)[lastKey] !==
        replaceTemporaryColors(originalValue, previousTheme, elementTheme)
    ) {
      continue
    }
    ;(parent as Record<string | number, unknown>)[lastKey] =
      replaceTemporaryColors(originalValue, theme, elementTheme)
  }
}

/**
 * Applies the Streamlit theme by overriding properties in
 * spec.data, spec.layout.template.data, and spec.layout.template.layout
 * @param spec - spec
 */
export function applyStreamlitTheme(
  spec: Record<string, unknown>,
  theme: EmotionTheme
): void {
  const layout: Record<string, unknown> = isRecord(spec.layout)
    ? spec.layout
    : {}
  spec.layout = layout

  // Figures sent as raw JSON (or without Python's streamlit template) have no
  // `layout.template`. Still apply Streamlit colors so `theme="streamlit"`
  // does not fall through to plotly.js's light defaults.
  const template: Record<string, unknown> = isRecord(layout.template)
    ? layout.template
    : {}
  layout.template = template

  const templateLayout: Record<string, unknown> = isRecord(template.layout)
    ? template.layout
    : {}
  template.layout = templateLayout

  try {
    applyStreamlitThemeTemplateLayout(templateLayout, theme)
    // Ensure user-provided `layout.font` overrides Streamlit's trace-level
    // `textfont` defaults (e.g. Sankey, icicle); otherwise those template
    // defaults shadow user settings.
    // See https://github.com/streamlit/streamlit/issues/11031.
    respectUserFontOnTemplateTraces(spec, theme)
  } catch (e) {
    LOG.error(ensureError(e))
  }

  if ("title" in layout && notNullOrUndefined(layout.title)) {
    const title = plotlyTitleObject(layout.title)
    const titleText = typeof title.text === "string" ? title.text : ""
    layout.title = merge({}, title, {
      text: withStreamlitBoldTitle(titleText),
    })
  }
}

/**
 * Trace-level `textfont.color` values injected by the Streamlit Plotly theme.
 * These shadow the user's `layout.font.color` and are scrubbed only when their
 * current value matches the Streamlit-injected default — so a user-owned
 * custom template that sets a different `textfont.color` on the same trace
 * type is preserved. Keep in sync with the `textfont=` entries in
 * `lib/streamlit/elements/lib/streamlit_plotly_theme.py`. Trace types not in
 * this map are treated as user-owned. `family` is not injected by the
 * Streamlit theme on any trace type, so `layout.font.family` inherits via
 * Plotly's normal cascade with no frontend intervention.
 */
function getStreamlitInjectedTextfontColors(
  theme: EmotionTheme
): ReadonlyMap<string, string> {
  return new Map([
    ["icicle", "white"],
    ["sankey", theme.colors.fadedText70],
  ])
}

/**
 * Drops `textfont.color` from Streamlit-owned template traces when the user
 * provided `layout.font.color`. Plotly prefers template `textfont` over
 * `layout.font`, so removing Streamlit's trace-level defaults (e.g. Sankey
 * `textfont.color`) lets the user's layout font be inherited. User-owned
 * custom traces — including custom `sankey`/`icicle` templates whose
 * `textfont.color` does not match the Streamlit-injected value — are left
 * untouched.
 */
function respectUserFontOnTemplateTraces(
  spec: Record<string, unknown>,
  theme: EmotionTheme
): void {
  const layout = spec.layout as Record<string, unknown> | undefined
  const userFont = layout?.font as Record<string, unknown> | undefined
  if (userFont?.color === undefined) {
    return
  }
  const template = layout?.template as Record<string, unknown> | undefined
  const templateData = template?.data as Record<string, unknown[]> | undefined
  if (!templateData) {
    return
  }
  const injectedColors = getStreamlitInjectedTextfontColors(theme)
  for (const [traceType, traces] of Object.entries(templateData)) {
    const injectedColor = injectedColors.get(traceType)
    if (injectedColor === undefined || !Array.isArray(traces)) {
      continue
    }
    for (const trace of traces) {
      const textfont = (trace as Record<string, unknown> | null)?.textfont as
        | Record<string, unknown>
        | undefined
      if (textfont?.color === injectedColor) {
        delete textfont.color
      }
    }
  }
}
