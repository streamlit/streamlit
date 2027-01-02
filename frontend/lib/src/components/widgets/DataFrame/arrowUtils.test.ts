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
  type CustomCell,
  GridCellKind,
  type NumberCell,
  type TextCell,
} from "@glideapps/glide-data-grid"
import {
  Binary,
  Bool as BoolType,
  DateDay,
  Decimal,
  Dictionary,
  Duration,
  Field,
  Float64,
  Int,
  Int64,
  List,
  Null,
  Struct,
  Table,
  tableToIPC,
  Time,
  Timestamp,
  TimeUnit,
  Uint8,
  Utf8,
} from "apache-arrow"

import type { ArrowData } from "@streamlit/protobuf"

import {
  type ArrowType,
  DataFrameCellType,
} from "~lib/dataframes/arrowTypeUtils"
import {
  getStyledCell,
  type StyledCell,
} from "~lib/dataframes/pandasStylerUtils"
import { type DataFrameCell, Quiver } from "~lib/dataframes/Quiver"
import { EMPTY } from "~lib/mocks/arrow/empty"
import { MULTI } from "~lib/mocks/arrow/multi"
import { DISPLAY_VALUES, STYLER } from "~lib/mocks/arrow/styler"
import { CATEGORICAL_COLUMN } from "~lib/mocks/arrow/types/categoricalColumn"
import { DECIMAL } from "~lib/mocks/arrow/types/decimal"
import { TIMEDELTA } from "~lib/mocks/arrow/types/timedelta"
import { UNICODE } from "~lib/mocks/arrow/types/unicode"

import {
  applyPandasStylerCss,
  extractCssProperty,
  getCellFromArrow,
  getColumnTypeFromArrow,
  initAllColumnsFromArrow,
  initColumnFromArrow,
  initEmptyIndexColumn,
  initIndexFromArrow,
} from "./arrowUtils"
import {
  CheckboxColumn,
  type ColumnCreator,
  DateColumn,
  DateTimeColumn,
  type ErrorCell,
  getTextCell,
  isErrorCell,
  isMissingValueCell,
  ListColumn,
  NumberColumn,
  ObjectColumn,
  SelectboxColumn,
  TextColumn,
  TimeColumn,
} from "./columns"
import LinkColumn from "./columns/LinkColumn"

const MOCK_TEXT_COLUMN = TextColumn({
  id: "1",
  name: "text_column",
  title: "Text column",
  indexNumber: 0,
  isEditable: false,
  isHidden: false,
  isIndex: false,
  isPinned: false,
  isStretched: false,
  arrowType: {
    type: DataFrameCellType.DATA,
    arrowField: new Field("text_column", new Utf8(), true),
    pandasType: {
      field_name: "text_column",
      name: "text_column",
      pandas_type: "unicode",
      numpy_type: "object",
      metadata: null,
    },
  },
})

const MOCK_NUMBER_COLUMN = NumberColumn({
  id: "1",
  name: "number_column",
  title: "Number column",
  indexNumber: 0,
  isEditable: false,
  isHidden: false,
  isIndex: false,
  isStretched: false,
  isPinned: false,
  arrowType: {
    type: DataFrameCellType.DATA,
    arrowField: new Field("number_column", new Int(true, 64), true),
    pandasType: {
      field_name: "number_column",
      name: "number_column",
      pandas_type: "int64",
      numpy_type: "int64",
      metadata: null,
    },
  },
})

function durationArrowType(unit: TimeUnit, numpyType: string): ArrowType {
  return {
    type: DataFrameCellType.DATA,
    arrowField: new Field("td", new Duration(unit), true),
    pandasType: {
      field_name: "td",
      name: "td",
      pandas_type: "object",
      numpy_type: numpyType,
      metadata: null,
    },
  }
}

const DURATION_COLUMN_PROPS = {
  id: "1",
  name: "td",
  title: "td",
  indexNumber: 0,
  isEditable: false,
  isHidden: false,
  isIndex: false,
  isPinned: false,
  isStretched: false,
} as const

