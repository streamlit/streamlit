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

/**
 * Element toolbar rendered beside its element, used for `st.card` bodies and
 * inside scroll containers such as fixed-height `st.container`.
 *
 * The bar lives in the shared overlay portal so the container never clips it,
 * and no permanent gutter is reserved for it. One visually hidden entry tab stop
 * stays in the element's place in the tab order. The portaled buttons are not
 * tabbable until focus enters through that tab stop or lands on a bar button.
 *
 * Why a portal instead of an in-tree `position: fixed` bar: an in-tree bar
 * would get native tab order, but ancestor stacking contexts and `transform` /
 * `contain` containing blocks would clip or mis-place it. The portal avoids
 * that and needs the entry tab stop and the tab-order handling below.
 *
 * Behavior to preserve:
 * - Host focus opens the bar only for `:focus-visible` focus, so a mouse click
 *   on the element does not leave it stuck open.
 * - Focusing a bar button scrolls the element into view only for keyboard
 *   focus. A mouse press must not move the fixed bar before the click ends.
 * - A bar without actions renders only the in-tree anchor.
 * - Horizontal placement: the bar sits to the right, flips to the left if needed,
 *   and overlaps the element's edge only when neither side has room.
 * - Vertical placement: the bar follows the visible part of its element, limited
 *   by the scroll containers around it. A bar taller than that area can extend
 *   past it.
 *   Main-page bars also stay below the app header and beside the sidebar.
 *   The bar may briefly overlap neighboring content such as a card header.
 * - In element fullscreen the same bar stays mounted. It stacks at `popup` and
 *   becomes a horizontal bar at the top-end of the frame.
 */

import {
  createContext,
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

import {
  autoUpdate,
  flip,
  FloatingPortal,
  hide,
  limitShift,
  offset,
  shift,
  useFloating,
} from "@floating-ui/react"

import IsDialogContext from "~lib/components/core/IsDialogContext"
import IsSidebarContext from "~lib/components/core/IsSidebarContext"
import { FLOATING_OVERLAY_PORTAL_ID } from "~lib/components/core/Portal/constants"
import { FULL_SCREEN_EXPANDED_ATTR } from "~lib/components/shared/FullScreenWrapper/styled-components"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import useTimeout from "~lib/hooks/useTimeout"
import { convertRemToPx } from "~lib/theme/utils"

import {
  StyledToolbar,
  StyledToolbarEntryTabStop,
  StyledToolbarWrapper,
} from "./styled-components"
import { toolbarActionAriaLabel } from "./toolbarAriaLabel"

/**
 * Which side `ToolbarAction` tooltips open toward for the vertical beside
 * bar. `null` keeps the default top tooltip (in-tree / non-beside actions).
 * Only `BesideToolbar` sets this, so other `ToolbarAction` users in a card
 * (such as the code-block copy button) keep top tooltips.
 */
export type BesideToolbarTooltipSide = "left" | "right" | null
export const BesideToolbarTooltipContext =
  createContext<BesideToolbarTooltipSide>(null)
BesideToolbarTooltipContext.displayName = "BesideToolbarTooltipContext"

/**
 * Nearest scroll container declared by `ToolbarScrollBoundary`. While it holds
 * the element in the DOM, the bar follows the element's visible part. `null`
 * means no declared container.
 */
export const ToolbarBesideBoundaryContext = createContext<Element | null>(null)
ToolbarBesideBoundaryContext.displayName = "ToolbarBesideBoundaryContext"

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

/** True when `element` is inside an expanded element-fullscreen frame. */
function isUnderExpandedFullscreen(element: Element | null): boolean {
  return (
    element !== null &&
    element.closest(`[${FULL_SCREEN_EXPANDED_ATTR}="true"]`) !== null
  )
}

/**
 * Next or previous tabbable in document order relative to `from`.
 * Skips portaled beside bars (bridged by the in-tree entry tab stop) but keeps
 * in-tree floating toolbars in the normal sequence. Any `tabIndex >= 0` element
 * counts as tabbable, so radio-group roving focus and shadow DOM are not
 * modeled.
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
        // Only portaled beside bars are bridged by the entry tab stop; in-tree
        // floating toolbars must stay in the normal tab sequence.
        if (
          node.closest(`#${FLOATING_OVERLAY_PORTAL_ID} .stElementToolbar`) !==
          null
        ) {
          return NodeFilter.FILTER_SKIP
        }
        if ("disabled" in node && (node as HTMLButtonElement).disabled) {
          return NodeFilter.FILTER_SKIP
        }
        // Skip elements hidden with the HTML `hidden` attribute, including
        // `hidden="until-found"` (`hidden` is `boolean | "until-found"`).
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

export interface BesideToolbarProps {
  locked: boolean
  hasActions: boolean
  /** Stable id shared by the in-tree anchor and portaled bar. */
  toolbarId?: string
  labelContext?: string
  children: ReactNode
}

