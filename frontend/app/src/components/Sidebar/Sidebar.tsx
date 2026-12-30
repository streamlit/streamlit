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

import {
  type FocusEvent,
  type ReactElement,
  type Ref,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"

import {
  type NumberSize,
  Resizable,
  type ResizeCallback,
  type ResizeDirection,
} from "re-resizable"

import LogoComponent from "@streamlit/app/src/components/Logo/LogoComponent"
import SidebarNav from "@streamlit/app/src/components/Navigation/SidebarNav"
import { shouldShowNavigation } from "@streamlit/app/src/components/Navigation/utils"
import type { StreamlitEndpoints } from "@streamlit/connection"
import {
  BaseButton,
  BaseButtonKind,
  DynamicIcon,
  hasOpenUserDialog,
  IsSidebarContext,
  NavigationContext,
  SidebarConfigContext,
  useEmotionTheme,
  useScrollbarGutterSize,
  useWindowDimensionsContext,
  ViewStateContext,
} from "@streamlit/lib"
import { localStorageAvailable, notNullOrUndefined } from "@streamlit/utils"

import {
  RESIZE_HANDLE_WIDTH,
  StyledCollapseSidebarButton,
  StyledNoLogoSpacer,
  StyledResizeHandle,
  StyledSidebar,
  StyledSidebarContent,
  StyledSidebarHeaderContainer,
  StyledSidebarLogoSlot,
  StyledSidebarUserContent,
} from "./styled-components"
import {
  calculateMaxBreakpoint,
  clampSidebarWidth,
  getSidebarWidthLimits,
  SIDEBAR_ELEMENT_ID,
} from "./utils"

export interface SidebarProps {
  endpoints: StreamlitEndpoints
  children?: ReactElement
  hasElements: boolean
  isCollapsed: boolean
  /** Lets the parent move focus into the sidebar after it opens. */
  collapseButtonRef?: Ref<HTMLButtonElement>
  /**
   * @param collapsed The new collapsed state.
   * @param shouldPersist Whether to save the state for the next visit.
   * @param shouldMoveFocus Whether to focus Expand after closing or Collapse
   *   after opening.
   */
  onToggleCollapse: (
    collapsed: boolean,
    shouldPersist?: boolean,
    shouldMoveFocus?: boolean
  ) => void
  widgetsDisabled: boolean
}

const Sidebar: React.FC<SidebarProps> = ({
  endpoints,
  children,
  hasElements,
  isCollapsed,
  collapseButtonRef,
  onToggleCollapse,
  widgetsDisabled,
}): ReactElement => {
  const theme = useEmotionTheme()
  const mediumBreakpointPx = calculateMaxBreakpoint(theme.breakpoints.md)
  const sidebarWidthLimits = useMemo(
    () => getSidebarWidthLimits(theme.sizes, theme.fontSizes.baseFontSize),
    [theme.sizes, theme.fontSizes.baseFontSize]
  )
  const { innerWidth } = useWindowDimensionsContext()

  const { appPages } = useContext(NavigationContext)

  const {
    hideSidebarNav,
    appLogo,
    initialSidebarWidth,
    appRootRef,
    isSidebarLocked,
  } = useContext(SidebarConfigContext)

  const isMobileViewport = innerWidth > 0 && innerWidth <= mediumBreakpointPx

  const scrollbarGutterSize = useScrollbarGutterSize()

  const sidebarRef = useRef<HTMLDivElement>(null)

  const [sidebarWidth, setSidebarWidth] = useState<string>(() => {
    const cachedSidebarWidth = localStorageAvailable()
      ? window.localStorage.getItem("sidebarWidth")
      : undefined

    if (cachedSidebarWidth) {
      const cached = Number.parseInt(cachedSidebarWidth, 10)
      if (!Number.isNaN(cached)) {
        return clampSidebarWidth(cached, sidebarWidthLimits).toString()
      }
    }

    if (notNullOrUndefined(initialSidebarWidth)) {
      return clampSidebarWidth(
        initialSidebarWidth,
        sidebarWidthLimits
      ).toString()
    }

    return sidebarWidthLimits.defaultWidthPx.toString()
  })

  const lastInnerWidthRef = useRef(innerWidth)

  const initializeSidebarWidth = useCallback(
    (width: number): void => {
      const clampedWidth = clampSidebarWidth(width, sidebarWidthLimits)
      const newWidth = clampedWidth.toString()

      setSidebarWidth(newWidth)

      if (localStorageAvailable()) {
        window.localStorage.setItem("sidebarWidth", newWidth)
      }
    },
    [sidebarWidthLimits]
  )

  const onResizeStop = useCallback<ResizeCallback>(
    (
      _e: MouseEvent | TouchEvent,
      _direction: ResizeDirection,
      ref: HTMLElement,
      _d: NumberSize
    ) => {
      // Use the actual ref width, not the delta, to avoid stale delta values
      // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Existing usage
      const newWidth = ref.clientWidth || ref.offsetWidth
      initializeSidebarWidth(newWidth)
    },
    [initializeSidebarWidth]
  )

  // Collapsing updates the parent's state, so it can't run during render. A
  // layout effect still collapses the sidebar before paint.
  useLayoutEffect(() => {
    const previousInnerWidth = lastInnerWidthRef.current
    lastInnerWidthRef.current = innerWidth
    // Collapse the sidebar if the window was narrowed and is now mobile-sized
    if (
      innerWidth < previousInnerWidth &&
      innerWidth <= mediumBreakpointPx &&
      !isCollapsed
    ) {
      onToggleCollapse(true, false)
    }
  }, [innerWidth, mediumBreakpointPx, isCollapsed, onToggleCollapse])

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent): void => {
      const sidebarElement = sidebarRef.current
      const appRootElement = appRootRef?.current
      const target = event.target as Node | null

      if (!sidebarElement || !target) {
        return
      }

      const isInsideSidebar = sidebarElement.contains(target)
      const isInsideApp = appRootElement?.contains(target) ?? false
      const isMobileViewport = innerWidth <= mediumBreakpointPx

      // Only collapse if click is outside the sidebar but inside the main app.
      // This excludes clicks on portaled elements (dropdowns, modals, etc.)
      // since they render outside the main app container.
      const shouldCollapse =
        !isInsideSidebar && isInsideApp && isMobileViewport && !isCollapsed

      if (shouldCollapse) {
        onToggleCollapse(true)
      }
    }

    document.addEventListener("mousedown", handleClickOutside)

    return () => {
      document.removeEventListener("mousedown", handleClickOutside)
    }
  }, [
    mediumBreakpointPx,
    isCollapsed,
    onToggleCollapse,
    innerWidth,
    appRootRef,
  ])

  // AppView focuses the Collapse button on open without the browser's scroll,
  // so a sidebar scrolled before it closed could reopen with the focused button
  // off-screen. Track that the sidebar just opened so the first focus on the
  // button can bring it into view (see `handleCollapseButtonFocus`).
  const isAwaitingOpenFocusRef = useRef(false)
  useLayoutEffect(() => {
    isAwaitingOpenFocusRef.current = !isCollapsed
  }, [isCollapsed])

  // Scroll back to the top only for keyboard focus, where the focus ring must be
  // visible. A mouse open keeps the user's scroll position, and a later focus
  // event (such as the window regaining focus) doesn't reset it.
  const handleCollapseButtonFocus = useCallback(
    (event: FocusEvent<HTMLDivElement>) => {
      if (!isAwaitingOpenFocusRef.current) {
        return
      }
      isAwaitingOpenFocusRef.current = false
      if (sidebarRef.current && event.target.matches(":focus-visible")) {
        sidebarRef.current.scrollTop = 0
      }
    },
    []
  )

  // Escape closes an overlay sidebar, which covers the page like a modal
  // drawer. Skip it when something else owns the key: popups inside the sidebar
  // (selectbox, date picker, tooltip) set `defaultPrevented`, but element
  // fullscreen and a non-dismissible `st.dialog` don't, so check their state.
  // Escape that cancels an IME composition isn't meant for the sidebar either.
  const { isFullScreen } = useContext(ViewStateContext)
  const isOverlayOpen = isMobileViewport && !isCollapsed
  useEffect(() => {
    if (!isOverlayOpen || isFullScreen) {
      return
    }
    const handleKeyDown = (event: KeyboardEvent): void => {
      if (
        event.key === "Escape" &&
        !event.defaultPrevented &&
        !event.isComposing &&
        !hasOpenUserDialog()
      ) {
        onToggleCollapse(true, true, true)
      }
    }
    document.addEventListener("keydown", handleKeyDown)
    return () => {
      document.removeEventListener("keydown", handleKeyDown)
    }
  }, [isOverlayOpen, isFullScreen, onToggleCollapse])

  function resetSidebarWidth(): void {
    // Double clicking on the resize handle resets sidebar to initial width or default
    const resetWidth = notNullOrUndefined(initialSidebarWidth)
      ? clampSidebarWidth(initialSidebarWidth, sidebarWidthLimits).toString()
      : sidebarWidthLimits.defaultWidthPx.toString()
    setSidebarWidth(resetWidth)
    if (localStorageAvailable()) {
      window.localStorage.setItem("sidebarWidth", resetWidth)
    }
  }

  const toggleCollapse = useCallback(() => {
    onToggleCollapse(!isCollapsed)
  }, [isCollapsed, onToggleCollapse])

  // Hand focus to the header's expand button: the collapse button unmounts
  // on collapse, so focus would otherwise fall back to the page body.
  const handleCollapseButtonClick = useCallback(() => {
    onToggleCollapse(true, true, true)
  }, [onToggleCollapse])

  // Render logo or spacer - using shared LogoComponent
  const renderLogoContent = (): ReactElement | undefined => {
    if (!appLogo) {
      return <StyledNoLogoSpacer data-testid="stLogoSpacer" />
    }

    return (
      <StyledSidebarLogoSlot>
        <LogoComponent
          appLogo={appLogo}
          endpoints={endpoints}
          collapsed={isCollapsed}
          componentName="Sidebar Logo"
          dataTestId="stSidebarLogo"
        />
      </StyledSidebarLogoSlot>
    )
  }

  const hasPageNavAbove = shouldShowNavigation(appPages) && !hideSidebarNav

  // The tabindex is required to support scrolling by arrow keys.
  return (
    <Resizable
      className="stSidebar"
      data-testid="stSidebar"
      // Unnamed while collapsed, so the empty section isn't announced as a
      // Sidebar landmark (its content is inert, see below).
      aria-label={isCollapsed ? undefined : "Sidebar"}
      data-collapsed={isCollapsed ? "true" : "false"}
      enable={{
        top: false,
        right: true,
        bottom: false,
        left: false,
      }}
      handleStyles={{
        right: {
          width: RESIZE_HANDLE_WIDTH,
          right: "-6px",
        },
      }}
      handleComponent={{
        right: (
          <StyledResizeHandle
            data-testid="stSidebarResizeHandle"
            onDoubleClick={resetSidebarWidth}
          />
        ),
      }}
      size={{
        width: sidebarWidth,
        height: "auto",
      }}
      as={StyledSidebar}
      onResizeStop={onResizeStop}
      // Resizable's types omit these StyledSidebar props (id, isCollapsed,
      // sidebarWidth, windowInnerWidth), but it forwards extra props to the `as`
      // component. The id is the target of the collapse/expand aria-controls.
      // @ts-expect-error - Resizable types omit StyledSidebar props it still forwards
      id={SIDEBAR_ELEMENT_ID}
      isCollapsed={isCollapsed}
      sidebarWidth={sidebarWidth}
      windowInnerWidth={innerWidth}
    >
      {/* A collapsed sidebar is only moved off-screen, so `inert` keeps its
          content out of the Tab order and the accessibility tree. It goes on
          the content, not the section: React Aria popups (selectbox,
          multiselect) hide the section while open and clear `inert` from it
          on close, but leave its descendants alone. Pass `inert=""` rather
          than `true`: React 18 drops an unknown boolean prop. */}
      <StyledSidebarContent
        data-testid="stSidebarContent"
        ref={sidebarRef}
        scrollbarGutterSize={scrollbarGutterSize}
        inert={isCollapsed ? "" : undefined}
      >
        <StyledSidebarHeaderContainer
          hasPageNavAbove={hasPageNavAbove}
          data-testid="stSidebarHeader"
        >
          {renderLogoContent()}
          {/* The sidebar stays mounted when collapsed; the header renders
              Expand in place of Collapse. */}
          {(!isSidebarLocked || isMobileViewport) && !isCollapsed && (
            <StyledCollapseSidebarButton
              data-testid="stSidebarCollapseButton"
              onFocus={handleCollapseButtonFocus}
            >
              <BaseButton
                ref={collapseButtonRef}
                kind={BaseButtonKind.HEADER_NO_PADDING}
                onClick={handleCollapseButtonClick}
                aria-label="Collapse sidebar"
                aria-expanded={!isCollapsed}
                aria-controls={SIDEBAR_ELEMENT_ID}
              >
                <DynamicIcon
                  size="xl"
                  iconValue=":material/keyboard_double_arrow_left:"
                  color={theme.colors.fadedText60}
                />
              </BaseButton>
            </StyledCollapseSidebarButton>
          )}
        </StyledSidebarHeaderContainer>
        {hasPageNavAbove && (
          <SidebarNav
            endpoints={endpoints}
            collapseSidebar={toggleCollapse}
            hasSidebarElements={hasElements}
            widgetsDisabled={widgetsDisabled}
          />
        )}
        <StyledSidebarUserContent
          hasPageNavAbove={hasPageNavAbove}
          data-testid="stSidebarUserContent"
        >
          {children}
        </StyledSidebarUserContent>
      </StyledSidebarContent>
    </Resizable>
  )
}

function SidebarWithProvider(props: SidebarProps): ReactElement {
  return (
    <IsSidebarContext.Provider value={true}>
      <Sidebar {...props} />
    </IsSidebarContext.Provider>
  )
}

export default SidebarWithProvider
