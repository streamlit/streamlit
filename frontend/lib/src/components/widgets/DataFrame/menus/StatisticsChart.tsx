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

import { memo, type ReactElement, useEffect, useMemo, useRef } from "react"

import { type CSSObject, Global } from "@emotion/react"
import { getLogger } from "loglevel"
import type { TopLevelSpec } from "vega-lite"

import { applyStreamlitTheme } from "~lib/components/elements/ArrowVegaLiteChart/CustomTheme"
import { loadVegaEmbed } from "~lib/components/elements/ArrowVegaLiteChart/loadVegaEmbed"
import { StyledVegaLiteChartTooltips } from "~lib/components/elements/ArrowVegaLiteChart/styled-components"
import { useHideVegaTooltipOnTouchScroll } from "~lib/components/elements/ArrowVegaLiteChart/useHideVegaTooltipOnTouchScroll"
import { useVegaTooltipRule } from "~lib/components/elements/ArrowVegaLiteChart/useVegaTooltipRule"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import type { EmotionTheme } from "~lib/theme/types"

import {
  type ColumnStatistics,
  createLabeledBarDatum,
  formatTooltipDate,
  formatTooltipNumber,
  type HistogramBin,
  type LabeledBarDatum,
} from "./statisticsUtils"
import {
  StyledStatisticsBarChart,
  StyledStatisticsBarFill,
  StyledStatisticsBarLabel,
  StyledStatisticsBarRow,
  StyledStatisticsBarTrack,
  StyledStatisticsBarValue,
  StyledStatisticsChart,
} from "./styled-components"

const LOG = getLogger("StatisticsChart")

/**
 * Chart width in pixels. Passed directly to Vega-Lite, which requires absolute
 * pixel dimensions for its SVG viewport. This matches the rem-based width of the
 * surrounding statistics panel container at the default 16px root font-size.
 */
const CHART_WIDTH = 180

/**
 * Chart height in pixels. Passed directly to Vega-Lite (see CHART_WIDTH); kept in
 * sync with the container height defined in styled-components.
 */
const CHART_HEIGHT = 64

/** Accessible labels for each chart type. */
const CHART_LABELS: Record<string, string> = {
  numeric: "Distribution histogram",
  datetime: "Distribution histogram",
  text: "Top values frequency chart",
  boolean: "True/false distribution chart",
}

/**
 * Creates tooltip styles with higher z-index for use within popovers.
 * This ensures tooltips appear above the column menu portal (#portal uses tablePortal).
 * Both #vg-tooltip-element and #portal are siblings under <body>, so z-index comparison
 * applies directly. Using tablePortalTooltip ensures tooltips render above the menu.
 */
function createPopoverTooltipStyles(theme: EmotionTheme): CSSObject {
  const baseStyles = StyledVegaLiteChartTooltips(theme)
  return {
    ...baseStyles,
    "#vg-tooltip-element": {
      ...(baseStyles["#vg-tooltip-element"] as CSSObject),
      // Use tablePortalTooltip to ensure tooltips appear above the column menu portal
      zIndex: theme.zIndices.tablePortalTooltip,
    },
  }
}

interface StatisticsChartProps {
  statistics: ColumnStatistics
}

/**
 * Creates a Vega-Lite spec for a histogram chart.
 */
