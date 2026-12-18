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

import type { MouseEvent, ReactNode } from "react"

import styled, { type CSSObject } from "@emotion/styled"
import { darken, getContrast, lighten, transparentize } from "color2k"
import { ToggleButton, ToggleButtonGroup } from "react-aria-components"

import type { ButtonControlSize } from "~lib/components/shared/BaseButton/buttonSize"
import { getHorizontalOverflowFadeStyles } from "~lib/components/shared/horizontalOverflowFade"
import { VISUALLY_HIDDEN_STYLES } from "~lib/theme/consts"
import type { EmotionTheme } from "~lib/theme/types"

export enum BaseButtonKind {
  PRIMARY = "primary",
  SECONDARY = "secondary",
  TERTIARY = "tertiary",
  GHOST = "ghost",
  BORDERLESS_ICON = "borderlessIcon",
  BORDERLESS_ICON_ACTIVE = "borderlessIconActive",
  MINIMAL = "minimal",
  PRIMARY_FORM_SUBMIT = "primaryFormSubmit",
  SECONDARY_FORM_SUBMIT = "secondaryFormSubmit",
  TERTIARY_FORM_SUBMIT = "tertiaryFormSubmit",
  HEADER_BUTTON = "header",
  HEADER_NO_PADDING = "headerNoPadding",
  ELEMENT_TOOLBAR = "elementToolbar",
  PILLS = "pills",
  PILLS_ACTIVE = "pillsActive",
  SEGMENTED_CONTROL = "segmented_control",
  SEGMENTED_CONTROL_ACTIVE = "segmented_controlActive",
}

export enum BaseButtonSize {
  XSMALL = "xsmall",
  SMALL = "small",
  MEDIUM = "medium",
  LARGE = "large",
}

export interface BaseButtonProps {
  kind: BaseButtonKind
  size?: BaseButtonSize
  /** Public size preset. `size` selects the internal style preset. */
  controlSize?: ButtonControlSize
  onClick?: (event: MouseEvent<HTMLButtonElement>) => void
  disabled?: boolean
  // If true, the button should take up container's full width
  containerWidth?: boolean
  children: ReactNode
  autoFocus?: boolean
  "data-testid"?: string
  "aria-label"?: string
  "aria-disabled"?: boolean
  "aria-haspopup"?: "menu" | "true" | "dialog" | "listbox" | "tree" | "grid"
  "aria-expanded"?: boolean
  "aria-controls"?: string
}

// BaseButton supplies defaults for most props. ARIA attributes remain optional
// so unset values are omitted from the DOM; controlSize remains optional for
// direct users that want the default sizing.
type RequiredBaseButtonProps = Required<
  Omit<
    BaseButtonProps,
    | "aria-disabled"
    | "aria-haspopup"
    | "aria-expanded"
    | "aria-controls"
    | "aria-label"
    | "controlSize"
  >
> &
  Pick<
    BaseButtonProps,
    | "aria-disabled"
    | "aria-haspopup"
    | "aria-expanded"
    | "aria-controls"
    | "aria-label"
    | "controlSize"
  >

function getSizeStyle(size: BaseButtonSize, theme: EmotionTheme): CSSObject {
  switch (size) {
    case BaseButtonSize.XSMALL:
      return {
        padding: `${theme.spacing.twoXS} ${theme.spacing.sm}`,
        fontSize: theme.fontSizes.sm,
      }
    case BaseButtonSize.SMALL:
      return {
        padding: `${theme.spacing.twoXS} ${theme.spacing.md}`,
      }
    case BaseButtonSize.LARGE:
      return {
        padding: `${theme.spacing.md} ${theme.spacing.md}`,
      }
    default:
      return {
        padding: `${theme.spacing.xs} ${theme.spacing.md}`,
      }
  }
}

/**
 * Returns overrides for the public size preset. `"large"` and `undefined` use
 * the default button styles, and button variants can override the returned
 * padding.
 *
 * Compact buttons use block-level flex because `inline-flex` participates in
 * the parent wrapper's inline formatting context. Baseline alignment can add
 * space below the button, increasing the wrapper height and misaligning
 * neighboring controls in horizontal layouts. Block-level flex would otherwise
 * stretch to the available width, so content-width buttons use `fit-content`
 * while stretched buttons retain `100%`.
 */
