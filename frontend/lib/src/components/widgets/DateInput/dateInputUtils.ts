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

import {
  CalendarDate,
  type DateValue,
  getLocalTimeZone,
  parseDate,
  toCalendarDate,
  today,
} from "@internationalized/date"
import type { DateSegment as IDateSegment } from "react-stately"

import { DateInput as DateInputProto } from "@streamlit/protobuf"

/**
 * Date utilities using `@internationalized/date`. Wire format is always
 * ISO 8601 (`YYYY-MM-DD`). `element.format` controls display order only.
 */

type FormatToken = "Y" | "M" | "D"

/**
 * Editable segments. Matched on `data-type` rather than `role`, which React Aria
 * replaces with `textbox` on iOS. Literals are the separators between segments.
 */
export const SEGMENT_SELECTOR = '[data-type]:not([data-type="literal"])'

const TOKEN_TO_SEGMENT_TYPE: Record<FormatToken, "year" | "month" | "day"> = {
  Y: "year",
  M: "month",
  D: "day",
}

export interface FormatOrder {
  order: FormatToken[]
  separator: string
}

/**
 * Parses Streamlit's `format` string (e.g. "DD.MM.YYYY") into the segment
 * order and separator character. `format` is validated upstream by
 * `ALLOWED_DATE_FORMATS` in `time_widgets.py`, so it's always one of
 * YYYY/MM/DD, DD/MM/YYYY, or MM/DD/YYYY with `/`, `.`, or `-` as separator.
 */
export function parseFormatOrder(format: string): FormatOrder {
  const separatorMatch = format.match(/[/.-]/)
  const separator = separatorMatch ? separatorMatch[0] : "/"
  const order = format
    .split(separator)
    .map(token => token[0].toUpperCase() as FormatToken)
  return { order, separator }
}

function makeLiteralSegment(text: string): IDateSegment {
  return {
    type: "literal",
    text,
    isPlaceholder: false,
    placeholder: "",
    isEditable: false,
  }
}

/**
 * Reorders segments to match `format`'s order/separator. Safe because RAC
 * keys mutations by segment.type and navigation uses DOM order, not array order.
 */
export function reorderSegments(
  segments: readonly IDateSegment[],
  format: string
): IDateSegment[] {
  const { order, separator } = parseFormatOrder(format)
  const byType: Partial<Record<string, IDateSegment>> = {}
  for (const seg of segments) {
    if (seg.type === "year" || seg.type === "month" || seg.type === "day") {
      byType[seg.type] = seg
    }
  }

  const result: IDateSegment[] = []
  order.forEach((token, i) => {
    const seg = byType[TOKEN_TO_SEGMENT_TYPE[token]]
    if (seg) result.push(seg)
    if (i < order.length - 1) result.push(makeLiteralSegment(separator))
  })
  return result
}

export function isoToCalendarDate(value: string): CalendarDate | null {
  if (!value) return null
  try {
    return parseDate(value)
  } catch {
    return null
  }
}

export function calendarDateToIso(value: CalendarDate): string {
  return value.toString()
}

/** Value-based equality for CalendarDate (avoids object-identity pitfalls). */
export function datesEqual(
  a: CalendarDate | null,
  b: CalendarDate | null
): boolean {
  if (a === b) return true
  if (!a || !b) return false
  return a.compare(b) === 0
}

/**
 * `element.min` is always populated by the backend (`time_widgets.py` always
 * sends a value for it), so the `?? today(...)` fallback is defensive only.
 */
export function getMinDate(element: DateInputProto): CalendarDate {
  return isoToCalendarDate(element.min) ?? today(getLocalTimeZone())
}

/**
 * `element.max` can be empty, meaning "no upper bound" — this must stay
 * `undefined` (never a sentinel date) all the way through to `Calendar`'s
 * `maxValue` prop and the error-message logic.
 */
export function getMaxDate(element: DateInputProto): CalendarDate | undefined {
  return element.max
    ? (isoToCalendarDate(element.max) ?? undefined)
    : undefined
}

