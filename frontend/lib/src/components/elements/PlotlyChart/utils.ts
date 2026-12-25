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

import type * as Plotly from "plotly.js"

import { PlotlyChart as PlotlyChartProto } from "@streamlit/protobuf"
import { isNullOrEmptyString } from "@streamlit/utils"

import type { EmotionTheme } from "~lib/theme/types"
import type { Figure as PlotlyFigureType } from "~lib/util/reactPlotlyCompat"
import { keysToSnakeCase, notNullOrUndefined } from "~lib/util/utils"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

import {
  applyStreamlitTheme,
  applyTemporaryColorLocations,
  replaceTemporaryColors,
  type TemporaryColorLocation,
} from "./CustomTheme"

// Copied and Pasted from Plotly type def
interface SelectionRange {
  x: number[]
  y: number[]
}

interface PlotlySelection extends SelectionRange {
  xref: string
  yref: string
}

/**
 * A selection shape from Plotly's selection event.
 * Can be either a box (rect) or lasso (path) selection.
 * Uses Record to allow passing to parseBoxSelection.
 */
interface PlotlySelectionShape extends Record<string, unknown> {
  type: string
  xref: string
  yref: string
  path?: string
}

/**
 * Plotly selection event as emitted at runtime. The upstream type omits
 * `selections` and marks `points` as always present.
 */
interface PlotlySelectionEventWithSelections extends Omit<
  Plotly.PlotSelectionEvent,
  "points"
> {
  points?: Plotly.PlotSelectionEvent["points"]
  selections?: PlotlySelectionShape[]
}

/**
 * Extended point data from Plotly selection events.
 * Plotly's type definitions are incomplete, so we extend PlotDatum
 * with additional properties that exist at runtime.
 */
interface PlotlySelectionPoint extends Plotly.PlotDatum {
  fullData?: unknown
  pointIndices?: number[]
  legendgroup?: string
}

function getLegendGroup(data: unknown): string | undefined {
  if (typeof data !== "object" || data === null) {
    return undefined
  }
  const { legendgroup } = data as { legendgroup?: string }
  // Omit an empty legend group.
  return isNullOrEmptyString(legendgroup) ? undefined : legendgroup
}

/**
 * Extended point data for hierarchical chart click events (treemap/sunburst).
 * These charts include additional properties not in the standard PlotDatum.
 */
interface PlotlyHierarchicalPoint extends Plotly.PlotDatum {
  id?: string
  parent?: string
  label?: string
  value?: number
  currentPath?: string
  percentRoot?: number
  percentEntry?: number
  percentParent?: number
}

interface PlotlyHeatmapOrImagePoint extends Plotly.PlotDatum {
  z?: unknown
  color?: unknown
  colormodel?: string
}

interface PlotlyHistogram2dPoint extends Plotly.PlotDatum {
  z?: unknown
  /** The [row, col] index of the clicked bin. */
  binNumber?: number[]
  /** Indices of the samples that fall into the clicked bin. */
  pointNumbers?: number[]
}

interface PlotlySankeyEndpoint {
  label?: string
  pointNumber?: number
}

interface PlotlySankeyPoint extends Plotly.PlotDatum {
  label?: string
  value?: number
  source?: PlotlySankeyEndpoint
  target?: PlotlySankeyEndpoint
}

/** A clicked point mapped into the shape of a single-point selection. */
interface ClickSelection {
  point: Record<string, unknown>
  pointIndices: number[]
}

const HEATMAP_OR_IMAGE_TRACE_TYPES = new Set(["heatmap", "image"])

/**
 * Returns the trace type of a clicked point. Sankey click points only carry
 * `trace`, while cartesian points carry `fullData` and `data`.
 */
function getTraceType(point: Plotly.PlotDatum): string | undefined {
  const { trace, fullData, data } = point as unknown as {
    trace?: { type?: string }
    fullData?: { type?: string }
    data?: { type?: string }
  }
  return trace?.type ?? fullData?.type ?? data?.type
}

/**
 * Converts typed arrays (such as image pixels read from a canvas) to plain
 * arrays, because JSON serializes typed arrays as index-keyed objects.
 */
function toPlainArray(value: unknown): unknown {
  return ArrayBuffer.isView(value)
    ? Array.from(value as unknown as ArrayLike<number>)
    : value
}

function scalarPointIndices(pointNumber: unknown): number[] {
  return typeof pointNumber === "number" ? [pointNumber] : []
}

function sankeyEndpoint(
  endpoint: PlotlySankeyEndpoint | undefined
): Record<string, unknown> | undefined {
  if (!endpoint) {
    return undefined
  }
  return {
    label: endpoint.label,
    pointNumber: endpoint.pointNumber,
  }
}