export function getControlSizeStyle(
  controlSize: ButtonControlSize | undefined,
  theme: EmotionTheme,
  containerWidth: boolean
): CSSObject {
  const compactStyle: CSSObject = {
    display: "flex",
    width: containerWidth ? "100%" : "fit-content",
    paddingBlock: theme.spacing.none,
    paddingInline: theme.spacing.sm,
    lineHeight: theme.lineHeights.tight,
  }
  switch (controlSize) {
    case "xsmall":
      return { ...compactStyle, minHeight: theme.sizes.buttonHeightXSmall }
    case "small":
      return { ...compactStyle, minHeight: theme.sizes.buttonHeightSmall }
    case "medium":
      return {
        minHeight: theme.sizes.buttonHeightMedium,
        paddingBlock: theme.spacing.threeXS,
        paddingInline: theme.spacing.md,
      }
    default:
      return {}
  }
}

const StyledBaseButton = styled.button<RequiredBaseButtonProps>(
  ({ containerWidth, size, controlSize, theme }) => {
    return {
      display: "inline-flex",
      alignItems: "center",
      justifyContent: "center",
      fontWeight: theme.fontWeights.normal,
      padding: `${theme.spacing.xs} ${theme.spacing.md}`,
      borderRadius: theme.radii.button,
      minHeight: theme.sizes.minElementHeight,
      margin: theme.spacing.none,
      lineHeight: theme.lineHeights.base,
      textTransform: "none",
      fontSize: "inherit",
      fontFamily: "inherit",
      color: "inherit",
      width: containerWidth ? "100%" : "auto",
      cursor: "pointer",
      userSelect: "none",
      "&:focus": {
        outline: "none",
      },
      "&:focus-visible": {
        // When focus-visible (e.g. if the button was focused via keyboard navigation)
        // we use the hover style of the respective button type (see below) and
        // additionally show a colored focus ring
        boxShadow: theme.shadows.focusRing,
      },
      ...getSizeStyle(size, theme),
      ...getControlSizeStyle(controlSize, theme, containerWidth),
    }
  }
)

export const StyledPrimaryButton = styled(
  StyledBaseButton
)<RequiredBaseButtonProps>(({ theme }) => ({
  backgroundColor: theme.colors.primary,
  color: theme.colors.white,
  border: `${theme.sizes.borderWidth} solid ${theme.colors.primary}`,
  "&:hover, &:focus-visible": {
    backgroundColor: darken(theme.colors.primary, 0.15),
    borderColor: darken(theme.colors.primary, 0.15),
  },
  // Keep the "pressed" look while the controlled overlay (popover/menu) is open.
  "&:active, &[aria-expanded='true']": {
    backgroundColor: theme.colors.primary,
    borderColor: darken(theme.colors.primary, 0.15),
  },
  "&:disabled, &:disabled:hover, &:disabled:active": {
    borderColor: theme.colors.borderColor,
    backgroundColor: theme.colors.transparent,
    color: theme.colors.fadedText40,
    cursor: "not-allowed",
  },
}))

export const StyledSecondaryButton = styled(
  StyledBaseButton
)<RequiredBaseButtonProps>(({ theme }) => ({
  backgroundColor: theme.colors.lightenedBg05,
  border: `${theme.sizes.borderWidth} solid ${theme.colors.borderColor}`,
  "&:hover, &:focus-visible": {
    backgroundColor: theme.colors.darkenedBgMix15,
  },
  "&:active, &[aria-expanded='true']": {
    backgroundColor: theme.colors.darkenedBgMix25,
  },
  "&:disabled, &:disabled:hover, &:disabled:active": {
    borderColor: theme.colors.borderColor,
    backgroundColor: theme.colors.transparent,
    color: theme.colors.fadedText40,
    cursor: "not-allowed",
  },
}))

/**
 * Text color of a pressed tertiary button, or of one whose popover or menu is
 * open. Darkens or lightens the primary color, whichever contrasts more with
 * the background, so the label stays readable.
 */
export function getTertiaryActiveColor(theme: EmotionTheme): string {
  const { primary, bgColor } = theme.colors
  const darker = darken(primary, 0.25)
  const lighter = lighten(primary, 0.15)
  return getContrast(darker, bgColor) >= getContrast(lighter, bgColor)
    ? darker
    : lighter
}

export const StyledTertiaryButton = styled(
  StyledBaseButton
)<RequiredBaseButtonProps>(({ theme }) => {
  return {
    padding: theme.spacing.none,
    backgroundColor: theme.colors.transparent,
    border: "none",
    "&:hover, &:focus-visible": {
      color: theme.colors.primary,
    },
    "&:hover:not(:disabled), &:focus-visible:not(:disabled)": {
      // Also make colored text have the primary color on hover. Since text color is
      // applied as an inline style we need to use !important to override it.
      // Note that we're not doing this when disabled. We should probably do that as
      // well but we don't do it anywhere else.
      "span.stMarkdownColoredText": {
        color: "inherit !important",
      },
    },
    "&:active, &[aria-expanded='true']": {
      color: getTertiaryActiveColor(theme),
    },
    "&:disabled, &:disabled:hover, &:disabled:active": {
      backgroundColor: theme.colors.transparent,
      color: theme.colors.fadedText40,
      cursor: "not-allowed",
    },
  }
})

