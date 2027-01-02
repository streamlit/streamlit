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
  useId,
  useMemo,
  useRef,
  useState,
} from "react"

import { ErrorOutline } from "@emotion-icons/material-outlined"
import { Cancel } from "@emotion-icons/material-rounded"
import { Minus, Plus } from "@emotion-icons/open-iconic"
import { TextField } from "react-aria-components"

import { NumberInput as NumberInputProto } from "@streamlit/protobuf"
import { isNullOrEmptyString } from "@streamlit/utils"

import {
  DynamicIcon,
  isMaterialIcon,
} from "~lib/components/shared/Icon/DynamicIcon"
import Icon from "~lib/components/shared/Icon/Icon"
import InputInstructions from "~lib/components/shared/InputInstructions/InputInstructions"
import { useInputSize } from "~lib/components/shared/InputSize/inputSize"
import StreamlitMarkdown from "~lib/components/shared/StreamlitMarkdown/StreamlitMarkdown"
import Tooltip, { Placement } from "~lib/components/shared/Tooltip/Tooltip"
import { requiredFieldError } from "~lib/components/widgets/BaseWidget/requiredField"
import { WidgetLabel } from "~lib/components/widgets/BaseWidget/WidgetLabel"
import { WidgetLabelHelpIcon } from "~lib/components/widgets/BaseWidget/WidgetLabelHelpIcon"
import { useBasicWidgetState } from "~lib/hooks/useBasicWidgetState"
import { useCalculatedDimensions } from "~lib/hooks/useCalculatedDimensions"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import { convertRemToPx } from "~lib/theme/utils"
import {
  isInForm,
  isNullOrUndefined,
  labelVisibilityProtoValueToEnum,
  notNullOrUndefined,
} from "~lib/util/utils"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

import {
  StyledClearButton,
  StyledEndEnhancer,
  StyledInputContainer,
  StyledInputControl,
  StyledInputControls,
  StyledInputElement,
  StyledInstructionsContainer,
  StyledStartEnhancer,
  StyledVisuallyHidden,
} from "./styled-components"
import {
  canDecrement,
  canIncrement,
  formatValue,
  getCurrStateFromProto,
  getDefaultStateFromProto,
  getStateFromWidgetMgr,
  getStep,
  preciseStepArithmetic,
  updateWidgetMgrState,
} from "./utils"

export interface Props {
  disabled: boolean
  element: NumberInputProto
  widgetMgr: WidgetStateManager
  fragmentId?: string
}