// This is the state that is sent to the backend
// This needs to be the same structure that is also defined
// in the Python code. Uses snake case to be compatible with the
// Python naming conventions.
interface PlotlyWidgetState {
  selection: {
    points: Array<Record<string, unknown>>
    point_indices: number[]
    box: PlotlySelection[]
    lasso: PlotlySelection[]
  }
}

/**
 * Serialized empty selection. Also the baseline when no selection state is
 * stored yet, because the chart does not store an initial selection.
 */
const EMPTY_SELECTION_STATE = JSON.stringify({
  selection: { points: [], point_indices: [], box: [], lasso: [] },
} satisfies PlotlyWidgetState)

/**
 * Parses an SVG path string into separate x and y coordinates.
 *
 * The function takes a single SVG path string as input. This path string should start with 'M'
 * (move to command), followed by pairs of x and y coordinates separated by commas, and optionally
 * end with 'Z' to close the path. Each pair of coordinates is separated by 'L' (line to command).
 *
 * Example Input:
 * "M4.016412414518674,8.071685352641575L4.020620725933719,7.8197516509841165Z"
 *
 * Example Output:
 * {
 *   x: [4.016412414518674, 4.020620725933719],
 *   y: [8.071685352641575, 7.8197516509841165]
 * }
 *
 * @param {string} pathData - The SVG path string to be parsed.
 * @returns {SelectionRange} An object containing two arrays: `x` for all x coordinates and `y` for all y coordinates.
 */
export function parseLassoPath(pathData: string): SelectionRange {
  if (pathData === "") {
    return {
      x: [],
      y: [],
    }
  }
  const points = pathData.replace("M", "").replace("Z", "").split("L")

  const x: number[] = []
  const y: number[] = []

  points.forEach(point => {
    const [xVal, yVal] = point.split(",").map(Number)
    x.push(xVal)
    y.push(yVal)
  })

  return { x, y }
}

/**
 * Parses a box selection object into separate x and y coordinates.
 *
 * The function takes a box selection object as input. This object should contain the following
 * fields: x0, x1, y0, y1. These fields represent the x and y coordinates of the box selection
 * in the plotly chart.
 *
 * Example Input:
 * {
 *   x0: 0.1,
 *   x1: 0.2,
 *   y0: 0.3,
 *   y1: 0.4
 * }
 *
 * Example Output:
 * {
 *   x: [0.1, 0.2],
 *   y: [0.3, 0.4]
 * }
 *
 * @param {Object} selection - The box selection object to be parsed.
 * @returns {SelectionRange} An object containing two arrays: `x` for all x coordinates and `y` for all y coordinates.
 */
export function parseBoxSelection(
  selection: Record<string, unknown>
): SelectionRange {
  const hasRequiredFields =
    "x0" in selection &&
    "x1" in selection &&
    "y0" in selection &&
    "y1" in selection

  if (!hasRequiredFields) {
    return { x: [], y: [] }
  }

  const x: number[] = [selection.x0 as number, selection.x1 as number]
  const y: number[] = [selection.y0 as number, selection.y1 as number]
  return { x, y }
}

/**
 * Apply theming to the Plotly figure.
 *
 * @param plotlyFigure The Plotly figure to apply theming to
 * @param chartTheme `"streamlit"` applies Streamlit layout defaults. Any other
 *   value, including `""` (`theme=None`), leaves layout fonts and backgrounds
 *   as authored. Both paths still resolve template color stand-ins.
 * @param theme The current theme of the app
 * @param temporaryColorLocations Stand-in color locations from the original
 *   spec, used to recolor a live figure whose stand-ins are already gone.
 * @param previousTheme The theme that last colored `plotlyFigure`. When set,
 *   a location keeps its live value if it differs from the color this theme
 *   produced, for example after an `updatemenus` restyle.
 * @returns The Plotly figure with theming applied
 */
export function applyTheming(
  plotlyFigure: PlotlyFigureType,
  chartTheme: string,
  theme: EmotionTheme,
  temporaryColorLocations: readonly TemporaryColorLocation[] = [],
  previousTheme?: EmotionTheme
): PlotlyFigureType {
  const spec = JSON.parse(
    replaceTemporaryColors(JSON.stringify(plotlyFigure), theme, chartTheme)
  ) as Record<string, unknown>
  applyTemporaryColorLocations(
    spec,
    temporaryColorLocations,
    theme,
    chartTheme,
    previousTheme
  )
  if (chartTheme === "streamlit") {
    applyStreamlitTheme(spec, theme)
  }
  return spec as unknown as PlotlyFigureType
}

