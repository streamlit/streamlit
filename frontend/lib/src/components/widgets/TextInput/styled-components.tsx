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

export const StyledTextInput = styled.div`
  position: relative;
`

/* eslint-disable streamlit-custom/no-hardcoded-theme-values */
/** Visually hidden but accessible to screen readers (standard CSS pattern). */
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

interface StyledInputRootProps {
  $isFocused: boolean
  $hasIcon: boolean
  $hasError: boolean
  $size: InputSizeTokens
}

export const StyledInputRoot = styled.div<StyledInputRootProps>(
  ({ theme, $isFocused, $hasIcon, $hasError, $size }) => ({
    display: "flex",
    alignItems: "center",
    height: $size.height,
    borderWidth: theme.sizes.borderWidth,
    borderStyle: "solid",
    borderColor: $hasError
      ? theme.colors.redTextColor
      : getBorderColor(theme.colors, $isFocused),
    borderRadius: theme.radii.default,
    backgroundColor: $hasError
      ? theme.colors.redBackgroundColor
      : theme.colors.secondaryBg,
    paddingLeft: $hasIcon ? $size.iconInset : 0,
    overflow: "hidden",
    transitionDuration: "200ms",
    transitionProperty: "border",
    transitionTimingFunction: "cubic-bezier(0.2, 0.8, 0.4, 1)",
    // Show the focused border whenever any descendant (input or password toggle)
    // has keyboard focus — handles the case where Tab moves focus to the toggle.
    "&:focus-within": {
      borderColor: $hasError
        ? theme.colors.redTextColor
        : getBorderColor(theme.colors, true),
    },
  })
)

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
  // `type="search"` inputs otherwise render a browser-native clear (×) control
  // that clashes with Streamlit's styling. Hide it so we can show our own
  // consistent clear button (see StyledClearButton) instead.
  "::-webkit-search-cancel-button": { display: "none" },
  "::-webkit-search-decoration": { display: "none" },
  "&[disabled]": {
    cursor: "not-allowed",
    color: theme.colors.fadedText40,
    // Override browser's -webkit-text-fill-color which takes precedence over color
    WebkitTextFillColor: theme.colors.fadedText40,
    // Prevent browsers from applying a gray background to disabled inputs
    backgroundColor: "transparent",
    "::placeholder": { color: theme.colors.fadedText40 },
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
    paddingLeft: 0,
    paddingRight: 0,
    minWidth: theme.iconSizes[$size.iconSize],
    color: $isMaterialIcon ? theme.colors.fadedText60 : "inherit",
    flexShrink: 0,
  })
)

export const StyledEndEnhancers = styled.div({
  display: "flex",
  alignItems: "center",
  flexShrink: 0,
})

export const StyledErrorEnhancer = styled.div<{ $size: InputSizeTokens }>(
  ({ theme, $size }) => ({
    display: "flex",
    alignItems: "center",
    color: theme.colors.redTextColor,
    paddingLeft: theme.spacing.xs,
    paddingRight: $size.trailingPaddingInline,
  })
)

/**
 * Clear (×) button shown for `type="search"` inputs that hold a value. Mirrors
 * the clear-button styling used by other input widgets (e.g. st.number_input).
 */
export const StyledClearButton = styled.button<{ $size: InputSizeTokens }>(
  ({ theme, $size }) => ({
    display: "flex",
    alignItems: "center",
    background: "none",
    border: "none",
    cursor: "pointer",
    // Match the password toggle's horizontal padding so trailing controls sit
    // a consistent distance from the input's right edge.
    padding: `0 ${$size.trailingPaddingInline}`,
    flexShrink: 0,
    ...getSecondaryIconButtonColorStyles(theme),
    ...getMinHitAreaStyles(theme, $size),
  })
)

interface StyledInputInstructionsContainerProps {
  $hasErrorIcon: boolean
  $hasClearButton: boolean
  $hasPasswordToggle: boolean
  $size: InputSizeTokens
}

/**
 * Positions the input instructions (e.g. "Press Enter to apply") so they don't
 * overlap the end enhancers (validation error icon, clear button, and/or
 * password visibility toggle) anchored to the right edge of the input. The
 * `right` offset clears the combined width of whichever end enhancers are
 * currently shown.
 */
export const StyledInputInstructionsContainer =
  styled.div<StyledInputInstructionsContainerProps>(
    ({ theme, $hasErrorIcon, $hasClearButton, $hasPasswordToggle, $size }) => {
      const icon = theme.iconSizes[$size.iconSize]
      const pad = $size.trailingPaddingInline
      const enhancerWidths: string[] = []
      if ($hasErrorIcon) {
        enhancerWidths.push(`${theme.spacing.xs} + ${icon} + ${pad}`)
      }
      if ($hasClearButton) {
        enhancerWidths.push(`${pad} + ${icon} + ${pad}`)
      }
      if ($hasPasswordToggle) {
        enhancerWidths.push(`${pad} + ${icon} + ${pad}`)
      }

      return {
        position: "absolute",
        bottom: 0,
        left: 0,
        right: enhancerWidths.length
          ? `calc(${enhancerWidths.join(" + ")})`
          : 0,
      }
    }
  )

export const StyledPasswordToggle = styled.button<{ $size: InputSizeTokens }>(
  ({ theme, $size }) => ({
    display: "flex",
    alignItems: "center",
    background: "none",
    border: "none",
    cursor: "pointer",
    padding: `0 ${$size.trailingPaddingInline}`,
    color: theme.colors.bodyText,
    flexShrink: 0,
    ...getMinHitAreaStyles(theme, $size),
    "&:hover:not(:disabled)": { opacity: 0.7 },
    "&:disabled": {
      cursor: "not-allowed",
      color: theme.colors.fadedText40,
    },
    // Inset shadow stays inside the button's own bounds and is not clipped by
    // the parent StyledInputRoot's overflow:hidden.
    "&:focus-visible": {
      outline: "none",
      borderRadius: theme.radii.default,
      boxShadow: `inset ${theme.shadows.focusRing}`,
    },
  })
)
