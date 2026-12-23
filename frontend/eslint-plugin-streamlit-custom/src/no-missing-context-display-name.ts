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

import { AST_NODE_TYPES, ASTUtils } from "@typescript-eslint/utils"

import { createRule } from "./utils/createRule"
import { isReactImport } from "./utils/isReactImport"

export default createRule({
  name: "no-missing-context-display-name",
  meta: {
    type: "suggestion",
    docs: { description: "Require a display name for each React context." },
    schema: [],
    defaultOptions: [],
    messages: { missingDisplayName: "Set the context's displayName." },
  },
  create(context) {
    const { sourceCode } = context
    return {
      VariableDeclarator(node) {
        if (
          node.id.type !== AST_NODE_TYPES.Identifier ||
          node.init?.type !== AST_NODE_TYPES.CallExpression ||
          !isReactImport(sourceCode, node.init.callee, "createContext")
        ) {
          return
        }

        const contextVariable = sourceCode.getDeclaredVariables(node).at(0)
        if (!contextVariable) {
          return
        }

        const hasDisplayName = contextVariable.references.some(
          ({ identifier }) => {
            const member = identifier.parent
            const assignment = member.parent
            return (
              member.type === AST_NODE_TYPES.MemberExpression &&
              member.object === identifier &&
              ASTUtils.getPropertyName(member) === "displayName" &&
              assignment?.type === AST_NODE_TYPES.AssignmentExpression &&
              assignment.left === member
            )
          }
        )
        if (!hasDisplayName) {
          context.report({ node: node.id, messageId: "missingDisplayName" })
        }
      },
    }
  },
})
