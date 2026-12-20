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

// eslint's import-x plugin resolves the .mjs file behind `?url`, which has no
// default export; Vite's `?url` suffix makes the asset URL the default export.
// eslint-disable-next-line import-x/default
import pdfjsWorkerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url"

/**
 * URL of the pdf.js worker script. Vite emits it as a build asset, so the URL
 * follows the app's base path and public-path override.
 */
export const PDFJS_WORKER_SRC: string = pdfjsWorkerUrl

/** Locations of the data files pdf.js fetches while rendering. */
export interface PdfjsDataUrls {
  /** Folder of the packed predefined CMaps, needed for CJK text. */
  cMapUrl: string
  /**
   * Folder of the standard fonts pdf.js fetches when a PDF doesn't embed
   * them. In browsers, that is only Symbol and ZapfDingbats; system fonts
   * stand in for the others.
   */
  standardFontDataUrl: string
}

/**
 * Returns the CMap and standard font folders, derived from the worker URL.
 *
 * The app build copies both folders next to the worker
 * (`frontend/app/vite-plugins/pdfjsAssets.ts`), and the dev server serves the
 * worker from the installed `pdfjs-dist` package, where they sit in the same
 * relative place.
 */
export function getPdfjsDataUrls(): PdfjsDataUrls {
  const workerUrl = new URL(PDFJS_WORKER_SRC, document.baseURI)
  return {
    cMapUrl: new URL("../cmaps/", workerUrl).href,
    standardFontDataUrl: new URL("../standard_fonts/", workerUrl).href,
  }
}