export const StyledGhostButton = styled(
  StyledBaseButton
)<RequiredBaseButtonProps>(({ theme }) => ({
  backgroundColor: theme.colors.transparent,
  border: `${theme.sizes.borderWidth} solid ${theme.colors.transparent}`,
  "&:hover, &:focus-visible": {
    borderColor: theme.colors.transparent,
    color: theme.colors.primary,
  },
  "&:active": {
    color: theme.colors.primary,
    borderColor: theme.colors.transparent,
    backgroundColor: theme.colors.transparent,
  },
  "&:disabled, &:disabled:hover, &:disabled:active": {
    backgroundColor: theme.colors.gray30,
    borderColor: theme.colors.transparent,
    color: theme.colors.gray60,
  },
}))

export const StyledMinimalButton = styled(
  StyledBaseButton
)<RequiredBaseButtonProps>(({ theme }) => ({
  backgroundColor: theme.colors.transparent,
  border: "none",
  boxShadow: "none",
  padding: theme.spacing.none,
  "&:hover, &:active, &:focus-visible": {
    color: theme.colors.primary,
  },
  "&:disabled, &:disabled:hover, &:disabled:active": {
    color: theme.colors.fadedText40,
    cursor: "not-allowed",
  },
}))

export const StyledPrimaryFormSubmitButton =
  styled(StyledPrimaryButton)<RequiredBaseButtonProps>()

export const StyledSecondaryFormSubmitButton = styled(
  StyledSecondaryButton
)<RequiredBaseButtonProps>()

export const StyledTertiaryFormSubmitButton = styled(
  StyledTertiaryButton
)<RequiredBaseButtonProps>()

const StyledButtonGroupBaseButton = styled(
  StyledBaseButton
)<RequiredBaseButtonProps>(({ theme }) => {
  return {
    background: theme.colors.bgColor,
    border: `${theme.sizes.borderWidth} solid ${theme.colors.borderColor}`,
    fontSize: theme.fontSizes.sm,
    lineHeight: theme.lineHeights.base,
    fontWeight: theme.fontWeights.normal,
    height: theme.sizes.largeLogoHeight,
    minHeight: theme.sizes.largeLogoHeight,
    maxWidth: theme.sizes.contentMaxWidth,

    // show pills with long text in single line and use ellipsis for overflow
    whiteSpace: "nowrap",
    overflow: "hidden",
    textOverflow: "ellipsis",

    "&:hover, &:focus-visible": {
      backgroundColor: theme.colors.darkenedBgMix15,
    },
    "&:disabled, &:disabled:hover, &:disabled:active": {
      borderColor: theme.colors.borderColor,
      backgroundColor: theme.colors.transparent,
      color: theme.colors.fadedText40,
      cursor: "not-allowed",
    },

    "& div": {
      textOverflow: "ellipsis",
      overflow: "hidden",
    },
    "& p": {
      textOverflow: "ellipsis",
      overflow: "hidden",
    },
  }
})

export const StyledPillsButton = styled(
  StyledButtonGroupBaseButton
)<RequiredBaseButtonProps>(({ theme, containerWidth }) => {
  return {
    borderRadius: theme.radii.full,
    padding: `${theme.spacing.twoXS} ${theme.spacing.md}`,
    // When containerWidth is true, the buttons will stretch to fill the container.
    flex: containerWidth ? "1 1 fit-content" : "",
  }
})

export const StyledPillsButtonActive = styled(
  StyledPillsButton
)<RequiredBaseButtonProps>(({ theme }) => {
  return {
    backgroundColor: transparentize(theme.colors.primary, 0.9),
    borderColor: theme.colors.primary,
    color: theme.colors.primary,
    "&:hover, &:focus-visible": {
      backgroundColor: transparentize(theme.colors.primary, 0.8),
      borderColor: theme.colors.primary,
      color: theme.colors.primary,
    },
    "&:disabled, &:disabled:hover, &:disabled:active": {
      borderColor: theme.colors.borderColor,
      backgroundColor: theme.colors.fadedText05,
      color: theme.colors.fadedText40,
      cursor: "not-allowed",
    },
  }
})

