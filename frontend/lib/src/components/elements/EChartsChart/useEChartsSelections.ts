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
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
} from "react"

import { debounce, isEqual } from "lodash-es"
import { getLogger } from "loglevel"

import type { EChartsChart as EChartsChartProto } from "@streamlit/protobuf"
import { isNullOrEmptyString } from "@streamlit/utils"

import { ScriptRunContext } from "~lib/components/core/ScriptRunContext"
import { ScriptRunState } from "~lib/ScriptRunState"
import type { WidgetInfo, WidgetStateManager } from "~lib/WidgetStateManager"

import {
  type EChartsOptionObject,
  withDefaultSeriesCursor,
} from "./CustomTheme"
import {
  brushAreasEqual,
  brushEndMatchesSelection,
  type BrushEndParams,
  type BrushSelectedParams,
  type BrushSelection,
  buildSelectionState,
  type EChartsSelectionState,
  excludeBrushHits,
  findBrushSelectionForEnd,
  hasNoBrushAreas,
  normalizeNativeSelection,
  parseOptionSpec,
  parseProgrammaticSelection,
  prunePixelOnlyBrushAreas,
  resolveSelectionOption,
  type SelectChangedParams,
  type SelectedEntry,
  selectionsMatchForHitReport,
} from "./selectionModel"

const LOG = getLogger("useEChartsSelections")

/**
 * Debounce time (ms) for widget-state updates. Coalesces a single gesture's
 * native and brush events into one update.
 */
const DEBOUNCE_TIME_MS = 150

/** Frontend-only element-state key for exact brush snapshots. */
const BRUSH_SELECTION_STATE_KEY = "brushSelection"
/**
 * Frontend-only element-state key under which the natively selected points are
 * persisted (as ECharts ``selectchanged`` ``selected`` entries) so they can be
 * re-applied visually after an option-replacing ``setOption`` or a remount.
 */
const SELECTED_POINTS_STATE_KEY = "selectedPoints"
/**
 * Keeps selections that change without a user gesture from rerunning the app in
 * a loop, for example when data changes on every run (unseeded random values,
 * the current time).
 * - ``requestedInRunId``: the run in which a chart last requested such a rerun.
 * - ``nextRunId``: the next run the frontend saw start. The guard assumes this
 *   is the requested rerun, and no chart requests another one in it.
 */
interface RestoreRerun {
  requestedInRunId: string
  nextRunId?: string
}

/**
 * One ``RestoreRerun`` per app, shared by all charts. Per-chart records would
 * let two charts take turns requesting reruns forever. Keyed by the widget
 * manager so the record outlives a chart's remount.
 */
const restoreReruns = new WeakMap<WidgetStateManager, RestoreRerun>()

/**
 * Frontend-only element-state key for a selection set from Python that is not
 * drawn yet, because the chart has no instance (a tab that was never opened)
 * or still waits for its new option.
 */
const UNDRAWN_SELECTION_STATE_KEY = "undrawnSelection"
interface UndrawnSelection {
  /** The selection to draw, as the widget's JSON value. */
  json: string
  /**
   * The fragment scope of the run that set this selection, or undefined for
   * a full-app run. The hit report reruns the same scope.
   */
  runFragmentId?: string
  /**
   * The script run that sent this selection. When the chart first draws it
   * in a later run (for example, after the user opens a tab), its hit report
   * may still claim a rerun.
   */
  setInRunId?: string
  /** Whether a form reset set this, so the value waits for the next submit. */
  isFormReset?: boolean
}
/**
 * Frontend-only element-state key recording that the widget has already
 * processed its first element message. Python applies ``selection_default``
 * only on first render, so the browser ignores defaults added or changed
 * later even if the chart has not drawn yet.
 */
const SELECTION_WIDGET_INITIALIZED_KEY = "selectionInitialized"
/**
 * Element protos whose ``selectionState`` this hook already recorded. The
 * backend sends that field only on the first run that renders the chart after
 * the app assigned a selection, but the element stays in the tree, so a
 * remount must not reapply it over a later user selection. Because the backend
 * marks these messages with ``has_one_shot_effect``, ``AppRoot`` creates a
 * fresh element object on each assignment, letting an equal selection apply
 * again.
 */
const acceptedSelectionElements = new WeakSet<EChartsChartProto>()

/** A minimal view of the ECharts instance used for selection wiring. */
export interface EChartsSelectionInstance {
  on(eventName: string, handler: (params: unknown) => void): void
  off(eventName: string, handler?: (params: unknown) => void): void
  dispatchAction(payload: Record<string, unknown>): void
  getOption(): unknown
  isDisposed(): boolean
  /** The underlying zrender layer, which receives every canvas-level event. */
  getZr(): {
    on(eventName: string, handler: (params: unknown) => void): void
    off(eventName: string, handler?: (params: unknown) => void): void
  }
}

/**
 * ``getModel`` is private on ECharts' public type. Declaring it here would
 * make ``EChartsType`` unassignable to ``EChartsSelectionInstance``.
 */
interface ModelReader {
  getModel?: () => {
    eachComponent(
      query: { mainType: string },
      callback: (model: BrushComponentModel) => void
    ): void
    getSeriesByIndex(
      seriesIndex: number
    ): { getData(dataType: string): unknown } | undefined
  }
}

/** Brush component option fields that control ``brushSelected`` delivery. */
interface BrushComponentModel {
  option?: {
    throttleType?: string
    throttleDelay?: number
  }
}

/**
 * ECharts installs the throttled ``brushSelected`` dispatcher on zrender
 * under this key (``visualEncoding`` ``DISPATCH_METHOD``). ``clear`` cancels
 * a pending callback without flushing its stale snapshot.
 */
const BRUSH_SELECT_DISPATCH_KEY = "__ecBrushSelect"

interface BrushSelectDispatcher {
  clear?: () => void
}

function brushSelectDispatcher(
  chart: EChartsSelectionInstance
): BrushSelectDispatcher | undefined {
  const zr = chart.getZr() as {
    [BRUSH_SELECT_DISPATCH_KEY]?: BrushSelectDispatcher
  }
  return zr[BRUSH_SELECT_DISPATCH_KEY]
}

/**
 * Whether the chart can have a brush. The stored areas don't tell whether one is
 * drawn, because ECharts reports a new brush only after its throttle.
 */
