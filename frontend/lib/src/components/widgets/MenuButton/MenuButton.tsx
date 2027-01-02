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
  useCallback,
  useId,
  useMemo,
  useRef,
  useState,
} from "react"

import { FloatingPortal } from "@floating-ui/react"
import type { Key } from "react-aria-components"

import type { MenuButton as MenuButtonProto } from "@streamlit/protobuf"

import { FLOATING_OVERLAY_PORTAL_ID } from "~lib/components/core/Portal/constants"
import { StyledSizedBox } from "~lib/components/shared/Base/styled-components"
import BaseButton, {
  BaseButtonKind,
  BaseButtonSize,
} from "~lib/components/shared/BaseButton/BaseButton"
import { BaseButtonTooltip } from "~lib/components/shared/BaseButton/BaseButtonTooltip"
import { DynamicButtonLabel } from "~lib/components/shared/BaseButton/DynamicButtonLabel"
import { useButtonControlSize } from "~lib/components/shared/BaseButton/useButtonControlSize"
import { useResolvedWrap } from "~lib/components/shared/BaseButton/useResolvedWrap"
import {
  DynamicIcon,
  extractLeadingMaterialIcon,
  getMenuTriggerAccessibleName,
} from "~lib/components/shared/Icon/DynamicIcon"
import StreamlitMarkdown from "~lib/components/shared/StreamlitMarkdown/StreamlitMarkdown"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import { useFloatingOverlay } from "~lib/hooks/useFloatingOverlay"
import { useOverlayDismissal } from "~lib/hooks/useOverlayDismissal"
import { convertRemToPx } from "~lib/theme/utils"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

import {
  StyledMenuButtonExpansionIcon,
  StyledMenuButtonLabelContainer,
  StyledMenuList,
  StyledMenuListItem,
  StyledMenuOptionIcon,
  StyledMenuOptionLabel,
  StyledMenuPopover,
} from "./styled-components"

const BUTTON_TYPE_TO_KIND: Record<string, BaseButtonKind> = {
  primary: BaseButtonKind.PRIMARY,
  secondary: BaseButtonKind.SECONDARY,
  tertiary: BaseButtonKind.TERTIARY,
}

export interface Props {
  disabled: boolean
  element: MenuButtonProto
  widgetMgr: WidgetStateManager
  fragmentId?: string
}

