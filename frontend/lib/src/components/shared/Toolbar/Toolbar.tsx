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
  createContext,
  type ReactElement,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react"

import type { EmotionIcon } from "@emotion-icons/emotion-icon"
import { Fullscreen, FullscreenExit } from "@emotion-icons/material-outlined"
import { FloatingPortal } from "@floating-ui/react"

import { isNullOrEmptyString } from "@streamlit/utils"

import { FLOATING_OVERLAY_PORTAL_ID } from "~lib/components/core/Portal/constants"
import Button, {
  BaseButtonKind,
} from "~lib/components/shared/BaseButton/BaseButton"
import Icon from "~lib/components/shared/Icon/Icon"
import StreamlitMarkdown from "~lib/components/shared/StreamlitMarkdown/StreamlitMarkdown"
import Tooltip, { Placement } from "~lib/components/shared/Tooltip/Tooltip"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import useTimeout from "~lib/hooks/useTimeout"

import {
  StyledToolbar,
  StyledToolbarWrapper,
  type StyledToolbarWrapperProps,
} from "./styled-components"

/**
 * Whether element toolbars stack vertically beside their element, to the right
 * of its edge, instead of floating above it. A container sets this where the
 * floating toolbar would cover its own header.
 */
export const ToolbarBesideContext = createContext(false)
ToolbarBesideContext.displayName = "ToolbarBesideContext"

/**
 * Compose an icon-only toolbar button's accessible name.
 * The tooltip and visible label stay as `label`. When `labelContext` is
 * non-blank, aria-label becomes `{label}: {context}`
 * (e.g. "Fullscreen: Revenue table").
 */
function toolbarActionAriaLabel(label: string, labelContext?: string): string {
  const context = labelContext?.trim()
  return isNullOrEmptyString(context) ? label : `${label}: ${context}`
}

export interface ToolbarActionProps {
  label: string
  icon?: EmotionIcon
  show_label?: boolean
  onClick: () => void
  /** Element name composed into aria-label only (not the tooltip). */
  labelContext?: string
}

export function ToolbarAction({
  label,
  show_label = false,
  icon,
  onClick,
  labelContext,
}: ToolbarActionProps): ReactElement {
  const theme = useEmotionTheme()
  const vertical = useContext(ToolbarBesideContext)

  const displayLabel = show_label ? label : ""
  return (
    <div data-testid="stElementToolbarButton">
      <Tooltip
        content={
          <StreamlitMarkdown
            source={label}
            allowHTML={false}
            style={{ fontSize: theme.fontSizes.sm }}
          />
        }
        placement={vertical ? Placement.LEFT : Placement.TOP}
        // The default tooltip delay (== how fast the tooltip is triggered) of 200ms
        // is a bit too fast for the toolbar use case. Therefore, we are setting it to 1000ms.
        onMouseEnterDelay={1000}
        closeDelay={0}
        dismissOnClick
        interactive={false}
        inline
      >
        <Button
          onClick={event => {
            onClick()
            event.stopPropagation()
          }}
          kind={BaseButtonKind.ELEMENT_TOOLBAR}
          aria-label={toolbarActionAriaLabel(label, labelContext)}
        >
          {icon && (
            <Icon
              content={icon}
              size="md"
              testid="stElementToolbarButtonIcon"
            />
          )}
          {displayLabel && <span>{displayLabel}</span>}
        </Button>
      </Tooltip>
    </div>
  )
}

export interface ToolbarProps {
  onExpand?: () => void
  onCollapse?: () => void
  isFullScreen?: boolean
  locked?: boolean
  target?: StyledToolbarWrapperProps["target"]
  disableFullscreenMode?: boolean
  /**
   * Element name composed into Fullscreen / Close fullscreen aria-labels.
   * Child ToolbarActions must pass the same prop.
   */
  labelContext?: string
}

type BesideCoords = { top: number; left: number }

/**
 * Portals a vertical toolbar to the right of its element so ancestors that
 * clip overflow (sidebar, narrow columns) cannot cut it off.
 */