function hasBrushComponent(chart: EChartsSelectionInstance): boolean {
  let hasBrush = false
  // Call as a method so ECharts keeps its ``this``.
  ;(chart as ModelReader)
    .getModel?.()
    .eachComponent({ mainType: "brush" }, () => {
      hasBrush = true
    })
  return hasBrush
}

/**
 * Run ``run`` with every brush component's throttle disabled, so the
 * ``brushSelected`` it triggers fires on this turn.
 *
 * Form submit, resize pruning, and unbinding need the hit-test result
 * immediately; a user-configured ``debounce`` or ``fixRate`` throttle would
 * deliver it later. This mutates ECharts' private brush model (``setOption``
 * would re-render) and restores the user's throttle settings before
 * returning.
 */
function runWithSynchronousBrushHitTest(
  chart: EChartsSelectionInstance,
  run: () => void
): void {
  const restores: Array<() => void> = []
  // Call as a method so ECharts keeps its ``this``.
  ;(chart as ModelReader)
    .getModel?.()
    .eachComponent({ mainType: "brush" }, model => {
      const option = model.option
      if (!option) {
        return
      }
      const { throttleType, throttleDelay } = option
      option.throttleType = "fixRate"
      option.throttleDelay = 0
      restores.push(() => {
        option.throttleType = throttleType
        option.throttleDelay = throttleDelay
      })
    })
  try {
    run()
  } finally {
    for (const restore of restores) {
      restore()
    }
  }
}

export interface UseEChartsSelectionsOutput {
  /**
   * Whether the chart is a selection widget (``on_select`` is not
   * ``"ignore"``) and the widget is not disabled. Keyed display-only charts
   * also have an element ID, so this is not ``Boolean(id)``.
   */
  isSelectionActivated: boolean
  /**
   * Prepare the option for rendering. Streamlit does not inject any selection
   * config — selections are whatever the user configured in their spec
   * (``selectedMode`` on a series, a ``brush`` component). For display-only
   * charts this only resets the misleading ``"pointer"`` cursor; for selection
   * widgets it returns the option unchanged.
   */
  configureSelectionOption: (
    option: EChartsOptionObject
  ) => EChartsOptionObject
  /**
   * Bind selection handlers (``selectchanged`` / brush / double-click) to a
   * chart instance. Returns a cleanup function that commits a finished brush
   * still waiting on its throttled snapshot, flushes the pending write, and
   * removes the handlers. A no-op for display-only charts.
   */
  bindSelections: (chart: EChartsSelectionInstance) => () => void
  /**
   * Re-apply the persisted selection (natively selected points and brush areas)
   * after an option-replacing ``setOption`` or a remount, keeping the visible
   * selection in sync with the widget state. When new data moves which points
   * a restored brush hits, it commits the new hits. A selection set from
   * Python that is still waiting for the chart is applied instead.
   */
  restoreSelection: (chart: EChartsSelectionInstance) => void
  /**
   * Draw a selection set from Python (``selectionState``, or
   * ``selectionDefault`` on the first render) that is not drawn yet. Returns
   * ``false`` when there is none.
   */
  applyProgrammaticSelection: (chart: EChartsSelectionInstance) => boolean
  /**
   * Run ``run`` without treating the selection events it fires as user
   * gestures. ``setTheme`` rebuilds the brush model and fires
   * ``brushSelected`` with no areas, which would otherwise commit as a
   * cleared brush before ``restoreSelection`` redraws it.
   */
  runWithoutSelectionEvents: (run: () => void) => void
  /**
   * Reset the widget value and the persisted selection to
   * ``selectionDefault``, or clear both when there is no default.
   */
  onFormCleared: () => void
  /**
   * Drop pixel-only brush overlays after a container resize. Regions without
   * ``coordRange`` no longer map to the resized chart, so they are removed from
   * private state and the on-screen overlay.
   */
  prunePixelOnlyBrushAfterResize: (chart: EChartsSelectionInstance) => void
}

const EMPTY_SELECTION: EChartsSelectionState = {
  selected: [],
  areas: [],
}
const EMPTY_SELECTION_JSON = JSON.stringify({ selection: EMPTY_SELECTION })

/**
 * Mark browser adjustments to a Python selection so the backend updates the
 * value without calling ``on_select``. Otherwise, charts that set each other's
 * selections in callbacks could loop.
 */
function toHitReportJson(json: string): string {
  // Extends the JSON text, so that large selections are serialized only once.
  return `${json.slice(0, -1)},"is_hit_report":true}`
}

/**
 * Dispatch a native ``select``/``unselect`` action for each persisted point
 * entry. Used to re-apply (``select``) or clear (``unselect``) the visible point
 * selection after an option-replacing ``setOption`` or a remount.
 *
 * Skips entries whose data type the series doesn't have, such as an edge after
 * the chart changed from a graph to a treemap. ECharts throws for them and then
 * ignores all later updates of the chart.
 */
function dispatchPointSelection(
  chart: EChartsSelectionInstance,
  entries: SelectedEntry[],
  action: "select" | "unselect"
): void {
  const model = (chart as ModelReader).getModel?.()
  for (const entry of entries) {
    if (
      model &&
      !isNullOrEmptyString(entry.dataType) &&
      !model.getSeriesByIndex(entry.seriesIndex)?.getData(entry.dataType)
    ) {
      continue
    }
    try {
      chart.dispatchAction({
        type: action,
        seriesIndex: entry.seriesIndex,
        dataIndex: entry.dataIndex,
        ...(isNullOrEmptyString(entry.dataType)
          ? {}
          : { dataType: entry.dataType }),
      })
    } catch (error) {
      LOG.warn(`Failed to ${action} persisted point selection`, error)
    }
  }
}

/** Draw brush areas, or clear them when ``areas`` is empty. */
function dispatchBrush(
  chart: EChartsSelectionInstance,
  brush: { brushIndex?: number; areas?: BrushSelection["areas"] }
): void {
  try {
    chart.dispatchAction({ type: "brush", ...brush })
  } catch (error) {
    LOG.warn("Failed to update brush areas", error)
  }
}

/**
 * Hook that wires ECharts native and brush selection events into Streamlit's
 * widget-state mechanism. Modeled on
 * ``useVegaLiteSelections``.
 *
 * Streamlit does not inject any selection config into the option: when
 * ``on_select`` is active, we listen for whatever selections the user has
 * enabled in their spec (``selectedMode`` on a series, a ``brush`` component)
 * and return them. This keeps the option untouched and works uniformly across
 * chart types.
 */
