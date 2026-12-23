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

import type { GridCell } from "@glideapps/glide-data-grid"
import { renderHook, waitFor } from "@testing-library/react"
import { Field, Int64, Utf8 } from "apache-arrow"
import { showSaveFilePicker } from "native-file-system-adapter"

import {
  type BaseColumn,
  NumberColumn,
  TextColumn,
} from "~lib/components/widgets/DataFrame/columns"
import ButtonColumn from "~lib/components/widgets/DataFrame/columns/ButtonColumn"
import { DataFrameCellType } from "~lib/dataframes/arrowTypeUtils"

import useDataExporter, { toCsvRow } from "./useDataExporter"

const mockWrite = vi.fn<(chunk: Uint8Array) => void>()
const mockClose = vi.fn()

// The native-file-system-adapter is not available in tests, so we need to mock it.
vi.mock("native-file-system-adapter", () => ({
  showSaveFilePicker: vi.fn().mockImplementation((_object: unknown) => {
    return {
      createWritable: vi.fn().mockImplementation(() => {
        return {
          write: mockWrite,
          close: mockClose,
        }
      }),
    }
  }),
}))

const MOCK_COLUMNS: BaseColumn[] = [
  NumberColumn({
    id: "column_1",
    name: "column_1",
    title: "column_1",
    indexNumber: 0,
    arrowType: {
      type: DataFrameCellType.DATA,
      arrowField: new Field("column_1", new Int64(), true),
      pandasType: {
        field_name: "column_1",
        name: "column_1",
        pandas_type: "int64",
        numpy_type: "int64",
        metadata: null,
      },
    },
    isEditable: false,
    isHidden: false,
    isIndex: false,
    isPinned: false,
    isStretched: false,
  }),
  TextColumn({
    id: "column_2",
    name: "column_2",
    title: "column_2",
    indexNumber: 1,
    arrowType: {
      type: DataFrameCellType.DATA,
      arrowField: new Field("column_2", new Utf8(), true),
      pandasType: {
        field_name: "column_2",
        name: "column_2",
        pandas_type: "unicode",
        numpy_type: "object",
        metadata: null,
      },
    },
    isEditable: false,
    isHidden: false,
    isIndex: false,
    isPinned: false,
    isStretched: false,
    columnTypeOptions: {},
  }),
]

const NUM_ROWS = 5

const getCellContentMock = vi
  .fn()
  .mockImplementation(([col]: readonly [number]) => {
    const column = MOCK_COLUMNS[col]
    if (column.kind === "number") {
      return column.getCell(123)
    }
    return column.getCell("foo")
  })

describe("toCsvRow", () => {
  it.each([
    [["foo", "bar"], "foo,bar\n"],
    [[1, 2], "1,2\n"],
    // Correctly escapes if value has comma:
    [["foo,bar", "baz"], '"foo,bar",baz\n'],
    // Correctly escapes if value has quote:
    [['foo"bar', "baz"], '"foo""bar",baz\n'],
    [["foo,,,bar", "baz,"], '"foo,,,bar","baz,"\n'],
    [[true, 10.123141], "true,10.123141\n"],
  ])("converts %p to a valid CSV row: %p", (input, expected) => {
    expect(toCsvRow(input)).toEqual(expected)
  })

  it("handles null and undefined values", () => {
    expect(toCsvRow([null, undefined, "value"])).toEqual(",,value\n")
  })

  it("handles values with newlines", () => {
    expect(toCsvRow(["line1\nline2", "normal"])).toEqual(
      '"line1\nline2",normal\n'
    )
  })

  it("handles empty array", () => {
    expect(toCsvRow([])).toEqual("\n")
  })

  it("handles values with multiple special characters", () => {
    expect(toCsvRow(['value with, comma and "quote"'])).toEqual(
      '"value with, comma and ""quote"""\n'
    )
  })
})

