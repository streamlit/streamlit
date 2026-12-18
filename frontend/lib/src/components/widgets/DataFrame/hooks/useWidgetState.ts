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
  type MutableRefObject,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react"

import {
  CompactSelection,
  type GridSelection,
} from "@glideapps/glide-data-grid"
import { isEqual } from "lodash-es"

import { Dataframe as DataframeProto } from "@streamlit/protobuf"
import { isNullOrEmptyString } from "@streamlit/utils"

import type { BaseColumn } from "~lib/components/widgets/DataFrame/columns"
import { useDebouncedCallback } from "~lib/hooks/useDebouncedCallback"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

import EditingState, { getColumnName } from "./EditingState"

// Debounce time for triggering a widget state update
// This prevents rapid updates to the widget state.
export const DEBOUNCE_TIME_MS = 150

const EMPTY_EDITING_STATE_JSON = new EditingState(0).toJson([])
const LAST_CLEARED_SUBMISSION_ID_KEY = "lastClearedSubmissionId"

/**
 * Monotonic client-side token attached to `commit_edits` submissions so the
 * backend can distinguish a stale queued snapshot (e.g. a `run_every` timer
 * firing during a slow commit) from a genuinely repeated user edit.
 */
let nextEditSubmissionId = 0

function getSubmissionId(
  widgetStateJson: string | undefined
): string | undefined {
  if (
    isNullOrEmptyString(widgetStateJson) ||
    !widgetStateJson.includes('"_submission_id"')
  ) {
    return undefined
  }
  try {
    const parsed = JSON.parse(widgetStateJson) as Record<string, unknown>
    const subId = parsed._submission_id
    return typeof subId === "string" || typeof subId === "number"
      ? String(subId)
      : undefined
  } catch {
    return undefined
  }
}

/**
 * Returns true if an element's `clearEditingState` applies to the currently
 * stored batch (either un-tokenized or matching the stored `_submission_id`).
 * Only inspects `WidgetStateManager` when a tokenized clear is present.
 */
function doesClearMatchCurrentBatch(
  element: DataframeProto,
  widgetMgr: WidgetStateManager | undefined
): boolean {
  const clearedSubmissionId = element.clearedSubmissionId ?? ""
  if (!widgetMgr || isNullOrEmptyString(clearedSubmissionId)) {
    return true
  }
  const currentStoredSubmissionId = getSubmissionId(
    widgetMgr.getStringValue({ id: element.id, formId: element.formId })
  )
  return (
    currentStoredSubmissionId === undefined ||
    currentStoredSubmissionId === clearedSubmissionId
  )
}

function stripTransportMetadata(
  widgetStateJson: string | undefined
): string | undefined {
  if (
    isNullOrEmptyString(widgetStateJson) ||
    (!widgetStateJson.includes('"_submission_id"') &&
      !widgetStateJson.includes('"_last_cleared_submission_id"'))
  ) {
    return widgetStateJson
  }
  try {
    const parsed = JSON.parse(widgetStateJson) as Record<string, unknown>
    delete parsed._submission_id
    delete parsed._last_cleared_submission_id
    return JSON.stringify(parsed)
  } catch {
    return widgetStateJson
  }
}

/**
 * Selection JSON persisted on the widget. The arrays are optional because a
 * payload can omit them. {@link DataframeState} requires every array.
 */
interface ParsedSelectionState {
  selection: {
    rows?: number[]
    columns?: string[]
    cells?: ReadonlyArray<readonly [number, string]>
  }
}

/**
 * Validate that a parsed JSON value has the minimum shape
 * required to represent dataframe selections.
 */
function isSelectionState(value: unknown): value is ParsedSelectionState {
  if (typeof value !== "object" || value === null) {
    return false
  }

  const selection = (value as { selection?: unknown }).selection
  return typeof selection === "object" && selection !== null
}

/**
 * Parses a JSON selection state string into a GridSelection object.
 * Shared by loadInitialSelectionState and getProgrammaticSelectionState.
 *
 * When returnEmptySelection is true, returns an empty GridSelection instead
 * of undefined when no items are selected (used for programmatic clearing).
 * originalToDisplayIndex maps backend row indices to display indices when
 * the grid is sorted.
 */
