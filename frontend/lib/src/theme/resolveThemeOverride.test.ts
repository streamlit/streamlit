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

import { getLuminance, toRgba } from "color2k"
import { afterEach, describe, expect, it, vi } from "vitest"

import { CustomThemeConfig, type ThemeOverride } from "@streamlit/protobuf"

import { createShadows } from "./getShadows"
import {
  isEmptyThemeOverride,
  type PageThemes,
  resolveThemeOverride,
  type ScopedTheme,
} from "./resolveThemeOverride"
import { darkTheme, lightTheme } from "./themeConfigs"
import type { EmotionTheme, ThemeConfig } from "./types"
import {
  createCustomThemes,
  createSidebarTheme,
  createTheme,
  CUSTOM_THEME_NAME,
} from "./utils"

const { LIGHT, DARK } = CustomThemeConfig.BaseTheme

const presetPage: PageThemes = {
  activeTheme: lightTheme,
  availableThemes: [lightTheme, darkTheme],
}

const resolve = (
  override: ThemeOverride.$Properties,
  parent: EmotionTheme = lightTheme.emotion,
  page: PageThemes = presetPage
): ScopedTheme => resolveThemeOverride(override, parent, page)

const patch = (
  override: ThemeOverride.$Properties,
  parent?: EmotionTheme,
  page?: PageThemes
): EmotionTheme => resolve(override, parent, page).theme

const withColors = (
  theme: EmotionTheme,
  colors: Partial<EmotionTheme["colors"]>
): EmotionTheme => ({ ...theme, colors: { ...theme.colors, ...colors } })

const isLightText = (theme: EmotionTheme): boolean =>
  getLuminance(theme.colors.bodyText) > 0.5

describe("isEmptyThemeOverride", () => {
  it.each([
    ["undefined", undefined, true],
    ["null", null, true],
    ["no fields", {}, true],
    ["empty values", { values: {} }, true],
    [
      "empty strings and palettes",
      { values: { primaryColor: "", chartCategoricalColors: [] } },
      true,
    ],
    ["a base", { base: LIGHT }, false],
    ["a shared value", { values: { primaryColor: "#ff0000" } }, false],
    ["a false bool", { values: { showWidgetBorder: false } }, false],
    ["a section value", { values: { dark: { textColor: "#fff" } } }, false],
  ])("%s -> %s", (_, override, expected) => {
    expect(isEmptyThemeOverride(override)).toBe(expected)
  })
})

