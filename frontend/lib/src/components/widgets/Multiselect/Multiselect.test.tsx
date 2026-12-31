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

import { act, fireEvent, screen, waitFor } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"

import {
  LabelVisibility as LabelVisibilityProto,
  MultiSelect as MultiSelectProto,
  streamlit,
} from "@streamlit/protobuf"

import {
  FlexContext,
  type IFlexContext,
} from "~lib/components/core/Layout/FlexContext"
import { Direction } from "~lib/components/core/Layout/utils"
import { mockConvertRemToPx } from "~lib/mocks/mocks"
import { render } from "~lib/test_util"
import * as Utils from "~lib/theme/utils"
import * as MobileUtil from "~lib/util/isMobile"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import Multiselect, { type Props } from "./Multiselect"

const getProps = (
  elementProps: Partial<MultiSelectProto> = {},
  widgetProps: Partial<Props> = {}
): Props => ({
  element: MultiSelectProto.create({
    id: "1",
    label: "Label",
    default: [0],
    options: ["a", "b", "c"],
    placeholder: "Please select",
    ...elementProps,
  }),
  disabled: false,
  widgetMgr: new WidgetStateManager({
    sendRerunBackMsg: vi.fn(),
    formsDataChanged: vi.fn(),
  }),
  ...widgetProps,
})

/** Wait until aria-activedescendant points at an option with the given text. */
async function expectActiveOption(
  input: HTMLElement,
  text: string | RegExp
): Promise<void> {
  await waitFor(
    () => {
      const activeId = input.getAttribute("aria-activedescendant")
      expect(activeId).toBeTruthy()
      expect(document.getElementById(activeId as string)).toHaveTextContent(
        text
      )
    },
    { timeout: 3000 }
  )
}

