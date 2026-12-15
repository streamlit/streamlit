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

import { render } from "~lib/test_util"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import DateInput, { type Props } from "./DateInput"

type Preset = { label: string; dates: string[] }

const getProps = (
  elementProps: Partial<DateInputProto> = {},
  presets: Preset[] = []
): Props => ({
  element: DateInputProto.create({
    id: "1",
    label: "Label",
    default: ["2024-03-13"],
    min: "2024-01-01",
    max: "2024-12-31",
    format: "YYYY/MM/DD",
    quickSelectOptions: presets.map(preset =>
      DateInputProto.QuickSelectOption.create(preset)
    ),
    ...elementProps,
  }),
  disabled: false,
  widgetMgr: new WidgetStateManager({
    sendRerunBackMsg: vi.fn(),
    formsDataChanged: vi.fn(),
  }),
})

const custom = DateInputProto.QuickSelectMode.CUSTOM
const hidden = DateInputProto.QuickSelectMode.HIDDEN

/** Opens the passive calendar by focusing the first segment, as a user would. */
const openCalendar = async (
  user: ReturnType<typeof userEvent.setup>,
  segmentName: RegExp
): Promise<void> => {
  const region = screen.getByTestId("stDateInput")
  await user.click(
    within(region).getAllByRole("spinbutton", { name: segmentName })[0]
  )
  await screen.findByTestId("stDateInputCalendar")
}

const openQuickSelect = async (
  user: ReturnType<typeof userEvent.setup>,
  name: string
): Promise<HTMLElement> => {
  const trigger = await screen.findByRole("button", { name })
  await user.click(trigger)
  return trigger
}

