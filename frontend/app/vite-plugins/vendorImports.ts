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

const SOURCE_FILE = /\.[cm]?[jt]sx?$/

// Escapes `text` so a regular expression matches it literally.
const escapeForRegExp = (text: string): string =>
  text.replaceAll(/[.*+?^${}()|[\]\\]/g, String.raw`\$&`)

const dynamicImportOf = (specifiers: readonly string[]): RegExp =>
  new RegExp(
    `\\bimport\\(\\s*(["'])(${specifiers.map(escapeForRegExp).join("|")})\\1\\s*\\)`,
    "g"
  )

/**
 * Replaces the dynamic imports of the given specifiers with a call of
 * `globalThis.__stLoadVendor`, which loads the library from outside the view's
 * document. Only a dynamic import with a string literal is replaced. A
 * static import is not, so it stays part of the document.
 *
 * The dynamic import of a key of `waits` stays, but starts only once the
 * library that its value names has loaded.
 */
export function vendorImports(
  specifiers: readonly string[],
  waits: Readonly<Record<string, string>> = {}
): Plugin {
  const dynamicImport = dynamicImportOf(specifiers)
  const waiting = dynamicImportOf(Object.keys(waits))
  return {
    name: "vendor-imports",
    enforce: "pre",
    transform(code, id) {
      if (
        (specifiers.length === 0 && Object.keys(waits).length === 0) ||
        id.includes("node_modules") ||
        !SOURCE_FILE.test(id.split("?")[0] ?? id) ||
        !code.includes("import(")
      ) {
        return null
      }
      const replaced = code
        .replaceAll(
          dynamicImport,
          (_, _quote: string, specifier: string) =>
            `globalThis.__stLoadVendor(${JSON.stringify(specifier)})`
        )
        .replaceAll(
          waiting,
          (whole: string, _quote: string, specifier: string) =>
            `globalThis.__stLoadVendor(${JSON.stringify(waits[specifier])}).then(() => ${whole})`
        )
      return replaced === code ? null : replaced
    },
  }
}
