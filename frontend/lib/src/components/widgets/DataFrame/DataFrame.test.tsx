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

import { forwardRef, type ReactElement, useImperativeHandle } from "react"

import {
  CompactSelection,
  type GridCell,
  type GridSelection,
} from "@glideapps/glide-data-grid"
import { act, fireEvent, screen, waitFor } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"

import { Dataframe as DataframeProto } from "@streamlit/protobuf"

import { DATAFRAME_PORTAL_ID } from "~lib/components/core/Portal/constants"
import {
  ScriptRunContext,
  type ScriptRunContextProps,
} from "~lib/components/core/ScriptRunContext"
import { ToolbarBesideContext } from "~lib/components/shared/Toolbar/Toolbar"
import { Quiver } from "~lib/dataframes/Quiver"
import * as UseResizeObserver from "~lib/hooks/useResizeObserver"
import * as UseScrollbarGutterSize from "~lib/hooks/useScrollbarGutterSize"
import { EMPTY } from "~lib/mocks/arrow/empty"
import { TEN_BY_TEN } from "~lib/mocks/arrow/tenByTen"
import { ScriptRunState } from "~lib/ScriptRunState"
import { render, renderWithContexts } from "~lib/test_util"
import { WidgetStateManager } from "~lib/WidgetStateManager"

// Track DataEditor calls for assertions - separate from the component so we can use forwardRef
const dataEditorMockFn = vi.fn()
const dataEditorScrollToMock = vi.fn()
const dataEditorRemeasureColumnsMock = vi.fn()
const dataEditorUpdateCellsMock = vi.fn()

vi.mock("@glideapps/glide-data-grid", async () => ({
  ...(await vi.importActual("@glideapps/glide-data-grid")),
  // Use forwardRef to properly handle refs passed from DataFrame.
  // Don't spread props to the div - they contain non-DOM attributes like
  // imageEditorOverride, headerIcons, validateCell, onPaste, etc.
  DataEditor: forwardRef((props, ref) => {
    dataEditorMockFn(props, {})
    useImperativeHandle(ref, () => ({
      updateCells: dataEditorUpdateCellsMock,
      remeasureColumns: dataEditorRemeasureColumnsMock,
      scrollTo: dataEditorScrollToMock,
    }))
    // DataFrame measures scrollbars from glide's `.dvn-stack` scroll area.
    return <div data-testid="mock-data-editor" className="dvn-stack" />
  }),
}))

// The native-file-system-adapter creates some issues in the test environment
// so we mock it out. The errors might be related to the missing typescript
// distribution. But the file picker most likely wouldn't work anyways in jest-dom.
vi.mock("native-file-system-adapter", () => ({}))

import DataFrame, { type DataFrameProps } from "./DataFrame"
import { DEBOUNCE_TIME_MS as TOOLTIP_DEBOUNCE_TIME_MS } from "./hooks/useTooltips"
import { DEBOUNCE_TIME_MS } from "./hooks/useWidgetState"

const getProps = (
  data: Uint8Array,
  editingMode: DataframeProto.EditingMode = DataframeProto.EditingMode
    .READ_ONLY
): DataFrameProps => ({
  element: DataframeProto.create({
    arrowData: { data },
    editingMode,
  }),
  elementHash: "test-hash",
  disabled: false,
  widgetMgr: {
    getStringValue: vi.fn(),
  } as unknown as WidgetStateManager,
})

