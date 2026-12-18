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

import { afterEach, describe, expect, it } from "vitest"

import { overrideMapStyle, resolveMapStyle } from "./mapStyleOverride"

describe("resolveMapStyle", () => {
  afterEach(() => {
    overrideMapStyle(undefined)
  })

  it("returns the style the app asked for by default", () => {
    expect(resolveMapStyle("https://example.com/style.json", "key")).toBe(
      "https://example.com/style.json"
    )
    expect(resolveMapStyle(undefined, undefined)).toBeUndefined()
  })

  it("returns what the override makes of the style", () => {
    overrideMapStyle((style, key) => ({ version: 8, from: style, key }))

    expect(resolveMapStyle("a", "k")).toEqual({
      version: 8,
      from: "a",
      key: "k",
    })
  })

  it("goes back to the requested style once the override is removed", () => {
    overrideMapStyle(() => "other")
    overrideMapStyle(undefined)

    expect(resolveMapStyle("a", "k")).toBe("a")
  })
})
