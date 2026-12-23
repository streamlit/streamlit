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

import { act, createEvent, screen, waitFor } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"

import { streamlit } from "@streamlit/protobuf"

import IsSidebarContext from "~lib/components/core/IsSidebarContext"
import * as UseFloatingOverlay from "~lib/hooks/useFloatingOverlay"
import { render } from "~lib/test_util"
import { lightTheme } from "~lib/theme/themeConfigs"
import * as MobileUtil from "~lib/util/isMobile"
import { LabelVisibilityOptions } from "~lib/util/utils"

import Selectbox, { getInsertedText, type Props } from "./Selectbox"
import * as UseSyncEnterTargetFocus from "./useSyncComboBoxEnterTargetFocus"

vi.mock("~lib/WidgetStateManager")

const getProps = (props: Partial<Props> = {}): Props => ({
  value: "a",
  label: "Label",
  options: ["a", "b", "c"],
  disabled: false,
  onChange: vi.fn(),
  placeholder: "Select...",
  acceptNewOptions: false,
  filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_FUZZY,
  ...props,
})

/** Click the Open button to reveal the ComboBox dropdown. */
async function openDropdown(
  user: ReturnType<typeof userEvent.setup>
): Promise<void> {
  await user.click(screen.getByRole("button", { name: "Open" }))
}

/** Place the caret after the committed label so the next keystroke appends instead of replacing. */
function moveCaretToEnd(input: HTMLElement): void {
  if (!(input instanceof HTMLInputElement)) {
    throw new TypeError("Expected the combobox to be an input element")
  }
  input.setSelectionRange(input.value.length, input.value.length)
}

/** Force a non-zero viewport so the virtualizer renders a window of rows. */
function mockVirtualizerViewport(): void {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(320)
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300)
}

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

