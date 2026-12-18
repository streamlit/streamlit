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

// Carto's vector styles, which `st.map` and pydeck's named styles use.
const CARTO_STYLE =
  /^https:\/\/basemaps\.cartocdn\.com\/gl\/([a-z-]+)\/style\.json$/

// The raster tiles of each vector style the app can ask for.
const RASTER_LAYERS: Readonly<Record<string, string>> = {
  "dark-matter-gl-style": "dark_all",
  "dark-matter-nolabels-gl-style": "dark_nolabels",
  "positron-gl-style": "light_all",
  "positron-nolabels-gl-style": "light_nolabels",
  "voyager-gl-style": "rastertiles/voyager",
  "voyager-nolabels-gl-style": "rastertiles/voyager_nolabels",
}

/**
 * The style for the basemap that `style` names, as raster tiles that
 * `cartoKey` unlocks, or `style` itself when it is not one of Carto's.
 */
export function rasterBasemap(
  style: string | undefined,
  cartoKey: string | undefined
): string | object | undefined {
  const styleName =
    style === undefined ? undefined : CARTO_STYLE.exec(style)?.[1]
  const layer = styleName === undefined ? undefined : RASTER_LAYERS[styleName]
  if (layer === undefined) {
    return style
  }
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