/**
 * Handles the selection event from Plotly and sends the selection state to the backend.
 * The selection state is sent as a stringified JSON object.
 *
 * @param event The Plotly selection event. Plotly can emit `plotly_selected`
 *   without event data.
 * @param widgetMgr The widget manager
 * @param element The PlotlyChartProto element
 * @param fragmentId The fragment id
 */
export function handleSelection(
  event: Readonly<PlotlySelectionEventWithSelections> | undefined,
  widgetMgr: WidgetStateManager,
  element: PlotlyChartProto,
  fragmentId: string | undefined
): void {
  if (!event) {
    return
  }

  // Clicking a trace without selectable points (heatmap, histogram2d, image)
  // emits plotly_selected with an empty points array right before
  // plotly_click, which handleClickEvent maps into the selection. Committing
  // this empty selection first would cause an extra rerun. Double-click emits
  // an event without a points array, so it still clears the selection.
  if (event.points?.length === 0 && !event.selections?.length) {
    return
  }

  const selectionState: PlotlyWidgetState = {
    selection: {
      points: [],
      point_indices: [],
      box: [],
      lasso: [],
    },
  }
  // Use a set for point indices since all numbers should be unique:
  const selectedPointIndices = new Set<number>()
  const selectedBoxes: PlotlySelection[] = []
  const selectedLassos: PlotlySelection[] = []
  const selectedPoints: Array<Record<string, unknown>> = []

  const { selections, points } = event

  if (points) {
    points.forEach(function (point: PlotlySelectionPoint) {
      selectedPoints.push({
        ...point,
        legendgroup: getLegendGroup(point.data),
        // Remove data and full data as they have been deemed to be unnecessary data overhead
        data: undefined,
        fullData: undefined,
      })
      if (notNullOrUndefined(point.pointIndex)) {
        selectedPointIndices.add(point.pointIndex)
      }

      // If pointIndices is present (e.g. selection on histogram chart),
      // add all of them to the set
      if (
        notNullOrUndefined(point.pointIndices) &&
        point.pointIndices.length > 0
      ) {
        point.pointIndices.forEach((item: number) =>
          selectedPointIndices.add(item)
        )
      }
    })
  }

  if (selections) {
    selections.forEach((selection: PlotlySelectionShape) => {
      // box selection
      if (selection.type === "rect") {
        const xAndy = parseBoxSelection(selection)
        const returnSelection: PlotlySelection = {
          xref: selection.xref,
          yref: selection.yref,
          x: xAndy.x,
          y: xAndy.y,
        }
        selectedBoxes.push(returnSelection)
      }
      // lasso selection
      if (selection.type === "path" && !isNullOrEmptyString(selection.path)) {
        const xAndy = parseLassoPath(selection.path)
        const returnSelection: PlotlySelection = {
          xref: selection.xref,
          yref: selection.yref,
          x: xAndy.x,
          y: xAndy.y,
        }
        selectedLassos.push(returnSelection)
      }
    })
  }

  selectionState.selection.point_indices = Array.from(selectedPointIndices)
  selectionState.selection.points = selectedPoints.map(
    (point: Record<string, unknown>) => keysToSnakeCase(point)
  )

  selectionState.selection.box = selectedBoxes
  selectionState.selection.lasso = selectedLassos

  if (
    selectionState.selection.box.length > 0 &&
    !element.selectionMode.includes(PlotlyChartProto.SelectionMode.BOX)
  ) {
    // If box selection is not activated, we don't want
    // to send any box selection related updates to the frontend
    return
  }

  if (
    selectionState.selection.lasso.length > 0 &&
    !element.selectionMode.includes(PlotlyChartProto.SelectionMode.LASSO)
  ) {
    // If lasso selection is not activated, we don't want
    // to send any lasso selection related updates to the frontend
    return
  }

  // Plotly also emits an empty plotly_selected event on double-click, so an
  // empty selection with nothing stored yet is not a change.
  const currentSelectionState =
    widgetMgr.getStringValue(element) ?? EMPTY_SELECTION_STATE
  const newSelectionState = JSON.stringify(selectionState)
  if (currentSelectionState !== newSelectionState) {
    // Only update the widget state if it has changed
    widgetMgr.setStringValue(element.id, newSelectionState, {
      formId: element.formId,
      fragmentId,
      fromUser: true,
    })
  }
}

/**
 * Sends an empty selection state to the backend, unless nothing is selected
 * already (Plotly emits double-click and deselect events either way).
 *
 * @param widgetMgr The widget manager
 * @param element The PlotlyChartProto element
 * @param fragmentId The fragment id
 */
export function sendEmptySelection(
  widgetMgr: WidgetStateManager,
  element: PlotlyChartProto,
  fragmentId: string | undefined
): void {
  const currentSelectionState =
    widgetMgr.getStringValue(element) ?? EMPTY_SELECTION_STATE
  if (currentSelectionState === EMPTY_SELECTION_STATE) {
    return
  }

  widgetMgr.setStringValue(element.id, EMPTY_SELECTION_STATE, {
    formId: element.formId,
    fragmentId,
    fromUser: true,
  })
}

