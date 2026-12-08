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
  Fragment,
  isValidElement,
  type PropsWithChildren,
  type ReactElement,
  type FocusEvent as ReactFocusEvent,
  type ReactNode,
  useContext,
  useId,
  useLayoutEffect,
  useRef,
} from "react"

import type { EmotionIcon } from "@emotion-icons/emotion-icon"
import { Fullscreen, FullscreenExit } from "@emotion-icons/material-outlined"

import { isNullOrUndefined } from "@streamlit/utils"

import { ViewStateContext } from "~lib/components/core/ViewStateContext"
import Button, {
  BaseButtonKind,
} from "~lib/components/shared/BaseButton/BaseButton"
import Icon from "~lib/components/shared/Icon/Icon"
import StreamlitMarkdown from "~lib/components/shared/StreamlitMarkdown/StreamlitMarkdown"
import Tooltip, { Placement } from "~lib/components/shared/Tooltip/Tooltip"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"

import { BesideToolbar, BesideToolbarTooltipContext } from "./BesideToolbar"
import {
  StyledToolbar,
  StyledToolbarWrapper,
  type StyledToolbarWrapperProps,
} from "./styled-components"
import { toolbarActionAriaLabel } from "./toolbarAriaLabel"

/**
 * Whether element toolbars sit beside their element instead of floating above
 * it. `Card` sets this for bodies that do not have a fixed height, so the bar
 * cannot cover the card header.
 */
export const ToolbarBesideContext = createContext(false)
ToolbarBesideContext.displayName = "ToolbarBesideContext"

/** True when `node` contains at least one renderable React element (e.g. ToolbarAction). */
function reactNodeHasElement(node: ReactNode): boolean {
  if (isNullOrUndefined(node) || typeof node === "boolean") {
    return false
  }
  if (Array.isArray(node)) {
    return node.some(reactNodeHasElement)
  }
  if (!isValidElement(node)) {
    return false
  }
  if (node.type === Fragment) {
    return reactNodeHasElement((node.props as PropsWithChildren).children)
  }
  return true
}

function toolbarActionTooltipPlacement(
  side: "left" | "right" | null
): Placement {
  if (side === "left") {
    return Placement.LEFT
  }
  if (side === "right") {
    return Placement.RIGHT
  }
  return Placement.TOP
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
  const tooltipSide = useContext(BesideToolbarTooltipContext)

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
        placement={toolbarActionTooltipPlacement(tooltipSide)}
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
  const toolbarId = useId()
  const lastFocusedActionLabelRef = useRef<string | null>(null)
  const showFullscreenButton =
    onExpand !== undefined && !disableFullscreenMode && !isFullScreen
  const showCloseFullscreenButton =
    onCollapse !== undefined && !disableFullscreenMode && isFullScreen
  const hasActions =
    reactNodeHasElement(children) ||
    showFullscreenButton ||
    showCloseFullscreenButton
  // Fullscreen keeps the in-tree floating bar. Also check the app-wide state:
  // a nested toolbar, such as a chart's "Show data" grid, gets
  // `isFullScreen={false}` while its parent is expanded, and a portaled bar
  // would render behind the fullscreen frame.
  const { isFullScreen: isAppFullScreen } = useContext(ViewStateContext)
  const isPlacedBeside =
    useContext(ToolbarBesideContext) && !isFullScreen && !isAppFullScreen
  const placementMode = isPlacedBeside ? "beside" : "overlay"
  const prevPlacementModeRef = useRef(placementMode)

  const rememberFocusedAction = (event: ReactFocusEvent): void => {
    const target = event.target
    if (!(target instanceof HTMLElement)) {
      return
    }
    if (target.closest('[data-testid="stElementToolbarButton"]') === null) {
      return
    }
    const label = target.getAttribute("aria-label")
    if (label) {
      lastFocusedActionLabelRef.current = label
    }
  }

  // Beside ↔ overlay remounts the action buttons (fullscreen enter/exit).
  // Restore keyboard focus to the matching aria-label when it still exists.
  useLayoutEffect(() => {
    if (prevPlacementModeRef.current === placementMode) {
      return
    }
    prevPlacementModeRef.current = placementMode
    const label = lastFocusedActionLabelRef.current
    if (!label) {
      return
    }
    queueMicrotask(() => {
      const button = document.querySelector(
        `[data-st-toolbar-id="${CSS.escape(toolbarId)}"][data-testid="stElementToolbar"] button[aria-label="${CSS.escape(label)}"]`
      )
      if (button instanceof HTMLElement) {
        button.focus()
      }
    })
  }, [placementMode, toolbarId])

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

  if (isPlacedBeside) {
    return (
      <BesideToolbar
        locked={locked}
        hasActions={hasActions}
        toolbarId={toolbarId}
        labelContext={labelContext}
        onFocusCapture={rememberFocusedAction}
      >
        {actions}
      </BesideToolbar>
    )
  }

  return (
    <StyledToolbarWrapper
      className="stElementToolbar"
      data-testid="stElementToolbar"
      data-st-toolbar-id={toolbarId}
      locked={locked || isFullScreen}
      target={target}
      onFocusCapture={rememberFocusedAction}
    >
      <StyledToolbar data-testid="stElementToolbarButtonContainer">
        {actions}
      </StyledToolbar>
    </StyledToolbarWrapper>
  )
}

export default Toolbar
