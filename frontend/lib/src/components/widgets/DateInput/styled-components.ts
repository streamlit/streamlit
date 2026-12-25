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

import type { ComponentType } from "react"

import styled from "@emotion/styled"
import type { CalendarDate } from "@internationalized/date"
import { getLuminance, transparentize } from "color2k"
import {
  Button,
  Calendar,
  CalendarCell,
  CalendarGrid,
  CalendarHeaderCell,
  type CalendarProps,
  DateSegment,
  Group,
  ListBox,
  ListBoxItem,
  Popover,
  RangeCalendar,
  type RangeCalendarProps,
  Select,
} from "react-aria-components"

import {
  getBorderColor,
  getOverlayZIndex,
  getPopoverContainerStyle,
  getSecondaryIconButtonColorStyles,
} from "~lib/components/shared/Base/styled-components"
import {
  getInputSizeTokens,
  getMinHitAreaStyles,
  type InputSizeTokens,
} from "~lib/components/shared/InputSize/inputSize"
import { hasLightBackgroundColor } from "~lib/theme/getColors"
import type { EmotionTheme } from "~lib/theme/types"

/** The size tokens to use, defaulting to `"large"` when none are passed. */
function resolveSize(
  theme: EmotionTheme,
  size: InputSizeTokens | undefined
): InputSizeTokens {
  return size ?? getInputSizeTokens("large", theme)
}

export const StyledDateFieldContainer = styled.div({
  width: "100%",
})

