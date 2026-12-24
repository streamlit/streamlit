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
import { hasLightBackgroundColor } from "~lib/theme/getColors"

interface StyledDeckGlChartProps {
  isStretchHeight?: boolean
  /**
   * Whether a stretch chart keeps the default map height as its minimum,
   * because its parent has no definite height to fill.
   */
  hasFallbackHeight?: boolean
}

export const StyledDeckGlChart = styled.div<StyledDeckGlChartProps>(
  ({ theme, isStretchHeight = false, hasFallbackHeight = false }) => ({
    position: "relative",
    height: "100%",
    width: "100%",
    // Minimum height is not used when pixel height is provided by user so we don't restrict users from setting small heights.
    ...(isStretchHeight && {
      minHeight: hasFallbackHeight ? theme.sizes.defaultMapHeight : "6.25rem",
    }),
    ...printWidthCapStyles,
  })
)

/**
 * Wrapper around the DeckGL component that clips the map content with border-radius.
 * Kept separate from StyledDeckGlChart to avoid clipping the toolbar.
 * Uses absolute positioning to fill the parent, which works even when the parent
 * only has minHeight defined (e.g., height="stretch" outside a container).
 */
export const StyledMapContainer = styled.div(({ theme }) => ({
  position: "absolute",
  inset: 0,
  borderRadius: theme.radii.default,
  overflow: "hidden",
  // The base map and deck.gl canvases keep their on-screen pixel size.
  "& canvas": printGraphicFitStyles,
  // deck.gl positions tooltips relative to `.deck-widgets-root`, so the root
  // must overlay the canvas without intercepting pointer events. Omit
  // `!important` so deck.gl's inline styles take precedence once a release
  // sets them.
  // TODO: Remove once @deck.gl/react includes
  // https://github.com/visgl/deck.gl/pull/10724.
  ".deck-widgets-root": {
    position: "absolute",
    inset: 0,
    pointerEvents: "none",
  },
}))

export const StyledNavigationControlContainer = styled.div(({ theme }) => ({
  position: "absolute",
  right: "2.625rem",
  top: theme.spacing.md,
  zIndex: theme.zIndices.priority,

  ".mapboxgl-ctrl.mapboxgl-ctrl-group": {
    // Ensures that the border-radius of the zoom buttons is visible
    overflow: "hidden",
    background: theme.colors.bgColor,
  },

  // Update zoom buttons based on the active theme
  "button:not(:disabled)": {
    background: theme.colors.bgColor,
    width: theme.iconSizes.twoXL,
    height: theme.iconSizes.twoXL,

    // Add a separator between buttons
    "& + button": {
      borderTopColor: theme.colors.borderColor,
    },

    ".mapboxgl-ctrl-icon": {
      backgroundSize: theme.iconSizes.twoXL,
      "&:hover": {
        backgroundColor: theme.colors.darkenedBgMix25,
      },
    },

    // On dark backgrounds, invert the color for the + and - symbols
    "& span": {
      filter: hasLightBackgroundColor(theme) ? "" : "invert(100%)",
    },
  },
}))
