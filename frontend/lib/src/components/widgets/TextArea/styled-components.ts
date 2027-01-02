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

import type { InputSizeTokens } from "~lib/components/shared/InputSize/inputSize"
import { VISUALLY_HIDDEN_STYLES } from "~lib/theme/consts"

export const StyledTextAreaContainer = styled.div<{
  $isStretchHeight: boolean
}>(({ $isStretchHeight }) => ({
  // Only a stretch-height text area fills its element container. Otherwise, a
  // container stretched by its row (for example with
  // vertical_alignment="distribute") would show an empty field below the
  // textarea.
  height: $isStretchHeight ? "100%" : "auto",
  display: "flex",
  flexDirection: "column",
  // Anchors the absolutely positioned input instructions to the field instead
  // of a taller element container.
  position: "relative",
}))

export const StyledTextAreaRoot = styled.div<{ $hasError: boolean }>(
  ({ theme, $hasError }) => ({
    // Anchors the absolutely positioned required-error icon.
    position: "relative",
    border: `${theme.sizes.borderWidth} solid`,
    borderColor: $hasError
      ? theme.colors.redTextColor
      : (theme.colors.widgetBorderColor ?? theme.colors.secondaryBg),
    borderRadius: theme.radii.default,
    backgroundColor: $hasError
      ? theme.colors.redBackgroundColor
      : theme.colors.secondaryBg,
    flexGrow: 1,
    "&:focus-within": {
      borderColor: $hasError
        ? theme.colors.redTextColor
        : theme.colors.primary,
    },
  })
)

export const StyledTextAreaInput = styled.textarea<{
  $height: string
  $maxHeight: string
  $resize: "vertical" | "none"
  $hasError: boolean
  $size: InputSizeTokens
}>(({ theme, $height, $maxHeight, $resize, $hasError, $size }) => ({
  width: "100%",
  height: $height,
  maxHeight: $maxHeight,
  // The root's border adds to this, so subtract it to keep the minimum field
  // height at the size's minimum height (largestElementHeight at large).
  minHeight: `calc(${$size.bulky.minHeight} - 2 * ${theme.sizes.borderWidth})`,
  resize: $resize,
  fontWeight: theme.fontWeights.normal,
  lineHeight: theme.lineHeights.inputWidget,
  fontFamily: "inherit",
  fontSize: theme.fontSizes.sm,
  color: "inherit",
  backgroundColor: "transparent",
  border: "none",
  outline: "none",
  boxSizing: "border-box",
  display: "block",
  overflowY: "auto",
  padding: `${$size.bulky.textAreaPaddingBlock} ${$size.bulky.textAreaPaddingInline}`,
  // Keeps the placeholder and whitespace-only text clear of the error icon,
  // matching the error icon's footprint in st.text_input.
  paddingRight: $hasError
    ? `calc(${theme.spacing.xs} + ${theme.iconSizes.base} + ${theme.spacing.sm})`
    : undefined,
  "&::placeholder": { color: theme.colors.fadedText70 },
  "&:disabled": {
    cursor: "not-allowed",
    color: theme.colors.fadedText40,
    WebkitTextFillColor: theme.colors.fadedText40,
    "&::placeholder": { color: theme.colors.fadedText40 },
  },
}))

/**
 * Required-error icon in the top-right corner of the field, vertically
 * centered on the first line of text.
 */
export const StyledErrorIcon = styled.div<{ $size: InputSizeTokens }>(
  ({ theme, $size }) => ({
    position: "absolute",
    // Matches the textarea's top padding.
    top: $size.bulky.textAreaPaddingBlock,
    // Same right inset as the error icon in st.text_input.
    right: theme.spacing.sm,
    // Height of one text line, so alignItems centers the icon on the first line.
    height: `calc(${theme.fontSizes.sm} * ${theme.lineHeights.inputWidget})`,
    display: "flex",
    alignItems: "center",
    color: theme.colors.redTextColor,
  })
)

export const StyledVisuallyHidden = styled.span(VISUALLY_HIDDEN_STYLES)