describe("extractCssProperty", () => {
  it("should extract the correct property value", () => {
    const cssStyle1 = `
  #T_f116e_row10_col0, #T_f116e_row10_col1, #T_f116e_row10_col3 { color: red }
  #T_f116e_row0_col1, #T_f116e_row1_col0 { color: white; background-color: pink }
  #T_f116e_row0_col2 { color: red; opacity: 20% }
  #T_f116e_row2_col2, #T_f116e_row5_col1 { opacity: 20% }
  #T_f116e_row3_col3, #T_f116e_row12_col1 { color: white; background-color: darkblue; color: white; background-color: pink }
  #T_f116e_row11_col10, #T_f116e_row11_col10 {  background-color: darkblue }`

    // All color-value formats
    const cssStyle2 = `
  #T_7e5cc_row6_col0 { background-color: #f8fcc9; color: #000000 }
  #T_7e5cc_row7_col1 { background-color: #1c2d81; color: #f1f1f1 }
  #T_7e5cc_row8_col0 { background-color: #289cc1; color: #f1f1f1 }
  #T_7e5cc_row8_col1 { background-color: #2165ab; color: #f1f1f1 }
  #T_7e5cc_row9_col0 { background-color: #f0f9b8; color: #000000 }
  #T_f116e_row12_col14 { background-color: blue }
  #T_f116e_row13_col14 { background-color: #f1f1f1 }
  #T_f116e_row14_col1 { background-color: rgba(72 122 180 / .2); }
  #T_f116e_row15_col1 { background-color: rgba(255, 0, 12, .2)}
  #T_f116e_row16_col14 { background-color: hsla(240, 100%, 90%) }
  #T_f116e_row17_col1 { background-color: hsl(255, 0, 12)}`

    // Badly Formatted
    const cssStyle3 = `
  #T_f116e_row10_col0,#T_7e5cc_row6_col0   {   background-color: #f8fcc9;     color: #000000 }
  #T_7e5cc_row7_col1{ background-color:#1c2d81; color: #f1f1f1 }
  #T_7e5cc_row8_col0{background-color: #289cc1;color: #f1f1f1}
  #T_f116e_row18_col1, #T_f116e_row18_col14 { background-color: hsla(240, 100%,    90%) }
  #T_f116e_row19_col1, #T_f116e_row19_col14 { background-color: hsl(240, 100%,90%) }`

    expect(extractCssProperty("#T_f116e_row10_col1", "color", cssStyle1)).toBe(
      "red"
    )
    expect(
      extractCssProperty("#T_f116e_row12_col1", "background-color", cssStyle1)
    ).toBe("pink")
    expect(extractCssProperty("#T_f116e_row5_col1", "color", cssStyle1)).toBe(
      undefined
    )
    expect(extractCssProperty("foo", "color", cssStyle1)).toBe(undefined)
    expect(extractCssProperty("#T_f116e_row0_col2", "color", cssStyle1)).toBe(
      "red"
    )
    expect(
      extractCssProperty("#T_f116e_row11_col10", "background-color", cssStyle1)
    ).toBe("darkblue")
    // Should not extract if it only partly matches:
    expect(
      extractCssProperty("#T_f116e_row11_col1", "background-color", cssStyle1)
    ).toBe(undefined)

    expect(
      extractCssProperty("#T_7e5cc_row6_col0", "background-color", cssStyle2)
    ).toBe("#f8fcc9")
    expect(extractCssProperty("#T_7e5cc_row9_col0", "color", cssStyle2)).toBe(
      "#000000"
    )
    expect(
      extractCssProperty("#T_f116e_row12_col14", "background-color", cssStyle2)
    ).toBe("blue")
    expect(
      extractCssProperty("#T_f116e_row13_col14", "background-color", cssStyle2)
    ).toBe("#f1f1f1")
    expect(
      extractCssProperty("#T_f116e_row14_col1", "background-color", cssStyle2)
    ).toBe("rgba(72 122 180 / .2)")
    expect(
      extractCssProperty("#T_f116e_row15_col1", "background-color", cssStyle2)
    ).toBe("rgba(255, 0, 12, .2)")
    expect(
      extractCssProperty("#T_f116e_row16_col14", "background-color", cssStyle2)
    ).toBe("hsla(240, 100%, 90%)")
    expect(
      extractCssProperty("#T_f116e_row17_col1", "background-color", cssStyle2)
    ).toBe("hsl(255, 0, 12)")

    expect(
      extractCssProperty("#T_f116e_row10_col0", "background-color", cssStyle3)
    ).toBe("#f8fcc9")
    expect(
      extractCssProperty("#T_7e5cc_row8_col0", "background-color", cssStyle3)
    ).toBe("#289cc1")
    expect(
      extractCssProperty("#T_f116e_row18_col14", "background-color", cssStyle3)
    ).toBe("hsla(240, 100%,    90%)")
    expect(
      extractCssProperty("#T_f116e_row19_col14", "background-color", cssStyle3)
    ).toBe("hsl(240, 100%,90%)")
    expect(extractCssProperty("#T_7e5cc_row8_col0", "color", cssStyle3)).toBe(
      "#f1f1f1"
    )
  })
})

describe("applyPandasStylerCss", () => {
  it("should apply css to a cells", () => {
    const CSS_STYLES = `
  #T_f116e_row10_col0, #T_f116e_row10_col1, #T_f116e_row10_col3 { color: red }
  #T_f116e_row0_col1, #T_f116e_row1_col0 { color: white; background-color: pink }
  #T_f116e_row0_col2 { color: red; opacity: 20% }
  #T_f116e_row2_col2, #T_f116e_row5_col1 { opacity: 20% }
  #T_f116e_row3_col3, #T_f116e_row12_col1 { color: white; background-color: darkblue; color: white; background-color: pink }
  #T_f116e_row11_col10, #T_f116e_row11_col10 {  background-color: darkblue }`

    const MOCK_CELL = getTextCell(true, false)
    let styledCell = applyPandasStylerCss(
      MOCK_CELL,
      "#T_f116e_row11_col10",
      CSS_STYLES
    )
    expect(styledCell.themeOverride).toEqual({
      bgCell: "darkblue",
    })

    styledCell = applyPandasStylerCss(
      MOCK_CELL,
      "#T_f116e_row0_col2",
      CSS_STYLES
    )
    expect(styledCell.themeOverride).toEqual({
      textDark: "red",
    })

    styledCell = applyPandasStylerCss(
      MOCK_CELL,
      "#T_f116e_row3_col3",
      CSS_STYLES
    )
    expect(styledCell.themeOverride).toEqual({
      bgCell: "pink",
      textDark: "white",
    })

    styledCell = applyPandasStylerCss(MOCK_CELL, "invalid_key", CSS_STYLES)
    expect(styledCell.themeOverride).toEqual(undefined)
  })

  it("should use a grey color when background is yellow", () => {
    const CSS_STYLES = `#T_f116e_row0_col0 { background-color: yellow }`
    const styledCell = applyPandasStylerCss(
      getTextCell(true, false),
      "#T_f116e_row0_col0",
      CSS_STYLES
    )
    expect(styledCell.themeOverride).toEqual({
      bgCell: "yellow",
      textDark: "#31333F",
    })
  })

  it("should apply font-weight from css", () => {
    const CSS_STYLES = `#T_f116e_row0_col0 { font-weight: bold }`
    const styledCell = applyPandasStylerCss(
      getTextCell(true, false),
      "#T_f116e_row0_col0",
      CSS_STYLES
    )
    // Font weight should be applied in baseFontStyle
    expect(styledCell.themeOverride?.baseFontStyle).toContain("bold")
  })

  it("should apply numeric font-weight from css", () => {
    const CSS_STYLES = `#T_f116e_row0_col0 { font-weight: 700 }`
    const styledCell = applyPandasStylerCss(
      getTextCell(true, false),
      "#T_f116e_row0_col0",
      CSS_STYLES
    )
    expect(styledCell.themeOverride?.baseFontStyle).toContain("700")
  })

  it("should apply text color to bubble cells", () => {
    const CSS_STYLES = `#T_f116e_row0_col0 { color: blue }`
    const bubbleCell = {
      kind: GridCellKind.Bubble as const,
      data: ["tag1", "tag2"],
      allowOverlay: false,
    }
    const styledCell = applyPandasStylerCss(
      bubbleCell,
      "#T_f116e_row0_col0",
      CSS_STYLES
    )
    expect(styledCell.themeOverride?.textBubble).toEqual("blue")
  })

  it("should apply text color to URI cells as link color", () => {
    const CSS_STYLES = `#T_f116e_row0_col0 { color: green }`
    const uriCell = {
      kind: GridCellKind.Uri as const,
      data: "https://example.com",
      allowOverlay: false,
      displayData: "https://example.com",
    }
    const styledCell = applyPandasStylerCss(
      uriCell,
      "#T_f116e_row0_col0",
      CSS_STYLES
    )
    expect(styledCell.themeOverride?.linkColor).toEqual("green")
  })

  it("should return cell unchanged when css does not contain element id", () => {
    const CSS_STYLES = `#T_other_row0_col0 { color: red }`
    const MOCK_CELL = getTextCell(true, false)
    const styledCell = applyPandasStylerCss(
      MOCK_CELL,
      "#T_f116e_row0_col0",
      CSS_STYLES
    )
    expect(styledCell).toEqual(MOCK_CELL)
  })
})

