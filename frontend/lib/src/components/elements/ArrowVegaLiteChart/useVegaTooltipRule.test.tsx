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

import { Global } from "@emotion/react"
import { screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

import ThemeProvider from "~lib/components/core/ThemeProvider"
import { render } from "~lib/test_util"
import { darkTheme, lightTheme } from "~lib/theme/themeConfigs"

import { StyledVegaLiteChartTooltips } from "./styled-components"
import {
  getLastTooltipRule,
  getLastTooltipRuleTextColor,
  normalizeCssColor,
} from "./testUtils"
import { useVegaTooltipRule } from "./useVegaTooltipRule"

function TooltipChart({
  testId,
  isRuleMounted = true,
}: {
  testId: string
  isRuleMounted?: boolean
}): ReactElement {
  const { tooltipRuleKey, onPointerEnter } = useVegaTooltipRule(isRuleMounted)
  return (
    <div data-testid={testId} onPointerEnter={onPointerEnter}>
      {isRuleMounted && (
        <Global key={tooltipRuleKey} styles={StyledVegaLiteChartTooltips} />
      )}
    </div>
  )
}

describe("useVegaTooltipRule", () => {
  const lightTextColor = normalizeCssColor(lightTheme.emotion.colors.bodyText)
  const darkTextColor = normalizeCssColor(darkTheme.emotion.colors.bodyText)

  it("styles the shared tooltip from the chart under the pointer", async () => {
    const user = userEvent.setup()
    render(
      <>
        <ThemeProvider theme={lightTheme.emotion}>
          <TooltipChart testId="light" />
        </ThemeProvider>
        <ThemeProvider theme={darkTheme.emotion}>
          <TooltipChart testId="dark" />
        </ThemeProvider>
      </>
    )

    expect(getLastTooltipRuleTextColor()).toBe(darkTextColor)

    await user.hover(screen.getByTestId("light"))
    expect(getLastTooltipRuleTextColor()).toBe(lightTextColor)

    await user.hover(screen.getByTestId("dark"))
    expect(getLastTooltipRuleTextColor()).toBe(darkTextColor)
  })

  it("owns the rule once the chart mounts it", async () => {
    const user = userEvent.setup()
    const renderCharts = (isDarkRuleMounted: boolean): ReactElement => (
      <>
        <ThemeProvider theme={lightTheme.emotion}>
          <TooltipChart testId="light" />
        </ThemeProvider>
        <ThemeProvider theme={darkTheme.emotion}>
          <TooltipChart testId="dark" isRuleMounted={isDarkRuleMounted} />
        </ThemeProvider>
      </>
    )
    const { rerender } = render(renderCharts(false))
    expect(getLastTooltipRuleTextColor()).toBe(lightTextColor)

    rerender(renderCharts(true))
    expect(getLastTooltipRuleTextColor()).toBe(darkTextColor)

    // The chart that mounted its rule already owns it, so hovering it again
    // doesn't remount the rule, but hovering the other chart does.
    const darkSheet = getLastTooltipRule()?.parentStyleSheet
    await user.hover(screen.getByTestId("dark"))
    expect(getLastTooltipRule()?.parentStyleSheet).toBe(darkSheet)

    await user.hover(screen.getByTestId("light"))
    expect(getLastTooltipRuleTextColor()).toBe(lightTextColor)
  })
})
