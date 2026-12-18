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

import { describe, expect, it } from "vitest"

import { rasterBasemap } from "@streamlit/app/src/agent/view/rasterBasemap"

const tilesOf = (style: string | object | undefined): string[] =>
  (style as { sources: { basemap: { tiles: string[] } } }).sources.basemap
    .tiles

describe("rasterBasemap", () => {
  it.each([
    [
      "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
      "https://basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png?api_key=k",
    ],
    [
      "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
      "https://basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png?api_key=k",
    ],
    [
      "https://basemaps.cartocdn.com/gl/voyager-gl-style/style.json",
      "https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png?api_key=k",
    ],
    [
      "https://basemaps.cartocdn.com/gl/positron-nolabels-gl-style/style.json",
      "https://basemaps.cartocdn.com/light_nolabels/{z}/{x}/{y}.png?api_key=k",
    ],
  ])("draws %s from raster tiles", (style, tiles) => {
    expect(tilesOf(rasterBasemap(style, "k"))).toEqual([tiles])
  })

  it("credits the data of the basemap", () => {
    const style = rasterBasemap(
      "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
      "k"
    ) as { sources: { basemap: { attribution: string } } }

    expect(style.sources.basemap.attribution).toContain("CARTO")
  })

  it.each([
    "https://example.com/style.json",
    // Custom styles that merely mention Carto keep the author's choice.
    "https://maps.example.com/styles/cartocdn-custom/style.json",
    "https://example.com/cartocdn/positron/style.json",
    "https://basemaps.cartocdn.com/gl/unknown-gl-style/style.json",
    undefined,
  ])("leaves %s as it is", style => {
    expect(rasterBasemap(style, "k")).toBe(style)
  })
})
