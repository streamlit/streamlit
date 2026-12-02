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

import type { ComponentProps } from "react"

import { CalendarDate } from "@internationalized/date"
import { screen, waitFor, within } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"

import { render } from "~lib/test_util"

import RangeDateInput from "./RangeDateInput"

type RangeDateInputProps = ComponentProps<typeof RangeDateInput>

const START = new CalendarDate(2019, 7, 6)
const END = new CalendarDate(2019, 7, 8)

const getProps = (
  overrides: Partial<RangeDateInputProps> = {}
): RangeDateInputProps => ({
  startValue: START,
  endValue: END,
  onChange: vi.fn(),
  minDate: new CalendarDate(1970, 1, 1),
  maxDate: undefined,
  format: "YYYY/MM/DD",
  disabled: false,
  clearable: true,
  required: false,
  suppressCommittedSync: false,
  onEdit: vi.fn(),
  label: "Label",
  error: null,
  locale: "en-US",
  isInSidebar: false,
  enableQuickSelect: false,
  focusedValue: START,
  onFocusChange: vi.fn(),
  onValidate: vi.fn(),
  onClose: vi.fn(),
  formCommit: undefined,
  formResetKey: 0,
  ...overrides,
})

const getRangeSegments = (
  part: "start" | "end"
): { year: HTMLElement; month: HTMLElement; day: HTMLElement } => {
  const field = screen.getByTestId("stDateInputField")
  return {
    year: within(field).getByRole("spinbutton", {
      name: new RegExp(`year.*${part} date`, "i"),
    }),
    month: within(field).getByRole("spinbutton", {
      name: new RegExp(`month.*${part} date`, "i"),
    }),
    day: within(field).getByRole("spinbutton", {
      name: new RegExp(`day.*${part} date`, "i"),
    }),
  }
}

const expectRangeDisplay = (
  start: [string, string, string],
  end: [string, string, string]
): void => {
  const startSegments = getRangeSegments("start")
  const endSegments = getRangeSegments("end")
  expect(startSegments.year).toHaveTextContent(start[0])
  expect(startSegments.month).toHaveTextContent(start[1])
  expect(startSegments.day).toHaveTextContent(start[2])
  expect(endSegments.year).toHaveTextContent(end[0])
  expect(endSegments.month).toHaveTextContent(end[1])
  expect(endSegments.day).toHaveTextContent(end[2])
}

describe("RangeDateInput", () => {
  describe("disabled state", () => {
    it("does not open the calendar when the disabled field is clicked", async () => {
      const user = userEvent.setup()
      const props = getProps({ disabled: true })
      render(<RangeDateInput {...props} />)

      await user.click(getRangeSegments("start").year)
      await user.click(screen.getByTestId("stDateInputField"))

      expect(
        screen.getByRole("button", { name: "Choose date range" })
      ).toBeDisabled()
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
      expect(props.onChange).not.toHaveBeenCalled()
    })
  })

  describe("committed value sync while an edit is in progress", () => {
    it("keeps the displayed range when the committed range is emptied while suppressCommittedSync is set", () => {
      const props = getProps({ suppressCommittedSync: true })
      const { rerender } = render(<RangeDateInput {...props} />)

      rerender(<RangeDateInput {...props} startValue={null} endValue={null} />)

      expectRangeDisplay(["2019", "07", "06"], ["2019", "07", "08"])
      expect(getRangeSegments("start").year).not.toHaveAttribute(
        "data-placeholder"
      )

      // Once the edit is no longer in progress, the pending empty value
      // is applied to the display.
      rerender(
        <RangeDateInput
          {...props}
          startValue={null}
          endValue={null}
          suppressCommittedSync={false}
        />
      )

      expectRangeDisplay(["yyyy", "mm", "dd"], ["yyyy", "mm", "dd"])
      expect(getRangeSegments("start").year).toHaveAttribute(
        "data-placeholder",
        "true"
      )
    })

    it("applies a new committed range even while suppressCommittedSync is set", () => {
      const props = getProps({ suppressCommittedSync: true })
      const { rerender } = render(<RangeDateInput {...props} />)

      rerender(
        <RangeDateInput
          {...props}
          startValue={new CalendarDate(2021, 3, 4)}
          endValue={new CalendarDate(2021, 3, 9)}
        />
      )

      expectRangeDisplay(["2021", "03", "04"], ["2021", "03", "09"])
      expect(getRangeSegments("start").year).not.toHaveTextContent("2019")
    })
  })

  describe("calendar selection from a partial range", () => {
    it("completes a single-day range when the start day of a start-only range is clicked", async () => {
      const user = userEvent.setup()
      const props = getProps({ endValue: null })
      render(<RangeDateInput {...props} />)

      await user.click(getRangeSegments("start").year)
      await user.click(
        await screen.findByRole("button", { name: /July 6, 2019/ })
      )

      await waitFor(() => {
        expect(props.onChange).toHaveBeenCalledWith([START, START])
      })
      expect(props.onChange).toHaveBeenCalledOnce()
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
      expectRangeDisplay(["2019", "07", "06"], ["2019", "07", "06"])
    })
  })
})