describe("Selectbox widget", () => {
  let props: Props

  afterEach(() => {
    vi.restoreAllMocks()
  })

  beforeEach(() => {
    props = getProps()
  })

  it("renders without crashing", () => {
    render(<Selectbox {...props} />)
    expect(screen.getByRole("combobox")).toBeVisible()
  })

  it("has correct className", () => {
    render(<Selectbox {...props} />)
    const selectbox = screen.getByTestId("stSelectbox")
    expect(selectbox).toHaveClass("stSelectbox")
  })

  it("renders a label", () => {
    render(<Selectbox {...props} />)
    expect(screen.getByTestId("stWidgetLabel")).toHaveTextContent(
      `${props.label}`
    )
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when hidden", () => {
    const currProps = getProps({
      labelVisibility: LabelVisibilityOptions.Hidden,
    })
    render(<Selectbox {...currProps} />)
    expect(screen.getByTestId("stWidgetLabel")).toHaveStyle(
      "visibility: hidden"
    )
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when collapsed", () => {
    const currProps = getProps({
      labelVisibility: LabelVisibilityOptions.Collapsed,
    })
    render(<Selectbox {...currProps} />)
    expect(screen.getByTestId("stWidgetLabel")).toHaveStyle("display: none")
  })

  it("pass placeholder prop correctly", () => {
    props = getProps({
      value: undefined,
      placeholder: "Please select",
    })
    render(<Selectbox {...props} />)
    expect(screen.getByPlaceholderText("Please select")).toBeVisible()
  })

  it("integrates with placeholder utility - disabled state when no options", () => {
    props = getProps({
      options: [],
      value: undefined,
      placeholder: "",
    })
    render(<Selectbox {...props} />)

    expect(screen.getByPlaceholderText("No options to select")).toBeVisible()
    expect(screen.getByRole("combobox")).toBeDisabled()
  })

  it("renders options", async () => {
    const user = userEvent.setup()
    render(<Selectbox {...props} />)
    await openDropdown(user)
    const options = screen.getAllByRole("option")

    expect(options).toHaveLength(props.options.length)
    options.forEach((option, index) => {
      expect(option).toHaveTextContent(props.options[index])
    })
  })

  it("virtualizes large option lists", async () => {
    mockVirtualizerViewport()
    const user = userEvent.setup()
    const largeOptions = Array.from(
      { length: 16_000 },
      (_, index) => `Option ${index}`
    )
    props = getProps({
      options: largeOptions,
      value: undefined,
    })
    render(<Selectbox {...props} />)

    await openDropdown(user)

    // Only a small window of the 16k options is rendered when virtualized:
    // an upper bound guards against rendering the full list, and asserting a
    // mid-window option is present guards against under-rendering (e.g. a
    // single row) that an upper bound alone would not catch.
    const renderedOptions = await screen.findAllByRole("option")
    expect(renderedOptions.length).toBeLessThan(100)
    expect(screen.getByRole("option", { name: "Option 0" })).toBeVisible()
    expect(screen.getByRole("option", { name: "Option 5" })).toBeVisible()
    expect(
      screen.queryByRole("option", { name: "Option 15999" })
    ).not.toBeInTheDocument()
  })

  it("could be disabled", () => {
    props = getProps({
      disabled: true,
    })
    render(<Selectbox {...props} />)
    expect(screen.getByRole("combobox")).toBeDisabled()
  })

  it("disables the clear button when the selectbox is disabled and has a value", async () => {
    const user = userEvent.setup()
    props = getProps({
      clearable: true,
      value: "a",
      disabled: true,
    })
    render(<Selectbox {...props} />)

    const clearButton = screen.getByRole("button", { name: "Clear value" })
    expect(clearButton).toHaveAttribute("data-disabled")
    expect(clearButton).toHaveStyle(
      `color: ${lightTheme.emotion.colors.fadedText40}`
    )

    await user.click(clearButton)
    expect(props.onChange).not.toHaveBeenCalled()
  })

  it("does not open the dropdown when disabled and clicked", async () => {
    const user = userEvent.setup()
    props = getProps({ disabled: true })
    render(<Selectbox {...props} />)
    await user.click(screen.getByRole("combobox"))
    expect(screen.queryByRole("option")).not.toBeInTheDocument()
  })

  it("does not open the dropdown when disabled and ArrowDown is pressed", async () => {
    const user = userEvent.setup()
    props = getProps({ disabled: true })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")
    await user.click(input)
    await user.keyboard("{ArrowDown}")
    expect(screen.queryByRole("option")).not.toBeInTheDocument()
  })

  it("does not open the dropdown when no options are available", async () => {
    const user = userEvent.setup()
    props = getProps({ options: [], value: undefined, placeholder: "" })
    render(<Selectbox {...props} />)
    await user.click(screen.getByRole("combobox"))
    expect(screen.queryByRole("option")).not.toBeInTheDocument()
  })

  it("is able to select an option", async () => {
    const user = userEvent.setup()
    render(<Selectbox {...props} />)
    await openDropdown(user)
    const options = screen.getAllByRole("option")
    await user.click(options[2])

    expect(props.onChange).toHaveBeenCalledWith("c")
    expect(screen.getByDisplayValue("c")).toBeVisible()
  })

  it("selects an option via arrow-nav + Enter (racHandledEnterRef path)", async () => {
    // Exercises the most complex keyboard path: ArrowDown navigates to "b"
    // which RAC commits via its onChange (setting racHandledEnterRef),
    // then Enter fires our bubble-phase handler which must NOT double-commit.
    const user = userEvent.setup()
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")

    await user.click(input)
    // With initial value "a" (index 0), ArrowDown navigates to "b" (index 1).
    // RAC's onChange("1") commits "b" and sets racHandledEnterRef.
    // Press Enter immediately after — our handler sees racHandledEnterRef=true
    // and skips, so the Streamlit onChange prop is called exactly once
    // total (not twice).
    await user.keyboard("{ArrowDown}{Enter}")

    await waitFor(() => {
      expect(props.onChange).toHaveBeenCalledWith("b")
    })
    expect(props.onChange).toHaveBeenCalledTimes(1)
    expect(screen.getByDisplayValue("b")).toBeVisible()
  })

  it("commits an exact typed match on Enter after opening", async () => {
    // Regression: Enter right after type must commit the filtered match even
    // when activedescendant sync has not landed yet (e2e fill+Enter path).
    const user = userEvent.setup()
    props = getProps({
      value: "components_iframe.py",
      options: ["components_iframe.py", "st_warning.py", "st_expander.py"],
    })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")

    await user.click(input)
    await user.clear(input)
    await user.type(input, "st_warning.py{Enter}")

    expect(props.onChange).toHaveBeenCalledWith("st_warning.py")
    expect(input).toHaveValue("st_warning.py")
  })

  it("syncs activedescendant while typing and keeps a later ArrowDown focus", async () => {
    const user = userEvent.setup()
    props = getProps({
      value: undefined,
      options: ["apple", "apricot", "banana"],
    })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")

    await user.click(input)
    await user.type(input, "ap")
    await expectActiveOption(input, "apple")
    // A late Enter-target retry must not snap focus back after ArrowDown.
    await user.keyboard("{ArrowDown}")
    await expectActiveOption(input, "apricot")
    await user.keyboard("{Enter}")
    expect(props.onChange).toHaveBeenCalledWith("apricot")
  })

  it("does not commit on Tab while the menu is open", async () => {
    const user = userEvent.setup()
    const options = ["apple", "apricot", "banana"]

    props = getProps({ value: undefined, options })
    const { unmount } = render(<Selectbox {...props} />)
    let input = screen.getByRole("combobox")
    await user.click(input)
    await expectActiveOption(input, "apple")
    await user.keyboard("{Tab}")
    expect(props.onChange).not.toHaveBeenCalled()
    unmount()

    props = getProps({ value: undefined, options })
    const again = render(<Selectbox {...props} />)
    input = screen.getByRole("combobox")
    await user.click(input)
    await user.type(input, "ap")
    await expectActiveOption(input, "apple")
    await user.keyboard("{ArrowDown}")
    await expectActiveOption(input, "apricot")
    await user.keyboard("{Tab}")
    expect(props.onChange).not.toHaveBeenCalled()
    again.unmount()

    props = getProps({
      value: undefined,
      options: ["apple"],
      acceptNewOptions: true,
    })
    render(<Selectbox {...props} />)
    input = screen.getByRole("combobox")
    await user.click(input)
    await user.type(input, "xyz")
    await expectActiveOption(input, /Add: xyz/i)
    await user.keyboard("{Tab}")
    expect(props.onChange).not.toHaveBeenCalled()
  })

  it("lists Add first so matches stay visible, and ArrowDown selects the first match", async () => {
    // Leading Add keeps best-ranked matches in view in a short dropdown.
    // ArrowDown before sync (focusedKey still null) must also skip Add.
    const user = userEvent.setup()
    props = getProps({
      value: undefined,
      options: Array.from({ length: 50 }, (_, i) => `apple-${i}`),
      acceptNewOptions: true,
    })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")

    await user.click(input)
    await user.type(input, "a")
    await waitFor(() => {
      const options = screen.getAllByRole("option")
      expect(options[0]).toHaveTextContent(/Add: a/i)
      expect(screen.getByRole("option", { name: "apple-0" })).toBeVisible()
    })
    await expectActiveOption(input, /Add: a/i)
    expect(screen.getByRole("option", { name: "Add: a" })).toHaveAttribute(
      "data-selectbox-option",
      "creatable"
    )
    expect(screen.getByRole("option", { name: "apple-0" })).toHaveAttribute(
      "data-selectbox-option",
      ""
    )
    await user.keyboard("{ArrowDown}")
    await expectActiveOption(input, "apple-0")
    await user.keyboard("{Enter}")
    expect(props.onChange).toHaveBeenCalledWith("apple-0")
  })

  it("does not change value on Enter when the highlighted row is already selected", async () => {
    // RAC commitSelection(true) re-fires onChange for the current key; the
    // bubble handler must not fall through to creatable / enterTarget commits.
    const user = userEvent.setup()
    props = getProps({
      value: "apple",
      options: ["apple", "apricot"],
      acceptNewOptions: true,
    })
    const { unmount } = render(<Selectbox {...props} />)
    let input = screen.getByRole("combobox")
    await user.click(input)
    await user.keyboard("{Control>}a{/Control}ap")
    await expectActiveOption(input, /Add: ap/i)
    await user.keyboard("{ArrowDown}")
    await expectActiveOption(input, "apple")
    let callsBeforeEnter = vi.mocked(props.onChange).mock.calls.length
    await user.keyboard("{Enter}")
    expect(props.onChange).toHaveBeenCalledTimes(callsBeforeEnter)
    expect(input).toHaveValue("apple")
    unmount()

    props = getProps({
      value: "apricot",
      options: ["apple", "apricot", "banana"],
    })
    render(<Selectbox {...props} />)
    input = screen.getByRole("combobox")
    await user.click(input)
    await user.type(input, "a")
    await expectActiveOption(input, "apple")
    await user.keyboard("{ArrowDown}")
    await expectActiveOption(input, "apricot")
    callsBeforeEnter = vi.mocked(props.onChange).mock.calls.length
    await user.keyboard("{Enter}")
    expect(props.onChange).toHaveBeenCalledTimes(callsBeforeEnter)
    expect(input).toHaveValue("apricot")
  }, 15000)

  it("doesn't filter options based on index", async () => {
    const user = userEvent.setup()
    render(<Selectbox {...props} />)
    const selectbox = screen.getByRole("combobox")
    await openDropdown(user)
    await user.clear(selectbox)
    await user.type(selectbox, "1")
    // None of ["a","b","c"] match "1" by label — no data options visible.
    // The empty-state wrapper has role="option" so we check that none of the
    // actual data options are present, and that the "No results" message shows.
    expect(screen.queryByRole("option", { name: "a" })).not.toBeInTheDocument()
    expect(screen.queryByRole("option", { name: "b" })).not.toBeInTheDocument()
    expect(screen.queryByRole("option", { name: "c" })).not.toBeInTheDocument()
    expect(screen.getByText("No results")).toBeVisible()
  })

  it("renders a styled empty state when no options match", async () => {
    const user = userEvent.setup()
    render(<Selectbox {...props} />)
    const selectbox = screen.getByRole("combobox")
    await openDropdown(user)
    await user.clear(selectbox)
    await user.type(selectbox, "1")
    // The empty state should be centered and sized like the other dropdown
    // empty states. The literal values below map to the theme tokens used by
    // StyledEmptyState: height => sizes.emptyDropdownHeight (5.625rem),
    // padding => spacing.sm (0.5rem), fontSize => fontSizes.sm (0.875rem).
    expect(screen.getByText("No results")).toHaveStyle({
      alignItems: "center",
      justifyContent: "center",
      height: "5.625rem",
      padding: "0.5rem",
      fontSize: "0.875rem",
    })
  })

  it("filters options based on label with case insensitive", async () => {
    const user = userEvent.setup()
    render(<Selectbox {...props} />)
    const selectbox = screen.getByRole("combobox")
    await openDropdown(user)

    await user.clear(selectbox)
    await user.type(selectbox, "b")
    let options = screen.getAllByRole("option")
    expect(options).toHaveLength(1)
    expect(options[0]).toHaveTextContent("b")

    await user.clear(selectbox)
    await user.type(selectbox, "B")
    options = screen.getAllByRole("option")
    expect(options).toHaveLength(1)
    expect(options[0]).toHaveTextContent("b")
  })

  it("restores the committed label when the already-selected option is clicked after filtering", async () => {
    // ComboBox `onChange` is not a pure alias of `onSelectionChange`:
    // react-stately skips `onChange` when the selected key is unchanged
    // (`useControlledState` bails on Object.is), so re-selecting the
    // committed option relies on RAC's resetInputValue() → onInputChange
    // path to restore the input and clear the filter.
    const user = userEvent.setup()
    const currProps = getProps({
      options: ["Apple", "Apricot", "Banana"],
      value: "Apple",
    })
    render(<Selectbox {...currProps} />)
    const input = screen.getByRole("combobox")
    expect(input).toHaveValue("Apple")

    await user.click(input)
    await user.keyboard("Ap")

    await waitFor(() => {
      expect(screen.getByRole("option", { name: "Apple" })).toBeVisible()
      expect(screen.getByRole("option", { name: "Apricot" })).toBeVisible()
    })
    expect(
      screen.queryByRole("option", { name: "Banana" })
    ).not.toBeInTheDocument()
    expect(input).toHaveValue("Ap")

    await user.click(screen.getByRole("option", { name: "Apple" }))

    await waitFor(() => {
      expect(input).toHaveValue("Apple")
    })
    expect(currProps.onChange).not.toHaveBeenCalled()

    await openDropdown(user)
    await waitFor(() => {
      expect(screen.getAllByRole("option")).toHaveLength(3)
    })
  })

  it("filters options with fuzzy (non-contiguous) matches", async () => {
    // Regression test for https://github.com/streamlit/streamlit/issues/16003
    // Without a pass-through defaultFilter, RAC's built-in "contains" filter
    // would intersect Streamlit's fuzzy result and drop non-contiguous matches
    // (e.g. "ape" matches "Grape" contiguously but "Apple" only fuzzily).
    const user = userEvent.setup()
    const currProps = getProps({
      options: ["Apple", "Apricot", "Banana", "Cherry", "Grape"],
      value: undefined,
    })
    render(<Selectbox {...currProps} />)
    const input = screen.getByRole("combobox")

    await user.click(input)
    await user.keyboard("ape")

    // Both "Grape" (contains "ape") and "Apple" (fuzzy: A-p-(pl)-e) must match.
    // Sorted by fuzzy score, "Grape" ranks first because "ape" is contiguous.
    await waitFor(() => {
      const options = screen.queryAllByRole("option")
      expect(options).toHaveLength(2)
      expect(options[0]).toHaveTextContent("Grape")
      expect(options[1]).toHaveTextContent("Apple")
    })
    expect(
      screen.queryByRole("option", { name: "Banana" })
    ).not.toBeInTheDocument()
    expect(screen.queryByText("No results")).not.toBeInTheDocument()
  })

  it("filters options with fuzzy match when no contiguous match exists", async () => {
    // Regression test for https://github.com/streamlit/streamlit/issues/16003
    // Queries with no contiguous substring in any option would previously be
    // filtered to empty by RAC's built-in "contains" filter, showing "No results"
    // even when Streamlit's fuzzy matcher had a valid match.
    const user = userEvent.setup()
    const currProps = getProps({
      options: ["Apple", "Apricot", "Banana", "Cherry", "Grape"],
      value: undefined,
    })
    render(<Selectbox {...currProps} />)
    const input = screen.getByRole("combobox")

    await user.click(input)
    // "aple" is not a contiguous substring of "Apple" but is a fuzzy match
    // (A-p(-p)-l-e). Only "Apple" should be shown.
    await user.keyboard("aple")

    await waitFor(() => {
      expect(screen.getByRole("option", { name: "Apple" })).toBeVisible()
    })
    expect(
      screen.queryByRole("option", { name: "Grape" })
    ).not.toBeInTheDocument()
    expect(screen.queryByText("No results")).not.toBeInTheDocument()
  })

  it("predictably produces case sensitive matches", async () => {
    const user = userEvent.setup()
    const currProps = getProps({
      options: ["aa", "Aa", "aA"],
      value: undefined,
    })
    render(<Selectbox {...currProps} />)
    const selectboxInput = screen.getByRole("combobox")

    await user.type(selectboxInput, "aa")

    await waitFor(() => {
      const options = screen.queryAllByRole("option")
      expect(options).toHaveLength(3)
      expect(options[0]).toHaveTextContent("aa")
      expect(options[1]).toHaveTextContent("Aa")
      expect(options[2]).toHaveTextContent("aA")
    })
  })

  it("filters options using contains mode", async () => {
    const user = userEvent.setup()
    const currProps = getProps({
      options: ["apple", "grape", "banana"],
      filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_CONTAINS,
      value: undefined,
    })
    render(<Selectbox {...currProps} />)
    const selectboxInput = screen.getByRole("combobox")

    await user.type(selectboxInput, "AP")

    await waitFor(() => {
      const options = screen.queryAllByRole("option")
      expect(options).toHaveLength(2)
      expect(options[0]).toHaveTextContent("apple")
      expect(options[1]).toHaveTextContent("grape")
      expect(
        screen.queryByRole("option", { name: "banana" })
      ).not.toBeInTheDocument()
    })
  })

  it("filters options using prefix mode", async () => {
    const user = userEvent.setup()
    const currProps = getProps({
      options: ["apple", "apricot", "grape"],
      filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_PREFIX,
      value: undefined,
    })
    render(<Selectbox {...currProps} />)
    const selectboxInput = screen.getByRole("combobox")

    await user.type(selectboxInput, "ap")

    await waitFor(() => {
      const options = screen.queryAllByRole("option")
      expect(options).toHaveLength(2)
      expect(options[0]).toHaveTextContent("apple")
      expect(options[1]).toHaveTextContent("apricot")
      expect(
        screen.queryByRole("option", { name: "grape" })
      ).not.toBeInTheDocument()
    })
  })

  it("keeps all options visible and blocks typing when filterMode is none", async () => {
    const user = userEvent.setup()
    const currProps = getProps({
      options: ["yes", "no", "maybe"],
      filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_NONE,
      value: undefined,
    })
    render(<Selectbox {...currProps} />)
    const selectboxInput = screen.getByRole("combobox")

    // filter_mode=None uses inputMode="none" (not readOnly) to suppress the
    // mobile software keyboard. readOnly would break both focus-on-click and
    // React Aria's keyboard navigation, so the input must stay editable-but-focusable.
    expect(selectboxInput).toHaveAttribute("inputmode", "none")
    expect(selectboxInput).not.toHaveAttribute("readonly")

    // Clicking focuses the input and opens the dropdown with the full list.
    await user.click(selectboxInput)
    await waitFor(() => {
      expect(screen.queryAllByRole("option")).toHaveLength(3)
    })
    // Enter-target sync must name the first option on open (no typing).
    await expectActiveOption(selectboxInput, "yes")

    // Typing is blocked, so no visible text is entered and the list stays
    // unfiltered. Using keyboard() (not type()) avoids an implicit re-click,
    // proving the earlier click is what focused the input.
    await user.keyboard("no")
    expect(selectboxInput).toHaveValue("")
    expect(screen.queryAllByRole("option")).toHaveLength(3)

    // Arrow/Enter navigation works straight after the click with no manual
    // focus() — this catches the click-then-keyboard focus regression. The
    // first option is already the aria Enter target, so one ArrowDown moves
    // to "no" (the second option).
    await user.keyboard("{ArrowDown}{Enter}")
    expect(currProps.onChange).toHaveBeenCalledWith("no")
  })

  it("blocks paste and IME composition input when filterMode is none", async () => {
    const user = userEvent.setup()
    const currProps = getProps({
      options: ["yes", "no", "maybe"],
      filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_NONE,
      value: undefined,
    })
    render(<Selectbox {...currProps} />)
    const selectboxInput = screen.getByRole("combobox")

    await user.click(selectboxInput)
    await waitFor(() => {
      expect(screen.queryAllByRole("option")).toHaveLength(3)
    })

    // Pasting must not enter text or filter the list: onPaste calls
    // preventDefault, so the input value never changes and the full list stays.
    await user.paste("maybe")
    expect(selectboxInput).toHaveValue("")
    expect(screen.queryAllByRole("option")).toHaveLength(3)

    // IME composition: onCompositionStart calls preventDefault as a best-effort
    // block. Real browsers may ignore preventDefault on compositionstart, so we
    // only assert that our handler requests cancellation (not that jsdom reports
    // the event as canceled, which would be a jsdom-only artifact). The value and
    // option list must stay unchanged regardless.
    const compositionEvent = createEvent.compositionStart(selectboxInput, {
      data: "n",
    })
    const preventDefaultSpy = vi.spyOn(compositionEvent, "preventDefault")
    act(() => {
      selectboxInput.dispatchEvent(compositionEvent)
    })
    expect(preventDefaultSpy).toHaveBeenCalled()
    expect(selectboxInput).toHaveValue("")
    expect(screen.queryAllByRole("option")).toHaveLength(3)
  })

  it("replaces the committed label when typing after focus (type-to-search)", async () => {
    // Regression test for https://github.com/streamlit/streamlit/issues/15985
    // With a value already committed, focusing and typing must start a fresh
    // search (replace the label) instead of appending behind it.
    const user = userEvent.setup()
    props = getProps({
      options: ["Apple", "Banana", "Cherry"],
      value: "Banana",
    })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")
    expect(input).toHaveValue("Banana")

    await user.click(input)
    await user.keyboard("Ch")

    // The committed "Banana" must be replaced, not appended to ("BananaCh").
    expect(input).toHaveValue("Ch")
    expect(screen.getByRole("option", { name: "Cherry" })).toBeVisible()
    expect(
      screen.queryByRole("option", { name: "Banana" })
    ).not.toBeInTheDocument()
  })

  it("replaces the committed label when the browser appends the keystroke", async () => {
    // Some browsers (e.g. Safari/WebKit) place the caret at the end of the
    // committed label on click-focus, appending the first keystroke to the
    // whole label. The change handler must still strip the label and keep only
    // the typed character(s), regardless of caret behavior.
    const user = userEvent.setup()
    props = getProps({
      options: ["Apple", "Banana", "Cherry"],
      value: "Banana",
    })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")

    await user.click(input)
    // Simulate the browser appending "c" behind the committed "Banana".
    moveCaretToEnd(input)
    await user.keyboard("c")

    expect(input).toHaveValue("c")
    await waitFor(() => {
      expect(screen.getByRole("option", { name: "Cherry" })).toBeVisible()
    })
    expect(
      screen.queryByRole("option", { name: "Banana" })
    ).not.toBeInTheDocument()
  })

  it("filters when the typed query equals the committed label", async () => {
    // Edge case of the type-to-search diff: committed "a", the user types "a"
    // so the browser reports "aa" and the diff yields "a" (== committed). This
    // is still a real edit and must activate filtering / open the dropdown,
    // not be mistaken for RAC's unchanged-label revert.
    const user = userEvent.setup()
    props = getProps({ options: ["a", "ab", "b"], value: "a" })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")

    await user.click(input)
    // Simulate the browser appending "a" behind the committed "a".
    moveCaretToEnd(input)
    await user.keyboard("a")

    expect(input).toHaveValue("a")
    // Filtering is active: "a"/"ab" match the query, "b" is filtered out.
    await waitFor(() => {
      expect(screen.getByRole("option", { name: "ab" })).toBeVisible()
    })
    expect(screen.queryByRole("option", { name: "b" })).not.toBeInTheDocument()
  })

  it("starts a fresh search over a committed value when acceptNewOptions is true", async () => {
    // The fresh-search strip also runs with acceptNewOptions, so typing over a
    // committed value yields the typed text ("foo" + "bar" -> "bar", offering
    // "Add: bar") instead of the 1.59.x append bug ("foobar"). Other
    // acceptNewOptions tests use value: undefined, so none cover this path.
    const user = userEvent.setup()
    props = getProps({
      options: ["foo", "other"],
      value: "foo",
      acceptNewOptions: true,
    })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")
    expect(input).toHaveValue("foo")

    await user.click(input)
    // Simulate the browser appending the keystrokes behind the committed label.
    moveCaretToEnd(input)
    await user.keyboard("bar")

    expect(input).toHaveValue("bar")
    await waitFor(() => {
      expect(screen.getByRole("option", { name: /Add: bar/i })).toBeVisible()
    })
  })

  it("clears the typed query on Escape and restores the committed label", async () => {
    // Regression test for https://github.com/streamlit/streamlit/issues/16004
    // Escape while filtering must restore the committed label without changing
    // the committed value.
    const user = userEvent.setup()
    props = getProps({
      options: ["Apple", "Banana", "Cherry"],
      value: "Banana",
    })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")
    expect(input).toHaveValue("Banana")

    await user.click(input)
    await user.keyboard("Che")
    // The type-to-search behavior replaces the committed label with the query.
    expect(input).toHaveValue("Che")

    await user.keyboard("{Escape}")

    // The typed query is discarded; the committed label is restored.
    expect(input).toHaveValue("Banana")
    // No commit was made (Escape only discards the query).
    expect(props.onChange).not.toHaveBeenCalled()
  })

  it("clears the typed query on Escape when no value is committed", async () => {
    // Same as above, but with no initial value — Escape must empty the input
    // (restoring the empty "committed" state) rather than leaving the query.
    const user = userEvent.setup()
    props = getProps({
      options: ["Apple", "Banana", "Cherry"],
      value: null,
    })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")
    expect(input).toHaveValue("")

    await user.click(input)
    await user.keyboard("App")
    expect(input).toHaveValue("App")

    await user.keyboard("{Escape}")

    expect(input).toHaveValue("")
    expect(props.onChange).not.toHaveBeenCalled()
  })

  it("Escape without a typed query still clears a clearable committed value", async () => {
    // Escape has two contracts on a clearable selectbox:
    //  - while typing: discard the query, keep the committed value (see above)
    //  - while NOT typing: clear the committed value (pre-existing behavior,
    //    covered by the e2e test test_empty_selectbox_behaves_correctly)
    // This test guards the second contract so the #16004 fix does not
    // regress it.
    const user = userEvent.setup()
    props = getProps({
      options: ["Apple", "Banana", "Cherry"],
      value: "Banana",
      clearable: true,
    })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")

    await user.click(input)
    // No typing — press Escape immediately.
    await user.keyboard("{Escape}")

    expect(props.onChange).toHaveBeenCalledTimes(1)
    expect(props.onChange).toHaveBeenCalledWith(null)
  })

  it("clears the committed value via the clear button", async () => {
    const user = userEvent.setup()
    props = getProps({ value: "b", clearable: true })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")
    expect(input).toHaveValue("b")

    await user.click(screen.getByRole("button", { name: "Clear value" }))

    expect(props.onChange).toHaveBeenCalledTimes(1)
    expect(props.onChange).toHaveBeenCalledWith(null)
    expect(input).toHaveValue("")
    expect(
      screen.queryByRole("button", { name: "Clear value" })
    ).not.toBeInTheDocument()
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
  })

  it.each(["ArrowDown", "ArrowUp"])(
    "opens the dropdown on %s after keyboard focus",
    async key => {
      const user = userEvent.setup()
      render(<Selectbox {...props} />)

      await user.tab()
      expect(screen.getByRole("combobox")).toHaveFocus()
      expect(screen.queryByRole("listbox")).not.toBeInTheDocument()

      await user.keyboard(`{${key}}`)

      await waitFor(() => {
        expect(screen.getAllByRole("option")).toHaveLength(
          props.options.length
        )
      })
      expect(props.onChange).not.toHaveBeenCalled()
    }
  )

  it("updates value if new value provided from parent", () => {
    const { rerender } = render(<Selectbox {...props} />)
    expect(screen.getByDisplayValue(props.options[0])).toBeVisible()

    props = getProps({ value: "b" })
    rerender(<Selectbox {...props} />)
    expect(screen.getByDisplayValue(props.options[1])).toBeVisible()
  })

  it("clears the input if the parent resets the value to null", () => {
    const { rerender } = render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")
    expect(input).toHaveValue("a")

    props = getProps({ value: null })
    rerender(<Selectbox {...props} />)

    expect(input).toHaveValue("")
    expect(props.onChange).not.toHaveBeenCalled()
  })

  it("preserves value after prop change and blur without selection", async () => {
    // Regression test for https://github.com/streamlit/streamlit/issues/13435
    // When value is set programmatically (e.g., via session state) and user
    // opens/closes dropdown without selecting, the new value should be preserved.
    const user = userEvent.setup()
    const { rerender } = render(<Selectbox {...props} />)

    expect(screen.getByDisplayValue(props.options[0])).toBeVisible()

    props = getProps({ value: "b" })
    rerender(<Selectbox {...props} />)
    expect(screen.getByDisplayValue(props.options[1])).toBeVisible()

    await openDropdown(user)

    // Close by clicking outside (blur) without making a selection
    await user.click(document.body)

    await waitFor(() => {
      expect(screen.getByDisplayValue("b")).toBeVisible()
    })
    expect(props.onChange).not.toHaveBeenCalled()
  })

  it("committedValueRef blur regression: selecting then tabbing shows selected value", async () => {
    // Validates that the committedValueRef pattern prevents the input from
    // reverting to the stale propValue when onBlur fires after RAC's onChange.
    const user = userEvent.setup()
    render(<Selectbox {...props} />)

    await openDropdown(user)
    const options = screen.getAllByRole("option")
    await user.click(options[2])

    // Selection is committed synchronously — input shows "c" immediately
    expect(screen.getByDisplayValue("c")).toBeVisible()

    // Click outside to trigger blur — committedValueRef prevents revert to "a"
    await user.click(document.body)

    expect(screen.getByDisplayValue("c")).toBeVisible()
  })

  it("does not commit changes when clicking outside of the selectbox", async () => {
    const user = userEvent.setup()
    render(<Selectbox {...props} />)
    const selectbox = screen.getByRole("combobox")
    await openDropdown(user)
    await user.clear(selectbox)
    await user.type(selectbox, "b")

    await user.click(document.body)

    await waitFor(() => {
      expect(props.onChange).not.toHaveBeenCalled()
      expect(screen.getByDisplayValue(props.options[0])).toBeVisible()
    })
  })

  it("does not call onChange when the user deletes characters", async () => {
    const user = userEvent.setup()
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")
    expect(input).toHaveValue("a")

    await user.click(input)
    await user.keyboard("{Backspace}")

    expect(props.onChange).not.toHaveBeenCalled()
    expect(input).not.toHaveValue("a")
  })

  it("allows new options when acceptNewOptions is true via Enter", async () => {
    const user = userEvent.setup()
    props = getProps({
      acceptNewOptions: true,
      value: undefined,
    })
    render(<Selectbox {...props} />)
    const selectboxInput = screen.getByRole("combobox")
    await user.type(selectboxInput, "hello world!")
    await user.keyboard("{enter}")
    expect(props.onChange).toHaveBeenCalledTimes(1)
    expect(props.onChange).toHaveBeenCalledWith("hello world!")
    expect(screen.getByDisplayValue("hello world!")).toBeVisible()
    // Custom values stay outside localSelectedKey; RAC does not auto-close.
    await waitFor(() => {
      expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
    })
    // A second Enter must not replace the created value with the first option.
    await user.keyboard("{Enter}")
    expect(props.onChange).toHaveBeenCalledTimes(1)
    expect(selectboxInput).toHaveValue("hello world!")
  })

  it("allows new options when acceptNewOptions is true via clicking Add option", async () => {
    const user = userEvent.setup()
    props = getProps({
      acceptNewOptions: true,
      value: undefined,
    })
    render(<Selectbox {...props} />)
    const selectboxInput = screen.getByRole("combobox")

    // user.click focuses the input AND opens the dropdown (via RAC's press handler).
    // keyboard enters text without another click or blur/focus cycle.
    await user.click(selectboxInput)
    await user.keyboard("hello world!")

    await waitFor(() => {
      expect(
        screen.getByRole("option", { name: /Add: hello world!/i })
      ).toBeVisible()
    })
    await user.click(
      screen.getByRole("option", { name: /Add: hello world!/i })
    )

    expect(props.onChange).toHaveBeenCalledTimes(1)
    expect(props.onChange).toHaveBeenCalledWith("hello world!")
  })

  describe("on mobile", () => {
    beforeEach(() => {
      vi.spyOn(MobileUtil, "isMobile").mockReturnValue(true)
    })

    it("allows typing when acceptNewOptions is true even with few options", async () => {
      const user = userEvent.setup()
      props = getProps({
        acceptNewOptions: true,
        options: ["a", "b", "c"],
        value: undefined,
      })
      render(<Selectbox {...props} />)
      const selectboxInput = screen.getByRole("combobox")
      await user.type(selectboxInput, "mobile new option")
      await user.keyboard("{enter}")
      expect(props.onChange).toHaveBeenCalledWith("mobile new option")
    })

    it("keeps input readonly when acceptNewOptions is false and few options", async () => {
      const user = userEvent.setup()
      props = getProps({ acceptNewOptions: false, options: ["a", "b", "c"] })
      render(<Selectbox {...props} />)
      const input = screen.getByRole("combobox")
      expect(input).toHaveAttribute("readonly")
      await user.type(input, "should not type")
      expect(screen.queryByText(/Add:/i)).not.toBeInTheDocument()
    })

    it("uses inputMode=none instead of readonly for filterMode none", () => {
      // On mobile, a small non-creatable selectbox normally gets `readonly` to
      // suppress the software keyboard (see the test above). filter_mode=None
      // must opt out of that via the `!isFilterNone` term and instead rely on
      // inputMode="none", so the input stays focusable for React Aria keyboard
      // navigation while the mobile keyboard is still suppressed. Desktop tests
      // run with isMobile() false, so this is the only place the mobile-gated
      // `!isFilterNone` term is exercised.
      props = getProps({
        acceptNewOptions: false,
        options: ["yes", "no", "maybe"],
        filterMode: streamlit.SelectWidgetFilterMode.FILTER_MODE_NONE,
      })
      render(<Selectbox {...props} />)
      const input = screen.getByRole("combobox")
      expect(input).toHaveAttribute("inputmode", "none")
      expect(input).not.toHaveAttribute("readonly")
    })
  })

  it("does not allow new options when acceptNewOptions is false", async () => {
    const user = userEvent.setup()
    props = getProps({
      acceptNewOptions: false,
      value: undefined,
    })
    render(<Selectbox {...props} />)
    const selectboxInput = screen.getByRole("combobox")
    await user.type(selectboxInput, "hello world!")
    await user.keyboard("{enter}")
    expect(props.onChange).not.toHaveBeenCalled()
  })

  describe("before React Aria focuses the Enter target", () => {
    beforeEach(() => {
      // Stub the focus-sync hook so React Aria's focusedKey stays empty
      // after typing. That exercises Selectbox's keyboard fallbacks for
      // Enter and ArrowDown.
      vi.spyOn(
        UseSyncEnterTargetFocus,
        "useSyncComboBoxEnterTargetFocus"
      ).mockImplementation(() => undefined)
    })

    it("commits the first match on Enter", async () => {
      const user = userEvent.setup()
      props = getProps({
        value: undefined,
        options: ["apple", "apricot", "banana"],
      })
      render(<Selectbox {...props} />)
      const input = screen.getByRole("combobox")

      await user.click(input)
      await user.type(input, "apr")
      expect(input).not.toHaveAttribute("aria-activedescendant")
      await user.keyboard("{Enter}")

      expect(props.onChange).toHaveBeenCalledTimes(1)
      expect(props.onChange).toHaveBeenCalledWith("apricot")
      expect(input).toHaveValue("apricot")
      await waitFor(() => {
        expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
      })
    })

    it("commits the typed text as a new option on Enter", async () => {
      const user = userEvent.setup()
      props = getProps({
        value: undefined,
        options: ["apple"],
        acceptNewOptions: true,
      })
      render(<Selectbox {...props} />)
      const input = screen.getByRole("combobox")

      await user.click(input)
      await user.type(input, "xyz")
      expect(input).not.toHaveAttribute("aria-activedescendant")
      await user.keyboard("{Enter}")

      expect(props.onChange).toHaveBeenCalledTimes(1)
      expect(props.onChange).toHaveBeenCalledWith("xyz")
      expect(input).toHaveValue("xyz")
      await waitFor(() => {
        expect(screen.queryByRole("listbox")).not.toBeInTheDocument()
      })
    })

    it("skips the leading Add row on ArrowDown", async () => {
      const user = userEvent.setup()
      props = getProps({
        value: undefined,
        options: ["apple-0", "apple-1"],
        acceptNewOptions: true,
      })
      render(<Selectbox {...props} />)
      const input = screen.getByRole("combobox")

      await user.click(input)
      await user.type(input, "a")
      expect(screen.getAllByRole("option")[0]).toHaveTextContent(/Add: a/i)
      expect(input).not.toHaveAttribute("aria-activedescendant")

      await user.keyboard("{ArrowDown}")
      await expectActiveOption(input, "apple-0")
      await user.keyboard("{Enter}")

      expect(props.onChange).toHaveBeenCalledTimes(1)
      expect(props.onChange).toHaveBeenCalledWith("apple-0")
    })
  })
})

