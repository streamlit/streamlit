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

import { screen, waitFor, within } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"
import { vi } from "vitest"

import { MenuButton as MenuButtonProto, streamlit } from "@streamlit/protobuf"

import { FLOATING_OVERLAY_PORTAL_ID } from "~lib/components/core/Portal/constants"
import { BaseButtonKind } from "~lib/components/shared/BaseButton/styled-components"
import { mockEllipsizedLabels, render } from "~lib/test_util"
import { iconSizes } from "~lib/theme/primitives/iconSizes"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import MenuButton, { type Props } from "./MenuButton"

vi.mock("~lib/WidgetStateManager")

const sendBackMsg = vi.fn()

const getProps = (
  elementProps: Partial<MenuButtonProto> = {},
  widgetProps: Partial<Props> = {}
): Props => ({
  element: MenuButtonProto.create({
    id: "1",
    label: "Actions",
    options: ["Option A", "Option B", "Option C"],
    type: "secondary",
    ...elementProps,
  }),
  disabled: false,
  // @ts-expect-error - constructor expects a props object, not a callback
  widgetMgr: new WidgetStateManager(sendBackMsg),
  ...widgetProps,
})

describe("MenuButton widget", () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it("renders with correct className and label", () => {
    const props = getProps()
    render(<MenuButton {...props} />)

    const menuButton = screen.getByTestId("stMenuButton")
    expect(menuButton).toHaveClass("stMenuButton")

    const button = screen.getByTestId("stMenuButtonButton")
    expect(button).toHaveTextContent("Actions")
  })

  it("toggles menu open/closed on button click", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")

    // Open menu
    await user.click(button)
    const menuBody = await screen.findByTestId("stMenuButtonBody")
    expect(menuBody).toBeVisible()

    // Close menu by clicking button again
    await user.click(button)
    await waitFor(() => {
      expect(screen.queryByTestId("stMenuButtonBody")).not.toBeInTheDocument()
    })
  })

  it("mounts the menu popover in the shared floating overlay portal", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<MenuButton {...props} />)

    await user.click(screen.getByTestId("stMenuButtonButton"))
    const menuBody = await screen.findByTestId("stMenuButtonBody")

    const portalHost = document.getElementById(FLOATING_OVERLAY_PORTAL_ID)
    expect(portalHost).toContainElement(menuBody)
  })

  it("selects an option and triggers widget manager", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")
    await user.click(button)

    // Wait for menu to appear and click the menuitem
    await screen.findByTestId("stMenuButtonBody")
    const optionB = screen.getByRole("menuitem", { name: "Option B" })
    await user.click(optionB)

    // Wait for menu to close (indicates callback was invoked)
    await waitFor(() => {
      expect(screen.queryByTestId("stMenuButtonBody")).not.toBeInTheDocument()
    })

    expect(props.widgetMgr.setStringTriggerValue).toHaveBeenCalledWith(
      props.element.id,
      "Option B",
      { formId: undefined, fragmentId: undefined, fromUser: true }
    )
  })

  it("passes fragmentId when selecting option", async () => {
    const user = userEvent.setup()
    const props = getProps(undefined, { fragmentId: "myFragmentId" })
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")
    await user.click(button)

    // Wait for menu to appear and click the menuitem
    await screen.findByTestId("stMenuButtonBody")
    const optionA = screen.getByRole("menuitem", { name: "Option A" })
    await user.click(optionA)

    // Wait for menu to close (indicates callback was invoked)
    await waitFor(() => {
      expect(screen.queryByTestId("stMenuButtonBody")).not.toBeInTheDocument()
    })

    expect(props.widgetMgr.setStringTriggerValue).toHaveBeenCalledWith(
      props.element.id,
      "Option A",
      { formId: undefined, fragmentId: "myFragmentId", fromUser: true }
    )
  })

  it.each([
    ["disabled prop", {}, { disabled: true }],
    ["element.disabled", { disabled: true }, {}],
  ])("can be disabled via %s", (_desc, elementProps, widgetProps) => {
    const props = getProps(elementProps, widgetProps)
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")
    expect(button).toBeDisabled()
  })

  it("does not trigger callback when disabled", async () => {
    const user = userEvent.setup()
    const props = getProps({}, { disabled: true })
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")
    await user.click(button)

    expect(props.widgetMgr.setStringTriggerValue).not.toHaveBeenCalled()
  })

  it.each(["primary", "secondary", "tertiary"])(
    "renders %s button type",
    type => {
      const props = getProps({ type })
      render(<MenuButton {...props} />)

      const button = screen.getByTestId("stMenuButtonButton")
      expect(button).toHaveAttribute("kind", type)
    }
  )

  it("renders with help tooltip", async () => {
    const user = userEvent.setup()
    const props = getProps({ help: "This is help text" })
    render(<MenuButton {...props} />)

    const tooltipTarget = screen.getByTestId("stTooltipHoverTarget")
    await user.hover(tooltipTarget)

    const tooltipContent = await screen.findByTestId("stTooltipContent")
    expect(tooltipContent).toHaveTextContent("This is help text")
  })

  it("renders all menu options", async () => {
    const user = userEvent.setup()
    const props = getProps({ options: ["Export CSV", "Export JSON", "Print"] })
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")
    await user.click(button)

    // Wait for menu to appear and verify all options are visible via role queries
    await screen.findByTestId("stMenuButtonBody")
    expect(screen.getByRole("menuitem", { name: "Export CSV" })).toBeVisible()
    expect(screen.getByRole("menuitem", { name: "Export JSON" })).toBeVisible()
    expect(screen.getByRole("menuitem", { name: "Print" })).toBeVisible()
  })

  it("renders icon when provided", () => {
    const props = getProps({ icon: ":material/settings:" })
    render(<MenuButton {...props} />)

    // Verify button renders with the icon (the DynamicButtonLabel handles icon rendering)
    const button = screen.getByTestId("stMenuButtonButton")
    expect(button).toHaveTextContent("Actions")
  })

  it("extracts and renders leading material icons from options", async () => {
    const user = userEvent.setup()
    const props = getProps({
      options: [
        ":material/edit: Edit",
        ":material/delete: Delete",
        "No icon option",
      ],
    })
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")
    await user.click(button)

    // Wait for menu to appear
    const menuBody = await screen.findByTestId("stMenuButtonBody")

    // Check that options with icons render the icon via DynamicIcon (testId: stIconMaterial)
    // Scope to menu body to avoid matching the button's expand/collapse icon
    const materialIcons = within(menuBody).getAllByTestId("stIconMaterial")
    expect(materialIcons).toHaveLength(2)
    expect(materialIcons[0]).toHaveTextContent("edit")
    expect(materialIcons[1]).toHaveTextContent("delete")

    // Check that the text labels are rendered without the icon prefix
    expect(screen.getByRole("menuitem", { name: "Edit" })).toBeVisible()
    expect(screen.getByRole("menuitem", { name: "Delete" })).toBeVisible()
    expect(
      screen.getByRole("menuitem", { name: "No icon option" })
    ).toBeVisible()
  })

  it("renders option with material icon at the end as plain text", async () => {
    const user = userEvent.setup()
    const props = getProps({
      options: ["Export :material/download:"],
    })
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")
    await user.click(button)

    // Wait for menu to appear
    await screen.findByTestId("stMenuButtonBody")

    // Icon is not at the start, so it should be rendered as inline markdown icon
    // not extracted as a separate DynamicIcon in the menu option icon container
    const menuItem = screen.getByRole("menuitem")
    // The icon should still render via StreamlitMarkdown's material icon support
    expect(menuItem).toHaveTextContent("Export")
  })

  it.each([
    ":material/menu:",
    ":material/more_vert:",
    ":material/more_horiz:",
  ])("hides chevron when label is menu-style icon %s", label => {
    const props = getProps({ label })
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")
    // Chevron (expand_more) should never appear for menu-style icon labels
    expect(button).not.toHaveTextContent("expand_more")
  })

  it.each([
    ":material/menu:",
    ":material/more_vert:",
    ":material/more_horiz:",
  ])("hides chevron when icon is %s and label is empty", icon => {
    const props = getProps({ label: "", icon })
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")
    expect(button).toHaveTextContent(icon.slice(":material/".length, -1))
    expect(button).not.toHaveTextContent("expand_more")
  })

  it("shows chevron for regular labels", () => {
    const props = getProps({ label: "Actions" })
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")
    expect(button).toHaveTextContent("expand_more")
  })

  it("shows chevron when icon is menu-style but label has text", () => {
    const props = getProps({ label: "Actions", icon: ":material/more_vert:" })
    render(<MenuButton {...props} />)

    const button = screen.getByTestId("stMenuButtonButton")
    expect(button).toHaveTextContent("expand_more")
    expect(button).not.toHaveAttribute("aria-label")
  })

  it.each([
    [":material/more_vert:", "", "More options"],
    [":material/more_horiz:", "", "More options"],
    [":material/menu:", "", "Menu"],
    [undefined, ":material/more_vert:", "More options"],
  ])(
    "names the trigger and menu by purpose when icon is %s and label is %s",
    async (icon, label, expectedName) => {
      const user = userEvent.setup()
      const props = getProps({ label, icon })
      render(<MenuButton {...props} />)

      const button = screen.getByRole("button", { name: expectedName })
      expect(button).toBeVisible()
      expect(
        screen.queryByRole("button", {
          name: /more_vert|more_horiz|menu icon/,
        })
      ).not.toBeInTheDocument()

      await user.click(button)
      expect(screen.getByRole("menu", { name: expectedName })).toBeVisible()
    }
  )

  describe("size", () => {
    it("keeps the default height when size is unset", () => {
      render(<MenuButton {...getProps()} />)

      expect(screen.getByTestId("stMenuButtonButton")).toHaveStyle(
        "min-height: 2.5rem"
      )
    })

    it.each([
      ["xsmall", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_XSMALL, "1.5rem"],
      ["small", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_SMALL, "1.75rem"],
      ["medium", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_MEDIUM, "2rem"],
      ["large", streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_LARGE, "2.5rem"],
    ])("applies the %s height from the proto", (_name, size, minHeight) => {
      render(<MenuButton {...getProps({ size })} />)

      expect(screen.getByTestId("stMenuButtonButton")).toHaveStyle(
        `min-height: ${minHeight}`
      )
    })
  })

  describe("wrap=false", () => {
    mockEllipsizedLabels()

    it("keeps the chevron visible and sets the full label as a native title", () => {
      const props = getProps({ label: "A very long menu label", wrap: false })
      render(<MenuButton {...props} />)

      const button = screen.getByTestId("stMenuButtonButton")
      expect(button).toHaveTextContent("expand_more")
      const label = screen.getByTitle("A very long menu label")
      expect(label).toBeVisible()
      expect(label.parentElement).toHaveStyle({
        maxWidth: `calc(100% + ${iconSizes.lg} * 0.25)`,
        marginRight: `calc(-${iconSizes.lg} * 0.25)`,
      })
    })

    it("does not set a title when help is set (help tooltip takes over)", () => {
      const props = getProps({
        label: "A very long menu label",
        wrap: false,
        help: "Help wins",
      })
      render(<MenuButton {...props} />)

      expect(
        screen.queryByTitle("A very long menu label")
      ).not.toBeInTheDocument()
    })
  })

  it("renders no options gracefully", () => {
    const props = getProps({ options: [] })
    render(<MenuButton {...props} />)

    // Trigger button should be disabled with an empty options list.
    const button = screen.getByTestId("stMenuButtonButton")
    expect(button).toBeDisabled()
  })

  it("falls back to the secondary kind for unrecognized button types", () => {
    const props = getProps({ type: "unknown" })
    render(<MenuButton {...props} />)
    const button = screen.getByTestId("stMenuButtonButton")
    // Note: This assertion checks the forwarded 'kind' prop on the underlying
    // <button> element. This is an implementation detail exposed by Emotion's
    // prop forwarding. See BaseButton.tsx for the styled-component definition.
    expect(button).toHaveAttribute("kind", BaseButtonKind.SECONDARY)
  })

  describe("accessibility", () => {
    it("trigger button has aria-haspopup=menu", () => {
      const props = getProps()
      render(<MenuButton {...props} />)

      const button = screen.getByTestId("stMenuButtonButton")
      expect(button).toHaveAttribute("aria-haspopup", "menu")
    })

    it("aria-expanded reflects open/closed state", async () => {
      const user = userEvent.setup()
      const props = getProps()
      render(<MenuButton {...props} />)

      const button = screen.getByTestId("stMenuButtonButton")
      expect(button).toHaveAttribute("aria-expanded", "false")

      await user.click(button)
      await screen.findByTestId("stMenuButtonBody")
      expect(button).toHaveAttribute("aria-expanded", "true")

      await user.click(button)
      await waitFor(() => {
        expect(
          screen.queryByTestId("stMenuButtonBody")
        ).not.toBeInTheDocument()
      })
      expect(button).toHaveAttribute("aria-expanded", "false")
    })

    it("menu body has role=menu", async () => {
      const user = userEvent.setup()
      const props = getProps()
      render(<MenuButton {...props} />)

      await user.click(screen.getByTestId("stMenuButtonButton"))
      await screen.findByTestId("stMenuButtonBody")
      expect(screen.getByRole("menu")).toBeVisible()
    })

    it("menu items have role=menuitem", async () => {
      const user = userEvent.setup()
      const props = getProps()
      render(<MenuButton {...props} />)

      await user.click(screen.getByTestId("stMenuButtonButton"))
      await screen.findByTestId("stMenuButtonBody")

      const items = screen.getAllByRole("menuitem")
      expect(items).toHaveLength(3)
      expect(items[0]).toHaveTextContent("Option A")
      expect(items[1]).toHaveTextContent("Option B")
      expect(items[2]).toHaveTextContent("Option C")
    })

    it("uses generic aria-label when label is icon-only", async () => {
      const user = userEvent.setup()
      const props = getProps({ label: ":material/menu:" })
      render(<MenuButton {...props} />)

      await user.click(screen.getByTestId("stMenuButtonButton"))
      await screen.findByTestId("stMenuButtonBody")

      expect(screen.getByRole("menu")).toHaveAttribute("aria-label", "Menu")
    })

    it("restores focus to the trigger after Escape closes the menu", async () => {
      const user = userEvent.setup()
      const props = getProps()
      render(<MenuButton {...props} />)

      const button = screen.getByTestId("stMenuButtonButton")
      await user.click(button)
      await screen.findByTestId("stMenuButtonBody")

      await user.keyboard("{Escape}")

      await waitFor(() => {
        expect(
          screen.queryByTestId("stMenuButtonBody")
        ).not.toBeInTheDocument()
      })
      expect(button).toHaveFocus()
    })
  })
})
