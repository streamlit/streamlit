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

import { lighten } from "color2k"
import { describe, expect, it } from "vitest"

import { getElevatedSurfaceTheme } from "./getElevatedSurfaceTheme"
import { darkTheme, lightTheme } from "./themeConfigs"

describe("getElevatedSurfaceTheme", () => {
  it("keeps the theme when the surface is not elevated", () => {
    expect(getElevatedSurfaceTheme(darkTheme.emotion, false)).toBe(
      darkTheme.emotion
    )
  })

  it("keeps a light theme when the surface is elevated", () => {
    expect(getElevatedSurfaceTheme(lightTheme.emotion, true)).toBe(
      lightTheme.emotion
    )
  })

  it("lightens the background of an elevated surface in a dark theme", () => {
    const { colors } = darkTheme.emotion
    const surfaceTheme = getElevatedSurfaceTheme(darkTheme.emotion, true)

    expect(surfaceTheme.colors.bgColor).toBe(lighten(colors.bgColor, 0.05))
    // Input fills take the surrounding background, so they look recessed.
    expect(surfaceTheme.colors.secondaryBg).toBe(colors.bgColor)
  })

  it("lightens again for a nested elevated surface", () => {
    const outer = getElevatedSurfaceTheme(darkTheme.emotion, true)
    const inner = getElevatedSurfaceTheme(outer, true)

    expect(inner.colors.bgColor).toBe(lighten(outer.colors.bgColor, 0.05))
  })
})
