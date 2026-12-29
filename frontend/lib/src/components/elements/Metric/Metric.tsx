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
  memo,
  type ReactElement,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
} from "react"

import { Global } from "@emotion/react"
import type { EmotionIcon } from "@emotion-icons/emotion-icon"
import { ArrowDownward, ArrowUpward } from "@emotion-icons/material-outlined"
import { getLogger } from "loglevel"
import type { TopLevelSpec } from "vega-lite"

import {
  convertRemToPx,
  type EmotionTheme,
  useEmotionTheme,
} from "@streamlit/lib"
import { Metric as MetricProto, type streamlit } from "@streamlit/protobuf"

import { FlexContext } from "~lib/components/core/Layout/FlexContext"
import ThemeProvider from "~lib/components/core/ThemeProvider"
import { applyStreamlitTheme } from "~lib/components/elements/ArrowVegaLiteChart/CustomTheme"
import { loadVegaEmbed } from "~lib/components/elements/ArrowVegaLiteChart/loadVegaEmbed"
import { pruneRedundantDomainFields } from "~lib/components/elements/ArrowVegaLiteChart/pruneRedundantDomainFields"
import { StyledVegaLiteChartTooltips } from "~lib/components/elements/ArrowVegaLiteChart/styled-components"
import { useHideVegaTooltipOnTouchScroll } from "~lib/components/elements/ArrowVegaLiteChart/useHideVegaTooltipOnTouchScroll"
import { useVegaTooltipRule } from "~lib/components/elements/ArrowVegaLiteChart/useVegaTooltipRule"
import { DynamicIcon } from "~lib/components/shared/Icon/DynamicIcon"
import Icon from "~lib/components/shared/Icon/Icon"
import StreamlitMarkdown from "~lib/components/shared/StreamlitMarkdown/StreamlitMarkdown"
import { Placement } from "~lib/components/shared/Tooltip/Tooltip"
import { WidgetLabelHelpIconInline } from "~lib/components/widgets/BaseWidget/WidgetLabelHelpIconInline"
import { useCalculatedDimensions } from "~lib/hooks/useCalculatedDimensions"
import { getElevatedSurfaceTheme } from "~lib/theme/getElevatedSurfaceTheme"
import { formatNumber, isNumericString } from "~lib/util/formatNumber"
import { labelVisibilityProtoValueToEnum } from "~lib/util/utils"

import { getMetricBackgroundColor, getMetricColor } from "./metricColors"
import {
  METRIC_CHART_HEIGHT,
  StyledDeltaContainer,
  StyledDeltaDescription,
  StyledMetricChart,
  StyledMetricContainer,
  StyledMetricContent,
  StyledMetricDeltaText,
  StyledMetricIcon,
  StyledMetricLabelRow,
  StyledMetricLabelText,
  StyledMetricValueText,
} from "./styled-components"

const LOG = getLogger("Metric")

const LARGE_DATASET_POINT_THRESHOLD = 1000

/**
 * Returns the baseline value (`y2`) to anchor an area chart's shaded region.
 *
 * The baseline is `0` only when the data strictly crosses zero (i.e. it has
 * both a value below and a value above zero, so the fill diverges around the
 * zero line), otherwise the data minimum (so the fill is anchored to the
 * bottom of the visible range). A series that merely touches zero (e.g.
 * `[-2, -1, 0]`) does not cross it and still anchors to the data minimum. The
 * returned value is always within `[dataMin, dataMax]`, which keeps it from
 * expanding the `zero: false` y-scale. It ignores non-finite values, which
 * the chart draws as gaps, and is `0` if there are no finite values.
 *
 * Uses a single pass instead of `Math.min(...chartData)` to avoid a potential
 * argument-spread `RangeError` on very large datasets.
 */
function getAreaChartBaseline(chartData: number[]): number {
  let dataMin = Infinity
  let dataMax = -Infinity
  for (const value of chartData) {
    if (!Number.isFinite(value)) {
      continue
    }
    if (value < dataMin) {
      dataMin = value
    }
    if (value > dataMax) {
      dataMax = value
    }
  }

  if (dataMin > dataMax) {
    // No finite values (e.g. all NaN): return `0`, because a non-finite `y2`
    // datum breaks the chart. Vega's parser throws on ±Infinity.
    return 0
  }

  return dataMin < 0 && dataMax > 0 ? 0 : dataMin
}

/**
 * Safely format a numeric string, returning the original value if formatting fails.
 */