describe("initEmptyIndexColumn", () => {
  it("creates an empty index column with correct properties", () => {
    const emptyColumn = initEmptyIndexColumn()

    expect(emptyColumn.id).toBe("_empty-index")
    expect(emptyColumn.indexNumber).toBe(0)
    expect(emptyColumn.title).toBe("")
    expect(emptyColumn.name).toBe("")
    expect(emptyColumn.isEditable).toBe(false)
    expect(emptyColumn.isIndex).toBe(true)
    expect(emptyColumn.isPinned).toBe(true)
    expect(emptyColumn.isHidden).toBe(false)
    expect(emptyColumn.isStretched).toBe(false)
  })

  it("has correct arrow type structure", () => {
    const emptyColumn = initEmptyIndexColumn()

    expect(emptyColumn.arrowType.type).toBe(DataFrameCellType.INDEX)
    expect(emptyColumn.arrowType.arrowField).toBeDefined()
    expect(emptyColumn.arrowType.pandasType).toBeUndefined()
  })
})

describe("initIndexFromArrow", () => {
  it("returns a valid index", () => {
    const element: ArrowData.$Properties = {
      data: UNICODE,
    }
    const data = new Quiver(element)

    const indexColumn = initIndexFromArrow(data, 0)
    expect(indexColumn).toEqual({
      id: `_index-0`,
      indexNumber: 0,
      isEditable: true,
      name: "",
      title: "",
      arrowType: {
        type: DataFrameCellType.INDEX,
        arrowField: expect.any(Field),
        pandasType: {
          field_name: "__index_level_0__",
          name: null,
          pandas_type: "unicode",
          numpy_type: "object",
          metadata: null,
        },
      },
      isIndex: true,
      isPinned: true,
      isHidden: false,
      isStretched: false,
    })
  })

  it("marks duration index columns as not editable", () => {
    const data = new Quiver({ data: TIMEDELTA })
    const durationIndexType = {
      ...durationArrowType(TimeUnit.NANOSECOND, "timedelta64[ns]"),
      type: DataFrameCellType.INDEX,
    }
    vi.spyOn(data, "columnTypes", "get").mockReturnValue([
      durationIndexType,
      ...data.columnTypes.slice(1),
    ])

    const indexColumn = initIndexFromArrow(data, 0)
    expect(indexColumn.isEditable).toEqual(false)
    expect(getColumnTypeFromArrow(indexColumn.arrowType)).toEqual(NumberColumn)
  })

  it("works with multi-index", () => {
    const element: ArrowData.$Properties = {
      data: MULTI,
    }
    const data = new Quiver(element)

    const indexColumn1 = initIndexFromArrow(data, 0)
    expect(indexColumn1).toEqual({
      id: `_index-0`,
      indexNumber: 0,
      isEditable: true,
      name: "number",
      title: "number",
      arrowType: {
        type: DataFrameCellType.INDEX,
        arrowField: expect.any(Field),
        pandasType: {
          field_name: "number",
          name: "number",
          pandas_type: "int64",
          numpy_type: "int64",
          metadata: null,
        },
      },
      group: "",
      isIndex: true,
      isPinned: true,
      isHidden: false,
      isStretched: false,
    })

    const indexColumn2 = initIndexFromArrow(data, 1)
    expect(indexColumn2).toEqual({
      id: `_index-1`,
      indexNumber: 1,
      isEditable: true,
      name: "color",
      title: "color",
      arrowType: {
        type: DataFrameCellType.INDEX,
        arrowField: expect.any(Field),
        pandasType: {
          field_name: "color",
          name: "color",
          pandas_type: "unicode",
          numpy_type: "object",
          metadata: null,
        },
      },
      group: "",
      isIndex: true,
      isPinned: true,
      isHidden: false,
      isStretched: false,
    })
  })
})