// Segmented control border model:
// neighboring buttons overlap by 1 border width, so each shared edge needs a
// single "owner" to avoid double-width seams. We treat active/interactive
// (hover/focus-visible) buttons as raised and let them own shared borders.
const SEGMENTED_CONTROL_ACTIVE_ENABLED =
  "button[kind='segmented_controlActive']:not(:disabled)"
const SEGMENTED_CONTROL_INACTIVE_ENABLED =
  "button[kind='segmented_control']:not(:disabled)"
const SEGMENTED_CONTROL_INTERACTIVE_ENABLED =
  "button[kind='segmented_control']:not(:disabled):is(:hover, :focus-visible)"
const SEGMENTED_CONTROL_NEUTRAL_ENABLED =
  "button[kind='segmented_control']:not(:disabled):not(:hover):not(:focus-visible)"

export const StyledSegmentedControlButton = styled(
  StyledButtonGroupBaseButton
)<RequiredBaseButtonProps>(({ theme, containerWidth }) => {
  return {
    padding: `${theme.spacing.twoXS} ${theme.spacing.lg}`,
    borderRadius: "0",
    // When containerWidth is true, the buttons will stretch to fill the container.
    flex: containerWidth ? "1 1 fit-content" : "",
    maxWidth: "100%",
    marginRight: `-${theme.sizes.borderWidth}`, // Add negative margin to overlap borders

    "&:first-of-type": {
      borderTopLeftRadius: theme.radii.button,
      borderBottomLeftRadius: theme.radii.button,
    },
    "&:last-child": {
      borderTopRightRadius: theme.radii.button,
      borderBottomRightRadius: theme.radii.button,
      marginRight: theme.spacing.none, // Reset margin for the last child
    },
    [`&[kind='segmented_controlActive']:not(:disabled), &[kind='segmented_control']:not(:disabled):is(:hover, :focus-visible)`]:
      {
        // Raised segments should render above neutral neighbors.
        zIndex: theme.zIndices.priority,
      },
    // Active has strongest precedence: keep its border visible against both
    // neutral and interactive neighbors.
    [`&[kind='segmented_controlActive']:not(:disabled) + ${SEGMENTED_CONTROL_INACTIVE_ENABLED}`]:
      {
        borderLeftColor: theme.colors.transparent,
      },
    [`&[kind='segmented_control']:not(:disabled):has(+ ${SEGMENTED_CONTROL_ACTIVE_ENABLED})`]:
      {
        borderRightColor: theme.colors.transparent,
      },
    // Hover/focus ownership is only applied between neutral neighbors so we
    // never hide the active border in active+hover adjacency.
    [`&[kind='segmented_control']:not(:disabled):is(:hover, :focus-visible) + ${SEGMENTED_CONTROL_NEUTRAL_ENABLED}`]:
      {
        borderLeftColor: theme.colors.transparent,
      },
    [`&[kind='segmented_control']:not(:disabled):not(:hover):not(:focus-visible):has(+ ${SEGMENTED_CONTROL_INTERACTIVE_ENABLED})`]:
      {
        borderRightColor: theme.colors.transparent,
      },
    "&:focus-visible": {
      // Make sure the focus ring isn't below the previous/next button.
      zIndex: theme.zIndices.priority,
    },
  }
})

export const StyledSegmentedControlButtonActive = styled(
  StyledSegmentedControlButton
)<RequiredBaseButtonProps>(({ theme }) => {
  return {
    backgroundColor: transparentize(theme.colors.primary, 0.9),
    borderColor: theme.colors.primary,
    color: theme.colors.primary,
    zIndex: theme.zIndices.priority,
    "&:hover, &:focus-visible": {
      backgroundColor: transparentize(theme.colors.primary, 0.8),
    },
    "&:disabled, &:disabled:hover, &:disabled:active": {
      borderColor: theme.colors.borderColor,
      backgroundColor: theme.colors.fadedText05,
      color: theme.colors.fadedText40,
      cursor: "not-allowed",
    },
  }
})

export const StyledHeaderButton = styled(
  StyledBaseButton
)<RequiredBaseButtonProps>(({ theme }) => {
  return {
    backgroundColor: theme.colors.transparent,
    border: "none",
    padding: `0 ${theme.spacing.sm}`,
    fontSize: theme.fontSizes.sm,
    marginLeft: theme.spacing.threeXS,
    marginRight: theme.spacing.threeXS,

    lineHeight: theme.lineHeights.none,

    minWidth: theme.sizes.headerItemHeight,
    minHeight: theme.sizes.headerItemHeight,

    "&:focus": {
      outline: "none",
    },
    "&:focus-visible": {
      boxShadow: theme.shadows.focusRingMuted,
    },
    "&:hover": {
      backgroundColor: theme.colors.darkenedBgMix15,
    },
    "&:active": {
      backgroundColor: theme.colors.darkenedBgMix25,
    },
    "&:disabled, &:disabled:hover, &:disabled:active": {
      backgroundColor: theme.colors.gray30,
      borderColor: theme.colors.transparent,
      color: theme.colors.gray60,
    },
  }
})

