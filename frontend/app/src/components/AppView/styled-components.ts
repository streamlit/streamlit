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

import styled, { type CSSObject } from "@emotion/styled"

import {
  type EmotionTheme,
  getBareEmbedOverlayToolbarPadding,
} from "@streamlit/lib"

export const StyledAppViewContainer = styled.div({
  display: "flex",
  flexDirection: "row",
  justifyContent: "flex-start",
  alignItems: "stretch",
  alignContent: "flex-start",
  position: "absolute",
  top: 0,
  left: 0,
  right: 0,
  bottom: 0,
  overflow: "hidden",

  "@media print": {
    // Keep the sidebar beside the page, and let the row grow past one
    // screen so the sidebar is not clipped to the viewport.
    position: "static",
    height: "auto",
    alignItems: "flex-start",
    // print multiple pages if app is scrollable in Safari
    overflow: "visible",
  },
})

/* eslint-disable streamlit-custom/no-hardcoded-theme-values --
 * The unfocused clip pattern needs literal px values. Focused styles use theme tokens.
 */
/**
 * Visually hidden until keyboard focus, then shown above app chrome so users
 * can bypass repeated header/sidebar controls (WCAG 2.4.1).
 */
export const StyledSkipToContentLink = styled.a(({ theme }) => ({
  position: "absolute",
  width: "1px",
  height: "1px",
  padding: 0,
  margin: "-1px",
  overflow: "hidden",
  clipPath: "inset(50%)",
  whiteSpace: "nowrap",
  border: 0,

  "&:focus-visible": {
    position: "fixed",
    top: theme.spacing.sm,
    left: theme.spacing.sm,
    width: "auto",
    height: "auto",
    margin: 0,
    padding: `${theme.spacing.sm} ${theme.spacing.md}`,
    overflow: "visible",
    clipPath: "none",
    whiteSpace: "normal",
    zIndex: theme.zIndices.popup,
    backgroundColor: theme.colors.bgColor,
    color: theme.colors.bodyText,
    borderRadius: theme.radii.default,
    textDecoration: "none",
    fontSize: theme.fontSizes.sm,
    fontWeight: theme.fontWeights.bold,
    fontFamily: theme.genericFonts.bodyFont,
    outline: "none",
    boxShadow: theme.shadows.focusRing,
  },

  "@media print": {
    display: "none",
  },
}))
/* eslint-enable streamlit-custom/no-hardcoded-theme-values */

/**
 * CSS custom property on the main scroll container that holds the height of
 * the sticky bottom container. Set by `useStickyBottomHeight`.
 */
export const STICKY_BOTTOM_HEIGHT_PROPERTY = "--st-sticky-bottom-height"

interface StyledAppViewMainProps {
  isEmbedded: boolean
  disableScrolling: boolean
  /** Declared here because @types/react omits the `inert` HTML attribute. */
  inert?: "" | undefined
}

