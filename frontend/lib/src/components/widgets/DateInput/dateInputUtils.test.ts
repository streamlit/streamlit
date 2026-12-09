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

import { type ClipboardEvent, createElement } from "react"

import {
  BuddhistCalendar,
  CalendarDate,
  type DateValue,
  toCalendar,
  toCalendarDate,
} from "@internationalized/date"
import { screen } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"
import { createPortal } from "react-dom"
import type { DateSegment as IDateSegment } from "react-stately"

import { DateInput as DateInputProto } from "@streamlit/protobuf"

import { fireCopyEvent, render } from "~lib/test_util"

import {
  applyPartialSegmentToDate,
  calendarDateFromSegments,
  calendarDateToIso,
  createDateErrorMessage,
  createIsDateUnavailable,
  filterQuickSelectPresets,
  findAvailableOnOrAfter,
  findAvailableOnOrBefore,
  focusNearestSegmentOnMouseDown,
  formatCalendarDate,
  formatDateFieldCopy,
  getFocusedDateFallback,
  getInitialFocusedDate,
  getIsoWeekday,
  getMaxDate,
  getMinDate,
  getQuickSelectPresets,
  hasPartiallyTypedField,
  isOlderThanTwoYears,
  isoToCalendarDate,
  isRequiredEmptyDateValue,
  isValidSegmentValue,
  normalizeRangeOrder,
  parseDateFieldPaste,
  parseFormatOrder,
  parsePartialSegmentPaste,
  parsePastedDate,
  parsePastedDateRange,
  readCalendarDateFromField,
  reorderSegments,
  setCopyEventText,
  snapQuickSelectPreset,
  validateDate,
} from "./dateInputUtils"

function makeSegment(type: IDateSegment["type"], text: string): IDateSegment {
  return {
    type,
    text,
    isPlaceholder: false,
    placeholder: "",
    isEditable: true,
  }
}

describe("parseFormatOrder", () => {
  it("parses YYYY/MM/DD", () => {
    expect(parseFormatOrder("YYYY/MM/DD")).toEqual({
      order: ["Y", "M", "D"],
      separator: "/",
    })
  })

  it("parses DD.MM.YYYY with a period separator", () => {
    expect(parseFormatOrder("DD.MM.YYYY")).toEqual({
      order: ["D", "M", "Y"],
      separator: ".",
    })
  })

  it("parses MM-DD-YYYY with a hyphen separator", () => {
    expect(parseFormatOrder("MM-DD-YYYY")).toEqual({
      order: ["M", "D", "Y"],
      separator: "-",
    })
  })
})

describe("reorderSegments", () => {
  const yearSeg = makeSegment("year", "2024")
  const monthSeg = makeSegment("month", "03")
  const daySeg = makeSegment("day", "15")
  const segments = [yearSeg, monthSeg, daySeg]

  it("keeps the natural order for YYYY/MM/DD", () => {
    const result = reorderSegments(segments, "YYYY/MM/DD")
    expect(result.map(s => s.type)).toEqual([
      "year",
      "literal",
      "month",
      "literal",
      "day",
    ])
    expect(result.map(s => s.text)).toEqual(["2024", "/", "03", "/", "15"])
  })

  it("reorders to day, month, year for DD.MM.YYYY", () => {
    const result = reorderSegments(segments, "DD.MM.YYYY")
    expect(result.map(s => s.type)).toEqual([
      "day",
      "literal",
      "month",
      "literal",
      "year",
    ])
    expect(result.map(s => s.text)).toEqual(["15", ".", "03", ".", "2024"])
  })

  it("reorders to month, day, year for MM-DD-YYYY", () => {
    const result = reorderSegments(segments, "MM-DD-YYYY")
    expect(result.map(s => s.type)).toEqual([
      "month",
      "literal",
      "day",
      "literal",
      "year",
    ])
  })

  it("ignores extraneous segment types (e.g. AM/PM) not in year/month/day", () => {
    const withExtra = [...segments, makeSegment("dayPeriod", "AM")]
    const result = reorderSegments(withExtra, "YYYY/MM/DD")
    expect(result).toHaveLength(5)
  })
})

describe("isoToCalendarDate / calendarDateToIso", () => {
  it("round-trips a valid ISO date", () => {
    const date = isoToCalendarDate("2024-03-15")
    expect(date).toEqual(new CalendarDate(2024, 3, 15))
    expect(calendarDateToIso(date ?? new CalendarDate(1970, 1, 1))).toBe(
      "2024-03-15"
    )
  })

  it("returns null for an empty string", () => {
    expect(isoToCalendarDate("")).toBeNull()
  })

  it("returns null for a malformed string", () => {
    expect(isoToCalendarDate("not-a-date")).toBeNull()
  })
})

describe("getMinDate / getMaxDate", () => {
  it("parses element.min", () => {
    const element = DateInputProto.create({ min: "2020-01-01" })
    expect(getMinDate(element)).toEqual(new CalendarDate(2020, 1, 1))
  })

  it("falls back to today when element.min is unparsable", () => {
    const element = DateInputProto.create({ min: "" })
    // Just verify it doesn't throw and returns a CalendarDate.
    expect(getMinDate(element)).toBeInstanceOf(CalendarDate)
  })

  it("parses element.max when present", () => {
    const element = DateInputProto.create({ max: "2020-12-31" })
    expect(getMaxDate(element)).toEqual(new CalendarDate(2020, 12, 31))
  })

  it("returns undefined (not a sentinel date) when element.max is empty", () => {
    const element = DateInputProto.create({ max: "" })
    expect(getMaxDate(element)).toBeUndefined()
  })
})

