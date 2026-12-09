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
 * Stands in for the `echarts` package in the view. The library is a script
 * that the view loads through `view_asset` before the chart's code runs, and
 * this module reaches it on `__stVendor` when the chart uses it.
 */
import type * as EChartsModule from "echarts"

type ECharts = typeof EChartsModule

function library(): ECharts {
  const loaded = globalThis.__stVendor?.echarts
  if (loaded === undefined) {
    throw new Error("ECharts has not loaded.")
  }
  return loaded as ECharts
}

// Each export forwards to the library's own, so it can be exported before the
// library has loaded.
function member<Name extends keyof ECharts>(name: Name): ECharts[Name] {
  return new Proxy(() => undefined, {
    get: (_target, property): unknown =>
      Reflect.get(library()[name] as object, property),
    apply: (_target, thisArg, args: unknown[]): unknown =>
      Reflect.apply(library()[name] as () => unknown, thisArg, args),
  }) as unknown as ECharts[Name]
}

export const init = member("init")
export const ComponentModel = member("ComponentModel")
export const time = member("time")
export const format = member("format")
export const color = member("color")
