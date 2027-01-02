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
  type CSSProperties,
  memo,
  type MutableRefObject,
  type ReactElement,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
} from "react"

import {
  type Placement as FloatingPlacement,
  FloatingPortal,
  hide,
  size,
} from "@floating-ui/react"
import { useFocusWithin } from "react-aria"
// isFocusVisible has no public export. This private path is the module React
// Aria's FocusScope and tooltip already use, so they share one modality state.
import { isFocusVisible } from "react-aria/private/interactions/useFocusVisible"
import { TooltipTriggerStateContext } from "react-aria-components"
import {
  type TooltipTriggerState,
  useTooltipTriggerState,
} from "react-stately"

import { FLOATING_OVERLAY_PORTAL_ID } from "~lib/components/core/Portal/constants"
import {
  SHIFT_VIEWPORT_PADDING,
  useFloatingOverlay,
} from "~lib/hooks/useFloatingOverlay"
import useTimeout from "~lib/hooks/useTimeout"

import {
  StyledTooltip,
  StyledTooltipContentWrapper,
} from "./styled-components"

export enum Placement {
  AUTO = "auto",
  TOP_LEFT = "topLeft",
  TOP = "top",
  TOP_RIGHT = "topRight",
  RIGHT_TOP = "rightTop",
  RIGHT = "right",
  RIGHT_BOTTOM = "rightBottom",
  BOTTOM_RIGHT = "bottomRight",
  BOTTOM = "bottom",
  BOTTOM_LEFT = "bottomLeft",
  LEFT_BOTTOM = "leftBottom",
  LEFT = "left",
  LEFT_TOP = "leftTop",
}

/** Maps Streamlit's Placement enum to Floating UI placement strings. */
const FLOATING_UI_PLACEMENT: Record<Placement, FloatingPlacement> = {
  [Placement.AUTO]: "top",
  [Placement.TOP]: "top",
  [Placement.TOP_LEFT]: "top-start",
  [Placement.TOP_RIGHT]: "top-end",
  [Placement.BOTTOM]: "bottom",
  [Placement.BOTTOM_LEFT]: "bottom-start",
  [Placement.BOTTOM_RIGHT]: "bottom-end",
  [Placement.LEFT]: "left",
  [Placement.LEFT_TOP]: "left-start",
  [Placement.LEFT_BOTTOM]: "left-end",
  [Placement.RIGHT]: "right",
  [Placement.RIGHT_TOP]: "right-start",
  [Placement.RIGHT_BOTTOM]: "right-end",
}

export interface TooltipProps {
  content: ReactNode
  placement: Placement
  children: ReactNode
  inline?: boolean
  style?: CSSProperties
  onMouseEnterDelay?: number
  closeDelay?: number
  containerWidth?: boolean
  constrainWidth?: boolean
  error?: boolean
  dismissOnClick?: boolean
  interactive?: boolean
  /**
   * Hide the popup from assistive tech and leave the trigger without an
   * aria-describedby that points at it. Use when the trigger already
   * references the same text as its accessible description, so focus
   * announces it once.
   */
  hideFromAssistiveTech?: boolean
  /**
   * Whether a touch press opens the tooltip. Set to false where a tap
   * activates the trigger, such as a navigation link.
   */
  openOnTouch?: boolean
  /**
   * Cap the popup's width to the viewport space on its side, so long content
   * wraps instead of running off screen. Needed for left or right placements,
   * where shift cannot move a too-wide popup back on screen.
   */
  fitAvailableWidth?: boolean
  /**
   * Wait the full `onMouseEnterDelay` each time hover opens the tooltip. By
   * default, hover opens it right away while another tooltip is open or has just
   * closed.
   */
  alwaysDelayHover?: boolean
}

/** Shared ref to the trigger's DOM element, readable inside the tooltip portal. */
const TriggerRefContext = createContext<MutableRefObject<Element | null>>({
  current: null,
})
TriggerRefContext.displayName = "TriggerRefContext"

/** Callback ref context — TriggerArea calls this to register the DOM node. */
const SetTriggerRefContext = createContext<
  ((node: Element | null) => void) | null
>(null)
SetTriggerRefContext.displayName = "SetTriggerRefContext"