function parseSelectionStateToGridSelection(
  selectionStateJson: string,
  columns: BaseColumn[],
  isCellSelectionActivated: boolean,
  isMultiCellSelectionActivated: boolean,
  returnEmptySelection: boolean,
  originalToDisplayIndex?: (originalIdx: number) => number | undefined
): GridSelection | undefined {
  let selectionState: unknown
  try {
    selectionState = JSON.parse(selectionStateJson)
  } catch {
    return undefined
  }

  if (!isSelectionState(selectionState)) {
    return undefined
  }

  const columnNames = columns.map(column => getColumnName(column))

  let rowSelection = CompactSelection.empty()
  let columnSelection = CompactSelection.empty()
  let cellSelection: [number, number] | undefined = undefined

  selectionState.selection.rows?.forEach(row => {
    const displayRow = originalToDisplayIndex
      ? originalToDisplayIndex(row)
      : row
    if (displayRow !== undefined) {
      rowSelection = rowSelection.add(displayRow)
    }
  })

  selectionState.selection.columns?.forEach(column => {
    const idx = columnNames.indexOf(column)
    if (idx >= 0) {
      columnSelection = columnSelection.add(idx)
    }
  })

  // Reconstruct cell selection for single-cell mode only.
  // Multi-cell ranges cannot be properly reconstructed from individual cell positions
  // because they require rectangular range information.
  if (isCellSelectionActivated && !isMultiCellSelectionActivated) {
    const [rowIdx, columnName] = selectionState.selection.cells?.[0] ?? []
    if (rowIdx !== undefined && columnName !== undefined) {
      const displayRow = originalToDisplayIndex
        ? originalToDisplayIndex(rowIdx)
        : rowIdx
      const columnIdx = columnNames.indexOf(columnName)
      if (displayRow !== undefined && columnIdx >= 0) {
        cellSelection = [columnIdx, displayRow]
      }
    }
  }

  if (
    returnEmptySelection ||
    rowSelection.length > 0 ||
    columnSelection.length > 0 ||
    cellSelection !== undefined
  ) {
    return {
      rows: rowSelection,
      columns: columnSelection,
      current: cellSelection
        ? {
            cell: cellSelection,
            range: {
              x: cellSelection[0],
              y: cellSelection[1],
              // eslint-disable-next-line streamlit-custom/no-hardcoded-theme-values
              width: 1,
              // eslint-disable-next-line streamlit-custom/no-hardcoded-theme-values
              height: 1,
            },
            rangeStack: [],
          }
        : undefined,
    }
  }

  return undefined
}

// This is the state that is sent to the backend for selections
// This needs to be the same structure that is also defined
// in the Python code.
type CellPosition = readonly [row: number, column: string]

interface DataframeState {
  selection: {
    rows: number[]
    // We use column names instead of indices to make
    // it easier to use and unify with how data editor edits
    // are stored.
    columns: string[]
    cells: CellPosition[]
  }
}

const EMPTY_SELECTION_STATE: DataframeState = {
  selection: { rows: [], columns: [], cells: [] },
}

interface UseWidgetStateParams {
  element: DataframeProto
  widgetMgr: WidgetStateManager | undefined
  fragmentId?: string
  originalNumRows: number
  originalColumns: BaseColumn[]
  /** True when the grid is currently disabled (including commit lock or app-wide disconnect). */
  isDisabled?: boolean
  /** True only while a transient commit_edits lock is active (independent of explicit disabled). */
  isDisabledDuringCommit?: boolean
  /** Invoked when a changed edit batch is submitted to WidgetStateManager. */
  onEditBatchSubmitted?: () => void
}

