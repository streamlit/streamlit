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

import type { ClipboardEvent, MouseEvent } from "react"

/**
 * DOM helpers shared by the segmented date and time fields (`st.date_input`,
 * `st.datetime_input`, `st.time_input`), which render React Aria segments.
 */

/**
 * Editable segments. Matched on `data-type` rather than `role`, which React Aria
 * replaces with `textbox` on iOS. Literals are the separators between segments.
 */
export const SEGMENT_SELECTOR = '[data-type]:not([data-type="literal"])'

/** True when some but not all of a field's segments are empty placeholders.
 * Matches segments by `data-type`, not role: iOS renders them as `textbox`. */
export function isFieldPartiallyTyped(field: Element): boolean {
  const segs = field.querySelectorAll(SEGMENT_SELECTOR)
  const placeholders = field.querySelectorAll(
    `${SEGMENT_SELECTOR}[data-placeholder="true"]`
  )
  return placeholders.length > 0 && placeholders.length < segs.length
}

/** True when any field in `container` is partially typed. A range has one
 * `[data-range-field]` per date; otherwise the container is the one field. */
export function hasPartiallyTypedField(
  container: HTMLElement | null
): boolean {
  if (!container) return false
  const rangeFields = container.querySelectorAll("[data-range-field]")
  const fields = rangeFields.length > 0 ? Array.from(rangeFields) : [container]
  return fields.some(isFieldPartiallyTyped)
}

/**
 * Writes `text` to the clipboard in place of the default copy, which finds
 * nothing because the segments are separate editable elements. Keeps the
 * default copy when:
 * - `text` is null (empty field)
 * - a field is partially typed (display state may still hold deleted digits)
 * - the copy comes from outside the field's DOM, such as the error tooltip
 *   portal, whose events still bubble to the field
 */
export function setCopyEventText(
  e: ClipboardEvent<HTMLElement>,
  text: string | null
): void {
  if (
    text === null ||
    !e.currentTarget.contains(e.target as Node) ||
    hasPartiallyTypedField(e.currentTarget)
  ) {
    return
  }
  e.preventDefault()
  e.clipboardData.setData("text/plain", text)
}

/**
 * Focuses the segment nearest to a press on non-interactive field chrome
 * (range separator, padding, trailing area), so copy and paste have a
 * target. Presses on segments, buttons, and disabled fields are left alone,
 * as are non-primary buttons, so the context menu still opens.
 */
export function focusNearestSegmentOnMouseDown(
  e: MouseEvent<HTMLElement>
): void {
  if (e.button !== 0) return
  const field = e.currentTarget
  const target = e.target as HTMLElement
  if (field.hasAttribute("data-disabled") || !field.contains(target)) return
  if (target.closest(`${SEGMENT_SELECTOR}, button`)) return

  let nearest: HTMLElement | null = null
  let nearestDistance = Infinity
  for (const segment of field.querySelectorAll<HTMLElement>(
    SEGMENT_SELECTOR
  )) {
    // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- One layout read per segment, only while handling a press on field chrome
    const { left, right } = segment.getBoundingClientRect()
    const distance = Math.max(left - e.clientX, e.clientX - right, 0)
    if (distance < nearestDistance) {
      nearest = segment
      nearestDistance = distance
    }
  }
  if (!nearest) return

  // Keep the browser from moving focus to the body after this press.
  e.preventDefault()
  nearest.focus()
}
