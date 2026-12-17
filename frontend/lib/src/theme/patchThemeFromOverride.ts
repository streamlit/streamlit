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

import { getLuminance, parseToRgba, toHex } from "color2k"
import { isEqual } from "lodash-es"
import { getLogger } from "loglevel"

import { CustomThemeConfig, type ThemeOverride } from "@streamlit/protobuf"
import { isNullOrUndefined, notNullOrUndefined } from "@streamlit/utils"

import { createEmotionColors, hasLightBackgroundColor } from "./getColors"
import { darkTheme, lightTheme } from "./themeConfigs"
import type { EmotionTheme, EmotionThemeColors, ThemeConfig } from "./types"
import {
  applyRadiiOverrides,
  createSidebarTheme,
  CUSTOM_THEME_DARK_NAME,
  CUSTOM_THEME_LIGHT_NAME,
  CUSTOM_THEME_NAME,
  isColor,
  resolveChromeColors,
  shouldDeriveChrome,
  validateChartColors,
} from "./utils"

const LOG = getLogger("patchThemeFromOverride")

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

const ACCENT_TOKEN =
  /^(red|orange|yellow|blue|green|violet|gray)(Color|TextColor|BackgroundColor)$/

export interface ThemeOverrideSurfaceFlags {
  applyBackgroundColor: boolean
  applyTextColor: boolean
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

/** True when the override has no visual effect, so the parent theme applies. */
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
  return [values, values?.light, values?.dark].every(
    section => Object.keys(pickSetValues(section)).length === 0
  )
}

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

/**
 * The page's theme for a mode: the configured Custom Theme Light/Dark, else the
 * single custom theme (or a host-pushed one) if its appearance matches, else
 * Streamlit's preset. Inside the sidebar it is that theme's sidebar theme.
 */
function resolvePageTheme(
  isLight: boolean,
  availableThemes: ThemeConfig[],
  inSidebar: boolean
): ThemeConfig {
  const [namedForMode, presetName] = isLight
    ? [CUSTOM_THEME_LIGHT_NAME, lightTheme.name]
    : [CUSTOM_THEME_DARK_NAME, darkTheme.name]
  const single = availableThemes.find(
    theme => theme.name === CUSTOM_THEME_NAME
  )
  const singleMatches =
    single !== undefined &&
    getLuminance(single.emotion.colors.bgColor) > 0.5 === isLight
  const candidates = [
    namedForMode,
    ...(singleMatches ? [CUSTOM_THEME_NAME] : []),
    presetName,
  ]
  const resolved =
    candidates
      .map(name => availableThemes.find(theme => theme.name === name))
      .find(theme => theme !== undefined) ?? (isLight ? lightTheme : darkTheme)
  if (!inSidebar) {
    return resolved
  }
  // A configured sidebar can have the opposite appearance of the requested
  // mode (a dark `[theme.sidebar]` on a light page). Then the main theme
  // serves the mode instead.
  const sidebar = createSidebarTheme(resolved)
  return getLuminance(sidebar.emotion.colors.bgColor) > 0.5 === isLight
    ? sidebar
    : resolved
}

// Defaults that createEmotionColors derives from a parent's own palette. Cached
// per parent colors object so sibling scopes share one computation.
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
 * Patches a base Emotion theme with the tokens a scope sets, instead of
 * rebuilding the theme from a merged input.
 *
 * A token follows a changed source (text, background, secondary background,
 * primary) only if the base still holds the value the palette derives for it.
 * Tokens the base customized, such as configured link or chart colors, are kept.
 * Border and fill chrome follows the `config.toml` rule through the shared
 * helpers in `utils.ts`.
 */
