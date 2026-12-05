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

import {
  ButtonGroup as ButtonGroupProto,
  LabelVisibility as LabelVisibilityProto,
  streamlit,
} from "@streamlit/protobuf"

import {
  FlexContext,
  type IFlexContext,
} from "~lib/components/core/Layout/FlexContext"
import { Direction } from "~lib/components/core/Layout/utils"
import { render } from "~lib/test_util"
import { type FormsData, WidgetStateManager } from "~lib/WidgetStateManager"

import ButtonGroup, { type Props } from "./ButtonGroup"

const materialIconNames = ["icon", "icon_2", "icon_3", "icon_4"]
const defaultSelectedIndex = 2

/** Asserts that a button is visually selected (data-selected attribute present) or not. */
const expectHighlightStyle = (
  element: HTMLElement,
  should_exist = true
): void => {
  if (should_exist) {
    expect(element).toHaveAttribute("data-selected")
  } else {
    expect(element).not.toHaveAttribute("data-selected")
  }
}

/**
 * Returns all <button> elements within the stButtonGroup container.
 * React Aria renders ToggleButton as role="radio" (single-select) or
 * role="checkbox" (multi-select), so querying by role="button" won't work.
 * We query actual <button> DOM elements instead.
 */
const getButtonGroupButtons = (): HTMLElement[] => {
  const buttonGroupWidget = screen.getByTestId("stButtonGroup")
  return Array.from(buttonGroupWidget.querySelectorAll("button"))
}

// options where content is only a material icon
const materialIconOnlyOptions = [
  ButtonGroupProto.Option.create({
    contentIcon: `:material/${materialIconNames[0]}:`,
  }),
  ButtonGroupProto.Option.create({
    contentIcon: `:material/${materialIconNames[1]}:`,
  }),
  ButtonGroupProto.Option.create({
    contentIcon: `:material/${materialIconNames[2]}:`,
  }),
  ButtonGroupProto.Option.create({
    contentIcon: `:material/${materialIconNames[3]}:`,
  }),
]

const options = [
  ButtonGroupProto.Option.create({
    content: `Some text: ${materialIconNames[0]}:`,
    contentIcon: "🔥",
  }),
  ButtonGroupProto.Option.create({
    content: `Some other text: ${materialIconNames[1]}:`,
    contentIcon: `:material/${materialIconNames[1]}:`,
  }),
]

const getProps = (
  elementProps: Partial<ButtonGroupProto> = {},
  widgetProps: Partial<Props> = {}
): Props => ({
  element: ButtonGroupProto.create({
    id: "1",
    clickMode: ButtonGroupProto.ClickMode.SINGLE_SELECT,
    default: [defaultSelectedIndex],
    disabled: false,
    label: "My ButtonGroup label",
    options: [...materialIconOnlyOptions, ...options],
    style: ButtonGroupProto.Style.SEGMENTED_CONTROL,
    ...elementProps,
  }),
  disabled: false,
  widgetMgr: new WidgetStateManager({
    sendRerunBackMsg: vi.fn(),
    formsDataChanged: vi.fn(),
  }),
  widthConfig: {
    useContent: true,
  },
  ...widgetProps,
})
const EXPECTED_BUTTONS_LENGTH = materialIconOnlyOptions.length + options.length

