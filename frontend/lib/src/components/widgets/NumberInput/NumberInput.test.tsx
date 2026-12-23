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

import { act, screen, waitFor } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"
import { setInteractionModality } from "react-aria/private/interactions/useFocusVisible"

import {
  LabelVisibility as LabelVisibilityProto,
  NumberInput as NumberInputProto,
} from "@streamlit/protobuf"

import * as UseResizeObserver from "~lib/hooks/useResizeObserver"
import { render } from "~lib/test_util"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import NumberInput, { type Props } from "./NumberInput"

const getProps = (
  elementProps: Partial<NumberInputProto> = {},
  widgetProps: Partial<Props> = {}
): Props => ({
  element: NumberInputProto.create({
    label: "Label",
    default: 0,
    hasMin: true,
    hasMax: true,
    ...elementProps,
  }),
  disabled: false,
  widgetMgr: new WidgetStateManager({
    sendRerunBackMsg: vi.fn(),
    formsDataChanged: vi.fn(),
  }),
  ...widgetProps,
})

const getIntProps = (
  elementProps: Partial<NumberInputProto> = {},
  widgetProps: Partial<Props> = {}
): Props => {
  return getProps(
    {
      dataType: NumberInputProto.DataType.INT,
      default: 10,
      min: 0,
      max: 100,
      ...elementProps,
    },
    widgetProps
  )
}

const getFloatProps = (
  elementProps: Partial<NumberInputProto> = {},
  widgetProps: Partial<Props> = {}
): Props => {
  return getProps(
    {
      dataType: NumberInputProto.DataType.FLOAT,
      default: 10.0,
      min: 0.0,
      max: 100.0,
      ...elementProps,
    },
    widgetProps
  )
}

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

