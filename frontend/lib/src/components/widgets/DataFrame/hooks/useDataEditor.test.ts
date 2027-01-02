/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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
  CompactSelection,
  type GridSelection,
  type TextCell,
} from "@glideapps/glide-data-grid"
import { renderHook } from "@testing-library/react"
import { Field, Int64, Utf8 } from "apache-arrow"
import { getLogger } from "loglevel"

import {
  type BaseColumn,
  NumberColumn,
  TextColumn,
} from "~lib/components/widgets/DataFrame/columns"
import { DataFrameCellType } from "~lib/dataframes/arrowTypeUtils"
import { notNullOrUndefined } from "~lib/util/utils"

import EditingState from "./EditingState"
import useDataEditor from "./useDataEditor"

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
    isEditable: true,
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
    isEditable: true,
    isHidden: false,
    isIndex: false,
    isPinned: false,
    isStretched: false,
    defaultValue: "foo",
    columnTypeOptions: {
      max_chars: 10,
      validate: "^[a-zA-Z]+$",
    },
  }),
]

const INITIAL_NUM_ROWS = 3
const refreshCellsMock = vi.fn()
const syncEditsMock = vi.fn()
const updateNumRows = vi.fn()
const clearSelectionMock = vi.fn()
const getOriginalIndexMock = vi.fn().mockImplementation((index: number) => {
  return index
})
const getCellContentMock = vi
  .fn()
  .mockImplementation(([col]: readonly [number]) => {
    const column = MOCK_COLUMNS[col]
    if (column.kind === "number") {
      return column.getCell(123)
    }
    return column.getCell("foo")
  })
const getSourceCellValueMock = vi
  .fn()
  .mockImplementation((column: BaseColumn) => {
    if (column.kind === "number") {
      return 123
    }
    return "foo"
  })

