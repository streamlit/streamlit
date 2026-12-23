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

import enforceMemo from "./enforce-memo"
import noAccessStateInSetState from "./no-access-state-in-setstate"
import noAriaHiddenWithFocusableChildren from "./no-aria-hidden-with-focusable-children"
import noForceReflowAccess from "./no-force-reflow-access"
import noHardcodedThemeValues from "./no-hardcoded-theme-values"
import noMissingContextDisplayName from "./no-missing-context-display-name"
import noNestedLazyComponentDeclarations from "./no-nested-lazy-component-declarations"
import useStrictNullEqualityChecks from "./use-strict-null-equality-checks"

export default {
  rules: {
    "enforce-memo": enforceMemo,
    "no-access-state-in-setstate": noAccessStateInSetState,
    "no-force-reflow-access": noForceReflowAccess,
    "no-aria-hidden-with-focusable-children":
      noAriaHiddenWithFocusableChildren,
    "no-hardcoded-theme-values": noHardcodedThemeValues,
    "no-missing-context-display-name": noMissingContextDisplayName,
    "no-nested-lazy-component-declarations": noNestedLazyComponentDeclarations,
    "use-strict-null-equality-checks": useStrictNullEqualityChecks,
  },
}
