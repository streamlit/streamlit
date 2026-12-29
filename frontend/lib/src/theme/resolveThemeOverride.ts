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

import { getContrast, parseToRgba, toHex } from "color2k"
import { isEqual, isNil, omitBy, pick } from "lodash-es"
import { getLogger } from "loglevel"

import { CustomThemeConfig, type ThemeOverride } from "@streamlit/protobuf"
import { isNullOrUndefined, notNullOrUndefined } from "@streamlit/utils"

import {
  createEmotionColors,
  hasLightBackgroundColor,
  isLightBackgroundColor,
} from "./getColors"
import { createShadows } from "./getShadows"
import type { EmotionTheme, EmotionThemeColors, ThemeConfig } from "./types"
import {
  applyRadiiOverrides,
  createSidebarTheme,
  CUSTOM_THEME_DARK_NAME,
  CUSTOM_THEME_LIGHT_NAME,
  CUSTOM_THEME_NAME,
  getMergedDarkTheme,
  getMergedLightTheme,
  isColor,
  resolveChromeColors,
  shouldDeriveChrome,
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

const SHAPE_KEYS = [
  "linkUnderline",
  "showWidgetBorder",
  "baseRadius",
  "buttonRadius",
] as const

/** Chart palettes: a list of colors that a scope replaces as a whole. */
const PALETTE_KEYS = [
  "chartCategoricalColors",
  "chartSequentialColors",
  "chartDivergingColors",
] as const

/** Color-scale palettes, which require `SCALE_PALETTE_LENGTH` colors. */
const SCALE_PALETTE_KEYS: ReadonlySet<string> = new Set([
  "chartSequentialColors",
  "chartDivergingColors",
])
const SCALE_PALETTE_LENGTH = 10

const SUPPORTED_KEYS = [...COLOR_KEYS, ...SHAPE_KEYS, ...PALETTE_KEYS]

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
const ACCENT_TOKEN_PATTERN =
  /^(red|orange|yellow|blue|green|violet|gray)(Color|TextColor|BackgroundColor)$/

const isPaletteKey = (key: string): boolean =>
  PALETTE_KEYS.some(paletteKey => paletteKey === key)

/** What the scope paints, and which surface colors it sets itself. */
export interface ThemeOverrideSurfaceFlags {
  /** Whether the scope's container paints its background, with color-scheme. */
  applyBackgroundColor: boolean
  /** Whether the scope's container paints its text color. */
  applyTextColor: boolean
  /**
   * True when the active values include a `backgroundColor`. Setting only
   * `base` doesn't count, though it paints the base background.
   */
  setsBackgroundColor: boolean
  /**
   * True when the active values include a `secondaryBackgroundColor`. An
   * elevated card keeps it instead of deriving its own.
   */
  setsSecondaryBackgroundColor: boolean
  /**
   * True when the active values include a `codeBackgroundColor`. An elevated
   * card keeps it instead of deriving its own.
   */
  setsCodeBackgroundColor: boolean
}

/** Active and available page themes for an explicit `base` and for light/dark flips. */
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
  setsBackgroundColor: false,
  setsSecondaryBackgroundColor: false,
  setsCodeBackgroundColor: false,
}

/**
 * Whether the browser and color2k (which computes derived colors) can both
 * parse a color. The server already validates colors, so this only guards
 * against a malformed message.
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

/**
 * Returns a palette with whitespace collapsed in each color, or `undefined`
 * when a color cannot be painted or a color scale has the wrong length. A
 * palette replaces the parent's as a whole, so a partial one isn't used.
 */
function usablePalette(
  key: string,
  palette: readonly unknown[]
): string[] | undefined {
  const colors: string[] = []
  for (const color of palette) {
    if (typeof color !== "string" || !isUsableColor(color)) {
      LOG.warn(
        `Ignoring theme override palette ${key}: invalid color ${JSON.stringify(color)}`
      )
      return undefined
    }
    colors.push(color.replaceAll(/\s+/g, " "))
  }
  if (SCALE_PALETTE_KEYS.has(key) && colors.length !== SCALE_PALETTE_LENGTH) {
    LOG.warn(
      `Ignoring theme override palette ${key}: expected ${SCALE_PALETTE_LENGTH} colors, got ${colors.length}`
    )
    return undefined
  }
  return colors
}

/**
 * Drops colors and palettes that cannot be painted, with a warning, and
 * collapses whitespace in the rest.
 */
function dropUnusableColors(
  input: Partial<CustomThemeConfig.$Properties>
): Partial<CustomThemeConfig.$Properties> {
  const result: Partial<CustomThemeConfig.$Properties> = {}
  Object.entries(input).forEach(([key, value]) => {
    if (
      COLOR_KEYS.some(colorKey => colorKey === key) &&
      typeof value === "string"
    ) {
      if (!isUsableColor(value)) {
        LOG.warn(`Ignoring invalid theme override color for ${key}: ${value}`)
        return
      }
      // Line breaks inside a color would break consumers that embed it in JSON.
      Object.assign(result, { [key]: value.replaceAll(/\s+/g, " ") })
      return
    }
    if (isPaletteKey(key) && Array.isArray(value)) {
      const palette = usablePalette(key, value)
      if (palette !== undefined) {
        Object.assign(result, { [key]: palette })
      }
      return
    }
    Object.assign(result, { [key]: value })
  })
  return result
}

