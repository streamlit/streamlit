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

/** Converts a CSS color to the form the browser reports for `style.color`. */
export const normalizeCssColor = (color: string): string => {
  const element = document.createElement("div")
  element.style.color = color
  return element.style.color
}

/**
 * Returns the `#vg-tooltip-element` rule that applies. Every Vega chart styles
 * the one shared tooltip with its own theme, and the rule that comes last in
 * the stylesheets wins.
 */
export const getLastTooltipRule = (): CSSStyleRule | undefined => {
  const rules: CSSStyleRule[] = []
  for (const sheet of Array.from(document.styleSheets)) {
    for (const rule of Array.from(sheet.cssRules)) {
      if (
        rule instanceof CSSStyleRule &&
        rule.selectorText === "#vg-tooltip-element"
      ) {
        rules.push(rule)
      }
    }
  }
  return rules.at(-1)
}

/** Returns the normalized text color of the applying tooltip rule. */
export const getLastTooltipRuleTextColor = (): string =>
  normalizeCssColor(getLastTooltipRule()?.style.color ?? "")
