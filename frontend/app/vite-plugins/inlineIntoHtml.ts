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

/**
 * Writes a build's script and stylesheet into one HTML document and emits
 * nothing else. An MCP Apps host serves the view as a single resource, so the
 * view cannot load files of its own. Any other file is left out.
 */
export function inlineIntoHtml(fileName: string): Plugin {
  return {
    name: "inline-into-html",
    enforce: "post",
    generateBundle(_options, bundle) {
      let script = ""
      let style = ""
      for (const [name, asset] of Object.entries(bundle)) {
        if (asset.type === "chunk") {
          script += asset.code
        } else if (name.endsWith(".css")) {
          style += String(asset.source)
        } else {
          // Such as a web worker script, which the view cannot load.
          this.warn(`Leaving out of the view: ${name}`)
        }
        Reflect.deleteProperty(bundle, name)
      }

      // A closing tag inside the script would end it early.
      const safeScript = script.replaceAll(/<\/script/gi, "<\\/script")
      const safeStyle = style.replaceAll(/<\/style/gi, "<\\/style")
      this.emitFile({
        type: "asset",
        fileName,
        source: [
          "<!doctype html>",
          '<html lang="en">',
          "<head>",
          '<meta charset="utf-8">',
          '<meta name="viewport" content="width=device-width, initial-scale=1">',
          "<title>Streamlit app</title>",
          `<style>${safeStyle}</style>`,
          "</head>",
          "<body>",
          '<div id="root"></div>',
          `<script>${safeScript}</script>`,
          "</body>",
          "</html>",
        ].join("\n"),
      })
    },
  }
}
