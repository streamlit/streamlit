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

import { adoptFontFaces } from "@streamlit/app/src/view/fontFaces"
import {
  VENDOR_ASSETS,
  type VendorAsset,
} from "@streamlit/app/src/view/vendorAssets"
import type { McpViewHost } from "@streamlit/connection"

/** A file of the build's view assets. */
export interface ViewAsset {
  name: string
  mime_type: string
  encoding: "text" | "base64"
  data: string
}

/** One part of a file, as `view_asset` returns it. */
interface ViewAssetPart extends ViewAsset {
  parts: number
}

declare global {
  // oxlint-disable-next-line no-var -- A global of the page is declared with `var`.
  var __stVendor: Record<string, unknown> | undefined
  // oxlint-disable-next-line no-var -- A global of the page is declared with `var`.
  var __stLoadVendor: ((specifier: string) => Promise<unknown>) | undefined
  // oxlint-disable-next-line no-var -- A global of the page is declared with `var`.
  var __stShared: Record<string, unknown> | undefined
}

const ASSETS: Record<string, VendorAsset> = VENDOR_ASSETS

/** The asset that holds `specifier`, and whether it is one of its styles. */
function findAsset(
  specifier: string
): { name: string; isStyle: boolean } | undefined {
  for (const [name, asset] of Object.entries(ASSETS)) {
    if (asset.modules.includes(specifier)) {
      return { name, isStyle: false }
    }
    if (asset.styles?.includes(specifier) === true) {
      return { name, isStyle: true }
    }
  }
  return undefined
}

function runScript(source: string): void {
  // An inline script runs as it is added.
  const script = document.createElement("script")
  script.textContent = source
  document.head.append(script)
  script.remove()
}

function addStyle(source: string): void {
  const style = document.createElement("style")
  style.textContent = adoptFontFaces(source)
  document.head.append(style)
}

/**
 * Loads what the view's document leaves out, through the host's `view_asset`
 * tool. Each file loads once, however often it is asked for.
 */
export class ViewAssetLoader {
  private readonly loading = new Map<string, Promise<void>>()

  public constructor(private readonly host: McpViewHost) {}

  /**
   * The file `name` of the build's view assets. The host may refuse a large
   * result, so a large file arrives in parts.
   */
  public async fetch(name: string): Promise<ViewAsset> {
    const first = await this.fetchPart(name, 0)
    const rest = await Promise.all(
      Array.from({ length: first.parts - 1 }, (_, index) =>
        this.fetchPart(name, index + 1)
      )
    )
    return { ...first, data: [first, ...rest].map(part => part.data).join("") }
  }

  private async fetchPart(name: string, part: number): Promise<ViewAssetPart> {
    return (await this.host.callTool("view_asset", {
      name,
      part,
    })) as ViewAssetPart
  }

  /**
   * The library the app imports as `specifier`, in the shape of a dynamic
   * import: its module, or an empty one for a stylesheet.
   */
  public async loadModule(specifier: string): Promise<unknown> {
    const found = findAsset(specifier)
    if (found === undefined) {
      throw new Error(`The view has no asset for "${specifier}".`)
    }
    if (found.isStyle) {
      await this.once(`${found.name}.css`, addStyle)
      return {}
    }
    await this.once(`${found.name}.js`, runScript)
    const loaded = globalThis.__stVendor?.[specifier]
    if (loaded === undefined) {
      throw new Error(
        `The asset "${found.name}" did not provide "${specifier}".`
      )
    }
    return loaded
  }

  private once(file: string, apply: (source: string) => void): Promise<void> {
    let pending = this.loading.get(file)
    if (pending === undefined) {
      pending = this.fetch(file).then(asset => apply(asset.data))
      this.loading.set(file, pending)
      // A failed load is tried again by the next request.
      pending.catch(() => this.loading.delete(file))
    }
    return pending
  }
}
