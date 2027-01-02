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

import { CalendarDate } from "@internationalized/date"
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"
import { setInteractionModality } from "react-aria/private/interactions/useFocusVisible"

import {
  DateInput as DateInputProto,
  LabelVisibility as LabelVisibilityProto,
} from "@streamlit/protobuf"

import IsSidebarContext from "~lib/components/core/IsSidebarContext"
import { fireCopyEvent, render, renderWithContexts } from "~lib/test_util"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import DateInput, { type Props } from "./DateInput"

// Wire format (ISO 8601) — proto fields + setStringArrayValue calls
const originalDateWire = "1970-01-20"
const newDateWire = "2020-02-06"

const getProps = (
  elementProps: Partial<DateInputProto> = {},
  widgetProps: Partial<Props> = {}
): Props => ({
  element: DateInputProto.create({
    id: "1",
    label: "Label",
    default: [originalDateWire],
    min: originalDateWire,
    format: "YYYY/MM/DD",
    ...elementProps,
  }),
  disabled: false,
  widgetMgr: new WidgetStateManager({
    sendRerunBackMsg: vi.fn(),
    formsDataChanged: vi.fn(),
  }),
  ...widgetProps,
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

const getSingleDateSegments = (
  region: HTMLElement
): { year: HTMLElement; month: HTMLElement; day: HTMLElement } => ({
  year: within(region).getByRole("spinbutton", { name: /year/i }),
  month: within(region).getByRole("spinbutton", { name: /month/i }),
  day: within(region).getByRole("spinbutton", { name: /day/i }),
})

const getRangeDateSegments = (
  region: HTMLElement,
  part: "start" | "end"
): { year: HTMLElement; month: HTMLElement; day: HTMLElement } => ({
  year: within(region).getByRole("spinbutton", {
    name: new RegExp(`year.*${part} date`, "i"),
  }),
  month: within(region).getByRole("spinbutton", {
    name: new RegExp(`month.*${part} date`, "i"),
  }),
  day: within(region).getByRole("spinbutton", {
    name: new RegExp(`day.*${part} date`, "i"),
  }),
})

const typeIntoSegment = async (
  user: ReturnType<typeof userEvent.setup>,
  segment: HTMLElement,
  digits: string
): Promise<void> => {
  await user.click(segment)
  // Sequential digit keystrokes must land one at a time; a single
  // multi-char keyboard() call does not simulate the same incremental
  // segment-editing behavior.
  for (const digit of digits) {
    await user.keyboard(digit)
  }
}

const typeRangeDate = async (
  user: ReturnType<typeof userEvent.setup>,
  region: HTMLElement,
  start: [string, string, string],
  end: [string, string, string]
): Promise<void> => {
  const startSegments = getRangeDateSegments(region, "start")
  const endSegments = getRangeDateSegments(region, "end")
  await typeIntoSegment(user, startSegments.year, start[0])
  await typeIntoSegment(user, startSegments.month, start[1])
  await typeIntoSegment(user, startSegments.day, start[2])
  await typeIntoSegment(user, endSegments.year, end[0])
  await typeIntoSegment(user, endSegments.month, end[1])
  await typeIntoSegment(user, endSegments.day, end[2])
}

/** Backspaces a segment back to its empty placeholder (e.g. "yyyy"), which
 * takes one keypress per currently-displayed digit — React Aria's Backspace
 * removes one character at a time, it doesn't clear the whole segment. */
const clearSegment = async (
  user: ReturnType<typeof userEvent.setup>,
  segment: HTMLElement
): Promise<void> => {
  await user.click(segment)
  // Captured once: `segment.textContent` shrinks with each backspace, so
  // using it directly as the loop bound would make the loop terminate
  // early (e.g. clearing a 4-digit year in only 2 presses).
  const digitCount = segment.textContent?.length ?? 0
  for (let i = 0; i < digitCount; i++) {
    await user.keyboard("{Backspace}")
  }
}

/** Opens a range calendar from the end day and closes it with Escape. Focus
 * stays on that segment, so later keystrokes reach the field while the
 * calendar is closed. */
const closeCalendarFromEndDay = async (
  user: ReturnType<typeof userEvent.setup>
): Promise<HTMLElement> => {
  const { day } = getRangeDateSegments(
    screen.getByTestId("stDateInput"),
    "end"
  )
  await user.click(day)
  await screen.findByTestId("stDateInputCalendar")
  await user.keyboard("{Escape}")
  await waitFor(() => {
    expect(screen.queryByTestId("stDateInputCalendar")).not.toBeInTheDocument()
  })
  expect(day).toHaveFocus()
  return day
}

/** Lets a rerun scheduled by the widget manager flush before asserting
 * whether one was sent. */
const waitForRerunFlush = async (): Promise<void> => {
  await act(async () => {
    await new Promise(resolve => {
      setTimeout(resolve, 0)
    })
  })
}

describe("DateInput", () => {
  describe("rendering, layout, and initial state", () => {
    it("renders without crashing", () => {
      const props = getProps()
      render(<DateInput {...props} />)
      expect(screen.getByTestId("stDateInput")).toBeVisible()
    })

    it("renders a label", () => {
      const props = getProps()
      render(<DateInput {...props} />)
      expect(screen.getByText("Label")).toBeVisible()
    })

    it("displays the correct segment order and value for the provided format", () => {
      const props = getProps({
        format: "DD.MM.YYYY",
      })
      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")

      // format="DD.MM.YYYY" reorders the rendered segments (day, month, year)
      // independently of the fixed en-US `I18nProvider`'s natural (month,
      // day, year) order — see dateInputUtils.reorderSegments.
      const spinbuttons = within(region).getAllByRole("spinbutton")
      expect(spinbuttons.map(s => s.getAttribute("data-type"))).toEqual([
        "day",
        "month",
        "year",
      ])
      expect(spinbuttons.map(s => s.textContent)).toEqual(["20", "01", "1970"])

      const literals = within(region).getAllByText(".", { exact: true })
      expect(literals).toHaveLength(2)
    })

    it("passes labelVisibility prop to StyledWidgetLabel correctly when hidden", () => {
      const props = getProps({
        labelVisibility: {
          value: LabelVisibilityProto.LabelVisibilityOptions.HIDDEN,
        },
      })
      render(<DateInput {...props} />)
      expect(screen.getByTestId("stWidgetLabel")).toHaveStyle(
        "visibility: hidden"
      )
    })

    it("passes labelVisibility prop to StyledWidgetLabel correctly when collapsed", () => {
      const props = getProps({
        labelVisibility: {
          value: LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED,
        },
      })
      render(<DateInput {...props} />)
      expect(screen.getByTestId("stWidgetLabel")).toHaveStyle("display: none")
    })

    it("sets widget value on render", () => {
      const props = getProps()
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<DateInput {...props} />)
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [originalDateWire],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: false,
        }
      )
    })

    it("can pass a fragmentId to setStringArrayValue", () => {
      const props = getProps(undefined, { fragmentId: "myFragmentId" })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<DateInput {...props} />)
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [originalDateWire],
        {
          formId: props.element.formId,
          fragmentId: "myFragmentId",
          fromUser: false,
        }
      )
    })

    it("has correct className", () => {
      const props = getProps()
      render(<DateInput {...props} />)

      const dateInput = screen.getByTestId("stDateInput")
      expect(dateInput).toHaveAttribute("class", "stDateInput")
    })

    it("renders a default value", () => {
      const props = getProps()
      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")

      const { year, month, day } = getSingleDateSegments(region)
      expect(year).toHaveTextContent("1970")
      expect(month).toHaveTextContent("01")
      expect(day).toHaveTextContent("20")
    })

    it.each([
      { name: "single", isRange: false, value: ["2020-01-10"] },
      {
        name: "range",
        isRange: true,
        value: ["2020-01-10", "2020-01-20"],
      },
    ])("keeps trailing controls outside the $name field scroller", config => {
      const props = getProps({
        isRange: config.isRange,
        default: [],
        value: config.value,
        setValue: true,
      })
      render(<DateInput {...props} />)

      const field = screen.getByTestId("stDateInputField")
      const scroller = screen.getByTestId("stDateInputFieldsScroller")
      const clearButton = screen.getByTestId("stDateInputClearButton")

      expect(scroller.parentElement).toBe(field)
      expect(field).toContainElement(clearButton)
      expect(scroller).not.toContainElement(clearButton)
    })
  })

  describe("disabled state", () => {
    it("can be disabled", () => {
      const props = getProps()
      render(<DateInput {...props} disabled={true} />)
      const region = screen.getByTestId("stDateInput")

      const { year, month, day } = getSingleDateSegments(region)
      for (const segment of [year, month, day]) {
        expect(segment).toHaveAttribute("aria-disabled", "true")
        expect(segment).toHaveAttribute("contenteditable", "false")
      }
      expect(screen.getByTestId("stDateInputCalendarButton")).toBeDisabled()
    })

    it("disables the calendar button on a range widget", () => {
      render(<DateInput {...getProps({ isRange: true })} disabled={true} />)
      expect(screen.getByTestId("stDateInputCalendarButton")).toBeDisabled()
    })
  })

  describe("segment editing", () => {
    it("updates the widget value when it's changed", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: undefined })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getSingleDateSegments(region)

      await typeIntoSegment(user, year, "2020")
      await typeIntoSegment(user, month, "02")
      await typeIntoSegment(user, day, "06")

      expect(year).toHaveTextContent("2020")
      expect(month).toHaveTextContent("02")
      expect(day).toHaveTextContent("06")

      // Segment edits are buffered locally and committed on popover close.
      await user.click(document.body)

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          [newDateWire],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })
  })

  describe("commit on blur outside a form", () => {
    it("commits pending segment edits on blur outside a form", async () => {
      const user = userEvent.setup()
      const props = getProps()
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<DateInput {...props} />)
      vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getSingleDateSegments(region)

      // Type a new date — edits are buffered locally in displayValue.
      await typeIntoSegment(user, year, "2020")
      await typeIntoSegment(user, month, "02")
      await typeIntoSegment(user, day, "06")

      // Before blur: no widget write yet.
      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()

      // Tab past the calendar button to leave the field and commit.
      await user.tab()
      await user.tab()
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [newDateWire],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })
  })

  describe("validation and error display", () => {
    it("displays an error tooltip when the entered date for single date input is outside range", async () => {
      const user = userEvent.setup()
      const props = getProps({
        min: "2020-01-05",
        max: "2020-01-25",
      })
      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getSingleDateSegments(region)

      await typeIntoSegment(user, year, "2020")
      await typeIntoSegment(user, month, "01")
      await typeIntoSegment(user, day, "30")

      const errorIcon = await screen.findByTestId("stTooltipErrorHoverTarget")
      expect(errorIcon).toBeVisible()
      expect(
        screen.getByTestId("stDateInputFieldsScroller")
      ).not.toContainElement(screen.getByTestId("stDateInputError"))

      // Hover over the error icon to trigger the tooltip
      act(() => setInteractionModality("pointer"))
      await user.hover(errorIcon)

      const tooltip = await screen.findByTestId("stTooltipErrorContent")
      expect(tooltip).toHaveTextContent(
        "Error: Date set outside allowed range. Please select a date on or before 2020/01/25."
      )
    })

    it("displays correct error tooltip when the range start date is below min date", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2020-02-01", "2020-02-07"],
        min: "2020-01-01",
        max: "2020-12-31",
        isRange: true,
      })
      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const start = getRangeDateSegments(region, "start")

      await typeIntoSegment(user, start.year, "2019")
      await typeIntoSegment(user, start.month, "01")
      await typeIntoSegment(user, start.day, "05")

      const errorIcon = await screen.findByTestId("stTooltipErrorHoverTarget")
      expect(errorIcon).toBeVisible()

      // Hover over the error icon to trigger the tooltip
      act(() => setInteractionModality("pointer"))
      await user.hover(errorIcon)

      const tooltip = await screen.findByTestId("stTooltipErrorContent")
      expect(tooltip).toHaveTextContent(
        "Error: Date set outside allowed range. Please select a date on or after 2020/01/01."
      )
    })

    it("displays correct error tooltip when the range start date is above max date", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: ["2020-02-01", "2020-02-07"],
        min: "2020-01-01",
        max: "2020-12-31",
        isRange: true,
      })
      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const start = getRangeDateSegments(region, "start")

      await typeIntoSegment(user, start.year, "2021")
      await typeIntoSegment(user, start.month, "02")
      await typeIntoSegment(user, start.day, "07")

      const errorIcon = await screen.findByTestId("stTooltipErrorHoverTarget")
      expect(errorIcon).toBeVisible()

      // Hover over the error icon to trigger the tooltip
      act(() => setInteractionModality("pointer"))
      await user.hover(errorIcon)

      const tooltip = await screen.findByTestId("stTooltipErrorContent")
      expect(tooltip).toHaveTextContent(
        "Error: Date set outside allowed range. Please select a date on or before 2020/12/31."
      )
    })

    it("does not commit an invalid date", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: undefined,
        min: "2020-01-01",
        max: "2020-01-31",
      })
      render(<DateInput {...props} />)
      // Set up spy after initial setStringArrayValue call
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getSingleDateSegments(region)
      await typeIntoSegment(user, year, "2020")
      await typeIntoSegment(user, month, "02")
      await typeIntoSegment(user, day, "15")

      expect(year).toHaveTextContent("2020")
      expect(month).toHaveTextContent("02")
      expect(day).toHaveTextContent("15")
      await screen.findByTestId("stTooltipErrorHoverTarget")
      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()

      // Close the popover — commit-on-close should also reject the invalid date.
      await user.keyboard("{Escape}")
      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()
    })
  })

  describe("clear and revert", () => {
    it("reverts to committed value when closed with empty input (non-clearable)", async () => {
      const user = userEvent.setup()
      const props = getProps()

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getSingleDateSegments(region)

      // Opens the popover (segments are focused/edited the same way whether
      // or not it's open) and clears every segment back to its placeholder.
      await clearSegment(user, year)
      await clearSegment(user, month)
      await clearSegment(user, day)
      expect(year).toHaveTextContent("yyyy")
      expect(month).toHaveTextContent("mm")
      expect(day).toHaveTextContent("dd")

      // Close the popover via Escape.
      await user.keyboard("{Escape}")

      await waitFor(() => {
        expect(year).toHaveTextContent(originalDateWire.split("-")[0])
      })
      expect(month).toHaveTextContent(originalDateWire.split("-")[1])
      expect(day).toHaveTextContent(originalDateWire.split("-")[2])
    })
  })

  describe("calendar bounds", () => {
    it("has a minDate", async () => {
      const user = userEvent.setup()
      const props = getProps({})

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year } = getSingleDateSegments(region)
      await user.click(year)

      // React Aria's `Calendar` marks out-of-range cells `aria-disabled`;
      // the day before `min` should be disabled, `min` itself shouldn't be.
      expect(
        await screen.findByLabelText("Monday, January 19, 1970")
      ).toHaveAttribute("aria-disabled", "true")
      expect(
        screen.getByLabelText(/Tuesday, January 20, 1970/)
      ).not.toHaveAttribute("aria-disabled")
    })

    it("has a minDate if passed", async () => {
      const user = userEvent.setup()
      const props = getProps({
        min: "2020-01-05",
        // Choose default so min is in the default page when the widget is opened.
        default: ["2020-01-15"],
      })

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year } = getSingleDateSegments(region)
      await user.click(year)

      expect(
        await screen.findByLabelText("Saturday, January 4, 2020")
      ).toHaveAttribute("aria-disabled", "true")
      expect(
        screen.getByLabelText(/Sunday, January 5, 2020/)
      ).not.toHaveAttribute("aria-disabled")
    })

    it("has a maxDate if it is passed", async () => {
      const user = userEvent.setup()
      const props = getProps({
        max: "2020-01-25",
        // Choose default so min is in the default page when the widget is opened.
        default: ["2020-01-15"],
      })

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year } = getSingleDateSegments(region)
      await user.click(year)

      expect(
        await screen.findByLabelText(/Saturday, January 25, 2020/)
      ).not.toHaveAttribute("aria-disabled")
      expect(
        screen.getByLabelText("Sunday, January 26, 2020")
      ).toHaveAttribute("aria-disabled", "true")
    })
  })

  describe("form integration", () => {
    it("resets its value when form is cleared", async () => {
      const user = userEvent.setup()
      // Create a widget in a clearOnSubmit form
      const props = getProps({ formId: "form" })
      props.widgetMgr.setFormSubmitBehaviors("form", true)

      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getSingleDateSegments(region)

      await typeIntoSegment(user, year, "2020")
      await typeIntoSegment(user, month, "02")
      await typeIntoSegment(user, day, "06")

      // Segment edits are buffered locally and committed on popover close.
      await user.click(document.body)

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          [newDateWire],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })

      act(() => {
        // "Submit" the form
        props.widgetMgr.submitForm("form", undefined)
      })

      // Re-query because form clear remounts DateField and detaches the old nodes.
      const resetSegments = getSingleDateSegments(region)
      expect(resetSegments.year).toHaveTextContent(
        originalDateWire.split("-")[0]
      )
      expect(resetSegments.month).toHaveTextContent(
        originalDateWire.split("-")[1]
      )
      expect(resetSegments.day).toHaveTextContent(
        originalDateWire.split("-")[2]
      )
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
        props.element.id,
        [originalDateWire],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("clears incomplete segments and restores focus to the first segment after a form clear", async () => {
      const user = userEvent.setup()
      const props = getProps({
        formId: "form",
        default: [],
      })
      props.widgetMgr.setFormSubmitBehaviors("form", true)

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year } = getSingleDateSegments(region)

      await typeIntoSegment(user, year, "2020")
      expect(year).toHaveTextContent("2020")
      expect(getSingleDateSegments(region).month).toHaveFocus()

      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })

      const resetSegments = getSingleDateSegments(region)
      expect(resetSegments.year).toHaveTextContent("yyyy")
      expect(resetSegments.month).toHaveTextContent("mm")
      expect(resetSegments.day).toHaveTextContent("dd")
      expect(resetSegments.month).not.toHaveFocus()
      expect(resetSegments.year).toHaveFocus()
    })

    it("does not steal focus when an unfocused field is cleared by a form", async () => {
      const user = userEvent.setup()
      const props = getProps({
        formId: "form",
        default: [],
      })
      props.widgetMgr.setFormSubmitBehaviors("form", true)

      render(
        <>
          <DateInput {...props} />
          <button>Submit</button>
        </>
      )
      const region = screen.getByTestId("stDateInput")
      await typeIntoSegment(user, getSingleDateSegments(region).year, "2020")
      const submitButton = screen.getByRole("button", { name: "Submit" })
      await user.click(submitButton)

      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })

      expect(submitButton).toHaveFocus()
      expect(getSingleDateSegments(region).year).not.toHaveFocus()
    })

    it("clears incomplete range segments and restores focus after a form clear", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        formId: "form",
        default: [],
      })
      props.widgetMgr.setFormSubmitBehaviors("form", true)

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const start = getRangeDateSegments(region, "start")
      await typeIntoSegment(user, start.year, "2020")
      await typeIntoSegment(user, start.month, "02")
      await typeIntoSegment(user, start.day, "06")
      const end = getRangeDateSegments(region, "end")
      await typeIntoSegment(user, end.year, "2021")
      expect(end.year).toHaveTextContent("2021")

      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })

      const resetStart = getRangeDateSegments(region, "start")
      const resetEnd = getRangeDateSegments(region, "end")
      for (const segment of [
        ...Object.values(resetStart),
        ...Object.values(resetEnd),
      ]) {
        expect(segment).toHaveAttribute("data-placeholder", "true")
      }
      expect(resetStart.year).toHaveFocus()
    })

    it("clears validation error state when form is cleared", async () => {
      const user = userEvent.setup()
      const props = getProps({
        formId: "form",
        default: ["2026-01-15"],
        min: "2026-01-01",
        max: "2026-12-31",
      })
      props.widgetMgr.setFormSubmitBehaviors("form", true)

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getSingleDateSegments(region)

      await typeIntoSegment(user, year, "2025")
      await typeIntoSegment(user, month, "12")
      await typeIntoSegment(user, day, "01")

      expect(
        await screen.findByTestId("stTooltipErrorHoverTarget")
      ).toBeVisible()

      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })

      await waitFor(() => {
        expect(
          screen.queryByTestId("stTooltipErrorHoverTarget")
        ).not.toBeInTheDocument()
      })
      // Re-query because form clear remounts DateField and detaches the old nodes.
      const resetSegments = getSingleDateSegments(region)
      expect(resetSegments.year).toHaveTextContent("2026")
      expect(resetSegments.month).toHaveTextContent("01")
      expect(resetSegments.day).toHaveTextContent("15")
    })

    it("commits pending value on blur for a widget inside a form", async () => {
      const user = userEvent.setup()
      const props = getProps({ formId: "form" })
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<DateInput {...props} />)
      vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getSingleDateSegments(region)

      await typeIntoSegment(user, year, "2020")
      await typeIntoSegment(user, month, "02")
      await typeIntoSegment(user, day, "06")

      // Before blur: segment edits are buffered locally — no widget write yet.
      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()

      // Tab past the calendar button to leave the field and commit.
      await user.tab()
      await user.tab()
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [newDateWire],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("does not commit placeholder state on blur in a form (partially typed)", async () => {
      const user = userEvent.setup()
      const props = getProps({ formId: "form" })
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(
        <>
          <button type="button" data-testid="outside">
            Outside
          </button>
          <DateInput {...props} />
        </>
      )
      vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

      const region = screen.getByTestId("stDateInput")
      const { year } = getSingleDateSegments(region)

      // Partially clear the year segment (leaves placeholders in year,
      // but month and day remain filled — a mid-edit state)
      await clearSegment(user, year)
      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()

      // Concrete outside leave while the preview is open: must not commit, and
      // close-commit must still revert the incomplete display.
      fireEvent.blur(screen.getByTestId("stDateInputField"), {
        relatedTarget: screen.getByTestId("outside"),
      })
      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
        const refreshed = getSingleDateSegments(
          screen.getByTestId("stDateInput")
        )
        expect(refreshed.year).toHaveTextContent("1970")
        expect(refreshed.month).toHaveTextContent("01")
        expect(refreshed.day).toHaveTextContent("20")
      })
    })

    it("commits cleared value on blur when all segments are cleared in a form widget", async () => {
      const user = userEvent.setup()
      const props = getProps({ formId: "form", default: [] })
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      // Pre-seed widget state so the widget starts with a committed value
      props.widgetMgr.setStringArrayValue(
        props.element.id,
        [originalDateWire],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: false,
        }
      )

      render(<DateInput {...props} />)
      vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getSingleDateSegments(region)

      // Clear ALL segments — deliberate empty intent
      await clearSegment(user, year)
      await clearSegment(user, month)
      await clearSegment(user, day)

      // Tab past the calendar button to leave and commit the cleared state —
      // fully cleared is a valid user intent, distinct from partially typed.
      await user.tab()
      await user.tab()
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("non-clearable widget reverts to committed value on blur after clearing all segments", async () => {
      const user = userEvent.setup()
      // Non-empty default makes the widget non-clearable. Clearing all
      // segments then leaving the field closes the popover; close-commit
      // restores the last committed value locally. No backend write fires
      // because the committed value never changed (edits were buffered).
      const props = getProps({ formId: "form" })
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<DateInput {...props} />)
      vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getSingleDateSegments(region)

      await clearSegment(user, year)
      await clearSegment(user, month)
      await clearSegment(user, day)

      // Tab past the calendar button to leave the field.
      await user.tab()
      await user.tab()
      // Close-commit reverts the display locally; no setStringArrayValue
      // should fire (avoids a spurious backend rerun with an unchanged value).
      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()
    })
  })

  describe("localization", () => {
    const getCalendarHeader = async (): Promise<HTMLElement> => {
      const calendar = await screen.findByTestId("stDateInputCalendar")
      // CalendarGridHeader's <thead> has no accessible role to query by
      // (it's aria-hidden, since day-of-week names aren't independently
      // meaningful outside the grid).
      const thead = calendar.querySelector("thead")
      if (!thead) throw new Error("Calendar header not found")
      return thead
    }

    const openCalendar = async (
      user: ReturnType<typeof userEvent.setup>
    ): Promise<void> => {
      const region = screen.getByTestId("stDateInput")
      const { year } = getSingleDateSegments(region)
      await user.click(year)
    }

    describe("with a locale whose week starts on Monday", () => {
      const locale = "de"

      it("renders expected week day ordering", async () => {
        const user = userEvent.setup()
        const props = getProps()
        renderWithContexts(<DateInput {...props} />, {
          libConfigContext: { locale },
        })

        await openCalendar(user)

        expect(await getCalendarHeader()).toHaveTextContent("MDMDFSS")
      })
    })

    describe("with a locale whose week starts on Saturday", () => {
      const locale = "ar"

      it("renders expected week day ordering", async () => {
        const user = userEvent.setup()
        const props = getProps()
        renderWithContexts(<DateInput {...props} />, {
          libConfigContext: { locale },
        })

        await openCalendar(user)

        expect(await getCalendarHeader()).toHaveTextContent("سحنثرخج")
      })
    })

    describe("with a locale whose week starts on Sunday", () => {
      const locale = "en-US"

      it("renders expected week day ordering", async () => {
        const user = userEvent.setup()
        const props = getProps()
        renderWithContexts(<DateInput {...props} />, {
          libConfigContext: { locale },
        })

        await openCalendar(user)

        expect(await getCalendarHeader()).toHaveTextContent("SMTWTFS")
      })
    })

    describe("with an invalid locale", () => {
      const locale = "does-not-exist"

      it("falls back to en-US locale", async () => {
        const user = userEvent.setup()
        const props = getProps()
        renderWithContexts(<DateInput {...props} />, {
          libConfigContext: { locale },
        })

        await openCalendar(user)

        expect(await getCalendarHeader()).toHaveTextContent("SMTWTFS")
      })
    })
  })

  describe("quick select feature", () => {
    afterEach(() => {
      vi.useRealTimers()
    })

    it("hides quick select for range date inputs if minDate is within 2 years", async () => {
      vi.setSystemTime(new Date(2025, 0, 1))
      const user = userEvent.setup()
      const recentMin = new CalendarDate(2024, 1, 1)
      const recentMinDate = recentMin.toString()
      const props = getProps({
        isRange: true,
        min: recentMinDate,
        default: [recentMinDate, recentMin.add({ days: 1 }).toString()],
      })

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year } = getRangeDateSegments(region, "start")
      await user.click(year)

      // Verify calendar is open but quick-select is absent.
      await screen.findByTestId("stDateInputCalendar")
      expect(
        screen.queryByRole("button", { name: /quick select/i })
      ).not.toBeInTheDocument()
    })

    it("shows quick select for range date inputs if minDate is older than 2 years", async () => {
      const user = userEvent.setup()
      const oldMinDate = "2020-01-01"
      const props = getProps({
        isRange: true,
        min: oldMinDate,
        default: [oldMinDate, "2020-01-02"],
      })

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year } = getRangeDateSegments(region, "start")
      await user.click(year)

      // Quick select should be visible as a button trigger for the RAC Select.
      const quickSelect = await screen.findByRole("button", {
        name: /quick select/i,
      })
      expect(quickSelect).toBeVisible()
    })

    it("shows quick select by default because minDate is 1970", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: ["2020-01-01", "2020-01-31"],
      })

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year } = getRangeDateSegments(region, "start")
      await user.click(year)

      // Quick select should be visible for range inputs with old minDate
      const quickSelect = await screen.findByRole("button", {
        name: /quick select/i,
      })
      expect(quickSelect).toBeVisible()
    })

    it("does not show quick select for single date inputs", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: false,
        default: ["2020-01-01"],
      })

      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")
      const { year } = getSingleDateSegments(region)
      await user.click(year)

      // The calendar's month/year pickers are buttons that open a
      // listbox (`aria-haspopup="listbox"`). Quick select (absent here)
      // would be the only combobox role.
      const pickerNames = screen
        .queryAllByRole("button", { expanded: false })
        .filter(el => el.getAttribute("aria-haspopup") === "listbox")
        .map(el => el.getAttribute("aria-label"))
      expect(pickerNames.toSorted()).toEqual(["month", "year"])
      expect(screen.queryByRole("combobox")).not.toBeInTheDocument()
    })

    describe("quick select range", () => {
      const RealDate = Date
      // 2024-11-20 frozen for deterministic quick-select assertions
      const STATIC_NOW = 1732112581000
      const frozenToday = "2024-11-20"
      const frozen800DaysAgo = new CalendarDate(2024, 11, 20)
        .subtract({ days: 800 })
        .toString()

      beforeEach(() => {
        const MockDate = class extends RealDate {
          constructor(...args: unknown[]) {
            super()
            if (args.length === 0) {
              return new RealDate(STATIC_NOW)
            }

            return new RealDate(
              ...(args as ConstructorParameters<typeof RealDate>)
            )
          }

          static override now(): number {
            return STATIC_NOW
          }
        }

        globalThis.Date = MockDate as never
      })

      afterEach(() => {
        globalThis.Date = RealDate
      })

      it("commits quick select range ending today within max without error", async () => {
        const user = userEvent.setup()

        const today = frozenToday
        const minDate = frozen800DaysAgo

        const props = getProps({
          isRange: true,
          min: minDate,
          max: today,
          default: [minDate, today],
          format: "MM.DD.YYYY",
        })

        render(<DateInput {...props} />)

        // Spy after initial mount commit
        vi.spyOn(props.widgetMgr, "setStringArrayValue")

        const region = screen.getByTestId("stDateInput")
        const { year } = getRangeDateSegments(region, "start")
        await user.click(year)

        // Quick select button trigger should be visible
        const quickSelect = await screen.findByRole("button", {
          name: /quick select/i,
        })
        expect(quickSelect).toBeVisible()

        // Open the quick select dropdown and pick "Past Week"
        await user.click(quickSelect)
        const pastWeekOption = await screen.findByRole("option", {
          name: "Past Week",
        })
        await user.click(pastWeekOption)

        // Expect no error icon (wait for async updates) and the selection to be committed
        await waitFor(() => {
          expect(
            screen.queryByTestId("stTooltipErrorHoverTarget")
          ).not.toBeInTheDocument()
        })
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalled()
      })

      it("selecting a preset keeps the calendar popover open", async () => {
        const user = userEvent.setup()
        const today = frozenToday
        const minDate = frozen800DaysAgo

        const props = getProps({
          isRange: true,
          min: minDate,
          max: today,
          default: [minDate, today],
        })

        render(<DateInput {...props} />)
        const region = screen.getByTestId("stDateInput")
        const { year } = getRangeDateSegments(region, "start")
        await user.click(year)

        const quickSelect = await screen.findByRole("button", {
          name: /quick select/i,
        })
        await user.click(quickSelect)
        const pastWeekOption = await screen.findByRole("option", {
          name: "Past Week",
        })
        await user.click(pastWeekOption)

        // Calendar should still be visible after selecting a preset
        expect(screen.getByTestId("stDateInputCalendar")).toBeInTheDocument()
      })

      it("re-clicking the active preset deselects it and clears the range on a clearable widget", async () => {
        const user = userEvent.setup()
        const today = frozenToday
        const minDate = frozen800DaysAgo

        const props = getProps({
          isRange: true,
          min: minDate,
          max: today,
          default: [],
        })

        render(<DateInput {...props} />)
        vi.spyOn(props.widgetMgr, "setStringArrayValue")

        const region = screen.getByTestId("stDateInput")
        const { year } = getRangeDateSegments(region, "start")
        await user.click(year)

        // Select "Past Week"
        const quickSelect = await screen.findByRole("button", {
          name: /quick select/i,
        })
        await user.click(quickSelect)
        const pastWeekOption = await screen.findByRole("option", {
          name: "Past Week",
        })
        await user.click(pastWeekOption)

        // Trigger should now show "Past Week"
        expect(quickSelect).toHaveTextContent("Past Week")

        // Re-open and click "Past Week" again to deselect
        await user.click(quickSelect)
        const pastWeekAgain = await screen.findByRole("option", {
          name: "Past Week",
        })
        await user.click(pastWeekAgain)

        // Should have cleared the range (empty array committed)
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
          expect.anything(),
          [],
          expect.objectContaining({ fromUser: true })
        )
      })

      it("does not allow deselecting a preset on a non-clearable widget", async () => {
        const user = userEvent.setup()
        const today = frozenToday
        const minDate = frozen800DaysAgo

        const props = getProps({
          isRange: true,
          min: minDate,
          max: today,
          default: [minDate, today],
        })

        render(<DateInput {...props} />)
        vi.spyOn(props.widgetMgr, "setStringArrayValue")

        const region = screen.getByTestId("stDateInput")
        const { year } = getRangeDateSegments(region, "start")
        await user.click(year)

        // Select "Past Week"
        const quickSelect = await screen.findByRole("button", {
          name: /quick select/i,
        })
        await user.click(quickSelect)
        const pastWeekOption = await screen.findByRole("option", {
          name: "Past Week",
        })
        await user.click(pastWeekOption)

        expect(quickSelect).toHaveTextContent("Past Week")

        // Re-open and click "Past Week" again — should NOT deselect
        await user.click(quickSelect)
        const pastWeekAgain = await screen.findByRole("option", {
          name: "Past Week",
        })
        await user.click(pastWeekAgain)

        // Preset should remain selected (not cleared to empty)
        expect(quickSelect).toHaveTextContent("Past Week")
        expect(
          props.widgetMgr.setStringArrayValue
        ).not.toHaveBeenLastCalledWith(
          expect.anything(),
          [],
          expect.anything()
        )
      })

      it("trigger displays preset label when range matches, 'Select...' otherwise", async () => {
        const user = userEvent.setup()
        const today = frozenToday
        const minDate = frozen800DaysAgo

        const props = getProps({
          isRange: true,
          min: minDate,
          max: today,
          default: [minDate, today],
        })

        render(<DateInput {...props} />)
        const region = screen.getByTestId("stDateInput")
        const { year } = getRangeDateSegments(region, "start")
        await user.click(year)

        // Initially should show "Select..." since default range doesn't match a preset
        const quickSelect = await screen.findByRole("button", {
          name: /quick select/i,
        })
        expect(quickSelect).toHaveTextContent("Select...")

        // Select "Past Week" - trigger should show the preset label
        await user.click(quickSelect)
        const pastWeekOption = await screen.findByRole("option", {
          name: "Past Week",
        })
        await user.click(pastWeekOption)
        expect(quickSelect).toHaveTextContent("Past Week")
      })

      it("Escape in the quick-select dropdown closes only the dropdown, not the calendar", async () => {
        const user = userEvent.setup()
        const today = frozenToday
        const minDate = frozen800DaysAgo

        const props = getProps({
          isRange: true,
          min: minDate,
          max: today,
          default: [minDate, today],
        })

        render(<DateInput {...props} />)
        const region = screen.getByTestId("stDateInput")
        const { year } = getRangeDateSegments(region, "start")
        await user.click(year)

        // Open the quick select dropdown
        const quickSelect = await screen.findByRole("button", {
          name: /quick select/i,
        })
        await user.click(quickSelect)
        expect(
          screen.getByTestId("stDateInputQuickSelectPopover")
        ).toHaveClass("stDateInputQuickSelectPopover")
        expect(
          screen.getByRole("listbox", { name: /quick select/i })
        ).toBeInTheDocument()

        // Press Escape — should close only the dropdown
        await user.keyboard("{Escape}")
        await waitFor(() => {
          expect(
            screen.queryByRole("listbox", { name: /quick select/i })
          ).not.toBeInTheDocument()
        })

        // Calendar should still be visible
        expect(screen.getByTestId("stDateInputCalendar")).toBeInTheDocument()
      })

      it("clicking outside the quick-select dropdown closes it", async () => {
        const user = userEvent.setup()
        const today = frozenToday
        const minDate = frozen800DaysAgo

        const props = getProps({
          isRange: true,
          min: minDate,
          max: today,
          default: [minDate, today],
        })

        render(<DateInput {...props} />)
        const region = screen.getByTestId("stDateInput")
        const { year } = getRangeDateSegments(region, "start")
        await user.click(year)

        // Open the quick select dropdown
        const quickSelect = await screen.findByRole("button", {
          name: /quick select/i,
        })
        await user.click(quickSelect)
        expect(
          screen.getByRole("listbox", { name: /quick select/i })
        ).toBeInTheDocument()

        // Click on the calendar grid (outside the quick-select row)
        const calendarGrid = screen.getByRole("grid")
        await user.click(calendarGrid)

        // Dropdown should close
        await waitFor(() => {
          expect(
            screen.queryByRole("listbox", { name: /quick select/i })
          ).not.toBeInTheDocument()
        })
      })

      it("dropdown opens with all 6 preset options", async () => {
        const user = userEvent.setup()
        const today = frozenToday
        const minDate = frozen800DaysAgo

        const props = getProps({
          isRange: true,
          min: minDate,
          max: today,
          default: [minDate, today],
        })

        render(<DateInput {...props} />)
        const region = screen.getByTestId("stDateInput")
        const { year } = getRangeDateSegments(region, "start")
        await user.click(year)

        // Open the quick select dropdown
        const quickSelect = await screen.findByRole("button", {
          name: /quick select/i,
        })
        await user.click(quickSelect)

        // All 6 presets should be listed
        const options = screen.getAllByRole("option")
        expect(options).toHaveLength(6)
        expect(options[0]).toHaveTextContent("Past Week")
        expect(options[1]).toHaveTextContent("Past Month")
        expect(options[2]).toHaveTextContent("Past 3 Months")
        expect(options[3]).toHaveTextContent("Past 6 Months")
        expect(options[4]).toHaveTextContent("Past Year")
        expect(options[5]).toHaveTextContent("Past 2 Years")
      })
    })
  })

  describe("range mode selection and commit", () => {
    afterEach(() => {
      vi.useRealTimers()
    })

    it("renders a partial range value (start only) with an empty end field", () => {
      const props = getProps({
        isRange: true,
        default: ["2019-07-06"],
      })
      render(<DateInput {...props} />)
      const region = screen.getByTestId("stDateInput")

      const start = getRangeDateSegments(region, "start")
      expect(start.year).toHaveTextContent("2019")
      expect(start.month).toHaveTextContent("07")
      expect(start.day).toHaveTextContent("06")

      const end = getRangeDateSegments(region, "end")
      expect(end.year).toHaveTextContent("yyyy")
      expect(end.month).toHaveTextContent("mm")
      expect(end.day).toHaveTextContent("dd")
    })

    it("does not revert to the default range when closed empty, unlike single mode", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: ["2019-07-06", "2019-07-08"],
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      const start = getRangeDateSegments(region, "start")
      const end = getRangeDateSegments(region, "end")

      await clearSegment(user, start.year)
      await clearSegment(user, start.month)
      await clearSegment(user, start.day)
      await clearSegment(user, end.year)
      await clearSegment(user, end.month)
      await clearSegment(user, end.day)

      // Range mode commits empty on close-empty (unlike single mode which reverts to default).
      await user.click(document.body)

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          [],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
      expect(start.year).toHaveTextContent("yyyy")
      expect(end.year).toHaveTextContent("yyyy")
    })

    it("clears the whole range (not just the start) when the start field is cleared while an end date remains", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: [],
        value: ["2019-07-06", "2019-07-08"],
        setValue: true,
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getRangeDateSegments(region, "start")

      // Clearing every segment of the start field makes displayStart null,
      // which also clears displayEnd (can't have end without start). The
      // commit fires on popover close — not immediately — because segment
      // edits are buffered.
      await clearSegment(user, year)
      await clearSegment(user, month)
      await clearSegment(user, day)

      // Close the popover to trigger commit-on-close.
      await user.click(document.body)

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          [],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })

      const end = getRangeDateSegments(region, "end")
      expect(end.year).toHaveTextContent("yyyy")
      expect(end.month).toHaveTextContent("mm")
      expect(end.day).toHaveTextContent("dd")
    })

    it("completes a pre-existing partial range (one default date) on the next calendar click", async () => {
      const user = userEvent.setup()
      // AnchorDateWatcher's seedAnchor logic (RangeDateInput.tsx) needs the
      // calendar to open on a page containing both the pre-existing default
      // date and the target click date — freeze "today" so opening the
      // popover focuses a predictable month regardless of the real date.
      vi.setSystemTime(new Date(2019, 6, 15)) // 2019-07-15

      const props = getProps({
        isRange: true,
        default: ["2019-07-06"],
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      const { year } = getRangeDateSegments(region, "start")
      await user.click(year)

      // Click a second date — since the widget already has a single
      // default date (2019-07-06) with no end yet, this must *complete*
      // that pending range rather than start a brand-new one (see
      // AnchorDateWatcher's seedAnchor docstring in RangeDateInput.tsx).
      await user.click(
        await screen.findByLabelText("Wednesday, July 10, 2019")
      )

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2019-07-06", "2019-07-10"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("commits a one-element array after the first calendar click (anchor-only selection)", async () => {
      const user = userEvent.setup()
      // Calendar with no value/default open to the current real-world
      // month, which isn't deterministic — freeze "today" (a Friday) so
      // the calendar opens on a known page and the target cells' exact
      // accessible names (weekday included) are predictable.
      vi.setSystemTime(new Date(2024, 2, 15))

      const props = getProps({
        isRange: true,
        default: [],
        min: "2019-07-01",
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      const { year } = getRangeDateSegments(region, "start")
      await user.click(year)

      await user.click(
        await screen.findByLabelText("Wednesday, March 6, 2024")
      )

      // First click sets the anchor; RangeCalendar's onChange fires only on
      // the second click, so this commit comes from the anchor-click path.
      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2024-03-06"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })

      // Popover should still be open — a partial selection doesn't close it.
      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()

      await user.click(await screen.findByLabelText("Sunday, March 10, 2024"))

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2024-03-06", "2024-03-10"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("completes the range against an externally updated start date", async () => {
      const user = userEvent.setup()
      vi.setSystemTime(new Date(2024, 2, 15))

      const props = getProps({
        isRange: true,
        default: [],
        min: "2019-07-01",
      })
      const { rerender } = render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      await user.click(getRangeDateSegments(region, "start").year)
      await user.click(
        await screen.findByLabelText("Wednesday, March 6, 2024")
      )

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2024-03-06"],
          expect.objectContaining({ fromUser: true })
        )
      })

      const updatedElement = DateInputProto.create({
        ...props.element,
        value: ["2024-03-20"],
        setValue: true,
      })
      rerender(<DateInput {...props} element={updatedElement} />)

      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
      vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

      await user.click(await screen.findByLabelText("Sunday, March 10, 2024"))

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2024-03-10", "2024-03-20"],
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalledWith(
        props.element.id,
        ["2024-03-06", "2024-03-10"],
        expect.anything()
      )
    })

    it("starts a new range when the externally updated start date is clicked", async () => {
      const user = userEvent.setup()
      vi.setSystemTime(new Date(2024, 2, 15))

      const props = getProps({
        isRange: true,
        default: [],
        min: "2019-07-01",
      })
      const { rerender } = render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      await user.click(getRangeDateSegments(region, "start").year)
      await user.click(
        await screen.findByLabelText("Wednesday, March 6, 2024")
      )

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2024-03-06"],
          expect.objectContaining({ fromUser: true })
        )
      })

      const updatedElement = DateInputProto.create({
        ...props.element,
        value: ["2024-03-20", "2024-03-25"],
        setValue: true,
      })
      rerender(<DateInput {...props} element={updatedElement} />)

      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
      vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

      await user.click(screen.getByLabelText(/Wednesday, March 20, 2024/))

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2024-03-20"],
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalledWith(
        props.element.id,
        ["2024-03-25"],
        expect.anything()
      )
    })

    it("renders and commits a single-day range correctly (start === end)", async () => {
      const user = userEvent.setup()

      const props = getProps({
        isRange: true,
        default: [],
        value: ["2019-07-06", "2019-07-06"],
        setValue: true,
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")

      // Single-day range displays the same date in both fields
      const start = getRangeDateSegments(region, "start")
      const end = getRangeDateSegments(region, "end")
      expect(start.year).toHaveTextContent("2019")
      expect(start.month).toHaveTextContent("07")
      expect(start.day).toHaveTextContent("06")
      expect(end.year).toHaveTextContent("2019")
      expect(end.month).toHaveTextContent("07")
      expect(end.day).toHaveTextContent("06")

      // Clear button commits empty array (same as multi-day range)
      const clearButton = await screen.findByTestId("stDateInputClearButton")
      await user.click(clearButton)

      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("starts a new range when the day of a single-day range is clicked", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: ["2024-05-10", "2024-05-10"],
        min: "2024-01-01",
        max: "2024-12-31",
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      await user.click(getRangeDateSegments(region, "start").year)
      await user.click(
        await screen.findByLabelText(/Friday, May 10, 2024 selected$/)
      )

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2024-05-10"],
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
      expect(getRangeDateSegments(region, "end").day).toHaveAttribute(
        "data-placeholder",
        "true"
      )

      await user.click(screen.getByLabelText(/Monday, May 20, 2024/))

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
          props.element.id,
          ["2024-05-10", "2024-05-20"],
          expect.objectContaining({ fromUser: true })
        )
      })
    })

    it("clicking a new date in an existing complete range starts a new selection", async () => {
      const user = userEvent.setup()
      vi.setSystemTime(new Date(2019, 6, 15))

      const props = getProps({
        isRange: true,
        default: ["2019-07-06", "2019-07-08"],
        min: "2019-01-01",
        max: "2019-12-31",
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      const { year } = getRangeDateSegments(region, "start")
      await user.click(year)

      // Click July 10 — should start a new range (anchor only)
      await user.click(
        await screen.findByLabelText("Wednesday, July 10, 2019")
      )

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2019-07-10"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })

      // Calendar should still be open
      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()

      // Click July 12 — should complete the range
      await user.click(await screen.findByLabelText("Friday, July 12, 2019"))

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2019-07-10", "2019-07-12"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })

      vi.useRealTimers()
    })

    // Pressing an endpoint briefly anchors React Aria on the opposite end (so a
    // drag can move the pressed endpoint); that anchor must not be committed.
    it.each([
      {
        endpoint: "start",
        clicked: "Friday, May 10, 2024",
        secondClick: "Monday, May 20, 2024",
        oppositeEndpoint: "2024-05-20",
        expectedAnchor: "2024-05-10",
        expectedRange: ["2024-05-10", "2024-05-20"],
      },
      {
        endpoint: "end",
        clicked: "Monday, May 20, 2024",
        secondClick: "Saturday, May 25, 2024",
        oppositeEndpoint: "2024-05-10",
        expectedAnchor: "2024-05-20",
        expectedRange: ["2024-05-20", "2024-05-25"],
      },
    ])(
      "starts a new range on the clicked day when the current $endpoint is clicked",
      async ({
        clicked,
        secondClick,
        oppositeEndpoint,
        expectedAnchor,
        expectedRange,
      }) => {
        const user = userEvent.setup()
        const props = getProps({
          isRange: true,
          default: ["2024-05-10", "2024-05-20"],
          min: "2024-01-01",
          max: "2024-12-31",
        })
        render(<DateInput {...props} />)
        vi.spyOn(props.widgetMgr, "setStringArrayValue")

        const region = screen.getByTestId("stDateInput")
        await user.click(getRangeDateSegments(region, "start").year)

        await user.click(
          await screen.findByLabelText(new RegExp(`${clicked} selected$`))
        )

        await waitFor(() => {
          expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
            props.element.id,
            [expectedAnchor],
            expect.objectContaining({ fromUser: true })
          )
        })
        expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalledWith(
          props.element.id,
          [oppositeEndpoint],
          expect.anything()
        )

        await user.click(await screen.findByLabelText(secondClick))

        await waitFor(() => {
          expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
            props.element.id,
            expectedRange,
            expect.objectContaining({ fromUser: true })
          )
        })
      }
    )

    it("commits only the adjusted range when an endpoint is dragged", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: ["2024-05-10", "2024-05-20"],
        min: "2024-01-01",
        max: "2024-12-31",
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      await user.click(getRangeDateSegments(region, "start").year)

      const start = await screen.findByLabelText(
        /Friday, May 10, 2024 selected$/
      )
      const target = screen.getByLabelText("Sunday, May 5, 2024")
      await user.pointer([
        { keys: "[MouseLeft>]", target: start },
        { target },
        { keys: "[/MouseLeft]", target },
      ])

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2024-05-05", "2024-05-20"],
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(1)
    })

    it.each([
      {
        from: "start",
        source: /Friday, May 10, 2024 selected$/,
        target: /Monday, May 20, 2024 selected$/,
        anchor: "2024-05-20",
        expectedRange: ["2024-05-20", "2024-05-25"],
      },
      {
        from: "end",
        source: /Monday, May 20, 2024 selected$/,
        target: /Friday, May 10, 2024 selected$/,
        anchor: "2024-05-10",
        expectedRange: ["2024-05-10", "2024-05-25"],
      },
    ])(
      "starts a new range when the $from date is dragged onto the other endpoint",
      async ({ source, target, anchor, expectedRange }) => {
        const user = userEvent.setup()
        const props = getProps({
          isRange: true,
          default: ["2024-05-10", "2024-05-20"],
          min: "2024-01-01",
          max: "2024-12-31",
        })
        render(<DateInput {...props} />)
        const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")

        const region = screen.getByTestId("stDateInput")
        await user.click(getRangeDateSegments(region, "start").year)

        const targetDay = await screen.findByLabelText(target)
        await user.pointer([
          { keys: "[MouseLeft>]", target: screen.getByLabelText(source) },
          { target: targetDay },
          { keys: "[/MouseLeft]", target: targetDay },
        ])

        await waitFor(() => {
          expect(spy).toHaveBeenCalledWith(
            props.element.id,
            [anchor],
            expect.objectContaining({ fromUser: true })
          )
        })
        expect(spy).toHaveBeenCalledTimes(1)
        expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
        expect(getRangeDateSegments(region, "end").day).toHaveAttribute(
          "data-placeholder",
          "true"
        )

        await user.click(screen.getByLabelText(/Saturday, May 25, 2024/))

        await waitFor(() => {
          expect(spy).toHaveBeenLastCalledWith(
            props.element.id,
            expectedRange,
            expect.objectContaining({ fromUser: true })
          )
        })
        expect(spy).toHaveBeenCalledTimes(2)
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
      }
    )

    it("commits nothing when an endpoint press is released outside the calendar", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: ["2024-05-10", "2024-05-20"],
        min: "2024-01-01",
        max: "2024-12-31",
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      await user.click(getRangeDateSegments(region, "start").year)

      const start = await screen.findByLabelText(
        /Friday, May 10, 2024 selected$/
      )
      await user.pointer([
        { keys: "[MouseLeft>]", target: start },
        { target: document.body },
        { keys: "[/MouseLeft]", target: document.body },
      ])

      // The release left no anchor behind, so the next click starts a new
      // range and is the only commit.
      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
      await user.click(screen.getByLabelText(/Wednesday, May 15, 2024/))

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2024-05-15"],
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(1)
    })

    // The month/year pickers render outside the calendar, so React Aria
    // drops the anchor when they take focus.
    it("completes a range after switching year and month with the header pickers", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: ["2024-12-10", "2024-12-20"],
        min: "2024-01-01",
        max: "2025-12-31",
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      await user.click(getRangeDateSegments(region, "start").year)
      await user.click(
        await screen.findByLabelText("Saturday, December 28, 2024")
      )
      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2024-12-28"],
          expect.objectContaining({ fromUser: true })
        )
      })

      const calendar = screen.getByTestId("stDateInputCalendar")
      const yearTrigger = within(calendar).getByRole("button", {
        name: "year",
      })
      const monthTrigger = within(calendar).getByRole("button", {
        name: "month",
      })
      await user.click(yearTrigger)
      await user.click(await screen.findByRole("option", { name: "2025" }))
      expect(yearTrigger).toHaveTextContent("2025")
      await user.click(monthTrigger)
      await user.click(await screen.findByRole("option", { name: "January" }))
      expect(monthTrigger).toHaveTextContent("January")

      // The start stays anchored, so React Aria highlights days up to the
      // focused one and this label may end in " selected".
      await user.click(
        await screen.findByLabelText(/Sunday, January 5, 2025( selected)?$/)
      )

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
          props.element.id,
          ["2024-12-28", "2025-01-05"],
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalledWith(
        props.element.id,
        ["2025-01-05"],
        expect.anything()
      )
    })

    it("commits an empty array when the clear button is clicked", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: [],
        value: ["2020-01-01", "2020-01-10"],
        setValue: true,
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const clearButton = await screen.findByTestId("stDateInputClearButton")
      await user.click(clearButton)

      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("does not open the calendar when the clear button receives focus", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: [],
        value: ["2020-01-01", "2020-01-10"],
        setValue: true,
      })
      render(<DateInput {...props} />)

      act(() => {
        screen.getByRole("button", { name: "Clear dates" }).focus()
      })
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()

      await user.click(
        getRangeDateSegments(screen.getByTestId("stDateInput"), "start").year
      )
      expect(await screen.findByTestId("stDateInputCalendar")).toBeVisible()
    })

    it("commits a one-element array when only the start field is typed", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: [],
      })
      render(<DateInput {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const region = screen.getByTestId("stDateInput")
      const start = getRangeDateSegments(region, "start")
      await typeIntoSegment(user, start.year, "2020")
      await typeIntoSegment(user, start.month, "02")
      await typeIntoSegment(user, start.day, "06")

      // Close the popover to trigger commit-on-close (segment edits are
      // buffered and only committed when the popover closes).
      await user.click(document.body)

      await waitFor(() => {
        expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
          props.element.id,
          ["2020-02-06"],
          {
            formId: props.element.formId,
            fragmentId: undefined,
            fromUser: true,
          }
        )
      })
    })

    it("opens the calendar and commits a two-click range when rendered in the sidebar", async () => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: ["2019-07-06", "2019-07-08"],
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <IsSidebarContext.Provider value={true}>
          <DateInput {...props} />
        </IsSidebarContext.Provider>
      )
      vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

      await user.click(
        getRangeDateSegments(screen.getByTestId("stDateInput"), "start").year
      )
      expect(await screen.findByTestId("stDateInputCalendar")).toBeVisible()

      await user.click(screen.getByLabelText("Wednesday, July 10, 2019"))
      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
      await user.click(screen.getByLabelText("Friday, July 12, 2019"))

      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
        props.element.id,
        ["2019-07-10", "2019-07-12"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })
  })
})

