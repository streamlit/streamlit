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

import {
  Fragment,
  isValidElement,
  type PropsWithChildren,
  type ReactNode,
} from "react"

import { isNullOrUndefined } from "@streamlit/utils"

/**
 * True when `node` contains at least one renderable React element (for
 * example a `ToolbarAction`). Looks through arrays and fragments. Text,
 * numbers, booleans, `null`, and `undefined` do not count.
 */
export function reactNodeHasElement(node: ReactNode): boolean {
  if (isNullOrUndefined(node) || typeof node === "boolean") {
    return false
  }
  if (Array.isArray(node)) {
    return node.some(reactNodeHasElement)
  }
  if (!isValidElement(node)) {
    return false
  }
  if (node.type === Fragment) {
    return reactNodeHasElement((node.props as PropsWithChildren).children)
  }
  return true
}
