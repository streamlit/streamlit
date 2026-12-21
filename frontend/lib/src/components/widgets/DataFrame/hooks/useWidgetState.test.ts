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

import { CompactSelection, GridCellKind } from "@glideapps/glide-data-grid"
import { act, renderHook } from "@testing-library/react"
import { Field, Utf8 } from "apache-arrow"

import { Dataframe as DataframeProto } from "@streamlit/protobuf"

import { TextColumn } from "~lib/components/widgets/DataFrame/columns"
import { DataFrameCellType } from "~lib/dataframes/arrowTypeUtils"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import useWidgetState from "./useWidgetState"

const createMockWidgetMgr = (): {
  getStringValue: ReturnType<typeof vi.fn>
  setStringValue: ReturnType<typeof vi.fn>
  getElementState: ReturnType<typeof vi.fn>
  setElementState: ReturnType<typeof vi.fn>
} => ({
  getStringValue: vi.fn(),
  setStringValue: vi.fn(),
  getElementState: vi.fn(),
  setElementState: vi.fn(),
})

const createMockColumn = (
  name: string,
  indexNumber: number,
  isIndex = false
): ReturnType<typeof TextColumn> =>
  TextColumn({
    arrowType: {
      type: DataFrameCellType.DATA,
      arrowField: new Field(name, new Utf8(), true),
      pandasType: {
        field_name: name,
        name: name,
        pandas_type: "unicode",
        numpy_type: "unicode",
        metadata: null,
      },
    },
    id: name,
    name: name,
    indexNumber,
    isEditable: true,
    isHidden: false,
    isIndex,
    isPinned: false,
    isStretched: false,
    title: name,
  })