describe("getInitialFocusedDate", () => {
  it("prefers the first selected value when present", () => {
    expect(
      getInitialFocusedDate(["2019-07-06"], new CalendarDate(1970, 1, 1))
    ).toEqual(new CalendarDate(2019, 7, 6))
  })

  it("falls back to today when there's no value and minDate is in the past", () => {
    const result = getInitialFocusedDate([], new CalendarDate(1970, 1, 1))
    // "today" isn't mockable here without freezing global Date — just
    // confirm it's a real CalendarDate rather than the far-past minDate.
    expect(result).toBeInstanceOf(CalendarDate)
    expect(result.compare(new CalendarDate(1970, 1, 1))).toBeGreaterThan(0)
  })

  it("falls back to minDate when there's no value and minDate is in the future", () => {
    const farFuture = new CalendarDate(2999, 1, 1)
    expect(getInitialFocusedDate([], farFuture)).toEqual(farFuture)
  })

  it("falls back to maxDate when there's no value and today is after maxDate", () => {
    const minDate = new CalendarDate(1970, 1, 1)
    const maxDate = new CalendarDate(1980, 1, 1)
    expect(getInitialFocusedDate([], minDate, maxDate)).toEqual(maxDate)
  })

  it("never returns null, even for an unparsable value", () => {
    const result = getInitialFocusedDate(
      ["not-a-date"],
      new CalendarDate(1970, 1, 1)
    )
    expect(result).toBeInstanceOf(CalendarDate)
  })
})

describe("getFocusedDateFallback", () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it("clamps today to maxDate", () => {
    const maxDate = new CalendarDate(1980, 6, 15)
    expect(
      getFocusedDateFallback(new CalendarDate(1970, 1, 1), maxDate)
    ).toEqual(maxDate)
  })

  it("returns today unchanged when it is within min and max", () => {
    vi.setSystemTime(new Date(2024, 2, 15))
    expect(
      getFocusedDateFallback(
        new CalendarDate(1970, 1, 1),
        new CalendarDate(2999, 1, 1)
      )
    ).toEqual(new CalendarDate(2024, 3, 15))
  })
})

describe("isOlderThanTwoYears", () => {
  it("returns true for a date more than 2 years in the past", () => {
    expect(isOlderThanTwoYears(new CalendarDate(2000, 1, 1))).toBe(true)
  })

  it("returns false for a date within the last 2 years", () => {
    const now = new Date()
    const oneYearAgo = new CalendarDate(
      now.getFullYear() - 1,
      now.getMonth() + 1,
      now.getDate()
    )
    expect(isOlderThanTwoYears(oneYearAgo)).toBe(false)
  })
})

describe("validateDate", () => {
  const minDate = new CalendarDate(2020, 1, 1)
  const maxDate = new CalendarDate(2020, 12, 31)

  it("returns null for null input", () => {
    expect(validateDate(null, minDate, maxDate)).toBeNull()
  })

  it("returns null for an in-range date", () => {
    expect(validateDate(new CalendarDate(2020, 6, 1), minDate, maxDate)).toBe(
      null
    )
  })

  it("returns 'beforeMin' for a date before minDate", () => {
    expect(
      validateDate(new CalendarDate(2019, 12, 31), minDate, maxDate)
    ).toBe("beforeMin")
  })

  it("returns 'afterMax' for a date after maxDate", () => {
    expect(validateDate(new CalendarDate(2021, 1, 1), minDate, maxDate)).toBe(
      "afterMax"
    )
  })

  it("has no upper bound when maxDate is undefined", () => {
    expect(
      validateDate(new CalendarDate(2099, 1, 1), minDate, undefined)
    ).toBeNull()
  })
})

describe("formatCalendarDate", () => {
  it("formats according to format's order and separator", () => {
    const date = new CalendarDate(2024, 3, 5)
    expect(formatCalendarDate(date, "YYYY/MM/DD")).toBe("2024/03/05")
    expect(formatCalendarDate(date, "DD.MM.YYYY")).toBe("05.03.2024")
    expect(formatCalendarDate(date, "MM-DD-YYYY")).toBe("03-05-2024")
  })
})

describe("formatDateFieldCopy", () => {
  const start = new CalendarDate(2026, 11, 1)
  const end = new CalendarDate(2026, 11, 30)

  it("formats a single date and a range", () => {
    expect(formatDateFieldCopy([start], "DD.MM.YYYY")).toBe("01.11.2026")
    expect(formatDateFieldCopy([start, end], "DD.MM.YYYY")).toBe(
      "01.11.2026 \u2013 30.11.2026"
    )
  })

  it("skips empty endpoints and returns null when there is nothing to copy", () => {
    expect(formatDateFieldCopy([start, null], "YYYY/MM/DD")).toBe("2026/11/01")
    expect(formatDateFieldCopy([null, null], "YYYY/MM/DD")).toBeNull()
    expect(formatDateFieldCopy([], "YYYY/MM/DD")).toBeNull()
  })

  it.each(["YYYY/MM/DD", "DD.MM.YYYY", "MM-DD-YYYY", "YYYY-MM-DD"])(
    "output round-trips through parseDateFieldPaste for %s",
    format => {
      expect(
        parseDateFieldPaste(
          formatDateFieldCopy([start, end], format) ?? "",
          format,
          {
            allowRangePaste: true,
          }
        )
      ).toEqual({ kind: "range", start, end })
      expect(
        parseDateFieldPaste(formatDateFieldCopy([start], format) ?? "", format)
      ).toEqual({ kind: "date", date: start })
    }
  )
})

