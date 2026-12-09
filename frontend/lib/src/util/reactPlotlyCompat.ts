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

/**
 * Compatibility shim for `react-plotly.js` under Vite 8.
 *
 * Intent:
 * - Normalize the imported module to a React component value that can be
 *   rendered reliably by PlotlyChart.
 * - Load plotly.js on demand: the component suspends until it has loaded.
 *
 * Why this exists:
 * - `react-plotly.js` is CommonJS, and Vite 8 interop can return nested
 *   default wrappers depending on optimizer behavior.
 * - Without this normalization, PlotlyChart can fail with
 *   "Element type is invalid".
 *
 * Removal criteria:
 * - Remove once direct `import Plot from "react-plotly.js"` works reliably in
 *   dev and production builds for this repository.
 * - Validate by running the debug app and confirming no Plotly import/render
 *   errors in `work-tmp/debug/latest/frontend.log`.
 *
 * Vite references:
 * - https://vite.dev/guide/migration.html
 * - https://vite.dev/config/dep-optimization-options
 */
import {
  type ForwardRefExoticComponent,
  lazy,
  type RefAttributes,
} from "react"

import type * as Plotly from "plotly.js"
import type * as ReactPlotlyModule from "react-plotly.js"

import { resolveDefaultExport } from "./resolveDefaultExport"

type UpstreamPlotParams = ReactPlotlyModule.PlotParams

// react-plotly.js v4 intentionally types Plotly-owned values as unknown.
// Streamlit uses the installed plotly.js types for the fields it reads/writes.
export interface Figure {
  data: Plotly.Data[]
  layout: Partial<Plotly.Layout>
  frames: Plotly.Frame[] | null
}

type FigureCallback = (
  figure: Readonly<Figure>,
  graphDiv: Readonly<HTMLElement>
) => void

type EventCallback<TEvent = unknown> = (event: Readonly<TEvent>) => void

export type PlotParams = Omit<
  UpstreamPlotParams,
  | "data"
  | "layout"
  | "frames"
  | "config"
  | "onInitialized"
  | "onUpdate"
  | "onPurge"
  | "onSelected"
  | "onClick"
  | "onDeselect"
  | "onDoubleClick"
> & {
  data: Plotly.Data[]
  layout: Partial<Plotly.Layout>
  frames?: Plotly.Frame[]
  config?: Partial<Plotly.Config>
  onInitialized?: FigureCallback
  onUpdate?: FigureCallback
  onPurge?: FigureCallback
  onSelected?: EventCallback<Plotly.PlotSelectionEvent>
  onClick?: EventCallback<Plotly.PlotMouseEvent>
  onDeselect?: () => void
  onDoubleClick?: () => void
}

type ReactPlotlyComponent = ForwardRefExoticComponent<
  PlotParams & RefAttributes<HTMLDivElement>
>

// plotly.js is several megabytes, so it loads when a chart first renders.
const ReactPlotly = lazy(async () => ({
  default: resolveDefaultExport(
    await import("react-plotly.js")
  ) as ReactPlotlyComponent,
}))

export default ReactPlotly
