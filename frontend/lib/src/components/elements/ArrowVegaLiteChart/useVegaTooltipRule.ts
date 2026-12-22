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

import { useCallback, useEffect, useId, useState } from "react"

/**
 * Id of the Vega chart (Vega-Lite chart, metric sparkline, or dataframe
 * statistics chart) that most recently inserted its `#vg-tooltip-element`
 * rule. That rule sets the theme of the tooltip all Vega charts share.
 */
let tooltipRuleOwner: string | null = null

interface VegaTooltipRule {
  /** Key for the chart's tooltip `<Global>`. */
  tooltipRuleKey: number
  /** Pointer-enter handler for the chart's container. */
  onPointerEnter: () => void
}

/**
 * Styles the shared Vega tooltip from the chart under the pointer. When the
 * pointer enters a chart that doesn't own the rule, the returned key changes,
 * which remounts the chart's `<Global>` and moves its rule to the end of the
 * stylesheet, so it applies.
 *
 * @param isRuleMounted Whether the chart currently renders its `<Global>`. A
 *   newly mounted rule comes last in the stylesheet, so the chart owns it.
 */
export function useVegaTooltipRule(isRuleMounted = true): VegaTooltipRule {
  const chartId = useId()
  const [tooltipRuleKey, setTooltipRuleKey] = useState(0)

  useEffect(() => {
    if (isRuleMounted) {
      tooltipRuleOwner = chartId
    }
  }, [chartId, isRuleMounted])

  const onPointerEnter = useCallback(() => {
    if (tooltipRuleOwner !== chartId) {
      tooltipRuleOwner = chartId
      setTooltipRuleKey(key => key + 1)
    }
  }, [chartId])

  return { tooltipRuleKey, onPointerEnter }
}
