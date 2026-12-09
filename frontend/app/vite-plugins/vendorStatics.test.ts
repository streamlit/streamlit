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

import { vendorStatics } from "./vendorStatics"

type TransformFn = (code: string, id: string) => string | null

function transform(
  specifiers: readonly string[],
  code: string,
  id = "/repo/frontend/lib/src/Map.ts"
): string | null {
  const hook = vendorStatics(specifiers).transform as unknown as TransformFn
  return hook(code, id)
}

const LIBRARY = 'globalThis.__stVendor["@deck.gl/core"]'

describe("vendorStatics", () => {
  it("takes named imports from the loaded library", () => {
    expect(
      transform(
        ["@deck.gl/core"],
        'import { MapView, View as DeckView } from "@deck.gl/core";\nrun()'
      )
    ).toBe(`const { MapView, View: DeckView } = ${LIBRARY}\nrun()`)
  })

  it("takes a namespace, and a default, from the loaded library", () => {
    expect(
      transform(["@deck.gl/core"], 'import * as core from "@deck.gl/core"')
    ).toBe(`const core = ${LIBRARY}`)
    expect(
      transform(["@deck.gl/core"], 'import core from "@deck.gl/core"')
    ).toBe(`const core = ${LIBRARY}.default`)
  })

  it("handles a default with names, and an import over several lines", () => {
    expect(
      transform(
        ["@deck.gl/core"],
        'import core, {\n  MapView,\n  type View,\n} from "@deck.gl/core"'
      )
    ).toBe(`const { MapView } = ${LIBRARY}\nconst core = ${LIBRARY}.default`)
  })

  it("drops an import that has no values left", () => {
    expect(
      transform(["@deck.gl/core"], 'import {} from "@deck.gl/core"')
    ).toBe("")
  })

  it("leaves other specifiers, dynamic imports, packages and other files", () => {
    expect(
      transform(["@deck.gl/core"], 'import x from "@deck.gl/layers"')
    ).toBeNull()
    expect(transform(["@deck.gl/core"], 'import("@deck.gl/core")')).toBeNull()
    expect(
      transform(
        ["@deck.gl/core"],
        'import { a } from "@deck.gl/core"',
        "/repo/node_modules/x/index.js"
      )
    ).toBeNull()
    expect(
      transform(
        ["@deck.gl/core"],
        'import { a } from "@deck.gl/core"',
        "/x.css"
      )
    ).toBeNull()
  })

  it("does nothing without specifiers", () => {
    expect(transform([], 'import { a } from "x"')).toBeNull()
  })
})
