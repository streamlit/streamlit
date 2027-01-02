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

import styled from "@emotion/styled"

import { MARKDOWN_ELLIPSIS_CLASS } from "~lib/hooks/useLabelTitleTooltip"
import { STALE_TRANSITION_PARAMS } from "~lib/theme/consts"
import { hasLightBackgroundColor } from "~lib/theme/getColors"

const ELLIPSIS_SELECTOR = `.${MARKDOWN_ELLIPSIS_CLASS}`

interface StyledCardProps {
  hasBorder: boolean
  isElevated: boolean
  isStale: boolean
  /** Whether to paint the scoped background: the scope sets a background color or an explicit base. */
  paintsBackground: boolean
  /** Whether to paint the scoped text color: the scope sets a text color or paints a background. */
  paintsText: boolean
}

/**
 * The card surface. It deliberately sets no `transform`, `filter`, `contain`,
 * or `z-index`: a stacking context here would trap the fixed-position
 * fullscreen view of the elements inside the card.
 */
export const StyledCard = styled.div<StyledCardProps>(
  ({
    theme,
    hasBorder,
    isElevated,
    isStale,
    paintsBackground,
    paintsText,
  }) => {
    // A scoped background is a surface too, so its content is inset like an
    // outlined card's instead of touching the painted edge.
    const hasSurface = hasBorder || isElevated || paintsBackground
    return {
      boxSizing: "border-box",
      display: "flex",
      flexDirection: "column",
      gap: theme.spacing.lg,
      // Fills the layout wrapper, which owns the card's width and height.
      flex: "1 1 auto",
      width: "100%",
      minWidth: 0,
      minHeight: 0,
      ...(hasSurface && {
        borderRadius: theme.radii.default,
        // Matches the padding of st.container(border=True).
        padding: `calc(${theme.spacing.lg} - ${theme.sizes.borderWidth})`,
        border: `${theme.sizes.borderWidth} solid ${
          hasBorder ? theme.colors.borderColor : "transparent"
        }`,
      }),
      // A scoped theme paints its own surface, as a themed container does.
      ...(paintsBackground && {
        backgroundColor: theme.colors.bgColor,
        colorScheme: hasLightBackgroundColor(theme) ? "light" : "dark",
      }),
      ...(paintsText && { color: theme.colors.bodyText }),
      // Paints the raised surface. In dark themes, Card provides a lightened
      // bgColor unless the card's scope sets its own background color.
      ...(isElevated && {
        boxShadow: theme.shadows.card,
        backgroundColor: theme.colors.bgColor,
      }),
      ...(isStale && {
        ...(hasBorder && { borderColor: theme.colors.borderColorLight }),
        transition: `border ${STALE_TRANSITION_PARAMS}`,
      }),
    }
  }
)

/** Title cluster on the left, `header_extras` on the right. */
export const StyledCardHeader = styled.div(({ theme }) => ({
  display: "flex",
  flexWrap: "wrap",
  alignItems: "flex-start",
  // Pack the title to the left; `header_extras` uses margin-left: auto.
  justifyContent: "flex-start",
  columnGap: theme.spacing.sm,
  rowGap: theme.spacing.sm,
  // The header keeps its height when the card has a fixed height.
  flexShrink: 0,
  minWidth: 0,
}))

/**
 * Icon, label, help icon, and caption. The label row keeps a minimum width.
 * Rows pack at the top so the label sits at the same place with or without a
 * caption.
 */
export const StyledCardTitleCluster = styled.div(({ theme }) => ({
  display: "flex",
  flexWrap: "wrap",
  alignItems: "center",
  alignContent: "flex-start",
  columnGap: theme.spacing.sm,
  // Space between the label row and the caption (4px at the default root size).
  rowGap: theme.spacing.twoXS,
  // Keeps the label row's minimum width. A wide `header_extras` wraps under the
  // title instead of squeezing the label.
  flex: "1 1 min(8rem, 100%)",
  minWidth: 0,
}))

export const StyledCardLabelRow = styled.div(({ theme }) => ({
  display: "flex",
  alignItems: "center",
  gap: theme.spacing.twoXS,
  // Reserve the icon's height so the 16px label sits at the same offset with or
  // without an icon.
  minHeight: theme.iconSizes.lg,
  // Shrinks with the card down to a minimum width.
  flex: "0 1 auto",
  minWidth: "min(8rem, 100%)",
  maxWidth: "100%",
}))

