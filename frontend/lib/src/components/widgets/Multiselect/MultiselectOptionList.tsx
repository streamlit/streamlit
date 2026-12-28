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
  type MutableRefObject,
  type ReactElement,
  type ReactNode,
  type UIEvent,
  useContext,
  useLayoutEffect,
  useRef,
} from "react"

import { useIsHidden } from "react-aria/private/collections/Hidden"
import { ComboBoxStateContext } from "react-aria-components"

import { notNullOrUndefined } from "@streamlit/utils"

import type { MultiselectOption } from "~lib/hooks/useMultiselectFiltering"

import { StyledEmptyState, StyledListBox } from "./styled-components"

/**
 * Lists longer than this build a collection only for the rows near the
 * scroll position. React Aria creates a collection node for every `items`
 * entry, which dominates open and keystroke time past a few thousand options.
 *
 * `aria-setsize` and `aria-posinset` then describe the mounted slice. The
 * full-list position would require walking every match on each keystroke,
 * which is the cost this window exists to avoid.
 */
export const WINDOWED_OPTION_THRESHOLD = 1000

/** Rows rendered above and below the viewport so arrow keys stay in the collection. */
const OPTION_WINDOW_OVERSCAN = 40

/** Visible rows assumed when the scroller has not been measured yet. */
export const OPTION_WINDOW_VIEWPORT = 12

/** Dropdown cap shared with `StyledListBox` / `StyledPopover`. */
const OPTION_LIST_MAX_HEIGHT = "min(18.75rem, 70vh)"

export function getOptionWindow<T>(
  options: readonly T[],
  viewportRow: number
): { start: number; items: readonly T[] } {
  const start = Math.max(0, viewportRow - OPTION_WINDOW_OVERSCAN)
  const end = Math.min(
    options.length,
    viewportRow + OPTION_WINDOW_VIEWPORT + OPTION_WINDOW_OVERSCAN
  )
  return { start, items: options.slice(start, end) }
}

interface MultiselectOptionListProps {
  /** Full filtered list. Used to map the focused key back to a row index. */
  options: readonly MultiselectOption[]
  /** Slice currently mounted as collection items. */
  items: readonly MultiselectOption[]
  /** Index of `items[0]` in `options`. */
  start: number
  /** First row the scroller is showing. Owned by the parent so both collection renders share it. */
  viewportRow: number
  rowSize: number
  ariaLabel: string
  emptyState: ReactNode
  renderOption: (item: unknown) => ReactElement
  onViewportRow: (row: number) => void
  /**
   * Row to focus once it is in the collection (Home, End, Page Up/Down, and
   * a pointer scroll). Cleared when applied.
   */
  pendingFocusIndexRef: MutableRefObject<number | null>
}

/**
 * Scroll window for a long option list.
 *
 * The slice is chosen by the parent, which renders outside the hidden
 * collection tree, so the collection and the visible rows stay the same
 * slice. A state hook under ComboBox would diverge: the hidden render builds
 * the collection, and the visible render only displays it.
 */
export function MultiselectOptionList({
  options,
  items,
  start,
  viewportRow,
  rowSize,
  ariaLabel,
  emptyState,
  renderOption,
  onViewportRow,
  pendingFocusIndexRef,
}: MultiselectOptionListProps): ReactElement {
  const isHidden = useIsHidden()
  const state = useContext(ComboBoxStateContext)
  const scrollerRef = useRef<HTMLDivElement>(null)
  const programmaticScrollRef = useRef(false)
  const viewportRowRef = useRef(viewportRow)
  viewportRowRef.current = viewportRow

  const focusedKey = state?.selectionManager.focusedKey
  const focusedIndex = notNullOrUndefined(focusedKey)
    ? options.findIndex(option => option.id === String(focusedKey))
    : -1

  useLayoutEffect(() => {
    if (isHidden) return
    const current = state
    const scroller = scrollerRef.current
    if (!current || !scroller) return

    const pending = pendingFocusIndexRef.current
    if (notNullOrUndefined(pending)) {
      const option = options[pending]
      const pendingRendered =
        notNullOrUndefined(option) && items.some(item => item.id === option.id)
      if (pendingRendered && current.collection.getItem(option.id)) {
        pendingFocusIndexRef.current = null
        current.selectionManager.setFocusedKey(option.id)
      }
      return
    }

    if (focusedIndex < 0 || rowSize <= 0) return

    // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Measured viewport for the focused row.
    const viewportHeight = scroller.clientHeight
    const viewHeight = viewportHeight || OPTION_WINDOW_VIEWPORT * rowSize
    const top = focusedIndex * rowSize
    const bottom = top + rowSize
    // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Compare against the current scroll offset before writing it.
    const currentTop = scroller.scrollTop
    let nextTop = currentTop
    if (top < nextTop) {
      nextTop = top
    } else if (bottom > nextTop + viewHeight) {
      nextTop = bottom - viewHeight
    }
    if (Math.abs(nextTop - currentTop) < 1) return

    programmaticScrollRef.current = true
    scroller.scrollTop = nextTop
    const nextRow = Math.max(0, Math.floor(nextTop / rowSize))
    if (nextRow !== viewportRowRef.current) {
      viewportRowRef.current = nextRow
      onViewportRow(nextRow)
    }
  }, [
    focusedIndex,
    isHidden,
    items,
    onViewportRow,
    options,
    pendingFocusIndexRef,
    rowSize,
    start,
    state,
  ])

  const listBox = (
    <StyledListBox
      key="open"
      $unbounded={!isHidden}
      aria-label={ariaLabel}
      items={items}
      renderEmptyState={() => (
        <StyledEmptyState>{emptyState}</StyledEmptyState>
      )}
    >
      {renderOption}
    </StyledListBox>
  )

  if (isHidden) return listBox

  const handleScroll = (event: UIEvent<HTMLDivElement>): void => {
    const scroller = event.currentTarget
    if (programmaticScrollRef.current) {
      programmaticScrollRef.current = false
      return
    }
    // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Scroll position chooses which rows join the collection.
    const scrollTop = scroller.scrollTop
    const row = rowSize > 0 ? Math.max(0, Math.floor(scrollTop / rowSize)) : 0
    if (row === viewportRowRef.current) return
    viewportRowRef.current = row
    pendingFocusIndexRef.current = Math.min(
      row,
      Math.max(0, options.length - 1)
    )
    onViewportRow(row)
  }

  return (
    <div
      ref={scrollerRef}
      data-testid="stMultiSelectOptions"
      style={{
        maxHeight: OPTION_LIST_MAX_HEIGHT,
        overflowY: "auto",
        overflowX: "hidden",
      }}
      onScroll={handleScroll}
    >
      <div
        style={{
          height: options.length * rowSize,
          position: "relative",
        }}
      >
        <div
          style={{
            position: "absolute",
            top: start * rowSize,
            left: 0,
            right: 0,
          }}
        >
          {listBox}
        </div>
      </div>
    </div>
  )
}