describe("setCopyEventText", () => {
  function renderField(text: string | null): {
    inside: HTMLElement
    portaled: HTMLElement
  } {
    render(
      createElement(
        "div",
        {
          onCopy: (e: ClipboardEvent<HTMLElement>): void =>
            setCopyEventText(e, text),
        },
        createElement("span", { "data-testid": "inside" }),
        // React bubbles events from a portal to the parent in the React tree
        // even though the portal's DOM node is outside the field.
        createPortal(
          createElement("span", { "data-testid": "portaled" }),
          document.body
        )
      )
    )
    return {
      inside: screen.getByTestId("inside"),
      portaled: screen.getByTestId("portaled"),
    }
  }

  it("replaces the default copy for a copy inside the field", () => {
    const { inside } = renderField("01.11.2026")

    expect(fireCopyEvent(inside)).toEqual({
      text: "01.11.2026",
      defaultPrevented: true,
    })
  })

  it("leaves the default copy alone for null text", () => {
    const { inside } = renderField(null)

    expect(fireCopyEvent(inside)).toEqual({
      text: null,
      defaultPrevented: false,
    })
  })

  it.each(["spinbutton", "textbox"])(
    "leaves the default copy alone while a date is partially typed (role %s)",
    role => {
      render(
        createElement(
          "div",
          {
            onCopy: (e: ClipboardEvent<HTMLElement>): void =>
              setCopyEventText(e, "01.11.2026"),
          },
          createElement("span", {
            "data-testid": "filled",
            "data-type": "year",
            role,
          }),
          createElement("span", {
            "data-type": "month",
            "data-placeholder": "true",
            role,
          })
        )
      )

      expect(fireCopyEvent(screen.getByTestId("filled"))).toEqual({
        text: null,
        defaultPrevented: false,
      })
    }
  )

  it("leaves the default copy alone for a copy that bubbles from a portal", () => {
    const { portaled } = renderField("01.11.2026")

    expect(fireCopyEvent(portaled)).toEqual({
      text: null,
      defaultPrevented: false,
    })
  })
})

describe("focusNearestSegmentOnMouseDown", () => {
  const SEGMENT_WIDTH = 10

  /** Renders a field with segments at x = 0-10, 20-30 and 60-70. */
  function renderField(attrs: { "data-disabled"?: string } = {}): {
    segments: HTMLElement[]
    separator: HTMLElement
    button: HTMLElement
    press: (
      target: HTMLElement,
      clientX: number,
      keys?: "[MouseLeft>]" | "[MouseRight>]"
    ) => Promise<void>
  } {
    const user = userEvent.setup()
    render(
      createElement(
        "div",
        { onMouseDown: focusNearestSegmentOnMouseDown, ...attrs },
        [0, 20, 60].map(left =>
          createElement("div", {
            key: left,
            "data-testid": "segment",
            "data-type": "day",
            tabIndex: 0,
            ref: (el: HTMLElement | null): void => {
              if (el) {
                el.getBoundingClientRect = () =>
                  ({ left, right: left + SEGMENT_WIDTH }) as DOMRect
              }
            },
          })
        ),
        createElement("span", { "data-testid": "separator" }),
        createElement("button", { "data-testid": "button" })
      )
    )
    return {
      segments: screen.getAllByTestId("segment"),
      separator: screen.getByTestId("separator"),
      button: screen.getByTestId("button"),
      press: (target, clientX, keys = "[MouseLeft>]") =>
        user.pointer({
          keys,
          target,
          coords: { clientX },
        }),
    }
  }

  it.each([
    { clientX: -5, expectedIndex: 0 },
    { clientX: 14, expectedIndex: 0 },
    { clientX: 16, expectedIndex: 1 },
    { clientX: 45, expectedIndex: 1 },
    { clientX: 46, expectedIndex: 2 },
    { clientX: 500, expectedIndex: 2 },
  ])(
    "focuses segment $expectedIndex for a press at x=$clientX on the field wrapper",
    async ({ clientX, expectedIndex }) => {
      const { segments, separator, press } = renderField()

      await press(separator, clientX)

      expect(segments[expectedIndex]).toHaveFocus()
    }
  )

  it("leaves presses on a segment or button alone", async () => {
    const { segments, button, press } = renderField()

    // The press is far from the target, so redirecting would pick segment 2.
    await press(segments[0], 500)
    expect(segments[0]).toHaveFocus()

    await press(button, 500)
    expect(button).toHaveFocus()
    expect(segments[2]).not.toHaveFocus()
  })

  it("ignores non-primary buttons so the context menu still opens", async () => {
    const { segments, separator, press } = renderField()

    await press(separator, 5, "[MouseRight>]")

    expect(document.body).toHaveFocus()
    expect(segments[0]).not.toHaveFocus()
  })

  it("does nothing for a disabled field", async () => {
    const { segments, separator, press } = renderField({ "data-disabled": "" })

    await press(separator, 5)

    expect(document.body).toHaveFocus()
    expect(segments[0]).not.toHaveFocus()
  })

  it("leaves focus alone when the field has no segments", async () => {
    const user = userEvent.setup()
    render(
      createElement(
        "div",
        { onMouseDown: focusNearestSegmentOnMouseDown },
        createElement("span", { "data-testid": "separator" }, "–"),
        createElement("span", { "data-type": "literal" }, "/")
      )
    )

    await user.pointer({
      keys: "[MouseLeft>]",
      target: screen.getByTestId("separator"),
      coords: { clientX: 5 },
    })

    expect(document.body).toHaveFocus()
  })
})

