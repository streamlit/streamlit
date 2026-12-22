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

import { getLuminance, parseToRgba, toHex, toRgba } from "color2k"
import { isEqual } from "lodash-es"
import { getLogger } from "loglevel"

import { CustomThemeConfig, type ThemeOverride } from "@streamlit/protobuf"
import { isNullOrUndefined, notNullOrUndefined } from "@streamlit/utils"

import { createEmotionColors, hasLightBackgroundColor } from "./getColors"
import { createShadows } from "./getShadows"
import type { EmotionTheme, EmotionThemeColors, ThemeConfig } from "./types"
import {
  applyRadiiOverrides,
  createSidebarTheme,
  createTheme,
  CUSTOM_THEME_DARK_NAME,
  CUSTOM_THEME_LIGHT_NAME,
  CUSTOM_THEME_NAME,
  getMergedDarkTheme,
  getMergedLightTheme,
  handleSectionInheritance,
  isColor,
  resolveChromeColors,
  shouldDeriveChrome,
  validateChartColors,
} from "./utils"

const LOG = getLogger("resolveThemeOverride")

const COLOR_KEYS = [
  "primaryColor",
  "backgroundColor",
  "secondaryBackgroundColor",
  "textColor",
  "linkColor",
  "codeTextColor",
  "codeBackgroundColor",
  "borderColor",
  "dataframeBorderColor",
  "dataframeHeaderBackgroundColor",
  "dataframeHeaderTextColor",
] as const

const OTHER_KEYS = [
  "linkUnderline",
  "showWidgetBorder",
  "baseRadius",
  "buttonRadius",
  "chartCategoricalColors",
  "chartSequentialColors",
  "chartDivergingColors",
] as const

const SUPPORTED_KEYS = [...COLOR_KEYS, ...OTHER_KEYS]

/** Theme colors that `createEmotionColors` derives from, and their tokens. */
const SOURCE_TOKENS = {
  primary: "primaryColor",
  bgColor: "backgroundColor",
  secondaryBg: "secondaryBackgroundColor",
  bodyText: "textColor",
} as const

/**
 * Semantic accent tokens, such as `redTextColor` or `greenBackgroundColor`.
 * A light/dark flip takes them from the matching variant.
 */
const ACCENT_TOKEN =
  /^(red|orange|yellow|blue|green|violet|gray)(Color|TextColor|BackgroundColor)$/

/**
 * Chart palettes with the number of colors each needs. A light and dark flip
 * takes the palettes a base didn't customize from the variant.
 */
const CHART_PALETTES = {
  chartCategoricalColors: 1,
  chartSequentialColors: 10,
  chartDivergingColors: 10,
} as const
type ChartPaletteKey = keyof typeof CHART_PALETTES
const isChartPaletteKey = (key: string): key is ChartPaletteKey =>
  key in CHART_PALETTES

/**
 * Which of the scoped theme's surface styles a themed container paints: its
 * background (with color-scheme) and its text color.
 */
export interface ThemeOverrideSurfaceFlags {
  applyBackgroundColor: boolean
  applyTextColor: boolean
}

/** The page's themes, which an explicit `base` and a light and dark flip use. */
export interface PageThemes {
  activeTheme: ThemeConfig
  availableThemes: ThemeConfig[]
}

/** A scope's Emotion theme and the surface styles its container paints. */
export interface ScopedTheme {
  theme: EmotionTheme
  surface: ThemeOverrideSurfaceFlags
}

const NO_SURFACE: ThemeOverrideSurfaceFlags = {
  applyBackgroundColor: false,
  applyTextColor: false,
}

/**
 * Whether a color is safe to paint: the browser parses it and color2k can read
 * it, which derived colors need. The server already validates, so this is
 * defense in depth against a malformed or forwarded message.
 */
const isUsableColor = (value: string): boolean => {
  if (!isColor(value)) {
    return false
  }
  try {
    parseToRgba(value)
    return true
  } catch {
    return false
  }
}

/** The supported tokens a section sets, without unset or empty values. */
function pickSetValues(
  section: CustomThemeConfig.$Properties | null | undefined
): Partial<CustomThemeConfig.$Properties> {
  const picked: Partial<CustomThemeConfig.$Properties> = {}
  if (isNullOrUndefined(section)) {
    return picked
  }
  SUPPORTED_KEYS.forEach(key => {
    const value = section[key]
    if (isNullOrUndefined(value) || value === "") {
      return
    }
    if (Array.isArray(value) && value.length === 0) {
      return
    }
    Object.assign(picked, { [key]: value })
  })
  return picked
}

/**
 * True when the override sets no `base` and no supported token in its shared
 * values or its `light`/`dark` sections.
 */
