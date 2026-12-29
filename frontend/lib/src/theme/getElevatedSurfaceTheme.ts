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

import { getContrast, getLuminance, lighten } from "color2k"

import { computeDerivedColors, hasLightBackgroundColor } from "./getColors"
import type { EmotionTheme } from "./types"

/** How much lighter an elevated surface is than its surroundings in dark themes. */
const ELEVATED_DARK_LIGHTEN_AMOUNT = 0.05

/**
 * Surface colors an elevated surface keeps as the author set them. A translucent
 * `secondaryBg` was already blended with the pre-elevation background; a
 * translucent `codeBackgroundColor` stays translucent.
 */
export interface ElevatedSurfaceKeptColors {
  secondaryBg?: boolean
  codeBackgroundColor?: boolean
}

/**
 * Dark-theme surface colors for an elevated surface and its contents.
 *
 * The surface paints the lightened `bgColor`, and charts inside adapt to it.
 * A nested elevated surface lightens again. Other surfaces keep their contrast:
 * - `secondaryBg` (input fills and other secondary surfaces) takes the
 *   surrounding background, so the focus border keeps 3:1 against inputs.
 * - Code blocks take the darker of their own and the surrounding background
 *   so they stay distinct, keeping their current fill if switching would leave
 *   `codeTextColor` below 4.5:1 contrast.
 * - The dataframe header background is unchanged.
 *
 * A color listed in `kept` is left as the author set it instead of derived.
 */
function createElevatedDarkTheme(
  theme: EmotionTheme,
  kept: ElevatedSurfaceKeptColors
): EmotionTheme {
  const { colors } = theme
  const isCodeBackgroundDarker =
    getLuminance(colors.codeBackgroundColor) < getLuminance(colors.bgColor)
  const canUseSurroundingForCode =
    getContrast(colors.codeTextColor, colors.bgColor) >= 4.5
  const codeBackgroundColor =
    kept.codeBackgroundColor === true ||
    isCodeBackgroundDarker ||
    !canUseSurroundingForCode
      ? colors.codeBackgroundColor
      : colors.bgColor
  const surfaceColors = {
    ...colors,
    bgColor: lighten(colors.bgColor, ELEVATED_DARK_LIGHTEN_AMOUNT),
    secondaryBg:
      kept.secondaryBg === true ? colors.secondaryBg : colors.bgColor,
    codeBackgroundColor,
  }
  return {
    ...theme,
    colors: { ...surfaceColors, ...computeDerivedColors(surfaceColors) },
  }
}

/**
 * Returns the theme for an elevated `st.card` or `st.metric` and its contents.
 * Light themes and non-elevated surfaces keep the surrounding theme.
 */
export function getElevatedSurfaceTheme(
  theme: EmotionTheme,
  elevated: boolean,
  kept: ElevatedSurfaceKeptColors = {}
): EmotionTheme {
  return elevated && !hasLightBackgroundColor(theme)
    ? createElevatedDarkTheme(theme, kept)
    : theme
}
