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

import type { ReactElement } from "react"

import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"
import type { MockInstance } from "vitest"

import {
  DateTimeInput as DateTimeInputProto,
  LabelVisibility as LabelVisibilityProto,
} from "@streamlit/protobuf"

import { fireCopyEvent, render } from "~lib/test_util"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import DateTimeInput, { type Props } from "./DateTimeInput"

/** Backspaces a segment back to its empty placeholder state.
 * React Aria removes one character per Backspace, so we need
 * one keypress per displayed digit. */
const clearSegment = async (
  user: ReturnType<typeof userEvent.setup>,
  segment: HTMLElement
): Promise<void> => {
  await user.click(segment)
  const digitCount = segment.textContent?.length ?? 0
  for (let i = 0; i < digitCount; i++) {
    await user.keyboard("{Backspace}")
  }
}

const getProps = (
  elementProps: Partial<DateTimeInputProto> = {},
  disabled = false
): Props => ({
  element: DateTimeInputProto.create({
    id: "123",
    label: "Label",
    default: ["2025-11-19T16:45"],
    min: "2015-11-19T00:00",
    max: "2035-11-19T23:59",
    step: 900,
    format: "YYYY/MM/DD",
    ...elementProps,
  }),
  disabled,
  widgetMgr: new WidgetStateManager({
    sendRerunBackMsg: vi.fn(),
    formsDataChanged: vi.fn(),
  }),
})

/** Let a scheduled rerun flush before asserting whether one was sent. */
async function flushScheduledRerun(): Promise<void> {
  await act(async () => {
    await new Promise(resolve => {
      setTimeout(resolve, 0)
    })
  })
}

