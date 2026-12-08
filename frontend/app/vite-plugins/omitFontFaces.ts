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

/** A font face to leave out: every face of `family`, or only those in `style`. */
export interface FontFaceRule {
  family: string
  style?: "normal" | "italic"
}

const FONT_FACE = /@font-face\s*\{[^}]*\}/g

function declaredValue(face: string, property: string): string | undefined {
  const match = new RegExp(`${property}\\s*:\\s*([^;}]+)`).exec(face)
  return match?.[1]?.trim().replaceAll(/^["']|["']$/g, "")
}

/**
 * Removes font faces from the stylesheets of the build. The app falls back to
 * the browser's own font for text that would have used one, so a face goes
 * only when its font is rarely needed and its file is large.
 */
export function omitFontFaces(rules: readonly FontFaceRule[]): Plugin {
  const isOmitted = (face: string): boolean => {
    const family = declaredValue(face, "font-family")
    const style = declaredValue(face, "font-style") ?? "normal"
    return rules.some(
      rule =>
        rule.family === family &&
        (rule.style === undefined || rule.style === style)
    )
  }
  return {
    name: "omit-font-faces",
    enforce: "pre",
    transform(code, id) {
      if (!id.endsWith(".css") || !code.includes("@font-face")) {
        return null
      }
      return code.replaceAll(FONT_FACE, face => (isOmitted(face) ? "" : face))
    },
  }
}