// Take out padding for this specific button, so we can ensure it's 32x32px like other buttons in Community Cloud
export const StyledHeaderNoPaddingButton = styled(
  StyledHeaderButton
)<RequiredBaseButtonProps>(() => {
  return {
    padding: 0,
  }
})

export const StyledBorderlessIconButton = styled(
  StyledBaseButton
)<RequiredBaseButtonProps>(({ size, theme }) => {
  const iconPadding: Record<BaseButtonSize, string> = {
    [BaseButtonSize.XSMALL]: theme.spacing.threeXS,
    [BaseButtonSize.SMALL]: theme.spacing.twoXS,
    [BaseButtonSize.MEDIUM]: theme.spacing.md,
    [BaseButtonSize.LARGE]: theme.spacing.lg,
  }

  return {
    backgroundColor: theme.colors.transparent,
    color: theme.colors.fadedText60,
    padding: iconPadding[size],
    marginLeft: theme.spacing.none,
    marginRight: theme.spacing.none,

    // Keeps the buttons from stacking when in containerWidth mode.
    // These buttons should stay together and not stretch to fill the container.
    flex: "0 0 fit-content",

    border: "none",
    display: "flex",
    minHeight: "unset",

    "&:focus": {
      boxShadow: "none",
      outline: "none",
    },
    "&:hover": {
      color: theme.colors.bodyText,
    },
    "&:disabled, &:disabled:hover, &:disabled:active": {
      color: theme.colors.fadedText10,
      cursor: "not-allowed",

      // For image content
      img: {
        opacity: 0.4,
      },
    },
  }
})

export const StyledBorderlessIconButtonActive = styled(
  StyledBorderlessIconButton
)<RequiredBaseButtonProps>(({ theme }) => {
  return {
    color: theme.colors.bodyText,
    "&:disabled, &:disabled:hover, &:disabled:active": {
      color: theme.colors.fadedText40,
    },
  }
})

export const StyledTooltipNormal = styled.div(({ theme }) => ({
  display: "block",
  maxWidth: "100%",
  minWidth: 0,
  [`@media (max-width: ${theme.breakpoints.sm})`]: {
    display: "none",
  },
}))

export const StyledTooltipMobile = styled.div(({ theme }) => ({
  display: "none",
  maxWidth: "100%",
  minWidth: 0,
  [`@media (max-width: ${theme.breakpoints.sm})`]: {
    display: "block",
  },
}))

/**
 * Absolute CSS px floor for element-toolbar hit targets (WCAG 2.2 SC 2.5.8).
 * Overlay toolbar offsets import this so a floor change cannot drift from spacing.
 */
export const ELEMENT_TOOLBAR_BUTTON_MIN_SIZE_PX = "24px"

export const StyledElementToolbarButton = styled(
  StyledBaseButton
)<RequiredBaseButtonProps>(({ theme }) => {
  return {
    backgroundColor: theme.colors.transparent,
    border: "none",
    padding: theme.spacing.twoXS,
    fontSize: theme.fontSizes.twoSm,
    marginLeft: theme.spacing.none,
    marginRight: theme.spacing.none,
    display: "flex",
    gap: theme.spacing.xs,
    alignItems: "center",
    // WCAG 2.2 SC 2.5.8 Target Size (Minimum): ≥24×24 CSS px for every
    // supported root font size. Prefer the rem token so targets grow with
    // theme.baseFontSize; floor so a smaller root (e.g. 14) cannot shrink
    // below the criterion.
    minWidth: `max(${theme.sizes.smallElementHeight}, ${ELEMENT_TOOLBAR_BUTTON_MIN_SIZE_PX})`,
    minHeight: `max(${theme.sizes.smallElementHeight}, ${ELEMENT_TOOLBAR_BUTTON_MIN_SIZE_PX})`,
    // line height should be the same as the icon size
    lineHeight: theme.iconSizes.md,
    width: "auto",

    "&:focus": {
      outline: "none",
      border: "none",
      boxShadow: "none",
    },
    "&:focus-visible": {
      outline: "none",
      border: "none",
      boxShadow: "none",
      backgroundColor: theme.colors.darkenedBgMix25,
    },
    "&:hover": {
      backgroundColor: theme.colors.darkenedBgMix15,
    },
    "&:active": {
      backgroundColor: theme.colors.darkenedBgMix25,
    },
    "&:disabled, &:disabled:hover, &:disabled:active, &[aria-disabled='true'], &[aria-disabled='true']:hover, &[aria-disabled='true']:active":
      {
        backgroundColor: theme.colors.gray30,
        borderColor: theme.colors.transparent,
        color: theme.colors.gray60,
        cursor: "not-allowed",
      },
    "&[aria-disabled='true']:focus-visible": {
      boxShadow: theme.shadows.focusRingMuted,
    },
  }
})

