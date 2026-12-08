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

import type { Plugin } from "vite"

const STUB_ID = "\0view-stub-module"

/**
 * Replaces the given packages with an empty module, so their code is not part
 * of the build. An element that needs one fails when it renders.
 *
 * @param packages Package names, which also stand for their subpaths, and
 *   scopes such as `@deck.gl`, which stand for every package in them.
 */
export function stubHeavyLibraries(packages: readonly string[]): Plugin {
  const names = new Set(packages)
  return {
    name: "stub-heavy-libraries",
    enforce: "pre",
    resolveId(source) {
      const parts = source.split("/")
      const name = source.startsWith("@")
        ? parts.slice(0, 2).join("/")
        : parts[0]
      return names.has(name) || names.has(parts[0]) ? STUB_ID : null
    },
    load(id) {
      return id === STUB_ID ? "export default {}" : null
    },
  }
}