function MenuButton(props: Props): ReactElement {
  const { disabled, element, widgetMgr, fragmentId } = props

  const theme = useEmotionTheme()
  const [isOpen, setIsOpen] = useState(false)
  const instanceId = useId()
  // Anchor ref on the outer container — mirrors the original anchorRef pattern,
  // avoiding the ref duplication issue that occurs when BaseButtonTooltip
  // renders its children twice (desktop tooltip + mobile variant). Used by
  // restoreFocusFn to find and focus the trigger button after Escape.
  // useRef<T | null>(null) gives MutableRefObject so .current is assignable.
  const containerRef = useRef<HTMLDivElement | null>(null)

  // Floating UI provides scroll-tracking via autoUpdate. RAC's Popover is
  // fully replaced with FloatingPortal here because Menu is a self-contained
  // collection root — it doesn't need to be a child of any other RAC component.
  const { floatingStyles, setFloating, setReference } = useFloatingOverlay({
    open: isOpen,
    placement: "bottom-start",
    offsetPx: convertRemToPx(theme.spacing.twoXS),
  })

  // Custom dismissal via capture-phase DOM listeners.
  // restoreFocusFn uses querySelector on containerRef rather than a direct button
  // ref to avoid the BaseButtonTooltip double-render issue.
  const { setFloatingRef, setReferenceRef } = useOverlayDismissal({
    isOpen,
    onClose: () => setIsOpen(false),
    floatingSetFn: setFloating,
    referenceSetFn: setReference,
    restoreFocusFn: () =>
      containerRef.current
        ?.querySelector<HTMLButtonElement>("button")
        ?.focus(),
    closeOnTab: true,
  })

  // Merge containerRef (for restoreFocusFn's querySelector) with setReferenceRef
  // (for floating-ui positioning + outside-click hit-testing) on the same <StyledSizedBox>.
  const setContainerRef = useCallback(
    (node: HTMLDivElement | null): void => {
      containerRef.current = node
      setReferenceRef(node)
    },
    [setReferenceRef]
  )

  const kind = BUTTON_TYPE_TO_KIND[element.type] ?? BaseButtonKind.SECONDARY

  const menuItems = useMemo(
    () => element.options.map(option => ({ label: option, value: option })),
    [element.options]
  )

  const buttonDisabled =
    disabled || element.disabled || element.options.length === 0

  // An icon-only menu-style trigger (e.g. :material/more_vert:) hides the chevron,
  // and both it and the menu it opens are named by purpose ("More options"),
  // not by glyph.
  const menuTriggerName = getMenuTriggerAccessibleName(
    element.icon,
    element.label
  )
  const hideChevron = menuTriggerName !== undefined

  // When wrap resolves to no-wrap, reveal the full label on hover via a native
  // title, skipped when help is set since help provides the tooltip.
  const wrap = useResolvedWrap(element.wrap)
  const controlSize = useButtonControlSize(element.size)
  const addTitleTooltip = !wrap && !element.help

  const handleItemSelect = useCallback(
    (key: Key) => {
      if (buttonDisabled) {
        return
      }
      // Strip the instance prefix added for DOM id uniqueness
      const value = String(key).slice(instanceId.length)
      widgetMgr.setStringTriggerValue(element.id, value, {
        // Menu buttons cannot be placed inside a form.
        formId: undefined,
        fragmentId,
        fromUser: true,
      })
      setIsOpen(false)
    },
    [buttonDisabled, element, widgetMgr, fragmentId, instanceId]
  )

  return (
    <StyledSizedBox
      ref={setContainerRef}
      className="stMenuButton"
      data-testid="stMenuButton"
    >
      <BaseButtonTooltip help={element.help} containerWidth={true}>
        <BaseButton
          data-testid="stMenuButtonButton"
          kind={kind}
          size={BaseButtonSize.SMALL}
          controlSize={controlSize}
          disabled={buttonDisabled}
          containerWidth={true}
          onClick={() => setIsOpen(o => !o)}
          aria-label={menuTriggerName}
          aria-haspopup="menu"
          aria-expanded={isOpen}
        >
          <StyledMenuButtonLabelContainer
            $hideChevron={hideChevron}
            $truncate={!wrap}
          >
            <DynamicButtonLabel
              icon={element.icon}
              label={element.label}
              wrap={wrap}
              addTitleTooltip={addTitleTooltip}
            />
            {!hideChevron && (
              <StyledMenuButtonExpansionIcon aria-hidden="true">
                <DynamicIcon
                  iconValue={
                    isOpen
                      ? ":material/expand_less:"
                      : ":material/expand_more:"
                  }
                  size="lg"
                />
              </StyledMenuButtonExpansionIcon>
            )}
          </StyledMenuButtonLabelContainer>
        </BaseButton>
      </BaseButtonTooltip>
      {isOpen && (
        <FloatingPortal id={FLOATING_OVERLAY_PORTAL_ID}>
          <StyledMenuPopover
            ref={setFloatingRef}
            data-testid="stMenuButtonBody"
            style={floatingStyles}
          >
            <StyledMenuList
              onAction={handleItemSelect}
              aria-label={
                menuTriggerName ??
                (extractLeadingMaterialIcon(element.label).text || "Menu")
              }
              autoFocus="first"
            >
              {menuItems.map(item => {
                const { icon, text } = extractLeadingMaterialIcon(item.label)
                return (
                  <StyledMenuListItem
                    key={item.value}
                    id={`${instanceId}${item.value}`}
                    textValue={text}
                  >
                    <StyledMenuOptionLabel>
                      {icon !== null && (
                        <StyledMenuOptionIcon aria-hidden="true">
                          <DynamicIcon iconValue={icon} size="md" />
                        </StyledMenuOptionIcon>
                      )}
                      <StreamlitMarkdown
                        source={text}
                        allowHTML={false}
                        isLabel
                        disableLinks
                      />
                    </StyledMenuOptionLabel>
                  </StyledMenuListItem>
                )
              })}
            </StyledMenuList>
          </StyledMenuPopover>
        </FloatingPortal>
      )}
    </StyledSizedBox>
  )
}

export default memo(MenuButton)
