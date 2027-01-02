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
import { Input as RAInput } from "react-aria-components"

import {
  getBorderColor,
  getSecondaryIconButtonColorStyles,
} from "~lib/components/shared/Base/styled-components"
import {
  getMinHitAreaStyles,
  type InputSizeTokens,
} from "~lib/components/shared/InputSize/inputSize"

interface StyledInputContainerProps {
  $isFocused: boolean
  $hasError: boolean
  $size: InputSizeTokens
}

export const StyledInputContainer = styled.div<StyledInputContainerProps>(
  ({ theme, $isFocused, $hasError, $size }) => ({
    display: "flex",
    flexDirection: "row",
    flexWrap: "nowrap",
    alignItems: "center",
    height: $size.height,
    borderWidth: theme.sizes.borderWidth,
    borderStyle: "solid",
    borderColor: $hasError
      ? theme.colors.redTextColor
      : getBorderColor(theme.colors, $isFocused),
    backgroundColor: $hasError
      ? theme.colors.redBackgroundColor
      : theme.colors.secondaryBg,
    transitionDuration: "200ms",
    transitionProperty: "border",
    transitionTimingFunction: "cubic-bezier(0.2, 0.8, 0.4, 1)",
    borderRadius: theme.radii.default,
    overflow: "hidden",
  })
)

export const StyledInputControls = styled.div({
  display: "flex",
  flexDirection: "row",
  alignSelf: "stretch",
})

export const StyledInputControl = styled.button<{ $size: InputSizeTokens }>(
  ({ theme, $size }) => ({
    margin: theme.spacing.none,
    border: "none",
    height: theme.sizes.full,
    display: "flex",
    alignItems: "center",
    width: $size.stepperWidth,
    justifyContent: "center",
    color: theme.colors.bodyText,
    transition: "color 300ms, backgroundColor 300ms",
    backgroundColor: theme.colors.transparent,
    ...getMinHitAreaStyles(theme, $size),
    "&:hover:enabled, &:focus:enabled": {
      color: theme.colors.white,
      backgroundColor: theme.colors.primary,
      transition: "none",
      outline: "none",
    },
    "&:active": {
      outline: "none",
      border: "none",
    },
    "&:disabled": {
      cursor: "not-allowed",
      color: theme.colors.fadedText40,
    },
  })
)

/**
 * The RAInput-based element that receives user keystrokes.
 * Spin-button appearance is suppressed here because NumberInput renders
 * its own +/- controls to the right of the field.
 */
export const StyledInputElement = styled(RAInput, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size: InputSizeTokens }>(({ theme, $size }) => ({
  flex: 1,
  minWidth: 0,
  border: "none",
  background: "transparent",
  outline: "none",
  color: theme.colors.bodyText,
  fontFamily: theme.genericFonts.bodyFont,
  fontSize: theme.fontSizes.sm,
  fontWeight: theme.fontWeights.normal,
  lineHeight: $size.lineHeight,
  paddingTop: $size.paddingBlock,
  paddingBottom: $size.paddingBlock,
  paddingLeft: $size.paddingInlineStart,
  paddingRight: theme.spacing.sm,
  "::placeholder": { color: theme.colors.fadedText70 },
  // Suppress the native spin buttons — NumberInput renders its own controls.
  MozAppearance: "textfield",
  "&::-webkit-inner-spin-button, &::-webkit-outer-spin-button": {
    WebkitAppearance: "none",
    margin: theme.spacing.none,
  },
  "&[disabled]": {
    cursor: "not-allowed",
    color: theme.colors.fadedText40,
    // Override browser's -webkit-text-fill-color which takes precedence over color
    WebkitTextFillColor: theme.colors.fadedText40,
    backgroundColor: "transparent",
    "::placeholder": { color: theme.colors.fadedText40 },
  },
  "&[aria-invalid='true']": {
    color: theme.colors.redTextColor,
  },
}))

interface StyledStartEnhancerProps {
  $isMaterialIcon: boolean
  $size: InputSizeTokens
}

export const StyledStartEnhancer = styled.div<StyledStartEnhancerProps>(
  ({ theme, $isMaterialIcon, $size }) => ({
    display: "flex",
    alignItems: "center",
    paddingLeft: $size.iconInset,
    paddingRight: 0,
    minWidth: theme.iconSizes[$size.iconSize],
    // Material icons are rendered as inactionable decorations — fade them.
    color: $isMaterialIcon ? theme.colors.fadedText60 : "inherit",
    flexShrink: 0,
  })
)

/** Clear (×) button shown when the widget has no default and holds a value. */
export const StyledClearButton = styled.button(({ theme }) => ({
  display: "flex",
  alignItems: "center",
  background: "none",
  border: "none",
  cursor: "pointer",
  padding: `0 ${theme.spacing.twoXS}`,
  flexShrink: 0,
  ...getSecondaryIconButtonColorStyles(theme),
}))

export const StyledEndEnhancer = styled.div(({ theme }) => ({
  display: "flex",
  alignItems: "center",
  color: theme.colors.redTextColor,
  backgroundColor: theme.colors.transparent,
  paddingLeft: theme.spacing.twoXS,
  paddingRight: theme.spacing.twoXS,
  flexShrink: 0,
}))

interface StyledInstructionsContainerProps {
  // If widget is clearable, the instruction needs to be moved a couple
  // pixels to the left to avoid overlapping with the clear button.
  $clearable: boolean
  // If the validation error icon is visible, instructions need the same offset.
  $hasError: boolean
  $size: InputSizeTokens
}

export const StyledInstructionsContainer =
  styled.div<StyledInstructionsContainerProps>(
    ({ theme, $clearable, $hasError, $size }) => ({
      position: "absolute",
      marginRight: theme.spacing.twoXS,
      left: 0,
      // The instructions should be placed after the two controls,
      // clear button, and validation error icon if present.
      right: `calc(${$size.stepperWidth} * 2 + ${
        $clearable ? "1em" : "0em"
      } + ${$hasError ? "1em" : "0em"})`,
    })
  )

/* eslint-disable streamlit-custom/no-hardcoded-theme-values */
// Visually hidden but accessible to screen readers.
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