describe("initColumnFromArrow", () => {
  it("returns a valid column", () => {
    const element: ArrowData.$Properties = {
      data: UNICODE,
    }
    const data = new Quiver(element)

    const column = initColumnFromArrow(data, 1)
    expect(column).toEqual({
      id: "_column-c1-1",
      indexNumber: 1,
      name: "c1",
      title: "c1",
      isEditable: true,
      arrowType: {
        type: DataFrameCellType.DATA,
        arrowField: new Field("c1", new Utf8(), true),
        pandasType: {
          field_name: "c1",
          name: "c1",
          pandas_type: "unicode",
          numpy_type: "object",
          metadata: null,
        },
      },
      isIndex: false,
      isPinned: false,
      isHidden: false,
      isStretched: false,
    })
  })

  it("marks duration columns as editable", () => {
    const data = new Quiver({ data: TIMEDELTA })
    const column = initColumnFromArrow(data, 1)
    expect(column.isEditable).toEqual(true)
    expect(getColumnTypeFromArrow(column.arrowType)).toEqual(NumberColumn)
  })

  it("works with multi-index headers", () => {
    const element: ArrowData.$Properties = {
      data: MULTI,
    }
    const data = new Quiver(element)

    const column = initColumnFromArrow(data, 2)
    expect(column).toEqual({
      id: "_column-red-2",
      indexNumber: 2,
      name: "red",
      title: "red",
      isEditable: true,
      arrowType: {
        type: DataFrameCellType.DATA,
        arrowField: new Field("('1', 'red')", new Utf8(), true),
        pandasType: {
          field_name: "('1', 'red')",
          name: "('1', 'red')",
          pandas_type: "unicode",
          numpy_type: "object",
          metadata: null,
        },
        categoricalOptions: undefined,
      },
      isIndex: false,
      isPinned: false,
      isHidden: false,
      isStretched: false,
      group: "1",
    })
  })

  it("adds categorical options to type metadata", () => {
    const element: ArrowData.$Properties = {
      data: CATEGORICAL_COLUMN,
    }
    const data = new Quiver(element)

    const column = initColumnFromArrow(data, 1)
    expect(column).toEqual({
      id: "_column-c1-1",
      indexNumber: 1,
      name: "c1",
      title: "c1",
      isEditable: true,
      arrowType: {
        type: DataFrameCellType.DATA,
        arrowField: expect.any(Field),
        pandasType: {
          field_name: "c1",
          name: "c1",
          pandas_type: "categorical",
          numpy_type: "int8",
          metadata: {
            num_categories: 2,
            ordered: false,
          },
        },
        categoricalOptions: ["bar", "foo"],
      },
      isIndex: false,
      isPinned: false,
      isHidden: false,
      isStretched: false,
    })
  })
})
describe("initAllColumnsFromArrow", () => {
  it("extracts all columns", () => {
    const element: ArrowData.$Properties = {
      data: UNICODE,
    }
    const data = new Quiver(element)
    const columns = initAllColumnsFromArrow(data)

    expect(columns).toEqual([
      {
        arrowType: {
          type: DataFrameCellType.INDEX,
          arrowField: new Field("__index_level_0__", new Utf8(), true),
          pandasType: {
            field_name: "__index_level_0__",
            metadata: null,
            name: null,
            numpy_type: "object",
            pandas_type: "unicode",
          },
        },
        id: "_index-0",
        indexNumber: 0,
        isEditable: true,
        isHidden: false,
        isIndex: true,
        isPinned: true,
        isStretched: false,
        name: "",
        title: "",
      },
      {
        arrowType: {
          type: DataFrameCellType.DATA,
          arrowField: new Field("c1", new Utf8(), true),
          pandasType: {
            field_name: "c1",
            name: "c1",
            pandas_type: "unicode",
            numpy_type: "object",
            metadata: null,
          },
        },
        columnTypeOptions: undefined,
        id: "_column-c1-1",
        indexNumber: 1,
        isEditable: true,
        isHidden: false,
        isIndex: false,
        isPinned: false,
        isStretched: false,
        name: "c1",
        title: "c1",
        group: undefined,
      },
      {
        arrowType: {
          type: DataFrameCellType.DATA,
          arrowField: new Field("c2", new Utf8(), true),
          pandasType: {
            field_name: "c2",
            name: "c2",
            pandas_type: "unicode",
            numpy_type: "object",
            metadata: null,
          },
        },
        columnTypeOptions: undefined,
        id: "_column-c2-2",
        indexNumber: 2,
        isEditable: true,
        isHidden: false,
        isIndex: false,
        isPinned: false,
        isStretched: false,
        name: "c2",
        title: "c2",
        group: undefined,
      },
    ])
  })

  it("handles empty dataframes correctly", () => {
    const element: ArrowData.$Properties = {
      data: EMPTY,
    }
    const data = new Quiver(element)
    const columns = initAllColumnsFromArrow(data)

    expect(columns).toEqual([
      {
        arrowType: {
          type: DataFrameCellType.INDEX,
          arrowField: new Field("__index_level_0__", new Null(), true),
          pandasType: {
            field_name: "__index_level_0__",
            metadata: null,
            name: null,
            numpy_type: "object",
            pandas_type: "empty",
          },
        },
        id: "_index-0",
        indexNumber: 0,
        isEditable: true,
        isHidden: false,
        isIndex: true,
        isPinned: true,
        isStretched: false,
        name: "",
        title: "",
      },
    ])
  })

  it("adds an empty index column when the data has no columns", () => {
    const data = new Quiver({ data: tableToIPC(new Table()) })

    expect(initAllColumnsFromArrow(data)).toEqual([initEmptyIndexColumn()])
  })
})