const HIDE_MIDDLEWARE = [hide({ strategy: "referenceHidden" })]

/** `HIDE_MIDDLEWARE` plus a width cap; see `fitAvailableWidth`. */
const FIT_AVAILABLE_WIDTH_MIDDLEWARE = [
  size({
    padding: SHIFT_VIEWPORT_PADDING,
    apply({ availableWidth, elements }) {
      elements.floating.style.maxWidth = `${Math.max(0, availableWidth)}px`
    },
  }),
  ...HIDE_MIDDLEWARE,
]

interface TooltipStateOptions {
  delay: number
  closeDelay: number
  alwaysDelayHover: boolean
}

/**
 * React Aria's tooltip state, with an option to always wait the full hover delay.
 *
 * React Aria skips the hover delay while any tooltip is open or has just
 * closed, and when the pointer returns to a trigger within `closeDelay`. With
 * `alwaysDelayHover`, this hook times each new hover itself, so neither shortcut
 * can skip the delay. If the tooltip is still open when the pointer returns, it
 * stays open.
 */
function useTooltipState({
  delay,
  closeDelay,
  alwaysDelayHover,
}: TooltipStateOptions): TooltipTriggerState {
  const state = useTooltipTriggerState({ delay, closeDelay })
  const { clear: cancelOpen, restart: scheduleOpen } = useTimeout(
    () => state.open(true),
    delay,
    { autoStart: false }
  )

  if (!alwaysDelayHover) return state

  return {
    ...state,
    open(immediate = false) {
      // Opening an already open tooltip cancels its pending close.
      if (immediate || state.isOpen) {
        cancelOpen()
        state.open(true)
      } else {
        scheduleOpen()
      }
    },
    close(immediate) {
      cancelOpen()
      state.close(immediate)
    },
  }
}

interface TriggerAreaProps {
  tag: "div" | "span"
  style: CSSProperties
  testId: string
  className: string
  ariaDescribedBy: string | undefined
  disabled: boolean
  dismissOnClick: boolean
  closeImmediatelyOnPointerLeave: boolean
  openOnTouch: boolean
  children: ReactNode
}

/**
 * TriggerArea renders the hoverable/focusable wrapper that activates the tooltip.
 *
 * Hover: onPointerEnter/Leave call state.open(false)/close(false) which use the
 * delay configured on useTooltipState. With `openOnTouch` false, a touch
 * pointer does not open it.
 *
 * Focus: useFocusWithin closes the tooltip when focus leaves the trigger. When
 * focus enters, it opens the tooltip immediately only if:
 * - React Aria reports visible focus (keyboard or screen reader, including a
 *   dialog restoring focus after Escape), or
 * - `openOnTouch` is true and a touch tap on the trigger moved focus there.
 * Like React Aria's useTooltipTrigger, focus from a mouse click, or restored
 * after a mouse close, leaves the tooltip to hover.
 *
 * onPointerLeave does not close a tooltip that focus opened. This keeps a
 * keyboard user's tooltip open when a mouse passes over the trigger, and keeps
 * a tapped tooltip open when the touch pointer leaves on release.
 */
