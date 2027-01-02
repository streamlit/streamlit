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
import { getLuminance } from "color2k"
import { DateInput, DateSegment, TimeField } from "react-aria-components"

import {
  getBorderColor,
  getSecondaryIconButtonColorStyles,
} from "~lib/components/shared/Base/styled-components"
import type { InputSizeTokens } from "~lib/components/shared/InputSize/inputSize"

/** Outermost wrapper for layout. */
export const StyledTimeFieldContainer = styled.div({
  width: "100%",
})

/** TimeField fills the flex row so error/clear icons stay at the trailing edge. */
export const StyledTimeField = styled(TimeField)({
  flex: 1,
})

/**
 * Visual container for the time input (border, background).
 *
 * Padding lives on StyledTimeFieldInput (React Aria's DateInput), where React
 * Aria focuses the last segment on press. `focusNearestSegmentOnMouseDown`
 * focuses the nearest segment for a press on other wrapper chrome, such as the
 * error icon, so the field stays focused.
 */
export const StyledTimeInputWrapper = styled.div<{ $size: InputSizeTokens }>(
  ({ theme, $size }) => ({
    display: "flex",
    alignItems: "center",
    width: "100%",
    height: $size.height,
    borderRadius: theme.radii.default,
    borderWidth: theme.sizes.borderWidth,
    borderStyle: "solid",
    borderColor: getBorderColor(theme.colors, false),
    backgroundColor: theme.colors.secondaryBg,
    cursor: "text",
    fontSize: theme.fontSizes.sm,
    lineHeight: $size.lineHeight,
    "&:focus-within": {
      borderColor: getBorderColor(theme.colors, true),
      outline: "none",
    },
    "&[data-has-error]": {
      borderColor: theme.colors.redTextColor,
      backgroundColor: theme.colors.redBackgroundColor,
    },
    "&[data-disabled]": {
      color: theme.colors.fadedText40,
      cursor: "not-allowed",
    },
  })
)

/** React Aria input that fills the wrapper. A press on its padding focuses the last segment. */
export const StyledTimeFieldInput = styled(DateInput, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size: InputSizeTokens }>(({ theme, $size }) => ({
  display: "flex",
  alignItems: "center",
  flex: 1,
  paddingTop: $size.paddingBlock,
  paddingBottom: $size.paddingBlock,
  paddingLeft: $size.segmentInset,
  paddingRight: theme.spacing.sm,
  outline: "none",
}))

/** Individual hour, minute, or literal separator segment. */
export const StyledTimeSegment = styled(DateSegment)(({ theme }) => {
  const isLightPrimary = getLuminance(theme.colors.primary) > 0.5

  return {
    paddingLeft: theme.spacing.threeXS,
    paddingRight: theme.spacing.threeXS,
    borderRadius: theme.radii.sm,
    color: theme.colors.bodyText,
    caretColor: "transparent",
    outline: "none",
    fontWeight: theme.fontWeights.normal,
    "&[data-type=literal]": {
      color: theme.colors.fadedText70,
      padding: 0,
    },
    "&[data-placeholder]": {
      color: theme.colors.fadedText70,
    },
    // focused must come after placeholder so contrast text always wins on the
    // primary-colored focused highlight, even when the segment is still a placeholder.
    "&[data-focused]": {
      backgroundColor: theme.colors.primary,
      color: isLightPrimary ? theme.colors.black : theme.colors.white,
    },
    // When disabled, inherit the fadedText40 color set on StyledTimeInputWrapper.
    // Without this, the explicit color: bodyText above blocks CSS inheritance.
    "&[data-disabled]": {
      color: "inherit",
    },
  }
})

/** Error icon, flex item to the right of the time segments. */
export const StyledErrorIconContainer = styled.div<{
  $size: InputSizeTokens
}>(({ theme, $size }) => ({
  display: "flex",
  alignItems: "center",
  color: theme.colors.redTextColor,
  paddingLeft: theme.spacing.twoXS,
  paddingRight: $size.trailingPaddingInline,
  flexShrink: 0,
}))

/** Clear button, flex item to the right of the time segments (or error icon). */
export const StyledClearButton = styled.button<{ $size: InputSizeTokens }>(
  ({ theme, $size }) => ({
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    background: "none",
    border: "none",
    // Round the button so the focus ring follows its shape, matching the Multiselect clear button.
    borderRadius: theme.radii.default,
    cursor: "pointer",
    padding: `0 ${theme.spacing.twoXS}`,
    marginRight: $size.trailingPaddingInline,
    flexShrink: 0,
    ...getSecondaryIconButtonColorStyles(theme),
    "&:focus": {
      outline: "none",
    },
    "&:focus-visible": {
      boxShadow: theme.shadows.focusRing,
    },
  })
)

/* eslint-disable streamlit-custom/no-hardcoded-theme-values */
/** Visually hidden but accessible to screen readers. */
export const StyledVisuallyHidden = styled.span({
  position: "absolute",
  width: "1px",
  height: "1px",
  padding: 0,
  margin: "-1px",
  overflow: "hidden",
  clipPath: "inset(50%)",
  whiteSpace: "nowrap",
  border: 0,
})
/* eslint-enable streamlit-custom/no-hardcoded-theme-values */