export const StyledCardIcon = styled.span({
  display: "inline-flex",
  alignItems: "center",
  flexShrink: 0,
})

/** Card title from the card design: 16px and weight 700, not the 14px label size. */
export const StyledCardLabel = styled.div(({ theme }) => ({
  fontSize: theme.fontSizes.md,
  fontWeight: theme.fontWeights.extrabold,
  lineHeight: theme.lineHeights.none,
  color: theme.colors.bodyText,
  minWidth: 0,
  flex: "0 1 auto",
  // Print often gives the card less width than on screen, so the label wraps
  // instead of ending in an ellipsis.
  "@media print": {
    [`& ${ELLIPSIS_SELECTOR}, & ${ELLIPSIS_SELECTOR} p`]: {
      overflow: "visible",
      textOverflow: "clip",
      whiteSpace: "normal",
      overflowWrap: "anywhere",
    },
  },
}))

/** Wraps label or caption text without adding a box, so it can be measured. */
export const StyledCardTextWrapper = styled.span({
  display: "contents",
})

/**
 * Help trigger beside the title. The shared TooltipIcon draws its glyph at
 * `iconSizes.base`; here the glyph is `iconSizes.md` while the button keeps the
 * `iconSizes.base` hit target. These overrides depend on TooltipIcon's button
 * and `svg.icon` markup.
 */
export const StyledCardHelp = styled.span(({ theme }) => ({
  display: "inline-flex",
  alignItems: "center",
  flexShrink: 0,
  "& button": {
    width: theme.iconSizes.base,
    height: theme.iconSizes.base,
  },
  "& svg.icon": {
    width: theme.iconSizes.md,
    height: theme.iconSizes.md,
  },
}))

/**
 * Caption of up to two lines. The caption sits on its own row of the title
 * cluster, below the label. It has the secondary opacity of `st.caption`, set
 * here rather than on the text so the ellipsis of a clipped caption is muted
 * too.
 */
export const StyledCardCaption = styled.div(({ theme }) => ({
  flexBasis: "100%",
  opacity: theme.opacities.secondary,
  lineHeight: theme.lineHeights.headings,
  minWidth: 0,
  display: "-webkit-box",
  // eslint-disable-next-line @typescript-eslint/no-deprecated -- -webkit-line-clamp only works with -webkit-box-orient.
  WebkitBoxOrient: "vertical",
  WebkitLineClamp: 2,
  overflow: "hidden",
  // Print shows the whole caption, since it often gets less width than on
  // screen.
  "@media print": {
    display: "block",
    overflow: "visible",
  },
}))

/**
 * Right-aligned `header_extras` slot. It keeps its content width (`margin-left:
 * auto`), so when the title and slot don't fit on one row, the whole slot wraps
 * to its own row below the title and stays right-aligned, instead of squeezing
 * its controls into a column beside a short label.
 *
 * Horizontal scrolling lives on the inner `wrap=False` flex container (see
 * FlexBoxContainer). A second scroll container here would nest scrollers and
 * double the focus-ring padding, so this wrapper only positions and clamps the
 * slot.
 */
export const StyledCardHeaderExtras = styled.div({
  display: "flex",
  flex: "0 0 auto",
  marginLeft: "auto",
  minWidth: 0,
  maxWidth: "100%",
  // Center a lone `st.badge` vertically in the slot without changing the text
  // flow around it (`vertical-align: middle` on Markdown badges sits ~1px low).
  // The `p` ancestor outranks `StyledStreamlitMarkdown`'s `span.stMarkdownBadge`
  // rule, and `.stMarkdown` keeps badges in button or widget labels unchanged.
  "& .stMarkdown p span.stMarkdownBadge": {
    verticalAlign: "text-top",
  },
})

/**
 * Body of a card with an integer height. The header stays pinned while this
 * wrapper scrolls the body. Body toolbars sit beside their element, limited to
 * this wrapper's height, so this wrapper reserves no space for them. The
 * focus-ring padding keeps a focus ring on the first or last widget from being
 * clipped by the scroll box; the negative margin keeps the body spacing intact.
 */
export const StyledCardScrollBody = styled.div(({ theme }) => ({
  display: "flex",
  flexDirection: "column",
  flex: "1 1 0",
  minHeight: 0,
  overflowY: "auto",
  paddingBlock: theme.sizes.focusRingWidth,
  marginBlock: `-${theme.sizes.focusRingWidth}`,
}))
