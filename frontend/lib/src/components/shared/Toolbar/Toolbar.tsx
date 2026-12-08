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
  type FocusEvent as ReactFocusEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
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

import IsDialogContext from "~lib/components/core/IsDialogContext"
import IsSidebarContext from "~lib/components/core/IsSidebarContext"
import { FLOATING_OVERLAY_PORTAL_ID } from "~lib/components/core/Portal/constants"
import { ViewStateContext } from "~lib/components/core/ViewStateContext"
import Button, {
  BaseButtonKind,
} from "~lib/components/shared/BaseButton/BaseButton"
import Icon from "~lib/components/shared/Icon/Icon"
import StreamlitMarkdown from "~lib/components/shared/StreamlitMarkdown/StreamlitMarkdown"
import Tooltip, { Placement } from "~lib/components/shared/Tooltip/Tooltip"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import useTimeout from "~lib/hooks/useTimeout"
import { VISUALLY_HIDDEN_STYLES } from "~lib/theme/consts"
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
 * Whether `ToolbarAction` tooltips open to the left, for the vertical beside
 * bar. Only `BesideToolbarPortal` sets this, so other `ToolbarAction` users in
 * a card (such as the code-block copy button) keep top tooltips.
 */
const BesideToolbarTooltipContext = createContext(false)
BesideToolbarTooltipContext.displayName = "BesideToolbarTooltipContext"

/**
 * Delay before hiding a beside toolbar after the pointer leaves the element
 * or the bar. Bridges the gap between them so moving onto the bar keeps it
 * shown.
 */
const HOVER_CLOSE_DELAY_MS = 120

/** True when `target` is an Element matching `:focus-visible` (keyboard focus). */
function isFocusVisibleTarget(target: EventTarget | null): target is Element {
  return target instanceof Element && target.matches(":focus-visible")
}

/**
 * Next or previous tabbable in document order relative to `from`.
 * - Forward: skip after-sentinels (Shift+Tab entry only) and portaled beside
 *   bars; keep before-sentinels and in-tree (non-portaled) toolbars.
 * - Backward: allow after-sentinels so Shift+Tab re-enters the previous bar.
 */
function findAdjacentTabbable(
  from: HTMLElement | null,
  direction: 1 | -1
): HTMLElement | null {
  if (!from) {
    return null
  }
  const walker = document.createTreeWalker(
    document.body,
    NodeFilter.SHOW_ELEMENT,
    {
      acceptNode(node: Node): number {
        if (!(node instanceof HTMLElement)) {
          return NodeFilter.FILTER_SKIP
        }
        if (node === from) {
          return NodeFilter.FILTER_SKIP
        }
        if (node.tabIndex < 0) {
          return NodeFilter.FILTER_SKIP
        }
        if (
          direction === 1 &&
          node.getAttribute("data-st-toolbar-tabstop") === "after"
        ) {
          return NodeFilter.FILTER_SKIP
        }
        // Only portaled beside bars are bridged by sentinels; in-tree floating
        // toolbars must stay in the normal tab sequence.
        const toolbar = node.closest('[data-testid="stElementToolbar"]')
        if (
          toolbar !== null &&
          toolbar.closest(`#${FLOATING_OVERLAY_PORTAL_ID}`) !== null
        ) {
          return NodeFilter.FILTER_SKIP
        }
        if ("disabled" in node && (node as HTMLButtonElement).disabled) {
          return NodeFilter.FILTER_SKIP
        }
        if (node.hidden !== false) {
          return NodeFilter.FILTER_SKIP
        }
        if (node.closest('[inert], [aria-hidden="true"]')) {
          return NodeFilter.FILTER_REJECT
        }
        if (
          "checkVisibility" in node &&
          !node.checkVisibility({ visibilityProperty: true })
        ) {
          return NodeFilter.FILTER_SKIP
        }
        return NodeFilter.FILTER_ACCEPT
      },
    }
  )
  walker.currentNode = from
  return (
    direction === 1 ? walker.nextNode() : walker.previousNode()
  ) as HTMLElement | null
}