interface UseWidgetStateReturn {
  // The editing state reference
  editingState: MutableRefObject<EditingState>
  // The current number of rows (including additions/deletions)
  numRows: number
  // Counter that increments once pending edits have been restored from the
  // widget manager on initial mount. Consumers can watch this to reconcile the
  // restored edits (e.g. clear edits that already match the current source).
  editStateHydrationCount: number
  // Callback to reset the editing state
  resetEditingState: () => void
  // Callback to update numRows from editing state
  updateNumRows: () => void
  // Debounced callback to sync editing state with widget manager
  syncEditState: () => void
  // Immediately syncs a pending edit and cancels its debounce timeout
  flushEditState: () => void
  // Creates a sync selection state callback for the given columns and getOriginalIndex
  // This needs to be called after useColumnSort since it needs the sorted columns and getOriginalIndex
  createSyncSelectionState: (
    columns: BaseColumn[],
    getOriginalIndex: (row: number) => number
  ) => (newSelection: GridSelection, syncCellSelections: boolean) => void
  // Callback for form clear handling
  onFormCleared: () => void
  // Loads initial selection state from widget manager
  // Returns the initial selection if found, undefined otherwise
  loadInitialSelectionState: (params: {
    columns: BaseColumn[]
    isRowSelectionActivated: boolean
    isRequiredRowSelectionActivated: boolean
    isColumnSelectionActivated: boolean
    isCellSelectionActivated: boolean
    isMultiCellSelectionActivated: boolean
  }) => GridSelection | undefined
  // Gets the programmatic selection state from a selection state JSON string.
  // Returns the GridSelection and syncs to widget manager if present.
  getProgrammaticSelectionState: (params: {
    selectionState: string
    columns: BaseColumn[]
    isRowSelectionActivated: boolean
    isColumnSelectionActivated: boolean
    isCellSelectionActivated: boolean
    isMultiCellSelectionActivated: boolean
    getOriginalIndex: (displayIdx: number) => number
  }) => GridSelection | undefined
}

/**
 * Custom hook that handles widget state management for the DataFrame component.
 * This includes:
 * - Managing the EditingState (edits, added rows, deleted rows)
 * - Syncing editing state with the widget manager
 * - Syncing selection state with the widget manager
 * - Loading initial state from the widget manager
 * - Handling form clear events
 *
 * @param params - The parameters for the hook
 * @returns The widget state management utilities
 */
