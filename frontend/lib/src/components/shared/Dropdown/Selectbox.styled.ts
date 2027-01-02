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
import { Button, Group, Input, ListBox, Popover } from "react-aria-components"

import {
  getBorderColor,
  getOverlayZIndex,
  getPopoverContainerStyle,
  getSecondaryIconButtonColorStyles,
} from "~lib/components/shared/Base/styled-components"
import {
  getMinHitAreaStyles,
  type InputSizeTokens,
} from "~lib/components/shared/InputSize/inputSize"
import { VISUALLY_HIDDEN_STYLES } from "~lib/theme/consts"
import type { EmotionTheme } from "~lib/theme/types"

/**
 * Calculate the right inset for dropdown items, accounting for scrollbar
 * gutter and border width. Mirrors the helper in the shared Dropdown
 * styled-components so item padding matches between Selectbox and Multiselect.
 */
function getRightInset(theme: EmotionTheme): string {
  return `max(0px, calc(${theme.sizes.tagMarginInsideBorder} - var(--scrollbar-gutter-size, 0px)))`
}

/**
 * Outer row container for the ComboBox trigger: input + buttons.
 * Uses `[data-focus-within]` (set by React Aria when any descendant is
 * focused) to switch border colour to `primary`, mirroring the focus ring
 * on other Streamlit input widgets. `[data-invalid]` (set by React Aria from
 * the ComboBox's `isInvalid`) shows the invalid-input chrome.
 */
export const StyledGroup = styled(Group, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size: InputSizeTokens }>(({ theme, $size }) => ({
  // Positioning context for the absolutely positioned StyledStartEnhancer.
  position: "relative",
  display: "flex",
  flexDirection: "row",
  alignItems: "stretch",
  width: "100%",
  // Use a fixed height so that subpixel line-height rounding in
  // WebKit/Chromium cannot push the element 1px over the minimum.
  // overflow:hidden prevents any content from leaking.
  height: $size.height,
  overflow: "hidden",
  borderLeftWidth: theme.sizes.borderWidth,
  borderRightWidth: theme.sizes.borderWidth,
  borderTopWidth: theme.sizes.borderWidth,
  borderBottomWidth: theme.sizes.borderWidth,
  borderStyle: "solid",
  borderColor: getBorderColor(theme.colors, false),
  boxSizing: "border-box",
  borderRadius: theme.radii.default,
  backgroundColor: theme.colors.secondaryBg,
  "&[data-focus-within]": {
    borderColor: getBorderColor(theme.colors, true),
  },
  // Declared after focus-within so the error border also shows while focused,
  // as in st.text_input.
  "&[data-invalid]": {
    borderColor: theme.colors.redTextColor,
    backgroundColor: theme.colors.redBackgroundColor,
  },
}))

/** Error icon between the input and the trailing clear and open buttons. */
export const StyledErrorIcon = styled.div(({ theme }) => ({
  display: "flex",
  alignItems: "center",
  flexShrink: 0,
  paddingLeft: theme.spacing.twoXS,
  color: theme.colors.redTextColor,
}))

export const StyledVisuallyHidden = styled.span(VISUALLY_HIDDEN_STYLES)

/**
 * Decorative start icon drawn over the input's left padding (see `$hasIcon`
 * on StyledInput). It ignores pointer events, so clicks reach the input and
 * open the dropdown. Size, inset, and color match the st.text_input and
 * st.number_input start icon.
 */
export const StyledStartEnhancer = styled.div<{
  $isMaterialIcon: boolean
  $size: InputSizeTokens
}>(({ theme, $isMaterialIcon, $size }) => ({
  position: "absolute",
  top: 0,
  bottom: 0,
  left: $size.iconInset,
  display: "flex",
  alignItems: "center",
  minWidth: theme.iconSizes[$size.iconSize],
  pointerEvents: "none",
  // Fade Material icons so they read as decoration, not a control.
  color: $isMaterialIcon ? theme.colors.fadedText60 : "inherit",
}))