export const StyledAppViewMain = styled.main<StyledAppViewMainProps>(
  ({ disableScrolling, theme }) => {
    // Visible scrollport below the absolutely positioned header.
    const focusRingHeight = `calc(100dvh - ${theme.sizes.headerHeight})`

    return {
      display: "flex",
      flexDirection: "column",
      width: theme.sizes.full,
      overflow: disableScrolling ? "hidden" : "auto",
      alignItems: "center",
      height: `100dvh`,

      // Keep keyboard-focused widgets below the header (WCAG 2.4.11). The
      // header overlays this scrollport, so the browser treats a widget behind
      // it as visible and skips scrolling. Container scroll-padding would also
      // shift every scrollIntoView call, such as floating toolbar repositioning.
      // The sticky bottom container overlays the scrollport the same way, so
      // the bottom margin is its measured height (zero without one).
      // Some browsers scroll a focused text control to its caret and ignore
      // both margins: WebKit for text and number inputs, text areas,
      // selectboxes and multiselects, and Chromium for some text areas.
      // Known limitation: a margin applies to every scrollable ancestor, so
      // focus scrolling inside a short fixed-height st.container also reserves
      // the bottom container's height, although nothing covers that
      // container's bottom edge. Resetting it in nested containers would bring
      // the bug back for containers that sit behind the bottom container.
      "& :focus-visible": {
        scrollMarginTop: theme.sizes.headerHeight,
        scrollMarginBottom: `var(${STICKY_BOTTOM_HEIGHT_PROPERTY}, 0px)`,
      },

      "&:focus": {
        outline: "none",
      },

      // Inset ring frames the area below the absolutely positioned header.
      // Use the muted ring because stMain is a scroll region, not an actionable control.
      // Sticky + negative margin pins the ring to the scrollport so it does not
      // scroll away with content. Stacked above the sticky bottom container (for
      // example the chat input). The header is a sibling and still paints over the top.
      "&:focus-visible::before": {
        content: '""',
        pointerEvents: "none",
        position: "sticky",
        top: theme.sizes.headerHeight,
        flexShrink: 0,
        alignSelf: "stretch",
        width: theme.sizes.full,
        height: focusRingHeight,
        marginBottom: `calc(-1 * (${focusRingHeight}))`,
        zIndex: theme.zIndices.bottom + 1,
        boxShadow: `inset ${theme.shadows.focusRingMuted}`,
      },

      // Added so sidebar overlays main app content on
      // smaller screen sizes, except when printing
      "@media not print": {
        [`@media (max-width: ${theme.breakpoints.md})`]: {
          position: "absolute",
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          height: `100dvh`,
        },
      },

      "@media print": {
        // print multiple pages if app is scrollable in Safari
        overflow: "visible",
        height: "auto",
        "&:focus-visible::before": {
          content: "none",
        },
      },
    }
  }
)

export const StyledStickyBottomContainer = styled.div(({ theme }) => ({
  position: "sticky",
  left: 0,
  bottom: 0,
  width: "100%",
  zIndex: theme.zIndices.bottom,

  // Widgets in this container are already pinned to the bottom of the
  // scrollport, so reset the margin that keeps main-area widgets clear of it.
  // The doubled selector outranks the main container's.
  "&& :focus-visible": {
    scrollMarginBottom: 0,
  },

  // move the bottom container to the end of pages in print-mode so that nothing
  // (e.g. a floating chat-input) overlays the actual app content
  "@media print": {
    position: "static",
  },
}))

export const StyledInnerBottomContainer = styled.div(({ theme }) => ({
  position: "relative",
  bottom: 0,
  width: "100%",
  minWidth: "100%",
  backgroundColor: theme.colors.bgColor,
  display: "flex",
  flexDirection: "column",
  alignItems: "center",
}))

/**
 * Adds the CSS query for wide mode.
 */
const applyWideModePadding = (theme: EmotionTheme): CSSObject => {
  return {
    // Increase side padding, if layout = wide and the screen is wide enough
    // The calculation is used to make sure that wide mode always has the same or larger
    // content compared to centered mode.
    [`@media (min-width: calc(${theme.sizes.contentMaxWidth} + 2 * (${theme.sizes.wideSidePadding} - ${theme.spacing.lg})))`]:
      {
        paddingLeft: theme.sizes.wideSidePadding,
        paddingRight: theme.sizes.wideSidePadding,
      },
    minWidth: "auto",
    maxWidth: "initial",
  }
}

interface StyledAppViewBlockContainerProps {
  isWideMode: boolean
  hasBottom: boolean
  showPadding: boolean
  hasHeader: boolean
  showToolbar: boolean
  hasTopNav: boolean
  hasSidebar: boolean
  embedded: boolean
}