function BesideToolbarPortal({
  locked,
  children,
}: {
  locked: boolean
  children: React.ReactNode
}): ReactElement {
  const theme = useEmotionTheme()
  const anchorRef = useRef<HTMLSpanElement>(null)
  const toolbarRef = useRef<HTMLDivElement>(null)
  const elementRef = useRef<HTMLElement | null>(null)
  const [coords, setCoords] = useState<BesideCoords | null>(null)
  const [hovered, setHovered] = useState(false)

  const { clear: clearClose, restart: scheduleClose } = useTimeout(
    () => setHovered(false),
    120,
    { autoStart: false }
  )

  useLayoutEffect(() => {
    const element = anchorRef.current?.parentElement ?? null
    elementRef.current = element
    if (!element) {
      return undefined
    }

    const update = (): void => {
      // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Positions the portaled toolbar
      const rect = element.getBoundingClientRect()
      const rootFontPx = Number.parseFloat(
        getComputedStyle(document.documentElement).fontSize
      )
      const gap =
        (Number.parseFloat(theme.spacing.twoXS) || 0.25) * (rootFontPx || 16)
      setCoords({ top: rect.top, left: rect.right + gap })
    }

    update()
    const observer = new ResizeObserver(update)
    observer.observe(element)
    window.addEventListener("resize", update)
    // Capture scroll from the sidebar, main view, and nested scrollers.
    window.addEventListener("scroll", update, true)
    return () => {
      observer.disconnect()
      window.removeEventListener("resize", update)
      window.removeEventListener("scroll", update, true)
    }
  }, [theme.spacing.twoXS])

  // Document mouseover crosses the portal boundary, which element-level
  // pointer events do not reliably do (same pattern as useHoverSubmenu).
  useEffect(() => {
    if (locked) {
      return undefined
    }
    const handleMouseOver = (event: MouseEvent): void => {
      const target = event.target as Element
      if (elementRef.current?.contains(target) === true) {
        clearClose()
        setHovered(true)
      } else if (toolbarRef.current?.contains(target) === true) {
        clearClose()
        setHovered(true)
      } else if (hovered) {
        scheduleClose()
      }
    }
    document.addEventListener("mouseover", handleMouseOver)
    return () => document.removeEventListener("mouseover", handleMouseOver)
  }, [locked, hovered, clearClose, scheduleClose])

  const shown = locked || hovered

  return (
    <>
      {/* Keeps the toolbar a child of StyledToolbarElementContainer for lookup. */}
      <span ref={anchorRef} data-testid="stElementToolbarAnchor" />
      {coords !== null && (
        <FloatingPortal id={FLOATING_OVERLAY_PORTAL_ID}>
          <StyledToolbarWrapper
            ref={toolbarRef}
            className="stElementToolbar"
            data-testid="stElementToolbar"
            locked={shown}
            beside
            besidePortaled
            style={{ top: coords.top, left: coords.left }}
          >
            <StyledToolbar
              vertical
              data-testid="stElementToolbarButtonContainer"
            >
              {children}
            </StyledToolbar>
          </StyledToolbarWrapper>
        </FloatingPortal>
      )}
    </>
  )
}

const Toolbar: React.FC<React.PropsWithChildren<ToolbarProps>> = ({
  onExpand,
  onCollapse,
  isFullScreen = false,
  locked = false,
  children,
  target,
  disableFullscreenMode = false,
  labelContext,
}): ReactElement => {
  const showFullscreenButton =
    onExpand !== undefined && !disableFullscreenMode && !isFullScreen
  const showCloseFullscreenButton =
    onCollapse !== undefined && !disableFullscreenMode && isFullScreen
  // Fullscreen keeps the floating bar: the element fills the viewport.
  const placedBeside = useContext(ToolbarBesideContext) && !isFullScreen

  const actions = (
    <>
      {children}
      {showFullscreenButton && (
        <ToolbarAction
          label="Fullscreen"
          icon={Fullscreen}
          onClick={() => onExpand()}
          labelContext={labelContext}
        />
      )}
      {showCloseFullscreenButton && (
        <ToolbarAction
          label="Close fullscreen"
          icon={FullscreenExit}
          onClick={() => onCollapse()}
          labelContext={labelContext}
        />
      )}
    </>
  )

  if (placedBeside) {
    return (
      <BesideToolbarPortal locked={locked || isFullScreen}>
        {actions}
      </BesideToolbarPortal>
    )
  }

  return (
    <StyledToolbarWrapper
      className="stElementToolbar"
      data-testid="stElementToolbar"
      locked={locked || isFullScreen}
      target={target}
    >
      <StyledToolbar data-testid="stElementToolbarButtonContainer">
        {actions}
      </StyledToolbar>
    </StyledToolbarWrapper>
  )
}

export default Toolbar