describe("DateTimeInput widget", () => {
  it("renders without crashing", () => {
    const props = getProps()
    render(<DateTimeInput {...props} />)
    expect(screen.getByTestId("stDateTimeInput")).toBeVisible()
  })

  it("shows a label", () => {
    const props = getProps()
    render(<DateTimeInput {...props} />)
    expect(screen.getByText(props.element.label)).toBeVisible()
  })

  it("respects hidden label visibility", () => {
    const props = getProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.HIDDEN,
      },
    })
    render(<DateTimeInput {...props} />)
    expect(screen.getByTestId("stWidgetLabel")).not.toBeVisible()
  })

  it("respects collapsed label visibility", () => {
    const props = getProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED,
      },
    })
    render(<DateTimeInput {...props} />)
    expect(screen.getByTestId("stWidgetLabel")).not.toBeVisible()
  })

  it("sets widget value on mount", () => {
    const props = getProps()
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<DateTimeInput {...props} />)

    expect(spy).toHaveBeenCalledWith(props.element.id, props.element.default, {
      formId: props.element.formId,
      fragmentId: undefined,
      fromUser: false,
    })
  })

  it("renders date and time segments with default value", () => {
    const props = getProps({ default: ["2025-03-15T10:30"] })
    render(<DateTimeInput {...props} />)

    const segments = screen.getAllByRole("spinbutton")
    expect(segments.length).toBeGreaterThanOrEqual(5)
  })

  it("keeps trailing controls outside the field scroller", () => {
    const props = getProps({
      default: [],
      value: ["2025-03-15T10:30"],
      setValue: true,
    })
    render(<DateTimeInput {...props} />)

    const field = screen.getByTestId("stDateTimeInputField")
    const scroller = screen.getByTestId("stDateTimeInputFieldsScroller")
    const clearButton = screen.getByTestId("stDateTimeInputClearButton")

    expect(scroller.parentElement).toBe(field)
    expect(field).toContainElement(clearButton)
    expect(scroller).not.toContainElement(clearButton)
  })

  it("can be disabled", () => {
    const props = getProps({}, true)
    render(<DateTimeInput {...props} />)

    const field = screen.getByTestId("stDateTimeInputField")
    expect(field).toHaveAttribute("data-disabled")
    expect(screen.getByTestId("stDateTimeInputCalendarButton")).toBeDisabled()
  })

  it("opens calendar popover on focus", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<DateTimeInput {...props} />)

    expect(
      screen.queryByTestId("stDateTimeInputCalendar")
    ).not.toBeInTheDocument()

    const segments = screen.getAllByRole("spinbutton")
    await user.click(segments[0])

    expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()
  })

  it("Escape closes the month picker without closing the calendar", async () => {
    const user = userEvent.setup()
    render(<DateTimeInput {...getProps()} />)

    await user.click(screen.getAllByRole("spinbutton")[0])
    const calendar = screen.getByTestId("stDateTimeInputCalendar")
    await user.click(within(calendar).getByRole("button", { name: "month" }))

    expect(screen.getByTestId("stDateInputHeaderPickerPopover")).toHaveClass(
      "stDateInputHeaderPickerPopover"
    )

    await user.keyboard("{Escape}")

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputHeaderPickerPopover")
      ).not.toBeInTheDocument()
    })
    expect(calendar).toBeVisible()
  })

  // CalendarPopoverHeader is shared with st.date_input, so the year-boundary
  // regression in #16686 applies here too.
  it("year picker lists the boundary year when min/max cross a year", async () => {
    const user = userEvent.setup()
    render(
      <DateTimeInput
        {...getProps({
          min: "2024-08-03T00:00",
          max: "2025-02-03T23:59",
          default: ["2025-02-01T10:00"],
        })}
      />
    )

    await user.click(screen.getAllByRole("spinbutton")[0])
    const calendar = screen.getByTestId("stDateTimeInputCalendar")
    const yearTrigger = within(calendar).getByRole("button", { name: "year" })
    expect(yearTrigger).toHaveTextContent("2025")
    expect(yearTrigger).not.toHaveTextContent("2024")

    await user.click(yearTrigger)
    const years = (await screen.findAllByRole("option")).map(
      option => option.textContent
    )
    expect(years).toEqual(["2024", "2025"])
  })

  it("calendar selection stays open and commits on close", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: ["2025-11-19T16:45"],
      min: "2025-11-01T00:00",
      max: "2025-11-30T23:59",
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(
      <div>
        <DateTimeInput {...props} />
        <button data-testid="outside">outside</button>
      </div>
    )
    spy.mockClear()

    // Open calendar
    const segments = screen.getAllByRole("spinbutton")
    await user.click(segments[0])
    expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()

    // Click a different day (Nov 15) — popover stays open
    const day15 = screen.getByRole("button", { name: /15/ })
    await user.click(day15)
    expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()

    // Close by clicking outside
    await user.click(screen.getByTestId("outside"))

    // Time (16:45) should be preserved with new date
    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-15T16:45"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })
  })

  it("commits on blur when value changed", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: ["2025-11-19T16:45"] })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateTimeInput {...props} />)
    spy.mockClear()

    // Focus a time segment (hour) and change it
    const segments = screen.getAllByRole("spinbutton")
    const hourSegment = segments.find(
      s => s.getAttribute("data-type") === "hour"
    )
    expect(hourSegment).toBeDefined()
    await user.click(hourSegment as HTMLElement)

    // Arrow up to change hour from 16 to 17
    await user.keyboard("{ArrowUp}")

    // Blur away from widget
    await user.click(document.body)

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T17:45"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })
  })

  it("clears value via clear button", async () => {
    const user = userEvent.setup()
    // Clearable widget with a setValue to provide initial value
    const props = getProps({
      default: [],
      value: ["2025-06-15T10:00"],
      setValue: true,
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateTimeInput {...props} />)
    spy.mockClear()

    const clearButton = screen.getByTestId("stDateTimeInputClearButton")
    await user.click(clearButton)

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(props.element.id, [], {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
      })
    })
  })

  it("does not open the calendar when the clear button receives focus", async () => {
    const user = userEvent.setup()
    render(
      <DateTimeInput
        {...getProps({
          default: [],
          value: ["2025-06-15T10:00"],
          setValue: true,
        })}
      />
    )

    act(() => {
      screen.getByRole("button", { name: "Clear date and time" }).focus()
    })
    expect(
      screen.queryByTestId("stDateTimeInputCalendar")
    ).not.toBeInTheDocument()

    await user.click(screen.getAllByRole("spinbutton")[0])
    expect(await screen.findByTestId("stDateTimeInputCalendar")).toBeVisible()
  })

  it("opens an empty, unbounded calendar on the current month", async () => {
    vi.setSystemTime(new Date(2024, 5, 15))
    try {
      const user = userEvent.setup()
      const props = getProps({ default: [], min: "", max: "" })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      await user.click(screen.getAllByRole("spinbutton")[0])
      const calendar = await screen.findByTestId("stDateTimeInputCalendar")

      expect(
        within(calendar).getByRole("button", { name: "month" })
      ).toHaveTextContent("June")
      expect(
        within(calendar).getByRole("button", { name: "year" })
      ).toHaveTextContent("2024")
      expect(within(calendar).getByLabelText("Previous month")).toBeEnabled()
      expect(within(calendar).getByLabelText("Next month")).toBeEnabled()
      // Showing today's month must not select or commit today.
      expect(
        within(calendar).queryByRole("gridcell", { selected: true })
      ).not.toBeInTheDocument()
      await user.click(document.body)
      expect(spy).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  it("shows clear button when clearable and has value", () => {
    const props = getProps({ default: [] })
    render(<DateTimeInput {...props} />)

    // With empty default (clearable) but no committed value, no clear button
    expect(
      screen.queryByTestId("stDateTimeInputClearButton")
    ).not.toBeInTheDocument()
  })

  it("does not show clear button when non-clearable", () => {
    const props = getProps({ default: ["2025-11-19T16:45"] })
    render(<DateTimeInput {...props} />)

    expect(
      screen.queryByTestId("stDateTimeInputClearButton")
    ).not.toBeInTheDocument()
  })

  describe("Query param binding", () => {
    it("registers query param binding on mount when queryParamKey is set", () => {
      const props = getProps({ queryParamKey: "my_datetime" })
      vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

      render(<DateTimeInput {...props} />)

      expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
        props.element.id,
        "my_datetime",
        "string_array_value",
        expect.anything(),
        false,
        undefined
      )
    })

    it("unregisters query param binding on unmount", () => {
      const props = getProps({ queryParamKey: "my_datetime" })
      const unregisterSpy = vi.spyOn(
        props.widgetMgr,
        "unregisterQueryParamBinding"
      )

      const { unmount } = render(<DateTimeInput {...props} />)

      unregisterSpy.mockClear()
      unmount()

      expect(props.widgetMgr.unregisterQueryParamBinding).toHaveBeenCalledWith(
        props.element.id
      )
    })

    it("does not register query param binding when queryParamKey is not set", () => {
      const props = getProps()
      vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

      render(<DateTimeInput {...props} />)

      expect(props.widgetMgr.registerQueryParamBinding).not.toHaveBeenCalled()
    })

    it("registers with clearable=true when default is empty", () => {
      const props = getProps({ queryParamKey: "my_datetime", default: [] })
      vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

      render(<DateTimeInput {...props} />)

      expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
        props.element.id,
        "my_datetime",
        "string_array_value",
        null,
        true,
        undefined
      )
    })
  })

  describe("Widget manager integration", () => {
    it("uses fragmentId when provided", () => {
      const props = {
        ...getProps(),
        fragmentId: "test-fragment-id",
      }
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<DateTimeInput {...props} />)

      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        props.element.default,
        {
          formId: props.element.formId,
          fragmentId: "test-fragment-id",
          fromUser: false,
        }
      )
    })
  })

  describe("Help text and accessibility", () => {
    it("displays help tooltip icon when help text is provided", () => {
      const props = getProps({ help: "This is help text" })
      render(<DateTimeInput {...props} />)

      expect(screen.getByTestId("stTooltipHoverTarget")).toBeVisible()
    })

    it("sets aria-label from element label", () => {
      const props = getProps({ label: "Select Date and Time" })
      render(<DateTimeInput {...props} />)

      expect(screen.getByLabelText("Select Date and Time")).toBeVisible()
    })
  })

  describe("Form integration", () => {
    it("resets its value when form is cleared", async () => {
      const props = { ...getProps({ formId: "form" }), fragmentId: "fragment" }
      props.widgetMgr.setFormSubmitBehaviors("form", true)

      props.widgetMgr.setStringArrayValue(
        props.element.id,
        ["2026-02-01T10:15"],
        {
          formId: props.element.formId,
          fragmentId: props.fragmentId,
          fromUser: true,
        }
      )

      render(<DateTimeInput {...props} />)

      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")

      act(() => {
        props.widgetMgr.submitForm("form", props.fragmentId)
      })

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          props.element.default,
          {
            formId: props.element.formId,
            fragmentId: props.fragmentId,
            fromUser: true,
          }
        )
      })
    })
  })

  describe("Step configuration", () => {
    it("uses default step of 900 seconds when not specified", () => {
      const props = getProps({ step: undefined })
      render(<DateTimeInput {...props} />)
      expect(screen.getByTestId("stDateTimeInput")).toBeVisible()
    })

    it("renders with custom step value", () => {
      const props = getProps({ step: 1800 })
      render(<DateTimeInput {...props} />)
      expect(screen.getByTestId("stDateTimeInput")).toBeVisible()
    })

    it("renders with step of 60 seconds", () => {
      const props = getProps({ step: 60 })
      render(<DateTimeInput {...props} />)
      expect(screen.getByTestId("stDateTimeInput")).toBeVisible()
    })

    it("shows a seconds segment when step is not divisible by 60", () => {
      const props = getProps({
        default: ["2025-11-19T16:45:30"],
        step: 30,
      })
      render(<DateTimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      // year, month, day, hour, minute, second
      expect(segments).toHaveLength(6)
      expect(segments[5]).toHaveAttribute("aria-valuenow", "30")
    })

    it("snaps second ArrowUp to the next step boundary (step=30)", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45:00"],
        step: 30,
        min: "2025-11-01T00:00:00",
        max: "2025-11-30T23:59:59",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      const secondSegment = screen
        .getAllByRole("spinbutton")
        .find(s => s.getAttribute("data-type") === "second")
      await user.click(secondSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")
      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T16:45:30"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })
  })

  describe("Clearable behavior", () => {
    it("is clearable when default is empty and not disabled", () => {
      const props = getProps({ default: [] }, false)
      render(<DateTimeInput {...props} />)
      expect(screen.getByTestId("stDateTimeInput")).toBeVisible()
    })

    it("is not clearable when disabled even with empty default", () => {
      const props = getProps({ default: [] }, true)
      render(<DateTimeInput {...props} />)
      expect(
        screen.queryByTestId("stDateTimeInputClearButton")
      ).not.toBeInTheDocument()
    })
  })

  describe("Segment format ordering", () => {
    it("displays segments in YYYY/MM/DD order for that format", () => {
      const props = getProps({
        default: ["2025-03-15T10:30"],
        format: "YYYY/MM/DD",
      })
      render(<DateTimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      expect(segments[0]).toHaveAttribute("data-type", "year")
      expect(segments[1]).toHaveAttribute("data-type", "month")
      expect(segments[2]).toHaveAttribute("data-type", "day")
      expect(segments[3]).toHaveAttribute("data-type", "hour")
      expect(segments[4]).toHaveAttribute("data-type", "minute")
    })

    it("displays segments in DD/MM/YYYY order for that format", () => {
      const props = getProps({
        default: ["2025-03-15T10:30"],
        format: "DD/MM/YYYY",
      })
      render(<DateTimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      expect(segments[0]).toHaveAttribute("data-type", "day")
      expect(segments[1]).toHaveAttribute("data-type", "month")
      expect(segments[2]).toHaveAttribute("data-type", "year")
      expect(segments[3]).toHaveAttribute("data-type", "hour")
      expect(segments[4]).toHaveAttribute("data-type", "minute")
    })
  })

  describe("Error tooltip display", () => {
    it("shows error during editing then reverts on blur when below min", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        min: "2025-01-01T00:00",
        max: "2025-12-31T23:59",
      })
      render(<DateTimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      const yearSegment = segments.find(
        s => s.getAttribute("data-type") === "year"
      )
      await user.click(yearSegment as HTMLElement)

      // ArrowDown decrements year below min — error shown during editing
      await user.keyboard("{ArrowDown}")
      await waitFor(() => {
        expect(screen.getByTestId("stDateTimeInputError")).toBeVisible()
      })
      expect(
        screen.getByTestId("stDateTimeInputFieldsScroller")
      ).not.toContainElement(screen.getByTestId("stDateTimeInputError"))

      // Blur reverts display to committed value and clears error
      await user.click(document.body)
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputError")
        ).not.toBeInTheDocument()
      })
      expect(yearSegment).toHaveTextContent("2025")
    })
  })

  describe("Focus from field wrapper", () => {
    it("focuses a segment when the field wrapper is pressed", async () => {
      const user = userEvent.setup()
      render(<DateTimeInput {...getProps()} />)
      expect(document.body).toHaveFocus()

      await user.click(screen.getByTestId("stDateTimeInputField"))

      expect(document.activeElement).toHaveAttribute("role", "spinbutton")
    })

    it("does not focus a segment when the disabled field is pressed", async () => {
      const user = userEvent.setup()
      render(<DateTimeInput {...getProps({}, true)} />)

      await user.click(screen.getByTestId("stDateTimeInputField"))

      expect(document.activeElement).not.toHaveAttribute("role", "spinbutton")
    })
  })

  describe("Copy handling", () => {
    it("copies the datetime in the widget format", () => {
      const props = getProps({
        default: ["2025-11-19T16:45"],
        format: "DD.MM.YYYY",
      })
      render(<DateTimeInput {...props} />)

      const copied = fireCopyEvent(screen.getAllByRole("spinbutton")[0])

      expect(copied.text).toBe("19.11.2025, 16:45")
      expect(copied.defaultPrevented).toBe(true)
    })

    it("includes seconds when the step is below one minute", () => {
      const props = getProps({
        default: ["2025-11-19T16:45:30"],
        step: 1,
      })
      render(<DateTimeInput {...props} />)

      expect(fireCopyEvent(screen.getAllByRole("spinbutton")[0]).text).toBe(
        "2025/11/19, 16:45:30"
      )
    })

    it("leaves the default copy alone when a segment is cleared", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      render(<DateTimeInput {...props} />)

      // Segments: year, month, day, hour, minute.
      const segments = screen.getAllByRole("spinbutton")
      await clearSegment(user, segments[4])
      const copied = fireCopyEvent(segments[0])

      expect(copied.text).toBeNull()
      expect(copied.defaultPrevented).toBe(false)
    })

    it("leaves the default copy alone when the field is empty", () => {
      const props = getProps({ default: [] })
      render(<DateTimeInput {...props} />)

      const copied = fireCopyEvent(screen.getAllByRole("spinbutton")[0])

      expect(copied.text).toBeNull()
      expect(copied.defaultPrevented).toBe(false)
    })
  })

  describe("Paste handling", () => {
    it("pasting a full ISO datetime string updates the value", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])

      await user.paste("2025-06-15T09:30")

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-06-15T09:30"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("paste is ignored when widget is disabled", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] }, true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      const field = screen.getByTestId("stDateTimeInputField")
      await user.click(field)
      await user.paste("2025-06-15T09:30")

      expect(spy).not.toHaveBeenCalled()
    })

    it("ignores a paste into a focused segment once the widget is disabled", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      const { rerender } = render(<DateTimeInput {...props} />)

      const [year, , , hour] = screen.getAllByRole("spinbutton")
      await user.click(year)
      rerender(<DateTimeInput {...props} disabled />)
      expect(year).toHaveFocus()
      spy.mockClear()

      await user.paste("2026-06-15T09:30")

      expect(spy).not.toHaveBeenCalled()
      expect(year).toHaveTextContent("2025")
      expect(hour).toHaveTextContent("16")
    })

    it("pasting an invalid datetime is rejected", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])

      await user.paste("not-a-datetime")

      expect(spy).not.toHaveBeenCalled()
    })

    it("commits a rejected out-of-range paste on blur once the range allows it", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        min: "2025-11-01T00:00",
        max: "2025-11-30T23:59",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      const { rerender } = render(<DateTimeInput {...props} />)
      spy.mockClear()

      await user.click(screen.getAllByRole("spinbutton")[0])
      await user.paste("2025-12-20T08:30")

      expect(screen.getByTestId("stDateTimeInputError")).toBeVisible()
      expect(spy).not.toHaveBeenCalled()

      // The app widens the range while the pasted value is still on screen.
      rerender(
        <DateTimeInput
          {...props}
          element={DateTimeInputProto.create({
            ...props.element,
            max: "2025-12-31T23:59",
          })}
        />
      )
      await user.click(document.body)

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-12-20T08:30"],
          expect.anything()
        )
      })
    })
  })

  describe("Step-aware arrow key behavior", () => {
    it("snaps minute ArrowUp to next step boundary (step=900, 15-min)", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:00"],
        step: 900,
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      const segments = screen.getAllByRole("spinbutton")
      const minuteSegment = segments.find(
        s => s.getAttribute("data-type") === "minute"
      )
      await user.click(minuteSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")

      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T16:15"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("snaps minute ArrowDown to previous step boundary (step=900, 15-min)", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:30"],
        step: 900,
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      const segments = screen.getAllByRole("spinbutton")
      const minuteSegment = segments.find(
        s => s.getAttribute("data-type") === "minute"
      )
      await user.click(minuteSegment as HTMLElement)
      await user.keyboard("{ArrowDown}")

      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T16:15"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("snaps hour ArrowUp to next step boundary when step is multiple of hours (step=7200)", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T14:00"],
        step: 7200,
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      const segments = screen.getAllByRole("spinbutton")
      const hourSegment = segments.find(
        s => s.getAttribute("data-type") === "hour"
      )
      await user.click(hourSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")

      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T16:00"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })
  })

  describe("Arrow keys on a time segment without a date", () => {
    it.each(["field", "popover"])(
      "changes the %s minute by one instead of snapping to the step",
      async location => {
        const user = userEvent.setup()
        const props = getProps({ default: [], step: 900 })
        const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
        render(<DateTimeInput {...props} />)
        spy.mockClear()

        const field = screen.getByTestId("stDateTimeInputField")
        await user.click(within(field).getAllByRole("spinbutton")[0])
        const container =
          location === "field"
            ? field
            : await screen.findByTestId("stDateTimeInputPopoverTime")
        const minute = within(container).getByRole("spinbutton", {
          name: /minute/i,
        })
        await user.click(minute)
        await user.keyboard("20")
        expect(minute).toHaveTextContent("20")

        await user.keyboard("{ArrowUp}")
        expect(minute).toHaveTextContent("21")
        await user.keyboard("{ArrowDown}{ArrowDown}")
        expect(minute).toHaveTextContent("19")
        expect(spy).not.toHaveBeenCalled()
      }
    )
  })

  describe("Enter key behavior", () => {
    it("commits value immediately when Enter is pressed", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:00"],
        step: 900,
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      const segments = screen.getAllByRole("spinbutton")
      const minuteSegment = segments.find(
        s => s.getAttribute("data-type") === "minute"
      )
      await user.click(minuteSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")
      await user.keyboard("{Enter}")

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T16:15"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("does not commit partially typed state on Enter", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        value: ["2025-11-19T16:45"],
        setValue: true,
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      // Clear a single segment to create partial state
      const segments = screen.getAllByRole("spinbutton")
      const yearSegment = segments.find(
        s => s.getAttribute("data-type") === "year"
      )
      await user.click(yearSegment as HTMLElement)
      await user.keyboard("{Backspace}")

      await user.keyboard("{Enter}")

      // Should NOT commit since we're in a partially-typed state
      expect(spy).not.toHaveBeenCalled()
    })
  })

  describe("Blur commit behavior", () => {
    it("does not commit on blur when value is unchanged", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      // Focus without changing
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])

      // Blur
      await user.click(document.body)

      // Should not have committed since value didn't change
      expect(spy).not.toHaveBeenCalled()
    })

    it("commits pending value on blur when inside a form (race fix)", async () => {
      const user = userEvent.setup()
      const props = {
        ...getProps({
          default: ["2025-11-19T16:45"],
          formId: "form",
        }),
        fragmentId: "fragment",
      }
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      const segments = screen.getAllByRole("spinbutton")
      const hourSegment = segments.find(
        s => s.getAttribute("data-type") === "hour"
      )
      await user.click(hourSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")

      // Blur (simulates focus moving to submit button)
      await user.click(document.body)

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T17:45"],
          {
            formId: props.element.formId,
            fragmentId: "fragment",
            fromUser: true,
          }
        )
      })
    })

    it("does not commit placeholder state on blur in a form (partially typed)", async () => {
      const user = userEvent.setup()
      const props = {
        ...getProps({
          default: ["2025-11-19T16:45"],
          value: ["2025-11-19T16:45"],
          setValue: true,
          formId: "form",
        }),
        fragmentId: "fragment",
      }
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      // Clear one segment to get partial state
      const segments = screen.getAllByRole("spinbutton")
      const yearSegment = segments.find(
        s => s.getAttribute("data-type") === "year"
      )
      await user.click(yearSegment as HTMLElement)
      await user.keyboard("{Backspace}")

      // Blur
      await user.click(document.body)

      // Should not commit partial state
      expect(spy).not.toHaveBeenCalled()
    })

    it("non-clearable widget reverts to committed value on blur after clearing all segments", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        value: ["2025-11-19T16:45"],
        setValue: true,
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      // Clear all segments (React Aria needs one Backspace per digit)
      const segments = screen.getAllByRole("spinbutton")
      for (const segment of segments) {
        await clearSegment(user, segment)
      }

      // Tab past the calendar button to leave the field (closes popover + blur)
      await user.tab()
      await user.tab()

      // Close-commit reverts display locally; no setStringArrayValue fires
      expect(spy).not.toHaveBeenCalled()
    })

    it("commits cleared value via clear button for clearable widget", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        value: ["2025-06-15T10:00"],
        setValue: true,
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      // Use the clear button — same commit path as manual segment clear + blur
      const clearButton = screen.getByTestId("stDateTimeInputClearButton")
      await user.click(clearButton)

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(props.element.id, [], {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: true,
        })
      })
    })
  })

  describe("Form submit on Enter", () => {
    it("calls submitForm on Enter when enter_to_submit is enabled and value is valid", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        formId: "form",
      })
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
      vi.spyOn(props.widgetMgr, "submitForm").mockImplementation(() => true)
      render(<DateTimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      const hourSegment = segments.find(
        s => s.getAttribute("data-type") === "hour"
      )
      await user.click(hourSegment as HTMLElement)
      // Change value so it's different from committed
      await user.keyboard("{ArrowUp}")
      await user.keyboard("{Enter}")

      expect(props.widgetMgr.submitForm).toHaveBeenCalledTimes(1)
      expect(props.widgetMgr.submitForm).toHaveBeenCalledWith(
        "form",
        undefined
      )
    })

    it("does NOT call submitForm on Enter when enter_to_submit is disabled", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        formId: "form",
      })
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(
        false
      )
      vi.spyOn(props.widgetMgr, "submitForm")
      render(<DateTimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      const hourSegment = segments.find(
        s => s.getAttribute("data-type") === "hour"
      )
      await user.click(hourSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")
      await user.keyboard("{Enter}")

      expect(props.widgetMgr.submitForm).not.toHaveBeenCalled()
    })

    it("does NOT call submitForm on Enter when a validation error is showing", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        min: "2025-11-19T00:00",
        max: "2025-11-19T18:00",
        formId: "form",
      })
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
      vi.spyOn(props.widgetMgr, "submitForm")
      render(<DateTimeInput {...props} />)

      // Push the hour above max to trigger a validation error
      const segments = screen.getAllByRole("spinbutton")
      const hourSegment = segments.find(
        s => s.getAttribute("data-type") === "hour"
      )
      await user.click(hourSegment as HTMLElement)
      // Increase hour from 16 past 18 (max) — 3 presses to reach 19
      await user.keyboard("{ArrowUp}")
      await user.keyboard("{ArrowUp}")
      await user.keyboard("{ArrowUp}")

      // Verify error is showing
      await waitFor(() => {
        expect(screen.getByTestId("stDateTimeInputError")).toBeVisible()
      })

      await user.keyboard("{Enter}")

      expect(props.widgetMgr.submitForm).not.toHaveBeenCalled()
    })

    it("calls submitForm on Enter once an out-of-range value is back in range", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        min: "2025-11-19T00:00",
        max: "2025-11-19T18:00",
        formId: "form",
      })
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
      vi.spyOn(props.widgetMgr, "submitForm").mockImplementation(() => true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      const hourSegment = screen
        .getAllByRole("spinbutton")
        .find(s => s.getAttribute("data-type") === "hour") as HTMLElement
      await user.click(hourSegment)
      // 19:45 is past the 18:00 max.
      await user.keyboard("{ArrowUp}{ArrowUp}{ArrowUp}")
      await waitFor(() => {
        expect(screen.getByTestId("stDateTimeInputError")).toBeVisible()
      })

      // 17:45 is in range again, so the range error clears and Enter both
      // commits and submits.
      await user.keyboard("{ArrowDown}{ArrowDown}")
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputError")
        ).not.toBeInTheDocument()
      })
      await user.keyboard("{Enter}")

      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T17:45"],
        { formId: "form", fragmentId: undefined, fromUser: true }
      )
      expect(props.widgetMgr.submitForm).toHaveBeenCalledTimes(1)
    })

    it("synchronous form write fires on outside-click from active calendar (race guard)", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        formId: "form",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">Submit</button>
        </div>
      )
      spy.mockClear()

      // Edit a segment value
      const segments = screen.getAllByRole("spinbutton")
      const hourSegment = segments.find(
        s => s.getAttribute("data-type") === "hour"
      )
      await user.click(hourSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")

      // Enter active calendar mode (focus moves into grid)
      await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

      await waitFor(() => {
        const calendar = screen.getByTestId("stDateTimeInputCalendar")
        expect(calendar).toHaveAttribute("role", "dialog")
      })

      // Click outside (simulates clicking Submit button) — the form write must fire synchronously
      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T17:45"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("sync form write lands before click fires on dismiss-target (form race guard)", async () => {
      const user = userEvent.setup()
      const props = {
        ...getProps({
          default: ["2025-11-19T16:45"],
          formId: "form",
        }),
        fragmentId: "fragment",
      }
      props.widgetMgr.setFormSubmitBehaviors("form", true)

      // Record the order of WM writes vs submit-button click
      const callLog: string[] = []
      const wmSpy = vi
        .spyOn(props.widgetMgr, "setStringArrayValue")
        .mockImplementation((_el, value) => {
          callLog.push(`wmWrite:${JSON.stringify(value)}`)
        })

      render(
        <div>
          <DateTimeInput {...props} />
          <button
            data-testid="submit"
            onClick={() => callLog.push("submitClick")}
          >
            Submit
          </button>
        </div>
      )
      wmSpy.mockClear()
      callLog.length = 0

      // Edit a value so pending differs from committed
      const segments = screen.getAllByRole("spinbutton")
      const hourSegment = segments.find(
        s => s.getAttribute("data-type") === "hour"
      )
      await user.click(hourSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")
      wmSpy.mockClear()
      callLog.length = 0

      // Popover should be open
      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()

      // Click Submit button — pointerdown fires dismiss, click fires submit
      await user.click(screen.getByTestId("submit"))

      // The sync form write MUST appear before the click handler
      const writeIdx = callLog.findIndex(e =>
        e.includes('["2025-11-19T17:45"]')
      )
      const clickIdx = callLog.indexOf("submitClick")
      expect(writeIdx).toBeGreaterThanOrEqual(0)
      expect(clickIdx).toBeGreaterThanOrEqual(0)
      expect(writeIdx).toBeLessThan(clickIdx)

      wmSpy.mockRestore()
    })
  })

  describe("Dedup guard prevents redundant commits on dismissal", () => {
    it("outside-click triggers one commit (sync form write + async effect) in form mode", async () => {
      const user = userEvent.setup()
      const props = {
        ...getProps({
          default: ["2025-11-19T16:45"],
          formId: "form",
        }),
        fragmentId: "fragment",
      }
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">Outside</button>
        </div>
      )
      spy.mockClear()

      // Edit a value so pending differs from committed
      const segments = screen.getAllByRole("spinbutton")
      const hourSegment = segments.find(
        s => s.getAttribute("data-type") === "hour"
      )
      await user.click(hourSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")

      // Popover should be open
      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()

      // Click outside to dismiss — this triggers overlay onClose + blur
      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T17:45"],
          {
            formId: props.element.formId,
            fragmentId: "fragment",
            fromUser: true,
          }
        )
      })

      // One commit = 2 WM writes (sync form write + async effect).
      // A duplicate commit (onClose + blur both firing) would produce 4.
      const matchingCalls = spy.mock.calls.filter(
        call =>
          JSON.stringify(call[1]) === JSON.stringify(["2025-11-19T17:45"])
      )
      expect(matchingCalls).toHaveLength(2)
    })

    it("Tab-away from last segment triggers one commit in form mode", async () => {
      const user = userEvent.setup()
      const props = {
        ...getProps({
          default: ["2025-11-19T16:45"],
          formId: "form",
        }),
        fragmentId: "fragment",
      }
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">Outside</button>
        </div>
      )
      spy.mockClear()

      // Edit a value
      const segments = screen.getAllByRole("spinbutton")
      const minuteSegment = segments.find(
        s => s.getAttribute("data-type") === "minute"
      )
      await user.click(minuteSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")

      // Popover should be open
      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()

      // Tab past the calendar button — this closes popover + triggers blur
      await user.tab()
      await user.tab()

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T17:00"],
          {
            formId: props.element.formId,
            fragmentId: "fragment",
            fromUser: true,
          }
        )
      })

      // One commit = 2 WM writes (sync form write + async effect)
      const matchingCalls = spy.mock.calls.filter(
        call =>
          JSON.stringify(call[1]) === JSON.stringify(["2025-11-19T17:00"])
      )
      expect(matchingCalls).toHaveLength(2)
    })

    it("Escape triggers one commit in form mode", async () => {
      const user = userEvent.setup()
      const props = {
        ...getProps({
          default: ["2025-11-19T16:45"],
          formId: "form",
        }),
        fragmentId: "fragment",
      }
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      // Edit a value
      const segments = screen.getAllByRole("spinbutton")
      const hourSegment = segments.find(
        s => s.getAttribute("data-type") === "hour"
      )
      await user.click(hourSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")

      // Popover should be open
      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()

      // Escape to dismiss
      await user.keyboard("{Escape}")

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T17:45"],
          {
            formId: props.element.formId,
            fragmentId: "fragment",
            fromUser: true,
          }
        )
      })

      // One commit = 2 WM writes (sync form write + async effect)
      const matchingCalls = spy.mock.calls.filter(
        call =>
          JSON.stringify(call[1]) === JSON.stringify(["2025-11-19T17:45"])
      )
      expect(matchingCalls).toHaveLength(2)
    })

    it("outside-click from popover TimeField triggers one commit in form mode", async () => {
      const user = userEvent.setup()
      const props = {
        ...getProps({
          default: ["2025-11-19T16:45"],
          formId: "form",
        }),
        fragmentId: "fragment",
      }
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">Outside</button>
        </div>
      )
      spy.mockClear()

      // Open popover and navigate to the TimeField
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      // Click into popover TimeField and edit time
      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      const popoverMinute = timeRow.querySelectorAll('[role="spinbutton"]')[1]
      await user.click(popoverMinute)
      await user.keyboard("{ArrowUp}")

      // Click outside to dismiss
      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T17:00"],
          {
            formId: props.element.formId,
            fragmentId: "fragment",
            fromUser: true,
          }
        )
      })

      // One commit = 2 WM writes (sync form write + async effect)
      const matchingCalls = spy.mock.calls.filter(
        call =>
          JSON.stringify(call[1]) === JSON.stringify(["2025-11-19T17:00"])
      )
      expect(matchingCalls).toHaveLength(2)
    })

    it("outside-click commits exactly once in non-form mode (no double onChange)", async () => {
      const user = userEvent.setup()
      const props = {
        ...getProps({
          default: ["2025-11-19T16:45"],
        }),
        fragmentId: "fragment",
      }
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">Outside</button>
        </div>
      )
      spy.mockClear()

      // Edit a value so pending differs from committed
      const segments = screen.getAllByRole("spinbutton")
      const hourSegment = segments.find(
        s => s.getAttribute("data-type") === "hour"
      )
      await user.click(hourSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")

      // Popover should be open
      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()

      // Click outside to dismiss — this triggers overlay onClose + blur
      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T17:45"],
          {
            formId: props.element.formId,
            fragmentId: "fragment",
            fromUser: true,
          }
        )
      })

      // The critical assertion: exactly ONE write, not two
      const matchingCalls = spy.mock.calls.filter(
        call =>
          JSON.stringify(call[1]) === JSON.stringify(["2025-11-19T17:45"])
      )
      expect(matchingCalls).toHaveLength(1)
    })

    it("Escape does not block subsequent Tab-away commit (no leaked ref)", async () => {
      const user = userEvent.setup()
      const props = {
        ...getProps({
          default: ["2025-11-19T16:45"],
          formId: "form",
        }),
        fragmentId: "fragment",
      }
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">Outside</button>
        </div>
      )

      // Open popover, edit hour, then Escape to dismiss (commits 17:45)
      const segments = screen.getAllByRole("spinbutton")
      const hourSegment = segments.find(
        s => s.getAttribute("data-type") === "hour"
      )
      await user.click(hourSegment as HTMLElement)
      await user.keyboard("{ArrowUp}")
      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()
      await user.keyboard("{Escape}")

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T17:45"],
          {
            formId: props.element.formId,
            fragmentId: "fragment",
            fromUser: true,
          }
        )
      })

      spy.mockClear()

      // After Escape, focus is restored to the last segment (minute).
      // Edit again via ArrowUp (step-snap 17:45 → 18:00) without reopening.
      await user.keyboard("{ArrowUp}")
      // Tab past the calendar button — must still commit the new value.
      await user.tab()
      await user.tab()

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T18:00"],
          {
            formId: props.element.formId,
            fragmentId: "fragment",
            fromUser: true,
          }
        )
      })
    })
  })

  describe("Boundary time on calendar selection", () => {
    it("preserves time when selecting a non-boundary date", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T14:30"],
        min: "2025-11-01T09:00",
        max: "2025-11-30T17:00",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      // Open calendar
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()

      // Click a non-boundary date (Nov 15 — time should be preserved as-is)
      const day15 = screen.getByRole("button", { name: /15/ })
      await user.click(day15)

      // Close the popover
      await user.click(screen.getByTestId("outside"))

      // Time 14:30 should be preserved since Nov 15 is not a boundary date
      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-15T14:30"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("reverts when selecting boundary date makes time out of max bounds", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-01T22:00"],
        min: "2025-11-19T09:00",
        max: "2025-11-30T17:00",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      // Open calendar
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()

      // Click the max boundary date (Nov 30)
      const day30 = screen.getByRole("button", { name: /November 30/ })
      await user.click(day30)

      // Live validation: error shows immediately after boundary pick
      await waitFor(() => {
        expect(screen.getByTestId("stDateTimeInputError")).toBeVisible()
      })

      // Close the popover — 22:00 on Nov 30 exceeds max (17:00), so display reverts
      await user.click(screen.getByTestId("outside"))

      // Should NOT commit (out of bounds → revert)
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(spy).not.toHaveBeenCalled()
    })

    it("reverts when selecting boundary date makes time below min bounds", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-25T07:00"],
        min: "2025-11-19T09:00",
        max: "2025-11-30T17:00",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      // Open calendar
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()

      // Click the min boundary date (Nov 19)
      const day19 = screen.getByRole("button", { name: /November 19/ })
      await user.click(day19)

      // Live validation: error shows immediately after boundary pick
      await waitFor(() => {
        expect(screen.getByTestId("stDateTimeInputError")).toBeVisible()
      })

      // Close the popover — 07:00 on Nov 19 is below min (09:00), so display reverts
      await user.click(screen.getByTestId("outside"))

      // Should NOT commit (out of bounds → revert)
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(spy).not.toHaveBeenCalled()
    })
  })

  describe("Out-of-bounds revert on close", () => {
    it("reverts display and clears error when year is decremented below min and Escape is pressed", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-03-15T10:30"],
        min: "2025-01-01T00:00",
        max: "2025-12-31T23:59",
      })
      render(<DateTimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      const yearSegment = segments.find(
        s => s.getAttribute("data-type") === "year"
      )
      await user.click(yearSegment as HTMLElement)
      await screen.findByTestId("stDateTimeInputCalendar")

      // Decrement year below min (2025 → 2024)
      await user.keyboard("{ArrowDown}")

      // Escape closes and reverts
      await user.keyboard("{Escape}")

      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputError")
        ).not.toBeInTheDocument()
      })
      expect(yearSegment).toHaveTextContent("2025")
    })

    it("reverts display when incomplete year digits are entered and user clicks outside", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        min: "2020-01-01T00:00",
        max: "2030-12-31T23:59",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      const segments = screen.getAllByRole("spinbutton")
      const yearSegment = segments.find(
        s => s.getAttribute("data-type") === "year"
      )
      await user.click(yearSegment as HTMLElement)
      await screen.findByTestId("stDateTimeInputCalendar")

      // Type incomplete year (3 digits → year=202 which is below min)
      await user.tripleClick(yearSegment as HTMLElement)
      await user.keyboard("202")

      // Click outside to close
      await user.click(document.body)

      // Display reverts, no error, no commit
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputError")
        ).not.toBeInTheDocument()
      })
      expect(yearSegment).toHaveTextContent("2025")
      expect(spy).not.toHaveBeenCalled()
    })

    it("does not revert valid edits on close", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        min: "2020-01-01T00:00",
        max: "2030-12-31T23:59",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      const segments = screen.getAllByRole("spinbutton")
      const yearSegment = segments.find(
        s => s.getAttribute("data-type") === "year"
      )
      await user.click(yearSegment as HTMLElement)
      await screen.findByTestId("stDateTimeInputCalendar")

      // ArrowUp year to valid 2026
      await user.keyboard("{ArrowUp}")

      // Click outside to close — should commit, not revert
      await user.click(document.body)

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2026-11-19T16:45"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
      expect(
        screen.queryByTestId("stDateTimeInputError")
      ).not.toBeInTheDocument()
    })
  })

  describe("Calendar button ARIA", () => {
    it("puts popup ARIA on the calendar button, not the field wrapper", () => {
      render(
        <DateTimeInput {...getProps({ default: ["2025-11-19T16:45"] })} />
      )
      const field = screen.getByTestId("stDateTimeInputField")
      expect(field).not.toHaveAttribute("aria-expanded")
      expect(field).not.toHaveAttribute("aria-haspopup")
      expect(field).not.toHaveAttribute("aria-controls")
      expect(field).toHaveAttribute("aria-keyshortcuts", "Alt+ArrowDown")

      const calendarButton = screen.getByTestId(
        "stDateTimeInputCalendarButton"
      )
      expect(calendarButton).toHaveAttribute(
        "aria-label",
        "Choose date and time"
      )
      expect(calendarButton).toHaveAttribute("aria-haspopup", "dialog")
      expect(calendarButton).toHaveAttribute("aria-expanded", "false")
      expect(calendarButton).not.toHaveAttribute("aria-controls")
      expect(calendarButton).not.toHaveAttribute("tabIndex", "-1")
    })

    it("calendar button opens active calendar and toggles aria-expanded", async () => {
      const user = userEvent.setup()
      render(
        <DateTimeInput {...getProps({ default: ["2025-11-19T16:45"] })} />
      )

      const calendarButton = screen.getByTestId(
        "stDateTimeInputCalendarButton"
      )
      await user.click(calendarButton)

      const calendar = await screen.findByTestId("stDateTimeInputCalendar")
      expect(calendar).toHaveAttribute("role", "dialog")
      expect(calendarButton).toHaveAttribute("aria-expanded", "true")
      expect(calendarButton).toHaveAttribute("aria-controls")

      await user.click(calendarButton)
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(calendarButton).toHaveAttribute("aria-expanded", "false")
      expect(calendarButton).not.toHaveAttribute("aria-controls")
    })

    it("Enter on the calendar button toggles the active dialog", async () => {
      const user = userEvent.setup()
      render(
        <DateTimeInput {...getProps({ default: ["2025-11-19T16:45"] })} />
      )

      const calendarButton = screen.getByTestId(
        "stDateTimeInputCalendarButton"
      )
      act(() => {
        calendarButton.focus()
      })
      await user.keyboard("{Enter}")

      await waitFor(() => {
        expect(screen.getByTestId("stDateTimeInputCalendar")).toHaveAttribute(
          "role",
          "dialog"
        )
      })
      expect(calendarButton).toHaveAttribute("aria-expanded", "true")

      // Active mode moves focus into the grid; return to the button to close.
      act(() => {
        calendarButton.focus()
      })
      await user.keyboard("{Enter}")
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(calendarButton).toHaveAttribute("aria-expanded", "false")
    })

    it("Enter on the calendar button does not submit a form", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        formId: "form",
      })
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
      vi.spyOn(props.widgetMgr, "submitForm")
      render(<DateTimeInput {...props} />)

      const calendarButton = screen.getByTestId(
        "stDateTimeInputCalendarButton"
      )
      act(() => {
        calendarButton.focus()
      })
      await user.keyboard("{Enter}")

      await waitFor(() => {
        expect(screen.getByTestId("stDateTimeInputCalendar")).toHaveAttribute(
          "role",
          "dialog"
        )
      })
      expect(props.widgetMgr.submitForm).not.toHaveBeenCalled()
    })

    it("Escape on the focused calendar button keeps focus on the toggle", async () => {
      const user = userEvent.setup()
      render(
        <DateTimeInput {...getProps({ default: ["2025-11-19T16:45"] })} />
      )

      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      const calendarButton = screen.getByTestId(
        "stDateTimeInputCalendarButton"
      )
      act(() => {
        calendarButton.focus()
      })
      await user.keyboard("{Escape}")
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(calendarButton).toHaveFocus()
    })

    it("focus leave closes; body blur commits; Safari pointerdown does not", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <>
          <button type="button" data-testid="outside">
            Outside
          </button>
          <DateTimeInput {...props} />
        </>
      )
      const field = screen.getByTestId("stDateTimeInputField")

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      act(() => {
        screen.getByTestId("outside").focus()
      })
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.keyboard("{ArrowUp}")
      spy.mockClear()
      fireEvent.blur(field, { relatedTarget: document.body })
      await waitFor(() => {
        expect(spy).toHaveBeenCalled()
      })
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })

      await user.click(screen.getAllByRole("spinbutton")[0])
      const calendar = await screen.findByTestId("stDateTimeInputCalendar")
      await user.keyboard("{ArrowUp}")
      spy.mockClear()
      const dayCell = within(calendar).getByRole("button", {
        name: /November 20/,
      })
      for (const relatedTarget of [null, document.body]) {
        /* eslint-disable testing-library/prefer-user-event */
        fireEvent.pointerDown(dayCell)
        fireEvent.blur(field, { relatedTarget })
        /* eslint-enable testing-library/prefer-user-event */
        expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()
        expect(spy).not.toHaveBeenCalled()
      }
    })
  })

  describe("Active calendar (Alt+ArrowDown)", () => {
    it("Alt+ArrowDown opens calendar in active mode with focus on grid cell", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      render(<DateTimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

      await waitFor(() => {
        const calendar = screen.getByTestId("stDateTimeInputCalendar")
        expect(calendar).toHaveAttribute("role", "dialog")
        // Focus should be inside the calendar grid
        const focused = document.activeElement
        expect(calendar.contains(focused)).toBe(true)
        expect(focused?.getAttribute("tabindex")).toBe("0")
      })
      expect(screen.getByTestId("stDateTimeInputCalendar")).toHaveAttribute(
        "aria-modal",
        "true"
      )
    })

    it("Escape from active calendar closes it and returns focus to the field", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      render(<DateTimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[1])
      await screen.findByTestId("stDateTimeInputCalendar")

      await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

      await waitFor(() => {
        const calendar = screen.getByTestId("stDateTimeInputCalendar")
        expect(calendar).toHaveAttribute("role", "dialog")
      })

      // Escape should close and return focus to the originating segment
      await user.keyboard("{Escape}")

      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(segments[1]).toHaveFocus()
    })

    it("Alt+ArrowDown opens calendar even when popover was previously closed", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      render(<DateTimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      // Close by tabbing through all segments, the calendar button, and out
      for (let i = 0; i < segments.length + 1; i++) {
        await user.tab()
      }
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })

      // Go back and use Alt+ArrowDown
      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

      await waitFor(() => {
        expect(screen.getByTestId("stDateTimeInputCalendar")).toHaveAttribute(
          "role",
          "dialog"
        )
      })
      expect(screen.getByTestId("stDateTimeInputCalendar")).toHaveAttribute(
        "aria-modal",
        "true"
      )
    })

    it("Alt+ArrowDown reopens the calendar in active mode after Escape closed it", async () => {
      const user = userEvent.setup()
      render(<DateTimeInput {...getProps()} />)

      const minute = screen.getAllByRole("spinbutton")[4]
      await user.click(minute)
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.keyboard("{Escape}")
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(minute).toHaveFocus()

      await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

      const calendar = await screen.findByTestId("stDateTimeInputCalendar")
      expect(calendar).toHaveAttribute("role", "dialog")
      await waitFor(() => {
        expect(
          within(calendar).getByRole("button", { name: /November 19, 2025/ })
        ).toHaveFocus()
      })
      // The shortcut opens the calendar without also stepping the minute.
      expect(minute).toHaveTextContent("45")
    })

    it("Shift+Tab cycles backward and wraps from the first control to the last", async () => {
      const user = userEvent.setup()
      render(<DateTimeInput {...getProps()} />)

      await user.click(screen.getAllByRole("spinbutton")[0])
      const calendar = await screen.findByTestId("stDateTimeInputCalendar")
      await user.keyboard("{Alt>}{ArrowDown}{/Alt}")
      await waitFor(() => {
        expect(
          within(calendar).getByRole("button", { name: /November 19, 2025/ })
        ).toHaveFocus()
      })
      const [popoverHour, popoverMinute] =
        within(calendar).getAllByRole("spinbutton")
      act(() => within(calendar).getByLabelText("Previous month").focus())

      await user.tab({ shift: true })
      expect(popoverMinute).toHaveFocus()
      await user.tab({ shift: true })
      expect(popoverHour).toHaveFocus()
      expect(calendar).toBeVisible()
    })
  })

  describe("Tab from the passive calendar", () => {
    it.each([
      ["Tab", false],
      ["Shift+Tab", true],
    ])(
      "%s commits the pending edit, closes the calendar, and returns to the field",
      async (_label, shift) => {
        const user = userEvent.setup()
        const props = getProps()
        const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
        render(<DateTimeInput {...props} />)
        spy.mockClear()

        const segments = screen.getAllByRole("spinbutton")
        await user.click(segments[3])
        await user.keyboard("{ArrowUp}")
        const calendar = await screen.findByTestId("stDateTimeInputCalendar")
        const nextMonth = within(calendar).getByLabelText("Next month")
        await user.click(nextMonth)
        expect(nextMonth).toHaveFocus()
        expect(calendar).not.toHaveAttribute("role", "dialog")
        expect(spy).not.toHaveBeenCalled()

        await user.tab({ shift })

        await waitFor(() => {
          expect(
            screen.queryByTestId("stDateTimeInputCalendar")
          ).not.toBeInTheDocument()
        })
        expect(segments[4]).toHaveFocus()
        expect(spy).toHaveBeenCalledExactlyOnceWith(
          props.element.id,
          ["2025-11-19T17:45"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      }
    )
  })

  describe("Popover TimeField", () => {
    it("restores the current time when single-digit popover time segments are cleared", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T05:04"] })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      const [popoverHour, popoverMinute] = within(
        await screen.findByTestId("stDateTimeInputPopoverTime")
      ).getAllByRole("spinbutton")
      // One Backspace empties a segment holding a single significant digit.
      await user.click(popoverHour)
      await user.keyboard("{Backspace}")
      expect(popoverHour).toHaveAttribute("data-placeholder", "true")
      await user.click(popoverMinute)
      await user.keyboard("{Backspace}")

      expect(popoverHour).toHaveTextContent("05")
      expect(popoverMinute).toHaveTextContent("04")

      await user.click(document.body)
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(segments[3]).toHaveTextContent("05")
      expect(segments[4]).toHaveTextContent("04")
      expect(spy).not.toHaveBeenCalled()
    })

    it("renders popover TimeField with correct time value", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      render(<DateTimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      expect(timeRow).toBeVisible()
      expect(timeRow).toHaveTextContent("Time")

      // TimeField should show the current time segments (16:45)
      const popoverSegments = timeRow.querySelectorAll('[role="spinbutton"]')
      expect(popoverSegments.length).toBe(2) // hour, minute
    })

    it("editing popover time updates inline segments", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        min: "2025-11-01T00:00",
        max: "2025-11-30T23:59",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      // Open calendar
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      // Find the popover time hour segment and change it
      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      const popoverHour = timeRow.querySelector(
        '[data-type="hour"]'
      ) as HTMLElement
      await user.click(popoverHour)
      await user.keyboard("{ArrowUp}")

      // Close popover to commit
      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T17:45"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("calendar selection keeps popover open for time editing", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:45"],
        min: "2025-11-01T00:00",
        max: "2025-11-30T23:59",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      // Open calendar
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      // The popover stays open after a date click. Wait until the calendar
      // cell is focused before editing the time, or the next key changes the
      // highlighted day instead of the hour.
      const day15 = screen.getByRole("button", { name: /15/ })
      await user.click(day15)
      const calendar = screen.getByTestId("stDateTimeInputCalendar")
      expect(calendar).toBeVisible()
      await waitFor(() => {
        expect(calendar.contains(document.activeElement)).toBe(true)
      })

      // Edit time in popover
      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      const popoverHour = timeRow.querySelector(
        '[data-type="hour"]'
      ) as HTMLElement
      await user.click(popoverHour)
      await user.keyboard("{ArrowUp}")

      // Close to commit combined value
      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-15T17:45"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("popover TimeField does not show when popover is closed", () => {
      const props = getProps({ default: ["2025-11-19T16:45"] })
      render(<DateTimeInput {...props} />)

      expect(
        screen.queryByTestId("stDateTimeInputPopoverTime")
      ).not.toBeInTheDocument()
    })

    it("popover TimeField applies step-snapping on ArrowUp/Down", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T16:00"],
        step: 900, // 15-min step
        min: "2025-11-01T00:00",
        max: "2025-11-30T23:59",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      // Open calendar
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      // ArrowUp on popover minute should snap by 15 (step=900)
      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      const popoverMinute = timeRow.querySelector(
        '[data-type="minute"]'
      ) as HTMLElement
      await user.click(popoverMinute)
      await user.keyboard("{ArrowUp}")

      // Close to commit — should snap from 16:00 to 16:15
      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T16:15"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("popover TimeField step-snapping with hour steps", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2025-11-19T10:00"],
        step: 10800, // 3-hour step
        min: "2025-11-01T00:00",
        max: "2025-11-30T23:59",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      // Open calendar
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      // ArrowUp on popover hour should snap by 3 (step=10800)
      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      const popoverHour = timeRow.querySelector(
        '[data-type="hour"]'
      ) as HTMLElement
      await user.click(popoverHour)
      await user.keyboard("{ArrowUp}")

      // Close to commit — should snap from 10:00 to 12:00
      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T12:00"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("Tab cycles between calendar and TimeField in active mode", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      render(<DateTimeInput {...props} />)

      // Enter active mode
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

      await waitFor(() => {
        const calendar = screen.getByTestId("stDateTimeInputCalendar")
        expect(calendar).toHaveAttribute("role", "dialog")
      })

      // Tab should eventually reach the TimeField segments
      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      const popoverSegments = timeRow.querySelectorAll('[role="spinbutton"]')

      // Tab multiple times to reach TimeField
      let reachedTimeField = false
      for (let i = 0; i < 15; i++) {
        await user.tab()
        if (
          popoverSegments[0] === document.activeElement ||
          popoverSegments[1] === document.activeElement
        ) {
          reachedTimeField = true
          break
        }
      }
      expect(reachedTimeField).toBe(true)
    })
  })

  describe("Time given before a date", () => {
    /** Pins the empty calendar to November 2025 so the `/November 19/` locator is
     * deterministic rather than dependent on today's date. The widget starts empty,
     * so its date segments stay placeholders. */
    const emptyProps = (): Props =>
      getProps({
        default: [],
        min: "2025-11-01T00:00",
        max: "2025-11-30T23:59",
        format: "YYYY/MM/DD",
      })

    /** Puts the widget in a form whose submit clears it. */
    const inAForm = (props: Props): void => {
      props.element.formId = "form"
      props.widgetMgr.setFormSubmitBehaviors("form", true)
    }

    /** Renders an empty widget alongside an outside target to dismiss into, with
     * the commit spy already cleared of anything the mount itself recorded. */
    const renderEmpty = (
      configure?: (props: Props) => void
    ): {
      user: ReturnType<typeof userEvent.setup>
      props: Props
      spy: MockInstance<WidgetStateManager["setStringArrayValue"]>
    } => {
      const user = userEvent.setup()
      const props = emptyProps()
      configure?.(props)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()
      return { user, props, spy }
    }

    /** Asserts the widget committed exactly `iso` to widget state. */
    const expectCommitted = async (
      spy: MockInstance<WidgetStateManager["setStringArrayValue"]>,
      props: Props,
      iso: string
    ): Promise<void> => {
      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(props.element.id, [iso], {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: true,
        })
      })
    }

    it("keeps a time typed inline when a date is then picked in the calendar", async () => {
      const { user, props, spy } = renderEmpty()

      // Type only the time; the date segments stay empty.
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[3])
      await user.keyboard("03")
      await user.keyboard("24")
      expect(segments[3]).toHaveTextContent("03")
      expect(segments[4]).toHaveTextContent("24")

      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(screen.getByRole("button", { name: /November 19/ }))
      await user.click(screen.getByTestId("outside"))

      await expectCommitted(spy, props, "2025-11-19T03:24")
      // The typed time must not be discarded in favour of midnight.
      expect(spy).not.toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T00:00"],
        expect.anything()
      )
    })

    // eslint-disable-next-line vitest/expect-expect -- asserts via expectCommitted
    it("keeps an hour typed inline without a minute", async () => {
      const { user, props, spy } = renderEmpty()

      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[3])
      await user.keyboard("07")

      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(screen.getByRole("button", { name: /November 19/ }))
      await user.click(screen.getByTestId("outside"))

      await expectCommitted(spy, props, "2025-11-19T07:00")
    })

    it("keeps the popover TimeField interactive while the widget is empty", async () => {
      const user = userEvent.setup()
      render(<DateTimeInput {...emptyProps()} />)

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      // Doubles as the guard for getTypedTimeFromDom's assumptions: exactly two
      // segments in the whole popover means no dayPeriod segment (hourCycle 24)
      // under the default minute-granular step, and that no other control there
      // reports an hour/minute the resolver could pick up by mistake.
      const popoverSegments = within(
        screen.getByTestId("stDateTimeInputCalendar")
      ).getAllByRole("spinbutton")
      expect(popoverSegments).toHaveLength(2)
      popoverSegments.forEach(seg => {
        expect(seg).not.toHaveAttribute("aria-disabled", "true")
      })
    })

    // eslint-disable-next-line vitest/expect-expect -- asserts via expectCommitted
    it("applies a time set in the popover when a date is picked afterwards", async () => {
      const { user, props, spy } = renderEmpty()

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      // Set the time in the popover before any date exists.
      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      const popoverHour = timeRow.querySelector<HTMLElement>(
        '[data-type="hour"]'
      ) as HTMLElement
      await user.click(popoverHour)
      await user.keyboard("09")
      await user.keyboard("45")

      await user.click(screen.getByRole("button", { name: /November 19/ }))
      await user.click(screen.getByTestId("outside"))

      await expectCommitted(spy, props, "2025-11-19T09:45")
    })

    it("does not commit a time on its own without a date", async () => {
      const { user, spy } = renderEmpty()

      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[3])
      await user.keyboard("03")
      await user.keyboard("24")
      await user.click(screen.getByTestId("outside"))

      // A time with no date is a partially typed field, which reverts.
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(spy).not.toHaveBeenCalled()
    })

    // eslint-disable-next-line vitest/expect-expect -- asserts via expectCommitted
    it("keeps a partial time set in the popover, without a minute", async () => {
      const { user, props, spy } = renderEmpty()

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")

      // Only the hour: TimeField withholds onChange until both its segments are
      // filled, so this never reaches handlePopoverTimeChange.
      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      await user.click(within(timeRow).getAllByRole("spinbutton")[0])
      await user.keyboard("09")

      await user.click(screen.getByRole("button", { name: /November 19/ }))
      await user.click(screen.getByTestId("outside"))

      await expectCommitted(spy, props, "2025-11-19T09:00")
    })

    it("prefers the time control the user focused most recently", async () => {
      const { user, props, spy } = renderEmpty()

      // Type inline first, then override in the popover. Both hold a time at
      // once and both are on screen, so the control focused most recently wins.
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[3])
      await user.keyboard("03")
      await user.keyboard("24")
      await screen.findByTestId("stDateTimeInputCalendar")

      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      const popoverSegments = within(timeRow).getAllByRole("spinbutton")
      await user.click(popoverSegments[0])
      await user.keyboard("09")
      await user.keyboard("45")

      await user.click(screen.getByRole("button", { name: /November 19/ }))
      await user.click(screen.getByTestId("outside"))

      await expectCommitted(spy, props, "2025-11-19T09:45")
      // The earlier inline time must not win just because it was typed first.
      expect(spy).not.toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T03:24"],
        expect.anything()
      )
    })

    it("forgets a pending popover time once the inline field supplies its own", async () => {
      const user = userEvent.setup()
      const props = emptyProps()
      render(<DateTimeInput {...props} />)

      // Set a popover time with no date, so it is held as pending.
      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      )
      await user.keyboard("0945")

      // Complete the inline field, which supersedes the pending time...
      const inlineField = screen.getByTestId("stDateTimeInputField")
      const inlineSegments = within(inlineField).getAllByRole("spinbutton")
      await user.click(inlineSegments[0])
      await user.keyboard("20251119")
      await user.keyboard("0300")

      // ...then empty it again. The superseded 09:45 must not come back, which
      // it would if the pending time had outlived the inline field's own value.
      for (const segment of within(inlineField).getAllByRole("spinbutton")) {
        await clearSegment(user, segment)
      }
      await screen.findByTestId("stDateTimeInputCalendar")
      expect(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      ).toHaveAttribute("data-placeholder", "true")
    })

    it("forgets a popover time the user clears again", async () => {
      const { user, props, spy } = renderEmpty()

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      const popoverSegments = within(timeRow).getAllByRole("spinbutton")
      await user.click(popoverSegments[0])
      await user.keyboard("0945")
      expect(popoverSegments[0]).toHaveTextContent("09")

      // Backspace both segments away. React Aria re-seeds the field from its
      // controlled value, so a retained pending time would reappear here.
      await clearSegment(user, popoverSegments[1])
      await clearSegment(user, popoverSegments[0])
      expect(popoverSegments[0]).toHaveAttribute("data-placeholder", "true")
      expect(popoverSegments[1]).toHaveAttribute("data-placeholder", "true")

      // Picking a date must not resurrect the cleared time.
      await user.click(screen.getByRole("button", { name: /November 19/ }))
      await user.click(screen.getByTestId("outside"))

      await expectCommitted(spy, props, "2025-11-19T00:00")
      expect(spy).not.toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T09:45"],
        expect.anything()
      )
    })

    it("forgets a dismissed popover time, on screen and on commit", async () => {
      const { user, props, spy } = renderEmpty()

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      const popoverSegments = within(
        screen.getByTestId("stDateTimeInputPopoverTime")
      ).getAllByRole("spinbutton")
      await user.click(popoverSegments[0])
      await user.keyboard("0945")
      expect(popoverSegments[0]).toHaveTextContent("09")

      // Dismissed with no date to attach the time to, so nothing commits.
      await user.click(screen.getByTestId("outside"))
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(spy).not.toHaveBeenCalled()

      // The next session starts empty rather than showing the discarded time...
      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      expect(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      ).toHaveAttribute("data-placeholder", "true")

      // ...and a date picked in that session must not resurrect it either,
      // where nothing on screen would explain the time.
      await user.click(screen.getByRole("button", { name: /November 19/ }))
      await user.click(screen.getByTestId("outside"))
      await expectCommitted(spy, props, "2025-11-19T00:00")
      expect(spy).not.toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T09:45"],
        expect.anything()
      )
    })

    // eslint-disable-next-line vitest/expect-expect -- asserts via expectCommitted
    it("completes a date typed inline with a time given in the popover", async () => {
      const { user, props, spy } = renderEmpty()

      // Time in the popover...
      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      )
      await user.keyboard("0945")

      // ...and only the date inline, so the field reports no value at all.
      const inlineField = screen.getByTestId("stDateTimeInputField")
      await user.click(within(inlineField).getAllByRole("spinbutton")[0])
      await user.keyboard("20251119")

      // Both halves are on screen, so dismissal must combine rather than
      // discard them.
      await user.click(screen.getByTestId("outside"))
      await expectCommitted(spy, props, "2025-11-19T09:45")
    })

    it("still reverts when one segment of an existing value is cleared", async () => {
      const user = userEvent.setup()
      // A committed value, in a form so an Enter submit would be observable.
      const props = getProps({
        default: ["2025-11-19T16:45"],
        min: "2025-11-01T00:00",
        max: "2025-11-30T23:59",
        format: "YYYY/MM/DD",
      })
      props.element.formId = "form"
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      const submitSpy = vi.spyOn(props.widgetMgr, "submitForm")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      // Clearing one segment leaves the date readable and the old time in state,
      // but this is an edit in progress rather than two halves to combine.
      const inlineField = screen.getByTestId("stDateTimeInputField")
      const minute = within(inlineField)
        .getAllByRole("spinbutton")
        .find(s => s.getAttribute("data-type") === "minute") as HTMLElement
      await clearSegment(user, minute)

      // Submitting here would send the old minute the user just deleted.
      await user.keyboard("{Enter}")
      expect(submitSpy).not.toHaveBeenCalled()

      await user.click(screen.getByTestId("outside"))
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      // Dismissal must not commit it either.
      expect(spy).not.toHaveBeenCalled()
    })

    it("shows the merged value in the field when committing inside a form", async () => {
      const { user } = renderEmpty(inAForm)

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      )
      await user.keyboard("0945")
      const inlineField = screen.getByTestId("stDateTimeInputField")
      await user.click(within(inlineField).getAllByRole("spinbutton")[0])
      await user.keyboard("20251119")
      await user.click(screen.getByTestId("outside"))

      // Nothing reruns inside a form, so the field must recover the committed
      // value from the local round-trip alone — not from a server response.
      await waitFor(() => {
        const minute = within(inlineField)
          .getAllByRole("spinbutton")
          .find(s => s.getAttribute("data-type") === "minute")
        expect(minute).not.toHaveAttribute("data-placeholder", "true")
      })
      expect(within(inlineField).getByText("45")).toBeVisible()
    })

    it("reverts a merged value that falls outside min/max", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        min: "2026-01-01T00:00",
        max: "2026-12-31T23:59",
        format: "YYYY/MM/DD",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <div>
          <DateTimeInput {...props} />
          <button data-testid="outside">outside</button>
        </div>
      )
      spy.mockClear()

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      )
      await user.keyboard("0945")

      // 2025 is before min, so the merged value must not reach widget state.
      const inlineField = screen.getByTestId("stDateTimeInputField")
      await user.click(within(inlineField).getAllByRole("spinbutton")[0])
      await user.keyboard("20251119")
      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(spy).not.toHaveBeenCalled()
    })

    it("keeps a popover time when Enter leaves the popover open", async () => {
      const { user, props, spy } = renderEmpty()

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      const popoverSegments = within(
        screen.getByTestId("stDateTimeInputPopoverTime")
      ).getAllByRole("spinbutton")
      await user.click(popoverSegments[0])
      await user.keyboard("0945")

      // Enter from the inline field commits without closing the popover, so the
      // time is still on screen and must not be forgotten out from under it.
      await user.click(
        within(screen.getByTestId("stDateTimeInputField")).getAllByRole(
          "spinbutton"
        )[0]
      )
      await user.keyboard("{Enter}")
      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()
      expect(popoverSegments[0]).toHaveTextContent("09")

      await user.click(screen.getByRole("button", { name: /November 19/ }))
      await user.click(screen.getByTestId("outside"))

      await expectCommitted(spy, props, "2025-11-19T09:45")
      expect(spy).not.toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T00:00"],
        expect.anything()
      )
    })

    it("completes the value when Tab leaves the field, not just on dismissal", async () => {
      const { user, props, spy } = renderEmpty()

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      )
      await user.keyboard("0945")

      const inlineField = screen.getByTestId("stDateTimeInputField")
      const inline = within(inlineField).getAllByRole("spinbutton")
      await user.click(inline[0])
      await user.keyboard("20251119")

      // Tab past the calendar button closes the popover, so the merge has to
      // happen while it is still mounted — otherwise its half is unreadable
      // and both halves are discarded.
      const lastInline = inline.at(-1)
      if (!lastInline) {
        throw new Error("Expected a date-time segment")
      }
      await user.click(lastInline)
      await user.tab()
      await user.tab()

      await expectCommitted(spy, props, "2025-11-19T09:45")
      // Blur/rAF must not double-commit after the leave Tabs.
      expect(spy).toHaveBeenCalledTimes(1)
    })

    it("commits once when Safari Tab skips the calendar button (rAF leave)", async () => {
      const { user, props, spy } = renderEmpty()

      // Popover-only time must stay readable when the rAF leave closes.
      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      )
      await user.keyboard("0945")
      const inline = within(
        screen.getByTestId("stDateTimeInputField")
      ).getAllByRole("spinbutton")
      await user.click(inline[0])
      await user.keyboard("20251119")
      const lastInline = inline.at(-1)
      if (!lastInline) throw new Error("Expected a date-time segment")
      await user.click(lastInline)

      // keydown arms skip + rAF; outside focus delivers blur (do not also
      // fireEvent.blur — that clears skip and lets focus-blur commit early).
      /* eslint-disable testing-library/prefer-user-event */
      fireEvent.keyDown(lastInline, { key: "Tab" })
      /* eslint-enable testing-library/prefer-user-event */
      act(() => {
        screen.getByTestId("outside").focus()
      })
      await act(
        async () =>
          new Promise<void>(resolve => {
            requestAnimationFrame(() => {
              resolve()
            })
          })
      )

      await expectCommitted(spy, props, "2025-11-19T09:45")
      expect(spy).toHaveBeenCalledTimes(1)
      expect(
        screen.queryByTestId("stDateTimeInputCalendar")
      ).not.toBeInTheDocument()
    })

    it("prefers the popover time over an inline draft when both are on screen at dismissal", async () => {
      const { user, props, spy } = renderEmpty()

      // A complete date plus an hour inline, so the field still reports nothing
      // and holds an 03:00 draft of its own.
      const inlineField = screen.getByTestId("stDateTimeInputField")
      await user.click(within(inlineField).getAllByRole("spinbutton")[0])
      await user.keyboard("20251119")
      await user.keyboard("03")

      // Then a different, complete time in the popover — focused last, so it wins.
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      )
      await user.keyboard("0945")

      await user.click(screen.getByTestId("outside"))

      await expectCommitted(spy, props, "2025-11-19T09:45")
      // The inline draft must not win, and must not commit as a second value.
      expect(spy).not.toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T03:00"],
        expect.anything()
      )
      expect(spy).toHaveBeenCalledTimes(1)
    })

    it("commits a popover time when the calendar button closes an active dialog", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: ["2025-11-19T16:45"] })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      const calendarButton = screen.getByTestId(
        "stDateTimeInputCalendarButton"
      )
      await user.click(calendarButton)
      await waitFor(() => {
        expect(screen.getByTestId("stDateTimeInputCalendar")).toHaveAttribute(
          "role",
          "dialog"
        )
      })

      const popoverHour = screen
        .getByTestId("stDateTimeInputPopoverTime")
        .querySelector('[data-type="hour"]') as HTMLElement
      await user.click(popoverHour)
      await user.keyboard("{ArrowUp}")

      // Dismiss with the calendar button — commit while popover time is mounted.
      await user.click(calendarButton)

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-19T17:45"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("commits an inline date plus popover-only time when the calendar button closes", async () => {
      const { user, props, spy } = renderEmpty()

      const inlineField = screen.getByTestId("stDateTimeInputField")
      await user.click(within(inlineField).getAllByRole("spinbutton")[0])
      await user.keyboard("20251119")

      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      )
      await user.keyboard("0945")

      // Passive preview → calendar button enters active dialog; second click
      // closes and must commit the merged value.
      const calendarButton = screen.getByTestId(
        "stDateTimeInputCalendarButton"
      )
      await user.click(calendarButton)
      await waitFor(() => {
        expect(screen.getByTestId("stDateTimeInputCalendar")).toHaveAttribute(
          "role",
          "dialog"
        )
      })
      await user.click(calendarButton)

      await expectCommitted(spy, props, "2025-11-19T09:45")
    })

    it("commits the same value again after a form clear", async () => {
      const { user, props, spy } = renderEmpty(inAForm)

      const enterSameValue = async (): Promise<void> => {
        const field = screen.getByTestId("stDateTimeInputField")
        await user.click(within(field).getAllByRole("spinbutton")[0])
        await user.keyboard("20251119")
        await user.keyboard("1200")
        await user.click(screen.getByTestId("outside"))
        await waitFor(() => {
          expect(
            screen.queryByTestId("stDateTimeInputCalendar")
          ).not.toBeInTheDocument()
        })
      }

      await enterSameValue()
      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })
      spy.mockClear()

      // Re-entering the value that was just submitted has to reach widget state
      // again — the dedup memory must not outlive the clear.
      await enterSameValue()
      await expectCommitted(spy, props, "2025-11-19T12:00")
    })

    it("forgets an incomplete popover time across a form clear", async () => {
      const { user, props, spy } = renderEmpty(inAForm)

      // A complete value inline, which populates the popover time field...
      const inlineField = screen.getByTestId("stDateTimeInputField")
      await user.click(within(inlineField).getAllByRole("spinbutton")[0])
      await user.keyboard("20251119")
      await user.keyboard("1200")
      await screen.findByTestId("stDateTimeInputCalendar")

      // ...then clear one of its segments, which is neither cleared nor complete,
      // so React Aria reports nothing and `pendingTime` never learns about it.
      const popover = within(
        screen.getByTestId("stDateTimeInputPopoverTime")
      ).getAllByRole("spinbutton")
      await clearSegment(user, popover[1])
      expect(popover[0]).toHaveTextContent("12")

      // Enter keeps the popover mounted across the clear, so the leftover hour
      // must not survive to be merged into a date picked afterwards.
      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })
      spy.mockClear()

      await user.click(screen.getByRole("button", { name: /November 19/ }))
      await user.click(screen.getByTestId("outside"))

      await expectCommitted(spy, props, "2025-11-19T00:00")
      expect(spy).not.toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T12:00"],
        expect.anything()
      )
    })

    // eslint-disable-next-line vitest/expect-expect -- asserts via expectCommitted
    it("commits the same datetime again after Enter-submitting it", async () => {
      const user = userEvent.setup()
      const props = emptyProps()
      props.element.formId = "form"
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      // Mock only the gate — the real submitForm has to run so the clear fires.
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)

      const typeAndEnter = async (): Promise<void> => {
        const field = screen.getByTestId("stDateTimeInputField")
        await user.click(within(field).getAllByRole("spinbutton")[0])
        await user.keyboard("20251119")
        await user.keyboard("1200")
        await user.keyboard("{Enter}")
      }

      await typeAndEnter()
      spy.mockClear()

      // The clear ends the interaction, so re-entering the value just submitted
      // has to reach widget state again. Nothing else resets the dedup memory on
      // this path: the clear overwrites the pending value before `value` becomes
      // the datetime, and the popover stays open across an Enter submit.
      await typeAndEnter()

      await expectCommitted(spy, props, "2025-11-19T12:00")
    })

    // eslint-disable-next-line vitest/expect-expect -- asserts via expectCommitted
    it("merges a lone popover hour as the top of that hour", async () => {
      const { user, props, spy } = renderEmpty()

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      )
      await user.keyboard("09")

      const inlineField = screen.getByTestId("stDateTimeInputField")
      await user.click(within(inlineField).getAllByRole("spinbutton")[0])
      await user.keyboard("20251119")
      await user.click(screen.getByTestId("outside"))

      // A half-given time is still a time the user typed, so it commits with the
      // minute at zero — the same rule the calendar path uses. Only a time given
      // nowhere at all reverts.
      await expectCommitted(spy, props, "2025-11-19T09:00")
    })

    it("reverts a date typed inline when no time was given anywhere", async () => {
      const { user, spy } = renderEmpty()

      // A date with no time is still incomplete — midnight would be a guess.
      const inlineField = screen.getByTestId("stDateTimeInputField")
      await user.click(within(inlineField).getAllByRole("spinbutton")[0])
      await user.keyboard("20251119")
      await user.click(screen.getByTestId("outside"))

      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(spy).not.toHaveBeenCalled()
    })

    it("keeps an inline time that is still on screen after dismissal", async () => {
      const { user, props, spy } = renderEmpty()

      // Unlike the popover field, the inline segments do not unmount on
      // dismissal, so the time stays visible — and a later date pick commits it.
      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[3])
      await user.keyboard("0324")
      await user.click(screen.getByTestId("outside"))
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(segments[3]).toHaveTextContent("03")

      await user.click(segments[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(screen.getByRole("button", { name: /November 19/ }))
      await user.click(screen.getByTestId("outside"))

      await expectCommitted(spy, props, "2025-11-19T03:24")
    })
    it("forgets an inline time typed before a form clear", async () => {
      const { user, props, spy } = renderEmpty(inAForm)

      const inlineField = screen.getByTestId("stDateTimeInputField")
      await user.click(within(inlineField).getAllByRole("spinbutton")[3])
      await user.keyboard("0324")

      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })

      // clear_on_submit has to empty the segments too, not just the value —
      // otherwise the time stays on screen and a later date selection commits it.
      await waitFor(() => {
        const hour = within(inlineField)
          .getAllByRole("spinbutton")
          .find(s => s.getAttribute("data-type") === "hour")
        expect(hour).toHaveAttribute("data-placeholder", "true")
      })

      spy.mockClear()
      await user.click(within(inlineField).getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(screen.getByRole("button", { name: /November 19/ }))
      await user.click(screen.getByTestId("outside"))

      await expectCommitted(spy, props, "2025-11-19T00:00")
      expect(spy).not.toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T03:24"],
        expect.anything()
      )
    })

    it("keeps focus in the field after a form clear, with the calendar still open", async () => {
      const user = userEvent.setup()
      const props = emptyProps()
      props.element.formId = "form"
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      render(<DateTimeInput {...props} />)

      const inlineField = screen.getByTestId("stDateTimeInputField")
      const hour = within(inlineField)
        .getAllByRole("spinbutton")
        .find(s => s.getAttribute("data-type") === "hour") as HTMLElement
      await user.click(hour)
      await user.keyboard("0324")

      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })

      // Remounting the field to clear it must not cost the user their place —
      // Enter-to-submit leaves focus here.
      await waitFor(() => {
        const first = within(
          screen.getByTestId("stDateTimeInputField")
        ).getAllByRole("spinbutton")[0]
        expect(first).toHaveFocus()
      })
      expect(document.body).not.toHaveFocus()
      // The popover stays open across a form clear: focusing a segment is what
      // opens it, so the focus restore cannot close it.
      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()
    })

    it("drops a pending popover time when the form is reset", async () => {
      const { user, props, spy } = renderEmpty(inAForm)

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      const timeRow = screen.getByTestId("stDateTimeInputPopoverTime")
      const popoverSegments = within(timeRow).getAllByRole("spinbutton")
      await user.click(popoverSegments[0])
      await user.keyboard("09")
      await user.keyboard("45")

      // A form reset clears buffered edits, including the pending time.
      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })

      await user.click(screen.getAllByRole("spinbutton")[0])
      await screen.findByTestId("stDateTimeInputCalendar")
      expect(
        within(screen.getByTestId("stDateTimeInputPopoverTime")).getAllByRole(
          "spinbutton"
        )[0]
      ).toHaveAttribute("data-placeholder", "true")
      // A blank display could also mean it committed and was then reset, so pin
      // that the time never reached widget state.
      expect(spy).not.toHaveBeenCalledWith(
        props.element.id,
        expect.arrayContaining([expect.stringContaining("09:45")]),
        expect.anything()
      )
    })
  })
})