export const StyledDateField = styled("div", {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $isRange?: boolean; $size?: InputSizeTokens }>(({
  theme,
  $isRange = false,
  $size,
}) => {
  const size = $size ?? getInputSizeTokens("large", theme)
  return {
    flex: $isRange ? "0 0 auto" : "1 0 auto",
    minWidth: 0,
    ...($isRange && {
      "&:first-of-type": {
        paddingLeft: size.segmentInset,
      },
      "&[data-range-field='end']": {
        paddingRight: size.segmentInset,
      },
    }),
  }
})

/**
 * Outer border wrapper for date and datetime fields. Clips overflow so the
 * inner scroller, not this border, scrolls horizontally.
 */
export const StyledDateInputWrapper = styled.div<{ $size?: InputSizeTokens }>(
  ({ theme, $size }) => ({
    display: "flex",
    alignItems: "center",
    width: "100%",
    height: ($size ?? getInputSizeTokens("large", theme)).height,
    borderRadius: theme.radii.default,
    borderWidth: theme.sizes.borderWidth,
    borderStyle: "solid",
    borderColor: getBorderColor(theme.colors, false),
    backgroundColor: theme.colors.secondaryBg,
    overflow: "hidden",
    cursor: "text",
    fontSize: theme.fontSizes.sm,
    lineHeight: ($size ?? getInputSizeTokens("large", theme)).lineHeight,
    // React Aria's `HiddenDateInput` is visually hidden, but Chromium and Firefox
    // can still paint `::-webkit-calendar-picker-indicator` inside the field.
    "& input[type='date'], & input[type='datetime-local']": {
      appearance: "none",
      "&::-webkit-calendar-picker-indicator": {
        display: "none",
      },
    },
    "&:focus-within": {
      borderColor: getBorderColor(theme.colors, true),
      outline: "none",
    },
    "&[data-has-error]": {
      borderColor: theme.colors.redTextColor,
      backgroundColor: theme.colors.redBackgroundColor,
      color: theme.colors.redTextColor,
    },
    "&[data-disabled]": {
      color: theme.colors.fadedText40,
      cursor: "not-allowed",
    },
  })
)

/**
 * Scrolls date and time segments so trailing error and clear controls stay
 * pinned. Hiding the native scrollbar keeps it from adding height to the field.
 * The shared overflow fade is omitted because it requires runtime scroll state.
 */
export const StyledDateFieldsScroller = styled.div({
  display: "flex",
  alignItems: "center",
  flex: 1,
  minWidth: 0,
  overflowX: "auto",
  overflowY: "hidden",
  // Prevent a swipe at the row boundary from triggering browser back/forward.
  overscrollBehaviorX: "contain",
  scrollbarWidth: "none",
  "&::-webkit-scrollbar": { display: "none" },
})

/** Uses RAC `Group` instead of `DateInput` to allow custom segment ordering. */
export const StyledDateFieldInput = styled(Group, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $isRange?: boolean; $size?: InputSizeTokens }>(({
  theme,
  $isRange = false,
  $size,
}) => {
  const size = $size ?? getInputSizeTokens("large", theme)
  return {
    display: "flex",
    alignItems: "center",
    flex: "1 0 auto",
    minWidth: 0,
    paddingTop: size.paddingBlock,
    paddingBottom: size.paddingBlock,
    paddingLeft: $isRange ? theme.spacing.none : size.segmentInset,
    paddingRight: $isRange ? theme.spacing.none : size.segmentInset,
    outline: "none",
  }
})

export const StyledDateSegment = styled(DateSegment)(({ theme }) => {
  const isLightPrimary = getLuminance(theme.colors.primary) > 0.5

  return {
    paddingLeft: theme.spacing.threeXS,
    paddingRight: theme.spacing.threeXS,
    borderRadius: theme.radii.sm,
    color: theme.colors.bodyText,
    caretColor: "transparent",
    outline: "none",
    fontWeight: theme.fontWeights.normal,
    whiteSpace: "pre",
    "&[data-type=literal]": {
      color: theme.colors.fadedText70,
      padding: 0,
    },
    "&[data-placeholder]": {
      color: theme.colors.fadedText70,
    },
    // Must come after placeholder so focused contrast always wins.
    "&[data-focused]": {
      backgroundColor: theme.colors.primary,
      color: isLightPrimary ? theme.colors.black : theme.colors.white,
    },
    // Inherit wrapper's color (fadedText40 / redTextColor) instead of bodyText.
    "&[data-disabled]": {
      color: "inherit",
    },
    "[data-has-error] &:not([data-focused])": {
      color: "inherit",
    },
  }
})

export const StyledRangeSeparator = styled.span(({ theme }) => ({
  color: theme.colors.fadedText70,
  paddingLeft: theme.spacing.twoXS,
  paddingRight: theme.spacing.twoXS,
  flexShrink: 0,
  userSelect: "none",
}))

export const StyledErrorIconContainer = styled.div<{
  $size?: InputSizeTokens
}>(({ theme, $size }) => ({
  display: "flex",
  alignItems: "center",
  color: theme.colors.redTextColor,
  paddingLeft: theme.spacing.twoXS,
  paddingRight: ($size ?? getInputSizeTokens("large", theme)).segmentInset,
  flexShrink: 0,
}))

export const StyledTrailingIcons = styled.div({
  display: "flex",
  alignItems: "center",
  flexShrink: 0,
})

export const StyledClearButton = styled.button<{ $size?: InputSizeTokens }>(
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
    marginRight: ($size ?? getInputSizeTokens("large", theme))
      .trailingPaddingInline,
    flexShrink: 0,
    ...getSecondaryIconButtonColorStyles(theme),
    ...getMinHitAreaStyles(theme, $size),
    "&:focus": {
      outline: "none",
    },
    "&:focus-visible": {
      boxShadow: theme.shadows.focusRing,
    },
  })
)

/**
 * Calendar toggle button. Same icon-button styles as the clear control
 * (including disabled); kept as a separate export so calendar and clear stay
 * distinct components.
 */
export const StyledCalendarButton = styled(StyledClearButton)({})

/* eslint-disable streamlit-custom/no-hardcoded-theme-values */
const visuallyHiddenStyle = {
  position: "absolute" as const,
  width: "1px",
  height: "1px",
  padding: 0,
  margin: "-1px",
  overflow: "hidden",
  clip: "rect(0, 0, 0, 0)",
  whiteSpace: "nowrap" as const,
  border: 0,
}

export const StyledVisuallyHidden = styled.span(visuallyHiddenStyle)
/* eslint-enable streamlit-custom/no-hardcoded-theme-values */

// ---------------------------------------------------------------------------
// Calendar popover
// ---------------------------------------------------------------------------

export const StyledCalendarPopover = styled.div<{ $size?: InputSizeTokens }>(
  ({ theme, $size }) => {
    // In the sidebar, secondaryBg is the widget/surface color. Overlays opened
    // from the sidebar should use that surface rather than the sidebar page bg.
    const overlayBg = theme.inSidebar
      ? theme.colors.secondaryBg
      : theme.colors.bgColor

    return {
      ...getPopoverContainerStyle(theme),
      backgroundColor: overlayBg,
      zIndex: getOverlayZIndex(theme),
      padding: resolveSize(theme, $size).calendar.popoverPadding,
      ...(hasLightBackgroundColor(theme) && {
        borderWidth: theme.spacing.none,
      }),
    }
  }
)

