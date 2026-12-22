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

import { createContext, useContext, useMemo } from "react"

import type { streamlit } from "@streamlit/protobuf"

import {
  type ButtonControlSize,
  mapProtoButtonSize,
} from "~lib/components/shared/BaseButton/buttonSize"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import type { EmotionTheme, IconSize } from "~lib/theme/types"
import { convertRemToPx } from "~lib/theme/utils"

export type InputControlSize = ButtonControlSize

/**
 * Dimensions of the calendar popover that date and datetime inputs open, so
 * the popover scales with the control that opened it.
 */
export interface CalendarSizeTokens {
  /** Width and height of a day cell and of the previous and next buttons. */
  cellSize: string
  /** Vertical margin above and below each day cell. */
  cellMarginBlock: string
  /** Narrowest the calendar grid gets, seven columns wide. */
  minWidth: string
  /** Padding between the popover border and its content. */
  popoverPadding: string
  /** Space above the quick-select and time rows. */
  sectionGap: string
  /** Padding above the weekday names. */
  weekdayPaddingTop: string
  /** Padding below the weekday names. */
  weekdayPaddingBottom: string
  /** Vertical padding of month and year pickers, dropdown items, and rows. */
  itemPaddingBlock: string
}

/**
 * Dimensions of the uploaded-file chips in the file uploader and chat input.
 * Chip heights follow the button scale: 24px, 32px, and 40px.
 */
export interface FileChipSizeTokens {
  /** Padding around the chip contents. */
  padding: string
  /** Width and height of the file-type icon or image preview. */
  iconBoxSize: string
  /** File-type, spinner, and error icons inside the icon box. */
  iconSize: IconSize
  /** Shows the file size next to the name instead of below it. */
  inline: boolean
}

/**
 * Dimensions of the larger widgets: chat input, file uploader, and audio
 * input. `"large"` reproduces the default rendering and `"small"` matches the
 * default height of a single-line input.
 */
export interface BulkySizeTokens {
  /** Minimum outer height of the file uploader drop zone and of the audio
   * input bar. */
  minHeight: string
  /** `minHeight` in pixels, for APIs that need a number. */
  minHeightPx: number
  /** Vertical padding inside the chat input. */
  paddingBlock: string
  /** `paddingBlock` in pixels, for APIs that need a number. */
  paddingBlockPx: number
  /** Vertical padding inside the file uploader drop zone. */
  dropzonePaddingBlock: string
  /** Horizontal padding inside the chat input. */
  paddingInline: string
  /** Chat input send, attach, and mic buttons, and the recording waveform. */
  chatButtonSize: string
  /** Icons inside the chat input buttons. */
  chatIconSize: IconSize
  /** Vertical padding of the chat input text area. */
  textareaPaddingBlock: string
  /** Vertical padding of `st.text_area`. */
  textAreaPaddingBlock: string
  /** Horizontal padding of `st.text_area`. */
  textAreaPaddingInline: string
}

/**
 * Size-dependent dimensions shared by the single-line input widgets
 * (text input, number input, selectbox, multiselect, and the date and time
 * inputs).
 * `"large"` reproduces the default rendering, and each height matches the
 * button with the same public `size`, so mixed rows line up.
 */
export interface InputSizeTokens {
  /** The public size preset these tokens were resolved from. */
  controlSize: InputControlSize
  /** Outer height of the bordered control, including its border. */
  height: string
  /** Vertical padding of the text field inside the control. */
  paddingBlock: string
  /** Padding before the text when there is no start icon. */
  paddingInlineStart: string
  /** Padding before the first date or time segment. */
  segmentInset: string
  /** Distance from the control's left border to a start icon. */
  iconInset: string
  /** Horizontal padding around trailing icon buttons (clear, toggle, open). */
  trailingPaddingInline: string
  lineHeight: number
  /** Icons inside the control: start, error, clear, password, calendar. */
  iconSize: IconSize
  /** The selectbox open chevron, one step larger than `iconSize`. */
  chevronSize: IconSize
  /** Width of the selectbox clear button, which wraps an `iconSize` icon. */
  clearButtonWidth: string
  /** Width of each number input stepper button. */
  stepperWidth: string
  /** Height of one row in the dropdown menu. */
  dropdownItemHeight: string
  /** `dropdownItemHeight` in pixels, for list virtualization. */
  dropdownItemHeightPx: number
  /** Height of the hover and focus highlight inside a dropdown row. */
  dropdownHighlightHeight: string
  /** Height of a multiselect chip. */
  tagHeight: string
  /** Offset of a slider's value label from the top of its thumb. The small
   * size pulls the label closer so it clears the widget label above. */
  sliderThumbValueTop: string
  /** Gap between a multiselect chip and the control's border, so one row of
   * chips fills `height` exactly. */
  tagInset: string
  calendar: CalendarSizeTokens
  bulky: BulkySizeTokens
  fileChip: FileChipSizeTokens
}

