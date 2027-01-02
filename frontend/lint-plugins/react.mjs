/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

import dom from "eslint-plugin-react-dom"
import jsx from "eslint-plugin-react-jsx"
import namingConvention from "eslint-plugin-react-naming-convention"
import rsc from "eslint-plugin-react-rsc"
import webApi from "eslint-plugin-react-web-api"

const plugins = {
  dom,
  jsx,
  "naming-convention": namingConvention,
  rsc,
  "web-api": webApi,
}

/**
 * Combine the React syntax plugins in one plugin. Each rule name starts with its
 * plugin name, such as `@eslint-react/dom-no-flush-sync`.
 */
export default {
  rules: Object.fromEntries(
    Object.entries(plugins).flatMap(([prefix, plugin]) =>
      Object.entries(plugin.rules).map(([name, rule]) => [
        `${prefix}-${name}`,
        rule,
      ])
    )
  ),
}