describe("getCellFromArrow", () => {
  it("creates a valid glide-compatible cell", () => {
    const element: ArrowData.$Properties = {
      data: UNICODE,
    }
    const data = new Quiver(element)
    const cell = getCellFromArrow(
      MOCK_TEXT_COLUMN,
      data.getCell(0, 1),
      undefined,
      undefined
    )

    expect(cell).toEqual({
      allowOverlay: true,
      contentAlignment: undefined,
      data: "foo",
      displayData: "foo",
      isMissingValue: false,
      kind: "text",
      readonly: true,
      style: "normal",
    })
  })

  it("handles decimal types correctly", () => {
    const decimalColumn = NumberColumn({
      id: "1",
      name: "decimal_column",
      title: "Decimal column",
      indexNumber: 0,
      isEditable: false,
      isHidden: false,
      isIndex: false,
      isPinned: false,
      isStretched: false,
      arrowType: {
        type: DataFrameCellType.DATA,
        arrowField: new Field("decimal_column", new Decimal(6, 1), true),
        pandasType: {
          field_name: "decimal_column",
          name: "decimal_column",
          pandas_type: "decimal",
          numpy_type: "object",
          metadata: { precision: 6, scale: 1 },
        },
      },
    })

    const element: ArrowData.$Properties = {
      data: DECIMAL, // should be interpreted as object
    }
    const data = new Quiver(element)
    const cell = getCellFromArrow(
      decimalColumn,
      data.getCell(0, 1),
      undefined,
      undefined
    )

    expect(cell).toEqual({
      allowNegative: true,
      allowOverlay: true,
      contentAlign: "right",
      copyData: "1.1",
      data: 1.1,
      displayData: "1.1",
      isMissingValue: false,
      fixedDecimals: undefined,
      kind: "number",
      readonly: true,
      style: "normal",
      thousandSeparator: "",
    })
  })

  it("converts duration ticks to seconds for number columns", () => {
    const durationType = durationArrowType(
      TimeUnit.MICROSECOND,
      "timedelta64[us]"
    )
    const durationColumn = NumberColumn({
      ...DURATION_COLUMN_PROPS,
      arrowType: durationType,
    })
    const cell = getCellFromArrow(
      durationColumn,
      {
        type: DataFrameCellType.DATA,
        content: BigInt(7_200_000_000), // 2 hours in microseconds
        contentType: durationType,
        field: durationType.arrowField,
      },
      undefined,
      undefined
    )

    expect(isErrorCell(cell)).toEqual(false)
    expect((cell as NumberCell).data).toEqual(7200)
    expect((cell as NumberCell).displayData).toMatch(/hour/i)
  })

  it("formats fractional duration ticks using their Arrow unit precision", () => {
    const durationType = durationArrowType(
      TimeUnit.MILLISECOND,
      "timedelta64[ms]"
    )
    const durationColumn = NumberColumn({
      ...DURATION_COLUMN_PROPS,
      arrowType: durationType,
      columnTypeOptions: { format: "compact" },
    })
    const cell = getCellFromArrow(
      durationColumn,
      {
        type: DataFrameCellType.DATA,
        content: BigInt(1250),
        contentType: durationType,
        field: durationType.arrowField,
      },
      undefined,
      undefined
    )

    expect(isErrorCell(cell)).toEqual(false)
    expect((cell as NumberCell).data).toEqual(1.25)
    expect((cell as NumberCell).displayData).toEqual("00:00:01.25")
  })

  it("converts nanosecond duration ticks that overflow JS safe integers", () => {
    const durationType = durationArrowType(
      TimeUnit.NANOSECOND,
      "timedelta64[ns]"
    )
    const durationColumn = NumberColumn({
      ...DURATION_COLUMN_PROPS,
      arrowType: durationType,
    })
    // 200 days in nanoseconds is larger than Number.MAX_SAFE_INTEGER.
    const twoHundredDaysNs = BigInt(200 * 24 * 60 * 60) * BigInt(1_000_000_000)
    const cell = getCellFromArrow(
      durationColumn,
      {
        type: DataFrameCellType.DATA,
        content: twoHundredDaysNs,
        contentType: durationType,
        field: durationType.arrowField,
      },
      undefined,
      undefined
    )

    expect(isErrorCell(cell)).toEqual(false)
    expect((cell as NumberCell).data).toEqual(200 * 24 * 60 * 60)
  })

  it("keeps sub-second precision for overflowing nanosecond duration ticks", () => {
    const durationType = durationArrowType(
      TimeUnit.NANOSECOND,
      "timedelta64[ns]"
    )
    const durationColumn = NumberColumn({
      ...DURATION_COLUMN_PROPS,
      arrowType: durationType,
    })
    const twoHundredDaysNs = BigInt(200 * 24 * 60 * 60) * BigInt(1_000_000_000)
    const remainderNs = BigInt(250_000_000)
    const cell = getCellFromArrow(
      durationColumn,
      {
        type: DataFrameCellType.DATA,
        content: twoHundredDaysNs + remainderNs,
        contentType: durationType,
        field: durationType.arrowField,
      },
      undefined,
      undefined
    )

    expect(isErrorCell(cell)).toEqual(false)
    expect((cell as NumberCell).data).toEqual(200 * 24 * 60 * 60 + 0.25)
  })

  it("returns an error cell when a time column is applied to duration values", () => {
    const durationType = durationArrowType(
      TimeUnit.MICROSECOND,
      "timedelta64[us]"
    )
    const timeColumn = TimeColumn({
      ...DURATION_COLUMN_PROPS,
      arrowType: durationType,
    })
    const cell = getCellFromArrow(
      timeColumn,
      {
        type: DataFrameCellType.DATA,
        content: BigInt(1_000_000), // 1 second in microseconds
        contentType: durationType,
        field: durationType.arrowField,
      },
      undefined,
      undefined
    )

    expect(isErrorCell(cell)).toEqual(true)
    expect((cell as ErrorCell).errorDetails).toContain("TimeColumn")
    expect((cell as ErrorCell).errorDetails).toContain(
      "st.column_config.NumberColumn"
    )
  })

  it("treats a missing duration as empty when a time column is applied", () => {
    const durationType = durationArrowType(
      TimeUnit.MICROSECOND,
      "timedelta64[us]"
    )
    const timeColumn = TimeColumn({
      ...DURATION_COLUMN_PROPS,
      arrowType: durationType,
    })
    const cell = getCellFromArrow(
      timeColumn,
      {
        type: DataFrameCellType.DATA,
        content: null,
        contentType: durationType,
        field: durationType.arrowField,
      },
      undefined,
      undefined
    )

    expect(isErrorCell(cell)).toEqual(false)
    expect(isMissingValueCell(cell)).toEqual(true)
  })

  it("keeps formatted duration text when a text column is applied", () => {
    const durationType = durationArrowType(
      TimeUnit.MICROSECOND,
      "timedelta64[us]"
    )
    const textColumn = TextColumn({
      ...DURATION_COLUMN_PROPS,
      arrowType: durationType,
    })
    const cell = getCellFromArrow(
      textColumn,
      {
        type: DataFrameCellType.DATA,
        content: BigInt(7_200_000_000), // 2 hours in microseconds
        contentType: durationType,
        field: durationType.arrowField,
      },
      undefined,
      undefined
    )

    expect(isErrorCell(cell)).toEqual(false)
    expect((cell as TextCell).data).not.toEqual("7200")
    expect((cell as TextCell).data).toMatch(/hour/i)
  })

  it("applies display content overwrite to time cells", () => {
    const MOCK_TIME_COLUMN = {
      ...TimeColumn({
        id: "1",
        name: "time_column",
        title: "Time column",
        indexNumber: 0,
        isEditable: false,
        isHidden: false,
        isIndex: false,
        isPinned: false,
        isStretched: false,
        arrowType: {
          type: DataFrameCellType.DATA,
          arrowField: new Field(
            "time_column",
            new Timestamp(TimeUnit.SECOND),
            true
          ),
          pandasType: {
            field_name: "time_column",
            name: "time_column",
            pandas_type: "time",
            numpy_type: "object",
            metadata: null,
          },
        },
      }),
    }

    // Create a mock arrowCell object with time data
    const arrowCell = {
      // Unix timestamp in microseconds Wed Sep 29 2021 21:13:20
      // Our default unit is seconds, so it needs to be adjusted internally
      content: BigInt(1632950000123000),
      contentType: MOCK_TIME_COLUMN.arrowType,
      field: {
        type: {
          unit: 2, // Microseconds
        },
      },
      type: "columns",
    } as object as DataFrameCell

    const styledCell = {
      displayContent: "FOOO",
      cssId: "FAKE_ID",
      cssClass: "FAKE_CLASS",
    } as StyledCell

    // Call the getCellFromArrow function
    const cell = getCellFromArrow(
      MOCK_TIME_COLUMN,
      arrowCell,
      styledCell,
      undefined
    )
    expect(
      (cell as CustomCell<Record<string, unknown>>).data.displayDate
    ).toEqual("FOOO")
  })

  it("doesn't apply display content from styler if format is set", () => {
    const MOCK_TIME_COLUMN = {
      ...TimeColumn({
        id: "1",
        name: "time_column",
        title: "Time column",
        indexNumber: 0,
        isEditable: false,
        isHidden: false,
        isIndex: false,
        isPinned: false,
        isStretched: false,
        columnTypeOptions: {
          format: "YYYY",
        },
        arrowType: {
          type: DataFrameCellType.DATA,
          arrowField: new Field(
            "time_column",
            new Timestamp(TimeUnit.SECOND),
            true
          ),
          pandasType: {
            field_name: "time_column",
            name: "time_column",
            pandas_type: "time",
            numpy_type: "object",
            metadata: null,
          },
        },
      }),
    }

    // Create a mock arrowCell object with time data
    const arrowCell = {
      // Unix timestamp in microseconds Wed Sep 29 2021 21:13:20
      // Our default unit is seconds, so it needs to be adjusted internally
      content: BigInt(1632950000123000),
      contentType: MOCK_TIME_COLUMN.arrowType,
      field: {
        type: {
          unit: 2, // Microseconds
        },
      },
      type: "columns",
    } as object as DataFrameCell

    const styledCell = {
      displayContent: "FOOO",
      cssId: "FAKE_ID",
      cssClass: "FAKE_CLASS",
    } as StyledCell

    // Call the getCellFromArrow function
    const cell = getCellFromArrow(MOCK_TIME_COLUMN, arrowCell, styledCell)
    // Should use the formatted value from the cell and not the displayContent
    // from pandas styler
    expect(
      (cell as CustomCell<Record<string, unknown>>).data.displayDate
    ).toEqual("2021")
  })

  it("parses numeric timestamps for time columns into valid Date values", () => {
    const MOCK_TIME_COLUMN = {
      ...TimeColumn({
        id: "1",
        name: "time_column",
        title: "Time column",
        indexNumber: 0,
        isEditable: false,
        isHidden: false,
        isIndex: false,
        isPinned: false,
        isStretched: false,
        arrowType: {
          type: DataFrameCellType.DATA,
          arrowField: new Field(
            "time_column",
            new Timestamp(TimeUnit.SECOND),
            true
          ),
          pandasType: {
            field_name: "time_column",
            name: "time_column",
            pandas_type: "time",
            numpy_type: "object",
            metadata: null,
          },
        },
      }),
      getCell: vi.fn().mockReturnValue(getTextCell(false, false)),
    }

    // Create a mock arrowCell object with time data
    const arrowCell = {
      // Unix timestamp in microseconds Wed Sep 29 2021 21:13:20
      // Our default unit is seconds, so it needs to be adjusted internally
      content: BigInt(1632950000123000),
      contentType: MOCK_TIME_COLUMN.arrowType,
      field: {
        type: {
          unit: 2, // Microseconds
        },
      },
      type: "columns",
    } as object as DataFrameCell

    // Call the getCellFromArrow function
    getCellFromArrow(MOCK_TIME_COLUMN, arrowCell, undefined, undefined)

    // Check if the timestamp is adjusted properly
    expect(MOCK_TIME_COLUMN.getCell).toHaveBeenCalledWith(
      new Date("2021-09-29T21:13:20.123Z")
    )
  })

  it("parses numeric timestamps for datetime columns into valid Date values", () => {
    const MOCK_TIME_COLUMN = {
      ...TimeColumn({
        id: "1",
        name: "datetime_column",
        title: "Datetime column",
        indexNumber: 0,
        isEditable: false,
        isHidden: false,
        isIndex: false,
        isPinned: false,
        isStretched: false,
        arrowType: {
          type: DataFrameCellType.DATA,
          arrowField: new Field(
            "datetime_column",
            new Timestamp(TimeUnit.SECOND),
            true
          ),
          pandasType: {
            field_name: "datetime_column",
            name: "datetime_column",
            pandas_type: "datetime",
            numpy_type: "datetime64[ns]",
            metadata: null,
          },
        },
      }),
      getCell: vi.fn().mockReturnValue(getTextCell(false, false)),
    }

    // Create a mock arrowCell object with time data
    const arrowCell = {
      // Unix timestamp in milliseconds (Wed Sep 29 2021 21:13:20)
      // Milliseconds is the default unit that is used for all datetime values
      // in arrow. So we don't need to adjust based on the unit here. It just
      // needs conversion from milliseconds unix timestamp to Date object.
      // Our internal parsing assumes seconds as default unit.
      content: 1632950000123,
      contentType: null,
      type: "columns",
    } as object as DataFrameCell

    // Call the getCellFromArrow function
    getCellFromArrow(MOCK_TIME_COLUMN, arrowCell, undefined, undefined)

    // Check if the timestamp is adjusted properly
    expect(MOCK_TIME_COLUMN.getCell).toHaveBeenCalledWith(
      new Date("2021-09-29T21:13:20.123Z")
    )
  })

  it("applies display content from arrow cell", () => {
    const element = {
      data: STYLER,
      styler: {
        uuid: "FAKE_UUID",
        styles: "FAKE_CSS",
        displayValues: DISPLAY_VALUES,
        caption: "FAKE_CAPTION",
      },
    }
    const data = new Quiver(element)

    const cell = getCellFromArrow(
      MOCK_NUMBER_COLUMN,
      data.getCell(0, 1),
      getStyledCell(data, 0, 1),
      undefined
    )

    expect(cell).toEqual({
      allowOverlay: true,
      contentAlign: "right",
      copyData: "1",
      data: 1,
      displayData: "1",
      isMissingValue: false,
      kind: "number",
      readonly: true,
      style: "normal",
      thousandSeparator: "",
      allowNegative: true,
      fixedDecimals: 0,
    })
  })

  it.each([
    {
      name: "replaces the text of text cells",
      column: MOCK_TEXT_COLUMN,
      displayData: "Styled foo",
    },
    {
      name: "replaces the text of link cells",
      column: LinkColumn(MOCK_TEXT_COLUMN),
      displayData: "Styled foo",
    },
    {
      name: "keeps the configured display text of link cells",
      column: LinkColumn({
        ...MOCK_TEXT_COLUMN,
        columnTypeOptions: { display_text: "Open" },
      }),
      displayData: "Open",
    },
    {
      name: "does not apply to editable cells",
      column: TextColumn({ ...MOCK_TEXT_COLUMN, isEditable: true }),
      displayData: "foo",
    },
  ])("styler display content $name", ({ column, displayData }) => {
    const styledCell: StyledCell = {
      // Line breaks are removed to fit into a single line.
      displayContent: "Styled\nfoo",
      cssId: "FAKE_ID",
      cssClass: "FAKE_CLASS",
    }

    expect(
      getCellFromArrow(
        column,
        new Quiver({ data: UNICODE }).getCell(0, 1),
        styledCell
      )
    ).toMatchObject({ data: "foo", displayData })
  })

  it("applies Pandas styler CSS", () => {
    const element = {
      data: STYLER,
      styler: {
        uuid: "FAKE_UUID",
        styles:
          "#T_FAKE_UUID_row1_col1, #T_FAKE_UUID_row0_col0 { color: white; background-color: pink }",
        displayValues: DISPLAY_VALUES,
        caption: "FAKE_CAPTION",
      },
    }
    const data = new Quiver(element)

    const cell = getCellFromArrow(
      MOCK_NUMBER_COLUMN,
      data.getCell(0, 1),
      getStyledCell(data, 0, 1),
      element.styler.styles
    )

    expect(cell).toEqual({
      allowOverlay: true,
      contentAlign: "right",
      copyData: "1",
      data: 1,
      displayData: "1",
      isMissingValue: false,
      kind: "number",
      readonly: true,
      style: "normal",
      allowNegative: true,
      fixedDecimals: 0,
      themeOverride: {
        bgCell: "pink",
        textDark: "white",
      },
      thousandSeparator: "",
    })
  })
})