describe("DateInput single-mode keyboard navigation", () => {
  const openCalendarAndGetGrid = async (
    user: ReturnType<typeof userEvent.setup>
  ): Promise<{
    calendar: HTMLElement
    gridCell: HTMLElement
    segments: { year: HTMLElement; month: HTMLElement; day: HTMLElement }
  }> => {
    const region = screen.getByTestId("stDateInput")
    const segments = getSingleDateSegments(region)
    await user.click(segments.year)
    const calendar = await screen.findByTestId("stDateInputCalendar")
    const gridCell = within(calendar).getByRole("button", {
      name: /January 20, 1970/,
    })
    return { calendar, gridCell, segments }
  }

  it("Tab from last segment focuses calendar button, then leaves and closes", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const region = screen.getByTestId("stDateInput")
    const { day } = getSingleDateSegments(region)
    const calendarButton = screen.getByTestId("stDateInputCalendarButton")

    // Focus the last segment (day)
    await user.click(day)
    // Calendar should be open
    await screen.findByTestId("stDateInputCalendar")

    // Tab from day segment moves to the calendar toggle (popover stays open)
    await user.tab()
    expect(calendarButton).toHaveFocus()
    expect(screen.getByTestId("stDateInputCalendar")).toBeInTheDocument()

    // Tab from the calendar button leaves the widget and closes the popover
    await user.tab()
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
  })

  it("Tab in calendar closes popover and returns focus to field", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const { gridCell, segments } = await openCalendarAndGetGrid(user)

    // Focus the grid cell directly (simulates mouse click on a date)
    act(() => gridCell.focus())
    expect(gridCell).toHaveFocus()

    // Tab should close the calendar and return focus to the field
    await user.tab()

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(segments.day).toHaveFocus()
  })

  it("Shift+Tab in calendar closes popover and returns focus to field", async () => {
    const user = userEvent.setup()
    // Use a value well past min so Previous month button is enabled
    render(
      <DateInput
        {...getProps({ default: ["2020-06-15"], min: "2000-01-01" })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const segments = getSingleDateSegments(region)
    await user.click(segments.year)
    const calendar = await screen.findByTestId("stDateInputCalendar")

    // Focus a header button (simulates mouse click on prev month)
    const prevMonthBtn = within(calendar).getByLabelText("Previous month")
    act(() => prevMonthBtn.focus())
    expect(prevMonthBtn).toHaveFocus()

    // Shift+Tab should close calendar and return focus to field
    await user.tab({ shift: true })
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(segments.day).toHaveFocus()
  })

  it("Escape closes calendar and returns focus to field", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const { gridCell, segments } = await openCalendarAndGetGrid(user)

    act(() => gridCell.focus())
    expect(gridCell).toHaveFocus()

    await user.keyboard("{Escape}")

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(segments.day).toHaveFocus()
  })

  it("selecting a date closes calendar and returns focus to field", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<DateInput {...props} />)

    const { calendar, segments } = await openCalendarAndGetGrid(user)

    // Click a different date in the calendar
    const otherDay = within(calendar).getByRole("button", {
      name: /January 25, 1970/,
    })
    await user.click(otherDay)

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(segments.day).toHaveFocus()
  })

  it("calendar selection writes to WidgetStateManager exactly once", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    const { calendar } = await openCalendarAndGetGrid(user)

    const otherDay = within(calendar).getByRole("button", {
      name: /January 25, 1970/,
    })
    await user.click(otherDay)

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(1)
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["1970-01-25"],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("Enter on a focused grid cell selects date and closes calendar", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const { gridCell, segments } = await openCalendarAndGetGrid(user)

    act(() => gridCell.focus())
    await user.keyboard("{Enter}")

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(segments.day).toHaveFocus()
  })

  it("calendar opens when any segment receives focus", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const region = screen.getByTestId("stDateInput")
    const { month } = getSingleDateSegments(region)

    await user.click(month)
    expect(
      await screen.findByTestId("stDateInputCalendar")
    ).toBeInTheDocument()
  })

  it("outside click closes calendar", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")

    await user.click(document.body)

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
  })

  it("still reverts an incomplete edit on close after a blur committed while the popover was closed", async () => {
    const user = userEvent.setup()
    render(
      <>
        <DateInput {...getProps()} />
        <button type="button" data-testid="outside">
          Outside
        </button>
      </>
    )
    const { day } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(day)
    await screen.findByTestId("stDateInputCalendar")
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    // Edit while closed, then blur — must not stick skipCloseCommitRef.
    await user.keyboard("{Backspace}{Backspace}25")
    fireEvent.blur(screen.getByTestId("stDateInputField"), {
      relatedTarget: screen.getByTestId("outside"),
    })
    await waitFor(() => {
      expect(
        getSingleDateSegments(screen.getByTestId("stDateInput")).day
      ).toHaveTextContent("25")
    })
    await clearSegment(
      user,
      getSingleDateSegments(screen.getByTestId("stDateInput")).year
    )
    await user.keyboard("{Escape}")
    await waitFor(() => {
      const after = getSingleDateSegments(screen.getByTestId("stDateInput"))
      expect(after.year).toHaveTextContent("1970")
      expect(after.month).toHaveTextContent("01")
      expect(after.day).toHaveTextContent("25")
    })
  })

  it("reverts an incomplete edit on blur when the calendar is already closed", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<DateInput {...props} />)

    const { day } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(day)
    await screen.findByTestId("stDateInputCalendar")
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })

    // Focus stayed on the day, so typing does not reopen the calendar.
    await user.keyboard("{Backspace}{Backspace}")
    expect(screen.queryByTestId("stDateInputCalendar")).not.toBeInTheDocument()
    const beforeBlur = getSingleDateSegments(screen.getByTestId("stDateInput"))
    expect(beforeBlur.day.textContent).toBe("dd")
    await user.click(document.body)

    const after = getSingleDateSegments(screen.getByTestId("stDateInput"))
    expect(after.day).toHaveTextContent("20")
    expect(after.year).toHaveTextContent("1970")
    expect(after.month).toHaveTextContent("01")
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
      "1970-01-20",
    ])
  })

  it("reverts unparseable segments on blur when the calendar is already closed", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<DateInput {...props} />)

    const { year } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })

    // Digits that do not parse, with the controlled date unchanged. React Aria
    // keeps that text unless the field remounts.
    year.textContent = "abcd"
    year.removeAttribute("data-placeholder")
    await user.click(document.body)

    const after = getSingleDateSegments(screen.getByTestId("stDateInput"))
    expect(after.year).toHaveTextContent("1970")
    expect(after.month).toHaveTextContent("01")
    expect(after.day).toHaveTextContent("20")
  })

  it("keeps date focus when Escape discards an incomplete year in a form", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [],
      formId: "form",
      min: "1970-01-01",
      max: "2030-12-31",
    })
    render(<DateInput {...props} />)

    const { year } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")
    await user.keyboard("2026")
    await user.keyboard("{Escape}")

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
      const after = getSingleDateSegments(screen.getByTestId("stDateInput"))
      expect(after.year).toHaveTextContent("yyyy")
      expect(screen.getByTestId("stDateInputField")).toContainElement(
        document.activeElement as HTMLElement
      )
    })
  })

  it("still receives a form submit click while an incomplete date is open", async () => {
    const user = userEvent.setup()
    const onSubmit = vi.fn()
    const props = getProps({
      default: [],
      formId: "form",
      min: "1970-01-01",
      max: "2030-12-31",
    })
    render(
      <>
        <DateInput {...props} />
        <button type="button" onClick={onSubmit}>
          Submit
        </button>
      </>
    )

    const { year } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")
    await user.keyboard("2026")
    await user.click(screen.getByRole("button", { name: "Submit" }))

    expect(onSubmit).toHaveBeenCalledTimes(1)
  })

  it("partially cleared segments revert to committed value on popover close (non-clearable)", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)

    // Clear only year and month (not day) — partial clear.
    // clearSegment clicks the segment (opening the calendar) then
    // backspaces all digits.
    await clearSegment(user, year)
    await clearSegment(user, month)
    expect(year).toHaveTextContent("yyyy")
    expect(month).toHaveTextContent("mm")
    expect(day).toHaveTextContent("20")

    // Close via Escape.
    await user.keyboard("{Escape}")

    // Calendar should close
    await waitFor(
      () => {
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
      },
      { timeout: 2000 }
    )

    // After close, segments revert to the last committed value (1970/01/20,
    // which equals the default since user hasn't changed it yet).
    await waitFor(
      () => {
        const region2 = screen.getByTestId("stDateInput")
        const refreshedSegments = getSingleDateSegments(region2)
        expect(refreshedSegments.year).toHaveTextContent("1970")
        expect(refreshedSegments.month).toHaveTextContent("01")
        expect(refreshedSegments.day).toHaveTextContent("20")
      },
      { timeout: 2000 }
    )
  })

  it("cleared segments revert to last committed value (not default) after prior selection", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)

    // Type a new date (1970/01/25) different from default (1970/01/20).
    // Typing opens the calendar; the new date commits on close.
    await typeIntoSegment(user, year, "1970")
    await typeIntoSegment(user, month, "01")
    await typeIntoSegment(user, day, "25")

    // Close via Escape — commits the typed date (1970-01-25).
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    await waitFor(() => {
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["1970-01-25"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    // Now clear all segments and close again — should revert to the
    // committed value (1970/01/25), NOT element.default (1970/01/20).
    const refreshed1 = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await clearSegment(user, refreshed1.year)
    await clearSegment(user, refreshed1.month)
    await clearSegment(user, refreshed1.day)
    await user.keyboard("{Escape}")

    await waitFor(
      () => {
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
      },
      { timeout: 2000 }
    )

    await waitFor(
      () => {
        const refreshed2 = getSingleDateSegments(
          screen.getByTestId("stDateInput")
        )
        expect(refreshed2.year).toHaveTextContent("1970")
        expect(refreshed2.month).toHaveTextContent("01")
        expect(refreshed2.day).toHaveTextContent("25")
      },
      { timeout: 2000 }
    )
  })

  it("arrow keys navigate between days in the calendar grid", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const { gridCell } = await openCalendarAndGetGrid(user)

    // Focus the selected cell (Jan 20, 1970)
    act(() => gridCell.focus())
    expect(gridCell).toHaveFocus()

    // Arrow right → Jan 21
    await user.keyboard("{ArrowRight}")
    const jan21 = screen.getByRole("button", { name: /January 21, 1970/ })
    expect(jan21).toHaveFocus()

    // Arrow down → Jan 28 (one week forward)
    await user.keyboard("{ArrowDown}")
    const jan28 = screen.getByRole("button", { name: /January 28, 1970/ })
    expect(jan28).toHaveFocus()

    // Arrow left → Jan 27
    await user.keyboard("{ArrowLeft}")
    const jan27 = screen.getByRole("button", { name: /January 27, 1970/ })
    expect(jan27).toHaveFocus()
  })

  it("calendar shows current month (not stale previous date) after clear", async () => {
    const user = userEvent.setup()
    // Make widget clearable
    const props = getProps({
      default: [],
      value: ["1970-01-20"],
      setValue: true,
      min: "1970-01-01",
    })
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)

    // Open calendar — should show January 1970 initially.
    await user.click(year)
    const calendar = await screen.findByTestId("stDateInputCalendar")
    expect(
      within(calendar).getByRole("button", { name: /January 20, 1970/ })
    ).toBeInTheDocument()

    // Close calendar and clear the date via the clear button.
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })

    const clearButton = screen.getByTestId("stDateInputClearButton")
    await user.click(clearButton)

    // Reopen the calendar by clicking the (now placeholder) segment.
    const region2 = screen.getByTestId("stDateInput")
    const segments2 = getSingleDateSegments(region2)
    await user.click(segments2.year)
    const calendar2 = await screen.findByTestId("stDateInputCalendar")

    // The calendar should NOT show January 1970 anymore — it should have
    // reset to today's month
    expect(
      within(calendar2).queryByRole("button", { name: /January 20, 1970/ })
    ).not.toBeInTheDocument()
  })
})