/** Focus an adjacent tabbable. Returns false when none exists. */
function focusAdjacentTabbable(
  from: HTMLElement | null,
  direction: 1 | -1
): boolean {
  const target = findAdjacentTabbable(from, direction)
  if (!target) {
    return false
  }
  target.focus()
  return true
}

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
  const useLeftTooltip = useContext(BesideToolbarTooltipContext)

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
        placement={useLeftTooltip ? Placement.LEFT : Placement.TOP}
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
 * Renders a vertical toolbar to the right of its element in the floating
 * overlay portal, so clipping ancestors (sidebar, narrow columns) can't cut it
 * off. The element is the parent of the in-tree anchor span. The bar and the
 * element live in separate DOM subtrees, so hover is tracked on `document`.
 */
function BesideToolbarPortal({
  locked,
  children,
}: {
  locked: boolean
  children: ReactNode
}): ReactElement {
  const theme = useEmotionTheme()
  const isInDialog = useContext(IsDialogContext)
  const isInSidebar = useContext(IsSidebarContext)
  const toolbarId = useId()
  const anchorRef = useRef<HTMLSpanElement>(null)
  const beforeTabStopRef = useRef<HTMLButtonElement>(null)
  const afterTabStopRef = useRef<HTMLButtonElement>(null)
  // Distinguishes Tab vs Shift+Tab when a sentinel receives focus.
  const lastTabDirectionRef = useRef<"forward" | "backward" | null>(null)
  const elementRef = useRef<HTMLElement | null>(null)
  const [isHovered, setIsHovered] = useState(false)
  const [isFocusWithin, setIsFocusWithin] = useState(false)
  // Portaled buttons are sequential-tabbable only while keyboard focus is in
  // the bar itself (not merely in the host element), so they stay out of the
  // document-end order after Tab moves into element content.
  const [isKeyboardInToolbar, setIsKeyboardInToolbar] = useState(false)
  // True when the element is inside a portaled overlay, such as an `st.popover`
  // body, so the bar must stack at `popup` to stay above it.
  const [isInOverlayRoot, setIsInOverlayRoot] = useState(false)
  // Mirror the reference's inert/aria-hidden ancestors onto the portaled bar so
  // background card toolbars drop out of the a11y tree while `st.dialog` is open.
  const [isReferenceInert, setIsReferenceInert] = useState(false)
  // Floating UI's `hide` middleware doesn't flag a zero-size reference (an
  // inactive tab or collapsed expander), so unmount the bar in that case.
  // Otherwise a locked bar sticks to the viewport's top-left corner.
  const [hasSize, setHasSize] = useState(true)
  const closePendingRef = useRef(false)
  const gapPx = useMemo(
    () => convertRemToPx(theme.spacing.twoXS),
    [theme.spacing.twoXS]
  )

  const { clear: clearClose, restart: scheduleClose } = useTimeout(
    () => {
      closePendingRef.current = false
      setIsHovered(false)
    },
    HOVER_CLOSE_DELAY_MS,
    { autoStart: false }
  )

  const isShown = locked || isHovered || isFocusWithin

  // Position only; tab order uses an in-tree sentinel instead of Floating UI's
  // preserveTabOrder guards (those leave always-mounted portal content reachable
  // from the end of document.body).
  const { refs, floatingStyles, middlewareData, update } = useFloating({
    open: isShown,
    placement: "right-start",
    strategy: "fixed",
    whileElementsMounted: isShown ? autoUpdate : undefined,
    middleware: [
      offset(gapPx),
      // crossAxis keeps the bar inside the viewport horizontally on narrow screens.
      shift({ padding: gapPx, crossAxis: true }),
      hide({ strategy: "referenceHidden" }),
    ],
  })

  useLayoutEffect(() => {
    const element = anchorRef.current?.parentElement ?? null
    elementRef.current = element
    refs.setReference(element)
    setIsInOverlayRoot(element?.closest("[data-st-overlay-root]") !== null)
    // Measure before paint so a locked bar on a zero-size host (inactive tab,
    // collapsed expander) does not briefly stick at the viewport origin.
    if (element) {
      // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Detects a hidden element
      const rect = element.getBoundingClientRect()
      setHasSize(rect.width > 0 && rect.height > 0)
    }
  }, [refs])

  // Recompute as soon as the bar opens so the first paint is not stale after
  // a layout shift that happened while it was hidden.
  useLayoutEffect(() => {
    if (isShown) {
      void update()
    }
  }, [isShown, update])

  // Track hover on `document`, because the element and the portaled bar are in
  // separate DOM subtrees (CSS `:hover` and `mouseleave` can't span both).
  // - Keep listening while locked, so unlocking doesn't freeze the hover state.
  // - Start the close timer only on the inside-to-outside transition, so
  //   continuous motion doesn't keep resetting the delay.
  useEffect(() => {
    const handleMouseOver = (event: MouseEvent): void => {
      const target = event.target
      if (!(target instanceof Element)) {
        return
      }
      const overElement = elementRef.current?.contains(target) === true
      const overToolbar = refs.floating.current?.contains(target) === true
      if (overElement || overToolbar) {
        clearClose()
        closePendingRef.current = false
        setIsHovered(true)
      } else if (isHovered && !closePendingRef.current) {
        closePendingRef.current = true
        scheduleClose()
      }
    }
    document.addEventListener("mouseover", handleMouseOver)
    return () => document.removeEventListener("mouseover", handleMouseOver)
  }, [isHovered, clearClose, scheduleClose, refs.floating])

  // Show the bar when keyboard focus enters the element or the bar. Match the
  // in-tree bar by requiring `:focus-visible` so mouse clicks don't leave it
  // stuck open. Focusing a fixed portaled button does not scroll stMain, so
  // bring the reference into view when focus lands on the bar itself.
  useEffect(() => {
    const isInFloatingToolbar = (node: EventTarget | null): boolean =>
      node instanceof Node && refs.floating.current?.contains(node) === true

    const isInside = (node: EventTarget | null): boolean =>
      (node instanceof Node && elementRef.current?.contains(node) === true) ||
      isInFloatingToolbar(node)

    const handleFocusIn = (event: FocusEvent): void => {
      if (!isInside(event.target)) {
        return
      }
      if (!isFocusVisibleTarget(event.target)) {
        return
      }
      setIsFocusWithin(true)
      if (isInFloatingToolbar(event.target)) {
        setIsKeyboardInToolbar(true)
        elementRef.current?.scrollIntoView({
          block: "nearest",
          inline: "nearest",
        })
      }
    }
    const handleFocusOut = (event: FocusEvent): void => {
      const next = event.relatedTarget
      if (!isInside(next)) {
        setIsFocusWithin(false)
      }
      if (!isInFloatingToolbar(next)) {
        setIsKeyboardInToolbar(false)
      }
    }
    document.addEventListener("focusin", handleFocusIn)
    document.addEventListener("focusout", handleFocusOut)
    return () => {
      document.removeEventListener("focusin", handleFocusIn)
      document.removeEventListener("focusout", handleFocusOut)
    }
  }, [refs.floating])

  const referenceHidden = middlewareData.hide?.referenceHidden === true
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
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  // Keep the portaled bar inert whenever its reference sits under an inert or
  // aria-hidden ancestor (e.g. the page behind an open `st.dialog`).
  useEffect(() => {
    const element = elementRef.current
    if (!element) {
      return undefined
    }
    const syncInert = (): void => {
      setIsReferenceInert(
        element.closest('[inert], [aria-hidden="true"]') !== null
      )
    }
    syncInert()
    const observer = new MutationObserver(syncInert)
    let node: Node | null = element
    while (node) {
      if (node instanceof Element) {
        observer.observe(node, {
          attributes: true,
          attributeFilter: ["inert", "aria-hidden"],
        })
      }
      node = node.parentNode
    }
    return () => observer.disconnect()
  }, [])

  // Stack the bar with its surroundings:
  // - dialogs and popovers: `popup`, above the overlay
  // - sidebar: one above `StyledSidebar` (`header + 1`)
  // - main page: `priority`, below the app header and `st.bottom`
  const shownZIndex =
    isInDialog || isInOverlayRoot
      ? theme.zIndices.popup
      : isInSidebar
        ? theme.zIndices.header + 2
        : theme.zIndices.priority

  const applyToolbarButtonTabIndices = useCallback(
    (root: HTMLElement | null, tabbable: boolean): void => {
      if (!root) {
        return
      }
      root.querySelectorAll("button").forEach(button => {
        if (tabbable) {
          if (button.getAttribute("tabindex") === "-1") {
            button.removeAttribute("tabindex")
          }
        } else {
          button.setAttribute("tabindex", "-1")
        }
      })
    },
    []
  )

  // Stable ref callback. Passing refs.setFloating directly trips
  // @typescript-eslint/unbound-method.
  const setFloatingRef = useCallback(
    (node: HTMLDivElement | null): void => {
      refs.setFloating(node)
      // Apply on attach: the tab-index effect can run before the ref exists.
      applyToolbarButtonTabIndices(node, isKeyboardInToolbar)
    },
    [refs, applyToolbarButtonTabIndices, isKeyboardInToolbar]
  )

  // Plain helpers (not useCallback): React Compiler cannot preserve memoization
  // when the body reads `refs.floating.current`.
  const getToolbarButtons = (): HTMLElement[] => {
    const root = refs.floating.current
    if (!root) {
      return []
    }
    return Array.from(root.querySelectorAll("button:not([disabled])"))
  }

  const focusToolbarButton = (which: "first" | "last"): void => {
    const buttons = getToolbarButtons()
    const button = which === "first" ? buttons[0] : buttons.at(-1)
    button?.focus()
  }

  // Track Tab direction so sentinels know whether to enter the bar or leave it.
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent): void => {
      if (event.key === "Tab") {
        lastTabDirectionRef.current = event.shiftKey ? "backward" : "forward"
      }
    }
    document.addEventListener("keydown", handleKeyDown, true)
    return () => document.removeEventListener("keydown", handleKeyDown, true)
  }, [])

  // Portaled buttons stay out of sequential tab order until keyboard focus
  // enters through an in-tree sentinel (or lands in the bar). Clicks still
  // work while the bar is shown via hover/lock.
  useEffect(() => {
    applyToolbarButtonTabIndices(refs.floating.current, isKeyboardInToolbar)
  }, [
    isKeyboardInToolbar,
    children,
    hasSize,
    refs.floating,
    applyToolbarButtonTabIndices,
  ])

  const activateToolbarFromSentinel = (which: "first" | "last"): void => {
    // Drop inert before the microtask focus so the button can take it.
    refs.floating.current?.removeAttribute("inert")
    setIsFocusWithin(true)
    setIsKeyboardInToolbar(true)
    queueMicrotask(() => {
      focusToolbarButton(which)
    })
  }

  const handleBeforeTabStopFocus = (
    event: ReactFocusEvent<HTMLButtonElement>
  ): void => {
    if (!isFocusVisibleTarget(event.target)) {
      event.currentTarget.blur()
      return
    }
    if (lastTabDirectionRef.current === "backward") {
      // Shift+Tab landed on the before-stop while leaving the bar; continue up.
      return
    }
    activateToolbarFromSentinel("first")
  }

  // When focus is already parked on the before-stop (Shift+Tab with no earlier
  // control), onFocus will not run again. Forward Tab must re-enter the bar so
  // it is the inverse of that park instead of jumping to the after-stop.
  const handleBeforeTabStopKeyDown = (
    event: ReactKeyboardEvent<HTMLButtonElement>
  ): void => {
    if (event.key !== "Tab" || event.shiftKey) {
      return
    }
    event.preventDefault()
    activateToolbarFromSentinel("first")
  }

  const handleAfterTabStopFocus = (
    event: ReactFocusEvent<HTMLButtonElement>
  ): void => {
    if (!isFocusVisibleTarget(event.target)) {
      event.currentTarget.blur()
      return
    }
    if (lastTabDirectionRef.current === "backward") {
      activateToolbarFromSentinel("last")
      return
    }
    // Tab forward through the after-stop (e.g. after leaving the bar).
    if (!focusAdjacentTabbable(afterTabStopRef.current, 1)) {
      event.currentTarget.blur()
    }
  }

  const handleToolbarKeyDown = (
    event: ReactKeyboardEvent<HTMLDivElement>
  ): void => {
    if (event.key !== "Tab") {
      return
    }
    const buttons = getToolbarButtons()
    const active = document.activeElement
    if (!(active instanceof HTMLElement)) {
      return
    }
    const index = buttons.indexOf(active)
    if (index === -1) {
      return
    }
    if (!event.shiftKey && index === buttons.length - 1) {
      // Land past the after-stop so the next Tab isn't consumed by it again.
      const next = findAdjacentTabbable(afterTabStopRef.current, 1)
      if (!next) {
        // No further control: let the browser leave without clearing focus.
        return
      }
      event.preventDefault()
      setIsFocusWithin(false)
      setIsKeyboardInToolbar(false)
      next.focus()
    } else if (event.shiftKey && index === 0) {
      // Always preventDefault: portaled buttons sit at document end, so native
      // Shift+Tab would jump via portal order instead of leaving the in-tree
      // sequence. With no previous control, park on the before-sentinel so the
      // next Shift+Tab exits from the start of the page normally.
      const prev = findAdjacentTabbable(beforeTabStopRef.current, -1)
      event.preventDefault()
      setIsFocusWithin(false)
      setIsKeyboardInToolbar(false)
      if (prev) {
        prev.focus()
      } else {
        beforeTabStopRef.current?.focus()
      }
    }
  }

  // Keep the bar mounted while the element has size. An in-tree sentinel holds
  // the keyboard tab stop; the portaled buttons stay out of the document-end
  // tab sequence until that sentinel (or in-bar focus) activates them.
  return (
    <>
      {/* In-tree marker: its parent is the element the bar is positioned beside and hovered with. */}
      <span
        ref={anchorRef}
        data-testid="stElementToolbarAnchor"
        data-st-toolbar-id={toolbarId}
      />
      {hasSize && (
        <>
          {/*
            In-tree sentinels replace Floating UI preserveTabOrder guards so
            always-mounted portaled bars are not reachable after the last
            in-flow control (or before the first via Shift+Tab).
          */}
          {/*
            Interactive buttons (not aria-hidden spans) so oxlint a11y rules
            pass. Focus moves onto the real toolbar actions immediately.
          */}
          <button
            type="button"
            ref={beforeTabStopRef}
            tabIndex={isFocusWithin ? -1 : 0}
            aria-label="Element toolbar"
            data-st-toolbar-tabstop="before"
            data-st-toolbar-id={toolbarId}
            onFocus={handleBeforeTabStopFocus}
            onKeyDown={handleBeforeTabStopKeyDown}
            style={VISUALLY_HIDDEN_STYLES}
          />
          <button
            type="button"
            ref={afterTabStopRef}
            tabIndex={0}
            aria-label="Element toolbar"
            data-st-toolbar-tabstop="after"
            data-st-toolbar-id={toolbarId}
            onFocus={handleAfterTabStopFocus}
            style={VISUALLY_HIDDEN_STYLES}
          />
          <FloatingPortal
            id={FLOATING_OVERLAY_PORTAL_ID}
            preserveTabOrder={false}
          >
            <StyledToolbarWrapper
              ref={setFloatingRef}
              className="stElementToolbar"
              data-testid="stElementToolbar"
              data-st-toolbar-id={toolbarId}
              isBeside
              isShown={isShown}
              onKeyDown={handleToolbarKeyDown}
              // Pass `inert=""` rather than `true`: React 18 drops an unknown boolean prop.
              inert={isReferenceInert || !isShown ? "" : undefined}
              style={{
                ...floatingStyles,
                zIndex: shownZIndex,
                // Clip-hide only while shown and unfocused. Hiding a focused
                // bar drops keyboard focus when the element was below the fold
                // at mount (`referenceHidden` stays true until autoUpdate runs).
                visibility:
                  isShown && referenceHidden && !isFocusWithin
                    ? "hidden"
                    : "visible",
              }}
            >
              <BesideToolbarTooltipContext.Provider value={true}>
                <StyledToolbar
                  isBeside
                  data-testid="stElementToolbarButtonContainer"
                >
                  {children}
                </StyledToolbar>
              </BesideToolbarTooltipContext.Provider>
            </StyledToolbarWrapper>
          </FloatingPortal>
        </>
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
  // Fullscreen keeps the in-tree floating bar. Also check the app-wide state:
  // a nested toolbar, such as a chart's "Show data" grid, gets
  // `isFullScreen={false}` while its parent is expanded, and a portaled bar
  // would render behind the fullscreen frame.
  const { isFullScreen: isAppFullScreen } = useContext(ViewStateContext)
  const isPlacedBeside =
    useContext(ToolbarBesideContext) && !isFullScreen && !isAppFullScreen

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
    return <BesideToolbarPortal locked={locked}>{actions}</BesideToolbarPortal>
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
