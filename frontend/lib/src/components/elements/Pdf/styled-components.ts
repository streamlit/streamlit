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
import { transparentize } from "color2k"

import {
  PDF_SEARCH_CURRENT_MATCH_CLASS,
  PDF_SEARCH_MATCH_CLASS,
} from "./pdfSearchText"

interface StyledPdfScrollAreaProps {
  /**
   * Blocks selecting (and so copying) page text, for `client.disableDataExport`.
   * Search and screen readers still read the text layer.
   */
  isTextSelectionDisabled: boolean
}

/**
 * The scroll box that holds the pages and the loading and error states. It
 * is focusable, so keyboard users can scroll it with the arrow and page keys.
 */
export const StyledPdfScrollArea = styled.div<StyledPdfScrollAreaProps>(
  ({ theme, isTextSelectionDisabled }) => ({
    position: "relative",
    height: theme.sizes.full,
    overflow: "auto",
    backgroundColor: theme.colors.secondaryBg,
    borderRadius: theme.radii.default,
    userSelect: isTextSelectionDisabled ? "none" : undefined,
    "&:focus-visible": {
      // The viewer root draws the ring; this box would clip its own.
      outline: "none",
    },
  })
)

/**
 * The viewer root. It fills the element container, which carries the
 * `height` set in Python, or the fullscreen height.
 */
export const StyledPdfContainer = styled.div(({ theme }) => ({
  position: "relative",
  width: theme.sizes.full,
  height: theme.sizes.full,
  overflow: "hidden",
  backgroundColor: theme.colors.bgColor,
  borderRadius: theme.radii.default,
  [`&:has(> ${StyledPdfScrollArea}:focus-visible)`]: {
    boxShadow: theme.shadows.focusRing,
  },
}))

/** Centered column for the loading and error states. */
export const StyledPdfMessage = styled.div(({ theme }) => ({
  display: "flex",
  flexDirection: "column",
  alignItems: "center",
  justifyContent: "center",
  gap: theme.spacing.md,
  padding: theme.spacing.threeXL,
  textAlign: "center",
  color: theme.colors.bodyText,
  fontSize: theme.fontSizes.sm,
}))

export const StyledPdfErrorIcon = styled.div(({ theme }) => ({
  fontSize: theme.fontSizes.fourXL,
  lineHeight: theme.lineHeights.none,
}))

export const StyledPdfErrorTitle = styled.div(({ theme }) => ({
  fontSize: theme.fontSizes.md,
  fontWeight: theme.fontWeights.semiBold,
}))

/**
 * Wraps the react-pdf document. The top padding matches the gap below each
 * page, so the first page starts one gap below the top edge.
 *
 * It also styles the search highlights, the `<mark>` elements that the search
 * adds to the text layers through react-pdf's custom text renderer. The text
 * layer's text is transparent over the canvas, so the highlights are
 * translucent and keep it transparent.
 * Pages render on white in both themes.
 */
export const StyledPdfDocument = styled.div(({ theme }) => ({
  position: "relative",
  width: theme.sizes.full,
  paddingTop: theme.spacing.md,
  [`.${PDF_SEARCH_MATCH_CLASS}`]: {
    color: theme.colors.transparent,
    backgroundColor: transparentize(theme.colors.yellowColor, 0.6),
    borderRadius: theme.radii.sm,
  },
  [`.${PDF_SEARCH_CURRENT_MATCH_CLASS}`]: {
    backgroundColor: transparentize(theme.colors.orangeColor, 0.4),
  },
}))

/** The virtualized list; its height is the virtualizer's total size. */
export const StyledPdfPageList = styled.div(({ theme }) => ({
  position: "relative",
  width: theme.sizes.full,
}))

/**
 * One virtualized page, absolutely positioned by the virtualizer. The bottom
 * padding is the gap between pages and is part of the measured size.
 */
export const StyledPdfVirtualPage = styled.div(({ theme }) => ({
  position: "absolute",
  top: 0,
  paddingBottom: theme.spacing.md,
}))

export const StyledPdfPageFrame = styled.div(({ theme }) => ({
  backgroundColor: theme.colors.bgColor,
  boxShadow: `0 ${theme.sizes.borderWidth} ${theme.spacing.twoXS} 0 ${theme.colors.borderColorLight}`,
  borderRadius: theme.radii.default,
}))

interface StyledPdfPagePlaceholderProps {
  /** Estimated rendered page height in CSS pixels. */
  heightPx: number
}

export const StyledPdfPagePlaceholder =
  styled.div<StyledPdfPagePlaceholderProps>(({ theme, heightPx }) => ({
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    height: `${heightPx}px`,
    backgroundColor: theme.colors.secondaryBg,
    border: `${theme.sizes.borderWidth} solid ${theme.colors.borderColorLight}`,
    color: theme.colors.bodyText,
    fontSize: theme.fontSizes.sm,
  }))

interface StyledPdfZoomControlsProps {
  isVisible: boolean
}

/**
 * The zoom button stack in the top-right corner. It shows while the pointer
 * is over the viewer, until a scroll or 5 seconds without pointer movement
 * hide it, and while one of its buttons has keyboard focus, so keyboard users
 * can reach it. When hidden, it ignores pointer events.
 */
