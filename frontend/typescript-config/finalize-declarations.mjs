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

/**
 * Makes declarations usable outside the workspace by rewriting path aliases
 * and removing side-effect imports. `build:types` runs this after `tsc`.
 */

import { globSync, readFileSync, writeFileSync } from "node:fs"
import { dirname, relative, resolve, sep } from "node:path"
import {
  isExportDeclaration,
  isImportDeclaration,
  isImportTypeNode,
  isLiteralTypeNode,
  isStringLiteral,
} from "typescript-v7/ast/is"
import { API } from "typescript-v7/sync"

/**
 * Returns the module specifier of an import, re-export, or import type.
 * Leaves side-effect imports to the removal step to avoid overlapping edits.
 */
function getModuleSpecifier(node) {
  if (
    isExportDeclaration(node) ||
    (isImportDeclaration(node) && node.importClause)
  ) {
    return node.moduleSpecifier
  }
  if (isImportTypeNode(node) && isLiteralTypeNode(node.argument)) {
    return node.argument.literal
  }
}

const api = new API()

try {
  const { options } = api.parseConfigFile(resolve("tsconfig.build.json"))
  // Split aliases at "*". Match aliases without "*" exactly.
  const aliases = Object.keys(options.paths ?? {}).map(alias =>
    alias.split("*")
  )
  const resolver = aliases.length
    ? api.createModuleResolver(options)
    : undefined

  for (const file of globSync("**/*.d.ts", { cwd: options.outDir })) {
    const absoluteFile = resolve(options.outDir, file)
    const text = readFileSync(absoluteFile, "utf8")
    const mayContainAlias = aliases.some(([prefix]) => text.includes(prefix))
    if (!mayContainAlias && !/\bimport ["']/.test(text)) {
      continue
    }

    using parsedFile = api.createSourceFile(absoluteFile, text)
    const { sourceFile } = parsedFile
    // Remove side-effect imports that consumers may not resolve, such as
    // polyfills and styles.
    const edits = sourceFile.statements
      .filter(node => isImportDeclaration(node) && !node.importClause)
      .map(node => [node.getStart(sourceFile), node.end, ""])

    function rewriteAliases(node) {
      // getChildren() visits attached JSDoc, including its import types.
      for (const child of node.getChildren(sourceFile)) {
        rewriteAliases(child)
      }

      const specifier = getModuleSpecifier(node)
      if (!specifier || !isStringLiteral(specifier)) {
        return
      }

      const name = specifier.text
      const matchesAlias = aliases.some(([prefix, suffix]) =>
        suffix === undefined
          ? name === prefix
          : name.startsWith(prefix) && name.endsWith(suffix)
      )
      if (!matchesAlias) {
        return
      }

      const declarationDir = dirname(absoluteFile)
      const { resolvedModule } = resolver.resolveModuleName(
        name,
        declarationDir
      )
      if (!resolvedModule) {
        throw new Error(`Cannot resolve ${name} in ${absoluteFile}.`)
      }

      // TypeScript preserves paths relative to rootDir when it emits to outDir.
      const sourcePath = relative(
        options.rootDir,
        resolvedModule.resolvedFileName
      )
      const targetPath = resolve(
        options.outDir,
        sourcePath.replace(/\.(?:d\.)?[cm]?[jt]sx?$/, "")
      )
      const relativePath = relative(declarationDir, targetPath)
        .split(sep)
        .join("/")
      const replacement = relativePath.startsWith(".")
        ? relativePath
        : `./${relativePath}`
      edits.push([
        specifier.getStart(sourceFile),
        specifier.end,
        JSON.stringify(replacement),
      ])
    }

    if (mayContainAlias) {
      rewriteAliases(sourceFile)
    }

    if (edits.length === 0) {
      continue
    }

    let rewritten = text
    // Apply edits from the end of the file to keep earlier offsets valid.
    for (const [start, end, replacement] of edits.toSorted(
      (a, b) => b[0] - a[0]
    )) {
      rewritten =
        rewritten.slice(0, start) + replacement + rewritten.slice(end)
    }
    writeFileSync(absoluteFile, rewritten)
  }
} finally {
  api.close()
}