export function getInputSizeTokens(
  size: InputControlSize,
  theme: EmotionTheme
): InputSizeTokens {
  const { sizes, spacing, lineHeights, iconSizes } = theme
  const borderWidthPx = Number.parseFloat(sizes.borderWidth) || 1
  switch (size) {
    case "small":
      return {
        controlSize: "small",
        height: sizes.smallElementHeight,
        paddingBlock: spacing.none,
        paddingInlineStart: spacing.sm,
        segmentInset: `calc(${spacing.twoXS} + ${sizes.tagMarginInsideBorder})`,
        iconInset: spacing.xs,
        trailingPaddingInline: spacing.twoXS,
        lineHeight: lineHeights.tight,
        iconSize: "sm",
        chevronSize: "md",
        clearButtonWidth: `calc(${iconSizes.sm} * 1.5)`,
        stepperWidth: sizes.smallElementHeight,
        dropdownItemHeight: `calc(${sizes.smallElementHeight} + 2 * ${spacing.threeXS})`,
        dropdownItemHeightPx:
          convertRemToPx(sizes.smallElementHeight) +
          2 * convertRemToPx(spacing.threeXS),
        dropdownHighlightHeight: `calc(${sizes.smallElementHeight} - 2 * ${spacing.threeXS})`,
        tagHeight: `calc(${sizes.smallElementHeight} - 2 * ${spacing.threeXS} - 2 * ${sizes.borderWidth})`,
        tagInset: spacing.threeXS,
        sliderThumbValueTop: `calc(-1.6em + ${spacing.twoXS})`,
        calendar: {
          cellSize: `calc(${sizes.smallElementHeight} - ${spacing.twoXS})`,
          cellMarginBlock: spacing.threeXS,
          minWidth: `calc(7 * ${sizes.smallElementHeight})`,
          popoverPadding: `${spacing.twoXS} ${spacing.sm}`,
          sectionGap: spacing.twoXS,
          weekdayPaddingTop: spacing.twoXS,
          weekdayPaddingBottom: spacing.threeXS,
          itemPaddingBlock: "0",
        },
        bulky: {
          minHeight: sizes.minElementHeight,
          minHeightPx: convertRemToPx(sizes.minElementHeight),
          paddingBlock: `calc(${spacing.xs} + ${sizes.borderWidth})`,
          paddingBlockPx: convertRemToPx(spacing.xs) + borderWidthPx,
          dropzonePaddingBlock: `calc(${spacing.xs} + ${sizes.borderWidth})`,
          paddingInline: spacing.sm,
          chatButtonSize: sizes.smallElementHeight,
          chatIconSize: "base",
          textareaPaddingBlock: spacing.threeXS,
          textAreaPaddingBlock: spacing.sm,
          textAreaPaddingInline: spacing.sm,
        },
        fileChip: {
          padding: `${spacing.threeXS} ${spacing.twoXS}`,
          iconBoxSize: `calc(${sizes.smallElementHeight} - 2 * ${spacing.threeXS})`,
          iconSize: "md",
          inline: true,
        },
      }
    case "medium":
      return {
        controlSize: "medium",
        height: sizes.buttonHeightMedium,
        paddingBlock: spacing.twoXS,
        paddingInlineStart: spacing.md,
        segmentInset: `calc(${spacing.sm} + ${sizes.tagMarginInsideBorder})`,
        iconInset: spacing.sm,
        trailingPaddingInline: spacing.xs,
        lineHeight: lineHeights.inputWidget,
        iconSize: "md",
        chevronSize: "base",
        clearButtonWidth: `calc(${iconSizes.md} * 1.5)`,
        stepperWidth: `calc(${sizes.numberInputControlsWidth} - ${spacing.twoXS})`,
        dropdownItemHeight: sizes.buttonHeightMedium,
        dropdownItemHeightPx: convertRemToPx(sizes.buttonHeightMedium),
        dropdownHighlightHeight: `calc(${sizes.buttonHeightMedium} - 2 * ${spacing.twoXS})`,
        tagHeight: `calc(${sizes.buttonHeightMedium} - 2 * ${spacing.twoXS})`,
        tagInset: `calc(${spacing.twoXS} - ${sizes.borderWidth})`,
        sliderThumbValueTop: "-1.6em",
        calendar: {
          cellSize: `calc(${sizes.smallElementHeight} - ${spacing.threeXS})`,
          cellMarginBlock: spacing.threeXS,
          minWidth: `calc(7 * (${sizes.smallElementHeight} - ${spacing.threeXS} + ${spacing.xs}))`,
          popoverPadding: `${spacing.xs} ${spacing.sm}`,
          sectionGap: spacing.xs,
          weekdayPaddingTop: spacing.xs,
          weekdayPaddingBottom: spacing.twoXS,
          itemPaddingBlock: spacing.threeXS,
        },
        bulky: {
          minHeight: `calc(${sizes.buttonHeightMedium} + 2 * ${spacing.sm})`,
          minHeightPx:
            convertRemToPx(sizes.buttonHeightMedium) +
            2 * convertRemToPx(spacing.sm),
          paddingBlock: `calc(${spacing.sm} + ${sizes.borderWidth})`,
          paddingBlockPx: convertRemToPx(spacing.sm) + borderWidthPx,
          dropzonePaddingBlock: `calc(${spacing.sm} - ${sizes.borderWidth})`,
          paddingInline: spacing.md,
          chatButtonSize: `calc(${sizes.chatInputPrimaryButtonSize} - ${spacing.twoXS})`,
          chatIconSize: "lg",
          textareaPaddingBlock: spacing.twoXS,
          textAreaPaddingBlock: `calc(${spacing.sm} + ${spacing.threeXS})`,
          textAreaPaddingInline: spacing.md,
        },
        fileChip: {
          padding: spacing.twoXS,
          iconBoxSize: `calc(${sizes.buttonHeightMedium} - 2 * ${spacing.twoXS})`,
          iconSize: "base",
          inline: true,
        },
      }
    default:
      return {
        controlSize: "large",
        height: sizes.minElementHeight,
        paddingBlock: spacing.sm,
        paddingInlineStart: spacing.md,
        segmentInset: `calc(${spacing.sm} + ${sizes.tagMarginInsideBorder})`,
        iconInset: spacing.sm,
        trailingPaddingInline: spacing.sm,
        lineHeight: lineHeights.inputWidget,
        iconSize: "base",
        chevronSize: "lg",
        clearButtonWidth: sizes.clearIconSize,
        stepperWidth: sizes.numberInputControlsWidth,
        dropdownItemHeight: sizes.dropdownItemHeight,
        dropdownItemHeightPx: convertRemToPx(sizes.dropdownItemHeight),
        dropdownHighlightHeight: sizes.elementHighlightHeight,
        tagHeight: sizes.elementHighlightHeight,
        tagInset: sizes.tagMarginInsideBorder,
        sliderThumbValueTop: "-1.6em",
        calendar: {
          cellSize: sizes.smallElementHeight,
          cellMarginBlock: spacing.twoXS,
          minWidth: sizes.dateInputMinWidth,
          popoverPadding: `${spacing.sm} ${spacing.md}`,
          sectionGap: spacing.sm,
          weekdayPaddingTop: spacing.sm,
          weekdayPaddingBottom: spacing.xs,
          itemPaddingBlock: spacing.twoXS,
        },
        bulky: {
          minHeight: sizes.largestElementHeight,
          minHeightPx: convertRemToPx(sizes.largestElementHeight),
          paddingBlock: spacing.md,
          paddingBlockPx: convertRemToPx(spacing.md),
          dropzonePaddingBlock: spacing.md,
          paddingInline: spacing.lg,
          chatButtonSize: sizes.chatInputPrimaryButtonSize,
          chatIconSize: "lg",
          textareaPaddingBlock: spacing.twoXS,
          textAreaPaddingBlock: spacing.md,
          textAreaPaddingInline: spacing.md,
        },
        fileChip: {
          padding: spacing.twoXS,
          iconBoxSize: sizes.uploadedFileIconSize,
          iconSize: "lg",
          inline: false,
        },
      }
  }
}

