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

import {
  Block as BlockProto,
  CustomThemeConfig,
  type Element,
  ForwardMsgMetadata,
  type ThemeOverride,
} from "@streamlit/protobuf"

import { BlockNode, ElementNode } from "~lib/AppNode"
import { ScopedThemeProvider } from "~lib/components/core/ScopedThemeProvider"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import { ScriptRunState } from "~lib/ScriptRunState"
import { renderWithContexts } from "~lib/test_util"
import { darkTheme, lightTheme } from "~lib/theme/themeConfigs"
import type { EmotionTheme } from "~lib/theme/types"
import { createTheme, CUSTOM_THEME_DARK_NAME } from "~lib/theme/utils"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import { BlockNodeRenderer } from "./Block/Block"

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

  const renderProvider = (
    override: ThemeOverride.$Properties
  ): ReturnType<typeof renderWithContexts> =>
    renderWithContexts(
      <ScopedThemeProvider override={override}>
        <ThemeProbe />
      </ScopedThemeProvider>,
      { themeContext }
    )

  it("provides the patched theme to its children", () => {
    renderProvider({ values: { primaryColor: "#ff0000" } })

    expect(screen.getByTestId("probe")).toHaveTextContent("#ff0000")
  })

  it("passes the parent theme through for an empty override", () => {
    renderWithContexts(<ThemeProbe />, { themeContext })
    const [pageTheme] = seenThemes
    seenThemes.length = 0

    renderProvider({})

    expect(seenThemes.at(-1)).toBe(pageTheme)
  })

  it("keeps the patched theme when the override is decoded again", () => {
    const { rerenderWithContexts } = renderProvider({
      values: { primaryColor: "#ff0000" },
    })
    const first = seenThemes.at(-1)

    rerenderWithContexts(
      <ScopedThemeProvider override={{ values: { primaryColor: "#ff0000" } }}>
        <ThemeProbe />
      </ScopedThemeProvider>
    )

    expect(seenThemes.at(-1)).toBe(first)
  })

  it("updates the theme when the override changes", () => {
    const { rerenderWithContexts } = renderProvider({
      values: { primaryColor: "#ff0000" },
    })

    rerenderWithContexts(
      <ScopedThemeProvider override={{ values: { primaryColor: "#00ff00" } }}>
        <ThemeProbe />
      </ScopedThemeProvider>
    )

    expect(screen.getByTestId("probe")).toHaveTextContent("#00ff00")
  })

  it("nests: an inner scope patches the outer scope's theme", () => {
    renderWithContexts(
      <ScopedThemeProvider
        override={{ values: { backgroundColor: "#101010" } }}
      >
        <ScopedThemeProvider
          override={{ values: { primaryColor: "#ff0000" } }}
        >
          <ThemeProbe />
        </ScopedThemeProvider>
      </ScopedThemeProvider>,
      { themeContext }
    )

    const inner = seenThemes.at(-1)
    expect(inner?.colors.bgColor).toBe("#101010")
    expect(inner?.colors.primary).toBe("#ff0000")
  })

  it("resolves an explicit base against the active theme when it is not listed", () => {
    // A host-pushed theme is the active theme but not in `availableThemes`.
    const hostTheme = createTheme(CUSTOM_THEME_DARK_NAME, {
      base: CustomThemeConfig.BaseTheme.DARK,
      primaryColor: "#00ffaa",
    })
    renderWithContexts(
      <ScopedThemeProvider
        override={{ base: CustomThemeConfig.BaseTheme.DARK }}
      >
        <ThemeProbe />
      </ScopedThemeProvider>,
      {
        themeContext: {
          activeTheme: hostTheme,
          availableThemes: [lightTheme],
        },
      }
    )

    expect(screen.getByTestId("probe")).toHaveTextContent("#00ffaa")
  })
})

describe("themed st.container", () => {
  const widgetMgr = new WidgetStateManager({
    sendRerunBackMsg: vi.fn(),
    formsDataChanged: vi.fn(),
  })

  const makeText = (body: string): ElementNode =>
    new ElementNode(
      { type: "text", text: { body } } as unknown as Element,
      ForwardMsgMetadata.create(),
      "",
      "hash"
    )

  const makeContainer = (theme?: ThemeOverride.$Properties): BlockNode =>
    new BlockNode(
      "hash",
      [makeText("inside")],
      new BlockProto({
        allowEmpty: true,
        flexContainer: {},
        ...(theme === undefined ? {} : { theme }),
      })
    )

  const renderContainer = (node: BlockNode): ReactElement => (
    <BlockNodeRenderer
      node={node}
      scriptRunId=""
      scriptRunState={ScriptRunState.NOT_RUNNING}
      widgetsDisabled={false}
      widgetMgr={widgetMgr}
      // @ts-expect-error - uploadClient is required
      uploadClient={undefined}
    />
  )

  it("paints the background and text color of a scope that sets them", () => {
    renderWithContexts(
      renderContainer(
        makeContainer({
          values: { backgroundColor: "#101010", textColor: "#eeeeee" },
        })
      ),
      { themeContext }
    )

    const container = screen.getByTestId("stVerticalBlock")
    expect(container).toHaveStyle({
      backgroundColor: "#101010",
      color: "#eeeeee",
    })
  })

  it("paints nothing for a scope that only sets the primary color", () => {
    renderWithContexts(
      renderContainer(makeContainer({ values: { primaryColor: "#ff0000" } })),
      { themeContext }
    )

    const container = screen.getByTestId("stVerticalBlock")
    expect(container).not.toHaveStyle({ backgroundColor: "#101010" })
    expect(container.style.backgroundColor).toBe("")
  })

  it("keeps its contents mounted when a theme is added and removed", () => {
    const { rerenderWithContexts } = renderWithContexts(
      renderContainer(makeContainer({})),
      { themeContext }
    )
    const text = screen.getByText("inside")

    rerenderWithContexts(
      renderContainer(
        makeContainer({ values: { backgroundColor: "#101010" } })
      )
    )
    expect(screen.getByText("inside")).toBe(text)

    rerenderWithContexts(renderContainer(makeContainer({})))
    expect(screen.getByText("inside")).toBe(text)
  })
})