describe("Multiselect widget", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  beforeEach(() => {
    vi.spyOn(Utils, "convertRemToPx").mockImplementation(mockConvertRemToPx)
  })

  it("renders without crashing", () => {
    const props = getProps()
    render(<Multiselect {...props} />)

    const multiSelect = screen.getByTestId("stMultiSelect")
    expect(multiSelect).toBeInTheDocument()
  })

  it("sets widget value on mount", () => {
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<Multiselect {...props} />)
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      props.element.default.map(index => props.element.options[index]),
      { formId: props.element.formId, fragmentId: undefined, fromUser: false }
    )
  })

  it("gets correct value from proto", () => {
    const props = getProps({
      rawValues: ["b", "c"],
      setValue: true,
    })
    render(<Multiselect {...props} />)

    const removeButtons = screen.getAllByRole("button", { name: /^Remove / })
    expect(removeButtons).toHaveLength(2)
    // Tags are rendered with their value text
    expect(screen.getByText("b")).toBeVisible()
    expect(screen.getByText("c")).toBeVisible()
  })

  it("can pass fragmentId to setStringArrayValue", () => {
    const props = getProps(undefined, { fragmentId: "myFragmentId" })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<Multiselect {...props} />)
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      props.element.default.map(index => props.element.options[index]),
      {
        formId: props.element.formId,
        fragmentId: "myFragmentId",
        fromUser: false,
      }
    )
  })

  it("has correct className", () => {
    const props = getProps()
    render(<Multiselect {...props} />)
    const multiSelect = screen.getByTestId("stMultiSelect")

    expect(multiSelect).toHaveClass("stMultiSelect")
  })

  it("renders a label", () => {
    const props = getProps()
    render(<Multiselect {...props} />)

    const widgetLabel = screen.queryByText(`${props.element.label}`)
    expect(widgetLabel).toBeInTheDocument()
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when hidden", () => {
    const props = getProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.HIDDEN,
      },
    })
    render(<Multiselect {...props} />)
    expect(screen.getByTestId("stWidgetLabel")).toHaveStyle(
      "visibility: hidden"
    )
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when collapsed", () => {
    const props = getProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED,
      },
    })
    render(<Multiselect {...props} />)
    expect(screen.getByTestId("stWidgetLabel")).toHaveStyle("display: none")
  })

  describe("placeholder", () => {
    it("renders when default is empty", () => {
      const props = getProps({ default: [] })
      render(<Multiselect {...props} />)

      expect(screen.getByPlaceholderText("Please select")).toBeVisible()
    })

    it("renders with custom placeholder", () => {
      const props = getProps({
        default: [],
        options: ["a", "b", "c"],
        placeholder: "Custom placeholder text",
      })
      render(<Multiselect {...props} />)

      expect(
        screen.getByPlaceholderText("Custom placeholder text")
      ).toBeVisible()
    })

    it("integrates with placeholder utility for default behavior", () => {
      const props = getProps({
        default: [],
        options: ["a", "b", "c"],
        placeholder: "",
        acceptNewOptions: false,
      })
      render(<Multiselect {...props} />)

      expect(screen.getByPlaceholderText("Choose options")).toBeVisible()
    })

    it("handles single space placeholder as a valid placeholder", () => {
      const props = getProps({
        default: [],
        options: ["a", "b", "c"],
        placeholder: " ",
      })
      render(<Multiselect {...props} />)

      expect(
        screen.queryByPlaceholderText("Choose options")
      ).not.toBeInTheDocument()
      expect(
        screen.queryByPlaceholderText("Choose or add options")
      ).not.toBeInTheDocument()
      expect(
        screen.queryByPlaceholderText("Add options")
      ).not.toBeInTheDocument()
      expect(
        screen.queryByPlaceholderText("No options to select")
      ).not.toBeInTheDocument()
    })
  })

  it("renders options", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: [] })
    render(<Multiselect {...props} />)

    await user.click(screen.getByRole("button", { name: "Open" }))

    const options = screen.getAllByRole("option")
    // First option is "Select all", followed by the actual options
    expect(options.length).toBe(props.element.options.length + 1)
    expect(options[0]).toHaveTextContent("Select all")
    // Skip the first option (Select all) when checking data options
    const dataOptions = options.slice(1)
    dataOptions.forEach((option, idx) => {
      expect(option).toHaveTextContent(props.element.options[idx])
    })
  })

  it("commits the first visible row on Enter without ArrowDown", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: [] })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<Multiselect {...props} />)

    await user.click(screen.getByRole("button", { name: "Open" }))
    await user.keyboard("{Enter}")

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["a", "b", "c"],
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
      }
    )
  })

  it("commits the hovered option on Enter, not the first row", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: [] })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<Multiselect {...props} />)

    await user.click(screen.getByRole("button", { name: "Open" }))
    const options = screen.getAllByRole("option")
    expect(options[0]).toHaveTextContent("Select all")
    await user.hover(options[1])
    await user.keyboard("{Enter}")

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["a"],
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
      }
    )
    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalledWith(
      props.element.id,
      ["a", "b", "c"],
      expect.anything()
    )
  })

  it("clears hover when filtering removes a row", async () => {
    // onHoverEnd does not fire on filter unmount: fall back while filtered,
    // and do not restore that hover after clearing the query.
    const user = userEvent.setup()
    const fruit = ["apple", "apricot", "banana"]
    let props = getProps({ default: [], options: fruit })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { unmount } = render(<Multiselect {...props} />)

    await user.click(screen.getByRole("button", { name: "Open" }))
    await user.hover(screen.getByRole("option", { name: "banana" }))
    await user.type(screen.getByRole("combobox"), "ap")
    expect(screen.queryByRole("option", { name: "banana" })).toBeNull()
    await user.keyboard("{Enter}")
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["apple", "apricot"],
      expect.objectContaining({ fromUser: true })
    )
    unmount()

    props = getProps({ default: [], options: fruit, selectAll: 0 })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<Multiselect {...props} />)
    const input = screen.getByRole("combobox")
    await user.click(input)
    await user.hover(screen.getByRole("option", { name: "banana" }))
    await user.type(input, "ap")
    expect(screen.queryByRole("option", { name: "banana" })).toBeNull()
    await user.clear(input)
    await waitFor(() => {
      expect(screen.getByRole("option", { name: "banana" })).toBeVisible()
    })
    await user.keyboard("{Enter}")
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["apple"],
      expect.objectContaining({ fromUser: true })
    )
    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalledWith(
      props.element.id,
      ["banana"],
      expect.anything()
    )
  })

  it("does not commit on Tab while the menu is open", async () => {
    const user = userEvent.setup()
    let props = getProps({ default: [] })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { unmount } = render(<Multiselect {...props} />)
    await user.click(screen.getByRole("button", { name: "Open" }))
    await waitFor(() => {
      expect(screen.getByRole("option", { name: "Select all" })).toBeVisible()
    })
    let callsBeforeTab = vi.mocked(props.widgetMgr.setStringArrayValue).mock
      .calls.length
    await user.keyboard("{Tab}")
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(
      callsBeforeTab
    )
    unmount()

    props = getProps({
      default: [],
      options: ["apple", "apricot", "banana"],
      selectAll: 0,
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const arrowed = render(<Multiselect {...props} />)
    let input = screen.getByRole("combobox")
    await user.click(input)
    await expectActiveOption(input, "apple")
    await user.keyboard("{ArrowDown}")
    await expectActiveOption(input, "apricot")
    callsBeforeTab = vi.mocked(props.widgetMgr.setStringArrayValue).mock.calls
      .length
    await user.keyboard("{Tab}")
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(
      callsBeforeTab
    )
    arrowed.unmount()

    props = getProps({
      default: [],
      options: ["apple", "apricot", "banana"],
      selectAll: 0,
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<Multiselect {...props} />)
    input = screen.getByRole("combobox")
    await user.click(input)
    await user.type(input, "ap")
    await expectActiveOption(input, "apple")
    callsBeforeTab = vi.mocked(props.widgetMgr.setStringArrayValue).mock.calls
      .length
    await user.keyboard("{Tab}")
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledTimes(
      callsBeforeTab
    )
  })

  it("resets activedescendant after keyboard-select and preserves arrow over hover-end", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [],
      options: ["apple", "apricot", "banana"],
      selectAll: 0,
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<Multiselect {...props} />)

    const input = screen.getByRole("combobox")
    await user.click(input)
    await expectActiveOption(input, "apple")
    await user.keyboard("{ArrowDown}")
    await expectActiveOption(input, "apricot")
    await user.keyboard("{Enter}")
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["apricot"],
      expect.anything()
    )
    await waitFor(() => {
      expect(screen.queryByRole("option", { name: "apricot" })).toBeNull()
    })
    await expectActiveOption(input, "apple")

    await user.keyboard("{ArrowDown}")
    await expectActiveOption(input, "banana")
    const banana = screen.getByRole("option", { name: "banana" })
    await user.hover(banana)
    await user.unhover(banana)
    // Arrow away and back onto lastSynced must stay user-owned (not first row).
    await user.keyboard("{ArrowUp}{ArrowDown}")
    await expectActiveOption(input, "banana")
    await user.keyboard("{Enter}")
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["apricot", "banana"],
      expect.objectContaining({ fromUser: true })
    )
  })

  it("lets hover replace the synced Enter target, including after leave", async () => {
    // type → hover → leave → hover another → Enter. Also covers sticky skip
    // after hovering the first row then typing.
    const user = userEvent.setup()
    const props = getProps({
      default: [],
      options: ["apple", "apricot", "banana"],
      selectAll: 0,
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<Multiselect {...props} />)

    await user.click(screen.getByRole("button", { name: "Open" }))
    const input = screen.getByRole("combobox")
    await expectActiveOption(input, "apple")
    const apple = screen.getByRole("option", { name: "apple" })
    await user.hover(apple)
    await user.unhover(apple)
    await user.type(input, "ap")
    await expectActiveOption(input, "apple")

    const apricot = screen.getByRole("option", { name: "apricot" })
    await user.hover(apricot)
    await expectActiveOption(input, "apricot")
    await user.unhover(apricot)
    await user.hover(screen.getByRole("option", { name: "apple" }))
    await expectActiveOption(input, "apple")
    await user.keyboard("{Enter}")
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["apple"],
      expect.objectContaining({ fromUser: true })
    )
    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalledWith(
      props.element.id,
      ["apricot"],
      expect.anything()
    )
  })

  it("filters based on label, not value", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: [] })
    render(<Multiselect {...props} />)

    const multiSelect = screen.getByRole("combobox")

    await user.type(multiSelect, "1")
    expect(screen.getByText("No results")).toBeInTheDocument()

    await user.clear(multiSelect)
    await user.type(multiSelect, "a")
    const match = screen.getByRole("option")
    expect(match).toHaveTextContent("a")
  })

  it("selects typed filter text with Ctrl+A so Backspace can delete it", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [],
      options: ["apple", "apricot", "banana"],
    })
    render(<Multiselect {...props} />)
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const input = screen.getByRole<HTMLInputElement>("combobox")

    await user.type(input, "ap")
    await user.keyboard("{Control>}a{/Control}")

    expect(input.selectionStart).toBe(0)
    expect(input.selectionEnd).toBe(2)
    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()

    await user.keyboard("{Backspace}")
    expect(input).toHaveValue("")
  })

  it("can be disabled", () => {
    const props = getProps({}, { disabled: true })
    render(<Multiselect {...props} />)
    const multiSelect = screen.getByRole("combobox")
    expect(multiSelect).toBeDisabled()
  })

  it("can select multiple options", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<Multiselect {...props} />)

    // Add new selection (b) in addition to existing selection (a)
    const multiSelect = screen.getByRole("combobox")
    await user.type(multiSelect, "b")
    // Select the matching option from the list
    const match = screen.getByRole("option")
    await user.click(match)

    // Verify both values are now shown as tags
    expect(screen.getByText("a")).toBeVisible()
    expect(screen.getByText("b")).toBeVisible()
  })

  it("can remove options", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<Multiselect {...props} />)

    // Clear current selection via the tag's remove button
    const removeButton = screen.getByRole("button", { name: "Remove a" })
    await user.click(removeButton)

    // Should now see all options available again
    await user.click(screen.getByRole("button", { name: "Open" }))

    const options = screen.getAllByRole("option")
    // First option is "Select all", followed by the actual options
    expect(options.length).toBe(props.element.options.length + 1)
    expect(options[0]).toHaveTextContent("Select all")
    const dataOptions = options.slice(1)
    dataOptions.forEach((option, idx) => {
      expect(option).toHaveTextContent(props.element.options[idx])
    })
  })

  it("can clear all", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<Multiselect {...props} />)

    // Clear all selections
    const clearAllButton = screen.getByRole("button", { name: "Clear all" })
    await user.click(clearAllButton)

    // Should now see all options available again
    await user.click(screen.getByRole("button", { name: "Open" }))

    const options = screen.getAllByRole("option")
    // First option is "Select all", followed by the actual options
    expect(options.length).toBe(props.element.options.length + 1)
    expect(options[0]).toHaveTextContent("Select all")
    const dataOptions = options.slice(1)
    dataOptions.forEach((option, idx) => {
      expect(option).toHaveTextContent(props.element.options[idx])
    })
  })

  it("does not clear the selection on Escape regardless of default", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: [] })
    // Seed a user selection so there is a value to verify preservation.
    props.widgetMgr.setStringArrayValue(props.element.id, ["b"], {
      formId: props.element.formId,
      fragmentId: undefined,
      fromUser: true,
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<Multiselect {...props} />)

    expect(screen.getByRole("button", { name: "Remove b" })).toBeVisible()

    // Focus the input and close the dropdown that opens on click
    await user.click(screen.getByRole("combobox"))
    await user.keyboard("{Escape}")

    // Dropdown is closed — additional Escape presses must never clear
    // committed selections (WAI-ARIA APG: Escape dismisses popup, never
    // clears committed values). See #16109.
    await user.keyboard("{Escape}")
    await user.keyboard("{Escape}")

    expect(screen.getByRole("button", { name: "Remove b" })).toBeVisible()
    expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalledWith(
      props.element.id,
      [],
      expect.objectContaining({ fromUser: true })
    )
  })

  it("resets its value when form is cleared", async () => {
    // Create a widget in a clearOnSubmit form
    const user = userEvent.setup()
    const props = getProps({ formId: "form" })
    props.widgetMgr.setFormSubmitBehaviors("form", true)

    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<Multiselect {...props} />)

    // Change the widget value - add selection (b)
    const multiSelect = screen.getByRole("combobox")
    await user.type(multiSelect, "b")
    // Select the matching option from the list
    const match = screen.getByRole("option")
    await user.click(match)

    // Options list should only have c available - a & b selected
    // "Select all" is not shown when there's only 1 unselected option
    const remainingOptions = screen.getAllByRole("option")
    expect(remainingOptions.length).toBe(1)
    expect(remainingOptions[0]).toHaveTextContent("c")

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      [props.element.options[0], props.element.options[1]],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )

    act(() => {
      // "Submit" the form
      props.widgetMgr.submitForm("form", undefined)
    })

    // Our widget should be reset, and the widgetMgr should be updated.
    // The dropdown may still be open from the previous selection, so open it
    // if needed (multi-select keeps it open on selection).
    if (screen.queryAllByRole("option").length === 0) {
      await user.click(screen.getByRole("button", { name: "Open" }))
    }
    // Options list should have "Select all" + b & c available - default a selected
    const updatedOptions = screen.getAllByRole("option")
    expect(updatedOptions.length).toBe(3)
    expect(updatedOptions[0]).toHaveTextContent("Select all")
    const dataOptions = updatedOptions.slice(1)
    expect(dataOptions[0]).toHaveTextContent("b")
    expect(dataOptions[1]).toHaveTextContent("c")

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      props.element.id,
      props.element.default.map(index => props.element.options[index]),
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  describe("properly invalidates going over max selections", () => {
    it("has correct noResultsMsg when maxSelections is not passed", async () => {
      const user = userEvent.setup()
      const props = getProps(
        MultiSelectProto.create({
          id: "1",
          label: "Label",
          default: [0],
          options: ["a", "b", "c"],
        })
      )
      render(<Multiselect {...props} />)

      // Type something with no matches
      const multiSelect = screen.getByRole("combobox")
      await user.type(multiSelect, "z")

      expect(screen.getByText("No results")).toBeInTheDocument()
    })

    it("has correct noResultsMsg when no match and selections < maxSelections", async () => {
      const user = userEvent.setup()
      const props = getProps(
        MultiSelectProto.create({
          id: "1",
          label: "Label",
          default: [0],
          options: ["a", "b", "c"],
          maxSelections: 3,
        })
      )
      render(<Multiselect {...props} />)

      // Type something with no matches
      const multiSelect = screen.getByRole("combobox")
      await user.type(multiSelect, "z")

      expect(screen.getByText("No results")).toBeInTheDocument()
    })

    it("has correct noResultsMsg when maxSelections reached", async () => {
      const user = userEvent.setup()
      const props = getProps(
        MultiSelectProto.create({
          id: "1",
          label: "Label",
          default: [0],
          options: ["a", "b", "c"],
          maxSelections: 2,
        })
      )
      render(<Multiselect {...props} />)

      // Select another option, b, from the dropdown list
      await user.click(screen.getByRole("button", { name: "Open" }))
      // Options list should have "Select all" + b & c available - default a selected
      const options = screen.getAllByRole("option")
      expect(options.length).toBe(3)
      expect(options[0]).toHaveTextContent("Select all")
      const dataOptions = options.slice(1)
      expect(dataOptions[0]).toHaveTextContent("b")
      expect(dataOptions[1]).toHaveTextContent("c")
      // Select b from the list
      await user.click(screen.getByText("b"))

      expect(
        screen.getByText(
          "You can only select up to 2 options. Remove an option first."
        )
      ).toBeInTheDocument()
    })

    it("does not allow for more selection when an option is picked & maxSelections === 1", async () => {
      const user = userEvent.setup()
      const props = getProps(
        MultiSelectProto.create({
          id: "1",
          label: "Label",
          default: [0],
          options: ["a", "b", "c"],
          maxSelections: 1,
        })
      )
      render(<Multiselect {...props} />)

      const multiSelect = screen.getByRole("combobox")
      await user.click(multiSelect)

      expect(
        screen.getByText(
          "You can only select up to 1 option. Remove an option first."
        )
      ).toBeInTheDocument()
    })

    it("does allow an option to be removed when we are at max selections", async () => {
      const user = userEvent.setup()
      const props = getProps(
        MultiSelectProto.create({
          id: "1",
          label: "Label",
          default: [0, 1],
          options: ["a", "b", "c"],
          maxSelections: 2,
        })
      )
      render(<Multiselect {...props} />)

      // Clear a selection
      const removeButton = screen.getByRole("button", { name: "Remove a" })
      await user.click(removeButton)

      // Options list should have "Select all" + a & c available - b selected
      await user.click(screen.getByRole("button", { name: "Open" }))
      const updatedOptions = screen.getAllByRole("option")
      expect(updatedOptions.length).toBe(3)
      expect(updatedOptions[0]).toHaveTextContent("Select all")
      const dataOptions = updatedOptions.slice(1)
      expect(dataOptions[0]).toHaveTextContent("a")
      expect(dataOptions[1]).toHaveTextContent("c")
    })
  })

  it("allows case sensitive new options to be added", async () => {
    const user = userEvent.setup()
    const props = getProps({
      options: ["aa", "Aa", "aA"],
      acceptNewOptions: true,
    })
    render(<Multiselect {...props} />)
    const selectboxInput = screen.getByRole("combobox")

    await user.type(selectboxInput, "AA")

    expect(screen.getByText("Add: AA")).toBeInTheDocument()
  })

  it("does not allow re-adding an already-selected custom value", async () => {
    const user = userEvent.setup()
    const props = getProps({
      options: ["apple", "banana"],
      acceptNewOptions: true,
    })
    render(<Multiselect {...props} />)
    const input = screen.getByRole("combobox")

    // Add a custom value "mango"
    await user.type(input, "mango")
    expect(screen.getByText("Add: mango")).toBeInTheDocument()
    await user.keyboard("{Enter}")

    // Verify "mango" was added as a tag
    expect(screen.getByText("mango")).toBeVisible()

    // Type "mango" again — "Add: mango" should NOT appear
    await user.type(input, "mango")
    expect(screen.queryByText("Add: mango")).not.toBeInTheDocument()
  })

  it("activates bulk action via Enter when acceptNewOptions is true", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [],
      options: ["apple", "banana", "cherry"],
      acceptNewOptions: true,
    })
    render(<Multiselect {...props} />)
    const input = screen.getByRole("combobox")

    // Open dropdown and type a filter that matches multiple options
    await user.type(input, "a")

    // "Select X matches" bulk action should be visible
    const bulkAction = screen.getByText(/Select \d+ matches/)
    expect(bulkAction).toBeVisible()

    // "Select X matches" is the first visible row, so unfocused Enter activates it.
    await user.keyboard("{Enter}")

    // All matching options should now be selected as tags
    expect(screen.getByText("apple")).toBeVisible()
    expect(screen.getByText("banana")).toBeVisible()

    // The input should NOT have created "a" as a custom value
    expect(screen.queryByText("a", { exact: true })).not.toBeInTheDocument()
  })

  it("selects the first match on Enter instead of creating a matching query", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [],
      options: ["python", "pytorch"],
      acceptNewOptions: true,
      selectAll: 0,
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<Multiselect {...props} />)
    const input = screen.getByRole("combobox")

    await user.type(input, "py")
    expect(screen.getByText("Add: py")).toBeInTheDocument()
    expect(screen.getByText("python")).toBeVisible()

    await user.keyboard("{Enter}")

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["python"],
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
      }
    )
    expect(screen.queryByText("py", { exact: true })).not.toBeInTheDocument()
  })

  it("predictably produces case sensitive matches", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [],
      options: ["aa", "Aa", "aA"],
    })
    render(<Multiselect {...props} />)
    const selectboxInput = screen.getByRole("combobox")

    await user.type(selectboxInput, "aa")

    const options = screen.queryAllByRole("option")
    // First option is "Select X matches", followed by the matched options
    expect(options).toHaveLength(4)
    expect(options[0]).toHaveTextContent("Select 3 matches")
    const dataOptions = options.slice(1)
    expect(dataOptions[0]).toHaveTextContent("aa")
    expect(dataOptions[1]).toHaveTextContent("Aa")
    expect(dataOptions[2]).toHaveTextContent("aA")
  })

  it("uses filterMode=contains for match filtering and bulk selection labels", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [],
      options: ["apple", "grape", "banana"],
      filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_CONTAINS,
    })
    render(<Multiselect {...props} />)
    const selectboxInput = screen.getByRole("combobox")

    await user.type(selectboxInput, "AP")

    const options = screen.queryAllByRole("option")
    expect(options).toHaveLength(3)
    expect(options[0]).toHaveTextContent("Select 2 matches")
    expect(options[1]).toHaveTextContent("apple")
    expect(options[2]).toHaveTextContent("grape")
  })

  it("keeps all options visible and disables typing (inputmode=none) when filterMode is none", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [],
      options: ["yes", "no", "maybe"],
      filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_NONE,
    })
    render(<Multiselect {...props} />)
    const input = screen.getByRole("combobox")

    expect(input).toHaveAttribute("inputmode", "none")
    expect(input).not.toHaveAttribute("readonly")

    await user.click(input)
    expect(screen.queryAllByRole("option")).toHaveLength(4)

    await user.type(input, "no")
    expect(screen.queryAllByRole("option")).toHaveLength(4)
  })

  it("allows Backspace to remove last tag when filterMode is none", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [0, 1],
      options: ["yes", "no", "maybe"],
      filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_NONE,
    })
    render(<Multiselect {...props} />)
    const input = screen.getByRole("combobox")

    expect(screen.getByRole("button", { name: "Remove no" })).toBeVisible()

    await user.click(input)
    await user.keyboard("{Backspace}")

    expect(
      screen.queryByRole("button", { name: "Remove no" })
    ).not.toBeInTheDocument()
  })

  describe("scroll position preservation", () => {
    it("preserves scroll position when removing an item", async () => {
      const user = userEvent.setup()
      const options = Array.from({ length: 20 }, (_, i) => `Option ${i + 1}`)
      const props = getProps({
        default: options.map((_, i) => i),
        options,
      })
      render(<Multiselect {...props} />)

      const multiselect = screen.getByTestId("stMultiSelect")
      // The tags container is the scrollable div inside the trigger
      const tagsContainer = multiselect.querySelector(
        "[data-testid='stMultiSelect'] div div"
      )?.firstElementChild?.firstElementChild

      expect(tagsContainer).not.toBeNull()
      if (!tagsContainer) {
        return
      }

      Object.defineProperty(tagsContainer, "scrollTop", {
        writable: true,
        configurable: true,
        value: 100,
      })
      tagsContainer.dispatchEvent(new Event("scroll", { bubbles: true }))

      const removeButtons = screen.getAllByRole("button", {
        name: /^Remove /,
      })
      await user.click(removeButtons[5])

      expect(tagsContainer.scrollTop).toBe(100)
    })

    it("preserves horizontal scroll position when removing an item in single-row mode", async () => {
      const user = userEvent.setup()
      const options = Array.from({ length: 20 }, (_, i) => `Option ${i + 1}`)
      const props = getProps({
        wrap: false,
        default: options.map((_, i) => i),
        options,
      })
      render(<Multiselect {...props} />)

      const tagsContainer = screen.getByTestId("stMultiSelectTagsContainer")
      Object.defineProperty(tagsContainer, "scrollWidth", {
        configurable: true,
        value: 800,
      })
      Object.defineProperty(tagsContainer, "clientWidth", {
        configurable: true,
        value: 200,
      })
      Object.defineProperty(tagsContainer, "scrollLeft", {
        writable: true,
        configurable: true,
        value: 120,
      })
      act(() => {
        tagsContainer.dispatchEvent(new Event("scroll", { bubbles: true }))
      })

      const removeButtons = screen.getAllByRole("button", {
        name: /^Remove /,
      })
      await user.click(removeButtons[5])

      await waitFor(() => {
        expect(tagsContainer.scrollLeft).toBe(120)
      })
    })
  })

  describe("on mobile", () => {
    beforeEach(() => {
      vi.spyOn(MobileUtil, "isMobile").mockReturnValue(true)
    })

    it("allows typing when acceptNewOptions is true even with few options", async () => {
      const user = userEvent.setup()
      const props = getProps({
        acceptNewOptions: true,
        options: ["a", "b", "c"],
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<Multiselect {...props} />)
      const selectboxInput = screen.getByRole("combobox")
      await user.type(selectboxInput, "mobile new option")
      await user.keyboard("{enter}")
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["a", "mobile new option"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("keeps input readonly when acceptNewOptions is false and few options", async () => {
      const user = userEvent.setup()
      const props = getProps({
        acceptNewOptions: false,
        options: ["a", "b", "c"],
      })
      render(<Multiselect {...props} />)
      const input = screen.getByRole("combobox")
      expect(input).toHaveAttribute("readonly")
      await user.type(input, "should not type")
      // No creatable option is shown, since typing is blocked
      expect(screen.queryByText(/Add:/i)).not.toBeInTheDocument()
    })
  })

  describe("Select all and Select X matches", () => {
    it("selects all options from empty state", async () => {
      const user = userEvent.setup()
      const props = getProps({ default: [] })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<Multiselect {...props} />)

      // Open dropdown
      await user.click(screen.getByRole("button", { name: "Open" }))

      // Click "Select all"
      const selectAll = screen.getByText("Select all")
      await user.click(selectAll)

      // All options should be selected
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["a", "b", "c"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("selects all remaining options when some are already selected", async () => {
      const user = userEvent.setup()
      // Start with "a" already selected
      const props = getProps({ default: [0] })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<Multiselect {...props} />)

      // Open dropdown
      await user.click(screen.getByRole("button", { name: "Open" }))

      // Click "Select all"
      const selectAll = screen.getByText("Select all")
      await user.click(selectAll)

      // All options should be selected (a was already selected, b and c added)
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["a", "b", "c"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("selects matching options from empty state with search", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        options: ["apple", "apricot", "banana", "cherry"],
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<Multiselect {...props} />)

      // Type to filter
      const multiSelect = screen.getByRole("combobox")
      await user.type(multiSelect, "ap")

      // Should show "Select 2 matches"
      const selectMatches = screen.getByText("Select 2 matches")
      await user.click(selectMatches)

      // Only matching options should be selected
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["apple", "apricot"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("selects matching options when a matching item is already selected", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [0], // "apple" is already selected
        options: ["apple", "apricot", "banana", "cherry", "grape"],
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<Multiselect {...props} />)

      // Type to filter - "apple" is already selected, so only "apricot" shows
      const multiSelect = screen.getByRole("combobox")
      await user.type(multiSelect, "ap")

      // Should show "Select 2 matches"
      const selectMatches = screen.getByText("Select 2 matches")
      await user.click(selectMatches)

      // Only matching options should be selected
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["apple", "apricot", "grape"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("respects maxSelections when using Select all", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        options: ["a", "b", "c", "d", "e"],
        maxSelections: 3,
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<Multiselect {...props} />)

      // Open dropdown
      await user.click(screen.getByRole("button", { name: "Open" }))

      // Click "Select all"
      const selectAll = screen.getByText("Select all")
      await user.click(selectAll)

      // Only first 3 options should be selected (respecting maxSelections)
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["a", "b", "c"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("respects maxSelections when using Select all with existing selections", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [0], // "a" already selected
        options: ["a", "b", "c", "d", "e"],
        maxSelections: 3,
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<Multiselect {...props} />)

      // Open dropdown
      await user.click(screen.getByRole("button", { name: "Open" }))

      // Click "Select all"
      const selectAll = screen.getByText("Select all")
      await user.click(selectAll)

      // Only 2 more options should be added (a + 2 = 3 = maxSelections)
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["a", "b", "c"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("respects maxSelections when using Select X matches", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        options: ["apple", "apricot", "banana", "grape", "pineapple"],
        maxSelections: 2,
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<Multiselect {...props} />)

      // Type to filter
      const multiSelect = screen.getByRole("combobox")
      await user.type(multiSelect, "ap")

      // Should show "Select 4 matches"
      const selectMatches = screen.getByText("Select 4 matches")
      await user.click(selectMatches)

      // Only first 2 matches should be selected (respecting maxSelections)
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["apple", "apricot"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("does not show Select all when there are zero options", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [0], // "a" is already selected
        options: ["a"], // Only one option, and it's already selected
      })
      render(<Multiselect {...props} />)

      // Open dropdown - should show "no options" state since all are selected
      const multiSelect = screen.getByRole("combobox")
      await user.click(multiSelect)

      // Neither "Select all" nor "Select X matches" should appear
      expect(screen.queryByText("Select all")).not.toBeInTheDocument()
      expect(screen.queryByText(/Select \d+ matches/)).not.toBeInTheDocument()
    })

    it("does not show Select all when there is only one option", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        options: ["a"],
      })
      render(<Multiselect {...props} />)

      // Open dropdown
      await user.click(screen.getByRole("button", { name: "Open" }))

      // Should only see the single option, no "Select all"
      const options = screen.getAllByRole("option")
      expect(options.length).toBe(1)
      expect(options[0]).toHaveTextContent("a")
      expect(screen.queryByText("Select all")).not.toBeInTheDocument()
      expect(screen.queryByText(/Select.*matches/)).not.toBeInTheDocument()
    })

    it("does not show Select X matches when only one option matches search", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        options: ["apple", "banana", "cherry"],
      })
      render(<Multiselect {...props} />)

      // Type to filter - only "apple" matches
      const multiSelect = screen.getByRole("combobox")
      await user.type(multiSelect, "apple")

      // Should only see the single matching option
      const options = screen.getAllByRole("option")
      expect(options.length).toBe(1)
      expect(options[0]).toHaveTextContent("apple")
      expect(screen.queryByText("Select all")).not.toBeInTheDocument()
      expect(screen.queryByText(/Select.*matches/)).not.toBeInTheDocument()
    })

    it("shows Select all without search and Select X matches with search, never both", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        options: ["apple", "apricot", "banana"],
      })
      render(<Multiselect {...props} />)

      // Open dropdown without search
      await user.click(screen.getByRole("button", { name: "Open" }))

      // Should show "Select all", not "Select X matches"
      expect(screen.getByText("Select all")).toBeInTheDocument()
      expect(screen.queryByText(/Select.*matches/)).not.toBeInTheDocument()

      // Now type to search
      const multiSelect = screen.getByRole("combobox")
      await user.type(multiSelect, "ap")

      // Should show "Select X matches", not "Select all"
      expect(screen.getByText("Select 2 matches")).toBeInTheDocument()
      expect(screen.queryByText("Select all")).not.toBeInTheDocument()
    })

    it("switches back to Select all when search is cleared", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        options: ["apple", "apricot", "banana"],
      })
      render(<Multiselect {...props} />)

      // Open dropdown and search
      const multiSelect = screen.getByRole("combobox")
      await user.click(multiSelect)
      await user.type(multiSelect, "ap")

      // Should show "Select X matches"
      expect(screen.getByText("Select 2 matches")).toBeInTheDocument()

      // Clear search
      await user.clear(multiSelect)

      // Should show "Select all" again
      expect(screen.getByText("Select all")).toBeInTheDocument()
      expect(screen.queryByText(/Select.*matches/)).not.toBeInTheDocument()
    })

    it("does not show Select all when there are more than 1000 selectable options", async () => {
      vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(
        320
      )
      vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(
        300
      )
      const user = userEvent.setup()
      const options = Array.from({ length: 1001 }, (_, i) => `option_${i}`)
      const props = getProps({ default: [], options })
      render(<Multiselect {...props} />)

      await user.click(screen.getByRole("button", { name: "Open" }))

      expect(screen.queryByText("Select all")).not.toBeInTheDocument()
      // Options should still be visible
      expect(screen.getByText("option_0")).toBeVisible()
    })

    it("shows Select X matches when search narrows a 1000+ list to the threshold", async () => {
      vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(
        320
      )
      vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(
        300
      )
      const user = userEvent.setup()
      const options = [
        "needle_a",
        "needle_b",
        ...Array.from({ length: 1001 }, (_, i) => `item_${i}`),
      ]
      const props = getProps({
        default: [],
        options,
        filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_CONTAINS,
      })
      render(<Multiselect {...props} />)

      const multiSelect = screen.getByRole("combobox")
      await user.click(multiSelect)
      await user.type(multiSelect, "needle")

      expect(screen.getByText("Select 2 matches")).toBeVisible()
      expect(screen.queryByText("Select all")).not.toBeInTheDocument()
    })

    it("shows Select all when there are exactly 1000 selectable options", async () => {
      vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(
        320
      )
      vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(
        300
      )
      const user = userEvent.setup()
      const options = Array.from({ length: 1000 }, (_, i) => `option_${i}`)
      const props = getProps({ default: [], options })
      render(<Multiselect {...props} />)

      await user.click(screen.getByRole("button", { name: "Open" }))

      expect(screen.getByText("Select all")).toBeVisible()
    })

    it("never shows Select all when selectAll is 0, so Enter selects the first match", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        options: ["apple", "apricot", "banana"],
        selectAll: 0,
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      render(<Multiselect {...props} />)

      await user.click(screen.getByRole("button", { name: "Open" }))
      expect(screen.queryByText("Select all")).not.toBeInTheDocument()

      const input = screen.getByRole("combobox")
      await user.type(input, "ap")
      expect(screen.queryByText(/Select \d+ matches/)).not.toBeInTheDocument()
      expect(screen.getByText("apple")).toBeVisible()
      expect(screen.getByText("apricot")).toBeVisible()

      await user.keyboard("{Enter}")

      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["apple"],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: true,
        }
      )
      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalledWith(
        props.element.id,
        ["apple", "apricot"],
        expect.anything()
      )
    })

    it("shows Select all on large lists when selectAll is -1", async () => {
      vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(
        320
      )
      vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(
        300
      )
      const user = userEvent.setup()
      const options = Array.from({ length: 1001 }, (_, i) => `option_${i}`)
      const props = getProps({ default: [], options, selectAll: -1 })
      render(<Multiselect {...props} />)

      await user.click(screen.getByRole("button", { name: "Open" }))

      expect(screen.getByText("Select all")).toBeVisible()
    })

    it("hides Select all when selectable options exceed a custom threshold", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        options: ["a", "b", "c", "d"],
        selectAll: 3,
      })
      render(<Multiselect {...props} />)

      await user.click(screen.getByRole("button", { name: "Open" }))
      expect(screen.queryByText("Select all")).not.toBeInTheDocument()
    })

    it("shows Select all when selectable options fall to a custom threshold", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [0],
        options: ["a", "b", "c", "d"],
        selectAll: 3,
      })
      render(<Multiselect {...props} />)

      await user.click(screen.getByRole("button", { name: "Open" }))
      expect(screen.getByText("Select all")).toBeVisible()
    })

    it("shows Select X matches when search drops to a custom threshold", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        options: [
          "apple",
          "apricot",
          "avocado",
          "banana",
          "blueberry",
          "cherry",
        ],
        selectAll: 3,
        filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_CONTAINS,
      })
      render(<Multiselect {...props} />)

      const multiSelect = screen.getByRole("combobox")
      await user.type(multiSelect, "ap")

      expect(screen.getByText("Select 2 matches")).toBeVisible()
      expect(screen.queryByText("Select all")).not.toBeInTheDocument()
    })

    it("does not count custom chips toward the selectAll threshold", async () => {
      const user = userEvent.setup()
      const props = getProps({
        default: [],
        options: ["red", "green", "blue"],
        selectAll: 2,
        acceptNewOptions: true,
        rawValues: ["purple"],
        setValue: true,
      })
      render(<Multiselect {...props} />)

      await user.click(screen.getByRole("button", { name: "Open" }))

      // Count unselected option entries, not selected chips: a custom value
      // must not drop 3 remaining options to 2.
      expect(screen.queryByText("Select all")).not.toBeInTheDocument()
      expect(screen.getByText("red")).toBeVisible()
    })
  })

  describe("pasting a list", () => {
    /** Renders the widget, focuses its input, and pastes the text. */
    const pasteInto = async (
      text: string,
      elementProps: Partial<MultiSelectProto> = {}
    ): Promise<{
      input: HTMLElement
      setStringArrayValueSpy: ReturnType<typeof vi.spyOn>
    }> => {
      const user = userEvent.setup()
      const props = getProps(elementProps)
      const setStringArrayValueSpy = vi.spyOn(
        props.widgetMgr,
        "setStringArrayValue"
      )
      render(<Multiselect {...props} />)
      setStringArrayValueSpy.mockClear()

      const input = screen.getByRole("combobox")
      await user.click(input)
      await user.paste(text)
      return { input, setStringArrayValueSpy }
    }

    it("adds all matching values in a single commit", async () => {
      const { input, setStringArrayValueSpy } = await pasteInto("c\nb\n")

      expect(setStringArrayValueSpy).toHaveBeenCalledTimes(1)
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        "1",
        ["a", "c", "b"],
        expect.objectContaining({ fromUser: true })
      )
      // The open dropdown hides the chips from the accessibility tree.
      expect(
        screen.getByRole("button", { name: "Remove b", hidden: true })
      ).toBeVisible()
      expect(input).toHaveValue("")
    })

    it("keeps values that match no option in the input", async () => {
      const { input, setStringArrayValueSpy } =
        await pasteInto("b, foo, c, bar")

      expect(setStringArrayValueSpy).toHaveBeenCalledTimes(1)
      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        "1",
        ["a", "b", "c"],
        expect.objectContaining({ fromUser: true })
      )
      expect(input).toHaveValue("foo, bar")
      expect(screen.getByText("No results")).toBeVisible()
    })

    it("does not restore dismissed values on the next selection change", async () => {
      const { input, setStringArrayValueSpy } = await pasteInto("b, foo")
      expect(input).toHaveValue("foo")

      await userEvent.keyboard("{Escape}")
      expect(input).toHaveValue("")
      await userEvent.keyboard("{Backspace}")

      expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
        "1",
        ["a"],
        expect.objectContaining({ fromUser: true })
      )
      expect(input).toHaveValue("")
    })

    it("explains why values over maxSelections were not added", async () => {
      const { input, setStringArrayValueSpy } = await pasteInto("b, c", {
        maxSelections: 2,
      })

      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        "1",
        ["a", "b"],
        expect.objectContaining({ fromUser: true })
      )
      expect(input).toHaveValue("c")
      expect(
        screen.getByText(/You can only select up to 2 options/)
      ).toBeVisible()
    })

    it("opens the dropdown to explain a paste without free slots", async () => {
      const user = userEvent.setup()
      const props = getProps({ maxSelections: 1 })
      const setStringArrayValueSpy = vi.spyOn(
        props.widgetMgr,
        "setStringArrayValue"
      )
      render(<Multiselect {...props} />)
      setStringArrayValueSpy.mockClear()

      const input = screen.getByRole("combobox")
      act(() => input.focus())
      expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
      await user.paste("b, c")

      expect(setStringArrayValueSpy).not.toHaveBeenCalled()
      expect(input).toHaveValue("b, c")
      expect(
        screen.getByText(/You can only select up to 1 option/)
      ).toBeVisible()
    })

    it("does not commit when every value is already selected", async () => {
      const { input, setStringArrayValueSpy } = await pasteInto("a, b", {
        default: [0, 1],
      })

      expect(setStringArrayValueSpy).not.toHaveBeenCalled()
      expect(input).toHaveValue("")
    })

    it("adds new options from lines when acceptNewOptions is true", async () => {
      const { setStringArrayValueSpy } = await pasteInto("b\nfoo", {
        acceptNewOptions: true,
      })

      expect(setStringArrayValueSpy).toHaveBeenCalledWith(
        "1",
        ["a", "b", "foo"],
        expect.objectContaining({ fromUser: true })
      )
    })

    it("pastes text that is not a list as filter text", async () => {
      const { input, setStringArrayValueSpy } = await pasteInto("b")

      expect(input).toHaveValue("b")
      expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    })

    it("ignores lists when filterMode is none", async () => {
      const { input, setStringArrayValueSpy } = await pasteInto("b, c", {
        filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_NONE,
      })

      expect(input).toHaveValue("")
      expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    })

    it("ignores paste events when disabled", () => {
      const props = getProps({}, { disabled: true })
      const setStringArrayValueSpy = vi.spyOn(
        props.widgetMgr,
        "setStringArrayValue"
      )
      render(<Multiselect {...props} />)
      setStringArrayValueSpy.mockClear()

      const input = screen.getByRole("combobox")
      // eslint-disable-next-line testing-library/prefer-user-event -- disabled input cannot be focused by userEvent, but Chromium dispatches paste onto it
      fireEvent.paste(input, {
        clipboardData: { getData: () => "b, foo" },
      })

      expect(setStringArrayValueSpy).not.toHaveBeenCalled()
      expect(input).toHaveValue("")
      expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
    })

    it("ignores lists when input is readOnly on mobile with few options", async () => {
      vi.spyOn(MobileUtil, "isMobile").mockReturnValue(true)
      const { input, setStringArrayValueSpy } = await pasteInto("b, foo")

      expect(input).toHaveAttribute("readonly")
      expect(setStringArrayValueSpy).not.toHaveBeenCalled()
      expect(input).toHaveValue("")
    })
  })

  describe("opening the dropdown", () => {
    it.each(["{ArrowDown}", "{ArrowUp}"])(
      "opens the closed dropdown on %s without committing",
      async key => {
        const user = userEvent.setup()
        const props = getProps()
        const setStringArrayValueSpy = vi.spyOn(
          props.widgetMgr,
          "setStringArrayValue"
        )
        render(<Multiselect {...props} />)
        setStringArrayValueSpy.mockClear()

        const input = screen.getByRole("combobox")
        act(() => input.focus())
        expect(screen.queryByRole("listbox")).not.toBeInTheDocument()

        await user.keyboard(key)

        expect(screen.getByRole("listbox")).toBeVisible()
        expect(setStringArrayValueSpy).not.toHaveBeenCalled()
      }
    )

    it("opens the closed dropdown with matching options when typing", async () => {
      const user = userEvent.setup()
      render(<Multiselect {...getProps()} />)

      const input = screen.getByRole("combobox")
      act(() => input.focus())
      expect(screen.queryByRole("listbox")).not.toBeInTheDocument()

      await user.keyboard("c")

      expect(input).toHaveValue("c")
      expect(screen.getByRole("option", { name: "c" })).toBeVisible()
      expect(
        screen.queryByRole("option", { name: "b" })
      ).not.toBeInTheDocument()
    })

    it("does not open or commit on Enter while the dropdown is closed", async () => {
      const user = userEvent.setup()
      const props = getProps()
      const setStringArrayValueSpy = vi.spyOn(
        props.widgetMgr,
        "setStringArrayValue"
      )
      render(<Multiselect {...props} />)
      setStringArrayValueSpy.mockClear()

      act(() => screen.getByRole("combobox").focus())
      await user.keyboard("{Enter}")

      expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
      expect(setStringArrayValueSpy).not.toHaveBeenCalled()
    })

    it("opens from empty space in the control but not from a tag", async () => {
      const user = userEvent.setup()
      render(<Multiselect {...getProps()} />)

      await user.click(screen.getByText("a"))
      expect(screen.queryByRole("listbox")).not.toBeInTheDocument()

      await user.click(screen.getByTestId("stMultiSelectTagsContainer"))
      expect(screen.getByRole("listbox")).toBeVisible()
      expect(screen.getByRole("combobox")).toHaveFocus()
    })

    it("does not open from the input or the control when disabled", async () => {
      const user = userEvent.setup()
      render(<Multiselect {...getProps({}, { disabled: true })} />)

      await user.click(screen.getByRole("combobox"))
      await user.click(screen.getByTestId("stMultiSelectTagsContainer"))

      expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
      expect(screen.getByRole("combobox")).not.toHaveFocus()
    })
  })

  describe("no-op interactions", () => {
    it.each([
      ["Escape", "escape"],
      ["a click outside", "outside"],
    ])(
      "does not commit or rerun when the dropdown closes via %s without a change",
      async (_name, closeVia) => {
        const user = userEvent.setup()
        const sendRerunBackMsg = vi.fn()
        const widgetMgr = new WidgetStateManager({
          sendRerunBackMsg,
          formsDataChanged: vi.fn(),
        })
        const props = getProps({}, { widgetMgr })
        const setStringArrayValueSpy = vi.spyOn(
          widgetMgr,
          "setStringArrayValue"
        )
        render(
          <>
            <span>Outside</span>
            <Multiselect {...props} />
          </>
        )
        setStringArrayValueSpy.mockClear()

        await user.click(screen.getByRole("button", { name: "Open" }))
        expect(screen.getByRole("listbox")).toBeVisible()
        if (closeVia === "escape") {
          await user.keyboard("{Escape}")
        } else {
          await user.click(screen.getByText("Outside"))
        }
        await act(async () => {
          await new Promise(resolve => {
            setTimeout(resolve, 0)
          })
        })

        expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
        expect(setStringArrayValueSpy).not.toHaveBeenCalled()
        expect(sendRerunBackMsg).not.toHaveBeenCalled()

        // A real selection still commits.
        await user.click(screen.getByRole("button", { name: "Open" }))
        await user.click(screen.getByRole("option", { name: "b" }))
        expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
          props.element.id,
          ["a", "b"],
          expect.objectContaining({ fromUser: true })
        )
      }
    )
  })
})

