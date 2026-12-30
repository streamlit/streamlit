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

import { Fragment, type ReactElement, type ReactNode, useState } from "react"

import { Info } from "@emotion-icons/material-outlined"
import { act, screen, waitFor, within } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"
import { createPortal } from "react-dom"

import IsDialogContext from "~lib/components/core/IsDialogContext"
import IsSidebarContext from "~lib/components/core/IsSidebarContext"
import { FLOATING_OVERLAY_PORTAL_ID } from "~lib/components/core/Portal/constants"
import { ViewStateContext } from "~lib/components/core/ViewStateContext"
import { render } from "~lib/test_util"
import { zIndices } from "~lib/theme/primitives/zIndices"

import { ToolbarBesideBoundaryContext } from "./BesideToolbar"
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

const VIEWPORT = { width: 1024, height: 768 }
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
// A clipping boundary that does not contain the element (hostRect).
const farBoundaryRect = {
  top: 500,
  right: 700,
  bottom: 700,
  left: 400,
  width: 300,
  height: 200,
  x: 400,
  y: 500,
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

/** Provides a clipping boundary whose mocked rect (`farBoundaryRect`) lies outside the element's rect. */
function BoundaryHost({ children }: { children: ReactNode }): ReactElement {
  const [boundary, setBoundary] = useState<HTMLElement | null>(null)
  return (
    <div
      data-testid="far-boundary"
      ref={setBoundary}
      style={{ overflow: "auto" }}
    >
      <ToolbarBesideBoundaryContext.Provider value={boundary}>
        {children}
      </ToolbarBesideBoundaryContext.Provider>
    </div>
  )
}

/** Flush Floating UI's async `computePosition().then(flushSync)` writes. */
async function flushFloatingUi(): Promise<void> {
  await act(async () => {
    await new Promise<void>(resolve => {
      setTimeout(resolve, 0)
    })
  })
}

/**
 * Gives a beside bar what it needs under jsdom: the shared overlay host that
 * `FloatingPortal` mounts into, and non-zero rects (Floating UI measures both
 * the reference and the floating node, and a zero-size host unmounts the bar).
 */
function mockBesideLayout(): void {
  document.getElementById(FLOATING_OVERLAY_PORTAL_ID)?.remove()
  // Match production: App mounts the shared overlay host for FloatingPortal.
  const host = document.createElement("div")
  host.id = FLOATING_OVERLAY_PORTAL_ID
  document.body.appendChild(host)
  // Floating UI reads the viewport size from the root element; a zero-size
  // viewport would flag the element as scrolled out of view.
  vi.spyOn(document.documentElement, "clientHeight", "get").mockReturnValue(
    VIEWPORT.height
  )
  vi.spyOn(document.documentElement, "clientWidth", "get").mockReturnValue(
    VIEWPORT.width
  )
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function mockRect(this: HTMLElement) {
      if (this.getAttribute("data-testid") === "stElementToolbar") {
        return toolbarRect
      }
      if (this.getAttribute("data-testid") === "far-boundary") {
        return farBoundaryRect
      }
      return hostRect
    }
  )
}

async function cleanUpBesideLayout(): Promise<void> {
  await flushFloatingUi()
  document.getElementById(FLOATING_OVERLAY_PORTAL_ID)?.remove()
  vi.restoreAllMocks()
}

/**
 * The contract every placement shares: the same actions, fullscreen buttons,
 * and accessible names. Placement-specific behavior is tested below.
 */
