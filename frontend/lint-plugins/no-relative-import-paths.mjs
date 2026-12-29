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

import { resolve } from "node:path"

import plugin from "eslint-plugin-no-relative-import-paths"

const frontendDir = resolve(import.meta.dirname, "..")
const rule = plugin.rules["no-relative-import-paths"]

/** Resolve relative imports from the frontend directory in the CLI and editor. */
export default {
  ...plugin,
  rules: {
    ...plugin.rules,
    "no-relative-import-paths": {
      ...rule,
      create(context) {
        const canFix = Boolean(context.options[0]?.prefix)
        return rule.create(
          Object.create(context, {
            cwd: { value: frontendDir },
            getCwd: { value: () => frontendDir },
            report: {
              value: diagnostic =>
                context.report({
                  ...diagnostic,
                  fix: canFix ? diagnostic.fix : undefined,
                }),
            },
          })
        )
      },
    },
  },
}