describe("DateInput custom quick select (single date)", () => {
  const presets: Preset[] = [
    { label: "Yesterday", dates: ["2024-03-12"] },
    { label: "Next Monday", dates: ["2024-03-18"] },
  ]

  it("shows the presets in order below the calendar", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps({ quickSelectMode: custom }, presets)} />)
    await openCalendar(user, /year/i)

    expect(screen.getByText("Date")).toBeVisible()
    await openQuickSelect(user, "Quick select a date")
    const options = await screen.findAllByRole("option")
    expect(options.map(option => option.textContent)).toEqual([
      "Yesterday",
      "Next Monday",
    ])
  })

  it("commits the date, keeps the calendar open, and shows the label", async () => {
    const user = userEvent.setup()
    const props = getProps({ quickSelectMode: custom }, presets)
    render(<DateInput {...props} />)
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    await openCalendar(user, /year/i)

    const trigger = await openQuickSelect(user, "Quick select a date")
    expect(trigger).toHaveTextContent("Select...")
    await user.click(
      await screen.findByRole("option", { name: "Next Monday" })
    )

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      expect.anything(),
      ["2024-03-18"],
      expect.objectContaining({ fromUser: true })
    )
    // Only the list closes; the calendar stays open with the preset shown.
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
    expect(
      screen.getByRole("button", { name: "Quick select a date" })
    ).toHaveTextContent("Next Monday")
  })

  it("exposes the full label as a tooltip on the (truncated) trigger text", async () => {
    const user = userEvent.setup()
    const longLabel = "The first Monday of the next fiscal quarter"
    const props = getProps({ quickSelectMode: custom }, [
      { label: longLabel, dates: ["2024-03-18"] },
    ])
    render(<DateInput {...props} />)
    await openCalendar(user, /year/i)
    await user.click(
      await screen.findByRole("button", { name: "Quick select a date" })
    )
    await user.click(await screen.findByRole("option", { name: longLabel }))

    expect(await screen.findByTitle(longLabel)).toBeVisible()
  })

  it("shows the first label when presets share a date", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({ quickSelectMode: custom, default: ["2024-03-12"] }, [
          { label: "First", dates: ["2024-03-12"] },
          { label: "Second", dates: ["2024-03-12"] },
        ])}
      />
    )
    await openCalendar(user, /year/i)

    const trigger = await openQuickSelect(user, "Quick select a date")
    expect(trigger).toHaveTextContent("First")
    expect(await screen.findByRole("option", { name: "Second" })).toBeEnabled()
  })

  it("disables presets outside min/max and on unavailable dates", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps(
          {
            quickSelectMode: custom,
            // 2024-03-16 is a Saturday.
            availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
            filterWeekdays: [6, 7],
          },
          [
            { label: "Too early", dates: ["2023-12-31"] },
            { label: "Too late", dates: ["2025-01-01"] },
            { label: "Saturday", dates: ["2024-03-16"] },
            { label: "Friday", dates: ["2024-03-15"] },
          ]
        )}
      />
    )
    await openCalendar(user, /year/i)
    await openQuickSelect(user, "Quick select a date")

    for (const name of ["Too early", "Too late", "Saturday"]) {
      expect(await screen.findByRole("option", { name })).toHaveAttribute(
        "aria-disabled",
        "true"
      )
    }
    expect(screen.getByRole("option", { name: "Friday" })).toBeEnabled()
  })

  it("keeps the row visible when every preset is disabled", async () => {
    const user = userEvent.setup()
    const props = getProps({ quickSelectMode: custom }, [
      { label: "Too early", dates: ["2020-01-01"] },
    ])
    render(<DateInput {...props} />)
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    await openCalendar(user, /year/i)
    await openQuickSelect(user, "Quick select a date")

    const option = await screen.findByRole("option", { name: "Too early" })
    expect(option).toHaveAttribute("aria-disabled", "true")
    await user.click(option)
    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()
  })

  it("clears when the active preset is chosen again on an empty default", async () => {
    const user = userEvent.setup()
    const props = getProps({ quickSelectMode: custom, default: [] }, presets)
    render(<DateInput {...props} />)
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    await openCalendar(user, /year/i)

    await openQuickSelect(user, "Quick select a date")
    await user.click(await screen.findByRole("option", { name: "Yesterday" }))
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      expect.anything(),
      ["2024-03-12"],
      expect.anything()
    )

    await openCalendar(user, /year/i)
    await openQuickSelect(user, "Quick select a date")
    await user.click(await screen.findByRole("option", { name: "Yesterday" }))
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      expect.anything(),
      [],
      expect.objectContaining({ fromUser: true })
    )
  })

  it("does not clear the value when the widget is required", async () => {
    const user = userEvent.setup()
    const props = getProps(
      { quickSelectMode: custom, default: [], required: true },
      presets
    )
    render(<DateInput {...props} />)
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    await openCalendar(user, /year/i)

    await openQuickSelect(user, "Quick select a date")
    await user.click(await screen.findByRole("option", { name: "Yesterday" }))
    await openCalendar(user, /year/i)
    await openQuickSelect(user, "Quick select a date")
    await user.click(await screen.findByRole("option", { name: "Yesterday" }))

    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenLastCalledWith(
      expect.anything(),
      [],
      expect.anything()
    )
  })

  it("keeps the calendar open while the quick-select list is used", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps({ quickSelectMode: custom }, presets)} />)
    await openCalendar(user, /year/i)

    await openQuickSelect(user, "Quick select a date")
    await screen.findAllByRole("option")

    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
  })

  it("skips disabled presets with the arrow keys", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...getProps({ quickSelectMode: custom }, [
          { label: "First", dates: ["2024-03-12"] },
          { label: "Too early", dates: ["2020-01-01"] },
          { label: "Third", dates: ["2024-03-14"] },
        ])}
      />
    )
    await openCalendar(user, /year/i)
    await openQuickSelect(user, "Quick select a date")
    const listbox = await screen.findByRole("listbox")
    await waitFor(() => expect(listbox).toHaveFocus())

    await user.keyboard("{ArrowDown}")
    expect(screen.getByRole("option", { name: "First" })).toHaveFocus()
    await user.keyboard("{ArrowDown}")

    expect(screen.getByRole("option", { name: "Third" })).toHaveFocus()
    expect(screen.getByRole("option", { name: "Too early" })).not.toHaveFocus()
  })

  it("returns focus to the trigger when Escape closes only the list", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps({ quickSelectMode: custom }, presets)} />)
    await openCalendar(user, /year/i)
    const trigger = await openQuickSelect(user, "Quick select a date")
    await screen.findAllByRole("option")

    await user.keyboard("{Escape}")

    await waitFor(() =>
      expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
    )
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
    expect(trigger).toHaveFocus()
  })

  it("closes only the list when Tab is pressed inside it", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps({ quickSelectMode: custom }, presets)} />)
    await openCalendar(user, /year/i)
    await openQuickSelect(user, "Quick select a date")
    await screen.findAllByRole("option")

    await user.tab()

    await waitFor(() =>
      expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
    )
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
  })

  it("moves Tab from the calendar to the trigger, then closes the calendar", async () => {
    const user = userEvent.setup()
    render(<DateInput {...getProps({ quickSelectMode: custom }, presets)} />)
    await openCalendar(user, /year/i)
    const calendar = screen.getByTestId("stDateInputCalendar")
    act(() => {
      within(calendar).getByRole("button", { name: "Previous month" }).focus()
    })

    await user.tab()
    expect(
      screen.getByRole("button", { name: "Quick select a date" })
    ).toHaveFocus()
    expect(calendar).toBeVisible()

    await user.tab()
    await waitFor(() =>
      expect(
        screen.queryByTestId("stDateInputCalendar")
      ).not.toBeInTheDocument()
    )
  })

  it("shows no row for the default and hidden modes", async () => {
    const user = userEvent.setup()
    const { unmount } = render(<DateInput {...getProps({}, presets)} />)
    await openCalendar(user, /year/i)
    expect(
      screen.queryByRole("button", { name: /quick select/i })
    ).not.toBeInTheDocument()
    unmount()

    render(<DateInput {...getProps({ quickSelectMode: hidden })} />)
    await openCalendar(user, /year/i)
    expect(
      screen.queryByRole("button", { name: /quick select/i })
    ).not.toBeInTheDocument()
  })
})

