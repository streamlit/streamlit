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

import { memo, type ReactElement, useCallback, useEffect } from "react"

import type { Button as ButtonProto } from "@streamlit/protobuf"

import { FormsContext } from "~lib/components/core/FormsContext"
import { StyledSizedBox } from "~lib/components/shared/Base/styled-components"
import BaseButton, {
  BaseButtonKind,
  BaseButtonSize,
} from "~lib/components/shared/BaseButton/BaseButton"
import { BaseButtonTooltip } from "~lib/components/shared/BaseButton/BaseButtonTooltip"
import { DynamicButtonLabel } from "~lib/components/shared/BaseButton/DynamicButtonLabel"
import { mapProtoIconPosition } from "~lib/components/shared/BaseButton/iconPosition"
import { useButtonControlSize } from "~lib/components/shared/BaseButton/useButtonControlSize"
import { useResolvedWrap } from "~lib/components/shared/BaseButton/useResolvedWrap"
import { useRegisterShortcut } from "~lib/hooks/useRegisterShortcut"
import { useRequiredContext } from "~lib/hooks/useRequiredContext"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

export interface Props {
  disabled: boolean
  element: ButtonProto
  widgetMgr: WidgetStateManager
  fragmentId?: string
}

export const FormSubmitButton = memo(function FormSubmitButton(
  props: Props
): ReactElement {
  const { disabled, element, widgetMgr, fragmentId } = props
  const { formId } = element
  const shortcut = element.shortcut || undefined

  // When wrap resolves to no-wrap, reveal the full label on hover via a native
  // title, skipped when help is set since help provides the tooltip.
  const wrap = useResolvedWrap(element.wrap)
  const addTitleTooltip = !wrap && !element.help
  const controlSize = useButtonControlSize(element.size)

  const { formsData } = useRequiredContext(FormsContext)
  const hasInProgressUpload = formsData.formsWithUploads.has(formId)

  let kind = BaseButtonKind.SECONDARY_FORM_SUBMIT
  if (element.type === "primary") {
    kind = BaseButtonKind.PRIMARY_FORM_SUBMIT
  } else if (element.type === "tertiary") {
    kind = BaseButtonKind.TERTIARY_FORM_SUBMIT
  }

  const isDisabled = disabled || hasInProgressUpload

  useEffect(() => {
    widgetMgr.addSubmitButton(formId, element)
    return () => widgetMgr.removeSubmitButton(formId, element)
  }, [widgetMgr, formId, element])

  const handleSubmit = useCallback((): void => {
    if (isDisabled) {
      return
    }

    widgetMgr.submitForm(element.formId, fragmentId, element)
  }, [isDisabled, widgetMgr, element, fragmentId])

  useRegisterShortcut({
    shortcut,
    disabled: isDisabled,
    onActivate: handleSubmit,
  })

  return (
    <StyledSizedBox
      className="stFormSubmitButton"
      data-testid="stFormSubmitButton"
    >
      <BaseButtonTooltip help={element.help} containerWidth={true}>
        <BaseButton
          kind={kind}
          size={BaseButtonSize.SMALL}
          controlSize={controlSize}
          containerWidth={true}
          disabled={isDisabled}
          onClick={handleSubmit}
        >
          <DynamicButtonLabel
            icon={element.icon}
            iconPosition={mapProtoIconPosition(element.iconPosition)}
            label={element.label}
            shortcut={shortcut}
            wrap={wrap}
            addTitleTooltip={addTitleTooltip}
          />
        </BaseButton>
      </BaseButtonTooltip>
    </StyledSizedBox>
  )
})
