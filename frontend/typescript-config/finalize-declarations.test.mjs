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

import { execFileSync } from "node:child_process"
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"

import { expect, test } from "vitest"

test("rewrites declarations for a consumer without path aliases", ({
  onTestFinished,
}) => {
  const directory = mkdtempSync(join(tmpdir(), "streamlit-declarations-"))
  onTestFinished(() => rmSync(directory, { recursive: true, force: true }))

  const outputDir = "build/types"
  mkdirSync(join(directory, "src/nested"), { recursive: true })
  writeFileSync(
    join(directory, "tsconfig.build.json"),
    JSON.stringify({
      compilerOptions: {
        declaration: true,
        emitDeclarationOnly: true,
        module: "esnext",
        moduleResolution: "bundler",
        noUncheckedSideEffectImports: true,
        outDir: outputDir,
        rootDir: "src",
        paths: { "~fixture/*": ["./src/*"] },
      },
      include: ["src"],
    })
  )
  writeFileSync(
    join(directory, "src/model.ts"),
    "export type Model = string\n"
  )
  writeFileSync(join(directory, "src/nested/side-effect.ts"), "export {}\n")
  writeFileSync(
    join(directory, "src/nested/entry.ts"),
    `
import "./side-effect"
import type { Model } from "~fixture/model"
export type { Model as ReExported } from "~fixture/model"
export type Imported = Model
export type Inline = import("~fixture/model").Model
`
  )

  const tsc = join(
    import.meta.dirname,
    "../node_modules/typescript-v7/bin/tsc"
  )
  const runNode = (...args) =>
    execFileSync(process.execPath, args, { cwd: directory, stdio: "inherit" })

  runNode(tsc, "-p", "tsconfig.build.json")
  const declaration = join(directory, outputDir, "nested/entry.d.ts")
  expect(readFileSync(declaration, "utf8")).toContain("./side-effect")

  runNode(join(import.meta.dirname, "finalize-declarations.mjs"))
  const rewritten = readFileSync(declaration, "utf8")
  expect(rewritten).not.toContain("./side-effect")
  expect(rewritten).not.toContain("~fixture/")

  writeFileSync(
    join(directory, "consumer.ts"),
    `
import type { Imported, Inline, ReExported } from "./${outputDir}/nested/entry.js"
export type Consumer = [Imported, Inline, ReExported]
`
  )
  runNode(
    tsc,
    "--noEmit",
    "--strict",
    "--module",
    "esnext",
    "--moduleResolution",
    "bundler",
    "consumer.ts"
  )
})
