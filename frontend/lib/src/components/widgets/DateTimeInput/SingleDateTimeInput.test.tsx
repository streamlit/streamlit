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
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"

import { DateTimeInput as DateTimeInputProto } from "@streamlit/protobuf"

import IsSidebarContext from "~lib/components/core/IsSidebarContext"
import { render } from "~lib/test_util"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import DateTimeInput, { type Props } from "./DateTimeInput"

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

const getFieldSegment = (
  type: "year" | "month" | "day" | "hour" | "minute"
): HTMLElement =>
  within(screen.getByTestId("stDateTimeInputField")).getByRole("spinbutton", {
    name: new RegExp(type, "i"),
  })

/** Enters the active calendar from the inline year segment. */
const enterActiveCalendar = async (
  user: ReturnType<typeof userEvent.setup>
): Promise<HTMLElement> => {
  await user.click(getFieldSegment("year"))
  await screen.findByTestId("stDateTimeInputCalendar")
  await user.keyboard("{Alt>}{ArrowDown}{/Alt}")
  await waitFor(() => {
    expect(
      screen.getByRole("button", { name: /November 19, 2025/ })
    ).toHaveFocus()
  })
  return screen.getByTestId("stDateTimeInputCalendar")
}

describe("SingleDateTimeInput", () => {
  describe("calendar popover", () => {
    it("still opens and commits a date when rendered in the sidebar", async () => {
      const user = userEvent.setup()
      const props = getProps()
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <IsSidebarContext.Provider value={true}>
          <DateTimeInput {...props} />
          <button type="button">Outside</button>
        </IsSidebarContext.Provider>
      )
      spy.mockClear()

      await user.click(getFieldSegment("year"))
      const calendar = await screen.findByTestId("stDateTimeInputCalendar")
      await user.click(
        within(calendar).getByRole("button", { name: /November 20, 2025/ })
      )
      expect(calendar).toBeVisible()
      expect(spy).not.toHaveBeenCalled()

      await user.click(screen.getByRole("button", { name: "Outside" }))

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2025-11-20T16:45"],
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(
        screen.queryByTestId("stDateTimeInputCalendar")
      ).not.toBeInTheDocument()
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

      await user.click(getFieldSegment("year"))
      expect(
        await screen.findByTestId("stDateTimeInputCalendar")
      ).toBeVisible()
    })

    it("Alt+ArrowDown reopens a calendar closed with Escape in active mode", async () => {
      const user = userEvent.setup()
      render(<DateTimeInput {...getProps()} />)

      await user.click(getFieldSegment("year"))
      await screen.findByTestId("stDateTimeInputCalendar")
      await user.keyboard("{Escape}")
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(getFieldSegment("minute")).toHaveFocus()

      await user.keyboard("{Alt>}{ArrowDown}{/Alt}")

      const calendar = await screen.findByTestId("stDateTimeInputCalendar")
      expect(calendar).toHaveAttribute("role", "dialog")
      await waitFor(() => {
        expect(
          within(calendar).getByRole("button", { name: /November 19, 2025/ })
        ).toHaveFocus()
      })
    })

    it("Tab from a passive calendar control commits the edit and returns focus to the field", async () => {
      const user = userEvent.setup()
      const props = getProps()
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      await user.click(getFieldSegment("hour"))
      await user.keyboard("{ArrowUp}")
      const calendar = screen.getByTestId("stDateTimeInputCalendar")
      expect(calendar).not.toHaveAttribute("role", "dialog")

      const prevMonth = within(calendar).getByLabelText("Previous month")
      act(() => prevMonth.focus())
      await user.tab()

      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateTimeInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(getFieldSegment("minute")).toHaveFocus()
      expect(spy).toHaveBeenCalledTimes(1)
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["2025-11-19T17:45"],
        expect.objectContaining({ fromUser: true })
      )
    })

    it("Shift+Tab from the first active calendar control wraps focus to the popover time", async () => {
      const user = userEvent.setup()
      render(<DateTimeInput {...getProps()} />)
      const calendar = await enterActiveCalendar(user)

      const prevMonth = within(calendar).getByLabelText("Previous month")
      act(() => prevMonth.focus())
      await user.tab({ shift: true })

      const timeRow = within(calendar).getByTestId(
        "stDateTimeInputPopoverTime"
      )
      expect(
        within(timeRow).getByRole("spinbutton", { name: /minute/i })
      ).toHaveFocus()
      expect(prevMonth).not.toHaveFocus()
      expect(calendar).toBeVisible()
    })

    it("Shift+Tab from the focused day moves focus to the previous calendar control", async () => {
      const user = userEvent.setup()
      render(<DateTimeInput {...getProps()} />)
      const calendar = await enterActiveCalendar(user)

      await user.tab({ shift: true })

      expect(within(calendar).getByLabelText("Next month")).toHaveFocus()
      expect(
        within(calendar).getByRole("button", { name: /November 19, 2025/ })
      ).not.toHaveFocus()
      expect(calendar).toBeVisible()
    })

    it("Tab from the last popover time segment wraps focus to the first calendar control", async () => {
      const user = userEvent.setup()
      render(<DateTimeInput {...getProps()} />)
      const calendar = await enterActiveCalendar(user)

      const timeRow = within(calendar).getByTestId(
        "stDateTimeInputPopoverTime"
      )
      const minute = within(timeRow).getByRole("spinbutton", {
        name: /minute/i,
      })
      act(() => minute.focus())
      await user.tab()

      expect(within(calendar).getByLabelText("Previous month")).toHaveFocus()
      expect(minute).not.toHaveFocus()
      expect(calendar).toBeVisible()
    })

    it("keeps the calendar open without committing when focus leaves to no target", async () => {
      const user = userEvent.setup()
      const props = getProps()
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      await user.click(getFieldSegment("hour"))
      await user.keyboard("{ArrowUp}")
      // A null relatedTarget (e.g. the window losing focus) is not a leave.
      fireEvent.blur(screen.getByTestId("stDateTimeInputField"), {
        relatedTarget: null,
      })

      expect(screen.getByTestId("stDateTimeInputCalendar")).toBeVisible()
      expect(spy).not.toHaveBeenCalled()
    })
  })

  describe("paste handling", () => {
    it.each([
      ["keeps pasted seconds when the step includes seconds", 30, "09:30:45"],
      ["drops pasted seconds when the step is minute-granular", 900, "09:30"],
    ])("%s", async (_label, step, expectedTime) => {
      const user = userEvent.setup()
      const props = getProps({ step })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      await user.click(getFieldSegment("year"))
      await user.paste("2025-06-15T09:30:45")

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          [`2025-06-15T${expectedTime}`],
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(getFieldSegment("minute")).toHaveTextContent("30")
    })

    it("ignores a paste into a focused segment once the widget is disabled", async () => {
      const user = userEvent.setup()
      const props = getProps()
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      const { rerender } = render(<DateTimeInput {...props} />)

      const year = getFieldSegment("year")
      await user.click(year)
      rerender(<DateTimeInput {...props} disabled />)
      expect(year).toHaveFocus()
      spy.mockClear()

      await user.paste("2024-03-15T09:30")

      expect(spy).not.toHaveBeenCalled()
      expect(year).toHaveTextContent("2025")
      expect(getFieldSegment("hour")).toHaveTextContent("16")
    })
  })

  describe("step-aware arrow keys", () => {
    it("does not snap a time segment to the step while the field is empty", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: [], step: 900 })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateTimeInput {...props} />)
      spy.mockClear()

      const minute = getFieldSegment("minute")
      await user.click(minute)
      // With no date yet, step-snapping does not run. The first ArrowUp fills
      // the empty minute with 00; the second increments it to 01, not 15.
      await user.keyboard("{ArrowUp}{ArrowUp}")

      expect(minute).toHaveTextContent("01")
      expect(minute).not.toHaveTextContent("15")
      expect(spy).not.toHaveBeenCalled()
    })
  })
})
