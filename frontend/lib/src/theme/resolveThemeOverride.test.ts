/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

import { getLuminance, parseToRgba, transparentize } from "color2k"
import { getLogger } from "loglevel"
import { afterEach, describe, expect, it, vi } from "vitest"

import { CustomThemeConfig, type ThemeOverride } from "@streamlit/protobuf"

import { hasLightBackgroundColor } from "./getColors"
import { createShadows } from "./getShadows"
import { colors as primitiveColors } from "./primitives/colors"
import {
  isEmptyThemeOverride,
  type PageThemes,
  resolveThemeOverride,
  type ScopedTheme,
} from "./resolveThemeOverride"
import themeApiColors from "./themeApiColors.fixture.json"
import { darkTheme, lightTheme } from "./themeConfigs"
import type { EmotionTheme, ThemeConfig } from "./types"
import {
  createCustomThemes,
  createSidebarTheme,
  createTheme,
  CUSTOM_THEME_NAME,
  mapCachedThemeSelectionToAvailableTheme,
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
    ["empty strings", { values: { primaryColor: "" } }, true],
    ["a base", { base: LIGHT }, false],
    ["a shared value", { values: { primaryColor: "#ff0000" } }, false],
    ["a false bool", { values: { showWidgetBorder: false } }, false],
    ["a section value", { values: { dark: { textColor: "#fff" } } }, false],
    [
      "a palette",
      { values: { chartCategoricalColors: ["#ff0000", "#00ff00"] } },
      false,
    ],
    ["an empty palette", { values: { chartCategoricalColors: [] } }, true],
  ])("%s -> %s", (_, override, expected) => {
    expect(isEmptyThemeOverride(override)).toBe(expected)
  })
})

