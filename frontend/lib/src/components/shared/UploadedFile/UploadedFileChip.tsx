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

import { type FC, memo, useCallback, useId } from "react"

import { ErrorOutline } from "@emotion-icons/material-outlined"
import { Cancel } from "@emotion-icons/material-rounded"

import BaseButton, {
  BaseButtonKind,
} from "~lib/components/shared/BaseButton/BaseButton"
import { DynamicIcon } from "~lib/components/shared/Icon/DynamicIcon"
import Icon from "~lib/components/shared/Icon/Icon"
import { useInputSizeContext } from "~lib/components/shared/InputSize/inputSize"
import Tooltip, { Placement } from "~lib/components/shared/Tooltip/Tooltip"
import type { IconSize } from "~lib/theme/types"
import { assertNever } from "~lib/util/assertNever"
import { FileSize, getSizeDisplay } from "~lib/util/FileHelper"

import {
  StyledFileChip,
  StyledFileChipDeleteButton,
  StyledFileChipIconContainer,
  StyledFileChipImagePreview,
  StyledFileChipInfo,
  StyledFileChipName,
  StyledFileChipSize,
  StyledVisuallyHidden,
} from "./styled-components"
import type { UploadFileInfo } from "./UploadFileInfo"
import { getFileTypeIcon, truncateFilename, useImagePreview } from "./utils"

export interface Props {
  fileInfo: UploadFileInfo
  onDelete: (id: number) => void
  onRetry?: (fileInfo: UploadFileInfo) => void
  disabled?: boolean
}

interface UploadedFileChipIconProps {
  fileInfo: UploadFileInfo
  imagePreviewUrl: string | null
  iconSize: IconSize
}

const UploadedFileChipIcon: FC<UploadedFileChipIconProps> = ({
  fileInfo,
  imagePreviewUrl,
  iconSize,
}) => {
  const { type } = fileInfo.status

  switch (type) {
    case "uploading":
      return (
        <DynamicIcon
          iconValue="spinner"
          testid="stFileChipIconSpinner"
          size={iconSize}
        />
      )
    case "error":
      return (
        <Icon
          content={ErrorOutline}
          size={iconSize}
          testid="stFileChipIconError"
        />
      )
    case "uploaded":
      if (imagePreviewUrl !== null) {
        return (
          <StyledFileChipImagePreview
            src={imagePreviewUrl}
            alt={fileInfo.name}
            data-testid="stFileChipImagePreview"
          />
        )
      }
      return <Icon content={getFileTypeIcon(fileInfo.name)} size={iconSize} />
    default:
      assertNever(type)
      return null
  }
}

const UploadedFileChip = ({
  fileInfo,
  onDelete,
  onRetry,
  disabled = false,
}: Props): React.ReactElement => {
  const inputSize = useInputSizeContext()
  const statusType = fileInfo.status.type
  const isError = statusType === "error"
  const isUploading = statusType === "uploading"
  const canRetry =
    !disabled &&
    isError &&
    onRetry !== undefined &&
    fileInfo.file !== undefined

  const errorId = useId()

  const imagePreviewUrl = useImagePreview(fileInfo.file, fileInfo.name)

  const errorMessage =
    fileInfo.status.type === "error"
      ? fileInfo.status.errorMessage
      : "Upload failed"

  const handleChipClick = useCallback(() => {
    if (canRetry) {
      onRetry(fileInfo)
    }
  }, [canRetry, onRetry, fileInfo])

  const handleChipKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (canRetry && (e.key === "Enter" || e.key === " ")) {
        e.preventDefault()
        onRetry(fileInfo)
      }
    },
    [canRetry, onRetry, fileInfo]
  )

  const handleDeleteClick = useCallback(
    (e: React.MouseEvent) => {
      e.stopPropagation()
      onDelete(fileInfo.id)
    },
    [onDelete, fileInfo.id]
  )

  const deleteButtonAriaLabel = isUploading
    ? `Cancel upload of ${fileInfo.name}`
    : `Remove ${fileInfo.name}`

  // Keep aria-label stable (name + size) regardless of error state to avoid
  // double-announcing errors - screen readers get error info via aria-invalid
  // and the visually hidden error message linked by aria-describedby
  const sizeDisplay = getSizeDisplay(fileInfo.size, FileSize.Byte)
  const chipAriaLabel = `${fileInfo.name}, ${sizeDisplay}`

  const fileChip = (
    <StyledFileChip
      className="stFileChip"
      data-testid="stFileChip"
      isError={isError}
      isClickable={canRetry}
      $size={inputSize}
      onClick={canRetry ? handleChipClick : undefined}
      onKeyDown={canRetry ? handleChipKeyDown : undefined}
      title={canRetry ? "Click to retry upload" : undefined}
      role={canRetry ? "button" : undefined}
      tabIndex={canRetry ? 0 : undefined}
      aria-label={chipAriaLabel}
      aria-invalid={isError || undefined}
      aria-describedby={isError ? errorId : undefined}
    >
      <StyledFileChipIconContainer fileStatus={statusType} $size={inputSize}>
        <UploadedFileChipIcon
          fileInfo={fileInfo}
          imagePreviewUrl={imagePreviewUrl}
          iconSize={inputSize.fileChip.iconSize}
        />
      </StyledFileChipIconContainer>
      <StyledFileChipInfo $size={inputSize}>
        <StyledFileChipName
          className="stFileChipName"
          data-testid="stFileChipName"
          title={fileInfo.name}
          fileStatus={fileInfo.status}
        >
          {truncateFilename(fileInfo.name)}
        </StyledFileChipName>
        <StyledFileChipSize>
          {getSizeDisplay(fileInfo.size, FileSize.Byte)}
        </StyledFileChipSize>
      </StyledFileChipInfo>
      <StyledFileChipDeleteButton
        data-testid="stFileChipDeleteBtn"
        isError={isError}
        $size={inputSize}
      >
        <BaseButton
          onClick={handleDeleteClick}
          kind={BaseButtonKind.MINIMAL}
          disabled={disabled}
          aria-label={deleteButtonAriaLabel}
        >
          <Icon content={Cancel} size="md" />
        </BaseButton>
      </StyledFileChipDeleteButton>
      {/*
        Accessibility: Error messages are shown in a tooltip on hover, but tooltips
        are portals rendered outside this component and use accessibilityType="tooltip",
        which assistive tech treats as supplementary info. To meet WCAG 3.3.1 (Error
        Identification), we include a visually hidden element with role="alert" that
        screen readers announce immediately, linked via aria-describedby above.
      */}
      {isError && (
        <StyledVisuallyHidden id={errorId} role="alert">
          Error: {errorMessage}
        </StyledVisuallyHidden>
      )}
    </StyledFileChip>
  )

  if (isError) {
    return (
      <Tooltip content={errorMessage} placement={Placement.TOP} error>
        {fileChip}
      </Tooltip>
    )
  }

  return fileChip
}

export default memo(UploadedFileChip)
