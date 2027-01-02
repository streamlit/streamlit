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
  isRequiredEmptyText,
  REQUIRED_FIELD_MESSAGE,
  requiredFieldError,
} from "./requiredField"

describe("REQUIRED_FIELD_MESSAGE", () => {
  it("is the user-facing required copy", () => {
    expect(REQUIRED_FIELD_MESSAGE).toBe("This field is required.")
  })
})

describe("requiredFieldError", () => {
  it.each([
    [true, true, true, REQUIRED_FIELD_MESSAGE],
    [false, true, true, null],
    [true, false, true, null],
    [true, true, false, null],
  ] as const)(
    "required=%s hasRequiredError=%s isEmpty=%s → %s",
    (required, hasRequiredError, isEmpty, expected) => {
      expect(requiredFieldError(required, hasRequiredError, isEmpty)).toBe(
        expected
      )
    }
  )
})

describe("isRequiredEmptyText", () => {
  // Whitespace is what Python's `str.strip()` removes, as on the server.
  it.each([null, "", "   ", "\t\n", "\x1c", "\u0085"])(
    "treats %j as required-empty",
    value => {
      expect(isRequiredEmptyText(value)).toBe(true)
    }
  )

  it.each(["a", " a ", "0", "\ufeff"])(
    "treats %j as not required-empty",
    value => {
      expect(isRequiredEmptyText(value)).toBe(false)
    }
  )

  it("counts exactly the characters Python's str.isspace() matches", () => {
    // From Python: [c for c in range(0x110000) if chr(c).isspace()]
    const pythonWhitespace = [
      0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x1c, 0x1d, 0x1e, 0x1f, 0x20, 0x85, 0xa0,
      0x1680, 0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007,
      0x2008, 0x2009, 0x200a, 0x2028, 0x2029, 0x202f, 0x205f, 0x3000,
    ]
    const counted = []
    for (let codePoint = 0; codePoint <= 0xffff; codePoint++) {
      if (isRequiredEmptyText(String.fromCodePoint(codePoint))) {
        counted.push(codePoint)
      }
    }
    expect(counted).toEqual(pythonWhitespace)
  })
})
