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

import eslint from "eslint/use-at-your-own-risk"

/** Apply ESLint restriction rules and its return fixer with scope checks. */
export default {
  rules: {
    "no-else-return": eslint.builtinRules.get("no-else-return"),
    "no-restricted-globals": eslint.builtinRules.get("no-restricted-globals"),
    "no-restricted-imports": eslint.builtinRules.get("no-restricted-imports"),
    "no-restricted-syntax": eslint.builtinRules.get("no-restricted-syntax"),
  },
}
