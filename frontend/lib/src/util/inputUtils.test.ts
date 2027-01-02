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
  countCharacters,
  isEnterKeyPressed,
  isPastMaxChars,
} from "./inputUtils"

describe("inputUtils", () => {
  it("isEnterKeyPressed should return true when Enter is pressed", () => {
    const event = {
      key: "Enter",
      keyCode: 0,
      nativeEvent: new KeyboardEvent("keydown"),
    }
    expect(isEnterKeyPressed(event)).toBe(true)
  })
  it("isEnterKeyPressed should return true when keyCode is 13", () => {
    const event = {
      key: "SomeKey",
      keyCode: 13,
      nativeEvent: new KeyboardEvent("keydown"),
    }
    expect(isEnterKeyPressed(event)).toBe(true)
  })
  it("isEnterKeyPressed should return true when keyCode is 10", () => {
    const event = {
      key: "SomeKey",
      keyCode: 10,
      nativeEvent: new KeyboardEvent("keydown"),
    }
    expect(isEnterKeyPressed(event)).toBe(true)
  })
  it("isEnterKeyPressed should return false when key is not Enter and keycode is not an enter code", () => {
    const event = {
      key: "SomeKey",
      keyCode: 9,
      nativeEvent: new KeyboardEvent("keydown"),
    }
    expect(isEnterKeyPressed(event)).toBe(false)
  })
  it("isEnterKeyPressed should return false while an IME composition is active", () => {
    const event = {
      key: "Enter",
      keyCode: 13,
      nativeEvent: new KeyboardEvent("keydown", { isComposing: true }),
    }
    expect(isEnterKeyPressed(event)).toBe(false)
  })
})

describe("countCharacters", () => {
  it.each([
    ["ascii", "abc", 3],
    ["an astral emoji", "\u{1F600}", 1],
    // Two regional indicator symbols.
    ["a flag", "\u{1F1E9}\u{1F1EA}", 2],
    // Woman, zero-width joiner, woman, zero-width joiner, girl.
    ["a ZWJ sequence", "\u{1F469}\u200D\u{1F469}\u200D\u{1F467}", 5],
    ["a lone surrogate", "\uD83D", 1],
    ["empty text", "", 0],
  ])("counts %s as Python's len() does", (_name, text, count) => {
    expect(countCharacters(text)).toBe(count)
  })
})

describe("isPastMaxChars", () => {
  it.each([
    ["abc", 3, false],
    ["abcd", 3, true],
    // Six UTF-16 code units, but three characters.
    ["\u{1F600}\u{1F600}\u{1F600}", 3, false],
    // Five code units, at most twice the limit, so the characters are counted.
    ["abc\u{1F600}", 3, true],
    // Eight code units, more than twice the limit.
    ["\u{1F600}\u{1F600}\u{1F600}\u{1F600}", 3, true],
    // 0 means no limit.
    ["abcd", 0, false],
  ])("checks %j against maxChars %i", (text, maxChars, isPast) => {
    expect(isPastMaxChars(text, maxChars)).toBe(isPast)
  })
})
