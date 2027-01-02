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

import { act, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

import {
  mockEndpoints,
  mockTheme,
  type NavigationContextProps,
  type SidebarConfigContextProps,
  type ViewStateContextProps,
} from "@streamlit/lib"
import {
  renderWithContexts,
  type RenderWithContextsOptions,
  type RenderWithContextsResult,
} from "@streamlit/lib/testing"
import { Logo, PageConfig } from "@streamlit/protobuf"

import Sidebar, { type SidebarProps } from "./Sidebar"
import { getSidebarWidthLimits } from "./utils"

const { minWidthPx, maxWidthPx, defaultWidthPx } = getSidebarWidthLimits(
  mockTheme.emotion.sizes,
  mockTheme.emotion.fontSizes.baseFontSize
)

// Mock for controlling window dimensions in tests
const mockWindowDimensions = {
  innerWidth: 1024,
  innerHeight: 768,
  fullWidth: 1000,
  fullHeight: 700,
}

vi.mock("~lib/components/shared/WindowDimensions", async () => {
  const actual = await vi.importActual(
    "~lib/components/shared/WindowDimensions"
  )
  return {
    ...actual,
    useWindowDimensionsContext: () => mockWindowDimensions,
  }
})

vi.mock("~lib/util/Hooks", async () => ({
  __esModule: true,
  ...(await vi.importActual("~lib/util/Hooks")),
  useIsOverflowing: vi.fn(),
}))

const buildMediaURL = vi.fn((url: string) => url)
const sendClientErrorToHost = vi.fn()
const mockEndpointProp = mockEndpoints({
  buildMediaURL,
  sendClientErrorToHost,
})

function renderSidebar(
  props: Partial<SidebarProps> = {},
  options?: {
    sidebarConfigContext?: Partial<
      Omit<SidebarConfigContextProps, "appRootRef">
    > & {
      appRootRef?: boolean
    }
    navigationContext?: Partial<NavigationContextProps>
    viewStateContext?: Partial<ViewStateContextProps>
  }
): RenderWithContextsResult {
  const contextOptions: RenderWithContextsOptions = {
    sidebarConfigContext: {
      appRootRef: true,
      ...options?.sidebarConfigContext,
    },
    navigationContext: options?.navigationContext,
    viewStateContext: options?.viewStateContext,
  }

  return renderWithContexts(
    <Sidebar
      endpoints={mockEndpointProp}
      hasElements
      isCollapsed={false}
      onToggleCollapse={vi.fn()}
      widgetsDisabled={false}
      {...props}
    />,
    contextOptions
  )
}

// Test data constants
const LOGO_IMAGE_URL =
  "https://global.discourse-cdn.com/business7/uploads/streamlit/original/2X/8/8cb5b6c0e1fe4e4ebfd30b769204c0d30c332fec.png"
const LOGO_ICON_URL = "https://docs.streamlit.io/logo.svg"
const EXAMPLE_LINK = "www.example.com"

const SAMPLE_PAGES = [
  { pageName: "first_page", pageScriptHash: "page_hash" },
  { pageName: "second_page", pageScriptHash: "page_hash2" },
]

const SAMPLE_PAGES_WITH_URLS = [
  {
    pageName: "first page",
    pageScriptHash: "page_hash",
    urlPathname: "first_page",
  },
  {
    pageName: "second page",
    pageScriptHash: "page_hash2",
    urlPathname: "second_page",
  },
]

describe("Sidebar Component", () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it("should render without crashing", () => {
    renderSidebar()
    expect(screen.getByTestId("stSidebar")).toBeInTheDocument()
  })

  describe("Collapse/Expand Behavior", () => {
    it.each([
      {
        state: PageConfig.SidebarState.EXPANDED,
        isCollapsed: false,
        expectedCollapsed: "false",
      },
      {
        state: PageConfig.SidebarState.COLLAPSED,
        isCollapsed: true,
        expectedCollapsed: "true",
      },
    ])(
      "should render $state correctly",
      ({ state, isCollapsed, expectedCollapsed }) => {
        renderSidebar(
          { isCollapsed },
          { sidebarConfigContext: { initialSidebarState: state } }
        )

        const sidebar = screen.getByTestId("stSidebar")
        expect(sidebar).toHaveAttribute("id", "stSidebar")
        expect(sidebar).toHaveAttribute("data-collapsed", expectedCollapsed)
        expect(sidebar).not.toHaveAttribute("aria-expanded")
      }
    )

    it("collapse button exposes expanded state and controls the sidebar", () => {
      renderSidebar(
        { isCollapsed: false },
        {
          sidebarConfigContext: {
            initialSidebarState: PageConfig.SidebarState.EXPANDED,
          },
        }
      )

      const collapseButton = within(
        screen.getByTestId("stSidebarCollapseButton")
      ).getByRole("button")
      expect(collapseButton).toHaveAttribute("aria-label", "Collapse sidebar")
      expect(collapseButton).toHaveAttribute("aria-expanded", "true")
      expect(collapseButton).toHaveAttribute("aria-controls", "stSidebar")
    })

    it("omits the collapse button when the sidebar is collapsed", () => {
      renderSidebar(
        { isCollapsed: true },
        {
          sidebarConfigContext: {
            initialSidebarState: PageConfig.SidebarState.COLLAPSED,
          },
        }
      )

      // Avoid a focusable "Collapse sidebar" beside the header expand control.
      expect(
        screen.queryByTestId("stSidebarCollapseButton")
      ).not.toBeInTheDocument()
    })

    it("requests a persisted collapse and focus handoff when Collapse sidebar is clicked", async () => {
      const mockOnToggleCollapse = vi.fn()
      const user = userEvent.setup()

      renderSidebar({
        isCollapsed: false,
        onToggleCollapse: mockOnToggleCollapse,
      })

      // Hover to show collapse button
      await user.hover(screen.getByTestId("stSidebarHeader"))

      const collapseButton = within(
        screen.getByTestId("stSidebarCollapseButton")
      ).getByRole("button", { name: "Collapse sidebar" })
      await user.click(collapseButton)

      // Asks the parent to return focus to the header's expand button.
      expect(mockOnToggleCollapse).toHaveBeenCalledExactlyOnceWith(
        true,
        true,
        true
      )
    })

    it.each([
      { isCollapsed: true, expectInert: true, expectedLabel: undefined },
      { isCollapsed: false, expectInert: false, expectedLabel: "Sidebar" },
    ])(
      "makes the sidebar content inert and drops the landmark name only when collapsed (isCollapsed=$isCollapsed)",
      ({ isCollapsed, expectInert, expectedLabel }) => {
        renderSidebar({ isCollapsed })

        // inert lives on the content, not the outer section, because React
        // Aria popups clear `inert` from the section when they close.
        const sidebar = screen.getByTestId("stSidebar")
        const content = screen.getByTestId("stSidebarContent")
        expect(sidebar).not.toHaveAttribute("inert")
        expect(content.hasAttribute("inert")).toBe(expectInert)
        expect(sidebar.getAttribute("aria-label")).toBe(expectedLabel ?? null)
      }
    )
  })

  describe("Collapse Button Visibility", () => {
    it("hides the collapse button with opacity by default", () => {
      renderSidebar({}, { navigationContext: { appPages: SAMPLE_PAGES } })

      // The hover and focus reveals are CSS (:hover, :focus-within), which jsdom
      // can't evaluate, so they're covered by the e2e tests.
      expect(screen.getByTestId("stSidebarCollapseButton")).toHaveStyle(
        "opacity: 0"
      )
    })

    it("keeps the hidden collapse button reachable by keyboard", async () => {
      const user = userEvent.setup()
      renderSidebar({}, { navigationContext: { appPages: SAMPLE_PAGES } })

      // visibility:hidden would make the button unreachable by Tab. The
      // reveal on focus is CSS (:focus-within), which jsdom can't evaluate, so
      // it's covered by the e2e test.
      expect(screen.getByTestId("stSidebarCollapseButton")).not.toHaveStyle(
        "visibility: hidden"
      )

      await user.tab()
      expect(
        screen.getByRole("button", { name: "Collapse sidebar" })
      ).toHaveFocus()
    })

    it("removes the collapse button entirely when sidebar is locked on desktop", async () => {
      const user = userEvent.setup()
      // Default viewport is 1024px (desktop) — lock is fully in effect
      renderSidebar(
        {},
        {
          sidebarConfigContext: {
            initialSidebarState: PageConfig.SidebarState.LOCKED,
          },
          navigationContext: { appPages: SAMPLE_PAGES },
        }
      )

      // Button must not be in the DOM at all — locked desktop sidebar cannot be collapsed
      expect(
        screen.queryByTestId("stSidebarCollapseButton")
      ).not.toBeInTheDocument()

      // Confirm it also stays absent after hover (no interaction can reveal it)
      await user.hover(screen.getByTestId("stSidebarHeader"))
      expect(
        screen.queryByTestId("stSidebarCollapseButton")
      ).not.toBeInTheDocument()
    })

    it("shows the collapse button on mobile even when sidebar is locked", async () => {
      // Set a mobile viewport before rendering so the WindowDimensionsProvider's
      // useLayoutEffect measures it on mount and the component renders with innerWidth=500.
      Object.defineProperty(window, "innerWidth", {
        value: 500,
        writable: true,
        configurable: true,
      })
      const user = userEvent.setup()
      renderSidebar(
        {},
        {
          sidebarConfigContext: {
            initialSidebarState: PageConfig.SidebarState.LOCKED,
          },
          navigationContext: { appPages: SAMPLE_PAGES },
        }
      )

      // Button must be present — lock degrades on mobile so users aren't trapped
      await user.hover(screen.getByTestId("stSidebarHeader"))
      expect(screen.getByTestId("stSidebarCollapseButton")).toBeInTheDocument()

      // Restore desktop viewport
      Object.defineProperty(window, "innerWidth", {
        value: 1024,
        writable: true,
        configurable: true,
      })
    })
  })

  describe("Auto-collapse on resize", () => {
    const setWindowWidth = (width: number): void => {
      Object.defineProperty(window, "innerWidth", {
        value: width,
        writable: true,
        configurable: true,
      })
    }

    afterEach(() => {
      setWindowWidth(1024)
    })

    it("collapses an expanded sidebar when the window narrows to mobile", () => {
      setWindowWidth(1024)
      const onToggleCollapse = vi.fn()
      renderSidebar({ isCollapsed: false, onToggleCollapse })
      expect(onToggleCollapse).not.toHaveBeenCalled()

      act(() => {
        setWindowWidth(500)
        window.dispatchEvent(new Event("resize"))
      })

      expect(onToggleCollapse).toHaveBeenCalledExactlyOnceWith(true, false)
    })

    it("does not collapse when the window widens", () => {
      setWindowWidth(500)
      const onToggleCollapse = vi.fn()
      renderSidebar({ isCollapsed: false, onToggleCollapse })

      act(() => {
        setWindowWidth(1024)
        window.dispatchEvent(new Event("resize"))
      })

      expect(onToggleCollapse).not.toHaveBeenCalled()
    })
  })

  describe("Sidebar Navigation", () => {
    it("renders SidebarNav component when multiple pages exist", () => {
      renderSidebar(
        {},
        { navigationContext: { appPages: SAMPLE_PAGES_WITH_URLS } }
      )

      expect(screen.getByTestId("stSidebarNav")).toBeInTheDocument()

      const sidebarAppPages = screen.getAllByRole("listitem")
      expect(sidebarAppPages).toHaveLength(2)
      expect(sidebarAppPages[0]).toHaveTextContent("first page")
      expect(sidebarAppPages[1]).toHaveTextContent("second page")
    })

    it("can hide SidebarNav with the hideSidebarNav option", () => {
      renderSidebar(
        {},
        {
          sidebarConfigContext: { hideSidebarNav: true },
          navigationContext: { appPages: SAMPLE_PAGES },
        }
      )

      expect(screen.queryByTestId("stSidebarNav")).not.toBeInTheDocument()
    })

    it.each([
      {
        description: "has no top padding if no SidebarNav is displayed",
        appPages: [{ pageName: "streamlit_app", pageScriptHash: "page_hash" }],
        expectedPadding: "0",
      },
      {
        description: "has small padding if the SidebarNav is displayed",
        appPages: SAMPLE_PAGES,
        expectedPadding: "1.5rem",
      },
    ])("$description", ({ appPages, expectedPadding }) => {
      renderSidebar({}, { navigationContext: { appPages } })

      expect(screen.getByTestId("stSidebarUserContent")).toHaveStyle(
        `padding-top: ${expectedPadding}`
      )
    })

    it("shows navigation when there is one section with multiple pages", () => {
      const appPagesWithSection = [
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
      renderSidebar(
        {},
        {
          navigationContext: {
            appPages: appPagesWithSection,
            navSections: ["Section 1"],
          },
        }
      )

      expect(screen.getByTestId("stSidebarNav")).toBeInTheDocument()
    })

    it("hides navigation when there is one section with one page", () => {
      const appPagesWithSection = [
        {
          pageName: "page1",
          pageScriptHash: "hash1",
          sectionHeader: "Section 1",
        },
      ]
      renderSidebar(
        {},
        {
          navigationContext: {
            appPages: appPagesWithSection,
            navSections: ["Section 1"],
          },
        }
      )

      expect(screen.queryByTestId("stSidebarNav")).not.toBeInTheDocument()
    })
  })

  it("applies scrollbarGutter style to sidebar content", () => {
    renderSidebar()

    const sidebarContent = screen.getByTestId("stSidebarContent")
    const styles = window.getComputedStyle(sidebarContent)

    expect(styles.scrollbarGutter).toBe("stable both-edges")
  })

  describe("Logo Rendering", () => {
    const testLogos = {
      imageOnly: Logo.create({ image: LOGO_IMAGE_URL }),
      imageWithLink: Logo.create({
        image: LOGO_IMAGE_URL,
        link: EXAMPLE_LINK,
      }),
      fullAppLogo: Logo.create({
        image: LOGO_IMAGE_URL,
        link: EXAMPLE_LINK,
        iconImage: LOGO_ICON_URL,
      }),
      logoWithSize: Logo.create({
        image: LOGO_IMAGE_URL,
        link: EXAMPLE_LINK,
        iconImage: LOGO_ICON_URL,
        size: "small",
      }),
    }

    it("renders spacer if no logo provided", () => {
      renderSidebar()

      const sidebarLogoSpacer = within(
        screen.getByTestId("stSidebar")
      ).getByTestId("stLogoSpacer")
      expect(sidebarLogoSpacer).toBeInTheDocument()
    })

    describe("Logo rendering when collapsed", () => {
      it.each([
        {
          description: "uses iconImage if provided",
          logo: testLogos.fullAppLogo,
          expectedUrl: LOGO_ICON_URL,
        },
        {
          description: "defaults to image if no iconImage",
          logo: testLogos.imageOnly,
          expectedUrl: LOGO_IMAGE_URL,
        },
      ])("$description", ({ logo, expectedUrl }) => {
        const sourceSpy = vi.spyOn(mockEndpointProp, "buildMediaURL")
        renderSidebar(
          { isCollapsed: true },
          { sidebarConfigContext: { appLogo: logo } }
        )

        const collapsedLogo = screen.getByTestId("stSidebarLogo")
        expect(collapsedLogo).toBeInTheDocument()
        expect(sourceSpy).toHaveBeenCalledWith(expectedUrl)
      })
    })

    it("renders logo's image param when sidebar expanded", () => {
      const sourceSpy = vi.spyOn(mockEndpointProp, "buildMediaURL")
      renderSidebar(
        {},
        { sidebarConfigContext: { appLogo: testLogos.fullAppLogo } }
      )

      const sidebarLogoContainer = screen.getByTestId("stSidebarHeader")
      expect(sidebarLogoContainer).toBeInTheDocument()

      const sidebarLogo = within(sidebarLogoContainer).getByTestId(
        "stSidebarLogo"
      )
      expect(sidebarLogo).toBeInTheDocument()
      expect(sourceSpy).toHaveBeenCalledWith(LOGO_IMAGE_URL)
    })

    describe("Logo properties", () => {
      it("renders logo without link when no link provided", () => {
        renderSidebar(
          {},
          { sidebarConfigContext: { appLogo: testLogos.imageOnly } }
        )

        const sidebar = screen.getByTestId("stSidebar")
        const sidebarLogo = within(sidebar).getByTestId("stSidebarLogo")

        expect(sidebarLogo).toHaveStyle({ height: "1.5rem" })
        expect(
          within(sidebar).queryByTestId("stLogoLink")
        ).not.toBeInTheDocument()
      })

      it.each([
        {
          description: "medium size",
          logo: testLogos.imageWithLink,
          expectedHeight: "1.5rem",
          expectedHref: EXAMPLE_LINK,
        },
        {
          description: "small size when specified",
          logo: testLogos.logoWithSize,
          expectedHeight: "1.25rem",
          expectedHref: EXAMPLE_LINK,
        },
      ])(
        "renders logo with link and $description",
        ({ logo, expectedHeight, expectedHref }) => {
          renderSidebar({}, { sidebarConfigContext: { appLogo: logo } })

          const sidebar = screen.getByTestId("stSidebar")
          const sidebarLogo = within(sidebar).getByTestId("stSidebarLogo")

          expect(sidebarLogo).toHaveStyle({ height: expectedHeight })

          const sidebarLogoLink = within(sidebar).getByTestId("stLogoLink")
          expect(sidebarLogoLink).toHaveAttribute("href", expectedHref)
        }
      )
    })

    it("sends an CLIENT_ERROR message when the logo source fails to load", () => {
      renderSidebar(
        {},
        { sidebarConfigContext: { appLogo: testLogos.fullAppLogo } }
      )

      const sidebarLogo = within(
        screen.getByTestId("stSidebarHeader")
      ).getByTestId("stSidebarLogo")
      expect(sidebarLogo).toBeInTheDocument()

      // Trigger the onerror event for the logo
      sidebarLogo.dispatchEvent(new Event("error"))

      expect(sendClientErrorToHost).toHaveBeenCalledWith(
        "Sidebar Logo",
        "Logo source failed to load",
        "onerror triggered",
        LOGO_IMAGE_URL
      )
    })
  })

  describe("Width Persistence", () => {
    beforeEach(() => {
      window.localStorage.clear()
    })

    it("should initialize with default width when no localStorage value exists", () => {
      renderSidebar()

      const sidebar = screen.getByTestId("stSidebar")
      expect(sidebar).toHaveStyle(`width: ${defaultWidthPx}px`)
    })

    it("should initialize with saved width when localStorage value exists", () => {
      window.localStorage.setItem("sidebarWidth", "320")

      renderSidebar()

      const sidebar = screen.getByTestId("stSidebar")
      expect(sidebar).toHaveStyle("width: 320px")
    })
  })

  describe("Width Initialization Logic", () => {
    beforeEach(() => {
      window.localStorage.clear()
    })

    describe("Priority: Cached > Initial > Default", () => {
      it.each([
        {
          description: "uses default when no cached and no initial",
          cached: null,
          initial: undefined,
          expected: `${defaultWidthPx}px`,
        },
        {
          description: "uses cached when cached exists",
          cached: "450",
          initial: undefined,
          expected: "450px",
        },
        {
          description: "uses initial when no cached",
          cached: null,
          initial: 400,
          expected: "400px",
        },
        {
          description: "uses cached over initial when both exist",
          cached: "500",
          initial: 350,
          expected: "500px",
        },
      ])("$description", ({ cached, initial, expected }) => {
        if (cached) {
          window.localStorage.setItem("sidebarWidth", cached)
        }

        renderSidebar(
          {},
          {
            sidebarConfigContext: {
              ...(initial !== undefined && { initialSidebarWidth: initial }),
            },
          }
        )

        expect(screen.getByTestId("stSidebar")).toHaveStyle(
          `width: ${expected}`
        )
      })
    })

    describe("Width Clamping", () => {
      it.each([
        {
          initial: 150,
          expected: `${minWidthPx}px`,
          description: "clamps to minimum",
        },
        {
          initial: 800,
          expected: `${maxWidthPx}px`,
          description: "clamps to maximum",
        },
        { initial: 400, expected: "400px", description: "uses value as-is" },
        {
          initial: Number.NaN,
          expected: `${defaultWidthPx}px`,
          description: "handles NaN",
        },
      ])("$description", ({ initial, expected }) => {
        renderSidebar(
          {},
          { sidebarConfigContext: { initialSidebarWidth: initial } }
        )

        expect(screen.getByTestId("stSidebar")).toHaveStyle(
          `width: ${expected}`
        )
      })
    })

    describe("Cached Width Clamping", () => {
      it.each([
        {
          cached: "1000",
          expected: `${maxWidthPx}px`,
          description: "clamps cached value exceeding maximum",
        },
        {
          cached: "100",
          expected: `${minWidthPx}px`,
          description: "clamps cached value below minimum",
        },
        {
          cached: "450",
          expected: "450px",
          description: "uses cached value within valid range",
        },
        {
          cached: String(minWidthPx),
          expected: `${minWidthPx}px`,
          description: "uses cached value at minimum boundary",
        },
        {
          cached: String(maxWidthPx),
          expected: `${maxWidthPx}px`,
          description: "uses cached value at maximum boundary",
        },
        {
          cached: "invalid",
          expected: `${defaultWidthPx}px`,
          description: "falls back to default when cached value is invalid",
        },
      ])("$description", ({ cached, expected }) => {
        window.localStorage.setItem("sidebarWidth", cached)

        renderSidebar()

        expect(screen.getByTestId("stSidebar")).toHaveStyle(
          `width: ${expected}`
        )
      })
    })
  })

  describe("Escape key", () => {
    const setWindowWidth = (width: number): void => {
      Object.defineProperty(window, "innerWidth", {
        value: width,
        writable: true,
        configurable: true,
      })
    }

    beforeEach(() => {
      // Overlay-sized viewport, set before render so the sidebar measures it on mount.
      setWindowWidth(500)
    })

    afterEach(() => {
      setWindowWidth(1024)
    })

    it("requests a persisted collapse with focus handoff when Escape is pressed", async () => {
      const user = userEvent.setup()
      const mockOnToggleCollapse = vi.fn()
      renderSidebar({
        isCollapsed: false,
        onToggleCollapse: mockOnToggleCollapse,
      })

      await user.keyboard("{Escape}")

      expect(mockOnToggleCollapse).toHaveBeenCalledExactlyOnceWith(
        true,
        true,
        true
      )
    })

    it("does not collapse when Escape's default was prevented", () => {
      const mockOnToggleCollapse = vi.fn()
      renderSidebar({
        isCollapsed: false,
        onToggleCollapse: mockOnToggleCollapse,
      })

      const event = new KeyboardEvent("keydown", {
        key: "Escape",
        cancelable: true,
        bubbles: true,
      })
      event.preventDefault()
      document.dispatchEvent(event)

      expect(mockOnToggleCollapse).not.toHaveBeenCalled()
    })

    it("ignores Escape while an st.dialog is open", async () => {
      const user = userEvent.setup()
      const mockOnToggleCollapse = vi.fn()
      renderSidebar({
        isCollapsed: false,
        onToggleCollapse: mockOnToggleCollapse,
      })
      // A non-dismissible dialog lets Escape through without preventing it.
      const dialog = document.createElement("div")
      dialog.setAttribute("data-st-user-dialog", "true")
      document.body.appendChild(dialog)

      try {
        await user.keyboard("{Escape}")

        expect(mockOnToggleCollapse).not.toHaveBeenCalled()
      } finally {
        dialog.remove()
      }
    })

    it("ignores Escape while an element is fullscreen", async () => {
      const user = userEvent.setup()
      const mockOnToggleCollapse = vi.fn()
      renderSidebar(
        { isCollapsed: false, onToggleCollapse: mockOnToggleCollapse },
        { viewStateContext: { isFullScreen: true } }
      )

      await user.keyboard("{Escape}")

      expect(mockOnToggleCollapse).not.toHaveBeenCalled()
    })

    it("ignores Escape that cancels an IME composition", () => {
      const mockOnToggleCollapse = vi.fn()
      renderSidebar({
        isCollapsed: false,
        onToggleCollapse: mockOnToggleCollapse,
      })

      document.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Escape",
          isComposing: true,
          bubbles: true,
        })
      )

      expect(mockOnToggleCollapse).not.toHaveBeenCalled()
    })

    it("does not collapse sidebar on Escape when it is already collapsed", async () => {
      const user = userEvent.setup()
      const mockOnToggleCollapse = vi.fn()
      renderSidebar({
        isCollapsed: true,
        onToggleCollapse: mockOnToggleCollapse,
      })

      await user.keyboard("{Escape}")

      expect(mockOnToggleCollapse).not.toHaveBeenCalled()
    })

    it("does not collapse sidebar on Escape on desktop viewport", async () => {
      const user = userEvent.setup()
      setWindowWidth(1024)
      const mockOnToggleCollapse = vi.fn()
      renderSidebar({
        isCollapsed: false,
        onToggleCollapse: mockOnToggleCollapse,
      })

      await user.keyboard("{Escape}")

      expect(mockOnToggleCollapse).not.toHaveBeenCalled()
    })
  })

  describe("Click Outside Behavior on Mobile", () => {
    beforeEach(() => {
      // Set mobile viewport (less than theme.breakpoints.md which is typically 768px)
      mockWindowDimensions.innerWidth = 500
    })

    afterEach(() => {
      // Clean up any elements appended to body
      document
        .querySelectorAll("[data-testid='mock-portal']")
        .forEach(el => el.remove())
      // Restore desktop viewport
      mockWindowDimensions.innerWidth = 1024
    })

    it("does not collapse sidebar when clicking outside on desktop viewport", async () => {
      const user = userEvent.setup()
      // Temporarily set to desktop viewport
      mockWindowDimensions.innerWidth = 1024

      const mockOnToggleCollapse = vi.fn()

      renderSidebar({
        isCollapsed: false,
        onToggleCollapse: mockOnToggleCollapse,
      })

      // Click on main app area - should NOT collapse on desktop
      const mainApp = screen.getByTestId("stApp")
      await user.pointer({ target: mainApp, keys: "[MouseLeft]" })

      expect(mockOnToggleCollapse).not.toHaveBeenCalled()
    })

    it("does not collapse sidebar when clicking inside sidebar", async () => {
      const user = userEvent.setup()
      const mockOnToggleCollapse = vi.fn()

      renderSidebar({
        isCollapsed: false,
        onToggleCollapse: mockOnToggleCollapse,
      })

      // Click inside sidebar
      await user.pointer({
        target: screen.getByTestId("stSidebarContent"),
        keys: "[MouseLeft]",
      })

      expect(mockOnToggleCollapse).not.toHaveBeenCalled()
    })

    // Note: The positive case (sidebar DOES collapse when clicking outside sidebar but
    // inside main app on mobile) is tested via e2e tests in e2e_playwright/st_sidebar_test.py.
    // The unit test mock for window dimensions doesn't correctly override the provider in
    // renderWithContexts. The critical behavior (NOT collapsing on portaled elements like
    // dropdowns) is validated by the negative tests below.

    it("does not collapse sidebar when clicking outside the main app container (portaled elements)", async () => {
      const user = userEvent.setup()
      const mockOnToggleCollapse = vi.fn()

      renderSidebar({
        isCollapsed: false,
        onToggleCollapse: mockOnToggleCollapse,
      })

      // Create an element outside the main app container (simulating a portal)
      const portalElement = document.createElement("div")
      portalElement.setAttribute("data-testid", "mock-portal")
      document.body.appendChild(portalElement)

      // Click on element outside the main app container - should NOT collapse
      await user.pointer({ target: portalElement, keys: "[MouseLeft]" })

      expect(mockOnToggleCollapse).not.toHaveBeenCalled()
    })

    it("does not collapse when sidebar is already collapsed", async () => {
      const user = userEvent.setup()
      const mockOnToggleCollapse = vi.fn()

      renderSidebar({
        isCollapsed: true,
        onToggleCollapse: mockOnToggleCollapse,
      })

      // Click on main app area
      const mainApp = screen.getByTestId("stApp")
      await user.pointer({ target: mainApp, keys: "[MouseLeft]" })

      expect(mockOnToggleCollapse).not.toHaveBeenCalled()
    })
  })

  describe("Resize handle", () => {
    beforeEach(() => {
      window.localStorage.clear()
    })

    it("resets to the default width on double-click and persists it", async () => {
      const user = userEvent.setup()
      window.localStorage.setItem("sidebarWidth", "450")
      renderSidebar()

      expect(screen.getByTestId("stSidebar")).toHaveStyle("width: 450px")

      await user.dblClick(screen.getByTestId("stSidebarResizeHandle"))

      expect(screen.getByTestId("stSidebar")).toHaveStyle(
        `width: ${defaultWidthPx}px`
      )
      expect(window.localStorage.getItem("sidebarWidth")).toBe(
        String(defaultWidthPx)
      )
    })

    it("resets to the configured initial width on double-click", async () => {
      const user = userEvent.setup()
      window.localStorage.setItem("sidebarWidth", "500")
      renderSidebar({}, { sidebarConfigContext: { initialSidebarWidth: 400 } })

      expect(screen.getByTestId("stSidebar")).toHaveStyle("width: 500px")

      await user.dblClick(screen.getByTestId("stSidebarResizeHandle"))

      expect(screen.getByTestId("stSidebar")).toHaveStyle("width: 400px")
      expect(window.localStorage.getItem("sidebarWidth")).toBe("400")
    })
  })
})