export function isEmptyThemeOverride(
  override: ThemeOverride.$Properties | null | undefined
): boolean {
  if (isNullOrUndefined(override)) {
    return true
  }
  if (notNullOrUndefined(override.base)) {
    return false
  }
  const { values } = override
  if (isNullOrUndefined(values)) {
    return true
  }
  return [values, values.light, values.dark].every(
    section => Object.keys(pickSetValues(section)).length === 0
  )
}

/** Whether a scope resolves in light mode: an explicit `base` wins, otherwise the parent's surface. */
function isLightOverrideMode(
  override: ThemeOverride.$Properties,
  parent: EmotionTheme
): boolean {
  return notNullOrUndefined(override.base)
    ? override.base === CustomThemeConfig.BaseTheme.LIGHT
    : hasLightBackgroundColor(parent)
}

/** The shared tokens, with the active light or dark section on top. */
function mergeOverrideValues(
  override: ThemeOverride.$Properties,
  isLightMode: boolean
): Partial<CustomThemeConfig.$Properties> {
  const { values } = override
  return {
    ...pickSetValues(values),
    ...pickSetValues(isLightMode ? values?.light : values?.dark),
  }
}

/** Drops colors that cannot be painted, with a warning. */
function dropUnusableColors(
  input: Partial<CustomThemeConfig.$Properties>
): Partial<CustomThemeConfig.$Properties> {
  const result: Partial<CustomThemeConfig.$Properties> = {}
  Object.entries(input).forEach(([key, value]) => {
    if (
      COLOR_KEYS.some(colorKey => colorKey === key) &&
      typeof value === "string" &&
      !isUsableColor(value)
    ) {
      LOG.warn(`Ignoring invalid theme override color for ${key}: ${value}`)
      return
    }
    Object.assign(result, { [key]: value })
  })
  return result
}

/** Cache of a single custom theme rebuilt for the other mode, per theme and mode. */
const rebuiltForModeCache = new WeakMap<
  ThemeConfig,
  Map<boolean, ThemeConfig>
>()

/**
 * The single custom theme's config applied to a mode's preset, the way the page
 * applies shared `[theme]` values when a `[theme.light]` or `[theme.dark]`
 * section exists.
 */
function rebuildForMode(theme: ThemeConfig, isLight: boolean): ThemeConfig {
  let byMode = rebuiltForModeCache.get(theme)
  if (byMode === undefined) {
    byMode = new Map()
    rebuiltForModeCache.set(theme, byMode)
  }
  let rebuilt = byMode.get(isLight)
  if (rebuilt === undefined) {
    rebuilt = createTheme(
      theme.name,
      handleSectionInheritance(
        (theme.themeInput ?? {}) as CustomThemeConfig,
        isLight ? "light" : "dark"
      )
    )
    byMode.set(isLight, rebuilt)
  }
  return rebuilt
}

/**
 * The page's theme for a mode, resolved the way the page resolves its own: the
 * first of these whose appearance matches the mode.
 * 1. The app's Custom Theme Light or Dark.
 * 2. The single custom theme, or a host-pushed active theme that replaces it.
 * 3. That single theme's config applied to the mode's preset, as the page does
 *    for shared `[theme]` values when a light or dark section exists.
 * 4. The Light or Dark preset, including colors a host such as SiS injects.
 *
 * The appearance check matters because a theme built from shared light
 * `[theme]` colors is light even when named Dark. Inside the sidebar, this
 * returns that theme's sidebar theme when its appearance matches the mode, and
 * the main theme otherwise.
 */
function resolvePageTheme(
  isLight: boolean,
  { activeTheme, availableThemes }: PageThemes,
  inSidebar: boolean
): ThemeConfig {
  const matchesMode = (theme: ThemeConfig | undefined): theme is ThemeConfig =>
    theme !== undefined && hasLightBackgroundColor(theme.emotion) === isLight
  const named = (name: string): ThemeConfig | undefined =>
    [activeTheme, ...availableThemes].find(theme => theme.name === name)
  const single = named(CUSTOM_THEME_NAME)
  const resolved =
    [
      named(isLight ? CUSTOM_THEME_LIGHT_NAME : CUSTOM_THEME_DARK_NAME),
      single,
    ].find(matchesMode) ??
    [single && rebuildForMode(single, isLight)].find(matchesMode) ??
    (isLight ? getMergedLightTheme() : getMergedDarkTheme())
  if (!inSidebar) {
    return resolved
  }
  const sidebar = createSidebarTheme(resolved)
  return hasLightBackgroundColor(sidebar.emotion) === isLight
    ? sidebar
    : resolved
}

/**
 * Cache of `createEmotionColors(parent.colors)`, keyed by the parent's colors
 * object, so sibling scopes share one computation.
 */