describe("DateInput single-mode active calendar (Alt+ArrowDown)", () => {
  it("Alt+ArrowDown opens calendar in active mode with focus on grid cell", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")

    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    await waitFor(() => {
      const calendar = screen.getByTestId("stDateInputCalendar")
      expect(calendar).toHaveAttribute("role", "dialog")
      // Focus should be inside the calendar grid
      const focused = document.activeElement
      expect(calendar.contains(focused)).toBe(true)
      expect(focused?.getAttribute("tabindex")).toBe("0")
    })
    expect(screen.getByTestId("stDateInputCalendar")).toHaveAttribute(
      "aria-modal",
      "true"
    )
  })

  it("Alt+ArrowDown opens calendar even if popover was closed", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)

    // Focus and close the popover via Tab
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")
    // Close by tabbing through all segments, the calendar button, and out
    await user.tab() // to month
    await user.tab() // to day
    await user.tab() // to calendar button
    await user.tab() // leaves widget, closes popover
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })

    // Go back to the field and press Alt+ArrowDown
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    await waitFor(() => {
      const calendar = screen.getByTestId("stDateInputCalendar")
      expect(calendar).toHaveAttribute("role", "dialog")
    })
  })

  it("Tab cycles within active calendar without closing", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({ default: ["2020-06-15"], min: "2000-01-01" })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")

    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    await waitFor(() => {
      const calendar = screen.getByTestId("stDateInputCalendar")
      expect(calendar).toHaveAttribute("role", "dialog")
    })

    // Tab should cycle within the calendar, not close it
    await user.tab()
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
    await user.tab()
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
    await user.tab()
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
  })

  it("Shift+Tab cycles backward within the active calendar", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({ default: ["2020-06-15"], min: "2000-01-01" })}
      />
    )

    const { year } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    const calendar = screen.getByTestId("stDateInputCalendar")
    const selectedDay = screen.getByRole("button", { name: /June 15, 2020/ })
    await waitFor(() => {
      expect(selectedDay).toHaveFocus()
    })

    const prevMonthBtn = within(calendar).getByLabelText("Previous month")
    act(() => prevMonthBtn.focus())

    // From the first control, Shift+Tab wraps to the focused day cell.
    await user.tab({ shift: true })
    expect(selectedDay).toHaveFocus()

    // From the day cell, it moves back to the header's last control.
    await user.tab({ shift: true })
    expect(within(calendar).getByLabelText("Next month")).toHaveFocus()
    expect(calendar).toBeVisible()
    expect(year).not.toHaveFocus()
  })

  it("Alt+ArrowDown opens the active calendar after Escape closed it", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const { day } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(day)
    await screen.findByTestId("stDateInputCalendar")
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(day).toHaveFocus()

    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    const calendar = await screen.findByTestId("stDateInputCalendar")
    expect(calendar).toHaveAttribute("role", "dialog")
    await waitFor(() => {
      expect(calendar).toContainElement(document.activeElement as HTMLElement)
    })
    expect(day).not.toHaveFocus()
  })

  it("Escape from active calendar returns focus to originating segment", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const region = screen.getByTestId("stDateInput")
    const { month } = getSingleDateSegments(region)

    // Focus the month segment specifically
    await user.click(month)
    await screen.findByTestId("stDateInputCalendar")

    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    await waitFor(() => {
      const calendar = screen.getByTestId("stDateInputCalendar")
      expect(calendar).toHaveAttribute("role", "dialog")
    })

    // Escape should close and return focus to the month segment
    await user.keyboard("{Escape}")

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(month).toHaveFocus()
  })

  it("selecting a date in active mode closes and returns focus to originating segment", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { month } = getSingleDateSegments(region)

    await user.click(month)
    const calendar = await screen.findByTestId("stDateInputCalendar")

    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    await waitFor(() => {
      expect(calendar).toHaveAttribute("role", "dialog")
      expect(calendar.contains(document.activeElement)).toBe(true)
    })

    // Navigate to a different date and select it
    await user.keyboard("{ArrowRight}")
    await user.keyboard("{Enter}")

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(month).toHaveFocus()
  })

  it("passive mode Tab goes to calendar button then closes on second Tab", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const region = screen.getByTestId("stDateInput")
    const { day } = getSingleDateSegments(region)
    const calendarButton = screen.getByTestId("stDateInputCalendarButton")

    await user.click(day)
    await screen.findByTestId("stDateInputCalendar")

    // Calendar should NOT be in dialog mode
    const calendar = screen.getByTestId("stDateInputCalendar")
    expect(calendar).not.toHaveAttribute("role", "dialog")
    expect(calendar).not.toHaveAttribute("aria-modal")

    // Tab from day focuses the calendar toggle without entering active mode
    await user.tab()
    expect(calendarButton).toHaveFocus()
    expect(screen.getByTestId("stDateInputCalendar")).not.toHaveAttribute(
      "role",
      "dialog"
    )

    // Tab from the calendar button leaves and closes
    await user.tab()
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
  })

  it("clicking back into the field exits active mode", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)
    const { year, day } = getSingleDateSegments(
      screen.getByTestId("stDateInput")
    )

    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")
    await waitFor(() => {
      expect(screen.getByTestId("stDateInputCalendar")).toHaveAttribute(
        "role",
        "dialog"
      )
    })
    // Let pending rAF focus moves land before clicking.
    for (let i = 0; i < 3; i++) {
      await act(
        async () =>
          new Promise<void>(r => {
            requestAnimationFrame(() => {
              r()
            })
          })
      )
    }

    await user.click(day)
    // Let any rAF re-steal attempt land.
    for (let i = 0; i < 3; i++) {
      await act(
        async () =>
          new Promise<void>(r => {
            requestAnimationFrame(() => {
              r()
            })
          })
      )
    }
    expect(day).toHaveFocus()
    expect(screen.getByTestId("stDateInputCalendar")).not.toHaveAttribute(
      "role",
      "dialog"
    )

    // Close by tabbing past the calendar button, then re-open by click: must
    // stay passive.
    await user.tab()
    await user.tab()
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    const refreshed = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(refreshed.day)
    await screen.findByTestId("stDateInputCalendar")
    for (let i = 0; i < 3; i++) {
      await act(
        async () =>
          new Promise<void>(r => {
            requestAnimationFrame(() => {
              r()
            })
          })
      )
    }
    expect(refreshed.day).toHaveFocus()
  })

  it("has aria-keyshortcuts on wrapper", () => {
    render(<DateInput {...getProps()} />)
    expect(screen.getByTestId("stDateInputField")).toHaveAttribute(
      "aria-keyshortcuts",
      "Alt+ArrowDown"
    )
  })

  it("puts popup ARIA on the calendar button, not the field wrapper", () => {
    render(<DateInput {...getProps()} />)
    const field = screen.getByTestId("stDateInputField")
    expect(field).not.toHaveAttribute("aria-expanded")
    expect(field).not.toHaveAttribute("aria-haspopup")
    expect(field).not.toHaveAttribute("aria-controls")

    const calendarButton = screen.getByTestId("stDateInputCalendarButton")
    expect(calendarButton).toHaveAttribute("aria-label", "Choose date")
    expect(calendarButton).toHaveAttribute("aria-haspopup", "dialog")
    expect(calendarButton).toHaveAttribute("aria-expanded", "false")
    expect(calendarButton).not.toHaveAttribute("aria-controls")
    expect(calendarButton).not.toHaveAttribute("tabIndex", "-1")
  })

  it("calendar button opens active calendar and toggles aria-expanded", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const calendarButton = screen.getByTestId("stDateInputCalendarButton")
    await user.click(calendarButton)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    expect(calendar).toHaveAttribute("role", "dialog")
    expect(calendarButton).toHaveAttribute("aria-expanded", "true")
    expect(calendarButton).toHaveAttribute("aria-controls")

    await user.click(calendarButton)
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(calendarButton).toHaveAttribute("aria-expanded", "false")
    expect(calendarButton).not.toHaveAttribute("aria-controls")
  })

  it("commits typed segment edits when the calendar button closes the dialog", async () => {
    const user = userEvent.setup()
    const props = getProps()
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    spy.mockClear()

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)
    await typeIntoSegment(user, year, "2020")
    await typeIntoSegment(user, month, "02")
    await typeIntoSegment(user, day, "06")

    const calendarButton = screen.getByTestId("stDateInputCalendarButton")
    await user.click(calendarButton)
    await waitFor(() => {
      expect(screen.getByTestId("stDateInputCalendar")).toHaveAttribute(
        "role",
        "dialog"
      )
    })
    await user.click(calendarButton)

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(props.element.id, [newDateWire], {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
      })
    })
  })

  it("Escape after a pointer-opened calendar restores focus to the calendar button", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const calendarButton = screen.getByTestId("stDateInputCalendarButton")
    await user.click(calendarButton)
    await screen.findByTestId("stDateInputCalendar")

    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(calendarButton).toHaveFocus()
  })

  it("Escape on the focused calendar button keeps focus on the toggle", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const { year } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")

    const calendarButton = screen.getByTestId("stDateInputCalendarButton")
    act(() => {
      calendarButton.focus()
    })
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(calendarButton).toHaveFocus()
  })

  it("passive preview does not set aria-expanded on the calendar button", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const { year } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")

    const calendarButton = screen.getByTestId("stDateInputCalendarButton")
    expect(calendarButton).toHaveAttribute("aria-expanded", "false")
    expect(calendarButton).not.toHaveAttribute("aria-controls")
    expect(screen.getByTestId("stDateInputCalendar")).not.toHaveAttribute(
      "role",
      "dialog"
    )
  })
})

