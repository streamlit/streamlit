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
  useEffect,
  useMemo,
  useRef,
} from "react"

import type { Selection } from "react-aria-components"

import {
  ButtonGroup as ButtonGroupProto,
  LabelVisibility,
  type streamlit,
} from "@streamlit/protobuf"
import { isNullOrEmptyString } from "@streamlit/utils"

import { shouldWidthStretch } from "~lib/components/core/Layout/utils"
import { DynamicButtonLabel } from "~lib/components/shared/BaseButton/DynamicButtonLabel"
import {
  StyledButtonGroup,
  StyledPillsToggleButton,
  StyledSegmentedControlToggleButton,
  StyledToggleButtonGroup,
} from "~lib/components/shared/BaseButton/styled-components"
import { useButtonControlSize } from "~lib/components/shared/BaseButton/useButtonControlSize"
import { useResolvedWrap } from "~lib/components/shared/BaseButton/useResolvedWrap"
import { Placement } from "~lib/components/shared/Tooltip/Tooltip"
import { WidgetLabel } from "~lib/components/widgets/BaseWidget/WidgetLabel"
import { WidgetLabelHelpIconInline } from "~lib/components/widgets/BaseWidget/WidgetLabelHelpIconInline"
import {
  useBasicWidgetState,
  type ValueWithSource,
} from "~lib/hooks/useBasicWidgetState"
import { useHorizontalScrollOverflow } from "~lib/hooks/useHorizontalScrollOverflow"
import { labelVisibilityProtoValueToEnum } from "~lib/util/utils"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

export interface Props {
  disabled: boolean
  element: ButtonGroupProto
  widgetMgr: WidgetStateManager
  fragmentId?: string
  widthConfig: streamlit.WidthConfig.$Properties | undefined | null
}

/**
 * Get the base content string for an option.
 *
 * This is the label the widget sends. The server rebuilds it in
 * `_browser_label` (`button_group.py`) to tell which option was selected, so a
 * change to how the label is composed needs the same change there.
 */
function getOptionBaseContent(
  option: ButtonGroupProto.Option.$Properties
): string {
  const icon = option.contentIcon
  const content = option.content ?? ""
  return isNullOrEmptyString(icon) ? content : `${icon} ${content}`.trim()
}

/**
 * Scroll `option` into `group` horizontally without moving ancestor
 * scrollports (`scrollIntoView` would also pan `stMain`). Honors CSS
 * `scroll-padding-inline` so the option lands outside the overflow fade.
 */
function scrollOptionIntoGroup(group: HTMLElement, option: Element): void {
  if (!(option instanceof HTMLElement)) return

  /* eslint-disable streamlit-custom/no-force-reflow-access -- Batched reads to align the option inside this group only */
  const groupRect = group.getBoundingClientRect()
  const optionRect = option.getBoundingClientRect()
  const style = getComputedStyle(group)
  const padStart = Number.parseFloat(style.scrollPaddingInlineStart) || 0
  const padEnd = Number.parseFloat(style.scrollPaddingInlineEnd) || 0
  const overflowStart = optionRect.left - (groupRect.left + padStart)
  const overflowEnd = optionRect.right - (groupRect.right - padEnd)
  if (overflowStart >= 0 && overflowEnd <= 0) return

  // Assign scrollLeft instead of scrollIntoView/scrollTo: it stays local to
  // this group (no ancestor pan) and applies synchronously so layout tests
  // don't wait on smooth-scroll animation.
  group.scrollLeft += overflowStart < 0 ? overflowStart : overflowEnd
  /* eslint-enable streamlit-custom/no-force-reflow-access */
}

/**
 * Find the index of an option by its content string.
 * Returns the last matching index (to match backend "last wins" behavior
 * for duplicate labels), or -1 if not found.
 */
function findOptionIndex(
  options: ButtonGroupProto.Option.$Properties[],
  content: string
): number {
  for (let i = options.length - 1; i >= 0; i--) {
    if (getOptionBaseContent(options[i]) === content) {
      return i
    }
  }
  return -1
}

/**
 * Convert content strings to indices based on current options.
 */
function contentStringsToIndices(
  options: ButtonGroupProto.Option.$Properties[],
  contentStrings: string[]
): number[] {
  const indices: number[] = []
  for (const content of contentStrings) {
    const index = findOptionIndex(options, content)
    if (index >= 0) {
      indices.push(index)
    }
  }
  return indices
}

/** The value stored in React state: array of content strings. */
type ButtonGroupValue = string[]

function getInitialValue(
  widgetMgr: WidgetStateManager,
  element: ButtonGroupProto
): ButtonGroupValue | undefined {
  return widgetMgr.getStringArrayValue(element)
}