describe("ButtonGroup widget", () => {
  it("renders without crashing", () => {
    const props = getProps()
    render(<ButtonGroup {...props} />)

    const buttonGroupWidget = screen.getByTestId("stButtonGroup")
    expect(buttonGroupWidget).toBeInTheDocument()
    expect(buttonGroupWidget).toHaveClass("stButtonGroup")
  })

  it("option-children with material-icon render correctly", () => {
    const props = getProps({ default: [], options: materialIconOnlyOptions })
    render(<ButtonGroup {...props} />)

    const buttons = getButtonGroupButtons()
    expect(buttons).toHaveLength(materialIconOnlyOptions.length)
    buttons.forEach((button, index) => {
      expect(button).toHaveAttribute("data-variant", "segmented_control")
      const icon = within(button).getByTestId("stIconMaterial")
      expect(icon.textContent).toContain(materialIconNames[index])
    })
  })

  it("option-children with contentIcon render correctly", () => {
    const props = getProps({
      default: [],
      options: options,
      style: ButtonGroupProto.Style.SEGMENTED_CONTROL,
    })
    render(<ButtonGroup {...props} />)

    const buttonGroupWidget = screen.getByTestId("stButtonGroup")
    const buttons = Array.from(buttonGroupWidget.querySelectorAll("button"))
    expect(buttons).toHaveLength(options.length)

    let button = buttons[0]
    expect(button).toHaveAttribute("data-variant", "segmented_control")
    let text = within(button).getByTestId("stMarkdownContainer")
    expect(text.textContent).toContain(materialIconNames[0])
    let icon = within(button).getByTestId("stIconEmoji")
    expect(icon.textContent).toContain("🔥")

    button = buttons[1]
    expect(button).toHaveAttribute("data-variant", "segmented_control")
    text = within(button).getByTestId("stMarkdownContainer")
    expect(text.textContent).toContain(materialIconNames[1])
    icon = within(button).getByTestId("stIconMaterial")
    expect(icon.textContent).toContain(materialIconNames[1])
  })

  it("ignores negative and out-of-range default indexes", () => {
    const props = getProps({ default: [-1, 99] })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<ButtonGroup {...props} />)

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      [],
      { formId: props.element.formId, fragmentId: undefined, fromUser: false }
    )
  })

  it("sets widget value on mount", () => {
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<ButtonGroup {...props} />)
    // defaultSelectedIndex=2 corresponds to `:material/icon_3:`
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      [`:material/${materialIconNames[defaultSelectedIndex]}:`],
      { formId: props.element.formId, fragmentId: undefined, fromUser: false }
    )
  })

  describe("ButtonGroup props should work", () => {
    it("renders with empty options", () => {
      const props = getProps({ default: [], options: [] })
      render(<ButtonGroup {...props} />)

      const buttonGroup = screen.getByTestId("stButtonGroup")
      expect(buttonGroup).toBeInTheDocument()
      const buttons = Array.from(buttonGroup.querySelectorAll("button"))
      expect(buttons).toHaveLength(0)
    })

    it("onClick prop for single select", async () => {
      const user = userEvent.setup()
      const props = getProps()
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<ButtonGroup {...props} />)

      const buttons = getButtonGroupButtons()
      expect(buttons).toHaveLength(EXPECTED_BUTTONS_LENGTH)
      // defaultSelectedIndex=2 corresponds to `:material/icon_3:`
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [`:material/${materialIconNames[defaultSelectedIndex]}:`],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: false,
        }
      )
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(1)

      // click element at index 1 to select it
      await user.click(buttons[1])
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [`:material/${materialIconNames[1]}:`],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(2)

      // click element at index 0 to select it
      await user.click(getButtonGroupButtons()[0])
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [`:material/${materialIconNames[0]}:`],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(3)

      // click on same button does deselect it
      await user.click(getButtonGroupButtons()[0])
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(4)
    })

    it("onClick prop for multi select", async () => {
      const user = userEvent.setup()
      const props = getProps({
        clickMode: ButtonGroupProto.ClickMode.MULTI_SELECT,
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<ButtonGroup {...props} />)

      const buttons = getButtonGroupButtons()
      // defaultSelectedIndex=2 corresponds to `:material/icon_3:`
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [`:material/${materialIconNames[defaultSelectedIndex]}:`],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: false,
        }
      )

      await user.click(buttons[1])
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [
          `:material/${materialIconNames[defaultSelectedIndex]}:`,
          `:material/${materialIconNames[1]}:`,
        ],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )

      await user.click(getButtonGroupButtons()[0])
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [
          `:material/${materialIconNames[defaultSelectedIndex]}:`,
          `:material/${materialIconNames[1]}:`,
          `:material/${materialIconNames[0]}:`,
        ],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )

      // unselect the second button
      await user.click(getButtonGroupButtons()[1])
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [
          `:material/${materialIconNames[defaultSelectedIndex]}:`,
          `:material/${materialIconNames[0]}:`,
        ],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("passes fragmentId to onClick prop", async () => {
      const user = userEvent.setup()
      const props = getProps(
        {},
        {
          fragmentId: "myFragmentId",
        }
      )
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<ButtonGroup {...props} />)

      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [`:material/${materialIconNames[defaultSelectedIndex]}:`],
        {
          formId: props.element.formId,
          fragmentId: "myFragmentId",
          fromUser: false,
        }
      )

      const button = getButtonGroupButtons()[0]
      await user.click(button)
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [`:material/${materialIconNames[0]}:`],
        {
          formId: props.element.formId,
          fragmentId: "myFragmentId",
          fromUser: true,
        }
      )
    })

    it("can be disabled", () => {
      const props = getProps({}, { disabled: true })
      render(<ButtonGroup {...props} />)

      const buttons = getButtonGroupButtons()
      expect(buttons).toHaveLength(EXPECTED_BUTTONS_LENGTH)
      buttons.forEach(button => {
        expect(button).toBeDisabled()
      })
    })

    it("sets widget value on update", () => {
      // Use rawValues with string values instead of value with indices
      const props = getProps({
        rawValues: [`:material/${materialIconNames[3]}:`],
        setValue: true,
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<ButtonGroup {...props} />)
      const buttons = getButtonGroupButtons()
      expectHighlightStyle(buttons[3])
      expectHighlightStyle(buttons[defaultSelectedIndex], false)

      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [`:material/${materialIconNames[3]}:`],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: false,
        }
      )
    })

    it("renders correct pills button style", () => {
      const props = getProps({
        default: [],
        options: options,
        style: ButtonGroupProto.Style.PILLS,
      })
      render(<ButtonGroup {...props} />)

      const buttons = getButtonGroupButtons()
      expect(buttons).toHaveLength(options.length)
      buttons.forEach(button => {
        expect(button).toHaveAttribute("data-variant", "pills")
      })
    })

    it("renders correct segmented control button style", () => {
      const props = getProps({
        default: [],
        options: options,
        style: ButtonGroupProto.Style.SEGMENTED_CONTROL,
      })
      render(<ButtonGroup {...props} />)

      const buttons = getButtonGroupButtons()
      expect(buttons).toHaveLength(options.length)
      buttons.forEach(button => {
        expect(button).toHaveAttribute("data-variant", "segmented_control")
      })
    })

    it("renders a label", () => {
      const props = getProps()
      render(<ButtonGroup {...props} />)

      const widgetLabel = screen.queryByText(`${props.element.label}`)
      expect(widgetLabel).toBeInTheDocument()
    })

    it("passes labelVisibility prop correctly when hidden", () => {
      const props = getProps({
        labelVisibility: {
          value: LabelVisibilityProto.LabelVisibilityOptions.HIDDEN,
        },
      })
      render(<ButtonGroup {...props} />)
      expect(screen.getByTestId("stWidgetLabel")).toHaveStyle(
        "visibility: hidden"
      )
    })

    it("passes labelVisibility prop correctly when collapsed", () => {
      const props = getProps({
        labelVisibility: {
          value: LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED,
        },
      })
      render(<ButtonGroup {...props} />)
      expect(screen.getByTestId("stWidgetLabel")).toHaveStyle("display: none")
    })

    it("renders help prop correctly", async () => {
      const user = userEvent.setup()
      const props = getProps({
        help: "help text",
      })
      render(<ButtonGroup {...props} />)
      const tooltip = screen.getByTestId("stTooltipHoverTarget")
      expect(tooltip).toBeInTheDocument()

      await user.hover(tooltip)
      const helpText = await screen.findByText("help text")
      expect(helpText).toBeInTheDocument()
    })

    // eslint-disable-next-line vitest/expect-expect
    it("visualizes only selected option", async () => {
      const user = userEvent.setup()
      const props = getProps()
      render(<ButtonGroup {...props} />)

      await user.click(getButtonGroupButtons()[0])
      const buttons = getButtonGroupButtons()
      expectHighlightStyle(buttons[0])
      expectHighlightStyle(buttons[1], false)
      expectHighlightStyle(buttons[2], false)
    })

    it("shows icons with correct size for segmented control ButtonGroup", () => {
      const props = getProps({
        default: [],
        options: materialIconOnlyOptions,
        style: ButtonGroupProto.Style.SEGMENTED_CONTROL,
      })
      render(<ButtonGroup {...props} />)
      const buttons = getButtonGroupButtons()
      buttons.forEach((button, index) => {
        expect(button).toHaveAttribute("data-variant", "segmented_control")
        const icon = within(button).getByTestId("stIconMaterial")
        expect(icon.textContent).toContain(materialIconNames[index])
        expect(icon).toHaveStyle("width: 1rem")
      })
    })
  })

  it("resets its value when form is cleared", async () => {
    const user = userEvent.setup()
    // Create a widget in a clearOnSubmit form
    const props = getProps({
      formId: "form",
      clickMode: ButtonGroupProto.ClickMode.MULTI_SELECT,
    })
    props.widgetMgr.setFormSubmitBehaviors("form", true)

    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<ButtonGroup {...props} />)

    // Change the widget value
    // de-select default value
    await user.click(getButtonGroupButtons()[0])
    await user.click(getButtonGroupButtons()[1])
    let buttons = getButtonGroupButtons()
    expectHighlightStyle(buttons[0])
    expectHighlightStyle(buttons[1])
    expectHighlightStyle(buttons[2])
    expectHighlightStyle(buttons[3], false)

    // "Submit" the form
    act(() => {
      props.widgetMgr.submitForm("form", undefined)
    })

    buttons = getButtonGroupButtons()
    // default option selected
    expectHighlightStyle(buttons[0], false)
    expectHighlightStyle(buttons[1], false)
    expectHighlightStyle(buttons[2])
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      props.element.id,
      [`:material/${materialIconNames[defaultSelectedIndex]}:`],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("resets to default when options change and stored value is stale", () => {
    // Simulate EN options: "apple" and "orange"
    const enOptions = [
      ButtonGroupProto.Option.create({ content: "apple" }),
      ButtonGroupProto.Option.create({ content: "orange" }),
    ]
    // Simulate ES options: "manzana" and "naranja" (same raw keys, new display strings)
    const esOptions = [
      ButtonGroupProto.Option.create({ content: "manzana" }),
      ButtonGroupProto.Option.create({ content: "naranja" }),
    ]

    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    })

    const enElement = ButtonGroupProto.create({
      id: "fruit-widget",
      clickMode: ButtonGroupProto.ClickMode.SINGLE_SELECT,
      default: [0], // first option is the default ("apple" / "manzana")
      disabled: false,
      options: enOptions,
      style: ButtonGroupProto.Style.PILLS,
    })

    // Pre-populate widgetMgr with the EN-formatted selection so the component
    // starts with a stale value when it next renders with ES options.
    widgetMgr.setStringArrayValue(enElement.id, ["apple"], {
      formId: enElement.formId,
      fragmentId: undefined,
      fromUser: false,
    })

    const baseProps: Props = {
      element: enElement,
      disabled: false,
      widgetMgr,
      widthConfig: { useContent: true },
    }

    vi.spyOn(widgetMgr, "setStringArrayValue")

    const { rerender } = render(<ButtonGroup {...baseProps} />)

    // Re-render with ES options — the stored "apple" no longer matches any option
    const esElement = ButtonGroupProto.create({
      ...enElement,
      options: esOptions,
    })

    rerender(<ButtonGroup {...baseProps} element={esElement} />)

    // The stale-value effect should have fired and reset widgetMgr to the
    // ES default (index 0 = "manzana") so the widget is visually consistent.
    expect(widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      esElement.id,
      ["manzana"],
      { formId: esElement.formId, fragmentId: undefined, fromUser: false }
    )
  })
})

