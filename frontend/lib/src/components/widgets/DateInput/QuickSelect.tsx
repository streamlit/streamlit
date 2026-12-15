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
  type KeyboardEvent,
  memo,
  type MutableRefObject,
  type ReactElement,
  useCallback,
  useState,
} from "react"

import { KeyboardArrowDown } from "@emotion-icons/material-outlined"
import type { Key } from "react-aria-components"

import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import { useOverlayDismissal } from "~lib/hooks/useOverlayDismissal"

import { noop } from "./dateInputUtils"
import {
  StyledCalendarHeaderSelectChevron,
  StyledDropdownListBox,
  StyledDropdownListBoxItem,
  StyledDropdownPopover,
  StyledQuickSelectLabel,
  StyledQuickSelectRow,
  StyledQuickSelectTrigger,
  StyledQuickSelectTriggerText,
} from "./styled-components"

/** Marks the quick-select popover so the calendar ignores nested clicks and Escape. */
export const DATE_INPUT_QUICK_SELECT_POPOVER_CLASS =
  "stDateInputQuickSelectPopover"

interface QuickSelectItem {
  id: string
  label: string
  /** A disabled item stays in the list but cannot be chosen. */
  isDisabled?: boolean
}

interface QuickSelectProps {
  items: QuickSelectItem[]
  /** The item that matches the current value, if any. */
  activeId: string | null
  /** Visible label at the start of the row. */
  rowLabel: string
  /** Accessible name of the trigger button and the listbox. */
  ariaLabel: string
  /** Whether choosing the active item again clears the value. */
  clearable: boolean
  /** Called with the chosen item's id. The parent commits the value. */
  onSelect: (id: string) => void
  /** Called when the active item is chosen again and the value is clearable. */
  onClear: () => void
  /** Set to the trigger button so the parent can move focus to it. */
  triggerRef: MutableRefObject<HTMLButtonElement | null>
}

/**
 * The quick-select row below the calendar: a trigger button that opens a
 * single-selection listbox of presets. The parent commits or clears the value
 * through `onSelect` and `onClear`; this component only closes its own list.
 */
function QuickSelect({
  items,
  activeId,
  rowLabel,
  ariaLabel,
  clearable,
  onSelect,
  onClear,
  triggerRef,
}: Readonly<QuickSelectProps>): ReactElement {
  const theme = useEmotionTheme()
  const [isOpen, setIsOpen] = useState(false)
  const { setFloatingRef, setReferenceRef } = useOverlayDismissal({
    isOpen,
    onClose: () => setIsOpen(false),
    floatingSetFn: noop,
    // The calendar stays open after Escape closes the list, so keep focus on
    // the trigger instead of losing it with the unmounted listbox.
    restoreFocusFn: () => triggerRef.current?.focus(),
  })

  const setTrigger = useCallback(
    (node: HTMLButtonElement | null): void => {
      triggerRef.current = node
      setReferenceRef(node)
    },
    [setReferenceRef, triggerRef]
  )

  const handleSelectionChange = useCallback(
    (keys: "all" | Set<Key>): void => {
      if (keys === "all") return
      const key = [...keys][0]
      // eslint-disable-next-line @typescript-eslint/strict-boolean-expressions -- an empty selection has no key and clears the field
      if (key) {
        onSelect(String(key))
      } else {
        onClear()
      }
      setIsOpen(false)
    },
    [onClear, onSelect]
  )

  // Tab leaves the listbox instead of moving through the page behind it.
  const handleKeyDown = useCallback(
    (e: KeyboardEvent<HTMLDivElement>): void => {
      if (e.key === "Tab") {
        e.preventDefault()
        e.stopPropagation()
        setIsOpen(false)
        triggerRef.current?.focus()
      }
    },
    [triggerRef]
  )

  const activeLabel = items.find(item => item.id === activeId)?.label

  return (
    <StyledQuickSelectRow data-testid="stDateInputQuickSelect">
      <StyledQuickSelectLabel>{rowLabel}</StyledQuickSelectLabel>
      <StyledQuickSelectTrigger
        ref={setTrigger}
        $isPlaceholder={activeLabel === undefined}
        aria-label={ariaLabel}
        aria-expanded={isOpen}
        aria-haspopup="listbox"
        onPress={() => setIsOpen(prev => !prev)}
      >
        <StyledQuickSelectTriggerText title={activeLabel}>
          {activeLabel ?? "Select..."}
        </StyledQuickSelectTriggerText>
        <StyledCalendarHeaderSelectChevron>
          <KeyboardArrowDown size={theme.iconSizes.base} aria-hidden="true" />
        </StyledCalendarHeaderSelectChevron>
      </StyledQuickSelectTrigger>
      <StyledDropdownPopover
        className={DATE_INPUT_QUICK_SELECT_POPOVER_CLASS}
        ref={setFloatingRef}
        triggerRef={triggerRef}
        isOpen={isOpen}
        onOpenChange={setIsOpen}
        isNonModal
        placement="bottom end"
        data-testid="stDateInputQuickSelectPopover"
      >
        {/* oxlint-disable-next-line jsx-a11y/no-static-element-interactions */}
        <div onKeyDown={handleKeyDown}>
          <StyledDropdownListBox
            aria-label={ariaLabel}
            selectionMode="single"
            disallowEmptySelection={!clearable}
            selectedKeys={activeId !== null ? [activeId] : []}
            onSelectionChange={handleSelectionChange}
            autoFocus
          >
            {items.map(item => (
              <StyledDropdownListBoxItem
                key={item.id}
                id={item.id}
                isDisabled={item.isDisabled}
              >
                {item.label}
              </StyledDropdownListBoxItem>
            ))}
          </StyledDropdownListBox>
        </div>
      </StyledDropdownPopover>
    </StyledQuickSelectRow>
  )
}

export default memo(QuickSelect)