describe("useDataEditor hook", () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })
  it("allows to edit cells with onCellEdited", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }

    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onCellEdited !== "function") {
      throw new Error("onCellEdited is expected to be a function")
    }

    const columnToEdit = MOCK_COLUMNS[1]
    result.current.onCellEdited(
      [1, 0],
      columnToEdit.getCell("bar") as TextCell
    )
    expect(syncEditsMock).toHaveBeenCalled()
    expect(getCellContentMock).toHaveBeenCalled()
    const editedCell = editingState.current.getCell(1, 0)

    expect(notNullOrUndefined(editedCell)).toBe(true)

    // @ts-expect-error - edited cell is not narrowed from undefined
    expect(columnToEdit.getCellValue(editedCell)).toEqual("bar")

    // Check with full editing state
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      '{"edited_rows":{"0":{"column_2":"bar"}},"added_rows":[],"deleted_rows":[]}'
    )
  })

  it("clears an existing edit when a cell is edited back to the source value", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    editingState.current.setCell(1, 0, MOCK_COLUMNS[1].getCell("bar"))

    const getCellContent = vi
      .fn()
      .mockImplementation(([col, row]: readonly [number, number]) => {
        return (
          editingState.current.getCell(MOCK_COLUMNS[col].indexNumber, row) ??
          getCellContentMock([col, row])
        )
      })

    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent,
        getSourceCellValue: getSourceCellValueMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onCellEdited !== "function") {
      throw new Error("onCellEdited is expected to be a function")
    }

    result.current.onCellEdited(
      [1, 0],
      MOCK_COLUMNS[1].getCell("foo") as TextCell
    )

    expect(editingState.current.getCell(1, 0)).toBeUndefined()
    expect(syncEditsMock).toHaveBeenCalled()
    expect(refreshCellsMock).toHaveBeenCalledWith([{ cell: [1, 0] }])
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      '{"edited_rows":{},"added_rows":[],"deleted_rows":[]}'
    )
  })

  it("correctly handles indices on editing", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }

    const { result } = renderHook(() => {
      return useDataEditor({
        columns: [{ ...MOCK_COLUMNS[0], isIndex: true }, MOCK_COLUMNS[1]],
        allColumns: [{ ...MOCK_COLUMNS[0], isIndex: true }, MOCK_COLUMNS[1]],
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onCellEdited !== "function") {
      throw new Error("onCellEdited is expected to be a function")
    }

    const columnToEdit = MOCK_COLUMNS[1]
    result.current.onCellEdited(
      [1, 0],
      columnToEdit.getCell("bar") as TextCell
    )
    expect(syncEditsMock).toHaveBeenCalled()
    expect(getCellContentMock).toHaveBeenCalled()
    const editedCell = editingState.current.getCell(1, 0)

    expect(notNullOrUndefined(editedCell)).toBe(true)

    // @ts-expect-error - edited cell is not narrowed from undefined
    expect(columnToEdit.getCellValue(editedCell)).toEqual("bar")

    // Check with full editing state
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      '{"edited_rows":{"0":{"column_2":"bar"}},"added_rows":[],"deleted_rows":[]}'
    )
  })

  it("applies cell edits from pasted data via onPaste", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onPaste !== "function") {
      throw new Error("onPaste is expected to be a function")
    }

    // Paste in some data into the second row:
    result.current.onPaste([0, 1], [["321", "bar", "baz"]])

    expect(syncEditsMock).toHaveBeenCalled()
    expect(getCellContentMock).toHaveBeenCalled()

    // Check edited data from first column
    const cell1 = editingState.current.getCell(0, 1)
    expect(notNullOrUndefined(cell1)).toBe(true)

    // @ts-expect-error - edited cell is not narrowed from undefined
    expect(MOCK_COLUMNS[0].getCellValue(cell1)).toEqual(321)

    // Check data from second column
    const cell2 = editingState.current.getCell(1, 1)
    expect(cell2).not.toBeNull()

    // @ts-expect-error - edited cell is not narrowed from undefined
    expect(MOCK_COLUMNS[1].getCellValue(cell2)).toEqual("bar")

    // Check with full editing state
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      '{"edited_rows":{"1":{"column_1":321,"column_2":"bar"}},"added_rows":[],"deleted_rows":[]}'
    )
  })

  it("clears an existing edit when pasted data matches the source value", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    editingState.current.setCell(1, 0, MOCK_COLUMNS[1].getCell("bar"))

    const getCellContent = vi
      .fn()
      .mockImplementation(([col, row]: readonly [number, number]) => {
        return (
          editingState.current.getCell(MOCK_COLUMNS[col].indexNumber, row) ??
          getCellContentMock([col, row])
        )
      })

    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent,
        getSourceCellValue: getSourceCellValueMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onPaste !== "function") {
      throw new Error("onPaste is expected to be a function")
    }

    result.current.onPaste([1, 0], [["foo"]])

    expect(editingState.current.getCell(1, 0)).toBeUndefined()
    expect(syncEditsMock).toHaveBeenCalled()
    expect(refreshCellsMock).toHaveBeenCalledWith([{ cell: [1, 0] }])
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      '{"edited_rows":{},"added_rows":[],"deleted_rows":[]}'
    )
  })

  it("adds new rows from pasted data via onPaste", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onPaste !== "function") {
      throw new Error("onPaste is expected to be a function")
    }

    // Paste in two rows into the last row
    result.current.onPaste(
      [0, INITIAL_NUM_ROWS - 1],
      [
        ["321", "bar", "baz"],
        ["432", "lorem", "ipsum"],
      ]
    )

    // This should have added one row:
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS + 1)

    expect(syncEditsMock).toHaveBeenCalled()
    expect(getCellContentMock).toHaveBeenCalled()

    // Check with full editing state:
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      '{"edited_rows":{"2":{"column_1":321,"column_2":"bar"}},"added_rows":[{"column_1":432,"column_2":"lorem"}],"deleted_rows":[]}'
    )
  })

  it("doesn't add new rows from pasted data via onPaste if canAddRows is false", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: false,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onPaste !== "function") {
      throw new Error("onPaste is expected to be a function")
    }

    // Paste in two rows into the last row
    result.current.onPaste(
      [0, INITIAL_NUM_ROWS - 1],
      [
        ["321", "bar", "baz"],
        ["432", "lorem", "ipsum"],
      ]
    )

    // This should not have added any rows since canAddRows is false
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS)

    expect(syncEditsMock).toHaveBeenCalled()
    expect(getCellContentMock).toHaveBeenCalled()

    // Check with full editing state:
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      '{"edited_rows":{"2":{"column_1":321,"column_2":"bar"}},"added_rows":[],"deleted_rows":[]}'
    )
  })

  it("allows to add new rows via onRowAppended", async () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onRowAppended !== "function") {
      throw new Error("onRowAppended is expected to be a function")
    }

    await result.current.onRowAppended()

    // This should have added one row
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS + 1)

    expect(syncEditsMock).toHaveBeenCalled()
  })

  it("uses default values for new rows in onRowAppended", async () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onRowAppended !== "function") {
      throw new Error("onRowAppended is expected to be a function")
    }

    await result.current.onRowAppended()

    // Check with full editing state:
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      '{"edited_rows":{},"added_rows":[{"column_2":"foo"}],"deleted_rows":[]}'
    )
  })

  it("creates cells for hidden columns when row is appended (issue #13915)", async () => {
    // This test verifies the fix for issue #13915 where adding rows to data_editor
    // and then showing a hidden column caused an error because cells were not
    // created for hidden columns.
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }

    // Create a hidden column that simulates the index column being hidden
    const hiddenColumn = NumberColumn({
      id: "hidden_column",
      name: "hidden_column",
      title: "hidden_column",
      indexNumber: 2, // Different index number
      arrowType: {
        type: DataFrameCellType.DATA,
        arrowField: new Field("hidden_column", new Int64(), true),
        pandasType: {
          field_name: "hidden_column",
          name: "hidden_column",
          pandas_type: "int64",
          numpy_type: "int64",
          metadata: null,
        },
      },
      isEditable: false,
      isHidden: true, // This column is hidden
      isIndex: true, // Simulates the index column
      isPinned: false,
      isStretched: false,
    })

    // allColumns includes the hidden column, but columns (visible) does not
    const allColumnsWithHidden = [...MOCK_COLUMNS, hiddenColumn]
    const visibleColumns = MOCK_COLUMNS

    const { result } = renderHook(() => {
      return useDataEditor({
        columns: visibleColumns, // Only visible columns
        allColumns: allColumnsWithHidden, // Includes hidden column
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onRowAppended !== "function") {
      throw new Error("onRowAppended is expected to be a function")
    }

    // Baseline assertion: verify the cell for the hidden column doesn't exist yet
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS)

    await result.current.onRowAppended()

    // Verify a row was added
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS + 1)

    // Verify that a cell was created for the hidden column (index 2)
    // The new row is at index INITIAL_NUM_ROWS (0-indexed)
    const hiddenColumnCell = editingState.current.getCell(
      2,
      INITIAL_NUM_ROWS // The newly added row
    )
    expect(notNullOrUndefined(hiddenColumnCell)).toBe(true)

    // Also verify cells exist for the visible columns
    const visibleCell1 = editingState.current.getCell(0, INITIAL_NUM_ROWS)
    const visibleCell2 = editingState.current.getCell(1, INITIAL_NUM_ROWS)
    expect(notNullOrUndefined(visibleCell1)).toBe(true)
    expect(notNullOrUndefined(visibleCell2)).toBe(true)
  })

  it("doesn't allow to add new rows via onRowAppended if canAddRows is false", async () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: false,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onRowAppended !== "function") {
      throw new Error("onRowAppended is expected to be a function")
    }

    await result.current.onRowAppended()

    // Row addition is deactivated, this should not add any rows
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS)

    expect(syncEditsMock).toHaveBeenCalledTimes(0)
  })

  it("allows to delete cell content via onDelete", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onDelete !== "function") {
      throw new Error("onDelete is expected to be a function")
    }

    // Mock selection to delete cell 0,0
    const deleteCellSelection = {
      current: {
        range: { x: 0, y: 0, width: 1, height: 1 },
      },
      rows: CompactSelection.empty(),
      columns: CompactSelection.empty(),
    } as GridSelection

    // Delete the cell content for 0,0 -> changes the value to null
    result.current.onDelete(deleteCellSelection)

    expect(syncEditsMock).toHaveBeenCalled()
    expect(refreshCellsMock).toHaveBeenCalledWith([{ cell: [0, 0] }])

    // The value of cell 0,0 should be null
    const cell1 = editingState.current.getCell(0, 0)

    expect(notNullOrUndefined(cell1)).toBe(true)

    // @ts-expect-error - edited cell is not narrowed from undefined
    expect(MOCK_COLUMNS[0].getCellValue(cell1)).toEqual(null)

    // Check with full editing state
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      '{"edited_rows":{"0":{"column_1":null}},"added_rows":[],"deleted_rows":[]}'
    )
  })

  it("allows to delete rows via onDelete", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onDelete !== "function") {
      throw new Error("onDelete is expected to be a function")
    }

    // Mock selection to delete row 1
    const deleteRowSelection = {
      current: undefined,
      rows: CompactSelection.fromSingleSelection(1),
      columns: CompactSelection.empty(),
    } as GridSelection

    // Delete the row
    result.current.onDelete(deleteRowSelection)

    // The number of rows should be one less
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS - 1)

    expect(syncEditsMock).toHaveBeenCalled()

    // Check with full editing state
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      `{"edited_rows":{},"added_rows":[],"deleted_rows":[1]}`
    )
  })

  it("doesn't allow to delete rows via onDelete if canDeleteRows is false", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: false,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onDelete !== "function") {
      throw new Error("onDelete is expected to be a function")
    }

    // Mock selection to delete row 1
    const deleteRowSelection = {
      current: undefined,
      rows: CompactSelection.fromSingleSelection(1),
      columns: CompactSelection.empty(),
    } as GridSelection

    // Delete the row
    result.current.onDelete(deleteRowSelection)

    // The number of rows should be same since row deletion is not allowed:
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS)

    expect(syncEditsMock).toHaveBeenCalledTimes(0)

    // Check with full editing state
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      `{"edited_rows":{},"added_rows":[],"deleted_rows":[]}`
    )
  })

  it("allows deleting rows but not adding rows in DELETE_ONLY mode", () => {
    // This test simulates DELETE_ONLY mode where canDeleteRows=true but canAddRows=false
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: false,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onPaste !== "function") {
      throw new Error("onPaste is expected to be a function")
    }
    if (typeof result.current.onDelete !== "function") {
      throw new Error("onDelete is expected to be a function")
    }

    // Try to paste data that would add a new row
    result.current.onPaste(
      [0, INITIAL_NUM_ROWS - 1],
      [
        ["321", "bar"],
        ["432", "lorem"], // This would add a new row if canAddRows was true
      ]
    )

    // Should NOT have added any rows since canAddRows is false
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS)

    // But deleting rows should still work
    const deleteRowSelection = {
      current: undefined,
      rows: CompactSelection.fromSingleSelection(1),
      columns: CompactSelection.empty(),
    } as GridSelection

    result.current.onDelete(deleteRowSelection)

    // Row should be deleted
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS - 1)

    // Check the editing state shows the edit but no added rows
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      '{"edited_rows":{"2":{"column_1":321,"column_2":"bar"}},"added_rows":[],"deleted_rows":[1]}'
    )
  })

  it("allows adding rows but not deleting rows in ADD_ONLY mode", () => {
    // This test simulates ADD_ONLY mode where canAddRows=true but canDeleteRows=false
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }
    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: false,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.onPaste !== "function") {
      throw new Error("onPaste is expected to be a function")
    }
    if (typeof result.current.onDelete !== "function") {
      throw new Error("onDelete is expected to be a function")
    }

    // Paste data that adds a new row - this should work
    result.current.onPaste(
      [0, INITIAL_NUM_ROWS - 1],
      [
        ["321", "bar"],
        ["432", "lorem"], // This adds a new row
      ]
    )

    // Should have added one row since canAddRows is true
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS + 1)

    // Try to delete a row - this should NOT work
    const deleteRowSelection = {
      current: undefined,
      rows: CompactSelection.fromSingleSelection(1),
      columns: CompactSelection.empty(),
    } as GridSelection

    result.current.onDelete(deleteRowSelection)

    // Row count should remain the same since canDeleteRows is false
    expect(editingState.current.getNumRows()).toEqual(INITIAL_NUM_ROWS + 1)

    // Check the editing state shows the added row but no deleted rows
    expect(editingState.current.toJson(MOCK_COLUMNS)).toEqual(
      '{"edited_rows":{"2":{"column_1":321,"column_2":"bar"}},"added_rows":[{"column_1":432,"column_2":"lorem"}],"deleted_rows":[]}'
    )
  })

  it("calls validateInput and returns false on invalid data.", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }

    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.validateCell !== "function") {
      throw new Error("validateCell is expected to be a function")
    }

    const columnToValidate = MOCK_COLUMNS[1]
    const invalidValue = columnToValidate.getCell("12345") as TextCell
    const validationResult = result.current.validateCell(
      [1, 0],
      invalidValue,
      columnToValidate.getCell(undefined)
    )

    expect(validationResult).toEqual(false)
  })

  it("calls validateInput and corrects invalid input.", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }

    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.validateCell !== "function") {
      throw new Error("validateCell is expected to be a function")
    }

    const columnToValidate = MOCK_COLUMNS[1]
    const invalidValue = columnToValidate.getCell("abcdefghijk") as TextCell
    const validationResult = result.current.validateCell(
      [1, 0],
      invalidValue,
      columnToValidate.getCell(undefined)
    )
    expect((validationResult as TextCell).data).toEqual("abcdefghij")
  })

  it("calls validateInput and returns true on valid data.", () => {
    const editingState = {
      current: new EditingState(INITIAL_NUM_ROWS),
    }

    const { result } = renderHook(() => {
      return useDataEditor({
        columns: MOCK_COLUMNS,
        allColumns: MOCK_COLUMNS,
        canAddRows: true,
        canDeleteRows: true,
        editingState,
        getCellContent: getCellContentMock,
        getOriginalIndex: getOriginalIndexMock,
        refreshCells: refreshCellsMock,
        updateNumRows,
        syncEditState: syncEditsMock,
        clearSelection: clearSelectionMock,
      })
    })

    if (typeof result.current.validateCell !== "function") {
      throw new Error("validateCell is expected to be a function")
    }

    const columnToValidate = MOCK_COLUMNS[1]

    const validValue = columnToValidate.getCell("abcde") as TextCell
    const validResult = result.current.validateCell(
      [1, 0],
      validValue,
      columnToValidate.getCell(undefined)
    )

    expect(validResult).toEqual(true)
  })

  describe("rejected and ignored edits", () => {
    const NO_EDITS_JSON =
      '{"edited_rows":{},"added_rows":[],"deleted_rows":[]}'

    const renderDataEditor = (
      columns: BaseColumn[] = MOCK_COLUMNS
    ): {
      editor: Required<ReturnType<typeof useDataEditor>>
      editingState: { current: EditingState }
    } => {
      const editingState = { current: new EditingState(INITIAL_NUM_ROWS) }
      const { result } = renderHook(() =>
        useDataEditor({
          columns,
          allColumns: columns,
          canAddRows: true,
          canDeleteRows: true,
          editingState,
          getCellContent: getCellContentMock,
          getOriginalIndex: getOriginalIndexMock,
          refreshCells: refreshCellsMock,
          updateNumRows,
          syncEditState: syncEditsMock,
          clearSelection: clearSelectionMock,
        })
      )
      return {
        editor: result.current as Required<ReturnType<typeof useDataEditor>>,
        editingState,
      }
    }

    it.each([
      {
        description: "the column is not editable",
        columns: [MOCK_COLUMNS[0], { ...MOCK_COLUMNS[1], isEditable: false }],
        value: "bar",
      },
      {
        description: "the value did not change",
        columns: MOCK_COLUMNS,
        value: "foo",
      },
    ])("does not store an edit when $description", ({ columns, value }) => {
      const { editor, editingState } = renderDataEditor(columns)

      editor.onCellEdited([1, 0], columns[1].getCell(value) as TextCell)

      expect(editingState.current.toJson(columns)).toBe(NO_EDITS_JSON)
      expect(syncEditsMock).not.toHaveBeenCalled()
    })

    it("logs a warning instead of storing an edit that fails validation", () => {
      const warnSpy = vi
        .spyOn(getLogger("useDataEditor"), "warn")
        .mockImplementation(() => {})
      const { editor, editingState } = renderDataEditor()

      // The column only accepts letters.
      editor.onCellEdited([1, 0], MOCK_COLUMNS[1].getCell("123") as TextCell)

      expect(warnSpy).toHaveBeenCalledExactlyOnceWith(
        expect.stringContaining("Not applying the cell edit")
      )
      expect(editingState.current.toJson(MOCK_COLUMNS)).toBe(NO_EDITS_JSON)
      expect(syncEditsMock).not.toHaveBeenCalled()

      warnSpy.mockRestore()
    })

    it("leaves a deletion without selected rows or cells to the grid", () => {
      const { editor, editingState } = renderDataEditor()

      const result = editor.onDelete({
        current: undefined,
        rows: CompactSelection.empty(),
        columns: CompactSelection.fromSingleSelection(0),
      })

      expect(result).toBe(true)
      expect(editingState.current.toJson(MOCK_COLUMNS)).toBe(NO_EDITS_JSON)
      expect(syncEditsMock).not.toHaveBeenCalled()
    })

    it("does not clear cells of required columns", () => {
      const columns = [{ ...MOCK_COLUMNS[0], isRequired: true }]
      const { editor, editingState } = renderDataEditor(columns)

      const result = editor.onDelete({
        current: {
          cell: [0, 0],
          range: { x: 0, y: 0, width: 1, height: 1 },
          rangeStack: [],
        },
        rows: CompactSelection.empty(),
        columns: CompactSelection.empty(),
      })

      expect(result).toBe(false)
      expect(editingState.current.toJson(columns)).toBe(NO_EDITS_JSON)
      expect(refreshCellsMock).not.toHaveBeenCalled()
    })

    it("accepts any value for columns without input validation", () => {
      const { editor } = renderDataEditor([
        { ...MOCK_COLUMNS[1], validateInput: undefined },
      ])
      const cell = MOCK_COLUMNS[1].getCell("123") as TextCell

      expect(editor.validateCell([0, 0], cell, cell)).toBe(true)
    })
  })
})
