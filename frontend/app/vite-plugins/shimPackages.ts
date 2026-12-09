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

/**
 * Resolves the given packages to files of the view's own, which stand in for
 * them. The stand-in takes the real library from the script the view loads
 * for it, so the library is not part of the document.
 *
 * @param shims Package names mapped to the paths of their stand-ins.
 */
export function shimPackages(shims: Readonly<Record<string, string>>): Plugin {
  return {
    name: "shim-packages",
    enforce: "pre",
    resolveId(source) {
      return Object.hasOwn(shims, source) ? shims[source] : null
    },
  }
}
