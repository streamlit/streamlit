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

import { type ReactElement, type ReactNode, type Ref, useContext } from "react"

import { SIDEBAR_ELEMENT_ID } from "@streamlit/app/src/components/Sidebar/utils"
import {
  BaseButton,
  BaseButtonKind,
  DynamicIcon,
  ThemeContext,
} from "@streamlit/lib"

import {
  StyledHeader,
  StyledHeaderContent,
  StyledHeaderLeftSection,
  StyledHeaderRightSection,
  StyledHeaderToolbar,
  StyledLogoContainer,
  StyledOpenSidebarButton,
} from "./styled-components"

export interface HeaderProps {
  hasSidebar: boolean
  isSidebarOpen: boolean
  onToggleSidebar: () => void
  /** Lets the parent move focus to the expand button after a collapse. */
  expandButtonRef?: Ref<HTMLButtonElement>
  /** Set while an overlay sidebar covers the header, to make it non-interactive. */
  inert?: "" | undefined
  navigation?: ReactNode
  rightContent?: ReactNode
  logoComponent?: ReactNode
  showToolbar: boolean
}

const Header = ({
  hasSidebar,
  isSidebarOpen,
  onToggleSidebar,
  expandButtonRef,
  inert,
  navigation,
  rightContent,
  logoComponent,
  showToolbar,
}: HeaderProps): ReactElement => {
  const { activeTheme } = useContext(ThemeContext)

  // Falsy ReactNode content (null, undefined, false, "", 0) counts as absent.
  const shouldShowLogo = Boolean(logoComponent) && !isSidebarOpen
  const shouldShowExpandButton = hasSidebar && !isSidebarOpen

  // Determine what content should be shown
  // When showToolbar is false (embed=true without show_toolbar), we still show
  // logo, sidebar icon, and navigation, but hide rightContent
  const shouldShowRightContent = showToolbar && Boolean(rightContent)

  // Check if there's any content to display at all
  const hasAnyContent =
    shouldShowLogo ||
    shouldShowExpandButton ||
    Boolean(navigation) ||
    shouldShowRightContent

  return (
    <StyledHeader
      className="stAppHeader"
      data-testid="stHeader"
      isTransparentBackground={!hasAnyContent}
      inert={inert}
    >
      {hasAnyContent ? (
        <StyledHeaderToolbar
          className="stAppToolbar"
          data-testid="stToolbar"
          theme={activeTheme.emotion}
        >
          <StyledHeaderContent>
            <StyledHeaderLeftSection>
              {shouldShowLogo ? (
                <StyledLogoContainer data-testid="stHeaderLogoContainer">
                  {logoComponent}
                </StyledLogoContainer>
              ) : null}
              {shouldShowExpandButton && (
                <StyledOpenSidebarButton>
                  <BaseButton
                    ref={expandButtonRef}
                    kind={BaseButtonKind.HEADER_NO_PADDING}
                    onClick={onToggleSidebar}
                    data-testid="stExpandSidebarButton"
                    aria-label="Expand sidebar"
                    aria-expanded={isSidebarOpen}
                    aria-controls={SIDEBAR_ELEMENT_ID}
                  >
                    <DynamicIcon
                      size="xl"
                      iconValue=":material/keyboard_double_arrow_right:"
                      color={activeTheme.emotion.colors.fadedText60}
                    />
                  </BaseButton>
                </StyledOpenSidebarButton>
              )}
            </StyledHeaderLeftSection>
            {navigation}
            {shouldShowRightContent ? (
              <StyledHeaderRightSection>
                {rightContent}
              </StyledHeaderRightSection>
            ) : null}
          </StyledHeaderContent>
        </StyledHeaderToolbar>
      ) : null}
    </StyledHeader>
  )
}

export default Header
