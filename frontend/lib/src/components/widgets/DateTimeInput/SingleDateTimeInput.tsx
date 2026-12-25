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
  type ClipboardEvent,
  type FocusEvent,
  type KeyboardEvent,
  memo,
  type MouseEvent,
  type ReactElement,
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from "react"

import { CalendarToday, ErrorOutline } from "@emotion-icons/material-outlined"
import { Cancel } from "@emotion-icons/material-rounded"
import { FloatingPortal } from "@floating-ui/react"
import { CalendarDate, CalendarDateTime, Time } from "@internationalized/date"
import {
  CalendarGridBody,
  CalendarGridHeader,
  DateField,
  I18nProvider,
  type TimeValue,
} from "react-aria-components"

import { FLOATING_OVERLAY_PORTAL_ID } from "~lib/components/core/Portal/constants"
import Icon from "~lib/components/shared/Icon/Icon"
import type { InputSizeTokens } from "~lib/components/shared/InputSize/inputSize"
import StreamlitMarkdown from "~lib/components/shared/StreamlitMarkdown/StreamlitMarkdown"
import Tooltip, { Placement } from "~lib/components/shared/Tooltip/Tooltip"
import {
  CalendarPopoverHeader,
  DATE_INPUT_HEADER_PICKER_POPOVER_CLASS,
} from "~lib/components/widgets/DateInput/CalendarPopoverHeader"
import { getSafeLocale } from "~lib/components/widgets/DateInput/dateInputUtils"
import {
  handlePassivePreviewFieldTab,
  isConcreteOutsideLeave,
  usePopoverInteractionFlag,
} from "~lib/components/widgets/DateInput/focusLeave"
import { ReorderedSegments } from "~lib/components/widgets/DateInput/ReorderedSegments"
import {
  focusNearestSegmentOnMouseDown,
  SEGMENT_SELECTOR,
  setCopyEventText,
} from "~lib/components/widgets/segmentedField"
import { stepIncludesSeconds } from "~lib/components/widgets/timeStepSnap"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import {
  SHIFT_VIEWPORT_PADDING,
  useFloatingOverlay,
} from "~lib/hooks/useFloatingOverlay"
import { useOverlayDismissal } from "~lib/hooks/useOverlayDismissal"
import { convertRemToPx } from "~lib/theme/utils"
import { isNullOrUndefined } from "~lib/util/utils"

import {
  calendarDateTimeToIso,
  computeStepSnap,
  dateTimesEqual,
  formatCalendarDateTime,
  getSegmentState,
  getTypedDateFromDom,
  getTypedTimeFromDom,
  parsePastedDateTime,
  validateDateTime,
} from "./dateTimeInputUtils"
import {
  StyledCalendarButton,
  StyledCalendarCell,
  StyledCalendarGrid,
  StyledCalendarHeaderCell,
  StyledCalendarPopover,
  StyledCalendarRoot,
  StyledClearButton,
  StyledDateField,
  StyledDateFieldContainer,
  StyledDateFieldsScroller,
  StyledDateInputWrapper,
  StyledErrorIconContainer,
  StyledPopoverTimeField,
  StyledPopoverTimeFieldInput,
  StyledPopoverTimeLabel,
  StyledPopoverTimeRow,
  StyledPopoverTimeSegment,
  StyledTrailingIcons,
  StyledVisuallyHidden,
} from "./styled-components"

const POPOVER_EXCLUDE_SELECTORS = [
  `.${DATE_INPUT_HEADER_PICKER_POPOVER_CLASS}`,
] as const

interface SingleDateTimeInputProps {
  value: CalendarDateTime | null
  /** Commits a value. Returns false when the parent rejects it (e.g. a
   * required field committed empty). */
  onChange: (value: CalendarDateTime | null) => boolean
  minDateTime: CalendarDateTime | null
  maxDateTime: CalendarDateTime | null
  format: string
  step: number
  disabled: boolean
  /** Whether to render the clear X. */
  clearable: boolean
  /** When true, a full keyboard clear is sent to the parent (which blocks it
   * when required) instead of reverting. True for empty defaults that are not
   * disabled. */
  allowEmptyCommit: boolean
  /** Exposes aria-required and lets an edited-then-cleared field report the
   * empty attempt. */
  required: boolean
  /** Reports each complete (or fully cleared) value the field shows before it
   * is committed. Partial entry is not reported, including clearing one
   * segment of a complete value: React Aria keeps that as display state and
   * calls `onChange(null)` only once every segment is empty. */
  onEdit: (iso: string | null) => void
  label: string
  error: string | null
  size: InputSizeTokens
  /** App-wide locale (`LibConfigContext`), used only to localize the
   * calendar popover's month/weekday text — the typed field is always
   * pinned to `en-US` (see `I18nProvider locale="en-US"` below). */
  locale: string
  isInSidebar: boolean
  focusedValue: CalendarDate
  onFocusChange: (value: CalendarDate) => void
  onValidate: (dt: CalendarDateTime | null) => void
  onClose: (shouldClearError: boolean) => void
  /** When inside a form with enter_to_submit=True, submits the form.
   * Called after the Enter-key commit. */
  formSubmit?: () => void
  /** Incremented when the parent needs the field to drop its local display
   * state and repaint `value`: a form clear, or a programmatic value that
   * equals the committed one while the field shows something else. */
  resetKey: number
}