describe("useDataExporter hook", () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it("writes complete CSV rows in bounded batches", async () => {
    const column = MOCK_COLUMNS[1]
    // Use multibyte text to check that the batch limit uses UTF-16 code units.
    // Each short row takes 16,385 units with its newline, so three rows fit.
    const text = "é".repeat(16_383)
    const shortRows = ["a", "b", "c", "d"].map(prefix => `${prefix}${text}`)
    const oversizedValue = "é".repeat(65_536)
    const values = [...shortRows, oversizedValue, "last"]
    const getCellContent = ([, row]: readonly [number, number]): GridCell =>
      column.getCell(values[row])
    const { result } = renderHook(() =>
      useDataExporter(getCellContent, [column], values.length, false)
    )

    result.current.exportToCsv()

    await waitFor(() => {
      expect(mockClose).toHaveBeenCalledTimes(1)
    })

    expect(mockWrite).toHaveBeenCalledTimes(6)
    const decoder = new TextDecoder("utf-8", { ignoreBOM: true })
    expect(
      mockWrite.mock.calls.map(([chunk]) => decoder.decode(chunk))
    ).toEqual([
      "\ufeff",
      "column_2\n",
      `${shortRows.slice(0, 3).join("\n")}\n`,
      `${shortRows[3]}\n`,
      `${oversizedValue}\n`,
      "last\n",
    ])
  })

  it("correctly creates a file picker", async () => {
    const { result } = renderHook(() => {
      return useDataExporter(getCellContentMock, MOCK_COLUMNS, NUM_ROWS, false)
    })

    if (typeof result.current.exportToCsv !== "function") {
      throw new Error("exportToCsv is expected to be a function")
    }

    const timestamp = new Date().toISOString().slice(0, 16).replace(":", "-")
    result.current.exportToCsv()

    await waitFor(() => {
      expect(showSaveFilePicker).toHaveBeenCalledTimes(1)
    })
    expect(showSaveFilePicker).toHaveBeenCalledWith({
      excludeAcceptAllOption: false,
      suggestedName: `${timestamp}_export.csv`,
      types: [{ accept: { "text/csv": [".csv"] } }],
    })
  })

  it("does nothing when user cancels file picker (AbortError)", async () => {
    // Mock the file picker to throw an AbortError
    vi.mocked(showSaveFilePicker).mockRejectedValueOnce(
      Object.assign(new Error("User cancelled"), { name: "AbortError" })
    )

    const { result } = renderHook(() => {
      return useDataExporter(getCellContentMock, MOCK_COLUMNS, NUM_ROWS, false)
    })

    // Should not throw
    await expect(result.current.exportToCsv()).resolves.toBeUndefined()

    // Should not trigger fallback method
    expect(mockWrite).not.toHaveBeenCalled()
  })

  it("falls back to blob download when file picker fails", async () => {
    // Create mock for URL methods and document manipulation
    const mockCreateObjectURL = vi.fn().mockReturnValue("blob:mock-url")
    const mockRevokeObjectURL = vi.fn()
    const mockClick = vi.fn()
    const mockAppendChild = vi.fn()
    const mockRemoveChild = vi.fn()

    // Save originals
    const originalCreateObjectURL = URL.createObjectURL
    const originalRevokeObjectURL = URL.revokeObjectURL
    const originalAppendChild = document.body.appendChild
    const originalRemoveChild = document.body.removeChild

    // Mock URL methods
    URL.createObjectURL = mockCreateObjectURL
    URL.revokeObjectURL = mockRevokeObjectURL

    // Mock document.body methods
    document.body.appendChild = mockAppendChild.mockImplementation(node => {
      // Mock the click method on the link element
      ;(node as HTMLAnchorElement).click = mockClick
      return node
    })
    document.body.removeChild = mockRemoveChild

    // Mock the file picker to throw a generic error (not AbortError)
    vi.mocked(showSaveFilePicker).mockRejectedValueOnce(
      new Error("File system not available")
    )

    const column = MOCK_COLUMNS[1]
    const { result } = renderHook(() =>
      useDataExporter(() => column.getCell("\ufefffoo"), [column], 2, false)
    )

    result.current.exportToCsv()

    await waitFor(() => {
      expect(mockCreateObjectURL).toHaveBeenCalled()
    })

    // The Blob omits the BOM at the start of the file and at the start of each row.
    expect(mockCreateObjectURL).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "text/csv;charset=utf-8;",
        size: "column_2\nfoo\nfoo\n".length,
      })
    )

    // Verify link was clicked and cleaned up
    expect(mockClick).toHaveBeenCalled()
    expect(mockRevokeObjectURL).toHaveBeenCalledWith("blob:mock-url")

    // Restore originals
    URL.createObjectURL = originalCreateObjectURL
    URL.revokeObjectURL = originalRevokeObjectURL
    document.body.appendChild = originalAppendChild
    document.body.removeChild = originalRemoveChild
  })

  it("handles zero rows correctly", async () => {
    const { result } = renderHook(() => {
      return useDataExporter(getCellContentMock, MOCK_COLUMNS, 0, false)
    })

    result.current.exportToCsv()

    const textEncoder = new TextEncoder()

    await waitFor(() => {
      // Should still write BOM and headers
      expect(mockWrite).toHaveBeenCalledWith(textEncoder.encode("\ufeff"))
    })

    // Number of writes: 1 for BOM + 1 for header + 0 rows
    expect(mockWrite).toHaveBeenCalledTimes(2)
    expect(mockClose).toHaveBeenCalledTimes(1)
  })

  it("excludes button columns from the CSV export while keeping column alignment", async () => {
    const buttonColumn = ButtonColumn({
      id: "actions",
      name: "actions",
      title: "actions",
      indexNumber: 1,
      arrowType: {
        type: DataFrameCellType.DATA,
        arrowField: new Field("actions", new Utf8(), true),
        pandasType: {
          field_name: "actions",
          name: "actions",
          pandas_type: "unicode",
          numpy_type: "object",
          metadata: null,
        },
      },
      isEditable: false,
      isHidden: false,
      isIndex: false,
      isPinned: false,
      isStretched: false,
    })

    // Place the button column *between* the two data columns to verify the
    // exporter keeps the original column index alignment when skipping it.
    const columnsWithButton: BaseColumn[] = [
      MOCK_COLUMNS[0], // number column at index 0
      buttonColumn, // button column at index 1 (must be skipped)
      MOCK_COLUMNS[1], // text column at index 2
    ]

    const getCellContentWithButtonMock = vi
      .fn()
      .mockImplementation(([col]: readonly [number]) => {
        const column = columnsWithButton[col]
        if (column.kind === "number") {
          return column.getCell(123)
        }
        if (column.kind === "button") {
          return column.getCell("Click me")
        }
        return column.getCell("foo")
      })

    const { result } = renderHook(() => {
      return useDataExporter(
        getCellContentWithButtonMock,
        columnsWithButton,
        1,
        false
      )
    })

    result.current.exportToCsv()

    const textEncoder = new TextEncoder()

    await waitFor(() => {
      expect(getCellContentWithButtonMock).toHaveBeenCalled()
    })

    // Header skips the button column:
    expect(mockWrite).toHaveBeenCalledWith(
      textEncoder.encode("column_1,column_2\n")
    )
    // Row skips the button column but keeps the data columns read from their
    // original indices (number at 0, text at 2):
    expect(mockWrite).toHaveBeenCalledWith(textEncoder.encode("123,foo\n"))
    // The button column index (1) must never be read for export:
    expect(getCellContentWithButtonMock).not.toHaveBeenCalledWith([1, 0])
  })

  it("handles null cell values", async () => {
    const getCellWithNullMock = vi
      .fn()
      .mockImplementation(([col]: readonly [number]) => {
        const column = MOCK_COLUMNS[col]
        // Return null for the first column
        if (col === 0) {
          return column.getCell(null)
        }
        return column.getCell("foo")
      })

    const { result } = renderHook(() => {
      return useDataExporter(getCellWithNullMock, MOCK_COLUMNS, 1, false)
    })

    result.current.exportToCsv()

    const textEncoder = new TextEncoder()

    await waitFor(() => {
      expect(getCellWithNullMock).toHaveBeenCalled()
    })

    // Should handle null values gracefully (empty string in CSV)
    expect(mockWrite).toHaveBeenCalledWith(textEncoder.encode(",foo\n"))
  })
})
