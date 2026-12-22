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

import { useCallback } from "react"

import type { DataEditorProps } from "@glideapps/glide-data-grid"
import { getLogger } from "loglevel"

import {
  type BaseColumn,
  toSafeString,
} from "~lib/components/widgets/DataFrame/columns"
import createDownloadLinkElement from "~lib/util/createDownloadLinkElement"
import { isNullOrUndefined } from "~lib/util/utils"

// Delimiter between cells
const CSV_DELIMITER = ","
// Quote character for cell values containing special characters
const CSV_QUOTE_CHAR = '"'
// The character used to escape the quote character within a cell
const CSV_ESCAPE_CHAR = '"'
// Delimiter between rows (newline)
const CSV_ROW_DELIMITER = "\n"
// Used to indicate Unicode encoding of a text file (for excel compatibility)
const CSV_UTF8_BOM = "\ufeff"
// Maximum batch length in UTF-16 code units. An oversized row gets its own write.
const CSV_BATCH_LENGTH = 65_536
// Regex to check if a value contains special characters that need to be escaped
const CSV_SPECIAL_CHARS_REGEX = new RegExp(
  `[${[CSV_DELIMITER, CSV_QUOTE_CHAR, CSV_ROW_DELIMITER].join("")}]`
)
const LOG = getLogger("useDataExporter")

export function toCsvRow(rowValues: unknown[]): string {
  return (
    rowValues.map(cell => escapeValue(cell)).join(CSV_DELIMITER) +
    CSV_ROW_DELIMITER
  )
}

/**
 * Escapes a cell value for CSV export.
 *
 * Makes sure that the value is a string, and special characters are escaped correctly.
 */
function escapeValue(value: unknown): string {
  if (isNullOrUndefined(value)) {
    return ""
  }
  const strValue = toSafeString(value)

  // Special chars need to be escaped:
  if (CSV_SPECIAL_CHARS_REGEX.test(strValue)) {
    // Add quotes around the value:
    return `${CSV_QUOTE_CHAR}${strValue.replaceAll(
      // Escape all quote chars if inside a quoted string:
      new RegExp(CSV_QUOTE_CHAR, "g"),
      CSV_ESCAPE_CHAR + CSV_QUOTE_CHAR
    )}${CSV_QUOTE_CHAR}`
  }

  return strValue
}

type DataExporterReturn = {
  // A callback to trigger the data download as CSV
  exportToCsv: () => void
}

/**
 * Writes CSV data to a specified writable stream using provided data table parameters.
 * Initiates by writing a UTF-8 Byte Order Mark (BOM) for Excel compatibility, followed by
 * column headers and rows constructed from the cell values obtained through `getCellContent`.
 * The function handles encoding and CSV formatting, concluding by closing the writable stream.
 *
 * @param writable - CSV sink used by both the File System Access writer and the in-memory fallback.
 * @param getCellContent - Reads a cell through glide-data-grid.
 * @param columns - Table columns to export.
 * @param numRows - Number of rows in the current table state.
 * @param maxBatchLength - Maximum batch length in UTF-16 code units.
 *
 * @returns Resolves after all CSV data has been written.
 */
async function writeCsv(
  writable: {
    write: (chunk: Uint8Array) => Promise<unknown>
    close: () => Promise<unknown>
  },
  getCellContent: DataEditorProps["getCellContent"],
  columns: BaseColumn[],
  numRows: number,
  maxBatchLength = CSV_BATCH_LENGTH
): Promise<void> {
  const textEncoder = new TextEncoder()

  // Write UTF-8 BOM for excel compatibility:
  await writable.write(textEncoder.encode(CSV_UTF8_BOM))

  // Write headers (skip button columns as they are not exportable):
  const headers: string[] = columns
    .filter(column => column.kind !== "button")
    .map(column => column.name)
  await writable.write(textEncoder.encode(toCsvRow(headers)))

  let batch = ""
  for (let row = 0; row < numRows; row++) {
    const rowData: unknown[] = []
    // Button columns are skipped because they are not exportable, but we still
    // iterate the full columns array so the loop index stays aligned with the
    // positions getCellContent expects.
    columns.forEach((column: BaseColumn, col: number) => {
      if (column.kind === "button") return
      rowData.push(column.getCellValue(getCellContent([col, row])))
    })
    const csvRow = toCsvRow(rowData)
    if (batch.length > 0 && batch.length + csvRow.length > maxBatchLength) {
      await writable.write(textEncoder.encode(batch))
      batch = ""
    }
    batch += csvRow
  }

  if (batch.length > 0) {
    await writable.write(textEncoder.encode(batch))
  }

  await writable.close()
}
/**
 * Custom hook that handles all the data export/download logic.
 *
 * @param getCellContent - The cell content getter compatible with glide-data-grid.
 * @param columns - The columns of the table.
 * @param numRows - The number of rows of the current state.
 *
 * @returns a callback to trigger the data download as CSV.
 */
function useDataExporter(
  getCellContent: DataEditorProps["getCellContent"],
  columns: BaseColumn[],
  numRows: number,
  enforceDownloadInNewTab: boolean
): DataExporterReturn {
  const exportToCsv = useCallback(async () => {
    const timestamp = new Date().toISOString().slice(0, 16).replace(":", "-")
    const suggestedName = `${timestamp}_export.csv`
    try {
      // Lazy import to prevent weird breakage in some niche cases
      // (e.g. usage within the replay.io browser). The package works well
      // in all of the common browser, but might cause some trouble in
      // less common browsers. To not crash the whole app, we just lazy import
      // this here.
      const { showSaveFilePicker } = await import("native-file-system-adapter")
      const fileHandle = await showSaveFilePicker({
        suggestedName,
        types: [{ accept: { "text/csv": [".csv"] } }],
        excludeAcceptAllOption: false,
      })

      const stream = await fileHandle.createWritable()

      await writeCsv(stream, getCellContent, columns, numRows)
    } catch (error) {
      if (error instanceof Error && error.name === "AbortError") {
        // The user has canceled the save dialog. Do nothing.
        return
      }

      try {
        LOG.warn(
          "Failed to export data as CSV with FileSystem API, trying fallback method",
          error
        )
        // Simulated WritableStream that builds CSV content in-memory for the Blob fallback method
        let csvContent = ""

        const inMemoryWriter = new WritableStream<Uint8Array>({
          write: chunk => {
            csvContent += new TextDecoder("utf-8").decode(chunk)
          },
          close: async () => {},
        })

        // Keep one row per write because TextDecoder strips a leading BOM from each chunk.
        await writeCsv(
          inMemoryWriter.getWriter(),
          getCellContent,
          columns,
          numRows,
          1
        )

        // Fallback to the old browser download method:
        const blob = new Blob([csvContent], {
          type: "text/csv;charset=utf-8;",
        })
        const url = URL.createObjectURL(blob)

        const link = createDownloadLinkElement({
          enforceDownloadInNewTab,
          url,
          filename: suggestedName,
        })

        link.style.display = "none"

        document.body.appendChild(link) // Required for FF
        link.click()
        document.body.removeChild(link) // Clean up
        URL.revokeObjectURL(url) // Free up memory
      } catch (e) {
        LOG.error("Failed to export data as CSV", e)
      }
    }
  }, [columns, numRows, getCellContent, enforceDownloadInNewTab])

  return {
    // eslint-disable-next-line @typescript-eslint/no-misused-promises
    exportToCsv,
  }
}

export default useDataExporter
