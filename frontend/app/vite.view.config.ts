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

import { defineConfig, mergeConfig } from "vite"

import baseConfig from "./vite.config.ts"
import { inlineIntoHtml } from "./vite-plugins/inlineIntoHtml.ts"
import { lightSyntaxHighlighter } from "./vite-plugins/lightSyntaxHighlighter.ts"
import { omitFontFaces } from "./vite-plugins/omitFontFaces.ts"
import { stubHeavyLibraries } from "./vite-plugins/stubHeavyLibraries.ts"

// Libraries the view does not load yet, which would make its document too
// large for the host to carry.
const STUBBED_PACKAGES = [
  "plotly.js",
  "react-plotly.js",
  "@deck.gl",
  "@loaders.gl",
  "@luma.gl",
  "@math.gl",
  "@probe.gl",
  "echarts",
  "mermaid",
  "elkjs",
  "@viz-js/viz",
  "cytoscape",
]

// Font faces the view leaves out, since their files would add a megabyte to a
// document the host has to carry. Text that would use them shows in the
// browser's own serif font, or its own slanted monospace.
const OMITTED_FONT_FACES = [
  { family: "Source Serif" },
  { family: "Source Code Pro", style: "italic" },
] as const

// The build of the view that an MCP Apps host shows: the app on its own entry
// point, built into one self-contained HTML document.
// https://vitejs.dev/config/
export default defineConfig(env =>
  mergeConfig(baseConfig(env), {
    plugins: [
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