export const StyledButtonGroup = styled.div<{
  containerWidth: boolean
}>(({ containerWidth }) => ({
  // Stretch fills the parent; content-width stays intrinsic. Local overflow
  // for wrap=False is handled by StyledToggleButtonGroup's maxWidth.
  width: containerWidth ? "100%" : "auto",
}))

export const StyledButtonLabel = styled.div<{ $truncate?: boolean }>(
  ({ $truncate = false }) => ({
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    width: "100%",
    // Allow the label to shrink within a flex parent (e.g. a popover/menu
    // trigger with a chevron) so its text can ellipsize instead of wrapping.
    ...($truncate && { minWidth: 0 }),
  })
)

export const StyledButtonMainLabel = styled.span<{ $truncate?: boolean }>(
  ({ theme, $truncate = false }) => ({
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
    gap: theme.spacing.sm,
    minWidth: 0,
    // Constrain the label to the button width so the text portion ellipsizes
    // while icons and shortcuts keep their intrinsic size.
    ...($truncate && { maxWidth: "100%" }),
  })
)

/** Screen-reader-only text used to name icon-only buttons. */
export const StyledVisuallyHidden = styled.span(VISUALLY_HIDDEN_STYLES)

export const StyledButtonShortcut = styled.kbd(({ theme }) => ({
  display: "inline-flex",
  alignItems: "center",
  justifyContent: "center",
  whiteSpace: "nowrap",
  fontSize: theme.fontSizes.sm,
  opacity: theme.opacities.secondary,
  fontFamily: "inherit",
  lineHeight: theme.lineHeights.tight,
  letterSpacing: "0.01em",
  // Keep the shortcut visible when wrap=false: the markdown label absorbs the
  // truncation, so the shortcut (like the icon) must not be compressed.
  flexShrink: 0,
}))

// --- React Aria ToggleButtonGroup styled components ---
// Used by ButtonGroup.tsx (st.pills and st.segmented_control).
// State is driven by React Aria data attributes ([data-selected], [data-hovered],
// [data-focus-visible], [data-disabled]) rather than swapping BaseButtonKind variants.