function TriggerArea({
  tag: Tag,
  style,
  testId,
  className,
  ariaDescribedBy,
  disabled,
  dismissOnClick,
  closeImmediatelyOnPointerLeave,
  openOnTouch,
  children,
}: TriggerAreaProps): ReactElement {
  const state = useContext(TooltipTriggerStateContext)
  const triggerRef = useContext(TriggerRefContext)
  const setTriggerRef = useContext(SetTriggerRefContext)
  /** True when keyboard, screen reader, or touch focus keeps the tooltip open. */
  const isHeldOpenByFocusRef = useRef(false)
  /**
   * Pointer type of the current press on this trigger. Tells a touch tap's focus
   * apart from a later focus restore. Cleared on click, pointercancel, and blur.
   */
  const pointerDownTypeRef = useRef<string | null>(null)

  const mergedRef = useCallback(
    (node: HTMLDivElement | null): void => {
      triggerRef.current = node
      setTriggerRef?.(node)
    },
    [triggerRef, setTriggerRef]
  )

  const { focusWithinProps } = useFocusWithin({
    onFocusWithin() {
      // isFocusVisible() is false after a touch tap, so check this trigger's
      // own pointerdown. React Aria's global pointer type won't do: a tap on a
      // dialog's close button also sets it.
      isHeldOpenByFocusRef.current =
        !disabled &&
        (isFocusVisible() ||
          (openOnTouch && pointerDownTypeRef.current === "touch"))
      if (isHeldOpenByFocusRef.current) state?.open(true)
    },
    onBlurWithin() {
      isHeldOpenByFocusRef.current = false
      pointerDownTypeRef.current = null
      state?.close(true)
    },
  })

  return (
    <Tag
      ref={mergedRef}
      style={style}
      data-testid={testId}
      className={className}
      aria-describedby={ariaDescribedBy}
      onPointerEnter={e => {
        if (!disabled && (openOnTouch || e.pointerType !== "touch")) {
          state?.open(false)
        }
      }}
      onPointerLeave={() => {
        if (!isHeldOpenByFocusRef.current) {
          state?.close(closeImmediatelyOnPointerLeave)
        }
      }}
      onPointerDownCapture={e => {
        // Capture phase, because React Aria press handlers in children stop
        // pointerdown propagation.
        pointerDownTypeRef.current = e.pointerType
      }}
      onPointerCancelCapture={() => {
        pointerDownTypeRef.current = null
      }}
      onClickCapture={() => {
        // A tap focuses the trigger before its click, so onFocusWithin has
        // already read the pointer type. A WebKit tap doesn't focus the button,
        // and this clear stops a later focus restore from counting as that tap.
        pointerDownTypeRef.current = null
        if (dismissOnClick) {
          state?.close(true)
        }
      }}
      {...focusWithinProps}
    >
      {children}
    </Tag>
  )
}