describe("NumberInput widget", () => {
  beforeEach(() => {
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [250],
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("renders without crashing", () => {
    const props = getIntProps()
    render(<NumberInput {...props} />)
    const numberInput = screen.getByTestId("stNumberInput")
    expect(numberInput).toBeInTheDocument()
    expect(numberInput).toHaveClass("stNumberInput")
  })

  it("input receives focus when clicked (onFocus fires)", async () => {
    const user = userEvent.setup()
    const props = getIntProps()
    render(<NumberInput {...props} />)

    const input = screen.getByTestId("stNumberInputField")
    await user.click(input)
    expect(input).toHaveFocus()
  })

  it("input loses focus after tabbing away (onBlur fires)", async () => {
    const user = userEvent.setup()
    const props = getIntProps()
    render(<NumberInput {...props} />)

    const input = screen.getByTestId("stNumberInputField")
    await user.click(input)
    expect(input).toHaveFocus()

    await user.tab()
    expect(input).not.toHaveFocus()
  })

  it("commits typed value when input loses focus (blur)", async () => {
    // This tests when user types and blurs, the TYPED value
    // should be committed to widgetMgr
    const user = userEvent.setup()
    const props = getFloatProps({ default: 10.0 })
    vi.spyOn(props.widgetMgr, "setDoubleValue")

    render(<NumberInput {...props} />)
    const numberInput = screen.getByTestId("stNumberInputField")

    // Clear and type a new value
    await user.clear(numberInput)
    await user.type(numberInput, "42.5")

    // Blur to commit
    await user.tab()

    // Verify the TYPED value (42.5) was committed, not the old value (10.0)
    expect(props.widgetMgr.setDoubleValue).toHaveBeenLastCalledWith(
      props.element.id,
      42.5,
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
    expect(numberInput).toHaveValue(42.5)
  })

  it("commits typed INT value when input loses focus (blur)", async () => {
    const user = userEvent.setup()
    const props = getIntProps({ default: 10 })
    vi.spyOn(props.widgetMgr, "setDoubleValue")

    render(<NumberInput {...props} />)
    const numberInput = screen.getByTestId("stNumberInputField")

    await user.clear(numberInput)
    await user.type(numberInput, "42")
    await user.tab()

    expect(props.widgetMgr.setDoubleValue).toHaveBeenLastCalledWith(
      props.element.id,
      42,
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
    expect(numberInput).toHaveValue(42)
  })

  it("sends a committed INT value in the double field", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getIntProps({ default: 10 }, { widgetMgr })
    const setIntValueSpy = vi.spyOn(widgetMgr, "setIntValue")

    render(<NumberInput {...props} />)
    const numberInput = screen.getByTestId("stNumberInputField")
    await user.clear(numberInput)
    await user.type(numberInput, "7")
    await user.tab()

    // The server registers the widget's value as a double for both types.
    await waitFor(() => {
      expect(sendRerunBackMsg).toHaveBeenLastCalledWith(
        { widgets: [{ id: props.element.id, doubleValue: 7 }] },
        undefined,
        undefined,
        undefined
      )
    })
    expect(setIntValueSpy).not.toHaveBeenCalled()
  })

  it.each([
    {
      from: "FLOAT",
      to: "INT",
      getFromProps: getFloatProps,
      getToProps: getIntProps,
    },
    {
      from: "INT",
      to: "FLOAT",
      getFromProps: getIntProps,
      getToProps: getFloatProps,
    },
  ])(
    "keeps its value when a keyed input remounts from $from to $to",
    async ({ getFromProps, getToProps }) => {
      const user = userEvent.setup()
      const fromProps = getFromProps({ id: "keyed", default: 10 })
      const { unmount } = render(<NumberInput {...fromProps} />)
      const numberInput = screen.getByTestId("stNumberInputField")
      await user.clear(numberInput)
      await user.type(numberInput, "7")
      await user.tab()
      unmount()

      const toProps = getToProps(
        { id: "keyed", default: 10 },
        { widgetMgr: fromProps.widgetMgr }
      )
      render(<NumberInput {...toProps} />)

      expect(screen.getByTestId("stNumberInputField")).toHaveValue(7)
    }
  )

  it("applies value from setValue correctly", () => {
    // Verify that when backend sends setValue=true with a value,
    // the widget displays that value
    const props = getIntProps({ setValue: true, value: 42, default: 10 })
    render(<NumberInput {...props} />)

    expect(screen.getByTestId("stNumberInputField")).toHaveValue(42)
  })

  it("applies FLOAT value from setValue correctly", () => {
    const props = getFloatProps({ setValue: true, value: 3.14, default: 1.0 })
    render(<NumberInput {...props} />)

    expect(screen.getByTestId("stNumberInputField")).toHaveValue(3.14)
  })

  it("handles malformed format strings without crashing", () => {
    // This format string is malformed (it should be %0.2f)
    const props = getFloatProps({
      default: 5.0,
      format: "%0.2",
    })
    render(<NumberInput {...props} />)

    expect(screen.getByTestId("stNumberInput")).toBeInTheDocument()
    expect(screen.getByTestId("stNumberInputField")).toHaveValue(5.0)
  })

  it("shows a label", () => {
    const props = getIntProps()
    render(<NumberInput {...props} />)

    expect(screen.getByText(props.element.label)).toBeVisible()
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when hidden", () => {
    const props = getIntProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.HIDDEN,
      },
    })
    render(<NumberInput {...props} />)
    expect(screen.getByTestId("stWidgetLabel")).toHaveStyle(
      "visibility: hidden"
    )
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when collapsed", () => {
    const props = getIntProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED,
      },
    })
    render(<NumberInput {...props} />)

    expect(screen.getByTestId("stWidgetLabel")).toHaveStyle("display: none")
  })

  it("sets input type to number", () => {
    const props = getIntProps()
    render(<NumberInput {...props} />)

    const numberInput = screen.getByTestId("stNumberInputField")

    expect(numberInput).toHaveAttribute("type", "number")
  })

  it("sets min/max values", () => {
    const props = getIntProps({
      hasMin: true,
      hasMax: true,
      default: 10,
      min: 0,
      max: 10,
    })
    render(<NumberInput {...props} />)
    const numberInput = screen.getByTestId("stNumberInputField")

    expect(numberInput).toHaveAttribute("min", "0")
    expect(numberInput).toHaveAttribute("max", "10")
  })

  it("resets its value when form is cleared", async () => {
    const user = userEvent.setup()
    // Create a widget in a clearOnSubmit form
    const props = getIntProps({ formId: "form", default: 10 })
    props.widgetMgr.setFormSubmitBehaviors("form", true)

    vi.spyOn(props.widgetMgr, "setDoubleValue")
    render(<NumberInput {...props} />)

    const numberInput = screen.getByTestId("stNumberInputField")
    await user.clear(numberInput)
    await user.type(numberInput, "15")

    // "Submit" the form
    act(() => {
      props.widgetMgr.submitForm("form", undefined)
    })

    // Our widget should be reset, and the widgetMgr should be updated
    expect(numberInput).toHaveValue(props.element.default)
    expect(props.widgetMgr.setDoubleValue).toHaveBeenLastCalledWith(
      props.element.id,
      props.element.default,
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  describe("form submission via Enter", () => {
    it("submits the freshly typed value on the first Enter (not the previous value)", async () => {
      // Regression test: a number_input inside st.form used to submit the
      // *previously committed* value on the first Enter, because commitValue
      // wrote to the WidgetStateManager asynchronously (in an effect) while
      // submitForm ran synchronously in the same event handler. The committed
      // value must be written before the form is submitted.
      const user = userEvent.setup()
      const props = getIntProps({
        formId: "form",
        default: 5,
        min: 1,
        max: 10,
      })
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)

      // Capture the value present in widget state at the moment the form is
      // submitted. getDoubleValue reads the form's pending value first, so this
      // reflects exactly what would be sent to the backend.
      let valueAtSubmit: number | undefined
      vi.spyOn(props.widgetMgr, "submitForm").mockImplementation(() => {
        valueAtSubmit = props.widgetMgr.getDoubleValue(props.element)
        return true
      })

      render(<NumberInput {...props} />)
      const input = screen.getByTestId("stNumberInputField")

      await user.clear(input)
      await user.type(input, "8")
      // A single Enter must be enough to submit the typed value.
      await user.keyboard("{enter}")

      expect(props.widgetMgr.submitForm).toHaveBeenCalledTimes(1)
      // The freshly typed value (8) must be submitted, not the previously
      // committed value (5).
      expect(valueAtSubmit).toBe(8)
    })

    it("submits the freshly typed float value on the first Enter (not the previous value)", async () => {
      const user = userEvent.setup()
      const props = getFloatProps({
        formId: "form",
        default: 5.0,
        min: 1,
        max: 10,
      })
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)

      let valueAtSubmit: number | undefined
      vi.spyOn(props.widgetMgr, "submitForm").mockImplementation(() => {
        valueAtSubmit = props.widgetMgr.getDoubleValue(props.element)
        return true
      })

      render(<NumberInput {...props} />)
      const input = screen.getByTestId("stNumberInputField")

      await user.clear(input)
      await user.type(input, "8.5")
      await user.keyboard("{enter}")

      expect(props.widgetMgr.submitForm).toHaveBeenCalledTimes(1)
      // The freshly typed float value (8.5) must be submitted, not the
      // previously committed value (5.0).
      expect(valueAtSubmit).toBe(8.5)
    })

    it("does NOT submit the form on Enter when the typed value is out of range", async () => {
      const user = userEvent.setup()
      const props = getIntProps({
        formId: "form",
        default: 5,
        min: 1,
        max: 10,
      })
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
      const submitFormSpy = vi.spyOn(props.widgetMgr, "submitForm")
      const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")

      render(<NumberInput {...props} />)
      const input = screen.getByTestId("stNumberInputField")
      setDoubleValueSpy.mockClear() // ignore the initial mount write

      await user.clear(input)
      await user.type(input, "99") // above max
      await user.keyboard("{enter}")

      // commitValue returns false on an out-of-range value, so the form must
      // not submit...
      expect(submitFormSpy).not.toHaveBeenCalled()
      // ...and the invalid value must never be written to widget state.
      expect(setDoubleValueSpy).not.toHaveBeenCalled()
      expect(screen.getByRole("alert")).toBeInTheDocument()
    })

    it("does NOT submit the form on Enter while a validation error from a step is showing", async () => {
      const user = userEvent.setup()
      const props = getIntProps({
        formId: "form",
        default: 100,
        min: 0,
        max: 50,
      })
      vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
      const submitFormSpy = vi.spyOn(props.widgetMgr, "submitForm")

      render(<NumberInput {...props} />)
      const input = screen.getByTestId("stNumberInputField")
      await user.click(input)
      // 100 -> 99, still > max: sets the error without marking the input dirty.
      await user.keyboard("{ArrowDown}")
      expect(screen.getByRole("alert")).toBeInTheDocument()

      await user.keyboard("{enter}")
      expect(submitFormSpy).not.toHaveBeenCalled()
    })
  })

  it("does not write the value twice on Enter when NOT in a form", async () => {
    const user = userEvent.setup()
    // No formId -> inForm is false, so the synchronous form write is skipped
    // and only the deferred effect writes the value.
    const props = getIntProps({ default: 5, min: 1, max: 10 })
    const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")

    render(<NumberInput {...props} />)
    const input = screen.getByTestId("stNumberInputField")
    setDoubleValueSpy.mockClear() // ignore the initial mount write

    await user.clear(input)
    await user.type(input, "8")
    await user.keyboard("{enter}")

    expect(setDoubleValueSpy).toHaveBeenCalledTimes(1) // deferred effect only
  })

  it("shows Input Instructions on dirty state when not in form (by default)", async () => {
    const user = userEvent.setup()
    const props = getIntProps()
    render(<NumberInput {...props} />)
    const numberInput = screen.getByTestId("stNumberInputField")

    // userEvent necessary to trigger dirty state
    await user.click(numberInput)
    await user.keyboard("{backspace}5")

    expect(screen.getByText("Press Enter to apply")).toBeVisible()
  })

  it("shows Input Instructions if in form that allows submit on enter", async () => {
    const user = userEvent.setup()
    const props = getIntProps({ formId: "form" })
    vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)

    render(<NumberInput {...props} />)
    const numberInput = screen.getByTestId("stNumberInputField")

    // userEvent necessary to trigger dirty state
    await user.click(numberInput)
    await user.keyboard("{backspace}5")

    expect(screen.getByText("Press Enter to submit form")).toBeVisible()
  })

  it("shows Input Instructions if focused again and in form that allows submit on enter", async () => {
    const user = userEvent.setup()
    const props = getIntProps({ formId: "form" })
    vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)

    render(<NumberInput {...props} />)
    const numberInput = screen.getByTestId("stNumberInputField")

    // userEvent necessary to trigger dirty state
    await user.click(numberInput)
    await user.keyboard("{backspace}5")

    await user.tab()
    expect(screen.queryByTestId("InputInstructions")).not.toBeInTheDocument()

    await user.click(numberInput)
    expect(screen.getByText("Press Enter to submit form")).toBeVisible()
  })

  it("hides Input Instructions if in form that doesn't allow submit on enter", async () => {
    const user = userEvent.setup()
    const props = getIntProps({ formId: "form" })
    vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(false)

    render(<NumberInput {...props} />)
    const numberInput = screen.getByTestId("stNumberInputField")

    // userEvent necessary to trigger dirty state
    await user.click(numberInput)
    await user.keyboard("{backspace}5")

    expect(screen.queryByTestId("InputInstructions")).toHaveTextContent("")
  })

  it("renders an emoji icon when provided", () => {
    const props = getFloatProps({ icon: "💵" })
    render(<NumberInput {...props} />)
    // Dynamic Icon parent element
    expect(screen.getByTestId("stNumberInputIcon")).toBeInTheDocument()
    // Element rendering emoji icon
    const emojiIcon = screen.getByTestId("stIconEmoji")
    expect(emojiIcon).toHaveTextContent("💵")
  })

  it("renders a material icon when provided", () => {
    const props = getFloatProps({ icon: ":material/attach_money:" })
    render(<NumberInput {...props} />)
    // Dynamic Icon parent element
    expect(screen.getByTestId("stNumberInputIcon")).toBeInTheDocument()
    // Element rendering material icon
    const materialIcon = screen.getByTestId("stIconMaterial")
    expect(materialIcon).toHaveTextContent("attach_money")
  })

  describe("FloatData", () => {
    it("changes state on ArrowDown", async () => {
      const user = userEvent.setup()
      const props = getFloatProps({
        format: "%0.2f",
        default: 11.0,
        step: 0.1,
      })

      render(<NumberInput {...props} />)
      const numberInput = screen.getByTestId("stNumberInputField")

      await user.type(numberInput, "{arrowdown}")

      expect(numberInput).toHaveValue(10.9)
    })

    it("sets widget value on mount", () => {
      const props = getFloatProps()
      vi.spyOn(props.widgetMgr, "setDoubleValue")

      render(<NumberInput {...props} />)

      expect(props.widgetMgr.setDoubleValue).toHaveBeenCalledWith(
        props.element.id,
        props.element.default,
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: false,
        }
      )
    })

    it("sets value on Enter", async () => {
      const user = userEvent.setup()
      const props = getFloatProps({ default: 10 })
      vi.spyOn(props.widgetMgr, "setDoubleValue")

      render(<NumberInput {...props} />)

      await user.type(screen.getByTestId("stNumberInputField"), "{enter}")

      expect(props.widgetMgr.setDoubleValue).toHaveBeenCalled()
    })

    it("sets initialValue from widgetMgr", () => {
      const props = getFloatProps({ default: 10.0 })
      props.widgetMgr.getDoubleValue = vi.fn(() => 15.0)
      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInputField")).toHaveValue(15.0)
    })

    describe("Formatting", () => {
      it("allows explicit formatting string", () => {
        const props = getFloatProps({
          default: 1.11111,
          format: "%0.4f",
        })
        render(<NumberInput {...props} />)

        expect(screen.getByTestId("stNumberInput")).toBeInTheDocument()
        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          "1.1111"
        )
      })
    })

    it("allows formatting a float as an integer", () => {
      const props = getFloatProps({
        default: 1.11111,
        format: "%d",
      })

      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInput")).toBeInTheDocument()
      expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue("1")
    })

    it("automatically sets formatting when none provided based on step", () => {
      const props = getFloatProps({
        default: 1.0,
        step: 0.005,
      })

      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInput")).toBeInTheDocument()
      expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
        "1.000"
      )
    })

    it("does not automatically format when a format is explicitly provided", () => {
      const props = getFloatProps({
        default: 1.0,
        step: 0.1,
        format: "%0.2f",
      })

      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInput")).toBeInTheDocument()
      expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
        "1.00"
      )
    })

    it("does not automatically format when the step size is integer", () => {
      const props = getFloatProps({
        default: 1.0,
        step: 1,
      })

      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInput")).toBeInTheDocument()
      expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue("1")
    })

    it("resets its formatted value when form is cleared", async () => {
      const user = userEvent.setup()
      const props = getFloatProps({
        formId: "form",
        default: 5.5,
        format: "%0.3f",
      })
      props.widgetMgr.setFormSubmitBehaviors("form", true)

      render(<NumberInput {...props} />)
      const numberInput = screen.getByTestId("stNumberInputField")

      // Modify the value so that the widget becomes dirty.
      await user.clear(numberInput)
      await user.type(numberInput, "8.123")

      expect(numberInput).toHaveDisplayValue("8.123")

      // "Submit" the form – this should trigger the widget reset.
      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })

      // The displayed value should reset to the formatted default value.
      expect(numberInput).toHaveDisplayValue("5.500")
    })

    it("resets dirty state and formatted value via onFormCleared callback", async () => {
      const user = userEvent.setup()
      const props = getFloatProps({
        formId: "form",
        default: 10.0,
        format: "%0.2f",
      })
      props.widgetMgr.setFormSubmitBehaviors("form", true)
      vi.spyOn(props.widgetMgr, "setDoubleValue")

      render(<NumberInput {...props} />)
      const numberInput = screen.getByTestId("stNumberInputField")

      // Initial state: formatted value should be "10.00"
      expect(numberInput).toHaveDisplayValue("10.00")

      // Make the widget dirty by typing a new value
      await user.clear(numberInput)
      await user.type(numberInput, "25.75")
      await user.tab() // Blur to commit

      // Verify the new value was committed
      expect(numberInput).toHaveDisplayValue("25.75")
      expect(props.widgetMgr.setDoubleValue).toHaveBeenLastCalledWith(
        props.element.id,
        25.75,
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )

      // Submit the form – this should trigger onFormCleared
      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })

      // After form clear:
      // 1. Formatted value should reset to default.
      expect(numberInput).toHaveDisplayValue("10.00")

      // 2. Verify that the default value was set in widgetMgr (dirty state was reset)
      expect(props.widgetMgr.setDoubleValue).toHaveBeenLastCalledWith(
        props.element.id,
        10.0,
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )

      // 3. Verify we can interact with the widget again after form clear
      await user.clear(numberInput)
      await user.type(numberInput, "15.5")
      await user.tab()

      // New value should be committed successfully and formatted with "%0.2f".
      expect(numberInput).toHaveDisplayValue("15.50")
      expect(props.widgetMgr.setDoubleValue).toHaveBeenLastCalledWith(
        props.element.id,
        15.5,
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })
  })

  describe("IntData", () => {
    it("passes a default value", () => {
      const props = getIntProps({ default: 10 })
      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInputField")).toHaveValue(10)
    })

    it("sets widget value on mount", () => {
      const props = getIntProps()
      vi.spyOn(props.widgetMgr, "setDoubleValue")

      render(<NumberInput {...props} />)

      expect(props.widgetMgr.setDoubleValue).toHaveBeenCalledWith(
        props.element.id,
        props.element.default,
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: false,
        }
      )
    })

    it("handles changes properly", async () => {
      const user = userEvent.setup()
      const props = getIntProps({ default: 10, max: 20 })
      render(<NumberInput {...props} />)
      const numberInput = screen.getByTestId("stNumberInputField")

      await user.click(numberInput)
      await user.keyboard("{backspace}{backspace}15")

      // Check that the value is updated & state dirty
      expect(screen.getByTestId("stNumberInputField")).toHaveValue(15)
      expect(screen.getByText("Press Enter to apply")).toBeVisible()
    })

    it("sets value on Enter", async () => {
      const user = userEvent.setup()
      const props = getIntProps({ default: 10 })
      vi.spyOn(props.widgetMgr, "setDoubleValue")

      render(<NumberInput {...props} />)

      const numberInput = screen.getByTestId("stNumberInputField")
      await user.clear(numberInput)
      await user.type(numberInput, "15{enter}")

      expect(props.widgetMgr.setDoubleValue).toHaveBeenLastCalledWith(
        props.element.id,
        15,
        expect.objectContaining({ fromUser: true })
      )
    })

    it("includes the fragment ID when initializing integer widget state", () => {
      const props = {
        ...getIntProps({ default: 10 }),
        fragmentId: "myFragmentId",
      }
      vi.spyOn(props.widgetMgr, "setDoubleValue")

      render(<NumberInput {...props} />)

      expect(props.widgetMgr.setDoubleValue).toHaveBeenCalledWith(
        expect.anything(),
        10,
        expect.objectContaining({
          fragmentId: "myFragmentId",
          fromUser: false,
        })
      )
    })

    it("sets initialValue from widgetMgr", () => {
      const props = getIntProps({ default: 10 })
      props.widgetMgr.getDoubleValue = vi.fn(() => 15)

      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInputField")).toHaveValue(15)
    })
  })

  describe("Step", () => {
    describe("rapid interactions", () => {
      it("handles stepUp button clicks correctly", async () => {
        const user = userEvent.setup()
        const props = getIntProps({ default: 10, step: 1 })
        render(<NumberInput {...props} />)

        const stepUpButton = screen.getByTestId("stNumberInputStepUp")
        for (let i = 0; i < 5; i++) {
          await user.click(stepUpButton)
        }
        expect(screen.getByTestId("stNumberInputField")).toHaveValue(15)
      })

      it("handles stepDown button clicks correctly", async () => {
        const user = userEvent.setup()
        const props = getIntProps({ default: 10, step: 1 })
        render(<NumberInput {...props} />)

        const stepDownButton = screen.getByTestId("stNumberInputStepDown")
        for (let i = 0; i < 5; i++) {
          await user.click(stepDownButton)
        }
        expect(screen.getByTestId("stNumberInputField")).toHaveValue(5)
      })
    })

    it("passes the step prop", async () => {
      const user = userEvent.setup()
      const props = getIntProps({ default: 10, step: 1 })
      render(<NumberInput {...props} />)

      // Increment
      await user.click(screen.getByTestId("stNumberInputStepUp"))

      // Check step properly enforced
      expect(screen.getByTestId("stNumberInputField")).toHaveValue(11)
    })

    it("changes state on ArrowUp", async () => {
      const user = userEvent.setup()
      const props = getIntProps({
        format: "%d",
        default: 10,
        step: 1,
      })
      render(<NumberInput {...props} />)

      const numberInput = screen.getByTestId("stNumberInputField")
      await user.type(numberInput, "{arrowup}")
      expect(numberInput).toHaveValue(11)
    })

    it("changes state on ArrowDown", async () => {
      const user = userEvent.setup()
      const props = getIntProps({
        format: "%d",
        default: 10,
        step: 1,
      })
      render(<NumberInput {...props} />)

      const numberInput = screen.getByTestId("stNumberInputField")
      await user.type(numberInput, "{arrowdown}")
      expect(numberInput).toHaveValue(9)
    })

    it("handles stepDown button clicks", async () => {
      const user = userEvent.setup()
      const props = getIntProps({
        format: "%d",
        default: 10,
        step: 1,
      })
      render(<NumberInput {...props} />)

      // Decrement
      await user.click(screen.getByTestId("stNumberInputStepDown"))
      expect(screen.getByTestId("stNumberInputField")).toHaveValue(9)
    })

    it("handles stepUp button clicks", async () => {
      const user = userEvent.setup()
      const props = getIntProps({
        format: "%d",
        default: 10,
        step: 1,
      })
      render(<NumberInput {...props} />)

      // Increment
      await user.click(screen.getByTestId("stNumberInputStepUp"))
      expect(screen.getByTestId("stNumberInputField")).toHaveValue(11)
    })

    it("disables stepDown button when at min", async () => {
      const user = userEvent.setup()
      const props = getIntProps({ default: 1, step: 1, min: 0, hasMin: true })
      render(<NumberInput {...props} />)

      const stepDownButton = screen.getByTestId("stNumberInputStepDown")
      expect(stepDownButton).not.toBeDisabled()

      await user.click(stepDownButton)

      expect(screen.getByTestId("stNumberInputField")).toHaveValue(0)
      expect(stepDownButton).toBeDisabled()
    })

    it("disables stepUp button when at max", async () => {
      const user = userEvent.setup()
      const props = getIntProps({ default: 1, step: 1, max: 2, hasMax: true })
      render(<NumberInput {...props} />)

      const stepUpButton = screen.getByTestId("stNumberInputStepUp")
      expect(stepUpButton).not.toBeDisabled()

      await user.click(stepUpButton)

      expect(screen.getByTestId("stNumberInputField")).toHaveValue(2)
      expect(stepUpButton).toBeDisabled()
    })

    it("updates button enabled state based on typed value, not committed value", async () => {
      const user = userEvent.setup()
      const props = getIntProps({
        default: 5,
        step: 1,
        min: 0,
        max: 10,
        hasMin: true,
        hasMax: true,
      })
      render(<NumberInput {...props} />)

      const numberInput = screen.getByTestId("stNumberInputField")
      const stepUpButton = screen.getByTestId("stNumberInputStepUp")
      const stepDownButton = screen.getByTestId("stNumberInputStepDown")

      // Initially at 5, both buttons should be enabled
      expect(stepUpButton).not.toBeDisabled()
      expect(stepDownButton).not.toBeDisabled()

      // Type "10" (at max) - stepUp should become disabled immediately
      await user.clear(numberInput)
      await user.type(numberInput, "10")
      expect(stepUpButton).toBeDisabled()
      expect(stepDownButton).not.toBeDisabled()

      // Type "0" (at min) - stepDown should become disabled immediately
      await user.clear(numberInput)
      await user.type(numberInput, "0")
      expect(stepUpButton).not.toBeDisabled()
      expect(stepDownButton).toBeDisabled()

      // Type "5" (in range) - both should be enabled
      await user.clear(numberInput)
      await user.type(numberInput, "5")
      expect(stepUpButton).not.toBeDisabled()
      expect(stepDownButton).not.toBeDisabled()
    })

    it("hides stepUp and stepDown buttons when width is smaller than 120px", () => {
      vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
        elementRef: { current: null },
        values: [100],
      })

      const props = getIntProps({ default: 1, step: 1, max: 2, hasMax: true })
      render(<NumberInput {...props} />)

      expect(
        screen.queryByTestId("stNumberInputStepUp")
      ).not.toBeInTheDocument()
      expect(
        screen.queryByTestId("stNumberInputStepDown")
      ).not.toBeInTheDocument()
    })

    it("shows stepUp and stepDown buttons when width is bigger than 120px", () => {
      const props = getIntProps({ default: 1, step: 1, max: 2, hasMax: true })
      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInputStepUp")).toBeInTheDocument()
      expect(screen.getByTestId("stNumberInputStepDown")).toBeInTheDocument()
    })

    it("hides Please enter to apply text when width is smaller than 120px", async () => {
      vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
        elementRef: { current: null },
        values: [100],
      })

      const user = userEvent.setup()
      const props = getIntProps({ default: 1, step: 1, max: 20, hasMax: true })
      render(<NumberInput {...props} />)
      const numberInput = screen.getByTestId("stNumberInputField")

      // userEvent necessary to trigger dirty state
      await user.click(numberInput)
      await user.keyboard("20")

      expect(screen.queryByTestId("InputInstructions")).not.toBeInTheDocument()
    })

    it("shows Please enter to apply text when width is bigger than 120px", async () => {
      const user = userEvent.setup()
      const props = getIntProps({ default: 1, step: 1, max: 20, hasMax: true })
      render(<NumberInput {...props} />)
      const numberInput = screen.getByTestId("stNumberInputField")

      // userEvent necessary to trigger dirty state
      await user.click(numberInput)
      await user.keyboard("20")

      expect(screen.getByText("Press Enter to apply")).toBeVisible()
    })
  })

  it("focuses input when clicking label", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<NumberInput {...props} />)
    const numberInput = screen.getByTestId("stNumberInputField")
    expect(numberInput).not.toHaveFocus()
    const label = screen.getByText(props.element.label)
    await user.click(label)
    expect(numberInput).toHaveFocus()
  })

  it("ensures id doesn't change on rerender", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<NumberInput {...props} />)

    const numberInputLabel1 = screen.getByTestId("stWidgetLabel")
    const forId1 = numberInputLabel1.getAttribute("for")

    // Make some change to cause a rerender
    const numberInput = screen.getByTestId("stNumberInputField")
    // Change the widget value
    await user.clear(numberInput)
    await user.type(numberInput, "15")
    expect(screen.getByTestId("stNumberInputField")).toHaveValue(15)

    const numberInputLabel2 = screen.getByTestId("stWidgetLabel")
    const forId2 = numberInputLabel2.getAttribute("for")

    expect(forId2).toBe(forId1)
  })

  describe("formattedValue", () => {
    describe("Initial state formatting", () => {
      it.each([
        {
          description: "formats initial INT value correctly",
          propsFactory: () => getIntProps({ default: 42 }),
          expected: "42",
        },
        {
          description: "formats initial FLOAT value correctly",
          propsFactory: () => getFloatProps({ default: 42.5 }),
          expected: "42.50",
        },
        {
          description: "handles null initial value",
          propsFactory: () => getIntProps({ default: null }),
          expected: "",
        },
        {
          description: "formats initial value with custom format string",
          propsFactory: () =>
            getFloatProps({
              default: 42.123456,
              format: "%0.2f",
            }),
          expected: "42.12",
        },
        {
          description: "handles malformed format string gracefully",
          propsFactory: () =>
            getFloatProps({
              default: 42.123456,
              format: "%invalid",
            }),
          expected: "",
        },
        {
          description: "formats initial negative value",
          propsFactory: () => getIntProps({ default: -42, min: -100 }),
          expected: "-42",
        },
        {
          description: "formats initial zero value",
          propsFactory: () => getIntProps({ default: 0 }),
          expected: "0",
        },
        {
          description: "formats initial value with custom step",
          propsFactory: () =>
            getFloatProps({
              default: 1.0,
              step: 0.001,
            }),
          expected: "1.000",
        },
      ])("$description", ({ propsFactory, expected }) => {
        const props = propsFactory()
        render(<NumberInput {...props} />)

        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          expected
        )
      })

      it("uses value from widgetMgr when available", () => {
        const props = getIntProps({ default: 10 })
        props.widgetMgr.getDoubleValue = vi.fn(() => 25)
        render(<NumberInput {...props} />)

        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          "25"
        )
      })
    })

    describe("commitValue formatting", () => {
      it("formats value after committing valid INT", async () => {
        const user = userEvent.setup()
        const props = getIntProps({ default: 10, min: 0, max: 100 })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "25")
        await user.keyboard("{enter}")

        expect(input).toHaveDisplayValue("25")
      })

      it("formats value after committing valid FLOAT", async () => {
        const user = userEvent.setup()
        const props = getFloatProps({
          default: 10.0,
          min: 0,
          max: 100,
          format: "%0.1f",
        })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "25.7")
        await user.keyboard("{enter}")

        expect(input).toHaveDisplayValue("25.7")
      })

      it("formats value with custom format after commit", async () => {
        const user = userEvent.setup()
        const props = getFloatProps({
          default: 10.0,
          min: 0,
          max: 100,
          format: "%0.3f",
        })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "25.1")
        await user.keyboard("{enter}")

        expect(input).toHaveDisplayValue("25.100")
      })

      it("formats null value after clearing", async () => {
        const user = userEvent.setup()
        const props = getIntProps({ default: null, min: 0, max: 100 })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.type(input, "25")
        await user.clear(input)
        await user.keyboard("{enter}")

        expect(input).toHaveDisplayValue("")
      })

      it("reverts to default when committing null with default value", async () => {
        const user = userEvent.setup()
        const props = getIntProps({ default: 42, min: 0, max: 100 })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.keyboard("{enter}")

        expect(input).toHaveDisplayValue("42")
      })

      it("handles out-of-range values with custom validation UI", async () => {
        const user = userEvent.setup()
        const props = getIntProps({ default: 10, min: 0, max: 50 })
        const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")
        const reportValiditySpy = vi
          .spyOn(HTMLInputElement.prototype, "reportValidity")
          .mockReturnValue(true)

        render(<NumberInput {...props} />)
        setDoubleValueSpy.mockClear()

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "100") // Above max
        await user.keyboard("{enter}")

        // Should keep the invalid value visible, block commit, and avoid the
        // native browser validation popup.
        expect(input).toHaveDisplayValue("100") // Still shows the invalid input
        expect(setDoubleValueSpy).not.toHaveBeenCalled()
        expect(reportValiditySpy).not.toHaveBeenCalled()

        const expectedError =
          "Number is outside the allowed range. Please enter a value between 0 and 50."
        const alert = screen.getByRole("alert")
        expect(input).toHaveAttribute("aria-invalid", "true")
        expect(input).toHaveAttribute("aria-describedby", alert.id)
        expect(alert).toHaveTextContent(`Error: ${expectedError}`)

        const errorIcon = screen.getByTestId("stTooltipErrorHoverTarget")
        expect(errorIcon).toBeVisible()

        act(() => setInteractionModality("pointer"))
        await user.hover(errorIcon)

        const tooltip = await screen.findByTestId("stTooltipErrorContent")
        expect(tooltip).toHaveTextContent(`Error: ${expectedError}`)

        reportValiditySpy.mockRestore()
      })

      it("clears range validation error when user edits value", async () => {
        const user = userEvent.setup()
        const props = getIntProps({ default: 10, min: 0, max: 50 })

        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "100")
        await user.keyboard("{enter}")

        expect(screen.getByRole("alert")).toBeInTheDocument()

        await user.clear(input)
        await user.type(input, "25")

        expect(screen.queryByRole("alert")).not.toBeInTheDocument()
        expect(input).not.toHaveAttribute("aria-invalid")
        expect(
          screen.queryByTestId("stTooltipErrorHoverTarget")
        ).not.toBeInTheDocument()
      })

      it("clears a stale validation error when a new value arrives from the backend", async () => {
        const user = userEvent.setup()
        // The backend value (5) is below the min (10) — such an out-of-range
        // value can arrive via session_state. Stepping up keeps it out of
        // range and sets a validation error while the widget is NOT dirty
        // (the user never typed).
        const props = getIntProps({ default: 5, min: 10, max: 100, step: 1 })
        const { rerender } = render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.click(screen.getByTestId("stNumberInputStepUp"))

        // The out-of-range step surfaces the validation error even though the
        // widget is not dirty.
        expect(screen.getByRole("alert")).toBeInTheDocument()
        expect(input).toHaveAttribute("aria-invalid", "true")

        // A rerun delivers a valid value from the backend (session_state update).
        const updatedProps = getIntProps({
          default: 5,
          min: 10,
          max: 100,
          step: 1,
          value: 50,
          setValue: true,
        })
        updatedProps.widgetMgr = props.widgetMgr
        rerender(<NumberInput {...updatedProps} />)

        // The displayed value syncs to the backend value and the stale error
        // must be cleared (no lingering red styling / alert / aria-invalid).
        expect(input).toHaveDisplayValue("50")
        expect(screen.queryByRole("alert")).not.toBeInTheDocument()
        expect(input).not.toHaveAttribute("aria-invalid")
        expect(
          screen.queryByTestId("stTooltipErrorHoverTarget")
        ).not.toBeInTheDocument()
      })

      it("does not submit form via Enter when range validation fails", async () => {
        const user = userEvent.setup()
        const props = getIntProps({
          default: 10,
          formId: "form",
          min: 0,
          max: 50,
        })
        vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(
          true
        )
        vi.spyOn(props.widgetMgr, "submitForm")

        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "100")
        await user.keyboard("{enter}")

        expect(props.widgetMgr.submitForm).not.toHaveBeenCalled()
        expect(screen.getByRole("alert")).toBeInTheDocument()
      })

      it("does not submit form via Enter while a validation error is shown but the widget is not dirty", async () => {
        const user = userEvent.setup()
        // The backend value (5) is below the min (10). Stepping up keeps it
        // out of range and sets a validation error while dirty stays false
        // (commitValue is not called from the Enter handler in this state).
        const props = getIntProps({
          default: 5,
          min: 10,
          max: 100,
          step: 1,
          formId: "form",
        })
        vi.spyOn(props.widgetMgr, "allowFormEnterToSubmit").mockReturnValue(
          true
        )
        vi.spyOn(props.widgetMgr, "submitForm")

        render(<NumberInput {...props} />)

        await user.click(screen.getByTestId("stNumberInputStepUp"))
        expect(screen.getByRole("alert")).toBeInTheDocument()

        const input = screen.getByTestId("stNumberInputField")
        await user.click(input)
        await user.keyboard("{enter}")

        // The visible validation error must block form submission even though
        // the widget is not dirty.
        expect(props.widgetMgr.submitForm).not.toHaveBeenCalled()
        expect(screen.getByRole("alert")).toBeInTheDocument()
      })

      it("shows the validation error and blocks commit when blurring an invalid value", async () => {
        const user = userEvent.setup()
        const props = getIntProps({ default: 10, min: 0, max: 50 })
        const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")

        render(<NumberInput {...props} />)
        setDoubleValueSpy.mockClear()

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "100") // Above max
        // Blur (tab away) rather than pressing Enter.
        await user.tab()

        expect(input).toHaveDisplayValue("100")
        expect(setDoubleValueSpy).not.toHaveBeenCalled()
        const alert = screen.getByRole("alert")
        expect(alert).toHaveTextContent(
          "Error: Number is outside the allowed range. Please enter a value between 0 and 50."
        )
        expect(input).toHaveAttribute("aria-invalid", "true")
      })

      it("shows a below-range message when only min_value is set", async () => {
        const user = userEvent.setup()
        // Only min is user-provided; max is the safe-integer sentinel.
        const props = getIntProps({
          default: 10,
          min: 0,
          max: Number.MAX_SAFE_INTEGER,
          hasMin: true,
          hasMax: false,
        })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "-5")
        await user.keyboard("{enter}")

        const alert = screen.getByRole("alert")
        expect(alert).toHaveTextContent(
          "Error: Number is below the allowed range. Please enter a value greater than or equal to 0."
        )
        // The sentinel max must not leak into the message.
        expect(alert).not.toHaveTextContent("between")
        expect(alert).not.toHaveTextContent(String(Number.MAX_SAFE_INTEGER))
      })

      it("shows an above-range message when only max_value is set", async () => {
        const user = userEvent.setup()
        // Only max is user-provided; min is the safe-integer sentinel.
        const props = getIntProps({
          default: 10,
          min: Number.MIN_SAFE_INTEGER,
          max: 50,
          hasMin: false,
          hasMax: true,
        })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "100")
        await user.keyboard("{enter}")

        const alert = screen.getByRole("alert")
        expect(alert).toHaveTextContent(
          "Error: Number is above the allowed range. Please enter a value less than or equal to 50."
        )
        expect(alert).not.toHaveTextContent("between")
        expect(alert).not.toHaveTextContent(String(Number.MIN_SAFE_INTEGER))
      })

      it("does not leak the float sentinel bound into the message", async () => {
        const user = userEvent.setup()
        // Float input with only max_value set; min is the float sentinel,
        // which would render as a ~300-digit number if leaked.
        const props = getFloatProps({
          default: 1.0,
          min: -Number.MAX_VALUE,
          max: 10.5,
          format: "%0.1f",
          hasMin: false,
          hasMax: true,
        })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "20")
        await user.keyboard("{enter}")

        const alert = screen.getByRole("alert")
        expect(alert).toHaveTextContent(
          "Error: Number is above the allowed range. Please enter a value less than or equal to 10.5."
        )
        // A 30+ digit run would indicate the sentinel leaked into the message.
        expect(alert.textContent).not.toMatch(/\d{30,}/)
      })

      it.each([
        {
          description: "formats value after increment",
          step: 5,
          action: async (user: ReturnType<typeof userEvent.setup>) =>
            user.click(screen.getByTestId("stNumberInputStepUp")),
          expected: "15",
        },
        {
          description: "formats value after decrement",
          step: 3,
          action: async (user: ReturnType<typeof userEvent.setup>) =>
            user.click(screen.getByTestId("stNumberInputStepDown")),
          expected: "7",
        },
      ])("$description", async ({ step, action, expected }) => {
        const user = userEvent.setup()
        const props = getIntProps({ default: 10, step })
        render(<NumberInput {...props} />)

        await action(user)

        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          expected
        )
      })

      it("formats value when using arrow keys", async () => {
        const user = userEvent.setup()
        const props = getFloatProps({
          default: 10.0,
          step: 0.5,
          format: "%0.1f",
        })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.type(input, "{arrowup}")

        expect(input).toHaveDisplayValue("10.5")
      })
    })

    describe("onChange formatting", () => {
      it("sets formatted value to null when input is empty", async () => {
        const user = userEvent.setup()
        const props = getIntProps({ default: 10 })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)

        expect(input).toHaveDisplayValue("")
      })

      it.each([
        {
          description: "sets formatted value to raw input for valid INT",
          propsFactory: () => getIntProps({ default: 10 }),
          inputValue: "25",
          expected: "25",
        },
        {
          description: "sets formatted value to raw input for valid FLOAT",
          propsFactory: () => getFloatProps({ default: 10.0 }),
          inputValue: "25.75",
          expected: "25.75",
        },
        {
          description: "handles negative number input",
          propsFactory: () => getIntProps({ default: 10, min: -100 }),
          inputValue: "-25",
          expected: "-25",
        },
        {
          description: "handles decimal input for INT type",
          propsFactory: () => getIntProps({ default: 10 }),
          inputValue: "25.7",
          expected: "25",
        },
        {
          description: "handles very long number input",
          propsFactory: () => getIntProps({ default: 10 }),
          inputValue: "123456789012345",
          expected: "123456789012345",
        },
        {
          description: "handles leading zeros",
          propsFactory: () => getIntProps({ default: 10 }),
          inputValue: "007",
          expected: "7",
        },
        {
          description: "handles scientific notation input",
          propsFactory: () => getFloatProps({ default: 10.0, max: 10000 }),
          inputValue: "1.5e3",
          expected: "1500.00",
        },
      ])("$description", async ({ propsFactory, inputValue, expected }) => {
        const user = userEvent.setup()
        const props = propsFactory()
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, inputValue)
        await user.type(input, "{enter}")

        expect(input).toHaveDisplayValue(expected)
      })
    })

    describe("updateFromProtobuf formatting", () => {
      it("formats value when updating from protobuf with setValue=true", () => {
        const props = getIntProps({ default: 10, value: 25, setValue: true })
        render(<NumberInput {...props} />)

        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          "25"
        )
      })

      it("formats FLOAT value from protobuf with custom format", () => {
        const props = getFloatProps({
          default: 10.0,
          value: 25.123,
          setValue: true,
          format: "%0.2f",
        })
        render(<NumberInput {...props} />)

        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          "25.12"
        )
      })

      it("formats null value from protobuf", () => {
        const props = getIntProps({
          default: 10,
          value: null,
          setValue: true,
        })
        render(<NumberInput {...props} />)

        // When value is null but default exists, it uses the default
        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          "10"
        )
      })

      it("formats value with step from protobuf", () => {
        const props = getFloatProps({
          default: 10.0,
          value: 25.0,
          setValue: true,
          step: 0.01,
        })
        render(<NumberInput {...props} />)

        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          "25.00"
        )
      })
    })

    describe("Edge cases and special values", () => {
      it.each([
        {
          description: "handles very small decimal numbers",
          propsFactory: () =>
            getFloatProps({
              default: 0.000001,
              format: "%0.6f",
            }),
          expected: "0.000001",
        },
        {
          description: "handles very large numbers",
          propsFactory: () =>
            getIntProps({
              default: 999999999999,
            }),
          expected: "999999999999",
        },
        {
          description: "handles formatting with different data types",
          propsFactory: () =>
            getIntProps({
              default: 42,
              format: "%0.2f",
            }),
          expected: "42.00",
        },
      ])("$description", ({ propsFactory, expected }) => {
        const props = propsFactory()
        render(<NumberInput {...props} />)

        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          expected
        )
      })

      it("handles multiple decimal points gracefully", async () => {
        const user = userEvent.setup()
        const props = getFloatProps({ default: 10.0 })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "25.5.5")

        // HTML number inputs normalize multiple decimal points
        expect(input).toHaveDisplayValue("25.55")
      })

      it("handles form clearing with formatted values", () => {
        const props = getFloatProps({
          formId: "form",
          default: 42.123,
          format: "%0.2f",
        })
        props.widgetMgr.setFormSubmitBehaviors("form", true)

        render(<NumberInput {...props} />)

        // Submit the form to trigger clearing
        act(() => {
          props.widgetMgr.submitForm("form", undefined)
        })

        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          "42.12"
        )
      })

      it("handles step changes and reformatting", () => {
        const props = getFloatProps({
          default: 1.0,
          step: 0.1,
        })
        const { rerender } = render(<NumberInput {...props} />)

        // Initially formatted with 1 decimal place
        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          "1.0"
        )

        // Change step to require more precision
        const newProps = getFloatProps({
          default: 1.0,
          step: 0.001,
        })
        rerender(<NumberInput {...newProps} />)

        // Should automatically reformat with new step precision
        expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue(
          "1.000"
        )
      })

      it("handles rapid user input changes", async () => {
        const user = userEvent.setup()
        const props = getIntProps({ default: 10 })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")

        // Rapidly change values
        await user.clear(input)
        await user.type(input, "1")
        expect(input).toHaveDisplayValue("1")

        await user.type(input, "23")
        expect(input).toHaveDisplayValue("123")

        await user.keyboard("{backspace}{backspace}")
        expect(input).toHaveDisplayValue("1")
      })
    })

    describe("Typing behavior (FLOAT)", () => {
      it("does not reformat while focused when typing digits", async () => {
        const user = userEvent.setup()
        const props = getFloatProps({ default: 0.0, step: 0.01 })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "123")

        // Should show raw typed value without forcing decimal formatting yet
        expect(input).toHaveDisplayValue("123")
      })

      it("supports backspace correctly when typing a decimal value", async () => {
        const user = userEvent.setup()
        const props = getFloatProps({ default: 0.0 })
        render(<NumberInput {...props} />)

        const input = screen.getByTestId("stNumberInputField")
        await user.clear(input)
        await user.type(input, "12.3")
        expect(input).toHaveDisplayValue("12.3")

        await user.keyboard("{backspace}")
        expect(input).toHaveDisplayValue("12")
      })
    })
  })

  describe("Floating point precision", () => {
    // Note: Arithmetic correctness is tested in utils.test.ts.
    // These integration tests verify the component uses precise arithmetic
    // through different UI interaction paths.

    it("uses precise arithmetic via step buttons", async () => {
      const user = userEvent.setup()
      const props = getFloatProps({
        default: 0.1,
        step: 0.01,
        min: 0,
        max: 1,
      })
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      const stepUpButton = screen.getByTestId("stNumberInputStepUp")

      // One click is enough to verify integration - arithmetic tested in utils
      await user.click(stepUpButton)

      // Should be 0.11, not 0.11000000000000001
      expect(input).toHaveValue(0.11)
    })

    it("uses precise arithmetic via arrow keys", async () => {
      const user = userEvent.setup()
      const props = getFloatProps({
        default: 0.3,
        step: 0.1,
        min: 0,
        max: 1,
      })
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "{arrowdown}")

      // Should be 0.2, not 0.19999999999999998
      expect(input).toHaveValue(0.2)
    })

    it("maintains precision across mixed increment/decrement sequence", async () => {
      // This tests that precision is maintained when alternating operations,
      // which exercises the full component state cycle
      const user = userEvent.setup()
      const props = getFloatProps({
        default: 0.5,
        step: 0.01,
        min: 0,
        max: 1,
      })
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      const stepUpButton = screen.getByTestId("stNumberInputStepUp")
      const stepDownButton = screen.getByTestId("stNumberInputStepDown")

      await user.click(stepUpButton) // 0.51
      await user.click(stepUpButton) // 0.52
      await user.click(stepDownButton) // 0.51

      expect(input).toHaveValue(0.51)
    })
  })

  describe("disabled state", () => {
    it("disables the input field when disabled prop is true", () => {
      const props = { ...getIntProps(), disabled: true }
      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInputField")).toBeDisabled()
    })

    it("disables step up button when disabled prop is true", () => {
      const props = { ...getIntProps(), disabled: true }
      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInputStepUp")).toBeDisabled()
    })

    it("disables step down button when disabled prop is true", () => {
      const props = { ...getIntProps(), disabled: true }
      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInputStepDown")).toBeDisabled()
    })

    it("does not render clear button when disabled even with no default", () => {
      // clearable = isNullOrUndefined(default) && !disabled, so disabled prevents
      // the clear button from rendering.
      const props = { ...getProps({ default: null }), disabled: true }
      render(<NumberInput {...props} />)

      expect(
        screen.queryByTestId("stNumberInputClearButton")
      ).not.toBeInTheDocument()
    })
  })

  describe("accessibility", () => {
    it("applies aria-label from element.label to the input", () => {
      const props = getIntProps()
      render(<NumberInput {...props} />)

      // React Aria's TextField propagates aria-label to the inner input element.
      expect(screen.getByTestId("stNumberInputField")).toHaveAttribute(
        "aria-label",
        props.element.label
      )
    })

    it("applies aria-label='Increment' to step up button", () => {
      const props = getIntProps()
      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInputStepUp")).toHaveAttribute(
        "aria-label",
        "Increment"
      )
    })

    it("applies aria-label='Decrement' to step down button", () => {
      const props = getIntProps()
      render(<NumberInput {...props} />)

      expect(screen.getByTestId("stNumberInputStepDown")).toHaveAttribute(
        "aria-label",
        "Decrement"
      )
    })
  })

  describe("clear button (clearable widget)", () => {
    // clearable = true when element.default is null (no default set)
    const getClearableProps = (
      elementProps: Partial<NumberInputProto> = {}
    ): Props =>
      getProps({
        dataType: NumberInputProto.DataType.INT,
        default: null,
        min: 0,
        max: 100,
        ...elementProps,
      })

    it("does not render clear button when default is set (not clearable)", () => {
      const props = getIntProps({ default: 10 })
      render(<NumberInput {...props} />)

      expect(
        screen.queryByTestId("stNumberInputClearButton")
      ).not.toBeInTheDocument()
    })

    it("does not render clear button when clearable but input is empty", () => {
      // With default=null and no value typed yet, formattedValue is null → no button.
      const props = getClearableProps()
      render(<NumberInput {...props} />)

      expect(
        screen.queryByTestId("stNumberInputClearButton")
      ).not.toBeInTheDocument()
    })

    it("renders clear button when clearable and a value is present", async () => {
      const user = userEvent.setup()
      const props = getClearableProps()
      render(<NumberInput {...props} />)

      await user.type(screen.getByTestId("stNumberInputField"), "42")

      expect(
        screen.getByTestId("stNumberInputClearButton")
      ).toBeInTheDocument()
    })

    it("clicking clear button commits null and hides the button", async () => {
      const user = userEvent.setup()
      const props = getClearableProps()
      vi.spyOn(props.widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "42")
      await user.keyboard("{enter}") // commit so the clear button shows on a non-dirty input

      const clearButton = screen.getByTestId("stNumberInputClearButton")
      await user.click(clearButton)

      expect(input).toHaveDisplayValue("")
      expect(
        screen.queryByTestId("stNumberInputClearButton")
      ).not.toBeInTheDocument()
      expect(props.widgetMgr.setDoubleValue).toHaveBeenLastCalledWith(
        props.element.id,
        null,
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("pressing Escape when clearable clears the value", async () => {
      const user = userEvent.setup()
      const props = getClearableProps()
      vi.spyOn(props.widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "42")
      await user.keyboard("{enter}") // commit the value first

      // Now press Escape to clear
      await user.click(input)
      await user.keyboard("{Escape}")

      expect(input).toHaveDisplayValue("")
      expect(props.widgetMgr.setDoubleValue).toHaveBeenLastCalledWith(
        props.element.id,
        null,
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("Escape does not clear when widget has a default (not clearable)", async () => {
      const user = userEvent.setup()
      const props = getIntProps({ default: 10 })
      vi.spyOn(props.widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      await user.click(input)
      await user.keyboard("{Escape}")

      // Should remain at default value
      expect(input).toHaveValue(10)
    })
  })

  describe("required", () => {
    const getRequiredEmptyProps = (
      elementProps: Partial<NumberInputProto> = {},
      widgetProps: Partial<Props> = {}
    ): Props =>
      getIntProps(
        {
          default: null,
          required: true,
          ...elementProps,
        },
        widgetProps
      )

    it("does not show a required error on initial render", () => {
      render(<NumberInput {...getRequiredEmptyProps()} />)

      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      expect(
        screen.queryByTestId("stTooltipErrorHoverTarget")
      ).not.toBeInTheDocument()
    })

    it("sets aria-required only when required is true", () => {
      const { unmount } = render(<NumberInput {...getRequiredEmptyProps()} />)
      expect(screen.getByTestId("stNumberInputField")).toHaveAttribute(
        "aria-required",
        "true"
      )
      unmount()

      render(<NumberInput {...getIntProps({ required: false })} />)
      expect(screen.getByTestId("stNumberInputField")).not.toHaveAttribute(
        "aria-required"
      )
    })

    it("shows the required marker when the label is visible", () => {
      render(<NumberInput {...getRequiredEmptyProps()} />)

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
          <NumberInput
            {...getRequiredEmptyProps({
              labelVisibility: { value },
            })}
          />
        )

        expect(
          screen.queryByTestId("stWidgetLabelRequired")
        ).not.toBeInTheDocument()
        expect(screen.getByTestId("stNumberInputField")).toHaveAttribute(
          "aria-required",
          "true"
        )
      }
    )

    it.each(["blur", "Enter"] as const)(
      "blocks empty %s commits outside a form",
      async commitVia => {
        const user = userEvent.setup()
        const props = getRequiredEmptyProps()
        const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")
        render(<NumberInput {...props} />)
        setDoubleValueSpy.mockClear()

        const input = screen.getByTestId("stNumberInputField")
        await user.type(input, "5")
        await user.clear(input)
        if (commitVia === "blur") {
          await user.click(document.body)
        } else {
          await user.keyboard("{Enter}")
        }

        expect(setDoubleValueSpy).not.toHaveBeenCalledWith(
          props.element.id,
          null,
          expect.anything()
        )
        expect(screen.getByTestId("stTooltipErrorHoverTarget")).toBeVisible()
        expect(input).toHaveAttribute("aria-invalid", "true")
        expect(screen.getByRole("alert")).toHaveTextContent(
          "This field is required."
        )
        expect(screen.getByRole("alert")).not.toHaveTextContent("Error:")
        expect(input).toHaveAttribute("aria-required", "true")
        expect(input).toHaveDisplayValue("")
      }
    )

    it("does not show a required error on unedited empty blur", async () => {
      const user = userEvent.setup()
      render(<NumberInput {...getRequiredEmptyProps()} />)

      await user.click(screen.getByTestId("stNumberInputField"))
      await user.click(document.body)

      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      expect(
        screen.queryByTestId("stTooltipErrorHoverTarget")
      ).not.toBeInTheDocument()
    })

    it("treats 0 as a non-empty value", async () => {
      const user = userEvent.setup()
      const props = getRequiredEmptyProps()
      const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)
      setDoubleValueSpy.mockClear()

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "0")
      await user.click(document.body)

      expect(setDoubleValueSpy).toHaveBeenCalledWith(
        props.element.id,
        0,
        expect.anything()
      )
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      expect(input).toHaveDisplayValue("0")
    })

    it("reverts to default when committing empty if default is set, even when required", async () => {
      const user = userEvent.setup()
      const props = getIntProps({ required: true, default: 10 })
      const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)
      setDoubleValueSpy.mockClear()

      const input = screen.getByTestId("stNumberInputField")
      await user.clear(input)
      await user.keyboard("{Enter}")

      expect(input).toHaveDisplayValue("10")
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      // The default fallback equals the committed value, so nothing is written.
      expect(setDoubleValueSpy).not.toHaveBeenCalled()
    })

    it.each([
      ["outside a form", {}],
      ["inside a form", { formId: "form" }],
    ])(
      "does not render clear button when required %s",
      async (_where, formProps) => {
        const user = userEvent.setup()
        const props = getRequiredEmptyProps(formProps)
        render(<NumberInput {...props} />)

        await user.type(screen.getByTestId("stNumberInputField"), "42")

        expect(
          screen.queryByTestId("stNumberInputClearButton")
        ).not.toBeInTheDocument()
      }
    )

    it("still shows the clear button when required is false and default is null", async () => {
      const user = userEvent.setup()
      const props = getIntProps({ default: null, required: false })
      render(<NumberInput {...props} />)

      await user.type(screen.getByTestId("stNumberInputField"), "42")

      expect(
        screen.getByTestId("stNumberInputClearButton")
      ).toBeInTheDocument()
    })

    it("Escape does not clear when required", async () => {
      const user = userEvent.setup()
      const props = getRequiredEmptyProps()
      const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "42")
      await user.keyboard("{Enter}")
      setDoubleValueSpy.mockClear()

      await user.click(input)
      await user.keyboard("{Escape}")

      expect(input).toHaveDisplayValue("42")
      expect(setDoubleValueSpy).not.toHaveBeenCalledWith(
        props.element.id,
        null,
        expect.anything()
      )
    })

    it("keyboard emptying still allowed and then blocked on commit", async () => {
      const user = userEvent.setup()
      const props = getRequiredEmptyProps()
      const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "5")
      await user.keyboard("{Enter}")
      setDoubleValueSpy.mockClear()

      await user.clear(input)
      expect(input).toHaveDisplayValue("")

      await user.click(document.body)

      expect(setDoubleValueSpy).not.toHaveBeenCalled()
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This field is required."
      )
    })

    it("does not show a required error on empty blur inside a form", async () => {
      const user = userEvent.setup()
      const props = getRequiredEmptyProps({ formId: "form" })
      const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)
      setDoubleValueSpy.mockClear()

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "5")
      await user.click(document.body)
      await user.clear(input)
      await user.click(document.body)

      expect(setDoubleValueSpy).toHaveBeenLastCalledWith(
        props.element.id,
        null,
        expect.anything()
      )
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    })

    it("registers a form validator for required", () => {
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      const props = getRequiredEmptyProps({ formId: "form" }, { widgetMgr })
      render(<NumberInput {...props} />)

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
      const amountProps = getRequiredEmptyProps(
        { id: "required-amount", formId: "form", label: "Amount" },
        { widgetMgr }
      )
      const countProps = getRequiredEmptyProps(
        { id: "required-count", formId: "form", label: "Count" },
        { widgetMgr }
      )
      render(
        <>
          <NumberInput {...amountProps} />
          <NumberInput {...countProps} />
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
      expect(screen.getAllByTestId("stTooltipErrorHoverTarget")).toHaveLength(
        2
      )
    })

    it("does not clear widget values when a required form submit fails", async () => {
      const user = userEvent.setup()
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      widgetMgr.setFormSubmitBehaviors("form", true)
      const props = getRequiredEmptyProps({ formId: "form" }, { widgetMgr })
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "5")
      await user.clear(input)
      act(() => {
        widgetMgr.submitForm("form", undefined)
      })

      expect(sendRerunBackMsg).not.toHaveBeenCalled()
      expect(input).toHaveDisplayValue("")
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This field is required."
      )
    })

    it("deregisters the form submit validator on unmount", () => {
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      const props = getRequiredEmptyProps({ formId: "form" }, { widgetMgr })
      const { unmount } = render(<NumberInput {...props} />)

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

    it("required takes precedence over range when empty", async () => {
      const user = userEvent.setup()
      const props = getRequiredEmptyProps({
        min: 1,
        max: 10,
        hasMin: true,
        hasMax: true,
      })
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "5")
      await user.clear(input)
      await user.click(document.body)

      expect(screen.getByRole("alert")).toHaveTextContent(
        "This field is required."
      )
      expect(screen.getByRole("alert")).not.toHaveTextContent("range")
    })

    it("shows range copy for an out-of-range number when required", async () => {
      const user = userEvent.setup()
      const props = getRequiredEmptyProps({
        min: 0,
        max: 10,
        hasMin: true,
        hasMax: true,
      })
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "99")
      await user.click(document.body)

      expect(screen.getByRole("alert")).toHaveTextContent(
        "Number is outside the allowed range."
      )
      expect(screen.getByRole("alert")).not.toHaveTextContent(
        "This field is required."
      )
    })

    it("clears a leftover required error when required is turned off", async () => {
      const user = userEvent.setup()
      const props = getRequiredEmptyProps()
      const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")
      const { rerender } = render(<NumberInput {...props} />)
      setDoubleValueSpy.mockClear()

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "5")
      await user.clear(input)
      await user.click(document.body)
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This field is required."
      )

      const updatedElement = NumberInputProto.create({
        ...props.element,
        required: false,
      })
      rerender(<NumberInput {...props} element={updatedElement} />)

      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      expect(
        screen.queryByTestId("stTooltipErrorHoverTarget")
      ).not.toBeInTheDocument()
      expect(input).not.toHaveAttribute("aria-invalid")
      expect(input).not.toHaveAttribute("aria-required")

      await user.type(input, "3")
      await user.click(document.body)
      await user.clear(input)
      await user.click(document.body)
      expect(setDoubleValueSpy).toHaveBeenLastCalledWith(
        props.element.id,
        null,
        expect.anything()
      )
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    })

    it("does not resurrect a leftover required error when required is turned back on", async () => {
      const user = userEvent.setup()
      const props = getRequiredEmptyProps()
      const { rerender } = render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "5")
      await user.clear(input)
      await user.click(document.body)
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This field is required."
      )

      rerender(
        <NumberInput
          {...props}
          element={NumberInputProto.create({
            ...props.element,
            required: false,
          })}
        />
      )
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()

      rerender(<NumberInput {...props} />)

      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      expect(
        screen.queryByTestId("stTooltipErrorHoverTarget")
      ).not.toBeInTheDocument()
      expect(input).not.toHaveAttribute("aria-invalid")
    })

    it("clears a leftover required error after a programmatic refill", () => {
      const props = getRequiredEmptyProps({
        formId: "form",
        id: "required-refill",
      })
      const { rerender } = render(<NumberInput {...props} />)

      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This field is required."
      )

      rerender(
        <NumberInput
          {...props}
          element={NumberInputProto.create({
            ...props.element,
            setValue: true,
            value: 3,
          })}
        />
      )

      expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue("3")
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      expect(
        screen.queryByTestId("stTooltipErrorHoverTarget")
      ).not.toBeInTheDocument()
      expect(screen.getByTestId("stNumberInputField")).not.toHaveAttribute(
        "aria-invalid"
      )
    })

    it("does not show a leftover required error after a programmatic fill-then-clear", () => {
      const props = getRequiredEmptyProps({
        formId: "form",
        id: "required-fill-clear",
      })
      const { rerender } = render(<NumberInput {...props} />)

      act(() => {
        props.widgetMgr.submitForm("form", undefined)
      })
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This field is required."
      )

      rerender(
        <NumberInput
          {...props}
          element={NumberInputProto.create({
            ...props.element,
            setValue: true,
            value: 3,
          })}
        />
      )
      expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue("3")
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()

      rerender(
        <NumberInput
          {...props}
          element={NumberInputProto.create({
            ...props.element,
            setValue: true,
            value: null,
          })}
        />
      )

      expect(screen.getByTestId("stNumberInputField")).toHaveDisplayValue("")
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      expect(
        screen.queryByTestId("stTooltipErrorHoverTarget")
      ).not.toBeInTheDocument()
      expect(screen.getByTestId("stNumberInputField")).not.toHaveAttribute(
        "aria-invalid"
      )
    })

    it("keeps the last accepted ignore pending value when a required empty commit is blocked", async () => {
      const user = userEvent.setup()
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      const props = getRequiredEmptyProps({ ignoreRerun: true }, { widgetMgr })
      const setDoubleValueSpy = vi.spyOn(widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)
      setDoubleValueSpy.mockClear()

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "5")
      await user.keyboard("{Enter}")
      expect(setDoubleValueSpy).toHaveBeenCalledWith(props.element.id, 5, {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      })

      await user.clear(input)
      await user.click(document.body)

      expect(setDoubleValueSpy).not.toHaveBeenCalledWith(
        props.element.id,
        null,
        expect.anything()
      )
      expect(widgetMgr.getDoubleValue(props.element)).toBe(5)
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This field is required."
      )
      expect(sendRerunBackMsg).not.toHaveBeenCalled()
    })

    it("does not write null on a blocked empty commit when queryParamKey is set", async () => {
      const user = userEvent.setup()
      const props = getRequiredEmptyProps({ queryParamKey: "amount" })
      const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)
      setDoubleValueSpy.mockClear()

      const input = screen.getByTestId("stNumberInputField")
      await user.type(input, "5")
      await user.keyboard("{Enter}")
      setDoubleValueSpy.mockClear()

      await user.clear(input)
      await user.click(document.body)

      expect(setDoubleValueSpy).not.toHaveBeenCalledWith(
        props.element.id,
        null,
        expect.anything()
      )
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This field is required."
      )
    })
  })

  describe("form submit validation", () => {
    it("does not rewrite an untouched %0.2f value on form submit", () => {
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      const props = getFloatProps(
        {
          formId: "form",
          default: 0.075,
          format: "%0.2f",
          min: 0,
          max: 1,
          hasMin: true,
          hasMax: true,
        },
        { widgetMgr }
      )
      const setDoubleValueSpy = vi.spyOn(widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)
      setDoubleValueSpy.mockClear()

      act(() => {
        widgetMgr.submitForm("form", undefined)
      })

      expect(sendRerunBackMsg).toHaveBeenCalled()
      expect(setDoubleValueSpy).not.toHaveBeenCalled()
      expect(widgetMgr.getDoubleValue(props.element)).toBe(0.075)
    })

    it("blocks form submit click for an out-of-range value when not required", async () => {
      const user = userEvent.setup()
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      const props = getIntProps(
        {
          formId: "form",
          required: false,
          min: 0,
          max: 10,
          hasMin: true,
          hasMax: true,
        },
        { widgetMgr }
      )
      render(<NumberInput {...props} />)

      const input = screen.getByTestId("stNumberInputField")
      await user.clear(input)
      await user.type(input, "99")
      act(() => {
        widgetMgr.submitForm("form", undefined)
      })

      expect(sendRerunBackMsg).not.toHaveBeenCalled()
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Number is outside the allowed range."
      )
      expect(screen.getByRole("alert")).not.toHaveTextContent(
        "This field is required."
      )
    })
  })
})

