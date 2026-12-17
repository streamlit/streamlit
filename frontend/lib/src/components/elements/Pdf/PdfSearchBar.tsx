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
  type ChangeEvent,
  type KeyboardEvent,
  memo,
  type ReactElement,
  type RefObject,
  useEffect,
} from "react"

import {
  Close,
  KeyboardArrowDown,
  KeyboardArrowUp,
} from "@emotion-icons/material-outlined"

import Icon from "~lib/components/shared/Icon/Icon"

import {
  StyledPdfSearchBar,
  StyledPdfSearchButton,
  StyledPdfSearchInput,
  StyledPdfSearchStatus,
} from "./styled-components"

interface PdfSearchBarProps {
  inputRef: RefObject<HTMLInputElement>
  query: string
  /** Matches of the latest finished search; undefined while there is none. */
  matchCount: number | undefined
  /** Index of the current match, or -1 without matches. */
  currentMatchIndex: number
  onQueryChange: (query: string) => void
  /** Enter (forward) or Shift+Enter (backward) in the input. */
  onSubmit: (isBackward: boolean) => void
  onPreviousMatch: () => void
  onNextMatch: () => void
  /** Escape or the close button. */
  onClose: () => void
}

function getStatusText(
  matchCount: number | undefined,
  currentMatchIndex: number
): string {
  if (matchCount === undefined) {
    return ""
  }
  if (matchCount === 0) {
    return "No results"
  }
  return `${currentMatchIndex + 1} of ${matchCount}`
}

/** The find bar the viewer shows over the top of its pages. */
function PdfSearchBar({
  inputRef,
  query,
  matchCount,
  currentMatchIndex,
  onQueryChange,
  onSubmit,
  onPreviousMatch,
  onNextMatch,
  onClose,
}: Readonly<PdfSearchBarProps>): ReactElement {
  // Opening the bar moves focus to the input.
  useEffect(() => {
    inputRef.current?.focus()
  }, [inputRef])

  const handleChange = (event: ChangeEvent<HTMLInputElement>): void => {
    onQueryChange(event.target.value)
  }

  const handleInputKeyDown = (
    event: KeyboardEvent<HTMLInputElement>
  ): void => {
    // Enter also confirms an IME composition; that must not search yet.
    if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault()
      onSubmit(event.shiftKey)
    }
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>): void => {
    if (event.key === "Escape") {
      event.preventDefault()
      // Escape would otherwise also close fullscreen mode.
      event.stopPropagation()
      onClose()
    }
  }

  const hasMatches = matchCount !== undefined && matchCount > 0

  return (
    <StyledPdfSearchBar
      className="stPdfSearchBar"
      data-testid="stPdfSearchBar"
      onKeyDown={handleKeyDown}
    >
      <StyledPdfSearchInput
        ref={inputRef}
        type="text"
        value={query}
        onChange={handleChange}
        onKeyDown={handleInputKeyDown}
        aria-label="Search in PDF"
        placeholder="Search"
        autoComplete="off"
        spellCheck={false}
      />
      <StyledPdfSearchStatus
        data-testid="stPdfSearchStatus"
        role="status"
        aria-live="polite"
      >
        {getStatusText(matchCount, currentMatchIndex)}
      </StyledPdfSearchStatus>
      <StyledPdfSearchButton
        type="button"
        aria-label="Previous match"
        title="Previous match"
        disabled={!hasMatches}
        onClick={onPreviousMatch}
      >
        <Icon content={KeyboardArrowUp} size="base" />
      </StyledPdfSearchButton>
      <StyledPdfSearchButton
        type="button"
        aria-label="Next match"
        title="Next match"
        disabled={!hasMatches}
        onClick={onNextMatch}
      >
        <Icon content={KeyboardArrowDown} size="base" />
      </StyledPdfSearchButton>
      <StyledPdfSearchButton
        type="button"
        aria-label="Close search"
        title="Close search"
        onClick={onClose}
      >
        <Icon content={Close} size="base" />
      </StyledPdfSearchButton>
    </StyledPdfSearchBar>
  )
}

export default memo(PdfSearchBar)