function createHistogramSpec(
  bins: HistogramBin[],
  theme: ReturnType<typeof useEmotionTheme>,
  formatRange: (start: number, end: number) => string
): TopLevelSpec {
  // Encode each bar across its full bin width (binStart -> binEnd) so adjacent
  // bars touch and read as a continuous histogram instead of thin ticks. For a
  // single-value column the bin has zero width (binStart === binEnd), so we pad
  // it symmetrically to keep the lone bar visible.
  const isSinglePoint =
    bins.length === 1 && bins[0].binStart === bins[0].binEnd
  const data = bins.map(bin => ({
    binStart: isSinglePoint ? bin.binStart - 0.5 : bin.binStart,
    binEnd: isSinglePoint ? bin.binEnd + 0.5 : bin.binEnd,
    count: bin.count,
    range: formatRange(bin.binStart, bin.binEnd),
  }))

  const spec: TopLevelSpec = {
    // Keep the schema's major version in sync with the bundled vega-lite
    // package. vega-embed logs a version mismatch warning otherwise.
    $schema: "https://vega.github.io/schema/vega-lite/v6.json",
    width: CHART_WIDTH,
    height: CHART_HEIGHT,
    data: { values: data },
    mark: {
      type: "bar",
      // A 1px hairline in the panel background color separates adjacent bars so
      // the histogram reads as distinct columns instead of a solid block. The
      // gap also lets us round the tops without the scalloped seam that appears
      // when rounded bars touch, keeping the columns consistent with the
      // rounded categorical bars.
      stroke: theme.colors.bgColor,
      strokeWidth: 1,
      cornerRadiusTopLeft: 2,
      cornerRadiusTopRight: 2,
    },
    encoding: {
      // Encode each bar as a full rectangle: horizontally across its bin
      // (binStart -> binEnd) and vertically from the count down to a zero
      // baseline (y2). This renders a proper filled histogram with touching
      // bars, instead of the fixed-width "ranged" bands Vega-Lite would draw if
      // only x/x2 were provided.
      x: {
        field: "binStart",
        type: "quantitative",
        axis: null,
        scale: { nice: false, zero: false },
      },
      x2: { field: "binEnd" },
      y: {
        field: "count",
        type: "quantitative",
        axis: null,
        scale: { nice: false },
      },
      y2: { datum: 0 },
      tooltip: [
        { field: "range", type: "nominal", title: "Range" },
        { field: "count", type: "quantitative", title: "Count" },
      ],
    },
    config: {
      view: { stroke: null },
      padding: { left: 0, right: 0, top: 2, bottom: 2 },
    },
  }

  spec.config = applyStreamlitTheme(spec.config, theme)
  return spec
}

/**
 * Renders compact labeled bars for categorical statistics. Each bar is filled
 * to the value's percentage of the column total (track = 100%).
 */
function LabeledBarChart({
  ariaLabel,
  data,
}: {
  ariaLabel: string
  data: LabeledBarDatum[]
}): ReactElement {
  // role="img" makes descendants presentational, so the per-bar label/value
  // text isn't announced. Enumerate the bars (label, count, percentage) in the
  // aria-label so screen-reader users get the full breakdown, not just the
  // chart type.
  const descriptiveLabel = `${ariaLabel}: ${data
    .map(item => item.title)
    .join("; ")}`

  return (
    <StyledStatisticsBarChart
      data-testid="stDataFrameStatisticsChart"
      aria-label={descriptiveLabel}
      role="img"
    >
      {data.map(item => {
        const barWidth = Math.min(100, Math.max(0, item.percent))
        return (
          <StyledStatisticsBarRow key={item.label} title={item.title}>
            <StyledStatisticsBarLabel>{item.label}</StyledStatisticsBarLabel>
            <StyledStatisticsBarTrack>
              <StyledStatisticsBarFill style={{ width: `${barWidth}%` }} />
            </StyledStatisticsBarTrack>
            <StyledStatisticsBarValue>
              {item.valueLabel}
            </StyledStatisticsBarValue>
          </StyledStatisticsBarRow>
        )
      })}
    </StyledStatisticsBarChart>
  )
}

/**
 * StatisticsChart renders a Vega-Lite chart for column statistics.
 * Supports Vega-Lite histograms for numeric/datetime columns and labeled bars
 * for text/boolean columns.
 */
