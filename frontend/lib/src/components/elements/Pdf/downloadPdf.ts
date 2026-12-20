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

import createDownloadLinkElement from "~lib/util/createDownloadLinkElement"

/** Download name for documents whose input had no file name, such as bytes. */
const DEFAULT_PDF_FILE_NAME = "document.pdf"

const PDF_EXTENSION = /\.pdf$/i

/**
 * How long the object URL outlives the click. Browsers may resolve it after
 * `click()` returns, for example in the new tab `enforceDownloadInNewTab`
 * opens, so revoking it right away could cancel the download.
 */
export const OBJECT_URL_REVOKE_DELAY_MS = 10_000

/** Returns the download file name, with a `.pdf` extension. */
export function getPdfDownloadFileName(fileName: string): string {
  const trimmedFileName = fileName.trim()
  if (trimmedFileName === "") {
    return DEFAULT_PDF_FILE_NAME
  }
  return PDF_EXTENSION.test(trimmedFileName)
    ? trimmedFileName
    : `${trimmedFileName}.pdf`
}

interface DownloadPdfDataArgs {
  /** The document's bytes, as pdf.js loaded them. */
  data: Uint8Array
  /** The file name from the backend; may be empty. */
  fileName: string
  enforceDownloadInNewTab: boolean
}

/**
 * Saves the document from the bytes the viewer already loaded. This works the
 * same for media files and for URLs on other origins, where a link's
 * `download` attribute would be ignored.
 */
export function downloadPdfData({
  data,
  fileName,
  enforceDownloadInNewTab,
}: DownloadPdfDataArgs): void {
  // pdf.js transfers the bytes from its worker in a plain ArrayBuffer, never
  // a SharedArrayBuffer, so they can go into the Blob without a copy.
  const bytes = data as Uint8Array<ArrayBuffer>
  const url = URL.createObjectURL(
    new Blob([bytes], { type: "application/pdf" })
  )
  const link = createDownloadLinkElement({
    enforceDownloadInNewTab,
    url,
    filename: getPdfDownloadFileName(fileName),
  })
  link.style.display = "none"
  // Firefox only follows links that are in the document.
  document.body.appendChild(link)
  link.click()
  link.remove()
  // eslint-disable-next-line no-restricted-globals -- Cleanup after a click that must run even if the viewer unmounts; useTimeout is tied to a component.
  setTimeout(() => {
    URL.revokeObjectURL(url)
  }, OBJECT_URL_REVOKE_DELAY_MS)
}
