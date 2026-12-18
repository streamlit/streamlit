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
  memo,
  type ReactElement,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react"

import {
  Add,
  Close,
  Delete,
  FileDownload,
  Search,
  Visibility,
} from "@emotion-icons/material-outlined"
import {
  CompactSelection,
  type DataEditorRef,
  DataEditor as GlideDataEditor,
  type GridCell,
  type GridColumn,
  type GridMouseEventArgs,
  type GridSelection,
  type Item,
  type Rectangle,
} from "@glideapps/glide-data-grid"
import { Resizable } from "re-resizable"
import { createPortal, flushSync } from "react-dom"

import {
  Dataframe as DataframeProto,
  type streamlit,
} from "@streamlit/protobuf"
import { isNullOrEmptyString } from "@streamlit/utils"

import { BackendOperationContext } from "~lib/components/core/BackendOperationContext"
import {
  FlexContext,
  hasStretchHeightFallback,
} from "~lib/components/core/Layout/FlexContext"
import { LibConfigContext } from "~lib/components/core/LibConfigContext"
import { DATAFRAME_PORTAL_ID } from "~lib/components/core/Portal/constants"
import { ElementFullscreenContext } from "~lib/components/shared/ElementFullscreen/ElementFullscreenContext"
import withFullScreenWrapper from "~lib/components/shared/FullScreenWrapper/withFullScreenWrapper"
import Toolbar, { ToolbarAction } from "~lib/components/shared/Toolbar/Toolbar"
import { useFormClearHelper } from "~lib/components/widgets/Form/FormClearHelper"
import { Quiver } from "~lib/dataframes/Quiver"
import { useCalculatedDimensions } from "~lib/hooks/useCalculatedDimensions"
import { useDebouncedCallback } from "~lib/hooks/useDebouncedCallback"
import { useRequiredContext } from "~lib/hooks/useRequiredContext"
import { useScrollbarGutterSize } from "~lib/hooks/useScrollbarGutterSize"
import { useSubmittedRunScope } from "~lib/hooks/useSubmittedRunScope"
import useTimeout from "~lib/hooks/useTimeout"
import { convertRemToPx } from "~lib/theme/utils"
import {
  isNullOrUndefined,
  isValidFormId,
  notNullOrUndefined,
} from "~lib/util/utils"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

import {
  type BaseColumn,
  getTextCell,
  ImageCellEditor,
  toGlideColumn,
} from "./columns"
import { isServerSortableColumn } from "./hooks/sortUtils"
import useButtonColumnInteractions from "./hooks/useButtonColumnInteractions"
import useColumnFormatting from "./hooks/useColumnFormatting"
import useColumnLoader from "./hooks/useColumnLoader"
import useColumnPinning from "./hooks/useColumnPinning"
import useColumnReordering from "./hooks/useColumnReordering"
import useColumnSizer from "./hooks/useColumnSizer"
import useColumnSort from "./hooks/useColumnSort"
import useColumnVisibility from "./hooks/useColumnVisibility"
import useCustomEditors from "./hooks/useCustomEditors"
import useCustomRenderer from "./hooks/useCustomRenderer"
import useCustomTheme from "./hooks/useCustomTheme"
import useDataEditor from "./hooks/useDataEditor"
import useDataExporter from "./hooks/useDataExporter"
import useDataFrameCapabilities from "./hooks/useDataFrameCapabilities"
import useDataLoader from "./hooks/useDataLoader"
import useEditReconciliation from "./hooks/useEditReconciliation"
import useLazyDataLoader from "./hooks/useLazyDataLoader"
import useRowHover from "./hooks/useRowHover"
import useSelectionHandler from "./hooks/useSelectionHandler"
import useTableSizer from "./hooks/useTableSizer"
import useTooltips from "./hooks/useTooltips"
import useWidgetState, { DEBOUNCE_TIME_MS } from "./hooks/useWidgetState"
import ButtonActionMenu from "./menus/ButtonActionMenu"
import ColumnMenu from "./menus/ColumnMenu"
import ColumnVisibilityMenu from "./menus/ColumnVisibilityMenu"
import { DATAFRAME_PRINT_SLOT_CLASS } from "./printClassNames"
import {
  clearDataFramePrintSlot,
  fillDataFramePrintSlot,
  isHiddenFromPrint,
  visibleRowsFromRegion,
} from "./printDataFrame"
import { StyledResizableContainer } from "./styled-components"
import Tooltip from "./Tooltip"

import "@glideapps/glide-data-grid/dist/index.css"
import "@glideapps/glide-data-grid-cells/dist/index.css"

// Fallback size for the scrollbar gutter size in rem.
// If the scrollbar gutter size is 0, it means that we the system is using
// overlay scrollbars that don't take any space. In this case, we assume
// a scrollbar size of ~8px to prevent clicks on the scrollbar to be applied
// in the data grid.
const SCROLLBAR_FALLBACK_SIZE_REM = "0.5rem"

/**
 * True when `target` is inside the toolbar that belongs to `container`.
 * A beside toolbar is portaled outside the container, so `contains()` cannot
 * see it. The container's in-tree toolbar anchor and the toolbar's buttons
 * share a `data-st-toolbar-id`, which this matches. Other elements' toolbars
 * have different ids.
 */
function isInOwnToolbar(
  container: Element,
  target: EventTarget | null
): boolean {
  if (!(target instanceof Element)) {
    return false
  }
  const ownToolbarId = container
    .querySelector("[data-st-toolbar-id]")
    ?.getAttribute("data-st-toolbar-id")
  return (
    notNullOrUndefined(ownToolbarId) &&
    target.closest(`[data-st-toolbar-id="${CSS.escape(ownToolbarId)}"]`) !==
      null
  )
}

export interface DataFrameProps {
  element: DataframeProto
  elementHash?: string
  /**
   * Optional pre-constructed Quiver data. If provided, this is used directly
   * instead of constructing from element.arrowData. This is primarily used by
   * ReadOnlyGrid which already has a Quiver instance.
   */
  data?: Quiver
  disabled: boolean
  widgetMgr: WidgetStateManager | undefined
  disableFullscreenMode?: boolean
  fragmentId?: string
  // Custom toolbar actions (as React nodes) to display in the grid toolbar.
  customToolbarActions?: React.ReactNode[]
  widthConfig?: streamlit.WidthConfig.$Properties | null
  heightConfig?: streamlit.HeightConfig.$Properties | null
}

interface DataFrameInnerProps extends DataFrameProps {
  /** Whether an edit batch from this commit_edits editor has a run in flight. */
  isCommitRunPending: boolean
  /** Marks a commit_edits run as submitted in the owning run scope. */
  markCommitRunSubmitted?: () => void
}

/**
 * The main component used by dataframe & data_editor to render an editable table.
 *
 * @param element - The element's proto message
 * @param data - Optional pre-constructed Quiver data (for ReadOnlyGrid use case)
 * @param disabled - Whether the widget is disabled
 * @param widgetMgr - The widget manager
 */
