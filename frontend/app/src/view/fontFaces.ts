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

// The host's content security policy blocks a font that loads from a `data:`
// URL, as the app's stylesheet declares its fonts. A font made from its bytes
// with the `FontFace` API loads from no URL, so the view registers its fonts
// that way.

interface FontDescriptors {
  style?: string
  weight?: string
  display?: string
}

const FONT_FACE_RULE = /@font-face\s*\{([^{}]*)\}/g
const DATA_FONT = /url\(\s*["']?data:font\/[\w-]+;base64,([A-Za-z0-9+/=]+)/

export function bytesFromBase64(base64: string): ArrayBuffer {
  const binary = atob(base64)
  const bytes = new Uint8Array(binary.length)
  for (let index = 0; index < binary.length; index++) {
    bytes[index] = binary.charCodeAt(index)
  }
  return bytes.buffer
}

/** Makes the font `family` available to the page from its `bytes`. */
export async function registerFont(
  family: string,
  bytes: ArrayBuffer,
  { style = "normal", weight = "400", display = "swap" }: FontDescriptors = {}
): Promise<void> {
  const face = new FontFace(family, bytes, {
    style,
    weight,
    display: display as FontDisplay,
  })
  await face.load()
  document.fonts.add(face)
}

function descriptor(rule: string, name: string): string | undefined {
  return new RegExp(String.raw`${name}\s*:\s*([^;}]+)`).exec(rule)?.[1].trim()
}

/**
 * Registers the fonts that `css` declares from `data:` URLs and returns the
 * stylesheet without those declarations.
 */
export function adoptFontFaces(css: string): string {
  return css.replaceAll(FONT_FACE_RULE, (rule, body: string) => {
    const base64 = DATA_FONT.exec(body)?.[1]
    const family = descriptor(body, "font-family")?.replaceAll(/["']/g, "")
    if (base64 === undefined || family === undefined) {
      return rule
    }
    registerFont(family, bytesFromBase64(base64), {
      style: descriptor(body, "font-style"),
      weight: descriptor(body, "font-weight"),
      display: descriptor(body, "font-display"),
    }).catch(() => undefined)
    return ""
  })
}

/** Adopts the fonts of the stylesheets that are already in the page. */
export function adoptFontFacesOfPage(): void {
  for (const style of document.querySelectorAll("style")) {
    const css = style.textContent
    if (css.includes("@font-face") && css.includes("data:font/")) {
      style.textContent = adoptFontFaces(css)
    }
  }
}