/**
 * Resolves an input widget's proto `size` to its tokens. An unset `size`
 * renders as `"large"`, the default input height.
 */
export function useInputSize(
  size: streamlit.ButtonLikeSize | null | undefined
): InputSizeTokens {
  const theme = useEmotionTheme()
  const controlSize = mapProtoButtonSize(size, "large")
  return useMemo(
    () => getInputSizeTokens(controlSize, theme),
    [controlSize, theme]
  )
}

/**
 * Carries the size of the date or datetime input to its calendar popover,
 * including the month, year, and quick-select dropdowns that render in
 * portals. Without a provider, the popover renders at `"large"`.
 */
export const InputSizeContext = createContext<InputSizeTokens | undefined>(
  undefined
)
InputSizeContext.displayName = "InputSizeContext"

export function useInputSizeContext(): InputSizeTokens {
  const theme = useEmotionTheme()
  const contextSize = useContext(InputSizeContext)
  return useMemo(
    () => contextSize ?? getInputSizeTokens("large", theme),
    [contextSize, theme]
  )
}

/**
 * Keeps the clickable area of a small icon button at least 24px by 24px (the
 * WCAG 2.2 AA minimum target size) at the `"small"` and `"medium"` sizes,
 * without changing how the button looks. At `"large"` it adds nothing, so the
 * default rendering is unchanged.
 */
export function getMinHitAreaStyles(
  theme: EmotionTheme,
  size: InputSizeTokens | undefined
): Record<string, unknown> {
  if (size === undefined || size.controlSize === "large") {
    return {}
  }
  return {
    position: "relative",
    "&::after": {
      content: '""',
      position: "absolute",
      top: "50%",
      left: "50%",
      width: "100%",
      height: "100%",
      minWidth: theme.sizes.smallElementHeight,
      minHeight: theme.sizes.smallElementHeight,
      transform: "translate(-50%, -50%)",
    },
  }
}
