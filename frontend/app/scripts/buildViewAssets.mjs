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
 * Builds the files the view loads through `view_asset`: one script (and
 * stylesheet) for each vendor asset, and the fonts and images the view loads on demand.
 * The output is `build-view-assets/`.
 */

import { copyFile, mkdir, rm } from "node:fs/promises"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

import { build } from "vite"

import { VENDOR_ASSETS, VIEW_FONTS, VIEW_IMAGES } from "../src/view/vendorAssets.ts"

const appDir = join(dirname(fileURLToPath(import.meta.url)), "..")
const outDir = join(appDir, "build-view-assets")

await rm(outDir, { recursive: true, force: true })
await mkdir(outDir, { recursive: true })

for (const name of Object.keys(VENDOR_ASSETS)) {
  process.env.VIEW_ASSET = name
  await build({
    root: appDir,
    configFile: join(appDir, "vite.view-assets.config.ts"),
    logLevel: "warn",
  })
}

for (const { file, source } of VIEW_FONTS) {
  await copyFile(join(appDir, "src/assets/fonts", source), join(outDir, file))
}

for (const { file, source } of VIEW_IMAGES) {
  await copyFile(join(appDir, "..", source), join(outDir, file))
}
