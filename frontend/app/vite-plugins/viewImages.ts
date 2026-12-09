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

import type { Plugin } from "vite"

import type { ViewImage } from "../src/view/vendorAssets"

/**
 * Makes an import of one of the given images a placeholder URL, so the image
 * is not part of the build. The view loads it through `view_asset` once an
 * element shows it, in place of the placeholder.
 *
 * @param images The images, by the path of each in `frontend/`.
 * @param baseUrl The base the placeholder URLs have, ending in a slash.
 */
export function viewImages(
  images: readonly ViewImage[],
  baseUrl: string
): Plugin {
  return {
    name: "view-images",
    enforce: "pre",
    load(id) {
      const path = id.split("?")[0] ?? id
      const image = images.find(candidate =>
        path.endsWith(`/${candidate.source}`)
      )
      return image === undefined
        ? null
        : `export default ${JSON.stringify(`${baseUrl}${image.file}`)}`
    },
  }
}