describe("hasPartiallyTypedField", () => {
  it("returns false when there is no container", () => {
    expect(hasPartiallyTypedField(null)).toBe(false)
  })
})

describe("createDateErrorMessage", () => {
  it("returns null when there's no error", () => {
    expect(
      createDateErrorMessage(null, false, "2020/01/01", "2020/12/31")
    ).toBeNull()
  })

  it("builds the single-date message with both bounds", () => {
    expect(
      createDateErrorMessage("beforeMin", false, "2020/01/01", "2020/12/31")
    ).toBe(
      "**Error**: Date set outside allowed range. Please select a date between 2020/01/01 and 2020/12/31."
    )
  })

  it("builds the single-date message with no max", () => {
    expect(createDateErrorMessage("beforeMin", false, "2020/01/01", "")).toBe(
      "**Error**: Date set outside allowed range. Please select a date on or after 2020/01/01."
    )
  })

  it("builds the single-date afterMax message", () => {
    expect(
      createDateErrorMessage("afterMax", false, "2020/01/01", "2020/12/31")
    ).toBe(
      "**Error**: Date set outside allowed range. Please select a date on or before 2020/12/31."
    )
  })

  it("builds the range 'beforeMin' message", () => {
    expect(
      createDateErrorMessage("beforeMin", true, "2020/01/01", "2020/12/31")
    ).toBe(
      "**Error**: Date set outside allowed range. Please select a date on or after 2020/01/01."
    )
  })

  it("builds the range 'afterMax' message", () => {
    expect(
      createDateErrorMessage("afterMax", true, "2020/01/01", "2020/12/31")
    ).toBe(
      "**Error**: Date set outside allowed range. Please select a date on or before 2020/12/31."
    )
  })
})

describe("parsePastedDate", () => {
  it("parses a full date matching format's order/separator", () => {
    expect(parsePastedDate("15/01/2024", "DD/MM/YYYY")).toEqual(
      new CalendarDate(2024, 1, 15)
    )
  })

  it("parses with a period separator", () => {
    expect(parsePastedDate("2024.01.15", "YYYY.MM.DD")).toEqual(
      new CalendarDate(2024, 1, 15)
    )
  })

  it("returns null for text that doesn't match the 3-group pattern", () => {
    expect(parsePastedDate("not a date", "YYYY/MM/DD")).toBeNull()
  })

  it("returns null for an out-of-range month/day", () => {
    expect(parsePastedDate("2024/13/01", "YYYY/MM/DD")).toBeNull()
    expect(parsePastedDate("2024/01/32", "YYYY/MM/DD")).toBeNull()
  })

  it("rejects an invalid day-of-month (April has 30 days)", () => {
    // CalendarDate's constructor would clamp April 31 → 30, but we
    // verify the constructed day matches the input to reject ambiguous
    // pastes rather than silently clamping.
    expect(parsePastedDate("2024/04/31", "YYYY/MM/DD")).toBeNull()
  })

  it("returns null when the format has no token for one of the parts", () => {
    expect(parsePastedDate("2024/01/15", "YYYY/MM")).toBeNull()
  })

  it("accepts valid day-of-month at month boundary (April 30)", () => {
    expect(parsePastedDate("2024/04/30", "YYYY/MM/DD")).toEqual(
      new CalendarDate(2024, 4, 30)
    )
  })
})

describe("parsePartialSegmentPaste", () => {
  it("parses digits targeting a valid segment type", () => {
    expect(parsePartialSegmentPaste("15", "day")).toEqual({
      segmentType: "day",
      value: 15,
    })
  })

  it("returns null for a non-date segment type", () => {
    expect(parsePartialSegmentPaste("15", "literal")).toBeNull()
    expect(parsePartialSegmentPaste("15", null)).toBeNull()
  })

  it("returns null for non-numeric text", () => {
    expect(parsePartialSegmentPaste("ab", "day")).toBeNull()
  })

  it("returns null for text longer than 4 digits", () => {
    expect(parsePartialSegmentPaste("12345", "year")).toBeNull()
  })
})