export const StyledPdfZoomControls = styled.div<StyledPdfZoomControlsProps>(
  ({ theme, isVisible }) => ({
    position: "absolute",
    top: theme.spacing.sm,
    right: theme.spacing.sm,
    zIndex: theme.zIndices.priority,
    display: "flex",
    flexDirection: "column",
    overflow: "hidden",
    backgroundColor: theme.colors.bgColor,
    borderRadius: theme.radii.sm,
    boxShadow: `0 0 0 ${theme.spacing.threeXS} ${theme.colors.borderColorLight}`,
    opacity: isVisible ? 1 : 0,
    pointerEvents: isVisible ? "auto" : "none",
    transition: "opacity 200ms ease",
    // Keyboard focus only: a clicked button keeps focus in most browsers,
    // which would keep the controls showing after the pointer leaves.
    "&:has(:focus-visible)": {
      opacity: 1,
      pointerEvents: "auto",
    },
  })
)

export const StyledPdfZoomButton = styled.button(({ theme }) => ({
  position: "relative",
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  width: theme.iconSizes.twoXL,
  height: theme.iconSizes.twoXL,
  margin: theme.spacing.none,
  padding: theme.spacing.none,
  border: "none",
  borderRadius: 0,
  backgroundColor: theme.colors.transparent,
  color: theme.colors.bodyText,
  cursor: "pointer",
  userSelect: "none",
  "& + &": {
    borderTop: `${theme.sizes.borderWidth} solid ${theme.colors.borderColorLight}`,
  },
  "&:hover:enabled": {
    backgroundColor: theme.colors.borderColorLight,
  },
  "&:focus-visible": {
    outline: `${theme.sizes.focusOutlineWidth} solid ${theme.colors.primary}`,
    outlineOffset: `-${theme.sizes.focusOutlineWidth}`,
    zIndex: theme.zIndices.priority,
  },
  "&:disabled": {
    cursor: "not-allowed",
    color: theme.colors.fadedText40,
  },
}))

/**
 * The find bar. It sits in the top-right corner, left of the zoom stack, and
 * shrinks its input in narrow viewers.
 */
export const StyledPdfSearchBar = styled.div(({ theme }) => ({
  position: "absolute",
  top: theme.spacing.sm,
  right: `calc(${theme.spacing.sm} * 2 + ${theme.iconSizes.twoXL})`,
  maxWidth: `calc(${theme.sizes.full} - ${theme.spacing.sm} * 3 - ${theme.iconSizes.twoXL})`,
  zIndex: theme.zIndices.priority,
  display: "flex",
  alignItems: "center",
  gap: theme.spacing.twoXS,
  padding: theme.spacing.twoXS,
  backgroundColor: theme.colors.bgColor,
  borderRadius: theme.radii.default,
  boxShadow: `0 0 0 ${theme.spacing.threeXS} ${theme.colors.borderColorLight}`,
  color: theme.colors.bodyText,
  fontSize: theme.fontSizes.sm,
}))

export const StyledPdfSearchInput = styled.input(({ theme }) => ({
  flex: "1 1 auto",
  minWidth: 0,
  width: theme.sizes.minMenuWidth,
  height: theme.iconSizes.twoXL,
  margin: theme.spacing.none,
  padding: `${theme.spacing.none} ${theme.spacing.sm}`,
  border: `${theme.sizes.borderWidth} solid ${theme.colors.borderColor}`,
  borderRadius: theme.radii.default,
  backgroundColor: theme.colors.secondaryBg,
  color: theme.colors.bodyText,
  fontSize: theme.fontSizes.sm,
  "&::placeholder": {
    color: theme.colors.fadedText60,
  },
  // Like Streamlit's text inputs, focus shows as a primary-color border.
  "&:focus": {
    outline: "none",
    borderColor: theme.colors.primary,
  },
}))

/** The "n of m" match count, announced to screen readers when it changes. */
export const StyledPdfSearchStatus = styled.span(({ theme }) => ({
  flexShrink: 0,
  padding: `${theme.spacing.none} ${theme.spacing.twoXS}`,
  color: theme.colors.fadedText60,
  whiteSpace: "nowrap",
}))

export const StyledPdfSearchButton = styled.button(({ theme }) => ({
  display: "flex",
  flexShrink: 0,
  alignItems: "center",
  justifyContent: "center",
  width: theme.iconSizes.twoXL,
  height: theme.iconSizes.twoXL,
  margin: theme.spacing.none,
  padding: theme.spacing.none,
  border: "none",
  borderRadius: theme.radii.default,
  backgroundColor: theme.colors.transparent,
  color: theme.colors.bodyText,
  cursor: "pointer",
  "&:hover:enabled": {
    backgroundColor: theme.colors.borderColorLight,
  },
  "&:focus-visible": {
    outline: `${theme.sizes.focusOutlineWidth} solid ${theme.colors.primary}`,
    outlineOffset: `-${theme.sizes.focusOutlineWidth}`,
  },
  "&:disabled": {
    cursor: "not-allowed",
    color: theme.colors.fadedText40,
  },
}))
