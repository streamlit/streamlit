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

import styled from "@emotion/styled"

import {
  printGraphicFitStyles,
  printWidthCapStyles,
} from "~lib/components/shared/printWidthCap"

/**
 * Outermost chart chrome. Whether a stretch chart keeps the default chart
 * height as a min-height floor depends on its parent:
 * - No definite height (`hasFallbackHeight`): always, so `height: 100%` does
 *   not collapse to 0.
 * - Definite-height horizontal layout: in print only, because print stacks
 *   that row's children and releases its height. Caveat: a row inside a
 *   fixed-height vertical container does not stack in print, so the floor
 *   can exceed a row shorter than the default.
 * - Other definite-height parents: never, so the chart fills the parent and
 *   can shrink below the default.
 *
 * `isHidden` hides the chart while the data table is shown. The chart stays
 * mounted so the ECharts instance keeps its zoom, legend, and timeline state.
 */
export const StyledEChartsChartRoot = styled.div<{
  isStretchHeight?: boolean
  hasFallbackHeight?: boolean
  isInHorizontalLayout?: boolean
  isHidden?: boolean
}>(
  ({
    theme,
    isStretchHeight = false,
    hasFallbackHeight = true,
    isInHorizontalLayout = false,
    isHidden = false,
  }) => ({
    position: "relative",
    width: "100%",
    height: "100%",
    ...(isStretchHeight &&
      hasFallbackHeight && { minHeight: theme.sizes.defaultChartHeight }),
    ...(isStretchHeight &&
      !hasFallbackHeight &&
      isInHorizontalLayout && {
        "@media print": { minHeight: theme.sizes.defaultChartHeight },
      }),
    ...(isHidden && { display: "none" }),
  })
)

/**
 * Fills the root even when the root only has minHeight (percentage height
 * would otherwise compute to auto and leave the chart at 0px).
 */
export const StyledEChartsChartFill = styled.div<{
  isStretchHeight?: boolean
}>(({ isStretchHeight = false }) =>
  isStretchHeight
    ? {
        position: "absolute",
        inset: 0,
      }
    : {
        width: "100%",
        height: "100%",
      }
)

/**
 * The container that ECharts renders its canvas/SVG into. It fills its parent so
 * ECharts can read valid, non-zero dimensions from the DOM element.
 *
 * `isCollapsed` hides the drawing while the container measures 0px tall, and
 * clips it so it does not extend a scrolling parent. The box stays in layout,
 * so it is still measured and the chart shows again once it has room.
 */
export const StyledEChartsChartContainer = styled.div<{
  isDisabled?: boolean
  isCollapsed?: boolean
}>(({ isDisabled = false, isCollapsed = false }) => ({
  width: "100%",
  height: "100%",
  ...(isCollapsed && { visibility: "hidden" as const, overflow: "hidden" }),
  // Block in-chart edits on a disabled selection widget (host-disabled
  // inputs or a dropped connection) so they cannot leak into the first
  // snapshot after re-enable. Display-only charts keep pointer events for
  // tooltips, dataZoom, and toolbox.
  ...(isDisabled ? { pointerEvents: "none" as const } : {}),
  // ECharts sizes its canvas from the on-screen box. Keep that canvas inside
  // the column when the printed page is narrower.
  ...printWidthCapStyles,
  "& canvas, & svg": printGraphicFitStyles,
}))

/** Stacks the chart and an in-place render-error overlay at the same size. */
export const StyledEChartsChartStack = styled.div({
  position: "relative",
  width: "100%",
  height: "100%",
})

/**
 * A styled error message shown when an ECharts option cannot be rendered,
 * matching the error styling used by other charts (e.g. Mermaid).
 */
export const StyledEChartsError = styled.div(({ theme }) => ({
  color: theme.colors.redTextColor,
  backgroundColor: theme.colors.redBackgroundColor,
  padding: theme.spacing.sm,
  borderRadius: theme.radii.default,
  fontSize: theme.fontSizes.sm,
  fontFamily: theme.genericFonts.codeFont,
  whiteSpace: "pre-wrap",
  wordBreak: "break-word",
  width: "100%",
}))

/** Covers the chart so a render error does not overflow the element height. */
export const StyledEChartsErrorOverlay = styled(StyledEChartsError)(
  ({ theme }) => ({
    position: "absolute",
    inset: 0,
    overflow: "auto",
    zIndex: theme.zIndices.priority,
  })
)
