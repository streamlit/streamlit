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

import { existsSync, readdirSync, readFileSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

import {
  getPdfjsWorkerFileName,
  PDFJS_ASSETS_DIR,
  PDFJS_DIST_DIR,
  pdfjsAssets,
} from "./pdfjsAssets"

interface EmittedAsset {
  type: string
  fileName: string
  source: Uint8Array
}

/** Narrow view of the hook, so the arguments the plugin reads stay typechecked. */
type GenerateBundleFn = (
  this: {
    emitFile: (asset: EmittedAsset) => string
    error: (message: string) => never
  },
  options: unknown,
  bundle: Record<string, unknown>
) => void

const WORKER_FILE_NAME = `${PDFJS_ASSETS_DIR}/build/pdf.worker.min.abc123.js`

/**
 * Runs the plugin's generateBundle hook with a minimal plugin context and
 * returns the emitted assets. `this.error` throws, as it does in Rolldown.
 */
const runGenerateBundle = (bundleFileNames: string[]): EmittedAsset[] => {
  const emitted: EmittedAsset[] = []
  const hook = pdfjsAssets().generateBundle as unknown as GenerateBundleFn
  hook.call(
    {
      emitFile: asset => {
        emitted.push(asset)
        return asset.fileName
      },
      error: (message: string) => {
        throw new Error(message)
      },
    },
    {},
    Object.fromEntries(bundleFileNames.map(name => [name, {}]))
  )
  return emitted
}

const readJson = (path: string): Record<string, unknown> =>
  JSON.parse(readFileSync(path, "utf8")) as Record<string, unknown>

describe("pdfjsAssets", () => {
  it("only runs for builds", () => {
    // The dev server serves the data folders from the installed package.
    expect(pdfjsAssets().apply).toBe("build")
  })

  it("names the output folder after the installed pdfjs-dist version", () => {
    const { version } = readJson(join(PDFJS_DIST_DIR, "package.json"))
    expect(PDFJS_ASSETS_DIR).toBe(`static/pdfjs-${String(version)}`)
  })

  it("uses the pdfjs-dist version that react-pdf pins", () => {
    // A worker from another pdf.js version than the API refuses to run, so
    // the exact pin in frontend/lib/package.json must match react-pdf's.
    const reactPdfPackage = readJson(
      join(dirname(PDFJS_DIST_DIR), "react-pdf", "package.json")
    )
    const { version } = readJson(join(PDFJS_DIST_DIR, "package.json"))
    const reactPdfDependencies = reactPdfPackage.dependencies as Record<
      string,
      string
    >
    expect(reactPdfDependencies["pdfjs-dist"]).toBe(version)

    const libPackage = readJson(
      join(
        dirname(fileURLToPath(import.meta.url)),
        "..",
        "..",
        "lib",
        "package.json"
      )
    )
    const libDependencies = libPackage.dependencies as Record<string, string>
    expect(libDependencies["pdfjs-dist"]).toBe(version)
  })

  const getEmittedNames = (
    emitted: EmittedAsset[],
    dataDir: string
  ): string[] =>
    emitted
      .map(asset => asset.fileName)
      .filter(name => name.startsWith(`${PDFJS_ASSETS_DIR}/${dataDir}/`))
      .toSorted()

  it("copies every CMap file, with its license", () => {
    const emitted = runGenerateBundle([WORKER_FILE_NAME])

    const sourceFiles = readdirSync(join(PDFJS_DIST_DIR, "cmaps"))
    expect(sourceFiles.length).toBeGreaterThan(0)
    expect(getEmittedNames(emitted, "cmaps")).toEqual(
      sourceFiles.map(file => `${PDFJS_ASSETS_DIR}/cmaps/${file}`).toSorted()
    )
    expect(sourceFiles).toContain("LICENSE")
  })

  it("copies only the standard fonts pdf.js fetches in browsers", () => {
    const emitted = runGenerateBundle([WORKER_FILE_NAME])

    // Symbol and ZapfDingbats, the only standard fonts pdf.js fetches with
    // `useSystemFonts`, and their license. A pdf.js upgrade that renames
    // them fails the existence check.
    const fontFiles = ["FoxitDingbats.pfb", "FoxitSymbol.pfb", "LICENSE_FOXIT"]
    for (const file of fontFiles) {
      expect(existsSync(join(PDFJS_DIST_DIR, "standard_fonts", file))).toBe(
        true
      )
    }
    expect(getEmittedNames(emitted, "standard_fonts")).toEqual(
      fontFiles.map(file => `${PDFJS_ASSETS_DIR}/standard_fonts/${file}`)
    )
    // The package ships more fonts than the build copies.
    expect(
      readdirSync(join(PDFJS_DIST_DIR, "standard_fonts")).length
    ).toBeGreaterThan(fontFiles.length)
  })

  it("copies nothing but the data folders", () => {
    // The worker is a regular Vite asset.
    expect(
      runGenerateBundle([WORKER_FILE_NAME])
        .map(asset => asset.fileName)
        .filter(name => !/\/(cmaps|standard_fonts)\//.test(name))
    ).toEqual([])
  })

  it("emits the files unchanged", () => {
    const emitted = runGenerateBundle([WORKER_FILE_NAME])
    const cmap = emitted.find(asset => asset.fileName.endsWith(".bcmap"))
    if (!cmap) {
      throw new Error("Expected a .bcmap file to be emitted")
    }
    const sourcePath = join(
      PDFJS_DIST_DIR,
      "cmaps",
      cmap.fileName.split("/").at(-1) as string
    )
    expect(existsSync(sourcePath)).toBe(true)
    expect(Buffer.from(cmap.source).equals(readFileSync(sourcePath))).toBe(
      true
    )
  })

  it("fails the build when the worker is not in the pdfjs folder", () => {
    // Without the assetFileNames branch, the worker lands in static/media/
    // and the derived CMap URL would point at a folder that doesn't exist.
    expect(() =>
      runGenerateBundle(["static/media/pdf.worker.min.abc123.mjs"])
    ).toThrow(/pdf\.js worker was not emitted/)
  })
})

describe("getPdfjsWorkerFileName", () => {
  it.each([
    "../node_modules/pdfjs-dist/build/pdf.worker.min.mjs",
    "node_modules/pdfjs-dist/build/pdf.worker.min.mjs",
    "..\\node_modules\\pdfjs-dist\\build\\pdf.worker.min.mjs",
  ])("places the worker from %s next to the data folders", originalName => {
    expect(getPdfjsWorkerFileName([originalName])).toBe(
      `${PDFJS_ASSETS_DIR}/build/[name].[hash].js`
    )
  })

  it.each([
    ["the unminified worker", "node_modules/pdfjs-dist/build/pdf.worker.mjs"],
    ["the pdf.js API", "node_modules/pdfjs-dist/build/pdf.min.mjs"],
    [
      "the legacy worker",
      "node_modules/pdfjs-dist/legacy/build/pdf.worker.min.mjs",
    ],
    ["a similarly named file", "src/my-pdfjs-dist/build/pdf.worker.min.mjs"],
    ["an unrelated asset", "src/assets/fonts/Source_Sans/Regular.woff2"],
  ])("leaves %s alone", (_label, originalName) => {
    expect(getPdfjsWorkerFileName([originalName])).toBeUndefined()
  })

  it("returns undefined for assets without an original file", () => {
    expect(getPdfjsWorkerFileName([])).toBeUndefined()
  })
})