describe("Multiselect query param binding", () => {
  beforeEach(() => {
    vi.spyOn(Utils, "convertRemToPx").mockImplementation(mockConvertRemToPx)
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("registers query param binding on mount when queryParamKey is set", () => {
    const props = getProps({ queryParamKey: "my_multi" })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<Multiselect {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_multi",
      "string_array_value",
      ["a"],
      true,
      "repeated"
    )
  })

  it("unregisters query param binding on unmount", () => {
    const props = getProps({ queryParamKey: "my_multi" })
    const unregisterSpy = vi.spyOn(
      props.widgetMgr,
      "unregisterQueryParamBinding"
    )

    const { unmount } = render(<Multiselect {...props} />)

    // Clear any calls from React Strict Mode's initial mount/unmount/remount cycle
    unregisterSpy.mockClear()

    unmount()

    expect(props.widgetMgr.unregisterQueryParamBinding).toHaveBeenCalledWith(
      props.element.id
    )
  })

  it("does not register query param binding when queryParamKey is not set", () => {
    const props = getProps()
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<Multiselect {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).not.toHaveBeenCalled()
  })
})

describe("Multiselect tag accessibility", () => {
  beforeEach(() => {
    vi.spyOn(Utils, "convertRemToPx").mockImplementation(mockConvertRemToPx)
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  function getTags(): HTMLElement[] {
    return screen.getAllByLabelText(/.*/, {
      selector: "[data-tag]",
    })
  }

  it("renders tags with ARIA attributes and roving tabindex", () => {
    const props = getProps({
      default: [0, 1, 2],
      options: ["alpha", "beta", "gamma"],
    })
    render(<Multiselect {...props} />)

    const tags = getTags()
    expect(tags).toHaveLength(3)

    // Tags are wrapped in a group with accessible label
    const group = screen.getByRole("group", { name: "Selected values" })
    expect(group).toBeVisible()

    // Each tag has correct semantics
    expect(tags[0]).toHaveAttribute("aria-label", "alpha")
    expect(tags[1]).toHaveAttribute("aria-label", "beta")

    // Only first tag is tabbable (roving tabindex)
    expect(tags[0]).toHaveAttribute("tabindex", "0")
    expect(tags[1]).toHaveAttribute("tabindex", "-1")
    expect(tags[2]).toHaveAttribute("tabindex", "-1")
  })

  it("disables tag focus and hides remove buttons when disabled", () => {
    const props = getProps(
      { default: [0, 1], options: ["a", "b", "c"] },
      { disabled: true }
    )
    render(<Multiselect {...props} />)

    const tags = getTags()
    expect(tags[0]).toHaveAttribute("tabindex", "-1")
    expect(tags[1]).toHaveAttribute("tabindex", "-1")
    expect(
      screen.queryByRole("button", { name: "Remove a" })
    ).not.toBeInTheDocument()
  })

  it("navigates between tags with arrow keys, Home, and End", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [0, 1, 2],
      options: ["a", "b", "c"],
    })
    render(<Multiselect {...props} />)

    const tags = getTags()
    act(() => tags[0].focus())
    expect(tags[0]).toHaveFocus()

    // ArrowLeft on the first tag does not wrap to the last tag.
    await user.keyboard("{ArrowLeft}")
    expect(tags[0]).toHaveFocus()

    // ArrowRight moves to next
    await user.keyboard("{ArrowRight}")
    expect(tags[1]).toHaveFocus()
    expect(tags[0]).toHaveAttribute("tabindex", "-1")
    expect(tags[1]).toHaveAttribute("tabindex", "0")

    // ArrowLeft moves back
    await user.keyboard("{ArrowLeft}")
    expect(tags[0]).toHaveFocus()

    // End jumps to last
    await user.keyboard("{End}")
    expect(tags[2]).toHaveFocus()

    // Home jumps to first
    await user.keyboard("{Home}")
    expect(tags[0]).toHaveFocus()

    // ArrowRight from last moves to input
    await user.keyboard("{End}")
    await user.keyboard("{ArrowRight}")
    expect(screen.getByRole("combobox")).toHaveFocus()
  })

  it("removes a tag with Delete key", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [0, 1, 2],
      options: ["a", "b", "c"],
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    render(<Multiselect {...props} />)

    const tags = getTags()
    act(() => tags[0].focus())

    // Delete removes first tag
    await user.keyboard("{Delete}")
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      props.element.id,
      ["b", "c"],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("suppresses page scroll on Space without removing the focused tag", async () => {
    const user = userEvent.setup()
    const props = getProps({ default: [0, 1], options: ["a", "b", "c"] })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )
    render(<Multiselect {...props} />)
    setStringArrayValueSpy.mockClear()

    const [firstTag] = getTags()
    act(() => firstTag.focus())

    const preventedByKey: Record<string, boolean> = {}
    const recordKeyDown = (event: KeyboardEvent): void => {
      preventedByKey[event.key] = event.defaultPrevented
    }
    document.addEventListener("keydown", recordKeyDown)
    await user.keyboard(" x")
    document.removeEventListener("keydown", recordKeyDown)

    expect(preventedByKey).toEqual({ " ": true, x: false })
    expect(firstTag).toHaveFocus()
    expect(getTags()).toHaveLength(2)
    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
  })

  it("maintains correct tabindex after Backspace removal", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [0, 1, 2],
      options: ["a", "b", "c"],
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { rerender } = render(<Multiselect {...props} />)

    // Navigate to the middle tag via keyboard (ArrowRight from first)
    let tags = getTags()
    act(() => tags[0].focus())
    await user.keyboard("{ArrowRight}")
    expect(tags[1]).toHaveFocus()
    expect(tags[1]).toHaveAttribute("tabindex", "0")

    // Backspace removes focused tag; left neighbor gets tabindex=0
    await user.keyboard("{Backspace}")
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      props.element.id,
      ["a", "c"],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )

    // Simulate rerender with updated value (same widgetMgr instance)
    rerender(
      <Multiselect
        {...props}
        element={MultiSelectProto.create({
          ...props.element,
          default: [0, 2],
        })}
      />
    )

    tags = getTags()
    expect(tags).toHaveLength(2)
    // After removing middle tag, the right neighbor (now at index 1) is tabbable
    expect(tags[0]).toHaveAttribute("tabindex", "-1")
    expect(tags[1]).toHaveAttribute("tabindex", "0")
  })

  it("moves tabindex to left neighbor when last tag is Backspace-removed", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [0, 1, 2],
      options: ["a", "b", "c"],
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")
    const { rerender } = render(<Multiselect {...props} />)

    // Navigate to the last tag
    let tags = getTags()
    act(() => tags[0].focus())
    await user.keyboard("{End}")
    expect(tags[2]).toHaveFocus()

    // Backspace last tag — no right neighbor, so left gets focus
    await user.keyboard("{Backspace}")
    expect(props.widgetMgr.setStringArrayValue).toHaveBeenLastCalledWith(
      props.element.id,
      ["a", "b"],
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )

    rerender(
      <Multiselect
        {...props}
        element={MultiSelectProto.create({
          ...props.element,
          default: [0, 1],
        })}
      />
    )

    tags = getTags()
    expect(tags).toHaveLength(2)
    // Left neighbor (index 1) should now be tabbable
    expect(tags[0]).toHaveAttribute("tabindex", "-1")
    expect(tags[1]).toHaveAttribute("tabindex", "0")
  })

  it("moves focus to input when the last tag is removed", async () => {
    const user = userEvent.setup()
    const props = getProps({
      default: [0],
      options: ["a", "b", "c"],
    })
    render(<Multiselect {...props} />)

    const tags = getTags()
    act(() => tags[0].focus())

    await user.keyboard("{Delete}")
    expect(screen.getByRole("combobox")).toHaveFocus()
  })

  describe("wrap", () => {
    const horizontalContext: IFlexContext = {
      direction: Direction.HORIZONTAL,
      isInHorizontalLayout: true,
      isDirectlyInColumn: false,
      isInRoot: false,
      isInContentWidthContainer: false,
    }

    it("keeps chips in a single, horizontally scrollable row when wrap is false", () => {
      const props = getProps({ wrap: false, rawValues: ["a"], setValue: true })
      render(<Multiselect {...props} />)

      const tagsContainer = screen.getByTestId("stMultiSelectTagsContainer")
      expect(tagsContainer).toHaveStyle({
        flexWrap: "nowrap",
        overflowX: "auto",
        overflowY: "hidden",
        // The native horizontal scrollbar is hidden (like st.tabs) so it can't
        // consume the pinned one-row height and clip chips; the edge fade is the
        // scroll affordance instead.
        scrollbarWidth: "none",
      })
    })

    it("wraps chips onto multiple rows when wrap is true", () => {
      const props = getProps({ wrap: true, rawValues: ["a"], setValue: true })
      render(<Multiselect {...props} />)

      const tagsContainer = screen.getByTestId("stMultiSelectTagsContainer")
      expect(tagsContainer).toHaveStyle({
        flexWrap: "wrap",
        overflowY: "auto",
        overflowX: "hidden",
      })
      // While wrapping, the vertical scrollbar is the intended overflow
      // affordance, so it must not be hidden.
      expect(tagsContainer).not.toHaveStyle({ scrollbarWidth: "none" })
    })

    it("resolves the auto default to no-wrap inside a horizontal container", () => {
      const props = getProps({ rawValues: ["a"], setValue: true })
      render(
        <FlexContext.Provider value={horizontalContext}>
          <Multiselect {...props} />
        </FlexContext.Provider>
      )

      const tagsContainer = screen.getByTestId("stMultiSelectTagsContainer")
      expect(tagsContainer).toHaveStyle({ flexWrap: "nowrap" })
    })

    it("resolves the auto default to wrapping outside a horizontal container", () => {
      const props = getProps({ rawValues: ["a"], setValue: true })
      render(<Multiselect {...props} />)

      const tagsContainer = screen.getByTestId("stMultiSelectTagsContainer")
      expect(tagsContainer).toHaveStyle({ flexWrap: "wrap" })
    })

    it("keeps the clear and dropdown controls pinned outside the scroll area when wrap is false", () => {
      const props = getProps({ wrap: false, rawValues: ["a"], setValue: true })
      render(<Multiselect {...props} />)

      const tagsContainer = screen.getByTestId("stMultiSelectTagsContainer")
      const clearButton = screen.getByRole("button", { name: "Clear all" })
      const openButton = screen.getByRole("button", { name: "Open" })

      expect(clearButton).toBeVisible()
      expect(openButton).toBeVisible()
      // The pinned controls must not live inside the horizontally scrolling area.
      expect(tagsContainer).not.toContainElement(clearButton)
      expect(tagsContainer).not.toContainElement(openButton)
    })
  })

  describe("wrap scroll affordance", () => {
    const mockScrollMetrics = (
      el: HTMLElement,
      metrics: { scrollLeft: number; scrollWidth: number; clientWidth: number }
    ): void => {
      Object.defineProperty(el, "scrollLeft", {
        configurable: true,
        writable: true,
        value: metrics.scrollLeft,
      })
      Object.defineProperty(el, "scrollWidth", {
        configurable: true,
        value: metrics.scrollWidth,
      })
      Object.defineProperty(el, "clientWidth", {
        configurable: true,
        value: metrics.clientWidth,
      })
    }

    const renderOverflowing = (
      elementProps: Partial<MultiSelectProto>,
      metrics: { scrollLeft: number; scrollWidth: number; clientWidth: number }
    ): HTMLElement => {
      render(<Multiselect {...getProps(elementProps)} />)
      const container = screen.getByTestId("stMultiSelectTagsContainer")
      mockScrollMetrics(container, metrics)
      act(() => {
        container.dispatchEvent(new Event("scroll"))
      })
      return container
    }

    it("fades only the end edge when scrolled to the start", async () => {
      const container = renderOverflowing(
        { wrap: false, rawValues: ["a"], setValue: true },
        { scrollLeft: 0, scrollWidth: 800, clientWidth: 200 }
      )
      await waitFor(() => {
        expect(container).toHaveAttribute("data-can-scroll-end")
      })
      expect(container).not.toHaveAttribute("data-can-scroll-start")
    })

    it("fades both edges when scrolled to the middle", async () => {
      const container = renderOverflowing(
        { wrap: false, rawValues: ["a"], setValue: true },
        { scrollLeft: 300, scrollWidth: 800, clientWidth: 200 }
      )
      await waitFor(() => {
        expect(container).toHaveAttribute("data-can-scroll-start")
      })
      expect(container).toHaveAttribute("data-can-scroll-end")
    })

    it("fades only the start edge when scrolled to the end", async () => {
      const container = renderOverflowing(
        { wrap: false, rawValues: ["a"], setValue: true },
        { scrollLeft: 600, scrollWidth: 800, clientWidth: 200 }
      )
      await waitFor(() => {
        expect(container).toHaveAttribute("data-can-scroll-start")
      })
      expect(container).not.toHaveAttribute("data-can-scroll-end")
    })

    it("never fades while wrapping, even when the content overflows", async () => {
      const container = renderOverflowing(
        { wrap: true, rawValues: ["a"], setValue: true },
        { scrollLeft: 0, scrollWidth: 800, clientWidth: 200 }
      )
      // Give the scroll handler a chance to (not) set the attributes.
      await waitFor(() => {
        expect(container).toBeVisible()
      })
      expect(container).not.toHaveAttribute("data-can-scroll-start")
      expect(container).not.toHaveAttribute("data-can-scroll-end")
    })

    it("scrolls the newest chip into view when a selection is added in single-row mode", async () => {
      const user = userEvent.setup()
      const props = getProps({
        wrap: false,
        default: [0],
        options: ["a", "b", "c"],
      })
      render(<Multiselect {...props} />)

      const container = screen.getByTestId("stMultiSelectTagsContainer")
      // Simulate an overflowing single row so scroll-to-end has an effect.
      mockScrollMetrics(container, {
        scrollLeft: 0,
        scrollWidth: 800,
        clientWidth: 200,
      })

      const input = screen.getByRole("combobox")
      await user.type(input, "b")
      await user.click(screen.getByRole("option"))

      // The container is scrolled to the end so the newest chip + input show.
      await waitFor(() => {
        expect(container.scrollLeft).toBe(800)
      })
    })
  })
})