// Pin generic to single-date mode so styled() doesn't widen onChange to accept arrays.
const TypedCalendar = Calendar as ComponentType<
  CalendarProps<CalendarDate, "single">
>

export const StyledCalendarRoot = styled(TypedCalendar, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size?: InputSizeTokens }>(({ theme, $size }) => ({
  fontSize: theme.fontSizes.sm,
  minWidth: resolveSize(theme, $size).calendar.minWidth,
}))

const TypedRangeCalendar = RangeCalendar as ComponentType<
  RangeCalendarProps<CalendarDate>
>

export const StyledRangeCalendarRoot = styled(TypedRangeCalendar, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size?: InputSizeTokens }>(({ theme, $size }) => ({
  fontSize: theme.fontSizes.sm,
  minWidth: resolveSize(theme, $size).calendar.minWidth,
}))

export const StyledCalendarHeader = styled.header(({ theme }) => ({
  display: "flex",
  alignItems: "center",
  justifyContent: "space-between",
  gap: theme.spacing.sm,
}))

export const StyledCalendarHeaderPickerGroup = styled.div(({ theme }) => ({
  display: "flex",
  alignItems: "center",
  gap: theme.spacing.threeXS,
}))

export const StyledCalendarHeaderButton = styled(Button, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size?: InputSizeTokens }>(({ theme, $size }) => ({
  appearance: "none",
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  width: resolveSize(theme, $size).calendar.cellSize,
  height: resolveSize(theme, $size).calendar.cellSize,
  flexShrink: 0,
  border: "none",
  borderRadius: theme.radii.default,
  backgroundColor: "transparent",
  color: theme.colors.bodyText,
  cursor: "pointer",
  outline: "none", // themed ring via :focus-visible below
  "&[data-hovered]": {
    backgroundColor: theme.colors.darkenedBgMix15,
  },
  "&[data-pressed]": {
    backgroundColor: theme.colors.darkenedBgMix25,
  },
  "&[data-focus-visible], &:focus-visible": {
    outline: `${theme.sizes.borderWidth} solid ${theme.colors.primary}`,
    outlineOffset: theme.spacing.threeXS,
  },
  "&[data-disabled]": {
    color: theme.colors.fadedText40,
    cursor: "not-allowed",
    backgroundColor: "transparent",
  },
}))

export const StyledCalendarHeaderSelect = styled(Select)({
  position: "relative",
  display: "inline-flex",
  minWidth: 0,
})

export const StyledQuickSelectRow = styled.div<{ $size?: InputSizeTokens }>(
  ({ theme, $size }) => ({
    position: "relative",
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    gap: theme.spacing.md,
    // Zero intrinsic width so a long preset label can't widen the calendar; the
    // row stretches to the calendar's width instead.
    width: 0,
    minWidth: "100%",
    // Fixed at every size so the content keeps room below the divider even
    // when the item padding shrinks to zero.
    paddingTop: theme.spacing.twoXS,
    marginTop: resolveSize(theme, $size).calendar.sectionGap,
    borderTop: `${theme.sizes.borderWidth} solid ${theme.colors.borderColor}`,
  })
)

export const StyledQuickSelectLabel = styled.div(({ theme }) => ({
  fontSize: theme.fontSizes.sm,
  color: theme.colors.bodyText,
  flexShrink: 0,
  whiteSpace: "nowrap",
}))

/** Selected preset label inside the trigger; truncated when it doesn't fit. */
export const StyledQuickSelectTriggerText = styled.span({
  minWidth: 0,
  overflow: "hidden",
  textOverflow: "ellipsis",
  whiteSpace: "nowrap",
})

