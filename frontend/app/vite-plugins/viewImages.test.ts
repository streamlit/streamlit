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

import { viewImages } from "./viewImages"

type LoadFn = (id: string) => string | null

const IMAGES = [
  { file: "flake-0.png", source: "lib/src/assets/img/snow/flake-0.png" },
]

function load(id: string): string | null {
  const hook = viewImages(IMAGES, "http://view.invalid/asset/")
    .load as unknown as LoadFn
  return hook(id)
}

describe("viewImages", () => {
  it("makes an image a placeholder URL", () => {
    expect(load("/repo/frontend/lib/src/assets/img/snow/flake-0.png")).toBe(
      'export default "http://view.invalid/asset/flake-0.png"'
    )
  })

  it("ignores a query on the path", () => {
    expect(
      load("/repo/frontend/lib/src/assets/img/snow/flake-0.png?url")
    ).toBe('export default "http://view.invalid/asset/flake-0.png"')
  })

  it("leaves other files alone", () => {
    expect(
      load("/repo/frontend/lib/src/assets/img/snow/flake-1.png")
    ).toBeNull()
    expect(load("/other/lib/src/assets/img/snow/xflake-0.png")).toBeNull()
  })
})