const derivedDefaultsCache = new WeakMap<object, EmotionThemeColors>()

function derivedDefaults(colors: EmotionThemeColors): EmotionThemeColors {
  let defaults = derivedDefaultsCache.get(colors)
  if (defaults === undefined) {
    defaults = createEmotionColors(colors)
    derivedDefaultsCache.set(colors, defaults)
  }
  return defaults
}

/** Resolve `color` over an opaque `under` color. Opaque colors are unchanged. */
function compositeOver(color: string, under: string): string {
  const [r, g, b, a] = parseToRgba(color)
  if (a >= 1) {
    return color
  }
  const [ur, ug, ub] = parseToRgba(under)
  const mix = (c: number, u: number): number => Math.round(c * a + u * (1 - a))
  return toHex(`rgb(${mix(r, ur)}, ${mix(g, ug)}, ${mix(b, ub)})`)
}

/**
 * Applies a scope's tokens on top of `base` and keeps every token the scope
 * doesn't affect.
 *
 * This recomputes a derived color only while the base still holds its default,
 * so it keeps customized link and chart colors. Borders and fills follow the
 * `config.toml` rules through the shared helpers in `utils.ts`.
 *
 * `variantColors` returns the page's colors for a light or dark mode. A scope
 * that flips between light and dark takes its unset text, accent, and chart
 * palette colors from it. `backdrop` is the enclosing surface color, which
 * translucent background colors composite over.
 */
function patchEmotionTheme(
  base: EmotionTheme,
  values: Partial<CustomThemeConfig.$Properties>,
  variantColors: (isLight: boolean) => EmotionThemeColors,
  backdrop: string
): EmotionTheme {
  const colors: EmotionThemeColors = { ...base.colors }

  // Composite translucent surface colors over the enclosing surface (the
  // parent's background, even with an explicit `base`) so luminance, derived
  // colors, and color-scheme match the rendered color.
  const backgroundColor = notNullOrUndefined(values.backgroundColor)
    ? compositeOver(values.backgroundColor, backdrop)
    : undefined
  const secondaryBackgroundColor = notNullOrUndefined(
    values.secondaryBackgroundColor
  )
    ? compositeOver(
        values.secondaryBackgroundColor,
        backgroundColor ?? backdrop
      )
    : undefined
  const tokens = { ...values, backgroundColor, secondaryBackgroundColor }

  // Palette sources and everything derived from them.
  const sources: Partial<EmotionThemeColors> = {}
  Object.entries(SOURCE_TOKENS).forEach(([colorKey, tokenKey]) => {
    if (notNullOrUndefined(tokens[tokenKey])) {
      Object.assign(sources, { [colorKey]: tokens[tokenKey] })
    }
  })
  // A scope that flips between light and dark surfaces takes unset text and
  // secondary background from the matching variant so the surface stays readable.
  const nextBg = sources.bgColor ?? base.colors.bgColor
  const nextIsLight = getLuminance(nextBg) > 0.5
  const flips = nextIsLight !== hasLightBackgroundColor(base)
  const variant = flips ? variantColors(nextIsLight) : undefined
  if (variant !== undefined) {
    sources.bodyText ??= variant.bodyText
    sources.secondaryBg ??= variant.secondaryBg
  }
  if (Object.keys(sources).length > 0) {
    // Take a derived token only when the new sources change it and the base
    // still holds the derived default, so tokens the base customized are kept.
    const before = derivedDefaults(base.colors)
    const after = createEmotionColors({ ...base.colors, ...sources })
    ;(Object.keys(after) as (keyof EmotionThemeColors)[]).forEach(key => {
      if (
        !isEqual(before[key], after[key]) &&
        isEqual(base.colors[key], before[key])
      ) {
        Object.assign(colors, { [key]: after[key] })
      }
    })
  }
  if (notNullOrUndefined(tokens.primaryColor)) {
    colors.secondary = tokens.primaryColor
  }

  // A flip also takes the semantic accent colors (colored text and fills, and
  // the link when it follows blue) from the matching variant, and the chart
  // palettes the base didn't customize, so a palette configured only for the
  // other mode applies.
  if (variant !== undefined) {
    const linkFollowsBlue = base.colors.link === base.colors.blueTextColor
    const baseDefaults = derivedDefaults(base.colors)
    ;(Object.keys(variant) as (keyof EmotionThemeColors)[]).forEach(key => {
      if (
        ACCENT_TOKEN.test(key) ||
        (isChartPaletteKey(key) &&
          isEqual(base.colors[key], baseDefaults[key]))
      ) {
        Object.assign(colors, { [key]: variant[key] })
      }
    })
    if (linkFollowsBlue) {
      colors.link = variant.link
    }
  }

  Object.assign(
    colors,
    resolveChromeColors(
      colors,
      {
        borderColor: tokens.borderColor,
        dataframeBorderColor: tokens.dataframeBorderColor,
        codeBackgroundColor: tokens.codeBackgroundColor,
        dataframeHeaderBackgroundColor: tokens.dataframeHeaderBackgroundColor,
        dataframeHeaderTextColor: tokens.dataframeHeaderTextColor,
      },
      shouldDeriveChrome(
        {
          bgColor: tokens.backgroundColor ?? undefined,
          secondaryBg: tokens.secondaryBackgroundColor ?? undefined,
          primary: tokens.primaryColor ?? undefined,
        },
        base.colors
      )
    )
  )

  if (notNullOrUndefined(tokens.linkColor)) {
    colors.link = tokens.linkColor
  }
  // Dataframe header and code text follow a new text color unless configured,
  // so a flipped surface doesn't keep the other mode's text, even when an
  // enclosing scope or the page customized it.
  if (notNullOrUndefined(tokens.textColor) || flips) {
    colors.dataframeHeaderTextColor =
      tokens.dataframeHeaderTextColor ?? colors.fadedText70
    colors.codeTextColor = tokens.codeTextColor ?? colors.bodyText
  } else {
    colors.codeTextColor = tokens.codeTextColor ?? base.colors.codeTextColor
  }

  // Widget borders stay on or off as set, or as the parent had them, and
  // follow the scope's border color while on.
  if (tokens.showWidgetBorder === false) {
    delete colors.widgetBorderColor
  } else if (tokens.showWidgetBorder === true || colors.widgetBorderColor) {
    colors.widgetBorderColor = colors.borderColor
  }

  // Normalize palettes to rgb()/rgba(), because ECharts can't interpolate the
  // four-argument hsl() form that the Python API accepts.
  ;(Object.keys(CHART_PALETTES) as ChartPaletteKey[]).forEach(key => {
    const palette = validateChartColors(key, tokens[key] ?? []).filter(
      isUsableColor
    )
    if (palette.length >= CHART_PALETTES[key]) {
      colors[key] = palette.map(color => toRgba(color))
    }
  })

  return {
    ...base,
    colors,
    shadows: createShadows(colors),
    radii: applyRadiiOverrides(
      base.radii,
      tokens.baseRadius,
      tokens.buttonRadius
    ),
    linkUnderline: tokens.linkUnderline ?? base.linkUnderline,
  }
}