function SingleDateTimeInput({
  value,
  onChange,
  minDateTime,
  maxDateTime,
  format,
  step,
  disabled,
  clearable,
  allowEmptyCommit,
  required,
  onEdit,
  label,
  error,
  locale,
  isInSidebar,
  focusedValue,
  onFocusChange,
  onValidate,
  onClose,
  formSubmit,
  resetKey,
  size,
}: SingleDateTimeInputProps): ReactElement {
  const theme = useEmotionTheme()
  const id = useId()
  const errorId = `${id}-error`
  const popoverId = `${id}-calendar`
  const popoverDescId = `${id}-calendar-desc`
  const includeSeconds = stepIncludesSeconds(step)
  const timeGranularity = includeSeconds ? "second" : "minute"
  const toIso = useCallback(
    (dt: CalendarDateTime): string =>
      calendarDateTimeToIso(dt, includeSeconds),
    [includeSeconds]
  )
  const triggerRef = useRef<HTMLDivElement | null>(null)
  const clearButtonRef = useRef<HTMLButtonElement | null>(null)
  const calendarButtonRef = useRef<HTMLButtonElement | null>(null)
  const safeLocale = useMemo(() => getSafeLocale(locale), [locale])
  // Suppresses `handleFocus` while focus is being moved programmatically, so a
  // restore is not mistaken for the user arriving in the field — see
  // `restoreFocusToField` and the form-clear effect below.
  const isRestoringFocusRef = useRef(false)

  const [isCalendarActive, setIsCalendarActive] = useState(false)
  const isCalendarActiveRef = useRef(false)
  isCalendarActiveRef.current = isCalendarActive
  const activeOriginRef = useRef<HTMLElement | null>(null)
  const popoverRef = useRef<HTMLDivElement | null>(null)

  // Three React Aria constraints shape the state below:
  // - `DateField` and `TimeField` report no value until every one of their segments
  //   is filled, so a partial entry reaches no handler. This is why what commits is
  //   re-read from the rendered segments rather than taken from `onChange`.
  // - A controlled `value` resets the field's segment display state, while an
  //   unchanged `value` leaves whatever the user typed in place.
  // - On iOS, segments render as textboxes rather than spinbuttons, so `role`-based
  //   queries find nothing and `aria-valuenow` is dropped.

  // --- Two-layer state ---
  const [displayValue, setDisplayValue] = useState<CalendarDateTime | null>(
    value
  )

  // Three-state: undefined = no commit yet this interaction; null = cleared;
  // CalendarDateTime = last committed value. Prevents duplicate commits.
  const lastCommittedRef = useRef<CalendarDateTime | null | undefined>(
    undefined
  )

  // Resolves conflicting visible times by preferring the control that received
  // focus most recently, falling back to the other when that one is empty. Focus
  // rather than edit, so tabbing onto a control also selects it; an empty control
  // still falls back to the other, so tabbing onto an unused TimeField does not
  // change what commits.
  //
  // Known limitation: React Aria advances focus from `day` to `hour` as a date is
  // typed, so typing the date last reselects the inline control. If an abandoned
  // inline draft is still in those segments, it outranks a newer popover time.
  const lastTimeSourceRef = useRef<"inline" | "popover">("inline")
  // A complete time set in the popover before any date exists — without holding it
  // here, React Aria would reset the field's typed-but-incomplete segments and
  // blank them as the user finished typing.
  //
  // Display buffer only: `resolveGivenTime` never reads it, because a partial
  // popover time never lands here — the field withholds `onChange` until every
  // segment is filled. What commits is re-read from the rendered segments.
  const [pendingTime, setPendingTime] = useState<Time | null>(null)

  // Whether the user changed the field's value since the last commit or revert,
  // so a required field that is edited and then fully cleared still notifies the
  // parent (see `clearedAfterEdit`). A popover time with no date is not a value
  // and does not count.
  const hasEditedRef = useRef(false)

  const [prevValue, setPrevValue] = useState(value)
  if (prevValue !== value) {
    setPrevValue(value)
    setDisplayValue(value)
    setPendingTime(null)
    hasEditedRef.current = false
    // Keep lastCommittedRef when `value` is the commit just sent. A Tab or blur
    // handler that still sees the previous value would otherwise commit again.
    if (!dateTimesEqual(value, lastCommittedRef.current ?? null)) {
      lastCommittedRef.current = undefined
    }
  }

  // Whether focus was inside the field when a reset remounted it, so the effect
  // below can put focus back. Captured here rather than in that effect because
  // the remount has already happened by the time effects run, taking the focused
  // segment with it.
  const shouldRestoreFocusRef = useRef(false)

  const [prevResetKey, setPrevResetKey] = useState(resetKey)
  if (prevResetKey !== resetKey) {
    setPrevResetKey(resetKey)
    setDisplayValue(value)
    setPendingTime(null)
    hasEditedRef.current = false
    // A reset ends the interaction, so the dedup memory goes with it: re-entering
    // the value that was just submitted has to commit again. The block above does
    // not cover this — on Enter-to-submit the clear overwrites the pending value
    // with the default before `value` ever becomes the datetime, so
    // `prevValue !== value` never fires — and the popover stays open, so the
    // open-effect reset does not run either.
    lastCommittedRef.current = undefined
    // Reading the DOM during render is safe here specifically because this write
    // sits inside the same condition that advances `prevResetKey`. A render that
    // never commits leaves that state update behind too, so the condition is still
    // true on the retry and the flag is recomputed against live focus rather than
    // surviving as a stale `true`. A double-invoked render computes the same value
    // twice, since focus cannot move between two synchronous passes.
    shouldRestoreFocusRef.current =
      triggerRef.current?.contains(document.activeElement) === true
  }

  const displayValueRef = useRef(displayValue)
  displayValueRef.current = displayValue

  /** The time to merge into a date the user selects: the field's own if it has
   * one, otherwise whichever time control they focused most recently, falling back
   * to the other if that one is empty. Null when no time was given at all, and
   * callers decide what that means — `handleCalendarChange` uses midnight because
   * picking a day is an affirmative selection, `completeFromVisibleParts` declines
   * to complete because dismissing a field is not.
   *
   * Both controls are read from their rendered segments, because neither reports
   * a partial time through `onChange`. Reading them here rather than tracking
   * them in state means there is no buffered copy to go stale. */
  const resolveGivenTime = useCallback((): Time | null => {
    const buffered = displayValueRef.current
    if (buffered)
      return new Time(buffered.hour, buffered.minute, buffered.second)
    // Dismissing clears `pendingTime` but leaves the inline segments alone, so
    // a time typed there survives into a later date pick while a popover one
    // does not. That asymmetry is deliberate: the popover unmounts with its
    // value, whereas the inline draft is still on screen, and committing what is
    // visible is the whole point of reading here.
    const popover = getTypedTimeFromDom(popoverRef.current)
    const inline = getTypedTimeFromDom(triggerRef.current)
    return lastTimeSourceRef.current === "popover"
      ? (popover ?? inline)
      : (inline ?? popover)
  }, [])

  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  const onChangeRef = useRef(onChange)
  onChangeRef.current = onChange

  const [isOpen, setIsOpen] = useState(false)
  const popoverInteractionRef = usePopoverInteractionFlag(
    isOpen,
    popoverRef,
    POPOVER_EXCLUDE_SELECTORS
  )
  /** Set when Tab starts leaving so handleBlur does not commit that leave again. */
  const skipNextBlurCommitRef = useRef(false)

  /** The datetime the two controls describe between them when the field itself
   * holds no value: a complete date read from the inline segments, plus a time
   * from whichever control the user focused most recently. Null unless both halves are
   * present — a date alone gives nothing to commit, and defaulting its time
   * would be inventing one. */
  const completeFromVisibleParts = useCallback((): CalendarDateTime | null => {
    const date = getTypedDateFromDom(triggerRef.current)
    const time = resolveGivenTime()
    if (!date || !time) return null
    return new CalendarDateTime(
      date.year,
      date.month,
      date.day,
      time.hour,
      time.minute,
      time.second
    )
  }, [resolveGivenTime])

  /** Validate and commit the pending value, or revert to the last committed value.
   * When the field itself has no value, first try to complete one from the visible
   * date and time halves. Commits through `onChange`, which also writes form
   * widgets synchronously to prevent the form-submit race.
   *
   * Returns false when the field reverts (partial entry, out of range, or a full
   * clear of a non-empty default). Returns true when the value is unchanged or was
   * handed to `onChange`, including when the parent rejects it (a required field
   * committed empty). Enter-to-submit treats true as "run the form validators",
   * which enforce `required`.
   *
   * @param popoverStaysOpen - When true, keeps a popover time that is still on
   * screen (Enter commits without dismissing). */
  const commitOrRevert = useCallback(
    ({ popoverStaysOpen = false } = {}): boolean => {
      if (!triggerRef.current) return false
      const { isPartiallyTyped, isFullyCleared } = getSegmentState(
        triggerRef.current
      )

      // When the field reports no value of its own, the two controls may still
      // describe one between them — a date typed inline with its time given only in
      // the popover — because the field withholds onChange while any segment is a
      // placeholder. Complete the value from what is on screen instead of
      // discarding halves the user can see.
      //
      // Keyed off the field having no value rather than off `isPartiallyTyped`:
      // - Clearing one segment of an existing value also reads as partially typed,
      //   and that is an edit in progress, not two halves to combine.
      // - `getSegmentState` matches nothing on iOS, where React Aria renders
      //   segments as textboxes, while the readers below still work.
      //
      // Read before `setPendingTime(null)` below, so the merge never depends on
      // React batching that clear: flushing it would blank the popover's segments.
      const completedFromParts = displayValueRef.current
        ? null
        : completeFromVisibleParts()

      // A time given in the popover lives only as long as that popover session:
      // once it closes, every path here has either committed the time or discarded
      // it, and a dismissed one must not come back in a later session. Enter
      // commits without closing, so it keeps a time that is still on screen.
      if (!popoverStaysOpen) setPendingTime(null)

      // Safe to reach twice: an outside click commits on pointerdown and the
      // browser then fires blur, by which point the popover is unmounted and its
      // half unreadable. This branch touches only local display and error state, so
      // it cannot undo the commit that just happened.
      //
      // A full clear reverts when the default is non-empty, even when required:
      // only empty-default fields can be committed empty.
      if (
        (isPartiallyTyped && !completedFromParts) ||
        (isFullyCleared && !allowEmptyCommit)
      ) {
        setDisplayValue(value)
        hasEditedRef.current = false
        onCloseRef.current(true)
        return false
      }

      const pending =
        completedFromParts ?? (isFullyCleared ? null : displayValueRef.current)

      if (validateDateTime(pending, minDateTime, maxDateTime)) {
        setDisplayValue(value)
        hasEditedRef.current = false
        onCloseRef.current(true)
        return false
      }

      // A required field that was edited and then fully cleared must still
      // notify the parent, even though empty equals the empty committed value,
      // so the parent can block the commit and paint the required error.
      // Optional fields skip the notify: nothing changed, and a same-value
      // write would schedule a rerun.
      const clearedAfterEdit =
        required && isFullyCleared && hasEditedRef.current
      if (dateTimesEqual(pending, value) && !clearedAfterEdit) return true

      if (
        lastCommittedRef.current !== undefined &&
        dateTimesEqual(pending, lastCommittedRef.current)
      ) {
        return true
      }

      // Keep the latest-value ref in step with what was just committed, rather
      // than waiting for the value round-trip. An outside click commits on
      // pointerdown and the browser then fires blur, so a second pass can run
      // before that round-trip lands; without this it would re-read the DOM with
      // the popover already unmounted and could commit a different draft.
      displayValueRef.current = pending
      hasEditedRef.current = false
      // Only remember accepted commits. A rejected one (required and empty)
      // must not dedupe a later retry of the same value after another edit.
      if (onChangeRef.current(pending)) {
        lastCommittedRef.current = pending
      }
      return true
    },
    [
      value,
      allowEmptyCommit,
      required,
      minDateTime,
      maxDateTime,
      completeFromVisibleParts,
    ]
  )

  // Reset state when the popover opens: clear the commit-dedup guard and
  // sync the calendar's focused month to the committed value so a prior
  // reverted out-of-bounds edit doesn't leave the calendar on a wrong month.
  const wasOpenRef = useRef(isOpen)
  useEffect(() => {
    if (!wasOpenRef.current && isOpen) {
      lastCommittedRef.current = undefined
      if (value) {
        onFocusChange(new CalendarDate(value.year, value.month, value.day))
      }
    }
    wasOpenRef.current = isOpen
  }, [isOpen, value, onFocusChange])

  // Put focus back after a reset (form clear or programmatic resync):
  // Enter-to-submit leaves focus in the field, and the remount (see the
  // DateField's `key`) discards the focused segment. Flagged as a restore so
  // `handleFocus` does not treat it as the user arriving.
  //
  // Cleared synchronously rather than after a frame, unlike `restoreFocusToField`:
  // `.focus()` dispatches `focusin` synchronously, so `handleFocus` has already
  // run by the next line, and a deferred clear could be skipped — a hidden tab
  // throttles rAF indefinitely — leaving the flag stuck and the field inert.
  //
  // Matched on `data-type` rather than `role`, which React Aria replaces on iOS.
  useEffect(() => {
    if (!shouldRestoreFocusRef.current) return
    shouldRestoreFocusRef.current = false
    isRestoringFocusRef.current = true
    triggerRef.current?.querySelector<HTMLElement>(SEGMENT_SELECTOR)?.focus()
    isRestoringFocusRef.current = false
  }, [resetKey])

  // Focus active calendar cell on active mode entry.
  useEffect(() => {
    if (!isCalendarActive || !isOpen) return
    const rafId = requestAnimationFrame(() => {
      const cell = popoverRef.current?.querySelector<HTMLElement>(
        '[role="grid"] [tabindex="0"]'
      )
      cell?.focus()
    })
    return () => cancelAnimationFrame(rafId)
  }, [isCalendarActive, isOpen])

  const overlayOptions = useMemo(() => {
    const base = {
      open: isOpen,
      placement: "bottom-start" as const,
      offsetPx: convertRemToPx(theme.spacing.twoXS),
    }
    if (!isInSidebar || typeof document === "undefined") {
      return base
    }
    const boundary = document.documentElement
    return {
      ...base,
      flipOptions: { boundary },
      shiftOptions: { boundary, padding: SHIFT_VIEWPORT_PADDING },
    }
  }, [isOpen, theme.spacing.twoXS, isInSidebar])

  const { floatingStyles, setFloating, setReference } =
    useFloatingOverlay(overlayOptions)

  // Returns focus to the control that opened the calendar after it closes:
  // - Calendar button already focused (e.g. Escape after focusing it): leave it.
  // - Active mode: the element recorded in `activeOriginRef`.
  // - Passive mode: the last date segment.
  const restoreFocusToField = useCallback((): void => {
    isRestoringFocusRef.current = true
    if (calendarButtonRef.current?.contains(document.activeElement) !== true) {
      if (isCalendarActiveRef.current && activeOriginRef.current) {
        activeOriginRef.current.focus()
      } else {
        const segments =
          triggerRef.current?.querySelectorAll<HTMLElement>(SEGMENT_SELECTOR)
        const lastSegment = segments ? Array.from(segments).at(-1) : undefined
        if (lastSegment) {
          lastSegment.focus()
        } else {
          triggerRef.current?.focus()
        }
      }
    }
    requestAnimationFrame(() => {
      isRestoringFocusRef.current = false
    })
  }, [])

  const { setFloatingRef: setDismissalFloatingRef, setReferenceRef } =
    useOverlayDismissal({
      isOpen,
      onClose: () => {
        setIsOpen(false)
        setIsCalendarActive(false)
        commitOrRevert()
      },
      floatingSetFn: setFloating,
      referenceSetFn: setReference,
      restoreFocusFn: restoreFocusToField,
      // Exclude the month/year picker so clicks and Escape inside it do not
      // dismiss the calendar.
      excludeSelectors: [...POPOVER_EXCLUDE_SELECTORS],
      excludeEscape: true,
    })

  const setFloatingRef = useCallback(
    (node: HTMLDivElement | null): void => {
      popoverRef.current = node
      setDismissalFloatingRef(node)
    },
    [setDismissalFloatingRef]
  )

  const setTriggerRef = useCallback(
    (node: HTMLDivElement | null): void => {
      triggerRef.current = node
      setReferenceRef(node)
    },
    [setReferenceRef]
  )

  // Segment typing: buffer locally, sync calendar month, show real-time errors.
  // Also reached with null when every segment is cleared.
  const handleFieldChange = useCallback(
    (date: CalendarDateTime | null): void => {
      setDisplayValue(date)
      hasEditedRef.current = true
      onEdit(date ? toIso(date) : null)
      onValidate(date)
      if (date) {
        // The field now carries its own time, superseding any pending one.
        setPendingTime(null)
        onFocusChange(new CalendarDate(date.year, date.month, date.day))
      }
    },
    [onEdit, onFocusChange, onValidate, setPendingTime, toIso]
  )

  // Calendar date selection: merge the date with whatever time the user has
  // already given — the buffered display value's, else one given before any date
  // existed — and enter active mode so Tab cycles within the popover (reaching
  // the TimeField) instead of dismissing.
  const handleCalendarChange = useCallback(
    (date: CalendarDate): void => {
      const currentTime = resolveGivenTime()
      const merged = new CalendarDateTime(
        date.year,
        date.month,
        date.day,
        currentTime?.hour ?? 0,
        currentTime?.minute ?? 0,
        currentTime?.second ?? 0
      )
      setDisplayValue(merged)
      setPendingTime(null)
      hasEditedRef.current = true
      onEdit(toIso(merged))
      onValidate(merged)
      setIsCalendarActive(true)
      activeOriginRef.current = null
    },
    [onEdit, onValidate, resolveGivenTime, setPendingTime, toIso]
  )

  // Opens the passive preview when focus enters a date/time segment. Focus on
  // the clear or calendar button is ignored so those controls do not reopen it.
  const handleFocus = useCallback(
    (e: FocusEvent<HTMLDivElement>): void => {
      // A focus restore means the dialog closed, so the inline field owns the time.
      // Focusing the calendar or clear button must leave that source unchanged, or
      // the next commit drops a time that exists only in the popover.
      if (isRestoringFocusRef.current) {
        lastTimeSourceRef.current = "inline"
        return
      }
      if (clearButtonRef.current?.contains(e.target) === true) return
      if (calendarButtonRef.current?.contains(e.target) === true) return
      lastTimeSourceRef.current = "inline"
      if (!disabled) setIsOpen(true)
    },
    [disabled]
  )

  const handlePopoverTimeFocus = useCallback((): void => {
    lastTimeSourceRef.current = "popover"
  }, [])

  // Ignore clear and calendar clicks so they do not reopen a passive popover.
  // This capture handler runs before those buttons' own click handlers.
  const handleClickCapture = useCallback(
    (e: MouseEvent<HTMLDivElement>): void => {
      const target = e.target as Node
      if (clearButtonRef.current?.contains(target) === true) return
      if (calendarButtonRef.current?.contains(target) === true) return
      setIsCalendarActive(false)
      lastTimeSourceRef.current = "inline"
      if (!isRestoringFocusRef.current && !disabled) setIsOpen(true)
    },
    [disabled]
  )

  const handleClear = useCallback((): void => {
    setDisplayValue(null)
    setPendingTime(null)
    lastCommittedRef.current = null
    hasEditedRef.current = false
    onChange(null)
  }, [onChange])

  const handleCalendarButtonClick = useCallback(
    (e: MouseEvent<HTMLButtonElement>): void => {
      e.preventDefault()
      e.stopPropagation()
      if (disabled) return
      if (isOpen && isCalendarActive) {
        // Commit while the popover is still mounted — same as Tab-away and
        // outside-click. Unmounting first drops a time that exists only there.
        commitOrRevert()
        setIsOpen(false)
        setIsCalendarActive(false)
        restoreFocusToField()
        return
      }
      const focusedInField =
        document.activeElement instanceof HTMLElement &&
        triggerRef.current?.contains(document.activeElement) === true
          ? document.activeElement
          : undefined
      // Focus returns here when the dialog closes: the focused field control, or
      // the calendar button itself (a pointer click doesn't focus it, since
      // mousedown is prevented).
      activeOriginRef.current =
        focusedInField ?? calendarButtonRef.current ?? null
      if (!isOpen) setIsOpen(true)
      setIsCalendarActive(true)
    },
    [disabled, isOpen, isCalendarActive, commitOrRevert, restoreFocusToField]
  )

  // Custom paste handler: ISO datetime or display-format datetime.
  const handlePaste = useCallback(
    (e: ClipboardEvent<HTMLDivElement>): void => {
      if (disabled) return
      const text = e.clipboardData.getData("text").trim()

      const fullDateTime = parsePastedDateTime(text, format)
      if (fullDateTime) {
        e.preventDefault()
        // Minute-granular widgets drop pasted seconds so local state matches
        // the wire value, which omits them.
        const normalized = includeSeconds
          ? fullDateTime
          : fullDateTime.set({ second: 0 })
        setDisplayValue(normalized)
        hasEditedRef.current = false
        // Report what the field now shows before committing, so a leftover
        // required error clears even when the commit fails the range check.
        onEdit(toIso(normalized))
        // Only remember accepted commits, as in `commitOrRevert`: a rejected
        // out-of-range paste must not dedupe a later blur of the same value
        // once the range allows it.
        if (onChange(normalized)) {
          lastCommittedRef.current = normalized
        }
        return
      }

      // For partial segment paste, let RAC handle it (no custom partial for datetime)
    },
    [disabled, format, includeSeconds, onChange, onEdit, toIso]
  )

  // Copies the displayed datetime in a format the paste handler accepts.
  const handleCopy = useCallback(
    (e: ClipboardEvent<HTMLDivElement>): void => {
      setCopyEventText(
        e,
        displayValue
          ? formatCalendarDateTime(displayValue, format, includeSeconds)
          : null
      )
    },
    [displayValue, format, includeSeconds]
  )

  // Shared step-snap handler for ArrowUp/ArrowDown on time segments.
  const applyStepSnap = useCallback(
    (
      e: KeyboardEvent<HTMLDivElement>,
      current: CalendarDateTime | null
    ): void => {
      if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return
      // No committed date yet, and this snaps a `CalendarDateTime`, so React Aria's
      // default ±1 applies until a date exists.
      if (!current) return
      const target = e.target as HTMLElement
      const segmentType = target.getAttribute("data-type")
      const snapped = computeStepSnap(
        current,
        segmentType,
        step,
        e.key === "ArrowUp"
      )
      if (snapped) {
        e.preventDefault()
        e.stopPropagation()
        e.nativeEvent.stopImmediatePropagation()
        setDisplayValue(snapped)
        hasEditedRef.current = true
        onEdit(toIso(snapped))
        onValidate(snapped)
      }
    },
    [step, onEdit, onValidate, toIso]
  )

  // Capture-phase keydown: step-aware time arrows, Alt+ArrowDown, Tab closing, Enter commit.
  const handleFieldKeyDown = useCallback(
    (e: KeyboardEvent<HTMLDivElement>): void => {
      if (e.altKey && e.key === "ArrowDown") {
        e.preventDefault()
        activeOriginRef.current = e.target as HTMLElement
        if (!isOpen) setIsOpen(true)
        setIsCalendarActive(true)
        return
      }

      if (e.key === "Enter") {
        // Let the calendar button's native activation toggle the dialog.
        // Capturing Enter here would commit / form-submit instead.
        if (calendarButtonRef.current?.contains(e.target as Node) === true) {
          return
        }
        e.preventDefault()
        // Enter commits without dismissing, so a popover time that is still on
        // screen has to survive the commit.
        const kept = commitOrRevert({ popoverStaysOpen: true })
        // Gate on whether the field kept its entry (not reverted), not on the
        // `error` prop: that prop is from before this commit, so a required
        // error the commit just cleared would otherwise swallow the submit.
        // Range errors make the field revert, and the form's submit
        // validators enforce `required`.
        if (kept) formSubmit?.()
        return
      }

      // Step-aware arrow keys for time segments.
      if (e.key === "ArrowUp" || e.key === "ArrowDown") {
        applyStepSnap(e, displayValue)
        return
      }

      if (e.key !== "Tab" || !isOpen) return

      // Commit while mounted (popover-only time); skip the following blur commit.
      const leaveAndCommit = (): void => {
        skipNextBlurCommitRef.current = true
        commitOrRevert()
        setIsOpen(false)
        setIsCalendarActive(false)
      }
      handlePassivePreviewFieldTab(
        e,
        {
          field: triggerRef.current,
          calendarButton: calendarButtonRef.current,
          popover: popoverRef.current,
          excludeSelectors: POPOVER_EXCLUDE_SELECTORS,
          segmentSelector: SEGMENT_SELECTOR,
        },
        {
          immediate: leaveAndCommit,
          beforeFocusSettles: () => {
            skipNextBlurCommitRef.current = true
          },
          focusStayedInside: () => {
            skipNextBlurCommitRef.current = false
          },
          afterFocusSettles: () => {
            commitOrRevert()
            setIsOpen(false)
            setIsCalendarActive(false)
            skipNextBlurCommitRef.current = false
          },
        }
      )
    },
    [isOpen, displayValue, formSubmit, commitOrRevert, applyStepSnap]
  )

  // Active mode: Tab cycles within popover. Passive: Tab closes.
  const handleCalendarKeyDown = useCallback(
    (e: KeyboardEvent<HTMLDivElement>): void => {
      if (e.key !== "Tab") return
      e.preventDefault()

      if (!isCalendarActiveRef.current) {
        commitOrRevert()
        setIsOpen(false)
        restoreFocusToField()
        return
      }

      const popover = popoverRef.current
      if (!popover) return

      const focusables = Array.from(
        popover.querySelectorAll<HTMLElement>(
          'button:not([tabindex="-1"]):not([disabled]), [tabindex="0"]'
        )
      )

      if (focusables.length === 0) return

      const currentIndex = focusables.indexOf(
        document.activeElement as HTMLElement
      )
      let nextIndex: number
      if (e.shiftKey) {
        nextIndex =
          currentIndex <= 0 ? focusables.length - 1 : currentIndex - 1
      } else {
        nextIndex =
          currentIndex >= focusables.length - 1 ? 0 : currentIndex + 1
      }
      focusables[nextIndex].focus()
    },
    [commitOrRevert, restoreFocusToField]
  )

  const handleBlur = useCallback(
    (e: FocusEvent<HTMLDivElement>): void => {
      // Safari fires field blur on popover mousedown before click — not a leave.
      if (popoverInteractionRef.current) {
        popoverInteractionRef.current = false
        // Clear a Tab-armed skip so the next real blur is not dropped.
        skipNextBlurCommitRef.current = false
        return
      }
      if (skipNextBlurCommitRef.current) {
        skipNextBlurCommitRef.current = false
        return
      }
      if (e.currentTarget.contains(e.relatedTarget)) return
      if (isCalendarActiveRef.current) return
      if (isOpen) {
        if (
          isConcreteOutsideLeave(e.relatedTarget, {
            popover: popoverRef.current,
            excludeSelectors: POPOVER_EXCLUDE_SELECTORS,
          })
        ) {
          commitOrRevert()
          setIsOpen(false)
          setIsCalendarActive(false)
        }
        // null / inside popover: next-frame Tab or outside click closes.
        return
      }
      commitOrRevert()
    },
    [isOpen, commitOrRevert, popoverInteractionRef]
  )

  // Calendar value for display: extract date portion from displayValue.
  const calendarDisplayValue = useMemo((): CalendarDate | null => {
    if (!displayValue) return null
    return new CalendarDate(
      displayValue.year,
      displayValue.month,
      displayValue.day
    )
  }, [displayValue])

  // Popover TimeField value: the committed time, or one set before a date.
  //
  // Before a date exists the two time controls can show different times: a time
  // typed inline is not mirrored here, and one typed here is not mirrored into
  // the inline segments. Neither can be: the inline `DateField` cannot be given
  // a time-only value, and mirroring the other way would mean reading the DOM
  // during render. `resolveGivenTime` picks between them at commit, so the
  // divergence is visual only.
  const popoverTimeValue = useMemo((): Time | null => {
    if (!displayValue) return pendingTime
    return new Time(
      displayValue.hour,
      displayValue.minute,
      displayValue.second
    )
  }, [displayValue, pendingTime])

  // Popover TimeField change: merge new time with existing date, or hold it as
  // pending until a date selection can complete the value.
  const handlePopoverTimeChange = useCallback(
    (time: TimeValue | null): void => {
      const current = displayValueRef.current
      if (!current) {
        // Drop pendingTime when the user empties the field; otherwise the
        // controlled value puts the time back. With no date, that state is the
        // field's only record of the time.
        setPendingTime(
          time ? new Time(time.hour, time.minute, time.second) : null
        )
        return
      }
      // A CalendarDateTime always has a time, so there is nothing to clear.
      if (!time) return
      const merged = new CalendarDateTime(
        current.year,
        current.month,
        current.day,
        time.hour,
        time.minute,
        time.second
      )
      setDisplayValue(merged)
      hasEditedRef.current = true
      onEdit(toIso(merged))
      onValidate(merged)
    },
    [onEdit, onValidate, setPendingTime, toIso]
  )

  const handlePopoverTimeKeyDown = useCallback(
    (e: KeyboardEvent<HTMLDivElement>): void => {
      applyStepSnap(e, displayValueRef.current)
    },
    [applyStepSnap]
  )

  // Min/max for calendar (date-only).
  const calendarMinDate = useMemo((): CalendarDate | undefined => {
    if (!minDateTime) return undefined
    return new CalendarDate(
      minDateTime.year,
      minDateTime.month,
      minDateTime.day
    )
  }, [minDateTime])

  const calendarMaxDate = useMemo((): CalendarDate | undefined => {
    if (!maxDateTime) return undefined
    return new CalendarDate(
      maxDateTime.year,
      maxDateTime.month,
      maxDateTime.day
    )
  }, [maxDateTime])

  return (
    <StyledDateFieldContainer>
      <StyledDateInputWrapper
        ref={setTriggerRef}
        aria-keyshortcuts="Alt+ArrowDown"
        data-testid="stDateTimeInputField"
        $size={size}
        data-disabled={disabled || undefined}
        data-has-error={error !== null ? "" : undefined}
        aria-required={required ? true : undefined}
        onFocus={handleFocus}
        onBlur={handleBlur}
        onClickCapture={handleClickCapture}
        onMouseDown={focusNearestSegmentOnMouseDown}
        onCopy={handleCopy}
        onPaste={handlePaste}
        onKeyDownCapture={handleFieldKeyDown}
      >
        <StyledDateFieldsScroller data-testid="stDateTimeInputFieldsScroller">
          <I18nProvider locale="en-US">
            <StyledDateField $size={size}>
              <DateField<CalendarDateTime>
                // Remount on reset. React Aria keeps its own display state for
                // segments the user has typed but not completed, and with `value`
                // unchanged there is no prop change to re-seed it — so a time typed
                // before `clear_on_submit` would stay on screen, and because
                // dismissal completes a value from what is visible, it would also
                // commit.
                key={resetKey}
                aria-label={label}
                aria-describedby={error !== null ? errorId : undefined}
                isInvalid={error !== null}
                // Keep invalid state tied to Streamlit's error, not native
                // constraint validation. Required is exposed on the field
                // group that contains the focused segments, not via RAC
                // `isRequired` (which would mark empty as invalid).
                validationBehavior="aria"
                value={displayValue}
                onChange={handleFieldChange}
                minValue={minDateTime ?? undefined}
                maxValue={maxDateTime ?? undefined}
                granularity={timeGranularity}
                hourCycle={24}
                shouldForceLeadingZeros
                isDisabled={disabled}
              >
                <ReorderedSegments
                  format={format}
                  includeTime
                  required={required}
                  size={size}
                />
              </DateField>
            </StyledDateField>
          </I18nProvider>
        </StyledDateFieldsScroller>
        <StyledTrailingIcons>
          {error !== null && (
            <StyledErrorIconContainer
              data-testid="stDateTimeInputError"
              $size={size}
            >
              <Tooltip
                content={
                  <StreamlitMarkdown source={error} allowHTML={false} />
                }
                placement={Placement.TOP_RIGHT}
                error
              >
                <Icon content={ErrorOutline} size={size.iconSize} />
              </Tooltip>
            </StyledErrorIconContainer>
          )}
          {clearable && !isNullOrUndefined(displayValue) && (
            <StyledClearButton
              ref={clearButtonRef}
              type="button"
              onClick={handleClear}
              aria-label="Clear date and time"
              data-testid="stDateTimeInputClearButton"
              $size={size}
              tabIndex={-1}
              onMouseDown={e => e.preventDefault()}
            >
              <Icon content={Cancel} size={size.iconSize} />
            </StyledClearButton>
          )}
          <StyledCalendarButton
            ref={calendarButtonRef}
            type="button"
            onClick={handleCalendarButtonClick}
            aria-label="Choose date and time"
            aria-haspopup="dialog"
            aria-expanded={isCalendarActive}
            aria-controls={isCalendarActive ? popoverId : undefined}
            data-testid="stDateTimeInputCalendarButton"
            $size={size}
            disabled={disabled}
            onMouseDown={e => e.preventDefault()}
          >
            <Icon content={CalendarToday} size={size.iconSize} />
          </StyledCalendarButton>
        </StyledTrailingIcons>
        {error !== null && (
          <StyledVisuallyHidden id={errorId} role="alert">
            {error.replaceAll("**", "")}
          </StyledVisuallyHidden>
        )}
      </StyledDateInputWrapper>
      {isOpen && (
        <FloatingPortal id={FLOATING_OVERLAY_PORTAL_ID}>
          <StyledCalendarPopover
            $size={size}
            id={popoverId}
            ref={setFloatingRef}
            style={floatingStyles}
            data-testid="stDateTimeInputCalendar"
            onKeyDown={handleCalendarKeyDown}
            role={isCalendarActive ? "dialog" : undefined}
            aria-modal={isCalendarActive ? "true" : undefined}
            aria-label={isCalendarActive ? "Choose date and time" : undefined}
            aria-describedby={isCalendarActive ? popoverDescId : undefined}
          >
            {isCalendarActive && (
              <StyledVisuallyHidden id={popoverDescId}>
                Use arrow keys to navigate. Enter to select. Tab to switch
                between calendar and time. Escape to close.
              </StyledVisuallyHidden>
            )}
            <I18nProvider locale={safeLocale}>
              <StyledCalendarRoot
                $size={size}
                aria-label="Choose date and time"
                value={calendarDisplayValue}
                onChange={handleCalendarChange}
                minValue={calendarMinDate}
                maxValue={calendarMaxDate}
                focusedValue={focusedValue}
                onFocusChange={onFocusChange}
              >
                <CalendarPopoverHeader />
                <StyledCalendarGrid weekdayStyle="narrow">
                  <CalendarGridHeader>
                    {day => (
                      <StyledCalendarHeaderCell $size={size}>
                        {day}
                      </StyledCalendarHeaderCell>
                    )}
                  </CalendarGridHeader>
                  <CalendarGridBody>
                    {date => (
                      <StyledCalendarCell
                        date={date}
                        $isRangeMode={false}
                        $size={size}
                      />
                    )}
                  </CalendarGridBody>
                </StyledCalendarGrid>
              </StyledCalendarRoot>
              <StyledPopoverTimeRow
                $size={size}
                data-testid="stDateTimeInputPopoverTime"
                onKeyDownCapture={handlePopoverTimeKeyDown}
                onFocus={handlePopoverTimeFocus}
              >
                <StyledPopoverTimeLabel id={`${id}-time-label`}>
                  Time
                </StyledPopoverTimeLabel>
                <I18nProvider locale="en-US">
                  <StyledPopoverTimeField
                    // Remount on reset, like the inline field. React Aria only
                    // resets typed-but-incomplete segments when the controlled value
                    // changes, and `popoverTimeValue` can be unchanged across a reset,
                    // so this does not depend on those two happening to differ.
                    key={resetKey}
                    aria-labelledby={`${id}-time-label`}
                    aria-describedby={error !== null ? errorId : undefined}
                    isInvalid={error !== null}
                    value={popoverTimeValue}
                    onChange={handlePopoverTimeChange}
                    granularity={timeGranularity}
                    hourCycle={24}
                    shouldForceLeadingZeros
                    isDisabled={disabled}
                  >
                    <StyledPopoverTimeFieldInput $size={size}>
                      {segment => (
                        <StyledPopoverTimeSegment segment={segment} />
                      )}
                    </StyledPopoverTimeFieldInput>
                  </StyledPopoverTimeField>
                </I18nProvider>
              </StyledPopoverTimeRow>
            </I18nProvider>
          </StyledCalendarPopover>
        </FloatingPortal>
      )}
    </StyledDateFieldContainer>
  )
}

export default memo(SingleDateTimeInput)