/**
 * The Light or Dark preset, including colors a host such as Streamlit in
 * Snowflake (SiS) injects.
 */
const mergedPreset = (isLight: boolean): ThemeConfig =>
  isLight ? getMergedLightTheme() : getMergedDarkTheme()

/**
 * Returns the mode's preset with the single theme's shape settings. Drops the
 * custom theme's colors (unreadable across modes) and keeps the preset's,
 * including `secondary`.
 */
function presetWithShapeOf(theme: ThemeConfig, isLight: boolean): ThemeConfig {
  const preset = mergedPreset(isLight)
  const shape = omitBy(pick(theme.themeInput ?? {}, SHAPE_KEYS), isNil)
  return {
    ...preset,
    // `createSidebarTheme` builds from the input, not the Emotion theme.
    themeInput: { ...preset.themeInput, ...shape },
    emotion: patchEmotionTheme(
      preset.emotion,
      shape,
      () => preset.emotion.colors,
      preset.emotion.colors.bgColor
    ),
  }
}

/**
 * Chooses the first page theme whose background matches the requested mode:
 * 1. The app's Custom Theme Light or Dark, then the single custom theme (or a
 *    host-pushed active theme that replaces it). A theme built from shared
 *    light `[theme]` colors is light even when named Dark.
 * 2. Otherwise, the mode's preset with the single theme's shape settings.
 *
 * Inside the sidebar, it checks each candidate's sidebar theme before its main
 * theme, so a dark `[theme.sidebar]` on a light `[theme]` serves dark mode.
 */
