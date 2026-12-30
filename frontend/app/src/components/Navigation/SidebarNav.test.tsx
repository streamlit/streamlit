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

import { screen } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"

import * as LibModule from "@streamlit/lib"
import { mockEndpoints, type NavigationContextProps } from "@streamlit/lib"
import {
  renderWithContexts,
  type RenderWithContextsOptions,
} from "@streamlit/lib/testing"
import { type AppPage, PageConfig } from "@streamlit/protobuf"

import SidebarNav, { type Props } from "./SidebarNav"

vi.mock("~lib/util/Hooks", async () => ({
  __esModule: true,
  ...(await vi.importActual("~lib/util/Hooks")),
  useIsOverflowing: vi.fn(),
}))

/**
 * Generates the main/default page for testing purposes
 */
const generateMainPage = (sectionHeaders?: string[]): AppPage.$Properties => ({
  pageScriptHash: "main_page_hash",
  pageName: "streamlit app",
  urlPathname: "streamlit_app",
  isDefault: true,
  ...(sectionHeaders && { sectionHeader: sectionHeaders[0] }),
})

/**
 * Generates the naming suffix for additional pages.
 * Maintains backward compatibility by omitting suffix for the first page when totalPages === 2
 */
const generatePageSuffix = (pageIndex: number, totalPages: number): string => {
  return pageIndex === 0 && totalPages === 2 ? "" : pageIndex.toString()
}

/**
 * Generates a section header for a page based on the provided headers array
 */
const generateSectionHeader = (
  pageIndex: number,
  sectionHeaders: string[]
): string => {
  return sectionHeaders[(pageIndex + 1) % sectionHeaders.length]
}

/**
 * Generates an additional page for testing purposes
 */
const generateAdditionalPage = (
  pageIndex: number,
  totalPages: number,
  options: {
    sectionHeaders?: string[]
    icons?: boolean
  }
): AppPage.$Properties => {
  const { sectionHeaders, icons = false } = options
  const suffix = generatePageSuffix(pageIndex, totalPages)

  return {
    pageScriptHash: `other_page_hash${suffix}`,
    pageName: `my other page${suffix}`,
    urlPathname: `my_other_page${suffix}`,
    isDefault: false,
    ...(sectionHeaders && {
      sectionHeader: generateSectionHeader(pageIndex, sectionHeaders),
    }),
    ...(icons && pageIndex === 0 ? { icon: "🐧" } : {}),
  }
}

/**
 * Generates a collection of app pages for testing purposes
 * @param totalPages - Total number of pages to generate (minimum 1)
 * @param options - Configuration options for page generation
 * @param options.sectionHeaders - Array of section headers to cycle through
 * @param options.icons - Whether to add icons to the first additional page
 */
const generateAppPages = (
  totalPages: number,
  options: {
    sectionHeaders?: string[]
    icons?: boolean
  } = {}
): AppPage.$Properties[] => {
  const { sectionHeaders } = options
  const pages: AppPage.$Properties[] = [generateMainPage(sectionHeaders)]

  // Generate additional pages (totalPages - 1)
  for (let i = 0; i < totalPages - 1; i++) {
    pages.push(generateAdditionalPage(i, totalPages, options))
  }

  return pages
}

/**
 * Generates a collection of app pages for testing purposes based on section counts.
 */
const createAppPagesForSections = (sectionPageCounts: {
  [key: string]: number
}): AppPage.$Properties[] => {
  const pages: AppPage.$Properties[] = []
  let pageIndex = 0
  Object.entries(sectionPageCounts).forEach(([sectionHeader, count]) => {
    for (let i = 0; i < count; i++) {
      const pageName = `${sectionHeader} page ${i + 1}`
      pages.push({
        pageScriptHash: `hash_${pageName.replaceAll(" ", "_")}`,
        pageName: pageName,
        urlPathname: pageName.replaceAll(" ", "_"),
        sectionHeader: sectionHeader,
        isDefault: pageIndex === 0,
      })
      pageIndex++
    }
  })
  return pages
}

const getProps = (props: Partial<Props> = {}): Props => ({
  collapseSidebar: vi.fn(),
  hasSidebarElements: false,
  endpoints: mockEndpoints(),
  widgetsDisabled: false,
  ...props,
})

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
  context: Partial<NavigationContextProps>
): NavigationContextProps {
  return {
    pageLinkBaseUrl: "",
    currentPageScriptHash: "",
    onPageChange: vi.fn(),
    navSections: [],
    appPages: generateAppPages(2),
    ...context,
  }
}