describe("resolveThemeOverride", () => {
  it("returns the parent theme and paints nothing for an empty override", () => {
    const parent = lightTheme.emotion

    expect(resolve({}, parent)).toEqual({
      theme: parent,
      surface: {
        applyBackgroundColor: false,
        applyTextColor: false,
        setsBackgroundColor: false,
        setsSecondaryBackgroundColor: false,
        setsCodeBackgroundColor: false,
      },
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

  it("composites a translucent secondary background over the scope's own background", () => {
    const secondaryBg = (override: ThemeOverride.$Properties): string =>
      patch(override).colors.secondaryBg
    const whiteTint = "rgba(255, 255, 255, 0.1)"

    // Over an explicit base's dark background, not the light parent.
    expect(
      getLuminance(
        secondaryBg({
          base: DARK,
          values: { secondaryBackgroundColor: whiteTint },
        })
      )
    ).toBeLessThan(0.5)
    expect(
      secondaryBg({
        values: {
          backgroundColor: "#101010",
          secondaryBackgroundColor: whiteTint,
        },
      })
    ).toBe("#282828")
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

  it.each([
    ["on, following the border color", true, "#00ff00"],
    ["off", false, undefined],
  ])("turns widget borders %s", (_, showWidgetBorder, expected) => {
    const theme = patch({
      values: { showWidgetBorder, borderColor: "#00ff00" },
    })

    expect(theme.colors.widgetBorderColor).toBe(expected)
  })

  it("collapses line breaks inside a color", () => {
    expect(
      patch({ values: { textColor: "rgb(1,\n2,\t3)" } }).colors.bodyText
    ).toBe("rgb(1, 2, 3)")
  })

  it("keeps the parent theme when only an inactive section is set", () => {
    const parent = lightTheme.emotion
    const dark = { values: { dark: { primaryColor: "#ff0000" } } }

    expect(resolve(dark, parent).theme).toBe(parent)
    expect(resolve(dark, darkTheme.emotion).theme).not.toBe(darkTheme.emotion)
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

  // Python validates with the same fixture, so color2k can read every color it
  // sends. jsdom's CSS parser rejects some forms browsers accept, so `isColor`
  // isn't checked here.
  it.each(themeApiColors.accepted)("reads the accepted color %j", color => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {})

    expect(() => parseToRgba(color)).not.toThrow()
    expect(() => patch({ values: { backgroundColor: color } })).not.toThrow()
    warn.mockRestore()
  })

  it("patches nested scopes", () => {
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

    it("keeps a palette the enclosing theme customized", () => {
      const parent = withColors(lightTheme.emotion, {
        chartCategoricalColors: ["#123456"],
      })

      expect(patch(flip, parent, page).colors.chartCategoricalColors).toEqual([
        "#123456",
      ])
    })
  })

  describe("chart palettes set by the scope", () => {
    const scale = (hue: string): string[] =>
      Array.from({ length: 10 }, (_, index) => `#${hue}${index}${index}`)
    const categorical = ["#aa0000", "#00aa00", "rgb(0, 0, 170)"]
    const flip = { backgroundColor: "#101010" }

    it("replaces the parent's palettes and leaves the others alone", () => {
      const parent = lightTheme.emotion
      const theme = patch({
        values: {
          chartCategoricalColors: categorical,
          chartSequentialColors: scale("aa"),
        },
      })

      expect(theme.colors.chartCategoricalColors).toEqual(categorical)
      expect(theme.colors.chartSequentialColors).toEqual(scale("aa"))
      expect(theme.colors.chartDivergingColors).toEqual(
        parent.colors.chartDivergingColors
      )
      expect(theme.colors.bgColor).toBe(parent.colors.bgColor)
    })

    it("wins over the palette a flip takes from the other mode", () => {
      const theme = patch({
        values: { ...flip, chartCategoricalColors: categorical },
      })

      expect(theme.colors.chartCategoricalColors).toEqual(categorical)
      expect(theme.colors.chartSequentialColors).toEqual(
        darkTheme.emotion.colors.chartSequentialColors
      )
    })

    it("reads the palette from the active section", () => {
      const override = {
        values: {
          chartCategoricalColors: ["#111111"],
          dark: { chartCategoricalColors: categorical },
        },
      }

      expect(patch(override).colors.chartCategoricalColors).toEqual([
        "#111111",
      ])
      expect(
        patch(override, darkTheme.emotion).colors.chartCategoricalColors
      ).toEqual(categorical)
    })

    it("keeps an enclosing scope's palette in a nested scope, also on a flip", () => {
      const outer = patch({ values: { chartCategoricalColors: categorical } })

      expect(
        patch({ values: { primaryColor: "#ff0000" } }, outer).colors
          .chartCategoricalColors
      ).toEqual(categorical)
      expect(
        patch({ values: flip }, outer).colors.chartCategoricalColors
      ).toEqual(categorical)
    })

    it("collapses line breaks inside a color", () => {
      const theme = patch({
        values: { chartCategoricalColors: ["rgb(1,\n2,\t3)"] },
      })

      expect(theme.colors.chartCategoricalColors).toEqual(["rgb(1, 2, 3)"])
    })

    it("paints no surface for a palette-only scope", () => {
      expect(
        resolve({ values: { chartCategoricalColors: categorical } }).surface
      ).toEqual({
        applyBackgroundColor: false,
        applyTextColor: false,
        setsBackgroundColor: false,
        setsSecondaryBackgroundColor: false,
        setsCodeBackgroundColor: false,
      })
    })

    it("ignores a palette with a color it cannot paint, with a warning", () => {
      const warn = vi
        .spyOn(getLogger("resolveThemeOverride"), "warn")
        .mockImplementation(() => {})
      const parent = lightTheme.emotion
      const theme = patch({
        values: {
          chartCategoricalColors: ["#ff0000", "not-a-color"],
          chartSequentialColors: scale("bb"),
        },
      })

      expect(theme.colors.chartCategoricalColors).toEqual(
        parent.colors.chartCategoricalColors
      )
      expect(theme.colors.chartSequentialColors).toEqual(scale("bb"))
      expect(warn).toHaveBeenCalledTimes(1)
      expect(warn).toHaveBeenCalledWith(
        expect.stringContaining("chartCategoricalColors")
      )
      warn.mockRestore()
    })

    it.each([
      ["chartSequentialColors", 9],
      ["chartSequentialColors", 11],
      ["chartDivergingColors", 9],
      ["chartDivergingColors", 11],
    ] as const)("ignores a %s palette of %i colors", (key, length) => {
      const warn = vi
        .spyOn(getLogger("resolveThemeOverride"), "warn")
        .mockImplementation(() => {})
      const palette = Array.from({ length }, () => "#ff0000")

      expect(patch({ values: { [key]: palette } }).colors[key]).toEqual(
        lightTheme.emotion.colors[key]
      )
      expect(warn).toHaveBeenCalledTimes(1)
      expect(warn).toHaveBeenCalledWith(expect.stringContaining(key))
      warn.mockRestore()
    })

    it("applies a valid diverging palette set by the scope", () => {
      const diverging = scale("dd")

      expect(
        patch({ values: { chartDivergingColors: diverging } }).colors
          .chartDivergingColors
      ).toEqual(diverging)
    })

    it("keeps hsl() and hsla() colors in a palette as written", () => {
      const palette = ["hsl(210, 80%, 45%)", "hsla(30, 90%, 50%, 0.8)"]

      expect(
        patch({ values: { chartCategoricalColors: palette } }).colors
          .chartCategoricalColors
      ).toEqual(palette)
    })

    describe("with an explicit base", () => {
      it("uses the scope's palette over the base theme's", () => {
        expect(
          patch({
            base: DARK,
            values: { chartCategoricalColors: categorical },
          }).colors.chartCategoricalColors
        ).toEqual(categorical)
      })

      it("takes the base theme's palette, not a palette the parent customized", () => {
        const parent = withColors(lightTheme.emotion, {
          chartCategoricalColors: ["#123456"],
        })

        expect(
          patch({ base: DARK }, parent).colors.chartCategoricalColors
        ).toEqual(darkTheme.emotion.colors.chartCategoricalColors)
      })
    })

    describe("in the sidebar", () => {
      const sidebar = {
        ...createSidebarTheme(lightTheme).emotion,
        inSidebar: true,
      }

      it("uses the scope's palette, also on a flip", () => {
        const values = { chartCategoricalColors: categorical }

        expect(
          patch({ values }, sidebar).colors.chartCategoricalColors
        ).toEqual(categorical)
        expect(
          patch({ values: { ...values, ...flip } }, sidebar).colors
            .chartCategoricalColors
        ).toEqual(categorical)
      })

      it("takes the other mode's sidebar palette on a flip without one", () => {
        const theme = patch({ values: flip }, sidebar)

        expect(theme.colors.chartCategoricalColors).toEqual(
          createSidebarTheme(darkTheme).emotion.colors.chartCategoricalColors
        )
        expect(theme.inSidebar).toBe(true)
      })
    })

    it("accepts a categorical palette of any length", () => {
      const palette = Array.from({ length: 25 }, () => "#ff0000")

      expect(
        patch({ values: { chartCategoricalColors: palette } }).colors
          .chartCategoricalColors
      ).toEqual(palette)
    })
  })

  describe("the page's theme for a mode", () => {
    const appThemes = (config: CustomThemeConfig.$Properties): ThemeConfig[] =>
      createCustomThemes(CustomThemeConfig.create(config))
    // The page shows Custom Theme Auto when light or dark sections exist, and
    // the single Custom Theme otherwise.
    const appPage = (themes: ThemeConfig[]): PageThemes => ({
      activeTheme: themes.at(-1) as ThemeConfig,
      availableThemes: themes,
    })
    // A full dark theme a host pushes through `themeInfo`, replacing the app's.
    const host = createTheme(CUSTOM_THEME_NAME, {
      base: DARK,
      primaryColor: "#00ffaa",
      backgroundColor: "#121212",
      textColor: "#fafafa",
    })
    const withHost = (themes: ThemeConfig[]): PageThemes => ({
      activeTheme: host,
      availableThemes: themes,
    })

    const primaryOnly = appThemes({ primaryColor: "#ff0000" })
    const lightSingle = appThemes({
      backgroundColor: "#fffbe6",
      textColor: "#1e252f",
    })
    const darkSingle = appThemes({ base: DARK, backgroundColor: "#111111" })
    const bothSections = appThemes({
      light: { backgroundColor: "#fffbe6" },
      dark: { backgroundColor: "#0b1a2a" },
    })
    // Shared light colors make Custom Theme Dark look light.
    const lightLookingDark = appThemes({
      backgroundColor: "#ffffff",
      textColor: "#1e252f",
      dark: { primaryColor: "#ff0000" },
    })

    type Expected = Pick<
      EmotionTheme["colors"],
      "bgColor" | "bodyText" | "primary"
    >
    const pickKeyColors = ({ colors }: EmotionTheme): Expected => ({
      bgColor: colors.bgColor,
      bodyText: colors.bodyText,
      primary: colors.primary,
    })
    // The page's own mapping from a Light or Dark selection to a theme.
    const ORACLE = "oracle"
    const oracle = (page: PageThemes, isLight: boolean): Expected => {
      const theme = mapCachedThemeSelectionToAvailableTheme(
        isLight ? "Light" : "Dark",
        page.availableThemes
      )
      if (theme === null) {
        throw new Error("The page has no theme for the mode")
      }
      return pickKeyColors(theme.emotion)
    }

    type Row = [
      string,
      PageThemes,
      Expected | typeof ORACLE,
      Expected | typeof ORACLE,
    ]
    const rows: Row[] = [
      ["no config", presetPage, ORACLE, ORACLE],
      [
        "a host theme",
        withHost([lightTheme, darkTheme]),
        pickKeyColors(lightTheme.emotion),
        pickKeyColors(host.emotion),
      ],
      [
        "a primary-only [theme]",
        appPage(primaryOnly),
        pickKeyColors(primaryOnly[0].emotion),
        pickKeyColors(darkTheme.emotion),
      ],
      [
        "a light [theme]",
        appPage(lightSingle),
        pickKeyColors(lightSingle[0].emotion),
        pickKeyColors(darkTheme.emotion),
      ],
      [
        "a dark [theme]",
        appPage(darkSingle),
        pickKeyColors(lightTheme.emotion),
        pickKeyColors(darkSingle[0].emotion),
      ],
      [
        "a primary-only [theme] a host theme replaced",
        withHost(primaryOnly),
        pickKeyColors(lightTheme.emotion),
        pickKeyColors(host.emotion),
      ],
      [
        "a light [theme] a host theme replaced",
        withHost(lightSingle),
        pickKeyColors(lightTheme.emotion),
        pickKeyColors(host.emotion),
      ],
      [
        "only [theme.light]",
        appPage(appThemes({ light: { primaryColor: "#ff0000" } })),
        ORACLE,
        ORACLE,
      ],
      [
        "only [theme.dark]",
        appPage(appThemes({ dark: { primaryColor: "#ff0000" } })),
        ORACLE,
        ORACLE,
      ],
      ["both sections", appPage(bothSections), ORACLE, ORACLE],
      [
        "both sections and a host theme",
        withHost(bothSections),
        pickKeyColors(bothSections[0].emotion),
        pickKeyColors(bothSections[1].emotion),
      ],
      [
        "a light-looking Custom Theme Dark",
        appPage(lightLookingDark),
        pickKeyColors(lightLookingDark[0].emotion),
        pickKeyColors(darkTheme.emotion),
      ],
    ]
    const expectedFor = (row: Row, isLight: boolean): Expected => {
      const [, page, light, dark] = row
      const expected = isLight ? light : dark
      return expected === ORACLE ? oracle(page, isLight) : expected
    }

    it.each(rows)("resolves an explicit base with %s", (...row) => {
      const page = row[1]
      const parent = page.activeTheme.emotion

      expect(pickKeyColors(patch({ base: LIGHT }, parent, page))).toEqual(
        expectedFor(row, true)
      )
      expect(pickKeyColors(patch({ base: DARK }, parent, page))).toEqual(
        expectedFor(row, false)
      )
    })

    const rowNamed = (name: string): Row => {
      const row = rows.find(([rowName]) => rowName === name)
      if (row === undefined) {
        throw new Error(`No row named ${name}`)
      }
      return row
    }

    it.each(
      [
        "no config",
        "a primary-only [theme]",
        "only [theme.light]",
        "both sections and a host theme",
      ].map(rowNamed)
    )("takes text for the new mode on a flip with %s", (...row) => {
      const page = row[1]
      const parent = page.activeTheme.emotion
      const toLight = !hasLightBackgroundColor(parent)
      const theme = patch(
        { values: { backgroundColor: toLight ? "#fafafa" : "#101010" } },
        parent,
        page
      )

      expect(theme.colors.bodyText).toBe(expectedFor(row, toLight).bodyText)
    })

    it.each([
      [
        "the dark preset's sidebar",
        presetPage,
        { bgColor: createSidebarTheme(darkTheme).emotion.colors.bgColor },
        DARK,
      ],
      [
        "a dark [theme.sidebar] on a light [theme]",
        appPage(
          appThemes({
            primaryColor: "#ff0000",
            sidebar: { backgroundColor: "#222222" },
          })
        ),
        { bgColor: "#222222" },
        DARK,
      ],
      [
        "Custom Theme Dark's dark [theme.sidebar]",
        appPage(
          appThemes({
            light: { primaryColor: "#ff0000" },
            sidebar: { backgroundColor: "#222222" },
          })
        ),
        { bgColor: "#222222" },
        DARK,
      ],
      [
        "the dark preset's sidebar when Custom Theme Dark's sidebar keeps shared dark text",
        appPage(lightLookingDark),
        { bgColor: createSidebarTheme(darkTheme).emotion.colors.bgColor },
        DARK,
      ],
      [
        "the main theme when the sidebar's appearance doesn't match",
        appPage(appThemes({ sidebar: { backgroundColor: "#111111" } })),
        { bgColor: lightTheme.emotion.colors.bgColor },
        LIGHT,
      ],
    ])("uses %s in the sidebar", (_, page, expected, base) => {
      const sidebar = {
        ...createSidebarTheme(page.activeTheme).emotion,
        inSidebar: true,
      }
      const theme = patch({ base }, sidebar, page)

      expect(theme.colors).toMatchObject(expected)
      expect(theme.inSidebar).toBe(true)
    })

    it("takes a single [theme]'s shape settings but none of its colors into the other mode", () => {
      // A dark text color on the default white background would be unreadable
      // on the dark preset.
      const [app] = appThemes({
        textColor: "#171614",
        primaryColor: "#ff0000",
        baseRadius: "full",
        showWidgetBorder: true,
      })
      const page = appPage([app])
      const dark = patch({ base: DARK }, app.emotion, page)
      const flipped = patch(
        { values: { backgroundColor: "#111111" } },
        app.emotion,
        page
      )

      // Includes `secondary` (the progress bar), which stays the preset's
      // instead of following its primary color.
      expect(dark.colors).toEqual({
        ...darkTheme.emotion.colors,
        widgetBorderColor: darkTheme.emotion.colors.borderColor,
      })
      expect(dark.radii.default).toBe(app.emotion.radii.default)
      expect(dark.radii.default).not.toBe(darkTheme.emotion.radii.default)
      expect(flipped.colors.bodyText).toBe(darkTheme.emotion.colors.bodyText)
    })

    it("keeps the parent's typography when an explicit base falls back to the preset", () => {
      const [app] = appThemes({
        bodyFont: "serif",
        baseFontSize: 18,
        backgroundColor: "#ffffff",
      })
      const theme = patch({ base: DARK }, app.emotion, appPage([app]))

      expect(theme.colors.bgColor).toBe(darkTheme.emotion.colors.bgColor)
      expect(app.emotion.genericFonts).not.toEqual(
        darkTheme.emotion.genericFonts
      )
      expect(theme.genericFonts).toEqual(app.emotion.genericFonts)
      expect(app.emotion.fontSizes).not.toEqual(darkTheme.emotion.fontSizes)
      expect(theme.fontSizes).toEqual(app.emotion.fontSizes)
    })
  })

  describe("field inventory", () => {
    // Every theme field, by how a scope sets it. A new field fails the
    // completeness checks until it is classified here.
    const FIELDS = {
      token: ["radii", "linkUnderline"],
      recomputed: ["shadows"],
      fromParent: [
        "fonts",
        "genericFonts",
        "fontSizes",
        "fontWeights",
        "lineHeights",
        "inSidebar",
      ],
      fromBase: [
        "spacing",
        "sizes",
        "breakpoints",
        "iconSizes",
        "opacities",
        "zIndices",
        "paddingTop",
        "paddingBottom",
        "showSidebarBorder",
      ],
      colors: ["colors"],
    } as const
    const COLOR_TOKENS = {
      primary: "primaryColor",
      bgColor: "backgroundColor",
      secondaryBg: "secondaryBackgroundColor",
      bodyText: "textColor",
      link: "linkColor",
      codeTextColor: "codeTextColor",
      codeBackgroundColor: "codeBackgroundColor",
      borderColor: "borderColor",
      dataframeBorderColor: "dataframeBorderColor",
      dataframeHeaderBackgroundColor: "dataframeHeaderBackgroundColor",
      dataframeHeaderTextColor: "dataframeHeaderTextColor",
    } as const
    const DERIVED_COLORS = [
      "fadedText05",
      "fadedText10",
      "fadedText20",
      "fadedText40",
      "fadedText60",
      "fadedText70",
      "bgMix",
      "darkenedBgMix100",
      "darkenedBgMix40",
      "darkenedBgMix25",
      "darkenedBgMix15",
      "lightenedBg05",
      "headingColor",
    ] as const
    const RULE_COLORS = [
      "secondary",
      "widgetBorderColor",
      "borderColorLight",
    ] as const
    const ACCENT_COLORS = [
      "red",
      "orange",
      "yellow",
      "blue",
      "green",
      "violet",
      "gray",
    ].flatMap(hue =>
      ["Color", "TextColor", "BackgroundColor"].map(
        suffix => `${hue}${suffix}` as keyof EmotionTheme["colors"]
      )
    )
    const PALETTES = [
      "chartCategoricalColors",
      "chartSequentialColors",
      "chartDivergingColors",
    ] as const

    const flip = { values: { backgroundColor: "#101010" } }

    it("classifies every top-level field", () => {
      expect(Object.values(FIELDS).flat().toSorted()).toEqual(
        Object.keys(lightTheme.emotion).toSorted()
      )
    })

    it("classifies every color outside the primitive palette", () => {
      const primitives = new Set(Object.keys(primitiveColors))
      expect(
        [
          ...Object.keys(COLOR_TOKENS),
          ...DERIVED_COLORS,
          ...RULE_COLORS,
          ...ACCENT_COLORS,
          ...PALETTES,
        ].toSorted()
      ).toEqual(
        Object.keys(lightTheme.emotion.colors)
          .filter(key => !primitives.has(key))
          .toSorted()
      )
    })

    it("sets token fields only when the scope sets the token", () => {
      const parent = lightTheme.emotion
      const set = patch({
        values: {
          baseRadius: "3px",
          buttonRadius: "2px",
          linkUnderline: false,
        },
      })
      const unset = patch({ values: { primaryColor: "#ff0000" } })

      expect(set.radii).toMatchObject({ default: "3px", button: "2px" })
      expect(set.linkUnderline).toBe(false)
      expect(unset.radii).toEqual(parent.radii)
      expect(unset.linkUnderline).toBe(parent.linkUnderline)
    })

    it("recomputes shadows from the scope's colors", () => {
      const theme = patch({ values: { primaryColor: "#ff0000" } })

      expect(theme.shadows).toEqual(createShadows(theme.colors))
      expect(theme.shadows).not.toEqual(lightTheme.emotion.shadows)
    })

    it.each(FIELDS.fromParent)(
      "keeps %s from the parent under a base",
      key => {
        const [app] = createCustomThemes(
          CustomThemeConfig.create({ bodyFont: "serif", baseFontSize: 18 })
        )
        const parent = { ...app.emotion, inSidebar: true }
        const theme = patch({ base: DARK }, parent, {
          activeTheme: app,
          availableThemes: [app],
        })

        expect(theme[key]).toEqual(parent[key])
      }
    )

    it.each(FIELDS.fromBase)("keeps %s from the base", key => {
      expect(patch({ base: DARK })[key]).toEqual(darkTheme.emotion[key])
    })

    it.each(Object.entries(COLOR_TOKENS))(
      "sets %s from %s over every derivation rule",
      (colorKey, token) => {
        const theme = patch({
          values: {
            ...flip.values,
            primaryColor: "#ff0000",
            [token]: "#0a0b0c",
          },
        })

        expect(theme.colors[colorKey as keyof typeof COLOR_TOKENS]).toBe(
          "#0a0b0c"
        )
      }
    )

    it.each(DERIVED_COLORS)(
      "derives %s from the new surface unless the parent customized it",
      key => {
        const customized = withColors(lightTheme.emotion, { [key]: "#123456" })

        expect(patch(flip).colors[key]).not.toBe(
          lightTheme.emotion.colors[key]
        )
        expect(patch(flip, customized).colors[key]).toBe("#123456")
      }
    )

    it("follows the primary for secondary, and the border for the other border colors", () => {
      const theme = patch({
        values: {
          primaryColor: "#ff0000",
          borderColor: "#00ff00",
          showWidgetBorder: true,
        },
      })

      expect(theme.colors.secondary).toBe("#ff0000")
      expect(theme.colors.widgetBorderColor).toBe("#00ff00")
      expect(theme.colors.borderColorLight).toBe(
        transparentize("#00ff00", 0.55)
      )
      expect(patch(flip).colors.borderColorLight).toBe(
        patch(flip).colors.fadedText05
      )
    })

    it.each(ACCENT_COLORS)("takes %s from the new mode on a flip", key => {
      expect(patch(flip).colors[key]).toBe(darkTheme.emotion.colors[key])
      expect(patch({ values: { primaryColor: "#ff0000" } }).colors[key]).toBe(
        lightTheme.emotion.colors[key]
      )
    })

    it.each(PALETTES)("takes %s from the new mode on a flip", key => {
      expect(patch(flip).colors[key]).toEqual(darkTheme.emotion.colors[key])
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
      expect(resolve(override).surface).toMatchObject({
        applyBackgroundColor: background,
        applyTextColor: text,
      })
    })

    it.each([
      ["a background", { values: { backgroundColor: "#101010" } }, true],
      ["an explicit base", { base: LIGHT }, false],
      [
        "a background and an explicit base",
        { base: LIGHT, values: { backgroundColor: "#f0f0f0" } },
        true,
      ],
      [
        "a background in the active section",
        { values: { light: { backgroundColor: "#f0f0f0" } } },
        true,
      ],
      ["a text color", { values: { textColor: "#222222" } }, false],
    ])(
      "reports that %s sets the background color: %s",
      (_, override, sets) => {
        expect(resolve(override).surface.setsBackgroundColor).toBe(sets)
      }
    )

    it.each([
      [
        "a secondary background",
        { values: { secondaryBackgroundColor: "#252b3a" } },
        { secondary: true, code: false },
      ],
      [
        "a code background",
        { values: { codeBackgroundColor: "#30364a" } },
        { secondary: false, code: true },
      ],
      [
        "both, in the active section",
        {
          values: {
            light: {
              secondaryBackgroundColor: "#f0f0f0",
              codeBackgroundColor: "#e0e0e0",
            },
          },
        },
        { secondary: true, code: true },
      ],
      [
        "neither, with only a background",
        { values: { backgroundColor: "#101010" } },
        { secondary: false, code: false },
      ],
    ])("reports which fills %s sets", (_, override, expected) => {
      const { surface } = resolve(override)

      expect(surface.setsSecondaryBackgroundColor).toBe(expected.secondary)
      expect(surface.setsCodeBackgroundColor).toBe(expected.code)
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

  const [singleApp] = createCustomThemes(
    CustomThemeConfig.create({ primaryColor: "#ff0000", baseRadius: "full" })
  )
  it.each([
    ["no config", presetPage],
    [
      "a single [theme]",
      { activeTheme: singleApp, availableThemes: [singleApp] },
    ],
  ])(
    "starts an explicit base from the preset with the host's colors, with %s",
    async (_, page) => {
      // SiS injects its palette into the Light and Dark presets.
      // eslint-disable-next-line no-restricted-properties -- the module captures this config at load
      window.__streamlit = {
        DARK_THEME: { primaryColor: "#29b5e8", linkColor: "#7fd4ff" },
      }
      vi.resetModules()
      const { resolveThemeOverride: resolveWithHost } =
        await import("./resolveThemeOverride")
      const parent = page.activeTheme.emotion

      const main = resolveWithHost({ base: DARK }, parent, page).theme
      const sidebar = resolveWithHost(
        { base: DARK },
        { ...parent, inSidebar: true },
        page
      ).theme

      expect(main.colors).toMatchObject({
        primary: "#29b5e8",
        link: "#7fd4ff",
      })
      expect(sidebar.colors.primary).toBe("#29b5e8")
    }
  )
})
