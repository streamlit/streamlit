/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

interface ParsePastedValuesArgs {
  text: string
  options: string[]
  selectedValues: string[]
  acceptNewOptions: boolean
  /** 0 means "no limit". */
  maxSelections: number
}

interface PastedValues {
  /** Values to append to the selection, in pasted order. */
  valuesToAdd: string[]
  /**
   * Pasted values that match no option or exceed `maxSelections`. Excludes
   * values that are already selected.
   */
  remainingValues: string[]
}

const LINE_OR_CELL_SEPARATOR = /[\r\n\t]+/

const splitAndTrim = (text: string, separator: string | RegExp): string[] =>
  text
    .split(separator)
    .map(value => value.trim())
    .filter(value => value !== "")

/**
 * Splits a pasted list, such as a spreadsheet column or "a, b, c", into values
 * to select. Returns null if the text should be pasted as plain filter text.
 *
 * Every line or spreadsheet cell is one value if it is a known label
 * ("Washington, DC"). Otherwise, it is split on commas if that yields known
 * labels, because a multiselect cell of a dataframe is copied as "a,b".
 */
export function parsePastedValues({
  text,
  options,
  selectedValues,
  acceptNewOptions,
  maxSelections,
}: ParsePastedValuesArgs): PastedValues | null {
  const lines = splitAndTrim(text, LINE_OR_CELL_SEPARATOR)
  if (lines.length < 2 && !text.includes(",")) {
    return null
  }

  const known = new Set([...options, ...selectedValues])
  const isKnown = (value: string): boolean => known.has(value)

  const pastedValues = lines.flatMap(line => {
    if (isKnown(line)) {
      return [line]
    }
    const parts = splitAndTrim(line, ",")
    // With new options allowed, an unknown part means that the line may be one
    // new option ("Smith, John"), so keep it whole.
    const isList = acceptNewOptions
      ? parts.every(isKnown)
      : parts.some(isKnown)
    // Fewer than two parts means that the line only has extra commas ("apple,").
    // Drop them, also for new options: copied lists often end lines with one.
    return isList || parts.length < 2 ? parts : [line]
  })
  if (pastedValues.length < 2) {
    return null
  }

  const uniqueValues = [...new Set(pastedValues)]
  const acceptedValues = acceptNewOptions
    ? uniqueValues
    : uniqueValues.filter(isKnown)
  if (acceptedValues.length === 0) {
    return null
  }

  const selected = new Set(selectedValues)
  const freeSlots =
    maxSelections > 0
      ? Math.max(0, maxSelections - selectedValues.length)
      : Infinity
  const valuesToAdd = acceptedValues
    .filter(value => !selected.has(value))
    .slice(0, freeSlots)

  const handled = new Set([...selectedValues, ...valuesToAdd])
  return {
    valuesToAdd,
    remainingValues: uniqueValues.filter(value => !handled.has(value)),
  }
}