describe("parsePastedDateRange", () => {
  it("parses en-dash separated dates", () => {
    expect(
      parsePastedDateRange("2024/03/06 – 2024/03/08", "YYYY/MM/DD")
    ).toEqual({
      start: new CalendarDate(2024, 3, 6),
      end: new CalendarDate(2024, 3, 8),
    })
  })

  it("parses em-dash separated dates", () => {
    expect(
      parsePastedDateRange("2024/03/06 — 2024/03/08", "YYYY/MM/DD")
    ).toEqual({
      start: new CalendarDate(2024, 3, 6),
      end: new CalendarDate(2024, 3, 8),
    })
  })

  it("parses hyphen and 'to' separators", () => {
    expect(
      parsePastedDateRange("06/03/2024 - 08/03/2024", "DD/MM/YYYY")
    ).toEqual({
      start: new CalendarDate(2024, 3, 6),
      end: new CalendarDate(2024, 3, 8),
    })
    expect(
      parsePastedDateRange("2024/03/06 to 2024/03/08", "YYYY/MM/DD")
    ).toEqual({
      start: new CalendarDate(2024, 3, 6),
      end: new CalendarDate(2024, 3, 8),
    })
  })

  it("parses hyphenated date formats without splitting on date separators", () => {
    expect(
      parsePastedDateRange("2024-03-06 – 2024-03-08", "YYYY-MM-DD")
    ).toEqual({
      start: new CalendarDate(2024, 3, 6),
      end: new CalendarDate(2024, 3, 8),
    })
    expect(
      parsePastedDateRange("03-06-2024 - 03-08-2024", "MM-DD-YYYY")
    ).toEqual({
      start: new CalendarDate(2024, 3, 6),
      end: new CalendarDate(2024, 3, 8),
    })
  })

  it("does not split on a bare hyphen between slash-format dates", () => {
    expect(
      parsePastedDateRange("2024/03/06-2024/03/08", "YYYY/MM/DD")
    ).toBeNull()
  })

  it("returns null when either half is invalid", () => {
    expect(
      parsePastedDateRange("2024/03/06 – not-a-date", "YYYY/MM/DD")
    ).toBeNull()
    expect(parsePastedDateRange("2024/03/06", "YYYY/MM/DD")).toBeNull()
  })
})

describe("parseDateFieldPaste", () => {
  it("prefers range paste when allowed", () => {
    expect(
      parseDateFieldPaste("2024/03/06 – 2024/03/08", "YYYY/MM/DD", {
        allowRangePaste: true,
      })
    ).toEqual({
      kind: "range",
      start: new CalendarDate(2024, 3, 6),
      end: new CalendarDate(2024, 3, 8),
    })
  })

  it("parses a single date when range paste is not allowed", () => {
    expect(parseDateFieldPaste("2024/03/15", "YYYY/MM/DD")).toEqual({
      kind: "date",
      date: new CalendarDate(2024, 3, 15),
    })
  })

  it("falls back to a single date when range paste is allowed but parsing fails", () => {
    expect(
      parseDateFieldPaste("2024/03/15", "YYYY/MM/DD", {
        allowRangePaste: true,
      })
    ).toEqual({
      kind: "date",
      date: new CalendarDate(2024, 3, 15),
    })
  })

  it("does not parse range paste unless allowed", () => {
    expect(
      parseDateFieldPaste("2024/03/06 – 2024/03/08", "YYYY/MM/DD", {
        allowRangePaste: false,
      })
    ).toBeNull()
  })

  it("parses partial segment paste when segmentType is provided", () => {
    expect(
      parseDateFieldPaste("15", "YYYY/MM/DD", { segmentType: "day" })
    ).toEqual({
      kind: "partial",
      segmentType: "day",
      value: 15,
    })
  })

  it("returns partial segment paste before validating segment bounds", () => {
    expect(
      parseDateFieldPaste("99", "YYYY/MM/DD", { segmentType: "day" })
    ).toEqual({
      kind: "partial",
      segmentType: "day",
      value: 99,
    })
  })
})

describe("applyPartialSegmentToDate", () => {
  it("updates the targeted segment on a base date", () => {
    const base = new CalendarDate(2024, 3, 1)
    expect(
      applyPartialSegmentToDate(base, { segmentType: "day", value: 15 })
    ).toEqual(new CalendarDate(2024, 3, 15))
  })

  it("returns null for invalid segment values", () => {
    const base = new CalendarDate(2024, 4, 1)
    expect(
      applyPartialSegmentToDate(base, { segmentType: "day", value: 31 })
    ).toBeNull()
  })
})

describe("getQuickSelectPresets", () => {
  const RealDate = globalThis.Date

  beforeEach(() => {
    // Freeze "today" so preset start/end dates are deterministic.
    class MockDate extends RealDate {
      constructor(...args: unknown[]) {
        if (args.length === 0) {
          super(2024, 2, 15) // 2024-03-15
          return
        }
        super(...(args as ConstructorParameters<typeof RealDate>))
      }

      static override now(): number {
        return new RealDate(2024, 2, 15).getTime()
      }
    }
    globalThis.Date = MockDate as unknown as typeof Date
  })

  afterEach(() => {
    globalThis.Date = RealDate
  })

  it("returns the six default presets with expected labels", () => {
    const presets = getQuickSelectPresets()
    expect(presets.map(p => p.label)).toEqual([
      "Past Week",
      "Past Month",
      "Past 3 Months",
      "Past 6 Months",
      "Past Year",
      "Past 2 Years",
    ])
  })

  it("always ends at today", () => {
    const presets = getQuickSelectPresets()
    const today = new CalendarDate(2024, 3, 15)
    presets.forEach(p => expect(p.end).toEqual(today))
  })

  it("computes each preset's start by subtracting its duration from today", () => {
    const presets = getQuickSelectPresets()
    const byId = Object.fromEntries(presets.map(p => [p.id, p.start]))
    expect(byId.pastWeek).toEqual(new CalendarDate(2024, 3, 8))
    expect(byId.pastMonth).toEqual(new CalendarDate(2024, 2, 15))
    expect(byId.pastThreeMonths).toEqual(new CalendarDate(2023, 12, 15))
    expect(byId.pastSixMonths).toEqual(new CalendarDate(2023, 9, 15))
    expect(byId.pastYear).toEqual(new CalendarDate(2023, 3, 15))
    expect(byId.pastTwoYears).toEqual(new CalendarDate(2022, 3, 15))
  })
})

