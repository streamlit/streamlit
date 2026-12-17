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

import { getLuminance } from "color2k"
import { describe, expect, it, vi } from "vitest"

import { CustomThemeConfig, type ThemeOverride } from "@streamlit/protobuf"

import {
  getThemeOverrideSurfaceFlags,
  isEmptyThemeOverride,
  patchThemeFromOverride,
  type ThemeOverrideSurfaceFlags,
} from "./patchThemeFromOverride"
import { darkTheme, lightTheme } from "./themeConfigs"
import type { EmotionTheme } from "./types"
import { createTheme } from "./utils"

const { LIGHT, DARK } = CustomThemeConfig.BaseTheme

const patch = (
  override: ThemeOverride.$Properties,
  parent = lightTheme.emotion,
  themes = [lightTheme, darkTheme]
): EmotionTheme => patchThemeFromOverride(override, parent, themes)

describe("isEmptyThemeOverride", () => {
  it.each([
    ["undefined", undefined],
    ["null", null],
    ["no fields", {}],
    ["empty values", { values: {} }],
    [
      "empty strings and palettes",
      {
        values: { primaryColor: "", chartCategoricalColors: [] },
      },
    ],
  ])("is empty for %s", (_, override) => {
    expect(isEmptyThemeOverride(override)).toBe(true)
  })

  it.each([
    ["a base", { base: LIGHT }],
    ["a shared value", { values: { primaryColor: "#ff0000" } }],
    ["a false bool", { values: { showWidgetBorder: false } }],
    ["a section value", { values: { dark: { textColor: "#ffffff" } } }],
  ])("is not empty for %s", (_, override) => {
    expect(isEmptyThemeOverride(override)).toBe(false)
  })
})

