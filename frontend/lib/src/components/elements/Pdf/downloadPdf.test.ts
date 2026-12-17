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

import {
  downloadPdfData,
  getPdfDownloadFileName,
  OBJECT_URL_REVOKE_DELAY_MS,
} from "./downloadPdf"

describe("getPdfDownloadFileName", () => {
  it.each([
    ["report.pdf", "report.pdf"],
    ["Report.PDF", "Report.PDF"],
    ["  Q3 report.pdf ", "Q3 report.pdf"],
    ["download", "download.pdf"],
    ["notes.txt", "notes.txt.pdf"],
    ["", "document.pdf"],
    ["   ", "document.pdf"],
  ])("returns a .pdf name for %j", (fileName, expected) => {
    expect(getPdfDownloadFileName(fileName)).toBe(expected)
  })
})

describe("downloadPdfData", () => {
  const createObjectURL = vi.fn(() => "blob:pdf-download")
  const revokeObjectURL = vi.fn()

  beforeEach(() => {
    vi.useFakeTimers()
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL, revokeObjectURL })
    )
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    createObjectURL.mockClear()
    revokeObjectURL.mockClear()
  })

  it("clicks a temporary link to the bytes and revokes it later", () => {
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function (this: HTMLAnchorElement) {
        // Firefox needs the link in the document when it is clicked.
        expect(this).toBeInTheDocument()
      })
    const data = new Uint8Array([37, 80, 68, 70])

    downloadPdfData({
      data,
      fileName: "report",
      enforceDownloadInNewTab: false,
    })

    expect(clickSpy).toHaveBeenCalledTimes(1)
    const link = clickSpy.mock.contexts[0] as HTMLAnchorElement
    expect(link).toHaveAttribute("download", "report.pdf")
    expect(link).toHaveAttribute("href", "blob:pdf-download")
    expect(link).not.toBeInTheDocument()

    // The browser may still read the URL after the click.
    expect(revokeObjectURL).not.toHaveBeenCalled()
    vi.advanceTimersByTime(OBJECT_URL_REVOKE_DELAY_MS)
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:pdf-download")
  })
})
