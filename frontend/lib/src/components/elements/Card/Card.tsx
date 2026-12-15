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
  memo,
  type ReactElement,
  type ReactNode,
  useContext,
  useId,
  useMemo,
  useState,
} from "react"

import type { Block as BlockProto } from "@streamlit/protobuf"
import { isNullOrEmptyString, notNullOrUndefined } from "@streamlit/utils"

import {
  FlexContext,
  FlexContextProvider,
} from "~lib/components/core/Layout/FlexContext"
import { Direction } from "~lib/components/core/Layout/utils"
import ThemeProvider from "~lib/components/core/ThemeProvider"
import { DefaultButtonSizeContext } from "~lib/components/shared/BaseButton/DefaultButtonSizeContext"
import { DynamicIcon } from "~lib/components/shared/Icon/DynamicIcon"
import StreamlitMarkdown from "~lib/components/shared/StreamlitMarkdown/StreamlitMarkdown"
import { ToolbarBesideBoundaryContext } from "~lib/components/shared/Toolbar/BesideToolbar"
import { ToolbarBesideContext } from "~lib/components/shared/Toolbar/Toolbar"
import { Placement } from "~lib/components/shared/Tooltip/Tooltip"
import TooltipIcon, {
  getHelpTooltipAriaLabel,
} from "~lib/components/shared/TooltipIcon/TooltipIcon"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import { useLabelTitleTooltip } from "~lib/hooks/useLabelTitleTooltip"
import { computeDerivedColors } from "~lib/theme/getColors"
import type { EmotionTheme } from "~lib/theme/types"

import {
  StyledCard,
  StyledCardCaption,
  StyledCardHeader,
  StyledCardHeaderExtras,
  StyledCardHelp,
  StyledCardIcon,
  StyledCardLabel,
  StyledCardLabelRow,
  StyledCardScrollBody,
  StyledCardTextWrapper,
  StyledCardTitleCluster,
} from "./styled-components"

export interface CardProps {
  element: BlockProto.Card
  /** Whether the card has an integer height, which scrolls only the body. */
  hasFixedHeight: boolean
  /** Whether the card has height="stretch", so stretch-height body elements can fill it. */
  hasStretchHeight: boolean
  /** The card's pixel width, if it has one. Children size against it. */
  parentWidth?: number
  /** Whether the card has width="content". */
  hasContentWidth: boolean
  /** Whether the card has an integer width. */
  hasFixedWidth: boolean
  /** Whether this card is retained from a stale script run. */
  isStale: boolean
  /** Rendered right-aligned `header_extras` slot, or null when it is empty. */
  headerExtras: ReactNode
  /** Rendered body, which holds the card's own content. */
  body: ReactNode
}

/**
 * Theme for the contents of a filled card.
 *
 * The card paints the secondary background of its immediate theme context.
 * Its children swap the background and secondary background, so elements that
 * normally sit on the background stay distinguishable on the card. A nested
 * filled card swaps again.
 *
 * The dataframe header and code block backgrounds are close to the secondary
 * background, which is the card's fill. They use the swapped secondary
 * background so they stay visible on the card, even when a theme sets them.
 */
function createCardBackgroundTheme(theme: EmotionTheme): EmotionTheme {
  const colors = {
    ...theme.colors,
    bgColor: theme.colors.secondaryBg,
    secondaryBg: theme.colors.bgColor,
  }
  return {
    ...theme,
    colors: {
      ...colors,
      ...computeDerivedColors(colors),
      dataframeHeaderBackgroundColor: colors.secondaryBg,
      codeBackgroundColor: colors.secondaryBg,
    },
  }
}