describe("DateInput range-mode active calendar (Alt+ArrowDown)", () => {
  /** Renders a 2019-07-06 – 2019-07-08 range and enters the active calendar
   * from the start year segment, which moves focus to the start date. */
  const enterActiveCalendarFromStartYear = async (
    user: ReturnType<typeof userEvent.setup>
  ): Promise<HTMLElement> => {
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )
    const { year } = getRangeDateSegments(
      screen.getByTestId("stDateInput"),
      "start"
    )
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /July 6, 2019/ })
      ).toHaveFocus()
    })
    return year
  }

  it("puts popup ARIA on the calendar button, not the field wrapper", () => {
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )
    const field = screen.getByTestId("stDateInputField")
    expect(field).not.toHaveAttribute("aria-expanded")
    expect(field).not.toHaveAttribute("aria-haspopup")
    expect(field).not.toHaveAttribute("aria-controls")

    const calendarButton = screen.getByTestId("stDateInputCalendarButton")
    expect(calendarButton).toHaveAttribute("aria-label", "Choose date range")
    expect(calendarButton).toHaveAttribute("aria-haspopup", "dialog")
    expect(calendarButton).toHaveAttribute("aria-expanded", "false")
    expect(calendarButton).not.toHaveAttribute("aria-controls")
    expect(calendarButton).not.toHaveAttribute("tabIndex", "-1")
  })

  it("calendar button opens active calendar and toggles aria-expanded", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )

    const calendarButton = screen.getByTestId("stDateInputCalendarButton")
    await user.click(calendarButton)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    expect(calendar).toHaveAttribute("role", "dialog")
    expect(calendarButton).toHaveAttribute("aria-expanded", "true")
    expect(calendarButton).toHaveAttribute("aria-controls")

    await user.click(calendarButton)
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(calendarButton).toHaveAttribute("aria-expanded", "false")
    expect(calendarButton).not.toHaveAttribute("aria-controls")
  })

  it("commits typed segment edits when the calendar button closes the dialog", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
      min: "2019-01-01",
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    spy.mockClear()

    const region = screen.getByTestId("stDateInput")
    const start = getRangeDateSegments(region, "start")
    const end = getRangeDateSegments(region, "end")
    await typeIntoSegment(user, start.year, "2021")
    await typeIntoSegment(user, start.month, "02")
    await typeIntoSegment(user, start.day, "07")
    await typeIntoSegment(user, end.year, "2021")
    await typeIntoSegment(user, end.month, "02")
    await typeIntoSegment(user, end.day, "09")

    const calendarButton = screen.getByTestId("stDateInputCalendarButton")
    await user.click(calendarButton)
    await waitFor(() => {
      expect(screen.getByTestId("stDateInputCalendar")).toHaveAttribute(
        "role",
        "dialog"
      )
    })
    await user.click(calendarButton)

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2021-02-07", "2021-02-09"],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: true,
        }
      )
    })
  })

  it("discards an end-only date when the calendar button closes the dialog", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: [],
      min: "1970-01-01",
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    spy.mockClear()

    const end = getRangeDateSegments(screen.getByTestId("stDateInput"), "end")
    await typeIntoSegment(user, end.year, "2020")
    await typeIntoSegment(user, end.month, "01")
    await typeIntoSegment(user, end.day, "10")
    expect(end.day).toHaveTextContent("10")

    const calendarButton = screen.getByTestId("stDateInputCalendarButton")
    await user.click(calendarButton)
    await waitFor(() => {
      expect(screen.getByTestId("stDateInputCalendar")).toHaveAttribute(
        "role",
        "dialog"
      )
    })
    await user.click(calendarButton)

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(end.year).toHaveAttribute("data-placeholder", "true")
    expect(end.month).toHaveAttribute("data-placeholder", "true")
    expect(end.day).toHaveAttribute("data-placeholder", "true")
    expect(spy).not.toHaveBeenCalled()
  })

  it("Escape on the focused calendar button keeps focus on the toggle", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )

    const { year } = getRangeDateSegments(
      screen.getByTestId("stDateInput"),
      "start"
    )
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")

    const calendarButton = screen.getByTestId("stDateInputCalendarButton")
    act(() => {
      calendarButton.focus()
    })
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(calendarButton).toHaveFocus()
  })

  it("Alt+ArrowDown from start field segment enters active calendar", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")

    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    await waitFor(() => {
      expect(screen.getByTestId("stDateInputCalendar")).toHaveAttribute(
        "role",
        "dialog"
      )
    })
    expect(screen.getByTestId("stDateInputCalendar")).toHaveAttribute(
      "aria-modal",
      "true"
    )
  })

  it("Alt+ArrowDown from end field segment enters active calendar", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { day } = getRangeDateSegments(region, "end")
    await user.click(day)
    await screen.findByTestId("stDateInputCalendar")

    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    await waitFor(() => {
      const calendar = screen.getByTestId("stDateInputCalendar")
      expect(calendar).toHaveAttribute("role", "dialog")
    })
  })

  it("Tab cycles through calendar + quick select in active mode", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")
    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")

    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    await waitFor(() => {
      const calendar = screen.getByTestId("stDateInputCalendar")
      expect(calendar).toHaveAttribute("role", "dialog")
    })

    // Tab multiple times — should stay within the calendar
    for (let i = 0; i < 6; i++) {
      await user.tab()
      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
    }
  })

  it("Escape from active range calendar returns to originating segment", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { month } = getRangeDateSegments(region, "end")
    await user.click(month)
    await screen.findByTestId("stDateInputCalendar")

    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    await waitFor(() => {
      const calendar = screen.getByTestId("stDateInputCalendar")
      expect(calendar).toHaveAttribute("role", "dialog")
    })

    await user.keyboard("{Escape}")

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(month).toHaveFocus()
  })

  it("Alt+ArrowDown reopens a closed range calendar in active mode", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )

    const day = await closeCalendarFromEndDay(user)

    await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

    const calendar = await screen.findByTestId("stDateInputCalendar")
    expect(calendar).toHaveAttribute("role", "dialog")
    await waitFor(() => {
      expect(calendar).toContainElement(document.activeElement as HTMLElement)
    })
    expect(day).not.toHaveFocus()
    expect(screen.getByTestId("stDateInputCalendarButton")).toHaveAttribute(
      "aria-expanded",
      "true"
    )
  })

  it("Shift+Tab from the first calendar control wraps focus to the last one", async () => {
    const user = userEvent.setup()
    const year = await enterActiveCalendarFromStartYear(user)

    const calendar = screen.getByTestId("stDateInputCalendar")
    const prevMonthBtn = within(calendar).getByLabelText("Previous month")
    act(() => prevMonthBtn.focus())

    await user.tab({ shift: true })

    expect(
      within(calendar).getByLabelText("Quick select a date range")
    ).toHaveFocus()
    expect(year).not.toHaveFocus()
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
  })

  it("Shift+Tab from the last calendar control moves focus to the previous one", async () => {
    const user = userEvent.setup()
    await enterActiveCalendarFromStartYear(user)

    const calendar = screen.getByTestId("stDateInputCalendar")
    const quickSelect = within(calendar).getByLabelText(
      "Quick select a date range"
    )
    act(() => quickSelect.focus())

    await user.tab({ shift: true })

    expect(screen.getByRole("button", { name: /July 6, 2019/ })).toHaveFocus()
    expect(quickSelect).not.toHaveFocus()
    expect(calendar).toBeVisible()
  })

  it("arrow keys move focus between days in the active range calendar", async () => {
    const user = userEvent.setup()
    await enterActiveCalendarFromStartYear(user)

    await user.keyboard("{ArrowRight}")
    expect(screen.getByRole("button", { name: /July 7, 2019/ })).toHaveFocus()

    await user.keyboard("{ArrowDown}")
    expect(screen.getByRole("button", { name: /July 14, 2019/ })).toHaveFocus()
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
  })
})

describe("DateInput single-mode paste handling", () => {
  it("pasting a full date string updates the value", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)

    await user.click(year)
    await user.paste("2024/03/15")

    await waitFor(() => {
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        "1",
        ["2024-03-15"],
        expect.objectContaining({ fromUser: true })
      )
    })
  })

  it("paste is ignored when widget is disabled", async () => {
    const user = userEvent.setup()
    const props = getProps({}, { disabled: true })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")

    // Disabled segments cannot be clicked/focused, so we paste on the
    // wrapper directly. The handler should bail on `if (disabled) return`.
    const field = within(region).getByTestId("stDateInputField")
    act(() => {
      field.focus()
    })

    // Record call count before paste
    const callsBefore = (
      props.widgetMgr.setStringArrayValue as ReturnType<typeof vi.fn>
    ).mock.calls.length
    await user.paste("2024/03/15")

    // No new calls after paste
    const callsAfter = (
      props.widgetMgr.setStringArrayValue as ReturnType<typeof vi.fn>
    ).mock.calls.length
    expect(callsAfter).toBe(callsBefore)
  })

  it("pasting an invalid date is rejected", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)

    await user.click(year)
    await user.paste("not-a-date")

    // Value should remain unchanged — no new call after the initial mount
    await waitFor(() => {
      const calls = (
        props.widgetMgr.setStringArrayValue as ReturnType<typeof vi.fn>
      ).mock.calls
      // The only call should be the initial mount with the default value
      const dateValues = calls.map(c => c[1])
      expect(
        dateValues.every(
          v => JSON.stringify(v) === JSON.stringify([originalDateWire])
        )
      ).toBe(true)
    })
  })

  it("pasting an out-of-range segment value is rejected", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { day } = getSingleDateSegments(region)

    await user.click(day)
    await user.paste("99")

    await waitFor(() => {
      const calls = (
        props.widgetMgr.setStringArrayValue as ReturnType<typeof vi.fn>
      ).mock.calls
      const dateValues = calls.map(c => c[1])
      expect(
        dateValues.every(
          v => JSON.stringify(v) === JSON.stringify([originalDateWire])
        )
      ).toBe(true)
    })
  })

  it.each([
    { segment: "day", text: "25", expected: "1970-01-25" },
    { segment: "month", text: "6", expected: "1970-06-20" },
    { segment: "year", text: "2021", expected: "2021-01-20" },
  ] as const)(
    "pasting digits into the $segment segment changes only that part",
    async ({ segment, text, expected }) => {
      const user = userEvent.setup()
      const props = getProps()
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateInput {...props} />)
      spy.mockClear()

      const segments = getSingleDateSegments(screen.getByTestId("stDateInput"))
      await user.click(segments[segment])
      await user.paste(text)

      expect(spy).toHaveBeenCalledExactlyOnceWith(
        props.element.id,
        [expected],
        expect.objectContaining({ fromUser: true })
      )
    }
  )

  it("rejects a pasted day that does not exist in the displayed month", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: ["2020-02-10"] })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    spy.mockClear()

    const { day } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(day)
    await user.paste("30")

    expect(spy).not.toHaveBeenCalled()
    expect(day).toHaveTextContent("10")
  })

  it("ignores a paste into a focused segment once the widget is disabled", async () => {
    const user = userEvent.setup()
    const props = getProps()
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { rerender } = render(<DateInput {...props} />)

    const { year, month, day } = getSingleDateSegments(
      screen.getByTestId("stDateInput")
    )
    await user.click(year)
    rerender(<DateInput {...props} disabled />)
    expect(year).toHaveFocus()
    spy.mockClear()

    await user.paste("2024/03/15")

    expect(spy).not.toHaveBeenCalled()
    expect(year).toHaveTextContent("1970")
    expect(month).toHaveTextContent("01")
    expect(day).toHaveTextContent("20")
  })
})

describe("DateInput range-mode paste handling", () => {
  it("pasting a full date into the start field updates the value", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")

    await user.click(year)
    await user.paste("2024/03/15")

    // Sorted: pasted start (2024-03-15) > existing end (2019-07-08)
    await waitFor(() => {
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        "1",
        ["2019-07-08", "2024-03-15"],
        expect.objectContaining({ fromUser: true })
      )
    })
  })

  it("pasting a full date into the end field updates the value", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "end")

    await user.click(year)
    await user.paste("2024/12/25")

    await waitFor(() => {
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        "1",
        ["2019-07-06", "2024-12-25"],
        expect.objectContaining({ fromUser: true })
      )
    })
  })

  it("pasting a full range string into the start field updates both values", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")

    await user.click(year)
    await user.paste("2024/03/06 – 2024/03/08")

    await waitFor(() => {
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        "1",
        ["2024-03-06", "2024-03-08"],
        expect.objectContaining({ fromUser: true })
      )
    })
  })

  it("sorts a reversed range paste before committing", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")

    await user.click(year)
    await user.paste("2024/03/08 – 2024/03/06")

    await waitFor(() => {
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        "1",
        ["2024-03-06", "2024-03-08"],
        expect.objectContaining({ fromUser: true })
      )
    })
  })

  it.each([
    { label: "an existing range", default: ["2019-07-06", "2019-07-08"] },
    { label: "an empty range", default: [] },
  ])(
    "pasting a full range string into the end field replaces $label",
    async ({ default: defaultValue }) => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: defaultValue,
        min: "2019-01-01",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateInput {...props} />)
      spy.mockClear()

      const region = screen.getByTestId("stDateInput")
      const start = getRangeDateSegments(region, "start")
      const end = getRangeDateSegments(region, "end")

      await user.click(end.year)
      await user.paste("2024/03/06 – 2024/03/08")

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2024-03-06", "2024-03-08"],
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(start.day).toHaveTextContent("06")
      expect(end.year).toHaveTextContent("2024")
      expect(end.day).toHaveTextContent("08")
    }
  )

  it("pasting a single full date into the end field only changes the end date", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    spy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await user.click(getRangeDateSegments(region, "end").year)
    await user.paste("2019/07/20")

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2019-07-06", "2019-07-20"],
        expect.objectContaining({ fromUser: true })
      )
    })
    expect(getRangeDateSegments(region, "start").day).toHaveTextContent("06")
  })

  it("pasting an out-of-range range does not commit", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
      min: "2019-07-01",
      max: "2019-12-31",
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")

    await user.click(year)
    await user.paste("2024/03/06 – 2024/03/08")

    await screen.findByTestId("stTooltipErrorHoverTarget")
    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()
  })

  it("paste is ignored when range widget is disabled", async () => {
    const user = userEvent.setup()
    const props = getProps(
      { isRange: true, default: ["2019-07-06", "2019-07-08"] },
      { disabled: true }
    )
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const field = within(region).getByTestId("stDateInputField")
    act(() => {
      field.focus()
    })

    const callsBefore = (
      props.widgetMgr.setStringArrayValue as ReturnType<typeof vi.fn>
    ).mock.calls.length
    await user.paste("2024/03/15")

    const callsAfter = (
      props.widgetMgr.setStringArrayValue as ReturnType<typeof vi.fn>
    ).mock.calls.length
    expect(callsAfter).toBe(callsBefore)
  })

  it("ignores a paste into a focused segment once the range widget is disabled", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { rerender } = render(<DateInput {...props} />)

    const start = getRangeDateSegments(
      screen.getByTestId("stDateInput"),
      "start"
    )
    await user.click(start.year)
    rerender(<DateInput {...props} disabled />)
    expect(start.year).toHaveFocus()
    spy.mockClear()

    await user.paste("2024/03/15")

    expect(spy).not.toHaveBeenCalled()
    expect(start.year).toHaveTextContent("2019")
    expect(start.month).toHaveTextContent("07")
    expect(start.day).toHaveTextContent("06")
  })

  it("pasting an invalid date into a range field is rejected", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")

    await user.click(year)
    await user.paste("not-a-date")

    await waitFor(() => {
      const calls = (
        props.widgetMgr.setStringArrayValue as ReturnType<typeof vi.fn>
      ).mock.calls
      const dateValues = calls.map(c => c[1])
      expect(
        dateValues.every(
          v =>
            JSON.stringify(v) === JSON.stringify(["2019-07-06", "2019-07-08"])
        )
      ).toBe(true)
    })
  })

  it.each([
    {
      part: "start",
      segment: "month",
      text: "05",
      expected: ["2019-05-06", "2019-07-08"],
    },
    {
      part: "end",
      segment: "day",
      text: "20",
      expected: ["2019-07-06", "2019-07-20"],
    },
  ] as const)(
    "pasting digits into the $part $segment segment replaces only that segment",
    async ({ part, segment, text, expected }) => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: ["2019-07-06", "2019-07-08"],
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateInput {...props} />)
      spy.mockClear()

      const segments = getRangeDateSegments(
        screen.getByTestId("stDateInput"),
        part
      )
      await user.click(segments[segment])
      await user.paste(text)

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          expected,
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(segments[segment]).toHaveTextContent(text)
      expect(segments.year).toHaveTextContent("2019")
    }
  )

  it("fills an empty end date from the start date when a day segment is pasted", async () => {
    const user = userEvent.setup()
    const props = getProps({ isRange: true, default: ["2019-07-06"] })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    spy.mockClear()

    const end = getRangeDateSegments(screen.getByTestId("stDateInput"), "end")
    expect(end.day).toHaveAttribute("data-placeholder", "true")
    await user.click(end.day)
    await user.paste("20")

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2019-07-06", "2019-07-20"],
        expect.objectContaining({ fromUser: true })
      )
    })
    expect(end.year).toHaveTextContent("2019")
    expect(end.month).toHaveTextContent("07")
    expect(end.day).toHaveTextContent("20")
  })

  it("fills an empty start date from the min date when a day segment is pasted", async () => {
    const user = userEvent.setup()
    const props = getProps({ isRange: true, default: [], min: "2019-07-01" })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    spy.mockClear()

    const region = screen.getByTestId("stDateInput")
    const start = getRangeDateSegments(region, "start")
    expect(start.day).toHaveAttribute("data-placeholder", "true")
    await user.click(start.day)
    await user.paste("20")

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2019-07-20"],
        expect.objectContaining({ fromUser: true })
      )
    })
    expect(start.year).toHaveTextContent("2019")
    expect(start.month).toHaveTextContent("07")
    expect(start.day).toHaveTextContent("20")
    expect(getRangeDateSegments(region, "end").day).toHaveAttribute(
      "data-placeholder",
      "true"
    )
  })

  it.each([
    ["a day that does not exist in the month", "day", "31", "08"],
    ["an out-of-range month", "month", "13", "02"],
  ] as const)(
    "rejects pasting %s into an end segment",
    async (_label, segment, text, unchangedText) => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: ["2019-02-06", "2019-02-08"],
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateInput {...props} />)
      spy.mockClear()

      const end = getRangeDateSegments(
        screen.getByTestId("stDateInput"),
        "end"
      )
      await user.click(end[segment])
      await user.paste(text)

      expect(spy).not.toHaveBeenCalled()
      expect(end[segment]).toHaveTextContent(unchangedText)
      expect(end[segment]).not.toHaveTextContent(text)

      await user.click(document.body)
      expect(spy).not.toHaveBeenCalled()
      expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
        "2019-02-06",
        "2019-02-08",
      ])
    }
  )

  it("ignores a paste into the end field while the start field is empty", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: [],
      min: "1970-01-01",
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    spy.mockClear()

    const end = getRangeDateSegments(screen.getByTestId("stDateInput"), "end")
    await user.click(end.year)
    await user.paste("2020/01/10")

    expect(spy).not.toHaveBeenCalled()
    expect(end.year).toHaveAttribute("data-placeholder", "true")
    expect(end.month).toHaveAttribute("data-placeholder", "true")
    expect(end.day).toHaveAttribute("data-placeholder", "true")

    await user.click(document.body)
    expect(spy).not.toHaveBeenCalled()
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([])
  })
})

