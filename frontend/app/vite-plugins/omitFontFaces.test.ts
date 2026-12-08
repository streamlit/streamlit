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

import { omitFontFaces } from "./omitFontFaces"

const CSS = `
@font-face {
  font-family: "Source Serif";
  font-style: normal;
  src: url("a.woff2") format("woff2");
}
@font-face {
  font-family: 'Source Code Pro';
  font-style: italic;
  src: url("b.woff2") format("woff2");
}
@font-face {
  font-family: "Source Code Pro";
  src: url("c.woff2") format("woff2");
}
.keep { color: red; }
`

type TransformFn = (code: string, id: string) => string | null

function transform(
  rules: Parameters<typeof omitFontFaces>[0],
  code: string,
  id = "fonts.css"
): string | null {
  const hook = omitFontFaces(rules).transform as unknown as TransformFn
  return hook(code, id)
}

describe("omitFontFaces", () => {
  it("removes every face of a family", () => {
    const result = transform([{ family: "Source Serif" }], CSS)

    expect(result).not.toContain("a.woff2")
    expect(result).toContain("b.woff2")
    expect(result).toContain("c.woff2")
  })

  it("removes only the faces of the given style", () => {
    const result = transform(
      [{ family: "Source Code Pro", style: "italic" }],
      CSS
    )

    expect(result).not.toContain("b.woff2")
    expect(result).toContain("c.woff2")
    expect(result).toContain("a.woff2")
  })

  it("treats a face without a style as normal", () => {
    const result = transform(
      [{ family: "Source Code Pro", style: "normal" }],
      CSS
    )

    expect(result).not.toContain("c.woff2")
    expect(result).toContain("b.woff2")
  })

  it("keeps the rest of the stylesheet", () => {
    expect(transform([{ family: "Source Serif" }], CSS)).toContain(
      ".keep { color: red; }"
    )
  })

  it("leaves other files and stylesheets without font faces alone", () => {
    expect(transform([{ family: "Source Serif" }], CSS, "code.ts")).toBeNull()
    expect(transform([{ family: "Source Serif" }], ".a {}")).toBeNull()
  })
})
