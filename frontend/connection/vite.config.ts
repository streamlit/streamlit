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

/// <reference types="vitest/config" />
import { defineConfig } from "vite"
import dts from "vite-plugin-dts"

import path from "path"

// We do not explicitly set the DEV_BUILD in any of our processes
// This is a convenience for developers for debugging purposes
const DEV_BUILD = Boolean(process.env.DEV_BUILD)
// DEV_WATCH is used to simplify development of the library
// to speed up rebuilds for development of Streamlit
const DEV_WATCH = Boolean(process.env.DEV_WATCH)

// https://vitejs.dev/config/
export default defineConfig({
  base: "./",
  plugins: !DEV_WATCH
    ? [
        dts({
          insertTypesEntry: true,
          // tsconfig.build.json leaves test files out of declaration emit.
          tsconfigPath: path.resolve(
            import.meta.dirname,
            "tsconfig.build.json"
          ),
        }),
      ]
    : [],
  resolve: {
    tsconfigPaths: true,
  },
  build: {
    outDir: "dist",
    sourcemap: DEV_BUILD || DEV_WATCH,
    reportCompressedSize: false,
    lib: {
      entry: path.resolve(import.meta.dirname, "src/index.ts"),
      name: "@streamlit/connection",
      fileName: format => `streamlit-connection.${format}.js`,
      // For development, only build es format since that is what Streamlit uses
      formats: DEV_WATCH ? ["es"] : ["es", "umd", "cjs"],
    },
    rolldownOptions: {
      input: "src/index.ts",
    },
  },
  test: {
    globals: true,
    // Use threads for faster startup. These tests skip the shared React setup.
    pool: "threads",
    environment: "jsdom",
    css: true,
    reporters: ["verbose"],
  },
})
