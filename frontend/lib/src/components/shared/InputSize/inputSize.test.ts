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

import { mockTheme } from "~lib/mocks/mockTheme"

import { getInputSizeTokens } from "./inputSize"

const theme = mockTheme.emotion

describe("getInputSizeTokens", () => {
  it("uses the default input dimensions for large", () => {
    const tokens = getInputSizeTokens("large", theme)
    expect(tokens.height).toBe(theme.sizes.minElementHeight)
    expect(tokens.paddingBlock).toBe(theme.spacing.sm)
    expect(tokens.iconSize).toBe("base")
    expect(tokens.chevronSize).toBe("lg")
    expect(tokens.stepperWidth).toBe(theme.sizes.numberInputControlsWidth)
    expect(tokens.dropdownItemHeight).toBe(theme.sizes.dropdownItemHeight)
    expect(tokens.dropdownHighlightHeight).toBe(
      theme.sizes.elementHighlightHeight
    )
  })

  it("keeps the large calendar at its default dimensions", () => {
    const { calendar } = getInputSizeTokens("large", theme)
    expect(calendar.cellSize).toBe(theme.sizes.smallElementHeight)
    expect(calendar.minWidth).toBe(theme.sizes.dateInputMinWidth)
    expect(calendar.popoverPadding).toBe(
      `${theme.spacing.sm} ${theme.spacing.md}`
    )
  })

  it("shrinks the calendar cells and popover padding with the size", () => {
    const small = getInputSizeTokens("small", theme).calendar
    const medium = getInputSizeTokens("medium", theme).calendar
    expect(small.cellSize).toBe(
      `calc(${theme.sizes.smallElementHeight} - ${theme.spacing.twoXS})`
    )
    expect(medium.cellSize).toBe(
      `calc(${theme.sizes.smallElementHeight} - ${theme.spacing.threeXS})`
    )
    expect(small.popoverPadding).toBe(
      `${theme.spacing.twoXS} ${theme.spacing.sm}`
    )
    expect(medium.popoverPadding).toBe(
      `${theme.spacing.xs} ${theme.spacing.sm}`
    )
  })

  it.each([
    ["small", "1.5rem", 28],
    ["medium", "2rem", 32],
    ["large", "2.5rem", 40],
  ] as const)(
    "matches the %s button height and scales dropdown rows",
    (size, height, rowPx) => {
      const tokens = getInputSizeTokens(size, theme)
      expect(tokens.height).toBe(height)
      expect(tokens.dropdownItemHeightPx).toBe(rowPx)
    }
  )
})