function getDefaultStateFromProto(
  element: ButtonGroupProto
): ButtonGroupValue {
  return element.default
    .map(index => {
      // A negative or missing index must stay missing. `at` would wrap
      // negatives to the last option.
      const option =
        index >= 0 && index < element.options.length
          ? element.options[index]
          : undefined
      return option ? getOptionBaseContent(option) : ""
    })
    .filter(s => s !== "")
}

function getCurrStateFromProto(element: ButtonGroupProto): ButtonGroupValue {
  return element.rawValues
}

function syncWithWidgetManager(
  element: ButtonGroupProto,
  widgetMgr: WidgetStateManager,
  valueWithSource: ValueWithSource<ButtonGroupValue>,
  fragmentId: string | undefined
): void {
  widgetMgr.setStringArrayValue(element.id, valueWithSource.value, {
    formId: element.formId,
    fragmentId,
    fromUser: valueWithSource.fromUser,
    // on_change="ignore" buffers the value without scheduling a rerun.
    // WidgetStateManager ignores triggerRerun inside forms (the form owns
    // commit timing).
    ...(element.ignoreRerun ? { triggerRerun: false } : {}),
  })
}

function ButtonGroup(props: Readonly<Props>): ReactElement {
  const { disabled, element, fragmentId, widgetMgr, widthConfig } = props
  const { clickMode, options, style, label, labelVisibility, help, required } =
    element

  const queryParamBinding = !isNullOrEmptyString(element.queryParamKey)
    ? {
        paramKey: element.queryParamKey,
        valueType: "string_array_value" as const,
        clearable: true,
        urlFormat: "repeated" as const,
      }
    : undefined

  const [value, setValueWithSource] = useBasicWidgetState<
    ButtonGroupValue,
    ButtonGroupProto
  >({
    getStateFromWidgetMgr: getInitialValue,
    getDefaultStateFromProto,
    getCurrStateFromProto,
    updateWidgetMgrState: syncWithWidgetManager,
    element,
    widgetMgr,
    fragmentId,
    formClearBehavior: "resetValueOnly",
    queryParamBinding,
  })

  const containerWidth = shouldWidthStretch(widthConfig)
  const wrap = useResolvedWrap(element.wrap)

  /** The option group scrollport: overflow tracking, scroll-into-view, and aria-required. */
  const groupRef = useRef<HTMLDivElement>(null)

  // Pills and segmented controls are 2rem tall by default, which is "medium".
  const controlSize = useButtonControlSize(element.size, "medium")

  const overflowLayoutKey = useMemo(
    () => options.map(getOptionBaseContent).join("\0"),
    [options]
  )
  const { canScrollLeft, canScrollRight } = useHorizontalScrollOverflow({
    elementRef: groupRef,
    enabled: !wrap,
    // Compact sizes use less padding, so a size change alters the overflow.
    layoutKey: `${overflowLayoutKey}\0${controlSize}`,
  })
  // React Aria's ToggleButtonGroup does not forward aria-required to the DOM
  // element. Imperatively set it on the group root so screen readers can
  // announce that the field is mandatory.
  useEffect(() => {
    if (!groupRef.current) return
    if (required) {
      groupRef.current.setAttribute("aria-required", "true")
    } else {
      groupRef.current.removeAttribute("aria-required")
    }
  }, [required])

  // Keep a selected option visible when wrap is false.
  // Defaults are never focused, so native focus scrolling is not enough.
  // Assign scrollLeft instead of scrollIntoView so ancestors like stMain do not pan.
  //
  // - Prefer the focused selected option so multi-select clicks do not jump
  //   to the leftmost selection.
  // - If focus is on a just-deselected option, skip scrolling so remaining
  //   selections do not yank the viewport.
  // - Depend on overflowLayoutKey (not the options array reference) so a
  //   reorder still scrolls, but unrelated reruns do not.
  // - Depend on controlSize because compact sizes use less padding, which
  //   changes the option widths.
  useEffect(() => {
    if (wrap || !groupRef.current || value.length === 0) return
    const group = groupRef.current
    const active = document.activeElement
    const focusIsInGroup = active instanceof Element && group.contains(active)
    if (focusIsInGroup && !active.hasAttribute("data-selected")) return
    const selectedOption = focusIsInGroup
      ? active
      : group.querySelector("[data-selected]")
    if (!selectedOption) return
    scrollOptionIntoGroup(group, selectedOption)
  }, [wrap, value, overflowLayoutKey, controlSize])

  // When options change and the currently stored value no longer matches any
  // option (e.g. because format_func changed dynamically due to a language
  // switch, making the stored formatted strings stale), reset the widget so
  // it stays visually consistent. An explicit user deselection always produces
  // value=[], which short-circuits this guard immediately.
  //
  // Reset target priority:
  //   1. element.rawValues (non-empty) — the backend detected the stale wire
  //      value via session_state_fallback and sent back the correct
  //      serialization with set_value=True (e.g. "naranja" for option "B" in
  //      ES mode). Using rawValues ensures non-default selections are preserved
  //      and the widgetMgr stores the fresh label for the next rerun.
  //   2. getDefaultStateFromProto — fallback for the brief window before the
  //      first backend response, where only the proto default is known.
  useEffect(() => {
    if (value.length === 0) return
    const validIndices = contentStringsToIndices(options, value)
    if (validIndices.length > 0) return
    const backendValue = getCurrStateFromProto(element)
    setValueWithSource({
      value:
        backendValue.length > 0
          ? backendValue
          : getDefaultStateFromProto(element),
      fromUser: false,
    })
  }, [options, value, setValueWithSource, element])

  const selectionMode =
    clickMode === ButtonGroupProto.ClickMode.MULTI_SELECT
      ? "multiple"
      : "single"

  // Each ToggleButton's `id` doubles as its React Aria selection key.
  // Namespace with element.id so identical-index keys from sibling widgets
  // are never the same DOM `id`, which would violate the HTML uniqueness spec.
  const buttonId = useCallback(
    (index: number) => `${element.id}-${index}`,
    [element.id]
  )

  const selectedKeys = useMemo(
    () =>
      new Set(contentStringsToIndices(options, value).map(i => buttonId(i))),
    [options, value, buttonId]
  )

  const handleSelectionChange = useCallback(
    (keys: Selection): void => {
      if (keys === "all") return
      const idPrefix = `${element.id}-`
      const newSelection = [...keys].map(k =>
        getOptionBaseContent(options[Number(String(k).slice(idPrefix.length))])
      )
      // Avoid redundant state updates (e.g., when disallowEmptySelection blocks
      // deselection of the last item, React Aria still fires onSelectionChange
      // with the unchanged selection set). Use set-equality so insertion-order
      // differences in the React Aria Set do not cause spurious updates.
      const valueSet = new Set(value)
      if (
        newSelection.length === value.length &&
        newSelection.every(v => valueSet.has(v))
      ) {
        return
      }
      setValueWithSource({ value: newSelection, fromUser: true })
    },
    [options, value, setValueWithSource, element.id]
  )

  const isPills = style === ButtonGroupProto.Style.PILLS

  const optionElements = useMemo(() => {
    const ButtonEl = isPills
      ? StyledPillsToggleButton
      : StyledSegmentedControlToggleButton
    const dataVariant = isPills ? "pills" : "segmented_control"
    return options.map((option, index) => (
      <ButtonEl
        // eslint-disable-next-line @eslint-react/no-array-index-key
        key={`${getOptionBaseContent(option)}-${index}`}
        id={buttonId(index)}
        data-variant={dataVariant}
        $containerWidth={containerWidth}
        $wrap={wrap}
        $controlSize={controlSize}
      >
        <DynamicButtonLabel
          icon={option.contentIcon ?? undefined}
          label={option.content ?? ""}
          iconSize="base"
        />
      </ButtonEl>
    ))
  }, [options, isPills, containerWidth, wrap, controlSize, buttonId])

  return (
    <StyledButtonGroup
      className="stButtonGroup"
      data-testid="stButtonGroup"
      containerWidth={containerWidth}
    >
      <WidgetLabel
        label={label}
        disabled={disabled}
        labelVisibility={labelVisibilityProtoValueToEnum(
          labelVisibility?.value ??
            LabelVisibility.LabelVisibilityOptions.COLLAPSED
        )}
      >
        {!isNullOrEmptyString(help) && (
          <WidgetLabelHelpIconInline
            content={help}
            placement={Placement.TOP}
            label={label}
          />
        )}
      </WidgetLabel>
      <StyledToggleButtonGroup
        ref={groupRef}
        selectionMode={selectionMode}
        selectedKeys={selectedKeys}
        onSelectionChange={handleSelectionChange}
        isDisabled={disabled}
        disallowEmptySelection={required && selectionMode === "single"}
        aria-label={element.label}
        $isPills={isPills}
        $containerWidth={containerWidth}
        $wrap={wrap}
        data-can-scroll-start={canScrollLeft ? "" : undefined}
        data-can-scroll-end={canScrollRight ? "" : undefined}
      >
        {optionElements}
      </StyledToggleButtonGroup>
    </StyledButtonGroup>
  )
}

export default memo(ButtonGroup)