describe.each([
  { placement: "overlay", isBeside: false },
  { placement: "beside", isBeside: true },
])("Toolbar element ($placement)", ({ isBeside }) => {
  beforeEach(() => {
    vi.clearAllMocks()
    if (isBeside) {
      mockBesideLayout()
    }
  })

  afterEach(async () => {
    vi.useRealTimers()
    if (isBeside) {
      await cleanUpBesideLayout()
    }
  })

  /** Renders the toolbar in the placement under test and returns its root. */
  async function renderToolbar(
    props: Partial<ToolbarProps> = {},
    children?: ReactNode
  ): Promise<HTMLElement> {
    render(
      <ToolbarBesideContext.Provider value={isBeside}>
        <div data-testid="toolbar-host">
          <Toolbar {...getToolbarProps(props)}>{children}</Toolbar>
        </div>
      </ToolbarBesideContext.Provider>
    )
    const toolbar = await screen.findByTestId("stElementToolbar")
    if (isBeside) {
      await flushFloatingUi()
    }
    return toolbar
  }

  it("renders a Toolbar", async () => {
    const toolbar = await renderToolbar(
      {},
      <ToolbarAction {...getToolbarActionsProps()} />
    )

    expect(toolbar).toBeInTheDocument()
    expect(toolbar).toBeVisible()
    expect(toolbar).toHaveClass("stElementToolbar")

    // The custom action plus the Fullscreen action.
    expect(within(toolbar).getAllByRole("button")).toHaveLength(2)
  })

  it("allows expanding into fullscreen mode", async () => {
    const user = userEvent.setup()
    const toolbar = await renderToolbar(
      {},
      <ToolbarAction {...getToolbarActionsProps()} />
    )

    // A locked toolbar is always visible.
    expect(toolbar).toBeVisible()

    const toolbarButtons = within(toolbar).getAllByRole("button")
    expect(toolbarButtons).toHaveLength(2)
    // The second button is Fullscreen.
    await user.click(toolbarButtons[1])

    expect(onExpand).toHaveBeenCalled()
  })

  it("adapts to fullscreen mode", async () => {
    const user = userEvent.setup()
    const toolbar = await renderToolbar(
      { locked: false, isFullScreen: true },
      <ToolbarAction {...getToolbarActionsProps()} />
    )

    // Toolbar is always visible in fullscreen:
    expect(toolbar).toBeVisible()

    const toolbarButtons = within(toolbar).getAllByRole("button")
    expect(toolbarButtons).toHaveLength(2)
    // The second button is Close fullscreen.
    await user.click(toolbarButtons[1])

    expect(onCollapse).toHaveBeenCalled()
  })

  it("deactivates fullscreen mode via props", async () => {
    const toolbar = await renderToolbar(
      { locked: false, disableFullscreenMode: true },
      <ToolbarAction {...getToolbarActionsProps()} />
    )

    // Only the custom action remains; the fullscreen actions are gone.
    expect(
      within(toolbar).getAllByRole("button", { hidden: true })
    ).toHaveLength(1)
  })

  it("uses a plain Fullscreen aria-label when labelContext is omitted", async () => {
    await renderToolbar()

    expect(
      screen.getByRole("button", { name: /^Fullscreen$/ })
    ).toBeInTheDocument()
  })

  it("composes labelContext into the Fullscreen aria-label but not the tooltip", async () => {
    await renderToolbar({ labelContext: "Revenue table" })

    expect(
      screen.getByRole("button", {
        name: /^Fullscreen: Revenue table$/,
      })
    ).toBeInTheDocument()
    expect(
      screen.queryByRole("button", { name: /^Fullscreen$/ })
    ).not.toBeInTheDocument()

    vi.useFakeTimers()
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    await user.hover(screen.getByTestId("stTooltipHoverTarget"))
    act(() => {
      vi.advanceTimersByTime(1000)
    })
    // Tooltip stays the short action label.
    expect(screen.getByTestId("stTooltipContent")).toHaveTextContent(
      "Fullscreen"
    )
  })

  it("composes labelContext into the Close fullscreen aria-label", async () => {
    await renderToolbar({ isFullScreen: true, labelContext: "Revenue table" })

    expect(
      screen.getByRole("button", {
        name: /^Close fullscreen: Revenue table$/,
      })
    ).toBeInTheDocument()
  })
})

