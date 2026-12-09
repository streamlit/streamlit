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

import {
  bytesFromBase64,
  registerFont,
} from "@streamlit/app/src/view/fontFaces"
import {
  VIEW_FONTS,
  type ViewFont,
} from "@streamlit/app/src/view/vendorAssets"
import type { ViewAssetLoader } from "@streamlit/app/src/view/vendorLoader"

// The elements whose font is the theme's body, heading and code font.
const PROBES = ["body", "h1, h2, h3", "code"]

function pageUses(family: string): boolean {
  return PROBES.some(selector => {
    const element = document.querySelector(selector)
    return (
      element !== null && getComputedStyle(element).fontFamily.includes(family)
    )
  })
}

async function loadFont(
  loader: ViewAssetLoader,
  font: ViewFont
): Promise<void> {
  const asset = await loader.fetch(font.file)
  await registerFont(font.family, bytesFromBase64(asset.data), {
    style: font.style,
    weight: font.weight ?? "100 900",
    display: font.display,
  })
}

/** Loads a font at the start, hiding what shows its text until it has. */
async function loadEagerFont(
  loader: ViewAssetLoader,
  font: ViewFont
): Promise<void> {
  const hiding = document.createElement("style")
  hiding.textContent = `${font.hide ?? ""} { visibility: hidden }`
  document.head.append(hiding)
  try {
    await loadFont(loader, font)
  } catch {
    // The browser's own font shows in its place.
  } finally {
    hiding.remove()
  }
}

/** Starts loading each waiting family the page uses; true once none waits. */
function loadUsedFamilies(
  loader: ViewAssetLoader,
  waiting: Set<string>
): boolean {
  for (const family of waiting) {
    if (pageUses(family)) {
      waiting.delete(family)
      for (const font of VIEW_FONTS.filter(f => f.family === family)) {
        // A font that fails to load leaves the browser's own in its place.
        loadFont(loader, font).catch(() => undefined)
      }
    }
  }
  return waiting.size === 0
}

/**
 * Loads the fonts the view's document leaves out once the page uses their
 * family, which the theme decides. Until one has arrived the browser shows
 * its own font in its place.
 */
export function loadFontsOnUse(loader: ViewAssetLoader): void {
  for (const font of VIEW_FONTS.filter(
    candidate => candidate.eager === true
  )) {
    loadEagerFont(loader, font).catch(() => undefined)
  }
  const waiting = new Set(
    VIEW_FONTS.filter(font => font.eager !== true).map(font => font.family)
  )
  let scheduled = false

  const observer = new MutationObserver(() => {
    if (scheduled) {
      return
    }
    scheduled = true
    requestAnimationFrame(() => {
      scheduled = false
      if (loadUsedFamilies(loader, waiting)) {
        observer.disconnect()
      }
    })
  })
  observer.observe(document.documentElement, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["class"],
  })
}
