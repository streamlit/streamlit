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

import { createElement, Fragment, type ReactNode } from "react"

import { describe, expect, it } from "vitest"

import { reactNodeHasElement } from "./reactNodeHasElement"

const element = (key?: string): ReactNode => createElement("span", { key })
const fragment = (...children: ReactNode[]): ReactNode =>
  createElement(Fragment, null, ...children)

describe("reactNodeHasElement", () => {
  it.each<{ name: string; node: ReactNode; expected: boolean }>([
    { name: "null", node: null, expected: false },
    { name: "undefined", node: undefined, expected: false },
    { name: "true", node: true, expected: false },
    { name: "false", node: false, expected: false },
    { name: "a string", node: "text", expected: false },
    { name: "a number", node: 0, expected: false },
    { name: "an empty array", node: [], expected: false },
    {
      name: "an array of non-elements",
      node: [null, false, "a"],
      expected: false,
    },
    { name: "an element", node: element(), expected: true },
    {
      name: "an array with an element",
      node: [null, element("a")],
      expected: true,
    },
    { name: "an empty fragment", node: fragment(), expected: false },
    {
      name: "a fragment of non-elements",
      node: fragment(null, false),
      expected: false,
    },
    {
      name: "a fragment with an element",
      node: fragment(element()),
      expected: true,
    },
    {
      name: "nested fragments with an element",
      node: fragment(false, fragment(element())),
      expected: true,
    },
  ])("returns $expected for $name", ({ node, expected }) => {
    expect(reactNodeHasElement(node)).toBe(expected)
  })
})