export const StyledQuickSelectTrigger = styled(Button, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $isPlaceholder?: boolean; $size?: InputSizeTokens }>(
  ({ theme, $isPlaceholder = false, $size }) => ({
    appearance: "none",
    minWidth: 0,
    display: "flex",
    alignItems: "center",
    gap: theme.spacing.threeXS,
    border: "none",
    borderRadius: theme.radii.sm,
    backgroundColor: "transparent",
    color: $isPlaceholder ? theme.colors.fadedText70 : theme.colors.bodyText,
    fontSize: theme.fontSizes.sm,
    fontWeight: theme.fontWeights.normal,
    cursor: "pointer",
    outline: "none",
    padding: `${resolveSize(theme, $size).calendar.itemPaddingBlock} ${theme.spacing.twoXS}`,
    "&[data-hovered]": {
      backgroundColor: theme.colors.darkenedBgMix15,
    },
    "&[data-pressed]": {
      backgroundColor: theme.colors.darkenedBgMix25,
    },
    "&[data-focus-visible], &:focus-visible": {
      boxShadow: `inset 0 0 0 ${theme.sizes.borderWidth} ${theme.colors.primary}`,
    },
  })
)

// ---------------------------------------------------------------------------
// Shared dropdown components (used by both quick-select and header pickers)
// ---------------------------------------------------------------------------

/** Popover shell shared by quick-select and calendar header pickers. */
export const StyledDropdownPopover = styled(Popover)(({ theme }) => ({
  ...getPopoverContainerStyle(theme),
  // Never wider than the viewport minus React Aria's 12px container padding,
  // so a long quick-select label can't overflow the page.
  maxWidth: `calc(100vw - 2 * ${theme.spacing.md})`,
  // Same as StyledCalendarPopover: sidebar overlays use the widget surface.
  backgroundColor: theme.inSidebar
    ? theme.colors.secondaryBg
    : theme.colors.bgColor,
  zIndex: getOverlayZIndex(theme),
}))

/** ListBox shared by quick-select and calendar header pickers. */
export const StyledDropdownListBox = styled(ListBox)(({ theme }) => ({
  outline: "none",
  maxHeight: `min(${theme.sizes.maxDropdownHeight}, 70vh)`,
  overflowY: "auto",
  overflowX: "hidden",
  padding: theme.spacing.threeXS,
  listStyle: "none",
  margin: theme.spacing.none,
}))

/** ListBoxItem shared by quick-select and calendar header pickers. */
export const StyledDropdownListBoxItem = styled(ListBoxItem, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size?: InputSizeTokens }>(({ theme, $size }) => ({
  display: "flex",
  alignItems: "center",
  borderRadius: theme.radii.sm,
  padding: `${resolveSize(theme, $size).calendar.itemPaddingBlock} ${theme.spacing.sm}`,
  cursor: "pointer",
  fontSize: theme.fontSizes.sm,
  color: theme.colors.bodyText,
  overflowWrap: "anywhere",
  outline: "none",
  // Interactive fills exclude disabled items rather than relying on the rule
  // below coming last, matching how BaseButton gates its own states.
  "&:is([data-hovered],[data-focused]):not([data-disabled])": {
    backgroundColor: theme.colors.darkenedBgMix15,
  },
  "&[data-selected]:not([data-disabled])": {
    backgroundColor: theme.colors.darkenedBgMix25,
  },
  // Mirrors StyledCalendarCell's [data-disabled] rule, so an unselectable month
  // reads the same in the dropdown as it does in the calendar below. Fading is
  // allowed here because these options are genuinely inactive — WCAG exempts
  // inactive controls from the contrast requirement.
  "&[data-disabled]": {
    color: theme.colors.fadedText40,
    cursor: "not-allowed",
  },
}))

export const StyledCalendarHeaderSelectTrigger = styled(Button, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size?: InputSizeTokens }>(({ theme, $size }) => ({
  appearance: "none",
  display: "flex",
  alignItems: "center",
  gap: theme.spacing.threeXS,
  border: "none",
  borderRadius: theme.radii.sm,
  backgroundColor: "transparent",
  color: theme.colors.bodyText,
  fontSize: theme.fontSizes.sm,
  fontWeight: theme.fontWeights.semiBold,
  cursor: "pointer",
  padding: `${resolveSize(theme, $size).calendar.itemPaddingBlock} ${theme.spacing.twoXS}`,
  maxWidth: "100%",
  outline: "none", // themed ring via :focus-visible below
  "&[data-hovered]": {
    backgroundColor: theme.colors.darkenedBgMix15,
  },
  "&[data-pressed]": {
    backgroundColor: theme.colors.darkenedBgMix25,
  },
  "&[data-focus-visible], &:focus-visible": {
    boxShadow: `inset 0 0 0 ${theme.sizes.borderWidth} ${theme.colors.primary}`,
  },
}))

