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

import noAccessStateInSetState from "./no-access-state-in-setstate"
import { ruleTester } from "./utils/ruleTester"

ruleTester.run("no-access-state-in-setstate", noAccessStateInSetState, {
  valid: [
    "import { Component } from 'react'; class App extends Component { update() { this.setState(state => ({ count: state.count + 1 })) } }",
    "class Store { update() { this.setState({ count: this.state.count + 1 }) } }",
    "import { Component } from 'react'; class App extends Component { read() { return this.state.count } }",
  ],
  invalid: [
    {
      code: "import { PureComponent as Base } from 'react'; class App extends Base { update() { this.setState({ count: this.state.count + 1 }) } }",
      errors: [
        {
          messageId: "stateRead",
        },
      ],
    },
    {
      code: "import * as React from 'react'; class App extends React.Component { update() { this['setState']({ count: this['state'].count + 1 }) } }",
      errors: [
        {
          messageId: "stateRead",
        },
      ],
    },
  ],
})
