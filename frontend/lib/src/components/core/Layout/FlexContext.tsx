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

import {
  createContext,
  type CSSProperties,
  type FC,
  type PropsWithChildren,
  useMemo,
} from "react"

import { Direction } from "./utils"

export interface IFlexContext {
  direction: Direction | undefined
  isInHorizontalLayout: boolean
  /**
   * True when widgets here are direct layout children of an `st.columns`
   * column or an `st.grid` cell (including `grid.cell()`). Nested layout
   * providers create a new context and leave this false. Transparent
   * blocks do not create a provider, so they keep the parent value.
   */
  isDirectlyInColumn: boolean
  isInRoot: boolean
  /**
   * Whether the nearest flex container allows children to wrap onto additional
   * rows. Defaults to true when unset for backwards compatibility.
   */
  wrap?: boolean
  /**
   * The width of the parent container in pixels, if the container has a fixed
   * pixel width set via widthConfig.pixelWidth. Undefined otherwise.
   */
  parentWidth?: number
  /**
   * Whether this element is inside a content-width container in its ancestry.
   * Returns true if there's a content-width container ancestor.
   * Returns false if there's a fixed-width container that is closer than any content-width container.
   */
  isInContentWidthContainer: boolean
  /**
   * True inside an `st.grid` cell. A `grid.cell()` block fills that cell, so
   * stretch descendants match the row. Without `hasDefiniteHeight` (content
   * rows), stretch charts keep their default height as a minimum. Nested
   * providers do not inherit this.
   */
  fillAvailableHeight?: boolean
  /**
   * `vertical_alignment` for that filling `grid.cell()` block, so
   * content-sized children still pack to the top, center, or bottom.
   */
  fillJustify?: { fallback: CSSProperties["justifyContent"]; safe?: string }
  /**
   * Set by a `grid.cell()` block that fills a definite-height cell for its
   * own children. Stretch-height elements take leftover space in the cell
   * instead of 100% of the whole cell (which overflows siblings). Nested
   * providers do not inherit this.
   */
  verticalStretchGrows?: boolean
  /**
   * Whether this container gives its stretch-height children a definite
   * height to fill:
   * - true for pixel- and rem-height containers, and for stretch-height
   *   containers whose own parent has a definite height. Tab panels use their
   *   tab container's height. A fixed-height `st.grid` cell counts too.
   * - false (or unset) for the root and content-height containers, where
   *   stretch elements size to their content.
   */
  hasDefiniteHeight?: boolean
  /**
   * Whether this container has its own pixel or rem height, or fills a
   * fixed-height `st.grid` cell. Unlike `hasDefiniteHeight`, this is false for
   * stretch-height containers in a fixed-height parent. Nested providers do
   * not inherit this.
   */
  hasFixedHeight?: boolean
}

export const FlexContext = createContext<IFlexContext | null>(null)
FlexContext.displayName = "FlexContext"

/**
 * Whether a stretch-height element should use its default height. It should
 * only do so when its container has no definite height to fill. Inside a
 * definite-height container, a default height would stop the element from
 * shrinking to fit next to its siblings.
 */
export function hasStretchHeightFallback(
  flexContext: IFlexContext | null
): boolean {
  return flexContext?.hasDefiniteHeight !== true
}

/**
 * Whether a container gives stretch-height children a definite height: it
 * has a fixed height, or it stretches inside a definite-height parent.
 */
export function getHasDefiniteHeight({
  hasFixedHeight,
  hasStretchHeight,
  parentContext,
}: {
  hasFixedHeight: boolean
  hasStretchHeight: boolean
  parentContext: IFlexContext | null | undefined
}): boolean {
  return (
    hasFixedHeight ||
    (hasStretchHeight && parentContext?.hasDefiniteHeight === true)
  )
}

