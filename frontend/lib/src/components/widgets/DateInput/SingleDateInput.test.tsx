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

import { act, screen, waitFor, within } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"

import { DateInput as DateInputProto } from "@streamlit/protobuf"

import IsSidebarContext from "~lib/components/core/IsSidebarContext"
import { render } from "~lib/test_util"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import DateInput, { type Props } from "./DateInput"

const getProps = (
  elementProps: Partial<DateInputProto> = {},
  widgetProps: Partial<Props> = {}
): Props => ({
  element: DateInputProto.create({
    id: "1",
    label: "Label",
    default: ["1970-01-20"],
    min: "1970-01-01",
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

const getSegments = (): {
  year: HTMLElement
  month: HTMLElement
  day: HTMLElement
} => {
  const region = screen.getByTestId("stDateInput")
  return {
    year: within(region).getByRole("spinbutton", { name: /year/i }),
    month: within(region).getByRole("spinbutton", { name: /month/i }),
    day: within(region).getByRole("spinbutton", { name: /day/i }),
  }
}

const typeIntoSegment = async (
  user: ReturnType<typeof userEvent.setup>,
  segment: HTMLElement,
  digits: string
): Promise<void> => {
  await user.click(segment)
  // One keystroke per digit matches React Aria's incremental segment editing.
  for (const digit of digits) {
    await user.keyboard(digit)
  }
}

const renderWithOutsideButton = (props: Props): void => {
  render(
    <>
      <DateInput {...props} />
      <button type="button">Outside</button>
    </>
  )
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

/** Renders a 2020-06-15 date input and enters its active calendar from the
 * year segment. */
const enterActiveCalendar = async (
  user: ReturnType<typeof userEvent.setup>
): Promise<HTMLElement> => {
  render(
    <DateInput {...getProps({ default: ["2020-06-15"], min: "2000-01-01" })} />
  )
  await user.click(getSegments().year)
  await screen.findByTestId("stDateInputCalendar")
  await user.keyboard("{Alt>}{ArrowDown}{/Alt}")
  await waitFor(() => {
    expect(screen.getByRole("button", { name: /June 15, 2020/ })).toHaveFocus()
  })
  return screen.getByTestId("stDateInputCalendar")
}

/** Single-mode tests run through DateInput so commits go through the real
 * WidgetStateManager. */
describe("SingleDateInput", () => {
  describe("calendar popover", () => {
    it("still opens and commits a date when rendered in the sidebar", async () => {
      const user = userEvent.setup()
      const props = getProps()
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(
        <IsSidebarContext.Provider value={true}>
          <DateInput {...props} />
        </IsSidebarContext.Provider>
      )
      spy.mockClear()

      await user.click(getSegments().year)
      const calendar = await screen.findByTestId("stDateInputCalendar")
      await user.click(
        within(calendar).getByRole("button", { name: /January 25, 1970/ })
      )

      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(spy).toHaveBeenCalledTimes(1)
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        ["1970-01-25"],
        expect.objectContaining({ fromUser: true })
      )
    })

    it("does not open the calendar when the clear button receives focus", async () => {
      const user = userEvent.setup()
      render(
        <DateInput
          {...getProps({ default: [], value: ["2020-01-01"], setValue: true })}
        />
      )

      act(() => {
        screen.getByRole("button", { name: "Clear date" }).focus()
      })
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()

      await user.click(getSegments().year)
      expect(await screen.findByTestId("stDateInputCalendar")).toBeVisible()
    })

    it("does not reopen the calendar when a field that became disabled is clicked", async () => {
      const user = userEvent.setup()
      const props = getProps()
      const { rerender } = render(<DateInput {...props} />)

      const { year, day } = getSegments()
      await user.click(year)
      await screen.findByTestId("stDateInputCalendar")
      await user.keyboard("{Escape}")
      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
      })

      rerender(<DateInput {...props} disabled />)
      await user.click(year)
      await user.click(day)

      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    })

    it("Alt+ArrowDown reopens a calendar closed with Escape in active mode", async () => {
      const user = userEvent.setup()
      render(<DateInput {...getProps()} />)

      const { year, day } = getSegments()
      await user.click(year)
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
        expect(
          within(calendar).getByRole("button", { name: /January 20, 1970/ })
        ).toHaveFocus()
      })
    })

    it("Shift+Tab from the first active calendar control wraps focus to the last one", async () => {
      const user = userEvent.setup()
      const calendar = await enterActiveCalendar(user)

      const prevMonth = within(calendar).getByLabelText("Previous month")
      act(() => prevMonth.focus())
      await user.tab({ shift: true })

      expect(
        within(calendar).getByRole("button", { name: /June 15, 2020/ })
      ).toHaveFocus()
      expect(prevMonth).not.toHaveFocus()
      expect(calendar).toBeVisible()
    })

    it("Shift+Tab from the focused day moves focus to the previous calendar control", async () => {
      const user = userEvent.setup()
      const calendar = await enterActiveCalendar(user)

      await user.tab({ shift: true })

      expect(within(calendar).getByLabelText("Next month")).toHaveFocus()
      expect(
        within(calendar).getByRole("button", { name: /June 15, 2020/ })
      ).not.toHaveFocus()
      expect(calendar).toBeVisible()
    })
  })

  describe("paste handling", () => {
    it.each([
      { segment: "month", text: "05", expected: "1970-05-20" },
      { segment: "day", text: "25", expected: "1970-01-25" },
    ] as const)(
      "pasting digits into the $segment segment replaces only that segment",
      async ({ segment, text, expected }) => {
        const user = userEvent.setup()
        const props = getProps()
        const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
        render(<DateInput {...props} />)
        spy.mockClear()

        const segments = getSegments()
        await user.click(segments[segment])
        await user.paste(text)

        await waitFor(() => {
          expect(spy).toHaveBeenCalledWith(
            props.element.id,
            [expected],
            expect.objectContaining({ fromUser: true })
          )
        })
        expect(segments[segment]).toHaveTextContent(text)
        expect(segments.year).toHaveTextContent("1970")
      }
    )

    it("fills an empty date from the min date when a day segment is pasted", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: [], min: "2019-07-01" })
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateInput {...props} />)
      spy.mockClear()

      const { year, month, day } = getSegments()
      expect(day).toHaveAttribute("data-placeholder", "true")
      await user.click(day)
      await user.paste("20")

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2019-07-20"],
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(year).toHaveTextContent("2019")
      expect(month).toHaveTextContent("07")
      expect(day).toHaveTextContent("20")
    })

    it.each([
      ["a day that does not exist in the month", "day", "31", "06"],
      ["an out-of-range month", "month", "13", "02"],
    ] as const)(
      "rejects pasting %s",
      async (_label, segment, text, unchangedText) => {
        const user = userEvent.setup()
        const props = getProps({ default: ["2019-02-06"] })
        const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
        render(<DateInput {...props} />)
        spy.mockClear()

        const segments = getSegments()
        await user.click(segments[segment])
        await user.paste(text)

        expect(spy).not.toHaveBeenCalled()
        expect(segments[segment]).toHaveTextContent(unchangedText)

        await user.click(document.body)
        expect(spy).not.toHaveBeenCalled()
        expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
          "2019-02-06",
        ])
      }
    )

    it("pasting a full date while the calendar button is focused updates the value", async () => {
      const user = userEvent.setup()
      const props = getProps()
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<DateInput {...props} />)
      spy.mockClear()

      await user.click(getSegments().day)
      await user.tab()
      expect(screen.getByRole("button", { name: "Choose date" })).toHaveFocus()

      await user.paste("2024/03/15")

      await waitFor(() => {
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2024-03-15"],
          expect.objectContaining({ fromUser: true })
        )
      })
      expect(getSegments().year).toHaveTextContent("2024")
    })

    it("ignores a paste into a focused segment once the widget is disabled", async () => {
      const user = userEvent.setup()
      const props = getProps()
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      const { rerender } = render(<DateInput {...props} />)

      const { year, month, day } = getSegments()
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

  describe("commit when focus leaves with the calendar open", () => {
    it.each([
      ["outside a form", "", 1],
      ["inside a form", "form", 0],
    ])(
      "commits a typed date when focus moves to another control (%s)",
      async (_label, formId, expectedReruns) => {
        const user = userEvent.setup()
        const sendRerunBackMsg = vi.fn()
        const widgetMgr = new WidgetStateManager({
          sendRerunBackMsg,
          formsDataChanged: vi.fn(),
        })
        widgetMgr.setFormSubmitBehaviors("form", true)
        const props = getProps({ formId }, { widgetMgr })
        const spy = vi.spyOn(widgetMgr, "setStringArrayValue")
        renderWithOutsideButton(props)
        spy.mockClear()
        sendRerunBackMsg.mockClear()

        const { year, month, day } = getSegments()
        await typeIntoSegment(user, year, "2020")
        await typeIntoSegment(user, month, "02")
        await typeIntoSegment(user, day, "06")
        expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
        expect(spy).not.toHaveBeenCalled()

        act(() => {
          screen.getByRole("button", { name: "Outside" }).focus()
        })

        await waitFor(() => {
          expect(
            screen.queryByTestId("stDateInputCalendar")
          ).not.toBeInTheDocument()
        })
        expect(spy).toHaveBeenCalledWith(
          props.element.id,
          ["2020-02-06"],
          expect.objectContaining({ formId, fromUser: true })
        )
        expect(widgetMgr.getStringArrayValue(props.element)).toEqual([
          "2020-02-06",
        ])
        await waitForRerunFlush()
        expect(sendRerunBackMsg).toHaveBeenCalledTimes(expectedReruns)
      }
    )

    it("does not write when an outside click dismisses an unedited calendar in a form", async () => {
      const user = userEvent.setup()
      const props = getProps({ formId: "form" })
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      const spy = vi.spyOn(props.widgetMgr, "setStringArrayValue")
      renderWithOutsideButton(props)
      spy.mockClear()

      await user.click(getSegments().year)
      await screen.findByTestId("stDateInputCalendar")
      await user.click(screen.getByRole("button", { name: "Outside" }))

      await waitFor(() => {
        expect(
          screen.queryByTestId("stDateInputCalendar")
        ).not.toBeInTheDocument()
      })
      expect(spy).not.toHaveBeenCalled()
      expect(getSegments().year).toHaveTextContent("1970")
    })
  })
})