const NumberInput: React.FC<Props> = ({
  disabled,
  element,
  widgetMgr,
  fragmentId,
}: Props): ReactElement => {
  const theme = useEmotionTheme()
  const inputSize = useInputSize(element.size)

  const {
    dataType: elementDataType,
    formId: elementFormId,
    default: elementDefault,
    format: elementFormat,
    icon,
    min,
    max,
    hasMin,
    hasMax,
  } = element

  const { width, elementRef } = useCalculatedDimensions()

  const step = useMemo(
    () => getStep({ step: element.step, dataType: element.dataType }),
    [element.step, element.dataType]
  )

  // Helper to format a numeric value with the current format settings
  const formatCurrentValue = useCallback(
    (val: number | null) =>
      formatValue({
        value: val,
        dataType: elementDataType,
        format: elementFormat,
        step,
      }),
    [elementDataType, elementFormat, step]
  )

  // Local ephemeral state - dirty and formattedValue need refs for onFormCleared
  const [dirty, setDirty] = useState(false)

  // Formatted value is state because the user can type intermediate values (like "1." for float)
  // Initialize with the correctly formatted initial value to avoid double render
  const [formattedValue, setFormattedValue] = useState<string | null>(() => {
    const initialValue =
      getStateFromWidgetMgr(widgetMgr, element) ?? elementDefault ?? null
    return formatValue({
      value: initialValue,
      dataType: elementDataType,
      format: elementFormat,
      step,
    })
  })
  const [validationError, setValidationError] = useState<string | null>(null)
  const [hasRequiredError, setHasRequiredError] = useState(false)

  const queryParamBinding = !isNullOrEmptyString(element.queryParamKey)
    ? {
        paramKey: element.queryParamKey,
        valueType: "double_value" as const,
        clearable: isNullOrUndefined(element.default),
      }
    : undefined

  // Use useBasicWidgetState for core value management
  const [value, setValueWithSource] = useBasicWidgetState<
    number | null,
    NumberInputProto
  >({
    getStateFromWidgetMgr,
    getDefaultStateFromProto,
    getCurrStateFromProto,
    updateWidgetMgrState,
    element,
    widgetMgr,
    fragmentId,
    formClearBehavior: "resetValueAndRunCallback",
    onFormCleared: useCallback(() => {
      // Reset dirty state and formatted value when form is cleared
      const newValue = elementDefault ?? null
      setDirty(false)
      setFormattedValue(formatCurrentValue(newValue))
      setValidationError(null)
      setHasRequiredError(false)
    }, [elementDefault, formatCurrentValue]),
    queryParamBinding,
  })

  // Additional local state for UI interactions
  const [isFocused, setIsFocused] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const formSubmitValidatorRef = useRef<() => boolean>(() => true)
  const id = useId()
  const validationErrorId = `${id}-validation-error`

  const inForm = isInForm({ formId: elementFormId })
  // Allows form submission on Enter & displays Enter instructions, or if not in form and state is dirty
  const allowEnterToSubmit = inForm
    ? widgetMgr.allowFormEnterToSubmit(elementFormId)
    : dirty
  // Hide input instructions for small widget sizes.
  const shouldShowInstructions =
    isFocused && width > convertRemToPx(theme.breakpoints.hideWidgetDetails)

  // Sync formatted value when the core value changes from the backend.
  // This Effect is justified because it synchronizes with an external system:
  // the backend value changes via useBasicWidgetState (from st.session_state updates,
  // form resets, or setValue calls). We can't compute this during render because:
  // 1. When dirty=true, formattedValue comes from user input (e.g., typing "1.")
  // 2. When dirty=false, formattedValue comes from the backend value
  // This is the recommended pattern for syncing with external systems per React docs.
  useEffect(() => {
    if (!dirty) {
      setFormattedValue(formatCurrentValue(value))
      // Clear any stale validation error: when the widget is not dirty the
      // displayed value is (re)synced from the backend (e.g. a session_state
      // update or a step on an out-of-range value), so an error tied to the
      // previous value no longer applies to what the user now sees.
      setValidationError(null)
    }
  }, [value, dirty, formatCurrentValue])

  const getRangeValidationMessage = useCallback(
    (valueArg: number): string | null => {
      const isBelowMin = valueArg < min
      const isAboveMax = valueArg > max
      if (!isBelowMin && !isAboveMax) {
        return null
      }

      const minText = formatCurrentValue(min) ?? String(min)
      const maxText = formatCurrentValue(max) ?? String(max)

      if (hasMin && hasMax) {
        return `Number is outside the allowed range. Please enter a value between ${minText} and ${maxText}.`
      }
      if (isBelowMin) {
        return hasMin
          ? `Number is below the allowed range. Please enter a value greater than or equal to ${minText}.`
          : "Number is below the allowed range."
      }
      return hasMax
        ? `Number is above the allowed range. Please enter a value less than or equal to ${maxText}.`
        : "Number is above the allowed range."
    },
    [formatCurrentValue, hasMax, hasMin, max, min]
  )

  /**
   * Writes a value after required-then-range checks. Returns false without
   * writing when either check fails. `skipRequired` stages an empty in-form
   * value so submit-time validators can still paint the required error.
   */
  const commitValue = useCallback(
    ({
      value: valueArg,
      fromUser,
      skipRequired = false,
    }: {
      value: number | null
      fromUser: boolean
      skipRequired?: boolean
    }): boolean => {
      const newValue = valueArg ?? elementDefault ?? null

      if (element.required && newValue === null && !skipRequired) {
        setHasRequiredError(true)
        return false
      }

      // Validate range and show Streamlit-styled error message if out of range.
      if (notNullOrUndefined(valueArg)) {
        const rangeValidationError = getRangeValidationMessage(valueArg)
        if (rangeValidationError !== null) {
          setValidationError(rangeValidationError)
          return false
        }
      }

      setHasRequiredError(false)
      setValidationError(null)

      // An edit that ends on the committed number (e.g. "5.0" over 5, or
      // clearing an empty field) is not a change, so skip the commit (and its
      // rerun).
      if (newValue !== value) {
        setValueWithSource({ value: newValue, fromUser })

        // Inside a form, write the committed value to the WidgetStateManager
        // synchronously. `setValueWithSource` only defers the write to an
        // effect, but the Enter key handler submits the form synchronously in
        // the same event, so without this the form would submit the
        // *previously* committed value (the effect runs after `submitForm`).
        // Writing a form's widget state doesn't schedule a rerun, so this adds
        // no extra rerun.
        if (inForm) {
          updateWidgetMgrState(
            element,
            widgetMgr,
            { value: newValue, fromUser },
            fragmentId
          )
        }
      }

      setDirty(false)
      setFormattedValue(formatCurrentValue(newValue))
      return true
    },
    [
      elementDefault,
      formatCurrentValue,
      getRangeValidationMessage,
      setValueWithSource,
      value,
      inForm,
      element,
      widgetMgr,
      fragmentId,
    ]
  )

  // When the widget has no default, the user can clear the value to null.
  // `clearable` is false when disabled, so the clear button is never shown in that state.
  // Required fields hide the clear button because it would commit an empty value.
  // Users can still empty the field by selecting the text and deleting it.
  const clearable =
    isNullOrUndefined(element.default) && !disabled && !element.required

  const handleClear = useCallback(() => {
    commitValue({ value: null, fromUser: true })
  }, [commitValue])

  const handleFocus = useCallback((): void => {
    setIsFocused(true)
  }, [])

  // Prevent scroll wheel from changing the value
  useEffect(() => {
    const numberInput = inputRef.current
    if (numberInput) {
      const preventScroll: EventListener = (e): void => {
        e.preventDefault()
      }

      // Issue #8867: Disable wheel events on the input to avoid accidental changes
      // caused by scrolling.
      numberInput.addEventListener("wheel", preventScroll)

      return () => {
        numberInput.removeEventListener("wheel", preventScroll)
      }
    }
    return undefined
  }, [])

  const handleChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>): void => {
      const { value: targetValue } = e.target

      setValidationError(null)
      setHasRequiredError(false)
      setDirty(true)
      // Don't call setValueWithSource here: intermediate values (like "1."
      // for floats) are committed on blur or enter.
      setFormattedValue(targetValue === "" ? null : targetValue)
    },
    []
  )

  // Parse the current formatted value to get the numeric value for increment/decrement
  const currentNumericValue = useMemo(() => {
    if (formattedValue === null || formattedValue === "") {
      return null
    }
    if (element.dataType === NumberInputProto.DataType.INT) {
      const parsed = Number.parseInt(formattedValue, 10)
      return Number.isNaN(parsed) ? null : parsed
    }
    const parsed = Number.parseFloat(formattedValue)
    return Number.isNaN(parsed) ? null : parsed
  }, [formattedValue, element.dataType])

  /**
   * True when the value, after the default fallback, is empty — i.e. what
   * commitValue would write is null.
   */
  const isRequiredEmpty = (valueArg: number | null): boolean =>
    (valueArg ?? elementDefault ?? null) === null

  // Clear the stored error once it is no longer visible. Keyed widgets preserve
  // local state across required changes and programmatic values, so otherwise
  // re-enabling required could resurrect a stale error.
  const requiredError = requiredFieldError(
    element.required,
    hasRequiredError,
    isRequiredEmpty(currentNumericValue)
  )
  if (hasRequiredError && requiredError === null) {
    setHasRequiredError(false)
  }
  const displayedError = requiredError ?? validationError
  const errorAlertText =
    requiredError ??
    (validationError !== null ? `Error: ${validationError}` : null)
  const errorTooltipSource =
    requiredError ??
    (validationError !== null ? `**Error**: ${validationError}` : null)

  // Calculate button enabled states based on the currently displayed value, not the committed value
  const canDec = canDecrement(currentNumericValue, step, min)
  const canInc = canIncrement(currentNumericValue, step, max)

  const handleBlur = useCallback((): void => {
    if (dirty) {
      // Validate the user's current edit, not the last committed value. In a
      // form, stage empty values here and let the submit validator enforce
      // requiredness.
      commitValue({
        value: currentNumericValue,
        fromUser: true,
        skipRequired: inForm,
      })
    }
    setIsFocused(false)
  }, [dirty, currentNumericValue, commitValue, inForm])

  const increment = useCallback(() => {
    if (canInc) {
      const newValue = preciseStepArithmetic(
        currentNumericValue ?? min,
        step,
        "add"
      )
      commitValue({ value: newValue, fromUser: true })
    }
  }, [currentNumericValue, min, step, canInc, commitValue])

  const decrement = useCallback(() => {
    if (canDec) {
      const newValue = preciseStepArithmetic(
        currentNumericValue ?? max,
        step,
        "subtract"
      )
      commitValue({ value: newValue, fromUser: true })
    }
  }, [currentNumericValue, max, step, canDec, commitValue])

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLInputElement>): void => {
      const { key } = e

      switch (key) {
        case "ArrowUp":
          e.preventDefault()
          increment()
          break
        case "ArrowDown":
          e.preventDefault()
          decrement()
          break
        case "Escape":
          if (clearable) {
            e.preventDefault()
            handleClear()
          }
          break
        case "Enter": {
          let shouldSubmitForm = true
          if (dirty) {
            // When committing, if currentNumericValue is null (empty input),
            // commitValue will fall back to elementDefault. In-form Enter
            // stages without the required check so submitForm can run every
            // validator (including this field's required/range checks).
            shouldSubmitForm = commitValue({
              value: currentNumericValue,
              fromUser: true,
              skipRequired: inForm,
            })
          }
          // Also gate on `validationError === null`: a step on an out-of-range
          // value can set a validation error while `dirty` stays false, and in that
          // case `commitValue` above is not called — so block submission while an
          // error is visible to keep the UI consistent.
          if (
            shouldSubmitForm &&
            validationError === null &&
            widgetMgr.allowFormEnterToSubmit(elementFormId)
          ) {
            widgetMgr.submitForm(elementFormId, fragmentId)
          }
          break
        }
        default:
      }
    },
    [
      increment,
      decrement,
      clearable,
      handleClear,
      dirty,
      currentNumericValue,
      commitValue,
      inForm,
      validationError,
      widgetMgr,
      elementFormId,
      fragmentId,
    ]
  )

  /** Returns false to abort the form submit, painting the required or range error. Runs on both submit-button click and Enter. */
  formSubmitValidatorRef.current = () => {
    if (dirty) {
      return commitValue({
        value: currentNumericValue,
        fromUser: true,
      })
    }

    // Do not write a clean value. commitValue parses the display-formatted
    // string, so an untouched 0.075 with default %0.2f would become 0.08.
    if (element.required && isRequiredEmpty(value)) {
      setHasRequiredError(true)
      return false
    }

    // A step on an out-of-range value can set validationError while dirty
    // stays false. Keep blocking submit while that error is visible.
    return validationError === null
  }

  // Register for every in-form number input so submit checks required and range.
  // Dirty fields validate the live edit; clean fields preserve the stored value.
  useEffect(() => {
    if (!inForm) {
      return undefined
    }

    const validator = (): boolean => formSubmitValidatorRef.current()
    widgetMgr.addFormSubmitValidator(elementFormId, element.id, validator)

    return () => {
      widgetMgr.removeFormSubmitValidator(elementFormId, element.id)
    }
  }, [element.id, elementFormId, inForm, widgetMgr])

  // Adjust breakpoint for icon so the total width of the input element
  // is same when input controls hidden
  const iconAdjustment =
    // Account for icon size + its left/right padding
    convertRemToPx(theme.iconSizes[inputSize.iconSize]) +
    2 * convertRemToPx(theme.spacing.twoXS)

  const hideControlsBreakpoint = convertRemToPx(
    theme.breakpoints.hideNumberInputControls
  )
  const numberInputControlBreakpoint = icon
    ? hideControlsBreakpoint + iconAdjustment
    : hideControlsBreakpoint

  return (
    <div
      className="stNumberInput"
      data-testid="stNumberInput"
      ref={elementRef}
    >
      <WidgetLabel
        label={element.label}
        disabled={disabled}
        required={element.required}
        labelVisibility={labelVisibilityProtoValueToEnum(
          element.labelVisibility?.value
        )}
        htmlFor={id}
      >
        {element.help && (
          <WidgetLabelHelpIcon content={element.help} label={element.label} />
        )}
      </WidgetLabel>
      {/*
       * We use React Aria's generic TextField rather than NumberField as
       * NumberField manages display formatting exclusively through
       * Intl.NumberFormat (formatOptions), which is incompatible with the
       * printf-style format strings supported by st.number_input's `format`
       * parameter (e.g. "%0.2f", "%e", "%g").
       */}
      {/*
       * `validationBehavior="aria"` disables React Aria's native constraint
       * validation. Otherwise React Aria reflects the input's native `min`/`max`
       * `ValidityState` into `aria-invalid`/`data-invalid` independently of our
       * `displayedError`, which leaves the field styled red (and marked invalid
       * for screen readers) after the user corrects an out-of-range value.
       * Driving `isInvalid` from `displayedError` makes our custom required and
       * range validation the single source of truth for the invalid state.
       */}
      <TextField
        isDisabled={disabled}
        aria-label={element.label}
        validationBehavior="aria"
        isInvalid={displayedError !== null}
      >
        <StyledInputContainer
          $isFocused={isFocused}
          $hasError={displayedError !== null}
          data-testid="stNumberInputContainer"
          $size={inputSize}
        >
          {element.icon && (
            <StyledStartEnhancer
              $isMaterialIcon={isMaterialIcon(element.icon)}
              $size={inputSize}
            >
              <DynamicIcon
                data-testid="stNumberInputIcon"
                iconValue={element.icon}
                size={inputSize.iconSize}
              />
            </StyledStartEnhancer>
          )}
          <StyledInputElement
            ref={inputRef}
            id={id}
            data-testid="stNumberInputField"
            $size={inputSize}
            type="number"
            // Omit inputMode because the native default for type="number" provides
            // the appropriate mobile keyboard.
            step={step}
            min={min}
            max={max}
            value={formattedValue ?? ""}
            placeholder={element.placeholder}
            // `aria-invalid` is driven by the TextField's `isInvalid` prop.
            aria-required={element.required ? true : undefined}
            aria-describedby={
              displayedError !== null ? validationErrorId : undefined
            }
            onFocus={handleFocus}
            onBlur={handleBlur}
            onChange={handleChange}
            onKeyDown={handleKeyDown}
          />
          {errorTooltipSource !== null && (
            <StyledEndEnhancer>
              <Tooltip
                content={
                  <StreamlitMarkdown
                    source={errorTooltipSource}
                    allowHTML={false}
                  />
                }
                placement={Placement.TOP_RIGHT}
                error
              >
                <Icon content={ErrorOutline} size={inputSize.iconSize} />
              </Tooltip>
            </StyledEndEnhancer>
          )}
          {clearable && notNullOrUndefined(formattedValue) && (
            <StyledClearButton
              type="button"
              data-testid="stNumberInputClearButton"
              aria-label="Clear value"
              // Plain <button> does not inherit isDisabled from React Aria's
              // TextField context — must be passed explicitly.
              disabled={disabled}
              tabIndex={-1}
              // Prevent mousedown from moving focus away from the input before
              // the click fires. Without this, handleBlur commits the current
              // dirty value first, causing a spurious extra Streamlit rerun.
              onMouseDown={e => e.preventDefault()}
              onClick={handleClear}
            >
              <Cancel
                size={theme.iconSizes[inputSize.iconSize]}
                aria-hidden="true"
              />
            </StyledClearButton>
          )}
          {/* Show the increment/decrement controls only when there is sufficient room. */}
          {width > numberInputControlBreakpoint && (
            <StyledInputControls>
              <StyledInputControl
                type="button"
                data-testid="stNumberInputStepDown"
                $size={inputSize}
                aria-label="Decrement"
                onClick={decrement}
                disabled={!canDec || disabled}
                tabIndex={-1}
              >
                <Icon
                  content={Minus}
                  size="xs"
                  color={canDec ? "inherit" : theme.colors.fadedText40}
                />
              </StyledInputControl>
              <StyledInputControl
                type="button"
                data-testid="stNumberInputStepUp"
                $size={inputSize}
                aria-label="Increment"
                onClick={increment}
                disabled={!canInc || disabled}
                tabIndex={-1}
              >
                <Icon
                  content={Plus}
                  size="xs"
                  color={canInc ? "inherit" : theme.colors.fadedText40}
                />
              </StyledInputControl>
            </StyledInputControls>
          )}
          {errorAlertText !== null && (
            <StyledVisuallyHidden id={validationErrorId} role="alert">
              {errorAlertText}
            </StyledVisuallyHidden>
          )}
        </StyledInputContainer>
      </TextField>
      {shouldShowInstructions && (
        <StyledInstructionsContainer
          $clearable={clearable}
          $hasError={displayedError !== null}
          $size={inputSize}
        >
          <InputInstructions
            dirty={dirty}
            value={formattedValue ?? ""}
            inForm={inForm}
            allowEnterToSubmit={allowEnterToSubmit}
          />
        </StyledInstructionsContainer>
      )}
    </div>
  )
}

export default memo(NumberInput)
