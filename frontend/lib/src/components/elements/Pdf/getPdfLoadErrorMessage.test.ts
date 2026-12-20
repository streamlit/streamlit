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

import { getPdfLoadErrorMessage } from "./getPdfLoadErrorMessage"

const CORS_HELP =
  "The PDF is hosted on a different domain that doesn't allow cross-origin requests. Try downloading the PDF and uploading it directly, or ask the website owner to enable CORS."
const INVALID_HELP =
  "The file doesn't appear to be a valid PDF. Please check that the file is not corrupted and is actually a PDF document."
const NETWORK_HELP =
  "Unable to download the PDF. This could be due to network issues or CORS restrictions. Please check your internet connection."
const NOT_FOUND_HELP =
  "The PDF file could not be found at the specified location. Please check the URL or file path."
const ACCESS_DENIED_HELP = "You don't have permission to access this PDF."

describe("getPdfLoadErrorMessage", () => {
  it.each([
    [
      "Blocked by CORS policy",
      "Unable to load PDF from external source",
      CORS_HELP,
    ],
    [
      "Cross-Origin request blocked",
      "Unable to load PDF from external source",
      CORS_HELP,
    ],
    ["Invalid PDF structure.", "Invalid PDF file", INVALID_HELP],
    ["No PDF header found", "Invalid PDF file", INVALID_HELP],
    ["File is not a PDF", "Invalid PDF file", INVALID_HELP],
    [
      "NetworkError when attempting",
      "Network error loading PDF",
      NETWORK_HELP,
    ],
    ["Failed to fetch", "Network error loading PDF", NETWORK_HELP],
    ["Could not load document", "Network error loading PDF", NETWORK_HELP],
    ["Resource not found", "PDF not found", NOT_FOUND_HELP],
    [
      'Unexpected server response (404) while retrieving PDF "x".',
      "PDF not found",
      NOT_FOUND_HELP,
    ],
    ["Unauthorized", "Access denied", ACCESS_DENIED_HELP],
    ["Unexpected server response (401)", "Access denied", ACCESS_DENIED_HELP],
    ["Unexpected server response (403)", "Access denied", ACCESS_DENIED_HELP],
  ])("maps %j to %j", (message, title, help) => {
    expect(getPdfLoadErrorMessage(new Error(message))).toEqual({
      title,
      help,
    })
  })

  it.each([
    [404, "PDF not found", NOT_FOUND_HELP],
    [401, "Access denied", ACCESS_DENIED_HELP],
    [403, "Access denied", ACCESS_DENIED_HELP],
  ])(
    "maps a %i response by its status, whatever the URL contains",
    (status, title, help) => {
      // The URL contains "load", a keyword of the network error.
      const error = Object.assign(
        new Error(
          `Unexpected server response (${status}) while retrieving PDF "https://example.com/downloads/report.pdf".`
        ),
        { name: "ResponseException", status }
      )
      expect(getPdfLoadErrorMessage(error)).toEqual({ title, help })
    }
  )

  it("maps other response statuses by keyword", () => {
    const error = Object.assign(
      new Error(
        'Unexpected server response (500) while retrieving PDF "https://example.com/report.pdf".'
      ),
      { name: "ResponseException", status: 500 }
    )
    expect(getPdfLoadErrorMessage(error).title).toBe("Unable to load PDF")
  })

  it("prefers the first matching category", () => {
    // "cors" is checked before "fetch", so a CORS fetch failure reads as CORS.
    expect(
      getPdfLoadErrorMessage(new Error("Failed to fetch: CORS error")).title
    ).toBe("Unable to load PDF from external source")
  })

  it("falls back to a generic message with the original error", () => {
    const result = getPdfLoadErrorMessage(new Error("Something odd happened"))
    expect(result).toEqual({
      title: "Unable to load PDF",
      help: "Error details: Something odd happened",
    })
  })
})
