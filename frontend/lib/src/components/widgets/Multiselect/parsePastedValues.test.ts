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

import { parsePastedValues } from "./parsePastedValues"

const parse = (
  text: string,
  overrides: Partial<Parameters<typeof parsePastedValues>[0]> = {}
): ReturnType<typeof parsePastedValues> =>
  parsePastedValues({
    text,
    options: ["apple", "banana", "kiwi", "New York", "Washington, DC"],
    selectedValues: [],
    acceptNewOptions: false,
    maxSelections: 0,
    ...overrides,
  })

describe("parsePastedValues", () => {
  it.each([
    ["commas", "apple, banana,kiwi", ["apple", "banana", "kiwi"]],
    ["newlines", "apple\nbanana\n", ["apple", "banana"]],
    ["Windows newlines", "apple\r\nbanana\r\n", ["apple", "banana"]],
    ["commas and a trailing newline", "apple, banana\n", ["apple", "banana"]],
    ["tabs", "apple\tbanana", ["apple", "banana"]],
    ["empty entries", "apple,, banana,", ["apple", "banana"]],
    ["duplicates", "apple, apple, banana", ["apple", "banana"]],
    ["pasted order", "kiwi, apple", ["kiwi", "apple"]],
    [
      "commas inside lines",
      "Washington, DC\nNew York",
      ["Washington, DC", "New York"],
    ],
    [
      "comma-separated lines (multiselect cells)",
      "apple,banana\nkiwi\nbanana,New York",
      ["apple", "banana", "kiwi", "New York"],
    ],
    [
      "labels with commas next to comma-separated lines",
      "Washington, DC\napple,kiwi",
      ["Washington, DC", "apple", "kiwi"],
    ],
    ["trailing commas on lines", "apple,\nbanana,\n", ["apple", "banana"]],
    ["comma-only lines", "apple\n,\nbanana", ["apple", "banana"]],
  ])("selects the values of a list with %s", (_name, text, expected) => {
    expect(parse(text)).toEqual({ valuesToAdd: expected, remainingValues: [] })
  })

  it.each([
    ["empty text", ""],
    ["only separators", " ,\n, "],
    ["a single value", "apple"],
    ["a single spreadsheet cell", "apple\r\n"],
    ["values separated by spaces", "apple banana"],
    ["one label that contains a comma", " Washington, DC "],
    ["a list without any match", "foo, bar"],
    ["values that differ in case", "APPLE, BANANA"],
  ])("returns null for %s", (_name, text) => {
    expect(parse(text)).toBeNull()
  })

  it("returns values that match no option as remaining", () => {
    expect(parse("apple, foo, kiwi, bar")).toEqual({
      valuesToAdd: ["apple", "kiwi"],
      remainingValues: ["foo", "bar"],
    })
  })

  it("keeps a line without any match whole", () => {
    expect(parse("Smith, John\napple,foo\nkiwi")).toEqual({
      valuesToAdd: ["apple", "kiwi"],
      remainingValues: ["Smith, John", "foo"],
    })
  })

  it("skips values that are already selected", () => {
    expect(parse("apple, banana, foo", { selectedValues: ["apple"] })).toEqual(
      { valuesToAdd: ["banana"], remainingValues: ["foo"] }
    )
  })

  it.each([
    ["fills the free slots", ["kiwi"], ["apple"], ["banana"]],
    [
      "adds nothing when no slot is free",
      ["kiwi", "New York"],
      [],
      ["apple", "banana"],
    ],
  ])(
    "%s when maxSelections is set",
    (_name, selectedValues, valuesToAdd, remainingValues) => {
      expect(
        parse("apple, banana", { selectedValues, maxSelections: 2 })
      ).toEqual({ valuesToAdd, remainingValues })
    }
  )

  describe("with acceptNewOptions", () => {
    it("creates new options from lines, keeping their commas", () => {
      expect(
        parse("apple\nSmith, John\nfoo", { acceptNewOptions: true })
      ).toEqual({
        valuesToAdd: ["apple", "Smith, John", "foo"],
        remainingValues: [],
      })
    })

    it("splits a line only when all of its parts are known", () => {
      expect(
        parse("apple,banana\nkiwi,foo\nbar,", { acceptNewOptions: true })
      ).toEqual({
        valuesToAdd: ["apple", "banana", "kiwi,foo", "bar"],
        remainingValues: [],
      })
    })

    it("splits on commas when every value is an option or selected", () => {
      expect(
        parse("apple, custom, kiwi", {
          acceptNewOptions: true,
          selectedValues: ["custom"],
        })
      ).toEqual({ valuesToAdd: ["apple", "kiwi"], remainingValues: [] })
    })

    it.each(["Smith, John", "apple, foo"])(
      "returns null for the comma-separated text %s",
      text => {
        expect(parse(text, { acceptNewOptions: true })).toBeNull()
      }
    )
  })
})
