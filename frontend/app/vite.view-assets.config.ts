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

import { defineConfig, mergeConfig, type Plugin } from "vite"

import baseConfig from "./vite.config.ts"
import {
  VENDOR_ASSETS,
  type VendorAsset,
  type VendorAssetName,
} from "./src/view/vendorAssets.ts"

const ENTRY_ID = "virtual:view-asset-entry"
const RESOLVED_ENTRY_ID = `\0${ENTRY_ID}`

/**
 * The script of one asset: it imports the asset's libraries and registers each
 * under its specifier, where the view's loader finds it.
 */
function assetEntry(name: VendorAssetName): Plugin {
  const { modules, styles = [] } = VENDOR_ASSETS[name] as {
    modules: readonly string[]
    styles?: readonly string[]
  }
  const code = [
    ...modules.map(
      (specifier, index) =>
        `import * as module${index} from ${JSON.stringify(specifier)}`
    ),
    ...styles.map(specifier => `import ${JSON.stringify(specifier)}`),
    "const registry = (globalThis.__stVendor ??= {})",
    ...modules.map(
      (specifier, index) =>
        `registry[${JSON.stringify(specifier)}] = module${index}`
    ),
  ].join("\n")
  return {
    name: "view-asset-entry",
    enforce: "pre",
    resolveId: source => (source === ENTRY_ID ? RESOLVED_ENTRY_ID : null),
    load: id => (id === RESOLVED_ENTRY_ID ? code : null),
  }
}

// One build of the view's assets, which `scripts/buildViewAssets.mjs` runs
// for each of them, named by `VIEW_ASSET`. An asset is a self-contained script
// that registers its libraries on a global, and a stylesheet where it has
// one. The view loads both through `view_asset`.
// https://vitejs.dev/config/
export default defineConfig(env => {
  const name = process.env.VIEW_ASSET as VendorAssetName | undefined
  if (name === undefined || !(name in VENDOR_ASSETS)) {
    throw new Error("Set VIEW_ASSET to the name of an asset.")
  }
  const shared: readonly string[] =
    (VENDOR_ASSETS[name] as VendorAsset).shared ?? []
  // A shared package and its subpaths, such as `react/jsx-runtime`.
  const isShared = (id: string): boolean =>
    shared.some(pkg => id === pkg || id.startsWith(`${pkg}/`))
  return mergeConfig(baseConfig(env), {
    plugins: [assetEntry(name)],
    // The public files belong to the view's document, not to its assets.
    publicDir: false,
    build: {
      outDir: "build-view-assets",
      // The assets are built one after the other into one directory.
      emptyOutDir: false,
      manifest: false,
      cssCodeSplit: false,
      // Fonts and images in a stylesheet go into it.
      assetsInlineLimit: 100_000_000,
      modulePreload: false,
      rolldownOptions: {
        input: ENTRY_ID,
        external: isShared,
        shimMissingExports: true,
        output: {
          format: "iife",
          // The view's document provides them, on `__stShared`.
          globals: (id: string) => `__stShared[${JSON.stringify(id)}]`,
          inlineDynamicImports: true,
          entryFileNames: `${name}.js`,
          assetFileNames: assetInfo =>
            assetInfo.names.some(file => file.endsWith(".css"))
              ? `${name}.css`
              : "[name][extname]",
        },
      },
    },
  })
})