export const StyledToggleButtonGroup = styled(ToggleButtonGroup, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{
  $isPills: boolean
  $containerWidth: boolean
  $wrap: boolean
}>(({ theme, $isPills, $containerWidth, $wrap }) => ({
  display: "flex",
  flexWrap: $wrap ? ("wrap" as const) : ("nowrap" as const),
  // Content-width wraps with maxWidth:fit-content (prior behavior).
  // wrap=False caps at the parent so overflow scrolls locally, not on the page.
  maxWidth: $wrap ? ($containerWidth ? "100%" : "fit-content") : "100%",
  width: $containerWidth ? "100%" : "auto",
  margin: 0,
  columnGap: $isPills ? theme.spacing.twoXS : theme.spacing.none,
  rowGap: theme.spacing.twoXS,
  ...(!$wrap && {
    overflowX: "auto" as const,
    overflowY: "hidden" as const,
    // overflowY:hidden clips the 0.2rem focus ring above/below options.
    // Vertical padding makes room; negative margin keeps outer layout the same.
    paddingBlock: theme.sizes.focusRingWidth,
    marginBlock: `-${theme.sizes.focusRingWidth}`,
    ...getHorizontalOverflowFadeStyles(theme.spacing.lg),
  }),
}))

/**
 * Returns the flex sizing for a single option. While wrapping, stretch-width
 * options share the row (`1 1 fit-content`). Without wrapping they keep their
 * natural width (`min-width: fit-content` beats the base `max-width:
 * contentMaxWidth`, and `flex-shrink: 0` prevents compression) so long labels
 * stay readable and the group scrolls instead of ellipsizing.
 */
function getToggleOptionFlex(
  wrap: boolean,
  containerWidth: boolean
): CSSObject {
  if (wrap) {
    return { flex: containerWidth ? "1 1 fit-content" : undefined }
  }
  return {
    flex: containerWidth ? "1 0 fit-content" : "0 0 auto",
    minWidth: "fit-content",
  }
}

const StyledBaseToggleButton = styled(ToggleButton)(({ theme }) => ({
  display: "inline-flex",
  alignItems: "center",
  justifyContent: "center",
  fontWeight: theme.fontWeights.normal,
  border: `${theme.sizes.borderWidth} solid ${theme.colors.borderColor}`,
  background: theme.colors.bgColor,
  color: theme.colors.bodyText,
  fontSize: theme.fontSizes.sm,
  lineHeight: theme.lineHeights.base,
  maxWidth: theme.sizes.contentMaxWidth,
  cursor: "pointer",
  userSelect: "none" as const,
  whiteSpace: "nowrap" as const,
  overflow: "hidden",
  textOverflow: "ellipsis",
  "&:focus": {
    outline: "none",
  },
  "&[data-focus-visible]": {
    boxShadow: theme.shadows.focusRing,
  },
  "&:is([data-hovered],[data-focus-visible]):not([data-disabled])": {
    backgroundColor: theme.colors.darkenedBgMix15,
  },
  "&[data-disabled]": {
    borderColor: theme.colors.borderColor,
    backgroundColor: theme.colors.transparent,
    color: theme.colors.fadedText40,
    cursor: "not-allowed",
  },
  "& div": {
    textOverflow: "ellipsis",
    overflow: "hidden",
  },
  "& p": {
    textOverflow: "ellipsis",
    overflow: "hidden",
  },
}))

/**
 * Returns the fixed height of a pills or segmented control option for a
 * public size. `height` keeps a long label from growing the option (the
 * label truncates instead), and the matching `minHeight` keeps flex layouts
 * from shrinking it. `"xsmall"` and `"small"` also drop the vertical padding,
 * use `compactPaddingInline` horizontally, and tighten the line height.
 */
function getToggleSizeStyle(
  controlSize: ButtonControlSize,
  theme: EmotionTheme,
  compactPaddingInline: string
): CSSObject {
  const heights: Record<ButtonControlSize, string> = {
    xsmall: theme.sizes.buttonHeightXSmall,
    small: theme.sizes.buttonHeightSmall,
    medium: theme.sizes.buttonHeightMedium,
    large: theme.sizes.minElementHeight,
  }
  const sizeStyle: CSSObject = {
    height: heights[controlSize],
    minHeight: heights[controlSize],
  }
  if (controlSize === "xsmall" || controlSize === "small") {
    return {
      ...sizeStyle,
      paddingBlock: theme.spacing.none,
      paddingInline: compactPaddingInline,
      lineHeight: theme.lineHeights.tight,
    }
  }
  return sizeStyle
}

export const StyledPillsToggleButton = styled(StyledBaseToggleButton)<{
  $containerWidth: boolean
  $wrap: boolean
  $controlSize: ButtonControlSize
}>(({ theme, $containerWidth, $wrap, $controlSize }) => ({
  borderRadius: theme.radii.full,
  padding: `${theme.spacing.twoXS} ${theme.spacing.md}`,
  ...getToggleSizeStyle($controlSize, theme, theme.spacing.sm),
  ...getToggleOptionFlex($wrap, $containerWidth),
  "&[data-selected]:not([data-disabled])": {
    backgroundColor: transparentize(theme.colors.primary, 0.9),
    borderColor: theme.colors.primary,
    color: theme.colors.primary,
  },
  "&[data-selected]:is([data-hovered],[data-focus-visible]):not([data-disabled])":
    {
      backgroundColor: transparentize(theme.colors.primary, 0.8),
      borderColor: theme.colors.primary,
      color: theme.colors.primary,
    },
  "&[data-selected][data-disabled]": {
    borderColor: theme.colors.borderColor,
    backgroundColor: theme.colors.fadedText05,
    color: theme.colors.fadedText40,
  },
}))

// Segmented control border model: neighboring buttons overlap by 1 border width.
// Active/interactive buttons are "raised" and own shared borders to avoid double seams.
//
// Two sets of selectors are defined:
//   SC_SIBLING_*  — used on the sibling (right) side of `+` and `:has()` rules, where
//                   the full `button[data-variant='segmented_control']` type prefix is
//                   required to scope the rule to segmented-control buttons.
//   SC_SELF_*     — used on the current-element (&) side of rules. Emotion replaces `&`
//                   with the generated class, so `&button[...]` would produce an invalid
//                   compound selector like `.css-abcbutton[...]`. Omit the button-type
//                   prefix here; the data-variant attribute is on the element itself.
const SC_SIBLING_BTN = "button[data-variant='segmented_control']"
const SC_SIBLING_ACTIVE = `${SC_SIBLING_BTN}[data-selected]:not([data-disabled])`
const SC_SIBLING_INACTIVE = `${SC_SIBLING_BTN}:not([data-disabled])`
const SC_SIBLING_INTERACTIVE = `${SC_SIBLING_BTN}:not([data-disabled]):is([data-hovered],[data-focus-visible])`
// SC_SIBLING_NEUTRAL excludes selected buttons so the hover rule never
// hides the primary border of a selected neighbor (active+hover adjacency).
const SC_SIBLING_NEUTRAL = `${SC_SIBLING_BTN}:not([data-selected]):not([data-disabled]):not([data-hovered]):not([data-focus-visible])`

const SC_SELF_ACTIVE = "[data-selected]:not([data-disabled])"
// SC_SELF_INACTIVE and SC_SELF_NEUTRAL are used on the self (&) side of :has()
// rules, which determine when a button should *defer* its border to an
// adjacent neighbor. Active/selected buttons own all their own borders, so
// they must be excluded — otherwise the :has() rule would make a selected
// button hide its right border when its right neighbor is also selected,
// causing the inner border between two adjacent selected segments to vanish.
const SC_SELF_INACTIVE = ":not([data-selected]):not([data-disabled])"
const SC_SELF_INTERACTIVE =
  ":not([data-disabled]):is([data-hovered],[data-focus-visible])"
const SC_SELF_NEUTRAL =
  ":not([data-selected]):not([data-disabled]):not([data-hovered]):not([data-focus-visible])"

export const StyledSegmentedControlToggleButton = styled(
  StyledBaseToggleButton
)<{
  $containerWidth: boolean
  $wrap: boolean
  $controlSize: ButtonControlSize
}>(({ theme, $containerWidth, $wrap, $controlSize }) => ({
  padding: `${theme.spacing.twoXS} ${theme.spacing.lg}`,
  borderRadius: "0",
  ...getToggleSizeStyle($controlSize, theme, theme.spacing.md),
  ...getToggleOptionFlex($wrap, $containerWidth),
  // Cap segment width only when wrapping; scroll mode keeps natural widths.
  maxWidth: $wrap ? "100%" : undefined,
  marginRight: `-${theme.sizes.borderWidth}`,

  "&:first-of-type": {
    borderTopLeftRadius: theme.radii.button,
    borderBottomLeftRadius: theme.radii.button,
  },
  "&:last-child": {
    borderTopRightRadius: theme.radii.button,
    borderBottomRightRadius: theme.radii.button,
    marginRight: theme.spacing.none,
  },

  // Raised segments render above neutral neighbors.
  [`&[data-selected]:not([data-disabled]), &:not([data-disabled]):is([data-hovered],[data-focus-visible])`]:
    {
      zIndex: theme.zIndices.priority,
    },

  // Active has strongest precedence: keep its border visible against both neutral and interactive neighbors.
  [`&${SC_SELF_ACTIVE} + ${SC_SIBLING_INACTIVE}`]: {
    borderLeftColor: theme.colors.transparent,
  },
  [`&${SC_SELF_INACTIVE}:has(+ ${SC_SIBLING_ACTIVE})`]: {
    borderRightColor: theme.colors.transparent,
  },

  // Hover/focus ownership is only applied between neutral neighbors so we
  // never hide the active border in active+hover adjacency.
  [`&${SC_SELF_INTERACTIVE} + ${SC_SIBLING_NEUTRAL}`]: {
    borderLeftColor: theme.colors.transparent,
  },
  [`&${SC_SELF_NEUTRAL}:has(+ ${SC_SIBLING_INTERACTIVE})`]: {
    borderRightColor: theme.colors.transparent,
  },

  "&[data-focus-visible]": {
    zIndex: theme.zIndices.priority,
  },

  "&[data-selected]:not([data-disabled])": {
    backgroundColor: transparentize(theme.colors.primary, 0.9),
    borderColor: theme.colors.primary,
    color: theme.colors.primary,
    zIndex: theme.zIndices.priority,
  },
  "&[data-selected]:is([data-hovered],[data-focus-visible]):not([data-disabled])":
    {
      backgroundColor: transparentize(theme.colors.primary, 0.8),
      borderColor: theme.colors.primary,
      color: theme.colors.primary,
    },
  "&[data-selected][data-disabled]": {
    borderColor: theme.colors.borderColor,
    backgroundColor: theme.colors.fadedText05,
    color: theme.colors.fadedText40,
  },
}))