function DataFrameInner({
  element,
  elementHash,
  data: dataProp,
  disabled,
  widgetMgr,
  disableFullscreenMode,
  fragmentId,
  customToolbarActions,
  widthConfig,
  heightConfig,
  isCommitRunPending,
  markCommitRunSubmitted,
}: Readonly<DataFrameInnerProps>): ReactElement {
  // Lazy mode metadata. When present, rows are loaded on demand in chunks from
  // the backend instead of being delivered eagerly in `arrowData`.
  const lazyData = element.lazyData ?? null
  const isLazy = lazyData !== null
  const hasButtonColumnInteractions =
    Object.keys(element.buttonClickWidgets).length > 0

  const { backendOperationClient } = useContext(BackendOperationContext)

  // Use provided Quiver data, the lazy initial chunk, or the eager arrowData.
  // For lazy dataframes the initial chunk carries the schema plus the first
  // visible rows. The elementHash serves as the primary memoization key to
  // avoid unnecessary re-parsing when the payload hasn't changed.
  const data = useMemo(() => {
    if (dataProp !== undefined) {
      return dataProp
    }
    if (lazyData !== null) {
      if (!lazyData.initialChunk) {
        throw new Error("Lazy dataframe is missing its initial chunk")
      }
      return new Quiver(lazyData.initialChunk)
    }
    if (!element.arrowData) {
      throw new Error("DataFrame element is missing arrowData")
    }
    return new Quiver(element.arrowData)
    // elementHash is intentionally included as a stability anchor for memoization
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataProp, elementHash, element.arrowData, lazyData?.initialChunk])

  const {
    expanded: isFullScreen,
    expand,
    collapse,
    width: containerWidth,
    height: fullScreenHeight,
  } = useRequiredContext(ElementFullscreenContext)

  const flexContext = useRequiredContext(FlexContext)
  const { isInHorizontalLayout, isInRoot } = flexContext

  const resizableRef = useRef<Resizable>(null)
  const dataEditorRef = useRef<DataEditorRef>(null)
  const printSlotRef = useRef<HTMLDivElement>(null)
  // Rows currently painted in the grid viewport. Printing builds an HTML
  // table of this range so the page can split instead of leaving a blank
  // strip behind a non-fragmenting canvas.
  const visibleRegionRef = useRef<Rectangle | null>(null)
  // Stores original data row indices that need remapping after a sort operation.
  // Used to preserve row selections (single-row, multi-row, and
  // single-row-required modes) when columns are sorted on the frontend.
  const pendingRowSelectionRemapRef = useRef<{
    originalRowIndices: number[]
    columns: CompactSelection
    current: GridSelection["current"]
  } | null>(null)
  const scrollbarGutterSize = useScrollbarGutterSize()

  const {
    height: measuredContainerHeight,
    elementRef: resizableContainerRef,
  } = useCalculatedDimensions()

  const gridTheme = useCustomTheme()

  const { getRowThemeOverride, onItemHovered: handleRowHover } =
    useRowHover(gridTheme)

  // Default to false, if no libConfig, e.g. for tests
  const { enforceDownloadInNewTab = false, disableDataExport = false } =
    useContext(LibConfigContext)

  const [isFocused, setIsFocused] = useState<boolean>(true)
  const [showSearch, setShowSearch] = useState(false)
  const [hasVerticalScroll, setHasVerticalScroll] = useState<boolean>(false)
  const [hasHorizontalScroll, setHasHorizontalScroll] =
    useState<boolean>(false)
  const [showMenu, setShowMenu] = useState<{
    // The index number of the column that the menu is shown for:
    columnIdx: number
    // The bounds of the column header:
    headerBounds: Rectangle
  }>()
  const [showColumnVisibilityMenu, setShowColumnVisibilityMenu] =
    useState(false)

  const handleToggleColumnVisibilityMenu = useCallback(
    (): void => setShowColumnVisibilityMenu(show => !show),
    []
  )

  const handleCloseColumnVisibilityMenu = useCallback(
    () => setShowColumnVisibilityMenu(false),
    []
  )

  // Old Arrow proto messages omit editingMode, even though the generated type
  // marks it as required.
  const editingMode =
    // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition -- legacy messages omit editingMode
    element.editingMode ?? DataframeProto.EditingMode.READ_ONLY

  // Number of rows of the table minus 1 for the header row. For lazy
  // dataframes the total row count comes from the lazy metadata, not from the
  // (partial) initial chunk.
  const dataDimensions = data.dimensions
  const lazyRowCount =
    typeof lazyData?.rowCount === "number"
      ? lazyData.rowCount
      : (lazyData?.rowCount?.toNumber() ?? 0)
  const originalNumRows = isLazy
    ? Math.max(0, lazyRowCount)
    : Math.max(0, dataDimensions.numDataRows)

  const isDisabledDuringCommit =
    !disabled && element.disableOnEdit && isCommitRunPending
  const effectiveDisabled = disabled || isDisabledDuringCommit
  const onEditBatchSubmitted =
    element.disableOnEdit &&
    !element.ignoreRerun &&
    !isValidFormId(element.formId)
      ? markCommitRunSubmitted
      : undefined

  // Centralized capability layer that determines which features are enabled
  const {
    canSort,
    canSearch,
    canExportCsv,
    canShowColumnStatistics,
    canEdit,
    canAddRows,
    canDeleteRows,
    isEmptyTable,
    isLargeTable,
    isTouchDevice,
    canResizeColumns,
    supportsFillHandle,
    supportsRectangleSelection,
  } = useDataFrameCapabilities({
    editingMode,
    disabled: effectiveDisabled,
    numDataRows: originalNumRows,
    numDataColumns: dataDimensions.numDataColumns,
    isLazy,
    lazySortable: lazyData?.sortable ?? false,
    hasButtonColumnInteractions,
    disableDataExport,
  })

  // Keep the delete row-marker column mounted during transient commit_edits
  // locks (with rowSelect="none") so the grid width does not jump on every edit.
  const showDeleteRowMarkers =
    canDeleteRows ||
    (isDisabledDuringCommit &&
      !isEmptyTable &&
      (editingMode === DataframeProto.EditingMode.DYNAMIC ||
        editingMode === DataframeProto.EditingMode.DELETE_ONLY))

  // Keep the Add row toolbar action mounted (with aria-disabled) during
  // transient commit_edits locks so keyboard focus is preserved when
  // activating Add row submits a complete row.
  const showAddRowAction =
    canAddRows ||
    (isDisabledDuringCommit &&
      dataDimensions.numDataColumns > 0 &&
      (editingMode === DataframeProto.EditingMode.DYNAMIC ||
        editingMode === DataframeProto.EditingMode.ADD_ONLY))

  const [columnOrder, setColumnOrder] = useState(element.columnOrder)

  // Update the column order if the element.columnOrder value changes
  // e.g. if the user has applied changes to the column order in the code.
  useEffect(() => {
    setColumnOrder(element.columnOrder)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [element.columnOrder.join(",")])

  const {
    columns: originalColumns,
    allColumns,
    setColumnConfigMapping,
  } = useColumnLoader(
    element,
    data,
    effectiveDisabled,
    columnOrder,
    widthConfig
  )

  // Widget state management hook - handles editing state, syncing with widget manager,
  // and form clear handling
  const {
    editingState,
    numRows,
    editStateHydrationCount,
    updateNumRows,
    syncEditState,
    flushEditState,
    createSyncSelectionState,
    onFormCleared: handleFormCleared,
    loadInitialSelectionState,
    getProgrammaticSelectionState,
  } = useWidgetState({
    element,
    widgetMgr,
    fragmentId,
    originalNumRows,
    originalColumns,
    isDisabled: effectiveDisabled,
    isDisabledDuringCommit,
    onEditBatchSubmitted,
  })

  const flushEditStateOnFinishedEditingRef = useRef(false)
  const handleOutsideClick = useCallback(
    (event: MouseEvent | TouchEvent): boolean => {
      const target = event.target
      flushEditStateOnFinishedEditingRef.current =
        target instanceof Node &&
        resizableContainerRef.current !== null &&
        !resizableContainerRef.current.contains(target)

      // Glide calls onFinishedEditing synchronously for an outside click. Clear
      // the flag after the current event so other ways of closing the editor
      // keep the normal debounce behavior.
      queueMicrotask(() => {
        flushEditStateOnFinishedEditingRef.current = false
      })
      // Always return true to keep glide's default containment check. This
      // callback is used only for its side effect of arming the flush flag, not
      // to change whether the click is treated as outside the editor.
      return true
    },
    [resizableContainerRef]
  )

  const handleFinishedEditing = useCallback(
    (_newValue: GridCell | undefined, [moveX, moveY]: Item): void => {
      // Keyboard completions (Enter/Tab) report non-zero movement and do not
      // arm the flag. This guard ensures we flush only for the outside-click
      // path.
      const shouldFlush =
        flushEditStateOnFinishedEditingRef.current &&
        moveX === 0 &&
        moveY === 0
      flushEditStateOnFinishedEditingRef.current = false

      if (shouldFlush) {
        flushEditState()
      }
    },
    [flushEditState]
  )

  const { getCellContent: getOriginalCellContent } = useDataLoader(
    data,
    originalColumns,
    numRows,
    editingState,
    isDisabledDuringCommit
  )

  // A single sort hook handles both modes: client-side (eager) sorting and
  // server-side (lazy) sort state. In server mode it never runs Glide's
  // client-side sorter over the lazy rows and exposes `serverSortState` for the
  // lazy loader.
  const {
    columns,
    sortColumn,
    getOriginalIndex,
    serverSortState,
    getCellContent: eagerGetCellContent,
  } = useColumnSort({
    mode: isLazy ? "server" : "client",
    numRows: originalNumRows,
    columns: originalColumns,
    getCellContent: getOriginalCellContent,
  })

  const { getCellContent: getLazyCellContent, onVisibleRegionChanged } =
    useLazyDataLoader({
      initialChunk: data,
      columns: originalColumns,
      numRows: originalNumRows,
      sourceId: lazyData?.sourceId ?? "",
      pageSize: lazyData?.pageSize ?? 1,
      sortState: serverSortState,
      backendOperationClient,
    })

  // In lazy mode, cells come from the chunked loader; otherwise from the
  // client-sorted eager getter.
  const getCellContent = isLazy ? getLazyCellContent : eagerGetCellContent

  // Whether a specific column can be sorted in the current mode. Eager sorting
  // is client-side and works for any column (incl. the index). Lazy sorting is
  // server-side and keys on the backend Arrow field name, so columns without
  // one (e.g. the index column) or with an unorderable nested type (list/struct)
  // cannot be sorted — we hide the sort affordance for them instead of issuing a
  // chunk request the backend would fail.
  const isColumnSortable = (column: BaseColumn | undefined): boolean =>
    canSort &&
    column !== undefined &&
    (!isLazy || isServerSortableColumn(column))

  const {
    buttonActionMenu,
    clearButtonActionMenu,
    handleMenuSelectAction,
    onCellClicked,
  } = useButtonColumnInteractions({
    element,
    widgetMgr,
    fragmentId,
    columns,
    getCellContent,
    getOriginalIndex,
    theme: gridTheme.glideTheme,
    disabled: effectiveDisabled,
  })

  // Ref to access the latest getOriginalIndex in deferred callbacks.
  const getOriginalIndexRef = useRef(getOriginalIndex)
  getOriginalIndexRef.current = getOriginalIndex

  // Last applied programmatic selectionState JSON. Reset when the one-shot
  // field is absent so a later identical payload can apply.
  const processedSelectionStateRef = useRef<string | null>(null)

  // Create the sync selection state callback using the sorted columns and getOriginalIndex.
  // This is done here because it needs the output from useColumnSort.
  const innerSyncSelectionState = useMemo(
    () => createSyncSelectionState(columns, getOriginalIndex),
    [createSyncSelectionState, columns, getOriginalIndex]
  )

  // Use a debounce to prevent rapid updates to the widget state.
  const {
    debouncedCallback: syncSelectionState,
    cancel: cancelSelectionSync,
  } = useDebouncedCallback(innerSyncSelectionState, DEBOUNCE_TIME_MS)

  const {
    gridSelection,
    isRowSelectionActivated,
    isMultiRowSelectionActivated,
    isColumnSelectionActivated,
    isMultiColumnSelectionActivated,
    isCellSelectionActivated,
    isMultiCellSelectionActivated,
    isRowSelected,
    isColumnSelected,
    isCellSelected,
    isRequiredRowSelectionActivated,
    clearSelection,
    processSelectionChange,
  } = useSelectionHandler(
    element,
    isEmptyTable,
    effectiveDisabled,
    columns,
    syncSelectionState
  )

  useEffect(() => {
    if (isCellSelectionActivated) {
      // We don't clear anything if cell selection is activated.
      return
    }
    // Clear cell selections if fullscreen mode changes
    // but keep row & column selections.
    // In the past we saw some weird side-effects, so we decided to clean
    // it when entering fullscreen-mode. If we decide to change this, we have
    // to play around and get to the bottom of it.
    clearSelection(true, true)
    // Only run this on changes to the fullscreen mode:
    // eslint-disable-next-line react-hooks/exhaustive-deps -- TODO: Update to match React best practices
  }, [isFullScreen])

  // This callback is used to refresh the rendering of specified cells
  const refreshCells = useCallback(
    (
      cells: {
        cell: Item
      }[]
    ) => {
      dataEditorRef.current?.updateCells(cells)
    },
    []
  )

  /**
   * On the first rendering, try to load initial selection state
   * from the widget state if it exists. This is required in the
   * case that other elements are inserted before this widget.
   *
   * This effect needs to run after the fullscreen effect that
   * clears cell selections, since both modify the same state object.
   */
  useEffect(
    () => {
      const initialSelection = loadInitialSelectionState({
        columns,
        isRowSelectionActivated,
        isRequiredRowSelectionActivated,
        isColumnSelectionActivated,
        isCellSelectionActivated,
        isMultiCellSelectionActivated,
      })

      if (initialSelection) {
        processSelectionChange(initialSelection, { shouldSync: false })
      }
    },
    // We only want to run this effect once during the initial component load
    // so we disable the eslint rule.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- TODO: Update to match React best practices
    []
  )

  /**
   * Remap row selections after sort so that they keep pointing at the same
   * underlying data rows (single-row, multi-row, and single-row-required modes).
   * Scheduled via useTimeout to run after React applies the sort state.
   */
  const performRowSelectionRemap = useCallback(() => {
    if (pendingRowSelectionRemapRef.current === null) {
      return
    }

    const { originalRowIndices, columns, current } =
      pendingRowSelectionRemapRef.current
    pendingRowSelectionRemapRef.current = null

    const currentGetOriginalIndex = getOriginalIndexRef.current

    // Build a Set for O(1) lookup instead of O(n²) nested loops
    const targetOriginalIndices = new Set(originalRowIndices)
    let newRows = CompactSelection.empty()
    // Track matches with a local counter to avoid repeatedly walking
    // CompactSelection's internal ranges via `.length` on every match.
    let foundCount = 0

    for (let displayIdx = 0; displayIdx < originalNumRows; displayIdx++) {
      const origIdx = currentGetOriginalIndex(displayIdx)
      if (targetOriginalIndices.has(origIdx)) {
        newRows = newRows.add(displayIdx)
        foundCount += 1
        // Early exit when all targets found
        if (foundCount === targetOriginalIndices.size) {
          break
        }
      }
    }

    if (foundCount > 0) {
      const newSelection: GridSelection = {
        columns,
        rows: newRows,
        current,
      }
      // Re-sync the preserved selection so the backend keeps the correct
      // original row indices. We force the sync (`forceSync: true`) because the
      // sort handler cancels any pending debounced sync: if the initial
      // selection hadn't been synced yet and the preserved row keeps the same
      // display index after sorting, the default change-detection would skip the
      // sync and the backend would never receive the selection. Because reported
      // rows use a stable ascending order (see createSyncSelectionState), the
      // serialized value is unchanged when the underlying selection is
      // unchanged, so the forced sync is still deduplicated at the widget-state
      // level and triggers no extra rerun / on_select callback.
      processSelectionChange(newSelection, { forceSync: true })
    }
  }, [originalNumRows, processSelectionChange])

  /**
   * Schedule row selection remapping after sort. The 0ms delay ensures
   * the remap runs after React applies the sort state changes.
   */
  const { restart: scheduleRowSelectionRemap } = useTimeout(
    performRowSelectionRemap,
    0,
    { autoStart: false }
  )

  /**
   * Handle a column sort while preserving the current row selection.
   *
   * Sorting is a frontend-only operation, so selected rows should keep pointing
   * at the same underlying data rows even as their display positions change.
   * The selected original row indices are captured before sorting and remapped
   * to their new display positions afterwards (single-row, multi-row, and
   * single-row-required modes). Cell selections are cleared because their
   * display coordinates become stale after sorting.
   *
   * @param performSort - Callback that applies the actual column sort.
   */
  const handleSortWithSelectionPreservation = useCallback(
    (performSort: () => void) => {
      const shouldPreserveRowSelection =
        isRowSelectionActivated && isRowSelected
      if (shouldPreserveRowSelection) {
        // Capture the selected original row indices before sorting so they can
        // be remapped to their new display positions afterwards. If a remap
        // from a previous sort is still pending (e.g. back-to-back sorts before
        // the deferred remap runs), its captured indices are authoritative:
        // gridSelection still holds the stale pre-remap display rows, which
        // would map to the wrong original rows under the new sort order.
        const originalRowIndices =
          pendingRowSelectionRemapRef.current?.originalRowIndices ??
          gridSelection.rows.toArray().map(getOriginalIndex)
        pendingRowSelectionRemapRef.current = {
          originalRowIndices,
          columns: gridSelection.columns,
          // Cell selections use display coordinates that become stale after
          // sorting, so we don't preserve them.
          current: undefined,
        }
        // Cancel any pending debounced selection sync queued by the initial row
        // selection. Otherwise it could fire after the sort and serialize the
        // pre-sort display rows through the post-sort index mapping, sending
        // wrong row ids to the backend. The scheduled remap re-syncs the
        // correct value.
        cancelSelectionSync()
      }
      // Clear cell selections but keep row and column selections. Row selections
      // are remapped to the same data rows after sorting.
      clearSelection(true, true)

      performSort()

      // Schedule remap after sorting (ref was just set above).
      if (shouldPreserveRowSelection) {
        scheduleRowSelectionRemap()
      }
    },
    [
      isRowSelectionActivated,
      isRowSelected,
      gridSelection,
      getOriginalIndex,
      cancelSelectionSync,
      clearSelection,
      scheduleRowSelectionRemap,
    ]
  )

  /**
   * Apply programmatic selection changes set via st.session_state.
   * The backend sends selectionState only on the rerun where the value
   * changed. This effect skips identical payloads across React re-renders
   * of that message, and clears processedSelectionStateRef when
   * selectionState is absent so a later identical value can apply.
   */
  useEffect(() => {
    if (isNullOrEmptyString(element.selectionState)) {
      processedSelectionStateRef.current = null
      return
    }

    if (element.selectionState === processedSelectionStateRef.current) {
      return
    }

    const selectionState = element.selectionState
    processedSelectionStateRef.current = selectionState

    const programmaticSelection = getProgrammaticSelectionState({
      selectionState,
      columns,
      isRowSelectionActivated,
      isColumnSelectionActivated,
      isCellSelectionActivated,
      isMultiCellSelectionActivated,
      getOriginalIndex,
    })

    if (programmaticSelection) {
      processSelectionChange(programmaticSelection, { shouldSync: false })
    }
  }, [
    element.selectionState,
    columns,
    isRowSelectionActivated,
    isColumnSelectionActivated,
    isCellSelectionActivated,
    isMultiCellSelectionActivated,
    getProgrammaticSelectionState,
    processSelectionChange,
    getOriginalIndex,
  ])

  const { exportToCsv } = useDataExporter(
    getCellContent,
    columns,
    numRows,
    enforceDownloadInNewTab
  )

  const { getSourceCellValue } = useEditReconciliation({
    data,
    allColumns,
    editingState,
    isEditingEnabled: canEdit,
    editStateHydrationCount,
    syncEditState,
  })

  const { onCellEdited, onPaste, onRowAppended, onDelete, validateCell } =
    useDataEditor({
      columns,
      allColumns,
      canAddRows,
      canDeleteRows,
      editingState,
      getCellContent,
      getSourceCellValue,
      getOriginalIndex,
      refreshCells,
      updateNumRows,
      syncEditState,
      clearSelection,
    })

  const ignoredRowIndices = useMemo(() => {
    // If empty table, ignore row index 0 which is just a visual gimmick
    // If row adding is enabled, we need to ignore the last row (trailing row)
    // because it would result in some undesired errors in the tooltips.
    // The index are 0-based -> therefore, numRows will point to the trailing row
    // (which is not part of the actual data).
    if (isEmptyTable) {
      return [0]
    }
    if (canAddRows) {
      return [numRows]
    }
    return []
  }, [isEmptyTable, canAddRows, numRows])

  const {
    tooltip,
    clearTooltip,
    onItemHovered: handleTooltips,
  } = useTooltips(columns, getCellContent, ignoredRowIndices)

  const { drawCell, customRenderers } = useCustomRenderer(
    columns,
    element.placeholder ?? undefined
  )
  const { provideEditor } = useCustomEditors()
  // Callback that can be used to configure the column menu for the columns
  const configureColumnMenu = useCallback(
    (column: GridColumn): GridColumn => {
      return {
        ...column,
        hasMenu: !isEmptyTable,
      }
    },
    [isEmptyTable]
  )

  // Convert columns from our structure into the glide-data-grid compatible structure
  const transformedColumns = useMemo(
    () => columns.map(column => configureColumnMenu(toGlideColumn(column))),
    [columns, configureColumnMenu]
  )
  const { columns: glideColumns, onColumnResize } =
    useColumnSizer(transformedColumns)

  // To activate the group row feature (multi-level headers),
  // we need more than one header row.
  const usesGroupRow = data.dimensions.numHeaderRows > 1
  const hasFallbackHeight = hasStretchHeightFallback(flexContext)
  const {
    minHeight,
    maxHeight,
    minWidth,
    maxWidth,
    rowHeight,
    resizableSize,
    setResizableSize,
  } = useTableSizer(
    element,
    gridTheme,
    numRows,
    usesGroupRow,
    containerWidth ?? 0,
    fullScreenHeight,
    isFullScreen,
    widthConfig,
    heightConfig,
    measuredContainerHeight,
    hasFallbackHeight
  )
  // This is used as fallback in case the table is empty to
  // insert cells indicating this state:
  const getEmptyStateContent = useCallback(
    ([_col, _row]: readonly [number, number]): GridCell => {
      return {
        ...getTextCell(true, false),
        displayData: "empty",
        contentAlign: "center",
        allowOverlay: false,
        themeOverride: {
          textDark: gridTheme.glideTheme.textLight,
        },
        span: [0, Math.max(columns.length - 1, 0)],
      }
    },
    [columns, gridTheme.glideTheme.textLight]
  )

  const onFormCleared = useCallback(() => {
    // Clear the editing state and the selection state
    handleFormCleared()
    clearSelection()
  }, [handleFormCleared, clearSelection])

  useFormClearHelper({ element, widgetMgr, onFormCleared })

  const { pinColumn, unpinColumn, freezeColumns } = useColumnPinning(
    columns,
    isEmptyTable,
    containerWidth ?? 0,
    gridTheme.minColumnWidth,
    clearSelection,
    setColumnConfigMapping
  )
  const { changeColumnFormat } = useColumnFormatting(setColumnConfigMapping)
  const { hideColumn, showColumn } = useColumnVisibility(
    clearSelection,
    setColumnConfigMapping
  )
  const { onColumnMoved } = useColumnReordering(
    columns,
    freezeColumns,
    pinColumn,
    unpinColumn,
    setColumnOrder
  )

  const measureTableScrollbars = useCallback(() => {
    if (resizableContainerRef.current && dataEditorRef.current) {
      // Get the bounds of the glide-data-grid scroll area (dvn-stack):
      // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Existing usage
      const scrollAreaBounds = resizableContainerRef.current
        .querySelector(".dvn-stack")
        ?.getBoundingClientRect()

      // We might also be able to use the following as an alternative,
      // but it seems to cause "Maximum update depth exceeded" when scrollbars
      // are activated or deactivated.
      // const scrollAreaBounds = dataEditorRef.current?.getBounds()
      // Also see: https://github.com/glideapps/glide-data-grid/issues/784
      if (scrollAreaBounds) {
        setHasVerticalScroll(
          scrollAreaBounds.height >
            // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Existing usage
            resizableContainerRef.current.clientHeight
        )
        setHasHorizontalScroll(
          scrollAreaBounds.width >
            // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Existing usage
            resizableContainerRef.current.clientWidth
        )
      }
    }
  }, [dataEditorRef, resizableContainerRef])

  const {
    clear: clearMeasureTableScrollbarsTimeout,
    restart: restartMeasureTableScrollbarsTimeout,
  } = useTimeout(measureTableScrollbars, 0, { autoStart: false })

  const remeasureColumnIdxRef = useRef<number | null>(null)
  const { restart: restartDelayedColumnRemeasure } = useTimeout(
    () => {
      if (isNullOrUndefined(remeasureColumnIdxRef.current)) {
        return
      }

      dataEditorRef.current?.remeasureColumns(
        CompactSelection.fromSingleSelection(remeasureColumnIdxRef.current)
      )
      remeasureColumnIdxRef.current = null
    },
    100,
    { autoStart: false }
  )

  // Determine if the table requires horizontal or vertical scrolling:
  useEffect(() => {
    // Use requestAnimationFrame + setTimeout to ensure the DOM is fully rendered
    // before measuring. This is more reliable than setTimeout alone.
    // requestAnimationFrame ensures the browser has calculated layout,
    // and setTimeout pushes the callback to the next event loop tick.
    const rafId = requestAnimationFrame(() => {
      restartMeasureTableScrollbarsTimeout()
    })

    // Cleanup on unmount
    return () => {
      cancelAnimationFrame(rafId)
      clearMeasureTableScrollbarsTimeout()
    }
  }, [
    clearMeasureTableScrollbarsTimeout,
    glideColumns,
    numRows,
    resizableContainerRef,
    resizableSize,
    restartMeasureTableScrollbarsTimeout,
  ])

  // Disable resize if the dataframe is in a horizontal layout or if it is a content-width dataframe
  // and not in the root container. This is because the feature requires measurements from the parent container
  // which cannot be determined when the parent container has a fit-content width or when there are multiple siblings
  // in a nested container.
  const disableResize =
    isInHorizontalLayout || (widthConfig?.useContent === true && !isInRoot)

  // The search overlay may only be open while search is actually enabled.
  // Deriving it from `canSearch` ensures the overlay is hidden (instead of
  // getting stuck open) if the table becomes empty while search is active,
  // since both the toolbar search button and the Ctrl/Cmd+F shortcut are
  // disabled in that case.
  const isSearchOpen = canSearch && showSearch

  // Name the grid (not the toolbar wrapper) only when alt is non-blank.
  // role="region" (not "img") exposes the name without making Glide's
  // operable canvas presentational.
  const trimmedAlt = element.alt?.trim()
  const accessibleName = isNullOrEmptyString(trimmedAlt)
    ? undefined
    : trimmedAlt

  // A canvas cannot fragment across pages, so beforeprint fills an HTML
  // table of the rows on screen and afterprint clears it again.
  useEffect(() => {
    const slot = printSlotRef.current
    if (!slot) {
      return
    }

    const handleBeforePrint = (): void => {
      const frame = slot.closest(".stDataFrame")
      if (
        isEmptyTable ||
        (frame instanceof HTMLElement && isHiddenFromPrint(frame))
      ) {
        clearDataFramePrintSlot(slot)
        return
      }
      fillDataFramePrintSlot(
        slot,
        columns,
        getCellContent,
        visibleRowsFromRegion(visibleRegionRef.current, numRows),
        {
          missingPlaceholder: element.placeholder ?? undefined,
          accessibleName,
        }
      )
    }
    const handleAfterPrint = (): void => {
      clearDataFramePrintSlot(slot)
    }

    window.addEventListener("beforeprint", handleBeforePrint)
    window.addEventListener("afterprint", handleAfterPrint)
    return () => {
      window.removeEventListener("beforeprint", handleBeforePrint)
      window.removeEventListener("afterprint", handleAfterPrint)
      clearDataFramePrintSlot(slot)
    }
  }, [
    accessibleName,
    columns,
    element.placeholder,
    getCellContent,
    isEmptyTable,
    numRows,
  ])

  const handleVisibleRegionChanged = useCallback(
    (range: Rectangle): void => {
      visibleRegionRef.current = range
      if (isLazy) {
        onVisibleRegionChanged(range)
      }
    },
    [isLazy, onVisibleRegionChanged]
  )

  return (
    <StyledResizableContainer
      className="stDataFrame"
      data-testid="stDataFrame"
      aria-busy={isDisabledDuringCommit || undefined}
      ref={resizableContainerRef}
      isInHorizontalLayout={isInHorizontalLayout}
      minHeight={minHeight}
      disableResize={disableResize}
      onPointerDown={e => {
        if (resizableContainerRef.current) {
          // Prevent clicks on the scrollbar handle to propagate to the grid:
          const boundingClient =
            // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Existing usage
            resizableContainerRef.current.getBoundingClientRect()

          // For whatever reason, we are still able to use the scrollbars even
          // if the mouse is one pixel outside of the scrollbar. Therefore, we add
          // an additional pixel.
          const scrollbarSize =
            (scrollbarGutterSize ||
              Math.round(convertRemToPx(SCROLLBAR_FALLBACK_SIZE_REM))) + 1

          if (
            hasHorizontalScroll &&
            boundingClient.height - scrollbarSize <
              e.clientY - boundingClient.top
          ) {
            e.stopPropagation()
          }
          if (
            hasVerticalScroll &&
            boundingClient.width - scrollbarSize <
              e.clientX - boundingClient.left
          ) {
            e.stopPropagation()
          }
        }
      }}
      onBlur={event => {
        // If the container loses focus, clear the current selection.
        // Touch screen devices have issues with this, so we don't clear
        // the selection on those devices.
        // Keep the selection when focus moves to this dataframe's own toolbar,
        // which a beside toolbar portals outside the container. Safari can
        // report a null `relatedTarget`, and neither check can see where focus
        // went in that case. The toolbar lookup runs last, only once the
        // cheaper checks say the selection would be cleared.
        const relatedTarget = event.relatedTarget
        if (
          !isFocused &&
          !isTouchDevice &&
          !event.currentTarget.contains(relatedTarget) &&
          !isCellSelectionActivated &&
          !isInOwnToolbar(event.currentTarget, relatedTarget)
        ) {
          // Clear cell selections, but keep row & column selections.
          clearSelection(true, true)
        }
      }}
    >
      <Toolbar
        isFullScreen={isFullScreen}
        disableFullscreenMode={disableFullscreenMode}
        // Lock the toolbar in some specific situations:
        locked={
          (isRowSelected && !isRowSelectionActivated) ||
          isCellSelected ||
          (isTouchDevice && isFocused) ||
          showColumnVisibilityMenu
        }
        onExpand={expand}
        onCollapse={collapse}
        target={StyledResizableContainer}
        labelContext={accessibleName}
      >
        {customToolbarActions?.map(action => action)}
        {((isRowSelectionActivated &&
          isRowSelected &&
          !isRequiredRowSelectionActivated) ||
          (isColumnSelectionActivated && isColumnSelected) ||
          (isCellSelectionActivated && isCellSelected)) && (
          // Add clear selection action if selections are active
          // and a valid selections currently exists. Cell selections
          // are not relevant since they are not synced to the backend
          // at the moment. Hide for single-row-required mode since
          // clearing is not allowed.
          <ToolbarAction
            label="Clear selection"
            icon={Close}
            onClick={() => {
              clearSelection()
              clearTooltip()
            }}
            labelContext={accessibleName}
          />
        )}
        {canDeleteRows && isRowSelected && (
          <ToolbarAction
            label="Delete row(s)"
            icon={Delete}
            onClick={() => {
              if (onDelete) {
                onDelete(gridSelection)
                clearTooltip()
              }
            }}
            labelContext={accessibleName}
          />
        )}
        {showAddRowAction && !isRowSelected && (
          <ToolbarAction
            label="Add row"
            icon={Add}
            ariaDisabled={!canAddRows}
            onClick={() => {
              if (onRowAppended) {
                setIsFocused(true)
                // eslint-disable-next-line @typescript-eslint/no-floating-promises -- TODO: Fix this
                onRowAppended()
                clearTooltip()
                // Automatically scroll to the new row on the vertical axis:
                dataEditorRef.current?.scrollTo(0, numRows, "vertical")
              }
            }}
            labelContext={accessibleName}
          />
        )}
        {!isEmptyTable && allColumns.length > 0 && (
          <ColumnVisibilityMenu
            columns={allColumns}
            columnOrder={columnOrder}
            setColumnOrder={setColumnOrder}
            hideColumn={hideColumn}
            showColumn={showColumn}
            isOpen={showColumnVisibilityMenu}
            onClose={handleCloseColumnVisibilityMenu}
          >
            <ToolbarAction
              label="Show/hide columns"
              icon={Visibility}
              onClick={handleToggleColumnVisibilityMenu}
              labelContext={accessibleName}
            />
          </ColumnVisibilityMenu>
        )}
        {canExportCsv && (
          <ToolbarAction
            label="Download as CSV"
            icon={FileDownload}
            onClick={exportToCsv}
            labelContext={accessibleName}
          />
        )}
        {canSearch && (
          <ToolbarAction
            label="Search"
            icon={Search}
            onClick={() => {
              if (!showSearch) {
                setIsFocused(true)
                setShowSearch(true)
              } else {
                setShowSearch(false)
              }
              clearTooltip()
            }}
            labelContext={accessibleName}
          />
        )}
      </Toolbar>
      <Resizable
        className="stDataFrameResizable"
        data-testid="stDataFrameResizable"
        ref={resizableRef}
        aria-label={accessibleName}
        {...(accessibleName !== undefined ? { role: "region" } : {})}
        defaultSize={resizableSize}
        style={{
          border: `${gridTheme.tableBorderWidth}px solid ${gridTheme.glideTheme.borderColor}`,
          borderRadius: `${gridTheme.tableBorderRadius}`,
        }}
        minHeight={minHeight}
        maxHeight={maxHeight}
        minWidth={minWidth}
        // The maxWidth is not calculated correctly for content width
        // dataframes in horizontal layouts, so it is disabled. The
        // resize handles are also disabled so that the dataframe cannot be
        // stretched beyond the container width.
        maxWidth={disableResize ? undefined : maxWidth}
        size={resizableSize}
        enable={{
          top: false,
          right: false,
          bottom: false,
          left: false,
          topRight: false,
          bottomRight: !disableResize,
          bottomLeft: false,
          topLeft: false,
        }}
        grid={[1, rowHeight]}
        snapGap={rowHeight / 3}
        onResizeStart={event => {
          // Stop the mousedown from starting a text selection or a native drag
          // of selected text: re-resizable adds its page-covering drag overlay
          // only after the first mouse move, and during a native drag WebKit
          // stops sending the mousemove and mouseup events the resize needs.
          // Touch is skipped because React registers touchstart as passive.
          if (event.type === "mousedown") {
            event.preventDefault()
          }
          // Start the drag in pixels. re-resizable resizes in the unit of the
          // size prop, and a percentage height ("100%" for stretch) can't grow
          // the parent, so the table would overflow it during the drag.
          if (
            resizableRef.current &&
            typeof resizableSize.height === "string"
          ) {
            const { height } = resizableRef.current.size
            /* eslint-disable-next-line @eslint-react/dom-no-flush-sync --
             * re-resizable reads the size prop right after this callback
             * returns and uses that unit for the drag. Render the pixel height
             * before returning. This runs once per drag. */
            flushSync(() => {
              setResizableSize(prev => ({ ...prev, height }))
            })
          }
        }}
        onResizeStop={(_event, _direction, _ref, _delta) => {
          if (resizableRef.current) {
            const borderThreshold = 2 * gridTheme.tableBorderWidth
            setResizableSize({
              width: resizableRef.current.size.width,
              height:
                // Add additional pixels if it is stretched to full width
                // to allow the full cell border to be visible
                maxHeight - resizableRef.current.size.height ===
                borderThreshold
                  ? resizableRef.current.size.height + borderThreshold
                  : resizableRef.current.size.height,
            })
          }
        }}
      >
        <GlideDataEditor
          // The className is used in styled components:
          className="stDataFrameGlideDataEditor"
          data-testid="stDataFrameGlideDataEditor"
          ref={dataEditorRef}
          columns={glideColumns}
          rows={isEmptyTable ? 1 : numRows}
          minColumnWidth={gridTheme.minColumnWidth}
          maxColumnWidth={gridTheme.maxColumnWidth}
          maxColumnAutoWidth={gridTheme.maxColumnAutoWidth}
          rowHeight={rowHeight}
          headerHeight={gridTheme.defaultHeaderHeight}
          getCellContent={isEmptyTable ? getEmptyStateContent : getCellContent}
          onCellClicked={isEmptyTable ? undefined : onCellClicked}
          onColumnResize={canResizeColumns ? onColumnResize : undefined}
          // Configure resize indicator to only show on the header:
          resizeIndicator={"header"}
          // Freeze all index columns:
          freezeColumns={freezeColumns}
          smoothScrollX={true}
          smoothScrollY={true}
          // Show borders between cells:
          verticalBorder={true}
          // Activate copy to clipboard functionality:
          getCellsForSelection={true}
          // Deactivate row markers and numbers:
          rowMarkers={"none"}
          // Deactivate selections:
          rangeSelect={supportsRectangleSelection ? "rect" : "cell"}
          columnSelect={"none"}
          rowSelect={"none"}
          // Enable interactive column reordering:
          onColumnMoved={
            // Column selection is not compatible with column reordering.
            isColumnSelectionActivated ? undefined : onColumnMoved
          }
          // Enable tooltips and row hovering theme on hover of a cell or column header:
          onItemHovered={(args: GridMouseEventArgs) => {
            handleRowHover?.(args)
            handleTooltips?.(args)
          }}
          // Activate keybindings:
          keybindings={{
            downFill: true,
            copy: !disableDataExport,
            // Disable cut together with copy: otherwise Ctrl/Cmd+X clears the
            // cells without putting anything on the clipboard, and the editor
            // has no undo.
            cut: !disableDataExport,
            ...(isCellSelectionActivated || isLargeTable || isLazy
              ? {
                  // Deactivate select all to prevent potential performance issues
                  // with too many selected cells being processed for cell selection.
                  // For lazy dataframes this also prevents triggering load
                  // requests for the entire dataset.
                  selectAll: false,
                }
              : {}),
          }}
          // Track the painted viewport for print, and request chunks for a
          // lazy dataframe when the user scrolls.
          onVisibleRegionChanged={handleVisibleRegionChanged}
          // Search needs to be activated manually, to support search
          // via the toolbar. Disabled for lazy dataframes since search would
          // only operate on loaded chunks.
          onKeyDown={event => {
            if (
              canSearch &&
              (event.ctrlKey || event.metaKey) &&
              event.key === "f"
            ) {
              setShowSearch(cv => !cv)
              event.stopPropagation()
              event.preventDefault()
            }
          }}
          showSearch={isSearchOpen}
          searchResults={!isSearchOpen ? [] : undefined}
          onSearchClose={() => {
            setShowSearch(false)
            clearTooltip()
          }}
          // Header click is used for column sorting:
          onHeaderClicked={(columnIdx: number, _event) => {
            if (
              !isColumnSortable(columns[columnIdx]) ||
              isColumnSelectionActivated
            ) {
              // Deactivate sorting for empty state, large dataframes, columns
              // that aren't sortable in the current mode (e.g. the index column
              // in lazy mode), or when column selection is activated.
              return
            }

            // Hide search before sorting to clear search results
            if (showSearch) {
              setShowSearch(false)
            }

            handleSortWithSelectionPreservation(() =>
              sortColumn(columnIdx, "auto")
            )
          }}
          gridSelection={gridSelection}
          // We don't have to react to "onSelectionCleared" since
          // we already correctly process selections in
          // the "onGridSelectionChange" callback.
          onGridSelectionChange={(newSelection: GridSelection) => {
            // Guard against spurious cell selections from overlay clicks outside
            // the table bounds. Row/column selections are always allowed because
            // isFocused may be stale when the user clicks back into the grid.
            // Touch devices bypass the guard entirely.
            const hasRowOrColumnSelection =
              newSelection.rows.length > 0 || newSelection.columns.length > 0
            if (isFocused || isTouchDevice || hasRowOrColumnSelection) {
              processSelectionChange(newSelection)
              if (tooltip !== undefined) {
                // Remove the tooltip on every grid selection change:
                clearTooltip()
              }
              // Close menus:
              setShowMenu(undefined)
              setShowColumnVisibilityMenu(false)
              clearButtonActionMenu()
            }
          }}
          theme={gridTheme.glideTheme}
          getRowThemeOverride={getRowThemeOverride}
          onMouseMove={(args: GridMouseEventArgs) => {
            // Determine if the dataframe is focused or not
            if (args.kind === "out-of-bounds" && isFocused) {
              setIsFocused(false)
            } else if (args.kind !== "out-of-bounds" && !isFocused) {
              setIsFocused(true)
            }
          }}
          // Add shadow for index columns and header on scroll:
          fixedShadowX={true}
          fixedShadowY={true}
          experimental={{
            // Deactivate the native scrollbar override to optimize our
            // scrollbars to always behave like overlay scrollbars.
            scrollbarWidthOverride: 0,
            // Add negative padding to the right and bottom to allow the scrollbars
            // to overlay the table:
            paddingBottom: hasHorizontalScroll
              ? -scrollbarGutterSize
              : undefined,
            paddingRight: hasVerticalScroll ? -scrollbarGutterSize : undefined,
          }}
          provideEditor={provideEditor}
          // Apply custom rendering (e.g. for missing or required cells):
          drawCell={drawCell}
          // Add support for additional cells:
          customRenderers={customRenderers}
          // Custom image editor to render single images:
          imageEditorOverride={ImageCellEditor}
          // Add our custom SVG header icons:
          headerIcons={gridTheme.headerIcons}
          // Add support for user input validation:
          validateCell={validateCell}
          // Open column context menu:
          onHeaderMenuClick={(columnIdx, screenPosition) => {
            // There is an issue that clicking on the column visibility menu
            // can trigger a menu click event on the column header.
            // To prevent another menu from opening, we check if column
            // visibility menu open state.
            // https://github.com/streamlit/streamlit/pull/12233
            if (!showColumnVisibilityMenu) {
              setShowMenu({
                columnIdx,
                headerBounds: screenPosition,
              })
            }
          }}
          // The default setup is read only, and therefore we deactivate paste here:
          onPaste={false}
          // Activate features required for row selection:
          {...(isRowSelectionActivated && {
            rowMarkers: {
              // Apply style settings for the row markers column:
              kind: "checkbox-visible",
              // Use circle style for single-row-required mode (radio-like behavior)
              checkboxStyle: isRequiredRowSelectionActivated
                ? "circle"
                : "square",
              theme: {
                bgCell: gridTheme.glideTheme.bgHeader,
                bgCellMedium: gridTheme.glideTheme.bgHeader,
                // Use a lighter color for the checkboxes in the row markers column,
                // otherwise its a bit too prominent:
                textMedium: gridTheme.glideTheme.textLight,
              },
            },
            rowSelectionMode: isMultiRowSelectionActivated ? "multi" : "auto",
            rowSelect: effectiveDisabled
              ? "none"
              : isMultiRowSelectionActivated
                ? "multi"
                : "single",
            rowSelectionBlending: "additive",
            rangeSelectionBlending: "additive",
          })}
          // Activate features required for column selection:
          {...(isColumnSelectionActivated && {
            columnSelect: effectiveDisabled
              ? "none"
              : isMultiColumnSelectionActivated
                ? "multi"
                : "single",
            columnSelectionBlending: "additive",
            columnSelectionMode: isMultiColumnSelectionActivated
              ? "multi"
              : "auto",
            rangeSelectionBlending: "additive",
          })}
          // Activate features required for cell selection:
          {...(isCellSelectionActivated && {
            rangeSelect: isMultiCellSelectionActivated ? "rect" : "cell",
            // Allow mixing cell selections with row and column selections:
            rangeSelectionBlending: "additive",
          })}
          // If element is editable, enable editing features:
          {...(canEdit && {
            // Support fill handle for bulk editing:
            fillHandle: supportsFillHandle,
            // Support editing:
            onCellEdited,
            // Flush edits before an outside click can trigger a rerun.
            isOutsideClick: handleOutsideClick,
            onFinishedEditing: handleFinishedEditing,
            // Support pasting data for bulk editing:
            onPaste,
            // Support deleting cells & rows:
            onDelete,
          })}
          // If element allows adding rows (DYNAMIC or ADD_ONLY), enable trailing row
          // and deactivate sorting:
          {...(canAddRows && {
            trailingRowOptions: {
              sticky: false,
              tint: true,
            },
            onRowAppended,
            // Deactivate sorting for modes that allow adding rows:
            onHeaderClicked: undefined,
          })}
          // If element allows deleting rows (DYNAMIC or DELETE_ONLY), enable row selection:
          {...(showDeleteRowMarkers && {
            rowMarkers: {
              kind: "checkbox",
              checkboxStyle: "square",
              theme: {
                bgCell: gridTheme.glideTheme.bgHeader,
                bgCellMedium: gridTheme.glideTheme.bgHeader,
              },
            },
            rowSelectionMode: "multi",
            rowSelect: effectiveDisabled ? "none" : "multi",
          })}
        />
      </Resizable>
      <div className={DATAFRAME_PRINT_SLOT_CLASS} ref={printSlotRef} />
      {tooltip !== undefined && (
        <Tooltip
          top={tooltip.top}
          left={tooltip.left}
          content={tooltip.content}
          clearTooltip={clearTooltip}
        ></Tooltip>
      )}
      {showMenu &&
        createPortal(
          // A context menu that provides interactive features (sorting, pinning, show/hide)
          // for a grid column.
          <ColumnMenu
            top={showMenu.headerBounds.y + showMenu.headerBounds.height}
            left={showMenu.headerBounds.x + showMenu.headerBounds.width}
            column={originalColumns[showMenu.columnIdx]}
            data={data}
            canShowColumnStatistics={canShowColumnStatistics}
            onCloseMenu={() => setShowMenu(undefined)}
            onSortColumn={
              isColumnSortable(originalColumns[showMenu.columnIdx])
                ? (direction: "asc" | "desc" | undefined) => {
                    // Hide search before sorting to clear search results
                    if (showSearch) {
                      setShowSearch(false)
                    }

                    handleSortWithSelectionPreservation(() =>
                      sortColumn(showMenu.columnIdx, direction, true)
                    )
                  }
                : undefined
            }
            isColumnPinned={originalColumns[showMenu.columnIdx].isPinned}
            onUnpinColumn={() => {
              unpinColumn(originalColumns[showMenu.columnIdx].id)
            }}
            onPinColumn={() => {
              pinColumn(originalColumns[showMenu.columnIdx].id)
            }}
            onHideColumn={() => {
              hideColumn(originalColumns[showMenu.columnIdx].id)
            }}
            onChangeFormat={(format: string) => {
              changeColumnFormat(
                originalColumns[showMenu.columnIdx].id,
                format
              )
              // After changing the format, remeasure the column to ensure that
              // the column width is updated to the new format.
              // We need to apply a short timeout here to ensure that
              // the column format already has been fully applied to all cells
              // before we remeasure the column.
              remeasureColumnIdxRef.current = showMenu.columnIdx
              restartDelayedColumnRemeasure()
            }}
            onAutosize={() => {
              dataEditorRef.current?.remeasureColumns(
                CompactSelection.fromSingleSelection(showMenu.columnIdx)
              )
            }}
          />,
          // We put the column menu into the portal element which is also
          // used for the cell overlays. This allows us to correctly position
          // the column menu also when the grid is used in a dialog, popover,
          // or anything else that apply a transform (position fixed is influenced
          // by the transform property of the parent element).
          // The portal element is expected to always exist (-> PortalProvider).
          // eslint-disable-next-line @eslint-react/purity -- DOM query for createPortal target
          document.querySelector(`#${DATAFRAME_PORTAL_ID}`) as HTMLElement
        )}
      {buttonActionMenu &&
        createPortal(
          // A dropdown menu for multi-action button cells.
          <ButtonActionMenu
            top={buttonActionMenu.screenTop}
            left={buttonActionMenu.screenLeft}
            actions={buttonActionMenu.actions}
            onSelectAction={handleMenuSelectAction}
            onCloseMenu={clearButtonActionMenu}
          />,
          // eslint-disable-next-line @eslint-react/purity -- DOM query for createPortal target
          document.querySelector(`#${DATAFRAME_PORTAL_ID}`) as HTMLElement
        )}
    </StyledResizableContainer>
  )
}

/**
 * Isolates the `ScriptRunContext` subscription to editors with `disableOnEdit`
 * (`commit_edits`) so plain dataframes and standard editors do not re-render on
 * every script run completion.
 */
function DataFrameWithCommitLock(
  props: Readonly<DataFrameProps>
): ReactElement {
  const { isRunPending, markRunSubmitted } = useSubmittedRunScope({
    widgetMgr: props.widgetMgr,
    id: props.element.id,
    fragmentId: props.fragmentId,
    keepLockedOnEarlyRerun: true,
  })
  return (
    <DataFrameInner
      {...props}
      isCommitRunPending={isRunPending}
      markCommitRunSubmitted={markRunSubmitted}
    />
  )
}

function DataFrame(props: Readonly<DataFrameProps>): ReactElement {
  if (props.element.disableOnEdit) {
    return <DataFrameWithCommitLock {...props} />
  }
  return <DataFrameInner {...props} isCommitRunPending={false} />
}

const DataFrameWithFullscreen = withFullScreenWrapper(DataFrame)
export default memo(DataFrameWithFullscreen)