/** Clamps to min first, then max; assumes the backend-validated min <= max. */
function clampCalendarDateToBounds(
  date: CalendarDate,
  minDate: CalendarDate,
  maxDate?: CalendarDate
): CalendarDate {
  let result = date.compare(minDate) < 0 ? minDate : date
  if (maxDate && result.compare(maxDate) > 0) {
    result = maxDate
  }
  return result
}

/**
 * Today, clamped to the widget's bounds. Used as the calendar's visible month
 * when nothing is committed yet — no value in single mode, no start date in
 * range mode.
 */
export function getFocusedDateFallback(
  minDate: CalendarDate,
  maxDate?: CalendarDate
): CalendarDate {
  return clampCalendarDateToBounds(today(getLocalTimeZone()), minDate, maxDate)
}

/**
 * Seeds calendar focus with a concrete date to keep it controlled from mount.
 * Uses the first parsable value, or today clamped to the allowed range.
 */
export function getInitialFocusedDate(
  value: string[],
  minDate: CalendarDate,
  maxDate?: CalendarDate
): CalendarDate {
  const fromValue = value[0] ? isoToCalendarDate(value[0]) : null
  if (fromValue) return fromValue
  return getFocusedDateFallback(minDate, maxDate)
}

/** Gate for enabling quick-select: only when `minDate` is more than 2 years in the past. */
export function isOlderThanTwoYears(date: CalendarDate): boolean {
  return date.compare(today(getLocalTimeZone()).subtract({ years: 2 })) < 0
}

export interface QuickSelectPreset {
  id: string
  label: string
  start: CalendarDate
  end: CalendarDate
}

/** Range-mode quick-select presets. `end` is always today. */
export function getQuickSelectPresets(): QuickSelectPreset[] {
  const end = today(getLocalTimeZone())
  return [
    { id: "pastWeek", label: "Past Week", start: end.subtract({ weeks: 1 }) },
    {
      id: "pastMonth",
      label: "Past Month",
      start: end.subtract({ months: 1 }),
    },
    {
      id: "pastThreeMonths",
      label: "Past 3 Months",
      start: end.subtract({ months: 3 }),
    },
    {
      id: "pastSixMonths",
      label: "Past 6 Months",
      start: end.subtract({ months: 6 }),
    },
    { id: "pastYear", label: "Past Year", start: end.subtract({ years: 1 }) },
    {
      id: "pastTwoYears",
      label: "Past 2 Years",
      start: end.subtract({ years: 2 }),
    },
  ].map(({ id, label, start }) => ({ id, label, start, end }))
}

function isOutsideMinMax(
  date: CalendarDate,
  minDate: CalendarDate,
  maxDate: CalendarDate | undefined
): boolean {
  return (
    date.compare(minDate) < 0 ||
    (maxDate !== undefined && date.compare(maxDate) > 0)
  )
}

/** Nearest selectable date at or after `from`, within min/max. */
export function findAvailableOnOrAfter(
  from: CalendarDate,
  minDate: CalendarDate,
  maxDate: CalendarDate | undefined,
  isDateUnavailable?: ((date: DateValue) => boolean) | null
): CalendarDate | null {
  let candidate = from
  // Cap the walk so an empty allowlist cannot loop forever.
  const limit = maxDate ?? from.add({ years: 200 })
  while (candidate.compare(limit) <= 0) {
    if (
      !isOutsideMinMax(candidate, minDate, maxDate) &&
      isDateUnavailable?.(candidate) !== true
    ) {
      return candidate
    }
    const next = candidate.add({ days: 1 })
    if (next.compare(candidate) <= 0) {
      return null
    }
    candidate = next
  }
  return null
}