describe("patchThemeFromOverride", () => {
  it("does not mutate the parent theme", () => {
    const parent = structuredClone(lightTheme.emotion)
    const frozen = structuredClone(parent)

    patch(
      { values: { primaryColor: "#ff0000", backgroundColor: "#101010" } },
      parent
    )

    expect(parent).toEqual(frozen)
  })

  it("changes only the primary color and what follows it", () => {
    const parent = lightTheme.emotion
    const theme = patch({ values: { primaryColor: "#ff0000" } })

    expect(theme.colors.primary).toBe("#ff0000")
    expect(theme.colors.secondary).toBe("#ff0000")
    expect(theme.colors.bgColor).toBe(parent.colors.bgColor)
    expect(theme.colors.bodyText).toBe(parent.colors.bodyText)
    expect(theme.fonts).toBe(parent.fonts)
  })

  it("derives border and fill chrome when the primary color changes", () => {
    const theme = patch({ values: { primaryColor: "#ff0000" } })

    expect(theme.colors.borderColor).toBe(theme.colors.fadedText10)
    expect(theme.colors.borderColorLight).toBe(theme.colors.fadedText05)
    expect(theme.colors.codeBackgroundColor).toBe(theme.colors.bgMix)
  })

  it("keeps the parent's chrome when the primary color is unchanged", () => {
    const parent = lightTheme.emotion
    const theme = patch({ values: { primaryColor: parent.colors.primary } })

    expect(theme.colors.borderColor).toBe(parent.colors.borderColor)
    expect(theme.colors.codeBackgroundColor).toBe(
      parent.colors.codeBackgroundColor
    )
  })

  it("keeps the parent theme when only link underline is set", () => {
    const parent = lightTheme.emotion
    const theme = patch({ values: { linkUnderline: false } })

    expect(theme.linkUnderline).toBe(false)
    expect(theme.colors).toEqual(parent.colors)
  })

  it("flips a light parent to dark surfaces and text", () => {
    const theme = patch({ values: { backgroundColor: "#101010" } })

    expect(theme.colors.bgColor).toBe("#101010")
    expect(getLuminance(theme.colors.bodyText)).toBeGreaterThan(0.5)
    expect(theme.colors.codeTextColor).toBe(theme.colors.bodyText)
    expect(theme.colors.borderColor).toBe(theme.colors.fadedText10)
  })

  it("takes configured values over derived ones", () => {
    const theme = patch({
      values: {
        backgroundColor: "#101010",
        borderColor: "#00ff00",
        codeBackgroundColor: "#111111",
        dataframeHeaderTextColor: "#222222",
        textColor: "#eeeeee",
        codeTextColor: "#333333",
        linkColor: "#4444ff",
      },
    })

    expect(theme.colors.borderColor).toBe("#00ff00")
    expect(theme.colors.codeBackgroundColor).toBe("#111111")
    expect(theme.colors.dataframeHeaderTextColor).toBe("#222222")
    expect(theme.colors.bodyText).toBe("#eeeeee")
    expect(theme.colors.codeTextColor).toBe("#333333")
    expect(theme.colors.link).toBe("#4444ff")
  })

  it("resolves a translucent background over the surface under it", () => {
    const theme = patch({ values: { backgroundColor: "rgba(0, 0, 0, 0.5)" } })

    expect(theme.colors.bgColor).toMatch(/^#[0-9a-f]{6}$/i)
    expect(theme.colors.bgColor).not.toBe("rgba(0, 0, 0, 0.5)")
  })

  it("starts from the page's dark theme for an explicit dark base", () => {
    const theme = patch({ base: DARK })

    expect(theme.colors.bgColor).toBe(darkTheme.emotion.colors.bgColor)
    expect(theme.colors.bodyText).toBe(darkTheme.emotion.colors.bodyText)
  })

  it("does not inherit unset tokens from the parent for an explicit base", () => {
    const parent = patch({ values: { primaryColor: "#ff0000" } })
    const theme = patch({ base: LIGHT }, parent)

    expect(theme.colors.primary).toBe(lightTheme.emotion.colors.primary)
  })

  it("uses a configured custom theme for the mode", () => {
    const customDark = createTheme("Custom Theme Dark", {
      base: DARK,
      primaryColor: "#00ffaa",
    })
    const theme = patch({ base: DARK }, lightTheme.emotion, [
      lightTheme,
      customDark,
    ])

    expect(theme.colors.primary).toBe("#00ffaa")
  })

  it("applies the section for the active mode only", () => {
    const values = {
      primaryColor: "#111111",
      light: { textColor: "#222222" },
      dark: { textColor: "#dddddd" },
    }

    expect(patch({ values }, lightTheme.emotion).colors.bodyText).toBe(
      "#222222"
    )
    expect(patch({ values }, darkTheme.emotion).colors.bodyText).toBe(
      "#dddddd"
    )
    expect(patch({ base: DARK, values }).colors.bodyText).toBe("#dddddd")
  })

  it("applies radii overrides", () => {
    const theme = patch({ values: { baseRadius: "8px", buttonRadius: "2px" } })

    expect(theme.radii.default).toBe("8px")
    expect(theme.radii.button).toBe("2px")
  })

  it("keeps widget borders on the resolved border color or clears them", () => {
    const on = patch({
      values: { showWidgetBorder: true, borderColor: "#00ff00" },
    })
    const off = patch({ values: { showWidgetBorder: false } })

    expect(on.colors.widgetBorderColor).toBe("#00ff00")
    expect(off.colors.widgetBorderColor).toBeUndefined()
  })

  it("replaces chart palettes only with valid ones", () => {
    const categorical = ["#111111", "#222222"]
    const theme = patch({
      values: {
        chartCategoricalColors: categorical,
        chartSequentialColors: ["#111111"],
      },
    })

    expect(theme.colors.chartCategoricalColors).toEqual(categorical)
    expect(theme.colors.chartSequentialColors).toEqual(
      lightTheme.emotion.colors.chartSequentialColors
    )
  })

  it("ignores a color it cannot paint, with a warning", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {})
    const theme = patch({
      values: { primaryColor: "not-a-color", textColor: "#222222" },
    })

    expect(theme.colors.primary).toBe(lightTheme.emotion.colors.primary)
    expect(theme.colors.bodyText).toBe("#222222")
    warn.mockRestore()
  })

  it("keeps the parent's sidebar flag", () => {
    const sidebar = { ...lightTheme.emotion, inSidebar: true }

    expect(patch({ base: DARK }, sidebar).inSidebar).toBe(true)
    expect(patch({ base: DARK }).inSidebar).toBe(false)
  })

  it("patches a scope's theme again for a nested scope", () => {
    const outer = patch({ values: { backgroundColor: "#101010" } })
    const inner = patch({ values: { primaryColor: "#ff0000" } }, outer)

    expect(inner.colors.bgColor).toBe("#101010")
    expect(inner.colors.primary).toBe("#ff0000")
  })
})

describe("getThemeOverrideSurfaceFlags", () => {
  const flags = (
    override: ThemeOverride.$Properties
  ): ThemeOverrideSurfaceFlags =>
    getThemeOverrideSurfaceFlags(override, lightTheme.emotion)

  it("paints nothing for a primary-only scope", () => {
    expect(flags({ values: { primaryColor: "#ff0000" } })).toEqual({
      applyBackgroundColor: false,
      applyTextColor: false,
    })
  })

  it("paints the text color alone when only the text color is set", () => {
    expect(flags({ values: { textColor: "#222222" } })).toEqual({
      applyBackgroundColor: false,
      applyTextColor: true,
    })
  })

  it("paints both when a background is set", () => {
    expect(flags({ values: { backgroundColor: "#101010" } })).toEqual({
      applyBackgroundColor: true,
      applyTextColor: true,
    })
  })

  it("paints both for an explicit base", () => {
    expect(flags({ base: LIGHT })).toEqual({
      applyBackgroundColor: true,
      applyTextColor: true,
    })
  })

  it("reads a background that only the active section sets", () => {
    const override = { values: { dark: { backgroundColor: "#101010" } } }

    expect(
      getThemeOverrideSurfaceFlags(override, lightTheme.emotion)
        .applyBackgroundColor
    ).toBe(false)
    expect(
      getThemeOverrideSurfaceFlags(override, darkTheme.emotion)
        .applyBackgroundColor
    ).toBe(true)
  })
})
