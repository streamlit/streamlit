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

const escapeForRegExp = (text: string): string =>
  text.replaceAll(/[.*+?^${}()|[\]\\]/g, String.raw`\$&`)

/**
 * Rewrites one import clause into the declarations that take the same names
 * from `library`, the expression that holds the loaded library.
 */
function declarationsOf(clause: string, library: string): string {
  const declarations: string[] = []
  const namespace = /\*\s*as\s+([\w$]+)/.exec(clause)
  if (namespace !== null) {
    declarations.push(`const ${namespace[1]} = ${library}`)
  }
  const named = /\{([^}]*)\}/.exec(clause)
  if (named !== null) {
    const names = named[1]
      .split(",")
      .map(name => name.trim())
      .filter(name => name !== "" && !name.startsWith("type "))
      .map(name => name.replace(/\s+as\s+/, ": "))
    if (names.length > 0) {
      declarations.push(`const { ${names.join(", ")} } = ${library}`)
    }
  }
  const defaultName = /^([\w$]+)\s*(,|$)/.exec(clause.trim())
  if (defaultName !== null) {
    declarations.push(`const ${defaultName[1]} = ${library}.default`)
  }
  return declarations.join("\n")
}

/**
 * Replaces the static imports of the given specifiers with declarations that
 * take the library from `globalThis.__stVendor`, where the view's loader
 * registers it. The modules that import it must not run before it has loaded:
 * the build makes their dynamic import wait for it.
 *
 * It runs after the TypeScript transform, so type-only imports are gone.
 */
export function vendorStatics(specifiers: readonly string[]): Plugin {
  const staticImport = new RegExp(
    `import\\s*([^;"']*?)\\s*from\\s*(["'])(${specifiers.map(escapeForRegExp).join("|")})\\2;?`,
    "g"
  )
  return {
    name: "vendor-statics",
    enforce: "post",
    transform(code, id) {
      if (
        specifiers.length === 0 ||
        id.includes("node_modules") ||
        !SOURCE_FILE.test(id.split("?")[0] ?? id) ||
        !code.includes("import")
      ) {
        return null
      }
      const replaced = code.replaceAll(
        staticImport,
        (_whole: string, clause: string, _quote: string, specifier: string) =>
          declarationsOf(
            clause,
            `globalThis.__stVendor[${JSON.stringify(specifier)}]`
          )
      )
      return replaced === code ? null : replaced
    },
  }
}
