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
  type MouseEvent,
  type ReactElement,
  useCallback,
  useRef,
} from "react"

import type { LinkButton as LinkButtonProto } from "@streamlit/protobuf"

import { StyledSizedBox } from "~lib/components/shared/Base/styled-components"
import {
  BaseButtonKind,
  BaseButtonSize,
} from "~lib/components/shared/BaseButton/BaseButton"
import { BaseButtonTooltip } from "~lib/components/shared/BaseButton/BaseButtonTooltip"
import { DynamicButtonLabel } from "~lib/components/shared/BaseButton/DynamicButtonLabel"
import { mapProtoIconPosition } from "~lib/components/shared/BaseButton/iconPosition"
import { useButtonControlSize } from "~lib/components/shared/BaseButton/useButtonControlSize"
import { useResolvedWrap } from "~lib/components/shared/BaseButton/useResolvedWrap"
import { useRegisterShortcut } from "~lib/hooks/useRegisterShortcut"
import { BLOCKED_LINK_URI, isDangerousLinkUri } from "~lib/util/UriUtil"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

import BaseLinkButton from "./BaseLinkButton"

export interface Props {
  element: LinkButtonProto
  widgetMgr: WidgetStateManager
  fragmentId?: string
}

function LinkButton(props: Readonly<Props>): ReactElement {
  const { element, widgetMgr, fragmentId } = props
  const shortcut = element.shortcut || undefined
  const isLinkBlocked = isDangerousLinkUri(element.url)
  const href = isLinkBlocked ? BLOCKED_LINK_URI : element.url

  // When wrap resolves to no-wrap, reveal the full label on hover via a native
  // title, skipped when help is set since help provides the tooltip.
  const wrap = useResolvedWrap(element.wrap)
  const controlSize = useButtonControlSize(element.size)
  const addTitleTooltip = !wrap && !element.help

  let kind = BaseButtonKind.SECONDARY
  if (element.type === "primary") {
    kind = BaseButtonKind.PRIMARY
  } else if (element.type === "tertiary") {
    kind = BaseButtonKind.TERTIARY
  }

  const anchorRef = useRef<HTMLAnchorElement | null>(null)

  const handleShortcut = useCallback((): void => {
    if (element.disabled || isLinkBlocked) {
      return
    }

    anchorRef.current?.click()
  }, [element.disabled, isLinkBlocked])

  const handleClick = useCallback(
    (event: MouseEvent<HTMLAnchorElement>): void => {
      if (element.disabled || isLinkBlocked) {
        // Prevent the link from being followed if the button is disabled or
        // if its URI uses a dangerous scheme.
        event.preventDefault()
        return
      }

      if (!element.ignoreRerun && element.id) {
        void widgetMgr.setTriggerValue(element.id, {
          // Link buttons cannot be placed inside a form.
          formId: undefined,
          fragmentId,
          fromUser: true,
        })
      }
    },
    [element, fragmentId, isLinkBlocked, widgetMgr]
  )

  useRegisterShortcut({
    shortcut,
    disabled: element.disabled,
    onActivate: handleShortcut,
  })

  return (
    <StyledSizedBox className="stLinkButton" data-testid="stLinkButton">
      <BaseButtonTooltip
        help={element.help}
        // TODO(lawilby): Probably remove this once width is implemented on Popover.
        containerWidth={true}
      >
        {/* We use separate BaseLinkButton instead of BaseButton here, because
        link behavior requires tag <a> instead of <button>.*/}
        <BaseLinkButton
          ref={anchorRef}
          kind={kind}
          size={BaseButtonSize.SMALL}
          controlSize={controlSize}
          disabled={element.disabled}
          onClick={handleClick}
          href={href}
          target={isLinkBlocked ? "_self" : "_blank"}
          rel="noreferrer"
          aria-disabled={element.disabled}
        >
          <DynamicButtonLabel
            icon={element.icon}
            iconPosition={mapProtoIconPosition(element.iconPosition)}
            label={element.label}
            shortcut={shortcut}
            wrap={wrap}
            addTitleTooltip={addTitleTooltip}
          />
        </BaseLinkButton>
      </BaseButtonTooltip>
    </StyledSizedBox>
  )
}

export default memo(LinkButton)