export const StyledAppViewBlockContainer =
  styled.div<StyledAppViewBlockContainerProps>(
    ({
      hasBottom,
      isWideMode,
      showPadding,
      hasHeader,
      showToolbar,
      hasTopNav,
      hasSidebar,
      embedded,
      theme,
    }) => {
      // Clears the first element's overlay toolbar in a bare embed / print.
      // Derived from the same button-min + padding formula as the toolbar's
      // getOverlayToolbarTopDistance, so the gap holds at every supported
      // baseFontSize.
      const littlePadding = getBareEmbedOverlayToolbarPadding(theme)

      // Top padding logic per specification:
      let topPadding: string
      let printPaddingTop: string

      const configuredPaddingTop = theme.paddingTop

      if (configuredPaddingTop !== undefined) {
        // Configured value is the gap below the header. Add headerHeight when
        // a header is shown so content clears the overlay. Embed options leave
        // that value as-is; print uses the configured gap alone.
        topPadding = hasHeader
          ? `calc(${theme.sizes.headerHeight} + ${configuredPaddingTop})`
          : configuredPaddingTop
        printPaddingTop = configuredPaddingTop
      } else {
        // Unset: use the built-in spacing, which varies with embed options.
        if (!embedded) {
          // Non-embedded apps always get 6rem or 8rem
          topPadding = hasTopNav ? "8rem" : "6rem"
        } else if (showPadding || showToolbar) {
          // 6rem if embedded with show_padding or show_toolbar
          topPadding = "6rem"
        } else if (hasHeader || hasSidebar) {
          // 4.5rem if embedded with header but no padding/toolbar
          topPadding = "4.5rem"
        } else {
          topPadding = littlePadding
        }
        printPaddingTop = littlePadding
      }

      // Configured value replaces the aesthetic inset regardless of
      // showPadding / hasBottom. Unset keeps the built-in spacing.
      const bottomPadding =
        theme.paddingBottom ??
        (showPadding && !hasBottom ? "10rem" : theme.spacing.lg)

      return {
        width: theme.sizes.full,
        paddingLeft: theme.spacing.lg,
        paddingRight: theme.spacing.lg,
        paddingTop: topPadding,
        paddingBottom: bottomPadding,
        maxWidth: theme.sizes.contentMaxWidth,
        ...(isWideMode && applyWideModePadding(theme)),
        [`@media print`]: {
          paddingTop: printPaddingTop,
        },
      }
    }
  )

export const StyledSidebarBlockContainer = styled.div(({ theme }) => {
  return {
    width: theme.sizes.full,
  }
})

export const StyledEventBlockContainer = styled.div({
  display: "none",
})

interface StyledBottomBlockContainerProps {
  isWideMode: boolean
  showPadding: boolean
}

export const StyledBottomBlockContainer =
  styled.div<StyledBottomBlockContainerProps>(
    ({ isWideMode, showPadding, theme }) => {
      return {
        width: theme.sizes.full,
        paddingLeft: theme.spacing.lg,
        paddingRight: theme.spacing.lg,
        paddingTop: theme.spacing.lg,
        paddingBottom: showPadding
          ? theme.sizes.appDefaultBottomPadding
          : theme.spacing.threeXL,
        maxWidth: theme.sizes.contentMaxWidth,
        ...(isWideMode && applyWideModePadding(theme)),
        [`@media print`]: {
          paddingTop: theme.spacing.none,
        },
      }
    }
  )

export const StyledAppViewBlockSpacer = styled.div(({ theme }) => {
  return {
    width: theme.sizes.full,
    flexGrow: 1,
  }
})

export const StyledIFrameResizerAnchor = styled.div(({ theme }) => ({
  position: "relative",
  bottom: theme.spacing.none,
}))

export const StyledMainContent = styled.div(({ theme }) => ({
  width: theme.sizes.full,
  minWidth: 0,
  height: `100dvh`,

  "@media print": {
    height: "auto",
  },

  // Apply relative positioning only on desktop to fix header positioning when sidebar opens.
  // On mobile, relative positioning is omitted to allow the sidebar to properly overlay
  // the app content for st.navigation(position='top') functionality (#11349).
  // Without this conditional positioning, the sidebar would overlap the top navigation
  // when opened on desktop devices.
  [`@media (min-width: ${theme.breakpoints.md})`]: {
    position: "relative",
  },
}))

/**
 * Fixed top-right anchor for the framework "install skills" nudge, pinned just
 * below the header at the same right edge as the toast region. The toast region
 * (which portals to the document body and is positioned independently) is
 * pushed down by this nudge's measured height in ``AppView`` so app toasts
 * stack beneath the persistent nudge rather than overlapping it.
 */
export const StyledSkillsNudgeAnchor = styled.div(({ theme }) => ({
  position: "fixed",
  top: theme.sizes.headerHeight,
  right: 0,
  display: "flex",
  flexDirection: "column",
  alignItems: "flex-end",
  zIndex: theme.zIndices.toast,
  marginLeft: theme.spacing.lg,
  marginRight: theme.spacing.lg,
}))
