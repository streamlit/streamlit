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
  TSESLint,
  type TSESTree,
} from "@typescript-eslint/utils"

/** Check whether an expression refers to the named import from React. */
export function isReactImport(
  sourceCode: TSESLint.SourceCode,
  expression: TSESTree.Node,
  name: string
): boolean {
  const identifier =
    expression.type === AST_NODE_TYPES.MemberExpression &&
    ASTUtils.getPropertyName(expression) === name
      ? expression.object
      : expression

  if (identifier.type !== AST_NODE_TYPES.Identifier) {
    return false
  }

  const definition = ASTUtils.findVariable(
    sourceCode.getScope(identifier),
    identifier
  )?.defs[0]
  if (
    definition?.type !== TSESLint.Scope.DefinitionType.ImportBinding ||
    definition.parent.type !== AST_NODE_TYPES.ImportDeclaration ||
    definition.parent.source.value !== "react"
  ) {
    return false
  }

  if (expression.type === AST_NODE_TYPES.MemberExpression) {
    return (
      definition.node.type === AST_NODE_TYPES.ImportNamespaceSpecifier ||
      definition.node.type === AST_NODE_TYPES.ImportDefaultSpecifier
    )
  }

  return (
    definition.node.type === AST_NODE_TYPES.ImportSpecifier &&
    definition.node.imported.type === AST_NODE_TYPES.Identifier &&
    definition.node.imported.name === name
  )
}