describe("quick-select availability snapping", () => {
  const minDate = new CalendarDate(2020, 1, 1)
  const maxDate = new CalendarDate(2024, 12, 31)
  const weekendsUnavailable = (date: DateValue): boolean => {
    const day = getIsoWeekday(toCalendarDate(date))
    return day === 6 || day === 7
  }

  it("snaps a Saturday-to-Saturday Past Week preset to Monday through Friday", () => {
    // On Saturday 2024-03-16, Past Week spans Saturday 03-09 to Saturday 03-16.
    const preset = {
      id: "pastWeek",
      label: "Past Week",
      start: new CalendarDate(2024, 3, 9),
      end: new CalendarDate(2024, 3, 16),
    }
    const snapped = snapQuickSelectPreset(
      preset,
      minDate,
      maxDate,
      weekendsUnavailable
    )
    expect(snapped).toEqual({
      id: "pastWeek",
      label: "Past Week",
      start: new CalendarDate(2024, 3, 11),
      end: new CalendarDate(2024, 3, 15),
    })
  })

  it("drops a preset when no available snap exists inside the window", () => {
    const preset = {
      id: "pastWeek",
      label: "Past Week",
      start: new CalendarDate(2024, 3, 9),
      end: new CalendarDate(2024, 3, 10),
    }
    expect(
      snapQuickSelectPreset(preset, minDate, maxDate, () => true)
    ).toBeNull()
  })

  it("clamps the preset end to maxDate when it overshoots", () => {
    const tightMax = new CalendarDate(2024, 3, 14)
    const preset = {
      id: "pastWeek",
      label: "Past Week",
      start: new CalendarDate(2024, 3, 8),
      end: new CalendarDate(2024, 3, 15),
    }
    expect(snapQuickSelectPreset(preset, minDate, tightMax, null)).toEqual({
      id: "pastWeek",
      label: "Past Week",
      start: new CalendarDate(2024, 3, 8),
      end: new CalendarDate(2024, 3, 14),
    })
  })

  it.each([
    {
      description: "end is before minDate",
      start: new CalendarDate(2019, 12, 1),
      end: new CalendarDate(2019, 12, 8),
    },
    {
      description: "start is after its end",
      start: new CalendarDate(2024, 3, 15),
      end: new CalendarDate(2024, 3, 8),
    },
  ])("drops a preset whose $description", ({ start, end }) => {
    const preset = { id: "pastWeek", label: "Past Week", start, end }
    expect(snapQuickSelectPreset(preset, minDate, maxDate, null)).toBeNull()
  })

  it("drops a preset whose start is after maxDate", () => {
    const tightMax = new CalendarDate(2024, 3, 1)
    const preset = {
      id: "pastWeek",
      label: "Past Week",
      start: new CalendarDate(2024, 3, 8),
      end: new CalendarDate(2024, 3, 15),
    }
    expect(snapQuickSelectPreset(preset, minDate, tightMax, null)).toBeNull()
  })

  it("filterQuickSelectPresets keeps labels and hides empty results", () => {
    const presets = [
      {
        id: "pastWeek",
        label: "Past Week",
        start: new CalendarDate(2024, 3, 9),
        end: new CalendarDate(2024, 3, 16),
      },
      {
        id: "blocked",
        label: "Blocked",
        start: new CalendarDate(2024, 3, 9),
        end: new CalendarDate(2024, 3, 10),
      },
    ]
    const filtered = filterQuickSelectPresets(
      presets,
      minDate,
      maxDate,
      weekendsUnavailable
    )
    expect(filtered).toHaveLength(1)
    expect(filtered[0].label).toBe("Past Week")
    expect(filtered[0].start).toEqual(new CalendarDate(2024, 3, 11))
    expect(filtered[0].end).toEqual(new CalendarDate(2024, 3, 15))
  })

  it("findAvailable helpers walk within min/max", () => {
    expect(
      findAvailableOnOrAfter(
        new CalendarDate(2024, 3, 9),
        minDate,
        maxDate,
        weekendsUnavailable
      )
    ).toEqual(new CalendarDate(2024, 3, 11))
    expect(
      findAvailableOnOrBefore(
        new CalendarDate(2024, 3, 10),
        minDate,
        maxDate,
        weekendsUnavailable
      )
    ).toEqual(new CalendarDate(2024, 3, 8))
  })

  it("findAvailable helpers return null when nothing is selectable", () => {
    expect(
      findAvailableOnOrAfter(
        new CalendarDate(2024, 3, 9),
        minDate,
        maxDate,
        () => true
      )
    ).toBeNull()
    expect(
      findAvailableOnOrBefore(
        new CalendarDate(2024, 3, 10),
        minDate,
        maxDate,
        () => true
      )
    ).toBeNull()
  })

  it("findAvailable helpers stop at the calendar's supported limits", () => {
    // CalendarDate clamps at its limits, so stepping past them returns the same
    // date; the walk must stop rather than loop forever.
    const latest = new CalendarDate(9999, 12, 31)
    expect(
      findAvailableOnOrAfter(latest, minDate, undefined, () => true)
    ).toBeNull()

    const earliest = new CalendarDate("BC", 9999, 1, 1)
    expect(
      findAvailableOnOrBefore(earliest, earliest, undefined, () => true)
    ).toBeNull()
  })
})