describe("Selectbox widget with optional props", () => {
  it("renders no label element if no text provided", () => {
    const props = getProps({ label: undefined })
    render(<Selectbox {...props} />)

    expect(screen.queryByTestId("stWidgetLabel")).not.toBeInTheDocument()
  })

  it("renders TooltipIcon if help text provided", () => {
    const props = getProps({ help: "help text" })
    render(<Selectbox {...props} />)

    expect(screen.getByTestId("stTooltipIcon")).toBeVisible()
  })

  it("allows case sensitive new options to be added", async () => {
    const user = userEvent.setup()
    const props = getProps({
      options: ["aa", "Aa", "aA"],
      acceptNewOptions: true,
      value: undefined,
    })
    render(<Selectbox {...props} />)
    const selectboxInput = screen.getByRole("combobox")

    await user.type(selectboxInput, "AA")

    // "AA" is case-sensitively distinct from "aa", "Aa", "aA" → Add option shown
    expect(screen.getByRole("option", { name: /Add: AA/i })).toBeVisible()
  })
})

describe("Selectbox required and error props", () => {
  const ERROR_MESSAGE = "This field is required."

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("renders no required or error chrome by default", () => {
    render(<Selectbox {...getProps()} />)

    const input = screen.getByRole("combobox")
    expect(input).not.toHaveAttribute("aria-required")
    expect(input).not.toHaveAttribute("aria-invalid")
    expect(input).not.toHaveAttribute("aria-describedby")
    expect(screen.getByRole("group")).not.toHaveAttribute("data-invalid")
    expect(
      screen.queryByTestId("stWidgetLabelRequired")
    ).not.toBeInTheDocument()
    expect(
      screen.queryByTestId("stSelectboxErrorIcon")
    ).not.toBeInTheDocument()
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  })

  it("shows the required marker and sets aria-required when required", () => {
    render(<Selectbox {...getProps({ required: true })} />)

    expect(screen.getByTestId("stWidgetLabelRequired")).toHaveTextContent(
      "(required)"
    )
    const input = screen.getByRole("combobox")
    expect(input).toHaveAttribute("aria-required", "true")
    // Required alone is not an error.
    expect(input).not.toHaveAttribute("aria-invalid")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  })

  it.each([LabelVisibilityOptions.Hidden, LabelVisibilityOptions.Collapsed])(
    "omits the required marker but keeps aria-required when the label is %s",
    labelVisibility => {
      render(<Selectbox {...getProps({ required: true, labelVisibility })} />)

      expect(
        screen.queryByTestId("stWidgetLabelRequired")
      ).not.toBeInTheDocument()
      expect(screen.getByRole("combobox")).toHaveAttribute(
        "aria-required",
        "true"
      )
    }
  )

  it("shows the invalid chrome and announces the error", () => {
    render(
      <Selectbox
        {...getProps({ value: null, required: true, error: ERROR_MESSAGE })}
      />
    )

    expect(screen.getByTestId("stSelectboxErrorIcon")).toBeVisible()
    const alert = screen.getByRole("alert")
    expect(alert).toHaveTextContent(ERROR_MESSAGE)
    const input = screen.getByRole("combobox")
    expect(input).toHaveAttribute("aria-invalid", "true")
    expect(input.getAttribute("aria-describedby")?.split(" ")).toContain(
      alert.getAttribute("id")
    )
    expect(screen.getByRole("group")).toHaveAttribute("data-invalid")
  })

  it("does not clear a committed value on Escape when not clearable", async () => {
    const user = userEvent.setup()
    const props = getProps({
      options: ["Apple", "Banana", "Cherry"],
      value: "Banana",
      clearable: false,
      required: true,
    })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")

    expect(
      screen.queryByRole("button", { name: "Clear value" })
    ).not.toBeInTheDocument()

    await user.click(input)
    await user.keyboard("{Escape}")

    expect(props.onChange).not.toHaveBeenCalled()
    expect(input).toHaveValue("Banana")
  })

  it("never commits null for a custom value when not clearable", async () => {
    const user = userEvent.setup()
    const props = getProps({
      options: ["red", "green"],
      value: "purple",
      clearable: false,
      required: true,
      acceptNewOptions: true,
    })
    render(<Selectbox {...props} />)
    const input = screen.getByRole("combobox")
    expect(input).toHaveValue("purple")

    await user.click(input)
    await user.keyboard("{Escape}")
    expect(input).toHaveValue("purple")

    await user.clear(input)
    await user.click(document.body)

    expect(props.onChange).not.toHaveBeenCalled()
    await waitFor(() => {
      expect(input).toHaveValue("purple")
    })
  })
})