function patchEmotionTheme(
  base: EmotionTheme,
  values: Partial<CustomThemeConfig.$Properties>,
  variantColors: (isLight: boolean) => EmotionThemeColors
): EmotionTheme {
  const colors: EmotionThemeColors = { ...base.colors }
  let v = values

  // Surface colors with alpha are resolved over the surface they sit on, so
  // their appearance, derived colors, and color-scheme describe what is seen.
  if (notNullOrUndefined(v.backgroundColor)) {
    v = {
      ...v,
      backgroundColor: compositeOver(v.backgroundColor, base.colors.bgColor),
    }
  }
  if (notNullOrUndefined(v.secondaryBackgroundColor)) {
    v = {
      ...v,
      secondaryBackgroundColor: compositeOver(
        v.secondaryBackgroundColor,
        v.backgroundColor ?? base.colors.bgColor
      ),
    }
  }

  // Palette sources and everything derived from them.
  const sources: Partial<EmotionThemeColors> = {}
  if (notNullOrUndefined(v.primaryColor)) {
    sources.primary = v.primaryColor
  }
  if (notNullOrUndefined(v.backgroundColor)) {
    sources.bgColor = v.backgroundColor
  }
  if (notNullOrUndefined(v.secondaryBackgroundColor)) {
    sources.secondaryBg = v.secondaryBackgroundColor
  }
  if (notNullOrUndefined(v.textColor)) {
    sources.bodyText = v.textColor
  }
  // A scope that flips between light and dark surfaces takes the text and
  // secondary background it does not set from the matching variant, like a
  // `config.toml` theme does.
  const nextBg = sources.bgColor ?? base.colors.bgColor
  const nextIsLight = getLuminance(nextBg) > 0.5
  const flips = nextIsLight !== getLuminance(base.colors.bgColor) > 0.5
  const variant = flips ? variantColors(nextIsLight) : undefined
  if (variant !== undefined) {
    sources.bodyText ??= variant.bodyText
    sources.secondaryBg ??= variant.secondaryBg
  }
  if (Object.keys(sources).length > 0) {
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
  if (notNullOrUndefined(v.primaryColor)) {
    colors.secondary = v.primaryColor
  }

  // A flip also takes the semantic accent colors (colored text and fills, and
  // the link when it follows blue) from the matching variant.
  if (variant !== undefined) {
    const linkFollowsBlue = base.colors.link === base.colors.blueTextColor
    ;(Object.keys(variant) as (keyof EmotionThemeColors)[]).forEach(key => {
      if (ACCENT_TOKEN.test(key)) {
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
        borderColor: v.borderColor,
        dataframeBorderColor: v.dataframeBorderColor,
        codeBackgroundColor: v.codeBackgroundColor,
        dataframeHeaderBackgroundColor: v.dataframeHeaderBackgroundColor,
        dataframeHeaderTextColor: v.dataframeHeaderTextColor,
      },
      shouldDeriveChrome(
        {
          bgColor: v.backgroundColor ?? undefined,
          secondaryBg: v.secondaryBackgroundColor ?? undefined,
          primary: v.primaryColor ?? undefined,
        },
        base.colors
      )
    )
  )

  if (notNullOrUndefined(v.linkColor)) {
    colors.link = v.linkColor
  }
  // Code text follows the scope's text color, so a flipped surface does not
  // keep the other mode's code text.
  colors.codeTextColor =
    v.codeTextColor ??
    (notNullOrUndefined(v.textColor) || flips
      ? colors.bodyText
      : base.colors.codeTextColor)

  if (v.showWidgetBorder === false) {
    delete colors.widgetBorderColor
  } else if (v.showWidgetBorder === true || colors.widgetBorderColor) {
    colors.widgetBorderColor = colors.borderColor
  }

  const categorical = validateChartColors(
    "chartCategoricalColors",
    v.chartCategoricalColors ?? []
  )
  if (categorical.length > 0) {
    colors.chartCategoricalColors = categorical
  }
  const sequential = validateChartColors(
    "chartSequentialColors",
    v.chartSequentialColors ?? []
  )
  if (sequential.length === 10) {
    colors.chartSequentialColors = sequential
  }
  const diverging = validateChartColors(
    "chartDivergingColors",
    v.chartDivergingColors ?? []
  )
  if (diverging.length === 10) {
    colors.chartDivergingColors = diverging
  }

  return {
    ...base,
    colors,
    radii: applyRadiiOverrides(base.radii, v.baseRadius, v.buttonRadius),
    linkUnderline: v.linkUnderline ?? base.linkUnderline,
  }
}

/**
 * Resolves a scope's Emotion theme by patching the parent theme, or the page's
 * theme for the mode when the override sets an explicit `base`. The parent's
 * Emotion theme is the only input, so nested scopes and the sidebar need no
 * extra state.
 */
export function patchThemeFromOverride(
  override: ThemeOverride.$Properties,
  parent: EmotionTheme,
  availableThemes: ThemeConfig[]
): EmotionTheme {
  const isLight = isLightOverrideMode(override, parent)
  const values = dropUnusableColors(mergeOverrideValues(override, isLight))
  const pageTheme = (light: boolean): EmotionTheme =>
    resolvePageTheme(light, availableThemes, parent.inSidebar).emotion
  const base = notNullOrUndefined(override.base) ? pageTheme(isLight) : parent
  const patched = patchEmotionTheme(
    base,
    values,
    light => pageTheme(light).colors
  )
  return { ...patched, inSidebar: parent.inSidebar }
}

/**
 * Which CSS surface styles a scoped container paints for an override.
 *
 * A scope paints a surface only for the tokens it sets, so a primary-only
 * override stays transparent. An explicit `base` paints both the background and
 * the text color, so no ancestor color leaks through. Text paints with a
 * background, because text that inherits its CSS color (markdown) would
 * otherwise keep the surrounding color on the new surface.
 */
export function getThemeOverrideSurfaceFlags(
  override: ThemeOverride.$Properties,
  parent: EmotionTheme
): ThemeOverrideSurfaceFlags {
  const values = dropUnusableColors(
    mergeOverrideValues(override, isLightOverrideMode(override, parent))
  )
  const explicitBase = notNullOrUndefined(override.base)
  return {
    applyBackgroundColor:
      notNullOrUndefined(values.backgroundColor) || explicitBase,
    applyTextColor:
      notNullOrUndefined(values.textColor) ||
      notNullOrUndefined(values.backgroundColor) ||
      explicitBase,
  }
}