describe("DataFrame widget", () => {
  const props = getProps(TEN_BY_TEN)

  const getDataEditorProps = (): Record<string, unknown> =>
    dataEditorMockFn.mock.lastCall?.[0] as Record<string, unknown>

  const getEditorColumns = (): { title: string }[] =>
    getDataEditorProps().columns as { title: string }[]

  const createWidgetMgr = (): WidgetStateManager =>
    ({
      getStringValue: vi.fn(),
      setStringValue: vi.fn(),
      getElementState: vi.fn(),
      setElementState: vi.fn(),
    }) as unknown as WidgetStateManager

  const emptyGridSelection = (): GridSelection => ({
    columns: CompactSelection.empty(),
    rows: CompactSelection.empty(),
    current: undefined,
  })

  const cellSelection = (): GridSelection => ({
    ...emptyGridSelection(),
    current: {
      cell: [1, 0],
      range: { x: 1, y: 0, width: 1, height: 1 },
      rangeStack: [],
    },
  })

  const COLUMN_MENU_BOUNDS = { x: 10, y: 20, width: 80, height: 24 }

  const invokeDataEditorCallback = (
    name: string,
    ...args: unknown[]
  ): void => {
    const callback = getDataEditorProps()[name] as (
      ...cbArgs: unknown[]
    ) => void
    callback(...args)
  }

  const selectRow = (rowIndex: number): void => {
    act(() => {
      invokeDataEditorCallback("onGridSelectionChange", {
        ...emptyGridSelection(),
        rows: CompactSelection.fromSingleSelection(rowIndex),
      })
    })
  }

  const clickColumnHeader = (columnIdx = 1): void => {
    act(() => {
      invokeDataEditorCallback("onHeaderClicked", columnIdx, {})
    })
  }

  const openColumnMenu = (columnIdx = 1): void => {
    act(() => {
      invokeDataEditorCallback(
        "onHeaderMenuClick",
        columnIdx,
        COLUMN_MENU_BOUNDS
      )
    })
  }

  const EMPTY_SELECTION_STATE = JSON.stringify({
    selection: { rows: [], columns: [], cells: [] },
  })
  const ROW_SELECTION_STATE = JSON.stringify({
    selection: { rows: [1], columns: [], cells: [] },
  })

  const renderRowSelectionDataFrame = (
    selectionState?: string
  ): { rerender: (nextSelectionState?: string) => void } => {
    const widgetMgr = createWidgetMgr()
    const frame = (state?: string): ReactElement => (
      <DataFrame
        {...getProps(TEN_BY_TEN)}
        element={DataframeProto.create({
          arrowData: { data: TEN_BY_TEN },
          editingMode: DataframeProto.EditingMode.READ_ONLY,
          selectionMode: [DataframeProto.SelectionMode.MULTI_ROW],
          selectionState: state,
        })}
        widgetMgr={widgetMgr}
      />
    )

    const { rerender } = render(frame(selectionState))
    return {
      rerender: (nextSelectionState?: string): void => {
        rerender(frame(nextSelectionState))
      },
    }
  }

  const selectedRows = (): number[] =>
    (
      getDataEditorProps() as { gridSelection: GridSelection }
    ).gridSelection.rows.toArray()

  const currentCell = (): readonly [number, number] | undefined =>
    (getDataEditorProps().gridSelection as GridSelection).current?.cell

  const getCell = (col: number, row: number): GridCell =>
    (
      getDataEditorProps().getCellContent as (
        item: readonly [number, number]
      ) => GridCell
    )([col, row])

  beforeEach(() => {
    vi.clearAllMocks()
    dataEditorMockFn.mockClear()
    dataEditorScrollToMock.mockClear()
    dataEditorRemeasureColumnsMock.mockClear()
    dataEditorUpdateCellsMock.mockClear()
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [250],
    })
    // afterEach restoreAllMocks() resets vitest.setup.ts's matchMedia mock.
    // Re-stub matches:false so cell-selection stays focus-gated (isTouchDevice).
    window.matchMedia = vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }))
    // DataFrame portals column menus into #portal (normally created by
    // PortalProvider); without this host, createPortal would target null.
    if (!document.getElementById(DATAFRAME_PORTAL_ID)) {
      const portal = document.createElement("div")
      portal.id = DATAFRAME_PORTAL_ID
      document.body.appendChild(portal)
    }
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    document.getElementById(DATAFRAME_PORTAL_ID)?.remove()
  })

  it("renders without crashing", () => {
    render(<DataFrame {...props} />)
    expect(screen.getAllByTestId("stDataFrameResizable").length).toBe(1)
  })

  it("renders when widgetMgr is undefined", () => {
    const propsWithoutWidgetMgr = {
      ...getProps(TEN_BY_TEN),
      widgetMgr: undefined,
    }

    render(<DataFrame {...propsWithoutWidgetMgr} />)

    // If it renders, the main container should be in the document
    expect(screen.getByTestId("stDataFrame")).toBeVisible()
  })

  it("should have correct className", () => {
    render(<DataFrame {...props} />)

    const styledResizableContainer = screen.getByTestId("stDataFrame")

    expect(styledResizableContainer).toHaveClass("stDataFrame")
  })

  it("sets role=region and aria-label on the grid host when alt is provided", () => {
    render(
      <DataFrame
        {...getProps(TEN_BY_TEN)}
        element={DataframeProto.create({
          arrowData: { data: TEN_BY_TEN },
          editingMode: DataframeProto.EditingMode.READ_ONLY,
          alt: "Top 20 customers by revenue",
        })}
      />
    )

    const gridHost = screen.getByTestId("stDataFrameResizable")
    expect(gridHost).toHaveAttribute("role", "region")
    expect(gridHost).toHaveAccessibleName("Top 20 customers by revenue")
    // Outer wrapper stays unnamed so the toolbar is outside the named region.
    expect(screen.getByTestId("stDataFrame")).not.toHaveAttribute("role")
    expect(screen.getByTestId("stDataFrame")).not.toHaveAttribute("aria-label")
    // Toolbar chrome reuses alt as button context (separate from the region name).
    expect(
      screen.getByRole("button", {
        name: /^Fullscreen: Top 20 customers by revenue$/,
      })
    ).toBeInTheDocument()
    expect(
      screen.getByRole("button", {
        name: /^Download as CSV: Top 20 customers by revenue$/,
      })
    ).toBeInTheDocument()
    // Glide still mounts under the named host and is not aria-hidden
    // (unit tests mock DataEditor as mock-data-editor).
    const glideEditor = screen.getByTestId("mock-data-editor")
    expect(glideEditor).toBeVisible()
    expect(gridHost).toContainElement(glideEditor)
    expect(gridHost).not.toHaveAttribute("aria-hidden")
    expect(glideEditor).not.toHaveAttribute("aria-hidden")
  })

  it("omits role and aria-label when alt is not provided", () => {
    render(<DataFrame {...props} />)

    const gridHost = screen.getByTestId("stDataFrameResizable")
    expect(gridHost).not.toHaveAttribute("role")
    expect(gridHost).not.toHaveAttribute("aria-label")
  })

  it.each(["", "   "])("omits role and aria-label when alt is %j", alt => {
    render(
      <DataFrame
        {...getProps(TEN_BY_TEN)}
        element={DataframeProto.create({
          arrowData: { data: TEN_BY_TEN },
          editingMode: DataframeProto.EditingMode.READ_ONLY,
          alt,
        })}
      />
    )

    const gridHost = screen.getByTestId("stDataFrameResizable")
    expect(gridHost).not.toHaveAttribute("role")
    expect(gridHost).not.toHaveAttribute("aria-label")
  })

  it("should have a toolbar", () => {
    render(<DataFrame {...props} />)

    const dataframeToolbar = screen.getByTestId("stElementToolbar")

    expect(dataframeToolbar).toBeInTheDocument()

    // Verify expected toolbar buttons: search, column visibility, download, fullscreen
    const toolbarButtons = screen.getAllByTestId("stElementToolbarButton")
    expect(toolbarButtons).toHaveLength(4)
  })

  it("hides CSV export when data export is disabled", () => {
    renderWithContexts(<DataFrame {...props} />, {
      libConfigContext: { disableDataExport: true },
    })

    expect(screen.queryByLabelText("Download as CSV")).not.toBeInTheDocument()
    expect(screen.getByLabelText("Search")).toBeInTheDocument()
    expect(screen.getByLabelText("Show/hide columns")).toBeInTheDocument()
  })

  it("disables clipboard copy for read-only dataframes when data export is disabled", () => {
    renderWithContexts(<DataFrame {...props} />, {
      libConfigContext: { disableDataExport: true },
    })

    expect(dataEditorMockFn.mock.lastCall?.[0]).toEqual(
      expect.objectContaining({
        getCellsForSelection: true,
        keybindings: expect.objectContaining({
          copy: false,
          cut: false,
        }),
      })
    )
  })

  it("disables clipboard copy for data editors but keeps paste when data export is disabled", () => {
    renderWithContexts(
      <DataFrame
        {...getProps(TEN_BY_TEN, DataframeProto.EditingMode.DYNAMIC)}
      />,
      {
        libConfigContext: { disableDataExport: true },
      }
    )

    expect(dataEditorMockFn.mock.lastCall?.[0]).toEqual(
      expect.objectContaining({
        getCellsForSelection: true,
        keybindings: expect.objectContaining({
          copy: false,
          cut: false,
        }),
        onPaste: expect.any(Function),
      })
    )
  })

  const renderEditableDataFrame = (): {
    widgetMgr: WidgetStateManager
    updatedCell: GridCell
  } => {
    vi.useFakeTimers()
    const widgetMgr = createWidgetMgr()

    render(
      <DataFrame
        {...getProps(TEN_BY_TEN, DataframeProto.EditingMode.FIXED)}
        widgetMgr={widgetMgr}
      />
    )

    const dataEditorProps = dataEditorMockFn.mock.lastCall?.[0]
    const updatedCell = {
      ...dataEditorProps.getCellContent([1, 0]),
      data: 999,
      displayData: "999",
    }
    return { widgetMgr, updatedCell }
  }

  it("flushes a pending edit when clicking outside the data editor", () => {
    const { widgetMgr, updatedCell } = renderEditableDataFrame()
    const dataEditorProps = dataEditorMockFn.mock.lastCall?.[0]

    act(() => {
      const pointerDownEvent = new MouseEvent("pointerdown")
      Object.defineProperty(pointerDownEvent, "target", {
        value: document.body,
      })
      expect(dataEditorProps.isOutsideClick(pointerDownEvent)).toBe(true)
      dataEditorProps.onCellEdited([1, 0], updatedCell)
      dataEditorProps.onFinishedEditing(updatedCell, [0, 0])
    })
    expect(widgetMgr.setStringValue).toHaveBeenCalledOnce()

    act(() => {
      vi.runAllTimers()
    })
    expect(widgetMgr.setStringValue).toHaveBeenCalledOnce()
  })

  it("keeps a pending edit debounced when clicking another grid cell", () => {
    const { widgetMgr, updatedCell } = renderEditableDataFrame()
    const dataEditorProps = dataEditorMockFn.mock.lastCall?.[0]

    const pointerDownEvent = new MouseEvent("pointerdown")
    Object.defineProperty(pointerDownEvent, "target", {
      value: screen.getByTestId("mock-data-editor"),
    })

    act(() => {
      expect(dataEditorProps.isOutsideClick(pointerDownEvent)).toBe(true)
      dataEditorProps.onCellEdited([1, 0], updatedCell)
      dataEditorProps.onFinishedEditing(updatedCell, [0, 0])
    })
    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()

    act(() => {
      vi.runAllTimers()
    })
    expect(widgetMgr.setStringValue).toHaveBeenCalledOnce()
  })

  it.each([
    ["Enter", [0, 1], true],
    ["Tab", [1, 0], true],
    ["a zero-movement editor completion", [0, 0], false],
  ] as const)(
    "keeps pending edits debounced for %s",
    (_key, movement, armOutsideClick) => {
      const { widgetMgr, updatedCell } = renderEditableDataFrame()
      const dataEditorProps = dataEditorMockFn.mock.lastCall?.[0]
      let outsideClickResult: boolean | undefined

      act(() => {
        if (armOutsideClick) {
          const pointerDownEvent = new MouseEvent("pointerdown")
          Object.defineProperty(pointerDownEvent, "target", {
            value: document.body,
          })
          outsideClickResult = dataEditorProps.isOutsideClick(pointerDownEvent)
        }
        dataEditorProps.onCellEdited([1, 0], updatedCell)
        dataEditorProps.onFinishedEditing(updatedCell, movement)
      })
      expect(outsideClickResult).toBe(armOutsideClick ? true : undefined)
      expect(widgetMgr.setStringValue).not.toHaveBeenCalled()

      act(() => {
        vi.runAllTimers()
      })
      expect(widgetMgr.setStringValue).toHaveBeenCalledOnce()
    }
  )

  it("shows search when Ctrl+F is pressed and search is enabled", () => {
    render(<DataFrame {...props} />)

    const event = {
      ctrlKey: true,
      metaKey: false,
      key: "f",
      stopPropagation: vi.fn(),
      preventDefault: vi.fn(),
    }

    expect(dataEditorMockFn.mock.lastCall?.[0]).toEqual(
      expect.objectContaining({
        showSearch: false,
      })
    )

    act(() => {
      dataEditorMockFn.mock.lastCall?.[0].onKeyDown(event)
    })

    expect(event.stopPropagation).toHaveBeenCalled()
    expect(event.preventDefault).toHaveBeenCalled()
    expect(dataEditorMockFn.mock.lastCall?.[0]).toEqual(
      expect.objectContaining({
        showSearch: true,
      })
    )
  })

  it("shows search when Cmd+F is pressed and search is enabled", () => {
    render(<DataFrame {...props} />)

    const event = {
      ctrlKey: false,
      metaKey: true,
      key: "f",
      stopPropagation: vi.fn(),
      preventDefault: vi.fn(),
    }

    expect(dataEditorMockFn.mock.lastCall?.[0]).toEqual(
      expect.objectContaining({
        showSearch: false,
      })
    )

    act(() => {
      dataEditorMockFn.mock.lastCall?.[0].onKeyDown(event)
    })

    expect(event.stopPropagation).toHaveBeenCalled()
    expect(event.preventDefault).toHaveBeenCalled()
    expect(dataEditorMockFn.mock.lastCall?.[0]).toEqual(
      expect.objectContaining({
        showSearch: true,
      })
    )
  })

  it("does not handle Ctrl+F when search is disabled", () => {
    render(<DataFrame {...getProps(EMPTY)} />)

    const event = {
      ctrlKey: true,
      metaKey: false,
      key: "f",
      stopPropagation: vi.fn(),
      preventDefault: vi.fn(),
    }

    act(() => {
      dataEditorMockFn.mock.lastCall?.[0].onKeyDown(event)
    })

    expect(event.stopPropagation).not.toHaveBeenCalled()
    expect(event.preventDefault).not.toHaveBeenCalled()
    expect(dataEditorMockFn.mock.lastCall?.[0]).toEqual(
      expect.objectContaining({
        showSearch: false,
      })
    )
  })

  it("hides the search overlay when search becomes disabled while open", () => {
    const { rerender } = render(<DataFrame {...props} />)

    act(() => {
      dataEditorMockFn.mock.lastCall?.[0].onKeyDown({
        ctrlKey: true,
        metaKey: false,
        key: "f",
        stopPropagation: vi.fn(),
        preventDefault: vi.fn(),
      })
    })

    expect(dataEditorMockFn.mock.lastCall?.[0]).toEqual(
      expect.objectContaining({
        showSearch: true,
      })
    )

    // The dataframe becomes empty, which disables search. The overlay must
    // not stay stuck open since both the toolbar button and the keyboard
    // shortcut are disabled in that case.
    rerender(<DataFrame {...getProps(EMPTY)} />)

    expect(dataEditorMockFn.mock.lastCall?.[0]).toEqual(
      expect.objectContaining({
        showSearch: false,
      })
    )
  })

  it("should show column visibility button when all columns are visible", () => {
    render(<DataFrame {...props} />)

    // The column visibility button should be present even when all columns are shown
    // (it appears when the toolbar is shown via hover)
    expect(screen.getByLabelText("Show/hide columns")).toBeInTheDocument()
  })

  it("Touch detection correctly deactivates some features", () => {
    vi.spyOn(window, "matchMedia").mockImplementation((query: string) => ({
      matches: true,
      media: query,
      onchange: null,
      // MediaQueryList still declares these deprecated methods as required
      // members, so the typed mock has to provide them.
      // eslint-disable-next-line @typescript-eslint/no-deprecated
      addListener: vi.fn(),
      // eslint-disable-next-line @typescript-eslint/no-deprecated
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }))

    render(
      <DataFrame {...getProps(TEN_BY_TEN, DataframeProto.EditingMode.FIXED)} />
    )
    // Check the mock was called with the expected props
    expect(dataEditorMockFn).toHaveBeenCalledWith(
      expect.objectContaining({
        rangeSelect: "cell",
        fillHandle: false,
        onColumnResize: undefined,
      }),
      {}
    )
  })

  it("enables trailing row for ADD_ONLY editing mode", () => {
    render(
      <DataFrame
        {...getProps(TEN_BY_TEN, DataframeProto.EditingMode.ADD_ONLY)}
      />
    )

    // ADD_ONLY mode should enable trailingRowOptions for adding rows
    expect(dataEditorMockFn).toHaveBeenCalledWith(
      expect.objectContaining({
        trailingRowOptions: expect.objectContaining({
          sticky: false,
          tint: true,
        }),
      }),
      {}
    )

    // ADD_ONLY mode should NOT enable row deletion features
    expect(dataEditorMockFn).not.toHaveBeenCalledWith(
      expect.objectContaining({
        rowSelect: "multi",
        rowSelectionMode: "multi",
      }),
      {}
    )
  })

  it("enables row selection for DELETE_ONLY editing mode", () => {
    render(
      <DataFrame
        {...getProps(TEN_BY_TEN, DataframeProto.EditingMode.DELETE_ONLY)}
      />
    )

    // DELETE_ONLY mode should enable row selection for deleting rows
    expect(dataEditorMockFn).toHaveBeenCalledWith(
      expect.objectContaining({
        rowSelect: "multi",
        rowSelectionMode: "multi",
      }),
      {}
    )

    // DELETE_ONLY mode should NOT enable row adding features
    expect(dataEditorMockFn).not.toHaveBeenCalledWith(
      expect.objectContaining({
        trailingRowOptions: expect.anything(),
      }),
      {}
    )
  })

  it("enables both trailing row and row selection for DYNAMIC editing mode", () => {
    render(
      <DataFrame
        {...getProps(TEN_BY_TEN, DataframeProto.EditingMode.DYNAMIC)}
      />
    )

    // DYNAMIC mode should enable both adding and deleting rows
    expect(dataEditorMockFn).toHaveBeenCalledWith(
      expect.objectContaining({
        trailingRowOptions: expect.objectContaining({
          sticky: false,
          tint: true,
        }),
        rowSelect: "multi",
        rowSelectionMode: "multi",
      }),
      {}
    )
  })

  it("renders empty-state cell content when the table has no rows", () => {
    render(<DataFrame {...getProps(EMPTY)} />)

    const cell = (
      getDataEditorProps().getCellContent as (
        item: readonly [number, number]
      ) => {
        displayData: string
        contentAlign: string
        allowOverlay: boolean
      }
    )([0, 0])

    expect(cell.displayData).toBe("empty")
    expect(cell.contentAlign).toBe("center")
    expect(cell.allowOverlay).toBe(false)
  })

  it("throws when a lazy dataframe is missing its initial chunk", () => {
    const consoleError = vi
      .spyOn(console, "error")
      .mockImplementation(() => {})

    expect(() =>
      render(
        <DataFrame
          {...getProps(TEN_BY_TEN)}
          element={DataframeProto.create({
            lazyData: {
              sourceId: "lazy-source",
              pageSize: 50,
              rowCount: 100,
            },
          })}
        />
      )
    ).toThrow("Lazy dataframe is missing its initial chunk")

    consoleError.mockRestore()
  })

  it("throws when arrow data is missing and no data prop is provided", () => {
    const consoleError = vi
      .spyOn(console, "error")
      .mockImplementation(() => {})

    expect(() =>
      render(
        <DataFrame
          {...getProps(TEN_BY_TEN)}
          element={DataframeProto.create({
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          })}
        />
      )
    ).toThrow("DataFrame element is missing arrowData")

    consoleError.mockRestore()
  })

  it("toggles search from the toolbar and closes it from the grid", async () => {
    const user = userEvent.setup()
    render(<DataFrame {...props} />)

    await user.click(screen.getByLabelText("Search"))
    expect(getDataEditorProps().showSearch).toBe(true)

    await user.click(screen.getByLabelText("Search"))
    expect(getDataEditorProps().showSearch).toBe(false)

    await user.click(screen.getByLabelText("Search"))
    act(() => {
      invokeDataEditorCallback("onSearchClose")
    })
    expect(getDataEditorProps().showSearch).toBe(false)
  })

  it("sorts a column from the header and hides an open search overlay", async () => {
    const user = userEvent.setup()
    render(<DataFrame {...props} />)

    await user.click(screen.getByLabelText("Search"))
    expect(getDataEditorProps().showSearch).toBe(true)

    const unsortedTitle = getEditorColumns()[1].title
    clickColumnHeader()

    expect(getDataEditorProps().showSearch).toBe(false)
    expect(getEditorColumns()[1].title).toBe(`↑ ${unsortedTitle}`)
  })

  it("does not sort when column selection is activated", () => {
    render(
      <DataFrame
        {...getProps(TEN_BY_TEN)}
        element={DataframeProto.create({
          arrowData: { data: TEN_BY_TEN },
          editingMode: DataframeProto.EditingMode.READ_ONLY,
          selectionMode: [DataframeProto.SelectionMode.MULTI_COLUMN],
        })}
      />
    )

    const titlesBeforeSort = getEditorColumns().map(column => column.title)
    clickColumnHeader()
    expect(getEditorColumns().map(column => column.title)).toEqual(
      titlesBeforeSort
    )
  })

  it("applies row selection and clears it from the toolbar", async () => {
    const user = userEvent.setup()
    renderRowSelectionDataFrame()

    expect(screen.queryByLabelText("Clear selection")).not.toBeInTheDocument()

    selectRow(2)

    expect(screen.getByLabelText("Clear selection")).toBeInTheDocument()
    await user.click(screen.getByLabelText("Clear selection"))
    expect(screen.queryByLabelText("Clear selection")).not.toBeInTheDocument()
  })

  it("preserves selected rows after a column sort", () => {
    vi.useFakeTimers()
    renderRowSelectionDataFrame()

    selectRow(2)

    const selectedDisplayRows = (): number[] =>
      (getDataEditorProps().gridSelection as GridSelection).rows.toArray()
    const cellDataAtRow = (row: number): unknown => {
      const getCellContent = getDataEditorProps().getCellContent as (
        cell: [number, number]
      ) => GridCell
      const cell = getCellContent([1, row])
      return "displayData" in cell ? cell.displayData : cell.kind
    }

    expect(selectedDisplayRows()).toEqual([2])
    expect(screen.getByLabelText("Clear selection")).toBeInTheDocument()
    const selectedCellData = cellDataAtRow(2)

    // Row selection is remapped on a 0ms timeout after sort; flush it.
    // First click sorts ascending (already ordered); second click reverses so
    // original row 2 moves away from display index 2.
    act(() => {
      invokeDataEditorCallback("onHeaderClicked", 1, {})
    })
    act(() => {
      invokeDataEditorCallback("onHeaderClicked", 1, {})
    })
    act(() => {
      vi.runAllTimers()
    })

    const remappedRows = selectedDisplayRows()
    expect(remappedRows).toHaveLength(1)
    expect(remappedRows[0]).not.toBe(2)
    expect(cellDataAtRow(remappedRows[0])).toEqual(selectedCellData)
    expect(screen.getByLabelText("Clear selection")).toBeInTheDocument()
  })

  it("applies programmatic selection from selectionState", () => {
    renderRowSelectionDataFrame(ROW_SELECTION_STATE)

    expect(screen.getByLabelText("Clear selection")).toBeInTheDocument()
  })

  it("clears programmatic selection when selectionState is empty", () => {
    const { rerender } = renderRowSelectionDataFrame(ROW_SELECTION_STATE)

    expect(screen.getByLabelText("Clear selection")).toBeInTheDocument()

    rerender(EMPTY_SELECTION_STATE)

    expect(screen.queryByLabelText("Clear selection")).not.toBeInTheDocument()
  })

  it("applies a later identical empty selectionState after a user reselects", () => {
    const { rerender } = renderRowSelectionDataFrame(EMPTY_SELECTION_STATE)

    expect(screen.queryByLabelText("Clear selection")).not.toBeInTheDocument()

    selectRow(1)

    expect(screen.getByLabelText("Clear selection")).toBeInTheDocument()

    // User-driven reruns omit the one-shot field. processedSelectionStateRef
    // must reset here or the next identical empty JSON is dropped.
    rerender(undefined)

    expect(screen.getByLabelText("Clear selection")).toBeInTheDocument()

    rerender(EMPTY_SELECTION_STATE)

    expect(screen.queryByLabelText("Clear selection")).not.toBeInTheDocument()
  })

  it("applies a later identical non-empty selectionState after a user reselects", () => {
    const { rerender } = renderRowSelectionDataFrame(ROW_SELECTION_STATE)

    selectRow(3)
    expect(selectedRows()).toEqual([3])
    rerender(undefined)
    rerender(ROW_SELECTION_STATE)

    expect(selectedRows()).toEqual([1])
  })

  it("does not re-apply the same selectionState after a user selection", () => {
    const { rerender } = renderRowSelectionDataFrame(ROW_SELECTION_STATE)

    selectRow(3)
    rerender(ROW_SELECTION_STATE)

    expect(selectedRows()).toEqual([3])
  })

  it("adds a row from the toolbar in dynamic editing mode", async () => {
    const user = userEvent.setup()

    render(
      <DataFrame
        {...getProps(TEN_BY_TEN, DataframeProto.EditingMode.DYNAMIC)}
        widgetMgr={createWidgetMgr()}
      />
    )

    expect(getDataEditorProps().rows).toBe(10)
    expect(screen.getByLabelText("Add row")).toBeInTheDocument()
    expect(screen.queryByLabelText("Delete row(s)")).not.toBeInTheDocument()

    await user.click(screen.getByLabelText("Add row"))

    expect(getDataEditorProps().rows).toBe(11)
    expect(dataEditorScrollToMock).toHaveBeenCalledWith(0, 10, "vertical")
    expect(screen.getByLabelText("Add row")).toBeInTheDocument()
  })

  it("deletes selected rows from the toolbar in delete-only mode", async () => {
    const user = userEvent.setup()

    render(
      <DataFrame
        {...getProps(TEN_BY_TEN, DataframeProto.EditingMode.DELETE_ONLY)}
        widgetMgr={createWidgetMgr()}
      />
    )

    expect(getDataEditorProps().rows).toBe(10)
    selectRow(1)

    expect(screen.getByLabelText("Delete row(s)")).toBeInTheDocument()
    await user.click(screen.getByLabelText("Delete row(s)"))

    expect(getDataEditorProps().rows).toBe(9)
    expect(screen.queryByLabelText("Delete row(s)")).not.toBeInTheDocument()
    expect(screen.queryByLabelText("Clear selection")).not.toBeInTheDocument()
  })

  it("toggles the column visibility menu from the toolbar", async () => {
    const user = userEvent.setup()
    render(<DataFrame {...props} />)

    expect(
      screen.queryByTestId("stDataFrameColumnVisibilityMenu")
    ).not.toBeInTheDocument()

    await user.click(screen.getByLabelText("Show/hide columns"))
    expect(screen.getByTestId("stDataFrameColumnVisibilityMenu")).toBeVisible()

    await user.click(screen.getByLabelText("Show/hide columns"))
    expect(
      screen.queryByTestId("stDataFrameColumnVisibilityMenu")
    ).not.toBeInTheDocument()
  })

  it("opens the column menu and pins the column", async () => {
    const user = userEvent.setup()
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [2000],
    })
    render(<DataFrame {...props} />)

    const freezeColumnsBeforePin = getDataEditorProps().freezeColumns as number
    openColumnMenu()

    expect(screen.getByTestId("stDataFrameColumnMenu")).toBeVisible()
    await user.click(screen.getByText("Pin column"))

    expect(
      screen.queryByTestId("stDataFrameColumnMenu")
    ).not.toBeInTheDocument()
    expect(getDataEditorProps().freezeColumns).toBe(freezeColumnsBeforePin + 1)
  })

  it("autosizes a column from the column menu", async () => {
    const user = userEvent.setup()
    render(<DataFrame {...props} />)

    openColumnMenu()
    await user.click(screen.getByText("Autosize"))

    expect(
      screen.queryByTestId("stDataFrameColumnMenu")
    ).not.toBeInTheDocument()
    expect(dataEditorRemeasureColumnsMock).toHaveBeenCalled()
  })

  it("sorts a column from the column menu", async () => {
    const user = userEvent.setup()
    render(<DataFrame {...props} />)

    const unsortedTitle = getEditorColumns()[1].title
    openColumnMenu()
    await user.click(screen.getByText("Sort ascending"))

    expect(
      screen.queryByTestId("stDataFrameColumnMenu")
    ).not.toBeInTheDocument()
    expect(getEditorColumns()[1].title).toBe(`↑ ${unsortedTitle}`)
  })

  it("hides a column from the column menu", async () => {
    const user = userEvent.setup()
    render(<DataFrame {...props} />)

    const columnCount = getEditorColumns().length
    openColumnMenu()
    await user.click(screen.getByText("Hide column"))

    expect(
      screen.queryByTestId("stDataFrameColumnMenu")
    ).not.toBeInTheDocument()
    expect(getEditorColumns()).toHaveLength(columnCount - 1)
  })

  it("does not open a column menu while the visibility menu is open", async () => {
    const user = userEvent.setup()
    render(<DataFrame {...props} />)

    await user.click(screen.getByLabelText("Show/hide columns"))
    expect(screen.getByTestId("stDataFrameColumnVisibilityMenu")).toBeVisible()

    openColumnMenu()

    expect(
      screen.queryByTestId("stDataFrameColumnMenu")
    ).not.toBeInTheDocument()
  })

  it("tracks focus from mouse movement over the grid", () => {
    render(<DataFrame {...props} />)

    act(() => {
      invokeDataEditorCallback("onMouseMove", { kind: "out-of-bounds" })
    })
    act(() => {
      invokeDataEditorCallback("onGridSelectionChange", cellSelection())
    })
    expect(
      (getDataEditorProps().gridSelection as GridSelection).current
    ).toBeUndefined()

    act(() => {
      invokeDataEditorCallback("onMouseMove", { kind: "cell" })
    })
    act(() => {
      invokeDataEditorCallback("onGridSelectionChange", cellSelection())
    })
    expect(
      (getDataEditorProps().gridSelection as GridSelection).current?.cell
    ).toEqual([1, 0])
  })

  it("highlights the hovered row", () => {
    render(<DataFrame {...props} />)

    act(() => {
      invokeDataEditorCallback("onItemHovered", {
        kind: "cell",
        location: [1, 0],
        bounds: { x: 0, y: 0, width: 40, height: 24 },
        isTouchDevice: false,
      })
    })

    const getRowThemeOverride = getDataEditorProps().getRowThemeOverride as (
      row: number
    ) => { bgCell?: string } | undefined
    expect(getRowThemeOverride(0)).toEqual(
      expect.objectContaining({ bgCell: expect.any(String) })
    )
    expect(getRowThemeOverride(1)).toBeUndefined()
  })

  it("renders a lazy dataframe from its initial chunk with the total row count", () => {
    render(
      <DataFrame
        {...getProps(TEN_BY_TEN)}
        element={DataframeProto.create({
          editingMode: DataframeProto.EditingMode.READ_ONLY,
          lazyData: {
            sourceId: "lazy-source",
            pageSize: 10,
            rowCount: 100,
            initialChunk: { data: TEN_BY_TEN },
          },
        })}
      />
    )

    const dataEditorProps = getDataEditorProps()
    expect(dataEditorProps.rows).toBe(100)
    expect(dataEditorProps.keybindings).toMatchObject({ selectAll: false })
    expect(screen.queryByLabelText("Search")).not.toBeInTheDocument()
  })

  it("renders pre-constructed data and custom toolbar actions", () => {
    render(
      <DataFrame
        {...getProps(TEN_BY_TEN)}
        element={DataframeProto.create({
          editingMode: DataframeProto.EditingMode.READ_ONLY,
        })}
        data={new Quiver({ data: TEN_BY_TEN })}
        customToolbarActions={[
          <button key="custom" type="button">
            Custom action
          </button>,
        ]}
      />
    )

    expect(getDataEditorProps().rows).toBe(10)
    expect(
      screen.getByRole("button", { name: "Custom action" })
    ).toBeInTheDocument()
  })

  it("restores the initial row selection from the widget state", () => {
    const widgetMgr = createWidgetMgr()
    vi.mocked(widgetMgr.getStringValue).mockReturnValue(ROW_SELECTION_STATE)

    render(
      <DataFrame
        {...getProps(TEN_BY_TEN)}
        element={DataframeProto.create({
          arrowData: { data: TEN_BY_TEN },
          editingMode: DataframeProto.EditingMode.READ_ONLY,
          selectionMode: [DataframeProto.SelectionMode.MULTI_ROW],
        })}
        widgetMgr={widgetMgr}
      />
    )

    expect(selectedRows()).toEqual([1])
    expect(screen.getByLabelText("Clear selection")).toBeInTheDocument()
    // Restoring the stored value must not write it back to the widget state.
    expect(widgetMgr.setStringValue).not.toHaveBeenCalled()
  })

  it.each([
    {
      description: "clears the cell selection",
      selectionMode: [],
      expectedCell: undefined,
    },
    {
      description: "keeps the cell selection in cell selection mode",
      selectionMode: [DataframeProto.SelectionMode.MULTI_CELL],
      expectedCell: [1, 0],
    },
  ])(
    "$description when entering fullscreen",
    async ({ selectionMode, expectedCell }) => {
      const user = userEvent.setup()
      render(
        <DataFrame
          {...getProps(TEN_BY_TEN)}
          element={DataframeProto.create({
            arrowData: { data: TEN_BY_TEN },
            editingMode: DataframeProto.EditingMode.READ_ONLY,
            selectionMode,
          })}
        />
      )

      act(() => {
        invokeDataEditorCallback("onGridSelectionChange", cellSelection())
      })
      expect(currentCell()).toEqual([1, 0])

      await user.click(screen.getByRole("button", { name: "Fullscreen" }))

      expect(
        screen.getByRole("button", { name: "Close fullscreen" })
      ).toBeVisible()
      expect(currentCell()).toEqual(expectedCell)
    }
  )

  it("clears the cell selection on blur after the pointer leaves the grid", () => {
    render(<DataFrame {...props} />)

    act(() => {
      invokeDataEditorCallback("onGridSelectionChange", cellSelection())
    })
    act(() => {
      invokeDataEditorCallback("onMouseMove", { kind: "out-of-bounds" })
    })
    const container = screen.getByTestId("stDataFrame")

    // Focus moving to an element inside the dataframe keeps the selection.
    fireEvent.blur(container, {
      relatedTarget: screen.getByTestId("mock-data-editor"),
    })
    expect(currentCell()).toEqual([1, 0])

    fireEvent.blur(container, { relatedTarget: null })
    expect(currentCell()).toBeUndefined()
  })

  it.each([
    { placement: "overlay", isBeside: false },
    { placement: "beside", isBeside: true },
  ])(
    "keeps the cell selection when focus moves to its own $placement toolbar only",
    async ({ isBeside }) => {
      if (isBeside) {
        // A beside bar only mounts for an element with a size, which jsdom
        // does not lay out.
        vi.spyOn(
          HTMLElement.prototype,
          "getBoundingClientRect"
        ).mockReturnValue({
          top: 0,
          right: 100,
          bottom: 100,
          left: 0,
          width: 100,
          height: 100,
          x: 0,
          y: 0,
          toJSON: () => ({}),
        })
      }
      render(
        <ToolbarBesideContext.Provider value={isBeside}>
          <DataFrame {...props} />
        </ToolbarBesideContext.Provider>
      )

      act(() => {
        invokeDataEditorCallback("onGridSelectionChange", cellSelection())
      })
      act(() => {
        invokeDataEditorCallback("onMouseMove", { kind: "out-of-bounds" })
      })
      const container = screen.getByTestId("stDataFrame")
      const ownAction = await waitFor(() => {
        const button = document.querySelector<HTMLButtonElement>(
          '[data-testid="stElementToolbar"] button'
        )
        expect(button).not.toBeNull()
        return button as HTMLButtonElement
      })
      // The portaled bar sits outside the container, so `contains()` alone
      // cannot see it.
      expect(container.contains(ownAction)).toBe(!isBeside)

      // Another element's toolbar must not keep this selection.
      const otherToolbarAction = document.createElement("button")
      otherToolbarAction.setAttribute("data-st-toolbar-id", "other-toolbar")
      document.body.append(otherToolbarAction)
      try {
        fireEvent.blur(container, { relatedTarget: ownAction })
        expect(currentCell()).toEqual([1, 0])

        fireEvent.blur(container, { relatedTarget: otherToolbarAction })
        expect(currentCell()).toBeUndefined()
      } finally {
        otherToolbarAction.remove()
      }
    }
  )

  it("keeps the cell selection on blur while the pointer is over the grid", () => {
    render(<DataFrame {...props} />)

    act(() => {
      invokeDataEditorCallback("onGridSelectionChange", cellSelection())
    })
    fireEvent.blur(screen.getByTestId("stDataFrame"), { relatedTarget: null })

    expect(currentCell()).toEqual([1, 0])
  })

  it("resets edits and selections when its form is cleared on submit", () => {
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    })
    widgetMgr.setFormSubmitBehaviors("form", true)

    render(
      <DataFrame
        element={DataframeProto.create({
          arrowData: { data: TEN_BY_TEN },
          editingMode: DataframeProto.EditingMode.FIXED,
          selectionMode: [DataframeProto.SelectionMode.MULTI_ROW],
          id: "form-editor",
          formId: "form",
        })}
        elementHash="form-hash"
        disabled={false}
        widgetMgr={widgetMgr}
      />
    )

    const getCellText = (): unknown =>
      (getCell(1, 0) as { displayData?: string }).displayData
    const originalText = getCellText()

    act(() => {
      invokeDataEditorCallback("onCellEdited", [1, 0], {
        ...getCell(1, 0),
        data: 999,
        displayData: "999",
      })
    })
    selectRow(2)
    expect(getCellText()).toBe("999")
    expect(selectedRows()).toEqual([2])

    act(() => {
      widgetMgr.submitForm("form", undefined)
    })

    expect(getCellText()).toBe(originalText)
    expect(selectedRows()).toEqual([])
  })

  it("closes the column visibility menu with Escape", async () => {
    const user = userEvent.setup()
    render(<DataFrame {...props} />)

    await user.click(screen.getByLabelText("Show/hide columns"))
    expect(screen.getByTestId("stDataFrameColumnVisibilityMenu")).toBeVisible()

    await user.keyboard("{Escape}")

    expect(
      screen.queryByTestId("stDataFrameColumnVisibilityMenu")
    ).not.toBeInTheDocument()
  })

  it("stops scrollbar pointerdowns from propagating when both scrollbars are shown", async () => {
    const SCROLLBAR_GUTTER = 10
    vi.spyOn(UseScrollbarGutterSize, "useScrollbarGutterSize").mockReturnValue(
      SCROLLBAR_GUTTER
    )
    vi.spyOn(
      HTMLElement.prototype,
      "getBoundingClientRect"
    ).mockImplementation(function getRect(this: HTMLElement): DOMRect {
      // The scroll area is larger than the container (clientWidth and
      // clientHeight are 0 in jsdom), so both scrollbars are shown.
      const size = this.classList.contains("dvn-stack")
        ? { width: 1000, height: 1000 }
        : { width: 300, height: 200 }
      return {
        ...size,
        x: 0,
        y: 0,
        top: 0,
        left: 0,
        right: size.width,
        bottom: size.height,
        toJSON: () => ({}),
      }
    })
    const parentPointerDown = vi.fn()

    render(
      <div onPointerDown={parentPointerDown}>
        <DataFrame {...props} />
      </div>
    )

    await waitFor(() => {
      expect(getDataEditorProps().experimental).toMatchObject({
        paddingBottom: -SCROLLBAR_GUTTER,
        paddingRight: -SCROLLBAR_GUTTER,
      })
    })

    const container = screen.getByTestId("stDataFrame")
    // jsdom has no PointerEvent, so use a MouseEvent to carry coordinates.
    const pointerDownAt = (clientX: number, clientY: number): void => {
      fireEvent(
        container,
        new MouseEvent("pointerdown", { bubbles: true, clientX, clientY })
      )
    }

    // Inside the grid area:
    pointerDownAt(150, 100)
    expect(parentPointerDown).toHaveBeenCalledOnce()

    // On the horizontal scrollbar (bottom edge):
    pointerDownAt(150, 195)
    // On the vertical scrollbar (right edge):
    pointerDownAt(295, 100)
    expect(parentPointerDown).toHaveBeenCalledOnce()
  })

  it("hides the tooltip when the grid selection changes", () => {
    vi.useFakeTimers()
    render(
      <DataFrame
        {...getProps(TEN_BY_TEN)}
        element={DataframeProto.create({
          arrowData: { data: TEN_BY_TEN },
          editingMode: DataframeProto.EditingMode.READ_ONLY,
          columns: JSON.stringify({ _index: { help: "Index help" } }),
        })}
      />
    )

    act(() => {
      invokeDataEditorCallback("onItemHovered", {
        kind: "header",
        location: [0, -1],
        bounds: { x: 0, y: 0, width: 40, height: 24 },
        isTouchDevice: false,
      })
    })
    act(() => {
      vi.advanceTimersByTime(TOOLTIP_DEBOUNCE_TIME_MS)
    })
    expect(screen.getByTestId("stDataFrameTooltipTarget")).toBeVisible()

    act(() => {
      invokeDataEditorCallback("onGridSelectionChange", cellSelection())
    })

    expect(
      screen.queryByTestId("stDataFrameTooltipTarget")
    ).not.toBeInTheDocument()
  })

  it("sorts from the column menu and hides an open search overlay", async () => {
    const user = userEvent.setup()
    render(<DataFrame {...props} />)

    await user.click(screen.getByLabelText("Search"))
    expect(getDataEditorProps().showSearch).toBe(true)

    const unsortedTitle = getEditorColumns()[1].title
    openColumnMenu()
    await user.click(screen.getByText("Sort ascending"))

    expect(getDataEditorProps().showSearch).toBe(false)
    expect(getEditorColumns()[1].title).toBe(`↑ ${unsortedTitle}`)
  })

  it("unpins a pinned column from the column menu", async () => {
    const user = userEvent.setup()
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [2000],
    })
    render(<DataFrame {...props} />)

    const freezeColumnsBeforePin = getDataEditorProps().freezeColumns as number
    openColumnMenu()
    await user.click(screen.getByText("Pin column"))
    expect(getDataEditorProps().freezeColumns).toBe(freezeColumnsBeforePin + 1)

    openColumnMenu()
    expect(screen.queryByText("Pin column")).not.toBeInTheDocument()
    await user.click(screen.getByText("Unpin column"))

    expect(
      screen.queryByTestId("stDataFrameColumnMenu")
    ).not.toBeInTheDocument()
    expect(getDataEditorProps().freezeColumns).toBe(freezeColumnsBeforePin)
  })

  it("changes the column format and remeasures the column afterwards", async () => {
    vi.useFakeTimers()
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<DataFrame {...props} />)

    openColumnMenu()
    await user.click(screen.getByRole("menuitem", { name: /Format/ }))
    await user.click(screen.getByText("Percent"))

    expect(
      screen.queryByTestId("stDataFrameColumnMenu")
    ).not.toBeInTheDocument()
    expect((getCell(1, 1) as { displayData: string }).displayData).toContain(
      "%"
    )
    // The remeasure is delayed until the new format is applied to all cells.
    expect(dataEditorRemeasureColumnsMock).not.toHaveBeenCalled()

    act(() => {
      vi.advanceTimersByTime(100)
    })
    expect(dataEditorRemeasureColumnsMock).toHaveBeenCalledExactlyOnceWith(
      CompactSelection.fromSingleSelection(1)
    )
  })

  describe("resizing", () => {
    /** Twice the theme's table border width (1px). */
    const BORDER_THRESHOLD = 2

    const renderResizableDataFrame = (
      heightConfig?: DataFrameProps["heightConfig"]
    ): { resizable: HTMLElement; handle: HTMLElement } => {
      render(<DataFrame {...props} heightConfig={heightConfig} />)
      const resizable = screen.getByTestId("stDataFrameResizable")
      const handle = resizable.querySelector<HTMLElement>(
        '[style*="se-resize"]'
      )
      if (!handle) {
        throw new Error("Resize handle not found")
      }
      return { resizable, handle }
    }

    const mockResizableSize = (
      resizable: HTMLElement,
      width: number,
      height: number
    ): void => {
      Object.defineProperty(resizable, "offsetWidth", {
        configurable: true,
        value: width,
      })
      Object.defineProperty(resizable, "offsetHeight", {
        configurable: true,
        value: height,
      })
    }

    it("switches a stretch height to pixels when a drag starts", async () => {
      const user = userEvent.setup()
      const { resizable, handle } = renderResizableDataFrame({
        useStretch: true,
      })
      expect(resizable.style.height).toBe("100%")
      mockResizableSize(resizable, 400, 180)

      await user.pointer({ keys: "[MouseLeft>]", target: handle })

      expect(resizable.style.height).toBe("180px")

      await user.pointer({ keys: "[/MouseLeft]" })
      expect(resizable.style.width).toBe("400px")
      expect(resizable.style.height).toBe("180px")
    })

    it("applies the dragged size when a drag stops", async () => {
      const user = userEvent.setup()
      const { resizable, handle } = renderResizableDataFrame()
      const initialHeight = resizable.style.height
      mockResizableSize(resizable, 350, 120)

      await user.pointer({ keys: "[MouseLeft>]", target: handle })
      // A pixel height is kept as is when the drag starts.
      expect(resizable.style.height).toBe(initialHeight)

      await user.pointer({ keys: "[/MouseLeft]" })
      expect(resizable.style.width).toBe("350px")
      expect(resizable.style.height).toBe("120px")
    })

    it("prevents the default of the mousedown that starts a drag", async () => {
      const user = userEvent.setup()
      const { resizable, handle } = renderResizableDataFrame()
      const defaultPrevented: boolean[] = []
      const recordDefaultPrevented = (event: MouseEvent): void => {
        defaultPrevented.push(event.defaultPrevented)
      }
      // A document listener runs after React's root listener.
      document.addEventListener("mousedown", recordDefaultPrevented)

      try {
        await user.pointer({ keys: "[MouseLeft>]", target: handle })
        await user.pointer({ keys: "[/MouseLeft]" })
        await user.pointer({ keys: "[MouseLeft]", target: resizable })
      } finally {
        document.removeEventListener("mousedown", recordDefaultPrevented)
      }

      expect(defaultPrevented).toEqual([true, false])
    })

    it("adds the border width when dragged to the maximum height", async () => {
      const user = userEvent.setup()
      const { resizable, handle } = renderResizableDataFrame()
      const maxHeight = Number.parseFloat(resizable.style.maxHeight)
      mockResizableSize(resizable, 350, maxHeight - BORDER_THRESHOLD)

      await user.pointer({ keys: "[MouseLeft>]", target: handle })
      await user.pointer({ keys: "[/MouseLeft]" })

      expect(resizable.style.height).toBe(`${maxHeight}px`)
    })
  })

  describe("ignoreRerun", () => {
    // WidgetStateManager sends reruns from a setTimeout(0) flush, so wait one
    // macrotask before asserting on sendRerunBackMsg.
    async function flushScheduledRerun(): Promise<void> {
      await act(async () => {
        await new Promise(resolve => {
          setTimeout(resolve, 0)
        })
      })
    }

    // on_change="ignore" writes in a microtask, after render and before the
    // next timer or click.
    async function flushIgnoreSync(): Promise<void> {
      await act(async () => {
        await Promise.resolve()
      })
    }

    async function waitForDebouncedEditSync(): Promise<void> {
      await act(async () => {
        await new Promise(resolve => {
          setTimeout(resolve, DEBOUNCE_TIME_MS)
        })
      })
      await flushScheduledRerun()
    }

    const renderIgnoreRerunDataFrame = (
      editingMode: DataframeProto.EditingMode,
      elementOverrides: {
        ignoreRerun?: boolean
        formId?: string
      } = {},
      onFormsDataChanged?: (newData: {
        formsWithPendingChanges: Set<string>
      }) => void
    ): {
      sendRerunBackMsg: ReturnType<typeof vi.fn>
      setStringValueSpy: ReturnType<typeof vi.spyOn>
      widgetMgr: WidgetStateManager
    } => {
      const sendRerunBackMsg = vi.fn()
      const formsDataChanged = vi.fn(onFormsDataChanged)
      const widgetMgr = new WidgetStateManager({
        sendRerunBackMsg,
        formsDataChanged,
      })
      const setStringValueSpy = vi.spyOn(widgetMgr, "setStringValue")

      render(
        <DataFrame
          element={DataframeProto.create({
            arrowData: { data: TEN_BY_TEN },
            editingMode,
            id: "ignore-editor",
            ...elementOverrides,
          })}
          elementHash="ignore-rerun-hash"
          disabled={false}
          widgetMgr={widgetMgr}
        />
      )

      return { sendRerunBackMsg, setStringValueSpy, widgetMgr }
    }

    const updatedCell = (): GridCell => {
      const dataEditorProps = dataEditorMockFn.mock.lastCall?.[0]
      return {
        ...dataEditorProps.getCellContent([1, 0]),
        data: 999,
        displayData: "999",
      }
    }

    const commitCellEdit = (): void => {
      const dataEditorProps = dataEditorMockFn.mock.lastCall?.[0]
      act(() => {
        dataEditorProps.onCellEdited([1, 0], updatedCell())
      })
    }

    const lastSetStringOptions = (
      setStringValueSpy: ReturnType<typeof vi.spyOn>
    ): Record<string, unknown> =>
      setStringValueSpy.mock.lastCall?.[2] as Record<string, unknown>

    async function expectIgnoredEdit(
      setStringValueSpy: ReturnType<typeof vi.spyOn>,
      sendRerunBackMsg: ReturnType<typeof vi.fn>,
      extraOptions: Record<string, unknown> = {}
    ): Promise<void> {
      await waitForDebouncedEditSync()

      expect(lastSetStringOptions(setStringValueSpy)).toEqual(
        expect.objectContaining({
          fromUser: true,
          triggerRerun: false,
          ...extraOptions,
        })
      )
      expect(sendRerunBackMsg).not.toHaveBeenCalled()
    }

    it("passes triggerRerun: false on cell edit when ignoreRerun is true", async () => {
      const { sendRerunBackMsg, setStringValueSpy } =
        renderIgnoreRerunDataFrame(DataframeProto.EditingMode.FIXED, {
          ignoreRerun: true,
        })

      commitCellEdit()
      // The write is queued on the commit, not after the 150ms debounce, so a
      // rerun in that window already includes the edit.
      await flushIgnoreSync()
      expect(setStringValueSpy).toHaveBeenCalled()
      await expectIgnoredEdit(setStringValueSpy, sendRerunBackMsg)
    })

    it("does not pass triggerRerun when ignoreRerun is false", async () => {
      const { sendRerunBackMsg, setStringValueSpy } =
        renderIgnoreRerunDataFrame(DataframeProto.EditingMode.FIXED, {
          ignoreRerun: false,
        })

      commitCellEdit()
      expect(setStringValueSpy).not.toHaveBeenCalled()
      await waitForDebouncedEditSync()

      const options = lastSetStringOptions(setStringValueSpy)
      expect(options).toEqual(expect.objectContaining({ fromUser: true }))
      expect(options).not.toHaveProperty("triggerRerun")
      expect(sendRerunBackMsg).toHaveBeenCalled()
    })

    it.each([
      {
        action: "paste",
        editingMode: DataframeProto.EditingMode.FIXED,
        commit: (): void => {
          dataEditorMockFn.mock.lastCall?.[0].onPaste([1, 0], [["999"]])
        },
      },
      {
        action: "row append",
        editingMode: DataframeProto.EditingMode.DYNAMIC,
        commit: (): void => {
          dataEditorMockFn.mock.lastCall?.[0].onRowAppended()
        },
      },
      {
        action: "row delete",
        editingMode: DataframeProto.EditingMode.DYNAMIC,
        commit: (): void => {
          dataEditorMockFn.mock.lastCall?.[0].onDelete({
            columns: CompactSelection.empty(),
            rows: CompactSelection.fromSingleSelection(0),
            current: undefined,
          })
        },
      },
      {
        action: "cell clear",
        editingMode: DataframeProto.EditingMode.FIXED,
        commit: (): void => {
          dataEditorMockFn.mock.lastCall?.[0].onDelete({
            columns: CompactSelection.empty(),
            rows: CompactSelection.empty(),
            current: {
              cell: [1, 0],
              range: { x: 1, y: 0, width: 1, height: 1 },
              rangeStack: [],
            },
          })
        },
      },
    ])(
      "passes triggerRerun: false on $action when ignoreRerun is true",
      async ({ editingMode, commit }) => {
        const { sendRerunBackMsg, setStringValueSpy } =
          renderIgnoreRerunDataFrame(editingMode, { ignoreRerun: true })

        act(() => {
          commit()
        })
        await waitForDebouncedEditSync()

        expect(lastSetStringOptions(setStringValueSpy)).toEqual(
          expect.objectContaining({
            fromUser: true,
            triggerRerun: false,
          })
        )
        expect(sendRerunBackMsg).not.toHaveBeenCalled()
      }
    )

    it("flushes an outside click without a rerun when ignoreRerun is true", async () => {
      const { sendRerunBackMsg, setStringValueSpy } =
        renderIgnoreRerunDataFrame(DataframeProto.EditingMode.FIXED, {
          ignoreRerun: true,
        })
      const dataEditorProps = dataEditorMockFn.mock.lastCall?.[0]
      const cell = updatedCell()

      act(() => {
        const pointerDownEvent = new MouseEvent("pointerdown")
        Object.defineProperty(pointerDownEvent, "target", {
          value: document.body,
        })
        expect(dataEditorProps.isOutsideClick(pointerDownEvent)).toBe(true)
        dataEditorProps.onCellEdited([1, 0], cell)
        dataEditorProps.onFinishedEditing(cell, [0, 0])
      })

      // The outside-click path writes on the commit, before the debounce.
      await flushIgnoreSync()
      expect(setStringValueSpy).toHaveBeenCalled()
      await expectIgnoredEdit(setStringValueSpy, sendRerunBackMsg)
    })

    it("includes an ignored edit in a rerun before the debounce delay", async () => {
      const { sendRerunBackMsg, widgetMgr } = renderIgnoreRerunDataFrame(
        DataframeProto.EditingMode.FIXED,
        { ignoreRerun: true }
      )

      commitCellEdit()
      act(() => {
        void widgetMgr.setTriggerValue("apply-button", {
          fromUser: true,
          formId: undefined,
          fragmentId: undefined,
        })
      })
      await flushScheduledRerun()

      expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
      const widgets = sendRerunBackMsg.mock.calls[0][0].widgets as {
        id: string
        stringValue?: string
      }[]
      const editorState = widgets.find(widget => widget.id === "ignore-editor")
      expect(editorState?.stringValue).toContain("999")
    })

    it("does not change form batching when ignoreRerun is true", async () => {
      let pendingFormIds = new Set<string>()
      const { sendRerunBackMsg, setStringValueSpy } =
        renderIgnoreRerunDataFrame(
          DataframeProto.EditingMode.FIXED,
          { formId: "testForm", ignoreRerun: true },
          newData => {
            pendingFormIds = newData.formsWithPendingChanges
          }
        )

      commitCellEdit()
      await expectIgnoredEdit(setStringValueSpy, sendRerunBackMsg, {
        formId: "testForm",
      })
      expect(pendingFormIds).toEqual(new Set(["testForm"]))
    })
  })

  describe("commit_edits in-flight disabling (disableOnEdit)", () => {
    const createScriptRunContext = (
      overrides: Partial<ScriptRunContextProps> = {}
    ): ScriptRunContextProps => ({
      scriptRunState: ScriptRunState.NOT_RUNNING,
      scriptRunId: "run-1",
      fragmentIdsThisRun: [],
      scriptRunFinishedSequence: 1,
      scriptRunFinishedId: "run-0",
      scriptRunFinishedFragmentIds: [],
      stopScript: vi.fn(),
      ...overrides,
    })

    it("disables editing immediately on edit batch submit and re-enables when matching full-script run finishes", async () => {
      const sendRerunBackMsg = vi.fn()
      const widgetMgr = new WidgetStateManager({
        sendRerunBackMsg,
        formsDataChanged: vi.fn(),
      })
      const element = DataframeProto.create({
        arrowData: { data: TEN_BY_TEN },
        editingMode: DataframeProto.EditingMode.DYNAMIC,
        id: "commit-editor-1",
        disableOnEdit: true,
      })

      const { rerender } = render(
        <ScriptRunContext.Provider value={createScriptRunContext()}>
          <DataFrame
            element={element}
            elementHash="commit-hash-1"
            disabled={false}
            widgetMgr={widgetMgr}
          />
        </ScriptRunContext.Provider>
      )

      const container = screen.getByTestId("stDataFrame")
      expect(container).not.toHaveAttribute("aria-busy")
      expect(dataEditorMockFn.mock.lastCall?.[0].onCellEdited).toBeDefined()
      expect(dataEditorMockFn.mock.lastCall?.[0].onRowAppended).toBeDefined()

      // Commit a cell edit and wait for the microtask submission.
      const propsBefore = dataEditorMockFn.mock.lastCall?.[0]
      act(() => {
        propsBefore.onCellEdited([1, 0], {
          ...propsBefore.getCellContent([1, 0]),
          data: 777,
          displayData: "777",
        })
      })

      await waitFor(() => {
        expect(container).toHaveAttribute("aria-busy", "true")
      })

      // Editing capabilities are removed even before scriptRunState changes,
      // while pending edits remain displayed and delete row markers stay
      // mounted (non-selectable) to prevent flicker and horizontal layout jump.
      const propsWhilePending = dataEditorMockFn.mock.lastCall?.[0]
      expect(propsWhilePending.onCellEdited).toBeUndefined()
      expect(propsWhilePending.onRowAppended).toBeUndefined()
      expect(propsWhilePending.onDelete).toBeUndefined()
      expect(propsWhilePending.rowMarkers).toEqual(
        expect.objectContaining({ kind: "checkbox" })
      )
      expect(propsWhilePending.rowSelect).toBe("none")
      expect(propsWhilePending.getCellContent([1, 0])).toEqual(
        expect.objectContaining({ data: 777, readonly: true })
      )
      // Add row toolbar action stays mounted with aria-disabled="true" so
      // keyboard focus is preserved while preventing activation.
      const addRowButton = screen.getByRole("button", { name: "Add row" })
      expect(addRowButton).toHaveAttribute("aria-disabled", "true")

      // Matching full-script run completes -> editor re-enables.
      rerender(
        <ScriptRunContext.Provider
          value={createScriptRunContext({
            scriptRunId: "run-2",
            scriptRunFinishedId: "run-2",
            scriptRunFinishedSequence: 2,
            scriptRunFinishedFragmentIds: [],
          })}
        >
          <DataFrame
            element={DataframeProto.create({
              arrowData: { data: TEN_BY_TEN },
              editingMode: DataframeProto.EditingMode.DYNAMIC,
              id: "commit-editor-1",
              disableOnEdit: true,
              clearEditingState: true,
            })}
            elementHash="commit-hash-2"
            disabled={false}
            widgetMgr={widgetMgr}
          />
        </ScriptRunContext.Provider>
      )

      await waitFor(() => {
        expect(container).not.toHaveAttribute("aria-busy")
      })
      expect(dataEditorMockFn.mock.lastCall?.[0].onCellEdited).toBeDefined()
      expect(dataEditorMockFn.mock.lastCall?.[0].onRowAppended).toBeDefined()
    })

    it("stays disabled on unrelated fragment completion and re-enables on matching fragment completion", async () => {
      const widgetMgr = new WidgetStateManager({
        sendRerunBackMsg: vi.fn(),
        formsDataChanged: vi.fn(),
      })
      const element = DataframeProto.create({
        arrowData: { data: TEN_BY_TEN },
        editingMode: DataframeProto.EditingMode.FIXED,
        id: "commit-frag-editor",
        disableOnEdit: true,
      })

      const { rerender } = render(
        <ScriptRunContext.Provider value={createScriptRunContext()}>
          <DataFrame
            element={element}
            elementHash="frag-hash-1"
            disabled={false}
            widgetMgr={widgetMgr}
            fragmentId="frag-owner"
          />
        </ScriptRunContext.Provider>
      )

      const container = screen.getByTestId("stDataFrame")
      const propsBefore = dataEditorMockFn.mock.lastCall?.[0]
      act(() => {
        propsBefore.onCellEdited([1, 0], {
          ...propsBefore.getCellContent([1, 0]),
          data: 555,
          displayData: "555",
        })
      })

      await waitFor(() => {
        expect(container).toHaveAttribute("aria-busy", "true")
      })

      // Unrelated fragment finishes -> stays disabled.
      rerender(
        <ScriptRunContext.Provider
          value={createScriptRunContext({
            scriptRunId: "run-2",
            scriptRunFinishedId: "run-2",
            scriptRunFinishedSequence: 2,
            scriptRunFinishedFragmentIds: ["frag-other"],
          })}
        >
          <DataFrame
            element={element}
            elementHash="frag-hash-1"
            disabled={false}
            widgetMgr={widgetMgr}
            fragmentId="frag-owner"
          />
        </ScriptRunContext.Provider>
      )
      expect(container).toHaveAttribute("aria-busy", "true")

      // Owning fragment finishes -> re-enables.
      rerender(
        <ScriptRunContext.Provider
          value={createScriptRunContext({
            scriptRunId: "run-3",
            scriptRunFinishedId: "run-3",
            scriptRunFinishedSequence: 3,
            scriptRunFinishedFragmentIds: ["frag-owner"],
          })}
        >
          <DataFrame
            element={element}
            elementHash="frag-hash-1"
            disabled={false}
            widgetMgr={widgetMgr}
            fragmentId="frag-owner"
          />
        </ScriptRunContext.Provider>
      )

      await waitFor(() => {
        expect(container).not.toHaveAttribute("aria-busy")
      })
    })

    it("does not disable editor on edit submit when disableOnEdit is false", async () => {
      const sendRerunBackMsg = vi.fn()
      const widgetMgr = new WidgetStateManager({
        sendRerunBackMsg,
        formsDataChanged: vi.fn(),
      })

      render(
        <ScriptRunContext.Provider value={createScriptRunContext()}>
          <DataFrame
            element={DataframeProto.create({
              arrowData: { data: TEN_BY_TEN },
              editingMode: DataframeProto.EditingMode.FIXED,
              id: "plain-editor",
              disableOnEdit: false,
            })}
            elementHash="plain-hash"
            disabled={false}
            widgetMgr={widgetMgr}
          />
        </ScriptRunContext.Provider>
      )

      const container = screen.getByTestId("stDataFrame")
      const propsBefore = dataEditorMockFn.mock.lastCall?.[0]
      act(() => {
        propsBefore.onCellEdited([1, 0], {
          ...propsBefore.getCellContent([1, 0]),
          data: 333,
          displayData: "333",
        })
      })

      await waitFor(() => {
        expect(sendRerunBackMsg).toHaveBeenCalled()
      })
      expect(container).not.toHaveAttribute("aria-busy")
      expect(dataEditorMockFn.mock.lastCall?.[0].onCellEdited).toBeDefined()
    })
  })
})
