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

import type { ReactNode } from "react"

import { Info } from "@emotion-icons/material-outlined"
import { act, screen, waitFor } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"

import IsDialogContext from "~lib/components/core/IsDialogContext"
import IsSidebarContext from "~lib/components/core/IsSidebarContext"
import { FLOATING_OVERLAY_PORTAL_ID } from "~lib/components/core/Portal/constants"
import { ViewStateContext } from "~lib/components/core/ViewStateContext"
import { render } from "~lib/test_util"
import { zIndices } from "~lib/theme/primitives/zIndices"

import { TOP_DISTANCE } from "./styled-components"
import Toolbar, {
  ToolbarAction,
  type ToolbarActionProps,
  ToolbarBesideContext,
  type ToolbarProps,
} from "./Toolbar"

const onExpand = vi.fn()
const onCollapse = vi.fn()

const getToolbarProps = (
  propOverrides: Partial<ToolbarProps> = {}
): ToolbarProps => ({
  onExpand: onExpand,
  onCollapse: onCollapse,
  isFullScreen: false,
  locked: true,
  ...propOverrides,
})

const getToolbarActionsProps = (
  propOverrides: Partial<ToolbarActionProps> = {}
): ToolbarActionProps => ({
  onClick: vi.fn(),
  icon: Info,
  label: "info",
  show_label: false,
  ...propOverrides,
})

describe("Toolbar element", () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it("renders a Toolbar", () => {
    render(
      <Toolbar {...getToolbarProps()}>
        <ToolbarAction {...getToolbarActionsProps()} />
      </Toolbar>
    )

    const toolbar = screen.getByTestId("stElementToolbar")
    expect(toolbar).toBeInTheDocument()
    expect(toolbar).toBeVisible()
    expect(toolbar).toHaveClass("stElementToolbar")

    // Check if toolbar buttons are rendered:
    const toolbarButton = screen.getAllByTestId("stElementToolbarButton")
    expect(toolbarButton).toHaveLength(2)
  })

  it("styles toolbar & buttons correctly", () => {
    render(<Toolbar {...getToolbarProps()} />)

    const toolbar = screen.getByTestId("stElementToolbar")
    // Check positioning of toolbar
    expect(toolbar).toHaveStyle(`top: ${TOP_DISTANCE}`)
    // A locked toolbar is shown, so it is raised to the `priority` layer
    expect(toolbar).toHaveStyle("z-index: 1")

    // Check styling of toolbar
    const toolbarButtonContainer = screen.getByTestId(
      "stElementToolbarButtonContainer"
    )
    expect(toolbarButtonContainer).toHaveStyle("padding: 0.25rem")
    expect(toolbarButtonContainer).toHaveStyle("color: rgba(47, 45, 43, 0.6)")
  })

  it("doesn't show toolbar if not locked", () => {
    render(
      <Toolbar {...getToolbarProps({ locked: false })}>
        <ToolbarAction {...getToolbarActionsProps()} />
      </Toolbar>
    )

    const toolbar = screen.getByTestId("stElementToolbar")
    expect(toolbar).toBeInTheDocument()
    // Should not be visible
    expect(toolbar).not.toBeVisible()
    // The hidden toolbar stays at the base layer
    expect(toolbar).toHaveStyle("z-index: 0")
  })

  it("allows expanding into fullscreen mode", async () => {
    const user = userEvent.setup()
    render(
      <Toolbar {...getToolbarProps()}>
        <ToolbarAction {...getToolbarActionsProps()} />
      </Toolbar>
    )

    const toolbar = screen.getByTestId("stElementToolbar")
    expect(toolbar).toBeInTheDocument()
    // Toolbar is always visible in fullscreen:
    expect(toolbar).toBeVisible()

    const toolbarButton = screen.getAllByRole("button")
    expect(toolbarButton).toHaveLength(2)
    // Clicking the second button should close the fullscreen mode
    await user.click(toolbarButton[1])

    // Check that onCollapse was clicked
    expect(onExpand).toHaveBeenCalled()
  })

  it("adapts to fullscreen mode", async () => {
    const user = userEvent.setup()
    render(
      <Toolbar {...getToolbarProps({ locked: false, isFullScreen: true })}>
        <ToolbarAction {...getToolbarActionsProps()} />
      </Toolbar>
    )

    const toolbar = screen.getByTestId("stElementToolbar")
    expect(toolbar).toBeInTheDocument()
    // Toolbar is always visible in fullscreen:
    expect(toolbar).toBeVisible()

    const toolbarButton = screen.getAllByRole("button")
    expect(toolbarButton).toHaveLength(2)
    // Clicking the second button should close the fullscreen mode
    await user.click(toolbarButton[1])

    // Check that onCollapse was clicked
    expect(onCollapse).toHaveBeenCalled()
  })

  it("deactivates fullscreen mode via props", () => {
    render(
      <Toolbar
        {...getToolbarProps({ locked: false, disableFullscreenMode: true })}
      >
        <ToolbarAction {...getToolbarActionsProps()} />
      </Toolbar>
    )

    // Check that there is only one toolbar button.
    // The fullscreen actions should not be visible.
    const toolbarButton = screen.getAllByTestId("stElementToolbarButton")
    expect(toolbarButton).toHaveLength(1)
  })

  it("uses a plain Fullscreen aria-label when labelContext is omitted", () => {
    render(<Toolbar {...getToolbarProps()} />)

    expect(
      screen.getByRole("button", { name: /^Fullscreen$/ })
    ).toBeInTheDocument()
  })

  it("composes labelContext into the Fullscreen aria-label but not the tooltip", async () => {
    vi.useFakeTimers()
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })

    render(<Toolbar {...getToolbarProps({ labelContext: "Revenue table" })} />)

    const fullscreen = screen.getByRole("button", {
      name: /^Fullscreen: Revenue table$/,
    })
    expect(fullscreen).toBeInTheDocument()
    expect(
      screen.queryByRole("button", { name: /^Fullscreen$/ })
    ).not.toBeInTheDocument()

    const tooltipTarget = screen.getByTestId("stTooltipHoverTarget")
    await user.hover(tooltipTarget)
    act(() => {
      vi.advanceTimersByTime(1000)
    })
    // Tooltip stays the short action label.
    expect(screen.getByTestId("stTooltipContent")).toHaveTextContent(
      "Fullscreen"
    )
  })

  it("composes labelContext into the Close fullscreen aria-label", () => {
    render(
      <Toolbar
        {...getToolbarProps({
          isFullScreen: true,
          labelContext: "Revenue table",
        })}
      />
    )

    expect(
      screen.getByRole("button", {
        name: /^Close fullscreen: Revenue table$/,
      })
    ).toBeInTheDocument()
  })
})