const Card = ({
  element,
  hasFixedHeight,
  hasStretchHeight,
  parentWidth,
  hasContentWidth,
  hasFixedWidth,
  isStale,
  headerExtras,
  body,
}: CardProps): ReactElement => {
  const { label, icon, caption, help, border, background } = element
  const theme = useEmotionTheme()
  const parentContext = useContext(FlexContext)
  const baseId = useId()
  const labelId = `${baseId}-label`
  const captionId = `${baseId}-caption`
  const hasCaption = !isNullOrEmptyString(caption)

  const { titleRef: labelRef, labelTextRef } = useLabelTitleTooltip(
    true,
    label
  )
  const { titleRef: captionRef, labelTextRef: captionTextRef } =
    useLabelTitleTooltip(hasCaption, caption)

  const contentTheme = useMemo(
    () => (background ? createCardBackgroundTheme(theme) : theme),
    [background, theme]
  )

  // Body toolbars sit beside their element so they can't cover the header. In
  // a fixed-height card, the scroll body (set by its ref) bounds where the bar
  // can sit and when it hides. Other cards keep an outer card's boundary.
  const parentBoundary = useContext(ToolbarBesideBoundaryContext)
  const [scrollBoundary, setScrollBoundary] = useState<HTMLElement | null>(
    null
  )

  const bodyContent = (
    // Clear any inherited compact default (for example a card nested in
    // another card's header_extras) so body widgets keep their normal size.
    <DefaultButtonSizeContext.Provider value={undefined}>
      <ToolbarBesideContext.Provider value={true}>
        <ToolbarBesideBoundaryContext.Provider
          value={hasFixedHeight ? scrollBoundary : parentBoundary}
        >
          <FlexContextProvider
            direction={Direction.VERTICAL}
            hasFixedHeight={hasFixedHeight}
            hasStretchHeight={hasStretchHeight}
            parentWidth={parentWidth}
            hasContentWidth={hasContentWidth}
            hasFixedWidth={hasFixedWidth}
            parentContext={parentContext}
          >
            {body}
          </FlexContextProvider>
        </ToolbarBesideBoundaryContext.Provider>
      </ToolbarBesideContext.Provider>
    </DefaultButtonSizeContext.Provider>
  )

  const headerContent = (
    <StyledCardHeader data-testid="stCardHeader">
      <FlexContextProvider
        direction={Direction.HORIZONTAL}
        parentWidth={parentWidth}
        hasContentWidth={hasContentWidth}
        hasFixedWidth={hasFixedWidth}
        parentContext={parentContext}
      >
        <StyledCardTitleCluster>
          <StyledCardLabelRow>
            {!isNullOrEmptyString(icon) && (
              <StyledCardIcon aria-hidden="true">
                <DynamicIcon iconValue={icon} size="lg" />
              </StyledCardIcon>
            )}
            <StyledCardLabel
              id={labelId}
              ref={labelRef}
              data-testid="stCardLabel"
            >
              <StyledCardTextWrapper ref={labelTextRef}>
                <StreamlitMarkdown
                  source={label}
                  allowHTML={false}
                  isLabel
                  inheritFont
                  truncate
                />
              </StyledCardTextWrapper>
            </StyledCardLabel>
            {!isNullOrEmptyString(help) && (
              <StyledCardHelp>
                <TooltipIcon
                  content={help}
                  ariaLabel={getHelpTooltipAriaLabel(label)}
                  placement={Placement.TOP_RIGHT}
                />
              </StyledCardHelp>
            )}
          </StyledCardLabelRow>
          {hasCaption && (
            <StyledCardCaption
              id={captionId}
              ref={captionRef}
              data-testid="stCardCaption"
            >
              <StyledCardTextWrapper ref={captionTextRef}>
                <StreamlitMarkdown
                  source={caption}
                  allowHTML={false}
                  isLabel
                />
              </StyledCardTextWrapper>
            </StyledCardCaption>
          )}
        </StyledCardTitleCluster>
        {notNullOrUndefined(headerExtras) && (
          <StyledCardHeaderExtras data-testid="stCardHeaderExtras">
            <DefaultButtonSizeContext.Provider value="xsmall">
              {headerExtras}
            </DefaultButtonSizeContext.Provider>
          </StyledCardHeaderExtras>
        )}
      </FlexContextProvider>
    </StyledCardHeader>
  )

  return (
    <StyledCard
      role="group"
      aria-labelledby={labelId}
      aria-describedby={hasCaption ? captionId : undefined}
      className="stCard"
      data-testid="stCard"
      hasBorder={border}
      hasBackground={background}
      isStale={isStale}
    >
      <ThemeProvider theme={contentTheme}>
        {headerContent}
        {hasFixedHeight ? (
          <StyledCardScrollBody
            ref={setScrollBoundary}
            data-testid="stCardScrollBody"
          >
            {bodyContent}
          </StyledCardScrollBody>
        ) : (
          bodyContent
        )}
      </ThemeProvider>
    </StyledCard>
  )
}

export default memo(Card)