/**
 * Renders the element's toolbar in the floating overlay portal beside the
 * element (right by default, left when space is tight, top-end in
 * fullscreen), so clipping ancestors such as the sidebar and narrow columns
 * can't cut it off. The element is the parent of the in-tree anchor span. The
 * bar and the element live in separate DOM subtrees, so hover is tracked on
 * `document`. Keyboard users reach the bar through an in-tree entry tab stop
 * that holds its place in the tab order.
 */
export function BesideToolbar({
  locked,
  hasActions,
  toolbarId: toolbarIdProp,
  labelContext,
  children,
}: BesideToolbarProps): ReactElement {
  const theme = useEmotionTheme()
  const isInDialog = useContext(IsDialogContext)
  const isInSidebar = useContext(IsSidebarContext)
  const clippingBoundary = useContext(ToolbarBesideBoundaryContext)
  const generatedToolbarId = useId()
  const toolbarId = toolbarIdProp ?? generatedToolbarId
  const anchorRef = useRef<HTMLSpanElement>(null)
  const entryTabStopRef = useRef<HTMLButtonElement>(null)
  // Record the last Tab direction so the entry tab stop focuses the first
  // action (Tab) or the last action (Shift+Tab).
  const lastTabDirectionRef = useRef<"forward" | "backward" | null>(null)
  const elementRef = useRef<HTMLElement | null>(null)
  const [isHovered, setIsHovered] = useState(false)
  const isHoveredRef = useRef(isHovered)
  isHoveredRef.current = isHovered
  const [isFocusWithin, setIsFocusWithin] = useState(false)
  // True while focus is inside the portaled bar. Only then are its buttons in
  // the tab order; otherwise Tab would reach them at the end of the page,
  // after all app content.
  const [isKeyboardInToolbar, setIsKeyboardInToolbar] = useState(false)
  const isKeyboardInToolbarRef = useRef(isKeyboardInToolbar)
  isKeyboardInToolbarRef.current = isKeyboardInToolbar
  // True when the element is inside a portaled overlay, such as an `st.popover`
  // body, so the bar must stack at `popup` to stay above it.
  const [isInOverlayRoot, setIsInOverlayRoot] = useState(false)
  // True when the element is in the sticky `st.bottom` container, which would
  // otherwise paint over the bar.
  const [isInBottom, setIsInBottom] = useState(false)
  // True when the reference sits under an expanded fullscreen frame. The bar
  // then stacks at `popup` and sits at the top-end as a horizontal bar.
  const [isInExpandedFullscreen, setIsInExpandedFullscreen] = useState(false)
  // Mirror the reference's inert/aria-hidden ancestors onto the portaled bar so
  // background toolbars drop out of the a11y tree while `st.dialog` is open.
  const [isReferenceInert, setIsReferenceInert] = useState(false)
  const [isReferenceAriaHidden, setIsReferenceAriaHidden] = useState(false)
  // Scrollable main area that holds the element, if any.
  const [mainArea, setMainArea] = useState<HTMLElement | null>(null)
  // True when the boundary holds the element in the DOM, not only in the React
  // tree. A popover opened inside the container is portaled out of it.
  const [isInBoundary, setIsInBoundary] = useState(false)
  // Floating UI's `hide` middleware doesn't flag a zero-size reference (an
  // inactive tab or collapsed expander), so unmount the bar in that case.
  // Otherwise a locked bar sticks to the viewport's top-left corner.
  const [hasSize, setHasSize] = useState(true)
  /** True while the hover-close timer runs, so further outside mouseovers don't restart the delay. */
  const closePendingRef = useRef(false)
  const gapPx = useMemo(
    () => convertRemToPx(theme.spacing.twoXS),
    [theme.spacing.twoXS]
  )
  const headerPx = useMemo(
    () => convertRemToPx(theme.sizes.headerHeight),
    [theme.sizes.headerHeight]
  )
  // Dialogs, popovers, and expanded fullscreen stack above the app chrome.
  const isAboveAppChrome =
    isInDialog || isInOverlayRoot || isInExpandedFullscreen
  // The boundary doesn't apply to fullscreen frames, which cover the page.
  const activeBoundary =
    isInBoundary && !isInExpandedFullscreen ? clippingBoundary : null
  const isInMainPage = !isAboveAppChrome && !isInSidebar
  // The area the bar must stay in. Main-page bars stack below the sidebar and
  // the app header, so they are limited to the main area minus the header (in a
  // bare embed the header band is transparent, which costs at most a slightly
  // lower bar). Other bars stack above both and can use the whole viewport.
  const visibleAreaOptions = useMemo(
    () => ({
      padding: {
        top: isInMainPage ? headerPx + gapPx : gapPx,
        right: gapPx,
        bottom: gapPx,
        left: gapPx,
      },
      ...(isInMainPage && mainArea && { boundary: mainArea }),
    }),
    [gapPx, headerPx, isInMainPage, mainArea]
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

  // Position only; tab order uses an in-tree entry tab stop instead of Floating UI's
  // preserveTabOrder guards (those leave always-mounted portal content reachable
  // from the end of document.body).
  const { refs, floatingStyles, middlewareData, update, placement } =
    useFloating({
      open: isShown,
      placement: isInExpandedFullscreen ? "top-end" : "right-start",
      strategy: "fixed",
      whileElementsMounted: isShown ? autoUpdate : undefined,
      middleware: [
        offset(gapPx),
        // Flip to the opposite side before shifting over the element, so narrow
        // or right-edge layouts don't cover map or dataframe controls. Ignore
        // the custom boundary: the bar sits outside of it, so measuring against
        // it would block flipping left.
        flip({
          fallbackPlacements: isInExpandedFullscreen
            ? ["top-start", "bottom-end"]
            : ["left-start"],
          ...visibleAreaOptions,
        }),
        // Follow the visible part of the element within its scroll containers.
        // `altBoundary` measures against all of the element's clipping
        // ancestors, so nested containers limit the bar too. limitShift keeps
        // the bar within one bar length of its element instead of pinning it
        // beside other content once the element is mostly scrolled out of view.
        activeBoundary &&
          shift({
            altBoundary: true,
            padding: gapPx,
            limiter: limitShift(),
          }),
        // Then keep the bar in the visible area. crossAxis only has an effect
        // when neither side has room, such as for a full-width element on a
        // phone: the bar then overlaps the element's edge.
        shift({
          ...visibleAreaOptions,
          crossAxis: !isInExpandedFullscreen,
          limiter: limitShift(),
        }),
        // Omit the `boundary` option so this checks every scroll container
        // around the element. Skip the header inset inside a custom boundary,
        // because the padding could be measured from that container's edge
        // instead of the page's.
        hide({
          strategy: "referenceHidden",
          padding: activeBoundary ? gapPx : visibleAreaOptions.padding,
        }),
      ],
    })
  // Open tooltips on the bar's outer side, away from the element, for vertical
  // bars (`Tooltip` flips when that side has no room). Top-end fullscreen
  // chrome keeps the default top tooltip.
  const tooltipSide: BesideToolbarTooltipSide = placement.startsWith("left")
    ? "left"
    : placement.startsWith("right")
      ? "right"
      : null

  useLayoutEffect(() => {
    const element = anchorRef.current?.parentElement ?? null
    elementRef.current = element
    refs.setReference(element)
    setIsInOverlayRoot(element?.closest("[data-st-overlay-root]") !== null)
    setIsInBottom(Boolean(element?.closest(".stBottom")))
    setIsInExpandedFullscreen(isUnderExpandedFullscreen(element))
    setMainArea(element?.closest("main") ?? null)
    // Measure before paint so a locked bar on a zero-size host (inactive tab,
    // collapsed expander) does not briefly stick at the viewport origin.
    if (element) {
      // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Detects a hidden element
      const rect = element.getBoundingClientRect()
      setHasSize(rect.width > 0 && rect.height > 0)
    }
  }, [refs])

  useLayoutEffect(() => {
    setIsInBoundary(clippingBoundary?.contains(elementRef.current) === true)
  }, [clippingBoundary])

  // Recompute as soon as the bar opens so the first paint is not stale after
  // a layout shift that happened while it was hidden.
  useLayoutEffect(() => {
    if (isShown) {
      void update()
    }
  }, [isShown, update])

  // Element and portaled bar are separate subtrees, so hover is tracked on
  // `document`. Start the close timer only on inside→outside so motion across
  // the gap doesn't reset the delay. `pointerleave` on the documentElement
  // covers leaving the viewport (no `mouseover` fires then).
  useEffect(() => {
    const beginClose = (): void => {
      if (!isHoveredRef.current || closePendingRef.current) {
        return
      }
      closePendingRef.current = true
      scheduleClose()
    }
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
      } else {
        beginClose()
      }
    }
    const handlePointerLeaveViewport = (): void => {
      beginClose()
    }
    document.addEventListener("mouseover", handleMouseOver)
    document.documentElement.addEventListener(
      "pointerleave",
      handlePointerLeaveViewport
    )
    return () => {
      document.removeEventListener("mouseover", handleMouseOver)
      document.documentElement.removeEventListener(
        "pointerleave",
        handlePointerLeaveViewport
      )
    }
  }, [clearClose, scheduleClose, refs.floating])

  // Any focus inside the portaled bar counts as "in the toolbar" (including
  // mouse clicks) so Tab stays in-bar and the bar is not aria-hidden while focused.
  // Host-element focus still requires `:focus-visible` so mouse clicks on the
  // element do not leave the bar stuck open. Focusing a fixed portaled button
  // does not scroll stMain, so bring the reference into view when focus lands
  // on the bar itself.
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
      if (isInFloatingToolbar(event.target)) {
        setIsFocusWithin(true)
        setIsKeyboardInToolbar(true)
        // Scroll only for keyboard focus. Mouse focus on mousedown must not
        // move the fixed toolbar before mouseup (dropped Download / Fullscreen).
        if (isFocusVisibleTarget(event.target)) {
          elementRef.current?.scrollIntoView({
            block: "nearest",
            inline: "nearest",
          })
        }
        return
      }
      if (!isFocusVisibleTarget(event.target)) {
        return
      }
      setIsFocusWithin(true)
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

  const isClipped = isShown && middlewareData.hide?.referenceHidden === true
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

  // Follow ancestor state that changes without remounting the bar:
  // - an expanded fullscreen frame (the bar stacks above it), and
  // - an inert or aria-hidden ancestor (e.g. the page behind an open
  //   `st.dialog`), which the portaled bar mirrors. aria-hidden must not make
  //   the bar inert: a menu opened from the bar hides the page this way, and
  //   returns focus to its button when it closes.
  useEffect(() => {
    const element = elementRef.current
    if (!element) {
      return undefined
    }
    const syncAncestorState = (): void => {
      setIsInExpandedFullscreen(isUnderExpandedFullscreen(element))
      setIsReferenceInert(element.closest("[inert]") !== null)
      setIsReferenceAriaHidden(
        element.closest('[aria-hidden="true"]') !== null
      )
    }
    syncAncestorState()
    const observer = new MutationObserver(syncAncestorState)
    let node: Node | null = element
    while (node) {
      if (node instanceof Element) {
        observer.observe(node, {
          attributes: true,
          attributeFilter: [FULL_SCREEN_EXPANDED_ATTR, "inert", "aria-hidden"],
        })
      }
      node = node.parentNode
    }
    return () => observer.disconnect()
  }, [])

  // Stack the bar with its surroundings:
  // - dialogs, popovers, expanded fullscreen: `popup` (above the frame)
  // - sidebar: `header + 2`, one above `StyledSidebar` (`header + 1`)
  // - `st.bottom`: `bottom`, the same layer; the portal comes later in the DOM
  // - main page: `priority`, below the app header and `st.bottom`
  const shownZIndex = isAboveAppChrome
    ? theme.zIndices.popup
    : isInSidebar
      ? theme.zIndices.header + 2
      : isInBottom
        ? theme.zIndices.bottom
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

  // Initialize button tab indices when the portal attaches (the tab-index
  // effect can run before the node exists). The tabbable state is read from a
  // ref so this callback stays stable as focus enters or leaves the bar.
  const setFloatingRef = useCallback(
    (node: HTMLDivElement | null): void => {
      refs.setFloating(node)
      applyToolbarButtonTabIndices(node, isKeyboardInToolbarRef.current)
    },
    [refs, applyToolbarButtonTabIndices]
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

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent): void => {
      if (event.key === "Tab") {
        lastTabDirectionRef.current = event.shiftKey ? "backward" : "forward"
      }
    }
    document.addEventListener("keydown", handleKeyDown, true)
    return () => document.removeEventListener("keydown", handleKeyDown, true)
  }, [])

  const leaveToolbar = (): void => {
    setIsFocusWithin(false)
    setIsKeyboardInToolbar(false)
  }

  // Keep portaled buttons out of the tab order until focus enters the bar
  // through the entry tab stop or lands on a bar button. Mouse clicks still
  // work while hover or lock shows the bar.
  useEffect(() => {
    applyToolbarButtonTabIndices(refs.floating.current, isKeyboardInToolbar)
  }, [
    isKeyboardInToolbar,
    children,
    hasSize,
    refs.floating,
    applyToolbarButtonTabIndices,
  ])

  // The portal can unmount without a `focusout`: a focused action may be
  // removed (e.g. Clear selection), or the host may shrink to zero size. Drop
  // keyboard-in-toolbar state so remaining buttons don't sit in document-end
  // tab order. Skip while focus is still on the entry tab stop (activation
  // focuses a button on a microtask).
  useEffect(() => {
    if (!isKeyboardInToolbar) {
      return
    }
    const root = refs.floating.current
    const active = document.activeElement
    if (root?.contains(active) === true) {
      return
    }
    if (active === entryTabStopRef.current) {
      return
    }
    leaveToolbar()
  }, [children, hasSize, isKeyboardInToolbar, refs.floating])

  const activateToolbarFromEntryTabStop = (which: "first" | "last"): void => {
    setIsFocusWithin(true)
    setIsKeyboardInToolbar(true)
    queueMicrotask(() => {
      focusToolbarButton(which)
    })
  }

  // The entry tab stop holds the bar's place in the tab order, next to the
  // element, and forwards focus right away: Tab enters the first action,
  // Shift+Tab the last. Leaving the bar moves focus to the adjacent in-tree
  // control, or blurs at the start of the page.
  const handleEntryTabStopFocus = (
    event: ReactFocusEvent<HTMLButtonElement>
  ): void => {
    if (!isFocusVisibleTarget(event.target)) {
      // Leave focus for a following click (screen-reader / mouse activate).
      return
    }
    activateToolbarFromEntryTabStop(
      lastTabDirectionRef.current === "backward" ? "last" : "first"
    )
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
      const next = findAdjacentTabbable(entryTabStopRef.current, 1)
      if (!next) {
        // No further control: let the browser leave without clearing focus.
        return
      }
      event.preventDefault()
      leaveToolbar()
      next.focus()
    } else if (event.shiftKey && index === 0) {
      // Always preventDefault: portaled buttons sit at document end, so native
      // Shift+Tab would jump via portal order instead of the in-tree sequence.
      const prev = findAdjacentTabbable(entryTabStopRef.current, -1)
      event.preventDefault()
      leaveToolbar()
      if (prev) {
        prev.focus()
      } else {
        active.blur()
      }
    }
  }

  // Keep the bar mounted while the element has size and at least one action.
  // A bar with no actions renders neither the entry tab stop nor the portal.
  return (
    <>
      {/* In-tree marker: its parent is the element the bar is positioned beside and hovered with. */}
      <span
        ref={anchorRef}
        data-testid="stElementToolbarAnchor"
        data-st-toolbar-id={toolbarId}
      />
      {hasSize && hasActions && (
        <>
          {/*
            A focusable button holds the bar's tab stop at the element's place
            in the tab order. On focus it forwards to a real toolbar action.
          */}
          <StyledToolbarEntryTabStop
            type="button"
            ref={entryTabStopRef}
            tabIndex={isKeyboardInToolbar ? -1 : 0}
            aria-label={toolbarActionAriaLabel("Show toolbar", labelContext)}
            data-st-toolbar-tabstop="entry"
            data-st-toolbar-id={toolbarId}
            onFocus={handleEntryTabStopFocus}
            onClick={() => activateToolbarFromEntryTabStop("first")}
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
              // The shared portal counts as an overlay, but this bar belongs to
              // its element: using a page element's bar must dismiss an open
              // `st.popover`, like any other click on the page.
              data-st-overlay-root={String(isInOverlayRoot)}
              isBeside
              // Hide a bar whose element is clipped. While focus is in the bar,
              // hide it through its opacity instead of `visibility`, which would
              // drop the focus.
              isShown={isShown && !(isClipped && isKeyboardInToolbar)}
              onKeyDown={handleToolbarKeyDown}
              // Keep the focused bar exposed even if hover/lock would hide it. A
              // hidden bar is not inert: when a menu opened from it closes, the
              // bar can hide before focus returns to its button.
              aria-hidden={
                isReferenceAriaHidden ||
                (!isShown && !isKeyboardInToolbar) ||
                undefined
              }
              // Pass `inert=""` rather than `true`: React 18 drops an unknown boolean prop.
              inert={isReferenceInert ? "" : undefined}
              style={{
                ...floatingStyles,
                zIndex: shownZIndex,
                visibility:
                  isClipped && !isKeyboardInToolbar ? "hidden" : "visible",
              }}
            >
              <BesideToolbarTooltipContext.Provider value={tooltipSide}>
                <StyledToolbar
                  // Vertical beside the element; horizontal in fullscreen.
                  isVertical={!isInExpandedFullscreen}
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