describe("DateInput custom quick select (date range)", () => {
  const rangeProps = (
    elementProps: Partial<DateInputProto>,
    presets: Preset[]
  ): Props =>
    getProps(
      {
        isRange: true,
        default: ["2024-03-04", "2024-03-08"],
        ...elementProps,
      },
      presets
    )
  const presets: Preset[] = [
    { label: "March", dates: ["2024-03-01", "2024-03-31"] },
    { label: "Q1", dates: ["2024-01-01", "2024-03-31"] },
  ]

  it("replaces the built-in presets and commits the chosen range", async () => {
    const user = userEvent.setup()
    // A 1970 minimum would show the built-in presets in default mode.
    const props = rangeProps(
      { quickSelectMode: custom, min: "1970-01-01" },
      presets
    )
    render(<DateInput {...props} />)
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    await openCalendar(user, /year.*start date/i)

    await openQuickSelect(user, "Quick select a date range")
    expect(
      (await screen.findAllByRole("option")).map(option => option.textContent)
    ).toEqual(["March", "Q1"])
    await user.click(screen.getByRole("option", { name: "Q1" }))

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      expect.anything(),
      ["2024-01-01", "2024-03-31"],
      expect.objectContaining({ fromUser: true })
    )
    // Range presets keep the calendar open.
    expect(screen.getByTestId("stDateInputCalendar")).toBeVisible()
  })

  it("shows custom presets even when the default rule would hide them", async () => {
    const user = userEvent.setup()
    // min is within two years of today, so default mode shows no row.
    const year = new Date().getFullYear()
    render(
      <DateInput
        {...rangeProps(
          {
            quickSelectMode: custom,
            min: `${year}-01-01`,
            max: `${year}-12-31`,
            default: [`${year}-03-04`, `${year}-03-08`],
          },
          presets
        )}
      />
    )
    await openCalendar(user, /year.*start date/i)

    expect(
      await screen.findByRole("button", { name: "Quick select a date range" })
    ).toBeVisible()
  })

  it("does not fall back to built-in presets when every custom preset is skipped", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...rangeProps({ quickSelectMode: custom, min: "1970-01-01" }, [
          { label: "Malformed", dates: ["2024-03-01"] },
        ])}
      />
    )
    await openCalendar(user, /year.*start date/i)

    expect(
      screen.queryByRole("button", { name: /quick select/i })
    ).not.toBeInTheDocument()
  })

  it("hides the built-in presets in hidden mode", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...rangeProps({ quickSelectMode: hidden, min: "1970-01-01" }, [])}
      />
    )
    await openCalendar(user, /year.*start date/i)

    expect(
      screen.queryByRole("button", { name: /quick select/i })
    ).not.toBeInTheDocument()
  })

  it("disables inverted, out-of-bounds, and unavailable-endpoint ranges but not interior gaps", async () => {
    const user = userEvent.setup()
    render(
      <DateInput
        {...rangeProps(
          {
            quickSelectMode: custom,
            // 2024-03-09 and 2024-03-10 are Saturday and Sunday.
            availabilityMode: DateInputProto.AvailabilityMode.BLOCK,
            filterWeekdays: [6, 7],
          },
          [
            { label: "Inverted", dates: ["2024-03-08", "2024-03-04"] },
            { label: "Before min", dates: ["2023-12-01", "2024-03-04"] },
            { label: "Weekend start", dates: ["2024-03-09", "2024-03-12"] },
            { label: "Weekend end", dates: ["2024-03-04", "2024-03-10"] },
            { label: "Across weekend", dates: ["2024-03-08", "2024-03-11"] },
          ]
        )}
      />
    )
    await openCalendar(user, /year.*start date/i)
    await openQuickSelect(user, "Quick select a date range")

    for (const name of [
      "Inverted",
      "Before min",
      "Weekend start",
      "Weekend end",
    ]) {
      expect(await screen.findByRole("option", { name })).toHaveAttribute(
        "aria-disabled",
        "true"
      )
    }
    expect(
      screen.getByRole("option", { name: "Across weekend" })
    ).toBeEnabled()
  })
})