it("doesn't apply Pandas Styler CSS for editable columns", () => {
  const element = {
    data: STYLER,
    styler: {
      uuid: "FAKE_UUID",
      styles:
        "#T_FAKE_UUID_row1_col1, #T_FAKE_UUID_row0_col0 { color: white; background-color: pink }",
      displayValues: DISPLAY_VALUES,
      caption: "FAKE_CAPTION",
    },
  }
  const data = new Quiver(element)

  const cell = getCellFromArrow(
    { ...MOCK_NUMBER_COLUMN, isEditable: true },
    data.getCell(0, 1),
    getStyledCell(data, 0, 1),
    element.styler.styles
  )

  expect(cell).toEqual({
    allowOverlay: true,
    contentAlign: "right",
    copyData: "1",
    data: 1,
    displayData: "1",
    isMissingValue: false,
    kind: "number",
    readonly: true,
    style: "normal",
    thousandSeparator: "",
    allowNegative: true,
    fixedDecimals: 0,
  })
})

describe("getColumnTypeFromArrow", () => {
  it.each([
    [
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field("test", new Float64(), true),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "float64",
          numpy_type: "float64",
          metadata: null,
        },
        categoricalOptions: undefined,
      },
      NumberColumn,
    ],
    [
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field("test", new Int(true, 64), true),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "int64",
          numpy_type: "int64",
          metadata: null,
        },
        categoricalOptions: undefined,
      },
      NumberColumn,
    ],
    [
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field("test", new Int(false, 64), true),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "uint64",
          numpy_type: "uint64",
          metadata: null,
        },
        categoricalOptions: undefined,
      },
      NumberColumn,
    ],
    [
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field("test", new BoolType(), true),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "bool",
          numpy_type: "bool",
          metadata: null,
        },
        categoricalOptions: undefined,
      },
      CheckboxColumn,
    ],
    [
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field(
          "test",
          new Timestamp(TimeUnit.NANOSECOND),
          true
        ),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "datetime",
          numpy_type: "datetime64[ns]",
          metadata: null,
        },
        categoricalOptions: undefined,
      },
      DateTimeColumn,
    ],
    [
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field(
          "test",
          new List(new Field("test", new Int64(), true)),
          true
        ),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "list[int64]",
          numpy_type: "object",
          metadata: null,
        },
      },
      ListColumn,
    ],
    [
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field("test", new Struct([]), true),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "object",
          numpy_type: "object",
          metadata: null,
        },
      },
      ObjectColumn,
    ],
    [
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field(
          "test",
          new Dictionary(new Utf8(), new Uint8()),
          true
        ),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "categorical",
          numpy_type: "object",
          metadata: null,
        },
      },
      SelectboxColumn,
    ],
    [
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field(
          "test",
          new Struct([
            new Field("left", new Int64(), true),
            new Field("right", new Int64(), true),
          ]),
          true
        ),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "object",
          numpy_type: "interval[int64, both]",
          metadata: null,
        },
        categoricalOptions: undefined,
      },
      ObjectColumn,
    ],
    [
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field("test", new Binary(), true),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "bytes",
          numpy_type: "object",
          metadata: null,
        },
        categoricalOptions: undefined,
      },
      ObjectColumn,
    ],
  ])(
    "interprets %s as column type: %s",
    (arrowType: ArrowType, expectedType: ColumnCreator) => {
      expect(getColumnTypeFromArrow(arrowType)).toEqual(expectedType)
    }
  )

  // Time and date arrow types are kept in a separate it.each: unlike the other
  // arrow types above, apache-arrow's Time/DateDay instances throw during
  // vitest's it.each title serialization (%s), which would fail suite
  // collection. Using an explicit string label avoids serializing them.
  it.each([
    [
      "period",
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field("test", new Int64(), true),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "object",
          numpy_type: "period[D]",
          metadata: null,
        },
      },
      ObjectColumn,
    ],
    [
      "time",
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field("test", new Time(TimeUnit.SECOND, 64), true),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "time",
          numpy_type: "object",
          metadata: null,
        },
      },
      TimeColumn,
    ],
    [
      "date",
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field("test", new DateDay(), true),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "date",
          numpy_type: "object",
          metadata: null,
        },
      },
      DateColumn,
    ],
    [
      "duration",
      {
        type: DataFrameCellType.DATA,
        arrowField: new Field(
          "test",
          new Duration(TimeUnit.MICROSECOND),
          true
        ),
        pandasType: {
          field_name: "test",
          name: "test",
          pandas_type: "object",
          numpy_type: "timedelta64[us]",
          metadata: null,
        },
      },
      NumberColumn,
    ],
  ])(
    "interprets %s type as the correct column",
    (_label: string, arrowType: ArrowType, expectedType: ColumnCreator) => {
      expect(getColumnTypeFromArrow(arrowType)).toEqual(expectedType)
    }
  )
})

