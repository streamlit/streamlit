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

import { act, screen } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"

import {
  LabelVisibility as LabelVisibilityProto,
  TimeInput as TimeInputProto,
} from "@streamlit/protobuf"

import * as UseResizeObserver from "~lib/hooks/useResizeObserver"
import { fireCopyEvent, render, renderWithContexts } from "~lib/test_util"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import TimeInput, { type Props } from "./TimeInput"

function lastItem<T>(items: T[]): T {
  const last = items.at(-1)
  if (last === undefined) {
    throw new Error("Expected a last item")
  }
  return last
}

const getProps = (
  elementProps: Partial<TimeInputProto> = {},
  widgetProps: Partial<Props> = {}
): Props => ({
  element: TimeInputProto.create({
    id: "123",
    label: "Label",
    default: "12:45",
    step: 900,
    ...elementProps,
  }),
  disabled: false,
  widgetMgr: new WidgetStateManager({
    sendRerunBackMsg: vi.fn(),
    formsDataChanged: vi.fn(),
  }),
  ...widgetProps,
})

describe("TimeInput widget", () => {
  it("renders without crashing", () => {
    const props = getProps()
    render(<TimeInput {...props} />)
    const timeDisplay = screen.getByTestId("stTimeInputTimeDisplay")
    expect(timeDisplay).toBeInTheDocument()
  })

  it("shows a label", () => {
    const props = getProps()
    render(<TimeInput {...props} />)
    const widgetLabel = screen.getByText(props.element.label)
    expect(widgetLabel).toBeInTheDocument()
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when hidden", () => {
    const props = getProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.HIDDEN,
      },
    })
    render(<TimeInput {...props} />)

    const widgetLabel = screen.getByTestId("stWidgetLabel")
    expect(widgetLabel).toHaveStyle("visibility: hidden")
    expect(widgetLabel).not.toBeVisible()
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when collapsed", () => {
    const props = getProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED,
      },
    })
    render(<TimeInput {...props} />)

    const widgetLabel = screen.getByTestId("stWidgetLabel")
    expect(widgetLabel).toHaveStyle("display: none")
    expect(widgetLabel).not.toBeVisible()
  })

  it("sets widget value on mount", () => {
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)

    expect(props.widgetMgr.setStringValue).toHaveBeenCalledWith(
      props.element.id,
      props.element.default,
      { formId: props.element.formId, fragmentId: undefined, fromUser: false }
    )
  })

  it("can pass fragmentId to setStringValue", () => {
    const props = { ...getProps(), fragmentId: "myFragmentId" }
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)

    expect(props.widgetMgr.setStringValue).toHaveBeenCalledWith(
      props.element.id,
      props.element.default,
      {
        formId: props.element.formId,
        fragmentId: "myFragmentId",
        fromUser: false,
      }
    )
  })

  it("has correct className", () => {
    const props = getProps()
    render(<TimeInput {...props} />)

    const timeInput = screen.getByTestId("stTimeInput")
    expect(timeInput).toHaveClass("stTimeInput")
  })

  it("can be disabled", () => {
    const props = getProps({}, { disabled: true })
    render(<TimeInput {...props} />)
    const widgetLabel = screen.getByTestId("stWidgetLabel")
    expect(widgetLabel).toHaveAttribute("disabled")

    // The wrapper receives data-disabled explicitly from our component
    const timeDisplay = screen.getByTestId("stTimeInputTimeDisplay")
    expect(timeDisplay).toHaveAttribute("data-disabled")

    // Spinbuttons themselves must also be disabled
    const spinbuttons = screen.getAllByRole("spinbutton")
    for (const seg of spinbuttons) {
      expect(seg).toHaveAttribute("data-disabled")
      expect(seg).toHaveAttribute("aria-disabled", "true")
    }
  })

  it("has the correct default value", () => {
    const props = getProps()
    render(<TimeInput {...props} />)

    // React Aria renders hour and minute as individual spinbutton segments.
    // aria-valuenow holds the numeric value for each.
    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    expect(hourSegment).toHaveAttribute("aria-valuenow", "12")
    expect(minuteSegment).toHaveAttribute("aria-valuenow", "45")
  })

  it("shows only hour and minute segments (no seconds)", () => {
    const props = getProps()
    render(<TimeInput {...props} />)

    // granularity is always "minute" (2 spinbuttons) regardless of step
    const segments = screen.getAllByRole("spinbutton")
    expect(segments).toHaveLength(2)
  })

  it("always shows hour and minute segments even when step is divisible by 3600", () => {
    const props = getProps({ step: 3600 })
    render(<TimeInput {...props} />)

    const segments = screen.getAllByRole("spinbutton")
    expect(segments).toHaveLength(2)
  })

  it("has 24-hour format", () => {
    const props = getProps()
    render(<TimeInput {...props} />)

    // With format=24 there should be no AM/PM (dayPeriod) segment
    const timeDisplay = screen.getByTestId("stTimeInputTimeDisplay")
    const dayPeriodSegment = timeDisplay.querySelector(
      '[data-type="dayPeriod"]'
    )
    expect(dayPeriodSegment).toBeNull()

    // The hour spinbutton should have a 0–23 range
    const [hourSegment] = screen.getAllByRole("spinbutton")
    expect(hourSegment).toHaveAttribute("aria-valuemin", "0")
    expect(hourSegment).toHaveAttribute("aria-valuemax", "23")
  })

  it("sets the widget value on change", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringValue")

    render(<TimeInput {...props} />)

    // Decrement the hour segment from 12 to 11
    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("{ArrowDown}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "11:45",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("resets its value when form is cleared", async () => {
    const user = userEvent.setup()
    const props = getProps({ formId: "form" })
    props.widgetMgr.setFormSubmitBehaviors("form", true)

    vi.spyOn(props.widgetMgr, "setStringValue")

    render(<TimeInput {...props} />)

    // Change the hour from 12 to 11
    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("{ArrowDown}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "11:45",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )

    // Submit the form
    act(() => {
      props.widgetMgr.submitForm("form", undefined)
    })

    // Widget should reset to the default value
    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      props.element.default,
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )

    // Segments should reflect the reset value
    const [hourAfter, minuteAfter] = screen.getAllByRole("spinbutton")
    expect(hourAfter).toHaveAttribute("aria-valuenow", "12")
    expect(minuteAfter).toHaveAttribute("aria-valuenow", "45")
  })

  it("preserves pending edit when external value changes before blur", async () => {
    const user = userEvent.setup()
    // jsdom has no layout, so mock a width above the instructions breakpoint.
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [250],
    })
    try {
      const props = getProps({ default: "12:45" })
      const { rerender } = render(<TimeInput {...props} />)

      // Type a new hour (not committed — deferred to blur)
      const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
      await user.click(hourSegment)
      await user.keyboard("1")
      await user.keyboard("1")

      expect(screen.getByTestId("InputInstructions")).toHaveTextContent(
        "Press Enter to apply"
      )

      // setValue is what makes useBasicWidgetState replace the committed value.
      rerender(
        <TimeInput
          {...props}
          element={TimeInputProto.create({
            ...props.element,
            setValue: true,
            value: "10:00",
          })}
        />
      )

      expect(hourSegment).toHaveAttribute("aria-valuenow", "11")
      expect(minuteSegment).toHaveAttribute("aria-valuenow", "45")
      expect(screen.getByTestId("InputInstructions")).toHaveTextContent(
        "Press Enter to apply"
      )
    } finally {
      vi.restoreAllMocks()
    }
  })

  it("snaps minute ArrowUp to next step boundary (on-step value)", async () => {
    const user = userEvent.setup()
    // step=900s → stepMins=15. value=12:45 → next boundary up = 13:00
    const props = getProps({ default: "12:45", step: 900 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{ArrowUp}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "13:00",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("snaps minute ArrowDown to previous step boundary (on-step value)", async () => {
    const user = userEvent.setup()
    // step=900s → stepMins=15. value=12:45 → next boundary down = 12:30
    const props = getProps({ default: "12:45", step: 900 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{ArrowDown}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "12:30",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("snaps minute ArrowUp toward nearest boundary above for off-step values", async () => {
    const user = userEvent.setup()
    // step=900s → stepMins=15. value=12:07 (off-step) → boundary above = 12:15
    const props = getProps({ default: "12:07", step: 900 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{ArrowUp}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "12:15",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("snaps minute ArrowDown toward nearest boundary below for off-step values", async () => {
    const user = userEvent.setup()
    // step=900s → stepMins=15. value=12:07 (off-step) → boundary below = 12:00
    const props = getProps({ default: "12:07", step: 900 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{ArrowDown}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "12:00",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("wraps forward past midnight on minute ArrowUp", async () => {
    const user = userEvent.setup()
    // step=900s → stepMins=15. value=23:45 → ArrowUp → 00:00 (wraps)
    const props = getProps({ default: "23:45", step: 900 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{ArrowUp}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "00:00",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("wraps backward past midnight on minute ArrowDown", async () => {
    const user = userEvent.setup()
    // step=900s → stepMins=15. value=00:00 → ArrowDown → 23:45 (wraps)
    const props = getProps({ default: "00:00", step: 900 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{ArrowDown}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "23:45",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("falls through to react-aria ±1 default when step=60 (stepMins=1)", async () => {
    const user = userEvent.setup()
    // step=60s → stepMins=1: our guard returns early; react-aria decrements by 1
    const props = getProps({ default: "12:45", step: 60 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{ArrowDown}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "12:44",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("does not intercept hour segment ArrowDown (react-aria default ±1 hour)", async () => {
    const user = userEvent.setup()
    // step=900s: hour segment is not intercepted; react-aria does ±1 hour
    const props = getProps({ default: "12:45", step: 900 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("{ArrowDown}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "11:45",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("snaps hour ArrowUp to next step boundary when step is multiple of hours (step=7200)", async () => {
    const user = userEvent.setup()
    // step=7200s → stepHours=2. value=12:45 → ArrowUp → 14:00 (minutes zeroed to grid)
    const props = getProps({ default: "12:45", step: 7200 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("{ArrowUp}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "14:00",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("snaps hour ArrowDown to previous step boundary when step is multiple of hours (step=7200)", async () => {
    const user = userEvent.setup()
    // step=7200s → stepHours=2. value=12:45 → ArrowDown → 10:00 (minutes zeroed to grid)
    const props = getProps({ default: "12:45", step: 7200 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("{ArrowDown}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "10:00",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("wraps minute ArrowUp to 00:00 for non-divisor step (step=4200, 70 min)", async () => {
    const user = userEvent.setup()
    // step=4200s → stepMins=70. value=23:20 (last boundary) → ArrowUp wraps to 00:00
    const props = getProps({ default: "23:20", step: 4200 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{ArrowUp}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "00:00",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("wraps minute ArrowDown to last boundary for non-divisor step (step=4200, 70 min)", async () => {
    const user = userEvent.setup()
    // step=4200s → stepMins=70. value=00:00 → ArrowDown wraps to 23:20 (last 70-min boundary)
    const props = getProps({ default: "00:00", step: 4200 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{ArrowDown}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "23:20",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("wraps hour ArrowUp to 00 for non-divisor step (step=18000, 5 hours)", async () => {
    const user = userEvent.setup()
    // step=18000s → stepHours=5. value=20:30 → ArrowUp wraps to 00:00 (minutes zeroed)
    const props = getProps({ default: "20:30", step: 18000 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("{ArrowUp}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "00:00",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("wraps hour ArrowDown to last boundary for non-divisor step (step=18000, 5 hours)", async () => {
    const user = userEvent.setup()
    // step=18000s → stepHours=5. value=00:30 → ArrowDown wraps to 20:00 (minutes zeroed)
    const props = getProps({ default: "00:30", step: 18000 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("{ArrowDown}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "20:00",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("does not commit null for non-clearable widget when a segment is cleared mid-edit", async () => {
    const user = userEvent.setup()
    // Widget with a default is non-clearable
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)

    // Clear the spy's mount call
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    // Backspace clears a segment, which causes React Aria to fire onChange(null)
    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("{Backspace}")

    // The null guard must prevent setStringValue from being called with null
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalledWith(
      props.element,
      null,
      expect.any(Object),
      undefined
    )
  })

  it("commits null for clearable widget when clear button is activated", async () => {
    const user = userEvent.setup()
    // No default + setValue → clearable widget with a current value
    const props = getProps({
      default: undefined,
      value: "12:45",
      setValue: true,
    })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    // The clear button is accessible via aria-label even though tabIndex={-1}
    const clearButton = screen.getByRole("button", { name: "Clear time" })
    await user.click(clearButton)

    expect(props.widgetMgr.setStringValue).toHaveBeenCalledWith(
      props.element.id,
      null,
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )

    // Segments should show placeholders after clearing
    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    expect(hourSegment).toHaveTextContent("HH")
    expect(minuteSegment).toHaveTextContent("mm")
  })

  it("does not commit on blur when value is unchanged", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    // Focus the last segment and tab out of the entire wrapper
    const segments = screen.getAllByRole("spinbutton")
    const lastSegment = lastItem(segments)
    await user.click(lastSegment)
    await user.tab()

    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it("commits value immediately when Enter is pressed on a spinbutton", async () => {
    const user = userEvent.setup()
    // Use step=900 so ArrowDown on the minute segment changes the value;
    // then verify Enter on the minute segment commits the updated display value.
    const props = getProps({ default: "12:45", step: 900 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")

    // Arrow key changes the value immediately (committed via commitImmediatelyRef).
    await user.click(minuteSegment)
    await user.keyboard("{ArrowDown}")
    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "12:30",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    // Typed digits remain local until Enter commits them.
    await user.keyboard("10")
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()

    await user.keyboard("{Enter}")
    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "12:10",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("commits value on blur after a typed edit (deferred commit path)", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    // Focus the last segment (minute) so a single Tab leaves the wrapper entirely
    const segments = screen.getAllByRole("spinbutton")
    const minuteSegment = lastItem(segments)
    await user.click(minuteSegment)

    // Type a new value — displayValue updates but commit is deferred to blur.
    await user.keyboard("30")
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()

    // Tab out from the last segment to blur the entire wrapper — triggers commit.
    await user.tab()
    expect(props.widgetMgr.setStringValue).toHaveBeenCalledWith(
      props.element.id,
      "12:30",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("writes to WidgetStateManager synchronously on blur when inside a form", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45", formId: "form" })
    props.widgetMgr.setFormSubmitBehaviors("form", true)
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const segments = screen.getAllByRole("spinbutton")
    const minuteSegment = lastItem(segments)
    await user.click(minuteSegment)
    await user.keyboard("30")

    // Before blur: no write yet (typing defers to blur)
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()

    // Blur triggers both the deferred path AND the synchronous form write
    await user.tab()
    expect(props.widgetMgr.setStringValue).toHaveBeenCalledWith(
      props.element.id,
      "12:30",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
    // Synchronous write ensures value is available before form submit runs
    expect(props.widgetMgr.setStringValue).toHaveBeenCalledTimes(2)
  })

  it("does not double-write on blur when NOT inside a form", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const segments = screen.getAllByRole("spinbutton")
    const minuteSegment = lastItem(segments)
    await user.click(minuteSegment)
    await user.keyboard("30")
    await user.tab()

    // Only the deferred effect write — no synchronous form write
    expect(props.widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
  })

  it("does not double-commit when arrow key is followed by blur", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45", step: 900 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const segments = screen.getAllByRole("spinbutton")
    const minuteSegment = lastItem(segments)
    await user.click(minuteSegment)

    // Arrow key commits immediately
    await user.keyboard("{ArrowUp}")
    expect(props.widgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    expect(props.widgetMgr.setStringValue).toHaveBeenCalledWith(
      props.element.id,
      "13:00",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    // Blur after arrow commit must NOT trigger a second commit
    await user.tab()
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it("accepts pasted HH:MM values", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("08:30")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "08:30",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("accepts pasted HHMM values without colon", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("0830")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "08:30",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("accepts pasted 3-digit HMM values without colon", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("930")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "09:30",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it.each([
    {
      desc: "bare HHMM (2599)",
      paste: "2599",
      segment: "hour",
      expectedHour: "25",
      expectedMinute: "99",
    },
    {
      desc: "colon HH:MM (25:00)",
      paste: "25:00",
      segment: "hour",
      expectedHour: "25",
      expectedMinute: "00",
    },
    {
      desc: "partial minute (75)",
      paste: "75",
      segment: "minute",
      expectedHour: "12",
      expectedMinute: "75",
    },
  ])(
    "shows error and does not commit for out-of-range paste: $desc",
    async ({ paste, segment, expectedHour, expectedMinute }) => {
      const user = userEvent.setup()
      const props = getProps({ default: "12:45" })
      vi.spyOn(props.widgetMgr, "setStringValue")
      render(<TimeInput {...props} />)
      vi.mocked(props.widgetMgr.setStringValue).mockClear()

      const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
      const target = segment === "hour" ? hourSegment : minuteSegment
      await user.click(target)
      await user.paste(paste)

      expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()
      expect(screen.getByTestId("stTimeInputError")).toBeVisible()
      expect(hourSegment).toHaveTextContent(expectedHour)
      expect(minuteSegment).toHaveTextContent(expectedMinute)
    }
  )

  it("accepts partial paste of digits into the minute segment", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.paste("22")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "12:22",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("accepts partial paste of digits into the hour segment", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("8")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "08:45",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("does not commit and shows error for unrecognized paste formats", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")

    // Non-time text: silently ignored (no error, no commit)
    await user.click(hourSegment)
    await user.paste("not-a-time")
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()
    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()

    // Time-like text with colon but non-numeric: shows error
    await user.paste("ab:cd")
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()
    expect(screen.getByTestId("stTimeInputError")).toBeVisible()
  })

  it("clears paste override and error on next valid change", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:00")

    // Error is active
    expect(screen.getByTestId("stTimeInputError")).toBeVisible()
    expect(hourSegment).toHaveTextContent("25")

    // Now type a valid value — should clear the override and error
    await user.click(hourSegment)
    await user.paste("08:30")

    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
    expect(hourSegment).toHaveTextContent("08")
    expect(minuteSegment).toHaveTextContent("30")
    expect(props.widgetMgr.setStringValue).toHaveBeenCalledWith(
      props.element.id,
      "08:30",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("arrow key reverts to prior valid value when paste override is active", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.paste("08:99")

    // Override is active, showing invalid digits
    expect(hourSegment).toHaveTextContent("08")
    expect(minuteSegment).toHaveTextContent("99")
    expect(screen.getByTestId("stTimeInputError")).toBeVisible()

    // Press ArrowUp — should revert to prior value (12:45), not compute a step
    await user.keyboard("{ArrowUp}")

    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
    expect(hourSegment).toHaveTextContent("12")
    expect(minuteSegment).toHaveTextContent("45")
    // No new commit — just reverted display
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it("shows both error icon and clear button on clearable input with invalid paste", async () => {
    const user = userEvent.setup()
    // No default → clearable
    const props = getProps({ default: undefined, value: "10:00" })
    render(<TimeInput {...props} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("08:99")

    // Both icons should be visible
    expect(screen.getByTestId("stTimeInputError")).toBeVisible()
    expect(screen.getByTestId("stTimeInputClearButton")).toBeVisible()
    // Pasted digits displayed
    expect(hourSegment).toHaveTextContent("08")
    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    expect(minuteSegment).toHaveTextContent("99")
  })

  it("clear button dismisses paste override on clearable input", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: undefined })
    vi.spyOn(props.widgetMgr, "setStringValue")
    vi.spyOn(props.widgetMgr, "getStringValue").mockReturnValue("10:00")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:00")

    expect(screen.getByTestId("stTimeInputError")).toBeVisible()

    // Click clear
    await user.click(screen.getByTestId("stTimeInputClearButton"))

    // Error and override should be gone
    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
    // Value committed as null (cleared)
    expect(props.widgetMgr.setStringValue).toHaveBeenCalledWith(
      props.element.id,
      null,
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("clear button on empty value dismisses paste error without triggering rerun", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: undefined, value: undefined })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:00")

    expect(screen.getByTestId("stTimeInputError")).toBeVisible()

    // Click clear — value is already null so no value write should happen
    await user.click(screen.getByTestId("stTimeInputClearButton"))

    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it("clears paste override and error when backend value changes externally", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    const { rerender } = render(<TimeInput {...props} />)

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("08:99")

    expect(screen.getByTestId("stTimeInputError")).toBeVisible()
    expect(hourSegment).toHaveTextContent("08")
    expect(minuteSegment).toHaveTextContent("99")

    // Simulate external value update (e.g. session_state setValue call).
    // useBasicWidgetState detects this via element.setValue = true.
    const updatedElement = TimeInputProto.create({
      id: "123",
      label: "Label",
      default: "12:45",
      value: "15:30",
      setValue: true,
      step: 900,
    })
    rerender(
      <TimeInput
        element={updatedElement}
        disabled={false}
        widgetMgr={props.widgetMgr}
      />
    )

    // Error and override should be cleared
    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
    expect(hourSegment).toHaveTextContent("15")
    expect(minuteSegment).toHaveTextContent("30")
  })

  it("clears paste error on external update even with uncommitted local edits", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    const { rerender } = render(<TimeInput {...props} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")

    // Type a digit (changes displayValue, creating uncommitted local edit)
    await user.click(hourSegment)
    await user.keyboard("11")

    // Now paste invalid — sets pasteOverride + validationError
    await user.paste("25:00")
    expect(screen.getByTestId("stTimeInputError")).toBeVisible()

    // External value update arrives while local edit + paste error are active
    const updatedElement = TimeInputProto.create({
      id: "123",
      label: "Label",
      default: "12:45",
      value: "15:30",
      setValue: true,
      step: 900,
    })
    rerender(
      <TimeInput
        element={updatedElement}
        disabled={false}
        widgetMgr={props.widgetMgr}
      />
    )

    // Paste error should be cleared even though displayValue !== prevValue
    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
  })

  it("typed input after arrow-key revert still defers commit to blur", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.paste("08:99")

    expect(screen.getByTestId("stTimeInputError")).toBeVisible()

    // Arrow revert
    await user.keyboard("{ArrowUp}")
    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()

    // Now type a digit into the hour segment — should NOT commit immediately
    await user.click(hourSegment)
    await user.keyboard("1")

    // The typed digit should update the display but NOT commit (deferred to blur)
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it("renders visually-hidden alert with error message for screen readers", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    render(<TimeInput {...props} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:00")

    const alert = screen.getByRole("alert")
    expect(alert).toHaveTextContent(
      "Error: time 25:00 is invalid. Time is out of range. Hours must be 0–23, minutes 0–59."
    )
  })

  it("alert includes displayed digits when they differ from accessible value", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    render(<TimeInput {...props} />)

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:99")

    // Accessible values still reflect the last valid time
    expect(hourSegment).toHaveAttribute("aria-valuenow", "12")
    expect(minuteSegment).toHaveAttribute("aria-valuenow", "45")
    // But alert communicates what is visually displayed
    const alert = screen.getByRole("alert")
    expect(alert).toHaveTextContent("time 25:99 is invalid")
  })

  it("alert uses generic message when no paste override is active", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" })
    render(<TimeInput {...props} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("ab:cd")

    // Unrecognized colon format — error without pasteOverride
    const alert = screen.getByRole("alert")
    expect(alert).toHaveTextContent(
      "Error: Invalid time format. Please use HH:MM."
    )
    expect(alert).not.toHaveTextContent("is invalid")
  })

  it("accepts paste into an empty (cleared) field", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: undefined, value: undefined })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("16:45")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "16:45",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
    expect(hourSegment).toHaveTextContent("16")
    expect(minuteSegment).toHaveTextContent("45")
  })

  it("does not write null again when an optional empty field is cleared and blurred", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: undefined, required: false })
    const setStringValueSpy = vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("09")
    await user.click(minuteSegment)
    await user.keyboard("30")
    await user.click(hourSegment)
    await user.keyboard("{Backspace}{Backspace}")
    await user.click(minuteSegment)
    await user.keyboard("{Backspace}{Backspace}")
    await user.click(document.body)

    expect(setStringValueSpy).not.toHaveBeenCalled()
    expect(hourSegment).toHaveTextContent("HH")
    expect(minuteSegment).toHaveTextContent("mm")
  })

  it("does not commit a partial time when an arrow key starts an empty field", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: undefined })
    const setStringValueSpy = vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("{ArrowUp}")

    expect(hourSegment).not.toHaveTextContent("HH")
    expect(minuteSegment).toHaveTextContent("mm")
    expect(setStringValueSpy).not.toHaveBeenCalled()
  })

  it("clears paste error state when form is cleared", async () => {
    const user = userEvent.setup()
    const props = getProps({ formId: "form", default: "12:45" })
    props.widgetMgr.setFormSubmitBehaviors("form", true)
    render(<TimeInput {...props} />)

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:00")

    expect(screen.getByTestId("stTimeInputError")).toBeVisible()
    expect(hourSegment).toHaveTextContent("25")

    // A visible paste error blocks submit, so the form is not cleared yet.
    act(() => {
      props.widgetMgr.submitForm("form", undefined)
    })
    expect(screen.getByTestId("stTimeInputError")).toBeVisible()

    // Revert the invalid paste, edit, and submit a valid value so
    // clear_on_submit resets the field and clears the error.
    await user.keyboard("{ArrowUp}")
    await user.keyboard("11")
    act(() => {
      props.widgetMgr.submitForm("form", undefined)
    })

    // Paste error and override should be cleared
    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
    expect(hourSegment).toHaveTextContent("12")
    expect(minuteSegment).toHaveTextContent("45")
  })

  it("ignores paste when widget is disabled", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:45" }, { disabled: true })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("08:30")

    // Should not commit and not show error — paste is silently ignored
    expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()
    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
    expect(hourSegment).toHaveAttribute("aria-valuenow", "12")
  })

  it("arrow key dismisses paste error on empty (cleared) field", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: undefined, value: undefined })
    render(<TimeInput {...props} />)

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:99")

    // Error is active on an empty field
    expect(screen.getByTestId("stTimeInputError")).toBeVisible()
    expect(hourSegment).toHaveTextContent("25")
    expect(minuteSegment).toHaveTextContent("99")

    // Arrow key should dismiss the error even though displayValue is null
    await user.keyboard("{ArrowUp}")
    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
  })

  it("blur clears paste error state", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<TimeInput {...props} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:00")

    // Error is active
    expect(screen.getByTestId("stTimeInputError")).toBeVisible()

    // Blur the widget by tabbing out
    await user.tab()
    await user.tab()

    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
  })

  it("blur clears paste error and commits typed value when both are pending", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)

    // Type a digit (changes displayValue but doesn't commit yet)
    await user.keyboard("11")

    // Now paste an invalid value — sets pasteOverride + validationError
    await user.paste("25:00")
    expect(screen.getByTestId("stTimeInputError")).toBeVisible()

    // Blur commits the typed value AND clears paste error
    await user.tab()
    await user.tab()

    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
    // The typed value (11:45) was committed
    expect(props.widgetMgr.setStringValue).toHaveBeenCalledWith(
      props.element.id,
      "11:45",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("Enter clears paste error state", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<TimeInput {...props} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:00")

    // Error is active
    expect(screen.getByTestId("stTimeInputError")).toBeVisible()

    // Enter should dismiss the paste error
    await user.keyboard("{Enter}")
    expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
  })

  describe("form support (InputInstructions + submitForm)", () => {
    // useCalculatedDimensions reads element width via useResizeObserver.
    // jsdom doesn't compute layout, so mock it to return 250px (> 180px
    // hideWidgetDetails breakpoint) so shouldShowInstructions can become true.
    beforeEach(() => {
      vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
        elementRef: { current: null },
        values: [250],
      })
    })

    afterEach(() => {
      vi.restoreAllMocks()
    })

    it("InputInstructions is not visible when not focused", () => {
      const props = getProps()
      render(<TimeInput {...props} />)
      expect(screen.queryByTestId("InputInstructions")).not.toBeInTheDocument()
    })

    it("InputInstructions renders no message when focused but not dirty outside a form", async () => {
      const user = userEvent.setup()
      const props = getProps()
      render(<TimeInput {...props} />)

      const [hourSegment] = screen.getAllByRole("spinbutton")
      await user.click(hourSegment)

      // Focused but value unchanged — dirty is false, so allowEnterToSubmit is
      // false and the instructions render with no content.
      expect(screen.getByTestId("InputInstructions")).toHaveTextContent("")
    })

    it("shows 'Press Enter to apply' hint when focused and dirty outside a form", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: "12:45" })
      render(<TimeInput {...props} />)

      const [, minuteSegment] = screen.getAllByRole("spinbutton")
      await user.click(minuteSegment)

      // Type a digit to make the widget dirty.
      await user.keyboard("3")

      expect(screen.getByTestId("InputInstructions")).toHaveTextContent(
        "Press Enter to apply"
      )
    })

    it("hides instructions after blur (commit clears dirty)", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: "12:45" })
      render(<TimeInput {...props} />)

      const segments = screen.getAllByRole("spinbutton")
      const minuteSegment = lastItem(segments)
      await user.click(minuteSegment)
      await user.keyboard("3")
      expect(screen.getByTestId("InputInstructions")).toBeInTheDocument()

      // Tab out — commits, clears dirty, and loses focus.
      await user.tab()
      expect(screen.queryByTestId("InputInstructions")).not.toBeInTheDocument()
    })

    it.each([
      { allowEnter: true, expected: "Press Enter to submit form" },
      { allowEnter: false, expected: "" },
    ])(
      "in-form hint text when allowFormEnterToSubmit=$allowEnter",
      async ({ allowEnter, expected }) => {
        const user = userEvent.setup()
        const props = getProps({ formId: "form" })
        vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(
          allowEnter
        )
        render(<TimeInput {...props} />)

        const [hourSegment] = screen.getAllByRole("spinbutton")
        await user.click(hourSegment)

        expect(screen.getByTestId("InputInstructions")).toHaveTextContent(
          expected
        )
      }
    )

    it("calls submitForm on Enter when inside a form with allowFormEnterToSubmit=true", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: "12:45", formId: "form" })
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
      vi.spyOn(props.widgetMgr, "submitForm").mockImplementation(() => true)
      render(<TimeInput {...props} />)

      const [hourSegment] = screen.getAllByRole("spinbutton")
      await user.click(hourSegment)
      await user.keyboard("{Enter}")

      expect(props.widgetMgr.submitForm).toHaveBeenCalledTimes(1)
      expect(props.widgetMgr.submitForm).toHaveBeenCalledWith(
        "form",
        undefined
      )
    })

    it.each([
      {
        scenario: "allowFormEnterToSubmit=false",
        formId: "form",
        allowEnter: false,
      },
      { scenario: "not in a form (no formId)", formId: "", allowEnter: false },
    ])(
      "does NOT call submitForm on Enter when $scenario",
      async ({ formId, allowEnter }) => {
        const user = userEvent.setup()
        const props = getProps({
          default: "12:45",
          ...(formId ? { formId } : {}),
        })
        vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(
          allowEnter
        )
        vi.spyOn(props.widgetMgr, "submitForm")
        render(<TimeInput {...props} />)

        const [hourSegment] = screen.getAllByRole("spinbutton")
        await user.click(hourSegment)
        await user.keyboard("{Enter}")

        expect(props.widgetMgr.submitForm).not.toHaveBeenCalled()
      }
    )

    it("does NOT call submitForm on Enter when a validation error is showing", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: "12:45", formId: "form" })
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
      vi.spyOn(props.widgetMgr, "submitForm")
      render(<TimeInput {...props} />)

      const [hourSegment] = screen.getAllByRole("spinbutton")
      await user.click(hourSegment)
      await user.paste("25:00")
      expect(screen.getByTestId("stTimeInputError")).toBeVisible()

      await user.keyboard("{Enter}")

      expect(props.widgetMgr.submitForm).not.toHaveBeenCalled()
    })

    it("arrow-key immediate commit does not leave dirty=true (no transient hint flash)", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: "12:45" })
      render(<TimeInput {...props} />)

      const [, minuteSegment] = screen.getAllByRole("spinbutton")
      await user.click(minuteSegment)

      // Arrow key triggers an immediate commit — dirty must stay false.
      await user.keyboard("{ArrowDown}")

      // Instructions should NOT show a "Press Enter to apply" message since
      // the value was already committed (dirty=false).
      expect(screen.getByTestId("InputInstructions")).toHaveTextContent("")
    })

    it("dirty is reset to false on form clear", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: "12:45", formId: "form" })
      // clearOnSubmit=true means submitting the form also fires formCleared.
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(
        false
      )
      render(<TimeInput {...props} />)

      const [, minuteSegment] = screen.getAllByRole("spinbutton")
      await user.click(minuteSegment)
      // Type a digit to make the widget dirty.
      await user.keyboard("3")

      // Confirm dirty hint is visible.
      expect(screen.queryByTestId("InputInstructions")).toBeInTheDocument()

      // Submit the form, which triggers formCleared signal (clearOnSubmit=true).
      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })

      // After form clear: dirty=false, isFocused still true but allowEnterToSubmit
      // is false (mocked) so instructions renders with no content.
      expect(screen.getByTestId("InputInstructions")).toHaveTextContent("")
    })
  })
})

describe("TimeInput query param binding", () => {
  it("registers query param binding on mount when queryParamKey is set", () => {
    const props = getProps({ queryParamKey: "my_time" })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<TimeInput {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_time",
      "string_value",
      "12:45",
      false,
      undefined
    )
  })

  it("unregisters query param binding on unmount", () => {
    const props = getProps({ queryParamKey: "my_time" })
    const unregisterSpy = vi.spyOn(
      props.widgetMgr,
      "unregisterQueryParamBinding"
    )

    const { unmount } = render(<TimeInput {...props} />)

    unregisterSpy.mockClear()
    unmount()

    expect(props.widgetMgr.unregisterQueryParamBinding).toHaveBeenCalledWith(
      props.element.id
    )
  })

  it("does not register query param binding when queryParamKey is not set", () => {
    const props = getProps()
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<TimeInput {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).not.toHaveBeenCalled()
  })

  it("registers with clearable=true when default is empty", () => {
    const props = getProps({ queryParamKey: "my_time", default: undefined })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<TimeInput {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_time",
      "string_value",
      null,
      true,
      undefined
    )
  })
})

describe("TimeInput clearable behavior", () => {
  it("shows clear button and clears the value when clicked", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: undefined })
    vi.spyOn(props.widgetMgr, "setStringValue")
    // Simulate a pre-existing value (e.g., set via query param or previous interaction)
    vi.spyOn(props.widgetMgr, "getStringValue").mockReturnValue("12:00")
    render(<TimeInput {...props} />)

    // Clear button should be visible because the widget has a value but no default
    const clearButton = screen.getByTestId("stTimeInputClearButton")
    expect(clearButton).toBeVisible()

    await user.click(clearButton)

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      null,
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("does not render clear button when widget has a default", () => {
    const props = getProps({ default: "10:30" })
    render(<TimeInput {...props} />)

    // Clear button must not be present when clearable is false
    expect(screen.queryByTestId("stTimeInputClearButton")).toBeNull()
  })

  it("shows HH:mm placeholder text when value is null", () => {
    const props = getProps({ default: undefined })
    render(<TimeInput {...props} />)

    const segments = screen.getAllByRole("spinbutton")
    expect(segments[0]).toHaveTextContent("HH")
    expect(segments[1]).toHaveTextContent("mm")
  })

  it("reads value from element when set_value flag is true", () => {
    const props = getProps({
      default: "10:30",
      value: "16:00",
      setValue: true,
    })
    render(<TimeInput {...props} />)

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    expect(hourSegment).toHaveAttribute("aria-valuenow", "16")
    expect(minuteSegment).toHaveAttribute("aria-valuenow", "0")
  })
})

describe("TimeInput seconds granularity", () => {
  it("shows three segments (H:M:S) when step is not divisible by 60", () => {
    const props = getProps({ default: "12:45:30", step: 30 })
    render(<TimeInput {...props} />)

    const segments = screen.getAllByRole("spinbutton")
    expect(segments).toHaveLength(3)
    expect(segments[0]).toHaveAttribute("aria-valuenow", "12")
    expect(segments[1]).toHaveAttribute("aria-valuenow", "45")
    expect(segments[2]).toHaveAttribute("aria-valuenow", "30")
  })

  it("shows seconds segment for step=90 (not divisible by 60)", () => {
    const props = getProps({ default: "12:45:00", step: 90 })
    render(<TimeInput {...props} />)

    const segments = screen.getAllByRole("spinbutton")
    expect(segments).toHaveLength(3)
  })

  it("shows ss placeholder when seconds granularity and value is null", () => {
    const props = getProps({ default: undefined, step: 30 })
    render(<TimeInput {...props} />)

    const segments = screen.getAllByRole("spinbutton")
    expect(segments).toHaveLength(3)
    expect(segments[2]).toHaveTextContent("ss")
  })

  it("shows HH:MM:SS format in setStringValue when step < 60", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:44:15", step: 30 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    // ArrowDown on minute segment: snaps to boundary, value includes seconds
    const segments = screen.getAllByRole("spinbutton")
    const minuteSegment = segments[1]
    await user.click(minuteSegment)
    await user.keyboard("{ArrowDown}")

    // Expect the called value to include a seconds component
    const lastCall = vi.mocked(props.widgetMgr.setStringValue).mock.lastCall
    expect(lastCall?.[1]).toMatch(/^\d{2}:\d{2}:\d{2}$/)
  })

  it("snaps second ArrowUp to next step boundary", async () => {
    const user = userEvent.setup()
    // step=30. value=12:44:15 (off-step) → ArrowUp on seconds → next boundary = 12:44:30
    const props = getProps({ default: "12:44:15", step: 30 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const segments = screen.getAllByRole("spinbutton")
    const secondSegment = segments[2]
    await user.click(secondSegment)
    await user.keyboard("{ArrowUp}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "12:44:30",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("wraps seconds forward past midnight", async () => {
    const user = userEvent.setup()
    // step=30. value=23:59:30 → ArrowUp on seconds → 00:00:00 (wraps)
    const props = getProps({ default: "23:59:30", step: 30 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const segments = screen.getAllByRole("spinbutton")
    const secondSegment = segments[2]
    await user.click(secondSegment)
    await user.keyboard("{ArrowUp}")

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      "00:00:00",
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it.each([
    {
      step: 30,
      value: "08:45:30",
      seg: 1,
      key: "ArrowUp",
      expected: "08:46:30",
      desc: "minute up, step=30",
    },
    {
      step: 30,
      value: "08:45:00",
      seg: 1,
      key: "ArrowDown",
      expected: "08:44:00",
      desc: "minute down, step=30",
    },
    {
      step: 30,
      value: "08:45:30",
      seg: 0,
      key: "ArrowUp",
      expected: "09:45:30",
      desc: "hour up, step=30",
    },
    {
      step: 90,
      value: "00:01:30",
      seg: 1,
      key: "ArrowUp",
      expected: "00:03:00",
      desc: "minute up, step=90",
    },
  ])(
    "snaps to step boundary on non-second segment arrow: $desc",
    async ({ step, value, seg, key, expected }) => {
      const user = userEvent.setup()
      const props = getProps({ default: value, step })
      vi.spyOn(props.widgetMgr, "setStringValue")
      render(<TimeInput {...props} />)
      vi.mocked(props.widgetMgr.setStringValue).mockClear()

      const segments = screen.getAllByRole("spinbutton")
      await user.click(segments[seg])
      await user.keyboard(`{${key}}`)

      expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
        props.element.id,
        expected,
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    }
  )
})

describe("TimeInput hour cycle", () => {
  it("shows AM/PM segment when format=12", () => {
    const props = getProps({ format: "12h", default: "08:45" })
    render(<TimeInput {...props} />)

    const timeDisplay = screen.getByTestId("stTimeInputTimeDisplay")
    const dayPeriodSegment = timeDisplay.querySelector(
      '[data-type="dayPeriod"]'
    )
    expect(dayPeriodSegment).toBeInTheDocument()
  })

  it("shows hh placeholder when format=12 and value is null", () => {
    const props = getProps({ format: "12h", default: undefined })
    render(<TimeInput {...props} />)

    const segments = screen.getAllByRole("spinbutton")
    // Hour placeholder should show "hh" for 12-hour mode
    expect(segments[0]).toHaveTextContent("hh")
  })

  it("does not show AM/PM segment when format=24", () => {
    const props = getProps({ format: "24h", default: "08:45" })
    render(<TimeInput {...props} />)

    const timeDisplay = screen.getByTestId("stTimeInputTimeDisplay")
    const dayPeriodSegment = timeDisplay.querySelector(
      '[data-type="dayPeriod"]'
    )
    expect(dayPeriodSegment).toBeNull()
  })

  it.each([
    {
      locale: "en-US",
      expectedPlaceholder: "hh",
      desc: "12-hour locale (en-US)",
    },
    {
      locale: "de-DE",
      expectedPlaceholder: "HH",
      desc: "24-hour locale (de-DE)",
    },
  ])(
    "shows $expectedPlaceholder placeholder for $desc when format is localized",
    ({ locale, expectedPlaceholder }) => {
      const props = getProps({ format: "localized", default: undefined })
      renderWithContexts(<TimeInput {...props} />, {
        libConfigContext: { locale },
      })

      const segments = screen.getAllByRole("spinbutton")
      expect(segments[0]).toHaveTextContent(expectedPlaceholder)
    }
  )

  it("shows four segments (H:M:S + dayPeriod) when format=12 and step<60", () => {
    const props = getProps({ format: "12h", default: "14:30:15", step: 30 })
    render(<TimeInput {...props} />)

    const segments = screen.getAllByRole("spinbutton")
    // hour, minute, second, dayPeriod
    expect(segments).toHaveLength(4)
    // 14:30 in 12h = 2:30 PM
    expect(segments[0]).toHaveAttribute("aria-valuenow", "2")
    expect(segments[1]).toHaveAttribute("aria-valuenow", "30")
    expect(segments[2]).toHaveAttribute("aria-valuenow", "15")
  })
})

describe("TimeInput paste with seconds granularity", () => {
  it.each([
    { desc: "HH:MM:SS", paste: "14:30:45", expected: "14:30:45" },
    {
      desc: "HH:MM (seconds default to 0)",
      paste: "08:30",
      expected: "08:30:00",
    },
  ])("accepts valid full paste: $desc", async ({ paste, expected }) => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:44:15", step: 30 })
    vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    vi.mocked(props.widgetMgr.setStringValue).mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste(paste)

    expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
      props.element.id,
      expected,
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it.each([
    {
      desc: "out-of-range seconds (08:30:99)",
      paste: "08:30:99",
      expectedDigits: ["08", "30", "99"],
    },
    {
      desc: "out-of-range hours (25:30:00)",
      paste: "25:30:00",
      expectedDigits: ["25", "30", "00"],
    },
  ])(
    "shows error and does not commit for invalid paste: $desc",
    async ({ paste, expectedDigits }) => {
      const user = userEvent.setup()
      const props = getProps({ default: "12:44:15", step: 30 })
      vi.spyOn(props.widgetMgr, "setStringValue")
      render(<TimeInput {...props} />)
      vi.mocked(props.widgetMgr.setStringValue).mockClear()

      const [hourSegment] = screen.getAllByRole("spinbutton")
      await user.click(hourSegment)
      await user.paste(paste)

      expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()
      expect(screen.getByTestId("stTimeInputError")).toBeVisible()
      const segments = screen.getAllByRole("spinbutton")
      expect(segments[0]).toHaveTextContent(expectedDigits[0])
      expect(segments[1]).toHaveTextContent(expectedDigits[1])
      expect(segments[2]).toHaveTextContent(expectedDigits[2])
    }
  )

  it.each([{ desc: "valid (45)", paste: "45", expected: "12:44:45" }])(
    "partial digit paste into seconds segment commits: $desc",
    async ({ paste, expected }) => {
      const user = userEvent.setup()
      const props = getProps({ default: "12:44:15", step: 30 })
      vi.spyOn(props.widgetMgr, "setStringValue")
      render(<TimeInput {...props} />)
      vi.mocked(props.widgetMgr.setStringValue).mockClear()

      const segments = screen.getAllByRole("spinbutton")
      const secondSegment = segments[2]
      await user.click(secondSegment)
      await user.paste(paste)

      expect(props.widgetMgr.setStringValue).toHaveBeenLastCalledWith(
        props.element.id,
        expected,
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
      expect(screen.queryByTestId("stTimeInputError")).not.toBeInTheDocument()
    }
  )

  it.each([{ desc: "out-of-range (75)", paste: "75" }])(
    "partial digit paste into seconds segment shows error: $desc",
    async ({ paste }) => {
      const user = userEvent.setup()
      const props = getProps({ default: "12:44:15", step: 30 })
      vi.spyOn(props.widgetMgr, "setStringValue")
      render(<TimeInput {...props} />)
      vi.mocked(props.widgetMgr.setStringValue).mockClear()

      const segments = screen.getAllByRole("spinbutton")
      const secondSegment = segments[2]
      await user.click(secondSegment)
      await user.paste(paste)

      expect(props.widgetMgr.setStringValue).not.toHaveBeenCalled()
      expect(screen.getByTestId("stTimeInputError")).toBeVisible()
      expect(secondSegment).toHaveTextContent(paste)
    }
  )

  it("alert includes seconds when paste override has second field", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: "12:44:15", step: 30 })
    render(<TimeInput {...props} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("08:30:99")

    const alert = screen.getByRole("alert")
    expect(alert).toHaveTextContent("time 08:30:99 is invalid")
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

  /** Render TimeInput with spies so tests can assert whether a commit schedules a rerun. */
  function renderWithRerunSpy(elementProps: Partial<TimeInputProto> = {}): {
    user: ReturnType<typeof userEvent.setup>
    props: Props
    setStringValueSpy: ReturnType<typeof vi.spyOn>
    sendRerunBackMsg: ReturnType<typeof vi.fn>
  } {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps(elementProps, { widgetMgr })
    const setStringValueSpy = vi.spyOn(props.widgetMgr, "setStringValue")

    render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    return { user, props, setStringValueSpy, sendRerunBackMsg }
  }

  it("passes triggerRerun: false when ignoreRerun is true", async () => {
    const { user, props, setStringValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({ ignoreRerun: true })

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("10")
    expect(setStringValueSpy).not.toHaveBeenCalled()

    await user.keyboard("{Enter}")

    expect(setStringValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      "12:10",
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

  it("does not pass triggerRerun when ignoreRerun is false", async () => {
    const { user, props, setStringValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({ ignoreRerun: false })

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("10")
    await user.keyboard("{Enter}")

    expect(setStringValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      "12:10",
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
      }
    )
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
    const setStringValueSpy = vi.spyOn(props.widgetMgr, "setStringValue")

    render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{ArrowUp}")

    expect(setStringValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      "13:00",
      {
        formId: "testForm",
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(widgetMgr.getStringValue(props.element)).toBe("13:00")
  })

  it("does not commit on keystroke outside a form when ignoreRerun is true", async () => {
    const { user, setStringValueSpy } = renderWithRerunSpy({
      ignoreRerun: true,
    })

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("10")

    expect(setStringValueSpy).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false when ArrowUp steps the minute", async () => {
    const { user, props, setStringValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({ ignoreRerun: true })

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{ArrowUp}")

    expect(setStringValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      "13:00",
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
    const { user, props, setStringValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({
        ignoreRerun: true,
        default: undefined,
        value: "12:45",
        setValue: true,
      })

    const clearButton = screen.getByRole("button", { name: "Clear time" })
    await user.click(clearButton)

    expect(setStringValueSpy).toHaveBeenCalledWith(props.element.id, null, {
      formId: props.element.formId,
      fragmentId: undefined,
      fromUser: true,
      triggerRerun: false,
    })
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false for a valid paste", async () => {
    const { user, props, setStringValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({ ignoreRerun: true })

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("14:30")

    expect(setStringValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      "14:30",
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

  it("passes triggerRerun: false on blur after a typed edit", async () => {
    const { user, props, setStringValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({ ignoreRerun: true })

    const [, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("30")
    expect(setStringValueSpy).not.toHaveBeenCalled()

    await user.tab()

    expect(setStringValueSpy).toHaveBeenCalledWith(props.element.id, "12:30", {
      formId: props.element.formId,
      fragmentId: undefined,
      fromUser: true,
      triggerRerun: false,
    })
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false when AM/PM is toggled with ArrowUp", async () => {
    const { user, props, setStringValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy({
        ignoreRerun: true,
        format: "12h",
        default: "08:45",
      })

    const timeDisplay = screen.getByTestId("stTimeInputTimeDisplay")
    const dayPeriodSegment = timeDisplay.querySelector(
      '[data-type="dayPeriod"]'
    )
    if (dayPeriodSegment === null) {
      throw new Error("Expected a dayPeriod segment")
    }
    await user.click(dayPeriodSegment)
    await user.keyboard("{ArrowUp}")

    expect(setStringValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      "20:45",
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

it("does not submit a dirty field while a paste error is visible", async () => {
  const user = userEvent.setup()
  const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
  const props = getProps({ formId: "form", default: "12:45" }, { widgetMgr })
  render(<TimeInput {...props} />)

  const [hourSegment] = screen.getAllByRole("spinbutton")
  await user.click(hourSegment)
  await user.keyboard("11")
  await user.paste("99:99")

  expect(screen.getByTestId("stTimeInputError")).toBeVisible()

  act(() => {
    widgetMgr.submitForm("form", undefined)
  })

  expect(sendRerunBackMsg).not.toHaveBeenCalled()
  expect(screen.getByTestId("stTimeInputError")).toBeVisible()
})

describe("required", () => {
  const getRequiredEmptyProps = (
    elementProps: Partial<TimeInputProto> = {},
    widgetProps: Partial<Props> = {}
  ): Props =>
    getProps(
      {
        default: undefined,
        required: true,
        ...elementProps,
      },
      widgetProps
    )

  /** Type 09:30, then clear every segment. */
  async function fillThenClear(
    user: ReturnType<typeof userEvent.setup>
  ): Promise<void> {
    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("09")
    await user.click(minuteSegment)
    await user.keyboard("30")
    await clearAllSegments(user)
  }

  /**
   * Clear hour and minute. React Aria emits null only once every segment is
   * cleared: one Backspace deletes a digit, and a second clears the segment.
   */
  async function clearAllSegments(
    user: ReturnType<typeof userEvent.setup>
  ): Promise<void> {
    const segments = screen.getAllByRole("spinbutton")
    for (const segment of segments) {
      await user.click(segment)
      await user.keyboard("{Backspace}{Backspace}")
    }
  }

  it("does not show a required error on initial render", () => {
    render(<TimeInput {...getRequiredEmptyProps()} />)

    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(
      screen.queryByTestId("stTooltipErrorHoverTarget")
    ).not.toBeInTheDocument()
  })

  /** Required and invalid state live on the spinbuttons, not the group. */
  function expectSegmentAttribute(name: string, value: string | null): void {
    const segments = screen.getAllByRole("spinbutton")
    expect(segments.length).toBeGreaterThan(0)
    for (const segment of segments) {
      expect(segment.getAttribute(name)).toBe(value)
    }
    expect(screen.getByRole("group")).not.toHaveAttribute(name)
  }

  it("sets aria-required only when required is true", () => {
    const { unmount } = render(<TimeInput {...getRequiredEmptyProps()} />)
    expectSegmentAttribute("aria-required", "true")
    expectSegmentAttribute("aria-invalid", null)
    expect(screen.getByRole("group")).not.toHaveAttribute("aria-required")
    unmount()

    render(<TimeInput {...getProps({ required: false })} />)
    expectSegmentAttribute("aria-required", null)
  })

  it("shows the required marker when the label is visible", () => {
    render(<TimeInput {...getRequiredEmptyProps()} />)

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
        <TimeInput
          {...getRequiredEmptyProps({
            labelVisibility: { value },
          })}
        />
      )

      expect(
        screen.queryByTestId("stWidgetLabelRequired")
      ).not.toBeInTheDocument()
      expectSegmentAttribute("aria-required", "true")
    }
  )

  it("shows the required marker when the label is an empty string", () => {
    render(<TimeInput {...getRequiredEmptyProps({ label: "" })} />)

    expect(screen.getByTestId("stWidgetLabelRequired")).toHaveTextContent(
      "(required)"
    )
  })

  it.each(["blur", "Enter"] as const)(
    "blocks empty %s commits outside a form",
    async commitVia => {
      const user = userEvent.setup()
      const props = getRequiredEmptyProps()
      const setStringValueSpy = vi.spyOn(props.widgetMgr, "setStringValue")
      render(<TimeInput {...props} />)
      setStringValueSpy.mockClear()

      await fillThenClear(user)
      if (commitVia === "blur") {
        await user.click(document.body)
      } else {
        await user.keyboard("{Enter}")
      }

      expect(setStringValueSpy).not.toHaveBeenCalledWith(
        props.element.id,
        null,
        expect.anything()
      )
      expect(screen.getByTestId("stTooltipErrorHoverTarget")).toBeVisible()
      expectSegmentAttribute("aria-invalid", "true")
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This field is required."
      )
      expect(screen.getByRole("alert")).not.toHaveTextContent("Error:")
      expectSegmentAttribute("aria-required", "true")
      const alertId = screen.getByRole("alert").id
      for (const segment of screen.getAllByRole("spinbutton")) {
        expect(segment.getAttribute("aria-describedby")).toContain(alertId)
      }
      const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
      expect(hourSegment).toHaveTextContent("HH")
      expect(minuteSegment).toHaveTextContent("mm")
    }
  )

  it("does not show a required error on unedited empty blur", async () => {
    const user = userEvent.setup()
    render(<TimeInput {...getRequiredEmptyProps()} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.click(document.body)

    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(
      screen.queryByTestId("stTooltipErrorHoverTarget")
    ).not.toBeInTheDocument()
  })

  it("treats 00:00 as a non-empty value", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps()
    const setStringValueSpy = vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("00")
    await user.click(minuteSegment)
    await user.keyboard("00")
    await user.click(document.body)

    expect(setStringValueSpy).toHaveBeenCalledWith(
      props.element.id,
      "00:00",
      expect.anything()
    )
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(hourSegment).toHaveTextContent("00")
    expect(minuteSegment).toHaveTextContent("00")
  })

  it("does not empty a field that has a default, even when required", async () => {
    const user = userEvent.setup()
    const props = getProps({ required: true, default: "12:45" })
    const setStringValueSpy = vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await clearAllSegments(user)

    expect(setStringValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      null,
      expect.anything()
    )
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    // The first Backspace edits 12 to 1. Clearing the remaining segments is
    // rejected, so the field snaps back to that time instead of going empty.
    expect(hourSegment).toHaveAttribute("aria-valuenow", "1")
    expect(minuteSegment).toHaveAttribute("aria-valuenow", "45")
  })

  it.each([
    ["outside a form", {}],
    ["inside a form", { formId: "form" }],
  ])("does not render clear button when required %s", (_where, formProps) => {
    const props = getRequiredEmptyProps({
      ...formProps,
      value: "12:45",
      setValue: true,
    })
    render(<TimeInput {...props} />)

    expect(
      screen.queryByTestId("stTimeInputClearButton")
    ).not.toBeInTheDocument()
  })

  it("still shows the clear button when required is false and default is null", () => {
    const props = getProps({
      default: undefined,
      required: false,
      value: "12:45",
      setValue: true,
    })
    render(<TimeInput {...props} />)

    expect(screen.getByTestId("stTimeInputClearButton")).toBeInTheDocument()
  })

  it("allows Backspace emptying and blocks it on blur", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({
      value: "12:45",
      setValue: true,
    })
    const setStringValueSpy = vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await clearAllSegments(user)

    expect(hourSegment).toHaveTextContent("HH")
    expect(minuteSegment).toHaveTextContent("mm")
    expect(setStringValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      null,
      expect.anything()
    )

    await user.click(document.body)

    expect(setStringValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      null,
      expect.anything()
    )
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
  })

  it("does not show a required error on empty blur inside a form", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({
      formId: "form",
      value: "12:45",
      setValue: true,
    })
    const setStringValueSpy = vi.spyOn(props.widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await clearAllSegments(user)
    await user.click(document.body)

    expect(setStringValueSpy).toHaveBeenCalledWith(
      props.element.id,
      null,
      expect.anything()
    )
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  })

  it("registers a form validator for required", () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getRequiredEmptyProps({ formId: "form" }, { widgetMgr })
    render(<TimeInput {...props} />)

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
    const startProps = getRequiredEmptyProps(
      { id: "required-start", formId: "form", label: "Start" },
      { widgetMgr }
    )
    const endProps = getRequiredEmptyProps(
      { id: "required-end", formId: "form", label: "End" },
      { widgetMgr }
    )
    render(
      <>
        <TimeInput {...startProps} />
        <TimeInput {...endProps} />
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
    expect(screen.getAllByTestId("stTooltipErrorHoverTarget")).toHaveLength(2)
  })

  it("does not clear widget values when a required form submit fails", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    widgetMgr.setFormSubmitBehaviors("form", true)
    const props = getRequiredEmptyProps({ formId: "form" }, { widgetMgr })
    render(<TimeInput {...props} />)

    await fillThenClear(user)
    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    expect(hourSegment).toHaveTextContent("HH")
    expect(minuteSegment).toHaveTextContent("mm")
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
  })

  it("deregisters the form submit validator on unmount", () => {
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getRequiredEmptyProps({ formId: "form" }, { widgetMgr })
    const { unmount } = render(<TimeInput {...props} />)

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

  it("clears a leftover required error when required is turned off", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({
      value: "12:45",
      setValue: true,
    })
    const setStringValueSpy = vi.spyOn(props.widgetMgr, "setStringValue")
    const { rerender } = render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await clearAllSegments(user)
    await user.click(document.body)
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    const updatedElement = TimeInputProto.create({
      ...props.element,
      required: false,
    })
    rerender(<TimeInput {...props} element={updatedElement} />)

    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(
      screen.queryByTestId("stTooltipErrorHoverTarget")
    ).not.toBeInTheDocument()
    expectSegmentAttribute("aria-invalid", null)
    expectSegmentAttribute("aria-required", null)

    await user.click(hourSegment)
    await user.keyboard("{Backspace}")
    await user.click(document.body)
    expect(setStringValueSpy).toHaveBeenCalledWith(
      props.element.id,
      null,
      expect.anything()
    )
  })

  it("does not resurrect a leftover required error when required is turned back on", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({
      value: "12:45",
      setValue: true,
    })
    const { rerender } = render(<TimeInput {...props} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await clearAllSegments(user)
    await user.click(document.body)
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    rerender(
      <TimeInput
        {...props}
        element={TimeInputProto.create({
          ...props.element,
          required: false,
        })}
      />
    )
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()

    rerender(<TimeInput {...props} />)

    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(
      screen.queryByTestId("stTooltipErrorHoverTarget")
    ).not.toBeInTheDocument()
    expectSegmentAttribute("aria-invalid", null)
  })

  it("clears a leftover required error after a programmatic refill and clear", () => {
    const props = getRequiredEmptyProps({
      formId: "form",
      id: "required-refill",
    })
    const { rerender } = render(<TimeInput {...props} />)

    act(() => {
      props.widgetMgr.submitForm("form", undefined)
    })
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    rerender(
      <TimeInput
        {...props}
        element={TimeInputProto.create({
          ...props.element,
          setValue: true,
          value: "09:30",
        })}
      />
    )

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    expect(hourSegment).toHaveTextContent("09")
    expect(minuteSegment).toHaveTextContent("30")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(
      screen.queryByTestId("stTooltipErrorHoverTarget")
    ).not.toBeInTheDocument()
    expectSegmentAttribute("aria-invalid", null)

    rerender(
      <TimeInput
        {...props}
        element={TimeInputProto.create({
          ...props.element,
          setValue: true,
          value: null,
        })}
      />
    )

    expect(hourSegment).toHaveTextContent("HH")
    expect(minuteSegment).toHaveTextContent("mm")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(
      screen.queryByTestId("stTooltipErrorHoverTarget")
    ).not.toBeInTheDocument()
    expectSegmentAttribute("aria-invalid", null)
  })

  it("keeps the last accepted ignore pending value when a required empty commit is blocked", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getRequiredEmptyProps({ ignoreRerun: true }, { widgetMgr })
    const setStringValueSpy = vi.spyOn(widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("09")
    await user.click(minuteSegment)
    await user.keyboard("30")
    await user.keyboard("{Enter}")

    expect(setStringValueSpy).toHaveBeenCalledWith(props.element.id, "09:30", {
      formId: props.element.formId,
      fragmentId: undefined,
      fromUser: true,
      triggerRerun: false,
    })
    expect(widgetMgr.getStringValue(props.element)).toBe("09:30")

    await clearAllSegments(user)
    await user.click(document.body)

    expect(setStringValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      null,
      expect.anything()
    )
    expect(widgetMgr.getStringValue(props.element)).toBe("09:30")
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("does not write null on a blocked empty commit when queryParamKey is set", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({ queryParamKey: "alarm" })
    const setStringValueSpy = vi.spyOn(props.widgetMgr, "setStringValue")
    const registerSpy = vi.spyOn(props.widgetMgr, "registerQueryParamBinding")
    render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()

    expect(registerSpy).toHaveBeenCalledWith(
      props.element.id,
      "alarm",
      "string_value",
      null,
      true,
      undefined
    )

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.keyboard("09")
    await user.click(minuteSegment)
    await user.keyboard("30")
    await user.keyboard("{Enter}")
    setStringValueSpy.mockClear()

    await clearAllSegments(user)
    await user.click(document.body)

    expect(setStringValueSpy).not.toHaveBeenCalledWith(
      props.element.id,
      null,
      expect.anything()
    )
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
  })

  it("does not snap back to the stored time after a blocked empty commit", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({
      value: "12:45",
      setValue: true,
    })
    const { rerender } = render(<TimeInput {...props} />)

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await clearAllSegments(user)
    await user.click(document.body)

    expect(hourSegment).toHaveTextContent("HH")
    expect(minuteSegment).toHaveTextContent("mm")
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    // An ordinary rerun does not send setValue, so the empty display stays.
    rerender(
      <TimeInput
        {...props}
        element={TimeInputProto.create({
          ...props.element,
          value: "12:45",
          required: true,
          default: undefined,
        })}
      />
    )

    expect(hourSegment).toHaveTextContent("HH")
    expect(minuteSegment).toHaveTextContent("mm")
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
  })

  it("restores a dirty empty display when session state sets the same time", async () => {
    const user = userEvent.setup()
    const props = getRequiredEmptyProps({
      value: "12:45",
      setValue: true,
    })
    const { rerender } = render(<TimeInput {...props} />)

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await clearAllSegments(user)
    await user.click(document.body)

    expect(hourSegment).toHaveTextContent("HH")
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    rerender(
      <TimeInput
        {...props}
        element={TimeInputProto.create({
          ...props.element,
          setValue: true,
          value: "12:45",
          required: true,
          default: undefined,
        })}
      />
    )

    expect(hourSegment).toHaveAttribute("aria-valuenow", "12")
    expect(minuteSegment).toHaveAttribute("aria-valuenow", "45")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  })

  it.each([
    ["a different time", "09:30", "09", "30"],
    ["None", null, "HH", "mm"],
  ] as const)(
    "applies session state set to %s over a dirty empty required field",
    async (_label, nextValue, hourText, minuteText) => {
      const user = userEvent.setup()
      const props = getRequiredEmptyProps({
        value: "12:45",
        setValue: true,
      })
      const { rerender } = render(<TimeInput {...props} />)

      const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
      await user.click(hourSegment)
      await clearAllSegments(user)
      await user.click(document.body)

      expect(hourSegment).toHaveTextContent("HH")
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This field is required."
      )

      rerender(
        <TimeInput
          {...props}
          element={TimeInputProto.create({
            ...props.element,
            setValue: true,
            value: nextValue,
            required: true,
            default: undefined,
          })}
        />
      )

      expect(hourSegment).toHaveTextContent(hourText)
      expect(minuteSegment).toHaveTextContent(minuteText)
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    }
  )

  it("does not submit a form on Enter after clearing a required field", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    vi.spyOn(widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
    const props = getRequiredEmptyProps(
      { formId: "form", value: "12:45", setValue: true },
      { widgetMgr }
    )
    render(<TimeInput {...props} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await clearAllSegments(user)
    await user.keyboard("{Enter}")

    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
  })

  it("shows an out-of-range paste over a required error and restores it when dismissed", async () => {
    const user = userEvent.setup()
    const { widgetMgr } = createFormWidgetMgr()
    const props = getRequiredEmptyProps({ formId: "form" }, { widgetMgr })
    render(<TimeInput {...props} />)

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:00")

    expect(hourSegment).toHaveTextContent("25")
    expect(minuteSegment).toHaveTextContent("00")
    const pasteAlert = screen.getByRole("alert")
    expect(pasteAlert).toHaveTextContent("Time is out of range")
    expect(pasteAlert).not.toHaveTextContent("This field is required.")
    expectSegmentAttribute("aria-invalid", "true")

    await user.keyboard("{ArrowUp}")

    expect(screen.getByRole("alert")).toHaveTextContent(
      "This field is required."
    )
    expect(hourSegment).toHaveTextContent("HH")
    expect(minuteSegment).toHaveTextContent("mm")
  })
})

describe("TimeInput no-op interactions", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  // Wait for WidgetStateManager's macrotask flush so a missed rerun would still be observed.
  async function flushScheduledRerun(): Promise<void> {
    await act(async () => {
      await new Promise(resolve => {
        setTimeout(resolve, 0)
      })
    })
  }

  function renderWithRerunSpy(): {
    sendRerunBackMsg: ReturnType<typeof vi.fn>
    setStringValueSpy: ReturnType<typeof vi.spyOn>
  } {
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps({ default: "12:45" }, { widgetMgr })
    const setStringValueSpy = vi.spyOn(widgetMgr, "setStringValue")
    render(<TimeInput {...props} />)
    setStringValueSpy.mockClear()
    sendRerunBackMsg.mockClear()
    return { sendRerunBackMsg, setStringValueSpy }
  }

  it.each([
    { segment: "hour", paste: "12:45" },
    { segment: "hour", paste: "12" },
    { segment: "minute", paste: "45" },
  ])(
    "does not commit or rerun when pasting $paste into the $segment segment",
    async ({ segment, paste }) => {
      const user = userEvent.setup()
      const { sendRerunBackMsg, setStringValueSpy } = renderWithRerunSpy()

      const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
      await user.click(segment === "hour" ? hourSegment : minuteSegment)
      await user.paste(paste)
      await user.tab()
      await flushScheduledRerun()

      expect(hourSegment).toHaveTextContent("12")
      expect(minuteSegment).toHaveTextContent("45")
      expect(setStringValueSpy).not.toHaveBeenCalled()
      expect(sendRerunBackMsg).not.toHaveBeenCalled()
    }
  )

  it("still commits and reruns when pasting a different time", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, setStringValueSpy } = renderWithRerunSpy()

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("08:30")
    await flushScheduledRerun()

    expect(setStringValueSpy).toHaveBeenCalledExactlyOnceWith(
      "123",
      "08:30",
      expect.objectContaining({ fromUser: true })
    )
    expect(sendRerunBackMsg).toHaveBeenCalledOnce()
  })
})

describe("TimeInput copy handling", () => {
  it.each([
    { desc: "HH:MM", props: { default: "12:45" }, expected: "12:45" },
    {
      desc: "HH:MM:SS with a seconds step",
      props: { default: "12:44:15", step: 30 },
      expected: "12:44:15",
    },
    {
      desc: "24-hour text when the field shows AM/PM",
      props: { default: "14:30", format: "12h" },
      expected: "14:30",
    },
  ])("copies the displayed time as $desc", ({ props, expected }) => {
    render(<TimeInput {...getProps(props)} />)

    const copied = fireCopyEvent(screen.getAllByRole("spinbutton")[0])

    expect(copied.text).toBe(expected)
    expect(copied.defaultPrevented).toBe(true)
  })

  it("leaves the default copy alone when the field is empty", () => {
    render(<TimeInput {...getProps({ default: undefined })} />)

    const copied = fireCopyEvent(screen.getAllByRole("spinbutton")[0])

    expect(copied.text).toBeNull()
    expect(copied.defaultPrevented).toBe(false)
  })

  it("leaves the default copy alone when a segment is cleared", async () => {
    const user = userEvent.setup()
    render(<TimeInput {...getProps({ default: "12:45" })} />)

    const [hourSegment, minuteSegment] = screen.getAllByRole("spinbutton")
    await user.click(minuteSegment)
    await user.keyboard("{Backspace}{Backspace}")
    const copied = fireCopyEvent(hourSegment)

    expect(copied.text).toBeNull()
    expect(copied.defaultPrevented).toBe(false)
  })

  it("leaves the default copy alone while a rejected paste is shown", async () => {
    const user = userEvent.setup()
    render(<TimeInput {...getProps({ default: "12:45" })} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:00")
    expect(hourSegment).toHaveTextContent("25")
    const copied = fireCopyEvent(hourSegment)

    expect(copied.text).toBeNull()
    expect(copied.defaultPrevented).toBe(false)
  })
})

describe("TimeInput focus from field wrapper", () => {
  it("focuses a segment when the field wrapper is pressed", async () => {
    const user = userEvent.setup()
    render(<TimeInput {...getProps()} />)
    const display = screen.getByTestId("stTimeInputTimeDisplay")
    expect(document.body).toHaveFocus()

    await user.click(display)

    expect(document.activeElement).toHaveAttribute("role", "spinbutton")
    expect(display).toContainElement(document.activeElement as HTMLElement)
  })

  it("keeps focus in the field when the error icon is pressed", async () => {
    const user = userEvent.setup()
    render(<TimeInput {...getProps({ default: "12:45" })} />)

    const [hourSegment] = screen.getAllByRole("spinbutton")
    await user.click(hourSegment)
    await user.paste("25:00")
    await user.click(screen.getByTestId("stTimeInputError"))

    expect(screen.getByTestId("stTimeInputError")).toBeVisible()
    expect(document.activeElement).toHaveAttribute("role", "spinbutton")
  })

  it("does not focus a segment when the field is disabled", async () => {
    const user = userEvent.setup()
    render(<TimeInput {...getProps({}, { disabled: true })} />)

    await user.click(screen.getByTestId("stTimeInputTimeDisplay"))

    expect(document.activeElement).not.toHaveAttribute("role", "spinbutton")
  })
})
