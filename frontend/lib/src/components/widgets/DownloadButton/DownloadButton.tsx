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
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react"

import type { DownloadButton as DownloadButtonProto } from "@streamlit/protobuf"
import { isNullOrEmptyString } from "@streamlit/utils"

import { BackendOperationContext } from "~lib/components/core/BackendOperationContext"
import { LibConfigContext } from "~lib/components/core/LibConfigContext"
import BaseButton, {
  BaseButtonKind,
  BaseButtonSize,
} from "~lib/components/shared/BaseButton/BaseButton"
import { BaseButtonTooltip } from "~lib/components/shared/BaseButton/BaseButtonTooltip"
import { mapProtoButtonSize } from "~lib/components/shared/BaseButton/buttonSize"
import { DynamicButtonLabel } from "~lib/components/shared/BaseButton/DynamicButtonLabel"
import { mapProtoIconPosition } from "~lib/components/shared/BaseButton/iconPosition"
import { useResolvedWrap } from "~lib/components/shared/BaseButton/useResolvedWrap"
import { useRegisterShortcut } from "~lib/hooks/useRegisterShortcut"
import useTimeout from "~lib/hooks/useTimeout"
import type { StreamlitEndpoints } from "~lib/StreamlitEndpoints"
import { StyledErrorMessage } from "~lib/styled-components"
import createDownloadLinkElement from "~lib/util/createDownloadLinkElement"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

export interface Props {
  endpoints: StreamlitEndpoints
  disabled: boolean
  element: DownloadButtonProto
  widgetMgr: WidgetStateManager
  fragmentId?: string
}

function DownloadButton(props: Props): ReactElement {
  const { disabled, element, widgetMgr, endpoints, fragmentId } = props
  const { help, label, icon, ignoreRerun, type, url, deferredFileId } = element
  const shortcut = element.shortcut || undefined

  // When wrap resolves to no-wrap, reveal the full label on hover via a native
  // title, skipped when help is set since help provides the tooltip.
  const wrap = useResolvedWrap(element.wrap)
  const addTitleTooltip = !wrap && !help
  const controlSize = mapProtoButtonSize(element.size)

  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Default to false, if no libConfig, e.g. for tests
  const { enforceDownloadInNewTab = false, disableDataExport = false } =
    useContext(LibConfigContext)
  const isDisabled = disabled || disableDataExport
  const { backendOperationClient } = useContext(BackendOperationContext)

  let kind = BaseButtonKind.SECONDARY
  if (type === "primary") {
    kind = BaseButtonKind.PRIMARY
  } else if (type === "tertiary") {
    kind = BaseButtonKind.TERTIARY
  }

  const downloadUrl = useMemo(
    () => endpoints.buildDownloadUrl(url),
    [endpoints, url]
  )

  useEffect(() => {
    const isDeferred = Boolean(deferredFileId?.length)
    // Probe the source URL to surface load errors, except when:
    // - there is no URL (e.g. a disabled callable download): an empty URL
    //   would re-fetch the current page.
    // - export is disabled by config: the user can't save the file.
    // The author-set `disabled` flag still probes because it can change on a
    // later run.
    if (!isDeferred && url && !disableDataExport) {
      // Since we use a hidden link to download, we can't use the onerror event
      // to catch src url load errors. Catch with direct check instead.
      void endpoints.checkSourceUrlResponse(downloadUrl, "Download Button")
    }
  }, [downloadUrl, endpoints, deferredFileId, url, disableDataExport])

  const handleDeferredDownload = useCallback(async (): Promise<void> => {
    if (!backendOperationClient || isNullOrEmptyString(deferredFileId)) {
      setError("Deferred download not properly configured")
      return
    }

    setIsLoading(true)
    setError(null)

    try {
      const response =
        await backendOperationClient.requestDeferredFile(deferredFileId)

      const resolvedDownloadUrl = endpoints.buildDownloadUrl(response.url)

      // Proactively check the resolved URL for load errors to surface metrics.
      void endpoints.checkSourceUrlResponse(
        resolvedDownloadUrl,
        "Download Button"
      )

      // Trigger download with the returned URL
      const link = createDownloadLinkElement({
        filename: "",
        url: resolvedDownloadUrl,
        enforceDownloadInNewTab,
      })
      link.click()
    } catch (err) {
      const errorMessage =
        err instanceof Error ? err.message : "Download failed"
      setError(errorMessage)
    } finally {
      setIsLoading(false)
    }
  }, [
    backendOperationClient,
    deferredFileId,
    endpoints,
    enforceDownloadInNewTab,
  ])

  const handleDownloadClick = useCallback((): void => {
    if (isDisabled) {
      return
    }

    if (!ignoreRerun) {
      // eslint-disable-next-line @typescript-eslint/no-floating-promises -- TODO: Fix this
      widgetMgr.setTriggerValue(element.id, {
        formId: element.formId,
        fragmentId,
        fromUser: true,
      })
    }

    const isDeferred = Boolean(deferredFileId?.length)
    if (isDeferred) {
      // Handle deferred download
      void handleDeferredDownload()
    } else {
      // Downloads are only done on links, so create a hidden one and click it
      // for the user.
      const link = createDownloadLinkElement({
        filename: "",
        url: downloadUrl,
        enforceDownloadInNewTab,
      })
      link.click()
    }
  }, [
    ignoreRerun,
    widgetMgr,
    element,
    fragmentId,
    deferredFileId,
    handleDeferredDownload,
    downloadUrl,
    enforceDownloadInNewTab,
    isDisabled,
  ])

  useRegisterShortcut({
    shortcut,
    disabled: isDisabled,
    onActivate: handleDownloadClick,
  })

  const { clear: clearErrorTimeout, restart: restartErrorTimeout } =
    useTimeout(
      () => {
        setError(null)
      },
      5000,
      { autoStart: false }
    )

  // Clear error after 5 seconds
  useEffect(() => {
    if (!isNullOrEmptyString(error)) {
      restartErrorTimeout()
    } else {
      clearErrorTimeout()
    }
  }, [clearErrorTimeout, error, restartErrorTimeout])

  return (
    <div className="stDownloadButton" data-testid="stDownloadButton">
      <BaseButtonTooltip help={help} containerWidth={true}>
        <BaseButton
          kind={kind}
          size={BaseButtonSize.SMALL}
          controlSize={controlSize}
          disabled={isDisabled || isLoading}
          onClick={handleDownloadClick}
          containerWidth={true}
        >
          <DynamicButtonLabel
            icon={isLoading ? "spinner" : icon}
            iconPosition={mapProtoIconPosition(element.iconPosition)}
            label={label}
            shortcut={shortcut}
            wrap={wrap}
            addTitleTooltip={addTitleTooltip}
          />
        </BaseButton>
      </BaseButtonTooltip>
      {!isNullOrEmptyString(error) && (
        <StyledErrorMessage data-testid="stDownloadButtonError">
          {error}
        </StyledErrorMessage>
      )}
    </div>
  )
}

export default memo(DownloadButton)