// Helper to render SidebarNav with proper context
function renderSidebarNav(
  props: Partial<Props> = {},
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

  return renderWithContexts(<SidebarNav {...getProps(props)} />, {
    sidebarConfigContext: sidebarConfigContextValues,
    navigationContext: navigationContextValues,
  })
}

describe("SidebarNav", () => {
  beforeEach(() => {
    vi.spyOn(LibModule, "isMobile").mockReturnValue(false)
  })

  afterEach(() => {
    window.localStorage.clear()
  })

  it("replaces underscores with spaces in pageName", () => {
    renderSidebarNav()

    expect(screen.getByText("streamlit app")).toBeInTheDocument()
    expect(screen.getByText("my other page")).toBeInTheDocument()
  })

  it("exposes a named navigation landmark", () => {
    renderSidebarNav()

    const nav = screen.getByRole("navigation", { name: "App pages" })
    expect(nav).toHaveAttribute("data-testid", "stSidebarNav")
  })

  it("describes each link with its page's help", () => {
    renderSidebarNav(
      {},
      {
        navigationContext: {
          appPages: [
            { ...generateMainPage(), help: "The app's start page." },
            {
              pageScriptHash: "other_page_hash",
              pageName: "Other",
              urlPathname: "other",
            },
          ],
        },
      }
    )

    expect(
      screen.getByRole("link", { name: "streamlit app" })
    ).toHaveAccessibleDescription("The app's start page.")
    expect(screen.getByRole("link", { name: "Other" })).not.toHaveAttribute(
      "aria-describedby"
    )
  })

  describe("page links", () => {
    const { location: originalLocation } = window

    beforeEach(() => {
      // Replace window.location with a mutable object that otherwise has
      // the same contents so that we can change port below.
      Object.defineProperty(window, "location", {
        value: originalLocation,
        writable: true,
        configurable: true,
      })
    })

    afterEach(() => {
      Object.defineProperty(window, "location", {
        value: originalLocation,
        writable: true,
        configurable: true,
      })
    })

    it("are added to each link", () => {
      const buildAppPageURL = vi
        .fn()
        .mockImplementation(
          (_pageLinkBaseURL: string, page: AppPage.$Properties) => {
            return `http://mock/app/page/${page.urlPathname}`
          }
        )
      renderSidebarNav({ endpoints: mockEndpoints({ buildAppPageURL }) })

      const links = screen.getAllByRole("link")
      expect(links).toHaveLength(2)

      expect(links[0]).toHaveAttribute(
        "href",
        "http://mock/app/page/streamlit_app"
      )
      expect(links[1]).toHaveAttribute(
        "href",
        "http://mock/app/page/my_other_page"
      )
    })
  })

  it("does not add separator below if there are no sidebar elements", () => {
    renderSidebarNav({ hasSidebarElements: false })
    expect(
      screen.queryByTestId("stSidebarNavSeparator")
    ).not.toBeInTheDocument()
  })

  it("adds separator below if the sidebar also has elements", () => {
    renderSidebarNav({ hasSidebarElements: true })
    expect(screen.getByTestId("stSidebarNavSeparator")).toBeInTheDocument()
  })

  it("renders View more button when there are 13 elements", () => {
    renderSidebarNav(
      { hasSidebarElements: true },
      {
        navigationContext: { appPages: generateAppPages(13) },
      }
    )

    expect(screen.getByTestId("stSidebarNavSeparator")).toBeInTheDocument()
    expect(screen.getByTestId("stSidebarNavViewButton")).toHaveTextContent(
      "View 3 more"
    )
  })

  it("does not render View less button when explicitly asked to expand", () => {
    renderSidebarNav(
      { hasSidebarElements: true },
      {
        sidebarConfigContext: { expandSidebarNav: true },
        navigationContext: { appPages: generateAppPages(13) },
      }
    )

    expect(screen.getByTestId("stSidebarNavSeparator")).toBeInTheDocument()
    expect(
      screen.queryByTestId("stSidebarNavViewButton")
    ).not.toBeInTheDocument()
  })

  it("renders View more button when there are more than 13 elements", () => {
    renderSidebarNav(
      { hasSidebarElements: true },
      {
        navigationContext: { appPages: generateAppPages(14) },
      }
    )

    expect(screen.getByTestId("stSidebarNavSeparator")).toBeInTheDocument()
    expect(screen.getByTestId("stSidebarNavViewButton")).toHaveTextContent(
      "View 4 more"
    )
  })

  it("does not render View more button when there are < 13 elements", () => {
    renderSidebarNav(
      { hasSidebarElements: true },
      {
        navigationContext: { appPages: generateAppPages(12) },
      }
    )

    expect(
      screen.queryByTestId("stSidebarNavViewButton")
    ).not.toBeInTheDocument()
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(12)
  })

  it("renders View less button when expanded", async () => {
    const user = userEvent.setup()
    renderSidebarNav(
      { hasSidebarElements: true },
      {
        navigationContext: { appPages: generateAppPages(14) },
      }
    )

    // Click on the separator to expand the nav component.
    await user.click(screen.getByTestId("stSidebarNavViewButton"))

    const viewLessButton = await screen.findByText("View less")
    expect(viewLessButton).toBeInTheDocument()
  })

  it("renders View less button when user prefers expansion", () => {
    window.localStorage.setItem("sidebarNavState", "expanded")

    renderSidebarNav(
      { hasSidebarElements: true },
      {
        navigationContext: { appPages: generateAppPages(14) },
      }
    )

    const viewLessButton = screen.getByText("View less")
    expect(viewLessButton).toBeInTheDocument()
    const navLinks = screen.getAllByTestId("stSidebarNavLink")
    expect(navLinks).toHaveLength(14)
  })

  it("is unexpanded by default, displaying 10 links when > 12 pages", () => {
    renderSidebarNav(
      { hasSidebarElements: true },
      {
        navigationContext: { appPages: generateAppPages(14) },
      }
    )

    const navLinks = screen.getAllByTestId("stSidebarNavLink")
    expect(navLinks).toHaveLength(10)
  })

  it("toggles to expanded and back when the View more/less buttons are clicked", async () => {
    const user = userEvent.setup()
    renderSidebarNav(
      { hasSidebarElements: true },
      {
        navigationContext: { appPages: generateAppPages(14) },
      }
    )

    expect(screen.getByTestId("stSidebarNavSeparator")).toBeInTheDocument()
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(10)
    // Expand the pages menu
    await user.click(screen.getByTestId("stSidebarNavViewButton"))

    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(14)
    // Collapse the pages menu
    await user.click(screen.getByTestId("stSidebarNavViewButton"))
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(10)
  })

  it("displays partial sections", async () => {
    const user = userEvent.setup()
    renderSidebarNav(
      { hasSidebarElements: true },
      {
        navigationContext: {
          appPages: generateAppPages(14, {
            sectionHeaders: ["section 1", "section 2"],
          }),
        },
      }
    )

    expect(screen.getByTestId("stSidebarNavSeparator")).toBeInTheDocument()
    // 10 links are visible, 7 from section 1 and 3 from section 2
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(10)
    expect(screen.getAllByTestId("stNavSectionHeader")).toHaveLength(2)

    // Collapse the first section
    const section1Header = screen.getAllByTestId("stNavSectionHeader")[0]
    await user.click(section1Header)

    // Now all 7 links from section 2 should be visible
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(7)

    // Expand the first section again
    await user.click(section1Header)
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(10)

    // Expand the pages menu
    await user.click(screen.getByTestId("stSidebarNavViewButton"))

    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(14)
    expect(screen.getAllByTestId("stNavSectionHeader")).toHaveLength(2)

    // Collapse the pages menu
    await user.click(screen.getByTestId("stSidebarNavViewButton"))
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(10)
    expect(screen.getAllByTestId("stNavSectionHeader")).toHaveLength(2)
  })

  it("restores section expansion state from localStorage", async () => {
    const user = userEvent.setup()
    const pageLinkBaseUrl = "test_app"
    window.localStorage.setItem(
      `stSidebarSectionsState-${pageLinkBaseUrl}`,
      JSON.stringify({ "section 1": false, "section 2": true })
    )

    renderSidebarNav(
      { hasSidebarElements: true },
      {
        navigationContext: {
          pageLinkBaseUrl,
          appPages: generateAppPages(14, {
            sectionHeaders: ["section 1", "section 2"],
          }),
        },
      }
    )

    // Section 1 should be collapsed, so only pages from section 2 are visible
    // There are 7 pages in section 2
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(7)

    // A keyboard user can reopen the section that was collapsed earlier.
    const section1Toggle = screen.getByRole("button", { name: "section 1" })
    expect(section1Toggle).toHaveAttribute("aria-expanded", "false")
    await user.tab()
    expect(section1Toggle).toHaveFocus()
    await user.keyboard("{Enter}")
    expect(section1Toggle).toHaveAttribute("aria-expanded", "true")
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(10)
  })

  it("exposes section headers as disclosure buttons that control their page list", async () => {
    const user = userEvent.setup()
    renderSidebarNav(
      {},
      {
        navigationContext: {
          appPages: createAppPagesForSections({
            "Section A": 2,
            "Section B": 1,
          }),
          navSections: ["Section A", "Section B"],
        },
      }
    )

    const toggle = screen.getByRole("button", { name: "Section A" })
    expect(toggle).toHaveAttribute("aria-expanded", "true")
    const pageList = document.getElementById(
      toggle.getAttribute("aria-controls") ?? ""
    )
    expect(pageList?.tagName).toBe("UL")
    expect(pageList).toContainElement(
      screen.getByRole("link", { name: "Section A page 1" })
    )
    expect(pageList).not.toContainElement(
      screen.getByRole("link", { name: "Section B page 1" })
    )

    await user.click(toggle)

    expect(toggle).toHaveAttribute("aria-expanded", "false")
    expect(toggle).not.toHaveAttribute("aria-controls")
    expect(
      screen.queryByRole("link", { name: "Section A page 1" })
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole("link", { name: "Section B page 1" })
    ).toBeVisible()
  })

  it.each([
    ["Enter", "{Enter}"],
    ["Space", " "],
  ])("toggles a section from the keyboard with %s", async (_name, key) => {
    const user = userEvent.setup()
    renderSidebarNav(
      {},
      {
        navigationContext: {
          appPages: createAppPagesForSections({
            "Section A": 2,
            "Section B": 1,
          }),
          navSections: ["Section A", "Section B"],
        },
      }
    )

    const toggle = screen.getByRole("button", { name: "Section A" })
    await user.tab()
    expect(toggle).toHaveFocus()

    await user.keyboard(key)
    expect(toggle).toHaveAttribute("aria-expanded", "false")
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(1)

    await user.keyboard(key)
    expect(toggle).toHaveAttribute("aria-expanded", "true")
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(3)
  })

  it("handles view more/less button visibility based on expanded sections", async () => {
    const user = userEvent.setup()

    const sectionPageCounts = {
      "Section 1": 10,
      "Section 2": 5,
      "Section 3": 5,
    }
    const appPages = createAppPagesForSections(sectionPageCounts)
    const navSections = Object.keys(sectionPageCounts)

    renderSidebarNav(
      { hasSidebarElements: true },
      {
        navigationContext: { navSections, appPages },
      }
    )

    // Initially, all sections are expanded, 20 pages total.
    // The view should be collapsed with a "View more" button.
    const viewButton = screen.getByTestId("stSidebarNavViewButton")
    expect(viewButton).toHaveTextContent("View 10 more") // 20 total - 10 shown
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(10)

    const section1Toggle = screen.getByRole("button", { name: "Section 1" })

    // Collapse Section 1 (10 pages)
    await user.click(section1Toggle)

    // Now only 10 pages are "visible" in expanded sections (S2 + S3).
    // This is below the threshold of 12, so the view more button should disappear.
    expect(
      screen.queryByTestId("stSidebarNavViewButton")
    ).not.toBeInTheDocument()
    // And all 10 pages from S2 and S3 should be visible.
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(10)

    // Expand Section 1 again
    await user.click(section1Toggle)

    // Back to 20 visible pages, so "View more" re-appears.
    const newViewButton = screen.getByTestId("stSidebarNavViewButton")
    expect(newViewButton).toHaveTextContent("View 10 more")
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(10)
  })

  it("will not display a section if no pages in it are visible", async () => {
    const user = userEvent.setup()
    // First section has 5 pages, second section has 5 pages, third section has 4 pages
    // Since 5+5 = 10, only the first two sections should be visible
    renderSidebarNav(
      { hasSidebarElements: true },
      {
        navigationContext: {
          appPages: generateAppPages(14, {
            sectionHeaders: ["section 1", "section 2", "section 3"],
          }),
        },
      }
    )

    expect(screen.getByTestId("stSidebarNavSeparator")).toBeInTheDocument()
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(10)
    expect(screen.getAllByTestId("stNavSectionHeader")).toHaveLength(2)

    // Expand the pages menu
    await user.click(screen.getByTestId("stSidebarNavViewButton"))

    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(14)
    expect(screen.getAllByTestId("stNavSectionHeader")).toHaveLength(3)
    // Collapse the pages menu
    await user.click(screen.getByTestId("stSidebarNavViewButton"))
    expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(10)
    expect(screen.getAllByTestId("stNavSectionHeader")).toHaveLength(2)
  })

  it("passes the pageScriptHash to onPageChange if a link is clicked", async () => {
    const onPageChange = vi.fn()
    const user = userEvent.setup()
    const collapseSidebar = vi.fn()
    renderSidebarNav(
      { collapseSidebar },
      {
        navigationContext: { onPageChange },
      }
    )

    const links = screen.getAllByTestId("stSidebarNavLink")
    await user.click(links[1])

    // Check the onPageChange func from props is called with the correct pageScriptHash
    expect(onPageChange).toHaveBeenCalledWith("other_page_hash")
    expect(collapseSidebar).not.toHaveBeenCalled()
  })

  it("collapses sidebar on page change when on mobile", async () => {
    const onPageChange = vi.fn()
    const user = userEvent.setup()
    vi.spyOn(LibModule, "isMobile").mockReturnValue(true)

    const collapseSidebar = vi.fn()
    renderSidebarNav(
      { collapseSidebar },
      {
        navigationContext: { onPageChange },
      }
    )

    const links = screen.getAllByTestId("stSidebarNavLink")
    await user.click(links[1])

    // Check the onPageChange func from props is called with the correct pageScriptHash
    expect(onPageChange).toHaveBeenCalledWith("other_page_hash")
    expect(collapseSidebar).toHaveBeenCalled()
  })

  it("handles default and custom page icons", () => {
    renderSidebarNav(
      {},
      {
        navigationContext: {
          appPages: generateAppPages(2, { icons: true }),
        },
      }
    )

    const links = screen.getAllByTestId("stSidebarNavLink")
    expect(links).toHaveLength(2)
    expect(links[1]).toHaveTextContent("🐧")
  })

  it("indicates the current page as active", () => {
    const appPages = generateAppPages(2)
    renderSidebarNav(
      {},
      {
        navigationContext: {
          appPages,
          currentPageScriptHash: appPages[1].pageScriptHash as string,
        },
      }
    )

    const links = screen.getAllByTestId("stSidebarNavLink")
    expect(links).toHaveLength(2)

    // isActive prop used to style background color, so check that
    expect(links[0]).toHaveStyle("background-color: rgba(0, 0, 0, 0)")
    expect(links[1]).toHaveStyle("background-color: rgba(187, 187, 165, 0.25)")
  })

  describe("custom visibleItems via sidebarNavVisibleItems", () => {
    it("shows custom number of pages when sidebarNavVisibleItems is set", () => {
      // With 14 pages and sidebarNavVisibleItems=5, should show 5 pages
      // and "View 9 more" button (collapse threshold = 5 + 2 = 7)
      renderSidebarNav(
        { hasSidebarElements: true },
        {
          sidebarConfigContext: { sidebarNavVisibleItems: 5 },
          navigationContext: { appPages: generateAppPages(14) },
        }
      )

      const navLinks = screen.getAllByTestId("stSidebarNavLink")
      expect(navLinks).toHaveLength(5)
      expect(screen.getByTestId("stSidebarNavViewButton")).toHaveTextContent(
        "View 9 more"
      )
    })

    it("does not show View more button when pages are below custom threshold", () => {
      // With 6 pages and sidebarNavVisibleItems=5, threshold is 7
      // So 6 pages should not show "View more" button
      renderSidebarNav(
        { hasSidebarElements: true },
        {
          sidebarConfigContext: { sidebarNavVisibleItems: 5 },
          navigationContext: { appPages: generateAppPages(6) },
        }
      )

      expect(
        screen.queryByTestId("stSidebarNavViewButton")
      ).not.toBeInTheDocument()
      expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(6)
    })

    it("shows View more button when pages exceed custom threshold", () => {
      // With 8 pages and sidebarNavVisibleItems=5, threshold is 7
      // So 8 pages should show "View 3 more" button
      renderSidebarNav(
        { hasSidebarElements: true },
        {
          sidebarConfigContext: { sidebarNavVisibleItems: 5 },
          navigationContext: { appPages: generateAppPages(8) },
        }
      )

      expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(5)
      expect(screen.getByTestId("stSidebarNavViewButton")).toHaveTextContent(
        "View 3 more"
      )
    })

    it("uses default behavior when sidebarNavVisibleItems is undefined", () => {
      // sidebarNavVisibleItems=undefined should use default behavior (show 10, threshold 12)
      renderSidebarNav(
        { hasSidebarElements: true },
        {
          sidebarConfigContext: { sidebarNavVisibleItems: undefined },
          navigationContext: { appPages: generateAppPages(14) },
        }
      )

      const navLinks = screen.getAllByTestId("stSidebarNavLink")
      expect(navLinks).toHaveLength(10)
      expect(screen.getByTestId("stSidebarNavViewButton")).toHaveTextContent(
        "View 4 more"
      )
    })

    it("works correctly with large visibleItems value", () => {
      // With 14 pages and sidebarNavVisibleItems=15, threshold is 17
      // So 14 pages should not show "View more" button
      renderSidebarNav(
        { hasSidebarElements: true },
        {
          sidebarConfigContext: { sidebarNavVisibleItems: 15 },
          navigationContext: { appPages: generateAppPages(14) },
        }
      )

      expect(
        screen.queryByTestId("stSidebarNavViewButton")
      ).not.toBeInTheDocument()
      expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(14)
    })
  })

  describe("hidden pages", () => {
    it("does not render hidden pages in the navigation", () => {
      const appPages: AppPage.$Properties[] = [
        {
          pageScriptHash: "visible_hash_1",
          pageName: "visible page 1",
          urlPathname: "visible_page_1",
          isDefault: true,
          isHidden: false,
        },
        {
          pageScriptHash: "hidden_hash",
          pageName: "hidden page",
          urlPathname: "hidden_page",
          isDefault: false,
          isHidden: true,
        },
        {
          pageScriptHash: "visible_hash_2",
          pageName: "visible page 2",
          urlPathname: "visible_page_2",
          isDefault: false,
          isHidden: false,
        },
      ]

      renderSidebarNav(
        {},
        {
          navigationContext: { appPages },
        }
      )

      const links = screen.getAllByTestId("stSidebarNavLink")
      expect(links).toHaveLength(2)
      expect(screen.getByText("visible page 1")).toBeVisible()
      expect(screen.getByText("visible page 2")).toBeVisible()
      expect(screen.queryByText("hidden page")).not.toBeInTheDocument()
    })

    it("navigation count reflects only visible pages", () => {
      // Create 13 total pages, but only 12 are visible (below collapse threshold)
      const appPages: AppPage.$Properties[] = Array.from(
        { length: 12 },
        (_, i) => ({
          pageScriptHash: `visible_hash_${i}`,
          pageName: `visible page ${i}`,
          urlPathname: `visible_page_${i}`,
          isDefault: i === 0,
          isHidden: false,
        })
      )
      // Add a hidden page
      appPages.push({
        pageScriptHash: "hidden_hash",
        pageName: "hidden page",
        urlPathname: "hidden_page",
        isDefault: false,
        isHidden: true,
      })

      renderSidebarNav(
        { hasSidebarElements: true },
        {
          navigationContext: { appPages },
        }
      )

      // Should not show "View more" button because only 12 visible pages
      expect(
        screen.queryByTestId("stSidebarNavViewButton")
      ).not.toBeInTheDocument()
      // All 12 visible pages should be shown
      expect(screen.getAllByTestId("stSidebarNavLink")).toHaveLength(12)
    })

    it("shows View more button based on visible page count", () => {
      // Create 14 visible pages (above collapse threshold)
      const appPages: AppPage.$Properties[] = Array.from(
        { length: 14 },
        (_, i) => ({
          pageScriptHash: `visible_hash_${i}`,
          pageName: `visible page ${i}`,
          urlPathname: `visible_page_${i}`,
          isDefault: i === 0,
          isHidden: false,
        })
      )
      // Add hidden pages that should not affect the count
      appPages.push(
        {
          pageScriptHash: "hidden_hash_1",
          pageName: "hidden page 1",
          urlPathname: "hidden_page_1",
          isDefault: false,
          isHidden: true,
        },
        {
          pageScriptHash: "hidden_hash_2",
          pageName: "hidden page 2",
          urlPathname: "hidden_page_2",
          isDefault: false,
          isHidden: true,
        }
      )

      renderSidebarNav(
        { hasSidebarElements: true },
        {
          navigationContext: { appPages },
        }
      )

      // Should show "View 4 more" (14 visible - 10 shown = 4)
      expect(screen.getByTestId("stSidebarNavViewButton")).toHaveTextContent(
        "View 4 more"
      )
    })

    it("highlights current page even when it is hidden", () => {
      const appPages: AppPage.$Properties[] = [
        {
          pageScriptHash: "visible_hash",
          pageName: "visible page",
          urlPathname: "visible_page",
          isDefault: true,
          isHidden: false,
        },
        {
          pageScriptHash: "hidden_hash",
          pageName: "hidden page",
          urlPathname: "hidden_page",
          isDefault: false,
          isHidden: true,
        },
        {
          pageScriptHash: "another_visible_hash",
          pageName: "another visible page",
          urlPathname: "another_visible_page",
          isDefault: false,
          isHidden: false,
        },
      ]

      // Current page is the hidden page - nav should still render visible pages
      renderSidebarNav(
        {},
        {
          navigationContext: {
            appPages,
            currentPageScriptHash: "hidden_hash",
          },
        }
      )

      const links = screen.getAllByTestId("stSidebarNavLink")
      expect(links).toHaveLength(2)
      // Neither visible page should be highlighted since current is hidden
      expect(links[0]).toHaveStyle("background-color: rgba(0, 0, 0, 0)")
      expect(links[1]).toHaveStyle("background-color: rgba(0, 0, 0, 0)")
    })

    it("does not render hidden pages in sections", () => {
      const appPages: AppPage.$Properties[] = [
        {
          pageScriptHash: "visible_hash_1",
          pageName: "visible page 1",
          urlPathname: "visible_page_1",
          isDefault: true,
          sectionHeader: "Section 1",
          isHidden: false,
        },
        {
          pageScriptHash: "hidden_hash",
          pageName: "hidden page",
          urlPathname: "hidden_page",
          isDefault: false,
          sectionHeader: "Section 1",
          isHidden: true,
        },
        {
          pageScriptHash: "visible_hash_2",
          pageName: "visible page 2",
          urlPathname: "visible_page_2",
          isDefault: false,
          sectionHeader: "Section 1",
          isHidden: false,
        },
      ]

      renderSidebarNav(
        {},
        {
          navigationContext: {
            appPages,
            navSections: ["Section 1"],
          },
        }
      )

      const links = screen.getAllByTestId("stSidebarNavLink")
      expect(links).toHaveLength(2)
      expect(screen.getByText("visible page 1")).toBeVisible()
      expect(screen.getByText("visible page 2")).toBeVisible()
      expect(screen.queryByText("hidden page")).not.toBeInTheDocument()
    })

    it("does not render section when all pages in section are hidden", () => {
      const appPages: AppPage.$Properties[] = [
        {
          pageScriptHash: "visible_hash_1",
          pageName: "visible page 1",
          urlPathname: "visible_page_1",
          isDefault: true,
          sectionHeader: "Visible Section",
          isHidden: false,
        },
        {
          pageScriptHash: "visible_hash_2",
          pageName: "visible page 2",
          urlPathname: "visible_page_2",
          isDefault: false,
          sectionHeader: "Visible Section",
          isHidden: false,
        },
        {
          pageScriptHash: "hidden_hash_1",
          pageName: "hidden page 1",
          urlPathname: "hidden_page_1",
          isDefault: false,
          sectionHeader: "Hidden Section",
          isHidden: true,
        },
        {
          pageScriptHash: "hidden_hash_2",
          pageName: "hidden page 2",
          urlPathname: "hidden_page_2",
          isDefault: false,
          sectionHeader: "Hidden Section",
          isHidden: true,
        },
      ]

      renderSidebarNav(
        {},
        {
          navigationContext: {
            appPages,
            navSections: ["Visible Section", "Hidden Section"],
          },
        }
      )

      // Only the visible section should have a header
      const sectionHeaders = screen.getAllByTestId("stNavSectionHeader")
      expect(sectionHeaders).toHaveLength(1)
      expect(sectionHeaders[0]).toHaveTextContent("Visible Section")
      expect(screen.queryByText("Hidden Section")).not.toBeInTheDocument()

      // Only visible pages should be rendered
      const links = screen.getAllByTestId("stSidebarNavLink")
      expect(links).toHaveLength(2)
    })
  })

  describe("section header markdown", () => {
    it("renders markdown in section headers with links disabled", () => {
      const appPages: AppPage.$Properties[] = [
        {
          pageScriptHash: "hash_1",
          pageName: "page 1",
          urlPathname: "page_1",
          isDefault: true,
          sectionHeader: "**Bold** and *italic* section",
          isHidden: false,
        },
        {
          pageScriptHash: "hash_2",
          pageName: "page 2",
          urlPathname: "page_2",
          isDefault: false,
          sectionHeader: "**Bold** and *italic* section",
          isHidden: false,
        },
      ]

      renderSidebarNav(
        {},
        {
          navigationContext: {
            appPages,
            navSections: ["**Bold** and *italic* section"],
          },
        }
      )

      const sectionHeader = screen.getByTestId("stNavSectionHeader")
      expect(sectionHeader.querySelector("strong")).toHaveTextContent("Bold")
      expect(sectionHeader.querySelector("em")).toHaveTextContent("italic")
      // Links in section headers should be disabled
      expect(
        sectionHeader.querySelector(".stMarkdown a, .stStreamlitMarkdown a")
      ).toBeNull()
    })
  })

  describe("external links", () => {
    it("does not call onPageChange when clicking an external link", async () => {
      const onPageChange = vi.fn()
      const user = userEvent.setup()
      const appPages: AppPage.$Properties[] = [
        {
          pageScriptHash: "internal_hash",
          pageName: "internal page",
          urlPathname: "internal_page",
          isDefault: true,
          isHidden: false,
        },
        {
          pageScriptHash: "external_hash",
          pageName: "external page",
          urlPathname: "external_page",
          isDefault: false,
          isHidden: false,
          externalUrl: "https://example.com",
        },
      ]

      renderSidebarNav(
        {},
        {
          navigationContext: { appPages, onPageChange },
        }
      )

      const links = screen.getAllByTestId("stSidebarNavLink")
      expect(links).toHaveLength(2)

      // Click the external link
      await user.click(links[1])

      // onPageChange should NOT be called for external links
      expect(onPageChange).not.toHaveBeenCalled()
    })

    it("collapses sidebar on mobile when clicking an external link", async () => {
      const onPageChange = vi.fn()
      const user = userEvent.setup()
      vi.spyOn(LibModule, "isMobile").mockReturnValue(true)

      const collapseSidebar = vi.fn()
      const appPages: AppPage.$Properties[] = [
        {
          pageScriptHash: "internal_hash",
          pageName: "internal page",
          urlPathname: "internal_page",
          isDefault: true,
          isHidden: false,
        },
        {
          pageScriptHash: "external_hash",
          pageName: "external page",
          urlPathname: "external_page",
          isDefault: false,
          isHidden: false,
          externalUrl: "https://example.com",
        },
      ]

      renderSidebarNav(
        { collapseSidebar },
        {
          navigationContext: { appPages, onPageChange },
        }
      )

      const links = screen.getAllByTestId("stSidebarNavLink")
      await user.click(links[1])

      // External link should NOT trigger onPageChange
      expect(onPageChange).not.toHaveBeenCalled()
      // But should collapse sidebar on mobile
      expect(collapseSidebar).toHaveBeenCalled()
    })

    it("does not render hidden external pages in the navigation", () => {
      const appPages: AppPage.$Properties[] = [
        {
          pageScriptHash: "visible_internal_hash",
          pageName: "visible internal",
          urlPathname: "visible_internal",
          isDefault: true,
          isHidden: false,
        },
        {
          pageScriptHash: "visible_external_hash",
          pageName: "visible external",
          urlPathname: "visible_external",
          isDefault: false,
          isHidden: false,
          externalUrl: "https://visible.example.com",
        },
        {
          pageScriptHash: "hidden_external_hash",
          pageName: "hidden external",
          urlPathname: "hidden_external",
          isDefault: false,
          isHidden: true,
          externalUrl: "https://hidden.example.com",
        },
      ]

      renderSidebarNav(
        {},
        {
          navigationContext: { appPages },
        }
      )

      const links = screen.getAllByTestId("stSidebarNavLink")
      expect(links).toHaveLength(2)
      expect(screen.getByText("visible internal")).toBeVisible()
      expect(screen.getByText("visible external")).toBeVisible()
      expect(screen.queryByText("hidden external")).not.toBeInTheDocument()
    })
  })
})