describe("DateInput copy handling", () => {
  it("copies a single date in the widget format", () => {
    const props = getProps({
      default: ["2026-11-01"],
      min: "2026-01-01",
      format: "DD.MM.YYYY",
    })
    render(<DateInput {...props} />)

    const { day } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    const copied = fireCopyEvent(day)

    expect(copied.text).toBe("01.11.2026")
    expect(copied.defaultPrevented).toBe(true)
  })

  it("copies a range as start – end in the widget format", () => {
    const props = getProps({
      isRange: true,
      default: ["2026-11-01", "2026-11-30"],
      min: "2026-01-01",
      format: "DD.MM.YYYY",
    })
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    expect(fireCopyEvent(getRangeDateSegments(region, "start").day).text).toBe(
      "01.11.2026 – 30.11.2026"
    )
    expect(fireCopyEvent(getRangeDateSegments(region, "end").day).text).toBe(
      "01.11.2026 – 30.11.2026"
    )
  })

  it("copies only the start date of a range without an end date", () => {
    const props = getProps({ isRange: true, default: ["2019-07-06"] })
    render(<DateInput {...props} />)

    const copied = fireCopyEvent(
      getRangeDateSegments(screen.getByTestId("stDateInput"), "start").day
    )

    expect(copied.text).toBe("2019/07/06")
  })

  it("leaves the default copy alone when a single date is partially cleared", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: ["2026-11-01"], min: "2026-01-01" })
    render(<DateInput {...props} />)

    const { day } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await clearSegment(user, day)
    const copied = fireCopyEvent(day)

    expect(copied.text).toBeNull()
    expect(copied.defaultPrevented).toBe(false)
  })

  it.each(["start", "end"] as const)(
    "leaves the default copy alone when the range %s date is partially cleared",
    async which => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: ["2026-11-01", "2026-11-30"],
        min: "2026-01-01",
      })
      render(<DateInput {...props} />)

      const region = screen.getByTestId("stDateInput")
      const { day } = getRangeDateSegments(region, which)
      await clearSegment(user, day)
      const copied = fireCopyEvent(day)

      expect(copied.text).toBeNull()
      expect(copied.defaultPrevented).toBe(false)
    }
  )

  it.each([
    { label: "single", isRange: false },
    { label: "range", isRange: true },
  ])(
    "leaves the default copy alone when the $label field is empty",
    ({ isRange }) => {
      const props = getProps({ isRange, default: [], min: "2019-01-01" })
      render(<DateInput {...props} />)

      const region = screen.getByTestId("stDateInput")
      const day = isRange
        ? getRangeDateSegments(region, "start").day
        : getSingleDateSegments(region).day
      const copied = fireCopyEvent(day)

      expect(copied.text).toBeNull()
      expect(copied.defaultPrevented).toBe(false)
    }
  )
})

describe("DateInput focus from field wrapper", () => {
  it("focuses a range segment when the separator is pressed", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps({ isRange: true })} />)
    const region = screen.getByTestId("stDateInput")
    expect(document.body).toHaveFocus()

    await user.click(within(region).getByText("–"))

    expect(document.activeElement).toHaveAttribute("role", "spinbutton")
    expect(region).toContainElement(document.activeElement as HTMLElement)
  })

  it("focuses a segment when the single field wrapper is pressed", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)
    const region = screen.getByTestId("stDateInput")
    expect(document.body).toHaveFocus()

    await user.click(within(region).getByTestId("stDateInputField"))

    expect(document.activeElement).toHaveAttribute("role", "spinbutton")
  })

  it("does not focus a segment when the disabled field is pressed", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps({ isRange: true }, { disabled: true })} />)
    const region = screen.getByTestId("stDateInput")

    await user.click(within(region).getByText("–"))

    expect(document.activeElement).not.toHaveAttribute("role", "spinbutton")
  })
})

describe("DateInput passive preview leave (single and range)", () => {
  const modes = [
    {
      mode: "single",
      props: (): ReturnType<typeof getProps> => getProps(),
      getDay: (r: HTMLElement): HTMLElement => getSingleDateSegments(r).day,
      nextDayName: /January 21, 1970/,
    },
    {
      mode: "range",
      props: (): ReturnType<typeof getProps> =>
        getProps({ isRange: true, default: ["2019-07-06", "2019-07-08"] }),
      getDay: (r: HTMLElement): HTMLElement =>
        getRangeDateSegments(r, "end").day,
      nextDayName: /July 9, 2019/,
    },
  ] as const

  it.each(modes)(
    "pointerdown stays open; Safari skip-button Tab closes outside ($mode)",
    async ({ props, getDay, nextDayName }) => {
      const user = userEvent.setup()
      const widgetProps = props()
      vi.spyOn(widgetProps.widgetMgr, "setStringArrayValue")
      render(
        <>
          <button type="button" data-testid="outside">
            Outside
          </button>
          <DateInput {...widgetProps} />
        </>
      )

      const lastSegment = getDay(screen.getByTestId("stDateInput"))
      await user.click(lastSegment)
      const calendar = await screen.findByTestId("stDateInputCalendar")
      const nextDay = within(calendar).getByRole("button", {
        name: nextDayName,
      })
      /* eslint-disable testing-library/prefer-user-event */
      fireEvent.pointerDown(nextDay)
      fireEvent.blur(screen.getByTestId("stDateInputField"), {
        relatedTarget: null,
      })
      /* eslint-enable testing-library/prefer-user-event */
      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()

      await user.click(nextDay)
      await waitFor(() => {
        expect(widgetProps.widgetMgr.setStringArrayValue).toHaveBeenCalled()
      })

      // rAF leave (park-on-grid covered in focusLeave.test.ts).
      await user.click(getDay(screen.getByTestId("stDateInput")))
      await screen.findByTestId("stDateInputCalendar")
      /* eslint-disable testing-library/prefer-user-event */
      await act(async () => {
        fireEvent.keyDown(getDay(screen.getByTestId("stDateInput")), {
          key: "Tab",
        })
        screen.getByTestId("outside").focus()
        await new Promise<void>(r => {
          requestAnimationFrame(() => r())
        })
      })
      /* eslint-enable testing-library/prefer-user-event */
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
      })
    }
  )
})

describe("DateInput range-mode keyboard navigation", () => {
  it("Tab from last end-date segment focuses calendar button, then closes", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { day } = getRangeDateSegments(region, "end")
    const calendarButton = screen.getByTestId("stDateInputCalendarButton")

    await user.click(day)
    await screen.findByTestId("stDateInputCalendar")

    await user.tab()
    expect(calendarButton).toHaveFocus()
    expect(screen.getByTestId("stDateInputCalendar")).toBeInTheDocument()

    await user.tab()
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
  })

  it("Shift+Tab from first start-date segment closes calendar", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
          format: "YYYY/MM/DD",
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")

    await user.click(year)
    await screen.findByTestId("stDateInputCalendar")

    await user.tab({ shift: true })
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
  })

  it("Tab in range calendar moves focus to quick-select, then closes popover", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")
    await user.click(year)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    const prevMonthBtn = within(calendar).getByLabelText("Previous month")
    act(() => prevMonthBtn.focus())
    expect(prevMonthBtn).toHaveFocus()

    // Tab moves to quick-select trigger (popover stays open)
    await user.tab()
    const quickSelect = within(calendar).getByLabelText(
      "Quick select a date range"
    )
    expect(quickSelect).toHaveFocus()
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()

    // Tab again closes popover and returns focus to field
    await user.tab()
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })

    const endDay = getRangeDateSegments(region, "end").day
    expect(endDay).toHaveFocus()
  })

  it("Tab in range calendar without quick-select closes popover directly", async () => {
    const user = userEvent.setup()
    vi.setSystemTime(new Date(2024, 2, 15))
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2024-03-06", "2024-03-08"],
          min: "2024-01-01",
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")
    await user.click(year)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    const prevMonthBtn = within(calendar).getByLabelText("Previous month")
    act(() => prevMonthBtn.focus())
    expect(prevMonthBtn).toHaveFocus()

    await user.tab()
    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })

    const endDay = getRangeDateSegments(region, "end").day
    expect(endDay).toHaveFocus()
  })

  it("range calendar selection (second click) writes exactly once", async () => {
    const user = userEvent.setup()
    vi.setSystemTime(new Date(2024, 2, 15))

    const props = getProps({
      isRange: true,
      default: [],
      min: "2019-07-01",
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")
    await user.click(year)

    // First click (anchor)
    await user.click(await screen.findByLabelText("Wednesday, March 6, 2024"))

    // Clear mock to only track the second click's write
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    // Second click (completes range)
    await user.click(await screen.findByLabelText("Sunday, March 10, 2024"))

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(1)
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["2024-03-06", "2024-03-10"],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )

    vi.useRealTimers()
  })

  it("clicking the same day twice from empty range commits a single-day range", async () => {
    const user = userEvent.setup()
    vi.setSystemTime(new Date(2024, 2, 15))

    const props = getProps({
      isRange: true,
      default: [],
      min: "2019-07-01",
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")
    await user.click(year)

    // First click sets the anchor
    await user.click(await screen.findByLabelText("Wednesday, March 6, 2024"))

    expect(screen.queryByTestId("stDateInputCalendar")).toBeInTheDocument()

    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    // React Aria appends " selected" to the label after selection.
    await user.click(
      screen.getByLabelText("Wednesday, March 6, 2024 selected")
    )

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(1)
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["2024-03-06", "2024-03-06"],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )

    vi.useRealTimers()
  })

  it("partially cleared range reverts on popover close (Escape)", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<DateInput {...props} />)
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    const region = screen.getByTestId("stDateInput")
    const start = getRangeDateSegments(region, "start")

    // Click to open, then partially clear start (only year)
    await user.click(start.year)
    await screen.findByTestId("stDateInputCalendar")
    await clearSegment(user, start.year)

    // Dismiss via Escape
    await user.keyboard("{Escape}")

    // Value should be unchanged (partial edit reverted)
    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()

    // Display should revert: start year should show the committed year
    expect(start.year).not.toHaveAttribute("data-placeholder", "true")
  })
})

describe("DateInput range-mode Escape with a day missing from the month", () => {
  // React Aria keeps "February 31" on screen until the start field loses focus,
  // then replaces it with the last day of that month. Escape moves focus to the
  // end field, so the corrected date arrives after the calendar has closed.
  it("commits the corrected start date once and leaves later edits uncommitted", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getProps(
      {
        isRange: true,
        default: ["2020-01-31", "2020-03-10"],
        min: "2019-01-01",
      },
      { widgetMgr }
    )
    const spy = vi.spyOn(widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    const region = screen.getByTestId("stDateInput")
    const start = getRangeDateSegments(region, "start")
    const end = getRangeDateSegments(region, "end")
    await typeIntoSegment(user, start.month, "02")
    expect(start.month).toHaveTextContent("02")
    expect(start.day).toHaveTextContent("31")
    spy.mockClear()
    sendRerunBackMsg.mockClear()

    await user.keyboard("{Escape}")

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-02-29", "2020-03-10"],
        expect.objectContaining({ fromUser: true })
      )
    })
    await waitForRerunFlush()
    expect(sendRerunBackMsg).toHaveBeenCalledOnce()
    expect(start.day).toHaveTextContent("29")
    expect(end.day).toHaveFocus()
    expect(screen.queryByTestId("stDateInputCalendar")).not.toBeInTheDocument()

    spy.mockClear()
    await user.keyboard("{ArrowUp}")
    expect(end.day).toHaveTextContent("11")
    expect(spy).not.toHaveBeenCalled()
  })
})

describe("DateInput range-mode Escape with the calendar closed", () => {
  it.each([
    ["outside a form", "", 1],
    ["inside a form", "form", 0],
  ])(
    "commits an arrow-key edit on Escape (%s)",
    async (_label, formId, expectedReruns) => {
      const user = userEvent.setup()
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      widgetMgr.setFormSubmitBehaviors("form", true)
      const props = getProps(
        { isRange: true, formId, default: ["2019-07-06", "2019-07-08"] },
        { widgetMgr }
      )
      const spy = vi.spyOn(widgetMgr, "setStringArrayValue")
      render(<DateInput {...props} />)

      const endDay = await closeCalendarFromEndDay(user)
      spy.mockClear()
      sendRerunBackMsg.mockClear()

      await user.keyboard("{ArrowUp}")
      expect(endDay).toHaveTextContent("09")
      expect(spy).not.toHaveBeenCalled()

      await user.keyboard("{Escape}")

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2019-07-06", "2019-07-09"],
          expect.objectContaining({ formId, fromUser: true })
        )
      })
      expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
        "2019-07-06",
        "2019-07-09",
      ])
      await waitForRerunFlush()
      expect(sendRerunBackMsg).toHaveBeenCalledTimes(expectedReruns)
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()

      spy.mockClear()
      await user.keyboard("{Escape}")
      expect(spy).not.toHaveBeenCalled()
    }
  )

  it("does not commit an incomplete range on Escape or on the following blur", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)

    const endDay = await closeCalendarFromEndDay(user)
    spy.mockClear()

    await user.keyboard("{Backspace}{Backspace}")
    expect(endDay).toHaveAttribute("data-placeholder", "true")

    await user.keyboard("{Escape}")
    expect(spy).not.toHaveBeenCalled()

    await user.click(document.body)
    expect(spy).not.toHaveBeenCalled()
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2019-07-06",
      "2019-07-08",
    ])
  })

  it.each([
    ["Escape", "{Escape}"],
    ["blur", null],
  ])(
    "discards an end-only date finished while the calendar is closed (%s)",
    async (_label, key) => {
      const user = userEvent.setup()
      const props = getProps({
        isRange: true,
        default: [],
        min: "1970-01-01",
      })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateInput {...props} />)
      spy.mockClear()

      const end = getRangeDateSegments(
        screen.getByTestId("stDateInput"),
        "end"
      )
      await typeIntoSegment(user, end.year, "2020")
      await typeIntoSegment(user, end.month, "01")
      // Escape with the end day still empty closes the calendar without
      // clearing the typed year and month.
      await user.keyboard("{Escape}")
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(end.day).toHaveFocus()
      expect(end.year).toHaveTextContent("2020")

      await user.keyboard("1")
      await user.keyboard("0")
      expect(end.day).toHaveTextContent("10")

      if (key !== null) {
        await user.keyboard(key)
      } else {
        await user.click(document.body)
      }

      await waitFor(() => {
        expect(end.day).toHaveAttribute("data-placeholder", "true")
      })
      expect(end.year).toHaveAttribute("data-placeholder", "true")
      expect(end.month).toHaveAttribute("data-placeholder", "true")
      expect(spy).not.toHaveBeenCalled()
    }
  )
})

/** Renders DateInput next to an outside button so `focusOutsideButton` can
 * blur the field while the calendar is still open. */
const renderWithOutsideButton = (props: Props): void => {
  render(
    <>
      <DateInput {...props} />
      <button type="button">Outside</button>
    </>
  )
}
const focusOutsideButton = (): void => {
  act(() => {
    screen.getByRole("button", { name: "Outside" }).focus()
  })
}

describe("DateInput range-mode commit-on-blur", () => {
  it.each([
    ["outside a form", "", 1],
    ["inside a form", "form", 0],
  ])(
    "commits when focus moves to another control with the calendar open (%s)",
    async (_label, formId, expectedReruns) => {
      const user = userEvent.setup()
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      widgetMgr.setFormSubmitBehaviors("form", true)
      const props = getProps(
        { isRange: true, formId, default: ["2019-07-06", "2019-07-08"] },
        { widgetMgr }
      )
      const spy = vi.spyOn(widgetMgr, "setStringArrayValue")
      renderWithOutsideButton(props)
      spy.mockClear()
      sendRerunBackMsg.mockClear()

      const end = getRangeDateSegments(
        screen.getByTestId("stDateInput"),
        "end"
      )
      await typeIntoSegment(user, end.day, "20")
      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
      expect(spy).not.toHaveBeenCalled()

      focusOutsideButton()

      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2019-07-06", "2019-07-20"],
        expect.objectContaining({ formId, fromUser: true })
      )
      expect(spy).not.toHaveBeenCalledWith(
        props.element.id,
        ["2019-07-06", "2019-07-02"],
        expect.anything()
      )
      expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
        "2019-07-06",
        "2019-07-20",
      ])
      await waitForRerunFlush()
      expect(sendRerunBackMsg).toHaveBeenCalledTimes(expectedReruns)
    }
  )

  it("commits a typed range only once when an outside control is clicked with the calendar open", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getProps(
      { isRange: true, default: ["2019-07-06", "2019-07-08"] },
      { widgetMgr }
    )
    const spy = vi.spyOn(widgetMgr, "setStringArrayValue")
    renderWithOutsideButton(props)
    spy.mockClear()
    sendRerunBackMsg.mockClear()

    const end = getRangeDateSegments(screen.getByTestId("stDateInput"), "end")
    await typeIntoSegment(user, end.day, "20")
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
    expect(spy).not.toHaveBeenCalled()

    // The outside pointerdown commits and closes the calendar. The field blur
    // that follows must not write the same range again.
    await user.click(screen.getByRole("button", { name: "Outside" }))

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(spy).toHaveBeenCalledTimes(1)
    expect(spy).toHaveBeenCalledWith(
      props.element.id,
      ["2019-07-06", "2019-07-20"],
      expect.objectContaining({ fromUser: true })
    )
    await waitForRerunFlush()
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
  })

  it("discards an end-only date when focus moves to another control with the calendar open", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: [],
      min: "1970-01-01",
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    renderWithOutsideButton(props)
    spy.mockClear()

    const end = getRangeDateSegments(screen.getByTestId("stDateInput"), "end")
    await typeIntoSegment(user, end.year, "2020")
    await typeIntoSegment(user, end.month, "01")
    await typeIntoSegment(user, end.day, "10")
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()

    focusOutsideButton()

    await waitFor(() => {
      expect(end.day).toHaveAttribute("data-placeholder", "true")
    })
    expect(end.year).toHaveAttribute("data-placeholder", "true")
    expect(end.month).toHaveAttribute("data-placeholder", "true")
    expect(screen.queryByTestId("stDateInputCalendar")).not.toBeInTheDocument()
    expect(spy).not.toHaveBeenCalled()
  })

  it("reverts a partially typed range when focus moves to another control with the calendar open", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
    })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    renderWithOutsideButton(props)
    spy.mockClear()

    const start = getRangeDateSegments(
      screen.getByTestId("stDateInput"),
      "start"
    )
    await clearSegment(user, start.year)
    expect(start.year).toHaveAttribute("data-placeholder", "true")
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()

    focusOutsideButton()

    await waitFor(() => {
      expect(start.year).toHaveTextContent("2019")
    })
    expect(
      getRangeDateSegments(screen.getByTestId("stDateInput"), "end").day
    ).toHaveTextContent("08")
    expect(screen.queryByTestId("stDateInputCalendar")).not.toBeInTheDocument()
    expect(spy).not.toHaveBeenCalled()
  })

  it("commits pending range value on blur outside a form", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      default: ["2019-07-06", "2019-07-08"],
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<DateInput {...props} />)
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    const region = screen.getByTestId("stDateInput")
    const start = getRangeDateSegments(region, "start")

    await typeIntoSegment(user, start.year, "2024")
    await typeIntoSegment(user, start.month, "03")
    await typeIntoSegment(user, start.day, "15")

    // Before blur: segment edits are buffered — no widget write yet.
    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()

    // Click outside the widget to trigger blur.
    await user.click(document.body)

    // Sorted: typed start (2024-03-15) > existing end (2019-07-08), so
    // the normalization layer swaps them.
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["2019-07-08", "2024-03-15"],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("commits pending range value on blur when inside a form", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      formId: "form",
      default: ["2019-07-06", "2019-07-08"],
    })
    props.widgetMgr.setFormSubmitBehaviors("form", true)
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<DateInput {...props} />)
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    const region = screen.getByTestId("stDateInput")
    const start = getRangeDateSegments(region, "start")

    await typeIntoSegment(user, start.year, "2024")
    await typeIntoSegment(user, start.month, "03")
    await typeIntoSegment(user, start.day, "15")

    // Before blur: segment edits are buffered — no widget write yet.
    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()

    // Blur writes the pending value synchronously.
    await user.tab()
    // Tab moves within the range fields (start→end), so we need to tab
    // completely out of the widget.
    await user.tab()
    await user.tab()
    await user.tab()
    await user.tab()
    await user.tab()

    // Sorted: typed start (2024-03-15) > existing end (2019-07-08), so
    // the normalization layer swaps them.
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["2019-07-08", "2024-03-15"],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("does not commit placeholder state on blur in a range form", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      formId: "form",
      default: ["2019-07-06", "2019-07-08"],
    })
    props.widgetMgr.setFormSubmitBehaviors("form", true)
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<DateInput {...props} />)
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    const region = screen.getByTestId("stDateInput")
    const start = getRangeDateSegments(region, "start")

    // Partially clear the start year (leaves placeholders)
    await clearSegment(user, start.year)

    // Blur should NOT commit — placeholder segments are present.
    await user.tab()
    await user.tab()
    await user.tab()
    await user.tab()
    await user.tab()
    await user.tab()

    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()
  })

  it("fully cleared range commits empty array on blur", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      formId: "form",
      default: ["2019-07-06", "2019-07-08"],
    })
    props.widgetMgr.setFormSubmitBehaviors("form", true)
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<DateInput {...props} />)
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    const region = screen.getByTestId("stDateInput")
    const start = getRangeDateSegments(region, "start")
    const end = getRangeDateSegments(region, "end")

    // Clear all segments of both fields
    await clearSegment(user, start.year)
    await clearSegment(user, start.month)
    await clearSegment(user, start.day)
    await clearSegment(user, end.year)
    await clearSegment(user, end.month)
    await clearSegment(user, end.day)

    // Move focus outside the widget to trigger blur
    await user.click(document.body)

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      [],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("filled start with empty end commits [start] on blur", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      formId: "form",
      default: ["2019-07-06", "2019-07-08"],
    })
    props.widgetMgr.setFormSubmitBehaviors("form", true)
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<DateInput {...props} />)
    vi.mocked(props.widgetMgr.setStringArrayValue).mockClear()

    const region = screen.getByTestId("stDateInput")
    const end = getRangeDateSegments(region, "end")

    // Clear all end segments — leaves start intact
    await clearSegment(user, end.year)
    await clearSegment(user, end.month)
    await clearSegment(user, end.day)

    // Move focus outside the widget to trigger blur
    await user.click(document.body)

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["2019-07-06"],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })
})