/**
 * Commits a single clicked point as the selection, unless it matches the
 * stored selection.
 */
function writeClickSelection(
  widgetMgr: WidgetStateManager,
  element: PlotlyChartProto,
  fragmentId: string | undefined,
  { point, pointIndices }: ClickSelection
): void {
  const selectionState: PlotlyWidgetState = {
    selection: {
      points: [keysToSnakeCase(point)],
      point_indices: pointIndices,
      box: [],
      lasso: [],
    },
  }

  const currentSelectionState = widgetMgr.getStringValue(element)
  const newSelectionState = JSON.stringify(selectionState)
  if (currentSelectionState !== newSelectionState) {
    widgetMgr.setStringValue(element.id, newSelectionState, {
      formId: element.formId,
      fragmentId,
      fromUser: true,
    })
  }
}

function mapHierarchicalClick(
  point: PlotlyHierarchicalPoint
): ClickSelection | undefined {
  if (point.id === undefined || point.parent === undefined) {
    return undefined
  }
  return {
    point: {
      label: point.label,
      id: point.id,
      parent: point.parent,
      value: point.value,
      currentPath: point.currentPath,
      percentRoot: point.percentRoot,
      percentEntry: point.percentEntry,
      percentParent: point.percentParent,
      pointNumber: point.pointNumber,
      curveNumber: point.curveNumber,
    },
    pointIndices: scalarPointIndices(point.pointNumber),
  }
}

function mapHeatmapOrImageClick(
  point: PlotlyHeatmapOrImagePoint
): ClickSelection | undefined {
  const type = getTraceType(point)
  if (type === undefined || !HEATMAP_OR_IMAGE_TRACE_TYPES.has(type)) {
    return undefined
  }
  return {
    point: {
      x: point.x,
      y: point.y,
      z: toPlainArray(point.z),
      color: toPlainArray(point.color),
      colormodel: point.colormodel,
      customdata: toPlainArray(point.customdata),
      pointNumber: point.pointNumber,
      curveNumber: point.curveNumber,
    },
    // point_indices is list[int], so the [row, col] index stays only on the point.
    pointIndices: [],
  }
}

function mapHistogram2dClick(
  point: PlotlyHistogram2dPoint
): ClickSelection | undefined {
  if (getTraceType(point) !== "histogram2d") {
    return undefined
  }
  const sampleIndices = Array.isArray(point.pointNumbers)
    ? point.pointNumbers
    : []
  return {
    point: {
      x: point.x,
      y: point.y,
      z: point.z,
      binNumber: point.binNumber,
      pointNumbers: sampleIndices,
      curveNumber: point.curveNumber,
    },
    // Matches 1D histogram selections, which report the binned samples.
    pointIndices: sampleIndices,
  }
}

function mapSankeyClick(point: PlotlySankeyPoint): ClickSelection | undefined {
  if (getTraceType(point) !== "sankey") {
    return undefined
  }
  return {
    point: {
      label: point.label,
      value: point.value,
      customdata: toPlainArray(point.customdata),
      pointNumber: point.pointNumber,
      curveNumber: point.curveNumber,
      source: sankeyEndpoint(point.source),
      target: sankeyEndpoint(point.target),
    },
    pointIndices: scalarPointIndices(point.pointNumber),
  }
}

/**
 * Maps clicks on traces that don't emit plotly_selected (treemap, sunburst,
 * heatmap, histogram2d, image, Sankey) into selection state. Scatter and other
 * selectable traces go through handleSelection instead.
 *
 * @param event The Plotly click event, or undefined when Plotly invokes the
 *   callback without event data. A present event includes points.
 * @param widgetMgr The widget manager
 * @param element The PlotlyChartProto element
 * @param fragmentId The fragment id
 */
export function handleClickEvent(
  event: Readonly<Plotly.PlotMouseEvent> | undefined,
  widgetMgr: WidgetStateManager,
  element: PlotlyChartProto,
  fragmentId: string | undefined
): void {
  if (!event?.points.length) {
    return
  }

  const point = event.points[0] as PlotlyHierarchicalPoint &
    PlotlyHeatmapOrImagePoint &
    PlotlyHistogram2dPoint &
    PlotlySankeyPoint

  const selection =
    mapHierarchicalClick(point) ??
    mapHeatmapOrImageClick(point) ??
    mapHistogram2dClick(point) ??
    mapSankeyClick(point)
  if (selection) {
    writeClickSelection(widgetMgr, element, fragmentId, selection)
  }
}
