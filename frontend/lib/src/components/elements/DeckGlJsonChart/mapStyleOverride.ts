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

/** What a map is drawn with: the URL of a style, or the style itself. */
export type MapStyle = string | object

type MapStyleResolver = (
  style: string | undefined,
  cartoKey: string | undefined
) => MapStyle | undefined

let resolver: MapStyleResolver | undefined

/**
 * Makes every map take its basemap style from `resolve`, which is given the
 * style the app asked for and the key for Carto's basemaps. A page that cannot run what the style needs, such
 * as the web worker that decodes vector tiles, swaps in one that it can.
 */
export function overrideMapStyle(resolve: MapStyleResolver | undefined): void {
  resolver = resolve
}

/** The style a map draws for `style`, the one the app asked for. */
export function resolveMapStyle(
  style: string | undefined,
  cartoKey: string | undefined
): MapStyle | undefined {
  return resolver ? resolver(style, cartoKey) : style
}