function pickTypography(
  theme: EmotionTheme
): Pick<
  EmotionTheme,
  "fonts" | "genericFonts" | "fontSizes" | "fontWeights" | "lineHeights"
> {
  const { fonts, genericFonts, fontSizes, fontWeights, lineHeights } = theme
  return { fonts, genericFonts, fontSizes, fontWeights, lineHeights }
}

/**
 * Resolves a scope's Emotion theme and the surface styles its container paints.
 *
 * The theme patches the parent theme, or the page's theme for the mode when the
 * override sets an explicit `base`. A light and dark flip takes the other mode's
 * defaults from the page's themes. An empty override returns the parent theme
 * unchanged and paints nothing.
 *
 * A container paints a surface only for the tokens its scope sets, so a
 * primary-only scope stays transparent. An explicit `base` paints both the
 * background and the text color, so no ancestor color leaks through. Text
 * paints with a background, because text that inherits its CSS color
 * (markdown) would otherwise keep the surrounding color on the new surface.
 */
export function resolveThemeOverride(
  override: ThemeOverride.$Properties,
  parent: EmotionTheme,
  pageThemes: PageThemes
): ScopedTheme {
  if (isEmptyThemeOverride(override)) {
    return { theme: parent, surface: NO_SURFACE }
  }
  const isLight = isLightOverrideMode(override, parent)
  const values = dropUnusableColors(mergeOverrideValues(override, isLight))
  const explicitBase = notNullOrUndefined(override.base)
  const pageTheme = (light: boolean): EmotionTheme =>
    resolvePageTheme(light, pageThemes, parent.inSidebar).emotion
  // Fonts load page-wide, so a scope keeps the parent's typography even when
  // an explicit `base` starts from another theme.
  const base = explicitBase
    ? { ...pageTheme(isLight), ...pickTypography(parent) }
    : parent
  const patched = patchEmotionTheme(
    base,
    values,
    light => pageTheme(light).colors,
    parent.colors.bgColor
  )
  const paintsBackground =
    explicitBase || notNullOrUndefined(values.backgroundColor)
  return {
    theme: { ...patched, inSidebar: parent.inSidebar },
    surface: {
      applyBackgroundColor: paintsBackground,
      applyTextColor: paintsBackground || notNullOrUndefined(values.textColor),
    },
  }
}