describe("ButtonGroup query param binding", () => {
  const simpleOptions = [
    ButtonGroupProto.Option.create({ content: "cat" }),
    ButtonGroupProto.Option.create({ content: "dog" }),
    ButtonGroupProto.Option.create({ content: "bird" }),
  ]

  it("registers query param binding when queryParamKey is set", () => {
    const props = getProps({
      queryParamKey: "my_pills",
      options: simpleOptions,
      default: [0],
      style: ButtonGroupProto.Style.PILLS,
    })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<ButtonGroup {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_pills",
      "string_array_value",
      ["cat"],
      true,
      "repeated"
    )
  })

  it("unregisters query param binding on unmount", () => {
    const props = getProps({
      queryParamKey: "my_pills",
      options: simpleOptions,
      default: [0],
    })
    const unregisterSpy = vi.spyOn(
      props.widgetMgr,
      "unregisterQueryParamBinding"
    )

    const { unmount } = render(<ButtonGroup {...props} />)

    unregisterSpy.mockClear()

    unmount()

    expect(props.widgetMgr.unregisterQueryParamBinding).toHaveBeenCalledWith(
      props.element.id
    )
  })

  it("registers query param binding for multi-select with same config", () => {
    const props = getProps({
      queryParamKey: "my_multi_pills",
      options: simpleOptions,
      default: [0, 2],
      clickMode: ButtonGroupProto.ClickMode.MULTI_SELECT,
      style: ButtonGroupProto.Style.PILLS,
    })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<ButtonGroup {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_multi_pills",
      "string_array_value",
      ["cat", "bird"],
      true,
      "repeated"
    )
  })

  it("does not register query param binding when queryParamKey is not set", () => {
    const props = getProps({ options: simpleOptions, default: [0] })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<ButtonGroup {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).not.toHaveBeenCalled()
  })
})