describe("NumberInput query param binding", () => {
  it("registers query param binding on mount when queryParamKey is set", () => {
    const props = getIntProps({ queryParamKey: "my_number" })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<NumberInput {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_number",
      "double_value",
      props.element.default,
      false,
      undefined
    )
  })

  it("unregisters query param binding on unmount", () => {
    const props = getIntProps({ queryParamKey: "my_number" })
    const unregisterSpy = vi.spyOn(
      props.widgetMgr,
      "unregisterQueryParamBinding"
    )

    const { unmount } = render(<NumberInput {...props} />)

    // Clear any calls from React Strict Mode's initial mount/unmount/remount cycle
    unregisterSpy.mockClear()

    unmount()

    expect(props.widgetMgr.unregisterQueryParamBinding).toHaveBeenCalledWith(
      props.element.id
    )
  })

  it("does not register query param binding when queryParamKey is not set", () => {
    const props = getIntProps()
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<NumberInput {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).not.toHaveBeenCalled()
  })

  it("registers with float default value", () => {
    const props = getProps({
      queryParamKey: "my_float",
      dataType: NumberInputProto.DataType.FLOAT,
      default: 3.14,
    })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<NumberInput {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_float",
      "double_value",
      3.14,
      false,
      undefined
    )
  })

  it("registers with clearable=true when no default", () => {
    const props = getProps({
      queryParamKey: "my_number",
      default: null,
    })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<NumberInput {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_number",
      "double_value",
      null,
      true,
      undefined
    )
  })
})