/** Nearest selectable date at or before `from`, within min/max. */
export function findAvailableOnOrBefore(
  from: CalendarDate,
  minDate: CalendarDate,
  maxDate: CalendarDate | undefined,
  isDateUnavailable?: ((date: DateValue) => boolean) | null
): CalendarDate | null {
  let candidate = from
  while (candidate.compare(minDate) >= 0) {
    if (
      !isOutsideMinMax(candidate, minDate, maxDate) &&
      isDateUnavailable?.(candidate) !== true
    ) {
      return candidate
    }
    const prev = candidate.subtract({ days: 1 })
    if (prev.compare(candidate) >= 0) {
      return null
    }
    candidate = prev
  }
  return null
}

/**
 * Clamp a quick-select preset to min/max and snap endpoints around
 * unavailable days. Returns null when the preset cannot yield a valid range.
 * Keeps the original label/id so the UI still reads "Past Week" after a snap.
 */
export function snapQuickSelectPreset(
  preset: QuickSelectPreset,
  minDate: CalendarDate,
  maxDate: CalendarDate | undefined,
  isDateUnavailable?: ((date: DateValue) => boolean) | null
): QuickSelectPreset | null {
  const start = preset.start.compare(minDate) < 0 ? minDate : preset.start
  const end =
    maxDate !== undefined && preset.end.compare(maxDate) > 0
      ? maxDate
      : preset.end

  if (maxDate !== undefined && start.compare(maxDate) > 0) {
    return null
  }
  if (end.compare(minDate) < 0) {
    return null
  }
  if (start.compare(end) > 0) {
    return null
  }

  // Search only inside the preset window. The start search stops at `end` and
  // the end search stops at the snapped start, so any found start has an end.
  const snappedStart = findAvailableOnOrAfter(
    start,
    minDate,
    end,
    isDateUnavailable
  )
  if (!snappedStart) {
    return null
  }
  const snappedEnd = findAvailableOnOrBefore(
    end,
    snappedStart,
    maxDate,
    isDateUnavailable
  )
  if (!snappedEnd) {
    return null
  }

  return { ...preset, start: snappedStart, end: snappedEnd }
}

/** Clamps and snaps every preset to selectable dates, dropping presets that have no selectable range. */
export function filterQuickSelectPresets(
  presets: QuickSelectPreset[],
  minDate: CalendarDate,
  maxDate: CalendarDate | undefined,
  isDateUnavailable?: ((date: DateValue) => boolean) | null
): QuickSelectPreset[] {
  return presets
    .map(preset =>
      snapQuickSelectPreset(preset, minDate, maxDate, isDateUnavailable)
    )
    .filter((preset): preset is QuickSelectPreset => preset !== null)
}

export type DateValidationErrorType =
  | "beforeMin"
  | "afterMax"
  | "unavailable"
  | null

/** ISO-8601 weekday (Monday=1 … Sunday=7), independent of locale week start. */
export function getIsoWeekday(date: CalendarDate): number {
  const jsDay = date.toDate("UTC").getUTCDay()
  return jsDay === 0 ? 7 : jsDay
}

/**
 * Build a shared availability predicate from the DateInput proto.
 * Returns null when availability is not configured (NONE).
 */
export function createIsDateUnavailable(
  element: DateInputProto
): ((date: DateValue) => boolean) | null {
  const mode = element.availabilityMode
  if (mode === DateInputProto.AvailabilityMode.NONE) {
    return null
  }

  const exactDates = new Set(element.filterDates)
  const weekdays = new Set(element.filterWeekdays)

  // Empty disabled_dates disables nothing: skip the predicate so the calendar
  // does not announce unavailable dates when every day remains selectable.
  if (
    mode === DateInputProto.AvailabilityMode.BLOCK &&
    exactDates.size === 0 &&
    weekdays.size === 0
  ) {
    return null
  }

  // React Aria types the prop as `(DateValue) => boolean`; convert so we can
  // reuse CalendarDate helpers for ISO and weekday checks.
  return (date: DateValue): boolean => {
    const calendarDate = toCalendarDate(date)
    const iso = calendarDateToIso(calendarDate)
    const matches =
      exactDates.has(iso) || weekdays.has(getIsoWeekday(calendarDate))
    return mode === DateInputProto.AvailabilityMode.ALLOW ? !matches : matches
  }
}