describe("Selectbox icon", () => {
  it("renders no icon by default", () => {
    render(<Selectbox {...getProps()} />)

    expect(screen.queryByTestId("stSelectboxIcon")).not.toBeInTheDocument()
  })

  it.each([
    ["an emoji", "👤", "stIconEmoji", "👤"],
    ["a material icon", ":material/public:", "stIconMaterial", "public"],
  ])(
    "renders %s as a decorative icon",
    (_description, icon, iconTestId, expectedText) => {
      render(<Selectbox {...getProps({ icon })} />)

      expect(screen.getByTestId("stSelectboxIcon")).toBeVisible()
      const iconElement = screen.getByTestId(iconTestId)
      expect(iconElement).toHaveTextContent(expectedText)
      expect(iconElement).toHaveAttribute("aria-hidden", "true")
    }
  )

  it("keeps the icon while typing a new option", async () => {
    const user = userEvent.setup()
    render(
      <Selectbox
        {...getProps({ icon: "👤", acceptNewOptions: true, value: undefined })}
      />
    )

    await user.type(screen.getByRole("combobox"), "zz")

    expect(screen.getByRole("option", { name: /Add: zz/i })).toBeVisible()
    // getByTestId throws on duplicates, so this also checks for a single icon.
    expect(screen.getByTestId("stSelectboxIcon")).toBeVisible()
  })

  it("keeps the icon when disabled", () => {
    render(
      <Selectbox {...getProps({ icon: ":material/lock:", disabled: true })} />
    )

    expect(screen.getByRole("combobox")).toBeDisabled()
    expect(screen.getByTestId("stSelectboxIcon")).toBeVisible()
  })
})