/**
 * FlexContextProvider sets the current `FlexContext` value to one of the
 * following values given:
 *
 * - `null` -> Used when the parent is a standard `st.container` without any
 *   `direction` arg given to it.
 * - `row` -> Used when the parent is a `st.container` with
 *   `direction="horizontal"`.
 * - `column` -> Used when the parent is a `st.container` with
 *   `direction="vertical"`.
 *
 * Since Contexts work recursively, this means that any child component that
 * uses `FlexContext` will get the correct value for the `direction` prop of the
 * nearest `st.container` ancestor.
 *
 * @returns direction: The direction of the nearest `st.container` ancestor.
 * @returns isInHorizontalLayout: Whether the nearest `st.container` ancestor is
 *   a horizontal layout.
 * @returns isDirectlyInColumn: Whether widgets in this context are direct
 *   layout children of an `st.columns` column or an `st.grid` cell.
 * @returns parentWidth: The width of the parent container in pixels, if it has
 *   a fixed pixel width.
 * @returns isInContentWidthContainer: Whether this element is inside a content-width
 *   container, unless a closer fixed-width container overrides it.
 * @returns fillAvailableHeight: Whether a `grid.cell()` block should fill its
 *   grid cell.
 * @returns hasDefiniteHeight: Whether stretch-height children get a definite
 *   height from this container.
 * @returns hasFixedHeight: Whether this container has its own fixed height or
 *   fills a fixed-height grid cell, instead of stretching to its parent's.
 *
 * Search the codebase for `<FlexContextProvider` to see where this is used.
 *
 */
export const FlexContextProvider: FC<
  PropsWithChildren<{
    direction: Direction
    isRoot?: boolean
    isDirectlyInColumn?: boolean
    wrap?: boolean
    parentWidth?: number
    hasContentWidth?: boolean
    hasFixedWidth?: boolean
    fillAvailableHeight?: boolean
    fillJustify?: IFlexContext["fillJustify"]
    verticalStretchGrows?: boolean
    hasFixedHeight?: boolean
    hasStretchHeight?: boolean
    parentContext?: IFlexContext | null
  }>
> = ({
  children,
  direction,
  isRoot,
  isDirectlyInColumn = false,
  wrap = true,
  parentWidth,
  hasContentWidth = false,
  hasFixedWidth = false,
  fillAvailableHeight = false,
  fillJustify,
  verticalStretchGrows = false,
  hasFixedHeight = false,
  hasStretchHeight = false,
  parentContext = null,
}) => {
  const value = useMemo<IFlexContext>(() => {
    const isInHorizontalLayout = direction === Direction.HORIZONTAL

    // Determine if we're in a content-width container:
    // - If this container has content width -> true
    // - If this container has fixed width -> false (overrides parent)
    // - Otherwise -> inherit from parent
    let isInContentWidthContainer: boolean
    if (hasContentWidth) {
      isInContentWidthContainer = true
    } else if (hasFixedWidth) {
      isInContentWidthContainer = false
    } else {
      isInContentWidthContainer =
        parentContext?.isInContentWidthContainer ?? false
    }

    const hasDefiniteHeight = getHasDefiniteHeight({
      hasFixedHeight,
      hasStretchHeight,
      parentContext,
    })

    return {
      direction,
      isInHorizontalLayout,
      isDirectlyInColumn,
      isInRoot: isRoot ?? false,
      wrap,
      parentWidth,
      isInContentWidthContainer,
      ...(fillAvailableHeight && { fillAvailableHeight: true }),
      ...(fillJustify && { fillJustify }),
      ...(verticalStretchGrows && { verticalStretchGrows: true }),
      hasDefiniteHeight,
      hasFixedHeight,
    }
  }, [
    direction,
    isRoot,
    isDirectlyInColumn,
    wrap,
    parentWidth,
    hasContentWidth,
    hasFixedWidth,
    fillAvailableHeight,
    fillJustify,
    verticalStretchGrows,
    hasFixedHeight,
    hasStretchHeight,
    parentContext,
  ])

  return <FlexContext.Provider value={value}>{children}</FlexContext.Provider>
}
