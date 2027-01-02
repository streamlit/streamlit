/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

import { useContext, useMemo } from "react"

import type {
  Block as BlockProto,
  Element,
  streamlit,
} from "@streamlit/protobuf"

import { convertRemToPx } from "~lib/theme/utils"
import { assertNever } from "~lib/util/assertNever"

import { FlexContext, type IFlexContext } from "./FlexContext"
import {
  Direction,
  getTextAlignmentStyle,
  type MinFlexElementWidth,
} from "./utils"

type SubElement = {
  useContainerWidth?: boolean | null
  height?: number
  width?: number
  // We must include this for backwards compatiblity since
  // Alert.proto has been released (1.45) with the field in this position.
  widthConfig?: streamlit.WidthConfig.$Properties | null | undefined
}

/**
 * Extract layout-related sub-element properties from an Element or BlockProto.
 * Some element/block types store width/height config in nested fields.
 */
export const extractLayoutSubElement = (
  element: Element | BlockProto
): UseLayoutStylesArgs["subElement"] => {
  const typeKey = element.type as keyof typeof element | undefined
  const raw = typeKey
    ? (element as unknown as Record<string, unknown>)[typeKey]
    : undefined
  if (!raw || typeof raw !== "object") return undefined

  const candidate = raw as Record<string, unknown>
  const subElement = {
    useContainerWidth: candidate.useContainerWidth as
      | boolean
      | null
      | undefined,
    height: candidate.height as number | undefined,
    width: candidate.width as number | undefined,
    widthConfig: candidate.widthConfig as
      | streamlit.WidthConfig.$Properties
      | null
      | undefined,
  }

  if (
    subElement.useContainerWidth === undefined &&
    subElement.height === undefined &&
    subElement.width === undefined &&
    subElement.widthConfig === undefined
  ) {
    return undefined
  }

  return subElement
}

/**
 * Minimum width in a single-line row for elements without their own minimum.
 * The row's width caps it, so a single element never overflows a narrow row.
 */
export const SINGLE_LINE_ROW_MIN_WIDTH = "min(8rem, 100%)"

type StyleOverrides = Partial<
  Pick<
    UseLayoutStylesShape,
    | "height"
    | "width"
    | "overflow"
    | "flex"
    | "minWidth"
    | "maxWidth"
    | "textAlign"
  >
>

export type UseLayoutStylesArgs = {
  element: Element | BlockProto
  // subElement supports older config where the width/height is set on the lower
  // level element.
  subElement?: SubElement
  styleOverrides?: StyleOverrides
  // This is used for elements with stretch width to define how small the element should shrink
  // and in horizontal layouts to define how it should take up space relative to other elements
  // when the container width is limited.
  minStretchBehavior?: MinFlexElementWidth
}

const isPositiveNumber = (value: unknown): value is number =>
  typeof value === "number" && value >= 0 && !Number.isNaN(value)

const isNonZeroPositiveNumber = (value: unknown): value is number =>
  typeof value === "number" && value > 0 && !Number.isNaN(value)

enum DimensionType {
  PIXEL = "pixel",
  STRETCH = "stretch",
  CONTENT = "content",
  REM = "rem",
  AUTO = "auto",
}

type LayoutDimensionConfig =
  | { type: DimensionType.STRETCH }
  | { type: DimensionType.CONTENT }
  | { type: DimensionType.PIXEL; pixels: number }
  | { type: DimensionType.REM; rem: number }
  | { type: DimensionType.AUTO }

const getWidth = (
  element: Element | BlockProto,
  // subElement supports older config where the width is set on the lower
  // level element.
  subElement?: SubElement
): LayoutDimensionConfig => {
  // The current behaviour is for useContainerWidth to take precedence over
  // width, see arrow.py for reference.
  if (subElement?.useContainerWidth === true) {
    return { type: DimensionType.STRETCH }
  }

  // We need to support old width configurations for backwards compatibility,
  // since some integrations cache the messages and we want to ensure that the FE
  // can still support old message formats.
  const isStretch =
    element.widthConfig?.useStretch === true ||
    subElement?.widthConfig?.useStretch === true
  const isContent =
    element.widthConfig?.useContent === true ||
    subElement?.widthConfig?.useContent === true
  // An explicit element width of 0 still counts as a pixel width; `!!` alone
  // would treat it as unset. A sub-element `pixelWidth` of 0 stays unset,
  // because `isPositiveNumber(0)` would otherwise turn it into a 0px width.
  const isPixel =
    !!element.widthConfig?.pixelWidth ||
    !!subElement?.widthConfig?.pixelWidth ||
    element.widthConfig?.pixelWidth === 0
  const isRem = element.widthConfig?.remWidth

  if (isStretch) {
    return { type: DimensionType.STRETCH }
  } else if (isContent) {
    return { type: DimensionType.CONTENT }
  } else if (isRem && isPositiveNumber(element.widthConfig?.remWidth)) {
    return { type: DimensionType.REM, rem: element.widthConfig.remWidth }
  } else if (isPixel && isPositiveNumber(element.widthConfig?.pixelWidth)) {
    return {
      type: DimensionType.PIXEL,
      pixels: element.widthConfig.pixelWidth,
    }
  } else if (
    isPixel &&
    isPositiveNumber(subElement?.widthConfig?.pixelWidth)
  ) {
    return {
      type: DimensionType.PIXEL,
      pixels: subElement.widthConfig.pixelWidth,
    }
  } else if (
    isNonZeroPositiveNumber(subElement?.width) &&
    !element.widthConfig
  ) {
    return { type: DimensionType.PIXEL, pixels: subElement.width }
  }

  return { type: DimensionType.AUTO }
}

