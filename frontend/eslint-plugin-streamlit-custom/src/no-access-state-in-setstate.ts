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

const isThisMember = (node: TSESTree.Node, name: string): boolean =>
  node.type === AST_NODE_TYPES.MemberExpression &&
  node.object.type === AST_NODE_TYPES.ThisExpression &&
  ASTUtils.getPropertyName(node) === name

export default createRule({
  name: "no-access-state-in-setstate",
  meta: {
    type: "problem",
    docs: { description: "Require the updater argument for state reads." },
    schema: [],
    defaultOptions: [],
    messages: { stateRead: "Read state from the updater argument." },
  },
  create(context) {
    const { sourceCode } = context
    return {
      MemberExpression(node) {
        if (!isThisMember(node, "state")) {
          return
        }

        let inSetState = false
        for (const parent of sourceCode.getAncestors(node).toReversed()) {
          if (
            parent.type === AST_NODE_TYPES.ClassDeclaration ||
            parent.type === AST_NODE_TYPES.ClassExpression
          ) {
            const superclass = parent.superClass
            if (
              inSetState &&
              superclass &&
              (isReactImport(sourceCode, superclass, "Component") ||
                isReactImport(sourceCode, superclass, "PureComponent"))
            ) {
              context.report({ node, messageId: "stateRead" })
            }
            return
          }

          if (
            parent.type === AST_NODE_TYPES.CallExpression &&
            isThisMember(parent.callee, "setState")
          ) {
            inSetState = true
          }
        }
      },
    }
  },
})