function StatisticsChart({
  statistics,
}: Readonly<StatisticsChartProps>): ReactElement | null {
  const theme = useEmotionTheme()
  const chartRef = useRef<HTMLDivElement>(null)
  const tooltipStyles = useMemo(
    () => createPopoverTooltipStyles(theme),
    [theme]
  )
  useHideVegaTooltipOnTouchScroll()
  const hasHistogram =
    (statistics.type === "numeric" || statistics.type === "datetime") &&
    statistics.histogram.length > 0
  const { tooltipRuleKey, onPointerEnter: handleTooltipPointerEnter } =
    useVegaTooltipRule(hasHistogram)

  useEffect(() => {
    if (!chartRef.current) return

    const chartElement = chartRef.current
    let spec: TopLevelSpec | null = null
    let cancelled = false
    let finalizeEmbed: (() => void) | undefined

    switch (statistics.type) {
      case "numeric":
        if (statistics.histogram.length > 0) {
          spec = createHistogramSpec(
            statistics.histogram,
            theme,
            (start, end) =>
              `${formatTooltipNumber(start)} – ${formatTooltipNumber(end)}`
          )
        }
        break

      case "datetime":
        if (statistics.histogram.length > 0) {
          // Include time in tooltip for datetime columns, exclude for date-only
          const includeTime = !statistics.isDateOnly
          // Thread timezone through to tooltip formatter for consistency with metrics display
          const tz = statistics.timezone
          spec = createHistogramSpec(
            statistics.histogram,
            theme,
            (start, end) =>
              `${formatTooltipDate(start, includeTime, tz)} – ${formatTooltipDate(end, includeTime, tz)}`
          )
        }
        break

      case "text":
        break

      case "boolean":
        break
    }

    const renderChart = async (chartSpec: TopLevelSpec): Promise<void> => {
      // Load Vega here, not at module scope, so dataframes download it only
      // when the statistics menu shows a histogram.
      const { embed, expressionInterpreter } = await loadVegaEmbed()
      if (cancelled) return

      const result = await embed(chartElement, chartSpec, {
        actions: false,
        renderer: "svg",
        ast: true,
        expr: expressionInterpreter,
        // Keep vega-embed and vega-tooltip from adopting their default CSS.
        // Adopted stylesheets apply after the page's own styles, so their
        // equal-specificity rules would override Streamlit's styles on Vega
        // charts and the shared tooltip.
        defaultStyle: false,
        tooltip: { disableDefaultStyle: true, theme: "custom" },
      })

      // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition -- cleanup sets cancelled during the await
      if (cancelled) {
        result.finalize()
      } else {
        finalizeEmbed = result.finalize
      }
    }

    if (spec) {
      renderChart(spec).catch((error: unknown) => {
        // Leave the histogram empty on load or embed errors (unmount
        // mid-render, failed chunk load). LOG.debug keeps real spec errors
        // discoverable during development.
        LOG.debug("Failed to embed statistics chart:", error)
      })
    }

    return () => {
      cancelled = true
      finalizeEmbed?.()
      chartElement.innerHTML = ""
    }
  }, [statistics, theme])

  // Don't render if there's no data to show
  if (
    ((statistics.type === "numeric" || statistics.type === "datetime") &&
      statistics.histogram.length === 0) ||
    (statistics.type === "text" && statistics.topValues.length === 0) ||
    (statistics.type === "boolean" && statistics.count === 0)
  ) {
    return null
  }

  const chartLabel = CHART_LABELS[statistics.type]

  if (statistics.type === "text") {
    const data = statistics.topValues.map(item =>
      createLabeledBarDatum(item.value, item.count, item.percentage)
    )

    return <LabeledBarChart ariaLabel={chartLabel} data={data} />
  }

  if (statistics.type === "boolean") {
    const data = [
      createLabeledBarDatum(
        "True",
        statistics.trueCount,
        statistics.truePercentage
      ),
      createLabeledBarDatum(
        "False",
        statistics.falseCount,
        statistics.falsePercentage
      ),
    ]

    return <LabeledBarChart ariaLabel={chartLabel} data={data} />
  }

  return (
    <>
      {/*
       * Styles the shared Vega tooltip with this chart's theme and raises it
       * above the column menu portal (see createPopoverTooltipStyles()). The
       * rule applies on mount and whenever the pointer enters the histogram;
       * other Vega charts reclaim it on hover.
       */}
      <Global key={tooltipRuleKey} styles={tooltipStyles} />
      <StyledStatisticsChart
        ref={chartRef}
        onPointerEnter={handleTooltipPointerEnter}
        data-testid="stDataFrameStatisticsChart"
        aria-label={chartLabel}
        role="img"
      />
    </>
  )
}

export default memo(StatisticsChart)