describe("on_change='ignore' mode", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  function renderWithRerunSpy(
    elementProps: Partial<DateTimeInputProto> = {}
  ): {
    user: ReturnType<typeof userEvent.setup>
    props: Props
    setStringArrayValueSpy: ReturnType<typeof vi.spyOn>
    sendRerunBackMsg: ReturnType<typeof vi.fn>
  } {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps(elementProps)
    props.widgetMgr = widgetMgr
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<DateTimeInput {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    return { user, props, setStringArrayValueSpy, sendRerunBackMsg }
  }

  const hourSegment = (): HTMLElement => {
    const segment = screen
      .getAllByRole("spinbutton")
      .find(s => s.getAttribute("data-type") === "hour")
    if (!segment) {
      throw new Error("hour segment not found")
    }
    return segment
  }

  it("passes triggerRerun: false when ignoreRerun is true", async () => {
    const { user, props, setStringArrayValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({ ignoreRerun: true })

    await user.click(hourSegment())
    await user.keyboard("{ArrowUp}")
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()

    await user.click(document.body)

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
        props.element.id,
        ["2025-11-19T17:45"],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: true,
          triggerRerun: false,
        }
      )
    })
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("does not pass triggerRerun when ignoreRerun is false", async () => {
    const { user, props, setStringArrayValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({ ignoreRerun: false })

    await user.click(hourSegment())
    await user.keyboard("{ArrowUp}")
    await user.click(document.body)

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
        props.element.id,
        ["2025-11-19T17:45"],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: true,
        }
      )
    })
    await flushScheduledRerun()
    expect(sendRerunBackMsg).toHaveBeenCalled()
  })

  it("does not change form batching when ignoreRerun is true", async () => {
    const { user, props, setStringArrayValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({ ignoreRerun: true, formId: "testForm" })

    await user.click(hourSegment())
    await user.keyboard("{ArrowUp}")
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    await user.keyboard("{Enter}")

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
        props.element.id,
        ["2025-11-19T17:45"],
        {
          formId: "testForm",
          fragmentId: undefined,
          fromUser: true,
          triggerRerun: false,
        }
      )
    })
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2025-11-19T17:45",
    ])
  })

  it("does not commit on keystroke outside a form when ignoreRerun is true", async () => {
    const { user, setStringArrayValueSpy } = renderWithRerunSpy({
      ignoreRerun: true,
    })

    await user.click(hourSegment())
    await user.keyboard("17")

    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false when a calendar date is selected and the popover closes", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps({
      ignoreRerun: true,
      default: ["2025-11-19T16:45"],
      min: "2025-11-01T00:00",
      max: "2025-11-30T23:59",
    })
    props.widgetMgr = widgetMgr
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(
      <div>
        <DateTimeInput {...props} />
        <button type="button" data-testid="outside">
          outside
        </button>
      </div>
    )
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await user.click(screen.getAllByRole("spinbutton")[0])
    expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()

    await user.click(screen.getByRole("button", { name: /15/ }))
    expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()

    await user.click(screen.getByTestId("outside"))

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-15T16:45"],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: true,
          triggerRerun: false,
        }
      )
    })
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false when clear is clicked", async () => {
    const { user, props, setStringArrayValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({
        ignoreRerun: true,
        default: [],
        value: ["2025-06-15T10:00"],
        setValue: true,
      })

    const clearButton = screen.getByTestId("stDateTimeInputClearButton")
    await user.click(clearButton)

    expect(setStringArrayValueSpy).toHaveBeenCalledWith(props.element.id, [], {
      formId: props.element.formId,
      fragmentId: undefined,
      fromUser: true,
      triggerRerun: false,
    })
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false when a datetime is pasted", async () => {
    const { user, props, setStringArrayValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({ ignoreRerun: true })

    await user.click(screen.getAllByRole("spinbutton")[0])
    await user.paste("2025-06-15T09:30")

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2025-06-15T09:30"],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: true,
          triggerRerun: false,
        }
      )
    })
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })
})

