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
  IsSidebarContext,
  NavigationContext,
  SidebarConfigContext,
  useEmotionTheme,
  useScrollbarGutterSize,
  useWindowDimensionsContext,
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
  /**
   * @param collapsed The new collapsed state.
   * @param shouldPersist Whether to save the state for the next visit.
   * @param shouldReturnFocus Whether to move focus to the header's expand
   *   button once the sidebar has collapsed.
   */
  onToggleCollapse: (
    collapsed: boolean,
    shouldPersist?: boolean,
    shouldReturnFocus?: boolean
  ) => void
  widgetsDisabled: boolean
}

const Sidebar: React.FC<SidebarProps> = ({
  endpoints,
  children,
  hasElements,
  isCollapsed,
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

  // The collapse button is revealed while the pointer is over the sidebar or
  // keyboard focus is inside it, so keyboard users can reach it.
  const [isSidebarHovered, setIsSidebarHovered] = useState<boolean>(false)
  const [hasKeyboardFocus, setHasKeyboardFocus] = useState<boolean>(false)
  const showSidebarCollapse = isSidebarHovered || hasKeyboardFocus

  const onMouseOver = useCallback(() => {
    setIsSidebarHovered(true)
  }, [])

  const onMouseOut = useCallback(() => {
    setIsSidebarHovered(false)
  }, [])

  const handleFocus = useCallback((event: FocusEvent<HTMLDivElement>) => {
    // Only keyboard focus reveals the button, so clicking a sidebar widget
    // doesn't leave it showing after the pointer moves away.
    setHasKeyboardFocus(event.target.matches(":focus-visible"))
  }, [])

  const handleBlur = useCallback((event: FocusEvent<HTMLDivElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget)) {
      setHasKeyboardFocus(false)
    }
  }, [])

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

  // The collapse button unmounts with the sidebar, so focus would otherwise
  // fall back to the page body.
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
      aria-label="Sidebar"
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
      // A collapsed sidebar is only moved off-screen, so `inert` keeps its
      // content out of the Tab order and the accessibility tree. Pass
      // `inert=""` rather than `true`: React 18 drops an unknown boolean prop.
      {...(isCollapsed ? { inert: "" } : {})}
    >
      <StyledSidebarContent
        data-testid="stSidebarContent"
        ref={sidebarRef}
        onMouseOver={onMouseOver}
        onMouseOut={onMouseOut}
        onFocus={handleFocus}
        onBlur={handleBlur}
        scrollbarGutterSize={scrollbarGutterSize}
      >
        <StyledSidebarHeaderContainer
          hasPageNavAbove={hasPageNavAbove}
          data-testid="stSidebarHeader"
        >
          {renderLogoContent()}
          {/* Unmount while collapsed. The sidebar stays mounted offscreen, so on
              small viewports (where this button stays visible) it would be a
              focusable duplicate of the header expand button. */}
          {(!isSidebarLocked || isMobileViewport) && !isCollapsed && (
            <StyledCollapseSidebarButton
              showSidebarCollapse={showSidebarCollapse}
              data-testid="stSidebarCollapseButton"
            >
              <BaseButton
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