describe("Selectbox dropdown positioning", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  // Regression test for #16181: inside the sidebar, flip stays enabled and is
  // bounded by the viewport so a trigger near the bottom flips its dropdown up
  // instead of opening downward and overflowing. The bug set flipOptions to
  // false, disabling flip entirely.
  it("keeps flip enabled with a viewport boundary inside the sidebar", () => {
    const overlaySpy = vi.spyOn(UseFloatingOverlay, "useFloatingOverlay")
    render(
      <IsSidebarContext.Provider value={true}>
        <Selectbox {...getProps()} />
      </IsSidebarContext.Provider>
    )

    const options = overlaySpy.mock.calls[0][0]
    expect(options.flipOptions).toMatchObject({
      boundary: document.documentElement,
    })
    // Preserve the shared shift padding when overriding shiftOptions, rather
    // than falling back to Floating UI's 0 default (the reason the constant is
    // exported).
    expect(options.shiftOptions).toMatchObject({
      boundary: document.documentElement,
      padding: UseFloatingOverlay.SHIFT_VIEWPORT_PADDING,
    })
  })

  it("uses default flip/shift behavior outside the sidebar", () => {
    const overlaySpy = vi.spyOn(UseFloatingOverlay, "useFloatingOverlay")
    render(<Selectbox {...getProps()} />)

    const options = overlaySpy.mock.calls[0][0]
    expect(options.flipOptions).toBeUndefined()
    expect(options.shiftOptions).toBeUndefined()
  })
})

describe("getInsertedText", () => {
  it.each([
    // An unchanged label is not an insertion of new characters. Returning ""
    // here (rather than treating it as a replace) prevents the committed label
    // from clearing itself when RAC re-reports it on close/revert.
    ["Banana", "Banana", ""],
    ["Banana", "Bananac", "c"],
    ["Banana", "Bananach", "ch"],
    // Insertions at the start or middle are detected regardless of caret.
    ["male", "xmale", "x"],
    ["male", "mafle", "f"],
    // Repeated characters do not confuse the prefix/suffix diff.
    ["aa", "aaa", "a"],
    // Empty committed label: everything typed is the insertion.
    ["", "abc", "abc"],
  ])("returns %j -> %j = %j", (before, after, expected) => {
    expect(getInsertedText(before, after)).toBe(expected)
  })

  it.each([
    // Not pure insertions (characters removed/replaced) → null, so the caller
    // keeps the reported text as-is.
    ["male", "mole", null],
    ["Banana", "Cherry", null],
    ["male", "mal", null],
  ])("returns null for non-insertions %j -> %j", (before, after, expected) => {
    expect(getInsertedText(before, after)).toBe(expected)
  })
})