describe("on_change='ignore' mode", () => {
  beforeEach(() => {
    vi.spyOn(Utils, "convertRemToPx").mockImplementation(mockConvertRemToPx)
  })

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

  const pickOption = async (value: string): Promise<void> => {
    const user = userEvent.setup()
    await user.click(screen.getByRole("button", { name: "Open" }))
    await user.click(screen.getByRole("option", { name: value }))
  }

  it("passes triggerRerun: false when ignoreRerun is true", async () => {
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps({ ignoreRerun: true, default: [] }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<Multiselect {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await pickOption("b")

    expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      ["b"],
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
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps({ ignoreRerun: false, default: [] }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<Multiselect {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await pickOption("b")

    expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      ["b"],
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
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps(
      {
        ignoreRerun: true,
        formId: "testForm",
        default: [],
      },
      { widgetMgr }
    )
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<Multiselect {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await pickOption("b")

    expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      ["b"],
      {
        formId: "testForm",
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(widgetMgr.getStringArrayValue(props.element)).toEqual(["b"])
  })

  it("does not commit on keystroke outside a form when ignoreRerun is true", async () => {
    const user = userEvent.setup()
    const props = getProps({ ignoreRerun: true, default: [] })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<Multiselect {...props} />)
    setStringArrayValueSpy.mockClear()

    const combobox = screen.getByRole("combobox")
    await user.click(combobox)
    await user.type(combobox, "b")

    expect(setStringArrayValueSpy).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false when clear is clicked", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps({ ignoreRerun: true, default: [0] }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<Multiselect {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await user.click(screen.getByRole("button", { name: "Clear all" }))

    expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      [],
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

  it("passes triggerRerun: false when a chip is removed", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps({ ignoreRerun: true, default: [0] }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<Multiselect {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await user.click(screen.getByRole("button", { name: "Remove a" }))

    expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      [],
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

  it("passes triggerRerun: false when select-all is committed with Enter", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps({ ignoreRerun: true, default: [] }, { widgetMgr })
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<Multiselect {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await user.click(screen.getByRole("button", { name: "Open" }))
    await user.keyboard("{Enter}")

    expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      ["a", "b", "c"],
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

  it("passes triggerRerun: false when a new option is committed with Enter", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps(
      {
        ignoreRerun: true,
        acceptNewOptions: true,
        // Hide Select all so Enter commits the typed option, not bulk-select.
        selectAll: 0,
        default: [],
      },
      { widgetMgr }
    )
    const setStringArrayValueSpy = vi.spyOn(
      props.widgetMgr,
      "setStringArrayValue"
    )

    render(<Multiselect {...props} />)
    setStringArrayValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const combobox = screen.getByRole("combobox")
    await user.type(combobox, "hello world!")
    await user.keyboard("{Enter}")

    expect(setStringArrayValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      ["hello world!"],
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
