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

import type { CSSObject } from "@emotion/react"
import styled from "@emotion/styled"
import { Button, Text } from "react-aria-components"
import {
  UNSTABLE_Toast as Toast,
  UNSTABLE_ToastRegion as ToastRegion,
} from "react-aria-components/Toast"

import { VISUALLY_HIDDEN_STYLES } from "~lib/theme/consts"
import { hasLightBackgroundColor } from "~lib/theme/getColors"
import type { EmotionTheme } from "~lib/theme/types"

/**
 * Brightness of the toast card's ``filter``: it dims the card slightly on a
 * light background and lifts it off a dark one.
 */
export const getToastCardBrightness = (theme: EmotionTheme): number =>
  hasLightBackgroundColor(theme) ? 0.98 : 1.2

/**
 * The shared visual "card" for the toast surface: width, padding, elevation
 * (brightness filter + popover shadow), radius, and colors. Extracted so the
 * react-aria ``StyledToast`` (which backs ``st.toast``) and the standalone,
 * framework-level "install skills" nudge card can share one source of truth
 * for the look without coupling at the queue/data layer. Excludes the
 * ``[data-focus-visible]`` ring, which is specific to the react-aria toast.
 */
export const getToastCardStyle = (theme: EmotionTheme): CSSObject => ({
  display: "flex",
  flexDirection: "row",
  gap: theme.spacing.md,
  width: theme.sizes.toastWidth,
  marginTop: theme.spacing.sm,
  borderRadius: theme.radii.default,
  paddingTop: theme.spacing.lg,
  paddingBottom: theme.spacing.lg,
  paddingLeft: theme.spacing.twoXL,
  paddingRight: theme.spacing.twoXL,
  backgroundColor: theme.colors.bgColor,
  filter: `brightness(${getToastCardBrightness(theme)})`,
  color: theme.colors.bodyText,
  boxShadow: theme.shadows.popover,
  outline: "none",
})

export const StyledToastRegion = styled(ToastRegion)(({ theme }) => ({
  position: "fixed",
  top: theme.sizes.headerHeight,
  right: 0,
  display: "flex",
  flexDirection: "column",
  zIndex: theme.zIndices.toast,
  outline: "none",
  marginLeft: theme.spacing.lg,
  marginRight: theme.spacing.lg,
  "&[data-focus-visible]": {
    boxShadow: theme.shadows.focusRing,
  },
  // React Aria renders an <ol> inside the region — reverse its order
  // so the most recently added toast appears at the top.
  // Scope to the direct child only; toast bodies may contain markdown <ol>s.
  "> ol": {
    display: "flex",
    flexDirection: "column-reverse",
    listStyle: "none",
    margin: 0,
    padding: 0,
  },
})) as typeof ToastRegion

export const StyledToast = styled(Toast)(({ theme }) => ({
  ...getToastCardStyle(theme),
  "&[data-focus-visible]": {
    boxShadow: theme.shadows.focusRing,
  },
})) as typeof Toast

/**
 * The toast's accessible name. Visually hidden because the message itself is
 * the visible content.
 */
export const StyledToastTitle = styled(Text)(VISUALLY_HIDDEN_STYLES)

export const StyledCloseButton = styled(Button)(({ theme }) => ({
  color: theme.colors.fadedText40,
  background: "none",
  border: "none",
  cursor: "pointer",
  flexShrink: 0,
  alignSelf: "flex-start",
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  padding: 0,
  marginRight: `calc(-1 * ${theme.spacing.lg} / 2)`,
  borderRadius: theme.radii.sm,
  "&[data-hovered]": {
    color: theme.colors.bodyText,
  },
  "&[data-focus-visible]": {
    outline: "none",
    boxShadow: theme.shadows.focusRing,
  },
}))

export const StyledViewButton = styled.button(({ theme }) => ({
  fontSize: theme.fontSizes.sm,
  lineHeight: theme.lineHeights.base,
  color: theme.colors.fadedText70,
  backgroundColor: theme.colors.transparent,
  fontFamily: "inherit",
  margin: theme.spacing.none,
  border: "none",
  boxShadow: "none",
  padding: theme.spacing.none,
  borderRadius: theme.radii.sm,
  "&:hover": {
    color: theme.colors.primary,
  },
  "&:focus": {
    outline: "none",
  },
  "&:focus-visible": {
    boxShadow: theme.shadows.focusRing,
  },
}))

export const StyledToastWrapper = styled.div(({ theme }) => ({
  display: "flex",
  flexDirection: "row",
  gap: theme.spacing.lg,
  flex: 1,
  minWidth: 0,

  "> span": {
    marginTop: theme.spacing.twoXS,
  },
}))

export const StyledMessageWrapper = styled.div(({ theme }) => ({
  display: "flex",
  flexDirection: "column",
  gap: theme.spacing.sm,
  alignItems: "start",
  // Align text to the center of the icon when only 1 line.
  justifyContent: "center",
  overflow: "hidden",
  // Keeps the focus rings of controls inside (View more/less, skills nudge
  // actions) from being clipped by overflow: hidden. The equal negative margin
  // leaves the layout unchanged.
  padding: theme.sizes.focusRingWidth,
  margin: `-${theme.sizes.focusRingWidth}`,
  minHeight: "100%",
  fontSize: theme.fontSizes.sm,
  lineHeight: theme.lineHeights.base,
}))

interface StyledClampedTextProps {
  clamped: boolean
}

export const StyledClampedText = styled(Text, {
  shouldForwardProp: prop => prop !== "clamped",
})<StyledClampedTextProps>(({ clamped }) => ({
  ...(clamped && {
    display: "-webkit-box",
    WebkitLineClamp: 3,
    // eslint-disable-next-line @typescript-eslint/no-deprecated -- -webkit-line-clamp only works with -webkit-box-orient.
    WebkitBoxOrient: "vertical",
    overflow: "hidden",
  }),
}))