export const StyledCalendarHeaderSelectChevron = styled.div(({ theme }) => ({
  display: "flex",
  flexShrink: 0,
  color: theme.colors.fadedText60,
}))

/**
 * Plain month or year text when min/max leave at most one choice.
 * Uses the select trigger's type size, weight, and padding so the text
 * lines up with a neighboring dropdown.
 */
export const StyledCalendarHeaderStaticLabel = styled.span<{
  $size?: InputSizeTokens
}>(({ theme, $size }) => ({
  display: "inline-flex",
  alignItems: "center",
  padding: `${resolveSize(theme, $size).calendar.itemPaddingBlock} ${theme.spacing.twoXS}`,
  color: theme.colors.bodyText,
  fontSize: theme.fontSizes.sm,
  fontWeight: theme.fontWeights.semiBold,
  maxWidth: "100%",
}))

export const StyledCalendarHeadingFallback = styled.div(visuallyHiddenStyle)

export const StyledCalendarGrid = styled(CalendarGrid)(({ theme }) => ({
  width: "100%",
  borderCollapse: "collapse",
  fontSize: theme.fontSizes.sm,
}))

export const StyledCalendarHeaderCell = styled(CalendarHeaderCell, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $size?: InputSizeTokens }>(({ theme, $size }) => ({
  fontSize: theme.fontSizes.sm,
  fontWeight: theme.fontWeights.semiBold,
  color: theme.colors.bodyText,
  paddingTop: resolveSize(theme, $size).calendar.weekdayPaddingTop,
  paddingBottom: resolveSize(theme, $size).calendar.weekdayPaddingBottom,
}))

/**
 * In single mode, `data-selected` draws the solid primary rounded rect.
 * In range mode, `data-selection-start`/`data-selection-end` get the same
 * rounded-rect highlight (via `::after` pseudo) with a tint band extending
 * toward the range interior (via `::before` pseudo). Days between them get
 * a seamless tint band via `data-selected` alone.
 */