describe("DateInput single-mode commit-on-blur", () => {
  it.each([
    ["outside a form", "", 1],
    ["inside a form", "form", 0],
  ])(
    "commits when focus moves to another control with the calendar open (%s)",
    async (_label, formId, expectedReruns) => {
      const user = userEvent.setup()
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      widgetMgr.setFormSubmitBehaviors("form", true)
      const props = getProps({ formId }, { widgetMgr })
      const spy = vi.spyOn(widgetMgr, "setStringArrayValue")
      renderWithOutsideButton(props)
      spy.mockClear()
      sendRerunBackMsg.mockClear()

      const { day } = getSingleDateSegments(screen.getByTestId("stDateInput"))
      await typeIntoSegment(user, day, "25")
      expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
      expect(spy).not.toHaveBeenCalled()

      focusOutsideButton()

      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["1970-01-25"],
        expect.objectContaining({ formId, fromUser: true })
      )
      expect(spy).not.toHaveBeenCalledWith(
        props.element.id,
        [originalDateWire],
        expect.anything()
      )
      expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
        "1970-01-25",
      ])
      await waitForRerunFlush()
      expect(sendRerunBackMsg).toHaveBeenCalledTimes(expectedReruns)
    }
  )
})

describe("DateInput single-mode clear button and sidebar", () => {
  it("does not open the calendar when the clear button receives focus", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({ default: [], value: ["2020-01-01"], setValue: true })}
      />
    )

    act(() => {
      screen.getByTestId("stDateInputClearButton").focus()
    })
    expect(screen.queryByTestId("stDateInputCalendar")).not.toBeInTheDocument()

    await user.click(
      getSingleDateSegments(screen.getByTestId("stDateInput")).year
    )
    expect(await screen.findByTestId("stDateInputCalendar")).toBeVisible()
  })

  it("still opens the calendar and commits a clicked date when rendered in the sidebar", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: ["2019-07-06"] })
    const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(
      <IsSidebarContext.Provider value={true}>
        <DateInput {...props} />
      </IsSidebarContext.Provider>
    )
    spy.mockClear()

    await user.click(
      getSingleDateSegments(screen.getByTestId("stDateInput")).year
    )
    expect(await screen.findByTestId("stDateInputCalendar")).toBeVisible()

    await user.click(screen.getByLabelText("Wednesday, July 10, 2019"))

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(spy).toHaveBeenLastCalledWith(
      props.element.id,
      ["2019-07-10"],
      expect.objectContaining({ fromUser: true })
    )
  })
})

describe("DateInput month/year picker escape handling", () => {
  it("Escape closes the month picker without closing the calendar (single mode)", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)

    const calendar = await screen.findByTestId("stDateInputCalendar")

    // Open the month picker
    const monthTrigger = within(calendar).getByRole("button", {
      name: "month",
    })
    await user.click(monthTrigger)

    // Month picker popover should be open
    expect(screen.getByTestId("stDateInputHeaderPickerPopover")).toHaveClass(
      "stDateInputHeaderPickerPopover"
    )

    // Press Escape — should close the picker, NOT the calendar
    await user.keyboard("{Escape}")

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputHeaderPickerPopover")
      ).not.toBeInTheDocument()
    })

    // Calendar should still be open
    expect(screen.getByTestId("stDateInputCalendar")).toBeInTheDocument()
  })

  it("Escape closes the month picker without closing the calendar (range mode)", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          default: ["2019-07-06", "2019-07-08"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")
    await user.click(year)

    const calendar = await screen.findByTestId("stDateInputCalendar")

    const monthTrigger = within(calendar).getByRole("button", {
      name: "month",
    })
    await user.click(monthTrigger)

    expect(screen.getByTestId("stDateInputHeaderPickerPopover")).toHaveClass(
      "stDateInputHeaderPickerPopover"
    )

    await user.keyboard("{Escape}")

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputHeaderPickerPopover")
      ).not.toBeInTheDocument()
    })

    expect(screen.getByTestId("stDateInputCalendar")).toBeInTheDocument()
  })

  it("Tab in the month picker closes the picker without closing the calendar", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    const monthTrigger = within(calendar).getByRole("button", {
      name: "month",
    })
    await user.click(monthTrigger)

    expect(screen.getByTestId("stDateInputHeaderPickerPopover")).toBeVisible()

    await user.keyboard("{Tab}")

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputHeaderPickerPopover")
      ).not.toBeInTheDocument()
    })

    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
  })

  it("selecting a year from the picker keeps the calendar open", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps()} />)

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    const yearTrigger = within(calendar).getByRole("button", {
      name: "year",
    })
    const monthTrigger = within(calendar).getByRole("button", {
      name: "month",
    })
    expect(yearTrigger).toHaveTextContent("1970")
    expect(monthTrigger).toHaveTextContent("January")

    await user.click(yearTrigger)
    await user.click(await screen.findByRole("option", { name: "1971" }))

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputHeaderPickerPopover")
      ).not.toBeInTheDocument()
    })
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
    expect(yearTrigger).toHaveTextContent("1971")
    expect(monthTrigger).toHaveTextContent("January")
  })
})

describe("DateInput year picker with a constrained range", () => {
  const openCalendarHeader = async (
    user: ReturnType<typeof userEvent.setup>
  ): Promise<{ yearTrigger: HTMLElement; monthTrigger: HTMLElement }> => {
    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    return {
      yearTrigger: within(calendar).getByRole("button", { name: "year" }),
      monthTrigger: within(calendar).getByRole("button", { name: "month" }),
    }
  }

  // React Aria builds its year list by stepping whole years from `min`, so it
  // drops the final year whenever `max`'s month/day precedes `min`'s — leaving
  // the trigger showing a year the grid isn't on. See #16686.
  it.each([
    {
      name: "max month/day before min's (the reported case)",
      min: "2024-08-03",
      max: "2025-02-03",
      value: "2025-02-01",
      expectedYear: "2025",
      expectedOptions: ["2024", "2025"],
    },
    {
      name: "bounds sharing a month/day",
      min: "2024-08-03",
      max: "2025-08-03",
      value: "2025-08-01",
      expectedYear: "2025",
      expectedOptions: ["2024", "2025"],
    },
  ])(
    "lists every in-range year and shows the focused one — $name",
    async ({ min, max, value, expectedYear, expectedOptions }) => {
      const user = userEvent.setup()
      render(<DateInput {...getProps({ min, max, default: [value] })} />)

      const { yearTrigger } = await openCalendarHeader(user)

      // The trigger must agree with the year the calendar grid is showing.
      expect(yearTrigger).toHaveTextContent(expectedYear)
      expect(screen.getByRole("grid")).toHaveAccessibleName(
        new RegExp(expectedYear)
      )

      await user.click(yearTrigger)
      const options = await screen.findAllByRole("option")
      expect(options.map(option => option.textContent)).toEqual(
        expectedOptions
      )
    }
  )

  it("collapses the year picker to a static label when only one year is in range", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          min: "2024-08-03",
          max: "2024-11-03",
          default: ["2024-09-01"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    expect(
      within(calendar).queryByRole("button", { name: "year" })
    ).not.toBeInTheDocument()
    const yearLabel = within(calendar).getByTestId(
      "stDateInputHeaderPickerStatic"
    )
    expect(yearLabel).toHaveTextContent("2024")
    expect(screen.getByRole("grid")).toHaveAccessibleName(/2024/)

    // Months still span Aug–Nov, so the month picker stays a dropdown.
    const monthTrigger = within(calendar).getByRole("button", {
      name: "month",
    })
    await user.click(monthTrigger)
    expect(
      await screen.findByTestId("stDateInputHeaderPickerPopover")
    ).toBeVisible()
  })

  it("collapses the month picker while the year dropdown stays openable", async () => {
    const user = userEvent.setup()
    // Dec 2024–Jan 2025: December is the only reachable month in 2024, but
    // both years remain selectable.
    render(
      <DateInput
        {...getProps({
          min: "2024-12-15",
          max: "2025-01-10",
          default: ["2024-12-20"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    expect(
      within(calendar).queryByRole("button", { name: "month" })
    ).not.toBeInTheDocument()
    expect(
      within(calendar).getByTestId("stDateInputHeaderPickerStatic")
    ).toHaveTextContent(/December/)

    const yearTrigger = within(calendar).getByRole("button", { name: "year" })
    await user.click(yearTrigger)
    const years = (await screen.findAllByRole("option")).map(
      option => option.textContent
    )
    expect(years).toEqual(["2024", "2025"])
  })

  it("collapses month and year pickers when min and max fall in the same month", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          min: "2024-03-01",
          max: "2024-03-31",
          default: ["2024-03-15"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    expect(
      within(calendar).queryByRole("button", { name: "month" })
    ).not.toBeInTheDocument()
    expect(
      within(calendar).queryByRole("button", { name: "year" })
    ).not.toBeInTheDocument()

    const staticLabels = within(calendar).getAllByTestId(
      "stDateInputHeaderPickerStatic"
    )
    expect(staticLabels).toHaveLength(2)
    expect(staticLabels[0]).toHaveTextContent(/March/)
    expect(staticLabels[1]).toHaveTextContent("2024")
    expect(screen.getByRole("grid")).toHaveAccessibleName(/March.*2024/)
  })

  it("keeps the month picker openable when several months are in range and others are disabled", async () => {
    const user = userEvent.setup()
    // Feb 1–Mar 15 2025 is one year, so the year is static text. January is
    // disabled; February and March stay selectable, so the month picker stays open.
    render(
      <DateInput
        {...getProps({
          min: "2025-02-01",
          max: "2025-03-15",
          default: ["2025-02-10"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    expect(
      within(calendar).getByTestId("stDateInputHeaderPickerStatic")
    ).toHaveTextContent("2025")

    const monthTrigger = within(calendar).getByRole("button", {
      name: "month",
    })
    await user.click(monthTrigger)
    const monthOptions = await screen.findAllByRole("option")
    const reachable = monthOptions.filter(
      option => option.getAttribute("aria-disabled") !== "true"
    )
    expect(monthOptions).toHaveLength(12)
    expect(reachable).toHaveLength(2)
    expect(
      monthOptions.find(option => option.textContent?.includes("January"))
    ).toHaveAttribute("aria-disabled", "true")
  })

  // Range mode reads RangeCalendarStateContext instead of CalendarStateContext,
  // so it needs its own coverage even though the header component is shared.
  it("lists the boundary year in range mode", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          isRange: true,
          min: "2024-08-03",
          max: "2025-02-03",
          default: ["2025-02-01", "2025-02-02"],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    await user.click(getRangeDateSegments(region, "start").year)

    const calendar = await screen.findByTestId("stDateInputCalendar")
    const yearTrigger = within(calendar).getByRole("button", { name: "year" })
    expect(yearTrigger).toHaveTextContent("2025")
    expect(within(calendar).getByRole("grid")).toHaveAccessibleName(/2025/)

    await user.click(yearTrigger)
    const years = (await screen.findAllByRole("option")).map(
      option => option.textContent
    )
    expect(years).toEqual(["2024", "2025"])
  })

  // The app viewer's locale chooses the calendar, while min/max stay Gregorian.
  // See #16686.
  //
  // Buddhist months align with Gregorian ones, so only January and February
  // 2568 (= 2025) hold a selectable day, exactly as in the Gregorian case.
  // Aug 2024–Feb 2025 spans two Buddhist years, so the year picker stays open.
  it("shows the focused year and reachable months in a Buddhist calendar", async () => {
    const user = userEvent.setup()
    renderWithContexts(
      <DateInput
        {...getProps({
          min: "2024-08-03",
          max: "2025-02-03",
          default: ["2025-02-01"],
        })}
      />,
      { libConfigContext: { locale: "th" } }
    )

    const region = screen.getByTestId("stDateInput")
    // Segment and picker aria-labels are localized, so locate positionally:
    // month is the first picker trigger, year the second.
    await user.click(within(region).getAllByRole("spinbutton")[0])
    const calendar = await screen.findByTestId("stDateInputCalendar")
    const [monthTrigger, yearTrigger] = within(calendar)
      .getAllByRole("button")
      .filter(button => button.getAttribute("aria-haspopup") === "listbox")

    // Localized year strings vary with browser locale data, so compare the
    // numeric year in the trigger against the grid's accessible name — React
    // Aria formats that from `focusedDate` independently of this hook, so it
    // witnesses the year actually on screen.
    const triggerText = yearTrigger.textContent
    const triggerYear = triggerText?.match(/\p{Nd}+/gu)?.at(-1)
    expect(triggerYear).toBeTruthy()
    expect(within(calendar).getByRole("grid")).toHaveAccessibleName(
      new RegExp(String(triggerYear))
    )

    // Month availability is compared on absolute days rather than converted
    // year numbers, so it needs its own non-Gregorian coverage: a month-off
    // result would otherwise be silent. Counts rather than localized month
    // names, which shift with locale data.
    await user.click(monthTrigger)
    const monthOptions = await screen.findAllByRole("option")
    const reachable = monthOptions.filter(
      option => option.getAttribute("aria-disabled") !== "true"
    )
    expect(monthOptions).toHaveLength(12)
    expect(reachable).toHaveLength(2)
    // The month on screen must be one the user can still choose.
    expect(reachable.map(option => option.textContent)).toContain(
      monthTrigger.textContent
    )
    await user.keyboard("{Escape}")

    await user.click(yearTrigger)
    const options = (await screen.findAllByRole("option")).map(
      option => option.textContent
    )
    expect(options).toContain(triggerText)
  })

  // Persian months straddle Gregorian ones. These bounds fall in Solar Hijri
  // 1403 and span months 5–11. That count differs from the Buddhist test,
  // which shows the month bounds use the locale's calendar. One Persian year
  // means the year picker is static text.
  it("shows reachable months and a collapsed year in a Persian calendar", async () => {
    const user = userEvent.setup()
    renderWithContexts(
      <DateInput
        {...getProps({
          min: "2024-08-03",
          max: "2025-02-03",
          default: ["2025-02-01"],
        })}
      />,
      { libConfigContext: { locale: "fa-IR" } }
    )

    const region = screen.getByTestId("stDateInput")
    await user.click(within(region).getAllByRole("spinbutton")[0])
    const calendar = await screen.findByTestId("stDateInputCalendar")
    const listboxTriggers = within(calendar)
      .getAllByRole("button")
      .filter(button => button.getAttribute("aria-haspopup") === "listbox")
    const monthTrigger = listboxTriggers[0]
    const yearLabel = within(calendar).getByTestId(
      "stDateInputHeaderPickerStatic"
    )

    const triggerText = yearLabel.textContent
    const triggerYear = triggerText?.match(/\p{Nd}+/gu)?.at(-1)
    expect(triggerYear).toBeTruthy()
    expect(within(calendar).getByRole("grid")).toHaveAccessibleName(
      new RegExp(String(triggerYear))
    )
    expect(listboxTriggers).toHaveLength(1)

    await user.click(monthTrigger)
    const monthOptions = await screen.findAllByRole("option")
    const reachable = monthOptions.filter(
      option => option.getAttribute("aria-disabled") !== "true"
    )
    expect(monthOptions).toHaveLength(12)
    expect(reachable).toHaveLength(7)
    expect(reachable.map(option => option.textContent)).toContain(
      monthTrigger.textContent
    )
  })

  it("caps a wide range at the visible-year window around the focused year", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          min: "1990-08-03",
          max: "2025-02-03",
          default: ["2025-02-01"],
        })}
      />
    )

    const { yearTrigger } = await openCalendarHeader(user)
    await user.click(yearTrigger)

    const years = (await screen.findAllByRole("option")).map(
      option => option.textContent
    )
    expect(years).toHaveLength(20)
    expect(years.at(0)).toBe("2006")
    expect(years.at(-1)).toBe("2025")
    // The window is clamped to `max`, so later years are never offered.
    expect(years).not.toContain("2026")
  })

  it("changes only the year, keeping the focused month", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          min: "2020-08-03",
          max: "2025-02-03",
          default: ["2025-02-01"],
        })}
      />
    )

    const { yearTrigger, monthTrigger } = await openCalendarHeader(user)
    // 2025 is the boundary year React Aria's list omits, so an unfixed picker
    // falls back to the first option (2020) here.
    expect(yearTrigger).toHaveTextContent("2025")
    expect(monthTrigger).toHaveTextContent("February")

    await user.click(yearTrigger)
    await user.click(await screen.findByRole("option", { name: "2022" }))

    expect(yearTrigger).toHaveTextContent("2022")
    expect(monthTrigger).toHaveTextContent("February")
    // The grid is formatted independently of the header, so it confirms the
    // month really did survive the year change.
    expect(screen.getByRole("grid")).toHaveAccessibleName(/February 2022/)
  })

  it("disables only the months holding no selectable day", async () => {
    const user = userEvent.setup()
    // Focused on December so the clamp target for a disabled month (August, the
    // nearest bound) differs from where the calendar already is. Focusing a
    // boundary month instead would make the final assertion unfalsifiable,
    // because every unreachable month clamps straight back onto it.
    render(
      <DateInput
        {...getProps({
          min: "2024-08-03",
          max: "2025-02-03",
          default: ["2024-12-01"],
        })}
      />
    )

    const { monthTrigger } = await openCalendarHeader(user)
    await user.click(monthTrigger)

    const options = await screen.findAllByRole("option")
    const enabled = options
      .filter(option => option.getAttribute("aria-disabled") !== "true")
      .map(option => option.textContent)

    // The grid is on 2024, reachable from August onwards. August is partly out
    // of range (min is the 3rd) but must stay usable.
    expect(enabled).toEqual([
      "August",
      "September",
      "October",
      "November",
      "December",
    ])
    expect(options).toHaveLength(12)

    // The attribute alone isn't the point — clicking a disabled month must not
    // relocate the calendar, which is the behavior the disabling protects.
    await user.click(screen.getByRole("option", { name: "January" }))
    expect(monthTrigger).toHaveTextContent("December")
    // A disabled option isn't selectable, so the picker is still open.
    expect(screen.getAllByRole("option")).toHaveLength(12)
  })

  it("clamps into range when the picked year puts the month out of bounds", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          min: "2024-08-03",
          max: "2025-02-03",
          default: ["2025-02-01"],
        })}
      />
    )

    const { yearTrigger, monthTrigger } = await openCalendarHeader(user)
    await user.click(yearTrigger)
    await user.click(await screen.findByRole("option", { name: "2024" }))

    // February 2024 precedes min_value, so the calendar moves to the earliest
    // allowed month rather than leaving the valid range.
    expect(yearTrigger).toHaveTextContent("2024")
    expect(monthTrigger).toHaveTextContent("August")
    expect(screen.getByRole("grid")).toHaveAccessibleName(/August 2024/)
  })
})

describe("DateInput query param binding", () => {
  it("registers query param binding on mount when queryParamKey is set", () => {
    const props = getProps({ queryParamKey: "my_date" })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<DateInput {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_date",
      "string_array_value",
      expect.any(Array),
      false,
      undefined
    )
  })

  it("unregisters query param binding on unmount", () => {
    const props = getProps({ queryParamKey: "my_date" })
    const unregisterSpy = vi.spyOn(
      props.widgetMgr,
      "unregisterQueryParamBinding"
    )

    const { unmount } = render(<DateInput {...props} />)

    unregisterSpy.mockClear()
    unmount()

    expect(props.widgetMgr.unregisterQueryParamBinding).toHaveBeenCalledWith(
      props.element.id
    )
  })

  it("does not register query param binding when queryParamKey is not set", () => {
    const props = getProps()
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<DateInput {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).not.toHaveBeenCalled()
  })

  it("registers with clearable=true when default is empty", () => {
    const props = getProps({ queryParamKey: "my_date", default: [] })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<DateInput {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_date",
      "string_array_value",
      expect.any(Array),
      true,
      undefined
    )
  })

  it("registers with urlFormat='repeated' for range mode", () => {
    const props = getProps({
      queryParamKey: "my_date",
      isRange: true,
      default: ["2025-03-01", "2025-03-15"],
    })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<DateInput {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_date",
      "string_array_value",
      expect.any(Array),
      false,
      "repeated"
    )
  })

  it("uses URL-seeded value (setValue) instead of proto default", () => {
    const seededDateWire = "2025-08-20"
    const props = getProps({
      queryParamKey: "my_date",
      value: [seededDateWire],
      setValue: true,
    })

    render(<DateInput {...props} />)
    const region = screen.getByTestId("stDateInput")

    const { year, month, day } = getSingleDateSegments(region)
    expect(year).toHaveTextContent("2025")
    expect(month).toHaveTextContent("08")
    expect(day).toHaveTextContent("20")
  })

  it("uses URL-seeded range value instead of proto default", () => {
    const props = getProps({
      queryParamKey: "my_date",
      isRange: true,
      default: ["2025-03-01", "2025-03-15"],
      value: ["2025-07-01", "2025-07-10"],
      setValue: true,
    })

    render(<DateInput {...props} />)
    const region = screen.getByTestId("stDateInput")

    const start = getRangeDateSegments(region, "start")
    expect(start.year).toHaveTextContent("2025")
    expect(start.month).toHaveTextContent("07")
    expect(start.day).toHaveTextContent("01")

    const end = getRangeDateSegments(region, "end")
    expect(end.year).toHaveTextContent("2025")
    expect(end.month).toHaveTextContent("07")
    expect(end.day).toHaveTextContent("10")
  })
})

