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

import { existsSync, readdirSync, readFileSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

/**
 * Locates the installed `pdfjs-dist` package by walking up from this file, the
 * way Node would resolve it. `pdfjs-dist` is declared by `frontend/lib`, which
 * pins the exact version react-pdf needs; declaring it here as well would
 * create a second version range to keep in step.
 */
const findPdfjsDistDir = (): string => {
  let dir = dirname(fileURLToPath(import.meta.url))
  for (;;) {
    const candidate = join(dir, "node_modules", "pdfjs-dist")
    if (existsSync(join(candidate, "package.json"))) {
      return candidate
    }

    const parent = dirname(dir)
    if (parent === dir) {
      throw new Error("could not locate an installed pdfjs-dist package")
    }
    dir = parent
  }
}

/** Directory of the installed `pdfjs-dist` package. */
export const PDFJS_DIST_DIR = findPdfjsDistDir()

const PDFJS_VERSION = (
  JSON.parse(readFileSync(join(PDFJS_DIST_DIR, "package.json"), "utf8")) as {
    version: string
  }
).version

/**
 * Build output folder for the pdf.js runtime files. Static files are served
 * as immutable for a year, and the copied data files have no content hash, so
 * the folder carries the version instead.
 */
export const PDFJS_ASSETS_DIR = `static/pdfjs-${PDFJS_VERSION}`

/** Output folder of the worker, next to the data folders this plugin copies. */
const PDFJS_WORKER_DIR = `${PDFJS_ASSETS_DIR}/build`

/** The worker that `frontend/lib` imports with `?url`. */
const PDFJS_WORKER_SOURCE_PATTERN =
  /(?:^|[\\/])pdfjs-dist[\\/]build[\\/]pdf\.worker\.min\.mjs$/

/**
 * The standard fonts pdf.js can fetch in the browser, with their license.
 *
 * In browsers, pdf.js defaults `useSystemFonts` to true, so
 * `fetchStandardFontData` (pdf.worker.mjs) only loads Symbol and ZapfDingbats
 * for a PDF that doesn't embed them, and substitutes local system fonts for
 * the other standard fonts. The Foxit Serif and Fixed files are only fetched
 * for XFA forms, which `enableXfa` leaves off. The LiberationSans TTFs are
 * otherwise only a last-resort `url()` source after the `local()` substitutes
 * for a non-embedded Helvetica; a client without any Helvetica- or Arial-like
 * font falls back to the generic sans-serif font.
 */
const PDFJS_STANDARD_FONT_FILES = new Set([
  "FoxitSymbol.pfb",
  "FoxitDingbats.pfb",
  "LICENSE_FOXIT",
])

/**
 * Data folders pdf.js fetches at runtime, copied next to the worker's
 * `build/` folder: all predefined CMaps (`cMapUrl`), which CJK text in fonts
 * a PDF doesn't embed needs, and the standard fonts (`standardFontDataUrl`)
 * that pdf.js can fetch. Each entry returns whether a file is copied.
 */
const PDFJS_DATA_DIRS: Record<string, (fileName: string) => boolean> = {
  cmaps: () => true,
  standard_fonts: fileName => PDFJS_STANDARD_FONT_FILES.has(fileName),
}

/**
 * Returns the `assetFileNames` pattern for the pdf.js worker, or undefined
 * for any other asset. The worker lands in `PDFJS_WORKER_DIR` and gets a
 * `.js` extension: hosts that don't map `.mjs` to a JavaScript MIME type
 * would otherwise refuse to run it. The worker's module type comes from
 * pdf.js's `new Worker(...)` call, not from the extension.
 */
export const getPdfjsWorkerFileName = (
  originalFileNames: readonly string[]
): string | undefined =>
  originalFileNames.some(name => PDFJS_WORKER_SOURCE_PATTERN.test(name))
    ? `${PDFJS_WORKER_DIR}/[name].[hash].js`
    : undefined

/**
 * Copies pdf.js's CMaps and the standard fonts it can fetch, with their
 * license files, into `<PDFJS_ASSETS_DIR>/` next to the worker.
 *
 * `st.pdf` derives both data URLs from the worker URL at runtime, so they
 * resolve under any base path or public-path override. The dev server needs
 * no copy: it serves the worker from the installed package, where the data
 * folders sit in the same relative place.
 */
export const pdfjsAssets = (): Plugin => ({
  name: "streamlit-pdfjs-assets",
  apply: "build",

  generateBundle(_options, bundle) {
    const hasWorker = Object.keys(bundle).some(
      fileName =>
        fileName.startsWith(`${PDFJS_WORKER_DIR}/`) && fileName.endsWith(".js")
    )
    if (!hasWorker) {
      this.error(
        `The pdf.js worker was not emitted under ${PDFJS_WORKER_DIR}/. st.pdf ` +
          "derives its CMap and standard font URLs from the worker URL, so " +
          "check the getPdfjsWorkerFileName branch in assetFileNames."
      )
    }

    for (const [dataDir, isCopied] of Object.entries(PDFJS_DATA_DIRS)) {
      const sourceDir = join(PDFJS_DIST_DIR, dataDir)
      for (const fileName of readdirSync(sourceDir).filter(isCopied)) {
        this.emitFile({
          type: "asset",
          fileName: `${PDFJS_ASSETS_DIR}/${dataDir}/${fileName}`,
          source: readFileSync(join(sourceDir, fileName)),
        })
      }
    }
  },
})