describe("ButtonGroup required parameter", () => {
  const simpleOptions = [
    ButtonGroupProto.Option.create({ content: "apple" }),
    ButtonGroupProto.Option.create({ content: "banana" }),
    ButtonGroupProto.Option.create({ content: "cherry" }),
  ]

  it("allows deselection when required=false (default)", async () => {
    const user = userEvent.setup()
    const props = getProps({
      options: simpleOptions,
      default: [0],
      required: false,
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<ButtonGroup {...props} />)

    const buttons = getButtonGroupButtons()

    // Click the already-selected button (apple) to deselect it
    await user.click(buttons[0])

    // Should have been called with empty array (deselected)
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      props.element.id,
      [],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("prevents deselection when required=true in single-select mode", async () => {
    const user = userEvent.setup()
    const props = getProps({
      clickMode: ButtonGroupProto.ClickMode.SINGLE_SELECT,
      options: simpleOptions,
      default: [0],
      required: true,
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<ButtonGroup {...props} />)

    // Initial mount call
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(1)
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      props.element.id,
      ["apple"],
      { formId: props.element.formId, fragmentId: undefined, fromUser: false }
    )

    const buttons = getButtonGroupButtons()

    // Click the already-selected button (apple) to try to deselect it
    await user.click(buttons[0])

    // No additional call should have been made - click was a no-op
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(1)
  })

  it("allows changing selection when required=true in single-select mode", async () => {
    const user = userEvent.setup()
    const props = getProps({
      clickMode: ButtonGroupProto.ClickMode.SINGLE_SELECT,
      options: simpleOptions,
      default: [0],
      required: true,
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<ButtonGroup {...props} />)

    const buttons = getButtonGroupButtons()

    // Click a different button (banana) - this should work
    await user.click(buttons[1])

    // Should have changed to "banana"
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      props.element.id,
      ["banana"],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("renders a radiogroup with aria-required when required=true", () => {
    const props = getProps({
      options: simpleOptions,
      default: [0],
      required: true,
    })

    render(<ButtonGroup {...props} />)

    // React Aria renders ToggleButtonGroup with selectionMode="single" as role="radiogroup"
    const buttonGroup = screen.getByRole("radiogroup")
    expect(buttonGroup).toBeInTheDocument()
    expect(buttonGroup).toHaveAttribute("aria-required", "true")
  })
})

describe("ButtonGroup size", () => {
  describe.each([
    ["pills", ButtonGroupProto.Style.PILLS, "0.75rem", "0.5rem"],
    [
      "segmented control",
      ButtonGroupProto.Style.SEGMENTED_CONTROL,
      "1rem",
      "0.75rem",
    ],
  ])("%s", (_name, style, defaultPaddingInline, compactPaddingInline) => {
    it("keeps the 2rem height when size is unset", () => {
      render(<ButtonGroup {...getProps({ style })} />)

      for (const button of getButtonGroupButtons()) {
        expect(button).toHaveStyle("height: 2rem")
        expect(button).toHaveStyle("min-height: 2rem")
      }
    })

    it.each([
      ["xsmall", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_XSMALL, "1.5rem"],
      ["small", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_SMALL, "1.75rem"],
      ["medium", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_MEDIUM, "2rem"],
      ["large", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_LARGE, "2.5rem"],
    ])("applies the %s height from the proto", (_size, size, height) => {
      render(<ButtonGroup {...getProps({ style, size })} />)

      for (const button of getButtonGroupButtons()) {
        expect(button).toHaveStyle(`height: ${height}`)
        expect(button).toHaveStyle(`min-height: ${height}`)
      }
    })

    it.each([
      ["xsmall", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_XSMALL],
      ["small", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_SMALL],
    ])("uses compact padding for %s", (_size, size) => {
      render(<ButtonGroup {...getProps({ style, size })} />)

      for (const button of getButtonGroupButtons()) {
        expect(button).toHaveStyle("padding-block: 0")
        expect(button).toHaveStyle(`padding-inline: ${compactPaddingInline}`)
      }
    })

    it.each([
      ["unset", undefined],
      ["medium", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_MEDIUM],
      ["large", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_LARGE],
    ])("keeps the default padding for %s", (_size, size) => {
      render(<ButtonGroup {...getProps({ style, size })} />)

      for (const button of getButtonGroupButtons()) {
        expect(button).toHaveStyle("padding-top: 0.25rem")
        expect(button).toHaveStyle("padding-bottom: 0.25rem")
        expect(button).toHaveStyle(`padding-left: ${defaultPaddingInline}`)
        expect(button).toHaveStyle(`padding-right: ${defaultPaddingInline}`)
      }
    })
  })
})

describe("ButtonGroup wrap", () => {
  const simpleOptions = [
    ButtonGroupProto.Option.create({ content: "apple" }),
    ButtonGroupProto.Option.create({ content: "banana" }),
    ButtonGroupProto.Option.create({ content: "cherry" }),
  ]

  const horizontalContext: IFlexContext = {
    direction: Direction.HORIZONTAL,
    isInHorizontalLayout: true,
    isDirectlyInColumn: false,
    isInRoot: false,
    isInContentWidthContainer: false,
  }

  const originalScrollIntoView = Element.prototype.scrollIntoView
  afterEach(() => {
    vi.restoreAllMocks()
    Element.prototype.scrollIntoView = originalScrollIntoView
  })

  function makeRect(
    x: number,
    y: number,
    width: number,
    height: number
  ): DOMRect {
    return {
      x,
      y,
      width,
      height,
      top: y,
      left: x,
      right: x + width,
      bottom: y + height,
      toJSON() {
        return this
      },
    }
  }

  /**
   * Selected options sit past the group's right edge so the scroll effect
   * actually moves. When focus is inside the group, only the focused option
   * is treated as overflowing — other selected options stay in view so we
   * can tell which geometry the effect used.
   */
  function mockSelectedOptionOutOfView(): void {
    vi.spyOn(
      HTMLElement.prototype,
      "getBoundingClientRect"
    ).mockImplementation(function (this: HTMLElement) {
      const isGroup =
        this.getAttribute("role") === "radiogroup" ||
        this.getAttribute("role") === "group"
      if (isGroup) {
        return makeRect(0, 0, 200, 32)
      }
      const active = document.activeElement
      const focusIsInGroup =
        active instanceof HTMLElement &&
        (active.closest('[role="radiogroup"]') !== null ||
          active.closest('[role="group"]') !== null)
      if (this === active && focusIsInGroup) {
        return makeRect(400, 0, 80, 32)
      }
      if (this.hasAttribute("data-selected")) {
        return focusIsInGroup
          ? makeRect(0, 0, 80, 32)
          : makeRect(400, 0, 80, 32)
      }
      return makeRect(0, 0, 80, 32)
    })
  }

  function mockButtonGroupScrollMetrics(
    group: HTMLElement,
    metrics: {
      scrollLeft?: number
      scrollWidth?: number
      clientWidth?: number
    }
  ): void {
    const scrollLeft = metrics.scrollLeft ?? 0
    const scrollWidth = metrics.scrollWidth ?? 1000
    const clientWidth = metrics.clientWidth ?? 200
    Object.defineProperties(group, {
      scrollLeft: {
        configurable: true,
        get: () => scrollLeft,
      },
      scrollWidth: {
        configurable: true,
        get: () => scrollWidth,
      },
      clientWidth: {
        configurable: true,
        get: () => clientWidth,
      },
    })
  }

  it("uses nowrap and overflow-x when wrap is false", () => {
    render(
      <ButtonGroup {...getProps({ wrap: false, options: simpleOptions })} />
    )
    const group = screen.getByRole("radiogroup")
    expect(group).toHaveStyle("flex-wrap: nowrap")
    expect(group).toHaveStyle("overflow-x: auto")
    expect(group).toHaveStyle("scrollbar-width: none")
    expect(group).toHaveStyle("padding-block: 0.2rem")
    expect(group).toHaveStyle("margin-block: -0.2rem")
    expect(group).toHaveStyle("scroll-padding-inline: 1rem")
    // Content-width + wrap=False stays intrinsic (not stretched to 100%).
    expect(group).toHaveStyle("width: auto")
    expect(group).toHaveStyle("max-width: 100%")
  })

  it("keeps fit-content max-width when wrapping at content width", () => {
    render(
      <ButtonGroup {...getProps({ wrap: true, options: simpleOptions })} />
    )
    const group = screen.getByRole("radiogroup")
    expect(group).toHaveStyle("flex-wrap: wrap")
    expect(group).toHaveStyle("max-width: fit-content")
  })

  it("stretches to parent width when wrap is false and width is stretch", () => {
    render(
      <ButtonGroup
        {...getProps(
          { wrap: false, options: simpleOptions },
          { widthConfig: { useStretch: true } }
        )}
      />
    )
    const group = screen.getByRole("radiogroup")
    expect(group).toHaveStyle("width: 100%")
    expect(group).toHaveStyle("overflow-x: auto")
  })

  it("does not shrink option buttons when wrap is false", () => {
    render(
      <ButtonGroup {...getProps({ wrap: false, options: simpleOptions })} />
    )
    // Keep content width so the group scrolls instead of crushing labels.
    const button = getButtonGroupButtons()[0]
    expect(button).toHaveStyle("flex-shrink: 0")
    expect(button).toHaveStyle("min-width: fit-content")
  })

  it("allows wrapping by default outside a horizontal layout", () => {
    render(<ButtonGroup {...getProps({ options: simpleOptions })} />)
    expect(screen.getByRole("radiogroup")).toHaveStyle("flex-wrap: wrap")
  })

  it("auto default does not wrap inside a horizontal layout", () => {
    render(
      <FlexContext.Provider value={horizontalContext}>
        <ButtonGroup {...getProps({ options: simpleOptions })} />
      </FlexContext.Provider>
    )
    const group = screen.getByRole("radiogroup")
    expect(group).toHaveStyle("flex-wrap: nowrap")
    expect(group).toHaveStyle("overflow-x: auto")
  })

  it("explicit wrap=true wraps inside a horizontal layout", () => {
    render(
      <FlexContext.Provider value={horizontalContext}>
        <ButtonGroup {...getProps({ wrap: true, options: simpleOptions })} />
      </FlexContext.Provider>
    )
    expect(screen.getByRole("radiogroup")).toHaveStyle("flex-wrap: wrap")
  })

  it("still updates selection when wrap is false", async () => {
    const user = userEvent.setup()
    render(
      <ButtonGroup
        {...getProps({
          wrap: false,
          options: simpleOptions,
          default: [0],
        })}
      />
    )

    const buttons = getButtonGroupButtons()
    await user.click(buttons[1])

    expect(buttons[1]).toHaveAttribute("data-selected")
    expect(buttons[0]).not.toHaveAttribute("data-selected")
  })

  it("lets long labels keep their natural width when wrap is false", () => {
    const longLabel =
      "A very long option label that would otherwise ellipsize at contentMaxWidth"
    render(
      <ButtonGroup
        {...getProps({
          wrap: false,
          options: [ButtonGroupProto.Option.create({ content: longLabel })],
          default: [],
        })}
      />
    )
    const button = getButtonGroupButtons()[0]
    expect(button).toHaveStyle("min-width: fit-content")
    expect(button).toHaveStyle("flex-shrink: 0")
  })

  it("keeps a focus ring on a wrap=false option", async () => {
    const user = userEvent.setup()
    render(
      <ButtonGroup
        {...getProps({
          wrap: false,
          options: simpleOptions,
          default: [],
        })}
      />
    )
    const group = screen.getByRole("radiogroup")
    expect(group).toHaveStyle("padding-block: 0.2rem")
    expect(group).toHaveStyle("margin-block: -0.2rem")

    await user.tab()
    const focused = group.querySelector("[data-focus-visible]")
    expect(focused).toBeTruthy()
  })

  it.each([
    { wrap: false, expectedCalls: 1 },
    { wrap: true, expectedCalls: 0 },
  ] as const)(
    "scrolls selected option into view only when wrap is false (wrap=$wrap)",
    ({ wrap, expectedCalls }) => {
      mockSelectedOptionOutOfView()
      const setScrollLeft = vi.spyOn(
        HTMLElement.prototype,
        "scrollLeft",
        "set"
      )

      render(
        <ButtonGroup
          {...getProps({
            wrap,
            options: simpleOptions,
            default: [2],
          })}
        />
      )

      expect(setScrollLeft).toHaveBeenCalledTimes(expectedCalls)
    }
  )

  it("does not re-scroll on rerender with a new options array reference", () => {
    mockSelectedOptionOutOfView()
    const setScrollLeft = vi.spyOn(HTMLElement.prototype, "scrollLeft", "set")

    const props = getProps({
      wrap: false,
      options: simpleOptions,
      default: [2],
    })
    const { rerender } = render(<ButtonGroup {...props} />)
    expect(setScrollLeft).toHaveBeenCalledTimes(1)

    // Proto options are a new array on every ForwardMsg even when unchanged.
    const sameOptionsNewRef = simpleOptions.map(option =>
      ButtonGroupProto.Option.create(option)
    )
    rerender(
      <ButtonGroup
        {...props}
        element={ButtonGroupProto.create({
          ...props.element,
          options: sameOptionsNewRef,
        })}
      />
    )
    expect(setScrollLeft).toHaveBeenCalledTimes(1)
  })

  it("scrolls the selected option into view when options are reordered", () => {
    mockSelectedOptionOutOfView()
    const setScrollLeft = vi.spyOn(HTMLElement.prototype, "scrollLeft", "set")

    const props = getProps({
      wrap: false,
      options: simpleOptions,
      default: [2],
    })
    const { rerender } = render(<ButtonGroup {...props} />)
    expect(setScrollLeft).toHaveBeenCalledTimes(1)

    // Same selection, different order — overflowLayoutKey must retrigger scroll.
    const reordered = [simpleOptions[2], simpleOptions[0], simpleOptions[1]]
    rerender(
      <ButtonGroup
        {...props}
        element={ButtonGroupProto.create({
          ...props.element,
          options: reordered,
        })}
      />
    )
    expect(setScrollLeft).toHaveBeenCalledTimes(2)
  })

  it("scrolls the selected option into view when size changes", () => {
    mockSelectedOptionOutOfView()
    const setScrollLeft = vi.spyOn(HTMLElement.prototype, "scrollLeft", "set")

    const props = getProps({
      wrap: false,
      options: simpleOptions,
      default: [2],
      size: streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_SMALL,
    })
    const { rerender } = render(<ButtonGroup {...props} />)
    expect(setScrollLeft).toHaveBeenCalledTimes(1)

    // Wider options can push the selected one out of view.
    rerender(
      <ButtonGroup
        {...props}
        element={ButtonGroupProto.create({
          ...props.element,
          size: streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_MEDIUM,
        })}
      />
    )
    expect(setScrollLeft).toHaveBeenCalledTimes(2)
  })

  it("updates the overflow fade when size changes", async () => {
    const props = getProps({
      wrap: false,
      options: simpleOptions,
      size: streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_SMALL,
    })
    const { rerender } = render(<ButtonGroup {...props} />)
    const group = screen.getByRole("radiogroup")
    mockButtonGroupScrollMetrics(group, { scrollWidth: 200, clientWidth: 200 })
    // Let the hook's initial post-layout measurement run against these metrics.
    await act(async () => {
      await new Promise<void>(resolve => {
        requestAnimationFrame(() => {
          resolve()
        })
      })
    })
    expect(group).not.toHaveAttribute("data-can-scroll-end")

    // Wider options make the row overflow without resizing the group box.
    mockButtonGroupScrollMetrics(group, { scrollWidth: 800, clientWidth: 200 })
    rerender(
      <ButtonGroup
        {...props}
        element={ButtonGroupProto.create({
          ...props.element,
          size: streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_MEDIUM,
        })}
      />
    )
    await waitFor(() => {
      expect(group).toHaveAttribute("data-can-scroll-end")
    })
  })

  it("scrolls the focused selected option in multi-select, not the leftmost", async () => {
    const user = userEvent.setup()
    mockSelectedOptionOutOfView()
    const setScrollLeft = vi.spyOn(HTMLElement.prototype, "scrollLeft", "set")

    render(
      <ButtonGroup
        {...getProps({
          wrap: false,
          options: simpleOptions,
          default: [0],
          clickMode: ButtonGroupProto.ClickMode.MULTI_SELECT,
        })}
      />
    )
    setScrollLeft.mockClear()

    const buttons = getButtonGroupButtons()
    await user.click(buttons[2])

    // Leftmost selected stays in view; only the focused option overflows.
    expect(setScrollLeft).toHaveBeenCalled()
  })

  it("does not scroll when deselecting a non-leftmost selected option", async () => {
    const user = userEvent.setup()
    mockSelectedOptionOutOfView()
    const setScrollLeft = vi.spyOn(HTMLElement.prototype, "scrollLeft", "set")

    render(
      <ButtonGroup
        {...getProps({
          wrap: false,
          options: simpleOptions,
          default: [0, 2],
          clickMode: ButtonGroupProto.ClickMode.MULTI_SELECT,
        })}
      />
    )
    setScrollLeft.mockClear()

    const buttons = getButtonGroupButtons()
    await user.click(buttons[2])

    expectHighlightStyle(buttons[2], false)
    expectHighlightStyle(buttons[0])
    expect(setScrollLeft).not.toHaveBeenCalled()
  })

  it("does not scroll window or ancestor containers when bringing a selection into view", () => {
    mockSelectedOptionOutOfView()
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    const ancestor = document.createElement("div")
    ancestor.scrollTop = 80
    ancestor.scrollLeft = 40
    document.body.appendChild(ancestor)

    try {
      render(
        <ButtonGroup
          {...getProps({
            wrap: false,
            options: simpleOptions,
            default: [2],
          })}
        />,
        { container: ancestor }
      )

      expect(scrollIntoView).not.toHaveBeenCalled()
      expect(ancestor.scrollTop).toBe(80)
      expect(ancestor.scrollLeft).toBe(40)
      expect(window.scrollX).toBe(0)
      expect(window.scrollY).toBe(0)
    } finally {
      ancestor.remove()
    }
  })

  it("shows an overflow fade only on sides that can still scroll", () => {
    render(
      <ButtonGroup {...getProps({ wrap: false, options: simpleOptions })} />
    )
    const group = screen.getByRole("radiogroup")

    mockButtonGroupScrollMetrics(group, {
      scrollLeft: 0,
      scrollWidth: 800,
      clientWidth: 200,
    })
    act(() => {
      group.dispatchEvent(new Event("scroll"))
    })
    expect(group).toHaveAttribute("data-can-scroll-end")
    expect(group).not.toHaveAttribute("data-can-scroll-start")

    mockButtonGroupScrollMetrics(group, {
      scrollLeft: 50,
      scrollWidth: 800,
      clientWidth: 200,
    })
    act(() => {
      group.dispatchEvent(new Event("scroll"))
    })
    expect(group).toHaveAttribute("data-can-scroll-start")
    expect(group).toHaveAttribute("data-can-scroll-end")

    mockButtonGroupScrollMetrics(group, {
      scrollLeft: 600,
      scrollWidth: 800,
      clientWidth: 200,
    })
    act(() => {
      group.dispatchEvent(new Event("scroll"))
    })
    expect(group).toHaveAttribute("data-can-scroll-start")
    expect(group).not.toHaveAttribute("data-can-scroll-end")
  })

  it("does not show an overflow fade when wrapping", () => {
    render(
      <ButtonGroup {...getProps({ wrap: true, options: simpleOptions })} />
    )
    const group = screen.getByRole("radiogroup")
    mockButtonGroupScrollMetrics(group, {
      scrollLeft: 0,
      scrollWidth: 800,
      clientWidth: 200,
    })
    act(() => {
      group.dispatchEvent(new Event("scroll"))
    })
    expect(group).not.toHaveAttribute("data-can-scroll-start")
    expect(group).not.toHaveAttribute("data-can-scroll-end")
    expect(group).not.toHaveStyle("overflow-x: auto")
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

  const simpleOptions = [
    ButtonGroupProto.Option.create({ content: "apple" }),
    ButtonGroupProto.Option.create({ content: "banana" }),
    ButtonGroupProto.Option.create({ content: "cherry" }),
  ]

  /** Render pills with spies so tests can assert whether a commit schedules a rerun. */
  function renderWithRerunSpy(
    elementProps: Partial<ButtonGroupProto> = {},
    formsDataChanged: (formsData: FormsData) => void = vi.fn()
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
      formsDataChanged,
    })
    const props = getProps(
      {
        style: ButtonGroupProto.Style.PILLS,
        options: simpleOptions,
        ...elementProps,
      },
      { widgetMgr }
    )
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<ButtonGroup {...props} />)

    return { user, props, setStringArrayValueSpy, sendRerunBackMsg }
  }

  it.each([
    {
      label: "selecting a pill",
      elementProps: {
        clickMode: ButtonGroupProto.ClickMode.SINGLE_SELECT,
        default: [],
        ignoreRerun: true,
      },
      buttonIndex: 0,
      expected: ["apple"],
    },
    {
      label: "deselecting a pill",
      elementProps: {
        clickMode: ButtonGroupProto.ClickMode.SINGLE_SELECT,
        default: [0],
        required: false,
        ignoreRerun: true,
      },
      buttonIndex: 0,
      expected: [],
    },
    {
      label: "adding a multi-select pill",
      elementProps: {
        clickMode: ButtonGroupProto.ClickMode.MULTI_SELECT,
        default: [0],
        ignoreRerun: true,
      },
      buttonIndex: 1,
      expected: ["apple", "banana"],
    },
    {
      label: "removing a multi-select pill",
      elementProps: {
        clickMode: ButtonGroupProto.ClickMode.MULTI_SELECT,
        default: [0, 1],
        ignoreRerun: true,
      },
      buttonIndex: 1,
      expected: ["apple"],
    },
    {
      label: "selecting a segmented control option",
      elementProps: {
        style: ButtonGroupProto.Style.SEGMENTED_CONTROL,
        clickMode: ButtonGroupProto.ClickMode.SINGLE_SELECT,
        default: [],
        ignoreRerun: true,
      },
      buttonIndex: 0,
      expected: ["apple"],
    },
  ])(
    "passes triggerRerun: false when $label",
    async ({ elementProps, buttonIndex, expected }) => {
      const { user, props, setStringArrayValueSpy, sendRerunBackMsg } =
        renderWithRerunSpy(elementProps)
      setStringArrayValueSpy.mockClear()
      sendRerunBackMsg.mockClear()

      await user.click(getButtonGroupButtons()[buttonIndex])

      expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
        props.element.id,
        expected,
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: true,
          triggerRerun: false,
        }
      )
      await flushScheduledRerun()
      expect(sendRerunBackMsg).not.toHaveBeenCalled()
    }
  )

  it.each([
    ["when ignoreRerun is false", { ignoreRerun: false }],
    ["when ignoreRerun is omitted", {}],
  ] as const)(
    "reruns and omits triggerRerun %s",
    async (_label, extraProps) => {
      const { user, props, setStringArrayValueSpy, sendRerunBackMsg } =
        renderWithRerunSpy({
          clickMode: ButtonGroupProto.ClickMode.SINGLE_SELECT,
          default: [0],
          ...extraProps,
        })
      setStringArrayValueSpy.mockClear()
      sendRerunBackMsg.mockClear()

      await user.click(getButtonGroupButtons()[1])

      expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
        props.element.id,
        ["banana"],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: true,
        }
      )
      await flushScheduledRerun()
      expect(sendRerunBackMsg).toHaveBeenCalled()
    }
  )

  it("does not change form batching when ignoreRerun is true", async () => {
    let pendingFormIds = new Set<string>()
    const { user, props, setStringArrayValueSpy, sendRerunBackMsg } =
      renderWithRerunSpy(
        {
          clickMode: ButtonGroupProto.ClickMode.SINGLE_SELECT,
          default: [],
          ignoreRerun: true,
          formId: "testForm",
        },
        newData => {
          pendingFormIds = newData.formsWithPendingChanges
        }
      )
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await user.click(getButtonGroupButtons()[0])

    expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      ["apple"],
      {
        formId: "testForm",
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(pendingFormIds).toEqual(new Set(["testForm"]))
  })

  it("does not write when required=true and the selected pill is clicked", async () => {
    const { user, props, setStringArrayValueSpy } = renderWithRerunSpy({
      clickMode: ButtonGroupProto.ClickMode.SINGLE_SELECT,
      required: true,
      default: [0],
      ignoreRerun: true,
    })

    // Mount syncs the required selection without a user commit.
    expect(setStringArrayValueSpy).toHaveBeenCalledTimes(1)
    expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      ["apple"],
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: false,
        triggerRerun: false,
      }
    )

    await user.click(getButtonGroupButtons()[0])

    expect(setStringArrayValueSpy).toHaveBeenCalledTimes(1)
  })
})
