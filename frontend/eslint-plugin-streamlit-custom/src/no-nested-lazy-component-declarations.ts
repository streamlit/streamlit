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
  AST_NODE_TYPES,
  ASTUtils,
  type TSESTree,
} from "@typescript-eslint/utils"

import { createRule } from "./utils/createRule"
import { isReactImport } from "./utils/isReactImport"

export default createRule({
  name: "no-nested-lazy-component-declarations",
  meta: {
    type: "problem",
    docs: {
      description:
        "Detect React lazy calls with dynamic imports inside functions or classes. This includes calls inside factory functions.",
    },
    schema: [],
    defaultOptions: [],
    messages: {
      nestedLazy: "Move this lazy component to module scope.",
    },
  },
  create(context) {
    const { sourceCode } = context
    const reported = new Set<TSESTree.Node>()
    return {
      ImportExpression(node) {
        const ancestors = sourceCode.getAncestors(node)
        const index = ancestors.findLastIndex(
          parent =>
            parent.type === AST_NODE_TYPES.CallExpression &&
            isReactImport(sourceCode, parent.callee, "lazy")
        )
        if (index < 0 || reported.has(ancestors[index])) {
          return
        }
        if (
          ancestors
            .slice(0, index)
            .some(
              parent =>
                ASTUtils.isFunction(parent) ||
                parent.type === AST_NODE_TYPES.ClassDeclaration ||
                parent.type === AST_NODE_TYPES.ClassExpression
            )
        ) {
          const lazyCall = ancestors[index]
          reported.add(lazyCall)
          context.report({ node: lazyCall, messageId: "nestedLazy" })
        }
      },
    }
  },
})
