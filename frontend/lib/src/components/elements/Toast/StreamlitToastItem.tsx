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
  type ReactElement,
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
} from "react"

import { Close } from "@emotion-icons/material-rounded"
import {
  type QueuedToast,
  UNSTABLE_ToastContent as ToastContent,
} from "react-aria-components/Toast"

import { isNullOrEmptyString } from "@streamlit/utils"

import { DynamicIcon } from "~lib/components/shared/Icon/DynamicIcon"
import Icon from "~lib/components/shared/Icon/Icon"
import StreamlitMarkdown from "~lib/components/shared/StreamlitMarkdown/StreamlitMarkdown"

import {
  StyledClampedText,
  StyledCloseButton,
  StyledMessageWrapper,
  StyledToast,
  StyledToastTitle,
  StyledToastWrapper,
  StyledViewButton,
} from "./styled-components"
import type { StreamlitToastContent } from "./toastQueue"

export function StreamlitToastItem({
  toast,
}: {
  toast: QueuedToast<StreamlitToastContent>
}): ReactElement {
  const { body, icon } = toast.content
  const [expanded, setExpanded] = useState(false)
  const [isOverflowing, setIsOverflowing] = useState(false)
  const textRef = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const el = textRef.current
    if (el) {
      const lineHeight =
        Number.parseFloat(getComputedStyle(el).lineHeight) || 20
      const maxVisibleHeight = lineHeight * 3 + 1
      // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Batched with the getComputedStyle read above.
      setIsOverflowing(el.scrollHeight > maxVisibleHeight)
    }
    // Omit expanded: re-measuring while CSS clamping is active causes WebKit
    // to report a clipped scrollHeight.
  }, [body])

  const handleToggle = useCallback(() => setExpanded(v => !v), [])

  return (
    <StyledToast toast={toast} data-testid="stToast" className="stToast">
      {/* Gives the toast a stable accessible name; the body is its description. */}
      <StyledToastTitle slot="title" elementType="span">
        Notification
      </StyledToastTitle>
      <StyledToastWrapper>
        {!isNullOrEmptyString(icon) && (
          <DynamicIcon
            iconValue={icon}
            size="xl"
            testid="stToastDynamicIcon"
          />
        )}
        <StyledMessageWrapper>
          {/* Keep View more/less and Close outside the live region so they aren't announced with the message. */}
          <ToastContent>
            <StyledClampedText
              ref={textRef}
              slot="description"
              elementType="div"
              clamped={isOverflowing && !expanded}
              data-testid="stToastText"
            >
              <StreamlitMarkdown source={body} allowHTML={false} isToast />
            </StyledClampedText>
          </ToastContent>
          {isOverflowing && (
            <StyledViewButton
              data-testid="stToastViewButton"
              onClick={handleToggle}
            >
              {expanded ? "view less" : "view more"}
            </StyledViewButton>
          )}
        </StyledMessageWrapper>
      </StyledToastWrapper>
      <StyledCloseButton slot="close" aria-label="Close">
        <Icon content={Close} size="md" />
      </StyledCloseButton>
    </StyledToast>
  )
}