function safeFormatNumber(value: string, format: string): string {
  try {
    return formatNumber(Number(value), format, undefined, {
      stripWholeDecimals: true,
    })
  } catch {
    // Fall back to original value if format is invalid
    return value
  }
}

/**
 * Returns a Vega-Lite spec for a metric chart.
 *
 * @param chartData - The data to display in the chart.
 * @param chartType - The type of chart to display.
 * @param availableWidth - The available width to use for rendering the chart.
 * @param theme - The Streamlit theme.
 * @param metricColor - The color of the metric.
 *
 * @returns A Vega-Lite spec for the chart.
 */
export function getMetricChartSpec(
  chartData: number[],
  chartType: MetricProto.ChartType,
  availableWidth: number,
  theme: EmotionTheme,
  metricColor: MetricProto.MetricColor
): TopLevelSpec {
  // Use a random ID to avoid conflicts with other charts:
  const randomId = Math.random().toString(36).slice(2, 10)
  const baseName = `metric_chart_${randomId}`

  // Special handling for single value - duplicate it since line / area
  // charts need at least two points:
  const data =
    chartData.length === 1 ? [chartData[0], chartData[0]] : chartData
  const isAreaChart = chartType === MetricProto.ChartType.AREA

  const spec: TopLevelSpec = {
    // Keep the schema's major version in sync with the bundled vega-lite
    // package. vega-embed logs a version mismatch warning otherwise.
    $schema: "https://vega.github.io/schema/vega-lite/v6.json",
    width: Math.round(availableWidth),
    height: Math.round(convertRemToPx(METRIC_CHART_HEIGHT)),
    data: {
      // Non-finite values become `null`, which Vega-Lite draws as a gap.
      // Infinite values would otherwise break the y-scale of line and area
      // charts.
      values: data.map((value, index) => ({
        x: index,
        y: Number.isFinite(value) ? value : null,
      })),
    },
    layer: [
      {
        // The actual line/bar/area chart layer:
        name: `${baseName}_mark`,
        mark: {
          type: "line",
          ...(chartType === MetricProto.ChartType.LINE && {
            type: "line",
            strokeCap: "round",
            strokeWidth: theme.sizes.metricStrokeWidth,
          }),
          ...(chartType === MetricProto.ChartType.BAR && {
            type: "bar",
            cornerRadius: Number.parseFloat(theme.radii.full),
          }),
          ...(chartType === MetricProto.ChartType.AREA && {
            type: "area",
            // Controls the color of the shaded area of area chart (bg color)
            color: getMetricBackgroundColor(theme, metricColor),
            opacity: 1,
            line: {
              // Controls the color of the line in area chart (main color)
              color: getMetricColor(theme, metricColor),
              opacity: 1,
              strokeWidth: theme.sizes.metricStrokeWidth,
              strokeCap: "round",
            },
          }),
        },
        encoding: {
          x: {
            field: "x",
            type: "quantitative",
            axis: null,
            scale: {
              zero: false,
              nice: false,
            },
          },
          y: {
            field: "y",
            type: "quantitative",
            axis: null,
            scale: {
              zero: false,
              nice: false,
            },
          },
          ...(isAreaChart && {
            y2: {
              datum: getAreaChartBaseline(data),
            },
          }),
        },
      },
      {
        // This layer is needed for detecting the nearest point on the
        // chart that gets selected when hovering over the chart:
        name: `${baseName}_points`,
        mark: {
          type: "point",
          opacity: 0,
        },
        encoding: {
          x: {
            field: "x",
            type: "quantitative",
            axis: null,
            scale: {
              zero: false,
              nice: false,
            },
          },
          y: {
            field: "y",
            type: "quantitative",
            axis: null,
            scale: {
              zero: false,
              nice: false,
            },
          },
        },
        params: [
          {
            name: `${baseName}_hover_selection`,
            select: {
              type: "point",
              encodings: ["x"],
              nearest: true,
              on:
                chartData.length > LARGE_DATASET_POINT_THRESHOLD
                  ? "mousemove{16}" // Throttle hover events for large datasets to 16ms
                  : "mousemove",
              clear: "mouseleave",
            },
          },
        ],
      },
      {
        // This is used to render the point on the chart when hovering:
        name: `${baseName}_highlighted_points`,
        transform: [
          {
            filter: {
              param: `${baseName}_hover_selection`,
              empty: false,
            },
          },
        ],
        mark: {
          type: "point",
          filled: true,
          size: 65,
          tooltip: true,
        },
        encoding: {
          x: {
            field: "x",
            type: "quantitative",
            axis: null,
            scale: {
              zero: false,
              nice: false,
            },
          },
          y: {
            field: "y",
            type: "quantitative",
            axis: null,
            scale: {
              zero: false,
              nice: false,
            },
          },
        },
      },
    ],
    config: {
      view: { stroke: null },
      // We need negative padding here to allow the chart to go from
      // left to right. For whatever reason, there is a ~3px padding
      // otherwise.
      padding: { left: -3, right: -3, top: 2, bottom: 2 },
      ...(chartType === MetricProto.ChartType.BAR && {
        // Bar chart doesn't need the negative padding:
        padding: { left: 0, right: 0, top: 2, bottom: 2 },
      }),
      mark: {
        tooltip: { content: "encoding" },
        color: getMetricColor(theme, metricColor),
      },
    },
  }

  spec.config = applyStreamlitTheme(spec.config, theme)
  return spec
}

