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

import noMissingContextDisplayName from "./no-missing-context-display-name"
import { ruleTester } from "./utils/ruleTester"

ruleTester.run(
  "no-missing-context-display-name",
  noMissingContextDisplayName,
  {
    valid: [
      "import { createContext } from 'react'; const Context = createContext(); Context.displayName = 'Context'",
      "import * as React from 'react'; const Context = React.createContext(); Context['displayName'] = 'Context'",
      "import { createContext } from 'other'; const Context = createContext()",
      "import { createContext } from 'react'; function build(createContext) { const Context = createContext() }",
    ],
    invalid: [
      {
        code: "import { createContext as create } from 'react'; const Context = create()",
        errors: [
          {
            messageId: "missingDisplayName",
          },
        ],
      },
      {
        code: "import { createContext } from 'react'; const Context = createContext(); function name(Context) { Context.displayName = 'Other' }",
        errors: [
          {
            messageId: "missingDisplayName",
          },
        ],
      },
    ],
  }
)
