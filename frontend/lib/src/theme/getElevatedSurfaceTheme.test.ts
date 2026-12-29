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

  it("keeps a darker code background on an elevated dark surface", () => {
    const sidebarCode = "#1A1917"
    const sidebar = {
      ...darkTheme.emotion,
      colors: {
        ...darkTheme.emotion.colors,
        bgColor: "#21201D",
        codeBackgroundColor: sidebarCode,
      },
    }
    const surfaceTheme = getElevatedSurfaceTheme(sidebar, true)

    // Already darker than the sidebar, and comments keep better contrast on it
    // than on the surrounding background.
    expect(surfaceTheme.colors.codeBackgroundColor).toBe(sidebarCode)
  })

  it("keeps a light code background when the surrounding one would hide the code text", () => {
    const surroundings = {
      ...darkTheme.emotion,
      colors: {
        ...darkTheme.emotion.colors,
        codeBackgroundColor: "#F4F4F4",
        codeTextColor: "#171614",
      },
    }
    const surfaceTheme = getElevatedSurfaceTheme(surroundings, true)

    expect(surfaceTheme.colors.codeBackgroundColor).toBe("#F4F4F4")
  })

  it("uses the surrounding background for code when it is darker and keeps 4.5:1", () => {
    const surroundings = {
      ...darkTheme.emotion,
      colors: {
        ...darkTheme.emotion.colors,
        // Lighter than the page background, with enough contrast for the
        // surrounding bgColor to take over.
        codeBackgroundColor: lighten(darkTheme.emotion.colors.bgColor, 0.1),
      },
    }
    const surfaceTheme = getElevatedSurfaceTheme(surroundings, true)

    expect(surfaceTheme.colors.codeBackgroundColor).toBe(
      surroundings.colors.bgColor
    )
  })

  it("keeps the secondary and code backgrounds listed as kept", () => {
    const authored = {
      ...darkTheme.emotion,
      colors: {
        ...darkTheme.emotion.colors,
        secondaryBg: "#4a1d6b",
        codeBackgroundColor: "#6b3a1d",
      },
    }
    const surfaceTheme = getElevatedSurfaceTheme(authored, true, {
      secondaryBg: true,
      codeBackgroundColor: true,
    })

    expect(surfaceTheme.colors.bgColor).toBe(
      lighten(authored.colors.bgColor, 0.05)
    )
    expect(surfaceTheme.colors.secondaryBg).toBe("#4a1d6b")
    expect(surfaceTheme.colors.codeBackgroundColor).toBe("#6b3a1d")
  })

  it("adapts each color that is not listed as kept, independently", () => {
    const authored = {
      ...darkTheme.emotion,
      colors: {
        ...darkTheme.emotion.colors,
        secondaryBg: "#4a1d6b",
        // Lighter than the background, with enough contrast for the
        // surrounding bgColor to take over.
        codeBackgroundColor: lighten(darkTheme.emotion.colors.bgColor, 0.1),
      },
    }

    const keptSecondary = getElevatedSurfaceTheme(authored, true, {
      secondaryBg: true,
    })
    expect(keptSecondary.colors.secondaryBg).toBe("#4a1d6b")
    expect(keptSecondary.colors.codeBackgroundColor).toBe(
      authored.colors.bgColor
    )

    const keptCode = getElevatedSurfaceTheme(authored, true, {
      codeBackgroundColor: true,
    })
    expect(keptCode.colors.codeBackgroundColor).toBe(
      authored.colors.codeBackgroundColor
    )
    expect(keptCode.colors.secondaryBg).toBe(authored.colors.bgColor)
  })
})