describe("resolveThemeOverride", () => {
  it("returns the parent theme and paints nothing for an empty override", () => {
    const parent = lightTheme.emotion

    expect(resolve({}, parent)).toEqual({
      theme: parent,
      surface: { applyBackgroundColor: false, applyTextColor: false },
    })
    expect(resolve({}, parent).theme).toBe(parent)
  })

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
    // Chrome follows a changed primary, and focus rings follow the scope.
    expect(theme.colors.borderColor).toBe(theme.colors.fadedText10)
    expect(theme.colors.codeBackgroundColor).toBe(theme.colors.bgMix)
    expect(theme.shadows.focusRing).toBe(createShadows(theme.colors).focusRing)
    expect(theme.shadows.focusRing).not.toBe(parent.shadows.focusRing)
  })

  it("keeps the parent's chrome when the primary color is unchanged", () => {
    const parent = lightTheme.emotion
    const theme = patch({ values: { primaryColor: parent.colors.primary } })

    expect(theme.colors.borderColor).toBe(parent.colors.borderColor)
    expect(theme.colors.codeBackgroundColor).toBe(
      parent.colors.codeBackgroundColor
    )
  })

  it("keeps the parent's colors when only link underline is set", () => {
    const theme = patch({ values: { linkUnderline: false } })

    expect(theme.linkUnderline).toBe(false)
    expect(theme.colors).toEqual(lightTheme.emotion.colors)
  })

  it("flips a light parent to dark surfaces and text", () => {
    const theme = patch({ values: { backgroundColor: "#101010" } })

    expect(theme.colors.bgColor).toBe("#101010")
    expect(isLightText(theme)).toBe(true)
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

    expect(theme.colors).toMatchObject({
      borderColor: "#00ff00",
      codeBackgroundColor: "#111111",
      dataframeHeaderTextColor: "#222222",
      bodyText: "#eeeeee",
      codeTextColor: "#333333",
      link: "#4444ff",
    })
  })

  it.each([
    ["changes neither text nor mode", { primaryColor: "#ff0000" }, false],
    ["sets a text color", { textColor: "#eeeeee" }, true],
    ["flips light and dark", { backgroundColor: "#101010" }, true],
  ])(
    "derives dataframe header text over a customized parent when the scope %s",
    (_, values, follows) => {
      const parent = withColors(lightTheme.emotion, {
        dataframeHeaderTextColor: "#123456",
      })
      const theme = patch({ values }, parent)

      expect(theme.colors.dataframeHeaderTextColor).toBe(
        follows ? theme.colors.fadedText70 : "#123456"
      )
    }
  )

  it("composites a translucent background over the parent's surface, even with an explicit base", () => {
    expect(
      patch({ values: { backgroundColor: "rgba(0, 0, 0, 0.5)" } }).colors
        .bgColor
    ).toMatch(/^#[0-9a-f]{6}$/i)

    const theme = patch({
      base: DARK,
      values: { backgroundColor: "rgba(0, 0, 0, 0.1)" },
    })
    // 10% black over white is a light gray, not a dark tint over the dark preset.
    expect(getLuminance(theme.colors.bgColor)).toBeGreaterThan(0.5)
    expect(theme.colors.bodyText).toBe(lightTheme.emotion.colors.bodyText)
  })

  it("starts an explicit base from the page's theme, not the parent", () => {
    const parent = patch({ values: { primaryColor: "#ff0000" } })

    expect(patch({ base: DARK }).colors.bgColor).toBe(
      darkTheme.emotion.colors.bgColor
    )
    expect(patch({ base: LIGHT }, parent).colors.primary).toBe(
      lightTheme.emotion.colors.primary
    )
  })

  it("applies the section for the active mode only", () => {
    const values = {
      primaryColor: "#111111",
      light: { textColor: "#222222" },
      dark: { textColor: "#dddddd" },
    }

    expect(patch({ values }).colors.bodyText).toBe("#222222")
    expect(patch({ values }, darkTheme.emotion).colors.bodyText).toBe(
      "#dddddd"
    )
    expect(patch({ base: DARK, values }).colors.bodyText).toBe("#dddddd")
  })

  it("applies radii, widget border, and link underline tokens", () => {
    const on = patch({
      values: {
        baseRadius: "8px",
        buttonRadius: "2px",
        showWidgetBorder: true,
        borderColor: "#00ff00",
      },
    })

    expect(on.radii.default).toBe("8px")
    expect(on.radii.button).toBe("2px")
    expect(on.colors.widgetBorderColor).toBe("#00ff00")
    expect(
      patch({ values: { showWidgetBorder: false } }).colors.widgetBorderColor
    ).toBeUndefined()
  })

  it("replaces chart palettes only with valid ones, normalized to rgb()", () => {
    const theme = patch({
      values: {
        chartCategoricalColors: ["#111111", "hsl(210, 80%, 45%, 0.5)"],
        chartSequentialColors: ["#111111"],
      },
    })

    expect(theme.colors.chartCategoricalColors).toEqual([
      toRgba("#111111"),
      toRgba("hsl(210, 80%, 45%, 0.5)"),
    ])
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

  it("keeps the parent's sidebar flag and patches nested scopes", () => {
    const sidebar = { ...lightTheme.emotion, inSidebar: true }
    expect(patch({ base: DARK }, sidebar).inSidebar).toBe(true)
    expect(patch({ base: DARK }).inSidebar).toBe(false)

    const outer = patch({ values: { backgroundColor: "#101010" } })
    const inner = patch({ values: { primaryColor: "#ff0000" } }, outer)
    expect(inner.colors.bgColor).toBe("#101010")
    expect(inner.colors.primary).toBe("#ff0000")
  })

  describe("chart palettes on a light and dark flip", () => {
    const darkPalette = ["#aa0000", "#00aa00", "#0000aa"]
    // A custom theme for the dark mode, as a host can push or config define.
    const darkWithPalette: ThemeConfig = {
      ...darkTheme,
      name: CUSTOM_THEME_NAME,
      emotion: withColors(darkTheme.emotion, {
        chartCategoricalColors: darkPalette,
      }),
    }
    const page = {
      ...presetPage,
      availableThemes: [lightTheme, darkWithPalette],
    }
    const flip = { values: { backgroundColor: "#101010" } }

    it("takes a palette configured only for the target mode", () => {
      expect(
        patch(flip, undefined, page).colors.chartCategoricalColors
      ).toEqual(darkPalette)
    })

    it("keeps a palette the enclosing theme customized, and the scope's own wins", () => {
      const parent = withColors(lightTheme.emotion, {
        chartCategoricalColors: ["#123456"],
      })

      expect(patch(flip, parent, page).colors.chartCategoricalColors).toEqual([
        "#123456",
      ])
      expect(
        patch(
          { values: { ...flip.values, chartCategoricalColors: ["#111111"] } },
          parent,
          page
        ).colors.chartCategoricalColors
      ).toEqual([toRgba("#111111")])
    })
  })

  describe("the page's theme for a mode", () => {
    it("uses a configured custom theme for the mode", () => {
      const [customLight, customDark] = createCustomThemes(
        CustomThemeConfig.create({ dark: { primaryColor: "#00ffaa" } })
      )
      const theme = patch({ base: DARK }, undefined, {
        activeTheme: customLight,
        availableThemes: [customLight, customDark],
      })

      expect(theme.colors.primary).toBe("#00ffaa")
    })

    it("prefers the app's theme for the mode over a host-pushed theme", () => {
      // Like the page, the app's Custom Theme Dark applies even when only
      // `[theme.light]` is configured.
      const configured = createCustomThemes(
        CustomThemeConfig.create({ light: { primaryColor: "#ff0000" } })
      )
      const host = createTheme(CUSTOM_THEME_NAME, {
        base: DARK,
        primaryColor: "#00ffaa",
        backgroundColor: "#121212",
      })
      const theme = patch({ base: DARK }, host.emotion, {
        activeTheme: host,
        availableThemes: configured,
      })

      expect(theme.colors.bgColor).toBe(configured[1].emotion.colors.bgColor)
      expect(theme.colors.primary).not.toBe("#00ffaa")
    })

    it("uses a host-pushed theme when the app has no theme for the mode", () => {
      const host = createTheme(CUSTOM_THEME_NAME, {
        base: DARK,
        primaryColor: "#00ffaa",
      })
      const theme = patch({ base: DARK }, host.emotion, {
        activeTheme: host,
        availableThemes: [lightTheme, darkTheme],
      })

      expect(theme.colors.primary).toBe("#00ffaa")
    })

    it("uses a host-pushed theme over the app's single custom theme", () => {
      const [configured] = createCustomThemes(
        CustomThemeConfig.create({ base: DARK, primaryColor: "#ff0000" })
      )
      const host = createTheme(CUSTOM_THEME_NAME, {
        base: DARK,
        primaryColor: "#00ffaa",
      })
      const theme = patch({ base: DARK }, undefined, {
        activeTheme: host,
        availableThemes: [configured],
      })

      expect(theme.colors.primary).toBe("#00ffaa")
    })

    it("doesn't fall back to the app theme a host-pushed theme replaced", () => {
      const [app] = createCustomThemes(
        CustomThemeConfig.create({ backgroundColor: "#fffbe6" })
      )
      const host = createTheme(CUSTOM_THEME_NAME, {
        base: DARK,
        backgroundColor: "#121212",
      })
      const theme = patch({ base: LIGHT }, host.emotion, {
        activeTheme: host,
        availableThemes: [app],
      })

      expect(theme.colors.bgColor).toBe(lightTheme.emotion.colors.bgColor)
    })

    it("applies a single [theme] to the other mode, like the page's sections do", () => {
      const [app] = createCustomThemes(
        CustomThemeConfig.create({
          bodyFont: "serif",
          primaryColor: "#ff0000",
        })
      )
      const theme = patch({ base: DARK }, app.emotion, {
        activeTheme: app,
        availableThemes: [app],
      })

      expect(isLightText(theme)).toBe(true)
      expect(theme.colors.primary).toBe("#ff0000")
      expect(app.emotion.genericFonts.bodyFont).not.toBe(
        darkTheme.emotion.genericFonts.bodyFont
      )
      expect(theme.genericFonts.bodyFont).toBe(
        app.emotion.genericFonts.bodyFont
      )
    })

    it("keeps the parent's typography when an explicit base falls back to the preset", () => {
      // Shared light surfaces make the rebuilt dark theme light, so it is skipped.
      const [app] = createCustomThemes(
        CustomThemeConfig.create({
          bodyFont: "serif",
          baseFontSize: 18,
          backgroundColor: "#ffffff",
        })
      )
      const theme = patch({ base: DARK }, app.emotion, {
        activeTheme: app,
        availableThemes: [app],
      })

      expect(theme.colors.bgColor).toBe(darkTheme.emotion.colors.bgColor)
      expect(app.emotion.genericFonts).not.toEqual(
        darkTheme.emotion.genericFonts
      )
      expect(theme.genericFonts).toEqual(app.emotion.genericFonts)
      expect(app.emotion.fontSizes).not.toEqual(darkTheme.emotion.fontSizes)
      expect(theme.fontSizes).toEqual(app.emotion.fontSizes)
    })

    it("uses the sidebar theme for the mode when its appearance matches", () => {
      const [app] = createCustomThemes(
        CustomThemeConfig.create({
          primaryColor: "#ff0000",
          sidebar: { backgroundColor: "#222222" },
        })
      )
      const sidebar = { ...createSidebarTheme(app).emotion, inSidebar: true }
      const theme = patch({ base: DARK }, sidebar, {
        activeTheme: app,
        availableThemes: [app],
      })

      expect(theme.colors.bgColor).toBe("#222222")
      expect(theme.colors.primary).toBe("#ff0000")
      expect(theme.inSidebar).toBe(true)
    })

    it("uses the main theme in the sidebar when the sidebar's appearance doesn't match", () => {
      const [app] = createCustomThemes(
        CustomThemeConfig.create({ sidebar: { backgroundColor: "#111111" } })
      )
      const sidebar = { ...createSidebarTheme(app).emotion, inSidebar: true }
      const theme = patch({ base: LIGHT }, sidebar, {
        activeTheme: app,
        availableThemes: [app],
      })

      expect(theme.colors.bgColor).toBe(app.emotion.colors.bgColor)
      expect(theme.inSidebar).toBe(true)
    })

    it("skips a named theme whose appearance doesn't match the mode", () => {
      // Shared light colors with dark-only accents make Custom Theme Dark light.
      const configured = createCustomThemes(
        CustomThemeConfig.create({
          backgroundColor: "#ffffff",
          textColor: "#1e252f",
          dark: { primaryColor: "#ff0000" },
        })
      )
      const page = { activeTheme: configured[0], availableThemes: configured }

      expect(patch({ base: DARK }, undefined, page).colors.bgColor).toBe(
        darkTheme.emotion.colors.bgColor
      )
      expect(
        isLightText(
          patch({ values: { backgroundColor: "#111111" } }, undefined, page)
        )
      ).toBe(true)
    })
  })

  describe("surface", () => {
    it.each([
      [
        "a primary-only scope",
        { values: { primaryColor: "#f00" } },
        false,
        false,
      ],
      ["a text color", { values: { textColor: "#222222" } }, false, true],
      ["a background", { values: { backgroundColor: "#101010" } }, true, true],
      ["an explicit base", { base: LIGHT }, true, true],
      [
        "a background only in the inactive section",
        { values: { dark: { backgroundColor: "#101010" } } },
        false,
        false,
      ],
    ])("paints for %s", (_, override, background, text) => {
      expect(resolve(override).surface).toEqual({
        applyBackgroundColor: background,
        applyTextColor: text,
      })
    })

    it("reads a background from the active section", () => {
      const override = { values: { dark: { backgroundColor: "#101010" } } }

      expect(
        resolve(override, darkTheme.emotion).surface.applyBackgroundColor
      ).toBe(true)
    })
  })
})

describe("resolveThemeOverride with a host-injected preset", () => {
  afterEach(() => {
    vi.resetModules()
    // eslint-disable-next-line no-restricted-properties -- reset the config the module captures at load
    window.__streamlit = undefined
  })

  it("starts an explicit base from the preset with the host's colors", async () => {
    // SiS injects its palette into the Light and Dark presets.
    // eslint-disable-next-line no-restricted-properties -- the module captures this config at load
    window.__streamlit = { DARK_THEME: { primaryColor: "#29b5e8" } }
    vi.resetModules()
    const { resolveThemeOverride: resolveWithHost } =
      await import("./resolveThemeOverride")

    const { theme } = resolveWithHost(
      { base: DARK },
      lightTheme.emotion,
      presetPage
    )

    expect(theme.colors.primary).toBe("#29b5e8")
  })
})
