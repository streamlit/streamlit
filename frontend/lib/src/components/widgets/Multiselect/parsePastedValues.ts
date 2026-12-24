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

/**
 * Splits a pasted list, such as a spreadsheet column or "a, b, c", into values
 * to select. Returns null if the text should be pasted as plain filter text.
 *
 * Newlines and tabs take precedence over commas, so a spreadsheet column keeps
 * the commas inside its values.
 */
export function parsePastedValues({
  text,
  options,
  selectedValues,
  acceptNewOptions,
  maxSelections,
}: ParsePastedValuesArgs): PastedValues | null {
  const trimmedText = text.trim()
  const hasLinesOrCells = LINE_OR_CELL_SEPARATOR.test(trimmedText)
  const pastedValues = trimmedText
    .split(hasLinesOrCells ? LINE_OR_CELL_SEPARATOR : ",")
    .map(value => value.trim())
    .filter(value => value !== "")

  if (pastedValues.length < 2) {
    return null
  }

  const known = new Set([...options, ...selectedValues])
  // One label that contains commas ("Washington, DC").
  if (known.has(trimmedText)) {
    return null
  }

  const uniqueValues = [...new Set(pastedValues)]
  // A comma can be part of a new option ("Smith, John"), so only lines and
  // cells create new options.
  const canCreate = acceptNewOptions && hasLinesOrCells
  const acceptedValues = canCreate
    ? uniqueValues
    : uniqueValues.filter(value => known.has(value))
  const hasUnknownValues = acceptedValues.length < uniqueValues.length
  // With new options allowed, an unknown value in a comma list means the whole
  // text may be one new option, so leave it for the user to add.
  if (acceptedValues.length === 0 || (acceptNewOptions && hasUnknownValues)) {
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
