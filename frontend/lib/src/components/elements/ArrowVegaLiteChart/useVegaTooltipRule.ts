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
 * statistics chart) whose `#vg-tooltip-element` rule is last in the
 * stylesheet, which sets the theme of the tooltip all Vega charts share.
 * It may reference an unmounted chart; the next hovered chart simply
 * re-inserts its rule.
 */
let tooltipRuleOwner: string | null = null

interface VegaTooltipRule {
  /**
   * Pass as `key` to the chart's tooltip `<Global>`. Changes when this chart
   * must move its rule to the end of the stylesheet.
   */
  tooltipRuleKey: number
  /** Pointer-enter handler for the chart's container. */
  onPointerEnter: () => void
}

/**
 * Styles the shared Vega tooltip from the chart under the pointer. While the
 * chart renders its tooltip `<Global>`, attach `onPointerEnter` to the chart
 * container and pass `tooltipRuleKey` as the `key` of the `<Global>`. When the
 * pointer enters a chart that
 * doesn't own the rule, the key changes and the remounted `<Global>` moves its
 * rule to the end of the stylesheet, so it applies.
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