describe("on_change='ignore' mode", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  // Let a scheduled rerun flush before asserting whether one was sent.
  async function flushScheduledRerun(): Promise<void> {
    await act(async () => {
      await new Promise(resolve => {
        setTimeout(resolve, 0)
      })
    })
  }

  const openCalendar = async (
    user: ReturnType<typeof userEvent.setup>
  ): Promise<HTMLElement> => {
    const region = screen.getByTestId("stDateInput")
    const { year } = getSingleDateSegments(region)
    await user.click(year)
    return screen.findByTestId("stDateInputCalendar")
  }

  it("passes triggerRerun: false when ignoreRerun is true", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps({ ignoreRerun: true }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)
    await typeIntoSegment(user, year, "2020")
    await typeIntoSegment(user, month, "02")
    await typeIntoSegment(user, day, "06")
    await user.click(document.body)

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
        props.element.id,
        [newDateWire],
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
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps({ ignoreRerun: false }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)
    await typeIntoSegment(user, year, "2020")
    await typeIntoSegment(user, month, "02")
    await typeIntoSegment(user, day, "06")
    await user.click(document.body)

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
        props.element.id,
        [newDateWire],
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
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps(
      {
        ignoreRerun: true,
        formId: "testForm",
      },
      { widgetMgr }
    )
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)
    await typeIntoSegment(user, year, "2020")
    await typeIntoSegment(user, month, "02")
    await typeIntoSegment(user, day, "06")
    await user.click(document.body)

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
        props.element.id,
        [newDateWire],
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
    expect(widgetMgr.getStringArrayValue(props.element)).toEqual([newDateWire])
  })

  it("does not commit on keystroke outside a form when ignoreRerun is true", async () => {
    const user = userEvent.setup()
    const props = getProps({ ignoreRerun: true })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)
    await typeIntoSegment(user, year, "2020")
    await typeIntoSegment(user, month, "02")
    await typeIntoSegment(user, day, "06")

    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false when a calendar date is clicked", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps({ ignoreRerun: true }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const calendar = await openCalendar(user)
    const otherDay = within(calendar).getByRole("button", {
      name: /January 25, 1970/,
    })
    await user.click(otherDay)

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })

    expect(setStringArrayValueSpy).toHaveBeenCalledWith(
      props.element.id,
      ["1970-01-25"],
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false when clear is clicked", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps(
      {
        ignoreRerun: true,
        default: [],
        value: [originalDateWire],
        setValue: true,
      },
      { widgetMgr }
    )
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const clearButton = await screen.findByTestId("stDateInputClearButton")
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

  it("passes triggerRerun: false for range commits", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps(
      {
        ignoreRerun: true,
        isRange: true,
        default: [],
        min: "2020-01-01",
        max: "2020-12-31",
      },
      { widgetMgr }
    )
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const region = screen.getByTestId("stDateInput")
    const start = getRangeDateSegments(region, "start")
    const end = getRangeDateSegments(region, "end")
    await typeIntoSegment(user, start.year, "2020")
    await typeIntoSegment(user, start.month, "02")
    await typeIntoSegment(user, start.day, "01")
    await typeIntoSegment(user, end.year, "2020")
    await typeIntoSegment(user, end.month, "02")
    await typeIntoSegment(user, end.day, "07")
    await user.click(document.body)

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-02-01", "2020-02-07"],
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
  const getRequiredEmptyProps = (
    elementProps: Partial<DateInputProto> = {},
    widgetProps: Partial<Props> = {}
  ): Props =>
    getProps(
      {
        default: [],
        required: true,
        min: "1970-01-01",
        max: "2030-12-31",
        ...elementProps,
      },
      widgetProps
    )

  const clearAllSingleSegments = async (
    user: ReturnType<typeof userEvent.setup>,
    region: HTMLElement
  ): Promise<void> => {
    const { year, month, day } = getSingleDateSegments(region)
    await clearSegment(user, year)
    await clearSegment(user, month)
    await clearSegment(user, day)
  }

  const typeSingleDate = async (
    user: ReturnType<typeof userEvent.setup>,
    region: HTMLElement,
    yearDigits: string,
    monthDigits: string,
    dayDigits: string
  ): Promise<void> => {
    const { year, month, day } = getSingleDateSegments(region)
    await typeIntoSegment(user, year, yearDigits)
    await typeIntoSegment(user, month, monthDigits)
    await typeIntoSegment(user, day, dayDigits)
  }

  it("does not show a required error on initial render", () => {
    render(<DateInput {...getRequiredEmptyProps()} />)

    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.queryByTestId("stDateInputError")).not.toBeInTheDocument()
    expect(
      screen.getByTestId("stDateInputField").querySelector("[aria-invalid]")
    ).toBeNull()
  })

  it("sets aria-required only when required is true", () => {
    const { unmount } = render(<DateInput {...getRequiredEmptyProps()} />)
    const requiredField = screen.getByTestId("stDateInputField")
    expect(requiredField).toHaveAttribute("aria-required", "true")
    const requiredGroups = [
      ...requiredField.querySelectorAll('[role="group"]'),
    ].filter(group => group.querySelector('[role="spinbutton"]'))
    expect(requiredGroups.length).toBeGreaterThan(0)
    requiredGroups.forEach(group => {
      expect(group).toHaveAttribute("aria-required", "true")
    })
    unmount()

    render(<DateInput {...getProps({ required: false })} />)
    const optionalField = screen.getByTestId("stDateInputField")
    expect(optionalField).not.toHaveAttribute("aria-required")
    const optionalGroups = [
      ...optionalField.querySelectorAll('[role="group"]'),
    ].filter(group => group.querySelector('[role="spinbutton"]'))
    optionalGroups.forEach(group => {
      expect(group).not.toHaveAttribute("aria-required")
    })
  })

  it("sets aria-required on both range date field groups", () => {
    render(<DateInput {...getRequiredEmptyProps({ isRange: true })} />)
    const field = screen.getByTestId("stDateInputField")
    expect(field).toHaveAttribute("aria-required", "true")
    const groups = [...field.querySelectorAll('[role="group"]')].filter(
      group => group.querySelector('[role="spinbutton"]')
    )
    expect(groups.length).toBe(2)
    groups.forEach(group => {
      expect(group).toHaveAttribute("aria-required", "true")
    })
  })

  it("shows the required marker when the label is visible", () => {
    render(<DateInput {...getRequiredEmptyProps()} />)

    expect(screen.getByTestId("stWidgetLabelRequired")).toHaveTextContent(
      "(required)"
    )
  })

  it.each([
    ["hidden", LabelVisibilityProto.LabelVisibilityOptions.HIDDEN],
    ["collapsed", LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED],
  ])(
    "omits the required marker when the label is %s",
    (_visibility, value) => {
      render(
        <DateInput
          {...getRequiredEmptyProps({
            labelVisibility: { value },
          })}
        />
      )

      expect(
        screen.queryByTestId("stWidgetLabelRequired")
      ).not.toBeInTheDocument()
      expect(screen.getByTestId("stDateInputField")).toHaveAttribute(
        "aria-required",
        "true"
      )
    }
  )

  it("blocks empty blur commits outside a form", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps()
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "02", "06")
    await user.click(document.body)
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-02-06"],
        expect.anything()
      )
    })
    setStringArrayValueSpy.mockClear()

    await clearAllSingleSegments(user, region)
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()

    await user.click(document.body)

    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
    expect(screen.getByTestId("stDateInputError")).toBeVisible()
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
    expect(screen.getByRole("alert")).not.toHaveTextContent("Error:")
    expect(screen.getByTestId("stDateInputField")).toHaveAttribute(
      "aria-required",
      "true"
    )
    expect(
      screen.getByTestId("stDateInputField").querySelector("[aria-invalid]")
    ).not.toBeNull()
    expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2020-02-06",
    ])
  })

  it("does not show a required error on unedited empty blur", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getRequiredEmptyProps()} />)

    const { year } = getSingleDateSegments(screen.getByTestId("stDateInput"))
    await user.click(year)
    await user.click(document.body)

    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.queryByTestId("stDateInputError")).not.toBeInTheDocument()
  })

  it("reverts to default when clearing a non-empty default, even when required", async () => {
    const user = userEvent.setup()
    const props = getProps({ required: true })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await clearAllSingleSegments(user, region)
    await user.click(document.body)

    const { year, month, day } = getSingleDateSegments(region)
    expect(year).toHaveTextContent("1970")
    expect(month).toHaveTextContent("01")
    expect(day).toHaveTextContent("20")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
  })

  it("submits the restored date after a non-clearable required field reverts in a form", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    widgetMgr.setFormSubmitBehaviors("form", true)
    const props = getProps({ required: true, formId: "form" }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await clearAllSingleSegments(user, region)
    await user.click(document.body)

    const { year, month, day } = getSingleDateSegments(region)
    expect(year).toHaveTextContent("1970")
    expect(month).toHaveTextContent("01")
    expect(day).toHaveTextContent("20")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).toHaveBeenCalled()
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
    expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
      "1970-01-20",
    ])
  })

  it("does not submit empty after a non-clearable optional field reverts in a form", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    widgetMgr.setFormSubmitBehaviors("form", true)
    const props = getProps({ formId: "form" }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await clearAllSingleSegments(user, region)
    await user.click(document.body)

    const { year, month, day } = getSingleDateSegments(region)
    expect(year).toHaveTextContent("1970")
    expect(month).toHaveTextContent("01")
    expect(day).toHaveTextContent("20")

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).toHaveBeenCalled()
    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
  })

  it("submits the last committed date when a non-clearable field is submitted while still cleared", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    widgetMgr.setFormSubmitBehaviors("form", true)
    const props = getProps({ formId: "form" }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await clearAllSingleSegments(user, region)
    expect(getSingleDateSegments(region).year).toHaveTextContent("yyyy")
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).toHaveBeenCalled()
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
    expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
      originalDateWire,
    ])
  })

  it("does not submit empty after a partial-segment revert in a form", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    widgetMgr.setFormSubmitBehaviors("form", true)
    const props = getProps({ formId: "form" }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)
    await clearSegment(user, year)
    await clearSegment(user, month)
    expect(year).toHaveTextContent("yyyy")
    expect(month).toHaveTextContent("mm")
    expect(day).toHaveTextContent("20")

    await user.click(document.body)

    const restored = getSingleDateSegments(region)
    expect(restored.year).toHaveTextContent("1970")
    expect(restored.month).toHaveTextContent("01")
    expect(restored.day).toHaveTextContent("20")

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).toHaveBeenCalled()
    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
  })

  it("does not render a clear button when required", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps()
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "02", "06")

    expect(
      screen.queryByTestId("stDateInputClearButton")
    ).not.toBeInTheDocument()
  })

  it("still shows the clear button when required is false and default is empty", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: [], required: false, min: "1970-01-01" })
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "02", "06")

    expect(screen.getByTestId("stDateInputClearButton")).toBeInTheDocument()
  })

  it("does not show a required error on empty blur inside a form", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({ formId: "form" })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "02", "06")
    await clearAllSingleSegments(user, region)
    await user.click(document.body)

    // The field was already empty, so the blur does not re-stage [].
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  })

  it("registers a form validator for required", () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getRequiredEmptyProps({ formId: "form" }, { widgetMgr })
    render(<DateInput {...props} />)

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
  })

  it("runs all form validators so every required field can show an error", () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const dateProps = getRequiredEmptyProps(
      { id: "required-date", formId: "form", label: "Date" },
      { widgetMgr }
    )
    const rangeProps = getRequiredEmptyProps(
      {
        id: "required-range",
        formId: "form",
        label: "Range",
        isRange: true,
      },
      { widgetMgr }
    )
    render(
      <>
        <DateInput {...dateProps} />
        <DateInput {...rangeProps} />
      </>
    )

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    const alerts = screen.getAllByRole("alert")
    expect(alerts).toHaveLength(2)
    expect(alerts[0]).toHaveTextContent("This field is required.")
    expect(alerts[1]).toHaveTextContent("This field is required.")
    expect(screen.getAllByTestId("stDateInputError")).toHaveLength(2)
  })

  it("does not clear widget values when a required form submit fails", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    widgetMgr.setFormSubmitBehaviors("form", true)
    const props = getRequiredEmptyProps({ formId: "form" }, { widgetMgr })
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "02", "06")
    await clearAllSingleSegments(user, region)
    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
  })

  it("deregisters the form submit validator on unmount", () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getRequiredEmptyProps({ formId: "form" }, { widgetMgr })
    const { unmount } = render(<DateInput {...props} />)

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
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({
      min: "2020-01-01",
      max: "2020-12-31",
    })
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "06", "15")
    await clearAllSingleSegments(user, region)
    await user.click(document.body)

    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
    expect(screen.getByRole("alert")).not.toHaveTextContent("allowed range")
  })

  it("shows range copy for an out-of-range date when required", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({
      min: "2020-01-01",
      max: "2020-12-31",
    })
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2021", "06", "15")
    await user.click(document.body)

    expect(screen.getByRole("alert")).toHaveTextContent("allowed range")
    expect(screen.getByRole("alert")).not.toHaveTextContent(
      "This field is required."
    )
  })

  it("clears leftover required chrome when required is turned off and does not resurrect it", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps()
    const { rerender } = render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "02", "06")
    await clearAllSingleSegments(user, region)
    await user.click(document.body)
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    rerender(
      <DateInput
        {...props}
        element={DateInputProto.create({
          ...props.element,
          required: false,
        })}
      />
    )

    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.queryByTestId("stDateInputError")).not.toBeInTheDocument()
    expect(screen.getByTestId("stDateInputField")).not.toHaveAttribute(
      "aria-required"
    )
    expect(
      screen.getByTestId("stDateInputField").querySelector("[aria-invalid]")
    ).toBeNull()

    rerender(<DateInput {...props} />)

    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.queryByTestId("stDateInputError")).not.toBeInTheDocument()
    expect(
      screen.getByTestId("stDateInputField").querySelector("[aria-invalid]")
    ).toBeNull()
  })

  it("clears a leftover required error after a programmatic refill", () => {
    const props = getRequiredEmptyProps({
      formId: "form",
      id: "required-refill",
    })
    const { rerender } = render(<DateInput {...props} />)

    act(() => {
      props.widgetMgr.submitForm("form", undefined)
    })
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    rerender(
      <DateInput
        {...props}
        element={DateInputProto.create({
          ...props.element,
          setValue: true,
          value: ["2020-02-06"],
        })}
      />
    )

    const { year, month, day } = getSingleDateSegments(
      screen.getByTestId("stDateInput")
    )
    expect(year).toHaveTextContent("2020")
    expect(month).toHaveTextContent("02")
    expect(day).toHaveTextContent("06")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.queryByTestId("stDateInputError")).not.toBeInTheDocument()
    expect(
      screen.getByTestId("stDateInputField").querySelector("[aria-invalid]")
    ).toBeNull()
  })

  it("applies a programmatic setValue after a blocked empty required commit", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps()
    const { rerender } = render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "02", "06")
    await user.click(document.body)
    await clearAllSingleSegments(user, region)
    await user.click(document.body)

    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    rerender(
      <DateInput
        {...props}
        element={DateInputProto.create({
          ...props.element,
          setValue: true,
          value: ["2020-03-15"],
        })}
      />
    )

    const { year, month, day } = getSingleDateSegments(
      screen.getByTestId("stDateInput")
    )
    expect(year).toHaveTextContent("2020")
    expect(month).toHaveTextContent("03")
    expect(day).toHaveTextContent("15")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.queryByTestId("stDateInputError")).not.toBeInTheDocument()
    expect(
      screen.getByTestId("stDateInputField").querySelector("[aria-invalid]")
    ).toBeNull()
  })

  it("applies a same-value programmatic setValue after a blocked empty required commit", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps()
    const { rerender } = render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "02", "06")
    await user.click(document.body)
    await clearAllSingleSegments(user, region)
    await user.click(document.body)

    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    rerender(
      <DateInput
        {...props}
        element={DateInputProto.create({
          ...props.element,
          setValue: true,
          value: ["2020-02-06"],
        })}
      />
    )

    const { year, month, day } = getSingleDateSegments(
      screen.getByTestId("stDateInput")
    )
    expect(year).toHaveTextContent("2020")
    expect(month).toHaveTextContent("02")
    expect(day).toHaveTextContent("06")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.queryByTestId("stDateInputError")).not.toBeInTheDocument()
  })

  it("applies an empty programmatic setValue after a dirty in-progress edit", async () => {
    const user = userEvent.setup()
    const props = getProps({ required: true, formId: "form" })
    const { rerender } = render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year, month } = getSingleDateSegments(region)
    await clearSegment(user, year)
    await clearSegment(user, month)

    rerender(
      <DateInput
        {...props}
        element={DateInputProto.create({
          ...props.element,
          setValue: true,
          value: [],
        })}
      />
    )

    const restored = getSingleDateSegments(screen.getByTestId("stDateInput"))
    expect(restored.year).toHaveTextContent("yyyy")
    expect(restored.month).toHaveTextContent("mm")
    expect(restored.day).toHaveTextContent("dd")
  })

  it("still blocks required submit when session_state emptied a non-empty default", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getProps({ required: true, formId: "form" }, { widgetMgr })
    const { rerender } = render(<DateInput {...props} />)

    rerender(
      <DateInput
        {...props}
        element={DateInputProto.create({
          ...props.element,
          setValue: true,
          value: [],
        })}
      />
    )

    const region = screen.getByTestId("stDateInput")
    const { year, month } = getSingleDateSegments(region)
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
    const props = getRequiredEmptyProps({
      formId: "form",
      id: "required-fill-clear",
    })
    const { rerender } = render(<DateInput {...props} />)

    act(() => {
      props.widgetMgr.submitForm("form", undefined)
    })
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    rerender(
      <DateInput
        {...props}
        element={DateInputProto.create({
          ...props.element,
          setValue: true,
          value: ["2020-02-06"],
        })}
      />
    )
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()

    rerender(
      <DateInput
        {...props}
        element={DateInputProto.create({
          ...props.element,
          setValue: true,
          value: [],
        })}
      />
    )

    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.queryByTestId("stDateInputError")).not.toBeInTheDocument()
  })

  it("keeps the last accepted ignore pending value when a required empty commit is blocked", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getRequiredEmptyProps({ ignoreRerun: true }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "02", "06")
    await user.click(document.body)
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-02-06"],
        expect.objectContaining({ triggerRerun: false })
      )
    })

    await clearAllSingleSegments(user, region)
    await user.click(document.body)

    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
    expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
      "2020-02-06",
    ])
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("does not write empty on a blocked empty commit when queryParamKey is set", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({ queryParamKey: "vacation" })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "02", "06")
    await user.click(document.body)
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalled()
    })
    setStringArrayValueSpy.mockClear()

    await clearAllSingleSegments(user, region)
    await user.click(document.body)

    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
  })

  it("does not commit a one-element array on the first calendar click when required", async () => {
    const user = userEvent.setup()
    vi.setSystemTime(new Date(2024, 2, 15))

    const props = getRequiredEmptyProps({
      isRange: true,
      min: "2019-07-01",
    })
    render(<DateInput {...props} />)
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")
    await user.click(year)

    await user.click(await screen.findByLabelText("Wednesday, March 6, 2024"))

    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      ["2024-03-06"],
      expect.anything()
    )
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()

    vi.useRealTimers()
  })

  it("shows a required error on close with one bound and does not write a one-element range", async () => {
    const user = userEvent.setup()
    vi.setSystemTime(new Date(2024, 2, 15))

    const props = getRequiredEmptyProps({
      isRange: true,
      min: "2019-07-01",
    })
    render(<DateInput {...props} />)
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")
    await user.click(year)
    await user.click(await screen.findByLabelText("Wednesday, March 6, 2024"))
    await user.click(document.body)

    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      ["2024-03-06"],
      expect.anything()
    )
    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    vi.useRealTimers()
  })

  it("commits a typed complete required range on Escape", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({ isRange: true })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await typeRangeDate(
      user,
      region,
      ["2020", "01", "01"],
      ["2020", "01", "10"]
    )
    await user.keyboard("{Escape}")

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-01-01", "2020-01-10"],
        expect.anything()
      )
    })
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  })

  it("does not commit an arrow-key adjustment after Escape closes the calendar", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({ isRange: true })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await typeRangeDate(
      user,
      region,
      ["2020", "01", "01"],
      ["2020", "01", "10"]
    )
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-01-01", "2020-01-10"],
        expect.anything()
      )
    })
    setStringArrayValueSpy.mockClear()

    await user.keyboard("{ArrowUp}")

    const end = getRangeDateSegments(region, "end")
    expect(end.day).toHaveTextContent("11")
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()

    await user.click(document.body)
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-01-01", "2020-01-11"],
        expect.anything()
      )
    })
  })

  it("blocks a fully-cleared required empty-default range on blur", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({ isRange: true })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await typeRangeDate(
      user,
      region,
      ["2020", "01", "01"],
      ["2020", "01", "10"]
    )
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-01-01", "2020-01-10"],
        expect.anything()
      )
    })
    setStringArrayValueSpy.mockClear()

    const start = getRangeDateSegments(region, "start")
    const end = getRangeDateSegments(region, "end")
    await clearSegment(user, start.year)
    await clearSegment(user, start.month)
    await clearSegment(user, start.day)
    await clearSegment(user, end.year)
    await clearSegment(user, end.month)
    await clearSegment(user, end.day)
    await user.click(document.body)

    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.anything()
    )
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
  })

  it("re-commits a previously notified range after a programmatic change to a different range", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({ isRange: true })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    const { rerender } = render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await typeRangeDate(
      user,
      region,
      ["2020", "01", "01"],
      ["2020", "01", "10"]
    )
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-01-01", "2020-01-10"],
        expect.anything()
      )
    })
    setStringArrayValueSpy.mockClear()

    rerender(
      <DateInput
        {...props}
        element={DateInputProto.create({
          ...props.element,
          setValue: true,
          value: ["2020-02-01", "2020-02-10"],
        })}
      />
    )

    const updated = screen.getByTestId("stDateInput")
    const start = getRangeDateSegments(updated, "start")
    const end = getRangeDateSegments(updated, "end")
    expect(start.month).toHaveTextContent("02")
    expect(end.month).toHaveTextContent("02")

    await typeRangeDate(
      user,
      updated,
      ["2020", "01", "01"],
      ["2020", "01", "10"]
    )
    await user.keyboard("{Escape}")
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-01-01", "2020-01-10"],
        expect.anything()
      )
    })
  })

  it("does not keep a stale end when the end field is fully cleared", async () => {
    const user = userEvent.setup()
    const props = getProps({
      isRange: true,
      required: true,
      default: ["2020-01-01", "2020-01-10"],
      min: "1970-01-01",
      max: "2030-12-31",
    })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    const end = getRangeDateSegments(region, "end")
    await clearSegment(user, end.year)
    await clearSegment(user, end.month)
    await clearSegment(user, end.day)
    await user.click(document.body)

    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      ["2020-01-01", "2020-01-10"],
      expect.anything()
    )
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
  })

  it("does not write a one-element range while re-editing a complete required range", async () => {
    const user = userEvent.setup()
    vi.setSystemTime(new Date(2019, 6, 15))

    const props = getProps({
      isRange: true,
      required: true,
      default: ["2019-07-06", "2019-07-08"],
      min: "2019-01-01",
      max: "2019-12-31",
    })
    render(<DateInput {...props} />)
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")
    await user.click(year)
    await user.click(await screen.findByLabelText("Wednesday, July 10, 2019"))

    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      ["2019-07-10"],
      expect.anything()
    )
    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      ["2019-07-06", "2019-07-08"],
      expect.anything()
    )
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()

    vi.useRealTimers()
  })

  it("keeps an incomplete required range in a form without snapping the start date", async () => {
    const user = userEvent.setup()
    vi.setSystemTime(new Date(2024, 2, 15))

    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getRequiredEmptyProps(
      { isRange: true, formId: "form", min: "2019-07-01" },
      { widgetMgr }
    )
    const setStringArrayValueSpy = vi.spyOn(widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    const { year } = getRangeDateSegments(region, "start")
    await user.click(year)
    await user.click(await screen.findByLabelText("Wednesday, March 6, 2024"))
    await user.click(document.body)

    // The incomplete range resolves to [], which matches the committed empty
    // value, so nothing is written.
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()

    const start = getRangeDateSegments(region, "start")
    expect(start.year).toHaveTextContent("2024")
    expect(start.month).toHaveTextContent("03")
    expect(start.day).toHaveTextContent("06")

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
    expect(start.year).toHaveTextContent("2024")
    expect(start.month).toHaveTextContent("03")
    expect(start.day).toHaveTextContent("06")

    vi.useRealTimers()
  })

  it("does not snap an emptied required field back to the last accepted date on rerender", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps()
    const { rerender } = render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    await typeSingleDate(user, region, "2020", "02", "06")
    await user.click(document.body)
    await clearAllSingleSegments(user, region)
    await user.click(document.body)

    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
    const emptied = getSingleDateSegments(region)
    expect(emptied.year).toHaveAttribute("data-placeholder", "true")
    expect(emptied.month).toHaveAttribute("data-placeholder", "true")
    expect(emptied.day).toHaveAttribute("data-placeholder", "true")

    rerender(
      <DateInput
        {...props}
        element={DateInputProto.create({ ...props.element })}
      />
    )

    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
    const afterRerender = getSingleDateSegments(
      screen.getByTestId("stDateInput")
    )
    expect(afterRerender.year).toHaveAttribute("data-placeholder", "true")
    expect(afterRerender.month).toHaveAttribute("data-placeholder", "true")
    expect(afterRerender.day).toHaveAttribute("data-placeholder", "true")
    expect(afterRerender.year).not.toHaveTextContent("2020")
  })
})

