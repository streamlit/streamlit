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
  type GridCell,
  GridCellKind,
  type TextCell,
} from "@glideapps/glide-data-grid"
import { Field, Utf8 } from "apache-arrow"

import {
  type BaseColumnProps,
  TextColumn,
} from "~lib/components/widgets/DataFrame/columns"
import { DataFrameCellType } from "~lib/dataframes/arrowTypeUtils"

import EditingState from "./EditingState"

const MOCK_TEXT_CELL_1: TextCell = {
  kind: GridCellKind.Text,
  displayData: "foo",
  data: "foo",
  allowOverlay: true,
}

const MOCK_TEXT_CELL_2: TextCell = {
  kind: GridCellKind.Text,
  displayData: "foo",
  data: "foo",
  allowOverlay: true,
}

const MOCK_TEXT_MISSING_CELL = {
  kind: GridCellKind.Text,
  displayData: "",
  data: "",
  isMissingValue: true,
  allowOverlay: true,
} as TextCell

describe("EditingState class", () => {
  it("allows to set edited cells", () => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)
    editingState.setCell(0, 0, MOCK_TEXT_CELL_1)
    expect(editingState.getCell(0, 0)).toEqual(MOCK_TEXT_CELL_1)
    expect(editingState.getCell(1, 1)).toEqual(undefined)

    // Overwrite cell
    editingState.setCell(0, 0, MOCK_TEXT_CELL_2)
    expect(editingState.getCell(0, 0)).toEqual(MOCK_TEXT_CELL_2)
  })

  it("allows to clear edited cells", () => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)
    editingState.setCell(0, 0, MOCK_TEXT_CELL_1)

    editingState.clearCell(0, 0)

    expect(editingState.getCell(0, 0)).toBeUndefined()

    const visitedCells: Array<[number, number, GridCell]> = []
    editingState.forEachEditedCell((col, row, cell) => {
      visitedCells.push([col, row, cell])
    })
    expect(visitedCells).toEqual([])
  })

  it("does not clear cells in added rows", () => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)
    const rowCells: Map<number, GridCell> = new Map()
    rowCells.set(0, MOCK_TEXT_CELL_1)
    editingState.addRow(rowCells)

    editingState.clearCell(0, NUM_OF_ROWS)

    expect(editingState.getCell(0, NUM_OF_ROWS)).toEqual(MOCK_TEXT_CELL_1)
  })

  it("keeps other edits when clearing a cell in a row without edits", () => {
    const editingState = new EditingState(3)
    editingState.setCell(0, 0, MOCK_TEXT_CELL_1)

    editingState.clearCell(0, 1)

    expect(editingState.getCell(0, 0)).toEqual(MOCK_TEXT_CELL_1)
    expect(editingState.getCell(0, 1)).toBeUndefined()
  })

  it("ignores edits to an added row that does not exist", () => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)

    editingState.setCell(0, NUM_OF_ROWS, MOCK_TEXT_CELL_1)

    expect(editingState.getNumRows()).toBe(NUM_OF_ROWS)
    expect(editingState.toJson([])).toBe(
      '{"edited_rows":{},"added_rows":[],"deleted_rows":[]}'
    )
  })

  it("only shifts the original index of rows after a deleted row", () => {
    const editingState = new EditingState(5)
    editingState.deleteRows([1, 3])

    // Rows 0, 2, and 4 of the source data are left.
    expect(
      [0, 1, 2].map(row => editingState.getOriginalRowIndex(row))
    ).toEqual([0, 2, 4])
  })

  it("iterates over edited cells and allows clearing during iteration", () => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)
    editingState.setCell(0, 0, MOCK_TEXT_CELL_1)
    editingState.setCell(1, 2, MOCK_TEXT_CELL_2)

    const rowCells: Map<number, GridCell> = new Map()
    rowCells.set(0, MOCK_TEXT_CELL_1)
    editingState.addRow(rowCells)

    const visitedCells: Array<[number, number, GridCell]> = []
    editingState.forEachEditedCell((col, row, cell) => {
      visitedCells.push([col, row, cell])
      editingState.clearCell(col, row)
    })

    expect(visitedCells).toEqual([
      [0, 0, MOCK_TEXT_CELL_1],
      [1, 2, MOCK_TEXT_CELL_2],
    ])
    expect(editingState.getCell(0, 0)).toBeUndefined()
    expect(editingState.getCell(1, 2)).toBeUndefined()
    expect(editingState.getCell(0, NUM_OF_ROWS)).toEqual(MOCK_TEXT_CELL_1)
  })

  it("allows to add rows", () => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)

    const rowCells: Map<number, GridCell> = new Map()
    rowCells.set(0, MOCK_TEXT_CELL_1)
    rowCells.set(1, MOCK_TEXT_CELL_2)

    // Add a row and check values
    editingState.addRow(rowCells)
    expect(editingState.getNumRows()).toEqual(NUM_OF_ROWS + 1)
    expect(editingState.isAddedRow(2)).toEqual(false)
    expect(editingState.isAddedRow(3)).toEqual(true)
    expect(editingState.getCell(0, 3)).toEqual(MOCK_TEXT_CELL_1)
    expect(editingState.getCell(1, 3)).toEqual(MOCK_TEXT_CELL_2)

    // Add another row
    editingState.addRow(rowCells)
    expect(editingState.getNumRows()).toEqual(NUM_OF_ROWS + 2)
    expect(editingState.getCell(0, 4)).toEqual(MOCK_TEXT_CELL_1)
    expect(editingState.getCell(1, 4)).toEqual(MOCK_TEXT_CELL_2)
  })

  it("allows to delete a single row", () => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)

    // Delete first row
    editingState.deleteRow(0)
    expect(editingState.getNumRows()).toEqual(NUM_OF_ROWS - 1)

    // The current row 0 should be the original row 1
    expect(editingState.getOriginalRowIndex(0)).toEqual(1)
  })

  it("allows to add and delete multiple rows", () => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)

    const rowCells: Map<number, GridCell> = new Map()
    rowCells.set(0, MOCK_TEXT_CELL_1)
    rowCells.set(1, MOCK_TEXT_CELL_2)

    // Add two rows
    editingState.addRow(rowCells)
    editingState.addRow(rowCells)
    // Should have 5 rows
    expect(editingState.getNumRows()).toEqual(NUM_OF_ROWS + 2)

    // Delete one row
    editingState.deleteRow(3)
    // Should have 4 rows
    expect(editingState.getNumRows()).toEqual(NUM_OF_ROWS + 1)
    // Last row should be an edited row
    let LAST_ROW_ID = editingState.getOriginalRowIndex(
      editingState.getNumRows() - 1
    )
    expect(editingState.isAddedRow(LAST_ROW_ID)).toEqual(true)
    expect(editingState.getCell(0, LAST_ROW_ID)).toEqual(MOCK_TEXT_CELL_1)
    expect(editingState.getCell(1, LAST_ROW_ID)).toEqual(MOCK_TEXT_CELL_2)

    // Delete a row from existing data
    editingState.deleteRow(0)
    // Should have 3 rows
    expect(editingState.getNumRows()).toEqual(NUM_OF_ROWS)

    // Last row should be an edited row
    LAST_ROW_ID = editingState.getOriginalRowIndex(
      editingState.getNumRows() - 1
    )
    expect(editingState.isAddedRow(LAST_ROW_ID)).toEqual(true)
    expect(editingState.getCell(0, LAST_ROW_ID)).toEqual(MOCK_TEXT_CELL_1)
    expect(editingState.getCell(1, LAST_ROW_ID)).toEqual(MOCK_TEXT_CELL_2)

    // Delete remaining rows via deleteRows
    editingState.deleteRows([
      editingState.getOriginalRowIndex(0),
      editingState.getOriginalRowIndex(1),
      editingState.getOriginalRowIndex(2),
    ])
    expect(editingState.getNumRows()).toEqual(0)
  })

  it("does not mutate the rows array passed to deleteRows", () => {
    const editingState = new EditingState(3)
    const rows = [0, 2]
    editingState.deleteRows(rows)
    expect(rows).toEqual([0, 2])
    expect(editingState.getNumRows()).toEqual(1)
  })

  it("ignores rows with required empty values in toJson", () => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)

    const rowCells: Map<number, GridCell> = new Map()
    rowCells.set(0, MOCK_TEXT_CELL_1)
    rowCells.set(1, MOCK_TEXT_MISSING_CELL)

    // Add a row and check values
    editingState.addRow(rowCells)
    expect(editingState.getNumRows()).toEqual(NUM_OF_ROWS + 1)

    const baseColumnProps = {
      id: "column_1",
      title: "column_1",
      indexNumber: 0,
      arrowType: {
        type: DataFrameCellType.DATA,
        arrowField: new Field("column_1", new Utf8(), true),
        pandasType: {
          field_name: "column_1",
          name: "column_1",
          pandas_type: "unicode",
          numpy_type: "object",
          metadata: null,
        },
      },
      isEditable: true,
      isRequired: true,
      isHidden: false,
      isIndex: false,
      isPinned: false,
      isStretched: false,
    } as BaseColumnProps

    // Convert to JSON
    const json = editingState.toJson([
      TextColumn({
        ...baseColumnProps,
        indexNumber: 0,
        id: "column_1",
      }),
      TextColumn({
        ...baseColumnProps,
        indexNumber: 1,
        id: "column_2",
      }),
    ])

    // Row should npt be included in the JSON:
    expect(json).toEqual(
      '{"edited_rows":{},"added_rows":[],"deleted_rows":[]}'
    )
  })

  it("converts editing state to JSON", () => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)

    // Edit a cell
    editingState.setCell(0, 0, MOCK_TEXT_CELL_1)

    // Add row
    const rowCells: Map<number, GridCell> = new Map()
    rowCells.set(0, MOCK_TEXT_CELL_1)
    rowCells.set(1, MOCK_TEXT_CELL_2)
    editingState.addRow(rowCells)

    // Delete a row
    editingState.deleteRow(1)

    const baseColumnProps = {
      id: "column_1",
      name: "column_1",
      title: "column_1",
      indexNumber: 0,
      arrowType: {
        type: DataFrameCellType.DATA,
        arrowField: new Field("column_1", new Utf8(), true),
        pandasType: {
          field_name: "column_1",
          name: "column_1",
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
    } as BaseColumnProps

    // Convert to JSON
    const json = editingState.toJson([
      TextColumn({
        ...baseColumnProps,
        indexNumber: 0,
        id: "column_1",
        name: "column_1",
      }),
      TextColumn({
        ...baseColumnProps,
        indexNumber: 1,
        id: "column_2",
        name: "column_2",
      }),
    ])

    expect(json).toEqual(
      '{"edited_rows":{"0":{"column_1":"foo"}},"added_rows":[{"column_1":"foo","column_2":"foo"}],"deleted_rows":[1]}'
    )
  })

  it.each([
    [
      `{"edited_rows":{"0":{"column_1":"foo"}},"added_rows":[{"column_1":"foo","column_2":"foo"}],"deleted_rows":[1]}`,
    ],
    [`{"edited_rows":{},"added_rows":[],"deleted_rows":[]}`],
    [
      `{"edited_rows":{},"added_rows":[{"column_1":"foo","column_2":"foo"}],"deleted_rows":[]}`,
    ],
    [`{"edited_rows":{},"added_rows":[],"deleted_rows":[1]}`],
    [
      `{"edited_rows":{"0":{"column_1":"foo"}},"added_rows":[],"deleted_rows":[]}`,
    ],
    [
      `{"edited_rows":{"0":{"_index":"foo"}},"added_rows":[],"deleted_rows":[]}`,
    ],
  ])("converts JSON to editing state: %p", (editingStateJson: string) => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)

    const MOCK_COLUMN_PROPS = {
      id: "column_1",
      name: "column_1",
      title: "column_1",
      indexNumber: 0,
      arrowType: {
        type: DataFrameCellType.DATA,
        arrowField: new Field("column_1", new Utf8(), true),
        pandasType: {
          field_name: "column_1",
          name: "column_1",
          pandas_type: "unicode",
          numpy_type: "object",
          metadata: null,
        },
      },
      isEditable: false,
      isRequired: false,
      isHidden: false,
      isIndex: false,
      isPinned: false,
      isStretched: false,
    } as BaseColumnProps

    const MOCK_COLUMNS = [
      TextColumn({
        ...MOCK_COLUMN_PROPS,
        isIndex: true,
        indexNumber: 0,
        id: "index_col",
        name: "index_col",
      }),
      TextColumn({
        ...MOCK_COLUMN_PROPS,
        indexNumber: 1,
        id: "column_1",
        name: "column_1",
      }),
      TextColumn({
        ...MOCK_COLUMN_PROPS,
        indexNumber: 2,
        id: "column_2",
        name: "column_2",
      }),
    ]
    editingState.fromJson(editingStateJson, MOCK_COLUMNS)
    // Test again if the edits were applied correctly:
    expect(editingState.toJson(MOCK_COLUMNS)).toEqual(editingStateJson)
  })

  it("ensure all cells of added rows are filled even if empty", () => {
    const NUM_OF_ROWS = 3
    const editingState = new EditingState(NUM_OF_ROWS)

    const MOCK_COLUMN_PROPS = {
      id: "column_1",
      name: "column_1",
      title: "column_1",
      indexNumber: 0,
      arrowType: {
        type: DataFrameCellType.DATA,
        arrowField: new Field("column_1", new Utf8(), true),
        pandasType: {
          field_name: "column_1",
          name: "column_1",
          pandas_type: "unicode",
          numpy_type: "object",
          metadata: null,
        },
      },
      isEditable: false,
      isRequired: false,
      isHidden: false,
      isIndex: false,
      isPinned: false,
      isStretched: false,
    } as BaseColumnProps

    const MOCK_COLUMNS = [
      TextColumn({
        ...MOCK_COLUMN_PROPS,
        isIndex: true,
        indexNumber: 0,
        id: "index_col",
        name: "index_col",
      }),
      TextColumn({
        ...MOCK_COLUMN_PROPS,
        indexNumber: 1,
        id: "column_1",
        name: "column_1",
      }),
      TextColumn({
        ...MOCK_COLUMN_PROPS,
        indexNumber: 2,
        id: "column_2",
        name: "column_2",
      }),
    ]
    editingState.fromJson(
      `{"edited_rows":{},"added_rows":[{"column_1":"foo"}],"deleted_rows":[]}`,
      MOCK_COLUMNS
    )
    // Should have the value from the JSON:
    expect(editingState.getCell(1, 3)).toEqual(MOCK_COLUMNS[1].getCell("foo"))
    // Should have an empty cell since it wasn't specified in the JSON:
    expect(editingState.getCell(2, 3)).toEqual(MOCK_COLUMNS[2].getCell(null))
  })
})
