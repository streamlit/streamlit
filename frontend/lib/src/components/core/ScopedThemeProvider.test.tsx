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

import { screen } from "@testing-library/react"

import { CustomThemeConfig, type ThemeOverride } from "@streamlit/protobuf"

import { ScopedThemeProvider } from "~lib/components/core/ScopedThemeProvider"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import { renderWithContexts } from "~lib/test_util"
import { darkTheme, lightTheme } from "~lib/theme/themeConfigs"
import type { EmotionTheme } from "~lib/theme/types"
import { createTheme, CUSTOM_THEME_NAME } from "~lib/theme/utils"

const themeContext = {
  activeTheme: lightTheme,
  availableThemes: [lightTheme, darkTheme],
}

const seenThemes: EmotionTheme[] = []

const ThemeProbe = (): ReactElement => {
  const theme = useEmotionTheme()
  seenThemes.push(theme)
  return <span data-testid="probe">{theme.colors.primary}</span>
}

describe("ScopedThemeProvider", () => {
  beforeEach(() => {
    seenThemes.length = 0
  })

  const scope = (
    override: ThemeOverride.$Properties,
    children: ReactElement = <ThemeProbe />
  ): ReactElement => (
    <ScopedThemeProvider override={override}>
      {() => children}
    </ScopedThemeProvider>
  )

  it("provides the patched theme to its children", () => {
    renderWithContexts(scope({ values: { primaryColor: "#ff0000" } }), {
      themeContext,
    })

    expect(screen.getByTestId("probe")).toHaveTextContent("#ff0000")
  })

  it("passes the parent theme through for an empty override", () => {
    renderWithContexts(<ThemeProbe />, { themeContext })
    const [pageTheme] = seenThemes
    seenThemes.length = 0

    renderWithContexts(scope({}), { themeContext })

    expect(seenThemes.at(-1)).toBe(pageTheme)
  })

  it("keeps the theme when the same override is decoded again and updates it when it changes", () => {
    const { rerenderWithContexts } = renderWithContexts(
      scope({ values: { primaryColor: "#ff0000" } }),
      { themeContext }
    )
    const first = seenThemes.at(-1)

    rerenderWithContexts(scope({ values: { primaryColor: "#ff0000" } }))
    expect(seenThemes.at(-1)).toBe(first)

    rerenderWithContexts(scope({ values: { primaryColor: "#00ff00" } }))
    expect(screen.getByTestId("probe")).toHaveTextContent("#00ff00")
  })

  it("nests: an inner scope patches the outer scope's theme", () => {
    renderWithContexts(
      scope(
        { values: { backgroundColor: "#101010" } },
        scope({ values: { primaryColor: "#ff0000" } })
      ),
      { themeContext }
    )

    const inner = seenThemes.at(-1)
    expect(inner?.colors.bgColor).toBe("#101010")
    expect(inner?.colors.primary).toBe("#ff0000")
  })

  it("resolves an explicit base against a host-pushed active theme", () => {
    // A host-pushed theme is the active theme but not in `availableThemes`.
    const hostTheme = createTheme(CUSTOM_THEME_NAME, {
      base: CustomThemeConfig.BaseTheme.DARK,
      primaryColor: "#00ffaa",
    })
    renderWithContexts(scope({ base: CustomThemeConfig.BaseTheme.DARK }), {
      themeContext: { activeTheme: hostTheme, availableThemes: [lightTheme] },
    })

    expect(screen.getByTestId("probe")).toHaveTextContent("#00ffaa")
  })

  it("passes the surface to paint to its children", () => {
    const surfaces: unknown[] = []
    renderWithContexts(
      <ScopedThemeProvider override={{ values: { textColor: "#222222" } }}>
        {surface => {
          surfaces.push(surface)
          return null
        }}
      </ScopedThemeProvider>,
      { themeContext }
    )

    expect(surfaces.at(-1)).toEqual({
      applyBackgroundColor: false,
      applyTextColor: true,
      setsBackgroundColor: false,
      setsSecondaryBackgroundColor: false,
      setsCodeBackgroundColor: false,
    })
  })
})