describe("useWidgetState hook", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  describe("editing state management", () => {
    it("initializes editingState and numRows correctly", () => {
      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            editingMode: DataframeProto.EditingMode.FIXED,
          }),
          widgetMgr: undefined,
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: [],
        })
      )

      expect(result.current.numRows).toBe(10)
      expect(result.current.editingState.current).toBeDefined()
      expect(result.current.editingState.current.getNumRows()).toBe(10)
    })

    it("resets editingState when originalNumRows changes", () => {
      const { result, rerender } = renderHook(
        ({ originalNumRows }) =>
          useWidgetState({
            element: DataframeProto.create({
              editingMode: DataframeProto.EditingMode.FIXED,
            }),
            widgetMgr: undefined,
            fragmentId: undefined,
            originalNumRows,
            originalColumns: [],
          }),
        { initialProps: { originalNumRows: 10 } }
      )

      expect(result.current.numRows).toBe(10)

      rerender({ originalNumRows: 20 })

      expect(result.current.numRows).toBe(20)
      expect(result.current.editingState.current.getNumRows()).toBe(20)
    })

    it("updateNumRows syncs component state with editing state", () => {
      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            editingMode: DataframeProto.EditingMode.DYNAMIC,
          }),
          widgetMgr: undefined,
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: [createMockColumn("col1", 0)],
        })
      )

      expect(result.current.numRows).toBe(10)

      // Simulate adding a row directly to editing state
      act(() => {
        result.current.editingState.current.addRow(new Map())
      })

      // numRows in component should still be 10 until updateNumRows is called
      expect(result.current.numRows).toBe(10)

      // Call updateNumRows to sync
      act(() => {
        result.current.updateNumRows()
      })

      expect(result.current.numRows).toBe(11)
    })
  })

  describe("syncEditState", () => {
    it("syncs editing state to widget manager with debounce", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.DYNAMIC,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 5,
          originalColumns: columns,
        })
      )

      // Make an edit to create a difference from the empty initial state
      act(() => {
        result.current.editingState.current.addRow(new Map())
        result.current.updateNumRows()
      })

      // Call syncEditState multiple times
      act(() => {
        result.current.syncEditState()
        result.current.syncEditState()
        result.current.syncEditState()
      })

      // Should not have called setStringValue yet due to debounce
      expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()

      // Advance timers to trigger debounce
      act(() => {
        vi.advanceTimersByTime(200)
      })

      // Now it should have been called once (debounce coalesces multiple calls)
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    })

    it("does not throw if widgetMgr is undefined", () => {
      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.FIXED,
          }),
          widgetMgr: undefined,
          fragmentId: undefined,
          originalNumRows: 5,
          originalColumns: [],
        })
      )

      // Should not throw when calling syncEditState without a widgetMgr
      expect(() => {
        act(() => {
          result.current.syncEditState()
          vi.advanceTimersByTime(200)
        })
      }).not.toThrow()
    })

    it("does not update widget state if no changes", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]

      // Mock getStringValue to return the current state
      mockWidgetMgr.getStringValue.mockReturnValue(
        JSON.stringify({ edited_rows: {}, added_rows: [], deleted_rows: [] })
      )

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.FIXED,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 0,
          originalColumns: columns,
        })
      )

      act(() => {
        result.current.syncEditState()
        vi.advanceTimersByTime(200)
      })

      // Should not have called setStringValue since state hasn't changed
      expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()
    })

    it("writes an ignored edit after unmount without waiting for the debounce", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]
      const queued: Array<() => void> = []
      let captureSync = false
      const originalQueueMicrotask = globalThis.queueMicrotask.bind(globalThis)
      const queueMicrotaskSpy = vi
        .spyOn(globalThis, "queueMicrotask")
        .mockImplementation(callback => {
          if (captureSync) {
            queued.push(callback)
            return
          }
          originalQueueMicrotask(callback)
        })

      const { result, unmount } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.DYNAMIC,
            ignoreRerun: true,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 5,
          originalColumns: columns,
        })
      )

      act(() => {
        result.current.editingState.current.addRow(new Map())
        result.current.updateNumRows()
      })

      captureSync = true
      act(() => {
        result.current.syncEditState()
      })
      captureSync = false

      expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()
      unmount()
      expect(queued).toHaveLength(1)

      act(() => {
        queued[0]()
      })

      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "test-id",
        expect.any(String),
        expect.objectContaining({
          fromUser: true,
          triggerRerun: false,
        })
      )

      act(() => {
        vi.advanceTimersByTime(200)
      })
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledTimes(1)

      queueMicrotaskSpy.mockRestore()
    })
  })

  describe("createSyncSelectionState", () => {
    it("creates a function that syncs selection state", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [
        createMockColumn("index", 0, true),
        createMockColumn("col1", 1),
      ]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      // Create sync function with columns and identity getOriginalIndex
      const syncSelectionState = result.current.createSyncSelectionState(
        columns,
        (idx: number) => idx
      )

      // Call with a row selection
      const selection = {
        rows: CompactSelection.fromSingleSelection(0),
        columns: CompactSelection.empty(),
        current: undefined,
      }

      act(() => {
        syncSelectionState(selection, false)
      })

      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "test-id",
        expect.stringContaining('"rows":[0]'),
        expect.objectContaining({ fragmentId: "test-fragment" })
      )
    })

    it("handles column selection correctly", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [
        createMockColumn("col1", 0),
        createMockColumn("col2", 1),
      ]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const syncSelectionState = result.current.createSyncSelectionState(
        columns,
        (idx: number) => idx
      )

      // Call with a column selection
      const selection = {
        rows: CompactSelection.empty(),
        columns: CompactSelection.fromSingleSelection(1),
        current: undefined,
      }

      act(() => {
        syncSelectionState(selection, false)
      })

      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "test-id",
        expect.stringContaining('"columns":["col2"]'),
        expect.objectContaining({ fragmentId: "test-fragment" })
      )
    })

    it("handles cell selection when syncCellSelections is true", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [
        createMockColumn("col1", 0),
        createMockColumn("col2", 1),
      ]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const syncSelectionState = result.current.createSyncSelectionState(
        columns,
        (idx: number) => idx
      )

      // Call with a cell selection
      const selection = {
        rows: CompactSelection.empty(),
        columns: CompactSelection.empty(),
        current: {
          cell: [1, 2] as [number, number],
          range: { x: 1, y: 2, width: 1, height: 1 },
          rangeStack: [],
        },
      }

      act(() => {
        syncSelectionState(selection, true)
      })

      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "test-id",
        expect.stringContaining('"cells":[[2,"col2"]]'),
        expect.objectContaining({ fragmentId: "test-fragment" })
      )
    })

    it("does not include cell selection when syncCellSelections is false", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      // A stored row selection makes the cell-less (empty) selection a change.
      mockWidgetMgr.getStringValue.mockReturnValue(
        '{"selection":{"rows":[0],"columns":[],"cells":[]}}'
      )
      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const syncSelectionState = result.current.createSyncSelectionState(
        columns,
        (idx: number) => idx
      )

      const selection = {
        rows: CompactSelection.empty(),
        columns: CompactSelection.empty(),
        current: {
          cell: [0, 0] as [number, number],
          range: { x: 0, y: 0, width: 1, height: 1 },
          rangeStack: [],
        },
      }

      act(() => {
        syncSelectionState(selection, false)
      })

      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "test-id",
        expect.stringContaining('"cells":[]'),
        expect.objectContaining({ fragmentId: "test-fragment" })
      )
    })

    it("uses getOriginalIndex for row selection mapping", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      // Create sync function with a custom getOriginalIndex that maps 0 -> 5
      const syncSelectionState = result.current.createSyncSelectionState(
        columns,
        (idx: number) => idx + 5
      )

      const selection = {
        rows: CompactSelection.fromSingleSelection(0),
        columns: CompactSelection.empty(),
        current: undefined,
      }

      act(() => {
        syncSelectionState(selection, false)
      })

      // Should use the mapped index (5) instead of visual index (0)
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "test-id",
        expect.stringContaining('"rows":[5]'),
        expect.objectContaining({
          fragmentId: "test-fragment",
          fromUser: true,
        })
      )
    })

    describe("skips unchanged selections", () => {
      const columns = [
        createMockColumn("col1", 0),
        createMockColumn("col2", 1),
      ]

      /**
       * Renders the hook against a real WidgetStateManager holding
       * `storedSelection`. `select` syncs a row/column selection and flushes
       * any scheduled rerun.
       */
      const renderSelectionSync = (
        storedSelection?: string
      ): {
        select: (
          rows: CompactSelection,
          selectedColumns: CompactSelection
        ) => void
        setStringValueSpy: ReturnType<typeof vi.spyOn>
        sendRerunBackMsg: ReturnType<typeof vi.fn>
      } => {
        const sendRerunBackMsg = vi.fn()
        const widgetMgr = new WidgetStateManager({
          sendRerunBackMsg,
          formsDataChanged: vi.fn(),
        })
        if (storedSelection !== undefined) {
          widgetMgr.setStringValue("test-id", storedSelection, {
            formId: "",
            fragmentId: undefined,
            fromUser: false,
          })
        }
        const setStringValueSpy = vi.spyOn(widgetMgr, "setStringValue")
        const { result } = renderHook(() =>
          useWidgetState({
            element: DataframeProto.create({
              id: "test-id",
              formId: "",
              editingMode: DataframeProto.EditingMode.READ_ONLY,
            }),
            widgetMgr,
            fragmentId: undefined,
            originalNumRows: 10,
            originalColumns: columns,
          })
        )
        const syncSelectionState = result.current.createSyncSelectionState(
          columns,
          (idx: number) => idx
        )
        const select = (
          rows: CompactSelection,
          selectedColumns: CompactSelection
        ): void => {
          act(() => {
            syncSelectionState(
              { rows, columns: selectedColumns, current: undefined },
              true
            )
          })
          act(() => {
            vi.runAllTimers()
          })
        }
        return { select, setStringValueSpy, sendRerunBackMsg }
      }

      it("does not commit an empty selection when nothing is stored", () => {
        const { select, setStringValueSpy, sendRerunBackMsg } =
          renderSelectionSync()

        select(CompactSelection.empty(), CompactSelection.empty())

        expect(setStringValueSpy).not.toHaveBeenCalled()
        expect(sendRerunBackMsg).not.toHaveBeenCalled()

        // A non-empty selection still commits and reruns.
        select(
          CompactSelection.fromSingleSelection(1),
          CompactSelection.empty()
        )

        expect(setStringValueSpy).toHaveBeenCalledWith(
          "test-id",
          '{"selection":{"rows":[1],"columns":[],"cells":[]}}',
          expect.objectContaining({ fromUser: true })
        )
        expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
      })

      it("does not commit a selection equal to a backend-set one", () => {
        // Backend-set selections arrive as Python json.dumps output, whose
        // spacing differs from JSON.stringify.
        const { select, setStringValueSpy, sendRerunBackMsg } =
          renderSelectionSync(
            '{"selection": {"rows": [1], "columns": ["col2"], "cells": []}}'
          )

        select(
          CompactSelection.fromSingleSelection(1),
          CompactSelection.fromSingleSelection(1)
        )

        expect(setStringValueSpy).not.toHaveBeenCalled()
        expect(sendRerunBackMsg).not.toHaveBeenCalled()

        // Clearing the column selection is a real change.
        select(
          CompactSelection.fromSingleSelection(1),
          CompactSelection.empty()
        )

        expect(setStringValueSpy).toHaveBeenCalledWith(
          "test-id",
          '{"selection":{"rows":[1],"columns":[],"cells":[]}}',
          expect.objectContaining({ fromUser: true })
        )
        expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
      })
    })

    it("serializes row selection in stable ascending order regardless of display order", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      // Simulate a sorted grid where the display order is not the original
      // order: display 0 -> original 5, display 1 -> original 2.
      const originalByDisplay = [5, 2]
      const getOriginalIndex = (displayIdx: number): number =>
        originalByDisplay[displayIdx] ?? displayIdx
      const syncSelectionState = result.current.createSyncSelectionState(
        columns,
        getOriginalIndex
      )

      // Display rows 0 and 1 are selected (CompactSelection stores them in
      // ascending display order), which map to original indices [5, 2].
      const selection = {
        rows: CompactSelection.empty().add(0).add(1),
        columns: CompactSelection.empty(),
        current: undefined,
      }

      act(() => {
        syncSelectionState(selection, false)
      })

      // The serialized rows must be in stable ascending order ([2, 5]) rather
      // than display order ([5, 2]), so the value is independent of the sort
      // order and does not trigger a spurious rerun when only the display order
      // changes.
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "test-id",
        expect.stringContaining('"rows":[2,5]'),
        expect.objectContaining({
          fragmentId: "test-fragment",
          fromUser: true,
        })
      )
    })
  })

  describe("loadInitialSelectionState", () => {
    it("returns undefined when no selection modes are activated", () => {
      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: undefined,
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: [],
        })
      )

      const initialSelection = result.current.loadInitialSelectionState({
        columns: [],
        isRowSelectionActivated: false,
        isRequiredRowSelectionActivated: false,
        isColumnSelectionActivated: false,
        isCellSelectionActivated: false,
        isMultiCellSelectionActivated: false,
      })

      expect(initialSelection).toBeUndefined()
    })

    it("returns undefined when widgetMgr is undefined", () => {
      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: undefined,
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: [],
        })
      )

      const initialSelection = result.current.loadInitialSelectionState({
        columns: [],
        isRowSelectionActivated: true,
        isRequiredRowSelectionActivated: false,
        isColumnSelectionActivated: false,
        isCellSelectionActivated: false,
        isMultiCellSelectionActivated: false,
      })

      expect(initialSelection).toBeUndefined()
    })

    it("returns undefined when no initial value is stored", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      mockWidgetMgr.getStringValue.mockReturnValue(undefined)

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: [],
        })
      )

      const initialSelection = result.current.loadInitialSelectionState({
        columns: [],
        isRowSelectionActivated: true,
        isRequiredRowSelectionActivated: false,
        isColumnSelectionActivated: false,
        isCellSelectionActivated: false,
        isMultiCellSelectionActivated: false,
      })

      expect(initialSelection).toBeUndefined()
    })

    it.each(["null", "1", "[]", "{}", '{"selection": null}'])(
      "returns undefined for invalid stored selection shape (%s)",
      invalidSelectionState => {
        const mockWidgetMgr = createMockWidgetMgr()
        mockWidgetMgr.getStringValue.mockReturnValue(invalidSelectionState)

        const { result } = renderHook(() =>
          useWidgetState({
            element: DataframeProto.create({
              id: "test-id",
              formId: "",
              editingMode: DataframeProto.EditingMode.READ_ONLY,
            }),
            widgetMgr: mockWidgetMgr as unknown as Parameters<
              typeof useWidgetState
            >[0]["widgetMgr"],
            fragmentId: undefined,
            originalNumRows: 10,
            originalColumns: [],
          })
        )

        const initialSelection = result.current.loadInitialSelectionState({
          columns: [],
          isRowSelectionActivated: true,
          isRequiredRowSelectionActivated: false,
          isColumnSelectionActivated: false,
          isCellSelectionActivated: false,
          isMultiCellSelectionActivated: false,
        })

        expect(initialSelection).toBeUndefined()
        expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()
      }
    )

    it("loads selection default when no initial value is stored", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      mockWidgetMgr.getStringValue.mockReturnValue(undefined)
      const selectionDefault = JSON.stringify({
        selection: {
          rows: [1],
          columns: [],
          cells: [],
        },
      })
      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
            selectionDefault,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const initialSelection = result.current.loadInitialSelectionState({
        columns,
        isRowSelectionActivated: true,
        isRequiredRowSelectionActivated: false,
        isColumnSelectionActivated: false,
        isCellSelectionActivated: false,
        isMultiCellSelectionActivated: false,
      })

      expect(initialSelection).toBeDefined()
      expect(initialSelection?.rows.toArray()).toEqual([1])
      expect(initialSelection?.columns.length).toBe(0)
      expect(initialSelection?.current).toBeUndefined()
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "test-id",
        selectionDefault,
        expect.objectContaining({
          fragmentId: "test-fragment",
          fromUser: false,
        })
      )
    })

    it("prefers stored selection over selection default", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      mockWidgetMgr.getStringValue.mockReturnValue(
        JSON.stringify({
          selection: {
            rows: [0],
            columns: [],
            cells: [],
          },
        })
      )
      const selectionDefault = JSON.stringify({
        selection: {
          rows: [2],
          columns: [],
          cells: [],
        },
      })
      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
            selectionDefault,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const initialSelection = result.current.loadInitialSelectionState({
        columns,
        isRowSelectionActivated: true,
        isRequiredRowSelectionActivated: false,
        isColumnSelectionActivated: false,
        isCellSelectionActivated: false,
        isMultiCellSelectionActivated: false,
      })

      expect(initialSelection?.rows.toArray()).toEqual([0])
      expect(initialSelection?.rows.toArray()).not.toEqual([2])
      expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()
    })

    it("skips selection default when programmatic selection is set", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const selectionDefault = JSON.stringify({
        selection: {
          rows: [1],
          columns: [],
          cells: [],
        },
      })

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
            selectionDefault,
            selectionState: selectionDefault,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 10,
          originalColumns: [],
        })
      )

      const initialSelection = result.current.loadInitialSelectionState({
        columns: [],
        isRowSelectionActivated: true,
        isRequiredRowSelectionActivated: false,
        isColumnSelectionActivated: false,
        isCellSelectionActivated: false,
        isMultiCellSelectionActivated: false,
      })

      expect(initialSelection).toBeUndefined()
      expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()
    })
    it("auto-selects first row in single-row-required mode when no stored selection or default", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      mockWidgetMgr.getStringValue.mockReturnValue(undefined)
      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const initialSelection = result.current.loadInitialSelectionState({
        columns,
        isRowSelectionActivated: true,
        isRequiredRowSelectionActivated: true,
        isColumnSelectionActivated: false,
        isCellSelectionActivated: false,
        isMultiCellSelectionActivated: false,
      })

      expect(initialSelection).toBeDefined()
      expect(initialSelection?.rows.toArray()).toEqual([0])
      expect(initialSelection?.columns.length).toBe(0)
      expect(initialSelection?.current).toBeUndefined()
      // Verify the selection was synced to the widget manager
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "test-id",
        JSON.stringify({
          selection: {
            rows: [0],
            columns: [],
            cells: [],
          },
        }),
        expect.objectContaining({
          fragmentId: "test-fragment",
          fromUser: false,
        })
      )
    })

    it("loads initial row selection", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      mockWidgetMgr.getStringValue.mockReturnValue(
        JSON.stringify({
          selection: {
            rows: [0, 2],
            columns: [],
            cells: [],
          },
        })
      )

      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const initialSelection = result.current.loadInitialSelectionState({
        columns,
        isRowSelectionActivated: true,
        isRequiredRowSelectionActivated: false,
        isColumnSelectionActivated: false,
        isCellSelectionActivated: false,
        isMultiCellSelectionActivated: false,
      })

      expect(initialSelection).toBeDefined()
      expect(initialSelection?.rows.toArray()).toEqual([0, 2])
      expect(initialSelection?.columns.length).toBe(0)
      expect(initialSelection?.current).toBeUndefined()
    })

    it("loads initial column selection", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      mockWidgetMgr.getStringValue.mockReturnValue(
        JSON.stringify({
          selection: {
            rows: [],
            columns: ["col2"],
            cells: [],
          },
        })
      )

      const columns = [
        createMockColumn("col1", 0),
        createMockColumn("col2", 1),
      ]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const initialSelection = result.current.loadInitialSelectionState({
        columns,
        isRowSelectionActivated: false,
        isRequiredRowSelectionActivated: false,
        isColumnSelectionActivated: true,
        isCellSelectionActivated: false,
        isMultiCellSelectionActivated: false,
      })

      expect(initialSelection).toBeDefined()
      expect(initialSelection?.rows.length).toBe(0)
      expect(initialSelection?.columns.toArray()).toEqual([1])
    })

    it("loads initial cell selection for single cell mode", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      mockWidgetMgr.getStringValue.mockReturnValue(
        JSON.stringify({
          selection: {
            rows: [],
            columns: [],
            cells: [[2, "col1"]],
          },
        })
      )

      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const initialSelection = result.current.loadInitialSelectionState({
        columns,
        isRowSelectionActivated: false,
        isRequiredRowSelectionActivated: false,
        isColumnSelectionActivated: false,
        isCellSelectionActivated: true,
        isMultiCellSelectionActivated: false,
      })

      expect(initialSelection).toBeDefined()
      expect(initialSelection?.current?.cell).toEqual([0, 2])
      expect(initialSelection?.current?.range).toEqual({
        x: 0,
        y: 2,
        width: 1,
        height: 1,
      })
    })
  })

  describe("onFormCleared", () => {
    it("resets the editing state", () => {
      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            editingMode: DataframeProto.EditingMode.DYNAMIC,
          }),
          widgetMgr: undefined,
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: [createMockColumn("col1", 0)],
        })
      )

      // Add a row to editing state
      act(() => {
        result.current.editingState.current.addRow(new Map())
        result.current.updateNumRows()
      })

      expect(result.current.numRows).toBe(11)

      // Call onFormCleared
      act(() => {
        result.current.onFormCleared()
      })

      expect(result.current.numRows).toBe(10)
    })
  })

  describe("initial editing state loading", () => {
    it("loads initial editing state from widget manager for editing mode", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]

      // Return a state with an added row
      mockWidgetMgr.getStringValue.mockReturnValue(
        JSON.stringify({
          edited_rows: {},
          added_rows: [{ col1: "test" }],
          deleted_rows: [],
        })
      )

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.DYNAMIC,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 5,
          originalColumns: columns,
        })
      )

      // Should have loaded the added row from widget state
      expect(result.current.numRows).toBe(6)
      // Hydration counter is bumped so edit reconciliation can run against
      // the restored edits.
      expect(result.current.editStateHydrationCount).toBe(1)
    })

    it("does not load editing state for read-only mode", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]

      mockWidgetMgr.getStringValue.mockReturnValue(
        JSON.stringify({
          edited_rows: {},
          added_rows: [{ col1: "test" }],
          deleted_rows: [],
        })
      )

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 5,
          originalColumns: columns,
        })
      )

      // Should not have loaded the added row
      expect(result.current.numRows).toBe(5)
      // No hydration happened for read-only mode, so the counter stays at 0.
      expect(result.current.editStateHydrationCount).toBe(0)
    })
  })

  describe("getProgrammaticSelectionState", () => {
    it("returns undefined when no selection modes are activated", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]
      const selectionStateStr = JSON.stringify({
        selection: { rows: [0, 1], columns: [], cells: [] },
      })

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const programmaticSelection =
        result.current.getProgrammaticSelectionState({
          selectionState: selectionStateStr,
          columns,
          isRowSelectionActivated: false,
          isColumnSelectionActivated: false,
          isCellSelectionActivated: false,
          isMultiCellSelectionActivated: false,
          getOriginalIndex: (idx: number) => idx,
        })

      expect(programmaticSelection).toBeUndefined()
    })

    it("returns row selection and syncs to widget manager", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]
      const selectionStateStr = JSON.stringify({
        selection: { rows: [0, 2], columns: [], cells: [] },
      })

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: "test-fragment",
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const programmaticSelection =
        result.current.getProgrammaticSelectionState({
          selectionState: selectionStateStr,
          columns,
          isRowSelectionActivated: true,
          isColumnSelectionActivated: false,
          isCellSelectionActivated: false,
          isMultiCellSelectionActivated: false,
          getOriginalIndex: (idx: number) => idx,
        })

      expect(programmaticSelection).toBeDefined()
      expect(programmaticSelection?.rows.toArray()).toEqual([0, 2])
      expect(programmaticSelection?.columns.length).toBe(0)

      // Should have synced to widget manager
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "test-id",
        selectionStateStr,
        expect.objectContaining({
          fragmentId: "test-fragment",
          fromUser: false,
        })
      )
    })

    it("returns column selection correctly", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [
        createMockColumn("col1", 0),
        createMockColumn("col2", 1),
      ]
      const selectionStateStr = JSON.stringify({
        selection: { rows: [], columns: ["col2"], cells: [] },
      })

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const programmaticSelection =
        result.current.getProgrammaticSelectionState({
          selectionState: selectionStateStr,
          columns,
          isRowSelectionActivated: false,
          isColumnSelectionActivated: true,
          isCellSelectionActivated: false,
          isMultiCellSelectionActivated: false,
          getOriginalIndex: (idx: number) => idx,
        })

      expect(programmaticSelection).toBeDefined()
      expect(programmaticSelection?.columns.toArray()).toEqual([1])
    })

    it("returns empty selection for clearing (not undefined)", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]
      const selectionStateStr = JSON.stringify({
        selection: { rows: [], columns: [], cells: [] },
      })

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const programmaticSelection =
        result.current.getProgrammaticSelectionState({
          selectionState: selectionStateStr,
          columns,
          isRowSelectionActivated: true,
          isColumnSelectionActivated: false,
          isCellSelectionActivated: false,
          isMultiCellSelectionActivated: false,
          getOriginalIndex: (idx: number) => idx,
        })

      // Should return empty selection, not undefined, to allow clearing
      expect(programmaticSelection).toBeDefined()
      expect(programmaticSelection?.rows.length).toBe(0)
      expect(programmaticSelection?.columns.length).toBe(0)
    })

    it("ignores invalid column names", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]
      const selectionStateStr = JSON.stringify({
        selection: { rows: [], columns: ["nonexistent"], cells: [] },
      })

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const programmaticSelection =
        result.current.getProgrammaticSelectionState({
          selectionState: selectionStateStr,
          columns,
          isRowSelectionActivated: false,
          isColumnSelectionActivated: true,
          isCellSelectionActivated: false,
          isMultiCellSelectionActivated: false,
          getOriginalIndex: (idx: number) => idx,
        })

      // Invalid column should be ignored (index would be -1)
      expect(programmaticSelection).toBeDefined()
      expect(programmaticSelection?.columns.length).toBe(0)
    })

    it("handles cell selection correctly", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [
        createMockColumn("col1", 0),
        createMockColumn("col2", 1),
      ]
      const selectionStateStr = JSON.stringify({
        selection: { rows: [], columns: [], cells: [[2, "col2"]] },
      })

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const programmaticSelection =
        result.current.getProgrammaticSelectionState({
          selectionState: selectionStateStr,
          columns,
          isRowSelectionActivated: false,
          isColumnSelectionActivated: false,
          isCellSelectionActivated: true,
          isMultiCellSelectionActivated: false,
          getOriginalIndex: (idx: number) => idx,
        })

      expect(programmaticSelection).toBeDefined()
      expect(programmaticSelection?.current?.cell).toEqual([1, 2])
      expect(programmaticSelection?.current?.range).toEqual({
        x: 1,
        y: 2,
        width: 1,
        height: 1,
      })
    })

    it("does not reconstruct cell selection in multi-cell mode", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [
        createMockColumn("col1", 0),
        createMockColumn("col2", 1),
      ]
      const selectionStateStr = JSON.stringify({
        selection: { rows: [], columns: [], cells: [[2, "col2"]] },
      })

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const programmaticSelection =
        result.current.getProgrammaticSelectionState({
          selectionState: selectionStateStr,
          columns,
          isRowSelectionActivated: false,
          isColumnSelectionActivated: false,
          isCellSelectionActivated: true,
          isMultiCellSelectionActivated: true,
          getOriginalIndex: (idx: number) => idx,
        })

      // Multi-cell mode should not reconstruct individual cell selections
      // because ranges cannot be properly reconstructed from cell positions
      expect(programmaticSelection).toBeDefined()
      expect(programmaticSelection?.current).toBeUndefined()
    })

    it("maps original row indices to display indices when sorted", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]
      // Backend sends original indices [0, 2]
      const selectionStateStr = JSON.stringify({
        selection: { rows: [0, 2], columns: [], cells: [] },
      })

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 5,
          originalColumns: columns,
        })
      )

      // Simulate a sorted grid where display order is reversed:
      // display 0 -> original 4, display 1 -> original 3,
      // display 2 -> original 2, display 3 -> original 1, display 4 -> original 0
      const getOriginalIndex = (displayIdx: number): number => 4 - displayIdx

      const programmaticSelection =
        result.current.getProgrammaticSelectionState({
          selectionState: selectionStateStr,
          columns,
          isRowSelectionActivated: true,
          isColumnSelectionActivated: false,
          isCellSelectionActivated: false,
          isMultiCellSelectionActivated: false,
          getOriginalIndex,
        })

      expect(programmaticSelection).toBeDefined()
      // Original row 0 -> display row 4, original row 2 -> display row 2
      expect(programmaticSelection?.rows.toArray()).toEqual([2, 4])
      // Verify it does NOT use raw original indices [0, 2]
      expect(programmaticSelection?.rows.toArray()).not.toEqual([0, 2])
    })

    it("maps original cell row index to display index when sorted", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [
        createMockColumn("col1", 0),
        createMockColumn("col2", 1),
      ]
      const selectionStateStr = JSON.stringify({
        // Cell at original row 3, col2
        selection: { rows: [], columns: [], cells: [[3, "col2"]] },
      })

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 5,
          originalColumns: columns,
        })
      )

      // Reversed sort: display 0 -> original 4, ..., display 1 -> original 3
      const getOriginalIndex = (displayIdx: number): number => 4 - displayIdx

      const programmaticSelection =
        result.current.getProgrammaticSelectionState({
          selectionState: selectionStateStr,
          columns,
          isRowSelectionActivated: false,
          isColumnSelectionActivated: false,
          isCellSelectionActivated: true,
          isMultiCellSelectionActivated: false,
          getOriginalIndex,
        })

      expect(programmaticSelection).toBeDefined()
      // Original row 3 -> display row 1 (since 4 - 1 = 3)
      expect(programmaticSelection?.current?.cell).toEqual([1, 1])
      // Verify it does NOT use raw original row index 3
      expect(programmaticSelection?.current?.cell).not.toEqual([1, 3])
    })

    it("returns undefined for malformed JSON selectionState", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "test-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.READ_ONLY,
          }),
          widgetMgr: mockWidgetMgr as unknown as Parameters<
            typeof useWidgetState
          >[0]["widgetMgr"],
          fragmentId: undefined,
          originalNumRows: 10,
          originalColumns: columns,
        })
      )

      const programmaticSelection =
        result.current.getProgrammaticSelectionState({
          selectionState: "not-valid-json{{{",
          columns,
          isRowSelectionActivated: true,
          isColumnSelectionActivated: false,
          isCellSelectionActivated: false,
          isMultiCellSelectionActivated: false,
          getOriginalIndex: (idx: number) => idx,
        })

      // Should gracefully return undefined instead of throwing
      expect(programmaticSelection).toBeUndefined()
      // Should not persist malformed JSON to widget manager
      expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()
    })

    it.each(["null", "1", "[]", "{}", '{"selection": null}'])(
      "returns undefined for valid JSON with invalid shape (%s)",
      invalidSelectionState => {
        const mockWidgetMgr = createMockWidgetMgr()
        const columns = [createMockColumn("col1", 0)]

        const { result } = renderHook(() =>
          useWidgetState({
            element: DataframeProto.create({
              id: "test-id",
              formId: "",
              editingMode: DataframeProto.EditingMode.READ_ONLY,
            }),
            widgetMgr: mockWidgetMgr as unknown as Parameters<
              typeof useWidgetState
            >[0]["widgetMgr"],
            fragmentId: undefined,
            originalNumRows: 10,
            originalColumns: columns,
          })
        )

        const programmaticSelection =
          result.current.getProgrammaticSelectionState({
            selectionState: invalidSelectionState,
            columns,
            isRowSelectionActivated: true,
            isColumnSelectionActivated: false,
            isCellSelectionActivated: false,
            isMultiCellSelectionActivated: false,
            getOriginalIndex: (idx: number) => idx,
          })

        expect(programmaticSelection).toBeUndefined()
        expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()
      }
    )
  })

  describe("clearEditingState and onEditBatchSubmitted", () => {
    const EMPTY_STATE_JSON = JSON.stringify({
      edited_rows: {},
      added_rows: [],
      deleted_rows: [],
    })

    const createTextCell = (
      text: string
    ): {
      kind: GridCellKind.Text
      data: string
      displayData: string
      allowOverlay: boolean
    } => ({
      kind: GridCellKind.Text,
      data: text,
      displayData: text,
      allowOverlay: true,
    })

    it("resets editingState and writes empty JSON to widgetMgr when clearEditingState is true with unchanged originalNumRows", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]
      const initialElement = DataframeProto.create({
        id: "commit-id",
        formId: "",
        editingMode: DataframeProto.EditingMode.FIXED,
        clearEditingState: false,
      })

      const { result, rerender } = renderHook(
        ({ element }: { element: DataframeProto }) =>
          useWidgetState({
            element,
            widgetMgr: mockWidgetMgr as unknown as WidgetStateManager,
            fragmentId: "frag-1",
            originalNumRows: 3,
            originalColumns: columns,
          }),
        { initialProps: { element: initialElement } }
      )

      act(() => {
        result.current.editingState.current.setCell(
          0,
          0,
          createTextCell("edited")
        )
      })
      expect(result.current.editingState.current.getCell(0, 0)).toBeDefined()

      // Fresh element reference with clearEditingState=true clears synchronously during render
      // and writes empty state to widgetMgr with fromUser: false.
      const clearElement1 = DataframeProto.create({
        id: "commit-id",
        formId: "",
        editingMode: DataframeProto.EditingMode.FIXED,
        clearEditingState: true,
      })
      rerender({ element: clearElement1 })

      expect(result.current.editingState.current.getCell(0, 0)).toBeUndefined()
      expect(result.current.numRows).toBe(3)
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "commit-id",
        EMPTY_STATE_JSON,
        { formId: "", fragmentId: "frag-1", fromUser: false }
      )

      // Re-rendering with the SAME element reference does NOT wipe subsequent edits.
      mockWidgetMgr.setStringValue.mockClear()
      act(() => {
        result.current.editingState.current.setCell(
          0,
          1,
          createTextCell("next")
        )
      })
      rerender({ element: clearElement1 })
      expect(result.current.editingState.current.getCell(0, 1)).toBeDefined()
      expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()

      // Back-to-back revert with a NEW element reference clears again.
      const clearElement2 = DataframeProto.create({
        id: "commit-id",
        formId: "",
        editingMode: DataframeProto.EditingMode.FIXED,
        clearEditingState: true,
      })
      rerender({ element: clearElement2 })
      expect(result.current.editingState.current.getCell(0, 1)).toBeUndefined()
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledTimes(1)
    })

    it("cancels a pending debounced syncEditState when clearEditingState arrives", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const columns = [createMockColumn("col1", 0)]
      const initialElement = DataframeProto.create({
        id: "cancel-id",
        formId: "",
        editingMode: DataframeProto.EditingMode.FIXED,
        clearEditingState: false,
      })

      const { result, rerender } = renderHook(
        ({ element }: { element: DataframeProto }) =>
          useWidgetState({
            element,
            widgetMgr: mockWidgetMgr as unknown as WidgetStateManager,
            originalNumRows: 2,
            originalColumns: columns,
          }),
        { initialProps: { element: initialElement } }
      )

      act(() => {
        result.current.editingState.current.setCell(
          0,
          0,
          createTextCell("pending")
        )
        result.current.syncEditState()
      })

      // Before debounce fires, clearEditingState arrives.
      rerender({
        element: DataframeProto.create({
          id: "cancel-id",
          formId: "",
          editingMode: DataframeProto.EditingMode.FIXED,
          clearEditingState: true,
        }),
      })

      act(() => {
        vi.advanceTimersByTime(300)
      })

      // Only the clear write (fromUser: false) should have happened, never a user submit.
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "cancel-id",
        EMPTY_STATE_JSON,
        { formId: "", fragmentId: undefined, fromUser: false }
      )
    })

    it("skips initial hydration from widgetMgr when mounted with clearEditingState=true", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      mockWidgetMgr.getStringValue.mockReturnValue(
        JSON.stringify({
          edited_rows: { "0": { col1: "stale" } },
          added_rows: [],
          deleted_rows: [],
        })
      )
      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "remount-clear-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.FIXED,
            clearEditingState: true,
          }),
          widgetMgr: mockWidgetMgr as unknown as WidgetStateManager,
          originalNumRows: 2,
          originalColumns: columns,
        })
      )

      expect(result.current.editingState.current.getCell(0, 0)).toBeUndefined()
      expect(result.current.editStateHydrationCount).toBe(0)
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "remount-clear-id",
        EMPTY_STATE_JSON,
        { formId: "", fragmentId: undefined, fromUser: false }
      )
    })

    it("invokes onEditBatchSubmitted only when a changed edit batch is actually submitted", async () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const onEditBatchSubmitted = vi.fn()
      const columns = [createMockColumn("col1", 0)]

      const { result } = renderHook(() =>
        useWidgetState({
          element: DataframeProto.create({
            id: "submit-cb-id",
            formId: "",
            editingMode: DataframeProto.EditingMode.FIXED,
            disableOnEdit: true,
          }),
          widgetMgr: mockWidgetMgr as unknown as WidgetStateManager,
          originalNumRows: 2,
          originalColumns: columns,
          onEditBatchSubmitted,
        })
      )

      // No-op sync when editingState matches empty widgetMgr state -> does NOT call callback.
      await act(async () => {
        result.current.syncEditState()
        await Promise.resolve()
      })
      expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()
      expect(onEditBatchSubmitted).not.toHaveBeenCalled()

      // Actual edit -> flushes on the next microtask (without waiting for the
      // 150ms debounce) with a _submission_id and invokes onEditBatchSubmitted once.
      await act(async () => {
        result.current.editingState.current.setCell(
          0,
          0,
          createTextCell("changed")
        )
        result.current.syncEditState()
        await Promise.resolve()
      })
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expect(onEditBatchSubmitted).toHaveBeenCalledTimes(1)
      const submittedPayload = JSON.parse(
        mockWidgetMgr.setStringValue.mock.calls[0][1] as string
      ) as Record<string, unknown>
      expect(submittedPayload.edited_rows).toEqual({
        "0": { col1: "changed" },
      })
      expect(typeof submittedPayload._submission_id).toBe("number")

      // Calling syncEditState again with no further edits must NOT re-submit
      // even though widgetMgr holds the _submission_id field.
      mockWidgetMgr.getStringValue.mockReturnValue(
        mockWidgetMgr.setStringValue.mock.calls[0][1] as string
      )
      await act(async () => {
        result.current.syncEditState()
        await Promise.resolve()
      })
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledTimes(1)
      expect(onEditBatchSubmitted).toHaveBeenCalledTimes(1)
    })

    it("preserves local incomplete draft rows when clearEditingState clears a committed batch", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      const requiredCol = {
        ...createMockColumn("required_col", 0),
        isRequired: true,
        isEditable: true,
      }
      const optionalCol = {
        ...createMockColumn("optional_col", 1),
        isRequired: false,
        isEditable: true,
      }
      const columns = [requiredCol, optionalCol]

      const initialElement = DataframeProto.create({
        id: "draft-clear-id",
        formId: "",
        editingMode: DataframeProto.EditingMode.DYNAMIC,
        clearEditingState: false,
      })

      const { result, rerender } = renderHook(
        ({
          element,
          originalNumRows,
          originalColumns: cols,
          isDisabledDuringCommit,
        }: {
          element: DataframeProto
          originalNumRows: number
          originalColumns: typeof columns
          isDisabledDuringCommit: boolean
        }) =>
          useWidgetState({
            element,
            widgetMgr: mockWidgetMgr as unknown as WidgetStateManager,
            originalNumRows,
            originalColumns: cols,
            isDisabledDuringCommit,
          }),
        {
          initialProps: {
            element: initialElement,
            originalNumRows: 2,
            originalColumns: columns,
            isDisabledDuringCommit: false,
          },
        }
      )

      // Add an incomplete local draft row (required_col missing, optional_col filled)
      // alongside an edit to an existing row.
      const draftRow = new Map([
        [0, requiredCol.getCell(null)],
        [1, optionalCol.getCell("draft note")],
      ])
      act(() => {
        result.current.editingState.current.addRow(draftRow)
        result.current.editingState.current.setCell(
          1,
          0,
          createTextCell("committed edit")
        )
        result.current.updateNumRows()
      })
      expect(result.current.numRows).toBe(3)

      // Backend commits the existing-row edit while isDisabledDuringCommit is
      // STILL true (every column in originalColumns has isEditable: false),
      // and even changes originalNumRows from 2 to 3.
      const lockedColumns = columns.map(col => ({ ...col, isEditable: false }))
      rerender({
        element: DataframeProto.create({
          id: "draft-clear-id",
          formId: "",
          editingMode: DataframeProto.EditingMode.DYNAMIC,
          clearEditingState: true,
        }),
        originalNumRows: 3,
        originalColumns: lockedColumns,
        isDisabledDuringCommit: true,
      })

      // Existing-row edit is cleared, while the incomplete draft row is preserved
      // at the bottom of the new baseline (row index 3 -> 4 total rows).
      expect(result.current.editingState.current.getCell(1, 0)).toBeUndefined()
      expect(result.current.numRows).toBe(4)
      expect(result.current.editingState.current.getCell(1, 3)).toEqual(
        optionalCol.getCell("draft note")
      )
    })

    it("ignores a late repeat clearEditingState whose clearedSubmissionId belongs to an older batch", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      // WidgetStateManager currently holds newer batch B (_submission_id: 2).
      mockWidgetMgr.getStringValue.mockReturnValue(
        JSON.stringify({
          edited_rows: { "0": { col1: "batch_B" } },
          added_rows: [],
          deleted_rows: [],
          _submission_id: 2,
        })
      )
      const columns = [createMockColumn("col1", 0)]
      const initialElement = DataframeProto.create({
        id: "stale-clear-id",
        formId: "",
        editingMode: DataframeProto.EditingMode.FIXED,
        clearEditingState: false,
      })

      const { result, rerender } = renderHook(
        ({
          element,
          originalNumRows,
        }: {
          element: DataframeProto
          originalNumRows: number
        }) =>
          useWidgetState({
            element,
            widgetMgr: mockWidgetMgr as unknown as WidgetStateManager,
            originalNumRows,
            originalColumns: columns,
          }),
        { initialProps: { element: initialElement, originalNumRows: 2 } }
      )

      act(() => {
        result.current.editingState.current.setCell(
          0,
          0,
          createTextCell("batch_B")
        )
      })

      // A late repeat clear for older batch A (clearedSubmissionId: "1") arrives
      // even with a changed originalNumRows (2 -> 3).
      rerender({
        element: DataframeProto.create({
          id: "stale-clear-id",
          formId: "",
          editingMode: DataframeProto.EditingMode.FIXED,
          clearEditingState: true,
          clearedSubmissionId: "1",
        }),
        originalNumRows: 3,
      })

      // Batch B must NOT be wiped locally or in WidgetStateManager, and
      // EditingState must rebase to the 3 new source rows so row 3 is visible.
      expect(result.current.numRows).toBe(3)
      expect(result.current.editingState.current.getCell(0, 0)).toEqual(
        columns[0].getCell("batch_B")
      )
      expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()

      // When batch B's own clear (clearedSubmissionId: "2") arrives, it clears.
      rerender({
        element: DataframeProto.create({
          id: "stale-clear-id",
          formId: "",
          editingMode: DataframeProto.EditingMode.FIXED,
          clearEditingState: true,
          clearedSubmissionId: "2",
        }),
        originalNumRows: 3,
      })
      expect(result.current.editingState.current.getCell(0, 0)).toBeUndefined()
      expect(mockWidgetMgr.setStringValue).toHaveBeenCalledWith(
        "stale-clear-id",
        EMPTY_STATE_JSON,
        { formId: "", fragmentId: undefined, fromUser: false }
      )
    })

    it("hydrates newer batch B on remount when stale clearEditingState belongs to older batch A", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      mockWidgetMgr.getStringValue.mockReturnValue(
        JSON.stringify({
          edited_rows: { "0": { col1: "batch_B" } },
          added_rows: [],
          deleted_rows: [],
          _submission_id: 2,
        })
      )
      const columns = [createMockColumn("col1", 0)]
      const element = DataframeProto.create({
        id: "remount-stale-clear-id",
        formId: "",
        editingMode: DataframeProto.EditingMode.FIXED,
        clearEditingState: true,
        clearedSubmissionId: "1",
      })

      const { result } = renderHook(() =>
        useWidgetState({
          element,
          widgetMgr: mockWidgetMgr as unknown as WidgetStateManager,
          originalNumRows: 2,
          originalColumns: columns,
        })
      )

      expect(result.current.editingState.current.getCell(0, 0)).toEqual(
        columns[0].getCell("batch_B")
      )
      expect(result.current.editStateHydrationCount).toBe(1)
    })

    it("does not duplicate incomplete draft rows when rebasing a stale clear while locked", () => {
      const mockWidgetMgr = createMockWidgetMgr()
      mockWidgetMgr.getStringValue.mockReturnValue(
        JSON.stringify({
          edited_rows: { "0": { note: "batch_B" } },
          added_rows: [],
          deleted_rows: [],
          _submission_id: 2,
        })
      )
      const unlockedRequiredCol = {
        ...createMockColumn("req", 0),
        isRequired: true,
      }
      const unlockedOptionalCol = createMockColumn("note", 1)
      const unlockedColumns = [unlockedRequiredCol, unlockedOptionalCol]

      const lockedColumns = [
        { ...unlockedRequiredCol, isEditable: false },
        { ...unlockedOptionalCol, isEditable: false },
      ]

      const initialElement = DataframeProto.create({
        id: "stale-clear-draft-id",
        formId: "",
        editingMode: DataframeProto.EditingMode.DYNAMIC,
        clearEditingState: false,
      })

      const { result, rerender } = renderHook(
        ({
          element,
          originalNumRows,
          originalColumns,
          isDisabled,
          isDisabledDuringCommit,
        }: {
          element: DataframeProto
          originalNumRows: number
          originalColumns: typeof unlockedColumns
          isDisabled: boolean
          isDisabledDuringCommit: boolean
        }) =>
          useWidgetState({
            element,
            widgetMgr: mockWidgetMgr as unknown as WidgetStateManager,
            originalNumRows,
            originalColumns,
            isDisabled,
            isDisabledDuringCommit,
          }),
        {
          initialProps: {
            element: initialElement,
            originalNumRows: 2,
            originalColumns: unlockedColumns,
            isDisabled: false,
            isDisabledDuringCommit: false,
          },
        }
      )

      // Add a completed cell edit for batch B AND one incomplete draft row
      // (explicitly holding null in required column 0 so isIncompleteAddedRow is true).
      act(() => {
        result.current.editingState.current.setCell(
          1,
          0,
          createTextCell("batch_B")
        )
        result.current.editingState.current.addRow(
          new Map<number, ReturnType<typeof unlockedRequiredCol.getCell>>([
            [0, unlockedRequiredCol.getCell(null)],
            [1, unlockedOptionalCol.getCell("draft")],
          ])
        )
        result.current.updateNumRows()
      })
      expect(result.current.numRows).toBe(3)
      expect(
        result.current.editingState.current.getIncompleteAddedRows(
          unlockedColumns
        )
      ).toHaveLength(1)

      // Simulate an app-wide disconnect disable (isDisabled=true, isDisabledDuringCommit=false)
      // so unlockedColumnsRef must NOT be overwritten with lockedColumns.
      rerender({
        element: initialElement,
        originalNumRows: 2,
        originalColumns: lockedColumns,
        isDisabled: true,
        isDisabledDuringCommit: false,
      })

      // While locked for batch B (all originalColumns have isEditable: false),
      // a late repeat clear for batch A arrives with a new source row count (3).
      rerender({
        element: DataframeProto.create({
          id: "stale-clear-draft-id",
          formId: "",
          editingMode: DataframeProto.EditingMode.DYNAMIC,
          clearEditingState: true,
          clearedSubmissionId: "1",
        }),
        originalNumRows: 3,
        originalColumns: lockedColumns,
        isDisabled: true,
        isDisabledDuringCommit: true,
      })

      // 3 source rows + 1 incomplete draft row = 4 rows (draft NOT duplicated!).
      expect(result.current.numRows).toBe(4)
      expect(result.current.editingState.current.getCell(1, 0)).toEqual(
        unlockedOptionalCol.getCell("batch_B")
      )
      expect(result.current.editingState.current.getCell(1, 3)).toEqual(
        unlockedOptionalCol.getCell("draft")
      )
      expect(mockWidgetMgr.setStringValue).not.toHaveBeenCalled()
    })

    it("echoes _last_cleared_submission_id on the next commit_edits submission after applying a tokenized clear", async () => {
      const widgetMgr = new WidgetStateManager({
        sendRerunBackMsg: vi.fn(),
        formsDataChanged: vi.fn(),
      })
      const editableColumns = [createMockColumn("col1", 0)]
      const initialElement = DataframeProto.create({
        id: "ack-token-editor",
        formId: "",
        editingMode: DataframeProto.EditingMode.FIXED,
        disableOnEdit: true,
      })

      const { result, rerender } = renderHook(
        ({ element }: { element: DataframeProto }) =>
          useWidgetState({
            element,
            widgetMgr,
            originalNumRows: 2,
            originalColumns: editableColumns,
          }),
        { initialProps: { element: initialElement } }
      )

      // Submit batch 1 (disableOnEdit syncs via microtask).
      await act(async () => {
        result.current.editingState.current.setCell(
          0,
          0,
          createTextCell("first")
        )
        result.current.syncEditState()
        await Promise.resolve()
      })
      const firstPayload = JSON.parse(
        widgetMgr.getStringValue({ id: "ack-token-editor", formId: "" }) ??
          "{}"
      ) as Record<string, unknown>
      const firstSubmissionId = String(firstPayload._submission_id)
      expect(firstSubmissionId).not.toBe("undefined")
      expect(firstPayload._last_cleared_submission_id).toBeUndefined()

      // Backend sends matching clearEditingState delta with clearedSubmissionId.
      rerender({
        element: DataframeProto.create({
          id: "ack-token-editor",
          formId: "",
          editingMode: DataframeProto.EditingMode.FIXED,
          disableOnEdit: true,
          clearEditingState: true,
          clearedSubmissionId: firstSubmissionId,
        }),
      })

      // Submit batch 2 -> must echo _last_cleared_submission_id matching batch 1.
      await act(async () => {
        result.current.editingState.current.setCell(
          0,
          1,
          createTextCell("second")
        )
        result.current.syncEditState()
        await Promise.resolve()
      })
      const secondPayload = JSON.parse(
        widgetMgr.getStringValue({ id: "ack-token-editor", formId: "" }) ??
          "{}"
      ) as Record<string, unknown>
      expect(secondPayload._last_cleared_submission_id).toBe(firstSubmissionId)
    })
  })
})