function Tooltip({
  content,
  placement,
  children,
  inline = false,
  style,
  onMouseEnterDelay,
  closeDelay,
  containerWidth = false,
  constrainWidth = false,
  error = false,
  dismissOnClick = false,
  interactive = true,
  hideFromAssistiveTech = false,
  openOnTouch = true,
  fitAvailableWidth = false,
  alwaysDelayHover = false,
}: TooltipProps): ReactElement {
  const triggerRef = useRef<Element | null>(null)
  const tooltipId = useId()

  const state = useTooltipState({
    delay: onMouseEnterDelay ?? 200,
    closeDelay: closeDelay ?? 300,
    alwaysDelayHover,
  })
  // eslint-disable-next-line @typescript-eslint/strict-boolean-expressions -- `content` is a ReactNode; empty content (null, "", false) disables the tooltip
  const isDisabled = !content

  // Stable ref so effects always call close() on the latest state without
  // re-subscribing listeners on every render (useTooltipState returns
  // a new object reference each render).
  const stateRef = useRef(state)
  stateRef.current = state

  useEffect(() => {
    if (isDisabled) {
      stateRef.current.close(true)
    }
  }, [isDisabled])

  // Floating UI owns positioning and scroll-tracking. The tooltip is portaled
  // into the shared overlay host so overflow or transform ancestors cannot
  // clip it, and so an open dialog does not mark it inert.
  const {
    floatingStyles,
    middlewareData,
    isPositioned,
    setFloating,
    setReference,
  } = useFloatingOverlay({
    open: state.isOpen,
    placement: FLOATING_UI_PLACEMENT[placement],
    offsetPx: 10,
    extraMiddleware: fitAvailableWidth
      ? FIT_AVAILABLE_WIDTH_MIDDLEWARE
      : HIDE_MIDDLEWARE,
  })

  // Close the tooltip when its trigger scrolls out of view, but only if the
  // trigger has been in view since the tooltip opened. WebKit fires focus before
  // it scrolls the trigger into view, so the trigger can start off-screen.
  const referenceHidden = middlewareData.hide?.referenceHidden ?? false
  const hasTriggerBeenInViewRef = useRef(false)
  useEffect(() => {
    if (!isPositioned) {
      // Floating UI's visibility result is empty or stale until its first
      // layout pass, so wait for it. This also resets tracking on close.
      hasTriggerBeenInViewRef.current = false
      return
    }
    if (!referenceHidden) {
      hasTriggerBeenInViewRef.current = true
      return
    }
    if (hasTriggerBeenInViewRef.current && triggerRef.current) {
      // Skip zero-size triggers (e.g. JSDOM), which the hide middleware always
      // reports as hidden because they have no layout.
      // eslint-disable-next-line streamlit-custom/no-force-reflow-access
      const rect = triggerRef.current.getBoundingClientRect()
      if (rect.width > 0 || rect.height > 0) {
        stateRef.current.close(true)
      }
    }
  }, [isPositioned, referenceHidden])

  // Callback ref that TriggerArea calls to register the trigger DOM node with
  // both the local triggerRef (for referenceHidden check) and Floating UI.
  const setReferenceRef = useCallback(
    (node: Element | null): void => {
      setReference(node)
      triggerRef.current = node
    },
    [setReference]
  )

  // Close the tooltip on Escape and call preventDefault() so an enclosing
  // overlay (such as the overlay sidebar) doesn't also close, while letting the
  // event propagate so other handlers (such as the textarea in glide-data-grid)
  // still see it. React Aria's useTooltipTrigger would stop propagation, so we
  // manage the state ourselves.
  useEffect(() => {
    if (!state.isOpen) return

    const onEscape = (e: KeyboardEvent): void => {
      // Escape that cancels an IME composition belongs to the input method.
      if (e.key === "Escape" && !e.isComposing) {
        e.preventDefault()
        stateRef.current.close(true)
      }
    }

    document.addEventListener("keydown", onEscape, true)
    return () => document.removeEventListener("keydown", onEscape, true)
  }, [state.isOpen])

  return (
    <TooltipTriggerStateContext.Provider value={state}>
      <TriggerRefContext.Provider value={triggerRef}>
        <SetTriggerRefContext.Provider value={setReferenceRef}>
          <TriggerArea
            tag={inline ? "span" : "div"}
            style={{
              display: "flex",
              flexDirection: "row",
              justifyContent: inline ? "flex-end" : "",
              width: containerWidth ? "100%" : "auto",
              // Opt-in: cap and allow shrinking so a flex-item trigger
              // (e.g. badge+help) can ellipsize instead of growing to content.
              ...(constrainWidth
                ? { maxWidth: "100%", minWidth: 0 }
                : undefined),
              ...style,
            }}
            testId={
              error ? "stTooltipErrorHoverTarget" : "stTooltipHoverTarget"
            }
            className={
              error ? "stTooltipErrorHoverTarget" : "stTooltipHoverTarget"
            }
            ariaDescribedBy={
              !isDisabled && state.isOpen && !hideFromAssistiveTech
                ? tooltipId
                : undefined
            }
            disabled={isDisabled}
            dismissOnClick={dismissOnClick}
            closeImmediatelyOnPointerLeave={closeDelay === 0}
            openOnTouch={openOnTouch}
          >
            {children}
          </TriggerArea>
          {/*
            Disable FloatingPortal's tab-order guards. They set tabindex="-1"
            on portal content whenever focus leaves it, which would strip
            links in help text out of the tab order.
          */}
          {!isDisabled && state.isOpen ? (
            <FloatingPortal
              id={FLOATING_OVERLAY_PORTAL_ID}
              preserveTabOrder={false}
            >
              <StyledTooltip
                ref={setFloating}
                id={tooltipId}
                role={hideFromAssistiveTech ? undefined : "tooltip"}
                aria-hidden={hideFromAssistiveTech ? true : undefined}
                style={floatingStyles}
              >
                <StyledTooltipContentWrapper
                  className={
                    error ? "stTooltipErrorContent" : "stTooltipContent"
                  }
                  data-testid={
                    error ? "stTooltipErrorContent" : "stTooltipContent"
                  }
                  onPointerEnter={() => {
                    if (interactive) {
                      state.open(true)
                    }
                  }}
                  onPointerLeave={() => state.close(!interactive)}
                >
                  {content}
                </StyledTooltipContentWrapper>
              </StyledTooltip>
            </FloatingPortal>
          ) : null}
        </SetTriggerRefContext.Provider>
      </TriggerRefContext.Provider>
    </TooltipTriggerStateContext.Provider>
  )
}

export default memo(Tooltip)