const getHeight = (
  element: Element | BlockProto,
  // subElement supports older config where the width is set on the lower
  // level element.
  subElement?: SubElement
): LayoutDimensionConfig => {
  // We need to support old height configurations for backwards compatibility,
  // since some integrations cache the messages and we want to ensure that the FE
  // can still support old message formats.
  const isStretch = element.heightConfig?.useStretch === true
  const isContent = element.heightConfig?.useContent === true
  const isPixel =
    !!element.heightConfig?.pixelHeight ||
    element.heightConfig?.pixelHeight === 0
  const isRem = element.heightConfig?.remHeight

  if (isStretch) {
    return { type: DimensionType.STRETCH }
  } else if (isContent) {
    return { type: DimensionType.CONTENT }
  } else if (isRem && isPositiveNumber(element.heightConfig?.remHeight)) {
    return { type: DimensionType.REM, rem: element.heightConfig.remHeight }
  } else if (isPixel && isPositiveNumber(element.heightConfig?.pixelHeight)) {
    return {
      type: DimensionType.PIXEL,
      pixels: element.heightConfig.pixelHeight,
    }
  } else if (
    isNonZeroPositiveNumber(subElement?.height) &&
    !element.heightConfig
  ) {
    return { type: DimensionType.PIXEL, pixels: subElement.height }
  }

  return { type: DimensionType.AUTO }
}

const getFlex = (
  widthConfig: LayoutDimensionConfig,
  heightConfig: LayoutDimensionConfig,
  direction: Direction | undefined,
  minStretchBehavior: MinFlexElementWidth,
  wrap: boolean | undefined
): string | undefined => {
  if (direction === Direction.HORIZONTAL) {
    switch (widthConfig.type) {
      case DimensionType.PIXEL:
        return `0 0 ${widthConfig.pixels}px`
      case DimensionType.REM:
        return `0 0 ${widthConfig.rem}rem`
      case DimensionType.CONTENT:
        return "0 0 fit-content"
      case DimensionType.STRETCH:
        // A single-line row scrolls when its elements don't fit, so elements
        // must not shrink below their minimum width. Elements without one,
        // such as text, shrink to wrap or truncate, down to the `minWidth`
        // set in `useLayoutStyles`.
        if (wrap === false && minStretchBehavior !== undefined) {
          return `1 0 ${minStretchBehavior}`
        }
        return `1 1 ${minStretchBehavior ?? "fit-content"}`
      case DimensionType.AUTO:
        return undefined
      default:
        assertNever(widthConfig)
    }
  } else if (direction === Direction.VERTICAL) {
    switch (heightConfig.type) {
      case DimensionType.PIXEL:
        return `0 0 ${heightConfig.pixels}px`
      case DimensionType.REM:
        return `0 0 ${heightConfig.rem}rem`
      case DimensionType.CONTENT:
      case DimensionType.STRETCH:
      case DimensionType.AUTO:
        return undefined
      default:
        assertNever(heightConfig)
    }
  }

  return undefined
}

const getDirection = (
  flexContext: IFlexContext | null
): Direction | undefined => {
  return flexContext?.direction
}

/**
 * Calculate the minimum width for an element, taking into account the parent
 * container's fixed pixel width if it exists.
 *
 * @param minStretchBehavior - The desired minimum width behavior (e.g., "8rem", "14rem", "fit-content")
 * @param parentWidth - The parent container's width in pixels (if it has a fixed width)
 * @returns The calculated minimum width as a CSS value
 */
const calculateMinWidthWithParentConstraint = (
  minStretchBehavior: MinFlexElementWidth,
  parentWidth: number | undefined,
  buffer: number = 32
): React.CSSProperties["minWidth"] => {
  // If there's no parent width or no minStretchBehavior, use the original behavior
  if (
    parentWidth === undefined ||
    minStretchBehavior === undefined ||
    minStretchBehavior === "fit-content"
  ) {
    return minStretchBehavior
  }

  const minWidthInPixels = convertRemToPx(minStretchBehavior)

  // If parent width is smaller than desired min width, use parent width minus buffer
  if (parentWidth < minWidthInPixels && parentWidth > buffer) {
    return `${parentWidth - buffer}px`
  }

  return minStretchBehavior
}