describe("Toolbar element (overlay)", () => {
  beforeEach(() => {
    vi.clearAllMocks()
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
})

describe("Toolbar beside an element", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockBesideLayout()
  })

  afterEach(async () => {
    vi.useRealTimers()
    await cleanUpBesideLayout()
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

  it("stacks a bar in st.bottom on the same layer as st.bottom", async () => {
    render(
      <div className="stBottom">
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar {...getToolbarProps({ locked: true })} />
          </div>
        </ToolbarBesideContext.Provider>
      </div>
    )

    const toolbar = await screen.findByTestId("stElementToolbar")
    await flushFloatingUi()
    expect(toolbar).toHaveStyle({ zIndex: String(zIndices.bottom) })
  })

  it("stays within an outer scroll container around the boundary", async () => {
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(
      toolbarRect.height
    )
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(
      toolbarRect.width
    )
    // Floating UI measures scroll containers by their client size.
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(400)
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(300)
    const makeRect = (top: number): typeof hostRect => ({
      ...hostRect,
      top,
      y: top,
      bottom: top + 400,
      height: 400,
    })
    // The outer container cuts off the top of the inner one and its element.
    const outerTop = 200
    vi.mocked(HTMLElement.prototype.getBoundingClientRect).mockImplementation(
      function mockRect(this: HTMLElement) {
        switch (this.getAttribute("data-testid")) {
          case "stElementToolbar":
            return toolbarRect
          case "outer":
            return makeRect(outerTop)
          default:
            return makeRect(80)
        }
      }
    )

    render(
      <div data-testid="outer" style={{ overflow: "auto" }}>
        <BoundaryHost>
          <ToolbarBesideContext.Provider value={true}>
            <div data-testid="toolbar-host">
              <Toolbar {...getToolbarProps({ locked: true })} />
            </div>
          </ToolbarBesideContext.Provider>
        </BoundaryHost>
      </div>
    )

    const toolbar = await screen.findByTestId("stElementToolbar")
    await flushFloatingUi()
    const [, barTop] = /translate\([\d.-]+px, ([\d.-]+)px\)/.exec(
      toolbar.style.transform
    ) ?? [null, "NaN"]
    expect(Number(barTop)).toBeGreaterThanOrEqual(outerTop)
  })

  const viewportHeight = VIEWPORT.height
  // The app header is 3.75rem tall at the default 16px root font size.
  const appHeaderHeight = 60

  it.each([
    {
      // The element fits, but the 80px bar would overflow if top-aligned.
      name: "a short element near the viewport bottom",
      top: viewportHeight - 70,
      height: 60,
    },
    {
      // Unshifted, the bar's top would sit under the app header.
      name: "a tall element scrolled up under the app header",
      top: -200,
      height: 800,
    },
  ])(
    "keeps every action in the visible area beside $name",
    async ({ top, height }) => {
      // Floating UI reads the floating node's size from its offset dimensions.
      vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(
        toolbarRect.height
      )
      vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(
        toolbarRect.width
      )
      const elementRect = {
        ...hostRect,
        top,
        bottom: top + height,
        height,
        y: top,
      }
      vi.mocked(
        HTMLElement.prototype.getBoundingClientRect
      ).mockImplementation(function mockRect(this: HTMLElement) {
        return this.getAttribute("data-testid") === "stElementToolbar"
          ? toolbarRect
          : elementRect
      })

      render(
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar {...getToolbarProps({ locked: true })} />
          </div>
        </ToolbarBesideContext.Provider>
      )

      const toolbar = await screen.findByTestId("stElementToolbar")
      await flushFloatingUi()
      const [, barTop] = /translate\([\d.-]+px, ([\d.-]+)px\)/.exec(
        toolbar.style.transform
      ) ?? [null, "NaN"]
      expect(Number(barTop)).toBeGreaterThanOrEqual(appHeaderHeight)
      expect(Number(barTop) + toolbarRect.height).toBeLessThanOrEqual(
        viewportHeight
      )
    }
  )

  it.each([
    { name: "the viewport", left: 0 },
    // An open sidebar covers bars that leave the main area.
    { name: "the main area beside an open sidebar", left: 300 },
  ])(
    "stays in $name when neither side of the element has room",
    async ({ left }) => {
      vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(
        toolbarRect.height
      )
      vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(
        toolbarRect.width
      )
      // Floating UI subtracts scrollbars, so the client size must match the rect.
      vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(
        VIEWPORT.width - left
      )
      vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(
        VIEWPORT.height
      )
      const mainRect = {
        ...hostRect,
        top: 0,
        y: 0,
        bottom: VIEWPORT.height,
        height: VIEWPORT.height,
        left,
        x: left,
        right: VIEWPORT.width,
        width: VIEWPORT.width - left,
      }
      vi.mocked(
        HTMLElement.prototype.getBoundingClientRect
      ).mockImplementation(function mockRect(this: HTMLElement) {
        return this.getAttribute("data-testid") === "stElementToolbar"
          ? toolbarRect
          : mainRect
      })

      render(
        <main>
          <ToolbarBesideContext.Provider value={true}>
            <div data-testid="toolbar-host">
              <Toolbar {...getToolbarProps({ locked: true })} />
            </div>
          </ToolbarBesideContext.Provider>
        </main>
      )

      const toolbar = await screen.findByTestId("stElementToolbar")
      await flushFloatingUi()
      const [, barLeft] = /translate\(([\d.-]+)px/.exec(
        toolbar.style.transform
      ) ?? [null, "NaN"]
      expect(Number(barLeft)).toBeGreaterThanOrEqual(left)
      expect(Number(barLeft) + toolbarRect.width).toBeLessThanOrEqual(
        VIEWPORT.width
      )
    }
  )

  it.each([
    // Pass `inert=""` rather than `true`: React 18 drops an unknown boolean prop.
    // A menu opened from the bar hides the page with aria-hidden and returns
    // focus to its button on close, so aria-hidden must not make the bar inert.
    { attribute: "aria-hidden", value: "true", other: "inert" },
    { attribute: "inert", value: "", other: "aria-hidden" },
  ])(
    "mirrors $attribute from an ancestor onto the portaled bar",
    async ({ attribute, value, other }) => {
      render(
        <div data-testid="root">
          <ToolbarBesideContext.Provider value={true}>
            <div data-testid="toolbar-host">
              <Toolbar {...getToolbarProps({ locked: true })} />
            </div>
          </ToolbarBesideContext.Provider>
        </div>
      )

      const toolbar = await screen.findByTestId("stElementToolbar")
      await flushFloatingUi()
      expect(toolbar).not.toHaveAttribute(attribute)

      act(() => {
        screen.getByTestId("root").setAttribute(attribute, value)
      })
      await waitFor(() => {
        expect(toolbar).toHaveAttribute(attribute, value)
      })
      expect(toolbar).not.toHaveAttribute(other)
    }
  )

  it("keeps the same portaled bar through element fullscreen enter and exit", async () => {
    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="stFullScreenFrame">
          <div data-testid="toolbar-host">
            <Toolbar {...getToolbarProps({ locked: true })} />
          </div>
        </div>
      </ToolbarBesideContext.Provider>
    )

    const toolbar = await screen.findByTestId("stElementToolbar")
    const buttonContainer = screen.getByTestId(
      "stElementToolbarButtonContainer"
    )
    await flushFloatingUi()
    expect(toolbar.closest(`#${FLOATING_OVERLAY_PORTAL_ID}`)).not.toBeNull()
    expect(toolbar).toHaveStyle({ zIndex: String(zIndices.priority) })
    expect(buttonContainer).toHaveStyle({ flexDirection: "column" })

    // Entering fullscreen marks the frame: the bar stacks above it as a
    // horizontal bar, without remounting.
    act(() => {
      screen
        .getByTestId("stFullScreenFrame")
        .setAttribute("data-st-expanded", "true")
    })
    await waitFor(() => {
      expect(toolbar).toHaveStyle({ zIndex: String(zIndices.popup) })
    })
    expect(buttonContainer).toHaveStyle({ flexDirection: "row" })
    expect(screen.getByTestId("stElementToolbar")).toBe(toolbar)

    act(() => {
      screen
        .getByTestId("stFullScreenFrame")
        .removeAttribute("data-st-expanded")
    })
    await waitFor(() => {
      expect(toolbar).toHaveStyle({ zIndex: String(zIndices.priority) })
    })
    expect(buttonContainer).toHaveStyle({ flexDirection: "column" })
    expect(screen.getByTestId("stElementToolbar")).toBe(toolbar)
  })

  it("keeps bars outside the expanded frame under it", async () => {
    // Another element is fullscreen (app-wide), but this bar's host is not
    // inside the frame, so it must not be raised above it.
    render(
      <ViewStateContext.Provider
        value={{ isFullScreen: true, setFullScreen: vi.fn() }}
      >
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar {...getToolbarProps({ locked: true })} />
          </div>
        </ToolbarBesideContext.Provider>
      </ViewStateContext.Provider>
    )

    const toolbar = await screen.findByTestId("stElementToolbar")
    await flushFloatingUi()
    expect(toolbar.closest(`#${FLOATING_OVERLAY_PORTAL_ID}`)).not.toBeNull()
    expect(toolbar).toHaveStyle({ zIndex: String(zIndices.priority) })
    expect(screen.getByTestId("stElementToolbarButtonContainer")).toHaveStyle({
      flexDirection: "column",
    })
  })

  it.each([
    {
      name: "hides a bar whose element is outside the boundary",
      wrapper: Fragment,
      isHidden: true,
      isOverlay: false,
    },
    {
      name: "hides a bar in a dialog when its element is outside the boundary",
      wrapper: ({ children }: { children: ReactNode }) => (
        <IsDialogContext.Provider value={true}>
          {children}
        </IsDialogContext.Provider>
      ),
      isHidden: true,
      isOverlay: false,
    },
    {
      name: "ignores the boundary for an overlay portaled out of it",
      wrapper: ({ children }: { children: ReactNode }) =>
        createPortal(
          <div data-st-overlay-root="true">{children}</div>,
          document.body
        ),
      isHidden: false,
      isOverlay: true,
    },
  ])("$name", async ({ wrapper: Wrapper, isHidden, isOverlay }) => {
    render(
      <BoundaryHost>
        <Wrapper>
          <ToolbarBesideContext.Provider value={true}>
            <div data-testid="toolbar-host">
              <Toolbar {...getToolbarProps({ locked: true })}>
                <ToolbarAction {...getToolbarActionsProps()} />
              </Toolbar>
            </div>
          </ToolbarBesideContext.Provider>
        </Wrapper>
      </BoundaryHost>
    )

    const toolbar = await screen.findByTestId("stElementToolbar")
    await flushFloatingUi()
    // Opacity 1 confirms the bar is shown, so `visibility` reflects clip-hiding
    // rather than a hidden bar.
    expect(toolbar).toHaveStyle({
      opacity: "1",
      visibility: isHidden ? "hidden" : "visible",
    })
    // Only an overlay's own bar counts as part of an overlay, so using another
    // bar still dismisses an open popover.
    expect(toolbar).toHaveAttribute("data-st-overlay-root", String(isOverlay))
  })

  it.each([
    {
      name: "the element",
      focusTarget: "host",
      // Opacity 1 confirms that the focus opened the bar.
      expectedStyle: { opacity: "1", visibility: "hidden" },
    },
    {
      // `visibility: hidden` would drop the focus.
      name: "the bar",
      focusTarget: "bar",
      expectedStyle: {
        opacity: "0",
        pointerEvents: "none",
        visibility: "visible",
      },
    },
  ])(
    "hides a clipped bar while focus is in $name",
    async ({ focusTarget, expectedStyle }) => {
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
        <BoundaryHost>
          <ToolbarBesideContext.Provider value={true}>
            <div data-testid="toolbar-host">
              <button type="button">host control</button>
              <Toolbar {...getToolbarProps({ locked: false })} />
            </div>
          </ToolbarBesideContext.Provider>
        </BoundaryHost>
      )
      await flushFloatingUi()

      const toolbar = screen.getByTestId("stElementToolbar")
      act(() => {
        const target =
          focusTarget === "host"
            ? screen.getByRole("button", { name: "host control" })
            : screen.getByRole("button", {
                name: /^Fullscreen$/,
                hidden: true,
              })
        target.focus()
      })
      await flushFloatingUi()

      expect(toolbar).toHaveStyle(expectedStyle)
    }
  )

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

  it("hides after the pointer leaves the viewport from the element", async () => {
    vi.useFakeTimers()
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(
      <ToolbarBesideContext.Provider value={true}>
        <div data-testid="toolbar-host">
          <Toolbar {...getToolbarProps({ locked: false })} />
        </div>
      </ToolbarBesideContext.Provider>
    )
    const toolbar = screen.getByTestId("stElementToolbar")
    await user.hover(screen.getByTestId("toolbar-host"))

    act(() => {
      document.documentElement.dispatchEvent(new Event("pointerleave"))
    })
    // The close delay keeps the bar up in case the pointer comes right back.
    expect(toolbar).toHaveStyle({ opacity: "1" })

    act(() => {
      vi.advanceTimersByTime(120)
    })
    expect(toolbar).toHaveStyle({ opacity: "0" })
    vi.useRealTimers()
    await flushFloatingUi()
  })

  describe("keys pressed on the bar's only action", () => {
    /** Renders controls around a beside bar and focuses its Fullscreen button. */
    const renderWithFocusedAction = async ({
      before,
      after,
    }: {
      before?: ReactNode
      after?: ReactNode
    }): Promise<HTMLElement> => {
      render(
        <>
          {before}
          <ToolbarBesideContext.Provider value={true}>
            <div data-testid="toolbar-host">
              <Toolbar {...getToolbarProps()} />
            </div>
          </ToolbarBesideContext.Provider>
          {after}
        </>
      )
      await flushFloatingUi()
      const fullscreen = screen.getByRole("button", { name: "Fullscreen" })
      act(() => fullscreen.focus())
      return fullscreen
    }

    it("skips controls that can't take focus on Tab", async () => {
      const user = userEvent.setup()
      await renderWithFocusedAction({
        after: (
          <>
            <button type="button" disabled>
              disabled
            </button>
            <button type="button" hidden>
              hidden
            </button>
            <div data-testid="background">
              <button type="button">background</button>
            </div>
            <button type="button">after</button>
          </>
        ),
      })
      // Open modals hide the content behind them this way.
      screen.getByTestId("background").setAttribute("aria-hidden", "true")

      await user.tab()

      expect(screen.getByRole("button", { name: "after" })).toHaveFocus()
      await flushFloatingUi()
    })

    it("moves to the control before the element on Shift+Tab", async () => {
      const user = userEvent.setup()
      await renderWithFocusedAction({
        before: <button type="button">before</button>,
        after: <button type="button">after</button>,
      })

      await user.tab({ shift: true })

      expect(screen.getByRole("button", { name: "before" })).toHaveFocus()
      await flushFloatingUi()
    })

    it.each([
      { key: "Tab", reason: "nothing follows the element" },
      { key: "ArrowDown", reason: "it is not a Tab key" },
    ])("leaves $key to the browser when $reason", async ({ key }) => {
      const user = userEvent.setup()
      await renderWithFocusedAction({
        before: <button type="button">before</button>,
      })
      let wasDefaultPrevented: boolean | undefined
      document.addEventListener(
        "keydown",
        event => {
          wasDefaultPrevented = event.defaultPrevented
        },
        { once: true }
      )

      await user.keyboard(`{${key}}`)

      expect(wasDefaultPrevented).toBe(false)
      await flushFloatingUi()
    })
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
    const fullscreen = screen.getByRole("button", {
      name: /^Fullscreen$/,
      hidden: true,
    })
    act(() => {
      fullscreen.focus()
    })
    expect(fullscreen).toHaveFocus()
    expect(toolbar).toHaveStyle({ opacity: "1" })
    // A focused bar never uses `visibility: hidden`, which would drop the focus.
    expect(toolbar).toHaveStyle({ visibility: "visible" })
    await flushFloatingUi()
  })

  it("keeps portaled buttons out of the tab order until focus enters the bar", async () => {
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

    const fullscreen = screen.getByRole("button", {
      name: /^Fullscreen$/,
      hidden: true,
    })
    expect(fullscreen).toHaveAttribute("tabindex", "-1")

    // Keyboard focus on the host shows the bar, but its actions stay out of the
    // tab order (they are reached through the entry button instead).
    const hostControl = screen.getByRole("button", { name: "host control" })
    act(() => {
      hostControl.focus()
    })
    expect(hostControl).toHaveFocus()
    expect(fullscreen).toHaveAttribute("tabindex", "-1")
    await flushFloatingUi()
  })

  it("opens the beside toolbar from an entry-tab-stop click", async () => {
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

    const entryStop = screen.getByRole("button", {
      name: "Show toolbar: Chart",
    })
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

    const download = screen.getByRole("button", {
      name: "Download",
      hidden: true,
    })
    const fullscreen = screen.getByRole("button", {
      name: /^Fullscreen$/,
      hidden: true,
    })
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

  it("omits entry tab stop and portal when the beside toolbar has no actions", async () => {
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
    // Tab onto the entry button forwards focus into the revealed bar.
    expect(screen.getByTestId("stElementToolbar")).toHaveStyle({
      opacity: "1",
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
    // Entry tab stop stays available so the next Tab can re-enter the bar.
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

  it("resets keyboard tab order when the host is hidden with focus in the bar", async () => {
    // Capture every observer (Floating UI creates its own) to fire them by hand.
    const resizeCallbacks: Array<(entries: unknown[]) => void> = []
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(callback: (entries: unknown[]) => void) {
          resizeCallbacks.push(callback)
        }
        observe = vi.fn()
        unobserve = vi.fn()
        disconnect = vi.fn()
      }
    )
    const rectSpy = vi.mocked(HTMLElement.prototype.getBoundingClientRect)
    const notifyResize = (): void => {
      act(() => {
        resizeCallbacks.forEach(callback => callback([]))
      })
    }

    try {
      render(
        <ToolbarBesideContext.Provider value={true}>
          <div data-testid="toolbar-host">
            <Toolbar {...getToolbarProps({ locked: true })}>
              <ToolbarAction
                {...getToolbarActionsProps({ label: "Download" })}
              />
            </Toolbar>
          </div>
        </ToolbarBesideContext.Provider>
      )
      await flushFloatingUi()

      // Query by selector: a locked bar is clip-hidden under jsdom's rects.
      const getDownload = (): HTMLButtonElement =>
        document.querySelector<HTMLButtonElement>(
          'button[aria-label="Download"]'
        ) as HTMLButtonElement
      const download = getDownload()
      act(() => {
        download.focus()
      })
      await waitFor(() => {
        expect(download.tabIndex).not.toBe(-1)
      })

      // Hiding the host unmounts the portal without a focusout.
      rectSpy.mockReturnValue({
        ...hostRect,
        width: 0,
        height: 0,
        toJSON: () => ({}),
      })
      notifyResize()
      await waitFor(() => {
        expect(
          screen.queryByTestId("stElementToolbar")
        ).not.toBeInTheDocument()
      })

      // When the host returns, the bar is not left in document-end tab order.
      rectSpy.mockReturnValue(hostRect)
      notifyResize()
      await flushFloatingUi()
      await waitFor(() => {
        expect(getDownload().tabIndex).toBe(-1)
      })
      expect(
        document.querySelector<HTMLElement>(
          '[data-st-toolbar-tabstop="entry"]'
        )?.tabIndex
      ).toBe(0)
    } finally {
      vi.unstubAllGlobals()
    }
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
