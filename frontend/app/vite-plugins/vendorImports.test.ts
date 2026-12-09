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

import { vendorImports } from "./vendorImports"

type TransformFn = (code: string, id: string) => string | null

function transform(
  specifiers: readonly string[],
  code: string,
  id = "/repo/frontend/lib/src/Math.ts",
  waits: Record<string, string> = {}
): string | null {
  const hook = vendorImports(specifiers, waits)
    .transform as unknown as TransformFn
  return hook(code, id)
}

describe("vendorImports", () => {
  it("replaces a dynamic import of a listed specifier", () => {
    const result = transform(
      ["mermaid"],
      "const m = await import(\"mermaid\")\nconst k = import('katex')"
    )

    expect(result).toBe(
      "const m = await globalThis.__stLoadVendor(\"mermaid\")\nconst k = import('katex')"
    )
  })

  it("replaces an import that spans lines, in either quote", () => {
    const result = transform(["rehype-katex"], "import(\n  'rehype-katex'\n)")

    expect(result).toBe('globalThis.__stLoadVendor("rehype-katex")')
  })

  it("matches a specifier with a dot or a path exactly", () => {
    const specifiers = [
      "wavesurfer.js",
      "wavesurfer.js/dist/plugins/record.js",
    ]

    expect(
      transform(
        specifiers,
        'import("wavesurfer.js"), import("wavesurfer.js/dist/plugins/record.js")'
      )
    ).toBe(
      'globalThis.__stLoadVendor("wavesurfer.js"), globalThis.__stLoadVendor("wavesurfer.js/dist/plugins/record.js")'
    )
    expect(transform(specifiers, 'import("wavesurferXjs")')).toBeNull()
  })

  it("leaves static imports and other specifiers alone", () => {
    expect(
      transform(["mermaid"], 'import mermaid from "mermaid"\nimport("other")')
    ).toBeNull()
  })

  it("leaves packages and other kinds of file alone", () => {
    const code = 'import("mermaid")'

    expect(
      transform(["mermaid"], code, "/repo/node_modules/x/index.js")
    ).toBeNull()
    expect(transform(["mermaid"], code, "/repo/style.css")).toBeNull()
    expect(transform([], code)).toBeNull()
  })

  it("keeps the import of a module that waits and delays it", () => {
    const result = transform(
      [],
      'const Chart = lazy(() => import("~lib/Chart"))',
      undefined,
      { "~lib/Chart": "echarts" }
    )

    expect(result).toBe(
      'const Chart = lazy(() => globalThis.__stLoadVendor("echarts").then(() => import("~lib/Chart")))'
    )
  })
})
