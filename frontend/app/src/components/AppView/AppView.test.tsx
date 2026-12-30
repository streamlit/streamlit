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

import { act, screen, within } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"

import { shouldShowNavigation } from "@streamlit/app/src/components/Navigation/utils"
import {
  AppRoot,
  BlockNode,
  ComponentRegistry,
  createTheme,
  ElementNode,
  FileUploadClient,
  makeElementWithInfoText,
  mockEndpoints,
  mockSessionInfo,
  mockTheme,
  type NavigationContextProps,
  ThemeProvider,
  toastQueue,
  TransientNode,
  WidgetStateManager,
} from "@streamlit/lib"
import {
  render,
  renderWithContexts,
  type RenderWithContextsOptions,
} from "@streamlit/lib/testing"
import {
  Block as BlockProto,
  ChatInput as ChatInputProto,
  Element,
  ForwardMsgMetadata,
  Logo as LogoProto,
  Navigation,
  PageConfig,
} from "@streamlit/protobuf"

import AppView, { type AppViewProps } from "./AppView"

const FAKE_SCRIPT_HASH = "fake_script_hash"

function getSidebarConfigContextOutput(
  context: RenderWithContextsOptions["sidebarConfigContext"] = {}
): NonNullable<RenderWithContextsOptions["sidebarConfigContext"]> {
  return {
    initialSidebarState: PageConfig.SidebarState.AUTO,
    appLogo: null,
    sidebarChevronDownshift: 0,
    expandSidebarNav: false,
    hideSidebarNav: false,
    ...context,
  }
}

function getNavigationContextOutput(
  context: Partial<NavigationContextProps> = {}
): NavigationContextProps {
  return {
    pageLinkBaseUrl: "",
    currentPageScriptHash: FAKE_SCRIPT_HASH,
    onPageChange: vi.fn(),
    navSections: [],
    appPages: [{ pageName: "streamlit_app", pageScriptHash: "page_hash" }],
    ...context,
  }
}

const buildMediaURL = vi.fn((url: string) => url)
const sendClientErrorToHost = vi.fn()
const mockEndpointProp = mockEndpoints({
  buildMediaURL,
  sendClientErrorToHost,
})

function getProps(props: Partial<AppViewProps> = {}): AppViewProps {
  const sessionInfo = mockSessionInfo()

  return {
    endpoints: mockEndpointProp,
    elements: AppRoot.empty(FAKE_SCRIPT_HASH, true),
    sendMessageToHost: vi.fn(),
    widgetMgr: new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    }),
    uploadClient: new FileUploadClient({
      sessionInfo,
      endpoints: mockEndpointProp,
      formsWithPendingRequestsChanged: () => {},
      requestFileURLs: vi.fn(),
    }),
    wideMode: false,
    embedded: false,
    widgetsDisabled: false,
    showToolbar: true,
    showPadding: false,
    disableScrolling: false,
    navigationPosition: Navigation.Position.SIDEBAR,
    addScriptFinishedHandler: vi.fn(),
    removeScriptFinishedHandler: vi.fn(),
    componentRegistry: new ComponentRegistry(mockEndpointProp),
    ...props,
  }
}

// Helper to render AppView with proper context
function renderAppView(
  props: Partial<AppViewProps> = {},
  overrides?: {
    sidebarConfigContext?: RenderWithContextsOptions["sidebarConfigContext"]
    navigationContext?: Partial<NavigationContextProps>
  }
): ReturnType<typeof renderWithContexts> {
  const sidebarConfigContextValues = getSidebarConfigContextOutput(
    overrides?.sidebarConfigContext ?? {}
  )

  const navigationContextValues = getNavigationContextOutput(
    overrides?.navigationContext ?? {}
  )

  return renderWithContexts(<AppView {...getProps(props)} />, {
    sidebarConfigContext: sidebarConfigContextValues,
    navigationContext: navigationContextValues,
  })
}

function createAllowEmptyBlock(
  children: Array<BlockNode | ElementNode | TransientNode> = []
): BlockNode {
  return new BlockNode(
    FAKE_SCRIPT_HASH,
    children,
    new BlockProto({ allowEmpty: true })
  )
}

function createChatInputNode(
  id: string,
  isAutoPositionedAtBottom = false
): ElementNode {
  return new ElementNode(
    new Element({
      chatInput: {
        id,
        placeholder: "Enter Text Here",
        disabled: false,
        default: "",
        acceptFile: ChatInputProto.AcceptFile.NONE,
        fileType: [],
        isAutoPositionedAtBottom,
      },
    }),
    ForwardMsgMetadata.create({}),
    "no script run id",
    FAKE_SCRIPT_HASH
  )
}

function appRootWithBottom(
  children: Array<BlockNode | ElementNode | TransientNode>
): AppRoot {
  return new AppRoot(
    FAKE_SCRIPT_HASH,
    new BlockNode(FAKE_SCRIPT_HASH, [
      createAllowEmptyBlock(),
      createAllowEmptyBlock(),
      createAllowEmptyBlock(),
      createAllowEmptyBlock(children),
    ])
  )
}