describe("isValidSegmentValue", () => {
  it("validates month range 1-12", () => {
    expect(isValidSegmentValue("month", 1)).toBe(true)
    expect(isValidSegmentValue("month", 12)).toBe(true)
    expect(isValidSegmentValue("month", 0)).toBe(false)
    expect(isValidSegmentValue("month", 13)).toBe(false)
  })

  it("validates day range 1-31", () => {
    expect(isValidSegmentValue("day", 31)).toBe(true)
    expect(isValidSegmentValue("day", 32)).toBe(false)
  })

  it("validates year has no fixed upper bound", () => {
    expect(isValidSegmentValue("year", 9999)).toBe(true)
    expect(isValidSegmentValue("year", 0)).toBe(false)
  })
})

describe("normalizeRangeOrder", () => {
  it("swaps when start > end", () => {
    expect(normalizeRangeOrder(["2024-03-15", "2024-01-01"])).toEqual([
      "2024-01-01",
      "2024-03-15",
    ])
  })

  it("no-op when start <= end", () => {
    expect(normalizeRangeOrder(["2024-01-01", "2024-03-15"])).toEqual([
      "2024-01-01",
      "2024-03-15",
    ])
  })

  it("no-op for equal dates", () => {
    expect(normalizeRangeOrder(["2024-01-01", "2024-01-01"])).toEqual([
      "2024-01-01",
      "2024-01-01",
    ])
  })

  it("no-op for single-element array", () => {
    expect(normalizeRangeOrder(["2024-01-01"])).toEqual(["2024-01-01"])
  })

  it("no-op for empty array", () => {
    expect(normalizeRangeOrder([])).toEqual([])
  })
})

describe("isRequiredEmptyDateValue", () => {
  it.each([
    ["empty single", [], false, true],
    ["one-element single", ["2024-03-06"], false, false],
    ["empty range", [], true, true],
    ["one-element range", ["2024-03-06"], true, true],
    ["two-element range", ["2024-03-06", "2024-03-08"], true, false],
  ] as const)("%s", (_label, isoValues, isRange, expected) => {
    expect(isRequiredEmptyDateValue([...isoValues], isRange)).toBe(expected)
  })
})

describe("readCalendarDateFromField", () => {
  const makeField = (
    parts: { type: string; text: string; placeholder?: boolean }[]
  ): HTMLElement => {
    const field = document.createElement("div")
    for (const part of parts) {
      const segment = document.createElement("span")
      segment.setAttribute("data-type", part.type)
      if (part.placeholder === true) {
        segment.setAttribute("data-placeholder", "true")
      }
      segment.textContent = part.text
      field.appendChild(segment)
    }
    return field
  }

  it("reads a complete date", () => {
    expect(
      readCalendarDateFromField(
        makeField([
          { type: "year", text: "2020" },
          { type: "month", text: "01" },
          { type: "day", text: "10" },
        ])
      )?.toString()
    ).toBe("2020-01-10")
  })

  it("reads a complete date even when data-placeholder is still set", () => {
    expect(
      readCalendarDateFromField(
        makeField([
          { type: "year", text: "2020", placeholder: true },
          { type: "month", text: "01", placeholder: true },
          { type: "day", text: "10", placeholder: true },
        ])
      )?.toString()
    ).toBe("2020-01-10")
  })

  it("returns null when a segment is still a placeholder", () => {
    expect(
      readCalendarDateFromField(
        makeField([
          { type: "year", text: "2020" },
          { type: "month", text: "01" },
          { type: "day", text: "dd", placeholder: true },
        ])
      )
    ).toBeNull()
  })

  it("returns null for an incomplete year", () => {
    expect(
      readCalendarDateFromField(
        makeField([
          { type: "year", text: "20" },
          { type: "month", text: "01" },
          { type: "day", text: "10" },
        ])
      )
    ).toBeNull()
  })

  it("returns null for a missing field", () => {
    expect(readCalendarDateFromField(null)).toBeNull()
  })

  it("returns null for a field without date segments", () => {
    expect(
      readCalendarDateFromField(makeField([{ type: "literal", text: "/" }]))
    ).toBeNull()
    expect(readCalendarDateFromField(makeField([]))).toBeNull()
  })
})

describe("calendarDateFromSegments", () => {
  const makeSegment = (
    type: string,
    text: string,
    role = "spinbutton"
  ): HTMLElement => {
    const segment = document.createElement("span")
    segment.setAttribute("data-type", type)
    segment.setAttribute("role", role)
    segment.textContent = text
    return segment
  }

  it("reads a complete date in strict mode", () => {
    expect(
      calendarDateFromSegments([
        makeSegment("year", "2020"),
        makeSegment("month", "01"),
        makeSegment("day", "10"),
      ])?.toString()
    ).toBe("2020-01-10")
  })

  it("skips non-numeric nodes in lenient mode so extra wrappers do not abort", () => {
    expect(
      calendarDateFromSegments(
        [
          makeSegment("year", "2020"),
          makeSegment("literal", "/", "none"),
          makeSegment("month", "01"),
          makeSegment("day", "10"),
        ],
        { lenient: true }
      )?.toString()
    ).toBe("2020-01-10")
  })

  it("skips short years in lenient mode and returns null when no full year remains", () => {
    // Lenient mode skips the 2-digit year and keeps reading; strict mode would
    // abort here.
    expect(
      calendarDateFromSegments(
        [
          makeSegment("year", "20"),
          makeSegment("year", "2020"),
          makeSegment("month", "01"),
          makeSegment("day", "10"),
        ],
        { lenient: true }
      )?.toString()
    ).toBe("2020-01-10")
    expect(
      calendarDateFromSegments(
        [
          makeSegment("year", "20"),
          makeSegment("month", "01"),
          makeSegment("day", "10"),
        ],
        { lenient: true }
      )
    ).toBeNull()
  })

  it("aborts on a non-numeric segment in strict mode", () => {
    expect(
      calendarDateFromSegments([
        makeSegment("year", "2020"),
        makeSegment("month", "mm"),
        makeSegment("day", "10"),
      ])
    ).toBeNull()
  })
})