export interface MetricProps {
  element: MetricProto
  widthConfig?: streamlit.WidthConfig.$Properties | null
}

function Metric({
  element,
  widthConfig,
}: Readonly<MetricProps>): ReactElement {
  const surroundingTheme = useEmotionTheme()
  const chartRef = useRef<HTMLDivElement>(null)
  const flexContext = useContext(FlexContext)

  // A content-width metric, or one without a fixed width inside a
  // content-width container, is sized by its value. Print wraps that value
  // instead of shrinking it to the card.
  const hasFixedWidth =
    (widthConfig?.pixelWidth ?? 0) > 0 || (widthConfig?.remWidth ?? 0) > 0
  const isContentWidth =
    Boolean(widthConfig?.useContent) ||
    (!hasFixedWidth && flexContext?.isInContentWidthContainer === true)

  const { MetricDirection } = MetricProto
  const {
    body: metricValue,
    label,
    delta,
    direction,
    color,
    labelVisibility,
    help,
    showBorder,
    elevated,
    chartData,
    chartType,
    format,
    deltaDescription,
    icon,
  } = element

  const theme = useMemo(
    () => getElevatedSurfaceTheme(surroundingTheme, elevated),
    [elevated, surroundingTheme]
  )
  const hasSurface = showBorder || elevated

  const hasChartData = chartData.length > 0
  useHideVegaTooltipOnTouchScroll(hasChartData)
  const { tooltipRuleKey, onPointerEnter: handleTooltipPointerEnter } =
    useVegaTooltipRule(hasChartData)

  // Re-attach ResizeObserver when the chart container remounts. Otherwise an
  // empty-to-data transition keeps width at the -1 fallback and vega-embed never runs.
  const { width: chartWidth, elementRef: chartContainerRef } =
    useCalculatedDimensions([hasChartData])

  // Apply number formatting if a format is specified and the value is numeric
  const formattedMetricValue =
    format && isNumericString(metricValue)
      ? safeFormatNumber(metricValue, format)
      : metricValue

  const formattedDelta =
    format && delta && isNumericString(delta)
      ? safeFormatNumber(delta, format)
      : delta

  let metricDirection: EmotionIcon | null = null

  switch (direction) {
    case MetricDirection.DOWN:
      metricDirection = ArrowDownward
      break
    case MetricDirection.UP:
      metricDirection = ArrowUpward
      break
    case MetricDirection.NONE:
      // No arrow icon for NONE direction
      break
  }

  const arrowMargin = "0 threeXS 0 0"
  const deltaExists = delta !== ""
  const deltaA11yId = useId()

  useEffect(() => {
    const chartElement = chartRef.current
    if (
      chartData.length === 0 ||
      !chartElement ||
      // Having a chart width <= 0 causes issues with vega-embed:
      chartWidth <= 0
    ) {
      return
    }

    const spec = getMetricChartSpec(
      chartData,
      chartType,
      chartWidth,
      theme,
      color
    )

    let isCancelled = false
    let finalizeEmbed: (() => void) | undefined

    const renderChart = async (): Promise<void> => {
      // Load Vega here, not at module scope, so metrics without a chart don't
      // download it.
      const { embed, expressionInterpreter } = await loadVegaEmbed()
      if (isCancelled) return

      const result = await embed(chartElement, spec, {
        actions: false,
        renderer: "svg",
        ast: true,
        expr: expressionInterpreter,
        // Drop the hover highlight layer from the x/y domains. It's empty
        // until hovered, so Vega would log "Infinite extent" warnings for it.
        patch: pruneRedundantDomainFields,
        // Keep vega-embed and vega-tooltip from adopting their default CSS.
        // Adopted stylesheets apply after the page's own styles, so their
        // equal-specificity rules would override Streamlit's styles on Vega
        // charts and the shared tooltip.
        defaultStyle: false,
        tooltip: {
          disableDefaultStyle: true,
          theme: "custom",
          formatTooltip: (value: { y: number }) => {
            // Only show the y value in the tooltip since
            // the x value is just the numeric index of the point:
            return `${value.y}`
          },
        },
      })

      // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition -- cleanup sets isCancelled during the await
      if (isCancelled) {
        // Embed resolved after this effect was cancelled; drop the view.
        result.finalize()
      } else {
        finalizeEmbed = result.finalize
      }
    }

    renderChart().catch((error: unknown) => {
      // Leave the chart empty if Vega fails to load or embed rejects during
      // teardown. LOG.debug shows the error only when debug logging is enabled.
      LOG.debug("Failed to embed metric chart:", error)
    })

    return () => {
      isCancelled = true
      finalizeEmbed?.()
    }
  }, [chartData, color, theme, chartWidth, chartType])

  return (
    <ThemeProvider theme={theme}>
      <StyledMetricContainer
        className="stMetric"
        data-testid="stMetric"
        showBorder={showBorder}
        isElevated={elevated}
      >
        <StyledMetricContent hasSurface={hasSurface}>
          <StyledMetricLabelText
            data-testid="stMetricLabel"
            visibility={labelVisibilityProtoValueToEnum(
              labelVisibility?.value
            )}
          >
            <StyledMetricLabelRow>
              {icon && (
                <StyledMetricIcon>
                  <DynamicIcon
                    iconValue={icon}
                    size="lg"
                    testid="stMetricIcon"
                  />
                </StyledMetricIcon>
              )}
              <StreamlitMarkdown
                source={label}
                allowHTML={false}
                isLabel
                truncate
              />
            </StyledMetricLabelRow>
            {help && (
              <WidgetLabelHelpIconInline
                content={help}
                placement={Placement.TOP_RIGHT}
                label={label}
              />
            )}
          </StyledMetricLabelText>
          <StyledMetricValueText
            data-testid="stMetricValue"
            // Markdown syntax in the value counts as characters, so a styled
            // value prints smaller than needed. It never overflows, and Markdown
            // in metric values is rare, so parsing it is not worth the cost.
            printFitLength={
              isContentWidth ? undefined : formattedMetricValue.length
            }
          >
            <StreamlitMarkdown
              source={formattedMetricValue}
              allowHTML={false}
              isLabel // Treat the metric value with the label limitations.
              inheritFont
              truncate
            />
          </StyledMetricValueText>
          {(deltaExists || deltaDescription) && (
            <StyledDeltaContainer>
              {deltaExists && (
                <StyledMetricDeltaText
                  data-testid="stMetricDelta"
                  metricColor={color}
                  showArrow={metricDirection !== null}
                  aria-describedby={deltaDescription ? deltaA11yId : undefined}
                >
                  {metricDirection && (
                    <Icon
                      testid={
                        metricDirection === ArrowUpward
                          ? "stMetricDeltaIcon-Up"
                          : "stMetricDeltaIcon-Down"
                      }
                      content={metricDirection}
                      size="md"
                      margin={arrowMargin}
                    />
                  )}
                  <StreamlitMarkdown
                    source={formattedDelta}
                    allowHTML={false}
                    isLabel // Treat the metric delta with the label limitations.
                    inheritFont
                    truncate
                  />
                </StyledMetricDeltaText>
              )}
              {deltaDescription && (
                <StyledDeltaDescription
                  data-testid="stMetricDeltaDescription"
                  id={deltaA11yId}
                  title={deltaDescription}
                >
                  <StreamlitMarkdown
                    source={deltaDescription}
                    allowHTML={false}
                    isLabel
                    isCaption
                    truncate
                  />
                </StyledDeltaDescription>
              )}
            </StyledDeltaContainer>
          )}
        </StyledMetricContent>
        {hasChartData && (
          <div
            ref={chartContainerRef}
            onPointerEnter={handleTooltipPointerEnter}
          >
            <Global
              key={tooltipRuleKey}
              styles={StyledVegaLiteChartTooltips}
            />
            <StyledMetricChart
              ref={chartRef}
              data-testid="stMetricChart"
              hasSurface={hasSurface}
            />
          </div>
        )}
      </StyledMetricContainer>
    </ThemeProvider>
  )
}

export default memo(Metric)
