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
 * What the view loads on demand through `view_asset`, instead of carrying in
 * its document. The view build and the asset build both read this.
 */

/**
 * A group of libraries that is built into one script. `modules` are the
 * specifiers the app imports dynamically, which the view build rewrites into
 * loads of the group's script. `styles` are stylesheets the app imports the
 * same way, which the group's own stylesheet replaces. `shared` are packages
 * the group takes from the view's document instead of carrying its own copy,
 * as it must for React, whose hooks and contexts work only within one copy.
 */
export interface VendorAsset {
  modules: readonly string[]
  styles?: readonly string[]
  shared?: readonly string[]
  /**
   * Modules of the app that import the group's libraries statically. The view
   * build replaces those libraries with stand-ins that read them from the
   * loaded script, and the dynamic imports of these modules wait for it.
   */
  before?: readonly string[]
  /**
   * Whether the view build also replaces the static imports of the group's
   * libraries with declarations that take them from the loaded script. The
   * modules in `before` are then the only ones that import them, and they
   * run only once the script has loaded. Without it, the build needs a
   * stand-in package for each library.
   */
  staticImports?: boolean
}

export const VENDOR_ASSETS = {
  katex: {
    modules: ["rehype-katex"],
    styles: ["katex/dist/katex.min.css"],
  },
  mermaid: { modules: ["mermaid"] },
  emoji: { modules: ["remark-emoji", "node-emoji"] },
  vega: {
    modules: ["vega-embed", "vega-interpreter", "vega-lite", "vega"],
    before: ["~lib/components/elements/ArrowVegaLiteChart/ArrowVegaLiteChart"],
    staticImports: true,
  },
  plotly: { modules: ["react-plotly.js"], shared: ["react"] },
  echarts: {
    modules: ["echarts"],
    before: ["~lib/components/elements/EChartsChart/EChartsChart"],
  },
  graphviz: {
    modules: ["d3-graphviz"],
    before: ["~lib/components/elements/GraphVizChart/GraphVizChart"],
  },
  wavesurfer: {
    modules: ["wavesurfer.js", "wavesurfer.js/dist/plugins/record.js"],
  },
} as const satisfies Record<string, VendorAsset>

/**
 * A font the view loads through `view_asset` instead of carrying in its
 * document, as a file of the app's fonts, served as the asset `file`. It loads
 * once the page uses its family, or at the start if it is `eager`.
 */
export interface ViewFont {
  family: string
  style: "normal" | "italic"
  /** The font's weight or range of weights; every weight if not given. */
  weight?: string
  /** What the browser shows until the font has loaded. */
  display?: "block" | "swap"
  /**
   * Load at the start, for a font that every app needs. The elements that
   * `hide` matches stay hidden until it has loaded, since an icon font shows
   * the icons' names as text before then.
   */
  eager?: boolean
  hide?: string
  /** The name the font is served under. */
  file: string
  /** The font's path in `src/assets/fonts`. */
  source: string
}

export const VIEW_FONTS: readonly ViewFont[] = [
  {
    family: "Source Serif",
    style: "normal",
    file: "source-serif-roman.woff2",
    source: "Source_Serif/SourceSerifVariable-Roman.ttf.woff2",
  },
  {
    family: "Source Serif",
    style: "italic",
    file: "source-serif-italic.woff2",
    source: "Source_Serif/SourceSerifVariable-Italic.ttf.woff2",
  },
  {
    family: "Material Symbols Rounded",
    style: "normal",
    weight: "400",
    display: "block",
    eager: true,
    hide: '[data-testid="stIconMaterial"]',
    file: "material-symbols-rounded.woff2",
    source: "MaterialSymbols/MaterialSymbols-Rounded.woff2",
  },
]

/**
 * An image of the app that the view loads through `view_asset` when an
 * element shows it, served as the asset `file`. The view's document names it
 * by a placeholder URL, which `media.ts` swaps for the image's content.
 */
export interface ViewImage {
  file: string
  /** The image's path in `frontend/`. */
  source: string
}

export const VIEW_IMAGES: readonly ViewImage[] = [
  ...[0, 1, 2, 3, 4, 5].map(index => ({
    file: `balloon-${index}.png`,
    source: `lib/src/assets/img/balloons/balloon-${index}.png`,
  })),
  ...[0, 1, 2].map(index => ({
    file: `flake-${index}.png`,
    source: `lib/src/assets/img/snow/flake-${index}.png`,
  })),
  { file: "fireworks.gif", source: "app/src/assets/img/fireworks.gif" },
]