export function validateDate(
  date: CalendarDate | null,
  minDate: CalendarDate,
  maxDate: CalendarDate | undefined,
  isDateUnavailable?: ((date: DateValue) => boolean) | null
): DateValidationErrorType {
  if (!date) return null
  // Bounds take precedence over availability when both apply.
  if (maxDate && date.compare(maxDate) > 0) return "afterMax"
  if (date.compare(minDate) < 0) return "beforeMin"
  if (isDateUnavailable?.(date) === true) return "unavailable"
  return null
}

function pad(value: number, length: number): string {
  return String(Math.abs(value)).padStart(length, "0")
}

export function formatCalendarDate(
  date: CalendarDate,
  format: string
): string {
  const { order, separator } = parseFormatOrder(format)
  return order
    .map(token => {
      if (token === "Y") return pad(date.year, 4)
      if (token === "M") return pad(date.month, 2)
      return pad(date.day, 2)
    })
    .join(separator)
}

/**
 * Formats a date field's clipboard text: each non-empty date in `format`,
 * joined by ` – `. `parseDateFieldPaste` accepts the result. Returns null
 * when every date is empty.
 */
export function formatDateFieldCopy(
  dates: readonly (CalendarDate | null)[],
  format: string
): string | null {
  const formatted = dates.flatMap(date =>
    date ? [formatCalendarDate(date, format)] : []
  )
  return formatted.length > 0 ? formatted.join(" \u2013 ") : null
}

/** True when some but not all of a field's segments are empty placeholders.
 * Matches segments by `data-type`, not role: iOS renders them as `textbox`. */
export function isFieldPartiallyTyped(field: Element): boolean {
  const segs = field.querySelectorAll(SEGMENT_SELECTOR)
  const placeholders = field.querySelectorAll(
    `${SEGMENT_SELECTOR}[data-placeholder="true"]`
  )
  return placeholders.length > 0 && placeholders.length < segs.length
}

/** True when any date field in `container` is partially typed. A range has one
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
 * Replaces the default copy with `text`. The segments are separate editable
 * elements that can't be selected as one string, so date fields need this to
 * make copy work. Leaves the default copy alone when `text` is null (empty
 * field), when a date is partially typed (the display state still holds digits
 * the user deleted), or when the copy comes from outside the field's DOM, such
 * as the error tooltip, whose portal still bubbles events to the field.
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
    // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- One read per mouse press to find the nearest segment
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

/**
 * Builds the date-validation tooltip. In range mode, a bounds error identifies
 * the violated bound rather than the edited field because either endpoint can
 * violate either bound.
 */
export function createDateErrorMessage(
  errorType: DateValidationErrorType,
  isRange: boolean,
  minDateString: string,
  maxDateString: string
): string | null {
  if (!errorType) return null

  if (errorType === "unavailable") {
    return "**Error**: Date is unavailable. Choose an available date."
  }

  if (errorType === "afterMax") {
    return `**Error**: Date set outside allowed range. Please select a date on or before ${maxDateString}.`
  }
  if (isRange || !maxDateString) {
    return `**Error**: Date set outside allowed range. Please select a date on or after ${minDateString}.`
  }
  return `**Error**: Date set outside allowed range. Please select a date between ${minDateString} and ${maxDateString}.`
}

/**
 * Parses a pasted date string (e.g. "15/01/2024") using `format`'s segment
 * order. Needed because the field's I18nProvider is pinned to en-US while
 * rendered segments are reordered to match `format`.
 */
