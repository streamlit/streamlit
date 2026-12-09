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

import { fileURLToPath } from "node:url"

import { defineConfig, mergeConfig } from "vite"

import baseConfig from "./vite.config.ts"
import { inlineIntoHtml } from "./vite-plugins/inlineIntoHtml.ts"
import { lightSyntaxHighlighter } from "./vite-plugins/lightSyntaxHighlighter.ts"
import { VENDOR_ASSETS, VIEW_IMAGES } from "./src/view/vendorAssets.ts"
import { omitFontFaces } from "./vite-plugins/omitFontFaces.ts"
import { shimPackages } from "./vite-plugins/shimPackages.ts"
import { stubHeavyLibraries } from "./vite-plugins/stubHeavyLibraries.ts"
import { vendorImports } from "./vite-plugins/vendorImports.ts"
import { vendorStatics } from "./vite-plugins/vendorStatics.ts"
import { viewImages } from "./vite-plugins/viewImages.ts"

// Packages that the view neither carries nor loads. An element that needs one
// fails when it renders. These are parts of libraries that are never run in
// the view: KaTeX is loaded through `view_asset`, and what remains are
// static imports that never need it, such as the stylesheet `Heading` imports
// and the HTML output of `remark-math`.
const STUBBED_PACKAGES = ["elkjs", "@viz-js/viz", "cytoscape", "katex"]

// Font faces the view leaves out, since their files would add a megabyte to a
// document the host has to carry. Text that would use them shows in the
// browser's own serif font, or its own slanted monospace.
const OMITTED_FONT_FACES = [
  { family: "Source Serif" },
  { family: "Source Code Pro", style: "italic" },
  { family: "Material Symbols Rounded" },
] as const

// Stand-ins for what the view does not carry as it is: libraries that the app
// imports statically but the view loads through `view_asset` (the assets'
// `before` lists the modules that wait), and an element that is not supported.
const SHIMS = {
  // A map needs its basemap from the network, which the host does not allow,
  // and its libraries weigh several megabytes.
  "~lib/components/elements/DeckGlJsonChart/DeckGlJsonChart": fileURLToPath(
    new URL("src/view/unsupported/DeckGlJsonChart.tsx", import.meta.url)
  ),
  // The build of the time zone library whose data covers 1970 to 2030, which
  // is 0.6 MB smaller than the data for every year. A date outside those years
  // gets the offset of the nearest year.
  "moment-timezone": fileURLToPath(
    new URL(
      "../node_modules/moment-timezone/builds/moment-timezone-with-data-1970-2030.js",
      import.meta.url
    )
  ),
  echarts: fileURLToPath(
    new URL("src/view/shims/echarts.ts", import.meta.url)
  ),
  "d3-graphviz": fileURLToPath(
    new URL("src/view/shims/d3-graphviz.ts", import.meta.url)
  ),
}

const WAITS = Object.fromEntries(
  Object.values(VENDOR_ASSETS).flatMap(asset =>
    "before" in asset
      ? asset.before.map(module => [module, asset.modules[0]])
      : []
  )
)

// The libraries whose static imports the view build rewrites.
const VENDOR_STATIC_SPECIFIERS = Object.values(VENDOR_ASSETS).flatMap(asset =>
  "staticImports" in asset ? asset.modules : []
)

// The libraries the view loads through `view_asset` when it needs them.
const VENDOR_SPECIFIERS = Object.values(VENDOR_ASSETS).flatMap(asset => [
  ...asset.modules,
  ...("styles" in asset ? asset.styles : []),
])

// The build of the view that an MCP Apps host shows: the app on its own entry
// point, built into one self-contained HTML document.
// https://vitejs.dev/config/
export default defineConfig(env =>
  mergeConfig(baseConfig(env), {
    plugins: [
      vendorImports(VENDOR_SPECIFIERS, WAITS),
      shimPackages(SHIMS),
      vendorStatics(VENDOR_STATIC_SPECIFIERS),
      viewImages(VIEW_IMAGES, "http://streamlit-view.invalid/asset/"),
      stubHeavyLibraries(STUBBED_PACKAGES),
      omitFontFaces(OMITTED_FONT_FACES),
      lightSyntaxHighlighter(),
      inlineIntoHtml("view.html"),
    ],
    build: {
      outDir: "build-view",
      emptyOutDir: true,
      manifest: false,
      cssCodeSplit: false,
      // Fonts and images go into the script, since there is nothing to fetch
      // them from.
      assetsInlineLimit: 100_000_000,
      modulePreload: false,
      rolldownOptions: {
        input: "src/view/index.ts",
        // A stubbed package has none of the names that are imported from it.
        shimMissingExports: true,
        output: {
          format: "iife",
          inlineDynamicImports: true,
        },
      },
    },
  })
)
