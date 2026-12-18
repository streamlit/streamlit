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

// A map's default basemap is a vector style, whose tiles a web worker decodes.
// The host does not let the view start a worker, so the view draws the same
// basemaps from Carto's raster tiles, which load as images.
const TILES = "https://basemaps.cartocdn.com"

// The raster tiles of each vector style the app can ask for.
const RASTER_LAYERS: readonly [styleName: string, layer: string][] = [
  ["dark-matter", "dark_all"],
  ["positron", "light_all"],
  ["voyager", "rastertiles/voyager"],
]

/**
 * The style for the basemap that `style` names, as raster tiles that
 * `cartoKey` unlocks, or `style` itself when it is not one of Carto's.
 */
export function rasterBasemap(
  style: string | undefined,
  cartoKey: string | undefined
): string | object | undefined {
  if (style?.includes("cartocdn") !== true) {
    return style
  }
  const [, layer = "light_all"] =
    RASTER_LAYERS.find(([name]) => style.includes(name)) ?? []
  return {
    version: 8,
    sources: {
      basemap: {
        type: "raster",
        tiles: [
          `${TILES}/${layer}/{z}/{x}/{y}.png?api_key=${encodeURIComponent(cartoKey ?? "")}`,
        ],
        tileSize: 256,
        maxzoom: 20,
        attribution: "© OpenStreetMap contributors © CARTO",
      },
    },
    layers: [{ id: "basemap", type: "raster", source: "basemap" }],
  }
}
