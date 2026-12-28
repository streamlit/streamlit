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

import { type RefObject, useCallback, useEffect } from "react"

interface TextInputDomValueProps {
  inputRef: RefObject<HTMLInputElement | HTMLTextAreaElement>
  uiValueRef: RefObject<string>
  disabled: boolean
  maxChars: number
  onChange: (event: { target: { value: string } }) => void
}

/**
 * Report changes from native events that React can miss.
 * Return a function to read changes that send no event.
 * The function restores the previous text if a fill exceeds the limit.
 */
export function useTextInputDomValue({
  inputRef,
  uiValueRef,
  disabled,
  maxChars,
  onChange,
}: TextInputDomValueProps): () => string | undefined {
  const readChangedValue = useCallback((): string | undefined => {
    const input = inputRef.current
    if (disabled || !input) {
      return undefined
    }

    const domValue = input.value
    const displayedValue = getDisplayedValue(input, uiValueRef.current ?? "")
    if (domValue === displayedValue) {
      return undefined
    }
    if (maxChars !== 0 && domValue.length > maxChars) {
      input.value = displayedValue
      return undefined
    }
    return domValue
  }, [disabled, inputRef, maxChars, uiValueRef])

  useEffect(() => {
    const input = inputRef.current
    if (disabled || !input) {
      return undefined
    }

    // Read the value before a render can replace a fill that React missed.
    const handleValueChange = (): void => {
      const value = readChangedValue()
      if (value !== undefined) {
        onChange({ target: { value } })
      }
    }
    input.addEventListener("input", handleValueChange, true)
    input.addEventListener("change", handleValueChange, true)
    return () => {
      input.removeEventListener("input", handleValueChange, true)
      input.removeEventListener("change", handleValueChange, true)
    }
  }, [disabled, inputRef, onChange, readChangedValue])

  return readChangedValue
}

function getDisplayedValue(
  input: HTMLInputElement | HTMLTextAreaElement,
  value: string
): string {
  // Match the browser's normalization so an unchanged value keeps its text.
  const { type } = input
  if (type === "textarea") {
    return value.replaceAll(/\r\n?/g, "\n")
  }
  const singleLine = value.replaceAll(/[\r\n]/g, "")
  return type === "email" || type === "url"
    ? singleLine.replaceAll(/^[\t\f ]+|[\t\f ]+$/g, "")
    : singleLine
}