export const StyledCalendarCell = styled(CalendarCell, {
  shouldForwardProp: (prop: string) => !prop.startsWith("$"),
})<{ $isRangeMode: boolean; $size?: InputSizeTokens }>(({
  theme,
  $isRangeMode,
  $size,
}) => {
  const isLightPrimary = getLuminance(theme.colors.primary) > 0.5
  const selectedTextColor = isLightPrimary
    ? theme.colors.black
    : theme.colors.white

  const { cellSize, cellMarginBlock } = resolveSize(theme, $size).calendar
  const primary = theme.colors.primary
  const rangeTint = transparentize(primary, 0.85)
  const radius = theme.radii.default

  const borderWidth = theme.sizes.borderWidth

  // Centered, rounded focus/hover ring drawn via ::after for range cells
  // whose own dimensions (width: auto, borderRadius: 0) differ from the
  // visual cellSize rounded-rect shape. Matches unselected cells' native
  // boxShadow appearance exactly.
  const rangeFocusRing = {
    content: '""',
    position: "absolute" as const,
    top: 0,
    bottom: 0,
    left: "50%",
    transform: "translateX(-50%)",
    width: cellSize,
    borderRadius: radius,
    boxShadow: `inset 0 0 0 ${borderWidth} ${primary}`,
    pointerEvents: "none" as const,
  }

  const rangeEndpointBase = {
    width: "auto",
    minWidth: cellSize,
    marginLeft: 0,
    marginRight: 0,
    borderRadius: 0,
    backgroundColor: "transparent",
    color: selectedTextColor,
    position: "relative" as const,
    isolation: "isolate" as const,
    "&::after": {
      content: '""',
      position: "absolute" as const,
      top: 0,
      bottom: 0,
      left: "50%",
      transform: "translateX(-50%)",
      width: cellSize,
      borderRadius: radius,
      backgroundColor: primary,
      zIndex: -1,
    },
  }

  return {
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    boxSizing: "border-box" as const,
    width: cellSize,
    height: cellSize,
    marginTop: cellMarginBlock,
    marginBottom: cellMarginBlock,
    marginLeft: "auto",
    marginRight: "auto",
    textAlign: "center" as const,
    cursor: "pointer",
    fontSize: theme.fontSizes.sm,
    lineHeight: theme.lineHeights.base,
    borderRadius: radius,
    outline: "none",

    ...($isRangeMode && {
      // In-range days: stretch to fill td for seamless band
      "&[data-selected]:not([data-selection-start]):not([data-selection-end])":
        {
          width: "auto",
          minWidth: cellSize,
          marginLeft: 0,
          marginRight: 0,
          borderRadius: 0,
          backgroundColor: rangeTint,
          position: "relative" as const,
          // Hover/focus: centered rounded ring via ::after
          "&[data-hovered]::after, &[data-focus-visible]::after":
            rangeFocusRing,
          // Outside-month in-range: no tint
          "&[data-outside-month]": {
            backgroundColor: "transparent",
            color: theme.colors.fadedText40,
          },
        },
      "&[data-selection-start]:not([data-selection-end])": {
        ...rangeEndpointBase,
        backgroundImage: `linear-gradient(to right, transparent 50%, ${rangeTint} 50%)`,
        "&[data-hovered]::after, &[data-focus-visible]::after": {
          outline: `${theme.sizes.focusOutlineWidth} solid ${primary}`,
          outlineOffset: theme.spacing.threeXS,
        },
        // Outside-month start: no indicator, no tint — just grey text
        "&[data-outside-month]": {
          backgroundColor: "transparent",
          backgroundImage: "none",
          color: theme.colors.fadedText40,
          "&::after": { display: "none" },
        },
      },
      "&[data-selection-end]:not([data-selection-start])": {
        ...rangeEndpointBase,
        backgroundImage: `linear-gradient(to left, transparent 50%, ${rangeTint} 50%)`,
        "&[data-hovered]::after, &[data-focus-visible]::after": {
          outline: `${theme.sizes.focusOutlineWidth} solid ${primary}`,
          outlineOffset: theme.spacing.threeXS,
        },
        // Outside-month end: no indicator, no tint — just grey text
        "&[data-outside-month]": {
          backgroundColor: "transparent",
          backgroundImage: "none",
          color: theme.colors.fadedText40,
          "&::after": { display: "none" },
        },
      },
      "&[data-selection-start][data-selection-end]": {
        backgroundColor: primary,
        color: selectedTextColor,
        "&[data-focus-visible]": {
          outline: `${theme.sizes.focusOutlineWidth} solid ${primary}`,
          outlineOffset: theme.spacing.threeXS,
        },
      },
      // Suppress cell-level indicators on all selected range cells —
      // they'd render at td-width with borderRadius:0 (square).
      // The pseudo-element focus rings above handle it correctly.
      "&[data-selected][data-hovered], &[data-selected][data-focus-visible]": {
        boxShadow: "none",
        outline: "none",
      },
    }),

    ...(!$isRangeMode && {
      "&[data-selected]": {
        backgroundColor: primary,
        color: selectedTextColor,
      },
      "&[data-selected][data-focus-visible]": {
        outline: `${theme.sizes.focusOutlineWidth} solid ${primary}`,
        outlineOffset: theme.spacing.threeXS,
      },
    }),

    "&[data-hovered]": {
      boxShadow: `inset 0 0 0 ${borderWidth} ${primary}`,
    },

    "&[data-focus-visible]": {
      boxShadow: `inset 0 0 0 ${borderWidth} ${primary}`,
    },

    "&[data-disabled]": {
      color: theme.colors.fadedText40,
      cursor: "not-allowed",
      boxShadow: "none",
    },

    // Availability-blocked cells: strike-through at full contrast, still
    // focusable (keep the focus ring). Out-of-range cells can also carry
    // data-unavailable; :not([data-disabled]) leaves them to the style above.
    "&[data-unavailable]:not([data-disabled])": {
      color: theme.colors.bodyText,
      textDecoration: "line-through",
      textDecorationThickness: "1px",
      cursor: "not-allowed",
    },

    "&[data-outside-month]": {
      color: theme.colors.fadedText40,
    },

    // React Aria sets data-today; :not([data-outside-month]) keeps the
    // mark on the visible month only. Underline intentionally blends with
    // the primary fill when today is also selected. Hardcoded px because
    // text-decoration has no related theme token. Keep line-through when
    // today itself is unavailable.
    "&[data-today]:not([data-outside-month]):not([data-unavailable])": {
      textDecorationLine: "underline",
      textDecorationColor: primary,
      textDecorationThickness: "2px",
      textUnderlineOffset: "3px",
    },
  }
})
