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

import { lightSyntaxHighlighter } from "./lightSyntaxHighlighter"

type Hook<Args extends unknown[], Result> = (...args: Args) => Result

function hooks(): {
  resolveId: Hook<[string], string | null>
  load: Hook<[string], string | null>
} {
  const plugin = lightSyntaxHighlighter()
  return {
    resolveId: plugin.resolveId as unknown as Hook<[string], string | null>,
    load: plugin.load as unknown as Hook<[string], string | null>,
  }
}

describe("lightSyntaxHighlighter", () => {
  it("takes over the app's imports of the highlighter", () => {
    const { resolveId } = hooks()

    const bare = resolveId("react-syntax-highlighter")
    const aliased = resolveId("react-syntax-highlighter/dist/cjs/index.js")

    expect(bare).not.toBeNull()
    expect(aliased).toBe(bare)
  })

  it("leaves other imports alone", () => {
    const { resolveId } = hooks()

    expect(resolveId("refractor")).toBeNull()
    expect(
      resolveId("react-syntax-highlighter/dist/cjs/prism-light.js")
    ).toBeNull()
  })

  it("exports what the app imports, from the light highlighter", () => {
    const { resolveId, load } = hooks()

    const code = load(resolveId("react-syntax-highlighter") ?? "")

    expect(code).toContain("prism-light.js")
    expect(code).toContain("export { Prism, createElement }")
    expect(code).not.toContain("index.js")
  })
})