describe("required", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  /** An empty required widget whose calendar is pinned to November 2025. */
  const getRequiredEmptyProps = (
    elementProps: Partial<DateTimeInputProto> = {}
  ): Props =>
    getProps({
      default: [],
      required: true,
      min: "2025-11-01T00:00",
      max: "2025-11-30T23:59",
      ...elementProps,
    })

  const createFormWidgetMgr = (): {
    sendRerunBackMsg: ReturnType<typeof vi.fn>
    widgetMgr: WidgetStateManager
  } => {
    const sendRerunBackMsg = vi.fn()
    return {
      sendRerunBackMsg,
      widgetMgr: new WidgetStateManager({
        sendRerunBackMsg,
        formsDataChanged: vi.fn(),
      }),
    }
  }

  /** The widget next to an outside button that clicks can dismiss into. */
  const withOutside = (props: Props): ReactElement => (
    <div>
      <DateTimeInput {...props} />
      <button type="button" data-testid="outside">
        outside
      </button>
    </div>
  )

  /** Renders the widget next to an outside target to dismiss into. */
  const renderWithOutside = (
    props: Props
  ): ReturnType<typeof render> & {
    user: ReturnType<typeof userEvent.setup>
  } => {
    const user = userEvent.setup()
    const result = render(withOutside(props))
    return { ...result, user }
  }

  /** The inline field's segments (never the popover TimeField's). */
  const inlineSegments = (field?: HTMLElement): HTMLElement[] =>
    within(field ?? screen.getByTestId("stDateTimeInputField")).getAllByRole(
      "spinbutton"
    )

  /** Types digits into the inline segments from the first one on; React Aria
   * advances focus from one segment to the next. */
  const typeDateTime = async (
    user: ReturnType<typeof userEvent.setup>,
    digits: string
  ): Promise<void> => {
    await user.click(inlineSegments()[0])
    await user.keyboard(digits)
  }

  /** Backspaces every inline segment back to its placeholder. */
  const clearAllSegments = async (
    user: ReturnType<typeof userEvent.setup>
  ): Promise<void> => {
    for (const segment of inlineSegments()) {
      await clearSegment(user, segment)
    }
  }

  /** Commits a datetime, then clears it and leaves, which blocks the commit. */
  const commitThenBlockEmpty = async (
    user: ReturnType<typeof userEvent.setup>
  ): Promise<void> => {
    await typeDateTime(user, "202511191015")
    await user.click(screen.getByTestId("outside"))
    await clearAllSegments(user)
    await user.click(screen.getByTestId("outside"))
  }

  /** Opens the popover from the inline field and types into its TimeField,
   * leaving the inline date empty. */
  const typePopoverTime = async (
    user: ReturnType<typeof userEvent.setup>,
    digits: string
  ): Promise<void> => {
    await user.click(inlineSegments()[0])
    await screen.findByTestId("stDateTimeInputCalendar")
    const [firstTimeSegment] = within(
      screen.getByTestId("stDateTimeInputPopoverTime")
    ).getAllByRole("spinbutton")
    await user.click(firstTimeSegment)
    await user.keyboard(digits)
  }

  const expectRequiredError = (): void => {
    expect(screen.getByTestId("stDateTimeInputError")).toBeVisible()
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
    expect(
      screen
        .getByTestId("stDateTimeInputField")
        .querySelector("[aria-invalid]")
    ).not.toBeNull()
  }

  const expectNoError = (): void => {
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(
      screen.queryByTestId("stDateTimeInputError")
    ).not.toBeInTheDocument()
    expect(
      screen
        .getByTestId("stDateTimeInputField")
        .querySelector("[aria-invalid]")
    ).toBeNull()
  }

  const expectSegments = (texts: string[]): void => {
    const segments = inlineSegments()
    texts.forEach((text, i) => {
      expect(segments[i]).toHaveTextContent(text)
    })
  }

  const expectPlaceholders = (): void => {
    inlineSegments().forEach(segment => {
      expect(segment).toHaveAttribute("data-placeholder", "true")
    })
  }

  it("does not show a required error on initial render", () => {
    render(<DateTimeInput {...getRequiredEmptyProps()} />)

    expect(screen.getByTestId("stDateTimeInputField")).toHaveAttribute(
      "aria-required",
      "true"
    )
    expectNoError()
  })

  it("sets aria-required only when required is true", () => {
    const { unmount } = render(<DateTimeInput {...getRequiredEmptyProps()} />)
    const requiredField = screen.getByTestId("stDateTimeInputField")
    expect(requiredField).toHaveAttribute("aria-required", "true")
    const requiredGroups = [
      ...requiredField.querySelectorAll('[role="group"]'),
    ].filter(group => group.querySelector('[role="spinbutton"]'))
    expect(requiredGroups.length).toBeGreaterThan(0)
    requiredGroups.forEach(group => {
      expect(group).toHaveAttribute("aria-required", "true")
    })
    unmount()

    render(<DateTimeInput {...getProps({ required: false })} />)
    const optionalField = screen.getByTestId("stDateTimeInputField")
    expect(optionalField).not.toHaveAttribute("aria-required")
    const optionalGroups = [
      ...optionalField.querySelectorAll('[role="group"]'),
    ].filter(group => group.querySelector('[role="spinbutton"]'))
    expect(optionalGroups.length).toBeGreaterThan(0)
    optionalGroups.forEach(group => {
      expect(group).not.toHaveAttribute("aria-required")
    })
  })

  it("shows the required marker when the label is visible", () => {
    render(<DateTimeInput {...getRequiredEmptyProps()} />)

    expect(screen.getByTestId("stWidgetLabelRequired")).toHaveTextContent(
      "(required)"
    )
  })

  it("does not show the required marker when required is false", () => {
    render(<DateTimeInput {...getProps()} />)

    expect(
      screen.queryByTestId("stWidgetLabelRequired")
    ).not.toBeInTheDocument()
  })

  it.each([
    ["hidden", LabelVisibilityProto.LabelVisibilityOptions.HIDDEN],
    ["collapsed", LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED],
  ])(
    "omits the required marker when the label is %s",
    (_visibility, value) => {
      render(
        <DateTimeInput
          {...getRequiredEmptyProps({ labelVisibility: { value } })}
        />
      )

      expect(
        screen.queryByTestId("stWidgetLabelRequired")
      ).not.toBeInTheDocument()
      expect(screen.getByTestId("stDateTimeInputField")).toHaveAttribute(
        "aria-required",
        "true"
      )
    }
  )

  it("blocks empty blur commits outside a form", async () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = { ...getRequiredEmptyProps(), widgetMgr }
    const spy = vi.spyOn(widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await typeDateTime(user, "202511191015")
    await user.click(screen.getByTestId("outside"))
    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T10:15"],
        expect.anything()
      )
    })
    await flushScheduledRerun()
    spy.mockClear()
    sendRerunBackMsg.mockClear()

    await clearAllSegments(user)
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()

    await user.click(screen.getByTestId("outside"))

    expect(spy).not.toHaveBeenCalled()
    expectRequiredError()
    expect(screen.getByRole("alert")).not.toHaveTextContent("Error:")
    expectPlaceholders()
    expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2025-11-19T10:15",
    ])
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("shows a required error when a typed-but-uncommitted value is cleared before leaving", async () => {
    const props = getRequiredEmptyProps()
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await typeDateTime(user, "202511191015")
    await clearAllSegments(user)
    await user.click(screen.getByTestId("outside"))

    expect(spy).not.toHaveBeenCalled()
    expectRequiredError()
  })

  it("does not commit or show an error when an optional field is typed then cleared", async () => {
    const props = getRequiredEmptyProps({ required: false })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await typeDateTime(user, "202511191015")
    await clearAllSegments(user)
    await user.click(screen.getByTestId("outside"))

    expect(spy).not.toHaveBeenCalled()
    expectNoError()
  })

  it("blocks an empty Enter commit outside a form", async () => {
    const props = getRequiredEmptyProps({
      value: ["2025-11-19T10:15"],
      setValue: true,
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await clearAllSegments(user)
    await user.keyboard("{Enter}")

    expect(spy).not.toHaveBeenCalled()
    expectRequiredError()
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2025-11-19T10:15",
    ])
  })

  it("blocks a second empty commit after re-editing in the same focus session", async () => {
    const props = getRequiredEmptyProps({
      value: ["2025-11-19T10:15"],
      setValue: true,
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    // Enter keeps the popover open, so the blocked attempt and the retry
    // share one interaction.
    await clearAllSegments(user)
    await user.keyboard("{Enter}")
    expectRequiredError()

    await typeDateTime(user, "202511201130")
    expectNoError()

    await clearAllSegments(user)
    await user.keyboard("{Enter}")
    expectRequiredError()

    await user.click(screen.getByTestId("outside"))
    expectRequiredError()
    expect(spy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2025-11-19T10:15",
    ])
  })

  it("does not show a required error on unedited empty blur", async () => {
    const props = getRequiredEmptyProps()
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await user.click(inlineSegments()[0])
    await user.click(screen.getByTestId("outside"))

    expect(spy).not.toHaveBeenCalled()
    expectNoError()
  })

  it("does not show a required error on Enter in an untouched empty field outside a form", async () => {
    const props = getRequiredEmptyProps()
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await user.click(inlineSegments()[0])
    await user.keyboard("{Enter}")

    expect(spy).not.toHaveBeenCalled()
    expectNoError()
  })

  it("reverts to default when clearing a non-empty default, even when required", async () => {
    const props = getProps({ required: true })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await clearAllSegments(user)
    await user.click(screen.getByTestId("outside"))

    expectSegments(["2025", "11", "19", "16", "45"])
    expectNoError()
    expect(spy).not.toHaveBeenCalled()
  })

  it("does not render a clear button when required", () => {
    render(
      <DateTimeInput
        {...getRequiredEmptyProps({
          value: ["2025-11-19T10:15"],
          setValue: true,
        })}
      />
    )

    expectSegments(["2025", "11", "19", "10", "15"])
    expect(
      screen.queryByTestId("stDateTimeInputClearButton")
    ).not.toBeInTheDocument()
  })

  it("still shows the clear button when required is false and default is empty", () => {
    render(
      <DateTimeInput
        {...getRequiredEmptyProps({
          required: false,
          value: ["2025-11-19T10:15"],
          setValue: true,
        })}
      />
    )

    expect(screen.getByTestId("stDateTimeInputClearButton")).toBeVisible()
  })

  it("does not show a required error on empty blur inside a form", async () => {
    const props = getRequiredEmptyProps({ formId: "form" })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await typeDateTime(user, "202511191015")
    await clearAllSegments(user)
    await user.click(screen.getByTestId("outside"))

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(props.element.id, [], expect.anything())
    })
    expectNoError()
  })

  it("registers a form validator for required", () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = { ...getRequiredEmptyProps({ formId: "form" }), widgetMgr }
    render(<DateTimeInput {...props} />)

    let submitted = true
    act(() => {
      submitted = widgetMgr.submitForm("form", undefined)
    })

    expect(submitted).toBe(false)
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expectRequiredError()
  })

  it("does not block form submit when required is false", () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = {
      ...getRequiredEmptyProps({ formId: "form", required: false }),
      widgetMgr,
    }
    render(<DateTimeInput {...props} />)

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
    expectNoError()
  })

  it("runs all form validators so every required field can show an error", () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const firstProps = {
      ...getRequiredEmptyProps({ id: "first", formId: "form", label: "A" }),
      widgetMgr,
    }
    const secondProps = {
      ...getRequiredEmptyProps({ id: "second", formId: "form", label: "B" }),
      widgetMgr,
    }
    render(
      <>
        <DateTimeInput {...firstProps} />
        <DateTimeInput {...secondProps} />
      </>
    )

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    const alerts = screen.getAllByRole("alert")
    expect(alerts).toHaveLength(2)
    alerts.forEach(alert => {
      expect(alert).toHaveTextContent("This field is required.")
    })
    expect(screen.getAllByTestId("stDateTimeInputError")).toHaveLength(2)
  })

  it("does not clear widget values when a required form submit fails", async () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    widgetMgr.setFormSubmitBehaviors("form", true)
    const props = { ...getRequiredEmptyProps({ formId: "form" }), widgetMgr }
    const spy = vi.spyOn(widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)

    await typeDateTime(user, "202511191015")
    await clearAllSegments(user)
    spy.mockClear()
    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    // clear_on_submit would reset the widget to its default with a write.
    expect(spy).not.toHaveBeenCalled()
    expectRequiredError()
  })

  it("commits an uncommitted typed value when the form is submitted", async () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = { ...getRequiredEmptyProps({ formId: "form" }), widgetMgr }
    const spy = vi.spyOn(widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)

    await typeDateTime(user, "202511191015")
    spy.mockClear()

    // Submit while the field still holds focus, so no blur commit ran.
    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(spy).toHaveBeenCalledWith(
      props.element.id,
      ["2025-11-19T10:15"],
      expect.anything()
    )
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
    expectNoError()
  })

  it("deregisters the form submit validator on unmount", () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = { ...getRequiredEmptyProps({ formId: "form" }), widgetMgr }
    const { unmount } = render(<DateTimeInput {...props} />)

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })
    expect(sendRerunBackMsg).not.toHaveBeenCalled()

    unmount()
    act(() => {
      widgetMgr.submitForm("form", undefined)
    })
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
  })

  it("required takes precedence over min/max copy when empty", async () => {
    const { user } = renderWithOutside(getRequiredEmptyProps())

    await typeDateTime(user, "202511191015")
    await clearAllSegments(user)
    await user.click(screen.getByTestId("outside"))

    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
    expect(screen.getByRole("alert")).not.toHaveTextContent("allowed range")
  })

  it("shows range copy for an out-of-range datetime when required", async () => {
    const { user } = renderWithOutside(getRequiredEmptyProps())

    await typeDateTime(user, "202512151015")

    expect(screen.getByRole("alert")).toHaveTextContent("allowed range")
    expect(screen.getByRole("alert")).not.toHaveTextContent(
      "This field is required."
    )

    // Leaving reverts the out-of-range entry, which is not a failed commit.
    await user.click(screen.getByTestId("outside"))
    expectNoError()
  })

  it("clears leftover required chrome when required is turned off and does not resurrect it", async () => {
    const props = getRequiredEmptyProps()
    const { user, rerender } = renderWithOutside(props)

    await commitThenBlockEmpty(user)
    expectRequiredError()

    rerender(
      withOutside({
        ...props,
        element: DateTimeInputProto.create({
          ...props.element,
          required: false,
        }),
      })
    )

    expectNoError()
    expect(screen.getByTestId("stDateTimeInputField")).not.toHaveAttribute(
      "aria-required"
    )
    expect(
      screen.queryByTestId("stWidgetLabelRequired")
    ).not.toBeInTheDocument()

    rerender(
      withOutside({
        ...props,
        element: DateTimeInputProto.create({ ...props.element }),
      })
    )

    expectNoError()
    expect(screen.getByTestId("stDateTimeInputField")).toHaveAttribute(
      "aria-required",
      "true"
    )
  })

  it("clears a leftover required error after a programmatic refill", () => {
    const props = getRequiredEmptyProps({ formId: "form" })
    const { rerender } = render(<DateTimeInput {...props} />)

    act(() => {
      props.widgetMgr.submitForm("form", undefined)
    })
    expectRequiredError()

    rerender(
      <DateTimeInput
        {...props}
        element={DateTimeInputProto.create({
          ...props.element,
          setValue: true,
          value: ["2025-11-19T10:15"],
        })}
      />
    )

    expectSegments(["2025", "11", "19", "10", "15"])
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2025-11-19T10:15",
    ])
    expectNoError()
  })

  it("applies a programmatic setValue after a blocked empty required commit", async () => {
    const props = getRequiredEmptyProps()
    const { user, rerender } = renderWithOutside(props)

    await commitThenBlockEmpty(user)
    expectRequiredError()

    rerender(
      withOutside({
        ...props,
        element: DateTimeInputProto.create({
          ...props.element,
          setValue: true,
          value: ["2025-11-20T08:30"],
        }),
      })
    )

    expectSegments(["2025", "11", "20", "08", "30"])
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2025-11-20T08:30",
    ])
    expectNoError()
  })

  it("applies a same-value programmatic setValue after a blocked empty required commit", async () => {
    const props = getRequiredEmptyProps()
    const { user, rerender } = renderWithOutside(props)

    await commitThenBlockEmpty(user)
    expectRequiredError()
    expectPlaceholders()
    const segmentBefore = inlineSegments()[0]

    rerender(
      withOutside({
        ...props,
        element: DateTimeInputProto.create({
          ...props.element,
          setValue: true,
          value: ["2025-11-19T10:15"],
        }),
      })
    )

    // The unchanged value repaints through a remount of the field.
    expect(inlineSegments()[0]).not.toBe(segmentBefore)
    expectSegments(["2025", "11", "19", "10", "15"])
    expectNoError()
  })

  it("does not remount on a same-value programmatic setValue that matches the display", () => {
    const props = getRequiredEmptyProps({
      value: ["2025-11-19T10:15"],
      setValue: true,
    })
    const { rerender } = render(<DateTimeInput {...props} />)
    const segmentBefore = inlineSegments()[0]

    rerender(
      <DateTimeInput
        {...props}
        element={DateTimeInputProto.create({
          ...props.element,
          setValue: true,
          value: ["2025-11-19T10:15"],
        })}
      />
    )

    expect(inlineSegments()[0]).toBe(segmentBefore)
    expectSegments(["2025", "11", "19", "10", "15"])
  })

  it("applies an empty programmatic setValue after an in-progress edit", async () => {
    const user = userEvent.setup()
    const props = getProps({ required: true, formId: "form" })
    const { rerender } = render(<DateTimeInput {...props} />)

    const [year, month] = inlineSegments()
    await clearSegment(user, year)
    await clearSegment(user, month)

    rerender(
      <DateTimeInput
        {...props}
        element={DateTimeInputProto.create({
          ...props.element,
          setValue: true,
          value: [],
        })}
      />
    )

    expectPlaceholders()
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([])
    // A programmatic empty value is allowed; the error waits for a commit.
    expect(
      screen.queryByText("This field is required.")
    ).not.toBeInTheDocument()
  })

  it("still blocks required submit when session_state emptied a non-empty default", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = {
      ...getProps({ required: true, formId: "form" }),
      widgetMgr,
    }
    const { rerender } = render(<DateTimeInput {...props} />)

    rerender(
      <DateTimeInput
        {...props}
        element={DateTimeInputProto.create({
          ...props.element,
          setValue: true,
          value: [],
        })}
      />
    )

    const [year, month] = inlineSegments()
    await clearSegment(user, year)
    await clearSegment(user, month)

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
  })

  it("does not show a leftover required error after a programmatic fill-then-clear", () => {
    const props = getRequiredEmptyProps({ formId: "form" })
    const { rerender } = render(<DateTimeInput {...props} />)

    act(() => {
      props.widgetMgr.submitForm("form", undefined)
    })
    expectRequiredError()

    rerender(
      <DateTimeInput
        {...props}
        element={DateTimeInputProto.create({
          ...props.element,
          setValue: true,
          value: ["2025-11-19T10:15"],
        })}
      />
    )
    expectNoError()

    rerender(
      <DateTimeInput
        {...props}
        element={DateTimeInputProto.create({
          ...props.element,
          setValue: true,
          value: [],
        })}
      />
    )

    expectNoError()
    expectPlaceholders()
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([])
  })

  it("keeps the last accepted ignore pending value when a required empty commit is blocked", async () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = {
      ...getRequiredEmptyProps({ ignoreRerun: true }),
      widgetMgr,
    }
    const spy = vi.spyOn(widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await typeDateTime(user, "202511191015")
    await user.click(screen.getByTestId("outside"))
    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T10:15"],
        expect.objectContaining({ triggerRerun: false })
      )
    })

    await clearAllSegments(user)
    await user.click(screen.getByTestId("outside"))

    expect(spy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
    expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2025-11-19T10:15",
    ])
    expectRequiredError()
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("does not write empty on a blocked empty commit when queryParamKey is set", async () => {
    const props = getRequiredEmptyProps({ queryParamKey: "meeting" })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await commitThenBlockEmpty(user)

    expect(spy).toHaveBeenCalledWith(
      props.element.id,
      ["2025-11-19T10:15"],
      expect.anything()
    )
    expect(spy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
    expectRequiredError()
  })

  it("does not snap an emptied required field back to the last accepted value on rerender", async () => {
    const props = getRequiredEmptyProps()
    const { user, rerender } = renderWithOutside(props)

    await commitThenBlockEmpty(user)
    expectRequiredError()

    // A rerun from another widget sends a new proto without setValue.
    rerender(
      withOutside({
        ...props,
        element: DateTimeInputProto.create({ ...props.element }),
      })
    )

    expectPlaceholders()
    expectRequiredError()
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2025-11-19T10:15",
    ])
  })

  it("blocks Enter-to-submit while a required form field is empty", async () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    vi.spyOn(widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
    const submitSpy = vi.spyOn(widgetMgr, "submitForm")
    const props = { ...getRequiredEmptyProps({ formId: "form" }), widgetMgr }
    const { user } = renderWithOutside(props)

    await user.click(inlineSegments()[0])
    await user.keyboard("{Enter}")

    expect(submitSpy).toHaveBeenCalledTimes(1)
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expectRequiredError()
  })

  it("submits once on Enter after typing a valid value into a required form field", async () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    vi.spyOn(widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
    const submitSpy = vi.spyOn(widgetMgr, "submitForm")
    const props = { ...getRequiredEmptyProps({ formId: "form" }), widgetMgr }
    const { user } = renderWithOutside(props)

    await typeDateTime(user, "202511191015")
    await user.keyboard("{Enter}")

    expect(submitSpy).toHaveBeenCalledTimes(1)
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
    expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2025-11-19T10:15",
    ])
    expectNoError()
  })

  it("submits on the first Enter when an inline date plus popover time clears a required error", async () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    vi.spyOn(widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
    const props = { ...getRequiredEmptyProps({ formId: "form" }), widgetMgr }
    const { user } = renderWithOutside(props)

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })
    expectRequiredError()
    const submitSpy = vi.spyOn(widgetMgr, "submitForm")

    await typePopoverTime(user, "0945")
    await typeDateTime(user, "20251119")
    await user.keyboard("{Enter}")

    expect(submitSpy).toHaveBeenCalledTimes(1)
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
    expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2025-11-19T09:45",
    ])
    expectNoError()
  })

  it("treats a date without a time as incomplete rather than empty", async () => {
    const props = getRequiredEmptyProps()
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await typeDateTime(user, "20251119")
    await user.click(screen.getByTestId("outside"))

    expect(spy).not.toHaveBeenCalled()
    expectNoError()
  })

  it("does not commit or show an error when a popover-only time is dismissed", async () => {
    const props = getRequiredEmptyProps()
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await typePopoverTime(user, "0945")
    await user.click(screen.getByTestId("outside"))

    expect(spy).not.toHaveBeenCalled()
    expectNoError()
  })

  it("blocks form submit after a popover-only time is dismissed", async () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = { ...getRequiredEmptyProps({ formId: "form" }), widgetMgr }
    const { user } = renderWithOutside(props)

    await typePopoverTime(user, "0945")
    await user.click(screen.getByTestId("outside"))
    expectNoError()

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expectRequiredError()
  })

  it("commits a date typed inline with a popover time when required", async () => {
    const props = getRequiredEmptyProps()
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)
    spy.mockClear()

    await typePopoverTime(user, "0945")
    await typeDateTime(user, "20251119")
    await user.click(screen.getByTestId("outside"))

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T09:45"],
        expect.anything()
      )
    })
    expectNoError()
  })

  it("clears the required error and commits when a full datetime is pasted", async () => {
    const props = getRequiredEmptyProps()
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { user } = renderWithOutside(props)

    await commitThenBlockEmpty(user)
    expectRequiredError()
    spy.mockClear()

    await user.click(inlineSegments()[0])
    await user.paste("2025-11-20T08:30")

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-20T08:30"],
        expect.anything()
      )
    })
    expectNoError()
  })

  it("shows range copy instead of the required error after an out-of-range paste", async () => {
    const props = getRequiredEmptyProps()
    const { user } = renderWithOutside(props)

    await commitThenBlockEmpty(user)
    expectRequiredError()

    await user.click(inlineSegments()[0])
    await user.paste("2025-12-20T08:30")

    expect(screen.getByRole("alert")).toHaveTextContent("allowed range")
    expect(screen.getByRole("alert")).not.toHaveTextContent(
      "This field is required."
    )
  })

  it("leaves the field empty without an error after a successful clear_on_submit", async () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    widgetMgr.setFormSubmitBehaviors("form", true)
    const props = { ...getRequiredEmptyProps({ formId: "form" }), widgetMgr }
    const { user } = renderWithOutside(props)

    await typeDateTime(user, "202511191015")
    await user.click(screen.getByTestId("outside"))
    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
    await waitFor(() => {
      expectPlaceholders()
    })
    expectNoError()
  })
})
