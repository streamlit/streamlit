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
  type FC,
  type PropsWithChildren,
  type ReactElement,
  type ReactNode,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react"

import type { EmotionIcon } from "@emotion-icons/emotion-icon"
import { Fullscreen, FullscreenExit } from "@emotion-icons/material-outlined"
import {
  autoUpdate,
  FloatingPortal,
  hide,
  offset,
  shift,
  useFloating,
} from "@floating-ui/react"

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
import { convertRemToPx } from "~lib/theme/utils"

import {
  StyledToolbar,
  StyledToolbarWrapper,
  type StyledToolbarWrapperProps,
} from "./styled-components"

/**
 * Whether element toolbars sit beside their element instead of floating above
 * it. `Card` sets this for bodies that do not have a fixed height, so the bar
 * cannot cover the card header.
 */
export const ToolbarBesideContext = createContext(false)
ToolbarBesideContext.displayName = "ToolbarBesideContext"

/**
 * Delay before hiding a beside toolbar after the pointer leaves the element
 * or the bar. Bridges the gap between them so moving onto the bar keeps it
 * shown.
 */
const HOVER_CLOSE_DELAY_MS = 120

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
  // Resolved by `Toolbar` so only the vertical beside bar gets left tooltips.
  const isBeside = useContext(ToolbarBesideContext)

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
        placement={isBeside ? Placement.LEFT : Placement.TOP}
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

/**
 * Portals a vertical toolbar to the right of its element so ancestors that
 * clip overflow (sidebar, narrow columns) cannot cut it off.
 */
function BesideToolbarPortal({
  locked,
  children,
}: {
  locked: boolean
  children: ReactNode
}): ReactElement {
  const theme = useEmotionTheme()
  const anchorRef = useRef<HTMLSpanElement>(null)
  const elementRef = useRef<HTMLElement | null>(null)
  const [isHovered, setIsHovered] = useState(false)
  // Gap between the element's right edge and the bar (matches `spacing.twoXS`).
  const gapPx = convertRemToPx(theme.spacing.twoXS)

  const { clear: clearClose, restart: scheduleClose } = useTimeout(
    () => setIsHovered(false),
    HOVER_CLOSE_DELAY_MS,
    { autoStart: false }
  )

  const isShown = locked || isHovered

  const { refs, floatingStyles, middlewareData, update } = useFloating({
    open: isShown,
    placement: "right-start",
    strategy: "fixed",
    whileElementsMounted: autoUpdate,
    middleware: [
      offset(gapPx),
      shift({ padding: gapPx }),
      hide({ strategy: "referenceHidden" }),
    ],
  })

  useLayoutEffect(() => {
    const element = anchorRef.current?.parentElement ?? null
    elementRef.current = element
    refs.setReference(element)
  }, [refs])

  // Recompute as soon as the bar opens so the first paint is not stale after
  // a layout shift that happened while it was hidden.
  useLayoutEffect(() => {
    if (isShown) {
      void update()
    }
  }, [isShown, update])

  // Track hover on the document: the element and the portaled bar are in
  // separate DOM subtrees, so neither CSS `:hover` nor `mouseleave` on one
  // covers moving between them. Keep listening while locked so unlock does
  // not freeze the last hover state.
  useEffect(() => {
    const handleMouseOver = (event: MouseEvent): void => {
      const target = event.target
      if (!(target instanceof Element)) {
        return
      }
      const overElement = elementRef.current?.contains(target) === true
      const overToolbar =
        (refs.floating.current as HTMLElement | null)?.contains(target) ===
        true
      if (overElement || overToolbar) {
        clearClose()
        setIsHovered(true)
      } else if (isHovered) {
        scheduleClose()
      }
    }
    document.addEventListener("mouseover", handleMouseOver)
    return () => document.removeEventListener("mouseover", handleMouseOver)
  }, [isHovered, clearClose, scheduleClose, refs.floating])

  // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Floating UI hide middleware
  const referenceHidden = middlewareData.hide?.referenceHidden === true
  // A zero-size reference (inactive tab, collapsed expander) still reports as
  // present; treat that as hidden so a locked bar does not stick at (0, 0).
  const [hasSize, setHasSize] = useState(true)
  useEffect(() => {
    const element = elementRef.current
    if (!element) {
      return undefined
    }
    const measure = (): void => {
      // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Detects a hidden element
      const rect = element.getBoundingClientRect()
      setHasSize(rect.width > 0 && rect.height > 0)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  // Mount only while shown and the element has size so hidden bars are not
  // tabbable and do not pay for `autoUpdate` scroll work. When the element is
  // scrolled under a clip, keep the node but hide it — unmounting on
  // `referenceHidden` alone is too aggressive in jsdom and during brief clips.
  // `preserveTabOrder` keeps keyboard order next to the element when open.
  const shouldRender = isShown && hasSize

  return (
    <>
      {/* In-tree marker: its parent is the element the bar is positioned beside and hovered with. */}
      <span ref={anchorRef} data-testid="stElementToolbarAnchor" />
      {shouldRender && (
        <FloatingPortal id={FLOATING_OVERLAY_PORTAL_ID} preserveTabOrder>
          <StyledToolbarWrapper
            ref={refs.setFloating}
            className="stElementToolbar"
            data-testid="stElementToolbar"
            isBeside
            style={{
              ...floatingStyles,
              visibility: referenceHidden ? "hidden" : "visible",
            }}
          >
            <StyledToolbar
              isBeside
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

const Toolbar: FC<PropsWithChildren<ToolbarProps>> = ({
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
  const isPlacedBeside = useContext(ToolbarBesideContext) && !isFullScreen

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

  // Propagate the resolved beside value so child ToolbarActions (and any
  // nested toolbars that read the context) only get left tooltips for the
  // vertical bar, not for fullscreen or other horizontal toolbars in a card.
  const content = (
    <ToolbarBesideContext.Provider value={isPlacedBeside}>
      {actions}
    </ToolbarBesideContext.Provider>
  )

  if (isPlacedBeside) {
    return <BesideToolbarPortal locked={locked}>{content}</BesideToolbarPortal>
  }

  return (
    <StyledToolbarWrapper
      className="stElementToolbar"
      data-testid="stElementToolbar"
      locked={locked || isFullScreen}
      target={target}
    >
      <StyledToolbar data-testid="stElementToolbarButtonContainer">
        {content}
      </StyledToolbar>
    </StyledToolbarWrapper>
  )
}

export default Toolbar