/**
 * The text input inside the ComboBox. Grows to fill available space and
 * shows `$placeholderColor` when disabled (faded vs. normal faded text).
 *
 * `$typingDisabled` (FILTER_MODE_NONE) hides the text caret and shows a pointer
 * cursor so the input looks non-editable — like a plain select — even though it
 * stays focusable for keyboard navigation.
 *
 * `$hasIcon` widens the left padding to make room for StyledStartEnhancer, so
 * the text starts where it does in st.text_input and st.number_input with an
 * icon.
 */
export const StyledInput = styled(Input, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{
  $placeholderColor?: string
  $typingDisabled?: boolean
  $hasIcon?: boolean
  $size: InputSizeTokens
}>(
  ({
    theme,
    $placeholderColor,
    $typingDisabled = false,
    $hasIcon = false,
    $size,
  }) => ({
    flexGrow: 1,
    flexShrink: 1,
    minWidth: theme.spacing.threeXS,
    padding: `${$size.paddingBlock} ${theme.spacing.sm}`,
    ...($hasIcon && {
      paddingLeft: `calc(${$size.iconInset} + ${theme.iconSizes[$size.iconSize]} + ${$size.paddingInlineStart})`,
    }),
    border: "none",
    outline: "none",
    background: "transparent",
    fontSize: theme.fontSizes.sm,
    lineHeight: $size.lineHeight,
    fontWeight: theme.fontWeights.normal,
    color: theme.colors.bodyText,
    caretColor: $typingDisabled ? "transparent" : theme.colors.bodyText,
    cursor: $typingDisabled ? "pointer" : undefined,
    // Non-selectable text reinforces the non-editable, plain-select feel.
    userSelect: $typingDisabled ? "none" : undefined,
    boxSizing: "border-box",
    "&::placeholder": {
      color: $placeholderColor ?? theme.colors.fadedText70,
    },
    "&[data-disabled]": {
      cursor: "not-allowed",
      color: theme.colors.fadedText40,
    },
  })
)

/** Chevron button that opens/closes the dropdown list. */
export const StyledOpenButton = styled(Button, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size: InputSizeTokens }>(({ theme, $size }) => ({
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  flexShrink: 0,
  paddingRight: $size.trailingPaddingInline,
  paddingLeft: theme.spacing.twoXS,
  border: "none",
  background: "transparent",
  cursor: "pointer",
  color: theme.colors.bodyText,
  ...getMinHitAreaStyles(theme, $size),
  "&[data-disabled]": {
    cursor: "not-allowed",
    color: theme.colors.fadedText40,
  },
}))

/**
 * Clear-value button rendered between the input and the open button when
 * `clearable` is true and a value is selected.
 */
export const StyledClearButton = styled(Button, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size: InputSizeTokens }>(({ theme, $size }) => ({
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  flexShrink: 0,
  padding: theme.spacing.threeXS,
  width: $size.clearButtonWidth,
  border: "none",
  background: "transparent",
  cursor: "pointer",
  ...getSecondaryIconButtonColorStyles(theme),
  ...getMinHitAreaStyles(theme, $size),
}))

/**
 * Popover that positions the options list below the trigger group.
 * Uses the shared popover container style (border-radius, border, shadow)
 * and constrains the max height to match other Streamlit dropdowns.
 *
 * Positioning is handled by Floating UI (applied via the style prop) rather
 * than React Aria's useOverlayPosition. The !important overrides neutralize
 * RAC's imperative inline style writes so Floating UI's transform takes over.
 */
export const StyledPopover = styled(Popover)<{ $isInSidebar?: boolean }>(
  ({ theme, $isInSidebar = false }) => ({
    ...getPopoverContainerStyle(theme),
    backgroundColor: $isInSidebar
      ? theme.colors.secondaryBg
      : theme.colors.bgColor,
    zIndex: getOverlayZIndex(theme),
    maxHeight: `min(${theme.sizes.maxDropdownHeight}, 70vh)`,
    overflow: "hidden",
    // Override RAC's useOverlayPosition imperative style writes.
    // Floating UI with strategy:"fixed" positions via transform: translate(x,y)
    // while emitting top:0/left:0 as the origin. These !important overrides
    // pin RAC's top/left to 0 so the transform controls placement. If a future
    // Floating UI version switches to direct top/left positioning instead of
    // transform, these overrides would need to be removed.

    ...({
      position: "fixed !important",
      top: "0 !important",
      left: "0 !important",
      right: "auto !important",
      bottom: "auto !important",
    } as Record<string, string>),
  })
)

/**
 * The scrollable list of options. The popover controls overflow.
 *
 * React Aria renders every option to build its collection on mount, even
 * when the dropdown is closed. Apply row styles here so Emotion processes
 * them once per listbox render.
 */
export const StyledListBox = styled(ListBox, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size: InputSizeTokens }>(({ theme, $size }) => ({
  outline: "none",
  maxHeight: `min(${theme.sizes.maxDropdownHeight}, 70vh)`,
  overflowY: "auto",
  overflowX: "hidden",
  paddingTop: theme.spacing.none,
  paddingBottom: theme.spacing.none,
  paddingLeft: theme.spacing.none,
  paddingRight: theme.spacing.none,
  listStyle: "none",
  margin: theme.spacing.none,
  "& [data-selectbox-option]": {
    display: "flex",
    alignItems: "center",
    height: $size.dropdownItemHeight,
    paddingLeft: theme.sizes.tagMarginInsideBorder,
    paddingRight: getRightInset(theme),
    cursor: "pointer",
    background: "transparent",
    fontSize: theme.fontSizes.sm,
    fontWeight: theme.fontWeights.normal,
    color: theme.colors.bodyText,
    outline: "none",
    position: "relative",
    "& [data-item-hl]": {
      height: $size.dropdownHighlightHeight,
    },
    // Delegate the highlight to the inner pill wrapper.
    "&[data-hovered] [data-item-hl], &[data-focused] [data-item-hl]": {
      backgroundColor: theme.colors.darkenedBgMix15,
    },
    "&[data-disabled]": {
      cursor: "not-allowed",
      color: theme.colors.fadedText40,
    },
    // Bottom separator under the Add option.
    '&[data-selectbox-option="creatable"]::after': {
      content: '""',
      position: "absolute",
      bottom: 0,
      left: theme.sizes.tagMarginInsideBorder,
      right: theme.sizes.tagMarginInsideBorder,
      height: theme.sizes.borderWidth,
      backgroundColor: theme.colors.fadedText10,
      transform: "translateY(50%)",
    },
  },
}))

/**
 * Message shown when filtering leaves the dropdown without any options.
 * Matches the empty state used by the Multiselect dropdown.
 */
export const StyledEmptyState = styled.span(({ theme }) => ({
  boxSizing: "border-box",
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  width: "100%",
  height: theme.sizes.emptyDropdownHeight,
  padding: theme.spacing.sm,
  color: theme.colors.fadedText70,
  fontSize: theme.fontSizes.sm,
  fontWeight: theme.fontWeights.normal,
  lineHeight: theme.lineHeights.base,
  textAlign: "center",
  cursor: "not-allowed",
}))

/**
 * Inner pill wrapper rendered inside each option row. Mirrors
 * `StyledHighlightWrapper` from the shared Dropdown styled-components:
 * a rounded pill (`radii.md2`) at `elementHighlightHeight` that receives
 * the hover/focus background, creating the "pill inside a row" visual that
 * matches the Multiselect dropdown.
 */
export const StyledItemHighlight = styled.div(({ theme }) => ({
  flexGrow: 1,
  display: "flex",
  alignItems: "center",
  paddingLeft: theme.spacing.sm,
  paddingRight: theme.spacing.sm,
  height: theme.sizes.elementHighlightHeight,
  borderRadius: theme.radii.md2,
  background: "transparent",
  overflow: "hidden",
  whiteSpace: "nowrap",
  transition: "background 50ms ease",
  minWidth: 0,
}))
