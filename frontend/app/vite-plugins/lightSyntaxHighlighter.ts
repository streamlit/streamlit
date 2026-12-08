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

import { createRequire } from "node:module"

const VIRTUAL_ID = "\0view-light-syntax-highlighter"

// The app's alias points `react-syntax-highlighter` at its CommonJS entry,
// which Vite resolves before this plugin sees the import.
const SPECIFIERS = new Set([
  "react-syntax-highlighter",
  "react-syntax-highlighter/dist/cjs/index.js",
])

/**
 * Replaces `react-syntax-highlighter` with its light Prism highlighter and the
 * languages refractor calls common. The full entry also contains highlight.js,
 * which the app does not use, and every Prism language. Code in another
 * language shows without highlighting.
 */
export function lightSyntaxHighlighter(): Plugin {
  const require = createRequire(import.meta.url)
  const dist = (file: string): string =>
    JSON.stringify(
      require.resolve(`react-syntax-highlighter/dist/cjs/${file}`)
    )

  return {
    name: "light-syntax-highlighter",
    enforce: "pre",
    resolveId(source) {
      return SPECIFIERS.has(source) ? VIRTUAL_ID : null
    },
    load(id) {
      if (id !== VIRTUAL_ID) {
        return null
      }
      // `refractor` registers the common languages on the instance that the
      // light highlighter uses.
      return [
        'import "refractor"',
        `import Prism from ${dist("prism-light.js")}`,
        `import createElement from ${dist("create-element.js")}`,
        "export { Prism, createElement }",
      ].join("\n")
    },
  }
}