describe("optional empty default", () => {
  const getOptionalEmptyProps = (
    elementProps: Partial<DateInputProto> = {}
  ): Props =>
    getProps({
      default: [],
      required: false,
      min: "1970-01-01",
      max: "2030-12-31",
      ...elementProps,
    })

  it("commits a cleared optional empty-default field only once when leaving the field", async () => {
    const user = userEvent.setup()
    const props = getOptionalEmptyProps()
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)
    await typeIntoSegment(user, year, "2020")
    await typeIntoSegment(user, month, "02")
    await typeIntoSegment(user, day, "06")
    await user.click(document.body)
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-02-06"],
        expect.anything()
      )
    })
    setStringArrayValueSpy.mockClear()

    await clearSegment(user, year)
    await clearSegment(user, month)
    await clearSegment(user, day)
    // Click-away blurs while the popover is still open, the same race as Tab.
    await user.click(document.body)

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        [],
        expect.anything()
      )
    })
    expect(setStringArrayValueSpy).toHaveBeenCalledTimes(1)
  })

  it("does not recommit empty when tabbing away from an already-empty optional field", async () => {
    const user = userEvent.setup()
    const props = getOptionalEmptyProps()
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)
    await typeIntoSegment(user, year, "2020")
    await typeIntoSegment(user, month, "02")
    await typeIntoSegment(user, day, "06")
    await user.click(document.body)
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-02-06"],
        expect.anything()
      )
    })

    await clearSegment(user, year)
    await clearSegment(user, month)
    await clearSegment(user, day)
    await user.click(document.body)
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        [],
        expect.anything()
      )
    })
    setStringArrayValueSpy.mockClear()

    await user.click(year)
    await user.tab()
    await user.tab()
    await user.tab()
    await user.click(document.body)

    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
  })

  it("commits a cleared optional empty-default range only once when leaving the field", async () => {
    const user = userEvent.setup()
    const props = getOptionalEmptyProps({ isRange: true })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)

    const region = screen.getByTestId("stDateInput")
    const start = getRangeDateSegments(region, "start")
    const end = getRangeDateSegments(region, "end")
    await typeIntoSegment(user, start.year, "2020")
    await typeIntoSegment(user, start.month, "02")
    await typeIntoSegment(user, start.day, "01")
    await typeIntoSegment(user, end.year, "2020")
    await typeIntoSegment(user, end.month, "02")
    await typeIntoSegment(user, end.day, "07")
    await user.click(document.body)
    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-02-01", "2020-02-07"],
        expect.anything()
      )
    })
    setStringArrayValueSpy.mockClear()

    await clearSegment(user, start.year)
    await clearSegment(user, start.month)
    await clearSegment(user, start.day)
    await clearSegment(user, end.year)
    await clearSegment(user, end.month)
    await clearSegment(user, end.day)
    await user.click(document.body)

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        [],
        expect.anything()
      )
    })
    expect(setStringArrayValueSpy).toHaveBeenCalledTimes(1)
  })

  it("commits a typed complete optional range on Escape", async () => {
    const user = userEvent.setup()
    const props = getOptionalEmptyProps({ isRange: true })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    await typeRangeDate(
      user,
      region,
      ["2020", "02", "01"],
      ["2020", "02", "07"]
    )
    await user.keyboard("{Escape}")

    await waitFor(() => {
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2020-02-01", "2020-02-07"],
        expect.anything()
      )
    })
    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      ["2020-02-01"],
      expect.anything()
    )
  })

  it("does not promote an end-only typed date to start on Escape", async () => {
    const user = userEvent.setup()
    const props = getOptionalEmptyProps({ isRange: true })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    const end = getRangeDateSegments(region, "end")
    await typeIntoSegment(user, end.year, "2020")
    await typeIntoSegment(user, end.month, "01")
    await typeIntoSegment(user, end.day, "10")
    await user.keyboard("{Escape}")

    await waitFor(() => {
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    const cleared = getRangeDateSegments(region, "end")
    expect(cleared.year).toHaveAttribute("data-placeholder", "true")
    expect(cleared.month).toHaveAttribute("data-placeholder", "true")
    expect(cleared.day).toHaveAttribute("data-placeholder", "true")
  })

  it("reverts an end-only typed date when focus leaves the field", async () => {
    const user = userEvent.setup()
    const props = getOptionalEmptyProps({ isRange: true })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    const end = getRangeDateSegments(region, "end")
    await typeIntoSegment(user, end.year, "2020")
    await typeIntoSegment(user, end.month, "01")
    await typeIntoSegment(user, end.day, "10")
    await user.click(document.body)

    await waitFor(() => {
      expect(end.year).toHaveAttribute("data-placeholder", "true")
    })
    expect(end.month).toHaveAttribute("data-placeholder", "true")
    expect(end.day).toHaveAttribute("data-placeholder", "true")
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
  })

  it("does not keep an end-only date visible when a required range submit fails", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getProps(
      {
        default: [],
        required: true,
        isRange: true,
        formId: "form",
        min: "1970-01-01",
        max: "2030-12-31",
      },
      { widgetMgr }
    )
    const setStringArrayValueSpy = vi.spyOn(widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    const end = getRangeDateSegments(region, "end")
    await typeIntoSegment(user, end.year, "2020")
    await typeIntoSegment(user, end.month, "01")
    await typeIntoSegment(user, end.day, "10")
    await user.click(document.body)

    await waitFor(() => {
      expect(end.year).toHaveAttribute("data-placeholder", "true")
    })

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
    expect(end.year).toHaveAttribute("data-placeholder", "true")
    expect(end.month).toHaveAttribute("data-placeholder", "true")
    expect(end.day).toHaveAttribute("data-placeholder", "true")
    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      ["2020-01-10"],
      expect.anything()
    )
  })

  it.each([
    ["optional", false],
    ["required", true],
  ])(
    "submits the saved range after a cleared start and end-only edit are discarded (%s)",
    async (_label, required) => {
      const user = userEvent.setup()
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      widgetMgr.setFormSubmitBehaviors("form", true)
      const props = getProps(
        {
          isRange: true,
          formId: "form",
          required,
          default: ["2020-01-01", "2020-01-10"],
          min: "1970-01-01",
          max: "2030-12-31",
        },
        { widgetMgr }
      )
      const setStringArrayValueSpy = vi.spyOn(widgetMgr, "setStringArrayValue")
      render(<DateInput {...props} />)
      setStringArrayValueSpy.mockClear()

      const region = screen.getByTestId("stDateInput")
      const start = getRangeDateSegments(region, "start")
      await clearSegment(user, start.year)
      await clearSegment(user, start.month)
      await clearSegment(user, start.day)

      const end = getRangeDateSegments(region, "end")
      await typeIntoSegment(user, end.year, "2020")
      await typeIntoSegment(user, end.month, "02")
      await typeIntoSegment(user, end.day, "02")
      await user.click(document.body)

      const restoredStart = getRangeDateSegments(region, "start")
      const restoredEnd = getRangeDateSegments(region, "end")
      expect(restoredStart.year).toHaveTextContent("2020")
      expect(restoredStart.month).toHaveTextContent("01")
      expect(restoredStart.day).toHaveTextContent("01")
      expect(restoredEnd.year).toHaveTextContent("2020")
      expect(restoredEnd.month).toHaveTextContent("01")
      expect(restoredEnd.day).toHaveTextContent("10")

      act(() => {
        widgetMgr.submitForm("form", undefined)
      })

      expect(sendRerunBackMsg).toHaveBeenCalled()
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
        props.element.id,
        [],
        expect.anything()
      )
      expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
        "2020-01-01",
        "2020-01-10",
      ])
    }
  )

  it.each([
    ["optional", false],
    ["required", true],
  ])(
    "commits a painted single date on blur when placeholder attributes remain (%s)",
    async (_label, required) => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        required,
        min: "1970-01-01",
        max: "2030-12-31",
      })
      const setStringArrayValueSpy = vi.spyOn(
        props.widgetMgr,
        "setStringArrayValue"
      )
      render(<DateInput {...props} />)
      setStringArrayValueSpy.mockClear()

      const region = screen.getByTestId("stDateInput")
      const { year, month, day } = getSingleDateSegments(region)
      await typeIntoSegment(user, year, "2020")
      await typeIntoSegment(user, month, "02")
      await typeIntoSegment(user, day, "06")
      const field = screen.getByTestId("stDateInputField")
      // React Aria can leave data-placeholder set after the digits are visible.
      // Apply it in capture so blur still sees the painted date.
      field.addEventListener(
        "focusout",
        () => {
          field.querySelectorAll('[role="spinbutton"]').forEach(segment => {
            segment.setAttribute("data-placeholder", "true")
          })
        },
        true
      )
      await user.click(document.body)

      await waitFor(() => {
        expect(setStringArrayValueSpy).toHaveBeenCalledWith(
          props.element.id,
          ["2020-02-06"],
          expect.anything()
        )
      })
      expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
        props.element.id,
        [],
        expect.anything()
      )
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    }
  )
})

describe("DateInput no-op interactions", () => {
  // Wait for WidgetStateManager's macrotask flush so a missed rerun would still be observed.
  async function flushScheduledRerun(): Promise<void> {
    await act(async () => {
      await new Promise(resolve => {
        setTimeout(resolve, 0)
      })
    })
  }

  function renderWithRerunSpy(elementProps: Partial<DateInputProto>): {
    sendRerunBackMsg: ReturnType<typeof vi.fn>
    setStringArrayValueSpy: ReturnType<typeof vi.spyOn>
    props: Props
  } {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getProps(elementProps, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()
    return { sendRerunBackMsg, setStringArrayValueSpy, props }
  }

  it("does not commit an unavailable calendar date", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, setStringArrayValueSpy } = renderWithRerunSpy({
      default: ["2024-03-08"],
      min: "2024-01-01",
      availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
      filterWeekdays: [6, 7],
    })

    const region = screen.getByTestId("stDateInput")
    await user.click(getSingleDateSegments(region).year)
    const sat = await screen.findByLabelText(/Saturday, March 9, 2024/)
    expect(sat).toHaveAttribute("aria-disabled", "true")
    expect(sat).toHaveAttribute("data-unavailable", "true")
    await user.click(sat)
    await flushScheduledRerun()

    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()

    await user.click(await screen.findByLabelText(/Monday, March 11, 2024/))
    await flushScheduledRerun()
    expect(setStringArrayValueSpy).toHaveBeenCalled()
    expect(sendRerunBackMsg).toHaveBeenCalledOnce()
  })

  it("does not strike through out-of-range unavailable cells", async () => {
    // ALLOW mode marks every out-of-range day unavailable; those cells also
    // get data-disabled. Strike-through must not override the faded style.
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({
          default: ["2024-03-15"],
          min: "2024-03-01",
          max: "2024-03-31",
          availabilityMode: DateInputProto.AvailabilityMode.ALLOW,
          filterWeekdays: [1],
        })}
      />
    )
    const region = screen.getByTestId("stDateInput")
    await user.click(getSingleDateSegments(region).year)
    const inRangeUnavailable = await screen.findByLabelText(
      /Saturday, March 9, 2024/
    )
    expect(inRangeUnavailable).toHaveAttribute("data-unavailable", "true")
    expect(inRangeUnavailable).not.toHaveAttribute("data-disabled")
    expect(getComputedStyle(inRangeUnavailable).textDecoration).toMatch(
      /line-through/
    )

    const outOfRange = await screen.findByLabelText(
      /Thursday, February 29, 2024/
    )
    expect(outOfRange).toHaveAttribute("data-disabled", "true")
    expect(outOfRange).toHaveAttribute("data-unavailable", "true")
    expect(getComputedStyle(outOfRange).textDecoration).not.toMatch(
      /line-through/
    )
  })

  it("keeps strike-through and skips underline when today is unavailable", async () => {
    vi.setSystemTime(new Date(2024, 2, 9)) // Saturday, March 9, 2024
    try {
      const user = userEvent.setup()
      render(
        <DateInput
          {...getProps({
            default: ["2024-03-08"],
            min: "2024-01-01",
            availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
            filterWeekdays: [6, 7],
          })}
        />
      )

      const region = screen.getByTestId("stDateInput")
      await user.click(getSingleDateSegments(region).year)
      const todayUnavailable = await screen.findByLabelText(
        /Saturday, March 9, 2024/
      )
      expect(todayUnavailable).toHaveAttribute("data-today")
      expect(todayUnavailable).toHaveAttribute("data-unavailable", "true")
      const decoration = getComputedStyle(todayUnavailable).textDecoration
      expect(decoration).toMatch(/line-through/)
      expect(decoration).not.toMatch(/underline/)
    } finally {
      vi.useRealTimers()
    }
  })

  it.each([
    {
      name: "NONE",
      elementProps: {},
      description:
        "Use arrow keys to navigate dates. Enter to select. Escape to close.",
    },
    {
      name: "empty BLOCK",
      elementProps: {
        availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
      },
      description:
        "Use arrow keys to navigate dates. Enter to select. Escape to close.",
    },
    {
      name: "BLOCK",
      elementProps: {
        availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
        filterWeekdays: [6, 7],
      },
      description:
        "Use arrow keys to navigate dates. Enter to select. Escape to close. Some dates are unavailable and cannot be selected.",
    },
  ])(
    "active calendar accessible description for $name availability",
    async ({ elementProps, description }) => {
      const user = userEvent.setup()
      render(
        <DateInput
          {...getProps({
            default: ["2024-03-08"],
            min: "2024-01-01",
            ...elementProps,
          })}
        />
      )

      const region = screen.getByTestId("stDateInput")
      await user.click(getSingleDateSegments(region).year)
      await screen.findByTestId("stDateInputCalendar")
      await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

      await waitFor(() => {
        expect(screen.getByTestId("stDateInputCalendar")).toHaveAttribute(
          "role",
          "dialog"
        )
      })
      expect(
        screen.getByTestId("stDateInputCalendar")
      ).toHaveAccessibleDescription(description)
    }
  )

  it("does not commit a typed unavailable date and shows an error", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, setStringArrayValueSpy } = renderWithRerunSpy({
      default: ["2024-03-08"],
      min: "2024-01-01",
      format: "YYYY/MM/DD",
      availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
      filterWeekdays: [6, 7],
    })

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)
    await typeIntoSegment(user, year, "2024")
    await typeIntoSegment(user, month, "03")
    await typeIntoSegment(user, day, "09")

    const errorIcon = await screen.findByTestId("stTooltipErrorHoverTarget")
    expect(errorIcon).toBeVisible()
    act(() => setInteractionModality("pointer"))
    await user.hover(errorIcon)
    expect(
      await screen.findByTestId("stTooltipErrorContent")
    ).toHaveTextContent(
      "Error: Date is unavailable. Choose an available date."
    )

    await user.keyboard("{Escape}")
    await flushScheduledRerun()
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("does not commit a pasted unavailable date", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, setStringArrayValueSpy } = renderWithRerunSpy({
      default: ["2024-03-08"],
      min: "2024-01-01",
      format: "YYYY/MM/DD",
      availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
      filterWeekdays: [6, 7],
    })

    const region = screen.getByTestId("stDateInput")
    await user.click(getSingleDateSegments(region).year)
    await user.paste("2024/03/09")
    await flushScheduledRerun()

    expect(
      await screen.findByTestId("stTooltipErrorHoverTarget")
    ).toBeVisible()
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("allows a non-contiguous range across unavailable weekends", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, setStringArrayValueSpy } = renderWithRerunSpy({
      isRange: true,
      default: ["2024-03-08", "2024-03-11"],
      min: "2024-01-01",
      availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
      filterWeekdays: [6, 7],
    })

    const region = screen.getByTestId("stDateInput")
    await user.click(getRangeDateSegments(region, "start").year)

    const saturday = await screen.findByLabelText(/Saturday, March 9, 2024/)
    expect(saturday).toHaveAttribute("data-unavailable", "true")
    expect(saturday).toHaveAttribute("aria-disabled", "true")

    await user.click(await screen.findByLabelText(/Friday, March 8, 2024/))
    await flushScheduledRerun()
    expect(setStringArrayValueSpy).toHaveBeenCalledWith(
      expect.anything(),
      ["2024-03-08"],
      expect.objectContaining({ fromUser: true })
    )
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await user.click(await screen.findByLabelText(/Monday, March 11, 2024/))
    await flushScheduledRerun()
    expect(setStringArrayValueSpy).toHaveBeenCalledWith(
      expect.anything(),
      ["2024-03-08", "2024-03-11"],
      expect.objectContaining({ fromUser: true })
    )
    expect(sendRerunBackMsg).toHaveBeenCalledOnce()
  })

  it("does not commit an unavailable range endpoint from the calendar", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, setStringArrayValueSpy } = renderWithRerunSpy({
      isRange: true,
      default: ["2024-03-08", "2024-03-11"],
      min: "2024-01-01",
      availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
      filterWeekdays: [6, 7],
    })

    const region = screen.getByTestId("stDateInput")
    await user.click(getRangeDateSegments(region, "start").year)
    const saturday = await screen.findByLabelText(/Saturday, March 9, 2024/)
    await user.click(saturday)
    await flushScheduledRerun()

    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
  })

  it.each([
    ["whole-range", "2024/03/09 – 2024/03/11"],
    ["single-date", "2024/03/09"],
  ])(
    "blocks required form submit after pasting an unavailable %s endpoint",
    async (_label, pasteText) => {
      const user = userEvent.setup()
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      widgetMgr.setFormSubmitBehaviors("form", true)
      const props = getProps(
        {
          isRange: true,
          formId: "form",
          required: true,
          default: ["2024-03-08", "2024-03-11"],
          min: "2024-01-01",
          format: "YYYY/MM/DD",
          availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
          filterWeekdays: [6, 7],
        },
        { widgetMgr }
      )
      const setStringArrayValueSpy = vi.spyOn(widgetMgr, "setStringArrayValue")
      render(<DateInput {...props} />)
      setStringArrayValueSpy.mockClear()

      const region = screen.getByTestId("stDateInput")
      await user.click(getRangeDateSegments(region, "start").year)
      await user.paste(pasteText)

      expect(
        await screen.findByTestId("stTooltipErrorHoverTarget")
      ).toBeVisible()

      act(() => {
        widgetMgr.submitForm("form", undefined)
      })

      expect(sendRerunBackMsg).not.toHaveBeenCalled()
      expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
        props.element.id,
        expect.arrayContaining(["2024-03-09"]),
        expect.anything()
      )
    }
  )

  it("blocks required form submit after pasting an unavailable day segment", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    widgetMgr.setFormSubmitBehaviors("form", true)
    const props = getProps(
      {
        isRange: true,
        formId: "form",
        required: true,
        default: ["2024-03-08", "2024-03-11"],
        min: "2024-01-01",
        format: "YYYY/MM/DD",
        availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
        filterWeekdays: [6, 7],
      },
      { widgetMgr }
    )
    const setStringArrayValueSpy = vi.spyOn(widgetMgr, "setStringArrayValue")
    render(<DateInput {...props} />)
    setStringArrayValueSpy.mockClear()

    const region = screen.getByTestId("stDateInput")
    const { day } = getRangeDateSegments(region, "start")
    await user.click(day)
    await user.paste("09")

    expect(
      await screen.findByTestId("stTooltipErrorHoverTarget")
    ).toBeVisible()

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(setStringArrayValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      expect.arrayContaining(["2024-03-09"]),
      expect.anything()
    )
  })

  it("snaps the Past Week preset to Monday through Friday when today is a Saturday and weekends are unavailable", async () => {
    const user = userEvent.setup()
    // On Saturday 2024-03-16, Past Week spans Saturday to Saturday and snaps
    // to Monday through Friday.
    vi.setSystemTime(new Date(2024, 2, 16))
    try {
      const { setStringArrayValueSpy, props } = renderWithRerunSpy({
        isRange: true,
        default: ["2024-03-08", "2024-03-15"],
        min: "2020-01-01",
        max: "2024-12-31",
        availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
        filterWeekdays: [6, 7],
      })

      const region = screen.getByTestId("stDateInput")
      await user.click(getRangeDateSegments(region, "start").year)
      const quickSelect = await screen.findByRole("button", {
        name: /quick select/i,
      })
      await user.click(quickSelect)
      await user.click(
        await screen.findByRole("option", { name: "Past Week" })
      )
      await flushScheduledRerun()

      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        props.element.id,
        ["2024-03-11", "2024-03-15"],
        expect.objectContaining({ fromUser: true })
      )
    } finally {
      vi.useRealTimers()
    }
  })

  it("does not commit or rerun when re-picking the selected calendar date", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, setStringArrayValueSpy, props } =
      renderWithRerunSpy({ default: ["2024-06-15"], min: "2024-01-01" })

    const region = screen.getByTestId("stDateInput")
    await user.click(getSingleDateSegments(region).year)
    await user.click(await screen.findByLabelText(/Saturday, June 15, 2024/))
    await flushScheduledRerun()

    expect(screen.queryByTestId("stDateInputCalendar")).not.toBeInTheDocument()
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()

    // A different date still commits and reruns.
    await user.click(getSingleDateSegments(region).year)
    await user.click(await screen.findByLabelText(/Sunday, June 16, 2024/))
    await flushScheduledRerun()

    expect(setStringArrayValueSpy).toHaveBeenCalledExactlyOnceWith(
      props.element.id,
      ["2024-06-16"],
      expect.objectContaining({ fromUser: true })
    )
    expect(sendRerunBackMsg).toHaveBeenCalledOnce()
  })

  it("does not commit or rerun when re-picking the same required range", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, setStringArrayValueSpy, props } =
      renderWithRerunSpy({
        isRange: true,
        required: true,
        default: ["2024-03-06", "2024-03-10"],
        min: "2024-01-01",
      })

    const region = screen.getByTestId("stDateInput")
    await user.click(getRangeDateSegments(region, "start").year)
    await user.click(await screen.findByLabelText(/Wednesday, March 6, 2024/))
    await user.click(await screen.findByLabelText(/Sunday, March 10, 2024/))
    await flushScheduledRerun()

    expect(screen.queryByTestId("stDateInputCalendar")).not.toBeInTheDocument()
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()

    // A different range still commits and reruns.
    await user.click(getRangeDateSegments(region, "start").year)
    await user.click(await screen.findByLabelText(/Wednesday, March 6, 2024/))
    await user.click(await screen.findByLabelText(/Tuesday, March 12, 2024/))
    await flushScheduledRerun()

    expect(setStringArrayValueSpy).toHaveBeenCalledExactlyOnceWith(
      props.element.id,
      ["2024-03-06", "2024-03-12"],
      expect.objectContaining({ fromUser: true })
    )
    expect(sendRerunBackMsg).toHaveBeenCalledOnce()
  })

  it("does not commit or rerun when an empty optional field is edited back to empty", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, setStringArrayValueSpy } = renderWithRerunSpy({
      default: [],
      required: false,
      min: "1970-01-01",
      max: "2030-12-31",
    })

    const region = screen.getByTestId("stDateInput")
    const { year, month, day } = getSingleDateSegments(region)
    await typeIntoSegment(user, year, "2020")
    await typeIntoSegment(user, month, "02")
    await typeIntoSegment(user, day, "06")
    await clearSegment(user, year)
    await clearSegment(user, month)
    await clearSegment(user, day)
    await user.click(document.body)
    await flushScheduledRerun()

    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })
})