describe("createIsDateUnavailable", () => {
  it("returns null when availability is NONE", () => {
    const element = DateInputProto.create({
      availabilityMode: DateInputProto.AvailabilityMode.NONE,
    })
    expect(createIsDateUnavailable(element)).toBeNull()
  })

  it("returns null for empty BLOCK filters", () => {
    // disabled_dates=[] disables nothing; no predicate means no SR hint.
    const element = DateInputProto.create({
      availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
    })
    expect(createIsDateUnavailable(element)).toBeNull()
  })

  it("blocks matching weekdays in BLOCK mode", () => {
    const element = DateInputProto.create({
      availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
      filterWeekdays: [6, 7],
    })
    const isUnavailable = createIsDateUnavailable(element)
    expect(isUnavailable).not.toBeNull()
    if (isUnavailable === null) {
      throw new Error("expected BLOCK predicate")
    }
    // 2024-03-09 is Saturday, 2024-03-11 is Monday
    expect(isUnavailable(new CalendarDate(2024, 3, 9))).toBe(true)
    expect(isUnavailable(new CalendarDate(2024, 3, 11))).toBe(false)
  })

  it("allows only matching dates and weekdays in ALLOW mode", () => {
    // Exact date is a Tuesday so it is not also covered by filterWeekdays [1].
    const element = DateInputProto.create({
      availabilityMode: DateInputProto.AvailabilityMode.ALLOW,
      filterDates: ["2024-03-12"],
      filterWeekdays: [1],
    })
    const isUnavailable = createIsDateUnavailable(element)
    expect(isUnavailable).not.toBeNull()
    if (isUnavailable === null) {
      throw new Error("expected ALLOW predicate")
    }
    expect(isUnavailable(new CalendarDate(2024, 3, 12))).toBe(false) // listed Tuesday
    expect(isUnavailable(new CalendarDate(2024, 3, 11))).toBe(false) // Monday weekday
    expect(isUnavailable(new CalendarDate(2024, 3, 13))).toBe(true) // Wednesday
  })

  it("returns ISO weekdays with Monday as 1 and Sunday as 7", () => {
    expect(getIsoWeekday(new CalendarDate(2024, 3, 11))).toBe(1)
    expect(getIsoWeekday(new CalendarDate(2024, 3, 10))).toBe(7)
  })

  it("matches exact dates from non-Gregorian CalendarDate values", () => {
    // React Aria passes Buddhist/Persian dates in those locales; toString()
    // still yields Gregorian ISO that matches backend filter_dates.
    // Exact date is a Monday so it is not also covered by filterWeekdays [6].
    const element = DateInputProto.create({
      availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
      filterDates: ["2024-03-11"],
      filterWeekdays: [6],
    })
    const isUnavailable = createIsDateUnavailable(element)
    expect(isUnavailable).not.toBeNull()
    if (isUnavailable === null) {
      throw new Error("expected BLOCK predicate")
    }
    const gregorianMonday = new CalendarDate(2024, 3, 11)
    const buddhistMonday = toCalendar(gregorianMonday, new BuddhistCalendar())
    expect(buddhistMonday.year).toBe(2567)
    expect(calendarDateToIso(buddhistMonday)).toBe("2024-03-11")
    expect(isUnavailable(buddhistMonday)).toBe(true)
    const buddhistTuesday = toCalendar(
      new CalendarDate(2024, 3, 12),
      new BuddhistCalendar()
    )
    expect(isUnavailable(buddhistTuesday)).toBe(false)
  })
})

describe("validateDate with availability", () => {
  const minDate = new CalendarDate(2020, 1, 1)
  const maxDate = new CalendarDate(2030, 12, 31)
  const weekendsUnavailable = (d: DateValue): boolean => {
    const day = getIsoWeekday(toCalendarDate(d))
    return day === 6 || day === 7
  }

  it("returns unavailable for blocked dates inside bounds", () => {
    expect(
      validateDate(
        new CalendarDate(2024, 3, 9),
        minDate,
        maxDate,
        weekendsUnavailable
      )
    ).toBe("unavailable")
  })

  it("prefers bounds errors over unavailable", () => {
    expect(
      validateDate(
        new CalendarDate(2019, 1, 1),
        minDate,
        maxDate,
        weekendsUnavailable
      )
    ).toBe("beforeMin")
  })
})

describe("createDateErrorMessage unavailable", () => {
  it("returns the unavailable message", () => {
    expect(createDateErrorMessage("unavailable", false, "", "")).toBe(
      "**Error**: Date is unavailable. Choose an available date."
    )
  })
})