export type UseLayoutStylesShape = {
  width: React.CSSProperties["width"]
  height: React.CSSProperties["height"]
  overflow: React.CSSProperties["overflow"]
  flex?: React.CSSProperties["flex"]
  minWidth?: React.CSSProperties["minWidth"]
  maxWidth?: React.CSSProperties["maxWidth"]
  textAlign?: React.CSSProperties["textAlign"]
  alignSelf?: React.CSSProperties["alignSelf"]
  minHeight?: React.CSSProperties["minHeight"]
  maxHeight?: React.CSSProperties["maxHeight"]
}

/**
 * Returns the contextually-aware style values for an element container
 */
export const useLayoutStyles = ({
  element,
  subElement,
  styleOverrides,
  minStretchBehavior,
}: UseLayoutStylesArgs): UseLayoutStylesShape => {
  const flexContext = useContext(FlexContext)
  const layoutStyles = useMemo((): UseLayoutStylesShape => {
    const widthConfig = getWidth(element, subElement)
    let width: React.CSSProperties["width"]
    let minWidth: React.CSSProperties["minWidth"]

    switch (widthConfig.type) {
      case DimensionType.STRETCH:
        width = "100%"
        break
      case DimensionType.REM:
        width = `${widthConfig.rem}rem`
        break
      case DimensionType.PIXEL:
        width = `${widthConfig.pixels}px`
        break
      case DimensionType.CONTENT:
        width = "fit-content"
        break
      case DimensionType.AUTO:
        width = "auto"
        break
      default:
        assertNever(widthConfig)
    }

    const direction = getDirection(flexContext)

    // Apply min-width protection inside content-width containers to prevent elements
    // from becoming too narrow when the container shrinks to fit its content.
    if (
      flexContext?.isInContentWidthContainer === true &&
      widthConfig.type === DimensionType.STRETCH &&
      minStretchBehavior !== undefined
    ) {
      minWidth = calculateMinWidthWithParentConstraint(
        minStretchBehavior,
        flexContext.parentWidth
      )
    } else if (
      flexContext?.wrap === false &&
      direction === Direction.HORIZONTAL &&
      widthConfig.type === DimensionType.STRETCH &&
      minStretchBehavior === undefined
    ) {
      // Keep elements without their own minimum readable. Their siblings don't
      // shrink in a single-line row, so these elements would otherwise do all
      // the shrinking. A content-width container ignores the percentage in the
      // capped minimum when it sizes to its elements, so it would be too narrow.
      minWidth = flexContext.isInContentWidthContainer
        ? "8rem"
        : SINGLE_LINE_ROW_MIN_WIDTH
    }

    const heightConfig = getHeight(element, subElement)
    let height: React.CSSProperties["height"]
    let alignSelf: React.CSSProperties["alignSelf"]
    let minHeight: React.CSSProperties["minHeight"]
    let maxHeight: React.CSSProperties["maxHeight"]
    let overflow: React.CSSProperties["overflow"] = "visible"

    switch (heightConfig.type) {
      case DimensionType.STRETCH:
        if (direction === Direction.HORIZONTAL) {
          // A percentage height can't resolve against a content-sized row, so
          // stretch along the cross axis to match the tallest sibling instead.
          height = "auto"
          alignSelf = "stretch"
          // Fill the whole row only in a single-line row or a row with its own
          // fixed height. Percentages resolve against the whole row, not the
          // element's line, so in other wrapping rows each line would grow as
          // tall as all lines together. A fixed-height row scrolls its
          // overflow, so its elements can fill it.
          if (
            flexContext?.wrap === false ||
            flexContext?.hasFixedHeight === true
          ) {
            minHeight = "100%"
          }
          // Keep tall content, such as code, from growing past the row.
          maxHeight = "100%"
        } else {
          height = "100%"
        }
        break
      case DimensionType.CONTENT:
        height = "auto"
        break
      case DimensionType.REM:
        height = `${heightConfig.rem}rem`
        break
      case DimensionType.PIXEL:
        height = `${heightConfig.pixels}px`
        overflow = "auto"
        break
      case DimensionType.AUTO:
        height = "auto"
        break
      default:
        assertNever(heightConfig)
    }

    let flex = getFlex(
      widthConfig,
      heightConfig,
      direction,
      minStretchBehavior,
      flexContext?.wrap
    )

    // A pixel `row_height` cell is a definite-height column. Stretch
    // children take the leftover space (`flex-basis: 0%`) so a heading
    // above a chart does not make the chart 100% of the whole cell.
    // Horizontal stretch keeps the min/max heights set above.
    if (
      flexContext?.verticalStretchGrows === true &&
      direction === Direction.VERTICAL &&
      heightConfig.type === DimensionType.STRETCH
    ) {
      flex = "1 1 0%"
      minHeight = 0
    }

    const textAlign = getTextAlignmentStyle(
      "textAlignmentConfig" in element
        ? element.textAlignmentConfig
        : undefined
    )

    const calculatedStyles: UseLayoutStylesShape = {
      width,
      height,
      overflow,
      flex,
      minWidth,
      textAlign,
      alignSelf,
      minHeight,
      maxHeight,
    }

    return {
      ...calculatedStyles,
      ...styleOverrides,
    }
  }, [element, subElement, styleOverrides, flexContext, minStretchBehavior])

  return layoutStyles
}