export function parsePastedDate(
  text: string,
  format: string
): CalendarDate | null {
  const { order, separator } = parseFormatOrder(format)
  const escapedSep = separator.replaceAll(/[.*+?^${}()|[\]\\]/g, "\\$&")
  const re = new RegExp(
    `^(\\d{1,4})${escapedSep}(\\d{1,4})${escapedSep}(\\d{1,4})$`
  )
  const match = re.exec(text.trim())
  if (!match) return null

  const parts: Partial<Record<FormatToken, number>> = {}
  order.forEach((token, i) => {
    parts[token] = Number(match[i + 1])
  })
  const { Y: year, M: month, D: day } = parts
  if (year === undefined || month === undefined || day === undefined) {
    return null
  }
  if (month < 1 || month > 12 || day < 1 || day > 31) return null

  try {
    const result = new CalendarDate(year, month, day)
    // CalendarDate auto-clamps invalid days (e.g. April 31 → April 30).
    // Reject if the constructed date differs from what was pasted.
    if (result.day !== day) return null
    return result
  } catch {
    return null
  }
}

export type DateSegmentType = "year" | "month" | "day"

/**
 * Delimiters for a whole-range paste:
 * - en dash or em dash (optional surrounding whitespace)
 * - a hyphen with spaces on both sides
 * - the word "to"
 *
 * A bare hyphen is not a delimiter, so hyphenated dates (YYYY-MM-DD) stay intact.
 */
const RANGE_PASTE_SEPARATOR = /\s*[\u2013\u2014]\s*|\s+-\s+|\s+to\s+/i

export type ParsedDateFieldPaste =
  | { kind: "date"; date: CalendarDate }
  | { kind: "range"; start: CalendarDate; end: CalendarDate }
  | { kind: "partial"; segmentType: DateSegmentType; value: number }

/**
 * Parses a pasted start–end string using `format` for each half.
 * Returns null unless the text splits into exactly two dates that both parse.
 */
export function parsePastedDateRange(
  text: string,
  format: string
): { start: CalendarDate; end: CalendarDate } | null {
  const parts = text.trim().split(RANGE_PASTE_SEPARATOR)
  if (parts.length !== 2) return null

  const start = parsePastedDate(parts[0].trim(), format)
  const end = parsePastedDate(parts[1].trim(), format)
  if (!start || !end) return null
  return { start, end }
}

/**
 * Parses clipboard text for a DateField. Tries, in order:
 * - a full start–end range, when `allowRangePaste` is set
 * - a single full date
 * - a partial year/month/day paste, when `segmentType` is a segment token
 */
export function parseDateFieldPaste(
  text: string,
  format: string,
  options: {
    allowRangePaste?: boolean
    segmentType?: string | null
  } = {}
): ParsedDateFieldPaste | null {
  const trimmed = text.trim()

  if (options.allowRangePaste === true) {
    const range = parsePastedDateRange(trimmed, format)
    if (range) return { kind: "range", ...range }
  }

  const date = parsePastedDate(trimmed, format)
  if (date) return { kind: "date", date }

  const partial = parsePartialSegmentPaste(
    trimmed,
    options.segmentType ?? null
  )
  if (!partial) return null
  return { kind: "partial", ...partial }
}

/**
 * Applies a partial segment paste to `base`. Returns null when the result
 * would be invalid — `CalendarDate` clamps overflow (April 31 becomes
 * April 30) rather than rejecting, so the round-trip is compared explicitly.
 */
export function applyPartialSegmentToDate(
  base: CalendarDate,
  partial: { segmentType: DateSegmentType; value: number }
): CalendarDate | null {
  const newDate = base.set({ [partial.segmentType]: partial.value })
  if (newDate[partial.segmentType] !== partial.value) return null
  return newDate
}

/** Parses a partial paste (pure digits, no separator) targeting a single segment. */
export function parsePartialSegmentPaste(
  text: string,
  segmentType: string | null
): { segmentType: DateSegmentType; value: number } | null {
  if (
    segmentType !== "year" &&
    segmentType !== "month" &&
    segmentType !== "day"
  ) {
    return null
  }
  const digitMatch = /^\d{1,4}$/.exec(text.trim())
  if (!digitMatch) return null
  return { segmentType, value: Number(text.trim()) }
}

