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

/** User-facing description of why a PDF failed to load. */
export interface PdfLoadErrorMessage {
  title: string
  help: string
}

/** Shown when the user cancels the password prompt of an encrypted PDF. */
export const PDF_PASSWORD_CANCELLED_MESSAGE: PdfLoadErrorMessage = {
  title: "Password-protected PDF",
  help: "This PDF needs a password to open. Reload the page to enter it.",
}

const NOT_FOUND_MESSAGE: PdfLoadErrorMessage = {
  title: "PDF not found",
  help: "The PDF file could not be found at the specified location. Please check the URL or file path.",
}

const ACCESS_DENIED_MESSAGE: PdfLoadErrorMessage = {
  title: "Access denied",
  help: "You don't have permission to access this PDF.",
}

/**
 * Returns the HTTP status of a failed document request. pdf.js rejects with
 * a `ResponseException` that carries it; its message also contains the URL.
 */
function getResponseStatus(error: Error): number | undefined {
  if (error.name !== "ResponseException" || !("status" in error)) {
    return undefined
  }
  return typeof error.status === "number" ? error.status : undefined
}

/**
 * Maps a pdf.js load error to a friendly title and help text: from the HTTP
 * status when pdf.js reports one, and otherwise from keywords in the error
 * message. The first matching category wins; anything else falls back to a
 * generic message that includes the original error.
 */
export function getPdfLoadErrorMessage(error: Error): PdfLoadErrorMessage {
  const status = getResponseStatus(error)
  if (status === 404) {
    return NOT_FOUND_MESSAGE
  }
  if (status === 401 || status === 403) {
    return ACCESS_DENIED_MESSAGE
  }

  const message = error.message.toLowerCase()
  const includesAny = (...keywords: string[]): boolean =>
    keywords.some(keyword => message.includes(keyword))

  if (includesAny("cors", "cross-origin")) {
    return {
      title: "Unable to load PDF from external source",
      help: "The PDF is hosted on a different domain that doesn't allow cross-origin requests. Try downloading the PDF and uploading it directly, or ask the website owner to enable CORS.",
    }
  }

  if (includesAny("invalid pdf", "pdf header", "not a pdf")) {
    return {
      title: "Invalid PDF file",
      help: "The file doesn't appear to be a valid PDF. Please check that the file is not corrupted and is actually a PDF document.",
    }
  }

  if (includesAny("network", "fetch", "load")) {
    return {
      title: "Network error loading PDF",
      help: "Unable to download the PDF. This could be due to network issues or CORS restrictions. Please check your internet connection.",
    }
  }

  if (includesAny("not found", "404")) {
    return NOT_FOUND_MESSAGE
  }

  if (includesAny("unauthorized", "401", "403")) {
    return ACCESS_DENIED_MESSAGE
  }

  return {
    title: "Unable to load PDF",
    help: `Error details: ${error.message}`,
  }
}