it("uses arrowCell.contentType instead of column.arrowType for object types", () => {
  const MOCK_OBJECT_COLUMN = ObjectColumn({
    id: "1",
    name: "object_column",
    title: "Object column",
    indexNumber: 0,
    isEditable: false,
    isHidden: false,
    isIndex: false,
    isPinned: false,
    isStretched: false,
    arrowType: {
      type: DataFrameCellType.DATA,
      arrowField: new Field("object_column", new Float64(), true),
      pandasType: undefined,
    },
  })

  // Create a mock arrowCell with a string content type instead of number
  const arrowCell = {
    content: 0.12345678,
    contentType: {
      type: DataFrameCellType.DATA,
      arrowField: new Field("object_column", new Utf8(), true),
      pandasType: undefined,
    },
    type: "data",
  } as object as DataFrameCell

  const cell = getCellFromArrow(
    MOCK_OBJECT_COLUMN,
    arrowCell,
    undefined,
    undefined
  )

  // The cell should be formatted as a string since arrowCell.contentType is Utf8
  expect(cell).toEqual({
    allowOverlay: true,
    contentAlignment: undefined,
    // the float type would have formatted the number to 0.1235
    data: "0.12345678",
    displayData: "0.12345678",
    isMissingValue: false,
    kind: "text",
    readonly: true,
    style: "normal",
  })
})