describe("AppView element", () => {
  it("renders without crashing", () => {
    render(<AppView {...getProps()} />)
    const appViewContainer = screen.getByTestId("stAppViewContainer")
    expect(appViewContainer).toBeInTheDocument()
    expect(appViewContainer).toHaveClass("stAppViewContainer")
  })

  it("exposes a main landmark targeted by the skip link", async () => {
    const user = userEvent.setup()
    const hashBefore = window.location.hash
    render(<AppView {...getProps()} />)

    const main = screen.getByRole("main")
    expect(main).toHaveAttribute("id", "stMain")
    expect(main).toHaveAttribute("data-testid", "stMain")

    const skipLink = screen.getByRole("link", { name: "Skip to main content" })
    expect(skipLink).toHaveAttribute("href", "#stMain")
    expect(skipLink).toHaveAttribute("data-testid", "stSkipToContent")
    // The app shell renders the skip link before all other chrome.
    expect(screen.getByTestId("stAppViewContainer").firstChild).toBe(skipLink)

    // Activation focuses main without writing location.hash (embed hosts
    // mirror hashchange as UPDATE_HASH).
    await user.click(skipLink)
    expect(main).toHaveFocus()
    expect(window.location.hash).toBe(hashBefore)
  })

  it("renders the toast container when toasts are present", () => {
    render(<AppView {...getProps()} />)

    // ToastRegion only renders when there are visible toasts
    expect(screen.queryByTestId("stToastContainer")).not.toBeInTheDocument()

    // Add a toast and verify the container appears
    act(() => {
      toastQueue.add({ body: "test toast" }, { timeout: undefined })
    })
    const toastContainer = screen.getByTestId("stToastContainer")
    expect(toastContainer).toBeInTheDocument()
    expect(toastContainer).toHaveClass("stToastContainer")

    // Clean up
    act(() => {
      toastQueue.visibleToasts.forEach((t: { key: string }) =>
        toastQueue.close(t.key)
      )
    })
  })

  it("renders the skills nudge in its anchor and coexists with toasts", () => {
    render(
      <AppView
        {...getProps({
          skillsNudge: <div data-testid="stSkillsNudge">nudge</div>,
        })}
      />
    )

    const anchor = screen.getByTestId("stSkillsNudgeAnchor")
    const nudge = screen.getByTestId("stSkillsNudge")
    expect(nudge).toBeVisible()
    // The nudge renders inside its fixed top-right anchor.
    expect(anchor).toContainElement(nudge)

    // An app toast renders alongside the nudge, not in place of it: the nudge
    // is persistent (its own fixed card) while the toast region is separate.
    act(() => {
      toastQueue.add({ body: "coexisting toast" }, { timeout: undefined })
    })
    expect(screen.getByTestId("stSkillsNudge")).toBeVisible()
    expect(screen.getByText("coexisting toast")).toBeVisible()
    // The toast region is NOT nested in the nudge anchor (it positions itself /
    // portals to the body); they are independent. The vertical stacking (toast
    // region pushed below the nudge) depends on layout + ResizeObserver, which
    // jsdom does not implement, so it is asserted in the e2e instead.
    expect(anchor).not.toContainElement(screen.getByTestId("stToastContainer"))

    // Clean up
    act(() => {
      toastQueue.visibleToasts.forEach((t: { key: string }) =>
        toastQueue.close(t.key)
      )
    })
  })

  it("moves the toast region below the measured skills nudge and back once it is gone", () => {
    const resizeCallbacks = new Map<HTMLElement, ResizeObserverCallback>()
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(private readonly callback: ResizeObserverCallback) {}

        observe(element: HTMLElement): void {
          resizeCallbacks.set(element, this.callback)
        }

        unobserve(): void {}

        disconnect(): void {}
      }
    )

    try {
      const props = getProps()
      const { rerender } = render(
        <AppView {...props} skillsNudge={<div>nudge</div>} />
      )
      act(() => {
        toastQueue.add({ body: "test toast" }, { timeout: undefined })
      })
      const toastRegion = screen.getByTestId("stToastContainer")
      expect(toastRegion.style.top).toBe("")

      const anchor = screen.getByTestId("stSkillsNudgeAnchor")
      act(() => {
        resizeCallbacks.get(anchor)?.(
          [{ contentRect: { height: 120 } } as ResizeObserverEntry],
          {} as ResizeObserver
        )
      })
      expect(toastRegion.style.top).toContain("120px")

      rerender(<AppView {...props} />)
      expect(screen.getByTestId("stToastContainer").style.top).toBe("")
    } finally {
      act(() => {
        toastQueue.visibleToasts.forEach((t: { key: string }) =>
          toastQueue.close(t.key)
        )
      })
      vi.unstubAllGlobals()
    }
  })

  it("does not render the nudge anchor when no nudge is provided", () => {
    render(<AppView {...getProps()} />)
    expect(screen.queryByTestId("stSkillsNudgeAnchor")).not.toBeInTheDocument()
  })

  it("does not render a sidebar when there are no elements and only one page", () => {
    render(<AppView {...getProps()} />)

    const sidebar = screen.queryByTestId("stSidebar")
    expect(sidebar).not.toBeInTheDocument()
  })

  it("renders a sidebar when there are elements and only one page", () => {
    const sidebarElement = new ElementNode(
      makeElementWithInfoText("sidebar!"),
      ForwardMsgMetadata.create({}),
      "no script run id",
      FAKE_SCRIPT_HASH
    )

    const sidebar = new BlockNode(
      FAKE_SCRIPT_HASH,
      [sidebarElement],
      new BlockProto({ allowEmpty: true })
    )

    const main = new BlockNode(
      FAKE_SCRIPT_HASH,
      [],
      new BlockProto({ allowEmpty: true })
    )
    const event = new BlockNode(
      FAKE_SCRIPT_HASH,
      [],
      new BlockProto({ allowEmpty: true })
    )
    const bottom = new BlockNode(
      FAKE_SCRIPT_HASH,
      [],
      new BlockProto({ allowEmpty: true })
    )

    const props = getProps({
      elements: new AppRoot(
        FAKE_SCRIPT_HASH,
        new BlockNode(FAKE_SCRIPT_HASH, [main, sidebar, event, bottom])
      ),
    })
    render(<AppView {...props} />)

    const sidebarDOMElement = screen.queryByTestId("stSidebar")
    expect(sidebarDOMElement).toBeInTheDocument()
  })

  it("renders a sidebar when there are no elements but multiple pages", () => {
    renderAppView(
      {},
      {
        navigationContext: {
          appPages: [
            { pageName: "streamlit_app", pageScriptHash: "page_hash" },
            { pageName: "page2", pageScriptHash: "page2_hash" },
          ],
        },
      }
    )

    const sidebarDOMElement = screen.queryByTestId("stSidebar")
    expect(sidebarDOMElement).toBeInTheDocument()
  })

  it("does not render a sidebar when there are no elements, multiple pages, and hideSidebarNav is true", () => {
    renderAppView(
      {},
      {
        sidebarConfigContext: { hideSidebarNav: true },
        navigationContext: {
          appPages: [
            { pageName: "streamlit_app", pageScriptHash: "page_hash" },
            { pageName: "page2", pageScriptHash: "page2_hash" },
          ],
        },
      }
    )

    const sidebar = screen.queryByTestId("stSidebar")
    expect(sidebar).not.toBeInTheDocument()
  })

  it("renders a sidebar when there are elements and multiple pages", () => {
    const sidebarElement = new ElementNode(
      makeElementWithInfoText("sidebar!"),
      ForwardMsgMetadata.create({}),
      "no script run id",
      FAKE_SCRIPT_HASH
    )

    const sidebar = new BlockNode(
      FAKE_SCRIPT_HASH,
      [sidebarElement],
      new BlockProto({ allowEmpty: true })
    )

    const main = new BlockNode(
      FAKE_SCRIPT_HASH,
      [],
      new BlockProto({ allowEmpty: true })
    )
    const event = new BlockNode(
      FAKE_SCRIPT_HASH,
      [],
      new BlockProto({ allowEmpty: true })
    )
    const bottom = new BlockNode(
      FAKE_SCRIPT_HASH,
      [],
      new BlockProto({ allowEmpty: true })
    )

    renderAppView(
      {
        elements: new AppRoot(
          FAKE_SCRIPT_HASH,
          new BlockNode(FAKE_SCRIPT_HASH, [main, sidebar, event, bottom])
        ),
      },
      {
        navigationContext: {
          appPages: [
            { pageName: "streamlit_app", pageScriptHash: "page_hash" },
            { pageName: "page2", pageScriptHash: "page2_hash" },
          ],
        },
      }
    )

    const sidebarDOMElement = screen.queryByTestId("stSidebar")
    expect(sidebarDOMElement).toBeInTheDocument()
  })

  it("does not render the sidebar if there are no elements, multiple pages but hideSidebarNav is true", () => {
    renderAppView(
      {},
      {
        sidebarConfigContext: { hideSidebarNav: true },
        navigationContext: {
          appPages: [
            { pageName: "streamlit_app", pageScriptHash: "page_hash" },
            { pageName: "page2", pageScriptHash: "page2_hash" },
          ],
        },
      }
    )

    const sidebar = screen.queryByTestId("stSidebar")
    expect(sidebar).not.toBeInTheDocument()
  })

  it("does not render the wide class", () => {
    const main = new BlockNode(
      FAKE_SCRIPT_HASH,
      [],
      new BlockProto({ allowEmpty: true })
    )
    const sidebar = new BlockNode(
      FAKE_SCRIPT_HASH,
      [],
      new BlockProto({ allowEmpty: true })
    )
    const event = new BlockNode(
      FAKE_SCRIPT_HASH,
      [],
      new BlockProto({ allowEmpty: true })
    )
    const bottom = new BlockNode(
      FAKE_SCRIPT_HASH,
      [],
      new BlockProto({ allowEmpty: true })
    )

    const props = getProps({
      elements: new AppRoot(
        FAKE_SCRIPT_HASH,
        new BlockNode(FAKE_SCRIPT_HASH, [main, sidebar, event, bottom])
      ),
    })
    render(<AppView {...props} />)

    const style = window.getComputedStyle(
      screen.getByTestId("stMainBlockContainer")
    )
    expect(style.maxWidth).not.toEqual("initial")
  })

  it("does render the wide class when specified", () => {
    render(<AppView {...getProps({ wideMode: true })} />)
    const style = window.getComputedStyle(
      screen.getByTestId("stMainBlockContainer")
    )
    expect(style.maxWidth).toEqual("initial")
  })

  it("disables scrolling when disableScrolling is true", () => {
    render(<AppView {...getProps({ disableScrolling: true })} />)
    const style = window.getComputedStyle(screen.getByTestId("stMain"))
    expect(style.overflow).toEqual("hidden")
  })

  it("allows scrolling when disableScrolling is false", () => {
    render(<AppView {...getProps({ disableScrolling: false })} />)
    const style = window.getComputedStyle(screen.getByTestId("stMain"))
    expect(style.overflow).toEqual("auto")
  })

  it.each([
    { name: "main container", overrides: () => ({}) },
    {
      name: "scroll-to-bottom container",
      overrides: () => ({
        elements: appRootWithBottom([createChatInputNode("123", true)]),
      }),
    },
  ])(
    "applies the header scroll margin to a focused widget in the $name",
    ({ overrides }) => {
      render(<AppView {...getProps(overrides())} />)
      // Nested like a real widget, so a direct-child-only selector would miss it.
      const widget = document.createElement("button")
      const otherWidget = document.createElement("button")
      screen.getByTestId("stMainBlockContainer").append(widget, otherWidget)

      act(() => widget.focus())

      expect(widget).toHaveStyle({
        scrollMarginTop: mockTheme.emotion.sizes.headerHeight,
      })
      // Only the focused widget gets the margin.
      expect(otherWidget).not.toHaveStyle({
        scrollMarginTop: mockTheme.emotion.sizes.headerHeight,
      })
    }
  )

  describe("sticky bottom container focus margin", () => {
    const BOTTOM_HEIGHT_PROPERTY = "--st-sticky-bottom-height"
    let resizeCallbacks: Map<HTMLElement, ResizeObserverCallback>

    beforeEach(() => {
      resizeCallbacks = new Map()
      vi.stubGlobal(
        "ResizeObserver",
        class {
          constructor(private readonly callback: ResizeObserverCallback) {}

          observe(element: HTMLElement): void {
            resizeCallbacks.set(element, this.callback)
          }

          unobserve(): void {}

          disconnect(): void {
            resizeCallbacks.forEach((callback, element) => {
              if (callback === this.callback) {
                resizeCallbacks.delete(element)
              }
            })
          }
        }
      )
    })

    afterEach(() => {
      vi.unstubAllGlobals()
    })

    function resizeBottom(height: number): void {
      act(() => {
        resizeCallbacks.get(screen.getByTestId("stBottom"))?.(
          [{ contentRect: { height } } as ResizeObserverEntry],
          {} as ResizeObserver
        )
      })
    }

    it.each([
      { name: "main container", isAutoPositioned: false },
      { name: "scroll-to-bottom container", isAutoPositioned: true },
    ])(
      "publishes the bottom container height on the $name as it changes",
      ({ isAutoPositioned }) => {
        const elements = appRootWithBottom([
          createChatInputNode("123", isAutoPositioned),
        ])
        render(<AppView {...getProps({ elements })} />)
        // The scroll-to-bottom container uses its own test ID.
        const main = screen.getByTestId("stBottom")
          .parentElement as HTMLElement
        expect(main).toHaveClass("stMain")
        expect(main.style.getPropertyValue(BOTTOM_HEIGHT_PROPERTY)).toBe("")

        resizeBottom(90)
        expect(main.style.getPropertyValue(BOTTOM_HEIGHT_PROPERTY)).toBe(
          "90px"
        )

        // The chat input grows while the user types.
        resizeBottom(140)
        expect(main.style.getPropertyValue(BOTTOM_HEIGHT_PROPERTY)).toBe(
          "140px"
        )
      }
    )

    it("clears the published height once the bottom container is gone", () => {
      const props = getProps({
        elements: appRootWithBottom([createChatInputNode("123")]),
      })
      const { rerender } = render(<AppView {...props} />)
      resizeBottom(90)
      const main = screen.getByTestId("stMain")
      const bottom = screen.getByTestId("stBottom")
      expect(main.style.getPropertyValue(BOTTOM_HEIGHT_PROPERTY)).toBe("90px")
      expect(resizeCallbacks.has(bottom)).toBe(true)

      rerender(<AppView {...props} elements={appRootWithBottom([])} />)

      expect(screen.queryByTestId("stBottom")).not.toBeInTheDocument()
      expect(resizeCallbacks.has(bottom)).toBe(false)
      expect(main.style.getPropertyValue(BOTTOM_HEIGHT_PROPERTY)).toBe("")
    })

    it("applies the bottom scroll margin to focused main-area widgets, but resets it inside the bottom container", () => {
      render(
        <AppView
          {...getProps({
            elements: appRootWithBottom([createChatInputNode("123")]),
          })}
        />
      )
      const mainWidget = document.createElement("button")
      const bottomWidget = document.createElement("button")
      screen.getByTestId("stMainBlockContainer").append(mainWidget)
      screen.getByTestId("stBottomBlockContainer").append(bottomWidget)

      act(() => mainWidget.focus())
      expect(mainWidget).toHaveStyle({
        scrollMarginBottom: `var(${BOTTOM_HEIGHT_PROPERTY}, 0px)`,
      })

      act(() => bottomWidget.focus())
      expect(bottomWidget).toHaveStyle({ scrollMarginBottom: "0" })
      expect(bottomWidget).not.toHaveStyle({
        scrollMarginBottom: `var(${BOTTOM_HEIGHT_PROPERTY}, 0px)`,
      })
    })
  })

  describe("top padding logic", () => {
    const getMainBlockContainerStyle = (): CSSStyleDeclaration => {
      return window.getComputedStyle(
        screen.getByTestId("stMainBlockContainer")
      )
    }

    describe("non-embedded apps", () => {
      it("uses 6rem top padding by default", () => {
        render(<AppView {...getProps({ embedded: false })} />)
        const style = getMainBlockContainerStyle()
        expect(style.paddingTop).toEqual("6rem")
      })

      it("uses 6rem top padding regardless of showPadding", () => {
        render(
          <AppView {...getProps({ embedded: false, showPadding: true })} />
        )
        const style = getMainBlockContainerStyle()
        expect(style.paddingTop).toEqual("6rem")
      })

      it("uses 6rem top padding regardless of showToolbar", () => {
        render(
          <AppView {...getProps({ embedded: false, showToolbar: true })} />
        )
        const style = getMainBlockContainerStyle()
        expect(style.paddingTop).toEqual("6rem")
      })

      it("uses 8rem top padding when top nav is showing (>1 page)", () => {
        renderAppView(
          {
            embedded: false,
            navigationPosition: Navigation.Position.TOP,
          },
          {
            navigationContext: {
              appPages: [
                { pageName: "page1", pageScriptHash: "hash1" },
                { pageName: "page2", pageScriptHash: "hash2" },
              ],
            },
          }
        )
        const style = getMainBlockContainerStyle()
        expect(style.paddingTop).toEqual("8rem")
      })

      it("uses 6rem top padding when top nav is not showing (single page)", () => {
        renderAppView(
          {
            embedded: false,
            navigationPosition: Navigation.Position.TOP,
          },
          {
            navigationContext: {
              appPages: [{ pageName: "page1", pageScriptHash: "hash1" }],
            },
          }
        )
        const style = getMainBlockContainerStyle()
        expect(style.paddingTop).toEqual("6rem")
      })

      it("uses 6rem top padding regardless of sidebar content (hasSidebar does not affect non-embedded)", () => {
        const sidebarElement = new ElementNode(
          makeElementWithInfoText("sidebar!"),
          ForwardMsgMetadata.create({}),
          "no script run id",
          FAKE_SCRIPT_HASH
        )

        const sidebar = new BlockNode(
          FAKE_SCRIPT_HASH,
          [sidebarElement],
          new BlockProto({ allowEmpty: true })
        )

        const empty = new BlockNode(
          FAKE_SCRIPT_HASH,
          [],
          new BlockProto({ allowEmpty: true })
        )

        renderAppView(
          {
            elements: new AppRoot(
              FAKE_SCRIPT_HASH,
              new BlockNode(FAKE_SCRIPT_HASH, [empty, sidebar, empty, empty])
            ),
            embedded: false, // Non-embedded
          },
          {
            navigationContext: {
              appPages: [{ pageName: "page1", pageScriptHash: "hash1" }], // Single page, no top nav
            },
          }
        )
        const style = getMainBlockContainerStyle()
        expect(style.paddingTop).toEqual("6rem") // Should be 6rem, not affected by sidebar
      })
    })

    describe("embedded apps", () => {
      describe("with show_padding option", () => {
        it("uses 6rem top padding when showPadding=true", () => {
          render(
            <AppView {...getProps({ embedded: true, showPadding: true })} />
          )
          const style = getMainBlockContainerStyle()
          expect(style.paddingTop).toEqual("6rem")
          expect(style.paddingBottom).toEqual("10rem")
        })

        it("uses 6rem top padding when showPadding=true regardless of header content", () => {
          // Create elements that would trigger hasHeader=true
          const logo = LogoProto.create({
            image: "https://example.com/logo.png",
          })

          renderAppView(
            {
              embedded: true,
              showPadding: true,
              navigationPosition: Navigation.Position.TOP,
            },
            {
              sidebarConfigContext: { appLogo: logo },
            }
          )

          const style = getMainBlockContainerStyle()
          expect(style.paddingTop).toEqual("6rem")
        })

        it("uses 6rem top padding even with top nav (never 8rem for embedded apps)", () => {
          render(
            <AppView
              {...getProps({
                embedded: true,
                showPadding: true,
                navigationPosition: Navigation.Position.TOP,
              })}
            />
          )

          const style = getMainBlockContainerStyle()
          expect(style.paddingTop).toEqual("6rem")
        })
      })

      describe("with show_toolbar option", () => {
        it("uses 6rem top padding when showToolbar=true", () => {
          render(
            <AppView {...getProps({ embedded: true, showToolbar: true })} />
          )
          const style = getMainBlockContainerStyle()
          expect(style.paddingTop).toEqual("6rem")
        })

        it("uses 6rem top padding when showToolbar=true regardless of header content", () => {
          // Create elements that would trigger hasHeader=true
          const logo = LogoProto.create({
            image: "https://example.com/logo.png",
          })

          renderAppView(
            {
              embedded: true,
              navigationPosition: Navigation.Position.TOP,
              showToolbar: true,
            },
            {
              sidebarConfigContext: { appLogo: logo },
            }
          )

          const style = getMainBlockContainerStyle()
          expect(style.paddingTop).toEqual("6rem")
        })
      })

      describe("with both show_padding and show_toolbar options", () => {
        it("uses 6rem top padding when both showPadding=true and showToolbar=true", () => {
          render(
            <AppView
              {...getProps({
                embedded: true,
                showPadding: true,
                showToolbar: true,
              })}
            />
          )
          const style = getMainBlockContainerStyle()
          expect(style.paddingTop).toEqual("6rem")
        })
      })

      describe("without show_padding or show_toolbar options", () => {
        it("uses overlay-toolbar clearance padding when no header content", () => {
          render(
            <AppView
              {...getProps({
                embedded: true,
                showPadding: false,
                showToolbar: false,
                navigationPosition: Navigation.Position.SIDEBAR,
              })}
            />
          )

          const mainBlock = screen.getByTestId("stMainBlockContainer")
          // calc(...) keeps clearance at baseFontSize < 16; equals 2.35rem at 16px.
          // Use toHaveStyle (not getComputedStyle): jsdom does not resolve max() in calc.
          expect(mainBlock).toHaveStyle(
            "padding-top: calc(0.25rem + 0.25rem + 0.25rem + 0.1rem + max(1.5rem, 24px))"
          )
          expect(getMainBlockContainerStyle().paddingBottom).toEqual("1rem")
        })

        it("uses 4.5rem top padding when header content exists (logo)", () => {
          const logo = LogoProto.create({
            image: "https://example.com/logo.png",
          })

          renderAppView(
            {
              embedded: true,
              showPadding: false,
              showToolbar: false,
            },
            {
              sidebarConfigContext: { appLogo: logo },
            }
          )

          const style = getMainBlockContainerStyle()
          expect(style.paddingTop).toEqual("4.5rem")
          expect(style.paddingBottom).toEqual("1rem")
        })

        it("uses 4.5rem top padding when header content exists (navigation)", () => {
          renderAppView(
            {
              embedded: true,
              showPadding: false,
              navigationPosition: Navigation.Position.TOP,
              showToolbar: false,
            },
            {
              sidebarConfigContext: {
                appLogo: null,
              },
              navigationContext: {
                appPages: [
                  { pageName: "page1", pageScriptHash: "hash1" },
                  { pageName: "page2", pageScriptHash: "hash2" },
                ],
              },
            }
          )

          const style = getMainBlockContainerStyle()
          expect(style.paddingTop).toEqual("4.5rem")
          expect(style.paddingBottom).toEqual("1rem")
        })

        it("uses 4.5rem top padding when header content exists (sidebar expand button)", () => {
          const sidebarElement = new ElementNode(
            makeElementWithInfoText("sidebar!"),
            ForwardMsgMetadata.create({}),
            "no script run id",
            FAKE_SCRIPT_HASH
          )

          const sidebar = new BlockNode(
            FAKE_SCRIPT_HASH,
            [sidebarElement],
            new BlockProto({ allowEmpty: true })
          )

          const empty = new BlockNode(
            FAKE_SCRIPT_HASH,
            [],
            new BlockProto({ allowEmpty: true })
          )

          const props = getProps({
            elements: new AppRoot(
              FAKE_SCRIPT_HASH,
              new BlockNode(FAKE_SCRIPT_HASH, [empty, sidebar, empty, empty])
            ),
            embedded: true,
            showPadding: false,
          })

          renderAppView(
            { ...props, showToolbar: false },
            {
              sidebarConfigContext: {
                initialSidebarState: PageConfig.SidebarState.COLLAPSED,
              },
            }
          )
          const style = getMainBlockContainerStyle()
          expect(style.paddingTop).toEqual("4.5rem")
          expect(style.paddingBottom).toEqual("1rem")
        })

        it("uses 4.5rem top padding when sidebar content exists (hasSidebar=true)", () => {
          const sidebarElement = new ElementNode(
            makeElementWithInfoText("sidebar!"),
            ForwardMsgMetadata.create({}),
            "no script run id",
            FAKE_SCRIPT_HASH
          )

          const sidebar = new BlockNode(
            FAKE_SCRIPT_HASH,
            [sidebarElement],
            new BlockProto({ allowEmpty: true })
          )

          const empty = new BlockNode(
            FAKE_SCRIPT_HASH,
            [],
            new BlockProto({ allowEmpty: true })
          )

          const props = getProps({
            showToolbar: false,
            elements: new AppRoot(
              FAKE_SCRIPT_HASH,
              new BlockNode(FAKE_SCRIPT_HASH, [empty, sidebar, empty, empty])
            ),
            embedded: true,
            showPadding: false,
          })

          render(<AppView {...props} />)
          const style = getMainBlockContainerStyle()
          expect(style.paddingTop).toEqual("4.5rem")
          expect(style.paddingBottom).toEqual("1rem")
        })
      })
    })

    describe("edge cases", () => {
      it("prioritizes showPadding over header content", () => {
        const logo = LogoProto.create({
          image: "https://example.com/logo.png",
        })

        renderAppView(
          {
            embedded: true,
            showPadding: true,
          },
          {
            sidebarConfigContext: { appLogo: logo },
          }
        )

        const style = getMainBlockContainerStyle()
        expect(style.paddingTop).toEqual("6rem")
      })

      it("prioritizes showToolbar over header content", () => {
        const logo = LogoProto.create({
          image: "https://example.com/logo.png",
        })

        renderAppView(
          {
            embedded: true,
            showPadding: false,
            showToolbar: true,
          },
          {
            sidebarConfigContext: { appLogo: logo },
          }
        )

        const style = getMainBlockContainerStyle()
        expect(style.paddingTop).toEqual("6rem")
      })
    })
  })

  describe("configured padding (theme.paddingTop / theme.paddingBottom)", () => {
    const getMainBlockContainerStyle = (): CSSStyleDeclaration => {
      return window.getComputedStyle(
        screen.getByTestId("stMainBlockContainer")
      )
    }

    /** Render AppView with a custom Emotion theme so styled-components pick up paddingTop/Bottom. */
    const renderWithPaddingTheme = (
      themeOverrides: { paddingTop?: string; paddingBottom?: string },
      appViewProps: Partial<AppViewProps> = {},
      overrides?: {
        navigationContext?: Partial<NavigationContextProps>
      }
    ): ReturnType<typeof renderWithContexts> => {
      const customTheme = createTheme("Custom", themeOverrides)
      return renderWithContexts(
        <ThemeProvider theme={customTheme.emotion}>
          <AppView {...getProps(appViewProps)} />
        </ThemeProvider>,
        {
          sidebarConfigContext: getSidebarConfigContextOutput(),
          navigationContext: getNavigationContextOutput(
            overrides?.navigationContext
          ),
        }
      )
    }

    it("applies configured paddingTop directly when no header chrome is shown", () => {
      // showToolbar: false → hasHeader = false → author gap is used as-is
      renderWithPaddingTheme(
        { paddingTop: "2rem" },
        { embedded: false, showToolbar: false }
      )
      const style = getMainBlockContainerStyle()
      expect(style.paddingTop).toEqual("2rem")
    })

    it("adds headerHeight to configured paddingTop when header chrome is shown", () => {
      // showToolbar: true (default) → hasHeader = true → calc(headerHeight + authorGap)
      renderWithPaddingTheme({ paddingTop: "1rem" }, { embedded: false })
      const style = getMainBlockContainerStyle()
      // headerHeight is 3.75rem from the base theme
      expect(style.paddingTop).toEqual("calc(3.75rem + 1rem)")
    })

    it("keeps configured paddingTop as calc(headerHeight + value) with top nav", () => {
      // Unset top-nav path is 8rem; configured path must stay headerHeight +
      // value and must not pick up the legacy +2rem.
      renderWithPaddingTheme(
        { paddingTop: "1rem" },
        {
          embedded: false,
          navigationPosition: Navigation.Position.TOP,
        },
        {
          navigationContext: {
            appPages: [
              { pageName: "page1", pageScriptHash: "hash1" },
              { pageName: "page2", pageScriptHash: "hash2" },
            ],
          },
        }
      )
      const style = getMainBlockContainerStyle()
      expect(style.paddingTop).toEqual("calc(3.75rem + 1rem)")
    })

    it("preserves unset 6rem path when paddingTop is not configured", () => {
      render(<AppView {...getProps({ embedded: false })} />)
      const style = getMainBlockContainerStyle()
      expect(style.paddingTop).toEqual("6rem")
    })

    it("uses configured paddingBottom regardless of showPadding", () => {
      renderWithPaddingTheme(
        { paddingBottom: "4rem" },
        { embedded: false, showPadding: true }
      )
      const style = getMainBlockContainerStyle()
      expect(style.paddingBottom).toEqual("4rem")
    })

    it("uses configured paddingBottom when showPadding=false", () => {
      renderWithPaddingTheme(
        { paddingBottom: "1rem" },
        { embedded: false, showPadding: false }
      )
      const style = getMainBlockContainerStyle()
      expect(style.paddingBottom).toEqual("1rem")
    })

    it("preserves unset 10rem bottom path when paddingBottom is not configured", () => {
      render(<AppView {...getProps({ embedded: false, showPadding: true })} />)
      const style = getMainBlockContainerStyle()
      expect(style.paddingBottom).toEqual("10rem")
    })

    it("embed URL options do not clamp configured paddingTop", () => {
      // Embedded with showPadding=true — unset path is 6rem; configured value
      // must stay as-is (with headerHeight when the toolbar is shown).
      renderWithPaddingTheme(
        { paddingTop: "2rem" },
        { embedded: true, showPadding: true, showToolbar: true }
      )
      const style = getMainBlockContainerStyle()
      expect(style.paddingTop).toEqual("calc(3.75rem + 2rem)")
    })
  })

  describe("handles logo rendering with no sidebar", () => {
    const imageOnly = LogoProto.create({
      image:
        "https://global.discourse-cdn.com/business7/uploads/streamlit/original/2X/8/8cb5b6c0e1fe4e4ebfd30b769204c0d30c332fec.png",
    })

    const imageWithLink = LogoProto.create({
      image:
        "https://global.discourse-cdn.com/business7/uploads/streamlit/original/2X/8/8cb5b6c0e1fe4e4ebfd30b769204c0d30c332fec.png",
      link: "www.example.com",
    })

    const imageWithSize = LogoProto.create({
      image:
        "https://global.discourse-cdn.com/business7/uploads/streamlit/original/2X/8/8cb5b6c0e1fe4e4ebfd30b769204c0d30c332fec.png",
      size: "large",
    })

    const fullAppLogo = LogoProto.create({
      image:
        "https://global.discourse-cdn.com/business7/uploads/streamlit/original/2X/8/8cb5b6c0e1fe4e4ebfd30b769204c0d30c332fec.png",
      link: "www.example.com",
      iconImage: "https://docs.streamlit.io/logo.svg",
    })

    it("doesn't render if no logo provided", () => {
      renderAppView(getProps(), {
        sidebarConfigContext: { appLogo: null },
      })
      expect(screen.queryByTestId("stHeaderLogo")).not.toBeInTheDocument()
    })

    it("uses iconImage if provided", () => {
      const sourceSpy = vi.spyOn(mockEndpointProp, "buildMediaURL")
      renderAppView({}, { sidebarConfigContext: { appLogo: fullAppLogo } })
      const collapsedLogo = screen.getByTestId("stHeaderLogo")
      expect(collapsedLogo).toBeInTheDocument()
      expect(sourceSpy).toHaveBeenCalledWith(
        "https://docs.streamlit.io/logo.svg"
      )
      expect(collapsedLogo).toHaveClass("stLogo")
    })

    it("defaults to image if no iconImage", () => {
      const sourceSpy = vi.spyOn(mockEndpointProp, "buildMediaURL")
      renderAppView({}, { sidebarConfigContext: { appLogo: imageOnly } })

      const collapsedLogo = screen.getByTestId("stHeaderLogo")
      expect(collapsedLogo).toBeInTheDocument()
      expect(sourceSpy).toHaveBeenCalledWith(
        "https://global.discourse-cdn.com/business7/uploads/streamlit/original/2X/8/8cb5b6c0e1fe4e4ebfd30b769204c0d30c332fec.png"
      )
    })

    it("default no link with image size medium", () => {
      renderAppView({}, { sidebarConfigContext: { appLogo: imageOnly } })
      expect(screen.queryByTestId("stLogoLink")).not.toBeInTheDocument()
      expect(screen.getByTestId("stHeaderLogo")).toHaveStyle({
        height: "1.5rem",
      })
    })

    it("link with image if provided", () => {
      renderAppView({}, { sidebarConfigContext: { appLogo: imageWithLink } })
      expect(screen.getByTestId("stLogoLink")).toHaveAttribute(
        "href",
        "www.example.com"
      )
    })

    it("renders logo - large size when specified", () => {
      renderAppView({}, { sidebarConfigContext: { appLogo: imageWithSize } })
      expect(screen.getByTestId("stHeaderLogo")).toHaveStyle({
        height: "2rem",
      })
    })

    it("sends an CLIENT_ERROR message when the logo source fails to load", () => {
      const props = getProps({})
      renderAppView(props, { sidebarConfigContext: { appLogo: imageOnly } })
      const logoElement = screen.getByTestId("stHeaderLogo")
      expect(logoElement).toBeInTheDocument()

      logoElement.dispatchEvent(new Event("error"))

      expect(sendClientErrorToHost).toHaveBeenCalledWith(
        "Header Logo",
        "Logo source failed to load",
        "onerror triggered",
        "https://global.discourse-cdn.com/business7/uploads/streamlit/original/2X/8/8cb5b6c0e1fe4e4ebfd30b769204c0d30c332fec.png"
      )
    })
  })

  describe("when window.location.hash changes", () => {
    let originalLocation: Location
    beforeEach(() => {
      originalLocation = window.location
    })
    afterEach(() => {
      Object.defineProperty(window, "location", {
        value: originalLocation,
        writable: true,
        configurable: true,
      })
    })

    it("sends UPDATE_HASH message to host", () => {
      const sendMessageToHost = vi.fn()
      render(<AppView {...getProps({ sendMessageToHost })} />)

      window.location.hash = "mock_hash"
      window.dispatchEvent(new HashChangeEvent("hashchange"))
      expect(sendMessageToHost).toHaveBeenCalledWith({
        hash: "#mock_hash",
        type: "UPDATE_HASH",
      })
    })
  })

  it("does not render a Scroll To Bottom container when no bottom container is present", () => {
    const props = getProps()
    render(<AppView {...props} />)

    const stbContainer = screen.queryByTestId("stAppScrollToBottomContainer")
    expect(stbContainer).not.toBeInTheDocument()
  })

  it("does not activate app autoscroll for explicit bottom placement", () => {
    const props = getProps({
      elements: appRootWithBottom([createChatInputNode("123")]),
    })

    render(<AppView {...props} />)

    expect(
      screen.queryByTestId("stAppScrollToBottomContainer")
    ).not.toBeInTheDocument()
  })

  it("activates app autoscroll for automatic bottom positioning", () => {
    const props = getProps({
      elements: appRootWithBottom([createChatInputNode("123", true)]),
    })

    render(<AppView {...props} />)

    expect(screen.getByTestId("stAppScrollToBottomContainer")).toBeVisible()
  })

  it.each([
    {
      name: "a transient node in the bottom holds a chat input",
      transient: () =>
        new TransientNode("no script run id", undefined, [
          createChatInputNode("transient-chat", true),
        ]),
    },
    {
      name: "a transient node's anchor is a chat input",
      transient: () =>
        new TransientNode(
          "no script run id",
          createChatInputNode("anchor-chat", true),
          []
        ),
    },
  ])("renders a Scroll To Bottom container when $name", ({ transient }) => {
    render(
      <AppView {...getProps({ elements: appRootWithBottom([transient()]) })} />
    )

    expect(screen.getByTestId("stAppScrollToBottomContainer")).toBeVisible()
  })

  it("does not render a Scroll To Bottom container for a transient node without chat input", () => {
    const textElement = new ElementNode(
      new Element({
        text: { body: "hello" },
      }),
      ForwardMsgMetadata.create({}),
      "no script run id",
      FAKE_SCRIPT_HASH
    )
    const transient = new TransientNode("no script run id", undefined, [
      textElement,
    ])

    render(
      <AppView {...getProps({ elements: appRootWithBottom([transient]) })} />
    )

    expect(
      screen.queryByTestId("stAppScrollToBottomContainer")
    ).not.toBeInTheDocument()
  })

  describe("navigation position rendering", () => {
    it("renders sidebar navigation when navigationPosition=SIDEBAR", () => {
      renderAppView(
        { navigationPosition: Navigation.Position.SIDEBAR },
        {
          navigationContext: {
            appPages: [
              { pageName: "page1", pageScriptHash: "hash1" },
              { pageName: "page2", pageScriptHash: "hash2" },
            ],
          },
        }
      )

      expect(screen.queryByTestId("stSidebar")).toBeInTheDocument()
      expect(screen.getByText("page1")).toBeInTheDocument()
      expect(screen.getByText("page2")).toBeInTheDocument()
    })

    it("renders top navigation when navigationPosition=TOP", () => {
      renderAppView(
        { navigationPosition: Navigation.Position.TOP },
        {
          navigationContext: {
            appPages: [
              { pageName: "page1", pageScriptHash: "hash1" },
              { pageName: "page2", pageScriptHash: "hash2" },
            ],
          },
        }
      )

      // Check that nav is in the header area
      const header = screen.getByTestId("stHeader")
      expect(header).toBeInTheDocument()

      // Navigation should be rendered in the header
      // Elements might be hidden in overflow menu, so just verify the navigation container exists
      const toolbar = screen.getByTestId("stToolbar")
      expect(toolbar).toBeInTheDocument()

      // No sidebar should be present
      expect(screen.queryByTestId("stSidebar")).not.toBeInTheDocument()
    })

    it("renders neither sidebar nor top nav when navigationPosition=HIDDEN", () => {
      render(
        <AppView
          {...getProps({ navigationPosition: Navigation.Position.HIDDEN })}
        />
      )

      expect(screen.queryByTestId("stSidebar")).not.toBeInTheDocument()
      expect(screen.queryByText("page1")).not.toBeInTheDocument()
      expect(screen.queryByText("page2")).not.toBeInTheDocument()
    })

    it("does not render top nav with single page when navigationPosition=TOP", () => {
      render(
        <AppView
          {...getProps({ navigationPosition: Navigation.Position.TOP })}
        />
      )

      expect(screen.queryByText("page1")).not.toBeInTheDocument()
      expect(screen.queryByTestId("stSidebar")).not.toBeInTheDocument()
    })

    it("renders top nav when there is one section with multiple pages", () => {
      const appPages = [
        {
          pageName: "page1",
          pageScriptHash: "hash1",
          sectionHeader: "Section 1",
        },
        {
          pageName: "page2",
          pageScriptHash: "hash2",
          sectionHeader: "Section 1",
        },
      ]

      // Verify the business logic: navigation should be shown when there's one section with multiple pages
      expect(shouldShowNavigation(appPages)).toBe(true)
    })

    it("does not render top nav when there is one section with one page", () => {
      const appPages = [
        {
          pageName: "page1",
          pageScriptHash: "hash1",
          sectionHeader: "Section 1",
        },
      ]

      // Verify the business logic: navigation should not be shown when there's only one page
      expect(shouldShowNavigation(appPages)).toBe(false)
    })
  })

  describe("header transparency and padding logic", () => {
    it("header has transparent background when no content is shown", () => {
      // Minimal setup with no logo, no sidebar, no navigation, no toolbar
      render(
        <AppView
          {...getProps({
            navigationPosition: Navigation.Position.SIDEBAR,
          })}
        />
      )

      const header = screen.getByTestId("stHeader")
      // The Header component should be rendered with isTransparentBackground=true
      // when no content is shown
      expect(header).toBeInTheDocument()
      expect(header).toHaveStyle("background-color: rgba(0, 0, 0, 0)")
    })

    it("header has solid background when logo is shown", () => {
      const logo = LogoProto.create({
        image: "https://example.com/logo.png",
      })

      renderAppView({}, { sidebarConfigContext: { appLogo: logo } })

      const header = screen.getByTestId("stHeader")
      expect(header).toBeInTheDocument()
      // Logo should be visible in header when sidebar is collapsed
      expect(screen.getByTestId("stHeaderLogo")).toBeInTheDocument()
    })

    it("header has solid background when navigation is shown", () => {
      renderAppView(
        { navigationPosition: Navigation.Position.TOP },
        {
          navigationContext: {
            appPages: [
              { pageName: "page1", pageScriptHash: "hash1" },
              { pageName: "page2", pageScriptHash: "hash2" },
            ],
          },
        }
      )

      const header = screen.getByTestId("stHeader")
      expect(header).toBeInTheDocument()
      expect(header).not.toHaveStyle({ backgroundColor: "transparent" })
      // Navigation should be present in the header — top nav section trigger is rendered
      expect(screen.getByTestId("stTopNavSection")).toBeInTheDocument()
    })

    it("header shows logo and sidebar button in embed mode", () => {
      const logo = LogoProto.create({
        image: "https://example.com/logo.png",
      })

      const sidebarElement = new ElementNode(
        makeElementWithInfoText("sidebar!"),
        ForwardMsgMetadata.create({}),
        "no script run id",
        FAKE_SCRIPT_HASH
      )

      const sidebar = new BlockNode(
        FAKE_SCRIPT_HASH,
        [sidebarElement],
        new BlockProto({ allowEmpty: true })
      )

      const empty = new BlockNode(
        FAKE_SCRIPT_HASH,
        [],
        new BlockProto({ allowEmpty: true })
      )

      const props = getProps({
        elements: new AppRoot(
          FAKE_SCRIPT_HASH,
          new BlockNode(FAKE_SCRIPT_HASH, [empty, sidebar, empty, empty])
        ),
        embedded: true,
      })

      // Mock embed mode (showToolbar = false)
      renderAppView(
        { ...props, showToolbar: false },
        {
          sidebarConfigContext: {
            initialSidebarState: PageConfig.SidebarState.COLLAPSED, // Ensure sidebar starts collapsed
            appLogo: logo,
          },
        }
      )

      // Header should be visible
      expect(screen.getByTestId("stHeader")).toBeInTheDocument()

      // Logo should be visible (when sidebar is collapsed)
      expect(screen.getByTestId("stHeaderLogo")).toBeInTheDocument()

      // Expand sidebar button should be visible
      expect(screen.getByTestId("stExpandSidebarButton")).toBeInTheDocument()
    })

    it("header shows navigation in embed mode with top nav", () => {
      // Mock embed mode (showToolbar = false) and multiple pages
      renderAppView(
        {
          navigationPosition: Navigation.Position.TOP,
          embedded: true,
          showToolbar: false,
        },
        {
          navigationContext: {
            appPages: [
              { pageName: "page1", pageScriptHash: "hash1" },
              { pageName: "page2", pageScriptHash: "hash2" },
            ],
          },
        }
      )

      // Header should be visible
      expect(screen.getByTestId("stHeader")).toBeInTheDocument()

      // Navigation should still be shown in embed mode — top nav section trigger is rendered
      expect(screen.getByTestId("stTopNavSection")).toBeInTheDocument()
    })

    it("header does NOT show toolbar actions in embed mode without show_toolbar", () => {
      render(
        <AppView
          {...getProps({
            embedded: true,
            showToolbar: false,
            topRightContent: <div data-testid="toolbar-actions">Toolbar</div>,
          })}
        />
      )

      // Header should be visible
      expect(screen.getByTestId("stHeader")).toBeInTheDocument()

      // Toolbar actions should NOT be visible
      expect(screen.queryByTestId("toolbar-actions")).not.toBeInTheDocument()
    })

    it("header shows toolbar actions in embed mode WITH show_toolbar", () => {
      render(
        <AppView
          {...getProps({
            embedded: true,
            showToolbar: true,
            topRightContent: <div data-testid="toolbar-actions">Toolbar</div>,
          })}
        />
      )

      // Header should be visible
      expect(screen.getByTestId("stHeader")).toBeInTheDocument()

      // Toolbar actions SHOULD be visible
      expect(screen.getByTestId("toolbar-actions")).toBeInTheDocument()
    })
  })

  describe("sidebar flicker prevention", () => {
    it("responds to initialSidebarState changes from AUTO to COLLAPSED", () => {
      const sidebarElement = new ElementNode(
        makeElementWithInfoText("sidebar content"),
        ForwardMsgMetadata.create({}),
        "no script run id",
        FAKE_SCRIPT_HASH
      )

      const sidebar = new BlockNode(
        FAKE_SCRIPT_HASH,
        [sidebarElement],
        new BlockProto({ allowEmpty: true })
      )

      const empty = new BlockNode(
        FAKE_SCRIPT_HASH,
        [],
        new BlockProto({ allowEmpty: true })
      )

      const props = getProps({
        elements: new AppRoot(
          FAKE_SCRIPT_HASH,
          new BlockNode(FAKE_SCRIPT_HASH, [empty, sidebar, empty, empty])
        ),
      })

      // Mock the context with AUTO state
      // Use renderWithContexts to get the rerender with ability to update context values
      const { rerenderWithContexts } = renderWithContexts(
        <AppView {...props} />,
        {
          sidebarConfigContext: {
            initialSidebarState: PageConfig.SidebarState.AUTO,
          },
          themeContext: {
            activeTheme: mockTheme,
            setTheme: vi.fn(),
            availableThemes: [],
          },
        }
      )

      // Sidebar should be rendered and expanded when initialSidebarState is AUTO
      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toBeInTheDocument()
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "false")

      // Now simulate receiving page config with collapsed state
      rerenderWithContexts(<AppView {...props} />, {
        sidebarConfigContext: {
          initialSidebarState: PageConfig.SidebarState.COLLAPSED,
        },
      })

      // Now sidebar should be rendered but collapsed
      const sidebarAfterConfig = screen.getByTestId("stSidebar")
      expect(sidebarAfterConfig).toBeInTheDocument()
      expect(sidebarAfterConfig).toHaveAttribute("data-collapsed", "true")
    })

    it("renders sidebar immediately when initialSidebarState is COLLAPSED", () => {
      const sidebarElement = new ElementNode(
        makeElementWithInfoText("sidebar content"),
        ForwardMsgMetadata.create({}),
        "no script run id",
        FAKE_SCRIPT_HASH
      )

      const sidebar = new BlockNode(
        FAKE_SCRIPT_HASH,
        [sidebarElement],
        new BlockProto({ allowEmpty: true })
      )

      const empty = new BlockNode(
        FAKE_SCRIPT_HASH,
        [],
        new BlockProto({ allowEmpty: true })
      )

      const props = getProps({
        elements: new AppRoot(
          FAKE_SCRIPT_HASH,
          new BlockNode(FAKE_SCRIPT_HASH, [empty, sidebar, empty, empty])
        ),
      })

      renderAppView(props, {
        sidebarConfigContext: {
          initialSidebarState: PageConfig.SidebarState.COLLAPSED,
        },
      })

      // Sidebar should be rendered immediately when state is known
      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toBeInTheDocument()
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "true")
    })

    it("renders sidebar immediately when initialSidebarState is EXPANDED", () => {
      const sidebarElement = new ElementNode(
        makeElementWithInfoText("sidebar content"),
        ForwardMsgMetadata.create({}),
        "no script run id",
        FAKE_SCRIPT_HASH
      )

      const sidebar = new BlockNode(
        FAKE_SCRIPT_HASH,
        [sidebarElement],
        new BlockProto({ allowEmpty: true })
      )

      const empty = new BlockNode(
        FAKE_SCRIPT_HASH,
        [],
        new BlockProto({ allowEmpty: true })
      )

      const props = getProps({
        elements: new AppRoot(
          FAKE_SCRIPT_HASH,
          new BlockNode(FAKE_SCRIPT_HASH, [empty, sidebar, empty, empty])
        ),
      })

      renderAppView(props, {
        sidebarConfigContext: {
          initialSidebarState: PageConfig.SidebarState.EXPANDED,
        },
      })

      // Sidebar should be rendered immediately when state is known
      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toBeInTheDocument()
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "false")
    })

    it("shows sidebar when multiple pages exist even with AUTO state", () => {
      renderAppView(
        { navigationPosition: Navigation.Position.SIDEBAR },
        {
          sidebarConfigContext: {
            initialSidebarState: PageConfig.SidebarState.AUTO,
          },
          navigationContext: {
            appPages: [
              { pageName: "page1", pageScriptHash: "hash1" },
              { pageName: "page2", pageScriptHash: "hash2" },
            ],
          },
        }
      )

      // Sidebar should be rendered and expanded initially
      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toBeInTheDocument()
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "false")
    })

    it("sidebar shows after first script run when no page config is set", () => {
      const sidebarElement = new ElementNode(
        makeElementWithInfoText("sidebar content"),
        ForwardMsgMetadata.create({}),
        "no script run id",
        FAKE_SCRIPT_HASH
      )

      const sidebar = new BlockNode(
        FAKE_SCRIPT_HASH,
        [sidebarElement],
        new BlockProto({ allowEmpty: true })
      )

      const empty = new BlockNode(
        FAKE_SCRIPT_HASH,
        [],
        new BlockProto({ allowEmpty: true })
      )

      const props = getProps({
        elements: new AppRoot(
          FAKE_SCRIPT_HASH,
          new BlockNode(FAKE_SCRIPT_HASH, [empty, sidebar, empty, empty])
        ),
      })

      // Initially AUTO state, sidebar should be rendered and expanded
      renderAppView(props, {
        sidebarConfigContext: {
          initialSidebarState: PageConfig.SidebarState.AUTO,
        },
      })
      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toBeInTheDocument()
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "false")

      // Simulate script finished event without page config change
      // This tests the showSidebarOverride logic would apply
      // (In the real app, this would be handled by scriptFinishedHandler)

      // Since we can't easily trigger the script finished handler in the test,
      // we'll verify the initial behavior is correct (no sidebar with AUTO)
      // The actual fix will ensure sidebar shows after script finishes
    })
  })

  describe("sidebar with hidden navigation while a run replaces its content", () => {
    const elementsWithSidebarContent = (): AppRoot =>
      new AppRoot(
        FAKE_SCRIPT_HASH,
        new BlockNode(FAKE_SCRIPT_HASH, [
          createAllowEmptyBlock(),
          createAllowEmptyBlock([
            new ElementNode(
              makeElementWithInfoText("sidebar content"),
              ForwardMsgMetadata.create({}),
              "no script run id",
              FAKE_SCRIPT_HASH
            ),
          ]),
          createAllowEmptyBlock(),
          createAllowEmptyBlock(),
        ])
      )

    /** Runs every script-finished handler that AppView has not removed. */
    const finishScript = (props: AppViewProps): void => {
      const registrations = new Map<() => void, number>()
      const tally = (calls: [() => void][], delta: number): void => {
        calls.forEach(([handler]) => {
          registrations.set(handler, (registrations.get(handler) ?? 0) + delta)
        })
      }
      tally(vi.mocked(props.addScriptFinishedHandler).mock.calls, 1)
      tally(vi.mocked(props.removeScriptFinishedHandler).mock.calls, -1)
      const activeHandlers = Array.from(registrations)
        .filter(([, count]) => count > 0)
        .map(([handler]) => handler)
      if (activeHandlers.length === 0) {
        throw new Error("AppView did not register a script-finished handler")
      }
      act(() => {
        activeHandlers.forEach(handler => handler())
      })
    }

    it("keeps the emptied sidebar until the script finishes, then removes it", () => {
      const props = getProps({ elements: elementsWithSidebarContent() })
      const { rerenderWithContexts } = renderAppView(props, {
        sidebarConfigContext: { hideSidebarNav: true },
      })
      expect(screen.getByTestId("stSidebar")).toBeVisible()

      rerenderWithContexts(
        <AppView {...props} elements={AppRoot.empty(FAKE_SCRIPT_HASH, true)} />
      )
      expect(screen.getByTestId("stSidebar")).toBeVisible()
      expect(screen.queryByText("sidebar content")).not.toBeInTheDocument()

      finishScript(props)
      expect(screen.queryByTestId("stSidebar")).not.toBeInTheDocument()
    })
  })

  describe("sidebar toggle state persistence", () => {
    let elementsWithSidebar: AppRoot

    beforeEach(() => {
      window.localStorage.clear()

      const sidebarElement = new ElementNode(
        makeElementWithInfoText("sidebar content"),
        ForwardMsgMetadata.create({}),
        "no script run id",
        FAKE_SCRIPT_HASH
      )

      const sidebar = new BlockNode(
        FAKE_SCRIPT_HASH,
        [sidebarElement],
        new BlockProto({ allowEmpty: true })
      )

      const main = new BlockNode(
        FAKE_SCRIPT_HASH,
        [],
        new BlockProto({ allowEmpty: true })
      )
      const event = new BlockNode(
        FAKE_SCRIPT_HASH,
        [],
        new BlockProto({ allowEmpty: true })
      )
      const bottom = new BlockNode(
        FAKE_SCRIPT_HASH,
        [],
        new BlockProto({ allowEmpty: true })
      )

      elementsWithSidebar = new AppRoot(
        FAKE_SCRIPT_HASH,
        new BlockNode(FAKE_SCRIPT_HASH, [main, sidebar, event, bottom])
      )
    })

    afterEach(() => {
      vi.restoreAllMocks()
      window.localStorage.clear()
    })

    const renderAppViewWithSidebar = (
      initialSidebarState: PageConfig.SidebarState
    ): ReturnType<typeof renderWithContexts> => {
      return renderAppView(
        { elements: elementsWithSidebar },
        {
          sidebarConfigContext: {
            initialSidebarState,
          },
        }
      )
    }

    it("uses initial sidebar config when no localStorage value exists", () => {
      expect(window.localStorage.getItem("stSidebarCollapsed-")).toBeNull()

      renderAppViewWithSidebar(PageConfig.SidebarState.EXPANDED)

      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "false")
    })

    it("uses initial sidebar config for collapsed state when no localStorage value exists", () => {
      expect(window.localStorage.getItem("stSidebarCollapsed-")).toBeNull()

      renderAppViewWithSidebar(PageConfig.SidebarState.COLLAPSED)

      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "true")
    })

    it("restores collapsed state from localStorage on initial load", () => {
      window.localStorage.setItem("stSidebarCollapsed-", "true")

      renderAppViewWithSidebar(PageConfig.SidebarState.EXPANDED)

      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "true")
    })

    it("restores expanded state from localStorage on initial load", () => {
      window.localStorage.setItem("stSidebarCollapsed-", "false")

      renderAppViewWithSidebar(PageConfig.SidebarState.COLLAPSED)

      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "false")
    })

    it("handles invalid localStorage values gracefully", () => {
      window.localStorage.setItem("stSidebarCollapsed-", "invalid")

      renderAppViewWithSidebar(PageConfig.SidebarState.EXPANDED)

      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "false")
    })

    it("ignores a stale collapsed localStorage value when sidebar is locked", () => {
      // Simulate a user who previously collapsed the sidebar, then the app
      // switched to locked state — the sidebar must open regardless.
      window.localStorage.setItem("stSidebarCollapsed-", "true")

      renderAppViewWithSidebar(PageConfig.SidebarState.LOCKED)

      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "false")
    })

    it("renders locked sidebar open at desktop viewport width", () => {
      // Default test viewport is 1024px (desktop). LOCKED keeps sidebar open
      // and hides the collapse button. On mobile it degrades — see utils.test.ts.
      renderAppView(
        { elements: elementsWithSidebar },
        {
          sidebarConfigContext: {
            initialSidebarState: PageConfig.SidebarState.LOCKED,
          },
        }
      )

      const sidebarDOMElement = screen.getByTestId("stSidebar")
      expect(sidebarDOMElement).toHaveAttribute("data-collapsed", "false")
      // Collapse button must not exist in the DOM for a locked desktop sidebar
      expect(
        screen.queryByTestId("stSidebarCollapseButton")
      ).not.toBeInTheDocument()
    })

    it("persists sidebar collapsed state when the user toggles the sidebar", async () => {
      const user = userEvent.setup()
      renderAppViewWithSidebar(PageConfig.SidebarState.EXPANDED)

      await user.hover(screen.getByTestId("stSidebarHeader"))
      await user.click(
        within(screen.getByTestId("stSidebarCollapseButton")).getByRole(
          "button"
        )
      )

      expect(screen.getByTestId("stSidebar")).toHaveAttribute(
        "data-collapsed",
        "true"
      )
      expect(window.localStorage.getItem("stSidebarCollapsed-")).toBe("true")

      await user.click(screen.getByTestId("stExpandSidebarButton"))

      expect(screen.getByTestId("stSidebar")).toHaveAttribute(
        "data-collapsed",
        "false"
      )
      expect(window.localStorage.getItem("stSidebarCollapsed-")).toBe("false")
    })

    it("moves focus to the expand button after collapsing with the collapse button", async () => {
      const user = userEvent.setup()
      renderAppViewWithSidebar(PageConfig.SidebarState.EXPANDED)

      // Reach the collapse button with the keyboard, then activate it.
      await user.tab()
      await user.tab()
      expect(
        screen.getByRole("button", { name: "Collapse sidebar" })
      ).toHaveFocus()
      await user.keyboard("{Enter}")

      expect(screen.getByTestId("stSidebar")).toHaveAttribute(
        "data-collapsed",
        "true"
      )
      expect(
        screen.getByRole("button", { name: "Expand sidebar" })
      ).toHaveFocus()
    })

    it("moves focus into the sidebar after expanding with the expand button", async () => {
      const user = userEvent.setup()
      renderAppViewWithSidebar(PageConfig.SidebarState.COLLAPSED)

      await user.click(screen.getByRole("button", { name: "Expand sidebar" }))

      expect(screen.getByTestId("stSidebar")).toHaveAttribute(
        "data-collapsed",
        "false"
      )
      expect(
        screen.getByRole("button", { name: "Collapse sidebar" })
      ).toHaveFocus()
    })

    describe("with an overlay sidebar", () => {
      const setWindowWidth = (width: number): void => {
        act(() => {
          Object.defineProperty(window, "innerWidth", {
            value: width,
            writable: true,
            configurable: true,
          })
          window.dispatchEvent(new Event("resize"))
        })
      }

      beforeEach(() => {
        setWindowWidth(500)
      })

      afterEach(() => {
        // Restore the default test viewport width.
        setWindowWidth(1024)
      })

      it("makes the page inert and closes on Escape, returning focus to the expand button", async () => {
        const user = userEvent.setup()
        renderAppViewWithSidebar(PageConfig.SidebarState.COLLAPSED)
        expect(screen.getByTestId("stMain").hasAttribute("inert")).toBe(false)

        await user.click(
          screen.getByRole("button", { name: "Expand sidebar" })
        )

        expect(
          screen.getByRole("button", { name: "Collapse sidebar" })
        ).toHaveFocus()
        expect(screen.getByTestId("stMain").hasAttribute("inert")).toBe(true)
        expect(screen.getByTestId("stHeader").hasAttribute("inert")).toBe(true)
        // The skip link would target the inert main area, so it isn't rendered.
        expect(screen.queryByTestId("stSkipToContent")).not.toBeInTheDocument()

        await user.keyboard("{Escape}")

        expect(screen.getByTestId("stSidebar")).toHaveAttribute(
          "data-collapsed",
          "true"
        )
        expect(
          screen.getByRole("button", { name: "Expand sidebar" })
        ).toHaveFocus()
        expect(screen.getByTestId("stMain").hasAttribute("inert")).toBe(false)
        expect(screen.getByTestId("stHeader").hasAttribute("inert")).toBe(
          false
        )
        expect(screen.getByTestId("stSkipToContent")).toBeVisible()
      })

      it("makes the scroll-to-bottom main container inert in apps with a pinned chat input", async () => {
        const user = userEvent.setup()
        const bottomWithChatInput = new BlockNode(
          FAKE_SCRIPT_HASH,
          [createChatInputNode("chat", true)],
          new BlockProto({ allowEmpty: true })
        )
        const elements = new AppRoot(
          FAKE_SCRIPT_HASH,
          new BlockNode(FAKE_SCRIPT_HASH, [
            elementsWithSidebar.main,
            elementsWithSidebar.sidebar,
            elementsWithSidebar.event,
            bottomWithChatInput,
          ])
        )
        renderAppView(
          { elements },
          {
            sidebarConfigContext: {
              initialSidebarState: PageConfig.SidebarState.COLLAPSED,
            },
          }
        )
        const container = screen.getByTestId("stAppScrollToBottomContainer")
        expect(container.hasAttribute("inert")).toBe(false)

        await user.click(
          screen.getByRole("button", { name: "Expand sidebar" })
        )

        expect(container.hasAttribute("inert")).toBe(true)
      })
    })

    it("does not move focus to the expand button when the sidebar collapses on its own", () => {
      renderAppViewWithSidebar(PageConfig.SidebarState.EXPANDED)

      // Narrowing the window auto-collapses the sidebar without the user
      // activating the collapse button.
      const setWindowWidth = (width: number): void => {
        act(() => {
          Object.defineProperty(window, "innerWidth", {
            value: width,
            writable: true,
            configurable: true,
          })
          window.dispatchEvent(new Event("resize"))
        })
      }
      setWindowWidth(500)

      try {
        expect(screen.getByTestId("stSidebar")).toHaveAttribute(
          "data-collapsed",
          "true"
        )
        expect(
          screen.getByRole("button", { name: "Expand sidebar" })
        ).not.toHaveFocus()
      } finally {
        // Restore the default test viewport width.
        setWindowWidth(1024)
      }
    })
  })
})