/** Whether `value` is in-range for `segmentType` (month 1-12, day 1-31).
 * Day uses a universal 1-31 range; month-specific limits are enforced
 * downstream by `CalendarDate`'s constructor which rejects invalid dates. */
export function isValidSegmentValue(
  segmentType: DateSegmentType,
  value: number
): boolean {
  if (segmentType === "month") return value >= 1 && value <= 12
  if (segmentType === "day") return value >= 1 && value <= 31
  return value >= 1
}

export const noop = (): void => {}

/** Ensures start <= end for a two-element ISO date array (lexicographic). */
export function normalizeRangeOrder(isoValues: string[]): string[] {
  if (isoValues.length === 2 && isoValues[0] > isoValues[1]) {
    return [isoValues[1], isoValues[0]]
  }
  return isoValues
}

/**
 * Validates `locale` as a well-formed BCP-47 tag, falling back to `en-US`.
 * `Intl.Locale`/`Intl.DateTimeFormat` throw a `RangeError` for malformed tags,
 * so React Aria's `I18nProvider` must never receive an unvalidated string.
 */
export function getSafeLocale(locale: string): string {
  try {
    return new Intl.Locale(locale).toString()
  } catch {
    return "en-US"
  }
}

/** True when `required` treats the pending/committed ISO array as empty. */
export function isRequiredEmptyDateValue(
  isoValues: string[],
  isRange: boolean
): boolean {
  return isRange ? isoValues.length !== 2 : isoValues.length === 0
}

/**
 * Builds a `CalendarDate` from year/month/day segment nodes.
 *
 * Strict mode (default) aborts on the first non-numeric or short-year
 * segment. Lenient mode skips those nodes so a complete painted date can
 * still parse when extra wrappers or incomplete sibling nodes are present
 * (range close/Escape fallback over all six spinbuttons).
 */
export function calendarDateFromSegments(
  segments: Iterable<Element>,
  { lenient = false }: { lenient?: boolean } = {}
): CalendarDate | null {
  let year: number | undefined
  let month: number | undefined
  let day: number | undefined
  for (const segment of segments) {
    const type = segment.getAttribute("data-type")
    if (type !== "year" && type !== "month" && type !== "day") {
      continue
    }
    const text = segment.textContent.trim()
    if (!/^\d+$/.test(text)) {
      if (lenient) {
        continue
      }
      return null
    }
    const value = Number(text)
    if (type === "year") {
      if (text.length !== 4) {
        if (lenient) {
          continue
        }
        return null
      }
      year = value
    } else if (type === "month") {
      month = value
    } else {
      day = value
    }
  }
  if (year === undefined || month === undefined || day === undefined) {
    return null
  }
  try {
    return new CalendarDate(year, month, day)
  } catch {
    return null
  }
}

/** True when a spinbutton is an empty placeholder. Painted digits are not a
 * clear: React Aria can leave `data-placeholder` set after the digits show. */
export function isSegmentCleared(segment: Element): boolean {
  const text = segment.textContent.trim()
  return segment.matches('[data-placeholder="true"]') && !/^\d+$/.test(text)
}

/**
 * Reads a complete `CalendarDate` from a DateField's spinbutton segments.
 * Uses numeric text even when `data-placeholder` is still set, because React
 * Aria can leave that attribute on while typed digits are already visible
 * (Escape-to-commit after fast Playwright typing).
 */
export function readCalendarDateFromField(
  field: Element | null
): CalendarDate | null {
  if (!field) {
    return null
  }
  // Prefer spinbuttons: extra `[data-type]` nodes (literals, hidden copies)
  // must not fail the parse. Unit tests pass synthetic `[data-type]` spans.
  const spinbuttons = field.querySelectorAll('[role="spinbutton"]')
  const segments =
    spinbuttons.length > 0
      ? spinbuttons
      : field.querySelectorAll(SEGMENT_SELECTOR)
  if (segments.length === 0) {
    return null
  }
  return calendarDateFromSegments(segments)
}