describe("Toolbar beside an element", () => {
  const hostRect = {
    top: 40,
    right: 200,
    bottom: 140,
    left: 20,
    width: 180,
    height: 100,
    x: 20,
    y: 40,
    toJSON: () => ({}),
  }
  const toolbarRect = {
    top: 40,
    right: 236,
    bottom: 120,
    left: 204,
    width: 32,
    height: 80,
    x: 204,
    y: 40,
    toJSON: () => ({}),
  }

  beforeEach(() => {
    document.getElementById(FLOATING_OVERLAY_PORTAL_ID)?.remove()
    // Match production: App mounts the shared overlay host for FloatingPortal.
    const host = document.createElement("div")
    host.id = FLOATING_OVERLAY_PORTAL_ID
    document.body.appendChild(host)
    vi.clearAllMocks()
    // Floating UI measures both the reference and the floating node.
    vi.spyOn(
      HTMLElement.prototype,
      "getBoundingClientRect"
    ).mockImplementation(function mockRect(this: HTMLElement) {
      if (this.getAttribute("data-testid") === "stElementToolbar") {
        return toolbarRect
      }
      return hostRect
    })
  })

  /** Flush Floating UI's async `computePosition().then(flushSync)` writes. */
  async function flushFloatingUi(): Promise<void> {
    await act(async () => {
      await new Promise<void>(resolve => {
        setTimeout(resolve, 0)
      })
    })
  }

  afterEach(async () => {
    vi.useRealTimers()
    await flushFloatingUi()
    document.getElementById(FLOATING_OVERLAY_PORTAL_ID)?.remove()
    vi.restoreAllMocks()
  })

  it("portals a vertical toolbar beside the element", async () => {
    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar {...getToolbarProps({ locked: true })}>
            <ToolbarAction {...getToolbarActionsProps()} />
          </Toolbar>
        </div>
      </ToolbarBesideContext.Provider>
    )

    const toolbar = await screen.findByTestId("stElementToolbar")
    await flushFloatingUi()
    // The bar renders in the overlay portal, outside its element.
    expect(screen.getByTestId("toolbar-host")).not.toContainElement(toolbar)
    expect(toolbar).toHaveStyle({ position: "fixed" })
    // Main-page beside bars stay below app chrome (same layer as in-tree toolbars).
    expect(toolbar).toHaveStyle({ zIndex: "1" })
    expect(screen.getByTestId("stElementToolbarButtonContainer")).toHaveStyle({
      flexDirection: "column",
    })
    expect(screen.getByTestId("stElementToolbarAnchor")).toBeVisible()
  })

  it("marks the portaled bar inert when its host is aria-hidden", async () => {
    render(
      <div data-testid="hidden-root">
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar {...getToolbarProps({ locked: true })} />
          </div>
        </ToolbarBesideContext.Provider>
      </div>
    )

    const toolbar = await screen.findByTestId("stElementToolbar")
    await flushFloatingUi()
    expect(toolbar).not.toHaveAttribute("inert")

    act(() => {
      screen.getByTestId("hidden-root").setAttribute("aria-hidden", "true")
    })
    await waitFor(() => {
      expect(toolbar).toHaveAttribute("inert")
    })
  })

  it("marks the portaled bar inert when its host is under inert", async () => {
    render(
      <div data-testid="inert-root">
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar {...getToolbarProps({ locked: true })} />
          </div>
        </ToolbarBesideContext.Provider>
      </div>
    )

    const toolbar = await screen.findByTestId("stElementToolbar")
    await flushFloatingUi()
    expect(toolbar).not.toHaveAttribute("inert")

    // Pass `inert=""` rather than `true`: React 18 drops an unknown boolean prop.
    act(() => {
      screen.getByTestId("inert-root").setAttribute("inert", "")
    })
    await waitFor(() => {
      expect(toolbar).toHaveAttribute("inert")
    })
  })

  it("keeps the floating toolbar in fullscreen", () => {
    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar
            {...getToolbarProps({ isFullScreen: true, locked: true })}
          />
        </div>
      </ToolbarBesideContext.Provider>
    )

    const toolbar = screen.getByTestId("stElementToolbar")
    expect(toolbar.closest(`#${FLOATING_OVERLAY_PORTAL_ID}`)).toBeNull()
    expect(toolbar).toHaveStyle({ position: "absolute" })
    expect(
      screen.queryByTestId("stElementToolbarAnchor")
    ).not.toBeInTheDocument()
  })

  it("keeps the floating toolbar when the app is fullscreen", () => {
    // Nested toolbars (e.g. chart "Show data") keep isFullScreen=false while
    // the outer element is expanded; ViewStateContext covers that case.
    render(
      <ViewStateContext.Provider
        value={{ isFullScreen: true, setFullScreen: vi.fn() }}
      >
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar
              {...getToolbarProps({ isFullScreen: false, locked: false })}
            />
          </div>
        </ToolbarBesideContext.Provider>
      </ViewStateContext.Provider>
    )

    const toolbar = screen.getByTestId("stElementToolbar")
    expect(toolbar.closest(`#${FLOATING_OVERLAY_PORTAL_ID}`)).toBeNull()
    expect(toolbar).toHaveStyle({ position: "absolute" })
    expect(
      screen.queryByTestId("stElementToolbarAnchor")
    ).not.toBeInTheDocument()
  })

  it.each([
    {
      name: "sidebar",
      wrapper: ({ children }: { children: ReactNode }) => (
        <IsSidebarContext.Provider value={true}>
          {children}
        </IsSidebarContext.Provider>
      ),
      zIndex: String(zIndices.header + 2),
    },
    {
      name: "dialog",
      wrapper: ({ children }: { children: ReactNode }) => (
        <IsDialogContext.Provider value={true}>
          {children}
        </IsDialogContext.Provider>
      ),
      zIndex: String(zIndices.popup),
    },
  ])(
    "stacks the beside toolbar above $name chrome",
    async ({ wrapper: Wrapper, zIndex }) => {
      render(
        <Wrapper>
          <ToolbarBesideContext.Provider value={true}>
            <div data-testid="toolbar-host">
              <Toolbar {...getToolbarProps({ locked: true })}>
                <ToolbarAction {...getToolbarActionsProps()} />
              </Toolbar>
            </div>
          </ToolbarBesideContext.Provider>
        </Wrapper>
      )

      const toolbar = await screen.findByTestId("stElementToolbar")
      await flushFloatingUi()
      expect(toolbar).toHaveStyle({ zIndex })
    }
  )

  it("shows on hover of the element when unlocked and hides after leave", async () => {
    vi.useFakeTimers()
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar {...getToolbarProps({ locked: false })} />
        </div>
      </ToolbarBesideContext.Provider>
    )

    // Stay mounted for keyboard access; hide until hover/focus/lock.
    const toolbar = screen.getByTestId("stElementToolbar")
    expect(toolbar).toHaveStyle({ opacity: "0" })
    expect(screen.getByTestId("stElementToolbarAnchor")).toBeVisible()

    await user.hover(screen.getByTestId("toolbar-host"))
    expect(toolbar).toHaveStyle({ opacity: "1" })
    // computePosition resolves on the real macrotask queue even with fake timers
    // for userEvent; switch briefly so Floating UI's then() runs inside act.
    vi.useRealTimers()
    await flushFloatingUi()
    vi.useFakeTimers()

    await user.unhover(screen.getByTestId("toolbar-host"))
    act(() => {
      vi.advanceTimersByTime(120)
    })
    expect(toolbar).toHaveStyle({ opacity: "0" })
    vi.useRealTimers()
    await flushFloatingUi()
  })

  it("shows when a toolbar button receives keyboard focus", async () => {
    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar {...getToolbarProps({ locked: false })} />
        </div>
      </ToolbarBesideContext.Provider>
    )

    const toolbar = screen.getByTestId("stElementToolbar")
    expect(toolbar).toHaveStyle({ opacity: "0" })

    // jsdom does not set :focus-visible on .focus(); treat the focused node as
    // keyboard-focused so the beside bar matches production Tab behavior.
    const matches = Element.prototype.matches
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (
      this: Element,
      selectors: string
    ) {
      if (selectors === ":focus-visible") {
        return document.activeElement === this
      }
      return matches.call(this, selectors)
    })

    // The bar stays mounted while the element has size; tabindex is -1 until
    // keyboard focus enters, but programmatic focus still works.
    const fullscreen = screen.getByRole("button", { name: /^Fullscreen$/ })
    act(() => {
      fullscreen.focus()
    })
    expect(fullscreen).toHaveFocus()
    expect(toolbar).toHaveStyle({ opacity: "1" })
    // Focused bars stay visible even if hide middleware still reports clipped.
    expect(toolbar).toHaveStyle({ visibility: "visible" })
    await flushFloatingUi()
  })

  it("keeps hidden beside toolbar buttons out of the document tab order", async () => {
    render(
      <>
        <button type="button">before</button>
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar {...getToolbarProps({ locked: false })} />
          </div>
        </ToolbarBesideContext.Provider>
        <button type="button">after</button>
      </>
    )

    await flushFloatingUi()

    const fullscreen = screen.getByRole("button", { name: /^Fullscreen$/ })
    expect(fullscreen).toHaveAttribute("tabindex", "-1")

    // Tab from the trailing control must not land in the portaled bar.
    screen.getByRole("button", { name: "after" }).focus()
    expect(document.activeElement).toHaveTextContent("after")
    expect(
      document.activeElement?.closest('[data-testid="stElementToolbar"]')
    ).toBeNull()
  })

  it("does not put portaled buttons in tab order for host-element keyboard focus", async () => {
    const matches = Element.prototype.matches
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (
      this: Element,
      selectors: string
    ) {
      if (selectors === ":focus-visible") {
        return document.activeElement === this
      }
      return matches.call(this, selectors)
    })

    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <button type="button">host control</button>
          <Toolbar {...getToolbarProps({ locked: false })} />
        </div>
      </ToolbarBesideContext.Provider>
    )

    await flushFloatingUi()

    const hostControl = screen.getByRole("button", { name: "host control" })
    act(() => {
      hostControl.focus()
    })
    expect(hostControl).toHaveFocus()
    // Bar may show for focus-within, but portal actions stay nontabbable.
    expect(
      screen.getByRole("button", { name: /^Fullscreen$/ })
    ).toHaveAttribute("tabindex", "-1")
    await flushFloatingUi()
  })

  it("moves focus from the entry tab stop into the beside toolbar", async () => {
    const matches = Element.prototype.matches
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (
      this: Element,
      selectors: string
    ) {
      if (selectors === ":focus-visible") {
        return document.activeElement === this
      }
      return matches.call(this, selectors)
    })

    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar {...getToolbarProps({ locked: false })} />
        </div>
      </ToolbarBesideContext.Provider>
    )

    await flushFloatingUi()

    const tabStop = document.querySelector('[data-st-toolbar-tabstop="entry"]')
    expect(tabStop).toBeTruthy()

    // Simulate Tab onto the sentinel (keydown sets direction, then focus).
    act(() => {
      document.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Tab", bubbles: true })
      )
      ;(tabStop as HTMLElement).focus()
    })

    await waitFor(() => {
      expect(
        document.activeElement?.closest('[data-testid="stElementToolbar"]')
      ).not.toBeNull()
    })
    expect(screen.getByTestId("stElementToolbar")).toHaveStyle({
      opacity: "1",
    })
    await flushFloatingUi()
  })

  it("opens the beside toolbar from an entry-sentinel click", async () => {
    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar
            {...getToolbarProps({ locked: false, labelContext: "Chart" })}
          />
        </div>
      </ToolbarBesideContext.Provider>
    )

    await flushFloatingUi()

    const entryStop = screen.getByRole("button", { name: "Toolbar: Chart" })
    await userEvent.click(entryStop)

    await waitFor(() => {
      expect(
        document.activeElement?.closest('[data-testid="stElementToolbar"]')
      ).not.toBeNull()
    })
    expect(screen.getByRole("button", { name: /^Fullscreen/ })).toHaveFocus()
    expect(screen.getByTestId("stElementToolbar")).toHaveStyle({
      opacity: "1",
    })
    await flushFloatingUi()
  })

  it("keeps mouse-focused beside actions in tab order until Tab leaves the bar", async () => {
    // Mouse focus: :focus-visible does not match.
    const matches = Element.prototype.matches
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (
      this: Element,
      selectors: string
    ) {
      if (selectors === ":focus-visible") {
        return false
      }
      return matches.call(this, selectors)
    })

    render(
      <>
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar {...getToolbarProps({ locked: false })}>
              <ToolbarAction
                {...getToolbarActionsProps({ label: "Download" })}
              />
            </Toolbar>
          </div>
        </ToolbarBesideContext.Provider>
        <button type="button">after</button>
      </>
    )

    await flushFloatingUi()

    const download = screen.getByRole("button", { name: "Download" })
    const fullscreen = screen.getByRole("button", { name: /^Fullscreen$/ })
    act(() => {
      download.focus()
    })
    expect(download).toHaveFocus()
    expect(download).not.toHaveAttribute("tabindex", "-1")
    expect(screen.getByTestId("stElementToolbar")).toHaveStyle({
      opacity: "1",
    })

    act(() => {
      download.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Tab",
          bubbles: true,
          cancelable: true,
        })
      )
    })
    // From a non-last mouse-focused button, Tab stays among portaled actions
    // (now tabbable) rather than jumping via document-end portal order.
    expect(fullscreen.tabIndex).not.toBe(-1)

    act(() => {
      fullscreen.focus()
      fullscreen.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Tab",
          bubbles: true,
          cancelable: true,
        })
      )
    })

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "after" })).toHaveFocus()
    })
    await flushFloatingUi()
  })

  it("drops keyboard tab order when a focused beside action unmounts", async () => {
    const { rerender } = render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar
            {...getToolbarProps({
              locked: true,
              onExpand: undefined,
              onCollapse: undefined,
            })}
          >
            <ToolbarAction
              {...getToolbarActionsProps({ label: "Keep", onClick: vi.fn() })}
            />
            <ToolbarAction
              {...getToolbarActionsProps({
                label: "Clear selection",
                onClick: vi.fn(),
              })}
            />
          </Toolbar>
        </div>
      </ToolbarBesideContext.Provider>
    )

    await flushFloatingUi()

    const clear = document.querySelector(
      'button[aria-label="Clear selection"]'
    ) as HTMLButtonElement
    expect(clear).toBeTruthy()
    act(() => {
      clear.focus()
    })
    await waitFor(() => {
      expect(clear).toHaveFocus()
      expect(clear.tabIndex).not.toBe(-1)
    })

    rerender(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar
            {...getToolbarProps({
              locked: true,
              onExpand: undefined,
              onCollapse: undefined,
            })}
          >
            <ToolbarAction
              {...getToolbarActionsProps({ label: "Keep", onClick: vi.fn() })}
            />
          </Toolbar>
        </div>
      </ToolbarBesideContext.Provider>
    )

    await flushFloatingUi()

    await waitFor(() => {
      const keep = document.querySelector(
        'button[aria-label="Keep"]'
      ) as HTMLButtonElement
      expect(keep.tabIndex).toBe(-1)
      const entryStop = document.querySelector(
        '[data-st-toolbar-tabstop="entry"]'
      ) as HTMLElement
      expect(entryStop.tabIndex).toBe(0)
    })
  })

  it("restores focused action when switching beside to overlay", async () => {
    const { rerender } = render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar {...getToolbarProps({ locked: true, isFullScreen: false })}>
            <ToolbarAction
              {...getToolbarActionsProps({
                label: "Download",
                onClick: vi.fn(),
              })}
            />
          </Toolbar>
        </div>
      </ToolbarBesideContext.Provider>
    )

    await flushFloatingUi()

    const download = document.querySelector(
      'button[aria-label="Download"]'
    ) as HTMLButtonElement
    expect(download).toBeTruthy()
    act(() => {
      download.focus()
    })
    await waitFor(() => {
      expect(download).toHaveFocus()
    })

    rerender(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar {...getToolbarProps({ locked: true, isFullScreen: true })}>
            <ToolbarAction
              {...getToolbarActionsProps({
                label: "Download",
                onClick: vi.fn(),
              })}
            />
          </Toolbar>
        </div>
      </ToolbarBesideContext.Provider>
    )

    await flushFloatingUi()

    await waitFor(() => {
      expect(
        document.querySelector('button[aria-label="Download"]')
      ).toHaveFocus()
    })
  })

  it("does not restore focus after a focused action unmounts", async () => {
    const { rerender } = render(
      <>
        <button type="button">outside</button>
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar
              {...getToolbarProps({
                locked: true,
                isFullScreen: false,
                onExpand: undefined,
                onCollapse: undefined,
              })}
            >
              <ToolbarAction
                {...getToolbarActionsProps({
                  label: "Keep",
                  onClick: vi.fn(),
                })}
              />
              <ToolbarAction
                {...getToolbarActionsProps({
                  label: "Clear selection",
                  onClick: vi.fn(),
                })}
              />
            </Toolbar>
          </div>
        </ToolbarBesideContext.Provider>
      </>
    )

    await flushFloatingUi()

    const clear = document.querySelector(
      'button[aria-label="Clear selection"]'
    ) as HTMLButtonElement
    act(() => {
      clear.focus()
    })
    await waitFor(() => {
      expect(clear).toHaveFocus()
    })

    rerender(
      <>
        <button type="button">outside</button>
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar
              {...getToolbarProps({
                locked: true,
                isFullScreen: false,
                onExpand: undefined,
                onCollapse: undefined,
              })}
            >
              <ToolbarAction
                {...getToolbarActionsProps({
                  label: "Keep",
                  onClick: vi.fn(),
                })}
              />
            </Toolbar>
          </div>
        </ToolbarBesideContext.Provider>
      </>
    )
    await flushFloatingUi()

    const outside = screen.getByRole("button", { name: "outside" })
    act(() => {
      outside.focus()
    })
    expect(outside).toHaveFocus()

    // Bring "Clear selection" back on the mode switch. Without clearing stale
    // held-focus refs, restore would reclaim focus by aria-label.
    rerender(
      <>
        <button type="button">outside</button>
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar
              {...getToolbarProps({
                locked: true,
                isFullScreen: true,
                onExpand: undefined,
                onCollapse: undefined,
              })}
            >
              <ToolbarAction
                {...getToolbarActionsProps({
                  label: "Keep",
                  onClick: vi.fn(),
                })}
              />
              <ToolbarAction
                {...getToolbarActionsProps({
                  label: "Clear selection",
                  onClick: vi.fn(),
                })}
              />
            </Toolbar>
          </div>
        </ToolbarBesideContext.Provider>
      </>
    )
    await flushFloatingUi()

    expect(outside).toHaveFocus()
  })

  it("does not steal focus on mode change after leaving the toolbar", async () => {
    const { rerender } = render(
      <>
        <button type="button">outside</button>
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar
              {...getToolbarProps({ locked: true, isFullScreen: false })}
            >
              <ToolbarAction
                {...getToolbarActionsProps({
                  label: "Download",
                  onClick: vi.fn(),
                })}
              />
            </Toolbar>
          </div>
        </ToolbarBesideContext.Provider>
      </>
    )

    await flushFloatingUi()

    const download = document.querySelector(
      'button[aria-label="Download"]'
    ) as HTMLButtonElement
    act(() => {
      download.focus()
    })
    await waitFor(() => {
      expect(download).toHaveFocus()
    })

    const outside = screen.getByRole("button", { name: "outside" })
    act(() => {
      outside.focus()
    })
    expect(outside).toHaveFocus()

    rerender(
      <>
        <button type="button">outside</button>
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar
              {...getToolbarProps({ locked: true, isFullScreen: true })}
            >
              <ToolbarAction
                {...getToolbarActionsProps({
                  label: "Download",
                  onClick: vi.fn(),
                })}
              />
            </Toolbar>
          </div>
        </ToolbarBesideContext.Provider>
      </>
    )

    await flushFloatingUi()

    expect(outside).toHaveFocus()
  })

  it("restores focused action when switching overlay back to beside", async () => {
    const { rerender } = render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar {...getToolbarProps({ locked: false, isFullScreen: true })}>
            <ToolbarAction
              {...getToolbarActionsProps({
                label: "Download",
                onClick: vi.fn(),
              })}
            />
          </Toolbar>
        </div>
      </ToolbarBesideContext.Provider>
    )

    const download = document.querySelector(
      'button[aria-label="Download"]'
    ) as HTMLButtonElement
    expect(download).toBeTruthy()
    act(() => {
      download.focus()
    })
    expect(download).toHaveFocus()

    rerender(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar
            {...getToolbarProps({ locked: false, isFullScreen: false })}
          >
            <ToolbarAction
              {...getToolbarActionsProps({
                label: "Download",
                onClick: vi.fn(),
              })}
            />
          </Toolbar>
        </div>
      </ToolbarBesideContext.Provider>
    )

    await flushFloatingUi()

    await waitFor(() => {
      expect(
        document.querySelector('button[aria-label="Download"]')
      ).toHaveFocus()
    })
  })

  it("omits entry sentinel and portal when the beside toolbar has no actions", async () => {
    render(
      <>
        <button type="button">before</button>
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar
              {...getToolbarProps({
                locked: false,
                onExpand: undefined,
                onCollapse: undefined,
              })}
            />
          </div>
        </ToolbarBesideContext.Provider>
        <button type="button">after</button>
      </>
    )

    await flushFloatingUi()

    expect(
      document.querySelector("[data-st-toolbar-tabstop]")
    ).not.toBeInTheDocument()
    expect(screen.queryByTestId("stElementToolbar")).not.toBeInTheDocument()
    expect(screen.getByTestId("stElementToolbarAnchor")).toBeInTheDocument()
  })

  it("round-trips Tab into the bar and Shift+Tab back from the next control", async () => {
    const matches = Element.prototype.matches
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (
      this: Element,
      selectors: string
    ) {
      if (selectors === ":focus-visible") {
        return document.activeElement === this
      }
      return matches.call(this, selectors)
    })

    render(
      <>
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar {...getToolbarProps({ locked: false })} />
          </div>
        </ToolbarBesideContext.Provider>
        <button type="button">after</button>
      </>
    )

    await flushFloatingUi()

    const entryStop = document.querySelector(
      '[data-st-toolbar-tabstop="entry"]'
    ) as HTMLElement

    act(() => {
      document.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Tab", bubbles: true })
      )
      entryStop.focus()
    })

    const fullscreen = await waitFor(() => {
      const button = screen.getByRole("button", { name: /^Fullscreen$/ })
      expect(button).toHaveFocus()
      return button
    })

    act(() => {
      fullscreen.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Tab",
          bubbles: true,
          cancelable: true,
        })
      )
    })

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "after" })).toHaveFocus()
    })

    act(() => {
      document.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Tab",
          shiftKey: true,
          bubbles: true,
        })
      )
      entryStop.focus()
    })

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /^Fullscreen$/ })
      ).toHaveFocus()
    })
    await flushFloatingUi()
  })

  it("blurs on Shift+Tab from the first beside action when nothing precedes it", async () => {
    const matches = Element.prototype.matches
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (
      this: Element,
      selectors: string
    ) {
      if (selectors === ":focus-visible") {
        return document.activeElement === this
      }
      return matches.call(this, selectors)
    })

    // No earlier in-flow control: Shift+Tab must not follow portal order.
    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar {...getToolbarProps({ locked: false })} />
        </div>
      </ToolbarBesideContext.Provider>
    )

    await flushFloatingUi()

    const entryStop = document.querySelector(
      '[data-st-toolbar-tabstop="entry"]'
    ) as HTMLElement
    act(() => {
      document.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Tab", bubbles: true })
      )
      entryStop.focus()
    })

    const fullscreen = await waitFor(() => {
      const button = screen.getByRole("button", { name: /^Fullscreen$/ })
      expect(button).toHaveFocus()
      return button
    })

    act(() => {
      fullscreen.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Tab",
          shiftKey: true,
          bubbles: true,
          cancelable: true,
        })
      )
    })

    await waitFor(() => {
      expect(
        document.activeElement?.closest('[data-testid="stElementToolbar"]')
      ).toBeNull()
    })
    expect(document.activeElement).not.toBe(entryStop)
    // Entry sentinel stays available so the next Tab can re-enter the bar.
    expect(entryStop.tabIndex).toBe(0)
    await flushFloatingUi()
  })

  it("does not show on mouse focus inside the element", async () => {
    // Simulate pointer focus: :focus-visible does not match.
    const matches = Element.prototype.matches
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (
      this: Element,
      selectors: string
    ) {
      if (selectors === ":focus-visible") {
        return false
      }
      return matches.call(this, selectors)
    })

    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <button type="button">host control</button>
          <Toolbar {...getToolbarProps({ locked: false })} />
        </div>
      </ToolbarBesideContext.Provider>
    )

    const toolbar = screen.getByTestId("stElementToolbar")
    expect(toolbar).toHaveStyle({ opacity: "0" })

    const hostControl = screen.getByRole("button", { name: "host control" })
    act(() => {
      hostControl.focus()
    })
    expect(hostControl).toHaveFocus()
    // Without :focus-visible (mouse focus), the beside bar stays hidden.
    expect(toolbar).toHaveStyle({ opacity: "0" })
    await flushFloatingUi()
  })

  it("does not lock in-tree toolbars for app-wide fullscreen alone", () => {
    render(
      <ViewStateContext.Provider
        value={{ isFullScreen: true, setFullScreen: vi.fn() }}
      >
        <div data-testid="toolbar-host">
          <Toolbar
            {...getToolbarProps({ isFullScreen: false, locked: false })}
          />
        </div>
      </ViewStateContext.Provider>
    )

    const toolbar = screen.getByTestId("stElementToolbar")
    // App fullscreen only affects beside placement, not the hover lock.
    expect(toolbar).toHaveStyle({ opacity: "0" })
  })

  it("does not render a locked bar for a zero-size element", async () => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({
      top: 0,
      right: 0,
      bottom: 0,
      left: 0,
      width: 0,
      height: 0,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    })

    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar {...getToolbarProps({ locked: true })} />
        </div>
      </ToolbarBesideContext.Provider>
    )

    await waitFor(() => {
      expect(screen.queryByTestId("stElementToolbar")).not.toBeInTheDocument()
    })
    await flushFloatingUi()
  })
})