function useWidgetState({
  element,
  widgetMgr,
  fragmentId,
  originalNumRows,
  originalColumns,
  isDisabled,
  isDisabledDuringCommit = false,
  onEditBatchSubmitted,
}: UseWidgetStateParams): UseWidgetStateReturn {
  const { READ_ONLY } = DataframeProto.EditingMode
  const isGridDisabled = isDisabled ?? isDisabledDuringCommit

  // EditingState management
  const editingStateRef = useRef<EditingState>(
    new EditingState(originalNumRows)
  )
  const [numRows, setNumRows] = useState(editingStateRef.current.getNumRows())

  // Bumped after the initial hydration of edits from the widget manager so
  // edit reconciliation can run against the restored edits (which may already
  // match the current source data).
  const [editStateHydrationCount, setEditStateHydrationCount] = useState(0)

  /**
   * Tracks the last element reference whose one-shot clear ran during render so
   * re-renders with the same element do not wipe subsequent edits. Reset to
   * null as soon as a normal delta replaces it so large Arrow payloads are not
   * retained across reruns.
   */
  const [lastClearedElement, setLastClearedElement] =
    useState<DataframeProto | null>(() =>
      element.clearEditingState ? element : null
    )
  /**
   * Tracks the last element reference whose clear effect wrote empty state to
   * `WidgetStateManager`, separate from render-time `lastClearedElement` so
   * StrictMode double-renders still run the effect once per clear delta.
   */
  const processedClearEffectRef = useRef<DataframeProto | null>(null)
  const lastClearedSubmissionIdRef = useRef<string | undefined>(
    widgetMgr && !isNullOrEmptyString(element.id)
      ? widgetMgr.getElementState<string>(
          element.id,
          LAST_CLEARED_SUBMISSION_ID_KEY
        )
      : undefined
  )
  const [prevOriginalNumRows, setPrevOriginalNumRows] =
    useState(originalNumRows)

  // Remember column editability from the last enabled render. When
  // clearEditingState arrives while the grid is temporarily disabled (either
  // during an in-flight commit or across an app-wide disconnect disable, which
  // marks every column in originalColumns non-editable), draft-row detection
  // uses these unlocked columns instead.
  const unlockedColumnsRef = useRef(originalColumns)
  useEffect(() => {
    if (!isGridDisabled) {
      unlockedColumnsRef.current = originalColumns
    }
  }, [isGridDisabled, originalColumns])

  // Apply one-shot backend edit clearing synchronously during render so stale
  // pending edits do not flash or get reconciled onto committed data. Preserve
  // local incomplete draft rows (which EditingState.toJson omits from the
  // submitted batch) so committing another edit does not discard them.
  if (element.clearEditingState && lastClearedElement !== element) {
    setLastClearedElement(element)
    const rowCountChanged = prevOriginalNumRows !== originalNumRows
    if (rowCountChanged) {
      setPrevOriginalNumRows(originalNumRows)
    }
    const columnsForDraftCheck = isGridDisabled
      ? unlockedColumnsRef.current
      : originalColumns
    if (doesClearMatchCurrentBatch(element, widgetMgr)) {
      if (!isNullOrEmptyString(element.clearedSubmissionId)) {
        lastClearedSubmissionIdRef.current = element.clearedSubmissionId
      }
      const incompleteDraftRows =
        editingStateRef.current.getIncompleteAddedRows(columnsForDraftCheck)
      const nextEditingState = new EditingState(originalNumRows)
      incompleteDraftRows.forEach(row => nextEditingState.addRow(row))
      editingStateRef.current = nextEditingState
      setNumRows(nextEditingState.getNumRows())
    } else if (rowCountChanged) {
      // Rebase EditingState to the new baseline row count while preserving the
      // newer unacknowledged batch and any local incomplete draft rows. Use
      // columnsForDraftCheck so incomplete drafts are omitted from toJson while
      // locked (when originalColumns are all non-editable) and not duplicated.
      const preservedJson = editingStateRef.current.toJson(
        columnsForDraftCheck
      )
      const incompleteDraftRows =
        editingStateRef.current.getIncompleteAddedRows(columnsForDraftCheck)
      const rebasedState = new EditingState(originalNumRows)
      rebasedState.fromJson(preservedJson, columnsForDraftCheck)
      incompleteDraftRows.forEach(row => rebasedState.addRow(row))
      editingStateRef.current = rebasedState
      setNumRows(rebasedState.getNumRows())
    }
  } else {
    if (!element.clearEditingState && lastClearedElement !== null) {
      setLastClearedElement(null)
    }
    // Reset editing state when originalNumRows changes on a normal render.
    if (prevOriginalNumRows !== originalNumRows) {
      setPrevOriginalNumRows(originalNumRows)
      editingStateRef.current = new EditingState(originalNumRows)
      setNumRows(editingStateRef.current.getNumRows())
    }
  }

  /**
   * Resets the editing state to a fresh state
   */
  const resetEditingState = useCallback(() => {
    editingStateRef.current = new EditingState(originalNumRows)
    setNumRows(editingStateRef.current.getNumRows())
  }, [originalNumRows])

  /**
   * Updates numRows from the editing state.
   * This is required to keep the component state in sync with the editing state.
   * Uses functional update form to avoid stale closure issues while keeping the callback stable.
   */
  const updateNumRows = useCallback(() => {
    setNumRows(currentNumRows => {
      const newNumRows = editingStateRef.current.getNumRows()
      return currentNumRows !== newNumRows ? newNumRows : currentNumRows
    })
  }, [])

  /**
   * Load initial editing state from widget manager on first render.
   * This is required in the case that other elements are inserted before this widget.
   * In this case, it can happen that the dataframe component is unmounted and thereby loses
   * its state. Once the same element is rendered again, we try to reconstruct the state
   * from the widget manager values.
   */
  useEffect(
    () => {
      if (
        element.editingMode === READ_ONLY ||
        !widgetMgr ||
        (element.clearEditingState &&
          doesClearMatchCurrentBatch(element, widgetMgr))
      ) {
        // We don't need to load the initial widget state for read-only
        // dataframes, or when the backend cleared the current batch on this
        // render (e.g. a remount caused by commit_edits inserting elements).
        return
      }

      const initialWidgetValue = widgetMgr.getStringValue({
        id: element.id,
        formId: element.formId,
      })

      if (isNullOrEmptyString(initialWidgetValue)) {
        // No initial widget value was saved in the widget manager.
        // No need to reconstruct something.
        return
      }

      editingStateRef.current.fromJson(initialWidgetValue, originalColumns)
      setNumRows(editingStateRef.current.getNumRows())
      // Signal that edits were restored so reconciliation can clear any
      // restored edits that already match the current source data.
      setEditStateHydrationCount(count => count + 1)
    },
    // We only want to run this effect once during the initial component load
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  )

  /**
   * Writes the current editing state to `WidgetStateManager` if it changed.
   * `syncEditState` debounces this by default, or flushes in a microtask for
   * `on_change="ignore"` and `disableOnEdit` (`commit_edits`).
   */
  const innerSyncEditState = useCallback(() => {
    if (!widgetMgr || isDisabledDuringCommit) {
      return
    }

    const currentEditingState = editingStateRef.current.toJson(originalColumns)
    const rawWidgetState = widgetMgr.getStringValue({
      id: element.id,
      formId: element.formId,
    })

    // Compare canonical editing state (without internal transport tokens)
    // and treat an unset widget value as empty.
    const currentWidgetState =
      stripTransportMetadata(rawWidgetState) ?? EMPTY_EDITING_STATE_JSON

    // Only update if there is actually a difference between editing and widget state
    if (currentEditingState !== currentWidgetState) {
      const lastClearedSubmissionId =
        lastClearedSubmissionIdRef.current ??
        (!isNullOrEmptyString(element.id)
          ? widgetMgr.getElementState<string>(
              element.id,
              LAST_CLEARED_SUBMISSION_ID_KEY
            )
          : undefined)
      const valueToStore =
        element.disableOnEdit &&
        currentEditingState !== EMPTY_EDITING_STATE_JSON
          ? JSON.stringify({
              ...(JSON.parse(currentEditingState) as Record<string, unknown>),
              _submission_id: ++nextEditSubmissionId,
              ...(!isNullOrEmptyString(lastClearedSubmissionId)
                ? { _last_cleared_submission_id: lastClearedSubmissionId }
                : {}),
            })
          : currentEditingState
      widgetMgr.setStringValue(element.id, valueToStore, {
        formId: element.formId,
        fragmentId,
        fromUser: true,
        // on_change="ignore" buffers the value without scheduling a rerun.
        // WidgetStateManager ignores triggerRerun inside forms (the form owns
        // commit timing).
        ...(element.ignoreRerun ? { triggerRerun: false } : {}),
      })
      onEditBatchSubmitted?.()
    }
  }, [
    originalColumns,
    element.id,
    element.formId,
    element.ignoreRerun,
    element.disableOnEdit,
    widgetMgr,
    fragmentId,
    isDisabledDuringCommit,
    onEditBatchSubmitted,
  ])

  const {
    debouncedCallback: debouncedSyncEditState,
    flush: flushEditState,
    cancel: cancelSyncEditState,
  } = useDebouncedCallback(innerSyncEditState, DEBOUNCE_TIME_MS)

  // Synchronize WidgetStateManager when the backend signals a one-shot edit
  // clear, and cancel any pending debounced edit sync.
  useEffect(() => {
    if (!element.clearEditingState) {
      processedClearEffectRef.current = null
      return
    }
    if (processedClearEffectRef.current === element) {
      return
    }

    processedClearEffectRef.current = element

    if (!doesClearMatchCurrentBatch(element, widgetMgr)) {
      // Ignore a late repeat clear for an older batch when a newer edit
      // batch is already stored in WidgetStateManager.
      return
    }

    cancelSyncEditState()

    if (widgetMgr) {
      if (
        !isNullOrEmptyString(element.id) &&
        !isNullOrEmptyString(element.clearedSubmissionId)
      ) {
        lastClearedSubmissionIdRef.current = element.clearedSubmissionId
        widgetMgr.setElementState(
          element.id,
          LAST_CLEARED_SUBMISSION_ID_KEY,
          element.clearedSubmissionId
        )
      }
      widgetMgr.setStringValue(element.id, EMPTY_EDITING_STATE_JSON, {
        formId: element.formId,
        fragmentId,
        fromUser: false,
      })
    }
  }, [element, widgetMgr, fragmentId, cancelSyncEditState])

  const innerSyncEditStateRef = useRef(innerSyncEditState)
  // Assigned during render (not in an effect) so a microtask queued by
  // render-time edit reconciliation uses this render's columns and id.
  innerSyncEditStateRef.current = innerSyncEditState
  const microtaskSyncScheduledRef = useRef(false)

  /**
   * Writes the editing state to the widget manager.
   *
   * - Default mode: debounced, to coalesce reruns.
   * - `on_change="ignore"` or `disableOnEdit` (`commit_edits`): written in a
   *   microtask. One microtask still coalesces a multi-row paste, while
   *   engaging the commit lock before the user can open an adjacent cell
   *   overlay during the debounce window.
   */
  const syncEditState = useCallback(() => {
    if (isDisabledDuringCommit) {
      return
    }
    if (element.ignoreRerun || element.disableOnEdit) {
      cancelSyncEditState()
      if (microtaskSyncScheduledRef.current) {
        return
      }
      microtaskSyncScheduledRef.current = true
      queueMicrotask(() => {
        microtaskSyncScheduledRef.current = false
        // Not cancelled on unmount. This microtask runs before passive-effect
        // cleanup, and a same-turn remount hydrates the edit from this write.
        innerSyncEditStateRef.current()
      })
      return
    }
    debouncedSyncEditState()
  }, [
    isDisabledDuringCommit,
    element.ignoreRerun,
    element.disableOnEdit,
    cancelSyncEditState,
    debouncedSyncEditState,
  ])

  /**
   * Creates a function to sync selection state with the widget manager.
   * This needs to be called after useColumnSort to get the sorted columns and getOriginalIndex.
   *
   * @param columns - The sorted columns from useColumnSort
   * @param getOriginalIndex - Function to get the original row index (from useColumnSort)
   * @returns A function that syncs selection state with the widget manager
   */
  const createSyncSelectionState = useCallback(
    (
      columns: BaseColumn[],
      getOriginalIndex: (row: number) => number
    ): ((
      newSelection: GridSelection,
      syncCellSelections: boolean
    ) => void) => {
      return (newSelection: GridSelection, syncCellSelections: boolean) => {
        if (!widgetMgr) {
          return
        }

        const selectionState: DataframeState = {
          selection: {
            rows: [] as number[],
            columns: [] as string[],
            cells: [] as CellPosition[],
          },
        }

        selectionState.selection.rows = newSelection.rows
          .toArray()
          .map(row => getOriginalIndex(row))
          // Report row indices in a stable ascending order so the serialized
          // selection is independent of the current sort/display order. This
          // keeps the widget value unchanged when only the display order
          // changes (e.g. after sorting), avoiding spurious reruns / on_select
          // callbacks.
          .toSorted((a, b) => a - b)
        selectionState.selection.columns = newSelection.columns
          .toArray()
          .map(columnIdx => getColumnName(columns[columnIdx]))

        // Parse cell selections into our widget state structure.
        // A single selected cell is a 1×1 range.
        if (syncCellSelections && newSelection.current) {
          const { range } = newSelection.current
          for (let r = range.y; r < range.y + range.height; r++) {
            for (let c = range.x; c < range.x + range.width; c++) {
              if (!columns[c].isIndex) {
                selectionState.selection.cells.push([
                  getOriginalIndex(r),
                  getColumnName(columns[c]),
                ])
              }
            }
          }
        }

        const newWidgetState = JSON.stringify(selectionState)
        const currentWidgetState = widgetMgr.getStringValue({
          id: element.id,
          formId: element.formId,
        })
        // Fall back to comparing parsed values: backend-set selections are
        // serialized by Python's json.dumps, whose spacing differs from
        // JSON.stringify. No stored state means nothing is selected.
        const isUnchanged =
          currentWidgetState === newWidgetState ||
          isEqual(
            isNullOrEmptyString(currentWidgetState)
              ? EMPTY_SELECTION_STATE
              : (JSON.parse(currentWidgetState) as DataframeState),
            selectionState
          )

        // Only update if there is actually a difference to the previous selection state
        if (!isUnchanged) {
          widgetMgr.setStringValue(element.id, newWidgetState, {
            formId: element.formId,
            fragmentId,
            fromUser: true,
          })
        }
      }
    },
    [element.id, element.formId, widgetMgr, fragmentId]
  )

  /**
   * Loads initial selection state from the widget manager during component
   * initialization. Returns the restored GridSelection, or undefined.
   */
  const loadInitialSelectionState = useCallback(
    ({
      columns,
      isRowSelectionActivated,
      isRequiredRowSelectionActivated,
      isColumnSelectionActivated,
      isCellSelectionActivated,
      isMultiCellSelectionActivated,
    }: {
      columns: BaseColumn[]
      isRowSelectionActivated: boolean
      isRequiredRowSelectionActivated: boolean
      isColumnSelectionActivated: boolean
      isCellSelectionActivated: boolean
      isMultiCellSelectionActivated: boolean
    }): GridSelection | undefined => {
      // Skip if programmatic selection is set; the dedicated effect handles it
      if (!isNullOrEmptyString(element.selectionState)) {
        return undefined
      }

      if (
        (!isRowSelectionActivated &&
          !isColumnSelectionActivated &&
          !isCellSelectionActivated) ||
        !widgetMgr
      ) {
        return undefined
      }

      const initialWidgetValue = widgetMgr.getStringValue({
        id: element.id,
        formId: element.formId,
      })

      if (!isNullOrEmptyString(initialWidgetValue)) {
        return parseSelectionStateToGridSelection(
          initialWidgetValue,
          columns,
          isCellSelectionActivated,
          isMultiCellSelectionActivated,
          false // Don't return empty selection for initial load
        )
      }

      if (!isNullOrEmptyString(element.selectionDefault)) {
        const defaultSelection = parseSelectionStateToGridSelection(
          element.selectionDefault,
          columns,
          isCellSelectionActivated,
          isMultiCellSelectionActivated,
          true // Return empty selection to allow explicit defaults
        )

        if (defaultSelection !== undefined) {
          widgetMgr.setStringValue(element.id, element.selectionDefault, {
            formId: element.formId,
            fragmentId,
            fromUser: false,
          })
        }

        return defaultSelection
      }

      // In single-row-required mode, auto-select the first row if there's
      // no stored selection and no explicit default.
      if (isRequiredRowSelectionActivated && originalNumRows > 0) {
        const defaultRequiredSelection: GridSelection = {
          rows: CompactSelection.empty().add(0),
          columns: CompactSelection.empty(),
          current: undefined,
        }

        // Sync this default selection to the widget manager
        const selectionState = JSON.stringify({
          selection: {
            rows: [0],
            columns: [],
            cells: [],
          },
        })
        widgetMgr.setStringValue(element.id, selectionState, {
          formId: element.formId,
          fragmentId,
          fromUser: false,
        })

        return defaultRequiredSelection
      }

      return undefined
    },
    [
      widgetMgr,
      element.id,
      element.formId,
      element.selectionState,
      element.selectionDefault,
      fragmentId,
      originalNumRows,
    ]
  )

  /**
   * Callback for when the form is cleared.
   * Resets the editing state.
   */
  const onFormCleared = useCallback(() => {
    resetEditingState()
  }, [resetEditingState])

  /**
   * Parses element.selectionState into a GridSelection and syncs it to the
   * widget manager. Used when the user sets selection via st.session_state.
   */
  const getProgrammaticSelectionState = useCallback(
    ({
      selectionState,
      columns,
      isRowSelectionActivated,
      isColumnSelectionActivated,
      isCellSelectionActivated,
      isMultiCellSelectionActivated,
      getOriginalIndex,
    }: {
      selectionState: string
      columns: BaseColumn[]
      isRowSelectionActivated: boolean
      isColumnSelectionActivated: boolean
      isCellSelectionActivated: boolean
      isMultiCellSelectionActivated: boolean
      getOriginalIndex: (displayIdx: number) => number
    }): GridSelection | undefined => {
      if (!widgetMgr) {
        return undefined
      }

      if (
        !isRowSelectionActivated &&
        !isColumnSelectionActivated &&
        !isCellSelectionActivated
      ) {
        return undefined
      }

      // Build reverse mapping: original → display row index (they differ
      // when the grid is sorted).
      const originalToDisplay = new Map<number, number>()
      for (let i = 0; i < originalNumRows; i++) {
        originalToDisplay.set(getOriginalIndex(i), i)
      }
      const originalToDisplayIndex = (
        originalIdx: number
      ): number | undefined => originalToDisplay.get(originalIdx)

      const selection = parseSelectionStateToGridSelection(
        selectionState,
        columns,
        isCellSelectionActivated,
        isMultiCellSelectionActivated,
        true, // Return empty selection to allow programmatic clearing
        originalToDisplayIndex
      )

      // Only sync to widget manager if the selection state could be parsed.
      // This avoids overwriting a previously valid persisted selection with
      // malformed JSON.
      if (selection !== undefined) {
        widgetMgr.setStringValue(element.id, selectionState, {
          formId: element.formId,
          fragmentId,
          fromUser: false,
        })
      }

      return selection
    },
    [element.id, element.formId, widgetMgr, fragmentId, originalNumRows]
  )

  return {
    editingState: editingStateRef,
    numRows,
    editStateHydrationCount,
    resetEditingState,
    updateNumRows,
    syncEditState,
    flushEditState,
    createSyncSelectionState,
    onFormCleared,
    loadInitialSelectionState,
    getProgrammaticSelectionState,
  }
}

export default useWidgetState