export function useEChartsSelections(
  element: EChartsChartProto,
  widgetMgr: WidgetStateManager,
  fragmentId?: string,
  disabled = false,
  parsedOptionInput?: Record<string, unknown> | null
): UseEChartsSelectionsOutput {
  const chartId = element.id
  const formId = element.formId

  // Bind/emit gate: proto says this is a selection widget *and* the host
  // is not disabled. Distinct from ``element.selectionActivated``, which
  // restore, cursor defaults, and the disabled overlay still use so a
  // disconnected widget keeps its highlight.
  const isSelectionActivated = element.selectionActivated && !disabled
  const parsedOption = useMemo(
    () =>
      parsedOptionInput !== undefined
        ? parsedOptionInput
        : parseOptionSpec(element.spec),
    [parsedOptionInput, element.spec]
  )
  // Keep the parsed spec in a ref so bind/prune callbacks stay stable across
  // data-only updates (keyed live data, fragment reruns). Rebinding would
  // cancel a pending debounce and drop the widget write.
  const parsedOptionRef = useRef(parsedOption)
  // A layout effect runs before the chart's passive effects, so prune and the
  // bound handlers never read a stale spec.
  useLayoutEffect(() => {
    parsedOptionRef.current = parsedOption
  }, [parsedOption])

  const { scriptRunId, scriptRunState, fragmentIdsThisRun } =
    useContext(ScriptRunContext)
  const runFragmentId =
    fragmentIdsThisRun.length === 1 ? fragmentIdsThisRun[0] : undefined

  // Tracks the current script run for the restore rerun guard:
  // - A ref keeps ``restoreSelection`` (and the bound handlers) stable across
  //   runs.
  // - Layout effects run before the option effects that restore, so the first
  //   selection chart of a new run records it as the run that follows a
  //   restore rerun request.
  // - Runs before the element effect below so ``scriptRunIdRef.current``
  //   already holds this run's ID when recording ``setInRunId``.
  const scriptRunIdRef = useRef(scriptRunId)
  useLayoutEffect(() => {
    scriptRunIdRef.current = scriptRunId
    if (!chartId || !element.selectionActivated) {
      return
    }
    const rerun = restoreReruns.get(widgetMgr)
    if (
      rerun !== undefined &&
      rerun.nextRunId === undefined &&
      rerun.requestedInRunId !== scriptRunId
    ) {
      restoreReruns.set(widgetMgr, { ...rerun, nextRunId: scriptRunId })
    }
  }, [chartId, element.selectionActivated, scriptRunId, widgetMgr])

  // Record a selection from Python as soon as its message arrives, even before
  // a chart instance exists (for example, in an unopened tab), because later
  // messages don't repeat it. A layout effect runs before the passive effects
  // that draw it.
  const elementRef = useRef(element)
  useLayoutEffect(() => {
    elementRef.current = element
    if (!chartId || !element.selectionActivated) {
      return
    }
    const { selectionState, selectionDefault } = element
    const isFirstRender =
      widgetMgr.getElementState<boolean>(
        chartId,
        SELECTION_WIDGET_INITIALIZED_KEY
      ) !== true
    widgetMgr.setElementState(chartId, SELECTION_WIDGET_INITIALIZED_KEY, true)

    let selection: string | null | undefined
    if (
      !isNullOrEmptyString(selectionState) &&
      !acceptedSelectionElements.has(element)
    ) {
      acceptedSelectionElements.add(element)
      selection = selectionState
    } else if (isFirstRender) {
      selection = selectionDefault
    }
    if (isNullOrEmptyString(selection)) {
      return
    }
    widgetMgr.setElementState(chartId, UNDRAWN_SELECTION_STATE_KEY, {
      json: selection,
      runFragmentId,
      setInRunId: scriptRunIdRef.current,
    } satisfies UndrawnSelection)
    const update = { formId, fragmentId, fromUser: false }
    widgetMgr.setStringValue(chartId, selection, update)
    if (widgetMgr.getStringValue({ id: chartId, formId }) !== selection) {
      // An unsubmitted form value would otherwise replace this one on submit.
      widgetMgr.setStringValue(chartId, selection, {
        ...update,
        fromUser: true,
      })
    }
  }, [element, chartId, formId, fragmentId, runFragmentId, widgetMgr])

  // Returns the bound chart to ``selectionDefault``, or clears its selection.
  const resetBoundSelectionRef = useRef<(() => void) | null>(null)
  // Drops a user gesture that is not written yet, so it can't replace a newer
  // selection from Python.
  const cancelPendingSelectionRef = useRef<(() => void) | null>(null)
  // True while Streamlit dispatches selection actions or re-themes the chart
  // (restore, clear, resize prune, `setTheme`). The bound handlers ignore the
  // events ECharts fires meanwhile, so they don't commit as user gestures or
  // make a data-only rerun loop.
  const isRestoringRef = useRef(false)
  const latestNativeSelectionRef = useRef<SelectedEntry[]>([])
  const latestBrushSelectionRef = useRef<BrushSelection[]>([])
  const committedBrushSelectionRef = useRef<BrushSelection[]>([])
  const flushPendingBrushForSubmitRef = useRef<(() => boolean) | null>(null)

  const widgetInfo: WidgetInfo = useMemo(
    () => ({ id: chartId, formId }),
    [chartId, formId]
  )

  // Allow one matching user commit when an automatic update stored the value
  // without notifying Python. Identical user writes stay skipped.
  const pendingUserRerunRef = useRef(false)
  // Set while a stored hit report still needs a rerun to reach the app.
  const unsentHitReportRef = useRef<{
    runFragmentId?: string
    setInRunId?: string
  } | null>(null)

  const writeSelection = useCallback(
    (selection: EChartsSelectionState, fromUser = true): void => {
      const json = JSON.stringify({ selection })
      // Skip no-op updates to avoid needless reruns. A user commit still
      // goes out when the matching selection was stored without a rerun.
      const currentValue = widgetMgr.getStringValue(widgetInfo)
      const sameValue =
        currentValue === json ||
        currentValue === toHitReportJson(json) ||
        (currentValue === undefined && json === EMPTY_SELECTION_JSON)
      if (sameValue && !(fromUser && pendingUserRerunRef.current)) {
        return
      }
      pendingUserRerunRef.current = !fromUser
      unsentHitReportRef.current = null
      widgetMgr.setStringValue(widgetInfo.id, json, {
        formId: widgetInfo.formId,
        fragmentId,
        fromUser,
      })
    },
    [widgetMgr, widgetInfo, fragmentId]
  )

  const configureSelectionOption = useCallback(
    (option: EChartsOptionObject): EChartsOptionObject => {
      // Gate the cursor default on the proto flag, not ``isSelectionActivated``.
      // Folding in ``disabled`` would rewrite the option on disconnect and
      // replay the entry animation.
      if (!element.selectionActivated) {
        // Display-only charts aren't clickable, so don't imply it via the
        // default "pointer" cursor on series items.
        return withDefaultSeriesCursor(option)
      }
      // Selection widgets are left untouched: the user configures selection in
      // their own spec (`selectedMode`, `brush`); we only listen and report.
      return option
    },
    [element.selectionActivated]
  )

  /**
   * Claim a rerun for a selection that changed without a user gesture, so the
   * app reads the items the chart now highlights. Returns ``false`` when the
   * caller must store the value without a rerun:
   * - The current run follows the previous claim of any chart (see
   *   ``RestoreRerun``), unless ``allowDeferred`` is set for a first draw of an
   *   undrawn programmatic selection from an earlier run.
   * - The widget is disabled.
   * - The chart is in a form, where the value waits for submit.
   */
  const claimSelectionRerun = useCallback(
    (allowDeferred = false): boolean => {
      const runId = scriptRunIdRef.current
      const canRerun =
        isSelectionActivated &&
        !formId &&
        (allowDeferred || restoreReruns.get(widgetMgr)?.nextRunId !== runId)
      if (canRerun) {
        restoreReruns.set(widgetMgr, { requestedInRunId: runId })
      }
      return canRerun
    },
    [isSelectionActivated, formId, widgetMgr]
  )

  const isScriptRunningRef = useRef(false)
  useLayoutEffect(() => {
    isScriptRunningRef.current =
      scriptRunState !== ScriptRunState.NOT_RUNNING &&
      scriptRunState !== ScriptRunState.COMPILATION_ERROR
  }, [scriptRunState])

  /**
   * Rerun the app with a stored hit report once no script is running. A rerun
   * during the run that set the selection would stop it before it sends the
   * widgets below the chart, and values set for them would be lost. Waiting
   * also lets one rerun cover all charts of that run. The rerun has the scope
   * of that run, because the charts can be in different fragments.
   */
  const sendHitReport = useCallback((): void => {
    const unsentHitReport = unsentHitReportRef.current
    if (!unsentHitReport || isScriptRunningRef.current) {
      return
    }
    unsentHitReportRef.current = null
    const report = widgetMgr.getStringValue(widgetInfo)
    // An undrawn selection is drawn only once, so its first draw in a later run
    // (for example, when the user opens a tab) can claim a rerun without looping.
    const isDeferredFromPriorRun =
      unsentHitReport.setInRunId !== undefined &&
      unsentHitReport.setInRunId !== scriptRunIdRef.current
    if (report !== undefined && claimSelectionRerun(isDeferredFromPriorRun)) {
      pendingUserRerunRef.current = false
      widgetMgr.setStringValue(chartId, report, {
        formId,
        fragmentId: unsentHitReport.runFragmentId,
        fromUser: true,
      })
    }
  }, [chartId, claimSelectionRerun, formId, widgetInfo, widgetMgr])

  useEffect(() => {
    sendHitReport()
  }, [scriptRunState, sendHitReport])

  /**
   * Replace the chart's selection with one from Python and store the result.
   * Inside a form, a form reset or a browser adjustment, such as the items
   * under an area, waits in the form's pending values until submit.
   */
  const applySelection = useCallback(
    (
      chart: EChartsSelectionInstance,
      {
        json,
        runFragmentId: reportFragmentId,
        setInRunId,
        isFormReset = false,
      }: UndrawnSelection
    ): void => {
      const requested = (
        JSON.parse(json) as { selection: EChartsSelectionState }
      ).selection
      const resolvedOption = resolveSelectionOption(
        parsedOptionRef.current,
        chart
      )
      // Point updates stay on the parsed spec to avoid cloning getOption().
      // Brush areas need ECharts' resolved option so getBrushBinding sees
      // implicit default grids that the user's spec omitted.
      const liveOption =
        requested.areas.length > 0 &&
        resolvedOption === parsedOptionRef.current
          ? resolveSelectionOption(null, chart)
          : resolvedOption
      const { points, brushes } = parseProgrammaticSelection(
        requested,
        liveOption
      )
      cancelPendingSelectionRef.current?.()

      let nativeSelection: SelectedEntry[] = []
      let brushSelection: BrushSelection[] = []
      const captureNative = (raw: unknown): void => {
        nativeSelection = normalizeNativeSelection(
          nativeSelection,
          raw as SelectChangedParams,
          () => resolvedOption
        )
      }
      const captureHitTest = (raw: unknown): void => {
        brushSelection = (raw as BrushSelectedParams).batch ?? []
      }
      const shouldUpdateBrushes = hasBrushComponent(chart)
      isRestoringRef.current = true
      try {
        dispatchPointSelection(
          chart,
          widgetMgr.getElementState<SelectedEntry[]>(
            chartId,
            SELECTED_POINTS_STATE_KEY
          ) ?? [],
          "unselect"
        )
        if (shouldUpdateBrushes) {
          chart.on("brushSelected", captureHitTest)
          const scheduledHitTest = brushSelectDispatcher(chart)
          runWithSynchronousBrushHitTest(chart, () => {
            // Without a ``brushIndex``, this clears the areas of every brush.
            dispatchBrush(chart, { areas: [] })
            for (const [brushIndex, areas] of brushes) {
              dispatchBrush(chart, { brushIndex, areas })
            }
          })
          scheduledHitTest?.clear?.()
        }
        // A returned selection lists brushed items too. Selecting those would
        // keep them selected after the user moves the brush away.
        chart.on("selectchanged", captureNative)
        dispatchPointSelection(
          chart,
          excludeBrushHits(points, brushSelection),
          "select"
        )
      } finally {
        isRestoringRef.current = false
        if (shouldUpdateBrushes) {
          chart.off("brushSelected", captureHitTest)
        }
        chart.off("selectchanged", captureNative)
      }

      latestNativeSelectionRef.current = nativeSelection
      latestBrushSelectionRef.current = brushSelection
      committedBrushSelectionRef.current = brushSelection
      widgetMgr.setElementState(
        chartId,
        SELECTED_POINTS_STATE_KEY,
        nativeSelection
      )
      widgetMgr.setElementState(
        chartId,
        BRUSH_SELECTION_STATE_KEY,
        brushSelection
      )

      const applied = buildSelectionState(
        resolvedOption,
        nativeSelection,
        brushSelection
      )
      // Python already holds the requested value, so only a difference, such as
      // the items under a new area, needs a report.
      const isAsRequested = selectionsMatchForHitReport(applied, requested)
      const nextJson = isAsRequested
        ? JSON.stringify({ selection: requested })
        : toHitReportJson(JSON.stringify({ selection: applied }))
      const isHitReport = !isAsRequested && !isFormReset
      pendingUserRerunRef.current = isHitReport
      unsentHitReportRef.current = isHitReport
        ? { runFragmentId: reportFragmentId, setInRunId }
        : null
      // Inside a form, keep the Python-requested selection in committed state
      // and hold browser-computed adjustments (and form resets) in pending form
      // state until submit.
      const update = {
        formId,
        fragmentId,
        fromUser: isFormReset || (isHitReport && Boolean(formId)),
      }
      widgetMgr.setStringValue(chartId, nextJson, update)
      if (widgetMgr.getStringValue(widgetInfo) !== nextJson) {
        // An unsubmitted form value would otherwise replace this one on submit.
        widgetMgr.setStringValue(chartId, nextJson, {
          ...update,
          fromUser: true,
        })
      }
      sendHitReport()
    },
    [chartId, formId, fragmentId, sendHitReport, widgetInfo, widgetMgr]
  )

  const applyProgrammaticSelection = useCallback(
    (chart: EChartsSelectionInstance): boolean => {
      if (!chartId || !elementRef.current.selectionActivated) {
        return false
      }
      const undrawnSelection = widgetMgr.getElementState<UndrawnSelection>(
        chartId,
        UNDRAWN_SELECTION_STATE_KEY
      )
      if (!undrawnSelection) {
        return false
      }
      widgetMgr.deleteElementState(chartId, UNDRAWN_SELECTION_STATE_KEY)
      applySelection(chart, undrawnSelection)
      return true
    },
    [applySelection, chartId, widgetMgr]
  )

  const restoreSelection = useCallback(
    (chart: EChartsSelectionInstance): void => {
      if (applyProgrammaticSelection(chart)) {
        return
      }
      // Keyed display-only charts also have an element ID (CSS class + remount
      // identity). Restoring against that ID would re-apply leftover widget
      // state after ``on_select`` is turned off, with no handlers bound to
      // clear the highlight. Gate on the proto flag, not ``isSelectionActivated``:
      // a disabled selection widget (host-disabled inputs or a dropped
      // connection) still needs its overlay put back after ``setOption``
      // clears native select/brush.
      if (!chartId || !element.selectionActivated) {
        return
      }
      const selectedPoints = widgetMgr.getElementState<SelectedEntry[]>(
        chartId,
        SELECTED_POINTS_STATE_KEY
      )
      const nativeSelection = Array.isArray(selectedPoints)
        ? selectedPoints
        : []
      const brushSelection = widgetMgr.getElementState<BrushSelection[]>(
        chartId,
        BRUSH_SELECTION_STATE_KEY
      )
      const brushesToRestore = Array.isArray(brushSelection)
        ? brushSelection.filter(brush => (brush.areas ?? []).length > 0)
        : []
      const hasBrushesToRestore = brushesToRestore.length > 0
      // A brush is a region, so with new data it selects whichever points now
      // fall inside it. Capture the hit-test of the redrawn areas.
      let redrawnBrushHits: BrushSelection[] | undefined
      const captureHitTest = (raw: unknown): void => {
        redrawnBrushHits = (raw as BrushSelectedParams).batch ?? []
      }
      // Capture the pending throttled hit-test before the restore replaces it,
      // so it can be cancelled: it holds a pre-restore snapshot.
      const scheduledHitTest = hasBrushesToRestore
        ? brushSelectDispatcher(chart)
        : undefined
      if (hasBrushesToRestore) {
        chart.on("brushSelected", captureHitTest)
      }
      isRestoringRef.current = true
      try {
        // Re-apply natively selected points (an option-replacing setOption clears
        // the select state), then re-draw persisted brush areas.
        dispatchPointSelection(chart, nativeSelection, "select")
        runWithSynchronousBrushHitTest(chart, () => {
          for (const brush of brushesToRestore) {
            dispatchBrush(chart, {
              brushIndex: brush.brushIndex,
              areas: brush.areas,
            })
          }
        })
      } finally {
        isRestoringRef.current = false
        if (hasBrushesToRestore) {
          chart.off("brushSelected", captureHitTest)
        }
      }

      // Keep the persisted brush when no area was redrawn or ECharts delivered
      // no hit-test.
      if (redrawnBrushHits === undefined || !Array.isArray(brushSelection)) {
        return
      }
      scheduledHitTest?.clear?.()
      const resolvedOption = resolveSelectionOption(
        parsedOptionRef.current,
        chart
      )
      if (
        isEqual(
          buildSelectionState(resolvedOption, [], redrawnBrushHits),
          buildSelectionState(resolvedOption, [], brushSelection)
        )
      ) {
        return
      }
      // Store the new brush hits even when the union with clicked points is
      // unchanged, so a later click doesn't emit the previous hits.
      latestBrushSelectionRef.current = redrawnBrushHits
      committedBrushSelectionRef.current = redrawnBrushHits
      widgetMgr.setElementState(
        chartId,
        BRUSH_SELECTION_STATE_KEY,
        redrawnBrushHits
      )
      const nextSelection = buildSelectionState(
        resolvedOption,
        nativeSelection,
        redrawnBrushHits
      )
      if (
        isEqual(
          nextSelection,
          buildSelectionState(resolvedOption, nativeSelection, brushSelection)
        )
      ) {
        return
      }
      // Inside a form, the write waits in the pending dict for submit.
      const fromUser = claimSelectionRerun() || Boolean(formId)
      writeSelection(nextSelection, fromUser)
    },
    [
      applyProgrammaticSelection,
      chartId,
      claimSelectionRerun,
      formId,
      element.selectionActivated,
      widgetMgr,
      writeSelection,
    ]
  )

  const runWithoutSelectionEvents = useCallback((run: () => void): void => {
    isRestoringRef.current = true
    try {
      run()
    } finally {
      isRestoringRef.current = false
    }
  }, [])

  const clearSelection = useCallback(
    (chart: EChartsSelectionInstance | null): void => {
      if (chart) {
        // Programmatic unselect/brush-clear fire the same events as a user
        // gesture. Suppress the emit so we write empty once via this path.
        isRestoringRef.current = true
        try {
          dispatchBrush(chart, { areas: [] })
          // Deselect any natively selected points as well.
          const selectedPoints = chartId
            ? widgetMgr.getElementState<SelectedEntry[]>(
                chartId,
                SELECTED_POINTS_STATE_KEY
              )
            : undefined
          if (Array.isArray(selectedPoints)) {
            dispatchPointSelection(chart, selectedPoints, "unselect")
          }
        } finally {
          isRestoringRef.current = false
        }
      }
      if (chartId) {
        widgetMgr.setElementState(chartId, BRUSH_SELECTION_STATE_KEY, [])
        widgetMgr.setElementState(chartId, SELECTED_POINTS_STATE_KEY, [])
      }
      writeSelection(EMPTY_SELECTION)
    },
    [chartId, widgetMgr, writeSelection]
  )

  const onFormCleared = useCallback((): void => {
    // Match Plotly/Vega/basic widgets: ``fromUser: true`` writes into the
    // form's pending dict. Python keeps the last submitted selection until
    // the next submit.
    if (resetBoundSelectionRef.current) {
      resetBoundSelectionRef.current()
      return
    }
    // No chart is bound yet, so only the stored selection changes. This also
    // replaces a selection from Python that still waits to be drawn.
    const { selectionDefault } = elementRef.current
    if (isNullOrEmptyString(selectionDefault)) {
      widgetMgr.deleteElementState(chartId, UNDRAWN_SELECTION_STATE_KEY)
      clearSelection(null)
    } else {
      widgetMgr.setElementState(chartId, UNDRAWN_SELECTION_STATE_KEY, {
        json: selectionDefault,
        isFormReset: true,
      } satisfies UndrawnSelection)
      widgetMgr.setStringValue(chartId, selectionDefault, {
        formId,
        fragmentId,
        fromUser: true,
      })
    }
  }, [chartId, clearSelection, formId, fragmentId, widgetMgr])

  const prunePixelOnlyBrushAfterResize = useCallback(
    (chart: EChartsSelectionInstance): void => {
      // Gate on the proto flag, not ``isSelectionActivated``. A host-disabled
      // or disconnected widget still records ``lastPositiveSizeRef``, so
      // skipping prune here would consume the size change and leave
      // pixel-only overlays (and mixed-brush hit indices) stale.
      if (!chartId || !element.selectionActivated) {
        return
      }
      const current = widgetMgr.getElementState<BrushSelection[]>(
        chartId,
        BRUSH_SELECTION_STATE_KEY
      )
      if (!Array.isArray(current)) {
        return
      }
      const pruned = prunePixelOnlyBrushAreas(current)
      if (isEqual(pruned, current)) {
        return
      }
      latestBrushSelectionRef.current = pruned
      committedBrushSelectionRef.current = pruned
      widgetMgr.setElementState(chartId, BRUSH_SELECTION_STATE_KEY, pruned)
      const nativeSelection = widgetMgr.getElementState<SelectedEntry[]>(
        chartId,
        SELECTED_POINTS_STATE_KEY
      )
      // Captured before the hit-test replaces the dispatcher. A callback the
      // user's throttle scheduled earlier still holds a pre-prune snapshot.
      const scheduledHitTest = brushSelectDispatcher(chart)
      // A disabled widget has no bound handlers, so listen for the hit-test
      // here. When a component mixed coord + pixel-only areas, it rebuilds
      // ``selected`` from the remaining areas.
      const captureHitTest = (raw: unknown): void => {
        latestBrushSelectionRef.current =
          (raw as BrushSelectedParams).batch ?? []
      }
      chart.on("brushSelected", captureHitTest)
      // Programmatic ``brush`` dispatches would otherwise re-enter the bound
      // handlers (empty snapshots look like toolbox-clear). Restore-style
      // suppression keeps resize from emitting a user rerun. The synchronous
      // hit-test delivers ``brushSelected`` inside this guard, whatever
      // throttle the spec configures.
      isRestoringRef.current = true
      try {
        runWithSynchronousBrushHitTest(chart, () => {
          for (const brush of current) {
            const nextAreas =
              pruned.find(item => item.brushIndex === brush.brushIndex)
                ?.areas ?? []
            dispatchBrush(chart, {
              brushIndex: brush.brushIndex,
              areas: nextAreas,
            })
          }
        })
      } finally {
        isRestoringRef.current = false
        chart.off("brushSelected", captureHitTest)
      }
      // A test fake that fires no events keeps the locally pruned copy.
      const nextBrush = latestBrushSelectionRef.current
      if (nextBrush !== pruned) {
        scheduledHitTest?.clear?.()
        committedBrushSelectionRef.current = nextBrush
        widgetMgr.setElementState(
          chartId,
          BRUSH_SELECTION_STATE_KEY,
          nextBrush
        )
      }
      // Inside a form, route through the pending dict so resize does not
      // commit a new value without submit. Outside a form, ``fromUser:
      // false`` updates committed state without a user rerun.
      writeSelection(
        buildSelectionState(
          resolveSelectionOption(parsedOptionRef.current, chart),
          Array.isArray(nativeSelection) ? nativeSelection : [],
          nextBrush
        ),
        Boolean(formId)
      )
    },
    [chartId, formId, element.selectionActivated, widgetMgr, writeSelection]
  )

  const bindSelections = useCallback(
    (chart: EChartsSelectionInstance): (() => void) => {
      if (!isSelectionActivated) {
        // Display-only charts bind nothing. A disabled selection widget still
        // re-applies persisted overlay so in-chart edits cannot leak.
        if (element.selectionActivated) {
          restoreSelection(chart)
        }
        return () => {}
      }

      // Native and brush selection are independent ECharts channels. Cache their
      // full snapshots separately, then expose a deterministic grouped union.
      latestNativeSelectionRef.current = []
      let pendingBrushEnd: BrushEndParams | undefined
      latestBrushSelectionRef.current = []
      committedBrushSelectionRef.current = []

      // Seed both channels so an interaction after a remount cannot drop the
      // other channel's restored state.
      if (chartId) {
        const persistedPoints = widgetMgr.getElementState<SelectedEntry[]>(
          chartId,
          SELECTED_POINTS_STATE_KEY
        )
        if (Array.isArray(persistedPoints)) {
          latestNativeSelectionRef.current = persistedPoints
        }

        const persistedBrushSelection = widgetMgr.getElementState<
          BrushSelection[]
        >(chartId, BRUSH_SELECTION_STATE_KEY)
        if (Array.isArray(persistedBrushSelection)) {
          latestBrushSelectionRef.current = persistedBrushSelection
          committedBrushSelectionRef.current = persistedBrushSelection
        }
      }

      // One ``getOption()`` per event: native graph reconstruction and the
      // widget write both need the resolved series, and media/timeline
      // variants can make that call non-trivial.
      let resolvedOptionForEvent: Record<string, unknown> | null | undefined
      const resolveLiveOption = (): Record<string, unknown> | null => {
        if (resolvedOptionForEvent === undefined) {
          resolvedOptionForEvent = resolveSelectionOption(
            parsedOptionRef.current,
            chart
          )
        }
        return resolvedOptionForEvent
      }
      const beginSelectionEvent = (): void => {
        resolvedOptionForEvent = undefined
      }

      const emitSelectionNow = (): void => {
        writeSelection(
          buildSelectionState(
            resolveLiveOption(),
            latestNativeSelectionRef.current,
            committedBrushSelectionRef.current
          )
        )
      }
      // Forms submit the current widget values immediately. Debouncing would
      // race a fast submit and drop the selection.
      const emitSelectionDebounced = debounce(
        emitSelectionNow,
        DEBOUNCE_TIME_MS
      )
      const emitSelection = formId ? emitSelectionNow : emitSelectionDebounced

      const commitBrushSelection = (): void => {
        committedBrushSelectionRef.current = latestBrushSelectionRef.current
        pendingBrushEnd = undefined
        if (chartId) {
          widgetMgr.setElementState(
            chartId,
            BRUSH_SELECTION_STATE_KEY,
            latestBrushSelectionRef.current
          )
        }
        emitSelection()
      }

      /**
       * Commit a finished brush whose throttled ``brushSelected`` has not
       * arrived yet. Returns ``false`` when the hit-test published no
       * matching indices.
       */
      const flushPendingBrush = (): boolean => {
        if (!pendingBrushEnd) {
          return true
        }
        const pending = pendingBrushEnd
        const existing = findBrushSelectionForEnd(
          latestBrushSelectionRef.current,
          pending
        )
        // Captured before the hit-test replaces the dispatcher. The in-flight
        // callback still closes over the previous snapshot.
        const scheduledHitTest = brushSelectDispatcher(chart)
        // Hit-test the finished areas synchronously. Otherwise the throttled
        // ``brushSelected`` may not have arrived yet: submit would pair the
        // new areas with the previous indices (the late event would only
        // update the next pending form value, not the submitted one), and
        // unbinding would drop the gesture.
        const brushTarget: Record<string, unknown> = {}
        if (typeof existing?.brushIndex === "number") {
          brushTarget.brushIndex = existing.brushIndex
        } else if (pending.brushId !== undefined) {
          brushTarget.brushId = pending.brushId
        }
        try {
          runWithSynchronousBrushHitTest(chart, () => {
            chart.dispatchAction({
              type: "brush",
              ...brushTarget,
              areas: pending.areas ?? [],
            })
          })
        } catch (error) {
          LOG.warn("Failed to hit-test the pending brush snapshot", error)
        }
        // ``commitBrushSelection`` clears ``pendingBrushEnd`` when the
        // hit-test published matching indices.
        if (pendingBrushEnd !== pending) {
          scheduledHitTest?.clear?.()
          return true
        }
        return false
      }

      const flushPendingBrushForSubmit = (): boolean => {
        if (flushPendingBrush()) {
          return true
        }
        // The hit-test did not publish indices. Refuse the submit so the
        // in-flight snapshot can fill the pending value; the next submit
        // sends that instead of the previous indices.
        LOG.warn("Form submit is waiting for the final brush hit indices")
        return false
      }
      flushPendingBrushForSubmitRef.current = flushPendingBrushForSubmit

      const handleSelectChanged = (raw: unknown): void => {
        beginSelectionEvent()
        if (isRestoringRef.current) {
          return
        }
        const params = raw as SelectChangedParams
        const selected = normalizeNativeSelection(
          latestNativeSelectionRef.current,
          params,
          resolveLiveOption
        )
        latestNativeSelectionRef.current = selected
        // Persist the dispatchable native selection so it can be re-applied
        // visually after an option-replacing setOption or a remount.
        if (chartId) {
          widgetMgr.setElementState(
            chartId,
            SELECTED_POINTS_STATE_KEY,
            selected
          )
        }
        emitSelection()
      }

      const handleBrushSelected = (raw: unknown): void => {
        beginSelectionEvent()
        const params = raw as BrushSelectedParams
        latestBrushSelectionRef.current = params.batch ?? []
        if (isRestoringRef.current) {
          return
        }

        // Toolbox clear emits a full snapshot with one empty-area placeholder
        // per brush component, but no brushEnd.
        if (hasNoBrushAreas(latestBrushSelectionRef.current)) {
          commitBrushSelection()
          return
        }

        // With throttling, the final brush snapshot can arrive after brushEnd.
        if (
          pendingBrushEnd &&
          brushEndMatchesSelection(
            latestBrushSelectionRef.current,
            pendingBrushEnd
          )
        ) {
          commitBrushSelection()
        }
      }

      let polygonJustCompleted = false
      let deferredClearTimer: ReturnType<typeof setTimeout> | undefined

      const handleBrushEnd = (raw: unknown): void => {
        beginSelectionEvent()
        const params = raw as BrushEndParams
        const areas = params.areas ?? []
        // Completing a lasso may be a double-click on zrender, but ECharts 6
        // also finishes a drag-drawn polygon on mouseup with no paired
        // ``dblclick``. Arm a consume-once flag for same-turn pairing, and
        // expire it at the end of this turn when no deferred clear is pending.
        // Only a *new* polygon arms this: with the polygon tool still active,
        // double-clicking on top of a finished lasso re-commits the same
        // areas, and re-arming on that would make the lasso impossible to
        // clear.
        const committedBrush = findBrushSelectionForEnd(
          committedBrushSelectionRef.current,
          params
        )
        const areasChanged = !brushAreasEqual(
          committedBrush?.areas ?? [],
          areas
        )
        if (
          !isRestoringRef.current &&
          areasChanged &&
          areas.some(area => area.brushType === "polygon")
        ) {
          polygonJustCompleted = true
          // Expire at the end of this turn unless a deferred dblclick is
          // already waiting to pair with this brushEnd. setTimeout(0) keeps
          // that pairing FIFO with handleDoubleClick's deferred clear.
          // eslint-disable-next-line eslint-core/no-restricted-globals -- Coalesce with zr dblclick; not a React render timer.
          setTimeout(() => {
            if (deferredClearTimer === undefined) {
              polygonJustCompleted = false
            }
          }, 0)
        }
        if (isRestoringRef.current) {
          return
        }

        if (
          brushEndMatchesSelection(latestBrushSelectionRef.current, params)
        ) {
          commitBrushSelection()
        } else {
          // brushEnd contains only one component's areas. Wait for the
          // correlated full snapshot, regardless of its configured throttle.
          pendingBrushEnd = params
        }
      }

      const cancelPendingSelection = (): void => {
        emitSelectionDebounced.cancel()
        pendingBrushEnd = undefined
      }
      cancelPendingSelectionRef.current = cancelPendingSelection

      const clearBoundSelection = (): void => {
        cancelPendingSelection()
        latestNativeSelectionRef.current = []
        latestBrushSelectionRef.current = []
        committedBrushSelectionRef.current = []
        clearSelection(chart)
      }

      const resetBoundSelection = (): void => {
        const { selectionDefault } = elementRef.current
        if (isNullOrEmptyString(selectionDefault)) {
          clearBoundSelection()
        } else {
          applySelection(chart, { json: selectionDefault, isFormReset: true })
        }
      }
      resetBoundSelectionRef.current = resetBoundSelection

      const handleDoubleClick = (): void => {
        if (deferredClearTimer !== undefined) {
          clearTimeout(deferredClearTimer)
        }
        // Defer so a polygon-complete ``brushEnd`` on the same double-click is
        // recorded first, regardless of which zr listener runs first.
        // eslint-disable-next-line eslint-core/no-restricted-globals -- Coalesce zr dblclick with ECharts polygon brushEnd; not a React render timer.
        deferredClearTimer = setTimeout(() => {
          deferredClearTimer = undefined
          // Ignore only the double-click that completed a polygon.
          if (polygonJustCompleted) {
            polygonJustCompleted = false
            return
          }
          clearBoundSelection()
        }, 0)
      }

      // Bind all selection listeners: point selection (`selectchanged`) fires
      // only if the user's spec sets `selectedMode`, and brush events fire only
      // if the spec has a `brush` component, so unused listeners are harmless.
      chart.on("selectchanged", handleSelectChanged)
      chart.on("brushSelected", handleBrushSelected)
      chart.on("brushEnd", handleBrushEnd)
      // Double-click clears the selection. It binds on the underlying zrender
      // layer rather than the chart, because `chart.on("dblclick")` only fires
      // for clicks that land on a data item — never on empty canvas or on the
      // cover that a brushed region draws over the chart, which are exactly the
      // spots users double-click to clear a box or lasso.
      const zr = chart.getZr()
      zr.on("dblclick", handleDoubleClick)

      return () => {
        // A rebind (disconnect, fragment change) inside the user's brush
        // throttle would drop a finished gesture whose ``brushSelected`` has
        // not arrived yet. Hit-test it while the handlers are still bound. A
        // fully torn-down chart is already disposed and cannot hit-test.
        if (!chart.isDisposed()) {
          flushPendingBrush()
        }
        // Flush a pending write even if the instance is already disposed —
        // the widget value does not need the chart. Cancel would drop it.
        emitSelectionDebounced.flush()
        if (deferredClearTimer !== undefined) {
          clearTimeout(deferredClearTimer)
        }
        if (resetBoundSelectionRef.current === resetBoundSelection) {
          resetBoundSelectionRef.current = null
        }
        if (cancelPendingSelectionRef.current === cancelPendingSelection) {
          cancelPendingSelectionRef.current = null
        }
        if (
          flushPendingBrushForSubmitRef.current === flushPendingBrushForSubmit
        ) {
          flushPendingBrushForSubmitRef.current = null
        }
        // The instance is disposed before this cleanup when the whole chart is
        // torn down; unbinding from a disposed instance logs a console warning.
        if (chart.isDisposed()) {
          return
        }
        chart.off("selectchanged", handleSelectChanged)
        chart.off("brushSelected", handleBrushSelected)
        chart.off("brushEnd", handleBrushEnd)
        zr.off("dblclick", handleDoubleClick)
      }
    },
    [
      isSelectionActivated,
      element.selectionActivated,
      chartId,
      formId,
      widgetMgr,
      writeSelection,
      applySelection,
      clearSelection,
      restoreSelection,
    ]
  )

  useEffect(() => {
    if (!formId || !chartId || !isSelectionActivated) {
      return
    }
    const validator = (): boolean =>
      flushPendingBrushForSubmitRef.current?.() ?? true
    widgetMgr.addFormSubmitValidator(formId, chartId, validator)
    return () => {
      widgetMgr.removeFormSubmitValidator(formId, chartId)
    }
  }, [formId, chartId, isSelectionActivated, widgetMgr])

  return {
    isSelectionActivated,
    configureSelectionOption,
    bindSelections,
    restoreSelection,
    applyProgrammaticSelection,
    runWithoutSelectionEvents,
    onFormCleared,
    prunePixelOnlyBrushAfterResize,
  }
}