describe("ToolbarAction Button element", () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it("renders correctly", () => {
    render(<ToolbarAction {...getToolbarActionsProps()} />)
    // Check if toolbar button is rendered:
    const toolbarButton = screen.getByTestId("stElementToolbarButton")
    expect(toolbarButton).toBeInTheDocument()

    // Check if the toolbar icon is shown:
    const toolbarButtonIcon = screen.getByTestId("stElementToolbarButtonIcon")
    expect(toolbarButtonIcon).toBeInTheDocument()
  })

  it("shows a label if show_labe=true", () => {
    render(<ToolbarAction {...getToolbarActionsProps({ show_label: true })} />)
    // Check that the info label is visible
    const infoLabel = screen.getByText("info")
    expect(infoLabel).toBeVisible()
  })

  it("doesn't show an icon if icon=undefined", () => {
    render(
      <ToolbarAction
        {...getToolbarActionsProps({ show_label: true, icon: undefined })}
      />
    )
    // Check that the info label is visible
    const infoLabel = screen.getByText("info")
    expect(infoLabel).toBeVisible()

    // Check if the toolbar icon is not shown:
    const toolbarButtonIcon = screen.queryByTestId(
      "stElementToolbarButtonIcon"
    )
    expect(toolbarButtonIcon).toBeNull()
  })

  it("calls callback on click", async () => {
    const user = userEvent.setup()
    const onClickMock = vi.fn()

    render(
      <ToolbarAction {...getToolbarActionsProps({ onClick: onClickMock })} />
    )
    // Check if toolbar button is rendered:
    const toolbarButton = screen.getByRole("button")
    expect(toolbarButton).toBeInTheDocument()

    await user.click(toolbarButton)

    // Check that onClick callback was clicked
    expect(onClickMock).toHaveBeenCalled()
  })

  it("hides its tooltip when the action is no longer hovered", async () => {
    vi.useFakeTimers()
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })

    render(<ToolbarAction {...getToolbarActionsProps()} />)

    const tooltipTarget = screen.getByTestId("stTooltipHoverTarget")
    await user.hover(tooltipTarget)
    act(() => {
      vi.advanceTimersByTime(1000)
    })

    expect(screen.getByTestId("stTooltipContent")).toHaveTextContent("info")

    await user.unhover(tooltipTarget)

    expect(screen.queryByTestId("stTooltipContent")).not.toBeInTheDocument()
  })

  it("hides its tooltip when the action is clicked", async () => {
    vi.useFakeTimers()
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const onClickMock = vi.fn()

    render(
      <ToolbarAction {...getToolbarActionsProps({ onClick: onClickMock })} />
    )

    const tooltipTarget = screen.getByTestId("stTooltipHoverTarget")
    await user.hover(tooltipTarget)
    act(() => {
      vi.advanceTimersByTime(1000)
    })

    expect(screen.getByTestId("stTooltipContent")).toHaveTextContent("info")

    await user.click(screen.getByRole("button", { name: /^info$/ }))

    expect(onClickMock).toHaveBeenCalled()
    expect(screen.queryByTestId("stTooltipContent")).not.toBeInTheDocument()
  })

  it("composes labelContext into aria-label while keeping the tooltip short", async () => {
    vi.useFakeTimers()
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })

    render(
      <ToolbarAction
        {...getToolbarActionsProps({
          label: "Download as CSV",
          labelContext: "Revenue table",
        })}
      />
    )

    expect(
      screen.getByRole("button", {
        name: /^Download as CSV: Revenue table$/,
      })
    ).toBeInTheDocument()

    const tooltipTarget = screen.getByTestId("stTooltipHoverTarget")
    await user.hover(tooltipTarget)
    act(() => {
      vi.advanceTimersByTime(1000)
    })
    expect(screen.getByTestId("stTooltipContent")).toHaveTextContent(
      "Download as CSV"
    )
  })

  it("meets the 24px minimum target size", () => {
    render(<ToolbarAction {...getToolbarActionsProps()} />)

    // Asserts the CSS rule is present (jsdom does not resolve max() to a used
    // pixel value). Playwright snapshots cover the rendered WCAG 2.5.8 size.
    const button = screen.getByRole("button", { name: /^info$/ })
    expect(button).toHaveStyle("min-width: max(1.5rem, 24px)")
    expect(button).toHaveStyle("min-height: max(1.5rem, 24px)")
  })
})