function resolvePageTheme(
  isLight: boolean,
  { activeTheme, availableThemes }: PageThemes,
  inSidebar: boolean
): ThemeConfig {
  const named = (name: string): ThemeConfig | undefined =>
    [activeTheme, ...availableThemes].find(theme => theme.name === name)
  // A theme serves the mode when its background has the mode's appearance and
  // its text is readable on it (WCAG's 3:1 minimum for large text).
  const servesMode = ({ emotion }: ThemeConfig): boolean =>
    hasLightBackgroundColor(emotion) === isLight &&
    getContrast(emotion.colors.bodyText, emotion.colors.bgColor) >= 3
  const pickVariantForMode = (
    theme: ThemeConfig | undefined
  ): ThemeConfig | undefined =>
    theme &&
    [inSidebar ? createSidebarTheme(theme) : undefined, theme].find(
      candidate => candidate !== undefined && servesMode(candidate)
    )
  const single = named(CUSTOM_THEME_NAME)
  const configured =
    pickVariantForMode(
      named(isLight ? CUSTOM_THEME_LIGHT_NAME : CUSTOM_THEME_DARK_NAME)
    ) ?? pickVariantForMode(single)
  if (configured) {
    return configured
  }
  const fallback = single
    ? presetWithShapeOf(single, isLight)
    : mergedPreset(isLight)
  return pickVariantForMode(fallback) ?? fallback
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

/** Alpha-blends `color` over the opaque `under` color. Opaque colors are returned unchanged. */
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
 * Applies a scope's tokens on top of `startTheme` and keeps every token the scope
 * doesn't affect.
 *
 * This recomputes a derived color only while `startTheme` still holds its
 * derived default, so it keeps a customized link color. Borders and fills follow the
 * `config.toml` rules through the shared helpers in `utils.ts`.
 *
 * `variantColors` returns the page's colors for a light or dark mode. A scope
 * that flips between light and dark takes its unset text, accent, and chart
 * palette colors from it. `backdrop` is the enclosing surface color, which
 * translucent background colors composite over.
 */
function patchEmotionTheme(
  startTheme: EmotionTheme,
  values: Partial<CustomThemeConfig.$Properties>,
  variantColors: (isLight: boolean) => EmotionThemeColors,
  backdrop: string
): EmotionTheme {
  const colors: EmotionThemeColors = { ...startTheme.colors }
  const startDefaults = derivedDefaults(startTheme.colors)

  // Composite translucent surface colors over what they render on, so
  // luminance, derived colors, and color-scheme match the rendered color. The
  // background sits on the parent's surface, even with an explicit `base`. The
  // secondary background sits on the scope's own background.
  const backgroundColor = notNullOrUndefined(values.backgroundColor)
    ? compositeOver(values.backgroundColor, backdrop)
    : undefined
  const secondaryBackgroundColor = notNullOrUndefined(
    values.secondaryBackgroundColor
  )
    ? compositeOver(
        values.secondaryBackgroundColor,
        backgroundColor ?? startTheme.colors.bgColor
      )
    : undefined
  const tokens = { ...values, backgroundColor, secondaryBackgroundColor }

  // Source colors and everything derived from them.
  const sources: Partial<EmotionThemeColors> = {}
  Object.entries(SOURCE_TOKENS).forEach(([colorKey, tokenKey]) => {
    if (notNullOrUndefined(tokens[tokenKey])) {
      Object.assign(sources, { [colorKey]: tokens[tokenKey] })
    }
  })
  // A scope that flips between light and dark surfaces takes unset text and
  // secondary background from the matching variant so the surface stays readable.
  const nextBg = sources.bgColor ?? startTheme.colors.bgColor
  const nextIsLight = isLightBackgroundColor(nextBg)
  const flips = nextIsLight !== hasLightBackgroundColor(startTheme)
  const variant = flips ? variantColors(nextIsLight) : undefined
  if (variant !== undefined) {
    sources.bodyText ??= variant.bodyText
    sources.secondaryBg ??= variant.secondaryBg
  }
  if (Object.keys(sources).length > 0) {
    // Take a derived token only when the new sources change it and the start
    // theme still holds the derived default, so tokens it customized are kept.
    const nextDerivedDefaults = createEmotionColors({
      ...startTheme.colors,
      ...sources,
    })
    ;(
      Object.keys(nextDerivedDefaults) as (keyof EmotionThemeColors)[]
    ).forEach(key => {
      if (
        !isEqual(startDefaults[key], nextDerivedDefaults[key]) &&
        isEqual(startTheme.colors[key], startDefaults[key])
      ) {
        Object.assign(colors, { [key]: nextDerivedDefaults[key] })
      }
    })
  }
  if (notNullOrUndefined(tokens.primaryColor)) {
    colors.secondary = tokens.primaryColor
  }

  // When the surface flips, take semantic accents from the new mode. The link
  // and chart palettes follow only while they still hold the starting theme's
  // defaults, so customized ones are kept.
  if (variant !== undefined) {
    const linkFollowsBlue =
      startTheme.colors.link === startTheme.colors.blueTextColor
    ;(Object.keys(variant) as (keyof EmotionThemeColors)[]).forEach(key => {
      if (
        ACCENT_TOKEN_PATTERN.test(key) ||
        (isPaletteKey(key) &&
          isEqual(startTheme.colors[key], startDefaults[key]))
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
        startTheme.colors
      )
    )
  )

  if (notNullOrUndefined(tokens.linkColor)) {
    colors.link = tokens.linkColor
  }
  // A palette the scope sets wins over one a flip took from the other mode.
  PALETTE_KEYS.forEach(key => {
    const palette = tokens[key]
    if (notNullOrUndefined(palette)) {
      colors[key] = palette
    }
  })
  // Dataframe header and code text follow a new text color unless configured,
  // so a flipped surface doesn't keep the other mode's text, even when an
  // enclosing scope or the page customized it.
  if (notNullOrUndefined(tokens.textColor) || flips) {
    colors.dataframeHeaderTextColor =
      tokens.dataframeHeaderTextColor ?? colors.fadedText70
    colors.codeTextColor = tokens.codeTextColor ?? colors.bodyText
  } else {
    colors.codeTextColor =
      tokens.codeTextColor ?? startTheme.colors.codeTextColor
  }

  // Widget borders stay on or off as set, or as the parent had them, and
  // follow the scope's border color while on.
  if (tokens.showWidgetBorder === false) {
    delete colors.widgetBorderColor
  } else if (tokens.showWidgetBorder === true || colors.widgetBorderColor) {
    colors.widgetBorderColor = colors.borderColor
  }

  return {
    ...startTheme,
    colors,
    shadows: createShadows(colors),
    radii: applyRadiiOverrides(
      startTheme.radii,
      tokens.baseRadius,
      tokens.buttonRadius
    ),
    linkUnderline: tokens.linkUnderline ?? startTheme.linkUnderline,
  }
}

/** The typography a scope always keeps from its parent, because font faces load page-wide. */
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
  if (!explicitBase && Object.keys(values).length === 0) {
    // Only an inactive section or unusable colors: nothing to patch.
    return { theme: parent, surface: NO_SURFACE }
  }
  const pageTheme = (light: boolean): EmotionTheme =>
    resolvePageTheme(light, pageThemes, parent.inSidebar).emotion
  // Fonts load page-wide, so a scope keeps the parent's typography even when
  // an explicit `base` starts from another theme.
  const startTheme = explicitBase
    ? { ...pageTheme(isLight), ...pickTypography(parent) }
    : parent
  const patched = patchEmotionTheme(
    startTheme,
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
      setsBackgroundColor: notNullOrUndefined(values.backgroundColor),
      setsSecondaryBackgroundColor: notNullOrUndefined(
        values.secondaryBackgroundColor
      ),
      setsCodeBackgroundColor: notNullOrUndefined(values.codeBackgroundColor),
    },
  }
}