describe("on_change='ignore' mode", () => {
  beforeEach(() => {
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [250],
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  // WidgetStateManager reaches sendRerunBackMsg via scheduleFlush → setTimeout(0).
  async function flushScheduledRerun(): Promise<void> {
    await act(async () => {
      await new Promise(resolve => {
        setTimeout(resolve, 0)
      })
    })
  }

  it("passes triggerRerun: false when ignoreRerun is true", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getIntProps({ ignoreRerun: true }, { widgetMgr })
    const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")

    render(<NumberInput {...props} />)
    setDoubleValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const input = screen.getByTestId("stNumberInputField")
    await user.clear(input)
    await user.type(input, "30")
    await user.keyboard("{enter}")

    expect(setDoubleValueSpy).toHaveBeenLastCalledWith(props.element.id, 30, {
      formId: props.element.formId,
      fragmentId: undefined,
      fromUser: true,
      triggerRerun: false,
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
    const props = getIntProps({ ignoreRerun: false }, { widgetMgr })
    const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")

    render(<NumberInput {...props} />)
    setDoubleValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const input = screen.getByTestId("stNumberInputField")
    await user.clear(input)
    await user.type(input, "30")
    await user.keyboard("{enter}")

    expect(setDoubleValueSpy).toHaveBeenLastCalledWith(props.element.id, 30, {
      formId: props.element.formId,
      fragmentId: undefined,
      fromUser: true,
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
    const props = getIntProps(
      {
        ignoreRerun: true,
        formId: "testForm",
      },
      { widgetMgr }
    )
    const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")

    render(<NumberInput {...props} />)
    setDoubleValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await user.click(screen.getByTestId("stNumberInputStepUp"))

    expect(setDoubleValueSpy).toHaveBeenLastCalledWith(props.element.id, 11, {
      formId: "testForm",
      fragmentId: undefined,
      fromUser: true,
      triggerRerun: false,
    })
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(widgetMgr.getDoubleValue(props.element)).toBe(11)
  })

  it("does not commit on keystroke outside a form when ignoreRerun is true", async () => {
    const user = userEvent.setup()
    const props = getIntProps({ ignoreRerun: true })
    const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")

    render(<NumberInput {...props} />)
    setDoubleValueSpy.mockClear()

    const input = screen.getByTestId("stNumberInputField")
    await user.clear(input)
    await user.type(input, "12")

    expect(setDoubleValueSpy).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false when step up is clicked", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getIntProps({ ignoreRerun: true }, { widgetMgr })
    const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")

    render(<NumberInput {...props} />)
    setDoubleValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await user.click(screen.getByTestId("stNumberInputStepUp"))

    expect(setDoubleValueSpy).toHaveBeenLastCalledWith(props.element.id, 11, {
      formId: props.element.formId,
      fragmentId: undefined,
      fromUser: true,
      triggerRerun: false,
    })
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
        dataType: NumberInputProto.DataType.INT,
        default: null,
        min: 0,
        max: 100,
        ignoreRerun: true,
      },
      { widgetMgr }
    )
    const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")

    render(<NumberInput {...props} />)
    setDoubleValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const input = screen.getByTestId("stNumberInputField")
    await user.type(input, "42")
    expect(setDoubleValueSpy).not.toHaveBeenCalled()
    // Commit 42 first: clearing an uncommitted edit over null is not a change.
    await user.keyboard("{Enter}")

    await user.click(screen.getByTestId("stNumberInputClearButton"))

    expect(setDoubleValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      null,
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

  it("passes triggerRerun: false for FLOAT commits", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getFloatProps({ ignoreRerun: true }, { widgetMgr })
    const setDoubleValueSpy = vi.spyOn(props.widgetMgr, "setDoubleValue")

    render(<NumberInput {...props} />)
    setDoubleValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const input = screen.getByTestId("stNumberInputField")
    await user.clear(input)
    await user.type(input, "12.5")
    await user.tab()

    expect(setDoubleValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      12.5,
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

describe("NumberInput no-op interactions", () => {
  beforeEach(() => {
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [250],
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  async function flushScheduledRerun(): Promise<void> {
    await act(async () => {
      await new Promise(resolve => {
        setTimeout(resolve, 0)
      })
    })
  }

  it.each([
    ["Tab", "5"],
    ["Enter", "5"],
    ["Tab", "05"],
  ])(
    "does not commit or rerun when %s commits a retyped %s over 5",
    async (key, typed) => {
      const user = userEvent.setup()
      const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
      const props = getIntProps({ default: 5 }, { widgetMgr })
      const setDoubleValueSpy = vi.spyOn(widgetMgr, "setDoubleValue")
      render(<NumberInput {...props} />)
      setDoubleValueSpy.mockClear()

      const input = screen.getByTestId("stNumberInputField")
      await user.clear(input)
      await user.type(input, typed)
      await user.keyboard(`{${key}}`)

      expect(input).toHaveValue(5)
      expect(setDoubleValueSpy).not.toHaveBeenCalled()
      await flushScheduledRerun()
      expect(sendRerunBackMsg).not.toHaveBeenCalled()
    }
  )

  it("does not commit or rerun a float edit that parses to the committed number", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getFloatProps({ default: 5 }, { widgetMgr })
    const setDoubleValueSpy = vi.spyOn(widgetMgr, "setDoubleValue")
    render(<NumberInput {...props} />)
    setDoubleValueSpy.mockClear()

    const input = screen.getByTestId("stNumberInputField")
    await user.clear(input)
    await user.type(input, "5.0")
    await user.keyboard("{Enter}")

    expect(setDoubleValueSpy).not.toHaveBeenCalled()
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("does not commit or rerun Escape on an empty clearable field", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getIntProps({ default: null }, { widgetMgr })
    const setDoubleValueSpy = vi.spyOn(widgetMgr, "setDoubleValue")
    render(<NumberInput {...props} />)
    setDoubleValueSpy.mockClear()

    const input = screen.getByTestId("stNumberInputField")
    await user.click(input)
    await user.keyboard("{Escape}")

    expect(input).toHaveDisplayValue("")
    expect(setDoubleValueSpy).not.toHaveBeenCalled()
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("commits and reruns an edit that changes the number", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    const props = getIntProps({ default: 5 }, { widgetMgr })
    const setDoubleValueSpy = vi.spyOn(widgetMgr, "setDoubleValue")
    render(<NumberInput {...props} />)
    setDoubleValueSpy.mockClear()

    const input = screen.getByTestId("stNumberInputField")
    await user.clear(input)
    await user.type(input, "6")
    await user.tab()

    expect(setDoubleValueSpy).toHaveBeenCalledWith(props.element.id, 6, {
      formId: props.element.formId,
      fragmentId: undefined,
      fromUser: true,
    })
    await flushScheduledRerun()
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
  })

  it("still submits the form on Enter when the number is unchanged", async () => {
    const user = userEvent.setup()
    const { sendRerunBackMsg, widgetMgr } = createFormWidgetMgr()
    vi.spyOn(widgetMgr, "allowFormEnterToSubmit").mockReturnValue(true)
    const submitFormSpy = vi.spyOn(widgetMgr, "submitForm")
    const props = getIntProps({ default: 5, formId: "form" }, { widgetMgr })
    render(<NumberInput {...props} />)

    const input = screen.getByTestId("stNumberInputField")
    await user.clear(input)
    await user.type(input, "5")
    await user.keyboard("{Enter}")

    expect(submitFormSpy).toHaveBeenCalledWith("form", undefined)
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
    expect(widgetMgr.getDoubleValue(props.element)).toBe(5)
  })
})
